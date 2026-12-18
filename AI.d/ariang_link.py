"""Generate a private AriaNg Command API link for the local operator."""
import base64
from http.client import HTTPConnection, HTTPException
import ipaddress
import json
from pathlib import Path
import re
import resource
import sys

SITE = Path("/etc/nginx/conf.d/all-ai-ariang.conf")
INDEX_SHA = "473a95edb87511849294ad3afeea11255ac01d2e82fe2082a5c393ae90430689"


def endpoint(app, raw):
    hosts = re.findall(r"^    listen ([0-9.]+):6880;$", raw, re.M)
    networks = re.findall(r"^    allow ([0-9.]+/[0-9]+);$", raw, re.M)
    if len(hosts) == 2 and len(networks) == 1:
        host = str(ipaddress.IPv4Address(hosts[1]))
        expected = app.ariang_body(host, networks[0])
    elif hosts == ["127.0.0.1"]:
        host = hosts[0]
        expected = app.ariang_body(host)
    else:
        raise ValueError("Periksa konfigurasi AriaNg port 6880")
    app.need(expected == raw, "Konfigurasi Nginx kustom. Tautan otomatis dibatalkan.")
    return app.local_address(host)


def check(app, host, secret):
    # Use the same listener, UI and JSON-RPC route as the browser. No redirects,
    # proxies from the environment, secrets in argv or raw server error output.
    conn = HTTPConnection(host, 6880, timeout=6)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        app.need(response.status == 200 and
                 app.digest(response.read(16 * 2**20)) == INDEX_SHA,
                 "UI AriaNg belum sesuai. Periksa Nginx dan --install ariang.")
        request = dict(jsonrpc="2.0", id="check", method="aria2.getVersion",
                       params=["token:" + secret])
        conn.request("POST", "/jsonrpc", json.dumps(request),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        app.need(response.status == 200, "Periksa proxy AriaNg dan layanan ai-aria2.")
        data = json.loads(response.read(65536))
        app.need(isinstance(data, dict) and data.get("id") == "check"
                 and isinstance(data.get("result"), dict) and data["result"].get("version"),
                 "RPC ditolak. Periksa token aktif dan layanan ai-aria2.")
    except (OSError, HTTPException, json.JSONDecodeError, UnicodeError):
        raise ValueError("Koneksi AriaNg gagal. Periksa nginx dan ai-aria2.") from None
    finally:
        conn.close()


def generate(app):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    app.trusted(SITE.parent)
    raw = app.current(SITE)
    app.need(raw, "Pasang modul ariang dahulu")
    host = endpoint(app, raw.decode())
    config = app.credentials.private(app, "aria.conf") or b""
    match = re.fullmatch(rb"rpc-secret=([A-Za-z0-9_-]{32,256})\n?", config)
    app.need(match, "Periksa /etc/all-ai/aria.conf melalui --credentials")
    check(app, host, match[1].decode("ascii"))
    encoded = base64.urlsafe_b64encode(match[1]).decode("ascii")
    return (f"http://{host}:6880/#!/settings/rpc/set?protocol=http&host={host}"
            f"&port=6880&interface=jsonrpc&secret={encoded}")


def after_install(app, results):
    """Never send a credential to redirected installer output or change its exit status."""
    if results.get("ariang") != "selesai" or results.get("downloader", "selesai") != "selesai":
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Tautan AriaNg disembunyikan. Gunakan sudo bash ALL-AI --ariang-link di terminal pribadi.")
        return
    try:
        url = generate(app)
    except Exception:
        # Upstream errors may contain sensitive response content.
        print("AriaNg belum terhubung. Periksa nginx dan ai-aria2, lalu coba sudo bash ALL-AI --ariang-link.")
        return
    print("\nAriaNg • RPC terverifikasi. Buka tautan pribadi ini sekali di browser.")
    print("Jangan bagikan tautan atau screenshot karena berisi token RPC.")
    print(url, flush=True)
