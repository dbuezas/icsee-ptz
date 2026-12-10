// One binary for the ONVIF add-on: which program runs depends on the name it is called by (busybox style).
#include <stdio.h>
#include <string.h>
int onvif_simple_server_main(int, char **);
int wsd_simple_server_main(int, char **);
int onvif_notify_server_main(int, char **);
int ptz_move_main(int, char **);
int onvif_httpd_main(int, char **);
static const struct { const char *name; int (*fn)(int, char **); } progs[] = {
    {"onvif_simple_server", onvif_simple_server_main}, {"wsd_simple_server", wsd_simple_server_main},
    {"onvif_notify_server", onvif_notify_server_main}, {"ptz_move", ptz_move_main}, {"onvif_httpd", onvif_httpd_main},
};
int main(int argc, char **argv) {
    const char *n = strrchr(argv[0], '/');
    n = n ? n + 1 : argv[0];
    for (unsigned i = 0; i < sizeof progs / sizeof *progs; i++)
        if (!strcmp(n, progs[i].name)) return progs[i].fn(argc, argv);
    fprintf(stderr, "onvif: call me as one of:");
    for (unsigned i = 0; i < sizeof progs / sizeof *progs; i++) fprintf(stderr, " %s", progs[i].name);
    fprintf(stderr, "\n");
    return 1;
}
