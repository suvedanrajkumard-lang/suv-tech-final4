import http.server
import socketserver
import socket
import threading
import json
import time
import os
import sys
import urllib.parse
import mimetypes
import queue
import copy
import uuid
import hashlib
import base64
import struct
import re
import subprocess
import qr_pure

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

def get_resource_dir():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def get_data_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

_SELECTED_LAN_IP = None

def _score_ip_candidate(ip, adapter_name=""):
    """Higher score = more likely the real offline Wi-Fi or hotspot LAN IP."""
    if not ip or ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0":
        return -1000
    name = (adapter_name or "").lower()
    score = 0
    # Deprioritize virtual adapters (VirtualBox, VMware, WSL, Hyper-V, Docker, VPN)
    for bad in ("virtual", "vbox", "vmware", "wsl", "hyper-v", "vethernet", "docker", "loopback", "tap", "tun", "vpn", "zerotier", "tailscale", "bluetooth"):
        if bad in name:
            score -= 80
    # Prioritize Wi-Fi and Mobile Hotspot adapters
    for good in ("wi-fi", "wifi", "wireless", "wlan", "local area connection*", "hotspot"):
        if good in name:
            score += 60
    if "ethernet" in name and score >= 0:
        score += 20
    # Subnet heuristics
    if ip.startswith("192.168.137."):  # Windows Mobile Hotspot default
        score += 50
    elif ip.startswith("192.168.43.") or ip.startswith("192.168.42."):  # Android hotspot
        score += 45
    elif ip.startswith("192.168.56."):  # VirtualBox Host-Only default
        score -= 70
    elif ip.startswith("192.168."):
        score += 35
    elif ip.startswith("10."):
        score += 25
    elif re.match(r"^172\.(1[6-9]|2[0-9]|3[0-1])\.", ip):
        score += 10
    return score

def get_all_lan_ips():
    """Return list of dicts: [{"ip": ..., "name": ..., "broadcast": ..., "score": ...}] sorted best-first."""
    found = {}

    def add_ip(ip, name="", mask="255.255.255.0"):
        ip = (ip or "").strip()
        if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", ip):
            return
        if ip.startswith("127.") or ip == "0.0.0.0":
            return
        # Compute subnet broadcast address
        try:
            ip_b = [int(x) for x in ip.split(".")]
            mk_b = [int(x) for x in mask.split(".")]
            bc = ".".join(str((ip_b[i] & mk_b[i]) | (255 ^ mk_b[i])) for i in range(4))
        except Exception:
            parts = ip.split(".")
            bc = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
        sc = _score_ip_candidate(ip, name)
        if ip not in found or sc > found[ip]["score"]:
            found[ip] = {"ip": ip, "name": name or "Network Adapter", "broadcast": bc, "score": sc}

    # 1. Windows ipconfig parsing (works 100% offline, detects adapter names & real Wi-Fi/Hotspot IPs!)
    if sys.platform.startswith("win"):
        try:
            out = subprocess.check_output(
                ["ipconfig"],
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            cur_adapter = ""
            cur_ip = ""
            for line in out.splitlines():
                stripped = line.strip()
                if line and not line[0].isspace() and line.rstrip().endswith(":"):
                    cur_adapter = line.rstrip()[:-1].strip()
                    cur_ip = ""
                elif "IPv4" in stripped and ":" in stripped:
                    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", stripped.split(":", 1)[1])
                    if m:
                        cur_ip = m.group(1)
                        add_ip(cur_ip, cur_adapter)
                elif "Subnet Mask" in stripped and cur_ip and ":" in stripped:
                    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", stripped.split(":", 1)[1])
                    if m:
                        add_ip(cur_ip, cur_adapter, m.group(1))
        except Exception:
            pass

    # 2. Default-route UDP trick (helps when internet/gateway exists)
    for target in ("8.8.8.8", "192.168.1.1", "192.168.0.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.25)
            s.connect((target, 80))
            dip = s.getsockname()[0]
            s.close()
            if dip and not dip.startswith("127."):
                if dip not in found:
                    add_ip(dip, "Primary Route")
                else:
                    found[dip]["score"] += 15
                break
        except Exception:
            pass

    # 3. Fallback hostname enumeration (offline cross-platform)
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            add_ip(info[4][0], "Host Interface")
    except Exception:
        pass

    items = sorted(found.values(), key=lambda x: x["score"], reverse=True)
    # Exclude APIPA if we have any real non-APIPA address
    real = [x for x in items if not x["ip"].startswith("169.254.")]
    return real if real else items

def set_preferred_lan_ip(ip):
    global _SELECTED_LAN_IP
    if ip and re.match(r"^\d{1,3}(\.\d{1,3}){3}$", str(ip).strip()):
        _SELECTED_LAN_IP = str(ip).strip()
    else:
        _SELECTED_LAN_IP = None

def get_lan_ip():
    all_ips = get_all_lan_ips()
    if _SELECTED_LAN_IP and any(x["ip"] == _SELECTED_LAN_IP for x in all_ips):
        return _SELECTED_LAN_IP
    if all_ips:
        return all_ips[0]["ip"]
    return "127.0.0.1"

WIN_METHODS = {
    "PTF": "Win by Final Score",
    "PTG": "Win by Point Gap",
    "PUN": "Win by Punitive Declaration (Gam-jeom)",
    "SUP": "Win by Superiority",
    "RSC": "Referee Stops Contest",
    "KO":  "Win by Knockout",
    "WDR": "Win by Withdrawal",
    "DSQ": "Win by Disqualification",
    "DQB": "Disqualification (Unsportsmanlike Behavior)",
    "BYE": "Win by Bye",
    "GDP": "Win by Golden Point"
}

WT_POOMSAE_LIST = [
    "Punches",
    "Basic 1",
    "Basic 2",
    "Taegeuk 1 Jang", "Taegeuk 2 Jang", "Taegeuk 3 Jang", "Taegeuk 4 Jang",
    "Taegeuk 5 Jang", "Taegeuk 6 Jang", "Taegeuk 7 Jang", "Taegeuk 8 Jang",
    "Koryo", "Keumgang", "Taebaek", "Pyongwon", "Sipjin", "Jitae",
    "Chonkwon", "Hansu", "Ilyeo"
]

COURT_PRESETS = [f"COURT {i}" for i in range(1, 13)]

AGE_CATEGORIES = [
    "Pee-Wee (Under 8)",
    "Sub-Junior (8-11)",
    "Cadet (12-14)",
    "Junior (15-17)",
    "Under 30 (18-30)",
    "Senior (18+)",
    "Under 40 (31-40)",
    "Under 50 (41-50)",
    "Under 60 (51-60)",
    "Under 65 (61-65)",
    "Over 65 (65+)",
    "Open / Custom"
]

BREAK_PRESETS = {
    "match1":   {"title": "MATCH IN 1 MINUTE",    "subtitle": "Get ready on deck",             "duration": 60},
    "match2":   {"title": "MATCH IN 2 MINUTES",   "subtitle": "Athletes report to mat",        "duration": 120},
    "match5":   {"title": "MATCH IN 5 MINUTES",   "subtitle": "Please report to the court",    "duration": 300},
    "match10":  {"title": "MATCH IN 10 MINUTES",  "subtitle": "Next bout warming up",          "duration": 600},
    "lunch30":  {"title": "LUNCH BREAK",          "subtitle": "Tournament resumes shortly",    "duration": 1800},
    "lunch60":  {"title": "LUNCH BREAK",          "subtitle": "Afternoon session coming up",   "duration": 3600},
    "tea15":    {"title": "TEA BREAK",            "subtitle": "Short refreshment break",       "duration": 900},
    "warmup":   {"title": "WARM-UP TIME",         "subtitle": "Prepare for next division",     "duration": 300},
    "opening":  {"title": "OPENING CEREMONY",     "subtitle": "Welcome to SUV Tech Solutions", "duration": 600},
    "medal":    {"title": "MEDAL CEREMONY",       "subtitle": "Award presentation on podium",  "duration": 900},
    "tech":     {"title": "TECHNICAL BREAK",      "subtitle": "Mat inspection / pause",        "duration": 300},
}

def judge_label(jid):
    if isinstance(jid, str) and jid.startswith("J") and jid[1:].isdigit():
        return f"Judge {jid[1:]}"
    return str(jid)

def default_state():
    return {
        "brand": {
            "appName": "SUV Tech Solutions",
            "tournament": "SUV TECH SOLUTIONS — WT TAEKWONDO CHAMPIONSHIP",
            "mat": "COURT 1",
            "logoVersion": 1
        },
        "mode": "kyorugi",  # kyorugi | recognized | freestyle
        "audio": {
            "volume": 1.8,
            "buzzerStyle": "arena",  # arena | electronic | gong
            "muted": False,
            "lastEvent": None,
            "eventSeq": 0
        },
        "judgesOnline": {},
        "judgeSlots": {},
        "showQrOnTv": False,
        "schedule": {
            "active": False,
            "paused": False,
            "title": "MATCH IN 5 MINUTES",
            "subtitle": "Please report to Court 1",
            "duration": 300,
            "timeLeft": 300,
            "preset": "match5",
            "showQr": False
        },
        "kyorugi": {
            "settings": {
                "ruleSystem": "bestof3",      # bestof3 | cumulative
                "roundsTotal": 3,
                "roundDuration": 120,
                "restDuration": 60,
                "preCountdown": 3,            # 0, 3, 5, 10
                "ptgLimit": 12,
                "gamjeomLimit": 5,
                "ivrQuota": 1,
                "pt1Value": 1,
                "pt2Value": 2,
                "pt3Value": 3,
                "advBodyPoints": 4,           # Swipe up on 2 -> 4
                "advHeadPoints": 6,           # Swipe up on 3 -> 6 (editable to 5)
                "judgeCount": 3,              # 1..4
                "consensusCount": 1,          # Default 1 = Zero-latency instant scoring (editable 1..4)
                "consensusWindowMs": 1200,
                "autoDeclareWinner": True,
                "kyeshiDuration": 60,
                "goldenPointDuration": 60,
                "goldenPointWinPts": 2
            },
            "match": {
                "matchNumber": 101,
                "ageCategory": "Senior (18+)",
                "weightCategory": "Male -68kg",
                "category": "Senior (18+) Male -68kg",
                "stage": "FINAL",
                "blueName": "ATHLETE BLUE",
                "blueClub": "SUV ACADEMY",
                "blueCoach": "COACH BLUE",
                "redName": "ATHLETE RED",
                "redClub": "TKD CLUB",
                "redCoach": "COACH RED",
                "flipped": False
            },
            "live": {
                "round": 1,
                "phase": "idle",              # idle | precountdown | running | paused | rest | kyeshi | ivr | round_end | finished
                "preCountLeft": 0,
                "timeLeft": 120,
                "restLeft": 60,
                "kyeshiLeft": 60,
                "knockdownActive": False,
                "knockdownCount": 0,
                "blueScore": 0,
                "redScore": 0,
                "blueGamjeom": 0,
                "redGamjeom": 0,
                "blueRoundsWon": 0,
                "redRoundsWon": 0,
                "blueTechPoints": 0,
                "redTechPoints": 0,
                "blueHits": {"p1": 0, "p2": 0, "p3": 0, "p4": 0, "p6": 0},
                "redHits":  {"p1": 0, "p2": 0, "p3": 0, "p4": 0, "p6": 0},
                "blueIvr": 1,
                "redIvr": 1,
                "ivrRequest": None,
                "roundResults": [],
                "winner": None,
                "hitLog": [],
                "recentVotes": [],
                "canUndo": False
            },
            "queue": [],
            "history": []
        },
        "recognized": {
            "settings": {
                "roundsTotal": 2,             # 1 | 2 | 3 FORMS / ROUNDS
                "roundDuration": 90,          # Reverse countdown from 90s -> 00:00
                "restDuration": 30,           # Rest countdown between rounds
                "preCountdown": 3,            # Pre-start 3-2-1 countdown
                "judgeCount": 5,              # 3 | 5 | 7
                "matchFormat": "single",      # single | h2h
                "dropHighLow": True,
                "maxAccuracy": 4.0,
                "maxPresentation": 6.0,
                "penaltyStep": 0.3,
                "autoBuzzer": True
            },
            "current": {
                "resetSeq": 1,
                "round": 1,                   # 1, 2, or 3
                "phase": "idle",              # idle | precountdown | running | paused | rest | round1_done | round2_done | finished
                "preCountLeft": 0,
                "timeLeft": 90,
                "restLeft": 30,
                "athleteName": "ATHLETE 1",
                "club": "SUV ACADEMY",
                "ageCategory": "Senior (18+)",
                "weightCategory": "Individual",
                "category": "Senior (18+) Individual",
                "poomsae1": "Taegeuk 7 Jang",
                "poomsae2": "Koryo",
                "poomsae3": "Keumgang",
                "poomsae": "Taegeuk 7 Jang",
                "side": "blue",
                "deductions": 0.0,
                "judges": {},
                "finalAccuracy": 4.0,
                "finalPresentation": 4.5,
                "finalTotal": 8.5,
                "droppedAcc": [],
                "droppedPres": [],
                "rawTotal": 8.5,
                "round1Result": None,
                "round2Result": None,
                "round3Result": None,
                "combinedAvg": None,
                "combinedPresAvg": None,
                "combinedRawAvg": None,
                "revealed": False
            },
            "h2h": {
                "blueName": "CHUNG ATHLETE",
                "blueClub": "TEAM BLUE",
                "blueScore1": None,
                "blueScore2": None,
                "blueScore3": None,
                "bluePresAvg": 0.0,
                "blueAvg": None,
                "redName": "HONG ATHLETE",
                "redClub": "TEAM RED",
                "redScore1": None,
                "redScore2": None,
                "redScore3": None,
                "redPresAvg": 0.0,
                "redAvg": None
            },
            "winner": None,
            "queue": [],
            "previousStack": [],
            "rankings": []
        },
        "freestyle": {
            "settings": {
                "judgeCount": 5,              # 3 | 5 | 7
                "timerDirection": "up",       # up | reverse
                "timeMin": 90,
                "timeMax": 100,
                "preCountdown": 0,
                "dropHighLow": True,
                "penaltyStep": 0.3,
                "maxTechnical": 6.0,
                "maxPresentation": 4.0
            },
            "current": {
                "resetSeq": 1,
                "phase": "idle",              # idle | precountdown | running | paused | finished
                "preCountLeft": 0,
                "athleteName": "FREESTYLE ATHLETE 1",
                "club": "SUV ACADEMY",
                "ageCategory": "Senior (18+)",
                "weightCategory": "Individual",
                "category": "Freestyle Individual Over 17",
                "musicFile": "",
                "timer": 0,
                "timerRunning": False,
                "deductions": 0.0,
                "deductionLog": [],
                "judges": {},
                "finalTech": 4.2,
                "finalPres": 2.8,
                "finalTotal": 7.0,
                "droppedTech": [],
                "droppedPres": [],
                "revealed": False
            },
            "winner": None,
            "rankings": []
        }
    }

# ---------------- ZERO-DEPENDENCY RFC 6455 WEBSOCKET HELPERS ----------------

def ws_encode_frame(text_bytes, opcode=0x1):
    length = len(text_bytes)
    header = bytearray([0x80 | opcode])
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + text_bytes

def ws_recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)

def ws_read_frame(sock):
    hdr = ws_recv_exact(sock, 2)
    if not hdr:
        return None, None
    b1, b2 = hdr[0], hdr[1]
    opcode = b1 & 0x0F
    masked = (b2 & 0x80) != 0
    length = b2 & 0x7F
    if length == 126:
        ext = ws_recv_exact(sock, 2)
        if not ext:
            return None, None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = ws_recv_exact(sock, 8)
        if not ext:
            return None, None
        length = struct.unpack("!Q", ext)[0]
    if length > 2_000_000:
        return None, None
    mask_key = ws_recv_exact(sock, 4) if masked else None
    payload = ws_recv_exact(sock, length) if length > 0 else b""
    if payload is None:
        return None, None
    if masked and mask_key:
        payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
    return opcode, payload


class WSClient:
    def __init__(self, sock):
        self.sock = sock
        self.wlock = threading.Lock()
        self.alive = True

    def send_frame(self, raw_frame):
        if not self.alive:
            return False
        with self.wlock:
            try:
                self.sock.sendall(raw_frame)
                return True
            except Exception:
                self.alive = False
                return False


class TKDStateManager:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.data_file = os.path.join(data_dir, "suv_tkd_data.json")
        self.music_dir = os.path.join(data_dir, "music")
        self.custom_logo_path = os.path.join(data_dir, "custom_logo.png")
        os.makedirs(self.music_dir, exist_ok=True)
        self.lock = threading.RLock()
        self.sse_subscribers = set()
        self.ws_clients = set()
        self.pending_votes = []
        self.undo_stack = []
        self.device_to_judge = {}
        self.last_phone_hit = {"ip": None, "path": None, "ts": None, "count": 0}
        self.state = default_state()
        self._save_event = threading.Event()
        self._load()
        self._init_poomsae_judges("recognized")
        self._init_poomsae_judges("freestyle")
        self.running = True
        threading.Thread(target=self._timer_loop, daemon=True).start()
        threading.Thread(target=self._saver_loop, daemon=True).start()

    def _load(self):
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                for k in ("brand", "audio"):
                    if k in saved and isinstance(saved[k], dict):
                        self.state[k].update(saved[k])
                if "kyorugi" in saved:
                    for sub in ("settings", "match", "queue", "history"):
                        if sub in saved["kyorugi"]:
                            if isinstance(self.state["kyorugi"][sub], dict):
                                self.state["kyorugi"][sub].update(saved["kyorugi"][sub])
                            else:
                                self.state["kyorugi"][sub] = saved["kyorugi"][sub]
                    ks = self.state["kyorugi"]["settings"]
                    kl = self.state["kyorugi"]["live"]
                    kl["timeLeft"] = int(ks["roundDuration"])
                    kl["restLeft"] = int(ks["restDuration"])
                    kl["kyeshiLeft"] = int(ks["kyeshiDuration"])
                    kl["blueIvr"] = int(ks["ivrQuota"])
                    kl["redIvr"] = int(ks["ivrQuota"])
                for m in ("recognized", "freestyle"):
                    if m in saved:
                        if "settings" in saved[m]:
                            self.state[m]["settings"].update(saved[m]["settings"])
                        if "rankings" in saved[m]:
                            self.state[m]["rankings"] = saved[m]["rankings"]
                        if m == "recognized":
                            if "queue" in saved[m]:
                                self.state[m]["queue"] = saved[m]["queue"]
                            if "previousStack" in saved[m]:
                                self.state[m]["previousStack"] = saved[m]["previousStack"]
                # Sync recognized initial timers
                rs = self.state["recognized"]["settings"]
                rc = self.state["recognized"]["current"]
                rc["timeLeft"] = int(rs["roundDuration"])
                rc["restLeft"] = int(rs["restDuration"])
            except Exception as e:
                print("Load state warning:", e)

    def _save(self):
        # Async trigger — NEVER blocks live scoring!
        self._save_event.set()

    def _saver_loop(self):
        while self.running:
            self._save_event.wait(timeout=2.0)
            if not self._save_event.is_set():
                continue
            self._save_event.clear()
            try:
                with self.lock:
                    payload = {
                        "brand": copy.deepcopy(self.state["brand"]),
                        "audio": {
                            "volume": self.state["audio"]["volume"],
                            "buzzerStyle": self.state["audio"]["buzzerStyle"],
                            "muted": self.state["audio"]["muted"]
                        },
                        "kyorugi": {
                            "settings": copy.deepcopy(self.state["kyorugi"]["settings"]),
                            "match": copy.deepcopy(self.state["kyorugi"]["match"]),
                            "queue": copy.deepcopy(self.state["kyorugi"]["queue"]),
                            "history": copy.deepcopy(self.state["kyorugi"]["history"][:250])
                        },
                        "recognized": {
                            "settings": copy.deepcopy(self.state["recognized"]["settings"]),
                            "queue": copy.deepcopy(self.state["recognized"]["queue"][:200]),
                            "previousStack": copy.deepcopy(self.state["recognized"]["previousStack"][-60:]),
                            "rankings": copy.deepcopy(self.state["recognized"]["rankings"][:250])
                        },
                        "freestyle": {
                            "settings": copy.deepcopy(self.state["freestyle"]["settings"]),
                            "rankings": copy.deepcopy(self.state["freestyle"]["rankings"][:250])
                        }
                    }
                tmp = self.data_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2)
                os.replace(tmp, self.data_file)
            except Exception as e:
                print("Async save warning:", e)

    def _push_undo(self):
        snap = copy.deepcopy(self.state["kyorugi"]["live"])
        snap.pop("recentVotes", None)
        snap.pop("canUndo", None)
        self.undo_stack.append(snap)
        if len(self.undo_stack) > 35:
            self.undo_stack.pop(0)
        self.state["kyorugi"]["live"]["canUndo"] = True

    def _emit_sound(self, sound_name):
        self.state["audio"]["lastEvent"] = sound_name
        self.state["audio"]["eventSeq"] += 1

    def _broadcast(self):
        now = time.time()
        self.state["judgesOnline"] = {
            k: v for k, v in self.state["judgesOnline"].items()
            if now - v.get("lastSeen", 0) < 15.0
        }
        new_slots = {}
        for jid, info in self.state["judgeSlots"].items():
            age = now - info.get("lastSeen", 0)
            if age < 180.0:
                info["online"] = age < 15.0
                new_slots[jid] = info
            else:
                dev = info.get("deviceId")
                if dev and self.device_to_judge.get(dev) == jid:
                    self.device_to_judge.pop(dev, None)
        self.state["judgeSlots"] = new_slots
        self.state["kyorugi"]["live"]["recentVotes"] = [
            v for v in self.state["kyorugi"]["live"]["recentVotes"]
            if now - v.get("ts", 0) < 1.4
        ]
        self.state["kyorugi"]["live"]["canUndo"] = len(self.undo_stack) > 0
        data_str = json.dumps(self.state, separators=(",", ":"))
        ws_frame = ws_encode_frame(data_str.encode("utf-8"), 0x1)

        # Ultra-fast WebSocket fan-out
        dead_ws = []
        for client in list(self.ws_clients):
            if not client.send_frame(ws_frame):
                dead_ws.append(client)
        for c in dead_ws:
            self.ws_clients.discard(c)

        # SSE fallback fan-out
        dead_sse = []
        for q in list(self.sse_subscribers):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except Exception:
                        pass
                q.put_nowait(data_str)
            except Exception:
                dead_sse.append(q)
        for q in dead_sse:
            self.sse_subscribers.discard(q)

    def add_ws_client(self, sock):
        client = WSClient(sock)
        with self.lock:
            self.ws_clients.add(client)
            init_str = json.dumps(self.state, separators=(",", ":"))
        client.send_frame(ws_encode_frame(init_str.encode("utf-8"), 0x1))
        return client

    def remove_ws_client(self, client):
        client.alive = False
        with self.lock:
            self.ws_clients.discard(client)

    def subscribe_sse(self):
        q = queue.Queue(maxsize=20)
        with self.lock:
            self.sse_subscribers.add(q)
            q.put_nowait(json.dumps(self.state, separators=(",", ":")))
        return q

    def unsubscribe_sse(self, q):
        with self.lock:
            self.sse_subscribers.discard(q)

    def _init_poomsae_judges(self, mode):
        count = int(self.state[mode]["settings"]["judgeCount"])
        judges = {}
        for i in range(1, count + 1):
            jid = f"J{i}"
            if mode == "recognized":
                max_a = float(self.state["recognized"]["settings"].get("maxAccuracy", 4.0))
                judges[jid] = {"acc": max_a, "sp": 1.5, "rt": 1.5, "ee": 1.5, "submitted": False}
            else:
                judges[jid] = {
                    "t1": 0.7, "t2": 0.7, "t3": 0.7, "t4": 0.7, "t5": 0.7, "t6": 0.7,
                    "p1": 0.7, "p2": 0.7, "p3": 0.7, "p4": 0.7,
                    "submitted": False
                }
        self.state[mode]["current"]["judges"] = judges
        self._recalc_poomsae(mode)

    def _format_clock(self, secs):
        secs = max(0, int(secs))
        return f"{secs // 60:02d}:{secs % 60:02d}"

    def _log_hit(self, text, side="neutral"):
        live = self.state["kyorugi"]["live"]
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "round": live["round"],
            "time": self._format_clock(live["timeLeft"]),
            "text": text,
            "side": side
        }
        live["hitLog"].insert(0, entry)
        if len(live["hitLog"]) > 150:
            live["hitLog"] = live["hitLog"][:150]

    def _record_hit_stat(self, side, pts):
        kl = self.state["kyorugi"]["live"]
        hmap = kl["blueHits"] if side == "blue" else kl["redHits"]
        if pts == 1:
            hmap["p1"] += 1
        elif pts == 2:
            hmap["p2"] += 1
        elif pts == 3:
            hmap["p3"] += 1
        elif pts == 4:
            hmap["p4"] += 1
        elif pts >= 5:
            hmap["p6"] += 1

    def _timer_loop(self):
        while self.running:
            time.sleep(1.0)
            with self.lock:
                changed = False

                # --- KYORUGI TIMER ---
                kl = self.state["kyorugi"]["live"]
                ks = self.state["kyorugi"]["settings"]
                if kl["phase"] == "precountdown":
                    kl["preCountLeft"] -= 1
                    changed = True
                    if kl["preCountLeft"] > 0:
                        self._emit_sound("beep")
                    else:
                        kl["phase"] = "running"
                        self._emit_sound("gong")
                        self._log_hit(f"Round {kl['round']} STARTED (Shijak)")
                elif kl["phase"] == "running":
                    if kl["timeLeft"] > 0:
                        kl["timeLeft"] -= 1
                        changed = True
                        if kl["timeLeft"] == 10:
                            self._emit_sound("warn10")
                        elif kl["timeLeft"] == 0:
                            self._handle_kyorugi_round_end()
                elif kl["phase"] == "rest":
                    if kl["restLeft"] > 0:
                        kl["restLeft"] -= 1
                        changed = True
                        if kl["restLeft"] == 10:
                            self._emit_sound("warn10")
                        elif kl["restLeft"] == 0:
                            kl["phase"] = "idle"
                            self._emit_sound("gong")
                            self._log_hit(f"Rest Over — Ready for Round {kl['round']}")
                elif kl["phase"] == "kyeshi":
                    if kl["kyeshiLeft"] > 0:
                        kl["kyeshiLeft"] -= 1
                        changed = True
                        if kl["kyeshiLeft"] == 10:
                            self._emit_sound("warn10")
                        elif kl["kyeshiLeft"] == 0:
                            kl["phase"] = "paused"
                            self._emit_sound("buzzer")
                            self._log_hit("Kye-shi (Medical Timeout) ended")

                if kl["knockdownActive"]:
                    kl["knockdownCount"] += 1
                    changed = True
                    self._emit_sound("beep")
                    if kl["knockdownCount"] >= 10:
                        kl["knockdownActive"] = False
                        self._emit_sound("buzzer")
                        self._log_hit("Knockdown 10-Count Reached (KO Ready)")

                # --- RECOGNIZED POOMSAE REVERSE COUNTDOWN TIMER (2 ROUNDS) ---
                rc = self.state["recognized"]["current"]
                rs = self.state["recognized"]["settings"]
                if rc["phase"] == "precountdown":
                    rc["preCountLeft"] -= 1
                    changed = True
                    if rc["preCountLeft"] > 0:
                        self._emit_sound("beep")
                    else:
                        rc["phase"] = "running"
                        self._emit_sound("gong")
                elif rc["phase"] == "running":
                    if rc["timeLeft"] > 0:
                        rc["timeLeft"] -= 1
                        changed = True
                        if rc["timeLeft"] == 10:
                            self._emit_sound("warn10")
                        elif rc["timeLeft"] == 0:
                            rc["phase"] = "paused"
                            if rs.get("autoBuzzer", True):
                                self._emit_sound("buzzer")
                elif rc["phase"] == "rest":
                    if rc["restLeft"] > 0:
                        rc["restLeft"] -= 1
                        changed = True
                        if rc["restLeft"] == 5:
                            self._emit_sound("warn10")
                        elif rc["restLeft"] == 0:
                            rc["phase"] = "idle"
                            self._emit_sound("gong")

                # --- FREESTYLE POOMSAE TIMER ---
                fc = self.state["freestyle"]["current"]
                fs = self.state["freestyle"]["settings"]
                if fc["phase"] == "precountdown":
                    fc["preCountLeft"] -= 1
                    changed = True
                    if fc["preCountLeft"] > 0:
                        self._emit_sound("beep")
                    else:
                        fc["phase"] = "running"
                        fc["timerRunning"] = True
                        self._emit_sound("gong")
                elif fc["timerRunning"]:
                    changed = True
                    if fs.get("timerDirection", "up") == "reverse":
                        if fc["timer"] > 0:
                            fc["timer"] -= 1
                            if fc["timer"] == 10:
                                self._emit_sound("warn10")
                            elif fc["timer"] == 0:
                                fc["timerRunning"] = False
                                fc["phase"] = "paused"
                                self._emit_sound("buzzer")
                    else:
                        fc["timer"] += 1
                        if fc["timer"] in (int(fs["timeMin"]), int(fs["timeMax"])):
                            self._emit_sound("beep")

                # --- ARENA SCHEDULE / BREAK COUNTDOWN (Match in 5 min, Lunch Break, etc.) ---
                sch = self.state.get("schedule")
                if sch and sch.get("active") and not sch.get("paused"):
                    if sch["timeLeft"] > 0:
                        sch["timeLeft"] -= 1
                        changed = True
                        if sch["timeLeft"] in (60, 10):
                            self._emit_sound("warn10")
                        elif sch["timeLeft"] == 0:
                            sch["paused"] = True
                            self._emit_sound("buzzer")

                if changed:
                    self._broadcast()

    def _finish_round_bestof3(self, winner_side, method):
        kl = self.state["kyorugi"]["live"]
        ks = self.state["kyorugi"]["settings"]
        km = self.state["kyorugi"]["match"]
        kl["roundResults"].append({
            "round": kl["round"],
            "blue": kl["blueScore"],
            "red": kl["redScore"],
            "blueGj": kl["blueGamjeom"],
            "redGj": kl["redGamjeom"],
            "winner": winner_side,
            "method": method
        })
        if winner_side == "blue":
            kl["blueRoundsWon"] += 1
        elif winner_side == "red":
            kl["redRoundsWon"] += 1

        self._emit_sound("buzzer")
        wname = km["blueName"] if winner_side == "blue" else km["redName"]
        self._log_hit(f"Round {kl['round']} Winner: {wname} ({method})", winner_side)

        rounds_needed = (int(ks["roundsTotal"]) // 2) + 1
        if ks["autoDeclareWinner"] and (kl["blueRoundsWon"] >= rounds_needed or kl["redRoundsWon"] >= rounds_needed):
            self._declare_kyorugi_winner(winner_side, method)
        elif kl["round"] >= int(ks["roundsTotal"]):
            if kl["blueRoundsWon"] > kl["redRoundsWon"]:
                self._declare_kyorugi_winner("blue", "PTF")
            elif kl["redRoundsWon"] > kl["blueRoundsWon"]:
                self._declare_kyorugi_winner("red", "PTF")
            else:
                kl["phase"] = "round_end"
                self._log_hit("Rounds tied — Select Superiority (SUP) or click OK END")
        else:
            kl["round"] += 1
            kl["blueScore"] = 0
            kl["redScore"] = 0
            kl["blueGamjeom"] = 0
            kl["redGamjeom"] = 0
            kl["blueTechPoints"] = 0
            kl["redTechPoints"] = 0
            kl["timeLeft"] = int(ks["roundDuration"])
            kl["restLeft"] = int(ks["restDuration"])
            kl["phase"] = "rest"

    def _handle_kyorugi_round_end(self):
        kl = self.state["kyorugi"]["live"]
        ks = self.state["kyorugi"]["settings"]
        if kl["round"] > int(ks["roundsTotal"]):
            self._emit_sound("buzzer")
            if kl["blueScore"] != kl["redScore"]:
                self._declare_kyorugi_winner("blue" if kl["blueScore"] > kl["redScore"] else "red", "GDP")
            else:
                kl["phase"] = "round_end"
                self._log_hit("Golden Point Tied — Select Superiority (SUP)")
            return

        if ks["ruleSystem"] == "bestof3":
            if kl["blueScore"] > kl["redScore"]:
                self._finish_round_bestof3("blue", "PTF")
            elif kl["redScore"] > kl["blueScore"]:
                self._finish_round_bestof3("red", "PTF")
            else:
                if kl["blueTechPoints"] > kl["redTechPoints"]:
                    self._finish_round_bestof3("blue", "SUP")
                elif kl["redTechPoints"] > kl["blueTechPoints"]:
                    self._finish_round_bestof3("red", "SUP")
                elif kl["blueGamjeom"] < kl["redGamjeom"]:
                    self._finish_round_bestof3("blue", "SUP")
                elif kl["redGamjeom"] < kl["blueGamjeom"]:
                    self._finish_round_bestof3("red", "SUP")
                else:
                    kl["phase"] = "round_end"
                    self._emit_sound("buzzer")
                    self._log_hit(f"Round {kl['round']} TIED ({kl['blueScore']}-{kl['redScore']}) — Pick Round Winner (SUP)")
        else:
            kl["roundResults"].append({
                "round": kl["round"],
                "blue": kl["blueScore"],
                "red": kl["redScore"],
                "blueGj": kl["blueGamjeom"],
                "redGj": kl["redGamjeom"],
                "winner": "blue" if kl["blueScore"] > kl["redScore"] else ("red" if kl["redScore"] > kl["blueScore"] else "tie"),
                "method": "PTF"
            })
            self._emit_sound("buzzer")
            if kl["round"] < int(ks["roundsTotal"]):
                kl["round"] += 1
                kl["timeLeft"] = int(ks["roundDuration"])
                kl["restLeft"] = int(ks["restDuration"])
                kl["phase"] = "rest"
            else:
                if ks["autoDeclareWinner"] and kl["blueScore"] != kl["redScore"]:
                    self._declare_kyorugi_winner("blue" if kl["blueScore"] > kl["redScore"] else "red", "PTF")
                else:
                    kl["phase"] = "round_end"
                    self._log_hit("Match Tied — Start Golden Point (GDP) or Declare SUP")

    def _check_kyorugi_auto_rules(self):
        kl = self.state["kyorugi"]["live"]
        ks = self.state["kyorugi"]["settings"]
        if kl["phase"] == "finished" or kl["winner"] is not None:
            return
        if not ks["autoDeclareWinner"]:
            return

        if kl["round"] > int(ks["roundsTotal"]):
            gp_pts = int(ks.get("goldenPointWinPts", 2))
            if kl["blueScore"] >= gp_pts or kl["redGamjeom"] >= 2:
                self._declare_kyorugi_winner("blue", "GDP")
                return
            if kl["redScore"] >= gp_pts or kl["blueGamjeom"] >= 2:
                self._declare_kyorugi_winner("red", "GDP")
                return
            return

        gj_limit = int(ks["gamjeomLimit"])
        ptg_limit = int(ks["ptgLimit"])

        if gj_limit > 0:
            if kl["blueGamjeom"] >= gj_limit:
                if ks["ruleSystem"] == "bestof3":
                    self._finish_round_bestof3("red", "PUN")
                else:
                    self._declare_kyorugi_winner("red", "PUN")
                return
            if kl["redGamjeom"] >= gj_limit:
                if ks["ruleSystem"] == "bestof3":
                    self._finish_round_bestof3("blue", "PUN")
                else:
                    self._declare_kyorugi_winner("blue", "PUN")
                return

        if ptg_limit > 0:
            diff = kl["blueScore"] - kl["redScore"]
            if abs(diff) >= ptg_limit:
                if ks["ruleSystem"] == "bestof3":
                    self._finish_round_bestof3("blue" if diff > 0 else "red", "PTG")
                elif kl["round"] >= 2:
                    self._declare_kyorugi_winner("blue" if diff > 0 else "red", "PTG")

    def _declare_kyorugi_winner(self, side, method):
        kl = self.state["kyorugi"]["live"]
        km = self.state["kyorugi"]["match"]
        kl["phase"] = "finished"
        kl["knockdownActive"] = False
        name = km["blueName"] if side == "blue" else km["redName"]
        club = km["blueClub"] if side == "blue" else km["redClub"]
        method_name = WIN_METHODS.get(method, method)
        kl["winner"] = {
            "side": side,
            "name": name,
            "club": club,
            "method": method,
            "methodName": method_name,
            "blueScore": kl["blueScore"],
            "redScore": kl["redScore"],
            "blueRoundsWon": kl["blueRoundsWon"],
            "redRoundsWon": kl["redRoundsWon"],
            "showOverlay": True
        }
        self._emit_sound("victory")
        self._log_hit(f"OK END — WINNER: {name} ({side.upper()}) [{method}]", side)

        hist_item = {
            "id": str(uuid.uuid4())[:8],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "matchNumber": km["matchNumber"],
            "category": km["category"],
            "stage": km["stage"],
            "blueName": km["blueName"],
            "blueClub": km["blueClub"],
            "redName": km["redName"],
            "redClub": km["redClub"],
            "winnerSide": side,
            "winnerName": name,
            "winnerClub": club,
            "method": method,
            "methodName": method_name,
            "blueScore": kl["blueScore"],
            "redScore": kl["redScore"],
            "blueRoundsWon": kl["blueRoundsWon"],
            "redRoundsWon": kl["redRoundsWon"],
            "roundResults": copy.deepcopy(kl["roundResults"]),
            "hitLog": copy.deepcopy(kl["hitLog"][:60])
        }
        self.state["kyorugi"]["history"].insert(0, hist_item)
        self._save()

    def _recalc_poomsae(self, mode):
        cur = self.state[mode]["current"]
        sett = self.state[mode]["settings"]
        judges = cur["judges"]
        drop = bool(sett["dropHighLow"]) and int(sett["judgeCount"]) >= 5

        def avg_with_drop(pairs):
            if not pairs:
                return 0.0, []
            vals = sorted(pairs, key=lambda x: x[1])
            dropped = []
            if drop and len(vals) >= 5:
                dropped = [vals[0][0], vals[-1][0]]
                used = [v[1] for v in vals[1:-1]]
            else:
                used = [v[1] for v in vals]
            return round(sum(used) / len(used), 3), dropped

        if mode == "recognized":
            max_a = float(sett.get("maxAccuracy", 4.0))
            max_p = float(sett.get("maxPresentation", 6.0))
            acc_list, pres_list = [], []
            for jid, j in sorted(judges.items()):
                acc = round(max(0.0, min(max_a, float(j.get("acc", max_a)))), 2)
                pres = round(max(0.0, min(max_p, float(j.get("sp", 1.5)) + float(j.get("rt", 1.5)) + float(j.get("ee", 1.5)))), 2)
                acc_list.append((jid, acc))
                pres_list.append((jid, pres))
            f_acc, d_acc = avg_with_drop(acc_list)
            f_pres, d_pres = avg_with_drop(pres_list)
            ded = round(float(cur.get("deductions", 0.0)), 2)
            # All-judges raw average (without dropping Hi/Lo) for WT Art. 15 2nd tie-breaker
            if acc_list:
                raw_acc = sum(v[1] for v in acc_list) / len(acc_list)
                raw_pres = sum(v[1] for v in pres_list) / len(pres_list)
                raw_tot = round(max(0.0, raw_acc + raw_pres - ded), 3)
            else:
                raw_tot = 0.0

            cur["finalAccuracy"] = f_acc
            cur["finalPresentation"] = f_pres
            cur["droppedAcc"] = d_acc
            cur["droppedPres"] = d_pres
            cur["finalTotal"] = round(max(0.0, f_acc + f_pres - ded), 3)
            cur["rawTotal"] = raw_tot

            # WT Rule: R1 shows only R1; R2 shows R2 + 2-round avg; R3 shows R3 + 3-round avg
            cur_r = int(cur.get("round", 1))
            r1 = cur.get("round1Result")
            r2 = cur.get("round2Result")
            r3 = cur.get("round3Result")
            if cur_r >= 2:
                parts = []
                if r1:
                    parts.append((r1["total"], r1["pres"], r1.get("rawTotal", r1["total"])))
                if cur_r == 2:
                    if r2:
                        parts.append((r2["total"], r2["pres"], r2.get("rawTotal", r2["total"])))
                    else:
                        parts.append((cur["finalTotal"], cur["finalPresentation"], raw_tot))
                else:
                    if r2:
                        parts.append((r2["total"], r2["pres"], r2.get("rawTotal", r2["total"])))
                    if r3:
                        parts.append((r3["total"], r3["pres"], r3.get("rawTotal", r3["total"])))
                    else:
                        parts.append((cur["finalTotal"], cur["finalPresentation"], raw_tot))
                if len(parts) >= 2:
                    n = float(len(parts))
                    cur["combinedAvg"] = round(sum(p[0] for p in parts) / n, 3)
                    cur["combinedPresAvg"] = round(sum(p[1] for p in parts) / n, 3)
                    cur["combinedRawAvg"] = round(sum(p[2] for p in parts) / n, 3)
                else:
                    cur["combinedAvg"] = None
                    cur["combinedPresAvg"] = None
                    cur["combinedRawAvg"] = None
            else:
                cur["combinedAvg"] = None
                cur["combinedPresAvg"] = None
                cur["combinedRawAvg"] = None
        else:
            tech_list, pres_list = [], []
            for jid, j in sorted(judges.items()):
                tech = round(sum(float(j.get(f"t{i}", 0.7)) for i in range(1, 7)), 2)
                pres = round(sum(float(j.get(f"p{i}", 0.7)) for i in range(1, 5)), 2)
                tech_list.append((jid, tech))
                pres_list.append((jid, pres))
            f_tech, d_tech = avg_with_drop(tech_list)
            f_pres, d_pres = avg_with_drop(pres_list)
            ded = round(float(cur.get("deductions", 0.0)), 2)
            cur["finalTech"] = f_tech
            cur["finalPres"] = f_pres
            cur["droppedTech"] = d_tech
            cur["droppedPres"] = d_pres
            cur["finalTotal"] = round(max(0.0, f_tech + f_pres - ded), 3)

    def _save_recognized_to_rankings(self):
        cur = self.state["recognized"]["current"]
        sett = self.state["recognized"]["settings"]
        self._recalc_poomsae("recognized")
        r_total_cfg = int(sett.get("roundsTotal", 2))
        cur_r = int(cur.get("round", 1))
        live_snap = {
            "poomsae": cur["poomsae"],
            "acc": cur["finalAccuracy"],
            "pres": cur["finalPresentation"],
            "ded": cur["deductions"],
            "total": cur["finalTotal"],
            "rawTotal": cur.get("rawTotal", cur["finalTotal"])
        }
        r1 = cur.get("round1Result") or (live_snap if cur_r == 1 else None)
        r2 = cur.get("round2Result") or (live_snap if cur_r == 2 else None)
        r3 = cur.get("round3Result") or (live_snap if cur_r == 3 else None)
        if r_total_cfg == 1:
            used_rounds = [r1] if r1 else [live_snap]
        elif r_total_cfg == 2:
            used_rounds = [x for x in (r1, r2) if x]
        else:
            used_rounds = [x for x in (r1, r2, r3) if x]
        if not used_rounds:
            used_rounds = [live_snap]

        n = float(len(used_rounds))
        tot = round(sum(x["total"] for x in used_rounds) / n, 3)
        pres_avg = round(sum(x["pres"] for x in used_rounds) / n, 3)
        acc_avg = round(sum(x["acc"] for x in used_rounds) / n, 3)
        raw_avg = round(sum(x.get("rawTotal", x["total"]) for x in used_rounds) / n, 3)
        poomsae_label = " / ".join(x["poomsae"] for x in used_rounds)
        r1_tot = r1["total"] if r1 else None
        r2_tot = r2["total"] if (r_total_cfg >= 2 and r2) else None
        r3_tot = r3["total"] if (r_total_cfg >= 3 and r3) else None

        entry = {
            "id": str(uuid.uuid4())[:8],
            "name": cur["athleteName"],
            "club": cur["club"],
            "ageCategory": cur.get("ageCategory", ""),
            "category": cur["category"],
            "poomsae": poomsae_label,
            "r1": r1_tot,
            "r2": r2_tot,
            "r3": r3_tot,
            "acc": acc_avg,
            "pres": pres_avg,
            "rawTotal": raw_avg,
            "ded": cur["deductions"],
            "total": tot,
            "ts": time.strftime("%H:%M:%S")
        }
        if sett["matchFormat"] == "h2h":
            h2h = self.state["recognized"]["h2h"]
            side = cur.get("side", "blue")
            h2h[f"{side}Name"] = cur["athleteName"]
            h2h[f"{side}Club"] = cur["club"]
            h2h[f"{side}Score1"] = r1_tot
            h2h[f"{side}Score2"] = r2_tot
            h2h[f"{side}Score3"] = r3_tot
            h2h[f"{side}PresAvg"] = pres_avg
            h2h[f"{side}Avg"] = tot

        self.state["recognized"]["rankings"].append(entry)
        # WT Official 3-Tier Tie-Breaker: 1) Final Avg, 2) Presentation Avg, 3) All-Judges Raw Avg
        self.state["recognized"]["rankings"].sort(
            key=lambda x: (x["total"], x["pres"], x.get("rawTotal", x["total"])),
            reverse=True
        )
        cur["revealed"] = True
        self._save()

    def handle_action(self, payload):
        with self.lock:
            action = payload.get("action", "")
            kl = self.state["kyorugi"]["live"]
            ks = self.state["kyorugi"]["settings"]
            km = self.state["kyorugi"]["match"]

            if action == "set_mode":
                m = payload.get("mode", "kyorugi")
                if m in ("kyorugi", "recognized", "freestyle"):
                    self.state["mode"] = m

            elif action == "update_brand":
                for k in ("appName", "tournament", "mat"):
                    if k in payload:
                        val = str(payload[k]).strip()
                        if k == "mat" and not val:
                            val = "COURT 1"
                        self.state["brand"][k] = val
                self._save()

            elif action == "update_audio":
                if "volume" in payload:
                    self.state["audio"]["volume"] = float(payload["volume"])
                if "buzzerStyle" in payload:
                    self.state["audio"]["buzzerStyle"] = str(payload["buzzerStyle"])
                if "muted" in payload:
                    self.state["audio"]["muted"] = bool(payload["muted"])
                if payload.get("test"):
                    self._emit_sound("buzzer")
                self._save()

            # ---- KYORUGI ACTIONS ----
            elif action == "kyorugi_undo":
                if self.undo_stack:
                    prev = self.undo_stack.pop()
                    prev["recentVotes"] = []
                    self.state["kyorugi"]["live"] = prev
                    self._emit_sound("beep")

            elif action == "kyorugi_settings":
                for k, v in payload.get("settings", {}).items():
                    if k in ks:
                        ks[k] = v
                if kl["phase"] == "idle":
                    kl["timeLeft"] = int(ks["roundDuration"])
                    kl["restLeft"] = int(ks["restDuration"])
                    kl["kyeshiLeft"] = int(ks["kyeshiDuration"])
                    kl["blueIvr"] = int(ks["ivrQuota"])
                    kl["redIvr"] = int(ks["ivrQuota"])
                self._save()

            elif action == "kyorugi_setup":
                for k, v in payload.get("match", {}).items():
                    if k in km:
                        km[k] = v
                self._save()

            elif action == "kyorugi_flip":
                km["flipped"] = not km["flipped"]
                self._save()

            elif action == "kyorugi_start":
                if kl["phase"] == "finished":
                    return {"ok": False, "error": "Match finished. Click NEXT MATCH or UNDO WINNER."}
                if kl["phase"] in ("idle", "rest"):
                    pre = int(ks["preCountdown"])
                    if pre > 0:
                        kl["phase"] = "precountdown"
                        kl["preCountLeft"] = pre
                        self._emit_sound("beep")
                    else:
                        kl["phase"] = "running"
                        self._emit_sound("gong")
                        self._log_hit(f"Round {kl['round']} STARTED")
                elif kl["phase"] in ("paused", "kyeshi", "ivr", "round_end"):
                    kl["phase"] = "running"
                    kl["ivrRequest"] = None
                    self._emit_sound("gong")
                    self._log_hit("Match Resumed (Kye-sok)")

            elif action == "kyorugi_pause":
                if kl["phase"] in ("running", "precountdown", "rest", "kyeshi"):
                    kl["phase"] = "paused"
                    self._emit_sound("beep")
                    self._log_hit("Clock Paused (Kal-yeo)")

            elif action == "kyorugi_adjust_time":
                delta = int(payload.get("delta", 0))
                if kl["phase"] == "rest":
                    kl["restLeft"] = max(0, kl["restLeft"] + delta)
                elif kl["phase"] == "kyeshi":
                    kl["kyeshiLeft"] = max(0, kl["kyeshiLeft"] + delta)
                else:
                    kl["timeLeft"] = max(0, kl["timeLeft"] + delta)

            elif action == "kyorugi_set_time":
                secs = max(0, int(payload.get("seconds", 120)))
                if kl["phase"] == "rest":
                    kl["restLeft"] = secs
                elif kl["phase"] == "kyeshi":
                    kl["kyeshiLeft"] = secs
                else:
                    kl["timeLeft"] = secs

            elif action == "kyorugi_direct_edit":
                self._push_undo()
                for field in ("blueScore", "redScore", "blueGamjeom", "redGamjeom", "blueRoundsWon", "redRoundsWon", "round"):
                    if field in payload:
                        kl[field] = max(0, int(payload[field]))
                self._log_hit("Manual Jury Desk Edit Applied")

            elif action == "kyorugi_kyeshi":
                kl["phase"] = "kyeshi"
                kl["kyeshiLeft"] = int(ks["kyeshiDuration"])
                self._emit_sound("warn10")
                self._log_hit("Kye-shi (Medical Timeout) started")

            elif action == "kyorugi_knockdown":
                if kl["knockdownActive"]:
                    kl["knockdownActive"] = False
                    self._log_hit(f"Knockdown count stopped at {kl['knockdownCount']}")
                else:
                    kl["knockdownActive"] = True
                    kl["knockdownCount"] = 0
                    if kl["phase"] == "running":
                        kl["phase"] = "paused"
                    self._emit_sound("beep")
                    self._log_hit("Knockdown 10-Count started")

            elif action == "kyorugi_point":
                self._push_undo()
                side = payload.get("side")
                pts = int(payload.get("points", 1))
                source = payload.get("source", "Jury Desk")
                if side == "blue":
                    kl["blueScore"] = max(0, kl["blueScore"] + pts)
                    if pts >= 4:
                        kl["blueTechPoints"] += pts
                    if pts > 0:
                        self._record_hit_stat("blue", pts)
                elif side == "red":
                    kl["redScore"] = max(0, kl["redScore"] + pts)
                    if pts >= 4:
                        kl["redTechPoints"] += pts
                    if pts > 0:
                        self._record_hit_stat("red", pts)
                self._emit_sound("point")
                sign = "+" if pts > 0 else ""
                self._log_hit(f"{side.upper()} {sign}{pts} PT ({source})", side)
                self._check_kyorugi_auto_rules()

            elif action == "kyorugi_gamjeom":
                self._push_undo()
                side = payload.get("side")
                delta = int(payload.get("delta", 1))
                if side == "blue":
                    new_val = max(0, kl["blueGamjeom"] + delta)
                    diff = new_val - kl["blueGamjeom"]
                    kl["blueGamjeom"] = new_val
                    kl["redScore"] = max(0, kl["redScore"] + diff)
                    self._log_hit(f"BLUE Gam-jeom {'+1 (RED +1 PT)' if diff > 0 else '-1'}", "blue")
                elif side == "red":
                    new_val = max(0, kl["redGamjeom"] + delta)
                    diff = new_val - kl["redGamjeom"]
                    kl["redGamjeom"] = new_val
                    kl["blueScore"] = max(0, kl["blueScore"] + diff)
                    self._log_hit(f"RED Gam-jeom {'+1 (BLUE +1 PT)' if diff > 0 else '-1'}", "red")
                self._emit_sound("gamjeom")
                self._check_kyorugi_auto_rules()

            elif action == "kyorugi_ivr_adjust":
                side = payload.get("side")
                delta = int(payload.get("delta", 1))
                k = "blueIvr" if side == "blue" else "redIvr"
                kl[k] = max(0, min(5, kl[k] + delta))

            elif action == "kyorugi_ivr_request":
                side = payload.get("side")
                reason = payload.get("reason", "Head Kick / Technical Review")
                quota_key = "blueIvr" if side == "blue" else "redIvr"
                if kl[quota_key] > 0:
                    kl["phase"] = "ivr"
                    kl["ivrRequest"] = {"side": side, "reason": reason}
                    self._emit_sound("ivr")
                    self._log_hit(f"IVR REQUESTED by {side.upper()}: {reason}", side)
                else:
                    return {"ok": False, "error": f"{side.upper()} has 0 IVR cards remaining."}

            elif action == "kyorugi_ivr_resolve":
                accepted = bool(payload.get("accepted", True))
                req = kl.get("ivrRequest")
                if req:
                    side = req["side"]
                    if not accepted:
                        quota_key = "blueIvr" if side == "blue" else "redIvr"
                        kl[quota_key] = max(0, kl[quota_key] - 1)
                    self._log_hit(
                        f"IVR {'ACCEPTED (Card Retained)' if accepted else 'REJECTED (Card Lost)'} for {side.upper()}",
                        side
                    )
                    kl["ivrRequest"] = None
                    kl["phase"] = "paused"
                    self._emit_sound("beep")

            elif action == "kyorugi_ok_end":
                # OFFICIAL OK / END HANDLER (End Current Round, End Match, or Confirm & Next)
                end_type = payload.get("endType", "round")  # round | match | next
                if end_type == "round":
                    self._push_undo()
                    kl["timeLeft"] = 0
                    self._handle_kyorugi_round_end()
                elif end_type == "match":
                    self._push_undo()
                    side = payload.get("side")
                    method = payload.get("method", "PTF")
                    if not side:
                        if kl["blueRoundsWon"] != kl["redRoundsWon"]:
                            side = "blue" if kl["blueRoundsWon"] > kl["redRoundsWon"] else "red"
                        elif kl["blueScore"] != kl["redScore"]:
                            side = "blue" if kl["blueScore"] > kl["redScore"] else "red"
                        elif kl["blueTechPoints"] != kl["redTechPoints"]:
                            side = "blue" if kl["blueTechPoints"] > kl["redTechPoints"] else "red"
                            method = "SUP"
                        else:
                            side = "blue" if kl["blueGamjeom"] <= kl["redGamjeom"] else "red"
                            method = "SUP"
                    self._declare_kyorugi_winner(side, method)
                elif end_type == "next":
                    if kl["winner"] is None and (kl["blueScore"] > 0 or kl["redScore"] > 0 or kl["blueRoundsWon"] > 0 or kl["redRoundsWon"] > 0):
                        side = "blue" if (kl["blueRoundsWon"], kl["blueScore"]) >= (kl["redRoundsWon"], kl["redScore"]) else "red"
                        self._declare_kyorugi_winner(side, "PTF")
                    self.handle_action({"action": "kyorugi_reset_match", "nextMatch": True})
                    return {"ok": True}

            elif action == "kyorugi_round_winner":
                self._push_undo()
                side = payload.get("side")
                method = payload.get("method", "SUP")
                self._finish_round_bestof3(side, method)

            elif action == "kyorugi_declare_winner":
                self._push_undo()
                side = payload.get("side")
                method = payload.get("method", "PTF")
                self._declare_kyorugi_winner(side, method)

            elif action == "kyorugi_undo_winner":
                kl["winner"] = None
                kl["phase"] = "paused"
                self._log_hit("Winner declaration undone by Jury Desk")

            elif action == "kyorugi_toggle_winner_overlay":
                if kl["winner"]:
                    kl["winner"]["showOverlay"] = not kl["winner"].get("showOverlay", True)

            elif action == "kyorugi_golden_point":
                self._push_undo()
                kl["winner"] = None
                kl["round"] = int(ks["roundsTotal"]) + 1
                kl["blueScore"] = 0
                kl["redScore"] = 0
                kl["blueGamjeom"] = 0
                kl["redGamjeom"] = 0
                kl["timeLeft"] = int(ks.get("goldenPointDuration", 60))
                kl["phase"] = "idle"
                self._log_hit("Golden Point Round (GDP) Prepared")

            elif action == "kyorugi_reset_round":
                self._push_undo()
                kl["phase"] = "idle"
                kl["timeLeft"] = int(ks["roundDuration"])
                kl["blueScore"] = 0
                kl["redScore"] = 0
                kl["blueGamjeom"] = 0
                kl["redGamjeom"] = 0
                kl["blueTechPoints"] = 0
                kl["redTechPoints"] = 0
                self._log_hit(f"Round {kl['round']} reset")

            elif action == "kyorugi_reset_match":
                inc = bool(payload.get("nextMatch", False))
                if inc:
                    if self.state["kyorugi"]["queue"]:
                        nxt = self.state["kyorugi"]["queue"].pop(0)
                        km.update(nxt)
                    else:
                        km["matchNumber"] = int(km["matchNumber"]) + 1
                self.undo_stack.clear()
                self.pending_votes.clear()
                kl.update({
                    "round": 1,
                    "phase": "idle",
                    "preCountLeft": 0,
                    "timeLeft": int(ks["roundDuration"]),
                    "restLeft": int(ks["restDuration"]),
                    "kyeshiLeft": int(ks["kyeshiDuration"]),
                    "knockdownActive": False,
                    "knockdownCount": 0,
                    "blueScore": 0,
                    "redScore": 0,
                    "blueGamjeom": 0,
                    "redGamjeom": 0,
                    "blueRoundsWon": 0,
                    "redRoundsWon": 0,
                    "blueTechPoints": 0,
                    "redTechPoints": 0,
                    "blueHits": {"p1": 0, "p2": 0, "p3": 0, "p4": 0, "p6": 0},
                    "redHits":  {"p1": 0, "p2": 0, "p3": 0, "p4": 0, "p6": 0},
                    "blueIvr": int(ks["ivrQuota"]),
                    "redIvr": int(ks["ivrQuota"]),
                    "ivrRequest": None,
                    "roundResults": [],
                    "winner": None,
                    "hitLog": [],
                    "recentVotes": [],
                    "canUndo": False
                })
                self._save()

            elif action == "kyorugi_queue_add":
                self.state["kyorugi"]["queue"].append(payload.get("item", {}))
                self._save()

            elif action == "kyorugi_queue_load":
                idx = int(payload.get("index", -1))
                if 0 <= idx < len(self.state["kyorugi"]["queue"]):
                    nxt = self.state["kyorugi"]["queue"].pop(idx)
                    km.update(nxt)
                    self.handle_action({"action": "kyorugi_reset_match", "nextMatch": False})
                    return {"ok": True}

            elif action == "kyorugi_queue_remove":
                idx = int(payload.get("index", -1))
                if 0 <= idx < len(self.state["kyorugi"]["queue"]):
                    self.state["kyorugi"]["queue"].pop(idx)
                    self._save()

            elif action == "kyorugi_history_delete":
                hid = payload.get("id")
                self.state["kyorugi"]["history"] = [
                    h for h in self.state["kyorugi"]["history"] if h.get("id") != hid
                ]
                self._save()

            elif action == "kyorugi_history_show_winner":
                hid = payload.get("id")
                for h in self.state["kyorugi"]["history"]:
                    if h.get("id") == hid:
                        kl["winner"] = {
                            "side": h["winnerSide"],
                            "name": h["winnerName"],
                            "club": h["winnerClub"],
                            "method": h["method"],
                            "methodName": h["methodName"],
                            "blueScore": h["blueScore"],
                            "redScore": h["redScore"],
                            "blueRoundsWon": h["blueRoundsWon"],
                            "redRoundsWon": h["redRoundsWon"],
                            "showOverlay": True
                        }
                        break

            # ---- POOMSAE ACTIONS (Recognized 2-Round Reverse Countdown & Freestyle) ----
            elif action == "poomsae_settings":
                pm = payload.get("mode", "recognized")
                if pm in ("recognized", "freestyle"):
                    old_jc = int(self.state[pm]["settings"]["judgeCount"])
                    for k, v in payload.get("settings", {}).items():
                        if k in self.state[pm]["settings"]:
                            self.state[pm]["settings"][k] = v
                    if pm == "recognized" and self.state["recognized"]["current"]["phase"] == "idle":
                        self.state["recognized"]["current"]["timeLeft"] = int(self.state["recognized"]["settings"]["roundDuration"])
                        self.state["recognized"]["current"]["restLeft"] = int(self.state["recognized"]["settings"]["restDuration"])
                    if pm == "freestyle" and not self.state["freestyle"]["current"]["timerRunning"]:
                        if self.state["freestyle"]["settings"].get("timerDirection") == "reverse":
                            self.state["freestyle"]["current"]["timer"] = int(self.state["freestyle"]["settings"]["timeMax"])
                        else:
                            self.state["freestyle"]["current"]["timer"] = 0
                    if int(self.state[pm]["settings"]["judgeCount"]) != old_jc:
                        self._init_poomsae_judges(pm)
                    else:
                        self._recalc_poomsae(pm)
                    self._save()

            elif action == "poomsae_setup":
                pm = payload.get("mode", "recognized")
                if pm in ("recognized", "freestyle"):
                    cur = self.state[pm]["current"]
                    for k, v in payload.get("current", {}).items():
                        if k in cur:
                            cur[k] = v
                    if pm == "recognized":
                        rr = int(cur["round"])
                        cur["poomsae"] = cur.get(f"poomsae{rr}", cur["poomsae1"])
                        if "h2h" in payload:
                            self.state["recognized"]["h2h"].update(payload["h2h"])

            elif action == "poomsae_timer":
                pm = payload.get("mode", "recognized")
                cmd = payload.get("cmd", "start")
                cur = self.state[pm]["current"]
                sett = self.state[pm]["settings"]
                if pm == "recognized":
                    if cmd == "start":
                        if cur["phase"] in ("idle", "rest"):
                            pre = int(sett.get("preCountdown", 3))
                            if pre > 0:
                                cur["phase"] = "precountdown"
                                cur["preCountLeft"] = pre
                                self._emit_sound("beep")
                            else:
                                cur["phase"] = "running"
                                self._emit_sound("gong")
                        elif cur["phase"] == "paused":
                            cur["phase"] = "running"
                            self._emit_sound("beep")
                    elif cmd == "stop":
                        if cur["phase"] in ("running", "precountdown", "rest"):
                            cur["phase"] = "paused"
                            self._emit_sound("beep")
                    elif cmd == "reset":
                        cur["phase"] = "idle"
                        cur["timeLeft"] = int(sett["roundDuration"])
                        cur["restLeft"] = int(sett["restDuration"])
                else:
                    if cmd == "start":
                        pre = int(sett.get("preCountdown", 0))
                        if cur["phase"] == "idle" and pre > 0:
                            cur["phase"] = "precountdown"
                            cur["preCountLeft"] = pre
                            self._emit_sound("beep")
                        else:
                            cur["phase"] = "running"
                            cur["timerRunning"] = True
                            self._emit_sound("beep")
                    elif cmd == "stop":
                        cur["timerRunning"] = False
                        cur["phase"] = "paused"
                        self._emit_sound("beep")
                    elif cmd == "reset":
                        cur["timerRunning"] = False
                        cur["phase"] = "idle"
                        cur["timer"] = int(sett["timeMax"]) if sett.get("timerDirection") == "reverse" else 0

            elif action == "poomsae_adjust_time":
                pm = payload.get("mode", "recognized")
                delta = int(payload.get("delta", 0))
                if pm == "recognized":
                    rc = self.state["recognized"]["current"]
                    if rc["phase"] == "rest":
                        rc["restLeft"] = max(0, rc["restLeft"] + delta)
                    else:
                        rc["timeLeft"] = max(0, rc["timeLeft"] + delta)
                else:
                    fc = self.state["freestyle"]["current"]
                    fc["timer"] = max(0, fc["timer"] + delta)

            elif action == "poomsae_switch_round":
                rc = self.state["recognized"]["current"]
                rs = self.state["recognized"]["settings"]
                r_tot = max(1, min(3, int(rs.get("roundsTotal", 2))))
                cur_r = int(rc["round"])
                target_r = max(1, min(r_tot, int(payload.get("round", 1))))
                if target_r > cur_r and rc.get(f"round{cur_r}Result") is None:
                    self._recalc_poomsae("recognized")
                    rc[f"round{cur_r}Result"] = {
                        "poomsae": rc.get(f"poomsae{cur_r}", rc["poomsae"]),
                        "acc": rc["finalAccuracy"],
                        "pres": rc["finalPresentation"],
                        "ded": rc["deductions"],
                        "total": rc["finalTotal"],
                        "rawTotal": rc.get("rawTotal", rc["finalTotal"])
                    }
                rc["round"] = target_r
                rc["poomsae"] = rc.get(f"poomsae{target_r}", rc["poomsae1"])
                rc["phase"] = "idle"
                rc["timeLeft"] = int(rs["roundDuration"])
                rc["restLeft"] = int(rs["restDuration"])
                rc["deductions"] = 0.0
                rc["revealed"] = False
                rc["resetSeq"] = int(rc.get("resetSeq", 1)) + 1
                self._init_poomsae_judges("recognized")

            elif action == "poomsae_reset_round":
                pm = payload.get("mode", "recognized")
                cur = self.state[pm]["current"]
                sett = self.state[pm]["settings"]
                cur["phase"] = "idle"
                cur["deductions"] = 0.0
                cur["revealed"] = False
                cur["resetSeq"] = int(cur.get("resetSeq", 1)) + 1
                if pm == "recognized":
                    rr = int(cur["round"])
                    cur[f"round{rr}Result"] = None
                    cur["timeLeft"] = int(sett["roundDuration"])
                    cur["restLeft"] = int(sett["restDuration"])
                else:
                    cur["timerRunning"] = False
                    cur["timer"] = int(sett["timeMax"]) if sett.get("timerDirection") == "reverse" else 0
                    cur["deductionLog"] = []
                self._init_poomsae_judges(pm)
                self._emit_sound("beep")

            elif action == "poomsae_prev_athlete":
                # GO BACK TO PREVIOUS ATHLETE IN RECOGNIZED POOMSAE (preserves current athlete at front of queue!)
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    stack = self.state["recognized"]["previousStack"]
                    if not stack:
                        return {"ok": False, "error": "No previous athlete in history."}
                    cur = self.state["recognized"]["current"]
                    # Put current athlete back at the front of queue so operator doesn't lose them
                    if (cur.get("athleteName") or "").strip():
                        self.state["recognized"]["queue"].insert(0, {
                            "id": str(uuid.uuid4())[:8],
                            "athleteName": cur.get("athleteName", "ATHLETE"),
                            "club": cur.get("club", ""),
                            "ageCategory": cur.get("ageCategory", "Senior (18+)"),
                            "weightCategory": cur.get("weightCategory", ""),
                            "category": cur.get("category", ""),
                            "poomsae1": cur.get("poomsae1", "Taegeuk 7 Jang"),
                            "poomsae2": cur.get("poomsae2", "Koryo"),
                            "poomsae3": cur.get("poomsae3", "Keumgang"),
                            "side": cur.get("side", "blue")
                        })
                    prev_snap = stack.pop()
                    prev_snap["resetSeq"] = int(cur.get("resetSeq", 1)) + 1
                    self.state["recognized"]["current"] = prev_snap
                    self.state["recognized"]["winner"] = None
                    self._recalc_poomsae("recognized")
                    self._emit_sound("beep")
                    self._save()

            elif action == "poomsae_reset_match":
                pm = payload.get("mode", "recognized")
                cur = self.state[pm]["current"]
                sett = self.state[pm]["settings"]
                cur["resetSeq"] = int(cur.get("resetSeq", 1)) + 1
                cur["phase"] = "idle"
                cur["deductions"] = 0.0
                cur["revealed"] = False
                if pm == "recognized":
                    cur["round"] = 1
                    cur["poomsae"] = cur["poomsae1"]
                    cur["timeLeft"] = int(sett["roundDuration"])
                    cur["restLeft"] = int(sett["restDuration"])
                    cur["round1Result"] = None
                    cur["round2Result"] = None
                    cur["round3Result"] = None
                    cur["combinedAvg"] = None
                    cur["combinedPresAvg"] = None
                    cur["combinedRawAvg"] = None
                    self.state["recognized"]["h2h"].update({
                        "blueScore1": None, "blueScore2": None, "blueScore3": None, "blueAvg": None, "bluePresAvg": 0.0,
                        "redScore1": None, "redScore2": None, "redScore3": None, "redAvg": None, "redPresAvg": 0.0
                    })
                    # Clear ranking leaderboard & previous history on Recognized Poomsae Reset Match
                    self.state["recognized"]["rankings"] = []
                    self.state["recognized"]["previousStack"] = []
                    self._save()
                else:
                    cur["timerRunning"] = False
                    cur["timer"] = int(sett["timeMax"]) if sett.get("timerDirection") == "reverse" else 0
                    cur["deductionLog"] = []
                    if payload.get("clearRankings"):
                        self.state["freestyle"]["rankings"] = []
                        self._save()
                self.state[pm]["winner"] = None
                self._init_poomsae_judges(pm)
                self._emit_sound("beep")

            elif action == "poomsae_ok_end":
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    rc = self.state["recognized"]["current"]
                    rs = self.state["recognized"]["settings"]
                    r_tot = max(1, min(3, int(rs.get("roundsTotal", 2))))
                    cur_r = int(rc["round"])
                    self._recalc_poomsae("recognized")
                    snap = {
                        "poomsae": rc["poomsae"],
                        "acc": rc["finalAccuracy"],
                        "pres": rc["finalPresentation"],
                        "ded": rc["deductions"],
                        "total": rc["finalTotal"],
                        "rawTotal": rc.get("rawTotal", rc["finalTotal"])
                    }
                    if cur_r < r_tot:
                        done_phase = f"round{cur_r}_done"
                        if rc["phase"] == done_phase:
                            nxt_r = cur_r + 1
                            rc["round"] = nxt_r
                            rc["poomsae"] = rc.get(f"poomsae{nxt_r}", rc["poomsae1"])
                            rc["timeLeft"] = int(rs["roundDuration"])
                            rc["restLeft"] = int(rs["restDuration"])
                            rc["deductions"] = 0.0
                            rc["revealed"] = False
                            rc["phase"] = "rest" if int(rs["restDuration"]) > 0 else "idle"
                            rc["resetSeq"] = int(rc.get("resetSeq", 1)) + 1
                            self._init_poomsae_judges("recognized")
                            self._emit_sound("beep")
                        else:
                            rc[f"round{cur_r}Result"] = snap
                            rc["phase"] = done_phase
                            rc["revealed"] = True
                            if rs["matchFormat"] == "h2h":
                                h2h = self.state["recognized"]["h2h"]
                                side = rc.get("side", "blue")
                                h2h[f"{side}Name"] = rc["athleteName"]
                                h2h[f"{side}Club"] = rc["club"]
                                h2h[f"{side}Score{cur_r}"] = snap["total"]
                            self._recalc_poomsae("recognized")
                            self._emit_sound("gong")
                    else:
                        rc[f"round{cur_r}Result"] = snap
                        rc["phase"] = "finished"
                        rc["revealed"] = True
                        self._recalc_poomsae("recognized")
                        self._save_recognized_to_rankings()
                        self._emit_sound("victory")
                else:
                    fc = self.state["freestyle"]["current"]
                    fc["timerRunning"] = False
                    fc["phase"] = "finished"
                    self._recalc_poomsae("freestyle")
                    entry = {
                        "id": str(uuid.uuid4())[:8],
                        "name": fc["athleteName"],
                        "club": fc["club"],
                        "category": fc["category"],
                        "musicFile": fc["musicFile"],
                        "tech": fc["finalTech"],
                        "pres": fc["finalPres"],
                        "ded": fc["deductions"],
                        "total": fc["finalTotal"],
                        "ts": time.strftime("%H:%M:%S")
                    }
                    self.state["freestyle"]["rankings"].append(entry)
                    self.state["freestyle"]["rankings"].sort(key=lambda x: (x["total"], x["pres"]), reverse=True)
                    fc["revealed"] = True
                    self._emit_sound("victory")
                    self._save()

            elif action == "poomsae_deduction":
                pm = payload.get("mode", "recognized")
                step = float(self.state[pm]["settings"].get("penaltyStep", 0.3))
                delta = float(payload.get("delta", step))
                reason = payload.get("reason", "WT Deduction")
                cur = self.state[pm]["current"]
                cur["deductions"] = round(max(0.0, float(cur["deductions"]) + delta), 2)
                if pm == "freestyle":
                    if delta > 0:
                        cur["deductionLog"].append(f"-{delta:.1f} ({reason})")
                    elif delta < 0 and cur["deductionLog"]:
                        cur["deductionLog"].pop()
                self._recalc_poomsae(pm)
                self._emit_sound("gamjeom")

            elif action == "poomsae_reveal":
                pm = payload.get("mode", "recognized")
                cur = self.state[pm]["current"]
                cur["revealed"] = not cur["revealed"]
                if cur["revealed"]:
                    self._emit_sound("gong")

            elif action == "poomsae_save_ranking":
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    self._save_recognized_to_rankings()
                    self._emit_sound("victory")
                else:
                    cur = self.state["freestyle"]["current"]
                    self._recalc_poomsae("freestyle")
                    entry = {
                        "id": str(uuid.uuid4())[:8],
                        "name": cur["athleteName"],
                        "club": cur["club"],
                        "category": cur["category"],
                        "musicFile": cur["musicFile"],
                        "tech": cur["finalTech"],
                        "pres": cur["finalPres"],
                        "ded": cur["deductions"],
                        "total": cur["finalTotal"],
                        "ts": time.strftime("%H:%M:%S")
                    }
                    self.state["freestyle"]["rankings"].append(entry)
                    self.state["freestyle"]["rankings"].sort(key=lambda x: (x["total"], x["pres"]), reverse=True)
                    cur["revealed"] = True
                    self._emit_sound("victory")
                    self._save()

            elif action == "poomsae_h2h_winner":
                h = self.state["recognized"]["h2h"]
                b_avg, r_avg = h.get("blueAvg"), h.get("redAvg")
                if b_avg is not None or r_avg is not None:
                    bv, rv = float(b_avg or 0.0), float(r_avg or 0.0)
                    if bv > rv or (bv == rv and float(h.get("bluePresAvg", 0)) >= float(h.get("redPresAvg", 0))):
                        side, wname, wclub, wscore = "blue", h["blueName"], h["blueClub"], bv
                    else:
                        side, wname, wclub, wscore = "red", h["redName"], h["redClub"], rv
                    self.state["recognized"]["winner"] = {
                        "side": side,
                        "name": wname,
                        "club": wclub,
                        "category": self.state["recognized"]["current"]["category"],
                        "score": wscore,
                        "subtitle": f"H2H 2-ROUND FINAL — CHUNG {bv:.3f} vs HONG {rv:.3f}",
                        "showOverlay": True
                    }
                    self._emit_sound("victory")

            elif action == "poomsae_h2h_reset":
                self.state["recognized"]["h2h"].update({
                    "blueScore1": None, "blueScore2": None, "blueScore3": None, "blueAvg": None, "bluePresAvg": 0.0,
                    "redScore1": None, "redScore2": None, "redScore3": None, "redAvg": None, "redPresAvg": 0.0
                })
                self.state["recognized"]["winner"] = None

            elif action == "poomsae_reset_current":
                pm = payload.get("mode", "recognized")
                cur = self.state[pm]["current"]
                sett = self.state[pm]["settings"]
                if pm == "recognized":
                    if (cur.get("athleteName") or "").strip():
                        snap = copy.deepcopy(cur)
                        self.state["recognized"]["previousStack"].append(snap)
                        if len(self.state["recognized"]["previousStack"]) > 60:
                            self.state["recognized"]["previousStack"] = self.state["recognized"]["previousStack"][-60:]
                    if payload.get("nextAthlete") and self.state["recognized"]["queue"]:
                        nxt = self.state["recognized"]["queue"].pop(0)
                        for k in ("athleteName", "club", "ageCategory", "weightCategory", "category", "poomsae1", "poomsae2", "poomsae3", "side"):
                            if k in nxt and nxt[k] is not None:
                                cur[k] = nxt[k]
                    self._save()
                cur["resetSeq"] = int(cur.get("resetSeq", 1)) + 1
                cur["phase"] = "idle"
                cur["deductions"] = 0.0
                cur["revealed"] = False
                if pm == "recognized":
                    cur["round"] = 1
                    cur["poomsae"] = cur["poomsae1"]
                    cur["timeLeft"] = int(sett["roundDuration"])
                    cur["restLeft"] = int(sett["restDuration"])
                    cur["round1Result"] = None
                    cur["round2Result"] = None
                    cur["round3Result"] = None
                    cur["combinedAvg"] = None
                    cur["combinedPresAvg"] = None
                    cur["combinedRawAvg"] = None
                else:
                    cur["timerRunning"] = False
                    cur["timer"] = int(sett["timeMax"]) if sett.get("timerDirection") == "reverse" else 0
                    cur["deductionLog"] = []
                self._init_poomsae_judges(pm)
                self.state[pm]["winner"] = None

            elif action == "poomsae_queue_add":
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    item = payload.get("item", {})
                    clean_item = {
                        "id": str(uuid.uuid4())[:8],
                        "athleteName": str(item.get("athleteName") or "ATHLETE").strip(),
                        "club": str(item.get("club") or "").strip(),
                        "ageCategory": str(item.get("ageCategory") or self.state["recognized"]["current"].get("ageCategory", "Senior (18+)")),
                        "weightCategory": str(item.get("weightCategory") or "").strip(),
                        "category": str(item.get("category") or "").strip(),
                        "poomsae1": str(item.get("poomsae1") or self.state["recognized"]["current"]["poomsae1"]),
                        "poomsae2": str(item.get("poomsae2") or self.state["recognized"]["current"]["poomsae2"]),
                        "poomsae3": str(item.get("poomsae3") or self.state["recognized"]["current"]["poomsae3"]),
                        "side": str(item.get("side") or "blue")
                    }
                    self.state["recognized"]["queue"].append(clean_item)
                    self._save()

            elif action == "poomsae_queue_load":
                pm = payload.get("mode", "recognized")
                idx = int(payload.get("index", -1))
                if pm == "recognized" and 0 <= idx < len(self.state["recognized"]["queue"]):
                    cur = self.state["recognized"]["current"]
                    if (cur.get("athleteName") or "").strip():
                        self.state["recognized"]["previousStack"].append(copy.deepcopy(cur))
                        if len(self.state["recognized"]["previousStack"]) > 60:
                            self.state["recognized"]["previousStack"] = self.state["recognized"]["previousStack"][-60:]
                    nxt = self.state["recognized"]["queue"].pop(idx)
                    sett = self.state["recognized"]["settings"]
                    for k in ("athleteName", "club", "ageCategory", "weightCategory", "category", "poomsae1", "poomsae2", "poomsae3", "side"):
                        if k in nxt and nxt[k] is not None:
                            cur[k] = nxt[k]
                    cur["round"] = 1
                    cur["poomsae"] = cur["poomsae1"]
                    cur["phase"] = "idle"
                    cur["timeLeft"] = int(sett["roundDuration"])
                    cur["restLeft"] = int(sett["restDuration"])
                    cur["deductions"] = 0.0
                    cur["revealed"] = False
                    cur["round1Result"] = None
                    cur["round2Result"] = None
                    cur["round3Result"] = None
                    cur["combinedAvg"] = None
                    cur["combinedPresAvg"] = None
                    cur["combinedRawAvg"] = None
                    cur["resetSeq"] = int(cur.get("resetSeq", 1)) + 1
                    self.state["recognized"]["winner"] = None
                    self._init_poomsae_judges("recognized")
                    self._save()

            elif action == "poomsae_queue_remove":
                pm = payload.get("mode", "recognized")
                idx = int(payload.get("index", -1))
                if pm == "recognized" and 0 <= idx < len(self.state["recognized"]["queue"]):
                    self.state["recognized"]["queue"].pop(idx)
                    self._save()

            elif action == "poomsae_queue_move":
                pm = payload.get("mode", "recognized")
                idx = int(payload.get("index", -1))
                delta = int(payload.get("delta", 0))
                if pm == "recognized":
                    q = self.state["recognized"]["queue"]
                    new_idx = idx + delta
                    if 0 <= idx < len(q) and 0 <= new_idx < len(q):
                        q[idx], q[new_idx] = q[new_idx], q[idx]
                        self._save()

            elif action == "poomsae_queue_bulk_add":
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    items = payload.get("items", [])
                    cur_def = self.state["recognized"]["current"]
                    added = 0
                    for item in items:
                        name = str(item.get("athleteName") or "").strip()
                        if not name:
                            continue
                        age = str(item.get("ageCategory") or cur_def.get("ageCategory", "Senior (18+)")).strip()
                        wt = str(item.get("weightCategory") or "").strip()
                        cat = str(item.get("category") or (f"{age} • {wt}" if wt else age)).strip()
                        self.state["recognized"]["queue"].append({
                            "id": str(uuid.uuid4())[:8],
                            "athleteName": name,
                            "club": str(item.get("club") or "").strip(),
                            "ageCategory": age,
                            "weightCategory": wt,
                            "category": cat,
                            "poomsae1": str(item.get("poomsae1") or cur_def["poomsae1"]).strip(),
                            "poomsae2": str(item.get("poomsae2") or cur_def["poomsae2"]).strip(),
                            "poomsae3": str(item.get("poomsae3") or cur_def["poomsae3"]).strip(),
                            "side": str(item.get("side") or "blue").strip().lower()
                        })
                        added += 1
                    self._save()
                    self._broadcast()
                    return {"ok": True, "added": added, "totalQueue": len(self.state["recognized"]["queue"])}

            elif action == "kyorugi_queue_bulk_add":
                items = payload.get("items", [])
                base_num = int(self.state["kyorugi"]["match"].get("matchNumber", 101)) + len(self.state["kyorugi"]["queue"])
                added = 0
                for idx_i, item in enumerate(items):
                    bname = str(item.get("blueName") or "").strip()
                    rname = str(item.get("redName") or "").strip()
                    if not bname and not rname:
                        continue
                    age = str(item.get("ageCategory") or self.state["kyorugi"]["match"].get("ageCategory", "Senior (18+)")).strip()
                    wt = str(item.get("weightCategory") or "").strip()
                    cat = str(item.get("category") or (f"{age} {wt}".strip() if wt else age)).strip()
                    mnum = item.get("matchNumber")
                    try:
                        mnum = int(mnum) if mnum not in (None, "") else (base_num + added + 1)
                    except Exception:
                        mnum = base_num + added + 1
                    self.state["kyorugi"]["queue"].append({
                        "matchNumber": mnum,
                        "stage": str(item.get("stage") or "ELIMINATION").strip(),
                        "ageCategory": age,
                        "weightCategory": wt,
                        "category": cat,
                        "blueName": bname or "ATHLETE BLUE",
                        "blueClub": str(item.get("blueClub") or "").strip(),
                        "redName": rname or "ATHLETE RED",
                        "redClub": str(item.get("redClub") or "").strip()
                    })
                    added += 1
                self._save()
                self._broadcast()
                return {"ok": True, "added": added, "totalQueue": len(self.state["kyorugi"]["queue"])}

            elif action == "set_preferred_ip":
                set_preferred_lan_ip(payload.get("ip"))

            elif action == "poomsae_queue_clear":
                pm = payload.get("mode", "recognized")
                if pm == "recognized":
                    self.state["recognized"]["queue"] = []
                    self._save()

            elif action == "poomsae_declare_winner":
                pm = payload.get("mode", "recognized")
                ranks = self.state[pm]["rankings"]
                custom_winner = payload.get("winner")
                if custom_winner:
                    self.state[pm]["winner"] = custom_winner
                    self.state[pm]["winner"]["showOverlay"] = True
                elif ranks:
                    top = ranks[0]
                    self.state[pm]["winner"] = {
                        "side": "gold",
                        "name": top["name"],
                        "club": top["club"],
                        "category": top.get("category", ""),
                        "score": top["total"],
                        "podium": ranks[:3],
                        "showOverlay": True
                    }
                self._emit_sound("victory")

            elif action == "poomsae_hide_winner":
                pm = payload.get("mode", "recognized")
                self.state[pm]["winner"] = None

            elif action == "poomsae_delete_rank":
                pm = payload.get("mode", "recognized")
                rid = payload.get("id")
                self.state[pm]["rankings"] = [r for r in self.state[pm]["rankings"] if r["id"] != rid]
                self._save()

            elif action == "poomsae_clear_ranks":
                pm = payload.get("mode", "recognized")
                self.state[pm]["rankings"] = []
                self.state[pm]["winner"] = None
                self._save()

            elif action == "schedule_start":
                sch = self.state["schedule"]
                preset = payload.get("preset")
                if preset and preset in BREAK_PRESETS:
                    bp = BREAK_PRESETS[preset]
                    sch["preset"] = preset
                    sch["title"] = payload.get("title") or bp["title"]
                    sch["subtitle"] = payload.get("subtitle") if payload.get("subtitle") is not None else bp["subtitle"]
                    dur = int(payload.get("duration") or bp["duration"])
                else:
                    sch["preset"] = "custom"
                    sch["title"] = str(payload.get("title") or sch["title"] or "BREAK")
                    sch["subtitle"] = str(payload.get("subtitle") or "")
                    dur = int(payload.get("duration") or sch["duration"] or 300)
                sch["duration"] = max(5, dur)
                sch["timeLeft"] = max(5, dur)
                sch["showQr"] = bool(payload.get("showQr", False))
                sch["paused"] = False
                sch["active"] = True
                self._emit_sound("gong")

            elif action == "schedule_pause":
                sch = self.state["schedule"]
                if sch["active"]:
                    sch["paused"] = not sch["paused"]
                    self._emit_sound("beep")

            elif action == "schedule_adjust":
                sch = self.state["schedule"]
                delta = int(payload.get("delta", 0))
                sch["timeLeft"] = max(0, sch["timeLeft"] + delta)
                if sch["timeLeft"] > sch["duration"]:
                    sch["duration"] = sch["timeLeft"]

            elif action == "schedule_toggle_qr":
                self.state["schedule"]["showQr"] = bool(payload.get("showQr", not self.state["schedule"].get("showQr", False)))

            elif action == "schedule_stop":
                self.state["schedule"]["active"] = False
                self.state["schedule"]["paused"] = False
                self._emit_sound("beep")

            elif action == "toggle_qr_tv":
                self.state["showQrOnTv"] = bool(payload.get("show", not self.state.get("showQrOnTv", False)))

            elif action == "reset_judge_slots":
                self.device_to_judge.clear()
                self.state["judgeSlots"] = {}
                self.state["judgesOnline"] = {}

            elif action == "poomsae_judge_score":
                pm = payload.get("mode", "recognized")
                jid = payload.get("judge", "J1")
                scores = payload.get("scores", {})
                if pm in ("recognized", "freestyle") and jid in self.state[pm]["current"]["judges"]:
                    self.state[pm]["current"]["judges"][jid].update(scores)
                    self._recalc_poomsae(pm)

            self._broadcast()
            return {"ok": True}

    def assign_judge(self, device_id, requested="AUTO", device_label="Phone"):
        with self.lock:
            now = time.time()
            dev_key = str(device_id or "").strip() or str(uuid.uuid4())[:12]
            req = str(requested or "AUTO").strip().upper()
            mode = self.state.get("mode", "kyorugi")
            if mode == "kyorugi":
                pref_max = max(1, min(7, int(self.state["kyorugi"]["settings"].get("judgeCount", 3))))
            else:
                pref_max = max(3, min(7, int(self.state[mode]["settings"].get("judgeCount", 5))))

            if req in ("J1", "J2", "J3", "J4", "J5", "J6", "J7"):
                old_slot = self.device_to_judge.get(dev_key)
                if old_slot and old_slot != req and old_slot in self.state["judgeSlots"]:
                    if self.state["judgeSlots"][old_slot].get("deviceId") == dev_key:
                        self.state["judgeSlots"].pop(old_slot, None)
                self.device_to_judge[dev_key] = req
                lbl = judge_label(req)
                self.state["judgeSlots"][req] = {"deviceId": dev_key, "label": lbl, "device": device_label, "lastSeen": now, "online": True}
                self.state["judgesOnline"][req] = {"lastSeen": now, "device": device_label, "label": lbl}
                self._broadcast()
                return {"ok": True, "judge": req, "label": lbl, "deviceId": dev_key}

            existing = self.device_to_judge.get(dev_key)
            if existing in ("J1", "J2", "J3", "J4", "J5", "J6", "J7"):
                slot = self.state["judgeSlots"].get(existing)
                if slot is None or slot.get("deviceId") == dev_key:
                    lbl = judge_label(existing)
                    self.state["judgeSlots"][existing] = {"deviceId": dev_key, "label": lbl, "device": device_label, "lastSeen": now, "online": True}
                    self.state["judgesOnline"][existing] = {"lastSeen": now, "device": device_label, "label": lbl}
                    self._broadcast()
                    return {"ok": True, "judge": existing, "label": lbl, "deviceId": dev_key}

            chosen = None
            for cap in (pref_max, 7):
                for i in range(1, cap + 1):
                    cand = f"J{i}"
                    info = self.state["judgeSlots"].get(cand)
                    if info is None or (now - info.get("lastSeen", 0)) > 15.0:
                        chosen = cand
                        break
                if chosen:
                    break
            if not chosen:
                chosen = min((f"J{i}" for i in range(1, 8)), key=lambda k: self.state["judgeSlots"].get(k, {}).get("lastSeen", 0))

            self.device_to_judge[dev_key] = chosen
            lbl = judge_label(chosen)
            self.state["judgeSlots"][chosen] = {"deviceId": dev_key, "label": lbl, "device": device_label, "lastSeen": now, "online": True}
            self.state["judgesOnline"][chosen] = {"lastSeen": now, "device": device_label, "label": lbl}
            self._broadcast()
            return {"ok": True, "judge": chosen, "label": lbl, "deviceId": dev_key}

    def handle_judge_heartbeat(self, judge, device="Referee", device_id=None):
        with self.lock:
            now = time.time()
            lbl = judge_label(judge)
            self.state["judgesOnline"][judge] = {"lastSeen": now, "device": device, "label": lbl}
            if judge in self.state["judgeSlots"]:
                self.state["judgeSlots"][judge]["lastSeen"] = now
                self.state["judgeSlots"][judge]["online"] = True
                if device_id:
                    self.state["judgeSlots"][judge]["deviceId"] = device_id
            elif device_id:
                self.device_to_judge[device_id] = judge
                self.state["judgeSlots"][judge] = {"deviceId": device_id, "label": lbl, "device": device, "lastSeen": now, "online": True}
            self._broadcast()

    def handle_kyorugi_vote(self, judge, side, points):
        with self.lock:
            now = time.time()
            self.state["judgesOnline"][judge] = {"lastSeen": now, "device": "Referee"}
            ks = self.state["kyorugi"]["settings"]
            kl = self.state["kyorugi"]["live"]
            pts = int(points)

            req_count = max(1, min(int(ks["judgeCount"]), int(ks["consensusCount"])))

            awarded = False
            matched = 1
            if req_count <= 1:
                # ZERO-LATENCY INSTANT MODE (1-Judge / Fast Scoring)
                self._push_undo()
                if side == "blue":
                    kl["blueScore"] += pts
                    if pts >= 4:
                        kl["blueTechPoints"] += pts
                    self._record_hit_stat("blue", pts)
                elif side == "red":
                    kl["redScore"] += pts
                    if pts >= 4:
                        kl["redTechPoints"] += pts
                    self._record_hit_stat("red", pts)
                self._emit_sound("point")
                self._log_hit(f"{side.upper()} +{pts} PT ({judge_label(judge)})", side)
                self._check_kyorugi_auto_rules()
                awarded = True
            else:
                window_s = max(0.3, float(ks["consensusWindowMs"]) / 1000.0)
                self.pending_votes = [v for v in self.pending_votes if (now - v["ts"]) <= window_s]
                self.pending_votes = [
                    v for v in self.pending_votes
                    if not (v["judge"] == judge and v["side"] == side and v["points"] == pts)
                ]
                self.pending_votes.append({"judge": judge, "side": side, "points": pts, "ts": now})
                matching = [v for v in self.pending_votes if v["side"] == side and v["points"] == pts]
                matched = len(matching)
                if matched >= req_count:
                    self._push_undo()
                    judges_str = "+".join(sorted(set(judge_label(v["judge"]) for v in matching)))
                    self.pending_votes = [v for v in self.pending_votes if not (v["side"] == side and v["points"] == pts)]
                    if side == "blue":
                        kl["blueScore"] += pts
                        if pts >= 4:
                            kl["blueTechPoints"] += pts
                        self._record_hit_stat("blue", pts)
                    elif side == "red":
                        kl["redScore"] += pts
                        if pts >= 4:
                            kl["redTechPoints"] += pts
                        self._record_hit_stat("red", pts)
                    self._emit_sound("point")
                    self._log_hit(f"{side.upper()} +{pts} PT (Consensus: {judges_str})", side)
                    self._check_kyorugi_auto_rules()
                    awarded = True

            kl["recentVotes"].append({
                "judge": judge,
                "side": side,
                "points": pts,
                "awarded": awarded,
                "matched": matched,
                "required": req_count,
                "ts": now
            })

            self._broadcast()
            return {"ok": True, "awarded": awarded, "matched": matched, "required": req_count}


class UDPDiscoveryBroadcaster(threading.Thread):
    def __init__(self, state_mgr, http_port=8080, udp_port=8089):
        super().__init__(daemon=True)
        self.state_mgr = state_mgr
        self.http_port = http_port
        self.udp_port = udp_port
        self.running = True

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
        while self.running:
            try:
                all_ips = get_all_lan_ips()
                lan_ip = get_lan_ip()
                msg = json.dumps({
                    "app": "SUV_TECH_TKD",
                    "title": self.state_mgr.state["brand"]["appName"],
                    "mat": self.state_mgr.state["brand"]["mat"],
                    "mode": self.state_mgr.state["mode"],
                    "ip": lan_ip,
                    "allIps": [x["ip"] for x in all_ips],
                    "port": self.http_port
                }).encode("utf-8")
                targets = {"255.255.255.255"}
                for item in all_ips:
                    if item.get("broadcast"):
                        targets.add(item["broadcast"])
                for tgt in targets:
                    try:
                        sock.sendto(msg, (tgt, self.udp_port))
                    except Exception:
                        pass
            except Exception:
                pass
            time.sleep(1.2)
        sock.close()


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass

    def get_request(self):
        conn, addr = super().get_request()
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        return conn, addr


def make_handler(state_mgr, web_dir):
    class TKDHTTPHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _send_cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _record_phone_hit(self, path):
            try:
                cip = self.client_address[0] if self.client_address else ""
                if cip and not cip.startswith("127.") and cip != "::1":
                    with state_mgr.lock:
                        state_mgr.last_phone_hit = {
                            "ip": cip,
                            "path": path,
                            "ts": time.strftime("%H:%M:%S"),
                            "count": int(state_mgr.last_phone_hit.get("count", 0)) + 1
                        }
            except Exception:
                pass

        def _apply_conn_hdr(self, force_close=False):
            req_conn = (self.headers.get("Connection") or "").lower()
            if force_close or self.request_version == "HTTP/1.0" or "close" in req_conn:
                self.close_connection = True
                self.send_header("Connection", "close")
            else:
                self.send_header("Connection", "keep-alive")

        def _send_json(self, obj, code=200, force_close=False):
            body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
            self.send_response(code)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._apply_conn_hdr(force_close=force_close)
            self.end_headers()
            self.wfile.write(body)

        def _handle_websocket(self):
            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                self.send_error(400, "Missing Sec-WebSocket-Key")
                return
            accept = base64.b64encode(hashlib.sha1((key.strip() + WS_GUID).encode("utf-8")).digest()).decode("utf-8")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("utf-8")
            self.connection.sendall(resp)
            self.close_connection = True

            client = state_mgr.add_ws_client(self.connection)
            try:
                while state_mgr.running and client.alive:
                    opcode, payload = ws_read_frame(self.connection)
                    if opcode is None or opcode == 0x8:
                        break
                    elif opcode == 0x9:
                        client.send_frame(ws_encode_frame(payload or b"", 0xA))
                    elif opcode == 0x1 and payload:
                        try:
                            msg = json.loads(payload.decode("utf-8"))
                            mtype = msg.get("t")
                            if mtype == "v":
                                # FASTEST PATH: Kyorugi Vote
                                state_mgr.handle_kyorugi_vote(msg.get("j", "J1"), msg.get("s", "blue"), msg.get("p", 1))
                            elif mtype == "reg":
                                res = state_mgr.assign_judge(msg.get("dev", ""), msg.get("req", "AUTO"), msg.get("d", "Referee"))
                                client.send_frame(ws_encode_frame(json.dumps({"t": "assigned", **res}).encode("utf-8"), 0x1))
                            elif mtype == "hb":
                                state_mgr.handle_judge_heartbeat(msg.get("j", "J1"), msg.get("d", "Referee"), msg.get("dev"))
                            elif mtype == "ps":
                                state_mgr.handle_action({
                                    "action": "poomsae_judge_score",
                                    "mode": msg.get("m", "recognized"),
                                    "judge": msg.get("j", "J1"),
                                    "scores": msg.get("sc", {})
                                })
                            elif mtype == "act":
                                state_mgr.handle_action(msg.get("p", {}))
                        except Exception:
                            pass
            except Exception:
                pass
            finally:
                state_mgr.remove_ws_client(client)

        def _serve_file(self, path, content_type=None):
            if not os.path.isfile(path):
                self.send_error(404, "Not found")
                return
            if not content_type:
                content_type, _ = mimetypes.guess_type(path)
                content_type = content_type or "application/octet-stream"
            size = os.path.getsize(path)
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                try:
                    parts = range_hdr.replace("bytes=", "").split("-")
                    start = int(parts[0]) if parts[0] else 0
                    end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
                    end = min(end, size - 1)
                    length = end - start + 1
                    self.send_response(206)
                    self._send_cors()
                    self.send_header("Content-Type", content_type)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Content-Length", str(length))
                    self._apply_conn_hdr()
                    self.end_headers()
                    with open(path, "rb") as f:
                        f.seek(start)
                        self.wfile.write(f.read(length))
                    return
                except Exception:
                    pass
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self._apply_conn_hdr()
            self.end_headers()
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def do_OPTIONS(self):
            self.send_response(204)
            self._send_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            self._record_phone_hit(path)
            if path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
                self._handle_websocket()
                return

            if path in ("/", "/control", "/control.html"):
                self._serve_file(os.path.join(web_dir, "control.html"), "text/html; charset=utf-8")
            elif path in ("/tv", "/tv.html"):
                self._serve_file(os.path.join(web_dir, "tv.html"), "text/html; charset=utf-8")
            elif path in ("/referee", "/referee.html"):
                self._serve_file(os.path.join(web_dir, "referee.html"), "text/html; charset=utf-8")
            elif path == "/logo.png":
                if os.path.isfile(state_mgr.custom_logo_path):
                    self._serve_file(state_mgr.custom_logo_path, "image/png")
                else:
                    self._serve_file(os.path.join(web_dir, "logo.png"), "image/png")
            elif path == "/audio.js":
                self._serve_file(os.path.join(web_dir, "audio.js"), "application/javascript; charset=utf-8")
            elif path == "/api/ping":
                with state_mgr.lock:
                    self._send_json({
                        "ok": True,
                        "app": "SUV_TECH_TKD",
                        "mat": state_mgr.state["brand"]["mat"],
                        "mode": state_mgr.state["mode"],
                        "ip": get_lan_ip(),
                        "port": self.server.server_port
                    }, force_close=True)
            elif path == "/api/info":
                lan = get_lan_ip()
                all_ips = get_all_lan_ips()
                port = self.server.server_port
                self._send_json({
                    "app": "SUV Tech Solutions",
                    "lanIp": lan,
                    "allIps": all_ips,
                    "port": port,
                    "qrUrl": f"http://{lan}:{port}/referee?auto=1",
                    "winMethods": WIN_METHODS,
                    "poomsaeList": WT_POOMSAE_LIST,
                    "ageCategories": AGE_CATEGORIES,
                    "courtList": COURT_PRESETS,
                    "breakPresets": BREAK_PRESETS,
                    "lastPhoneHit": dict(state_mgr.last_phone_hit)
                })
            elif path == "/api/qr.png":
                lan = get_lan_ip()
                port = self.server.server_port
                qr_url = f"http://{lan}:{port}/referee?auto=1"
                try:
                    png = qr_pure.qr_png_bytes(qr_url, scale=8, border=4)
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(png)))
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(png)
                except Exception as e:
                    self.send_error(500, str(e))
            elif path == "/api/qr.svg":
                lan = get_lan_ip()
                port = self.server.server_port
                qr_url = f"http://{lan}:{port}/referee?auto=1"
                try:
                    svg = qr_pure.qr_svg(qr_url, box_px=260, border=4).encode("utf-8")
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(svg)))
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(svg)
                except Exception as e:
                    self.send_error(500, str(e))
            elif path == "/api/state":
                with state_mgr.lock:
                    self._send_json(state_mgr.state)
            elif path == "/api/events":
                self.close_connection = True
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = state_mgr.subscribe_sse()
                try:
                    while state_mgr.running:
                        try:
                            data = q.get(timeout=15)
                            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except Exception:
                    pass
                finally:
                    state_mgr.unsubscribe_sse(q)
            elif path == "/api/music/list":
                files = []
                if os.path.isdir(state_mgr.music_dir):
                    for fn in sorted(os.listdir(state_mgr.music_dir)):
                        if fn.lower().endswith((".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac")):
                            files.append(fn)
                self._send_json({"files": files})
            elif path.startswith("/api/music/file/"):
                fn = os.path.basename(urllib.parse.unquote(path[len("/api/music/file/"):]))
                self._serve_file(os.path.join(state_mgr.music_dir, fn))
            else:
                self.send_error(404, "Not found")

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            self._record_phone_hit(path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"

            if path == "/api/music/upload":
                qs = urllib.parse.parse_qs(parsed.query)
                fn = os.path.basename(qs.get("name", ["track.mp3"])[0])
                safe_fn = "".join(c for c in fn if c.isalnum() or c in " ._-()").strip() or "track.mp3"
                dest = os.path.join(state_mgr.music_dir, safe_fn)
                with open(dest, "wb") as f:
                    f.write(raw)
                self._send_json({"ok": True, "filename": safe_fn})
                return

            if path == "/api/logo/upload":
                with open(state_mgr.custom_logo_path, "wb") as f:
                    f.write(raw)
                with state_mgr.lock:
                    state_mgr.state["brand"]["logoVersion"] = int(state_mgr.state["brand"].get("logoVersion", 1)) + 1
                    state_mgr._broadcast()
                self._send_json({"ok": True})
                return

            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return

            if path == "/api/action":
                self._send_json(state_mgr.handle_action(body))
            elif path == "/api/judge/register":
                res = state_mgr.assign_judge(body.get("deviceId", ""), body.get("requested", "AUTO"), body.get("device", "Referee"))
                self._send_json(res)
            elif path == "/api/judge/heartbeat":
                state_mgr.handle_judge_heartbeat(body.get("judge", "J1"), body.get("device", "Referee"), body.get("deviceId"))
                self._send_json({"ok": True})
            elif path == "/api/judge/vote":
                res = state_mgr.handle_kyorugi_vote(
                    body.get("judge", "J1"),
                    body.get("side", "blue"),
                    body.get("points", 1)
                )
                self._send_json(res)
            elif path == "/api/judge/poomsae":
                res = state_mgr.handle_action({
                    "action": "poomsae_judge_score",
                    "mode": body.get("mode", "recognized"),
                    "judge": body.get("judge", "J1"),
                    "scores": body.get("scores", {})
                })
                self._send_json(res)
            elif path == "/api/music/delete":
                fn = os.path.basename(body.get("filename", ""))
                target = os.path.join(state_mgr.music_dir, fn)
                if os.path.isfile(target):
                    os.remove(target)
                self._send_json({"ok": True})
            else:
                self.send_error(404, "Unknown endpoint")

    return TKDHTTPHandler


def start_server(port=8080):
    res_dir = get_resource_dir()
    data_dir = get_data_dir()
    web_dir = os.path.join(res_dir, "web")
    if not os.path.isdir(web_dir):
        web_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
    state_mgr = TKDStateManager(data_dir)
    handler = make_handler(state_mgr, web_dir)
    httpd = ThreadingHTTPServer(("0.0.0.0", port), handler)
    broadcaster = UDPDiscoveryBroadcaster(state_mgr, http_port=port, udp_port=8089)
    broadcaster.start()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, state_mgr, broadcaster


if __name__ == "__main__":
    port = int(os.environ.get("SUV_PORT", "8080"))
    httpd, mgr, bc = start_server(port)
    ip = get_lan_ip()
    print(f"SUV Tech Solutions WT TKD Pro v3 Server (Zero-Latency WebSocket + TCP_NODELAY):")
    print(f"  PC Control : http://127.0.0.1:{port}/control")
    print(f"  TV Display : http://127.0.0.1:{port}/tv")
    print(f"  Referee LAN: http://{ip}:{port}/referee")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        httpd.shutdown()
