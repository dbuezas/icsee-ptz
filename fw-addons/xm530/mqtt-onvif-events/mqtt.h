// A minimal MQTT 3.1.1 client: QoS 0 only, one connection, blocking writes. Enough to publish states, retained
// discovery messages and pictures, and to receive the messages of one subscription.
//
//   mqtt_connect(host, port, client_id, user, pass, will_topic, will_msg)   socket fd or -1 (waits for CONNACK)
//   mqtt_publish(fd, topic, payload, len, retain)                          0 on success
//   mqtt_subscribe(fd, topic)                                              0 on success
//   mqtt_ping(fd)
//   mqtt_read(fd, topic, tmax, payload, pmax)     one packet; 1 = a PUBLISH (topic/payload filled), 0 = other, -1 = error
#ifndef MQTT_H
#define MQTT_H
#include <netdb.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

static int mq_write(int fd, const void *buf, size_t n) {
    const uint8_t *p = buf;
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w <= 0) return -1;
        p += w;
        n -= w;
    }
    return 0;
}

static int mq_readn(int fd, void *buf, size_t n) {
    uint8_t *p = buf;
    while (n) {
        ssize_t r = read(fd, p, n);
        if (r <= 0) return -1;
        p += r;
        n -= r;
    }
    return 0;
}

// Packet = type byte + remaining length + body.
static int mq_packet(int fd, uint8_t type, const uint8_t *body, size_t n) {
    uint8_t h[5];
    size_t hn = 0, v = n;
    h[hn++] = type;
    do {
        uint8_t b = v % 128;
        v /= 128;
        h[hn++] = b | (v ? 128 : 0);
    } while (v && hn < 5);
    return mq_write(fd, h, hn) || (n && mq_write(fd, body, n)) ? -1 : 0;
}

static size_t mq_str(uint8_t *o, const char *s, size_t n) {
    o[0] = n >> 8;
    o[1] = n;
    memcpy(o + 2, s, n);
    return n + 2;
}

static __attribute__((unused)) int mqtt_read(int fd, char *topic, size_t tmax, char *payload, size_t pmax) {
    uint8_t type, b;
    if (mq_readn(fd, &type, 1)) return -1;
    size_t n = 0;
    for (int i = 0, mul = 1; i < 4; i++, mul *= 128) {
        if (mq_readn(fd, &b, 1)) return -1;
        n += (b & 127) * mul;
        if (!(b & 128)) break;
    }
    if (n > 256 * 1024) return -1;
    uint8_t *body = malloc(n + 1);
    if (!body || (n && mq_readn(fd, body, n))) { free(body); return -1; }
    int ret = 0;
    if ((type & 0xF0) == 0x30 && n >= 2) {  // PUBLISH (QoS 0: no packet id)
        size_t tl = body[0] << 8 | body[1];
        size_t off = 2 + tl + (((type >> 1) & 3) ? 2 : 0);
        if (off <= n) {
            snprintf(topic, tmax, "%.*s", (int)tl, (char *)body + 2);
            snprintf(payload, pmax, "%.*s", (int)(n - off), (char *)body + off);
            ret = 1;
        }
    } else if ((type & 0xF0) == 0x20) {  // CONNACK: return code in byte 2
        ret = n >= 2 && body[1] == 0 ? 2 : -1;
    }
    free(body);
    return ret;
}

static __attribute__((unused)) int mqtt_publish(int fd, const char *topic, const void *payload, size_t len, int retain) {
    size_t tl = strlen(topic);
    uint8_t *b = malloc(tl + 2 + len);
    if (!b) return -1;
    size_t n = mq_str(b, topic, tl);
    memcpy(b + n, payload, len);
    int r = mq_packet(fd, 0x30 | (retain ? 1 : 0), b, n + len);
    free(b);
    return r;
}

static __attribute__((unused)) int mqtt_subscribe(int fd, const char *topic) {
    uint8_t b[300];
    size_t tl = strlen(topic);
    if (tl > 280) return -1;
    b[0] = 0;
    b[1] = 1;  // packet id
    size_t n = 2 + mq_str(b + 2, topic, tl);
    b[n++] = 0;  // QoS 0
    return mq_packet(fd, 0x82, b, n);
}

static __attribute__((unused)) int mqtt_ping(int fd) { return mq_packet(fd, 0xC0, NULL, 0); }

static __attribute__((unused)) int mqtt_connect(const char *host, int port, const char *id, const char *user, const char *pass,
                                                const char *will_topic, const char *will_msg) {
    char ps[8];
    snprintf(ps, sizeof ps, "%d", port);
    struct addrinfo hints = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM}, *ai;
    if (getaddrinfo(host, ps, &hints, &ai)) return -1;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    struct timeval tv = {5, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    int ok = fd >= 0 && !connect(fd, ai->ai_addr, ai->ai_addrlen);
    freeaddrinfo(ai);
    if (!ok) { if (fd >= 0) close(fd); return -1; }

    uint8_t b[1024];
    size_t n = 0;
    n += mq_str(b + n, "MQTT", 4);
    b[n++] = 4;  // protocol level 3.1.1
    uint8_t flags = 0x02 | 0x04 | 0x20;  // clean session, will, will retained
    if (user && *user) flags |= 0x80;
    if (pass && *pass) flags |= 0x40;
    b[n++] = flags;
    b[n++] = 0;
    b[n++] = 60;  // keep alive, seconds
    const char *f[] = {id, will_topic, will_msg, (flags & 0x80) ? user : NULL, (flags & 0x40) ? pass : NULL};
    for (int i = 0; i < 5; i++) {
        if (!f[i]) continue;
        size_t l = strlen(f[i]);
        if (n + l + 2 > sizeof b) { close(fd); return -1; }
        n += mq_str(b + n, f[i], l);
    }
    char t[8], p[8];
    if (mq_packet(fd, 0x10, b, n) || mqtt_read(fd, t, sizeof t, p, sizeof p) != 2) { close(fd); return -1; }
    return fd;
}
#endif
