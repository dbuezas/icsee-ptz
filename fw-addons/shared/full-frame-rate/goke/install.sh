# full-frame-rate add-on, Goke G4-WR part: sourced by ../install.sh (cwd = this folder; TREE, WORK are set). See ../README.md.
# The product's capture config with the sensor at ${GOKE_FPS:-25} fps and a real 1080P main stream size, written into /usr
# as plain JSON (the App reads it plain or encoded). make_sd.py does the edit; it also makes the SD-card variant.
python3 make_sd.py "$TREE" "$WORK/full-frame-rate" "${GOKE_FPS:-25}" > /dev/null
cp "$WORK/full-frame-rate/full-frame-rate/LIBXMCAP.json" "$TREE/jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json"
