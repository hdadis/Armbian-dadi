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
import adguard_clean
import storage_policy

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


CUSTOM_DEVICES = {
    "192.168.18.1": "Iconnet Router",
    "c0:e3:fb:1a:e5:7f": "Iconnet",
    "74:51:ba:0f:2e:e1": "Armbian",
    "fc:9d:05:38:0a:2e": "MSI Mini PC",
    "78:53:33:43:29:dc": "Xiaomi TV",
    "58:20:71:ec:8a:28": "Samsung Dadi",
    "c8:90:8a:71:ce:eb": "Samsung Ika",
    "e8:a7:2f:0a:03:3e": "XBOX",
    "7c:70:db:2b:35:b3": "Dell Ika",
    "4c:bb:6f:5b:64:bc": "Infinix Ayel",
    "ac:a7:f1:33:3c:4e": "TAPO Living Room",
    "f0:a7:31:36:78:db": "TAPO Kitchen",
    "30:de:4b:a8:4d:44": "TAPO Kamar Ayel",
    "30:de:4b:a8:55:5f": "TAPO Parkir",
    "98:25:4a:cc:15:07": "TAPO Vaccum",
    "30:de:4b:81:67:95": "TAPO Fish",
    "38:2c:e5:0e:52:f5": "Plug HawHaw",
    "8c:87:d0:19:e9:7d": "Makan Sula",
    "3c:97:0e:e8:b6:7a": "ZimaOS",
    "00:15:18:01:81:31": "HG680P / STB",
    "cc:4d:75:96:b3:b8": "Air Purifier",
    "9c:6b:00:15:1e:2f": "PC",
    "58:85:e9:71:05:cf": "Realme Dadi",
    "94:83:c4:2c:ae:7c": "GL-MT3000",
    "44:46:87:80:6c:b1": "Realme Ika",
    "d8:5d:e2:e6:c6:d1": "Laptop Ika",
    "40:f0:2f:d5:f8:81": "Laptop Lenovo",
    "30:8d:99:15:09:0e": "Laptop Hp",
    "d0:03:df:11:7a:b5": "Tv Samsung",
    "74:23:44:e4:6e:86": "MI 5",
    "10:27:f5:44:60:c0": "TP-LINK USB",
    "c4:23:60:99:fb:5b": "Asus Dadi",
    "ca:6d:02:81:16:c7": "CasaOS",
    "50:e4:78:07:4a:10": "Xiaomi TV 2",
    "e0:51:d8:18:ce:f8": "Mini PC",
    "10:2c:6b:7b:77:90": "AKARI AX512",
    "48:88:ca:69:3d:b2": "Lenovo K450",
    "50:0f:f5:90:7e:a8": "Tenda",
}


AGH_CONFIG = Path("/opt/AdGuardHome/AdGuardHome.yaml")


def adguard_names(path=None):
    """Read only device identity fields; never return credentials or other config."""
    path = AGH_CONFIG if path is None else path
    macs, ips = {}, {}
    try:
        import yaml
        if path.resolve() != path:
            return macs, ips
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
                return macs, ips
            raw = stream.read(2**20 + 1)
        if len(raw) > 2**20:
            return macs, ips
        cfg = yaml.safe_load(raw)
        if not isinstance(cfg, dict):
            return macs, ips
        def add(identifier, name):
            if not isinstance(identifier, str) or not isinstance(name, str):
                return
            name = " ".join(name.split())[:80]
            if not name:
                return
            key = identifier.lower().replace("-", ":")
            if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", key):
                macs[key] = name
            else:
                try:
                    ips[str(ipaddress.ip_address(identifier))] = name
                except ValueError:
                    pass
        dhcp = cfg.get("dhcp") or {}
        if isinstance(dhcp, dict):
            for row in dhcp.get("static_leases") or []:
                if isinstance(row, dict):
                    add(row.get("mac"), row.get("hostname"))
                    add(row.get("ip"), row.get("hostname"))
        clients = cfg.get("clients") or {}
        if isinstance(clients, dict):
            for row in clients.get("persistent") or []:
                if isinstance(row, dict) and isinstance(row.get("ids"), list):
                    for ident in row["ids"]:
                        add(ident, row.get("name"))
    except (OSError, ImportError, ValueError, TypeError, RecursionError):
        return {}, {}
    except Exception:
        # A malformed YAML document must not prevent the device scan.
        return {}, {}
    return macs, ips


def device_name(ip, mac, fallback, names):
    macs, ips = names
    return (macs.get(mac.lower()) or ips.get(str(ip))
            or CUSTOM_DEVICES.get(mac.lower()) or CUSTOM_DEVICES.get(str(ip))
            or fallback)


def short_brand(vendor):
    aliases = (
        (r"\bhuawei\b", "Huawei"), (r"\bxiaomi\b", "Xiaomi"),
        (r"\btp[ -]?link\b", "TP-Link"), (r"\bsamsung\b", "Samsung"),
        (r"^apple\b", "Apple"), (r"\bmicro[ -]star\b|^msi\b", "MSI"),
        (r"\basustek\b|^asus\b", "ASUS"), (r"\binfinix\b", "Infinix"),
        (r"\boppo\b", "OPPO"), (r"\bvivo\b", "vivo"),
        (r"\brealme\b", "realme"), (r"\blenovo\b", "Lenovo"),
    )
    for pattern, brand in aliases:
        if re.search(pattern, vendor, re.I):
            return brand
    return vendor


def scan_devices():
    """One bounded ARP scan on the directly connected private LAN."""
    try:
        links = json.loads(sp.check_output(
            ["/usr/sbin/ip", "-j", "-4", "addr", "show"], text=True, timeout=5))
        routes = json.loads(sp.check_output(
            ["/usr/sbin/ip", "-j", "-4", "route", "show", "default"], text=True, timeout=5))
        choices = []
        for link in links:
            name = link["ifname"]
            flags = set(link.get("flags", []))
            # ip -j -4 addr can omit link_type on older iproute2.
            ethernet = link.get("link_type") == "ether" or (
                link.get("link_type") is None and "BROADCAST" in flags
                and not flags.intersection({"LOOPBACK", "POINTOPOINT", "NOARP"}))
            if (not ethernet or "UP" not in flags
                    or link.get("operstate") == "DOWN"
                    or not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
                    or re.match(r"^(docker|veth|br-|virbr|tailscale|tun|tap|wg|zt)", name)):
                continue
            for row in link["addr_info"]:
                if row.get("scope") != "global":
                    continue
                address = ipaddress.IPv4Interface(f"{row['local']}/{row['prefixlen']}")
                net = address.network
                if net.num_addresses > 1024 or not any(net.subnet_of(ipaddress.IPv4Network(n))
                        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
                    continue
                metric = min((int(route.get("metric", 0)) for route in routes
                              if route.get("dev") == name), default=2**32)
                choices.append((metric, name, str(net)))
        if not choices:
            return None
        _, interface, network = min(choices)
        output = sp.check_output(
            ["/usr/sbin/arp-scan", "--interface=" + interface, "--retry=2", network],
            text=True, timeout=45, stderr=sp.DEVNULL)
        devices = {}
        names = adguard_names()
        for line in output.splitlines():
            fields = line.split(None, 2)
            if len(fields) < 2:
                continue
            try:
                ip = ipaddress.IPv4Address(fields[0])
            except ValueError:
                continue
            mac = fields[1].lower()
            if ip not in ipaddress.IPv4Network(network) or not re.fullmatch(
                    r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                continue
            vendor = " ".join(fields[2].split())[:80] if len(fields) > 2 else "Tidak dikenal"
            if int(mac[:2], 16) & 2 or not vendor or vendor.lower().startswith(("(unknown", "unknown")):
                vendor = "Tidak dikenal"
            vendor = short_brand(vendor)
            devices[ip] = (device_name(ip, mac, vendor, names), mac, vendor)
        lines = ["==== Connected Devices ====", f"Perangkat terdeteksi: {len(devices)}", ""]
        for ip, (name, mac, vendor) in sorted(devices.items()):
            lines.extend((f"Nama  : {name}", f"Brand : {vendor}", f"IP    : {ip}", f"MAC   : {mac}", "-----------------------"))
        return "\n".join(lines)
    except (OSError, ValueError, KeyError, TypeError, sp.SubprocessError):
        return None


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
    names = adguard_names()
    for ip in sorted(devices, key=lambda a: (a.version, int(a))):
        name, mac = devices[ip]
        name = device_name(ip, mac, name, names)
        lines.extend((f"Nama  : {name}", "Brand : Belum terdeteksi", f"IP    : {ip}", f"MAC   : {mac}", "-----------------------"))
    return "\n".join(lines)


def wait_adguard(timeout=60):
    """Poll the existing DNS listener; do not restart a warming-up service."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        started = time.monotonic()
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            hosts = refresh.dns_ports(timeout=min(3, remaining)).get("AdGuardHome", [])
            for host in hosts[:2]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                if refresh.probe("AdGuardHome", 53, host, timeout=min(4, remaining)):
                    return True
        except (OSError, sp.SubprocessError, ValueError):
            pass
        delay = min(5 - (time.monotonic() - started), deadline - time.monotonic())
        if delay > 0:
            time.sleep(delay)
    return False


def restart_dns():
    result = []
    for service in ("unbound", "AdGuardHome"):
        try:
            refresh.cmd("systemctl", "restart", service, timeout=30)
            state = refresh.cmd("systemctl", "is-active", service, timeout=5)
            result.append(service + " " + state)
            if state != "active":
                break
            if service == "unbound":
                # Do not interrupt AdGuard if its local upstream is unhealthy.
                for _ in range(3):
                    if refresh.probe("unbound", 5335):
                        break
                    time.sleep(1)
                else:
                    result.append("Unbound belum merespons DNS")
                    break
            else:
                if wait_adguard():
                    result.append("Respons DNS OK")
                else:
                    result.append("Peringatan: respons DNS belum terverifikasi setelah 60 detik")
        except (OSError, sp.SubprocessError, ValueError):
            result.append(service + " gagal atau waktu habis")
            break
    if len(result) < 2 or not any(line.startswith("AdGuardHome ") for line in result):
        result.append("AdGuardHome tidak direstart")
    return "\n".join(result)


def clean_apps():
    result = []
    # Keep all original REFRESH work, and do not touch APT indices on /clean.
    for label, cleanup in (
        ("APT", lambda: storage_policy.finish_apt(include_indices=False)),
        ("Node.js", storage_policy.clean_node_cache),
        ("AdGuard", adguard_clean.clean),
    ):
        try:
            report = cleanup()
            result.extend(report if isinstance(report, list) else [report])
        except Exception:
            result.append(label + ": pembersihan gagal; dilanjutkan")
    result.extend(("", "Restart DNS:", restart_dns()))
    return "\n".join(result)


def perform(action):
    if action not in CHOICES:
        raise ValueError
    if action == "devices":
        scanned = scan_devices()
        return scanned if scanned is not None else leases()
    try:
        if action == "clean":
            return refresh.manual(after=clean_apps)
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
