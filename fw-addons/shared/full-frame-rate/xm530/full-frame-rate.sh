#!/bin/sh
# full-frame-rate add-on: a second video frame buffer for the main stream, so it keeps every frame (25 fps
# instead of 12.5). Stock, these XM530 cameras give the main stream one buffer: while the encoder reads it, the next
# frame has nowhere to go and is dropped. The same fix needs a different knob on each firmware:
#   R80X30-PQ (older video drivers): the video input driver's "buffer" parameter (loadxm530 VI_BUFF, 1,1,1 -> 2,2,1),
#     and the main stream captured straight at 720p instead of 3M, so 2 buffers fit in video memory. Its Sofia has
#     no "VbBlk" setting.
#   X2C-WR (newer drivers, no "buffer" parameter): Encode.json "VbBlk" 1 -> 2 for the main and sub streams. Only when
#     the main stream is captured at 720p (full-sensor-view add-on, modes 720 and crop720, which also give the video memory room
#     for it with mem=21M; the sub stream's 640x360 buffer is small).
# Two calls, both decided here (the one place that knows the rules):
#   full-frame-rate.sh vi_buff   prints VI_BUFF for loadxm530 (rcS, before app.sh; /mnt/mtd is mounted by then)
#   full-frame-rate.sh           from app.sh, just before Sofia (after full-sensor-view.sh): edits Encode.json
# Encode.json is in the read-only custom partition: an edited copy is mounted over it, in RAM only, and only if every
# line it edits is exactly the stock one (on the X2C-WR: as full-sensor-view.sh left it).
# Off: touch /mnt/mtd/full-frame-rate.off; reboot.   On again: rm /mnt/mtd/full-frame-rate.off; reboot.
C=/mnt/custom/CustomConfig; W=/var/full-frame-rate; L=/var/full-frame-rate.log
OFF=/mnt/mtd/full-frame-rate.off

model() {
	grep -q '"Device": "R80X30-PQ"' $C/Isp.json && { echo R80X30-PQ; return; }
	grep -q '"Device": "X2C-WR"' $C/Isp.json && { echo X2C-WR; return; }
	echo other
}
# R80X30-PQ: the stock lines the 720p capture edit needs, each exactly once, and no VbBlk
r80_stock() {
	for s in '"3M": \[36, -1\]' '"CapSize": "3M"' '"MaxSize": "3M"' '"CapSizeSrc": \["3M", "1080P", "720P"\]'; do
		[ "$(grep -c "$s" $C/Encode.json)" = 1 ] || return 1
	done
	! grep -q VbBlk $C/Encode.json
}

if [ "$1" = vi_buff ]; then
	if [ ! -f $OFF ] && [ "$(model)" = R80X30-PQ ] && r80_stock; then echo 2,2,1; else echo 1,1,1; fi
	exit 0
fi

mkdir -p $W; : > $L
log() { echo "$*" >> $L; }
[ -f $OFF ] && { log "off ($OFF): nothing done"; exit 0; }
case $(model) in
R80X30-PQ)
	r80_stock || { log "Encode.json not stock: nothing done"; exit 0; }
	# "Mem" is keyed by the main capture size (its value, mem=36M, is kept)
	sed -e 's/"3M": \[36, -1\]/"720P": [36, -1]/' \
	    -e 's/"CapSize": "3M"/"CapSize": "720P"/' \
	    -e 's/"MaxSize": "3M"/"MaxSize": "720P"/' \
	    -e 's/"CapSizeSrc": \["3M", "1080P", "720P"\]/"CapSizeSrc": ["720P"]/' $C/Encode.json > $W/Encode.json &&
		mount -o bind $W/Encode.json $C/Encode.json
	log "R80X30-PQ: main stream captured at 720p, rc=$?";;
X2C-WR)
	grep -q '"CapSize": "720P"' $C/Encode.json || { log "X2C-WR: main stream not captured at 720p (full-sensor-view mode 720 or crop720 needed): 1 buffer kept"; exit 0; }
	[ "$(grep -c '"VbBlk": 1' $C/Encode.json)" = 2 ] || { log "X2C-WR: Encode.json VbBlk not stock: nothing done"; exit 0; }
	sed 's/"VbBlk": 1/"VbBlk": 2/' $C/Encode.json > $W/Encode.json &&
		mount -o bind $W/Encode.json $C/Encode.json
	log "X2C-WR: VbBlk 2 for the main and sub streams, rc=$?";;
*)	log "not an R80X30-PQ or X2C-WR: nothing done";;
esac
