"""Temporary Debian service policy for newly installed ALL-AI daemons only."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import tempfile

POLICY = Path("/usr/sbin/policy-rc.d")
KEY = "ALL_AI_APT_SESSION"
UNITS = {
    "unbound": ("unbound",),
    "adguard": ("nginx",),
    "nginx": ("nginx",),
    "nes": ("nginx",),
    "ariang": ("nginx",),
    "samba": ("smbd", "nmbd"),
    "printer": ("cups", "avahi-daemon", "p910nd"),
    "tailscale": ("tailscaled",),
}


@contextmanager
def hold(app, name):
    # Only suppress requests from this APT subprocess tree. An existing site
    # policy always takes precedence. Do not block stop requests or existing units.
    new = [u for u in UNITS.get(name, ()) if app.capture(
        "systemctl", "show", u + ".service", "-p", "LoadState", "--value",
        optional=True) == "not-found"]
    if not new or os.path.lexists(POLICY):
        if new:
            print("Kebijakan policy-rc.d lokal dipertahankan.")
        yield ()
        return
    token = secrets.token_hex(16)
    script = f"""#!/bin/sh
[ "${{ALL_AI_APT_SESSION:-}}" = "{token}" ] || exit 0
case "$1" in --quiet) shift ;; esac
case "${{1%.service}}" in
    {'|'.join(new)}) case "$2" in start|restart|try-restart|force-reload) exit 101 ;; esac ;;
esac
exit 0
"""
    previous = os.environ.get(KEY)
    with tempfile.TemporaryDirectory(dir=POLICY.parent) as tmp:
        ready = Path(tmp) / "policy"
        ready.write_text(script)
        ready.chmod(0o755)
        os.link(ready, POLICY)
        try:
            os.environ[KEY] = token
            yield tuple(new)
        finally:
            if previous is None:
                os.environ.pop(KEY, None)
            else:
                os.environ[KEY] = previous
            if os.path.lexists(POLICY) and os.path.samestat(ready.stat(), POLICY.lstat()):
                POLICY.unlink()
