# mqtt-onvif-events add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set).
# eventd passes Sofia's motion and person alarms to MQTT (with Home Assistant discovery) and to ONVIF (README.md).
$CC -static -Os -Wall -I"$COMMON" -o "$WORK/eventd" eventd.c -lm
$STRIP "$WORK/eventd"
cp "$WORK/eventd" "$TREE/bin/eventd"; chmod 755 "$TREE/bin/eventd"
boot_line '/usr/bin/eventd &'
