#!/bin/sh
# Build the Goke G4-WR web partition: the stock one with the old plugin UI removed, plus a small page that sends
# App's web server (port 81 once moved) to the web app on port 80 (the webapp add-on, in /usr). The web app page itself cannot be served here:
# App's web server sends only about 16 KB of a file, and the page is 64 KB.
#   ./build_web.sh STOCK_WEB_DIR OUT.sqfs
# STOCK_WEB_DIR: the unpacked stock web partition (unsquashfs -d DIR mtd_web.bin). hostapd must stay:
# /usr/bin/hostapd is a link to /mnt/web/hostapd.
set -e
here=$(cd "$(dirname "$0")" && pwd)
stock=$1 out=$2
[ -f "$stock/hostapd" ] && [ -n "$out" ] || { echo "usage: $0 STOCK_WEB_DIR OUT.sqfs" >&2; exit 1; }
tmp=$(mktemp -d)
mkdir -p "$tmp/web"
cp -p "$stock/hostapd" "$tmp/web/"
cp -Rp "$stock/xm_version" "$stock/Fonts" "$tmp/web/" 2>/dev/null || true  # small; kept in case Sofia reads them
cat > "$tmp/web/index.htm" <<'HTML'
<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Camera</title>
<script>location.replace("http://" + location.hostname + "/" + location.search + location.hash)</script>
<p>The camera's web app is on port 80: <a id="go">open it</a>.</p>
<script>document.getElementById("go").href = "http://" + location.hostname + "/"</script>
HTML
chmod 755 "$tmp/web/hostapd"
rm -f "$out"
mksquashfs "$tmp/web" "$out" -comp xz -b 65536 -all-root -noappend -no-xattrs -nopad -quiet
rm -r "$tmp"
size=$(wc -c < "$out")
echo "$out: $size bytes (max 262080)"
[ "$size" -le 262080 ] || { echo "too big for the partition" >&2; exit 1; }
