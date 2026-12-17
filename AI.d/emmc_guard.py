"""Fail closed: cleanup only on the internal eMMC root filesystem."""
import os
from pathlib import Path
import re
import stat

PROTECTED = tuple(map(Path, ("/mnt", "/media", "/run/media", "/home/Shinobi",
                             "/var/lib/mysql", "/var/lib/dpkg")))
# dpkg lock is inspected by APT separately, never a deletion target.


def emmc_device():
    dev = Path("/").stat().st_dev
    sysdev = (Path("/sys/dev/block") / f"{os.major(dev)}:{os.minor(dev)}").resolve(strict=True)
    for p in (sysdev, *sysdev.parents):
        if re.fullmatch(r"mmcblk\d+", p.name):
            if (p / "device/type").read_text().strip() == "MMC":
                return dev
            break
    raise ValueError("root bukan eMMC terverifikasi")


def mountpoints():
    result = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        result.add(Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])))
    if Path("/") not in result:
        raise ValueError("mountinfo tidak lengkap")
    return result


def safe(path, tree=False):
    try:
        path = Path(path)
        if not path.is_absolute() or path == Path("/") or path.resolve() != path:
            return False
        if any(p == path or p in path.parents or (tree and path in p.parents) for p in PROTECTED):
            return False
        dev = emmc_device()
        if any(m != Path("/") and (m == path or m in path.parents or (tree and path in m.parents))
               for m in mountpoints()):
            return False
        for p in (path, *path.parents):
            if p == Path("/"):
                break
            try:
                s = p.lstat()
            except FileNotFoundError:
                continue
            if (s.st_dev != dev or stat.S_ISLNK(s.st_mode) or s.st_uid != 0
                    or s.st_mode & 0o022):
                return False
        return True
    except (OSError, ValueError, RuntimeError, IndexError):
        return False


def safe_tree(path):
    """Reject any nested mount, symbolic link or hardlinked file before cleanup."""
    path = Path(path)
    if not safe(path, tree=True) or not path.is_dir():
        return False
    try:
        dev = emmc_device()
        def fail(error):
            raise error
        for root, dirs, files in os.walk(path, followlinks=False, onerror=fail):
            for name in dirs + files:
                p = Path(root) / name
                s = p.lstat()
                if s.st_dev != dev or stat.S_ISLNK(s.st_mode):
                    return False
                if not stat.S_ISDIR(s.st_mode) and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1):
                    return False
        return safe(path, tree=True)
    except (OSError, ValueError):
        return False
