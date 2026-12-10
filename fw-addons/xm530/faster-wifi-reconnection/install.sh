# faster-wifi-reconnection add-on: sourced by ../../build.sh (cwd = this folder; TREE is set). See README.md.
[ -f "$TREE/sbin/wpa_supplicant" ] || { echo "ERROR: no /usr/sbin/wpa_supplicant in this firmware"; exit 1; }
mkdir -p "$TREE/lib/faster-wifi-reconnection"
mv "$TREE/sbin/wpa_supplicant" "$TREE/lib/faster-wifi-reconnection/wpa_supplicant"
cp wpa_supplicant.sh "$TREE/sbin/wpa_supplicant"; chmod 755 "$TREE/sbin/wpa_supplicant"
cp wpawatch.sh "$TREE/lib/faster-wifi-reconnection/wpawatch.sh"; chmod 755 "$TREE/lib/faster-wifi-reconnection/wpawatch.sh"
