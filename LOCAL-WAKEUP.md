# Local wake-up of battery cameras

A sleeping battery camera keeps one small connection open to the ICSee cloud (TCP port 6612). The app wakes the camera
through it. If your router redirects that connection to Home Assistant, the integration can wake the camera itself,
without the cloud. The camera's firmware is not changed.

[@renurios](https://github.com/renurios) found out how this works and wrote the first version
([#108](https://github.com/dbuezas/icsee-ptz/pull/108)). It is known to work on the G4-EA_GK7202V300_S38. Other battery
cameras may use a different protocol.

**The iCSee app can no longer wake the camera** while the redirect is on, and shows it as offline when you are away from
home. It works again while the camera is awake, or after you remove the redirect.

If you need both, @renurios has a separate experimental server that also forwards the connection to the iCSee cloud:
[icsee-hybrid-wakeup](https://github.com/renurios/icsee-hybrid-wakeup). Use it instead of the *Local wake-up* option, not
together with it. It is not part of this integration, so please ask about it there.

## Setup

1. Give the camera and Home Assistant fixed IP addresses in your router.
2. Redirect the camera's outgoing TCP port 6612 to Home Assistant, port 6612 (example below). Do not open port 6612 to
   the internet.
3. In Home Assistant, open the camera's options (`Settings -> Devices & services -> ICSee PTZ`, the gear of the camera)
   while the camera is awake, and turn on **Local wake-up**.
4. The camera moves to Home Assistant at its next new connection. If it does not after a few minutes, restart the camera.

The camera now has a **Wake up** button. It is ready when the camera is asleep and connected to Home Assistant. A press
waits up to 30 seconds, until the camera takes the login.

If the camera sleeps while Home Assistant starts, the integration wakes it once to read its settings. Apart from that,
only the button wakes it.

Home Assistant in Docker needs host networking, or port 6612 published. Only one program can use the port, so stop any
other wake-up server first.

### Example for OpenWrt

Replace the addresses: `192.0.2.10` is the camera, `192.0.2.20` is Home Assistant and `192.0.2.0/24` is your network.
The second chain is needed when the camera and Home Assistant are in the same network.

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

Check it with `nft -c -f FILE`, load it with `nft -f FILE`, and remove it with `nft delete table ip icsee_wake`. It is
gone after a restart of the router, unless you add it to the router's own configuration.

## Protocol

As seen on two G4-EA_GK7202V300_S38 with firmware `V1.01.LITEOS.000729MG.00000.030007.00000`. The camera opens the
connection. Bytes 12 to 27 of each of its messages are its serial number, the same one the integration uses.

| From the camera | Bytes | Answer |
|---|---:|---|
| `M1GQ` (register) | 60 | `M1GP`, 52 bytes. Bytes 47 to 59 of the registration are a tag for this connection. |
| `M1RQ` | 84 | `M1RP`, 48 bytes |
| `M1HB` (heartbeat) | 64 | None. The camera can be woken now. |

To wake the camera, the server sends `M1WQ`, 64 bytes: a fixed start (15 bytes), the 13-byte tag from the latest
registration on this connection, and zeros. A tag from an older connection does not work. The exact bytes are in
[`wake_protocol.py`](custom_components/icsee_ptz/wake_protocol.py).

The serial number only selects the camera, it does not prove who is connecting. The server accepts only cameras with the
option on, sends nothing except these answers, and never sees the camera's password.
