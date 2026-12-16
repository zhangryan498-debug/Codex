"""Offline HTTP and profile custody checks for M2-L."""

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from m2_case import FIRST, M2Case
from verify_m1_draft_route import ACTIVE_WRITES, DraftRouteTest, record_writes, snapshot
from verify_m1_seller_mapping import EGRESS_ATTEMPTS, guard
from verify_m2_journal import JournalTest
import verify_m2_manifest_binding as manifest
import verify_m2_policies as policy
from verify_m2_simulation import SimulationTest
from verify_m2_variants import make_offer, matrix
from server import Workbench
from workflow_lead_weekly import encode
from workflow_m1_seller_draft import listing
from workflow_m2_route import LISTING, MAX_BODY
import workflow_m2_journal as journal
import workflow_m2_simulation as simulation


VALIDATE = LISTING + "/validate"
DRY_RUN = LISTING + "/dry-run"
RECONCILE = LISTING + "/reconcile"
INVALID = "m2_invalid_evidence"


class RouteTest(unittest.TestCase):
    setUp = SimulationTest.setUp
    ready = SimulationTest.ready
    configure = SimulationTest.configure
    intake = SimulationTest.intake
    policy = SimulationTest.policy
    request = SimulationTest.request
    http = DraftRouteTest.http
    okay = DraftRouteTest.okay
    symlink = staticmethod(JournalTest.symlink)

    @contextmanager
    def read_only(self, profile=None):
        root = profile or self.case.profile
        original = snapshot(root)
        writes = []
        with patch.dict(ACTIVE_WRITES, {root: writes}):
            yield
        self.assertEqual(writes, [])
        self.assertEqual(snapshot(root), original)

    def denied(self, call, method, path, status, code, payload=None, *, profile=None, **wire):
        with self.read_only(profile):
            actual, response = call(method, path, payload, **wire)
        self.assertEqual(actual, status, response)
        self.assertLessEqual(response.keys(), {"error", "field_errors"})
        error = response["error"]
        self.assertEqual(error.keys(), {"code", "message"})
        self.assertEqual(error["code"], code)
        self.assertTrue(error["message"])
        self.assertNotIn(str(profile or self.case.profile), json.dumps(response, ensure_ascii=False).replace("\\\\", "\\"))
        self.assertNotIn("do-not-echo", repr(response))
        for field in response.get("field_errors", ()):
            self.assertEqual(field.keys(), {"path", "reason"})
            self.assertRegex(field["path"], r"^[A-Za-z0-9_.]+$")
            self.assertRegex(field["reason"], r"^[A-Z0-9_]+$")
        return response

    def view(self, call, screening=None, key=None):
        path = f"{LISTING}?screening={screening or self.screening}"
        if key is not None:
            path += f"&idempotency_key={key}"
        with self.read_only():
            return self.okay(call("GET", path))

    @staticmethod
    def validation(request):
        return {name: value for name, value in request.items() if name != "idempotency_key"}

    def reopen(self, proof=None):
        self.case.close()
        self.case.open()
        self.app = self.case.app
        if proof is not None:
            self.app.m2_journal = journal.JournalStore(self.app, read_local_proof=proof)

    def test_startup_preserves_m1_and_rejects_invalid_storage(self):
        app_root = self.case.profile
        self.assertFalse((app_root / "m2-sources").exists())
        self.assertFalse((app_root / "m2-journal").exists())
        with self.http(self.app) as call:
            with self.read_only():
                self.okay(call("GET", f"/api/m1/draft?screening={self.screening}"))
            self.assertEqual(self.view(call)["blockers"][0]["reason"], "MISSING_SELLER_SOURCE")

        root = Path(self.enterContext(TemporaryDirectory(prefix="dt-m2l-legacy-"))).resolve()
        legacy = Workbench(root, self.app.project, None, None, m1_clock=lambda: FIRST)
        self.addCleanup(legacy.executor.shutdown)
        with self.http(legacy) as call:
            self.denied(call, "GET", f"{LISTING}?screening={self.screening}", 409,
                        "m1_workspace_required", profile=root)
            self.denied(call, "POST", VALIDATE, 409, "m1_workspace_required",
                        self.validation(self.request()), profile=root)
        target = root / "decoy"
        target.mkdir()
        for name in ("m2-sources", "m2-journal"):
            path = root / name
            path.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                Workbench(root, self.app.project, None, None)
            path.unlink()
            self.symlink(path, target)
            with self.assertRaises(ValueError):
                Workbench(root, self.app.project, None, None)
            if os.name == "nt" and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()

    def test_screening_scope_precedes_damaged_journal(self):
        request = self.validation(self.request())
        root = self.app.m2_journal.root
        root.write_bytes(b"invalid journal")
        try:
            with self.http(self.app) as call:
                unknown = "f" * 32
                self.denied(call, "GET", f"{LISTING}?screening={unknown}", 409, "m1_conflict")
                self.denied(call, "POST", VALIDATE, 409, "m1_conflict",
                            {**request, "screening": unknown})
                self.denied(call, "GET", f"{LISTING}?screening={self.screening}", 422, INVALID)
                self.denied(call, "POST", VALIDATE, 422, INVALID, request)
        finally:
            root.unlink()

    def test_transport_headers_before_framing_and_parameters(self):
        bad_query = f"{LISTING}?n%6Fw=do-not-echo"
        with self.http(self.app, peer="127.0.0.2") as call:
            self.denied(call, "GET", bad_query, 403, "m1_loopback_required", headers={"Host": []})
            self.denied(call, "POST", VALIDATE, 403, "m1_loopback_required", body=b"!")
        with self.http(self.app) as call:
            for name, values, code in (
                ("Host", [], "invalid_host"), ("Host", ["wrong"], "invalid_host"),
                ("Host", ["{host}", "{host}"], "invalid_host"),
                ("Origin", ["http://outside.invalid"], "invalid_origin"),
                ("Origin", ["http://{host}", "http://{host}"], "invalid_origin"),
            ):
                with self.subTest(name=name, values=values):
                    self.denied(call, "GET", bad_query, 403, code, headers={name: values})
                    self.denied(call, "POST", VALIDATE, 403, code, body=b"!", headers={name: values})
            self.denied(call, "POST", VALIDATE, 403, "m1_same_origin_required",
                        body=b"!", headers={"Origin": []})
            for name, value in (("X-DT-Local", "1"), ("Content-Type", "application/json")):
                for values in ([], ["wrong"], [value, value]):
                    self.denied(call, "POST", VALIDATE, 403, "invalid_request",
                                body=b"!", headers={name: values})
            with self.read_only():
                self.okay(call("GET", f"{LISTING}?screening={self.screening}",
                               headers={"Origin": ["http://{host}"], "Content-Length": ["0"]}))

    def test_framing_and_decoded_parameters(self):
        self.ready()
        query = f"{LISTING}?screening={self.screening}"
        valid = self.validation(self.request())
        with self.http(self.app) as call:
            for headers in ({"Transfer-Encoding": ["chunked"]}, {"Content-Length": ["0", "0"]},
                            {"Content-Length": ["2"]}):
                self.denied(call, "GET", query, 400, "invalid_payload", headers=headers)
            for headers in ({}, {"Content-Length": ["0"]}):
                self.denied(call, "GET", query, 400, "invalid_payload", body=b"{}", headers=headers)
            with self.read_only():
                self.okay(call("POST", VALIDATE, valid))
            self.denied(call, "POST", VALIDATE, 400, "invalid_payload", valid,
                        headers={"Transfer-Encoding": ["chunked"]})
            for values in ([], ["2", "2"], ["+2"], ["1"], ["not-decimal"], ["12289"], ["1" * 32]):
                self.denied(call, "POST", VALIDATE, 400, "invalid_payload",
                            body=b"{}", headers={"Content-Length": values})
            self.denied(call, "POST", VALIDATE, 400, "invalid_payload", body=b"{}",
                        headers={"Content-Length": ["3"]}, finish_body=True)
            self.denied(call, "POST", VALIDATE, 400, "invalid_payload", body=b"{}a",
                        headers={"Content-Length": ["2"]})
            for raw in (b"[]", b"null", b'{"a":1,"a":2}', b'{"a":{"x":1,"x":2}}',
                        b'{"a":NaN}', b'{"a":1e9999}', b'{"a":"\xff"}', b'{"a":"\\ud800"}'):
                self.denied(call, "POST", VALIDATE + "?now", 400, "invalid_payload", body=raw)
            for tail in ("now", "now=", "n%6Fw=", "mode=offline", "screening=", "idempotency_key=",
                         "idempotency_key=x&idempotency_key=y", "idempotency_key=%C3%A9"):
                self.denied(call, "GET", f"{query}&{tail}", 422, INVALID)
                self.denied(call, "POST", f"{VALIDATE}?{tail}", 422, INVALID, valid)
            self.denied(call, "POST", VALIDATE + "?", 422, INVALID, valid)
            for key in ("now", "mode", "seller_shop", "verdict", "evidence", "result", "outcome"):
                self.denied(call, "POST", VALIDATE, 422, INVALID, {**valid, key: "do-not-echo"})
                self.denied(call, "POST", RECONCILE, 422, INVALID,
                            {"screening": self.screening, "envelope_id": "a" * 32, key: "do-not-echo"})
            for key, value in (("screening", ""), ("decision_id", "x" * 32), ("preview_sha256", "0" * 63),
                               ("edits", {"title": "do-not-echo"}),
                               ("policy_selections", {"mode": "do-not-echo"})):
                self.denied(call, "POST", VALIDATE, 422, INVALID, {**valid, key: value})
            for key in ("", "a" * 65, "a b", "é"):
                self.denied(call, "POST", DRY_RUN, 422, INVALID,
                            {**valid, "idempotency_key": key})
            self.denied(call, "GET", f"{LISTING}?screening={'a' * 32}", 409, "m1_conflict")
            self.denied(call, "POST", VALIDATE, 409, "m1_conflict", {**valid, "screening": "a" * 32})
            self.denied(call, "POST", LISTING + "/intake", 404, "not_found", valid)

    def test_blocked_fields_preserve_independent_readback(self):
        self.configure(category=None)
        request = self.request()
        blocker = {"path": "2.1.category_id", "reason": "MISSING_CATEGORY_ID"}
        with self.http(self.app) as call:
            view = self.view(call)
            fields = view["section_readback"]["2.1"]
            self.assertEqual(fields["status"], "BLOCKED")
            category = next(row for row in fields["fields"] if row["path"] == "category_id")
            self.assertEqual((category["status"], category["reason"]), ("BLOCKED", blocker["reason"]))
            self.assertIn(blocker, view["blockers"])
            self.assertIn({"path": "2.2", "reason": "VISUAL_FIELDS_BLOCKED"}, view["blockers"])
            variants = view["section_readback"]["2.3"]
            self.assertEqual(variants["status"], "VALID")
            self.assertEqual([row["stock"] for row in variants["rows"]], [25, 0])
            for path, payload in ((VALIDATE, self.validation(request)), (DRY_RUN, request)):
                result = self.denied(call, "POST", path, 422, INVALID, payload)
                self.assertEqual(result["field_errors"], [blocker])
        self.assertFalse(self.app.m2_journal.root.exists())

    def test_current_prepare_requires_saved_draft(self):
        request = self.request()
        prepare = self.case.decide(self.screening, parent=self.decision_id, key="new-prepare")
        request.update(decision_id=prepare["decision_id"])
        with self.http(self.app) as call:
            view = self.view(call)
            self.assertEqual(view["current_decision_id"], prepare["decision_id"])
            self.assertEqual(view["reason"], "MISSING_DRAFT")
            for path, payload in ((VALIDATE, self.validation(request)), (DRY_RUN, request)):
                self.denied(call, "POST", path, 422, INVALID, payload)
        self.assertFalse(self.app.m2_journal.root.exists())

    def test_preview_validation_replay_conflict_and_isolation(self):
        self.ready()
        request = self.request()
        with self.http(self.app) as call:
            with patch.object(self.app, "m1_clock", side_effect=[FIRST]) as clock:
                preview = self.view(call)
            clock.assert_called_once_with()
            self.assertEqual(preview["preview_sha256"], request["preview_sha256"])
            self.assertEqual(len(preview["source_pins"]["revisions"]), 4)
            packets = preview["section_readback"]
            self.assertEqual(set(packets), {"2.1", "2.2", "2.3", "2.4"})
            self.assertIn("short", packets["2.1"]["title_choices"])
            self.assertFalse(packets["2.2"]["generation_receipt_present"])
            self.assertEqual([row["stock"] for row in packets["2.3"]["rows"]], [25, 0])
            self.assertTrue(all(row["floor_cents"] > 0 and row["status"] == "VALID"
                                for row in packets["2.3"]["rows"]))
            valid = self.validation(request)
            with self.read_only(), patch.object(self.app, "m1_clock", side_effect=[FIRST]) as clock:
                result = self.okay(call("POST", VALIDATE, valid))
            clock.assert_called_once_with()
            self.assertEqual(result["status"], "VALID")
            self.assertTrue(all(field["returned"] is None for field in result["fields"]))

            for changes, expected_path in (
                ({"edits": {"title_choice_id": "do-not-echo"}}, "2.1.title"),
                ({"edits": {"price_edits": {"0" * 64: 1250}}}, "2.3.rows"),
                ({"policy_selections": {}}, "2.4.cod_fulfilment"),
            ):
                for path, payload in ((VALIDATE, valid), (DRY_RUN, request)):
                    response = self.denied(call, "POST", path, 422, INVALID, {**payload, **changes})
                    self.assertIn(expected_path, {row["path"] for row in response["field_errors"]})
            self.denied(call, "POST", DRY_RUN, 409, "STALE_PREVIEW",
                        {**request, "preview_sha256": "a" * 64})
            self.denied(call, "POST", DRY_RUN, 422, INVALID, {**request, "decision_id": "f" * 32})
            with patch.object(self.app, "m1_clock", side_effect=[FIRST]) as clock:
                accepted = self.okay(call("POST", DRY_RUN, request))
            clock.assert_called_once_with()
            self.assertTrue(accepted["created"])
            self.assertEqual(accepted["outcome"], simulation.ACCEPTED)
            self.assertTrue(accepted["receipt"]["simulated_only"])
            self.assertFalse(accepted["receipt"]["listing_publish_allowed"])
            self.assertTrue(all(row["proposed"] == row["returned"] for row in accepted["receipt"]["fields"]))
            self.denied(call, "POST", DRY_RUN, 409, journal.CONFLICT,
                        {**request, "edits": {"title_choice_id": "short"}})
            self.denied(call, "POST", DRY_RUN, 409, journal.DUPLICATE,
                        {**request, "idempotency_key": "distinct"})

        before = snapshot(self.case.profile)
        self.reopen()
        self.assertEqual(snapshot(self.case.profile), before)
        with self.http(self.app) as call:
            replay = {**accepted, "created": False}
            with self.read_only():
                self.assertEqual(self.okay(call("POST", DRY_RUN, request)), replay)
            self.assertEqual(self.view(call, key=request["idempotency_key"])["lookup"], replay)
            self.assertIsNone(self.view(call, key="unknown")["lookup"])
        other = M2Case(self.enterContext(TemporaryDirectory(prefix="dt-m2l-other-")))
        self.addCleanup(other.close)
        with self.http(other.app) as call:
            with self.read_only(other.profile):
                self.assertIsNone(self.okay(call("GET", f"{LISTING}?screening={other.first}"
                                                        f'&idempotency_key={request["idempotency_key"]}'))["lookup"])
            self.denied(call, "POST", RECONCILE, 422, INVALID,
                        {"screening": other.first, "envelope_id": accepted["envelope_id"]},
                        profile=other.profile)

    def test_crash_reservation_and_proven_reconciliation(self):
        self.ready()
        request = self.request()
        root = self.app.m2_journal.root
        with self.http(self.app) as call, patch.object(simulation, "simulate",
                                                       side_effect=RuntimeError("do-not-echo")) as simulate:
            status, body = call("POST", DRY_RUN, request)
            self.assertEqual((status, body), (500, {
                "error": {"code": "internal_error", "message": "本机程序未完成请求。"},
            }))
            self.assertNotIn("do-not-echo", repr(body))
        simulate.assert_called_once()
        reservation, = root.rglob("*.json")
        initial = reservation.read_bytes()
        envelope = json.loads(initial)["value"]["envelope"]
        ident = envelope["envelope_id"]
        recover = {"screening": self.screening, "envelope_id": ident}
        proof = {"bytes": None}
        self.reopen(lambda key: proof["bytes"] if key == ident else None)
        with self.http(self.app) as call, patch.object(simulation, "simulate",
                                                       side_effect=AssertionError("unexpected simulation")) as simulate:
            pending = self.view(call)["history"][0]
            self.assertEqual(pending["outcome"], simulation.UNCERTAIN)
            self.assertIsNone(pending["receipt"])
            self.denied(call, "POST", DRY_RUN, 409, journal.LOCKED, request)
            self.denied(call, "POST", DRY_RUN, 409, journal.LOCKED,
                        {**request, "idempotency_key": "fresh"})
            self.denied(call, "POST", DRY_RUN, 409, journal.CONFLICT,
                        {**request, "edits": {"title_choice_id": "short"}})
            with self.read_only():
                self.assertEqual(self.okay(call("POST", RECONCILE, recover)), pending)
            actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
            proof["bytes"] = encode(simulation.finish_simulation(envelope, actual, completion="complete"))
            result = self.okay(call("POST", RECONCILE, recover))
            self.assertTrue(result["created"])
            self.assertEqual(result["outcome"], simulation.ACCEPTED)
            self.assertEqual(reservation.read_bytes(), initial)
            self.assertEqual(len(list(root.rglob("*.json"))), 2)
            with self.read_only():
                self.assertEqual(self.okay(call("POST", RECONCILE, recover)), {**result, "created": False})
        simulate.assert_not_called()

    def test_policy_revision_makes_settled_and_uncertain_attempts_historical(self):
        visual = self.configure()
        self.intake(visual)
        self.policy(visual)
        settled_request = self.request(idempotency_key="settled")
        uncertain_request = self.request(idempotency_key="uncertain")
        with self.http(self.app) as call:
            with patch.object(simulation, "simulate", side_effect=lambda envelope:
                              simulation.finish_simulation(envelope, {}, completion="terminal")):
                settled = self.okay(call("POST", DRY_RUN, settled_request))
            self.assertEqual(settled["outcome"], simulation.TERMINAL)
            with patch.object(simulation, "simulate", side_effect=RuntimeError("do-not-echo")):
                self.assertEqual(call("POST", DRY_RUN, uncertain_request)[0], 500)
            uncertain = self.view(call, key="uncertain")["lookup"]
            self.assertEqual(uncertain["outcome"], simulation.UNCERTAIN)
            self.assertEqual(uncertain["lifecycle_state"], "CURRENT")

        root = self.app.m2_journal.root
        attempts, _, _ = self.app.m2_journal._preflight(
            self.screening, simulation.stamp(FIRST),
        )[2]
        envelope = attempts[uncertain["envelope_id"]]["envelope"]
        actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
        proofs = {
            settled["envelope_id"]: encode(settled["receipt"]),
            uncertain["envelope_id"]: encode(simulation.finish_simulation(
                envelope, actual, completion="complete",
            )),
        }
        revised = policy.seal({**policy.STORAGE, "version": "v2"})
        fixture = policy.PoliciesTest()
        fixture.case = self.case
        fixture.seller_pin, fixture.floor_pin = visual["references"]
        fixture.intake(revised, revision=2)
        current_request = self.request(idempotency_key="fresh", policy_selections=policy.choose(revised))
        self.assertNotEqual(current_request["preview_sha256"], settled_request["preview_sha256"])

        self.reopen()
        with (
            self.http(self.app) as call,
            patch.object(self.app.m2_journal, "_read_local_proof", side_effect=proofs.__getitem__) as read_proof,
            patch.object(simulation, "simulate", side_effect=AssertionError("unexpected simulation")) as simulate,
            self.read_only(root),
        ):
            for attempt in (settled, uncertain):
                key = attempt["idempotency_key"]
                with self.subTest(key=key):
                    view = self.view(call, key=key)
                    self.assertEqual(view["current_decision_id"], self.decision_id)
                    self.assertEqual(view["preview_sha256"], current_request["preview_sha256"])
                    self.assertEqual(view["lookup"], {
                        **attempt, "created": False, "lifecycle_state": "HISTORICAL", "reuse_allowed": False,
                    })
                    self.denied(call, "POST", RECONCILE, 409, "STALE_PREVIEW",
                                {"screening": self.screening, "envelope_id": attempt["envelope_id"]})
            self.denied(call, "POST", DRY_RUN, 409, journal.LOCKED, current_request)
        read_proof.assert_not_called()
        simulate.assert_not_called()

    def test_red_line_before_and_after_stop(self):
        self.ready()
        request = self.request()
        with self.http(self.app) as call:
            accepted = self.okay(call("POST", DRY_RUN, request))
            second = self.case.successor(stop=True)
            old = {**request, "screening": second}
            reconcile = {"screening": second, "envelope_id": accepted["envelope_id"]}
            self.denied(call, "POST", DRY_RUN, 422, journal.INELIGIBLE, old)
            self.denied(call, "POST", RECONCILE, 422, journal.INELIGIBLE, reconcile)
            self.assertEqual(self.view(call, second)["system_block"], "ELIMINATE_RED_LINE")
            stop = self.app.record_m1_system_stop(second, parent_decision_id=self.decision_id,
                                                  idempotency_key="stop", reason="Unstable supply.")[0]
        self.reopen()
        with self.http(self.app) as call:
            self.denied(call, "POST", DRY_RUN, 409, journal.HISTORICAL, old)
            self.denied(call, "POST", RECONCILE, 409, journal.HISTORICAL, reconcile)
            self.denied(call, "POST", DRY_RUN, 422, journal.INELIGIBLE, {**old, "decision_id": stop["decision_id"]})
            self.denied(call, "POST", DRY_RUN, 409, "m1_conflict", request)
            self.denied(call, "GET", f"{LISTING}?screening={self.screening}", 409, "m1_conflict")
            latest = self.view(call, second)
            self.assertEqual(latest["reason"], "ELIMINATE_RED_LINE")
            self.assertEqual(len(latest["revision_history"]), 2)
            self.assertEqual(latest["history"], [
                {**accepted, "created": False, "lifecycle_state": "HISTORICAL", "reuse_allowed": False},
            ])
            self.assertFalse(latest["drafts"][0]["reuse_allowed"])

    def test_renewal_defer_and_nonmember_precedence(self):
        request = self.request()
        second = self.case.successor()
        pending = {**self.validation(request), "screening": second}
        with self.http(self.app) as call:
            self.assertEqual(self.view(call, second)["reason"], "RENEWAL_PENDING")
            self.denied(call, "POST", VALIDATE, 422, INVALID, {**pending, "decision_id": "f" * 32})
            self.denied(call, "POST", VALIDATE, 409, journal.HISTORICAL, pending)
            deferred = self.case.decide(second, choice="defer", parent=self.decision_id, key="defer")
            self.denied(call, "POST", VALIDATE, 409, journal.HISTORICAL, pending)
            self.denied(call, "POST", VALIDATE, 422, journal.INELIGIBLE,
                        {**pending, "decision_id": deferred["decision_id"]})
            self.assertEqual(self.view(call, second)["reason"], "INELIGIBLE_DECISION")

    def test_payload_byte_boundaries(self):
        self.ready()
        valid = self.validation(self.request())
        raw = json.dumps(valid, ensure_ascii=False).encode("utf-8")
        exact = raw + b" " * (MAX_BODY - len(raw))
        future_key = json.dumps({**valid, "extra": "é"}, ensure_ascii=False).encode("utf-8")
        utf8 = future_key + b" " * (MAX_BODY - len(future_key))
        with self.http(self.app) as call:
            with self.read_only():
                self.okay(call("POST", VALIDATE, body=exact))
            self.denied(call, "POST", VALIDATE, 400, "invalid_payload", body=exact + b" ")
            self.denied(call, "POST", VALIDATE, 422, INVALID, body=utf8)
            self.denied(call, "POST", VALIDATE, 400, "invalid_payload", body=utf8 + b" ")

    def test_fifty_price_edits_fit_and_validate(self):
        model = matrix(50)
        intake = manifest.intake_variant_floor

        def full_floor(app, screening, raw, **kwargs):
            floor = json.loads(raw)
            floor["values"]["variant_offers"].extend(
                make_offer(row["seller_identity"], supplemental=True) for row in model["rows"][2:]
            )
            return intake(app, screening, encode(floor), **kwargs)

        with patch.object(manifest, "matrix", return_value=model), patch.object(
                manifest, "intake_variant_floor", side_effect=full_floor):
            visual = self.configure()
        self.intake(visual)
        coverage = [{key: row["seller_identity"][key] for key in ("sku_id", "sku_revision")}
                    for row in model["rows"]]
        policies = deepcopy(policy.STORAGE)
        policies["sku_revisions"] = coverage
        for rule in policies["slots"].values():
            for option in rule["choices"]:
                option["sku_revisions"] = coverage
        self.policy(visual, policy.seal(policies))
        with self.http(self.app) as call:
            view = self.view(call)
            rows = view["section_readback"]["2.3"]["rows"]
            self.assertEqual(len(rows), 50)
            prices = {row["row_ref"]: row["price_cents"] for row in rows}
            payload = self.validation(self.request(edits={"price_edits": prices},
                                                   policy_selections=policy.choose(policies)))
            raw = encode(payload)
            self.assertLessEqual(len(raw), MAX_BODY)
            with self.read_only():
                result = self.okay(call("POST", VALIDATE, body=raw, timeout=20))
            prices_returned = {row["path"].split(".")[3]: row["proposed"] for row in result["fields"]
                               if row["path"].endswith(".price_cents")}
            self.assertEqual(prices_returned, prices)

    def test_older_corruption_and_clock_rollback_precede_decision_and_preview(self):
        self.ready()
        first = self.request()
        with self.http(self.app) as call:
            with patch.object(simulation, "simulate", side_effect=lambda envelope:
                              simulation.finish_simulation(envelope, {}, completion="terminal")):
                terminal = self.okay(call("POST", DRY_RUN, first))
            binding = terminal["receipt"]["envelope"]["payload"]["binding"]
            before = list(self.app.m2_journal.root.rglob("*.json"))
            self.case.now = simulation.stamp(FIRST).replace(second=2).isoformat()
            renewal = self.case.decide(self.screening, parent=self.decision_id, key="later")
            self.case.save_draft(self.screening, renewal)
            self.decision_id = renewal["decision_id"]
            self.ready()
            latest = self.request(idempotency_key="later")
            accepted = self.okay(call("POST", DRY_RUN, latest))
            self.assertEqual(accepted["outcome"], simulation.ACCEPTED)
            source_root = self.app.m2_sources.root
            pins = terminal["receipt"]["envelope"]["payload"]["source_pins"]
            old_pin = pins["sources"]["seller"]
            slot = source_root / f'{pins["binding_sha256"]}.seller.{old_pin["revision"]}'
            source = slot / (old_pin["sha256"] + ".receipt")
            draft = self.app.tasks_dir / binding["draft_task_id"] / listing.FILES["report"]
            def fails_preflight():
                self.denied(call, "GET", f"{LISTING}?screening={self.screening}", 422, INVALID)
                self.denied(call, "POST", DRY_RUN, 422, INVALID, {**first, "preview_sha256": "a" * 64})
                self.denied(call, "POST", RECONCILE, 422, INVALID,
                            {"screening": self.screening, "envelope_id": accepted["envelope_id"]})
            for path in (source, draft, sorted(before)[0]):
                with self.subTest(path=path.name):
                    raw = path.read_bytes()
                    try:
                        path.write_bytes(raw + b"\n")
                        fails_preflight()
                    finally:
                        path.write_bytes(raw)
            rogue = sorted(before)[0].parent / "uncommitted.json"
            rogue.write_bytes(b"{}")
            try:
                fails_preflight()
            finally:
                rogue.unlink()
            self.case.now = FIRST
            fails_preflight()


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(guard)
    sys.addaudithook(record_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RouteTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    root = Path(__file__).resolve().parents[2]
    caches = sum(1 for pattern in ("__pycache__", "*.pyc") for _ in root.rglob(pattern))
    print(json.dumps({"tests": result.testsRun, "bytecode": caches, "egress_attempts": len(EGRESS_ATTEMPTS)}))
    return int(not result.wasSuccessful() or bool(caches or EGRESS_ATTEMPTS))


if __name__ == "__main__":
    raise SystemExit(main())
