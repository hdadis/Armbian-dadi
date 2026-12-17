"""Authorize a narrow APT install and verify the actual transaction under APT's lock."""

from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

RUNTIME = "/run"
PROTECTED = re.compile(
    r"^(?:armbian|linux-|linux$|u-?boot|grub|flash-kernel|initramfs-tools|"
    r"systemd-boot|shim-|ophub|meson64-|libreoffice)|"
    r"(?:^|-)(?:dtbs?|bootloader|u-?boot|firmware|armbian|bsp|kernel|microcode)(?:-|$)"
)
ORIGIN = re.compile(r"Ubuntu:22\.04/jammy-(?:security|updates)")
ACTION = re.compile(r"^(Inst|Conf|Remv|Purg)\s+(\S+)(.*)$")
VERSION = re.compile(r" (?:\[([^\]]+)\] )?\(([^ )]+)(?: ([^)]*))?\)(?: \[[^\n]*)?$")


@lru_cache(maxsize=512)
def compare(left, op, right):
    result = subprocess.run(["dpkg", "--compare-versions", left, op, right])
    if result.returncode not in (0, 1):
        raise ValueError("Versi Debian tidak valid")
    return result.returncode == 0


def actions(report):
    return [line for line in report.splitlines() if ACTION.match(line)]


def parse(report, missing):
    """Only explicitly requested missing packages may be install targets."""
    changes = {}
    for line in actions(report):
        verb, qualified, details = ACTION.fullmatch(line).groups()
        name, _, arch = qualified.partition(":")
        if verb in ("Remv", "Purg"):
            raise ValueError("Penghapusan paket ditolak: " + name)
        if PROTECTED.search(name):
            raise ValueError("Paket sistem dilindungi: " + name)
        match = VERSION.fullmatch(details)
        if not match or arch not in ("", "arm64", "all"):
            raise ValueError("Periksa rencana APT: " + line)
        old, new, source = match.groups()
        arch_tag = re.search(r"\[([^\]]+)\]$", source or "")
        if arch_tag and arch_tag[1] not in ("arm64", "all"):
            raise ValueError("Arsitektur paket APT tidak sesuai: " + line)
        if verb == "Conf":
            if name not in changes and name in missing:
                changes[name] = [new, new]
            if name not in changes or changes[name][1] != new:
                raise ValueError("Konfigurasi APT tertunda di luar rencana: " + name)
            continue
        if name in changes:
            raise ValueError("Paket APT ganda: " + name)
        if old:
            if not compare(old, "lt", new):
                raise ValueError(
                    f"Downgrade atau pemasangan ulang ditolak: {name} {old} → {new}"
                )
            origins = re.sub(r" \[(?:arm64|all)\]$", "", source or "").split(", ")
            if name in missing or not all(ORIGIN.fullmatch(o) for o in origins):
                raise ValueError(
                    "Pembaruan di luar dependensi Jammy Updates/Security: " + name
                )
        changes[name] = [old or "-", new]
    return changes


def updates(changes):
    return {
        name: pair for name, pair in changes.items() if pair[0] not in ("-", pair[1])
    }


def justify(changes, missing, metadata):
    """Follow required relations, including exact-version reverse dependencies."""
    upgrading = updates(changes)
    if not upgrading:
        return
    edges = {name: set() for name in changes}
    for name, relations in metadata.items():
        for kind, value in relations:
            for item in re.split(r"[,|]", value):
                m = re.fullmatch(
                    r"\s*([\w.+-]+)(?::[\w-]+)?(?:\s*\((\S+) ([^)]+)\))?\s*", item
                )
                if not m or m[1] not in edges:
                    continue
                dep, op, version = m.groups()
                conflict = kind in ("Breaks", "Conflicts")
                if dep not in upgrading:
                    if not conflict:
                        edges[name].add(dep)
                    continue
                if not op:
                    continue
                old, new = upgrading[dep]
                if (
                    compare(old, op, version) == conflict
                    and compare(new, op, version) != conflict
                ):
                    edges[name].add(dep)
                    if op == "=" and not conflict and name in upgrading:
                        # A library already installed may have to follow its ABI package.
                        edges[dep].add(name)
    seen = set(missing) & edges.keys()
    todo = list(seen)
    while todo:
        extra = edges[todo.pop()] - seen
        seen.update(extra)
        todo.extend(extra)
    unknown = upgrading.keys() - seen
    if unknown:
        raise ValueError(
            "Dependensi pembaruan tidak terbukti: " + ", ".join(sorted(unknown))
        )


def approve(changes, apply, yes):
    pending = updates(changes)
    if not pending:
        return
    print("Dependensi yang perlu diperbarui (lama → baru)")
    for name, (old, new) in sorted(pending.items()):
        print(f"  {name}  {old} → {new}")
    if apply and not yes(
        "Setujui pembaruan dependensi di atas untuk tahap ini? Rollback file tidak memulihkan paket."
    ):
        raise ValueError("Pembaruan dependensi tidak disetujui. Tahap tidak dipasang.")


@contextmanager
def guard(changes):
    # apt-get invokes the hook with its final plan before the first dpkg action.
    with tempfile.TemporaryDirectory(prefix="all-ai-apt-", dir=RUNTIME) as folder:
        hook = Path(folder) / "check"
        hook.write_bytes(Path(__file__).with_name("apt_guard.py").read_bytes())
        hook.chmod(0o600)
        (hook.parent / "expected").write_text(json.dumps(changes))
        # /run can be noexec. APT looks up the protocol by the first command word.
        python = "/usr/bin/python3"
        yield [
            "-o",
            f"DPkg::Pre-Install-Pkgs::={python} -IB {shlex.quote(str(hook))}",
            "-o",
            f"DPkg::Tools::Options::{python}::Version=2",
        ]
