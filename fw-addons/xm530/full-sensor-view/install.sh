# full-sensor-view add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, WORK, boot_line are set). See README.md.
# The isp stays stock in the image; full-sensor-view.sh patches a copy in RAM at boot (1080 mode). Check here that it patches.
cc -O2 -Wall -o "$WORK/isp_nr_off_host" isp_nr_off.c
"$WORK/isp_nr_off_host" "$TREE/bin/isp" "$WORK/isp_check" || { echo "ERROR: this isp cannot be patched"; exit 1; }
$CC -static -Os -Wall -o "$WORK/isp_nr_off" isp_nr_off.c
$STRIP "$WORK/isp_nr_off"
cp "$WORK/isp_nr_off" "$TREE/bin/isp_nr_off"; chmod 755 "$TREE/bin/isp_nr_off"
cp full-sensor-view.sh "$TREE/bin/full-sensor-view.sh"; chmod 755 "$TREE/bin/full-sensor-view.sh"
boot_line '/usr/bin/full-sensor-view.sh'
