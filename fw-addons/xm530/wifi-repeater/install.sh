# wifi-repeater add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set).
# The camera repeats its Wi-Fi as a second access point, on the same network (README.md).
[ -x "$TREE/sbin/hostapd" ] || { echo "ERROR: no /usr/sbin/hostapd in this firmware"; exit 1; }
$CC -static -Os -Wall -o "$WORK/mdnsrelay" mdnsrelay.c
$STRIP "$WORK/mdnsrelay"
cp "$WORK/mdnsrelay" "$TREE/bin/mdnsrelay"; chmod 755 "$TREE/bin/mdnsrelay"
cp repeaterd.sh "$TREE/bin/repeaterd"; chmod 755 "$TREE/bin/repeaterd"
# Lets the web app and Home Assistant read and change the config through wsdvrip (webapp add-on): GET/PUT /addon/wifi-repeater
mkdir -p "$TREE/share/addon-conf"; echo /mnt/mtd/repeater.conf > "$TREE/share/addon-conf/wifi-repeater"
boot_line '/usr/bin/repeaterd &'
