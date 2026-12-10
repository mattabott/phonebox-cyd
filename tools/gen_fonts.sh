#!/usr/bin/env bash
# Regenerates the LVGL fonts in src/fonts/ from Roboto (Fontsource) + Font Awesome 5 Free (the copy shipped with LVGL).
# Usage: tools/gen_fonts.sh <dir whose node_modules has lv_font_conv and @fontsource/roboto> <FontAwesome5.woff>
#   npm i lv_font_conv@1.5.2 @fontsource/roboto@5
#   FontAwesome5-Solid+Brands+Regular.woff: github.com/lvgl/lvgl/tree/v8.3.11/scripts/built_in_font
set -euo pipefail
T="$1"; FA="$2"; OUT="$(dirname "$0")/../src/fonts"
R="$T/node_modules/@fontsource/roboto/files"
CONV="$T/node_modules/.bin/lv_font_conv"
LATIN="0x20-0x7E,0xA0-0xFF,0x2013,0x2014,0x2019,0x2022,0x2026"
# small icons merged into the text fonts
ICS="0xf062,0xf063,0xf0f3,0xf09b,0xf111,0xf023,0xf069,0xf04b,0xf04c,0xf048,0xf051,0xf6a9,0xf028,0xf287,0xf1eb,0xf3cd,0xf0e7,0xf001,0xf108,0xf1e6,0xf026,0xf027"
# full set for the icon fonts
ICL="0xf120,0xf121,0xf0ac,0xf025,0xf1ec,0xf013,0xf201,0xf6a9,0xf186,0xf023,0xf0c2,0xf185,0xf73d,0xf740,0xf2dc,0xf0e7,0xf6c4,0xf6c3,0xf75f,0xf001,0xf09b,0xf0f3,0xf069,0xf2db,0xf538,0xf108,0xf3cd,0xf111,0xf04b,0xf04c,0xf048,0xf051,0xf028,0xf027,0xf026,0xf07b,0xf1e6,0xf287,0xf1eb,0xf544,0xf00a,0xf011,0xf2c9,0xf0a0,0xf126"
gen() { # name size woff range [extra args]
  local name=$1 size=$2 woff=$3 range=$4; shift 4
  "$CONV" --size "$size" --bpp 4 --format lvgl --no-compress --lv-include lvgl.h \
    --font "$R/$woff" -r "$range" "$@" -o "$OUT/$name.c"
  echo "ok $name"
}
gen pb_f11b 11 roboto-latin-700-normal.woff "$LATIN"
gen pb_f12  12 roboto-latin-400-normal.woff "$LATIN" --font "$FA" -r "$ICS"
gen pb_f14  14 roboto-latin-400-normal.woff "$LATIN" --font "$FA" -r "$ICS"
gen pb_f16m 16 roboto-latin-500-normal.woff "$LATIN" --font "$FA" -r "$ICS"
gen pb_f20m 20 roboto-latin-500-normal.woff "$LATIN" --font "$FA" -r "$ICS"
gen pb_f28m 28 roboto-latin-500-normal.woff "0x20-0x7E,0xB0"
gen pb_f40l 40 roboto-latin-300-normal.woff "0x20,0x25,0x2D,0x2E,0x30-0x3A,0xB0"
gen pb_f60l 60 roboto-latin-300-normal.woff "0x20,0x30-0x3A"
"$CONV" --size 18 --bpp 4 --format lvgl --no-compress --lv-include lvgl.h --font "$FA" -r "$ICL" -o "$OUT/pb_i18.c"; echo ok pb_i18
"$CONV" --size 24 --bpp 4 --format lvgl --no-compress --lv-include lvgl.h --font "$FA" -r "$ICL" -o "$OUT/pb_i24.c"; echo ok pb_i24
"$CONV" --size 32 --bpp 4 --format lvgl --no-compress --lv-include lvgl.h --font "$FA" -r "$ICL" -o "$OUT/pb_i32.c"; echo ok pb_i32
