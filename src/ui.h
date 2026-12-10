#pragma once
#include <lvgl.h>
#include <ArduinoJson.h>

// LVGL interface: 7 pages like the PhoneBox Android panel
// (Home, AI quotas, Sessions + GitHub, System, Processes, Shortcuts, Music).
void ui_init();
void ui_handle(JsonDocument &d);   // a JSON message from the bridge on the PC
void ui_tick();                    // called every ~200 ms: clock, media position, link state
void ui_goto_page(int n);
bool ui_link_ok();
void ui_toast(const char *txt, uint32_t ms);   // short message over the page

// in main.cpp: sends one JSON line to the bridge
void send_cmd(const char *json);
