#!/bin/sh
# Builds a flashable image: the camera's stock /usr plus the add-ons I pick. One script for every supported camera.
# Usage: ./build.sh FIRMWARE ADDON [ADDON...]        e.g.  ./build.sh official_20231008_all.bin telnet webapp
#   FIRMWARE  XM530 cameras (R80X30-PQ, X2C-WR): the official all.bin.
#             Goke G4-WR: a dump of its /usr partition (mtd2; there is no official all.bin for it). See goke/README.md.
#   ADDON     a folder with an install.sh, in shared/ (every camera) or in the camera's chip folder (xm530/, goke/).
#   Output:   out/<firmware>+<addons>_all.bin, an OTA image for ./flash_ota.py, with only /usr in it
#             (XM530: COMPLETE=1 keeps every partition of the all.bin instead: xm530/README.md, "The two valid ways"),
#             and out/<firmware>+<addons>.user, the bare /usr image (for a serial flash).
#
# Add-on contract: ADDON/install.sh is sourced (in a subshell, cwd = its folder) with
#   CHIP        xm530 or goke
#   TREE        the unpacked /usr to change
#   WORK        a scratch folder
#   CC, STRIP   the static musl ARM toolchain;  COMMON  shared/common (C headers)
#   boot_line "CMD"   adds CMD to the boot script that starts the camera's main program (XM530: /usr/bin/app.sh,
#                     before Sofia; Goke: /usr/sbin/AppRun.sh, before App), as its second line
set -e
cd "$(dirname "$0")"; HERE=$(pwd); WORK="$HERE/work"; mkdir -p "$WORK" "$HERE/out"
[ $# -ge 2 ] || { sed -n '3,9p' "$0"; exit 1; }
FW=$1; shift
COMMON="$HERE/shared/common"
CC=arm-unknown-linux-musleabihf-gcc; STRIP=arm-unknown-linux-musleabihf-strip   # toolchain: README.md
RECOVERY="$HERE/../recovery-u-boot"
TREE="$WORK/usr"; rm -rf "$TREE"   # intentional: fresh copy of the stock /usr on every build

# 1) Which chip, and the stock /usr.
MAGIC=$(dd if="$FW" bs=4 count=1 2>/dev/null | xxd -p)
case "$MAGIC" in
  504b0304)   # zip: an XM530 official all.bin
    CHIP=xm530
    unzip -p "$FW" user-x.cramfs.img > "$WORK/user.img"
    PART_SIZE=$(python3 -I -c "import struct;b=open('$WORK/user.img','rb').read(28);l,e=struct.unpack('>II',b[16:24]);print(e-l)")
    dd if="$WORK/user.img" of="$WORK/user.fs" bs=64 skip=1 2>/dev/null
    case $(dd if="$WORK/user.fs" bs=4 count=1 2>/dev/null | xxd -p) in
      453dcd28) FS=cramfs;   "$RECOVERY/bin/cramfsck" -x "$TREE" "$WORK/user.fs" ;;
      68737173) FS=squashfs; unsquashfs -q -f -d "$TREE" "$WORK/user.fs" >/dev/null ;;
      *) echo "ERROR: unknown /usr filesystem in $FW"; exit 1 ;;
    esac
    BOOT="$TREE/bin/app.sh" ;;
  68737173)   # squashfs: the Goke G4-WR's /usr partition
    CHIP=goke; FS=squashfs; PART_SIZE=$((0x740000 - 0x320000 - 64))   # usr partition, less the image header
    unsquashfs -q -no-xattrs -d "$TREE" "$FW" >/dev/null
    [ -f "$TREE/sbin/AppRun.sh" ] || { echo "ERROR: $FW is a squashfs but not the Goke's /usr (no sbin/AppRun.sh)"; exit 1; }
    BOOT="$TREE/sbin/AppRun.sh" ;;
  *) echo "ERROR: $FW is neither an XM530 all.bin nor a Goke /usr dump"; exit 1 ;;
esac
echo "chip: $CHIP ($FS /usr)"

addon_dir() { for d in shared "$CHIP"; do [ -f "$HERE/$d/$1/install.sh" ] && { echo "$HERE/$d/$1"; return; }; done; }
for a in "$@"; do
  [ -n "$(addon_dir "$a")" ] && continue
  other=$(ls -d "$HERE"/*/"$a"/install.sh 2>/dev/null | head -1)
  [ -n "$other" ] && echo "ERROR: add-on '$a' is not for this camera (it is in $(basename "$(dirname "$(dirname "$other")")")/)" ||
    echo "ERROR: no add-on '$a'"
  exit 1
done

# 2) XM530: make room (voice prompts, unused stock extras). See xm530/README.md, "Making room".
[ "$CHIP" = xm530 ] && . "$HERE/xm530/make_room.sh"

# 3) Install each add-on.
boot_line() {
  printf '1a\\\n%s\n' "$1" > "$WORK/boot.sed"
  sed -f "$WORK/boot.sed" "$BOOT" > "$BOOT.new"
  mv "$BOOT.new" "$BOOT"; chmod 755 "$BOOT"
}
for a in "$@"; do
  echo "== add-on: $a"
  (cd "$(addon_dir "$a")" && . ./install.sh)
done
# The add-ons' own settings and passwords live in /mnt/mtd/Config, which a factory reset empties, so a reset camera
# keeps none of them (a Wi-Fi password, an MQTT login). Files from before that are moved in at boot; this line runs
# first (boot_line puts each line at the top).
boot_line 'for f in repeater.conf mqtt.conf telnet.pass addons.pass; do [ -e /mnt/mtd/$f ] && { [ -e /mnt/mtd/Config/$f ] && rm -f /mnt/mtd/$f || mv /mnt/mtd/$f /mnt/mtd/Config/$f; }; done'
# Optional password for the rtsp and onvif add-ons (see their READMEs); without it they are open.
if [ -n "${ADDONS_PASS:-}" ]; then
  printf '%s\n' "$ADDONS_PASS" > "$TREE/addons.pass"; chmod 600 "$TREE/addons.pass"
  echo "add-on password written into the image (/usr/addons.pass)"
fi

# 4) Pack /usr with the stock filesystem, then wrap it as an OTA image.
NAME=$(basename "$FW"); NAME=${NAME%_all.bin}; NAME=${NAME%.bin}+$(echo "$@" | tr ' ' '+')
rm -f "$WORK/out.fs"
case "$CHIP-$FS" in
  xm530-cramfs)   "$RECOVERY/bin/mkcramfs" "$TREE" "$WORK/out.fs" >/dev/null ;;
  xm530-squashfs) mksquashfs "$TREE" "$WORK/out.fs" -comp xz -Xbcj arm -b 65536 -all-root -no-xattrs -noappend -no-progress >/dev/null ;;
  goke-squashfs)  mksquashfs "$TREE" "$WORK/out.fs" -comp xz -b 262144 -all-root -no-xattrs -noappend -no-progress >/dev/null ;;
esac
SZ=$(stat -f%z "$WORK/out.fs")
[ "$SZ" -le "$PART_SIZE" ] || { echo "ERROR: $SZ > $PART_SIZE bytes; drop an add-on (XM530: or make room, xm530/README.md)"; exit 1; }
OUT="$HERE/out/$NAME"
cp "$WORK/out.fs" "$OUT.user"
# an XM530 cramfs can be flashed over serial, which checks length == partition size, so pad it
[ "$FS" = cramfs ] && dd if=/dev/zero bs=1 count=$((PART_SIZE - SZ)) 2>/dev/null >> "$OUT.user"
if [ "$CHIP" = xm530 ]; then
  [ "${COMPLETE:-0}" = 1 ] && ONLY= || ONLY=--user-only
  python3 "$HERE/xm530/pack_ota.py" $ONLY "$FW" "$OUT.user" "${OUT}_all.bin" >/dev/null
else
  python3 "$HERE/goke/xmpack.py" "${OUT}_all.bin" usr-x.squashfs.img:"$OUT.user":0x320000:0x740000 >/dev/null
fi
echo "OK: out/${NAME}_all.bin  ($FS /usr: $SZ of $PART_SIZE bytes used)"
echo "boot script now starts:"; awk 'NR > 1 && NF { print "  " $0 } /^\/usr\/bin\/Sofia$|App/ { exit }' "$BOOT"
echo "Flash: ./flash_ota.py \"out/${NAME}_all.bin\" CAMERA_IP --pass ..."
