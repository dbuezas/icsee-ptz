// PTZ control over the local Sofia (OPPTZControl, message 1400), on an open dvrip_t (dvrip.h).
// Shared by onvif/ptz_move and http/api.c so the move logic lives in one place.
//   ptz_dir(name)                 the Sofia command for left|right|up|down|in|out, or NULL
//   ptz_ctl(d, cmd, preset, step) one OPPTZControl; step 1..8; 0 on success
//   ptz_move(d, name, step)       start moving in a direction; 0 on success
//   ptz_stop(d)                   stop
//   ptz_preset(d, goto_it, n)     go to (1) or save (0) preset n
// A direction "just starts moving" with preset 65535; a stop is any direction with preset -1.
#ifndef PTZ_H
#define PTZ_H
#include "dvrip.h"

#define PTZ_UNUSED __attribute__((unused))
#define PTZ_MOVE 65535  // preset value meaning "just start moving"
#define PTZ_STOP (-1)   // preset value meaning "stop"

static PTZ_UNUSED const char *ptz_dir(const char *name) {
    if (!strcmp(name, "left")) return "DirectionLeft";
    if (!strcmp(name, "right")) return "DirectionRight";
    if (!strcmp(name, "up")) return "DirectionUp";
    if (!strcmp(name, "down")) return "DirectionDown";
    if (!strcmp(name, "in")) return "ZoomTile";
    if (!strcmp(name, "out")) return "ZoomWide";
    return NULL;
}

static PTZ_UNUSED int ptz_ctl(dvrip_t *d, const char *cmd, int preset, int step) {
    if (step < 1) step = 1;
    if (step > 8) step = 8;
    const char *j = dvrip_fmt(d,
        "{\"Name\":\"OPPTZControl\",\"SessionID\":\"%S\",\"OPPTZControl\":{\"Command\":\"%s\","
        "\"Parameter\":{\"AUX\":{\"Number\":0,\"Status\":\"On\"},\"Channel\":0,\"MenuOpts\":\"Enter\","
        "\"Pattern\":\"Start\",\"Preset\":%d,\"Step\":%d,\"Tour\":0}}}",
        cmd, preset, step);
    char *r = dvrip_call(d, 1400, j, NULL);
    int ret = dvrip_ret(r);
    free(r);
    return (ret == 100 || ret == 515) ? 0 : -1;  // both are success codes across firmwares
}

static PTZ_UNUSED int ptz_move(dvrip_t *d, const char *name, int step) {
    const char *cmd = ptz_dir(name);
    return cmd ? ptz_ctl(d, cmd, PTZ_MOVE, step) : -1;
}

static PTZ_UNUSED int ptz_stop(dvrip_t *d) {
    return ptz_ctl(d, "DirectionUp", PTZ_STOP, 5);  // any direction + preset -1 stops
}

static PTZ_UNUSED int ptz_preset(dvrip_t *d, int goto_it, int n) {
    return ptz_ctl(d, goto_it ? "GotoPreset" : "SetPreset", n, 5);
}
#endif
