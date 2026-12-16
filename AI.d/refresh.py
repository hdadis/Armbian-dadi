"""Bounded local checks and threshold-based APT maintenance on Armbian."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time

MIB = 1024**2
CONFIG = Path("/etc/all-ai/refresh.conf")
CACHE = Path("/var/cache/apt/archives")
INDEX = Path("/var/lib/apt/lists")
STATUS = Path("/run/all-ai-refresh.json")
SERVICES = """unbound AdGuardHome smbd nmbd cups saned.socket avahi-daemon jetdirect
p910nd nginx cloudflared tailscaled armbianbot aria2 ariang mariadb mysql postgresql
ai-monitor ai-aria2 ai-cloudflared shinobi pm2-root""".split()
# Only these services can be explicitly opted into a single start on failure.
RECOVER = {"ai-monitor", "ai-cloudflared", "nginx", "unbound", "AdGuardHome"}
BOUNDS = {
    "interval_hours": (1, 168),
    "min_free_mib": (128, 65536),
    "min_cache_mib": (1, 8192),
    "min_ram_mib": (1, 8192),
    "nginx_log_mib": (1, 8192),
}
FLAGS = {"autoclean", "dns_check", "telegram"}


def parse(text):
    out = {}
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key in out:
            raise ValueError("Baris konfigurasi tidak valid atau ganda")
        if (
            key in BOUNDS
            and value.isdecimal()
            and BOUNDS[key][0] <= int(value) <= BOUNDS[key][1]
        ):
            out[key] = int(value)
        elif key in FLAGS and value in {"yes", "no"}:
            out[key] = value == "yes"
        elif key == "recover":
            units = {v.strip() for v in value.split(",") if v.strip()}
            if not units <= RECOVER:
                raise ValueError("Nama layanan pemulihan ditolak")
            out[key] = units
        else:
            raise ValueError("Kunci atau nilai konfigurasi REFRESH tidak valid")
    if set(out) != set(BOUNDS) | FLAGS | {"recover"}:
        raise ValueError("Konfigurasi REFRESH belum lengkap")
    return out


def config(default=None):
    if not os.path.lexists(CONFIG) and default:
        return parse(default.read_text())
    if CONFIG.resolve() != CONFIG:
        raise ValueError("Symlink konfigurasi ditolak")
    for p in (CONFIG, CONFIG.parent):
        s = p.stat()
        if s.st_uid or s.st_mode & 0o022:
            raise ValueError("Periksa izin REFRESH")
    if not CONFIG.is_file() or CONFIG.stat().st_nlink != 1:
        raise ValueError("Bukan file konfigurasi tunggal")
    return parse(CONFIG.read_text())


def cmd(*args, timeout=10):
    return sp.run(
        args, check=True, stdout=sp.PIPE, stderr=sp.DEVNULL, text=True, timeout=timeout
    ).stdout.strip()


def inventory():
    # One systemd query. Ignore packages with no unit and avoid reading ExecStart.
    names = [n if "." in n else n + ".service" for n in SERVICES]
    result = sp.run(
        [
            "systemctl",
            "show",
            "--property=Id,LoadState,ActiveState,UnitFileState",
            *names,
        ],
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        timeout=15,
        text=True,
    )
    units = {}
    for block in result.stdout.strip().split("\n\n"):
        row = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        name = row.get("Id", "").removesuffix(".service")
        if name in SERVICES and row.get("LoadState") == "loaded":
            units[name] = (row["ActiveState"], row.get("UnitFileState") == "enabled")
    if result.returncode and not units:
        raise RuntimeError("Status systemd tidak tersedia")
    return units


def local_path(path, mounts, tree=False):
    if any(
        m != Path("/")
        and (m == path or m in path.parents or (tree and path in m.parents))
        for m in mounts
    ):
        return False
    return path.resolve() == path


def mounts():
    # No traversal of remote mounts. Mountinfo uses octal escapes.
    paths = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        paths.add(
            Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))
        )
    if Path("/") not in paths:
        raise ValueError("Informasi mount tidak lengkap")
    return paths


def duplicate(base=Path("/")):
    files = [base / "etc/crontab", base / "var/spool/cron/crontabs/root"]
    for directory in ("/etc/cron.d", "/etc/cron.hourly", "/etc/cron.daily"):
        files.extend((base / directory.lstrip("/")).glob("*"))
    for file in files:
        if file.is_file() and any(
            re.search(
                r"cleanup\.sh|clean-stb|ai-refresh|ALL-AI.*refresh",
                line.split("#")[0],
                re.I,
            )
            for line in file.read_text(errors="replace").splitlines()
        ):
            return True
    timers = cmd(
        "systemctl",
        "list-units",
        "--type=timer",
        "--state=active",
        "--no-legend",
        "--plain",
        "--no-pager",
    )
    return any(
        re.search(r"clean-stb|cleanup-stb|all-ai-refresh|^refresh\.timer", line, re.I)
        for line in timers.splitlines()
    )


def cache_large(limit):
    total = 0
    with os.scandir(CACHE) as entries:
        for f in entries:
            if f.name.endswith(".deb") and f.is_file(follow_symlinks=False):
                total += f.stat(follow_symlinks=False).st_blocks * 512
                if total >= limit * MIB:
                    return True
    return False


def clean(cfg, free, points, dry, notes):
    if not cfg["autoclean"] or free >= cfg["min_free_mib"]:
        return
    if not local_path(CACHE, points, True) or not CACHE.is_dir():
        notes.append("Cache APT bukan direktori lokal aman")
        return
    if not cache_large(cfg["min_cache_mib"]):
        return
    if not any(INDEX.glob("*_Packages*")):
        notes.append("Lewati autoclean tanpa indeks APT lokal")
        return
    periodic = cmd(
        "apt-config",
        "shell",
        "Auto",
        "APT::Periodic::AutocleanInterval",
        "Clean",
        "APT::Periodic::CleanInterval",
    )
    if any(v not in ("0", "") for v in re.findall("'([^']*)'", periodic)):
        notes.append("Pembersihan APT berkala sudah diatur")
        return
    opts = [
        "-o",
        f"Dir::Cache::archives={CACHE}",
        "-o",
        "Dir::Cache::pkgcache=",
        "-o",
        "Dir::Cache::srcpkgcache=",
        "autoclean",
    ]
    simulated = cmd("apt-get", "-s", *opts, timeout=45)
    if not any(line.startswith("Del ") for line in simulated.splitlines()):
        return
    if dry:
        notes.append("Rencana autoclean paket usang")
    elif local_path(CACHE, mounts(), True):
        cmd("apt-get", *opts, timeout=75)
        notes.append("Autoclean paket usang selesai")


def probe(name, port):
    try:
        if name == "tailscaled":
            return (
                json.loads(cmd("tailscale", "status", "--json"))["BackendState"]
                == "Running"
            )
        answer = cmd(
            "dig",
            "+time=2",
            "+tries=1",
            "+short",
            "@127.0.0.1",
            "-p",
            str(port),
            "example.org",
            "A",
        )
        return any(
            re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", line)
            for line in answer.splitlines()
        )
    except (OSError, sp.SubprocessError, KeyError, ValueError):
        return False


def dns_ports():
    listening = set()
    for line in cmd("ss", "-Hlun").splitlines():
        # ss with only UDP selected omits the protocol column.
        for token in line.split():
            if token in {
                "127.0.0.1:53",
                "0.0.0.0:53",
                "*:53",
                "127.0.0.1:5335",
                "0.0.0.0:5335",
                "*:5335",
            }:
                listening.add(int(token.rsplit(":", 1)[1]))
    return listening


def check_services(cfg, units, dry, blocked, notes, alerts):
    ports = {"unbound": 5335, "AdGuardHome": 53}
    listening = (
        dns_ports()
        if cfg["dns_check"]
        and any(name in units and units[name][0] == "active" for name in ports)
        else set()
    )
    for name, (state, enabled) in sorted(units.items()):
        if state == "failed":
            if enabled and name in cfg["recover"] and name in RECOVER and not blocked:
                if dry:
                    notes.append("Rencana start " + name)
                else:
                    try:
                        if (
                            cmd(
                                "systemctl",
                                "show",
                                name,
                                "-p",
                                "ActiveState",
                                "--value",
                            )
                            != "failed"
                        ):
                            continue
                        cmd("systemctl", "start", name, timeout=30)
                        if cmd("systemctl", "is-active", name) == "active":
                            notes.append("Pulih " + name)
                            continue
                    except sp.SubprocessError:
                        pass
            alerts.append("Gagal " + name)
        elif state == "active" and (
            name == "tailscaled" or (cfg["dns_check"] and name in ports)
        ):
            if name in ports and ports[name] not in listening:
                notes.append("DNS loopback tidak ditemukan: " + name)
                continue
            if not probe(name, ports.get(name)):
                alerts.append("Periksa koneksi " + name)
        elif enabled and state == "inactive":
            notes.append("Tidak aktif " + name + " (dibiarkan)")


def inspect(cfg, dry):
    notes, alerts = [], []
    units = inventory()
    points = mounts()
    blocked = duplicate()
    if blocked:
        alerts.append("Jadwal REFRESH lain terdeteksi, hanya pantau")
    disk = os.statvfs("/")
    free = disk.f_bavail * disk.f_frsize // MIB
    available = (
        int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1])
        // 1024
    )
    notes.append(f"Root bebas {free} MiB, RAM tersedia {available} MiB")
    notes.append("Unit terdeteksi: " + ", ".join(sorted(units)))
    if free < cfg["min_free_mib"]:
        alerts.append("Ruang root rendah")
    if available < cfg["min_ram_mib"]:
        alerts.append("RAM tersedia rendah")
    if "nginx" in units:
        for filename in ("access.log", "error.log"):
            p = Path("/var/log/nginx") / filename
            if (
                local_path(p, points)
                and p.is_file()
                and p.stat().st_size >= cfg["nginx_log_mib"] * MIB
            ):
                alerts.append("Periksa logrotate Nginx " + filename)
    if "ai-aria2" in units:
        dest = Path("/mnt/External/Downloads/IDM")
        if not any(p in points for p in [dest, dest.parent, dest.parent.parent]):
            alerts.append("Mount unduhan tidak terdeteksi")
    check_services(cfg, units, dry, blocked, notes, alerts)
    if not blocked:
        try:
            clean(cfg, free, points, dry, notes)
        except (OSError, sp.SubprocessError):
            alerts.append("Pemeriksaan atau autoclean APT gagal")

    return notes, alerts


def publish(cfg, alerts):
    # Volatile, fixed messages only. No addresses, usernames or secrets.
    with tempfile.NamedTemporaryFile(dir=STATUS.parent, mode="w", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(
                dict(when=time.monotonic(), notify=cfg["telegram"], alerts=alerts), f
            )
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.replace(tmp, STATUS)
        finally:
            tmp.unlink(missing_ok=True)


def due(last, now, hours):
    elapsed = now - last.get("when", now - hours * 3600)
    return elapsed < 0 or elapsed >= hours * 3600 - 300


LOCK = Path("/run/all-ai.lock")


@contextmanager
def exclusive():
    if os.geteuid() != 0:
        raise PermissionError
    fd = os.open(LOCK, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def manual(dry=False):
    with exclusive():
        notes, alerts = inspect(config(), dry)
        return "\n".join(
            [
                "Simulasi REFRESH" if dry else "REFRESH",
                *notes,
                *("Peringatan: " + item for item in alerts),
            ]
        )


def scheduled():
    try:
        with exclusive():
            cfg = config()
            last = {}
            if STATUS.is_file():
                last = json.loads(STATUS.read_text())
                if not due(last, time.monotonic(), cfg["interval_hours"]):
                    return
            _, alerts = inspect(cfg, False)
            publish(cfg, alerts)
            if alerts and alerts != last.get("alerts"):
                print(*alerts, sep="\n")
    except BlockingIOError:
        return


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    try:
        if sys.argv[1:] in (["--manual"], ["--manual", "--dry-run"]):
            print(manual("--dry-run" in sys.argv))
        elif len(sys.argv) == 1:
            scheduled()
        else:
            sys.exit(2)
    except BlockingIOError:
        sys.exit("ALL-AI sedang bekerja. Coba lagi nanti.")
    except Exception as e:
        sys.exit("REFRESH gagal: " + type(e).__name__)
