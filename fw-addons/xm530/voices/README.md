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

Making them again: [DEVELOPMENT.md](../../DEVELOPMENT.md#voices).
