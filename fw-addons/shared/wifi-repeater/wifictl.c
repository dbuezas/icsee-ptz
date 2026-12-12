// wifictl: the two Wi-Fi facts repeaterd needs, without `iw` (the G4-WR and the CareCam have none).
//   wifictl freq IFACE        the frequency (MHz) the interface is on, from the wireless-extensions ioctl
//                             SIOCGIWFREQ; exit 1 when not associated or when the kernel has no wireless
//                             extensions (the R80X30-PQ: repeaterd then asks iw)
//   wifictl stations SOCKET   the MAC of each client associated with hostapd, one per line, from hostapd's
//                             control socket (STA-FIRST / STA-NEXT)
//   wifictl garp IFACE IP...  announce on IFACE that each IP is at IFACE's MAC (gratuitous ARPs). When a client
//                             joins the access point, repeaterd announces the client's IP on the home side and the
//                             home hosts' IPs on the access point side, so both sides update their caches at once
//                             instead of sending to MACs that are no longer reachable that way for a minute or more.
//                             (busybox arping will not send for an address the camera does not own.)
#include <arpa/inet.h>
#include <linux/if_packet.h>
#include <linux/wireless.h>
#include <net/ethernet.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static int freq(const char *ifn) {
    struct iwreq w;
    memset(&w, 0, sizeof w);
    strncpy(w.ifr_name, ifn, IFNAMSIZ - 1);
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    if (s < 0 || ioctl(s, SIOCGIWFREQ, &w) < 0) return 1;
    close(s);
    double f = w.u.freq.m;  // m * 10^e: Hz (e > 0) or a channel number (e == 0, small m)
    for (int i = 0; i < w.u.freq.e; i++) f *= 10;
    if (w.u.freq.e == 0 && f < 1000) return 1;  // a bare channel number: not expected from cfg80211
    int mhz = (int)(f / 1e6 + 0.5);
    if (mhz < 2400) return 1;  // 0 when not associated
    printf("%d\n", mhz);
    return 0;
}

static int stations(const char *path) {
    int s = socket(AF_UNIX, SOCK_DGRAM, 0);
    struct sockaddr_un me = {.sun_family = AF_UNIX}, to = {.sun_family = AF_UNIX};
    snprintf(me.sun_path, sizeof me.sun_path, "/tmp/wifictl-%d", (int)getpid());
    strncpy(to.sun_path, path, sizeof to.sun_path - 1);
    unlink(me.sun_path);
    if (s < 0 || bind(s, (struct sockaddr *)&me, sizeof me) < 0) return 1;
    struct timeval tv = {2, 0};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    char cmd[64] = "STA-FIRST", buf[4096];
    int ret = 1;
    for (int i = 0; i < 64; i++) {  // at most 64 clients
        if (connect(s, (struct sockaddr *)&to, sizeof to) < 0 || send(s, cmd, strlen(cmd), 0) < 0) break;
        ssize_t n = recv(s, buf, sizeof buf - 1, 0);
        if (n < 0) break;
        buf[n] = 0;
        ret = 0;  // hostapd answered (an empty answer: no more clients)
        if (n < 17 || buf[2] != ':') break;  // the answer starts with the MAC; empty or FAIL = no more
        buf[17] = 0;
        printf("%s\n", buf);
        snprintf(cmd, sizeof cmd, "STA-NEXT %.17s", buf);
    }
    close(s);
    unlink(me.sun_path);
    return ret;
}

static int garp(const char *ifn, int n, char **ips) {
    struct in_addr a;
    struct ifreq r;
    memset(&r, 0, sizeof r);
    strncpy(r.ifr_name, ifn, IFNAMSIZ - 1);
    int s = socket(AF_PACKET, SOCK_RAW, htons(ETH_P_ARP));
    unsigned char mac[6], f[42] = {0};
    if (s < 0 || ioctl(s, SIOCGIFHWADDR, &r) < 0) return 1;
    memcpy(mac, r.ifr_hwaddr.sa_data, 6);  // before SIOCGIFINDEX, which reuses the same union
    if (ioctl(s, SIOCGIFINDEX, &r) < 0) return 1;
    int ix = r.ifr_ifindex;
    memset(f, 0xff, 6);                                     // to: broadcast
    memcpy(f + 6, mac, 6);                                  // from: IFACE's MAC
    f[12] = 0x08; f[13] = 0x06;                             // ARP
    f[14] = 0; f[15] = 1; f[16] = 0x08; f[17] = 0; f[18] = 6; f[19] = 4;  // Ethernet / IPv4
    f[20] = 0; f[21] = 1;                                   // request (the form every stack accepts)
    memcpy(f + 22, mac, 6);                                 // sender MAC: IFACE's
    struct sockaddr_ll to = {.sll_family = AF_PACKET, .sll_protocol = htons(ETH_P_ARP), .sll_ifindex = ix,
                             .sll_halen = 6};
    memset(to.sll_addr, 0xff, 6);
    int ret = 0;
    for (int k = 0; k < n; k++) {
        if (!inet_aton(ips[k], &a)) { ret = 1; continue; }
        memcpy(f + 28, &a, 4);                              // sender IP: the announced one
        memcpy(f + 38, &a, 4);                              // target IP: the same (gratuitous)
        if (sendto(s, f, sizeof f, 0, (struct sockaddr *)&to, sizeof to) != sizeof f) ret = 1;
    }
    close(s);
    return ret;
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "freq")) return freq(argv[2]);
    if (argc == 3 && !strcmp(argv[1], "stations")) return stations(argv[2]);
    if (argc >= 4 && !strcmp(argv[1], "garp")) return garp(argv[2], argc - 3, argv + 3);
    fprintf(stderr, "usage: wifictl freq IFACE | wifictl stations HOSTAPD_CTRL_SOCKET | wifictl garp IFACE IP...\n");
    return 2;
}
