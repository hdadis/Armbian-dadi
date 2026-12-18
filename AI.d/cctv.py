"""Protect only the default Shinobi video path. Never move existing footage."""

import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys

HDD = Path("/mnt/External")
HOME = Path("/home/Shinobi")
TARGET = HOME / "videos"
UNIT = "ai-cctv.service"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args):
    return sp.check_output(args, text=True, timeout=20, stderr=sp.DEVNULL).strip()


def storage(test=False):
    require(HDD.resolve() == HDD and HDD.is_mount(), "Pasang HDD di /mnt/External")
    row = command(
        "findmnt", "-nr", "--nofsroot", "-M", str(HDD), "-o", "SOURCE,FSTYPE,MAJ:MIN"
    ).split()
    require(
        len(row) == 3
        and re.fullmatch(r"/dev/sd[a-z]+\d*", row[0])
        and row[1]
        in {
            "ntfs",
            "ntfs3",
            "fuseblk",
            "ext2",
            "ext3",
            "ext4",
            "xfs",
            "btrfs",
            "exfat",
        },
        "Perlu HDD lokal USB",
    )
    require(
        "usb" in command("lsblk", "-sno", "TRAN", row[0]).split(),
        "Media rekaman bukan USB",
    )
    uuid = command("lsblk", "-ndo", "UUID", row[0])
    require(re.fullmatch("[a-fA-F0-9-]{4,64}", uuid), "UUID HDD tidak tersedia")
    minimum = 2 if test else 4
    require(shutil.disk_usage(HDD).free >= minimum * 2**30,
            f"Sediakan sedikitnya {minimum} GiB di HDD")
    if test:
        print("Mode uji CCTV: jangan aktifkan rekaman kamera pada media kecil.")
    return uuid, row[2]


def validate_config():
    cfg = HOME / "conf.json"
    require(
        cfg.is_file()
        and not cfg.is_symlink()
        and HOME.resolve() == HOME
        and not TARGET.is_symlink(),
        "Periksa jalur Shinobi",
    )
    settings = json.loads(cfg.read_text())
    path = settings.get("videosDir") or "__DIR__/videos"
    require(
        isinstance(path, str) and path.rstrip("/") in ("__DIR__/videos", str(TARGET)),
        "videosDir kustom, tinjau manual",
    )
    require(not settings.get("addStorage"),
            "addStorage kustom, tinjau tujuan rekaman sebelum mengaktifkan kamera")


def protected():
    return "i" in command("lsattr", "-d", str(TARGET)).split()[0]


def bind(expected, test=False):
    uuid, device = storage(test)
    require(expected == uuid, "UUID HDD rekaman berbeda")
    require(
        HOME.resolve() == HOME and TARGET.is_dir() and not TARGET.is_symlink(),
        "Jalur rekaman berubah",
    )
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(HDD, flags)
    try:
        dev = os.fstat(fd).st_dev
        require(
            f"{os.major(dev)}:{os.minor(dev)}" == device and dev != os.stat("/").st_dev,
            "Mount HDD berubah",
        )
        for part in ("Shinobi", "videos"):
            try:
                os.mkdir(part, mode=0o750, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            require(os.fstat(fd).st_dev == dev, "Mount bertingkat ditolak")
        if not TARGET.is_mount():
            require(
                protected() and not any(TARGET.iterdir()),
                "Batas rekaman eMMC belum siap",
            )
            # The open descriptor pins the verified mount across removal/remount.
            sp.run(
                [
                    "mount",
                    "--bind",
                    "--no-canonicalize",
                    f"/proc/self/fd/{fd}",
                    str(TARGET),
                ],
                check=True,
                pass_fds=(fd,),
                timeout=20,
            )
        require(
            TARGET.is_mount() and os.path.samestat(os.stat(TARGET), os.fstat(fd)),
            "Verifikasi direktori rekaman gagal",
        )
    finally:
        os.close(fd)


def trusted_uuid():
    # Both scripts are installed by the same root-owned transaction.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import drives
    finally:
        sys.path.pop(0)
    disk, _ = drives.active()
    require(disk.fs != "vfat", "CCTV ditunda pada FAT32 (batas file 4 GiB)")
    return disk.uuid


def unit(uuid, test=False):
    dynamic = uuid == "trusted"
    require(dynamic or re.fullmatch("[a-fA-F0-9-]{4,64}", uuid), "UUID tidak valid")
    order = (
        "After=ai-drives@boot.service\nConditionPathIsMountPoint=/mnt/External\n"
        if dynamic
        else ""
    )
    return f"""[Unit]
Description=Mount rekaman ALL-AI pada HDD terverifikasi
RequiresMountsFor=/mnt/External
{order}Before=pm2-root.service shinobi.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -IB /usr/local/share/all-ai/cctv.py {uuid}{" test" if test else ""}
RemainAfterExit={"no" if dynamic else "yes"}
TimeoutStartSec=60
UMask=0027

[Install]
WantedBy=multi-user.target
"""


def migrate(app, plan):
    path = Path(app.SYSTEM + UNIT)
    if not path.is_file():
        return
    raw = app.current(path)
    if raw == unit("trusted").encode():
        return
    match = re.search(rb"cctv\.py ([0-9A-Fa-f-]+)\n", raw)
    require(
        match and raw == unit(match[1].decode()).encode(),
        "Unit CCTV kustom, tinjau manual",
    )
    script = Path("/usr/local/share/all-ai/cctv.py")
    plan.managed(
        script,
        Path(__file__).read_bytes(),
        prior=("9cbab1f039bab3c2b1c0708ba3c7a9eb3f028158fd58175e8fc8ab36cbc4fdb4",
               "ab725f285bd372176e2fde9c9d8057354be2fcae2f44d25e581498a4a9c3e660",
               hashlib.sha256(Path(__file__).with_name("cctv-test-v1.txt").read_bytes()).hexdigest()),
    )
    plan.managed(path, unit("trusted"), prior=(hashlib.sha256(raw).hexdigest(),))
    plan.checks.append(["systemd-analyze", "verify", str(path)])


def startup_guard(app, plan):
    # Ordering alone is not a requirement. Block vendor startup when guard fails
    # or its mount condition was skipped. Never restart an existing process.
    body = """[Unit]
Requires=ai-cctv.service
After=ai-cctv.service

[Service]
ExecStartPre=/usr/bin/mountpoint -q /mnt/External
ExecStartPre=/usr/bin/mountpoint -q /home/Shinobi/videos
ExecStartPre=/usr/bin/test /home/Shinobi/videos -ef /mnt/External/Shinobi/videos
"""
    for name in ("pm2-root.service", "shinobi.service"):
        if any((Path(folder) / name).is_file()
               for folder in (app.SYSTEM, "/lib/systemd/system", "/usr/lib/systemd/system")):
            plan.add(Path(app.SYSTEM) / (name + ".d") / "50-all-ai-cctv.conf", body)
            plan.checks.append(["systemd-analyze", "verify", name])


def setup(app, uuid, approved=None, test=False):
    validate_config()
    plan = app.Plan()
    path = app.SYSTEM + UNIT
    dynamic = (
        Path("/etc/all-ai/drives.conf").is_file()
        and Path("/usr/local/share/all-ai/drives.py").is_file()
    )
    if dynamic:
        require(trusted_uuid() == uuid.upper(), "Media CCTV berubah")
        if not test:
            migrate(app, plan)
    if not dynamic or Path(path) not in plan.files:
        plan.managed(
            "/usr/local/share/all-ai/cctv.py",
            Path(__file__).read_bytes(),
            prior=("9cbab1f039bab3c2b1c0708ba3c7a9eb3f028158fd58175e8fc8ab36cbc4fdb4",
               "ab725f285bd372176e2fde9c9d8057354be2fcae2f44d25e581498a4a9c3e660",
               hashlib.sha256(Path(__file__).with_name("cctv-test-v1.txt").read_bytes()).hexdigest()),
        )
        plan.add(path, unit("trusted" if dynamic else uuid, test))
    startup_guard(app, plan)
    plan.checks.append(["systemd-analyze", "verify", path])
    if TARGET.is_mount():
        require(Path(path).is_file(), "Mount rekaman lain dipertahankan")
        bind(uuid, test)
        plan.commit()
        app.run("systemctl", "enable", "--now", UNIT)
        return
    require(
        not TARGET.exists() or (TARGET.is_dir() and not any(TARGET.iterdir())),
        "Direktori rekaman tidak kosong. Cadangkan dan tinjau manual.",
    )
    require(
        command("findmnt", "-nro", "FSTYPE", "-T", str(HOME)) == "ext4",
        "Guard memerlukan ext4 di bawah videos",
    )
    if approved is False or (
        approved is None
        and not app.credentials.yes(
            "Semua kamera berhenti? Kunci direktori videos kosong dengan chattr +i dan pasang bind HDD saat boot?"
        )
    ):
        raise ValueError("Pengaman dibatalkan. Jangan mulai rekaman.")
    require(storage(test)[0] == uuid, "HDD berubah")
    tx = plan.commit()
    marked = False
    try:
        TARGET.mkdir(mode=0o750, exist_ok=True)
        require(
            not TARGET.is_symlink()
            and not TARGET.is_mount()
            and not any(TARGET.iterdir()),
            "Tujuan berubah",
        )
        if not protected():
            command("chattr", "+i", str(TARGET))
            marked = True
        require(protected(), "Direktori dasar belum terkunci")
        app.run("systemctl", "enable", "--now", UNIT)
        bind(uuid, test)
    except BaseException:
        if TARGET.is_mount():
            print("Periksa mount rekaman sebelum rollback. Tidak melepas media aktif.")
        elif tx:
            if Path(path) in plan.files:
                app.run("systemctl", "disable", "--now", UNIT)
            app.rollback(tx)
            app.run("systemctl", "daemon-reload")
            if marked and not TARGET.is_mount() and not any(TARGET.iterdir()):
                command("chattr", "-i", str(TARGET))
        raise


if __name__ == "__main__":
    if os.geteuid() != 0 or len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "test"):
        sys.exit(2)
    test = len(sys.argv) == 3
    try:
        if sys.argv[1] == "trusted":
            validate_config()
            current = trusted_uuid()
            actual = storage(test)[0]
            require(actual.upper() == current, "HDD berubah")
            bind(actual, test)
        else:
            bind(sys.argv[1], test)
    except (ValueError, OSError, sp.SubprocessError) as exc:
        sys.exit("Mount rekaman gagal: " + type(exc).__name__)
