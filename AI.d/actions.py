"""One-shot action worker. No Telegram credentials or user-supplied arguments."""

import fcntl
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
CHOICES = {"refresh", "refreshcheck", "restartservices", "devices"}


def leases():
    """Passive local DHCP records only. Never probe hosts."""
    records = set()
    for path in [
        Path("/var/lib/misc/dnsmasq.leases"),
        Path("/var/lib/dhcp/dnsmasq.leases"),
        Path("/opt/AdGuardHome/data/leases.json"),
    ]:
        if not path.is_file() or path.resolve() != path or path.stat().st_size > 2**20:
            continue
        if path.suffix == ".json":
            data = json.loads(path.read_bytes())
            rows = data.get("leases", []) if isinstance(data, dict) else data
            values = [
                (r.get("ip", ""), r.get("hostname", ""))
                for r in rows
                if isinstance(r, dict)
            ]
        else:
            values = [
                (v[2], v[3])
                for s in path.read_text(errors="replace").splitlines()
                if len(v := s.split()) >= 4
            ]
        for address, name in values:
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                continue
            label = re.sub("[^a-zA-Z0-9_.-]", "", str(name))[:63]
            records.add(f"{ip} {label}")
    return "Lease DHCP lokal (status daring belum tentu aktif)\n" + (
        "\n".join(sorted(records)) or "Tidak ada data lease yang didukung."
    )


def perform(action):
    if action not in CHOICES:
        raise ValueError
    if action == "devices":
        return leases()
    with open("/run/all-ai.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "ALL-AI sedang bekerja. Coba lagi nanti."
        if action == "restartservices":
            result = []
            for service in ("smbd", "cups"):
                if sp.run(["systemctl", "is-active", "--quiet", service]).returncode:
                    result.append(service + " dilewati")
                    continue
                refresh.cmd("systemctl", "try-restart", service, timeout=30)
                result.append(
                    service + " " + refresh.cmd("systemctl", "is-active", service)
                )
            return "\n".join(result)
        notes, alerts = refresh.inspect(refresh.config(), action == "refreshcheck")
        return "\n".join([action, *notes, *alerts])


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
            json.dump([nonce, answer[:3500]], f)
            f.flush()
            os.fchown(f.fileno(), uid, -1)
            os.replace(tmp, RESULT)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
