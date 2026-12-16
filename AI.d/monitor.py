"""One private-chat bot. The parser returns named actions, never shell text."""

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import tempfile
import threading
import time
import urllib.request
import urllib.parse

ROOT = Path(__file__).resolve().parent
REPORT = Path("/run/all-ai-refresh.json")
RUNTIME = Path("/run/ai-monitor")
RESULT = Path("/run/ai-monitor-result.json")
HELP = """ALL-AI • menu pemilik
/status • RAM, suhu, beban, disk, uptime
/ipaddress • IP perangkat dan IP publik via ipwho.is
/devices • lease DHCP setempat
/services • status layanan
/refreshcheck • simulasi
/refresh atau /clean • jalankan REFRESH
/refreshstatus • laporan otomatis terakhir
/restartservices • mulai ulang smbd dan cups aktif
/denah LAT,LON [km] [--sumber osm|auto|gemini]
/run status | uptime | df -h | free -h | services | refresh | refreshcheck | refreshstatus | denah …
/batal • batalkan konfirmasi"""
ALIASES = {
    "start": "help",
    "armbianstatus": "status",
    "devicesconnected": "devices",
    "clean": "refresh",
    "cleancache": "refresh",
}
SIMPLE = set(
    "help status ipaddress devices services refreshcheck refresh refreshstatus restartservices batal".split()
)
TOOLS = {"uptime": ["uptime"], "df -h": ["df", "-h", "/"], "free -h": ["free", "-h"]}


def parse(text):
    if not isinstance(text, str) or len(text) > 512:
        return None
    m = re.fullmatch(r"/([a-z]+)(?:@\w+)?(?:[ \t]+([^\r\n]*))?", text.strip(), re.I)
    if not m:
        return None
    key = m[1].lower()
    args = (m[2] or "").strip()
    if key == "run":
        if not args:
            return ("help", "")
        line = re.sub(r"^sudo\s+", "", args, flags=re.I)
        if line.lower() in TOOLS:
            return "tool", line.lower()
        parts = line.split(None, 1)
        key = parts[0].lower()
        args = parts[1] if len(parts) == 2 else ""
    key = ALIASES.get(key, key)
    if key == "denah":
        return key, args
    if key in SIMPLE and not args:
        return key, ""
    if key == "konfirmasi" and re.fullmatch("[0-9a-f]{8}", args):
        return key, args
    return None


def owner_chat(message, owner):
    chat = message.get("chat", {})
    return (
        owner > 0
        and chat.get("type") == "private"
        and chat.get("id") == owner
        and message.get("from", {}).get("id") == owner
    )


def authorized(message, owner):
    return owner_chat(message, owner) and parse(message.get("text")) is not None


def refresh_alerts(path=REPORT):
    try:
        if path.is_symlink() or path.stat().st_uid != 0:
            return ()
        status = json.loads(path.read_text())
        if status["notify"] and isinstance(status["alerts"], list):
            return tuple(status["alerts"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ()


def local(args):
    return sp.check_output(args, timeout=12, stderr=sp.DEVNULL, text=True).strip()


def status():
    mem = dict(
        re.findall(
            r"^(MemTotal|MemAvailable):\s*(\d+)",
            Path("/proc/meminfo").read_text(),
            re.M,
        )
    )
    total, avail = (int(mem[k]) // 1024 for k in ("MemTotal", "MemAvailable"))
    temp = "tidak tersedia"
    for p in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            temp = f"{int(p.read_text())/1000:.1f} °C"
            break
        except (OSError, ValueError):
            continue
    disk = shutil.disk_usage("/")
    hours = int(float(Path("/proc/uptime").read_text().split()[0]) // 60)
    return (
        f"Uptime {hours//60} jam {hours%60} menit\nSuhu {temp} · load {os.getloadavg()[0]:.2f}\n"
        f"RAM terpakai {total-avail}/{total} MiB\nRoot bebas {disk.free/2**30:.1f}/{disk.total/2**30:.1f} GiB"
    )


def ip_info():
    private = local(["hostname", "-I"])
    try:
        with urllib.request.urlopen("https://ipwho.is/", timeout=8) as res:
            data = json.load(res)
        public = (
            " ".join(str(data.get(k, "")) for k in ("ip", "city", "region", "country"))
            + " "
            + str(data.get("connection", {}).get("isp", ""))
        )
    except Exception:
        public = "tidak tersedia"
    return f"Lokal {private}\nPublik {public}"


def request(action):
    nonce = secrets.token_hex(16)
    with tempfile.NamedTemporaryFile(dir=RUNTIME, mode="w", delete=False) as f:
        tmp = Path(f.name)
        f.write(nonce + " " + action)
    os.replace(tmp, RUNTIME / "request")
    deadline = time.monotonic() + 160
    while time.monotonic() < deadline:
        try:
            key, text = json.loads(RESULT.read_text())
            if key == nonce:
                return text
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    return "Hasil belum diterima. Periksa ai-actions.path dan ai-actions.service sebelum mengulang."


def denah_args(value):
    text = value.translate(str.maketrans("—–“”‘’′″", "--\"\"''''"))
    text = re.sub(r"(?<!-)-sumber", "--sumber", text)
    source = "osm"
    opt = re.search(r"--sumber[ =]+(osm|auto|gemini)\b", text, re.I)
    if opt:
        source = opt[1].lower()
        text = (text[: opt.start()] + text[opt.end() :]).strip()
    if "°" in text:
        match = re.fullmatch(
            r"""([0-9°.,'" +NSWEULTB-]{6,100}(?:[EW]|BT|BB))\s*([0-9.,]*)""", text, re.I
        )
        if not match:
            raise ValueError
        point = match[1]
        radius = match[2] or "4"
    else:
        match = re.fullmatch(
            r"""["']?([+-]?\d+(?:\.\d+)?)[, ]+([+-]?\d+(?:\.\d+)?)["']?(?:\s+(\d+(?:[.,]\d+)?))?""",
            text.strip(),
        )
        if not match or abs(float(match[1])) > 90 or abs(float(match[2])) > 180:
            raise ValueError
        point = match[1] + "," + match[2]
        radius = match[3] or "4"
    radius = float(radius.replace(",", "."))
    if not 0 < radius <= 20:
        raise ValueError
    return ["--sumber", source, "--", point, str(radius)]


def denah(args, api, owner):
    try:
        params = denah_args(args)
    except ValueError:
        return "Gunakan /denah -6.2,106.8 4 (maksimal 20 km)"
    api(
        "sendMessage",
        chat_id=owner,
        text="Membuat denah. Koordinat dikirim ke sumber peta pilihan.",
    )
    with tempfile.TemporaryDirectory() as d:
        env = {"PATH": "/usr/bin:/bin", "MPLCONFIGDIR": d, "HOME": d, "LANG": "C.UTF-8"}
        key = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gemini"
        if key.is_file():
            env["GEMINI_KEYS"] = key.read_text().strip()
        sp.run(
            ["/usr/bin/python3", "-IB", str(ROOT / "denah.py"), "--no-upload", *params],
            cwd=d,
            env=env,
            check=True,
            timeout=900,
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
        )
        try:
            from PIL import Image

            with Image.open(next(Path(d).glob("*.png"))) as im:
                im.thumbnail((1200, 1200))
                preview = Path(d) / "denah.jpg"
                im.convert("RGB").save(preview, quality=85)
                api("sendPhoto", chat_id=owner, photo=preview)
        except Exception:
            pass
        for suffix in ("png", "txt"):
            file = next(Path(d).glob("*." + suffix))
            api("sendDocument", chat_id=owner, document=file)
    return "Denah selesai."


def answer(action, args, api, owner):
    if action == "help":
        return HELP
    if action == "status":
        return status()
    if action == "ipaddress":
        return ip_info()
    if action == "tool":
        return local(TOOLS[args])
    if action == "denah":
        return denah(args, api, owner)
    if action == "services":
        import sys

        sys.path.insert(0, str(ROOT))
        try:
            import refresh
        finally:
            sys.path.pop(0)
        return (
            "\n".join(
                f"{name} {state}"
                for name, (state, _) in sorted(refresh.inventory().items())
            )
            or "Tidak ada unit terdeteksi"
        )
    if action == "refreshstatus":
        if not REPORT.exists():
            return "Belum ada siklus otomatis sejak boot"
        report = json.loads(REPORT.read_text())
        age = int((time.monotonic() - report["when"]) / 60)
        return f"REFRESH otomatis {age} menit lalu\n" + (
            "\n".join(report["alerts"]) or "Tidak ada peringatan"
        )
    if action in ("refresh", "refreshcheck", "restartservices", "devices"):
        return request(action)
    return HELP


class Bot:
    def __init__(self, owner, api):
        self.owner, self.api = owner, api
        self.render = threading.Lock()
        self.pending = None

    def receive(self, msg):
        if not owner_chat(msg, self.owner):
            return
        command = parse(msg.get("text"))
        if command is None:
            return "Perintah tidak diizinkan. Lihat /help."
        action, args = command
        if action == "batal":
            self.pending = None
            return "Dibatalkan"
        if action in {"restartservices", "refresh"}:
            code = secrets.token_hex(4)
            self.pending = (code, action, time.monotonic() + 60)
            return f"Jalankan {action}? Dapat mengganggu pekerjaan aktif. Dalam 60 detik kirim /konfirmasi {code}"
        if action == "konfirmasi":
            pending, self.pending = self.pending, None
            if not pending or args != pending[0] or time.monotonic() > pending[2]:
                return "Konfirmasi kedaluwarsa atau salah"
            action = pending[1]
        if action == "denah":
            if not self.render.acquire(False):
                return "Denah sebelumnya masih diproses."

            def worker():
                try:
                    try:
                        msg = denah(args, self.api, self.owner)
                    except Exception:
                        msg = "Denah gagal. Periksa koordinat, koneksi peta dan memori."
                    self.api("sendMessage", chat_id=self.owner, text=msg)
                except Exception:
                    pass
                finally:
                    self.render.release()

            threading.Thread(target=worker, daemon=True).start()
            return
        return answer(action, args, self.api, self.owner)


def telegram(token, method, **params):
    headers = {}
    if "document" in params or "photo" in params:
        field = "photo" if "photo" in params else "document"
        file = params[field]
        boundary = secrets.token_hex(16)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        prefix = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{params["chat_id"]}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{file.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        )
        data = prefix.encode() + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/" + method,
        data=data,
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=55) as res:
        return json.load(res)["result"]


def main():
    if (
        sp.run(
            ["systemctl", "is-active", "--quiet", "armbianbot.service"], timeout=10
        ).returncode
        == 0
    ):
        raise SystemExit("Bot lama aktif, tidak membuka polling kedua")
    creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
    token = (creds / "token").read_text().strip()
    owner = int((creds / "owner").read_text())
    if owner <= 0 or not token:
        raise SystemExit(1)

    def api(method, **params):
        return telegram(token, method, **params)

    api("getMe")
    try:
        commands = [
            ("status", "Status Armbian"),
            ("ipaddress", "IP lokal dan publik"),
            ("devices", "Lease DHCP lokal"),
            ("services", "Layanan yang terpasang"),
            ("run", "Perintah yang diizinkan"),
            ("denah", "Diagram lokasi"),
            ("clean", "Pemeliharaan aman"),
            ("refresh", "Jalankan REFRESH"),
            ("refreshcheck", "Simulasi"),
            ("refreshstatus", "Hasil otomatis terakhir"),
            ("restartservices", "Samba dan CUPS"),
            ("help", "Panduan"),
        ]
        api(
            "setMyCommands",
            scope=json.dumps({"type": "chat", "chat_id": owner}),
            commands=json.dumps([dict(command=k, description=v) for k, v in commands]),
        )
    except Exception:
        pass
    (RUNTIME / "ready").write_text(str(os.getpid()))
    bot = Bot(owner, api)
    offset = 0
    previous = ()
    devices = None
    last_report = None
    next_check = 0
    while True:
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + 300
            alerts = refresh_alerts()
            if alerts and alerts != previous:
                api("sendMessage", chat_id=owner, text="REFRESH\n" + "\n".join(alerts))
            previous = alerts
            # Read only local DHCP leases, once per new opt-in maintenance report.
            if REPORT.is_file() and REPORT.stat().st_uid == 0:
                report = json.loads(REPORT.read_text())
                if report.get("notify") and report["when"] != last_report:
                    last_report = report["when"]
                    text = request("devices")
                    if text.startswith("Lease DHCP"):
                        current = set(text.splitlines()[1:]) - {
                            "Tidak ada data lease yang didukung."
                        }
                        if devices is not None and current - devices:
                            api(
                                "sendMessage",
                                chat_id=owner,
                                text="Lease baru\n"
                                + "\n".join(sorted(current - devices))[:3300],
                            )
                        devices = current
        for update in api(
            "getUpdates", timeout=30, offset=offset, allowed_updates='["message"]'
        ):
            offset = update["update_id"] + 1
            msg = update.get("message", {})
            if abs(time.time() - msg.get("date", 0)) > 120:
                continue
            try:
                reply = bot.receive(msg)
            except Exception:
                reply = "Operasi gagal. Periksa layanan dan dependensi lokal."
            if reply:
                api("sendMessage", chat_id=owner, text=reply[:3900])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "Polling gagal, periksa koneksi dan kredensial lokal"
        ) from None
