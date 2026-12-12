// mdnsrelay HOME_IF AP_IF: repeat mDNS (224.0.0.251:5353) between the home network and the wifi-repeater's routed
// access point, so ".local" names and service discovery (homeassistant.local, AirPlay, Chromecast...) work there.
//
// No multicast on the access point side: the X2C-WR's Wi-Fi driver (atbm) hangs the whole camera after a few
// "Multicast delivery timeout"s, which come from multicast frames to sleeping phones. So toward AP_IF each packet
// is sent unicast to every client (the /32 routes on AP_IF, which repeaterd keeps for the associated clients);
// mDNS stacks accept unicast on port 5353.
//
// Both interfaces may carry the same IP (the access point side has the camera's own address as a /32), so every
// choice is made by interface index, never by address:
// - socket `s` on port 5353 joins the group on each interface and learns the arrival interface (IP_PKTINFO);
// - a packet that came in on one interface is sent out of the other one (IP_MULTICAST_IF with ip_mreqn.ifindex);
// - packets whose source is one of the camera's own addresses are dropped: they are the camera's own or ours,
//   which stops loops. Multicast loopback is off for the same reason.
//
// Legacy queries (RFC 6762 6.7): a plain DNS resolver (Android's, for "homeassistant.local") asks from a random
// port and takes only a unicast answer to that port, with its query ID. Relayed from port 5353, such a query
// gets a multicast answer the asker ignores. So a query from a port other than 5353 is relayed from socket `q`
// (its own random port): responders then answer it unicast to `q`, and that answer goes back unicast to the
// asker, from port 5353. A table of recent legacy queries (ID, asker) links the two.
//
// A unicast answer that reaches `s` (a responder answering the "QU" bit to us) is sent on as multicast to the other
// side, since the original asker is not known.
// Debug: while /var/run/repeater/mdns.debug exists, one line per packet goes to /var/run/repeater/mdns.log.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define PORT 5353
#define GROUP "224.0.0.251"
#define NLEG 16

static int is_own(struct in_addr a) {  // one of this camera's addresses? (re-read every 30 s: DHCP may change it)
    static struct in_addr own[8];
    static int n;
    static time_t when;
    time_t now = time(NULL);
    if (now - when > 30) {
        struct ifaddrs *ifs, *i;
        n = 0;
        if (getifaddrs(&ifs) == 0) {
            for (i = ifs; i && n < 8; i = i->ifa_next)
                if (i->ifa_addr && i->ifa_addr->sa_family == AF_INET)
                    own[n++] = ((struct sockaddr_in *)i->ifa_addr)->sin_addr;
            freeifaddrs(ifs);
        }
        when = now;
    }
    for (int k = 0; k < n; k++)
        if (own[k].s_addr == a.s_addr) return 1;
    return 0;
}

static void dbg(const char *what, int ix, struct sockaddr_in *a, int n) {
    if (access("/var/run/repeater/mdns.debug", F_OK) != 0) return;
    FILE *f = fopen("/var/run/repeater/mdns.log", "a");
    if (!f) return;
    fprintf(f, "%ld %s in=%d src=%s:%d len=%d\n", (long)time(NULL), what, ix, inet_ntoa(a->sin_addr),
            ntohs(a->sin_port), n);
    fclose(f);
}

static void to_clients(int sock, const char *ifname, const void *buf, int n) {  // one unicast copy per client
    FILE *f = fopen("/proc/net/route", "r");
    char line[256], ifn[32];
    unsigned dst, gw, flags, mask;
    if (!f) return;
    while (fgets(line, sizeof line, f))
        if (sscanf(line, "%31s %x %x %x %*d %*d %*d %x", ifn, &dst, &gw, &flags, &mask) == 5 && !strcmp(ifn, ifname) &&
            mask == 0xffffffff) {
            struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(PORT), .sin_addr.s_addr = dst};
            sendto(sock, buf, n, 0, (struct sockaddr *)&to, sizeof to);
        }
    fclose(f);
}

static void send_on(int sock, int ifindex, const void *buf, int n, struct sockaddr_in *to) {
    struct ip_mreqn m = {0};
    m.imr_ifindex = ifindex;
    setsockopt(sock, IPPROTO_IP, IP_MULTICAST_IF, &m, sizeof m);
    sendto(sock, buf, n, 0, (struct sockaddr *)to, sizeof *to);
}

static int mcast_socket(int port) {
    int s = socket(AF_INET, SOCK_DGRAM, 0), one = 1, zero = 0, ttl = 255;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    setsockopt(s, IPPROTO_IP, IP_PKTINFO, &one, sizeof one);
    setsockopt(s, IPPROTO_IP, IP_MULTICAST_LOOP, &zero, sizeof zero);
    setsockopt(s, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, sizeof ttl);
    struct sockaddr_in me = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_ANY)};
    if (bind(s, (struct sockaddr *)&me, sizeof me) < 0) {
        perror("bind");
        exit(1);
    }
    return s;
}

static ssize_t recv_ix(int s, unsigned char *buf, int size, struct sockaddr_in *from, int *ix) {
    char cbuf[128];
    struct iovec iov = {buf, size};
    struct msghdr mh = {.msg_name = from, .msg_namelen = sizeof *from, .msg_iov = &iov, .msg_iovlen = 1,
                        .msg_control = cbuf, .msg_controllen = sizeof cbuf};
    ssize_t n = recvmsg(s, &mh, 0);
    *ix = 0;
    for (struct cmsghdr *c = CMSG_FIRSTHDR(&mh); n > 0 && c; c = CMSG_NXTHDR(&mh, c))
        if (c->cmsg_level == IPPROTO_IP && c->cmsg_type == IP_PKTINFO)
            *ix = ((struct in_pktinfo *)CMSG_DATA(c))->ipi_ifindex;
    return n;
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: mdnsrelay HOME_IF AP_IF\n");
        return 2;
    }
    int s = mcast_socket(PORT), q = mcast_socket(0);
    struct sockaddr_in grp = {.sin_family = AF_INET, .sin_port = htons(PORT)};
    inet_aton(GROUP, &grp.sin_addr);
    struct { unsigned short id; struct sockaddr_in asker; int ix; time_t t; } leg[NLEG] = {0};
    int nleg = 0;
    int joined[2] = {0, 0};
    time_t next_join = 0;
    unsigned char buf[9000];
    for (;;) {
        // (Re)join on both interfaces until it works: the access point side comes and goes with hostapd.
        time_t now = time(NULL);
        int ixa = if_nametoindex(argv[1]), ixb = if_nametoindex(argv[2]);
        if (now >= next_join) {
            int ix[2] = {ixa, ixb};
            for (int k = 0; k < 2; k++) {
                struct ip_mreqn m = {0};
                inet_aton(GROUP, &m.imr_multiaddr);
                m.imr_ifindex = ix[k];
                if (ix[k] && ix[k] != joined[k] &&
                    setsockopt(s, IPPROTO_IP, IP_ADD_MEMBERSHIP, &m, sizeof m) == 0)
                    joined[k] = ix[k];
                if (!ix[k]) joined[k] = 0;
            }
            next_join = now + 10;
        }
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(s, &rd);
        FD_SET(q, &rd);
        struct timeval tv = {10, 0};
        if (select((s > q ? s : q) + 1, &rd, NULL, NULL, &tv) <= 0) continue;
        struct sockaddr_in from;
        int in_ix;
        ssize_t n;
        if (FD_ISSET(q, &rd) && (n = recv_ix(q, buf, sizeof buf, &from, &in_ix)) >= 12) {
            // a unicast answer to a legacy query we relayed: back to its asker, from port 5353
            unsigned short id = buf[0] << 8 | buf[1];
            for (int k = 0; k < NLEG; k++)
                if (leg[k].t && now - leg[k].t < 10 && leg[k].id == id) {
                    dbg("legacy-answer", in_ix, &from, n);
                    sendto(s, buf, n, 0, (struct sockaddr *)&leg[k].asker, sizeof leg[k].asker);
                    break;
                }
        }
        if (!FD_ISSET(s, &rd) || (n = recv_ix(s, buf, sizeof buf, &from, &in_ix)) < 12) continue;
        if (is_own(from.sin_addr)) continue;
        int out_ix = in_ix == ixa ? ixb : in_ix == ixb ? ixa : 0;
        if (!out_ix) continue;
        int is_query = !(buf[2] & 0x80);
        if (is_query && ntohs(from.sin_port) != PORT) {
            // legacy query: remember the asker, relay it from q so the answer comes back unicast to q
            leg[nleg].id = buf[0] << 8 | buf[1];
            leg[nleg].asker = from;
            leg[nleg].ix = in_ix;
            leg[nleg].t = now;
            nleg = (nleg + 1) % NLEG;
            dbg("legacy-query", in_ix, &from, n);
            if (out_ix == ixb) to_clients(q, argv[2], buf, n);  // never multicast toward the clients
            else send_on(q, out_ix, buf, n, &grp);
        } else {
            dbg(is_query ? "query" : "answer", in_ix, &from, n);
            if (out_ix == ixb) to_clients(s, argv[2], buf, n);
            else send_on(s, out_ix, buf, n, &grp);
        }
    }
}
