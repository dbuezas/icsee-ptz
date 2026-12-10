# faster-wifi-reconnection add-on

Makes a camera that needs many tries to join the WiFi retry about 4 times as often, and logs what
`wpa_supplicant` does, to find out why.
Some builds (the R80X30-PQ's `wpa_supplicant` v2.6) have no `-f` log file option, so this add-on puts a small script in
place of `/usr/sbin/wpa_supplicant` and moves the real program to `/usr/lib/faster-wifi-reconnection/wpa_supplicant`.

- Each start runs the real program with `-d -t` (debug, timestamps) and appends its output to `/var/tmp/wpa.log`,
  with a header line per start (date, uptime, arguments).
- The log is in RAM (gone after a reboot) and rotates: at 300 KB it becomes `wpa.log.1` and a new one starts. So the
  newest 300-600 KB are always there, including the join that finally worked, and RAM use stays capped.
- **Fast retry** (`wpawatch.sh`, always on, also after 30 minutes): `wpa_supplicant` 2.6 waits a fixed 10 s for the
  router's first key message after joining, then adds a growing penalty (10, 20, 30 s ...). On the R80X30-PQ most
  joins never get that message, so each try took about 20 s. The watcher sends `SIGHUP` (reload: drop the try, forget
  the penalty, scan and join again) when a join gets no key message within 1 s, or when the network is
  temp-disabled. Once connected it does nothing, so a working connection is never touched.
- **Short scans**: `wpa_supplicant` runs on a copy of its config in RAM (`/var/tmp/wpa.run.conf`, root only, as it
  holds the WiFi key). The channel the network was found on is noted, and each retry reloads with that one channel
  only (`scan_freq`): about 0.1 s of scanning instead of 1.8 s. Every 10th retry, and whenever the learned channel
  shows nothing for 3 s, it scans all channels again, and each start of `wpa_supplicant` begins with a full scan, so
  a new router or channel is found by itself. Nothing is pinned in the camera's own config.
- For the first 30 minutes the atbm driver log is raised too (MGMT + STA) and the kernel log is moved into
  `/var/tmp/drv.log` (1 MB cap) on each start.
- `-K` is never passed, so the WiFi key is not written to the log.
- Only one copy ever runs. `wlandaemon` restarts `wpa_supplicant` on every WiFi retry and stops the old one by its
  command name, so the script starts the real program under the plain name `wpa_supplicant` (through `PATH`), with
  no shell of its own left around it. It also kills the copy it started before (the only ones ending in `-d -t`).

```sh
TELNET_PASS=... ./build.sh OFFICIAL_all.bin telnet faster-wifi-reconnection
telnet <camera-ip>   # then: cat /var/tmp/wpa.log
```
