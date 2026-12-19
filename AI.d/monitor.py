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
    "speedtest": "Uji kecepatan internet",
    "ipaddress": "IP",
    "status": "Status",
    "devices": "Devices",
    "deepclean": "Pembersihan penuh dan restart DNS (sama dengan /clean)",
    "clean": "REFRESH dan restart Unbound serta AdGuard Home",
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



def speed_test():
    if not shutil.which("speedtest"):
        return "Speedtest belum terpasang."
    try:
        with tempfile.TemporaryDirectory() as home:
            result = sp.run(["speedtest", "--format=json", "--progress=no"],
                env=dict(os.environ, HOME=home, XDG_CONFIG_HOME=home),
                stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE, timeout=90)
        if result.returncode:
            return "Speedtest gagal. Periksa jaringan dan persetujuan lisensi Ookla di STB."
        d = json.loads(result.stdout)
        return ("Speedtest\nISP: {}\nPing: {:.1f} ms\nDownload: {:.2f} Mbps\nUpload: {:.2f} Mbps".format(
            d["isp"], d["ping"]["latency"], d["download"]["bandwidth"] * 8 / 1e6,
            d["upload"]["bandwidth"] * 8 / 1e6))
    except sp.TimeoutExpired:
        return "Speedtest melewati batas 90 detik."
    except (OSError, ValueError, KeyError, TypeError):
        return "Hasil Speedtest tidak tersedia."


def boot_notice(api, owner):
    try:
        report = Path("/run/all-ai-boot.txt").read_text()
        marker = RUNTIME / "boot-sent"
        if not marker.exists():
            api("sendMessage", chat_id=owner, text=report[:3500])
            marker.touch()
    except (OSError, ValueError):
        pass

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
    deadline = time.monotonic() + (310 if action == "clean" else 160)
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

    def receive(self, update):
        if "callback_query" in update:
            return  # Old confirmation buttons must never execute an action.
        msg = update.get("message", {})
        if (
            not authorized(msg, self.owner)
            or abs(time.time() - msg.get("date", 0)) > 120
        ):
            return
        action = msg["text"][1:]
        if action == "speedtest":
            self.progress(msg, "Mengukur kecepatan internet…")
            return speed_test()
        if action == "status":
            return status()
        if action == "ipaddress":
            self.progress(msg, "⏳ Sedang mengambil data IP...")
            return ip_info()
        if action == "devices":
            self.progress(msg, "🔍 Sedang memindai jaringan lokal, mohon tunggu...")
            return request("devices")
        if action in ("clean", "deepclean"):
            self.progress(msg, "🧹 Menjalankan REFRESH dan restart DNS...")
            return request("clean")
        if action == "restartservices":
            self.progress(msg, "🔄 Memulai ulang Samba dan CUPS...")
            return request("restartservices")

    def progress(self, msg, text):
        params = dict(chat_id=self.owner, text=text)
        if msg.get("message_id"):
            params["reply_to_message_id"] = msg["message_id"]
        self.api("sendMessage", **params)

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
                allowed_updates='["message"]',
            )
        except OSError:
            time.sleep(delay)
            delay = min(delay * 2, 120)
            continue
        delay = 5
        if not ready:
            (RUNTIME / "ready").write_text(str(os.getpid()))
            ready = True
        boot_notice(api, owner)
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
