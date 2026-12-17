"""One private-chat bot. The parser returns named actions, never shell text."""

import json
import html
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import tempfile
import fcntl
import time
import urllib.error
import urllib.request
import urllib.parse

REPORT = Path("/run/all-ai-refresh.json")
RUNTIME = Path("/run/ai-monitor")
RESULT = Path("/run/ai-monitor-result.json")
MENU = {
    "ipaddress": "IP",
    "status": "Status",
    "devices": "Devices",
    "clean": "Pembersihan menyeluruh menggunakan REFRESH adaptif",
    "restartservices": "Restart smbd dan cups",
}


def authorized(message, owner):
    chat = message.get("chat", {})
    sender = message.get("from", {})
    text = message.get("text")
    return (
        owner > 0
        and chat.get("type") == "private"
        and chat.get("id") == owner
        and sender.get("id") == owner
        and not sender.get("is_bot")
        and not any(
            k in message
            for k in ("forward_origin", "forward_date", "via_bot", "sender_chat")
        )
        and isinstance(text, str)
        and text.startswith("/")
        and text[1:] in MENU
    )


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
    for p in [
        *Path("/sys/class/thermal").glob("thermal_zone*/temp"),
        *Path("/sys/class/hwmon").glob("hwmon*/temp1_input"),
        *Path("/sys/class/hwmon").glob("hwmon*/device/temp1_input"),
    ]:
        try:
            raw = int(p.read_text())
            temp = f"{raw / 1000 if abs(raw) > 1000 else raw:.1f} °C"
            break
        except (OSError, ValueError):
            continue
    disk = shutil.disk_usage("/")
    seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return (
        "📊 Armbian Status\n\n"
        f"⏱ Uptime: {days}d {hours}h {minutes}m {seconds}s\n"
        f"🌡 Suhu CPU: {temp}\n"
        f"🧠 RAM: {(total-avail)/total:.1%} ({total-avail}MB / {total}MB)\n"
        f"💾 Disk: {disk.used/disk.total:.1%} ({disk.free/2**30:.1f}GB Free)"
    )


def ip_info():
    try:
        private = local(["hostname", "-I"]) or "tidak tersedia"
    except (OSError, sp.SubprocessError):
        private = "tidak tersedia"
    try:
        with urllib.request.urlopen("https://ipwho.is/", timeout=8) as res:
            data = json.loads(res.read(65536))
        if not data.get("success"):
            raise ValueError
        connection = data["connection"]
        public = (
            "==== IP Detail Information ====\n"
            f"Country Name : {data['country']}\n"
            f"Country Code : {data['country_code']}\n"
            f"Region       : {data.get('region_code','-')}\n"
            f"Region Name  : {data['region']}\n"
            f"City         : {data['city']}\n"
            f"Timezone     : {data['timezone']['id']}\n"
            f"ISP          : {connection['isp']}\n"
            f"AS           : AS{connection['asn']} {connection.get('org','')}\n"
            f"IP Address   : {data['ip']}"
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        public = "tidak tersedia"
    return f"{public}\nIP Lokal     : {private}"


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


class Bot:
    def __init__(self, owner, api):
        self.owner = owner
        self.api = api
        self.pending = None

    def receive(self, update):
        if "callback_query" in update:
            return self.confirm(update["callback_query"])
        msg = update.get("message", {})
        if (
            not authorized(msg, self.owner)
            or abs(time.time() - msg.get("date", 0)) > 120
        ):
            return
        action = msg["text"][1:]
        if action == "status":
            return status()
        if action == "ipaddress":
            self.progress(msg, "⏳ Sedang mengambil data IP...")
            return ip_info()
        if action == "devices":
            self.progress(msg, "🔍 Sedang memindai jaringan lokal, mohon tunggu...")
            return request("devices")
        nonce = secrets.token_hex(16)
        choices = [
            dict(text="Jalankan", callback_data="yes:" + nonce),
            dict(text="Batal", callback_data="no:" + nonce),
        ]
        warning = (
            "Periksa transfer dan antrean cetak dahulu. Layanan yang berhenti juga akan dimulai."
            if action == "restartservices"
            else "Batas ruang, cache dan perlindungan data tetap berlaku."
        )
        sent = self.api(
            "sendMessage",
            chat_id=self.owner,
            text=f"{MENU[action]}?\n{warning}\nKonfirmasi dalam 60 detik.",
            reply_markup=json.dumps(dict(inline_keyboard=[choices])),
        )
        self.pending = (nonce, action, sent["message_id"], time.monotonic() + 60)

    def progress(self, msg, text):
        params = dict(chat_id=self.owner, text=text)
        if msg.get("message_id"):
            params["reply_to_message_id"] = msg["message_id"]
        self.api("sendMessage", **params)

    def confirm(self, query):
        msg = query.get("message", {})
        sender = query.get("from", {})
        chat = msg.get("chat", {})
        if (
            sender.get("id") != self.owner
            or sender.get("is_bot")
            or chat.get("type") != "private"
            or chat.get("id") != self.owner
            or not self.pending
        ):
            return
        nonce, action, mid, expires = self.pending
        data = query.get("data")
        if msg.get("message_id") != mid or data not in ("yes:" + nonce, "no:" + nonce):
            return
        self.pending = None
        expired = time.monotonic() >= expires
        self.api(
            "answerCallbackQuery",
            callback_query_id=query["id"],
            text="Kedaluwarsa" if expired else "Diterima",
        )
        if expired or data != "yes:" + nonce:
            return "Kedaluwarsa." if expired else "Dibatalkan."
        return request(action)


def telegram(token, method, **params):
    req = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/" + method,
        data=urllib.parse.urlencode(params).encode(),
    )
    try:
        with urllib.request.urlopen(req, timeout=55) as res:
            return json.load(res)["result"]
    except urllib.error.HTTPError as exc:
        if exc.code == 409 and method == "getUpdates":
            raise SystemExit(78) from None
        raise


def register(api, owner):
    api("getMe")
    api("deleteMyCommands")
    api(
        "setMyCommands",
        scope=json.dumps(dict(type="chat", chat_id=owner)),
        commands=json.dumps([dict(command=k, description=v) for k, v in MENU.items()]),
    )


def poll(api, owner):
    register(api, owner)
    ready = False
    delay = 5
    bot = Bot(owner, api)
    offset = 0
    previous = ()
    next_check = 0
    while True:
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + 300
            alerts = refresh_alerts()
            if alerts and alerts != previous:
                api("sendMessage", chat_id=owner, text="REFRESH\n" + "\n".join(alerts))
            previous = alerts
        try:
            batch = api(
                "getUpdates",
                timeout=30 if ready else 0,
                offset=offset,
                limit=10,
                allowed_updates='["message","callback_query"]',
            )
        except OSError:
            time.sleep(delay)
            delay = min(delay * 2, 120)
            continue
        delay = 5
        if not ready:
            (RUNTIME / "ready").write_text(str(os.getpid()))
            ready = True
        for update in batch:
            offset = update["update_id"] + 1
            try:
                reply = bot.receive(update)
            except Exception:
                reply = "Operasi gagal. Periksa layanan dan dependensi lokal."
            if reply:
                if reply.startswith(("==== IP Detail Information", "==== Connected Devices")):
                    api("sendMessage", chat_id=owner,
                        text="<pre>" + html.escape(reply[:3500]) + "</pre>",
                        parse_mode="HTML")
                else:
                    api("sendMessage", chat_id=owner, text=reply[:3900])


CGROUP = Path("/sys/fs/cgroup")


def old_bot_running():
    """Cek bot lama lewat cgroup (tanpa D-Bus). None bila tidak bisa dipastikan."""
    if not ((CGROUP / "cgroup.controllers").exists() or (CGROUP / "systemd").is_dir()):
        return None
    for top in (CGROUP / "system.slice", CGROUP / "systemd" / "system.slice"):
        try:
            return bool((top / "armbianbot.service" / "cgroup.procs").read_text().strip())
        except FileNotFoundError:
            continue
        except OSError:
            return None
    return False


def main():
    with (RUNTIME / "poll.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        running = old_bot_running()
        if running is None:
            running = sp.run(
                ["systemctl", "is-active", "--quiet", "armbianbot.service"],
                timeout=10,
            ).returncode not in (3, 4)
        if running:
            raise SystemExit(78)
        creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
        token = (creds / "token").read_text().strip()
        owner = int((creds / "owner").read_text())
        if owner <= 0 or not token:
            raise SystemExit(1)
        poll(lambda method, **params: telegram(token, method, **params), owner)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "Polling gagal, periksa koneksi dan kredensial lokal"
        ) from None
