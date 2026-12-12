# lights-only-when-watched add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, CC, STRIP, boot_line are set).
# At night the infrared and white lights stay off while no one watches and nothing is recorded (README.md).
[ "$CHIP" = xm530 ] || { echo "ERROR: lights-only-when-watched knows no light pins for $CHIP yet"; exit 1; }
$CC -static -Os -Wall -o "$WORK/lightsd" lightsd.c
$STRIP "$WORK/lightsd"
cp "$WORK/lightsd" "$TREE/bin/lightsd"; chmod 755 "$TREE/bin/lightsd"
# the web app and Home Assistant read and change the config through the webapp add-on's wsdvrip:
# GET/PUT /addon/lights-only-when-watched
mkdir -p "$TREE/share/addon-conf"
echo /mnt/mtd/lights-only-when-watched.conf > "$TREE/share/addon-conf/lights-only-when-watched"
boot_line '/usr/bin/lightsd &'
