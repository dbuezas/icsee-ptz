/* lightsd: the lights-only-when-watched add-on (README.md). At night the camera's main program turns on the infrared
 * (and white) lights; lightsd keeps them off while no one watches the video and nothing is written to the SD card.
 *
 *   lightsd [conf]        default /mnt/mtd/lights-only-when-watched.conf
 *
 * Every 100 ms it reads:
 * - watched: the IP packets the camera itself sent (forwarded and loopback packets left out) in the last second.
 *   Video is at least one packet a frame, 30 to 100 a second; with no viewer the camera sends 1 to 3 a second, 12
 *   at most (Home Assistant's polls, MQTT, NTP). Every way of watching counts: RTSP, DVRIP, the web app, the phone
 *   app.
 * - recording: the sectors written to an SD card (/proc/diskstats) went up.
 * And once a second the config file: enabled=0 turns the add-on off (the lights work as stock); pins=86,87 sets the
 * light pins (default: the board's, from gpio.h). A missing file means on. The lights are kept off from idle_s
 * (default 3) seconds after the last of these, while the add-on is on, so a stream that stalls for a moment does not
 * turn them off.
 *
 * The main program stays the single source of truth for what the lights should do (it decides day or night):
 * lightsd never writes a light's on/off value. It only takes the light's pin away from the main program (the pin
 * becomes an input, so the light goes off) and gives it back (an output again, with the value the main program last
 * wrote). Checked every 100 ms, so a light the main program turns on while the camera is not watched is off again
 * within 0.1 s.
 */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define CONF "/mnt/mtd/lights-only-when-watched.conf"
#define WATCH_PKTS 25 /* packets in 1 s: watched */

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

/* IP packets the camera sent itself (OutRequests), less those on loopback */
static unsigned long sent_packets(void)
{
	static char buf[4096];
	unsigned long out = 0, lo = 0;
	if (slurp("/proc/net/snmp", buf, sizeof buf) > 0) {
		char *v = strstr(buf, "\nIp: "); /* the second "Ip:" line has the numbers */
		if (v) {
			v += 5;
			for (int i = 0; i < 9 && v; i++) /* OutRequests is the 10th number */
				v = strchr(v, ' '), v = v ? v + 1 : v;
			if (v)
				out = strtoul(v, 0, 10);
		}
	}
	if (slurp("/proc/net/dev", buf, sizeof buf) > 0) {
		char *v = strstr(buf, "lo:");
		if (v) {
			v += 3;
			for (int i = 0; i < 9; i++) /* rx: bytes packets errs drop fifo frame compressed multicast; tx: bytes packets */
				strtoul(v, &v, 10);
			lo = strtoul(v, 0, 10);
		}
	}
	return out - lo;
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

int main(int argc, char **argv)
{
	const char *conf_path = argc > 1 ? argv[1] : CONF;
	if (pins_open() < 0)
		return 1;
	signal(SIGTERM, on_term); /* killed: give the pins back first, or a light stays off until the next day/night change */
	signal(SIGINT, on_term);
	unsigned long sent[10], last_sd = sd_written(); /* sent[]: the packet counter of the last 10 ticks */
	for (int i = 0; i < 10; i++)
		sent[i] = sent_packets();
	double busy_until = now() + 60; /* lights as stock for the first minute after boot */
	struct conf c = read_conf(conf_path);
	for (unsigned tick = 0; !stop; tick++) {
		usleep(100000);
		double t = now();
		unsigned long s = sent_packets(), w = sd_written();
		if (s - sent[tick % 10] >= WATCH_PKTS || w != last_sd) /* sent[tick % 10]: 1 s ago */
			busy_until = t + c.idle_s;
		sent[tick % 10] = s;
		last_sd = w;
		if (tick % 10 == 0) { /* at boot /mnt/custom may not be mounted yet: the board is looked up every time */
			c = read_conf(conf_path);
			pins_set(*c.pins ? c.pins : board_pins());
		}
		pins_apply(c.enabled && t >= busy_until);
		pins_learn(t);
	}
	pins_set(""); /* gives back every pin it holds */
	return 0;
}
