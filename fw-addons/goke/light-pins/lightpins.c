/* lightpins: the light pins panel of the web app (Device tab) on the Goke G4-WR (README.md). The XM530 cameras get
 * the same panel from lightsd (../../shared/lights-only-when-watched/lightsd.c, panel()); this is the same protocol.
 *
 *   lightpins &      (from AppRun.sh, before App)
 *
 * PANEL (in RAM) holds the pins' state. The web app writes one command into it through wsdvrip's /addon/light-pins
 * (cmd=ir_on, ir_off, cut_night, cut_day); lightpins runs it within 0.1 s and writes the state again, without the
 * command: ir_pin=16, ir=on|off|input, cut_pins=56,58, cut=night|day|input|-, and sensor_pin=57, sensor=high|low
 * (the light sensor; high = dark, from App's code). The camera has no white LED, so no white_* lines.
 * This sets the pins by hand, whatever the day/night mode: App changes them again at its next day/night switch or
 * mode change.
 *
 * The pins (re/led-pins/led-pins-G4-WR.md): GPIO n = group n / 8, bit n % 8, on PL061 blocks at 0x120B0000 +
 * group * 0x1000. A bit's data register is at block + (4 << bit): a write there changes only that bit, so App's
 * writes to the other pins of the group are never undone. The direction register is at block + 0x400.
 * App writes the pins through /dev/xm_gpio (XmGpio.ko). XmGpio.ko keeps no copy of the levels and runs no timer:
 * XmGpioApi_write reads the data register, and writes it only if the level differs from the wanted one. So a level
 * set here stays until App's next write to that pin. lightpins never changes a pin's direction or pin mux: a pin
 * that is not an output (App has not set it up yet, at boot) is left alone and shows as "input".
 * App uses /dev/xm_gpio with owner names; lightpins goes through /dev/mem, so it never takes a pin from App.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef PANEL
#define PANEL "/var/run/light-pins"
#endif
#define GPIO_BASE 0x120B0000
#define GROUPS 8 /* groups 0..7: GPIO 0..63 */

#define IR 16        /* "IR_CTRL", App: high at night (some modes only); maybe not wired */
#define CUT_NIGHT 56 /* IR-cut coil: App pulses 56 for night (filter out), */
#define CUT_DAY 58   /* 58 for day (filter in) */
#define SENSOR 57    /* light sensor input, high = dark */

static volatile unsigned *gpio;
#define REG(n, off) gpio[((n) / 8 * 0x1000 + (off)) / 4]
static int is_out(int n) { return (REG(n, 0x400) >> (n % 8)) & 1; }
static int level(int n) { return REG(n, 4 << (n % 8)) != 0; }
static void set(int n, int v) { REG(n, 4 << (n % 8)) = v ? 1u << (n % 8) : 0; }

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

/* App's IR-cut sequence (SetIRCut): the other side low, this side high for 0.2 s, then low */
static const char *pulse(int on, int other, const char *name)
{
	if (!is_out(on) || !is_out(other))
		return "input";
	set(other, 0);
	set(on, 1);
	usleep(200000);
	set(on, 0);
	return name;
}

static const char *ir_state(void) { return !is_out(IR) ? "input" : level(IR) ? "on" : "off"; }

static void panel(void)
{
	static const char *cut = "-"; /* the last pulse from the panel */
	char buf[512], out[256];
	int n = slurp(PANEL, buf, sizeof buf);
	char *cmd = n > 0 ? strstr(buf, "cmd=") : 0;
	if (cmd && (cmd == buf || cmd[-1] == '\n')) {
		cmd += 4;
		cmd[strcspn(cmd, "\r\n")] = 0;
		if (!strcmp(cmd, "ir_on") || !strcmp(cmd, "ir_off")) {
			if (is_out(IR))
				set(IR, cmd[4] == 'n');
		} else if (!strcmp(cmd, "cut_night"))
			cut = pulse(CUT_NIGHT, CUT_DAY, "night");
		else if (!strcmp(cmd, "cut_day"))
			cut = pulse(CUT_DAY, CUT_NIGHT, "day");
	}
	int len = snprintf(out, sizeof out, "ir_pin=%d\nir=%s\ncut_pins=%d,%d\ncut=%s\nsensor_pin=%d\nsensor=%s\n", IR,
	                   ir_state(), CUT_NIGHT, CUT_DAY, cut, SENSOR, level(SENSOR) ? "high" : "low");
	if (n == len && !strcmp(buf, out))
		return; /* the file already says it */
	int fd = open(PANEL ".new", O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return;
	int ok = write(fd, out, len) == len;
	close(fd);
	if (ok)
		rename(PANEL ".new", PANEL);
}

int main(void)
{
	int fd = open("/dev/mem", O_RDWR | O_SYNC);
	if (fd < 0)
		return 1;
	gpio = mmap(0, GROUPS * 0x1000, PROT_READ | PROT_WRITE, MAP_SHARED, fd, GPIO_BASE);
	close(fd);
	if (gpio == MAP_FAILED)
		return 1;
	if (mkdir("/var/run", 0755) && errno != EEXIST) /* /var is a fresh ramfs at boot */
		return 1;
	for (;;) {
		panel();
		usleep(100000);
	}
}
