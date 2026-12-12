/* lightsd: the lights-only-when-watched add-on (README.md). At night the camera's main program turns on the infrared
 * (and white) lights; lightsd keeps them off while no one watches the video and nothing is written to the SD card.
 *
 *   /usr/bin/Sofia 2>&1 | lightsd [conf]        (app.sh; default conf /mnt/mtd/lights-only-when-watched.conf)
 *
 * Watched: Sofia itself says so. It writes "First Monitor Video" when the first viewer starts a stream (main or sub;
 * DVRIP, so Home Assistant, the phone app on the LAN and the rtsp add-on, or Sofia's own RTSP) and "None Monitor
 * Video" when the last one leaves. lightsd reads Sofia's output and passes every byte on unchanged to its own output
 * (dvrHelper's pipe, which logs it), so Sofia's log stays as it was. Snapshots do not count. Without a pipe on its
 * input (started by hand) lightsd counts the camera as watched, so the lights work as stock.
 * Recording: the sectors written to an SD card (/proc/diskstats) went up; read every 100 ms.
 * Once a second the config file: enabled=0 turns the add-on off (the lights work as stock); pins=86,87 sets the light
 * pins (default: the board's, from gpio.h). A missing file means on. The lights are kept off from idle_s (default 3)
 * seconds after the last viewer left or the last write, while the add-on is on.
 *
 * The main program stays the single source of truth for what the lights should do (it decides day or night):
 * lightsd never writes a light's on/off value. It only takes the light's pin away from the main program (the pin
 * becomes an input, so the light goes off) and gives it back (an output again, with the value the main program last
 * wrote). Checked every 100 ms, so a light the main program turns on while the camera is not watched is off again
 * within 0.1 s. When Sofia ends (its output closes), lightsd gives the pins back and exits, and app.sh goes on.
 */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define CONF "/mnt/mtd/lights-only-when-watched.conf"
#define FIRST "First Monitor Video" /* Sofia: the first viewer started */
#define NONE "None Monitor Video"   /* Sofia: the last viewer left */

/* ---- reading /proc ------------------------------------------------------------------------------------------- */
static int slurp(const char *path, char *buf, int size)
{
	int fd = open(path, O_RDONLY), n = 0, r;
	if (fd < 0)
		return -1;
	while (n < size - 1 && (r = read(fd, buf + n, size - 1 - n)) > 0)
		n += r;
	close(fd);
	buf[n] = 0;
	return n;
}

/* sectors written to SD cards (whole disks mmcblkN) */
static unsigned long sd_written(void)
{
	static char buf[4096];
	unsigned long sum = 0;
	if (slurp("/proc/diskstats", buf, sizeof buf) <= 0)
		return 0;
	for (char *l = buf; l && *l; l = strchr(l, '\n'), l = l ? l + 1 : l) {
		char *v = l;
		strtoul(v, &v, 10), strtoul(v, &v, 10); /* major, minor */
		while (*v == ' ')
			v++;
		if (strncmp(v, "mmcblk", 6) || v[6 + strcspn(v + 6, "p \n")] == 'p') /* not an SD card, or a partition */
			continue;
		v += strcspn(v, " ");
		for (int i = 0; i < 6; i++) /* reads, merged, sectors read, ms reading, writes, merged */
			strtoul(v, &v, 10);
		sum += strtoul(v, 0, 10); /* sectors written */
	}
	return sum;
}

struct conf {
	int enabled, idle_s;
	char pins[64]; /* "" = the board's pins from gpio.h */
};

static struct conf read_conf(const char *path)
{
	struct conf c = { 1, 3, "" };
	char buf[1024];
	if (slurp(path, buf, sizeof buf) <= 0)
		return c;
	for (char *l = buf; l && *l; l = strchr(l, '\n'), l = l ? l + 1 : l) {
		if (!strncmp(l, "enabled=", 8))
			c.enabled = l[8] != '0';
		else if (!strncmp(l, "idle_s=", 7))
			c.idle_s = atoi(l + 7);
		else if (!strncmp(l, "pins=", 5)) {
			int n = strcspn(l + 5, "\r\n");
			memcpy(c.pins, l + 5, n < 63 ? n : 63);
			c.pins[n < 63 ? n : 63] = 0;
		}
	}
	return c;
}

/* ---- the lights' pins ------------------------------------------------------------------------------------------- */
#include "gpio.h"

/* Every pin that is an output and changes level for STABLE seconds or more goes into the log: that is how a new
 * board's light pins are found (cover the lens until the lights come on). The IR-cut filter's pins only pulse for
 * about 0.2 s and PTZ motor phases switch every few tens of ms, so they stay out of it. */
#ifndef LOG
#define LOG "/var/run/lightsd.log"
#endif
#define LOG_MAX 50 /* lines: a boot logs about 20, a night 2 more */
#define STABLE 2.0  /* s */

static int pins[8], npins;
static char pins_from[64]; /* the list pins[] was parsed from */

/* "86,87" -> pins[]; only when the list changed */
static void pins_set(const char *list)
{
	if (!strcmp(list, pins_from))
		return;
	for (int i = 0; i < npins; i++) /* a pin that leaves the list goes back to the main program */
		if (taken(pins[i]))
			give_back(pins[i]);
	strncpy(pins_from, list, sizeof pins_from - 1);
	npins = 0;
	for (const char *p = list; *p && npins < 8;) {
		int n = atoi(p);
		if (*p >= '0' && *p <= '9' && n < NGPIO)
			pins[npins++] = n;
		p += strcspn(p, ",");
		p += *p == ',';
	}
}

static int pins_open(void)
{
	int fd = open("/dev/mem", O_RDWR | O_SYNC);
	return fd < 0 || gpio_map(fd) < 0 ? -1 : 0;
}

/* dark: take every lit pin away from the main program; else give back every pin taken */
static void pins_apply(int dark)
{
	for (int i = 0; i < npins; i++) {
		int n = pins[i];
		if (dark && lit(n))
			take(n);
		else if (!dark && taken(n))
			give_back(n);
	}
}

/* the log of output pins that changed level and kept it STABLE seconds */
static void pins_learn(double t)
{
	static signed char logged[NGPIO], cur[NGPIO];
	static double since[NGPIO];
	static int lines;
	static int ready;
	for (int n = 0; n < NGPIO; n++) {
		int v = taken(n) ? 1 : is_out(n) ? level(n) : -1; /* a pin lightsd holds counts as on */
		if (!ready || v != cur[n])
			cur[n] = v, since[n] = t;
		if (!ready)
			logged[n] = v;
		else if (v >= 0 && v != logged[n] && t - since[n] >= STABLE) {
			logged[n] = v;
			if (lines++ < LOG_MAX) {
				char line[64];
				int fd = open(LOG, O_WRONLY | O_CREAT | O_APPEND, 0644);
				if (fd >= 0) {
					write(fd, line, snprintf(line, sizeof line, "%d gpio %d %s\n", (int)t, n, v ? "on" : "off"));
					close(fd);
				}
			}
		}
	}
	ready = 1;
}

static volatile int stop;
static void on_term(int sig)
{
	(void)sig;
	stop = 1;
}

static double now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

/* passes Sofia's output on; an error (no reader) is ignored, so Sofia never notices lightsd */
static void forward(const char *p, int n)
{
	while (n > 0) {
		int w = write(1, p, n);
		if (w <= 0)
			return;
		p += w, n -= w;
	}
}

/* the last of Sofia's two messages in text: 1 first, 0 none, -1 neither */
static int last_message(const char *text)
{
	const char *f = 0, *z = 0, *p;
	for (p = text; (p = strstr(p, FIRST)); p++)
		f = p;
	for (p = text; (p = strstr(p, NONE)); p++)
		z = p;
	return !f && !z ? -1 : f > z;
}

int main(int argc, char **argv)
{
	const char *conf_path = argc > 1 ? argv[1] : CONF;
	if (pins_open() < 0)
		return 1;
	signal(SIGTERM, on_term); /* killed: give the pins back first, or a light stays off until the next day/night change */
	signal(SIGINT, on_term);
	signal(SIGPIPE, SIG_IGN);
	struct stat st;
	int piped = !fstat(0, &st) && S_ISFIFO(st.st_mode), watched = !piped;
	static char buf[4096];
	int keep = 0; /* the end of the last read, kept in buf: a message may be split between two reads */
	unsigned long last_sd = sd_written();
	double busy_until = 0, next = now();
	struct conf c = read_conf(conf_path);
	for (unsigned tick = 0; !stop;) {
		double t = now();
		if (t >= next) {
			unsigned long w = sd_written();
			if (watched || w != last_sd)
				busy_until = t + c.idle_s;
			last_sd = w;
			if (tick++ % 10 == 0) { /* at boot /mnt/custom may not be mounted yet: the board is looked up every time */
				c = read_conf(conf_path);
				pins_set(*c.pins ? c.pins : board_pins());
			}
			pins_apply(c.enabled && t >= busy_until);
			pins_learn(t);
			next = t + 0.1;
		}
		fd_set r;
		FD_ZERO(&r);
		if (piped)
			FD_SET(0, &r);
		struct timeval tv = {0, (long)((next - now()) * 1e6)};
		if (tv.tv_usec < 0)
			tv.tv_usec = 0;
		if (select(piped, &r, 0, 0, &tv) <= 0 || !FD_ISSET(0, &r))
			continue;
		int n = read(0, buf + keep, sizeof buf - 1 - keep);
		if (n <= 0)
			break; /* Sofia ended */
		forward(buf + keep, n);
		n += keep;
		buf[n] = 0;
		int m = last_message(buf);
		if (m >= 0) {
			watched = m;
			if (m)
				busy_until = now() + c.idle_s; /* on now, not at the next tick */
		}
		keep = n < 17 ? n : 17; /* shorter than both messages, so none is seen twice */
		memmove(buf, buf + n - keep, keep);
	}
	pins_set(""); /* gives back every pin it holds */
	return 0;
}
