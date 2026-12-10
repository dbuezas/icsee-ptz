#!/bin/sh
# Builds the ONVIF PTZ add-on for the XM530 cameras: static ARM binaries + the files they need.
# Output: ./out/onvif/  (installed into /usr/onvif by install.sh, via ../../build.sh)
# Needs the musl toolchain (see ../../README.md). Runs nothing on a camera.
set -e
cd "$(dirname "$0")"; HERE=$(pwd); WORK="$HERE/work"; OUT="$HERE/out/onvif"
mkdir -p "$WORK"
CC=arm-unknown-linux-musleabihf-gcc; AR=arm-unknown-linux-musleabihf-ar; STRIP=arm-unknown-linux-musleabihf-strip; OBJCOPY=arm-unknown-linux-musleabihf-objcopy
OSS_COMMIT=c5c2311f1adb18214dfcaa0fae2aa381680e2a8e   # roleoroleo/onvif_simple_server
MBED=2.28.9; ZLIB=1.3.1; JSONC=json-c-0.17-20230812

fetch() { [ -f "$WORK/$2" ] || curl -fsSL -o "$WORK/$2" "$1"; }
cd "$WORK"

# 1) Dependencies, built by hand (json-c would need cmake).
if [ ! -f mbedtls/library/libmbedcrypto.a ]; then
  fetch https://github.com/Mbed-TLS/mbedtls/archive/refs/tags/v$MBED.tar.gz mbed.tgz
  mkdir -p mbedtls && tar xzf mbed.tgz -C mbedtls --strip-components=1
  make -C mbedtls/library libmbedcrypto.a CC=$CC AR=$AR CFLAGS="-Os -ffunction-sections -fdata-sections" >/dev/null
fi
if [ ! -f zlib/libz.a ]; then
  fetch https://github.com/madler/zlib/releases/download/v$ZLIB/zlib-$ZLIB.tar.gz zlib.tgz
  mkdir -p zlib && tar xzf zlib.tgz -C zlib --strip-components=1
  (cd zlib && $CC -Os -ffunction-sections -fdata-sections -c adler32.c crc32.c deflate.c infback.c inffast.c \
     inflate.c inftrees.c trees.c zutil.c compress.c uncompr.c && $AR rcs libz.a *.o)
fi
if [ ! -f jsonc/libjson-c.a ]; then
  fetch https://github.com/json-c/json-c/archive/refs/tags/$JSONC.tar.gz jsonc.tgz
  mkdir -p jsonc && tar xzf jsonc.tgz -C jsonc --strip-components=1
  (cd jsonc
   # Hand-written config for musl/ARM (the real one comes from cmake).
   cat > config.h <<'EOF'
#define STDC_HEADERS 1
#define HAVE_STDLIB_H 1
#define HAVE_STDINT_H 1
#define HAVE_INTTYPES_H 1
#define HAVE_FCNTL_H 1
#define HAVE_LIMITS_H 1
#define HAVE_LOCALE_H 1
#define HAVE_STDARG_H 1
#define HAVE_STRINGS_H 1
#define HAVE_STRING_H 1
#define HAVE_SYS_PARAM_H 1
#define HAVE_SYS_STAT_H 1
#define HAVE_SYS_TYPES_H 1
#define HAVE_SYSLOG_H 1
#define HAVE_UNISTD_H 1
#define HAVE_ENDIAN_H 1
#define HAVE_SYS_RANDOM_H 1
#define HAVE_SYS_CDEFS_H 1
#define HAVE_OPEN 1
#define HAVE_REALLOC 1
#define HAVE_SETLOCALE 1
#define HAVE_USELOCALE 1
#define HAVE_SNPRINTF 1
#define HAVE_VSNPRINTF 1
#define HAVE_VASPRINTF 1
#define HAVE_STRDUP 1
#define HAVE_STRERROR 1
#define HAVE_STRNCASECMP 1
#define HAVE_STRCASECMP 1
#define HAVE_VSYSLOG 1
#define HAVE_GETRANDOM 1
#define HAVE_DEV_RANDOM 1
#define HAVE___THREAD 1
#define SPEC___THREAD __thread
#define HAVE_ATOMIC_BUILTINS 1
#define HAVE_SYNC_COMPARE_AND_SWAP_4 1
#define HAVE_DECL_INFINITY 1
#define HAVE_DECL_NAN 1
#define HAVE_DECL_ISNAN 1
#define HAVE_DECL_ISINF 1
#define HAVE_DECL__FINITE 0
#define HAVE_DECL__ISNAN 0
#define SIZEOF_INT 4
#define SIZEOF_LONG 4
#define SIZEOF_LONG_LONG 8
#define SIZEOF_SIZE_T 4
#define SIZEOF_SSIZE_T 4
#define SIZEOF_INT64_T 8
EOF
   printf '#define JSON_C_HAVE_INTTYPES_H 1\n#define JSON_C_HAVE_STDINT_H 1\n' > json_config.h
   sed -e 's/#cmakedefine .*$//' -e 's/@[A-Za-z_]*@//g' json.h.cmakein > json.h
   $CC -DHAVE_CONFIG_H -D_GNU_SOURCE -I. -Os -ffunction-sections -fdata-sections -c arraylist.c debug.c \
     json_c_version.c json_object_iterator.c json_object.c json_patch.c json_pointer.c json_tokener.c \
     json_util.c json_visit.c linkhash.c printbuf.c random_seed.c strerror_override.c
   $AR rcs libjson-c.a *.o
   mkdir -p inc/json-c && cp ./*.h inc/json-c/)
fi

# 2) onvif_simple_server (CGI) + wsd_simple_server (WS-Discovery) + onvif_notify_server (ONVIF events), and my two
#    programs (3), all linked into ONE static binary, busybox style: onvif_multi.c picks the program by the name it
#    is called by, and /usr/onvif has a symlink per program. Five static binaries carried mbedtls, zlib, json-c,
#    ezxml and libc five times: one binary is 358 KB instead of 711 KB (196 KB instead of 402 KB compressed).
if [ ! -d oss ]; then
  git clone -q https://github.com/roleoroleo/onvif_simple_server.git oss
  git -C oss checkout -q $OSS_COMMIT
fi
INC="-DHAVE_MBEDTLS -I$WORK/jsonc/inc -I$WORK/mbedtls/include -I$WORK/zlib -ffunction-sections -fdata-sections"
LIBS="$WORK/mbedtls/library/libmbedcrypto.a"
PROGS="onvif_simple_server wsd_simple_server onvif_notify_server ptz_move onvif_httpd"
cd oss
for s in device_service media_service media2_service ptz_service events_service deviceio_service imaging_service \
         analytics_service analytics_desc fault conf log ezxml_wrapper utils; do
  $CC -c $s.c -Os $INC -o $s.o
done
$CC -c ezxml/ezxml.c -Os $INC -o ezxml/ezxml.o
for s in onvif_simple_server wsd_simple_server onvif_notify_server; do $CC -c $s.c -Os $INC -Dmain=${s}_main -o $s.o; done
# The two daemons each define a few globals and helpers with the same names (debug, daemonize, signal_handler, ...).
# Only one program runs per process, so each keeps its own copy: make them local to their object. service_ctx is
# shared with the CGI's service code, so the notify server uses that one.
LOC="check_pid create_pid daemonize debug exit_main fLog print_usage signal_handler template_dir"
A=""; for s in $LOC; do A="$A --localize-symbol=$s"; done
$OBJCOPY $A wsd_simple_server.o wsd_simple_server.l.o
$OBJCOPY $A --localize-symbol=subs_evts --weaken-symbol=service_ctx onvif_notify_server.o onvif_notify_server.l.o
cd "$HERE"
# 3) My two programs: the PTZ glue (talks to Sofia) and the tiny HTTP server.
for s in ptz_move onvif_httpd; do $CC -c -Os -Wall -ffunction-sections -fdata-sections -I../../shared/common -Dmain=${s}_main $s.c -o "$WORK/$s.o"; done
$CC -c -Os -Wall onvif_multi.c -o "$WORK/onvif_multi.o"
cd "$WORK/oss"
$CC -static "$WORK/onvif_multi.o" onvif_simple_server.o wsd_simple_server.l.o onvif_notify_server.l.o \
  "$WORK/ptz_move.o" "$WORK/onvif_httpd.o" device_service.o media_service.o media2_service.o ptz_service.o \
  events_service.o deviceio_service.o imaging_service.o analytics_service.o analytics_desc.o fault.o conf.o utils.o \
  log.o ezxml_wrapper.o ezxml/ezxml.o -Wl,--gc-sections $LIBS "$WORK/zlib/libz.a" "$WORK/jsonc/libjson-c.a" \
  -lpthread -lrt -lm -Os -o "$WORK/onvif"
cd "$HERE"

# 4) Stage /usr/onvif. Only the XML templates the PTZ profile and the events need.
rm -rf "$HERE/out"; mkdir -p "$OUT"   # intentional: regenerates the staging dir of this add-on
$STRIP -o "$OUT/onvif" "$WORK/onvif"; chmod 755 "$OUT/onvif"
for p in $PROGS; do ln -s onvif "$OUT/$p"; done
for d in device_service_files media_service_files ptz_service_files events_service_files notify_files generic_files; do cp -R "$WORK/oss/$d" "$OUT/"; done
cp -R "$WORK/oss/wsd_files" "$OUT/"
cp onvif.conf start.sh "$OUT/"; chmod 755 "$OUT/start.sh"
echo "OK: out/onvif  ($(du -sk "$OUT" | cut -f1) KB raw)"
ls -l "$OUT" | awk 'NR>1 {print "  " $5, $NF}'
