#!/bin/sh
# wifi-repeater add-on: repeaterd. Turns the camera into a Wi-Fi repeater (README.md), in "route" mode: an access
# point on p2p0 (same radio and channel as the camera's own Wi-Fi link on eth2), clients get their address from the
# home router through dhcprelay, and the camera routes and proxy-ARPs for them, so they are on the same network.
#
# One reconcile() every 5 s compares what is wanted with what runs, and changes only what differs:
# - wanted: the access point is on when /mnt/mtd/repeater.conf has an ssid and a pass and no enabled=0 (the web
#   app and Home Assistant change that file through wsdvrip's /addon/wifi-repeater), the camera is on its Wi-Fi
#   (it has an address and a gateway), and the memory guard is not in its back-off;
# - running: hostapd (on the same channel as eth2), the p2p0 address, forwarding and proxy ARP, dhcprelay,
#   mdnsrelay (".local" names), and one /32 route per client that is associated now (iw station list) and known
#   in the ARP table. A client that leaves loses its route at once, so it works again when it joins the home
#   Wi-Fi directly.
# The memory guard turns the access point off for 10 min when free memory (MemFree + Cached) stays under
# guard_kb (default 2500) for 15 s, or the kernel's unreclaimable memory grows by more than 1 MB while it is on.
#
# This script forks only when something changes, plus `iw` (stations) every 5 s and `ifconfig`/`iw` (own address,
# channel) every 30 s: on the X2C-WR, with ~1 MB free, a monitor that forked every 2 s was enough to crash it.
CONF=${REPEATER_CONF:-/mnt/mtd/repeater.conf}
MDNSRELAY=${MDNSRELAY:-/usr/bin/mdnsrelay}   # both overridable, to test from RAM before flashing
RUN=/var/run/repeater
AP=p2p0
STA=eth2
mkdir -p $RUN
chmod 700 $RUN
LOG=$RUN/log

LOGN=0
log() {  # RAM log, rotated every 500 lines (this firmware has no wc/tail/cmp: shell built-ins only)
  LOGN=$((LOGN + 1)); [ $LOGN -gt 500 ] && { mv $LOG $LOG.1; LOGN=1; }
  echo "$(date '+%F %T') $*" >> $LOG
}
last_line() { l=; while read -r x; do l=$x; done < "$1"; echo "$l"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
uptime_s() { read u _ < /proc/uptime; echo ${u%%.*}; }
hex2ip() { printf '%d.%d.%d.%d' 0x${1:6:2} 0x${1:4:2} 0x${1:2:2} 0x${1:0:2}; }

# ---- what is wanted -------------------------------------------------------------------------------------------
read_conf() {
  ENABLED=1 SSID= PASS= GUARD_KB=2500 MAXSTA=4 DHCP=
  [ -f $CONF ] || return
  while IFS='=' read -r k v; do
    case "$k" in
      enabled) ENABLED=$v ;; ssid) SSID=$v ;; pass) PASS=$v ;; guard_kb) GUARD_KB=$v ;; max_clients) MAXSTA=$v ;; dhcp_server) DHCP=$v ;;
    esac
  done < $CONF
}

# own address, gateway and channel (refreshed every 30 s, or at once when the link drops)
MYIP= GW= CHAN= tick=0
read_link() {
  GW=
  while read -r ifn dst gw _; do
    [ "$ifn" = $STA ] && [ "$dst" = 00000000 ] && GW=$(hex2ip $gw)
  done < /proc/net/route
  MYIP=
  for w in $(ifconfig $STA 2>/dev/null); do case "$w" in addr:*.*.*.*) MYIP=${w#addr:} ;; esac; done
  CHAN=
  f=$(iw dev $STA link 2>/dev/null | while read -r a b _; do [ "$a" = freq: ] && echo $b; done)
  case "$f" in 2484) CHAN=14 ;; 24[1-7]?) CHAN=$(( (f - 2407) / 5 )) ;; esac
}

GUARD_UNTIL=0 LOW=0 SLAB0=
guard() {  # 0 = memory is fine
  free=0 cached=0 sunrec=0
  while read -r k v _; do
    case "$k" in MemFree:) free=$v ;; Cached:) cached=$v ;; SUnreclaim:) sunrec=$v ;; esac
  done < /proc/meminfo
  now=$(uptime_s)
  [ "$now" -lt "$GUARD_UNTIL" ] && return 1
  if [ $((free + cached)) -lt "$GUARD_KB" ]; then LOW=$((LOW + 1)); else LOW=0; fi
  reason=
  [ $LOW -ge 3 ] && reason="low memory: free+cached $((free + cached)) KB < $GUARD_KB KB"
  [ -n "$SLAB0" ] && [ $((sunrec - SLAB0)) -gt 1024 ] && reason="kernel memory grew $((sunrec - SLAB0)) KB"
  if [ -n "$reason" ]; then
    log "memory guard: $reason; access point off for 10 min"
    GUARD_UNTIL=$((now + 600)) LOW=0
    return 1
  fi
  return 0
}

wanted() { [ "$ENABLED" != 0 ] && [ -n "$SSID" ] && [ ${#PASS} -ge 8 ] && [ -n "$MYIP" ] && [ -n "$GW" ] && [ -n "$CHAN" ] && guard; }

# ---- what runs ------------------------------------------------------------------------------------------------
write_hostapd_conf() {
  umask 077
  cat > $RUN/hostapd.conf.new <<EOF
interface=$AP
driver=nl80211
ssid=$SSID
channel=$CHAN
hw_mode=g
ieee80211n=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=$PASS
max_num_sta=$MAXSTA
EOF
  umask 022
  if [ -f $RUN/hostapd.conf ] && [ "$(cat $RUN/hostapd.conf.new)" = "$(cat $RUN/hostapd.conf)" ]; then
    rm $RUN/hostapd.conf.new; return 1
  fi
  mv $RUN/hostapd.conf.new $RUN/hostapd.conf
  return 0
}

ap_routes() {  # the /32 routes on the access point side, as dotted addresses
  while read -r ifn dst _ _ _ _ _ mask _; do
    [ "$ifn" = $AP ] && [ "$mask" = FFFFFFFF ] && hex2ip $dst && echo
  done < /proc/net/route
}

sync_routes() {
  stations=" $(iw dev $AP station dump 2>/dev/null | while read -r a b _; do [ "$a" = Station ] && printf '%s ' $b; done)"
  want=" "
  while read -r ip _ flags mac _ dev; do
    [ "$dev" = $AP ] && [ "$flags" != 0x0 ] || continue
    case "$stations" in *" $mac "*) want="$want$ip " ;; esac
  done < /proc/net/arp
  have=" $(ap_routes | while read -r ip; do printf '%s ' $ip; done)"
  for ip in $want; do case "$have" in *" $ip "*) ;; *) route add -host $ip dev $AP && log "client $ip: route added" ;; esac; done
  for ip in $have; do case "$want" in *" $ip "*) ;; *) route del -host $ip dev $AP && log "client $ip: left, route removed" ;; esac; done
}

up() {
  conf_changed=0
  write_hostapd_conf && conf_changed=1
  if [ $conf_changed = 1 ] && alive $RUN/hostapd.pid; then kill "$(cat $RUN/hostapd.pid)"; sleep 1; fi
  if ! alive $RUN/hostapd.pid; then
    hostapd -B -P $RUN/hostapd.pid $RUN/hostapd.conf > $RUN/hostapd.out 2>&1 \
      && log "access point on: ssid $SSID, channel $CHAN" || { log "hostapd failed: $(last_line $RUN/hostapd.out)"; return; }
    sleep 1
    while read -r k v _; do [ "$k" = SUnreclaim: ] && SLAB0=$v; done < /proc/meminfo
  fi
  set -- $(ifconfig $AP 2>/dev/null)
  case " $* " in *" addr:$MYIP "*" UP "*) ;; *) ifconfig $AP $MYIP netmask 255.255.255.255 up ;; esac
  for f in /proc/sys/net/ipv4/ip_forward /proc/sys/net/ipv4/conf/$AP/proxy_arp /proc/sys/net/ipv4/conf/$STA/proxy_arp; do
    read -r v < $f; [ "$v" = 1 ] || echo 1 > $f
  done
  relay_to=${DHCP:-$GW}
  if ! alive $RUN/dhcprelay.pid || [ "$(cat $RUN/dhcprelay.to 2>/dev/null)" != "$relay_to" ]; then
    alive $RUN/dhcprelay.pid && kill "$(cat $RUN/dhcprelay.pid)"
    dhcprelay $AP $STA $relay_to > /dev/null 2>&1 &
    echo $! > $RUN/dhcprelay.pid; echo $relay_to > $RUN/dhcprelay.to
  fi
  if ! alive $RUN/mdnsrelay.pid; then
    $MDNSRELAY $STA $AP > /dev/null 2>&1 &
    echo $! > $RUN/mdnsrelay.pid
  fi
  sync_routes
}

down() {
  for p in mdnsrelay dhcprelay hostapd; do alive $RUN/$p.pid && kill "$(cat $RUN/$p.pid)"; rm -f $RUN/$p.pid; done
  for ip in $(ap_routes); do route del -host $ip dev $AP; done
  for f in /proc/sys/net/ipv4/ip_forward /proc/sys/net/ipv4/conf/$AP/proxy_arp /proc/sys/net/ipv4/conf/$STA/proxy_arp; do
    read -r v < $f; [ "$v" = 0 ] || echo 0 > $f
  done
  set -- $(ifconfig $AP 2>/dev/null)
  case " $* " in *" UP "*) ifconfig $AP 0.0.0.0 down ;; esac
  SLAB0=
}

reconcile() {
  read_conf
  tick=$((tick + 1))
  { [ $((tick % 6)) = 1 ] || [ -z "$MYIP" ] || [ -z "$CHAN" ]; } && read_link
  if wanted; then
    [ "$STATE" = up ] || log "turning on"
    STATE=up; up
  else
    [ "$STATE" = down ] || { log "turning off"; down; }
    STATE=down
  fi
}

trap 'down; log "stopped"; exit 0' INT TERM
trap '' HUP
log "repeaterd started"
STATE=
while :; do
  reconcile
  sleep 5
done
