# full-frame-rate add-on, XM530 part: sourced by ../install.sh (cwd = this folder; TREE is set). See ../README.md.
# full-frame-rate.sh decides everything at boot; this only hooks it in, in two places:
# 1. loadxm530 (only on firmwares that have it, e.g. the R80X30-PQ): VI_BUFF comes from "full-frame-rate.sh vi_buff".
# 2. app.sh: full-frame-rate.sh runs just before Sofia, so after every other add-on line (full-sensor-view.sh included).
cp full-frame-rate.sh "$TREE/bin/full-frame-rate.sh"; chmod 755 "$TREE/bin/full-frame-rate.sh"
L="$TREE/lib/modules/loadxm530"
if [ -f "$L" ]; then
  [ "$(grep -c '^VI_BUFF=1,1,1$' "$L")" = 1 ] || { echo "ERROR: $L has no single VI_BUFF=1,1,1 line"; exit 1; }
  sed 's|^VI_BUFF=1,1,1$|VI_BUFF=$(/usr/bin/full-frame-rate.sh vi_buff 2>/dev/null \|\| echo 1,1,1)   # full-frame-rate add-on|' "$L" > "$L.new"
  mv "$L.new" "$L"; chmod 755 "$L"
  grep -q 'full-frame-rate.sh vi_buff' "$L" || { echo "ERROR: VI_BUFF edit failed"; exit 1; }
fi
A="$TREE/bin/app.sh"
# lights-only-when-watched may have put lightsd in front of Sofia on that line
[ "$(grep -cE '^/usr/bin/(lightsd -- /usr/bin/)?Sofia$' "$A")" = 1 ] || { echo "ERROR: $A has no single /usr/bin/Sofia line"; exit 1; }
awk '/^\/usr\/bin\/(lightsd -- \/usr\/bin\/)?Sofia$/ { print "/usr/bin/full-frame-rate.sh" } { print }' "$A" > "$A.new"
mv "$A.new" "$A"; chmod 755 "$A"
