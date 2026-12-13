/* local-only add-on: a preload library that stops the camera's own programs from reaching the internet.
 *
 * The boot script makes the loader preload /usr/lib/localonly.so before it starts the camera's main program (Sofia
 * on the XM530 cameras, App on the G4-WR; install.sh), so it and every dynamic program it starts use these
 * connect(), sendto() and sendmsg() instead of the C library's. While the switch is on, a call to an address
 * outside the local network fails with ENETUNREACH ("network unreachable"); everything else goes to the kernel
 * unchanged. The file is read only when a program asks for an internet address, so a switch applies to the next
 * connection, with no restart.
 *
 * The config file is read exactly as the web app and Home Assistant read it: key=value lines, the last "enabled"
 * line wins, and the switch is on unless it is "0" (no line, an empty or a missing file: on). The boot line writes
 * "enabled=0" when the file is missing, so a new camera starts with the switch off.
 *
 * Local means: 0/8, 10/8, 127/8, 169.254/16, 172.16/12, 192.168/16, 224/4 (multicast), 255.255.255.255, and in
 * IPv6 ::, ::1, fe80::/10, fc00::/7, ff00::/8, IPv4-mapped local addresses and the camera's own global prefixes
 * (/proc/net/if_inet6). Traffic the camera forwards for others (the wifi-repeater add-on) does not pass through
 * these calls, so it is not affected.
 *
 * Not covered (README.md): the C library's own name lookups (its resolver calls the kernel directly, so DNS
 * questions still go to the DNS servers; no connection follows) and statically linked programs (only my own
 * add-ons, which talk to the local network only).
 *
 * No C library: the calls go straight to the kernel, so one build works with every camera's uClibc. Built with
 * the soft-float ARM EABI of the cameras' programs, as a shared library with a SysV hash table (uClibc's
 * loader does not read GNU hash tables).
 */
#define AF_INET 2
#define AF_INET6 10
#define ENETUNREACH 101
#define O_RDONLY 0
#define O_CLOEXEC 02000000
#define NR_read 3
#define NR_open 5
#define NR_close 6
#define NR_connect 283
#define NR_sendto 290
#define NR_sendmsg 296

#ifndef CONF
#define CONF "/mnt/mtd/Config/local-only.conf"
#endif

typedef unsigned int u32;
typedef unsigned char u8;

struct msghdr_ {
	const void *name;
	u32 namelen;
	/* the rest is passed on untouched */
};

extern int *__errno_location(void); /* from the camera's C library, so errno stays per thread */

static long sys(long n, long a, long b, long c, long d, long e, long f)
{
	register long r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c, r3 __asm__("r3") = d,
		      r4 __asm__("r4") = e, r5 __asm__("r5") = f, r7 __asm__("r7") = n;
	__asm__ volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7) : "memory");
	return r0;
}

static int ret(long r) /* a kernel answer as a C library one: -1 and errno on error */
{
	if (r < 0 && r > -4096) {
		*__errno_location() = (int)-r;
		return -1;
	}
	return (int)r;
}

static int local4(const u8 *a)
{
	return a[0] == 0 || a[0] == 10 || a[0] == 127 || (a[0] == 169 && a[1] == 254) ||
	       (a[0] == 172 && (a[1] & 0xf0) == 16) || (a[0] == 192 && a[1] == 168) || (a[0] & 0xf0) == 224 ||
	       (a[0] == 255 && a[1] == 255 && a[2] == 255 && a[3] == 255);
}

static int local6(const u8 *a)
{
	int zero10 = 1;
	for (int i = 0; i < 10; i++) zero10 &= a[i] == 0;
	if (zero10 && a[10] == 0xff && a[11] == 0xff) return local4(a + 12); /* ::ffff:a.b.c.d */
	if (zero10 && a[10] == 0 && a[11] == 0 && a[12] == 0 && a[13] == 0 && a[14] == 0 && a[15] <= 1)
		return 1; /* :: and ::1 */
	return (a[0] == 0xfe && (a[1] & 0xc0) == 0x80) || (a[0] & 0xfe) == 0xfc || a[0] == 0xff;
}

static long readfile(const char *path, char *buf, long size) /* bytes read, or -1 */
{
	long f = sys(NR_open, (long)path, O_RDONLY | O_CLOEXEC, 0, 0, 0, 0), n;
	if (f < 0) return -1;
	n = sys(NR_read, f, (long)buf, size, 0, 0, 0);
	sys(NR_close, f, 0, 0, 0, 0, 0);
	return n < 0 ? -1 : n;
}

static int enabled(void) /* on unless the last "enabled=" line says 0 (header comment) */
{
	char buf[512];
	long n = readfile(CONF, buf, sizeof buf);
	int on = 1;
	for (long i = 0; i < n; i++) {
		int key = (i == 0 || buf[i - 1] == '\n') && n - i >= 8;
		for (int k = 0; key && k < 8; k++) key = buf[i + k] == "enabled="[k];
		if (key) {
			long v = i + 8, e = v;
			while (e < n && buf[e] != '\n' && buf[e] != '\r') e++;
			on = !(e - v == 1 && buf[v] == '0');
		}
	}
	return on;
}

static int hex(char c) { return c <= '9' ? c - '0' : (c | 0x20) - 'a' + 10; }

static int onlink6(const u8 *a) /* in one of the camera's global IPv6 prefixes ("ADDR IDX PLEN SCOPE FLAGS NAME" lines) */
{
	char buf[2048];
	long n = readfile("/proc/net/if_inet6", buf, sizeof buf);
	for (long l = 0; l + 45 <= n;) {
		const char *p = buf + l;
		long e = l;
		while (e < n && buf[e] != '\n') e++;
		int f = 33; /* past the address: the index, then the prefix length and the scope */
		while (f < e - l && p[f] != ' ') f++;
		if (f + 6 <= e - l && p[f + 3] == ' ') {
			int plen = hex(p[f + 1]) << 4 | hex(p[f + 2]), scope = hex(p[f + 4]) << 4 | hex(p[f + 5]);
			int same = scope == 0 && plen <= 128;
			for (int b = 0; same && b < plen; b++) {
				int mine = hex(p[b / 4]) >> (3 - b % 4) & 1, theirs = a[b / 8] >> (7 - b % 8) & 1;
				same = mine == theirs;
			}
			if (same) return 1;
		}
		l = e + 1;
	}
	return 0;
}

static int blocked(const void *addr, u32 len) /* an internet address, while the switch is on */
{
	if (!addr || len < 8) return 0;
	const u8 *s = addr;
	int fam = s[0] | s[1] << 8;
	if (fam == AF_INET) return !local4(s + 4) && enabled();
	if (fam == AF_INET6 && len >= 24) return !local6(s + 8) && enabled() && !onlink6(s + 8);
	return 0;
}

__attribute__((visibility("default"))) int connect(int fd, const void *addr, u32 len)
{
	if (blocked(addr, len)) return ret(-ENETUNREACH);
	return ret(sys(NR_connect, fd, (long)addr, len, 0, 0, 0));
}

__attribute__((visibility("default"))) long sendto(int fd, const void *buf, u32 n, int flags, const void *addr,
						   u32 len)
{
	if (blocked(addr, len)) return ret(-ENETUNREACH);
	return ret(sys(NR_sendto, fd, (long)buf, n, flags, (long)addr, len));
}

__attribute__((visibility("default"))) long sendmsg(int fd, const struct msghdr_ *m, int flags)
{
	if (m && blocked(m->name, m->namelen)) return ret(-ENETUNREACH);
	return ret(sys(NR_sendmsg, fd, (long)m, flags, 0, 0, 0));
}
