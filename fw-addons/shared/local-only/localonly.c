/* local-only add-on: a preload library that stops the camera's own programs from reaching the internet.
 *
 * The boot script makes the loader preload /usr/lib/localonly.so before it starts the camera's main program (Sofia
 * on the XM530 cameras, App on the G4-WR; install.sh), so it and every dynamic program it starts use these
 * connect(), sendto() and sendmsg() instead of the C library's. While the config file holds the line "enabled=1", a call to an
 * address outside the local network fails with ENETUNREACH ("network unreachable"); everything else goes to the
 * kernel unchanged. The file is read only when a program asks for an internet address, so a switch applies to
 * the next connection, with no restart. A missing file means off.
 *
 * Local means: 0/8, 10/8, 127/8, 169.254/16, 172.16/12, 192.168/16, 224/4 (multicast), 255.255.255.255, and in
 * IPv6 ::, ::1, fe80::/10, fc00::/7, ff00::/8 and IPv4-mapped local addresses. Traffic the camera forwards for
 * others (the wifi-repeater add-on) does not pass through these calls, so it is not affected.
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

static int enabled(void) /* the config file has the line "enabled=1" */
{
	static const char want[] = "\nenabled=1";
	char buf[512 + 1];
	long f = sys(NR_open, (long)CONF, O_RDONLY, 0, 0, 0, 0), n = 0;
	if (f < 0) return 0;
	buf[0] = '\n';
	n = sys(NR_read, f, (long)buf + 1, sizeof buf - 1, 0, 0, 0);
	sys(NR_close, f, 0, 0, 0, 0, 0);
	for (long i = 0; i + 10 <= n + 1; i++) {
		int j = 0;
		while (j < 10 && buf[i + j] == want[j]) j++;
		if (j == 10 && (i + 10 == n + 1 || buf[i + 10] == '\n' || buf[i + 10] == '\r')) return 1;
	}
	return 0;
}

static int blocked(const void *addr, u32 len) /* an internet address, while the switch is on */
{
	if (!addr || len < 8) return 0;
	const u8 *s = addr;
	int fam = s[0] | s[1] << 8;
	int internet = (fam == AF_INET && !local4(s + 4)) || (fam == AF_INET6 && len >= 24 && !local6(s + 8));
	return internet && enabled();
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
