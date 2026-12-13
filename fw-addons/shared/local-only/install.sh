# local-only add-on: sourced by ../../build.sh (cwd = this folder; CHIP, TREE, WORK, boot_line are set).
# A switch that cuts the camera's own programs off from the internet; the local network keeps working (README.md).
# localonly.c needs no C library. It is built with the soft-float ARM compiler (DEVELOPMENT.md, Toolchain), not
# the musl one: the cameras' programs use the soft-float ABI, and the loader wants the same ELF flags.
SO_CC=arm-unknown-linux-gnueabi-gcc
command -v $SO_CC >/dev/null || { echo "ERROR: local-only needs $SO_CC (README.md)"; exit 1; }
$SO_CC -shared -fPIC -nostdlib -ffreestanding -fno-stack-protector -fno-builtin -Os -Wall -Wextra \
  -marm -march=armv7-a -mfloat-abi=soft -fvisibility=hidden -Wl,--hash-style=sysv -Wl,-z,norelro \
  -o "$WORK/localonly.so" localonly.c
arm-unknown-linux-gnueabi-strip "$WORK/localonly.so"
mkdir -p "$TREE/lib"; cp "$WORK/localonly.so" "$TREE/lib/localonly.so"; chmod 755 "$TREE/lib/localonly.so"
# The switch is the file below. A factory reset empties /mnt/mtd/Config, so it turns the switch off.
CONF=/mnt/mtd/Config/local-only.conf
# the web app and Home Assistant read and change it through the webapp add-on's wsdvrip: GET/PUT /addon/local-only
mkdir -p "$TREE/share/addon-conf"; echo $CONF > "$TREE/share/addon-conf/local-only"
# Every program started from here on loads the library. XM530: the LD_PRELOAD variable. G4-WR: its loader ignores
# that variable and reads only /etc/ld.so.preload, and /etc is read-only, so a copy of /etc in RAM with that file
# goes over it (nothing ever wrote to /etc; its links into /mnt/mtd stay links). The guard keeps a second run of the
# boot script from copying the copy.
# The file starts as "enabled=0", so a new camera (or one after a factory reset) starts with the switch off; the
# library, the web app and Home Assistant all read a missing file as on.
INIT="[ -e $CONF ] || echo enabled=0 > $CONF"
case "$CHIP" in
  xm530) boot_line "$INIT; export LD_PRELOAD=/usr/lib/localonly.so" ;;
  goke)  boot_line "$INIT; [ -e /etc/ld.so.preload ] || { cp -a /etc /var/etc && echo /usr/lib/localonly.so > /var/etc/ld.so.preload && mount -o bind /var/etc /etc; }" ;;
esac
