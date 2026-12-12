#pragma once
#include <stddef.h>

// User-visible text in English and Italian. The bridge chooses the language ({"t":"lang","l":"it"}) from
// PhoneBox's settings or the system locale; the firmware keeps the last one in NVS so the boot screens use it too.
enum TextId {
  T_MEDIA, T_CPU, T_GPU, T_RAM, T_NET, T_WAITING_DATA, T_SESSIONS, T_NO_SESSIONS, T_GITHUB, T_REVIEWS, T_MY_PRS,
  T_GH_NOT_SET, T_PROCESSOR, T_GRAPHICS, T_MEMORY, T_SWAP, T_DISK, T_NETWORK, T_PROCESSES, T_READING_PROCS,
  T_NO_SHORTCUTS, T_NO_MEDIA,
  T_PRESS_PLAY,  // %s = play icon
  T_UNTITLED, T_WAITING_PC, T_PC_OFFLINE,
  T_FEELS,   // %d = apparent temperature
  T_COLORS,  // %d = gamma preset
  T_CAL_TITLE, T_CAL_TAP, T_CAL_SAVED, T_CAL_CANCELLED, T_HOLD_TO_CAL, T_RELEASE,
  T_COMPUTERS,
  T_PC_UNREACHABLE,  // %s = computer name
  T_PC_CONNECTING,   // %s = computer name
  T_NOT_REACHABLE,
  T_COUNT
};

enum Lang { LANG_EN = 0, LANG_IT = 1 };

extern int g_lang;
const char *tr(TextId id);
int langFromCode(const char *code);  // "it" -> LANG_IT, anything else -> LANG_EN
void fmtDateLong(char *out, size_t n, int wday, int mday, int mon);   // "Thursday, Dec 10" / "giovedì 10 dicembre"
void fmtDateShort(char *out, size_t n, int wday, int mday, int mon);  // "Thu, Dec 10" / "gio 10 dic"
