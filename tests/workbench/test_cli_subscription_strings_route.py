"""Port-0 HTTP test: /cli-subscription-strings.js static route (Track A B3 slice 2b).

Fixture scope: SYNTHETIC. The frontend asset is not part of this slice, so the
test serves synthetic cli-subscription-strings.js bytes from a per-test temp
dir. server.py resolves static files as APP / "web" / file, so the test patches
server.APP to the temp root (plus any derived web-root constants) for this test
only. The repository web/ directory is never read-modified or written.
Isolated: binds 127.0.0.1 port 0 (ephemeral), never the reserved 8788 port.
Standard library only (unittest); no pytest, no real CLI, no authentication.
"""
import http.server
import importlib.util
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER_PATH = ROOT / "tools/dt-client-poster-mvp/server.py"
ROUTE = "/cli-subscription-strings.js"
FILE_NAME = "cli-subscription-strings.js"
CONTENT_TYPE = "application/javascript; charset=utf-8"
FIXTURE_BYTES = (
    b"// Synthetic isolated fixture for B3 slice 2b route test.\n"
    b"window.__CLI_SUBSCRIPTION_STRINGS_FIXTURE__ = true;\n"
)


def _load_server_module():
    spec = importlib.util.spec_from_file_location("b3_2b_server_under_test", SERVER_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SERVER_PATH.parent))
    spec.loader.exec_module(mod)
    return mod


def _pick_class(mod, base_cls):
    own, other = None, None
    for val in vars(mod).values():
        if isinstance(val, type) and issubclass(val, base_cls) and val is not base_cls:
            if val.__module__ == mod.__name__:
                own = val
            elif other is None and not val.__module__.startswith("http.server"):
                other = val
    return own or other


class CliSubscriptionStringsRouteTest(unittest.TestCase):
    def test_static_route_port0(self):
        mod = _load_server_module()
        self.assertIn(ROUTE, mod.STATIC_FILES, "STATIC_FILES entry missing")
        self.assertEqual(mod.STATIC_FILES[ROUTE], (FILE_NAME, CONTENT_TYPE))
        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td)
            web_root = tmp_root / "web"
            web_root.mkdir()
            (web_root / FILE_NAME).write_bytes(FIXTURE_BYTES)
            (tmp_root / FILE_NAME).write_bytes(FIXTURE_BYTES)
            saved = {}

            def _set(name, value):
                saved[name] = getattr(mod, name)
                setattr(mod, name, value)

            _set("__file__", str(tmp_root / "server.py"))
            if hasattr(mod, "APP"):
                _set("APP", tmp_root)
            for name, val in list(vars(mod).items()):
                if name.startswith("__") or name in saved:
                    continue
                if isinstance(val, Path) and val.is_dir():
                    _set(name, web_root if val.name == "web" else tmp_root)
                elif isinstance(val, str) and val.endswith("web") and Path(val).is_dir():
                    _set(name, str(web_root))
            try:
                handler = _pick_class(mod, http.server.BaseHTTPRequestHandler)
                self.assertIsNotNone(handler, "no request handler class in server module")
                server_cls = _pick_class(mod, http.server.HTTPServer) or http.server.ThreadingHTTPServer
                try:
                    httpd = server_cls(("127.0.0.1", 0), handler)
                except TypeError:
                    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
                port = httpd.server_address[1]
                self.assertNotEqual(port, 0, "port 0 did not yield an ephemeral port")
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    url = "http://127.0.0.1:%d%s" % (port, ROUTE)
                    with urllib.request.urlopen(url, timeout=10) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers["Content-Type"], CONTENT_TYPE)
                        self.assertEqual(resp.read(), FIXTURE_BYTES)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=5)
            finally:
                for name, value in saved.items():
                    setattr(mod, name, value)


if __name__ == "__main__":
    unittest.main(verbosity=2)