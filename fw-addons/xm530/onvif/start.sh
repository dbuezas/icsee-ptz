#!/bin/sh
# Starts the ONVIF PTZ server. Installed as /usr/onvif/start.sh and run from /usr/bin/app.sh, before Sofia.
cd /usr/onvif
mkdir -p /var/log   # onvif_simple_server opens /var/log/onvif_simple_server.log (fixed path) or exits
./onvif_httpd 8080 /usr/onvif /usr/onvif/onvif_simple_server /usr/onvif/onvif.conf > /tmp/onvif_httpd.log 2>&1 &
# ONVIF events: onvif_notify_server watches /tmp/onvif_notify_server (the mqtt-onvif-events add-on writes there) and keeps the
# event state in shared memory (/dev/shm) for the CGI. It is started in the loop below, because it needs the LAN
# address too: it finds it from REMOTE_ADDR (the gateway) and exits without it.
mkdir -p /dev/shm /tmp/onvif_notify_server
# WS-Discovery needs the interface that really reaches the LAN: left alone it picks eth0 (192.168.1.x, no LAN), and
# nobody finds the camera. At boot the default route sits on eth0 first and moves to the WiFi (eth2) once DHCP is done,
# so this loop follows it: it (re)starts wsd and the notify server whenever one is not running or the default route
# changed interface.
(LAST=
 while :; do
   R=$(route -n | grep '^0\.0\.0\.0')
   IFACE=
   GW=
   if [ -n "$R" ]; then set -- $R; GW=$2; for IFACE; do :; done; fi   # the last column of the route is its interface
   if [ -n "$IFACE" ] && { [ "$IFACE" != "$LAST" ] || ! ps | grep -v grep | grep -q wsd_simple_server ||
                           ! ps | grep -v grep | grep -q onvif_notify_server; }; then
     killall wsd_simple_server onvif_notify_server 2>/dev/null; sleep 1
     rm -f /var/run/wsd_simple_server.pid /var/run/onvif_notify_server.pid
     REMOTE_ADDR=$GW ./onvif_notify_server -c /usr/onvif/onvif.conf -t /usr/onvif/notify_files \
       -p /var/run/onvif_notify_server.pid >> /tmp/onvif_notify.log 2>&1   # it daemonizes itself
     LAST=$IFACE
     ./wsd_simple_server -i "$IFACE" -x http://%s:8080/onvif/device_service -p /var/run/wsd_simple_server.pid \
       -t /usr/onvif/wsd_files -m XM530 -n Xiongmai >> /tmp/wsd.log 2>&1
   fi
   sleep 10
 done) &
