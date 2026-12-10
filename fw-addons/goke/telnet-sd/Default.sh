#!/bin/sh
# SD-card telnet for Xiongmai GK7202V300, hot-insert path (automount.sh runs this). The camera booted WITHOUT this SD,
# so rcS already started the network normally: do NOT start XmWlanDaemon again, only telnetd. Same telnetd/password/log
# as xm_autorun.sh. Nothing is written to flash.
cd /
SD=/var/tmp/mmcblock0
LOG="$SD/sdtelnet.log"
log() { echo "$(date 2>/dev/null): $*" >> "$LOG" 2>/dev/null; }
log "=== Default.sh (hot-insert) start pid $$"
if [ -f /var/sdtelnet.pid ] && kill -0 "$(cat /var/sdtelnet.pid 2>/dev/null)" 2>/dev/null; then
  log "telnetd already running pid $(cat /var/sdtelnet.pid)"; exit 0
fi
if cp "$SD/telnetd" /var/sdtelnetd 2>>"$LOG"; then
  chmod 755 /var/sdtelnetd; log "copied telnetd -> /var"
else
  log "copy FAILED"; exit 1
fi
TELNET_PASS_FILE="$SD/telnet.pass" /var/sdtelnetd 23 >> "$LOG" 2>&1 &
pid=$!; echo "$pid" > /var/sdtelnet.pid
log "launched telnetd pid $pid on port 23"
sleep 2
if kill -0 "$pid" 2>/dev/null; then log "telnetd alive after 2s -> OK"; else log "telnetd DIED within 2s"; fi

# 3) One-time full-flash dump to the SD (read-only: never writes flash). Backgrounded so it does not delay the net.
DUMPDIR="$SD/dump"
if [ -f "$DUMPDIR/.done" ]; then
  log "flash dump already present, skipping"
else
  ( mkdir -p "$DUMPDIR"
    log "flash dump start; /proc/mtd:"
    grep '^mtd' /proc/mtd >> "$LOG" 2>/dev/null
    grep '^mtd' /proc/mtd 2>/dev/null | while read dev size erase name; do
      n=${dev%:}
      nm=`echo "$name" | tr -d '"'`
      src=/dev/$n; [ -e "$src" ] || src=/dev/mtdblock${n#mtd}
      if cat "$src" > "$DUMPDIR/${n}_${nm}.bin" 2>>"$LOG"; then
        log "dumped $n ($nm) -> $(ls -l "$DUMPDIR/${n}_${nm}.bin" 2>/dev/null | awk '{print $5}') bytes"
      else
        log "dump of $n ($nm) FAILED"
      fi
    done
    sync
    echo "done $(date 2>/dev/null)" > "$DUMPDIR/.done"
    log "flash dump finished" ) &
fi
log "=== script done"
