"""No host service changes, hardware writes or network requests."""

from pathlib import Path
import json
import subprocess as sp
import tempfile
import unittest
from unittest.mock import Mock, patch

import installer as app
import refresh as r
import telemetry as t
import schedules as s


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = r.parse((app.HERE / "refresh.conf").read_text())
        for name in ("RECOVERY", "HEALTH", "LAST", "LOCK", "STATUS"):
            self.mock(r, name, self.root / name)
        self.mock(t, "PROC", self.root / "proc")
        self.mock(t, "SYS", self.root / "sys")

    def mock(self, obj, name, *args, **kwargs):
        ctx = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path


class Health(Fixture):
    def test_backward_config(self):
        text = (app.HERE / "refresh.conf").read_text()
        old = "\n".join(line for line in text.splitlines() if "_pct" not in line)
        self.assertEqual(r.parse(old), self.cfg)
        for bad in ["ram_pct=21", "disk_pct=0", "disk_pct=31"]:
            with self.assertRaises(ValueError):
                r.parse(old + "\n" + bad)

    def test_health_does_not_delay_full_cycle(self):
        self.mock(r.os, "geteuid", return_value=0)
        self.mock(r, "config", return_value=self.cfg)
        inspect = self.mock(
            r,
            "inspect",
            side_effect=[
                (["cpu"], [], False),
                (["full"], ["Suhu HDD tinggi sda"], False),
                (["cpu"], [], False),
            ],
        )
        r.scheduled(True)
        self.assertFalse(r.LAST.exists())
        r.scheduled()
        last = r.LAST.read_bytes()
        r.scheduled(True)
        r.scheduled()
        self.assertEqual(inspect.call_count, 3)
        self.assertEqual(r.LAST.read_bytes(), last)
        self.assertEqual(json.loads(r.HEALTH.read_text())["notes"], ["cpu"])
        self.assertIn("Suhu HDD tinggi sda", json.loads(r.STATUS.read_text())["alerts"])
        self.assertEqual(r.HEALTH.stat().st_mode & 0o077, 0)

    def test_light_skips_disk_and_apt(self):
        self.mock(r, "inventory", return_value={})
        self.mock(r, "mounts", return_value={Path("/")})
        self.mock(r, "duplicate", return_value=False)
        self.put("proc/meminfo", "MemTotal: 512000 kB\nMemAvailable: 200000 kB")
        self.put("proc/stat", "cpu 1 1 1 1 0 0 0 0")
        skip = [self.mock(r, "clean"), self.mock(r, "rotate"), self.mock(t, "drives")]
        r.inspect(self.cfg, False, light=True)
        for method in skip:
            method.assert_not_called()

    def test_thermal_and_throttle(self):
        self.put("sys/class/thermal/thermal_zone0/temp", "82000")
        self.put("sys/class/thermal/cooling_device0/type", "thermal-cpufreq-0")
        self.put("sys/class/thermal/cooling_device0/cur_state", "2")
        self.put(
            "sys/devices/system/cpu/cpu0/thermal_throttle/core_throttle_count", "5"
        )
        notes, alerts = [], []
        t.thermal(notes, alerts)
        self.assertEqual(len(alerts), 2)
        self.assertIn("82.0", " ".join(notes))
        self.assertIn("sejak boot 5", " ".join(notes))

    def test_cpu_load_and_no_sensor(self):
        self.mock(t, "cpu", side_effect=[(500, 20), (600, 21)])
        self.mock(t.os, "getloadavg", return_value=(1, 1, 999))
        self.mock(t.os, "cpu_count", return_value=4)
        self.put("proc/meminfo", "MemTotal: 1000000 kB\nMemAvailable: 300000 kB")
        notes, alerts = [], []
        t.sample(self.cfg, notes, alerts, True)
        self.assertIn("Beban CPU tinggi", alerts)
        self.assertIn("tidak tersedia", " ".join(notes))
        self.assertNotIn("Pembatasan termal CPU aktif", alerts)

    def test_memory_proportions(self):
        for total, avail, low in [
            (256, 60, False),
            (256, 42, True),
            (8192, 700, True),
            (8192, 950, True),
            (8192, 1400, False),
        ]:
            self.put(
                "proc/meminfo",
                f"MemTotal: {total*1024} kB\nMemAvailable: {avail*1024} kB\nSwapTotal: 1000 kB\nSwapFree: 50 kB",
            )
            alerts = []
            t.memory(self.cfg, [], alerts)
            self.assertIn("Penggunaan swap tinggi", alerts)
            self.assertEqual("RAM tersedia rendah" in alerts, low)

    def test_storage_proportions(self):
        usage = self.mock(t.os, "statvfs")
        for total, free, low in [
            (4096, 600, False),
            (65536, 5000, True),
            (10**6, 20000, False),
        ]:
            usage.return_value = Mock(f_blocks=total, f_bavail=free, f_frsize=t.MIB)
            alerts = []
            t.space("/", "root", self.cfg, [], alerts)
            self.assertEqual(bool(alerts), low)

    def test_emmc_and_hdd(self):
        for file, value in {
            "mmcblk0/device/type": "MMC",
            "mmcblk0/device/life_time": "0x01 0x0a",
            "mmcblk0/device/pre_eol_info": "0x02",
            "sda/queue/rotational": "1",
            "sda/device/power/runtime_status": "active",
            "sda/device/hwmon/hwmon1/temp1_input": "58000",
            "sda/stat": "1 0 2 3 4 5 4096 0 1",
        }.items():
            self.put("sys/block/" + file, value)
        notes, alerts = [], []
        t.drives(notes, alerts)
        self.assertIn("Periksa umur eMMC mmcblk0", alerts)
        self.assertIn("Suhu HDD tinggi sda", alerts)
        self.assertIn("tulis 2 MiB", " ".join(notes))

    def test_no_remote_stat(self):
        self.put("proc/self/mountinfo", "1 2 3:0 / /mnt/External rw - nfs remote rw")
        self.mock(t, "memory")
        space = self.mock(t, "space")
        t.sample(self.cfg, [], [], False)
        self.assertEqual(space.call_count, 1)

    def test_probes_never_restart_active(self):
        self.mock(r.shutil, "which", return_value=True)
        self.mock(r, "http_probe", return_value=False)
        cmd = self.mock(
            r, "cmd", side_effect=["scheduler is running", "PONG from pid 2"]
        )
        self.cfg["recover"] = {"nginx"}
        alerts = []
        r.check_services(
            self.cfg,
            {name: ("active", True) for name in ("nginx", "cups", "smbd")},
            False,
            False,
            [],
            alerts,
        )
        self.assertEqual(alerts, ["Periksa fungsi nginx"])
        self.assertEqual(
            [c.args[0] for c in cmd.call_args_list], ["lpstat", "smbcontrol"]
        )

    def test_nginx_loopback_only(self):
        paths = [
            self.put("lan", "listen 192.168.1.2:8282;"),
            self.put("loop", "listen 127.0.0.1:8085;"),
        ]
        self.mock(Path, "glob", return_value=paths)
        http = self.mock(r.http.client, "HTTPConnection")
        http.return_value.getresponse.return_value.status = 200
        self.assertTrue(r.http_probe())
        http.assert_called_once_with("127.0.0.1", 8085, timeout=2)
        http.return_value.request.assert_called_once_with("HEAD", "/")

    def test_failed_starts_count_and_cooldown(self):
        now = self.mock(r.time, "monotonic", return_value=100)
        show = "ActiveState=failed\nUnitFileState=enabled\nResult=exit-code"
        cmd = self.mock(
            r,
            "cmd",
            side_effect=[
                show,
                sp.TimeoutExpired("start", 12),
                show,
                "",
                "active",
                show,
                "",
                "active",
            ],
        )
        self.assertFalse(r.recover("nginx", False, []))
        now.return_value = 200
        self.assertIsNone(r.recover("nginx", False, []))
        now.return_value = 3700
        self.assertTrue(r.recover("nginx", False, []))
        now.return_value = 10000
        self.assertIsNone(r.recover("nginx", False, []))
        now.return_value = 86600
        self.assertTrue(r.recover("nginx", False, []))
        self.assertEqual(sum(c.args[1] == "start" for c in cmd.call_args_list), 3)

    def test_no_bypass_systemd_limit_or_token_conflict(self):
        cmd = self.mock(r, "cmd")
        for error in ("Result=start-limit-hit", "ExecMainStatus=78"):
            cmd.return_value = "ActiveState=failed\nUnitFileState=enabled\n" + error
            self.assertIsNone(r.recover("ai-monitor", False, []))
        self.assertEqual(cmd.call_count, 2)
        self.assertFalse(r.RECOVERY.exists())

    def test_one_attempt_per_cycle(self):
        self.cfg["recover"] = {"nginx", "unbound"}
        recover = self.mock(r, "recover", return_value=False)
        r.check_services(
            self.cfg,
            {name: ("failed", True) for name in self.cfg["recover"]},
            False,
            False,
            [],
            [],
        )
        self.assertEqual(recover.call_count, 1)

    def test_log_guard(self):
        self.mock(r.emmc_guard, "safe", return_value=True)
        directory = self.root / "logs"
        self.mock(r, "LOGDIR", directory)
        self.mock(r, "RULE", app.HERE / "refresh.logrotate")
        cmd = self.mock(r, "cmd")
        self.mock(r.shutil, "which", return_value=True)
        r.rotate({directory}, False, ["Pulih nginx"])
        self.assertFalse(directory.exists())
        original = self.put("logs/maintenance.log", "personal")
        with self.assertRaises(PermissionError):
            r.rotate(set(), False, ["Pulih nginx"])
        self.assertEqual(original.read_text(), "personal")
        cmd.assert_not_called()

    def test_slow_timer_listing(self):
        def slow(*args, timeout):
            if timeout < 12:
                raise sp.TimeoutExpired(args, timeout)
            self.assertTrue(30 <= timeout <= 60)
            if args[1] == "list-unit-files":
                return "cleanup-stb.timer enabled"
            return "clean-stb.timer loaded active waiting"

        command = self.mock(r, "cmd", side_effect=slow)
        self.assertEqual(r.legacy_timers(), {"clean-stb.timer", "cleanup-stb.timer"})
        self.assertEqual(command.call_count, 2)

    def test_partial_timer_inventory_is_not_clearance(self):
        for failure in (
            sp.TimeoutExpired("systemctl", 30),
            sp.CalledProcessError(1, "systemctl"),
            FileNotFoundError(),
        ):
            with patch.object(r, "cmd", side_effect=["", failure]):
                with self.assertRaisesRegex(r.ScheduleUnavailable, "list-unit-files"):
                    r.legacy_timers()

    def test_timeout_monitor_only(self):
        self.mock(r, "legacy_cron", return_value=[])
        self.mock(r, "inventory", return_value={"nginx": ("failed", True)})
        self.mock(r, "mounts", return_value={Path("/")})
        sample = self.mock(t, "sample", return_value=100)
        self.mock(t, "zram_log", return_value=False)
        self.mock(r, "cmd", side_effect=sp.TimeoutExpired("systemctl", 30))
        writes = [self.mock(r, name) for name in ("clean", "rotate", "recover")]
        for light in (False, True):
            _, alerts, _ = r.inspect(
                {**self.cfg, "recover": {"nginx"}}, False, light=light
            )
            self.assertIn("Gagal nginx", alerts)
            self.assertTrue(any("hanya pantau" in line for line in alerts))
        self.assertEqual(sample.call_count, 2)
        for method in writes:
            method.assert_not_called()

    def test_timer_filter(self):
        listing = "fwupd-refresh.timer enabled\nai-health.timer enabled\nai-refresh.timer enabled"
        command = self.mock(r, "cmd", return_value=listing)
        self.assertFalse(r.legacy_timers())
        command.side_effect = ["", listing + "\nall-ai-refresh.timer enabled"]
        self.assertEqual(r.legacy_timers(), {"all-ai-refresh.timer"})

    def test_update_timer_and_reinstall(self):
        self.mock(app, "trusted")
        self.mock(r, "config", return_value={**self.cfg, "interval_hours": 8})
        files = {}
        self.mock(app, "current", side_effect=lambda p: files.get(Path(p)))
        self.mock(app, "attributes", return_value=[0o600, 0, 0])
        commits = []

        def stage(plan):
            commits.append(len(plan.files))
            for p, (_, data, mode) in plan.files.items():
                files[p] = data

        self.mock(app.Plan, "commit", stage)
        app.setup_refresh()
        self.assertIn(
            b"OnUnitActiveSec=8h", files[Path(app.SYSTEM + "ai-refresh.timer")]
        )
        self.assertIn(Path("/usr/local/share/all-ai/telemetry.py"), files)
        app.setup_refresh()
        self.assertEqual(commits[-1], 0)

    def test_units(self):
        for prefix, interval in [("ai-health", "15min"), ("ai-refresh", "6h")]:
            service = (app.HERE / (prefix + ".service")).read_text()
            timer = (app.HERE / (prefix + ".timer")).read_text()
            self.assertIn("OnUnitActiveSec=" + interval, timer)
            self.assertIn("Nice=15", service)
            self.assertIn("IOSchedulingClass=idle", service)
            self.assertIn("TimeoutStartSec=", service)
            self.assertEqual("--health" in service, prefix == "ai-health")


class Migration(Fixture):
    def setUp(self):
        super().setUp()
        self.data = b"MAILTO=local\n0 */5 * * * /bin/bash /root/cleanup.sh --auto >> /var/log/cleanup-stb.log 2>&1\n0 1 * * * /bin/true\n"
        self.current = self.data
        self.states = {name: (False, False) for name in s.TIMERS}
        self.mock(app, "STATE", self.root / "backups")
        self.mock(app, "trusted")
        self.yes = self.mock(app.credentials, "yes", return_value=True)
        self.cron = self.mock(r, "legacy_cron", return_value=[s.ROOT_CRON])
        self.timers = self.mock(r, "legacy_timers", return_value=set())
        self.dup = self.mock(r, "duplicate", return_value=False)
        self.mock(s, "state", side_effect=lambda app, name: self.states[name])
        self.table = self.mock(s, "crontab", side_effect=self.crontab)
        self.actions = self.mock(s, "ctl", side_effect=self.change)

    def crontab(self, data=None):
        if data is not None:
            self.current = data
        return self.current

    def change(self, op, *args):
        name = args[-1]
        running, enabled = self.states[name]
        if op in ("enable", "disable"):
            enabled = op == "enable"
        if "--now" in args:
            running = enabled
        if op in ("start", "stop"):
            running = op == "start"
        self.states[name] = (running, enabled)

    def test_automatic_only_without_duplicate_schedule(self):
        with self.assertRaises(ValueError):
            s.activate(app, migrate=False)
        self.actions.assert_not_called()
        self.cron.return_value = []
        s.activate(app, migrate=False)
        self.yes.assert_not_called()
        self.assertTrue(all(v == (True, True) for v in self.states.values()))

    def test_snapshot_reused_only_until_write(self):
        self.cron.return_value = []
        s.activate(app, migrate=False)
        self.timers.assert_called_once()
        self.dup.assert_called_once()
        self.actions.reset_mock()
        self.timers.return_value = {"custom-clean-stb.timer"}
        with self.assertRaisesRegex(ValueError, "Jadwal kustom"):
            s.activate(app, migrate=False)
        self.actions.assert_not_called()

    def test_inventory_failure_before_or_after_activation(self):
        self.cron.return_value = []
        initial = dict(self.states)
        self.timers.side_effect = r.ScheduleUnavailable("timer awal")
        with self.assertRaisesRegex(ValueError, "timer awal"):
            s.activate(app, migrate=False)
        self.actions.assert_not_called()
        self.timers.side_effect = None
        self.dup.side_effect = r.ScheduleUnavailable("timer akhir")
        with self.assertRaisesRegex(ValueError, "timer akhir"):
            s.activate(app, migrate=False)
        self.assertEqual(self.states, initial)
        self.assertTrue(self.actions.called)

    def test_decline(self):
        self.yes.return_value = False
        s.activate(app)
        self.actions.assert_not_called()
        self.assertEqual(self.data, self.current)

    def test_unknown_schedule(self):
        self.cron.return_value = [Path("/etc/cron.d/custom")]
        with self.assertRaises(ValueError):
            s.activate(app)
        self.table.assert_not_called()
        self.actions.assert_not_called()

    def test_migrate_and_repeat(self):
        s.activate(app)
        self.assertEqual(self.current.replace(b"# ALL-AI nonaktif: ", b""), self.data)
        self.assertNotEqual(self.current, self.data)
        backup = next(app.STATE.glob("schedule-*/root.crontab"))
        self.assertEqual(backup.read_bytes(), self.data)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertTrue(all(v == (True, True) for v in self.states.values()))
        self.cron.return_value = []
        self.actions.reset_mock()
        s.activate(app)
        self.actions.assert_not_called()

    def test_concurrent_edit(self):
        self.table.side_effect = [self.data, self.data + b"# newer\n"]
        with self.assertRaises(ValueError):
            s.activate(app)
        self.actions.assert_not_called()

    def test_rollback_cron_and_timers(self):
        self.states["clean-stb.timer"] = (True, True)
        self.timers.return_value = {"clean-stb.timer"}
        self.dup.side_effect = [False, True]
        initial = dict(self.states)
        with self.assertRaises(ValueError):
            s.activate(app)
        self.assertEqual(self.current, self.data)
        self.assertEqual(self.states, initial)

    def test_timer_failure(self):
        def fail(op, *args):
            if op == "enable" and args[-1] == "ai-refresh.timer":
                raise sp.TimeoutExpired("enable", 30)
            self.change(op, *args)

        self.actions.side_effect = fail
        with self.assertRaises(sp.TimeoutExpired):
            s.activate(app)
        self.assertEqual(self.current, self.data)
        self.assertEqual(self.states, {name: (False, False) for name in s.TIMERS})


if __name__ == "__main__":
    unittest.main()
