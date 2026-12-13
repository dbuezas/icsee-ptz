# lights-only-when-watched add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, WORK, CC, STRIP, boot_line are set).
# At night the infrared and white lights stay off while no one watches and nothing is recorded (README.md).
# On the G4-WR (Goke) the infrared LEDs switch on by themselves, from their own light sensor: no software can turn
# them off (README.md).
[ "$CHIP" = xm530 ] || { echo "ERROR: lights-only-when-watched: on $CHIP the lights are not software controlled"; exit 1; }
# The config is in /mnt/mtd/Config, which a factory reset empties. At boot, a missing file is written: enabled=1 on
# the first boot of this image (installing turns the add-on on), enabled=0 after that (a factory reset turns it off).
# The image is told apart by a build stamp kept outside Config. A file from before this change is moved in.
CONF=/mnt/mtd/Config/lights-only-when-watched.conf OLD=/mnt/mtd/lights-only-when-watched.conf
MARK=/mnt/mtd/lights-only-when-watched.image ID=$(date +%s)
boot_line "[ -e $CONF ] || { if [ -e $OLD ]; then mv $OLD $CONF; elif [ \"\$(cat $MARK 2>/dev/null)\" = $ID ]; then echo enabled=0 > $CONF; else echo enabled=1 > $CONF; fi; }; [ \"\$(cat $MARK 2>/dev/null)\" = $ID ] || echo $ID > $MARK"
$CC -static -Os -Wall -DCONF_PATH=\"$CONF\" -o "$WORK/lightsd" lightsd.c
$STRIP "$WORK/lightsd"
cp "$WORK/lightsd" "$TREE/bin/lightsd"; chmod 755 "$TREE/bin/lightsd"
# the web app and Home Assistant read and change the config through the webapp add-on's wsdvrip:
# GET/PUT /addon/lights-only-when-watched
mkdir -p "$TREE/share/addon-conf"
echo $CONF > "$TREE/share/addon-conf/lights-only-when-watched"
# the light pins panel: GET/PUT /addon/light-pins, a file in RAM that lightsd answers (lightsd.c)
echo /var/run/light-pins > "$TREE/share/addon-conf/light-pins"
# lightsd starts Sofia on a pseudo-terminal, reads its output and passes it on unchanged to dvrHelper (lightsd.c)
A="$TREE/bin/app.sh"
[ "$(grep -cE '^/usr/bin/Sofia( |$)' "$A")" = 1 ] || { echo "ERROR: $A has no single /usr/bin/Sofia line"; exit 1; }
sed 's#^/usr/bin/Sofia$#/usr/bin/lightsd -- /usr/bin/Sofia#' "$A" > "$A.new"
mv "$A.new" "$A"; chmod 755 "$A"
grep -qx '/usr/bin/lightsd -- /usr/bin/Sofia' "$A" || { echo "ERROR: app.sh edit failed"; exit 1; }
