# RTSP add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set).
# rtspd serves the camera's own video as RTSP on port 554 (README.md). It needs no library.
$CC -static -Os -Wall -I"$COMMON" -o "$WORK/rtspd" rtspd.c -lm
$STRIP "$WORK/rtspd"
cp "$WORK/rtspd" "$TREE/bin/rtspd"; chmod 755 "$TREE/bin/rtspd"
boot_line '/usr/bin/rtspd &'
