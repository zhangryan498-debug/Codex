"""Verify the CN listing contract, custody, recovery and OPTION_A isolation."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import verify_m3_cn_choice as isolation
import verify_m3_cn_research as research
import verify_m3_key as option
import workflow_m3_cn_choice as choices
import workflow_m3_cn_research

research.cn = workflow_m3_cn_research
identity = research.identity_helpers
MODULE = "workflow_m3_cn_listing"
isolation.MODULE = MODULE
isolation.SOURCE = option.PRODUCTION / (MODULE + ".py")
isolation.PARENTS = {"workflow_m3_cn_choice", "workflow_m3_identity",
                     "workflow_m3_sources", "workflow_m3_journal"}
option.EXCLUDED = option.EXCLUDED | {"workflow_m3_ph"}
FIXTURE = option.ROOT / "tests/workbench/fixtures/m3/cn.json"
CUTOFF = "2026-12-13T08:00:00+08:00"
EXPIRY = "2026-12-19T07:00:00+08:00"
RESERVED_AT = "2026-12-13T08:01:00+08:00"
RECOVER_AT = "2026-12-13T08:03:00+08:00"
FLAGS = {
    "scope": "synthetic_offline", "simulated_only": True,
    **dict.fromkeys((
        "execution_authorized", "commercial_signoff", "native_language_hs08_signoff",
        "full_cn_five_action_ui_accepted", "listing_publish_allowed", "provider_called",
        "model_called", "media_generated", "generation_verified", "ffmpeg_called",
        "gflow_called", "asr_executed", "source_media_copied", "publication_authorized",
        "live_performance_verified", "causal_roi_proven", "registration_submitted",
        "coupon_written", "inventory_locked", "price_written_to_store",
        "live_stream_captured", "alert_dispatched_externally", "intervention_executed",
        "account_mutated", "campaign_created", "bid_written", "spend_executed",
    ), False),
}
SNAPSHOT = {"snapshot_id": "snapshot-1"}
APPROVED_FIELDS = ("case_pin", "seller_facts", "seller_sources", "detail_and_visual_specs",
                   "observed_at", "cutoff_at", "recorded_at", "valid_until")
PUBLIC = {"preview_cn_listing", "record_cn_listing", "read_cn_listing", "reconcile_cn_listing"}


class EffectCheckpoint:
    def __init__(self, root):
        self.path = root / "listing-effect-checkpoint"

    def load(self):
        try:
            return json.loads(self.path.read_bytes())
        except FileNotFoundError:
            return {}

    def save(self, pins):
        stage = self.path.with_suffix(".next")
        with stage.open("wb") as stream:
            stream.write(identity.semantic_json_bytes(pins))
            stream.flush()
            os.fsync(stream.fileno())
        stage.replace(self.path)


class ListingCase(unittest.TestCase):
    def setUp(self):
        case = self.case = research.VerifyCN()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.checkpoint = research.Checkpoint()
        self.effects_checkpoint = EffectCheckpoint(case.root)
        raw = FIXTURE.read_bytes()
        self.assertEqual(identity.raw_sha256(raw),
                         "a3b4b52ea9d6a143a9aff8e49aaca3303f283669ac133b650055d7af3d3d434c")
        fixture = json.loads(raw)
        self.copy = {key: fixture[key] for key in APPROVED_FIELDS}
        pin = self.copy["case_pin"]
        seller, observed = pin["seller_identity"], pin["research_identity"]
        case.identity.update(seller, observed_shop=observed["observed_shop"],
                             competitor_product_id=observed["product_id"],
                             competitor_sku_id=observed["sku_id"], loop_product_id=pin["loop_product_id"])
        case.context = case.identity.copy()
        case.scope = case.identity | {"sku_revision": str(seller["sku_revision"])}
        case.store = research.source_helpers.open_sources(case.root, identity=case.scope, now=CUTOFF)
        put = case.add

        def add(*args, **kwargs):
            window = dict(observed=CUTOFF, received=CUTOFF, cutoff=CUTOFF,
                          recorded=CUTOFF, expiry=EXPIRY)
            return put(*args, **(window | kwargs))

        case.add = add
        with patch.object(research, "END", research.datetime.fromisoformat("2026-12-13T00:00:00+08:00")):
            case.fixture()
        case.add("choice_rate", "rate", dict(n=50, d=250, rate_limit_bps=10000, comparator="gt"))
        self.decision = None
        self.expected = None

    def custody(self, **updates):
        return dict(workspace_root=self.case.root, identity=self.case.identity,
                    context=self.case.context, source_checkpoint=self.case.store.checkpoint,
                    checkpoint_store=self.checkpoint, cutoff=CUTOFF, now=CUTOFF) | updates

    def parent(self, actor="prepare", *, key="prepared", **updates):
        pins = self.custody(**updates)
        request = choices.preview_cn_choice(self.case.workbench, choice=actor, reason_id="reviewed", **pins)
        result = choices.record_cn_choice(self.case.workbench, request, idempotency_key=key, **pins)
        self.decision = json.loads(result["receipt_bytes"])["data"]["decision_id"]

    def intake(self, *, copy_edit=None, sku=None, floor=None, terms=None, readback=None,
               returned=None, source_flags=None, windows=None, missing=None):
        case = self.case
        seller = self.copy["case_pin"]["seller_identity"]
        identity_pins = {key: seller[key] for key in ("seller_shop", "product_id", "sku_id")}
        identity_pins["seller_sku_revision"] = seller["sku_revision"]
        row = identity_pins | dict(currency="CNY", price_fen=2990, stock=8)
        minimum = identity_pins | dict(currency="CNY", floor_fen=2200)
        term = identity_pins | dict(term_id="term-standard", available=True, eligible=True,
                                    kind="standard_synthetic_sale")
        detail = self.copy["detail_and_visual_specs"]
        fact = {item["field"]: item for item in self.copy["seller_facts"]}
        # Independent fixture oracle. It derives expected responses before
        # previewing the listing and never copies production output.
        fields = seller | dict(title=fact["product_name"]["value"],
                               description=[card["body"] for card in detail["detail_cards"]],
                               search_terms=[fact["product_name"]["value"]],
                               tags=[fact["material_type"]["value"]],
                               category_id="HOME_STORAGE", brand_status=fact["brand_status"]["value"],
                               required_attributes=[fact[name] for name in (
                                   "pack_count", "drawer_count", "dimensions_cm", "package_weight_g",
                                   "material_type")])
        expected_sku = {key: value for key, value in row.items() if key != "seller_sku_revision"}
        expected_sku.update(sku_revision=1, floor_fen=2200, minor_unit="fen")
        self.expected = {"2.1": fields, "2.2": detail, "2.3": expected_sku, "2.4": term}
        response = {"snapshot_id": SNAPSHOT["snapshot_id"], "screening_id": "b" * 32,
                    "seller_shop": seller["seller_shop"], "product_id": seller["product_id"],
                    "sku_id": seller["sku_id"], "sku_revision": "1", "currency": "CNY",
                    "price_fen": 2990, "stock": 8, "term_id": "term-standard",
                    "spec_sha256": detail["spec_sha256"],
                    "section_sha256": {key: identity.semantic_sha256(value)
                                       for key, value in self.expected.items()}}
        res = dict(status="SIMULATED_DRY_RUN_ACCEPTED", flags=FLAGS,
                   returned_fields=response | (returned or {})) | (readback or {})
        self.expected["2.5"] = deepcopy(res)
        if res["status"] == "SIMULATED_DRY_RUN_ACCEPTED" and res["returned_fields"] is not None:
            self.expected["2.5"]["returned_fields"]["sku_revision"] = 1
        approved = deepcopy(self.copy)
        if copy_edit:
            copy_edit(approved)
        records = {
            "copy": ("copy_approved", {"approved_projection": json.dumps(approved, ensure_ascii=False)}),
            "sku": ("listing_sku", row | (sku or {})),
            "floor": ("listing_floor", minimum | (floor or {})),
            "terms": ("listing_terms", term | (terms or {})),
            "readback": ("listing_readback", res),
        }
        manifest = {}
        for name, (kind, data) in records.items():
            if missing == name:
                manifest[name] = "8" * 64
                continue
            pins = (windows or {}).get(name, {})
            manifest[name] = case.add(kind, name, data, flags=(source_flags or {}).get(name), **pins)
        return case.add("listing", SNAPSHOT["snapshot_id"], SNAPSHOT | manifest)

    def call(self, operation, *args, **updates):
        custody = {"effect_checkpoint_store": self.effects_checkpoint} | self.custody(**updates)
        with isolation.traced():
            result = operation(self.case.workbench, *args, **custody)
        declarations = {key: result[key] for key in FLAGS}
        self.assertEqual(identity.semantic_json_bytes(declarations), identity.semantic_json_bytes(FLAGS))
        return result

    def preview(self, choice=None, **updates):
        decision = updates.pop("decision_id", self.decision)
        return self.call(listing.preview_cn_listing, SNAPSHOT if choice is None else choice,
                         decision_id=decision, **updates)

    def record(self, request, key="listing-1", **updates):
        return self.call(listing.record_cn_listing, request, idempotency_key=key, **updates)

    def files(self):
        return {path.relative_to(self.case.root): path.read_bytes()
                for path in self.case.root.rglob("*") if path.is_file()}

    def restart(self):
        checkpoint = research.Checkpoint()
        checkpoint.save(self.checkpoint.load())
        self.checkpoint = checkpoint
        self.effects_checkpoint = EffectCheckpoint(self.case.root)

    def custody_state(self):
        return (self.files(), self.checkpoint.load(), self.effects_checkpoint.load(),
                self.case.store.checkpoint)

    def deny(self, code, operation, *args, **kwargs):
        before = self.custody_state()
        with self.assertRaises(listing.CNListingError) as caught:
            operation(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(self.custody_state(), before)
        print(f"DENIED {code}")

    def test_five_sections_exact_retry_and_restart(self):
        self.intake()
        self.parent()
        preview = self.preview()
        self.assertEqual(preview["snapshot"]["sections"], self.expected)
        self.assertEqual(preview["request"]["choice"], SNAPSHOT)
        self.assertTrue(preview["simulated_only"])
        accepted = self.record(preview["request"], now=RESERVED_AT)
        original = accepted["receipt_bytes"]
        content = json.loads(original)
        self.assertEqual(content["data"], preview["snapshot"])
        self.assertTrue(accepted["created"])
        self.assertEqual(content["flags"], self.expected["2.5"]["flags"])
        self.assertNotEqual(content["data"]["source_pins"]["copy"]["source_byte_sha256"],
                            content["data"]["source_pins"]["copy"]["source_semantic_sha256"])
        before = self.custody_state()
        attempt = accepted["attempt_id"]
        path, = (self.case.profile / "m3-cn-listing-effects").iterdir()
        self.assertEqual(json.loads(path.read_bytes())["effect_recorded_at"], RESERVED_AT)
        event = json.loads(sorted((self.case.profile / "m3-journal").iterdir())[-1].read_bytes())["event"]
        self.assertEqual((event["kind"], event["recorded_at"]), ("RESULT", RESERVED_AT))
        for now in (RESERVED_AT, RECOVER_AT):
            if now == RECOVER_AT:
                self.restart()
            read = self.call(listing.read_cn_listing, attempt, now=now)
            self.assertEqual(read["receipt_bytes"], original)
            self.assertTrue(read["reuse_allowed"])
            retry = self.record(preview["request"], now=now)
            self.assertEqual(retry["receipt_bytes"], original)
            self.assertFalse(retry["created"])
            reconciled = self.call(listing.reconcile_cn_listing, attempt, now=now)
            self.assertEqual(reconciled["receipt_bytes"], original)
            self.assertFalse(reconciled["created"])
            self.assertEqual(self.custody_state(), before)
        self.deny_operations("CLOCK_ROLLBACK", preview["request"], attempt, now=CUTOFF)
        self.reject_missing_and_changed_proof(preview["request"], attempt, path)
        request = preview["request"]
        for stale in ({"expected_revision": 0}, {"preview_sha256": "0" * 64}):
            self.deny("M3_STALE_PREVIEW", self.record, request | stale, now=RECOVER_AT)
            self.deny("M3_STALE_PREVIEW", self.record, request | stale, key="new-key", now=RECOVER_AT)
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.record, request, key="new-key", now=RECOVER_AT)
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.record,
                  preview["request"] | {"choice": {"snapshot_id": "changed"}}, now=RECOVER_AT)
        self.deny("M3_INVALID_EVIDENCE", self.record, preview["request"] | {"publish": True}, now=RECOVER_AT)
        self.parent("defer", key="defer", now=RECOVER_AT)
        for operation in (listing.read_cn_listing, listing.reconcile_cn_listing):
            historical = self.call(operation, accepted["attempt_id"], now=RECOVER_AT)
            self.assertEqual(historical["status"], "HISTORICAL")
            self.assertFalse(historical["reuse_allowed"])
            self.assertEqual(historical["receipt_bytes"], original)

    def test_envelope_parent_scope_and_clock(self):
        self.intake()
        self.deny("CN_PREPARED_CHOICE_REQUIRED", self.preview, decision_id="a" * 32)
        self.parent()
        self.deny("m1_conflict", self.preview, decision_id="f" * 32)
        self.deny("identity_mismatch", self.preview, context=self.case.context | {"workspace_id": "foreign"})
        self.deny("CLOCK_ROLLBACK", self.preview, now="2026-12-13T07:59:59+08:00")
        self.deny("CN_COPY_EXPIRED", self.preview, now="2026-12-14T08:00:00+08:00")
        self.deny("M3_STALE_PREVIEW", self.preview, now=EXPIRY)
        for choice in ({}, SNAPSHOT | {"price_fen": 2990}):
            self.deny("M3_INVALID_EVIDENCE", self.preview, choice)
        for value in ("", "a" * 65, "not ascii/", "\u6d4b\u8bd5", True):
            self.deny("invalid_key", self.preview, {"snapshot_id": value})
        request = self.preview()["request"]
        self.deny("M3_STALE_PREVIEW", self.record, request | {"expected_revision": 0})
        for stale in ({"expected_revision": 0}, {"preview_sha256": "0" * 64}):
            self.deny("M3_STALE_PREVIEW", self.record, request | stale, key="prepared")
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.record, request, key="prepared")
        prepare = self.decision
        self.parent("defer", key="defer")
        self.deny("M3_BLOCKED_HISTORICAL", self.preview, decision_id=prepare)
        self.deny("M3_BLOCKED_INELIGIBLE_DECISION", self.preview)

    def test_corrupt_history_and_superseded_source(self):
        original = self.intake()
        self.parent()
        req = self.preview()["request"]
        path = next((self.case.profile / "m3-journal").iterdir())
        raw = path.read_bytes()
        path.write_bytes(raw + b" ")
        self.deny("M3_CORRUPT_HISTORY", self.record, req)
        path.write_bytes(raw)
        # A newer trusted source checkpoint invalidates the prepared choice.
        self.case.add("listing", SNAPSHOT["snapshot_id"], {"snapshot_id": "other"},
                      revision=2, previous=original)
        self.deny("M3_STALE_PREVIEW", self.record, req)
        self.deny("M3_STALE_PREVIEW", self.record, req, key="prepared")

    def test_sourced_screening_stop(self):
        self.intake()
        self.parent()
        stamp = "2026-12-13T09:00:00+08:00"
        chain = self.case.store._preflight(CUTOFF)
        rubric = chain.revisions["cn_rubric", "rubric"]
        gate = chain.revisions["cn_gate", "ad_eligibility"]
        revised = dict(revision=2, decision_id="c" * 32, parent_decision_id="b" * 32,
                       observed=stamp, cutoff=stamp, received=stamp, recorded=stamp)
        self.case.add("rubric", "rubric", {"window_end": "2026-12-13T00:00:00+08:00",
                                          "score_floor": 20}, previous=rubric[0]["source_byte_sha256"], **revised)
        self.case.add("gate", "ad_eligibility", {"gate": "ad_eligibility", "hit": True,
                                                "source_ref": "independent-hit"},
                      previous=gate[0]["source_byte_sha256"], **revised)
        self.deny("M3_BLOCKED_INELIGIBLE_DECISION", self.preview, cutoff=stamp, now=stamp)

    def test_uncertainty_keeps_fence(self):
        self.intake(readback={"status": "UNCERTAIN", "returned_fields": None})
        self.parent()
        request = self.preview()["request"]
        result = self.record(request, now=RESERVED_AT)
        self.assertEqual(result["status"], "UNCERTAIN")
        before = self.files()
        for operation in (listing.read_cn_listing, listing.reconcile_cn_listing):
            view = self.call(operation, result["attempt_id"], now=RESERVED_AT)
            self.assertEqual(view["status"], "UNCERTAIN")
            self.assertEqual(view["block"], "M3_UNCERTAIN_RECONCILIATION_REQUIRED")
            self.assertIsNone(view["receipt_bytes"])
            self.assertFalse(view["created"])
        self.assertEqual(self.files(), before)
        self.deny_pending_retries(request, now=RESERVED_AT)

    def deny_pending_retries(self, request, *, now):
        changed = request | {"choice": {"snapshot_id": "changed"}}
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.record, changed, now=now)
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.record, request, key="prepared", now=now)
        self.deny("M3_UNCERTAIN_RECONCILIATION_REQUIRED", self.record, request, now=now)
        self.deny("M3_UNCERTAIN_RECONCILIATION_REQUIRED", self.record, request, key="new-key", now=now)

    def interrupt(self, request, *, after):
        from workflow_m3_journal import JournalStore
        append = JournalStore._append

        def interrupted(journal, history, now, stamp, kind, payload):
            if after == "effect" and kind == "RESULT":
                raise RuntimeError("lost process before result publication")
            result = append(journal, history, now, stamp, kind, payload)
            if after == "reservation" and kind == "RESERVED":
                raise RuntimeError("lost process after reservation")
            return result

        with patch.object(JournalStore, "_append", interrupted):
            with self.assertRaisesRegex(RuntimeError, "lost process"):
                self.record(request, now=RESERVED_AT)
        self.restart()
        state = choices.read_cn_choices(self.case.workbench, **self.custody(now=RECOVER_AT))
        attempt = state["pending_attempt_id"]
        self.assertIsNotNone(attempt)
        event, = (json.loads(raw)["event"] for path, raw in self.files().items()
                  if path.parent.name == "m3-journal" and json.loads(raw)["event"]["event_id"] == attempt)
        self.assertEqual(event["recorded_at"], RESERVED_AT)
        return attempt

    def test_bare_reservation_stays_locked_across_restart(self):
        self.intake()
        self.parent()
        request = self.preview()["request"]
        attempt = self.interrupt(request, after="reservation")
        before = self.files(), self.checkpoint.load()
        self.assertFalse((self.case.profile / "m3-cn-listing-effects").exists())
        for operation in (listing.read_cn_listing, listing.reconcile_cn_listing):
            view = self.call(operation, attempt, now=RECOVER_AT)
            self.assertEqual(view["status"], "UNCERTAIN")
            self.assertEqual(view["block"], "M3_UNCERTAIN_RECONCILIATION_REQUIRED")
            self.assertIsNone(view["receipt_bytes"])
            self.assertFalse(view["created"])
        self.deny_pending_retries(request, now=RECOVER_AT)
        self.assertEqual((self.files(), self.checkpoint.load()), before)

    def test_prepared_effect_stays_uncertain_before_publication(self):
        self.intake()
        self.parent()
        request = self.preview()["request"]
        rename = os.rename

        def interrupted(source, destination, *args, **kwargs):
            if Path(source).name.startswith(".m3-cn-listing-"):
                raise RuntimeError("lost process before effect publication")
            return rename(source, destination, *args, **kwargs)

        with patch.object(os, "rename", interrupted):
            with self.assertRaisesRegex(RuntimeError, "lost process before effect publication"):
                self.record(request, now=RESERVED_AT)
        self.restart()
        attempt, = self.effects_checkpoint.load()
        directory = self.case.profile / "m3-cn-listing-effects"
        self.assertEqual(list(directory.iterdir()), [])
        before = self.files(), self.checkpoint.load()
        for operation in (listing.read_cn_listing, listing.reconcile_cn_listing):
            view = self.call(operation, attempt, now=RECOVER_AT)
            self.assertEqual(view["status"], "UNCERTAIN")
            self.assertIsNone(view["receipt_bytes"])
            self.assertFalse(view["created"])
        self.deny_pending_retries(request, now=RECOVER_AT)
        self.assertEqual((self.files(), self.checkpoint.load()), before)

    def test_interrupted_effect_reconciles_once(self):
        self.intake()
        self.parent()
        request = self.preview()["request"]
        attempt = self.interrupt(request, after="effect")
        path, = (self.case.profile / "m3-cn-listing-effects").iterdir()
        original_proof = path.read_bytes()
        effect = json.loads(original_proof)
        self.assertEqual(effect["effect_recorded_at"], RESERVED_AT)
        self.assertEqual(effect["receipt"]["data"]["source_pins"]["readback"]["recorded_at"], CUTOFF)
        self.assertEqual(effect["readback_sha256"], effect["external_pins"]["readback"])

        path.write_bytes(identity.semantic_json_bytes(effect | {"effect_recorded_at": RECOVER_AT}))
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.call, listing.reconcile_cn_listing,
                  attempt, now=RECOVER_AT)
        path.write_bytes(original_proof)
        alias = self.case.root / "linked-effect"
        alias.hardlink_to(path)
        self.deny("M3_IDEMPOTENCY_CONFLICT", self.call, listing.reconcile_cn_listing,
                  attempt, now=RECOVER_AT)
        alias.unlink()
        self.reject_replacement(request, attempt, path, original_proof)

        before = self.files()
        linked = self.call(listing.reconcile_cn_listing, attempt, now=RECOVER_AT)
        self.assertTrue(linked["created"])
        self.assertEqual(linked["status"], "SETTLED")
        after = self.files()
        appended, = after.keys() - before.keys()
        self.assertEqual({key: after[key] for key in before}, before)
        event = json.loads(after[appended])["event"]
        self.assertEqual((event["kind"], event["recorded_at"]), ("RESOLUTION", RECOVER_AT))
        self.deny_operations("CLOCK_ROLLBACK", request, attempt, now=RESERVED_AT)
        proof = event["payload"]["proof"]
        self.assertEqual(proof["effect_recorded_at"], RESERVED_AT)
        self.assertEqual(proof["effect_byte_sha256"], identity.raw_sha256(original_proof))

        self.restart()
        checkpoint = self.checkpoint.load()
        read = self.call(listing.read_cn_listing, attempt, now=RECOVER_AT)
        self.assertEqual(read["receipt_bytes"], linked["receipt_bytes"])
        for retry in (self.call(listing.reconcile_cn_listing, attempt, now=RECOVER_AT),
                      self.record(request, now=RECOVER_AT)):
            self.assertEqual(retry["receipt_bytes"], linked["receipt_bytes"])
            self.assertFalse(retry["created"])
        self.assertEqual((self.files(), self.checkpoint.load()), (after, checkpoint))

        self.reject_missing_and_changed_proof(request, attempt, path)

    def deny_operations(self, code, request, attempt, *, now):
        self.deny(code, self.preview, request["choice"], decision_id=request["decision_id"], now=now)
        self.deny(code, self.record, request, now=now)
        self.deny(code, self.record, request, key="new-key", now=now)
        for operation in (listing.read_cn_listing, listing.reconcile_cn_listing):
            self.deny(code, self.call, operation, attempt, now=now)

    def reject_missing_and_changed_proof(self, request, attempt, path):
        original = path.read_bytes()
        path.unlink()
        path.parent.rmdir()
        self.restart()
        self.deny_operations("M3_IDEMPOTENCY_CONFLICT", request, attempt, now=RECOVER_AT)
        path.parent.mkdir()
        self.reject_replacement(request, attempt, path, original)

    def reject_replacement(self, request, attempt, path, original):
        altered = identity.semantic_json_bytes(json.loads(original) | {"effect_recorded_at": RECOVER_AT})
        changed = path.with_name(f"{attempt}-{identity.raw_sha256(altered)}.json")
        path.unlink(missing_ok=True)
        changed.write_bytes(altered)
        self.restart()
        self.deny_operations("M3_IDEMPOTENCY_CONFLICT", request, attempt, now=RECOVER_AT)
        changed.unlink()
        path.write_bytes(original)


def negative(name, code, *, now=CUTOFF, **mutation):
    def test(self):
        self.intake(**mutation)
        self.parent()
        self.deny(code, self.preview, now=now)

    setattr(ListingCase, f"test_reject_{name}", test)


negative("foreign_claim", "CN_COPY_NOT_APPROVED",
         copy_edit=lambda c: c["detail_and_visual_specs"]["detail_cards"][0].update(body="Competitor claim"))
negative("ph_leakage", "CN_COPY_NOT_APPROVED",
         copy_edit=lambda c: c["detail_and_visual_specs"].update(locale="en-PH"))
negative("unapproved_ref", "CN_COPY_NOT_APPROVED",
         copy_edit=lambda c: c["seller_facts"][0].update(seller_source_ref="foreign"))
negative("missing_copy", "CN_LISTING_SOURCE_REQUIRED", missing="copy")
negative("missing_readback", "CN_LISTING_SOURCE_REQUIRED", missing="readback")
negative("unsourced_terms", "CN_LISTING_SOURCE_REQUIRED", missing="terms")
negative("unavailable_terms", "CN_TERMS_INELIGIBLE", terms={"available": False})
negative("ineligible_terms", "CN_TERMS_INELIGIBLE", terms={"eligible": False})
negative("expired_terms", "invalid_evidence_window", now="2026-12-13T08:00:01+08:00",
         windows={"terms": {"expiry": "2026-12-13T08:00:01+08:00"}})
negative("stale_readback", "invalid_evidence_window", now="2026-12-13T08:00:01+08:00",
         windows={"readback": {"expiry": "2026-12-13T08:00:01+08:00"}})
negative("foreign_readback_lineage", "CN_LISTING_SOURCE_LINEAGE",
         windows={"readback": {"decision_id": "d" * 32}})
negative("medical_warranty_certification_and_playable_claims", "CN_COPY_NOT_APPROVED",
         copy_edit=lambda c: c["detail_and_visual_specs"]["detail_cards"][0].update(
             body="Medical device, certified, lifetime warranty. Published with playable video."))
negative("zero_selected_stock", "CN_STOCK_INELIGIBLE", sku={"stock": 0})
negative("negative_stock", "CN_STOCK_INELIGIBLE", sku={"stock": -1})
negative("below_floor", "CN_PRICE_INELIGIBLE", sku={"price_fen": 2199})
negative("zero_price", "CN_PRICE_INELIGIBLE", sku={"price_fen": 0})
negative("boolean_price", "CN_PRICE_INELIGIBLE", sku={"price_fen": True})
negative("text_price", "CN_PRICE_INELIGIBLE", sku={"price_fen": "2990"})
negative("over_limit_price", "CN_PRICE_INELIGIBLE", sku={"price_fen": 10**12 + 1})
negative("wrong_revision", "CN_SKU_MISMATCH", sku={"seller_sku_revision": 2})
negative("mismatched_readback", "CN_READBACK_MISMATCH", returned={"stock": 99})
negative("failed_readback", "CN_READBACK_INELIGIBLE", readback={"status": "FAILED"})
negative("terminal_readback", "CN_READBACK_INELIGIBLE", readback={"status": "TERMINAL_FAILURE"})
negative("contradictory_publish", "CN_LISTING_LIVE_FLAG",
         source_flags={"sku": identity.offline_flags() | {"listing_publish_allowed": True}})
negative("contradictory_live", "CN_LISTING_LIVE_FLAG",
         readback={"flags": identity.offline_flags() | {"publication_authorized": True}})


def audit(event, args):
    def in_listing_custody(value):
        if isinstance(value, int):
            return False
        path = Path(os.fsdecode(value))
        if not path.is_relative_to(isolation.ROOT):
            return False
        parts = path.relative_to(isolation.ROOT).parts
        if not parts or not re.fullmatch(r"case-[a-z0-9_]+", parts[0]):
            return False
        if len(parts) == 2 and parts[1] in {"listing-effect-checkpoint", "listing-effect-checkpoint.next"}:
            return event in {"open", "os.rename"}
        if len(parts) < 3 or parts[1] != "bava-tokenplan-new-test-design-qa-cn":
            return False
        if len(parts) == 3 and re.fullmatch(r"\.m3-cn-listing-[a-z0-9_]+(?:\.publishing)?", parts[2]):
            return event in {"open", "os.rename", "os.link", "os.remove"}
        if parts[2] != "m3-cn-listing-effects":
            return False
        if len(parts) == 3:
            return event in {"os.mkdir", "os.listdir", "os.scandir"}
        return (len(parts) == 4 and re.fullmatch(r"[0-9a-f]{32}-[0-9a-f]{64}\.json", parts[3])
                and event in {"open", "os.rename", "os.link"})

    if isolation.ACTIVE and not isolation.STARTUP and event in {
        "open", "os.mkdir", "os.listdir", "os.scandir", "os.rename", "os.link", "os.remove",
    }:
        targets = args[:2] if event in {"os.rename", "os.link"} else args[:1]
        if all(in_listing_custody(target) for target in targets):
            return
    isolation.audit(event, args)


def run(mode):
    global listing
    sys.addaudithook(audit)
    with TemporaryDirectory(prefix="a6cn-", dir="C:/tmp") as tmp:
        isolation.ROOT = research.ROOT = root = Path(tmp).resolve(strict=True)
        assert len(str(root)) <= 25
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        with isolation.traced(startup=True):
            import workflow_m3_cn_listing as listing
        if mode == "seed":
            case = ListingCase()
            try:
                case.setUp()
                case.intake()
                case.parent()
                original = listing._decode

                def delegated(value):
                    FIXTURE.read_bytes()
                    return original(value)

                with patch.object(listing, "_decode", delegated):
                    with case.assertRaisesRegex(AssertionError, "forbidden indirect filesystem access"):
                        case.preview()
                assert isolation.HITS == ["forbidden indirect filesystem access"]
                print("OPTION_A seeded_indirect_open_denied=1")
            finally:
                case.doCleanups()
        else:
            result = unittest.TextTestRunner(verbosity=2).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(ListingCase))
            assert result.wasSuccessful() and not result.skipped
            assert PUBLIC | {"<module>"} <= isolation.CALLS and not isolation.HITS
            assert "workflow_m3_ph" not in sys.modules
            print("OPTION_A runtime_entrypoints=4 runtime_hits=0 prod_fixture_reads=0 standalone_no_ph=1")
            print(f"CHECKS tests={result.testsRun} failures=0 errors=0 skips=0")
    assert not root.exists()


if __name__ == "__main__":
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    if len(sys.argv) == 2:
        assert sys.argv[1] in {"normal", "seed"}
        run(sys.argv[1])
    else:
        isolation.static_scan()
        for mode in ("normal", "seed"):
            subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, mode],
                           check=True, timeout=240)
