// A small DVRIP client for the add-ons that talk to the local Sofia (127.0.0.1:34567).
// Protocol as in custom_components/icsee_ptz/asyncio_dvrip.py. Login uses the add-ons account, or admin (sofia.h), so
// it follows the camera's password with nothing to set up.
//
//   dvrip_t d; dvrip_open(&d)            connect + login; 0 on success
//   dvrip_send(&d, MSG, json)            one request (seq is counted here); 0 on success
//   dvrip_recv(&d, &msg, &len)           one message body (malloc'ed, NUL-terminated) or NULL
//   dvrip_call(&d, MSG, json)            send + the reply to it (skips other messages, e.g. alarms)
//   dvrip_ret(body)                      the "Ret" code of a JSON body, or -1
//   dvrip_close(&d)
// The JSON bodies are built with "%S" in dvrip_fmt(): it becomes the session as "0x%08X".
#ifndef DVRIP_H
#define DVRIP_H
#include <arpa/inet.h>
#include <netinet/in.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include "sofia.h"

#define DVRIP_UNUSED __attribute__((unused))
#define DVRIP_MAXBODY (1024 * 1024)  // a snapshot is one message, up to a few hundred KB

typedef struct {
    int fd;
    uint32_t session, seq;
} dvrip_t;

static DVRIP_UNUSED int dvrip_readn(int fd, void *buf, size_t n) {
    uint8_t *p = buf;
    while (n) {
        ssize_t r = read(fd, p, n);
        if (r <= 0) return -1;
        p += r;
        n -= r;
    }
    return 0;
}

static DVRIP_UNUSED int dvrip_send(dvrip_t *d, unsigned msg, const char *json) {
    size_t jl = strlen(json), bl = jl + 2;
    uint8_t *p = calloc(20 + bl, 1);
    if (!p) return -1;
    p[0] = 255;
    uint32_t v[2] = {d->session, d->seq++};
    for (int k = 0; k < 2; k++)
        for (int i = 0; i < 4; i++) p[4 + 4 * k + i] = v[k] >> (8 * i);
    p[14] = msg;
    p[15] = msg >> 8;
    for (int i = 0; i < 4; i++) p[16 + i] = bl >> (8 * i);
    memcpy(p + 20, json, jl);
    p[20 + jl] = 0x0a;
    ssize_t w = write(d->fd, p, 20 + bl);
    free(p);
    return w == (ssize_t)(20 + bl) ? 0 : -1;
}

static DVRIP_UNUSED char *dvrip_recv(dvrip_t *d, unsigned *msg, size_t *len) {
    uint8_t h[20];
    if (dvrip_readn(d->fd, h, 20)) return NULL;
    uint32_t n = h[16] | h[17] << 8 | h[18] << 16 | (uint32_t)h[19] << 24;
    if (n > DVRIP_MAXBODY) return NULL;
    char *b = malloc(n + 1);
    if (!b) return NULL;
    if (n && dvrip_readn(d->fd, b, n)) { free(b); return NULL; }
    b[n] = 0;
    if (msg) *msg = h[14] | h[15] << 8;
    if (len) *len = n;
    return b;
}

static DVRIP_UNUSED int dvrip_ret(const char *body) {
    const char *p = body ? strstr(body, "\"Ret\"") : NULL;
    if (!p || !(p = strchr(p + 5, ':'))) return -1;
    return atoi(p + 1);
}

// printf into a static buffer, where "%S" is the session ("0x%08X").
static DVRIP_UNUSED const char *dvrip_fmt(dvrip_t *d, const char *fmt, ...) {
    static char out[2048];
    char f2[1024], ses[16];
    snprintf(ses, sizeof ses, "0x%08X", d->session);
    size_t j = 0;
    for (const char *p = fmt; *p && j + 12 < sizeof f2; p++) {
        if (p[0] == '%' && p[1] == 'S') { j += snprintf(f2 + j, sizeof f2 - j, "%s", ses); p++; }
        else f2[j++] = *p;
    }
    f2[j] = 0;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(out, sizeof out, f2, ap);
    va_end(ap);
    return out;
}

// Send a request and return the reply to it (message MSG + 1). Other messages that arrive first are dropped.
// Gives up after 50 other messages or 6 s in all, so a chatty or stuck peer cannot hold the caller for long.
static DVRIP_UNUSED char *dvrip_call(dvrip_t *d, unsigned msg, const char *json, size_t *len) {
    if (dvrip_send(d, msg, json)) return NULL;
    struct timeval t0, t;
    gettimeofday(&t0, NULL);
    for (int i = 0; i < 50; i++) {
        unsigned m;
        char *b = dvrip_recv(d, &m, len);
        if (!b || m == msg + 1) return b;
        free(b);
        gettimeofday(&t, NULL);
        if (t.tv_sec - t0.tv_sec > 6) break;
    }
    return NULL;
}

static DVRIP_UNUSED void dvrip_close(dvrip_t *d) {
    if (d->fd >= 0) close(d->fd);
    d->fd = -1;
}

// One DVRIP login with a given user and password hash. 0 on success.
static int dvrip_login_hash(dvrip_t *d, const char *user, const char *hash) {
    d->fd = -1;
    d->session = d->seq = 0;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    struct timeval tv = {5, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(34567)};
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(fd, (struct sockaddr *)&a, sizeof a)) { close(fd); return -1; }
    d->fd = fd;
    char json[256];
    snprintf(json, sizeof json,
             "{\"EncryptType\":\"MD5\",\"LoginType\":\"DVRIP-Web\",\"PassWord\":\"%s\",\"UserName\":\"%s\"}", hash, user);
    char *r = dvrip_call(d, 1000, json, NULL);
    int ret = dvrip_ret(r);
    const char *sid = r ? strstr(r, "\"SessionID\"") : NULL;
    if ((ret != 100 && ret != 515) || !sid || !(sid = strstr(sid + 11, "0x"))) { free(r); dvrip_close(d); return -1; }
    d->session = strtoul(sid, NULL, 16);
    free(r);
    return 0;
}

// With an admin session: make the add-ons account (sofia.h) if the account files have none. This is how the account
// comes back after a factory reset: admin then has no password, so the add-ons log in as admin and make it, before
// anybody sets a password. Its login hash is random. It is "Sharable": several add-ons are logged in at once (with
// false, Sofia lets in one session only, and the others get Ret 208). 0 if it was made.
static int dvrip_make_addons_account(dvrip_t *d) {
    char key[9];
    if (sofia_addons_key(key)) return -1;
    static const char ch[] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    unsigned char rnd[8];
    FILE *u = fopen("/dev/urandom", "r");
    if (!u) return -1;
    size_t got = fread(rnd, 1, sizeof rnd, u);
    fclose(u);
    if (got != sizeof rnd) return -1;
    for (int i = 0; i < 8; i++) key[i] = ch[rnd[i] % 62];
    key[8] = 0;
    // the admin group's rights: in the group object, "AuthorityList" comes before "Name" (sorted keys)
    char *g = dvrip_call(d, 1474, dvrip_fmt(d, "{\"Name\":\"Groups\",\"SessionID\":\"%S\"}"), NULL);
    const char *list = NULL, *end = NULL;
    for (const char *p = g; p && (p = strstr(p, "\"AuthorityList\"")); p += 15) {
        const char *b = strchr(p, '['), *e = b ? strchr(b, ']') : NULL;
        const char *nm = e ? strstr(e, "\"Name\"") : NULL, *close = e ? strchr(e, '}') : NULL;
        if (!nm || (close && close < nm)) continue;
        nm = strchr(nm + 6, '"');
        if (nm && !strncmp(nm, "\"admin\"", 7)) { list = b; end = e + 1; break; }
    }
    int ret = -1;
    if (list) {
        size_t n = (size_t)(end - list) + 512;
        char *json = malloc(n);
        if (json) {
            snprintf(json, n,
                     "{\"EncryptType\":\"MD5\",\"SessionID\":\"0x%08X\",\"User\":{\"AuthorityList\":%.*s,\"Group\":\"admin\","
                     "\"Memo\":\"" SOFIA_ADDONS_MEMO "%s\",\"Name\":\"" SOFIA_ADDONS_USER "\",\"Password\":\"%s\","
                     "\"Reserved\":false,\"Sharable\":true}}",
                     d->session, (int)(end - list), list, key, key);
            char *r = dvrip_call(d, 1482, json, NULL);
            ret = dvrip_ret(r) == 100 ? 0 : -1;
            fprintf(stderr, "add-ons account: %s (Ret %d)\n", ret ? "not made" : "made", dvrip_ret(r));
            free(r);
            free(json);
        }
    }
    free(g);
    return ret;
}

// Log in, trying the logins of sofia_logins() in order (sofia.h). 0 on success. Logged in as admin, it also makes
// the add-ons account if there is none.
static DVRIP_UNUSED int dvrip_open(dvrip_t *d) {
    sofia_login_t l[SOFIA_LOGINS];
    int n = sofia_logins(l);
    for (int i = 0; i < n; i++)
        if (!dvrip_login_hash(d, l[i].user, l[i].hash)) {
            sofia_login_worked(&l[i]);
            if (!strcmp(l[i].user, "admin")) dvrip_make_addons_account(d);
            return 0;
        }
    d->fd = -1;
    return -1;
}

// Keep a session alive (Sofia drops a silent one after about 20 s). Returns 0 if Sofia answered.
static DVRIP_UNUSED int dvrip_keepalive(dvrip_t *d) {
    return dvrip_send(d, 1006, dvrip_fmt(d, "{\"Name\":\"KeepAlive\",\"SessionID\":\"%S\"}"));
}

// One JPEG snapshot (malloc'ed) or NULL. Sofia answers OPSNAP with the bare JPEG as the message body.
static DVRIP_UNUSED uint8_t *dvrip_snap(dvrip_t *d, size_t *len) {
    char *b = dvrip_call(d, 1560, dvrip_fmt(d, "{\"Name\":\"OPSNAP\",\"SessionID\":\"%S\",\"OPSNAP\":{\"Channel\":0}}"), len);
    if (b && *len > 4 && (uint8_t)b[0] == 0xFF && (uint8_t)b[1] == 0xD8) return (uint8_t *)b;
    free(b);
    return NULL;
}
#endif
