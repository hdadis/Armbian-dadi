#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
[[ $EUID == 0 ]] || { echo "Jalankan sebagai root"; exit 1; }
exec 9>/run/fix-clean-0231.lock
flock -n 9
cd /usr/local/share/all-ai
[[ $(pwd -P) == /usr/local/share/all-ai && $(stat -c %u .) == 0 && -z $(find . -maxdepth 0 -perm /022 -print) ]]
grep -Fq 'storage_policy.full_cleanup(' refresh.py || { echo 'refresh.py berbeda, dibatalkan'; exit 1; }
if systemctl is-active --quiet ai-full-clean.service; then echo 'Tunggu clean selesai'; exit 1; fi
tmp=$(mktemp -d ./.fix-clean.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
cat > "$tmp/clean-stb.py" <<'HELPER'
#!/usr/bin/python3 -I
# STB HG680P Armbian 24. Tanpa argumen hanya simulasi.
# --apply membersihkan arsip dan indeks APT serta cache build Node milik root.
# Jalankan apt-get update sebelum pemasangan paket berikutnya.
import argparse
import pwd
import fcntl
import shutil
from contextlib import nullcontext
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat

def emmc_device():
    dev = Path("/").stat().st_dev
    sysdev = (Path("/sys/dev/block") / f"{os.major(dev)}:{os.minor(dev)}").resolve(strict=True)
    for p in (sysdev, *sysdev.parents):
        if re.fullmatch(r"mmcblk\d+", p.name):
            if (p / "device/type").read_text().strip() == "MMC":
                return dev
            break
    raise ValueError("root bukan eMMC terverifikasi")


def mount_id(fd):
    data = Path(f"/proc/self/fdinfo/{fd}").read_text()
    match = re.search(r"^mnt_id:\s*(\d+)$", data, re.M)
    if not match:
        raise ValueError("missing mount id")
    return int(match[1])


def check_fd(fd, dev, mount, apt_parent=False):
    s = os.fstat(fd)
    # Armbian: allow root:root 0775 only on the parent of archives.
    trusted = apt_parent and s.st_gid == 0 and stat.S_IMODE(s.st_mode) == 0o775
    if (s.st_dev != dev or mount_id(fd) != mount or s.st_uid or (s.st_mode & 0o022 and not trusted)
            or not stat.S_ISDIR(s.st_mode)):
        raise PermissionError("Direktori atau mount tidak aman: " + os.readlink(f"/proc/self/fd/{fd}"))



@contextmanager
def pinned(path):
    """Keep each deletion relative to a verified eMMC directory, even after a remount."""
    path = Path(path)
    if path not in TARGETS:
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
            check_fd(fd, dev, mount, apt_parent=(path == ARCHIVES and part == "apt"))
        yield fd, dev, mount
    finally:
        os.close(fd)


def regular(s, dev, extra_uid=None):
    return (s.st_dev == dev and (s.st_uid == 0 or s.st_uid == extra_uid) and not s.st_mode & 0o022
            and stat.S_ISREG(s.st_mode) and s.st_nlink == 1)


def remove_entry(fd, name, dev, mount, recursive=False, extra_uid=None):
    if not name or "/" in name or name in (".", ".."):
        raise ValueError("unsafe name")
    check_fd(fd, dev, mount)
    s = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if recursive and stat.S_ISDIR(s.st_mode):
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            check_fd(child, dev, mount)
            for entry in os.listdir(child):
                remove_entry(child, entry, dev, mount, True, extra_uid)
        finally:
            os.close(child)
        if not os.path.samestat(s, os.stat(name, dir_fd=fd, follow_symlinks=False)):
            raise PermissionError("directory changed")
        os.rmdir(name, dir_fd=fd)
    elif regular(s, dev, extra_uid):
        os.unlink(name, dir_fd=fd)
    else:
        raise PermissionError("unsafe entry")


ARCHIVES = Path("/var/cache/apt/archives")
LISTS = Path("/var/lib/apt/lists")
NODE_CACHES = (Path("/root/.npm/_cacache"), Path("/root/.cache/node-gyp"))


@contextmanager
def apt_lock(parent, dev, mount):
    fd = os.open("lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o640, dir_fd=parent)
    try:
        attr = os.fstat(fd)
        if not regular(attr, dev) or mount_id(fd) != mount:
            raise PermissionError("APT lock tidak aman")
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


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


TARGETS = (ARCHIVES, *NODE_CACHES, LISTS)
MIB = 2**20


def wanted(path, name):
    if path == ARCHIVES:
        return re.fullmatch(r"[a-z0-9][a-z0-9+.-]*_[^/\s_]+_[a-z0-9-]+\.deb", name)
    if path == LISTS:
        return re.fullmatch(r"[^.\s][^\s]*_(?:InRelease|Release(?:\.gpg)?|Packages|Sources|Translation-[\w-]+|Contents-[\w-]+|Commands-[\w-]+|Components-[\w-]+\.yml)(?:\.(?:lz4|gz|xz|bz2|zst))?", name)
    return True


def scan(fd, dev, mount, recursive, path=None, extra_uid=None):
    check_fd(fd, dev, mount)
    total = 0
    for name in os.listdir(fd):
        if path is not None and not wanted(path, name):
            continue
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if recursive and stat.S_ISDIR(st.st_mode):
            child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                total += scan(child, dev, mount, True, extra_uid=extra_uid)
            finally:
                os.close(child)
        elif not regular(st, dev, extra_uid):
            raise PermissionError("Entri tidak aman: " + repr(name))
        total += st.st_blocks * 512
    return total


def clean(path, apply):
    node = path in NODE_CACHES
    extra_uid = None
    if path == NODE_CACHES[1]:
        try:
            extra_uid = pwd.getpwnam("dadi").pw_uid
        except KeyError:
            pass
    with pinned(path) as (fd, dev, mount):
        if node and node_build_running():
            raise BlockingIOError("Build Node atau kompilasi sedang berjalan")
        with apt_lock(fd, dev, mount) if apply and not node else nullcontext():
            before = scan(fd, dev, mount, node, path, extra_uid)
            print(f"{path}  {before/MIB:.2f} MiB", flush=True)
            if apply:
                for name in os.listdir(fd):
                    if wanted(path, name):
                        remove_entry(fd, name, dev, mount, node, extra_uid)
                left = scan(fd, dev, mount, node, path, extra_uid)
                print(f"  Tersisa {left/MIB:.2f} MiB")


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--retry", action="store_true", help="Hanya arsip APT dan cache node-gyp")
    args = parser.parse_args()
    apply = args.apply
    if os.geteuid() != 0:
        raise SystemExit("Jalankan sebagai root.")
    try:
        dev = emmc_device()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Dibatalkan. Root eMMC gagal diverifikasi: {exc}")
    print("BERSIHKAN" if apply else "SIMULASI", "eMMC", os.major(dev), os.minor(dev))
    start = shutil.disk_usage("/").free
    failed = False
    for path in ((ARCHIVES, NODE_CACHES[1]) if args.retry else TARGETS):
        try:
            clean(path, apply)
        except FileNotFoundError as exc:
            if path.exists():
                print(path, "Berubah saat diperiksa", exc)
                failed = True
            else:
                print(path, "Tidak ada")
        except (OSError, ValueError) as exc:
            print(path, "Tidak selesai", type(exc).__name__, exc)
            failed = True
    end = shutil.disk_usage("/").free
    print(f"eMMC bebas {start/MIB:.1f} -> {end/MIB:.1f} MiB, perubahan {(end-start)/MIB:+.1f} MiB")
    if apply:
        print("Sebelum memasang paket lagi, jalankan apt-get update.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
HELPER
cat > "$tmp/storage_policy.py" <<'POLICY'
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
    """Run the same isolated, eMMC-only helper as the standalone STB trial."""
    if dry:
        notes.append("Rencana FULL: bersihkan arsip .deb, cache NPM dan node-gyp root, serta indeks APT di eMMC.")
        return
    import subprocess
    helper = Path(__file__).resolve().with_name("clean-stb.py")
    try:
        result = subprocess.run(
            ["/usr/bin/python3", "-IB", str(helper), "--apply"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=150,
        )
        notes.extend(result.stdout.strip().splitlines())
        if result.returncode:
            alerts.append("Pembersihan eMMC tidak lengkap. Periksa laporan per direktori.")
    except (OSError, subprocess.SubprocessError) as exc:
        alerts.append("Pembersihan eMMC terhenti: " + type(exc).__name__)
POLICY
new=794b5ad9255ad98d6e950ea6504e2e60bcbfc9fd15b2fbc3b3f42fe00691829e
helper=af5f63df27ed369afb5ec09fbb6f59652a12373c39df7218299e353f2d3d400a
check(){ echo "$1  $2" | sha256sum -c --status; }
check "$new" "$tmp/storage_policy.py"
check "$helper" "$tmp/clean-stb.py"
[[ ! -L storage_policy.py && ! -L clean-stb.py ]]
if ! check 223f4e96630d37fe79b7cbddbc706336e5ba0b05012900c19667ff3a685dd956 storage_policy.py && ! check "$new" storage_policy.py; then
 echo "Versi storage_policy.py berbeda. Tidak ada perubahan."; sha256sum storage_policy.py; exit 1
fi
if [[ -e clean-stb.py ]] && ! check "$helper" clean-stb.py; then echo 'Helper lain terdeteksi, dibatalkan'; exit 1; fi
python3 -IB - "$tmp" <<'PY'
from pathlib import Path
import sys
for p in Path(sys.argv[1]).glob('*.py'):compile(p.read_bytes(),str(p),'exec')
PY
bak=$(mktemp -d /root/backup-clean.XXXXXX)
cp -p storage_policy.py "$bak/"
echo "Cadangan: $bak"
chmod 644 "$tmp/"*.py
mv -fT "$tmp/clean-stb.py" clean-stb.py
mv -fT "$tmp/storage_policy.py" storage_policy.py
echo "Pembaruan terpasang. Simulasi tanpa menghapus cache:"
python3 -IB clean-stb.py
systemctl list-timers --all ai-full-clean.timer --no-pager
