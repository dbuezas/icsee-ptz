# XM530 only: makes room in /usr. Sourced by ../build.sh after /usr is unpacked (TREE, HERE set). README.md, "Making room".
# KEEP_LANG: voice prompts to keep: "all", or one language (basenames ending in _<lang>), because the stock /usr
# nearly fills the partition and some add-on sets do not fit with all of them. Empty ("") removes all.
KEEP_LANG=${KEEP_LANG-english}
# CLEAN=1 also removes stock extras nothing on the camera uses (factory test tools, the R80X30-PQ's debug daemon and its
# old port-80 web page, USB-camera modules). Each path is removed only if this model has it.
CLEAN=${CLEAN:-0}
# REPLACE_VOICE=female|male replaces the English prompts with shorter ones of mine (voices/<female|male>/, about 90 KB less).
# Needs KEEP_LANG=english (the default) and a camera set to English. Empty: the stock prompts.
REPLACE_VOICE=${REPLACE_VOICE:-}
CLEAN_PATHS="bin/debug sbin/iperf-arm sbin/WifiTest_iw lib/modules/modules_uvc web"
V="$HERE/xm530/voices"
M="$TREE/share/music"
if [ -d "$M" ]; then
  # Stock prompts come as NAME.pcm (Chinese) plus NAME_<lang>.pcm translations. Remove only translations of a prompt:
  # NAME_<other lang> when NAME.pcm exists, and NAME.pcm when NAME_$KEEP_LANG.pcm exists. Files with no translation
  # (the alarm siren xiaojiaojingbao, motiondetect, index.pcm = the language list, ...) stay.
  if [ -z "$KEEP_LANG" ]; then
    rm -f "$M"/*.pcm
  elif [ "$KEEP_LANG" != all ]; then
    drop=""   # decide on the full list first, then delete, so the order of the files does not matter
    for f in "$M"/*.pcm; do
      [ -f "$f" ] || continue
      n=$(basename "$f" .pcm)
      case "$n" in *_"$KEEP_LANG") continue ;; esac
      if [ "${n%_*}" != "$n" ] && [ -f "$M/${n%_*}.pcm" ]; then drop="$drop $f"     # NAME_<other lang>
      elif [ -f "$M/${n}_$KEEP_LANG.pcm" ]; then drop="$drop $f"                   # NAME.pcm, translated
      fi
    done
    [ -z "$drop" ] || rm -f $drop
  fi
  if [ -n "$REPLACE_VOICE" ]; then
    [ -d "$V/$REPLACE_VOICE" ] || { echo "ERROR: no voice '$REPLACE_VOICE' (no voices/$REPLACE_VOICE/)"; exit 1; }
    [ "$KEEP_LANG" = english ] || { echo "ERROR: REPLACE_VOICE needs KEEP_LANG=english"; exit 1; }
    cp "$V/$REPLACE_VOICE"/*_english.pcm "$M/"; echo "voice: $REPLACE_VOICE ($(ls "$V/$REPLACE_VOICE" | grep -c pcm) prompts)"
  fi
  ln -sf /mnt/mtd/NetFile/customAlarmVoice.pcm "$M/customAlarmVoice.pcm"   # extraction breaks this symlink
fi
if [ "$CLEAN" = 1 ]; then
  for p in $CLEAN_PATHS; do
    [ -e "$TREE/$p" ] || continue
    rm -rf "${TREE:?}/$p"; echo "clean: removed /usr/$p"   # intentional: only the listed stock extras, inside the work copy
  done
fi
