"""Offline integration contracts for guided deployment and the owner bot."""

import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock, call

import installer as app
import deploy as d
import actions
import monitor as bot


def options(**kw):
    return argparse.Namespace(
        **{
            "modules": [],
            "user": "alice",
            "uuid": None,
            "bind": "127.0.0.1",
            "sshfs": None,
            "dry_run": False,
            **kw,
        }
    )


class Guided(unittest.TestCase):
    def test_cli_routes_install_once(self):
        with patch.object(
            app.sys, "argv", ["ALL-AI", "--install", "telegram"]
        ), patch.object(app.os, "geteuid", return_value=0), patch.object(
            app.os, "open", return_value=50
        ), patch.object(
            app.fcntl, "flock"
        ), patch.object(
            d, "install"
        ) as run:
            app.main()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[1].modules, ["telegram"])

    def test_dependencies(self):
        self.assertEqual(d.select(["telegram", "telegram"]), ["refresh", "telegram"])
        self.assertEqual(d.select(["downloader"]), ["downloader", "ariang"])
        self.assertEqual(d.select(["adguard"]), ["unbound", "adguard"])
        self.assertEqual(set(d.select([])), set(app.PACKAGES))
        with self.assertRaises(ValueError):
            d.select(["OTHER"])

    def test_guided_order_no_duplicate_nginx(self):
        fake = Mock()
        fake.version.return_value = "24.11"
        fake.capture.return_value = "arm64"
        fake.VENDORS = {}
        fake.packages = app.packages
        fake.credentials.profile.return_value = {}
        fake.need = app.need
        with patch.object(
            d.os, "uname", return_value=argparse.Namespace(machine="aarch64")
        ), patch.object(Path, "is_dir", return_value=True), patch.object(
            d.sys.stdin, "isatty", return_value=True
        ), patch.object(
            d, "stage", return_value=True
        ) as stage, patch.object(
            d, "ensure"
        ) as ensure:
            d.install(fake, options())
            self.assertEqual([x.args[2] for x in stage.call_args_list], d.ORDER)
            ensure.assert_called_once_with(fake, "nginx", True, reload=True)

    def test_declined_switch_no_side_effect(self):
        fake = Mock()
        fake.capture.side_effect = ["active", "enabled", "inactive"]
        fake.credentials.yes.return_value = False
        with self.assertRaises(d.Pending):
            d.switch_bot(fake, True)
        fake.run.assert_not_called()

    def test_failed_switch_restores_legacy(self):
        fake = Mock()
        fake.capture.side_effect = ["active", "enabled", "inactive"]
        with patch.object(d, "ensure", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                d.switch_bot(fake, True)
        self.assertEqual(
            fake.run.call_args_list,
            [
                call("systemctl", "disable", "armbianbot.service"),
                call("systemctl", "stop", "armbianbot.service"),
                call("systemctl", "disable", "--now", "ai-monitor.service"),
                call("systemctl", "enable", "armbianbot.service"),
                call("systemctl", "start", "armbianbot.service"),
            ],
        )

    def test_preserve_live_tailscale(self):
        fake = Mock()
        fake.capture.return_value = '{"BackendState":"Running"}'
        with patch.object(d, "ensure"):
            d.stage_tailscale(fake)
        fake.run.assert_not_called()

    def test_idempotent_allowlist(self):
        import yaml

        raw = 'dns:\n  upstream_dns: ["127.0.0.1:5335"]\n  cache_size: 1\nuser_rules:\n  - example.org\n'
        out = app.dns_config(raw, False, True)
        self.assertEqual(out, app.dns_config(out, False, True))
        self.assertEqual(len(yaml.safe_load(out)["user_rules"]), 23)
        self.assertIn("example.org", out)

    def test_no_arbitrary_sshfs(self):
        for remote in [
            "root@server:/files",
            "user@storage:/../home",
            "user@host:/dir,exec",
            "bad",
        ]:
            with self.assertRaises(ValueError):
                d.mount_sshfs(app, options(sshfs=remote), Path("/absent"))

    def test_renderer_only(self):
        source = d.denah(app.HERE.parent / "Denah")
        self.assertNotIn("subprocess.run", source)
        self.assertNotIn("ssh-keygen", source)
        data = {"__name__": "test"}
        exec(compile(source, "denah.py", "exec"), data)
        self.assertEqual(data["parse_koordinat"]("-6.2,106.8"), (-6.2, 106.8))

    def test_telegram_unit_and_menu(self):
        plan = app.Plan()
        with patch.object(app, "trusted"), patch.object(
            app, "current", return_value=None
        ):
            app.modules(plan, options(), {"telegram"}, set())
        units = [
            (p.name, v[1]) for p, v in plan.files.items() if p.suffix == ".service"
        ]
        self.assertEqual(sum(b"monitor.py" in body for _, body in units), 1)
        self.assertIn(
            ("ai-actions.service", (app.HERE / "ai-actions.service").read_bytes()),
            units,
        )
        self.assertNotIn("armbianbot.service", dict(units))

    def test_migrate_known_files_only(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "trusted"):
            path = Path(folder) / "local"
            path.write_bytes(b"user")
            with self.assertRaises(ValueError):
                app.Plan().managed(path, b"changed", prior=[app.digest(b"default")])
            plan = app.Plan()
            plan.managed(path, b"changed", prior=[app.digest(b"user")])
            self.assertEqual(plan.files[path][0], b"user")

    def test_never_replace_audio_server(self):
        with patch.object(
            app, "installed", side_effect=lambda p: p == "pulseaudio"
        ), patch.object(app, "capture", return_value="") as capture:
            app.apt({"moc"}, False, set())
            self.assertNotIn("pipewire-pulse", capture.call_args.args)
            self.assertIn("pulseaudio-module-bluetooth", capture.call_args.args)


class OwnerBot(unittest.TestCase):
    def setUp(self):
        self.bot = bot.Bot(1, Mock())

    def msg(self, text):
        return dict(chat=dict(type="private", id=1), text=text, **{"from": dict(id=1)})

    def test_legacy_aliases(self):
        for cmd, expected in [
            ("Start", "help"),
            ("ArmbianStatus", "status"),
            ("DevicesConnected", "devices"),
            ("CleanCache", "refresh"),
            ("run sudo denah -6,106", "denah"),
            ("Run status", "status"),
            ("run df -h", "tool"),
            ("IPAddress", "ipaddress"),
        ]:
            self.assertEqual(bot.parse("/" + cmd)[0], expected)
        self.assertIn("RAM", self.bot.receive(self.msg("/status")))
        self.assertIn("/run", self.bot.receive(self.msg("/help")))

    def test_no_free_shell(self):
        with patch.object(bot, "request") as task, patch.object(bot, "local") as local:
            for text in [
                "/run bash",
                "/run df -h; ls",
                "/clean all",
                "/run status\nfoo",
                "/run arbitrary",
            ]:
                self.assertFalse(bot.authorized(self.msg(text), 1))
            self.assertIsNone(
                self.bot.receive(self.msg("/status") | {"from": {"id": 2}})
            )
            local.assert_not_called()
            task.assert_not_called()

    def test_confirm_once(self):
        with patch.object(bot, "request", return_value="done") as task:
            for command, action in [
                ("/clean", "refresh"),
                ("/restartservices", "restartservices"),
            ]:
                reply = self.bot.receive(self.msg(command))
                code = reply.split()[-1]
                self.assertEqual(
                    self.bot.receive(self.msg("/konfirmasi " + code)), "done"
                )
                self.bot.receive(self.msg("/konfirmasi " + code))
                task.assert_called_once_with(action)
                task.reset_mock()

    def test_expired(self):
        with patch.object(bot.time, "monotonic", side_effect=[10, 71]), patch.object(
            bot, "request"
        ) as task:
            code = self.bot.receive(self.msg("/refresh")).split()[-1]
            self.bot.receive(self.msg("/konfirmasi " + code))
            task.assert_not_called()

    def test_coordinates(self):
        self.assertEqual(bot.denah_args("-6.2,106.8 2,5 --sumber auto")[-1], "2.5")
        self.assertEqual(bot.denah_args("6°12'30\"S 106°14'01\"E 4")[1], "osm")
        for value in ["1,2 30", "0,230", "0,0; test", "1,1 --sumber xyz"]:
            with self.assertRaises(ValueError):
                bot.denah_args(value)

    def test_action_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "request"
            nonce = "a" * 32
            f.write_text(nonce + " refreshcheck")
            self.assertEqual(actions.take(f, os.getuid()), (nonce, "refreshcheck"))
            self.assertIsNone(actions.take(f, os.getuid() + 1))
            f.write_text(nonce + " invalid")
            self.assertIsNone(actions.take(f, os.getuid()))
            with self.assertRaises(ValueError):
                actions.perform("other")
            f.unlink()
            f.symlink_to("/etc/hosts")
            with self.assertRaises(OSError):
                actions.take(f, os.getuid())

    def test_manual_refresh_uses_same_engine(self):
        with tempfile.TemporaryFile() as lock, patch(
            "builtins.open", return_value=lock
        ), patch.object(actions.refresh, "config", return_value={}), patch.object(
            actions.refresh, "inspect", return_value=(["simulation"], [])
        ) as inspect:
            self.assertIn("simulation", actions.perform("refreshcheck"))
            inspect.assert_called_once_with({}, True)


if __name__ == "__main__":
    unittest.main()
