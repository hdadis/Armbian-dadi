"""Conservative install budget and read-only Linux memory accounting."""

from pathlib import Path
import re
import shutil

MIB = 1024**2
PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup")
FLOOR = 768
STAGING = 256


def memory():
    return {
        k: int(v) // 1024
        for k, v in re.findall(
            r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s*(\d+)",
            (PROC / "meminfo").read_text(),
            re.M,
        )
    }


def package_sizes(report, capture):
    selected = re.findall(r"^Inst (\S+) \((\S+)", report, re.M)
    if not selected:
        if re.search(r"^Inst ", report, re.M):
            raise ValueError("Format simulasi paket tidak dikenali")
        return 0, 0
    compressed = unpacked = 0
    for pos in range(0, len(selected), 128):
        batch = selected[pos : pos + 128]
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


def check(extra=0, apply=True, min_ram=384):
    mem = memory()
    free = shutil.disk_usage("/").free // MIB
    required = FLOOR + STAGING + (extra + MIB - 1) // MIB
    print(
        f"Root {free} MiB bebas, anggaran {required} MiB termasuk cadangan. RAM tersedia {mem['MemAvailable']} MiB."
    )
    if free < required or mem["MemAvailable"] < min_ram:
        message = f"Tunda tahap ini. Perlu root {required} MiB dan RAM tersedia {min_ram} MiB, tanpa menghitung swap."
        if apply:
            raise ValueError(message)
        print(message)


def packages(report, capture, names, apply):
    archive, installed = package_sizes(report, capture)
    print(f"APT arsip {archive/MIB:.1f} MiB, terpasang {installed/MIB:.1f} MiB")
    # Include room for the pinned binaries and their compressed staging files.
    extra = (96 if "adguard" in names else 0) + (16 if "ariang" in names else 0)
    check(archive + installed + extra * MIB, apply)
    if "shinobi" in names:
        print(
            "Paket vendor Shinobi, npm, DB dan rekaman di luar simulasi APT. Periksa sebelum tahap vendor."
        )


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
