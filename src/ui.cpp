// The seven pages of the PhoneBox panel on a 320x240 screen, with horizontal swipes like on the phone.
#include "ui.h"
#include "i18n.h"
#include <Arduino.h>
#include <time.h>

// ---------------------------------------------------------------- palette (from the Android panel's dark theme)
// PALETTE_VIVID 1: saturated accents, deeper black and pure white text, for the CYD's TN panel (which washes colors
// out). 0 = the exact colors of the Android panel's theme.
#ifndef PALETTE_VIVID
#define PALETTE_VIVID 1
#endif
#if PALETTE_VIVID
#define C_BG 0x000000
#define C_BG2 0x000000   // no gradient: the TN panel shows dark teal as green
#define C_CARD 0x10181b
#define C_CARD2 0x1c272c
#define C_TXT 0xffffff
#define C_TXT2 0xc3cfd4
#define C_DIM 0x7d8b91
#define C_TEAL 0x00f0c8
#define C_LIME 0xa8ff1a
#define C_PURPLE 0xa070ff
#define C_ORANGE 0xffa000
#define C_BLUE 0x3d9bff
#define C_PINK 0xff3d9e
#define C_RED 0xff3030
#define C_GREEN 0x00e65c
#define C_CLAUDE 0xff6a33
#define C_TRACK 0x26343a
#define C_GREYBAR 0xb8c4c9
#define SC_MIX 150   // how much of its color a shortcut tile shows (0..255)
#else
#define C_BG 0x080c0e
#define C_BG2 0x0b1715
#define C_CARD 0x161d20
#define C_CARD2 0x20292d
#define C_TXT 0xe9eef0
#define C_TXT2 0xaab4b8
#define C_DIM 0x6f7a7f
#define C_TEAL 0x2dd4bf
#define C_LIME 0x9bd43a
#define C_PURPLE 0xa78bfa
#define C_ORANGE 0xf59e0b
#define C_BLUE 0x60a5fa
#define C_PINK 0xf472b6
#define C_RED 0xef4444
#define C_GREEN 0x22c55e
#define C_CLAUDE 0xd97757
#define C_TRACK 0x2b3539
#define C_GREYBAR 0x9aa5aa
#define SC_MIX 90
#endif

// ---------------------------------------------------------------- Font Awesome icons (3-byte UTF-8, U+F000..U+FFFF)
static char icoBuf[12][4];
static int icoN = 0;
static const char *FA(uint16_t cp) {
  char *b = icoBuf[icoN++ % 12];
  b[0] = (char)0xEF;
  b[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
  b[2] = (char)(0x80 | (cp & 0x3F));
  b[3] = 0;
  return b;
}
enum : uint16_t {
  I_PLAY = 0xf04b, I_PAUSE = 0xf04c, I_PREV = 0xf048, I_NEXT = 0xf051, I_MUTE = 0xf6a9, I_VOLUP = 0xf028,
  I_CIRCLE = 0xf111, I_BELL = 0xf0f3, I_GITHUB = 0xf09b, I_AST = 0xf069, I_UP = 0xf062, I_DOWN = 0xf063,
  I_MUSIC = 0xf001, I_LOCK = 0xf023, I_DESKTOP = 0xf108, I_USB = 0xf287, I_WIFI = 0xf1eb
};

// ---------------------------------------------------------------- object helpers
static lv_obj_t *box(lv_obj_t *p, int x, int y, int w, int h, uint32_t col, int r = 12, lv_opa_t opa = LV_OPA_COVER) {
  lv_obj_t *o = lv_obj_create(p);
  lv_obj_remove_style_all(o);
  lv_obj_set_pos(o, x, y);
  lv_obj_set_size(o, w, h);
  lv_obj_set_style_bg_color(o, lv_color_hex(col), 0);
  lv_obj_set_style_bg_opa(o, opa, 0);
  lv_obj_set_style_radius(o, r, 0);
  lv_obj_clear_flag(o, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
  return o;
}

static lv_obj_t *lbl(lv_obj_t *p, const lv_font_t *f, uint32_t col, int x, int y, const char *t = "", int w = 0,
                     lv_text_align_t al = LV_TEXT_ALIGN_LEFT, lv_label_long_mode_t lm = LV_LABEL_LONG_DOT) {
  lv_obj_t *l = lv_label_create(p);
  lv_obj_remove_style_all(l);
  lv_obj_set_style_text_font(l, f, 0);
  lv_obj_set_style_text_color(l, lv_color_hex(col), 0);
  if (w > 0) {
    lv_obj_set_width(l, w);
    lv_label_set_long_mode(l, lm);
    lv_obj_set_style_text_align(l, al, 0);
  }
  lv_obj_set_pos(l, x, y);
  lv_label_set_text(l, t);
  return l;
}

static void setTxt(lv_obj_t *l, const char *t) {
  if (strcmp(lv_label_get_text(l), t) != 0) lv_label_set_text(l, t);
}

static void setCol(lv_obj_t *l, uint32_t c) { lv_obj_set_style_text_color(l, lv_color_hex(c), 0); }

static void cmdCb(lv_event_t *e) {  // user_data = JSON line to send to the PC
  send_cmd((const char *)lv_event_get_user_data(e));
}

static lv_obj_t *button(lv_obj_t *p, int x, int y, int w, int h, uint32_t col, int r, const char *cmdJson,
                        lv_opa_t opa = LV_OPA_COVER) {
  lv_obj_t *o = box(p, x, y, w, h, col, r, opa);
  lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_style_bg_color(o, lv_color_mix(lv_color_white(), lv_color_hex(col), 60), LV_STATE_PRESSED);
  lv_obj_set_style_bg_opa(o, LV_OPA_COVER, LV_STATE_PRESSED);
  if (cmdJson) lv_obj_add_event_cb(o, cmdCb, LV_EVENT_CLICKED, (void *)cmdJson);
  return o;
}

static lv_obj_t *bar(lv_obj_t *p, int x, int y, int w, int h, uint32_t col) {
  lv_obj_t *b = lv_bar_create(p);
  lv_obj_remove_style_all(b);
  lv_obj_set_pos(b, x, y);
  lv_obj_set_size(b, w, h);
  lv_obj_set_style_bg_color(b, lv_color_hex(C_TRACK), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(b, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_style_radius(b, h / 2, LV_PART_MAIN);
  lv_obj_set_style_bg_color(b, lv_color_hex(col), LV_PART_INDICATOR);
  lv_obj_set_style_bg_opa(b, LV_OPA_COVER, LV_PART_INDICATOR);
  lv_obj_set_style_radius(b, h / 2, LV_PART_INDICATOR);
  lv_bar_set_range(b, 0, 1000);
  lv_bar_set_value(b, 0, LV_ANIM_OFF);
  return b;
}

static lv_obj_t *chart(lv_obj_t *p, int x, int y, int w, int h, int points) {
  lv_obj_t *c = lv_chart_create(p);
  lv_obj_remove_style_all(c);
  lv_obj_set_pos(c, x, y);
  lv_obj_set_size(c, w, h);
  lv_chart_set_type(c, LV_CHART_TYPE_LINE);
  lv_chart_set_point_count(c, points);
  lv_chart_set_div_line_count(c, 0, 0);
  lv_chart_set_update_mode(c, LV_CHART_UPDATE_MODE_SHIFT);
  lv_chart_set_range(c, LV_CHART_AXIS_PRIMARY_Y, 0, 100);
  lv_obj_set_style_line_width(c, 2, LV_PART_ITEMS);
  lv_obj_set_style_size(c, 0, LV_PART_INDICATOR);
  lv_obj_clear_flag(c, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
  return c;
}

static lv_obj_t *card(lv_obj_t *p, int x, int y, int w, int h) { return box(p, x, y, w, h, C_CARD, 12); }

// ---------------------------------------------------------------- formatting
static void fmtRate(double bps, char *num, size_t nn, char *unit, size_t un) {
  if (bps < 1024) {
    snprintf(num, nn, "%d", (int)bps);
    snprintf(unit, un, "B/s");
  } else if (bps < 99.5 * 1024) {  // at most two digits: the Home tile has room for "99 KB/s"
    snprintf(num, nn, "%d", (int)(bps / 1024 + 0.5));
    snprintf(unit, un, "KB/s");
  } else {
    double mb = bps / 1048576.0;
    snprintf(num, nn, mb < 9.95 ? "%.1f" : "%.0f", mb);
    snprintf(unit, un, "MB/s");
  }
}
static void fmtRateStr(double bps, char *out, size_t n) {
  char a[16], u[8];
  fmtRate(bps, a, sizeof a, u, sizeof u);
  snprintf(out, n, "%s %s", a, u);
}
static void fmtMs(uint32_t ms, char *out, size_t n) {
  uint32_t s = ms / 1000;
  if (s >= 3600) snprintf(out, n, "%u:%02u:%02u", s / 3600, (s / 60) % 60, s % 60);
  else snprintf(out, n, "%u:%02u", s / 60, s % 60);
}

// ---------------------------------------------------------------- shared state
static int64_t baseLt = 0;   // local time (epoch seconds already shifted to the PC's time zone)
static uint32_t baseMs = 0;
static uint32_t lastSt = 0;
static bool haveSt = false;
static char host[24] = "PC";
static char via[12] = "USB";
static int claudePct = -1;

// computers the bridge can show ({"t":"pcs"}); the header on Home opens the picker when there are two or more
#define MAX_PCS 6
static int pcCount = 0, pcActive = 0;
static char pcName[MAX_PCS][21];
static char pcVia[MAX_PCS][12];
static uint8_t pcOk[MAX_PCS];  // 0 = not reachable, 1 = reachable, 2 = not checked yet
static bool switching = false;  // a computer was chosen: its first data has not arrived yet
static lv_obj_t *pickBox = nullptr;
static void openPicker();
static void resetCharts();
static void layoutTiles();
static void refreshCards();

static bool mHave = false, mPlaying = false;
static uint32_t mPos = 0, mDur = 0, mRx = 0;

// Logical page ids stay 0..6 as before (the bridge and /page?n= use them); 7 is the page with every computer, shown
// second in the swipe order and only with 2+ computers.
#define NPAGES 8
#define PAGE_ALL 7
static lv_obj_t *tv;
static lv_obj_t *tiles[NPAGES];
static lv_obj_t *dots[NPAGES];
static int curPage = 0;
static int order[NPAGES];  // visual column -> logical page id
static int nVisible = 0;
static bool allShown = false;

bool ui_link_ok() { return haveSt && (millis() - lastSt) < 5000; }

static lv_obj_t *toastBox = nullptr, *toastLbl = nullptr;
static uint32_t toastUntil = 0;
void ui_toast(const char *txt, uint32_t ms) {
  if (!toastBox) {
    toastBox = box(lv_layer_top(), 40, 90, 240, 60, 0x000000, 12, LV_OPA_80);
    lv_obj_set_style_border_width(toastBox, 2, 0);
    lv_obj_set_style_border_color(toastBox, lv_color_white(), 0);
    toastLbl = lbl(toastBox, &pb_f20m, 0xffffff, 0, 18, "", 240, LV_TEXT_ALIGN_CENTER);
  }
  lv_label_set_text(toastLbl, txt);
  lv_obj_clear_flag(toastBox, LV_OBJ_FLAG_HIDDEN);
  toastUntil = millis() + ms;
}

// ================================================================= PAGE 0: HOME
static lv_obj_t *hHdr, *hClock, *hSec, *hDate, *hWIcon, *hWTemp, *hWSub, *hWCond;
struct MediaUI {
  lv_obj_t *title, *artist, *app, *bar, *pos, *dur, *playIco;
};
static MediaUI mui[2];
struct StatTile {
  lv_obj_t *val, *unit, *sub, *chart;
  lv_chart_series_t *ser;
};
static StatTile st4[4];

static const char *CMD_PLAY = "{\"c\":\"media\",\"a\":\"playpause\"}";
static const char *CMD_NEXT = "{\"c\":\"media\",\"a\":\"next\"}";
static const char *CMD_PREV = "{\"c\":\"media\",\"a\":\"prev\"}";

static void buildStatTile(lv_obj_t *p, int i, const char *name, uint32_t col) {
  int x = 2 + i * 80;
  lv_obj_t *c = card(p, x, 158, 76, 66);
  StatTile &t = st4[i];
  t.chart = chart(c, 0, 40, 76, 24, 40);
  t.ser = lv_chart_add_series(t.chart, lv_color_hex(col), LV_CHART_AXIS_PRIMARY_Y);
  lv_obj_set_style_line_opa(t.chart, LV_OPA_70, LV_PART_ITEMS);
  lbl(c, &pb_f11b, col, 8, 6, name);
  t.val = lbl(c, &pb_f28m, C_TXT, 7, 15, "--");
  t.unit = lbl(c, &pb_f12, C_TXT2, 40, 31, "%");
  t.sub = lbl(c, &pb_f12, C_TXT2, 8, 46, "", 64);
}

static void alignUnit(StatTile &t) {
  lv_obj_update_layout(t.val);
  lv_obj_align_to(t.unit, t.val, LV_ALIGN_OUT_RIGHT_BOTTOM, 2, -5);
  lv_obj_update_layout(t.unit);
  // a wide value ("0.4" + "MB/s") would run off the tile: the unit moves up next to the tile's title
  if (lv_obj_get_x(t.unit) + lv_obj_get_width(t.unit) > 76 - 3) lv_obj_align(t.unit, LV_ALIGN_TOP_RIGHT, -6, 5);
}

static void buildHome(lv_obj_t *p) {
  hHdr = lbl(p, &pb_f12, C_TXT2, 8, 6, "", 172);
  lv_label_set_recolor(hHdr, true);
  lv_obj_add_flag(hHdr, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_ext_click_area(hHdr, 8);
  lv_obj_add_event_cb(hHdr, [](lv_event_t *) { if (pcCount > 1) openPicker(); }, LV_EVENT_CLICKED, nullptr);
  hClock = lbl(p, &pb_f60l, C_TXT, 4, 22, "--:--");
  hSec = lbl(p, &pb_f20m, C_DIM, 150, 26, "");
  hDate = lbl(p, &pb_f16m, C_TXT2, 8, 80, "", 170);
  hWIcon = lbl(p, &pb_i24, C_TXT, 8, 113, "");
  hWTemp = lbl(p, &pb_f40l, C_TXT, 42, 104, "");
  hWSub = lbl(p, &pb_f12, C_TXT2, 96, 110, "");
  hWCond = lbl(p, &pb_f14, C_TXT2, 8, 140, "", 170);

  // media card
  lv_obj_t *c = card(p, 180, 4, 136, 150);
  lbl(c, &pb_f11b, C_TEAL, 10, 8, "MEDIA");
  MediaUI &m = mui[0];
  m.title = lbl(c, &pb_f16m, C_TXT, 10, 22, "", 118);
  lv_obj_set_height(m.title, 42);
  m.artist = lbl(c, &pb_f12, C_TXT2, 10, 62, "", 118);
  m.app = nullptr;
  m.bar = bar(c, 10, 82, 116, 4, C_TXT2);
  m.pos = lbl(c, &pb_f12, C_DIM, 10, 89, "0:00");
  m.dur = lbl(c, &pb_f12, C_DIM, 76, 89, "0:00", 50, LV_TEXT_ALIGN_RIGHT);
  lv_obj_t *b;
  b = button(c, 12, 112, 30, 30, C_CARD, 15, CMD_PREV);
  lv_obj_center(lbl(b, &pb_i18, C_TXT2, 0, 0, FA(I_PREV)));
  b = button(c, 51, 108, 36, 36, 0xffffff, 18, CMD_PLAY);
  m.playIco = lbl(b, &pb_i18, 0x111518, 0, 0, FA(I_PLAY));
  lv_obj_center(m.playIco);
  b = button(c, 96, 112, 30, 30, C_CARD, 15, CMD_NEXT);
  lv_obj_center(lbl(b, &pb_i18, C_TXT2, 0, 0, FA(I_NEXT)));

  buildStatTile(p, 0, tr(T_CPU), C_TEAL);
  buildStatTile(p, 1, tr(T_GPU), C_LIME);
  buildStatTile(p, 2, tr(T_RAM), C_PURPLE);
  buildStatTile(p, 3, tr(T_NET), C_ORANGE);
}

// ================================================================= PAGE 1: AI QUOTAS
struct QuotaUI {
  lv_obj_t *arc, *pct, *name, *reset, *pace;
};
static QuotaUI qui[2];
static lv_obj_t *qPlan, *qUpd, *qTitle, *qEmpty;
struct QuotaData {
  char name[40], reset[48], pace[64];
  int pct;
  bool warn;
};
static QuotaData qd[6];
static int qCount = 0, qOffset = 0;
static uint32_t qRot = 0;

static void buildQuotas(lv_obj_t *p) {
  lv_obj_t *c = card(p, 4, 4, 312, 220);
  lbl(c, &pb_f16m, C_CLAUDE, 12, 9, FA(I_AST));
  qTitle = lbl(c, &pb_f16m, C_TXT, 32, 9, "Claude");
  qPlan = lbl(c, &pb_f12, C_CLAUDE, 96, 12, "", 120);
  qUpd = lbl(c, &pb_f12, C_DIM, 200, 12, "", 100, LV_TEXT_ALIGN_RIGHT);
  qEmpty = lbl(c, &pb_f14, C_DIM, 0, 100, tr(T_WAITING_DATA), 312, LV_TEXT_ALIGN_CENTER);
  for (int i = 0; i < 2; i++) {
    int cx = i == 0 ? 78 : 234;
    QuotaUI &q = qui[i];
    q.arc = lv_arc_create(c);
    lv_obj_remove_style_all(q.arc);
    lv_obj_set_size(q.arc, 100, 100);
    lv_obj_set_pos(q.arc, cx - 50, 38);
    lv_arc_set_bg_angles(q.arc, 0, 360);
    lv_arc_set_rotation(q.arc, 270);
    lv_arc_set_range(q.arc, 0, 100);
    lv_arc_set_value(q.arc, 0);
    lv_obj_set_style_arc_width(q.arc, 9, LV_PART_MAIN);
    lv_obj_set_style_arc_color(q.arc, lv_color_hex(C_TRACK), LV_PART_MAIN);
    lv_obj_set_style_arc_width(q.arc, 9, LV_PART_INDICATOR);
    lv_obj_set_style_arc_color(q.arc, lv_color_hex(C_CLAUDE), LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(q.arc, true, LV_PART_INDICATOR);
    lv_obj_clear_flag(q.arc, LV_OBJ_FLAG_CLICKABLE);
    q.pct = lbl(c, &pb_f28m, C_TXT, cx - 50, 72, "", 100, LV_TEXT_ALIGN_CENTER);
    q.name = lbl(c, &pb_f16m, C_TXT, cx - 76, 146, "", 152, LV_TEXT_ALIGN_CENTER);
    q.reset = lbl(c, &pb_f12, C_TXT2, cx - 76, 166, "", 152, LV_TEXT_ALIGN_CENTER);
    q.pace = lbl(c, &pb_f12, C_RED, cx - 76, 182, "", 152, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_WRAP);
  }
}

static void showQuotas() {
  lv_obj_add_flag(qEmpty, LV_OBJ_FLAG_HIDDEN);
  if (qCount == 0) lv_obj_clear_flag(qEmpty, LV_OBJ_FLAG_HIDDEN);
  for (int i = 0; i < 2; i++) {
    int k = qOffset + i;
    QuotaUI &q = qui[i];
    bool vis = k < qCount;
    lv_obj_t *objs[] = {q.arc, q.pct, q.name, q.reset, q.pace};
    for (auto o : objs) {
      if (vis) lv_obj_clear_flag(o, LV_OBJ_FLAG_HIDDEN);
      else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
    }
    if (!vis) continue;
    lv_arc_set_value(q.arc, constrain(qd[k].pct, 0, 100));
    lv_obj_set_style_arc_color(q.arc, lv_color_hex(qd[k].pct >= 90 ? C_RED : C_CLAUDE), LV_PART_INDICATOR);
    char b[12];
    snprintf(b, sizeof b, "%d%%", qd[k].pct);
    setTxt(q.pct, b);
    setTxt(q.name, qd[k].name);
    setTxt(q.reset, qd[k].reset);
    setTxt(q.pace, qd[k].pace);
    setCol(q.pace, qd[k].warn ? C_RED : C_DIM);
  }
}

// ================================================================= PAGE 2: SESSIONS + GITHUB
struct SessRow {
  lv_obj_t *box, *dot, *name, *sub, *time;
};
static SessRow srow[6];
static lv_obj_t *sSum, *sEmpty, *ghUser, *ghBell, *ghRevN, *ghRevT, *ghPrN, *ghPrT;

static void buildSessions(lv_obj_t *p) {
  lv_obj_t *c = card(p, 4, 4, 196, 220);
  lbl(c, &pb_f11b, C_CLAUDE, 10, 8, tr(T_SESSIONS));
  sSum = lbl(c, &pb_f12, C_DIM, 74, 7, "", 116);
  sEmpty = lbl(c, &pb_f14, C_DIM, 0, 100, tr(T_NO_SESSIONS), 196, LV_TEXT_ALIGN_CENTER);
  for (int i = 0; i < 6; i++) {
    SessRow &r = srow[i];
    r.box = box(c, 6, 26 + i * 32, 184, 29, C_CARD2, 8);
    r.dot = box(r.box, 8, 11, 7, 7, C_DIM, 4);
    r.name = lbl(r.box, &pb_f14, C_TXT, 22, 0, "", 100);
    r.sub = lbl(r.box, &pb_f12, C_DIM, 22, 15, "", 100);
    r.time = lbl(r.box, &pb_f12, C_DIM, 106, 8, "", 72, LV_TEXT_ALIGN_RIGHT);
    lv_obj_add_flag(r.box, LV_OBJ_FLAG_HIDDEN);
  }
  lv_obj_t *g = card(p, 204, 4, 112, 220);
  lbl(g, &pb_f11b, C_TXT2, 8, 8, tr(T_GITHUB));
  ghBell = lbl(g, &pb_f12, C_TXT2, 56, 7, "", 48, LV_TEXT_ALIGN_RIGHT);
  ghUser = lbl(g, &pb_f12, C_DIM, 8, 24, "", 96);
  lbl(g, &pb_f11b, C_DIM, 8, 50, tr(T_REVIEWS));
  ghRevN = lbl(g, &pb_f12, C_TXT, 76, 49, "", 28, LV_TEXT_ALIGN_RIGHT);
  ghRevT = lbl(g, &pb_f12, C_TXT, 8, 66, "", 96, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_WRAP);
  lbl(g, &pb_f11b, C_DIM, 8, 122, tr(T_MY_PRS));
  ghPrN = lbl(g, &pb_f12, C_TXT, 76, 121, "", 28, LV_TEXT_ALIGN_RIGHT);
  ghPrT = lbl(g, &pb_f12, C_TXT, 8, 138, "", 96, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_WRAP);
}

// ================================================================= PAGE 3: SYSTEM
struct ChartCard {
  lv_obj_t *val, *unit, *name, *badge, *badgeLbl, *chart;
  lv_chart_series_t *s1, *s2;
};
static ChartCard sCpu, sGpu, sNet;
static lv_obj_t *sUp, *sRamT, *sRamB, *sSwapT, *sSwapB, *sDiskT, *sDiskB, *sNetD, *sNetU, *sPing;

static void buildUsageCard(lv_obj_t *p, ChartCard &cc, int x, const char *title, uint32_t col) {
  lv_obj_t *c = card(p, x, 4, 154, 108);
  cc.chart = chart(c, 2, 64, 150, 42, 60);
  cc.s1 = lv_chart_add_series(cc.chart, lv_color_hex(col), LV_CHART_AXIS_PRIMARY_Y);
  lbl(c, &pb_f11b, col, 8, 8, title);
  cc.badge = box(c, 102, 5, 46, 18, C_CARD2, 9);
  cc.badgeLbl = lbl(cc.badge, &pb_f12, C_TXT2, 0, 2, "", 46, LV_TEXT_ALIGN_CENTER);
  lv_obj_add_flag(cc.badge, LV_OBJ_FLAG_HIDDEN);
  cc.val = lbl(c, &pb_f28m, C_TXT, 7, 20, "--");
  cc.unit = lbl(c, &pb_f12, C_TXT2, 40, 36, "%");
  cc.name = lbl(c, &pb_f12, C_DIM, 8, 52, "", 138);
}

static void buildSystem(lv_obj_t *p) {
  buildUsageCard(p, sCpu, 4, tr(T_PROCESSOR), C_TEAL);
  buildUsageCard(p, sGpu, 162, tr(T_GRAPHICS), C_LIME);

  lv_obj_t *m = card(p, 4, 116, 154, 108);
  lbl(m, &pb_f11b, C_PURPLE, 8, 8, tr(T_MEMORY));
  sUp = lbl(m, &pb_f12, C_DIM, 62, 7, "", 84, LV_TEXT_ALIGN_RIGHT);
  lbl(m, &pb_f12, C_TXT2, 8, 26, "RAM");
  sRamT = lbl(m, &pb_f12, C_TXT, 56, 26, "", 90, LV_TEXT_ALIGN_RIGHT);
  sRamB = bar(m, 8, 42, 138, 5, C_PURPLE);
  lbl(m, &pb_f12, C_TXT2, 8, 52, tr(T_SWAP));
  sSwapT = lbl(m, &pb_f12, C_TXT, 56, 52, "", 90, LV_TEXT_ALIGN_RIGHT);
  sSwapB = bar(m, 8, 68, 138, 5, C_PINK);
  lbl(m, &pb_f12, C_TXT2, 8, 78, tr(T_DISK));
  sDiskT = lbl(m, &pb_f12, C_TXT, 56, 78, "", 90, LV_TEXT_ALIGN_RIGHT);
  sDiskB = bar(m, 8, 94, 138, 5, C_GREYBAR);

  lv_obj_t *n = card(p, 162, 116, 154, 108);
  sNet.chart = chart(n, 2, 46, 150, 60, 60);
  sNet.s1 = lv_chart_add_series(sNet.chart, lv_color_hex(C_ORANGE), LV_CHART_AXIS_PRIMARY_Y);
  sNet.s2 = lv_chart_add_series(sNet.chart, lv_color_hex(C_BLUE), LV_CHART_AXIS_PRIMARY_Y);
  lv_obj_set_style_line_width(sNet.chart, 1, LV_PART_ITEMS);
  lbl(n, &pb_f11b, C_ORANGE, 8, 8, tr(T_NETWORK));
  sPing = lbl(n, &pb_f12, C_DIM, 44, 7, "", 102, LV_TEXT_ALIGN_RIGHT);
  sNetD = lbl(n, &pb_f12, C_ORANGE, 8, 25, "");
  sNetU = lbl(n, &pb_f12, C_BLUE, 80, 25, "");
}

// ================================================================= PAGE 4: PROCESSES
struct ProcRow {
  lv_obj_t *box, *badge, *letter, *name, *bar, *pct, *mem;
};
static ProcRow prow[12];
static lv_obj_t *pSum, *pBtnCpu, *pBtnRam, *pEmpty;
static bool sortRam = false;
static const char *CMD_SORT_CPU = "{\"c\":\"sort\",\"k\":\"cpu\"}";
static const char *CMD_SORT_RAM = "{\"c\":\"sort\",\"k\":\"ram\"}";
static const uint32_t BADGE_COLS[] = {0x8b45ff, 0xff2d95, 0x00d68a, 0xff7a00, 0x2f7dff, 0xffc400, 0x00c9b0, 0xff3030};

static void sortBtnStyle() {
  lv_obj_set_style_bg_color(pBtnCpu, lv_color_hex(sortRam ? C_CARD2 : 0x3a464b), 0);
  lv_obj_set_style_bg_color(pBtnRam, lv_color_hex(sortRam ? 0x3a464b : C_CARD2), 0);
}
static void sortCb(lv_event_t *e) {
  sortRam = lv_event_get_user_data(e) == (void *)CMD_SORT_RAM;
  sortBtnStyle();
  send_cmd((const char *)lv_event_get_user_data(e));
}

static void buildProcs(lv_obj_t *p) {
  lbl(p, &pb_f11b, C_PINK, 8, 7, tr(T_PROCESSES));
  pSum = lbl(p, &pb_f12, C_DIM, 72, 6, "", 162);
  pBtnCpu = button(p, 240, 3, 36, 18, C_CARD2, 9, nullptr);
  lv_obj_add_event_cb(pBtnCpu, sortCb, LV_EVENT_CLICKED, (void *)CMD_SORT_CPU);
  lv_obj_center(lbl(pBtnCpu, &pb_f11b, C_TXT, 0, 0, "CPU"));
  pBtnRam = button(p, 280, 3, 36, 18, C_CARD2, 9, nullptr);
  lv_obj_add_event_cb(pBtnRam, sortCb, LV_EVENT_CLICKED, (void *)CMD_SORT_RAM);
  lv_obj_center(lbl(pBtnRam, &pb_f11b, C_TXT, 0, 0, "RAM"));
  sortBtnStyle();
  pEmpty = lbl(p, &pb_f14, C_DIM, 0, 110, tr(T_READING_PROCS), 320, LV_TEXT_ALIGN_CENTER);
  for (int i = 0; i < 12; i++) {
    int col = i / 6, row = i % 6;
    ProcRow &r = prow[i];
    r.box = box(p, 4 + col * 158, 25 + row * 33, 154, 30, C_CARD, 8);
    r.badge = box(r.box, 5, 5, 20, 20, BADGE_COLS[0], 6);
    r.letter = lbl(r.badge, &pb_f11b, 0xffffff, 0, 3, "", 20, LV_TEXT_ALIGN_CENTER);
    r.name = lbl(r.box, &pb_f12, C_TXT, 30, 2, "", 82);
    r.bar = bar(r.box, 30, 21, 64, 3, C_PINK);
    r.pct = lbl(r.box, &pb_f12, C_TXT, 104, 2, "", 46, LV_TEXT_ALIGN_RIGHT);
    r.mem = lbl(r.box, &pb_f12, C_DIM, 96, 15, "", 54, LV_TEXT_ALIGN_RIGHT);
    lv_obj_add_flag(r.box, LV_OBJ_FLAG_HIDDEN);
  }
}

// ================================================================= PAGE 5: SHORTCUTS
struct ShortcutUI {
  lv_obj_t *btn, *icon, *label, *dot;
  char id[32];
  char cmd[64];
};
static ShortcutUI sc[12];
static int scCount = 0;
static lv_obj_t *scEmpty;

static const char *shortcutGlyph(const char *key) {
  struct { const char *k; uint16_t cp; } M[] = {
      {"terminal", 0xf120}, {"folder", 0xf07b}, {"code", 0xf121},   {"globe", 0xf0ac},  {"headphones", 0xf025},
      {"calculator", 0xf1ec}, {"cog", 0xf013}, {"chart", 0xf201},   {"mute", 0xf6a9},   {"moon", 0xf186},
      {"lock", 0xf023},     {"power", 0xf011}, {"music", 0xf001},   {"desktop", 0xf108}, {"robot", 0xf544},
      {"github", 0xf09b},   {"bolt", 0xf0e7},  {"wifi", 0xf1eb},    {"volume", 0xf028}};
  for (auto &m : M)
    if (!strcmp(m.k, key)) return FA(m.cp);
  return nullptr;
}

static void buildShortcuts(lv_obj_t *p) {
  scEmpty = lbl(p, &pb_f14, C_DIM, 0, 110, tr(T_NO_SHORTCUTS), 320, LV_TEXT_ALIGN_CENTER);
  for (int i = 0; i < 12; i++) {
    int col = i % 4, row = i / 4;
    ShortcutUI &s = sc[i];
    s.btn = button(p, 2 + col * 80, 4 + row * 74, 76, 70, C_CARD, 12, nullptr);
    s.icon = lbl(s.btn, &pb_i24, C_TXT, 0, 12, "", 76, LV_TEXT_ALIGN_CENTER);
    s.label = lbl(s.btn, &pb_f12, C_TXT, 3, 47, "", 70, LV_TEXT_ALIGN_CENTER);
    s.dot = box(s.btn, 62, 7, 7, 7, C_GREEN, 4);
    lv_obj_add_flag(s.dot, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s.btn, LV_OBJ_FLAG_HIDDEN);
  }
}

// ================================================================= PAGE 6: MUSIC
static lv_obj_t *muVol, *muVolLbl, *muMuteIco, *muClock, *muDate;
struct FcRow {
  lv_obj_t *day, *icon, *temps;
};
static FcRow fc[5];
static const char *CMD_MUTE = "{\"c\":\"mute\"}";

static void volCb(lv_event_t *e) {
  lv_obj_t *s = lv_event_get_target(e);
  int v = lv_slider_get_value(s);
  char b[48];
  snprintf(b, sizeof b, "%d", v);
  setTxt(muVolLbl, b);
  if (lv_event_get_code(e) == LV_EVENT_RELEASED) {
    snprintf(b, sizeof b, "{\"c\":\"vol\",\"l\":%d}", v);
    send_cmd(b);
  }
}

static void buildMusic(lv_obj_t *p) {
  lv_obj_t *c = card(p, 4, 4, 206, 220);
  lbl(c, &pb_f11b, C_TEAL, 10, 8, "MEDIA");
  lv_obj_t *art = box(c, 10, 26, 64, 64, 0x0a6e60, 10);
  lv_obj_center(lbl(art, &pb_i32, 0xa8fff0, 0, 0, FA(I_MUSIC)));
  MediaUI &m = mui[1];
  m.title = lbl(c, &pb_f16m, C_TXT, 82, 26, "", 116);
  lv_obj_set_height(m.title, 42);
  m.artist = lbl(c, &pb_f12, C_TXT2, 82, 64, "", 116);
  m.app = lbl(c, &pb_f12, C_DIM, 82, 79, "", 116);
  m.bar = bar(c, 10, 102, 186, 4, C_TXT2);
  m.pos = lbl(c, &pb_f12, C_DIM, 10, 110, "0:00");
  m.dur = lbl(c, &pb_f12, C_DIM, 136, 110, "0:00", 60, LV_TEXT_ALIGN_RIGHT);
  lv_obj_t *b;
  b = button(c, 34, 136, 38, 38, C_CARD, 19, CMD_PREV);
  lv_obj_center(lbl(b, &pb_i24, C_TXT2, 0, 0, FA(I_PREV)));
  b = button(c, 81, 132, 46, 46, 0xffffff, 23, CMD_PLAY);
  m.playIco = lbl(b, &pb_i24, 0x111518, 0, 0, FA(I_PLAY));
  lv_obj_center(m.playIco);
  b = button(c, 136, 136, 38, 38, C_CARD, 19, CMD_NEXT);
  lv_obj_center(lbl(b, &pb_i24, C_TXT2, 0, 0, FA(I_NEXT)));
  // volume
  b = button(c, 8, 184, 30, 30, C_CARD, 15, CMD_MUTE);
  muMuteIco = lbl(b, &pb_i18, C_TXT2, 0, 0, FA(I_VOLUP));
  lv_obj_center(muMuteIco);
  muVol = lv_slider_create(c);
  lv_obj_remove_style_all(muVol);
  lv_obj_set_pos(muVol, 50, 196);
  lv_obj_set_size(muVol, 112, 6);
  lv_slider_set_range(muVol, 0, 100);
  lv_obj_set_style_bg_color(muVol, lv_color_hex(C_TRACK), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(muVol, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_style_radius(muVol, 3, LV_PART_MAIN);
  lv_obj_set_style_bg_color(muVol, lv_color_hex(0xffffff), LV_PART_INDICATOR);
  lv_obj_set_style_bg_opa(muVol, LV_OPA_COVER, LV_PART_INDICATOR);
  lv_obj_set_style_radius(muVol, 3, LV_PART_INDICATOR);
  lv_obj_set_style_bg_color(muVol, lv_color_white(), LV_PART_KNOB);
  lv_obj_set_style_bg_opa(muVol, LV_OPA_COVER, LV_PART_KNOB);
  lv_obj_set_style_radius(muVol, LV_RADIUS_CIRCLE, LV_PART_KNOB);
  lv_obj_set_style_pad_all(muVol, 6, LV_PART_KNOB);
  lv_obj_set_ext_click_area(muVol, 12);
  lv_obj_add_event_cb(muVol, volCb, LV_EVENT_VALUE_CHANGED, nullptr);
  lv_obj_add_event_cb(muVol, volCb, LV_EVENT_RELEASED, nullptr);
  muVolLbl = lbl(c, &pb_f12, C_TXT2, 166, 191, "", 32, LV_TEXT_ALIGN_RIGHT);

  // clock
  lv_obj_t *k = card(p, 214, 4, 102, 62);
  muClock = lbl(k, &pb_f28m, C_TXT, 0, 6, "--:--", 102, LV_TEXT_ALIGN_CENTER);
  muDate = lbl(k, &pb_f12, C_TXT2, 0, 40, "", 102, LV_TEXT_ALIGN_CENTER);
  // forecast
  lv_obj_t *f = card(p, 214, 70, 102, 154);
  for (int i = 0; i < 5; i++) {
    int y = 8 + i * 29;
    fc[i].day = lbl(f, &pb_f12, C_TXT2, 7, y + 3, "", 28);
    fc[i].icon = lbl(f, &pb_i18, C_TXT, 32, y, "", 24, LV_TEXT_ALIGN_CENTER);
    fc[i].temps = lbl(f, &pb_f12, C_TXT, 54, y + 3, "", 44, LV_TEXT_ALIGN_RIGHT);
  }
}

// ================================================================= PAGE 7: EVERY COMPUTER
// One card per computer: CPU, GPU, RAM, network ({"t":"all"} every 2 s). 2 computers: bars and sparklines;
// 3-4: bars; 5-6: numbers only. A tap shows that computer on Home.
static void choosePc(int i);
struct AllCard {
  lv_obj_t *box, *dot, *name, *sub, *off;
  lv_obj_t *lab[4], *bar[4], *val[4], *ch[4];
  lv_chart_series_t *ser[4];
};
static AllCard acd[MAX_PCS];
static int acCount = -1;
static lv_obj_t *allTile;
static float netRing[MAX_PCS][30];
static int netRi[MAX_PCS];
static uint8_t allOk[MAX_PCS];
static int allCl[MAX_PCS];
static const uint32_t METRIC_COL[4] = {C_TEAL, C_LIME, C_PURPLE, C_ORANGE};

static void buildAll(lv_obj_t *p) { allTile = p; }

static void cardCb(lv_event_t *e) {
  int i = (int)(intptr_t)lv_event_get_user_data(e);
  choosePc(i);
  ui_goto_page(0);
}

static void layoutCards(int n) {
  lv_obj_clean(allTile);
  memset(acd, 0, sizeof acd);
  memset(netRing, 0, sizeof netRing);
  memset(netRi, 0, sizeof netRi);
  acCount = n;
  const TextId names[4] = {T_CPU, T_GPU, T_RAM, T_NET};
  for (int i = 0; i < n; i++) {
    AllCard &c = acd[i];
    int cw, ch, x, y, rowY, rowStep;
    if (n <= 2) {
      cw = 154; ch = 220; x = 4 + i * 158; y = 4; rowY = 46; rowStep = 44;
    } else if (n <= 4) {
      cw = 154; ch = 104; x = 4 + (i % 2) * 158; y = 4 + (i / 2) * 108; rowY = 36; rowStep = 17;
    } else {
      cw = 102; ch = 104; x = 4 + (i % 3) * 105; y = 4 + (i / 3) * 108; rowY = 38; rowStep = 15;
    }
    c.box = card(allTile, x, y, cw, ch);
    lv_obj_add_flag(c.box, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(c.box, cardCb, LV_EVENT_CLICKED, (void *)(intptr_t)i);
    lv_obj_set_style_border_color(c.box, lv_color_hex(C_TEAL), 0);
    c.dot = lbl(c.box, &pb_f12, C_DIM, 8, 8, FA(I_CIRCLE));
    c.name = lbl(c.box, &pb_f16m, C_TXT, 26, 4, "", cw - 34);
    c.sub = lbl(c.box, &pb_f12, C_DIM, 8, 22, "", cw - 16);
    c.off = lbl(c.box, &pb_f12, C_RED, 8, rowY + 4, tr(T_NOT_REACHABLE), cw - 16);
    for (int r = 0; r < 4; r++) {
      int ry = rowY + r * rowStep;
      c.lab[r] = lbl(c.box, &pb_f11b, METRIC_COL[r], 8, ry, tr(names[r]));
      if (n <= 4) {
        c.bar[r] = bar(c.box, 42, ry + 4, cw - 104, 4, METRIC_COL[r]);
        c.val[r] = lbl(c.box, &pb_f12, C_TXT, cw - 60, ry - 1, "--", 52, LV_TEXT_ALIGN_RIGHT);
      } else {
        c.val[r] = lbl(c.box, &pb_f12, C_TXT, 40, ry - 1, "--", cw - 48, LV_TEXT_ALIGN_RIGHT);
      }
      if (n <= 2) {
        c.ch[r] = chart(c.box, 8, ry + 14, cw - 16, 22, 40);
        c.ser[r] = lv_chart_add_series(c.ch[r], lv_color_hex(METRIC_COL[r]), LV_CHART_AXIS_PRIMARY_Y);
        lv_obj_set_style_line_width(c.ch[r], 1, LV_PART_ITEMS);
        lv_obj_set_style_line_opa(c.ch[r], LV_OPA_70, LV_PART_ITEMS);
      }
    }
  }
}

// names, links, the on-screen border and the reachable state; values come from onAll
static void refreshCards() {
  for (int i = 0; i < acCount && i < pcCount; i++) {
    AllCard &c = acd[i];
    setTxt(c.name, pcName[i]);
    char b[48];
    if (allCl[i] >= 0) snprintf(b, sizeof b, "%s · Claude %d%%", pcVia[i], allCl[i]);
    else strlcpy(b, pcVia[i], sizeof b);
    setTxt(c.sub, b);
    lv_obj_set_style_border_width(c.box, i == pcActive ? 2 : 0, 0);
    uint8_t ok = allOk[i];
    setCol(c.dot, ok == 1 ? C_GREEN : ok == 0 ? C_RED : C_DIM);
    if (ok == 0) lv_obj_clear_flag(c.off, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(c.off, LV_OBJ_FLAG_HIDDEN);
    for (int r = 0; r < 4; r++) {
      lv_obj_t *parts[4] = {c.lab[r], c.bar[r], c.val[r], c.ch[r]};
      for (lv_obj_t *o : parts) {
        if (!o) continue;
        if (ok == 0) lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_clear_flag(o, LV_OBJ_FLAG_HIDDEN);
      }
    }
  }
}

static void onAll(JsonDocument &d) {
  JsonArray l = d["l"].as<JsonArray>();
  int n = min((int)l.size(), MAX_PCS);
  if (n < 2) return;
  if (n != acCount) layoutCards(n);
  int i = 0;
  for (JsonObject o : l) {
    if (i >= n) break;
    AllCard &c = acd[i];
    allOk[i] = (uint8_t)(o["ok"] | 2);
    allCl[i] = o["cl"].isNull() ? -1 : o["cl"].as<int>();
    if (allOk[i] == 1) {
      const char *keys[3] = {"c", "g", "r"};
      for (int r = 0; r < 3; r++) {
        bool have = !o[keys[r]].isNull();
        int v = have ? constrain(o[keys[r]].as<int>(), 0, 100) : 0;
        char b[12];
        if (have) snprintf(b, sizeof b, "%d%%", v);
        else strlcpy(b, "--", sizeof b);
        setTxt(c.val[r], b);
        setCol(c.val[r], have && v >= 90 ? C_RED : C_TXT);
        if (c.bar[r]) lv_bar_set_value(c.bar[r], v * 10, LV_ANIM_OFF);
        if (c.ch[r]) lv_chart_set_next_value(c.ch[r], c.ser[r], have ? v : LV_CHART_POINT_NONE);
      }
      // network: download relative to this computer's recent maximum, like the network charts
      float nd = o["n"] | 0.0f;
      netRing[i][netRi[i]] = nd;
      netRi[i] = (netRi[i] + 1) % 30;
      float mx = 0;
      for (float v : netRing[i]) mx = max(mx, v);
      int pct = mx > 0 ? (int)(nd * 100 / mx) : 0;
      char b[20];
      fmtRateStr(nd, b, sizeof b);
      setTxt(c.val[3], b);
      if (c.bar[3]) lv_bar_set_value(c.bar[3], pct * 10, LV_ANIM_OFF);
      if (c.ch[3]) lv_chart_set_next_value(c.ch[3], c.ser[3], pct);
    }
    i++;
  }
  refreshCards();
}

// ================================================================= navigation
static void updateDots() {  // one dot per visible page, in swipe order
  int total = 0;
  for (int v = 0; v < nVisible; v++) total += (order[v] == curPage ? 14 : 5) + 6;
  total -= 6;
  int x = (320 - total) / 2;
  for (int v = 0; v < NPAGES; v++) {
    if (v >= nVisible) {
      lv_obj_add_flag(dots[v], LV_OBJ_FLAG_HIDDEN);
      continue;
    }
    bool a = order[v] == curPage;
    lv_obj_clear_flag(dots[v], LV_OBJ_FLAG_HIDDEN);
    lv_obj_set_width(dots[v], a ? 14 : 5);
    lv_obj_set_style_bg_color(dots[v], lv_color_hex(a ? 0xffffff : 0x4a5559), 0);
    lv_obj_set_x(dots[v], x);
    x += (a ? 14 : 5) + 6;
  }
}

// Places the tiles in swipe order: Home, [every computer], quotas ... music. A hidden tile goes far right, out of the
// scroll range (LVGL leaves hidden children out of it), so no empty page is left.
static void layoutTiles() {
  allShown = pcCount >= 2;
  nVisible = 0;
  order[nVisible++] = 0;
  if (allShown) order[nVisible++] = PAGE_ALL;
  for (int i = 1; i < PAGE_ALL; i++) order[nVisible++] = i;
  for (int v = 0; v < nVisible; v++) {
    lv_obj_t *t = tiles[order[v]];
    lv_obj_clear_flag(t, LV_OBJ_FLAG_HIDDEN);
    lv_obj_set_pos(t, v * 320, 0);
    ((lv_tileview_tile_t *)t)->dir =
        (lv_dir_t)((v > 0 ? LV_DIR_LEFT : 0) | (v < nVisible - 1 ? LV_DIR_RIGHT : 0));
  }
  if (!allShown) {
    lv_obj_add_flag(tiles[PAGE_ALL], LV_OBJ_FLAG_HIDDEN);
    lv_obj_set_pos(tiles[PAGE_ALL], 9 * 320, 0);
    if (curPage == PAGE_ALL) curPage = 0;
  }
  lv_obj_set_tile(tv, tiles[curPage], LV_ANIM_OFF);
  updateDots();
}

static void tvCb(lv_event_t *e) {
  lv_obj_t *t = lv_tileview_get_tile_act(tv);
  for (int i = 0; i < NPAGES; i++)
    if (tiles[i] == t && curPage != i) {
      curPage = i;
      updateDots();
      char b[32];
      snprintf(b, sizeof b, "{\"c\":\"page\",\"n\":%d}", i);
      send_cmd(b);
    }
}

void ui_goto_page(int n) {
  if (n < 0 || n >= NPAGES) return;
  if (lv_obj_has_flag(tiles[n], LV_OBJ_FLAG_HIDDEN)) return;  // the page with every computer, with only one
  lv_obj_set_tile(tv, tiles[n], LV_ANIM_OFF);
  curPage = n;
  updateDots();
  char b[32];
  snprintf(b, sizeof b, "{\"c\":\"page\",\"n\":%d}", n);
  send_cmd(b);
}

void ui_init() {
  lv_obj_t *scr = lv_scr_act();
  lv_obj_set_style_bg_color(scr, lv_color_hex(C_BG), 0);
  lv_obj_set_style_bg_grad_color(scr, lv_color_hex(C_BG2), 0);
  lv_obj_set_style_bg_grad_dir(scr, LV_GRAD_DIR_VER, 0);
  lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);

  tv = lv_tileview_create(scr);
  lv_obj_set_style_bg_opa(tv, LV_OPA_TRANSP, 0);
  lv_obj_set_scrollbar_mode(tv, LV_SCROLLBAR_MODE_OFF);
  void (*builders[NPAGES])(lv_obj_t *) = {buildHome, buildQuotas, buildSessions, buildSystem,
                                          buildProcs, buildShortcuts, buildMusic, buildAll};
  for (int i = 0; i < NPAGES; i++) {
    lv_dir_t dir = (lv_dir_t)((i > 0 ? LV_DIR_LEFT : 0) | (i < NPAGES - 1 ? LV_DIR_RIGHT : 0));
    tiles[i] = lv_tileview_add_tile(tv, i, 0, dir);
    lv_obj_set_style_bg_opa(tiles[i], LV_OPA_TRANSP, 0);
    lv_obj_set_style_pad_all(tiles[i], 0, 0);
    lv_obj_set_style_border_width(tiles[i], 0, 0);
    lv_obj_set_scrollbar_mode(tiles[i], LV_SCROLLBAR_MODE_OFF);
    builders[i](tiles[i]);
  }
  lv_obj_add_event_cb(tv, tvCb, LV_EVENT_VALUE_CHANGED, nullptr);

  for (int i = 0; i < NPAGES; i++) {
    dots[i] = box(lv_layer_top(), 0, 230, 5, 5, 0x4a5559, 3);
  }
  layoutTiles();

  // initial state
  char hb[64];
  snprintf(hb, sizeof hb, "#ef4444 %s#  %s", FA(I_CIRCLE), tr(T_WAITING_PC));
  setTxt(hHdr, hb);
  for (auto &m : mui) {
    setTxt(m.title, tr(T_NO_MEDIA));
  }
}

// ================================================================= updates from messages
static void updateHeader() {
  char b[160], who[48];
  const char *more = pcCount > 1 ? FA(I_DOWN) : "";  // tap to choose another computer
  if (switching || !ui_link_ok()) {
    if (pcCount > 1 && pcActive < pcCount) {
      bool waiting = switching && pcOk[pcActive] != 0;  // just chosen and not known to be down
      snprintf(who, sizeof who, tr(waiting ? T_PC_CONNECTING : T_PC_UNREACHABLE), pcName[pcActive]);
    } else {
      strlcpy(who, tr(T_PC_OFFLINE), sizeof who);
    }
    snprintf(b, sizeof b, "#%s %s#  %s %s", switching ? "f59e0b" : "ef4444", FA(I_CIRCLE), who, more);
  } else {
    // "● asus ↓ · USB · Claude 65%"; the link (USB, Wi-Fi, Tailscale) goes first when it does not fit
    char cl[40] = "";
    if (claudePct >= 0) snprintf(cl, sizeof cl, " ·  Claude #ffffff %d%%#", claudePct);
    for (int withVia = 1; withVia >= 0; withVia--) {
      snprintf(b, sizeof b, "#22c55e %s#  %s%s%s%s%s%s", FA(I_CIRCLE), host, *more ? " " : "", more,
               withVia ? " · " : "", withVia ? via : "", cl);
      lv_point_t sz;
      lv_txt_get_size(&sz, b, &pb_f12, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_RECOLOR);
      if (sz.x <= 172) break;
    }
  }
  setTxt(hHdr, b);
}

// ---------------------------------------------------------------- computer picker (over every page)
static void closePicker() {
  if (pickBox) {
    lv_obj_del_async(pickBox);  // may be called from one of its own buttons' events
    pickBox = nullptr;
  }
}

// the picker and a card on the page with every computer both land here
static void choosePc(int i) {
  if (i < 0 || i >= pcCount) return;
  char b[32];
  snprintf(b, sizeof b, "{\"c\":\"pc\",\"n\":%d}", i);
  send_cmd(b);
  if (i != pcActive) {
    pcActive = i;
    switching = true;
    claudePct = -1;
    resetCharts();
    updateHeader();
    refreshCards();
    ui_toast(pcName[i], 1500);
  }
}

static void pickCb(lv_event_t *e) {
  int i = (int)(intptr_t)lv_event_get_user_data(e);
  closePicker();
  choosePc(i);
}

static void openPicker() {
  closePicker();
  pickBox = box(lv_layer_top(), 0, 0, 320, 240, 0x000000, 0, LV_OPA_COVER);
  lv_obj_add_flag(pickBox, LV_OBJ_FLAG_CLICKABLE);  // a tap outside the list closes it
  lv_obj_add_event_cb(pickBox, [](lv_event_t *) { closePicker(); }, LV_EVENT_CLICKED, nullptr);
  lbl(pickBox, &pb_f11b, C_TEAL, 20, 8, tr(T_COMPUTERS));
  for (int i = 0; i < pcCount; i++) {
    int y = 26 + i * 35;
    bool act = i == pcActive;
    lv_obj_t *r = box(pickBox, 16, y, 288, 31, act ? C_CARD2 : C_CARD, 10);
    lv_obj_add_flag(r, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(r, pickCb, LV_EVENT_CLICKED, (void *)(intptr_t)i);
    if (act) {
      lv_obj_set_style_border_width(r, 2, 0);
      lv_obj_set_style_border_color(r, lv_color_hex(C_TEAL), 0);
    }
    uint32_t dot = pcOk[i] == 1 ? C_GREEN : pcOk[i] == 0 ? C_RED : C_DIM;
    lbl(r, &pb_f12, dot, 10, 8, FA(I_CIRCLE));
    lbl(r, &pb_f16m, C_TXT2, 28, 6, FA(I_DESKTOP));
    lbl(r, &pb_f16m, act ? C_TXT : C_TXT2, 54, 6, pcName[i], 150);
    char v[24];
    bool usb = !strcmp(pcVia[i], "USB");
    snprintf(v, sizeof v, "%s %s", pcVia[i], pcVia[i][0] ? FA(usb ? I_USB : I_WIFI) : "");
    lbl(r, &pb_f12, C_DIM, 186, 9, v, 92, LV_TEXT_ALIGN_RIGHT);
  }
}

static void onPcs(JsonDocument &d) {
  JsonArray l = d["l"].as<JsonArray>();
  int n = 0;
  for (JsonObject o : l) {
    if (n >= MAX_PCS) break;
    strlcpy(pcName[n], o["n"] | "?", sizeof pcName[n]);
    strlcpy(pcVia[n], o["v"] | "", sizeof pcVia[n]);
    pcOk[n] = (uint8_t)(o["ok"] | 2);
    n++;
  }
  pcCount = n;
  int a = d["a"] | 0;
  if (a != pcActive) {  // the bridge chose another computer (its control port, or a restart)
    switching = true;
    claudePct = -1;
    resetCharts();
  }
  pcActive = (a >= 0 && a < n) ? a : 0;
  if (pickBox) openPicker();  // refresh the open list
  updateHeader();
  if ((pcCount >= 2) != allShown) layoutTiles();
  refreshCards();
}

static void updateMediaUI() {
  uint32_t pos = mPos;
  if (mHave && mPlaying) pos += millis() - mRx;
  if (mDur && pos > mDur) pos = mDur;
  char a[16], d[16];
  fmtMs(pos, a, sizeof a);
  fmtMs(mDur, d, sizeof d);
  for (auto &m : mui) {
    setTxt(m.pos, mHave ? a : "0:00");
    setTxt(m.dur, mHave ? d : "0:00");
    lv_bar_set_value(m.bar, (mHave && mDur) ? (int)((uint64_t)pos * 1000 / mDur) : 0, LV_ANIM_OFF);
    setTxt(m.playIco, FA(mHave && mPlaying ? I_PAUSE : I_PLAY));
  }
}

static void pushChart(lv_obj_t *c, lv_chart_series_t *s, int v) { lv_chart_set_next_value(c, s, v); }

// network charts autoscale (60-sample window)
static float netHistD[60], netHistU[60];
static int netIdx = 0;

// another computer on screen: its history starts empty instead of continuing the previous one's
static void resetCharts() {
  for (auto &t : st4) lv_chart_set_all_value(t.chart, t.ser, LV_CHART_POINT_NONE);
  for (ChartCard *c : {&sCpu, &sGpu, &sNet}) {
    if (c->s1) lv_chart_set_all_value(c->chart, c->s1, LV_CHART_POINT_NONE);
    if (c->s2) lv_chart_set_all_value(c->chart, c->s2, LV_CHART_POINT_NONE);
  }
  for (int i = 0; i < 60; i++) netHistD[i] = netHistU[i] = 0;
  netIdx = 0;
}

static void onState(JsonDocument &d) {
  baseLt = d["lt"].as<int64_t>();
  baseMs = millis();
  lastSt = millis();
  haveSt = true;
  strlcpy(host, d["host"] | "PC", sizeof host);
  strlcpy(via, d["via"] | "USB", sizeof via);
  switching = false;
  if (!d["cl"].isNull()) claudePct = d["cl"].as<int>();
  updateHeader();

  char b[64], u[16];
  // CPU
  int cpu = (int)((d["cpu"] | 0.0f) + 0.5f);
  snprintf(b, sizeof b, "%d", cpu);
  setTxt(st4[0].val, b);
  setTxt(sCpu.val, b);
  alignUnit(st4[0]);
  lv_obj_update_layout(sCpu.val);
  lv_obj_align_to(sCpu.unit, sCpu.val, LV_ALIGN_OUT_RIGHT_BOTTOM, 2, -5);
  if (!d["ct"].isNull()) {
    snprintf(b, sizeof b, "%d°C", (int)(d["ct"].as<float>() + 0.5f));
    setTxt(st4[0].sub, b);
    setTxt(sCpu.badgeLbl, b);
    lv_obj_clear_flag(sCpu.badge, LV_OBJ_FLAG_HIDDEN);
  } else {
    setTxt(st4[0].sub, "");
    lv_obj_add_flag(sCpu.badge, LV_OBJ_FLAG_HIDDEN);
  }
  setTxt(sCpu.name, d["cn"] | "");
  pushChart(st4[0].chart, st4[0].ser, cpu);
  pushChart(sCpu.chart, sCpu.s1, cpu);

  // GPU
  if (!d["gpu"].isNull()) {
    int g = d["gpu"].as<int>();
    snprintf(b, sizeof b, "%d", g);
    setTxt(st4[1].val, b);
    setTxt(sGpu.val, b);
    pushChart(st4[1].chart, st4[1].ser, g);
    pushChart(sGpu.chart, sGpu.s1, g);
  } else {
    setTxt(st4[1].val, "--");
    setTxt(sGpu.val, "--");
  }
  alignUnit(st4[1]);
  lv_obj_update_layout(sGpu.val);
  lv_obj_align_to(sGpu.unit, sGpu.val, LV_ALIGN_OUT_RIGHT_BOTTOM, 2, -5);
  setTxt(st4[1].sub, d["gs"] | "");
  setTxt(sGpu.name, d["gn"] | "");
  if (!d["gt"].isNull()) {
    snprintf(b, sizeof b, "%d°C", d["gt"].as<int>());
    setTxt(sGpu.badgeLbl, b);
    lv_obj_clear_flag(sGpu.badge, LV_OBJ_FLAG_HIDDEN);
  } else {
    lv_obj_add_flag(sGpu.badge, LV_OBJ_FLAG_HIDDEN);
  }

  // RAM / swap / disk
  float ru = d["ru"] | 0.0f, rt = d["rt"] | 0.0f, su = d["su"] | 0.0f, stt = d["sw"] | 0.0f;
  int rp = rt > 0 ? (int)(ru * 100 / rt + 0.5f) : 0;
  snprintf(b, sizeof b, "%d", rp);
  setTxt(st4[2].val, b);
  alignUnit(st4[2]);
  snprintf(b, sizeof b, ru >= 10 ? "%.0f / %.0f GB" : "%.1f / %.0f GB", ru, rt);  // fits the small tile
  setTxt(st4[2].sub, b);
  snprintf(b, sizeof b, "%.1f / %.0f GB", ru, rt);
  setTxt(sRamT, b);
  lv_bar_set_value(sRamB, rt > 0 ? (int)(ru * 1000 / rt) : 0, LV_ANIM_OFF);
  pushChart(st4[2].chart, st4[2].ser, rp);
  snprintf(b, sizeof b, "%.1f / %.0f GB", su, stt);
  setTxt(sSwapT, b);
  lv_bar_set_value(sSwapB, stt > 0 ? (int)(su * 1000 / stt) : 0, LV_ANIM_OFF);
  int dp = d["dp"] | -1;
  if (dp >= 0) {
    snprintf(b, sizeof b, "%d%%", dp);
    setTxt(sDiskT, b);
    lv_bar_set_value(sDiskB, dp * 10, LV_ANIM_OFF);
  }
  setTxt(sUp, d["upt"] | "");

  // network
  float nd = d["nd"] | 0.0f, nu = d["nu"] | 0.0f;
  fmtRate(nd, b, sizeof b, u, sizeof u);
  setTxt(st4[3].val, b);
  setTxt(st4[3].unit, u);
  alignUnit(st4[3]);
  char r2[24];
  fmtRateStr(nu, r2, sizeof r2);
  int pm = d["pm"] | -1;
  snprintf(b, sizeof b, "%s %s", FA(I_UP), r2);
  setTxt(st4[3].sub, b);
  fmtRateStr(nd, r2, sizeof r2);
  snprintf(b, sizeof b, "%s %s", FA(I_DOWN), r2);
  setTxt(sNetD, b);
  fmtRateStr(nu, r2, sizeof r2);
  snprintf(b, sizeof b, "%s %s", FA(I_UP), r2);
  setTxt(sNetU, b);
  lv_obj_update_layout(sNetD);
  lv_obj_align_to(sNetU, sNetD, LV_ALIGN_OUT_RIGHT_MID, 10, 0);
  if (pm >= 0) {
    int loss = d["pl"] | 0;  // packet loss only when there is some: the header has little room
    if (loss > 0) snprintf(b, sizeof b, "Ping %d ms · %d%%", pm, loss);
    else snprintf(b, sizeof b, "Ping %d ms", pm);
    setTxt(sPing, b);
  }
  netHistD[netIdx] = nd;
  netHistU[netIdx] = nu;
  netIdx = (netIdx + 1) % 60;
  float mx = 1024;
  for (int i = 0; i < 60; i++) mx = max(mx, max(netHistD[i], netHistU[i]));
  // charts work in 1/1000 of the maximum; the whole series is redrawn when the scale changes
  lv_chart_set_range(st4[3].chart, LV_CHART_AXIS_PRIMARY_Y, 0, 1000);
  lv_chart_set_range(sNet.chart, LV_CHART_AXIS_PRIMARY_Y, 0, 1000);
  lv_coord_t *a1 = lv_chart_get_y_array(st4[3].chart, st4[3].ser);
  lv_coord_t *a2 = lv_chart_get_y_array(sNet.chart, sNet.s1);
  lv_coord_t *a3 = lv_chart_get_y_array(sNet.chart, sNet.s2);
  for (int i = 0; i < 60; i++) {
    int k = (netIdx + i) % 60;  // oldest to newest
    lv_coord_t vd = (lv_coord_t)(netHistD[k] * 1000 / mx), vu = (lv_coord_t)(netHistU[k] * 1000 / mx);
    a2[i] = vd;
    a3[i] = vu;
    if (i >= 20) a1[i - 20] = vd;  // the small Home tile shows the last 40
  }
  lv_chart_set_x_start_point(st4[3].chart, st4[3].ser, 0);
  lv_chart_set_x_start_point(sNet.chart, sNet.s1, 0);
  lv_chart_set_x_start_point(sNet.chart, sNet.s2, 0);
  lv_chart_refresh(st4[3].chart);
  lv_chart_refresh(sNet.chart);

  // media
  JsonVariant m = d["m"];
  if (m.isNull()) {
    mHave = false;
    for (auto &x : mui) {
      setTxt(x.title, tr(T_NO_MEDIA));
      char pb[48];
      snprintf(pb, sizeof pb, tr(T_PRESS_PLAY), FA(I_PLAY));
      setTxt(x.artist, pb);
      if (x.app) setTxt(x.app, "");
    }
  } else {
    mHave = true;
    mPlaying = m["pl"] | false;
    mPos = m["pos"] | 0;
    mDur = m["dur"] | 0;
    mRx = millis();
    for (auto &x : mui) {
      const char *ti = m["ti"] | "";
      setTxt(x.title, *ti ? ti : tr(T_UNTITLED));
      setTxt(x.artist, m["ar"] | "");
      if (x.app) setTxt(x.app, m["app"] | "");
    }
  }
  updateMediaUI();

  // volume
  if (!d["vol"].isNull() && !lv_obj_has_state(muVol, LV_STATE_PRESSED)) {
    int v = d["vol"].as<int>();
    lv_slider_set_value(muVol, v, LV_ANIM_OFF);
    snprintf(b, sizeof b, "%d", v);
    setTxt(muVolLbl, b);
  }
  bool muted = d["mut"] | false;
  setTxt(muMuteIco, FA(muted ? I_MUTE : I_VOLUP));
  setCol(muMuteIco, muted ? C_RED : C_TXT2);

  // active toggles (shortcuts that switch something on)
  JsonArray on = d["on"].as<JsonArray>();
  for (int i = 0; i < scCount; i++) {
    bool act = false;
    for (JsonVariant v : on)
      if (!strcmp(v | "", sc[i].id)) act = true;
    if (act) lv_obj_clear_flag(sc[i].dot, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(sc[i].dot, LV_OBJ_FLAG_HIDDEN);
  }
}

static void onQuotas(JsonDocument &d) {
  setTxt(qPlan, d["plan"] | "");
  setTxt(qUpd, d["upd"] | "");
  setTxt(qTitle, d["prov"] | "Claude");
  lv_obj_update_layout(qTitle);
  lv_obj_align_to(qPlan, qTitle, LV_ALIGN_OUT_RIGHT_MID, 8, 1);
  qCount = 0;
  for (JsonVariant l : d["l"].as<JsonArray>()) {
    if (qCount >= 6) break;
    QuotaData &q = qd[qCount++];
    strlcpy(q.name, l["n"] | "", sizeof q.name);
    strlcpy(q.reset, l["r"] | "", sizeof q.reset);
    strlcpy(q.pace, l["pace"] | "", sizeof q.pace);
    q.pct = l["p"] | 0;
    q.warn = l["w"] | false;
  }
  if (!d["cl"].isNull()) claudePct = d["cl"].as<int>();
  if (qOffset >= qCount) qOffset = 0;
  showQuotas();
  updateHeader();
}

static uint32_t sessColor(const char *s) {
  if (!strcmp(s, "busy")) return C_ORANGE;
  if (!strcmp(s, "shell")) return C_BLUE;
  if (!strcmp(s, "waiting")) return 0xfacc15;
  return 0x4a5559;
}

static void onWork(JsonDocument &d) {
  setTxt(sSum, d["sum"] | "");
  JsonArray ss = d["s"].as<JsonArray>();
  int i = 0;
  for (JsonVariant s : ss) {
    if (i >= 6) break;
    SessRow &r = srow[i++];
    lv_obj_clear_flag(r.box, LV_OBJ_FLAG_HIDDEN);
    setTxt(r.name, s["n"] | "");
    setTxt(r.sub, s["d"] | "");
    setTxt(r.time, s["t"] | "");
    const char *st = s["st"] | "";
    lv_obj_set_style_bg_color(r.dot, lv_color_hex(sessColor(st)), 0);
    bool active = !strcmp(st, "busy") || !strcmp(st, "shell") || !strcmp(st, "waiting");
    setCol(r.name, active ? C_TXT : C_TXT2);
  }
  for (int k = i; k < 6; k++) lv_obj_add_flag(srow[k].box, LV_OBJ_FLAG_HIDDEN);
  if (i == 0) lv_obj_clear_flag(sEmpty, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(sEmpty, LV_OBJ_FLAG_HIDDEN);

  JsonVariant g = d["gh"];
  char b[64];
  if (g.isNull()) {
    setTxt(ghUser, tr(T_GH_NOT_SET));
    return;
  }
  snprintf(b, sizeof b, "@%s", (const char *)(g["u"] | ""));
  setTxt(ghUser, b);
  snprintf(b, sizeof b, "%s %d", FA(I_BELL), (int)(g["nt"] | 0));
  setTxt(ghBell, b);
  snprintf(b, sizeof b, "%d", (int)(g["rn"] | 0));
  setTxt(ghRevN, b);
  setTxt(ghRevT, g["rt"] | "");
  snprintf(b, sizeof b, "%d", (int)(g["pn"] | 0));
  setTxt(ghPrN, b);
  setTxt(ghPrT, g["pt"] | "");
}

static void onProcs(JsonDocument &d) {
  setTxt(pSum, d["sum"] | "");
  JsonArray g = d["g"].as<JsonArray>();
  float mx = 0.1f;
  for (JsonVariant v : g) mx = max(mx, sortRam ? v[2].as<float>() : v[1].as<float>());
  int i = 0;
  char b[32];
  for (JsonVariant v : g) {
    if (i >= 12) break;
    ProcRow &r = prow[i++];
    lv_obj_clear_flag(r.box, LV_OBJ_FLAG_HIDDEN);
    const char *name = v[0] | "?";
    setTxt(r.name, name);
    char L[2] = {(char)toupper((unsigned char)name[0]), 0};
    setTxt(r.letter, L);
    uint32_t h = 0;
    for (const char *c = name; *c; c++) h = h * 31 + (uint8_t)*c;
    lv_obj_set_style_bg_color(r.badge, lv_color_hex(BADGE_COLS[h % 8]), 0);
    float cpu = v[1] | 0.0f, mem = v[2] | 0.0f;
    snprintf(b, sizeof b, "%.1f%%", cpu);
    setTxt(r.pct, b);
    if (mem >= 1024) snprintf(b, sizeof b, "%.1f GB", mem / 1024);
    else snprintf(b, sizeof b, "%d MB", (int)mem);
    setTxt(r.mem, b);
    lv_bar_set_value(r.bar, (int)((sortRam ? mem : cpu) * 1000 / mx), LV_ANIM_OFF);
    lv_obj_set_style_bg_color(r.bar, lv_color_hex(sortRam ? C_PURPLE : C_PINK), LV_PART_INDICATOR);
  }
  for (int k = i; k < 12; k++) lv_obj_add_flag(prow[k].box, LV_OBJ_FLAG_HIDDEN);
  if (i == 0) lv_obj_clear_flag(pEmpty, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(pEmpty, LV_OBJ_FLAG_HIDDEN);
}

static const char *wxGlyph(const char *k) {
  struct { const char *k; uint16_t cp; } M[] = {{"sun", 0xf185},   {"moon", 0xf186},   {"cloudsun", 0xf6c4},
                                                {"cloudmoon", 0xf6c3}, {"cloud", 0xf0c2}, {"fog", 0xf75f},
                                                {"rain", 0xf73d},  {"showers", 0xf740}, {"snow", 0xf2dc},
                                                {"storm", 0xf0e7}};
  for (auto &m : M)
    if (!strcmp(m.k, k)) return FA(m.cp);
  return FA(0xf0c2);
}

static void onWeather(JsonDocument &d) {
  char b[96];
  setTxt(hWIcon, wxGlyph(d["ic"] | "cloud"));
  snprintf(b, sizeof b, "%d°", (int)lroundf(d["T"] | 0.0f));
  setTxt(hWTemp, b);
  lv_obj_update_layout(hWTemp);
  char feels[32];
  snprintf(feels, sizeof feels, tr(T_FEELS), (int)lroundf(d["fl"] | 0.0f));
  snprintf(b, sizeof b, "%s%d° %s%d°\n%s", FA(I_UP), (int)lroundf(d["hi"] | 0.0f), FA(I_DOWN),
           (int)lroundf(d["lo"] | 0.0f), feels);
  setTxt(hWSub, b);
  lv_obj_align_to(hWSub, hWTemp, LV_ALIGN_OUT_RIGHT_MID, 8, 2);
  snprintf(b, sizeof b, "%s · %s", (const char *)(d["c"] | ""), (const char *)(d["city"] | ""));
  setTxt(hWCond, b);
  int i = 0;
  for (JsonVariant v : d["d"].as<JsonArray>()) {
    if (i >= 5) break;
    setTxt(fc[i].day, v["dn"] | "");
    setTxt(fc[i].icon, wxGlyph(v["ic"] | "cloud"));
    snprintf(b, sizeof b, "%d°/%d°", (int)lroundf(v["hi"] | 0.0f), (int)lroundf(v["lo"] | 0.0f));
    setTxt(fc[i].temps, b);
    i++;
  }
}

static void onShortcuts(JsonDocument &d) {
  int i = 0;
  for (JsonVariant v : d["s"].as<JsonArray>()) {
    if (i >= 12) break;
    ShortcutUI &s = sc[i++];
    strlcpy(s.id, v["id"] | "", sizeof s.id);
    snprintf(s.cmd, sizeof s.cmd, "{\"c\":\"run\",\"id\":\"%s\"}", s.id);
    lv_obj_remove_event_cb(s.btn, cmdCb);
    lv_obj_add_event_cb(s.btn, cmdCb, LV_EVENT_CLICKED, s.cmd);
    const char *lab = v["l"] | "";
    setTxt(s.label, lab);
    const char *g = shortcutGlyph(v["i"] | "");
    if (g) {
      lv_obj_set_style_text_font(s.icon, &pb_i24, 0);
      setTxt(s.icon, g);
    } else {
      char L[2] = {(char)toupper((unsigned char)lab[0]), 0};
      lv_obj_set_style_text_font(s.icon, &pb_f20m, 0);
      setTxt(s.icon, L);
    }
    uint32_t col = strtoul((const char *)(v["c"] | "#20292d") + 1, nullptr, 16);
    lv_color_t bg = lv_color_mix(lv_color_hex(col), lv_color_hex(C_CARD), SC_MIX);
    lv_obj_set_style_bg_color(s.btn, bg, 0);
    lv_obj_set_style_bg_color(s.btn, lv_color_mix(lv_color_hex(col), lv_color_white(), 200), LV_STATE_PRESSED);
    lv_obj_clear_flag(s.btn, LV_OBJ_FLAG_HIDDEN);
  }
  scCount = i;
  for (int k = i; k < 12; k++) lv_obj_add_flag(sc[k].btn, LV_OBJ_FLAG_HIDDEN);
  if (i == 0) lv_obj_clear_flag(scEmpty, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(scEmpty, LV_OBJ_FLAG_HIDDEN);
}

void ui_handle(JsonDocument &d) {
  const char *t = d["t"] | "";
  if (!strcmp(t, "st")) onState(d);
  else if (!strcmp(t, "q")) onQuotas(d);
  else if (!strcmp(t, "wk")) onWork(d);
  else if (!strcmp(t, "pr")) onProcs(d);
  else if (!strcmp(t, "wx")) onWeather(d);
  else if (!strcmp(t, "sc")) onShortcuts(d);
  else if (!strcmp(t, "pcs")) onPcs(d);
  else if (!strcmp(t, "all")) onAll(d);
}

// ================================================================= tick
void ui_tick() {
  if (toastBox && toastUntil && millis() > toastUntil) {
    toastUntil = 0;
    lv_obj_add_flag(toastBox, LV_OBJ_FLAG_HIDDEN);
  }
  static int64_t lastShown = -1;
  static bool lastLink = false;
  bool link = ui_link_ok();
  if (link != lastLink) {
    lastLink = link;
    updateHeader();
  }
  if (haveSt) {
    int64_t now = baseLt + (int64_t)(millis() - baseMs) / 1000;
    if (now != lastShown) {
      lastShown = now;
      time_t tt = (time_t)now;
      struct tm tmv;
      gmtime_r(&tt, &tmv);
      char b[48];
      snprintf(b, sizeof b, "%02d:%02d", tmv.tm_hour, tmv.tm_min);
      setTxt(hClock, b);
      setTxt(muClock, b);
      snprintf(b, sizeof b, "%02d", tmv.tm_sec);
      setTxt(hSec, b);
      lv_obj_update_layout(hClock);
      lv_obj_align_to(hSec, hClock, LV_ALIGN_OUT_RIGHT_TOP, 4, 14);
      fmtDateLong(b, sizeof b, tmv.tm_wday, tmv.tm_mday, tmv.tm_mon);
      setTxt(hDate, b);
      fmtDateShort(b, sizeof b, tmv.tm_wday, tmv.tm_mday, tmv.tm_mon);
      setTxt(muDate, b);
      updateMediaUI();
    }
  }
  // quotas: more than two limits -> rotate every 8 s, like the widget's "rotate" option
  if (qCount > 2 && millis() - qRot > 8000) {
    qRot = millis();
    qOffset = (qOffset + 2) % qCount;
    showQuotas();
  }
}
