"""Isolated regressions. No real disks, PAM service, APT or DNS changes."""
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace as Args
import installer as app
import credentials as c
import deploy
import drives


class Credentials(unittest.TestCase):
    def test_range_and_keep(self):
        with patch.object(c.getpass, "getpass", side_effect=[
                "ab", "é" * 7, "a b", "a b", "é" * 6, "é" * 6, ""]):
            self.assertEqual(c.service_password("test"), "a b")
            self.assertEqual(c.adguard_password(), "é" * 6)
            self.assertEqual(c.service_password("keep"), "")

    def test_one_password_for_four_services(self):
        fake = Mock()
        fake.AGH.exists.return_value = False
        fake.AGH.is_file.return_value = False
        args = Args(user=None, saved_user=None, blocked={}, secrets={}, lpadmin=True)
        with patch.object(c, "profile", return_value={"user": "dadi"}), \
             patch.object(c, "ensure_account", return_value="dadi"), \
             patch.object(c.resource, "setrlimit"), \
             patch.object(c.sys.stdin, "isatty", return_value=True), \
             patch.object(c.sys.stdout, "isatty", return_value=True), \
             patch.object(c.getpass, "getpass", side_effect=[
                 "abc", "abc"]) as prompt:
            c.collect(fake, args, {"samba", "printer", "adguard"})
        self.assertEqual(prompt.call_count, 2)
        self.assertEqual(args.blocked, {})
        self.assertEqual(args.secrets, dict(linux="abc", samba="abc", printer="abc",
                                            adguard=("dadi", "abc")))

    def test_enter_preserves_existing_services(self):
        fake = Mock()
        fake.AGH.exists.return_value = True
        fake.AGH.is_file.return_value = False
        args = Args(user=None, saved_user=None, blocked={}, secrets={}, lpadmin=True)
        with patch.object(c, "profile", return_value={"user": "dadi"}), \
             patch.object(c, "ensure_account", return_value="dadi"), \
             patch.object(c.resource, "setrlimit"), \
             patch.object(c.sys.stdin, "isatty", return_value=True), \
             patch.object(c.sys.stdout, "isatty", return_value=True), \
             patch.object(c.getpass, "getpass", side_effect=[
                 ""]) as prompt:
            with patch.object(c, "samba_exists", return_value=True):
                c.collect(fake, args, {"samba", "printer", "adguard"})
        self.assertEqual(prompt.call_count, 1)
        self.assertEqual(args.blocked, {})
        self.assertEqual(args.secrets, {})

    def test_pam_is_local_and_repeatable(self):
        original = "@include common-auth\n@include common-account\n"
        policy = c.cups_policy(original)
        self.assertEqual(c.cups_policy(policy), policy)
        self.assertTrue(policy.endswith(original))
        self.assertIn("user != dadi", policy)
        self.assertIn("success=done default=die", policy)
        with self.assertRaises(ValueError):
            c.cups_policy("auth required pam_custom.so\n" + original)

    def test_failed_pam_restores_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pam = root / "cups"
            body = "@include common-auth\n@include common-account\n"
            pam.write_text(body)
            with patch.object(c, "ROOT", root / "secrets"), patch.object(
                c, "CUPS_PAM", pam), patch.object(app, "STATE", root / "backup"), patch.object(
                app, "trusted"), patch.object(c.sp, "run", side_effect=sp.TimeoutExpired("pamtester", 20)):
                with self.assertRaises(sp.TimeoutExpired):
                    c.set_cups(app, "dadi", "test")
                self.assertEqual(pam.read_text(), body)
                self.assertFalse((c.ROOT / "cups.passwd").exists())


class Media(unittest.TestCase):
    def test_stb_ext4(self):
        key = "e8e3e5a9-0b26-4473-9b70-98f94efcdd36"
        self.assertIn(key.upper(), drives.DEFAULTS)
        self.assertEqual(drives.merge(key + "\n").upper().count(key.upper()), 1)
        self.assertNotIn("42929EAC929EA3C7", drives.DEFAULTS)
        disk = drives.Device("/dev/sdb1", key.upper(), "ext4", True, False)
        self.assertEqual(drives.choose([disk], drives.DEFAULTS, set()), disk)

    def test_new_ids(self):
        data = drives.merge("# user\nUUID=abcd-1234\n")
        self.assertEqual(drives.merge(data), data)
        for key in ("DA4F-2BD3", "CEC6AE70C6AE590B", "78EC-E70F", "ABCD-1234"):
            self.assertIn(key, drives.registered(data))
        self.assertNotIn("623D-4739", data)

    def test_vanished_only(self):
        with patch.object(Path, "is_dir", return_value=True), patch.object(drives, "read", return_value="/dev/sdb1 8:17 ntfs3") as info, \
             patch.object(drives.os.path, "lexists", return_value=True) as exists, \
             patch.object(drives, "mounted", return_value=False), patch.object(drives.sp, "run") as run:
            self.assertFalse(drives.release_missing())
            exists.return_value = False
            info.return_value = "/dev/mmcblk2p2 179:2 ext4"
            self.assertFalse(drives.release_missing())
            run.assert_not_called()
            info.return_value = "/dev/sda1 8:1 vfat"
            self.assertTrue(drives.release_missing())
            run.assert_called_once_with(["umount", "--", "/mnt/External"], check=True, timeout=20)

    def test_adguard_delay(self):
        fake = Mock()
        fake.localdns.verify_adguard.side_effect = [ValueError("wait"), None]
        with patch.object(deploy.time, "sleep"):
            deploy.wait_adguard(fake)
        self.assertEqual(fake.localdns.verify_adguard.call_count, 2)


class Network(unittest.TestCase):
    def simulate(self, commands):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(__file__).with_name("preflight.sh").read_text()
            script = script.split('if [[ ${BASH_SOURCE')[0].replace("/etc/", tmp + "/")
            return sp.run(["bash", "-c", script + """
ip() { return 0; }
systemctl() { return 1; }
sleep() { :; }
timedatectl() { echo yes; }
""" + commands.replace("FILEPATH", tmp + "/resolv.conf")], capture_output=True, text=True)

    def test_new_resolver(self):
        result = self.simulate("""
resolve() { grep -qx 'nameserver 8.8.8.8' FILEPATH; }
network_ready
cat FILEPATH""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("nameserver"), 1)

    def test_managed_resolver_preserved(self):
        result = self.simulate("""
echo nameserver 127.0.0.1 > FILEPATH
resolve() { return 1; }
trap 'cat FILEPATH' EXIT
network_ready""")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "nameserver 127.0.0.1")

    def test_failed_dns_restores_link(self):
        result = self.simulate("""
ln -s absent FILEPATH
resolve() { return 1; }
trap 'readlink FILEPATH' EXIT
network_ready""")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stdout.endswith("absent\n"))

    def test_time_failure_stops(self):
        result = self.simulate("""
resolve() { return 0; }
timedatectl() { echo no; }
network_ready
echo UNREACHABLE""")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("UNREACHABLE", result.stdout)


class FreshInstall(unittest.TestCase):
    def test_fresh_runs_full_profile_from_terminal(self):
        script = Path(__file__).with_name("preflight.sh").read_text()
        script = script.replace("[[ $EUID -eq 0 ]] || exit 1", """
    network_ready() { echo ready; }
    apt-get() { echo "apt $*"; }
    git() { if [[ $1 == clone ]]; then mkdir Armbian-dadi; fi; echo "git $*"; }
    """).replace("exec bash ALL-AI", "echo ALL-AI")
        import base64
        data = base64.b64encode(script.encode()).decode()
        with tempfile.TemporaryDirectory() as tmp:
            # Simulate clone creating the directory without using the network.
            command = 'bash <(echo ' + data + ' | base64 -d) --fresh ' + 'a' * 40
            result = sp.run(["bash", "-c", command], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.splitlines()
            self.assertEqual(lines[0], "ready")
            self.assertIn("Error-Mode=any update", lines[1])
            self.assertIn("--branch ai/armbian-optimization", lines[3])
            self.assertEqual(lines[-1], "ALL-AI --install --independent-tailscale")


class InstallLimits(unittest.TestCase):
    def test_hg680p_capacity(self):
        mem = dict(MemTotal=803, MemAvailable=377, SwapFree=367)
        with patch.object(app.capacity, "memory", return_value=mem), patch.object(
                app.capacity.shutil, "disk_usage", return_value=Args(free=3753 * 2**20)):
            app.capacity.check(274 * 2**20)
            with self.assertRaisesRegex(ValueError, "perlu 640"):
                app.capacity.check(min_ram=640)
            mem["MemTotal"] = 1843
            with self.assertRaisesRegex(ValueError, "perlu 384"):
                app.capacity.check()
            mem.update(MemTotal=803, MemAvailable=320)
            app.capacity.check()
            mem["MemAvailable"] = 319
            with self.assertRaisesRegex(ValueError, "RAM 319 MiB tersedia, perlu 320"):
                app.capacity.check()

    def test_database_unit_query(self):
        with patch.object(app, "capture", return_value="nginx.service enabled") as query:
            self.assertFalse(app.database_units_present())
            for name in ("mariadb.service", "mysql.service", "mysqld@.service"):
                query.return_value = name + " disabled"
                self.assertTrue(app.database_units_present())
            query.return_value = ""
            with self.assertRaises(ValueError):
                app.database_units_present()
            query.side_effect = ValueError("systemctl gagal")
            with self.assertRaisesRegex(ValueError, "systemctl gagal"):
                app.database_units_present()
