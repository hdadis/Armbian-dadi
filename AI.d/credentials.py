"""Interactive local editor. Secret values never enter arguments or summaries."""

import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import secrets
import stat
import sys
import pwd
import shutil
import subprocess as sp
import warnings

ROOT = Path("/etc/all-ai")
PROFILE = "profile.json"
CUPS_PAM = Path("/etc/pam.d/cups")


class InputError(ValueError):
    """Only fixed, non-sensitive feedback may be printed by the wizard."""


def require(ok, reason):
    if not ok:
        raise InputError(reason)


def hidden(label, validate=None):
    # getpass normally falls back to echoed input on terminal errors.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(label + " (Enter = pertahankan) > ")
        if value and validate:
            validate(value)
        if value and getpass.getpass("Ulangi > ") != value:
            raise InputError("Input berbeda")
        return value


def service_password(label):
    def validate(value):
        require(3 <= len(value.encode("utf-8")) <= 12 and not any(
            c in value for c in "\r\n\0"), "Sandi perlu 3–12 byte UTF-8.")

    while True:
        try:
            return hidden(label + " (3–12 byte UTF-8)", validate)
        except InputError as exc:
            print(exc, "Coba lagi atau tekan Enter untuk melewati.")


def adguard_password():
    return service_password("Sandi admin AdGuard baru")


def set_linux(user, password):
    # Use the host's PAM policy. Do not put plaintext on the command line.
    sp.run(["chpasswd"], input=user + ":" + password + "\n", text=True,
           check=True, timeout=30)


def cups_policy(raw):
    header = (
        "auth [success=1 auth_err=ignore default=die] pam_succeed_if.so quiet user != dadi\n"
        "auth [success=done default=die] pam_pwdfile.so pwdfile=/etc/all-ai/cups.passwd\n"
    )
    original = raw.removeprefix(header)
    rules = [line.strip() for line in original.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    require(rules.count("@include common-auth") == 1 and all(
        rule in {"@include common-auth", "@include common-account",
                 "@include common-session", "@include common-password"}
        for rule in rules), "PAM CUPS kustom dipertahankan. Tinjau manual.")
    return header + original


def set_cups(app, user, password):
    import bcrypt
    require(user == "dadi", "Sandi CUPS terpisah hanya untuk dadi")
    path = CUPS_PAM
    app.trusted(path.parent)
    raw = app.current(path)
    require(raw and path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o022,
            "Periksa PAM CUPS")
    policy = cups_policy(raw.decode())
    dest = ROOT / "cups.passwd"
    prior = private(app, dest.name)
    require(not prior or prior.startswith(b"dadi:$2"), "Sandi CUPS kustom dipertahankan")
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(12))
    plan = app.Plan()
    plan.add(dest, b"dadi:" + hashed + b"\n", 0o600, replace=True)
    plan.add(path, policy, stat.S_IMODE(path.stat().st_mode), replace=True)
    require(plan.files.get(path, (raw,))[0] == raw and plan.files[dest][0] == prior,
            "Berkas PAM berubah")
    tx = plan.commit()
    try:
        sp.run(["pamtester", "cups", user, "authenticate", "acct_mgmt"],
               input=password + "\n", text=True, check=True, timeout=20,
               stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    except BaseException:
        if tx:
            app.rollback(tx)
        raise


def yes(label):
    return input(label + " [y/T] > ").strip().lower() == "y"


def private(app, name):
    app.trusted(ROOT)
    require(not ROOT.is_symlink(), "Direktori symlink")
    if ROOT.exists():
        require(
            ROOT.is_dir() and stat.S_IMODE(ROOT.stat().st_mode) == 0o700,
            "Periksa /etc/all-ai, harus root dan mode 0700",
        )
    path = ROOT / name
    if path.exists():
        s = path.lstat()
        require(
            stat.S_ISREG(s.st_mode)
            and s.st_uid == os.getuid()
            and stat.S_IMODE(s.st_mode) == 0o600
            and s.st_nlink == 1,
            f"Periksa {path}, harus file root 0600",
        )
    return app.current(path)


def profile(app):
    raw = private(app, PROFILE)
    config = json.loads(raw) if raw is not None else {}
    require(
        isinstance(config, dict) and set(config) <= {"user", "bind"},
        "Profil tidak dikenali",
    )
    return config


def defaults(app, args, names):
    config = profile(app)
    if not args.user and names & {"downloader", "samba"}:
        args.user = config.get("user")
    if not args.bind and (names & {"nginx", "nes"} or args.jetdirect):
        args.bind = config.get("bind")
    args.bind = args.bind or "127.0.0.1"


def field(app, plan, name, label, pattern, prefix="", generate=False, reuse=False):
    old = private(app, name)
    if old is not None:
        prior = old.decode().removesuffix("\n")
        require(
            prior.startswith(prefix) and re.fullmatch(pattern, prior[len(prefix) :]),
            "Isi file lama tidak sesuai format ALL-AI. Periksa manual sebelum mengubahnya.",
        )
    if reuse and old is not None:
        return
    require(
        not reuse or generate or sys.stdin.isatty(),
        "Kredensial belum tersedia. Jalankan --install di terminal.",
    )
    if generate:
        value = secrets.token_hex(32)
    else:
        value = hidden(label)
    if not value:
        if old is None:
            raise InputError("Belum diisi")
        return
    require(re.fullmatch(pattern, value), "Format tidak valid")
    if old is None or prior != prefix + value:
        plan.add(ROOT / name, prefix + value + "\n", 0o600, replace=True)
        require(plan.files.get(ROOT / name, (old,))[0] == old, "File berubah")


def network(app, plan):
    cfg = profile(app)
    for nic in json.loads(app.capture("ip", "-j", "-4", "addr", "show")):
        for info in nic["addr_info"]:
            if info.get("scope") == "global":
                print(
                    nic["ifname"],
                    ipaddress.ip_interface(f"{info['local']}/{info['prefixlen']}"),
                )
    for route in json.loads(app.capture("ip", "-j", "-4", "route", "show", "default")):
        print("Gateway", route.get("gateway", "-"))
    print("Default instalasi baru. Interface, rute dan unit lama tetap.")
    user = input(f"Akun Samba/downloader [{cfg.get('user','-')}] > ").strip()
    if user:
        cfg["user"] = app.account(user)
    addr = input(f"IP bind web/NES/p910nd [{cfg.get('bind','127.0.0.1')}] > ").strip()
    if addr:
        ip = ipaddress.IPv4Address(addr)
        require(ip.is_private and not ip.is_unspecified, "Pilih IP lokal")
        cfg["bind"] = str(ip)
        if not ip.is_loopback:
            print("Port aplikasi baru akan tersedia di jaringan. Periksa firewall.")
    if user or addr:
        plan.add(ROOT / PROFILE, json.dumps(cfg) + "\n", 0o600, replace=True)


def adguard(app, plan):
    path = app.AGH
    app.trusted(path.parent)
    raw = app.current(path)
    if raw is None:
        print("Gunakan wizard awal --install adguard untuk akun pertama.")
        return
    import bcrypt
    import yaml

    require(
        path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
        "Periksa hak akses YAML",
    )
    require(
        app.capture("systemctl", "is-active", "AdGuardHome", optional=True)
        == "inactive",
        "Hentikan AdGuardHome saat pemeliharaan dahulu",
    )
    text = raw.decode()
    user = input("Nama akun AdGuard yang sudah ada > ").strip()
    cfg = yaml.safe_load(text)
    matches = [index for index, item in enumerate(cfg["users"]) if item["name"] == user]
    require(user and len(matches) == 1, "Akun tidak unik")
    index = matches[0]
    password = adguard_password()
    if not password:
        return
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()
    # Only replace the selected scalar. Reject aliases and ambiguous mappings.
    require(
        not any(
            isinstance(event, yaml.events.AliasEvent) for event in yaml.parse(text)
        ),
        "YAML berisi alias, tinjau manual",
    )
    [users] = [v for k, v in yaml.compose(text).value if k.value == "users"]
    [node] = [v for k, v in users.value[index].value if k.value == "password"]
    cfg["users"][index]["password"] = hashed
    updated = (
        text[: node.start_mark.index] + json.dumps(hashed) + text[node.end_mark.index :]
    )
    require(yaml.safe_load(updated) == cfg, "YAML ambigu")
    plan.add(path, updated, replace=True)
    require(plan.files[path][0] == raw, "YAML berubah")
    plan.checks.append(
        [
            str(path.parent / "AdGuardHome"),
            "--check-config",
            "-c",
            str(path),
            "-w",
            str(path.parent),
        ]
    )


def legacy_tunnel(app):
    state = app.capture(
        "systemctl",
        "show",
        "cloudflared.service",
        "-p",
        "LoadState",
        "--value",
        optional=True,
    )
    require(state, "Status cloudflared tidak tersedia")
    return state != "not-found"


FIELDS = {
    "1": [
        ("token", "Token bot Telegram", r"[0-9]+:[A-Za-z0-9_-]{30,128}"),
        ("owner", "ID pengguna Telegram", r"[1-9][0-9]{0,18}"),
    ],
    "2": [
        (
            "aria.conf",
            "Rahasia RPC Aria2 (32+ karakter)",
            r"[A-Za-z0-9_-]{32,256}",
            "rpc-secret=",
        )
    ],
    "3": [("tunnel", "Token tunnel Cloudflare", r"[A-Za-z0-9_+/-]{40,4096}={0,2}")],
}


def save(app, plan):
    if plan.files:
        ROOT.mkdir(mode=0o700, exist_ok=True)
        for path in plan.files:
            private(app, path.name)
        plan.commit()


def ensure_account(app, name, interactive):
    require(
        isinstance(name, str) and re.fullmatch("[a-z_][a-z0-9_-]{0,31}", name),
        "Nama akun Linux belum valid",
    )
    try:
        pwd.getpwnam(name)
    except KeyError:
        require(
            interactive
            and yes(
                f"Buat akun Linux biasa {name} tanpa sudo dan dengan sandi login terkunci?"
            ),
            "Pembuatan akun belum disetujui",
        )
        require(
            not os.path.lexists("/home/" + name),
            "Home lama dipertahankan. Periksa akun manual.",
        )
        app.run("useradd", "--create-home", "--shell", "/bin/bash", "--", name)
    return app.account(name)


def samba_exists(app, user):
    if not shutil.which("pdbedit"):
        return False
    return any(
        row.split(":", 1)[0] == user
        for row in app.capture("pdbedit", "-L", optional=False).splitlines()
    )


def collect(app, args, names):
    """Single intake. Existing credentials remain on disk, missing services are independent."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    print(
        "ALL-AI • Kredensial awal. Enter melewati isian kosong. Nilai lama yang valid tetap digunakan."
    )

    def handle(modules, action):
        if modules & (set(names) - args.blocked.keys()):
            try:
                action()
            except (
                ValueError,
                OSError,
                EOFError,
                getpass.GetPassWarning,
                sp.SubprocessError,
            ) as exc:
                reason = (
                    str(exc)
                    if isinstance(exc, InputError)
                    else "Periksa akun atau kredensial melalui --credentials"
                )
                args.blocked.update({m: reason for m in modules})

    def linux():
        cfg = profile(app)
        name = args.user or cfg.get("user") or "dadi"
        print("Akun Linux:", name, "Pilih sandi unik dan panjang. Sandi 3 byte sangat lemah.")
        name = ensure_account(app, name, tty)
        if cfg.get("user") != name:
            cfg["user"] = name
            plan = app.Plan()
            plan.add(ROOT / PROFILE, json.dumps(cfg) + "\n", 0o600, replace=True)
            save(app, plan)
        args.user = name

    account_modules = {"samba", "downloader", "moc", "printer"}
    if (
        args.user
        or args.saved_user
        or os.environ.get("SUDO_USER") not in (None, "root")
    ):
        account_modules.add("drive")
    handle(account_modules, linux)
    if set(args.blocked) & account_modules:
        args.user = None

    shared = None  # Empty input is a decision to preserve existing credentials.
    if args.user and set(names) & {"printer", "samba", "moc", "downloader"}:
        def login():
            nonlocal shared
            labels = ["Linux (mengubah login sistem)"]
            if "samba" in names:
                labels.append("Samba")
            if args.user == "dadi":
                if "printer" in names:
                    labels.append("CUPS")
                if "adguard" in names and not app.AGH.exists():
                    labels.append("AdGuard baru")
            prompt = f"Satu sandi {args.user} untuk " + ", ".join(labels)
            value = service_password(prompt) if tty else ""
            shared = value
            if value:
                args.secrets["linux"] = value
        handle(account_modules, login)

    def samba():
        if args.user:
            secret = shared
            if secret:
                args.secrets["samba"] = secret
            else:
                require(samba_exists(app, args.user), "Sandi Samba belum diisi")

    def printer():
        if args.user == "dadi":
            secret = shared
            if secret:
                args.secrets["printer"] = secret
                if not getattr(args, "lpadmin", False):
                    args.lpadmin = yes("Tambahkan dadi ke lpadmin untuk administrasi printer?")
            else:
                print("Pengaturan autentikasi CUPS saat ini dipertahankan.")

    handle({"samba"}, samba)
    handle({"printer"}, printer)

    def values():
        if choice == "3" and legacy_tunnel(app):
            return
        plan = app.Plan()
        for spec in FIELDS[choice]:
            field(app, plan, *spec, generate=choice == "2", reuse=True)
        save(app, plan)

    for module, choice in (
        ("downloader", "2"),
        ("cloudflared", "3"),
        ("telegram", "1"),
    ):
        if module not in args.blocked:
            handle({module}, values)

    def adguard_initial():
        if app.AGH.exists():
            return
        require(tty, "Akun awal AdGuard belum tersedia")
        username = "dadi"
        print("Admin AdGuard baru:", username)
        password = shared if args.user == username and shared is not None else adguard_password()
        if not password:
            print("AdGuard ditunda karena sandi belum diisi.")
            raise InputError("Sandi admin AdGuard belum diisi")
        args.secrets["adguard"] = (username, password)

    handle({"adguard"}, adguard_initial)

    def consent(label):
        return tty and yes(label)

    if "telegram" in names and "telegram" not in args.blocked:
        if (
            app.deploy.active(app, "armbianbot")
            or app.capture("systemctl", "is-enabled", "armbianbot", optional=True)
            == "enabled"
        ):
            args.switch_bot = consent(
                "Alihkan bot lama ke ALL-AI tanpa menghapus filenya?"
            )
    if "refresh" in names:
        # This check is for consent only. APT can change timers before activation.
        try:
            conflict = app.refresh.duplicate()
        except (ValueError, OSError, sp.SubprocessError) as exc:
            args.schedule_error = f"Jadwal REFRESH belum terverifikasi ({exc})"
            print(args.schedule_error, "Aktivasi timer ditunda.")
        else:
            if conflict:
                args.migrate = consent(
                    "Cadangkan dan migrasikan jadwal REFRESH lama yang dikenali?"
                )
    if "shinobi" in names:
        args.cameras = (
            Path(app.SYSTEM + app.cctv.UNIT).is_file() and app.cctv.TARGET.is_mount()
        )
        if not args.cameras:
            args.cameras = consent(
                "Image dan DB sudah dicadangkan, kamera berhenti, dan pengaman videos kosong boleh dipasang?"
            )
    if "adguard" in names and "adguard" not in args.blocked and app.AGH.is_file():
        try:
            hosts, _ = app.localdns.endpoints(app.AGH.read_text())
            if set(hosts) & {"0.0.0.0", "::", "*"}:
                try:
                    app.localdns.adguard(app.AGH.read_text(), app.listeners())
                except ValueError:
                    args.narrow = consent(
                        f"Bila wildcard DNS bertabrakan, batasi AdGuard ke {args.bind}? Akses antarmuka lain dapat terputus."
                    )
        except ImportError:
            pass
        except Exception:
            args.blocked["adguard"] = "Periksa konfigurasi DNS AdGuard"
    if (
        "tailscale" in names
        and ("shinobi" not in names or args.cameras or getattr(args, "independent_tailscale", False))
        and not Path("/var/lib/tailscale/tailscaled.state").exists()
    ):
        args.login = consent(
            "Node Tailscale baru, izinkan login resmi dan Tailscale SSH saat tahapnya tiba?"
        )
        if args.login and args.subnet:
            args.route = consent(
                f"Iklankan subnet LAN {args.subnet} dan izinkan IPv4 forwarding?"
            )


def edit(app, choice, dry):
    plan = app.Plan()
    service = None
    if choice in FIELDS:
        generate = choice == "2" and yes(
            "Buat rahasia acak baru untuk Aria2? Nilai tidak ditampilkan."
        )
        if choice == "3":
            require(
                not legacy_tunnel(app),
                "Unit lama terdeteksi. Kelola tunnel tersebut melalui Cloudflare.",
            )
        for spec in FIELDS[choice]:
            field(app, plan, *spec, generate=generate)
        service = {"1": "ai-monitor", "2": "ai-aria2", "3": "ai-cloudflared"}[choice]
    elif choice == "4":
        network(app, plan)
    elif choice == "5":
        name = input("Nama akun Linux untuk Samba > ").strip() or profile(app).get(
            "user"
        )
        app.account(name)
        print("Sandi Samba terpisah untuk", name)
        if not dry and yes(
            "Lanjut ke prompt resmi? Perubahan langsung, di luar rollback"
        ):
            secret = service_password("Sandi Samba baru")
            if secret:
                sp.run(["smbpasswd", "-s", "-a", name], input=(secret + "\n") * 2,
                       text=True, check=True, timeout=30)
        return
    elif choice == "6":
        adguard(app, plan)
    elif choice == "7":
        print("Login interaktif resmi Tailscale. Pastikan akses konsol tersedia.")
        if not dry and yes("Jalankan tailscale login? Sesi aktif dapat berubah"):
            app.run("tailscale", "login")
        return
    elif choice == "8":
        print(
            "Shinobi baru: sudo bash ALL-AI --apply shinobi setelah --prepare shinobi."
        )
        print(
            "Akun lama: gunakan panel Superuser Shinobi di /super. Kelola DB melalui administrator DB."
        )
        return
    else:
        print("Pilihan tidak dikenal")
        return

    if not plan.files:
        print("Tidak ada perubahan")
        return
    print("Perubahan:", ", ".join(p.name for p in plan.files))
    if dry or not yes("Simpan perubahan ini?"):
        print("Tidak disimpan")
        return
    if any(p.parent == ROOT for p in plan.files):
        ROOT.mkdir(mode=0o700, exist_ok=True)
        for p in plan.files:
            if p.parent == ROOT:
                private(app, p.name)
    if choice == "6":
        require(
            app.capture("systemctl", "is-active", "AdGuardHome", optional=True)
            == "inactive",
            "Layanan AdGuard berubah. Batal.",
        )
    plan.commit()
    print("Tersimpan. Backup lokal dapat berisi kredensial lama, jaga akses root.")
    if choice == "6":
        print("Aktifkan kembali AdGuardHome dan uji login.")
    if choice == "2":
        print(
            "Setelah restart, jalankan sudo bash ALL-AI --ariang-link. Restart dapat memutus unduhan aktif."
        )
    if service:
        if app.capture("systemctl", "is-active", service, optional=True) == "active":
            if yes(f"Muat kredensial baru dengan restart {service}?"):
                app.run("systemctl", "try-restart", service)
                require(
                    app.capture("systemctl", "is-active", service, optional=True)
                    == "active",
                    "Periksa status layanan",
                )
            else:
                print("Kredensial baru berlaku saat layanan dimulai ulang.")
        else:
            print("Setelah --apply modul terkait: sudo systemctl enable --now", service)


def wizard(app, dry):
    require(sys.stdin.isatty() and sys.stdout.isatty(), "Gunakan terminal interaktif")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    while True:
        try:
            print("\nALL-AI • Pusat kredensial", "(SIMULASI)" if dry else "")
            for k, name in enumerate(
                [
                    "Telegram",
                    "Aria2 RPC",
                    "Cloudflare Tunnel",
                    "Akun dan jaringan",
                    "Samba",
                    "AdGuard Home",
                    "Tailscale",
                    "Shinobi dan database",
                ],
                1,
            ):
                fields = {
                    1: ["token", "owner"],
                    2: ["aria.conf"],
                    3: ["tunnel"],
                    4: [PROFILE],
                }.get(k, [])
                state = ""
                if fields:
                    state = (
                        " [file tersedia]"
                        if all((ROOT / f).is_file() for f in fields)
                        else " [belum lengkap]"
                    )
                print(k, name + state)
            choice = input("0 Keluar > ").strip()
            if choice == "0":
                return
            edit(app, choice, dry)
        except (KeyboardInterrupt, EOFError):
            print("\nKeluar. Perubahan yang sudah disimpan tetap berlaku.")
            return
        except InputError as error:
            print(error)
        except ImportError:
            print("Pasang python3-bcrypt dan python3-yaml untuk AdGuard.")
        except Exception:
            # Parsing, subprocess and validation errors can include input.
            print(
                "Operasi gagal. Periksa format, izin, paket dan status layanan. Jika ID transaksi muncul, periksa hasilnya."
            )
