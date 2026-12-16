"""Interactive installation of an entire profile. Never execute legacy installers."""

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
        if changed:
            app.run("systemctl", "reload" if reload else "restart", name)
    else:
        app.run("systemctl", "enable", "--now", name)
    app.need(active(app, name), "Layanan belum aktif: " + name)


def artifact(app, args, name, folder):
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


def configure(app, args, name):
    plan = app.Plan()
    app.modules(plan, args, {name}, app.listeners())
    return plan.commit()


def prompt_credentials(app, choice, files):
    if not all(app.credentials.private(app, key) for key in files):
        app.credentials.edit(app, choice, False)
        if not all(app.credentials.private(app, key) for key in files):
            raise Pending("lengkapi --credentials")


def stage_drive(app, args):
    if not args.uuid:
        if app.EXT.is_mount():
            print(
                "Mount lama dipertahankan",
                app.capture("findmnt", "-n", "-M", str(app.EXT), "-o", "TARGET,FSTYPE"),
            )
            return
        if args.sshfs:
            raise Pending("SSHFS hanya untuk IDM, USB belum dipilih")
        print(app.capture("lsblk", "-o", "NAME,TRAN,SIZE,FSTYPE,UUID,MOUNTPOINTS"))
        args.uuid = input(
            "UUID partisi USB untuk /mnt/External (kosong = tunda) > "
        ).strip()
    if not args.uuid:
        raise Pending("belum memilih USB")
    app.trusted(app.EXT.parent)
    app.EXT.mkdir(mode=0o755, exist_ok=True)
    tx = configure(app, args, "drive")
    if not app.EXT.is_mount():
        try:
            app.run("mount", str(app.EXT))
            app.need(app.EXT.is_mount(), "Mount belum aktif")
        except BaseException:
            if tx and not app.EXT.is_mount():
                app.rollback(tx)
                app.run("systemctl", "daemon-reload")
            raise


def activate_dns(app, unit, tx, was_active, verify):
    """Enable only after functional checks. Restore the previous service state."""
    try:
        if not was_active or unit == "AdGuardHome":
            app.run("systemctl", "start", unit)
        elif tx:
            app.run("systemctl", "restart", unit)
        app.need(active(app, unit), "Layanan belum aktif: " + unit)
        verify(app)
        if not was_active:
            app.run("systemctl", "enable", unit)
    except BaseException:
        if tx or not was_active:
            if active(app, unit):
                app.run("systemctl", "stop", unit)
            if tx:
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
        if not app.credentials.yes(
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
        if not app.credentials.yes(
            f"Ganti wildcard DNS AdGuard dengan {addr}? Akses melalui antarmuka lain dapat berhenti."
        ):
            raise Pending("bind AdGuard dipertahankan")
        args.dns_bind = addr
        return result


def stage_adguard(app, args, folder):
    app.need(app.dns_ready(), "Unbound belum siap")
    app.localdns.system_dns(app)
    binary = app.AGH.parent / "AdGuardHome"
    if not app.AGH.is_file():
        if not binary.exists():
            artifact(app, args, "adguard", folder)
            configure(app, args, "adguard")
        if not active(app, "AdGuardHome"):
            busy = app.listeners()
            app.localdns.check(busy, "*", 3000, ("tcp",))
            app.localdns.check(busy, app.local_address(args.bind), 53)
            if not app.credentials.yes(
                "Jaringan terlindungi dan siap membuka wizard AdGuard pada port 3000?"
            ):
                raise Pending("inisialisasi AdGuard")
            if (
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
            ):
                app.run(str(binary), "-s", "install")
            else:
                ensure(app, "AdGuardHome")
        print(
            "Pilih IP LAN spesifik untuk DNS port 53. Hindari semua antarmuka (0.0.0.0 / ::) dan 127.0.0.53."
        )
        input(
            "Selesaikan wizard web AdGuard, pertahankan satu DHCP. Enter untuk lanjut > "
        )
        if not app.AGH.is_file():
            raise Pending("wizard belum selesai")
    app.localdns.system_dns(app)
    app.need(
        not app.AGH.stat().st_mode & 0o007,
        "Batasi izin AdGuardHome.yaml sebelum integrasi",
    )
    import yaml

    old = app.AGH.read_text()
    hosts = adguard_hosts(app, args, old)
    cache = yaml.safe_load(old)["dns"].get("cache_size")
    limit = app.capacity.profile().adguard_mib
    args.reduce_cache = (
        isinstance(cache, int)
        and cache > limit * 2**20
        and app.credentials.yes(
            f"Turunkan cache AdGuard dari {cache} byte ke {limit} MiB sesuai profil RAM?"
        )
    )

    args.blocklists = args.blocklists or app.credentials.yes(
        "Tambahkan 19 sumber filter jika belum ada?"
    )
    args.exceptions = args.exceptions or app.credentials.yes(
        "Tambahkan pengecualian dari AI.d/allowlist.txt setelah ditinjau?"
    )
    was_active = active(app, "AdGuardHome")
    if was_active:
        if (
            app.dns_config(
                old, args.blocklists, args.exceptions, hosts, args.reduce_cache
            )
            == old
        ):
            app.localdns.verify_adguard(app)
            print("Konfigurasi DNS sudah sesuai")
            return
        app.localdns.fallback(app, "AdGuardHome")
        if not app.credentials.yes(
            "DNS cadangan tersedia? Hentikan AdGuard sebentar untuk mengubah DNS?"
        ):
            raise Pending("perlu jendela pemeliharaan DNS")
        app.run("systemctl", "stop", "AdGuardHome")
    try:
        if was_active:
            app.localdns.system_dns(app)
        tx = configure(app, args, "adguard")
    except BaseException:
        if was_active:
            app.run("systemctl", "start", "AdGuardHome")
        raise
    activate_dns(app, "AdGuardHome", tx, was_active, app.localdns.verify_adguard)


def stage_tailscale(app):
    ensure(app, "tailscaled")
    status = json.loads(
        app.capture("tailscale", "status", "--json", optional=True) or "{}"
    )
    if status.get("BackendState") == "Running":
        print("Sesi Tailscale aktif, SSH dan rute tetap")
        return
    if status.get("BackendState") != "NeedsLogin" or not app.credentials.yes(
        "Node baru tanpa konfigurasi lama? Login dan aktifkan Tailscale SSH?"
    ):
        raise Pending("login/rute Tailscale lama dipertahankan")
    argv = ["tailscale", "up", "--ssh"]
    raw = input("Subnet IPv4 LAN untuk diiklankan, kosong untuk tanpa rute > ").strip()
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
            if not app.credentials.yes(
                "Aktifkan IPv4 forwarding untuk router subnet? Tinjau firewall dahulu."
            ):
                raise Pending("IPv4 forwarding belum aktif")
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


def switch_bot(app, changed):
    old = "armbianbot.service"
    new = "ai-monitor.service"
    running = active(app, old)
    enabled = app.capture("systemctl", "is-enabled", old, optional=True) == "enabled"
    if (running or enabled) and not app.credentials.yes(
        "Alihkan ke satu bot? Hentikan dan nonaktifkan armbianbot lama, simpan semua filenya?"
    ):
        raise Pending("bot lama tetap digunakan")
    already = active(app, new)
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
                    return
            time.sleep(2)
        raise ValueError("Bot belum siap. Periksa token dan koneksi Telegram.")
    except BaseException:
        if running or enabled or not already:
            app.run("systemctl", "disable", "--now", new)
            if enabled:
                app.run("systemctl", "enable", old)
            if running:
                app.run("systemctl", "start", old)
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
    if not dest.exists():
        app.need(
            app.EXT.is_mount() and dest.resolve() == dest, "Mount eksternal belum siap"
        )
        if app.capture(
            "runuser",
            "-u",
            user,
            "--",
            "find",
            str(app.EXT),
            "-maxdepth",
            "0",
            "-writable",
            "-print",
            optional=True,
        ):
            app.run("runuser", "-u", user, "--", "mkdir", "-p", "--", str(dest))
        for p in [dest.parent, dest]:
            if not p.exists():
                app.trusted(p.parent)
                p.mkdir(mode=0o755 if p == dest.parent else 0o750)
                if p == dest:
                    u = pwd.getpwnam(user)
                    os.chown(p, u.pw_uid, u.pw_gid, follow_symlinks=False)
    app.need(dest.is_dir() and dest.resolve() == dest, "Periksa tujuan unduhan")


def stage(app, args, name, folder):
    if name == "base":
        return
    if name == "drive":
        return stage_drive(app, args)
    if name == "adguard":
        return stage_adguard(app, args, folder)
    if name == "shinobi":
        if Path("/home/Shinobi/INSTALL/installed.txt").is_file():
            return app.shinobi(True)
        if not app.credentials.yes(
            "Jalankan installer resmi Shinobi interaktif sekarang? Backup image dan DB wajib tersedia."
        ):
            raise Pending("installer resmi ditunda")
        return app.shinobi(True)
    if name == "refresh":
        app.setup_refresh()
        app.schedules.activate(app)
        return
    if name == "telegram":
        app.need(app.refresh.CONFIG.exists(), "Siapkan REFRESH dahulu")
        prompt_credentials(app, "1", ["token", "owner"])
    if name == "samba":
        app.account(args.user)
        if app.EXT.is_mount() and not (app.EXT / "Bersama").exists():
            shared = app.EXT / "Bersama"
            if not app.capture(
                "runuser",
                "-u",
                args.user,
                "--",
                "find",
                str(app.EXT),
                "-maxdepth",
                "0",
                "-writable",
                "-print",
                optional=True,
            ):
                app.trusted(app.EXT)
                shared.mkdir(mode=0o750)
                u = pwd.getpwnam(args.user)
                os.chown(shared, u.pw_uid, u.pw_gid, follow_symlinks=False)
    if name == "printer":
        if args.user and app.credentials.yes(
            f"Berikan akun {args.user} hak pengelola printer lpadmin?"
        ):
            app.account(args.user)
            if "lpadmin" not in app.capture("id", "-nG", args.user).split():
                app.run("usermod", "-a", "-G", "lpadmin", args.user)
        if (
            not args.jetdirect
            and Path("/dev/usb/lp0").is_char_device()
            and not app.localdns.tcp_busy(app.listeners(), 9100)
        ):
            args.jetdirect = app.credentials.yes(
                "Aktifkan JetDirect p910nd pada "
                + args.bind
                + "? Pastikan USB tidak dikuasai CUPS."
            )
    if name == "nes":
        rom = app.EXT / "Dokumen/Software/GAMES/STB"
        if app.EXT.is_mount() and not rom.exists() and rom.resolve() == rom:
            if args.user and app.capture(
                "runuser",
                "-u",
                app.account(args.user),
                "--",
                "find",
                str(app.EXT),
                "-maxdepth",
                "0",
                "-writable",
                "-print",
                optional=True,
            ):
                app.run("runuser", "-u", args.user, "--", "mkdir", "-p", str(rom))
            else:
                app.trusted(rom.parent)
                rom.mkdir(parents=True, mode=0o755)
                if args.user:
                    u = pwd.getpwnam(args.user)
                    os.chown(rom, u.pw_uid, u.pw_gid, follow_symlinks=False)
        if rom.is_dir():
            app.run("runuser", "-u", "www-data", "--", "test", "-x", str(rom))
    if name == "nginx" and args.webroot == "/var/www/website" and args.user:
        home = Path(pwd.getpwnam(args.user).pw_dir) / "website"
        if home.is_dir() and app.credentials.yes(f"Gunakan webroot lama {home}?"):
            args.webroot = str(home)
    if name == "downloader":
        if active(app, "aria2"):
            raise Pending("Aria2 lama aktif, jangan jalankan dua RPC")
        if args.sshfs:
            mount_sshfs(app, args, app.EXT / "Downloads/IDM")
        setup_dest(app, app.account(args.user))
        prompt_credentials(app, "2", ["aria.conf"])
    if name == "ariang":
        if active(app, "ariang"):
            raise Pending("AriaNg lama aktif")
        web = Path("/var/www/all-ai-ariang/index.html")
        if (
            app.digest(app.current(web))
            == "473a95edb87511849294ad3afeea11255ac01d2e82fe2082a5c393ae90430689"
        ):
            plan = app.Plan()
            app.site(
                plan, "ariang", "127.0.0.1", 6880, str(web.parent), app.listeners()
            )
            return bool(plan.commit())
        artifact(app, args, name, folder)
    if name == "cloudflared" and not app.credentials.legacy_tunnel(app):
        prompt_credentials(app, "3", ["tunnel"])
    if name == "unbound":
        return stage_unbound(app, args)
    previous_bot = name == "telegram" and active(app, "ai-monitor.service")
    tx = configure(app, args, name)
    if name == "samba":
        if not app.capture("pdbedit", "-L", "-u", args.user, optional=True):
            if not app.credentials.yes(f"Buat kredensial Samba untuk {args.user}?"):
                raise Pending("akun Samba belum ada")
            app.run("smbpasswd", "-a", args.user)
        ensure(app, "smbd", bool(tx), reload=True)
    if name == "moc":
        print(
            "Masuk ulang ke sesi audio. Jalankan moc432. Pemutar bawaan tetap di /usr/bin/mocp."
        )
    if name == "printer":
        ensure(app, "cups")
        ensure(app, "avahi-daemon")
        if args.saned_lan:
            ensure(app, "saned.socket")
        if args.jetdirect:
            ensure(app, "p910nd", bool(tx))
        print("Uji perangkat dengan lpstat -t dan scanimage -L")
    if name == "telegram":
        try:
            switch_bot(app, bool(tx))
        except BaseException:
            if tx:
                app.rollback(tx)
                app.run("systemctl", "daemon-reload")
                if previous_bot and not active(app, "armbianbot.service"):
                    app.run("systemctl", "restart", "ai-monitor.service")
            raise
    if name == "downloader":
        ensure(app, "ai-aria2", bool(tx))
    if name == "cloudflared":
        if (app.credentials.ROOT / "tunnel").is_file():
            ensure(app, "ai-cloudflared", bool(tx))
        elif not active(app, "cloudflared"):
            raise Pending("konektor vendor belum aktif")
    if name == "tailscale":
        stage_tailscale(app)
    if name == "speedtest" and app.credentials.yes(
        "Jalankan Ookla Speedtest dan tinjau lisensi?"
    ):
        app.run("speedtest")
    return bool(tx)


def install(app, options):
    names = select(options.modules)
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
        target and (options.dry_run or sys.stdin.isatty()),
        "Gunakan terminal Armbian 24 ARM64 dengan systemd",
    )
    if options.dry_run:
        app.audit()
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
                    if not options.bind:
                        raise
                    app.localdns.adguard(
                        app.AGH.read_text(), busy, app.local_address(options.bind)
                    )
                    print(
                        "Perubahan wildcard DNS memerlukan persetujuan saat instalasi."
                    )
            else:
                app.localdns.check(busy, "*", 3000, ("tcp",), "AdGuardHome")
                app.localdns.check(
                    busy, app.local_address(options.bind or "127.0.0.1"), 53
                )
        return
    if not app.credentials.yes(
        "Pasang paket dan terapkan modul tersebut? APT dapat memulai layanan. Siapkan backup dan akses lokal."
    ):
        raise Pending("dibatalkan")
    app.capacity.describe()
    app.capacity.check()
    app.run("apt-get", "update")
    if set(names) & (
        set(app.VENDORS) | set(ARCHIVES) | {"shinobi", "base"}
    ) and not shutil.which("curl"):
        app.apt({"base"}, True, app.listeners())
    for name in sorted(set(names) & set(app.VENDORS)):
        if app.installed(name):
            continue
        if name == "cloudflared" and Path("/usr/local/bin/cloudflared").exists():
            continue
        policy = app.capture("apt-cache", "policy", name, optional=True)
        if "Candidate:" not in policy or "Candidate: (none)" in policy:
            plan = app.Plan()
            app.sources(plan, {name}, True)
            plan.commit()
    # Include Tailscale in the capacity calculation only (apt-get -s).
    app.preflight(set(names), bool(options.sshfs))
    cfg = app.credentials.profile(app)
    user = options.user or cfg.get("user")
    if not user and {"samba", "downloader"} & set(names):
        user = input("Akun Linux biasa untuk Samba dan unduhan > ").strip()
        app.account(user)
    if user:
        app.account(user)
    bind = options.bind or cfg.get("bind") or "127.0.0.1"
    if (
        not options.bind
        and not cfg.get("bind")
        and set(names) & {"nginx", "nes", "printer"}
    ):
        print(app.capture("ip", "-brief", "-4", "addr"))
        bind = (
            input("IP LAN untuk layanan web/JetDirect, Enter untuk loopback > ").strip()
            or bind
        )
    args = SimpleNamespace(**{**vars(options), "user": user, "bind": bind})
    results = {}
    dirty = False
    with tempfile.TemporaryDirectory() as temp:
        for name in names:
            print("\n==", name, "==", flush=True)
            try:
                if name == "adguard" and results.get("unbound") != "selesai":
                    raise Pending("selesaikan Unbound dan tes DNS 5335 dahulu")
                # Package scripts can start tailscaled before stage_tailscale runs.
                if (
                    name == "tailscale"
                    and "shinobi" in names
                    and results.get("shinobi") != "selesai"
                    and not app.credentials.yes(
                        "Shinobi belum selesai. Tetap lanjutkan tahap Tailscale? "
                        "APT dapat memulai layanan dan memengaruhi percobaan ulang Shinobi."
                    )
                ):
                    raise Pending("menunggu Shinobi atau persetujuan khusus Tailscale")
                if (
                    name == "cloudflared"
                    and Path("/usr/local/bin/cloudflared").exists()
                    and not app.installed(name)
                ):
                    app.capture("cloudflared", "--version")
                    raise Pending("binary manual dipertahankan")
                app.apt(
                    {name},
                    True,
                    app.listeners(),
                    sshfs=bool(name == "downloader" and options.sshfs),
                )
                changed = stage(app, args, name, Path(temp))
                if name in GROUPS:
                    dirty = dirty or changed
                results[name] = "selesai"
            except Pending as exc:
                results[name] = "ditunda: " + str(exc)
            except Exception as exc:
                results[name] = "gagal: " + (
                    str(exc)
                    if isinstance(exc, (ValueError, OSError, sp.CalledProcessError))
                    else type(exc).__name__
                )
            print(name, results[name])
            if name in GROUPS and name == [n for n in names if n in GROUPS][-1]:
                try:
                    if any(results.get(n) == "selesai" for n in GROUPS):
                        app.capture("nginx", "-t")
                        ensure(app, "nginx", dirty, reload=True)
                except Exception:
                    for n in GROUPS:
                        if results.get(n) == "selesai":
                            results[n] = "gagal aktivasi Nginx"
    print("\nHasil per modul")
    for key, value in results.items():
        print(key, value)
    app.need(
        all(v == "selesai" for v in results.values()),
        "Tahap tertunda/gagal dapat dijalankan ulang dengan --install NAMA",
    )
