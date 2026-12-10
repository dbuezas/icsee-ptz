# wifi-qr: connect a camera to Wi-Fi without the iCSee app

A one-page web app that makes the Wi-Fi QR code the iCSee app shows: type the network name and password, hold the
phone in front of a camera that is waiting for a network, and it joins. The code is made in the browser; nothing is
sent anywhere.

Published at `https://dbuezas.github.io/icsee-ptz/` by `.github/workflows/wifi-qr.yaml` on every push to `main`
that changes this folder.

The QR code holds this text (UTF-8, byte mode), as the iCSee Android app builds it:

```
S:<network name>
P:<password>
E:<security: 0 none, 1 WPA/WPA2 AES, 2 WPA/WPA2 TKIP, 3 WEP>
M:<phone MAC, 12 hex digits>
I:<last number of the phone's IP address>
B:<random id>
```

A page cannot read the phone's MAC or IP, so it sends what the app sends when it cannot read them either
(`020000000000` and an empty `I`).

It is one file with no build step: the QR library ([qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator),
MIT) is copied into it unchanged. Open `index.html` in a browser to try a change.
