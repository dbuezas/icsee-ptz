#!/bin/sh
# faster-wifi-reconnection add-on: stands in for /usr/sbin/wpa_supplicant (the real one is /usr/lib/faster-wifi-reconnection/wpa_supplicant).
# It always runs the real one with -d -t, its output going through awk, for two things:
# - Log: always kept in /var/tmp/wpa.log (RAM). It rotates: at 300 KB it becomes wpa.log.1 and a new one starts, so
#   the newest 300-600 KB are always there (the join that worked, not only the first tries) and RAM use is capped.
#   Early after boot (uptime < 30 min) the atbm driver log is raised too (see below).
# - Fast retry: awk notes the join state in /var/tmp/wpa.state and wpawatch.sh sends SIGHUP (reload: drop the try,
#   forget the temp-disable penalty, scan and join again at once) when a join gets no key message within 1 s, or when
#   the network is temp-disabled. A key message while connected (the router's group rekey) does not change the state:
#   it used to set X, and 3 s later wpawatch cut a working connection ("nothing on the learned channel").
#   wpa_supplicant 2.6 waits a fixed 10 s for that message and then adds a growing
#   penalty; on the R80X30-PQ most joins never get it (README.md), so each try took ~20 s instead of ~5 s.
# - Short scans: wpa_supplicant runs on a copy of its config in RAM (/var/tmp/wpa.run.conf). awk notes the channel
#   the network was found on; wpawatch.sh then reloads with that one channel only (scan_freq), so a retry scans one
#   channel instead of all (~0.1 s instead of ~1.8 s). Every 10th retry, and when the learned channel shows nothing
#   for 3 s, it scans all channels again. Each start begins with a full scan. Nothing is pinned: a new router or
#   channel is found by the next full scan.
#
# wlandaemon restarts wpa_supplicant on every WiFi retry. It stops the old one by looking for a process whose
# command name is "wpa_supplicant", so the real program must run under exactly that name (found through PATH, not
# started by its full path), with no shell around it. Otherwise wlandaemon never stops it, copies pile up and fight
# over the WiFi, and the camera stays offline. As a second guard, each start first kills the copy this wrapper
# started before (the only ones whose command line ends in "-d -t"). No other add-on has "wpa_supplicant" in its
# command line.
REALDIR=/usr/lib/faster-wifi-reconnection
LOG=/var/tmp/wpa.log
STATE=/var/tmp/wpa.state
RUNCONF=/var/tmp/wpa.run.conf
FREQ=/var/tmp/wpa.freq
M=/sys/module/xm713g/parameters/atbm_printk_mask
DRV=/var/tmp/drv.log
read up _ < /proc/uptime; up=${up%%.*}
size=0; [ -f "$LOG" ] && size=$(ls -l "$LOG" | awk '{print $5}')
for p in $(ps | awk '$4 == "wpa_supplicant" && / -d -t$/ {print $1}'); do kill "$p"; done
if [ "$up" -lt 1800 ]; then
  # Driver side: more atbm log (MGMT 0x80 + STA 0x800 on top of the stock 0x1012f), and move the kernel log into
  # $DRV on each start (capped at 1 MB), so the ring buffer does not overwrite the early tries.
  [ -w $M ] && echo 68015 > $M   # 0x109af
  ds=0; [ -f $DRV ] && ds=$(ls -l $DRV | awk '{print $5}')
  if [ "$ds" -lt 1000000 ]; then echo "=== $(date) uptime $up" >> $DRV; dmesg -c >> $DRV; fi
else
  [ -w $M ] && echo 65839 > $M   # driver log back to the stock 0x1012f
fi
# The config copy (it holds the WiFi key: root only, in RAM). If it cannot be made, the original config is used and
# only the short scans are lost.
CONF=; prev=
for a; do [ "$prev" = -c ] && CONF=$a; prev=$a; done
umask 077
rm -f "$RUNCONF" "$RUNCONF.full" "$FREQ"
if [ -n "$CONF" ] && [ -f "$CONF" ] && cp "$CONF" "$RUNCONF.full" && cp "$CONF" "$RUNCONF"; then :; else CONF=; fi
prev=
for a; do
  shift
  [ -n "$CONF" ] && [ "$prev" = -c ] && a=$RUNCONF
  prev=$a
  [ "$a" = -B ] || set -- "$@" "$a"   # drop -B: stay in the foreground so the output can be read
done
run=; [ -n "$CONF" ] && run=$RUNCONF
echo "=== $(date) uptime $up: wpa_supplicant $*" >> "$LOG"
echo X > "$STATE"   # reset here, before the start: the watcher starts later and must not erase an early join
# No ( ) around the pipeline: a subshell would stay behind. awk writes the log itself, so it can rotate it.
PATH=$REALDIR:$PATH wpa_supplicant "$@" -d -t 2>&1 | awk -v st="$STATE" -v fq="$FREQ" -v lf="$LOG" -v n="$size" -v cap=300000 '
  function up(  u, a) { getline u < "/proc/uptime"; close("/proc/uptime"); split(u, a, " "); return int(a[1] * 100 + 0.5) }
  /Trying to associate with .*freq=[0-9]/ { if (match($0, /freq=[0-9]+/)) { print substr($0, RSTART + 5, RLENGTH - 5) > fq; close(fq) } }
  /: Associated with /                     { c = 0; print "A " up() > st; close(st) }
  /RX EAPOL from/ && !c                    { print "X" > st; close(st) }   # not a group rekey while connected
  /CTRL-EVENT-DISCONNECTED/                { c = 0; print "X" > st; close(st) }
  /CTRL-EVENT-CONNECTED/                   { c = 1; print "C" > st; close(st) }
  /CTRL-EVENT-SSID-TEMP-DISABLED/         { print "T" > st; close(st) }
  { print >> lf; fflush(lf); n += length($0) + 1 }
  n >= cap { close(lf); system("mv " lf " " lf ".1"); n = 0 }' > /dev/null 2>&1 &
sleep 1   # like -B: return once the daemon is up
pid=$(ps | awk '$4 == "wpa_supplicant" && / -d -t$/ {print $1}')
# A plain command with &, not "test && cmd &": that would fork a subshell whose command line is this script's
# (".../wpa_supplicant ..."), and wlandaemon would take it for a wpa_supplicant.
if [ -n "$pid" ]; then
  sh $REALDIR/wpawatch.sh "$pid" "$STATE" "$LOG" "$run" "$FREQ" < /dev/null > /dev/null 2>&1 &
fi
exit 0
