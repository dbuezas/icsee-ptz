# faster-wifi-reconnection add-on

For a camera that needs many tries to join the WiFi (the R80X30-PQ): it retries about 4 times as often, and logs what
`wpa_supplicant` does. Once connected it does nothing, so a working connection is never touched.

```sh
TELNET_PASS=... ./build.sh OFFICIAL_all.bin telnet faster-wifi-reconnection
telnet <camera-ip>   # then: cat /var/tmp/wpa.log
```

- **Fast retry:** stock, each failed try costs 10 s or more, plus a growing penalty. On the R80X30-PQ most joins
  fail that way. The add-on starts a new try when a join gets no key message from the router within 1 s, or when the
  network is temp-disabled.
- **Short scans:** each retry scans only the channel the network was last found on (about 0.1 s instead of 1.8 s).
  Every 10th retry, whenever that channel shows nothing for 3 s, and at each start of `wpa_supplicant`, it scans all
  channels, so a new router or channel is found by itself. Nothing is pinned in the camera's own config.
- **Logs** (RAM, gone after a reboot): `/var/tmp/wpa.log` (debug output with timestamps, a header line per start;
  rotates to `wpa.log.1` at 300 KB). In the first 30 minutes after boot the atbm driver log is raised too
  (MGMT + STA), and each start moves the kernel log into `/var/tmp/drv.log` (1 MB cap). The WiFi key is never logged (no `-K`).

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#faster-wifi-reconnection).
