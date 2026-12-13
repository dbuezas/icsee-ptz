# wifi-repeater add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set).
# The camera repeats its Wi-Fi as a second access point, on the same network (README.md).
# hostapd is in /usr/sbin (XM530) or is a link in /usr/bin to another partition (G4-WR: /mnt/web/hostapd)
[ -x "$TREE/sbin/hostapd" ] || [ -L "$TREE/bin/hostapd" ] || [ -x "$TREE/bin/hostapd" ] ||
  { echo "ERROR: no hostapd in this firmware's /usr"; exit 1; }
for t in mdnsrelay dhcpfwd wifictl; do
  $CC -static -Os -Wall -o "$WORK/$t" $t.c
  $STRIP "$WORK/$t"
  cp "$WORK/$t" "$TREE/bin/$t"; chmod 755 "$TREE/bin/$t"
done
cp repeaterd.sh "$TREE/bin/repeaterd"; chmod 755 "$TREE/bin/repeaterd"
# Lets the web app and Home Assistant read and change the config through the webapp add-on's wsdvrip:
# GET/PUT /addon/wifi-repeater
mkdir -p "$TREE/share/addon-conf"; echo /mnt/mtd/Config/repeater.conf > "$TREE/share/addon-conf/wifi-repeater"
boot_line '/usr/bin/repeaterd &'
