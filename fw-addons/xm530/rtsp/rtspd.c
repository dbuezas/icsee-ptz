// rtspd: a tiny RTSP server that relays the camera's own video. This firmware's Sofia has no RTSP server.
// It reads the video from Sofia over DVRIP (127.0.0.1:34567, the same stream the iCSee app and Home
// Assistant use) and sends it to RTSP clients as RTP (H.264 or H.265, plus G.711 A-law audio when the stream has it).
//
//   rtspd [PORT]                  default port 554
//   rtsp://IP:554/user=U&password=P&channel=1&stream=0.sdp?real_stream     main stream
//                                                         stream=1         sub stream
// Same URL shape as the stock XM cameras. With a password set for the add-ons (see addon_pass() in sofia.h) U must be
// admin and P that password; with none, any U and P are accepted. It has nothing to do with the iCSee password.
// Towards Sofia it logs in with the camera's own admin hash.
// One DVRIP connection per stream, opened on the first PLAY and closed 10 s after the last client leaves.
// Single thread, poll() loop. RTP goes over TCP (interleaved on the RTSP connection) or over UDP
// (server ports 5004 for RTP and 5005 for RTCP). The client picks one in SETUP.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include "sofia.h"
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#define DVRIP_PORT 34567
#define MAXCLI 6
#define MAXFRAME (192 * 1024)  // a bigger frame is dropped
#define MTU 1400               // RTP payload bytes per packet
#define IDLE_STOP 10           // seconds a stream stays open after its last client
#define MAXNAL 128
#define RTP_PORT 5004    // UDP: RTP goes out from here, RTCP comes in on RTP_PORT + 1
#define UDP_IDLE 90      // seconds without any sign of life from a UDP client

typedef struct {
    const char *name;  // StreamType for DVRIP
    int fd;            // DVRIP socket, -1 if closed
    uint32_t session, seq; // DVRIP login session and next sequence number on fd
    time_t idle_since, last_rx, last_try;
    uint8_t *frame;
    size_t flen;
    long fwant;        // payload bytes still to come for the frame being read; 0 = at a frame start
    int fkind;         // 'I', 'P', 0 = skip this one (audio, info)
    int fmedia, codec; // codec: 2 = H.264, 3 = H.265
    int w, h;          // picture size, from the key frame header
    int have_params;
    int audio_checked; // 1 once DESCRIBE has waited long enough to know whether the stream has audio
    int audio;         // 1 once G.711 A-law (media 14, 8 kHz) audio was seen on this stream
    char vps[200], sps[400], pps[200];
    uint8_t sps_raw[4];
} stream_t;

typedef struct {
    int fd, authed, stream, setup, playing, need_key, ch;
    int udp;                  // 1 = RTP goes to raddr over UDP, 0 = interleaved on fd
    struct sockaddr_in raddr; // UDP: the client's RTP address
    time_t last_act;          // last request or RTCP report from this client
    uint8_t in[4096];
    size_t inlen;
    uint16_t seq;
    uint32_t ssrc;
    char sess[16];
    // The audio track (trackID=1), optional: PCMA, payload type 8, 320 samples per packet.
    int a_setup, a_ch, a_udp;
    struct sockaddr_in a_raddr;
    uint16_t a_seq;
    uint32_t a_ssrc, a_ts;
} client_t;

static stream_t S[2] = {{.name = "Main", .fd = -1}, {.name = "Extra1", .fd = -1}};
static client_t C[MAXCLI];
static int us_rtp = -1, us_rtcp = -1;  // UDP sockets, -1 if they could not be opened

static long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000L + t.tv_nsec / 1000000L;
}
static void put32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static uint32_t get32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

static int readn(int fd, void *buf, size_t n) {
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(fd, (char *)buf + got, n - got);
        if (r <= 0) return -1;
        got += r;
    }
    return 0;
}

// Write all of the iovecs, even after partial writes. -1 on error or when the 500 ms send timeout hits.
static int writev_all(int fd, struct iovec *v, int n) {
    while (n > 0) {
        ssize_t w = writev(fd, v, n);
        if (w <= 0) return -1;
        while (n > 0 && (size_t)w >= v->iov_len) { w -= v->iov_len; v++; n--; }
        if (n > 0) { v->iov_base = (char *)v->iov_base + w; v->iov_len -= w; }
    }
    return 0;
}

// ---- DVRIP client ----

static int dvrip_send_to(int fd, uint32_t session, uint32_t seq, unsigned msg, const char *json, int stream) {
    size_t jl = strlen(json), bl = jl + 2;
    uint8_t *p = calloc(20 + bl, 1);
    p[0] = 255;
    p[13] = stream;  // byte 12 = channel (0), byte 13 = stream (0 Main, 1 Extra)
    put32(p + 4, session);
    put32(p + 8, seq);
    p[14] = msg; p[15] = msg >> 8;
    put32(p + 16, bl);
    memcpy(p + 20, json, jl);
    p[20 + jl] = 0x0a;
    int r = write(fd, p, 20 + bl) == (ssize_t)(20 + bl) ? 0 : -1;
    free(p);
    return r;
}

static int dvrip_send(int fd, uint32_t session, uint32_t seq, unsigned msg, const char *json) {
    return dvrip_send_to(fd, session, seq, msg, json, 0);
}

static char *dvrip_reply(int fd) {  // one reply body (malloc'ed) or NULL
    uint8_t h[20];
    if (readn(fd, h, 20)) return NULL;
    uint32_t len = get32(h + 16);
    if (len > 65536) return NULL;
    char *b = calloc(len + 1, 1);
    if (len && readn(fd, b, len)) { free(b); return NULL; }
    return b;
}

static int ret_ok(const char *r) {
    const char *p = r ? strstr(r, "\"Ret\"") : NULL;
    if (!p || !(p = strchr(p + 5, ':'))) return 0;
    int v = atoi(p + 1);
    return v == 100 || v == 515;
}

static void stream_close(stream_t *s) {
    if (s->fd >= 0) close(s->fd);
    s->fd = -1;
    free(s->frame);
    s->frame = NULL;
    s->flen = 0; s->fwant = 0; s->fkind = 0;
    for (int i = 0; i < MAXCLI; i++)
        if (C[i].fd >= 0 && C[i].stream == (int)(s - S)) C[i].need_key = 1;
}

// Connect to Sofia on loopback and log in with one user and password hash. The socket, or -1; *session is set.
static int stream_login(const sofia_login_t *l, uint32_t *session) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    struct timeval tv = {3, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(DVRIP_PORT)};
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(fd, (struct sockaddr *)&a, sizeof a)) { close(fd); return -1; }
    char json[256];
    snprintf(json, sizeof json, "{\"EncryptType\":\"MD5\",\"LoginType\":\"DVRIP-Web\",\"PassWord\":\"%s\",\"UserName\":\"%s\"}", l->hash, l->user);
    char *r = dvrip_send(fd, 0, 0, 1000, json) ? NULL : dvrip_reply(fd);
    const char *sid = r ? strstr(r, "\"SessionID\"") : NULL;
    if (!ret_ok(r) || !sid || !(sid = strstr(sid + 11, "0x"))) { free(r); close(fd); return -1; }
    *session = strtoul(sid, NULL, 16);
    free(r);
    return fd;
}

static int stream_open(stream_t *s) {
    s->last_try = time(NULL);
    char json[512];
    sofia_login_t l[SOFIA_LOGINS];
    uint32_t session = 0;
    int fd = -1, n = sofia_logins(l);    // the add-ons account, or admin (sofia.h)
    for (int i = 0; i < n && fd < 0; i++)
        if ((fd = stream_login(&l[i], &session)) >= 0) sofia_login_worked(&l[i]);
    if (fd < 0) return -1;

    char *r;
    snprintf(json, sizeof json, "{\"Name\":\"OPMonitor\",\"SessionID\":\"0x%08X\",\"OPMonitor\":{\"Action\":\"Claim\","
             "\"Parameter\":{\"Channel\":0,\"CombinMode\":\"NONE\",\"StreamType\":\"%s\",\"TransMode\":\"TCP\"}}}", session, s->name);
    r = dvrip_send(fd, session, 1, 1413, json) ? NULL : dvrip_reply(fd);
    int ok = ret_ok(r);
    free(r);
    if (!ok) { close(fd); return -1; }
    snprintf(json, sizeof json, "{\"Name\":\"OPMonitor\",\"SessionID\":\"0x%08X\",\"OPMonitor\":{\"Action\":\"Start\","
             "\"Parameter\":{\"Channel\":0,\"CombinMode\":\"NONE\",\"StreamType\":\"%s\",\"TransMode\":\"TCP\"}}}", session, s->name);
    if (dvrip_send(fd, session, 2, 1410, json)) { close(fd); return -1; }

    s->frame = malloc(MAXFRAME);
    s->flen = 0; s->fwant = 0; s->fkind = 0;
    s->last_rx = time(NULL);
    s->idle_since = 0;
    s->fd = fd;
    s->session = session;
    s->seq = 3;
    for (int i = 0; i < MAXCLI; i++)
        if (C[i].fd >= 0 && C[i].stream == (int)(s - S)) C[i].need_key = 1;
    return 0;
}

// A client joins a stream that is already running: ask Sofia for a key frame now (DVRIP 1562 OPForceIframe,
// sent on the video connection itself), so it does not wait for the next one (up to a whole GOP).
// Sofia answers with msg 1563, which stream_pump skips.
static void stream_force_key(stream_t *s) {
    char json[96];
    snprintf(json, sizeof json, "{\"Name\":\"OPForceIframe\",\"SessionID\":\"0x%08X\"}", s->session);
    dvrip_send_to(s->fd, s->session, s->seq++, 1562, json, (int)(s - S));
}

// ---- Annex-B NAL units ----

static const uint8_t *find_sc(const uint8_t *p, const uint8_t *e) {  // next 00 00 01
    for (; p + 3 <= e; p++)
        if (p[0] == 0 && p[1] == 0 && p[2] == 1) return p;
    return NULL;
}

typedef struct { const uint8_t *p; size_t n; } nal_t;

static int split_nals(const uint8_t *d, size_t n, nal_t *out) {
    const uint8_t *e = d + n, *sc = find_sc(d, e);
    int k = 0;
    while (sc && k < MAXNAL) {
        const uint8_t *nal = sc + 3, *nx = find_sc(nal, e), *end = nx ? nx : e;
        while (end > nal && end[-1] == 0) end--;  // zero of the next 4-byte start code
        if (end - nal >= 2) { out[k].p = nal; out[k].n = end - nal; k++; }
        sc = nx;
    }
    return k;
}

static void b64(const uint8_t *s, size_t n, char *o, size_t max) {
    static const char t[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t j = 0;
    for (size_t i = 0; i < n && j + 5 < max; i += 3) {
        uint32_t v = s[i] << 16 | (i + 1 < n ? s[i + 1] << 8 : 0) | (i + 2 < n ? s[i + 2] : 0);
        o[j++] = t[v >> 18 & 63]; o[j++] = t[v >> 12 & 63];
        o[j++] = i + 1 < n ? t[v >> 6 & 63] : '='; o[j++] = i + 2 < n ? t[v & 63] : '=';
    }
    o[j] = 0;
}

static void extract_params(stream_t *s, const nal_t *nals, int k) {
    int v = 0, sp = 0, pp = 0;
    for (int i = 0; i < k; i++) {
        int t = s->codec == 3 ? (nals[i].p[0] >> 1) & 63 : nals[i].p[0] & 31;
        int isv = s->codec == 3 && t == 32, iss = t == (s->codec == 3 ? 33 : 7), isp = t == (s->codec == 3 ? 34 : 8);
        if (isv && !v) { b64(nals[i].p, nals[i].n, s->vps, sizeof s->vps); v = 1; }
        if (iss && !sp) { b64(nals[i].p, nals[i].n, s->sps, sizeof s->sps); sp = 1;
                          if (nals[i].n >= 4) memcpy(s->sps_raw, nals[i].p, 4); }
        if (isp && !pp) { b64(nals[i].p, nals[i].n, s->pps, sizeof s->pps); pp = 1; }
    }
    if (sp && pp && (v || s->codec != 3)) s->have_params = 1;
}

// ---- RTP out ----

// One RTP packet to a client: video (payload type 96) or, with audio=1, its audio track (payload type 8).
static int rtp_pkt(client_t *c, int audio, uint32_t ts, int marker, const uint8_t *h, size_t hn, const uint8_t *d, size_t dn) {
    uint8_t hd[16];
    size_t pl = 12 + hn + dn;
    uint16_t seq = audio ? c->a_seq++ : c->seq++;
    uint32_t ssrc = audio ? c->a_ssrc : c->ssrc;
    hd[0] = '$'; hd[1] = audio ? c->a_ch : c->ch; hd[2] = pl >> 8; hd[3] = pl;
    hd[4] = 0x80; hd[5] = (audio ? 8 : 96) | (marker ? 0x80 : 0);
    hd[6] = seq >> 8; hd[7] = seq;
    hd[8] = ts >> 24; hd[9] = ts >> 16; hd[10] = ts >> 8; hd[11] = ts;
    hd[12] = ssrc >> 24; hd[13] = ssrc >> 16; hd[14] = ssrc >> 8; hd[15] = ssrc;
    if (audio ? c->a_udp : c->udp) {  // a lost datagram is the client's problem; a refused one (ICMP) is not an error here
        static int burst;
        struct sockaddr_in *to = audio ? &c->a_raddr : &c->raddr;
        struct iovec u[3] = {{hd + 4, 12}, {(void *)h, hn}, {(void *)d, dn}};
        struct msghdr m = {.msg_name = to, .msg_namelen = sizeof *to, .msg_iov = u, .msg_iovlen = 3};
        sendmsg(us_rtp, &m, 0);
        if (!audio && ++burst % 8 == 0) usleep(2000);  // a key frame is ~70 packets: do not send them all in one burst
        return 0;
    }
    struct iovec v[3] = {{hd, 16}, {(void *)h, hn}, {(void *)d, dn}};
    return writev_all(c->fd, v, 3);
}

static int rtp_send(client_t *c, uint32_t ts, int marker, const uint8_t *h, size_t hn, const uint8_t *d, size_t dn) {
    return rtp_pkt(c, 0, ts, marker, h, hn, d, dn);
}

static int send_nal(client_t *c, const stream_t *s, uint32_t ts, const nal_t *nl, int last) {
    const uint8_t *n = nl->p;
    size_t len = nl->n;
    if (len <= MTU) return rtp_send(c, ts, last, NULL, 0, n, len);
    uint8_t fu[3];
    size_t hn, skip;
    uint8_t type;
    if (s->codec == 3) {  // RFC 7798 fragmentation unit
        fu[0] = (n[0] & 0x81) | (49 << 1); fu[1] = n[1]; type = (n[0] >> 1) & 63; hn = 3; skip = 2;
    } else {              // RFC 6184 FU-A
        fu[0] = (n[0] & 0xE0) | 28; type = n[0] & 31; hn = 2; skip = 1;
    }
    const uint8_t *d = n + skip;
    size_t left = len - skip;
    for (int first = 1; left;) {
        size_t cnt = left > MTU - hn ? MTU - hn : left;
        fu[hn - 1] = type | (first ? 0x80 : 0) | (cnt == left ? 0x40 : 0);
        if (rtp_send(c, ts, last && cnt == left, fu, hn, d, cnt)) return -1;
        d += cnt; left -= cnt; first = 0;
    }
    return 0;
}

static void client_drop(client_t *c) {
    if (c->fd >= 0) close(c->fd);
    c->fd = -1;
}

static void deliver(stream_t *s) {
    uint32_t ts = (uint32_t)(now_ms() * 90);
    nal_t nals[MAXNAL];
    int k = split_nals(s->frame, s->flen, nals);
    if (!k) return;
    if (s->fkind == 'I') extract_params(s, nals, k);
    for (int i = 0; i < MAXCLI; i++) {
        client_t *c = &C[i];
        if (c->fd < 0 || !c->playing || c->stream != (int)(s - S)) continue;
        if (c->need_key) { if (s->fkind != 'I') continue; c->need_key = 0; }
        for (int j = 0; j < k; j++)
            if (send_nal(c, s, ts, &nals[j], j == k - 1)) { client_drop(c); break; }
    }
}

// One audio packet from Sofia (G.711 A-law, 8 kHz, normally 320 bytes = 40 ms) to every client that set up the audio track.
static void deliver_audio(stream_t *s, const uint8_t *d, size_t n) {
    if (n == 0 || n > MTU) return;
    for (int i = 0; i < MAXCLI; i++) {
        client_t *c = &C[i];
        if (c->fd < 0 || !c->playing || !c->a_setup || c->need_key || c->stream != (int)(s - S)) continue;
        if (rtp_pkt(c, 1, c->a_ts, 0, NULL, 0, d, n)) client_drop(c);
        c->a_ts += n;  // one sample per byte
    }
}

// One DVRIP packet from Sofia. A frame arrives in several packets; the first starts with a frame header.
static int stream_pump(stream_t *s) {
    static uint8_t pk[70000];
    uint8_t h[20];
    if (readn(s->fd, h, 20)) return -1;
    uint32_t len = get32(h + 16);
    if (len > sizeof pk || readn(s->fd, pk, len)) return -1;
    s->last_rx = time(NULL);
    if ((h[14] | h[15] << 8) != 1412) return 0;  // not media (e.g. the 1563 reply to OPForceIframe)
    size_t off = 0;
    if (s->fwant == 0) {
        if (len < 8) return 0;
        uint32_t t = pk[0] << 24 | pk[1] << 16 | pk[2] << 8 | pk[3];
        if (t == 0x1FC && len >= 16) {
            s->fmedia = pk[4]; s->fkind = 'I'; s->fwant = get32(pk + 12); off = 16;
            s->w = pk[6] * 8; s->h = pk[7] * 8;
            if (s->fmedia == 2 || s->fmedia == 3) s->codec = s->fmedia;
        } else if (t == 0x1FD) {
            s->fkind = 'P'; s->fwant = get32(pk + 4); off = 8;
        } else if (t == 0x1FA && pk[4] == 14 && pk[5] == 2 && (size_t)(pk[6] | pk[7] << 8) == len - 8) {
            s->audio = 1;                       // whole audio frame in this packet: G.711 A-law at 8 kHz
            deliver_audio(s, pk + 8, len - 8);
            return 0;
        } else if (t == 0x1FA || t == 0x1F9) {
            s->fkind = 0; s->fwant = pk[6] | pk[7] << 8; off = 8;
        } else {
            return 0;  // a JSON reply or something else: not media
        }
        s->flen = 0;
        if (s->fwant <= 0) { s->fwant = 0; return 0; }
        if (s->fwant > MAXFRAME) s->fkind = 0;  // too big: read it and drop it
    }
    size_t n = len - off;
    if (s->fkind && s->flen + n <= MAXFRAME) { memcpy(s->frame + s->flen, pk + off, n); s->flen += n; }
    s->fwant -= n;
    if (s->fwant <= 0) {
        s->fwant = 0;
        if (s->fkind && (s->codec == 2 || s->codec == 3)) deliver(s);
        s->fkind = 0;
    }
    return 0;
}

// Wait up to 6 s for the first key frame, to learn the stream's parameters.
static int ensure_params(stream_t *s) {
    if (s->have_params && (s->audio || s->audio_checked)) return 1;
    if (s->fd < 0 && stream_open(s)) return 0;
    long end = now_ms() + 6000, audio_end = 0;
    while (now_ms() < end) {
        if (s->have_params) {  // the key frame came first; audio packets follow within a frame or two
            if (s->audio) break;
            if (!audio_end) audio_end = now_ms() + 1500;
            else if (now_ms() >= audio_end) break;
        }
        struct pollfd p = {s->fd, POLLIN, 0};
        if (poll(&p, 1, 200) > 0 && stream_pump(s)) { stream_close(s); return 0; }
    }
    if (s->have_params) s->audio_checked = 1;
    return s->have_params;
}

// ---- RTSP ----

static void reply(client_t *c, int code, const char *text, const char *cseq, const char *extra, const char *body) {
    char h[1024], pad[2] = "";
    int n = snprintf(h, sizeof h, "RTSP/1.0 %d %s\r\nCSeq: %s\r\n%s", code, text, cseq, extra);
    if (body) n += snprintf(h + n, sizeof h - n, "Content-Type: application/sdp\r\nContent-Length: %zu\r\n", strlen(body));
    n += snprintf(h + n, sizeof h - n, "\r\n");
    struct iovec v[2] = {{h, n}, {(void *)(body ? body : pad), body ? strlen(body) : 0}};
    if (writev_all(c->fd, v, 2)) client_drop(c);
}

static const char *header(const char *req, const char *name) {  // pointer to the value, or NULL
    size_t nl = strlen(name);
    for (const char *l = strstr(req, "\r\n"); l; l = strstr(l + 2, "\r\n"))
        if (!strncasecmp(l + 2, name, nl) && l[2 + nl] == ':') return l + 3 + nl + strspn(l + 3 + nl, " ");
    return NULL;
}

static int url_field(const char *url, const char *key, char *out, size_t max) {  // value of "key=" up to & . ? /
    const char *p = strstr(url, key);
    if (!p) return 0;
    p += strlen(key);
    size_t n = strcspn(p, "&?/");
    if (n >= max) n = max - 1;
    memcpy(out, p, n);
    out[n] = 0;
    return 1;
}

static void unescape(char *s) {  // %XX -> byte, in place (ONVIF puts the password into the URL percent-encoded)
    char *o = s;
    for (; *s; s++, o++) {
        unsigned v;
        if (s[0] == '%' && s[1] && s[2] && sscanf(s + 1, "%2x", &v) == 1) { *o = v; s += 2; } else *o = *s;
    }
    *o = 0;
}

static void handle_request(client_t *c, char *req) {
    char method[16] = "", url[512] = "", cseq[16] = "0";
    sscanf(req, "%15s %511s", method, url);
    const char *v = header(req, "CSeq");
    if (v) { size_t n = strcspn(v, "\r\n"); if (n >= sizeof cseq) n = sizeof cseq - 1; memcpy(cseq, v, n); cseq[n] = 0; }

    if (!strcmp(method, "OPTIONS")) {
        reply(c, 200, "OK", cseq, "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n", NULL);
    } else if (!strcmp(method, "DESCRIBE")) {
        char u[64] = "", p[64] = "", st[8] = "0", want[64];
        url_field(url, "user=", u, sizeof u);
        url_field(url, "password=", p, sizeof p);
        url_field(url, "stream=", st, sizeof st);
        unescape(u);
        unescape(p);
        if (addon_pass(want, sizeof want) && (strcmp(u, "admin") || strcmp(p, want))) { reply(c, 401, "Unauthorized", cseq, "", NULL); return; }
        stream_t *s = &S[atoi(st) == 1];
        if (!ensure_params(s)) { reply(c, 503, "Service Unavailable", cseq, "", NULL); return; }
        struct sockaddr_in me;
        socklen_t ml = sizeof me;
        getsockname(c->fd, (struct sockaddr *)&me, &ml);
        char sdp[1600];
        int n = snprintf(sdp, sizeof sdp, "v=0\r\no=- 0 0 IN IP4 %s\r\ns=XM530\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
                         "m=video 0 RTP/AVP 96\r\na=rtpmap:96 %s/90000\r\n", inet_ntoa(me.sin_addr), s->codec == 3 ? "H265" : "H264");
        if (s->codec == 3)
            n += snprintf(sdp + n, sizeof sdp - n, "a=fmtp:96 sprop-vps=%s;sprop-sps=%s;sprop-pps=%s\r\n", s->vps, s->sps, s->pps);
        else
            n += snprintf(sdp + n, sizeof sdp - n, "a=fmtp:96 packetization-mode=1;profile-level-id=%02X%02X%02X;sprop-parameter-sets=%s,%s\r\n",
                          s->sps_raw[1], s->sps_raw[2], s->sps_raw[3], s->sps, s->pps);
        n += snprintf(sdp + n, sizeof sdp - n, "a=x-dimensions:%d,%d\r\n", s->w, s->h);
        n += snprintf(sdp + n, sizeof sdp - n, "a=control:trackID=0\r\n");
        if (s->audio)
            snprintf(sdp + n, sizeof sdp - n, "m=audio 0 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=control:trackID=1\r\n");
        c->authed = 1;
        c->stream = s - S;
        reply(c, 200, "OK", cseq, "", sdp);
    } else if (!strcmp(method, "SETUP")) {
        char tr[256] = "", extra[256];
        const char *t = header(req, "Transport");
        if (!c->authed) { reply(c, 401, "Unauthorized", cseq, "", NULL); return; }
        if (t) { size_t n = strcspn(t, "\r\n"); if (n >= sizeof tr) n = sizeof tr - 1; memcpy(tr, t, n); tr[n] = 0; }
        int done = 0, audio = strstr(url, "trackID=1") != NULL;
        char *save = NULL;
        for (char *spec = strtok_r(tr, ",", &save); spec && !done; spec = strtok_r(NULL, ",", &save)) {
            const char *il = strstr(spec, "interleaved="), *cp = strstr(spec, "client_port=");
            if (il && strstr(spec, "TCP")) {
                int a = atoi(il + 12);
                if (audio) { c->a_ch = a; c->a_udp = 0; } else { c->ch = a; c->udp = 0; }
                snprintf(extra, sizeof extra, "Transport: RTP/AVP/TCP;unicast;interleaved=%d-%d\r\nSession: %s;timeout=60\r\n", a, a + 1, c->sess);
                done = 1;
            } else if (cp && !strstr(spec, "TCP") && !strstr(spec, "multicast") && us_rtp >= 0) {
                int a = atoi(cp + 12);
                struct sockaddr_in peer;
                socklen_t pl = sizeof peer;
                getpeername(c->fd, (struct sockaddr *)&peer, &pl);
                peer.sin_port = htons(a);
                if (audio) { c->a_udp = 1; c->a_raddr = peer; } else { c->udp = 1; c->raddr = peer; }
                snprintf(extra, sizeof extra, "Transport: RTP/AVP;unicast;client_port=%d-%d;server_port=%d-%d\r\nSession: %s;timeout=60\r\n",
                         a, a + 1, RTP_PORT, RTP_PORT + 1, c->sess);
                done = 1;
            }
        }
        if (!done) { reply(c, 461, "Unsupported Transport", cseq, "", NULL); return; }
        if (audio) {
            c->a_setup = S[c->stream].audio;
            c->a_seq = rand(); c->a_ssrc = rand(); c->a_ts = (uint32_t)now_ms() * 8;
        } else {
            c->setup = 1;
        }
        reply(c, 200, "OK", cseq, extra, NULL);
    } else if (!strcmp(method, "PLAY")) {
        char extra[100];
        if (!c->setup) { reply(c, 455, "Method Not Valid In This State", cseq, "", NULL); return; }
        c->playing = 1;
        c->need_key = 1;
        stream_t *s = &S[c->stream];
        if (s->fd < 0) stream_open(s);  // a new stream starts with a key frame
        else stream_force_key(s);
        snprintf(extra, sizeof extra, "Session: %s\r\nRange: npt=0.000-\r\n", c->sess);
        reply(c, 200, "OK", cseq, extra, NULL);
    } else if (!strcmp(method, "TEARDOWN")) {
        reply(c, 200, "OK", cseq, "", NULL);
        client_drop(c);
    } else if (!strcmp(method, "GET_PARAMETER") || !strcmp(method, "SET_PARAMETER")) {
        reply(c, 200, "OK", cseq, "", NULL);
    } else {
        reply(c, 501, "Not Implemented", cseq, "", NULL);
    }
}

static void client_read(client_t *c) {
    ssize_t r = read(c->fd, c->in + c->inlen, sizeof c->in - c->inlen - 1);
    if (r <= 0) { client_drop(c); return; }
    c->inlen += r;
    c->last_act = time(NULL);
    while (c->fd >= 0 && c->inlen) {
        if (c->in[0] == '$') {  // interleaved RTCP from the client: skip it
            if (c->inlen < 4) return;
            size_t n = 4 + (c->in[2] << 8 | c->in[3]);
            if (c->inlen < n) return;
            memmove(c->in, c->in + n, c->inlen - n);
            c->inlen -= n;
            continue;
        }
        c->in[c->inlen] = 0;
        char *end = strstr((char *)c->in, "\r\n\r\n");
        if (!end) {
            if (c->inlen >= sizeof c->in - 1) client_drop(c);
            return;
        }
        end += 4;
        size_t n = end - (char *)c->in;
        char req[2048];
        size_t rn = n < sizeof req - 1 ? n : sizeof req - 1;
        memcpy(req, c->in, rn);
        req[rn] = 0;
        memmove(c->in, c->in + n, c->inlen - n);
        c->inlen -= n;
        handle_request(c, req);
    }
}

int main(int argc, char **argv) {
    int port = argc > 1 ? atoi(argv[1]) : 554;
    signal(SIGPIPE, SIG_IGN);
    for (int i = 0; i < MAXCLI; i++) C[i].fd = -1;
    int ls = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(ls, (struct sockaddr *)&a, sizeof a) || listen(ls, 4)) { perror("bind/listen"); return 1; }
    srand(time(NULL) ^ getpid());
    for (int i = 0; i < 2; i++) {  // UDP: RTP out, RTCP in. Without them only TCP works.
        int u = socket(AF_INET, SOCK_DGRAM, 0);
        struct sockaddr_in ua = {.sin_family = AF_INET, .sin_port = htons(RTP_PORT + i)};
        ua.sin_addr.s_addr = htonl(INADDR_ANY);
        if (bind(u, (struct sockaddr *)&ua, sizeof ua)) { close(u); u = -1; }
        if (i) us_rtcp = u; else us_rtp = u;
    }
    if (us_rtp < 0 || us_rtcp < 0) { if (us_rtp >= 0) close(us_rtp); if (us_rtcp >= 0) close(us_rtcp); us_rtp = us_rtcp = -1; }

    for (;;) {
        struct pollfd p[2 + MAXCLI + 2];
        int map[2 + MAXCLI + 2], n = 0;
        p[n] = (struct pollfd){ls, POLLIN, 0}; map[n++] = -1;
        if (us_rtcp >= 0) { p[n] = (struct pollfd){us_rtcp, POLLIN, 0}; map[n++] = -2; }
        for (int i = 0; i < MAXCLI; i++)
            if (C[i].fd >= 0) { p[n] = (struct pollfd){C[i].fd, POLLIN, 0}; map[n++] = i; }
        for (int i = 0; i < 2; i++)
            if (S[i].fd >= 0) { p[n] = (struct pollfd){S[i].fd, POLLIN, 0}; map[n++] = 100 + i; }
        poll(p, n, 1000);
        for (int k = 0; k < n; k++) {
            if (!(p[k].revents & (POLLIN | POLLHUP | POLLERR))) continue;
            if (map[k] == -2) {  // RTCP from a UDP client counts as a sign of life
                uint8_t junk[512];
                struct sockaddr_in from;
                socklen_t fl = sizeof from;
                if (recvfrom(us_rtcp, junk, sizeof junk, 0, (struct sockaddr *)&from, &fl) >= 0)
                    for (int i = 0; i < MAXCLI; i++)
                        if (C[i].fd >= 0 && C[i].udp && C[i].raddr.sin_addr.s_addr == from.sin_addr.s_addr) C[i].last_act = time(NULL);
            } else if (map[k] == -1) {
                int fd = accept(ls, NULL, NULL);
                if (fd < 0) continue;
                int slot = -1;
                for (int i = 0; i < MAXCLI; i++) if (C[i].fd < 0) { slot = i; break; }
                if (slot < 0) { close(fd); continue; }
                struct timeval tv = {0, 500000};
                setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
                memset(&C[slot], 0, sizeof C[slot]);
                C[slot].fd = fd;
                C[slot].last_act = time(NULL);
                C[slot].ssrc = rand();
                snprintf(C[slot].sess, sizeof C[slot].sess, "%08X", (unsigned)rand());
            } else if (map[k] >= 100) {
                stream_t *s = &S[map[k] - 100];
                if (s->fd >= 0 && stream_pump(s)) stream_close(s);
            } else if (C[map[k]].fd >= 0) {
                client_read(&C[map[k]]);
            }
        }
        time_t t = time(NULL);
        for (int j = 0; j < MAXCLI; j++)  // a UDP client that vanished without closing its RTSP connection
            if (C[j].fd >= 0 && C[j].udp && t - C[j].last_act > UDP_IDLE) client_drop(&C[j]);
        for (int i = 0; i < 2; i++) {
            int playing = 0;
            for (int j = 0; j < MAXCLI; j++) if (C[j].fd >= 0 && C[j].playing && C[j].stream == i) playing++;
            stream_t *s = &S[i];
            if (s->fd >= 0 && playing && t - s->last_rx > 8) stream_close(s);          // stalled
            if (s->fd >= 0 && !playing) {                                              // nobody watches
                if (!s->idle_since) s->idle_since = t;
                else if (t - s->idle_since > IDLE_STOP) stream_close(s);
            } else if (s->fd < 0 && playing && t - s->last_try >= 3) {
                stream_open(s);                                                        // lost: reopen
            }
        }
    }
}
