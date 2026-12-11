#!/usr/bin/env python3
"""PhoneBox -> ESP32 CYD bridge.

Reads the panel data from the local PhoneBox agent (http://127.0.0.1:8765, the same source the Android panel uses)
and sends it to the display over USB serial, one JSON line per message. Touches on the display come back the same
way and are forwarded to the agent (media keys, volume, shortcuts). The weather comes from Open-Meteo for the city
set in PhoneBox, like on the phone.

Local control port (127.0.0.1 only, default 8781), for testing and diagnostics:
  /shot      PNG of the screen          /page?n=3       go to page 3 (0 = Home)
  /tap?x=&y= simulated touch (x2/y2/ms for a drag)   /ping   firmware version and free memory
  /cal       start touch calibration    /gamma?n=0..2   panel gamma preset   /toast?m=text   /bl?v=0..255
"""
import argparse
import json
import math
import os
import queue
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import serial  # pyserial

USB_SERIAL_IDS = {(0x1A86, 0x7523), (0x1A86, 0x55D4), (0x10C4, 0xEA60)}  # CH340, CH9102, CP2102 (CYD boards)


def default_config_path():
    """Where the PhoneBox agent keeps config.json (same rules as the agent's AppPaths)."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PhoneBox", "config.json")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/PhoneBox/config.json")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "PhoneBox", "config.json")


DEFAULT_CONFIG = default_config_path()
PROCS_PAGE = 4
QUOTAS_PAGE = 1


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ text (English / Italian)
LANGS = ("en", "it")

TEXT = {
    "en": {
        "now": "now", "min": "min", "h": "h", "d": "d", "ago": "{} ago", "just_now": "just now",
        "days3": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "today": "",  # "Today" is too wide for the forecast
        "resets": "{day} {hm} · in {span}",
        "pace_full": "At this pace:\nfull in {span}", "pace_ok": "At this pace:\n~{pct}% at reset",
        "working": "{} working", "idle1": "{} idle", "idleN": "{} idle",
        "no_reviews": "No reviews waiting", "no_prs": "No open pull requests",
        "procs": "{} processes", "uptime": "Up {}",
        "sessions": {"busy": "Working", "shell": "Running", "waiting": "Waiting for you",
                     "approval": "Needs approval", "idle": "Idle"},
        "quota": {"Weekly": "Weekly", "Session": "Session", "Daily": "Daily", "Monthly": "Monthly"},
    },
    "it": {
        "now": "ora", "min": "min", "h": "h", "d": "g", "ago": "{} fa", "just_now": "adesso",
        "days3": ["lun", "mar", "mer", "gio", "ven", "sab", "dom"], "today": "oggi",
        "resets": "{day} {hm} · tra {span}",
        "pace_full": "A questo ritmo:\npieno tra {span}", "pace_ok": "A questo ritmo:\n~{pct}% al reset",
        "working": "{} al lavoro", "idle1": "{} inattiva", "idleN": "{} inattive",
        "no_reviews": "Nessuna revisione in attesa", "no_prs": "Nessuna pull request aperta",
        "procs": "{} processi", "uptime": "Acceso {}",
        "sessions": {"busy": "In corso", "shell": "Esegue un comando", "waiting": "Aspetta te",
                     "approval": "Aspetta un permesso", "idle": "Inattivo"},
        "quota": {"Weekly": "Settimanale", "Session": "Sessione", "Daily": "Giornaliera", "Monthly": "Mensile"},
    },
}

# WMO weather code -> (day icon, night icon, English text, Italian text)
WMO = {
    0: ("sun", "moon", "Clear", "Sereno"),
    1: ("cloudsun", "cloudmoon", "Mostly clear", "Quasi sereno"),
    2: ("cloudsun", "cloudmoon", "Partly cloudy", "Parz. nuvoloso"),
    3: ("cloud", "cloud", "Overcast", "Coperto"),
    45: ("fog", "fog", "Fog", "Nebbia"),
    48: ("fog", "fog", "Rime fog", "Nebbia gelata"),
    51: ("rain", "rain", "Light drizzle", "Pioggerella"),
    53: ("rain", "rain", "Drizzle", "Pioggerella"),
    55: ("rain", "rain", "Dense drizzle", "Pioggerella fitta"),
    56: ("rain", "rain", "Freezing drizzle", "Pioggerella gelata"),
    57: ("rain", "rain", "Freezing drizzle", "Pioggerella gelata"),
    61: ("rain", "rain", "Light rain", "Pioggia debole"),
    63: ("rain", "rain", "Rain", "Pioggia"),
    65: ("showers", "showers", "Heavy rain", "Pioggia forte"),
    66: ("rain", "rain", "Freezing rain", "Pioggia gelata"),
    67: ("showers", "showers", "Freezing rain", "Pioggia gelata"),
    71: ("snow", "snow", "Light snow", "Neve debole"),
    73: ("snow", "snow", "Snow", "Neve"),
    75: ("snow", "snow", "Heavy snow", "Neve forte"),
    77: ("snow", "snow", "Snow grains", "Nevischio"),
    80: ("showers", "showers", "Showers", "Rovesci"),
    81: ("showers", "showers", "Showers", "Rovesci"),
    82: ("showers", "showers", "Heavy showers", "Rovesci forti"),
    85: ("snow", "snow", "Snow showers", "Rovesci di neve"),
    86: ("snow", "snow", "Snow showers", "Rovesci di neve"),
    95: ("storm", "storm", "Thunderstorm", "Temporale"),
    96: ("storm", "storm", "Thunderstorm, hail", "Temporale e grandine"),
    99: ("storm", "storm", "Thunderstorm, hail", "Temporale e grandine"),
}


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def loopback_url(url):
    """--agent must point at this PC: the bridge sends shortcut ids and media commands there, and the agent only
    answers keyless requests from 127.0.0.1 anyway."""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or u.hostname not in LOOPBACK_HOSTS:
        raise argparse.ArgumentTypeError(f"{url!r}: the agent address must be on this PC (127.0.0.1, localhost or ::1)")
    return url


def pick_lang(requested, config_lang, env=None):
    """--lang wins; then PhoneBox's display language; then the system locale. Anything else is English."""
    env = os.environ if env is None else env
    for cand in (requested, config_lang):
        if cand and cand != "auto":
            return cand[:2] if cand[:2] in LANGS else "en"
    loc = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or ""
    return loc[:2] if loc[:2] in LANGS else "en"


def fmt_span(sec, lang="en", compact=False):
    """Short duration: 'now', '7 min', '5 h 29 min', '6 d 5 h' ('6d 5h' when compact)."""
    t = TEXT[lang]
    sec = max(0, int(sec))
    if sec < 60:
        return t["now"]
    m = sec // 60
    sp = "" if compact else " "
    mu = "m" if compact else t["min"]
    if m < 60:
        return f"{m}{sp}{mu}"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}{sp}{t['h']} {m}{sp}{mu}" if m else f"{h}{sp}{t['h']}"
    d, h = divmod(h, 24)
    return f"{d}{sp}{t['d']} {h}{sp}{t['h']}" if h else f"{d}{sp}{t['d']}"


def fmt_ago(ts_ms, lang="en"):
    if not ts_ms:
        return ""
    s = time.time() - ts_ms / 1000
    return TEXT[lang]["just_now"] if s < 60 else TEXT[lang]["ago"].format(fmt_span(s, lang))


def quota_label(label, lang="en"):
    parts = [p.strip() for p in (label or "").split("·")]
    parts[0] = TEXT[lang]["quota"].get(parts[0], parts[0])
    return " · ".join(parts)


def short_cpu(name):
    name = name or ""
    for cut in (" with ", " w/ "):
        if cut in name:
            name = name.split(cut)[0]
    return name.replace("(R)", "").replace("(TM)", "").strip()


def short_gpu(name):
    name = name or ""
    for p in ("NVIDIA ", "AMD ", "Intel(R) ", "GeForce "):
        name = name.replace(p, "")
    return name.strip()


def shortcut_icon(sc):
    """Icon name the firmware knows for a PhoneBox shortcut; '' = the label's first letter."""
    sid = (sc.get("id") or "").lower()
    cmd = (sc.get("cmd") or "").lower()
    label = (sc.get("label") or "").lower()
    builtins = [("builtin:mute", "mute"), ("builtin:monitor-off", "moon"), ("builtin:lock", "lock"),
                ("builtin:sleep", "moon"), ("builtin:shutdown", "power"), ("builtin:", "bolt")]
    for key, icon in builtins:
        if cmd.startswith(key):
            return icon
    words = f"{sid} {cmd} {label}"
    table = [
        ("terminal", "terminal"), ("files", "folder"), ("xdg-open", "folder"), ("nautilus", "folder"),
        ("explorer", "folder"), ("vscode", "code"), ("code", "code"), ("http", "globe"), ("browser", "globe"),
        ("chrome", "globe"), ("firefox", "globe"), ("spotify", "headphones"), ("music", "music"),
        ("calc", "calculator"), ("settings", "cog"), ("control-center", "cog"), ("monitor", "chart"),
        ("github", "github"), ("claude", "robot"),
    ]
    for key, icon in table:
        if key in words:
            return icon
    return ""


# ------------------------------------------------------------------ minimal PNG writer (no dependencies)
def write_png(path, w, h, rgb):
    raw = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))

    def chunk(t, data):
        c = struct.pack(">I", len(data)) + t + data
        return c + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return png


def rgb565le_to_rgb(data):
    n = len(data) // 2
    out = bytearray(n * 3)
    for i, v in enumerate(struct.unpack(f"<{n}H", data[: n * 2])):
        r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
        out[i * 3] = (r << 3) | (r >> 2)
        out[i * 3 + 1] = (g << 2) | (g >> 4)
        out[i * 3 + 2] = (b << 3) | (b >> 2)
    return bytes(out)


# ------------------------------------------------------------------ data sources
class Agent:
    """The PhoneBox agent's local port. It answers 127.0.0.1 without a key, so the bridge runs on the same PC."""

    def __init__(self, base):
        self.base = base.rstrip("/")

    def get(self, path, timeout=4):
        req = urllib.request.Request(self.base + path, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def post(self, path, timeout=6):
        req = urllib.request.Request(self.base + path, data=b"", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code


DEMO_CONFIG = {
    "display": {"language": "auto"},
    "weather": {"city": "Springfield", "lat": 0, "lon": 0, "unit": "celsius"},
    "shortcuts": [
        {"id": "terminal", "label": "Terminal", "color": "#4b5563", "cmd": "x-terminal-emulator"},
        {"id": "files", "label": "Files", "color": "#e5b84b", "cmd": "xdg-open"},
        {"id": "vscode", "label": "VS Code", "color": "#2f80ed", "cmd": "code"},
        {"id": "browser", "label": "Browser", "color": "#0ea5e9", "cmd": "https://example.com"},
        {"id": "spotify", "label": "Spotify", "color": "#1db954", "cmd": "spotify"},
        {"id": "calc", "label": "Calculator", "color": "#64748b", "cmd": "gnome-calculator"},
        {"id": "settings", "label": "Settings", "color": "#94a3b8", "cmd": "gnome-control-center"},
        {"id": "monitor", "label": "System Monitor", "color": "#22c55e", "cmd": "gnome-system-monitor"},
        {"id": "mute", "label": "Mute", "color": "#f59e0b", "cmd": "builtin:mute"},
        {"id": "monitoroff", "label": "Screen Off", "color": "#6366f1", "cmd": "builtin:monitor-off"},
        {"id": "lock", "label": "Lock", "color": "#ef4444", "cmd": "builtin:lock"},
    ],
}


class DemoAgent:
    """Made-up, slowly changing data: screenshots without personal data, and a test without PhoneBox."""

    def __init__(self):
        self.t0 = time.time()
        self.posts = []
        self.playing = True

    def get(self, path, timeout=4):
        t = time.time() - self.t0
        now_ms = time.time() * 1000
        path = path.split("?")[0]
        if path == "/api/state":
            wave = math.sin(t / 7)
            return {
                "host": "desktop",
                "pc": {"cpu": 22 + 14 * wave + 6 * math.sin(t * 1.3), "cpuTemp": 61 + 5 * wave,
                       "cpuName": "AMD Ryzen 7 7840HS with Radeon Graphics",
                       "ramUsedGb": 11.4 + wave, "ramTotalGb": 32, "swapUsedGb": 1.2, "swapTotalGb": 8,
                       "gpu": {"name": "NVIDIA GeForce RTX 4060 Laptop GPU", "util": max(0, 35 + 30 * wave),
                               "temp": 55},
                       "netDownBps": 380_000 * (1.2 + math.sin(t / 3)), "netUpBps": 42_000 * (1.1 + math.cos(t / 5)),
                       "disks": [{"usedGb": 412, "totalGb": 953}], "uptimeSec": 3 * 86400 + 5 * 3600},
                "media": {"title": "Midnight City", "artist": "Demo Artist", "app": "Spotify",
                          "playing": self.playing, "posMs": int(t * 1000) % 243_000, "durMs": 243_000},
                "audio": {"volume": 64, "muted": False}, "ping": {"ms": 18, "lossPct": 0}, "toggles": {},
            }
        if path == "/api/quotas":
            return {"providers": [{"id": "claude", "name": "Claude", "plan": "Max", "updatedAt": now_ms - 60_000,
                                   "limits": [
                                       {"label": "Session", "percent": 42, "resetsAt": now_ms + 2.5 * 3600_000,
                                        "windowSec": 5 * 3600},
                                       {"label": "Weekly", "percent": 23, "resetsAt": now_ms + 4.2 * 86400_000,
                                        "windowSec": 7 * 86400}]}]}
        if path == "/api/work":
            sessions = [("website", "busy", 40), ("api-server", "shell", 420), ("dotfiles", "idle", 9000),
                        ("notes", "idle", 30000), ("firmware", "idle", 80000)]
            return {"sessions": [{"project": p, "status": s, "since": now_ms - a * 1000} for p, s, a in sessions],
                    "github": {"user": "octocat", "notifications": 3,
                               "reviewRequests": [{"title": "Add dark mode"}], "myPrs": [{"title": "Fix login flow"}]}}
        if path == "/api/procs":
            rows = [("Firefox", 6, 7.5, 1900), ("Code", 4, 3.1, 1200), ("Xorg", 1, 1.8, 90),
                    ("PhoneBoxAgent", 1, 1.2, 110), ("GNOME Shell", 1, 1.1, 260), ("Spotify", 5, 0.9, 420),
                    ("python3", 3, 0.6, 80), ("docker", 4, 0.4, 350), ("pipewire", 2, 0.3, 30),
                    ("Slack", 4, 0.3, 600), ("node", 2, 0.2, 240), ("sshd", 1, 0.0, 8)]
            return {"total": 312, "groups": [{"name": n, "count": c, "cpu": cpu, "memMb": mem} for n, c, cpu, mem in rows]}
        raise KeyError(path)

    def post(self, path, timeout=6):
        self.posts.append(path)
        if path.endswith("/playpause"):
            self.playing = not self.playing
        return 200


# ------------------------------------------------------------------ bridge
class Bridge:
    def __init__(self, args):
        self.args = args
        self.demo = bool(getattr(args, "demo", False))
        self.agent = DemoAgent() if self.demo else Agent(args.agent)
        self.config_path = getattr(args, "config", DEFAULT_CONFIG)
        self.lang = pick_lang(getattr(args, "lang", "auto"), None)
        self.ser = None
        self.wlock = threading.Lock()
        self.page = 0
        self.sort = "cpu"
        self.need_resync = True
        self.claude_pct = None
        self.weather_msg = None
        self.weather_at = 0
        self.weather_sent = 0
        self.weather_key = None
        self.weather_raw = None
        self.shortcuts = []
        self.config_mtime = 0
        self.shortcuts_sent = 0
        self.shots = queue.Queue()
        self.last_pong = None
        self.next = {}

    def t(self, key):
        return TEXT[self.lang][key]

    # ---------------- serial
    def find_port(self):
        if self.args.port != "auto":
            return self.args.port
        from serial.tools import list_ports
        ports = [p.device for p in list_ports.comports() if (p.vid, p.pid) in USB_SERIAL_IDS]
        if not ports:
            raise serial.SerialException("no CH340/CP2102 USB serial port found (use --port)")
        return sorted(ports)[0]

    def open_serial(self):
        s = serial.Serial()
        s.port = self.find_port()
        s.baudrate = self.args.baud
        s.timeout = 0.1
        s.write_timeout = 2
        s.dtr = False
        s.rts = False
        s.open()
        self.ser = s
        log("serial open:", s.port)

    def send(self, obj):
        if not self.ser:
            return False
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            with self.wlock:
                self.ser.write(line.encode("utf-8"))
            return True
        except (serial.SerialException, OSError) as e:
            log("write failed:", e)
            self.close_serial()
            return False

    def close_serial(self):
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.ser = None

    def reader(self):
        """Reads JSON lines from the display, plus screenshots: '#AREA x1 y1 x2 y2' followed by raw RGB565."""
        buf = bytearray()
        need = 0
        area = None
        fb = None
        fbw = fbh = 0
        while True:
            s = self.ser
            if not s:
                time.sleep(0.2)
                buf.clear()
                need = 0
                continue
            try:
                data = s.read(8192)
            except (serial.SerialException, OSError, TypeError) as e:
                log("read failed:", e)
                self.close_serial()
                continue
            if data:
                buf += data
            while True:
                if need:
                    if len(buf) < need:
                        break
                    px = rgb565le_to_rgb(bytes(buf[:need]))
                    del buf[:need]
                    need = 0
                    if fb is not None and area:
                        x1, y1, x2, y2 = area
                        w = x2 - x1 + 1
                        for row in range(y2 - y1 + 1):
                            o = ((y1 + row) * fbw + x1) * 3
                            fb[o:o + w * 3] = px[row * w * 3:(row + 1) * w * 3]
                    continue
                i = buf.find(b"\n")
                if i < 0:
                    if len(buf) > 262144:
                        buf.clear()
                    break
                line = bytes(buf[:i]).strip()
                del buf[:i + 1]
                if line.startswith(b"#SHOTBEGIN"):
                    _, w, h = line.decode().split()
                    fbw, fbh = int(w), int(h)
                    fb = bytearray(fbw * fbh * 3)
                    continue
                if line.startswith(b"#AREA"):
                    try:
                        area = tuple(int(v) for v in line.decode().split()[1:5])
                        need = (area[2] - area[0] + 1) * (area[3] - area[1] + 1) * 2
                    except ValueError:
                        area = None
                    continue
                if line.startswith(b"#SHOTEND"):
                    if fb is not None:
                        self.shots.put(((fbw, fbh), bytes(fb)))
                    fb = None
                    continue
                j = line.find(b"{")
                if j >= 0:
                    line = line[j:]  # opening the port resets the board: ROM boot bytes precede its first line
                    try:
                        self.on_device(json.loads(line.decode("utf-8")))
                    except (ValueError, UnicodeDecodeError):
                        pass

    # ---------------- commands from the display
    def on_device(self, m):
        c = m.get("c")
        try:
            if c == "hello":
                log("display ready, firmware", m.get("fw"))
                self.need_resync = True
            elif c == "page":
                self.page = int(m.get("n", 0))
                if self.page == PROCS_PAGE:
                    self.next["procs"] = 0
                if self.page == QUOTAS_PAGE:
                    self.next["quotas"] = 0
            elif c == "media":
                a = m.get("a")
                if a in ("playpause", "next", "prev"):
                    log("media", a, "->", self.agent.post(f"/api/media/{a}"))
                    self.next["state"] = 0
            elif c == "vol":
                lvl = max(0, min(100, int(m.get("l", 0))))
                log("volume", lvl, "->", self.agent.post(f"/api/volume?level={lvl}"))
                self.next["state"] = 0
            elif c == "mute":
                log("mute ->", self.agent.post("/api/volume?op=mute"))
                self.next["state"] = 0
            elif c == "run":
                sid = str(m.get("id", ""))
                if any(s.get("id") == sid for s in self.shortcuts):  # only shortcuts PhoneBox has
                    log("shortcut", sid, "->", self.agent.post(f"/api/run/{urllib.parse.quote(sid)}"))
                    self.next["state"] = 0
            elif c == "sort":
                self.sort = "ram" if m.get("k") == "ram" else "cpu"
                self.next["procs"] = 0
            elif c == "pong":
                self.last_pong = m
            elif c in ("touch", "log"):
                log("display:", json.dumps(m, ensure_ascii=False))
        except (urllib.error.URLError, OSError, ValueError) as e:
            log("command", c, "failed:", e)

    # ---------------- messages to the display
    def load_config(self):
        """Shortcuts, weather city and language from PhoneBox's settings; resent when they change and every minute."""
        if self.demo:
            cfg, mt = DEMO_CONFIG, 1.0
        else:
            try:
                mt = os.path.getmtime(self.config_path)
            except OSError:  # no PhoneBox settings: keep the defaults, but the display still needs the language
                if self.need_resync:
                    self.send({"t": "lang", "l": self.lang})
                return None
            cfg = None
        if mt == self.config_mtime and not self.need_resync and time.time() - self.shortcuts_sent < 60:
            return None
        if cfg is None:
            with open(self.config_path, encoding="utf-8") as f:
                cfg = json.load(f)
        self.shortcuts_sent = time.time()
        self.config_mtime = mt
        lang = pick_lang(getattr(self.args, "lang", "auto"), (cfg.get("display") or {}).get("language"))
        self.send({"t": "lang", "l": lang})
        self.shortcuts = cfg.get("shortcuts") or []
        w = cfg.get("weather") or {}
        key = (w.get("city"), w.get("lat"), w.get("lon"), w.get("unit"))
        if key != self.weather_key:  # new place or unit: ask Open-Meteo again (nothing else triggers an early request)
            self.weather_key, self.weather_msg, self.weather_raw = key, None, None
        if lang != self.lang:
            self.lang = lang
            if self.weather_raw:  # same forecast, new language: no new request
                self.weather_msg = self.weather_from(self.weather_raw, key[0])
                self.weather_sent = 0
        return {"t": "sc", "s": [{"id": s.get("id"), "l": s.get("label") or s.get("id"), "c": s.get("color") or "#20292d",
                                  "i": shortcut_icon(s)} for s in self.shortcuts[:12]]}

    def msg_state(self):
        s = self.agent.get("/api/state")
        pc = s.get("pc") or {}
        gpu = pc.get("gpu") or {}
        now = time.time()
        local_time = int(now + time.localtime(now).tm_gmtoff)
        disks = pc.get("disks") or []
        disk_pct = None
        if disks and disks[0].get("totalGb"):
            disk_pct = round(disks[0]["usedGb"] * 100 / disks[0]["totalGb"])
        up = pc.get("uptimeSec")
        media = s.get("media")
        m = None
        if media:
            m = {
                "ti": media.get("title") or "",
                "ar": media.get("artist") or media.get("album") or "",
                "app": media.get("app") or "",
                "pl": bool(media.get("playing")),
                "pos": int(media.get("posMs") or 0),
                "dur": int(media.get("durMs") or 0),
            }
        audio = s.get("audio") or {}
        ping = s.get("ping") or {}
        toggles = s.get("toggles") or {}
        on = [sc.get("id") for sc in self.shortcuts
              if (sc.get("cmd") or "").startswith("builtin:") and toggles.get(sc["cmd"].split(":", 1)[1])]
        return {
            "t": "st", "lt": local_time, "host": s.get("host") or "PC",
            "cpu": pc.get("cpu"), "ct": pc.get("cpuTemp"), "cn": short_cpu(pc.get("cpuName")),
            "gpu": gpu.get("util"), "gt": gpu.get("temp"), "gn": (gpu.get("name") or "").replace("NVIDIA ", ""),
            "gs": short_gpu(gpu.get("name")),
            "ru": pc.get("ramUsedGb"), "rt": pc.get("ramTotalGb"),
            "su": pc.get("swapUsedGb"), "sw": pc.get("swapTotalGb"),
            "dp": disk_pct, "upt": self.t("uptime").format(fmt_span(up, self.lang, compact=True)) if up else "",
            "nd": pc.get("netDownBps") or 0, "nu": pc.get("netUpBps") or 0,
            "pm": ping.get("ms"), "pl": ping.get("lossPct") or 0,
            "vol": audio.get("volume"), "mut": bool(audio.get("muted")),
            "m": m, "cl": self.claude_pct, "on": on,
        }

    def msg_quotas(self):
        q = self.agent.get("/api/quotas")
        provs = q.get("providers") or []
        prov = next((p for p in provs if p.get("id") == "claude"), provs[0] if provs else None)
        if not prov:
            return {"t": "q", "l": [], "plan": "", "upd": ""}
        now = time.time()
        out = []
        for lim in prov.get("limits") or []:
            pct = int(round(lim.get("percent") or 0))
            reset_at = (lim.get("resetsAt") or 0) / 1000
            win = lim.get("windowSec") or 0
            reset = pace = ""
            warn = False
            if reset_at > now:
                left = reset_at - now
                t = time.localtime(reset_at)
                reset = self.t("resets").format(day=self.t("days3")[t.tm_wday], hm=f"{t.tm_hour:02d}:{t.tm_min:02d}",
                                                span=fmt_span(left, self.lang))
                elapsed = win - left if win else 0
                if elapsed > 600 and pct > 0:
                    # straight-line projection of the use so far, like the panel's quota widget
                    rate = pct / elapsed
                    to_full = (100 - pct) / rate
                    if to_full < left:
                        pace, warn = self.t("pace_full").format(span=fmt_span(to_full, self.lang)), True
                    else:
                        pace = self.t("pace_ok").format(pct=min(100, round(pct + rate * left)))
            elif lim.get("resetDescription"):
                reset = lim["resetDescription"]
            out.append({"n": quota_label(lim.get("label"), self.lang), "p": pct, "r": reset, "pace": pace, "w": warn})
        self.claude_pct = out[0]["p"] if out else None
        return {"t": "q", "prov": prov.get("name") or "Claude", "plan": prov.get("plan") or "",
                "upd": fmt_ago(prov.get("updatedAt"), self.lang), "l": out, "cl": self.claude_pct}

    def msg_work(self):
        w = self.agent.get("/api/work")
        now = time.time() * 1000
        rows = []
        active = idle = 0
        for s in w.get("sessions") or []:
            st = s.get("status") or "idle"
            is_active = st in ("busy", "shell", "waiting", "approval")
            active += is_active
            idle += not is_active
            rows.append((0 if is_active else 1, -(s.get("since") or 0), {
                "n": s.get("project") or s.get("name") or "?",
                "d": self.t("sessions").get(st, st),
                "t": fmt_span((now - (s.get("since") or now)) / 1000, self.lang),
                "st": st,
            }))
        rows.sort(key=lambda r: (r[0], r[1]))  # working first, then most recent
        summary = []
        if active:
            summary.append(self.t("working").format(active))
        if idle:
            summary.append(self.t("idle1" if idle == 1 else "idleN").format(idle))
        msg = {"t": "wk", "sum": " · ".join(summary), "s": [r[2] for r in rows[:6]]}
        gh = w.get("github")
        if gh and gh.get("user"):
            def titles(items, empty):
                if not items:
                    return empty
                return "\n".join("• " + ((i.get("title") or i.get("name") or "?") if isinstance(i, dict) else str(i))
                                 for i in items[:4])
            rr, prs = gh.get("reviewRequests") or [], gh.get("myPrs") or []
            msg["gh"] = {"u": gh["user"], "nt": gh.get("notifications") or 0,
                         "rn": len(rr), "rt": titles(rr, self.t("no_reviews")),
                         "pn": len(prs), "pt": titles(prs, self.t("no_prs"))}
        return msg

    def msg_procs(self):
        p = self.agent.get("/api/procs?top=40")  # the agent samples processes only while someone asks
        groups = p.get("groups") or []
        key = "memMb" if self.sort == "ram" else "cpu"
        groups.sort(key=lambda g: g.get(key) or 0, reverse=True)
        out = []
        for g in groups[:12]:
            name = g.get("title") or g.get("name") or "?"
            if (g.get("count") or 1) > 1:
                name += f" ×{g['count']}"
            out.append([name, round(g.get("cpu") or 0, 1), round(g.get("memMb") or 0)])
        tot = p.get("total") or 0
        return {"t": "pr", "sum": self.t("procs").format(tot) if tot else "", "g": out}

    def weather_from(self, d, city):
        cur, daily = d["current"], d["daily"]
        li = 3 if self.lang == "it" else 2
        info = WMO.get(cur["weather_code"], ("cloud", "cloud", "—", "—"))
        days = []
        for i, date in enumerate(daily["time"][:5]):
            t = time.strptime(date, "%Y-%m-%d")
            days.append({"dn": (i == 0 and self.t("today")) or self.t("days3")[t.tm_wday],
                         "ic": WMO.get(daily["weather_code"][i], ("cloud",))[0],
                         "hi": daily["temperature_2m_max"][i], "lo": daily["temperature_2m_min"][i]})
        return {"t": "wx", "city": city or "", "T": cur["temperature_2m"], "fl": cur["apparent_temperature"],
                "c": info[li], "ic": info[0] if cur.get("is_day", 1) else info[1],
                "hi": daily["temperature_2m_max"][0], "lo": daily["temperature_2m_min"][0], "d": days}

    def msg_weather(self):
        if not self.weather_key or self.weather_key[1] is None:
            return None
        city, lat, lon, unit = self.weather_key
        if self.demo:
            today = time.time()
            dates = [time.strftime("%Y-%m-%d", time.localtime(today + i * 86400)) for i in range(5)]
            data = {"current": {"temperature_2m": 18.4, "apparent_temperature": 17.1, "weather_code": 2, "is_day": 1},
                    "daily": {"time": dates, "weather_code": [2, 61, 3, 0, 1],
                              "temperature_2m_max": [21, 17, 19, 24, 23], "temperature_2m_min": [11, 10, 9, 12, 13]}}
            self.weather_raw = data
            return self.weather_from(data, city)
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 5,
            "current": "temperature_2m,apparent_temperature,weather_code,is_day",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min",
            "temperature_unit": "fahrenheit" if unit == "fahrenheit" else "celsius",
        })
        req = urllib.request.Request("https://api.open-meteo.com/v1/forecast?" + q,
                                     headers={"User-Agent": "phonebox-cyd-bridge"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode())
        self.weather_raw = data
        return self.weather_from(data, city)

    # ---------------- main loop
    def due(self, key, every):
        now = time.monotonic()
        if now >= self.next.get(key, 0):
            self.next[key] = now + every
            return True
        return False

    def step(self):
        if self.need_resync:
            self.next.clear()
        resync = self.need_resync
        jobs = [
            ("config", 2, self.load_config),
            ("quotas", 10 if self.page == QUOTAS_PAGE else 30, self.msg_quotas),
            ("state", 1, self.msg_state),
            ("work", 3, self.msg_work),
        ]
        if self.page == PROCS_PAGE or resync:
            jobs.append(("procs", 2, self.msg_procs))
        for key, every, fn in jobs:
            if not self.due(key, every):
                continue
            try:
                msg = fn()
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                log(f"{key}: agent not reachable ({e})")
                self.next[key] = time.monotonic() + 3
                continue
            if msg:
                self.send(msg)
        # weather: every 10 minutes (retry after a minute), resent on resync and every minute
        if self.weather_msg is None or time.time() - self.weather_at > 600:
            if self.due("wx", 60):
                try:
                    self.weather_msg = self.msg_weather()
                    if self.weather_msg:
                        self.weather_at = self.weather_sent = time.time()
                        self.send(self.weather_msg)
                        log("weather:", self.weather_msg["city"], self.weather_msg["T"], self.weather_msg["c"])
                except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                    log("weather unavailable:", e)
        elif resync or time.time() - self.weather_sent > 60:
            self.weather_sent = time.time()
            self.send(self.weather_msg)
        if resync:
            self.need_resync = False

    def run(self):
        threading.Thread(target=self.reader, daemon=True).start()
        threading.Thread(target=self.serve_control, daemon=True).start()
        while True:
            if not self.ser:
                try:
                    self.open_serial()
                    self.need_resync = True
                except (serial.SerialException, OSError) as e:
                    log("display not connected:", e)
                    time.sleep(3)
                    continue
            self.step()
            time.sleep(0.1)

    # ---------------- local control
    def screenshot(self, path, timeout=12):
        while not self.shots.empty():
            self.shots.get_nowait()
        if not self.send({"t": "shot"}):
            return None
        (w, h), px = self.shots.get(timeout=timeout)
        return write_png(path, w, h, px)

    def serve_control(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                try:
                    if u.path == "/shot":
                        png = bridge.screenshot(os.path.join(bridge.args.shot_dir, "cyd_shot.png"))
                        return self.reply(200, png, "image/png") if png else self.reply(503, b"{}")
                    if u.path == "/ping":
                        bridge.last_pong = None
                        bridge.send({"t": "ping"})
                        for _ in range(20):
                            if bridge.last_pong:
                                break
                            time.sleep(0.05)
                        return self.reply(200 if bridge.last_pong else 503, json.dumps(bridge.last_pong or {}).encode())
                    if u.path == "/page":
                        msg = {"t": "page", "n": int(q.get("n", 0))}
                    elif u.path == "/tap":
                        msg = {"t": "tap", "x": int(q["x"]), "y": int(q["y"]), "ms": int(q.get("ms", 120))}
                        if "x2" in q:
                            msg.update(x2=int(q["x2"]), y2=int(q.get("y2", q["y"])))
                    elif u.path == "/cal":
                        msg = {"t": "cal"}
                    elif u.path == "/gamma":
                        msg = {"t": "gamma", "n": int(q.get("n", 1)), "ms": int(q.get("ms", 2500))}
                    elif u.path == "/toast":
                        msg = {"t": "toast", "m": q.get("m", ""), "ms": int(q.get("ms", 3000))}
                    elif u.path == "/bl":
                        msg = {"t": "bl", "v": int(q.get("v", 255))}
                    else:
                        return self.reply(404, b"{}")
                    ok = bridge.send(msg)
                    return self.reply(200 if ok else 503, b'{"ok":true}' if ok else b'{"error":"display not connected"}')
                except (KeyError, ValueError, queue.Empty) as e:
                    return self.reply(400, json.dumps({"error": str(e)}).encode())

        ThreadingHTTPServer(("127.0.0.1", self.args.ctl_port), Handler).serve_forever()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="auto",
                    help="serial port of the CYD, e.g. /dev/ttyUSB0 or COM5 (default: the first CH340/CP2102 found)")
    ap.add_argument("--baud", type=int, default=460800)
    ap.add_argument("--agent", default="http://127.0.0.1:8765", type=loopback_url,
                    help="PhoneBox agent's address on this PC (default: %(default)s)")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="PhoneBox config.json (shortcuts, weather, language)")
    ap.add_argument("--lang", default="auto", choices=("auto",) + LANGS,
                    help="display language; auto = PhoneBox's language, then the system locale")
    ap.add_argument("--ctl-port", type=int, default=8781, help="local control port (127.0.0.1 only)")
    ap.add_argument("--shot-dir", default="/tmp", help="where /shot also saves cyd_shot.png")
    ap.add_argument("--demo", action="store_true", help="made-up data, no PhoneBox needed (for screenshots)")
    args = ap.parse_args()
    log("PhoneBox -> CYD bridge started" + (" (demo data)" if args.demo else ""))
    Bridge(args).run()


if __name__ == "__main__":
    sys.exit(main())
