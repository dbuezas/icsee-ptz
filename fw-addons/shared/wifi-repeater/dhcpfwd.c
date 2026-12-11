// dhcpfwd AP_IF SERVER: a DHCP relay (RFC 1542) for the wifi-repeater, for firmware without busybox's dhcprelay
// (the G4-WR). One code path for every camera, so every camera runs this one.
//
// - A client's request (BOOTREQUEST) that arrives on AP_IF gets giaddr = the camera's address on AP_IF (the same
//   as its home address) and goes unicast to SERVER:67. The router then hands out an address of the home network.
// - The server's reply (BOOTREPLY) comes back to us on port 67; it goes out of AP_IF as a broadcast to port 68,
//   since the client has no address yet.
// Requests seen on the home side are other devices' own business and are ignored.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <net/if.h>
#include <netinet/in.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

static int ifaddr(const char *ifn, struct in_addr *a) {  // the interface's IPv4 address
    struct ifreq r;
    memset(&r, 0, sizeof r);
    strncpy(r.ifr_name, ifn, IFNAMSIZ - 1);
    int s = socket(AF_INET, SOCK_DGRAM, 0), ok = s >= 0 && ioctl(s, SIOCGIFADDR, &r) == 0;
    if (s >= 0) close(s);
    if (ok) *a = ((struct sockaddr_in *)&r.ifr_addr)->sin_addr;
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: dhcpfwd AP_IF SERVER\n");
        return 2;
    }
    const char *ap = argv[1];
    struct sockaddr_in server = {.sin_family = AF_INET, .sin_port = htons(67)};
    if (!inet_aton(argv[2], &server.sin_addr)) return 2;
    int one = 1;
    // s: port 67 on every interface (requests from clients, replies from the server)
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    setsockopt(s, IPPROTO_IP, IP_PKTINFO, &one, sizeof one);
    struct sockaddr_in me = {.sin_family = AF_INET, .sin_port = htons(67)};
    if (bind(s, (struct sockaddr *)&me, sizeof me) < 0) {
        perror("bind 67");
        return 1;
    }
    // b: broadcasts to the clients, bound to AP_IF so they leave by that interface only
    int b = socket(AF_INET, SOCK_DGRAM, 0);
    setsockopt(b, SOL_SOCKET, SO_BROADCAST, &one, sizeof one);
    setsockopt(b, SOL_SOCKET, SO_BINDTODEVICE, ap, strlen(ap) + 1);
    struct sockaddr_in clients = {.sin_family = AF_INET, .sin_port = htons(68), .sin_addr.s_addr = INADDR_BROADCAST};
    unsigned char p[1500];
    for (;;) {
        struct sockaddr_in from;
        char cbuf[64];
        struct iovec iov = {p, sizeof p};
        struct msghdr mh = {.msg_name = &from, .msg_namelen = sizeof from, .msg_iov = &iov, .msg_iovlen = 1,
                            .msg_control = cbuf, .msg_controllen = sizeof cbuf};
        ssize_t n = recvmsg(s, &mh, 0);
        if (n < 240) continue;  // shorter than a BOOTP header + magic cookie
        int in_ix = 0;
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&mh); c; c = CMSG_NXTHDR(&mh, c))
            if (c->cmsg_level == IPPROTO_IP && c->cmsg_type == IP_PKTINFO)
                in_ix = ((struct in_pktinfo *)CMSG_DATA(c))->ipi_ifindex;
        int ap_ix = if_nametoindex(ap);
        if (p[0] == 1 && in_ix == ap_ix) {  // BOOTREQUEST from a client
            struct in_addr gi;
            if (!ifaddr(ap, &gi) || p[3] >= 4) continue;  // no address yet, or looping (hops)
            p[3]++;
            if (!memcmp(p + 24, "\0\0\0\0", 4)) memcpy(p + 24, &gi, 4);  // giaddr
            sendto(s, p, n, 0, (struct sockaddr *)&server, sizeof server);
        } else if (p[0] == 2 && from.sin_addr.s_addr == server.sin_addr.s_addr) {  // BOOTREPLY from the server
            sendto(b, p, n, 0, (struct sockaddr *)&clients, sizeof clients);
        }
    }
}
