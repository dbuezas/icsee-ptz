#!/bin/sh
# SD-card telnet bootstrap for Xiongmai GK7202V300 cameras (no flashing). Runs as root from rcS at boot.
# IMPORTANT: by existing, this file makes rcS set bOtherNet=0 and SKIP its own network startup (XmWlanDaemon).
# So this script must bring WiFi up itself (same logic as rcS) or the camera stays offline. Then it starts telnetd.
# telnetd is copied into RAM (/var, ramfs) and run there; its password comes from telnet.pass on the SD.
# The log is on the SD (persistent) to diagnose a failed boot. Nothing is written to flash; pull the SD to undo.
cd /
SD=/var/tmp/mmcblock0
LOG="$SD/sdtelnet.log"
log() { echo "$(date 2>/dev/null): $*" >> "$LOG" 2>/dev/null; }
log "=== xm_autorun start pid $$"

# usrflash guard (maint / dead-man switch for a /usr rewrite, ../README.md)
[ -f "$SD/usrflash/guard.sh" ] && sh "$SD/usrflash/guard.sh"
# 0) Optional: the full-frame-rate frame-rate override (shared/full-frame-rate/goke). Must run before App starts (AppRun.sh waits 8 s).
[ -f "$SD/full-frame-rate/full-frame-rate-sd.sh" ] && sh "$SD/full-frame-rate/full-frame-rate-sd.sh"

# 1) Bring up the network exactly as rcS would have (it was skipped because this file exists).
if command -v XmWlanDaemon > /dev/null 2>&1; then
  if [ -f /mnt/mtd/Log/WifiStartupType ]; then
    ST=`sed -n "s/StartupType:\(.*\).*/\1\n/p" /mnt/mtd/Log/WifiStartupType`
    case "$ST" in
      2) XmWlanDaemon 0 1 2 & ;;
      3) XmWlanDaemon 1 1 2 & ;;
      *) XmWlanDaemon $ST & ;;
    esac
    log "XmWlanDaemon started (StartupType=$ST)"
  else
    XmWlanDaemon 0 1 0 1 &
    log "XmWlanDaemon started (default 0 1 0 1)"
  fi
else
  log "WARN: XmWlanDaemon not found in PATH"
fi
[ -f /mnt/custom/extapp.sh ] && /mnt/custom/extapp.sh &

# 2) Start telnetd.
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
