import argparse
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch, Mock

import installer as app
import monitor
import refresh as r
import emmc_guard


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        recovery = patch.object(r, "RECOVERY", self.dir / "recovery")
        recovery.start()
        self.addCleanup(recovery.stop)
        self.text = (app.HERE / "refresh.conf").read_text()
        self.cfg = r.parse(self.text)
        (self.dir / "index_Packages.lz4").touch()
        index = patch.object(r, "INDEX", self.dir)
        index.start()
        self.addCleanup(index.stop)

    def test_isolated_entrypoint_imports(self):
        # Reproduce systemd/CLI -IB without executing maintenance or setup.
        for name in ("refresh.py", "adguard_clean.py", "actions.py"):
            result = subprocess.run(
                [sys.executable, "-IB", "-c",
                 "import runpy,sys; runpy.run_path(sys.argv[1],run_name='import_probe')",
                 str(app.HERE / name)],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_strict_config(self):
        for bad in ["\nautoclean=yes", "\ncommand=echo", "\ninterval_hours=0"]:
            with self.assertRaises(ValueError):
                r.parse(self.text + bad)
        for invalid in ["recover=mariadb", "recover=ai-monitor;echo", "recover=sshd"]:
            with self.assertRaises(ValueError):
                r.parse(self.text.replace("\nrecover=", "\n" + invalid))
        self.assertFalse(self.cfg["recover"])

    def test_inventory(self):
        output = "Id=nginx.service\nActiveState=active\nLoadState=loaded\nUnitFileState=enabled\n\nId=smbd.service\nLoadState=not-found\n"
        with patch.object(
            r.sp, "run", return_value=argparse.Namespace(stdout=output, returncode=4)
        ) as run:
            self.assertEqual(r.inventory(), {"nginx": ("active", True)})
            self.assertEqual(run.call_count, 1)

    def test_legacy_cron_and_timer(self):
        cron = self.dir / "etc/crontab"
        cron.parent.mkdir()
        cron.write_text("0 */5 * * * /bin/bash /root/cleanup.sh --auto\n")
        self.assertTrue(r.duplicate(self.dir))
        cron.write_text("# /root/cleanup.sh\n")
        with patch.object(r, "cmd", return_value="ai-refresh.timer") as cmd:
            self.assertFalse(r.duplicate(self.dir))
            cmd.return_value = "clean-stb.timer loaded active waiting"
            self.assertTrue(r.duplicate(self.dir))

    def test_mount_guards(self):
        path = self.dir / "cache"
        path.mkdir()
        link = self.dir / "link"
        link.symlink_to(path)
        self.assertFalse(r.local_path(link, set(), True))
        for point in [path, path.parent, path / "nested"]:
            self.assertFalse(r.local_path(path, {point}, True))
        self.assertTrue(r.local_path(path, {Path("/")}, True))

    def test_thresholds(self):
        with patch.object(r, "CACHE", self.dir), patch.object(r, "cmd") as cmd:
            r.clean(self.cfg, 2048, set(), False, [])
            r.clean(self.cfg, 1, set(), False, [])
            r.clean(self.cfg, 1, {self.dir}, False, [])
            cmd.assert_not_called()

    def test_apt_simulation_and_repeat(self):
        with patch.object(emmc_guard, "safe_tree", return_value=True), patch.object(r, "CACHE", self.dir), patch.object(
            r, "mounts", return_value=set()
        ), patch.object(r, "cache_large", return_value=True), patch.object(
            r, "cmd"
        ) as cmd:
            cmd.side_effect = ["Auto='7'"]
            r.clean(self.cfg, 1, set(), False, [])
            self.assertEqual(cmd.call_count, 1)
            cmd.reset_mock()
            cmd.side_effect = ["", "Del package"]
            r.clean(self.cfg, 1, set(), True, [])
            self.assertIn("-s", cmd.call_args.args)
            cmd.reset_mock()
            cmd.side_effect = ["", "Del package", "ok", "", ""]
            r.clean(self.cfg, 1, set(), False, [])
            r.clean(self.cfg, 1, set(), False, [])
            writes = [
                c
                for c in cmd.call_args_list
                if c.args[0] == "apt-get" and "-s" not in c.args
            ]
            self.assertEqual(len(writes), 1)
            self.assertEqual(writes[0].args[-1], "autoclean")

    def test_recover_opt_in(self):
        units = {
            "ai-monitor": ("failed", True),
            "nginx": ("inactive", True),
            "unbound": ("failed", False),
            "nmbd": ("active", True),
        }
        with patch.object(r, "cmd") as cmd:
            r.check_services(self.cfg, units, False, False, [], [])
            self.cfg["recover"] = {"ai-monitor", "nginx", "unbound"}
            r.check_services(self.cfg, units, False, True, [], [])
            r.check_services(self.cfg, units, True, False, [], [])
            cmd.assert_not_called()
            cmd.side_effect = [
                "ActiveState=failed\nUnitFileState=enabled",
                "",
                "active",
            ]
            r.check_services(self.cfg, units, False, False, [], [])
            self.assertEqual(
                cmd.call_args_list[1].args, ("systemctl", "start", "ai-monitor")
            )

    def test_adguard_lan_listener(self):
        with patch.object(r, "cmd", side_effect=[
            'UNCONN 0 0 127.0.0.53%lo:53 *:* users:(("systemd-resolve",pid=1,fd=3))\n'
            'UNCONN 0 0 192.168.18.20:53 *:* users:(("AdGuardHome",pid=2,fd=4))',
            "192.0.2.1",
        ]) as cmd:
            notes, alerts = [], []
            r.check_services(self.cfg, {"AdGuardHome": ("active", True)},
                             False, False, notes, alerts)
            self.assertFalse(alerts)
            self.assertIn("Respons OK AdGuardHome", notes)
            self.assertIn("@192.168.18.20", cmd.call_args.args)

    def test_external_and_cctv_cleanup_denied(self):
        for target in ("/mnt/External", "/mnt/External/Shinobi/videos",
                       "/home/Shinobi/videos", "/media/USB", "/var/lib/mysql"):
            self.assertFalse(emmc_guard.safe(Path(target), tree=True))
        with patch.object(emmc_guard, "emmc_device", side_effect=ValueError):
            self.assertFalse(emmc_guard.safe(Path("/var/cache/apt/archives"), tree=True))

    def test_nested_mount_and_symlink_denied(self):
        path = self.dir / "cache"
        path.mkdir()
        link = self.dir / "link"
        link.symlink_to(path)
        with patch.object(emmc_guard, "emmc_device", return_value=path.stat().st_dev), patch.object(
            emmc_guard, "mountpoints", return_value={Path("/"), path / "nested"}
        ):
            self.assertFalse(emmc_guard.safe(path, tree=True))
            self.assertFalse(emmc_guard.safe(link, tree=True))

    def test_non_emmc_skips_real_cleanup(self):
        import storage_policy
        with patch.object(emmc_guard, "safe_tree", return_value=False), patch.object(
            storage_policy.sp, "run"
        ) as run, patch.object(storage_policy.shutil, "rmtree") as remove, patch.object(
            storage_policy, "node_build_running", return_value=False
        ), patch.object(storage_policy, "NODE_CACHES", (self.dir,)):
            self.assertIn("dilewati", storage_policy.finish_apt())
            self.assertIn("dilewati", storage_policy.clean_node_cache())
            run.assert_not_called()
            remove.assert_not_called()

    def test_full_dry_run_never_cleans(self):
        import storage_policy as policy
        notes, alerts = [], []
        with patch.object(policy, "finish_apt") as apt, patch.object(
            policy, "clean_node_cache"
        ) as node:
            policy.full_cleanup(True, notes, alerts)
            apt.assert_not_called()
            node.assert_not_called()
        self.assertTrue(notes)
        self.assertFalse(alerts)

    def test_full_calendar(self):
        timer = Path(r.__file__).with_name("ai-full-clean.timer").read_text()
        self.assertIn("OnCalendar=*-*-* 02:31:00 Asia/Jakarta", timer)
        self.assertIn("Persistent=false", timer)

    def test_dns_failure_read_only(self):
        self.cfg["recover"] = {"unbound"}
        alerts = []
        with patch.object(
            r, "cmd", side_effect=["UNCONN 0 0 127.0.0.1:5335 *:*", ""]
        ) as cmd:
            r.check_services(
                self.cfg, {"unbound": ("active", True)}, False, False, [], alerts
            )
            self.assertTrue(alerts)
            self.assertEqual([c.args[0] for c in cmd.call_args_list], ["ss", "dig"])

    def test_legacy_blocks_cleanup(self):
        with patch.object(
            r, "inventory", return_value={"ai-aria2": ("active", True)}
        ), patch.object(r, "mounts", return_value=set()), patch.object(
            r, "duplicate", return_value=True
        ), patch.object(
            r, "clean"
        ) as clean:
            notes, alerts = r.inspect(self.cfg, False)
            clean.assert_not_called()
            self.assertIn("Mount unduhan tidak terdeteksi", alerts)
            self.assertIn("Jadwal REFRESH lain terdeteksi, hanya pantau", alerts)

    def test_notifications(self):
        path = self.dir / "report"
        with patch.object(r, "STATUS", path), patch.object(
            Path, "stat", autospec=True
        ) as fake:
            fake.return_value = Mock(st_uid=0, st_mode=0o100644)
            r.publish(self.cfg, ["test"])
            self.assertEqual(monitor.refresh_alerts(path), ())
            self.cfg["telegram"] = True
            r.publish(self.cfg, ["test"])
            self.assertEqual(monitor.refresh_alerts(path), ("test",))

    def test_timer_gate(self):
        self.assertTrue(r.due({}, 0, 6))
        self.assertFalse(r.due({"when": 600}, 3600, 6))
        self.assertTrue(r.due({"when": 600}, 22200, 6))
        self.assertTrue(r.due({"when": 600}, 0, 6))

    def test_missing_package_lists(self):
        with patch.object(r, "INDEX", self.dir / "absent"), patch.object(
            r, "CACHE", self.dir
        ), patch.object(r, "cache_large", return_value=True), patch.object(
            r, "cmd"
        ) as cmd:
            r.clean(self.cfg, 1, set(), False, [])
            cmd.assert_not_called()

    def test_cli_dry_run(self):
        with patch.object(
            app.sys, "argv", ["ALL-AI", "--dry-run", "refresh"]
        ), patch.object(app, "capture", return_value="arm64"), patch.object(
            app, "version", return_value="24.2"
        ), patch.object(
            app.os, "uname", return_value=argparse.Namespace(machine="aarch64")
        ), patch.object(
            Path, "is_dir", return_value=True
        ), patch.object(
            r, "config", return_value=self.cfg
        ), patch.object(
            r, "inspect", return_value=(["OK"], [])
        ) as check, patch.object(
            app, "apt"
        ) as apt, patch.object(
            r, "low_priority"
        ):
            app.main()
            check.assert_called_once_with(self.cfg, True)
            apt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
