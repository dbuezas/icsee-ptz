/* The lights' pins, for lightsd.c. Built for one chip: -DCHIP_XM530 or -DCHIP_GOKE.
 *
 * XM530: one 32-bit register per GPIO n at 0x10020000 + 4 * n. Bit 10 = output enable, bit 11 = output value.
 *   Sofia writes the whole register (0x400 = light off, 0xC00 = light on) when it changes day/night. Clearing bit
 *   10 alone (0x800) makes the pin an input: the light goes off, and bit 11 still holds what Sofia wants. Sofia does
 *   not rewrite the register until its next change (tested on the X2C-WR).
 * Goke (PL061-like): GPIO n is bit n % 8 of group n / 8, at 0x120B0000 + 0x1000 * group: data at +0x3FC, direction
 *   (1 = output) at +0x400. Taking a pin = clearing its direction bit; lightsd remembers which pins it took.
 *
 * Every pin that is an output and changes level for 2 s or more goes into the log (/var/run/lightsd.log): that is
 * how a new board's light pins are found (cover the lens until the lights come on). The IR-cut filter's pins only
 * pulse for about 0.2 s and PTZ motor phases switch every few tens of ms, so they stay out of it.
 */
#define LOG "/var/run/lightsd.log"
#define LOG_MAX 300 /* lines */
#define STABLE 2.0  /* s */

struct board {
	const char *hw; /* the start of "Hardware" in /mnt/custom/ProductDefinition */
	const char *pins;
};

#ifdef CHIP_XM530
#define NGPIO 256
static const struct board boards[] = {
	{ "XM530V200_X2C-WR", "86" }, /* infrared LEDs (164 and 165 pulse the IR-cut filter) */
};
static volatile unsigned *base;
static int gpio_map(int fd)
{
	base = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0x10020000);
	return base == MAP_FAILED ? -1 : 0;
}
static int is_out(int n) { return base[n] & 0x400; }
static int level(int n) { return (base[n] & 0x800) != 0; }
static int lit(int n) { return (base[n] & 0xC00) == 0xC00; }           /* Sofia wants it on, and it is on */
static int taken(int n) { return (base[n] & 0xC00) == 0x800; }         /* Sofia wants it on, lightsd holds it */
static void take(int n) { base[n] &= ~0x400u; }
static void give_back(int n) { base[n] |= 0x400; }
#endif

#ifdef CHIP_GOKE
#define NGPIO 80
static const struct board boards[] = {
	{ "", "" }, /* none known yet */
};
static volatile unsigned *grp[NGPIO / 8];
static unsigned took[NGPIO / 8]; /* the pins lightsd made inputs */
static int gpio_map(int fd)
{
	for (int g = 0; g < NGPIO / 8; g++)
		if ((grp[g] = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0x120B0000 + 0x1000 * g)) == MAP_FAILED)
			return -1;
	return 0;
}
#define DATA(n) grp[(n) / 8][0x3FC / 4]
#define DIR(n) grp[(n) / 8][0x400 / 4]
#define BIT(n) (1u << (n) % 8)
static int is_out(int n) { return DIR(n) & BIT(n); }
static int level(int n) { return (DATA(n) & BIT(n)) != 0; }
static int lit(int n) { return is_out(n) && level(n); }
static int taken(int n) { return (took[n / 8] & BIT(n)) != 0; }
static void take(int n) { DIR(n) &= ~BIT(n); took[n / 8] |= BIT(n); }
static void give_back(int n) { DIR(n) |= BIT(n); took[n / 8] &= ~BIT(n); }
#endif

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

/* the board's pins from the table, "" if unknown */
static const char *board_pins(void)
{
	char buf[2048], *h;
	if (slurp("/mnt/custom/ProductDefinition", buf, sizeof buf) <= 0 || !(h = strstr(buf, "\"Hardware\"")))
		return "";
	h = strchr(h + 10, '"'); /* the value's opening quote */
	for (unsigned i = 0; h && i < sizeof boards / sizeof *boards; i++)
		if (*boards[i].hw && !strncmp(h + 1, boards[i].hw, strlen(boards[i].hw)))
			return boards[i].pins;
	return "";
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
					write(fd, line, snprintf(line, sizeof line, "%.1f gpio %d %s\n", t, n, v ? "on" : "off"));
					close(fd);
				}
			}
		}
	}
	ready = 1;
}
