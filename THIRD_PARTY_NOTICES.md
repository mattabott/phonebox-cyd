# Third-party notices

The MIT license in `LICENSE` covers this project's own code. These parts come from others and keep their licenses.

## Included in this repository

| What | Where | License |
|---|---|---|
| [Roboto](https://fonts.google.com/specimen/Roboto) (via [Fontsource](https://fontsource.org/fonts/roboto) 5.x), converted to LVGL bitmaps | `src/fonts/pb_f*.c` | SIL Open Font License 1.1 |
| [Font Awesome Free 5](https://fontawesome.com/) icons (the subset shipped with LVGL), converted to LVGL bitmaps | `src/fonts/*.c` | Fonts: SIL OFL 1.1; icons: CC BY 4.0 |
| `include/lv_conf.h`, based on LVGL's `lv_conf_template.h` | `include/` | MIT (LVGL) |

The font files were made with [lv_font_conv](https://github.com/lvgl/lv_font_conv) (MIT) by `tools/gen_fonts.sh`.

## Downloaded at build time and linked into the firmware

| Library | License |
|---|---|
| [LVGL](https://github.com/lvgl/lvgl) 8.3.11 | MIT |
| [TFT_eSPI](https://github.com/Bodmer/TFT_eSPI) 2.5.43 | FreeBSD (parts MIT) |
| [XPT2046_Touchscreen](https://github.com/PaulStoffregen/XPT2046_Touchscreen) 1.4 | MIT |
| [ArduinoJson](https://github.com/bblanchon/ArduinoJson) 7.2.1 | MIT |
| [Arduino core for the ESP32](https://github.com/espressif/arduino-esp32) 2.0.x | LGPL 2.1 |
| [ESP-IDF](https://github.com/espressif/esp-idf) (inside the Arduino core) | Apache 2.0 |

The prebuilt image in the Releases contains these libraries. Their sources are at the links above, at the versions
pinned in `platformio.ini`, and the firmware can be rebuilt from this repository with `pio run`.

## Used by the bridge (not included)

| Library | License |
|---|---|
| [pyserial](https://github.com/pyserial/pyserial) | BSD 3-Clause |

## Data

Weather data by [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).

PhoneBox is © its author, MIT licensed: <https://github.com/ersinkoc/phonebox>. This project only talks to its
local agent and contains none of its code.
