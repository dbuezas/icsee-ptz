/* The GPIO access of lightsd.c for the XM530, and the known boards' light pins.
 * It gives NGPIO, gpio_map(), is_out(), level(), lit(), taken(), take(), give_back() and board_pins().
 *
 * XM530: one 32-bit register per GPIO n at 0x10020000 + 4 * n. Bit 10 = output enable, bit 11 = output value.
 *   Sofia writes the whole register (0x400 = light off, 0xC00 = light on) when it changes day/night. Clearing bit
 *   10 alone (0x800) makes the pin an input: the light goes off, and bit 11 still holds what Sofia wants. Sofia does
 *   not rewrite the register until its next change (tested on the X2C-WR).
 */

struct board {
	const char *hw; /* the start of "Hardware" in /mnt/custom/ProductDefinition */
	const char *pins;
};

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

