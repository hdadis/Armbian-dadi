"""Managed local AdGuard filter; retain last good file on any failed build."""

import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import time

IDS = (24, 1, 59, 48, 27, 39, 6, 45, 67, 47, 66, 61, 65, 63, 60, 7, 22, 52)
SOURCES = tuple(
    f"https://adguardteam.github.io/HostlistsRegistry/assets/filter_{n}.txt"
    for n in IDS
) + (
    "https://raw.githubusercontent.com/hdadis/adblock-mix/refs/heads/main/ABP%20Compiled%201.txt",
)
URL = "http://127.0.0.1:8181/gabungan_stabil.txt"
LIB = Path("/usr/local/share/all-ai")
STATE = Path("/var/lib/all-ai-adguard")
OUT = STATE / "gabungan_stabil.txt"
SITE = Path("/etc/nginx/conf.d/all-ai-adguard-filter.conf")
SERVICE = "ai-adguard-filter.service"
TIMER = "ai-adguard-filter.timer"
INTERVAL = 72 * 3600
MIB = 2**20

NGINX = """server {
    listen 127.0.0.1:8181;
    server_name localhost;
    access_log off;
    location = /gabungan_stabil.txt {
        alias /var/lib/all-ai-adguard/gabungan_stabil.txt;
        default_type text/plain;
        disable_symlinks on;
    }
    location / { return 404; }
}
"""
UNIT = """[Unit]
Description=ALL-AI rebuild combined AdGuard filter
Wants=network-online.target
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/share/all-ai/adguard_filters.py
StateDirectory=all-ai-adguard
StateDirectoryMode=0755
UMask=0077
Nice=19
IOSchedulingClass=idle
TimeoutStartSec=40min
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
"""
SCHEDULE = """[Unit]
Description=ALL-AI check age of combined AdGuard filter
[Timer]
OnCalendar=hourly
Persistent=true
[Install]
WantedBy=timers.target
"""


def exceptions(path=None):
    path = path or Path(__file__).with_name("allowlist.txt")
    return ["@@||" + d + "^$important" for d in path.read_text().split()]


def configure(cfg, rules=None):
    """Replace only the original 19 sources; leave unrelated user lists/rules."""
    filters = cfg.get("filters") or []
    ids = {f["id"] for f in filters}
    managed = next((f for f in filters if f["url"] == URL), None)
    keep = [f for f in filters if f["url"] not in SOURCES and f["url"] != URL]
    keep.append(dict(
        enabled=True, url=URL, name="Gabungan 19 List Stabil (Lokal)",
        id=managed["id"] if managed else max(ids | {0}) + 1,
    ))
    cfg["filters"] = keep
    cfg["user_rules"] = list(dict.fromkeys(
        (cfg.get("user_rules") or []) + (exceptions() if rules is None else rules)
    ))
    filtering = cfg.setdefault("filtering", {})
    filtering["filters_update_interval"] = 72
    filtering["filtering_enabled"] = True


def clean(source, target):
    count = 0
    with source.open(encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith(("!", "#", "$", "[")):
                continue
            if "\x00" in line or line.startswith("<") or len(line) > 65536:
                raise ValueError("Respons filter bukan daftar aturan yang valid")
            count += 1
            # Some original sources contain exceptions only (e.g. referral list).
            if not line.startswith("@@"):
                target.write(line + "\n")
    if not count:
        raise ValueError("Sumber filter kosong")


def build(out=OUT, sources=SOURCES, rules=None, force=False):
    if out.is_symlink() or not out.parent.is_dir():
        raise ValueError("Lokasi filter tidak aman")
    if out.is_file() and not force and time.time() - out.stat().st_mtime < INTERVAL:
        return False
    if shutil.disk_usage(out.parent).free < 1280 * MIB:
        raise ValueError("Ruang kosong tidak cukup untuk memperbarui filter")
    with tempfile.TemporaryDirectory(prefix=".build-", dir=out.parent) as tmp:
        folder = Path(tmp)
        raw = folder / "raw"
        source = folder / "source"
        result = folder / "result"
        with raw.open("w", encoding="utf-8") as dest:
            for url in sources:
                if shutil.disk_usage(out.parent).free < 1152 * MIB:
                    raise ValueError("Cadangan disk terlalu rendah")
                sp.run([
                    "/usr/bin/curl", "--fail", "--silent", "--show-error",
                    "--location", "--proto", "=https", "--proto-redir", "=https",
                    "--retry", "2", "--connect-timeout", "15", "--max-time", "90",
                    "--max-filesize", str(32 * MIB), "--output", str(source), url,
                ], check=True, timeout=300)
                clean(source, dest)
                dest.flush()
                source.unlink()
                if raw.stat().st_size > 128 * MIB:
                    raise ValueError("Gabungan filter melampaui batas 128 MiB")
        # Leave room for sorted output and temporary runs, in addition to root reserve.
        if shutil.disk_usage(folder).free < 768 * MIB + 3 * raw.stat().st_size + 64 * MIB:
            raise ValueError("Cadangan eMMC terlalu rendah untuk sort filter")
        with result.open("wb") as dest:
            sp.run(["/usr/bin/sort", "-u", "-S", "16M", "--parallel=1",
                    "-T", str(folder), str(raw)], stdout=dest, check=True,
                   env={**os.environ, "LC_ALL": "C"}, timeout=600)
        raw.unlink()
        with result.open("r", encoding="utf-8") as f:
            count = sum(1 for _ in f)
        if count < 10000:
            raise ValueError("Gabungan terlalu kecil; pertahankan filter lama")
        if out.is_file() and result.stat().st_size < out.stat().st_size // 2:
            raise ValueError("Gabungan turun drastis; pertahankan filter lama")
        with result.open("a", encoding="utf-8") as f:
            for rule in exceptions() if rules is None else rules:
                f.write(rule + "\n")
            f.flush()
            os.fsync(f.fileno())
        result.chmod(0o644)
        os.replace(result, out)
    print("Gabungan filter siap:", count, "aturan unik", flush=True)
    return True


def lease_plan(app, plan, args, raw):
    """Explicit opt-in, matching LAN only; never replace existing leases or enable DHCP."""
    if not getattr(args, "dhcp_leases", False):
        return
    import yaml

    cfg = yaml.safe_load(raw)
    app.need(not cfg.get("dhcp", {}).get("enabled"), "Nonaktifkan DHCP dahulu")
    template = Path(__file__).with_name("adguard-leases.json").read_bytes()
    wanted = json.loads(template)
    app.need(bool(args.subnet), "Subnet LAN tidak terdeteksi")
    net = ipaddress.ip_network(args.subnet)
    app.need(all(ipaddress.ip_address(row["ip"]) in net for row in wanted["leases"]),
             "Reservasi DHCP asli tidak cocok dengan subnet LAN")
    dest = app.AGH.parent / "data" / "leases.json"
    old = app.current(dest)
    if old is not None:
        previous = json.loads(old)
        if previous == wanted:
            return
        app.need(previous.get("version") == 1 and previous.get("leases") == [],
                 "Lease DHCP lama tidak kosong; tidak ditimpa")
    plan.add(dest, template, 0o600, replace=old is not None)


def install(app):
    """Prepare local server and last-good filter before changing AGH YAML."""
    app.localdns.check(app.listeners(), "127.0.0.1", 8181, ("tcp",),
                       "nginx" if SITE.is_file() else None)
    plan = app.Plan()
    plan.add(SITE, NGINX)
    plan.managed(LIB / "adguard_filters.py", Path(__file__).read_bytes(),
                 prior=("e68e0580a23f4e4b107e6e1c3f55f076a790f75df420ede805d9d0e199f1a5af",))
    plan.add(LIB / "allowlist.txt", Path(__file__).with_name("allowlist.txt").read_bytes())
    plan.add("/etc/all-ai/adguard-leases.json",
             Path(__file__).with_name("adguard-leases.json").read_bytes(), 0o600)
    plan.add(app.SYSTEM + SERVICE, UNIT)
    plan.add(app.SYSTEM + TIMER, SCHEDULE)
    plan.checks.append(["nginx", "-t"])
    plan.checks.append(["systemd-analyze", "verify", app.SYSTEM + SERVICE,
                        app.SYSTEM + TIMER])
    tx = plan.commit()
    try:
        app.run("systemctl", "start", SERVICE)
        app.need(OUT.is_file() and OUT.stat().st_size > 0, "Filter lokal belum siap")
        if app.capture("systemctl", "is-active", "nginx", optional=True) == "active":
            if SITE in plan.files:
                app.run("systemctl", "reload", "nginx")
        else:
            app.run("systemctl", "enable", "--now", "nginx")
        app.run("curl", "--fail", "--silent", "--show-error", "--head",
                "--max-time", "10", URL)
        app.run("systemctl", "enable", "--now", TIMER)
    except BaseException:
        if tx:
            app.run("systemctl", "disable", "--now", TIMER)
            app.rollback(tx)
            app.run("systemctl", "daemon-reload")
            if app.capture("systemctl", "is-active", "nginx", optional=True) == "active":
                app.run("systemctl", "reload", "nginx")
        raise


if __name__ == "__main__":
    build()
