/* wsdvrip: WebSocket <-> DVRIP bridge for Xiongmai/Sofia cameras.
 *
 * Browsers cannot open raw TCP, so this accepts WebSocket connections and forwards the
 * binary frames 1:1 to Sofia's DVRIP port (127.0.0.1:34567) and back. The page speaks
 * DVRIP itself (login, configs, live video). A plain GET (no Upgrade) gets the page file,
 * if one was given, so the page also works on cameras whose web partition is stock.
 *
 *   wsdvrip [port [page.htm]]        default port 80
 *
 * Add-on settings: GET /addon/NAME returns an add-on's config file (key=value lines); PUT /addon/NAME with
 * key=value lines sets those keys and keeps the others (an empty value means the add-on's default). Only add-ons that
 * install /usr/share/addon-conf/NAME (its
 * content: the config file's path) can be reached. Both need "Authorization: Basic base64(admin:HASH)", HASH being
 * the Sofia hash of the admin password (what the page keeps after login): wsdvrip checks it with a real DVRIP login
 * to the local Sofia. The web app and the Home Assistant integration use this; the add-on itself just rereads its
 * file, which stays the single source of truth.
 *
 * One process, no threads, poll(). Up to MAXC connections. Minimal RFC 6455: handshake,
 * binary/continuation frames, masking, ping/pong, close.
 */
#define _GNU_SOURCE /* strcasestr */
#include <arpa/inet.h>
#include <dirent.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h> /* only for rename(): no stdio buffers are used */
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#define MAXC 6 /* two pages open (two WebSockets each), and room for short HTTP requests (Home Assistant) */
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

/* ---- add-on settings (see the top comment) */
#ifndef ADDON_CONF_DIR
#define ADDON_CONF_DIR "/usr/share/addon-conf/" /* a test build in RAM can point elsewhere */
#endif
static int b64dec(const char *s, int n, char *o)
{
	static const char T[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	int len = 0, bits = 0;
	uint32_t acc = 0;
	for (int i = 0; i < n && s[i] != '='; i++) {
		const char *f = s[i] ? strchr(T, s[i]) : NULL;
		if (!f) return -1;
		acc = acc << 6 | (f - T); bits += 6;
		if (bits >= 8) { bits -= 8; o[len++] = acc >> bits; if (len > 60) return -1; }
	}
	o[len] = 0;
	return len;
}

static int readn(int fd, unsigned char *p, size_t n)
{
	while (n) {
		ssize_t r = recv(fd, p, n, 0);
		if (r <= 0) return -1;
		p += r; n -= r;
	}
	return 0;
}

/* Is this admin's password hash? One DVRIP login to the local Sofia tells (it blocks this single-threaded loop, so
 * short timeouts, and a good hash is remembered for 5 min: Home Assistant asks every minute). A Sofia hash is 8
 * characters of [0-9A-Za-z]; anything else is refused before it gets near the login's JSON. */
static int sofia_login_ok(const char *hash)
{
	static char good[9];
	static time_t good_until;
	if (strlen(hash) != 8 || strspn(hash, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz") != 8) return 0;
	if (!strcmp(hash, good) && time(NULL) < good_until) return 1;
	int ok = 0, fd = socket(AF_INET, SOCK_STREAM, 0);
	struct timeval tv = {2, 0};
	struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(DVRIP_PORT), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
	if (fd < 0) return 0;
	setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
	setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
	unsigned char m[20 + 160] = {255};
	char *e = stpcpy((char *)m + 20, "{\"EncryptType\":\"MD5\",\"LoginType\":\"DVRIP-Web\",\"PassWord\":\"");
	e = stpcpy(stpcpy(e, hash), "\",\"UserName\":\"admin\"}\n");
	size_t bl = e - (char *)(m + 20) + 1; /* + the 0 byte */
	m[14] = 1000 & 255; m[15] = 1000 >> 8;
	for (int i = 0; i < 4; i++) m[16 + i] = bl >> (8 * i);
	if (!connect(fd, (struct sockaddr *)&a, sizeof a) && !sendall(fd, m, 20 + bl) && !readn(fd, m, 20)) {
		size_t rl = m[16] | m[17] << 8 | (size_t)m[18] << 16 | (size_t)m[19] << 24;
		char r[1024];
		if (rl < sizeof r && !readn(fd, (unsigned char *)r, rl)) {
			r[rl] = 0;
			char *ret = strstr(r, "\"Ret\"");
			ret = ret ? strchr(ret, ':') : NULL;
			int v = ret ? atoi(ret + 1) : 0;
			ok = v == 100 || v == 515; /* the codes the integration takes as OK */
		}
	}
	close(fd);
	if (ok) strcpy(good, hash), good_until = time(NULL) + 300;
	return ok;
}

static void reply(struct conn *k, const char *status, const char *body, size_t n)
{
	char h[200], *e = stpcpy(stpcpy(h, "HTTP/1.1 "), status);
	e = stpcpy(e, "\r\nContent-Type: text/plain\r\nCache-Control: no-store\r\nContent-Length: ");
	e = utoa(n, e);
	e = stpcpy(e, "\r\nConnection: close\r\n\r\n");
	if (!sendall(k->c, h, e - h) && n) sendall(k->c, body, n);
}

static int keylen(const char *l) { return strcspn(l, "=\r\n"); } /* the key of a "key=value" line */
static char *nextline(char *l) { l += strcspn(l, "\n"); return *l ? l + 1 : l; }

/* GET or PUT /addon/NAME; req: the headers, body: blen bytes */
static void addon(struct conn *k, char *req, int put, char *body, size_t blen)
{
	char *name = req + 11, *sp = strchr(name, ' '); /* after "GET /addon/" or "PUT /addon/" */
	if (!sp || sp == name || sp - name > 32) return reply(k, "404 Not Found", 0, 0);
	for (char *c = name; c < sp; c++)
		if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '-')) return reply(k, "404 Not Found", 0, 0);
	char marker[96], path[128], *me = stpcpy(marker, ADDON_CONF_DIR);
	memcpy(me, name, sp - name);
	me[sp - name] = 0;
	int f = open(marker, O_RDONLY), n = f < 0 ? -1 : read(f, path, sizeof path - 6);
	if (f >= 0) close(f);
	if (n <= 0) return reply(k, "404 Not Found", 0, 0);
	path[n] = 0;
	path[strcspn(path, "\r\n")] = 0;

	char *au = strcasestr(req, "\r\nAuthorization: Basic "), cred[64]; /* header names: any case */
	if (!au || b64dec(au + 23, strcspn(au + 23, "\r\n"), cred) < 0 || strncmp(cred, "admin:", 6) ||
	    !sofia_login_ok(cred + 6))
		return reply(k, "401 Unauthorized", 0, 0);

	static char cur[4096], out[8192];
	f = open(path, O_RDONLY);
	n = f < 0 ? 0 : read(f, cur, sizeof cur - 1);
	if (f >= 0) close(f);
	cur[n < 0 ? 0 : n] = 0;
	if (!put) return reply(k, "200 OK", cur, strlen(cur));

	/* merge: every key=value line of the body sets its key; the file's other lines stay */
	body[blen] = 0;
	char *o = out;
	for (char *l = cur; *l; l = nextline(l)) {
		int kl = keylen(l), ll = strcspn(l, "\r\n"), set = 0;
		if (!ll) continue;
		for (char *b = body; *b; b = nextline(b))
			if (keylen(b) == kl && b[kl] == '=' && !strncmp(b, l, kl)) set = 1;
		if (!set && o + ll + 1 < out + sizeof out) { memcpy(o, l, ll); o += ll; *o++ = '\n'; }
	}
	for (char *b = body; *b; b = nextline(b)) {
		int bl = strcspn(b, "\r\n"), kl = keylen(b);
		if (!bl || kl >= bl || b[kl] != '=' || o + bl + 1 >= out + sizeof out) continue;
		memcpy(o, b, bl); o += bl; *o++ = '\n';
	}
	char tmp[140];
	stpcpy(stpcpy(tmp, path), ".new");
	f = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
	int bad = f < 0 || write(f, out, o - out) != o - out || fsync(f);
	if (f >= 0 && close(f)) bad = 1;
	if (bad || rename(tmp, path)) return reply(k, "500 Write Failed", 0, 0);
	reply(k, "200 OK", out, o - out);
}

/* ---- GET /ports: every port open to the network, from the kernel's own socket tables -------------------------- */
/* /proc/net/{tcp,udp,tcp6,udp6} list the sockets: a TCP one in LISTEN (state 0A) or an unconnected UDP one (state 07)
 * bound to an address other than loopback is open to the network. Its inode leads to the program that holds it: the
 * process whose /proc/PID/fd has a link "socket:[INODE]". Lines: "tcp 554 rtspd", sorted, one per protocol and port,
 * "?" when no process was found. No login: a port scan from the network tells as much. */
#define MAXP 64
struct port { unsigned long inode; unsigned port; int udp; char name[16]; };

static unsigned long hexnum(const char *s, const char **end)
{
	unsigned long v = 0;
	for (;; s++) {
		int d = *s >= '0' && *s <= '9' ? *s - '0' : *s >= 'A' && *s <= 'F' ? *s - 'A' + 10 : *s >= 'a' && *s <= 'f' ? *s - 'a' + 10 : -1;
		if (d < 0) break;
		v = v * 16 + d;
	}
	if (end) *end = s;
	return v;
}

static int ports_in(const char *path, int udp, struct port *p, int n)
{
	static char buf[32768]; /* about 200 sockets: a longer table is cut, the listening ones come first */
	int f = open(path, O_RDONLY), len = 0, r;
	if (f < 0) return n;
	while (len < (int)sizeof buf - 1 && (r = read(f, buf + len, sizeof buf - 1 - len)) > 0) len += r;
	close(f);
	buf[len] = 0;
	for (char *l = strchr(buf, '\n'); l && *++l && n < MAXP; l = strchr(l, '\n')) {
		const char *a = strchr(l, ':'), *e; /* "  sl: LOCAL:PORT REMOTE:PORT ST ..." */
		if (!a) break;
		a++;
		while (*a == ' ') a++;
		const char *addr = a;
		hexnum(a, &e);
		int alen = e - addr;
		unsigned port = hexnum(e + 1, &e), rport, st;
		hexnum(e + 1, &e); /* remote address */
		rport = hexnum(e + 1, &e);
		st = hexnum(e + 1, &e);
		if (udp ? st != 7 || rport : st != 0x0a) continue;
		/* loopback: 127.x.x.x (the first byte is the last pair in the kernel's order) or ::1 */
		if ((alen == 8 && addr[6] == '7' && addr[7] == 'F') || (alen == 32 && !strncmp(addr, "0000000000000000000000000100000", 31))) continue;
		for (int i = 0; i < 5 && *e; i++) { /* tx:rx tr:when retr uid timeout, then the inode */
			while (*e == ' ') e++;
			while (*e && *e != ' ') e++;
		}
		while (*e == ' ') e++;
		unsigned long inode = strtoul(e, NULL, 10);
		int dup = 0;
		for (int i = 0; i < n; i++) dup |= p[i].port == port && p[i].udp == udp;
		if (dup) continue; /* the same port on IPv4 and IPv6 */
		p[n].inode = inode, p[n].port = port, p[n].udp = udp, strcpy(p[n].name, "?");
		n++;
	}
	return n;
}

static void ports(struct conn *k)
{
	struct port p[MAXP];
	int n = ports_in("/proc/net/tcp", 0, p, 0);
	n = ports_in("/proc/net/tcp6", 0, p, n);
	n = ports_in("/proc/net/udp", 1, p, n);
	n = ports_in("/proc/net/udp6", 1, p, n);
	DIR *proc = opendir("/proc");
	struct dirent *d;
	while (proc && (d = readdir(proc))) {
		if (d->d_name[0] < '1' || d->d_name[0] > '9') continue;
		char dir[64], link[64], path[96];
		stpcpy(stpcpy(stpcpy(dir, "/proc/"), d->d_name), "/fd");
		DIR *fds = opendir(dir);
		struct dirent *fd;
		while (fds && (fd = readdir(fds))) {
			stpcpy(stpcpy(stpcpy(path, dir), "/"), fd->d_name);
			ssize_t m = readlink(path, link, sizeof link - 1);
			if (m < 9 || strncmp(link, "socket:[", 8)) continue;
			link[m] = 0;
			unsigned long inode = strtoul(link + 8, NULL, 10);
			for (int i = 0; i < n; i++) {
				if (p[i].inode != inode || p[i].name[0] != '?') continue;
				stpcpy(stpcpy(stpcpy(path, "/proc/"), d->d_name), "/comm");
				int f = open(path, O_RDONLY);
				ssize_t c = f >= 0 ? read(f, p[i].name, sizeof p[i].name - 1) : -1;
				if (f >= 0) close(f);
				p[i].name[c > 0 ? c : 0] = 0;
				p[i].name[strcspn(p[i].name, "\n")] = 0;
				if (!p[i].name[0]) strcpy(p[i].name, "?");
			}
		}
		if (fds) closedir(fds);
	}
	if (proc) closedir(proc);
	for (int i = 1; i < n; i++) /* sort: TCP first, then by port */
		for (int j = i; j > 0 && (p[j - 1].udp > p[j].udp || (p[j - 1].udp == p[j].udp && p[j - 1].port > p[j].port)); j--) {
			struct port t = p[j]; p[j] = p[j - 1]; p[j - 1] = t;
		}
	char out[MAXP * 32], *o = out;
	for (int i = 0; i < n; i++) {
		o = stpcpy(o, p[i].udp ? "udp " : "tcp ");
		o = utoa(p[i].port, o);
		*o++ = ' ';
		o = stpcpy(o, p[i].name);
		*o++ = '\n';
	}
	reply(k, "200 OK", out, o - out);
}

static void http(struct conn *k)
{
	char *req = (char *)k->in, *key = strstr(req, "Sec-WebSocket-Key:");
	int put = !strncmp(req, "PUT /addon/", 11);
	if (put || !strncmp(req, "GET /addon/", 11)) {
		char *end = strstr(req, "\r\n\r\n") + 4, *cl = strcasestr(req, "\r\nContent-Length:");
		size_t blen = cl && cl < end ? strtoul(cl + 17, NULL, 10) : 0;
		if (blen > 2048) { reply(k, "413 Too Large", 0, 0); return drop(k); }
		if ((size_t)(k->n - (end - req)) < blen) return; /* the body is not all here yet */
		end[-2] = 0; /* the headers end here; the body follows */
		addon(k, req, put, end, blen);
		return drop(k);
	}
	if (!strncmp(req, "GET /ports ", 11)) { ports(k); return drop(k); }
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
					if (strstr((char *)k->in, "\r\n\r\n")) http(k); /* again on more data while a PUT body is incomplete */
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
