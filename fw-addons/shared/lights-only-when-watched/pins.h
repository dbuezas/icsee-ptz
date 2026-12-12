/* The lights' pins, per board, for lightsd.c.
 *
 * XM530: one 32-bit register per GPIO at 0x10020000 + 4 * n. Bit 10 = output enable, bit 11 = output value. Sofia
 * writes the whole register (0x400 = light off, 0xC00 = light on) when it changes day/night. Clearing bit 10 alone
 * (0x800) makes the pin an input: the light goes off, and bit 11 still holds what Sofia wants. Sofia does not
 * rewrite the register until its next change (tested on the X2C-WR).
 */
#define XM530_GPIO 0x10020000
#define XM530_OE 0x400
#define XM530_VAL 0x800

struct board {
	const char *name; /* "Device" in /mnt/custom/CustomConfig/Device.json */
	int pins[4];      /* GPIO numbers of its lights, -1 ends the list */
};

static const struct board boards[] = {
	{ "X2C-WR", { 86, -1 } }, /* infrared LEDs (164 and 165 pulse the IR-cut filter) */
};

static volatile unsigned *gpio[4];
static int npins;

static int pins_open(void)
{
	char buf[2048], *d;
	if (slurp("/mnt/custom/CustomConfig/Device.json", buf, sizeof buf) <= 0 || !(d = strstr(buf, "\"Device\""))) {
		fprintf(stderr, "lightsd: no Device.json\n");
		return -1;
	}
	d = strchr(d + 8, '"');
	const struct board *b = 0;
	for (unsigned i = 0; d && i < sizeof boards / sizeof *boards; i++)
		if (!strncmp(d + 1, boards[i].name, strlen(boards[i].name)) && d[1 + strlen(boards[i].name)] == '"')
			b = &boards[i];
	if (!b) {
		fprintf(stderr, "lightsd: this board's lights are unknown\n");
		return -1;
	}
	int fd = open("/dev/mem", O_RDWR | O_SYNC);
	if (fd < 0)
		return -1;
	volatile unsigned *base = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, XM530_GPIO);
	if (base == MAP_FAILED)
		return -1;
	for (npins = 0; npins < 4 && b->pins[npins] >= 0; npins++)
		gpio[npins] = base + b->pins[npins];
	return 0;
}

/* dark: take every lit pin away from Sofia; else give back every pin taken */
static void pins_apply(int dark)
{
	for (int i = 0; i < npins; i++) {
		unsigned v = *gpio[i];
		if (dark && (v & (XM530_OE | XM530_VAL)) == (XM530_OE | XM530_VAL))
			*gpio[i] = v & ~XM530_OE;
		else if (!dark && (v & (XM530_OE | XM530_VAL)) == XM530_VAL)
			*gpio[i] = v | XM530_OE;
	}
}
