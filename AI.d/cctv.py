"""Protect only the default Shinobi video path. Never move existing footage."""

import json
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


def storage():
    require(HDD.resolve() == HDD and HDD.is_mount(), "Pasang HDD di /mnt/External")
    row = command(
        "findmnt", "-nr", "--nofsroot", "-M", str(HDD), "-o", "SOURCE,FSTYPE,MAJ:MIN"
    ).split()
    require(
        len(row) == 3
        and re.fullmatch(r"/dev/sd[a-z]+\d*", row[0])
        and row[1] in {"ntfs", "ntfs3", "fuseblk", "ext4", "xfs", "btrfs", "exfat"},
        "Perlu HDD lokal USB",
    )
    require(
        "usb" in command("lsblk", "-sno", "TRAN", row[0]).split(),
        "Media rekaman bukan USB",
    )
    uuid = command("lsblk", "-ndo", "UUID", row[0])
    require(re.fullmatch("[a-fA-F0-9-]{4,64}", uuid), "UUID HDD tidak tersedia")
    require(
        shutil.disk_usage(HDD).free >= 4 * 2**30, "Sediakan sedikitnya 4 GiB di HDD"
    )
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
    if settings.get("addStorage"):
        print(
            "Periksa tujuan alternatif kamera. Pengaman hanya untuk videosDir standar."
        )


def protected():
    return "i" in command("lsattr", "-d", str(TARGET)).split()[0]


def bind(expected):
    uuid, device = storage()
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


def unit(uuid):
    require(re.fullmatch("[a-fA-F0-9-]{4,64}", uuid), "UUID tidak valid")
    return f"""[Unit]
Description=Mount rekaman ALL-AI pada HDD terverifikasi
RequiresMountsFor=/mnt/External
Before=pm2-root.service shinobi.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -IB /usr/local/share/all-ai/cctv.py {uuid}
RemainAfterExit=yes
TimeoutStartSec=60
UMask=0027

[Install]
WantedBy=multi-user.target
"""


def setup(app, uuid):
    validate_config()
    plan = app.Plan()
    path = app.SYSTEM + UNIT
    plan.add("/usr/local/share/all-ai/cctv.py", Path(__file__).read_bytes())
    plan.add(path, unit(uuid))
    plan.checks.append(["systemd-analyze", "verify", path])
    if TARGET.is_mount():
        require(not plan.files, "Mount rekaman lain dipertahankan")
        bind(uuid)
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
    if not app.credentials.yes(
        "Semua kamera berhenti? Kunci direktori videos kosong dengan chattr +i dan pasang bind HDD saat boot?"
    ):
        raise ValueError("Pengaman dibatalkan. Jangan mulai rekaman.")
    require(storage()[0] == uuid, "HDD berubah")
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
        bind(uuid)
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
    if os.geteuid() != 0 or len(sys.argv) != 2:
        sys.exit(2)
    try:
        bind(sys.argv[1])
    except (ValueError, OSError, sp.SubprocessError) as exc:
        sys.exit("Mount rekaman gagal: " + type(exc).__name__)
