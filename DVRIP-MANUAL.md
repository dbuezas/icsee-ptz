# DVRIP configuration manual: Xiongmai XM530 "Sofia" cameras

**Scope.** This manual documents the DVRIP (port 34567) configuration options of Xiongmai XM530 cameras running the
"Sofia" firmware. Every statement is grounded in the Sofia binary and in read-only live reads of two real units; it
is not a guess from the config names. A separate section covers how far it carries over to a **Goke GK7202** camera
(the G4-WR), whose `/usr/bin/App` is XM's DVRIP server ported to that SoC and differs in the ways noted there. The
**CareCam (ZJ-TRAS, port 16668)** is a different protocol entirely and is out of scope.

Cameras and firmware verified:

| Camera | Chip / build | Source used |
|---|---|---|
| X2C-WR | XM530 Sofia, Jul 20 2023 | Sofia from the camera's image + read-only live reads, 2026-12-13 |
| R80X30-PQ | XM530 Sofia, Jan 11 2022 | Sofia from the camera's image + one read-only live pass, 2026-12-13 |
| G4-WR | Goke GK7202V300 (`App`, May 2022) | decompile + read-only live reads (see section 9 only) |

Method: Sofia was decompiled with Ghidra 12.2 (headless) and every config name was followed to the code that
registers it (default value), checks it (verify callback), applies it (apply callback) and reads it elsewhere.
Live values come from read-only `get_config` (1042) and `get_ability` (1360) calls; nothing was ever written to any
camera (no `set`, reboot, firmware, user or PTZ change).

Tags: **(code)** seen in the decompiled firmware, **(tested)** seen in a live read, **(unverified)** neither (the
missing piece is named). Credentials, keys, serial numbers, MACs and LAN details are masked; example IPs stand in
for real ones.

"X2C" = X2C-WR, "R80" = R80X30-PQ. Code addresses are from the X2C build unless marked R80.

Sections: 1 config system · **2 security review** · 3 camera image · 4 encoding/audio/recording · 5 detection/alarms
· 6 network/cloud/ONVIF · 7 general/system/PTZ · 8 commands/info/abilities · 9 Goke G4-WR · 10 X2C vs R80 differences.
Readers who only care about privacy/safety should jump to **section 2**.

## 1. How the config system works

### 1.1 Messages

| Code | Request | Reply | Use |
|---|---|---|---|
| 1042 (0x412) | `{"Name": N, "SessionID": S}` | 1043, `{"Name": N, N: value, "Ret": r}` | read a config (code, tested) |
| 1040 (0x410) | `{"Name": N, "SessionID": S, N: value}` | 1041, `{"Name": N, "Ret": r}` | write a config (code) |
| 1044 (0x414) | - | none | accepted and ignored (code) |
| 1046 (0x416) | ChannelTitle set | 1047 | channel title (code) |
| 1048 (0x418) | ChannelTitle get | 1049 | channel title from `AVEnc.VideoWidget` (code) |
| 1360 (0x550) | `{"Name": A}` | 1361 | read an ability (section 8) |

Commands (OP*), info queries (1020) and abilities are in section 8.

### 1.2 Names

- A name is `Top.Sub`, `Top.Sub.Field...` or `Top.Sub.[n]` (one channel of an array). The config manager splits at
  the first `.`, looks up the top-level tree (`Camera`, `NetWork`, ...) and walks the rest (code, `FUN_00023220`).
- A top-level name alone (`AVEnc`, `Camera`) returns the whole tree. **Do not read `AVEnc` or
  `AVEnc.DefinitionCfgTable`:** on 2026-12-12 this made Sofia stop answering and restart on all cameras.
- A sub-name that is not registered under a registered top level answers **Ret 100 with value `[null]`**, not 607
  (tested: `fVideo.InVolume` and `Alarm.AlarmOut` on X2C). Treat `[null]` as "not supported".
- An unknown top level answers **Ret 607** (code: `FUN_0014ff90`, tested).
- A few names have their own get/set handlers instead of the config manager (code, X2C `FUN_00158748` get,
  `FUN_00159050` set): get `ChannelTitle`, `Status.NatInfo`, `Alarm.AlarmOut`, `TempuratureDetect`,
  `Encode264ability`, `LedCtrl`, `XMFactoryTest.DetectTrack`, `System.EnvMac`; set `ChannelTitle`,
  `AVEnc.VideoWidget`, `General.Location.Language`, `LedCtrl`, `AVEnc.SmartH264`, `Camera.Param`, `AVEnc.Encode`,
  `Simplify.Encode`, `Camera.WhiteLight`, `Detect.HumanDetection`, `Detect.DetectTrack`, `Camera.ParamEx`,
  `NetWork.OnvifPwdCheckout`, `Ability.VoiceTipType`, `Detect.ParkingLotDetect`, `XMFactoryTest.DetectTrack`,
  `fVideo.OSDInfo`, `System.ExUserMap` (several of them only when a product feature flag is set). The special
  setters can rewrite other configs too; see each config.
- `Simplify.Encode` is not stored: the config manager builds it from `AVEnc.Encode` on read and writes the fields
  back into `AVEnc.Encode` on set (code, `FUN_000236c4`, `FUN_000245c4`).

### 1.3 Permissions

Before a get or set, Sofia matches the name against a table of 76 prefixes and checks that the logged-in user has
the right listed there (code, `FUN_0014ddc0`; table in .rodata). No match = no check (it logs
`config:[%s] no authority check!`). Missing right = **Ret 107**.

| Right | Prefixes |
|---|---|
| GeneralConfig | General.General, General.Location, System.TimeZone |
| EncodeConfig | AVEnc.Encode, Simplify.Encode, AVEnc.EncodeStaticParam, AVEnc.SmartH264, AVEnc.SmartH264V2 |
| RecordConfig | Storage.Snapshot, Record, ExtRecord |
| CommConfig | Uart.Comm |
| NetConfig | NetWork.NetCommon, NetIPFilter, NetDHCP, NetDDNS, NetEmail, NetNTP, NetPPPoE, NetDNS, Wifi, Net3G, NetFTP, NetMobile, AlarmServer, Upnp, RTSP, VPN, PMS, Nat, CloudStorage, DAS, TranCommData, OnlineUpgrade, IPAdaptive, OnvifPwdCheckout, ModelName (all `NetWork.`); Encode264ability, OEMcfg.Correspondent, Custom.HMS |
| AlarmConfig | Alarm.LocalAlarm, Alarm.AlarmOut, Alarm.CombineAlarm, Alarm.NetAbort, Storage.StorageNotExist/LowSpace/Failure, Detect.MotionDetect, BlindDetect, LossDetect, Analyze, HumanDetection, VolumeDetection |
| PtzConfig | Uart.RS485, Uart.PTZ, Uart.PTZPreset, Uart.Tour |
| ChannelTitle | ChannelTitle |
| VideoConfig | fVideo.GUISet, AVEnc.VideoWidget, AVEnc.VideoColor |
| AutoMaintain | General.AutoMaintain |
| IPCCamera | Camera.Param, ParamEx, WhiteLight, FishLensParam, FishViCut, ClearFog |
| SysInfo | Status.NatInfo, Ability.SerialNo, TempuratureDetect |
| Account | General.PwdSafety, System.ExUserMap, NetWork.TUTKIOTC, System.ProductId |

Matching is by prefix (`strncmp` with the table entry's length), so for example `NetWork.NetCommonX` would also need
NetConfig. Everything else (Detect.DetectTrack, Camera.ParamEx is listed, but `General.AppBindFlag`,
`NetWork.DisableXmServerConn`, `NetWork.NetPubCfgDomain`, ...) has no check beyond being logged in (code).

### 1.4 What a set does

1. The JSON body is parsed; failure = Ret 117 (code).
2. Permission check (1.3).
3. Special setter if the name has one (1.2), else `CConfigManager::setConfig` (code, `FUN_00023d98`):
   - The new value is merged with the stored one: **fields you leave out keep their current value** (merge
     `FUN_00022904`, flag 1: only null/missing leaves are filled from the stored value).
   - If the merged value equals the stored one, nothing else happens.
   - "Verify" callbacks registered for the top level run; any of them can reject the value.
   - The value is stored, "apply" callbacks run (they push the value to the isp, encoder, network, ...), and the
     top-level tree is saved gzip-compressed to `/mnt/mtd/Config/Json/<Top>` (the old file is kept as
     `<Top>.second`). Sets from DVRIP carry flag 0x100, which saves through the delayed `ConfigSave` timer.
4. Reply `Ret` (code, `FUN_0014de74`):

| Ret | Meaning |
|---|---|
| 100 | done |
| 603 | done, takes effect after a reboot |
| 606 | a verify callback rejected the value ("config %s verify failed") |
| 609 | rejected (flag 0x40 from a callback) |
| 107 | no permission |
| 117 | bad JSON body |
| 607 | unknown name (get) |

5. **Auto reboot:** if the result is 603 (or a reboot was already pending) **and the session logged in with
   LoginType `DVRIP-NVR`, `DVRIP-Mobile`, `DVRIP-XmEye`, `DVRIP-Xm030` or `DVRIP-DSS`**, Sofia logs
   "auto reboot in 10 seconds" and reboots (code, `FUN_0014ff90`). The Home Assistant integration logs in with
   `DVRIP-Web`, so it gets the 603 but no reboot.

### 1.5 What a get does

The value comes from memory. On the first read of a name, Sofia fills fields missing from the stored tree with the
registered default, and runs the verify callbacks on the stored value; **if they reject it, the stored value is
replaced with the default** (code, `FUN_00023220`). So a hand-edited config file with an out-of-range value comes
back as the default.

### 1.6 Product feature flags

Many configs and fields exist only when a compiled-in feature flag is set (`HasFunc(n)`, a 314-byte table filled at
start in `FUN_0001673c`). Most flags are constants of the build; a few depend on the hardware: the light type read
from the isp (`camera_get_ledMode`: 1 = IR only, 2 = white + IR "double light", 3 = other) and flag files such as
`/mnt/mtd/Flags/SoftPhotosensitiveFlag`, `/mnt/mtd/Flags/DoubleLightCameraFlag` and
`/mnt/mtd/Flags/FullDuplexTalkFlag` (code). A name gated by a flag that is off is not registered, so it reads as 607.

### 1.7 Supported names at a glance

Registered with a default (`CFG_REGISTER`): 129 names on X2C, 127 on R80 (code). Answered live with a value:
see each section; names that are registered but still answer 607 are gated off by a feature flag.


## 2. Security review: backdoors, phone-home and debug paths

Every item here was traced in the Sofia code; live checks are marked (tested). Verdicts: **vendor feature**
(documented, behaves as a normal remote-admin feature), **weak** (real hardening gap, but needs a valid login or
local access), **backdoor risk** (reachable without proper authentication, or a non-device-specific secret).
Short answer: no remote-unauthenticated code-exec over local DVRIP and no hidden hardcoded login were found in
Sofia. The real issues are a **partly-ineffective set of cloud switches** (the `DisableXmServerConn` "disable" group
is read from defaults and does nothing over DVRIP, though the positive enables — NAT/P2P, push, online-upgrade — are
honored; see section 2.4 / 6), **telnet-unlock plumbing that is inert on stock** (the firmware has the unlock
commands but ships no `telnetd`, so they cannot open a shell until a daemon is added — section 2.2), and an
**authenticated arbitrary file write** (section 2.3). None is reachable by an anonymous LAN peer, and all are
neutralised by what this deployment already does — block XM's servers and keep the cameras behind a real password on
a trusted network.

### Pre-login (unauthenticated) attack surface

The command gate (code, `FUN_00130788`) rejects every DVRIP message from a session that has not logged in, except
this allow-list: **1000** (login), **0x3f1/0x3f2**, **0x585**, **0x590**, **0x59a**, **0x672**, **0x67c**, **0x80e**.
0x672/0x67c are the password-recovery path; the rest are device-discovery/login negotiation. Everything else
(config get/set, OPFile, OPTelnetControl, PTZ, upgrade, user management, …) needs an authenticated session. (code)

| Pre-login msg | Purpose | Guard | Verdict |
|---|---|---|---|
| 1000 | login | account check; MD5 of the Sofia 8-char hash | vendor feature |
| 0x672 / 0x67c | password recovery (`GetRandomUser` / `SetNewPassword`) | **LAN only** ("Not in local network!"); needs the security-question answer or the date-based code XM support computes | weak (vendor master-reset; see below) |
| 0x585/0x590/0x59a/0x80e/0x3f1/0x3f2 | device discovery, DHCP/IP negotiation, capability probe | returns device info only; no config write | vendor feature |

### Open ports (tested on my cameras: the kernel's socket tables, with the program that holds each)

| Port | Program | What it is |
|---|---|---|
| 34567/tcp | Sofia (`App` on the G4-WR) | DVRIP: the apps, CMS, Home Assistant. Login needed except the allow-list above. |
| 34568/udp | `App` (G4-WR) | DVRIP over UDP (`NetWork.NetCommon.UDPPort`). Not open on the X2C-WR. |
| 34569/udp | Sofia / `App` | The IP-search broadcast below (msg 0x5fc). |
| 23000/tcp | Sofia / `App` | The XM cloud **agent**, a libevent server thread inside Sofia (strings "libagent"/"agent device"). Binds **0.0.0.0** on a settable master port (default 23000, range 23000..65000; code `FUN_0018f818`, bind helper `FUN_00198538`). Minimal HTTP; dispatches by URL only — `/setconfig`, `/delconfig`, `/status`, else 404 (code `FUN_00195da0`). **No authentication** (parser `FUN_00198cb4` reads no auth header; accept `FUN_0018f724` applies only `set_socket_nonblock`, no source-IP check) and **no read-back verb**. `/status` returns only `{ErrorNum, ErrorString:"connected"/"disconnected"}` — no uuid/authcode. A bare connect stays silent; a well-formed `GET /status HTTP/1.0` + `Content-Length: 0` returns `HTTP/1.1 200` with that JSON (tested live, X2C). |
| 81/tcp, 554/tcp | `App` (G4-WR) | The G4-WR's own web server and its stock RTSP. |
| 3001/udp | `App` (G4-WR) | The "IP Adaptive" listener (thread `UniviewIPAdaptive`, sibling of the 34569 search; handler `FUN_000fa260`, port `0xB90B` from the data pool). It only waits for a Uniview NVR's `SYSTEM_SEARCHIPC_MESSAGE` search packet (≤1024 B into a 1028 B buffer, no overflow) and sets a flag — it **never sends a reply**. Off by default (`NetWork.IPAdaptive=false`). Benign. |
| 80, 554, 5004-5005/udp, 8080, 3702/udp, 23 | add-ons | This repository's add-ons (web app, RTSP, ONVIF, telnet), not stock. |

### 1. IP-search broadcast / "change IP by MAC" (msg 0x5fc → reply 0x5fd)

A UDP broadcast handler (code, `FUN_001183dc`, `CIPSearch::DealMsg`). The request carries a target `MAC`; the camera
ignores it unless the MAC matches its own. Three sub-actions:

| Sub-action | Trigger | Auth | Effect | Verdict |
|---|---|---|---|---|
| Express IP set | header flag byte = 1 | **none** (MAC match only) | sets a **runtime** IP/mask/gateway on `eth0` via ioctl; not persisted, lost on reboot | weak (transient L2 DoS; the SADP-style "reach a misconfigured camera" feature) |
| Persist NetCommon | else branch | **admin password** (`CUserManager::IsPasswdValid`, MD5) | writes `NetWork.NetCommon`, optionally disables DHCP | vendor feature |
| Disable IP filter | persist branch **and** `HttpPort==29781 (0x7455)` **and** `TCPPort==29782 (0x7456)` | **admin password** (re-checked) | sets `NetWork.NetIPFilter.Enable=false` | vendor feature (not an auth bypass) |

**Verdict: not a backdoor.** The persistent change and the IP-filter-off both require the correct admin password
(verified twice). Only the one-shot runtime IP set is passwordless, and it only changes the live interface address
(reversible on reboot) for a host already on the same L2 segment that knows the MAC. **X2C-WR only** — the R80X30-PQ
binary has no `0x7455/0x7456` branch (code).

**TCP 23000 (XM cloud agent) — verdict: unauthenticated LAN control channel; transient cloud DoS + MITM of cloud
sessions, not an identity leak and not RCE.** It binds every interface with no auth and no source check, so any host
on the LAN can POST `/setconfig` (keys `tcp_access_ip`, `tcp_access_port`, `authcode`, `oemid`, `device_tcp_port`) to
repoint the camera's cloud/P2P relay to an attacker server and restart the tunnel (`FUN_00194b58`), or `/delconfig`
to drop it. This is **not** a secret leak: the register frame the camera then sends (`FUN_00191470`: `AuthCode`,
`SerialNumber`) reads those from the same globals `/setconfig` just wrote (`DAT_003b0bd8`/`0bd4`), and `authcode` is
a required key, so the attacker only gets back the `authcode` it supplied — the device's real one never leaves, and
there is no read-back verb (`/status` returns only `{ErrorNum, ErrorString:"connected"/"disconnected"}`). Sofia also
re-pushes the real cloud config to `127.0.0.1:23000`, so a redirect is transient/self-healing. The real impact: while
the redirect sticks, the attacker (a) DoSes the cloud/P2P path and (b) sits in the middle of XMeye sessions and can
capture the phone's own DVRIP login in transit. It is not a takeover: the inbound `MSG_DEV_START_CON` (`FUN_00191efc`)
opens an upstream to the attacker and a downstream to `127.0.0.1:DestPort` as a plain TCP client with no trust flag,
so the relayed stream still hits the normal DVRIP listener (`FUN_000e8990`, referenced once) and still needs the admin
login — no in-process injection, net new reach is only loopback-bound ports. Adding a user is **not** reachable here:
`AddUser` (DVRIP `0x5c4`, `FUN_0014ab54`) is not in the pre-login allow-list and needs a logged-in session. The TLS
uplink does not verify the server cert (`FUN_001c10a4`: method + SNI only, no CA, no verify bit) — from code, not yet
live-confirmed. Internet-exposed only if 23000 is port-forwarded (nothing does by default). Severity: medium, LAN-only
— on par with the passwordless Express IP set above. To stop the XM cloud, use `NetWork.DisableXmServerConn` (or the
`local-only` add-on), not this port.

A separate, **not** cloud-reachable lead: Sofia's firmware-signature check is skipped when no public key is
provisioned (string `"0v: VerifyMx8QSign, no pub, skip check Mx8Q"`, verify primitive `FUN_00041494` → RSA
`FUN_001842fc`, in `CUpgrader`). That is the OnlineUpgrade / DVRIP-upgrade path, which needs an admin login or the real
upgrade server; the cloud agent cannot reach it. A possible malicious-firmware angle, logged here for follow-up.

### 2. Telnet "unlock" commands — and why they are inert on stock firmware

The firmware contains telnet-unlock logic, but **the stock image ships no telnet daemon**, so the unlock commands
cannot by themselves give a shell. This is the key correction: the "unlock" flips flags and/or runs a command
string, but there is no `telnetd` for it to start.

**No telnetd in any stock image (tested, from the firmware images):**

| Model | busybox has `telnetd` applet? | standalone `telnetd` binary? | telnet-unlock command present? | **unlock gives a shell on stock?** |
|---|---|---|---|---|
| X2C-WR (XM530) | no (applet absent in `/bin/busybox`) | no (`/usr/bin` = armbenv, dvrHelper, isp, netinit, Sofia, Squirrel) | yes (OPTelnetControl, TelnetDebug, netip_telnet) | **no — nothing to run** |
| R80X30-PQ (XM530) | no (applet list: `[ ash awk … w`, no `telnet*`) | no (`/usr/bin` = isp, Sofia, Squirrel) | yes | **no** |
| G4-WR (Goke) | no (applet absent) | no (`/usr/bin` = App, EnvPartCheck, hostapd, netinit, ProductDefinition, Squirrel, XmDemux, XmDvrBox, XmEnv, XmGpio, xmmm, XmNetPhy, XmWlanDaemon) | yes (same logic inside `App`) | **no** |

The project's **own telnet add-on works because it SHIPS a `telnetd` binary** (plus a launcher); it does not rely on
these commands. So "this is how the add-on works" is wrong — the add-on supplies the missing daemon.

**What the unlock commands actually do (code):**

- **OPTelnetControl** (msg 0x7f8, `FUN_00163e70`), needs a login. `GetSaftyCode` returns an AES challenge derived
  from `/usr/bin/Squirrel/rs485/TelPubBase` and a firmware-baked key fragment (byte-identical across both XM530
  builds and the Goke — a shared constant, not per-device; literal withheld). `TelnetEnable` just **removes** the
  flag file `/mnt/mtd/Log/9530Disable`; `TelnetDisEnable` **creates** it. **Nothing else in Sofia ever reads
  `9530Disable`** (it is touched only inside this one handler) and no code spawns a daemon when it is absent, so on
  stock firmware `TelnetEnable` changes a flag that starts nothing.
- **TelnetDebugOpen / …OpenForever / …Close** (`FUN_0013f114`): set `Ability.TelnetDebugMode.Open` and call the SDK
  hook `FUN_00018988` — which on the X2C build is a **stub that just returns −1** (and `LibXmDvr_Debug_*`, a logging
  toggle). No daemon is started.
- **netip_telnet / NetIPTelnet.Command** (`FUN_00114dd0` over the cloud/relay link; command path `FUN_00141a8c`):
  sets an internal flag and, in the command path, runs a whitelisted command string (allows `cd`, `telnetd`,
  `sleep`, `upgrader`, `cat /var/sofia.log`). If the command is `telnetd …` the firmware would exec it — but there
  is no `telnetd` on disk, so it fails. This cloud path is **not** gated by a local DVRIP login (its authentication
  is the device's XM cloud session), and the `netip_telnet`/`service_enable_switch` strings are **X2C-WR only**
  (absent from the R80 build). (code)
- `Ability.TelnetDebugMode` (1360) only reports the feature flag; live `Open=false` on both (tested).

**Verdict: weak, and inert on stock.** None of these paths is reachable by an unauthenticated LAN peer (the local
ones need a login; the cloud one needs the XM session). More importantly, on a factory camera they **cannot produce
a shell**, because no telnet daemon is present — the unlock is latent plumbing that only becomes dangerous once a
`telnetd` binary is added (as the project's add-on deliberately does, or as an attacker with the OPFile write +
login could). The shared-key challenge is therefore not a "root backdoor" on stock firmware; it is a disabled
debug hook. Keep the device on a real password and off untrusted networks regardless. (code, tested)

### 3. OPFile — flash file read/write (msg 0xdac → reply 0xdaf)

Requires a logged-in session (code, `FUN_00164b88`). The request has `OPFile.{Path, FileName, FileSize}` and a data
payload. Target path:

- if `Path` is present (a string) → `"<Path>/<FileName>"` — **attacker-chosen directory**;
- else write → `/mnt/mtd/NetFile/<FileName>`, read → `/var/NetFile/<FileName>`.

The filename/path go straight into a 64-byte `snprintf("%s/%s")` with **no `..`/prefix allow-list** (contrary to an
earlier note that claimed one — there is none in the code). So an authenticated client can write to the persistent
flash config partition (`/mnt/mtd/...`) and to `/var`, bounded only by the 64-byte path and what the filesystem
allows. `/usr` is a read-only squashfs, so this does not directly overwrite `Sofia`/`App`, but writing boot-read
files under `/mnt/mtd` is a plausible persistence/code-path primitive.

**Verdict: weak (authenticated arbitrary file write).** Needs a valid login; not an unauthenticated backdoor, but a
genuine hardening gap (no path restriction). Present on all three models (code).

### 4. Cloud / phone-home hosts and which switches actually work

Hardcoded hosts in the binaries (strings + callers, code):

| Host | Role | X2C-WR | R80X30-PQ |
|---|---|---|---|
| `access-{dss,rps,alc,pms}.secu100.net`, `caps.xmcsrv.net`, `pub-cfg.secu100.net`, `pub-pms-pic.secu100.net` | XM P2P cloud / relay / push / config | yes | yes |
| `push.umeye.cn`, `d.xmeye.net/xmeye`, `aiotsecu.com`, `upgrade.secu100.net` | push, QR landing, OEM, firmware check | yes | yes |
| `pub-tcs.secu100.net:5150` | cloud config set | yes | — |
| `logsvr.xmcsrv.net/getcfg` | fetches an error/telemetry "report strategy" (sends device `sn`) | — | yes |
| `mac.secu100.net`, `xmcloud.xmsecu.com` | MAC/cloud resolver (eznat) | — | yes |
| `121.43.188.x:8002/FactoryWebService.asmx` | **factory-line** device registration, hardcoded line account `XM001` and password (masked); no reachable caller in the running image | — | present (code, no caller) |
| `no-ip`, `oray`/`hphwebservice.oray.net`, `3322`, `ip.3322.net` | third-party DDNS providers, used only if DDNS is configured | — | yes |

**The off-switch does not take effect over DVRIP (code + tested).** `NetWork.DisableXmServerConn` can be set and
read back (a 1042 read returns `DisableAll=true` on both cameras), but the cloud code reads this config through
`CFG_GETDEFAULT` — the **registered default tree**, not the stored value a DVRIP `set` writes. The config system
keeps two trees: a live tree (object byte +8, written by `set` and by the boot loader from `/mnt/mtd/Config/Json/*`)
and a default tree (byte +0x18, filled only by `CFG_REGISTER` and any `/mnt/mtd/FactoryCfg/<Top>.fac`). `CFG_GET`
(msg 1042) returns the live value; `CFG_GETDEFAULT` returns the default-tree value. The cloud/NAT readers all call
`CFG_GETDEFAULT`, and the registered default is `DisableAll=false` on **both** cameras (`JBool(...,0)` at
registration, X2C + R80), with **no `NetWork.fac` override** on the X2C-WR (only `General.fac`, which sets the
language — tested). So the cloud/relay client runs regardless of the stored setting.

**Confirmed running on the X2C-WR (tested):** `/mnt/mtd/Config/RPSConnError.txt` was written the day of this review.
It is the RPS/NAT module's "rps conn error" diagnostic (`FUN_00114dd0`, `param_3==1`; the same module resolves
`secu100.net` via `GetNatServerIP`), dumping `date`/`ifconfig`/`route`/`netstat` and a connectivity self-test that
logged `ping_8.8.8.8_failed` and `ping_microsoft_failed`. In other words the camera's P2P/relay client is live,
tried to reach XM, and only failed because this LAN blocks outbound to XM.

Note the two cloud components are separate: the **RPS/NAT P2P relay client** above does run; the heavier **"PushPic"
push-cloud object** (which would register `NetWork.PMSConfig`/`RPSConfig`/`CSSConfig`) is *not* constructed on these
units, which is why those three sub-configs answer 607 (code, `FUN_0019f758` ctor via `FUN_0019aa48`→`FUN_001a0204`;
tested). The ordinary cloud configs (`PMS`, `DAS`, `DisableXmServerConn`) are registered on the normal boot path and
answer 100.

**Not every cloud switch is a no-op — only the `DisableXmServerConn` "disable" group is.** Going switch by switch
(reader traced in code; "honored" = the running service reads the stored/live value via `CFG_GET`, "ignored" =
read via `CFG_GETDEFAULT` or never read). See section 6 for the per-field detail.

| HA switch | Config field | `set` honored? | What it actually controls |
|---|---|---|---|
| cloud P2P / XMeye | `NetWork.Nat.NatEnable` | **honored** (CFG_GET, `OncfgNatChange`) | XMeye NAT/P2P direct-connect registration. Live `false` on both → P2P off |
| cloud push | `NetWork.PMS.Enable` | **honored** (CFG_GET, "XmCloud PMS Start/Stop") | starts/stops the XM push client |
| online upgrade / auto | `NetWork.OnlineUpgrade.Enable` / `AutoCheck` / `AutoUpgradeImp` | **honored** (CFG_GET, `FUN_001ad3dc`) | gates the online firmware check and auto-upgrade |
| UPnP | `NetWork.Upnp.Enable` | **honored on R80** (CFG_GET); **absent on X2C** (607) | R80 LAN IGD port-mapping (not a phone-home) |
| block all cloud | `NetWork.DisableXmServerConn.DisableAll` | **ignored** (CFG_GETDEFAULT) | would gate the whole XM cloud object; read from the default (`false`), so a DVRIP set does nothing |
| block RPS | `…DisableRPS` | **ignored** (read from the GETDEFAULT blob) | would gate the RPS relay; RPS runs anyway (RPSConnError.txt) |
| block DSS / NAT | `…DisableDSS` / `…DisableNAT` | **ignored** (never read at runtime) | no runtime reader at all |
| DAS cloud | `NetWork.DAS.Enable` | **ignored** (registered, never read) | DAS feature not wired on these builds → no effect |

So the user's instinct is right: the positive enables work. The **effective** HA switches are cloud-P2P
(`Nat.NatEnable`), cloud-push (`PMS.Enable`), online/auto-upgrade (`OnlineUpgrade.*`) and, on the R80, UPnP. The
**ineffective** ones are the whole `DisableXmServerConn` block-* group and `DAS.Enable`. Turning NAT and PMS off
does stop XMeye P2P and push; but the **RPS relay still dials out** (it is gated only by `DisableRPS`, which is
ignored), so a DVRIP set alone cannot fully silence the phone-home.

**Verdict: mixed — honored enables, an ineffective disable-group (weak).** Not malicious and not a remote entry
point (the camera dials out; nothing dials in without the XM account). To fully stop the phone-home, block the
hosts at the network (what this deployment does), set `DisableAll` in `/mnt/mtd/FactoryCfg/NetWork.fac` (the default
tree the code actually reads), or keep the admin password empty (next item). The factory-SOAP registration carries a
hardcoded line credential but has no reachable caller in the running firmware (code).

### 5. 72-hour admin lock and empty-password cloud block (login, code)

In `COpLogin` (`FUN_00134834`): if `admin` has an **empty password**, the camera refuses to start NAT/RPS
("error, admin empty pwd, forbid NAT and RPS!") and, once uptime passes **72 hours**
(`System.AccRestoreTime.RestoreTime`), refuses admin DVRIP login entirely — except for `LoginType` `DVRIP-NVR` and
`DVRIP-PCT`. **Verdict: hardening feature**, not a backdoor: it forces the installer to set a password, and the
NVR/PCT carve-out is for first-time provisioning on a closed link.

### 6. Password recovery (msg 0x672/0x67c, pre-login, code)

Reachable before login but **LAN-only** ("Not in local network!"). Two routes: the user's security question/answer or
security email (`General.PwdSafety`, stored hashed/masked), or XM's date-based "super" code that support computes from
the device date and IDs (`p1:%s p2:%s t:%02d%02d`). **Verdict: vendor master-reset (weak).** Standard for this class;
exposure is limited to the local network and to whoever can compute XM's code. Keep the device off untrusted LANs and
set a real recovery question.

### 7. Other items checked — nothing hidden found

- No hidden message code outside the dispatcher: every handled code routes through the one gate in `FUN_00130788`
  and is listed in section 8. (code)
- No hardcoded device login in Sofia (the only hardcoded account is the unreachable factory-SOAP `XM001`). The
  account store is `/mnt/mtd/Config/Account*` with `PasswordV2` (not decoded, per scope). (code)
- No `getenv`-gated debug backdoor in the DVRIP path; `System.logLevel`/`Ability.TelnetDebugMode` only change logging
  and the telnet-feature flag. (code)
- `OPSystemUpgrade`/`OPSendFile` (firmware update) require a login and a signed/size-checked package; they change
  state, so they were not exercised. (code)
- The encryption handshake (`OPMonitor` → `NotEncryptMsgID`) exists but the X2C answered plaintext in practice
  (tested); it is a transport-obfuscation layer, not authentication.


## 3. Camera image (Camera.*, Camera1, WdrConfig, AVEnc.VideoColor)

How a Camera.Param value reaches the sensor: Sofia's apply callback calls a small wrapper per field; the wrapper keeps the
last value sent (cache at 0x3c4928+off on X2C) and, only when it changed, sends a message over the SysV queue
`/tmp/ispmsg` to the `isp` process, which calls the matching `XM_MPI_CAM_*` / `camera_set_*` function. The message type
is given per field below as "isp N". Set reply 606 = a verify callback rejected the JSON. (code)

### Camera.Param
Cameras: X2C, R80. Authority: IPCCamera. Shape: array, one object per channel (1 here).
Code: X2C register FUN_000a6a64, apply 0xa4390 (per field FUN_000a386c), verify 0xa3140, fix-up 0xa9114; DVRIP special
setter 0x1570dc / ".[0]" 0x156a54. R80 register FUN_000976b4, special setter 0x16e1c4 / 0x16e7c0.
The main image/exposure/day-night config. Values with "0x..." strings are parsed as hex or plain int (FUN_00021788).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| AeSensitivity | int 1..10 (else 5) | 5 | isp 8 `camera_set_ae_sensitivity_chn`: stores it and sets the day/night switch delay to value−3 (0 below 4). Despite the name it tunes day/night switching, not AE. | (code) |
| ApertureMode | hex bool | 0x0 | isp 0x1e SetAperture (auto iris). No iris on these lenses. | (code) |
| BLCMode | hex bool | 0x0 | isp 2 SetBlc (backlight compensation). | (code) |
| DayNightColor | hex 0..6 | 0x0 | isp 1 SetDncMode. X2C: 0 auto, 1 colour (IR off, filter day), 2 B/W (IR on), 3 auto two lights, 4 colour + white light, 5/6 = 0. R80: 0/6 auto but IR LEDs never on, 1 colour, 2 B/W with IR off, 3 per Camera.WhiteLight, 4 white LED always, 5 IR at night. See notes. | (code); behaviour per value seen in earlier write tests |
| Day_nfLevel | int 0..5 | 3 | isp 0xd SetNrLevel (day noise reduction strength), clamped 0..5. | (code) |
| Night_nfLevel | int 0..5 | 3 | isp 0xe SetNrLevel (night). | (code) |
| DncThr | int 10..50 | 30 | isp 5 SetDncThr, clamped 10..50: day/night switch threshold, used only when the switch is not the soft-photosensitive path. | (code) |
| ElecLevel | int 1..100 | 50 | isp 4 SetLumTarget (target brightness). isp clamps 0..100 and then ignores values outside 25..75. Fix-up: ≤0 is replaced by the current isp value, else 50. | (code) |
| EsShutter | hex | 0x2 | isp message `{0xb,1,v}` → FUN_000316bc stores it in the per-channel ISP struct (+0x1f; forced 0 for two sensor types and sensor mode 0x11). No isp control loop reads it back (only a getter), so it has **no observable effect** in this firmware — a vestigial electronic-shutter slot. | (code) |
| ExposureParam.Level | int | 0 | isp 0 SetExposureLvl(level, least, most): 0 = auto exposure. | (code) |
| ExposureParam.LeastTime | hex µs | 0x100 | min shutter for SetExposureLvl. Verify rejects (606) a set whose LeastTime is "0x00000000". | (code) |
| ExposureParam.MostTime | hex µs | 0x10000 | max shutter for SetExposureLvl. Same "0x00000000" check. R80 live: 0x186A0 (100 ms). | (code) |
| GainParam.Gain | int 0..100 | 50 | isp 10 SetGainLvl (max gain), clamped 0..100. | (code) |
| GainParam.AutoGain | 0/1 | 1 | sent with Gain in isp 10. | (code) |
| IRCUTMode | 0/1 | 0 | isp 0xc SetIrcutMode: 0 = filter follows the light sensor/day-night machine, 1 = filter switched from image/exposure thresholds. | (code) |
| IrcutSwap | 0/1 | 0 | isp 0x14 SetIcrSwap: XORed with Isp.json IrCutSwap, inverts the IR-cut filter drive. Set at boot from IRCutReverseFlag files. | (code) |
| InfraredSwap | 0/1 | 0 | isp 0x21 SetInfraredSwap: inverts the photoresistor reading (day/night input), not the LED drive. X2C live: 1. | (code) |
| PictureFlip | hex bool | 0x0 | isp 0x12 SetFlip. Inverted when /var/tmp/pictureFlipFlag ability (199) is set; not sent if ability 0xf0. | (code) |
| PictureMirror | hex bool | 0x0 | isp 0x11 SetMirror. Same rules (ability 0xc6 / 0xef). | (code) |
| RejectFlicker | hex bool | 0x0 | isp 0x13 SetAntiFlicker (50/60 Hz flicker). | (code) |
| WhiteBalance | hex 0..2 | 0x0 | isp 3 SetScene; the wrapper drops values >2. | (code) |

Notes (all (code) unless marked):
- Verify 0xa3140 (X2C): body must be an array of 1 object; LeastTime/MostTime must not be "0x00000000"; with abilities
  0xef/0xf0 a change of PictureMirror/PictureFlip is rejected (606). Nothing else is range-checked: the wrappers clamp.
- Fix-up 0xa9114 runs on every set: ability 0x1e forces mirror/flip "0x0"; ability 0x58 + /mnt/custom/FixedConfig/Camera.cfg
  (without /mnt/mtd/NetFile/FlagChangeFixedConfig) keeps the stored Level, DayNightColor, IrcutSwap, PictureFlip,
  PictureMirror; **/mnt/mtd/Flags/KeepDayNightModeFlag keeps the stored DayNightColor**, so DayNightColor sets reply
  100 but change nothing. X2C has this flag, so its DayNightColor cannot be changed over DVRIP. (tested)
- Apply 0xa4390: if FishLensParam LensType≠0 and mirror/flip changed, rewrites FishLensParam CenterOffsetX/Y as
  ImageWidth−X / ImageHeight−Y. DayNightColor update is skipped with ability 0x75 (and at boot with 0x9b); with abilities
  0x19+0xbf it is always sent as 3.
- DVRIP special setter (X2C 0x1570dc, R80 0x16e1c4): with ability 0x12f, DayNightColor "0x00000004" is rewritten to
  "0x00000005". Abilities 0x3e+0x39: DayNightColor 3 turns Detect.MotionDetect and Detect.HumanDetection Enable on, any
  other value turns both **off**. Ability 0x59: values 1 or 5 turn both on if off. Abilities 0x7f+0x19: also rewrites
  Camera.WhiteLight.WorkMode (3→Intelligent, 4→Auto, 5→Close). Which of these abilities are set on each camera is not
  decoded here.
- Boot flag files (second registration, flag 1): /mnt/mtd/NetFile/{IRCutReverseFlag,MirrorOnFlag,FlipOnFlag} are moved
  to /mnt/mtd/Flags/; No*Flag removes the counterpart; init{IRCutReverse,MirrorOn,FlipOn,InfraredRecover,InfraredReverse}
  create them. Then IRCutReverseFlag/NoIRCutReverseFlag → IrcutSwap 1/0, FlipOnFlag/NoFlipOnFlag → PictureFlip,
  MirrorOnFlag/NoMirrorOnFlag → PictureMirror, InfraredReverseFlag/InfraredRecoverFlag → InfraredSwap 1/0.
  DoubleLightCameraFlag (+initDoubleLightCamera, ability 0x19) → DayNightColor 3 (with ability 0x111 only when it was 0);
  without the flag a stored 3 is reset to 0 at boot. /mnt/custom/KeepDayNightModeFlag is copied to /mnt/mtd/Flags/; if
  its content is exactly "0x........" it becomes the default DayNightColor.
- R80: ability 0x19 (SupportCameraWhiteLight) is set from the isp LED type (`camera_get_ledMode` >>4 = 1, 2 with
  DoubleLightCameraFlag, or 3); X2C does not have it. /mnt/mtd/Flags/SoftPhotosensitiveFlag sets abilities 0x3a and 0x34.

### Camera.ParamEx
Cameras: X2C, R80. Authority: IPCCamera. Shape: array per channel.
Code: X2C register FUN_000a6a64, apply 0xa4e48 (per field FUN_000a4650), verify 0xa2ff0; special setter 0x1535c0 /
".[0]" 0x1537d8. R80 special setter 0x16edc8. Verify only checks "array of 1 object" (else 606).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| BroadTrends.AutoGain | 0/1 | 0 | With Gain: isp 6 SetWdr(gain, auto) = wide dynamic range on/strength. | (code) |
| BroadTrends.Gain | int | 50 | WDR strength, sent with AutoGain. | (code) |
| ExposureTime | hex | 0x100 | No apply path found in FUN_000a4650. | (code) |
| Style | "typedefault","type1","type2" | "type1" | isp 9 SetImgStyle 0/1/2 (image tuning preset); other strings ignored. | (code) |
| Dis | int | 0 | Wrapper 0x2aa128 is an empty stub on X2C: no effect. | (code) |
| Ldc | 0/1 | exists(/mnt/mtd/Flags/DistortionCorrectFlag) | isp 0x4a `XM_MPI_CAM_SetLdcEnable` (lens distortion correction). | (code) |
| AeMeansure | int | 0 | Wrapper 0x2aa0ac is an empty stub on X2C: no effect. | (code) |
| LowLuxMode | int | 1 | No apply path found. R80 live 0. | (code) |
| PreventOverExpo | 0/1 (ability 0x35) | 0 | isp 0x1c SetAeStrategy → `camera_set_aeweight` (anti-overexposure metering). Special setter with abilities 0x47+0x35: when on, also enables Detect.MotionDetect / HumanDetection if off. | (code) |
| SoftPhotosensitivecontrol | int (ability 0x3a) | 0 | Wrapper 0x2aa858 is an empty stub on X2C (also a stub on R80). | (code) |
| AutomaticAdjustment | int 0..255 (ability 0x3a) | 3 | isp 0x1f SetDncThrSoftIR: day/night threshold for the soft (image-based) switch. | (code) |
| CorridorMode | 0/1 (ability 0x5e) | 0 | FUN_00018628 returns −1 (unsupported); with ability 0xd4 it also rotates the Camera.ExposureArea rectangle (x → 0x2000−x). | (code) |
| LightRestrainLevel | int | (not in defaults) | Present in live JSON (X2C 0); no reader found in X2C Sofia. | (code) |

### Camera.WhiteLight
Cameras: X2C, R80 (registered on both). Authority: IPCCamera. Shape: object.
Code: X2C init FUN_000a6110, apply 0xa3414 (only if ability 0x19, which X2C lacks); special setter 0x1578c8. R80 apply
0x94c4c, special setter 0x172244.
White-light LED behaviour. isp uses the LED mode only when DayNightColor is 3 or 5. (code)

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| WorkMode | "Auto","KeepOpen","Timing","Intelligent","Close","Atmosphere","Glint" | "Intelligent" (abilities 0x21/0x2c/0x6b), else "Close" (0x6e), else "Auto" | ledMode Auto (0x10,0), KeepOpen (0x11,1), Close/unknown (0x11,0), Timing = 10 s timer switching on WorkPeriod, Intelligent (0x12,0) = light on motion, Atmosphere/Glint (ability 0x28) (0x31,1)/(0x41,1). Special setter (abilities 0x7f+0x19) also sets DayNightColor: Intelligent→3, Auto→4, Close→5. With ability 0x12f a non-Close mode may be forced to Close. | (code) |
| Brightness | int 0..100 | 50 | Sent only with ability 0x6d (FUN_000180d4); a stub on R80. | (code) |
| WorkPeriod.Enable | 0/1 | 1 | Used by Timing. | (code) |
| WorkPeriod.SHour/SMinute/EHour/EMinute | int | 18:00–06:00 | Timing window. | (code) |
| MoveTrigLight.Level | int | 3 | Sent with abilities 0x21/0x2c (not 0x47); stub on R80. Special setter (ability 0x47) copies a change into Detect.HumanDetection Sensitivity. | (code) |
| MoveTrigLight.Duration | int s | 60 | Light-on time after motion (×1000 ms), used in Intelligent mode. | (code) |

DVRIP OPWhiteLightControl does the same as WorkMode without saving. "OneKeyOpenWL" does not exist in Sofia. (code)

### Camera.ClearFog
Cameras: X2C, R80. Authority: IPCCamera. Shape: array per channel `{enable, level}`.
Code: X2C init FUN_000a55d4, apply 0xa2038.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| enable | bool | false | isp 0x20 SetDefog(level, enable): digital defog. | (code) |
| level | int | 50 | Defog strength. Live X2C true/61, R80 false/100. | (code) |

### Camera.DistortionCorrect
Cameras: X2C, R80. Authority: none special. Shape: object `{Version, Lenstype}`, defaults 0/0.
Code: X2C apply 0xa30a8. Lenstype≠0 sends a lens-type command to the capture object (vtable +0x44, cmd 5); only with
ability from FUN_00017e54. 0 does nothing. (code)

### Camera.FishLensParam
Cameras: X2C, R80. Authority: IPCCamera. Shape: array of 1.
Code: X2C init FUN_000a5660, apply 0xa20c0 (timer 0xa2eb4 with ability 0x20).
Fisheye lens geometry. LensType 0 (default) turns fisheye processing off (capture cmd 4 = 0) and zeroes FishViCut offsets;
any other value sends Version, LensType, CenterOffsetX/Y, Radius, ImageWidth/Height, ViewMode, ViewAngle to the capture
object. Defaults: Version 0, LensType 0, CenterOffsetX 500, CenterOffsetY 360, Radius 300, ImageWidth 1280,
ImageHeight 720, ViewAngle 0, ViewMode 0, Zoom 100, PCMac "000000000000". Camera.Param mirror/flip rewrites the centre
offsets. These cameras are not fisheye (Camera ability IsFishLens 0). (code)

### Camera1
Cameras: X2C, R80. Shape: object `{Count 8, ElecLevel 2, Luminance 0, Speeds[8] 0, Status 0, Version ""}`.
Registered by FUN_000a6a64 (X2C) / FUN_000976b4 (R80); no reader or apply callback in either Sofia: storing it has no
effect. The DVRIP Camera ability returns similar fields from a different source. (code)

### WdrConfig
Cameras: X2C, R80. Shape: `{"Enable": 1}` (default and live on both).
Code: registered (FUN_0008c1f8), read once into the encoder object at +0x11b0 (FUN_0009fe58); no further reader, and
its apply callback (0x89c30) only maintains an internal map, sending nothing to the isp. **Stored only, no effect
found.** The actual wide-dynamic-range control is `Camera.ParamEx.BroadTrends` (ParamEx apply FUN_000a4650 → isp
FUN_002a9c60). (code, tested)

### AVEnc.VideoColor
Cameras: X2C, R80. Authority: VideoConfig. Shape: array per channel, each an array of 2 profiles
`{Enable, TimeSection, VideoColorParam{Brightness, Contrast, Saturation, Hue, Gain, Whitebalance, Acutance}}`.
Code: X2C register FUN_00081e70, verify 0x81748, fix-up 0x82dd4, profile scheduler FUN_00082194 (called from FUN_00082958).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | 0/1 | 1 / 0 | Second profile is used only when enabled. | (code) |
| TimeSection | "D hh:mm:ss-hh:mm:ss" | "0 00:00:00-00:00:00" | FUN_00082194 picks the profile whose window holds the current time. Verify: the enabled windows must join end to start and cover 24 h, else 606. | (code) |
| Brightness, Contrast, Saturation, Hue | int 1..100 | 50 | Sent to the capture object of the channel. **0 is rejected (606)** by the verify. | (code) |
| Gain | int | 0 | Sent with the colour set. | (code) |
| Whitebalance | int | 128 | Sent with the colour set. | (code) |
| Acutance | int (two bytes) | 3848 (0x0F08) | Sharpness; FixedConfig AVEnc.cfg may override it. | (code) |

With ability 0x58 and /mnt/custom/FixedConfig/AVEnc.cfg (no /mnt/mtd/NetFile/FlagChangeFixedConfig /
FlagNoUseFixedConfig), the fix-up keeps the fixed Acutance/Brightness/... values. Live X2C Brightness 21, Saturation 46;
R80 Saturation 61. (code)

### Unsupported or absent configs

| Name | registered? (X2C/R80) | why not answered | what the code shows |
|---|---|---|---|
| Camera.ExposureArea | X2C only, if ability 0xd4 / no | X2C replies 607 (ability off) | Defaults ExposureEnable 0, ExposureAiType 0x8, ExposureCmd 0x30, ExposureAlarmFlag 1, ExposureTargetNum 1, ExposureAreaRect 0,0,8191,8191; apply 0xa5534, verify 0xa304c: metering window, rotated by CorridorMode. (code) |
| Camera.stabParam | X2C only, conditional / no | X2C 607 | Registered in FUN_000812a0 only with ability 0x97 or 0x75, not 0xdd/0x113 and no /mnt/mtd/Config/LpVSENV: stabMask 15, stabMask_doublecam 1 (low-power cameras). (code) |
| Camera.FishViCut | X2C if ability 0x1e / no | 607 on both | ImgWidth/ImgHeight/Xoffset/Yoffset 0; crop for fisheye; ImgWidth>300 makes FishLensParam use the capture size. (code) |
| Camera.ClippingParam | read only, never registered | 607 on X2C | FUN_000161cc (ability 0x31) reads IsClipping/StartX/StartY to set a crop origin. (code) |
| Camera.MotorCtrl | no / no | 607 | No code reference in either Sofia. (code) |
| Camera.FishEye | no / no | 607 | No code reference in either Sofia. (code) |
| AVEnc.VideoColorCustom | no / no | — | No code reference in either Sofia. (code) |


## 4. Encoding, OSD, audio, recording, storage (AVEnc.*, Simplify.Encode, fVideo.*, ChannelTitle, Record, Storage.*)

Common facts for this section:
- Resolution names (table 0x37f224 / 0x3002e8, index = enum): D1 0, HD1 1, BCIF 2, CIF 3, QCIF 4, VGA 5, QVGA 6,
  SVCD 7, QQVGA 8, ND1 9, 650TVL 10, 720P 11, 1_3M 12, UXGA 13, 1080P 14, WUXGA 15, 2_5M 16, 3M 17, 5M 18, 1080N 19,
  4M 20, 6M 21, 8M 22, 12M 23, 4K 24, 720N 25, WSVGA 26. Capability masks use bit = enum (code).
- Compression names (0x37f304): MPEG4 0, MJPG 5, H.264 7, H.265 8. BitRateControl: CBR 0, VBR 1 (code).
- What each camera accepts (EncodeCapability, tested): X2C CompressionMask 0x100 = H.265 only, main ResolutionMask
  0x800 = 720P only, extra 0x9 = D1/CIF, MaxBitrate 131072. R80 CompressionMask 0x80 = H.264 only, main 0x800 = 720P,
  extra 0x29 = D1/CIF/VGA, MaxBitrate 49152. The X2C value comes from its 720 add-on mode, not the stock firmware.
- Set results: verify failure → 606; apply sets flag 2 → 603 (needs reboot); 0x40 → 609 (code, FUN_0014de74).
  A 603 from DVRIP-Web login does not reboot by itself; NVR/Mobile/XmEye/Xm030/DSS logins get an automatic reboot
  10 s later (code, 1040 handler).
- Positions (RelativePos) are in 0..8191 units of the picture (×width or ×height, >> 13) (code, 0x9d44c, 0x9f334).

### AVEnc.Encode
Cameras: both. Authority: EncodeConfig. Shape: array[1] per channel {MainFormat[3], ExtraFormat[3], SnapFormat[3]}.
Code: X2C register FUN_0008c1f8 (2nd registration 0x95210), apply 0x9f858 → FUN_0009da54, verify FUN_00097df4;
R80 register 0x81e84.
The encoder settings of every stream. Only MainFormat[0] (main stream), ExtraFormat[0] (sub stream) and
SnapFormat[0] (JPEG snapshots) feed the encoder; elements [1] and [2] are templates (code: FUN_00091348 diffs
only [0]). Each element is {AudioEnable, Audio{...}, VideoEnable, Video{...}}.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| MainFormat[0].VideoEnable | bool | true (false for [1],[2]) | Must be true, else 606. Bit 0 of the stream flags | code |
| *.AudioEnable | bool | Main true, Extra/Snap false. X2C live true / R80 false | Bit 1 of the stream flags: audio muxed into this stream | code, tested |
| *.Audio.BitRate, MaxVolume, SampleRate | int | 10, 10, 10 (Snap BitRate 512) | Stored only, no reader in the encode path found (MaxVolume has no reader at all). X2C live {10,10,10}, R80 {0,0,0} | code |
| *.Video.Compression | "H.264", "H.265" (also MPEG4, MJPG in the table) | "H.264" | Must be in CompressionMask (else 606). HAL: H.264 → payload 96, anything else → H.265. X2C live H.265, R80 H.264 | code, tested |
| *.Video.Resolution | name from the list above | Main "1080P", Extra "WSVGA", Snap "1080P" | Main must be in the main mask (else 606). A new resolution re-inits the stream; refused (-1) by the HAL if not in its mask → 603. Both live: Main 720P, Extra D1 | code, tested |
| *.Video.BitRateControl | "CBR", "VBR" | Main/Extra CBR, Snap VBR. Both live VBR | CBR: target = BitRate, clamped 200..8192 kbps. VBR: max QP from Quality (below), min QP 10 (H.264) / 30 (H.265) | code |
| *.Video.BitRate | int kbps ≥ 1 | Main 5120, Extra 1024, Snap 512 | CBR target / VBR cap. Capped to 2048 main / 896 extra when the flag at 0x3ad1e8 is set. In smart-encode mode replaced by table × FPS/25. X2C live 4048/570, R80 4000/329 | code, tested |
| *.Video.FPS | int ≥ 1 (Snap: negative allowed) | 25 (30 when NTSC). 2nd registration: Main 15, Extra 20 in one branch. Snap −180 | Clamped to the sensor max by the HAL. Snap: 1..199 → 1 picture/s; negative N → one picture every \|N\| s. Both live 25 | code, tested |
| *.Video.GOP | int ≥ 1 (seconds) | 2 | I-frame interval = GOP × FPS frames. If GOP ≥ FPS it is taken as frames and converted to seconds (HasFunc 0x94). GOP 0 → 1. Smart-encode forces 10 s. X2C live main 1, extra 2; R80 main 12 (12 < FPS 25, so 12 s = 300 frames) | code, tested |
| *.Video.Quality | int 1..6 | Main 4, Extra 3, Snap 4 | Outside 1..6 → 606. VBR max QP: 1-2 → 51, 3-4 → 45, 5-6 → 40. Smart mode: picks bitrate 1536/1536/1536/2048/3072/4096 and smart level 2/2/2/1/0/0 (X2C HAL table 0x32a048) | code |
| *.Video.VirtualGOP | int | 5 if HasFunc(0x49) else 1 (Extra/Snap 1) | Only in smart-encode mode: VirtualGOP × FPS passed as a second encoder parameter. Both live main 5 | code |
| EncodeStaticParam (extra key) | array | — | Both live entries also carry EncodeStaticParam [{Level, Profile}]; ignored by this config's code (no reader under AVEnc.Encode) | tested |

Notes:
- Verify bug (code): for ExtraFormat the Audio/VideoEnable check reads from the Video sub-object, so it never fires.
- Apply (code): FUN_00091348 sets bit 0 main, bits 1-3 extra, bit 4 snap for changed streams; FUN_0009d8cc applies
  each via FUN_000854d4 → HAL CaptureSetFormat (X2C FUN_00212578). Same-resolution changes apply live without restart.
  HAL error → flag 2 → 603. At startup the same failure logs "Change Resolution" and reboots.
- R80 only: AVEnc.Encode(.[0]) has a special DVRIP handler when HasFunc(0x46) (FUN_00159050), and
  WanMonitorEncode rewrites FPS/BitRate at runtime (see below) (code).
- Recording restarts when AVEnc.Encode changes (CRecordManager attaches to it, 0xbb0b0) (code).

### Simplify.Encode
Cameras: X2C (tested); R80 not read. Authority: EncodeConfig. Shape: array per channel {MainFormat, ExtraFormat}.
Code: virtual, built inside CConfigManager get 0x236c4 / set 0x245c4; not registered.
A short view of AVEnc.Encode. GET returns MainFormat[0] and ExtraFormat[0] (AudioEnable, VideoEnable, Video).
SET merges the given MainFormat into AVEnc.Encode MainFormat[0], [1] and [2] (same for ExtraFormat) with
FUN_00022904 and then sets AVEnc.Encode, so all verify/apply/603 rules above apply (code). `Simplify.Encode.[ff]`
(all channels) is handled the same way.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| MainFormat.{AudioEnable,VideoEnable,Video.*} | as AVEnc.Encode | from AVEnc.Encode | Written to all 3 MainFormat elements | code, tested (GET) |
| ExtraFormat.{...} | as AVEnc.Encode | from AVEnc.Encode | Written to all 3 ExtraFormat elements | code, tested (GET) |

### AVEnc.EncodeEx
Cameras: both. Authority: none found. Shape: array[1] {Dst3irdFmt, Dst4rthFmt} (same element shape as Encode).
Code: X2C register FUN_0008c1f8.
Formats for a 3rd and 4th stream. Neither camera has those streams.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Dst3irdFmt.Video | D1, 15 fps, VBR, H.264, BitRate 512, Quality 4 | same | Both live = default. No apply callback found | code, tested |
| Dst4rthFmt.Video | QVGA, 1 fps, VBR, H.264, BitRate 512, Quality 4 | same | Same | code, tested |

### AVEnc.EncodeStaticParam
Cameras: both. Authority: EncodeConfig. Shape: array[1] {Level, Profile, IsTrans}.
Code: apply 0x8a080 → HAL CaptureSetEncodeStaticParam (X2C 0x213aac, R80 0x2e786c, same code); startup fix in
FUN_0009fe58.
Chooses the H.264 profile by writing /mnt/mtd/Config/profile, read once by COMM_VENC_Start (FUN_0021001c).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Level | int: 40, 41, 51, other | 41 | Channel 0 only. 40 → file "2"; 51 → "0"; anything else → "1". Missing/out-of-range file → 0 at start (else 1). Any change returns 1 → **603, reboot needed**. X2C live 41, R80 40 | code, tested |
| Profile | int | 2 | Ignored by the HAL. Only used by the startup fix below. X2C live 2, R80 3 | code, tested |
| IsTrans | bool | false | Startup: if false and Profile 3 + Level 40, rewrite to Profile 2 + Level 41; then set true and save. Both live true | code, tested |

R80 live {Profile 3, Level 40, IsTrans true} means the startup fix ran before with other values, or the value was
set later; the file value it writes is "2" (code).

### AVEnc.SmartH264 / AVEnc.SmartH264V2
Cameras: both (live 100). Authority: EncodeConfig. Shape: SmartH264 array[ch] {SmartH264 bool};
SmartH264V2 array[ch] {Smart264V2[n]{SmartH264}, Smart264PlusV2[n]{SmartH264Plus}} (index 0 main, 1 extra).
Code: apply 0x9db3c (V1), 0x9dc6c (V2), attached by startCapture FUN_0009de78 only with HasFunc(0x33) (V2) or
HasFunc(0x16) (V1). Migration V1↔V2 in FUN_00094be4.
"Smart encode": a fixed long GOP and a quality-based bitrate.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| SmartH264 (V1) | bool | false | HAL CaptureStartH264PlusV2(stream 0 and 1) sets smart mode (+0xcb4) when the HAL feature bit (0x4130b8+0x7c & 2) is set, then re-applies AVEnc.Encode (may give 603) | code |
| Smart264V2[i].SmartH264 | bool | false | Same, per stream i (0 main, 1 extra). Forced true when SmartH264Plus is non-zero | code |
| Smart264PlusV2[i].SmartH264Plus | int | 0 | HAL CaptureStartH264PlusPlusV2 stores it (+0xcc4); no other reader found in the X2C HAL | code |

Smart mode effect (X2C HAL, code): bitrate = [1536,1536,1536,2048,3072,4096][Quality−1] × FPS/25 (200..8192),
GOP = 10 s, VirtualGOP passed on. A change found at startup (flag 2) logs "onConfigH264Plus(V2), reboot!" and reboots.
X2C vs R80: the X2C sets neither HasFunc 0x16 nor 0x33, so the apply callbacks are never attached and the config is
stored only (code). R80 sets both and uses V2 (code). Live: X2C all false/0; R80 Smart264V2[0] = true,
Smart264PlusV2[0] = 1 (tested) → the R80 main stream runs in smart mode.

### AVEnc.DefinitionCfgTable
Cameras: both register it. Never read it (see below). Authority: none. Shape: array[27], one per resolution
{DefinitionType, FPS, GOP, ImgQuality, BitrateMap[6], Hide}.
Code: verify X2C FUN_00089e48, R80 FUN_0007fe9c; reader getRecommendedBitrate FUN_000a18b4 (CFG_GETDEFAULT only).
Recommended bitrates per resolution and quality. The firmware only ever uses the registration defaults.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| DefinitionType | int ≥ 0 | D1 1, 720P 2, 1080P 3, 3M/4M/5M 4 | Verify only | code |
| FPS | int 0..80 | D1 15, 720P 20, 1080P 20, CIF 15, QCIF 25 | Base FPS of BitrateMap | code |
| GOP | int 0..50 | 2 | Verify only | code |
| ImgQuality | int 0..5 | 2 | Verify only | code |
| BitrateMap[6] | kbps per Quality 1..6 | D1 512..2560; 720P 1024,1536,2048,2560,3072,4096; 1080P 1024..8192 | Recommended bitrate = BitrateMap[Q−1] × fps / FPS (FUN_000a18b4); used by WanMonitorEncode | code |
| Hide | int | 0 | No reader found | code |

Why reading it can hang Sofia (code, both firmwares): the first GET after boot runs the verify callbacks. The
verify loops over the resolution-name table with `add r6,1; b 0x89e5c` and no end check, so it reads past the
27 names (NULL at 0x3003c0) into garbage pointers and never ends or crashes Sofia. Do not read or write it.

### AVEnc.WanMonitorEncode
Cameras: present in **both** builds (X2C FUN_0008c1f8, R80 FUN_00081e84), registered only when feature flag 0x46 is
set — set on the R80 build, clear on the X2C build, so it answers on R80 and returns 607 on X2C (tested). Not an
R80-only feature; the difference is purely the build flag. Authority: none. Shape: array[1]
{MainFormat{Video{FPS,BitRate}}, ExtraFormat{...}}. Code: verify 0x89cdc; reader FUN_00089fcc (gated by HasFunc 0x46
or 0x49) via FUN_00095cdc/FUN_000967ec.
Lower stream settings while someone watches over the WAN/cloud.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| MainFormat.Video.FPS / BitRate | int > 0 | 6 / 5120 | On a monitor claim with TransType WAN or CLOUDSTORAGE (Action Start), AVEnc.Encode FPS/BitRate are lowered to these, bitrate from DefinitionCfgTable by quality, CFG_SET flag 0x300; restored on LAN / Stop | code |
| ExtraFormat.Video.FPS / BitRate | int > 0 | 10 / 1024 | Same for the sub stream | code |

Values ≤ 0 → 606 (code).

### AVEnc.SystemAbnormalRebootCnt
Cameras: both. Authority: none. Shape: array[1] {VideoInactiveCnt, NoBitCnt}. Code: watchdog FUN_0009981c.
Counters of watchdog reboots, so a broken sensor does not reboot forever.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| VideoInactiveCnt | int | 0 | No video for 30 s → reboot if < 3 and /mnt/mtd/Config/NoBitNoReboot.flag is absent; incremented and saved first | code |
| NoBitCnt | int | 0 | Zero bitrate: log at 10/30 s and every 600 s, dump /var/abnormalInfo at 100 s, reboot at 300 s if < 3 | code |

Both reset to 0 after 3600 s of normal running. Both live 0 (tested). Writing 3 to a counter disables that reboot
until the next reset (code).

### AVEnc.VideoWidget
Cameras: both. Authority: VideoConfig. Shape: array[1] {ChannelTitle{Name,SerialNo}, ChannelTitleAttribute{...},
TimeTitleAttribute{...}, Covers[8]{...}, CoversNum}.
Code: register FUN_0008c1f8, verify 0x89c60, apply 0x9d44c; title drawing FUN_0009ee6c. Special DVRIP handler FUN_00159050.
On-screen channel title, time title and privacy masks.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| ChannelTitle.Name | string < 64 bytes | firmware default (the extractor shows a wrong value) | Length ≥ 64 → 606. Change → redraws the title bitmap. /mnt/custom/Dot/0.dot or /mnt/mtd/Config/Dot/0.dot (dot-matrix title from the app) is used instead when present. Live: user text on both | code, tested |
| ChannelTitle.SerialNo | string | "20081125" | No reader found in the apply. Live (masked) | code |
| ChannelTitleAttribute / TimeTitleAttribute .EncodeBlend | bool | true | Draw into the encoded video. Change → redraw. R80 live title false (hidden), X2C true | code, tested |
| .PreviewBlend | bool | true | Local preview only; marks "changed", no effect on these cameras found | code |
| .FrontColor / .BackColor | "0xAARRGGBB" | "0xF0FFFFFF" / "0x40000000" | Text and background colors | code |
| .RelativePos [x,y,w,h] | 0..8191 | title [160,7552,255,24], time [7166,512,255,24] | Position (×size >> 13). R80 live time [6094,491,255,24] | code, tested |
| Covers[i].RelativePos, EncodeBlend | rect 0..8191, bool | [1024,1024,2048,2048], false | Privacy mask i drawn via FUN_00085690 (x,w rounded to 4 px). HAL error → 606 | code |
| Covers[i].PreviewBlend, FrontColor, BackColor | | false, colors | Compared for "changed" only | code |
| CoversNum | int | 0 | No reader found (the loop count is a capability value, not this) | code |

R80 live also has an extra key "coversNum" 0 (lower case), not read by code (tested, code). The 1042 ChannelTitle
GET builds its list from VideoWidget[ch].ChannelTitle.Name.

### AVEnc.VideoWidgetEx
Cameras: neither (X2C 607, R80 not registered). Code: register only with HasFunc(0xd6), apply 0x89c54.
TimeTitle {BlinkEnable false, WeekEnable false, WeekPos 0, DateType 0}. See the table at the end.

### VideoWaterMark
Cameras: both. Authority: none found. Shape: array[1] {Enable, String, Key}. Code: register FUN_0008c1f8.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | No apply callback found: stored only | code, tested |
| String | string | "CCTV_001" | Stored only | code, tested |
| Key | string | — | Live (masked). Stored only | tested |

### ChannelTitle
Cameras: both. Authority: ChannelTitle. Shape: array of strings (one per channel).
Code: special handler FUN_00159050 / getter FUN_00158748; no registration of its own.
A view of AVEnc.VideoWidget[ch].ChannelTitle.Name: GET builds the list from it, SET writes the names back into
VideoWidget (same 64-byte limit, same redraw) (code). Live: one user string on each camera (tested).

### fVideo.GUISet
Cameras: both. Authority: VideoConfig. Shape: object. Code: register FUN_00033fc8.
Local monitor (HDMI/CVBS GUI) settings of DVR firmware. These cameras have no local GUI; no reader outside the
registration found (code).

| Field | Type | Default | Live X2C / R80 | Sure |
|---|---|---|---|---|
| AlarmStateEnable, ChanStateBitRateEnable, ChanStateLckEnable, ChanStateMtdEnable, ChanStateVlsEnable, ChannelTitleEnable, Deflick, GPSInfo, RecordStateEnable, RemoteEnable, TimeTitleEnable | bool | true | true / true | code, tested |
| CarInfo, ChanStateRecEnable | bool | false | false / false | tested |
| WindowAlpha | int 0..255 | — | 175 / 177 | tested |

All: stored only, no reader found (code).

### fVideo.OSDInfo
Cameras: both. Authority: none. Shape: object {OSDInfo[ch]{Info[6], OSDInfoWidget{...}}, strEnc, Align}.
Code: apply 0x9fe1c → draw FUN_0009f334 (used instead of OSDInfoV2 unless HasFunc(0xd5)). DVRIP special handler.
Up to 6 lines of free text drawn on the video.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| OSDInfo[].Info[6] | strings | "" | Lines joined with newlines (trailing empty lines dropped) and drawn when EncodeBlend is true | code, tested |
| OSDInfo[].OSDInfoWidget.EncodeBlend | bool | false | false → clears the overlay | code, tested |
| .RelativePos [x,y,..] | 0..8191 | [6144,6144,8192,8192] | Top-left of the text block (only x,y used) | code, tested |
| .FrontColor / .BackColor | "0xAARRGGBB" | "0xF0FFFFFF" / "0x40000000" | Colors (not used when HasFunc(0x11d)) | code |
| .PreviewBlend | bool | false | No reader in the draw function | code |
| strEnc | "UTF-8", "GB2312" | "UTF-8" | GB2312 text is converted first | code |
| Align | int | 0 | Passed to the text drawer | code |

### fVideo.OsdLogo
Cameras: both. Authority: none. Shape: object. Code: apply 0x98178.
A JPEG logo from /mnt/custom/Dot/osd_logo.jpg drawn on the video.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | true (R80 live false) | true: draws the logo if the file exists (not on these cameras as far as known); false: removes it | code, tested |
| Left / Top | int 0..8191 | 80 / 80 | Position (× 352 / 288 >> 13: CIF grid) | code |
| FgTrans / BgTrans | int | 96 / 16 | Transparency passed to the overlay | code |

### fVideo.Volume / fVideo.VolumeIn
Cameras: both. Authority: none. Shape: array[1] {AudioMode, LeftVolume, RightVolume}. Code: register FUN_000ab2b0;
VolumeIn only with HasFunc(0xa0); both reset by FUN_002b6b34. Apply callbacks FUN_000ab1ac (Volume→XM_MPI_AO_SetVolume)
and FUN_000ab7a8 (VolumeIn→XM_MPI_AI_SetVolume). The HAL takes one gain, so only **LeftVolume** is used; RightVolume is
carried but ignored by the mono device. `AudioMode` is written to the default only and read by nothing (stored only).
Speaker (Volume) and microphone (VolumeIn) levels.

| Field | Type, values | Default | Live X2C / R80 | Sure |
|---|---|---|---|---|
| Volume.LeftVolume / RightVolume | int 0..100 | — | 39 / 100 | tested |
| VolumeIn.LeftVolume / RightVolume | int 0..100 | — | 50 / 50 | tested |
| AudioMode | "Single" | "Single" | Single / Single | tested |

What the audio code does with each level was not traced in this section.

### fVideo.InVolume
X2C: GET returns [null] (registered empty), R80: value present (tested). No reader traced in this section's scope.

### Record
Cameras: both. Authority: RecordConfig. Shape: array[1] {RecordMode, PreRecord, PacketLength, Redundancy,
Mask[7][6], TimeSection[7][6]}. Code: register FUN_000bc318, record manager 0xbb0b0 / 0xbb9f0 / 0xbbf08.
Recording to local storage. Neither camera records here: the X2C SD card cannot be used (Sofia formats the whole
card, see the add-on notes) and the R80 has none in use.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| RecordMode | "ConfigRecord", "ManualRecord", "ClosedRecord" | "ConfigRecord" | Config = follow TimeSection/Mask; Manual = always; Closed = off. X2C live Closed, R80 live Config | code, tested |
| PreRecord | int s | 5 | Seconds kept before an event (FUN_000b7f44) | code |
| PacketLength | int min > 0 | 60 (both live 5) | File length; ≤ 0 → assert in Record.cpp (Sofia crash) | code, tested |
| Redundancy | bool | false | Second copy; read by the manager | code |
| Mask[day][slot] | "0x..." bits: 1 regular, 2 motion, 4 alarm | "0x00000000" (live 0x7 slot 0) | What triggers recording in that slot | code, tested |
| TimeSection[day][slot] | "E HH:MM:SS-HH:MM:SS" | "0 00:00:00-24:00:00" | 7 days × 6 slots; E 1 = slot on | code, tested |

A change restarts the record manager (it attaches to Record, AVEnc.Encode, General.General, ExtRecord) (code).

### ExtRecord
Cameras: neither answers (X2C 607, R80 not registered). Same shape and defaults as Record (code). Attached only when
the extra-stream recording flag (+0x6d) is set.

### Storage.RecordStream
Cameras: X2C only (R80 not registered). Shape: object {MainStream, ExtStream}. Registered with HasFunc(0x112) or (0x110).
Which streams the recorder writes. Defaults MainStream 0, ExtStream 1; X2C live {MainStream 0, ExtStream 1}
(code, tested): records the sub stream.

### Storage.Snapshot
Cameras: both. Authority: RecordConfig. Shape: array[1] {SnapMode, PreSnap, Redundancy, Mask, TimeSection}.
Code: register FUN_000bf614; users 0xbf43c, 0xbfa6c, 0xbfd48.
Same scheme as Record for JPEG snapshots to storage: SnapMode "ConfigSnap" (default and live), PreSnap 1,
Redundancy false, Mask/TimeSection as in Record (code, tested).

### Storage.StorageNotExist / StorageFailure / StorageLowSpace
Cameras: both. Authority: AlarmConfig. Shape: object {Enable, EventHandler{...}} (+ LowerLimit on LowSpace).
Code: LowSpace register FUN_00080360.
Storage alarms. EventHandler is the common alarm action block (AlarmOut*, Beep, FTP, Log, Mail, Message, MsgtoNet,
PtzLink[16], Record*, Snap*, ShowInfo, TimeSection, EventLatch); described in the alarm section.

| Field | Default | Live X2C / R80 | Sure |
|---|---|---|---|
| StorageNotExist.Enable | false | false / false | tested |
| StorageFailure.Enable | — | true / true | tested |
| StorageLowSpace.Enable / LowerLimit (%) | false / 5 | false / (same) | code, tested |

LowerLimit has no reader outside the registration (code).

### Storage.StoragePosition
Cameras: both. Shape: object {SATA, USB, SD, DVD}. Code: register FUN_0008052c.
Defaults SATA true, others false; both live the same (tested). No reader outside the registration: stored only (code).

### Not supported on either camera

| Name | registered? (X2C/R80) | why not answered | what the code shows |
|---|---|---|---|
| AVEnc.MultiLens | gated / no | HasFunc 0xc3/0xc4/0xcc/0xcd | Dual-lens zoom: SensorMain/Extra/FL, OffsetX 10, OffsetY 0, Times, ScaleStream, StreamSync, motorSpeedX 50, motorSpeedY 20, MaxTimes; apply 0x9bf44, log /mnt/mtd/Log/MultiLensSet |
| AVEnc.MultiLensJoin | gated / no | HasFunc 0xe3 | apply 0x8bdc4 |
| Storage.MultiLensSplicing | gated / no | HasFunc 0x110 | Enable true |
| AVEnc.A3Encode | 607 / no | not registered at runtime | — |
| AVEnc.QucikRecord | gated / no | HasFunc 0x10c | TotolFrame 12 |
| AVEnc.VideoWidgetEx | gated / no | HasFunc 0xd6 | see above |
| ExtRecord | gated / no | extra-stream record flag | same as Record |
| fVideo.OSDInfoV2 | gated / no | HasFunc 0xd5 | apply 0x97944 |
| fVideo.AudioSupportType | gated / gated | HasFunc 0x7d | apply 0x97180 |
| AVEnc.WaterMark, AVEnc.CombineEncode*, AVEnc.VideoColorCustom | no / no | not registered in either firmware | — |
| Other fVideo.* names | no / no | 607 | — |

R80 check (tested 2026-12-13): `Simplify.Encode` answers on the 2022 firmware too: main 720P H.264 VBR Quality 3, 25 fps, GOP 12, 4000 kbps; extra D1 H.264 VBR 25 fps, GOP 2, 329 kbps; audio on.


## 5. Detection and alarms (Detect.*, Alarm.*, Ability.*, Consumer.*, Dev.*, XMFactoryTest.DetectTrack)

How an alarm flows (X2C addresses; R80 has the same structure at other addresses). A detector (motion/blind/loss in the
isp, the human detector, PIR, network watchdogs) raises a start/stop event. The CAlarm module (start FUN_000dc4dc,
handler FUN_000d854c for motion) applies the detector's own config, then hands the event to the event center
FUN_00029d40, which gates it with the EventHandler's TimeSection and Dejitter and dispatches it to listener modules
(recording, snapshots, cloud push, cloud storage, alarm out, voice). The listeners read their own EventHandler flags.
All configs below need the AlarmConfig authority to set. A set that fails a verify callback gets Ret 606. (code)

### Shared formats

#### EventHandler (every Detect.* / Alarm.* that raises events)
Builders: generic FUN_0007f9a4, NetAbort default; MotionDetect default FUN_000debb8, rewritten by FUN_000d7564. Readers named
per field. Default = generic builder; MotionDetect differs where noted.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| TimeSection | 7 days × 6 strings `"E HH:MM:SS-HH:MM:SS"`, E 1/0 | day[*][0] "1 00:00:00-24:00:00", rest "0 …" | Event center: a start event is dispatched only if now is inside an enabled section; FUN_00029abc re-checks periodically and starts/stops running events when the schedule edge passes. | (code) |
| Dejitter | int s | 0 (MotionDetect/Blind/Loss 1) | Event center: delays the stop of an event by this many seconds; a new start inside the delay keeps the event running. | (code) |
| EventLatch | int s | 1 (live 2 on detectors) | Motion handler FUN_000d854c: a new start fires only after EventLatch×1000 ms since the last one. | (code) |
| LogEnable | bool | true | Event center writes "EventStart"/"EventStop"/"EventConfig" log entries. | (code) |
| RecordEnable | bool | false (Motion true) | Recording listener FUN_000b83c0 starts alarm recording on the channels in RecordMask. | (code) |
| RecordMask | hex channel mask | 0x0 (Motion 0x1) | Channel bits for RecordEnable. | (code) |
| RecordLatch | int s, 3..86399 | 10 | Seconds the channel keeps recording/snapshotting after an event. Read by the alarm centre (FUN_000dab1c/FUN_000ddc50; R80 FUN_000c80a8/FUN_000c8870) and applied per channel via FUN_000e52a0. Cloud storage (FUN_001b92bc) uses it as clip length, min 15 s (3 s with HasFunc 0xf7). Verify rejects values outside 3..86399 (606). | (code) |
| SnapEnable | bool | false (Motion true) | Snapshot listener FUN_000bfd48 takes a snapshot on channels in SnapShotMask; skipped when Storage.Snapshot SnapMode = "ClosedSnap". | (code) |
| SnapShotMask | hex | 0x0 (Motion 0x1) | Channel bits for SnapEnable. | (code) |
| MailEnable / FTPEnable | bool | false | Snapshot listener sends the snapshot by mail / FTP. | (code) |
| MessageEnable | bool | false (Motion true) | Cloud push listener CCloudAlarmCli FUN_001a26d8 pushes the alarm to the cloud (app notification). After an auth-code failure it stops for 5 min. | (code) |
| VoiceEnable | bool | false | Detect action FUN_000de3b8 plays a voice prompt through the speaker when the audio is not busy. | (code) |
| VoiceType | int, codes from Ability.VoiceTipType | 24 (Motion), 520 (others, live) | The prompt to play. Used only for HumanDetect (flag 0x4b), MotionDetect (0x7b or 0x4b), LocalAlarm (0x8f); every other event plays 24. Callback 0xd7f54 plays it up to 99 times via FUN_00216308. | (code) |
| VoiceTipInterval | int s, 0..3599 | 0 | ≥1: repeat the prompt every interval while the alarm lasts. 0: play once, or at most once per NetWork.PMS PushInterval when PMS is enabled. MotionDetect verify rejects >3599 (606). | (code) |
| AlarmOutEnable / AlarmOutMask / AlarmOutLatch | bool / hex / int s | false / 0x0 / 10 | Detect action drives the alarm-out relays in the mask for Latch s after the event. Turning it off in MotionDetect releases the bits. No alarm-out slots on either camera (X2C Alarm.AlarmOut = [null]). | (code) |
| BeepEnable | bool | false | Plays sound code 0x11; needs HasFunc(0x2b). | (code) |
| PtzEnable / PtzLink | bool / 64×[type,n] "None"/"Preset"/"Tour"/"Pattern" | false / "None",0 | No reader except the default builders, on both binaries. Setting it does nothing. | (code) |
| TourEnable/TourMask, MatrixEnable/MatrixMask, ShowInfo/ShowInfoMask, MsgtoNetEnable, TipEnable, ShortMsgEnable, MMSEnable, MultimediaMsgEnable, AlarmInfo | bool / hex / string | false / 0x0 / "" (TipEnable true) | No reader except the default builders, on both binaries. | (code) |

#### Region (MotionDetect, BlindDetect, Alarm.RemoteSnap)
Array of hex strings, one per grid row; each bit is one grid cell (1 = watched). The grid size comes from the MotionArea
ability: GridRow 7 on both cameras. MotionDetect apply sends GridRow rows to the isp (FUN_000e52a0 → FUN_002ab098 →
isp message {0x31, 4, 0x16}). Extra rows are kept but not sent. Live: X2C 32 rows all 0xFFFFFFFF; R80 7 rows 0xFFFFFFFF, rest 0;
RemoteSnap 18 rows. (code)/(tested). The grid is passed verbatim to the proprietary VDA motion-detection library,
which is not present in Sofia or the isp binary, so the **bit→screen-column mapping cannot be determined read-only**;
settling it needs the VDA engine image or a controlled on-camera test (set a partial region, observe which screen
area triggers). Bits are tested LSB-first in the parts that are in Sofia. (code; column mapping unverified)

#### PedRule (HumanDetection, 4 entries; CarShapeDetection same shape)
Parsed by X2C FUN_000da61c (CAlarm) and FUN_0025398c (SmartAppTD), R80 FUN_000c7bbc. Coordinates 0..8191 over the frame. (code)

| Field | Values | What it does | Sure |
|---|---|---|---|
| Enable | bool | Rule active. | (code) |
| RuleType | 0 line, 1 region | Picks RuleLine or RuleRegion. | (code) |
| RuleLine.Pts.StartX/StartY/StopX/StopY | 0..8191 | Tripwire. | (code) |
| RuleLine.AlarmDirect | int (default 2) | Crossing direction; allowed set in Ability.HumanRuleLimit.dwLineDirect. | (code) |
| RuleRegion.PtsNum, RuleRegion.Pts[].X/Y | ≤ 8 points | Polygon; default 4 points (100,100)(8191,100)(8191,8191)(100,8191). | (code) |
| RuleRegion.AlarmDirect | int (default 2) | Enter/leave/inside; allowed set in dwAreaDirect. | (code) |
| SensorIndex | 0 | R80 only (live). No string reader found. | (tested) |

#### RuleConfig (Detect.Analyze)
Points, StartPt/EndPt, OSCRule.StolenRule {SceneType 1, CameraType 1, OscPara {SizeMin 0, SizeMax 90, TimeMin 2}, SpclRgs}.
Default builder only; the config is 607 on both cameras. (code)

### Detect.MotionDetect
Cameras: both. Authority: AlarmConfig. Shape: array, one per channel.
Code: X2C apply/verify FUN_000ddc50, event FUN_000d854c, defaults FUN_000debb8 + FUN_000d7564, +0x34 listener 0xd7fbc.
The isp motion detector; also the master switch for human detection (see HumanDetection).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | true (after FUN_000d7564) | false: sends a stop event and stops the detector. Also gates HumanDetection. | (code) |
| Level | int 1..6 | 3 | Table 0x37f8b0, Level 1..6 → isp threshold [15,12,9,5,2,0] and sensitivity [2,14,26,38,50,62]: higher Level = more sensitive. On R80 the human detector also takes its sensitivity from it, (Level−1)/2. | (code) |
| Region | see Region | 32×0xffffffff | Grid sent to the isp. | (code) |
| EventHandler | see EventHandler | Record/Snap/Message true, masks 0x1 | | (code) |
| AlarmType, PIRCheckTime, PirSensitive, PirTimeSection {One/Two {Enable, StartTime, EndTime, WeekMask}} | int / struct | 0 / Enable false, WeekMask 0 | PIR fields (battery cameras). Readers are gated by HasFunc(0xbd), which neither camera has. | (code) |

Live: both Enable true, Level 3. X2C EventHandler Record/Snap/Message true, LogEnable false; R80 all three false, LogEnable true. (tested)

### Detect.BlindDetect / Detect.LossDetect
Cameras: both. Authority: AlarmConfig. Shape: array.
Code: X2C apply BlindDetect 0xd7064, LossDetect 0xd6f3c. Tamper (lens covered) and video loss events from the isp.
Fields: Enable (bool, false), Level (Blind only; isp tamper sensitivity), EventHandler (Dejitter 1). Live: both Enable false;
BlindDetect Level 1 on X2C, 4 on R80. LossDetect AlarmOutMask/MatrixMask are 32-digit hex on R80. (code)/(tested)

### Detect.HumanDetection
Cameras: both. Authority: AlarmConfig. Shape: array.
Code: X2C CAlarm apply FUN_000dd6e4, parser FUN_000da61c, detector CSmartAppTDImp530V200 (start FUN_00253dc4, params
FUN_0025398c, result FUN_00256794), DVRIP special setter FUN_00157fe8. R80 parser FUN_000c7bbc → Ped_Fdr_Create FUN_000189f4,
setter FUN_001728e0.
X2C and R80 run different human detectors: X2C the "TD" smart app (ability MotionHumanDection), R80 the ped_fdr library
(ability HumanPedDetection). On X2C the CAlarm backend call (FUN_000184dc) is an empty stub returning −1. (code)

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | Effective enable = HumanDetection.Enable AND MotionDetect.Enable. Off: "HumanDetect" stop event. Setting it true while DetectTrack.Enable is true turns DetectTrack off (setter, flags 0x36 and not 0xa2; this applies to R80; X2C has 0xa2). At CAlarm start the reverse: DetectTrack on forces HumanDetection off (same flags). | (code) |
| Sensitivity | int 0..2 | 1 | X2C: passed raw to the TD detector (param[8]). R80: not read by the detector (it uses MotionDetect.Level); only copied to Camera.WhiteLight MoveTrigLight.Level (0→1, 2→5, else 3) and back. | (code) |
| ObjectType | int (bits from HumanRuleLimit dwLowObjectType) | 0 | R80: "pedchoice" for Ped_Fdr_Create (person / vehicle choice). X2C: read only by the CAlarm parser whose backend is a stub, so no effect. | (code) |
| PedFdrAlg | int | 0 | No reader except the default builder, on both. The algorithm (ePedFdrAlg) is picked from feature flags (0x4e/0xce/0x3c/0x114) instead. | (code) |
| ShowTrack | bool | false | Draw boxes on detected people in the video. X2C TD param[1]; R80 parser param[2]. | (code) |
| ShowRule / iShowRule | bool | false | ShowRule: draw the PedRule lines/areas (parser field 0xb8). iShowRule: no reader. | (code) |
| PedRule[4] | see PedRule | rule 0 region, full frame | X2C TD and R80 ped_fdr both read all 4. | (code) |
| PushInterval | int ms | 3000 | Minimum ms between person-detection pushes while a person stays. X2C TD reads it; on R80 the person detector object (CIAFaceDetect, FUN_0034ddd8) reads it as "PushInterval=%d" and refreshes on config change. | (code) |
| FaceDetectArea {X1,Y1,X2,Y2}, FaceExpandFactor, FaceMaxWid, FaceMinWid, FaceShowTrack | ints 0..8190 | 0/0/8190/8190, 2000, 2560, 364, false | X2C only (live). FaceDetectArea goes to the TD detector; FaceMinWid read by FUN_000dbe10 (FaceDetect, 607). Others: default builder only. | (code) |

Live X2C: Enable true, Sensitivity 1, ObjectType 0, rule 0 region (100..8100). R80: Enable true, no Face* fields. (tested)

### Detect.CarShapeDetection
Cameras: R80 only (X2C 607). Authority: AlarmConfig. Shape: array.
Code: X2C apply 0xda9d4 gated by HasFunc(0xce); TD reads it with HasFunc(0xfc).
Fields: Enable false, Level 5, LoiterLatch 10 (default builder only), PedRule (same as above), EventHandler. R80 has it
registered and readable, but its ability CarShapeDetection is absent, so no detector runs it. (code)/(tested)

### Detect.DetectTrack
Cameras: both. Authority: none listed. Shape: object.
Code: X2C module FUN_000e5d8c (registered FUN_000e55e0), apply FUN_000e58c8 → FUN_000e57e4 → Track_SetParam FUN_0021b748
(src/track.c). R80 readers FUN_000d0c7c / FUN_000d0e6c.
Motion tracking: the PTZ follows a moving person.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | 0/1 | 0 | Starts/stops tracking. With HasFunc(0x130) also needs an internal ready flag. Mutually exclusive with HumanDetection (see there). | (code) |
| Sensitivity | int 0..2 | 2 | Table 0x3065b0 = [0,1,2]; values ≥3 become 2. Passed to the tracker. | (code) |
| ReturnTime | int s | 300 | Tracker thread FUN_0021996c: when tracking is on and ReturnTime ≠ 0, after ReturnTime s without movement the camera goes back to its home position (checked every 3 s). | (code) |

Live: X2C Enable 0, Sensitivity 2, ReturnTime 300; R80 Enable 0, Sensitivity 1, ReturnTime 60. (tested)

### Detect.DetectTrackDirection
Cameras: X2C only (not registered on R80). Shape: object. Code: verify 0xe5478, apply FUN_000e54c8, gated by HasFunc(0x118)
(ability SupportDetectTrackInvertDirection, absent on X2C).
Fields HorizontalInvert 0, VerticalInvert 0. The apply reads both and returns −1 without passing them on. (code)

### Alarm.NetAbort / Alarm.NetIPConflict
Cameras: both. Authority: AlarmConfig (NetAbort). Shape: object. Code: X2C apply 0xe708c / 0xe7104.
Network cable lost / IP conflict events. Enable (false) + EventHandler (generic, LogEnable true, EventLatch 1).
Live: Enable false on both. (code)/(tested)

### Alarm.NetAlarm
Cameras: R80 only (X2C 607). Shape: array. Enable false + EventHandler. Network alarm input (an alarm raised by a
client); the snapshot listener handles a "NetAlarm" event. (code)/(tested)

### Alarm.RemoteSnap
Cameras: both. Shape: array. Enable true, Level 3, Region 18×0xffffffff, EventHandler {LogEnable, MessageEnable,
MsgtoNetEnable, SnapEnable, SnapShotMask 0x1}. Live same on both. No apply reader found beyond the config builder. (tested)

### Alarm.AlarmOut
Cameras: R80 returns [{AlarmOutStatus "OPEN", AlarmOutType "AUTO"}]; X2C returns Ret 100 with [null] (no alarm-out slots).
Code: apply 0xdbcf4. No relay on either camera. (code)/(tested)

### Ability.HumanRuleLimit
Cameras: both. Read-only ability. Limits for the PedRule editor in the app. (tested)

| Field | X2C | R80 | Meaning | Sure |
|---|---|---|---|---|
| AreaNum / LineNum | 1 / 1 | 1 / 1 | Max regions / lines. | (tested) |
| SupportArea / SupportLine | true / true | true / true | Rule types allowed. | (tested) |
| ShowTrack / Sensitivity | true / false | same | Show the ShowTrack / Sensitivity controls. | (tested) |
| dwLowObjectType / dwHighObjectType | 0x1 / 0x0 | same | ObjectType bits allowed (person only). | (tested) |
| dwAreaLine / dwAreaDirect / dwLineDirect | 0xFC / 0x4 / 0x7 | same | Allowed rule types and AlarmDirect values (default dwLineDirect 0x4). | (tested) |

### Ability.VoiceTipType
Cameras: both. Read-only list of VoiceType codes: 24 Bell Alarm, 520..529 prompts, 550 custom. Same on both. (tested)

### Ability.PasswordRlueCheck
Cameras: both. Read-only. RlueCheckEnable false, MinLength 6, MaxLength 64, CaseSensitive true, TypeSupportMask
0xffffffff, TypeIncludeMask 0x0, KindIncludeNum 2, NotUserName false. Password policy hints for the app; with
RlueCheckEnable false no rule is enforced by the app. Same on both. (tested)

### Ability.TelnetDebugMode
Cameras: both. Open false on both. (tested)

### Consumer.CommDevCfg
Cameras: both. CheckX1Remote false, KeyAudioTip true. Same on both. (tested)

### XMFactoryTest.DetectTrack
Cameras: both. Shape: object. Code: X2C DVRIP special getter/setter FUN_00155a8c / FUN_0015618c, also FUN_00158748 /
FUN_00159050; R80 FUN_001711e4 / FUN_001718e4.
Factory calibration of the tracking motors.

| Field | Default | X2C live | R80 live | Sure |
|---|---|---|---|---|
| Enable | false | true | true | (tested) |
| MotorPreset.MaxDegreeX / MaxDegreeY | 350 / 125 | 359 / 90 | 350 / 90 | (tested) |
| TrackMotorLeft / TrackMotorUp | "left" / "up" | left / up | left / "down" | (tested) |
| TrackWidthSteps / TrackHeightSteps | 600 / 350 | 700 / 350 | 600 / 350 | (tested) |
| TrackDefaultDegreesY | 95 | 40 | 40 | (tested) |

How the tracker uses each value inside the motor code was not traced (unverified): only the readers above were found.
R80's TrackMotorUp "down" matches its upside-down tilt motor wiring only by name; not checked in code.

### Not supported or not answered

| Name | registered? (X2C/R80) | why not answered | what code shows |
|---|---|---|---|
| Alarm.LocalAlarm | yes/yes | 607 both | Enable false, SensorType "NO", EventHandler; apply 0xd71f8. No alarm input pins. |
| Alarm.PIR | yes/yes | 607 both | Enable true, Level 3, PIRCheckTime 5, PirTimeSection; gated by HasFunc(0xbd) (battery PIR cameras). |
| Alarm.CombineAlarm | yes/yes | 607 both | AlarmGrade 0; needs HasFunc(0x2a). |
| Alarm.RemoteCall | yes/yes | 607 both | RemoteCallEenble (sic); FUN_000c8b44 with HasFunc(100) raises "RemoteCallAlarm" (doorbell). |
| Alarm.Duration, IntellAlertAlarm, IPCAlarm, LoginFailed, PTZAlarmProtocol, Serial, SpeedAlarm | no/no | 607 (X2C read) | — |
| AlarmInfo | yes/no | 607 on X2C | LocalAlarm "Visitor_Alarm" default. |
| Detect.Analyze | yes/yes | 607 both | RuleConfig (above); apply 0xdaf1c needs HasFunc(0x61) VideoAnalyze. |
| Detect.FaceDetect | yes/yes | 607 both | 910/2560/8190/1000 sizes; apply 0xdc00c needs 0x3c without 0x47. |
| Detect.FaceRecognition | yes/yes | 607 both | FRThreshold 0; needs 0x4e. |
| Detect.ParkingLotDetect | yes/yes | 607 both | Enable true, AlarmEnable false, PicStoreEnable false, WorkMode 1, ShowRule false. |
| Detect.VolumeDetection | yes/yes | 607 both | Enable true, Sensitivity 50, Interval 2; needs HasFunc(0x52); apply 0xd7448 calls FUN_000185fc / FUN_0001860c(sensitivity). |
| Detect.AnalyzeLink, RspBehavior, RspDetect, WordDetect | no/no | 607 (X2C read) | — |
| Consumer.AddedAlarmDev | yes/yes | 607 both | — |
| Consumer.BleButtonList, BleManage, ConsSensorAlarm, DoorLock, DoorLockAuthManage, DoorLockMsgPushAuth, SwitchWifiMode | no/no | 607 (X2C read) | — |
| Dev.ElectCapacity, ElectRemind, LP4GLedParameter | no/no | 607 (X2C read) | Battery / 4G models. |
| Ability.DeviceDesc, DigitalHide, DigitalReal, EncodePower, GUIThemeList, PreHVRCapMode, RecordEnable, SerialNo, SupportVstd, VGAResolution | no/no | 607 (X2C read) | — |


## 6. Network, cloud and ONVIF (NetWork.*, Onvif.*, IPAdaptive.*, WIFINVR.*, Status.NatInfo, ...)

Scope: every `NetWork.*` name, `Onvif.*`, `IPAdaptive.*`, `Frequent.Wifi`, `WIFINVR.*`, `OEMcfg.Correspondent`,
`AppDowloadLink`, `Status.NatInfo`, legacy `NetPlat.*`. X2C = X2C-WR (2023 fw), R80 = R80X30-PQ
(2022 fw). Addresses are X2C unless marked R80. All addresses, MACs and credentials from live
reads are masked; LAN values are written as `<lan>`.

Common facts used below (code):
- All configs in this section need the **NetConfig** right, except `Status.NatInfo` (SysInfo) and
  `NetWork.TUTKIOTC` (Account).
- IP addresses are stored as strings `"0xAABBCCDD"`, little-endian: `0x0A01A8C0` = 192.168.1.10.
- Set results: flag 2 → Ret 603 (needs reboot), 0x20 → Ret 606 (rejected), 0x40 → 609, else 100.
  After Ret 603 the camera reboots itself after 10 s when the login type is DVRIP-NVR / Mobile / XmEye / Xm030 /
  DSS (not DVRIP-Web) (code).
- **"Read from default" configs (DVRIP set ignored).** A few cloud configs are read by the firmware only through
  `CFG_GETDEFAULT` (the registered/OEM default tree), never from the stored user config, so a DVRIP `set` is stored
  and read back but has **no effect** (code): the whole `NetWork.DisableXmServerConn` group (DisableAll/DisableRPS;
  DisableDSS/DisableNAT are never read at all), `NetWork.NetPubCfgDomain`, `NetWork.NetCapsDomain`, the
  `NetWork.OnlineUpgrade` **ServerAddr/ServerPort** (the server address only), and `NetWork.NetDNS` (initial boot
  copy). **Not** on this list, and therefore honored (read via `CFG_GET`): `NetWork.Nat.NatEnable`,
  `NetWork.PMS.Enable`, and `NetWork.OnlineUpgrade.Enable/AutoCheck/AutoUpgradeImp`. `NetWork.DAS.Enable` has no
  reader at all (stored-only, inert). See the switch-by-switch table in section 2.4.

### Cloud hosts (security summary)

| Host | Used for | Set by | Sure |
|---|---|---|---|
| secu100.net :8765 | XMeye NAT / P2P (CXmCloud) | NetWork.Nat.Addr/Port (stored config is used) | code |
| access-rps.secu100.net | RPS (remote proxy). RPS announces NetCommon.TCPPort | hardcoded (FUN_001ade1c); gated by DisableXmServerConn **default** DisableAll/DisableRPS | code |
| access-dss.secu100.net | DSS cloud streaming | hardcoded (FUN_001a5bf4); gated by DisableXmServerConn default DisableAll | code |
| access-pms.secu100.net, pub-pms-pic.secu100.net | push messages / alarm pictures | NetWork.PMSConfig (default only, see there) | code |
| access-alc.secu100.net | ALC (FUN_001afe64) | hardcoded | code |
| pub-cfg.secu100.net | cloud config server | NetWork.NetPubCfgDomain **default only** | code |
| caps.xmcsrv.net | capability server | NetWork.NetCapsDomain **default only** | code |
| https://pub-tcs.secu100.net:5150/set | upload (FUN_0019c244) | hardcoded | code |
| aiotsecu.com | FUN_00114670 | hardcoded | code |
| upgrade.secu100.net :8083 | online upgrade check | NetWork.OnlineUpgrade: ServerAddr/Port from the default; Enable/AutoCheck/AutoUpgradeImp honored (stored) | code |
| push.umeye.cn :80 | old PMS fields | NetWork.PMS.ServName/Port: **no reader found** | code |
| time.windows.com, 0.pool.ntp.org, ntp-sz.chl.la, ntp-gwadar.cn list | NTP when NetNTP.TimeZone = 14 | hardcoded | code |
| d.xmeye.net, itunes.apple.com | app download links only (text for the app) | AppDowloadLink | code |
| R80 only: logsvr.xmcsrv.net/getcfg, mac.secu100.net, xmcloud.xmsecu.com (libeznat), myiplist.com, ip.3322.net, checkip.dyndns.org, DDNS providers, secu-link.com, http://121.43.188.146:8002/FactoryWebService.asmx (factory SOAP: CheckPasswordSerial, GetCameraInfo, UpdateCameraInfo) | various | hardcoded (R80 FUN_0024046c, 00138eb8, 000e23e4, 002c6e3c, 002a30cc) | code |

Both cameras return `NetWork.DisableXmServerConn` = all `true` on a live 1042 read, but that is the **stored** value;
the cloud code reads the **registered default** via `CFG_GETDEFAULT`, which is `DisableAll=false` on both
(`JBool(...,0)` at registration), and the X2C has no `/mnt/mtd/FactoryCfg/NetWork.fac` override (tested). So the
stored "disabled" value is ignored and the cloud/RPS clients start regardless — confirmed on the X2C by
`/mnt/mtd/Config/RPSConnError.txt`, the RPS module's "rps conn error" diagnostic, freshly written with
`ping_8.8.8.8_failed` (the client tried XM and failed only because the LAN blocks it). Setting it over DVRIP cannot
turn the cloud on or off (code, tested); see section 2.4. NAT (`NetWork.Nat.NatEnable`) is false on both (tested). R80 keeps URL templates that put the login in clear in a URL:
`http://%s/user=%s_password=%s_channel=%d_stream=%d&protocol=%s&onvif=ture.sdp?real_stream` and
`webcapture.jpg?command=snap&channel=%d&user=%s&password=%s` (code; caller not traced).

### NetWork.NetCommon
Cameras: both. Authority: NetConfig. Shape: object.
Code: register FUN_000e8990, verify FUN_000ea7c0, apply FUN_000e7284; R80 netapp FUN_000d62b8.
Main IP / port settings of eth0. Also returned (partly) by the broadcast search and by login.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| HostIP / Submask / GateWay | "0x..." LE IPv4 | 0x0A01A8C0 / 0x00FFFFFF / 0x0101A8C0 | apply: NetSetHostIP + NetSetGateway on eth0, saves "eth0:ip mask gw" and `appNetIP`. Refused (606) while an upgrade runs ("IPC is upgrading, can't change ip"). Verify: first octet must be 1..254 | code |
| HostName | string ≤ 50 | "LocalHost" | passed to the net module at start (DHCP host name) | code |
| HttpPort | int 1..65535, ≠ TCPPort | 80. R80 live: 81 | verify: out of range → 606; change → 603 (reboot) | code, tested |
| TCPPort | int 1..65535 | 34567 | DVRIP port. Change → 603. Also written to /mnt/mtd/Config/DeviceInfo and announced by RPS | code |
| UDPPort | int | 34568 | change → 603 | code |
| SSLPort | int | 8443 | returned by search/login; no other reader found | code |
| TCPMaxConn | int 1..20 | 10 | verify: outside 1..20 → 606 | code |
| MAC | "xx:xx:..." | zeros | change → 603. Live values masked | code |
| MonMode | "TCP" | "TCP" | returned by search; no reader found | code |
| MaxBps | int | 0 | no reader found | code |
| TransferPlan | "Quality", "Fluency", "Transmission", "AutoAdapt" | "Quality". R80 live "AutoAdapt" | read by the network adapter (FUN_00151b84) with AVEnc.Encode to adapt the stream to the link | code, tested |
| UseHSDownLoad | bool | false. R80 live true | returned by search; no other reader found | code, tested |

Search/login message FUN_001183dc ("change ip by mac"): a broadcast set that carries the camera MAC changes
HostIP/mask/gateway and turns off NetDHCP[0]. If its HttpPort = 29781 and TCPPort = 29782 and the
user/password check (MD5) passes, it also sets **NetIPFilter.Enable = false** (debug "need close ip fileter") —
a remote way to drop the IP filter for anyone who knows the admin password (code).

### NetWork.NetDHCP
Cameras: both. Authority: NetConfig. Shape: array[4] {Interface "eth0".."eth3", Enable}.
Code: apply FUN_000e8440, watchdog FUN_000e7fb0.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| [0].Enable | bool | true if HasFunc(0x1f), else false | DHCP on eth0. Ignored when /var/Flags/Sofia_Flag_TempDisableDHCP exists | code |
| [2].Enable, [3].Enable | bool | true | Wi-Fi DHCP (eth2/wlan). Copied into NetWifiDHCP.Enable on change. If NetWifiDHCP.Enable is true at boot, both are forced true | code |
| [1].Enable | bool | false | no reader found besides the bitmask | code |
| watchdog | — | — | with HasFunc(0xeb): timer every 3600 s; if the link is up but DHCP got no address 8 times in a row, it turns that DHCP Enable to false and saves ("close net DHCP enable" / "close wifi DHCP enable") | code |

### NetWork.NetWifiDHCP
Cameras: both. Authority: NetConfig. Shape: object {Enable bool, default true}. Mirror of NetDHCP[2].Enable;
at boot, true forces NetDHCP[2] and [3] on (code, FUN_000ebb68).

### NetWork.NetDNS
Cameras: both. Authority: NetConfig. Shape: object.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Address | "0x..." LE IPv4 | 0x0101A8C0 | NetSetDNSAddress at boot and on apply (FUN_000e717c) | code |
| SpareAddress | "0x..." | 0x72727272 (114.114.114.114) on one build flag, else 0x08080808 (8.8.8.8) | second DNS | code |

### NetWork.NetIPFilter
Cameras: both. Authority: NetConfig. Shape: object. Code: register FUN_0003b9ec, check FUN_000374xx (line 25493).
Per-IP access control for logins.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | off: everyone allowed. 127.0.0.1 is always allowed | code, tested (false on both) |
| Trusted[64] | "0x..." LE IPv4 | all "0x00000000" | if any non-zero entry exists, **only** those IPs may log in (whitelist wins, Banned is not checked) | code |
| Banned[64] | "0x..." | all "0x00000000" | used only when Trusted is empty: listed IPs are refused | code |

Note: can be turned off remotely by the search "change ip" message with special ports (see NetCommon) (code).

### NetWork.NetNTP
Cameras: both. Authority: NetConfig. Shape: object. Code: init FUN_000ecae8, apply FUN_000ec9c8, sync FUN_000ed220;
R80 FUN_000d77a8 (same logic).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false. X2C live true | starts/stops the sync timer | code, tested |
| UpdatePeriod | int, minutes | 60. X2C live 10 | timer = UpdatePeriod × 60000 ms. If >29 and the time changed, a "timeChanged" event is sent | code, tested |
| TimeZone | int: 13 = use Server.Name/Port only; 14 = cloud time then built-in list; other = no sync | 14 | **not a time zone**: selects the server mode. With 14 the configured Server.Name is ignored: XMCloud time if connected, else time.windows.com, 0.pool.ntp.org, ntp-sz.chl.la, ntp.gwadar.cn | code |
| Server.Name | string host | "NTP". X2C live time.windows.com; R80 live a LAN host | used only with TimeZone 13 | code, tested |
| Server.Port | int | 123 | used with TimeZone 13 | code |
| Server.Address / Anonymity / UserName / Password | — | "0x00000000" / false / "" / "" | no reader found | code |
| first boot | — | — | up to 20 retries, then logs "Connect NTP Server Failed" | code |

### NetWork.NetPPPoE
Cameras: both (answered; HasFunc(0x11) gates the apply). Authority: NetConfig. Shape: object.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | with HasFunc(0x11): NetSetPPPoEConfig at boot and on apply (FUN_000eb8e4) | code |
| Server.UserName / Server.Password | string ≤ 64 | "" | PPPoE login (mask in any dump) | code |
| Server.Name / Address / Port / Anonymity | — | "PPPoE" / 0 / 1900 / false | no reader found | code |
| HostIP | "0x..." | 0 | no reader found | code |

### NetWork.Wifi
Cameras: registered on both; **not readable over DVRIP in practice** (never read for this manual).
Authority: NetConfig. Shape: object. Code: get-hook FUN_001ee97c, state file reader FUN_002e81e4.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | Wi-Fi client on/off | code |
| SSID | string | "AP350" | network name | code |
| Keys | string | "" | **Wi-Fi password, returned in clear by GetConfig** to any user with NetConfig | code |
| EncrypType / Auth / KeyType | "NONE","AES",.. / "OPEN","WPA2PSK",.. / int | "NONE" / "OPEN" / 0 | security mode | code |
| NetType / Channel | "Infra" / int | "Infra" / 0 | | code |
| HostIP / Submask / GateWay | "0x..." | 0x0C01A8C0 / 0x00FFFFFF / 0x0101A8C0 | static IP when Wi-Fi DHCP is off: NetSetHostIP/NetSetGateway, routes | code |

Get: the hook does not use the stored tree; it reads the real state from /mnt/mtd/Config/WLan (ENABLE, LINKMODE,
ENCRY, KEYTYPE, KEYFLAG, SSID, key) and talks to the Wi-Fi daemon through the FIFO /var/tmp/wlanfifo
(O_WRONLY|O_NONBLOCK). Set (msg 1040) with HasFunc(0x11a) replies Ret 1 at once, then applies.
A GET of NetWork.Wifi uses the ordinary config path (it is a normally-registered config and is not in the
special-get-handler list FUN_00158748), so it returns the stored Wi-Fi config like any other name; nothing in the
code makes it hang or return nothing. (NetWork.Wifi is special-cased only on SET, gated by HasFunc 0x11a.) The one-off
"no reply" seen in an earlier probe was a transport/session artifact, not Sofia behaviour. (code) Security note: a GET
still returns the Wi-Fi key in clear to any NetConfig-rights session.

### Frequent.Wifi
Cameras: both. Authority: NetConfig. Shape: object, same fields as NetWork.Wifi. Code: FUN_000ce25c.
Factory/production Wi-Fi profile: SSID "xmjp_spt_", Enable true, HostIP 192.168.1.12, GateWay 192.168.1.1,
Keys = a hardcoded factory key (masked). Registered default only; no runtime reader traced (code).

### NetWork.Nat
Cameras: both. Authority: NetConfig. Shape: object. Code: register FUN_001126e0, verify FUN_00115ccc, CXmCloud
apply FUN_0019b0a4. XMeye P2P (cloud NAT traversal).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| NatEnable | bool | true. Both live false | **honored** (read from the stored config via `CFG_GET`; apply `OncfgNatChange`): starts/stops the NAT timer / XMeye P2P. true→false returns 603 (reboot) | code, tested |
| Addr / Port | host / int | "secu100.net" / 8765 | P2P server; the stored value is used | code |
| XMeyeMTU | int | 1280 | P2P MTU | code |
| DnsServer1 / DnsServer2 | "0x..." LE | 0xbc007c70 / 0xec845436 | public DNS used to resolve Addr (public IPs, not LAN) | code |

### Status.NatInfo
Cameras: both. Authority: SysInfo. Read-only status built by special get handler FUN_00152e84.
Live both: `{NaInfoCode "", NatStatus "DisEnable"}` (tested). NatStatus reflects NetWork.Nat (code).

### NetWork.DisableXmServerConn
Cameras: both. Authority: NetConfig. Shape: object. **Registered default all false** (`JBool(...,0)`); a live 1042
read returns all **true** (the stored user value) — but see below, that stored value is never the one the cloud reads.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| DisableAll | bool | **false** | read **only from the default tree** via `CFG_GETDEFAULT` (FUN_0019b6c0, 0019aaa0, 0019b18c, 0019b3dc; R80 0023fdc4 ...), never from the stored value. Would need to be true to stop the cloud (DSS/RPS/pub-cfg/caps); it is false (no `NetWork.fac` override), so the cloud starts | code, tested |
| DisableRPS | bool | **false** | default tree only: true would stop RPS; it is false | code |
| DisableDSS / DisableNAT | bool | false | **never read** on either camera | code |

A DVRIP set is stored and read back but **ignored by the cloud code** (it reads the default, not the stored value),
so it cannot enable or disable the phone-home. On these units the default is false and the RPS client does run (see
the cloud-hosts summary above and section 2.4). To actually disable it you must set `DisableAll` in
`/mnt/mtd/FactoryCfg/NetWork.fac` (populates the default tree) or block XM at the network. (code, tested)

### NetWork.NetPubCfgDomain / NetWork.NetCapsDomain
Cameras: both. Authority: NetConfig. Shapes `{"NetPub-Cfg": "pub-cfg.secu100.net"}`,
`{"NetCaps": "caps.xmcsrv.net"}`. Read only from the default; empty → the same hardcoded hosts (code).

### NetWork.OnlineUpgrade
Cameras: both. Authority: NetConfig. Shape: object. Init in FUN_0019cb2c, apply FUN_001abc2c.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | true. Both live false | **honored**: the auto-upgrade checker (`FUN_001ad3dc`) reads the stored value via `CFG_GET` and also AND-gates the default Enable (`CFG_GETDEFAULT`) as a cloud-upgrade-supported check. No boot-time overwrite of the stored Enable was found | code, tested |
| ServerAddr / ServerPort | host / int | upgrade.secu100.net / 8083 | taken from the **default** tree (GETDEFAULT) | code |
| AutoCheck | bool | true | honored (stored, read by the same checker) — periodic check | code |
| AutoUpgradeImp | bool | true. Both live false | honored (stored) — install important versions automatically | code, tested |
| IgnoreAllVersion / IgnoreCurVersion / JustImpVersion | bool | true / false / false | update prompts | code |
| IgnoreCurTime | — | not registered | read by code if present | code |

So a DVRIP set of Enable / AutoCheck / AutoUpgradeImp **is consulted** by the upgrade checker (these are effective
HA switches); only the server address comes from the default. Both cameras read Enable false live (tested).

### NetWork.PMS
Cameras: both. Authority: NetConfig. Shape: object. Register FUN_000debb8.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false | **honored** (read from the stored config via `CFG_GET`): starts/stops PMS push in CXmCloud ("XmCloud PMS Start/Stop") and enables the alarm push in FUN_000de3b8 | code, tested |
| PushInterval | int, s | 10 | minimum gap between pushes (×1000 ms, FUN_000de3b8) | code |
| ServName / Port / BoxID | string / int / string | push.umeye.cn / 80 / "" | stored only, no reader found; real push hosts come from PMSConfig | code |

### NetWork.DAS
Cameras: both. Authority: NetConfig. Fields Enable false, ServerAddr "10.2.1.58", Port 9400, UserName/Password
(masked), DeviceID "123456". Registered and answered, but **no reader found** on either camera (no `CFG_GET`/
`CFG_GETDEFAULT` of `NetWork.DAS` anywhere): the `set` is **ignored** — DAS is stored-only, the feature is not wired
into these builds (code, tested).

### NetWork.OpMode / NetWork.Ecostate
Cameras: both. Authority: NetConfig. `OpMode {OpMode 0, OpStatus 0, OpValue 0}`, `Ecostate {EcoState 0}`
(register FUN_0008c1f8). Read by the low-power / remote-wake code (FUN_000cbf44, 000cd2b4 with
System.ManageRemote RemoteEnable/LowpowerEnable, CloseWifi, ShutDown). Battery-camera feature; both live 0
(code, tested).

### NetWork.WifiStrengthLevel
Cameras: both. Shape: object of RSSI thresholds (dBm). Live: NoSingnal -70, VeryLow -70, Low -30, Good -30,
VeryGood 0, Excellent 0 (tested). Used by the WifiAP scan reply (FUN_00139fa8) to grade each AP's RSSI (code).

### WIFINVR.*
| Name | Cameras | Content | Sure |
|---|---|---|---|
| WIFINVR.StreamMode | both | array per channel {StreamMode 1, or 2 when HasFunc(0x53)} | code, tested |
| WIFINVR.EncodeWifiNVR | both | {Resolution 14, DecoderNum 0} | code, tested |
| WIFINVR.EnInfo | both | {Enable false} | code, tested |
| WIFINVR.SwitchDevInfo | R80 only (X2C 607) | {bEnable true, iBitMax 0, iResolution 0, iStreamtype 0, iVideotype 3, iReserved ""} | tested |
| WIFINVR.WifiTxPower | neither (607) | — | tested |
Wi-Fi NVR pairing settings; no runtime effect traced beyond registration (code).

### AppDowloadLink
Cameras: both. Text for the app: IOSEnable 0, AndroidEnable 1, OtherEnable 0, SNEnable 1, IOSLink (App Store
id884006786), AndroidLink http://d.xmeye.net/xmeye (code, tested). No device behaviour.

### R80-only configs
X2C answers 607 for all of these (tested).

#### NetWork.RTSP
R80 register FUN_00016330. `{IsServer true, IsClient false, Server{Port 554, Address, Name, UserName, Password,
Anonymity}, Client{same}}`. IsServer true at boot starts the RTSP server on Server.Port (code). Any change to RTSP
returns flag 2 → **Ret 603 reboot** (verify FUN_000d1d68 always ORs 2) (code). ONVIF does not start when IsServer
is false ("RTSP not start, close onvif!") (code). RTSP auth uses the camera accounts (System.ExUserMap is read by
the ONVIF init) (code).

#### NetWork.OnvifPwdCheckout
R80, `{Enable false}` (register FUN_001d8bb0). Set handler (X2C FUN_00157768, needs HasFunc(0xd); R80 FUN_00173a3c):
a change of Enable returns 603 (reboot). With HasFunc(0xd) the ability list reports `OnvifPwdCheckout: true`
(R80 FUN_00152xxx). Registered by the ONVIF init (FUN_001d8bb0), gated by HasFunc 0xd and RTSP running. Enable toggles
whether the built-in ONVIF SOAP server enforces `wsse:UsernameToken` auth (parsed in FUN_001ffc00, verdict in the SOAP
router FUN_001f0350) against the camera accounts. The exact short-circuit branch for Enable=false is not pinned
read-only; confirming it would need an on-camera ONVIF request with Enable on/off. (code; gate unverified)

#### NetWork.Multicast
R80 `{Enable true, Addr "239.0.1.0", Port 32002}` registered by the ONVIF init (code, tested); reader not traced.

#### OEMcfg.Correspondent / Onvif.*
R80, registered by the ONVIF init FUN_001d8bb0. OEMcfg.Correspondent = ONVIF device info {BrandInfo "H264",
Model "NVT", FirmwareVersion "V100", HardwareId, Port 8899 (ONVIF HTTP port), scopes}. Onvif.DiscoveryMode
{DiscoveryMode 0, RomoteDiscoveryMode 0} (WS-Discovery on), Onvif.ScopeInfo {size 0, Scope[]} (code, tested).

#### NetWork.Upnp
R80 `{Enable false, HTTPPort 80, MediaPort 34567, MobilePort 34599, State false}`. When enabled, the worker
FUN_001be494 maps NetCommon.HttpPort, NetCommon.TCPPort and NetMobile Server.Port on the router (UPnP IGD,
TCP) and writes the mapped ports and State true back (code). Live false (tested).

#### NetWork.CheckNetState
R80 `{Enable true, RebootCnt 0}`. Timer FUN_001210bc counts ESTABLISHED TCP connections in /proc/net/tcp:
if there are ≥ 80 for 900 s it **reboots the camera** (logs "CheckNetState CloseWaitCnt(n)"), at most 3 times
(RebootCnt, reset after 3600 s healthy). The flag file /mnt/mtd/Config/NoBitNoReboot.flag suppresses the reboot
(code).

#### Other R80-only
| Name | Content | Effect | Sure |
|---|---|---|---|
| NetWork.AlarmServer | 5 entries {Enable, Protocol GENERAL/NONE, Server{Address, Port 15002, Name, UserName, Password}, Alarm, Log} | alarm center upload (FUN_00291a84) | code, tested |
| NetWork.NetDDNS | 5 providers (3322, dyndns, oray, no-ip, myq-see), Enable false | DDNS client (FUN_002a5034) | code, tested |
| NetWork.NetEmail | Port 25, Title "Alarm Message", ... | alarm e-mail with snapshot (FUN_001b13f4) | code, tested |
| NetWork.NetFTP | Port 21, MaxFileLen 128 | FTP upload (storage module) | code, tested |
| NetWork.TranCommData | {SerialType 1, ServerPort 9530, ServerType 0, bEnable false} | serial-over-net (FUN_0019dfa8) | code, tested |

### Not answered by either camera (607)

| Name | registered? (X2C/R80) | why not answered | what the code shows |
|---|---|---|---|
| NetWork.IPv6 | X2C: only if HasFunc(0x8d) / R80: name present, same netapp code | HasFunc(0x8d) off | Enable false, Prefix 64; with the feature, dhcp6c is forced on |
| NetWork.WifiMode | no / no (name absent from both decompiles) | not registered | — |
| NetWork.SetEnableVideo | FUN_000bc318, only if HasFunc(0x97) or HasFunc(0x75) | 607 on X2C: both push-cloud flags are off, so it is never registered (code) | {Enable true}, read with General / record config |
| NetWork.PMSConfig | only in the "PushPic" cloud object ctor (FUN_0019f758, via FUN_0019aa48→FUN_001a0204) | 607 on both: that object is **not constructed** on these units, so the config is never registered (code, tested) | RewriteOemDomainName access-pms.secu100.net, RewriteOemDomainNamePicture pub-pms-pic.secu100.net, PushInterval 1500, AuthCodeReTry 30000, ErrRetry 60 |
| NetWork.RPSConfig | same object ctor | 607 on both, same cause (code, tested) | rpsAccessIp "", Area "Default:Default:Default", RewriteOemID "General" |
| NetWork.CSSConfig | same object ctor | 607 on both, same cause (code, tested) | ServerRecordEvent "ALL", StreamType 1, RecordTime 300000, ShortVideoRecordTime 10000, CheckInterval 180000 |
| NetWork.IPAdaptive, IPAdaptive.WorkParam, IPAdaptive.LastLoginDeviceIP | R80 code (FUN_00138240) | feature off | auto IP adaptation to the last NVR subnet: WorkBeginRunMinutes, AutoCloseInMinutes, DisconnWaitMinutes |
| NetWork.Net3G, NetMobile, VPN, CloudStorage, TUTKIOTC, NetARSP, ModelName, MQTT, RTMP, HeartBeat, XMHeartBeat, HeartBeatServCfg, PredefinedDNS, SPVMN, SPVMNnas, GBProType, RemoteDevice(V2,V3), AddDecode, DigManagerShow, DigTimeSyn, ChnMode, ChnStatus, NetKeyboard, NetOrder, Pos, ParkingPort, PlanTask, ShortMsg, MultimediaMsg, MobileWatch, MonitorPlatfrom, LocalSdkPlatform, GlobalEyes, GodEye, KaCong, BaiduCloud, AnjuP2P, BjlthyCfg, C7Platform, BWenv, DataLink, AutoConnect, FtpAutoUpLoad, NetinfoTranComm, NetConDisconTime, OperationMode, UserProgram | not registered on X2C (names in the id table only) | not registered | — |
| X2C also: AlarmServer, CheckNetState, NetDDNS, NetEmail, NetFTP, OnvifPwdCheckout, RTSP, TranCommData, Upnp, WIFINVR.SwitchDevInfo | not registered on X2C | build without those modules | see R80 above |
| NetPlat.MegaNet, MegaMotion, XinWang, ShiSou, VVEye, WellSun, NanRui, KaiNeng, BJHongTaiHeng, TXServer | no / no | legacy names in the config id table only; no code references | — |

R80 live `NetWork.RTSP` (tested): Server and Client UserName/Password are empty, Anonymity false, port 554. Whether an
empty-credentials server requires the camera accounts or allows anonymous play is decided inside the RTSP request
handler (FUN_0013974c, DESCRIBE path FUN_001c9ddc); settling it needs an on-camera RTSP DESCRIBE auth test, out of
read-only DVRIP scope. (tested; auth behaviour unverified)


## 7. General, system, PTZ/UART and misc (General.*, System.*, Uart.*, Ptz.*, Custom.*, Status.*)

Scope: fork E. Cameras tagged X2C (X2C-WR, 2023) and R80 (R80X30-PQ, 2022). "both" = registered and read 100 on
both. Defaults are from the registration code (CFG_REGISTER); where a live read differs it is noted.

Authority prefixes relevant here (from the config->right table, FUN_0014ddc0 on X2C) (code):
`General.General/Location, System.TimeZone -> GeneralConfig`; `Uart.* -> PtzConfig`;
`General.AutoMaintain -> AutoMaintain`; `General.PwdSafety, System.ExUserMap -> Account`;
`Status.NatInfo, System.EnvMac -> SysInfo`. Names not in the table are writable without an authority check
(FUN_0014ddc0 logs "no authority check" and returns allowed) (code).

---

### General.General
Cameras: both. Authority: GeneralConfig. Shape: object. Code: X2C register 0x33fc8, apply cb 0x2f828; R80 same layout.
Device-wide misc settings. Only MachineName/LocalNo are consumed on an IPC; the rest are NVR/monitor fields kept for
protocol compatibility.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| MachineName | string | "LocalHost" | Device name. Apply cb rejects it (set Ret 606) if it contains any of `: < > " / \ |`; otherwise stored to the device object and used as the hostname/OSD/PMS name. | code, tested |
| LocalNo | int | 0 | Local device number. Read back when writing crash/abnormal logs (if LocalNo==123 a second copy of the abnormal log is written to /var/abnormalInfo). Otherwise cosmetic. | code, tested |
| OverWrite | string "OverWrite" / "StopRecord" | "OverWrite" | Disk-full policy, read by the record manager: "OverWrite" keeps recording over old files; any other value and the per-channel manual-record streams are stopped when the disk fills. No SD in use here, so inert. | code, tested |
| AutoLogout | int (minutes) | 0 | NVR UI auto-logout timer. No reader on the IPC. | code |
| ScreenAutoShutdown | int | 10 | Screen/HDMI blank timer (NVR/monitor). Stored only, no reader found on the IPC. | code |
| ScreenSaveTime | int | 0 | Screensaver timer (monitor). Stored only. | code |
| FontSize | int | 24 | OSD/UI font size for devices with a local screen. Stored only on the IPC. | code |
| VideoOutPut | string | "Auto" | Local video-out mode (monitor). Stored only. | code |
| IranCalendarEnable | int 0/1 | 0 | Enables the Persian calendar in the UI. Stored only. | code |

### General.Location
Cameras: both. Authority: GeneralConfig. Shape: object. Code: X2C register 0x31cc8; apply callbacks: time/OSD
format FUN_00097a9c, DST FUN_00040360, language FUN_0002ba8c.
Locale: date/time format, language, video standard, DST, working-day mask.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Language | string | reg "SimpChinese", both cameras "English" | OSD/menu/voice language. On change the locale object reloads (FUN_0002ba8c->CLocales). Must be one of the ability `MultiLanguage` list, else coerced to a supported one and written back. X2C list: English, SimpChinese, ChineseEnglish, Spanish, Vietnamese, Portugal; R80 list: English, SimpChinese, Spanish, Vietnamese, ChineseEnglish. | code, tested |
| VideoFormat | string "PAL"/"NTSC" | "PAL" | Video standard. Apply cb compares to current; on change it calls the encoder set and flags reboot-needed (set Ret 603). Ability `MultiVstd` = "PAL\|NTSC". | code, tested |
| DateFormat | string "YYMMDD"/"MMDDYY"/"DDMMYY" | "YYMMDD" | Builds the OSD time string: YYMMDD->`yyyy?MM?dd`, MMDDYY->`MM?dd?yyyy`, DDMMYY->`dd?MM?yyyy` (`?` = separator). | code |
| DateSeparator | string "-"/"/"/"." | reg "-", live "-" | The `?` char above: "." => `.`, "/" => `/`, anything else => `-`. (reg default DAT = "-".) | code, tested |
| TimeFormat | string "24"/"12" | "24" | "12" appends ` hh:mm:sst` (12h+AM/PM) to the OSD, else ` HH:mm:ss`. | code |
| DSTRule | string "On"/"Off" | "Off", live "On" | Master DST enable. "On" arms the DST switch timer (FUN_00040360); "Off" disarms and, when leaving DST, sets General.DSTState.InNormalState=true. | code, tested |
| DSTStart / DSTEnd | object {Year,Month,Week,Day,Hour,Minute} | Start Month 5 Day 1 Hour 1; End Month 10 | DST window. If Week==0 the dates are absolute (Month/Day/Hour/Minute); else Week/Day select the Nth weekday (FUN_0003fa14). Year is auto-rolled forward each cycle. Live: 2027-03-29 .. 2027-10-25. | code, tested |
| WorkDay | int bitmask | 62 (0x3E = Mon..Fri) | Working-day mask (bit0=Sun..bit6=Sat). Used by schedule/working-day features; no direct reader on the IPC image. | code, tested |
| IranCalendar | int | 0 | Persian-calendar flag mirrored from the UI. Stored only. | code |

Note: reading the sub-key `General.Location.Language` / `General.Location.VideoFormat` directly returns just that
value (special handler, see below) — tested on X2C (returns "English" / "PAL").

### General.AutoMaintain
Cameras: both. Authority: AutoMaintain. Shape: object. Code: X2C register+apply 0x3f2c4/0x3f1d4, timer tick 0x3f5c8.
Scheduled auto-reboot and recording auto-delete.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| AutoRebootDay | string: Never, Everyday, Sunday, Monday, Tuesday, Wednesday, Thursday, Friday, Saturday | "Tuesday" | Day index (0..8 via table at 0x37e21c) for the auto-reboot. The timer (checked every 10 s) reboots when day+hour match; Everyday reboots daily; Never disables. A reboot is skipped if a client is connected (reboot-cmd-ignored path). | code, tested |
| AutoRebootHour | int 0..23 | 3 | Hour of the auto-reboot. Setting it to 0 also clears the internal "boot time offset" accumulator. | code, tested |
| AutoDeleteFilesDays | int (days, 0 = never) | 0 | Second maintenance task: delete recordings older than N days. Only acts when a disk is present (>1 partition). No SD here, so inert. | code, tested |

### General.DSTState
Cameras: both. Authority: none. Shape: object `{InNormalState: bool}`. Default true (both live true).
Written by the DST engine, not the user: set false while inside the DST window, true otherwise; lets the camera
know on boot whether the clock is already shifted. (code, tested)

### General.AppBindFlag
Cameras: both. Authority: none. Shape: object `{BeBinded: bool}`. Default false (X2C live false, R80 live true).
Records whether the device has been bound to a cloud/app account. Set by the binding flow; exposed so the app can
show bound/unbound. Gated by ability `SupportAppBindFlag`. No behavioural effect found beyond the flag. (code, tested)

### General.ResumePtzState
Cameras: both. Authority: none. Shape: object. Code: X2C register 0x3d284c (default), used by CPtz::Init FUN_000d2614.
On boot, if `Enable` is true, the camera restores the PTZ to the saved preset or tour.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| Enable | bool | false (R80 live true) | Master: on boot CPtz::Init reads this; if true it resumes PTZ. | code, tested |
| PtzState[0].TourState.Running | bool | false | If true on boot, resume tour `LineID` (PTZ cmd 0x1d). | code |
| PtzState[0].TourState.LineID | int | 0 | Tour line to resume. | code |
| PtzState[0].PresetState.Enable | bool | false | If true (and not touring), go to preset `PresetID` on boot (PTZ cmd 0x14). | code |
| PtzState[0].PresetState.PresetID | int | 0 | Preset to resume. | code |

### General.TimingSleep
Cameras: R80 only (X2C read 607; registered on both in code but the X2C build gates it behind product flag 0x42
which is off). Authority: none. Shape: array[1]. Code: R80 register 0x0c18dc, tick/apply 0x0c20f0, apply-on-set 0x0c1f60.
Scheduled "sleep": at the start time the lens is parked to a corner and video masked; at the end time it recovers.
Gated by HasFunc(0x42).

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| [0].Enable | bool | false | Master. When true the schedule is active; the apply cb parks (FUN_000c1030 "GotoCorner") when inside the window and recovers outside it. | code, tested |
| [0].WorkPeriod.SHour/SMinute/EHour/EMinute | int | 18:00 .. 06:00 | Sleep window. FUN_000c12c0 checks "now" against it; an inverted window wraps midnight. | code, tested |
| [0].RepeatType | int | 0 | Repeat mode. On a one-shot wake (ManualWakeUp with RepeatType 0) Enable is auto-cleared. | code, tested |
| [0].ManualWakeUp | bool | false | Set when the user wakes the camera by hand mid-window; suppresses re-sleeping until the next cycle. | code, tested |
| [0].InSleeping | bool | false | State flag the engine maintains (currently sleeping); not a user input. | code, tested |

### General.OneKeyMaskVideo
Cameras: R80 only (X2C read 607; registered both, gated by product flag 0x41 which is off on X2C).
Authority: none. Shape: array[1] `[{Enable: bool}]`. Default Enable false. Code: R80 register 0x0c1c28, apply 0x0c11ac.
Privacy "mask": when Enable goes true, FUN_000c0f60 saves the current PTZ position then parks to a blind corner
(FUN_000c1030); when false it returns to the saved position (FUN_000c0fc4) and resumes the stream. Gated by
HasFunc(0x41) (motor/PTZ present). Exposed in HA as the `privacy_mode` switch via ability SupportOneKeyMaskVideo. (code, tested)

### General.PwdSafety
Cameras: both. Authority: Account (secret data — treat read-only, mask). Shape: object. Code: X2C register 0x1126e0.
Password-recovery data: security questions, answers, recovery email.

| Field | Type | Default | What the firmware does | Sure |
|---|---|---|---|---|
| PwdReset[] | array of {QuestionIndex:int, QuestionAnswer:string} | 4 empty entries | Security questions and their answers. On "answer" (handler FUN_00133da0, gated HasFunc 0x1c+0x6a) the stored answer is compared; on match the account is unlocked for a password reset. **Answers are a secret** — masked in all reads here. | code, tested |
| SecurityEmail | string (masked) | "" | Recovery email for the email-code reset flow (FUN_00132a1c, gated HasFunc 0x5a, local-network only). **Masked.** | code, tested |
| TipPageHide | bool | false | UI flag: hide the "set a recovery question" nag page. Stored only. | code, tested |

Live: both cameras have empty questions/answers/email (recovery not configured). The question *list* comes from the
ability `QuestionDelivery` / UserManager.PwdQuestions, not from this config.

---

### System.TimeZone
Cameras: both. Authority: GeneralConfig. Shape: object `{timeMin:int, FirstUserTimeZone:int}`. Default timeMin -480.
Code: X2C register 0x33fc8, apply cb 0x2fb48, DVRIP OPTimeZone handler 0xca5e0.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| timeMin | int, signed minutes offset from UTC (east negative here) | -480 (China, the factory value) | The timezone. Apply cb FUN_0002fb48 compares to the current TZ and, on change, applies it to the system clock and flags reboot-needed. The legacy binary cmd 0x69 (onSetTimezone) also writes it (hemisphere+minutes, range < 0x2d1). Note sign: -480 = UTC+8 (China), -60 = UTC+1. | code, tested |
| FirstUserTimeZone | int | 0 | "has the user set TZ once" marker. Stored only. | code, tested |

### System.ExUserMap
Cameras: both. Authority: Account (**contains credential hashes — mask**). Shape: object `{UserNum:int, User:[{Name,Password,PasswordV2}]}`.
Code: X2C register 0x3b9ec, user-manager get/set 0x37b70/0x39f44/0x3a5b8.
The account table in the newer "PasswordV2" form. `Password` is the legacy field (empty here); `PasswordV2` is a
salted hash (masked). Set paths carry flags 0x500/0x600 (writes also to the factory/account store). Do not decode.
Live: one user "admin", PasswordV2 present (masked). (code, tested)

### System.ManageRemote
Cameras: both. Authority: none. Shape: object `{RemoteEnable:bool, LowpowerEnable:bool}`. Default both false.
Code: X2C register 0x0ce25c, handler 0x0cc9bc.
Remote-management / low-power mode flags for the "ManageRemote" DVRIP op (OpMode 0 = start a timed window of
`OpValue` seconds, OpMode 1 = stop). RemoteEnable/LowpowerEnable gate it. Default off (both cameras). (code, tested)

### System.GSensorConfig
Cameras: both. Authority: none. Shape: object. Default GSenFunction 2, GSenStatus 0, GSenThreshold 10 (both live identical).
Code: X2C register 0x0ce25c, applied in FUN_000cf3ac via `GSensorConfigure(status, threshold)`.
G-sensor (accelerometer) settings — for products that have one. GSenStatus/GSenThreshold are pushed to the
GSensorConfigure driver call; GSenFunction selects the action. These XM530 cams have no G-sensor, so inert. (code, tested)

### System.ManualCloseEth
Cameras: X2C only (the R80 does not register it; X2C read 100). Authority: none. Shape: object `{DisableEth0:bool}`.
Default false. Code: X2C register+read 0x11a90.
When DisableEth0 true the wired eth0 interface is brought down (used on Wi-Fi-only operation). Read at network init.
Live X2C false. (code, tested)

### System.EnvMac
Cameras: both. Authority: SysInfo. Shape: object `{Mac:string, SN:string}` (**MAC masked here**). 
Reports the device MAC and serial from the env/OTP. Read-only status; exposed through a special status handler
(FUN_00158748) rather than the normal config store. SN empty on both; MAC = hardware MAC (masked). (code, tested)

### System.logLevel
Cameras: registered on X2C only (code); DVRIP read 607 on both. Authority: none. Shape object `{console,flash,upload}`
(log destinations/levels). Written by FUN_0019cb2c. Not reachable over plain 1042 get on these builds. (code)

### System.NetWorkMode
Cameras: both register it (code) but DVRIP read is 607 on both. Shape: object. Selects wired/Wi-Fi networking mode;
read at net init (FUN_0009fe58). Not answered over 1042 here. (code)

### System.ProductId
Cameras: registered on X2C (code); read 607. Authority: Account. Holds the product id string; read by startup code
(FUN_00015f58). Not served over 1042 here. (code)

### System.MangageTips / System.ManageShutDown / System.ScreenShutDown / System.AccRestoreTime
Compact (code; read 607 or GETDEFAULT-only on these builds):

| Name | Cameras | What it is | Sure |
|---|---|---|---|
| System.AccRestoreTime | registered X2C (0x3b9ec); read 607 | `{RestoreTime:int, TokenLoginTime:int}` — account/token restore timestamps, read by the user manager (FUN_0003a5b8 setDefault, 0x134834 login). | code |
| System.MangageTips | registered X2C (0x2b11f4); read 607 | `{Tipsvolume, RecordTipsEnable, PhotoTipsEnable, WarningTipsEnable}` — device-screen tip toggles. | code |
| System.ManageShutDown | GETDEFAULT only (0x2b63e4) | shutdown-management defaults; not served over 1042. | code |
| System.ScreenShutDown | GETDEFAULT only (0x2b63e4) | screen power-off management; not served over 1042. | code |

---

### Uart.PTZ  /  Uart.RS485
Cameras: both. Authority: PtzConfig. Shape: array[1] (per serial port). Code: X2C register 0x0d284c, apply/init 0x0d2614.
Serial PTZ dome configuration. Uart.PTZ = the PTZ control port; Uart.RS485 = the auxiliary RS-485 port.

| Field | Type, values | Default | What the firmware does | Sure |
|---|---|---|---|---|
| [0].ProtocolName | string | PTZ: "PELCOD"; RS485: "NONE" | Dome protocol name (PELCOD, PELCOP, ...). Selects the serial command encoder used for PTZ moves. | code, tested |
| [0].Attribute | array [baud, parity, dataBits, stopBits] | [9600,"None",8,1] | Serial line parameters applied to the UART. | code, tested |
| [0].DeviceNo | int | 1 | Dome address on the bus. | code, tested |
| [0].PortNo | int | 1 | Physical port index. | code, tested |
| [0].NumberInMatrixs | int | 0 | Matrix slot (NVR concept); 0 on IPC. | code, tested |

### Uart.PTZControlCmd
Cameras: X2C only (registered X2C; R80 read 607). Authority: none. Shape: array[1]. Code: X2C built in CPtz init 0x0d284c.
Maps logical PTZ flip/mirror buttons to the sensor's flip/mirror, so on-screen directions stay correct per mount.

| Field | Type | Default | What the firmware does | Sure |
|---|---|---|---|---|
| [0].MirrorOperation | bool | `!HasFunc(0xfb)` (X2C live true) | Whether the "mirror" PTZ command toggles the sensor mirror. Default depends on product flags (0xfb/0xff/9/0xd). | code, tested |
| [0].FlipOperation | bool | false | Whether the "flip" PTZ command toggles the sensor flip. | code, tested |
| [0].ModifyCfg | bool | true (X2C live true) | If true, a flip/mirror PTZ button also writes the result back into Camera.Param (persist). | code, tested |

### Uart.PTZPreset
Cameras: R80 only (has motor; X2C read 607). Authority: PtzConfig. Shape: array[1] of array of `{Id:int, PresetName?:string}`.
Code: R80 get 0x0be904, set 0x0bacec (flag 0x500). Stores PTZ preset ids and names. Live R80: ids 100/0/250 with
name "Preset100". (code, tested)

### Uart.Comm
Cameras: R80 only (X2C read 607). Authority: CommConfig. Shape: array of `{PortNo, ProtocolName, Attribute}`.
Generic serial (transparent/keyboard) ports. Live R80: two ports, 115200 8N1, ProtocolName "NONE". (code, tested)

Other Uart.* (code): Uart.PTZTour, Uart.PTZPattern, Uart.Tour exist in the legacy name table and authority table
(PtzConfig) but are not registered on the X2C build (patterns/tours are NVR features); not read 100 here.

---

### Status.NatInfo
Cameras: both. Authority: SysInfo. Shape: object `{NatStatus:string, NaInfoCode:string}`. Served by the special
status handler (FUN_00158748), not the config store. Reports the XM cloud/NAT connection state; live "DisEnable"
with empty code on X2C (cloud blocked). Read-only. (code, tested)

Status.RecordState, Status.DigitChn, Status.TitleName: in the legacy name table but not registered/served on these
IPC builds (read 607 on X2C) — NVR channel-status reports. (code, tested)

---

### Custom.* and related
| Name | Cameras | Shape / default | What the firmware does | Sure |
|---|---|---|---|---|
| Custom.PwdPrefixCfg | both | `{PwdPrefix:str, PC/APP/NVR/Upgrade:bool}`, all false/empty | OEM password-prefix policy: a fixed prefix forced on new passwords per channel (PC/APP/NVR logins, firmware upgrade). Empty here = off. Read by the user manager (FUN_0003b9ec). | code, tested |
| Custom.RecordEncrypt | registered X2C; read 607 | — | Recording-encryption toggle; no SD, inert. | code |
| Custom.CombineIpc / IndicatorLight / PgsLeadScreen / PgsLightCtrl / NetCtrlMedia | R80 registered (read 607) | — | OEM-specific feature configs (combine-IPC, indicator light, lead screen, light control, net-controlled media). Gated off on this model. | code |
| FbExtraStateCtrl | both | `{ison:int 0/1, PlayVoiceTip:int 0/1}`; default 1/1 (X2C live 1/1, R80 live 0/0) | Status-LED + boot/alarm voice master. `ison` drives the physical indicator LED (via the consumer-alarm handler FUN_000cd2b4 and FUN_000cf3ac); `PlayVoiceTip` gates spoken tips (e.g. FUN_0019e2c4 plays voice 0x21 only when 1). Exposed in HA as the `status_led` switch (path `ison`). | code, tested |
| ExtDevIDConfig.ExtDevIDCfg | both | `{WifiType, SubDevID, ExtProtocol, OEMSelfDef, PrimerIntel, AdvIntel}` strings | External-device / Wi-Fi-module identity and OEM intel flags, built in the Location init. Read by provisioning/OEM code. Live: WifiType "17". Reg defaults "00"/"0". | code, tested |
| XMFactoryTest.DetectTrack | both | large object (detect-track + EventHandler defaults) | Factory-test variant of the auto-tracking config (register 0x0debb8). Served via the special status handler, not user-facing. | code, tested |

---

### Ptz.*
Ptz.GunBallLocate: registered on X2C only (code); not supported on these single-lens cams (gun-ball dual-camera
linkage). Not read here. (code)

---

### Misc legacy names (compact)
All (code) from the name/id table (idtbl_x2c.txt) and registration search; none register on the IPC image except
where noted, so a 1042 get returns 607. These are NVR / OEM / vehicle-DVR features carried in the shared codebase.

| Name | What it is | Served here? | Sure |
|---|---|---|---|
| AppDowloadLink | App download URLs shown in the UI: `{AndroidEnable, AndroidLink, IOSEnable, IOSLink, OtherEnable, OtherLink, NameOther, SNEnable}`. Live X2C: AndroidLink `http://d.xmeye.net/xmeye`, iOS App Store link. | yes (100) | code, tested |
| Camera1 | NVR-style camera brightness/speed table `{Count:8, ElecLevel, Luminance, Speeds[8], Status, Version}`. Registered with Camera.* on X2C; live present but all zero. | yes (100) | code, tested |
| OEMcfg.Correspondent | ONVIF/OEM identity `{Model, BrandInfo, FirmwareVersion, HardwareId, Port, Scope[]}`. R80 live: Model "NVT", Port 8899, ONVIF scopes. | R80 yes | code, tested |
| Onvif.DiscoveryMode / Onvif.ScopeInfo | ONVIF WS-Discovery mode and scope list. R80 only. | R80 yes | code, tested |
| Car.CarPlate / InputExchange / DelayTime / GPSTiming / Display / BootType | Vehicle-DVR features (plate, ignition, GPS). | no (not registered) | code |
| NetUse.DigitalEncode / DigitalAbility / EncodeChDisplay, Media.DecodeParam, SplitMode, VideoChannel, ProfessionNvrMode, NKB.DeviceList, PhoneAsidList.Asid, AudioOpenedChn, NAS | NVR / decoder / multi-channel features. | no | code |
| Analyze.Pub/Pea/Osc/Avd/Cpc | Legacy analytics sub-configs (NVR). | no | code |
| Guide, NetLocalSearch, OEMInfo, BrowserLanguage, ProductTrail, Produce.Test, TestWork.DevSetInfo/DevCheckInfo, ExtRecord | Setup wizard, LAN search, OEM/branding, factory-test and extended-record. BrowserLanguage is read by the password-recovery UI (FUN_001327c8). ExtRecord authority = RecordConfig. | mostly no | code |

---

#### Fork E summary
Covered the General.*, System.*, Uart.*, Ptz.*, Custom.*, Status.* (except NatInfo overlap note) groups plus the
misc legacy name table. ~45 configs described in detail + ~30 legacy names in the compact table.
Confidence: nearly every field is (code)+(tested) — defaults from the registration disassembly, current values from
the saved read-only reads of both cameras. A handful are (code)-only: names registered but returning 607 over plain
1042 (System.logLevel/NetWorkMode/ProductId/AccRestoreTime/MangageTips, Custom.RecordEncrypt, Status.RecordState/
DigitChn/TitleName, Ptz.GunBallLocate, Car.*/NetUse.*/Analyze.* and other NVR names) — "missing" is only that these
IPC builds don't register them or gate them behind product flags; the code still shows what they are.
No (unverified) claims.
X2C vs R80 differences: TimingSleep + OneKeyMaskVideo are R80-only (product flags 0x41/0x42 off on X2C);
Uart.PTZPreset/Uart.Comm R80-only; Uart.PTZControlCmd + System.ManualCloseEth + System.ProductId X2C-only;
Onvif.*/OEMcfg.Correspondent R80-only; FbExtraStateCtrl live 1/1 (X2C) vs 0/0 (R80); AppBindFlag bound on R80;
ResumePtzState enabled on R80; TimeZone -480 (X2C, UTC+8) vs -60 (R80, UTC+1).
Security-relevant: General.PwdSafety holds security-question answers + recovery email (masked), System.ExUserMap
holds the account hash PasswordV2 (masked, not decoded), Custom.PwdPrefixCfg can force a password prefix on new
logins (off here). System.EnvMac exposes the hardware MAC (masked here).


## 8. Commands, info queries (1020) and abilities (1360)

Covers the action/query messages Sofia's DVRIP dispatcher handles (not the 1040/1042 config get/set, which the
config sections document). All message codes are decimal with the hex the dispatcher compares against in brackets.
The main dispatcher is `COperateSet::Process` (X2C `FUN_00130788`). It routes each 2-byte message id to a handler
object (lazily `new`-ed, one per command family), then calls the object's `OprMsg` virtual at vtable+8. Request/reply
bodies are JSON with a trailing `\n\0`; every reply carries `Name`, `SessionID`, `Ret`. The CGI gateway
(`FUN_0011d8e0`) maps HTTP `*.cgi` + JSON `Name` to these same codes, so a `Name` string and a binary code are two
doors to one handler. (All of this: code.)

**Reply `Ret` codes** (from the set path `FUN_0014de74` and the handlers): 100 OK; 603/0x25b OK-but-needs-reboot
(flag 0x100 on the config); 605/0x25d; 606/0x25e verify callback rejected (config flag 0x20); 607/0x25f unknown
config name; 609/0x261 save/apply failed (flag 0x40); 0x66=102 bad/unsupported request name; 0x67=103 not supported;
0x6b=107 no permission / not logged in; 0x6d=109; 0x75=117 "get message body failed" (bad JSON); 0x89=137
login-needed placeholder; 0xb7=183 e.g. file/record not found. (code)

### Authorization gate (code)

Before dispatching, `FUN_00130788` calls `FUN_0012f494` to check the session's rights. If the session is
unauthorized, the command is rejected ("MsgId = %d is Unauthorized") **except** an allow-list that works pre-login:
msg 0x3f1/0x3f2 (RSA pre-login/salt), 0x80e, 0x59a (OPTalk claim), 0x585/0x586 (OPMonitor claim/start), 0x590
(OPPlayBack), 0x67c, 0x672, and 1000 (login). So login, monitor-claim, talk-claim and playback can run before a
full authority check; everything else needs a valid session. The per-config set path adds a second check against the
authority table (config prefix → right; see the intro). (code)

### Login, logout, pre-login, password recovery — family `FUN_00136bb8` (CUserLogin)

| Code | Name / LoginType | Changes state | What it does |
|---|---|---|---|
| 1000 (0x3e8) | login (`OnLogin` `FUN_00134834`) | session | Body: `EncryptType` ("MD5"/"NONE"/"ErrorAlgo"), `LoginType`, `UserName`, `PassWord` (masked; MD5 is the Sofia 8-char hash), optional `CommunicateKey`, `TOKEN`. Reply: `SessionID`, `AliveInterval`, `ChannelNum`, `ExtraChannel`, `DeviceType ` (trailing space; "IPC"), optional `AdminToken`, `Ret`. Known `LoginType` strings: `DVRIP-Web`, `DVRIP-NVR`, `DVRIP-PCT`, `DVRIP-Mobile`, `DVRIP-XmEye`, `DVRIP-Xm030`, `DVRIP-DSS`. (code, tested) |
| 0x3ea | pre-login RSA / GetPreLoginInfo / GetSalt (`FUN_00131d84`) | no | CGI `login.cgi`; serves `TCPPort`, `Language`, salt for the RSA/salted web login (`LoginEncryptionType` "RSA", `Sign`, `User`). (code) |
| 0x3ee | `FUN_00131eb8` | session | Second login variant (CGI path). (code) |
| 0x3f1/0x3f2 | DAS/RSA login (`FUN_00135e9c` / `FUN_00132014`) | session | `FUN_00132014` is where the reply's **`NotEncryptMsgID`** list is built — the set of message ids that stay plaintext once the transport turns encrypted. DAS login (`FUN_00135e9c`) logs in to the XM DAS cloud with the admin account. (code) |
| 0x636 | logout (`FUN_00135c74`) | session | Ends the session. Also handles OPTimeSettingNoRTC. (code) |
| 0x672 / 0x67c | account/safety sub-commands (string-dispatched) | varies | JSON `Name` selects: `SetLanguage`, `GetSafetyAbility`, `GetSafetyQuestion`, `GetVerifyQRCode`, `GetAppQRCode`, `GetIOSAppQRCode`, `CheckSafetyAnswer`, `CheckVerifyCode`, `SetNewPassword` (**password reset**), `GetRandomUser`, `ChangeRandomUser`, `GetDevInfo`. The password-recovery flow (security question / email verify code → new admin password) lives here and is reachable pre-login. (code) |

**Security note (code):** `OnLogin` enforces, when `HasFunc(0x2e)` and the user is admin with an empty password: if
device uptime > ~72 h (the "running time is over 72 hours, forbid admin login" / "admin empty pwd, forbid NAT and
RPS" branches) admin login and cloud (NAT/RPS) are blocked unless the login type is `DVRIP-NVR`/`DVRIP-PCT`. It reads
`System.AccRestoreTime`.`RestoreTime` to time this. So an unprovisioned camera self-locks admin after 72 h.

### Config get/set — family `FUN_0014dbec` (CmdsConfig, `srcv2/xmCmds_Config.cpp`)

| Code | Name | Changes state | What it does |
|---|---|---|---|
| 1042 (0x412) | GetConfig | no | `getconfig.cgi`. Body `{Name}`; returns the named config tree. Reading top-level `AVEnc` or `AVEnc.DefinitionCfgTable` is what crashed all cameras (see intro). (code, tested) |
| 1040 (0x410) | SetConfig | **yes** | `setconfig.cgi`. Writes the named config. Returns 100, or 603 when a callback flags that the change needs a restart (606 verify failed, 609 rejected). **When the result is 603 (or a reboot is already pending) and the session's LoginType is `DVRIP-NVR`, `DVRIP-Mobile`, `DVRIP-XmEye`, `DVRIP-Xm030` or `DVRIP-DSS`, Sofia reboots after 10 s** ("auto reboot in 10 seconds"). Other login types, including `DVRIP-Web` used by the Home Assistant integration, only get the 603 (`FUN_0014ff90`; the name compare `FUN_0003e614` returns non-zero on a match). Special-cased names re-routed inside set: `ChannelTitle`→`AVEnc.VideoWidget`, `NetWork.Wifi` (gated by `HasFunc(0x11a)`), and others (see §"special handlers"). (code) |
| 0x418 (1048) | GetChannelTitle | no | Returns channel titles pulled out of `AVEnc.VideoWidget`. (code) |
| 0x416 (1046) | SetChannelTitle (`FUN_0014e218`) | **yes** | Writes channel title into `AVEnc.VideoWidget`. (code) |
| 0x41a (1050) | SetChannelTitleDot (`FUN_0014dc30`) | **yes** | Sets title dot/position. (code) |
| 0x41c (1052) | SetOSDINFODot / OPSetOSDInfo (→ `FUN_00147280`) | **yes** | OSD overlay position. (code) |
| 0x41e (1054) | SetDefault / per-config restore (`FUN_0014dea4`) | **yes** | Restores named configs to defaults (bitmap-parsed body). (code) |
| 0x438 (1080) | GetConfigDot / "DebugCamera" get (CfgMgr vtable+0x44) | no | Named custom config read. (code) |
| 0x43a (1082) | SetConfigDot (CfgMgr vtable+0x48/0x4c) | **yes** | Named custom config write/clear. (code) |
| 0x66c (1644) | Get ProductType.ini (`/var/custom_tmp/ProductType.ini`) | no | Reads the product-definition INI, keyed by `Hardware`. (code) |

### Device management / OP commands — family `FUN_00147280` (CmdsDevManage) and the CGI layer

These arrive as `OP*` requests. `opdev.cgi`/`opcontrol.cgi`/`cldupgrade.cgi` map the `Name` string to a code; the
binary codes are in the table. Many change state — **never send them**.

| Code | OP name | Changes state | What it does |
|---|---|---|---|
| 0x5aa (1450) | OPMachine | **yes** | `Action`: `Reboot` / `Shutdown` → `IMiscBox::reboot()` / shutdown. Also OPTimeSetting. (code) |
| 0x5aa | OPLogManager | **yes** | `Action` `RemoveAll`/`DelLog` → `ILog::clear()`. (code) |
| 0x5aa | OPDefaultConfig / OPDefaultConfigV2 | **yes** | **Factory reset.** `DefaultConfig` object with bool members `Account, Alarm, CameraPARAM, CommPtz, Encode, Factory, General, NetCommon, NetServer, Preview, Record`; or V2 `Type` = `RestoreDefaultConfig`/`SetDefault`. Clears `/mnt/mtd/Config` + `/mnt/mtd/Config/Json`, may reboot/shutdown. (code) |
| 0x5aa | OPTimeSetting / OPUTCTimeSetting | **yes** | Sets clock (`%04d-%02d-%02d %02d:%02d:%02d`), emits `timeChanged`. (code) |
| 0x5aa | OPNetModeSwitch | **yes** | `NetConfig`: `ToRoute`/`ToAP`/`ToConfig` — rewrites `/mnt/mtd/Config/WLan`, `hostapd.conf`, `wpa.conf`; switches Wi-Fi STA/AP/config mode. (code) |
| 0x5aa | OPHorizontalTour | **yes** | Starts a horizontal PTZ tour (gated `HasFunc(0x44)`; `Channel`). (code) |
| 0x5aa | OPWhiteLightControl | **yes** | `Action` = `KeepOpen`/`Intelligent`/`Auto`/`Close`; drives the white-light LED via `FUN_002aa4a8(0x10..0x12, ...)`. Gated by the `IPCCamera` right. (code) |
| 0x5aa | OPVoiceLightAlarm | **yes** | Manual voice+light alarm. `Action` `Start`, `LightFreq`, `VoiceType`; reads `Camera.WhiteLight`, runs a timed alarm. (code) |
| 0x5aa | OPSetOEMNetCfg | **yes** | Writes a new MAC (`Data`.`OEMMAC`, 12 hex, rejects odd first byte). (code) |
| 0x5aa | OPDelAppointRecord | **yes** | Deletes a named recording file. (code) |
| 0x5aa | OPSCalendar / OPTimeQuery / OPStorageManager / OPFileQuery | mixed | Recording calendar; time query (no state); SD format/manage (**state**); recording file search. (code) |
| 0x578 (1400) | OPPTZControl (`FUN_001597e8`) | **yes** (motion) | `Command` (string) is one of DirectionUp/Down/Left/Right (+4 diagonals), ZoomTile (in)/ZoomWide (out), FocusNear/Far, IrisSmall/Large, SetPreset/GotoPreset/ClearPreset, StartTour/StopTour. `Parameter`: Channel, Step (speed 1..8), Preset/PresetIndex/PresetName, Tour/TourTimes, AUX, MenuOpts, Pattern. The command is translated to serial bytes by the `Uart.PTZ` protocol driver (X2C live: PELCOD, 9600-8-N-1). (code, tested) |
| 0x57a (1402) | OPElecPTZControl (`FUN_0016c830`) | **yes** | Electronic (digital) PTZ / scale. (code) |
| 0x618 (1560) | OPSNAP (`FUN_00163198`) | no (captures) | Takes a JPEG snapshot. Also serves OPRemoteSnap. (code) |
| 0x61a (1562) | OPForceIframe (`FUN_00163198` family via `FUN_00164f9c`) | no | Forces an immediate I-frame on the encoder (the fast keyframe used by the project). (code) |
| 0x596/0x598/0x59a (1430/1432/1434) | OPTalk (claim/start/data) `FUN_00145310`/`FUN_00145364` | **yes** (audio out) | Two-way audio: 0x59a claim (`AudioFormat`.`EncodeType` e.g. G711_ALAW), 0x596 start, 0x598 data packets. (code) |
| 0x585/0x586 (1413/1414) | OPMonitor claim/start (`FUN_00142e1c`/`FUN_0014516c`) | **yes** (stream) | Live video claim. `OPMonitor.Parameter`: `Channel`, `StreamType` (`Main`/`Extra1`/`Sub`/`Extra`), `Action` (`Claim`/`Start`/`Pause`/`Continue`/`Stop`). The claim reply carries `NotEncryptMsgID` (the encryption-handshake list). `Pause`/`Continue` toggle `AVEnc.Encode[n].ExtraFormat[0].VideoEnable`. (code, tested via login handshake) |
| 0x590/0x591 (1424/1425) | OPPlayBack (`FUN_0015952c`/`FUN_00168384`) | **yes** (reads SD) | Record playback/download. (code) |
| 0x5a0/0x5a4/0x5a6/0x5a8/0xbbc | OPFileQuery / file list / OPCompressPic / OPBreviaryPic (`FUN_0016abdc` family) | no | Record and picture queries. (code) |
| 0x5a2 (1442) | OPLogQuery (`FUN_00161f40`) | no | `getlog.cgi`. Body `OPLogQuery` `{Type, BeginTime, EndTime, LogPosition}`; returns log records `{Position, Type, User, Data, Time}`. (code) |
| 0x5dc–0x5e2 (1500/1504/1506) | OPNetAlarm / alarm state (`FUN_0014acfc`/`FUN_0014aec0`) | mixed | 0x5dc arm/state, 0x5de clear, OPNetAlarm subscription. (code) |
| 0x5c0–0x5d0 (1472–1488) | user/group management (`FUN_0014ab54`, CmdsUserLogin) | **yes** | `usermanager.cgi`: 0x5c0 GetAllUser(USERS), 0x5c2 GetAllGroup(GROUPS), 0x5c4 AddUser, 0x5c6 ModifyUser, 0x5c8 DeleteUser, 0x5ca ModifyPassword, 0x5cc AddGroup, 0x5ce ModifyGroup, 0x5d0 DeleteGroup; 0x5be GetFullAuthoritylist. Bodies carry `User`/`Group` objects with `Password` (masked). (code) |
| 0x5f0/0x5f2/0x5f5 (1520/1522/1525) | OPSystemUpgrade / OPSendFile (`FUN_0015a4fc`/`FUN_0015a738`/`FUN_0015b9ac`) | **yes** | Firmware upgrade: 0x5f0 start, 0x5f2 send-file chunk, 0x5f5 run. Gated by `SysUpgrade` right. (code) |
| 2000 (0x7d0)/0x7d2/0x7d4/0x7e0/0x9e2 | OPVersionList/Req / OPCloudUpgrade* (`FUN_0015cf80` family) | **yes** | `cldupgrade.cgi`: cloud version query, OPCloudUpgradeStart/Stop/GetBurnProgress, OPCloudFileGetDownloadState. (code) |
| 0x61a..0x664 (1562..1636) | OPFTPTest / OPMailTest / OPForceIframe / OPSensor* / OPTimesSwitch / OPScaleTimesSwitch (`FUN_00147280`/`FUN_00164f9c`) | mixed | OPMailTest 0x664 (1636) sends a test email (**uses NetEmail creds**); OPFTPTest a test FTP upload; OPSensor* factory sensor control. (code) |
| 0x636 (1590) | OPTimeSettingNoRTC (`FUN_00131d4c`/`FUN_00135c74`) | **yes** | Set time on devices without RTC. (code) |
| 0x7dc/0x7de (2012) | OPConsumerProCmd (`FUN_001667d8`/`FUN_001667f8`) | **yes** | Consumer BLE/device bind: `Cmd`, `Arg1`, `Arg2`; add-device returns `DeviceID`. (code) |
| 0x7fe/0x7ff | OPDoorLockProCmd (`FUN_00166c84`) | **yes** | Door-lock: `SetConsSensorAlarm`, `SetTmpPasswd`, `RemoteUnlock`. X2C/R80: handler present but the Consumer.DoorLock configs are 607 on both (not a door-lock product). (code) |
| 0x868/0x869 | SetEncryptInfo `ExAbility` (`FUN_00136c8c`) | **yes** | Sets the encryption-ability flags (`ExAbility`, `ExAbilitySoft.AbilityMask/DeviceType`). On X2C `OnSetSystemAbility` can flip `Camera.WhiteLight.WorkMode`→`Intelligent` ("set to double light"). (code) |
| 0x84a/0x870/0x872 | ProducerInfo / hardware ability (`FUN_0013809c`) | mixed | Serves producer string; 0x872 `ProductTrail`/hardware ability. (code) |
| 0xdac/0xdad | OPFile (`FUN_00164f9c`→`FUN_00162454`) | **yes** | Generic file upload/remove under `/mnt/mtd/NetFile`, `/mnt/mtd/Flags`, `/home`, `/var/tmp/mmcblock0` (`FuncType`, `FileName`, `Path`, `Action`=`Remove`). Path-prefix allow-list is the only guard. (code) |
| 0x163e70→ | OPTelnetControl | **yes** | See below. (code) |
| 4000 (0xfa0)/0xfa2 | OPRemoteCtrl (`FUN_00163974`) | **yes** | `Type` (e.g. `ManuIntelAlarm` → writes `Alarm.IntellAlertAlarm` + runs the EventHandler), `msg`, `P1`, `P2`. The integration's manual siren uses this. (code) |

#### OPTelnetControl (`FUN_00163e70`) — security-relevant (code)

`admin`-only. Sub-commands via `TelnetCommand`: `GetSaftyCode`, `TelnetEnable`, `TelnetDisEnable`, with `EnableKey`.
The challenge/response derives a code from `/usr/bin/Squirrel/rs485/TelPubBase` and a **firmware-baked key fragment
that is shared across all devices of this family** (byte-identical on both XM530 builds and the Goke — it is *not* a
per-device key). `TelnetEnable` only removes the `/mnt/mtd/Log/9530Disable` flag file; `TelnetDisEnable` recreates
it. **Crucially, this does not start a shell on stock firmware: no `telnetd` binary or busybox telnet applet exists
in any stock image, and nothing else reads `9530Disable`.** The command is latent plumbing — see the full analysis
and the per-model table in section 2.2. `Ability.TelnetDebugMode` (readable, 100 on both cameras) reports whether
the feature flag is set.

#### Keepalive / encryption (code, tested)

- **1006 (0x3ee) KeepAlive** — session heartbeat; empty body, interval = login's `AliveInterval`. (tested: the
  integration relies on it.)
- **Encryption handshake:** plain login first; the client then claims OPMonitor (1413) with `DHParameter.RandomStrA`;
  if the camera answers with `NotEncryptMsgID`, later config messages are AES-encrypted while the listed ids stay
  plaintext (built in `FUN_00132014`/`FUN_0014516c`). X2C (2023 fw) does this; whether it actually encrypts depends
  on the handshake. (code; behaviour tested indirectly — `.108` answered the plain `SystemInfo` probe non-empty, so
  the integration kept it plaintext.)

### Info queries — message 1020 (0x3fc), family `FUN_00142cc0` (`getinfo.cgi`)

Body `{Name}` selects the info blob. Read-only. Names accepted (code): `SystemInfo`, `SystemInfoEx`, `StorageInfo`,
`WorkState`, `WorkDirectory`, `WifiAP`, `WifiRouteInfo`, `EncyptChipInfo`, `SystemEncryptCheckInfo`,
`SystemEncryptFullInfo`, `4GModuleState`, `4GInfo`, `NetIPTelnet`, plus a block of factory/test names
(`WifiCorrection`, `WifiCorrectionResult`, `FacTestCPUTemp`, `WifiGetEfuse`, `WifiSetEfuse`, `WifiBindConfigFile`,
`FacTestAIVolume`, `FacTestIrcut`, `SetMotorMirrFlip`, `RunIperfTest`, `LigtenReadyLed`, `WifiGetCaliData`,
`FlashWriteProtectedTest`, `CustomerFlowData`, `GetCloudCryNum`). Unknown name → Ret 102.

| Name | Returns |
|---|---|
| SystemInfo | (FUN_00138178) HardWareVersion, EncryptVersion, BuildTime, SoftWareVersion, SerialNo, ID, HardWare, VideoInChannel, VideoOutChannel, AudioInChannel, AlarmInChannel, AlarmOutChannel, TalkInChannel, TalkOutChannel, ExtraChannel, CombineSwitch, DigChannel, UpdataTime, UpdataType, DeviceRunTime, DeviceModel. (code, tested via integration) |
| SystemInfoEx | Extended variant of the above. (code) |
| StorageInfo | (FUN_00138aec, key `StorageManager`) array of partitions: PartNumber, PlysicalNo, Partition, DirverType, IsCurrent, LogicSerialNo, TotalSpace, RemainSpace, Status, New/Old Start/End times (source /proc/partitions). (code) |
| WorkState | (FUN_00139bb0) AlarmState { VideoMotion, VideoBlind, VideoLoss, AlarmIn, AlarmOut }. (code) |
| WorkDirectory | Recording directory layout. (code) |
| WifiAP / WifiRouteInfo | Scanned AP list / current router link (SSID etc. — treat as sensitive). (code) |
| EncyptChipInfo / SystemEncrypt* | Security-chip presence and challenge/response material (masked). (code) |
| 4GModuleState / 4GInfo | 4G modem state (none on these cameras). (code) |
| NetIPTelnet | Telnet/IP debug status. (code) |
| Fac*/Wifi*Efuse/… | Factory calibration and self-test hooks; several **write** efuse/calibration — not read-only despite the 1020 code. Do not send. (code) |

`Status.NatInfo` (code 1020 with that name, routed to `SysInfo` right) and `System.EnvMac` also answer here
(100/ok on both cameras, tested).

### Abilities — message 1360 (0x550), family `FUN_0012d4f8` (CmdsAbility)

Body `{Name}`. The dispatcher first checks if `Name` contains `SystemFunction` (→ the big flag blob), else matches
exact names. Accepted names (code): `SystemFunction`, `EncodeCapability`, `BlindCapability`, `MotionArea`,
`DDNSService`, `ComProtocol`, `PTZProtocol`, `TalkAudioFormat`, `MultiLanguage`, `MultiVstd`, `DeviceDesc`, `Camera`,
`SupportExtRecord`, `DimenCode`, `UartProtocol`, `QuestionDelivery`, `Encode264ability`, `GoToPosition` (gated
`HasFunc(0x3d)`), `Intelligent`, `HumanRuleLimit` (gated `HasFunc 0x47/0x95/0xf3`), `AudioEncodeType` (gated
`HasFunc(0x7d)`), `PTZcontrol`, `CameraDayLightModes` (gated `HasFunc(0xfe)`), `VencMaxFps`. Unknown → Ret 0x67=103.

Live results (tested): on **X2C** `DDNSService`→102, `GoToPosition`/`AudioEncodeType`/`CameraDayLightModes`→103,
`VencMaxFps`→183 (0xb7); all others 100/ok. On **R80** the same three (GoToPosition/AudioEncodeType/
CameraDayLightModes) →103 and VencMaxFps→103; the rest 100/ok (so R80 answers DDNSService, X2C does not).

| Ability name | Reports |
|---|---|
| EncodeCapability | Per-stream resolution/fps/bitrate ranges the encoder allows. (code, tested) |
| BlindCapability | Blind-detect support. (code, tested) |
| MotionArea | Motion grid dimensions. (code, tested) |
| PTZProtocol / ComProtocol / UartProtocol | Supported PTZ and serial protocol names. (code, tested) |
| TalkAudioFormat / AudioEncodeType | Two-way-audio codecs. (code; AudioEncodeType gated off on both) |
| MultiLanguage / MultiVstd | OSD/voice language list; video-standard list. (code, tested) |
| DeviceDesc | Device descriptor (model/vendor strings). (code, tested) |
| Camera | Image-pipeline capabilities (day/night, WDR, etc). (code, tested) |
| SupportExtRecord / Encode264ability | Extra-record support; H.264/H.265 encode ability. (code, tested) |
| Intelligent / HumanRuleLimit | AI-detection support; max rule regions/lines. (code, tested) |
| QuestionDelivery | Password-recovery security-question set. (code, tested) |
| PTZcontrol | PTZ control capability flags. (code, tested) |
| DDNSService | DDNS provider list (R80 only answers). (code, tested) |

#### SystemFunction sub-flags (`FUN_0012917c` X2C / `FUN_00151dd0` R80)

The blob is built flag-by-flag; each flag is emitted as `true` only when its gate passes (an unconditional emit, a
`HasFunc(n)` product-flag check, or a `/mnt/mtd/Flags/*` file test). A flag **absent** from a camera's reply means
its gate failed on that camera. Values below are live reads (tested); the gate is from the code where identified.
"-" = flag not present in that camera's reply.

Categories: **EncodeFunction, PreviewFunction, AlarmFunction, NetServerFunction, OtherFunction, CommFunction,
TipShow**.

##### AlarmFunction

| Flag | X2C | R80 | Gate (code) |
|---|---|---|---|
| AlarmConfig, NetAbort, NetAlarm, NetIpConflict, StorageFailure/LowSpace/NotExist, BlindDetect, LossDetect | true | true | unconditional |
| MotionDetect | true | true | `HasFunc(0x100)` |
| HumanDection | true | true | `HasFunc(0x39)\|0x47\|0xba\|0xdf` |
| MotionHumanDection | true | - | `HasFunc(0xa2)` |
| HumanPedDetection, PEAInHumanPed | X2C: PEAIn true, HumanPed -; R80: both true | | `HasFunc(0x47)` |

(Note: X2C reports `MotionHumanDection`; R80 reports `HumanPedDetection` — different human-detect generations.)

##### EncodeFunction

| Flag | X2C | R80 | Gate |
|---|---|---|---|
| DoubleStream, SnapStream | true | true | unconditional |
| SmartH264 | - | true | `HasFunc(0x16)` |
| SmartH264V2 | - | true | `HasFunc(0x33)` |

(So the X2C firmware does **not** advertise SmartH264/V2, while the R80 does.)

##### NetServerFunction

| Flag | X2C | R80 |
|---|---|---|
| NetDHCP, NetDNS, NetIPFilter, NetNTP, NetPMS, NetPMSV2, NetWifi, WifiModeSwitch, WifiRouteSignalLevel | true | true |
| NetMutlicast | false | false |
| NetAlarmCenter, NetDAS, NetDDNS, NetEmail, NetFTP, NetNat, NetRTSP, NetUPNP, OnvifPwdCheckout | - | true |

X2C advertises far fewer network services (no RTSP/UPnP/Email/FTP/DDNS/NAT/DAS); R80 advertises all. (tested)

##### OtherFunction (46 flags) — notable ones

| Flag | X2C | R80 | Meaning (code/app label) |
|---|---|---|---|
| SupportCameraWhiteLight | - | true | has a controllable white LED |
| SupportDoubleLightBoxCamera | - | true | dual-light (IR+white) box cam |
| SupportAlarmVoiceTips / …Type / …Interval | true | true | spoken alarm tips (EventHandler voice fields) |
| SupportCloseVoiceTip | true | true | can mute voice tips |
| SupportDetectTrack / SupportSetDetectTrackWatchPoint | true | true | AI tracking + home point |
| SupportPTZTour / SupportSetPTZPresetAttribute / SupportResumePtzState | true | true | PTZ tours, preset attrs, resume |
| SupportChangeLanguageNoReboot | true | true | live language switch |
| SupportTimeZone | true | true | time-zone config |
| SupportPWDSafety / SupportTextPassword / SupportAdminContactInfo | true | true | password-recovery, text pw, admin contact |
| SupportSetVolume / SupportSetInVolume | both / X2C-only | | speaker vol (both); mic vol (X2C only) |
| SupportSoftPhotosensitive / SupportDNChangeByImage | X2C: both; R80: DNChange only | | image-based day/night |
| SupportSwitchMaxRes | - | true | switchable max resolution (R80) |
| SuppportChangeOnvifPort / OnvifPwdCheckout(Other) | - | true | ONVIF port change (R80) |
| SupportOneKeyMaskVideo | - | true | one-key privacy blackout |
| SupportCfgCloudupgrade / SupportCloudUpgrade | true | true | cloud OTA |
| SupportFTPTest / SupportMailTest | - | true | OPFTPTest/OPMailTest usable (R80) |
| AlarmOutUsedAsLed | - | true | alarm-out pin wired to an LED |
| SupportPirAlarm | false | - | PIR (off on X2C, absent on R80) |
| SupportBT | true | true | Bluetooth present in fw |
| SupportWriteLog | true | true | log-to-flash |

`PreviewFunction.Talk` = true both; `CommFunction.CommRS485` true both, `CommRS232` R80 only; `TipShow.NoBeepTipShow`
true both. Full flag list with values is in `live/ab/SystemFunction.json` / `live27/ab/SystemFunction.json`.

### X2C vs R80 differences (summary)

- Message dispatch is the shared codebase; both expose the same code → handler map. Differences are gated by
  `HasFunc`/flags, not by missing handlers.
- R80 (2022 fw) advertises the full NetServer stack (RTSP/UPnP/Email/FTP/DDNS/NAT/DAS) and SmartH264/V2;
  X2C (2023 fw) hides most of them in SystemFunction even though the handlers exist.
- X2C adds `MotionHumanDection`, `SupportSetInVolume`, `SupportSoftPhotosensitive`, `SupportSmartAppHumanDetect`,
  `SupportConsumerPtzMirrorDirect`, `SupportDeviceInfoNew`; R80 adds `HumanPedDetection`, `SupportCameraWhiteLight`,
  `SupportDoubleLightBoxCamera`, `SupportSwitchMaxRes`, `SuppportChangeOnvifPort`, `AlarmOutUsedAsLed`,
  `SupportOneKeyMaskVideo`, `CommRS232`.

### Summary

- Covered: the full DVRIP message map (~70 message ids / OP names across 20 handler families), message 1020 info
  names (~25), message 1360 ability names (~24), and the SystemFunction flag blob (87 flags across 7 categories).
- Confidence: command/info/ability routing and gates are (code) from the X2C decompile (`FUN_00130788` and its
  handlers), cross-checked against R80. Ability/SystemFunction values and which ability names answer are (tested)
  from read-only reads of `.108` and `.27`. Login `DeviceType`/`SessionID` shape is (tested) via the integration.
- Resolved since the first pass: the full `OPPTZControl` Command set and Parameter fields (code, tested; see the
  command table), and the SystemInfo/StorageInfo/WorkState 1020 field layouts (code; listed in the 1020 section).
- Remaining read-only limits (each with the exact next step named inline): the MotionDetect Region bit→screen-column
  mapping (in the VDA library, not in Sofia) and the ONVIF `OnvifPwdCheckout` / empty-credential RTSP auth verdict
  (needs an on-camera auth test). Several 1020 factory-test names *write* hardware and were deliberately not sent.
- Surprising / security-relevant findings:
  - **72-hour admin lock:** an unprovisioned camera (admin, empty password) blocks admin login and cloud after ~72 h
    uptime unless the client is an NVR/PCT type (`OnLogin`, reads `System.AccRestoreTime`).
  - **Telnet unlock is inert on stock:** OPTelnetControl / TelnetDebug / netip_telnet exist, but no stock image ships
    a `telnetd`, so they cannot open a shell by themselves; the challenge key is a shared firmware constant, not a
    per-device key. See section 2.2.
  - **OPFile (0xdac)** is a general file put/delete into flash, guarded only by a path-prefix allow-list.
  - **Password recovery** (`SetNewPassword` via security question / email verify code) is reachable in the pre-login
    allow-list (codes 0x672/0x67c), i.e. before authentication.
  - **SetConfig 603 → 10 s auto-reboot** only for NVR/Mobile/XmEye/Xm030/DSS logins; `DVRIP-Web` gets the 603 without a reboot.
  - Encryption handshake exists (`NotEncryptMsgID`) but X2C `.108` answered plaintext in practice.


## 9. Goke G4-WR applicability

Scope note: the G4-WR (chip Goke GK7202V300, fw `000759LJ`, example IP 192.168.1.10) is **not** an XM530 Sofia
camera. Its main program is `/usr/bin/App` (build May 2022), not `Sofia`. But `App` is XM's own DVRIP server code
ported to the GK7202 SoC: it even prints `-------Sofia build time : %s %s-------` at start (code). So the DVRIP
wire protocol, the config model and most config names in this manual carry over. This section states how far.

### Protocol and model: same as Sofia

| Aspect | G4-WR | Sure |
|---|---|---|
| Transport, port 34567, packet header | identical; HA and `flash_ota` talk to it with the same client | tested |
| Login 1000, Sofia 8-char MD5 hash, SessionID | identical (same reader logs in and reads) | tested |
| LoginType strings | same set: `DVRIP-Web`, `-NVR`, `-Mobile`, `-XmEye`, `-Xm030`, `-DSS`, `-CGI`, ... | code |
| get 1042 / set 1040 / ability 1360 / OP* commands | same codes and shapes | tested (get/ability), code (set/OP) |
| Return codes: 100 ok, 607 unknown name, `[null]` value for an unsupported sub-key of a known top level | identical (bogus name → 607; `Alarm.AlarmOut` → 100 + `[null]`; `Camera.MotorCtrl` → 607) | tested |
| Authority table (`config:[%s] no authority check!`) with rights GeneralConfig / NetConfig / IPCCamera / AlarmConfig / EncodeConfig / RecordConfig / VideoConfig / Account | same mechanism and same right names | code |
| Config store `/mnt/mtd/Config/Json/<Top>`, gzip-compressed JSON, `<Top>.second` backup | identical (flash dump decompresses as Sofia's) | tested (flash dump) |

So section 1 (config system) and the per-field tables in sections 3-7 apply to the G4-WR at the DVRIP level
except where noted below.

### Which config groups the G4-WR answers (live reads, 2026-12-13)

| Group | G4-WR | Notes |
|---|---|---|
| Camera.* | supported | `Param`, `ParamEx`, `WhiteLight`, `ClearFog` answer; `MotorCtrl` → 607 (no motor, like X2C). `Param`/`ParamEx`/`WhiteLight` have the **same field shape and defaults** as Sofia (tested). |
| AVEnc.* / Simplify.Encode | supported | `VideoColor`, `VideoWidget`, `Simplify.Encode` answer. Same encode tree (`Encode`, `EncodeEx`, `SmartH264(V2)`, `EncodeStaticParam`, `DefinitionCfgTable`, `SystemAbnormalRebootCnt`). |
| Detect.* | supported | `MotionDetect`, `HumanDetection`, `BlindDetect`, `CarShapeDetection`, `DetectTrack`, `LossDetect` all present (stored tree + live). |
| Alarm.* | not supported | No `Alarm` tree on the device; `Alarm.AlarmOut` → 100 `[null]`. Alarm actions live in the `Detect.* EventHandler` blocks, as on Sofia. |
| NetWork.* | supported (mostly) | `NetCommon`, `NetNTP`, `RTSP` answer; `OnvifPwdCheckout` → 607 (not registered here, unlike R80). Stored tree adds `NetRTSP`, `Onvif`, `Multicast`, `CheckNetState`. |
| General.* | supported | `General`, `Location`, `AutoMaintain`, `PwdSafety`, `OneKeyMaskVideo`, `TimingSleep`, `ResumePtzState`, `DSTState`, `AppBindFlag` all present. |
| System.* | supported, smaller | Only `TimeZone`, `ExUserMap`, `GSensorConfig`, `FindDevice` stored. `System.TimeZone` answers. No `logLevel`/`ManageRemote`/`EnvMac`/etc. |
| Uart.* | supported | `PTZ`, `PTZPreset`, `PTZPattern`, `PTZTour`, `RS485`, `Comm` present (more than X2C). |
| Storage.* | supported | `StorageNotExist`, `Snapshot` answer (alarm-on-SD configs, as Sofia). |
| fVideo.* | supported | `Volume`, `OSDInfo`, `OsdLogo`, `GUISet`, `InVolume`, `VolumeIn`, `AudioSupportType`. |
| IPAdaptive.* | supported | `WorkParam`, `LastLoginDeviceIP` present (G4-WR registers these; X2C does not, R80 reports them 607). |

(Camera config field meanings, encode value sets, EventHandler layout, etc. are as in sections 3 (camera), 4 (encode) and 5 (EventHandler) — not repeated.)

### Differences that affect the manual's claims

- **Image path to hardware is different (code).** On XM530 Sofia, `Camera.Param`/`ParamEx` values go to a separate
  `isp` process over a SysV message queue (section 3 intro). The G4-WR is a GK7202 with Goke's own ISP; the
  day/night switch and the white/IR LEDs are driven by GPIO pins from a separate process, not by XM's `isp msgN`
  scheme (per `fw-addons/DEVELOPMENT.md`). So the
  **config fields and their meanings match, but the per-field "isp N" message numbers in section 3 are XM530-only**
  — the effect (e.g. `DayNightColor` mode, `IRCUTMode`, `WhiteLight.WorkMode`) is the same to the user, the
  internal delivery is not.
- **Goke-only Camera keys:** `Camera.DayLightNight`, `Camera.DayNightList`, `Camera.NightEnhance` exist in the tree
  but are `null` on this unit (tested, flash dump). `Camera.ParamEx` carries the same fields as Sofia
  (`Style`, `BroadTrends`, `LowLuxMode`, `PreventOverExpo`, `AutomaticAdjustment`, ...).
- **System.* is a reduced set** (above) — the system/log/remote configs in section 7 are largely absent.
- **No `OnvifPwdCheckout`** (607), though the stored NetWork tree lists an `Onvif` block.

### Security items (cf. section 2) on the G4-WR

The G4-WR carries XM's security surface almost unchanged (code, strings in `App`):

| Item | G4-WR | vs XM530 Sofia |
|---|---|---|
| AUTOSEARCH / "change ip by(mac)" broadcast (`DVRIP-AutoSearch`) | present | same handler |
| **Magic-port IP-filter-disable** sub-branch of that handler | **absent** (no "ip fileter"/"close ip" string) | X2C/R80 have it (admin-password-gated); G4-WR does not |
| OPTelnetControl `GetSaftyCode` encrypted-telnet unlock (`/usr/bin/Squirrel/rs485/`, `TelPubBase`, shared key fragment, withheld) | present, but **no `telnetd` in the Goke stock image** (busybox has no telnet applet; `/usr/bin` has none) → unlock is inert on stock, same as XM530 | **identical scheme and same hardcoded key fragment** as Sofia; both inert without an added daemon |
| OPFile / OPFileTrans / OPFileQuery flash file ops | present | same |
| Hardcoded XM cloud hosts: `access-{alc,dss,pms,rps}.secu100.net`, `caps.xmcsrv.net`, `mac.secu100.net`; DDNS `ip.3322.net`, `dynupdate.no-ip.com`, `hphwebservice.oray.net`, `myiplist.com`; OCX `secu-link.com` | present | same family; gated by `NetWork.DisableXmServerConn DisableAll` (`CXmCloud::Start` logs it) |
| Empty-admin-password → cloud (NAT/RPS) disabled | present (`---admin empty pwd, forbid NAT and RPS!`) | same |
| **72-hour admin-login lock** (`running time is over 72 hours`) and `System.AccRestoreTime` | **absent** (no such string) | X2C/R80 have it; G4-WR (older 2022 build) does not |

The telnet-unlock key fragment (a shared firmware constant, withheld) and the `GetSaftyCode` scheme are **byte-for-byte the same** as on the
XM530 cameras, confirming a shared XM codebase rather than independent implementations (code).

### Verdict

The config-level manual (sections 1, 3-8) **largely applies** to the Goke G4-WR, with these exceptions: no `Alarm.*`
tree, no `NetWork.OnvifPwdCheckout`, a reduced `System.*` set, a few Goke-only `Camera.*` keys (null here), and the
image settings reach a Goke ISP + GPIO instead of XM530's `isp` message queue (so the "isp N" numbers in section 3
are XM530-only; the user-visible effect is the same). The security section applies too, except the G4-WR **lacks**
the magic-port IP-filter-disable path and the 72-hour admin-login lock (it is an older 2022 build).

---

#### Summary
- Covered: DVRIP protocol/model equivalence, 11 config-group applicability rows, Goke-specific Camera keys, and the
  full security surface, for the GK7202V300 G4-WR running `/usr/bin/App` (XM DVRIP code, not Sofia).
- Confidence: ~18 (tested) from live read-only `get_config`/`get_ability` on .112 plus the decompressed flash-dump
  config trees; ~14 (code) from the `App` decompile/strings. No (unverified).
- Headline: `App` is XM's DVRIP server ported to the GK7202 — same login, session, return codes, authority table,
  config store and most config names and field shapes. So this manual is usable for the G4-WR at the config/command
  level.
- Security: same telnet-unlock scheme and **same hardcoded key fragment** as XM530 (shared codebase); same cloud
  hosts under the same `DisableXmServerConn` gate; **but no** magic-port IP-filter-disable and **no** 72h admin lock.
- Image pipeline differs (Goke ISP + GPIO LEDs), so section 3's internal "isp N" message numbers are XM530-only.
- No NEEDS-READ: live reads against .112 and the flash dump settled every point. I did not view or save any image.


## 10. Camera differences: X2C-WR vs R80X30-PQ

Both are XM530 + Sofia. This section is the consolidated diff between the two firmware
builds; per-field notes also appear in the config sections above.

| | X2C-WR | R80X30-PQ |
|---|---|---|
| Sofia build date | Jul 20 2023 | Jan 11 2022 |
| Sofia binary size | 3.79 MB | 4.97 MB |
| Registered configs (`CFG_REGISTER`) | 129 | 127 |

The older (2022) R80 build is the larger, more full-featured image: it exposes the complete
network-server and NVR/decoder surface. The newer (2023) X2C build is trimmed to an IPC core
and drops most of it, while adding a few small features. (code, tested)

### Capability flags (`SystemFunction`, live read)

`-` = the flag is absent from that build's `SystemFunction` tree (tested).

| Flag | X2C-WR | R80X30-PQ |
|---|---|---|
| NetServerFunction.NetRTSP | - | True |
| NetServerFunction.NetUPNP | - | True |
| NetServerFunction.NetNat | - | True |
| NetServerFunction.NetDDNS | - | True |
| NetServerFunction.NetEmail | - | True |
| NetServerFunction.NetFTP | - | True |
| NetServerFunction.NetDAS | - | True |
| NetServerFunction.NetAlarmCenter | - | True |
| NetServerFunction.OnvifPwdCheckout | - | True |
| EncodeFunction.SmartH264 / SmartH264V2 | - | True |
| CommFunction.CommRS232 | - | True |
| OtherFunction.SupportCameraWhiteLight | - | True |
| OtherFunction.SupportDoubleLightBoxCamera | - | True |
| OtherFunction.AlarmOutUsedAsLed | - | True |
| OtherFunction.SupportOneKeyMaskVideo | - | True |
| OtherFunction.SupportSwitchMaxRes | - | True |
| OtherFunction.SuppportChangeOnvifPort | - | True |
| OtherFunction.SupportWiFiNVRDevInfo | - | True |
| OtherFunction.SupportMailTest / SupportFTPTest | - | True |
| OtherFunction.SupportSetHardwareAbility | - | True |
| AlarmFunction.HumanPedDetection | - | True |
| AlarmFunction.MotionHumanDection | True | - |
| OtherFunction.SupportSmartAppHumanDetect | True | - |
| OtherFunction.SupportSoftPhotosensitive | True | - |
| OtherFunction.SupportSetInVolume | True | - |
| OtherFunction.SupportPTZDirectionControl | True | - |
| OtherFunction.SupportConsumerPtzMirrorDirect | True | - |
| OtherFunction.SupportDeviceInfoNew | True | - |
| OtherFunction.SupportRecMainOrExtUseMainType | True | - |
| OtherFunction.SupportPirAlarm | False | - |

(tested, both from live `get_ability SystemFunction`)

The two also name the person detector differently (`MotionHumanDection` on X2C,
`HumanPedDetection` on R80); this matches the different detection libraries (§4): X2C uses its
"TD" detector, R80 uses `Ped_Fdr_Create`. (code, tested)

### Configs registered on only one build (code)

Only on X2C-WR: `AlarmInfo`, `AVEnc.A3Encode`, `AVEnc.MultiLensJoin`, `AVEnc.QucikRecord`,
`AVEnc.VideoWidgetEx`, `Camera.ExposureArea`, `Camera.stabParam`, `Custom.RecordEncrypt`,
`Detect.DetectTrackDirection`, `ExtRecord`, `fVideo.OSDInfoV2`, `NetWork.NetCapsDomain`,
`NetWork.NetPubCfgDomain`, `NetWork.NetWifiDHCP`, `Ptz.GunBallLocate`, `Storage.MultiLensSplicing`,
`Storage.RecordStream`, `System.AccRestoreTime`, `System.logLevel`, `System.ManualCloseEth`,
`Uart.PTZControlCmd`, `WIFINVR.WifiTxPower`.

Only on R80X30-PQ: `Alarm.NetAlarm`, `Custom.CombineIpc`, `Custom.IndicatorLight`,
`Custom.PgsLeadScreen`, `Custom.PgsLightCtrl`, `IPAdaptive.LastLoginDeviceIP`,
`IPAdaptive.WorkParam`, `NetWork.AlarmServer`, `NetWork.CheckNetState`, `NetWork.IPAdaptive`,
`NetWork.Multicast`, `NetWork.NetDDNS`, `NetWork.NetEmail`, `NetWork.OnvifPwdCheckout`,
`NetWork.RTSP`, `NetWork.TranCommData`, `NetWork.Upnp`, `OEMcfg.Correspondent`,
`Onvif.DiscoveryMode`, `Onvif.ScopeInfo`.

### Configs answered on one and refused (607) on the other

Probed on both cameras; every live-answer difference favours R80 — no config returns a value on
X2C but 607 on R80. (tested)

| Config | X2C-WR | R80X30-PQ |
|---|---|---|
| NetWork.RTSP | 607 | value |
| NetWork.Upnp | 607 | value |
| NetWork.OnvifPwdCheckout | 607 | value |
| NetWork.NetEmail | 607 | value |
| NetWork.NetFTP | 607 | value |
| NetWork.NetDDNS | 607 | value |
| NetWork.AlarmServer | 607 | value |
| NetWork.CheckNetState | 607 | value |
| NetWork.Multicast | 607 | value |
| NetWork.TranCommData | 607 | value |
| Onvif.DiscoveryMode / Onvif.ScopeInfo | 607 | value |
| Alarm.AlarmOut | null | value |
| Alarm.NetAlarm | 607 | value |
| Detect.CarShapeDetection | 607 | value |
| General.OneKeyMaskVideo | 607 | value |
| General.TimingSleep | 607 | value |
| AVEnc.WanMonitorEncode | 607 | value |
| WIFINVR.SwitchDevInfo | 607 | value |
| Uart.Comm | 607 | value |
| Uart.PTZPreset | 607 | value |

### Command set (DVRIP dispatcher)

Both dispatchers (`FUN_00130788` X2C, `FUN_00148894` R80) share the full core command set:
login/logout/pre-login/recovery, config get/set (1040/1042), abilities (1360), PTZ (1400),
monitor/claim (1410/1413), talk (1430/1434), snapshot (1560), force-I-frame (1562),
file ops (3500), user/group management (1470-1488), net-alarm (1500/1504), OPMachine (1450).

R80 additionally handles a large block of NVR / decoder / multi-channel / WiFi-NVR command codes
absent from X2C: `0x8a2-0x8ac` (2210-2220), `0x8fc-0x92a` (2300-2346), `0x9c4-0x9ca` (2500-2506),
`0xbc6/0xbd6-0xbda` (3014/3030-3034), `0x80c/0x80d/0x810` (2060-2064), plus some decode/wifi
login/monitor variants (1403, 1421, 1433, 1435, 1451, 1563, 1573, 1643, 1661, 2009). (code)

X2C adds a small number not present on R80: `0x5f6` (1526), `0x623` (1571), `0x7d1` (2001),
`0x7dd` (2013), `0x828` (2088), `0x92f` (2351), `0xfbe` (4030). (code)

### Notable field / state differences

| Item | X2C-WR | R80X30-PQ | Marker |
|---|---|---|---|
| `System.TimeZone` registration default `timeMin` | -480 | -480 (identical in code; live values differ by user config only) | code |
| `Detect.BlindDetect` Level (live) | 1 | 4 | tested |
| `Detect.DetectTrack` (live) | ReturnTime 300, Sensitivity 2 | ReturnTime 60, Sensitivity 1 | tested |
| `Detect.HumanDetection` Sensitivity | used directly by the TD detector | ignored; detector takes sensitivity from `MotionDetect.Level` | code |
| `Detect.HumanDetection` ObjectType | no effect | selects person vs vehicle | code |
| Person detection + tracking together | both can be on | mutually exclusive (one turns the other off) | code |
| `AVEnc.SmartH264(V2)` | stored, never applied (HasFunc 0x16/0x33 off) | applied; runs on the R80 main stream | code, tested |
| White-light config (`Camera.WhiteLight`) | present | present but Brightness / MoveTrigLight.Level are stubs | code |
| `General.OneKeyMaskVideo` (privacy park) | absent (607) | present, needs the motor | code, tested |
| `General.TimingSleep` schedule | absent (607) | present | code, tested |

### Security-relevant differences (the important part)

Both builds carry the same core security surface: the `OPTelnetControl` telnet-unlock
(reads `/usr/bin/Squirrel/rs485/TelPubBase`, a firmware-baked key fragment byte-identical on both —
**but inert on stock: neither image ships a `telnetd`**, see section 2.2), DAS cloud login, pre-login
password recovery (`SetNewPassword` via 0x672/0x67c), the 72-hour admin lock, and the authority-table
gate. The deltas:

- **IP-filter-disable magic packet — X2C-WR only.** The broadcast IP-search handler
  (`CIPSearch::DealMsg`) on X2C has an extra branch: when the request's `HttpPort` == 29781
  (0x7455) and `TCPPort` == 29782 (0x7456), it sets `NetWork.NetIPFilter.Enable` = false. It is
  guarded by an admin MD5 password check (a second one, on top of the check that gates the IP
  change itself), so it is a password-gated recovery path, not an unauthenticated bypass. R80's
  handler has the change-IP-by-MAC path but **no** filter-disable branch (`"need close ip fileter"`
  string and the 0x7455/0x7456 constants are absent). (code)
- **`netip_telnet` link-control telnet route — X2C-WR only.** X2C has a second telnet-enable path
  via the cloud/relay link-control message (`linktype` = `service_enable_switch` / `netip_telnet`),
  authenticated by the XM cloud session rather than a local login; the string is absent on R80, which
  only has `OPTelnetControl`. Like the others it is inert on stock (no `telnetd` to run). (code)
- **Extra hardcoded cloud/factory hosts — R80X30-PQ only.** R80 contains literal hosts that no
  config field controls: `logsvr.xmcsrv.net`, `mac.secu100.net`, `xmcloud.xmsecu.com`, and a
  factory SOAP server at a fixed IP (121.43.188.x). None of these strings appear in the X2C binary.
  Both builds share the generic `secu100.net` / `umeye` / `xmeye` cloud infrastructure and the
  `NetWork.DisableXmServerConn` config. Note that gate is ineffective over DVRIP: the stored value is
  `DisableAll=true` on both (live), but the cloud code reads the registered default (`false` on both),
  so the relay client runs anyway — see section 2.4. (code, tested)
- **Larger network-server attack surface on R80.** Because R80 answers RTSP, UPnP, ONVIF
  (incl. `OnvifPwdCheckout` and changeable ONVIF port), FTP, email, DDNS, NAT and the alarm
  server, it exposes more listening/outbound services than X2C, which refuses all of them (607).
  R80 also self-reboots under connection load (`NetWork.CheckNetState`: ≥80 established TCP
  connections for 900 s), a DoS-relevant behaviour X2C lacks. (code, tested)

### Summary

- The 2022 R80X30-PQ is a superset build: full NetServer stack (RTSP/UPnP/ONVIF/FTP/email/DDNS/
  NAT/alarm-center), SmartH264, white-light + double-light, NVR/decoder command block, and extra
  hardcoded XM cloud/factory hosts. The 2023 X2C-WR is a trimmed IPC build that refuses all of
  that over DVRIP (607) and advertises none of it in `SystemFunction`.
- Security deltas: the broadcast **IP-filter-disable magic packet (29781/29782)** (admin-gated) and
  the **`netip_telnet`** second telnet route (cloud-session gated) are **X2C-only**; the extra
  **hardcoded cloud/factory hosts** and the **wider network-server surface + connection-load
  self-reboot** are **R80-only**. The shared telnet-unlock scheme (`OPTelnetControl` + baked key)
  is identical on both — and inert on both, since neither stock image ships a `telnetd`.
- X2C adds a handful of newer features (SmartApp human detect, soft-photosensitive, in-volume set,
  PTZ-direction control, new device-info); R80 lacks them.
