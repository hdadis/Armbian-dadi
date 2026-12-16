"""Read kernel counters. Never open block devices or enumerate user files."""

import os
from pathlib import Path
import re
import time

SYS = Path("/sys")
PROC = Path("/proc")
MIB = 1024**2


def read(p):
    try:
        return p.read_text().strip()
    except OSError:
        return ""


def number(path):
    try:
        return int(read(path), 0)
    except ValueError:
        return None


def cpu():
    row = read(PROC / "stat").splitlines()
    if not row or not row[0].startswith("cpu "):
        return
    fields = [int(v) for v in row[0].split()[1:9]]
    return sum(fields), sum(fields[3:5])


def temperature(path):
    value = number(path)
    if value is not None:
        value = value / 1000 if abs(value) > 1000 else value
        if -40 <= value <= 150:
            return value


def thermal(notes, alerts):
    base = SYS / "class/thermal"
    temps = [
        v for p in base.glob("thermal_zone*/temp") if (v := temperature(p)) is not None
    ]
    if not temps:
        for hw in (SYS / "class/hwmon").glob("hwmon*"):
            if re.search("cpu|soc|coretemp|k10temp|thermal", read(hw / "name"), re.I):
                temps.extend(
                    v
                    for p in hw.glob("temp*_input")
                    if (v := temperature(p)) is not None
                )
    if temps:
        notes.append(f"Suhu zona maksimum {max(temps):.1f} °C")
        if max(temps) >= 80:
            alerts.append("Suhu zona tinggi")
    else:
        notes.append("Sensor suhu SoC tidak tersedia")
    # cpufreq cooling states are a thermal constraint. Low clock alone is not evidence.
    cooling = [
        v
        for d in base.glob("cooling_device*")
        if "cpufreq" in read(d / "type").lower()
        and (v := number(d / "cur_state")) is not None
    ]
    counts = [
        v
        for p in (SYS / "devices/system/cpu").glob(
            "cpu[0-9]*/thermal_throttle/core_throttle_count"
        )
        if (v := number(p)) is not None
    ]
    if cooling:
        notes.append("Status pendinginan CPU " + str(max(cooling)))
        if max(cooling) > 0:
            alerts.append("Pembatasan termal CPU aktif")
    if counts:
        notes.append(
            "Jumlah throttling tertinggi per inti sejak boot " + str(max(counts))
        )
    if not cooling and not counts:
        notes.append("Indikator throttling CPU tidak tersedia")


def memory(cfg, notes, alerts):
    values = {
        k: int(v)
        for k, v in re.findall(
            r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s*(\d+)",
            read(PROC / "meminfo"),
            re.M,
        )
    }
    total = values["MemTotal"]
    available = values["MemAvailable"]
    limit = min(
        total // 5, max(cfg["min_ram_mib"] * 1024, total * cfg["ram_pct"] // 100)
    )
    notes.append(
        f"RAM tersedia {available//1024}/{total//1024} MiB, ambang {limit//1024} MiB"
    )
    if available < limit:
        alerts.append("RAM tersedia rendah")
    swap = values.get("SwapTotal", 0)
    if swap:
        used = swap - values["SwapFree"]
        notes.append(f"Swap terpakai {used//1024}/{swap//1024} MiB")
        if used * 100 >= swap * 90:
            alerts.append("Penggunaan swap tinggi")
    else:
        notes.append("Tanpa swap")


def space(path, label, cfg, notes, alerts):
    disk = os.statvfs(path)
    total = disk.f_blocks * disk.f_frsize // MIB
    free = disk.f_bavail * disk.f_frsize // MIB
    limit = max(1, min(16384, total * cfg["disk_pct"] // 100))
    notes.append(f"{label} bebas {free}/{total} MiB, ambang {limit} MiB")
    if free < limit:
        alerts.append("Ruang " + label + " rendah")
    return free


def drives(notes, alerts):
    for dev in sorted((SYS / "block").glob("*")):
        if not re.fullmatch(r"mmcblk\d+|sd[a-z]+|nvme\d+n\d+", dev.name):
            continue
        emmc = read(dev / "device/type") == "MMC"
        kind = (
            "eMMC"
            if emmc
            else ("HDD" if number(dev / "queue/rotational") == 1 else "Disk")
        )
        label = f"{kind} {dev.name}"
        fields = read(dev / "stat").split()
        if len(fields) >= 7 and fields[6].isdecimal():
            notes.append(f"{label} tulis {int(fields[6])//2048} MiB sejak boot")
        if emmc:
            eol = number(dev / "device/pre_eol_info")
            wear = [
                int(x, 16)
                for x in read(dev / "device/life_time").split()
                if re.fullmatch("0x[0-9a-fA-F]{2}", x)
            ]
            wear = [x for x in wear if 1 <= x <= 11]
            notes.append(
                f"{label} kode umur {max(wear,default='?')}, pre-EOL {eol or '?'}"
            )
            if eol in (2, 3) or max(wear, default=0) >= 9:
                alerts.append("Periksa umur eMMC " + dev.name)
        elif read(dev / "device/power/runtime_status") == "active":
            for sensor in (dev / "device/hwmon").glob("hwmon*/temp1_input"):
                value = temperature(sensor)
                if value is not None:
                    notes.append(f"{label} {value:.1f} °C")
                    if value >= 55 and kind == "HDD":
                        alerts.append("Suhu HDD tinggi " + dev.name)


def sample(cfg, notes, alerts, light):
    first = cpu()
    memory(cfg, notes, alerts)
    thermal(notes, alerts)
    free = space("/", "root", cfg, notes, alerts)
    if not light:
        drives(notes, alerts)
        # Only check actual local block mounts. Never follow a network filesystem.
        for row in read(PROC / "self/mountinfo").splitlines():
            left, sep, right = row.partition(" - ")
            if (
                sep
                and left.split()[4] == "/mnt/External"
                and right.split()[0]
                in {"ext4", "xfs", "btrfs", "exfat", "ntfs3", "vfat"}
                and right.split()[1].startswith("/dev/")
            ):
                try:
                    space("/mnt/External", "eksternal", cfg, notes, alerts)
                except OSError:
                    alerts.append("Kapasitas eksternal tidak tersedia")
                break
    if first:
        time.sleep(0.2)
        second = cpu()
        if second and second[0] > first[0]:
            used = max(
                0, min(100, 100 - 100 * (second[1] - first[1]) / (second[0] - first[0]))
            )
            notes.append(
                f"CPU sesaat {used:.1f}% · load 15 menit {os.getloadavg()[2]:.2f}"
            )
            if used >= 95 and os.getloadavg()[2] >= (os.cpu_count() or 1):
                alerts.append("Beban CPU tinggi")
    return free
