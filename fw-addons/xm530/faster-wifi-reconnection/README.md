# faster-wifi-reconnection add-on

For a camera that needs many tries to join the WiFi (the R80X30-PQ): it retries about 4 times as often, and logs what
`wpa_supplicant` does. Once connected it does nothing, so a working connection is never touched.

```sh
TELNET_PASS=... ./build.sh OFFICIAL_all.bin telnet faster-wifi-reconnection
telnet <camera-ip>   # then: cat /var/tmp/wpa.log
```

- **Fast retry:** `wpa_supplicant` 2.6 waits a fixed 10 s for the router's first key message after joining, then adds
  a growing penalty (10, 20, 30 s ...). On the R80X30-PQ most joins never get that message. A watcher
  (`wpawatch.sh`) reloads `wpa_supplicant` (`SIGHUP`: drop the try, forget the penalty, scan and join again) when a
  join gets no key message within 1 s, or when the network is temp-disabled.
- **Short scans:** each retry scans only the channel the network was last found on (about 0.1 s instead of 1.8 s).
  Every 10th retry, whenever that channel shows nothing for 3 s, and at each start of `wpa_supplicant`, it scans all
  channels, so a new router or channel is found by itself. Nothing is pinned in the camera's own config.
- **Logs** (RAM, gone after a reboot): `/var/tmp/wpa.log` (debug output with timestamps, a header line per start;
  rotates to `wpa.log.1` at 300 KB). In the first 30 minutes after boot the atbm driver log is raised too
  (MGMT + STA), and each start moves the kernel log into `/var/tmp/drv.log` (1 MB cap). The WiFi key is never logged (no `-K`).

## Internals

- The R80X30-PQ's `wpa_supplicant` v2.6 has no `-f` log file option, so a script takes the place of
  `/usr/sbin/wpa_supplicant` and the real program moves to `/usr/lib/faster-wifi-reconnection/wpa_supplicant`. Each
  start runs it with `-d -t` and appends its output to the log.
- It runs on a copy of its config in RAM (`/var/tmp/wpa.run.conf`, root only, as it holds the WiFi key); the
  channel limit is `scan_freq` in that copy.
- Only one copy ever runs. `wlandaemon` restarts `wpa_supplicant` on every WiFi retry and stops the old one by its
  command name, so the script starts the real program under the plain name `wpa_supplicant` (through `PATH`), with
  no shell of its own left around it. It also kills the copy it started before (the only ones ending in `-d -t`).
