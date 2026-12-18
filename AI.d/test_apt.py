"""Offline Jammy dependency plans and both HG680P profiles. No dpkg writes."""

from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import yaml
import apt_guard
import apt_policy as policy
import capacity
import installer as app

MIB = capacity.MIB
ORIGIN = "Ubuntu:22.04/jammy-updates, Ubuntu:22.04/jammy-security [arm64]"
OLD = {
    "python3.10": ("3.10.4-3", "3.10.12-1~22.04.19"),
    "libexpat1": ("2.4.7-1", "2.4.7-1ubuntu0.13"),
    "gcc-12-base": ("12-20220319-1ubuntu1", "12.3.0-1ubuntu1~22.04.5"),
    "libstdc++6": ("12-20220319-1ubuntu1", "12.3.0-1ubuntu1~22.04.5"),
    "libx11-6": ("2:1.7.5-1", "2:1.7.5-1ubuntu0.4"),
    "libcairo2": ("1.16.0-5ubuntu2", "1.16.0-5ubuntu2.1"),
}
PLAN = "\n".join(
    [f"Inst {name} [{old}] ({new} {ORIGIN}) []" for name, (old, new) in OLD.items()]
    + ["Inst hplip (1 jammy [arm64])", "Conf hplip (1 jammy [arm64])"]
)
# A compact synthetic dependency graph, with real version pairs from Jammy ARM64.
REQUIRES = {
    "hplip": "python3.10 (>= 3.10.6), libgomp1, libx11-6 (= 2:1.7.5-1ubuntu0.4), libcairo2 (= 1.16.0-5ubuntu2.1)",
    "python3.10": "libexpat1 (>= 2.4.7-1ubuntu0.12)",
    "libgomp1": "gcc-12-base (= 12.3.0-1ubuntu1~22.04.5)",
    "libstdc++6": "gcc-12-base (= 12.3.0-1ubuntu1~22.04.5)",
}
PLAN += "\nInst libgomp1 (2 jammy [arm64])"


def metadata(name, version):
    return f"Package: {name}\nVersion: {version}\nInstalled-Size: 2048\nSize: {MIB}\nDepends: {REQUIRES.get(name,'')}\n"


class Policy(unittest.TestCase):
    def test_guard_noexec_and_protocol_v2(self):
        # Prefer a real noexec mount. The script also lacks execute bits on CI.
        runtime = Path("/run/lock")
        noexec = (
            runtime.is_dir()
            and os.access(runtime, os.W_OK | os.X_OK)
            and os.statvfs(runtime).f_flag & os.ST_NOEXEC
        )
        with tempfile.TemporaryDirectory(
            dir=runtime if noexec else None, prefix="apt test "
        ) as folder, patch.object(policy, "RUNTIME", folder):
            with policy.guard({"lib": ["1", "2"]}) as options:
                command = options[1].removeprefix("DPkg::Pre-Install-Pkgs::=")
                python, flags, script = shlex.split(command)
                self.assertEqual((python, flags), ("/usr/bin/python3", "-IB"))
                self.assertFalse(Path(script).stat().st_mode & 0o111)
                self.assertIn(f"DPkg::Tools::Options::{python}::Version=2", options)
                stream = "VERSION 2\noption=value\n\nlib 1 < 2 /cache/lib.deb\n"
                for data, accepted in (
                    (stream, True),
                    (stream.replace("VERSION 2", "VERSION 1"), False),
                    (stream.replace("< 2", "< 3"), False),
                    (stream.replace("/cache/lib.deb", "**REMOVE**"), False),
                ):
                    result = subprocess.run(
                        ["/bin/sh", "-c", command],
                        text=True,
                        input=data,
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(
                        result.returncode, 0 if accepted else 1, result.stderr
                    )
            self.assertFalse(list(Path(folder).iterdir()))

    def test_protected_including_new_and_configure(self):
        for name in (
            "linux-image-current-meson64",
            "linux-dtb-edge-meson64",
            "linux-u-boot-hg680p-current",
            "u-boot-tools",
            "armbian-bsp-cli-hg680p",
            "armbian-config",
            "armbian-firmware",
            "firmware-amlogic",
            "flash-kernel",
            "grub-common",
            "initramfs-tools",
            "dtb-amlogic",
            "libreoffice-core",
        ):
            for verb in ("Inst", "Conf"):
                with self.subTest(name=name, verb=verb), self.assertRaisesRegex(
                    ValueError, "dilindungi"
                ):
                    policy.parse(f"{verb} {name}:arm64 (2 jammy [arm64])", [name])

    def test_downgrade_and_equal_version(self):
        for old, new in [("2:1", "1:10"), ("1", "1~rc1"), ("3", "3")]:
            with self.assertRaisesRegex(ValueError, "Downgrade"):
                policy.parse(f"Inst libfoo [{old}] ({new} {ORIGIN})", [])

    def test_removal_malformed_wrong_source(self):
        for action in (
            "Remv x [1]",
            "Purg x",
            "Inst broken [1]",
            "Inst x [1] (2 third:jammy-security [arm64])",
            "Inst x [1] (2 Ubuntu:22.04/jammy-backports [arm64])",
            "Inst y (1 jammy [armhf])",
            "Conf other (1 jammy [arm64])",
        ):
            with self.subTest(action=action), self.assertRaises(ValueError):
                policy.parse(action, [])

    def test_explicit_upgrade_is_not_a_dependency(self):
        with self.assertRaisesRegex(ValueError, "di luar"):
            policy.parse(f"Inst libfoo [1] (2 {ORIGIN})", ["libfoo"])

    def test_unrelated_or_already_satisfied_rejected(self):
        changes = {"lib": ["1", "2"], "new": ["-", "1"]}
        for rule in ("other", "lib", "lib (>= 1)", "lib (>= 3)"):
            with self.assertRaisesRegex(ValueError, "tidak terbukti"):
                policy.justify(changes, ["new"], {"new": [("Depends", rule)]})
        for kind, rule in (("Breaks", "lib (<< 2)"), ("Pre-Depends", "lib (>= 2)")):
            policy.justify(changes, ["new"], {"new": [(kind, rule)]})

    def test_hook_real_apt_format_and_drift(self):
        actual = "VERSION 2\noption=value\n\nlib 1 < 2 /cache/lib_2.deb\nlib 1 < 2 **CONFIGURE**\nnew - < 1 /cache/new_1.deb\n"
        expected = {"lib": ["1", "2"], "new": ["-", "1"]}
        apt_guard.verify(io.StringIO(actual), expected)
        for stream in (
            actual.replace("VERSION 2", "VERSION 1"),
            actual.replace("< 2", "< 3"),
            actual.replace("lib 1", "lib 0"),
            actual.replace("**CONFIGURE**", "**REMOVE**"),
            actual.replace("new -", "other -"),
            actual.split("new -")[0],
            actual + "kernel - < 1 /other.deb\n",
        ):
            with self.assertRaises(ValueError):
                apt_guard.verify(io.StringIO(stream), expected)


class Execution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mem = {"MemTotal": 803, "MemAvailable": 576, "SwapFree": 900}
        self.disk = SimpleNamespace(free=4263 * MIB)
        self.installed = False
        self.report = PLAN
        self.runs = []
        self.prompt = Mock(return_value=True)
        self.output = io.StringIO()
        for obj, key, value in (
            (policy, "RUNTIME", tmp.name),
            (app.credentials, "yes", self.prompt),
            (app, "installed", lambda name: self.installed or name != "hplip"),
            (app, "run", self.execute),
            (app, "capture", self.capture),
            (capacity, "memory", lambda: self.mem),
            (capacity.shutil, "disk_usage", lambda path: self.disk),
        ):
            p = patch.object(obj, key, value)
            p.start()
            self.addCleanup(p.stop)

    def capture(self, *cmd):
        if cmd[:2] == ("apt-get", "-s"):
            return self.report
        self.assertEqual(cmd[:2], ("apt-cache", "show"))
        return "\n".join(metadata(*p.split("=", 1)) for p in cmd[2:])

    def execute(self, *cmd):
        self.runs.append(cmd)
        self.assertEqual(cmd[:2], ("apt-get", "-y"))
        self.assertEqual(cmd[cmd.index("install") + 1 :], ("hplip",))
        self.assertIn("--no-remove", cmd)
        self.assertIn("--no-upgrade", cmd)
        self.assertIn("APT::Get::allow-Downgrades=false", cmd)
        self.assertNotIn("upgrade", cmd)
        self.assertNotIn("full-upgrade", cmd)
        self.assertTrue(next(self.root.glob("all-ai-apt-*/check")).is_file())
        self.installed = True

    def install(self, apply=True, budget_only=False):
        with redirect_stdout(self.output):
            app.apt({"printer"}, apply, set(), budget_only=budget_only)

    def test_dry_run_and_preflight_list_all_versions(self):
        for budget_only in (False, True):
            self.install(False, budget_only)
        self.prompt.assert_not_called()
        self.assertFalse(self.runs)
        self.assertFalse(list(self.root.iterdir()))
        for name, (old, new) in OLD.items():
            self.assertIn(f"{name}  {old} → {new}", self.output.getvalue())
        self.assertIn("anggaran 1048 MiB", self.output.getvalue())

    def test_automatic_validates_without_repeating_consent(self):
        with redirect_stdout(self.output):
            self.report += "\nRemv old-package [1]\n"
            with self.assertRaises(ValueError):
                app.apt({"printer"}, True, set(), automatic=True)
            self.assertFalse(self.runs)
            self.report = PLAN
            app.apt({"printer"}, True, set(), automatic=True)
        self.assertEqual(len(self.runs), 1)
        self.prompt.assert_not_called()
        self.assertIn("→", self.output.getvalue())

    def test_user_must_approve(self):
        self.prompt.return_value = False
        with self.assertRaisesRegex(ValueError, "tidak disetujui"):
            self.install()
        self.assertFalse(self.runs)
        self.assertFalse(list(self.root.iterdir()))

    def test_approved_narrow_install_then_idempotent(self):
        self.install()
        self.install()
        self.assertEqual(len(self.runs), 1)
        self.prompt.assert_called_once()
        self.assertFalse(list(self.root.iterdir()))

    def test_changed_plan_after_consent(self):
        def change(_):
            self.report = PLAN.replace("hplip (1", "hplip (2")
            return True

        self.prompt.side_effect = change
        with self.assertRaisesRegex(ValueError, "berubah"):
            self.install()
        self.assertFalse(self.runs)

    def test_ram_and_disk_drop_after_consent(self):
        for ram, disk in [(319, 4263), (576, 1047)]:
            self.mem["MemAvailable"] = 576
            self.disk.free = 4263 * MIB

            def pressure(_):
                self.mem["MemAvailable"] = ram
                self.disk.free = disk * MIB
                return True

            self.prompt.side_effect = pressure
            with self.assertRaisesRegex(ValueError, "Tunda tahap"):
                self.install()
            self.assertFalse(self.runs)

    def test_no_consent_forbidden_plan(self):
        for line in (
            "Remv hplip",
            "Inst linux-image-generic (5 jammy [arm64])",
            f"Inst other [1] (2 {ORIGIN})",
        ):
            self.report = PLAN + "\n" + line
            with self.assertRaises(ValueError):
                self.install()
        self.prompt.assert_not_called()
        self.assertFalse(self.runs)


class Profiles(unittest.TestCase):
    def test_profile_by_total_ignores_swap_and_current_load(self):
        for total, profile in [
            (803, capacity.SMALL),
            (1024, capacity.SMALL),
            (1843, capacity.STANDARD),
            (2048, capacity.STANDARD),
            (3900, capacity.LARGE),
        ]:
            for available in (200, 576):
                self.assertEqual(
                    capacity.profile(
                        dict(MemTotal=total, MemAvailable=available, SwapTotal=950)
                    ),
                    profile,
                )

    def test_preserve_custom_settings(self):
        with patch.object(capacity, "memory", return_value={"MemTotal": 803}):
            for size in (0, 1234, 4 * MIB):
                raw = f"dns:\n  cache_size: {size}\n  upstream_dns: [8.8.8.8]\n"
                self.assertEqual(
                    yaml.safe_load(app.dns_config(raw, False))["dns"]["cache_size"],
                    size,
                )
                self.assertEqual(
                    yaml.safe_load(app.dns_config(raw, False, reduce_cache=True))[
                        "dns"
                    ]["cache_size"],
                    min(size, MIB),
                )
            self.assertEqual(
                app.nginx_workers("worker_processes 4;", 1), "worker_processes 4;"
            )

    def test_generated_settings_and_apt_batches(self):
        for total, workers, connections, cache, batch in [
            (803, 1, 2, 1, 48),
            (1843, 2, 4, 2, 128),
        ]:
            with patch.object(capacity, "memory", return_value={"MemTotal": total}):
                p = capacity.profile()
                self.assertEqual(p.samba, connections)
                raw = "dns:\n  upstream_dns: [8.8.8.8]\n"
                self.assertEqual(
                    yaml.safe_load(app.dns_config(raw, False))["dns"]["cache_size"],
                    cache * MIB,
                )
                ub = p.unbound((app.HERE / "unbound.conf").read_bytes()).decode()
                self.assertIn("port: 5335", ub)
                self.assertIn(f"msg-cache-size: {cache}m", ub)
                self.assertIn(f"rrset-cache-size: {2*cache}m", ub)
                self.assertIn(f"num-queries-per-thread: {64*cache}", ub)
                self.assertIn(
                    f"--disk-cache={2*cache}M",
                    p.downloader((app.HERE / "download").read_bytes()).decode(),
                )
                self.assertEqual(
                    app.nginx_workers("worker_processes auto;", p.nginx),
                    f"worker_processes {workers};",
                )
                calls = []

                def capture(*args):
                    calls.append(len(args) - 2)
                    return "\n".join(metadata(*spec.split("=")) for spec in args[2:])

                capacity.package_sizes(
                    "\n".join(f"Inst p{i} (1 jammy)" for i in range(129)), capture
                )
                self.assertEqual(max(calls), batch)


if __name__ == "__main__":
    unittest.main()
