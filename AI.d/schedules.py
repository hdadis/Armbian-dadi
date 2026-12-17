"""Consent-based migration of the exact original root cron job and known timers."""

from pathlib import Path
import re
import subprocess as sp
import tempfile

ROOT_CRON = Path("/var/spool/cron/crontabs/root")
TIMERS = ("ai-health.timer", "ai-refresh.timer", "ai-full-clean.timer")
KNOWN = {
    "clean-stb.timer",
    "cleanup-stb.timer",
    "all-ai-refresh.timer",
    "refresh.timer",
}
ORIGINAL = re.compile(
    rb"0[ \t]+\*/5[ \t]+\*[ \t]+\*[ \t]+\*[ \t]+/bin/bash[ \t]+/root/cleanup\.sh[ \t]+--auto[ \t]+>>[ \t]+/var/log/cleanup-stb\.log[ \t]+2>&1"
)


def migrate_lines(data):
    result = []
    for line in data.splitlines(keepends=True):
        if ORIGINAL.fullmatch(line.strip()):
            line = b"# ALL-AI nonaktif: " + line
        result.append(line)
    return b"".join(result)


def crontab(data=None):
    return sp.run(
        ["crontab", "-l" if data is None else "-"],
        input=data,
        check=True,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        timeout=10,
    ).stdout


def ctl(*args):
    sp.run(["systemctl", *args], check=True, timeout=30)


def state(app, name):
    active = app.capture("systemctl", "is-active", name, optional=True)
    enabled = app.capture("systemctl", "is-enabled", name, optional=True)
    app.need(
        active in ("active", "inactive", "failed")
        and enabled in ("enabled", "disabled"),
        "Periksa status timer sebelum migrasi: " + name,
    )
    return active == "active", enabled == "enabled"


def restore(name, old):
    running, enabled = old
    ctl("enable" if enabled else "disable", name)
    ctl("start" if running else "stop", name)


def activate(app, migrate=None):
    r = app.refresh
    states = {name: state(app, name) for name in TIMERS}
    # One fresh snapshot after package installation, shared by validation and
    # activation until the first write. Never cache across schedule changes.
    timers = r.legacy_timers()
    cron = set(r.legacy_cron())
    app.need(
        not cron - {ROOT_CRON} and not timers - KNOWN,
        "Jadwal kustom terdeteksi. Periksa cron/timer secara manual. Timer baru tidak diaktifkan.",
    )
    old = crontab() if cron else b""
    new = migrate_lines(old)
    app.need(not cron or new != old, "Pola crontab root tidak dikenal. Periksa manual.")
    states.update((name, state(app, name)) for name in sorted(timers))
    if not cron and not timers and all(v == (True, True) for v in states.values()):
        print("Semua timer sudah aktif.")
        return
    if cron or timers:
        print(
            "Akan nonaktifkan jadwal lama:",
            "crontab root cleanup.sh --auto" if cron else "",
            *sorted(timers),
        )
        if migrate is False:
            raise ValueError("Migrasi jadwal lama belum disetujui")
        if migrate is None and not app.credentials.yes(
            "Cadangkan jadwal dan migrasikan ke timer ALL-AI?"
        ):
            print("Migrasi ditolak. Jadwal lama dipertahankan.")
            return
    if cron or timers:
        app.trusted(app.STATE)
        app.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        backup = Path(tempfile.mkdtemp(dir=app.STATE, prefix="schedule-"))
        if cron:
            app.atomic(backup / "root.crontab", old, 0o600)
        app.atomic(
            backup / "timers.txt",
            "".join(
                f"{name} active={running} enabled={enabled}\n"
                for name, (running, enabled) in states.items()
            ).encode(),
            0o600,
        )
        print("Cadangan jadwal", backup, flush=True)
    changed = []
    writing = False
    try:
        if cron:
            app.need(crontab() == old, "Crontab berubah, ulangi pemeriksaan")
            writing = True
            crontab(new)
            app.need(crontab() == new, "Verifikasi crontab gagal")
        for name in sorted(timers):
            app.need(state(app, name) == states[name], "Status timer lama berubah")
            changed.append(name)
            ctl("disable", "--now", name)
        if writing or changed:
            app.need(not r.duplicate(), "Jadwal lain masih ada")
        for name in TIMERS:
            if states[name] != (True, True):
                changed.append(name)
                ctl("enable", "--now", name)
            app.need(state(app, name) == (True, True), "Aktivasi gagal: " + name)
        app.need(not r.duplicate(), "Jadwal lain muncul selama aktivasi")
    except BaseException:
        failures = []
        for name in reversed(changed):
            try:
                restore(name, states[name])
            except Exception:
                failures.append(name)
        if writing:
            try:
                current = crontab()
                if current == new:
                    crontab(old)
                app.need(crontab() == old, "Crontab berubah")
            except Exception:
                failures.append("crontab")
        if failures:
            print("Periksa pemulihan manual:", *failures)
        raise
    print("Aktif:", " ".join(TIMERS))
