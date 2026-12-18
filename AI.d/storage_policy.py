"""Explicit cache cleanup. Never remove installed packages or application data."""
import fcntl
import os
from pathlib import Path
import re
import sys
from contextlib import contextmanager

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import emmc_guard
finally:
    sys.path.pop(0)

ARCHIVES = Path("/var/cache/apt/archives")
LISTS = Path("/var/lib/apt/lists")
NODE_CACHES = (Path("/root/.npm/_cacache"), Path("/root/.cache/node-gyp"))


@contextmanager
def apt_lock(parent, dev, mount):
    fd = os.open("lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o640, dir_fd=parent)
    try:
        attr = os.fstat(fd)
        if not emmc_guard.regular(attr, dev) or emmc_guard.mount_id(fd) != mount:
            raise PermissionError("APT lock tidak aman")
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def clean_archives(candidates=None, index=None):
    # No child apt-get under locks. Keep indexes, partial downloads and unrelated files.
    with emmc_guard.pinned(ARCHIVES) as (fd, dev, mount):
        with apt_lock(fd, dev, mount):
            for name in os.listdir(fd):
                if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*_[^/\s_]+_[a-z0-9-]+[.]deb", name):
                    continue
                if candidates is not None:
                    from urllib.parse import unquote
                    pkg, version, arch = name[:-4].split("_")
                    if not any((key, unquote(version)) in candidates for key in (pkg, pkg + ":" + arch)):
                        continue
                    if not index or index != package_index():
                        raise ValueError("indeks APT berubah")
                emmc_guard.remove_entry(fd, name, dev, mount)


def package_index():
    if not emmc_guard.safe(LISTS, tree=True):
        return ()
    result = []
    for p in LISTS.glob("*_Packages*"):
        s = p.lstat()
        if (not re.fullmatch(r".+_Packages(?:[.](?:gz|lz4|xz|bz2|zst))?", p.name)
                or not s.st_size or not emmc_guard.regular(s, emmc_guard.emmc_device())):
            return ()
        result.append((p.name, s.st_ino, s.st_size, s.st_mtime_ns))
    return tuple(sorted(result))


def finish_apt(include_indices=False):
    """Retain APT indexes even for callers using the old flag."""
    try:
        clean_archives()
        return "Arsip .deb APT diperiksa; indeks dipertahankan."
    except (OSError, ValueError) as exc:
        return "Pembersihan APT dilewati: " + type(exc).__name__


def node_build_running():
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            with path.open("rb") as stream:
                args = stream.read(65536).split(b"\0")
            if any(re.search(rb"(?:^|/)(?:npm(?:-cli\.js)?|npx(?:-cli\.js)?|node-gyp(?:\.js)?|make|gmake|gcc|g\+\+|cc1|cc1plus)(?:$| )", arg)
                   for arg in args[:4]):
                return True
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def clean_node_cache():
    # After a new vendor install or explicit full maintenance, not regular REFRESH.
    try:
        if node_build_running():
            return "Cache Node.js dipertahankan: build masih berjalan"
        for path in NODE_CACHES:
            if path.exists():
                if not emmc_guard.safe_tree(path):
                    return "Cache Node.js dilewati: target bukan eMMC aman"
                with emmc_guard.pinned(path) as (fd, dev, mount):
                    for name in os.listdir(fd):
                        emmc_guard.remove_entry(fd, name, dev, mount, recursive=True)
        return "Cache unduhan NPM dan header node-gyp diperiksa/dibersihkan."
    except (OSError, ValueError) as exc:
        return "Pembersihan cache Node.js dilewati: " + type(exc).__name__

def full_cleanup(dry, notes, alerts):
    """No downloads, package removal, service restarts, or application data deletion."""
    if dry:
        notes.append("Rencana FULL: hanya arsip .deb APT, indeks dan cache Node dipertahankan")
        return
    message = finish_apt()
    (alerts if "dilewati" in message else notes).append(message)
