"""Bounded local checks and threshold-based APT maintenance on Armbian."""

from contextlib import contextmanager
import fcntl
import http.client
import ipaddress
import hashlib
import stat
import shutil
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import telemetry
import emmc_guard

sys.path.pop(0)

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
    "ram_pct": (1, 20),
    "temp_warn_c": (45, 95),
    "temp_high_c": (46, 100),
    "disk_pct": (1, 30),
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
    out.setdefault("ram_pct", 15)
    out.setdefault("temp_warn_c", 75)
    out.setdefault("temp_high_c", 80)
    if out["temp_warn_c"] >= out["temp_high_c"]:
        raise ValueError("Ambang suhu awal harus di bawah ambang tinggi")
    out.setdefault("disk_pct", 10)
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


def legacy_cron(base=Path("/")):
    files = [base / "etc/crontab", base / "var/spool/cron/crontabs/root"]
    for directory in (
        "/etc/cron.d",
        "/etc/cron.hourly",
        "/etc/cron.daily",
        "/etc/cron.weekly",
        "/etc/cron.monthly",
    ):
        files.extend((base / directory.lstrip("/")).glob("*"))
    for file in files:
        if file.is_file() and any(
            re.search(
                r"cleanup\.sh|clean-stb|cleanup-stb|ai-full-clean|ai-refresh|ai-health|ALL-AI.*refresh|(?:^|[\s/])refresh(?:\.sh|\.py)?(?:[\s;&|>]|$)",
                line.split("#")[0],
                re.I,
            )
            for line in file.read_text(errors="replace").splitlines()
        ):
            yield file


TIMER_TIMEOUT = 30


class ScheduleUnavailable(ValueError):
    """An incomplete inventory must never be interpreted as an empty one."""


def legacy_timers():
    found = set()
    for args in [
        ["list-units", "--state=active,activating,waiting"],
        ["list-unit-files", "--state=enabled,enabled-runtime"],
    ]:
        try:
            timers = cmd(
                "systemctl",
                *args,
                "--type=timer",
                "--no-legend",
                "--plain",
                "--no-pager",
                timeout=TIMER_TIMEOUT,
            )
        except sp.TimeoutExpired as exc:
            raise ScheduleUnavailable(
                f"Inventaris timer systemctl {args[0]} melewati {TIMER_TIMEOUT} detik"
            ) from exc
        except (OSError, sp.SubprocessError, UnicodeError) as exc:
            raise ScheduleUnavailable(
                f"Inventaris timer systemctl {args[0]} gagal"
            ) from exc
        for line in timers.splitlines():
            name = line.strip().split()[0] if line.strip() else ""
            if name not in ("ai-refresh.timer", "ai-health.timer", "ai-full-clean.timer") and re.search(
                r"clean-stb|cleanup-stb|^(?:(?:all-ai|ai|stb)[-_.])?(?:refresh|full-clean)(?:[._-]|$)",
                name,
                re.I,
            ):
                found.add(name)
    return found


def duplicate(base=Path("/")):
    return any(legacy_cron(base)) or bool(legacy_timers())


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
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import storage_policy as policy
    finally:
        sys.path.pop(0)
    if not emmc_guard.safe(CACHE, tree=True) or not emmc_guard.safe(INDEX, tree=True):
        notes.append("Cache APT bukan direktori lokal aman")
        return
    if not cache_large(cfg["min_cache_mib"]):
        return
    index = policy.package_index()
    if not index:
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
        "-o", f"Dir::State::lists={INDEX}",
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
    else:
        candidates = {tuple(parts[1:3]) for line in simulated.splitlines()
                      if (parts := line.split()) and parts[0] == "Del" and len(parts) >= 3}
        if candidates and index == policy.package_index():
            policy.clean_archives(candidates, index)
            notes.append("Autoclean paket usang selesai")
        else:
            notes.append("Autoclean dilewati: kandidat atau indeks APT berubah")


def probe(name, port, host="127.0.0.1", timeout=4):
    try:
        if name == "tailscaled":
            return (
                json.loads(cmd("tailscale", "status", "--json", timeout=4))[
                    "BackendState"
                ]
                == "Running"
            )
        answer = cmd(
            "dig",
            "+time=2",
            "+tries=1",
            "+short",
            "@" + host,
            "-p",
            str(port),
            "example.org",
            "A",
            timeout=timeout,
        )
        return any(
            re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", line)
            for line in answer.splitlines()
        )
    except (OSError, sp.SubprocessError, KeyError, ValueError):
        return False


def dns_ports(timeout=10):
    # Use kernel-reported local listeners, never a configured remote resolver.
    listening = {}
    for line in cmd("ss", "-Hlunp", timeout=timeout).splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        host, sep, port = fields[3].rpartition(":")
        if not sep or port not in {"53", "5335"}:
            continue
        host = host.strip("[]")
        if host in {"*", "0.0.0.0", "::"}:
            host = "::1" if host == "::" else "127.0.0.1"
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            continue
        if address.is_unspecified or address.is_multicast or address.is_link_local:
            continue
        if port == "53" and re.search(r'\("AdGuardHome",pid=\d+', line):
            name = "AdGuardHome"
        elif port == "5335" and address.is_loopback:
            name = "unbound"
        else:
            continue
        listening.setdefault(name, set()).add(str(address))
    return {name: sorted(hosts, key=lambda h: (not ipaddress.ip_address(h).is_loopback,
                                              ipaddress.ip_address(h).version, h))
            for name, hosts in listening.items()}


def pm2_camera():
    # Read existing process metadata only; invoking pm2 can spawn a daemon.
    base = Path("/root/.pm2")
    try:
        daemon = int((base / "pm2.pid").read_text().strip())
        proc = Path("/proc") / str(daemon)
        if daemon <= 1 or proc.stat().st_uid != 0 or b"PM2" not in (proc / "cmdline").read_bytes():
            return False
        for file in (base / "pids").glob("camera-*.pid"):
            try:
                pid = int(file.read_text().strip())
                child = Path("/proc") / str(pid)
                if pid <= 1 or child.stat().st_uid != 0:
                    continue
                status = (child / "status").read_text()
                if (re.search(r"(?m)^PPid:\s+" + str(daemon) + r"$", status)
                        and re.search(r"(?m)^State:\s+[^ZX]", status)
                        and (child / "cwd").resolve() == Path("/home/Shinobi")):
                    return True
            except (OSError, ValueError):
                continue
    except (OSError, ValueError):
        pass
    return False


def cctv_mount():
    external = Path("/mnt/External")
    source = external / "Shinobi/videos"
    target = Path("/home/Shinobi/videos")
    try:
        return (external.is_mount() and target.is_mount()
                and source.resolve() == source and target.resolve() == target
                and source.stat().st_dev != Path("/").stat().st_dev
                and os.path.samestat(source.stat(), target.stat()))
    except OSError:
        return False


def http_probe():
    # Only our own loopback sites. No forwarding, redirects or response bodies.
    found = False
    for path in Path("/etc/nginx/conf.d").glob("all-ai-*.conf"):
        if path.is_symlink() or path.stat().st_size > 16384:
            continue
        match = re.search(
            r"(?m)^\s*listen 127\.0\.0\.1:(6880|8085|8282);", path.read_text()
        )
        if not match:
            continue
        found = True
        conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=2)
        try:
            conn.request("HEAD", "/")
            if not 200 <= conn.getresponse().status < 400:
                return False
        finally:
            conn.close()
    return True if found else None


def functional(name):
    try:
        if name == "nginx":
            return http_probe()
        if name == "cups" and shutil.which("lpstat"):
            return "scheduler is running" in cmd(
                "lpstat", "-h", "localhost:631", "-r", timeout=3
            )
        if name == "smbd" and shutil.which("smbcontrol"):
            return (
                "pong"
                in cmd("smbcontrol", "-t", "2", "smbd", "ping", timeout=3).lower()
            )
        if name == "ai-monitor":
            pid = cmd(
                "systemctl", "show", "ai-monitor", "-p", "MainPID", "--value", timeout=3
            )
            path = Path("/run/ai-monitor/ready")
            if not pid.isdecimal() or pid == "0":
                return False
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                return (
                    stat.S_ISREG(os.fstat(fd).st_mode)
                    and os.read(fd, 20) == pid.encode()
                )
            finally:
                os.close(fd)
    except (OSError, sp.SubprocessError, http.client.HTTPException, ValueError):
        return False


def write_state(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


RECOVERY = Path("/run/all-ai-recovery.json")
COOLDOWN = 3600
WINDOW = 86400


def recover(name, dry, notes):
    now = time.monotonic()
    history = json.loads(RECOVERY.read_text()) if RECOVERY.exists() else {}
    times = [t for t in history.get(name, []) if now - t < WINDOW]
    if len(times) >= 2 or (times and now - times[-1] < COOLDOWN):
        notes.append("Pemulihan ditunda " + name + " (cooldown/batas harian)")
        return None
    if dry:
        notes.append("Rencana start " + name)
        return False
    try:
        state = cmd(
            "systemctl",
            "show",
            name,
            "-p",
            "ActiveState,UnitFileState,Result,ExecMainStatus",
            "--no-pager",
            timeout=4,
        )
        values = dict(line.split("=", 1) for line in state.splitlines() if "=" in line)
        if (
            values.get("ActiveState") != "failed"
            or values.get("UnitFileState") != "enabled"
            or values.get("Result") == "start-limit-hit"
            or values.get("ExecMainStatus") == "78"
        ):
            notes.append("Start dibatalkan " + name)
            return None
        # Persist the attempt before starting, including failures/timeouts.
        history[name] = times + [now]
        write_state(RECOVERY, history)
        cmd("systemctl", "start", name, timeout=12)
        if cmd("systemctl", "is-active", name, timeout=3) == "active":
            notes.append("Pulih " + name)
            return True
    except (OSError, sp.SubprocessError):
        pass
    notes.append("Start gagal " + name)
    return False


def check_services(cfg, units, dry, blocked, notes, alerts):
    ports = {"unbound": 5335, "AdGuardHome": 53}
    listening = {}
    if cfg["dns_check"] and any(
        name in units and units[name][0] == "active" for name in ports
    ):
        try:
            listening = dns_ports()
        except (OSError, ValueError, sp.SubprocessError):
            alerts.append("Pemeriksaan port DNS gagal")
    started = False
    for name, (state, enabled) in sorted(units.items()):
        if state == "failed":
            if (
                enabled
                and name in cfg["recover"]
                and name in RECOVER
                and not blocked
                and not started
            ):
                outcome = recover(name, dry, notes)
                started = outcome is not None
                if outcome:
                    continue
            alerts.append("Gagal " + name)
        elif state == "active":
            if name == "tailscaled" or (cfg["dns_check"] and name in ports):
                if name in ports:
                    hosts = listening.get(name, [])
                    if not hosts:
                        alerts.append("DNS lokal tidak ditemukan: " + name)
                        continue
                    ok = any(probe(name, ports[name], host) for host in hosts[:2])
                else:
                    ok = probe(name, None)
            else:
                ok = functional(name)
            if ok is False:
                alerts.append("Periksa fungsi " + name)
            elif ok is True:
                notes.append("Respons OK " + name)
        elif enabled and state == "inactive":
            if name != "pm2-root":
                notes.append("Tidak aktif " + name + " (dibiarkan)")
    if "pm2-root" in units or "shinobi" in units:
        if pm2_camera():
            notes.append("Shinobi camera: proses PM2 terdeteksi")
            if units.get("pm2-root", ("", False))[0] == "inactive":
                notes.append("PM2 berjalan di luar unit systemd")
        elif "pm2-root" in units:
            alerts.append("Shinobi camera belum terverifikasi melalui PID PM2")
        if cctv_mount():
            notes.append("Mount rekaman Shinobi OK")
        else:
            alerts.append("Mount rekaman Shinobi tidak terverifikasi; jangan mulai kamera")


LOGDIR = Path("/var/log/all-ai")
RULE = Path("/usr/local/share/all-ai/refresh.logrotate")


def rotate(points, dry, notes):
    # Only eMMC: /var/log on ZRAM or external storage is left untouched.
    if not emmc_guard.safe(LOGDIR, tree=True) or not emmc_guard.safe(RULE):
        notes.append("Log ALL-AI dilewati: bukan eMMC terverifikasi")
        return
    logpoints = points
    if telemetry.zram_log():
        notes.append("Log ZRAM dilewati: bukan eMMC")
        return
    if not local_path(LOGDIR, logpoints, True) or not local_path(RULE, points):
        notes.append("Log ALL-AI dilewati pada mount terpisah atau symlink")
        return
    if not RULE.is_file() or not shutil.which("logrotate"):
        notes.append("Aturan logrotate ALL-AI atau paket belum terpasang")
        return
    for path in (RULE, LOGDIR.parent, LOGDIR):
        if path.exists() and (path.stat().st_uid or path.stat().st_mode & 0o022):
            raise PermissionError
    if LOGDIR.exists() and (not LOGDIR.is_dir() or LOGDIR.stat().st_mode & 0o077):
        raise PermissionError
    if (
        hashlib.sha256(RULE.read_bytes()).hexdigest()
        != "a2cc5505b326298ae74e7fac5ea1924b33f32fcef9f959d30021b65579f080ae"
    ):
        raise PermissionError
    marker = LOGDIR / ".refresh"
    if LOGDIR.exists() and (
        marker.is_symlink()
        or not marker.is_file()
        or marker.read_bytes() != b"ALL-AI REFRESH\n"
    ):
        raise PermissionError
    logfile = LOGDIR / "maintenance.log"
    state = LOGDIR / "rotation.state"
    for path in [
        logfile,
        state,
        *(LOGDIR / f"maintenance.log.{n}" for n in range(1, 6)),
    ]:
        if path.is_symlink() or (
            path.exists()
            and (
                not path.is_file()
                or path.stat().st_nlink != 1
                or path.stat().st_uid
                or path.stat().st_mode & 0o077
            )
        ):
            raise PermissionError
    if dry:
        cmd("logrotate", "--debug", "-s", "/dev/null", str(RULE), timeout=5)
        notes.append("Simulasi logrotate ALL-AI")
        return
    changes = [
        s
        for s in notes
        if s.startswith(("Pulih ", "Start gagal ", "Autoclean paket usang selesai"))
    ]
    if changes:
        if not LOGDIR.exists():
            LOGDIR.mkdir(mode=0o700)
            marker.write_bytes(b"ALL-AI REFRESH\n")
        fd = os.open(
            logfile, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "a") as f:
            print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *changes, file=f)
    if logfile.exists() and logfile.stat().st_size >= 256 * 1024:
        cmd("logrotate", "-s", str(state), str(RULE), timeout=8)
        notes.append("Logrotate ALL-AI selesai")


def low_priority():
    # Only adjust this short-lived worker. Never change a monitored process.
    try:
        if os.getpriority(os.PRIO_PROCESS, 0) < 15:
            os.setpriority(os.PRIO_PROCESS, 0, 15)
        if shutil.which("ionice"):
            cmd("ionice", "-c", "3", "-p", str(os.getpid()), timeout=2)
    except (OSError, sp.SubprocessError):
        pass


# arp-scan 1.9.x reads this six-hex-prefix database on demand.
OUI = Path("/usr/share/arp-scan/ieee-oui.txt")
OUI_ATTEMPT = Path("/var/lib/all-ai-oui-attempt")
OUI_URL = "https://raw.githubusercontent.com/royhills/arp-scan/master/ieee-oui.txt"
OUI_PERIOD = 30 * 86400
OUI_RETRY = 86400


def valid_oui(path):
    if not 300000 <= path.stat().st_size <= 8 * MIB:
        return False
    prefixes = set()
    with path.open(encoding="utf-8", errors="strict") as stream:
        for line in stream:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = re.fullmatch(r"([0-9a-fA-F]{6})[ \t]+([^\x00-\x1f].*)", line)
            if not match:
                return False
            prefixes.add(match[1].upper())
    return len(prefixes) >= 20000


def update_oui(dry, notes, alerts):
    # No work on machines without arp-scan; no network requests on dry-run.
    if not shutil.which("arp-scan") or not OUI.is_file():
        return
    now = time.time()
    try:
        if not all(emmc_guard.safe(p) for p in (OUI, OUI.parent, OUI_ATTEMPT)):
            alerts.append("Database Brand dilewati: bukan eMMC terverifikasi")
            return
        for path in (OUI, OUI.parent, OUI_ATTEMPT.parent):
            attrs = path.stat()
            if path.resolve() != path or attrs.st_uid or attrs.st_mode & 0o022:
                raise PermissionError("OUI path not trusted")
        if OUI.stat().st_nlink != 1:
            raise PermissionError("OUI database linked")
        if now - OUI.stat().st_mtime < OUI_PERIOD:
            return
        if os.path.lexists(OUI_ATTEMPT):
            attrs = OUI_ATTEMPT.lstat()
            if (not stat.S_ISREG(attrs.st_mode) or attrs.st_uid
                    or attrs.st_mode & 0o022 or attrs.st_nlink != 1):
                raise PermissionError("OUI attempt state not trusted")
            if now - attrs.st_mtime < OUI_RETRY:
                return
        if dry:
            notes.append("Rencana pembaruan database Brand (30 hari)")
            return
        # Skip rather than compete for the last RAM/disk during install.
        mem = Path("/proc/meminfo").read_text()
        match = re.search(r"(?m)^MemAvailable:\s+(\d+)", mem)
        if not match or int(match[1]) < 128 * 1024 or shutil.disk_usage(OUI.parent).free < 256 * MIB:
            notes.append("Pembaruan Brand ditunda karena RAM atau disk")
            return
        if not shutil.which("curl"):
            return
        write_state(OUI_ATTEMPT, {"attempt": now})
        fd, filename = tempfile.mkstemp(prefix=".oui-", dir=OUI.parent)
        os.close(fd)
        tmp = Path(filename)
        try:
            cmd("curl", "-q", "--proto", "=https", "--proto-redir", "=https",
                "-fsSL", "--connect-timeout", "8", "--max-time", "30",
                "--max-filesize", str(8 * MIB), "-o", str(tmp), OUI_URL, timeout=35)
            if not valid_oui(tmp):
                raise ValueError("OUI validation")
            tmp.chmod(0o644)
            os.replace(tmp, OUI)
            notes.append("Database Brand diperbarui")
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, ValueError, sp.SubprocessError):
        alerts.append("Pembaruan database Brand gagal; database lama dipertahankan")


def inspect(cfg, dry, light=False):
    notes, alerts = [], []
    units = inventory()
    points = mounts()
    try:
        blocked = duplicate()
    except (ScheduleUnavailable, OSError, UnicodeError) as exc:
        blocked = True
        alerts.append(f"{exc}, hanya pantau")
    else:
        if blocked:
            alerts.append("Jadwal REFRESH lain terdeteksi, hanya pantau")
    free = telemetry.sample(cfg, notes, alerts, light)
    notes.append("Unit terdeteksi: " + ", ".join(sorted(units)))
    if not light and "nginx" in units:
        zram = telemetry.zram_log()
        logpoints = points - {Path("/var/log")} if zram else points
        threshold = min(cfg["nginx_log_mib"], 5) if zram else cfg["nginx_log_mib"]
        for filename in ("access.log", "error.log"):
            p = Path("/var/log/nginx") / filename
            if (
                local_path(p, logpoints)
                and p.is_file()
                and p.stat().st_size >= threshold * MIB
            ):
                alerts.append("Periksa logrotate Nginx " + filename)
    if "ai-aria2" in units:
        dest = Path("/mnt/External/Downloads/IDM")
        if not any(p in points for p in [dest, dest.parent, dest.parent.parent]):
            alerts.append("Mount unduhan tidak terdeteksi")
    check_services(cfg, units, dry, blocked, notes, alerts)
    if not blocked and not light:
        update_oui(dry, notes, alerts)
        try:
            clean(cfg, free, points, dry, notes)
        except (OSError, ValueError, sp.SubprocessError):
            alerts.append("Pemeriksaan atau autoclean APT gagal")

        try:
            rotate(points, dry, notes)
        except (OSError, sp.SubprocessError):
            alerts.append("Logrotate ALL-AI gagal atau jalur tidak aman")
    return notes, alerts, blocked


def publish(cfg, alerts):
    write_state(
        STATUS,
        dict(when=time.monotonic(), notify=cfg["telegram"], alerts=alerts),
        0o644,
    )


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


def manual(dry=False, full=False, after=None):
    with exclusive():
        low_priority()
        notes, alerts, blocked = inspect(config(), dry)
        if full and not blocked:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            try:
                import storage_policy
                storage_policy.full_cleanup(dry, notes, alerts)
            finally:
                sys.path.pop(0)
        if after is not None and not dry and not blocked:
            notes.extend(("", "Pembersihan aplikasi:", *after().splitlines()))
        return "\n".join(
            [
                ("Simulasi REFRESH" if dry else "REFRESH") + (" FULL" if full else ""),
                *notes,
                *("Peringatan: " + item for item in alerts),
            ]
        )


HEALTH = Path("/run/all-ai-health.json")
LAST = Path("/run/all-ai-maintenance.json")



def boot_check():
    # ai-health.timer runs 2 minutes after activation. Only recover once per boot.
    report = Path("/run/all-ai-boot.txt")
    if report.exists():
        return
    issues, started = [], []
    def run(*args):
        try:
            return sp.run(args, stdout=sp.PIPE, stderr=sp.DEVNULL, text=True, timeout=3)
        except (OSError, sp.TimeoutExpired):
            return sp.CompletedProcess(args, 1, "")
    def ok(*args):
        return run(*args).returncode == 0
    def mounted(path):
        return ok("mountpoint", "-q", path)
    def recover(unit):
        if "." not in unit:
            unit += ".service"
        if not ok("systemctl", "is-enabled", "--quiet", unit):
            return
        state = run("systemctl", "is-active", unit).stdout.strip()
        if state not in ("failed", "inactive"):
            return
        if unit == "ai-monitor.service" and run("systemctl","show","-p","ExecMainStatus","--value",unit).stdout.strip()=="78":
            issues.append("konflik Telegram")
            return
        if ok("systemctl", "start", "--no-block", unit):
            started.append(unit)
        else:
            issues.append(unit)
    for u in ("unbound", "AdGuardHome", "nginx", "smbd", "cups", "avahi-daemon",
              "saned.socket", "tailscaled", "ai-actions.path", "ai-monitor",
              "ai-refresh.timer", "ai-full-clean.timer", "ai-adguard-filter.timer",
              "movie-auth", "movie-search.socket", "movie-duta.timer",
              "layar.timer", "layar.path", "layar-tv"):
        recover(u)
    for u in ("ai-cloudflared", "cloudflared"):
        if ok("systemctl","is-active","--quiet",u):
            break
    else:
        for u in ("ai-cloudflared", "cloudflared"):
            if ok("systemctl","is-enabled","--quiet",u):
                recover(u)
                break
    drive = "/mnt/External"
    if not mounted(drive) and ok("systemctl","is-failed","--quiet","ai-drives@boot.service"):
        recover("ai-drives@boot.service")
    if mounted(drive):
        recover("ai-aria2")
    else:
        issues.append("HDD belum terpasang")
    if Path("/home/Shinobi").is_dir():
        videos = "/home/Shinobi/videos"
        if (mounted(drive) and mounted(videos) and
            ok("test", videos, "-ef", drive + "/Shinobi/videos")):
            recover("mariadb")
            for u in ("shinobi","pm2-root"):
                if ok("systemctl","is-active","--quiet",u):
                    break
            else:
                for u in ("shinobi","pm2-root"):
                    if ok("systemctl","is-enabled","--quiet",u):
                        recover(u)
                        break
        else:
            issues.append("CCTV: periksa mount rekaman")
    for cmd in ("curl","ffmpeg","mocp","speedtest","scanimage"):
        if not shutil.which(cmd):
            issues.append(cmd)
    for _ in range(3):
        if ok("getent","ahostsv4","api.telegram.org"):
            break
        time.sleep(1)
    else:
        issues.append("DNS Telegram")
    if started:
        time.sleep(3)
    for u in started:
        if not ok("systemctl","is-active","--quiet",u):
            issues.append(u)
    for label, port in (("NES",8085),("AriaNg",6880),("Movie",8096),("Filter",8181)):
        if not run("ss","-H","-ltn","sport","=",str(port)).stdout.strip():
            issues.append(label+" port "+str(port))
    text = "STB · pemeriksaan boot\nDiminta mulai: " + (", ".join(started) or "tidak ada")
    text += "\nPerlu diperiksa: " + (", ".join(issues) or "tidak ada")
    with tempfile.NamedTemporaryFile(mode="w",dir="/run",delete=False) as f:
        f.write(text)
        os.fchmod(f.fileno(),0o644)
    os.replace(f.name, report)

def scheduled(light=False):
    try:
        with exclusive():
            cfg = config()
            last = json.loads(LAST.read_text()) if LAST.exists() else {}
            prior = json.loads(STATUS.read_text()) if STATUS.exists() else {}
            if light:
                notes, alerts, _ = inspect(cfg, False, light=True)
                write_state(
                    HEALTH, dict(when=time.monotonic(), notes=notes, alerts=alerts)
                )
                alerts = list(dict.fromkeys([*alerts, *last.get("maintenance", [])]))
            else:
                if not due(last, time.monotonic(), cfg["interval_hours"]):
                    return
                notes, alerts, _ = inspect(cfg, False)
                maintenance = [
                    a
                    for a in alerts
                    if a.startswith(
                        (
                            "Pemeriksaan atau autoclean",
                            "Logrotate",
                            "Periksa logrotate",
                            "Ruang eksternal",
                            "Suhu HDD",
                            "Periksa umur eMMC",
                            "Kapasitas eksternal",
                        )
                    )
                ]
                write_state(
                    LAST,
                    dict(
                        when=time.monotonic(),
                        maintenance=maintenance,
                        notes=notes,
                        alerts=alerts,
                    ),
                )
            publish(cfg, alerts)
            if alerts and alerts != prior.get("alerts"):
                print(*alerts, sep="\n")
    except BlockingIOError:
        return


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    try:
        if sys.argv[1:] in (["--manual"], ["--manual", "--dry-run"],
                            ["--manual", "--full"], ["--manual", "--full", "--dry-run"]):
            print(manual("--dry-run" in sys.argv, full="--full" in sys.argv))
        elif sys.argv[1:] == ["--health"]:
            try:
                boot_check()
            except Exception as exc:
                print("Pemeriksaan boot gagal", type(exc).__name__)
            scheduled(light=True)
        elif len(sys.argv) == 1:
            scheduled()
        else:
            sys.exit(2)
    except BlockingIOError:
        sys.exit("ALL-AI sedang bekerja. Coba lagi nanti.")
    except Exception as e:
        sys.exit("REFRESH gagal: " + type(e).__name__)
