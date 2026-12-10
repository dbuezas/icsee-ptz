# Telnet add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set).
# telnetd starts at boot and asks for the password given here (README.md). There is no default password.
[ -n "${TELNET_PASS:-}" ] || { echo "ERROR: the telnet add-on needs a password: TELNET_PASS=... ./build.sh ..."; exit 1; }
$CC -static -Os -Wall -I"$COMMON" -o "$WORK/telnetd" telnetd.c -lm
$STRIP "$WORK/telnetd"
cp "$WORK/telnetd" "$TREE/bin/telnetd"; chmod 755 "$TREE/bin/telnetd"
ln -sf telnetd "$TREE/bin/xfer"   # the file transfer built into telnetd (README.md)
printf '%s\n' "$TELNET_PASS" > "$TREE/telnet.pass"; chmod 600 "$TREE/telnet.pass"
boot_line '/usr/bin/telnetd'
