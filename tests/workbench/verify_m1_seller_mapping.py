"""Offline M1 seller mapping acceptance through local intake and HTTP."""

from contextlib import contextmanager
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

EGRESS_ATTEMPTS = []

def guard(event, args):
    if event in {"socket.bind", "socket.connect"}:
        address = args[1]
        if isinstance(address, tuple) and address[0] == "127.0.0.1" and address[1] != 8788:
            return
    elif event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex"}:
        if args[0] == "127.0.0.1":
            return
    elif event not in {"socket.sendto", "socket.gethostbyaddr", "socket.getnameinfo",
                       "subprocess.Popen", "os.system", "os.startfile"}:
        return
    EGRESS_ATTEMPTS.append(event)
    raise AssertionError(f"Unexpected outbound call: {event}")

if __name__ == "__main__":
    sys.addaudithook(guard)

import verify_m1_decision as fixture
import verify_m1_seller_draft as draft_fixture

import m1_evidence_pair as evidence
from server import Handler, Workbench
import workflow_competitor_supplier as supplier
from workflow_lead_weekly import encode
import workflow_m1_decision as decision
import workflow_m1_seller_mapping as mapping
import workflow_selection_screen as selection


FIRST, LATER = evidence.CUTOFFS
PROVISION = {**evidence.PH_SCOPE, "seller_shop": "SYN-seller-shop",
             "source_ref": "SYN-offline-case-owner", "execution_authorized": False}


class MappingTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="m1-d2-", dir=fixture.HERE)
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name).resolve()
        self.now = FIRST

    def workbench(self, profile=None):
        app = Workbench(profile or self.profile, fixture.ROOT, None, None, m1_clock=lambda: self.now)
        self.addCleanup(app.executor.shutdown)
        return app

    def configured(self, profile=None):
        self.context = mapping.provision_workspace(profile or self.profile, **PROVISION)
        return self.workbench(profile)

    @contextmanager
    def http(self, app):
        # Avoid the stdlib server's reverse lookup of its numeric bind address.
        with patch("socket.getfqdn", return_value="127.0.0.1"):
            listening = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        with listening as server:
            self.assertNotEqual(server.server_port, 8788)
            server.workbench = app
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                def call(screening=None, payload=None, *, origin=True, host=None, query=None):
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    address = f"127.0.0.1:{server.server_port}"
                    headers = {"Host": host or address, "Content-Type": "application/json", "X-DT-Local": "1"}
                    if origin:
                        headers["Origin"] = "http://" + address if origin is True else origin
                    path = "/api/m1/decision" if screening is None else f"/api/m1/decision?screening={screening}"
                    if query:
                        path += ("?" if screening is None else "&") + query
                    try:
                        # The origin guard can close before reading a POST body.
                        # Send headers and body together to avoid racing that close on Windows.
                        chunks = []
                        with patch.object(conn, "send", side_effect=chunks.append):
                            conn.request("GET" if payload is None else "POST", path,
                                         None if payload is None else json.dumps(payload), headers)
                        conn.send(b"".join(chunks))
                        response = conn.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        conn.close()
                yield call
            finally:
                server.shutdown()
                thread.join()

    def screening(self, app, revision=1, *, quote_changes=None, unknown=False, label=None,
                  candidate_changes=None):
        # Research uses the existing offline evidence generator. Screening goes through
        # the real Workbench role queue using its saved research result and receipt.
        ident = evidence.RESEARCH_TASKS[revision - 1]
        if ident not in app.store:
            request = evidence.research_input(revision)
            records = {row["task_id"]: (row, evidence.predecessor_pin(row)) for row in evidence.predecessors()}
            if revision > 1:
                previous = evidence.RESEARCH_TASKS[revision - 2]
                folder = app.tasks_dir / previous
                records[previous] = app.store[previous]["result"], evidence.artifact_pin(
                    previous, *(folder.joinpath(supplier.FILES[k]).read_bytes() for k in ("json", "receipt")))

            def load(source_id, site, tool):
                result, pin = records[source_id]
                self.assertEqual((result["site"], result["tool_id"]), (site, tool))
                return result, pin

            folder = app.tasks_dir / ident
            folder.mkdir()
            result, files = supplier.run_workflow(
                fixture.ROOT, "PH", supplier.TOOL, request, folder, (), None,
                linked=supplier.bind("PH", request, load))
            if quote_changes:
                for row in result["products"][0]["suppliers"]:
                    row["quote"].update(quote_changes)
                raw = encode(result)
                files["json"].write_bytes(raw)
                files["receipt"].write_bytes(encode(supplier.receipt(result, raw, files["report"].read_bytes())))
            task = {"id": ident, "site": "PH", "status": "ready", "result": result, "request_id": ident,
                    "local_files": supplier.FILES,
                    "source": {"tool_id": supplier.TOOL, "supplier_pins": result["upstream"]}}
            app.save_task(task)
            app.store[ident] = task
        parameters = evidence.selection_input(revision)
        if label:
            parameters["screening_id"] = label
        if unknown:
            parameters["candidates"][0]["boolean_gates"]["unsupported_claim"] = {"hit": None, "evidence_id": None}
        if candidate_changes:
            parameters["candidates"][0].update(candidate_changes)
        task = app.create_role({"site": "PH", "tool_id": selection.TOOL, "input": parameters,
                                "request_id": parameters["screening_id"]})
        app.executor.submit(lambda: None).result(timeout=8)
        ident = task["id"]
        completed = app.task(ident)
        self.assertEqual(completed["status"], "ready", completed["message"])
        return ident

    def crosswalk(self, **changes):
        observed = dict(zip(decision.RESEARCH_ID, ("PH", *evidence.EXACT)))
        seller = {"site": "PH", "seller_shop": self.context["seller_shop"],
                  "workspace_id": self.context["workspace_id"], "product_id": "SYN-seller-product",
                  "sku_id": "SYN-seller-sku", "sku_revision": 1}
        return {"loop_product_id": "clip-case", "research_identity": observed, "seller_identity": seller,
                "source_ref": "SYN-sourced-crosswalk", "mapping_revision": 1,
                "observed_at": evidence.CAPTURED_AT, "valid_until": evidence.REVIEW_AT,
                "dossier_task_id": None, **changes}

    def post(self, screening, choice="prepare", *, parent=None, key="customer-1", **extra):
        return {"screening": screening, "actor_choice": choice, "parent_decision_id": parent,
                "idempotency_key": key, "reason": "Reviewed local seller evidence.", **extra}

    def snapshot(self, profile=None):
        root = profile or self.profile
        return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

    def test_context_absent_corrupt_symlink_and_conflicting_provision(self):
        app = self.workbench()
        with self.http(app) as request:
            before = self.snapshot()
            self.assertEqual(request("a" * 32)[0], 409)
            self.assertEqual(request(payload=self.post("a" * 32))[0], 409)
            self.assertEqual(self.snapshot(), before)
        path = self.profile / mapping.CONTEXT
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.workbench()
        path.write_bytes(encode({**PROVISION, "workspace_id": "fixture", "currency": "USD"}))
        with self.assertRaises(ValueError):
            self.workbench()
        other = self.profile / "real-context.json"
        other.write_bytes(encode({**PROVISION, "workspace_id": "fixture"}))
        path.unlink()
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            self.workbench()
        path.unlink()
        path.symlink_to(self.profile / "missing-context.json")
        with self.assertRaises(ValueError):
            self.workbench()
        path.unlink()
        self.configured()
        self.assertEqual(mapping.provision_workspace(self.profile, **PROVISION), self.context)
        with self.assertRaises(decision.DecisionConflict):
            mapping.provision_workspace(self.profile, **{**PROVISION, "seller_shop": "SYN-other"})

    def test_exact_mapping_receipt_atomic_link_and_no_fallback(self):
        app = self.configured()
        screen = self.screening(app)
        other = self.screening(app, label="another-screening")
        crosswalk = self.crosswalk()
        original_publish = mapping.publish
        calls = []

        def observe(path, raw):
            calls.append(path.name)
            if path.name == mapping.LINK:
                link = json.loads(raw)
                folder = app.tasks_dir / link["mapping"]["task_id"]
                self.assertTrue((folder / decision.MAPPING_FILE).exists())
                self.assertTrue((folder / mapping.RECEIPT).exists())
                self.assertFalse(path.exists())
            return original_publish(path, raw)

        with patch.object(mapping, "publish", side_effect=observe):
            with patch.object(mapping.os, "link", wraps=os.link) as atomic:
                link = app.intake_m1_seller_mapping(screen, crosswalk)
                self.assertEqual(atomic.call_args.args[1], app.tasks_dir / screen / mapping.LINK)
        self.assertEqual(calls, [decision.MAPPING_FILE, mapping.RECEIPT, "first.json", mapping.LINK])
        folder = app.tasks_dir / link["mapping"]["task_id"]
        saved = json.loads((folder / decision.MAPPING_FILE).read_bytes())
        self.assertEqual(saved.keys(), set(mapping.CROSSWALK.split()) | {*evidence.PH_SCOPE, "tool_id", "task_id"})
        self.assertEqual(len(saved), 13)
        self.assertEqual(saved["scope"], "synthetic_offline")
        before = self.snapshot()
        self.assertEqual(app.intake_m1_seller_mapping(screen, crosswalk), link)
        with self.assertRaises(decision.DecisionConflict):
            app.intake_m1_seller_mapping(screen, {**crosswalk, "source_ref": "different-source"})
        with self.assertRaises(decision.DecisionConflict):
            app.intake_m1_seller_mapping(other, crosswalk)
        self.assertEqual(self.snapshot(), before)
        with self.http(app) as request:
            self.assertEqual(request(other)[0], 409)
            self.assertEqual(request(payload=self.post(other))[0], 409)
            duplicate = app.tasks_dir / other / mapping.LINK
            duplicate.write_bytes((app.tasks_dir / screen / mapping.LINK).read_bytes())
            self.assertEqual(request(other)[0], 409)
            duplicate.unlink()
            self.assertEqual(request(screen)[0], 200)

    def test_get_prepare_defer_retry_history_and_origin(self):
        app = self.configured()
        screen = self.screening(app)
        app.intake_m1_seller_mapping(screen, self.crosswalk())
        first = self.post(screen)
        with self.http(app) as request:
            before = self.snapshot()
            code, state = request(screen)
            self.assertEqual(code, 200, state)
            self.assertEqual(set(state["allowed_choices"]), {"prepare", "defer"})
            self.assertIsNone(state["current"])
            self.assertIsNone(state["parent_decision_id"])
            self.assertEqual(state["history"], [])
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(request(payload=first, origin=False)[0], 403)
            self.assertEqual(request(payload=first, origin="https://example.invalid")[0], 403)
            self.assertEqual(request(payload=first, host="example.invalid")[0], 403)
            self.assertEqual(request(payload={**first, "seller_shop": "spoofed"})[0], 422)
            self.assertEqual(request(payload={**first, "actor_choice": None})[0], 422)
            self.assertEqual(self.snapshot(), before)
            code, response = request(payload=first)
            self.assertEqual(code, 200, response)
            prepare = response["decision"]
            self.assertTrue(response["created"])
            self.assertEqual(prepare["recorded_at"], self.now)
            self.assertIsNone(prepare["system_block"])
            before = self.snapshot()
            self.assertEqual(request(payload=first), (200, {"decision": prepare, "created": False}))
            self.assertEqual(request(payload={**first, "reason": "changed retry"})[0], 409)
            self.assertEqual(request(payload=self.post(screen, "defer", key="other"))[0], 409)
            self.assertEqual(self.snapshot(), before)
            code, response = request(payload=self.post(screen, "defer", parent=prepare["decision_id"], key="switch"))
            self.assertEqual(code, 200, response)
            defer = response["decision"]
            snapshot = self.snapshot()
            self.assertEqual(request(payload=self.post(screen, "defer", parent=prepare["decision_id"],
                                                       key="competing-child"))[0], 409)
            self.assertEqual(self.snapshot(), snapshot)
        with self.http(self.workbench()) as request:
            state = request(screen)[1]
            self.assertEqual(state["history"], [prepare, defer])
            self.assertEqual(state["current"], defer)
            self.assertEqual(state["parent_decision_id"], defer["decision_id"])
            self.assertEqual(self.snapshot(), snapshot)

    def test_rollback_blocks_get_and_identical_retry(self):
        app = self.configured()
        screen = self.screening(app)
        app.intake_m1_seller_mapping(screen, self.crosswalk())
        payload = self.post(screen)
        saved_at = (datetime.fromisoformat(FIRST) + timedelta(minutes=1)).isoformat()
        self.now = saved_at
        with self.http(app) as request:
            code, response = request(payload=payload)
            self.assertEqual(code, 200, response)
            record = response["decision"]
            self.assertTrue(response["created"])
            self.assertEqual(record["recorded_at"], saved_at)
            before = self.snapshot()
            self.now = FIRST
            for code, error in (request(screen), request(payload=payload)):
                self.assertEqual(code, 422, error)
                self.assertIn("clock precedes the current decision", error["error"]["message"])
            self.assertEqual(self.snapshot(), before)
            self.now = saved_at
            self.assertEqual(request(payload=payload), (200, {"decision": record, "created": False}))
            self.assertEqual(request(screen)[1]["history"], [record])
            self.assertEqual(self.snapshot(), before)

    def test_post_rejects_clock_field_on_valid_unexpired_request(self):
        app = self.configured()
        screen = self.screening(app)
        app.intake_m1_seller_mapping(screen, self.crosswalk())
        payload = self.post(screen)
        with self.http(app) as request:
            before = self.snapshot()
            self.assertEqual(request(payload={**payload, "now": FIRST})[0], 422)
            self.assertEqual(self.snapshot(), before)
            code, response = request(payload=payload)
            self.assertEqual(code, 200, response)
            self.assertTrue(response["created"])
            self.assertEqual(response["decision"]["recorded_at"], self.now)

    def test_get_rejects_clock_query_on_valid_screening(self):
        app = self.configured()
        screen = self.screening(app)
        app.intake_m1_seller_mapping(screen, self.crosswalk())
        before = self.snapshot()
        with self.http(app) as request:
            for query in ("now=1900-01-01", "now=", "n%6Fw=", "now"):
                with self.subTest(query=query):
                    code, response = request(screen, query=query)
                    self.assertEqual(code, 422, response)
                    self.assertEqual(set(response), {"error"})
                    self.assertEqual(response["error"]["code"], "m1_invalid_evidence")
                    self.assertEqual(self.snapshot(), before)
            code, response = request(screen)
            self.assertEqual(code, 200, response)
            self.assertEqual(set(response["allowed_choices"]), {"prepare", "defer"})
            self.assertEqual(self.snapshot(), before)

    def test_post_rejects_clock_query_on_valid_unexpired_request(self):
        app = self.configured()
        screen = self.screening(app)
        app.intake_m1_seller_mapping(screen, self.crosswalk())
        payload = self.post(screen)
        before = self.snapshot()
        with self.http(app) as request:
            for query in ("now=1900-01-01", "now=", "n%6Fw=", "now"):
                with self.subTest(query=query):
                    code, response = request(payload=payload, query=query)
                    self.assertEqual(code, 422, response)
                    self.assertEqual(set(response), {"error"})
                    self.assertEqual(response["error"]["code"], "m1_invalid_evidence")
                    self.assertEqual(self.snapshot(), before)
            code, response = request(payload=payload)
            self.assertEqual(code, 200, response)
            self.assertTrue(response["created"])
            self.assertEqual(response["decision"]["recorded_at"], self.now)

    def test_get_preserves_distinct_pending_screening_causes_read_only(self):
        app = self.configured()
        dimensions = evidence.selection_input(1)["candidates"][0]["dimensions"]
        dim = next(iter(dimensions))
        dimensions[dim] = {"rating": None, "reason": None, "evidence_id": None}
        missing = self.screening(app, candidate_changes={"dimensions": dimensions})
        counter = {"against": dim, "evidence_id": dim, "reason": "Synthetic observation needs review.",
                   "resolution_evidence_id": None, "resolution": None}
        unresolved = self.screening(app, label="unresolved-counterevidence",
                                    candidate_changes={"counterevidence": [counter]})
        app.intake_m1_seller_mapping(missing, self.crosswalk())
        app.intake_m1_seller_mapping(unresolved, self.crosswalk(loop_product_id="counterevidence-case"))
        before = self.snapshot()
        with self.http(app) as request:
            states = []
            for screen in (missing, unresolved):
                code, payload = request(screen)
                self.assertEqual(code, 200, payload)
                self.assertEqual(payload["screening_state"], "PENDING_EVIDENCE")
                self.assertEqual(self.snapshot(), before)
                states.append(payload)
            missing_state, unresolved_state = states
            self.assertEqual(missing_state["proposed_action"], unresolved_state["proposed_action"])
            missing_reason = missing_state["screening_reason"]
            unresolved_reason = unresolved_state["screening_reason"]
            self.assertEqual(list(missing_reason["missing_dimensions"]), [dim])
            self.assertIsNone(missing_reason["missing_dimensions"][dim]["rating"])
            self.assertIsNone(missing_reason["missing_dimensions"][dim]["reason"])
            self.assertIsNone(missing_reason["missing_dimensions"][dim]["evidence_id"])
            self.assertEqual(missing_reason["counterevidence"], [])
            self.assertEqual(unresolved_reason["missing_dimensions"], {})
            self.assertEqual(unresolved_reason["counterevidence"], [{**counter, "state": "PENDING_REVIEW"}])
            self.assertEqual(self.snapshot(), before)

    def test_incomplete_quote_unknown_tamper_and_expiry(self):
        app = self.configured()
        screen = self.screening(app, quote_changes={"moq": None}, unknown=True)
        link = app.intake_m1_seller_mapping(screen, self.crosswalk())
        with self.http(app) as request:
            before = self.snapshot()
            self.assertEqual(request(screen)[1]["allowed_choices"], ["defer"])
            code, error = request(payload=self.post(screen))
            self.assertEqual(code, 422, error)
            self.assertIn("exact-SKU quote", error["error"]["message"])
            self.assertEqual(self.snapshot(), before)
            record = request(payload=self.post(screen, "defer"))[1]["decision"]
            self.assertIsNone(record["boolean_gates"]["unsupported_claim"])
            stamp = app.tasks_dir / link["mapping"]["task_id"] / mapping.RECEIPT
            raw = stamp.read_bytes()
            stamp.write_bytes(raw + b"\n")
            self.assertEqual(request(screen)[0], 422)
            self.assertEqual(request(payload=self.post(screen, "defer"))[0], 422)
            stamp.write_bytes(raw)
            self.now = evidence.REVIEW_AT
            before = self.snapshot()
            self.assertEqual(request(screen)[0], 422)
            self.assertEqual(request(payload=self.post(screen, "defer"))[0], 422)
            self.assertEqual(self.snapshot(), before)

    def test_wrong_scope_identity_and_workspace_with_same_sku(self):
        app = self.configured()
        screen = self.screening(app)
        crosswalk = self.crosswalk()
        before = self.snapshot()
        for field, bad in (("workspace_id", "foreign"), ("seller_shop", "foreign"), ("site", "CN")):
            changed = {**crosswalk, "seller_identity": {**crosswalk["seller_identity"], field: bad}}
            with self.assertRaises(decision.DecisionError):
                app.intake_m1_seller_mapping(screen, changed)
        for key in ("site", "observed_shop", "product_id", "sku_id"):
            changed = {**crosswalk, "research_identity": {**crosswalk["research_identity"], key: "wrong"}}
            with self.assertRaises(decision.DecisionError):
                app.intake_m1_seller_mapping(screen, changed)
        self.assertEqual(self.snapshot(), before)
        app.intake_m1_seller_mapping(screen, crosswalk)
        with self.http(app) as request:
            self.assertEqual(request(payload=self.post(screen))[0], 200)
        with TemporaryDirectory(prefix="m1-d2-other-", dir=fixture.HERE) as name:
            other_profile = Path(name).resolve()
            other = self.configured(other_profile)
            other_screen = self.screening(other)
            other_crosswalk = self.crosswalk()
            self.assertEqual(other_crosswalk["seller_identity"]["sku_id"], crosswalk["seller_identity"]["sku_id"])
            self.assertNotEqual(other_crosswalk["seller_identity"]["workspace_id"], crosswalk["seller_identity"]["workspace_id"])
            other.intake_m1_seller_mapping(other_screen, other_crosswalk)
            with self.http(other) as request:
                self.assertEqual(request(screen)[0], 409)
                self.assertIsNone(request(other_screen)[1]["current"])

    def test_pending_link_retry_and_stale_screening_before_first_save(self):
        app = self.configured()
        first = self.screening(app)
        crosswalk = self.crosswalk()
        base = app.intake_m1_seller_mapping(first, crosswalk)
        self.now = LATER
        later = self.screening(app, 2)
        successor = {**crosswalk, "source_ref": "SYN-renewal", "mapping_revision": 2}
        original_publish = mapping.publish

        def interrupt(path, raw):
            if path.name == mapping.LINK:
                raise OSError("Simulate interrupted link publication.")
            original_publish(path, raw)

        with patch.object(mapping, "publish", side_effect=interrupt):
            with self.assertRaises(decision.DecisionError):
                app.intake_m1_seller_mapping(later, successor, previous_screening=first)
        with self.http(app) as request:
            self.assertEqual(request(first)[0], 409)
            self.assertEqual(request(later)[0], 409)
            self.assertEqual(request(payload=self.post(first))[0], 409)
            self.assertEqual(list(app.tasks_dir.glob("*/m1-decision-*.json")), [])
            linked = app.intake_m1_seller_mapping(later, successor, previous_screening=first)
            self.assertNotEqual(linked["mapping"], base["mapping"])
            self.assertEqual(request(later)[1]["mapping_revision"], 2)
            self.assertEqual(request(first)[0], 409)

    def test_pass_two_stop_read_only_records_separately_and_blocks_draft_reuse(self):
        app = self.configured()
        screen = self.screening(app)
        source = draft_fixture.SellerDraftTest()
        source.setUp()
        self.addCleanup(source.doCleanups)
        crosswalk = self.crosswalk()
        seller = crosswalk["seller_identity"] = {**source.seller, "workspace_id": self.context["workspace_id"],
                                                  "seller_shop": self.context["seller_shop"]}
        source.seller = seller
        for item in source.sources.values():
            item["seller_identity"] = seller
        store = draft_fixture.seller_draft.SellerDraftStore(app.m1.decisions, load_seller_source=source.sources.get)
        dossier_input = source.dossier()
        dossier_input["as_of"] = FIRST
        for item in source.sources.values():
            item["observed_at"] = evidence.CAPTURED_AT
        dossier_input["evidence"]["observed_at"] = evidence.CAPTURED_AT
        store.save_dossier(draft_fixture.DOSSIER, dossier_input, seller, mode="offline", now=FIRST)
        crosswalk["dossier_task_id"] = draft_fixture.DOSSIER
        first_link = app.intake_m1_seller_mapping(screen, crosswalk)
        with self.http(app) as request:
            code, payload = request(payload=self.post(screen))
            self.assertEqual(code, 200, payload)
            first = payload["decision"]
            first_path = next(app.tasks_dir.glob("*/m1-decision-*.json"))
            original = first_path.read_bytes()
            draft = store.save("clip-case", first["decision_id"], mode="offline", now=FIRST)
            self.assertIsNotNone(draft["draft"])
            self.now = LATER
            later = self.screening(app, 2)
            code, _ = request(later)
            self.assertEqual(code, 409)
            changed = {**crosswalk, "source_ref": "new-crosswalk-without-revision"}
            with self.assertRaises(decision.DecisionError):
                app.intake_m1_seller_mapping(later, changed, previous_screening=screen)
            later_link = app.intake_m1_seller_mapping(later, crosswalk, previous_screening=screen)
            self.assertEqual(later_link["mapping"], first_link["mapping"])
            before = self.snapshot()
            code, blocked = request(later)
            self.assertEqual(code, 200, blocked)
            self.assertFalse(blocked["can_save"])
            self.assertEqual(blocked["system_block"], decision.STOP)
            self.assertEqual(blocked["history"], [first])
            self.assertEqual(request(payload=self.post(later, None, parent=first["decision_id"]))[0], 422)
            self.assertEqual(request(payload=self.post(later, "defer", parent=first["decision_id"], key="attempt-stop"))[0], 422)
            self.assertEqual(request(screen)[0], 409)
            self.assertEqual(request(payload=self.post(screen, "defer", parent=first["decision_id"]))[0], 409)
            self.assertEqual(self.snapshot(), before)
            stop, created = app.record_m1_system_stop(later, parent_decision_id=first["decision_id"],
                                                     idempotency_key="trusted-stop", reason="Sourced supply hit.")
            self.assertTrue(created)
            self.assertIsNone(stop["actor_choice"])
            self.assertEqual(stop["system_block"], decision.STOP)
            self.assertEqual(first_path.read_bytes(), original)
            self.assertEqual(request(later)[1]["history"], [first, stop])
            with self.assertRaisesRegex(draft_fixture.seller_draft.DraftError, "HISTORICAL"):
                store.reuse("clip-case", first["decision_id"], mode="offline", now=LATER)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MappingTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in fixture.ROOT.rglob("__pycache__"))
    print(f"__pycache__ directories={caches} egress attempts={len(EGRESS_ATTEMPTS)}")
    return 0 if result.wasSuccessful() and not caches and not EGRESS_ATTEMPTS else 1


if __name__ == "__main__":
    raise SystemExit(main())
