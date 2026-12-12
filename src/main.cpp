// PhoneBox for the ESP32 CYD (ESP32-2432S028R) - display firmware.
// The data comes from the bridge on the PC (bridge/phonebox_cyd_bridge.py) over USB serial, one JSON line per message.
// Touches go back the same way (media, volume, shortcuts).
#include <Arduino.h>
#include <SPI.h>
#include <lvgl.h>
#include <TFT_eSPI.h>
#include <XPT2046_Touchscreen.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include "ui.h"
#include "i18n.h"

#define FW_VERSION "1.2.0"
#define SERIAL_BAUD 460800

// XPT2046 touch on its own SPI bus (VSPI)
#define T_CLK 25
#define T_MISO 39
#define T_MOSI 32
#define T_CS 33
#define T_IRQ 36

static const uint16_t SCR_W = 320, SCR_H = 240;

TFT_eSPI tft;
static SPIClass tsSPI(VSPI);
static XPT2046_Touchscreen ts(T_CS, T_IRQ);
static Preferences prefs;

// Calibration: raw readings at x=0 / x=319 and y=0 / y=239; swap = raw axes swapped.
struct Cal { int16_t x0, x1, y0, y1; uint8_t swap; };
static Cal cal = {200, 3700, 240, 3800, 0};

// ILI9341 gamma presets (positive E0 / negative E1 tables from real init sequences):
// 0 = TFT_eSPI's alternative init (ILI9341_2), 1 = the standard ILI9341 tables (Adafruit),
// 2 = standard tables + standard power/VCOM voltages (more contrast).
static const uint8_t GAMMA_P[2][15] = {
    {0x0F, 0x2A, 0x28, 0x08, 0x0E, 0x08, 0x54, 0xA9, 0x43, 0x0A, 0x0F, 0x00, 0x00, 0x00, 0x00},
    {0x0F, 0x31, 0x2B, 0x0C, 0x0E, 0x08, 0x4E, 0xF1, 0x37, 0x07, 0x10, 0x03, 0x0E, 0x09, 0x00}};
static const uint8_t GAMMA_N[2][15] = {
    {0x00, 0x15, 0x17, 0x07, 0x11, 0x06, 0x2B, 0x56, 0x3C, 0x05, 0x10, 0x0F, 0x3F, 0x3F, 0x0F},
    {0x00, 0x0E, 0x14, 0x03, 0x11, 0x07, 0x31, 0xC1, 0x48, 0x08, 0x0F, 0x0C, 0x31, 0x36, 0x0F}};
static uint8_t gammaPreset = 1;

static void cmdData(uint8_t cmd, const uint8_t *d, int n) {
  tft.writecommand(cmd);
  for (int i = 0; i < n; i++) tft.writedata(d[i]);
}

static void applyGamma(uint8_t n) {
  if (n > 2) n = 1;
  gammaPreset = n;
  const int t = n == 0 ? 0 : 1;
  if (n == 2) {
    const uint8_t pw1[] = {0x23}, pw2[] = {0x10}, vm1[] = {0x3E, 0x28}, vm2[] = {0x86};
    cmdData(0xC0, pw1, 1);
    cmdData(0xC1, pw2, 1);
    cmdData(0xC5, vm1, 2);
    cmdData(0xC7, vm2, 1);
  } else {
    const uint8_t pw1[] = {0x10}, pw2[] = {0x00}, vm1[] = {0x30, 0x30}, vm2[] = {0xB7};
    cmdData(0xC0, pw1, 1);
    cmdData(0xC1, pw2, 1);
    cmdData(0xC5, vm1, 2);
    cmdData(0xC7, vm2, 1);
  }
  cmdData(0xE0, GAMMA_P[t], 15);
  cmdData(0xE1, GAMMA_N[t], 15);
}

static lv_disp_draw_buf_t drawBuf;
static lv_disp_drv_t dispDrv;
static lv_indev_drv_t indevDrv;

// simulated touch ("tap" command from the bridge, for tests)
static uint32_t fakeUntil = 0, fakeStart = 0;
static int16_t fakeX = 0, fakeY = 0, fakeX2 = 0, fakeY2 = 0;
static bool wasPressed = false;

// ---------------------------------------------------------------- serial
void send_cmd(const char *json) {
  Serial.print(json);
  Serial.print('\n');
}

static void loadCal() {
  prefs.begin("pbcal", true);
  if (prefs.isKey("x0")) {
    cal.x0 = prefs.getShort("x0", cal.x0);
    cal.x1 = prefs.getShort("x1", cal.x1);
    cal.y0 = prefs.getShort("y0", cal.y0);
    cal.y1 = prefs.getShort("y1", cal.y1);
    cal.swap = prefs.getUChar("sw", 0);
  }
  gammaPreset = prefs.getUChar("gm", 1);
  g_lang = prefs.getUChar("lg", LANG_EN);
  prefs.end();
}

static void saveCal() {
  prefs.begin("pbcal", false);
  prefs.putShort("x0", cal.x0);
  prefs.putShort("x1", cal.x1);
  prefs.putShort("y0", cal.y0);
  prefs.putShort("y1", cal.y1);
  prefs.putUChar("sw", cal.swap);
  prefs.end();
}

// ---------------------------------------------------------------- touch calibration (3 points, detects swapped axes)
static void waitRelease() {
  while (ts.touched()) delay(10);
  delay(200);
}

static bool sampleRaw(int &rx, int &ry, uint32_t timeoutMs) {
  uint32_t t0 = millis();
  while (!ts.touched()) {
    if (millis() - t0 > timeoutMs) return false;
    delay(10);
  }
  delay(60);
  long sx = 0, sy = 0;
  int n = 0;
  while (ts.touched() && n < 16) {
    TS_Point p = ts.getPoint();
    sx += p.x;
    sy += p.y;
    n++;
    delay(12);
  }
  waitRelease();
  if (n < 3) return false;
  rx = sx / n;
  ry = sy / n;
  return true;
}

static void drawCross(int x, int y, uint16_t c) {
  tft.drawFastHLine(x - 12, y, 25, c);
  tft.drawFastVLine(x, y - 12, 25, c);
  tft.drawCircle(x, y, 5, c);
}

static bool calibrate() {
  const int P[3][2] = {{20, 20}, {300, 20}, {20, 220}};
  int R[3][2];
  waitRelease();
  for (int i = 0; i < 3; i++) {
    tft.fillScreen(TFT_BLACK);
    tft.setTextColor(TFT_WHITE, TFT_BLACK);
    tft.drawCentreString(tr(T_CAL_TITLE), 160, 92, 2);
    tft.drawCentreString(tr(T_CAL_TAP), 160, 114, 2);
    drawCross(P[i][0], P[i][1], TFT_RED);
    if (!sampleRaw(R[i][0], R[i][1], 30000)) return false;
  }
  Cal c;
  // from P0 to P1 only the screen x changes: the raw axis that changes most is the x axis
  int dxx = abs(R[1][0] - R[0][0]), dxy = abs(R[1][1] - R[0][1]);
  c.swap = dxy > dxx;
  auto rx = [&](int i) { return c.swap ? R[i][1] : R[i][0]; };
  auto ry = [&](int i) { return c.swap ? R[i][0] : R[i][1]; };
  float kx = (float)(rx(1) - rx(0)) / (300 - 20);
  float ky = (float)(ry(2) - ry(0)) / (220 - 20);
  if (fabsf(kx) < 3 || fabsf(ky) < 3) return false;  // not real touches
  c.x0 = rx(0) - kx * 20;
  c.x1 = rx(0) + kx * (319 - 20);
  c.y0 = ry(0) - ky * 20;
  c.y1 = ry(0) + ky * (239 - 20);
  cal = c;
  saveCal();
  char b[160];
  snprintf(b, sizeof b, "{\"c\":\"log\",\"m\":\"calibration ok x0=%d x1=%d y0=%d y1=%d swap=%d\"}", cal.x0, cal.x1, cal.y0,
           cal.y1, cal.swap);
  send_cmd(b);
  return true;
}

static void runCalibration() {
  bool ok = calibrate();
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(ok ? TFT_GREEN : TFT_RED, TFT_BLACK);
  tft.drawCentreString(ok ? tr(T_CAL_SAVED) : tr(T_CAL_CANCELLED), 160, 110, 2);
  delay(900);
  lv_obj_invalidate(lv_scr_act());
  lv_obj_invalidate(lv_layer_top());
}

// ---------------------------------------------------------------- screenshot
// Forces a full redraw and copies every block LVGL sends to the display to the serial port too
// ("#AREA x1 y1 x2 y2" + little-endian RGB565 pixels). Reading the panel's RAM back is not reliable on this board.
static bool capturing = false;

static void screenshot() {
  capturing = true;
  Serial.print("\n#SHOTBEGIN 320 240\n");
  lv_obj_invalidate(lv_scr_act());
  lv_refr_now(NULL);
  capturing = false;
  Serial.print("\n#SHOTEND\n");
  Serial.flush();
}

// ---------------------------------------------------------------- LVGL driver
static void flushCb(lv_disp_drv_t *d, const lv_area_t *a, lv_color_t *px) {
  uint32_t w = a->x2 - a->x1 + 1, h = a->y2 - a->y1 + 1;
  tft.startWrite();
  tft.setAddrWindow(a->x1, a->y1, w, h);
  tft.pushColors((uint16_t *)&px->full, w * h, true);
  tft.endWrite();
  if (capturing) {
    Serial.printf("\n#AREA %d %d %d %d\n", a->x1, a->y1, a->x2, a->y2);
    Serial.write((const uint8_t *)&px->full, w * h * 2);
  }
  lv_disp_flush_ready(d);
}

static void touchCb(lv_indev_drv_t *, lv_indev_data_t *data) {
  if (millis() < fakeUntil) {
    data->state = LV_INDEV_STATE_PR;
    // linear drag from (x,y) to (x2,y2) over the simulated touch
    float k = (float)(millis() - fakeStart) / (float)max(1u, fakeUntil - fakeStart);
    data->point.x = fakeX + (fakeX2 - fakeX) * k;
    data->point.y = fakeY + (fakeY2 - fakeY) * k;
    return;
  }
  if (ts.touched()) {
    TS_Point p = ts.getPoint();
    int rx = p.x, ry = p.y;
    if (cal.swap) { int t = rx; rx = ry; ry = t; }
    int x = constrain(map(rx, cal.x0, cal.x1, 0, SCR_W - 1), 0, SCR_W - 1);
    int y = constrain(map(ry, cal.y0, cal.y1, 0, SCR_H - 1), 0, SCR_H - 1);
    data->state = LV_INDEV_STATE_PR;
    data->point.x = x;
    data->point.y = y;
    if (!wasPressed) {
      char b[96];
      snprintf(b, sizeof b, "{\"c\":\"touch\",\"rx\":%d,\"ry\":%d,\"x\":%d,\"y\":%d,\"z\":%d}", p.x, p.y, x, y, p.z);
      send_cmd(b);
    }
    wasPressed = true;
  } else {
    data->state = LV_INDEV_STATE_REL;
    wasPressed = false;
  }
}

// ---------------------------------------------------------------- protocol
static void handleLine(char *line, size_t n) {
  JsonDocument doc;
  if (deserializeJson(doc, line, n)) return;
  const char *t = doc["t"] | "";
  if (!strcmp(t, "shot")) {
    screenshot();
  } else if (!strcmp(t, "tap")) {
    fakeX = doc["x"] | 0;
    fakeY = doc["y"] | 0;
    fakeX2 = doc["x2"] | fakeX;
    fakeY2 = doc["y2"] | fakeY;
    fakeStart = millis();
    fakeUntil = fakeStart + (uint32_t)(doc["ms"] | 120);
  } else if (!strcmp(t, "page")) {
    ui_goto_page(doc["n"] | 0);
  } else if (!strcmp(t, "cal")) {
    runCalibration();
  } else if (!strcmp(t, "gamma")) {
    applyGamma(doc["n"] | 1);
    if (doc["save"] | true) {
      prefs.begin("pbcal", false);
      prefs.putUChar("gm", gammaPreset);
      prefs.end();
    }
    char b[40];
    snprintf(b, sizeof b, tr(T_COLORS), gammaPreset);
    ui_toast(b, (uint32_t)(doc["ms"] | 2500));
  } else if (!strcmp(t, "lang")) {
    int l = langFromCode(doc["l"] | "en");
    if (l != g_lang) {  // labels are created once: save the language and restart into it (happens once)
      prefs.begin("pbcal", false);
      bool saved = prefs.putUChar("lg", l) > 0;
      prefs.end();
      if (saved) {
        Serial.flush();
        ESP.restart();
      }
    }
  } else if (!strcmp(t, "toast")) {
    ui_toast(doc["m"] | "", (uint32_t)(doc["ms"] | 3000));
  } else if (!strcmp(t, "bl")) {
    analogWrite(TFT_BL, constrain((int)(doc["v"] | 255), 0, 255));
  } else if (!strcmp(t, "ping")) {
    char b[120];
    snprintf(b, sizeof b, "{\"c\":\"pong\",\"fw\":\"%s\",\"heap\":%u,\"minheap\":%u,\"maxblk\":%u}", FW_VERSION,
             ESP.getFreeHeap(), ESP.getMinFreeHeap(), ESP.getMaxAllocHeap());
    send_cmd(b);
  } else {
    ui_handle(doc);
  }
}

static char lineBuf[12288];
static size_t lineLen = 0;
static bool lineOverflow = false;

static void pollSerial() {
  int budget = 4096;  // don't starve LVGL
  while (Serial.available() && budget-- > 0) {
    int c = Serial.read();
    if (c == '\n') {
      if (!lineOverflow && lineLen > 0 && lineBuf[0] == '{') {
        lineBuf[lineLen] = 0;
        handleLine(lineBuf, lineLen);
      }
      lineLen = 0;
      lineOverflow = false;
    } else if (c != '\r') {
      if (lineLen < sizeof(lineBuf) - 1) lineBuf[lineLen++] = (char)c;
      else lineOverflow = true;
    }
  }
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  Serial.setRxBufferSize(16384);
  Serial.begin(SERIAL_BAUD);

  tft.begin();
  tft.setRotation(1);
  tft.fillScreen(TFT_BLACK);

  tsSPI.begin(T_CLK, T_MISO, T_MOSI, T_CS);
  ts.begin(tsSPI);
  ts.setRotation(1);
  loadCal();
  applyGamma(gammaPreset);

  // splash; holding the screen at power-on starts touch calibration
  tft.setTextColor(0x2EB7, TFT_BLACK);
  tft.drawCentreString("PhoneBox", 160, 100, 4);
  tft.setTextColor(TFT_DARKGREY, TFT_BLACK);
  tft.drawCentreString(tr(T_HOLD_TO_CAL), 160, 130, 2);
  uint32_t t0 = millis();
  bool held = false;
  while (millis() - t0 < 1200) {
    if (ts.touched()) { held = true; break; }
    delay(20);
  }

  lv_init();
  const size_t bufPx = SCR_W * 24;
  lv_color_t *b1 = (lv_color_t *)heap_caps_malloc(bufPx * sizeof(lv_color_t), MALLOC_CAP_DMA);
  lv_color_t *b2 = (lv_color_t *)heap_caps_malloc(bufPx * sizeof(lv_color_t), MALLOC_CAP_DMA);
  lv_disp_draw_buf_init(&drawBuf, b1, b2, bufPx);
  lv_disp_drv_init(&dispDrv);
  dispDrv.hor_res = SCR_W;
  dispDrv.ver_res = SCR_H;
  dispDrv.flush_cb = flushCb;
  dispDrv.draw_buf = &drawBuf;
  lv_disp_drv_register(&dispDrv);

  lv_indev_drv_init(&indevDrv);
  indevDrv.type = LV_INDEV_TYPE_POINTER;
  indevDrv.read_cb = touchCb;
  lv_indev_drv_register(&indevDrv);

  if (held) {
    tft.fillScreen(TFT_BLACK);
    tft.setTextColor(TFT_WHITE, TFT_BLACK);
    tft.drawCentreString(tr(T_RELEASE), 160, 110, 2);
    runCalibration();
  }

  ui_init();
  Serial.print("\n");
  send_cmd("{\"c\":\"hello\",\"fw\":\"" FW_VERSION "\"}");
}

void loop() {
  pollSerial();
  lv_timer_handler();
  static uint32_t tTick = 0, tHello = 0;
  uint32_t now = millis();
  if (now - tTick >= 200) {
    tTick = now;
    ui_tick();
  }
  // until the PC answers, repeat the announcement (the bridge may start after the display)
  if (!ui_link_ok() && now - tHello >= 3000) {
    tHello = now;
    send_cmd("{\"c\":\"hello\",\"fw\":\"" FW_VERSION "\"}");
  }
  delay(2);
}
