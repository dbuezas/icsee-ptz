# light-pins add-on (G4-WR): sourced by ../../build.sh (cwd = this folder; CHIP, TREE, WORK, CC, STRIP, boot_line are set).
# The web app's light pins panel (Device tab): the infrared LED pin and the IR-cut filter by hand (README.md).
# The pins are the G4-WR's (lightpins.c): refuse any other Goke board.
[ -f "$TREE/jsons/GK7202V300_IPC_G4-WR_LIBXMVIDEO.json" ] ||
  { echo "ERROR: light-pins: this /usr is not the G4-WR's (no jsons/GK7202V300_IPC_G4-WR_LIBXMVIDEO.json)"; exit 1; }
$CC -static -Os -Wall -o "$WORK/lightpins" lightpins.c
$STRIP "$WORK/lightpins"
cp "$WORK/lightpins" "$TREE/bin/lightpins"; chmod 755 "$TREE/bin/lightpins"
# GET/PUT /addon/light-pins through the webapp add-on's wsdvrip: a file in RAM that lightpins answers
mkdir -p "$TREE/share/addon-conf"
echo /var/run/light-pins > "$TREE/share/addon-conf/light-pins"
boot_line '/usr/bin/lightpins &'
