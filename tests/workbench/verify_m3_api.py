"""Real loopback verification of M3 Checkpoint A and its offline boundary."""

import ast
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread, setprofile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import verify_m3_key as option


ROOT = None
OWNED = set()
PORTS = {8735, 8769, 8772, 8775, 8778, 8788}
MODULE = "workflow_m3_route"
EXCLUDED = option.EXCLUDED - {"workflow_m3_ph"}
SOURCE = option.PRODUCTION / (MODULE + ".py")
CALLS, HITS = set(), []
SERVER_LINES = set()
M3_MODULES = {MODULE, "workflow_m3_transport"}
M3_PATHS = {"/api/m3/" + name for name in ("case", "validate", "event", "reconcile")}
BASE = "65325835347e9d3ef2bd1a6a41ab578fe5aa5b4c"
UNKNOWN = "e" * 32
IDENTITY_FIELDS = ("workspace_id", "loop_product_id")


def static_scan():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    assert git

    def run(*args):
        return subprocess.check_output([git, *args], cwd=option.ROOT).decode("utf-8")

    files = [option.ROOT / name for name in run("ls-files", "-z", "--",
             "tools/dt-client-poster-mvp").split("\0") if name.endswith(".py")]
    assert SOURCE in files
    server = option.PRODUCTION / "server.py"
    baseline = run("show", f"{BASE}:{server.relative_to(option.ROOT).as_posix()}")
    current = server.read_text(encoding="utf-8")
    baseline_lines, current_lines = baseline.splitlines(), current.splitlines()
    unchanged = {
        new + i + 1: old + i + 1
        for old, new, size in SequenceMatcher(None, baseline_lines, current_lines, autojunk=False).get_matching_blocks()
        for i in range(size)
    }
    SERVER_LINES.update(i for i, line in enumerate(current_lines, 1)
                        if line.strip() in {"import workflow_m3_route", "import workflow_m3_transport",
                                            "**self.m3.capability(),"})
    banned = option.BLOCKED_NAMES | {"__loader__", "run_path", "run_module", "monotonic_ns"}

    def findings(source, *, check_test_imports=False):
        for node in ast.walk(ast.parse(source)):
            violations = []
            for module, member in option.imports(node):
                name = module.split(".")[0]
                if check_test_imports:
                    assert name not in {"tests", "scripts"} and (module or member not in {"tests", "scripts"})
                if name in option.BLOCKED_MODULES or name in EXCLUDED and member not in option.PURE.get(name, ()):
                    violations.append(f"import:{name}")
            if isinstance(node, (ast.Name, ast.Attribute)):
                name = getattr(node, "id", getattr(node, "attr", None))
                if name in banned:
                    violations.append(name)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                violations.extend({"tests", "scripts", "fixtures"}.intersection(
                    node.value.replace("\\", "/").split("/")))
            for violation in violations:
                yield node.lineno, node.end_lineno, violation, ast.dump(node, include_attributes=False)

    legacy = set(findings(baseline))
    legacy_lines = set()
    for path in files:
        source = path.read_text(encoding="utf-8")
        for first, last, violation, node in findings(source, check_test_imports=True):
            assert path != SOURCE, (path.name, first, violation)
            if path == server:
                original = [unchanged.get(line, -1) for line in range(first, last + 1)]
                assert original == list(range(original[0], original[0] + len(original)))
                assert (original[0], original[-1], violation, node) in legacy, (path.name, first, violation)
                legacy_lines.add((original[0], violation))
    assert {(443, "fixtures"), (462, "fixtures"), (462, "read_bytes")} <= legacy_lines, legacy_lines
    print(f"OPTION_A static_files={len(files)} static_hits=0 "
          f"server_lines={len(current_lines)} base_server_lines={len(baseline_lines)}", flush=True)
    print("OPTION_A unchanged_legacy_fixture_reads=server.py:445,462-465 (accepted base)", flush=True)
    print("OPTION_A unchanged_legacy_findings=" +
          ",".join(f"{line}:{name}" for line, name in sorted(legacy_lines)), flush=True)


def attributed(frame):
    m3 = False
    while frame:
        module, name = frame.f_globals.get("__name__"), frame.f_code.co_name
        if module in M3_MODULES:
            m3 = True
            CALLS.add((module, name))
        if module == "server":
            handler = frame.f_locals.get("self")
            if (name == "configure_m3" or frame.f_lineno in SERVER_LINES
                    or (name in {"guarded", "get", "post", "do_GET", "do_POST", "finish_listing_denial", "as_json"}
                        and getattr(handler, "path", "").partition("?")[0] in M3_PATHS)):
                CALLS.add((module, name))
                m3 = True
        frame = frame.f_back
    return m3


def module_loader(event, args, frame):
    # Importlib itself may read and execute local source during startup and lazy imports.
    while frame and frame.f_globals.get("__name__") in {"importlib._bootstrap", "importlib._bootstrap_external"}:
        if frame.f_code.co_name in {"get_data", "exec_module"}:
            loader = frame.f_locals.get("self")
            if type(loader).__name__ != "SourceFileLoader":
                return False
            source = Path(loader.path)
            if not source.is_relative_to(option.PRODUCTION) or source.suffix != ".py":
                return False
            if event == "exec":
                return Path(args[0].co_filename) == source
            if event == "open":
                path = Path(os.fsdecode(args[0]))
                cache = source.parent / "__pycache__" / f"{source.stem}.{sys.implementation.cache_tag}.pyc"
                return path == source or path == cache and not cache.exists()
        frame = frame.f_back
    return False


def trap(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _args):
    if event != "call":
        return
    name, call = frame.f_globals.get("__name__"), frame.f_code.co_name
    if name in M3_MODULES:
        CALLS.add((name, call))
    active = attributed(frame) if name in EXCLUDED or name in M3_MODULES or name == "server" else False
    if active and name in EXCLUDED and call not in option.PURE.get(name, ()):
        trap("forbidden delegated call " + name + "." + call)


def audit(event, args):
    if event == "socket.connect":
        assert args[1][0] == "127.0.0.1" and args[1][1] not in PORTS
    files = {"open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir",
             "os.rename", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.utime"}
    if event not in files | {"exec", "os.system", "os.startfile", "ctypes.dlopen"} and not event.startswith(
            ("subprocess.", "os.exec", "os.spawn")):
        return
    frame = sys._getframe(1)
    if not attributed(frame) or module_loader(event, args, frame):
        return
    if (event == "exec" and frame.f_globals.get("__name__") == "dataclasses"
            and frame.f_code.co_name == "_create_fn" and args[0].co_filename == "<string>"
            and frame.f_locals.get("name") in
            {"__init__", "__repr__", "__eq__", "__setattr__", "__delattr__", "__hash__"}):
        return
    if event in files:
        for target in args[:2] if event in {"os.rename", "os.link", "os.symlink"} else args[:1]:
            if event == "open" and type(target) is int:
                continue
            path = Path(os.fsdecode(target)).absolute()
            if ".." in path.parts or not any(path.is_relative_to(root) for root in OWNED):
                trap("forbidden indirect file access")
    else:
        trap("forbidden executable action")


class Clock:
    def __init__(self, value):
        self.value, self.samples, self.app = value, 0, None

    def __call__(self):
        if self.app is not None:
            assert self.app.gate._is_owned()
        self.samples += 1
        return self.value


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in [root, *root.rglob("*")]}


class VerifyAPI(unittest.TestCase):
    def setUp(self):
        self.case_identities = {}

    def start(self, profile_path, clock, config=None):
        app = Workbench(profile_path, option.ROOT, None, None, m1_clock=clock, m3_case=config)
        clock.app = app
        if config is not None:
            self.case_identities[app] = dict(config.identity)
        self.addCleanup(app.executor.shutdown)
        while True:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            if server.server_port not in PORTS:
                break
            server.server_close()
        server.workbench = app
        loop = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        loop.start()

        def close():
            server.shutdown()
            loop.join(timeout=5)
            server.server_close()
            self.assertFalse(loop.is_alive())

        self.addCleanup(close)
        self.port, self.clock, self.app = server.server_port, clock, app
        print(f"LOOPBACK 127.0.0.1:{self.port}", flush=True)

    def config(self, case):
        if case.site == "CN":
            return CaseConfig(case.identity, "b" * 32, case.source, case.journal, case.effects,
                              cn_context=case.fixture.case.context, cn_cutoff=case.clock,
                              cn_listing_checkpoint=case.fixture.effects_checkpoint,
                              cn_reason_ids=frozenset({"reviewed"}))
        ph = case.base["ph"]
        return CaseConfig(case.identity, ph["screening"], case.source, case.journal, case.effects,
                          ph_bindings=ph["case_bindings"], ph_envelope_sha256=ph["request_envelope_sha256"])

    def call(self, path, body=None, *, method=None, headers=None, raw_headers=None,
             status=200, code=None, samples=None):
        net = HTTPConnection("127.0.0.1", self.port, timeout=5)
        method = method or ("GET" if body is None else "POST")
        request_headers = ({"Origin": f"http://127.0.0.1:{self.port}", "X-DT-Local": "1",
                            "Content-Type": "application/json"} if method == "POST" else {})
        before = self.clock.samples
        try:
            raw = json.dumps(body).encode() if isinstance(body, dict) else body
            if raw_headers is None:
                net.request(method, path, raw, headers=request_headers | (headers or {}))
            else:
                net.putrequest(method, path, skip_host=True)
                for header, value in raw_headers:
                    net.putheader(header, value)
                net.endheaders(raw)
            response = net.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, status, result)
            for header, value in {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                  "Referrer-Policy": "no-referrer"}.items():
                self.assertEqual(response.getheader(header), value)
            self.assertIn("default-src", response.getheader("Content-Security-Policy"))
        finally:
            net.close()
        if path.startswith("/api/m3/"):
            for flag, value in offline_flags().items():
                self.assertEqual(result[flag], value, flag)
            if samples is None:
                samples = 0 if status in (400, 403) else 1
            self.assertEqual(self.clock.samples - before, samples)
            if status == 200:
                self.assert_case_identity(result)
                for attempt in result.get("attempts", ()):
                    self.assert_case_identity(attempt)
                if result.get("lookup") is not None:
                    self.assert_case_identity(result["lookup"])
        if code:
            self.assertEqual(result["error"]["code"], code, result)
        return result

    def assert_case_identity(self, response):
        for field in IDENTITY_FIELDS:
            self.assertIsInstance(response.get(field), str, field)
            self.assertTrue(response[field], field)
            self.assertEqual(response[field], self.case_identities[self.app][field], field)

    def session(self):
        response = self.call("/api/session")
        for capability in response.get("m3_cases", ()):
            self.assertEqual(set(capability), {"case_id", "line", "screening"})
        return response

    def inspect(self, case_id, **query):
        return self.call("/api/m3/case?" + urlencode(dict(case_id=case_id, **query)))

    def assert_projection(self, response, state, *, status=None, reuse=None):
        for field in ("case_id", "line", "screening", "decision_id", "revision", "preview_sha256"):
            self.assertEqual(response[field], state[field], field)
        if status is not None:
            self.assertEqual(response["status"], status)
        self.assertIs(type(response["reuse_allowed"]), bool)
        self.assertIsInstance(response["blockers"], list)
        if reuse is not None:
            self.assertIs(response["reuse_allowed"], reuse)
            self.assertEqual(bool(response["blockers"]), response["status"] == "UNCERTAIN"
                             or status == "SETTLED" and state["status"] == "HISTORICAL")
        self.assertTrue(response["source_refs"], response)
        self.assertEqual(len(response["source_refs"]), len({tuple(ref) for ref in response["source_refs"]}))
        for ref in response["source_refs"]:
            self.assertEqual(len(ref), 3)
            self.assertRegex(ref[2], r"^[a-f0-9]{64}$")
        for flag, value in offline_flags().items():
            self.assertEqual(response[flag], value)

    def validate(self, case_id, operation, choices, *, decision=None):
        state = self.inspect(case_id)
        payload = {key: state[key] for key in ("case_id", "decision_id", "preview_sha256")}
        if decision is not None:
            payload["decision_id"] = decision
        payload.update(expected_revision=state["revision"], operation=operation, choices=choices)
        before = snapshot(self.app.root)
        response = self.call("/api/m3/validate", payload, samples=1)
        self.assertEqual(snapshot(self.app.root), before)
        self.assert_projection(response, state)
        self.assertFalse(response["created"])
        self.assertEqual(response["request"]["choices"], choices)
        return response["request"]

    def event(self, request, key, **checks):
        return self.call("/api/m3/event", request | {"idempotency_key": key}, **checks)

    def test_transport_precedes_workspace_and_never_writes(self):
        profile_path = ROOT / "ordinary"
        profile_path.mkdir()
        self.start(profile_path, Clock("2026-12-13T08:00:00+08:00"))
        before = snapshot(profile_path)
        self.assertNotIn("m3_cases", self.session())
        payload = dict(case_id=UNKNOWN, decision_id="a" * 32, operation="content_v1",
                       choices=fixtures.FIRST, expected_revision=0, preview_sha256="3" * 64)
        encoded = json.dumps(payload).encode()
        valid = encoded.ljust(12288)
        for body, headers, status, code, samples in (
            (valid + b" ", {"Origin": "http://wrong.example"}, 403, "invalid_origin", 0),
            (valid + b" ", {}, 400, "invalid_payload", 0),
            (b'{"a":1,"a":2}', {}, 400, "invalid_payload", 0),
            (b'{"choices":{"a":1,"a":2}}', {}, 400, "invalid_payload", 0),
            (b'{"a":NaN}', {}, 400, "invalid_payload", 0),
            (b'{"a":"\xff"}', {}, 400, "invalid_payload", 0),
            (b'[]', {}, 400, "invalid_payload", 0),
            (b'{"a":"\\ud800"}', {}, 400, "invalid_payload", 0),
            (valid, {}, 409, "m1_workspace_required", 1),
            (json.dumps(payload | {"live": False}).encode().ljust(12288), {},
             422, "M3_INVALID_EVIDENCE", 0),
            (payload | {"operation": "price"}, {}, 422, "M3_INVALID_EVIDENCE", 0),
            (payload | {"workspace": "other"}, {}, 422, "M3_INVALID_EVIDENCE", 0),
        ):
            with self.subTest(status=status, code=code):
                self.call("/api/m3/validate", body, headers=headers, status=status, code=code, samples=samples)
        self.call("/api/m3/case?case_id=" + UNKNOWN + "&%63ase_id=" + UNKNOWN,
                  status=422, code="M3_INVALID_EVIDENCE", samples=0)
        case_path = "/api/m3/case?case_id=" + UNKNOWN
        self.call(case_path, status=409, code="m1_workspace_required")
        for suffix in ("&idempotency_key=", "&%77orkspace=other"):
            self.call(case_path + suffix, status=422, code="M3_INVALID_EVIDENCE", samples=0)
        self.call("/api/m3/validate?case_id=" + UNKNOWN, payload,
                  status=422, code="M3_INVALID_EVIDENCE", samples=0)
        host = ("Host", f"127.0.0.1:{self.port}")
        origin = ("Origin", "http://" + host[1])
        local = ("X-DT-Local", "1")
        content = ("Content-Type", "application/json")
        length = ("Content-Length", str(len(valid)))
        for raw_headers, code in (
            ([host, host, origin, local, content], "invalid_host"),
            ([host, local, content], "m1_same_origin_required"),
            ([host, origin, origin, local, content], "invalid_origin"),
            ([host, origin, local, local, content], "invalid_request"),
            ([host, origin, local, content, content], "invalid_request"),
        ):
            self.call("/api/m3/validate", valid, raw_headers=raw_headers, status=403, code=code)
        for framing, raw in (
            ([], valid), ([length, length], valid), ([length], valid + b" "),
            ([length, ("Transfer-Encoding", "chunked")], valid),
        ):
            self.call("/api/m3/validate", raw, raw_headers=[host, origin, local, content, *framing],
                      status=400, code="invalid_payload")
        self.call(case_path, b"x", method="GET", raw_headers=[host, ("Content-Length", "1")],
                  status=400, code="invalid_payload")
        self.assertEqual(snapshot(profile_path), before)

    def test_content_and_replay_both_lines(self):
        other = None
        for site in ("CN", "PH", "CN"):
            with self.subTest(site=site):
                research_case = fixtures.cn_research.VerifyCN
                set_up = research_case.setUp

                def second_profile(fixture):
                    set_up(fixture)
                    name = fixture.identity["profile"] + "-isolation"
                    fixture.identity.update(profile=name)
                    fixture.profile = fixture.root / name
                    fixture.workbench.tasks_dir = fixture.profile / "tasks"
                    fixture.workbench.tasks_dir.mkdir(parents=True)

                if site == "CN" and other is not None:
                    with patch.object(research_case, "setUp", second_profile):
                        case = fixtures.Case(self, site)
                else:
                    case = fixtures.Case(self, site)
                case.add("content_package", "v1", case.package())
                self.start(case.app.tasks_dir.parent, Clock(case.clock), self.config(case))
                item, = self.session()["m3_cases"]
                case_id = item["case_id"]
                self.assertNotEqual(case_id, case.identity["case_id"])
                self.assertEqual(item["line"], self.config(case).identity["site_profile"])
                before = snapshot(self.app.root)
                req = self.validate(case_id, "content_v1", fixtures.FIRST)
                for field in IDENTITY_FIELDS:
                    supplied = {field: case.identity[field]}
                    query = urlencode({"case_id": case_id, **supplied})
                    self.call("/api/m3/case?" + query, status=422, code="M3_INVALID_EVIDENCE", samples=0)
                    self.call("/api/m3/validate", req | supplied, status=422,
                              code="M3_INVALID_EVIDENCE", samples=0)
                    self.event(req | supplied, "key", status=422, code="M3_INVALID_EVIDENCE", samples=0)
                self.assertEqual(snapshot(self.app.root), before)
                self.call("/api/m3/case?case_id=" + UNKNOWN, status=409, code="m1_conflict")
                self.event(req | {"decision_id": UNKNOWN}, "key", status=422,
                           code="M3_INVALID_EVIDENCE", samples=1)
                self.event(req | {"expected_revision": 0}, "key", status=409, code="M3_STALE_PREVIEW")
                self.assertEqual(snapshot(self.app.root), before)
                invalid_hook = req | {"choices": req["choices"] | {"hook_id": "unknown-hook"}}
                for path in ("validate", "event"):
                    body = invalid_hook if path == "validate" else invalid_hook | {"idempotency_key": "key"}
                    stale = body | {"expected_revision": req["expected_revision"] + 1}
                    self.call("/api/m3/" + path, stale, status=409, code="M3_STALE_PREVIEW")
                    self.call("/api/m3/" + path, body, status=422, code="M3_INVALID_EVIDENCE")
                self.assertEqual(snapshot(self.app.root), before)
                first = self.event(req, "key")
                self.assertTrue(first["created"])
                current = self.inspect(case_id, idempotency_key="key")
                for result in (first, current["lookup"]):
                    self.assert_projection(result, current, status="SETTLED", reuse=True)
                    self.assertEqual(result["source_refs"], first["receipt"]["data"]["source_refs"])
                after = snapshot(self.app.root)
                replay = self.event(req, "key")
                self.assertFalse(replay["created"])
                self.assertEqual(replay["receipt"], first["receipt"])
                self.assertEqual(self.inspect(case_id, idempotency_key="key")["lookup"]["receipt"],
                                 first["receipt"])
                if other is not None:
                    other_handle, other_attempt, other_sku = other
                    self.call("/api/m3/case?case_id=" + other_handle + "&idempotency_key=key",
                              status=409, code="m1_conflict")
                    self.call("/api/m3/reconcile", {"case_id": case_id, "attempt_id": other_attempt},
                              status=422, code="M3_INVALID_EVIDENCE")
                    self.assertNotEqual(first["attempt_id"], other_attempt)
                    self.assertNotEqual(case_id, other_handle)
                    if site == "CN":
                        self.assertEqual(case.identity["sku_id"], other_sku)
                if other is None:
                    other = case_id, first["attempt_id"], case.identity["sku_id"]
                changed = fixtures.FIRST | {"hook_id": "h-2"}
                for key in ("key", "fresh"):
                    self.event(req | {"expected_revision": req["expected_revision"] + 1}, key,
                               status=409, code="M3_STALE_PREVIEW")
                    self.event(req | {"preview_sha256": "a" * 64}, key,
                               status=409, code="M3_STALE_PREVIEW")
                    self.event(req | {"choices": changed}, key, status=409, code="M3_STALE_PREVIEW")
                with self.app.gate:
                    content = self.app.m3.preflight(item["screening"], case.clock).content
                    anchor = content.anchor(content.decisions[content.current])
                for choices, key in ((changed, "key"), (fixtures.FIRST, "fresh")):
                    pin, *_ = content.proposal(content.current, "content_v1", choices, anchor, [],
                                               content.parent(anchor, content.rows), when=case.clock)
                    self.event(req | {"choices": choices, "expected_revision": pin["expected_revision"],
                                      "preview_sha256": pin["preview_sha256"]}, key,
                               status=409, code="M3_IDEMPOTENCY_CONFLICT")
                attempt = {"case_id": case_id, "attempt_id": first["attempt_id"]}
                for field in IDENTITY_FIELDS:
                    self.call("/api/m3/reconcile", attempt | {field: case.identity[field]},
                              status=422, code="M3_INVALID_EVIDENCE", samples=0)
                self.assertEqual(snapshot(self.app.root), after)
                reconciled = self.call("/api/m3/reconcile", attempt)
                self.assert_projection(reconciled, current, status="SETTLED", reuse=True)
                self.assertEqual(reconciled["receipt"], first["receipt"])
                self.call("/api/m3/reconcile", attempt | {"attempt_id": UNKNOWN},
                          status=422, code="M3_INVALID_EVIDENCE", samples=1)
                self.assertEqual(snapshot(self.app.root), after)

                version = first["receipt"]["data"]["package"]
                evidence = case.observe("obs-1", version)
                observation = self.validate(case_id, "observe", {"version_id": "v1", "observation_id": "obs-1"})
                original = case.effects.save

                def interrupt(pins):
                    original(pins)
                    raise RuntimeError("after observation proof")

                with patch.object(case.effects, "save", side_effect=interrupt):
                    self.event(observation, "observe", status=500, code="internal_error")
                current = self.inspect(case_id, idempotency_key="observe")
                pending = current["lookup"]
                self.assert_projection(pending, current, status="UNCERTAIN", reuse=False)
                locked = snapshot(self.app.root)
                self.assert_locked(observation, "observe")
                self.assertEqual(snapshot(self.app.root), locked)
                reconciled = self.call("/api/m3/reconcile", {"case_id": case_id, "attempt_id": pending["attempt_id"]})
                self.assertTrue(reconciled["created"])
                self.assert_projection(reconciled, self.inspect(case_id), status="SETTLED", reuse=True)
                factor = case.add("content_factor", "factor", {
                    "version_id": "v1", "version_sha256": version["sha256"], "shot_id": "first",
                    "from_ms": 0, "to_ms": 5000, "observation_id": "obs-1", "evidence_sha256": evidence,
                    "category": "hook", "signal": "retention_sample", "limitation": "synthetic_noncausal",
                })
                case.add("content_change", "change", {
                    "version_id": "v1", "version_sha256": version["sha256"], "factor_id": "factor",
                    "factor_sha256": factor, "shot_id": "first", "field_path": "selected_hook_id",
                    "before": "h-1", "after": "h-2", "rationale": "compare_planned_hook_variants",
                })
                case.add("content_package", "v2", case.package())
                edit = self.validate(case_id, "content_v2", fixtures.EDIT)
                self.assertTrue(self.event(edit, "edit")["created"])

    def assert_locked(self, request, saved_key):
        stale = request | {"expected_revision": request["expected_revision"] + 1}
        stale_preview = request | {"preview_sha256": "f" * 64}
        for body in (stale, stale_preview):
            self.call("/api/m3/validate", body, status=409, code="M3_STALE_PREVIEW")
            for key in (saved_key, "fresh"):
                self.event(body, key, status=409, code="M3_STALE_PREVIEW")
        self.call("/api/m3/validate", request, status=409, code="M3_UNCERTAIN_RECONCILIATION_REQUIRED")
        for key in (saved_key, "fresh"):
            self.event(request, key, status=409, code="M3_UNCERTAIN_RECONCILIATION_REQUIRED")

    def test_same_sku_and_key_across_lines(self):
        ph = fixtures.Case(self, "PH")
        ph.add("content_package", "v1", ph.package())
        self.start(ph.app.tasks_dir.parent, Clock(ph.clock), self.config(ph))
        ph_port, ph_clock, ph_app = self.port, self.clock, self.app
        ph_handle = self.session()["m3_cases"][0]["case_id"]
        key = "same-sku-key"
        ph_request = self.validate(ph_handle, "content_v1", fixtures.FIRST)
        ph_result = self.event(ph_request, key)

        research = fixtures.cn_research
        cn = research.VerifyCN()
        self.addCleanup(cn.doCleanups)
        cn.setUp()
        OWNED.add(cn.root)
        print(f"DISPOSABLE_ROOT {cn.root}", flush=True)
        cn.identity["sku_id"] = ph.identity["sku_id"]
        cn.context["sku_id"] = cn.identity["sku_id"]
        cn.scope["sku_id"] = cn.identity["sku_id"]
        cn.store = research.source_helpers.open_sources(cn.root, identity=cn.scope, now=research.CUTOFF)
        cn.fixture()
        cn.add("choice_rate", "rate", dict(n=50, d=250, rate_limit_bps=10000, comparator="gt"))
        config = CaseConfig(cn.identity, "b" * 32, cn.store, research.Checkpoint(),
                            fixtures.cn_fixture.EffectCheckpoint(cn.profile), cn_context=cn.context,
                            cn_cutoff=research.CUTOFF,
                            cn_listing_checkpoint=fixtures.cn_fixture.EffectCheckpoint(cn.root),
                            cn_reason_ids=frozenset({"other-case-review"}))
        self.start(cn.profile, Clock(research.CUTOFF), config)
        cn_port, cn_clock, cn_app = self.port, self.clock, self.app
        cn_handle = self.session()["m3_cases"][0]["case_id"]
        self.assertEqual(ph.identity["sku_id"], cn.identity["sku_id"])
        self.assertNotEqual(ph_handle, cn_handle)
        self.assertIsNone(self.inspect(cn_handle, idempotency_key=key)["lookup"])
        cn_request = self.validate(cn_handle, "cn_choice", {"choice": "prepare", "reason_id": "other-case-review"})
        cn_result = self.event(cn_request, key)
        self.assertNotEqual(ph_result["attempt_id"], cn_result["attempt_id"])
        for port, clock, app, local, foreign, owned, foreign_result in (
            (cn_port, cn_clock, cn_app, cn_handle, ph_handle, cn_result, ph_result),
            (ph_port, ph_clock, ph_app, ph_handle, cn_handle, ph_result, cn_result),
        ):
            self.port, self.clock, self.app = port, clock, app
            before = snapshot(app.root)
            self.assertEqual(self.inspect(local, idempotency_key=key)["lookup"]["receipt"], owned["receipt"])
            self.call("/api/m3/case?" + urlencode(dict(case_id=foreign, idempotency_key=key)),
                      status=409, code="m1_conflict")
            self.call("/api/m3/reconcile", {"case_id": local, "attempt_id": foreign_result["attempt_id"]},
                      status=422, code="M3_INVALID_EVIDENCE")
            self.assertEqual(snapshot(app.root), before)
        print("ISOLATION cross_line_same_sku_same_key=1", flush=True)

    def test_cn_initial_listing_and_same_screen_defer(self):
        fixture = fixtures.cn_fixture.ListingCase()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        case = fixture.case
        fixture.intake()
        OWNED.add(case.root)
        config = CaseConfig(case.identity, "b" * 32, case.store, fixture.checkpoint,
                            fixtures.cn_fixture.EffectCheckpoint(case.profile), cn_context=case.context,
                            cn_cutoff=fixtures.cn_fixture.CUTOFF, cn_listing_checkpoint=fixture.effects_checkpoint,
                            cn_reason_ids=frozenset({"reviewed"}))
        self.start(case.profile, Clock(config.cn_cutoff), config)
        case_id = self.session()["m3_cases"][0]["case_id"]
        before = snapshot(case.profile)
        initial = self.inspect(case_id)
        self.assertIsNone(initial["decision_id"])
        self.assertEqual(initial["status"], "READY")
        self.assertEqual(snapshot(case.profile), before)
        req = self.validate(case_id, "cn_choice", {"choice": "prepare", "reason_id": "reviewed"})
        self.assertIsNone(req["decision_id"])
        for reason in ("unknown-reason", "other-case-review"):
            bad = req | {"choices": req["choices"] | {"reason_id": reason}}
            for path in ("validate", "event"):
                payload = bad if path == "validate" else bad | {"idempotency_key": "prepared"}
                stale = payload | {"expected_revision": payload["expected_revision"] + 1}
                self.call("/api/m3/" + path, stale, status=409, code="M3_STALE_PREVIEW")
                result = self.call("/api/m3/" + path, payload, status=422, code="M3_INVALID_EVIDENCE")
                self.assertEqual(result["field_errors"], ["choices.reason_id"])
        self.assertEqual(snapshot(case.profile), before)
        preparation = self.event(req, "prepared")
        started = self.inspect(case_id, idempotency_key="prepared")
        prepared = preparation["receipt"]["data"]["decision_id"]
        for result in (preparation, started["lookup"], self.call("/api/m3/reconcile",
                {"case_id": case_id, "attempt_id": preparation["attempt_id"]})):
            self.assert_projection(result, started, status="SETTLED", reuse=True)
            self.assertEqual(result["receipt"], preparation["receipt"])
        self.event(req, "prepared", status=422, code="M3_INVALID_EVIDENCE", samples=1)
        req = self.validate(case_id, "cn_listing", fixtures.cn_fixture.SNAPSHOT)
        self.assertEqual(req["decision_id"], prepared)
        listed = self.event(req, "listing")
        after_listing = self.inspect(case_id, idempotency_key="listing")
        for result in (listed, after_listing["lookup"], self.call("/api/m3/reconcile",
                {"case_id": case_id, "attempt_id": listed["attempt_id"]})):
            self.assert_projection(result, after_listing, status="SETTLED", reuse=True)
            self.assertEqual(result["receipt"], listed["receipt"])
            self.assertEqual(result["source_refs"], listed["source_refs"])
        defer = self.validate(case_id, "cn_choice", {"choice": "defer", "reason_id": "reviewed"})
        deferred = self.event(defer, "defer")
        stopped = self.inspect(case_id, idempotency_key="defer")
        self.assert_projection(deferred, stopped, status="SETTLED", reuse=False)
        self.assert_projection(stopped["lookup"], stopped, status="HISTORICAL")
        self.assertFalse(stopped["lookup"]["reuse_allowed"])
        self.assertEqual(stopped["lookup"]["receipt"], deferred["receipt"])
        successor = deferred["receipt"]["data"]["decision_id"]
        self.event(req, "listing", status=409, code="M3_BLOCKED_HISTORICAL")
        self.event(req | {"decision_id": successor}, "other", status=422,
                   code="M3_BLOCKED_INELIGIBLE_DECISION")
        self.assertEqual(self.inspect(case_id)["status"], "HISTORICAL")

    def start_cn_choice(self):
        fixture = fixtures.cn_fixture.ListingCase()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        case = fixture.case
        OWNED.add(case.root)
        print(f"DISPOSABLE_ROOT {case.root}", flush=True)
        cutoff = fixtures.cn_fixture.CUTOFF
        config = CaseConfig(case.identity, "b" * 32, case.store, fixture.checkpoint,
                            fixtures.cn_fixture.EffectCheckpoint(case.profile), cn_context=case.context,
                            cn_cutoff=cutoff, cn_listing_checkpoint=fixture.effects_checkpoint,
                            cn_reason_ids=frozenset({"reviewed"}))
        self.start(case.profile, Clock(cutoff), config)
        return fixture, self.session()["m3_cases"][0]["case_id"]

    def test_cn_choice_get_expiry_at_equality(self):
        for prepared in (False, True):
            with self.subTest(prepared=prepared):
                fixture, ident = self.start_cn_choice()
                receipt = None
                if prepared:
                    fixture.intake()
                    req = self.validate(ident, "cn_choice", {"choice": "prepare", "reason_id": "reviewed"})
                    receipt = self.event(req, "prepare")["receipt"]
                    self.assertTrue(self.inspect(ident, idempotency_key="prepare")["lookup"]["reuse_allowed"])
                listing_request = (self.validate(ident, "cn_listing", fixtures.cn_fixture.SNAPSHOT)
                                   if prepared else None)
                self.clock.value = fixtures.cn_fixture.EXPIRY
                before = snapshot(fixture.case.root)
                if listing_request:
                    stale = listing_request | {"expected_revision": listing_request["expected_revision"] + 1}
                    self.call("/api/m3/validate", stale, status=422, code="M3_INVALID_EVIDENCE")
                    self.event(stale, "listing", status=422, code="M3_INVALID_EVIDENCE")
                view = self.inspect(ident, idempotency_key="prepare")
                self.assertEqual(view["blockers"], ["CN_SCREENING_EXPIRED"])
                self.assertFalse(view["reuse_allowed"])
                if prepared:
                    self.assertFalse(view["history"][0]["reuse_allowed"])
                    self.assertFalse(view["lookup"]["reuse_allowed"])
                    self.assertEqual(view["lookup"]["receipt"], receipt)
                else:
                    self.assertEqual(view["status"], "BLOCKED")
                    self.assertIsNone(view["lookup"])
                self.assertEqual(snapshot(fixture.case.root), before)

    def test_cn_choice_http_reconciliation_requires_eligible_pins(self):
        for actor in ("prepare", "defer"):
            for fault in ("absent", "expired", "stale", "current"):
                with self.subTest(actor=actor, fault=fault):
                    fixture, ident = self.start_cn_choice()
                    if actor == "defer":
                        req = self.validate(ident, "cn_choice", {"choice": "prepare", "reason_id": "reviewed"})
                        self.event(req, "prepare")
                    req = self.validate(ident, "cn_choice", {"choice": actor, "reason_id": "reviewed"})
                    publish = cn_choice._Choice.publish

                    def interrupt(state, attempt_id, now):
                        if fault != "absent":
                            publish(state, attempt_id, now)
                        raise RuntimeError("interrupted choice")

                    with patch.object(cn_choice._Choice, "publish", interrupt):
                        self.event(req, "interrupted", status=500, code="internal_error")
                    state = self.inspect(ident, idempotency_key="interrupted")
                    pending = state["lookup"]
                    self.assert_projection(pending, state, status="UNCERTAIN", reuse=False)
                    if fault == "current":
                        locked = snapshot(fixture.case.root)
                        self.assert_locked(req, "interrupted")
                        self.assertEqual(snapshot(fixture.case.root), locked)
                    attempt = {"case_id": ident, "attempt_id": pending["attempt_id"]}
                    if fault == "expired":
                        self.clock.value = fixtures.cn_fixture.EXPIRY
                    if fault == "stale":
                        fixture.intake()
                    before = snapshot(fixture.case.root)
                    journal = fixture.case.profile / "m3-journal"
                    count = len(list(journal.iterdir()))
                    if fault == "current":
                        recovered = self.call("/api/m3/reconcile", attempt)
                        self.assertTrue(recovered["created"])
                        self.assert_projection(recovered, self.inspect(ident), status="SETTLED", reuse=actor == "prepare")
                        self.assertEqual(len(list(journal.iterdir())), count + 1)
                        self.assertEqual(json.loads(sorted(journal.iterdir())[-1].read_bytes())
                                         ["event"]["kind"], "RESOLUTION")
                        if actor == "prepare":
                            self.assertFalse(self.call("/api/m3/reconcile", attempt)["created"])
                        else:
                            self.call("/api/m3/reconcile", attempt, status=422,
                                      code="M3_BLOCKED_INELIGIBLE_DECISION")
                        self.assertEqual(len(list(journal.iterdir())), count + 1)
                        continue
                    if fault == "absent":
                        reply = self.call("/api/m3/reconcile", attempt)
                        self.assertEqual(reply["status"], "UNCERTAIN")
                        self.assertFalse(reply["created"])
                    else:
                        status, code = ((422, "M3_INVALID_EVIDENCE") if fault == "expired"
                                        else (409, "M3_STALE_PREVIEW"))
                        self.call("/api/m3/reconcile", attempt, status=status, code=code)
                    lookup = self.inspect(ident, idempotency_key="interrupted")["lookup"]
                    self.assertEqual(lookup["attempt_id"], pending["attempt_id"])
                    self.assertEqual(lookup["status"], "UNCERTAIN")
                    self.assertIsNone(lookup.get("receipt"))
                    self.assertEqual(snapshot(fixture.case.root), before)

    def test_cn_listing_reconciliation_requires_current_proof(self):
        for fault in ("expired", "superseded", "current"):
            with self.subTest(fault=fault):
                fixture = fixtures.cn_fixture.ListingCase()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                case = fixture.case
                cutoff = fixtures.cn_fixture.CUTOFF
                now = datetime.fromisoformat(cutoff)
                later = (now + timedelta(seconds=1)).isoformat()
                windows = {"readback": {"expiry": later}} if fault == "expired" else None
                source = fixture.intake(windows=windows)
                fixture.parent()
                OWNED.add(case.root)
                config = CaseConfig(case.identity, "b" * 32, case.store, fixture.checkpoint,
                                    fixtures.cn_fixture.EffectCheckpoint(case.profile),
                                    cn_context=case.context, cn_cutoff=cutoff,
                                    cn_listing_checkpoint=fixture.effects_checkpoint,
                                    cn_reason_ids=frozenset({"reviewed"}))
                self.start(case.profile, Clock(cutoff), config)
                case_id = self.session()["m3_cases"][0]["case_id"]
                request = self.validate(case_id, "cn_listing", fixtures.cn_fixture.SNAPSHOT)
                publish = listing._Listing.publish_effect

                def interrupt(state, effect):
                    publish(state, effect)
                    raise RuntimeError("interrupted after durable proof")

                with patch.object(listing._Listing, "publish_effect", interrupt):
                    self.event(request, "listing", status=500, code="internal_error")
                state = self.inspect(case_id, idempotency_key="listing")
                pending = state["lookup"]
                self.assert_projection(pending, state, status="UNCERTAIN", reuse=False)
                if fault == "current":
                    locked = snapshot(case.profile)
                    self.assert_locked(request, "listing")
                    self.assertEqual(snapshot(case.profile), locked)
                attempt = {"case_id": case_id, "attempt_id": pending["attempt_id"]}
                self.clock.value = later
                if fault == "superseded":
                    case.add("listing", fixtures.cn_fixture.SNAPSHOT["snapshot_id"],
                             fixtures.cn_fixture.SNAPSHOT, revision=2, previous=source,
                             observed=later, received=later, cutoff=later, recorded=later)
                before = snapshot(case.profile)
                if fault == "current":
                    self.assertTrue(self.call("/api/m3/reconcile", attempt)["created"])
                    self.assertFalse(self.call("/api/m3/reconcile", attempt)["created"])
                else:
                    status, code = ((422, "M3_INVALID_EVIDENCE") if fault == "expired"
                                    else (409, "M3_STALE_PREVIEW"))
                    denial = self.call("/api/m3/reconcile", attempt, status=status, code=code)
                    self.assertEqual(denial["field_errors"], ["attempt_id"])
                    self.assertEqual(snapshot(case.profile), before)

    def test_ph_screening_succession_clock_and_precedence(self):
        case = fixtures.Case(self, "PH")
        case.add("content_package", "v1", case.package())
        self.start(case.app.tasks_dir.parent, Clock(case.clock), self.config(case))
        first = self.session()["m3_cases"][0]["case_id"]
        req = self.validate(first, "content_v1", fixtures.FIRST)
        before = snapshot(self.app.root)
        self.clock.value = (datetime.fromisoformat(case.clock) - timedelta(seconds=1)).isoformat()
        self.event(req | {"decision_id": UNKNOWN}, "old", status=422, code="CLOCK_ROLLBACK")
        self.assertEqual(snapshot(self.app.root), before)
        second_screen = case.fixture.case.successor(stop=True)
        case.base["ph"]["case_bindings"][second_screen] = case.identity
        self.clock.value = case.fixture.case.now
        second = self.session()["m3_cases"][0]["case_id"]
        self.assertNotEqual(first, second)
        self.event(req, "old", status=409, code="m1_conflict")
        renewal = req | {"case_id": second}
        before = snapshot(self.app.root)
        self.event(renewal | {"decision_id": UNKNOWN}, "new", status=422, code="M3_INVALID_EVIDENCE")
        self.call("/api/m3/reconcile", {"case_id": second, "attempt_id": UNKNOWN},
                  status=422, code="M3_INVALID_EVIDENCE")
        self.event(renewal, "old", status=422, code="M3_BLOCKED_INELIGIBLE_DECISION")
        self.assertEqual(snapshot(self.app.root), before)
        stop = case.fixture.case.app.m1.record_system_stop(second_screen, parent_decision_id=case.decision, idempotency_key="stop",
            reason="Sourced synthetic stop", now=self.clock.value)[0]["decision_id"]
        for key in ("old", "new"):
            self.event(renewal, key, status=409, code="M3_BLOCKED_HISTORICAL")
            self.event(renewal | {"decision_id": stop}, key, status=422,
                       code="M3_BLOCKED_INELIGIBLE_DECISION")
        current = self.inspect(second)
        self.assertEqual(current["status"], "HISTORICAL")
        self.assertEqual(len(current["history"]), 2)
        self.assertTrue(all(not row["reuse_allowed"] for row in current["history"]))

    def test_ph_renewal_and_missing_link(self):
        case = fixtures.Case(self, "PH")
        case.add("content_package", "v1", case.package())
        self.start(case.app.tasks_dir.parent, Clock(case.clock), self.config(case))
        first = self.session()["m3_cases"][0]["case_id"]
        request = self.validate(first, "content_v1", fixtures.FIRST)
        successor = case.fixture.case.successor()
        self.clock.value = case.fixture.case.now
        self.assertEqual(self.session()["m3_cases"], [])
        self.event(request, "existing", status=409, code="m1_conflict")
        case.base["ph"]["case_bindings"][successor] = case.identity
        second = self.session()["m3_cases"][0]["case_id"]
        self.assertNotEqual(first, second)
        before = snapshot(self.app.root)
        self.event(request | {"case_id": second}, "new", status=409, code="M3_RENEWAL_REQUIRED")
        self.assertEqual(self.inspect(second)["status"], "HISTORICAL")
        self.assertEqual(snapshot(self.app.root), before)

    def test_corrupt_history_precedes_membership(self):
        case = fixtures.Case(self, "CN")
        case.add("content_package", "v1", case.package())
        self.start(case.app.tasks_dir.parent, Clock(case.clock), self.config(case))
        ident = self.session()["m3_cases"][0]["case_id"]
        request = self.validate(ident, "content_v1", fixtures.FIRST)
        journal = sorted((self.app.root / "m3-journal").iterdir())[-1]
        journal.write_bytes(journal.read_bytes()[:-1])
        before = snapshot(self.app.root)
        request["decision_id"] = UNKNOWN
        self.event(request | {"case_id": UNKNOWN}, "key", status=409, code="m1_conflict")
        self.event(request, "key", status=422, code="M3_CORRUPT_HISTORY")
        self.assertEqual(snapshot(self.app.root), before)

    def test_source_tamper_and_business_evidence_both_lines(self):
        for site in ("CN", "PH"):
            with self.subTest(site=site):
                case = fixtures.Case(self, site)
                expiry = (datetime.fromisoformat(case.clock) + timedelta(seconds=1)).isoformat()
                case.add("content_package", "v1", case.package(), expires=expiry)
                self.start(case.app.tasks_dir.parent, Clock(case.clock), self.config(case))
                ident = self.session()["m3_cases"][0]["case_id"]
                request = self.validate(ident, "content_v1", fixtures.FIRST)
                self.event(request, "old")
                self.clock.value = expiry
                before = snapshot(self.app.root)
                for key in ("old", "fresh"):
                    self.event(request | {"choices": fixtures.FIRST | {"hook_id": "h-2"}}, key,
                               status=422, code="M3_INVALID_EVIDENCE")
                self.assertEqual(snapshot(self.app.root), before)
                self.clock.value = case.clock
                source = sorted((self.app.root / "m3-sources").iterdir())[-1]
                source.write_bytes(source.read_bytes() + b" ")
                before = snapshot(self.app.root)
                for decision in (request["decision_id"], UNKNOWN):
                    self.event(request | {"decision_id": decision}, "old", status=422,
                               code="M3_CORRUPT_HISTORY")
                self.call("/api/m3/case?case_id=" + ident, status=422, code="M3_CORRUPT_HISTORY")
                self.assertEqual(snapshot(self.app.root), before)

    def test_pending_recovery_safe_error_and_indirect_negative_control(self):
        case = fixtures.Case(self, "CN")
        case.add("content_package", "v1", case.package())
        config = self.config(case)
        self.start(case.app.tasks_dir.parent, Clock(case.clock), config)
        ident = self.session()["m3_cases"][0]["case_id"]
        req = self.validate(ident, "content_v1", fixtures.FIRST)
        original = case.effects.save

        def after_save(pins):
            original(pins)
            raise RuntimeError("private-path marker")

        with patch.object(case.effects, "save", side_effect=after_save):
            error = self.event(req, "interrupted", status=500, code="internal_error")
        self.assertNotIn("private-path", json.dumps(error))
        pending = self.inspect(ident, idempotency_key="interrupted")["lookup"]
        self.assertEqual(pending["status"], "UNCERTAIN")
        self.event(req, "new", status=409, code="M3_UNCERTAIN_RECONCILIATION_REQUIRED")
        attempt = {"case_id": ident, "attempt_id": pending["attempt_id"]}
        recovered = self.call("/api/m3/reconcile", attempt)
        self.assertTrue(recovered["created"])
        self.assertEqual(recovered["status"], "SETTLED")
        self.assertFalse(self.call("/api/m3/reconcile", attempt)["created"])
        self.assertFalse(self.event(req, "interrupted")["created"])

        def indirect(_case, _key):
            Path(__file__).read_bytes()

        with patch.object(Case, "inspect", indirect):
            self.call("/api/m3/case?case_id=" + ident, status=500, code="internal_error")
        self.assertEqual(HITS.pop(), "forbidden indirect file access")
        print("OPTION_A seeded_indirect_call_detected=1", flush=True)


    def test_server_startup_indirect_negative_control(self):
        profile_path = ROOT / "seed-server"
        profile_path.mkdir()

        def indirect(*_args):
            Path(__file__).read_bytes()

        with patch("server.workflow_m3_route.Route", indirect):
            with self.assertRaisesRegex(AssertionError, "forbidden indirect file access"):
                Workbench(profile_path, option.ROOT, None, None)
        self.assertEqual(HITS.pop(), "forbidden indirect file access")
        print("OPTION_A seeded_server_indirect_call_detected=1", flush=True)


def main():
    global ROOT, fixtures, listing, cn_choice, Handler, Workbench, offline_flags, Case, CaseConfig
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
    static_scan()
    for zone in ("Asia/Manila", "Asia/Shanghai"):
        ZoneInfo(zone)
    sys.path.insert(0, str(option.PRODUCTION))
    sys.addaudithook(audit)
    sys.setprofile(profile)
    setprofile(profile)
    from server import Handler, Workbench
    import verify_m3_content as fixtures
    import workflow_m3_cn_listing as listing
    import workflow_m3_cn_choice as cn_choice
    from workflow_m3_identity import offline_flags
    from workflow_m3_content import _Content
    from workflow_m3_route import Case, CaseConfig

    fixtures.cn_fixture.listing = listing
    fixtures.subject = sys.modules[_Content.__module__]
    with TemporaryDirectory(dir="C:/tmp", prefix="a9-") as path:
        ROOT = Path(path)
        OWNED.add(ROOT)
        print(f"DISPOSABLE_ROOT {ROOT}", flush=True)
        assert len(path) <= 25
        fixtures.ROOT = fixtures.ph_fixture.ROOT = ROOT
        fixtures.cn_research.ROOT = Path("C:/tmp")
        fixtures.OWNED = OWNED
        outcome = unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(VerifyAPI))
        assert not any(p.name == "__pycache__" or p.suffix in {".pyc", ".pyo"} for p in ROOT.rglob("*"))
    assert all(not path.exists() for path in OWNED)
    sys.setprofile(None)
    setprofile(None)
    if not outcome.wasSuccessful() or outcome.skipped:
        return 1
    expected = {"<module>", "__init__", "capability", "dispatch", "preflight", "inspect", "transition", "reconcile"}
    integrations = {"<module>", "configure_m3", "session", "guarded", "get", "post", "finish_listing_denial"}
    assert expected <= {call for module, call in CALLS if module == MODULE}
    assert integrations <= {call for module, call in CALLS if module == "server"}, CALLS
    assert not HITS, HITS
    print(f"OPTION_A runtime_entrypoints={len(expected)} server_entrypoints={len(integrations)} "
          "runtime_hits=0 prod_fixture_reads=0")
    print("ISOLATION owned_roots_absent=1 owned_servers_closed=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
