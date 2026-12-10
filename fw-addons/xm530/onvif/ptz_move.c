// ptz_move: sends one PTZ command to the local Sofia over DVRIP (127.0.0.1:34567).
// onvif_simple_server runs it for every ONVIF PTZ request.
//   ptz_move -m left|right|up|down|in|out [-s SPEED]   start moving (SPEED 0..1)
//   ptz_move -m stop                                   stop
//   ptz_move -p N      go to preset N      ptz_move -S N   save preset N
// Login: the camera's own admin account (the hash Sofia keeps in /mnt/mtd/Config/Account1), so it follows the
// camera's password and needs nothing to be set up.
// Protocol as in custom_components/icsee_ptz/asyncio_dvrip.py.
#include <arpa/inet.h>
#include <math.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include "sofia.h"

#define PRESET_MOVE 65535  // "just start moving"
#define PRESET_STOP -1     // a move command with preset -1 stops the camera

static int fd;

static void put32(unsigned char *p, unsigned v) {
    p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24;
}

static int readn(void *buf, size_t n) {
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(fd, (char *)buf + got, n - got);
        if (r <= 0) return -1;
        got += r;
    }
    return 0;
}

// Sends one DVRIP message; returns the reply body (malloc'ed, NUL-terminated) or NULL.
static char *rpc(unsigned session, unsigned seq, unsigned msg, const char *json) {
    size_t jl = strlen(json), bl = jl + 2;
    unsigned char *pkt = calloc(20 + bl, 1);
    pkt[0] = 255;                       // head, version 0 = plain
    put32(pkt + 4, session);
    put32(pkt + 8, seq);
    pkt[14] = msg; pkt[15] = msg >> 8;
    put32(pkt + 16, bl);
    memcpy(pkt + 20, json, jl);
    pkt[20 + jl] = 0x0a;
    if (write(fd, pkt, 20 + bl) != (ssize_t)(20 + bl)) { free(pkt); return NULL; }
    free(pkt);
    unsigned char head[20];
    if (readn(head, 20)) return NULL;
    unsigned len = head[16] | head[17] << 8 | head[18] << 16 | (unsigned)head[19] << 24;
    if (len > 65536) return NULL;
    char *body = calloc(len + 1, 1);
    if (len && readn(body, len)) { free(body); return NULL; }
    return body;
}

int main(int argc, char **argv) {
    const char *mode = NULL;
    double speed = 0.5;
    int preset = PRESET_MOVE, set_preset = 0, goto_preset = 0, c;
    while ((c = getopt(argc, argv, "m:s:t:p:S:n:")) != -1) {
        if (c == 'm') mode = optarg;
        else if (c == 's') speed = atof(optarg);
        else if (c == 'p') { goto_preset = 1; preset = atoi(optarg); }
        else if (c == 'S') { set_preset = 1; preset = atoi(optarg); }
        // -t (stop type) and -n are accepted and ignored
    }

    const char *cmd = NULL;
    int step = (int)lround(fabs(speed) * 8);
    if (step < 1) step = 1;
    if (step > 8) step = 8;
    if (goto_preset) cmd = "GotoPreset";
    else if (set_preset) cmd = "SetPreset";
    else if (mode) {
        if (!strcmp(mode, "left")) cmd = "DirectionLeft";
        else if (!strcmp(mode, "right")) cmd = "DirectionRight";
        else if (!strcmp(mode, "up")) cmd = "DirectionUp";
        else if (!strcmp(mode, "down")) cmd = "DirectionDown";
        else if (!strcmp(mode, "in")) cmd = "ZoomTile";
        else if (!strcmp(mode, "out")) cmd = "ZoomWide";
        else if (!strcmp(mode, "stop")) { cmd = "DirectionUp"; preset = PRESET_STOP; step = 5; }
    }
    if (!cmd) { fprintf(stderr, "usage: ptz_move -m left|right|up|down|in|out|stop [-s N] | -p N | -S N\n"); return 1; }

    char h[3][9], json[768];
    int n = sofia_admin_hashes(h);    // sofia.h: the account file's hash, then the add-ons password's
    if (!n) { fprintf(stderr, "no admin password hash to try\n"); return 5; }
    char *r = NULL, *sid = NULL;
    fd = -1;
    for (int i = 0; i < n && !sid; i++) {
        if (fd >= 0) close(fd);
        fd = socket(AF_INET, SOCK_STREAM, 0);
        struct timeval tv = {3, 0};
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(34567)};
        a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (connect(fd, (struct sockaddr *)&a, sizeof a)) { perror("connect"); return 2; }
        snprintf(json, sizeof json,
                 "{\"EncryptType\":\"MD5\",\"LoginType\":\"DVRIP-Web\",\"PassWord\":\"%s\",\"UserName\":\"admin\"}", h[i]);
        free(r);
        r = rpc(0, 0, 1000, json);
        char *rp = r ? strstr(r, "\"Ret\"") : NULL;    // a refused login also has a SessionID: check Ret
        int lret = rp && (rp = strchr(rp + 5, ':')) ? atoi(rp + 1) : -1;
        sid = (lret == 100 || lret == 515) ? strstr(r, "\"SessionID\"") : NULL;
        if (sid && !(sid = strstr(sid + 11, "0x"))) sid = NULL;
        if (sid) sofia_hash_worked(h[i]);
    }
    if (!sid) { fprintf(stderr, "login failed: %s\n", r ? r : "no reply"); return 3; }
    unsigned session = strtoul(sid, NULL, 16);
    free(r);

    snprintf(json, sizeof json,
             "{\"Name\":\"OPPTZControl\",\"SessionID\":\"0x%08X\",\"OPPTZControl\":{\"Command\":\"%s\","
             "\"Parameter\":{\"AUX\":{\"Number\":0,\"Status\":\"On\"},\"Channel\":0,\"MenuOpts\":\"Enter\","
             "\"Pattern\":\"Start\",\"Preset\":%d,\"Step\":%d,\"Tour\":0}}}",
             session, cmd, preset, step);
    r = rpc(session, 1, 1400, json);
    int ret = -1;  // "Ret" : 100 (spacing differs between firmwares); 100 and 515 are success codes
    char *rp = r ? strstr(r, "\"Ret\"") : NULL;
    if (rp && (rp = strchr(rp + 5, ':'))) ret = atoi(rp + 1);
    int ok = ret == 100 || ret == 515;
    if (!ok) fprintf(stderr, "ptz failed: %s\n", r ? r : "no reply");
    free(r);
    close(fd);
    return ok ? 0 : 4;
}
