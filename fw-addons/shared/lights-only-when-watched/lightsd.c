/* lightsd: the lights-only-when-watched add-on (README.md). At night the camera's main program turns on the infrared
 * (and white) lights; lightsd keeps them off while no one watches the video and nothing is written to the SD card.
 *
 *   lightsd [conf]        default /mnt/mtd/lights-only-when-watched.conf
 *
 * Once a second it reads:
 * - watched: the IP packets the camera itself sent (forwarded and loopback packets left out) in the last 3 s. Video
 *   is at least one packet a frame, 30 to 100 a second; with no viewer the camera sends 1 to 3 a second (Home
 *   Assistant's polls, MQTT, NTP). Every way of watching counts: RTSP, DVRIP, the web app, the phone app.
 * - recording: the sectors written to an SD card (/proc/diskstats) went up.
 * - the config file: enabled=0 turns the add-on off (the lights work as stock). A missing file means on.
 * The lights are kept off from idle_s (default 30) seconds after the last of these, while the add-on is on.
 *
 * The main program stays the single source of truth for what the lights should do (it decides day or night):
 * lightsd never writes a light's on/off value. It only takes the light's pin away from the main program (the pin
 * becomes an input, so the light goes off) and gives it back (an output again, with the value the main program last
 * wrote). Checked every 100 ms, so a light the main program turns on while the camera is not watched is off again
 * within 0.1 s.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define CONF "/mnt/mtd/lights-only-when-watched.conf"
#define WATCH_PKTS 45 /* packets in 3 s: watched */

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
		unsigned maj, min, n;
		unsigned long f[7];
		char name[32];
		if (sscanf(l, "%u %u %31s %lu %lu %lu %lu %lu %lu %lu%n", &maj, &min, name, &f[0], &f[1], &f[2], &f[3], &f[4],
			   &f[5], &f[6], &n) >= 10 &&
		    !strncmp(name, "mmcblk", 6) && !strchr(name, 'p'))
			sum += f[6]; /* sectors written */
	}
	return sum;
}

struct conf {
	int enabled, idle_s;
};

static struct conf read_conf(const char *path)
{
	struct conf c = { 1, 30 };
	char buf[1024];
	if (slurp(path, buf, sizeof buf) <= 0)
		return c;
	for (char *l = buf; l && *l; l = strchr(l, '\n'), l = l ? l + 1 : l) {
		if (!strncmp(l, "enabled=", 8))
			c.enabled = l[8] != '0';
		else if (!strncmp(l, "idle_s=", 7))
			c.idle_s = atoi(l + 7);
	}
	return c;
}

/* ---- the lights' pins ------------------------------------------------------------------------------------------- */
#include "pins.h"

static double now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

int main(int argc, char **argv)
{
	const char *conf_path = argc > 1 ? argv[1] : CONF;
	for (int i = 0; pins_open() < 0; i++) /* at boot, /mnt/custom may not be mounted yet */
		if (i == 12)
			return 1;
		else
			sleep(5);
	unsigned long pk[3] = { 0, 0, 0 }, last_sent = sent_packets(), last_sd = sd_written();
	double t = now(), busy_until = t + 60; /* lights as stock for the first minute after boot */
	struct conf c = read_conf(conf_path);
	int dark = 0, tick = 0;
	for (;;) {
		usleep(100000);
		if (++tick % 10 == 0) { /* once a second */
			t = now();
			unsigned long s = sent_packets(), w = sd_written();
			pk[tick / 10 % 3] = s - last_sent;
			last_sent = s;
			c = read_conf(conf_path);
			if (pk[0] + pk[1] + pk[2] >= WATCH_PKTS || w != last_sd)
				busy_until = t + c.idle_s;
			last_sd = w;
			dark = c.enabled && t >= busy_until;
		}
		pins_apply(dark);
	}
}
