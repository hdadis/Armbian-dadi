"""Fail closed: cleanup only on the internal eMMC root filesystem."""
from contextlib import contextmanager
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


def mountpoints(source=Path("/proc/self/mountinfo")):
    result, ids = set(), set()
    for line in source.read_text().splitlines():
        fields = line.split()
        if (len(fields) < 10 or fields[-4] != "-" or not fields[0].isdigit()
                or not fields[1].isdigit() or fields[0] in ids
                or not re.fullmatch(r"[0-9]+:[0-9]+", fields[2])
                or not all(i.startswith("/") for i in fields[3:5])
                or re.search(r"\\(?!040|011|012|134)", fields[4])):
            raise ValueError("mountinfo invalid")
        ids.add(fields[0])
        result.add(Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])))
    if Path("/") not in result:
        raise ValueError("mountinfo tidak lengkap")
    return result


def mount_id(fd):
    data = Path(f"/proc/self/fdinfo/{fd}").read_text()
    match = re.search(r"^mnt_id:\s*(\d+)$", data, re.M)
    if not match:
        raise ValueError("missing mount id")
    return int(match[1])


def check_fd(fd, dev, mount):
    s = os.fstat(fd)
    if (s.st_dev != dev or mount_id(fd) != mount or s.st_uid or s.st_mode & 0o022
            or not stat.S_ISDIR(s.st_mode)):
        raise PermissionError("unsafe directory")



@contextmanager
def pinned(path):
    """Keep each deletion relative to a verified eMMC directory, even after a remount."""
    path = Path(path)
    if not safe(path, tree=True):
        raise PermissionError("unsafe path")
    dev = emmc_device()
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open("/", flags)
    try:
        mount = mount_id(fd)
        check_fd(fd, dev, mount)
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            check_fd(fd, dev, mount)
        yield fd, dev, mount
    finally:
        os.close(fd)


def regular(s, dev):
    return (s.st_dev == dev and s.st_uid == 0 and not s.st_mode & 0o022
            and stat.S_ISREG(s.st_mode) and s.st_nlink == 1)


def remove_entry(fd, name, dev, mount, recursive=False):
    if not name or "/" in name or name in (".", ".."):
        raise ValueError("unsafe name")
    check_fd(fd, dev, mount)
    s = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if recursive and stat.S_ISDIR(s.st_mode):
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            check_fd(child, dev, mount)
            for entry in os.listdir(child):
                remove_entry(child, entry, dev, mount, True)
        finally:
            os.close(child)
        if not os.path.samestat(s, os.stat(name, dir_fd=fd, follow_symlinks=False)):
            raise PermissionError("directory changed")
        os.rmdir(name, dir_fd=fd)
    elif regular(s, dev):
        os.unlink(name, dir_fd=fd)
    else:
        raise PermissionError("unsafe entry")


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
                    or s.st_mode & 0o022 or (stat.S_ISREG(s.st_mode) and s.st_nlink != 1)):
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
                if s.st_dev != dev or stat.S_ISLNK(s.st_mode) or s.st_uid or s.st_mode & 0o022:
                    return False
                if not stat.S_ISDIR(s.st_mode) and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1):
                    return False
        return safe(path, tree=True)
    except (OSError, ValueError):
        return False
