"""Bridge tests without hardware: formatting, messages to the display (fake agent), language, demo data, screenshots."""
import json
import struct
import sys
import time
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
import phonebox_cyd_bridge as b  # noqa: E402


class FakeAgent:
    def __init__(self, routes):
        self.routes = routes
        self.posts = []

    def get(self, path, timeout=4):
        return json.loads(json.dumps(self.routes[path.split("?")[0]]))

    def post(self, path, timeout=6):
        self.posts.append(path)
        return 200


class SentLog:
    """Stands in for the serial port: collects what the bridge writes."""

    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(json.loads(data.decode("utf-8")))

    def close(self):
        pass


def make_bridge(routes, lang="it", **kw):
    args = dict(agent="http://x", port="/dev/null", baud=460800, ctl_port=0, shot_dir="/tmp", lang=lang,
                config="/nonexistent/config.json", demo=False)
    args.update(kw)
    br = b.Bridge(SimpleNamespace(**args))
    if routes is not None:
        br.agent = FakeAgent(routes)
    return br


# ---------------------------------------------------------------- formatting and language
def test_fmt_span():
    assert b.fmt_span(5) == "now"
    assert b.fmt_span(7 * 60) == "7 min"
    assert b.fmt_span(5 * 3600 + 29 * 60) == "5 h 29 min"
    assert b.fmt_span(3600) == "1 h"
    assert b.fmt_span(6 * 86400 + 5 * 3600 + 59) == "6 d 5 h"
    assert b.fmt_span(-10) == "now"
    assert b.fmt_span(6 * 86400 + 5 * 3600, "it") == "6 g 5 h"
    assert b.fmt_span(4 * 86400 + 10 * 3600, "en", compact=True) == "4d 10h"
    assert b.fmt_span(25 * 60, "it", compact=True) == "25m"


def test_pick_lang():
    assert b.pick_lang("it", "en") == "it"
    assert b.pick_lang("auto", "it-IT") == "it"
    assert b.pick_lang("auto", "de") == "en"
    assert b.pick_lang("auto", "auto", env={"LANG": "it_IT.UTF-8"}) == "it"
    assert b.pick_lang("auto", None, env={"LANG": "fr_FR.UTF-8"}) == "en"
    assert b.pick_lang(None, None, env={}) == "en"


def test_labels_and_names():
    assert b.quota_label("Weekly", "it") == "Settimanale"
    assert b.quota_label("Weekly · Fable", "it") == "Settimanale · Fable"
    assert b.quota_label("Weekly · Fable", "en") == "Weekly · Fable"
    assert b.short_cpu("AMD Ryzen 9 5900HS with Radeon Graphics") == "AMD Ryzen 9 5900HS"
    assert b.short_gpu("NVIDIA GeForce RTX 3050 Mobile") == "RTX 3050 Mobile"


def test_shortcut_icons():
    assert b.shortcut_icon({"id": "mute", "cmd": "builtin:mute"}) == "mute"
    assert b.shortcut_icon({"id": "lock", "cmd": "builtin:lock"}) == "lock"
    assert b.shortcut_icon({"id": "terminal", "cmd": "x-terminal-emulator"}) == "terminal"
    assert b.shortcut_icon({"id": "browser", "cmd": "https://github.com"}) == "globe"
    assert b.shortcut_icon({"id": "zzz", "cmd": "something", "label": "Whatever"}) == ""


# ---------------------------------------------------------------- messages
def quotas_routes():
    now = time.time()
    win = 7 * 86400
    reset = now + 6 * 86400 + 120  # ~1 day elapsed (margin: the test must not depend on milliseconds)
    return {"/api/quotas": {"providers": [{
        "id": "claude", "name": "Claude", "plan": "Max", "updatedAt": now * 1000 - 120000,
        "limits": [{"label": "Weekly", "percent": 30, "resetsAt": reset * 1000, "windowSec": win},
                   {"label": "Weekly · Fable", "percent": 5, "resetsAt": reset * 1000, "windowSec": win}]}]}}


def test_quotas_pace_and_header():
    br = make_bridge(quotas_routes(), lang="it")
    q = br.msg_quotas()
    assert q["cl"] == 30 and br.claude_pct == 30
    assert q["upd"] == "2 min fa"
    first, second = q["l"]
    assert first["n"] == "Settimanale" and first["w"] is True and "pieno tra" in first["pace"]
    assert second["w"] is False and "al reset" in second["pace"]
    assert first["r"].endswith("tra 6 g")


def test_quotas_english():
    q = make_bridge(quotas_routes(), lang="en").msg_quotas()
    assert q["upd"] == "2 min ago"
    first, second = q["l"]
    assert first["n"] == "Weekly" and first["pace"].startswith("At this pace:\nfull in")
    assert second["pace"].endswith("at reset") and first["r"].endswith("in 6 d")


def test_work_sorting_and_summary():
    now = time.time() * 1000
    routes = {"/api/work": {
        "sessions": [
            {"project": "old", "status": "idle", "since": now - 9 * 3600 * 1000},
            {"project": "active", "status": "busy", "since": now - 1000},
            {"project": "recent", "status": "idle", "since": now - 60 * 1000},
        ],
        "github": {"user": "u", "notifications": 2, "reviewRequests": [{"title": "Fix"}], "myPrs": []}}}
    w = make_bridge(routes, lang="it").msg_work()
    assert [s["n"] for s in w["s"]] == ["active", "recent", "old"]
    assert w["s"][0]["d"] == "In corso" and w["s"][0]["t"] == "ora"
    assert w["sum"] == "1 al lavoro · 2 inattive"
    assert w["gh"]["rn"] == 1 and w["gh"]["rt"] == "• Fix"
    assert w["gh"]["pt"] == "Nessuna pull request aperta"
    w = make_bridge(routes, lang="en").msg_work()
    assert w["sum"] == "1 working · 2 idle" and w["s"][0]["d"] == "Working"
    assert w["gh"]["pt"] == "No open pull requests"


def test_procs_sort():
    groups = [{"name": "a", "count": 1, "cpu": 1.0, "memMb": 900},
              {"name": "b", "title": "Bee", "count": 3, "cpu": 9.0, "memMb": 10}]
    br = make_bridge({"/api/procs": {"total": 42, "groups": groups}}, lang="en")
    p = br.msg_procs()
    assert p["sum"] == "42 processes"
    assert p["g"][0] == ["Bee ×3", 9.0, 10]
    br.sort = "ram"
    assert br.msg_procs()["g"][0][0] == "a"


def test_state_message_and_toggles():
    routes = {"/api/state": {
        "host": "ubuntu",
        "pc": {"cpu": 17.9, "cpuTemp": 94.1, "cpuName": "AMD Ryzen 9 5900HS with Radeon Graphics",
               "ramUsedGb": 9.5, "ramTotalGb": 15, "swapUsedGb": 4.3, "swapTotalGb": 16,
               "gpu": {"name": "NVIDIA GeForce RTX 3050 Mobile", "util": 0, "temp": None},
               "netDownBps": 1000, "netUpBps": 50, "disks": [{"usedGb": 82, "totalGb": 100}],
               "uptimeSec": 4 * 86400 + 10 * 3600},
        "media": {"title": "T", "artist": "A", "app": "spotify", "playing": True, "posMs": 1000, "durMs": 5000},
        "audio": {"volume": 88, "muted": True}, "ping": {"ms": 28, "lossPct": 0}, "toggles": {"mute": True}}}
    br = make_bridge(routes, lang="it")
    br.shortcuts = [{"id": "mute", "cmd": "builtin:mute"}, {"id": "lock", "cmd": "builtin:lock"}]
    s = br.msg_state()
    assert s["t"] == "st" and s["dp"] == 82 and s["gs"] == "RTX 3050 Mobile"
    assert s["upt"] == "Acceso 4g 10h"
    assert s["m"] == {"ti": "T", "ar": "A", "app": "spotify", "pl": True, "pos": 1000, "dur": 5000}
    assert s["on"] == ["mute"]
    assert abs(s["lt"] - (time.time() + time.localtime().tm_gmtoff)) < 5
    assert make_bridge(routes, lang="en").msg_state()["upt"] == "Up 4d 10h"


def test_device_commands_forwarded():
    br = make_bridge({})
    br.shortcuts = [{"id": "lock", "cmd": "builtin:lock"}]
    br.on_device({"c": "media", "a": "next"})
    br.on_device({"c": "vol", "l": 150})
    br.on_device({"c": "mute"})
    br.on_device({"c": "run", "id": "lock"})
    br.on_device({"c": "run", "id": "unknown"})   # not in PhoneBox's settings: ignored
    br.on_device({"c": "media", "a": "rm -rf"})   # not an allowed action: ignored
    assert br.agent.posts == ["/api/media/next", "/api/volume?level=100", "/api/volume?op=mute", "/api/run/lock"]
    br.on_device({"c": "hello"})
    assert br.need_resync is True


# ---------------------------------------------------------------- PhoneBox settings
def test_config_language_and_shortcuts(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({
        "display": {"language": "it"},
        "weather": {"city": "Rome", "lat": 41.9, "lon": 12.5, "unit": "celsius"},
        "shortcuts": [{"id": "term", "label": "Terminal", "cmd": "x-terminal-emulator", "color": "#123456"}]}))
    br = make_bridge({}, lang="auto", config=str(cfg))
    br.ser = SentLog()
    sc = br.load_config()
    assert br.ser.lines == [{"t": "lang", "l": "it"}]
    assert sc == {"t": "sc", "s": [{"id": "term", "l": "Terminal", "c": "#123456", "i": "terminal"}]}
    assert br.weather_key == ("Rome", 41.9, 12.5, "celsius")
    br.need_resync = False
    assert br.load_config() is None  # unchanged and sent less than a minute ago


def test_missing_config_still_sends_language():
    br = make_bridge({}, lang="en")
    br.ser = SentLog()
    assert br.load_config() is None
    assert br.ser.lines == [{"t": "lang", "l": "en"}]


def test_weather_message():
    br = make_bridge({}, lang="en")
    data = {"current": {"temperature_2m": 12.3, "apparent_temperature": 10.9, "weather_code": 61, "is_day": 0},
            "daily": {"time": ["2026-12-10", "2026-12-11"], "weather_code": [61, 0],
                      "temperature_2m_max": [14, 15], "temperature_2m_min": [6, 5]}}
    w = br.weather_from(data, "Rome")
    assert w["c"] == "Light rain" and w["ic"] == "rain" and w["city"] == "Rome"
    assert [d["dn"] for d in w["d"]] == ["Thu", "Fri"] and w["d"][1]["ic"] == "sun"
    br.lang = "it"
    assert br.weather_from(data, "Roma")["c"] == "Pioggia debole"
    assert br.weather_from(data, "Roma")["d"][0]["dn"] == "oggi"


# ---------------------------------------------------------------- demo mode
def test_demo_mode_produces_every_message():
    br = make_bridge(None, lang="en", demo=True)
    br.ser = SentLog()
    br.step()
    kinds = [m["t"] for m in br.ser.lines]
    for t in ("lang", "sc", "q", "st", "wk", "pr", "wx"):
        assert t in kinds, t
    st = next(m for m in br.ser.lines if m["t"] == "st")
    assert st["host"] == "desktop" and st["m"]["ti"] == "Midnight City"
    br.on_device({"c": "media", "a": "playpause"})
    assert br.agent.posts == ["/api/media/playpause"]


# ---------------------------------------------------------------- screenshot
def test_rgb565_and_png(tmp_path):
    px = struct.pack("<3H", 0xF800, 0x07E0, 0x001F)
    assert b.rgb565le_to_rgb(px) == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    rgb = bytes([255, 0, 0] * 4)
    png = b.write_png(str(tmp_path / "x.png"), 2, 2, rgb)
    assert png.startswith(b"\x89PNG") and (tmp_path / "x.png").read_bytes() == png
    idat = png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8]
    assert zlib.decompress(idat) == b"\x00" + rgb[:6] + b"\x00" + rgb[6:]


# ---------------------------------------------------------------- what leaves the PC
def test_agent_must_be_local():
    import argparse
    import pytest
    for ok in ("http://127.0.0.1:8765", "http://localhost:8765/", "http://[::1]:8765"):
        assert b.loopback_url(ok) == ok
    for bad in ("http://192.168.1.10:8765", "http://example.com", "file:///etc/passwd", "127.0.0.1:8765"):
        with pytest.raises(argparse.ArgumentTypeError):
            b.loopback_url(bad)


WEATHER_DATA = {"current": {"temperature_2m": 12.3, "apparent_temperature": 10.9, "weather_code": 61, "is_day": 1},
                "daily": {"time": ["2026-12-10"], "weather_code": [61],
                          "temperature_2m_max": [14], "temperature_2m_min": [6]}}


def test_settings_change_refetches_weather_only_for_a_new_place(tmp_path):
    cfg = tmp_path / "config.json"

    def write(lang, lat, mtime):
        cfg.write_text(json.dumps({"display": {"language": lang}, "shortcuts": [],
                                   "weather": {"city": "Rome", "lat": lat, "lon": 12.5, "unit": "celsius"}}))
        import os
        os.utime(cfg, (mtime, mtime))

    br = make_bridge({}, lang="auto", config=str(cfg))
    br.ser = SentLog()
    write("en", 41.9, 1000)
    br.load_config()
    br.weather_raw = WEATHER_DATA                       # as after a successful request
    br.weather_msg = br.weather_from(WEATHER_DATA, "Rome")
    write("en", 41.9, 2000)                             # another setting changed: keep the forecast
    br.load_config()
    assert br.weather_msg is not None and br.weather_msg["c"] == "Light rain"
    write("it", 41.9, 3000)                             # new language: translated, no new request
    br.load_config()
    assert br.weather_msg is not None and br.weather_msg["c"] == "Pioggia debole" and br.weather_raw
    write("it", 45.4, 4000)                             # new place: ask again
    br.load_config()
    assert br.weather_msg is None and br.weather_raw is None
