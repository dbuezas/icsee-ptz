#!/bin/sh
# faster-wifi-reconnection add-on: fast retry for one wpa_supplicant.
# Usage: wpawatch.sh PID STATEFILE LOG [RUNCONF FREQFILE]
# Every 0.2 s it reads the join state that the wrapper's awk writes:
#   A <uptime in 1/100 s>  joined, waiting for the first key message
#   T                      temp-disabled (penalty)
#   X                      nothing going on (start, after a retry, key message seen, disconnected)
#   C                      connected
# and sends SIGHUP to PID (reload: drop the try, forget the penalty, scan and join again) when a join got no key
# message within 1 s (1-1.2 s, as it looks every 0.2 s), or when the network is temp-disabled. On the R80X30-PQ
# camera most joins that worked got that message 1-4 ms after joining (the router's resends never arrived), but with
# a weaker signal (-73 dBm), some took 200-1000 ms: a 0.2 s limit cut those and looped for minutes. A working connection is never touched: the key message changes the state at once.
# Short scans: with RUNCONF (the config copy wpa_supplicant runs on; RUNCONF.full = the untouched copy) and FREQFILE
# (the channel the network was last found on, in MHz), each retry reloads a config that scans that channel only;
# every 10th retry, and when that channel shows nothing for 3 s, it reloads the full config (all channels).
# Ends when PID is gone.
pid=$1; st=$2; log=$3; run=$4; fq=$5
n=0; narrowed=0; prev=X; xt=0; now=0
full() {
  [ -n "$run" ] || return
  cp "$run.full" "$run.tmp" && mv "$run.tmp" "$run" && narrowed=0
}
narrow() {
  awk -v f="$1" '{ print } /network=[{]/ { print "\tscan_freq=" f }' "$run.full" > "$run.tmp" && mv "$run.tmp" "$run" && narrowed=1
}
hup() {
  echo X > "$st"; prev=X; xt=$now
  echo "=== wpawatch uptime $now: $1: HUP $pid ($2)" >> "$log"
  kill -HUP "$pid"
}
while kill -0 "$pid" 2> /dev/null; do
  sleep 0.2
  read s t < "$st" 2> /dev/null || continue
  read now _ < /proc/uptime; now=${now%.*}${now#*.}   # 1/100 s (uptime always has two decimals)
  [ "$s" = X ] && [ "$prev" != X ] && xt=$now
  prev=$s
  case "$s" in
    A) [ $((now - t)) -ge 100 ] || continue; why="no key message 1 s after joining" ;;
    T) why="temp-disabled" ;;
    X) [ $narrowed = 1 ] && [ $((now - xt)) -ge 300 ] || continue
       full; hup "nothing on the learned channel for 3 s" "all channels"; continue ;;
    *) continue ;;
  esac
  n=$((n + 1)); f=; [ -f "$fq" ] && read f < "$fq"
  if [ -n "$run" ] && [ -n "$f" ] && [ $((n % 10)) != 0 ] && narrow "$f"; then how="channel $f MHz only"
  else full; how="all channels"; fi
  hup "$why" "$how"
done
