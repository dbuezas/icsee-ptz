// onvif_httpd: tiny HTTP server that runs onvif_simple_server as a CGI. Only /onvif/<name>_service is served.
// The camera's busybox has no httpd. No keep-alive, no TLS, one process per request.
// Usage: onvif_httpd PORT DIR CGI CONF_TEMPLATE   (DIR is the CGI's working directory: it finds its XML templates there)
//
// Login. CONF_TEMPLATE is turned into the CGI's real config on every request:
//   - no add-on password (addon_pass() in sofia.h) -> ONVIF is open, @PASS@ becomes empty;
//   - a password is set -> ONVIF asks for user admin and that password, and @PASS@ becomes the (percent-encoded)
//     password, so the stream URLs carry it. It is not the iCSee password.
#include <arpa/inet.h>
#include <ctype.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <fcntl.h>
#include "sofia.h"

#define MAXREQ 65536
#define MAXOUT (1 << 20)

// Writes the CGI's config for this request to out. Returns 0, or -1 with a reason in why.
static int make_conf(const char *tmpl, char *out, size_t max, char *why, size_t wmax) {
    char pass[64], enc[200] = "";
    int auth = addon_pass(pass, sizeof pass);
    if (auth) {
        size_t j = 0;  // percent-encode, because it goes into a URL too
        for (const char *p = pass; *p && j + 4 < sizeof enc; p++) {
            if (isalnum((unsigned char)*p) || strchr("-._~", *p)) enc[j++] = *p;
            else j += snprintf(enc + j, 4, "%%%02X", (unsigned char)*p);
        }
    }
    FILE *in = fopen(tmpl, "r");
    snprintf(out, max, "/tmp/onvif_run.%d.conf", (int)getpid());
    int fd = open(out, O_WRONLY | O_CREAT | O_TRUNC, 0600);  // it holds the password
    FILE *o = fd >= 0 ? fdopen(fd, "w") : NULL;
    if (!in || !o) { snprintf(why, wmax, "cannot write the ONVIF config"); if (in) fclose(in); if (o) fclose(o); return -1; }
    if (auth) fprintf(o, "user=admin\npassword=%s\n", pass);
    char line[1024];
    while (fgets(line, sizeof line, in)) {
        const char *at = line, *m;
        while ((m = strstr(at, "@PASS@"))) {  // the password goes into the stream URLs
            fwrite(at, 1, m - at, o);
            fputs(enc, o);
            at = m + 6;
        }
        fputs(at, o);
    }
    fclose(in);
    fclose(o);
    return 0;
}

static void reply(int c, const char *status, const char *body) {
    char h[256];
    int n = snprintf(h, sizeof h, "HTTP/1.1 %s\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n", status, strlen(body));
    write(c, h, n);
    write(c, body, strlen(body));
}

static void handle(int c, const char *dir, const char *cgi, const char *conf, const char *peer) {
    static char req[MAXREQ + 1];
    size_t have = 0;
    char *hend = NULL;
    while (have < MAXREQ && !(hend = strstr(req, "\r\n\r\n"))) {
        ssize_t r = read(c, req + have, MAXREQ - have);
        if (r <= 0) return;
        have += r;
        req[have] = 0;
    }
    if (!hend) { reply(c, "431 Request Header Fields Too Large", ""); return; }
    hend += 4;

    char method[16], path[256];
    if (sscanf(req, "%15s %255s", method, path) != 2) { reply(c, "400 Bad Request", ""); return; }
    if (strncmp(path, "/onvif/", 7)) { reply(c, "404 Not Found", ""); return; }
    char service[64];
    size_t sl = strcspn(path + 7, "?");
    if (sl == 0 || sl >= sizeof service) { reply(c, "404 Not Found", ""); return; }
    memcpy(service, path + 7, sl);
    service[sl] = 0;
    for (char *p = service; *p; p++)
        if (!islower((unsigned char)*p) && *p != '_' && !isdigit((unsigned char)*p)) { reply(c, "404 Not Found", ""); return; }
    if (!strstr(service, "_service")) { reply(c, "404 Not Found", ""); return; }

    long clen = 0;
    char ctype[128] = "";
    for (char *l = strstr(req, "\r\n"); l && l < hend - 2; l = strstr(l + 2, "\r\n")) {
        if (!strncasecmp(l + 2, "content-length:", 15)) clen = atol(l + 17);
        else if (!strncasecmp(l + 2, "content-type:", 13)) {
            sscanf(l + 15, "%127[^\r]", ctype);
        }
    }
    if (clen < 0 || clen > MAXREQ) { reply(c, "413 Payload Too Large", ""); return; }
    while ((long)(have - (hend - req)) < clen) {
        ssize_t r = read(c, req + have, MAXREQ - have);
        if (r <= 0) return;
        have += r;
    }

    char run_conf[64], why[200];
    if (make_conf(conf, run_conf, sizeof run_conf, why, sizeof why)) {
        fprintf(stderr, "%s\n", why);
        reply(c, "503 Service Unavailable", why);
        return;
    }
    int in[2], out[2];
    if (pipe(in) || pipe(out)) { reply(c, "500 Internal Server Error", ""); unlink(run_conf); return; }
    pid_t pid = fork();
    if (pid == 0) {
        // The CGI runs commands with system(), which needs SIGCHLD: an ignored SIGCHLD is
        // inherited across exec and makes every system() call report failure.
        signal(SIGCHLD, SIG_DFL);
        signal(SIGPIPE, SIG_DFL);
        dup2(in[0], 0);
        dup2(out[1], 1);
        close(in[1]); close(out[0]); close(c);
        char lenbuf[32];
        snprintf(lenbuf, sizeof lenbuf, "%ld", clen);
        setenv("REQUEST_METHOD", method, 1);
        setenv("CONTENT_LENGTH", lenbuf, 1);
        setenv("CONTENT_TYPE", ctype, 1);
        setenv("REQUEST_URI", path, 1);
        const char *q = strchr(path, '?');  // events_service?sub=N: the event subscriptions are found by it
        setenv("QUERY_STRING", q ? q + 1 : "", 1);
        setenv("SCRIPT_NAME", path, 1);
        setenv("REMOTE_ADDR", peer, 1);
        setenv("GATEWAY_INTERFACE", "CGI/1.1", 1);
        if (chdir(dir)) _exit(127);
        execl(cgi, cgi, "-c", run_conf, service, (char *)NULL);
        _exit(127);
    }
    close(in[0]); close(out[1]);
    if (pid < 0) { reply(c, "500 Internal Server Error", ""); unlink(run_conf); return; }
    if (clen) write(in[1], hend, clen);
    close(in[1]);

    char *o = malloc(MAXOUT + 1);
    size_t on = 0;
    ssize_t r;
    while (on < MAXOUT && (r = read(out[0], o + on, MAXOUT - on)) > 0) on += r;
    o[on] = 0;
    close(out[0]);
    waitpid(pid, NULL, 0);
    unlink(run_conf);

    // CGI output: headers, blank line, body. Rebuild the HTTP headers (own Content-Length, optional Status).
    char *body = strstr(o, "\r\n\r\n");
    size_t sep = 4;
    if (!body) { body = strstr(o, "\n\n"); sep = 2; }
    if (!body) { reply(c, "502 Bad Gateway", ""); free(o); return; }
    *body = 0;
    body += sep;
    char status[64] = "200 OK";
    char hdr[2048];
    size_t hn = 0;
    for (char *l = strtok(o, "\r\n"); l; l = strtok(NULL, "\r\n")) {
        if (!strncasecmp(l, "status:", 7)) snprintf(status, sizeof status, "%s", l + 7 + strspn(l + 7, " "));
        else if (strncasecmp(l, "content-length:", 15) && strncasecmp(l, "connection:", 11) &&
                 hn + strlen(l) + 3 < sizeof hdr)
            hn += snprintf(hdr + hn, sizeof hdr - hn, "%s\r\n", l);
    }
    char head[3072];
    int n = snprintf(head, sizeof head, "HTTP/1.1 %s\r\n%sContent-Length: %zu\r\nConnection: close\r\n\r\n",
                     status, hdr, (size_t)(on - (body - o)));
    write(c, head, n);
    write(c, body, on - (body - o));
    free(o);
}

int main(int argc, char **argv) {
    if (argc != 5) { fprintf(stderr, "usage: %s PORT DIR CGI CONF\n", argv[0]); return 1; }
    signal(SIGCHLD, SIG_IGN);
    signal(SIGPIPE, SIG_IGN);
    int s = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(atoi(argv[1]))};
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(s, (struct sockaddr *)&a, sizeof a) || listen(s, 8)) { perror("bind/listen"); return 1; }
    for (;;) {
        struct sockaddr_in p;
        socklen_t pl = sizeof p;
        int c = accept(s, (struct sockaddr *)&p, &pl);
        if (c < 0) continue;
        if (fork() == 0) {
            close(s);
            alarm(75);  // never let a stuck request live forever (an ONVIF PullMessages may wait up to 60 s)
            handle(c, argv[2], argv[3], argv[4], inet_ntoa(p.sin_addr));
            _exit(0);
        }
        close(c);
    }
}
