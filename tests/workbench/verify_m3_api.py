"""Real loopback verification of M3 Checkpoint A and its offline boundary."""

import ast
from datetime import datetime, timedelta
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

import verify_m3_content as fixtures
import verify_m3_key as option
import workflow_m3_cn_listing as listing
from server import Handler, Workbench
from workflow_m3_identity import offline_flags
from workflow_m3_content import _Content
from workflow_m3_route import Case, CaseConfig


ROOT = None
OWNED = set()
PORTS = {8735, 8769, 8772, 8775, 8778, 8788}
MODULE = "workflow_m3_route"
EXCLUDED = option.EXCLUDED - {"workflow_m3_ph"}
SOURCE = option.PRODUCTION / (MODULE + ".py")
CALLS, HITS = set(), []
BASE = "65325835347e9d3ef2bd1a6a41ab578fe5aa5b4c"
UNKNOWN = "e" * 32


def static_scan():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    assert git

    def run(*args):
        return subprocess.check_output([git, *args], cwd=option.ROOT).decode("utf-8")

    files = [option.ROOT / name for name in run("ls-files", "-z", "--",
             "tools/dt-client-poster-mvp").split("\0") if name.endswith(".py")]
    assert SOURCE in files
    delta = run("diff", "--unified=0", BASE, "--", "tools/dt-client-poster-mvp/server.py")
    touched = {line[1:].strip() for line in delta.splitlines()
               if line.startswith("+") and not line.startswith("+++")}
    banned = option.BLOCKED_NAMES | {"__loader__", "run_path", "run_module", "monotonic_ns"}
    for path in files:
        source = path.read_text(encoding="utf-8")
        server_lines = {i for i, line in enumerate(source.splitlines(), 1)
                        if line.strip() in touched} if path.name == "server.py" else set()
        for node in ast.walk(ast.parse(source)):
            restricted = path == SOURCE or getattr(node, "lineno", None) in server_lines
            for module, member in option.imports(node):
                name = module.split(".")[0]
                assert name not in {"tests", "scripts"} and (module or member not in {"tests", "scripts"})
                if restricted:
                    assert name not in option.BLOCKED_MODULES
                    assert name not in EXCLUDED or member in option.PURE.get(name, ()), (path.name, node.lineno, name, member)
            if restricted and isinstance(node, (ast.Name, ast.Attribute)):
                assert getattr(node, "id", getattr(node, "attr", None)) not in banned, node.lineno
            if restricted and isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not {"tests", "scripts", "fixtures"}.intersection(
                    node.value.replace("\\", "/").split("/")), node.lineno
    print(f"OPTION_A static_files={len(files)} static_hits=0", flush=True)


def attributed(frame):
    while frame:
        if frame.f_globals.get("__name__") in {MODULE, "workflow_m3_transport"}:
            return True
        frame = frame.f_back
    return False


def trap(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _args):
    if event != "call":
        return
    name, call = frame.f_globals.get("__name__"), frame.f_code.co_name
    if name in {MODULE, "workflow_m3_transport"}:
        CALLS.add((name, call))
    if name in EXCLUDED and call not in option.PURE.get(name, ()) and attributed(frame.f_back):
        trap("forbidden delegated call " + name + "." + call)


def audit(event, args):
    if event == "socket.connect":
        assert args[1][0] == "127.0.0.1" and args[1][1] not in PORTS
    if not (event in {"open", "exec", "os.listdir", "os.scandir", "os.system", "os.startfile",
                      "os.exec", "os.spawn", "ctypes.dlopen"} or event.startswith("subprocess.")):
        return
    if not attributed(sys._getframe(1)):
        return
    if event in ("open", "os.listdir", "os.scandir"):
        if type(args[0]) is int:
            return
        path = Path(os.fsdecode(args[0])).absolute()
        if not any(path.is_relative_to(root) for root in OWNED):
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
    def start(self, profile_path, clock, config=None):
        app = Workbench(profile_path, option.ROOT, None, None, m1_clock=clock, m3_case=config)
        clock.app = app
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
                              cn_listing_checkpoint=case.fixture.effects_checkpoint)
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
        if code:
            self.assertEqual(result["error"]["code"], code, result)
        return result

    def session(self):
        return self.call("/api/session")

    def inspect(self, case_id, **query):
        return self.call("/api/m3/case?" + urlencode(dict(case_id=case_id, **query)))

    def validate(self, case_id, operation, choices, *, decision=None):
        state = self.inspect(case_id)
        payload = {key: state[key] for key in ("case_id", "decision_id", "preview_sha256")}
        if decision is not None:
            payload["decision_id"] = decision
        payload.update(expected_revision=state["revision"], operation=operation, choices=choices)
        return self.call("/api/m3/validate", payload, samples=1)["request"]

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
                self.call("/api/m3/case?case_id=" + UNKNOWN, status=409, code="m1_conflict")
                self.event(req | {"decision_id": UNKNOWN}, "key", status=422,
                           code="M3_INVALID_EVIDENCE", samples=1)
                self.event(req | {"expected_revision": 0}, "key", status=409, code="M3_STALE_PREVIEW")
                self.assertEqual(snapshot(self.app.root), before)
                first = self.event(req, "key")
                self.assertTrue(first["created"])
                self.assertEqual(first["status"], "SETTLED")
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
                    if site == "CN":
                        self.assertEqual(case.identity["sku_id"], other_sku)
                if other is None:
                    other = case_id, first["attempt_id"], case.identity["sku_id"]
                self.event(req | {"choices": fixtures.FIRST | {"hook_id": "h-2"}}, "key",
                           status=409, code="M3_IDEMPOTENCY_CONFLICT")
                attempt = {"case_id": case_id, "attempt_id": first["attempt_id"]}
                self.assertEqual(self.call("/api/m3/reconcile", attempt)["receipt"], first["receipt"])
                self.call("/api/m3/reconcile", attempt | {"attempt_id": UNKNOWN},
                          status=422, code="M3_INVALID_EVIDENCE", samples=1)
                self.assertEqual(snapshot(self.app.root), after)

                version = first["receipt"]["data"]["package"]
                evidence = case.observe("obs-1", version)
                observation = self.validate(case_id, "observe", {"version_id": "v1", "observation_id": "obs-1"})
                self.event(observation, "observe")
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

    def test_cn_initial_listing_and_same_screen_defer(self):
        fixture = fixtures.cn_fixture.ListingCase()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        case = fixture.case
        fixture.intake()
        OWNED.add(case.root)
        config = CaseConfig(case.identity, "b" * 32, case.store, fixture.checkpoint,
                            fixtures.cn_fixture.EffectCheckpoint(case.profile), cn_context=case.context,
                            cn_cutoff=fixtures.cn_fixture.CUTOFF, cn_listing_checkpoint=fixture.effects_checkpoint)
        self.start(case.profile, Clock(config.cn_cutoff), config)
        case_id = self.session()["m3_cases"][0]["case_id"]
        before = snapshot(case.profile)
        req = self.validate(case_id, "cn_choice", {"choice": "prepare", "reason_id": "reviewed"})
        self.assertIsNone(req["decision_id"])
        self.assertEqual(snapshot(case.profile), before)
        prepared = self.event(req, "prepared")["receipt"]["data"]["decision_id"]
        self.event(req, "prepared", status=422, code="M3_INVALID_EVIDENCE", samples=1)
        req = self.validate(case_id, "cn_listing", fixtures.cn_fixture.SNAPSHOT)
        self.assertEqual(req["decision_id"], prepared)
        self.assertEqual(self.event(req, "listing")["status"], "SETTLED")
        defer = self.validate(case_id, "cn_choice", {"choice": "defer", "reason_id": "reviewed"})
        successor = self.event(defer, "defer")["receipt"]["data"]["decision_id"]
        self.event(req, "listing", status=409, code="M3_BLOCKED_HISTORICAL")
        self.event(req | {"decision_id": successor}, "other", status=422,
                   code="M3_BLOCKED_INELIGIBLE_DECISION")
        self.assertEqual(self.inspect(case_id)["status"], "HISTORICAL")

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
                                    cn_listing_checkpoint=fixture.effects_checkpoint)
                self.start(case.profile, Clock(cutoff), config)
                case_id = self.session()["m3_cases"][0]["case_id"]
                request = self.validate(case_id, "cn_listing", fixtures.cn_fixture.SNAPSHOT)
                publish = listing._Listing.publish_effect

                def interrupt(state, effect):
                    publish(state, effect)
                    raise RuntimeError("interrupted after durable proof")

                with patch.object(listing._Listing, "publish_effect", interrupt):
                    self.event(request, "listing", status=500, code="internal_error")
                pending = self.inspect(case_id, idempotency_key="listing")["lookup"]
                self.assertEqual(pending["status"], "UNCERTAIN")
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


def main():
    global ROOT
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
    static_scan()
    for zone in ("Asia/Manila", "Asia/Shanghai"):
        ZoneInfo(zone)
    fixtures.cn_fixture.listing = listing
    fixtures.subject = sys.modules[_Content.__module__]
    sys.addaudithook(audit)
    sys.setprofile(profile)
    setprofile(profile)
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
    expected = {"__init__", "capability", "dispatch", "preflight", "inspect", "transition", "reconcile"}
    assert expected <= {call for module, call in CALLS if module == MODULE}
    assert not HITS, HITS
    print(f"OPTION_A runtime_entrypoints={len(expected)} runtime_hits=0 prod_fixture_reads=0")
    print("ISOLATION owned_roots_absent=1 owned_servers_closed=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
