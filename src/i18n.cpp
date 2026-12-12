#include "i18n.h"
#include <stdio.h>
#include <string.h>

int g_lang = LANG_EN;

// Boot and calibration screens use TFT_eSPI's built-in ASCII font: keep T_CAL_* .. T_RELEASE plain ASCII.
static const char *const TEXT[2][T_COUNT] = {
    {
        "MEDIA", "CPU", "GPU", "RAM", "NET", "Waiting for data...", "SESSIONS", "No sessions", "GITHUB", "REVIEWS",
        "MY PULL REQ.", "not configured", "PROCESSOR", "GRAPHICS", "MEMORY", "SWAP", "DISK", "NETWORK", "PROCESSES",
        "Reading processes...", "No shortcuts", "Nothing playing", "Press %s to play", "Untitled",
        "Waiting for the PC...", "PC not connected", "Feels like %d°", "Colors: preset %d",
        "Touch calibration", "tap the center of the red cross", "Calibration saved", "Calibration cancelled",
        "hold the screen to calibrate touch", "Release the screen...",
        "COMPUTERS", "%s not reachable", "Connecting to %s...", "not reachable",
    },
    {
        "MEDIA", "CPU", "GPU", "RAM", "RETE", "In attesa dei dati...", "SESSIONI", "Nessuna sessione", "GITHUB",
        "REVISIONI", "MIE PULL REQ.", "non configurato", "PROCESSORE", "GRAFICA", "MEMORIA", "SWAP", "DISCO", "RETE",
        "PROCESSI", "Lettura dei processi...", "Nessuna scorciatoia", "Nessuna riproduzione", "Premi %s per avviare",
        "Senza titolo", "In attesa del PC...", "PC non connesso", "Percepiti %d°", "Colori: preset %d",
        "Calibrazione touch", "tocca il centro della croce rossa", "Calibrazione salvata", "Calibrazione annullata",
        "tieni premuto per calibrare il touch", "Rilascia lo schermo...",
        "COMPUTER", "%s non raggiungibile", "Collegamento a %s...", "non raggiungibile",
    },
};

static const char *const DAYS[2][7] = {
    {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"},
    {"domenica", "lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato"}};
static const char *const DAYS3[2][7] = {{"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"},
                                        {"dom", "lun", "mar", "mer", "gio", "ven", "sab"}};
static const char *const MONTHS_IT[12] = {"gennaio", "febbraio", "marzo",     "aprile",  "maggio",   "giugno",
                                          "luglio",  "agosto",   "settembre", "ottobre", "novembre", "dicembre"};
static const char *const MON3[2][12] = {
    {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"},
    {"gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"}};

const char *tr(TextId id) { return TEXT[g_lang == LANG_IT ? 1 : 0][id]; }

int langFromCode(const char *code) { return (code && strncmp(code, "it", 2) == 0) ? LANG_IT : LANG_EN; }

void fmtDateLong(char *out, size_t n, int wday, int mday, int mon) {
  if (g_lang == LANG_IT) snprintf(out, n, "%s %d %s", DAYS[1][wday], mday, MONTHS_IT[mon]);
  else snprintf(out, n, "%s, %s %d", DAYS[0][wday], MON3[0][mon], mday);  // full month names don't fit
}

void fmtDateShort(char *out, size_t n, int wday, int mday, int mon) {
  if (g_lang == LANG_IT) snprintf(out, n, "%s %d %s", DAYS3[1][wday], mday, MON3[1][mon]);
  else snprintf(out, n, "%s, %s %d", DAYS3[0][wday], MON3[0][mon], mday);
}
