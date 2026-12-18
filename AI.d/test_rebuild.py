"""Offline checks for the reconstruction. No privileged operations or physical disks."""
from contextlib import nullcontext
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import adguard_clean
import cctv
import deploy
import emmc_guard as guard
import installer
import refresh
import storage_policy as policy


class Rebuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_mountinfo_rejects_malformed(self):
        for raw in ("a b c d /", "1 1 0:1 / / rw - tmpfs a rw\nbad", "1 1 0:1 / /tmp rw - tmpfs x rw"):
            with self.assertRaises(ValueError):
                guard.mountpoints(Mock(read_text=Mock(return_value=raw)))

    def test_mountinfo_space(self):
        data = "1 0 0:1 / / rw - ext4 a rw\n2 1 0:1 / /root/a\\040b rw - ext4 a rw"
        self.assertIn(Path("/root/a b"), guard.mountpoints(Mock(read_text=Mock(return_value=data))))

    def test_mode_only_and_rollback(self):
        path = self.root / "private"
        path.write_bytes(b"original")
        path.chmod(0o644)
        with patch.object(installer, "trusted"), patch.object(installer, "STATE", self.root / "backup"):
            plan = installer.Plan()
            plan.add(path, b"original", 0o600)
            tx = plan.commit()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            installer.rollback(tx)
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_manual_edit_before_rollback(self):
        path = self.root / "config"
        path.write_bytes(b"old")
        with patch.object(installer, "trusted"), patch.object(installer, "STATE", self.root / "backup"):
            plan = installer.Plan()
            plan.add(path, b"new", 0o600, replace=True)
            tx = plan.commit()
            path.chmod(0o640)
            with self.assertRaises(ValueError):
                installer.rollback(tx)
            self.assertEqual(path.read_bytes(), b"new")

    def test_schedule_denial_covers_both_paths(self):
        after = Mock()
        with patch.object(refresh, "exclusive", return_value=nullcontext()), patch.object(
            refresh, "low_priority"
        ), patch.object(refresh, "config", return_value={}), patch.object(
            refresh, "inspect", return_value=([], ["hanya pantau"], True)
        ), patch.object(policy, "full_cleanup") as full:
            self.assertIn("hanya pantau", refresh.manual(full=True, after=after))
            after.assert_not_called()
            full.assert_not_called()

    def test_schedule_cron(self):
        path = self.root / "etc/crontab"
        path.parent.mkdir()
        for script in ("refresh.sh", "REFRESH.py", "cleanup-stb", "ai-full-clean"):
            path.write_text("* * * * * root /root/" + script + " --auto")
            self.assertEqual(list(refresh.legacy_cron(self.root)), [path])

    def test_own_timer_is_not_duplicate(self):
        with patch.object(refresh, "cmd", return_value="ai-full-clean.timer enabled"):
            self.assertFalse(refresh.legacy_timers())

    def test_full_scope(self):
        with patch.object(policy, "finish_apt", return_value="ok") as apt, patch.object(
            policy, "clean_node_cache"
        ) as node:
            policy.full_cleanup(False, [], [])
            apt.assert_called_once_with()
            node.assert_not_called()

    def test_empty_index_is_not_ready(self):
        (self.root / "repo_Packages.lz4").touch()
        with patch.object(policy, "LISTS", self.root), patch.object(guard, "safe", return_value=True):
            self.assertFalse(policy.package_index())

    def test_changed_index(self):
        with patch.object(policy, "package_index", side_effect=[("a",), ()]), patch.object(
            guard, "safe", return_value=True
        ), patch.object(refresh, "cache_large", return_value=True), patch.object(
            refresh, "cmd", side_effect=["", "Del demo 1.0 [1 MB]"]
        ), patch.object(policy, "clean_archives") as remove:
            refresh.clean(dict(autoclean=True, min_free_mib=500, min_cache_mib=1), 1, set(), False, [])
            remove.assert_not_called()

    def test_archive_allowlist(self):
        keep = ["recording.mp4", "lock", "untouched.deb", "name_2_arm64.deb"]
        target = "name_1_arm64.deb"
        for name in keep + [target]:
            (self.root / name).touch()
        fd = os.open(self.root, os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        with patch.object(guard, "pinned", return_value=nullcontext((fd, 1, 2))), patch.object(
            policy, "apt_lock", return_value=nullcontext()
        ), patch.object(policy, "package_index", return_value=("ok",)), patch.object(
            guard, "remove_entry"
        ) as remove:
            policy.clean_archives({("name", "1")}, ("ok",))
            remove.assert_called_once_with(fd, target, 1, 2)

    def test_mount_changed_no_unlink(self):
        path = self.root / "file"
        path.touch()
        fd = os.open(self.root, os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        with patch.object(guard, "mount_id", return_value=55):
            with self.assertRaises(PermissionError):
                guard.remove_entry(fd, path.name, path.stat().st_dev, 54)
        self.assertTrue(path.is_file())

    def test_unsafe_names(self):
        for name in ("", "..", "/mnt", "../outside"):
            with self.assertRaises(ValueError):
                guard.remove_entry(-1, name, 0, 0)

    def test_extra_camera_storage(self):
        (self.root / "conf.json").write_text('{"addStorage":[{"path":"/custom"}]}')
        with patch.object(cctv, "HOME", self.root), patch.object(cctv, "TARGET", self.root / "videos"):
            with self.assertRaisesRegex(ValueError, "addStorage"):
                cctv.validate_config()

    def test_restore_previously_enabled_bot(self):
        app = Mock()
        app.need = installer.need
        app.capture.side_effect = ["inactive", "disabled", "inactive", "enabled"]
        with patch.object(deploy, "ensure", side_effect=ValueError), self.assertRaises(ValueError):
            deploy.switch_bot(app, True)
        app.run.assert_any_call("systemctl", "enable", "ai-monitor.service")

    def test_enable_active_disabled_service(self):
        app = Mock()
        app.capture.side_effect = ["active", "disabled", "active"]
        deploy.ensure(app, "smbd")
        app.run.assert_called_once_with("systemctl", "enable", "smbd")

    def test_changed_endpoint_stops_credential_forwarding(self):
        with patch.object(adguard_clean, "CONFIG", Mock()), patch.object(
            adguard_clean, "read_private", return_value=b'{"user":"dummy","password":"dummy"}'
        ), patch.object(adguard_clean, "endpoint", side_effect=[1, 2, 2, 2]), patch.object(
            adguard_clean, "api", return_value=200
        ) as api:
            adguard_clean.clean()
            self.assertEqual(api.call_count, 1)

    def test_exclusion_when_schedule_unreadable(self):
        with patch.object(refresh, "inventory", return_value={}), patch.object(
            refresh, "mounts", return_value=set()
        ), patch.object(refresh, "duplicate", side_effect=PermissionError), patch.object(
            refresh.telemetry, "sample", return_value=1
        ), patch.object(refresh, "check_services"), patch.object(refresh, "clean") as clean:
            _, alerts, blocked = refresh.inspect({}, False)
            self.assertTrue(blocked)
            self.assertIn("hanya pantau", alerts[0])
            clean.assert_not_called()

    def test_no_change_to_existing_filters(self):
        config = "dns:\n  upstream_dns: [127.0.0.1:5335]\nfilters: []\nfiltering: {filtering_enabled: false}\n"
        import yaml
        cfg = yaml.safe_load(installer.dns_config(config, False))
        self.assertFalse(cfg["filtering"]["filtering_enabled"])
        self.assertEqual(cfg["filters"], [])

    def test_alias_not_deleted(self):
        original = self.root / "original"
        original.write_bytes(b"preserve")
        os.link(original, self.root / "alias")
        fd = os.open(self.root, os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        with patch.object(guard, "check_fd"), self.assertRaises(PermissionError):
            guard.remove_entry(fd, "alias", original.stat().st_dev, guard.mount_id(fd))
        self.assertEqual(original.stat().st_nlink, 2)
