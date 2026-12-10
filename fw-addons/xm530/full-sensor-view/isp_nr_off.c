// full-sensor-view add-on: writes a copy of the X2C-WR isp (official_20231008) with the 3D noise reduction off, so it no longer
// reserves its 3.6 MB of MMZ. It forces the isp's own "memory saver" path: the four isp_nr_* buffers are not
// allocated and the NR enables stay 0. Every original word is checked first; on any mismatch nothing is written and
// it exits 1. Built for the camera (used at boot, 1080 mode) and for the build machine (build.sh checks the patch).
// Usage: isp_nr_off SRC DST
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#define SIZE 532175
#define BASE 0x8000  // the isp is loaded at 0x8000 from file offset 0
static const struct { uint32_t va, old, new; } P[] = {
    {0x1687c, 0x1a00000e, 0xea00000e},  // bne -> b: skip alloc isp_nr_alpha
    {0x1692c, 0x1a00000d, 0xea00000d},  // skip alloc isp_nr_idx
    {0x169b0, 0x1a00000e, 0xea00000e},  // skip alloc isp_nr_idx_max
    {0x16a4c, 0x1a000011, 0xea000011},  // skip alloc isp_nr_fetch
    {0x16b50, 0x0584311c, 0xe1a00000},  // streq -> nop: keep the NR enables at 0
    {0x16b54, 0x05843120, 0xe1a00000},
    {0x16b58, 0x058430a0, 0xe1a00000},
    {0x1717c, 0x13a03000, 0xe3a03000},  // movne -> mov: the runtime 3D NR control is always 0
    {0x17180, 0x158d3160, 0xe58d3160},  // strne -> str
};
static uint8_t buf[SIZE + 1];
int main(int argc, char **argv) {
    if (argc != 3) { fprintf(stderr, "usage: isp_nr_off SRC DST\n"); return 1; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 1; }
    size_t n = fread(buf, 1, sizeof buf, f);
    fclose(f);
    if (n != SIZE) { fprintf(stderr, "%s: %zu bytes, not %d: not the X2C-WR isp\n", argv[1], n, SIZE); return 1; }
    for (size_t i = 0; i < sizeof P / sizeof P[0]; i++) {
        uint32_t w;
        memcpy(&w, buf + P[i].va - BASE, 4);
        if (w != P[i].old) { fprintf(stderr, "%s: %#x has %#010x, not %#010x\n", argv[1], P[i].va, w, P[i].old); return 1; }
    }
    for (size_t i = 0; i < sizeof P / sizeof P[0]; i++) memcpy(buf + P[i].va - BASE, &P[i].new, 4);
    f = fopen(argv[2], "wb");
    if (!f || fwrite(buf, 1, n, f) != n || fclose(f)) { perror(argv[2]); return 1; }
    chmod(argv[2], 0755);
    printf("isp: 3D noise reduction off (%zu words patched)\n", sizeof P / sizeof P[0]);
    return 0;
}
