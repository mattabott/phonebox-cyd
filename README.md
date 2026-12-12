# PhoneBox CYD

The [PhoneBox](https://github.com/ersinkoc/phonebox) panel on a ~$15 **ESP32 "Cheap Yellow Display"**
(ESP32-2432S028R, 2.8" 320×240 touchscreen). Same data as the phone, over USB, no Wi-Fi on the display. It can show
[other computers](#several-computers) too: one at a time, switched with a tap, or all of them on one page.

An unofficial add-on: it is not part of PhoneBox and is not maintained by its author. It is listed among PhoneBox's
[community add-ons](https://github.com/ersinkoc/phonebox#community-add-ons).

| | |
|---|---|
| ![Home](docs/screenshots/0-home.png) | ![AI quotas](docs/screenshots/1-quotas.png) |
| ![Sessions and GitHub](docs/screenshots/2-sessions.png) | ![System](docs/screenshots/3-system.png) |
| ![Processes](docs/screenshots/4-processes.png) | ![Shortcuts](docs/screenshots/5-shortcuts.png) |
| ![Music](docs/screenshots/6-music.png) | ![Choosing a computer](docs/screenshots/7-computers.png) |
| ![Every computer](docs/screenshots/8-all-computers.png) | |

*Screenshots taken from the display itself, with the bridge's `--demo` data.*

```
PhoneBox agent (127.0.0.1:8765) ──HTTP──▶ bridge (Python) ──USB serial──▶ CYD (LVGL)
                ▲                           │      ▲                           │
                └──── media, volume, ◀──────┘      └──── touches: play/pause, ─┘
                      shortcuts                          volume, shortcuts, sort
Open-Meteo (the city set in PhoneBox) ──▶ bridge
other computers' PhoneBox (HTTPS :8766, optional) ◀──▶ bridge
```

A small Python bridge runs next to the PhoneBox agent, reads the same local API the panel uses and sends it to the
display as JSON lines over the USB cable. The display has no network access and needs no setup.

## Pages

Seven fixed pages, swiped left and right like on the phone, plus one with every computer when two or more are
paired (it comes second). The firmware does not follow the layout you set up in PhoneBox: each page is drawn for
320×240.

1. **Home**: link state and Claude usage (tap it to choose another computer), clock, date, weather, now playing
   with prev/play/next, CPU/GPU/RAM/network tiles with sparklines.
   - **Every computer** (only with two or more): a card per computer with CPU, GPU, RAM and network, Claude usage
     when it has it, and whether it answers. Two computers get bars and sparklines, three or four bars, five or six
     numbers. Tap a card to show that computer on Home.
2. **AI quotas**: Claude limits as rings, reset time and an "at this pace" projection (rotates when there are more
   than two limits).
3. **Sessions + GitHub**: Claude Code sessions with status and time; review requests and your pull requests.
4. **System**: CPU and GPU with charts and temperatures, RAM/swap/disk, network chart with ping.
5. **Processes**: the 12 heaviest process groups, sorted by CPU or RAM (buttons top right).
6. **Shortcuts**: your PhoneBox shortcuts (first 12) in their colors; a tap runs one on the PC. A green dot marks a
   toggle that is on.
7. **Music**: big now-playing card, volume slider and mute, clock, 5-day forecast.

Text is in **English** or **Italian**: the bridge follows PhoneBox's display language, then the system locale, and
`--lang=en|it` overrides both. Other languages fall back to English.

## What you need

- An **ESP32-2432S028R** with the ILI9341 panel. Developed and tested on the "2USB" version (micro-USB + USB-C).
  Single-USB boards usually need a different display driver: see the comment in `platformio.ini`.
- [PhoneBox](https://github.com/ersinkoc/phonebox) running on the same PC (and, to show them too, on the other
  computers). Tested with **PhoneBox 0.11.0**.
- Python 3 with `pyserial`. The bridge is plain Python and should run on macOS and Windows too, but it has only
  been tested on Linux.

## Install

### 1. Flash the firmware

Prebuilt image (from the Releases page), written at offset 0:

```sh
pip install esptool
esptool.py --chip esp32 --port /dev/ttyUSB0 --baud 921600 write_flash 0x0 phonebox-cyd-1.3.0-merged.bin
```

(on Windows the port is `COM5` or similar; on macOS `/dev/cu.usbserial-*`). The image covers the whole start of the
flash, so it also resets what the board stored (touch calibration, gamma, language); `pio run -t upload` below
keeps them.

Or build it yourself with [PlatformIO](https://platformio.org/):

```sh
pio run -t upload
```

### 2. Run the bridge

Linux, as a systemd user service started with PhoneBox's own:

```sh
sudo apt install python3-serial      # or: pip install --user pyserial
./install.sh                         # ./install.sh uninstall removes it
journalctl --user -u phonebox-cyd -f
```

You need to be in the `dialout` group to open the serial port (`sudo usermod -aG dialout $USER`, then log in
again).

Anywhere else, run it directly:

```sh
python3 bridge/phonebox_cyd_bridge.py              # finds the board's CH340/CP2102 USB serial by itself
python3 bridge/phonebox_cyd_bridge.py --port COM5  # or name the port
```

Options: `--lang=en|it`, `--port`, `--config` (PhoneBox's `config.json`, found by default on Linux, macOS and
Windows), `--agent` (default `http://127.0.0.1:8765`, this PC only), `--computers` (the paired computers, see below),
`--ctl-port`, `--demo`. For the systemd service put them in a drop-in: `systemctl --user edit phonebox-cyd`, then

```ini
[Service]
Environment="PHONEBOX_CYD_ARGS=--lang=it --port=/dev/ttyUSB1"
```

Only one program can hold the serial port: stop the bridge (`systemctl --user stop phonebox-cyd`) before flashing.

### Try it without PhoneBox

`--demo` sends made-up data (the screenshots above), so you can check the display before installing anything else.

## Several computers

The display can also show other computers that run PhoneBox, the way a phone paired over Wi-Fi does: tap the
header on the Home page (`● asus ↓ · USB`) and pick one. The list shows whether each answers (green, red, or grey
when not checked yet); the bridge remembers the choice across restarts. The display stays plugged into this PC: the
bridge here fetches the other computer's data and sends its commands (media, volume, shortcuts) there. The page
after Home shows all of them at once.

On the other computer, turn on PhoneBox's Wi-Fi (Settings › General › Wi-Fi & Tailscale › **Let the phone connect
without the USB cable**, **Save**, then **Restart to apply**). Click **Pair a phone over Wi-Fi** and copy the
pairing link with the window's copy button (the QR code holds the same link). Then, on this PC, within 5 minutes
(a link works once):

```sh
python3 bridge/phonebox_cyd_bridge.py pair 'https://ersinkoc.github.io/phonebox/pair/#v=1&pc=…' --name minipc
systemctl --user restart phonebox-cyd
```

Without a browser on the other computer (a headless server), the same link comes from its local API:
`curl -s -X POST http://127.0.0.1:8765/api/pair/start` (the `link` field).

- The two computers need to reach each other: same network, or [Tailscale](https://tailscale.com) on both (PhoneBox
  offers its Tailscale address too). All of the other computer's addresses are tried at once; the first that
  answers with the paired certificate is used.
- `list`, `rename OLD NEW` (this PC too: it is listed first) and `forget NAME` manage the list; up to 6 computers
  in all. Restart the bridge after a change.
- The other computer lists the display among its phones as "PhoneBox CYD".
  Disconnecting a phone there rotates its Wi-Fi key, so the display (and every other phone) has to pair again.
- Shortcuts come from the computer on screen. The weather and the language stay this PC's, since the display sits
  here.

### On the phone panel

The same page can be on the PhoneBox panel of your phone: a card per computer, with sparklines for two of them,
bars for three or four and numbers for five or six. The bridge pushes the values to this PC's PhoneBox every 2 s
(PhoneBox's push API, key `cyd-computers`, which expires 20 s after the bridge stops), also while the display is
unplugged; a Custom HTML widget ([`panel/computers.html`](panel/computers.html)) draws them. Add the page once:

```sh
python3 bridge/phonebox_cyd_bridge.py add-page    # page "Computers" ("Computer" in Italian), at the end
```

Run it again after an update to refresh the widget's HTML; what you changed (title, icon, place, the widget's size
and options) stays. Move or rename it
in PhoneBox's settings like any page; `--no-panel` stops the push.

![Every computer on the phone panel](docs/screenshots/9-panel.png)

- The page is on the panel of the PC that runs the bridge, so the phone sees it while it shows that PC (always, on
  USB). The other computers' panels don't get it.
- It only shows: a widget cannot switch the phone to another computer, so a tap does nothing.
- PhoneBox keeps pushed values across restarts, so it writes them to disk (at most every 2 s).

## Touch calibration

Most boards work with the built-in values. If taps land in the wrong place, hold the screen while the board
starts ("hold the screen to calibrate touch") and tap the three red crosses, or open `http://127.0.0.1:8781/cal`.
The calibration is stored on the board.

## Local control port

The bridge listens on `127.0.0.1:8781` only, for testing and diagnostics:

| URL | Does |
|---|---|
| `/shot` | PNG of the screen (also saved as `/tmp/cyd_shot.png`) |
| `/page?n=3` | go to page 3 (0 = Home … 6 = Music, 7 = every computer) |
| `/tap?x=..&y=..[&x2=..&y2=..&ms=..]` | simulated touch; with `x2`/`y2` it becomes a drag |
| `/ping` | firmware version and free memory |
| `/cal` | start touch calibration |
| `/bl?v=0..255` | backlight |
| `/gamma?n=0..2` | panel gamma preset, stored on the board (default 1, the standard ILI9341 curve) |
| `/toast?m=text` | short message over the page |
| `/pc?n=1` | show computer 1 (0 = this PC) |

## Privacy

- The display talks only to the bridge, over USB.
- The bridge talks to the PhoneBox agent on this PC: `--agent` accepts only `127.0.0.1`, `localhost` or `::1`.
- With [other computers](#several-computers) paired, it also talks to their PhoneBox Wi-Fi port (8766) as a paired
  phone does: HTTPS to their self-signed certificate, pinned to the SHA-256 fingerprint that came with the pairing
  link and checked before anything is sent (the one-time code included), with their Wi-Fi key as a Bearer token.
  For the page with every computer it reads each one's `/api/state` every 2 s and its `/api/quotas` every 30 s (the
  one on screen is read as before). Their keys are kept in `~/.config/phonebox-cyd/computers.json`, readable by you
  only.
- With two or more computers it pushes their name, link, reachability and these four values (and the Claude figure)
  to this PC's PhoneBox for the [phone panel](#on-the-phone-panel), on `127.0.0.1`; `add-page` reads and saves
  PhoneBox's settings through the same local API, as its settings page does. `--no-panel` turns the push off.
- It reads PhoneBox's `config.json` directly and uses only the shortcuts, the weather location and the language
  from it. That file also holds your integration keys: the bridge does not read or send them.
- It asks [Open-Meteo](https://open-meteo.com/) for the weather at the coordinates set in PhoneBox's weather
  settings (as the PhoneBox panel itself does): every 10 minutes, a minute later after a failed request, and right
  away when you change the weather location. Apart from the paired computers above, nothing else leaves the PC.
- It opens a control port on `127.0.0.1:8781` (see above): taps, toasts, backlight and screenshots of the display,
  for programs on this PC only.
- Commands from the display are limited to media keys, volume, mute, running shortcuts that exist in the PhoneBox
  settings of the computer on screen, and choosing a computer from the paired list.

## How it works

- **Protocol**: one JSON line per message at 460800 baud. PC → display: `st` (state, every second), `q` quotas,
  `wk` sessions and GitHub, `pr` processes (only while that page is open), `wx` weather, `sc` shortcuts, `lang`,
  `pcs` the computers and `all` their values every 2 s (both with two or more). Display → PC: `hello`, `page`, `media`, `vol`, `mute`, `run`, `sort`, `pc`,
  `touch`, `log`.
- **Agent API**: the bridge uses the agent's local endpoints (`/api/state`, `/api/quotas`, `/api/work`,
  `/api/procs`, `/api/media/*`, `/api/volume`, `/api/run/*`). They are internal to PhoneBox and may change between
  versions. The agent answers requests from `127.0.0.1` without a key, so the bridge must run on the same PC. Other
  computers are read through their Wi-Fi port, which allows the same endpoints to a paired phone; their shortcuts
  come from `/api/config` (labels and colors, never the commands).
- **Screenshots**: reading the panel's memory back is unreliable on this board, so `/shot` forces LVGL to redraw
  everything and copies each block it sends to the panel over the serial port.
- **Colors**: `PALETTE_VIVID 1` in `src/ui.cpp` uses saturated accents and a pure black background, because the
  CYD's TN panel washes colors out. `0` gives the exact colors of the PhoneBox panel theme.
- Setting the volume from the slider unmutes, as on the phone.

## Development

| Path | What |
|---|---|
| `src/main.cpp` | display, touch and calibration, serial protocol, screenshots |
| `src/ui.cpp` | the LVGL pages, the computer picker and their updates |
| `src/i18n.cpp` | English and Italian text |
| `src/fonts/` | Roboto + Font Awesome icons, generated by `tools/gen_fonts.sh` |
| `include/lv_conf.h` | LVGL 8.3 configuration |
| `bridge/phonebox_cyd_bridge.py` | the bridge (standard library + `pyserial`) |
| `panel/computers.html` | the phone panel's page with every computer (Custom HTML widget) |
| `tests/` | bridge tests (no hardware needed) |

```sh
python3 -m venv .venv && .venv/bin/pip install pyserial pytest mypy types-pyserial
.venv/bin/pytest -q tests && .venv/bin/mypy bridge/phonebox_cyd_bridge.py tests/test_bridge.py
pio run
```

Adding a language: a column in `src/i18n.cpp` and an entry in `TEXT` and `WMO` in the bridge. Characters outside
Latin-1 also need the font ranges in `tools/gen_fonts.sh`.

## License

MIT, see [LICENSE](LICENSE). Fonts and libraries keep their own licenses: see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
