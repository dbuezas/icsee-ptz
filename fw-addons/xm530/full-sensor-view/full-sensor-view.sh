#!/bin/sh
# full-sensor-view add-on: runs from /usr/bin/app.sh before Sofia. The mode comes from /mnt/mtd/full-sensor-view.mode:
#   1080            whole sensor, real 1080p, 3D noise reduction off, video memory 11 MB (mem=21M); 720P selectable live.
#   720 (default)   whole sensor scaled down to 720p, 3D noise reduction on, video memory 11 MB (mem=21M): room for
#                   the second frame buffer that the full-frame-rate add-on gives the main stream (stock drops every
#                   other frame).
#   crop720         the stock 720p window from the middle of the sensor, encoded at 720p (no upscale), noise reduction
#                   on, video memory 11 MB (mem=21M), room for full-frame-rate.
#   crop720up1080   nothing changed (stock): the 720p window scaled up to 1080p, as the camera ships.
# Change: echo 1080 > /mnt/mtd/full-sensor-view.mode; reboot.   Back to 720: rm /mnt/mtd/full-sensor-view.mode; reboot.
# It writes edited copies of the camera's own Encode.json and Isp.json (custom partition, read-only) and mounts
# them over the real ones, in RAM only, and only if every original line is exactly the stock X2C-WR one.
C=/mnt/custom/CustomConfig; W=/var/full-sensor-view; L=/var/full-sensor-view.log; T=/mnt/mtd/full-sensor-view.memtry
mkdir -p $W; : > $L
log() { echo "$*" >> $L; }
MODE=$(cat /mnt/mtd/full-sensor-view.mode 2>/dev/null)
case "$MODE" in 1080|crop720|crop720up1080) ;; *) MODE=720;; esac
log "mode $MODE"
grep -q '"Device": "X2C-WR"' $C/Isp.json || { log "not an X2C-WR: nothing done"; exit 0; }

# Each stock line must be there exactly once (the edits below rely on it).
for s in '"1080P": \[-1, 22\]' '"CapWHXY": \[1280, 720, 0, 0\]' '"CapSize": "1080P"' '"MaxSize": "1080P"' \
	'"CapSizeSrc": \["1080P"\]'; do
	[ "$(grep -c "$s" $C/Encode.json)" = 1 ] || { log "Encode.json not stock ($s): nothing done"; exit 0; }
done
for s in '"ResolutionSns": "1M"' '"Resolution": "2M"'; do
	[ "$(grep -c "$s" $C/Isp.json)" = 1 ] || { log "Isp.json not stock ($s): nothing done"; exit 0; }
done
[ "$(grep -c '"VbBlk": 1' $C/Encode.json)" = 2 ] || { log "Encode.json not stock (VbBlk): nothing done"; exit 0; }

# The edits per mode, as sed scripts: $W/enc.sed for Encode.json, $W/isp.sed for Isp.json.
whole() {	# the whole sensor: 1080p sensor mode, 1920x1080 capture
	echo 's/"CapWHXY": \[1280, 720, 0, 0\]/"CapWHXY": [1920, 1080, 0, 0]/' >> $W/enc.sed
	echo 's/"ResolutionSns": "1M"/"ResolutionSns": "2M"/' > $W/isp.sed
}
main720() {	# the main stream encoded at 720p
	cat >> $W/enc.sed <<-'EOF'
	s/"1080P": \[-1, 22\]/"720P": [-1, 22]/
	s/"CapSize": "1080P"/"CapSize": "720P"/
	s/"MaxSize": "1080P"/"MaxSize": "720P"/
	s/"CapSizeSrc": \["1080P"\]/"CapSizeSrc": ["720P"]/
	EOF
}
mem21() {	# 1 MB more video memory (mem=21M): room for the main stream's second frame buffer (full-frame-rate)
	echo 's/"720P": \[-1, 22\]/"720P": [-1, 21]/' >> $W/enc.sed
}
: > $W/enc.sed; : > $W/isp.sed
case $MODE in
1080)    MEM=21; whole
         echo 's/"1080P": \[-1, 22\]/"1080P": [-1, 21]/' >> $W/enc.sed
         echo 's/"CapSizeSrc": \["1080P"\]/"CapSizeSrc": ["1080P", "720P"]/' >> $W/enc.sed;;
720)     MEM=21; whole; main720; mem21;;
crop720) MEM=21; main720; mem21;;
crop720up1080) MEM=22;;
esac

# The memory split is a kernel boot argument. Sofia would set it too and reboot, but its own reboot once hung the
# camera, so set it here, before Sofia starts. One try per value: if it does not take, go on and leave it to Sofia.
if ! grep -q "mem=${MEM}M " /proc/cmdline; then
	if [ "$(cat $T 2>/dev/null)" != $MEM ]; then
		A=$(sed "s/mem=[0-9]*M/mem=${MEM}M/" /proc/cmdline)
		case "$A" in
		mem=${MEM}M\ *mtdparts=*)
			echo $MEM > $T; sync
			/usr/bin/armbenv -s bootargs "$A" >> $L 2>&1
			log "set mem=${MEM}M, reboot"; reboot; sleep 60;;
		esac
	fi
	log "mem=${MEM}M did not take: left to Sofia"
else
	rm -f $T
fi
[ $MODE = crop720up1080 ] && { log "crop720up1080 (stock): config left as it is"; exit 0; }

sed -f $W/enc.sed $C/Encode.json > $W/Encode.json && sed -f $W/isp.sed $C/Isp.json > $W/Isp.json &&
	mount -o bind $W/Encode.json $C/Encode.json && mount -o bind $W/Isp.json $C/Isp.json
log "config in place, rc=$?"
if [ $MODE = 1080 ]; then
	/usr/bin/isp_nr_off /usr/bin/isp /var/isp_nr_off >> $L 2>&1 && mount -o bind /var/isp_nr_off /usr/bin/isp
	log "isp without noise reduction in place, rc=$?"
fi
