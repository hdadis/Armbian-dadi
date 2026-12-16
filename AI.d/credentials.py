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
import warnings

ROOT = Path("/etc/all-ai")
PROFILE = "profile.json"


class InputError(ValueError):
    """Only fixed, non-sensitive feedback may be printed by the wizard."""


def require(ok, reason):
    if not ok:
        raise InputError(reason)


def hidden(label):
    # getpass normally falls back to echoed input on terminal errors.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(label + " (Enter = pertahankan) > ")
        if value and getpass.getpass("Ulangi > ") != value:
            raise InputError("Input berbeda")
        return value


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


def field(app, plan, name, label, pattern, prefix="", generate=False):
    old = private(app, name)
    if old is not None:
        prior = old.decode().removesuffix("\n")
        require(
            prior.startswith(prefix) and re.fullmatch(pattern, prior[len(prefix) :]),
            "Isi file lama tidak sesuai format ALL-AI. Periksa manual sebelum mengubahnya.",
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
        print("Buat akun pertama melalui wizard resmi AdGuard Home pada port 3000.")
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
    password = hidden("Sandi AdGuard baru")
    if not password:
        return
    require(12 <= len(password.encode()) <= 72, "Gunakan 12–72 byte")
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


def edit(app, choice, dry):
    plan = app.Plan()
    service = None
    if choice == "1":
        field(app, plan, "token", "Token bot Telegram", r"[0-9]+:[A-Za-z0-9_-]{30,128}")
        field(app, plan, "owner", "ID pengguna Telegram", r"[1-9][0-9]{0,18}")
        service = "ai-monitor"
    elif choice == "2":
        generate = yes("Buat rahasia acak baru untuk Aria2? Nilai tidak ditampilkan.")
        field(
            app,
            plan,
            "aria.conf",
            "Rahasia RPC Aria2 (32+ karakter)",
            r"[A-Za-z0-9_-]{32,256}",
            "rpc-secret=",
            generate,
        )
        service = "ai-aria2"
    elif choice == "3":
        print("Tunnel yang dikelola Cloudflare. Unit cloudflared lama tidak diubah.")
        require(
            not legacy_tunnel(app),
            "Unit lama terdeteksi. Kelola tunnel tersebut melalui Cloudflare.",
        )
        field(
            app,
            plan,
            "tunnel",
            "Token tunnel Cloudflare",
            r"[A-Za-z0-9_+/-]{40,4096}={0,2}",
        )
        service = "ai-cloudflared"
    elif choice == "4":
        network(app, plan)
    elif choice == "5":
        name = input("Nama akun Linux untuk Samba > ").strip() or profile(app).get(
            "user"
        )
        app.account(name)
        print("smbpasswd akan membuat atau memperbarui akun Samba", name)
        if not dry and yes(
            "Lanjut ke prompt resmi? Perubahan langsung, di luar rollback"
        ):
            app.run("smbpasswd", "-a", name)
        return
    elif choice == "6":
        adguard(app, plan)
    elif choice == "7":
        print("Login interaktif resmi Tailscale. Pastikan akses konsol tersedia.")
        if not dry and yes("Jalankan tailscale login? Sesi aktif dapat berubah"):
            app.run("tailscale", "login")
        return
    elif choice == "9":
        field(app, plan, "gemini", "Kunci Gemini untuk Denah", r"[a-zA-Z0-9_-]{25,160}")
        plan.add(
            app.SYSTEM + "ai-monitor.service.d/denah.conf",
            "[Service]\nLoadCredential=gemini:/etc/all-ai/gemini\n",
        )
        service = "ai-monitor"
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
            "Perbarui juga pengaturan RPC di AriaNg. Restart dapat memutus unduhan aktif."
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
                    "Denah Gemini (opsional)",
                ],
                1,
            ):
                fields = {
                    1: ["token", "owner"],
                    2: ["aria.conf"],
                    3: ["tunnel"],
                    4: [PROFILE],
                    9: ["gemini"],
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
