// Shared by the add-ons (rtspd, ptz_move, onvif_httpd, telnetd).
//
// Sofia logs a user in with an 8-letter hash of the password, not the password, and keeps a hash for each account in
// /mnt/mtd/Config/Account1 (Account2 is a copy). That hash is only right until the password is changed (see
// sofia_logins below): the add-ons log in with their own account, "addons".
//
//   sofia_hash(pw, out)               hash of a password, as Sofia wants it in a DVRIP login
//   sofia_account_hash(user, out)     the stored hash of an account; 1 if the account exists
//   sofia_no_password(hash)           1 if the hash is the one of the empty password
//   sofia_logins(out)                 the DVRIP logins (user, hash) the add-ons try, best first (see below)
//
// Needs -lm (the MD5 constants come from sin()). The account file path can be changed with $ACCT_FILE (tests).
#ifndef SOFIA_H
#define SOFIA_H
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/stat.h>
#include <stdlib.h>
#include <string.h>

#define SOFIA_UNUSED __attribute__((unused))

static SOFIA_UNUSED void sofia_md5(const uint8_t *msg, size_t len, uint8_t out[16]) {  // RFC 1321
    static const uint8_t R[64] = {7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
                                  4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21};
    uint32_t K[64], h[4] = {0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476};
    for (int i = 0; i < 64; i++) K[i] = (uint32_t)(fabs(sin(i + 1)) * 4294967296.0);
    size_t nb = ((len + 8) / 64 + 1) * 64;
    uint8_t *m = calloc(nb, 1);
    memcpy(m, msg, len);
    m[len] = 0x80;
    for (int i = 0; i < 8; i++) m[nb - 8 + i] = ((uint64_t)len * 8) >> (8 * i);
    for (size_t off = 0; off < nb; off += 64) {
        uint32_t M[16], A = h[0], B = h[1], C = h[2], D = h[3];
        for (int j = 0; j < 16; j++) M[j] = m[off + 4 * j] | m[off + 4 * j + 1] << 8 | m[off + 4 * j + 2] << 16 | (uint32_t)m[off + 4 * j + 3] << 24;
        for (int i = 0; i < 64; i++) {
            uint32_t F, g;
            if (i < 16) { F = (B & C) | (~B & D); g = i; }
            else if (i < 32) { F = (D & B) | (~D & C); g = (5 * i + 1) % 16; }
            else if (i < 48) { F = B ^ C ^ D; g = (3 * i + 5) % 16; }
            else { F = C ^ (B | ~D); g = (7 * i) % 16; }
            F += A + K[i] + M[g];
            A = D; D = C; C = B;
            B += (F << R[i]) | (F >> (32 - R[i]));
        }
        h[0] += A; h[1] += B; h[2] += C; h[3] += D;
    }
    free(m);
    for (int i = 0; i < 4; i++) { out[4 * i] = h[i]; out[4 * i + 1] = h[i] >> 8; out[4 * i + 2] = h[i] >> 16; out[4 * i + 3] = h[i] >> 24; }
}

static SOFIA_UNUSED void sofia_hash(const char *pw, char out[9]) {  // MD5, then pairs of bytes summed mod 62
    static const char ch[] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    uint8_t d[16];
    sofia_md5((const uint8_t *)pw, strlen(pw), d);
    for (int i = 0; i < 8; i++) out[i] = ch[(d[2 * i] + d[2 * i + 1]) % 62];
    out[8] = 0;
}

static SOFIA_UNUSED int sofia_account_in(const char *path, const char *user, char out[9]) {
    static char buf[16384];
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    // Each user object has "Name" before "Password" (keys are sorted). The last "Name" before a "Password" is its owner.
    for (const char *p = buf; (p = strstr(p, "\"Password\"")); p += 10) {
        const char *v = strchr(p + 10, ':');
        v = v ? strchr(v, '"') : NULL;
        const char *e = v ? strchr(v + 1, '"') : NULL;
        const char *nm = NULL;
        for (const char *r = buf; (r = strstr(r, "\"Name\"")) && r < p; r += 6) nm = r;
        nm = nm ? strchr(nm + 6, ':') : NULL;
        nm = nm ? strchr(nm, '"') : NULL;
        const char *ne = nm ? strchr(nm + 1, '"') : NULL;
        if (!v || !e || !nm || !ne) continue;
        if ((size_t)(ne - nm - 1) == strlen(user) && !strncmp(nm + 1, user, ne - nm - 1) && e - v - 1 == 8) {
            memcpy(out, v + 1, 8);
            out[8] = 0;
            return 1;
        }
    }
    return 0;
}

static SOFIA_UNUSED int sofia_account_hash(const char *user, char out[9]) {
    const char *over = getenv("ACCT_FILE");
    if (over) return sofia_account_in(over, user, out);
    return sofia_account_in("/mnt/mtd/Config/Account1", user, out) || sofia_account_in("/mnt/mtd/Config/Account2", user, out);
}

static SOFIA_UNUSED int sofia_no_password(const char *hash) {
    char e[9];
    sofia_hash("", e);
    return !strcmp(hash, e);
}

// An add-on password is the first line of
//   /mnt/mtd/NAME   (written by hand over telnet; wins if the file exists, even empty)
//   /usr/NAME       (put in the image by build.sh)
// $env, if set, replaces both (tests). Returns 1 if a password is set.
static SOFIA_UNUSED int pass_file(const char *env, const char *mtd, const char *usr, char *out, size_t max) {
    const char *over = getenv(env);
    const char *list[] = {over ? over : mtd, over ? NULL : usr};
    out[0] = 0;
    for (int i = 0; i < 2 && list[i]; i++) {
        FILE *f = fopen(list[i], "r");
        if (!f) continue;
        if (!fgets(out, max, f)) out[0] = 0;
        fclose(f);
        out[strcspn(out, "\r\n")] = 0;
        break;
    }
    return out[0] != 0;
}

// The login of the RTSP and ONVIF add-ons: user "admin" and its own password, not the camera's (build.sh ADDONS_PASS).
// None set: those add-ons are open.
static SOFIA_UNUSED int addon_pass(char *out, size_t max) {
    return pass_file("ADDONS_PASS_FILE", "/mnt/mtd/addons.pass", "/usr/addons.pass", out, max);
}

// The telnet password (build.sh TELNET_PASS). None set: telnetd does not let anybody in.
static SOFIA_UNUSED int telnet_pass(char *out, size_t max) {
    return pass_file("TELNET_PASS_FILE", "/mnt/mtd/telnet.pass", "/usr/telnet.pass", out, max);
}
// The add-ons' own account. Once the admin password is changed, the account files no longer hold a hash that logs in:
// these firmwares (XM530 X2C-WR 2023, R80X30-PQ 2022) keep the OLD hash in "Password" and the new one only encrypted,
// in "PasswordV2", for every user. So fw-addons/addons_account.py makes a user "addons" (admin group) over DVRIP with
// a random password, and writes its login hash into the user's own "Memo": "add-ons key XXXXXXXX". Only root on the
// camera reads the account files, and over DVRIP only an admin sees the users. It does not change when the admin
// password changes. The keys of a user object are sorted, so its "Memo" comes just before its "Name".
#define SOFIA_ADDONS_USER "addons"
#define SOFIA_ADDONS_MEMO "add-ons key "
static SOFIA_UNUSED int sofia_addons_key_in(const char *path, char out[9]) {
    static char buf[16384];
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    for (const char *p = buf; (p = strstr(p, "\"Memo\"")); p += 6) {
        const char *v = strchr(p + 6, ':');
        v = v ? strchr(v, '"') : NULL;
        const char *e = v ? strchr(v + 1, '"') : NULL;
        const char *nm = e ? strstr(e, "\"Name\"") : NULL;
        const char *close = e ? strchr(e, '}') : NULL;
        if (!nm || (close && close < nm)) continue;    // that Name belongs to another object
        nm = strchr(nm + 6, ':');
        nm = nm ? strchr(nm, '"') : NULL;
        const size_t ml = strlen(SOFIA_ADDONS_MEMO), ul = strlen(SOFIA_ADDONS_USER);
        if (!nm || strncmp(nm + 1, SOFIA_ADDONS_USER "\"", ul + 1)) continue;
        if ((size_t)(e - v - 1) != ml + 8 || strncmp(v + 1, SOFIA_ADDONS_MEMO, ml)) continue;
        memcpy(out, v + 1 + ml, 8);
        out[8] = 0;
        return 1;
    }
    return 0;
}
static SOFIA_UNUSED int sofia_addons_key(char out[9]) {
    const char *over = getenv("ACCT_FILE");
    if (over) return sofia_addons_key_in(over, out);
    return sofia_addons_key_in("/mnt/mtd/Config/Account1", out) || sofia_addons_key_in("/mnt/mtd/Config/Account2", out);
}

// The DVRIP logins to try, best first, without duplicates: the one that last worked, the add-ons account (above), then
// admin with the account file's hash (right while the admin password was never changed, e.g. none) and with the
// add-ons password's (build.sh ADDONS_PASS). After a login works, call sofia_login_worked(): it is kept in RAM
// (/var/sofia_ok_login, gone at reboot), so later logins, also of other processes such as ptz_move (one per PTZ
// command), try it first and do not pile up failed logins.
typedef struct { char user[8]; char hash[9]; } sofia_login_t;
#define SOFIA_LOGINS 4
static sofia_login_t sofia_ok_login;
static SOFIA_UNUSED int sofia_logins(sofia_login_t out[SOFIA_LOGINS]) {
    sofia_login_t c[SOFIA_LOGINS];
    char pw[64];
    int n = 0;
    memset(c, 0, sizeof c);
    if (sofia_ok_login.hash[0]) c[0] = sofia_ok_login;
    else {
        FILE *f = fopen("/var/sofia_ok_login", "r");
        if (f) {
            if (fscanf(f, "%7s %8s", c[0].user, c[0].hash) != 2) memset(&c[0], 0, sizeof c[0]);
            fclose(f);
        }
    }
    if (sofia_addons_key(c[1].hash)) strcpy(c[1].user, SOFIA_ADDONS_USER);
    if (sofia_account_hash("admin", c[2].hash)) strcpy(c[2].user, "admin");
    if (addon_pass(pw, sizeof pw)) { sofia_hash(pw, c[3].hash); strcpy(c[3].user, "admin"); }
    for (int i = 0; i < SOFIA_LOGINS; i++) {
        int dup = !c[i].hash[0] || !c[i].user[0];
        for (int j = 0; j < n && !dup; j++) dup = !strcmp(out[j].user, c[i].user) && !strcmp(out[j].hash, c[i].hash);
        if (!dup) out[n++] = c[i];
    }
    return n;
}
static SOFIA_UNUSED void sofia_login_worked(const sofia_login_t *l) {
    if (!strcmp(sofia_ok_login.user, l->user) && !strcmp(sofia_ok_login.hash, l->hash)) return;
    sofia_ok_login = *l;
    FILE *f = fopen("/var/sofia_ok_login", "w");
    if (f) { fprintf(f, "%s %s\n", l->user, l->hash); fclose(f); chmod("/var/sofia_ok_login", 0600); }
}

#endif
