"""Event-driven USB selection. One mount, no polling, no forced unmount."""

import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess as sp
import sys
from dataclasses import dataclass

DEFAULTS = (
    "5E5E85795E854AAB",
    "EAFE72BDFE72819D",
    "1E4C64934C64678B",
    "104A4F424A4F23B6",
    "6CFC6F3FFC6F02A6",
    "DA4F-2BD3",
    "CEC6AE70C6AE590B",
    "78EC-E70F",
    "E8E3E5A9-0B26-4473-9B70-98F94EFCDD36",
)
CONFIG = Path("/etc/all-ai/drives.conf")
TARGET = Path("/mnt/External")
FSTAB = Path("/etc/fstab")
LOCAL = {"ext2", "ext3", "ext4", "xfs", "btrfs", "exfat", "ntfs", "vfat"}
MAPPED = {"ntfs", "exfat", "vfat"}
BOOT = "ai-drives@boot.service"
SERVICE = "ai-drives@.service"
RULE = "90-all-ai-drives.rules"
LIB = Path("/usr/local/share/all-ai")
UUID = re.compile(r"[0-9A-Fa-f][0-9A-Fa-f-]{3,63}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def registered(text):
    result = []
    for line in text.splitlines():
        key = line.partition("#")[0].strip().removeprefix("UUID=")
        if not key:
            continue
        require(UUID.fullmatch(key), "UUID tidak valid di drives.conf")
        if key.upper() not in result:
            result.append(key.upper())
    return result


def merge(text, extra=None):
    keys = registered(text)
    if extra:
        require(UUID.fullmatch(extra), "UUID tambahan tidak valid")
    for key in (*DEFAULTS, *([extra.upper()] if extra else [])):
        if key not in keys:
            text += ("" if not text or text.endswith("\n") else "\n") + key + "\n"
            keys.append(key)
    return text


def trusted_ids():
    require(
        CONFIG.is_file()
        and not CONFIG.is_symlink()
        and CONFIG.resolve() == CONFIG
        and CONFIG.stat().st_uid == 0
        and not CONFIG.stat().st_mode & 0o022,
        "Periksa pemilik dan izin drives.conf",
    )
    keys = registered(CONFIG.read_text())
    return [u for u in DEFAULTS if u in keys] + [u for u in keys if u not in DEFAULTS]


def read(*cmd):
    return sp.check_output(cmd, timeout=12, text=True, stderr=sp.DEVNULL).strip()


def kernel_driver(fs):
    if any(
        row.split()[-1] == fs
        for row in Path("/proc/filesystems").read_text().splitlines()
        if row.strip()
    ):
        return True
    return bool(
        shutil.which("modprobe")
        and sp.run(
            ["modprobe", "-n", "-q", "fs-" + fs],
            timeout=5,
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
        ).returncode
        == 0
    )


def options(fs, user):
    require(fs in LOCAL, "Filesystem USB tidak didukung")
    driver = fs
    opts = "noatime,nodev,nosuid"
    if fs == "ntfs":
        if kernel_driver("ntfs3"):
            driver = "ntfs3"
        else:
            require(shutil.which("ntfs-3g"), "Pasang ntfs-3g")
            driver = "ntfs-3g"
            opts += ",norecover"
    elif not kernel_driver(fs):
        if fs in {"ext2", "ext3"} and kernel_driver("ext4"):
            driver = "ext4"
        elif fs == "exfat" and shutil.which("mount.exfat-fuse"):
            driver = "exfat-fuse"
        else:
            raise ValueError("Driver kernel belum tersedia: " + fs)
    if fs in MAPPED:
        uid, gid = (user.pw_uid, user.pw_gid) if user else (0, 0)
        opts += f",uid={uid},gid={gid},dmask=0022,fmask=0133"
    return driver, opts


def legacy(text, keys):
    # Accept only the exact output of installer.fstab. Never rewrite other rows.
    rows = [
        line
        for line in text.splitlines(keepends=True)
        if len(parts := line.partition("#")[0].split()) >= 2 and parts[1] == str(TARGET)
    ]
    if not rows:
        return text
    line = rows[0]
    match = re.fullmatch(
        r"UUID=([a-fA-F0-9-]+) /mnt/External (?:ntfs-3g|exfat|ext4|xfs|btrfs) defaults,nofail,noatime,nodev,nosuid(?:,uid=\d+,gid=\d+,dmask=0022,fmask=0133)?,x-systemd.device-timeout=10s 0 0\n?",
        line,
    )
    require(
        len(rows) == 1 and match and match[1].upper() in keys,
        "Mountpoint dikelola fstab lain. Tinjau manual.",
    )
    return "".join(s for s in text.splitlines(keepends=True) if s != line)


@dataclass(frozen=True)
class Device:
    path: str
    uuid: str
    fs: str
    usb: bool
    mounted: bool
    version: str = ""


def inventory():
    tree = json.loads(
        read("lsblk", "-Jp", "-o", "NAME,TYPE,TRAN,UUID,FSTYPE,FSVER,MOUNTPOINTS,LABEL,PARTLABEL")
    )

    def walk(node, usb):
        usb = usb or node.get("tran") == "usb"
        if node.get("uuid"):
            yield Device(
                node["name"],
                node["uuid"].upper(),
                node.get("fstype") or "",
                usb and node["type"] in ("part", "disk")
                and (node.get("label") or "").lower() not in
                {"armbi_efi", "armbi_root", "boot_emmc", "rootfs_emmc"}
                and (node.get("partlabel") or "").lower() not in {"efi", "rootfs"},
                any(node.get("mountpoints") or []),
                node.get("fsver") or "",
            )
        for child in node.get("children", []):
            yield from walk(child, usb)

    return [disk for root in tree["blockdevices"] for disk in walk(root, False)]


def allowed(disk, keys):
    require(
        disk.usb and re.fullmatch(r"/dev/sd[a-z]+\d*", disk.path) and disk.uuid in keys,
        "HDD aktif bukan USB terdaftar",
    )
    require(disk.fs in LOCAL, "Filesystem tidak didukung")
    require(
        disk.fs != "vfat" or disk.version.upper() == "FAT32", "Hanya FAT32 untuk vfat"
    )


def choose(devices, keys, used):
    for key in keys:
        matches = [d for d in devices if d.uuid == key]
        if not matches:
            continue
        require(len(matches) == 1, "UUID ganda: " + key)
        disk = matches[0]
        if disk.mounted or disk.path in used or "UUID=" + key in used:
            continue
        allowed(disk, keys)
        return disk
    return None


def mounted():
    return TARGET.is_mount() or bool(
        any(
            line.split()[4] == str(TARGET)
            for line in Path("/proc/self/mountinfo").read_text().splitlines()
        )
    )


def active(keys=None):
    require(TARGET.resolve() == TARGET and mounted(), "HDD belum terpasang")
    source, fs = read(
        "findmnt", "-nr", "--nofsroot", "-M", str(TARGET), "-o", "SOURCE,FSTYPE"
    ).split()
    disks = inventory()
    selected = [d for d in disks if d.path == source]
    require(len(selected) == 1, "Mount aktif bukan perangkat lokal tunggal")
    disk = selected[0]
    allowed(disk, trusted_ids() if keys is None else keys)
    require(sum(d.uuid == disk.uuid for d in disks) == 1, "UUID aktif ganda")
    require(
        fs == disk.fs
        or (disk.fs == "ntfs" and fs in {"fuseblk", "ntfs3"})
        or (disk.fs in {"ext2", "ext3"} and fs == "ext4")
        or (disk.fs == "exfat" and fs == "fuseblk"),
        "Filesystem mount berbeda",
    )
    require(TARGET.stat().st_dev != Path("/").stat().st_dev, "Mount pada eMMC ditolak")
    return disk, fs


def reserved():
    used = set()
    for line in FSTAB.read_text().splitlines():
        fields = line.partition("#")[0].split()
        if len(fields) < 2:
            continue
        src, dest = fields[:2]
        require(dest.rstrip("/") != str(TARGET), "Konflik fstab pada /mnt/External")
        src = src.replace('"', "").replace("'", "")
        if src.startswith("UUID="):
            used.add(src.upper())
        elif src.startswith(("PARTUUID=", "LABEL=", "PARTLABEL=")):
            key, value = src.split("=", 1)
            used.add(os.path.realpath("/dev/disk/by-" + key.lower() + "/" + value))
        elif src.startswith("/dev/"):
            used.add(os.path.realpath(src))
    require(
        not any(
            Path(base, "mnt-External.mount").exists()
            for base in (
                "/etc/systemd/system",
                "/run/systemd/system",
                "/lib/systemd/system",
            )
        ),
        "Unit mount lain mengelola /mnt/External",
    )
    return used


def owner():
    profile = CONFIG.with_name("profile.json")
    if not profile.exists():
        return None
    require(
        not profile.is_symlink()
        and profile.stat().st_uid == 0
        and not profile.stat().st_mode & 0o077,
        "Periksa izin profile.json",
    )
    name = json.loads(profile.read_text()).get("user")
    if not name:
        return None
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        raise ValueError("Akun drive belum tersedia") from None
    require(1000 <= user.pw_uid < 65534, "Akun drive tidak valid")
    return user


def attach():
    keys = trusted_ids()
    require(TARGET.resolve() == TARGET, "Symlink mountpoint ditolak")
    if mounted():
        return active(keys)
    disk = choose(inventory(), keys, reserved())
    if disk is None:
        return None
    driver, opts = options(disk.fs, owner())
    meta = dict(
        l.split("=", 1)
        for l in read("blkid", "-p", "-o", "export", disk.path).splitlines()
        if "=" in l
    )
    require(
        meta.get("UUID", "").upper() == disk.uuid
        and meta.get("TYPE") == disk.fs
        and "usb" in read("lsblk", "-sno", "TRAN", disk.path).split(),
        "Identitas USB berubah",
    )
    require(
        TARGET.parent.is_dir()
        and TARGET.parent.stat().st_uid == 0
        and not TARGET.parent.stat().st_mode & 0o022,
        "Induk mountpoint tidak aman",
    )
    TARGET.mkdir(mode=0o755, exist_ok=True)
    require(
        TARGET.resolve() == TARGET
        and TARGET.stat().st_uid == 0
        and not TARGET.stat().st_mode & 0o022
        and not mounted()
        and not any(TARGET.iterdir()),
        "Mountpoint berubah atau berisi data",
    )
    require(choose(inventory(), keys, reserved()) == disk, "Daftar drive berubah")
    if disk.fs == "ntfs" and shutil.which("ntfsinfo"):
        info = sp.run(["ntfsinfo", "-m", disk.path], text=True,
                      stdout=sp.PIPE, stderr=sp.STDOUT, timeout=12)
        flags = re.search(r"Volume Flags:\s*(?:0x)?([0-9a-fA-F]+)", info.stdout)
        if (flags and int(flags[1], 16) & 1) or "dirty" in info.stdout.lower():
            raise ValueError("NTFS dirty. Cadangkan data dan jalankan chkdsk /f di Windows.")
    try:
        sp.run(
            ["mount", "-t", driver, "-o", opts, disk.path, str(TARGET)],
            check=True, timeout=25,
        )
    except sp.CalledProcessError as exc:
        if disk.fs == "ntfs":
            raise ValueError("Mount NTFS gagal. Cek dmesg untuk status dirty. "
                             "Jangan paksa mount atau format.") from exc
        raise
    current, fs = active(keys)
    require(
        current.uuid == disk.uuid and current.path == disk.path,
        "Mount berubah saat pemasangan",
    )
    return current, fs


def directory(relative, user=None):
    """Pin the mounted filesystem. Only create missing components, never change old data."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(TARGET, flags)
    try:
        dev = os.fstat(fd).st_dev
        require(
            dev != os.stat("/").st_dev
            and os.path.samestat(os.fstat(fd), TARGET.stat())
            and mounted(),
            "Mount HDD berubah",
        )
        disk, _ = active(None if CONFIG.exists() else DEFAULTS)
        require(os.path.samestat(os.fstat(fd), TARGET.stat()), "Mount HDD berganti")
        parts = relative.split("/")
        for i, part in enumerate(parts):
            require(part not in ("", ".", ".."), "Jalur tidak valid")
            new = False
            try:
                os.mkdir(part, 0o755, dir_fd=fd)
                new = True
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            require(os.fstat(fd).st_dev == dev, "Mount bertingkat ditolak")
            if new and disk.fs not in MAPPED and os.fstat(fd).st_uid == 0:
                if user and i == len(parts) - 1:
                    os.fchown(fd, user.pw_uid, user.pw_gid)
                os.fchmod(
                    fd,
                    (
                        0o750
                        if i == len(parts) - 1
                        and relative != "Dokumen/Software/GAMES/STB"
                        else 0o755
                    ),
                )
    finally:
        os.close(fd)


def release_missing():
    # Only a single, vanished USB partition. Never detach busy or stacked mounts.
    rows = read("findmnt", "-nr", "-M", str(TARGET), "-o", "SOURCE,MAJ:MIN,FSTYPE").splitlines()
    if len(rows) != 1:
        return False
    source, dev, fs = rows[0].split()
    if (not re.fullmatch(r"/dev/sd[a-z]+[0-9]+", source)
            or fs not in LOCAL | {"ntfs3", "fuseblk"}
            or not re.fullmatch(r"[0-9]+:[0-9]+", dev)
            or os.path.lexists(source) or os.path.lexists("/sys/dev/block/" + dev)
            or not Path("/sys/dev/block").is_dir()):
        return False
    sp.run(["umount", "--", str(TARGET)], timeout=20, check=True)
    return not mounted()


def wake():
    if mounted():
        try:
            active()
        except ValueError as exc:
            if not release_missing():
                print("Mount lama dipertahankan", exc)
                return
    result = attach()
    if not result:
        print("Menunggu USB terdaftar")
        return
    disk, fs = result
    print("HDD aktif", disk.uuid, fs)
    user = owner()
    if user and Path("/etc/samba/all-ai.conf").is_file():
        directory("Bersama", user)
    if Path("/etc/nginx/conf.d/all-ai-games.conf").is_file():
        directory("Dokumen/Software/GAMES/STB", user)
    for service, folder in [
        ("ai-aria2.service", "Downloads/IDM"),
        ("ai-cctv.service", None),
    ]:
        if (
            sp.run(
                ["systemctl", "is-enabled", "--quiet", service], timeout=5
            ).returncode
            != 0
        ):
            continue
        if folder:
            if (TARGET / folder).is_mount() or not user:
                continue
            directory(folder, user)
        elif disk.fs == "vfat":
            print("CCTV ditunda pada FAT32")
            continue
        sp.run(["systemctl", "--no-block", "start", service], check=True, timeout=8)


def install(app, args):
    plan = app.Plan()
    raw = app.credentials.private(app, CONFIG.name) or b""
    text = merge(raw.decode(), args.uuid)
    keys = registered(text)
    if not args.uuid and sys.stdin.isatty() and sys.stdout.isatty():
        used = reserved() if not any(str(TARGET) in row for row in FSTAB.read_text().splitlines()) else None
        devices = inventory() if used is not None else []
        for disk in devices:
            if (not disk.usb or disk.mounted or disk.uuid in keys or disk.fs not in LOCAL
                    or not UUID.fullmatch(disk.uuid) or disk.path in used
                    or "UUID=" + disk.uuid in used
                    or not re.fullmatch(r"/dev/sd[a-z]+[0-9]+", disk.path)
                    or (disk.fs == "vfat" and disk.version.upper() != "FAT32")
                    or sum(d.uuid == disk.uuid for d in devices) != 1):
                continue
            size = read("lsblk", "-ndo", "SIZE", disk.path)
            if app.credentials.yes(f"Percayai USB {disk.path} {size} {disk.fs} UUID {disk.uuid}?"):
                text = merge(text, disk.uuid)
                keys = registered(text)
    plan.add(CONFIG, text, 0o600, replace=True)
    if CONFIG in plan.files:
        require((plan.files[CONFIG][0] or b"") == raw, "Daftar UUID berubah")
    prior = FSTAB.read_text()
    updated = legacy(prior, keys)
    if prior != updated:
        plan.add(FSTAB, updated, replace=True)
        require(
            FSTAB in plan.files and plan.files[FSTAB][0] == prior.encode(),
            "fstab berubah",
        )
        plan.checks.append(["findmnt", "--verify", "--tab-file", str(FSTAB)])
    plan.managed(LIB / "drives.py", Path(__file__).read_bytes(),
                 prior=("866c71591276ae238992ba8d8b65b39352e77bc725e7a51b342698f69cba3d18",
                        "480ab9c6994d0126dd20602284ed39655b5a0b3fbb30161036d02d8eee262d28",))
    plan.add(app.SYSTEM + SERVICE, (app.HERE / SERVICE).read_bytes())
    plan.add(Path("/etc/udev/rules.d") / RULE, (app.HERE / RULE).read_bytes())
    app.cctv.migrate(app, plan)
    plan.checks.append(["systemd-analyze", "verify", app.SYSTEM + SERVICE])
    was_enabled = (
        app.capture("systemctl", "is-enabled", BOOT, optional=True) == "enabled"
    )
    tx = plan.commit()
    try:
        app.run("udevadm", "control", "--reload-rules")
        if not was_enabled:
            app.run("systemctl", "enable", BOOT)
        app.run("systemctl", "start", BOOT)
    except BaseException:
        if not was_enabled:
            app.run("systemctl", "disable", BOOT)
        if tx:
            app.rollback(tx)
            app.run("systemctl", "daemon-reload")
            app.run("udevadm", "control", "--reload-rules")
        raise
    if not mounted():
        raise app.deploy.Pending("automount siap, menunggu USB tepercaya")
    return active()


if __name__ == "__main__":
    try:
        if os.geteuid() != 0:
            sys.exit(2)
        with open("/run/all-ai-drives.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            wake()
    except (OSError, ValueError, sp.SubprocessError) as exc:
        sys.exit("Drive ditunda: " + str(exc))
