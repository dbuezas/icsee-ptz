/* wsdvrip: WebSocket <-> DVRIP bridge for Xiongmai/Sofia cameras.
 *
 * Browsers cannot open raw TCP, so this accepts WebSocket connections and forwards the
 * binary frames 1:1 to Sofia's DVRIP port (127.0.0.1:34567) and back. The page speaks
 * DVRIP itself (login, configs, live video). A plain GET (no Upgrade) gets the page file,
 * if one was given, so the page also works on cameras whose web partition is stock.
 *
 *   wsdvrip [port [page.htm]]        default port 80
 *
 * One process, no threads, poll(). Up to MAXC connections. Minimal RFC 6455: handshake,
 * binary/continuation frames, masking, ping/pong, close.
 */
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>

#define MAXC 4
#define BUF 16384
#define DVRIP_PORT 34567

struct conn {
	int c, u;  /* client socket, upstream (DVRIP) socket; -1 = free */
	int ws;    /* 0 = reading the HTTP request, 1 = WebSocket */
	int n;     /* bytes in in[] */
	unsigned char in[BUF];
};
static struct conn C[MAXC];
static const char *page;

/* ---- SHA-1 and base64, just enough for Sec-WebSocket-Accept */
#define ROL(x, n) ((x) << (n) | (x) >> (32 - (n)))
static void sha1(const unsigned char *m, size_t len, unsigned char out[20])
{
	uint32_t h[5] = {0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0}, w[80];
	unsigned char blk[64];
	size_t total = (len + 9 + 63) / 64 * 64;
	for (size_t off = 0; off < total; off += 64) {
		for (int i = 0; i < 64; i++) {
			size_t k = off + i;
			blk[i] = k < len ? m[k] : k == len ? 0x80 : 0;
			if (k >= total - 8) blk[i] = (uint64_t)len * 8 >> (8 * (total - 1 - k));
		}
		for (int i = 0; i < 16; i++) w[i] = blk[4 * i] << 24 | blk[4 * i + 1] << 16 | blk[4 * i + 2] << 8 | blk[4 * i + 3];
		for (int i = 16; i < 80; i++) w[i] = ROL(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
		uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4];
		for (int i = 0; i < 80; i++) {
			uint32_t f = i < 20 ? (b & c) | (~b & d) : i < 40 ? b ^ c ^ d : i < 60 ? (b & c) | (b & d) | (c & d) : b ^ c ^ d;
			uint32_t k = i < 20 ? 0x5A827999 : i < 40 ? 0x6ED9EBA1 : i < 60 ? 0x8F1BBCDC : 0xCA62C1D6;
			uint32_t t = ROL(a, 5) + f + e + k + w[i];
			e = d; d = c; c = ROL(b, 30); b = a; a = t;
		}
		h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e;
	}
	for (int i = 0; i < 20; i++) out[i] = h[i / 4] >> (24 - 8 * (i % 4));
}
static void b64(const unsigned char *s, int n, char *o)
{
	static const char T[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	for (int i = 0; i < n; i += 3) {
		uint32_t v = s[i] << 16 | (i + 1 < n ? s[i + 1] << 8 : 0) | (i + 2 < n ? s[i + 2] : 0);
		*o++ = T[v >> 18]; *o++ = T[v >> 12 & 63];
		*o++ = i + 1 < n ? T[v >> 6 & 63] : '=';
		*o++ = i + 2 < n ? T[v & 63] : '=';
	}
	*o = 0;
}

/* decimal, for Content-Length (no stdio: keeps the static binary small) */
static char *utoa(unsigned long v, char *o)
{
	char t[12];
	int n = 0;
	do t[n++] = '0' + v % 10; while (v /= 10);
	while (n) *o++ = t[--n];
	*o = 0;
	return o;
}

static int sendall(int fd, const void *p, size_t n)
{
	while (n) {
		ssize_t k = send(fd, p, n, MSG_NOSIGNAL);
		if (k <= 0) return -1;
		p = (const char *)p + k; n -= k;
	}
	return 0;
}

static void drop(struct conn *k)
{
	if (k->c >= 0) close(k->c);
	if (k->u >= 0) close(k->u);
	k->c = k->u = -1; k->n = k->ws = 0;
}

/* one WebSocket frame from us: never masked */
static int wsframe(int fd, int op, const unsigned char *p, size_t n)
{
	unsigned char h[4] = {0x80 | op};
	int hl = 2;
	if (n < 126) h[1] = n;
	else { h[1] = 126; h[2] = n >> 8; h[3] = n; hl = 4; } /* n <= BUF < 65536 */
	struct iovec v[2] = {{h, hl}, {(void *)p, n}};
	struct msghdr m = {.msg_iov = v, .msg_iovlen = 2};
	size_t left = hl + n;
	while (left) { /* rarely partial: finish with sendall */
		ssize_t k = sendmsg(fd, &m, MSG_NOSIGNAL);
		if (k <= 0) return -1;
		left -= k;
		if (!left) break;
		if ((size_t)k < (size_t)hl) return -1;
		return sendall(fd, p + (k - hl), n - (k - hl));
	}
	return 0;
}

static void http(struct conn *k)
{
	char *req = (char *)k->in, *key = strstr(req, "Sec-WebSocket-Key:");
	if (!key) { /* plain GET: the page, or 404 */
		int f = page ? open(page, O_RDONLY) : -1;
		struct stat st;
		char h[160], *e;
		if (f < 0 || fstat(f, &st)) {
			sendall(k->c, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", 63);
		} else {
			e = stpcpy(h, "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: ");
			e = utoa(st.st_size, e);
			e = stpcpy(e, "\r\nCache-Control: no-cache\r\nConnection: close\r\n\r\n");
			sendall(k->c, h, e - h);
			char *b = (char *)k->in; /* request no longer needed */
			ssize_t r;
			while ((r = read(f, b, BUF)) > 0 && !sendall(k->c, b, r));
		}
		if (f >= 0) close(f);
		return drop(k);
	}
	key += 18;
	while (*key == ' ') key++;
	char cat[96], acc[32];
	int kl = strcspn(key, "\r\n");
	if (kl > 40) return drop(k);
	memcpy(cat, key, kl);
	memcpy(cat + kl, "258EAFA5-E914-47DA-95CA-C5AB0DC85B11", 36);
	unsigned char dg[20];
	sha1((unsigned char *)cat, kl + 36, dg);
	b64(dg, 20, acc);

	struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(DVRIP_PORT), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
	k->u = socket(AF_INET, SOCK_STREAM, 0);
	if (k->u < 0 || connect(k->u, (struct sockaddr *)&a, sizeof a)) {
		sendall(k->c, "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n", 47);
		return drop(k);
	}
	char r[160], *e = stpcpy(r, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
	                         "Sec-WebSocket-Accept: ");
	e = stpcpy(stpcpy(e, acc), "\r\n\r\n");
	if (sendall(k->c, r, e - r)) return drop(k);
	k->ws = 1; k->n = 0;
}

/* parse whole frames in k->in; payloads go to DVRIP */
static int wsin(struct conn *k)
{
	unsigned char *p = k->in;
	for (;;) {
		if (k->n < 2) return 0;
		int op = p[0] & 15, masked = p[1] & 0x80;
		size_t len = p[1] & 127, hl = 2;
		if (len == 126) { if (k->n < 4) return 0; len = p[2] << 8 | p[3]; hl = 4; }
		else if (len == 127) return -1; /* > 64 KB: never needed */
		if (!masked) return -1;      /* RFC 6455: clients must mask */
		if (hl + 4 + len > BUF) return -1;
		if ((size_t)k->n < hl + 4 + len) return 0;
		unsigned char *m = p + hl, *d = p + hl + 4;
		for (size_t i = 0; i < len; i++) d[i] ^= m[i & 3];
		if (op == 8) { wsframe(k->c, 8, d, len < 2 ? len : 2); return -1; }
		if (op == 9 && wsframe(k->c, 10, d, len)) return -1;
		if ((op == 0 || op == 2 || op == 1) && sendall(k->u, d, len)) return -1;
		size_t used = hl + 4 + len;
		memmove(p, p + used, k->n - used);
		k->n -= used;
	}
}

int main(int argc, char **argv)
{
	int port = argc > 1 ? atoi(argv[1]) : 80, one = 1;
	page = argc > 2 ? argv[2] : NULL;
	signal(SIGPIPE, SIG_IGN);
	int ls = socket(AF_INET, SOCK_STREAM, 0);
	struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
	setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
	if (ls < 0 || bind(ls, (struct sockaddr *)&a, sizeof a) || listen(ls, 4)) { write(2, "wsdvrip: cannot listen\n", 23); return 1; }
	for (int i = 0; i < MAXC; i++) C[i].c = C[i].u = -1;
	static unsigned char out[BUF];
	for (;;) {
		struct pollfd pf[1 + 2 * MAXC];
		int np = 1;
		pf[0] = (struct pollfd){ls, POLLIN};
		for (int i = 0; i < MAXC; i++) {
			pf[np++] = (struct pollfd){C[i].c, POLLIN};
			pf[np++] = (struct pollfd){C[i].u, POLLIN}; /* fd -1 is ignored by poll */
		}
		if (poll(pf, np, -1) < 0) continue;
		if (pf[0].revents & POLLIN) {
			int s = accept(ls, NULL, NULL), i;
			for (i = 0; i < MAXC && C[i].c >= 0; i++);
			if (s >= 0 && i == MAXC) {
				sendall(s, "HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n\r\n", 40);
				close(s);
			} else if (s >= 0) {
				struct timeval tv = {10, 0}; /* a viewer that stops reading for 10 s is dropped */
				setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
				setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
				C[i].c = s;
			}
		}
		for (int i = 0; i < MAXC; i++) {
			struct conn *k = &C[i];
			short rc = pf[1 + 2 * i].revents, ru = pf[2 + 2 * i].revents;
			if (k->c >= 0 && rc) {
				ssize_t r = recv(k->c, k->in + k->n, BUF - 1 - k->n, 0);
				if (r <= 0) { drop(k); continue; }
				k->n += r;
				if (!k->ws) {
					k->in[k->n] = 0;
					if (strstr((char *)k->in, "\r\n\r\n")) http(k);
					else if (k->n >= BUF - 1) drop(k);
				} else if (wsin(k)) drop(k);
			}
			if (k->u >= 0 && ru) {
				ssize_t r = recv(k->u, out, BUF, 0);
				if (r <= 0 || wsframe(k->c, 2, out, r)) drop(k);
			}
		}
	}
}
