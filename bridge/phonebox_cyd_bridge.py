#!/usr/bin/env python3
"""PhoneBox -> ESP32 CYD bridge.

Reads the panel data from the local PhoneBox agent (http://127.0.0.1:8765, the same source the Android panel uses)
and sends it to the display over USB serial, one JSON line per message. Touches on the display come back the same
way and are forwarded to the agent (media keys, volume, shortcuts). The weather comes from Open-Meteo for the city
set in PhoneBox, like on the phone.

Several computers: the bridge can also show other computers that run PhoneBox with Wi-Fi on, like a phone paired
over Wi-Fi (HTTPS to their port 8766, trusting only their certificate, with their key). Tap the header on the Home
page to switch; the page after Home shows them all. Pair one with the link from its "Pair a phone over Wi-Fi" window:
  phonebox_cyd_bridge.py pair 'https://ersinkoc.github.io/phonebox/pair/#v=1&pc=...' [--name minipc]
  phonebox_cyd_bridge.py list | forget NAME | rename OLD NEW      (then restart the bridge)
  phonebox_cyd_bridge.py add-page    the same page on the phone panel of this PC (pushed every 2 s; --no-panel)

Local control port (127.0.0.1 only, default 8781), for testing and diagnostics:
  /shot      PNG of the screen          /page?n=3       go to page 3 (0 = Home)
  /tap?x=&y= simulated touch (x2/y2/ms for a drag)   /ping   firmware version and free memory
  /cal       start touch calibration    /gamma?n=0..2   panel gamma preset   /toast?m=text   /bl?v=0..255
  /pc?n=1    show computer 1 (0 = this PC)
"""
import argparse
import hashlib
import http.client
import ipaddress
import json
import math
import os
import queue
import socket
import ssl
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


def default_computers_path():
    """The bridge's own list of paired computers (it holds their keys: owner-only)."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "phonebox-cyd", "computers.json")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/phonebox-cyd/computers.json")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "phonebox-cyd", "computers.json")


DEFAULT_COMPUTERS = default_computers_path()
MAX_COMPUTERS = 6  # this PC + 5 paired ones: what the display's picker shows
PANEL_KEY = "cyd-computers"  # the pushed value the phone panel's page "Computers" reads
PROCS_PAGE = 4
QUOTAS_PAGE = 1


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ text (English / Italian)
LANGS = ("en", "it")

TEXT = {
    "en": {
        "now": "now", "min": "min", "h": "h", "d": "d", "ago": "{} ago", "just_now": "just now",
        "computers_page": "Computers",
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
        "computers_page": "Computer",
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
        ("monitoroff", "moon"), ("monitor-off", "moon"), ("screen off", "moon"), ("sleep", "moon"),
        ("mute", "mute"), ("lock", "lock"), ("shutdown", "power"), ("power", "power"),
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


def toggle_key(sc):
    """The name /api/state's "toggles" uses for an on/off shortcut: the builtin's name, or (other computers, whose
    commands the phone API leaves out) the shortcut's id when it is marked as a toggle."""
    cmd = sc.get("cmd") or ""
    if cmd.startswith("builtin:"):
        return cmd.split(":", 1)[1]
    return sc.get("id") if sc.get("toggle") else None


def summarize_state(s):
    """The four values of a computer's card on the page with every computer: CPU %, GPU %, RAM %, download B/s."""
    pc = s.get("pc") or {}
    gpu = (pc.get("gpu") or {}).get("util")
    total = pc.get("ramTotalGb") or 0
    used = pc.get("ramUsedGb")
    return {"c": None if pc.get("cpu") is None else round(pc["cpu"]),
            "g": None if gpu is None else round(gpu),
            "r": round(used * 100 / total) if total and used is not None else None,
            "n": round(pc.get("netDownBps") or 0)}


def claude_pct(q):
    """The first Claude limit's percentage (the header's figure), or None without quotas."""
    provs = q.get("providers") or []
    prov = next((p for p in provs if p.get("id") == "claude"), provs[0] if provs else None)
    limits = (prov or {}).get("limits") or []
    return int(round(limits[0].get("percent") or 0)) if limits else None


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

    def push(self, key, obj, ttl=20, timeout=3):
        """A value for the phone panel (PhoneBox's push API); it disappears after `ttl` seconds without a new one."""
        req = urllib.request.Request(f"{self.base}/api/push/{key}?ttl={ttl}", data=json.dumps(obj).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status


# ------------------------------------------------------------------ other computers (PhoneBox's Wi-Fi port)
class NotPaired(PermissionError):
    """The computer refused the key: it was rotated (a phone was disconnected there) or Wi-Fi was turned off."""


def device_id():
    """The id the bridge sends as X-PhoneBox-Device (letters and digits, at most 32): the other computer lists the
    display among its phones under it, where it can be named or disconnected."""
    return "cyd" + hashlib.sha256(socket.gethostname().encode()).hexdigest()[:12]


def via_of(host):
    try:
        return "Tailscale" if ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10") else "Wi-Fi"
    except ValueError:
        return "Wi-Fi"


class RemoteAgent:
    """Another computer's PhoneBox agent, reached the way a phone paired over Wi-Fi reaches it: HTTPS to its Wi-Fi
    port, trusting only the certificate whose SHA-256 fingerprint came with the pairing (it is self-signed, so the
    usual CA and host-name checks do not apply; the fingerprint replaces them and is checked before anything is sent),
    and its Wi-Fi key as a Bearer token. Its addresses are tried in order; the last one that worked goes first."""

    def __init__(self, entry, connect_timeout=2.5):
        self.name = entry["name"]
        self.hosts = list(entry.get("hosts") or [])
        self.port = int(entry.get("port") or 8766)
        self.token = entry["token"]
        self.fingerprint = entry["fingerprint"].lower().replace(":", "")
        self.connect_timeout = connect_timeout
        self.host = None  # the address in use
        self.last_host = None  # the last one that worked (for the via label while the computer is away)
        self.conn = None
        self.lock = threading.Lock()
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE  # pinned below instead

    @property
    def via(self):
        h = self.host or self.last_host
        return via_of(h) if h else ""

    def _try(self, host):
        conn = http.client.HTTPSConnection(host, self.port, timeout=self.connect_timeout, context=self.ctx)
        try:
            conn.connect()
            der = conn.sock.getpeercert(binary_form=True)
            if hashlib.sha256(der).hexdigest() != self.fingerprint:
                raise ssl.SSLError("not the paired computer's certificate")
        except OSError:
            conn.close()
            raise
        return conn

    def _connect(self):
        """All the addresses at once (a LAN address is often unreachable away from home or behind a VPN): the first
        that answers with the paired certificate wins."""
        errors: list = []
        rest = list(dict.fromkeys(([self.host] if self.host else []) + self.hosts))
        results = queue.Queue()

        def attempt(h):
            try:
                results.put((h, self._try(h), None))
            except OSError as e:
                results.put((h, None, e))

        for h in rest:
            threading.Thread(target=attempt, args=(h,), daemon=True).start()
        found = None
        received = 0
        for _ in rest:
            h, conn, err = results.get()
            received += 1
            if conn is None:
                errors.append(f"{h}: {err}")
            else:
                found = (h, conn)
                break
        if found:
            self.host, self.conn = found
            self.last_host = self.host
            threading.Thread(target=self._close_late, args=(results, len(rest) - received), daemon=True).start()
            return self.conn
        self.host = None
        raise OSError(f"{self.name} not reachable ({'; '.join(errors) or 'no address'})")

    @staticmethod
    def _close_late(results, pending):
        """Closes the connections of the addresses that answered after the winner."""
        for _ in range(max(0, pending)):
            _, conn, _ = results.get()
            if conn:
                conn.close()

    def _request(self, method, path, timeout):
        headers = {"Authorization": "Bearer " + self.token, "X-PhoneBox-Device": device_id(),
                   "X-PhoneBox-Model": "PhoneBox CYD", "Accept": "application/json"}
        with self.lock:
            for attempt in (0, 1):  # a kept-alive connection the other side closed: once more on a new one
                fresh = self.conn is None
                conn = self.conn or self._connect()
                try:
                    conn.sock.settimeout(timeout)
                    conn.request(method, path, body=b"" if method == "POST" else None, headers=headers)
                    r = conn.getresponse()
                    body = r.read()
                except (OSError, http.client.HTTPException) as e:
                    conn.close()
                    self.conn = None
                    # a kept-alive connection the other side closed: once more on a new one; a timeout or any other
                    # failure is the computer not answering, and the next request reconnects
                    closed = isinstance(e, (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError,
                                          ssl.SSLEOFError, ssl.SSLZeroReturnError))
                    if fresh or attempt or not closed:
                        raise OSError(f"{self.name}: {e}") from None
                    continue
                if r.getheader("Connection", "").lower() == "close":
                    conn.close()
                    self.conn = None
                if r.status in (401, 403):
                    raise NotPaired(f"{self.name} refused the key: pair it again")
                return r.status, body
        raise OSError(f"{self.name}: no answer")

    def get(self, path, timeout=4):
        status, body = self._request("GET", path, timeout)
        if status != 200:
            raise OSError(f"{self.name}: HTTP {status} for {path.split('?')[0]}")
        return json.loads(body.decode("utf-8"))

    def post(self, path, timeout=6):
        return self._request("POST", path, timeout)[0]


def parse_pair_link(link):
    """The link from PhoneBox's "Pair a phone over Wi-Fi" window: everything is in the fragment."""
    frag = urllib.parse.urlparse(link.strip()).fragment
    q = dict(urllib.parse.parse_qsl(frag, keep_blank_values=True))
    if q.get("v") != "1" or not q.get("c") or not q.get("fp") or not q.get("h"):
        raise ValueError("not a PhoneBox pairing link (copy the whole link, with the part after #)")
    fp = q["fp"].lower()
    if len(fp) != 64 or any(ch not in "0123456789abcdef" for ch in fp):
        raise ValueError("the link's certificate fingerprint is not valid")
    hosts = [h for h in q["h"].split(",") if h]
    return {"pc": q.get("pc") or hosts[0], "fingerprint": fp, "port": int(q.get("port") or 8766),
            "hosts": hosts, "code": q["c"]}


def claim_pairing(link, timeout=5):
    """Trades the link's one-time code for the computer's Wi-Fi key, over TLS to the pinned certificate."""
    p = parse_pair_link(link)
    probe = RemoteAgent({"name": p["pc"], "hosts": p["hosts"], "port": p["port"], "token": "",
                         "fingerprint": p["fingerprint"]}, connect_timeout=timeout)
    conn = probe._connect()  # checks the fingerprint before the code leaves this PC
    try:
        body = json.dumps({"code": p["code"]}).encode()
        conn.request("POST", "/api/pair/claim", body=body, headers={
            "Content-Type": "application/json", "X-PhoneBox-Device": device_id(), "X-PhoneBox-Model": "PhoneBox CYD"})
        r = conn.getresponse()
        data = r.read()
    finally:
        conn.close()
    if r.status != 200:
        raise PermissionError("the computer refused the code: it is used, expired (5 minutes) or replaced by a newer one")
    d = json.loads(data.decode("utf-8"))
    if not d.get("token") or (d.get("fingerprint") or "").lower() != p["fingerprint"]:
        raise ValueError("unexpected answer from the computer")
    return {"pc": d.get("pc") or p["pc"], "hosts": d.get("hosts") or p["hosts"], "port": int(d.get("port") or p["port"]),
            "token": d["token"], "fingerprint": p["fingerprint"], "found_at": probe.host}


def load_computers(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    d.setdefault("local", {})
    d.setdefault("remote", [])
    d.setdefault("active", "")
    return d


def save_computers(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def local_name(d):
    return (d.get("local") or {}).get("name") or socket.gethostname().split(".")[0]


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
        if path == "/api/config":  # as other computers send it: without the commands
            return {"config": {"shortcuts": [{k: v for k, v in sc.items() if k != "cmd"} | {"toggle": k == "mute"}
                                             for sc in DEMO_CONFIG["shortcuts"] for k in [sc["id"]]]}}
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
        self.computers_path = getattr(args, "computers", None)
        self.pcs = []      # [{"name", "agent", "remote", "ok"}]; 0 = this PC
        self.active = 0
        self.local_named = False
        self.pcs_sent = 0
        self.pcs_sig = None
        self.all_sent = 0.0
        self.panel_sent = 0.0
        self.panel_failed = False
        self.remote_sc_sig = None
        self.load_pcs()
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
        self.hello_logged = 0
        self.fw = None
        self.next = {}

    def t(self, key):
        return TEXT[self.lang][key]

    # ---------------- computers
    def load_pcs(self):
        """This PC first, then the computers paired with `pair` (at most MAX_COMPUTERS in all)."""
        if self.demo:
            self.pcs = [{"name": "desktop", "agent": self.agent, "remote": False, "ok": True},
                        {"name": "laptop", "agent": DemoAgent(), "remote": True, "ok": True, "via": "Tailscale"}]
            return
        d = load_computers(self.computers_path) if self.computers_path else {"local": {}, "remote": [], "active": ""}
        self.local_named = bool((d.get("local") or {}).get("name"))
        self.pcs = [{"name": local_name(d), "agent": self.agent, "remote": False, "ok": None}]
        for e in d["remote"][:MAX_COMPUTERS - 1]:
            try:
                self.pcs.append({"name": e["name"], "agent": RemoteAgent(e), "remote": True, "ok": None})
            except (KeyError, TypeError, ValueError) as err:
                log("computers.json: skipped an entry:", err)
        names = [pc["name"] for pc in self.pcs]
        self.active = names.index(d["active"]) if d.get("active") in names else 0
        self.agent = self.pcs[self.active]["agent"]
        if len(self.pcs) > 1:
            log("computers:", ", ".join(names), "- showing", names[self.active])

    def is_remote(self):
        return bool(self.pcs and self.pcs[self.active]["remote"])

    def switch_pc(self, n):
        if not 0 <= n < len(self.pcs) or n == self.active:
            self.pcs_sig = None  # resend the list: the display closes its picker on it
            return
        self.active = n
        pc = self.pcs[n]
        self.agent = pc["agent"]
        self.shortcuts = []
        self.claude_pct = None
        self.remote_sc_sig = None
        self.config_mtime = 0
        self.pcs_sig = None
        self.need_resync = True
        log("showing", pc["name"])
        if self.computers_path and not self.demo:
            try:
                d = load_computers(self.computers_path)
                d["active"] = pc["name"] if n else ""
                save_computers(self.computers_path, d)
            except (OSError, ValueError) as e:
                log("could not remember the computer:", e)

    def set_ok(self, i, ok):
        if 0 <= i < len(self.pcs):
            self.pcs[i]["ok"] = ok

    def msg_pcs(self, force=False):
        """The computers for the display's picker; sent when something changes, on resync and every 30 s."""
        if len(self.pcs) < 2 and not force:
            return None
        rows = []
        for i, pc in enumerate(self.pcs):
            via = "USB" if not pc["remote"] else (pc.get("via") or getattr(pc["agent"], "via", "") or "")
            rows.append({"n": pc["name"][:20], "v": via, "ok": 1 if pc["ok"] else 0 if pc["ok"] is False else 2})
        msg = {"t": "pcs", "a": self.active, "l": rows}
        sig = json.dumps(msg)
        if not force and sig == self.pcs_sig and time.time() - self.pcs_sent < 30:
            return None
        self.pcs_sig, self.pcs_sent = sig, time.time()
        return msg

    def poll_pc(self, i):
        """One reading of a computer not on screen (the main loop reads the one on screen): its values for the page with
        every computer, whether it answers, and its Claude usage at most every 30 s."""
        if (i == self.active and self.ser is not None) or not 0 <= i < len(self.pcs):
            return  # with the display plugged in, its main loop reads the computer on screen
        pc = self.pcs[i]
        try:
            pc["sum"] = summarize_state(pc["agent"].get("/api/state", timeout=1.5))
        except Exception as e:  # anything, a malformed reply included: down, and the poller keeps going
            if pc["ok"] is not False:
                log(f"{pc['name']}: {e}")
            pc["ok"] = False
            return
        pc["ok"] = True
        if time.time() - pc.get("cl_at", 0) > 30:  # the Claude figure; a failure here keeps the last one
            pc["cl_at"] = time.time()
            try:
                pc["cl"] = claude_pct(pc["agent"].get("/api/quotas", timeout=4))
            except Exception as e:
                log(f"{pc['name']}: quotas: {e}")

    def poll_loop(self, i):
        """Background, one per computer: a slow or absent computer does not delay the others."""
        while True:
            self.poll_pc(i)
            time.sleep(2)

    def all_tick(self):
        msg = self.msg_all()
        if msg:
            self.send(msg)

    def all_loop(self):
        """Background: the values of every computer reach the display even while the main loop waits on a slow one."""
        while True:
            self.all_tick()
            time.sleep(0.5)

    def panel_loop(self):
        """Background, apart from the display's: a slow or stuck agent delays only the phone panel."""
        while True:
            self.panel_tick()
            time.sleep(0.5)

    def msg_all(self, force=False):
        """Every computer's values for the page that shows them all; every 2 s, with 2+ computers."""
        if len(self.pcs) < 2 or (not force and time.time() - self.all_sent < 2):
            return None
        rows = []
        for pc in self.pcs:
            ok = 1 if pc["ok"] else 0 if pc["ok"] is False else 2
            row = {"ok": ok}
            if ok == 1 and pc.get("sum"):
                row.update(pc["sum"], cl=pc.get("cl"))
            rows.append(row)
        self.all_sent = time.time()
        return {"t": "all", "l": rows}

    # ---------------- the phone panel
    def msg_panel(self):
        """Every computer for the PhoneBox page "Computers" (panel/computers.html), with 2+ computers."""
        if len(self.pcs) < 2 or self.demo or getattr(self.args, "no_panel", False):
            return None
        rows = []
        for i, pc in enumerate(self.pcs):
            via = "USB" if not pc["remote"] else (pc.get("via") or getattr(pc["agent"], "via", "") or "")
            ok = 1 if pc["ok"] else 0 if pc["ok"] is False else 2
            row = {"name": pc["name"], "via": via, "ok": ok, "active": i == self.active}
            if ok == 1 and pc.get("sum"):
                row.update(pc["sum"], cl=pc.get("cl"))
            rows.append(row)
        return {"v": 1, "pcs": rows}

    def panel_tick(self):
        if time.time() - self.panel_sent < 2:
            return
        msg = self.msg_panel()
        if not msg:
            return
        self.panel_sent = time.time()
        try:
            self.pcs[0]["agent"].push(PANEL_KEY, msg, ttl=20)
            self.panel_failed = False
        except Exception as e:  # anything (a garbled answer too): logged once, and the panel thread keeps going
            if not self.panel_failed:
                log("phone panel: could not push to this PC's agent:", e)
            self.panel_failed = True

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
            if c == "hello":  # also every 3 s while the display has no data: log it once a minute
                if time.time() - self.hello_logged > 60 or m.get("fw") != self.fw:
                    log("display ready, firmware", m.get("fw"))
                    self.hello_logged, self.fw = time.time(), m.get("fw")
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
            elif c == "pc":
                self.switch_pc(int(m.get("n", 0)))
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
        remote = self.is_remote()
        if not remote:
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
        return None if remote else self.sc_msg()

    def sc_msg(self):
        return {"t": "sc", "s": [{"id": s.get("id"), "l": s.get("label") or s.get("id"), "c": s.get("color") or "#20292d",
                                  "i": shortcut_icon(s)} for s in self.shortcuts[:12]]}

    def msg_remote_shortcuts(self):
        """Another computer's shortcuts, from its settings as a phone sees them (labels, colors; never the commands).
        The weather and the language stay this PC's: the display sits here."""
        if not self.is_remote():
            return None
        cfg = (self.agent.get("/api/config") or {}).get("config") or {}
        self.shortcuts = cfg.get("shortcuts") or []
        msg = self.sc_msg()
        sig = json.dumps(msg)
        if sig == self.remote_sc_sig and time.time() - self.shortcuts_sent < 60:
            return None
        self.remote_sc_sig, self.shortcuts_sent = sig, time.time()
        return msg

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
        on = [sc.get("id") for sc in self.shortcuts if toggle_key(sc) and toggles.get(toggle_key(sc))]
        cur = self.pcs[self.active] if self.pcs else {"name": "", "remote": False}
        if self.pcs:
            cur["sum"] = summarize_state(s)
        host = cur["name"] if (cur["remote"] or self.local_named) else (s.get("host") or cur["name"] or "PC")
        via = (cur.get("via") or getattr(self.agent, "via", "")) if cur["remote"] else "USB"
        return {
            "t": "st", "lt": local_time, "host": host, "via": via,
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
        if self.pcs:
            self.pcs[self.active]["cl"] = self.claude_pct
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
            ("state", 1, self.msg_state),
            ("quotas", 10 if self.page == QUOTAS_PAGE else 30, self.msg_quotas),
            ("work", 3, self.msg_work),
        ]
        if self.is_remote():
            jobs.append(("rsc", 15, self.msg_remote_shortcuts))
        if self.page == PROCS_PAGE or resync:
            jobs.append(("procs", 2, self.msg_procs))
        active = self.active
        for key, every, fn in jobs:
            if not self.due(key, every):
                continue
            try:
                msg = fn()
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                if key == "state" and self.pcs and self.pcs[active]["ok"] is not False:
                    log(f"{key}: agent not reachable ({e})")
                elif key != "state":
                    log(f"{key}: agent not reachable ({e})")
                if key == "state":
                    self.set_ok(active, False)
                    for k in ("quotas", "work", "rsc", "procs"):  # don't wait on every other request too
                        self.next[k] = time.monotonic() + 3
                self.next[key] = time.monotonic() + 3
                if key == "state":
                    break
                continue
            if key == "state":
                self.set_ok(active, True)
            if msg:
                self.send(msg)
        pcs = self.msg_pcs(force=resync and len(self.pcs) > 1)
        if pcs:
            self.send(pcs)
        if resync:  # otherwise all_loop sends it
            everyone = self.msg_all(force=True)
            if everyone:
                self.send(everyone)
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
        if len(self.pcs) > 1:
            for i in range(len(self.pcs)):
                threading.Thread(target=self.poll_loop, args=(i,), daemon=True).start()
            threading.Thread(target=self.all_loop, daemon=True).start()
            threading.Thread(target=self.panel_loop, daemon=True).start()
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
                    elif u.path == "/pc":
                        bridge.switch_pc(int(q.get("n", 0)))
                        return self.reply(200, json.dumps({"active": bridge.active,
                                                           "names": [p["name"] for p in bridge.pcs]}).encode())
                    else:
                        return self.reply(404, b"{}")
                    ok = bridge.send(msg)
                    return self.reply(200 if ok else 503, b'{"ok":true}' if ok else b'{"error":"display not connected"}')
                except (KeyError, ValueError, queue.Empty) as e:
                    return self.reply(400, json.dumps({"error": str(e)}).encode())

        ThreadingHTTPServer(("127.0.0.1", self.args.ctl_port), Handler).serve_forever()


def cmd_pair(args):
    d = load_computers(args.computers)
    try:
        got = claim_pairing(args.link)
    except (ValueError, PermissionError, OSError) as e:
        print("Pairing failed:", e, file=sys.stderr)
        return 1
    name = (args.name or got["pc"]).strip()[:20]
    others = [e for e in d["remote"] if e.get("fingerprint") != got["fingerprint"]]  # pairing again replaces it
    if name == local_name(d) or any(e["name"] == name for e in others):
        print(f"A computer is already called {name!r}: choose another with --name", file=sys.stderr)
        return 1
    if len(others) >= MAX_COMPUTERS - 1:
        print(f"The display shows at most {MAX_COMPUTERS} computers: forget one first", file=sys.stderr)
        return 1
    others.append({"name": name, "pc": got["pc"], "hosts": got["hosts"], "port": got["port"],
                   "token": got["token"], "fingerprint": got["fingerprint"]})
    d["remote"] = others
    save_computers(args.computers, d)
    print(f"Paired with {got['pc']} as {name!r} (reached at {got['found_at']}); saved in {args.computers}")
    print("Restart the bridge to show it: systemctl --user restart phonebox-cyd")
    return 0


PANEL_HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "panel", "computers.html")


def page_with_widget(cfg, html, title):
    """PhoneBox settings with the page "Computers" (one full-size Custom HTML widget): added at the end, or, when it is
    there already, only the widget's HTML updated; what you changed (title, icon, place, the widget's size and options,
    other widgets) stays."""
    widget = {"id": PANEL_KEY, "type": "html", "x": 0, "y": 0, "w": 12, "h": 6,
              "options": {"html": html, "transparent": True, "swipe": True}}
    if not isinstance(cfg.get("pages"), list):
        cfg["pages"] = []
    pages = cfg["pages"]
    for page in pages:
        if page.get("id") == PANEL_KEY:
            widgets = page.get("widgets") if isinstance(page.get("widgets"), list) else []
            page["widgets"] = widgets
            mine = next((w for w in widgets if w.get("id") == PANEL_KEY), None)
            if mine is None:
                widgets.insert(0, widget)
            else:
                if not isinstance(mine.get("options"), dict):
                    mine["options"] = {}
                mine["options"]["html"] = html
            return cfg
    pages.append({"id": PANEL_KEY, "title": title, "icon": "\U0001f5a5\ufe0f", "enabled": True, "widgets": [widget]})
    return cfg


def cmd_add_page(args):
    """Adds the page "Computers" to this PC's PhoneBox (its settings API, as the settings page saves them)."""
    with open(PANEL_HTML, encoding="utf-8") as f:
        html = f.read()
    base = args.agent.rstrip("/")
    with urllib.request.urlopen(base + "/api/settings", timeout=6) as r:
        version = r.headers.get("X-Config-Version")
        cfg = json.loads(r.read().decode("utf-8"))
    lang = pick_lang(args.lang, (cfg.get("display") or {}).get("language"))
    title = TEXT[lang]["computers_page"]
    cfg = page_with_widget(cfg, html, title)
    headers = {"Content-Type": "application/json"}
    if version:
        headers["X-Config-Version"] = version  # PhoneBox refuses the save if the settings changed in between
    req = urllib.request.Request(base + "/api/settings", data=json.dumps(cfg).encode(), headers=headers, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as e:
        sys.exit(f"PhoneBox did not save the page: {e.code} {e.read().decode('utf-8', 'replace')[:200]}")
    page = next(p for p in cfg["pages"] if p.get("id") == PANEL_KEY)
    print(f"Page \"{page.get('title')}\" is in PhoneBox's pages; the phone shows it at its next reload.")
    return 0


def cmd_list(args):
    d = load_computers(args.computers)
    print(f"0  {local_name(d)}  (this PC, USB)" + ("  <- on screen" if not d["active"] else ""))
    for i, e in enumerate(d["remote"], 1):
        mark = "  <- on screen" if d["active"] == e["name"] else ""
        print(f"{i}  {e['name']}  ({e.get('pc')}: {', '.join(e.get('hosts') or [])} port {e.get('port')}){mark}")
    return 0


def cmd_forget(args):
    d = load_computers(args.computers)
    left = [e for e in d["remote"] if e["name"] != args.name]
    if len(left) == len(d["remote"]):
        print(f"No paired computer called {args.name!r}", file=sys.stderr)
        return 1
    d["remote"] = left
    if d["active"] == args.name:
        d["active"] = ""
    save_computers(args.computers, d)
    print(f"Forgot {args.name!r}. It still lists the display among its phones: disconnect it there to revoke the key.")
    return 0


def cmd_rename(args):
    d = load_computers(args.computers)
    new = args.new.strip()[:20]
    names = [local_name(d)] + [e["name"] for e in d["remote"]]
    if not new or new in names:
        print(f"{new!r} is empty or already used", file=sys.stderr)
        return 1
    if args.old == local_name(d):
        d["local"]["name"] = new
    else:
        e = next((e for e in d["remote"] if e["name"] == args.old), None)
        if not e:
            print(f"No computer called {args.old!r}", file=sys.stderr)
            return 1
        e["name"] = new
    if d["active"] == args.old:
        d["active"] = new
    save_computers(args.computers, d)
    print(f"{args.old!r} is now {new!r}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="auto",
                    help="serial port of the CYD, e.g. /dev/ttyUSB0 or COM5 (default: the first CH340/CP2102 found)")
    ap.add_argument("--baud", type=int, default=460800)
    ap.add_argument("--agent", default="http://127.0.0.1:8765", type=loopback_url,
                    help="PhoneBox agent's address on this PC (default: %(default)s)")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="PhoneBox config.json (shortcuts, weather, language)")
    ap.add_argument("--computers", default=DEFAULT_COMPUTERS,
                    help="the paired computers and their keys (default: %(default)s)")
    ap.add_argument("--lang", default="auto", choices=("auto",) + LANGS,
                    help="display language; auto = PhoneBox's language, then the system locale")
    ap.add_argument("--ctl-port", type=int, default=8781, help="local control port (127.0.0.1 only)")
    ap.add_argument("--shot-dir", default="/tmp", help="where /shot also saves cyd_shot.png")
    ap.add_argument("--demo", action="store_true", help="made-up data, no PhoneBox needed (for screenshots)")
    ap.add_argument("--no-panel", action="store_true",
                    help="don't push every computer to this PC's PhoneBox for the phone panel's page")
    sub = ap.add_subparsers(dest="cmd", metavar="{pair,list,forget,rename,add-page}")
    p = sub.add_parser("pair", help="pair another computer from its Wi-Fi pairing link")
    p.add_argument("link", help="the link of its \"Pair a phone over Wi-Fi\" window (quote it: it contains & and #)")
    p.add_argument("--name", help="name on the display (default: the computer's own name)")
    sub.add_parser("list", help="list the computers")
    p = sub.add_parser("forget", help="forget a paired computer")
    p.add_argument("name")
    p = sub.add_parser("rename", help="rename a computer on the display (this PC too)")
    p.add_argument("old")
    p.add_argument("new")
    sub.add_parser("add-page", help="add the page with every computer to this PC's PhoneBox (the phone panel)")
    args = ap.parse_args(argv)
    if args.cmd:
        return {"pair": cmd_pair, "list": cmd_list, "forget": cmd_forget, "rename": cmd_rename,
                "add-page": cmd_add_page}[args.cmd](args)
    log("PhoneBox -> CYD bridge started" + (" (demo data)" if args.demo else ""))
    Bridge(args).run()


if __name__ == "__main__":
    sys.exit(main())
