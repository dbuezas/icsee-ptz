# full-frame-rate add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, WORK are set). See README.md.
# 25 fps on cameras that stock stream about 12. Each chip needs its own fix: this runs the one for $CHIP.
[ -f "$CHIP/install.sh" ] || { echo "ERROR: full-frame-rate has no fix for $CHIP"; exit 1; }
(cd "$CHIP" && . ./install.sh)
