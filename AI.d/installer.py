"""Armbian 24. Only the selected modules may write. See README.md."""

import argparse
import fcntl
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
# ALL-AI uses isolated Python (-I). Only import helpers from this checkout.
sys.path.insert(0, str(HERE))
import credentials
import ariang_link
import refresh
import deploy
import schedules
import capacity
import cctv
import localdns
import apt_policy
import drives
import adguard_filters
import storage_policy

sys.path.pop(0)

STATE = Path("/var/backups/all-ai")
EXT = Path("/mnt/External")
AGH = Path("/opt/AdGuardHome/AdGuardHome.yaml")
SYSTEM = "/etc/systemd/system/"
PACKAGES = {
    "base": "curl ca-certificates wget python3 python3-venv alsa-utils moc ffmpeg",
    "drive": "util-linux ntfs-3g udev kmod",
    "unbound": "unbound dnsutils ca-certificates",
    "adguard": "python3-yaml python3-bcrypt ca-certificates dnsutils nginx curl",
    "samba": "samba smbclient",
    "moc": "moc gstreamer1.0-libav gstreamer1.0-plugins-ugly moc-ffmpeg-plugin alsa-utils libasound2-plugins rubberband-ladspa pulseaudio-utils ffmpeg",
    "printer": "libpam-pwdfile pamtester python3-bcrypt cups cups-client printer-driver-gutenprint printer-driver-foo2zjs hplip sane-utils simple-scan xsane avahi-daemon p910nd",
    "nginx": "nginx",
    "telegram": "python3 ca-certificates hostname libnss-systemd arp-scan python3-yaml",
    "cloudflared": "cloudflared",
    "nes": "nginx",
    "downloader": "aria2 ffmpeg curl ca-certificates",
    "ariang": "nginx",
    "speedtest": "speedtest",
    "tailscale": "tailscale",
    "shinobi": "git wget sudo",
    "refresh": "logrotate iproute2",
}
SERVICES = "unbound AdGuardHome smbd nmbd cups cups.socket saned.socket avahi-daemon jetdirect p910nd nginx cloudflared tailscaled armbianbot aria2 ariang mariadb mysql postgresql ai-monitor ai-aria2 ai-cloudflared".split()
PORTS = {
    53: "DNS",
    67: "DHCP",
    80: "HTTP",
    139: "SMB",
    445: "SMB",
    5335: "Unbound",
    631: "CUPS",
    3000: "AdGuard setup",
    6800: "Aria2",
    6880: "AriaNg",
    8085: "NES",
    8181: "AdGuard local filter",
    8282: "Web",
    9100: "JetDirect",
    8080: "Shinobi",
}
SHINOBI = "https://cdn.shinobi.video/installers/shinobi-install.sh"
SHASUM = "5ba67ee96e2efbe3e8e5215ba32f6ee601a28e1acc07eda83c15b82654064e0e"


def need(ok, why):
    if not ok:
        raise ValueError(why)


def capture(*args, optional=False):
    p = sp.run(args, text=True, stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=45)
    if p.returncode and not optional:
        raise ValueError(f"{args[0]} gagal ({p.returncode})")
    return p.stdout.strip()


def run(*args):
    # Never interrupt a vendor or dpkg transaction mid-install.
    if args[0] in ("systemctl", "mount", "umount"):
        sp.run(args, check=True, timeout=180 if args[0] == "systemctl" else 60)
    else:
        sp.run(args, check=True)


def version():
    file = Path("/etc/armbian-release")
    return (
        next(
            (
                s[8:].strip("\"'")
                for s in file.read_text().splitlines()
                if s.startswith("VERSION=")
            ),
            "",
        )
        if file.exists()
        else ""
    )


def listeners():
    return localdns.Listeners(capture("ss", "-Hlnutp"))


def installed(pkg):
    return capture("dpkg-query", "-W", "-f=${Status}", pkg, optional=True) in (
        "install ok installed",
        "hold ok installed",
    )


def audit():
    print("Armbian", version() or "tidak terdeteksi", os.uname().machine)
    for cmd in (
        "ss",
        "lsblk",
        "findmnt",
        "systemctl",
        "apt-get",
        "dpkg-query",
        "pactl",
        "wpctl",
        "mocp",
        "cloudflared",
        "tailscale",
        "speedtest",
        "aria2c",
        "yt-dlp",
    ):
        print(cmd, shutil.which(cmd) or "-")
    if shutil.which("lsblk"):
        print(capture("lsblk", "-o", "NAME,TYPE,TRAN,FSTYPE,SIZE,UUID,MOUNTPOINTS"))
    capacity.describe()
    capacity.usage(SERVICES)
    print("Root MiB bebas", shutil.disk_usage("/").free // 2**20)
    if shutil.which("ss"):
        busy = listeners()
        for port, name in PORTS.items():
            print(
                port,
                name,
                ", ".join(str(row) for row in busy.rows if row.port == port) or "bebas",
            )
    if Path("/run/systemd/system").is_dir():
        for service in SERVICES:
            print(service, capture("systemctl", "is-active", service, optional=True))
    for name, pkgs in PACKAGES.items():
        print(
            name,
            "paket belum terpasang:",
            " ".join(p for p in pkgs.split() if not installed(p)) or "-",
        )
    if AGH.is_file() and os.access(AGH, os.R_OK):
        import yaml

        cfg = yaml.safe_load(AGH.read_text())
        print(
            "DHCP aktif:",
            cfg.get("dhcp", {}).get("enabled"),
            "filter:",
            len(cfg.get("filters", [])),
            "upstream lokal:",
            "127.0.0.1:5335" in cfg["dns"]["upstream_dns"],
        )
    for config, cmd in [
        ("/etc/samba/smb.conf", ["testparm", "-s"]),
        ("/etc/unbound/unbound.conf", ["unbound-checkconf"]),
    ]:
        if Path(config).exists() and shutil.which(cmd[0]):
            print(
                "Validasi (0=OK)",
                config,
                sp.run(cmd, stdout=sp.DEVNULL, stderr=sp.DEVNULL).returncode,
            )
    if Path("/etc/fstab").exists():
        lines = entries(Path("/etc/fstab").read_text())
        for col in (0, 1):
            values = [r[col] for r in lines if r[col] not in ("none", "swap", "tmpfs")]
            if len(set(values)) != len(values):
                print("Cek duplikasi fstab kolom", col + 1)


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def current(p):
    need(not p.is_symlink() and p.parent.resolve() == p.parent, f"Symlink ditolak: {p}")
    if not p.exists():
        return None
    need(p.is_file() and p.stat().st_nlink == 1, f"Bukan file tunggal: {p}")
    return p.read_bytes()


def atomic(p, data, mode, uid=0, gid=0):
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            if os.geteuid() == 0:
                os.fchown(f.fileno(), uid, gid)
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.replace(temp, p)
        finally:
            temp.unlink(missing_ok=True)


def trusted(p):
    for d in [p, *p.parents]:
        if d.exists():
            s = d.stat()
            need(
                not d.is_symlink() and s.st_uid == 0 and not s.st_mode & 0o022,
                f"Direktori tidak aman: {d}",
            )


def attributes(path):
    s = path.lstat()
    return [stat.S_IMODE(s.st_mode), s.st_uid, s.st_gid]


def unchanged(row):
    p = Path(row["path"])
    trusted(p.parent)
    actual = digest(current(p))
    attrs = attributes(p) if actual is not None else None
    if actual == row["old"] and (attrs is None or attrs == row["attrs"]):
        return True
    need(actual == row["new"] and (attrs is None or attrs == row.get("applied", attrs)),
         f"File atau izin berubah, tinjau manual: {p}")
    return False


def rollback(folder):
    rows = json.loads((folder / "manifest").read_text())
    for row in rows:
        p = Path(row["path"])
        unchanged(row)
        if row["old"]:
            need(
                digest((folder / row["key"]).read_bytes()) == row["old"], "Backup rusak"
            )
    for row in reversed(rows):
        p = Path(row["path"])
        if unchanged(row):
            continue
        if row["old"]:
            backup = (folder / row["key"]).read_bytes()
            need(digest(backup) == row["old"], "Backup rusak")
            atomic(p, backup, *row["attrs"])
        else:
            p.unlink()
    print("Konfigurasi dipulihkan", folder.name)


class Plan:
    def __init__(self):
        self.files = {}
        self.original_attrs = {}
        self.checks = []

    def add(self, path, data, mode=0o644, replace=False):
        p = Path(path)
        trusted(p.parent)
        old = current(p)
        if isinstance(data, str):
            data = data.encode()
        need(p not in self.files, "Tujuan ganda")
        if old == data:
            if old is None or mode not in (0o600, 0o700) or not (attributes(p)[0] & ~mode):
                return
            replace = True
        need(old is None or replace, f"Konfigurasi sudah ada, tidak ditimpa: {p}")
        need(old is None or p.stat().st_uid == os.getuid(), f"Pemilik bukan root: {p}")
        self.original_attrs[p] = attributes(p) if old is not None else None
        self.files[p] = (old, data, mode)

    def managed(self, path, data, mode=0o644, prior=()):
        # Upgrade only an exact, known release previously shipped by ALL-AI.
        original = current(Path(path))
        self.add(path, data, mode, replace=digest(original) in prior)
        if Path(path) in self.files:
            need(
                self.files[Path(path)][0] == original, "File berubah selama perencanaan"
            )

    def commit(self):
        if not self.files:
            self.validate()
            return
        trusted(STATE)
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=STATE, prefix="tx-"))
        print("Backup/rollback:", folder.name, flush=True)
        rows = []
        for i, (p, (old, data, mode)) in enumerate(self.files.items()):
            attrs = [mode, 0, 0]
            if old is not None:
                s = p.stat()
                need(attributes(p) == self.original_attrs[p], f"Izin berubah: {p}")
                need(not os.listxattr(p), f"ACL/xattr, tinjau manual: {p}")
                attrs = [stat.S_IMODE(s.st_mode), s.st_uid, s.st_gid]
                atomic(folder / str(i), old, 0o600)
            rows.append(
                dict(
                    key=str(i),
                    path=str(p),
                    attrs=attrs,
                    applied=[mode if old is None else attrs[0] & mode,
                             attrs[1] if old is not None else os.getuid(),
                             attrs[2] if old is not None else os.getegid()],
                    old=digest(old),
                    new=digest(data),
                )
            )
        atomic(folder / "manifest", json.dumps(rows).encode(), 0o600)
        try:
            for row in rows:
                p = Path(row["path"])
                p.parent.mkdir(
                    mode=0o700 if p.parent == refresh.CONFIG.parent else 0o755,
                    parents=True,
                    exist_ok=True,
                )
                trusted(p.parent)
                need(unchanged(row), f"Berubah: {p}")
                if self.files[p][1] is None:
                    p.unlink()
                else:
                    atomic(p, self.files[p][1], *row["applied"])
            self.validate()
            if any(
                str(p).startswith(SYSTEM) or str(p) == "/etc/fstab" for p in self.files
            ):
                run("systemctl", "daemon-reload")
        except BaseException:
            rollback(folder)
            raise
        return folder

    def validate(self):
        for cmd in self.checks:
            capture(*cmd)


def entries(text):
    return [
        r for line in text.splitlines() if len(r := line.partition("#")[0].split()) >= 2
    ]


def fstab(text, uuid, fs, aliases, extra=""):
    matches = []
    for row in entries(text):
        src = row[0].replace('"', "").replace("'", "")
        same = src.lower() == ("UUID=" + uuid).lower() or src in aliases
        if same or row[1] == str(EXT):
            need(same and row[1] == str(EXT), "UUID atau mountpoint sudah digunakan")
            matches.append(row)
    need(len(matches) <= 1, "fstab ganda")
    if matches:
        return text
    return (
        text
        + ("" if text.endswith("\n") else "\n")
        + f"UUID={uuid} {EXT} {fs} defaults,nofail,noatime,nodev,nosuid{extra},x-systemd.device-timeout=10s 0 0\n"
    )


def drive(plan, uuid, user=None):
    need(uuid and re.fullmatch("[0-9A-Fa-f-]{4,64}", uuid), "Tentukan --uuid")
    devices = capture(
        "blkid", "-c", "/dev/null", "-t", "UUID=" + uuid, "-o", "device"
    ).splitlines()
    need(len(devices) == 1, "UUID tidak unik")
    dev = devices[0]
    need("usb" in capture("lsblk", "-sno", "TRAN", dev).split(), "Hanya USB")
    fs = capture("blkid", "-o", "value", "-s", "TYPE", dev)
    need(fs in drives.LOCAL, "Filesystem belum didukung")
    need(
        EXT.resolve() == EXT and (not EXT.exists() or EXT.is_dir()),
        "Siapkan /mnt/External",
    )
    mounts = capture("findmnt", "-nro", "TARGET", "-S", dev, optional=True).splitlines()
    need(
        mounts == [str(EXT)]
        or (
            not mounts
            and not EXT.is_mount()
            and (not EXT.exists() or not any(EXT.iterdir()))
        ),
        "Mount berbeda atau berisi data",
    )
    if fs == "vfat":
        need(capture("lsblk", "-ndo", "FSVER", dev).upper() == "FAT32", "Hanya FAT32")
    driver, opts = drives.options(fs, pwd.getpwnam(account(user)) if user else None)
    extra = opts.removeprefix("noatime,nodev,nosuid")
    aliases = {dev}
    for row in entries(Path("/etc/fstab").read_text()):
        src = row[0].replace('"', "").replace("'", "")
        if src.startswith("/dev/") and os.path.realpath(src) == dev:
            aliases.add(src)
        if (
            src.startswith(("LABEL=", "PARTLABEL=", "PARTUUID="))
            and dev
            in capture("blkid", "-t", src, "-o", "device", optional=True).splitlines()
        ):
            aliases.add(src)
    plan.add(
        "/etc/fstab",
        fstab(
            Path("/etc/fstab").read_text(),
            uuid,
            driver,
            aliases,
            extra,
        ),
        replace=True,
    )
    plan.checks.append(["findmnt", "--verify", "--tab-file", "/etc/fstab"])


def dns_config(raw, lists, exceptions=False, bind_hosts=None, reduce_cache=False,
               combined=False):
    import yaml

    cfg = yaml.safe_load(raw)
    dns = cfg["dns"]
    if bind_hosts:
        dns["bind_hosts"] = bind_hosts
    need(not dns.get("upstream_dns_file"), "Upstream file aktif")
    old = dns.get("upstream_dns", [])
    need(isinstance(old, list), "Skema DNS tidak didukung")
    if old != ["127.0.0.1:5335"]:
        need(
            not any(x.startswith("[/") for x in old),
            "Pertahankan split DNS secara manual",
        )
        fallback = dns.get("fallback_dns", [])
        dns["fallback_dns"] = list(dict.fromkeys(fallback + old))
        dns["upstream_dns"] = ["127.0.0.1:5335"]
    target = capacity.profile().adguard_mib * capacity.MIB
    if dns.get("cache_size") is None or (reduce_cache and dns["cache_size"] > target):
        dns["cache_size"] = target
    if combined:
        adguard_filters.configure(cfg)
    if lists and not combined:
        if any(
            "gabungan_stabil.txt" in f.get("url", "") for f in cfg.get("filters", [])
        ):
            raise ValueError("Filter gabungan sudah ada, ulangi tanpa --blocklists")
        filters = cfg.setdefault("filters", [])
        ids = {x["id"] for x in filters}
        urls = {x["url"] for x in filters}
        for n in [
            24,
            1,
            59,
            48,
            27,
            39,
            6,
            45,
            67,
            47,
            66,
            61,
            65,
            63,
            60,
            7,
            22,
            52,
            "mix",
        ]:
            url = (
                f"https://adguardteam.github.io/HostlistsRegistry/assets/filter_{n}.txt"
                if n != "mix"
                else "https://raw.githubusercontent.com/hdadis/adblock-mix/refs/heads/main/ABP%20Compiled%201.txt"
            )
            if url not in urls:
                i = max(ids or {0}) + 1
                ids.add(i)
                filters.append(dict(enabled=True, url=url, name=f"ALL-AI {n}", id=i))
    if exceptions:
        rules = cfg.setdefault("user_rules", [])
        domains = (HERE / "allowlist.txt").read_text().split()
        for domain in domains:
            rule = f"@@||{domain}^$important"
            if rule not in rules:
                rules.append(rule)
    rules = cfg.setdefault("user_rules", [])
    if "@@||ipwho.is^" not in rules:
        rules.append("@@||ipwho.is^")
    if cfg == yaml.safe_load(raw):
        return raw
    # Change only the selected YAML values. Preserve comments and scalar
    # spellings outside those nodes, including credentials and DHCP leases.
    root = yaml.compose(raw)
    changes = []

    def update(node, before, after):
        fields = {k.value: v for k, v in node.value}
        need(len(fields) == len(node.value), "Kunci YAML ganda")
        for key, value in after.items():
            if key in before and before[key] == value:
                continue
            if key not in fields:
                need(not node.flow_style, "Gunakan YAML block untuk kunci baru")
                last = node.value[-1][1]
                pos = last.end_mark.index
                if pos and raw[pos - 1] != "\n":
                    pos = raw.find("\n", pos)
                    if pos == -1:
                        pos = len(raw)
                changes.append(
                    (
                        pos,
                        pos,
                        "\n"
                        + " " * node.start_mark.column
                        + key
                        + ": "
                        + json.dumps(value)
                        + "\n",
                    )
                )
            else:
                child = fields[key]
                if key == "dns":
                    update(child, before[key], value)
                else:
                    a, b = child.start_mark.index, child.end_mark.index
                    suffix = (
                        "\n" + " " * child.end_mark.column if "\n" in raw[a:b] else ""
                    )
                    prefix = (
                        "  "
                        if child.start_mark.column == node.start_mark.column
                        else ""
                    )
                    changes.append((a, b, prefix + json.dumps(value) + suffix))

    update(root, yaml.safe_load(raw), cfg)
    result = raw
    for a, b, value in sorted(changes, reverse=True):
        result = result[:a] + value + result[b:]
    need(yaml.safe_load(result) == cfg, "YAML tidak stabil")
    return result


def free_port(port, busy, target, addr="*", owner=None):
    localdns.check(
        busy, addr, port, ("tcp",), owner if Path(target).is_file() else None
    )


def nginx_workers(raw, workers=2):
    # Preserve numeric settings, comments and all vhosts.
    return re.sub(
        r"(?m)^([ \t]*worker_processes[ \t]+)auto([ \t]*;)",
        lambda m: f"{m[1]}{workers}{m[2]}",
        raw,
        count=1,
    )


def site(plan, name, addr, port, root, busy, extra=""):
    path = f"/etc/nginx/conf.d/all-ai-{name}.conf"
    free_port(port, busy, path, addr, "nginx")
    need(
        re.fullmatch("/[a-zA-Z0-9_./-]+", root) and Path(root).resolve() == Path(root),
        "Webroot tidak aman",
    )
    body = f"""server {{
    listen {addr}:{port};
    server_name _;
    root {root};
    index index.html;
    sendfile on;
    keepalive_timeout 15;
    access_log off;
    disable_symlinks on;
    location ~ /\\. {{ deny all; }}
    {extra}
    location ~* \\.(css|js|png|jpg|webp|woff2)$ {{ expires 1d; }}
    location / {{ try_files $uri $uri/ =404; }}
}}
"""
    previous = body.replace(f"listen {addr}:{port};", f"listen 127.0.0.1:{port};", 1)
    if addr != "127.0.0.1" and current(Path(path)) == previous.encode():
        plan.managed(path, body, prior=(digest(previous.encode()),))
    else:
        plan.add(path, body)
    plan.checks.append(["nginx", "-t"])


def ariang_body(addr, subnet=None):
    """Expose the UI and same-origin JSON-RPC only to the selected LAN."""
    addr = str(ipaddress.IPv4Address(addr))
    listen = ""
    allow = ""
    if addr != "127.0.0.1":
        net = ipaddress.IPv4Network(subnet)
        ip = ipaddress.IPv4Address(addr)
        need(any(net.subnet_of(ipaddress.IPv4Network(n)) for n in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
             and ip in net, "Subnet AriaNg tidak aman")
        listen = f"    listen {addr}:6880;\n"
        allow = f"    allow {net};\n"
    return f"""server {{
    listen 127.0.0.1:6880;
{listen}    server_name _;
    root /var/www/all-ai-ariang;
    index index.html;
    sendfile on;
    keepalive_timeout 15;
    access_log off;
    disable_symlinks on;

    allow 127.0.0.1;
{allow}    deny all;

    location ~ /\\. {{ deny all; }}

    location = /jsonrpc {{
        proxy_pass http://127.0.0.1:6800/jsonrpc;
        proxy_http_version 1.1;
    }}

    location ~* \\.(css|js|png|jpg|webp|woff2)$ {{
        expires 1d;
    }}

    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""


def ariang_site(plan, addr, busy):
    path = Path("/etc/nginx/conf.d/all-ai-ariang.conf")
    addr = local_address(addr)
    subnet = None
    if addr != "127.0.0.1":
        interfaces = json.loads(capture("ip", "-j", "-4", "addr", "show"))
        networks = {str(ipaddress.IPv4Interface(
            f"{a['local']}/{a['prefixlen']}").network)
            for interface in interfaces for a in interface["addr_info"]
            if a["local"] == addr}
        need(len(networks) == 1, "Subnet AriaNg tidak ditemukan")
        subnet = networks.pop()
    body = ariang_body(addr, subnet)
    for host in {addr, "127.0.0.1"}:
        free_port(6880, busy, str(path), host, "nginx")
    # Migrate only the exact previous loopback template or a recognized
    # LAN template, never arbitrary administrator-edited configuration.
    legacy = """server {
    listen 127.0.0.1:6880;
    server_name _;
    root /var/www/all-ai-ariang;
    index index.html;
    sendfile on;
    keepalive_timeout 15;
    access_log off;
    disable_symlinks on;
    location ~ /\\. { deny all; }
    
    location ~* \\.(css|js|png|jpg|webp|woff2)$ { expires 1d; }
    location / { try_files $uri $uri/ =404; }
}
"""
    prior = [digest(legacy.encode()), digest(ariang_body("127.0.0.1").encode())]
    old = current(path)
    if old:
        match = re.search(rb"(?m)^    listen ([0-9.]+):6880;\n", old)
        hosts = re.findall(rb"(?m)^    listen ([0-9.]+):6880;\n", old)
        nets = re.findall(rb"(?m)^    allow ([0-9.]+/[0-9]+);\n", old)
        if match and len(hosts) == 2 and len(nets) == 1:
            try:
                known = ariang_body(hosts[1].decode(), nets[0].decode()).encode()
                if known == old:
                    prior.append(digest(old))
            except ValueError:
                pass
    plan.managed(path, body, prior=tuple(prior))
    plan.checks.append(["nginx", "-t"])


def unit(plan, name, command, options, dependencies="", prior=()):
    path = SYSTEM + name + ".service"
    plan.managed(
        path,
        f"""[Unit]
Description=ALL-AI {name}
After=network-online.target
{dependencies}StartLimitIntervalSec=300
StartLimitBurst=5
[Service]
ExecStart={command}
Restart=on-failure
RestartSec=20s
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
UMask=0077
{options}
[Install]
WantedBy=multi-user.target
""",
        prior=prior,
    )
    plan.checks.append(["systemd-analyze", "verify", path])


def account(name):
    need(
        isinstance(name, str) and re.fullmatch("[a-z_][a-z0-9_-]{0,31}", name),
        "Pilih akun Linux biasa dengan --user",
    )
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        raise ValueError(
            f"Akun Linux {name} belum tersedia. Jalankan wizard --install."
        ) from None
    need(1000 <= user.pw_uid < 65534, "Pilih akun Linux biasa")
    return name


def checked(path, sha):
    data = Path(path).read_bytes()
    need(sha and digest(data) == sha, "SHA-256 salah")
    return data


def unbound_plan(plan, busy):
    dest = localdns.FRAGMENT
    control = dest.with_name("all-ai-control.conf")
    localdns.check_unbound(busy)
    for p in dest.parent.parent.glob("**/*.conf"):
        if p != dest:
            need(
                not re.search(
                    r"(?m)^\s*(interface|port|forward-zone)\s*:", p.read_text()
                ),
                f"Konflik: {p}",
            )
    # Explicit IPv4 loopback overrides the implicit IPv4/IPv6 control defaults.
    # Keep user-owned remote-control overrides rather than silently replacing them.
    for p in dest.parent.parent.glob("**/*.conf"):
        if p != control:
            need(not re.search(r"(?m)^\s*control-interface\s*:", p.read_text()),
                 f"Konfigurasi kontrol Unbound kustom: {p}")
    plan.add(control, (HERE / "unbound-control.conf").read_bytes())
    template = (HERE / "unbound.conf").read_bytes()
    plan.managed(
        dest,
        capacity.profile().unbound(template),
        prior=(
            digest(template),
            digest(capacity.SMALL.unbound(template)),
            "8e18e70f8c840df3c01ca0b0e46cae0fc8b7f45de5da55254f53088126c75289",
        ),
    )


def local_address(value):
    addr = str(ipaddress.IPv4Address(value))
    need(
        ipaddress.ip_address(addr).is_private and addr != "0.0.0.0", "Gunakan IP lokal"
    )
    if addr != "127.0.0.1":
        known = json.loads(capture("ip", "-j", "-4", "addr", "show"))
        need(
            any(
                a["local"] == addr
                for interface in known
                for a in interface["addr_info"]
            ),
            "IP tidak ditemukan",
        )
    return addr


def modules(plan, args, names, busy):
    addr = local_address(args.bind)
    if names & {"nginx", "nes", "ariang"}:
        main = Path("/etc/nginx/nginx.conf")
        workers = capacity.profile().nginx
        if main.is_file() and workers:
            raw = main.read_text()
            updated = nginx_workers(raw, workers)
            if updated != raw:
                plan.add(main, updated, replace=True)
                plan.checks.append(["nginx", "-t"])
    if "drive" in names:
        drive(plan, args.uuid, getattr(args, "user", None))
    if "unbound" in names:
        localdns.protect(sys.modules[__name__], plan)
        unbound_plan(plan, busy)
        # On Jammy the first ExecStartPre creates root.key. Validate the
        # complete config after start if package auto-start was suppressed.
        if localdns.GUARD.exists() and not Path("/var/lib/unbound/root.key").exists():
            plan.checks.append(["unbound-checkconf", "-o", "port"])
        else:
            plan.checks.append(["unbound-checkconf"])
    if "adguard" in names:
        if AGH.exists():
            need(
                not AGH.stat().st_mode & 0o007,
                "Batasi izin AdGuardHome.yaml sebelum integrasi",
            )
            need(
                capture("systemctl", "is-active", "AdGuardHome", optional=True)
                in ("inactive", "failed"),
                "Hentikan AdGuardHome dalam jendela pemeliharaan",
            )
            need(dns_ready(), "Resolver belum siap")
            raw = AGH.read_text()
            hosts = localdns.adguard(raw, busy, getattr(args, "dns_bind", None))
            plan.add(
                AGH,
                dns_config(
                    raw,
                    args.blocklists,
                    getattr(args, "exceptions", False),
                    hosts,
                    getattr(args, "reduce_cache", False),
                    combined=getattr(args, "combined_filters", False),
                ),
                mode=0o600, replace=True,
            )
            need(plan.files.get(AGH, (raw.encode(),))[0] == raw.encode()
                 and current(AGH) == raw.encode(), "YAML berubah ketika direncanakan")
            adguard_filters.lease_plan(sys.modules[__name__], plan, args, raw)
            plan.checks.append(
                [
                    str(AGH.parent / "AdGuardHome"),
                    "--check-config",
                    "-c",
                    str(AGH),
                    "-w",
                    str(AGH.parent),
                ]
            )
        else:
            localdns.check(busy, "*", 3000, ("tcp",))
            localdns.check(busy, addr, 53)
            need(
                args.archive,
                "Berikan --archive AdGuardHome_linux_arm64.tar.gz dan --sha256",
            )
            import tarfile

            with tarfile.open(
                fileobj=io.BytesIO(checked(args.archive, args.sha256))
            ) as tar:
                [obj] = [
                    item
                    for item in tar
                    if item.name.removeprefix("./") == "AdGuardHome/AdGuardHome"
                ]
                need(obj.size < 100 * 2**20, "Arsip terlalu besar")
                need(obj.isfile(), "Arsip AdGuard salah")
                binary = tar.extractfile(obj).read()
                need(
                    binary[:5] == b"\x7fELF\x02" and binary[18:20] == b"\xb7\x00",
                    "Bukan ARM64",
                )
                plan.add(AGH.parent / "AdGuardHome", binary, 0o755)
                plan.checks.append([str(AGH.parent / "AdGuardHome"), "--version"])
    if "samba" in names:
        user = account(args.user)
        need(EXT.is_mount(), "Pasang storage lebih dahulu")
        smb = Path("/etc/samba/smb.conf")
        line = "include = /etc/samba/all-ai.conf"
        raw = smb.read_text()
        if line not in raw.splitlines():
            need("[external-ai]" not in raw.lower(), "Share telah ada")
            plan.add(smb, raw.rstrip("\n") + "\n" + line + "\n", replace=True)
        share = f"""[External-AI]
    path = {EXT}
    valid users = {user}
    guest ok = no
    read only = no
    create mask = 0660
    directory mask = 0770
    follow symlinks = no
    aio read size = 1
    aio write size = 1
    root preexec = /usr/bin/mountpoint -q {EXT}
    root preexec close = yes
"""

        # Limit only this share. Keep synchronous client flush requests intact.
        def limits(count):
            return share + f"    max connections = {count}\n    strict sync = yes\n"

        plan.managed(
            "/etc/samba/all-ai.conf",
            limits(capacity.profile().samba),
            prior=tuple(
                digest(body.encode()) for body in (share, limits(2), limits(4))
            ),
        )
        plan.checks.append(["testparm", "-s", "--section-name=External-AI"])
    if "moc" in names:
        plan.managed(
            "/usr/local/share/all-ai/alsa.conf",
            (HERE / "alsa.conf").read_bytes(),
            prior=("353d5a8901536a5d0a0588ea229d117b5c137919fd68c9f60a9ca9639876e4be",),
        )
        plan.managed(
            "/usr/local/bin/moc432",
            (HERE / "moc432").read_bytes(),
            0o755,
            (
                "6ef14025375a173b9c40b774742f5767193b9ec6a9c46f1abb4e18580f71d592",
                "f884deea488713288d24d15fd9d1285262a8e2c7940343bdb33cff3a532dd040",
            ),
        )
        if not os.path.lexists("/usr/local/bin/mocp"):
            plan.add(
                "/usr/local/bin/mocp",
                '#!/bin/sh\nexec /usr/local/bin/moc432 "$@"\n',
                0o755,
            )
        plan.checks.append(["/usr/bin/mocp", "--version"])
    if "printer" in names:
        if getattr(args, "saned_lan", None):
            network = ipaddress.IPv4Network(args.saned_lan)
            need(
                network.is_private
                and not network.is_loopback
                and network.prefixlen >= 16
                and ipaddress.ip_address(addr) in network,
                "Gunakan subnet LAN lokal",
            )
            path = Path("/etc/sane.d/saned.conf")
            raw = path.read_text()
            if str(network) not in raw.splitlines():
                plan.add(
                    path, raw.rstrip("\n") + "\n" + str(network) + "\n", replace=True
                )
        if getattr(args, "jetdirect", False):
            p = Path("/etc/default/p910nd")
            need(Path("/dev/usb/lp0").is_char_device(), "Printer USB belum siap")
            raw = p.read_text()
            desired = f'P910ND_OPTS="-f /dev/usb/lp0 -i {addr}"'
            if (
                desired not in raw.splitlines()
                or "P910ND_START=1" not in raw.splitlines()
            ):
                need(
                    not localdns.tcp_busy(busy, 9100)
                    and capture("systemctl", "is-enabled", "jetdirect", optional=True)
                    != "enabled",
                    "JetDirect lain sudah ada",
                )
                effective = [
                    line.strip()
                    for line in raw.splitlines()
                    if line.strip() and not line.strip().startswith("#")
                ]
                need(
                    effective == ['P910ND_NUM=""', 'P910ND_OPTS=""', "P910ND_START=0"],
                    "Pertahankan p910nd kustom",
                )
                plan.add(
                    p,
                    raw.replace('P910ND_OPTS=""', desired).replace(
                        "P910ND_START=0", "P910ND_START=1"
                    ),
                    replace=True,
                )
                plan.checks.append(["sh", "-n", str(p)])
        elif localdns.tcp_busy(busy, 9100):
            print("JetDirect sudah terikat, jangan aktifkan listener kedua")
        plan.checks.append(["cupsd", "-t"])
        plan.checks.append(["scanimage", "--version"])
    if "nginx" in names:
        root = Path(args.webroot)
        if root == Path("/var/www/website") and not root.exists():
            plan.add(root / "index.html", (HERE / "welcome.html").read_bytes())
        else:
            need(
                root.is_dir() and root.name == "website",
                "Tentukan --webroot /home/USER/website",
            )
        site(plan, "web", addr, 8282, str(root), busy)
    if "nes" in names:
        html = (
            (HERE.parent / "NES")
            .read_text()
            .split("<< 'HTMLEOF'\n", 1)[1]
            .split("\nHTMLEOF", 1)[0]
        )
        need(html.count("<option ") == 58, "Periksa ulang daftar game")
        rom = EXT / "Dokumen/Software/GAMES/STB"
        need(
            EXT.is_mount() and rom.is_dir() and rom.resolve() == rom,
            "Direktori ROM belum siap",
        )
        plan.add("/var/www/all-ai-gaming/index.html", html + "\n")
        site(
            plan,
            "games",
            addr,
            8085,
            "/var/www/all-ai-gaming",
            busy,
            f"location /roms/ {{ alias {rom}/; }}",
        )
    if "telegram" in names:
        monitor = Path("/usr/local/share/all-ai/monitor.py")
        # Only migrate an exact previous ALL-AI build.
        plan.managed(
            monitor,
            (HERE / "monitor.py").read_bytes(),
            prior=("0cb92c9ce97bf65d16552f17cce473fda014972e01e2b432383f3cc8443f3a20",
                "54d5805dd5c8198898efdcd3d2cf0e5ffc154a5f735694f5d74a74098ca955f6",
                "34df2077dd4940033aa8c9d017c5b77aed82f4eca54554f579701e0c6a27b1dc",
                "7f8bfeeaac358c5db0ff4f647299c7bb6c045df94b180871f6e0ca1c4613af18",
                "8e297270258923793b9328001f1a495380de2446b93939f08ef5300f7847d9ce",
                "a565c1430bd512c2819c4752f75cb7c5b7057e743c8ad3fdcc3bd3dbf05498ad",
                digest((HERE / "monitor-legacy.txt").read_bytes()),
                digest((HERE / "monitor-format-v1.txt").read_bytes()),
                digest((HERE / "monitor-confirm-v1.txt").read_bytes()),
                digest((HERE / "monitor-direct-v1.txt").read_bytes()),
                digest((HERE / "monitor-clean-dns-v1.txt").read_bytes()),
            ),
        )
        plan.managed(
            monitor.parent / "actions.py",
            (HERE / "actions.py").read_bytes(),
            prior=("1283e2bff28863177eb380bdc0601c1342c36f8a40a2671012217031f5353479",
                   digest((HERE / "actions-legacy.txt").read_bytes()),
                   digest((HERE / "actions-format-v1.txt").read_bytes()),
                   digest((HERE / "actions-scan-v1.txt").read_bytes()),
                   digest((HERE / "actions-adguard-v1.txt").read_bytes()),
                   digest((HERE / "actions-vendor-v1.txt").read_bytes()),
                   digest((HERE / "actions-brand-v1.txt").read_bytes()),
                   digest((HERE / "actions-lan-v1.txt").read_bytes()),
                   digest((HERE / "actions-short-brand-v1.txt").read_bytes()),
                   digest((HERE / "actions-dns-v1.txt").read_bytes()),
                   digest((HERE / "actions-ready-v1.txt").read_bytes())),
        )
        plan.managed(monitor.parent / "adguard_clean.py", (HERE / "adguard_clean.py").read_bytes(),
                     prior=("cf52b24c0171a57c3ecdbefdabf8c72858e8656207aeef4074616ded40adfd1a",
                   digest((HERE / "adguard-clean-v1.txt").read_bytes()),
                            digest((HERE / "adguard-clean-emmc-v1.txt").read_bytes()),
                            digest((HERE / "adguard-clean-isolated-v1.txt").read_bytes()),))
        refresh_files(plan)
        # Retire only the two unchanged generated files from the previous preview.
        # Never remove a credential or a locally edited file.
        for path, prior in (
            (
                monitor.parent / "denah.py",
                "f4f9b709cc38ba4b7cca0916e998a291105b084cb1804c26c0ec5534d62ea419",
            ),
            (
                Path(SYSTEM + "ai-monitor.service.d/denah.conf"),
                "297b830a0ca27ad29ddc139c1d5a594e27cbc384be8b854e2eadf2193f946a81",
            ),
        ):
            if current(path) is not None:
                plan.managed(path, None, prior=(prior,))
        plan.managed(SYSTEM + "ai-actions.service", (HERE / "ai-actions.service").read_bytes(),
                     prior=(digest((HERE / "ai-actions-timeout-v1.txt").read_bytes()),))
        plan.add(SYSTEM + "ai-actions.path", (HERE / "ai-actions.path").read_bytes())
        unit(
            plan,
            "ai-monitor",
            "/usr/bin/python3 -IB /usr/local/share/all-ai/monitor.py",
            """DynamicUser=yes
RestartPreventExitStatus=78
RuntimeDirectory=ai-monitor
RuntimeDirectoryMode=0700
PrivateDevices=yes
LoadCredential=token:/etc/all-ai/token
LoadCredential=owner:/etc/all-ai/owner""",
            "Wants=ai-actions.path\nAfter=armbianbot.service\n",
            (
                "65b388f4a5b042e6629f88193451ade162cd5359d2dd424161ef68828596135a",
                "1eccbe01d483ef04144d841406b95c951e502a4165dcf0f9a8e712af60f21a27",
            ),
        )
        plan.checks.append(
            [
                "systemd-analyze",
                "verify",
                SYSTEM + "ai-actions.path",
                SYSTEM + "ai-actions.service",
            ]
        )
    if "downloader" in names:
        user = account(args.user)
        free_port(6800, busy, SYSTEM + "ai-aria2.service", "127.0.0.1", "aria2c")
        template = (HERE / "download").read_bytes()
        legacy = (HERE / "download-legacy").read_bytes()
        local_patch = legacy.replace(
            b'(( EUID != 0 )) || { echo "Gunakan akun pengguna biasa"; exit 1; }',
            ('if (( EUID == 0 )); then\n    [[ $# -gt 0 && "$1" != rpc ]] || exit 1\n'
             '    cd /\n    exec /usr/sbin/runuser -u ' + user +
             ' -- /usr/local/bin/ai-download "$@"\nfi').encode(),
        ).replace(
            b'    mp3|m4a) args=(-x --audio-format "$1") ;;',
            b'    mp3) args=(-x --audio-format mp3) ;;\n    m4a) args=(-f "bestaudio[ext=m4a]/bestaudio") ;;',
        )
        plan.managed(
            "/usr/local/bin/ai-download",
            capacity.profile().downloader(template),
            0o755,
            (
                digest(template),
                digest(capacity.SMALL.downloader(template)),
                digest(legacy),
                digest(capacity.SMALL.downloader(legacy)),
                digest(local_patch),
                digest(capacity.SMALL.downloader(local_patch)),
                "57cf3e31e4a8fb660a79f9fdce61700c9bb07e00a28efb5e2a9c30eb042380b8",
                "fffd482800f9e8e46b603afee90a479c19ec98cd2d3a263c7bdf19de68a95147",
                "b3f5f321ec73936149d8ab947aaab9dcfaf246849cc886d1b7449ba591532735",
                "1a71a984c655c52b5dbec3a1113a124fa832d16a13f02c78dd3be0c3217e9231",
            ),
        )
        for alias, mode in [
            ("yt", "video"),
            ("ytmp3", "mp3"),
            ("ytm4a", "m4a"),
            ("ytlog", "log"),
        ]:
            path = Path("/usr/local/bin") / alias
            if not os.path.lexists(path):
                plan.add(
                    path,
                    f'#!/bin/sh\nexec /usr/local/bin/ai-download background {mode} "$@"\n',
                    0o755,
                )
        plan.add(
            SYSTEM + "ai-aria2.service.d/50-all-ai.conf",
            "[Unit]\nRequiresMountsFor=/mnt/External/Downloads/IDM\n[Service]\nStateDirectory=ai-aria2\nStateDirectoryMode=0700\n",
        )
        if not getattr(args, "sshfs", None):
            plan.add(
                SYSTEM + "ai-aria2.service.d/60-all-ai-drive.conf",
                "[Unit]\nAfter=ai-drives@boot.service\nConditionPathIsMountPoint=/mnt/External\nPartOf=mnt-External.mount\n",
            )
        unit(
            plan,
            "ai-aria2",
            "/usr/local/bin/ai-download rpc",
            f"""User={user}
LoadCredential=aria.conf:/etc/all-ai/aria.conf
ReadWritePaths=/mnt/External/Downloads/IDM
WorkingDirectory=/mnt/External/Downloads/IDM""",
        )
        plan.checks.append(
            ["runuser", "-u", user, "--", "/usr/local/bin/ai-download", "check"]
        )
    if "ariang" in names:
        need(args.archive, "Gunakan --archive AriaNg-AllInOne.zip --sha256 ...")
        with zipfile.ZipFile(io.BytesIO(checked(args.archive, args.sha256))) as z:
            need(z.getinfo("index.html").file_size < 16 * 2**20, "Arsip terlalu besar")
            plan.add("/var/www/all-ai-ariang/index.html", z.read("index.html"))
        ariang_site(plan, addr, busy)
    if "cloudflared" in names:
        vendor = Path("/usr/bin/cloudflared")
        manual = Path("/usr/local/bin/cloudflared")
        if manual.exists() and vendor.exists() and not manual.samefile(vendor):
            print("Dua binary dipertahankan. Unit ALL-AI memakai /usr/bin/cloudflared.")
        binary = manual if manual.exists() and not vendor.exists() else vendor
        plan.add(
            SYSTEM + "cloudflared.service.d/60-all-ai.conf",
            "[Service]\nRestart=on-failure\nRestartSec=15s\n",
        )
        plan.checks.append([str(binary), "--version"])
        if (credentials.ROOT / "tunnel").is_file():
            need(
                credentials.private(sys.modules[__name__], "tunnel"),
                "Token tunnel kosong",
            )
            need(
                not credentials.legacy_tunnel(sys.modules[__name__]),
                "Unit cloudflared lama terdeteksi. Jangan jalankan konektor kedua.",
            )
            need(
                "--token-file"
                in capture("/usr/bin/cloudflared", "tunnel", "run", "--help"),
                "Versi cloudflared belum mendukung --token-file",
            )
            unit(
                plan,
                "ai-cloudflared",
                "/usr/bin/cloudflared tunnel --no-autoupdate run --token-file ${CREDENTIALS_DIRECTORY}/tunnel",
                "DynamicUser=yes\nLoadCredential=tunnel:/etc/all-ai/tunnel",
            )

    if "tailscale" in names:
        plan.checks.append(["tailscale", "version"])
    if "speedtest" in names:
        plan.checks.append(["speedtest", "--version"])


def packages(names):
    return sorted({p for n in names for p in PACKAGES[n].split()})


def preflight(names, sshfs):
    if Path("/usr/local/bin/cloudflared").exists():
        names.discard("cloudflared")
    apt(names, False, listeners(), sshfs, budget_only=True)


def apt_requirements(names, sshfs=False):
    wanted = packages(names)
    if (
        "drive" in names
        and not drives.kernel_driver("exfat")
        and not shutil.which("mount.exfat-fuse")
    ):
        if (
            "Candidate:"
            in (policy := capture("apt-cache", "policy", "exfat-fuse", optional=True))
            and "Candidate: (none)" not in policy
        ):
            wanted.append("exfat-fuse")
    if sshfs:
        wanted.extend(["sshfs", "openssh-client"])
    if "moc" in names:
        if installed("pulseaudio"):
            if not installed("pipewire-pulse"):
                wanted.append("pulseaudio-module-bluetooth")
        else:
            wanted.extend(["libspa-0.2-bluetooth"])
            if not installed("pipewire-pulse"):
                wanted.extend(["pipewire", "pipewire-pulse", "wireplumber"])
    return wanted


def apt_needs_index(names, sshfs=False):
    names = set(names)
    if "shinobi" in names and not Path("/home/Shinobi/INSTALL/installed.txt").is_file():
        return True
    if ("drive" in names and not drives.kernel_driver("exfat")
            and not shutil.which("mount.exfat-fuse")):
        return True
    return any(not installed(p) for p in apt_requirements(names, sshfs))


def apt_update_if_needed(names, sshfs=False):
    if not apt_needs_index(names, sshfs):
        print("APT: paket sudah lengkap; tidak mengunduh indeks")
        return False
    run("apt-get", "-o", "APT::Update::Error-Mode=any", "update")
    return True


def apt(names, apply, busy, sshfs=False, budget_only=False, automatic=False):
    need(
        not apply or not {"shinobi", "tailscale"} <= names,
        "Pisahkan persiapan Tailscale. Gunakan --install shinobi tailscale untuk urutan terpandu.",
    )
    wanted = apt_requirements(names, sshfs)
    missing = [p for p in wanted if not installed(p)]
    if "unbound" in names:
        localdns.check_unbound(busy)
    for pkg, ports in [
        ("nginx", {80}),
        ("cups", {631}),
        ("samba", {139, 445}),
        ("p910nd", {9100}),
    ]:
        if pkg not in missing:
            continue
        try:
            for port in ports:
                localdns.check(busy, "*", port, ("tcp",))
        except ValueError as exc:
            if pkg == "p910nd":
                print("Pertahankan JetDirect aktif")
                missing.remove(pkg)
            else:
                raise ValueError(f"Port default {pkg} terpakai. {exc}") from exc
    if "cloudflared" in missing and Path("/usr/local/bin/cloudflared").exists():
        raise ValueError(
            "Cloudflared manual sudah ada. Pertahankan binary dan konfigurasi lama"
        )
    if not missing:
        return
    opts = [
        "-o",
        "APT::Get::Upgrade-By-Source-Package=false",
        "-o",
        "APT::Get::allow-Downgrades=false",
        "-o",
        "APT::Get::allow-Change-Held-Packages=false",
        "--no-remove",
        "--no-upgrade",
        "--no-install-recommends",
        "install",
        *missing,
    ]
    report = capture("apt-get", "-s", *opts)
    print(report)
    if apply and "tailscale" not in names:
        need(
            not re.search(r"(?m)^(?:Inst|Conf) tailscale(?::\S+)?(?:\s|$)", report),
            "APT akan memasang atau mengonfigurasi Tailscale di luar tahapnya.",
        )
    changes = apt_policy.parse(report, missing)
    metadata = {} if apt_policy.updates(changes) else None
    budget = capacity.packages(report, capture, names, apply or budget_only, metadata)
    apt_policy.justify(changes, missing, metadata)
    apt_policy.approve(changes, apply and not automatic, credentials.yes)
    if apply:
        need(changes, "Rencana APT kosong")

        def install():
            latest = capture("apt-get", "-s", *opts)
            need(
                apt_policy.actions(latest) == apt_policy.actions(report),
                "Rencana APT berubah. Ulangi simulasi dan tinjau kembali.",
            )
            with apt_policy.guard(changes) as guard:
                capacity.check(budget)
                run(
                    "apt-get",
                    "-y",
                    "-o",
                    "Dpkg::Options::=--force-confold",
                    *guard,
                    *opts,
                )
            need(all(installed(p) for p in missing), "Paket tidak lengkap")

        if "unbound" in missing or re.search(
            r"(?m)^(?:Inst|Conf) unbound(?::\S+)?(?:\s|$)", report
        ):
            need(
                "unbound" in names,
                "APT akan mengonfigurasi Unbound. Jalankan --install unbound dahulu.",
            )
            localdns.install_package(sys.modules[__name__], busy, install)
        else:
            install()


def database_units_present():
    # Some systemd versions return 1 when no unit matches a supplied glob.
    # List services first so a real systemctl failure still stops installation.
    rows = capture("systemctl", "list-unit-files", "--type=service", "--no-legend", "--no-pager")
    need(rows.strip(), "Daftar layanan systemd kosong")
    return any(re.fullmatch(r"(?:mariadb|mysql).*\.service", line.split()[0])
               for line in rows.splitlines() if line.strip())


def shinobi_interactive(script):
    """Relay the official installer. Answer only the recognized OS prompt once."""
    import pty
    import select
    import struct
    import termios
    import fcntl

    if not (sys.stdin.isatty()):
        return run("sh", str(script))
    pending = bytearray()
    answered = set()
    size = os.get_terminal_size(0)
    # Match the actual choice, independent of the other distributions.
    menu = (
        r"Select your OS[ \t]*\n(?:[^\n]*\n){0,5}?"
        r"[ \t]*1\.[ \t]+Ubuntu[ \t]*-[ \t]*Fast and Touchless[ \t]*\n"
        r"(?:[^\n]*\n){0,32}?[ \t]*={5,}[ \t]*"
    )
    prompts = (
        ("os", menu, b"1\n"),
    )
    first = True

    def relay(fd):
        nonlocal first
        data = os.read(fd, 4096)
        if first:
            first = False
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", size.lines, size.columns, 0, 0))
        if not data or len(answered) == len(prompts):
            return data
        pending.extend(data)
        del pending[:-4096]
        text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", pending.decode(errors="replace")).replace("\r", "")
        for key, pattern, reply in prompts:
            if key not in answered and re.search(r"(?:^|\n)[ \t]*" + pattern + r"\s*\Z", text):
                if select.select([fd, 0], [], [], 0.2)[0]:
                    break
                os.write(fd, reply)
                if key == "os":
                    data += b"\r\nALL-AI: otomatis memilih 1 (Ubuntu - Fast and Touchless)\r\n"
                answered.add(key)
                pending.clear()
                break
        return data

    def manual(fd):
        pending.clear()
        return os.read(fd, 1024)

    status = pty.spawn(["sh", str(script)], relay, manual)
    code = os.waitstatus_to_exitcode(status)
    if code:
        raise sp.CalledProcessError(code, ["sh", str(script)])


def shinobi(apply, approved=None, test=False):
    if Path("/home/Shinobi/INSTALL/installed.txt").is_file():
        print("Shinobi sudah ada, periksa penyimpanan rekaman standar")
        if apply:
            cctv.setup(sys.modules[__name__], cctv.storage(test)[0], approved, test=test)
        return
    need(not os.path.lexists("/home/Shinobi"), "Periksa instalasi Shinobi lama")
    if not apply:
        print("Interaktif", SHINOBI, SHASUM)
        return
    busy = listeners()
    for port in (3306, 8080):
        localdns.check(busy, "*", port, ("tcp",))
    need(
        not any(os.path.lexists(path) for path in
                ("/var/lib/mysql", "/etc/mysql/mariadb.conf.d/50-server.cnf", "/etc/my.cnf", "/run/mysqld"))
        and not any(installed(pkg) for pkg in ("mariadb-server", "mysql-server"))
        and not database_units_present(),
        "Shinobi: database atau port aktif, tinjau manual",
    )
    need(sys.stdin.isatty(), "Shinobi membutuhkan terminal")
    capacity.check(1024 * 2**20, min_ram=640)
    uuid, _ = cctv.storage(test)
    print(
        "Jangan mulai kamera sebelum pengaman HDD diverifikasi. Pilih tidak untuk autostart vendor dahulu."
    )
    with tempfile.TemporaryDirectory() as d:
        script = Path(d) / "official.sh"
        run(
            "curl",
            "-q",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "-fsSL",
            "--max-time",
            "90",
            "-o",
            str(script),
            SHINOBI,
        )
        checked(script, SHASUM)
        run("sh", "-n", str(script))
        shinobi_interactive(script)
        need(
            Path("/home/Shinobi/INSTALL/installed.txt").is_file(),
            "Verifikasi Shinobi manual",
        )
    cctv.setup(sys.modules[__name__], uuid, approved, test=test)
    print(storage_policy.clean_node_cache())


VENDORS = {
    "cloudflared": (
        "https://pkg.cloudflare.com/cloudflare-public-v2.gpg",
        "1bd95f4082b320d541bee351560fc2765aa9f9cd8efa4c9e32135e63f252721d",
        "https://pkg.cloudflare.com/cloudflared any main",
    ),
    "tailscale": (
        "https://pkgs.tailscale.com/stable/{os}/{suite}.noarmor.gpg",
        "3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39",
        "https://pkgs.tailscale.com/stable/{os} {suite} main",
    ),
    "speedtest": (
        "https://packagecloud.io/ookla/speedtest-cli/gpgkey",
        "5b8252e5f2c9ff89b5ce2006db1b59775f2a67b612d4491dcaa01b346bbcd030",
        "https://packagecloud.io/ookla/speedtest-cli/{os} {suite} main",
    ),
}


def sources(plan, names, apply):
    need(names <= set(VENDORS), "Hanya cloudflared, tailscale, speedtest")
    info = dict(
        line.split("=", 1)
        for line in Path("/etc/os-release").read_text().splitlines()
        if "=" in line
    )
    dist = info["ID"].strip('"')
    suite = info["VERSION_CODENAME"].strip('"')
    need(
        (dist, suite)
        in [("debian", "bookworm"), ("ubuntu", "jammy"), ("ubuntu", "noble")],
        "Basis OS belum didukung",
    )
    for n in sorted(names):
        key, sha, source = VENDORS[n]
        source = source.format(os=dist, suite=suite)
        url = key.format(os=dist, suite=suite)
        suffix = "asc" if n == "speedtest" else "gpg"
        keyfile = f"/usr/share/keyrings/all-ai-{n}.{suffix}"
        out = Path(f"/etc/apt/sources.list.d/all-ai-{n}.list")
        for p in [
            Path("/etc/apt/sources.list"),
            *Path("/etc/apt/sources.list.d").glob("*"),
        ]:
            if (
                p.is_file()
                and p != out
                and p.suffix in [".list", ".sources"]
                and source.split()[0] in p.read_text()
            ):
                raise ValueError(f"Sumber sudah ada: {p}")
        print("APT", source, url)
        if apply:
            data = sp.check_output(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "-fsSL",
                    "--max-time",
                    "60",
                    url,
                ]
            )
            need(digest(data) == sha, "Kunci vendor berubah")
            plan.add(keyfile, data)
        plan.add(out, f"deb [arch=arm64 signed-by={keyfile}] {source}\n")
        plan.checks.append(
            [
                "apt-get",
                "-o",
                "APT::Update::Error-Mode=any",
                "-o",
                "APT::Get::List-Cleanup=false",
                "-o",
                f"Dir::Etc::sourcelist={out}",
                "-o",
                "Dir::Etc::sourceparts=-",
                "update",
            ]
        )


def dns_ready(host="127.0.0.1", port=5335):
    return all(dns_query(host, port, proto) for proto in ("+notcp", "+tcp"))


def dns_query(host, port, proto):
    output = capture(
        "dig",
        "+short",
        "+time=3",
        "+tries=1",
        proto,
        "+ignore",
        "@" + host,
        "-p",
        str(port),
        "example.org",
        "A",
        optional=True,
    )
    return any(
        re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", s) for s in output.splitlines()
    )


def health(names):
    need(names and names <= set(SERVICES), "Pilih nama unit dari audit")
    failed = []
    for name in sorted(names):
        status = capture("systemctl", "is-active", name, optional=True)
        print(name, status)
        if status != "active":
            failed.append(name)
    if "unbound" in names and not dns_ready():
        failed.append("DNS")
    need(not failed, "Gagal: " + ", ".join(failed))


def refresh_files(plan):
    if Path(SYSTEM + cctv.UNIT).is_file():
        cctv.startup_guard(sys.modules[__name__], plan)
    config = refresh.CONFIG
    trusted(config.parent)
    refresh.config(HERE / "refresh.conf")
    if config.exists() and digest(current(config)) in {
        "6f952bdbff34fe2a9d172f2cf3231ab466a43a7b03799829acc4ecdf3ddd4b4f",
        "d9af4bb217b9ee2db72b86449a06462ed81696650f8ce90bace2f81cdab1aff2",
    }:
        plan.managed(
            config,
            (HERE / "refresh.conf").read_bytes(),
            0o600,
            prior=(
                "6f952bdbff34fe2a9d172f2cf3231ab466a43a7b03799829acc4ecdf3ddd4b4f",
                "d9af4bb217b9ee2db72b86449a06462ed81696650f8ce90bace2f81cdab1aff2",
            ),
        )
    if not config.exists():
        need(
            not config.parent.exists()
            or stat.S_IMODE(config.parent.stat().st_mode) == 0o700,
            "Periksa izin /etc/all-ai",
        )
        plan.add(config, (HERE / "refresh.conf").read_bytes(), 0o600)
    plan.managed(
        "/usr/local/share/all-ai/refresh.py",
        (HERE / "refresh.py").read_bytes(),
        prior=("61b2186e1650e957616db53e20d4cc242aea610cde0d2abcbf9b814279279cdd",
            "9315a895c69a130a3df50ed73b46c800f538b0d6fcf09f713b79fbfc64c26a0b",
                   "6b38e00474ca49ded27b359944e2eba3db763e583ce3837709893377238a1041",
            "3870e985fd7c5e862b656b5eaf9cebb5521e2caedf9501c4d110b08833b1e414",
            "ef2fd56d3c09e95adead6a091d89d6b9fa0a6a0b10ce58439285964425094b13",
            "13aa254c3fe8a83f80771dd96801469a771cc33d7cc4105c7bb74b7b1098455d",
            digest((HERE / "refresh-pre-oui.txt").read_bytes()),
            digest((HERE / "refresh-oui-v1.txt").read_bytes()),
            digest((HERE / "refresh-health-v1.txt").read_bytes()),
            digest((HERE / "refresh-full-v1.txt").read_bytes()),
            digest((HERE / "refresh-clean-dns-v1.txt").read_bytes()),
            digest((HERE / "refresh-ready-v1.txt").read_bytes()),
            digest((HERE / "refresh-app-clean-v1.txt").read_bytes()),
            digest((HERE / "refresh-emmc-v1.txt").read_bytes()),
        ),
    )
    plan.managed(
        "/usr/local/share/all-ai/telemetry.py",
        (HERE / "telemetry.py").read_bytes(),
        prior=(
            "1b55dcbe209dbf49f1180b6919eee0f2e5dcc66c54cedefb35745c87465b5d54",
            "320d3baa93686bdaa8aa70e0c43c14cf6e94707ffd9835e766ebd58d4db5ed69",
        ),
    )
    plan.add(
        "/usr/local/share/all-ai/refresh.logrotate",
        (HERE / "refresh.logrotate").read_bytes(),
    )
    plan.managed("/usr/local/bin/refresh", (HERE / "refresh").read_bytes(), 0o755,
                 prior=(digest((HERE / "refresh-wrapper-v1.txt").read_bytes()),))
    plan.managed("/usr/local/share/all-ai/storage_policy.py", (HERE / "storage_policy.py").read_bytes(),
                 prior=("967a7c544c7b93fa1a7aac7d89addd838e126a9c96584a5d365fd1c2db52bfd3",
                   digest((HERE / "storage-policy-full-v1.txt").read_bytes()),
                        digest((HERE / "storage-policy-clean-v1.txt").read_bytes()),))
    plan.managed("/usr/local/share/all-ai/emmc_guard.py", (HERE / "emmc_guard.py").read_bytes(),
                 prior=("9f898e1ef03cc3ede616c976c72a18db74813db9435d393208a32c26941550af",))
    plan.checks.append(["/bin/bash", "-n", "/usr/local/bin/refresh"])


def setup_refresh():
    plan = Plan()
    refresh_files(plan)
    units = [
        "ai-refresh.service",
        "ai-refresh.timer",
        "ai-health.service",
        "ai-health.timer",
        "ai-full-clean.service",
        "ai-full-clean.timer",
    ]
    interval = refresh.config(HERE / "refresh.conf")["interval_hours"]
    for name in units:
        body = (HERE / name).read_bytes()
        if name == "ai-refresh.timer":

            def timer(hours):
                return body.replace(
                    b"OnUnitActiveSec=6h", f"OnUnitActiveSec={hours}h".encode()
                )

            prior = {"176bbba0424b2a346b2f9cb082f5e770af22d2194091c57f47f701b8c49f5d74"}
            prior.update(digest(timer(h)) for h in range(1, 169))
            plan.managed(SYSTEM + name, timer(interval), prior=prior)
        else:
            plan.add(SYSTEM + name, body)
    if shutil.which("logrotate"):
        plan.checks.append(
            [
                "logrotate",
                "--debug",
                "-s",
                "/dev/null",
                "/usr/local/share/all-ai/refresh.logrotate",
            ]
        )
    else:
        print(
            "Logrotate belum tersedia. Gunakan --install refresh untuk melengkapi paket."
        )
    plan.checks.append(
        ["systemd-analyze", "verify", *[SYSTEM + name for name in units]]
    )
    plan.commit()
    print(
        "REFRESH siap. Uji refresh --dry-run. Gunakan --install refresh untuk migrasi dan aktivasi."
    )


def prepare_assets(args, name, folder):
    app = sys.modules[__name__]
    if name == "downloader":
        if deploy.active(app, "aria2"):
            raise deploy.Pending("Aria2 lama aktif")
        deploy.prompt_credentials(app, "2", ["aria.conf"])
        deploy.install_ytdlp(app, folder)
        args.prepared_ytdlp = True
    elif ((name == "adguard" and not AGH.exists() and not (AGH.parent / "AdGuardHome").exists())
          or (name == "ariang" and digest(current(Path("/var/www/all-ai-ariang/index.html")))
              != ariang_link.INDEX_SHA)):
        deploy.artifact(app, args, name, folder)
        args.prepared_archives[name] = args.archive, args.sha256


def verify_profile(results):
    """Recheck persistent units after the last activation. Ignore oneshot jobs."""
    app = sys.modules[__name__]
    tunnel = "ai-cloudflared" if (credentials.ROOT / "tunnel").is_file() else "cloudflared"
    expected = {
        "unbound": ("unbound",), "adguard": ("AdGuardHome", "nginx"),
        "samba": ("smbd",), "printer": ("cups", "avahi-daemon"),
        "nginx": ("nginx",), "nes": ("nginx",), "ariang": ("nginx",),
        "downloader": ("ai-aria2",), "cloudflared": (tunnel,),
        "tailscale": ("tailscaled",), "refresh": schedules.TIMERS,
        "telegram": ("ai-monitor",),
    }
    print("Verifikasi akhir. Beban sistem 1/5/15 menit:", *os.getloadavg())
    for name, units in expected.items():
        if results.get(name) != "selesai":
            continue
        try:
            inactive = [unit for unit in units if not deploy.active(app, unit)]
            need(not inactive, "Unit tidak aktif: " + ", ".join(inactive))
            if name == "unbound":
                deploy.verify_unbound(app)
            elif name == "adguard":
                localdns.verify_adguard(app)
        except (ValueError, OSError, sp.SubprocessError) as exc:
            results[name] = "gagal verifikasi: " + str(exc)


def save_progress(names, results):
    # Never persist answers, tokens, exception text or vendor command arguments.
    trusted(STATE)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    states = {name: results.get(name, "menunggu").split()[0].rstrip(":") for name in names}
    atomic(STATE / "install-progress.json", json.dumps(states).encode(), 0o600)


def main():
    cli = argparse.ArgumentParser()
    group = cli.add_mutually_exclusive_group()
    for mode in ["audit", "dry-run", "prepare", "apply", "health"]:
        group.add_argument("--" + mode, action="store_true")
    group.add_argument("--rollback", metavar="TX")
    group.add_argument("--ariang-link", action="store_true",
                       help="Tampilkan tautan pribadi untuk koneksi AriaNg otomatis")
    cli.add_argument("modules", nargs="*", help=", ".join(PACKAGES))
    for k in ["uuid", "user", "archive", "sha256"]:
        cli.add_argument("--" + k)
    cli.add_argument(
        "--install",
        action="store_true",
        help="Instalasi otomatis sesudah wizard awal, semua modul atau pilihan",
    )
    cli.add_argument("--force-shinobi", action="store_true",
                     help="Mode uji Shinobi/Tailscale: RAM 256 MiB, USB 2 GiB; tanpa kamera")
    cli.add_argument("--independent-tailscale", action="store_true",
                     help="Izinkan tahap Tailscale walau Shinobi ditunda")
    cli.add_argument("--bind")
    cli.add_argument(
        "--credentials",
        action="store_true",
        help="Pusat kredensial lokal, dapat disertai --dry-run",
    )
    cli.add_argument("--webroot", default="/var/www/website")
    cli.add_argument("--jetdirect", action="store_true")
    cli.add_argument(
        "--lpadmin",
        action="store_true",
        help="Izinkan hak pengelola printer untuk --user saat --install printer",
    )
    cli.add_argument(
        "--sshfs",
        metavar="USER@HOST:/DIR",
        help="Mount SSHFS untuk --install downloader",
    )
    cli.add_argument("--saned-lan", help="CIDR lokal untuk akses scanner")
    cli.add_argument("--sources", action="store_true")
    cli.add_argument("--blocklists", action="store_true")
    cli.add_argument("--dhcp-leases", action="store_true",
                     help="Impor 29 reservasi DHCP asli secara opsional, tanpa mengaktifkan DHCP")
    cli.add_argument(
        "--exceptions",
        action="store_true",
        help="Tambahkan pengecualian domain asli ke AdGuard",
    )
    args = cli.parse_args()
    if args.ariang_link:
        need(sys.argv[1:] == ["--ariang-link"], "Gunakan --ariang-link sendiri")
        need(os.geteuid() == 0, "Gunakan sudo")
        link = ariang_link.generate(sys.modules[__name__])
        if sys.stdout.isatty():
            print("Tautan pribadi berisi kredensial RPC. Jangan bagikan atau kirim screenshot.")
        print(link)
        return
    need(not args.force_shinobi or (args.install and "shinobi" in args.modules
         and set(args.modules) <= {"shinobi", "tailscale"}),
         "--force-shinobi hanya untuk --install shinobi [tailscale]")
    need(not args.dhcp_leases or (args.install and (not args.modules or "adguard" in args.modules)),
         "--dhcp-leases hanya untuk --install adguard")
    need(not args.lpadmin or args.install, "Gunakan --install printer untuk --lpadmin")
    need(
        not args.sshfs or args.install,
        "Gunakan --install downloader --sshfs USER@HOST:/DIR",
    )
    if args.install:
        need(
            not (
                args.apply
                or args.prepare
                or args.audit
                or args.health
                or args.credentials
                or args.rollback
                or args.sources
                or args.archive
                or args.sha256
            ),
            "Gunakan --install [--dry-run] [modul...]",
        )
        args.apply = not args.dry_run
    if args.credentials:
        need(
            not (
                args.health
                or args.apply
                or args.prepare
                or args.audit
                or args.rollback
                or args.modules
                or args.sources
                or args.blocklists
                or args.exceptions
                or args.jetdirect
                or args.user
                or args.uuid
                or args.archive
                or args.sha256
                or args.bind
            ),
            "Gunakan --credentials sendiri atau bersama --dry-run",
        )
        need(os.geteuid() == 0, "Gunakan sudo")
    if args.health:
        health(set(args.modules))
        return
    need(
        not args.sources or args.apply or args.dry_run,
        "Gunakan --apply/--dry-run --sources",
    )
    if not any(
        [args.apply, args.prepare, args.dry_run, args.rollback, args.credentials]
    ):
        need(not args.modules, "Pilih mode")
        audit()
        return
    if not args.dry_run:
        need(os.geteuid() == 0, "Gunakan sudo")
        lock = os.open(
            "/run/all-ai.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600
        )
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.rollback:
        need(re.fullmatch("tx-[a-zA-Z0-9_]+", args.rollback), "ID tidak valid")
        trusted(STATE / args.rollback)
        rollback(STATE / args.rollback)
        run("systemctl", "daemon-reload")
        return
    if args.credentials:
        need(
            version().startswith("24.")
            and capture("dpkg", "--print-architecture") == "arm64",
            "Memerlukan Armbian 24 ARM64",
        )
        credentials.wizard(sys.modules[__name__], args.dry_run)
        return
    if args.install:
        deploy.install(sys.modules[__name__], args)
        return
    names = set(args.modules or (["base"] if not args.apply else []))
    need(names and names <= set(PACKAGES), "Pilih modul dari --help")
    need(
        args.prepare or not names & {"shinobi", "refresh"} or len(names) == 1,
        "Jalankan sendiri",
    )
    need(args.prepare or not {"adguard", "ariang"} <= names, "Pisahkan arsip")
    need(
        version().startswith("24.")
        and capture("dpkg", "--print-architecture") == "arm64"
        and os.uname().machine == "aarch64",
        "Memerlukan Armbian 24 ARM64",
    )
    need(Path("/run/systemd/system").is_dir(), "systemd tidak aktif")
    if args.sources:
        plan = Plan()
        sources(plan, names, args.apply)
        if args.apply:
            plan.commit()
        return
    if "refresh" in names:
        need(names == {"refresh"}, "Jalankan refresh terpisah")
        if args.prepare:
            setup_refresh()
        else:
            refresh.low_priority()
            settings = refresh.config(HERE / "refresh.conf")
            notes, alerts, _ = refresh.inspect(settings, args.dry_run)
            print(*notes, sep="\n")
            for item in alerts:
                print("Peringatan:", item)
        return
    busy = listeners()
    if args.saned_lan:
        need("printer" in names, "--saned-lan perlu printer")
    if args.jetdirect:
        need("printer" in names, "--jetdirect perlu printer")
    if args.blocklists or args.exceptions:
        need("adguard" in names, "--blocklists perlu adguard")
    if args.prepare or args.dry_run:
        apt(names, args.prepare, busy)
        if args.prepare:
            print(
                "Tahap paket selesai. Jalankan --dry-run lalu --apply untuk konfigurasi."
            )
            return
    else:
        missing = [
            p
            for p in packages(names)
            if not installed(p)
            and not (p == "p910nd" and localdns.tcp_busy(busy, 9100))
        ]
        need(not missing, "Jalankan --prepare lebih dulu: " + ", ".join(missing))
    if "shinobi" in names:
        shinobi(args.apply)
        return
    plan = Plan()
    if (credentials.ROOT / credentials.PROFILE).is_file() and names & {
        "downloader",
        "samba",
        "nginx",
        "nes",
        "printer",
    }:
        credentials.defaults(sys.modules[__name__], args, names)
    args.bind = args.bind or "127.0.0.1"
    modules(plan, args, names, busy)
    for p in plan.files:
        print("Rencana:", p)
    for cmd in plan.checks:
        print("Validasi:", cmd[0])
    if args.apply:
        plan.commit()
        if names & {
            "telegram",
            "downloader",
            "cloudflared",
            "adguard",
            "samba",
            "tailscale",
            "shinobi",
        }:
            print("Pengaturan akun dan kredensial: sudo bash ALL-AI --credentials")
    print("Selesai. Aktivasi layanan terpisah, baca AI.d/README.md.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            "Gagal:",
            (
                exc
                if isinstance(exc, (OSError, ValueError, sp.CalledProcessError))
                else type(exc).__name__
            ),
            file=sys.stderr,
        )
        sys.exit(1)
