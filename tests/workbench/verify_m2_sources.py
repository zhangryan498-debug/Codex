"""Verify M2 custody against an accepted synthetic M1-A and M2-B case."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from verify_m2_context import EGRESS, block_egress

if __name__ == "__main__":
    sys.addaudithook(block_egress)

from m2_case import CASE_PIN, FIRST, MATRIX, M2Case, m1
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_sources import SOURCE_KINDS, SourceStore


HERE = Path(__file__).resolve().parent
SELLER_BYTES = (HERE / "fixtures/m2/seller.json").read_bytes()
ORIGIN = "trusted_local_python"

sys.path.insert(0, str(HERE.parents[1] / "scripts"))
try:
    import campaign_price_handoff as price_oracle
finally:
    sys.path.pop(0)


def floor_values(identity, expires, *, evaluation_time=FIRST, method="deterministic_calculation"):
    receiver = "tiktok-shop-ops"
    subject = {
        "platform": "tiktok", "country": "PH", "currency": "PHP",
        "sku": identity["sku_id"], "revision": identity["sku_revision"],
        "floor_scope": "each_sku", "floor_basis": "buyer_goods_per_unit",
    }
    source_input = {**subject, "price_cents": 1250, "discount_cents": 50}
    common = {
        "input_sha256": price_oracle.digest(source_input), "rule_versions": {"SYN-LOCAL": "1"},
        "lower_bound_cents": source_input["price_cents"] - source_input["discount_cents"],
        "lower_bound_basis": "buyer_goods_per_unit", "seller_cost_complete": True,
        "fees_complete": True, "unknowns": [], "conflicts": [],
    }
    calculation = {**subject, **common, "method": method,
                   "producer": "synthetic-test-arithmetic"}
    authority = {
        **subject, **common, "schema_version": "1.1", "evidence_scope": "synthetic_offline",
        "timezone": "Asia/Manila", "valid_from_inclusive": FIRST, "valid_until_exclusive": expires,
        "floor_cents": 1200, "floor_inclusive": True, "lower_bound_verified": True,
        "calculation_sha256": price_oracle.digest(calculation),
    }
    packet = {
        "packet_id": "SYN-CUSTODY-FLOOR", "receiver_role": receiver,
        "authority_sha256": price_oracle.digest(authority), "input_sha256": common["input_sha256"],
        "payload": deepcopy(authority),
    }
    receipt = price_oracle.validate(authority, packet, receiver, evaluation_time, source_input, calculation)
    return {"schema_version": "1.1", "authority": authority, "packet": packet, "receiver": receiver,
            "source_input": source_input, "calculation": calculation, "receipt": receipt}


class CustodyTest(unittest.TestCase):
    def setUp(self):
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2-source-"))
        self.case = M2Case(profile)
        self.addCleanup(self.case.close)
        self.record = self.case.decide(self.case.first)
        self.case.save_draft(self.case.first, self.record)
        self.store = SourceStore(self.case.app)

    def intake(self, raw=SELLER_BYTES, **kwargs):
        return self.store.intake(self.case.first, raw, **{"origin": ORIGIN, **kwargs})

    def active(self, **kwargs):
        return self.store.active(self.case.first, **kwargs)

    def receipt(self, ref, **kwargs):
        return self.store.read_receipt(self.case.first, self.record["decision_id"], ref, **kwargs)

    def seller(self, **changes):
        return {**json.loads(SELLER_BYTES), **changes}

    def other_source(self, kind, refs, **changes):
        values = floor_values(CASE_PIN["seller_identity"], self.seller()["valid_until"]) if kind == "floor" else {}
        fields = {"kind": kind, "source_kind": SOURCE_KINDS[kind], "source_ref": f"SYN-CUSTODY-{kind}",
                  "references": refs, "values": values}
        return self.seller(**{**fields, **changes})

    def assert_no_writes(self, action):
        before = snapshot(self.case.profile)
        writes = []
        with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}):
            result = action()
        self.assertEqual(writes, [])
        self.assertEqual(snapshot(self.case.profile), before)
        return result

    def rejected(self, code, action):
        def reject():
            with self.assertRaises(BindingError) as raised:
                action()
            self.assertEqual(raised.exception.code, code)
        self.assert_no_writes(reject)

    def stored(self, ref):
        return next(self.store.root.glob(f"*.{ref['kind']}.{ref['revision']}/{ref['sha256']}.receipt"))

    def reopen(self):
        before = snapshot(self.case.profile)
        self.case.close()
        self.case.open()
        self.assertEqual(snapshot(self.case.profile), before)
        self.store = self.assert_no_writes(lambda: SourceStore(self.case.app))

    def replace_stored_payload(self, pin, row):
        stored = self.stored(pin)
        binding_header = stored.read_bytes().split(b"\n", 1)[0]
        raw = encode(row)
        sha = digest(raw)
        stored.unlink()
        stored.with_name(sha + ".receipt").write_bytes(binding_header + b"\n" + raw)
        return {**pin, "sha256": sha}

    def test_m1_without_m2_storage(self):
        before = self.case.artifact_hashes()
        binding = require_active_binding(self.case.app, self.case.first)
        self.assertEqual(binding["seller_identity"], CASE_PIN["seller_identity"])
        self.assertEqual(self.assert_no_writes(self.active)["sources"], {})
        self.assertFalse(self.store.root.exists())
        self.assertFalse((self.case.profile / "m2-journal").exists())
        self.assertEqual(before, self.case.artifact_hashes())

    def test_fixture_matches_accepted_matrix(self):
        self.assertEqual(digest((HERE / "m1a_seller_facts_copy_matrix.json").read_bytes()),
                         "10f063a50e84f49e3086546c955dddd65f158de00668431b67c358a1401217af")
        fixture = self.seller()
        self.assertEqual(fixture["seller_identity"], CASE_PIN["seller_identity"])
        for fact in MATRIX["seller_facts"]:
            self.assertEqual(fixture["values"][fact["field"]], fact["value"])
        self.assertEqual(fixture["scope"], "synthetic_offline")
        self.assertIs(fixture["execution_authorized"], False)
        self.assertEqual(fixture["values"]["policy_facts"],
                         dict.fromkeys(("certification", "cod", "delivery", "returns")))
        self.assertIsNone(fixture["values"]["packaged_dimensions_cm"])
        self.assertGreater(fixture["values"]["package_weight_g"], 0)

    def test_exact_restart_and_zero_byte_retry(self):
        prior = self.case.artifact_hashes()
        first = self.intake()
        self.assertTrue(first["created"])
        pin = first["source"]
        self.assertEqual(pin["sha256"], digest(SELLER_BYTES))
        before_restart = self.active()
        self.reopen()
        self.assertEqual(self.assert_no_writes(lambda: self.receipt(pin)), SELLER_BYTES)
        self.assertEqual(self.assert_no_writes(self.intake), {**first, "created": False})
        self.assertEqual(self.assert_no_writes(self.active), before_restart)
        self.assertEqual({key: raw for key, raw in self.case.artifact_hashes().items()
                          if not key.startswith("m2-sources/")}, prior)

    def test_all_four_kinds_and_a_changed_fingerprint(self):
        seller = self.intake()["source"]
        before = self.active()
        for kind in ("floor", "visual", "policy"):
            raw = encode(self.other_source(kind, [seller]))
            pin = self.intake(raw)["source"]
            self.assertEqual(self.receipt(pin), raw)
        all_sources = self.active()
        self.assertEqual(set(all_sources["sources"]), {"seller", "floor", "visual", "policy"})
        self.assertNotEqual(before["fingerprint_sha256"], all_sources["fingerprint_sha256"])
        new = self.intake(encode(self.seller(revision=3)))["source"]
        updated = self.active()
        self.assertEqual(updated["sources"]["seller"], new)
        self.assertNotEqual(all_sources["fingerprint_sha256"], updated["fingerprint_sha256"])
        backfilled = self.intake(encode(self.seller(revision=2)))["source"]
        after_backfill = self.active()
        self.assertEqual(after_backfill["sources"], updated["sources"])
        self.assertIn(backfilled, after_backfill["revisions"])
        self.assertNotEqual(after_backfill["fingerprint_sha256"], updated["fingerprint_sha256"])
        self.assertEqual(self.receipt(seller), SELLER_BYTES)

    def test_same_revision_byte_conflict(self):
        self.intake()
        self.rejected("SOURCE_REVISION_CONFLICT", lambda: self.intake(SELLER_BYTES + b"\n"))

    def test_concurrent_retry_publishes_once(self):
        ready = Barrier(2)

        def run():
            ready.wait(timeout=5)
            return self.intake()

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(run)
            second = workers.submit(run)
            results = [first.result(timeout=10), second.result(timeout=10)]
        self.assertCountEqual([row["created"] for row in results], [True, False])
        self.assertEqual(results[0]["source"], results[1]["source"])
        self.assertEqual(len(list(self.store.root.iterdir())), 1)

    def test_missing_and_mismatched_references(self):
        seller = self.intake()["source"]
        for code, ref in (
            ("MISSING_SOURCE_BYTES", {**seller, "revision": 2}),
            ("INVALID_SOURCE_REFERENCE", {**seller, "sha256": "0" * 64}),
            ("AMBIGUOUS_SOURCE_REVISION", seller),
            ("INVALID_SOURCE_REFERENCE", {**seller, "sha256": "../seller.json"}),
        ):
            with self.subTest(code=code):
                refs = [seller, ref] if code == "AMBIGUOUS_SOURCE_REVISION" else [ref]
                raw = encode(self.other_source("visual", refs))
                self.rejected(code, lambda: self.intake(raw))
        visual = self.intake(encode(self.other_source("visual", [seller])))["source"]
        self.stored(seller).unlink()
        self.rejected("MISSING_SOURCE_BYTES", self.active)
        self.rejected("MISSING_SOURCE_BYTES", lambda: self.receipt(visual))
        self.rejected("MISSING_SOURCE_BYTES", lambda: self.intake(encode(self.seller(revision=3))))

    def test_missing_seller_slot_cannot_be_republished_after_restart(self):
        seller = self.intake()["source"]
        visual = self.intake(encode(self.other_source("visual", [seller])))["source"]
        self.assertFalse(self.assert_no_writes(self.intake)["created"])
        stored = self.stored(seller)
        stored.unlink()
        stored.parent.rmdir()
        self.reopen()
        self.rejected("MISSING_SOURCE_BYTES", self.active)
        self.rejected("MISSING_SOURCE_BYTES", lambda: self.receipt(visual))
        self.rejected("MISSING_SOURCE_BYTES", self.intake)

    def test_floor_round_trip_and_stale_active_evidence(self):
        seller = self.intake()["source"]
        expires = (stamp(FIRST) + timedelta(seconds=1)).isoformat()
        row = self.other_source("floor", [seller], values=floor_values(CASE_PIN["seller_identity"], expires))
        evidence = row["values"]
        oracle = price_oracle.validate(
            evidence["authority"], evidence["packet"], evidence["receiver"], FIRST,
            evidence["source_input"], evidence["calculation"],
        )
        self.assertEqual(oracle, evidence["receipt"])
        self.assertEqual((oracle["field_gate"], oracle["system_receipt"], oracle["errors"]),
                         ("pass", "accepted", []))
        raw = encode(row)
        self.rejected("SOURCE_EXPIRED", lambda: self.intake(raw, now=expires))
        pin = self.intake(raw)["source"]
        self.reopen()
        self.assertEqual(self.assert_no_writes(self.active)["sources"]["floor"], pin)
        self.assertEqual(self.assert_no_writes(lambda: self.receipt(pin)), raw)
        self.rejected("SOURCE_EXPIRED", lambda: self.active(now=expires))
        self.rejected("SOURCE_EXPIRED", lambda: self.intake(raw, now=expires))
        self.assertEqual(self.assert_no_writes(lambda: self.receipt(pin, now=expires)), raw)

    def test_bad_floor_evidence_fails_admission_and_restart(self):
        seller = self.intake()["source"]
        row = self.other_source("floor", [seller])
        valid = row["values"]
        authority, packet, source_input, calculation, receipt = (
            valid[key] for key in ("authority", "packet", "source_input", "calculation", "receipt")
        )
        foreign = floor_values({**CASE_PIN["seller_identity"], "sku_revision": 2}, row["valid_until"])
        self.assertEqual(foreign["receipt"]["system_receipt"], "accepted")
        nonindependent = floor_values(CASE_PIN["seller_identity"], row["valid_until"], method="model_verified")
        self.assertEqual(nonindependent["receipt"]["system_receipt"], "rejected")
        nonindependent["receipt"].update(field_gate="pass", system_receipt="accepted", errors=[])
        expires = (stamp(FIRST) + timedelta(seconds=1)).isoformat()
        invalid = {
            "version only": {"schema_version": "1.1"},
            "authority changed": {**valid, "authority": {**authority, "floor_cents": 1199}},
            "packet changed": {**valid, "packet": {**packet, "packet_id": "SYN-CHANGED"}},
            "input changed": {**valid, "source_input": {**source_input, "discount_cents": 49}},
            "calculation changed": {**valid, "calculation": {**calculation, "lower_bound_cents": 1201}},
            "nonindependent calculation with bound hashes": nonindependent,
            "identity mismatch": foreign,
            "wrong receiver": {**valid, "receiver": "douyin-shop-ops"},
            "rejected receipt": {**valid, "receipt": {**receipt, "system_receipt": "rejected"}},
            "failed field gate": {**valid, "receipt": {**receipt, "field_gate": "fail"}},
            "receipt errors": {**valid, "receipt": {**receipt, "errors": [{"field": "calculation"}]}},
            "evaluation at exclusive end": floor_values(CASE_PIN["seller_identity"], expires,
                                                        evaluation_time=expires),
        }
        pin = self.intake(encode(row))["source"]
        for label, values in invalid.items():
            with self.subTest(evidence=label):
                bad_row = {**row, "values": values}
                self.rejected("INVALID_SOURCE", lambda: self.intake(encode({**bad_row, "revision": 2})))
                bad_pin = self.replace_stored_payload(pin, bad_row)
                self.reopen()
                self.rejected("INVALID_SOURCE", self.active)
                self.rejected("INVALID_SOURCE", lambda: self.receipt(bad_pin))
                self.replace_stored_payload(bad_pin, row)

    def test_corrupt_bytes_and_ambiguous_disk_slot(self):
        source = self.intake()["source"]
        stored = self.stored(source)
        raw = stored.read_bytes()
        stored.write_bytes(raw + b" ")
        self.rejected("INVALID_SOURCE_DIGEST", self.active)
        stored.write_bytes(raw)
        extra = stored.with_name("0" * 64 + ".receipt")
        extra.write_bytes(raw)
        self.rejected("AMBIGUOUS_SOURCE_REVISION", self.active)
        self.rejected("AMBIGUOUS_SOURCE_REVISION", lambda: self.intake(encode(self.seller(revision=2))))

    def test_stored_binding_header_and_strict_source_json(self):
        for raw in (b'{"kind":"seller","kind":"seller"}', SELLER_BYTES.replace(b"180", b"1e999")):
            self.rejected("INVALID_SOURCE", lambda: self.intake(raw))
        source = self.intake()["source"]
        stored = self.stored(source)
        stored.write_bytes(b"0" * 64 + b"\n" + SELLER_BYTES)
        self.rejected("INVALID_SOURCE_DIGEST", self.active)

    def test_revision_path_alias_and_escape_are_rejected(self):
        for revision in ("../outside", True, 0, -1, "01"):
            with self.subTest(revision=revision):
                self.rejected("INVALID_SOURCE_REVISION", lambda: self.intake(encode(self.seller(revision=revision))))
        self.rejected("UNTRUSTED_SOURCE", lambda: self.intake(encode(self.seller(source_ref="../outside"))))
        source = self.intake()["source"]
        stored = self.stored(source)
        stored.parent.rename(stored.parent.with_name(stored.parent.name + "0"))
        self.rejected("INVALID_SOURCE_REVISION", self.active)

    def test_symlink_and_non_regular_source_files(self):
        source = self.intake()["source"]
        stored = self.stored(source)
        outside = self.case.profile / "other.json"
        stored.rename(outside)
        stored.symlink_to(outside)
        self.rejected("INVALID_SOURCE_PATH", self.active)
        self.rejected("INVALID_SOURCE_PATH", lambda: self.intake(encode(self.seller(revision=2))))
        stored.unlink()
        stored.mkdir()
        self.rejected("INVALID_SOURCE_PATH", lambda: self.receipt(source))
        stored.rmdir()
        slot = stored.parent
        displaced = self.case.profile / "displaced-slot"
        slot.rename(displaced)
        slot.symlink_to(displaced, target_is_directory=True)
        self.rejected("INVALID_SOURCE_PATH", self.active)

    def test_bad_profile_storage_on_startup_and_preflight(self):
        destination = self.case.profile / "empty-target"
        destination.mkdir()
        for name in ("m2-sources", "m2-journal"):
            path = self.case.profile / name
            for symlink in (False, True):
                with self.subTest(name=name, symlink=symlink):
                    if symlink:
                        path.symlink_to(destination, target_is_directory=True)
                    else:
                        path.write_bytes(b"blocked")
                    self.rejected("INVALID_SOURCE_PATH", lambda: SourceStore(self.case.app))
                    self.rejected("INVALID_SOURCE_PATH", self.active)
                    self.rejected("INVALID_SOURCE_PATH", self.intake)
                    if symlink and sys.platform == "win32":
                        path.rmdir()
                    else:
                        path.unlink()

    def test_browser_and_foreign_seller_facts(self):
        self.rejected("UNTRUSTED_SOURCE", lambda: self.intake(origin="browser"))
        self.rejected("UNTRUSTED_SOURCE", lambda: self.intake(self.seller()))
        self.rejected("INVALID_SOURCE", lambda: self.intake(encode(self.seller(browser_facts={}))))
        competitor = CASE_PIN["research_identity"]
        for changes in (
            {"seller_identity": {**CASE_PIN["seller_identity"], "seller_shop": competitor["observed_shop"],
                                 "product_id": competitor["product_id"], "sku_id": competitor["sku_id"]}},
            {"seller_identity": {**CASE_PIN["seller_identity"], "sku_revision": True}},
            {"match_class": "NEAR_MATCH"},
        ):
            with self.subTest(changes=changes):
                self.rejected("FOREIGN_SOURCE", lambda: self.intake(encode(self.seller(**changes))))

    def test_nested_browser_facts_fail_admission_and_restart_for_every_kind(self):
        for kind in SOURCE_KINDS:
            with self.subTest(kind=kind):
                row = self.seller() if kind == "seller" else self.other_source(kind, [])
                row["values"]["synthetic_supplement"] = [{"source_kind": row["source_kind"]}]
                raw = encode(row)
                bad_row = {**row, "values": {**row["values"], "supplement": [
                    {"facts": {"browser_facts": {"category": "invented"}}},
                ]}}
                self.rejected("INVALID_SOURCE", lambda: self.intake(encode(bad_row)))
                pin = self.intake(raw)["source"]
                bad_pin = self.replace_stored_payload(pin, bad_row)
                self.reopen()
                self.rejected("INVALID_SOURCE", self.active)
                self.rejected("INVALID_SOURCE", lambda: self.receipt(bad_pin))
                self.replace_stored_payload(bad_pin, row)
                self.assertEqual(self.assert_no_writes(lambda: self.receipt(pin)), raw)

    def test_catalogue_drift_in_supplement_and_m1_storage(self):
        values = deepcopy(self.seller()["values"])
        values["dimensions_cm"] = [24, 16, 10]
        self.rejected("CATALOGUE_DRIFT", lambda: self.intake(encode(self.seller(values=values))))
        self.rejected("CATALOGUE_DRIFT", lambda: self.intake(encode(self.seller(m1_source_sha256={}))))
        self.intake()
        ref = next(iter(self.seller()["m1_source_sha256"]))
        route = self.case.app.m1_draft
        source = route.load_seller_source(ref)
        source["values"]["hashtags"].append("#CatalogueDrift")
        route._source_path(ref).write_bytes(encode(source))
        self.rejected("INVALID_EVIDENCE", self.active)
        self.rejected("INVALID_EVIDENCE", lambda: self.intake(encode(self.seller(revision=2))))

    def test_validity_boundaries_and_clock_once(self):
        first = stamp(FIRST)
        observed = (first + timedelta(seconds=1)).isoformat()
        expires = (first + timedelta(minutes=1)).isoformat()
        raw = encode(self.seller(observed_at=observed, valid_until=expires))
        self.rejected("SOURCE_CLOCK_ROLLBACK", lambda: self.intake(raw))
        self.rejected("SOURCE_EXPIRED", lambda: self.intake(raw, now=expires))
        self.assertFalse(self.store.root.exists())
        self.intake(raw, now=observed)
        self.rejected("SOURCE_CLOCK_ROLLBACK", self.active)
        self.rejected("SOURCE_EXPIRED", lambda: self.active(now=expires))
        self.assertEqual(self.active(now=(stamp(expires) - timedelta(seconds=1)).isoformat()),
                         self.active(now=observed))

        def clock():
            self.assertTrue(self.case.app.gate._is_owned())
            return observed

        for action in (lambda: self.intake(raw), self.active,
                       lambda: self.receipt(self.active(now=observed)["sources"]["seller"])):
            with patch.object(self.case.app, "m1_clock", side_effect=clock) as sample:
                self.assert_no_writes(action)
                sample.assert_called_once_with()

    def test_expired_reference_blocks_even_with_a_fresh_seller_revision(self):
        short = (stamp(FIRST) + timedelta(seconds=1)).isoformat()
        seller = self.intake(encode(self.seller(valid_until=short)))["source"]
        self.intake(encode(self.other_source("visual", [seller])))
        self.intake(encode(self.seller(revision=2)))
        self.rejected("SOURCE_EXPIRED", lambda: self.active(now=short))

    def test_expired_latest_revision_does_not_fall_back(self):
        short = (stamp(FIRST) + timedelta(seconds=1)).isoformat()
        old = self.intake()["source"]
        self.intake(encode(self.seller(revision=2, valid_until=short)))
        self.assertEqual(self.receipt(old, now=short), SELLER_BYTES)
        self.rejected("SOURCE_EXPIRED", lambda: self.active(now=short))

    def test_historical_receipt_read_after_system_stop(self):
        ref = self.intake()["source"]
        second = self.case.successor(stop=True)
        with self.case.app.gate:
            self.case.app.m1.record_system_stop(
                second, parent_decision_id=self.record["decision_id"], idempotency_key="custody-stop",
                reason="Synthetic supply red line.", now=self.case.now,
            )
        self.rejected("SUPERSEDED_SCREENING", self.active)
        self.rejected("ELIMINATE_RED_LINE", lambda: self.store.active(second))
        self.assertEqual(self.assert_no_writes(lambda: self.store.read_receipt(
            second, self.record["decision_id"], ref)), SELLER_BYTES)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CustodyTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in Path(m1.ROOT).rglob("__pycache__"))
    print(json.dumps({"tests": result.testsRun, "__pycache__": caches, "outbound_network_calls": len(EGRESS)},
                     sort_keys=True), flush=True)
    return int(not result.wasSuccessful() or bool(caches or EGRESS))


if __name__ == "__main__":
    raise SystemExit(main())
