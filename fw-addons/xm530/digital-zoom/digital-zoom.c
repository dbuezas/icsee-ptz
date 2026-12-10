// digital-zoom: live digital zoom for the X2C-WR in full-sensor-view mode 720 (README.md).
//   digital-zoom           print the wanted zoom as JSON
//   digital-zoom Z [CX CY] want zoom Z (1..1.5), centered at CX,CY (0..1, default 0.5): saved in /var/digital-zoom, applied now
//   digital-zoom -d        daemon: every 0.5 s, puts the chip back to what /var/digital-zoom wants (reconcile). It also
//                          watches the DVRIP requests that reach Sofia (port 34567, read-only packet socket): PTZ
//                          ZoomTile / ZoomWide zoom in / out until the next PTZ command (the stop), so the zoom buttons
//                          of any app work. ZOOM_DEBUG=1 prints every PTZ command it sees.
// /var/digital-zoom (RAM) is the only truth. The chip is driven toward it; after a reboot the zoom is 1 again.
// The main stream is the VI channel 0 scaler output (1920x1080 sensor -> 1280x720). Zoom = scale to a bigger size
// (up to 1920x1080, no scaling) and crop 1280x720 out of it. Registers decoded from vi.ko (vi_set_chn_attr).
#include <arpa/inet.h>
#include <fcntl.h>
#include <linux/filter.h>
#include <linux/if_packet.h>
#include <net/ethernet.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define WANT "/var/digital-zoom"
#define PHYS 0x34000000UL  // VI + ISP registers (vi.ko ioremaps 0x34000000, 1 MB)
#define ISP_IN_H 0x2530    // ISP input height, width: 1088, 1920 only with the whole sensor (full-sensor-view mode 720)
#define ISP_IN_W 0x2534
#define SCALER 0x80004     // chn 0 scaler: H then W, each [dst-1, src-1, q, rem, recip, flag]
#define CROP 0x81000       // chn 0 crop, in scaled pixels: x0, x1, y0, y1 (+0x10: the scaled width)
#define OUT_W 1280
#define OUT_H 720
#define ZMAX 1.5

static volatile uint32_t *R;
#define REG(o) R[(o) / 4]

// One scaler axis, as vi_set_chn_attr computes it.
static void axis(unsigned src, unsigned dst, uint32_t *w) {
    if (dst >= src) {  // no scaling
        uint32_t b[6] = {1024, 1024, 1, 0, 256, 1};
        memcpy(w, b, sizeof b);
        return;
    }
    unsigned s = src - 1, d = dst - 1, a = s, b = d;
    while (b) { unsigned t = a % b; a = b; b = t; }
    s /= a; d /= a;
    if (s <= 1024) {
        unsigned k = 1024 / s;
        s *= k; d *= k;
        if (s < 1024) { s *= 2; d *= 2; }
    }
    unsigned rc = (d / 2 + 0x40000) / d;
    w[0] = d; w[1] = s; w[2] = s / d; w[3] = s % d; w[4] = rc; w[5] = d * rc <= 0x40000;
}

typedef struct { double z, x, y; } want_t;

static void clamp(want_t *w) {
    if (!(w->z >= 1)) w->z = 1;
    if (w->z > ZMAX) w->z = ZMAX;
    if (!(w->x >= 0)) w->x = 0;
    if (w->x > 1) w->x = 1;
    if (!(w->y >= 0)) w->y = 0;
    if (w->y > 1) w->y = 1;
}

static want_t read_want(void) {
    want_t w = {1, .5, .5};
    FILE *f = fopen(WANT, "r");
    if (f) { if (fscanf(f, "%lf %lf %lf", &w.z, &w.x, &w.y) < 1) w.z = 1; fclose(f); }
    clamp(&w);
    return w;
}

static int lim(int v, int hi) { return v < 0 ? 0 : v > hi ? hi : v; }

// The 16 register words that this want means.
static void derive(want_t w, uint32_t *v) {
    int W = 2 * (int)lround(OUT_W / 2 * w.z), H = 2 * (int)lround(OUT_H / 2 * w.z);
    int x0 = lim(2 * (int)lround((W * w.x - OUT_W / 2) / 2), W - OUT_W);
    int y0 = lim(2 * (int)lround((H * w.y - OUT_H / 2) / 2), H - OUT_H);
    axis(1080, H, v);
    axis(1920, W, v + 6);
    v[12] = x0; v[13] = x0 + OUT_W; v[14] = y0; v[15] = y0 + OUT_H;
}

// Only with the whole sensor going to a 1280x720 main stream. Anything else (another mode, another camera): hands off.
static int sane(void) {
    return REG(ISP_IN_W) == 1920 && REG(ISP_IN_H) == 1088 && REG(CROP + 4) - REG(CROP) == OUT_W &&
           REG(CROP + 12) - REG(CROP + 8) == OUT_H;
}

// Drive the chip toward the want. 1 changed, 0 already there, -1 not mode 720.
static int reconcile(want_t w) {
    if (!sane()) return -1;
    uint32_t v[16];
    derive(w, v);
    int changed = 0;
    for (int i = 0; i < 12; i++) if (REG(SCALER + 4 * i) != v[i]) { REG(SCALER + 4 * i) = v[i]; changed = 1; }
    for (int i = 0; i < 4; i++) if (REG(CROP + 4 * i) != v[12 + i]) { REG(CROP + 4 * i) = v[12 + i]; changed = 1; }
    return changed;
}

static void save_want(want_t w) {
    FILE *f = fopen(WANT ".tmp", "w");
    if (!f) { perror(WANT); return; }
    fprintf(f, "%.3f %.3f %.3f\n", w.z, w.x, w.y);
    fclose(f);
    rename(WANT ".tmp", WANT);
}

static long long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

// The value after "key" in a JSON text: a string (copied to out) or a number (returned).
static long json_val(const char *j, const char *key, char *out, size_t max) {
    const char *p = strstr(j, key);
    if (!p) return -9999;
    p = strchr(p + strlen(key), ':');
    if (!p) return -9999;
    while (*++p == ' ') {}
    if (*p == '"' && out) {
        size_t n = strcspn(p + 1, "\"");
        if (n >= max) n = max - 1;
        memcpy(out, p + 1, n);
        out[n] = 0;
        return 0;
    }
    return strtol(p, NULL, 10);
}

// One DVRIP request seen on its way to Sofia. Sets *dir (+1 in, -1 out, 0 stop) and *step when it is a PTZ command.
static int ptz_seen(const char *pl, size_t n, int *dir, int *step) {
    char buf[1500], cmd[32] = "";
    if (n >= sizeof buf) n = sizeof buf - 1;
    for (size_t i = 0; i < n; i++) buf[i] = pl[i] ? pl[i] : ' ';  // the 20-byte header has zeros
    buf[n] = 0;
    char *j = strstr(buf, "\"OPPTZControl\"");
    if (!j || json_val(j, "\"Command\"", cmd, sizeof cmd) < 0 || !*cmd) return 0;
    long preset = json_val(j, "\"Preset\"", NULL, 0), st = json_val(j, "\"Step\"", NULL, 0);
    if (getenv("ZOOM_DEBUG")) fprintf(stderr, "digital-zoom: PTZ %s preset %ld step %ld\n", cmd, preset, st);
    *step = st >= 1 && st <= 8 ? (int)st : 5;
    *dir = preset == -1 ? 0 : !strcmp(cmd, "ZoomTile") ? 1 : !strcmp(cmd, "ZoomWide") ? -1 : 0;
    return 1;
}

// A packet socket that sees TCP to port 34567 (Sofia's DVRIP), on every interface. -1 if not possible.
static int dvrip_watch(void) {
    int s = socket(AF_PACKET, SOCK_DGRAM, htons(ETH_P_IP));
    if (s < 0) { perror("digital-zoom: packet socket"); return -1; }
    struct sock_filter f[] = {  // in the kernel: only unfragmented TCP to port 34567 wakes me up
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 9),        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 6, 0, 6),
        BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 6),        BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, 0x1fff, 4, 0),
        BPF_STMT(BPF_LDX | BPF_B | BPF_MSH, 0),       BPF_STMT(BPF_LD | BPF_H | BPF_IND, 2),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 34567, 0, 1), BPF_STMT(BPF_RET | BPF_K, 2048),
        BPF_STMT(BPF_RET | BPF_K, 0),
    };
    struct sock_fprog fp = {sizeof f / sizeof f[0], f};
    if (setsockopt(s, SOL_SOCKET, SO_ATTACH_FILTER, &fp, sizeof fp)) { perror("digital-zoom: filter"); close(s); return -1; }
    return s;
}

// A PTZ command in an IPv4 packet: 1 if one was seen (and *dir, *step set).
static int packet(int s, int *dir, int *step) {
    unsigned char p[2048];
    struct sockaddr_ll a;
    socklen_t al = sizeof a;
    ssize_t n = recvfrom(s, p, sizeof p, MSG_DONTWAIT, (struct sockaddr *)&a, &al);
    if (n < 40 || a.sll_pkttype == PACKET_OUTGOING || (p[0] >> 4) != 4 || p[9] != 6) return 0;  // IPv4 TCP, in only
    size_t ih = (p[0] & 15) * 4, tot = (size_t)p[2] << 8 | p[3];
    if (tot > (size_t)n) tot = n;
    if (ih + 20 > tot || (p[ih + 2] << 8 | p[ih + 3]) != 34567) return 0;
    size_t th = (p[ih + 12] >> 4) * 4;
    if (ih + th >= tot) return 0;
    return ptz_seen((const char *)p + ih + th, tot - ih - th, dir, step);
}

static void print(want_t w, int st) {
    printf("{\"ok\":%s,\"z\":%.3f,\"x\":%.3f,\"y\":%.3f,\"max\":%.1f%s}\n", st < 0 ? "false" : "true", w.z, w.x, w.y,
           ZMAX, st < 0 ? ",\"err\":\"not full-sensor-view mode 720\"" : "");
}

int main(int argc, char **argv) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) { perror("/dev/mem"); return 1; }
    R = mmap(0, 0x82000, PROT_READ | PROT_WRITE, MAP_SHARED, fd, PHYS);
    if (R == MAP_FAILED) { perror("mmap"); return 1; }
    if (argc > 1 && !strcmp(argv[1], "-d")) {
        int s = dvrip_watch(), dir = 0, step = 5, said = 0;
        long long until = 0, next = 0;  // a zoom move stops by itself after 20 s if its stop never comes
        for (;;) {
            long long t = now_ms();
            struct pollfd pf = {s, POLLIN, 0};
            poll(&pf, s < 0 ? 0 : 1, next > t ? (int)(next - t) : 0);
            int d, st;
            if (pf.revents & POLLIN)
                while (packet(s, &d, &st)) { dir = d; step = st; until = now_ms() + 20000; next = 0; }
            if ((t = now_ms()) < next) continue;
            // a tick: move the zoom one step if a zoom move is on, then put the chip where /var/digital-zoom says
            next = t + (dir ? 100 : 500);
            want_t w = read_want();
            if (dir && t > until) dir = 0;
            if (dir) {
                double z = w.z + dir * 0.005 * step;
                w.z = z;
                clamp(&w);
                if (w.z != z) dir = 0;  // reached 1 or the max
                save_want(w);
            }
            int r = reconcile(w);
            if (r < 0 && !said) { fprintf(stderr, "digital-zoom: not full-sensor-view mode 720 (yet), waiting\n"); said = 1; }
            if (r >= 0) said = 0;
        }
    }
    want_t w = read_want();
    if (argc > 1) {
        w.z = atof(argv[1]);
        if (argc > 3) { w.x = atof(argv[2]); w.y = atof(argv[3]); }
        clamp(&w);
        save_want(w);
    }
    int st = reconcile(w);
    print(w, st);
    return st < 0;
}
