"""Offline verifier for the M3A HTTP envelope and its execution boundary."""

import ast
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from email.message import Message
from io import BytesIO
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl

import verify_m3_key as option


MODULE = "workflow_m3_transport"
SOURCE = option.PRODUCTION / (MODULE + ".py")
HOST = "127.0.0.1:28111"
CASE_ID, DECISION_ID, ATTEMPT_ID, DIGEST = "a" * 32, "b" * 32, "c" * 32, "d" * 64
QUERY = "?case_id=" + CASE_ID
MAX_BODY = 12_288
KEY = "A9_-" * 16
INVALID = "M3_INVALID_EVIDENCE"
HEADERS = {"Host": [HOST], "Origin": ["http://" + HOST], "X-DT-Local": ["1"],
           "Content-Type": ["application/json"]}
CHOICES = {
    "cn_choice": {"choice": "prepare", "reason_id": "reason"},
    "cn_listing": {"snapshot_id": "snapshot"},
    "content_v1": {"package_id": "package", "hook_id": "hook"},
    "observe": {"version_id": "version", "observation_id": "observation"},
    "content_v2": {"package_id": "package", "hook_id": "hook", "factor_id": "factor", "change_id": "change"},
}
EXPECTED_FLAGS = {
    "scope": "synthetic_offline", "simulated_only": True, "execution_authorized": False,
    "commercial_signoff": False, "native_language_hs08_signoff": False,
}
CALLS = set()
HITS = []
OUTCOMES = Counter()
ACTIVE = False
subject = None


def encode(payload):
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def transition(operation="cn_choice", **overrides):
    fields = {"case_id": CASE_ID, "decision_id": DECISION_ID, "expected_revision": 0,
              "preview_sha256": DIGEST, "operation": operation, "choices": CHOICES.get(operation, {}).copy()}
    fields.update(overrides)
    return fields


class Stream:
    def __init__(self, raw, *, chunk=None, read_error=None, peek_error=None):
        self.raw = BytesIO(raw)
        self.read_sizes = []
        self.peeks = 0
        self.chunk = chunk
        self.read_error = read_error
        self.peek_error = peek_error

    def read1(self, length):
        self.read_sizes.append(length)
        if self.read_error:
            raise self.read_error
        return self.raw.read(min(length, self.chunk or length))

    def peek(self, _size):
        self.peeks += 1
        if self.peek_error:
            raise self.peek_error
        return self.raw.getbuffer()[self.raw.tell():].tobytes()


class Connection:
    def __init__(self):
        self.timeout = 7

    def gettimeout(self):
        return self.timeout

    def settimeout(self, value):
        self.timeout = value


def handler(route, *, raw=b"", peer="127.0.0.1", headers=None, **stream_options):
    http_headers = Message()
    defaults = HEADERS.copy() if route != "case" else {"Host": [HOST]}
    if route != "case":
        defaults["Content-Length"] = [str(len(raw))]
    defaults.update(headers or {})
    for name, values in defaults.items():
        for value in values:
            http_headers[name] = value
    return SimpleNamespace(command="GET" if route == "case" else "POST", path="/api/m3/" + route,
                           client_address=(peer, 28222), server=SimpleNamespace(server_port=28111),
                           connection=Connection(), rfile=Stream(raw, **stream_options),
                           headers=http_headers, close_connection=False)


def static_scan():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    if not git:
        raise AssertionError("Local git is required")
    files = subprocess.check_output([git, "ls-files", "-z", "--", "tools/dt-client-poster-mvp"],
                                    cwd=option.ROOT).decode("utf-8").split("\0")
    python = {option.ROOT / name for name in files if name.endswith(".py")}
    if SOURCE not in python:
        raise AssertionError("Transport must be tracked")
    allowed = {"decimal", "json", "math", "re", "time", "types", "urllib", "workflow_m3_identity"}
    forbidden = option.BLOCKED_NAMES | {
        "__loader__", "read1", "readinto", "insert", "run_path", "run_module", "monotonic_ns",
    }
    for path in sorted(python):
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            for module, member in option.imports(node):
                root = module.split(".")[0]
                assert root not in {"tests", "scripts"} and (module or member not in {"tests", "scripts"}), path
                if path == SOURCE:
                    assert root in allowed and not getattr(node, "level", 0), (path, node.lineno, module)
            if path != SOURCE:
                continue
            if isinstance(node, ast.Attribute):
                # The only read is from the caller's buffered HTTP input.
                if (node.attr == "read1" and isinstance(node.value, ast.Attribute)
                        and node.value.attr == "rfile" and isinstance(node.value.value, ast.Name)
                        and node.value.value.id == "handler"):
                    continue
                if node.attr == "compile" and isinstance(node.value, ast.Name) and node.value.id == "re":
                    continue
            symbol = getattr(node, "id", getattr(node, "attr", ""))
            assert symbol not in forbidden, (node.lineno, symbol)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not {"tests", "scripts", "fixtures"}.intersection(node.value.replace("\\", "/").split("/"))
    print(f"OPTION_A static_files={len(python)} static_hits=0", flush=True)


def attributed(frame):
    while frame is not None:
        if frame.f_globals.get("__name__") == MODULE:
            return True
        frame = frame.f_back
    return False


def deny(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event != "call":
        return
    name = frame.f_globals.get("__name__", "")
    if name == MODULE:
        CALLS.add(frame.f_code.co_name)
    if name.split(".")[0] in option.EXCLUDED | option.BLOCKED_MODULES and attributed(frame.f_back):
        deny(f"forbidden delegated call: {name}")


def audit(event, _args):
    forbidden = (event in {"open", "exec", "compile", "import"}
                 or event.startswith(("os.", "socket.", "subprocess.", "ctypes.")))
    if ACTIVE and forbidden and attributed(sys._getframe(1)):
        deny(f"forbidden indirect operation: {event}")


@contextmanager
def traced():
    global ACTIVE
    previous = sys.getprofile()
    sys.setprofile(profile)
    ACTIVE = True
    try:
        yield
    finally:
        ACTIVE = False
        sys.setprofile(previous)


class VerifyFraming(unittest.TestCase):
    def accepted(self, request, action, expected):
        with traced():
            actual = subject.request(request)
        OUTCOMES[200] += 1
        self.assertEqual(actual, (action, expected))
        self.assertTrue(request.close_connection)
        self.assertEqual(request.connection.timeout, 7)

    def denied(self, request, status, code, field=None):
        with traced():
            with self.assertRaises(subject.RouteError) as caught:
                subject.request(request)
            body = caught.exception.response_body()
        error = caught.exception
        OUTCOMES[status] += 1
        self.assertEqual((error.status, error.code), (status, code))
        detail = body.pop("error")
        self.assertEqual(set(detail), {"code", "message"})
        self.assertEqual(detail["code"], code)
        self.assertTrue(detail["message"])
        self.assertNotIn("private-input", json.dumps(body | {"error": detail}))
        self.assertEqual(body.pop("field_errors", None), [field] if field else None)
        self.assertEqual(body, EXPECTED_FLAGS)
        self.assertTrue(request.close_connection)
        self.assertEqual(request.connection.timeout, 7)
        if status == 403:
            self.assertEqual((request.rfile.read_sizes, request.rfile.peeks), ([], 0))

    def test_routes_methods_and_headers(self):
        self.assertEqual(set(subject.ROUTES), {
            ("GET", "/api/m3/case"), ("POST", "/api/m3/validate"),
            ("POST", "/api/m3/event"), ("POST", "/api/m3/reconcile"),
        })
        with traced():
            self.assertEqual(dict(subject.response_headers()), {
                "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            })
        for route, command in product(("inspect", "dry-run", "case/", "Case", "case", "event"), ("POST", "GET")):
            if (command, "/api/m3/" + route) in subject.ROUTES:
                continue
            with self.subTest(route=route, command=command):
                if command == "GET":
                    req = handler("case")
                    req.path = "/api/m3/" + route
                else:
                    req = handler("validate", raw=b"{}")
                    req.path = "/api/m3/" + route
                self.denied(req, 422, INVALID)

    def test_get_exact_query_and_headers(self):
        for headers in ({}, {"Content-Length": ["0"], "Origin": ["http://" + HOST]}):
            for key in ({}, {"idempotency_key": KEY}):
                req = handler("case", headers=headers, peek_error=TimeoutError())
                req.path += QUERY + ("&idempotency_key=" + KEY if key else "")
                self.accepted(req, "case", {"case_id": CASE_ID, **key})
        req = handler("case", headers={"host": []})
        req.path += "?%63ase_id=" + "%61" * 32 + "&idempotency_key=%41"
        self.accepted(req, "case", {"case_id": CASE_ID, "idempotency_key": "A"})
        bad_queries = (
            "", "?", "?case_id", "?case_id=", "?case_id=" + "A" * 32, "?case_id=" + "a" * 31,
            QUERY + "&case_id=" + CASE_ID, QUERY + "&%63ase_id=" + CASE_ID,
            QUERY + "&idempotency_key=", QUERY + "&idempotency_key=%20",
            QUERY + "&idempotency_key=%FF", QUERY + "&idempotency_key=key+key",
            QUERY + "&idempotency_key=%00", QUERY + "&idempotency_key=%",
            QUERY + "&idempotency_key=" + "k" * 65, QUERY + "&idempotency_key=good&idempotency_key=again",
            QUERY + "&%6eow=private-input", QUERY + "&%256Eow=private-input",
            QUERY + "&scope=synthetic_offline", QUERY + "&extra=", QUERY + "&#fragment",
            QUERY + "&", QUERY + "#fragment", "?idempotency_key=key",
        )
        for query in bad_queries:
            with self.subTest(query=query):
                req = handler("case")
                req.path += query
                field = ("case_id" if query in ("?case_id=", "?case_id=" + "A" * 32, "?case_id=" + "a" * 31)
                         or query.endswith("#fragment") and "&" not in query else None)
                if query.startswith(QUERY + "&idempotency_key=") and query.count("&") == 1 and "%FF" not in query:
                    field = "idempotency_key"
                self.denied(req, 422, INVALID, field)

    def test_exact_post_shapes_and_choice_values(self):
        for route, operation in product(("validate", "event"), CHOICES):
            with self.subTest(route=route, operation=operation):
                valid = transition(operation, expected_revision=2**53 - 1)
                if route == "event":
                    valid["idempotency_key"] = KEY
                self.accepted(handler(route, raw=encode(valid)), route, valid)
                for field in valid:
                    missing = {key: value for key, value in valid.items() if key != field}
                    self.denied(handler(route, raw=encode(missing)), 422, INVALID)
                self.denied(handler(route, raw=encode(valid | {"now": "private-input"})), 422, INVALID)
                for field in valid["choices"]:
                    choices = valid["choices"].copy()
                    del choices[field]
                    self.denied(handler(route, raw=encode(valid | {"choices": choices})), 422, INVALID, "choices")
                    for value in (None, {}, [], True, 18, "", "a" * 65, "café", "a\n", "https://example.invalid"):
                        invalid = valid | {"choices": valid["choices"] | {field: value}}
                        self.denied(handler(route, raw=encode(invalid)), 422, INVALID, "choices." + field)
                self.denied(handler(route, raw=encode(valid | {"choices": valid["choices"] | {"fact": "x"}})),
                            422, INVALID, "choices")
                if operation == "cn_choice":
                    initial = valid | {"decision_id": None, "choices": {"choice": "defer", "reason_id": KEY}}
                    self.accepted(handler(route, raw=encode(initial)), route, initial)
                else:
                    self.denied(handler(route, raw=encode(valid | {"decision_id": None})),
                                422, INVALID, "decision_id")
        reconcile = {"case_id": CASE_ID, "attempt_id": ATTEMPT_ID}
        self.accepted(handler("reconcile", raw=encode(reconcile)), "reconcile", reconcile)
        for invalid in ({"case_id": CASE_ID}, {"attempt_id": ATTEMPT_ID}, reconcile | {"decision_id": DECISION_ID}):
            self.denied(handler("reconcile", raw=encode(invalid)), 422, INVALID)
        for route, valid in (
            ("validate", transition()), ("event", transition(idempotency_key="x")), ("reconcile", reconcile),
        ):
            for query in ("?", "?case_id=" + CASE_ID, "?%6eow=private-input"):
                req = handler(route, raw=encode(valid))
                req.path += query
                self.denied(req, 422, INVALID)

    def test_bad_ids_revisions_and_disabled_operations(self):
        for field, bad_values in {
            "case_id": ("A" * 32, "a" * 31, "a" * 33, None, 123),
            "decision_id": ("B" * 32, "b" * 31, "b" * 33, {}, True),
            "preview_sha256": ("D" * 64, "d" * 63, "d" * 65, None, "d" * 63 + "g"),
            "expected_revision": (True, False, -1, 2**53, 1.0, None, "1", 10**40),
            "idempotency_key": ("", KEY + "_", "a.b", "ñ", 1, None),
            "operation": ("price", "alert", "setup", "bid", "maintain", "control", "settlement",
                          "confirm_defer", "inspect", "CN_CHOICE", "private-input", "", None, {}, [], 5),
        }.items():
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    payload = transition(idempotency_key="key") | {field: value}
                    self.denied(handler("event", raw=encode(payload)), 422, INVALID, field)
        for value in ("C" * 32, "c" * 31, None, 7):
            self.denied(handler("reconcile", raw=encode({"case_id": CASE_ID, "attempt_id": value})),
                        422, INVALID, "attempt_id")
        for choices in (None, [], "prepare", 1):
            self.denied(handler("validate", raw=encode(transition(choices=choices))), 422, INVALID, "choices")
        self.denied(handler("validate", raw=encode(transition(choices={"choice": "Prepare", "reason_id": "r"}))),
                    422, INVALID, "choices.choice")

    def test_header_faults_and_precedence(self):
        bad_headers = (
            ({"Host": []}, "invalid_host"), ({"Host": [HOST, HOST]}, "invalid_host"),
            ({"Host": ["localhost:28111"]}, "invalid_host"),
            ({"Host": ["127.0.0.1:28112"]}, "invalid_host"),
            ({"Origin": []}, "m1_same_origin_required"),
            ({"Origin": ["https://" + HOST]}, "invalid_origin"),
            ({"Origin": ["http://" + HOST] * 2}, "invalid_origin"),
            ({"Origin": ["null"]}, "invalid_origin"),
            ({"X-DT-Local": []}, "invalid_request"), ({"X-DT-Local": ["1", "1"]}, "invalid_request"),
            ({"X-DT-Local": ["01"]}, "invalid_request"),
            ({"Content-Type": []}, "invalid_request"),
            ({"Content-Type": ["application/json"] * 2}, "invalid_request"),
            ({"Content-Type": ["application/json; charset=utf-8"]}, "invalid_request"),
            ({"Content-Type": ["text/plain"]}, "invalid_request"),
        )
        for (headers, code), raw in product(bad_headers, (encode(transition()), b"{" * 12289, b"\xff\xff")):
            with self.subTest(headers=headers, length=len(raw)):
                self.denied(handler("validate", raw=raw, headers=headers), 403, code)
                req = handler("validate", raw=raw, headers=headers)
                req.path += "?now=private-input"
                self.denied(req, 403, code)
        for peer in ("::1", "::ffff:127.0.0.1", "127.0.0.2", "192.0.2.1"):
            self.denied(handler("validate", raw=b"\xff" * 12289, peer=peer, headers={"Host": []}),
                        403, "m1_loopback_required")
        for headers, code in (({"Host": []}, "invalid_host"), ({"Host": [HOST, HOST]}, "invalid_host"),
                              ({"Origin": [""]}, "invalid_origin"),
                              ({"Origin": ["http://" + HOST] * 2}, "invalid_origin")):
            req = handler("case", raw=b"{}", headers=headers | {"Transfer-Encoding": ["chunked"]})
            self.denied(req, 403, code)

    def test_invalid_framing_before_schema(self):
        bad_bodies = (
            b"", b"{", b"[]", b"null", b'"value"', b"true", b"17", b'{"x":',
            b'{"extra":"\xff"}', b'{"extra":"\xed\xa0\x80"}', b'\xef\xbb\xbf{}',
            b'{"extra":1,"extra":2}', b'{"extra":{"x":1,"\\u0078":2}}',
            b'{"extra":[{"x":1,"x":2}]}', b'{"extra":"\\ud800"}', b'{"extra":{"\\udfff":"x"}}',
            b'{"extra":NaN}', b'{"extra":[Infinity]}', b'{"extra":-Infinity}', b'{"extra":1e999}',
            b'{"extra":' + b"[" * 1100 + b"0" + b"]" * 1100 + b"}",
        )
        for route, raw in product(("validate", "event", "reconcile"), bad_bodies):
            with self.subTest(route=route, raw=raw[:40]):
                req = handler(route, raw=raw)
                req.path += "?forbidden=true"
                self.denied(req, 400, "invalid_payload")
        for headers, raw in (
            ({"Transfer-Encoding": [""]}, b"{}"), ({"Transfer-Encoding": ["identity"]}, b"{}"),
            ({"Transfer-Encoding": ["chunked"], "Content-Length": []}, b"{}"),
            ({"Content-Length": []}, b"{}"), ({"Content-Length": ["2", "2"]}, b"{}"),
            ({"Content-Length": ["2,2"]}, b"{}"), ({"Content-Length": ["+2"]}, b"{}"),
            ({"Content-Length": ["2 "]}, b"{}"), ({"Content-Length": [" 2"]}, b"{}"),
            ({"Content-Length": ["２"]}, b"{}"), ({"Content-Length": ["9" * 5000]}, b"{}"),
            ({"Content-Length": ["3"]}, b"{}"), ({"Content-Length": ["2"]}, b"{} "),
        ):
            req = handler("validate", raw=raw, headers=headers)
            req.path += "?"
            self.denied(req, 400, "invalid_payload")
        for headers, raw in (({}, b"{}"), ({"Content-Length": ["0"]}, b"x"),
                             ({"Content-Length": ["00"]}, b""), ({"Content-Length": ["0", "0"]}, b""),
                             ({"Content-Length": ["2"]}, b""), ({"Transfer-Encoding": [""]}, b"")):
            req = handler("case", raw=raw, headers=headers)
            self.denied(req, 400, "invalid_payload")
        self.denied(handler("validate", raw=b"{}", read_error=TimeoutError()), 400, "invalid_payload")

    def test_exact_byte_limits_and_buffered_bytes(self):
        for route, payload in (("validate", transition()), ("event", transition(idempotency_key=KEY)),
                               ("reconcile", {"case_id": CASE_ID, "attempt_id": ATTEMPT_ID})):
            raw = encode(payload).ljust(MAX_BODY, b" ")
            self.accepted(handler(route, raw=raw, chunk=997), route, payload)
            self.accepted(handler(route, raw=raw, headers={"Content-Length": ["00012288"]}), route, payload)
            self.denied(handler(route, raw=raw + b" "), 400, "invalid_payload")
            self.denied(handler(route, raw=raw + b" ", headers={"Content-Length": ["12288"]}),
                        400, "invalid_payload")
            extra = encode(payload | {"extra": "€"}).replace(b"\\u20ac", "€".encode())
            self.denied(handler(route, raw=extra.ljust(MAX_BODY, b" ")), 422, INVALID)
            self.denied(handler(route, raw=extra.ljust(MAX_BODY + 1, b" ")), 400, "invalid_payload")
        unknown_case = encode(transition(case_id="e" * 32)).ljust(MAX_BODY + 1, b" ")
        self.denied(handler("validate", raw=unknown_case, headers={"Origin": ["https://" + HOST]}),
                    403, "invalid_origin")
        self.denied(handler("validate", raw=unknown_case), 400, "invalid_payload")
        self.denied(handler("validate", raw=b"{}"), 422, INVALID)
        self.denied(handler("validate", raw=b'{"extra":"\\ud83d\\ude00"}'), 422, INVALID)
        self.denied(handler("validate", raw=b'{"extra":' + b"9" * 5000 + b"}"), 422, INVALID)
        too_large_revision = encode(transition(expected_revision="marker")).replace(b'"marker"', b"9" * 5000)
        self.denied(handler("validate", raw=too_large_revision), 422, INVALID, "expected_revision")

    def test_seeded_indirect_fixture_read_is_denied(self):
        def nested_read():
            return Path(__file__).read_bytes()

        def delegated_validator(_value):
            return nested_read()

        with patch.object(subject, "validate_key", delegated_validator), traced():
            req = handler("validate", raw=encode(transition("cn_listing")))
            with self.assertRaisesRegex(AssertionError, "^forbidden indirect operation: open$"):
                subject.request(req)
        self.assertEqual(HITS, ["forbidden indirect operation: open"])
        HITS.clear()
        print("OPTION_A seeded_indirect_open_denied=1", flush=True)


def main():
    global subject
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == "1"
    static_scan()
    sys.path.insert(0, str(option.PRODUCTION))
    import workflow_m3_identity
    # Standard-library dependencies are loaded before tracing transport startup.
    assert Decimal and parse_qsl and workflow_m3_identity
    sys.addaudithook(audit)
    with traced():
        import workflow_m3_transport
        subject = workflow_m3_transport
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(VerifyFraming))
    if not result.wasSuccessful() or result.skipped or HITS:
        return 1
    expected = {"<module>", "request", "response_headers", "response_body",
                "_headers", "_framing", "_query_parameters", "_transition", "_read_body", "_body_waiting"}
    assert expected <= CALLS, expected - CALLS
    assert set(OUTCOMES) == {200, 400, 403, 422}
    print(f"OPTION_A runtime_entrypoints={len(expected)} runtime_hits=0 prod_fixture_reads=0 disk_writes=0")
    print("REQUEST_CASES " + json.dumps(OUTCOMES, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
