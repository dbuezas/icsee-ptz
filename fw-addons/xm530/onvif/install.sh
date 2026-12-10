# ONVIF PTZ add-on: sourced by ../../build.sh (cwd = this folder; TREE, boot_line are set).
# ./build.sh makes the static binary (one, with a symlink per program) in ./out/onvif (dependencies are cached in ./work).
sh ./build.sh | sed -n 1p
cp -R out/onvif "$TREE/onvif"
chmod 755 "$TREE/onvif/onvif" "$TREE/onvif/start.sh"   # the programs are symlinks to onvif
boot_line '/usr/onvif/start.sh &'
