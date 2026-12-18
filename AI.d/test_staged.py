"""Offline checks for Debian policy scope, cleanup, progress and staging."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import installer as app
import staged


class Guard(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.file = Path(work.name) / "policy-rc.d"
        swap = patch.object(staged, "POLICY", self.file)
        swap.start()
        self.addCleanup(swap.stop)
        self.fake = Mock()
        self.fake.capture.return_value = "not-found"

    def test_policy(self):
        def run(*args, env=None):
            return subprocess.run([str(self.file), *args], env=env).returncode
        with staged.hold(self.fake, "samba"):
            self.assertEqual(run("smbd.service", "start"), 101)
            self.assertEqual(run("--quiet", "smbd", "restart"), 101)
            self.assertEqual(run("smbd", "stop"), 0)
            self.assertEqual(run("ssh", "start"), 0)
            self.assertEqual(run("smbd", "start", env={}), 0)
        self.assertFalse(self.file.exists())

    def test_existing_policy(self):
        self.file.write_text("site policy")
        with staged.hold(self.fake, "printer"):
            self.assertEqual(self.file.read_text(), "site policy")
        self.assertEqual(self.file.read_text(), "site policy")

    def test_existing_services(self):
        self.fake.capture.return_value = "loaded"
        with staged.hold(self.fake, "unbound"):
            self.assertFalse(self.file.exists())

    def test_interrupt(self):
        previous = os.environ.get(staged.KEY)
        with self.assertRaises(KeyboardInterrupt):
            with staged.hold(self.fake, "tailscale"):
                self.assertTrue(self.file.exists())
                raise KeyboardInterrupt()
        self.assertFalse(self.file.exists())
        self.assertEqual(os.environ.get(staged.KEY), previous)

    def test_policy_replaced_during_install(self):
        with staged.hold(self.fake, "unbound"):
            self.file.unlink()
            self.file.write_text("admin")
        self.assertEqual(self.file.read_text(), "admin")

    def test_progress_no_command_or_secret(self):
        with patch.object(app, "STATE", self.file.parent), patch.object(app, "trusted"):
            app.save_progress(["drive", "telegram", "printer"],
                              {"drive": "siap", "telegram": "gagal: secret"})
            path = app.STATE / "install-progress.json"
            self.assertEqual(json.loads(path.read_text()),
                             dict(drive="siap", telegram="gagal", printer="menunggu"))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_final_service_failure_is_isolated(self):
        results = dict(samba="selesai", unbound="selesai", printer="ditunda: RAM")
        with patch.object(app.deploy, "active", side_effect=lambda _, unit: unit != "smbd"), \
                patch.object(app.deploy, "verify_unbound") as dns:
            app.verify_profile(results)
        dns.assert_called_once()
        self.assertIn("smbd", results["samba"])
        self.assertEqual(results["unbound"], "selesai")
        self.assertEqual(results["printer"], "ditunda: RAM")
