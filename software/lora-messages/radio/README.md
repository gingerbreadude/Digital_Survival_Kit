# Radio page

Receives radio with an RTL-SDR dongle and plays it in the browser. Part of the Survival Kit: `kit-radio.sh` installs it, and the kit's web server shows it under `/radio/`.

| File | What it does |
|---|---|
| `engine.py` | Has the receiver, and decides what it does: play, scan, look for signals, wait for alerts |
| `app.py` | The page and its addresses, and who may use them |
| `sweep_receiver.py` | Reads samples at one frequency after another, for scans |
| `spectrum.py` | Waterfall, signal strength, and wide scans |
| `weather.py` | Decodes official alerts (SAME), and keeps them |
| `recordings.py`, `store.py` | Recordings and saved lists |
| `receiver_config.py` | Checks settings |
| `dongle.py` | Shares the dongle with LoRa listening |
| `build_waterfall_receiver.py`, `receiver_squelch_patch.py` | Build `bin/rtl_fm_waterfall`, a version of `rtl_fm` (GPL) that also shows its samples |

`data/` and `recordings/` hold this kit's own stations, choices and recordings.
