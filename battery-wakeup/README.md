# Local battery-camera wakeup (experimental reference)

Related: [#107](https://github.com/dbuezas/icsee-ptz/issues/107) and [#50](https://github.com/dbuezas/icsee-ptz/issues/50).

Tested **method**, not a firmware modification: two G4-EA_GK7202V300_S38 cameras running
`V1.01.LITEOS.000729MG.00000.030007.00000` can be woken through a local TCP standby server
while they sleep. The original deployed server (0.4.4) has worked with both cameras in Home Assistant.
It is independent of the iCSee-PTZ integration and does not keep a DVRIP client awake.

This contribution is a refactored, anonymized reference app derived from the observed protocol. Its
core frames, session handling and optional JPEG reassembly have offline tests, but **the refactored
app has not yet been installed and hardware-tested**. The advanced implementation is not a copy of
the deployed DietPi receiver; it is a candidate for moving the same architecture into the app.
No device-specific serial, packet capture, private key, credentials or actual LAN address is included.

## Basic — wakeup only

1. Run the server on the Home Assistant host (the reference app below), or a trusted Linux host.
2. Restrict its TCP 6612 listener to the trusted camera LAN/router. Never port-forward it to the WAN.
3. Set static DHCP leases for owned cameras, and configure their **private** 16-byte M1 identifiers.
   These are the bytes in the registration frame at `[12:28]`; first check whether the device's
   serial from the official device information matches. If it does not, obtain the field from your
   own private LAN capture. Never publish raw registration frames.
4. Redirect only outbound camera TCP 6612 to the local listener. The cameras initiate their
   own connections; an active stream is not required.
5. Press an HA button/shell command that creates a one-shot local file in `/share/icsee-wakeup/`
   with the configured alias as its filename. The server deletes the file after reading it.
   No cloud-service credential or camera firmware flash is necessary for the wake path.

### Local HA App installation (candidate)

Copy this directory into Home Assistant's local Apps directory (e.g. `/addons/battery-wakeup`),
reload the app store, select **iCSee battery wakeup (experimental)**, and configure its options.
It is not installed automatically by HACS. If using the previous standalone wakeup service on
TCP 6612, stop it before testing this replacement; do not bind two servers to that port. Keep a
backup of the old working service and router rules. The example uses the host network for the
optional advanced capture; basic mode opens no packet socket and makes no firewall changes.
Basic standalone mode also runs without an HA App or packet-capture privileges:

```sh
python3 server.py --config /private/path/options.json --trigger-dir /private/path/triggers
```

Use [options.example.json](options.example.json) as a template. Replace `REPLACE_WITH_16_ASCII_BYTES`
with your own private 16-byte identifier; `camera_a` is a local alias, not a serial. The sample
IP addresses are documentation placeholders, not actual LAN settings. Start in `advanced: false`.

For HA, a fixed per-camera shell command can be used as the action of a template button or script:

```yaml
shell_command:
  wake_camera_a: 'touch /share/icsee-wakeup/camera_a'
```

After the app starts, the trigger directory exists; create the HA shell command and reload YAML as
appropriate. Keep its aliases fixed. This responds only to the local button, never to an automatic
periodic wake request. The camera may take several seconds to expose its DVRIP/stream ports.

### OpenWrt example (Basic)

Replace all example addresses/interfaces with your own trusted camera LAN, camera IP and server IP.
Do not apply blindly. The source-IP allowlist and exclusion of local destinations are important:
redirection of **all** cloud ports or DNS names is not required and may break other functions.
The postrouting masquerade matters if router, camera and HA share the same LAN.

```nft
table ip icsee_wake {
    chain pre {
        type nat hook prerouting priority -105; policy accept;
        iifname "br-lan" ip saddr 192.0.2.10 ip daddr != 192.0.2.0/24 tcp dport 6612 counter dnat to 192.0.2.20:6612
    }
    chain post {
        type nat hook postrouting priority 99; policy accept;
        ip saddr 192.0.2.10 ip daddr 192.0.2.20 tcp dport 6612 ct status dnat counter masquerade
    }
}
```

Use `nft -c -f <file>` before applying on an nftables/OpenWrt router. Add only owned cameras to
this rule; optionally match their MAC addresses as well. If the camera already has a connection,
wait for a fresh standby connection (or restart it deliberately). Remove the test table with
`nft delete table ip icsee_wake`. Persist only the verified rule via your router's own supported
configuration mechanism. This example does not block unrelated traffic. Other routers may offer
an equivalent destination NAT; DNS rewrites alone only work when a suitable name is actually used
and the camera queries that DNS resolver.

### Observed standby protocol (TCP 6612)

These are observed frame sizes from this firmware, not a claim about all XM models.

| Camera frame | Exact size | Server handling |
|---|---:|---|
| `M1GQ` | 60 | Validate the allowlisted identifier `[12:28]`; keep the current connection's tag `[47:60]` (13 bytes); reply `M1GP`. |
| `M1RQ` | 84 | Reply `M1RP` with the same identifier. |
| `M1HB` | 64 | Mark this connection and tag current. No separate reply was needed. |

`M1GP` has 52 bytes and `M1RP` 48 bytes in the working version; see [wake_protocol.py](wake_protocol.py)
for the observed response byte layout. For wakeup send `M1WQ` on the most recent heartbeat-bearing
connection (expire after 180 s). **The important discovery is that 13 bytes from this registration,
not a stale packet or only nine bytes, go into offsets `[15:28]` of a 64-byte wake request.** Bytes
`[0:15]` are the observed common prefix (the last three are `@xm` on both tested units); bytes
`[28:64]` are zero. The first 12 bytes and common three-byte suffix were checked against our running
source; the private per-camera template bytes are superseded by the new session field. No stored
wake packet from either real camera is used in this reference implementation.

```python
wake = (bytes.fromhex("4d315751100030303030303040786d") + registration[47:60]).ljust(64, b"\x00")
```

The identifier is an allowlist selector, **not an authentication secret or sufficient security boundary**.
Use trusted local networking and restrict the listener at the router. Do not expose it on the internet.
A local wake request does not automatically grant authenticated access to the camera's DVRIP interface.

## Advanced — alarm images and events (optional)

The previously deployed solution used an independent passive receiver on a DietPi. When PIR motion wakes the
camera it starts an outgoing upload using TCP 80/6502 (observed on both cameras). We duplicated only the
relevant outbound packets on the router, reassembled their TCP streams, selected the largest complete
JPEG (not the first 160×120 preview), and supplied the recent 640×360 alarm image and event to HA.
The original cloud connection remained unchanged. This works without holding a permanent DVRIP alarm
connection open. `NetWork.AlarmServer` returned command failure on both cameras, so that config was not used.

The optional [alarm_receiver.py](alarm_receiver.py) is a new candidate for putting this on **the same server**
as the basic wakeup function. It uses a passive Linux `AF_PACKET` socket, source-IP and destination-port
allowlists, bounded per-flow TCP reassembly (overlap/retransmission and out-of-order data), JPEG decoding,
and a short per-camera burst window to choose the largest image. It writes one latest image per camera to
`/share/icsee-alarm/<alias>.jpg` and optionally sends metadata to a local HA webhook. It does not write
packet captures, forward packets, transmit raw packets, or change the host firewall.

**Do not enable mirroring into a routed HA host until safe packet discard/isolation is independently verified.**
Duplicated packets still carry their original external IP destination. A receiving host that routes or forwards them
can re-inject them toward the internet. Our working DietPi setup has a receive-side rule that drops those copies
before routing. For HA use a dedicated isolated non-routed mirror interface or an equivalently verified drop filter
administered by the network/host owner. Do not assume disabling routing inside a container changes the HA OS host.
We have not live-tested this advanced path on HA OS yet. Leave the existing receiver in place until the new one
is validated. The optional capture requires Linux packet socket access (`NET_RAW`); if your Supervisor removes the
default capability, advanced users can explicitly add `privileged: [NET_RAW]` to the local app manifest and rebuild.
Basic does not require that capability. Never disable protection mode or grant broad privileges merely to make it work.

Example additional temporary OpenWrt mirror rule, only after configuring and verifying the isolated receiver:

```nft
table ip icsee_alarm_mirror {
    chain pre {
        type filter hook prerouting priority -150; policy accept;
        iifname "br-lan" ether saddr 02:00:00:00:00:10 ip saddr 192.0.2.10 ip daddr != 192.0.2.0/24 tcp dport { 80, 6502 } counter dup to 192.0.2.30 device "br-lan"
    }
}
```

All IPs/MACs in this example are synthetic. Replace with explicit owned-camera filters and the isolated mirror
receiver appropriate to your topology. The original packet is not altered by `dup`. Remove with
`nft delete table ip icsee_alarm_mirror`. Do not redirect all camera traffic to the receiver.

When, and only when, the mirror is safely isolated:

- Set `advanced: true`, `mirror_isolated: true`, `capture_interface` to the exact receive interface, and `lan_cidr`
  and each camera's `ip` to the actual local values. Capture is off unless these are explicitly configured.
- Optional `ha_webhook_url`: create a local-only, secret HA webhook in an automation; store the URL in the
  app's private options, not in this repo. The server accepts only a local HA address and never follows redirects.
  Metadata contains alias, dimensions and private local file path; no photo is sent outside HA. Expose a latest
  image only through your usual authenticated HA camera/notification setup; never put private camera images
  into a public web directory. If no webhook is set, the latest JPEG still saves locally.
- Test with a controlled PIR event and check the receiver reports image dimensions. Ordinary wakeups and generic
  TCP standby heartbeats are not considered alarm events. On other firmware or encrypted uploads this parser
  may not work; classify it as unverified, not a generic cloud decoder.

## Beta 5.3.0-b1 feedback, 29 December 2026

Both owned cameras were tested via the beta integration and read back independently via authenticated DVRIP:

| Feature | Camera A | Camera B |
|---|---|---|
| PIR switch `Alarm.PIR[0].Enable` | false → true → false | false → true → false |
| PIR sensitivity | 5 → 3 → 5 | 5 → 3 → 5 |
| New night visibility light `Dev.LP4GLedParameter.Type` | 2 → 1 → 2 | 2 → 1 → 2 |
| Battery | HA 98%, native 98% | HA 95%, native 95% |
| WLAN | HA 61%, native 62% (different sample times) | both 66% |

The old generic day/night select switched the sensor into color but did not reliably turn on the physical white
LED at night. The beta now changes the correct native Type field; physical LED illumination will be verified at
night on 29 December separately. Brightness and contrast from the original integration were read back, but no
useful optical changes were measured under our nighttime test conditions (brightness reproduced on both).

## Tests and limitations

```sh
python -m pip install Pillow
python test_reference.py -v
```

The reference tests use synthetic IDs/registration tags, loopback TCP and generated non-private JPEGs. They test
frame sizes, current-session wake, unknown IDs, split/retransmitted TCP data, incomplete images, largest-image
selection, source/port filtering and local atomic file output. The code only opens real packet capture when advanced
is explicitly enabled. To reproduce hardware verification, install into a separate test environment where TCP 6612
is not in use, configure your own device identifiers privately, and first test Basic. An HA container build and live
validation of this new advanced implementation remain pending. The existing wakeup and DietPi alarm receiver
are the actual field-tested implementations; this is a reference contribution for review, not a production replacement.
