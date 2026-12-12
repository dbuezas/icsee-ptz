/* The GPIO access of lightsd.c for the XM530, and the known boards' light pins.
 * It gives NGPIO, gpio_map(), is_out(), level(), lit(), taken(), take(), give_back(), reg(), set_reg() and board().
 *
 * XM530: one 32-bit register per GPIO n at 0x10020000 + 4 * n. Bit 10 = output enable, bit 11 = output value.
 *   Sofia writes the whole register (0x400 = light off, 0xC00 = light on) when it changes day/night. Clearing bit
 *   10 alone (0x800) makes the pin an input: the light goes off, and bit 11 still holds what Sofia wants. Sofia does
 *   not rewrite the register until its next change (tested on the X2C-WR, R80X30-PQ).
 *   The low bits pick the pin's function: a white LED dimmed by PWM is on as 0x002 (pin = PWM output). lightsd
 *   takes that pin by writing 0x000 (a plain input: the LED goes off), a value the main program never writes, and
 *   gives it back by writing 0x002 again (tested on the R80X30-PQ: wall lit, then black, then lit).
 *   The camera's isp program writes these registers, only when day/night or the mode changes (re/led-pins/).
 * The IR-cut filter is a small motor on two pins: a 0.2 s pulse (0xC00, then 0x400) on one moves it one way.
 */

struct board {
	const char *hw;   /* the start of "Hardware" in /mnt/custom/ProductDefinition */
	const char *pins; /* the lights lightsd keeps off (the infrared LEDs) */
	int ir, white, cut_night, cut_day; /* for the light pins panel; -1: none */
	unsigned white_on;                 /* the white LED's register value when on */
};

#define NGPIO 256
static const struct board boards[] = {
	/* GPIO 87 is the white LED pin of this design, with no LED fitted */
	{ "XM530V200_X2C-WR", "86", 86, -1, 165, 164, 0 },
	/* white LED: PWM, on = 0x002, off = 0x400 */
	{ "XM530_R80X30-PQ", "39", 39, 41, 1, 2, 0x002 },
};
static const struct board none = { "", "", -1, -1, -1, -1, 0 };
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
static int white_lit(int n, unsigned on) { return on && base[n] == on; }
static int white_taken(int n, unsigned on) { return on && base[n] == 0; }
static unsigned reg(int n) { return base[n]; }
static void set_reg(int n, unsigned v) { base[n] = v; }


/* this board's entry in the table, `none` if unknown */
static const struct board *board(void)
{
	char buf[2048], *h;
	if (slurp("/mnt/custom/ProductDefinition", buf, sizeof buf) <= 0 || !(h = strstr(buf, "\"Hardware\"")))
		return &none;
	h = strchr(h + 10, '"'); /* the value's opening quote */
	for (unsigned i = 0; h && i < sizeof boards / sizeof *boards; i++)
		if (*boards[i].hw && !strncmp(h + 1, boards[i].hw, strlen(boards[i].hw)))
			return &boards[i];
	return &none;
}

