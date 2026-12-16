"""Read-only companion. No shell, network inventory or arbitrary commands."""

import json
import os
from pathlib import Path
import shutil
import time
import urllib.request
import urllib.parse


def authorized(message, owner):
    chat = message.get("chat", {})
    return (
        chat.get("type") == "private"
        and chat.get("id") == owner
        and message.get("from", {}).get("id") == owner
        and message.get("text") in ("/start", "/status")
    )


def refresh_alerts(path=Path("/run/all-ai-refresh.json")):
    try:
        if path.is_symlink() or path.stat().st_uid != 0:
            return ()
        status = json.loads(path.read_text())
        if status["notify"] and isinstance(status["alerts"], list):
            return tuple(status["alerts"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ()


def main():
    creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
    token = (creds / "token").read_text().strip()
    owner = int((creds / "owner").read_text())
    if owner <= 0 or not token:
        raise SystemExit(1)

    def api(method, **params):
        data = urllib.parse.urlencode(params).encode()
        with urllib.request.urlopen(
            "https://api.telegram.org/bot" + token + "/" + method, data=data, timeout=45
        ) as result:
            return json.load(result)["result"]

    offset = 0
    previous = ()
    next_check = 0
    while True:
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + 300
            alerts = refresh_alerts()
            if alerts and alerts != previous:
                api("sendMessage", chat_id=owner, text="REFRESH\n" + "\n".join(alerts))
            previous = alerts
        for update in api(
            "getUpdates", timeout=30, offset=offset, allowed_updates='["message"]'
        ):
            offset = update["update_id"] + 1
            if authorized(update.get("message", {}), owner):
                free = shutil.disk_usage("/").free / 2**30
                api(
                    "sendMessage",
                    chat_id=owner,
                    text=f"Load {os.getloadavg()[0]:.2f}, root free {free:.1f} GiB",
                )
                time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Even an HTTP exception can include the token.
        raise SystemExit(
            "Polling gagal, periksa koneksi dan kredensial lokal"
        ) from None
