#!/bin/sh
# full-frame-rate: run from xm_autorun.sh at boot, before App starts (AppRun.sh waits 8 s). Puts a copy of the product's
# capture config with a higher sensor frame rate over the stock one, in RAM only (bind mount): no flash is written.
# Remove this folder from the SD (or the line in xm_autorun.sh) and reboot to undo.
D=/var/tmp/mmcblock0/full-frame-rate
J=/usr/jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json
LOG=/var/tmp/mmcblock0/sdtelnet.log
cp "$D/LIBXMCAP.json" /var/full-frame-rate.json && mount -o bind /var/full-frame-rate.json "$J" &&
	echo "$(date): full-frame-rate: $(grep -o '"ispFrameRate":[^]]*]' $J)" >> $LOG ||
	echo "$(date): full-frame-rate: FAILED, stock config" >> $LOG
