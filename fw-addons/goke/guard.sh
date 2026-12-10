# usrflash guard: run by xm_autorun.sh (SD) at every boot, before App starts. Needs nothing from /usr.
#   maint    exists: App is not started (a sleeping stand-in is bind-mounted over /usr/bin/App), and the hardware
#            watchdog is fed here while /var/feed exists (App normally feeds it; without it the camera resets).
#   pending  exists: dead-man switch. If /usr is already the stock one (CRC), pending is deleted. Otherwise, unless
#            pending is deleted within 600 s, the stock /usr (usr_orig.bin) is burned back with the vendor upgrader
#            (/bin/upgrader, in romfs: it unlocks the flash and reboots). Works with no WiFi and a broken /usr.
U=/var/tmp/mmcblock0/usrflash
L=$U/guard.log
ORIG_CRC=3ea6f401
if [ -f $U/maint ]; then
	printf '#!/bin/sh\nwhile :; do sleep 3600; done\n' > /var/noapp && chmod 755 /var/noapp &&
		mount -o bind /var/noapp /usr/bin/App && echo "$(date): maint: App blocked" >> $L
	touch /var/feed
	( while [ -f /var/feed ]; do
		devmem 0x12030C00 32 0x1ACCE551; devmem 0x1203000C 32 1; devmem 0x12030C00 32 0; sleep 5
	  done ) &
fi
if [ -f $U/pending ]; then
	if /var/tmp/mmcblock0/telnetd xfer sum /dev/mtd2 | grep -q "crc32 $ORIG_CRC"; then
		rm -f $U/pending; sync; echo "$(date): /usr is stock, pending cleared" >> $L
	else
		echo "$(date): pending: dead-man armed, 600 s" >> $L
		( sleep 600
		  [ -f $U/pending ] || exit 0
		  echo "$(date): dead-man: burning stock /usr" >> $L; sync
		  cp $U/usr_orig.bin /var/usr_orig.bin && cd /var && /bin/upgrader file /var/usr_orig.bin 1 1 1 1 >> $L 2>&1 ) &
	fi
fi
