"""Offline tests with generated ephemeral data and isolated files."""

import argparse
import contextlib
import io
import os
from pathlib import Path
import secrets
import stat
import tempfile
import unittest
from unittest.mock import patch
import installer as i
import credentials as c


class Credentials(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        d = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = d / "local"
        self.state = d / "transactions"
        for module, key, value in [
            (c, "ROOT", self.root),
            (i, "STATE", self.state),
            (i, "AGH", d / "AdGuardHome.yaml"),
        ]:
            stack.enter_context(patch.object(module, key, value))
        stack.enter_context(patch.object(i, "trusted"))
        self.capture = stack.enter_context(
            patch.object(i, "capture", return_value="inactive")
        )
        self.run = stack.enter_context(patch.object(i, "run"))
        self.out = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def edit(self, n, values=(), answers=(), dry=False):
        with patch.object(c, "hidden", side_effect=values), patch(
            "builtins.input", side_effect=answers
        ):
            c.edit(i, n, dry)

    def test_telegram_rotate_and_rollback(self):
        token = str(secrets.randbelow(10**9)) + ":" + secrets.token_urlsafe(32)
        owner = str(1 + secrets.randbelow(10**9))
        self.edit("1", [token, owner], ["y"])
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
        for file in self.root.iterdir():
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        original = set(self.state.iterdir())
        self.edit("1", ["", ""])
        self.assertEqual(set(self.state.iterdir()), original)
        self.edit("1", ["", owner + "1"], ["y"])
        self.assertEqual((self.root / "token").read_text().strip(), token)
        self.assertEqual((self.root / "owner").read_text().strip(), owner + "1")
        [tx] = set(self.state.iterdir()) - original
        i.rollback(tx)
        self.assertEqual((self.root / "owner").read_text().strip(), owner)
        self.assertNotIn(token, self.out.getvalue())
        self.assertNotIn(owner, self.out.getvalue())

    def test_cancel_dry_invalid(self):
        self.edit("2", answers=["y", "n"])
        self.edit("2", answers=["y"], dry=True)
        with self.assertRaises(ValueError):
            self.edit("1", ["invalid"])
        with self.assertRaises(ValueError):
            self.edit("2", ["a" * 32 + "\ndir=/"], ["n"])
        self.assertFalse(self.root.exists())
        self.assertFalse(self.state.exists())
        self.run.assert_not_called()

    def test_aria_active_only(self):
        self.capture.return_value = "active"
        self.edit("2", answers=["y", "y", "y"])
        self.assertRegex(
            (self.root / "aria.conf").read_text(), r"^rpc-secret=[a-f0-9]{64}\n$"
        )
        self.run.assert_called_once_with("systemctl", "try-restart", "ai-aria2")

    def test_unsafe_files(self):
        self.root.mkdir(mode=0o700)
        p = self.root / "token"
        p.symlink_to(self.root / "absent")
        with self.assertRaises(ValueError):
            c.private(i, "token")
        p.unlink()
        p.touch()
        p.chmod(0o644)
        with self.assertRaises(ValueError):
            c.private(i, "token")

    def test_cloudflared(self):
        value = secrets.token_urlsafe(64)
        self.capture.return_value = "loaded"
        with self.assertRaises(ValueError):
            self.edit("3", [value], ["y"])
        self.capture.return_value = "not-found"
        self.edit("3", [value], ["y"])
        self.capture.side_effect = ["not-found", "--token-file"]
        plan = i.Plan()
        with patch.object(i, "SYSTEM", str(self.root) + "/"):
            i.modules(
                plan, argparse.Namespace(bind="127.0.0.1"), {"cloudflared"}, set()
            )
        data = plan.files[self.root / "ai-cloudflared.service"][1].decode()
        self.assertNotIn(value, data + self.out.getvalue())
        self.assertIn("--token-file ${CREDENTIALS_DIRECTORY}/tunnel", data)

    def test_profile(self):
        self.capture.return_value = "[]"
        with patch.object(i, "account", return_value="user"):
            self.edit("4", answers=["user", "192.168.1.3", "y"])
        args = argparse.Namespace(user=None, bind=None, jetdirect=False)
        c.defaults(i, args, {"nginx", "samba"})
        self.assertEqual((args.user, args.bind), ("user", "192.168.1.3"))
        args.bind = "127.0.0.1"
        c.defaults(i, args, {"nginx"})
        self.assertEqual(args.bind, "127.0.0.1")

    def test_native_actions(self):
        with patch.object(i, "account"):
            self.edit("5", answers=["user"], dry=True)
            self.edit("7", dry=True)
            self.edit("8")
            self.run.assert_not_called()
            with patch.object(c.sp, "run") as run:
                secret = secrets.token_hex(5)
                self.edit("5", [secret], ["user", "y"])
                run.assert_called_once_with(["smbpasswd", "-s", "-a", "user"],
                    input=(secret + "\n") * 2, text=True, check=True, timeout=30)
        self.assertFalse(self.root.exists())

    def initial_admin(self, entries):
        args = argparse.Namespace(user=None, saved_user=None, blocked={}, secrets={})
        with patch.object(c.resource, "setrlimit"), patch.object(
            c.sys.stdin, "isatty", return_value=True
        ), patch.object(c.sys.stdout, "isatty", return_value=True), patch(
            "builtins.input", return_value="admin"
        ), patch.object(
            c.getpass, "getpass", side_effect=entries
        ) as read:
            c.collect(i, args, ["adguard"])
            self.assertEqual(read.call_count, len(entries))
        self.run.assert_not_called()
        return args

    def test_adguard_retry_before_install(self):
        short = secrets.token_hex(1)
        long = "é" * 7
        valid = secrets.token_hex(6)
        args = self.initial_admin([short, long, valid, short, valid, valid])
        self.assertEqual(args.secrets["adguard"], ("dadi", valid))
        self.assertFalse(args.blocked)
        output = self.out.getvalue()
        self.assertEqual(output.count("3–12 byte"), 2)
        self.assertIn("Input berbeda", output)
        for value in (valid, short, long):
            self.assertNotIn(value, output)

    def test_adguard_skip_and_utf8_limit(self):
        args = self.initial_admin([""])
        self.assertEqual(set(args.blocked), {"adguard"})
        self.assertFalse(args.secrets)
        self.assertIn("AdGuard ditunda", self.out.getvalue())
        boundary = "é" * 6
        args = self.initial_admin([boundary, boundary])
        self.assertEqual(args.secrets["adguard"], ("dadi", boundary))

    def test_adguard(self):
        import bcrypt, yaml

        i.AGH.write_text(
            "# keep\nusers:\n  - name: admin\n    password: old\n  - name: other\n    password: same\ndhcp:\n  enabled: true\n"
        )
        i.AGH.chmod(0o600)
        password = secrets.token_hex(6)
        self.edit("6", [password], ["admin", "y"])
        raw = i.AGH.read_text()
        self.assertNotIn(password, raw + self.out.getvalue())
        self.assertTrue(raw.startswith("# keep"))
        cfg = yaml.safe_load(raw)
        self.assertTrue(
            bcrypt.checkpw(password.encode(), cfg["users"][0]["password"].encode())
        )
        self.assertEqual(cfg["users"][1]["password"], "same")
        self.assertTrue(cfg["dhcp"]["enabled"])
        self.capture.return_value = "active"
        with self.assertRaises(ValueError):
            self.edit("6")

    def test_mismatch(self):
        with patch.object(c.getpass, "getpass", side_effect=["a", "b"]):
            with self.assertRaises(ValueError):
                c.hidden("test")


if __name__ == "__main__":
    unittest.main()
