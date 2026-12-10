# webapp add-on: sourced by ../../build.sh (cwd = this folder; TREE, CC, STRIP, boot_line are set). See README.md.
# The web app (src/, built with bun) and the WebSocket-to-DVRIP bridge (wsdvrip.c), both in /usr: the page and its
# WebSocket on port ${WEBAPP_PORT:-80}. It starts before Sofia/App, so it gets port 80 first: move
# their own web server away (NetWork.NetCommon HttpPort 81; the stock web UI needs a plugin no browser runs).
PAGE=dist/index.htm
[ -f "$PAGE" ] && [ -z "$(find src index.html vite.config.js -newer "$PAGE")" ] ||
	{ { [ -d node_modules ] || bun install >/dev/null; } && bun run build >/dev/null; }
$CC -static -Os -Wall -ffunction-sections -fdata-sections -Wl,--gc-sections -o "$WORK/wsdvrip" wsdvrip.c
$STRIP "$WORK/wsdvrip"
cp "$WORK/wsdvrip" "$TREE/bin/wsdvrip"; chmod 755 "$TREE/bin/wsdvrip"
mkdir -p "$TREE/share/webapp"; cp "$PAGE" "$TREE/share/webapp/index.htm"
boot_line "/usr/bin/wsdvrip ${WEBAPP_PORT:-80} /usr/share/webapp/index.htm &"
