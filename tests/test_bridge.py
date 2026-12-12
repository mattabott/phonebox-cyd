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
        self.gets = []
        self.pushes = []

    def get(self, path, timeout=4):
        self.gets.append(path)
        return json.loads(json.dumps(self.routes[path.split("?")[0]]))

    def post(self, path, timeout=6):
        self.posts.append(path)
        return 200

    def push(self, key, obj, ttl=20, timeout=3):
        self.pushes.append((key, json.loads(json.dumps(obj)), ttl))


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


# ---------------------------------------------------------------- several computers
STATE = {"host": "ubuntu", "pc": {"cpu": 12.5, "ramUsedGb": 3, "ramTotalGb": 16}, "toggles": {"mute": True}}


def two_pc_bridge(tmp_path, active=""):
    path = tmp_path / "computers.json"
    b.save_computers(str(path), {"local": {"name": "asus"}, "active": active, "remote": [
        {"name": "minipc", "pc": "mini", "hosts": ["192.0.2.1", "100.100.1.2"], "port": 8766, "token": "k",
         "fingerprint": "ab" * 32}]})
    br = make_bridge(None, computers=str(path))
    local, remote = FakeAgent({"/api/state": STATE}), FakeAgent({
        "/api/state": dict(STATE, host="server-1"),
        "/api/config": {"config": {"shortcuts": [{"id": "mute", "label": "Mute", "toggle": True, "color": "#f59e0b"},
                                                 {"id": "lock", "label": "Lock", "color": "#ef4444"}]}}})
    remote.via = "Tailscale"
    br.pcs[0]["agent"], br.pcs[1]["agent"] = local, remote
    br.agent = br.pcs[br.active]["agent"]
    return br, path


def test_computers_file_is_private_and_lists_this_pc_first(tmp_path):
    br, path = two_pc_bridge(tmp_path)
    assert [p["name"] for p in br.pcs] == ["asus", "minipc"] and br.active == 0
    assert (path.stat().st_mode & 0o777) == 0o600
    s = br.msg_state()
    assert s["cpu"] == 12.5 and s["rt"] == 16 and s["host"] == "asus" and s["via"] == "USB"


def test_switch_shows_the_other_computer_and_is_remembered(tmp_path):
    br, path = two_pc_bridge(tmp_path)
    br.need_resync = False
    br.switch_pc(1)
    assert br.active == 1 and br.need_resync and json.loads(path.read_text())["active"] == "minipc"
    s = br.msg_state()
    assert s["host"] == "minipc" and s["via"] == "Tailscale" and s["cpu"] == 12.5
    sc = br.msg_remote_shortcuts()
    assert [x["i"] for x in sc["s"]] == ["mute", "lock"]  # icons without the commands the phone API leaves out
    assert br.msg_state()["on"] == ["mute"]  # toggles by id on other computers
    assert br.msg_remote_shortcuts() is None  # unchanged: not resent before a minute
    br2, _ = two_pc_bridge(tmp_path, active="minipc")
    assert br2.active == 1
    br.switch_pc(0)
    assert json.loads(path.read_text())["active"] == ""


def test_switch_ignores_bad_index(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.switch_pc(5)
    assert br.active == 0


def test_pcs_message(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.set_ok(0, True)
    m = br.msg_pcs()
    assert m == {"t": "pcs", "a": 0, "l": [{"n": "asus", "v": "USB", "ok": 1}, {"n": "minipc", "v": "Tailscale", "ok": 2}]}
    assert br.msg_pcs() is None  # unchanged
    br.set_ok(1, False)
    assert br.msg_pcs()["l"][1]["ok"] == 0
    one = make_bridge({"/api/state": STATE}, computers=str(tmp_path / "none.json"))
    assert one.msg_pcs() is None  # a single computer: no picker


def test_device_pc_command(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.on_device({"c": "pc", "n": 1})
    assert br.active == 1 and br.agent is br.pcs[1]["agent"]


LINK = ("https://ersinkoc.github.io/phonebox/pair/#v=1&pc=mini&fp=" + "AB" * 32
        + "&port=8766&h=192.168.1.20,100.64.0.2&c=abc_-123")


def test_parse_pair_link():
    p = b.parse_pair_link(LINK)
    assert p == {"pc": "mini", "fingerprint": "ab" * 32, "port": 8766, "hosts": ["192.168.1.20", "100.64.0.2"],
                 "code": "abc_-123"}
    for bad in ("https://ersinkoc.github.io/phonebox/pair/", LINK.replace("fp=" + "AB" * 32, "fp=zz"),
                LINK.replace("&c=abc_-123", "")):
        try:
            b.parse_pair_link(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_pair_list_rename_forget(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "c.json")
    monkeypatch.setattr(b, "claim_pairing", lambda link: {
        "pc": "server-1", "hosts": ["100.64.0.2"], "port": 8766, "token": "t", "fingerprint": "cd" * 32,
        "found_at": "100.64.0.2"})
    assert b.main(["--computers", path, "pair", LINK, "--name", "minipc"]) == 0
    assert b.main(["--computers", path, "pair", LINK]) == 0  # same certificate: replaces, keeps one entry
    d = b.load_computers(path)
    assert [e["name"] for e in d["remote"]] == ["server-1"]
    assert b.main(["--computers", path, "rename", "server-1", "minipc"]) == 0
    assert b.main(["--computers", path, "rename", b.local_name(d), "asus"]) == 0
    assert b.main(["--computers", path, "rename", "asus", "minipc"]) == 1  # names stay unique
    b.main(["--computers", path, "list"])
    out = capsys.readouterr().out
    assert "0  asus  (this PC, USB)" in out and "1  minipc" in out
    assert b.main(["--computers", path, "forget", "minipc"]) == 0
    assert b.load_computers(path)["remote"] == []
    assert b.main(["--computers", path, "forget", "minipc"]) == 1


def test_remote_agent_pins_the_certificate_and_sends_the_key(tmp_path):
    """A real TLS server with a self-signed certificate, like PhoneBox's Wi-Fi port."""
    import shutil
    import ssl
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import pytest
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "2", "-subj", "/CN=PhoneBox agent (t)"],
                   check=True, capture_output=True)
    seen = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization"), self.headers.get("X-PhoneBox-Device")))
            ok = self.headers.get("Authorization") == "Bearer secret"
            body = json.dumps({"host": "remote"}).encode() if ok else b""
            self.send_response(200 if ok else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        der = ssl.PEM_cert_to_DER_cert(crt.read_text())
        import hashlib
        fp = hashlib.sha256(der).hexdigest()
        port = srv.server_address[1]
        entry = {"name": "t", "hosts": ["127.0.0.1"], "port": port, "token": "secret", "fingerprint": fp}
        a = b.RemoteAgent(entry)
        assert a.get("/api/state") == {"host": "remote"} and a.get("/api/state") == {"host": "remote"}
        assert a.post("/api/media/next") == 200
        path, auth, dev = seen[0]
        assert auth == "Bearer secret" and dev.startswith("cyd") and dev.isalnum() and len(dev) <= 32
        n = len(seen)
        try:  # another certificate: nothing is sent, not even the key
            b.RemoteAgent(dict(entry, fingerprint="00" * 32)).get("/api/state")
            raise AssertionError("connected to the wrong certificate")
        except OSError as e:
            assert "not the paired computer's certificate" in str(e)
        assert len(seen) == n
        try:
            b.RemoteAgent(dict(entry, token="wrong")).get("/api/state")
            raise AssertionError("wrong key accepted")
        except b.NotPaired:
            pass
    finally:
        srv.shutdown()


def test_demo_has_two_computers():
    br = make_bridge(None, demo=True)
    br.ser = SentLog()
    br.switch_pc(1)
    br.step()
    kinds = {m["t"] for m in br.ser.lines}
    assert {"st", "sc", "pcs"} <= kinds
    st = next(m for m in br.ser.lines if m["t"] == "st")
    assert st["host"] == "laptop" and st["via"] == "Tailscale"
    br.ser.lines.clear()
    br.switch_pc(0)
    br.poll_pc(1)
    br.step()
    alls = [m for m in br.ser.lines if m["t"] == "all"]
    assert alls and len(alls[-1]["l"]) == 2 and alls[-1]["l"][1]["ok"] == 1


# ---------------------------------------------------------------- the page with every computer
def test_summarize_state():
    s = {"pc": {"cpu": 12.6, "gpu": {"util": 33.4}, "ramUsedGb": 3, "ramTotalGb": 12, "netDownBps": 1500.7}}
    assert b.summarize_state(s) == {"c": 13, "g": 33, "r": 25, "n": 1501}


def test_summarize_state_without_gpu():
    assert b.summarize_state({"pc": {"cpu": 5, "ramUsedGb": 1, "ramTotalGb": 0}}) == {"c": 5, "g": None, "r": None, "n": 0}


def test_claude_pct():
    q = {"providers": [{"id": "codex", "limits": [{"percent": 5}]}, {"id": "claude", "limits": [{"percent": 41.6}]}]}
    assert b.claude_pct(q) == 42
    assert b.claude_pct({"providers": []}) is None


def test_all_uses_the_main_loop_reading_for_the_computer_on_screen(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.msg_state()
    assert br.pcs[0]["sum"]["c"] == round(12.5)
    local = br.pcs[0]["agent"]
    n = len(local.gets)
    br.ser = SentLog()  # display plugged in
    br.poll_pc(0)  # on screen: the main loop reads it, the poller does not
    assert len(local.gets) == n


class DownAgent:
    via = "Tailscale"

    def get(self, path, timeout=4):
        raise OSError("down")

    def post(self, path, timeout=6):
        raise OSError("down")


def test_all_message_marks_a_computer_that_stops_answering(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.pcs[1]["agent"].routes["/api/quotas"] = {"providers": []}
    br.set_ok(0, True)
    br.pcs[0]["sum"] = b.summarize_state(STATE)
    br.poll_pc(1)
    row = br.msg_all(force=True)["l"][1]
    assert row["ok"] == 1 and row["c"] == round(12.5) and row["r"] == round(3 * 100 / 16) and row["cl"] is None
    br.pcs[1]["agent"] = DownAgent()
    br.poll_pc(1)
    assert br.pcs[1]["ok"] is False
    assert br.msg_all(force=True)["l"][1] == {"ok": 0}


def test_all_needs_two_computers(tmp_path):
    one = make_bridge({"/api/state": STATE}, computers=str(tmp_path / "none.json"))
    assert one.msg_all(force=True) is None


# ---------------------------------------------------------------- review fixes
def test_a_failed_quotas_request_does_not_mark_the_computer_down(tmp_path):
    br, _ = two_pc_bridge(tmp_path)  # the remote has no /api/quotas route: get raises KeyError
    br.pcs[1]["cl"] = 40
    br.poll_pc(1)
    assert br.pcs[1]["ok"] is True and br.pcs[1]["cl"] == 40 and br.pcs[1]["sum"]["c"] == round(12.5)


def test_an_unexpected_reply_marks_the_computer_down_instead_of_killing_the_poller(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.pcs[1]["agent"].routes["/api/state"] = []  # not an object
    br.pcs[1]["ok"] = True
    br.poll_pc(1)
    assert br.pcs[1]["ok"] is False


def test_all_tick_sends_without_the_main_loop(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.ser = SentLog()
    br.all_tick()
    assert [m["t"] for m in br.ser.lines] == ["all"]
    br.all_tick()  # within 2 s: nothing more
    assert len(br.ser.lines) == 1


def test_a_request_that_times_out_is_not_sent_again(tmp_path):
    """A computer that stops answering costs one timeout, not a timeout plus a reconnect and a second request."""
    import hashlib
    import shutil
    import ssl
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import pytest
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "2", "-subj", "/CN=t"],
                   check=True, capture_output=True)
    hits = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(self.path)
            if self.path == "/slow":
                time.sleep(1.5)
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(crt.read_text())).hexdigest()
        a = b.RemoteAgent({"name": "t", "hosts": ["127.0.0.1"], "port": srv.server_address[1], "token": "k",
                           "fingerprint": fp})
        assert a.get("/fast") == {}  # a kept-alive connection now exists
        try:
            a.get("/slow", timeout=0.3)
            raise AssertionError("no timeout")
        except OSError:
            pass
        assert hits.count("/slow") == 1
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- the phone panel
def test_panel_message(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.msg_state()  # the computer on screen, as the main loop reads it
    br.pcs[0]["ok"] = True
    br.pcs[1]["ok"], br.pcs[1]["sum"], br.pcs[1]["cl"] = True, {"c": 50, "g": None, "r": 90, "n": 2000}, 12
    m = br.msg_panel()
    assert m["v"] == 1 and [p["name"] for p in m["pcs"]] == ["asus", "minipc"]
    a, r = m["pcs"]
    assert a["active"] is True and a["via"] == "USB" and a["ok"] == 1 and a["c"] == round(12.5)
    assert r == {"name": "minipc", "via": "Tailscale", "ok": 1, "active": False, "c": 50, "g": None, "r": 90,
                 "n": 2000, "cl": 12}
    br.pcs[1]["ok"] = False
    assert br.msg_panel()["pcs"][1] == {"name": "minipc", "via": "Tailscale", "ok": 0, "active": False}


def test_panel_tick_pushes_to_this_pc_every_2_s(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.panel_tick()
    br.panel_tick()
    pushes = br.pcs[0]["agent"].pushes
    assert len(pushes) == 1 and pushes[0][0] == "cyd-computers" and pushes[0][2] == 20
    assert br.pcs[1]["agent"].pushes == []


def test_panel_needs_two_computers_and_can_be_off(tmp_path):
    br = make_bridge({"/api/state": STATE})
    assert br.msg_panel() is None
    br2, _ = two_pc_bridge(tmp_path)
    br2.args.no_panel = True
    br2.panel_tick()
    assert br2.pcs[0]["agent"].pushes == []


def test_no_panel_in_demo():
    br = make_bridge(None, demo=True)
    assert len(br.pcs) == 2 and br.msg_panel() is None


def test_panel_push_failure_is_quiet(tmp_path, capsys):
    br, _ = two_pc_bridge(tmp_path)

    def down(*a, **k):
        raise OSError("connection refused")
    br.pcs[0]["agent"].push = down
    br.panel_tick()
    br.panel_sent = 0
    br.panel_tick()
    assert capsys.readouterr().out.count("panel") == 1


def test_active_computer_polled_without_display(tmp_path):
    br, _ = two_pc_bridge(tmp_path)
    br.ser = None
    br.poll_pc(0)
    assert br.pcs[0]["agent"].gets[0] == "/api/state"
    assert br.pcs[0]["ok"] is True and br.pcs[0]["sum"]["c"] == round(12.5)
    br.ser = SentLog()
    br.pcs[0]["agent"].gets.clear()
    br.poll_pc(0)
    assert br.pcs[0]["agent"].gets == []


def test_local_agent_push_sends_json(monkeypatch):
    seen = {}

    class R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        seen.update(url=req.full_url, data=json.loads(req.data), ctype=req.get_header("Content-type"),
                    method=req.get_method())
        return R()
    monkeypatch.setattr(b.urllib.request, "urlopen", fake_urlopen)
    b.Agent("http://127.0.0.1:8765").push("cyd-computers", {"v": 1}, ttl=20)
    assert seen == {"url": "http://127.0.0.1:8765/api/push/cyd-computers?ttl=20", "data": {"v": 1},
                    "ctype": "application/json", "method": "POST"}


def test_add_page_adds_once_and_updates():
    cfg = {"pages": [{"id": "home", "title": "Home", "widgets": []}], "weather": {"city": "Verona"}}
    one = b.page_with_widget(json.loads(json.dumps(cfg)), "<p>v1</p>", "Computer")
    assert [p["id"] for p in one["pages"]] == ["home", "cyd-computers"] and one["weather"] == {"city": "Verona"}
    page = one["pages"][1]
    assert page["title"] == "Computer" and page["enabled"] is True
    assert page["widgets"] == [{"id": "cyd-computers", "type": "html", "x": 0, "y": 0, "w": 12, "h": 6,
                                "options": {"html": "<p>v1</p>", "transparent": True, "swipe": True}}]
    page["title"] = "Renamed by you"
    two = b.page_with_widget(one, "<p>v2</p>", "Computer")
    assert [p["id"] for p in two["pages"]] == ["home", "cyd-computers"]
    assert two["pages"][1]["title"] == "Renamed by you"
    assert two["pages"][1]["widgets"][0]["options"]["html"] == "<p>v2</p>"


def test_add_page_puts_the_settings_back_with_their_version(tmp_path, monkeypatch, capsys):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    store = {"cfg": {"pages": [{"id": "home", "title": "Home", "widgets": []}], "lan": {"key": None}}, "puts": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps(store["cfg"]).encode()
            self.send_response(200)
            self.send_header("X-Config-Version", "42")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            store["puts"].append((self.headers["X-Config-Version"], self.headers["Content-Type"], data))
            store["cfg"] = data
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        assert b.main(["--agent", url, "--lang", "en", "add-page"]) == 0
        assert b.main(["--agent", url, "--lang", "en", "add-page"]) == 0
    finally:
        srv.shutdown()
    assert len(store["puts"]) == 2
    version, ctype, cfg = store["puts"][-1]
    assert version == "42" and ctype == "application/json" and cfg["lan"] == {"key": None}
    assert [p["id"] for p in cfg["pages"]] == ["home", "cyd-computers"]
    assert cfg["pages"][1]["title"] == "Computers"
    assert "phonebox.on('push'" in cfg["pages"][1]["widgets"][0]["options"]["html"]
    assert "Computers" in capsys.readouterr().out


def test_an_unexpected_push_error_does_not_stop_the_panel(tmp_path):
    import http.client
    br, _ = two_pc_bridge(tmp_path)

    def garbled(*a, **k):
        raise http.client.BadStatusLine("garbage")
    br.pcs[0]["agent"].push = garbled
    br.panel_tick()  # must not raise
    assert br.panel_failed is True


def test_a_slow_agent_does_not_delay_the_display(tmp_path, monkeypatch):
    br, _ = two_pc_bridge(tmp_path)
    br.ser = SentLog()
    pushed = []
    br.pcs[0]["agent"].push = lambda *a, **k: pushed.append(a)

    def stop(_):
        raise StopIteration
    monkeypatch.setattr(b.time, "sleep", stop)
    try:
        br.all_loop()
    except StopIteration:
        pass
    assert [m["t"] for m in br.ser.lines] == ["all"] and pushed == []  # the panel has a thread of its own


def test_add_page_keeps_your_changes_to_the_widget():
    cfg = b.page_with_widget({"pages": []}, "<p>v1</p>", "Computers")
    page = cfg["pages"][0]
    w = page["widgets"][0]
    w.update(x=2, w=10, appearance={"radius": 0})
    w["options"]["swipe"] = False
    page["widgets"].append({"id": "clock", "type": "clock", "x": 0, "y": 0, "w": 2, "h": 2})
    again = b.page_with_widget(cfg, "<p>v2</p>", "Computers")["pages"][0]["widgets"]
    assert [x["id"] for x in again] == ["cyd-computers", "clock"]
    assert again[0]["x"] == 2 and again[0]["w"] == 10 and again[0]["appearance"] == {"radius": 0}
    assert again[0]["options"] == {"html": "<p>v2</p>", "transparent": True, "swipe": False}
    lost = {"pages": [{"id": "cyd-computers", "title": "Mine", "widgets": []}]}
    assert b.page_with_widget(lost, "<p>v3</p>", "Computers")["pages"][0]["widgets"][0]["options"]["html"] == "<p>v3</p>"
