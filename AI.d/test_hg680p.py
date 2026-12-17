"""HG680P checks using a synthetic kernel tree. Never mount or change disk flags."""

from pathlib import Path
import io
import tempfile
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
import unittest
import yaml

import capacity as budget
import cctv
import installer as app
import refresh as r
import telemetry as t


class Device(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = r.parse((app.HERE / "refresh.conf").read_text())
        self.mock(t, "PROC", self.root / "proc")
        self.mock(t, "SYS", self.root / "sys")
        self.mock(budget, "PROC", t.PROC)
        self.mock(budget, "CGROUP", self.root / "cg")
        self.mock(cctv, "HOME", self.root / "Shinobi")
        self.mock(cctv, "TARGET", cctv.HOME / "videos")
        self.mock(cctv, "HDD", self.root / "External")

    def mock(self, obj, name, *args, **kwargs):
        ctx = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def put(self, path, data):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(data)
        return dest

    def test_temperature(self):
        for value, message in [
            (74000, []),
            (75000, ["Suhu zona mulai tinggi"]),
            (80000, ["Suhu zona tinggi"]),
        ]:
            self.put("sys/class/thermal/thermal_zone0/temp", str(value))
            alerts = []
            t.thermal([], alerts, self.cfg)
            self.assertEqual(alerts, message)
        alerts = []
        t.thermal([], alerts, dict(temp_warn_c=81, temp_high_c=85))
        self.assertFalse(alerts)
        with self.assertRaises(ValueError):
            r.parse(
                (app.HERE / "refresh.conf")
                .read_text()
                .replace("temp_high_c=80", "temp_high_c=75")
            )

    def test_ram_15_percent(self):
        self.assertEqual(self.cfg["ram_pct"], 15)
        for free, warn in [(276, True), (277, False)]:
            self.put(
                "proc/meminfo",
                f"MemTotal: 1887436 kB\nMemAvailable: {free*1024} kB\nSwapTotal: 926600 kB\nSwapFree: 900000 kB",
            )
            alerts = []
            t.memory(self.cfg, [], alerts)
            self.assertEqual(bool(alerts), warn)

    def test_legacy_threshold_override(self):
        text = (
            (app.HERE / "refresh.conf").read_text().replace("ram_pct=15", "ram_pct=12")
        )
        old = "\n".join(
            line for line in text.splitlines() if not line.startswith("temp_")
        )
        self.assertEqual(r.parse(old)["ram_pct"], 12)
        self.assertEqual(r.parse(old)["temp_high_c"], 80)

    def disk(self, fs="fuseblk", dev="0:37", busy=1):
        self.put(
            "proc/self/mountinfo",
            f"41 12 {dev} / /mnt/External rw - {fs} /dev/sda1 rw\n",
        )
        self.put("sys/class/block/sda1/dev", "8:1")
        self.put("sys/block/sda/device/power/runtime_status", "active")
        self.put("sys/block/sda/stat", f"0 0 0 0 0 0 0 0 {busy} 1")

    def test_ntfs_variants(self):
        space = self.mock(t, "space")
        for fs, dev in [("ntfs", "8:1"), ("ntfs3", "8:1"), ("fuseblk", "0:37")]:
            self.disk(fs, dev)
            t.storage(self.cfg, [], [], False)
            self.assertEqual(space.call_args.args[0], "/mnt/External")
            space.reset_mock()

    def test_no_wake(self):
        self.disk(busy=0)
        space = self.mock(t, "space")
        self.put("sys/block/sda/device/hwmon/hwmon1/temp1_input", "90000")
        alerts = []
        t.storage(self.cfg, [], alerts, False)
        t.drives([], alerts)
        self.assertFalse(alerts)
        self.disk()
        t.storage(self.cfg, [], alerts, True)
        self.put("sys/block/sda/device/power/runtime_status", "suspended")
        t.storage(self.cfg, [], alerts, False)
        space.assert_not_called()

    def test_nonlocal_and_mismatched_sources(self):
        self.disk()
        for src in [
            ("fuseblk", "/dev/mmcblk0p1", "0:1"),
            ("ntfs", "/dev/sda1", "8:2"),
            ("cifs", "//host/share", "0:1"),
            ("fuseblk", "/dev/sda2", "0:7"),
        ]:
            self.assertIsNone(t.external_disk(src))

    def test_zram_log_low_space(self):
        self.put("proc/self/mountinfo", "8 1 252:1 / /var/log rw - ext4 /dev/zram1 rw")
        self.put("sys/class/block/zram1/dev", "252:1")
        self.mock(
            t.os, "statvfs", return_value=Mock(f_bavail=4, f_blocks=50, f_frsize=t.MIB)
        )
        self.assertTrue(t.zram_log())
        notes, alerts = [], []
        t.storage(self.cfg, notes, alerts, True)
        self.assertIn("Ruang log ZRAM rendah", alerts)
        cmd = self.mock(r, "cmd")
        r.rotate({Path("/var/log")}, False, notes)
        cmd.assert_not_called()
        self.assertIn("ZRAM hampir penuh", notes[-1])
        self.put("sys/class/block/zram1/dev", "252:2")
        self.assertFalse(t.zram_log())

    def test_zram_log_only_verified_mount(self):
        self.mock(t, "zram_log", return_value=True)
        self.mock(
            t.os, "statvfs", return_value=Mock(f_bavail=42, f_blocks=50, f_frsize=t.MIB)
        )
        local = self.mock(r, "local_path", return_value=False)
        r.rotate({Path("/var/log"), Path("/var/log/all-ai/extra")}, True, [])
        self.assertEqual(local.call_args.args[1], {Path("/var/log/all-ai/extra")})

    def test_peak_readout(self):
        self.put("proc/meminfo", "MemTotal: 1887436 kB\nMemAvailable: 410000 kB")
        self.put("proc/42/status", "Name:\tffmpeg\nVmHWM:\t30720 kB\n")
        self.put("cg/system.slice/smbd.service/memory.current", "1048576")
        self.put("cg/system.slice/smbd.service/memory.peak", "5242880")
        self.put(
            "cg/memory/system.slice/nginx.service/memory.max_usage_in_bytes", "8388608"
        )
        out = io.StringIO()
        with redirect_stdout(out):
            budget.usage(["smbd", "nginx"])
        for text in (
            "smbd 1.0 5.0",
            "nginx ? 8.0",
            "ffmpeg puncak RSS terbesar satu proses hidup 30.0",
        ):
            self.assertIn(text, out.getvalue())

    def test_package_metadata(self):
        self.put("proc/meminfo", "MemTotal: 1887436 kB")
        report = "Inst foo (1.2 jammy [arm64])\nInst bar:arm64 (3 jammy [arm64])"
        metadata = "Package: foo\nVersion: 1.2\nSize: 200\nInstalled-Size: 1\n\nPackage: bar\nVersion: 3\nInstalled-Size: 2\nSize: 400\n"
        self.assertEqual(
            budget.package_sizes(report, Mock(return_value=metadata)), (600, 3072)
        )
        with self.assertRaises(ValueError):
            budget.package_sizes(report, Mock(return_value=""))

    def test_storage_and_ram_gate(self):
        mem = self.mock(
            budget, "memory", return_value={"MemAvailable": 450, "SwapFree": 905}
        )
        disk = self.mock(
            budget.shutil, "disk_usage", return_value=Mock(free=2764 * t.MIB)
        )
        budget.check(1408 * t.MIB)
        with self.assertRaises(ValueError):
            budget.check(1800 * t.MIB)
        mem.return_value = {"MemAvailable": 210, "SwapFree": 905}
        with self.assertRaises(ValueError):
            budget.check()
        disk.return_value = Mock(free=100 * t.MIB)
        budget.check(apply=False)

    def test_dns_and_workers(self):
        self.put("proc/meminfo", "MemTotal: 1887436 kB")
        self.assertEqual(
            app.nginx_workers("worker_processes auto; # ok"), "worker_processes 2; # ok"
        )
        for raw in (
            "worker_processes 1;",
            "# worker_processes auto;",
            "worker_processes 4;",
        ):
            self.assertEqual(app.nginx_workers(raw), raw)
        for cache in (None, 0, 103424):
            cfg = {"dns": {"upstream_dns": ["1.1.1.1"]}}
            if cache is not None:
                cfg["dns"]["cache_size"] = cache
            result = yaml.safe_load(app.dns_config(yaml.safe_dump(cfg), False))
            self.assertEqual(
                result["dns"]["cache_size"], cache if cache is not None else 2 * t.MIB
            )

    def test_storage_guard_usb(self):
        self.mock(Path, "is_mount", return_value=True)
        cmd = self.mock(
            cctv, "command", side_effect=["/dev/sda1 fuseblk 0:43", "usb", "AAAA-BBBB"]
        )
        self.mock(cctv.shutil, "disk_usage", return_value=Mock(free=5 * 2**30))
        self.assertEqual(cctv.storage(), ("AAAA-BBBB", "0:43"))
        cmd.side_effect = ["/dev/mmcblk0p1 ext4 179:1"]
        with self.assertRaises(ValueError):
            cctv.storage()

    def test_wrong_disk_cannot_bind(self):
        self.mock(cctv, "storage", return_value=("ABCD", "8:1"))
        mount = self.mock(cctv.sp, "run")
        with self.assertRaises(ValueError):
            cctv.bind("EEEE")
        mount.assert_not_called()

    def test_protect_existing_footage(self):
        self.put("Shinobi/conf.json", '{"videosDir":"__DIR__/videos/"}')
        video = self.put("Shinobi/videos/keep.mp4", "do not move")
        cmd = self.mock(cctv, "command")
        with self.assertRaises(ValueError):
            cctv.setup(Mock(SYSTEM="/unused/"), "ABCD")
        cmd.assert_not_called()
        self.assertEqual(video.read_text(), "do not move")
        self.put("Shinobi/conf.json", '{"videosDir":"/custom/path"}')
        with self.assertRaises(ValueError):
            cctv.validate_config()

    def test_no_consent_no_flag(self):
        self.put("Shinobi/conf.json", "{}")
        fake = Mock(SYSTEM="/unused/")
        fake.credentials.yes.return_value = False
        cmd = self.mock(cctv, "command", return_value="ext4")
        with self.assertRaises(ValueError):
            cctv.setup(fake, "ABCD")
        self.assertEqual(cmd.call_count, 1)
        fake.run.assert_not_called()
        self.assertFalse(cctv.TARGET.exists())

    def test_no_write_to_unprotected_mount(self):
        self.put("Shinobi/conf.json", "{}")
        cctv.TARGET.mkdir()
        cctv.HDD.mkdir()
        # The test directory sits on the system disk. Even an apparent match must fail.
        import os

        dev = cctv.HDD.stat().st_dev
        self.mock(
            cctv, "storage", return_value=("ABCD", f"{os.major(dev)}:{os.minor(dev)}")
        )
        self.mock(cctv, "protected", return_value=False)
        mount = self.mock(cctv.sp, "run")
        with self.assertRaises(ValueError):
            cctv.bind("ABCD")
        mount.assert_not_called()

    def test_rollback_after_mount_failure(self):
        self.put("Shinobi/conf.json", "{}")
        fake = Mock(SYSTEM="/temporary/")
        fake.credentials.yes.return_value = True
        fake.Plan.return_value.files = {}
        self.mock(cctv, "storage", return_value=("ABCD", "8:1"))
        self.mock(cctv, "protected", side_effect=[False, True])
        self.mock(cctv, "bind", side_effect=ValueError)
        cmd = self.mock(cctv, "command", return_value="ext4")
        with self.assertRaises(ValueError):
            cctv.setup(fake, "ABCD")
        fake.rollback.assert_called_once()
        cmd.assert_any_call("chattr", "+i", str(cctv.TARGET))
        cmd.assert_any_call("chattr", "-i", str(cctv.TARGET))

    def test_no_unverified_recording_mount(self):
        self.assertIn("RequiresMountsFor=/mnt/External", cctv.unit("ABCD"))
        with self.assertRaises(ValueError):
            cctv.unit("1111\nExtra=argument")


if __name__ == "__main__":
    unittest.main()
