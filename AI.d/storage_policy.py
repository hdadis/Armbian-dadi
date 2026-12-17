"""Installation-only cleanup. Never remove installed packages or application data."""
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
from contextlib import ExitStack, contextmanager

from refresh import local_path, mounts

ARCHIVES = Path("/var/cache/apt/archives")
LISTS = Path("/var/lib/apt/lists")
FRONTEND = Path("/var/lib/dpkg/lock-frontend")
NODE_CACHES = (Path("/root/.npm/_cacache"), Path("/root/.cache/node-gyp"))


def safe(path):
    if not local_path(path, mounts(), True):
        return False
    for parent in (path, *path.parents):
        if not parent.exists():
            continue
        attr = parent.lstat()
        if not stat.S_ISDIR(attr.st_mode) or attr.st_uid or attr.st_mode & 0o022:
            return False
    return path.is_dir()


@contextmanager
def apt_lock(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o640)
    try:
        attr = os.fstat(fd)
        if not stat.S_ISREG(attr.st_mode) or attr.st_uid or attr.st_nlink != 1:
            raise PermissionError("APT lock tidak aman")
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def finish_apt():
    """Call only after all requested modules finished successfully."""
    try:
        if not safe(ARCHIVES) or not safe(LISTS) or not safe(FRONTEND.parent):
            raise ValueError("jalur APT bukan direktori root lokal")
        # apt-get clean owns the archive lock itself; do not lock it twice.
        with ExitStack() as stack:
            stack.enter_context(apt_lock(FRONTEND))
            stack.enter_context(apt_lock(LISTS / "lock"))
            sp.run(["apt-get", "-o", "Dir::Cache::archives=" + str(ARCHIVES),
                    "clean"], check=True, timeout=60)
            for path in LISTS.iterdir():
                if path.name == "lock":
                    continue
                attr = path.lstat()
                if (stat.S_ISREG(attr.st_mode) and attr.st_uid == 0
                        and attr.st_nlink == 1):
                    path.unlink()
        print("Cache dan indeks APT dibersihkan; indeks diunduh saat paket diperlukan.")
    except (OSError, ValueError, sp.SubprocessError) as exc:
        print("Pembersihan APT dilewati:", type(exc).__name__)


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
    # Only after a newly completed vendor install, never during regular REFRESH.
    try:
        if node_build_running():
            print("Cache Node.js dipertahankan: build masih berjalan")
            return
        for path in NODE_CACHES:
            if path.exists() and safe(path):
                shutil.rmtree(path)
        print("Cache unduhan NPM dan header node-gyp dibersihkan.")
    except (OSError, ValueError) as exc:
        print("Pembersihan cache Node.js dilewati:", type(exc).__name__)
