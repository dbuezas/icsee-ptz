// eventd: passes the camera's motion and person alarms on, the moment Sofia raises them.
//
//   - to MQTT (if /mnt/mtd/Config/mqtt.conf exists), with Home Assistant discovery: the camera shows up by itself as a device
//     with a Person and a Motion sensor and a "Last person" picture. Nothing to install in Home Assistant but MQTT.
//   - to the ONVIF add-on (if it runs): it creates and deletes the files that onvif_notify_server watches, so an NVR
//     gets ONVIF motion and person events.
//
// Source: the alarm subscription of the local Sofia over DVRIP (message 1500, events arrive as 1504 AlarmInfo).
// This firmware reports a person as a pulse ("appEventHumanDetectAlarm" Start and Stop in the same second), so an
// alarm counts as active until HOLD seconds after its last Start or Stop. A Start without a Stop stays active.
//
// Single source of truth: one timestamp per alarm kind. reconcile() derives what every output must show from it,
// compares with what each output shows now, and changes only what differs. Every event, (re)connection and tick just
// calls reconcile().
//
// /mnt/mtd/Config/mqtt.conf, one key=value per line:
//   host=192.168.1.10      broker (IP or DNS name; .local mDNS names do not resolve here)
//   port=1883              optional
//   user=... pass=...      optional
//   name=X2C-WR            optional, the device name in Home Assistant (default: "Camera" + end of the serial)
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/stat.h>
#include <time.h>
#include "dvrip.h"
#include "mqtt.h"

#define HOLD 10000  // ms an alarm stays on after its last event
#define CONF "/mnt/mtd/Config/mqtt.conf"
#ifndef ONVIF_DIR  // -D for tests
#define ONVIF_DIR "/tmp/onvif_notify_server"
#endif

typedef struct {
    const char *key, *name, *dev_class, *onvif_file;
    int held;   // a Start without a Stop yet
    long last;  // ms of the last Start or Stop, 0 = never
    int mqtt_shown;  // what MQTT shows now: -1 unknown, 0 off, 1 on
} alarm_t;

static alarm_t A[] = {
    {"person", "Person", "occupancy", ONVIF_DIR "/human_detection", 0, 0, -1},
    {"motion", "Motion", "motion", ONVIF_DIR "/motion_alarm", 0, 0, -1},
};
#define NA (int)(sizeof A / sizeof A[0])

static struct {
    char host[128], user[128], pass[128], name[128];
    int port;
} cfg;
static char serial[64] = "unknown", model[64] = "XM530", version[96] = "", base[96], avail[128];
static dvrip_t D = {.fd = -1};
static int mq = -1;
static long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000L + t.tv_nsec / 1000000;
}

static int active(const alarm_t *a, long t) { return a->held || (a->last && t - a->last < HOLD); }

static int read_conf(void) {
    const char *path = getenv("MQTT_CONF");  // tests
    FILE *f = fopen(path ? path : CONF, "r");
    if (!f) return 0;
    memset(&cfg, 0, sizeof cfg);
    cfg.port = 1883;
    char l[300];
    while (fgets(l, sizeof l, f)) {
        l[strcspn(l, "\r\n")] = 0;
        char *v = strchr(l, '=');
        if (!v || l[0] == '#') continue;
        *v++ = 0;
        if (!strcmp(l, "host")) snprintf(cfg.host, sizeof cfg.host, "%s", v);
        else if (!strcmp(l, "port")) cfg.port = atoi(v);
        else if (!strcmp(l, "user")) snprintf(cfg.user, sizeof cfg.user, "%s", v);
        else if (!strcmp(l, "pass")) snprintf(cfg.pass, sizeof cfg.pass, "%s", v);
        else if (!strcmp(l, "name")) snprintf(cfg.name, sizeof cfg.name, "%s", v);
    }
    fclose(f);
    return cfg.host[0] != 0;
}

// "key" : "value" from a JSON body.
static void json_str(const char *body, const char *key, char *out, size_t max) {
    char k[64];
    snprintf(k, sizeof k, "\"%s\"", key);
    const char *p = strstr(body, k);
    if (!p || !(p = strchr(p + strlen(k), ':')) || !(p = strchr(p, '"'))) return;
    const char *e = strchr(p + 1, '"');
    if (e) snprintf(out, max, "%.*s", (int)(e - p - 1), p + 1);
}

// Escape for a JSON string value (the name comes from the config file).
static void json_esc(const char *s, char *o, size_t max) {
    size_t j = 0;
    for (; *s && j + 3 < max; s++) {
        if (*s == '"' || *s == '\\') o[j++] = '\\';
        if ((unsigned char)*s >= 32) o[j++] = *s;
    }
    o[j] = 0;
}

// ---- MQTT side ----

static void mq_drop(void) {
    if (mq >= 0) close(mq);
    mq = -1;
    for (int i = 0; i < NA; i++) A[i].mqtt_shown = -1;
}

static void publish_discovery(void) {
    char dev[700], nm[200], ip[32] = "", cu[64] = "";
    json_esc(cfg.name, nm, sizeof nm);
    struct sockaddr_in me;
    socklen_t ml = sizeof me;
    if (!getsockname(mq, (struct sockaddr *)&me, &ml)) {
        inet_ntop(AF_INET, &me.sin_addr, ip, sizeof ip);
        snprintf(cu, sizeof cu, ",\"cu\":\"http://%s/\"", ip);  // the webapp add-on's page
    }
    snprintf(dev, sizeof dev, "\"dev\":{\"ids\":[\"xm_%s\"],\"name\":\"%s\",\"mf\":\"Xiongmai\",\"mdl\":\"%s\",\"sw\":\"%s\"%s}",
             serial, nm, model, version, cu);
    char topic[200], msg[1200];
    for (int i = 0; i < NA; i++) {
        snprintf(topic, sizeof topic, "homeassistant/binary_sensor/xm_%s/%s/config", serial, A[i].key);
        snprintf(msg, sizeof msg,
                 "{\"name\":\"%s\",\"uniq_id\":\"xm_%s_%s\",\"stat_t\":\"%s/%s\",\"dev_cla\":\"%s\",\"avty_t\":\"%s\",%s}",
                 A[i].name, serial, A[i].key, base, A[i].key, A[i].dev_class, avail, dev);
        mqtt_publish(mq, topic, msg, strlen(msg), 1);
    }
    snprintf(topic, sizeof topic, "homeassistant/image/xm_%s/last_person/config", serial);
    snprintf(msg, sizeof msg,
             "{\"name\":\"Last person\",\"uniq_id\":\"xm_%s_last_person\",\"image_topic\":\"%s/person/image\","
             "\"content_type\":\"image/jpeg\",\"avty_t\":\"%s\",%s}",
             serial, base, avail, dev);
    mqtt_publish(mq, topic, msg, strlen(msg), 1);
    mqtt_publish(mq, avail, "online", 6, 1);
    for (int i = 0; i < NA; i++) A[i].mqtt_shown = -1;  // states go out again in reconcile()
}

static void mq_connect(void) {
    char id[96];
    snprintf(id, sizeof id, "xm_%s", serial);
    mq = mqtt_connect(cfg.host, cfg.port, id, cfg.user, cfg.pass, avail, "offline");
    if (mq < 0) { fprintf(stderr, "eventd: MQTT connect to %s:%d failed\n", cfg.host, cfg.port); return; }
    fprintf(stderr, "eventd: MQTT connected to %s:%d\n", cfg.host, cfg.port);
    mqtt_subscribe(mq, "homeassistant/status");  // HA restarted: send discovery again
    publish_discovery();
}

// A picture of the person, for the "Last person" entity. Own short DVRIP session: the alarm one only reads alarms.
static void publish_person_picture(void) {
    if (mq < 0) return;
    dvrip_t s;
    if (dvrip_open(&s)) return;
    size_t n = 0;
    uint8_t *jpg = dvrip_snap(&s, &n);
    dvrip_close(&s);
    if (!jpg) return;
    char topic[160];
    snprintf(topic, sizeof topic, "%s/person/image", base);
    if (mqtt_publish(mq, topic, jpg, n, 1)) mq_drop();
    free(jpg);
}

// ---- the one place that makes the outputs match the alarms ----

static void reconcile(void) {
    long t = now_ms();
    for (int i = 0; i < NA; i++) {
        alarm_t *a = &A[i];
        int want = active(a, t);
        if (mq >= 0 && a->mqtt_shown != want) {
            char topic[160];
            snprintf(topic, sizeof topic, "%s/%s", base, a->key);
            if (mqtt_publish(mq, topic, want ? "ON" : "OFF", want ? 2 : 3, 1)) mq_drop();
            else a->mqtt_shown = want;
        }
        struct stat st;
        if (!stat(ONVIF_DIR, &st)) {  // the onvif add-on runs: its file must exist exactly while the alarm is on
            int shown = !stat(a->onvif_file, &st);
            if (want && !shown) close(open(a->onvif_file, O_WRONLY | O_CREAT, 0644));
            else if (!want && shown) unlink(a->onvif_file);
        }
    }
}

// ---- DVRIP side ----

static void dv_connect(void) {
    if (dvrip_open(&D)) return;
    char *r = dvrip_call(&D, 1020, dvrip_fmt(&D, "{\"Name\":\"SystemInfo\",\"SessionID\":\"%S\"}"), NULL);
    if (r) {
        json_str(r, "SerialNo", serial, sizeof serial);
        json_str(r, "HardWare", model, sizeof model);
        json_str(r, "SoftWareVersion", version, sizeof version);
        free(r);
    }
    if (!strcmp(serial, "unknown")) { dvrip_close(&D); return; }  // MQTT topics need it: try again in 5 s
    r = dvrip_call(&D, 1500, dvrip_fmt(&D, "{\"Name\":\"\",\"SessionID\":\"%S\"}"), NULL);
    int ok = dvrip_ret(r) == 100;
    free(r);
    if (!ok) { dvrip_close(&D); return; }
    fprintf(stderr, "eventd: subscribed to Sofia's alarms (serial %s)\n", serial);
}

static void on_alarm(const char *body) {
    char ev[64] = "", st[16] = "";
    json_str(body, "Event", ev, sizeof ev);
    json_str(body, "Status", st, sizeof st);
    alarm_t *a = NULL;
    if (strstr(ev, "Human") || strstr(ev, "Person") || strstr(ev, "Ped")) a = &A[0];
    else if (strstr(ev, "Motion")) a = &A[1];
    fprintf(stderr, "eventd: %s %s\n", ev, st);
    if (!a) return;
    long t = now_ms();
    int was = active(a, t);
    a->held = !strcmp(st, "Start");
    a->last = t;
    reconcile();
    if (a == &A[0] && !was) publish_person_picture();  // after the state, so "on" is not late
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);
    int have_mqtt = read_conf();
    long next_dv = 0, next_mq = 0, next_ka = 0, next_ping = 0;
    for (;;) {
        long t = now_ms();
        if (D.fd < 0 && t >= next_dv) {
            dv_connect();
            next_dv = t + 5000;
            next_ka = t + 10000;
            if (!cfg.name[0]) snprintf(cfg.name, sizeof cfg.name, "Camera %s", serial + (strlen(serial) > 4 ? strlen(serial) - 4 : 0));
            snprintf(base, sizeof base, "icsee/%s", serial);
            snprintf(avail, sizeof avail, "%s/status", base);
        }
        // MQTT only after the first DVRIP login, which gives the serial for the topics.
        if (have_mqtt && mq < 0 && strcmp(serial, "unknown") && t >= next_mq) {
            mq_connect();
            next_mq = t + 10000;
            next_ping = t + 30000;
        }
        if (D.fd >= 0 && t >= next_ka) {
            if (dvrip_keepalive(&D)) dvrip_close(&D);
            next_ka = t + 10000;
        }
        if (mq >= 0 && t >= next_ping) {
            if (mqtt_ping(mq)) mq_drop();
            next_ping = t + 30000;
        }

        struct pollfd p[2] = {{.fd = D.fd, .events = POLLIN}, {.fd = mq, .events = POLLIN}};
        if (poll(p, 2, 1000) < 0 && errno != EINTR) continue;
        if (D.fd >= 0 && p[0].revents) {
            unsigned m;
            char *b = dvrip_recv(&D, &m, NULL);
            if (!b) { fprintf(stderr, "eventd: lost Sofia\n"); dvrip_close(&D); }
            else if (m == 1504) on_alarm(b);
            free(b);
        }
        if (mq >= 0 && p[1].revents) {
            char topic[128], payload[64];
            int r = mqtt_read(mq, topic, sizeof topic, payload, sizeof payload);
            if (r < 0) { fprintf(stderr, "eventd: lost MQTT\n"); mq_drop(); }
            else if (r == 1 && !strcmp(topic, "homeassistant/status") && !strcmp(payload, "online")) publish_discovery();
        }
        reconcile();  // also turns pulses off HOLD ms later
    }
}
