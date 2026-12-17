"""One-shot action worker. No Telegram credentials or user-supplied arguments."""

from datetime import datetime
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess as sp
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh

sys.path.pop(0)

RUNTIME = Path("/run/ai-monitor")
RESULT = Path("/run/ai-monitor-result.json")
CHOICES = {"clean", "restartservices", "devices"}
SOURCES = (
    Path("/var/lib/misc/dnsmasq.leases"),
    Path("/var/lib/dhcp/dnsmasq.leases"),
    Path("/opt/AdGuardHome/data/leases.json"),
    Path("/proc/net/arp"),
)


def records(path):
    if path.name == "arp":
        with path.open() as arp:
            for line in arp.read(2**20).splitlines()[1:]:
                fields = line.split()
                if len(fields) == 6 and fields[2] == "0x2":
                    yield fields[0], "", fields[3], 0
        return
    if not path.is_file() or path.resolve() != path or path.stat().st_size > 2**20:
        return
    if path.suffix == ".json":
        data = json.loads(path.read_bytes())
        rows = data.get("leases", []) if isinstance(data, dict) else data
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    yield row.get("ip"), row.get("hostname", ""), row.get(
                        "mac", ""
                    ), row.get("expires", 0)
    else:
        for line in path.read_text(errors="replace").splitlines():
            fields = line.split()
            if len(fields) >= 4:
                yield fields[2], fields[3], fields[1], fields[0]


def leases():
    devices = {}
    now = time.time()
    for path in SOURCES:
        try:
            for address, name, mac, expiry in records(path):
                if not isinstance(address, str):
                    continue
                try:
                    ip = ipaddress.ip_address(address)
                    if isinstance(expiry, str) and not expiry.isdecimal():
                        expiry = datetime.fromisoformat(
                            expiry.replace("Z", "+00:00")
                        ).timestamp()
                    if int(expiry) > 0 and int(expiry) <= now:
                        continue
                except (ValueError, TypeError, OverflowError):
                    continue
                label = re.sub("[^a-zA-Z0-9_.-]", "", str(name or ""))[:63]
                previous = devices.get(ip, ("-", "-"))
                valid = re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", str(mac))
                devices[ip] = (
                    label or previous[0],
                    mac.lower() if valid else previous[1],
                )
        except (OSError, ValueError):
            continue
    lines = [
        "==== Connected Devices ====",
        f"Perangkat tercatat ({len(devices)}) · DHCP/ARP, status daring belum pasti",
        ""
    ]
    for ip in sorted(devices, key=lambda a: (a.version, int(a))):
        name, mac = devices[ip]
        lines.extend((f"Nama : {name}", f"IP   : {ip}", f"MAC  : {mac}", ""))
    return "\n".join(lines)


def perform(action):
    if action not in CHOICES:
        raise ValueError
    if action == "devices":
        return leases()
    try:
        if action == "clean":
            return refresh.manual()
        with refresh.exclusive():
            result = []
            for service in ("smbd", "cups"):
                try:
                    refresh.cmd("systemctl", "restart", service, timeout=30)
                    state = refresh.cmd("systemctl", "is-active", service)
                except (OSError, sp.SubprocessError):
                    state = "gagal atau waktu habis"
                result.append(service + " " + state)
            return "\n".join(result)
    except BlockingIOError:
        return "ALL-AI sedang bekerja. Coba lagi nanti."


def take(path, uid):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        s = os.fstat(fd)
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_nlink != 1
            or s.st_uid != uid
            or s.st_size > 100
        ):
            return
        raw = os.read(fd, 101).decode("ascii")
        if not 0 <= time.time() - s.st_mtime <= 60:
            return
        match = re.fullmatch("([0-9a-f]{32}) ([a-z]+)", raw)
        if match and match[2] in CHOICES:
            return match.groups()
    finally:
        os.close(fd)


def main():
    os.environ["LC_ALL"] = "C"
    uid = pwd.getpwnam("ai-monitor").pw_uid
    if not uid or RUNTIME.resolve() != RUNTIME or RUNTIME.stat().st_uid != uid:
        raise ValueError
    path = RUNTIME / "request"
    try:
        request = take(path, uid)
    finally:
        path.unlink(missing_ok=True)
    if not request:
        return
    nonce, action = request
    try:
        answer = perform(action)
    except Exception:
        answer = "Tugas gagal. Periksa konfigurasi dan status layanan di terminal."
    with tempfile.NamedTemporaryFile(dir=RESULT.parent, mode="w", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(
                [
                    nonce,
                    (
                        answer
                        if len(answer) <= 3500
                        else answer[:3470] + "\n… laporan dipotong"
                    ),
                ],
                f,
            )
            f.flush()
            os.fchown(f.fileno(), uid, -1)
            os.replace(tmp, RESULT)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
