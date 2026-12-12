# lights-only-when-watched add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, CC, STRIP, boot_line are set).
# At night the infrared and white lights stay off while no one watches and nothing is recorded (README.md).
# pins.h has the GPIO code for both chips; -DCHIP_XM530 or -DCHIP_GOKE picks one
$CC -static -Os -Wall -DCHIP_$(echo "$CHIP" | tr a-z A-Z) -o "$WORK/lightsd" lightsd.c
$STRIP "$WORK/lightsd"
cp "$WORK/lightsd" "$TREE/bin/lightsd"; chmod 755 "$TREE/bin/lightsd"
# the web app and Home Assistant read and change the config through the webapp add-on's wsdvrip:
# GET/PUT /addon/lights-only-when-watched
mkdir -p "$TREE/share/addon-conf"
echo /mnt/mtd/lights-only-when-watched.conf > "$TREE/share/addon-conf/lights-only-when-watched"
boot_line '/usr/bin/lightsd &'
