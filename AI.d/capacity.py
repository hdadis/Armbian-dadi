"""Conservative install budget and read-only Linux memory accounting."""

from dataclasses import dataclass
from pathlib import Path
import re
import shutil

MIB = 1024**2
PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup")
FLOOR = 768
STAGING = 256
# Scoped to explicit Shinobi/Tailscale testing in deploy.install.
TEST_LOW_RAM = False


def memory():
    return {
        k: int(v) // 1024
        for k, v in re.findall(
            r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s*(\d+)",
            (PROC / "meminfo").read_text(),
            re.M,
        )
    }


@dataclass(frozen=True)
class Profile:
    label: str
    nginx: int
    samba: int
    adguard_mib: int
    aria_mib: int
    batch: int

    def unbound(self, template):
        if self != SMALL:
            return template
        return (
            template.replace(b"msg-cache-size: 2m", b"msg-cache-size: 1m")
            .replace(b"rrset-cache-size: 4m", b"rrset-cache-size: 2m")
            .replace(b"num-queries-per-thread: 128", b"num-queries-per-thread: 64")
            .replace(b"outgoing-range: 256", b"outgoing-range: 128")
        )

    def downloader(self, template):
        return template.replace(
            b"--disk-cache=4M", f"--disk-cache={self.aria_mib}M".encode()
        )


SMALL = Profile("HG680P 1 GB", 1, 2, 1, 2, 48)
STANDARD = Profile("HG680P 2 GB", 2, 4, 2, 4, 128)
LARGE = Profile("di atas 2 GiB", 0, 4, 2, 4, 128)


def profile(mem=None):
    total = (memory() if mem is None else mem)["MemTotal"]
    if total <= 0:
        raise ValueError("MemTotal tidak valid")
    return SMALL if total <= 1024 else STANDARD if total <= 2048 else LARGE


def describe():
    mem = memory()
    p = profile(mem)
    print(
        f"Profil {p.label}, RAM {mem['MemTotal']} MiB, tersedia {mem['MemAvailable']} MiB. "
        f"Nginx {p.nginx or 'tetap'}, Samba {p.samba} koneksi, cache awal AdGuard {p.adguard_mib} MiB, Aria2 {p.aria_mib} MiB."
    )


def package_sizes(report, capture, metadata=None):
    selected = re.findall(r"^Inst (\S+) (?:\[[^\]]+\] )?\(([^ )]+)", report, re.M)
    if len(selected) != len(re.findall(r"^Inst ", report, re.M)):
        raise ValueError("Format simulasi paket tidak dikenali")
    compressed = unpacked = 0
    if not selected:
        return 0, 0
    limit = profile().batch
    for pos in range(0, len(selected), limit):
        batch = selected[pos : pos + limit]
        data = capture(
            "apt-cache", "show", *(f"{name}={version}" for name, version in batch)
        )
        sizes = {}
        for block in data.split("\n\n"):
            fields = dict(
                re.findall(
                    r"^(Package|Version|Installed-Size|Size): (.+)$", block, re.M
                )
            )
            if len(fields) == 4:
                if metadata is not None:
                    metadata[fields["Package"]] = re.findall(
                        r"^(Depends|Pre-Depends|Breaks|Conflicts): (.+)$", block, re.M
                    )
                sizes[fields["Package"], fields["Version"]] = (
                    int(fields["Size"]),
                    int(fields["Installed-Size"]) * 1024,
                )
        for name, version in batch:
            key = name.split(":")[0], version
            if key not in sizes:
                raise ValueError("Ukuran paket tidak tersedia: " + name)
            archive, installed = sizes[key]
            compressed += archive
            unpacked += installed
    return compressed, unpacked


def check(extra=0, apply=True, min_ram=None):
    mem = memory()
    if min_ram is None:
        min_ram = 320 if 0 < mem.get("MemTotal", 0) <= 1024 else 384
    if TEST_LOW_RAM:
        min_ram = min(min_ram, 256)
        print("Mode uji CCTV: batas RAM 256 MiB; risiko OOM tetap ada.")
    free = shutil.disk_usage("/").free // MIB
    required = FLOOR + STAGING + (extra + MIB - 1) // MIB
    print(
        f"Root {free} MiB bebas, anggaran {required} MiB termasuk cadangan. RAM tersedia {mem['MemAvailable']} MiB."
    )
    if free < required or mem["MemAvailable"] < min_ram:
        reasons = []
        if free < required:
            reasons.append(f"eMMC {free} MiB tersedia, perlu {required} MiB")
        if mem["MemAvailable"] < min_ram:
            reasons.append(f"RAM {mem['MemAvailable']} MiB tersedia, perlu {min_ram} MiB tanpa swap")
        message = "Tunda tahap ini. " + ". ".join(reasons)
        if apply:
            raise ValueError(message)
        print(message)


def packages(report, capture, names, apply, metadata=None):
    archive, installed = package_sizes(report, capture, metadata)
    print(f"APT arsip {archive/MIB:.1f} MiB, terpasang {installed/MIB:.1f} MiB")
    # Include room for the pinned binaries and their compressed staging files.
    extra = (96 if "adguard" in names else 0) + (16 if "ariang" in names else 0)
    budget = archive + installed + extra * MIB
    check(budget, apply)
    if "shinobi" in names:
        print(
            "Paket vendor Shinobi, npm, DB dan rekaman di luar simulasi APT. Periksa sebelum tahap vendor."
        )
    return budget


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def usage(services):
    mem = memory()
    print("Memori MiB", mem)
    print("Cgroup MiB saat ini / puncak (jika tersedia)")
    for name in sorted(
        set(services)
        | {"shinobi", "pm2-root", "pipewire", "pulseaudio", "ai-refresh", "ai-health"}
    ):
        unit = name if "." in name else name + ".service"
        options = [
            (CGROUP / "system.slice" / unit, "memory.current", "memory.peak"),
            (
                CGROUP / "memory/system.slice" / unit,
                "memory.usage_in_bytes",
                "memory.max_usage_in_bytes",
            ),
        ]
        for folder, current, peak in options:
            if folder.is_dir():
                values = [read(folder / f) for f in (current, peak)]
                print(
                    name,
                    *[f"{int(v)/MIB:.1f}" if v.isdecimal() else "?" for v in values],
                )
                break
    # Process HWM is not simultaneous usage. Never inspect command lines or credentials.
    peaks = {}
    for file in PROC.glob("[0-9]*/status"):
        fields = dict(re.findall(r"^(Name|VmHWM):\s*([^\n]+)", read(file), re.M))
        name = fields.get("Name", "")
        if (
            name
            in {
                "mocp",
                "ffmpeg",
                "yt-dlp",
                "aria2c",
                "node",
                "mariadbd",
                "cupsd",
                "smbd",
                "nginx",
                "AdGuardHome",
                "unbound",
                "tailscaled",
                "cloudflared",
                "speedtest",
                "pipewire",
                "pulseaudio",
                "ntfs-3g",
                "mount.ntfs-3g",
                "saned",
                "p910nd",
            }
            and "VmHWM" in fields
        ):
            peaks[name] = max(peaks.get(name, 0), int(fields["VmHWM"].split()[0]))
    for name, value in sorted(peaks.items()):
        print(f"{name} puncak RSS terbesar satu proses hidup {value/1024:.1f} MiB")
