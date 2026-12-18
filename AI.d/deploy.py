"""Automatic installation after a single credential wizard. Never execute legacy installers."""

from contextlib import nullcontext
import staged
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time
from types import SimpleNamespace

ORDER = "base drive unbound adguard samba moc printer nginx nes downloader ariang speedtest cloudflared shinobi tailscale refresh telegram".split()
GROUPS = {"nginx", "ariang", "nes"}
ARCHIVES = {
    "adguard": (
        "https://github.com/AdguardTeam/AdGuardHome/releases/download/v1.0.2/AdGuardHome_linux_arm64.tar.gz",
        "811d8c8a0ef66cc2950b98b0becf62d2f065b0306d2d8b5fba4f60c763ea0835",
    ),
    "ariang": (
        "https://github.com/mayswind/AriaNg/releases/download/1.3.15/AriaNg-1.3.15-AllInOne.zip",
        "9918932af1ab0ae3924b938b1c5195b6491dacf15908ac0dc440fdba660ac280",
    ),
}


class Pending(Exception):
    pass


def select(modules):
    names = set(modules or ORDER)
    if not names <= set(ORDER):
        raise ValueError("Modul tidak dikenal")
    if "adguard" in names:
        names.add("unbound")
    if "telegram" in names:
        names.add("refresh")
    if "downloader" in names:
        names.add("ariang")
    return [n for n in ORDER if n in names]


def active(app, name):
    return app.capture("systemctl", "is-active", name, optional=True) == "active"


def ensure(app, name, changed=False, reload=False):
    if active(app, name):
        state = app.capture("systemctl", "is-enabled", name, optional=True)
        if state in ("disabled", "enabled-runtime"):
            app.run("systemctl", "enable", name)
        if changed:
            app.run("systemctl", "reload" if reload else "restart", name)
    else:
        app.run("systemctl", "enable", "--now", name)
    app.need(active(app, name), "Layanan belum aktif: " + name)


def artifact(app, args, name, folder):
    if name in getattr(args, "prepared_archives", {}):
        args.archive, args.sha256 = args.prepared_archives[name]
        return
    app.capacity.check((96 if name == "adguard" else 16) * 2**20)
    url, sha = ARCHIVES[name]
    dest = folder / url.rsplit("/", 1)[1]
    app.run(
        "curl",
        "-q",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "-fsSL",
        "--retry",
        "2",
        "--max-time",
        "180",
        "-o",
        str(dest),
        url,
    )
    app.checked(dest, sha)
    args.archive = str(dest)
    args.sha256 = sha


def install_ytdlp(app, folder):
    """Fetch official ARM64 standalone and verify release checksum before installation."""
    app.capacity.check(128 * 2**20)
    base = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
    asset = "yt-dlp_linux_aarch64"
    for name in (asset, "SHA2-256SUMS"):
        app.run("curl", "-q", "--proto", "=https", "--proto-redir", "=https",
                "-fsSL", "--retry", "2", "--max-time", "180", "--max-filesize",
                str(96 * 2**20), "-o", str(folder / name), base + name)
    sums = (folder / "SHA2-256SUMS").read_text().splitlines()
    matches = [line.split()[0] for line in sums
               if len(line.split()) == 2 and line.split()[1].lstrip("*") == asset]
    app.need(len(matches) == 1 and re.fullmatch(r"[0-9a-f]{64}", matches[0]),
             "Checksum yt-dlp resmi tidak ditemukan")
    body = app.checked(folder / asset, matches[0])
    app.need(body[:4] == b"\x7fELF" and body[4:6] == b"\x02\x01"
             and body[18:20] == b"\xb7\x00", "Binary yt-dlp bukan ELF ARM64")
    dest = Path("/usr/local/bin/yt-dlp")
    app.trusted(dest.parent)
    previous = app.current(dest)
    plan = app.Plan()
    plan.add(dest, body, 0o755, replace=previous is not None)
    plan.checks.append(["/usr/sbin/runuser", "-u", "nobody", "--",
                        str(dest), "--version"])
    plan.commit()


def configure(app, args, name):
    plan = app.Plan()
    app.modules(plan, args, {name}, app.listeners())
    return plan.commit()


def prompt_credentials(app, choice, files):
    if not all(app.credentials.private(app, key) for key in files):
        raise Pending("lengkapi --credentials")


def stage_drive(app, args):
    disk, fs = app.drives.install(app, args)
    print("Drive aktif", disk.uuid, fs)


def lan(app, preferred=None):
    """Prefer the active default route. Exclude tunnels, link-local and public WAN."""
    try:
        links = json.loads(app.capture("ip", "-j", "-4", "addr", "show"))
        routes = json.loads(app.capture("ip", "-j", "-4", "route", "show", "default"))
        choices = []
        for link in links:
            name = link["ifname"]
            if (
                "UP" not in link.get("flags", [])
                or link.get("operstate") == "DOWN"
                or re.match(
                    r"^(lo$|tailscale|docker|br-|veth|tun|tap|wg|virbr|zt)", name
                )
            ):
                continue
            for info in link["addr_info"]:
                if (
                    info.get("scope") != "global"
                    or info.get("deprecated")
                    or info.get("tentative")
                ):
                    continue
                ip = ipaddress.IPv4Interface(f"{info['local']}/{info['prefixlen']}")
                if not any(
                    ip.ip in ipaddress.ip_network(net)
                    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
                ):
                    continue
                metric = min(
                    (int(r.get("metric", 0)) for r in routes if r.get("dev") == name),
                    default=2**32,
                )
                choices.append(
                    (str(ip.ip) != preferred, metric, name, str(ip.ip), str(ip.network))
                )
        if choices:
            return min(choices)[-2:]
    except (KeyError, ValueError, TypeError, OSError, sp.SubprocessError):
        pass
    return "127.0.0.1", None


def summary(app, args, results):
    print("\nHasil per modul")
    for name, value in results.items():
        print(name, value)
    retry = [name for name, result in results.items() if result != "selesai"]
    if retry:
        print("Lanjutkan setelah memperbaiki penyebab: bash ALL-AI --install", *retry)
    print(
        "IP LAN",
        args.lan if args.lan != "127.0.0.1" else "tidak terdeteksi",
        "bind",
        args.bind,
    )
    app.capacity.describe()
    print("Root/eMMC tersedia", shutil.disk_usage("/").free // 2**20, "MiB")
    try:
        if app.EXT.is_mount():
            source, fs = app.capture(
                "findmnt",
                "-nr",
                "--nofsroot",
                "-M",
                str(app.EXT),
                "-o",
                "SOURCE,FSTYPE",
            ).split()
            uuid = (
                app.capture("lsblk", "-ndo", "UUID", source, optional=True)
                if source.startswith("/dev/")
                else "-"
            )
            print("UUID aktif", uuid or "-", "filesystem", fs)
        else:
            print("UUID aktif - filesystem -")
    except (OSError, ValueError, TypeError, sp.SubprocessError):
        print("UUID aktif dan filesystem tidak terbaca")


def activate_dns(app, unit, tx, was_active, verify):
    """Enable only after functional checks. Restore the previous service state."""
    try:
        if not was_active or unit == "AdGuardHome":
            app.run("systemctl", "start", unit)
        elif tx:
            app.run("systemctl", "restart", unit)
        app.need(active(app, unit), "Layanan belum aktif: " + unit)
        verify(app)
        if not was_active or app.capture("systemctl", "is-enabled", unit, optional=True) in ("disabled", "enabled-runtime"):
            app.run("systemctl", "enable", unit)
    except BaseException:
        if tx or not was_active:
            if active(app, unit):
                app.run("systemctl", "stop", unit)
            if tx:
                if unit == "AdGuardHome":
                    rollback_adguard(app, tx)
                else:
                    app.rollback(tx)
            if was_active:
                app.run("systemctl", "start", unit)
            app.localdns.system_dns(app)
        raise


def verify_unbound(app):
    app.localdns.effective(app)
    app.capture("unbound-checkconf")
    app.need(
        app.dns_ready(), "Tes DNS TCP/UDP 5335 gagal. Periksa waktu dan DoT TCP 853."
    )
    app.localdns.system_dns(app)


def stage_unbound(app, args):
    app.localdns.system_dns(app)
    was_active = active(app, "unbound")
    plan = app.Plan()
    app.modules(plan, args, {"unbound"}, app.listeners())
    if was_active and plan.files:
        app.localdns.fallback(app, "unbound")
        if not getattr(args, "automatic", False) and not app.credentials.yes(
            "Unbound aktif. Terapkan konfigurasi port 5335 saat pemeliharaan ini?"
        ):
            raise Pending("migrasi Unbound ditunda")
    tx = plan.commit()
    activate_dns(app, "unbound", tx, was_active, verify_unbound)


def adguard_hosts(app, args, raw):
    busy = app.listeners()
    args.dns_bind = None
    try:
        return app.localdns.adguard(raw, busy)
    except ValueError as exc:
        hosts, _ = app.localdns.endpoints(raw)
        if not any(h in ("0.0.0.0", "::", "*") for h in hosts):
            raise
        print(exc)
        addr = app.local_address(args.bind)
        if ipaddress.ip_address(addr).is_loopback:
            raise Pending(
                "Wildcard DNS bentrok. Ulangi --install adguard --bind IP_LAN atau pilih IP LAN di wizard."
            )
        result = app.localdns.adguard(raw, busy, addr)
        if not (
            args.narrow
            if getattr(args, "automatic", False)
            else app.credentials.yes(f"Ganti wildcard DNS AdGuard dengan {addr}?")
        ):
            raise Pending("bind AdGuard dipertahankan")
        args.dns_bind = addr
        return result


def wait_adguard(app):
    # A service can be active before its DNS listeners or rewritten YAML are ready.
    for attempt in range(6):
        try:
            app.need(active(app, "AdGuardHome"), "Periksa unit AdGuardHome")
            app.localdns.verify_adguard(app)
            return
        except (ValueError, OSError, sp.SubprocessError):
            if attempt == 5:
                raise
            time.sleep(1)


def rollback_adguard(app, tx):
    try:
        app.rollback(tx)
    except ValueError as exc:
        if "File atau izin berubah" not in str(exc):
            raise
        raise Pending(
            f"YAML/izin berubah setelah aktivasi. Konfigurasi dan backup {tx.name} "
            "dipertahankan. Tinjau journalctl -u AdGuardHome lalu --install adguard"
        ) from exc


def stage_adguard(app, args, folder):
    app.need(app.dns_ready(), "Unbound belum siap")
    app.localdns.system_dns(app)
    args.combined_filters = not app.AGH.is_file()
    if args.combined_filters:
        app.adguard_filters.install(app)
    binary = app.AGH.parent / "AdGuardHome"
    if not app.AGH.is_file():
        if not binary.exists():
            artifact(app, args, "adguard", folder)
            configure(app, args, "adguard")
        if active(app, "AdGuardHome"):
            raise Pending(
                "wizard vendor AdGuard sudah aktif. Selesaikan wizard sebelum melanjutkan"
            )
        import bcrypt
        import yaml

        account = args.secrets.pop("adguard", None)
        if not account:
            raise Pending("lengkapi admin AdGuard melalui --install adguard")
        addr = app.local_address(args.bind)
        busy = app.listeners()
        app.localdns.check(busy, addr, 3000, ("tcp",))
        app.localdns.check(busy, addr, 53)
        user, password = account
        initial = {
            "schema_version": 35,
            "log": {"enabled": True},
            "http": {"address": addr + ":3000"},
            "users": [
                {
                    "name": user,
                    "password": bcrypt.hashpw(
                        password.encode(), bcrypt.gensalt(10)
                    ).decode(),
                }
            ],
            "dns": {
                "bind_hosts": [addr],
                "port": 53,
                "upstream_dns": ["127.0.0.1:5335"],
            },
            "dhcp": {"enabled": False},
        }
        body = app.dns_config(
            yaml.safe_dump(initial, sort_keys=False), args.blocklists, args.exceptions,
            combined=True,
        )
        plan = app.Plan()
        plan.add(app.AGH, body, 0o600)
        app.adguard_filters.lease_plan(app, plan, args, body)
        plan.checks.append(
            [
                str(binary),
                "--check-config",
                "-c",
                str(app.AGH),
                "-w",
                str(app.AGH.parent),
            ]
        )
        install = (
            app.capture(
                "systemctl",
                "show",
                "AdGuardHome",
                "-p",
                "LoadState",
                "--value",
                optional=True,
            )
            == "not-found"
        )
        tx = plan.commit()
        try:
            if install:
                app.run(str(binary), "-s", "install")
            elif not active(app, "AdGuardHome"):
                app.run("systemctl", "start", "AdGuardHome")
            wait_adguard(app)
            app.run("systemctl", "enable", "AdGuardHome")
        except BaseException:
            if active(app, "AdGuardHome"):
                app.run("systemctl", "stop", "AdGuardHome")
            if (
                install
                and app.capture("systemctl", "is-enabled", "AdGuardHome", optional=True)
                == "enabled"
            ):
                app.run("systemctl", "disable", "AdGuardHome")
            if tx:
                rollback_adguard(app, tx)
            app.localdns.system_dns(app)
            raise
        return
    app.localdns.system_dns(app)
    app.need(
        not app.AGH.stat().st_mode & 0o007,
        "Batasi izin AdGuardHome.yaml sebelum integrasi",
    )
    old = app.AGH.read_text()
    hosts = adguard_hosts(app, args, old)
    args.reduce_cache = False  # An existing explicit cache may be user-defined.
    was_active = active(app, "AdGuardHome")
    if was_active:
        if (
            app.dns_config(
                old, args.blocklists, args.exceptions, hosts, args.reduce_cache,
                combined=args.combined_filters,
            )
            == old
            and not getattr(args, "dhcp_leases", False)
        ):
            app.localdns.verify_adguard(app)
            print("Konfigurasi DNS sudah sesuai")
            return
        app.localdns.fallback(app, "AdGuardHome")
        if not getattr(args, "automatic", False) and not app.credentials.yes(
            "DNS cadangan tersedia? Hentikan AdGuard sebentar untuk mengubah DNS?"
        ):
            raise Pending("perlu jendela pemeliharaan DNS")
        app.run("systemctl", "stop", "AdGuardHome")
    try:
        if was_active:
            app.localdns.system_dns(app)
        if was_active:
            # Vendor persists runtime state at shutdown. Replan from the final file.
            current = app.current(app.AGH)
            app.need(current and app.AGH.stat().st_uid == os.getuid()
                     and not app.AGH.stat().st_mode & 0o027, "Periksa izin YAML setelah stop")
            if current != old.encode():
                adguard_hosts(app, args, current.decode())
        else:
            app.need(app.AGH.read_text() == old, "Konfigurasi AdGuard berubah selama setup")
        tx = configure(app, args, "adguard")
    except BaseException:
        if was_active:
            app.run("systemctl", "start", "AdGuardHome")
        raise
    activate_dns(app, "AdGuardHome", tx, was_active, wait_adguard)


def stage_tailscale(app, args=None):
    ensure(app, "tailscaled")
    status = json.loads(
        app.capture("tailscale", "status", "--json", optional=True) or "{}"
    )
    if status.get("BackendState") == "Running":
        print("Sesi Tailscale aktif, SSH dan rute tetap")
        return
    if status.get("BackendState") != "NeedsLogin" or not args or not args.login:
        raise Pending(
            "login resmi melalui --credentials, sesi dan rute lama dipertahankan"
        )
    argv = ["tailscale", "up", "--ssh"]
    raw = args.subnet if args.route else None
    if raw:
        network = ipaddress.IPv4Network(raw)
        app.need(
            network.is_private
            and not network.is_loopback
            and not network.is_link_local,
            "Pilih subnet LAN privat",
        )
        links = json.loads(app.capture("ip", "-j", "-4", "addr", "show"))
        app.need(
            any(
                network
                == ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network
                for dev in links
                for a in dev["addr_info"]
            ),
            "Bukan subnet lokal",
        )
        if Path("/proc/sys/net/ipv4/ip_forward").read_text().strip() != "1":
            plan = app.Plan()
            plan.add(
                "/etc/sysctl.d/90-all-ai-forward.conf", "net.ipv4.ip_forward = 1\n"
            )
            plan.checks.append(["sysctl", "-p", "/etc/sysctl.d/90-all-ai-forward.conf"])
            plan.commit()
        argv.append("--advertise-routes=" + str(network))
        print("Setujui rute dan kebijakan SSH di panel Tailscale.")
    app.run(*argv)
    app.need(
        json.loads(app.capture("tailscale", "status", "--json"))["BackendState"]
        == "Running",
        "Tailscale belum siap",
    )


def verify_bot_identity(app):
    """The privileged worker must resolve the actual non-root DynamicUser."""
    entry = app.capture("getent", "passwd", "ai-monitor", optional=True).split(":")
    app.need(len(entry) == 7 and entry[0] == "ai-monitor"
             and entry[2].isdigit() and int(entry[2]) > 0,
             "DynamicUser ai-monitor tidak dikenali; periksa libnss-systemd dan NSS passwd")
    runtime = Path("/run/ai-monitor")
    app.need(runtime.resolve() == runtime and runtime.is_dir()
             and runtime.stat().st_uid == int(entry[2])
             and runtime.stat().st_mode & 0o777 == 0o700,
             "Identitas atau izin runtime ai-monitor tidak sesuai")


def switch_bot(app, changed, approved=None):
    old = "armbianbot.service"
    new = "ai-monitor.service"
    running = active(app, old)
    enabled = app.capture("systemctl", "is-enabled", old, optional=True) == "enabled"
    if (running or enabled) and not (
        approved
        if approved is not None
        else app.credentials.yes(
            "Alihkan ke satu bot? Hentikan dan nonaktifkan armbianbot lama, simpan semua filenya?"
        )
    ):
        raise Pending("bot lama tetap digunakan")
    already = active(app, new)
    new_enabled = app.capture("systemctl", "is-enabled", new, optional=True)
    app.need(not (already and running), "Dua bot aktif, periksa manual")
    app.need(new_enabled in ("enabled", "disabled"), "Status enable bot baru tidak dikenal")
    try:
        if enabled:
            app.run("systemctl", "disable", old)
        if running:
            app.run("systemctl", "stop", old)
        ensure(app, new, changed)
        ready = Path("/run/ai-monitor/ready")
        for attempt in range(30):
            if active(app, new) and active(app, "ai-actions.path") and ready.is_file():
                pid = app.capture("systemctl", "show", new, "-p", "MainPID", "--value")
                if (
                    not ready.is_symlink()
                    and ready.stat().st_size < 20
                    and ready.read_text() == pid
                    and pid != "0"
                ):
                    verify_bot_identity(app)
                    return
            time.sleep(2)
        raise ValueError("Bot belum siap. Periksa token dan koneksi Telegram.")
    except BaseException:
        app.run("systemctl", "stop", new)
        app.run("systemctl", "enable" if new_enabled == "enabled" else "disable", new)
        if enabled:
            app.run("systemctl", "enable", old)
        if running:
            app.run("systemctl", "start", old)
        elif already:
            app.run("systemctl", "start", new)
        raise


def mount_sshfs(app, args, dest):
    remote = args.sshfs
    match = re.fullmatch(
        r"([a-z_][a-z0-9_-]*)@([A-Za-z0-9][A-Za-z0-9.-]*):(/[A-Za-z0-9_./-]+)", remote
    )
    app.need(
        match and ".." not in Path(match[3]).parts and match[1] != "root",
        "Gunakan user biasa, host dan path absolut tanpa spasi",
    )
    app.need(dest.resolve() == dest, "Symlink tujuan ditolak")
    if dest.is_mount():
        app.need(
            app.capture("findmnt", "-nr", "-M", str(dest), "-o", "SOURCE") == remote,
            "Mount lama berbeda",
        )
        return
    app.need(
        not dest.exists() or (dest.is_dir() and not any(dest.iterdir())),
        "Tujuan tidak kosong",
    )
    raw = Path("/etc/fstab").read_text()
    entries = [r for r in app.entries(raw) if r[0] == remote or r[1] == str(dest)]
    user = pwd.getpwnam(app.account(args.user))
    opts = f"_netdev,nofail,x-systemd.mount-timeout=30s,nodev,nosuid,noexec,allow_other,default_permissions,uid={user.pw_uid},gid={user.pw_gid},umask=0077,reconnect,BatchMode=yes,StrictHostKeyChecking=yes,ServerAliveInterval=30,ServerAliveCountMax=3"
    line = f"{remote} {dest} fuse.sshfs {opts} 0 0"
    app.need(not entries or entries == [line.split()], "Konfigurasi mount sudah ada")
    app.trusted(dest.parent)
    dest.mkdir(mode=0o755, parents=True, exist_ok=True)
    plan = app.Plan()
    if not entries:
        plan.add("/etc/fstab", raw.rstrip("\n") + "\n" + line + "\n", replace=True)
    plan.checks.append(["findmnt", "--verify", "--tab-file", "/etc/fstab"])
    tx = plan.commit()
    try:
        app.run("mount", str(dest))
        app.need(dest.is_mount(), "Mount SSHFS belum siap")
    except BaseException:
        if tx and not dest.is_mount():
            app.rollback(tx)
            app.run("systemctl", "daemon-reload")
        raise


def setup_dest(app, user):
    dest = app.EXT / "Downloads/IDM"
    if not dest.is_mount():
        app.drives.directory("Downloads/IDM", pwd.getpwnam(app.account(user)))
    app.need(dest.is_dir() and dest.resolve() == dest, "Periksa tujuan unduhan")
    app.run("runuser", "-u", app.account(user), "--", "test", "-w", str(dest))


def verified_storage(app, args, name):
    if name not in {"samba", "nes", "downloader", "shinobi"} or (
        name == "downloader" and args.sshfs
    ):
        return
    keys = None if app.drives.CONFIG.exists() else app.drives.DEFAULTS
    disk, fs = app.drives.active(keys)
    if name == "shinobi":
        if disk.fs == "vfat":
            raise Pending(
                "FAT32 membatasi satu file di bawah 4 GiB. Gunakan HDD lain untuk CCTV."
            )
        if not args.cameras:
            raise Pending(
                "pastikan backup dan kamera berhenti sebelum menjalankan Shinobi"
            )
    print("Media", disk.uuid, fs)


def grant_audio(app, name):
    user = app.account(name)
    if "audio" not in app.capture("id", "-nG", user).split():
        app.run("usermod", "-a", "-G", "audio", user)


def cups_lan(app, path=Path("/etc/cups/cupsd.conf")):
    """Use CUPS's own local-network policy, never --remote-any."""
    ensure(app, "cups")
    wanted = {"_remote_admin=1", "_share_printers=1", "_remote_any=0"}
    if wanted <= set(app.capture("cupsctl").splitlines()):
        app.run("cupsd", "-t")
        return
    app.trusted(path.parent)
    original = app.current(path)
    app.need(original is not None, "Konfigurasi CUPS tidak ditemukan")
    attrs = path.stat()
    app.need(attrs.st_uid == 0 and not os.listxattr(path),
             "Tinjau kepemilikan atau ACL konfigurasi CUPS")
    app.trusted(app.STATE)
    app.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="cups-", dir=app.STATE))
    app.atomic(backup / "cupsd.conf", original, 0o600)
    print("Backup CUPS:", backup, flush=True)
    try:
        app.run("cupsctl", "--remote-admin", "--share-printers", "--no-remote-any")
        app.run("cupsd", "-t")
        app.run("systemctl", "restart", "cups")
        app.need(active(app, "cups"), "CUPS belum aktif")
        app.need(wanted <= set(app.capture("cupsctl").splitlines()),
                 "Kebijakan akses lokal CUPS belum sesuai")
    except BaseException:
        app.atomic(path, original, attrs.st_mode & 0o7777, attrs.st_uid, attrs.st_gid)
        app.run("cupsd", "-t")
        app.run("systemctl", "restart", "cups")
        raise


def grant_lpadmin(app, name):
    user = app.account(name)
    if "lpadmin" not in app.capture("id", "-nG", user).split():
        app.run("usermod", "-a", "-G", "lpadmin", user)


def stage(app, args, name, folder):
    if name == "base":
        return
    if name == "drive":
        return stage_drive(app, args)
    if name == "adguard":
        return stage_adguard(app, args, folder)
    if name == "shinobi":
        if getattr(args, "force_shinobi", False):
            return app.shinobi(True, approved=args.cameras, test=True)
        return app.shinobi(True, approved=args.cameras)
    if name == "refresh":
        if getattr(args, "schedule_error", None):
            # Manual REFRESH and Telegram need the files, not systemd timers.
            plan = app.Plan()
            app.refresh_files(plan)
            plan.commit()
            raise Pending(args.schedule_error)
        app.setup_refresh()
        app.schedules.activate(app, migrate=args.migrate)
        return
    if name == "telegram":
        app.need(app.refresh.CONFIG.exists(), "Siapkan REFRESH dahulu")
        prompt_credentials(app, "1", ["token", "owner"])
    if name == "samba":
        app.drives.directory("Bersama", pwd.getpwnam(app.account(args.user)))
    if name == "nes":
        app.drives.directory(
            "Dokumen/Software/GAMES/STB", pwd.getpwnam(args.user) if args.user else None
        )
        app.run(
            "runuser",
            "-u",
            "www-data",
            "--",
            "test",
            "-x",
            str(app.EXT / "Dokumen/Software/GAMES/STB"),
        )
    if name == "downloader":
        if active(app, "aria2"):
            raise Pending("Aria2 lama aktif, jangan jalankan dua RPC")
        if args.sshfs:
            mount_sshfs(app, args, app.EXT / "Downloads/IDM")
        setup_dest(app, app.account(args.user))
        prompt_credentials(app, "2", ["aria.conf"])
        if not getattr(args, "prepared_ytdlp", False):
            install_ytdlp(app, folder)
    if name == "ariang":
        if active(app, "ariang"):
            raise Pending("AriaNg lama aktif")
        web = Path("/var/www/all-ai-ariang/index.html")
        if (
            app.digest(app.current(web))
            == "473a95edb87511849294ad3afeea11255ac01d2e82fe2082a5c393ae90430689"
        ):
            plan = app.Plan()
            app.ariang_site(plan, args.bind, app.listeners())
            return bool(plan.commit())
        artifact(app, args, name, folder)
    if name == "cloudflared" and not app.credentials.legacy_tunnel(app):
        prompt_credentials(app, "3", ["tunnel"])
    if name == "unbound":
        return stage_unbound(app, args)
    previous_bot = name == "telegram" and active(app, "ai-monitor.service")
    tx = configure(app, args, name)
    if name == "samba":
        if "samba" in args.secrets or not app.credentials.samba_exists(app, args.user):
            secret = args.secrets.pop("samba", None)
            if not secret:
                raise Pending("akun Samba belum ada")
            sp.run(
                ["smbpasswd", "-s", "-a", args.user],
                input=(secret + "\n") * 2,
                text=True,
                check=True,
                timeout=30,
            )
            app.need(
                app.credentials.samba_exists(app, args.user),
                "Akun Samba belum terverifikasi",
            )
        ensure(app, "smbd", bool(tx), reload=True)
        if getattr(args, "new_nmbd", False) and app.capture(
                "systemctl", "is-enabled", "nmbd", optional=True) == "enabled":
            ensure(app, "nmbd")
    if name == "moc":
        grant_audio(app, args.user)
        print(
            "Masuk ulang ke sesi audio. Jalankan moc432. Pemutar bawaan tetap di /usr/bin/mocp."
        )
    if name == "printer":
        if getattr(args, "secrets", {}).get("printer"):
            app.credentials.set_cups(app, args.user, args.secrets.pop("printer"))
        cups_lan(app)
        if getattr(args, "lpadmin", False):
            grant_lpadmin(app, args.user)
        ensure(app, "avahi-daemon")
        if args.saned_lan:
            ensure(app, "saned.socket")
        if args.jetdirect:
            ensure(app, "p910nd", bool(tx))
        print("Uji perangkat dengan lpstat -t dan scanimage -L")
    if name == "telegram":
        try:
            switch_bot(app, bool(tx), getattr(args, "switch_bot", False))
        except BaseException:
            if tx:
                app.rollback(tx)
                app.run("systemctl", "daemon-reload")
                if previous_bot and not active(app, "armbianbot.service"):
                    app.run("systemctl", "restart", "ai-monitor.service")
            raise
        notes, alerts = [], []
        app.refresh.update_oui(False, notes, alerts)
        for message in notes + alerts:
            print(message)
    if name == "downloader":
        ensure(app, "ai-aria2", bool(tx))
    if name == "cloudflared":
        if (app.credentials.ROOT / "tunnel").is_file():
            ensure(app, "ai-cloudflared", bool(tx))
        elif not active(app, "cloudflared"):
            raise Pending("konektor vendor belum aktif")
    if name == "tailscale":
        stage_tailscale(app, args)
    return bool(tx)


def install(app, options):
    names = select(options.modules)
    if getattr(options, "lpadmin", False):
        app.need(
            "printer" in names and options.user, "--lpadmin perlu printer dan --user"
        )
    if options.sshfs:
        app.need("downloader" in names, "--sshfs memerlukan downloader")
    print("Urutan instalasi:", ", ".join(names))
    print("Paket unik:", " ".join(app.packages(names)))
    for name in names:
        if name in ARCHIVES:
            print("Arsip terkunci", *ARCHIVES[name])
    target = (
        app.version().startswith("24.")
        and app.capture("dpkg", "--print-architecture") == "arm64"
        and os.uname().machine == "aarch64"
        and Path("/run/systemd/system").is_dir()
    )
    if options.dry_run and not target:
        print(
            "Pratinjau saja. Simulasi APT dan pemeriksaan perangkat memerlukan Armbian 24 ARM64."
        )
        return
    app.need(
        target,
        "Gunakan terminal Armbian 24 ARM64 dengan systemd",
    )
    blocked = {}
    try:
        cfg = (
            app.credentials.profile(app)
            if not options.dry_run or os.geteuid() == 0
            else {}
        )
    except (ValueError, OSError):
        cfg = {}
        blocked = {
            m: "Periksa isi dan izin /etc/all-ai/profile.json"
            for m in (
                "drive",
                "samba",
                "downloader",
                "nginx",
                "nes",
                "printer",
                "adguard",
            )
        }
        print("Profil tidak aman atau tidak terbaca, modul terkait ditunda")
    lan_ip, subnet = lan(app, cfg.get("bind"))
    bind = options.bind or lan_ip
    args = SimpleNamespace(
        **{
            **vars(options),
            "user": options.user or cfg.get("user"),
            "bind": bind,
            "lan": lan_ip,
            "subnet": subnet,
            "automatic": True,
            "saved_user": cfg.get("user"),
            "blocked": blocked,
            "secrets": {},
            "login": False,
            "route": False,
            "cameras": False,
            "switch_bot": False,
            "narrow": False,
            "migrate": False,
            "schedule_error": None,
        }
    )
    print("IP LAN", lan_ip, "bind", bind)
    if options.dry_run:
        app.audit()
        if "drive" in names:
            raw = app.drives.CONFIG.read_text() if app.drives.CONFIG.is_file() else ""
            keys = app.drives.registered(app.drives.merge(raw, options.uuid))
            print("UUID terdaftar", ", ".join(keys))
            app.drives.legacy(app.drives.FSTAB.read_text(), keys)
        pending = set()
        for name in sorted(set(names) & set(app.VENDORS)):
            policy = app.capture("apt-cache", "policy", name, optional=True)
            if not app.installed(name) and (
                "Candidate:" not in policy or "Candidate: (none)" in policy
            ):
                pending.add(name)
        if pending:
            print(
                "Simulasi paket vendor menunggu indeks APT:", ", ".join(sorted(pending))
            )
        busy = app.listeners()
        app.apt(set(names) - pending, False, busy, sshfs=bool(options.sshfs))
        if "adguard" in names:
            if app.AGH.is_file():
                try:
                    app.localdns.adguard(app.AGH.read_text(), busy)
                except ValueError as exc:
                    print(exc)
                    if bind == "127.0.0.1":
                        raise
                    app.localdns.adguard(
                        app.AGH.read_text(), busy, app.local_address(bind)
                    )
                    print(
                        "Perubahan wildcard DNS memerlukan persetujuan saat instalasi."
                    )
            else:
                app.localdns.check(busy, "*", 3000, ("tcp",), "AdGuardHome")
                app.localdns.check(busy, app.local_address(bind), 53)
        return
    results = {}
    low_ram = getattr(options, "force_shinobi", False)
    try:
        if low_ram:
            app.capacity.TEST_LOW_RAM = True
            print("MODE UJI: jangan mulai rekaman, awasi RAM/swap dan ruang eMMC.")
        app.run("/bin/bash", str(Path(__file__).with_name("preflight.sh")))
        run_install(app, options, args, names, results)
    except KeyboardInterrupt:
        for name in names:
            if results.get(name, "siap") == "siap":
                results[name] = "ditunda: instalasi terputus"
        if names == ORDER:
            app.save_progress(names, results)
        print("Instalasi dihentikan. Ulangi perintah instalasi untuk melanjutkan.")
        raise SystemExit(130) from None
    except (ValueError, OSError, sp.SubprocessError) as exc:
        for name in names:
            results.setdefault(name, "ditunda: " + args.blocked.get(name, "prasyarat gagal"))
        print("Prasyarat gagal:", exc)
        raise
    finally:
        if low_ram:
            app.capacity.TEST_LOW_RAM = False
        args.secrets.clear()
        summary(app, args, results)
    app.ariang_link.after_install(app, results)
    if results and any(v.startswith("ditunda") for v in results.values()) and not any(
            v.startswith("gagal") for v in results.values()):
        print("Ada tahapan tertunda. Gunakan daftar perintah di atas.")
        raise SystemExit(2)
    app.need(
        all(v == "selesai" for v in results.values()),
        "Tahap tertunda/gagal dapat dijalankan ulang dengan --install NAMA",
    )


def run_install(app, options, args, names, results):
    app.capacity.describe()
    app.capacity.check()
    app.credentials.collect(app, args, names)
    app.capacity.check()
    selected = set(names) - args.blocked.keys()
    need_curl = bool(selected & (
        set(app.VENDORS) | set(ARCHIVES) | {"shinobi", "base"}
    )) and not shutil.which("curl")
    index_names = selected | ({"base"} if need_curl else set())
    apt_work = app.apt_update_if_needed(index_names, bool(options.sshfs))
    if need_curl:
        app.apt({"base"}, True, app.listeners(), automatic=True)
    for name in sorted(set(names) & set(app.VENDORS)):
        if name in args.blocked or app.installed(name):
            continue
        if name == "cloudflared" and Path("/usr/local/bin/cloudflared").exists():
            continue
        policy = app.capture("apt-cache", "policy", name, optional=True)
        if "Candidate:" not in policy or "Candidate: (none)" in policy:
            try:
                plan = app.Plan()
                app.sources(plan, {name}, True)
                plan.commit()
                apt_work = True
            except (ValueError, OSError, sp.SubprocessError) as exc:
                args.blocked[name] = f"Sumber vendor belum siap: {exc}"
    # Include Tailscale in the capacity calculation only (apt-get -s).
    selected = set(names) - args.blocked.keys()
    if selected:
        try:
            app.preflight(selected.copy(), bool(options.sshfs))
        except (ValueError, sp.SubprocessError):
            # A port or package conflict in one module must not hide unrelated results.
            for name in sorted(selected):
                try:
                    app.preflight({name}, bool(options.sshfs and name == "downloader"))
                except (ValueError, sp.SubprocessError) as exc:
                    args.blocked[name] = str(exc)
            remaining = selected - args.blocked.keys()
            if remaining:
                app.preflight(
                    remaining, bool(options.sshfs and "downloader" in remaining)
                )
    if "linux" in args.secrets:
        account_names = {"samba", "printer", "downloader", "moc"}
        if (set(names) - args.blocked.keys()) & account_names:
            app.credentials.set_linux(app.account(args.user), args.secrets.pop("linux"))
            print("Sandi Linux diubah melalui PAM, di luar rollback file.")
    full = list(names) == ORDER
    dirty = False
    with tempfile.TemporaryDirectory() as temp:
        early = {"base", "drive", "shinobi"}
        phases = [("langsung", names)]
        if full:
            phases = [("paket", names), ("aktivasi", [n for n in names if n not in early])]
            args.prepared_archives = {}
            app.save_progress(names, results)
        for phase, batch in phases:
            if full:
                print("\nTahap", phase, flush=True)
            for name in batch:
                if phase == "aktivasi" and results.get(name) != "siap":
                    continue
                print("\n==", name, "==", flush=True)
                try:
                    if phase != "paket" and name == "adguard" and results.get("unbound") != "selesai":
                        raise Pending("selesaikan Unbound dan tes DNS 5335 dahulu")
                    # Package scripts can start tailscaled before stage_tailscale runs.
                    if (
                        name == "tailscale"
                        and "shinobi" in names
                        and not getattr(args, "independent_tailscale", False)
                        and results.get("shinobi") != "selesai"
                    ):
                        raise Pending("Shinobi belum selesai. Jalankan bash ALL-AI --install tailscale secara terpisah.")
                    if name in args.blocked:
                        raise Pending(args.blocked[name])
                    verified_storage(app, args, name)
                    if (
                        name == "cloudflared"
                        and Path("/usr/local/bin/cloudflared").exists()
                        and not app.installed(name)
                    ):
                        app.capture("cloudflared", "--version")
                        raise Pending("binary manual dipertahankan")
                    if phase != "aktivasi":
                        with staged.hold(app, name) if full else nullcontext() as held:
                            if full and name == "samba":
                                args.new_nmbd = "nmbd" in held
                            app.apt(
                                {name},
                                True,
                                app.listeners(),
                                sshfs=bool(name == "downloader" and options.sshfs),
                                automatic=True,
                            )
                    if phase == "paket" and name not in early:
                        app.prepare_assets(args, name, Path(temp))
                        results[name] = "siap"
                        print(name, "siap, aktivasi di akhir")
                        app.save_progress(names, results)
                        continue
                    changed = stage(app, args, name, Path(temp))
                    if name in GROUPS:
                        dirty = dirty or changed
                    results[name] = "selesai"
                except Pending as exc:
                    results[name] = "ditunda: " + str(exc)
                except ValueError as exc:
                    state = "ditunda" if str(exc).startswith(("Tunda tahap ini.", "HDD belum", "NTFS dirty", "Ruang", "RAM ")) else "gagal"
                    results[name] = state + ": " + str(exc)
                except Exception as exc:
                    results[name] = "gagal: " + (
                        str(exc)
                        if isinstance(
                            exc,
                            (ValueError, OSError, sp.CalledProcessError, sp.TimeoutExpired),
                        )
                        else type(exc).__name__
                    )
                args.secrets.pop(name, None)
                print(name, results[name])
                if full:
                    app.save_progress(names, results)
            if phase != "paket" and any(results.get(n) == "selesai" for n in GROUPS):
                try:
                    app.capture("nginx", "-t")
                    ensure(app, "nginx", dirty, reload=True)
                except Exception:
                    for n in GROUPS:
                        if results.get(n) == "selesai":
                            results[n] = "gagal aktivasi Nginx"
        if full:
            app.verify_profile(results)
            app.save_progress(names, results)
            app.capacity.usage(app.SERVICES)
    # Retain indices on partial failure for diagnosis and retry. Configuration-only
    # updates do not trigger either a download or deletion of the APT lists.
    if apt_work and all(results.get(name) == "selesai" for name in names):
        print(app.storage_policy.finish_apt())
