#!/bin/sh
# wifi-repeater add-on: repeaterd. Turns the camera into a Wi-Fi repeater (README.md), in "route" mode: an access
# point on the radio's spare interface (AP: p2p0, or wlan1 on the CareCam), on the same channel as the camera's own
# Wi-Fi link (STA: the interface of the default route, eth2, eth3 or wlan0). Clients get their address from the home
# router through dhcpfwd, and the camera routes and proxy-ARPs for them, so they are on the home network.
#
# One reconcile() every 5 s compares what is wanted with what runs, and changes only what differs:
# - wanted: the access point is on when the config file has an ssid and a pass and no enabled=0 (the camera's web
#   server serves it at /addon/wifi-repeater, for the web app and Home Assistant), the camera is on its Wi-Fi (it has an
#   address, a gateway and a channel), and the memory guard is not in its back-off;
# - running: hostapd (on STA's channel), the AP address, forwarding and proxy ARP, dhcpfwd, mdnsrelay (".local"
#   names), and one /32 route per client that is associated now (hostapd's list) and in the ARP table. A client
#   that leaves loses its route at once, so it works again when it joins the home Wi-Fi directly.
# The memory guard turns the access point off for 10 min when free memory (MemFree + Cached) stays under guard_kb
# (default 2500) for 15 s, or the kernel's unreclaimable memory grows by more than 1 MB while it is on.
#
# It forks little: `wifictl stations` every 5 s, `ifconfig` and `wifictl freq` (or `iw`) every 30 s, and `route` or
# a daemon only on a change. On the X2C-WR, with about 1 MB free, a monitor that forked every 2 s crashed the camera.
# The firmware has no wc, tail, cmp, head or tr, so files are parsed with shell built-ins.
CONF=${REPEATER_CONF:-/mnt/mtd/Config/repeater.conf}
BIN=${REPEATER_BIN:-/usr/bin}   # mdnsrelay, dhcpfwd, wifictl; both overridable, to test from RAM before flashing
AP=${REPEATER_AP:-p2p0}         # the radio's spare interface (the CareCam's is wlan1)
RUN=/var/run/repeater
mkdir -p $RUN
chmod 700 $RUN
LOG=$RUN/log

LOGN=0
log() {  # RAM log, rotated every 500 lines
  LOGN=$((LOGN + 1)); [ $LOGN -gt 500 ] && { mv $LOG $LOG.1; LOGN=1; }
  echo "$(date '+%F %T') $*" >> $LOG
}
last_line() { l=; while read -r x; do l=$x; done < "$1"; echo "$l"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
uptime_s() { read -r u _ < /proc/uptime; echo ${u%%.*}; }
hex2ip() { printf '%d.%d.%d.%d' 0x${1:6:2} 0x${1:4:2} 0x${1:2:2} 0x${1:0:2}; }  # /proc/net/route's little-endian hex
set_sysctl() { read -r v < "$1"; [ "$v" = "$2" ] || echo "$2" > "$1"; }

# ---- what is wanted -------------------------------------------------------------------------------------------
read_conf() {
  ENABLED=1 SSID= PASS= GUARD_KB=2500 MAXSTA=4 DHCP=
  [ -f "$CONF" ] || return
  while IFS= read -r line || [ -n "$line" ]; do  # by hand: IFS='=' would drop a trailing '=' of the value
    k=${line%%=*} v=${line#*=}
    [ -n "$v" ] || continue  # an empty value means the default
    case "$k" in
      enabled) ENABLED=$v ;; ssid) SSID=$v ;; pass) PASS=$v ;; guard_kb) GUARD_KB=$v ;;
      max_clients) MAXSTA=$v ;; dhcp_server) DHCP=$v ;;
    esac
  done < "$CONF"
}

# the camera's own link: interface, address, gateway, channel (every 30 s, or at once while one is missing)
STA= MYIP= GW= CHAN= tick=0
read_link() {
  GW=
  while read -r ifn dst gw _; do
    [ "$dst" = 00000000 ] && [ "$ifn" != $AP ] && { STA=$ifn; GW=$(hex2ip $gw); }
  done < /proc/net/route
  MYIP= CHAN=
  [ -n "$GW" ] || return
  for w in $(ifconfig $STA 2>/dev/null); do case "$w" in addr:*.*.*.*) MYIP=${w#addr:} ;; esac; done
  # the wireless-extensions ioctl where the kernel has it (X2C-WR, G4-WR), else iw (the R80X30-PQ's kernel has no
  # wireless extensions, but its firmware has iw)
  f=$($BIN/wifictl freq $STA) ||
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
  [ -z "$reason" ] && return 0
  log "memory guard: $reason; access point off for 10 min"
  GUARD_UNTIL=$((now + 600)) LOW=0
  return 1
}

wanted() {
  [ "$ENABLED" != 0 ] && [ -n "$SSID" ] && [ ${#PASS} -ge 8 ] &&
    [ -n "$MYIP" ] && [ -n "$GW" ] && [ -n "$CHAN" ] && guard
}

# ---- what runs ------------------------------------------------------------------------------------------------
write_hostapd_conf() {  # 0 = the file changed
  umask 077
  cat > $RUN/hostapd.conf.new <<EOF
interface=$AP
driver=nl80211
ctrl_interface=$RUN/hostapd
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
}

ap_routes() {  # the /32 routes on the access point side, as dotted addresses
  while read -r ifn dst _ _ _ _ _ mask _; do
    [ "$ifn" = $AP ] && [ "$mask" = FFFFFFFF ] && hex2ip $dst && echo
  done < /proc/net/route
}

sync_routes() {
  stations=" $($BIN/wifictl stations $RUN/hostapd/$AP | while read -r m; do printf '%s ' $m; done)"
  want=" "
  while read -r ip _ flags mac _ dev; do
    [ "$dev" = $AP ] && [ "$flags" != 0x0 ] || continue
    case "$stations" in *" $mac "*) want="$want$ip " ;; esac
  done < /proc/net/arp
  have=" $(ap_routes | while read -r ip; do printf '%s ' $ip; done)"
  for ip in $want; do
    case "$have" in *" $ip "*) continue ;; esac
    # gratuitous ARPs: the home network learns that the client is here now, and the client that the home hosts
    # are behind the camera; both may still hold MACs that are no longer reachable that way
    route add -host $ip dev $AP && $BIN/wifictl garp $STA $ip && log "client $ip: route added, announced"
    $BIN/wifictl garp $AP $(while read -r h _ fl _ _ dev; do
      [ "$dev" = "$STA" ] && [ "$fl" != 0x0 ] && echo $h
    done < /proc/net/arp)
  done
  for ip in $have; do
    case "$want" in *" $ip "*) ;; *) route del -host $ip dev $AP && log "client $ip: left, route removed" ;; esac
  done
}

up() {
  if write_hostapd_conf && alive $RUN/hostapd.pid; then kill "$(cat $RUN/hostapd.pid)"; sleep 1; fi
  if ! alive $RUN/hostapd.pid; then
    if hostapd -B -P $RUN/hostapd.pid $RUN/hostapd.conf > $RUN/hostapd.out 2>&1; then
      log "access point on: ssid $SSID, channel $CHAN, via $STA"
    else
      log "hostapd failed: $(last_line $RUN/hostapd.out)"; return
    fi
    sleep 1
    while read -r k v _; do [ "$k" = SUnreclaim: ] && SLAB0=$v; done < /proc/meminfo
  fi
  set -- $(ifconfig $AP 2>/dev/null)
  case " $* " in *" addr:$MYIP "*" UP "*) ;; *) ifconfig $AP $MYIP netmask 255.255.255.255 up ;; esac
  # arp_accept: a repeater behind this one (a chain) announces its clients with gratuitous ARPs; these create the
  # ARP entries that sync_routes turns into routes (by default Linux only updates entries it already has)
  for f in ip_forward conf/$AP/proxy_arp conf/$STA/proxy_arp conf/$AP/arp_accept; do
    set_sysctl /proc/sys/net/ipv4/$f 1
  done
  relay_to=${DHCP:-$GW}
  if ! alive $RUN/dhcpfwd.pid || [ "$(cat $RUN/dhcpfwd.to 2>/dev/null)" != "$relay_to" ]; then
    alive $RUN/dhcpfwd.pid && kill "$(cat $RUN/dhcpfwd.pid)"
    $BIN/dhcpfwd $AP $relay_to > /dev/null 2>&1 &
    echo $! > $RUN/dhcpfwd.pid; echo $relay_to > $RUN/dhcpfwd.to
  fi
  if ! alive $RUN/mdnsrelay.pid; then
    $BIN/mdnsrelay $STA $AP > /dev/null 2>&1 &
    echo $! > $RUN/mdnsrelay.pid
  fi
  sync_routes
}

down() {
  for p in mdnsrelay dhcpfwd hostapd; do alive $RUN/$p.pid && kill "$(cat $RUN/$p.pid)"; rm -f $RUN/$p.pid; done
  for ip in $(ap_routes); do route del -host $ip dev $AP; done
  set_sysctl /proc/sys/net/ipv4/ip_forward 0
  for f in /proc/sys/net/ipv4/conf/*/proxy_arp /proc/sys/net/ipv4/conf/$AP/arp_accept; do
    [ -f $f ] && set_sysctl $f 0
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
