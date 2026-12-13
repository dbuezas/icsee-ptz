# local-only add-on: sourced by ../../build.sh (cwd = this folder; TREE, WORK, boot_line are set).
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
# Every program the boot script starts from here on loads the library. The file starts as "enabled=0": the web
# app and Home Assistant read a missing "enabled" as on, the library reads a missing file as off.
boot_line "[ -e $CONF ] || echo enabled=0 > $CONF; export LD_PRELOAD=/usr/lib/localonly.so"
