"""Local listen sockets and DNS installation safeguards for Jammy."""

from dataclasses import dataclass
import ipaddress
from pathlib import Path
import re

BOTH = ("tcp", "udp")
LOOP = "127.0.0.1"
FRAGMENT = Path("/etc/unbound/unbound.conf.d/all-ai.conf")
DEFAULTS = Path("/etc/default/unbound")
GUARD = Path("/etc/systemd/system/unbound.service.d/all-ai.conf")


def address(value):
    if value == "*":
        return value
    ip = ipaddress.ip_address(value.split("%")[0].strip("[]"))
    return str(getattr(ip, "ipv4_mapped", None) or ip)


def overlaps(left, right):
    # ss may report a dual-stack wildcard as * or [::]. Fail closed.
    return (
        left == right
        or "*" in (left, right)
        or "::" in (left, right)
        or ("0.0.0.0" in (left, right) and ":" not in left + right)
    )


@dataclass(frozen=True)
class Socket:
    proto: str
    host: str
    port: int
    owners: frozenset

    def __str__(self):
        owner = ",".join(sorted(self.owners)) or "pemilik tidak diketahui"
        return f"{self.proto} [{self.host}]:{self.port} ({owner})"


class Listeners(set):
    def __init__(self, output):
        self.rows = []
        for line in output.splitlines():
            fields = line.split(None, 6)
            if not fields or fields[0] not in BOTH:
                continue
            host, port = fields[4].rsplit(":", 1)
            owners = re.findall(
                r'\("([^"]+)",pid=', fields[6] if len(fields) > 6 else ""
            )
            self.rows.append(
                Socket(fields[0], address(host), int(port), frozenset(owners))
            )
        super().__init__(s.port for s in self.rows)


def check(busy, host, port, protocols=BOTH, owner=None):
    if port not in busy:
        return
    if not isinstance(busy, Listeners):
        raise ValueError(f"Port {port} terpakai, detail socket tidak tersedia")
    host = address(host)
    for s in busy.rows:
        if s.port != port or s.proto not in protocols or not overlaps(host, s.host):
            continue
        if owner and s.owners == {owner} and (host == s.host or owner == "AdGuardHome"):
            continue
        raise ValueError(f"Konflik [{host}]:{port} dengan {s}")


def tcp_busy(busy, port):
    if isinstance(busy, Listeners):
        return any(row.proto == "tcp" and row.port == port for row in busy.rows)
    return port in busy


def check_unbound(busy):
    check(busy, LOOP, 5335, BOTH, "unbound" if FRAGMENT.is_file() else None)


def system_dns(app):
    app.need(
        app.capture(
            "timeout", "12", "getent", "ahostsv4", "example.org", optional=True
        ),
        "DNS sistem gagal. Periksa konektivitas dan resolver sebelum melanjutkan.",
    )


def effective(app):
    for key, expected in (("port", "5335"), ("interface", LOOP)):
        actual = app.capture("unbound-checkconf", "-o", key)
        app.need(actual == expected, f"Unbound {key} harus {expected}")


def protect(app, plan=None):
    # Jammy's package-helper would advertise 127.0.0.1:53 via resolvconf.
    defaults = app.current(DEFAULTS)
    if defaults is None:
        app.need(plan is not None, "Opsi resolvconf Unbound hilang")
        app.need(
            app.capture("systemctl", "is-active", "unbound-resolvconf", optional=True)
            != "active",
            "unbound-resolvconf aktif. Tinjau migrasi DNS lokal terlebih dahulu.",
        )
        plan.add(DEFAULTS, "RESOLVCONF=false\n")
    else:
        lines = [
            s.strip()
            for s in defaults.decode().splitlines()
            if s.strip() and not s.lstrip().startswith("#")
        ]
        app.need(
            lines == ["RESOLVCONF=false"],
            f"Tinjau opsi kustom di {DEFAULTS}. Perlu RESOLVCONF=false tanpa override daemon.",
        )


def install_package(app, busy, install):
    """Stage port 5335 before dpkg's restart, including --prepare and retries."""
    app.need(
        app.capture("systemctl", "is-active", "unbound", optional=True) != "active",
        "Unbound lama aktif tanpa paket lengkap. Tinjau migrasi dahulu.",
    )
    main = FRAGMENT.parent.parent / "unbound.conf"
    if main.exists():
        app.need(
            re.search(
                r'(?m)^\s*include(?:-toplevel)?:\s*"/etc/unbound/unbound\.conf\.d/\*\.conf"\s*(?:#.*)?$',
                main.read_text(),
            ),
            f"Tinjau {main}. Fragmen port 5335 harus disertakan sebelum pemasangan.",
        )
    system_dns(app)
    plan = app.Plan()
    guard = app.Plan()
    protect(app, guard)
    app.unbound_plan(plan, busy)
    # Keep this guard on partial installs and rollback. Never boot on port 53.
    guard.add(GUARD, (app.HERE / "unbound-guard.conf").read_bytes())
    guard.commit()
    tx = plan.commit()
    try:
        install()
        protect(app)
        if app.capture("systemctl", "is-active", "unbound", optional=True) == "active":
            app.deploy.verify_unbound(app)
        else:
            effective(app)
            system_dns(app)
    except BaseException:
        if app.capture("systemctl", "is-active", "unbound", optional=True) in (
            "active",
            "activating",
            "reloading",
        ):
            app.run("systemctl", "stop", "unbound")
        if tx:
            app.rollback(tx)
        system_dns(app)
        raise


def endpoints(raw):
    import yaml

    dns = yaml.safe_load(raw)["dns"]
    port = dns.get("port", 53)
    hosts = dns.get("bind_hosts") or ["0.0.0.0"]
    if (
        type(port) is not int
        or not 1 <= port <= 65535
        or not isinstance(hosts, list)
        or "bind_host" in dns
    ):
        raise ValueError("Tinjau bind_hosts dan port DNS AdGuard")
    return [address(h) for h in hosts], port


def adguard(raw, busy, replacement=None):
    hosts, port = endpoints(raw)
    result = []
    for host in hosts:
        if host in ("*", "0.0.0.0", "::") and replacement:
            host = replacement
        check(busy, host, port, BOTH, "AdGuardHome")
        if host not in result:
            result.append(host)
    return result if result != hosts else None


RESOLV = Path("/etc/resolv.conf")


def fallback(app, unit):
    """Do not take down the host's only configured resolver for migration."""
    busy = app.listeners()
    serving = [row.host for row in busy.rows if row.port == 53 and unit in row.owners]
    if not serving and not any(row.port == 53 and not row.owners for row in busy.rows):
        return
    serving.extend(row.host for row in busy.rows if row.port == 53 and not row.owners)
    for line in RESOLV.read_text().splitlines():
        words = line.split()
        if len(words) < 2 or words[0] != "nameserver":
            continue
        server = address(words[1])
        if server == "*":
            continue
        if any(overlaps(server, h) for h in serving):
            # A wildcard serves only local destinations, not a remote DNS server.
            if (
                any(h == server for h in serving)
                or ipaddress.ip_address(server).is_loopback
            ):
                continue
            if app.capture("ip", "route", "get", server).startswith("local "):
                continue
        if app.dns_query(server, 53, "+notcp"):
            return
    raise ValueError(f"Siapkan DNS cadangan yang berfungsi sebelum menghentikan {unit}")


def verify_adguard(app):
    hosts, port = endpoints(app.AGH.read_text())
    for host in hosts:
        target = {"*": LOOP, "0.0.0.0": LOOP, "::": "::1"}.get(host, host)
        app.need(
            app.dns_ready(target, port), f"Tes DNS AdGuard [{target}]:{port} gagal"
        )
    system_dns(app)
