# digital-zoom add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set). See README.md.
# Needs full-sensor-view mode 720 at run time; anywhere else the daemon touches nothing.
$CC -static -Os -Wall -o "$WORK/digital-zoom" digital-zoom.c -lm
$STRIP "$WORK/digital-zoom"
cp "$WORK/digital-zoom" "$TREE/bin/digital-zoom"; chmod 755 "$TREE/bin/digital-zoom"
boot_line '/usr/bin/digital-zoom -d 2>/var/digital-zoom.log &'
