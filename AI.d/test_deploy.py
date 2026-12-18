"""Offline integration contracts for guided deployment and the owner bot."""

import argparse
import json
import os
import subprocess
import time
import refresh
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

    def test_apt_update_only_for_missing_packages(self):
        with patch.object(app, "installed", return_value=True), patch.object(app, "run") as run:
            self.assertFalse(app.apt_update_if_needed({"telegram", "refresh"}))
            run.assert_not_called()
        with patch.object(app, "installed", return_value=False), patch.object(app, "run") as run:
            self.assertTrue(app.apt_update_if_needed({"telegram"}))
            run.assert_called_once_with("apt-get", "-o", "APT::Update::Error-Mode=any", "update")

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
        fake.drives.active.return_value = (
            argparse.Namespace(uuid="ABCD", fs="ext4"),
            "ext4",
        )
        fake.credentials.collect.side_effect = lambda app, args, names: setattr(
            args, "cameras", True
        )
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
            self.assertEqual([x.args[2] for x in stage.call_args_list],
                             ["base", "drive", "shinobi"] + [n for n in d.ORDER
                             if n not in {"base", "drive", "shinobi"}])
            ensure.assert_called_once_with(fake, "nginx", True, reload=True)

    def test_declined_switch_no_side_effect(self):
        fake = Mock()
        fake.capture.side_effect = ["active", "enabled", "inactive", "disabled"]
        fake.credentials.yes.return_value = False
        with self.assertRaises(d.Pending):
            d.switch_bot(fake, True)
        fake.run.assert_not_called()

    def test_failed_switch_restores_legacy(self):
        fake = Mock()
        fake.capture.side_effect = ["active", "enabled", "inactive", "disabled"]
        with patch.object(d, "ensure", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                d.switch_bot(fake, True)
        self.assertEqual(
            fake.run.call_args_list,
            [
                call("systemctl", "disable", "armbianbot.service"),
                call("systemctl", "stop", "armbianbot.service"),
                call("systemctl", "stop", "ai-monitor.service"),
                call("systemctl", "disable", "ai-monitor.service"),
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
        self.assertEqual(len(yaml.safe_load(out)["user_rules"]), 26)
        self.assertIn("example.org", out)

    def test_combined_adguard_migration(self):
        import yaml
        import adguard_filters as filters

        cfg = {
            "dns": {"upstream_dns": ["127.0.0.1:5335"], "cache_size": 1048576},
            "filters": [
                {"id": 1, "url": filters.SOURCES[0], "enabled": True},
                {"id": 2, "url": "https://example.org/custom.txt", "enabled": True},
            ],
            "user_rules": ["example.org"],
            "dhcp": {"enabled": False},
        }
        raw = yaml.safe_dump(cfg, sort_keys=False)
        out = app.dns_config(raw, False, combined=True)
        parsed = yaml.safe_load(out)
        self.assertEqual(out, app.dns_config(out, False, combined=True))
        self.assertEqual(parsed["dns"], cfg["dns"])
        self.assertEqual(parsed["dhcp"], cfg["dhcp"])
        self.assertEqual([f["url"] for f in parsed["filters"]],
                         ["https://example.org/custom.txt", filters.URL])
        self.assertEqual(len(parsed["user_rules"]), 26)
        self.assertIn("@@||mtalk.google.com^$important", parsed["user_rules"])
        self.assertEqual(parsed["filtering"]["filters_update_interval"], 72)

    def test_moc_audio_group(self):
        fake = Mock()
        fake.account.return_value = "alice"
        fake.capture.return_value = "alice"
        d.grant_audio(fake, "alice")
        fake.run.assert_called_once_with("usermod", "-a", "-G", "audio", "alice")
        fake.run.reset_mock()
        fake.capture.return_value = "alice audio"
        d.grant_audio(fake, "alice")
        fake.run.assert_not_called()

    def test_moc_mixer_configuration(self):
        folder = Path(app.__file__).parent
        self.assertIn("ctl.ai432", (folder / "alsa.conf").read_text())
        wrapper = (folder / "moc432").read_text()
        self.assertIn("-O ALSADevice=ai432", wrapper)
        self.assertIn("-O ALSAMixer1=Master -O ALSAMixer2=Master", wrapper)

    def test_ariang_lan_proxy(self):
        body = app.ariang_body("192.168.18.20", "192.168.18.0/24")
        self.assertIn("listen 192.168.18.20:6880;", body)
        self.assertIn("allow 192.168.18.0/24;", body)
        self.assertIn("deny all;", body)
        self.assertIn("proxy_pass http://127.0.0.1:6800/jsonrpc;", body)
        self.assertNotIn("listen 0.0.0.0", body)
        self.assertNotIn("listen 6800", body)
        with self.assertRaises(ValueError):
            app.ariang_body("192.168.18.20", "0.0.0.0/0")
        with self.assertRaises(ValueError):
            app.ariang_body("192.168.18.20", "192.168.19.0/24")
        self.assertNotIn("allow 192.", app.ariang_body("127.0.0.1"))

    def test_ariang_migrate_known_lan(self):
        old = app.ariang_body("192.168.18.20", "192.168.18.0/24").encode()
        links = [{"addr_info": [{"local": "192.168.1.40", "prefixlen": 24}]}]
        plan = Mock()
        with patch.object(app, "local_address", return_value="192.168.1.40"), \
             patch.object(app, "capture", return_value=json.dumps(links)), \
             patch.object(app, "free_port"), patch.object(app, "current", return_value=old):
            app.ariang_site(plan, "192.168.1.40", Mock())
        self.assertIn(app.digest(old), plan.managed.call_args.kwargs["prior"])
        self.assertIn("listen 192.168.1.40:6880;", plan.managed.call_args.args[1])

    def test_cups_lan_policy_already_active(self):
        fake = Mock()
        fake.capture.return_value = "_remote_admin=1\n_share_printers=1\n_remote_any=0"
        with patch.object(d, "ensure") as ensure:
            d.cups_lan(fake)
        ensure.assert_called_once_with(fake, "cups")
        fake.run.assert_called_once_with("cupsd", "-t")

    def test_cups_admin_group(self):
        fake = Mock()
        fake.account.return_value = "alice"
        fake.capture.return_value = "alice"
        d.grant_lpadmin(fake, "alice")
        fake.run.assert_called_once_with("usermod", "-a", "-G", "lpadmin", "alice")
        fake.run.reset_mock()
        fake.capture.return_value = "alice lpadmin"
        d.grant_lpadmin(fake, "alice")
        fake.run.assert_not_called()

    def test_cups_lan_restore_on_failure(self):
        fake = Mock()
        fake.need = app.need
        fake.atomic.side_effect = app.atomic
        fake.capture.return_value = "_remote_any=1"
        with tempfile.TemporaryDirectory() as folder:
            fake.STATE = Path(folder) / "backups"
            path = Path(folder) / "cupsd.conf"
            path.write_bytes(b"original")
            fake.current.return_value = b"original"
            def command(*args):
                if args[0] == "cupsctl":
                    path.write_bytes(b"changed")
                    raise ValueError("cupsctl failed")
            fake.run.side_effect = command
            with patch.object(d, "ensure"), patch.object(d.os, "listxattr", return_value=[]), \
                 patch.object(Path, "stat", wraps=None, autospec=True) as st:
                def owner(p, *a, **kw):
                    info = os.stat(p, *a, **kw)
                    if p == path:
                        return Mock(st_uid=0, st_gid=info.st_gid, st_mode=info.st_mode)
                    return info
                st.side_effect = owner
                with patch.object(d.os, "getuid", return_value=0):
                    with self.assertRaises(ValueError):
                        d.cups_lan(fake, path)
            self.assertEqual(path.read_bytes(), b"original")

    def test_telegram_nss_dependency(self):
        self.assertIn("libnss-systemd", app.packages({"telegram"}))

    def test_telegram_identity_missing(self):
        fake = Mock()
        fake.need = app.need
        for entry in ("", "ai-monitor:x:0:0:Dynamic User:/:/usr/sbin/nologin"):
            fake.capture.return_value = entry
            with self.assertRaises(ValueError):
                d.verify_bot_identity(fake)

    def test_no_arbitrary_sshfs(self):
        for remote in [
            "root@server:/files",
            "user@storage:/../home",
            "user@host:/dir,exec",
            "bad",
        ]:
            with self.assertRaises(ValueError):
                d.mount_sshfs(app, options(sshfs=remote), Path("/absent"))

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

    def test_upgrade_retirement_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            app, "trusted"
        ), patch.object(app, "STATE", Path(folder) / "tx"):
            path = Path(folder) / "preview.py"
            path.write_bytes(b"release")
            prior = (app.digest(b"release"),)
            plan = app.Plan()
            plan.managed(path, None, prior=prior)
            with patch.object(plan, "validate", side_effect=ValueError):
                with self.assertRaises(ValueError):
                    plan.commit()
            self.assertEqual(path.read_bytes(), b"release")
            path.write_bytes(b"personal")
            with self.assertRaises(ValueError):
                app.Plan().managed(path, None, prior=prior)
            self.assertEqual(path.read_bytes(), b"personal")

    def test_refresh_on_path(self):
        plan = app.Plan()
        with patch.object(app, "trusted"), patch.object(
            app, "current", return_value=None
        ):
            app.refresh_files(plan)
        _, body, mode = plan.files[Path("/usr/local/bin/refresh")]
        self.assertEqual(mode, 0o755)
        self.assertIn(b"/usr/local/share/all-ai/refresh.py --manual", body)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "refresh"
            path.write_bytes(body)
            path.chmod(mode)

            def run(*args):
                return subprocess.run(
                    ["refresh", *args],
                    cwd="/",
                    env={"PATH": folder + ":/usr/bin:/bin"},
                    text=True,
                    capture_output=True,
                )

            self.assertIn("--dry-run", run("--help").stdout)
            self.assertEqual(run("--force").returncode, 2)
            self.assertEqual(run("--dry-run", "extra").returncode, 2)
            # Intercept exec in a shell fixture so neither sudo nor cleanup runs.
            for flags in ([], ["--dry-run"]):
                result = subprocess.check_output(
                    [
                        "/bin/bash",
                        "-c",
                        'exec() { echo "$@"; exit 0; }; source "$0" "$@"',
                        str(path),
                        *flags,
                    ],
                    cwd="/",
                    text=True,
                )
                expected = (
                    ["/usr/bin/sudo", "--", "/usr/local/bin/refresh"]
                    if os.geteuid()
                    else [
                        "/usr/bin/python3",
                        "-IB",
                        "/usr/local/share/all-ai/refresh.py",
                        "--manual",
                    ]
                )
                self.assertEqual(result.split(), expected + flags)

    def test_telegram_without_curl(self):
        fake = Mock()
        fake.version.return_value = "24.11"
        fake.capture.return_value = "arm64"
        fake.VENDORS = app.VENDORS
        fake.packages = app.packages
        fake.credentials.profile.return_value = {}
        fake.drives.active.return_value = (
            argparse.Namespace(uuid="ABCD", fs="ext4"),
            "ext4",
        )
        fake.credentials.collect.side_effect = lambda app, args, names: setattr(
            args, "cameras", True
        )
        fake.need = app.need
        with patch.object(
            d.os, "uname", return_value=argparse.Namespace(machine="aarch64")
        ), patch.object(Path, "is_dir", return_value=True), patch.object(
            d.sys.stdin, "isatty", return_value=True
        ), patch.object(
            d, "stage", return_value=True
        ), patch.object(
            d.shutil, "which", return_value=None
        ):
            d.install(fake, options(modules=["telegram"]))
        self.assertEqual(
            [x.args[0] for x in fake.apt.call_args_list], [{"refresh"}, {"telegram"}]
        )

    def test_restore_previous_bot(self):
        fake = Mock()
        with patch.object(d, "prompt_credentials"), patch.object(
            d, "configure", return_value="tx-1"
        ), patch.object(
            d, "active", side_effect=lambda a, name: name == "ai-monitor.service"
        ), patch.object(
            d, "switch_bot", side_effect=ValueError
        ):
            with self.assertRaises(ValueError):
                d.stage(fake, options(), "telegram", Path("/unused"))
            fake.rollback.assert_called_once_with("tx-1")
            fake.run.assert_any_call("systemctl", "restart", "ai-monitor.service")

    def test_telegram_dependencies(self):
        self.assertEqual(
            set(app.packages(["telegram"])), {"python3", "ca-certificates", "hostname", "libnss-systemd", "arp-scan", "python3-yaml"}
        )
        self.assertFalse(hasattr(d, "denah"))
        plan = app.Plan()
        with patch.object(app, "trusted"), patch.object(
            app, "current", return_value=None
        ):
            app.modules(plan, options(), {"telegram"}, set())
        self.assertFalse(any("denah" in str(p) for p in plan.files))
        self.assertIn(Path("/usr/local/bin/refresh"), plan.files)
        self.assertIn(Path("/etc/all-ai/refresh.conf"), plan.files)


class ShinobiOrder(unittest.TestCase):
    def guided(self, outcome, answer="", modules=None, independent=False):
        events = []
        fake = Mock()
        fake.version.return_value = "24.2.0-trunk"
        fake.capture.return_value = "arm64"
        fake.VENDORS = app.VENDORS
        fake.packages = app.packages
        fake.credentials.profile.return_value = {}
        fake.drives.active.return_value = (
            argparse.Namespace(uuid="ABCD", fs="ext4"),
            "ext4",
        )
        fake.credentials.collect.side_effect = lambda app, args, names: setattr(
            args, "cameras", True
        )
        fake.need = app.need
        fake.credentials.yes = app.credentials.yes

        def ask(prompt):
            if "Tetap lanjutkan tahap Tailscale" in prompt:
                events.append("consent")
                return answer
            return "y"

        def packages(names, apply, *args, **kwargs):
            if apply:
                events.extend("apt:" + name for name in sorted(names))
                if "shinobi" in names and outcome == "apt":
                    raise ValueError("APT Shinobi gagal")

        def stage(app, args, name, folder):
            events.append("stage:" + name)
            if name == "shinobi":
                if outcome == "failed":
                    raise subprocess.CalledProcessError(1, ["sh", "official.sh"])
                if outcome == "pending":
                    raise d.Pending("installer resmi ditunda")

        fake.apt.side_effect = packages
        with patch.object(
            d.os, "uname", return_value=argparse.Namespace(machine="aarch64")
        ), patch.object(Path, "is_dir", return_value=True), patch.object(
            d.sys.stdin, "isatty", return_value=True
        ), patch.object(
            d, "stage", side_effect=stage
        ), patch.object(
            d, "ensure"
        ), patch(
            "builtins.input", side_effect=ask
        ):
            if outcome == "ok":
                d.install(fake, options(modules=modules or [], independent_tailscale=independent))
            elif outcome == "pending":
                with self.assertRaises(SystemExit) as result:
                    d.install(fake, options(modules=modules or [], independent_tailscale=independent))
                self.assertEqual(result.exception.code, 2)
            else:
                with self.assertRaisesRegex(ValueError, "Tahap tertunda/gagal"):
                    d.install(fake, options(modules=modules or [], independent_tailscale=independent))
        return events

    def test_full_profile_exact_order(self):
        tail = d.ORDER[-6:]
        events = self.guided("ok")
        expected = []
        early = {"base", "drive", "shinobi"}
        for module in d.ORDER:
            expected.append("apt:" + module)
            if module in early:
                expected.append("stage:" + module)
        expected.extend("stage:" + module for module in d.ORDER if module not in early)
        self.assertEqual(events, expected)
        self.assertEqual(events.count("apt:tailscale"), 1)
        self.assertNotIn("consent", events)
        self.assertEqual(d.select(list(reversed(tail))), tail)

    def test_independent_full_installer(self):
        for outcome in ("failed", "pending", "apt"):
            events = self.guided(outcome, independent=True)
            self.assertLess(events.index("apt:shinobi"), events.index("apt:tailscale"))
            self.assertLess(events.index("apt:telegram"), events.index("stage:tailscale"))
            self.assertEqual(events.count("stage:tailscale"), 1)

    def test_default_refuses_after_failure_or_deferral(self):
        for outcome in ("failed", "pending", "apt"):
            with self.subTest(outcome=outcome):
                events = self.guided(outcome)
                self.assertNotIn("consent", events)
                self.assertNotIn("apt:tailscale", events)
                self.assertNotIn("stage:tailscale", events)
                self.assertEqual(events[-2:], ["stage:refresh", "stage:telegram"])
                self.assertLess(events.index("apt:telegram"), events.index("stage:unbound"))

    def test_no_bypass_when_previous_answer_was_yes(self):
        for outcome in ("failed", "pending"):
            with self.subTest(outcome=outcome):
                events = self.guided(outcome, "y", ["tailscale", "shinobi"])
                self.assertEqual(
                    events,
                    [
                        "apt:shinobi",
                        "stage:shinobi",
                    ],
                )

    def test_standalone_tailscale(self):
        self.assertEqual(
            self.guided("ok", modules=["tailscale"]),
            ["apt:tailscale", "stage:tailscale"],
        )

    def test_combined_prepare_rejected_but_preflight_simulates(self):
        with patch.object(app, "installed", return_value=False), patch.object(
            app, "listeners", return_value=set()
        ), patch.object(
            app, "capture", return_value="Inst tailscale (1 jammy [arm64])"
        ) as capture, patch.object(
            app.capacity, "packages"
        ) as budget, patch.object(
            app, "run"
        ) as run:
            names = {"shinobi", "tailscale"}
            with self.assertRaisesRegex(ValueError, "Pisahkan persiapan"):
                app.apt(names, True, set())
            capture.assert_not_called()
            app.preflight(names, False)
            self.assertEqual(capture.call_args.args[:2], ("apt-get", "-s"))
            self.assertIn("tailscale", capture.call_args.args)
            budget.assert_called_once()
            run.assert_not_called()

    def test_transitive_tailscale_blocked(self):
        for action in ("Inst tailscale", "Conf tailscale:arm64"):
            with patch.object(app, "installed", return_value=False), patch.object(
                app, "capture", return_value=action + " (1 jammy [arm64])"
            ), patch.object(app, "run") as run:
                with self.assertRaisesRegex(ValueError, "Tailscale di luar tahapnya"):
                    app.apt({"shinobi"}, True, set())
                run.assert_not_called()


class OwnerBot(unittest.TestCase):
    def setUp(self):
        self.api = Mock(return_value={"message_id": 7})
        self.bot = bot.Bot(1, self.api)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def msg(self, text, **kwargs):
        msg = {
            "chat": {"type": "private", "id": 1},
            "from": {"id": 1},
            "text": text,
            "date": time.time(),
        }
        return {"message": {**msg, **kwargs}}

    def test_menu(self):
        bot.register(self.api, 1)
        self.api.assert_any_call("deleteMyCommands")
        (method,) = self.api.call_args.args
        self.assertEqual(method, "setMyCommands")
        kwargs = self.api.call_args.kwargs
        self.assertEqual(json.loads(kwargs["scope"]), {"type": "chat", "chat_id": 1})
        self.assertEqual(
            [row["command"] for row in json.loads(kwargs["commands"])],
            ["ipaddress", "status", "devices", "clean", "restartservices"],
        )

    def test_no_aliases_or_arguments(self):
        for cmd in [
            "run",
            "denah",
            "help",
            "start",
            "services",
            "refreshcheck",
            "refresh",
            "refreshstatus",
            "cleancache",
            "batal",
            "konfirmasi",
            "devicesconnected",
            "armbianstatus",
            "status extra",
            "clean all",
            "clean\n",
            "status;id",
            "restartservices nginx",
            "restartdns",
            "run status",
            "status@other",
        ]:
            self.assertFalse(bot.authorized(self.msg("/" + cmd)["message"], 1))
        self.assertEqual(actions.CHOICES, {"devices", "clean", "restartservices"})

    def test_owner_only(self):
        for change in [
            {"chat": {"type": "group", "id": 1}},
            {"from": {"id": 2}},
            {"chat": {"type": "private", "id": 2}},
            {"from": {"id": 1, "is_bot": True}},
            {"forward_origin": {}},
            {"date": 0},
            {"via_bot": {}},
        ]:
            self.bot.receive(self.msg("/clean", **change))
        self.api.assert_not_called()

    def test_information(self):
        with patch.object(bot, "request", return_value="lease") as req, patch.object(
            bot, "ip_info", return_value="ip"
        ):
            self.assertEqual(self.bot.receive(self.msg("/devices")), "lease")
            req.assert_called_once_with("devices")
            self.assertEqual(self.bot.receive(self.msg("/ipaddress")), "ip")
            status = self.bot.receive(self.msg("/status"))
            for key in ("RAM", "Disk", "Suhu", "Uptime", "%"):
                self.assertIn(key, status)

    def test_ip_lookup(self):
        with patch.object(bot, "local", return_value="10.0.0.1"), patch.object(
            bot.urllib.request, "urlopen"
        ) as url:
            url.return_value.__enter__.return_value.read.return_value = json.dumps(
                dict(
                    success=True,
                    ip="192.0.2.5",
                    country="Indonesia",
                    country_code="ID",
                    region="Jakarta",
                    city="Jakarta",
                    timezone={"id": "Asia/Jakarta"},
                    connection=dict(isp="Example", asn=123),
                )
            )
            info = bot.ip_info()
            self.assertIn("==== IP Detail Information ====", info)
            self.assertIn("IP Address   :", info)
            for word in (
                "Asia/Jakarta",
                "Indonesia",
                "192.0.2.5",
                "10.0.0.1",
                "AS123",
                "Example",
            ):
                self.assertIn(word, info)
            url.side_effect = TimeoutError
            self.assertIn("10.0.0.1", bot.ip_info())

    def test_direct_owner_actions(self):
        for action in ("clean", "restartservices"):
            with patch.object(bot, "request", return_value="ok") as req:
                self.assertEqual(self.bot.receive(self.msg("/" + action)), "ok")
                req.assert_called_once_with(action)
                self.assertNotIn("reply_markup", self.api.call_args.kwargs)

    def test_obsolete_callbacks_ignored(self):
        with patch.object(bot, "request") as req:
            self.assertIsNone(self.bot.receive({"callback_query": {
                "from": {"id": 1}, "data": "yes:old",
                "message": {"chat": {"type": "private", "id": 1}},
            }}))
            req.assert_not_called()

    def test_single_poll(self):
        with patch.object(bot, "RUNTIME", self.root), patch.object(
            bot.sp, "run"
        ) as run, patch.object(bot, "poll") as poll, patch.object(
            bot, "old_bot_running", return_value=None
        ):
            with (self.root / "poll.lock").open("a") as lock:
                bot.fcntl.flock(lock, bot.fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    bot.main()
            run.return_value.returncode = 0
            with self.assertRaises(SystemExit) as err:
                bot.main()
            self.assertEqual(err.exception.code, 78)
            poll.assert_not_called()

    def test_old_bot_cgroup(self):
        cg = self.root / "cg"
        procs = cg / "system.slice" / "armbianbot.service" / "cgroup.procs"
        procs.parent.mkdir(parents=True)
        (cg / "cgroup.controllers").write_text("cpu")
        with patch.object(bot, "CGROUP", cg):
            procs.write_text("")
            self.assertIs(bot.old_bot_running(), False)
            procs.write_text("42\n")
            self.assertIs(bot.old_bot_running(), True)
        with patch.object(bot, "CGROUP", self.root / "kosong"):
            self.assertIsNone(bot.old_bot_running())

    def test_remote_conflict(self):
        with patch.object(
            bot.urllib.request,
            "urlopen",
            side_effect=bot.urllib.error.HTTPError("test", 409, "Conflict", {}, None),
        ):
            with self.assertRaises(SystemExit) as err:
                bot.telegram("test", "getUpdates")
            self.assertEqual(err.exception.code, 78)

    def test_poll_flow(self):
        updates = iter(
            [[{"update_id": 9, **self.msg("/clean")}], TimeoutError, KeyboardInterrupt]
        )

        def api(method, **kw):
            if method == "getUpdates":
                item = next(updates)
                if isinstance(item, list):
                    return item
                self.assertEqual(kw["offset"], 10)
                self.assertEqual(kw["timeout"], 30)
                raise item
            return {"message_id": 7}

        with patch.object(bot, "RUNTIME", self.root), patch.object(
            bot.time, "sleep"
        ) as sleep, patch.object(bot, "request", return_value="OK") as work, patch.object(bot, "refresh_alerts", return_value=()):
            with self.assertRaises(KeyboardInterrupt):
                bot.poll(api, 1)
            work.assert_called_once_with("clean")
            self.assertEqual((self.root / "ready").read_text(), str(os.getpid()))
            sleep.assert_called_once_with(5)

    @unittest.skipIf(os.getuid() == 0, "Worker requires a non-root bot UID")
    def test_worker_roundtrip(self):
        result = self.root / "result"
        # Run the actual file handoff in a temporary directory without root or systemd.
        with patch.object(bot, "RESULT", result), patch.object(
            actions, "RESULT", result
        ), patch.object(bot, "RUNTIME", self.root), patch.object(
            actions, "RUNTIME", self.root
        ), patch.object(
            actions.pwd, "getpwnam", return_value=Mock(pw_uid=os.getuid())
        ), patch.object(
            bot.time, "sleep", side_effect=lambda _: actions.main()
        ), patch.object(
            actions, "SOURCES", []
        ), patch.object(actions, "scan_devices", return_value=None):
            self.assertIn(
                "Perangkat tercatat (0)", self.bot.receive(self.msg("/devices"))
            )
            self.assertFalse((self.root / "request").exists())
            self.assertEqual(result.stat().st_mode & 0o077, 0)

    def test_short_brand(self):
        self.assertEqual(actions.short_brand("HUAWEI TECHNOLOGIES CO.,LTD"), "Huawei")
        self.assertEqual(actions.short_brand("Beijing Xiaomi Electronics Co.,Ltd"), "Xiaomi")
        self.assertEqual(actions.short_brand("TP-LINK TECHNOLOGIES CO.,LTD"), "TP-Link")
        self.assertEqual(actions.short_brand("Tidak dikenal"), "Tidak dikenal")
        self.assertEqual(actions.short_brand("Other Vendor"), "Other Vendor")

    def test_on_demand_device_scan(self):
        links = [{"ifname": "eth0", "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
                  "addr_info": [{"scope": "global", "local": "192.168.18.20", "prefixlen": 24}]}]
        routes = [{"dev": "eth0"}]
        mac, label = next((k, v) for k, v in actions.CUSTOM_DEVICES.items() if ":" in k and not int(k[:2], 16) & 2)
        with patch.object(actions, "adguard_names", return_value=({}, {})), patch.object(actions.sp, "check_output", side_effect=[
                json.dumps(links), json.dumps(routes), "192.168.18.4 " + mac + " Vendor\n"]) as cmd:
            result = actions.perform("devices")
        self.assertIn("Nama  : " + label, result)
        self.assertIn("Brand : Vendor", result)
        self.assertIn("-----------------------", result)
        self.assertEqual(cmd.call_args.args[0][-1], "192.168.18.0/24")
        self.assertIn("arp-scan", app.packages({"telegram"}))

    def test_adguard_device_name_priority(self):
        mac = "02:00:00:00:00:01"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "AdGuardHome.yaml"
            path.write_text("dhcp:\n  static_leases:\n    - mac: '" + mac +
                            "'\n      ip: 192.168.18.4\n      hostname: Old name\n"
                            "clients:\n  persistent:\n    - name: New name\n"
                            "      ids: ['" + mac + "']\n")
            path.chmod(0o600)
            with patch.object(actions.os, "fstat") as st:
                st.return_value = Mock(st_mode=0o100600, st_uid=0)
                names = actions.adguard_names(path)
            self.assertEqual(actions.device_name("192.168.18.4", mac, "Vendor", names), "New name")
            self.assertEqual(actions.adguard_names(Path(folder) / "missing"), ({}, {}))
        self.assertIn("python3-yaml", app.packages({"telegram"}))

    def test_original_device_layout(self):
        with patch.object(actions, "SOURCES", []):
            self.assertTrue(actions.leases().startswith("==== Connected Devices ===="))

    def test_action_boundary(self):
        path = self.root / "request"
        nonce = "f" * 32
        path.write_text(nonce + " clean")
        self.assertEqual(actions.take(path, os.getuid()), (nonce, "clean"))
        self.assertIsNone(actions.take(path, os.getuid() + 1))
        os.utime(path, (0, 0))
        self.assertIsNone(actions.take(path, os.getuid()))
        for invalid in (
            "other",
            "refresh",
            "run",
            "clean all",
            "restartservices nginx",
        ):
            path.write_text(nonce + " " + invalid)
            self.assertIsNone(actions.take(path, os.getuid()))
            with self.assertRaises(ValueError):
                actions.perform(invalid)
        link = self.root / "link"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            actions.take(link, os.getuid())

    def test_shared_refresh(self):
        cfg = {"interval_hours": 6}
        priority = patch.object(refresh, "low_priority")
        priority.start()
        self.addCleanup(priority.stop)
        with patch.object(refresh, "LAST", self.root / "last"), patch.object(
            refresh, "LOCK", self.root / "lock"
        ), patch.object(refresh.os, "geteuid", return_value=0), patch.object(
            refresh, "STATUS", self.root / "report"
        ), patch.object(
            refresh, "config", return_value=cfg
        ), patch.object(
            refresh, "inspect", side_effect=lambda *a: (["ok"], [], False)
        ) as inspect, patch.object(
            refresh, "publish"
        ) as publish:
            with patch.object(bot, "request", side_effect=actions.perform), patch.object(
                actions, "clean_apps", return_value="Respons DNS OK"
            ) as dns:
                report = self.bot.receive(self.msg("/clean"))
                self.assertEqual(report, refresh.manual() + "\n\nPembersihan aplikasi:\nRespons DNS OK")
                dns.assert_called_once_with()
            refresh.manual(True)
            refresh.scheduled()
            with refresh.exclusive():
                self.assertIn("sedang bekerja", actions.perform("clean"))
                refresh.scheduled()
            self.assertEqual(
                inspect.call_args_list,
                [call(cfg, False), call(cfg, False), call(cfg, True), call(cfg, False)],
            )
            publish.assert_called_once_with(cfg, [])

    def test_clean_applications_keeps_indices_and_restarts_dns(self):
        with patch.object(actions.storage_policy, "finish_apt", return_value="APT OK") as apt, patch.object(
            actions.storage_policy, "clean_node_cache", return_value="Node OK"
        ), patch.object(actions.adguard_clean, "clean", return_value=["AdGuard Query log: Cleared"]), patch.object(
            actions, "restart_dns", return_value="Respons DNS OK"
        ) as dns:
            report = actions.clean_apps()
            apt.assert_called_once_with(include_indices=False)
            dns.assert_called_once_with()
            self.assertIn("AdGuard Query log: Cleared", report)
            self.assertIn("Respons DNS OK", report)

    def test_adguard_api_auth_failure_does_not_clear(self):
        helper = actions.adguard_clean
        with patch.object(helper.Path, "is_file", return_value=True), patch.object(
            helper, "read_private", return_value=b'{"user":"test","password":"fixture"}'
        ), patch.object(helper, "endpoint", return_value=("127.0.0.1", 3000)), patch.object(
            helper, "api", return_value=401
        ) as api:
            report = helper.clean()
            self.assertIn("autentikasi gagal", report[0])
            self.assertEqual(api.call_count, 1)
            self.assertEqual(api.call_args.args[2:], ("GET", "status"))

    def test_adguard_api_only_three_known_clear_operations(self):
        helper = actions.adguard_clean
        with patch.object(helper.Path, "is_file", return_value=True), patch.object(
            helper, "read_private", return_value=b'{"user":"test","password":"fixture"}'
        ), patch.object(helper, "endpoint", return_value=("127.0.0.1", 3000)), patch.object(
            helper, "api", return_value=200
        ) as api:
            self.assertTrue(all("Cleared" in x for x in helper.clean()))
            self.assertEqual([x.args[2:] for x in api.call_args_list], [
                ("GET", "status"), ("POST", "querylog_clear"),
                ("POST", "stats_reset"), ("POST", "cache_clear"),
            ])

    def test_dns_restart_order(self):
        with patch.object(refresh, "cmd", side_effect=["", "active", "", "active"]) as cmd, patch.object(
            refresh, "probe", return_value=True
        ), patch.object(refresh, "dns_ports", return_value={"AdGuardHome": ["192.168.18.20"]}):
            self.assertIn("Respons DNS OK", actions.restart_dns())
            self.assertEqual(cmd.call_args_list, [
                call("systemctl", "restart", "unbound", timeout=30),
                call("systemctl", "is-active", "unbound", timeout=5),
                call("systemctl", "restart", "AdGuardHome", timeout=30),
                call("systemctl", "is-active", "AdGuardHome", timeout=5),
            ])

    def test_adguard_waits_for_listener_without_restarting(self):
        clock = [0.0]
        def sleep(seconds):
            clock[0] += seconds
        with patch.object(actions.time, "monotonic", side_effect=lambda: clock[0]), patch.object(
            actions.time, "sleep", side_effect=sleep
        ), patch.object(refresh, "dns_ports", side_effect=[
            {}, {}, {}, {}, {"AdGuardHome": ["192.168.18.20"]}
        ]) as ports, patch.object(refresh, "probe", return_value=True) as probe:
            self.assertTrue(actions.wait_adguard())
            self.assertEqual(clock[0], 20)
            self.assertEqual(ports.call_count, 5)
            probe.assert_called_once_with("AdGuardHome", 53, "192.168.18.20", timeout=4)

    def test_adguard_readiness_timeout(self):
        clock = [0.0]
        def sleep(seconds):
            clock[0] += seconds
        with patch.object(actions.time, "monotonic", side_effect=lambda: clock[0]), patch.object(
            actions.time, "sleep", side_effect=sleep
        ), patch.object(refresh, "dns_ports", return_value={}) as ports, patch.object(
            refresh, "probe"
        ) as probe:
            self.assertFalse(actions.wait_adguard())
            self.assertEqual(clock[0], 60)
            self.assertEqual(ports.call_count, 12)
            probe.assert_not_called()

    def test_unbound_control_fragment(self):
        self.assertEqual((app.HERE / "unbound-control.conf").read_text(),
                         "remote-control:\n    control-interface: 127.0.0.1\n")

    def test_dns_restart_stops_on_unhealthy_upstream(self):
        with patch.object(refresh, "cmd", side_effect=["", "active"]) as cmd, patch.object(
            refresh, "probe", return_value=False
        ), patch.object(actions.time, "sleep"):
            self.assertIn("AdGuardHome tidak direstart", actions.restart_dns())
            self.assertEqual(cmd.call_count, 2)

    def test_restart_independent(self):
        with patch.object(refresh, "exclusive"), patch.object(
            refresh, "cmd", side_effect=[TimeoutError, "", "active"]
        ) as cmd:
            msg = actions.perform("restartservices")
            self.assertIn("smbd gagal", msg)
            self.assertIn("cups active", msg)
            self.assertEqual(
                cmd.call_args_list,
                [
                    call("systemctl", "restart", "smbd", timeout=30),
                    call("systemctl", "restart", "cups", timeout=30),
                    call("systemctl", "is-active", "cups"),
                ],
            )

    def test_devices(self):
        dns = self.root / "dnsmasq.leases"
        dns.write_text(
            "0 aa:bb:cc:00:00:10 10.0.0.10 printer *\n2 aa:bb:cc:00:00:01 10.0.0.1 expired *"
        )
        arp = self.root / "arp"
        arp.write_text(
            "header\n10.0.0.10 0x1 0x2 aa:bb:cc:00:00:10 * eth0\n10.0.0.3 0x1 0x2 aa:bb:cc:00:00:03 * eth0\n"
        )
        agh = self.root / "leases.json"
        agh.write_text(
            json.dumps(
                {
                    "leases": [
                        dict(
                            ip="10.0.0.2",
                            hostname="client",
                            mac="aa:bb:cc:00:00:02",
                            expires="2099-01-01T00:00:00Z",
                        )
                    ]
                }
            )
        )
        with patch.object(actions, "SOURCES", [dns, agh, arp]):
            info = actions.perform("devices")
            self.assertLess(info.index("client"), info.index("printer"))
            self.assertNotIn("expired", info)
            self.assertIn("aa:bb:cc:00:00:03", info)
            self.assertEqual(info.count("10.0.0.10"), 1)


if __name__ == "__main__":
    unittest.main()
