/* Tiny telnet server for the XM530 and Goke G4-WR cameras (their stock busybox has no telnetd).
 *
 * It starts at boot and always listens on :23. It does NOT call /bin/login (the camera's own one
 * rejects the correct password): it asks for the password in telnet.pass (telnet_pass() in
 * ../common/sofia.h) and then runs /bin/sh as root on a PTY. With no password set it does not
 * start, so there is never a root shell without one. A new password applies to the next connection.
 *
 * Usage: telnetd [PORT]
 * Static build, so it does not depend on the camera's uClibc (see install.sh).
 *
 * It is also a tiny file transfer, for cameras whose busybox has no nc/tftp/base64 (run it from the telnet shell,
 * as "xfer ..." through a symlink or as "telnetd xfer ..."):
 *   xfer recv PORT FILE   wait (60 s) for ONE TCP connection on PORT, write what it sends to FILE (Mac: nc IP PORT < f)
 *   xfer send PORT FILE   wait (60 s) for ONE TCP connection on PORT, send FILE to it    (Mac: nc IP PORT > f)
 *   xfer sum FILE         size and CRC32 of FILE (the same as recv/send print; Mac: crc32 f)
 * recv writes FILE.part and renames it when the sender closes the connection.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#include <errno.h>
#ifdef __APPLE__          /* only to test it on the Mac */
#include <util.h>
#else
#include <pty.h>
#endif
#include <termios.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <netinet/in.h>
#include "sofia.h"

#define PORT 23
#define SHELL_PATH "/bin/sh"

/* Telnet protocol bytes */
#define IAC  255
#define DONT 254
#define DO   253
#define WONT 252
#define WILL 251
#define SB   250
#define SE   240
#define OPT_ECHO 1
#define OPT_SGA  3

static void reap(int sig) {
    (void)sig;
    while (waitpid(-1, NULL, WNOHANG) > 0) {}
}

/* Run a login shell on the slave side of a freshly opened PTY. */
static void run_shell(int slave) {
    signal(SIGPIPE, SIG_DFL);
    setsid();
    ioctl(slave, TIOCSCTTY, 0);
    dup2(slave, 0);
    dup2(slave, 1);
    dup2(slave, 2);
    if (slave > 2) close(slave);
    putenv("HOME=/");
    putenv("USER=root");
    putenv("LOGNAME=root");
    putenv("PATH=/usr/bin:/bin:/usr/sbin:/sbin");
    putenv("TERM=vt100");
    execl(SHELL_PATH, "-sh", (char *)NULL);   /* login shell */
    _exit(127);
}

/* Read one line from the socket, dropping telnet IAC sequences; ends on CR or LF. */
static int sock_getline(int sock, char *buf, int max) {
    int st = 0, o = 0;
    for (;;) {
        unsigned char c;
        if (read(sock, &c, 1) <= 0) return -1;
        switch (st) {
        case 0:
            if (c == IAC) { st = 1; break; }
            if (c == '\r') { buf[o] = 0; return o; }
            if (c == '\n') { if (o == 0) break; buf[o] = 0; return o; }
            if (o < max - 1) buf[o++] = c;
            break;
        case 1:
            if (c == IAC) { if (o < max - 1) buf[o++] = IAC; st = 0; }
            else if (c == SB) st = 3;
            else if (c >= WILL && c <= DONT) st = 2;
            else st = 0;
            break;
        case 2: st = 0; break;                 /* option byte of WILL/WONT/DO/DONT */
        case 3: if (c == IAC) st = 4; break;    /* inside subnegotiation */
        case 4: st = (c == SE) ? 0 : 3; break;
        }
    }
}

/* Ask for the telnet password. 1 on success. */
static int authenticate(int sock) {
    char want[128];
    if (!telnet_pass(want, sizeof want)) return 0;          /* none set: nobody gets in */
    const char *banner = "\r\ncamera telnet\r\n";
    if (write(sock, banner, strlen(banner)) < 0) return 0;
    for (int tries = 0; tries < 3; tries++) {
        const char *prompt = "Password: ";
        if (write(sock, prompt, strlen(prompt)) < 0) return 0;
        char pw[128];
        int n = sock_getline(sock, pw, sizeof(pw));
        if (n < 0) return 0;
        int good = !strcmp(pw, want);
        memset(pw, 0, sizeof(pw));
        if (good) return 1;
        sleep(2);                                           /* slow down guessing */
        const char *bad = "\r\nLogin incorrect\r\n";
        if (write(sock, bad, strlen(bad)) < 0) return 0;
    }
    return 0;
}

/* Copy sock -> pty, removing any telnet IAC command sequences. */
static int feed_pty(int pty, const unsigned char *buf, int n) {
    static int st = 0;            /* 0 data, 1 after IAC, 2 in WILL/WONT/DO/DONT, 3 in SB */
    unsigned char out[2048];
    int o = 0, i;
    for (i = 0; i < n; i++) {
        unsigned char c = buf[i];
        switch (st) {
        case 0:
            if (c == IAC) st = 1;
            else if (c == '\r') { out[o++] = '\n'; st = 5; }   /* telnet CR -> LF */
            else out[o++] = c;
            break;
        case 5:                                                /* right after a CR->LF */
            st = 0;
            if (c == '\n' || c == '\0') break;                 /* swallow the CR's partner */
            if (c == IAC) st = 1;                              /* else reprocess this byte */
            else if (c == '\r') { out[o++] = '\n'; st = 5; }
            else out[o++] = c;
            break;
        case 1:
            if (c == IAC) { out[o++] = IAC; st = 0; }        /* escaped 0xFF */
            else if (c == SB) st = 3;
            else if (c >= WILL && c <= DONT) st = 2;          /* 3-byte: swallow option */
            else st = 0;                                      /* 2-byte command */
            break;
        case 2:
            st = 0;                                           /* swallowed the option byte */
            break;
        case 3:
            if (c == IAC) st = 4;                             /* maybe end of subnegotiation */
            break;
        case 4:
            st = (c == SE) ? 0 : 3;                           /* SE ends SB, else stay */
            break;
        }
        if (o >= (int)sizeof(out) - 1) { if (write(pty, out, o) < 0) return -1; o = 0; }
    }
    if (o && write(pty, out, o) < 0) return -1;
    return 0;
}

/* Copy pty -> sock, escaping 0xFF as 0xFF 0xFF. */
static int feed_sock(int sock, const unsigned char *buf, int n) {
    unsigned char out[4096];
    int o = 0, i;
    for (i = 0; i < n; i++) {
        out[o++] = buf[i];
        if (buf[i] == IAC) out[o++] = IAC;
        if (o >= (int)sizeof(out) - 1) { if (write(sock, out, o) < 0) return -1; o = 0; }
    }
    if (o && write(sock, out, o) < 0) return -1;
    return 0;
}

static void handle(int sock) {
    /* Tell the client: we will echo and suppress go-ahead, so the password the
     * user types is not shown locally and we control the echo. */
    unsigned char hello[] = { IAC, WILL, OPT_ECHO, IAC, WILL, OPT_SGA };
    if (write(sock, hello, sizeof(hello)) < 0) { close(sock); return; }

    if (!authenticate(sock)) { close(sock); return; }
    const char *ok = "\r\n";
    if (write(sock, ok, strlen(ok)) < 0) { close(sock); return; }

    int master, slave;
    if (openpty(&master, &slave, NULL, NULL, NULL) < 0) { close(sock); return; }
    pid_t pid = fork();
    if (pid < 0) { close(master); close(slave); close(sock); return; }
    if (pid == 0) {                 /* child: the shell session */
        close(master);
        close(sock);
        run_shell(slave);
    }
    close(slave);

    for (;;) {
        fd_set r;
        FD_ZERO(&r);
        FD_SET(sock, &r);
        FD_SET(master, &r);
        int mx = sock > master ? sock : master;
        if (select(mx + 1, &r, NULL, NULL, NULL) < 0) { if (errno == EINTR) continue; break; }
        unsigned char buf[2048];
        if (FD_ISSET(sock, &r)) {
            int n = read(sock, buf, sizeof(buf));
            if (n <= 0) break;
            if (feed_pty(master, buf, n) < 0) break;
        }
        if (FD_ISSET(master, &r)) {
            int n = read(master, buf, sizeof(buf));
            if (n <= 0) break;
            if (feed_sock(sock, buf, n) < 0) break;
        }
    }
    close(master);
    close(sock);
}

/* CRC32 (zlib's, the same as the Mac's crc32 command), bitwise: no table, a few bytes of code. */
static unsigned crc32_add(unsigned c, const unsigned char *p, size_t n) {
    c = ~c;
    while (n--) {
        c ^= *p++;
        for (int k = 0; k < 8; k++) c = c >> 1 ^ (0xEDB88320u & -(c & 1));
    }
    return ~c;
}

/* Listen on port, accept one connection within 60 s. The socket, or -1. */
static int xfer_accept(int port) {
    int ls = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    if (ls < 0) return -1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_port = htons(port);
    if (bind(ls, (struct sockaddr *)&a, sizeof a) < 0 || listen(ls, 1) < 0) { perror("xfer: listen"); return -1; }
    fd_set r;
    FD_ZERO(&r);
    FD_SET(ls, &r);
    struct timeval tv = {60, 0};
    if (select(ls + 1, &r, NULL, NULL, &tv) <= 0) { fprintf(stderr, "xfer: nobody connected in 60 s\n"); return -1; }
    int s = accept(ls, NULL, NULL);
    close(ls);
    return s;
}

static int xfer_main(int argc, char **argv) {
    if (argc < 3 || (strcmp(argv[1], "sum") && argc < 4)) {
        fprintf(stderr, "usage: xfer recv PORT FILE | xfer send PORT FILE | xfer sum FILE\n");
        return 2;
    }
    const char *file = argv[argc - 1];
    unsigned char buf[4096];
    unsigned long n = 0;
    unsigned crc = 0;
    int k;
    if (!strcmp(argv[1], "recv")) {
        char part[512];
        snprintf(part, sizeof part, "%s.part", file);
        int s = xfer_accept(atoi(argv[2])), f = s < 0 ? -1 : open(part, O_WRONLY | O_CREAT | O_TRUNC, 0755);
        if (f < 0) return 1;
        while ((k = read(s, buf, sizeof buf)) > 0) {
            if (write(f, buf, k) != k) { perror("xfer: write"); return 1; }
            crc = crc32_add(crc, buf, k);
            n += k;
        }
        if (close(f) || rename(part, file)) { perror("xfer"); return 1; }
    } else {
        int f = open(file, O_RDONLY), s = -1;
        if (f < 0) { perror(file); return 1; }
        if (!strcmp(argv[1], "send") && (s = xfer_accept(atoi(argv[2]))) < 0) return 1;
        while ((k = read(f, buf, sizeof buf)) > 0) {
            if (s >= 0 && write(s, buf, k) != k) { perror("xfer: send"); return 1; }
            crc = crc32_add(crc, buf, k);
            n += k;
        }
    }
    printf("%lu bytes, crc32 %08x\n", n, crc);
    return 0;
}

int main(int argc, char **argv) {
    const char *me = strrchr(argv[0], '/') ? strrchr(argv[0], '/') + 1 : argv[0];
    if (!strcmp(me, "xfer")) return xfer_main(argc, argv);
    if (argc > 1 && !strcmp(argv[1], "xfer")) return xfer_main(argc - 1, argv + 1);
    char pw[128];
    if (!telnet_pass(pw, sizeof pw)) {
        fprintf(stderr, "telnetd: no password in telnet.pass, not starting\n");
        return 1;
    }
    /* Daemonize so the caller returns at once. */
    if (fork() > 0) _exit(0);
    setsid();

    signal(SIGCHLD, reap);
    signal(SIGPIPE, SIG_IGN);

    int ls = socket(AF_INET, SOCK_STREAM, 0);
    if (ls < 0) return 1;
    int one = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in a;
    memset(&a, 0, sizeof(a));
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    a.sin_port = htons(argc > 1 ? atoi(argv[1]) : PORT);
    if (bind(ls, (struct sockaddr *)&a, sizeof(a)) < 0) return 1;
    if (listen(ls, 4) < 0) return 1;

    for (;;) {
        int cs = accept(ls, NULL, NULL);
        if (cs < 0) { if (errno == EINTR) continue; break; }
        pid_t pid = fork();
        if (pid == 0) { close(ls); handle(cs); _exit(0); }
        close(cs);
    }
    return 0;
}
