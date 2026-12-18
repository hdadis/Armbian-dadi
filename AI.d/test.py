import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import yaml
import installer as i
from monitor import authorized


class Test(unittest.TestCase):
    def test_auth(self):
        msg = dict(
            chat=dict(type="private", id=1), text="/status", **{"from": dict(id=1)}
        )
        self.assertTrue(authorized(msg, 1))
        for change in [
            {"text": "/run x"},
            {"from": dict(id=2)},
            {"chat": dict(type="group", id=1)},
        ]:
            self.assertFalse(authorized({**msg, **change}, 1))

    def test_dns(self):
        cfg = dict(
            users=[{"name": "a"}],
            dns=dict(upstream_dns=["9.9.9.9"]),
            dhcp={"enabled": True},
            filters=[],
            user_rules=["abc"],
        )
        raw = i.dns_config(yaml.safe_dump(cfg), True)
        self.assertEqual(i.dns_config(raw, True), raw)
        result = yaml.safe_load(raw)
        self.assertEqual(len(result["filters"]), 19)
        for k in ["users", "dhcp", "user_rules"]:
            self.assertEqual(result[k], cfg[k])
        self.assertEqual(result["dns"]["fallback_dns"], ["9.9.9.9"])
        self.assertEqual(result["dns"]["upstream_dns"], ["127.0.0.1:5335"])

    def test_split_dns(self):
        with self.assertRaises(ValueError):
            i.dns_config('dns: {upstream_dns: ["[/corp/]10.1.2.3"]}', False)

    def test_storage(self):
        def render(s):
            return i.fstab(s, "AABB", "ext4", {"/dev/sda1"})

        raw = render("# UUID=AABB /mnt/External")
        self.assertEqual(raw, render(raw))
        original = 'UUID="AABB" /mnt/External ext4 defaults 0 0'
        self.assertEqual(original, render(original))
        for text in [
            raw + raw,
            "UUID=AABB /other",
            "/dev/sda1 /other",
            "LABEL=disk /mnt/External",
        ]:
            with self.assertRaises(ValueError):
                render(text)

    def test_ss(self):
        with patch.object(
            i,
            "capture",
            return_value="udp UNCONN 0 0 0.0.0.0:67 0.0.0.0:*\ntcp LISTEN 0 128 [::]:8282 [::]:*",
        ):
            self.assertEqual(i.listeners(), {67, 8282})
            with self.assertRaises(ValueError):
                i.free_port(8282, i.listeners(), "/absent")

    def test_apt_guard(self):
        for report in ["Remv existing", "Inst old [1] (2)"]:
            with patch.object(i, "installed", return_value=False), patch.object(
                i, "capture", return_value=report
            ), patch.object(i, "run") as run:
                with self.assertRaises(ValueError):
                    i.apt({"base"}, True, set())
                run.assert_not_called()

    def test_unit_and_audio_plan(self):
        with patch.object(i, "trusted"), patch.object(i, "current", return_value=None):
            plan = i.Plan()
            i.modules(
                plan,
                argparse.Namespace(bind="127.0.0.1"),
                {"moc", "telegram", "cloudflared", "tailscale", "printer", "speedtest"},
                set(),
            )
            for expected in [
                "monitor.py",
                "refresh",
                "actions.py",
                "refresh.py",
                "ai-monitor.service",
                "ai-actions.path",
                "ai-actions.service",
                "moc432",
                "alsa.conf",
                "60-all-ai.conf",
            ]:
                self.assertIn(expected, {p.name for p in plan.files})
            self.assertIn(
                b"DynamicUser=yes", plan.files[Path(i.SYSTEM + "ai-monitor.service")][1]
            )
            self.assertFalse(any("restart" in cmd for cmd in plan.checks))

    def test_nes(self):
        with patch.object(i, "trusted"), patch.object(
            i, "current", return_value=None
        ), patch.object(Path, "is_mount", return_value=True), patch.object(
            Path, "is_dir", return_value=True
        ):
            plan = i.Plan()
            i.modules(plan, argparse.Namespace(bind="127.0.0.1"), {"nes"}, set())
            self.assertEqual(
                plan.files[Path("/var/www/all-ai-gaming/index.html")][1].count(
                    b"<option "
                ),
                58,
            )

    def test_transaction(self):
        with tempfile.TemporaryDirectory() as d, patch.object(
            i, "trusted"
        ), patch.object(i, "STATE", Path(d) / "backups"):
            p = Path(d) / "old"
            q = Path(d) / "new"
            p.write_text("before")
            p.chmod(0o600)
            with patch.object(i.os, "geteuid", return_value=1):
                plan = i.Plan()
                with patch.object(i.os, "getuid", return_value=p.stat().st_uid):
                    plan.add(p, "after", replace=True)
                plan.add(q, "added")
                plan.checks.append(["/bin/false"])
                with self.assertRaises(ValueError):
                    plan.commit()
                self.assertEqual(p.read_text(), "before")
                self.assertFalse(q.exists())
                plan.checks.clear()
                plan.commit()
                second = i.Plan()
                second.add(p, "after")
                second.add(q, "added")
                self.assertFalse(second.files)
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)
                q.write_text("manual")
                for folder in i.STATE.iterdir():
                    with self.assertRaises(ValueError):
                        i.rollback(folder)
                self.assertEqual(q.read_text(), "manual")

    def test_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "link"
            p.symlink_to("/etc/hosts")
            with self.assertRaises(ValueError):
                i.current(p)

    def test_cli_refuses_unknown(self):
        self.assertNotEqual(
            subprocess.run(
                ["bash", i.HERE.parent / "ALL-AI", "--dry-run", "unknown"],
                capture_output=True,
            ).returncode,
            0,
        )

    def test_downloader(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script = (
                (i.HERE / "download")
                .read_text()
                .replace("/mnt/External/Downloads/IDM", d)
                .replace("/usr/local/bin/yt-dlp", str(root / "yt-dlp"))
                .replace("export PATH=", f"export PATH={d}:")
                .replace("(( EUID != 0 ))", "true")
            )
            for cmd, body in {
                "findmnt": 'if [[ "$*" == *FSTYPE* ]]; then echo "$DISK"; elif [[ "$*" == *SOURCE* ]]; then echo /dev/sda1; else echo 8:1; fi',
                "df": 'echo "x 0 0 $FREE"',
                "yt-dlp": 'echo "$@"',
                "aria2c": 'echo "$@"',
                "lsblk": 'echo "$BUS"',
            }.items():
                f = root / cmd
                f.write_text("#!/bin/bash\n" + body + "\n")
                f.chmod(0o755)

            def test(mode, disk, free="3000000", bus="usb"):
                return subprocess.run(
                    [
                        "bash",
                        "-c",
                        script,
                        "ai-download",
                        mode,
                        "https://example.org/x",
                    ],
                    env=dict(DISK=disk, FREE=free, BUS=bus),
                    capture_output=True,
                    text=True,
                )

            for disk in ["8:1 ext4", "0:1 tmpfs", "0:2 overlay"]:
                self.assertNotEqual(test("mp3", disk).returncode, 0)
            self.assertNotEqual(test("file", "8:2 ext4", bus="mmc").returncode, 0)
            self.assertNotEqual(test("file", "0:4 cifs", "10").returncode, 0)
            for fs in ("ext2", "ext3", "vfat"):
                r = test("video", "8:2 " + fs)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual("--max-filesize 4294966272" in r.stdout, fs == "vfat")
            for mode in ["mp3", "m4a", "video", "file"]:
                r = test(mode, "8:2 ext4")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("https://example.org/x", r.stdout)
            self.assertNotEqual(test("rpc", "0:4 cifs").returncode, 0)
            self.assertIn("--disk-cache=4M", test("file", "8:2 ntfs3").stdout)
            self.assertIn("--concurrent-fragments 1", test("mp3", "8:2 ntfs").stdout)
            self.assertNotEqual(test("file", "0:9 fuseblk", bus="mmc").returncode, 0)
            script = script.replace("-b $source_dev", "$source_dev == /dev/sda1")
            self.assertIn(
                "--max-concurrent-downloads=1", test("file", "0:9 fuseblk").stdout
            )
            self.assertNotEqual(test("file", "0:9 fuseblk", bus="mmc").returncode, 0)

    def test_dry_run_integration(self):
        with patch.object(
            i.sys, "argv", ["ALL-AI", "--dry-run", "telegram", "moc"]
        ), patch.object(i, "version", return_value="24.11"), patch.object(
            i.os, "uname", return_value=argparse.Namespace(machine="aarch64")
        ), patch.object(
            Path, "is_dir", return_value=True
        ), patch.object(
            i, "listeners", return_value=set()
        ), patch.object(
            i, "capture", return_value="arm64"
        ), patch.object(
            i, "trusted"
        ), patch.object(
            i, "current", return_value=None
        ), patch.object(
            i.Plan, "commit"
        ) as commit, patch.object(
            i, "run"
        ) as run:
            i.main()
            commit.assert_not_called()
            run.assert_not_called()

    def test_dns_preserves_scalars(self):
        raw = '# keep\ndns:\n  upstream_dns:\n    - 1.1.1.1\n  fallback_dns: []\n  cache_size: 0\ndhcp:\n  enabled: false\n  local_domain_name: "on"\n'
        result = i.dns_config(raw, False)
        self.assertTrue(result.startswith("# keep"))
        self.assertTrue(result.endswith(raw[raw.index("dhcp:") :]))
        self.assertEqual(yaml.safe_load(result)["dns"]["cache_size"], 0)

    def test_checksum(self):
        with self.assertRaises(ValueError):
            i.checked(i.HERE / "download", "invalid")


if __name__ == "__main__":
    unittest.main()
