"""Verify M2-D with real disposable M1 evidence and the accepted E/K/I/P readers."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from verify_m2_context import EGRESS, block_egress

if __name__ == "__main__":
    sys.addaudithook(block_egress)

import verify_m2_manifest_binding as manifest_fixture
import verify_m2_policies as policy_fixture
from verify_m1_draft_route import snapshot
from workflow_lead_weekly import encode
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError
from workflow_m2_policies import evaluate_policies
from workflow_m2_variants import evaluate_variants
import workflow_m2_simulation as simulation


WRITES = None
ADMISSIONS = 0


def audit_writes(event, args):
    if WRITES is None:
        return
    mutations = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.chmod", "os.utime",
                 "os.link", "os.symlink", "os.truncate", "os.chown", "os.setxattr", "os.removexattr"}
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        WRITES.append(event)
    elif event in mutations:
        WRITES.append(event)


class SimulationTest(unittest.TestCase):
    setUp = manifest_fixture.ManifestBindingTest.setUp
    configure = manifest_fixture.ManifestBindingTest.configure
    intake = manifest_fixture.ManifestBindingTest.intake

    def policy(self, visual_row, values=policy_fixture.STORAGE):
        fixture = policy_fixture.PoliciesTest()
        fixture.case = self.case
        fixture.seller_pin, fixture.floor_pin = visual_row["references"]
        return fixture.intake(values)

    def ready(self):
        row = self.configure()
        self.intake(row)
        self.policy(row)

    def request(self, **changes):
        return {
            "screening": self.screening, "decision_id": self.decision_id,
            "preview_sha256": simulation.preview_sha256(self.app, self.screening, self.decision_id),
            "edits": {}, "policy_selections": policy_fixture.choose(policy_fixture.STORAGE),
            "idempotency_key": "wave7_dry-run", **changes,
        }

    def read_only(self, operation, *args, **kwargs):
        global WRITES
        before = snapshot(self.case.profile)
        WRITES = []
        try:
            return operation(*args, **kwargs)
        finally:
            writes, WRITES = WRITES, None
            self.assertEqual(writes, [])
            self.assertEqual(snapshot(self.case.profile), before)

    def submit(self, request):
        global ADMISSIONS
        with self.app.gate:
            envelope = simulation.build_envelope(self.app, request)
            ADMISSIONS += 1
            return simulation.simulate(envelope)

    def rejects(self, request, code):
        before = ADMISSIONS
        with patch.object(simulation, "simulate", side_effect=AssertionError("Simulator admitted")) as admit:
            with self.assertRaises(BindingError) as caught:
                self.read_only(self.submit, request)
            self.assertEqual(caught.exception.code, code)
            admit.assert_not_called()
        self.assertEqual(ADMISSIONS, before)

    def envelope(self):
        self.ready()
        return self.read_only(simulation.build_envelope, self.app, self.request())

    def test_active_decision_membership_and_supersession(self):
        self.ready()
        request = self.request()
        self.rejects({**request, "decision_id": "f" * 32}, "NONMEMBER_DECISION")
        self.case.successor()
        self.rejects(request, "SUPERSEDED_SCREENING")

    def test_active_draft_required(self):
        request = {"screening": self.screening, "decision_id": self.decision_id,
                   "preview_sha256": "0" * 64, "edits": {}, "idempotency_key": "no-draft",
                   "policy_selections": policy_fixture.choose(policy_fixture.STORAGE)}
        record = self.case.decide(self.screening, parent=self.decision_id, key="new-prepare")
        request["decision_id"] = record["decision_id"]
        self.rejects(request, "MISSING_DRAFT")

    def test_active_defer(self):
        request = self.request()
        record = self.case.decide(self.screening, choice="defer", parent=self.decision_id, key="defer")
        self.rejects({**request, "decision_id": record["decision_id"]}, "INELIGIBLE_DECISION")

    def test_fields_block_before_visual(self):
        self.configure(category=None, checked=False)
        self.rejects(self.request(), "SIMULATION_FIELDS_BLOCKED")

    def test_manifest_missing_and_pinned_claim_damage(self):
        row = self.configure()
        self.rejects(self.request(), "VISUAL_MISSING_SOURCE")
        self.intake(row)
        self.policy(row)
        request = self.request()
        visual_pin = self.store.active(self.screening)["sources"]["visual"]
        path = next(file for file in self.store.root.rglob("*.receipt") if visual_pin["sha256"] in file.name)
        path.write_bytes(path.read_bytes() + b" ")
        self.rejects(request, "INVALID_SOURCE_DIGEST")

    def test_variant_price_evidence_required(self):
        self.configure(sibling=False, checked=False)
        self.rejects(self.request(), "VARIANT_MISSING_PRICE_EVIDENCE")

    def test_variant_stock_required(self):
        matrix = manifest_fixture.matrix()
        for row in matrix["rows"]:
            row["stock"] = 0
        with patch.object(manifest_fixture, "matrix", return_value=matrix):
            self.configure(checked=False)
        self.rejects(self.request(), "VARIANT_NO_SELLABLE_STOCK")

    def test_each_reader_status_blocks_admission_independently(self):
        self.ready()
        request = self.request()
        self.read_only(simulation.build_envelope, self.app, request)

        for reader_name, key, valid_status, code in (
            ("evaluate_fields", "status", "VALID", "SIMULATION_FIELDS_BLOCKED"),
            ("evaluate_manifest", "manifest_status", "MANIFEST_SPEC_ONLY", "SIMULATION_VISUAL_BLOCKED"),
            ("evaluate_variants", "status", "VALID", "SIMULATION_VARIANTS_BLOCKED"),
        ):
            with self.subTest(reader=reader_name):
                reader = getattr(simulation, reader_name)

                def blocked_reader(*args, **kwargs):
                    result = reader(*args, **kwargs)
                    self.assertEqual(result[key], valid_status)
                    return {**result, key: "BLOCKED"}

                with patch.object(simulation, reader_name, side_effect=blocked_reader) as blocked:
                    self.rejects(request, code)
                    blocked.assert_called_once()

    def test_policy_missing_source_exclusion_and_certificate(self):
        row = self.configure()
        self.intake(row)
        self.rejects(self.request(), "SIMULATION_POLICIES_BLOCKED")
        self.policy(row)
        request = self.request()
        selections = request["policy_selections"]
        conflict = {
            **selections,
            "cod_fulfilment": policy_fixture.ref(policy_fixture.STORAGE["slots"]["cod_fulfilment"]["choices"][1]),
            "returns_policy": policy_fixture.ref(policy_fixture.STORAGE["slots"]["returns_policy"]["choices"][1]),
        }
        result = self.read_only(evaluate_policies, self.app, self.screening, policy_selections=conflict)
        self.assertEqual(result["slots"]["returns_policy"]["status"], "CONFLICTING_TERMS")
        for changes in (
            {key: value for key, value in selections.items() if key != "delivery_sla"},
            {**selections, "category_certification": {"id": "forged-cert", "version": "v1"}},
            conflict,
        ):
            with self.subTest(changes=changes):
                self.rejects({**request, "policy_selections": changes},
                             "SIMULATION_POLICIES_BLOCKED")

    def test_final_title_and_selected_price_against_reviewed_claims(self):
        self.ready()
        request = self.request()
        selected = evaluate_variants(self.app, self.screening)["rows"][0]
        ref = selected["row_ref"]
        for edits, code in (
            ({"title_choice_id": "short"}, "VISUAL_TITLE_MISMATCH"),
            ({"price_edits": {ref: manifest_fixture.PRICE + 100}}, "VISUAL_PRICE_MISMATCH"),
            ({"price_edits": {ref: 1}}, "VARIANT_UNSUPPORTED_PRICE"),
        ):
            with self.subTest(edits=edits):
                self.rejects({**request, "edits": edits}, code)

    def test_final_policy_promise_and_other_claim_drift(self):
        self.ready()
        request = self.request()
        visual = simulation.evaluate_manifest(self.app, self.screening)
        for target, code in (("payment", "SIMULATION_POLICY_CLAIM_DRIFT"),
                             ("advantage", "SIMULATION_CLAIM_DRIFT")):
            with self.subTest(target=target):
                changed = deepcopy(visual)
                if target == "payment":
                    row = next(row for row in changed["modules"] if row["module"] == target)
                    row["body"] = "Verified COD unavailable"
                else:
                    row = next(row for row in changed["claims"] if row["target_key"] == target)
                    row["body"] = "Four compartments"
                # The actual I reader also rejects new bytes. Inject its return
                # value here to test the independent D cross-check.
                with patch.object(simulation, "evaluate_manifest", return_value=changed):
                    self.rejects(request, code)

    def test_injected_or_malformed_request_never_admitted(self):
        self.ready()
        request = self.request()
        for key in (*simulation.OFFLINE, "api_path", "dom_selector", "cookies", "token", "outcome"):
            with self.subTest(key=key):
                self.rejects({**request, key: []}, "INVALID_SIMULATION_REQUEST")
        for key, value, code in (
            ("screening", [], "INVALID_SIMULATION_REQUEST"),
            ("decision_id", {}, "INVALID_SIMULATION_REQUEST"),
            ("preview_sha256", "0" * 64, "STALE_PREVIEW"),
            ("idempotency_key", "bad key", "INVALID_SIMULATION_REQUEST"),
            ("idempotency_key", "a" * 65, "INVALID_SIMULATION_REQUEST"),
            ("edits", {"title_choice_id": {}}, "INVALID_SIMULATION_EDITS"),
            ("edits", {"price_edits": {"a" * 64: True}}, "INVALID_SIMULATION_EDITS"),
            ("edits", {"price_edits": {"a" * 64: []}}, "INVALID_SIMULATION_EDITS"),
            ("edits", {"api_path": "/api/list"}, "INVALID_SIMULATION_EDITS"),
            ("policy_selections", [], "INVALID_SIMULATION_SELECTIONS"),
            ("policy_selections", {**request["policy_selections"],
                                   "cod_fulfilment": {"id": [], "version": []}},
             "INVALID_SIMULATION_SELECTIONS"),
            ("policy_selections", {**request["policy_selections"],
                                   "cod_fulfilment": {"id": "cod-available", "version": "v1", "cookie": "x"}},
             "INVALID_SIMULATION_SELECTIONS"),
        ):
            with self.subTest(key=key, value=value):
                self.rejects({**request, key: value}, code)

    def test_acceptance_reload_and_single_clock(self):
        self.ready()
        request = self.request()
        with patch.object(self.app, "m1_clock", side_effect=[manifest_fixture.FIRST]) as clock:
            receipt = self.read_only(self.submit, request)
            clock.assert_called_once_with()
        envelope = receipt["envelope"]
        self.assertEqual(tuple(envelope["payload"]["section_sha256"]), simulation.SECTIONS)
        self.assertEqual(receipt["outcome"], simulation.ACCEPTED)
        self.assertEqual({row["status"] for row in receipt["fields"]}, {"MATCH"})
        self.assertEqual(envelope, self.read_only(simulation.load_envelope, encode(envelope)))
        self.assertEqual(receipt, self.read_only(simulation.load_receipt, encode(receipt)))
        self.assertEqual(receipt, self.read_only(self.submit, request))
        rows = {row["path"]: row for row in receipt["fields"]}
        self.assertEqual(rows["2.1.package_weight_g"]["unit"], "g")
        stocks = [row["returned"] for path, row in rows.items() if path.endswith(".stock")]
        self.assertEqual(stocks, [25, 0])
        self.assertTrue(all(row["source"] for row in rows.values()))

    def test_missing_divergent_uncertain_and_terminal_readback(self):
        envelope = self.envelope()
        actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
        title = actual.pop("2.1.title")
        actual["2.1.package_weight_g"] = True
        for completion, outcome in (("complete", simulation.TERMINAL),
                                    ("uncertain", simulation.UNCERTAIN),
                                    ("terminal", simulation.TERMINAL)):
            with self.subTest(completion=completion):
                receipt = self.read_only(simulation.finish_simulation, envelope, actual,
                                         completion=completion)
                self.assertEqual(receipt["outcome"], outcome)
                rows = {row["path"]: row for row in receipt["fields"]}
                self.assertEqual(rows["2.1.title"]["status"], "MISSING")
                self.assertEqual(rows["2.1.title"]["proposed"], title)
                self.assertIsNone(rows["2.1.title"]["returned"])
                self.assertEqual(rows["2.1.package_weight_g"]["status"], "MISMATCH")
                self.assertEqual(rows["2.1.package_weight_g"]["reason"], "DIVERGENT_READBACK")
                self.assertEqual(rows["2.1.category_id"]["status"], "MATCH")
                self.assertEqual(self.read_only(simulation.load_receipt, encode(receipt)), receipt)
        uncertain = self.read_only(simulation.finish_simulation, envelope, None, completion="uncertain")
        self.assertEqual({row["status"] for row in uncertain["fields"]}, {"MISSING"})

    def test_single_missing_or_divergent_complete_readback_is_terminal(self):
        envelope = self.envelope()
        proposed = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
        title_path = "2.1.title"
        weight_path = "2.1.package_weight_g"
        missing_title = proposed.copy()
        del missing_title[title_path]
        divergent_weight = {**proposed, weight_path: proposed[weight_path] + 1}

        for actual, path, status, reason in (
            (missing_title, title_path, "MISSING", "REQUIRED_READBACK_MISSING"),
            (divergent_weight, weight_path, "MISMATCH", "DIVERGENT_READBACK"),
        ):
            with self.subTest(path=path):
                receipt = self.read_only(simulation.finish_simulation, envelope, actual,
                                         completion="complete")
                self.assertEqual(receipt["outcome"], "SIMULATED_DRY_RUN_FAILED_TERMINAL")
                rows = {row["path"]: row for row in receipt["fields"]}
                self.assertEqual(len(receipt["fields"]), len(proposed))
                self.assertEqual(
                    {field: row["status"] for field, row in rows.items()},
                    {**dict.fromkeys(proposed, "MATCH"), path: status},
                )
                self.assertEqual(rows[path]["reason"], reason)
                self.assertEqual(self.read_only(simulation.load_receipt, encode(receipt)), receipt)

    def test_reload_rejects_all_offline_overrides_and_forged_acceptance(self):
        envelope = self.envelope()
        receipt = self.read_only(simulation.simulate, envelope)
        for key, good in simulation.OFFLINE.items():
            bad = [] if good is None else 0 if good is False else "live"
            with self.subTest(key=key):
                with self.assertRaisesRegex(BindingError, "^INVALID_SIMULATION_ENVELOPE$"):
                    self.read_only(simulation.load_envelope, encode({**envelope, key: bad}))
                with self.assertRaisesRegex(BindingError, "^INVALID_SIMULATION_RECEIPT$"):
                    self.read_only(simulation.load_receipt, encode({**receipt, key: bad}))
        forged = deepcopy(envelope)
        forged["payload"]["fields"][0]["proposed"] = {"dom_selector": "#publish"}
        forged["payload_sha256"] = digest(encode(forged["payload"]))
        forged["envelope_id"] = digest(encode([forged["payload_sha256"], forged["recorded_at"]]))[:32]
        with self.assertRaises(BindingError):
            self.read_only(simulation.simulate, forged)
        receipt["fields"][0].update(returned=None, status="MISSING", reason="REQUIRED_READBACK_MISSING")
        receipt["receipt_sha256"] = digest(encode({key: value for key, value in receipt.items()
                                                   if key != "receipt_sha256"}))
        with self.assertRaisesRegex(BindingError, "^INVALID_SIMULATION_RECEIPT$"):
            self.read_only(simulation.load_receipt, encode(receipt))
        for raw in (b'{"mode":"offline","mode":"offline"}', b'{"mode":NaN}', b'[]', b'\xff', {}):
            with self.subTest(raw=raw), self.assertRaises(BindingError):
                self.read_only(simulation.load_envelope, raw)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(audit_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SimulationTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    root = Path(manifest_fixture.m1.ROOT)
    caches = sum(1 for path in root.rglob("__pycache__") if path.is_dir())
    bytecode = sum(1 for path in root.rglob("*.pyc") if path.is_file())
    print(json.dumps({"tests": result.testsRun, "failures": len(result.failures),
                      "errors": len(result.errors), "skips": len(result.skipped),
                      "admissions": ADMISSIONS, "outbound_network_calls": len(EGRESS),
                      "__pycache__": caches, "pyc": bytecode}, sort_keys=True))
    return int(not result.wasSuccessful() or bool(result.skipped or EGRESS or caches or bytecode))


if __name__ == "__main__":
    raise SystemExit(main())
