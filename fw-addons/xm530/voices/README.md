# Shorter English voice prompts

The camera's English voice prompts, spoken again with shorter wording, for `build.sh REPLACE_VOICE=female|male`. They take
about 90 KB less of the compressed `/usr` than the stock ones.

| Folder | Voice |
|---|---|
| `female/` | Kokoro-82M `af_heart`, speed 1.1 |
| `male/` | Kokoro-82M `am_michael`, speed 1.1 |

- Format: the same as the stock files. Headerless G.711 A-law, 8 kHz, mono, one file per prompt, named like the stock
  ones (`welcome_english.pcm`, ...). Sofia only plays G.711, so there is no smaller format to use.
- `qrcodesuccess_english.pcm` is a short beep and stays the stock file.
- Sofia picks the files by the camera's language, so these play only on a camera set to English.

## Texts

| File | Says |
|---|---|
| dengdailianjie | Waiting for connection. |
| huanyingguanglin | Hello, welcome! |
| huifuchuchang | Restoring factory settings. |
| jiankongquyu | This area is monitored. |
| jingjiequyu | Warning! Please leave. |
| jinruzhilian | Quick setup mode. |
| jinzhitingche | No parking here. |
| kuaisupeizhi | Quick configuration. |
| lianjiechenggong | Connected. |
| mimacuowu | Wrong password. |
| qingwuchupeng | Please don't touch. |
| qingwupanpa | Danger! Do not climb. |
| shuishenweixian | Danger, deep water! |
| sirenlingyu | Private area. No entry. |
| weixianquyu | Danger zone. Keep out. |
| welcome | Welcome! |
| zhengzailianjie | Connecting. |

## Making them again

`make.py` does it, offline on the Mac. For each text: Kokoro speech, silence trimmed (50 ms kept), 150 Hz high-pass
(small speaker), 8 kHz resample, light compression, peak at -1 dBFS, then A-law. Change the wording in its `TEXTS`.

```sh
python3.13 -m venv venv && venv/bin/pip install kokoro-onnx piper-tts numpy scipy soundfile audioop-lts
# voices/: kokoro-v1.0.int8.onnx and voices-v1.0.bin from the thewh1teagle/kokoro-onnx GitHub releases
ORIG_MUSIC=<unpacked stock /usr/share/music> venv/bin/python make.py kokoro_af_heart kokoro_am_michael
```

It writes `out/<voice>/pcm/` (copy those here), the decoded `.wav` files and a preview of all prompts.
