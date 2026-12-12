"""Frozen local acceptance for the M1 draft HTTP and publication contracts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from socket import SHUT_WR
import stat
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

import verify_m1_seller_mapping as fixture
from verify_m1_seller_draft import DOSSIER, SellerDraftTest
import workflow_m1_draft_route as route
import workflow_ph_listing_library as listing
from workflow_lead_weekly import encode
from workflow_m1_decision import DecisionConflict, STOP
from workflow_m1_draft_route import HISTORICAL, INELIGIBLE
from workflow_m1_seller_draft import DraftError, MISSING_TERMS


PATH = "/api/m1/draft"
INVALID = "m1_invalid_evidence"
ERROR_500 = {"error": {"code": "internal_error", "message": "本机程序未完成请求。"}}
ACTIVE_WRITES = {}
RESERVED_PORTS = set(json.loads((fixture.fixture.ROOT / "tools/dt-client-poster-mvp/workbench-defaults.json")
                                .read_bytes())["reserved_ports"])


def record_writes(event, args):
    if event == "open":
        paths = args[:1] if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND) else ()
    elif event in {"os.rename", "os.link", "os.symlink"}:
        paths = args[:2]
    elif event in {"os.mkdir", "os.rmdir", "os.remove", "os.chmod", "os.utime", "os.truncate"}:
        paths = args[:1]
    else:
        return
    for raw in paths:
        if not isinstance(raw, (str, bytes, os.PathLike)):
            continue
        path = Path(os.path.abspath(os.fsdecode(raw)))
        for root, writes in ACTIVE_WRITES.items():
            if path.is_relative_to(root):
                writes.append((event, path.relative_to(root).as_posix()))


def snapshot(root):
    rows = {}
    def visit(folder):
        for path in folder.iterdir():
            info = path.lstat()
            link = stat.S_ISLNK(info.st_mode)
            directory = stat.S_ISDIR(info.st_mode)
            digest = sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else None
            # Directory byte size is filesystem allocation metadata, not file contents.
            rows[path.relative_to(root).as_posix()] = (link, directory, 0 if directory else info.st_size, digest)
            if directory and not link:
                visit(path)
    visit(root)
    return rows


class DraftRouteTest(unittest.TestCase):
    setUp = fixture.MappingTest.setUp
    workbench = fixture.MappingTest.workbench
    configured = fixture.MappingTest.configured
    screening = fixture.MappingTest.screening
    crosswalk = fixture.MappingTest.crosswalk
    post = fixture.MappingTest.post

    @contextmanager
    def http(self, app, *, peer="127.0.0.1"):
        class TestHandler(fixture.Handler):
            def setup(self):
                super().setup()
                self.client_address = (peer, self.client_address[1])

        with patch("socket.getfqdn", return_value="127.0.0.1"):
            listening = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        with listening as server:
            self.assertNotIn(server.server_port, RESERVED_PORTS)
            server.workbench = app
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                def call(method, path=PATH, payload=None, *, body=None, headers=None, finish_body=False, timeout=8):
                    port = server.server_port
                    host = f"127.0.0.1:{port}"
                    raw = json.dumps(payload).encode() if payload is not None else (body or b"")
                    default = [("Host", host)]
                    if method == "POST":
                        default += [("Origin", f"http://{host}"), ("X-DT-Local", "1"),
                                    ("Content-Type", "application/json"), ("Content-Length", str(len(raw)))]
                    if headers:
                        default = [(key, value) for key, value in default if key not in headers]
                        default += [(key, value.replace("{host}", host))
                                    for key, values in headers.items() for value in values]
                    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
                    try:
                        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
                        for key, value in default:
                            conn.putheader(key, value)
                        conn.endheaders(raw)
                        if finish_body:
                            conn.sock.shutdown(SHUT_WR)
                        response = conn.getresponse()
                        self.assertEqual(response.getheader("Cache-Control"), "no-store")
                        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
                        self.assertEqual(response.getheader("Referrer-Policy"), "no-referrer")
                        self.assertTrue(response.getheader("Content-Security-Policy"))
                        self.assertEqual(response.getheader("Content-Type"), "application/json; charset=utf-8")
                        return response.status, json.loads(response.read())
                    finally:
                        conn.close()
                yield call
            finally:
                server.shutdown()
                thread.join()

    @contextmanager
    def writes(self):
        writes = ACTIVE_WRITES[self.profile] = []
        try:
            yield writes
        finally:
            del ACTIVE_WRITES[self.profile]

    @contextmanager
    def read_only(self):
        before = snapshot(self.profile)
        with self.writes() as writes:
            yield
        self.assertEqual(writes, [])
        self.assertEqual(snapshot(self.profile), before)

    def error(self, response, status, code):
        actual, body = response
        self.assertEqual(actual, status, body)
        self.assertEqual(body.keys(), {"error"})
        self.assertEqual(body["error"].keys(), {"code", "message"})
        self.assertEqual(body["error"]["code"], code)
        self.assertTrue(body["error"]["message"])

    def okay(self, response):
        status, body = response
        self.assertEqual(status, 200, body)
        return body

    def view(self, call, screening, state, reason=None):
        with self.read_only():
            result = self.okay(call("GET", f"{PATH}?screening={screening}"))
        self.assertEqual(result["state"], state)
        self.assertEqual(result["blocked_reason"], reason)
        self.assertIs(result["can_prepare"], state == "READY_TO_PREPARE")
        self.assertIs(result["can_reuse"], state == "LOCAL_SYNTHETIC_DRAFT")
        return result

    def provision(self, *, dossier=True, missing=False, dimensions=True, expires=None, expire_screening=False):
        app = self.configured()
        selection_input = fixture.evidence.selection_input
        if not expire_screening:
            screening = self.screening(app)
        else:
            def shortened_screening(revision):
                return {**selection_input(revision), "next_review_at": expires}
            with patch.object(fixture.evidence, "selection_input", shortened_screening):
                screening = self.screening(app)
        crosswalk = self.crosswalk()
        if dossier:
            source = SellerDraftTest()
            source.setUp()
            self.addCleanup(source.doCleanups)
            seller = crosswalk["seller_identity"] = {**source.seller, "workspace_id": self.context["workspace_id"],
                                                      "seller_shop": self.context["seller_shop"]}
            source.seller = seller
            for item in source.sources.values():
                item.update(seller_identity=seller, observed_at=fixture.evidence.CAPTURED_AT)
            request = source.dossier(expires=expires, missing=missing)
            request["as_of"] = fixture.FIRST
            if not dimensions:
                source.sources[source.spec_ref]["values"]["dimensions_cm"] = None
                request["evidence"]["catalog"]["dimensions_cm"] = None
            for item in source.sources.values():
                app.register_m1_seller_source(item)
            app.intake_m1_seller_dossier(DOSSIER, request)
            crosswalk["dossier_task_id"] = DOSSIER
        else:
            source = None
        app.intake_m1_seller_mapping(screening, crosswalk)
        return app, screening, crosswalk, source

    def decide(self, call, screening, choice="prepare", *, parent=None, key="customer-1"):
        body = self.okay(call("POST", "/api/m1/decision", self.post(screening, choice, parent=parent, key=key)))
        self.assertTrue(body["created"])
        return {"screening": screening, "decision_id": body["decision"]["decision_id"]}

    def folder(self, app, payload):
        return app.tasks_dir / app.m1_draft.store.draft_task_id(payload["decision_id"])

    def test_unconfigured_and_source_custody(self):
        app = self.workbench()
        screening = "a" * 32
        with self.http(app) as call, self.read_only():
            self.error(call("GET", f"{PATH}?screening={screening}"), 409, "m1_workspace_required")
            self.error(call("POST", PATH, {"screening": screening, "decision_id": "b" * 32}),
                       409, "m1_workspace_required")
        sources = app.m1_draft.sources
        sources.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            self.workbench()
        sources.unlink()
        sources.symlink_to(app.tasks_dir, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.workbench()
        sources.unlink() if os.name != "nt" else sources.rmdir()

        app, _, _, source = self.provision()
        item = source.sources[source.catalog_ref]
        self.assertEqual(app.m1_draft.load_seller_source(source.catalog_ref), item)
        self.assertIsNone(app.m1_draft.load_seller_source("unknown-ref"))
        with self.read_only():
            app.register_m1_seller_source(deepcopy(item))
            with self.assertRaises(DecisionConflict):
                app.register_m1_seller_source({**item, "values": dict.fromkeys(item["values"], [])})
            with self.assertRaises(ValueError):
                app.register_m1_seller_source({**item, "valid_until": item["observed_at"]})

    def test_wire_validation(self):
        app = self.workbench()
        screening, decision = "a" * 32, "b" * 32
        payload = {"screening": screening, "decision_id": decision}
        with self.http(app, peer="127.0.0.2") as call, self.read_only():
            self.error(call("GET", f"{PATH}?screening={screening}"), 403, "m1_loopback_required")
            self.error(call("POST", PATH, payload), 403, "m1_loopback_required")
        with self.http(app) as call, self.read_only():
            cases = [
                ("Host", [], 403, "invalid_host"),
                ("Host", ["wrong"], 403, "invalid_host"),
                ("Host", ["{host}", "{host}"], 403, "invalid_host"),
                ("Origin", ["http://outside.invalid"], 403, "invalid_origin"),
                ("Origin", ["http://{host}", "http://{host}"], 403, "invalid_origin"),
                ("Content-Length", ["2", "2"], 400, "invalid_payload"),
                ("Transfer-Encoding", ["chunked"], 400, "invalid_payload"),
            ]
            for key, values, status, code in cases:
                with self.subTest(header=key, values=values):
                    self.error(call("POST", PATH, payload, headers={key: values}), status, code)
                    self.error(call("GET", f"{PATH}?screening={screening}", headers={key: values}), status, code)
            self.error(call("GET", f"{PATH}?screening={screening}", body=b"{}", headers={"Content-Length": ["2"]}),
                       400, "invalid_payload")
            self.error(call("POST", PATH, payload, headers={"Origin": []}), 403, "m1_same_origin_required")
            for key in ("X-DT-Local", "Content-Type"):
                value = "1" if key == "X-DT-Local" else "application/json"
                for values in ([], ["wrong"], [value, value]):
                    self.error(call("POST", PATH, payload, headers={key: values}), 403, "invalid_request")
            for values in ([], ["-1"], ["+2"], ["1"], ["12x"], ["12289"]):
                self.error(call("POST", PATH, payload, headers={"Content-Length": values}), 400, "invalid_payload")
            duplicate = f'{{"screening":"{screening}","decision_id":"{decision}","decision_id":"{decision}"}}'
            for raw in (b"{{", b"[]", b'"x"', b"null", b'{"a":{"key":1,"key":2}}', duplicate.encode(),
                        b'{"a":NaN}', b'{"a":"\xff"}', b" " * 12289):
                self.error(call("POST", PATH, body=raw), 400, "invalid_payload")

    def test_parameters_and_clock_rollback(self):
        app, screening, _, _ = self.provision()
        with self.http(app) as call:
            payload = self.decide(call, screening)
            self.okay(call("POST", PATH, payload))
            with self.read_only():
                for query in ("now=1900-01-01", "now=", "n%6Fw=", "now"):
                    for method, path, args in (("POST", f"{PATH}?{query}", payload),
                                               ("GET", f"{PATH}?screening={screening}&{query}", None)):
                        response = call(method, path, args)
                        self.error(response, 422, INVALID)
                        self.assertEqual(response[1]["error"]["message"], "The now query parameter is forbidden.")
                for query in ("", "screening=", "screening=bad", "x=1", f"screening={screening}&x=1",
                              f"screening={screening}&screening={screening}"):
                    self.error(call("GET", f"{PATH}?{query}"), 422, INVALID)
                self.error(call("POST", f"{PATH}?screening={screening}", payload), 422, INVALID)
                for key in ("now", "mode", "seller_shop", "workspace_id", "title", "dimensions_cm",
                            "actor_choice", "reason", "pins"):
                    self.error(call("POST", PATH, {**payload, key: "spoofed"}), 422, INVALID)
                for bad in ({}, {"screening": screening}, {**payload, "screening": ""},
                            {**payload, "decision_id": "x"}, {**payload, "decision_id": "f" * 32}):
                    self.error(call("POST", PATH, bad), 422, INVALID)
                self.now = (datetime.fromisoformat(self.now) - timedelta(seconds=1)).isoformat()
                self.error(call("GET", f"{PATH}?screening={screening}"), 422, INVALID)
                self.error(call("POST", PATH, payload), 422, INVALID)

    def test_body_deadline_releases_gate_for_concurrent_request(self):
        app, screening, _, _ = self.provision()
        started = Event()
        read_body = route._read_body

        def observe_read(handler, length):
            started.set()
            return read_body(handler, length)

        length = {"Content-Length": ["100"]}
        with self.http(app) as call, self.read_only():
            self.error(call("POST", PATH, body=b"{", headers=length, finish_body=True), 400, "invalid_payload")
            with patch.object(route, "_read_body", side_effect=observe_read), ThreadPoolExecutor(max_workers=2) as pool:
                upload = pool.submit(call, "POST", PATH, body=b"{", headers=length, timeout=5)
                self.assertTrue(started.wait(timeout=3))
                read = pool.submit(call, "GET", f"{PATH}?screening={screening}", timeout=5)
                self.error(upload.result(timeout=5), 400, "invalid_payload")
                self.assertEqual(self.okay(read.result(timeout=5))["blocked_reason"], "NO_DECISION")

    def test_pass_one_projection_retry_and_concurrent_preparation(self):
        app, screening, _, source = self.provision()
        with self.http(app) as call:
            self.view(call, screening, INELIGIBLE, "NO_DECISION")
            payload = self.decide(call, screening)
            self.view(call, screening, "READY_TO_PREPARE")
            barrier = Barrier(2, timeout=5)

            def prepare():
                barrier.wait()
                return self.okay(call("POST", PATH, payload))

            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [pool.submit(prepare) for _ in range(2)]
                first, replay = sorted((request.result() for request in requests), key=lambda row: not row["created"])
            self.assertIs(first["created"], True)
            self.assertEqual(replay, {**first, "created": False})
            self.assertEqual(len(list(self.folder(app, payload).iterdir())), 3)
            draft = first["draft"]
            self.assertEqual(draft["title"], source.copy["PC-TITLE-COMPOSED"]["text"])
            self.assertEqual(draft["description"], source.copy["PC-DIM-DRAFT"]["text"])
            self.assertEqual((draft["dimensions_cm"], draft["dimensions_unit"]), ([24, 16, 9], "cm"))
            self.assertEqual(draft["seller_source_sha256"],
                             {ref: sha256(encode(row)).hexdigest() for ref, row in source.sources.items()})
            self.assertEqual(draft["policy_facts"], dict.fromkeys(("certification", "cod", "delivery", "returns")))
            self.assertIsNone(draft["search_volume"])
            self.assertEqual(draft["search_volume_status"], "UNKNOWN")
            for key in ("listing_publish_allowed", "execution_authorized", "native_review_verified",
                        "platform_policy_verified", "model_called", "provider_called"):
                self.assertIs(draft[key], False)
            self.assertEqual(draft["seller_identity"], source.seller)
            self.assertEqual(draft["search_terms"], source.sources[source.catalog_ref]["values"]["search_terms"])
            self.assertEqual(draft["hashtags"], source.sources[source.catalog_ref]["values"]["hashtags"])
            self.assertEqual((draft["draft_state"], draft["reuse_allowed"]), ("CURRENT", True))
            for forbidden in (*fixture.evidence.EXACT, "CN", "near-match"):
                self.assertNotIn(forbidden, json.dumps(draft))
            self.assertEqual(self.view(call, screening, "LOCAL_SYNTHETIC_DRAFT")["current_draft"], draft)
            with self.read_only():
                self.assertEqual(self.okay(call("POST", PATH, payload)), replay)

    def test_unknown_dimensions_stay_null(self):
        app, screening, _, _ = self.provision(dimensions=False)
        with self.http(app) as call:
            draft = self.okay(call("POST", PATH, self.decide(call, screening)))["draft"]
            for key in ("dimensions_cm", "dimensions_unit", "description"):
                self.assertIsNone(draft[key])

    def test_defer_blocks_draft(self):
        self.check_blocked("defer", INELIGIBLE)

    def test_unlinked_dossier_blocks_draft(self):
        self.check_blocked("prepare", MISSING_TERMS, dossier=False)

    def test_missing_seller_terms_block_draft(self):
        self.check_blocked("prepare", MISSING_TERMS, missing=True)

    def check_blocked(self, choice, expected, **options):
        app, screening, _, _ = self.provision(**options)
        with self.http(app) as call:
            payload = self.decide(call, screening, choice)
            self.view(call, screening, expected, expected)
            with self.read_only():
                self.error(call("POST", PATH, payload), 422, expected)
            self.assertFalse(os.path.lexists(self.folder(app, payload)))

    def test_pass_two_stops_before_and_after_recording_with_expired_predecessor(self):
        app, first, crosswalk, source = self.provision(expires=fixture.LATER, expire_screening=True)
        first_link, _ = app.m1._read_link(first)
        with self.http(app) as call:
            previous = self.decide(call, first)
            self.okay(call("POST", PATH, previous))
            saved = snapshot(self.folder(app, previous))
            self.now = fixture.LATER
            second = self.screening(app, 2)
            app.intake_m1_seller_mapping(second, {**crosswalk, "mapping_revision": 2, "dossier_task_id": None},
                                         previous_screening=first)
            mapping_receipt = app.tasks_dir / first_link["mapping"]["task_id"] / fixture.mapping.RECEIPT
            dossier_receipt = app.tasks_dir / DOSSIER / listing.FILES["receipt"]
            for receipt in (mapping_receipt, dossier_receipt):
                with self.subTest(historical_receipt=receipt.name):
                    self.check_historical_receipt(call, receipt, {**previous, "screening": second})
            with self.read_only():
                self.error(call("GET", f"{PATH}?screening={first}"), 409, "m1_conflict")
                self.error(call("POST", PATH, previous), 409, "m1_conflict")
                self.error(call("POST", PATH, {**previous, "screening": second}), 422, INELIGIBLE)
            pre_stop = self.view(call, second, INELIGIBLE, STOP)
            self.assertEqual(pre_stop["system_block"], STOP)
            self.assertEqual(len(pre_stop["revision_history"]), 1)
            self.assertEqual(pre_stop["drafts"][0]["draft_state"], "HISTORICAL")
            stop, created = app.record_m1_system_stop(second, parent_decision_id=previous["decision_id"],
                                                     idempotency_key="stop", reason="Sourced supply hit.")
            self.assertTrue(created)
            later = self.view(call, second, INELIGIBLE, STOP)
            self.assertEqual(later["current_decision_id"], stop["decision_id"])
            self.assertEqual(later["current_decision_revision"], 2)
            self.assertIsNone(later["current_actor_choice"])
            self.assertIsNone(later["current_draft"])
            self.assertEqual(later["drafts"], pre_stop["drafts"])
            self.assertFalse(later["drafts"][0]["reuse_allowed"])
            self.assertEqual([row["decision_revision"] for row in later["revision_history"]], [2, 1])
            with self.read_only():
                self.error(call("POST", PATH, {**previous, "screening": second}), 409, HISTORICAL)
                self.error(call("POST", PATH, {"screening": second, "decision_id": stop["decision_id"]}),
                           422, INELIGIBLE)
            for receipt in (mapping_receipt, dossier_receipt):
                with self.subTest(post_stop_receipt=receipt.name):
                    self.check_historical_receipt(call, receipt, {**previous, "screening": second})
            stopped = {"screening": second, "decision_id": stop["decision_id"]}
            self.folder(app, stopped).mkdir()
            self.invalid_for_both(call, stopped)
            self.folder(app, stopped).rmdir()
            with self.assertRaisesRegex(DraftError, HISTORICAL):
                app.m1_draft.store.reuse(crosswalk["loop_product_id"], previous["decision_id"],
                                         mode="offline", now=self.now)
            self.assertEqual(snapshot(self.folder(app, previous)), saved)

        restarted = self.workbench()
        with self.http(restarted) as call:
            self.assertEqual(self.view(call, second, INELIGIBLE, STOP), later)
        self.assertEqual(snapshot(self.folder(restarted, previous)), saved)
        with TemporaryDirectory(dir=fixture.fixture.HERE) as another:
            other = self.configured(Path(another))
            same_sku = {**crosswalk["seller_identity"], "workspace_id": self.context["workspace_id"]}
            self.assertNotEqual(same_sku, crosswalk["seller_identity"])
            with self.http(other) as call:
                for screening in (first, second):
                    self.error(call("GET", f"{PATH}?screening={screening}"), 409, "m1_conflict")
                    self.error(call("POST", PATH, {**previous, "screening": screening}), 409, "m1_conflict")
            self.assertIsNone(other.m1_draft.load_seller_source(later["drafts"][0]["spec_source_ref"]))
            self.assertFalse(self.folder(other, previous).exists())
            for item in source.sources.values():
                with self.assertRaises(ValueError):
                    other.register_m1_seller_source(item)
                other.register_m1_seller_source({**item, "seller_identity": same_sku})

    def check_historical_receipt(self, call, receipt, payload):
        raw = receipt.read_bytes()
        try:
            receipt.write_bytes(raw + b" ")
            self.invalid_for_both(call, payload)
        finally:
            receipt.write_bytes(raw)

    def test_non_red_line_successor_requires_new_decision(self):
        app, first, crosswalk, _ = self.provision()
        with self.http(app) as call:
            previous = self.decide(call, first)
            self.okay(call("POST", PATH, previous))
            self.now = fixture.LATER
            candidate = fixture.evidence.selection_input(2)["candidates"][0]
            candidate["boolean_gates"]["unstable_supply"]["hit"] = False
            second = self.screening(app, 2, candidate_changes=candidate)
            app.intake_m1_seller_mapping(second, crosswalk, previous_screening=first)
            view = self.view(call, second, HISTORICAL, "RENEWAL_PENDING")
            self.assertEqual(view["drafts"][0]["draft_state"], "HISTORICAL")
            self.assertFalse(view["drafts"][0]["reuse_allowed"])
            with self.read_only():
                self.error(call("POST", PATH, {**previous, "screening": second}), 409, HISTORICAL)

    def test_customer_switch_and_full_history_tamper_preflight(self):
        app, screening, _, _ = self.provision()
        with self.http(app) as call:
            first = self.decide(call, screening)
            self.okay(call("POST", PATH, first))
            draft_json = self.folder(app, first) / listing.FILES["json"]
            raw = draft_json.read_bytes()
            draft_json.write_bytes(raw + b" ")
            with self.read_only():
                self.error(call("GET", f"{PATH}?screening={screening}"), 422, INVALID)
                self.error(call("POST", PATH, first), 422, INVALID)
            draft_json.write_bytes(raw)
            second = self.decide(call, screening, "defer", parent=first["decision_id"], key="customer-2")
            blocked = self.view(call, screening, INELIGIBLE, INELIGIBLE)
            self.assertEqual(blocked["drafts"][0]["draft_state"], "HISTORICAL")
            third = self.decide(call, screening, parent=second["decision_id"], key="customer-3")
            draft_json.write_bytes(raw + b" ")
            with self.read_only():
                self.error(call("GET", f"{PATH}?screening={screening}"), 422, INVALID)
                self.error(call("POST", PATH, third), 422, INVALID)
            self.assertFalse(os.path.lexists(self.folder(app, third)))
            draft_json.write_bytes(raw)
            self.okay(call("POST", PATH, third))
            view = self.view(call, screening, "LOCAL_SYNTHETIC_DRAFT")
            self.assertEqual([(row["decision_revision"], row["draft_state"]) for row in view["drafts"]],
                             [(3, "CURRENT"), (1, "HISTORICAL")])
            self.assertEqual([row["decision_revision"] for row in view["revision_history"]], [3, 2, 1])
            with self.read_only():
                self.error(call("POST", PATH, first), 409, HISTORICAL)

    def test_tampered_evidence_partial_and_rogue_drafts(self):
        app, screening, _, source = self.provision()
        with self.http(app) as call:
            payload = self.decide(call, screening)
            route = app.m1_draft
            source_file = next(path for path in route.sources.glob("*.json")
                               if json.loads(path.read_bytes())["source_ref"] == source.catalog_ref)
            dossier = app.tasks_dir / DOSSIER
            mapping = next(app.tasks_dir.glob("*/m1-seller-mapping.json"))
            for path in (source_file, dossier / listing.FILES["json"], dossier / listing.FILES["receipt"], mapping,
                         mapping.with_name("m1-seller-mapping-receipt.json")):
                with self.subTest(path=path.name):
                    raw = path.read_bytes()
                    path.write_bytes(raw + b"x")
                    self.invalid_for_both(call, payload)
                    path.write_bytes(raw)
            raw = source_file.read_bytes()
            source_file.unlink()
            self.invalid_for_both(call, payload)
            target = route.sources / "redirect-target.json"
            target.write_bytes(raw)
            source_file.symlink_to(target)
            self.invalid_for_both(call, payload)
            source_file.unlink()
            target.unlink()
            source_file.write_bytes(raw)
            changed = json.loads(raw)
            changed["values"]["title_terms"].append("different seller term")
            source_file.write_bytes(encode(changed))
            self.invalid_for_both(call, payload)
            source_file.write_bytes(raw)
            self.folder(app, payload).mkdir()
            self.invalid_for_both(call, payload)
            self.folder(app, payload).rmdir()
            defer = self.decide(call, screening, "defer", parent=payload["decision_id"], key="customer-2")
            self.folder(app, defer).mkdir()
            self.invalid_for_both(call, defer)

    def invalid_for_both(self, call, payload):
        with self.read_only():
            self.error(call("GET", f"{PATH}?screening={payload['screening']}"), 422, INVALID)
            self.error(call("POST", PATH, payload), 422, INVALID)

    def test_expired_current_dossier_and_source(self):
        app, screening, _, _ = self.provision(expires=fixture.LATER)
        with self.http(app) as call:
            payload = self.decide(call, screening)
            self.okay(call("POST", PATH, payload))
            profile_time = app.m1_draft.load_seller_source(
                self.view(call, screening, "LOCAL_SYNTHETIC_DRAFT")["current_draft"]["spec_source_ref"])
            self.now = profile_time["valid_until"]
            self.assertEqual(self.now, fixture.LATER)
            self.invalid_for_both(call, payload)


    def test_11a_runtime_error_after_publication_and_restart(self):
        self.check_post_publish(RuntimeError(r"injected verify fault at C:\Users\secret\tasks\leak"))

    def test_11b_draft_error_after_publication_and_restart(self):
        self.check_post_publish(DraftError("Listing artifact is incomplete or unavailable. [sentinel-11b]"))

    def test_11c_file_not_found_after_publication_and_restart(self):
        self.check_post_publish(FileNotFoundError("injected missing file sentinel-11c"))

    def test_11d_staging_failure_before_rename(self):
        app, screening, _, _ = self.provision()
        with self.http(app) as call:
            payload, folder = self.ready_to_publish(app, call, screening)
            rename = Path.rename
            injections = []

            def fail_publish(source, target):
                if target == folder:
                    injections.append((source, target, {path.name for path in source.iterdir()}))
                    raise OSError("injected staging rename fault")
                return rename(source, target)

            before = snapshot(self.profile)
            with patch.object(Path, "rename", autospec=True, side_effect=fail_publish), self.writes() as writes:
                self.assertEqual(call("POST", PATH, payload), (500, ERROR_500))
            self.assertEqual(len(injections), 1, "Expected one staging rename fault.")
            staged, target, files = injections[0]
            self.assertEqual(target, folder)
            self.assertTrue(staged.parent.name.startswith(".m1-listing-"))
            self.assertEqual(staged.name, folder.name)
            self.assertEqual(files, set(listing.FILES.values()))
            self.assertTrue(any(".m1-listing-" in path for _, path in writes))
            self.assertFalse(os.path.lexists(folder))
            self.assertEqual(snapshot(self.profile), before)

    def test_11e_existing_draft_failure_inside_save(self):
        app, screening, _, _ = self.provision()
        with self.http(app) as call:
            payload, _ = self.ready_to_publish(app, call, screening)
            self.okay(call("POST", PATH, payload))
            store = app.m1_draft.store
            original_save = store.save
            reuse = store.reuse
            injections = []

            def fail_reuse(case, ident, *, mode, now):
                injections.append((case, ident, mode, now))
                raise FileNotFoundError("existing draft fault")

            def save_with_fault(*args, **kwargs):
                with patch.object(store, "reuse", side_effect=fail_reuse):
                    return original_save(*args, **kwargs)

            with self.read_only(), patch.object(store, "save", side_effect=save_with_fault) as save, \
                    patch.object(store, "reuse", wraps=reuse) as preflight:
                self.assertEqual(call("POST", PATH, payload), (500, ERROR_500))
            save.assert_called_once()
            preflight.assert_called_once()
            self.assertEqual(injections, [("clip-case", payload["decision_id"], "offline", self.now)],
                             "Expected one reuse fault inside the existing draft save.")

    def test_11f_tamper_after_failed_publication_verification(self):
        self.check_post_publish(RuntimeError("fault before tamper control"), tamper=True)

    def ready_to_publish(self, app, call, screening):
        payload = self.decide(call, screening)
        self.view(call, screening, "READY_TO_PREPARE")
        folder = self.folder(app, payload)
        self.assertFalse(os.path.lexists(folder))
        return payload, folder

    def check_post_publish(self, failure, *, tamper=False):
        app, screening, _, _ = self.provision()
        store = app.m1_draft.store
        captured = {}
        real_publish, real_reuse = store._save_once, store.reuse
        with self.http(app) as call:
            payload, folder = self.ready_to_publish(app, call, screening)
            before = snapshot(self.profile)

            def publish_expected(target, files):
                captured["target"] = target
                captured["existed"] = os.path.lexists(target)
                real_publish(target, files)
                captured["published"] = {key: (target / name).read_bytes() for key, name in listing.FILES.items()}
                captured["bytes"] = files.copy()

            def fail_after_publish(case, ident, **options):
                if ident == payload["decision_id"] and "bytes" in captured and "at_fault" not in captured:
                    captured["at_fault"] = snapshot(self.profile)
                    captured["writes_at_fault"] = len(writes)
                    raise failure
                return real_reuse(case, ident, **options)

            with (self.writes() as writes,
                  patch.object(store, "_save_once", side_effect=publish_expected) as publish,
                  patch.object(store, "reuse", side_effect=fail_after_publish) as reuse,
                  patch.object(store, "save", wraps=store.save) as save):
                self.assertEqual(call("POST", PATH, payload), (500, ERROR_500))
            publish.assert_called_once()
            reuse.assert_called_once()
            save.assert_called_once()
            self.assertEqual(captured["target"], folder)
            self.assertFalse(captured["existed"])
            self.assertEqual(captured["published"], captured["bytes"])
            after = snapshot(self.profile)
            self.assertEqual(after, captured["at_fault"])
            self.assertEqual(writes[captured["writes_at_fault"]:], [], "Profile writes occurred after fault injection.")
            relative = folder.relative_to(self.profile).as_posix()
            self.assertEqual(after.keys() - before.keys(), {relative, *(f"{relative}/{n}" for n in listing.FILES.values())})
            self.assertTrue(all(after.get(key) == value for key, value in before.items()))
            self.assertEqual(after[relative][:2], (False, True))
            self.assertFalse(any(".m1-listing-" in path for path in after))
            raw = captured["bytes"]
            for key, name in listing.FILES.items():
                record = after[f"{relative}/{name}"]
                self.assertEqual(record[:2], (False, False))
                self.assertGreater(record[2], 0)
                self.assertEqual((folder / name).read_bytes(), raw[key])
            self.assertEqual(json.loads(raw["receipt"]), listing._receipt(json.loads(raw["json"]), raw["json"], raw["report"]))
            if tamper:
                path = folder / listing.FILES["receipt"]
                path.write_bytes(raw["receipt"].replace(b"{", b"[", 1))
                self.invalid_for_both(call, payload)
                return

        restarted = self.workbench()
        with self.http(restarted) as call:
            recaptured = self.view(call, screening, "LOCAL_SYNTHETIC_DRAFT")["current_draft"]
            self.assertEqual((recaptured["draft_task_id"], recaptured["draft_state"], recaptured["reuse_allowed"]),
                             (folder.name, "CURRENT", True))
            with self.read_only():
                retry = self.okay(call("POST", PATH, payload))
            self.assertIs(retry["created"], False)
            self.assertEqual(retry["state"], "LOCAL_SYNTHETIC_DRAFT")
            self.assertEqual(retry["draft"], recaptured)
        self.assertEqual(snapshot(self.profile), after)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(fixture.guard)
    sys.addaudithook(record_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DraftRouteTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in fixture.fixture.ROOT.rglob("__pycache__"))
    print(f"__pycache__ directories={caches} egress attempts={len(fixture.EGRESS_ATTEMPTS)}")
    return 0 if result.wasSuccessful() and not caches and not fixture.EGRESS_ATTEMPTS else 1


if __name__ == "__main__":
    raise SystemExit(main())
