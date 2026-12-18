"""Offline regression tests for partial installs and removable media."""

from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import secrets
import subprocess as sp
import tempfile
from types import SimpleNamespace as Args
import unittest
from unittest.mock import Mock, patch, call

import installer as app
import cctv
import credentials as cred
import deploy
import drives as d

A, B = d.DEFAULTS[:2]
ONE = d.Device("/dev/sda1", A, "ext4", True, False)
TWO = d.Device("/dev/sdb1", B, "ntfs", True, False)
USER = Args(pw_uid=1001, pw_gid=1002)


class Resume(unittest.TestCase):
    def test_account_absent_no_traceback(self):
        with patch.object(cred.pwd, "getpwnam", side_effect=KeyError), patch.object(
            app, "run"
        ) as run:
            with self.assertRaisesRegex(ValueError, "wizard"):
                app.account("stb")
            with self.assertRaises(cred.InputError):
                cred.ensure_account(app, "stb", False)
            run.assert_not_called()

    def test_account_create_once(self):
        with patch.object(
            cred.pwd, "getpwnam", side_effect=[KeyError, USER, USER, USER]
        ), patch.object(app, "run") as run, patch.object(
            cred, "yes", return_value=True
        ) as ask, patch.object(
            cred.os.path, "lexists", return_value=False
        ):
            for _ in range(2):
                self.assertEqual(cred.ensure_account(app, "stb", True), "stb")
            run.assert_called_once_with(
                "useradd", "--create-home", "--shell", "/bin/bash", "--", "stb"
            )
            ask.assert_called_once()

    def test_partial_secrets_reuse(self):
        args = Args(user="stb", saved_user="stb", blocked={}, secrets={})
        files = {
            "aria.conf": b"rpc-secret=" + secrets.token_hex(32).encode(),
            "token": b"123:" + secrets.token_hex(24).encode(),
            "owner": b"42",
            "profile.json": b'{"user":"stb"}',
        }
        with patch.object(
            cred, "private", side_effect=lambda _, key: files[key]
        ), patch.object(cred, "hidden") as hidden, patch.object(
            cred, "yes"
        ) as yes, patch.object(
            cred.resource, "setrlimit"
        ), patch.object(
            cred, "samba_exists", return_value=True
        ), patch.object(
            cred.pwd, "getpwnam", return_value=USER
        ), patch.object(
            app, "capture", return_value="inactive"
        ), patch.object(
            app.Plan, "commit"
        ) as commit:
            cred.collect(app, args, ["samba", "downloader", "telegram"])
            self.assertEqual(args.blocked, {})
            files["owner"] = b"0"
            cred.collect(app, args, ["samba", "downloader", "telegram"])
            self.assertEqual(set(args.blocked), {"telegram"})
            hidden.assert_not_called()
            commit.assert_not_called()
            yes.assert_not_called()
            self.assertFalse(args.secrets)

    def test_lan_interfaces(self):
        fake = Mock()

        def nic(name, addr, state="UP"):
            return dict(
                ifname=name,
                operstate=state,
                flags=["UP"],
                addr_info=[dict(scope="global", local=addr, prefixlen=24)],
            )

        skip = [
            nic("tailscale0", "10.1.1.1"),
            nic("eth2", "8.8.8.8"),
            nic("eth3", "10.1.1.2", "DOWN"),
            nic("docker0", "172.17.0.1"),
        ]
        links = skip + [nic("eth0", "192.168.2.7"), nic("wlan0", "10.1.2.3")]
        routes = json.dumps([dict(dev="wlan0", metric=10), dict(dev="eth0", metric=20)])
        fake.capture.side_effect = [json.dumps(links), routes] * 2 + [
            json.dumps(skip),
            routes,
        ]
        self.assertEqual(deploy.lan(fake), ("10.1.2.3", "10.1.2.0/24"))
        self.assertEqual(deploy.lan(fake, "192.168.2.7")[0], "192.168.2.7")
        self.assertEqual(deploy.lan(fake), ("127.0.0.1", None))

    def test_timer_timeout_isolated_during_real_wizard(self):
        fake = Mock(VENDORS={}, credentials=cred, refresh=app.refresh, need=app.need)
        args = Args(
            user=None,
            saved_user=None,
            blocked={},
            secrets={},
            migrate=False,
            saned_lan=None,
            jetdirect=False,
        )
        results = {}
        with patch.object(cred, "profile", return_value={"user": "stb"}), patch.object(
            cred, "ensure_account", return_value="stb"
        ), patch.object(deploy, "cups_lan"), patch.object(cred.resource, "setrlimit"), patch.object(
            app.refresh, "legacy_cron", return_value=[]
        ), patch.object(
            app.refresh,
            "cmd",
            side_effect=["", sp.TimeoutExpired("list-unit-files", 30)],
        ) as cmd, patch.object(
            deploy.shutil, "which", return_value="curl"
        ), patch.object(
            deploy, "ensure"
        ):
            deploy.run_install(
                fake, Args(sshfs=None), args, ["base", "refresh", "printer"], results
            )
        self.assertEqual(results["base"], "selesai")
        self.assertEqual(results["printer"], "selesai")
        self.assertIn("ditunda:", results["refresh"])
        self.assertIn("list-unit-files", results["refresh"])
        self.assertEqual(cmd.call_count, 2)
        fake.refresh_files.assert_called_once()
        fake.setup_refresh.assert_not_called()
        fake.schedules.activate.assert_not_called()

    def test_only_refresh_requests_timer_inventory(self):
        args = Args(user=None, saved_user=None, blocked={}, secrets={})
        with patch.object(cred.resource, "setrlimit"), patch.object(
            app.refresh, "duplicate"
        ) as scan:
            cred.collect(app, args, ["base", "printer", "moc"])
            scan.assert_not_called()

    def test_resume_module_isolation(self):
        fake = Mock(VENDORS={})
        args = Args(blocked={}, secrets={})

        def preflight(names, sshfs):
            if "printer" in names:
                raise ValueError("port sibuk")

        fake.preflight.side_effect = preflight
        results = {}
        with patch.object(deploy, "stage") as stage:
            deploy.run_install(
                fake, Args(sshfs=None), args, ["printer", "refresh"], results
            )
        self.assertEqual(
            results, {"printer": "ditunda: port sibuk", "refresh": "selesai"}
        )
        stage.assert_called_once()
        fake.credentials.collect.assert_called_once()
        self.assertTrue(fake.apt.call_args.kwargs["automatic"])
        self.assertEqual(fake.apt.call_args.args[0], {"refresh"})

    def test_default_lan_and_private_profile_failure(self):
        options = Args(
            modules=["nginx", "refresh"],
            user=None,
            bind=None,
            dry_run=False,
            sshfs=None,
        )
        fake = Mock(VENDORS={})
        fake.need = app.need
        fake.packages = app.packages
        fake.version.return_value = "24.2.0"
        fake.capture.return_value = "arm64"
        fake.credentials.profile.side_effect = [
            {"bind": "127.0.0.1"},
            ValueError("profile"),
        ]
        with patch.object(
            deploy.os, "uname", return_value=Args(machine="aarch64")
        ), patch.object(Path, "is_dir", return_value=True), patch.object(
            deploy, "lan", return_value=("192.168.1.5", "192.168.1.0/24")
        ), patch.object(
            deploy, "run_install"
        ) as run, patch.object(
            deploy, "summary"
        ):
            deploy.install(fake, options)
            self.assertEqual(run.call_args.args[2].bind, "192.168.1.5")
            deploy.install(fake, options)
            blocked = run.call_args.args[2].blocked
            self.assertIn("nginx", blocked)
            self.assertNotIn("refresh", blocked)

    def test_dry_run_no_secret_or_write(self):
        fake = Mock(VENDORS={})
        fake.need = app.need
        fake.packages = app.packages
        fake.version.return_value = "24.2.0"
        fake.capture.return_value = "arm64"
        fake.credentials.profile.return_value = {}
        fake.drives.CONFIG.is_file.return_value = False
        options = Args(
            modules=["drive"], user=None, bind=None, dry_run=True, sshfs=None, uuid=None
        )
        fake.drives.registered.return_value = d.DEFAULTS
        with patch.object(
            deploy.os, "uname", return_value=Args(machine="aarch64")
        ), patch.object(Path, "is_dir", return_value=True):
            deploy.install(fake, options)
        self.assertFalse(fake.apt.call_args.args[1])
        fake.credentials.collect.assert_not_called()
        fake.drives.install.assert_not_called()
        fake.run.assert_not_called()
        fake.Plan.assert_not_called()

    def test_printer_permissions_explicit(self):
        fake = Mock()
        args = Args(user="stb", jetdirect=False, saned_lan=None, lpadmin=False)
        fake.account.return_value = "stb"
        fake.capture.return_value = "users"
        with patch.object(deploy, "cups_lan"), patch.object(deploy, "ensure"), patch.object(deploy, "configure"):
            deploy.stage(fake, args, "printer", None)
            fake.run.assert_not_called()
            args.lpadmin = True
            deploy.stage(fake, args, "printer", None)
            fake.run.assert_called_once_with("usermod", "-a", "-G", "lpadmin", "stb")

    def test_summary(self):
        fake = Mock()
        fake.EXT.is_mount.return_value = True
        fake.capture.side_effect = ["/dev/sdb1 ntfs3", B]
        fake.capacity.describe.side_effect = lambda: print("RAM 803 MiB")
        out = io.StringIO()
        with redirect_stdout(out):
            deploy.summary(
                fake,
                Args(lan="10.0.0.3", bind="10.0.0.3"),
                {"drive": "selesai", "shinobi": "ditunda: backup"},
            )
        for term in (
            "10.0.0.3",
            "RAM 803",
            "Root/eMMC",
            B,
            "ntfs3",
            "drive selesai",
            "shinobi ditunda: backup",
        ):
            self.assertIn(term, out.getvalue())

    def test_new_adguard_single_intake(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Mock(AGH=Path(folder) / "AdGuardHome.yaml")
            (fake.AGH.parent / "AdGuardHome").touch()
            fake.capture.side_effect = ["inactive", "not-found", "active"]
            fake.local_address.return_value = "192.168.0.10"
            fake.dns_config.side_effect = app.dns_config
            secret = secrets.token_hex(12)
            args = Args(
                bind="192.168.0.10",
                secrets={"adguard": ("stb", secret)},
                blocklists=False,
                exceptions=False,
            )
            fake.Plan.return_value.checks = []
            deploy.stage_adguard(fake, args, Path(folder))
            _, body, mode = fake.Plan.return_value.add.call_args.args
            self.assertEqual(mode, 0o600)
            self.assertNotIn(secret, body)
            self.assertIn("192.168.0.10:3000", body)
            self.assertIn("127.0.0.1:5335", body)
            fake.localdns.verify_adguard.assert_called_once()
            fake.credentials.yes.assert_not_called()
            self.assertFalse(args.secrets)


class Media(unittest.TestCase):
    def test_preserve_and_prioritize(self):
        old = "# tambahan\nUUID=abcd-1234\n" + B.lower()
        text = d.merge(old)
        self.assertTrue(text.startswith(old))
        self.assertEqual(d.merge(text), text)
        with patch.object(d, "CONFIG") as cfg:
            cfg.is_symlink.return_value = False
            cfg.resolve.return_value = cfg
            cfg.stat.return_value = Args(st_uid=0, st_mode=0o600)
            cfg.read_text.return_value = text
            self.assertEqual(d.trusted_ids(), [*d.DEFAULTS, "ABCD-1234"])
        with self.assertRaises(ValueError):
            d.merge("UUID=../../fake")

    def test_priority_and_reservations(self):
        self.assertEqual(d.choose([TWO, ONE], d.DEFAULTS, set()), ONE)
        for reserved in ({ONE.path}, {"UUID=" + A}):
            self.assertEqual(d.choose([TWO, ONE], d.DEFAULTS, reserved), TWO)
        self.assertEqual(
            d.choose([replace(ONE, mounted=True), TWO], d.DEFAULTS, set()), TWO
        )
        self.assertIsNone(d.choose([replace(ONE, uuid="ABCD")], d.DEFAULTS, set()))
        for devices in (
            [ONE, replace(TWO, uuid=A)],
            [replace(ONE, usb=False)],
            [replace(ONE, path="/dev/mmcblk0p1")],
        ):
            with self.assertRaises(ValueError):
                d.choose(devices, d.DEFAULTS, set())

    def test_inventory_usb_parent(self):
        data = {
            "blockdevices": [
                dict(
                    name="/dev/sda",
                    type="disk",
                    tran="usb",
                    children=[
                        dict(
                            name=ONE.path,
                            type="part",
                            uuid=A.lower(),
                            fstype="ext4",
                            mountpoints=[None],
                        )
                    ],
                )
            ]
        }
        with patch.object(d, "read", return_value=json.dumps(data)):
            self.assertEqual(d.inventory(), [ONE])

    def test_preserve_active_over_priority(self):
        with patch.object(d, "trusted_ids", return_value=d.DEFAULTS), patch.object(
            d, "mounted", return_value=True
        ), patch.object(d, "active", return_value=(TWO, "ntfs3")), patch.object(
            d.sp, "run"
        ) as run:
            self.assertEqual(d.attach(), (TWO, "ntfs3"))
            run.assert_not_called()

    def test_no_disk_or_replaced_device(self):
        with patch.object(d, "trusted_ids", return_value=d.DEFAULTS), patch.object(
            d, "reserved", return_value=set()
        ), patch.object(d, "mounted", return_value=False), patch.object(
            d, "inventory", side_effect=[[], [ONE]]
        ), patch.object(
            d, "read", return_value="UUID=" + B + "\nTYPE=ext4"
        ), patch.object(
            d, "owner", return_value=USER
        ), patch.object(
            d, "kernel_driver", return_value=True
        ), patch.object(
            d.sp, "run"
        ) as run:
            self.assertIsNone(d.attach())
            with self.assertRaisesRegex(ValueError, "Identitas"):
                d.attach()
            run.assert_not_called()

    def test_automount_success_and_repeat(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            d, "TARGET", Path(folder) / "External"
        ), patch.object(d.os, "getuid", return_value=0), patch.object(
            d, "trusted_ids", return_value=d.DEFAULTS
        ), patch.object(
            d, "reserved", return_value=set()
        ), patch.object(
            d, "mounted", side_effect=[False, False, True]
        ), patch.object(
            d, "inventory", return_value=[TWO, ONE]
        ), patch.object(
            d, "read", side_effect=["UUID=" + A + "\nTYPE=ext4", "usb"]
        ), patch.object(
            d, "owner", return_value=USER
        ), patch.object(
            d, "kernel_driver", return_value=True
        ), patch.object(
            d, "active", return_value=(ONE, "ext4")
        ), patch.object(
            d.sp, "run"
        ) as run:
            stat = Path.stat

            def test_stat(p, *args, **kwargs):
                s = stat(p, *args, **kwargs)
                if p in (Path(folder), d.TARGET):
                    return Args(st_uid=0, st_mode=s.st_mode)
                return s

            with patch.object(Path, "stat", test_stat):
                for _ in range(2):
                    self.assertEqual(d.attach(), (ONE, "ext4"))
            run.assert_called_once_with(
                [
                    "mount",
                    "-t",
                    "ext4",
                    "-o",
                    "noatime,nodev,nosuid",
                    ONE.path,
                    str(d.TARGET),
                ],
                check=True,
                timeout=25,
            )

    def test_no_creation_without_mount(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            d, "TARGET", Path(folder)
        ), patch.object(d, "mounted", return_value=False):
            with self.assertRaises(ValueError):
                d.directory("Downloads/IDM", USER)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_kernel_options(self):
        with patch.object(d, "kernel_driver", return_value=True):
            for fs in d.LOCAL:
                driver, options = d.options(fs, USER)
                self.assertEqual(driver, "ntfs3" if fs == "ntfs" else fs)
                self.assertIn("nodev,nosuid", options)
                self.assertEqual("uid=1001,gid=1002" in options, fs in d.MAPPED)
        with patch.object(
            d, "kernel_driver", side_effect=lambda fs: fs == "ext4"
        ), patch.object(d.shutil, "which", return_value=True):
            for fs in ("ext2", "ext3"):
                self.assertEqual(d.options(fs, USER)[0], "ext4")
            self.assertIn("norecover", d.options("ntfs", USER)[1])
            with self.assertRaises(ValueError):
                d.options("vfat", USER)

    def test_fat32_guard(self):
        fat = replace(ONE, fs="vfat", version="FAT32")
        d.allowed(fat, d.DEFAULTS)
        with self.assertRaises(ValueError):
            d.allowed(replace(fat, version="FAT16"), d.DEFAULTS)
        with patch.object(d, "active", return_value=(fat, "vfat")):
            with self.assertRaisesRegex(deploy.Pending, "FAT32"):
                deploy.verified_storage(app, Args(cameras=True), "shinobi")
            with self.assertRaisesRegex(ValueError, "FAT32"):
                cctv.trusted_uuid()

    def test_legacy_exact_only(self):
        existing = "UUID=abcd /data ext4 defaults 0 2\n"
        row = app.fstab(
            existing, A, "ntfs-3g", set(), ",uid=1000,gid=1000,dmask=0022,fmask=0133"
        )
        self.assertEqual(d.legacy(row, d.DEFAULTS), existing)
        for invalid in (
            row + row,
            row.replace(A, "FFAB"),
            row.replace("defaults", "ro"),
        ):
            with self.assertRaises(ValueError):
                d.legacy(invalid, d.DEFAULTS)

    def test_replace_cctv_guard(self):
        with tempfile.TemporaryDirectory() as root:
            fake = Mock(SYSTEM=root + "/")
            unit = Path(root) / cctv.UNIT
            unit.write_text(cctv.unit(A))
            fake.current.side_effect = Path.read_bytes
            plan = app.Plan()
            with patch.object(app, "trusted"), patch.object(
                app,
                "current",
                side_effect=lambda path: path.read_bytes() if path == unit else None,
            ):
                cctv.migrate(fake, plan)
                self.assertIn(b"cctv.py trusted", plan.files[unit][1])
                unit.write_text(cctv.unit(A) + "# custom\n")
                with self.assertRaises(ValueError):
                    cctv.migrate(fake, plan)
        with patch.object(d, "active", side_effect=[(ONE, "ext4"), (TWO, "ntfs3")]):
            self.assertEqual([cctv.trusted_uuid(), cctv.trusted_uuid()], [A, B])

    def test_activation_failure_rolls_back(self):
        fake = Mock(SYSTEM="/etc/systemd/system/", HERE=Path(__file__).parent)
        fake.credentials.private.return_value = None
        fake.Plan.return_value.files = {}
        fake.capture.return_value = "disabled"
        fake.run.side_effect = lambda *cmd: app.need(
            cmd[:2] != ("systemctl", "start"), "start failed"
        )
        with patch.object(d, "FSTAB") as fstab:
            fstab.read_text.return_value = ""
            with self.assertRaisesRegex(ValueError, "start failed"):
                d.install(fake, Args(uuid=None))
            fake.rollback.assert_called_once_with(
                fake.Plan.return_value.commit.return_value
            )
            self.assertIn(call("systemctl", "disable", d.BOOT), fake.run.call_args_list)


if __name__ == "__main__":
    unittest.main()
