"""Root-only, local AdGuard maintenance; no secret in command arguments or logs."""
import base64
import getpass
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import stat
import subprocess
import sys
import tempfile
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emmc_guard
sys.path.pop(0)

ROOT = Path("/etc/all-ai")
CREDENTIAL = ROOT / "adguard-clean.json"
CONFIG = Path("/opt/AdGuardHome/AdGuardHome.yaml")
OPERATIONS = (("querylog_clear", "Query log"), ("stats_reset", "Statistics"),
              ("cache_clear", "DNS cache"))


def read_private(path, limit, private=False):
    if path.resolve() != path:
        raise ValueError("unsafe path")
    for parent in path.parents:
        s = parent.stat()
        if s.st_uid or s.st_mode & 0o022:
            raise PermissionError("unsafe directory")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(stream.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_uid or s.st_nlink != 1
                or s.st_mode & (0o077 if private else 0o022)
                or s.st_size > limit):
            raise PermissionError("unsafe file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file too large")
    return data


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=4)


def verified_storage(pid, cfg):
    # Accept only the standard ALL-AI vendor layout, never a custom work directory.
    base = CONFIG.parent
    proc = Path("/proc") / str(pid)
    if (proc / "exe").resolve(strict=True) != base / "AdGuardHome":
        raise ValueError("unknown executable")
    # AdGuard defaults its own work-dir to the executable directory,
    # independently of the service process cwd. Require exact known flags
    # and corroborate the runtime data location if cwd differs.
    cwd = (proc / "cwd").resolve(strict=True)
    raw = (proc / "cmdline").read_bytes().split(b"\0")
    args = [a.decode() for a in raw[1:] if a]
    allowed = {"-s": "run", "--service": "run", "-c": str(CONFIG),
               "--config": str(CONFIG), "-w": str(base), "--work-dir": str(base)}
    while args:
        arg = args.pop(0)
        if arg in ("--no-check-update", "-v", "--verbose"):
            continue
        key, sep, value = arg.partition("=")
        if not sep:
            if not args:
                raise ValueError("unknown option")
            value = args.pop(0)
        if allowed.get(key) != value:
            raise ValueError("custom runtime paths")
    if cwd != base:
        stats = base / "data" / "stats.db"
        confirmed = False
        for fd in (proc / "fd").iterdir():
            try:
                if fd.readlink() == stats and os.path.samestat(fd.stat(), stats.stat()):
                    confirmed = True
                    break
            except FileNotFoundError:
                continue
        if not confirmed:
            raise ValueError("AdGuard work-dir not corroborated by open stats database")
    for section in ("querylog", "statistics"):
        if (cfg.get(section) or {}).get("dir_path") not in (None, "", str(base / "data")):
            raise ValueError("custom data directory")
    if not emmc_guard.safe(CONFIG) or not emmc_guard.safe_tree(base / "data"):
        raise ValueError("AdGuard data not on verified eMMC")
    # ai-actions has PrivateTmp; compare only the relevant mounts and inode
    # identities instead of requiring identical mount namespaces.
    data = base / "data"
    for path in (CONFIG, data):
        visible = proc / "root" / str(path).lstrip("/")
        if not os.path.samestat(path.stat(), visible.stat()):
            raise ValueError("different service filesystem")
    for point in emmc_guard.mountpoints(proc / "mountinfo"):
        if point != Path("/") and (point == data or point in data.parents
                                   or data in point.parents or point == CONFIG):
            raise ValueError("service data on separate mount")


def endpoint():
    import yaml
    cfg = yaml.safe_load(read_private(CONFIG, 2 * 1024 * 1024))
    if (cfg.get("tls") or {}).get("force_https"):
        raise ValueError("HTTPS required")
    address = cfg.get("http", {}).get("address", "")
    host, sep, port = address.rpartition(":")
    host = host.strip("[]")
    if not sep or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("unknown HTTP endpoint")
    port = int(port)
    if host in ("0.0.0.0", ""):
        host = "127.0.0.1"
    ip = ipaddress.IPv4Address(host)
    assigned = {a["local"] for row in json.loads(command("ip", "-j", "-4", "addr", "show"))
                for a in row.get("addr_info", [])}
    if not ip.is_loopback and str(ip) not in assigned:
        raise ValueError("not a local address")
    for line in command("ss", "-Hltpn").splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        bind, _, number = fields[3].rpartition(":")
        match = re.search(r'\("AdGuardHome",pid=(\d+)', line)
        if (number == str(port) and bind.strip("[]") in (host, "0.0.0.0", "*")
                and match):
            verified_storage(int(match[1]), cfg)
            return host, port
    raise ValueError("AdGuard HTTP listener not verified")


def auth_header(user, password):
    if not isinstance(user, str) or not isinstance(password, str) or not user or ":" in user or not password:
        raise ValueError("invalid credentials")
    return "Basic " + base64.b64encode((user + ":" + password).encode()).decode("ascii")


def api(target, header, method, name):
    if (method, name) not in {("GET", "status"), *(("POST", n) for n, _ in OPERATIONS)}:
        raise ValueError("operation not allowed")
    # Numeric local IP; no proxy, redirect or remote hostname resolution.
    conn = http.client.HTTPConnection(*target, timeout=5)
    try:
        conn.request(method, "/control/" + name,
                     body=b"" if method == "POST" else None,
                     headers={"Authorization": header, "Connection": "close"})
        with conn.getresponse() as response:
            return response.status
    finally:
        conn.close()


def clean():
    if not CONFIG.is_file():
        return ["AdGuard API: tidak terpasang"]
    try:
        creds = json.loads(read_private(CREDENTIAL, 4096, private=True))
        target = endpoint()
        header = auth_header(creds["user"], creds["password"])
        if api(target, header, "GET", "status") != 200:
            return ["AdGuard API: autentikasi gagal; log/statistik dipertahankan"]
    except FileNotFoundError:
        return ["AdGuard API: belum disetel (--setup); log/statistik dipertahankan"]
    except Exception:
        return ["AdGuard API: akses lokal tidak terverifikasi; pembersihan dilewati"]
    result = []
    for name, label in OPERATIONS:
        try:
            if endpoint() != target:
                raise ValueError("endpoint changed")
            status = api(target, header, "POST", name)
            result.append("AdGuard " + label + (": Cleared" if status == 200 else ": gagal (HTTP " + str(status) + ")"))
            if status in (401, 403):
                break
        except Exception:
            result.append("AdGuard " + label + ": gagal")
    return result


def setup():
    if os.geteuid() != 0 or not sys.stdin.isatty():
        raise PermissionError("root terminal required")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    s = ROOT.lstat()
    if ROOT.resolve() != ROOT or not stat.S_ISDIR(s.st_mode) or s.st_uid or stat.S_IMODE(s.st_mode) != 0o700:
        raise PermissionError("unsafe credential directory")
    previous = read_private(CREDENTIAL, 4096, private=True) if os.path.lexists(CREDENTIAL) else None
    target = endpoint()
    user = input("Username admin AdGuard Home: ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Password admin AdGuard Home (tidak tampil): ")
    header = auth_header(user, password)
    if endpoint() != target or api(target, header, "GET", "status") != 200:
        raise ValueError("authentication failed")
    payload = json.dumps({"user": user, "password": password}).encode()
    if len(payload) > 4096:
        raise ValueError("credential too large")
    fd, name = tempfile.mkstemp(prefix=".adguard-clean-", dir=ROOT)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            os.fchmod(stream.fileno(), 0o600)
            stream.flush()
            os.fsync(stream.fileno())
        current = read_private(CREDENTIAL, 4096, private=True) if os.path.lexists(CREDENTIAL) else None
        if current != previous or endpoint() != target:
            raise ValueError("credential or endpoint changed")
        if previous is None:
            os.link(name, CREDENTIAL)
        else:
            os.replace(name, CREDENTIAL)
    finally:
        Path(name).unlink(missing_ok=True)
    print("Kredensial API lokal tersimpan (root 0600). Tidak ada data dihapus saat setup.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] != ["--setup"]:
            raise ValueError("invalid option")
        setup()
    except Exception:
        sys.exit("Setup API AdGuard gagal. Periksa login, listener HTTP lokal dan izin file.")
