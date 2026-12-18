"""Offline tests with ephemeral credentials and a local HTTP server."""
import base64
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import secrets
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import installer as app
import ariang_link as link


class Pairing(unittest.TestCase):
    def test_link(self):
        token = secrets.token_hex(32)
        host = "192.168.18.20"
        raw = app.ariang_body(host, "192.168.18.0/24")
        with patch.object(app, "trusted"), patch.object(app, "current", return_value=raw.encode()), \
             patch.object(app, "local_address", return_value=host), patch.object(link.resource, "setrlimit"), \
             patch.object(app.credentials, "private", return_value=("rpc-secret=" + token + "\n").encode()), \
             patch.object(link, "check") as check:
            result = urlsplit(link.generate(app))
        check.assert_called_once_with(app, host, token)
        self.assertEqual(result.netloc, host + ":6880")
        self.assertEqual(result.query, "")
        route, params = result.fragment.split("?")
        self.assertEqual(route, "!/settings/rpc/set")
        opts = parse_qs(params)
        self.assertEqual(base64.urlsafe_b64decode(opts.pop("secret")[0]).decode(), token)
        self.assertEqual(opts, dict(protocol=["http"], port=["6880"], host=[host], interface=["jsonrpc"]))

    def test_custom_proxy_rejected(self):
        raw = app.ariang_body("127.0.0.1")
        self.assertEqual(link.endpoint(app, raw), "127.0.0.1")
        with self.assertRaises(ValueError):
            link.endpoint(app, raw.replace("6800", "8000"))

    def test_proxy(self):
        token = secrets.token_hex(32)
        calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"test page")

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["content-length"])))
                calls.append((self.path, data["method"]))
                self.send_response(200)
                self.end_headers()
                response = {"id": "check", "error": token}
                if data["params"] == ["token:" + token]:
                    response = {"id": "check", "result": {"version": "1.36.0"}}
                self.wfile.write(json.dumps(response).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(link, "HTTPConnection", side_effect=lambda host, port, timeout:
                        http.client.HTTPConnection(host, server.server_port, timeout=timeout)), \
                     patch.object(link, "INDEX_SHA", app.digest(b"test page")):
                    link.check(app, "127.0.0.1", token)
                    with self.assertRaises(ValueError) as error:
                        link.check(app, "127.0.0.1", "wrong")
                    self.assertNotIn(token, str(error.exception))
                    with patch.object(link, "INDEX_SHA", "bad"), self.assertRaises(ValueError):
                        link.check(app, "127.0.0.1", token)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(calls, [("/jsonrpc", "aria2.getVersion")] * 2)


class AutomaticLink(unittest.TestCase):
    def run_link(self, results, interactive=True, failure=None):
        import io
        output = io.StringIO()
        output.isatty = lambda: interactive
        with patch.object(link.sys.stdin, "isatty", return_value=True), \
             patch.object(link.sys, "stdout", output), \
             patch.object(link, "generate", return_value="private-link", side_effect=failure) as generate:
            link.after_install(app, results)
        return output.getvalue(), generate.call_count

    def test_unrelated_pending_still_displays_once(self):
        text, count = self.run_link(dict(ariang="selesai", downloader="selesai", shinobi="ditunda"))
        self.assertEqual(count, 1)
        self.assertEqual(text.count("private-link"), 1)
        self.assertNotIn("--ariang-link", text)

    def test_no_secret_in_pipes(self):
        text, count = self.run_link(dict(ariang="selesai"), interactive=False)
        self.assertEqual(count, 0)
        self.assertNotIn("private-link", text)

    def test_incomplete_or_unrelated(self):
        for result in [dict(ariang="gagal"), dict(ariang="selesai", downloader="ditunda"), dict(base="selesai")]:
            self.assertEqual(self.run_link(result), ("", 0))

    def test_error_sanitized(self):
        text, count = self.run_link(dict(ariang="selesai"), failure=ValueError("private-link"))
        self.assertEqual(count, 1)
        self.assertNotIn("private-link", text)
        self.assertIn("belum terhubung", text)
