# lights-only-when-watched add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, CC, STRIP, boot_line are set).
# At night the infrared and white lights stay off while no one watches and nothing is recorded (README.md).
# On the G4-WR (Goke) the infrared LEDs switch on by themselves, from their own light sensor: no software can turn
# them off (README.md).
[ "$CHIP" = xm530 ] || { echo "ERROR: lights-only-when-watched: on $CHIP the lights are not software controlled"; exit 1; }
$CC -static -Os -Wall -o "$WORK/lightsd" lightsd.c
$STRIP "$WORK/lightsd"
cp "$WORK/lightsd" "$TREE/bin/lightsd"; chmod 755 "$TREE/bin/lightsd"
# the web app and Home Assistant read and change the config through the webapp add-on's wsdvrip:
# GET/PUT /addon/lights-only-when-watched
mkdir -p "$TREE/share/addon-conf"
echo /mnt/mtd/lights-only-when-watched.conf > "$TREE/share/addon-conf/lights-only-when-watched"
# lightsd reads Sofia's output (stdout and stderr) and passes it on unchanged to dvrHelper, which logs it
A="$TREE/bin/app.sh"
[ "$(grep -cE '^/usr/bin/Sofia( |$)' "$A")" = 1 ] || { echo "ERROR: $A has no single /usr/bin/Sofia line"; exit 1; }
sed 's#^/usr/bin/Sofia$#/usr/bin/Sofia 2>\&1 | /usr/bin/lightsd#' "$A" > "$A.new"
mv "$A.new" "$A"; chmod 755 "$A"
grep -qx '/usr/bin/Sofia 2>&1 | /usr/bin/lightsd' "$A" || { echo "ERROR: app.sh edit failed"; exit 1; }
