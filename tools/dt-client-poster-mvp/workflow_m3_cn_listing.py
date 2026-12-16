"""CN/Douyin offline listing snapshots backed by trusted local intake.

The listing manifest, seller copy, SKU, floor, terms and independent readback
are source records tied to the prepared screening. Preview pins their exact
bytes and semantic digests. The business request supplies only the operation envelope and snapshot ID.
Trusted Workbench callers provide a separate effect_checkpoint_store with
load() and atomic durable save(pins), scoped to this exact identity and outside
the effect directory. It starts with an empty dict and retains every attempt's
pin across restarts. The shared journal owns reservation, replay and resolution.
"""

import json
import os
from pathlib import Path
import re
import stat
from tempfile import mkstemp

from workflow_m3_cn_choice import _Choice, _FLAGS, _at
from workflow_m3_identity import (
    IdentityError, raw_sha256, semantic_json_bytes, semantic_sha256,
    validate_active_evidence, validate_attempt_id, validate_decision_id,
    validate_expected_revision, validate_key, validate_preview_sha256,
)
from workflow_m3_journal import _path_info, _read_file, open_journal
from workflow_m3_sources import _decode, _window, open_sources


_OPERATION = "cn_listing"
_INVALID = "M3_INVALID_EVIDENCE"
_CORRUPT = "M3_CORRUPT_HISTORY"
_CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
_HISTORICAL = "M3_BLOCKED_HISTORICAL"
_INELIGIBLE = "M3_BLOCKED_INELIGIBLE_DECISION"
_PENDING = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
_STALE = "M3_STALE_PREVIEW"
# Semantic pin of the accepted copy-cn seller-only projection, independently
# of the intake wrapper and its actual stored-byte digest.
_COPY_APPROVAL = "1d1d245d0429e674ad0f525e9f3899b7882bcabb9b11c55197adfc100caf77d6"
_SOURCE_TYPES = {
    "copy": "cn_copy_approved", "sku": "cn_listing_sku", "floor": "cn_listing_floor",
    "terms": "cn_listing_terms", "readback": "cn_listing_readback",
}
_SELLER_IDS = ("seller_shop", "product_id", "sku_id")
_REQUEST = {"case_id", "decision_id", "operation", "expected_revision", "preview_sha256", "choice"}


class CNListingError(IdentityError):
    """Machine-readable denial with no local paths or raw source values."""


def _require(condition, code=_INVALID):
    if not condition:
        raise CNListingError(code)


def _fields(value, *keys):
    _require(type(value) is dict and set(value) == set(keys))


def _same(left, right):
    return semantic_json_bytes(left) == semantic_json_bytes(right)


def _choice(value):
    _fields(value, "snapshot_id")
    return validate_key(value["snapshot_id"])


def _copy_fields(copy, identity, at, now):
    _require(semantic_sha256(copy) == _COPY_APPROVAL, "CN_COPY_NOT_APPROVED")
    _require(_at(copy["observed_at"]) <= _at(copy["cutoff_at"]) <= at
             and _at(copy["recorded_at"]) <= at <= now < _at(copy["valid_until"]),
             "CN_COPY_EXPIRED")
    case = copy["case_pin"]
    seller = case["seller_identity"]
    observed = case["research_identity"]
    _require(_same(seller, {key: identity[key] for key in seller})
             and _same(observed, {"site": identity["site"], "observed_shop": identity["observed_shop"],
                                  "product_id": identity["competitor_product_id"],
                                  "sku_id": identity["competitor_sku_id"]})
             and case["loop_product_id"] == identity["loop_product_id"], "CN_COPY_IDENTITY_MISMATCH")
    facts = {fact["field"]: fact for fact in copy["seller_facts"]}
    for fact in facts.values():
        source = copy["seller_sources"][fact["seller_source_ref"]]
        _require(fact["field"] in source["fields_covered"] and fact["permitted_for_copy"] is True
                 and _at(source["observed_at"]) <= at < _at(source["valid_until"]))
    detail = copy["detail_and_visual_specs"]
    for item in detail["detail_cards"] + detail["visual_specs"]:
        for ref in item["seller_source_refs"]:
            source = copy["seller_sources"][ref]
            _require(_at(source["observed_at"]) <= at <= now < _at(source["valid_until"]))
    return {
        **seller,
        "title": facts["product_name"]["value"],
        "description": [card["body"] for card in detail["detail_cards"]],
        "search_terms": [facts["product_name"]["value"]],
        "tags": [facts["material_type"]["value"]],
        "category_id": case["category_id"],
        "brand_status": facts["brand_status"]["value"],
        "required_attributes": [facts[name] for name in
                                ("pack_count", "drawer_count", "dimensions_cm",
                                 "package_weight_g", "material_type")],
    }, detail


def _sku_fields(row, floor, identity):
    _fields(row, *_SELLER_IDS, "seller_sku_revision", "currency", "price_fen", "stock")
    _fields(floor, *_SELLER_IDS, "seller_sku_revision", "currency", "floor_fen")
    pins = {key: identity[key] for key in (*_SELLER_IDS, "currency")}
    pins["seller_sku_revision"] = identity["sku_revision"]
    _require(all(_same({key: item[key] for key in pins}, pins) for item in (row, floor)),
             "CN_SKU_MISMATCH")
    price, minimum, stock = row["price_fen"], floor["floor_fen"], row["stock"]
    _require(type(price) is int and type(minimum) is int and 0 < minimum <= price <= 10**12,
             "CN_PRICE_INELIGIBLE")
    _require(type(stock) is int and stock > 0, "CN_STOCK_INELIGIBLE")
    return {key: value for key, value in row.items() if key != "seller_sku_revision"} | {
        "sku_revision": pins["seller_sku_revision"], "floor_fen": minimum, "minor_unit": "fen",
    }


def _term_fields(terms, identity):
    _fields(terms, *_SELLER_IDS, "seller_sku_revision", "term_id", "eligible", "available", "kind")
    validate_key(terms["term_id"])
    _require(all(terms[key] == identity[key] for key in _SELLER_IDS)
             and type(terms["seller_sku_revision"]) is int
             and terms["seller_sku_revision"] == identity["sku_revision"]
             and terms["eligible"] is True and terms["available"] is True
             and terms["kind"] == "standard_synthetic_sale", "CN_TERMS_INELIGIBLE")
    return terms


def _returned(sections, snapshot_id, screening_id):
    sku = sections["2.3"]
    return {"snapshot_id": snapshot_id, "screening_id": screening_id,
            "sku_revision": str(sku["sku_revision"]),
            **{key: sku[key] for key in (*_SELLER_IDS, "currency", "price_fen", "stock")},
            "term_id": sections["2.4"]["term_id"],
            "spec_sha256": sections["2.2"]["spec_sha256"],
            "section_sha256": {key: semantic_sha256(value) for key, value in sections.items()}}


class _Listing:
    def __init__(self, workbench, root, identity, context, source_checkpoint, checkpoint_store,
                 effect_checkpoint_store, cutoff, now):
        self.root, self.identity, self.now, self.cutoff = Path(root), identity, now, cutoff
        self.case = _Choice(workbench, self.root, identity, context, source_checkpoint,
                            checkpoint_store, cutoff, now)
        self.history = self.case.history
        self.records = {}
        self.latest = {}
        # Iterate in custody order, retaining retired revisions for historical validation.
        store = open_sources(self.root, identity=self.case.scope, checkpoint=source_checkpoint, now=now)
        for pins, record in store._preflight(now).records.values():
            digest = pins["source_byte_sha256"]
            self.records[digest] = pins, record
            self.latest[pins["source_type"], pins["source_id"]] = digest
        self.listings = {}
        self.effects = self.root / self.case.scope["profile"] / "m3-cn-listing-effects"
        _require(effect_checkpoint_store is not None and effect_checkpoint_store is not checkpoint_store,
                 "CN_CHECKPOINT_REQUIRED")
        self.effect_checkpoint_store = effect_checkpoint_store
        self.check_history()
        self.proofs = self.read_proofs()

    def _source(self, digest, kind, screening, at, now, *, active):
        validate_preview_sha256(digest)
        _require(digest in self.records, "CN_LISTING_SOURCE_REQUIRED")
        pins, record = self.records[digest]
        _require(pins["source_type"] == kind and all(pins[key] == screening[key] for key in
                     ("decision_id", "parent_decision_id", "rule_version")), "CN_LISTING_SOURCE_LINEAGE")
        if active:
            _require(self.latest[kind, pins["source_id"]] == digest, "CN_LISTING_SOURCE_SUPERSEDED")
        _require(_at(pins["received_at"]) <= _at(pins["cutoff"]) <= at
                 and _at(record["recorded_at"]) <= at, "CN_LISTING_SOURCE_STALE")
        validate_active_evidence(**_window(pins), now=now)
        body = json.loads(record["raw_bytes"])
        _require(_same(body["flags"], {key: _FLAGS[key] for key in body["flags"] if key in _FLAGS}),
                 "CN_LISTING_LIVE_FLAG")
        data = body["data"]
        _require(data.pop("source_ref", None) == pins["source_id"])
        return data, {key: pins[key] for key in
                             ("source_type", "source_id", "revision", "source_byte_sha256",
                              "source_semantic_sha256", "receipt_id", "receipt_sha256",
                              "observed_at", "received_at", "cutoff", "valid_until")} | {
                                  "event_byte_sha256": record["event_byte_sha256"],
                                  "recorded_at": record["recorded_at"],
                              }

    def snapshot(self, digest, decision, now, *, active):
        screening = decision["screening"]
        at, clock = _at(screening["cutoff"]), _at(now)
        manifest, pin = self._source(digest, _OPERATION, screening, at, now, active=active)
        _fields(manifest, "snapshot_id", *_SOURCE_TYPES)
        _require(manifest["snapshot_id"] == pin["source_id"])
        payloads, source_pins = {}, {"snapshot": pin}
        for key, kind in _SOURCE_TYPES.items():
            payloads[key], source_pins[key] = self._source(
                manifest[key], kind, screening, at, now, active=active)
        _fields(payloads["copy"], "approved_projection")
        approved = _decode(payloads["copy"]["approved_projection"].encode("utf-8"))
        seller, detail = _copy_fields(approved, self.identity, at, clock)
        mapping = decision["draft"]
        _require(all(seller[key] == mapping[key] for key in _SELLER_IDS)
                 and seller["sku_revision"] == mapping["mapped_sku_revision"],
                 "CN_COPY_IDENTITY_MISMATCH")
        sku = _sku_fields(payloads["sku"], payloads["floor"], self.identity)
        terms = _term_fields(payloads["terms"], self.identity)
        sections = {"2.1": seller, "2.2": detail, "2.3": sku, "2.4": terms}
        returned = payloads["readback"]
        _fields(returned, "status", "flags", "returned_fields")
        _require(_same(returned["flags"], _FLAGS), "CN_LISTING_LIVE_FLAG")
        status = returned["status"]
        if status == "SIMULATED_DRY_RUN_ACCEPTED":
            _require(_same(returned["returned_fields"],
                           _returned(sections, manifest["snapshot_id"], screening["decision_id"])),
                     "CN_READBACK_MISMATCH")
            returned["returned_fields"]["sku_revision"] = sku["sku_revision"]
        else:
            _require(status == "UNCERTAIN" and returned["returned_fields"] is None,
                     "CN_READBACK_INELIGIBLE")
        sections["2.5"] = returned
        return {"snapshot_id": manifest["snapshot_id"], "decision_id": decision["decision_id"],
                "cutoff": screening["cutoff"], "sections": sections, "source_pins": source_pins}

    def check_history(self):
        decisions = {receipt["data"]["decision_id"]: receipt for receipt in self.case.decisions}
        for attempt_id, attempt in self.history.attempts.items():
            intent = attempt["intent"]
            if intent["domain"] != _OPERATION:
                continue
            decision = decisions.get(intent["decision_id"])
            _require(decision and decision["data"]["actor_choice"] == "prepare"
                     and not decision["data"]["system_block"] and intent["operation"] == _OPERATION
                     and intent["channel"] is None, _CORRUPT)
            _require(intent["decision_id"] not in self.listings
                     and _same(intent["parent"], decision["parent_after"])
                     and _at(decision["data"]["recorded_at"]) <= _at(attempt["reserved_at"]), _CORRUPT)
            try:
                snapshot = self.snapshot(attempt["external_pins"]["snapshot"], decision["data"],
                                         attempt["reserved_at"], active=False)
                _, expected, external = self.binding(snapshot, decision["parent_after"], decision["data"])
                _require(_same(intent, expected) and _same(attempt["external_pins"], external)
                         and attempt["linked_cutoffs"] == [snapshot["cutoff"]], _CORRUPT)
                receipt = self.receipt(snapshot, intent["parent"])
                if attempt["receipt_bytes"] is not None:
                    _require(receipt is not None and _same(json.loads(attempt["receipt_bytes"]), {
                        **receipt, "scope": self.case.scope, "attempt_id": attempt_id,
                    }), _CORRUPT)
                    self.listings[intent["decision_id"]] = attempt
            except IdentityError as error:
                raise CNListingError(_CORRUPT) from error

    def eligible_choice(self, decision_id):
        current = self.case.current
        _require(current is not None, "CN_PREPARED_CHOICE_REQUIRED")
        if decision_id != current["decision_id"]:
            known = any(item["data"]["decision_id"] == decision_id for item in self.case.decisions)
            raise CNListingError(_HISTORICAL if known else "m1_conflict")
        _require(current["actor_choice"] == "prepare" and not self.case.inspect()["system_block"],
                 _INELIGIBLE)
        return current

    def lifecycle(self, decision_id, *, pending_id=None):
        current = self.eligible_choice(decision_id)
        _require(self.history.pending is None or self.history.pending == pending_id, _PENDING)
        if self.history.pending is None:
            _require(self.case.inspect()["reuse_allowed"], _STALE)
        else:
            choices = self.history.attempts[self.case.decisions[-1]["attempt_id"]]["intent"]["choices"]
            _require(self.case.research["reason_codes"] == ["journal_unresolved"]
                     and current["screening"] == self.case.screen()
                     and current["source_graph_sha256"] == self.case.graph_sha(choices["journal_pin"])
                     and self.case.rate_pin == choices["rate_source"] and self.case.rate is False, _STALE)
        return current

    def binding(self, snapshot, parent, decision):
        external = {key: pin["source_byte_sha256"] for key, pin in snapshot["source_pins"].items()}
        graph = semantic_sha256({"source_pins": snapshot["source_pins"],
                                 "choice_graph": decision["source_graph_sha256"]})
        request = {"case_id": self.identity["case_id"], "decision_id": snapshot["decision_id"],
                   "operation": _OPERATION, "expected_revision": parent["revision"],
                   "choice": {"snapshot_id": snapshot["snapshot_id"]}}
        request["preview_sha256"] = semantic_sha256({"request": request, "parent": parent, "graph": graph})
        intent = {"decision_id": request["decision_id"], "domain": _OPERATION,
                  "operation": _OPERATION, "channel": None, "source_graph_sha256": graph,
                  "parent": parent, "preview_sha256": request["preview_sha256"],
                  "choices": request["choice"]}
        return request, intent, external

    def preview(self, choice, decision_id):
        snapshot_id = _choice(choice)
        validate_decision_id(decision_id, site_profile=self.case.scope["site_profile"])
        current = self.lifecycle(decision_id)
        digest = self.latest.get((_OPERATION, snapshot_id))
        _require(digest is not None, "CN_LISTING_SOURCE_REQUIRED")
        snapshot = self.snapshot(digest, current, self.now, active=True)
        request, _, _ = self.binding(snapshot, self.case.parent, current)
        return {"request": request, "snapshot": snapshot}

    def receipt(self, snapshot, parent):
        if snapshot["sections"]["2.5"]["status"] != "SIMULATED_DRY_RUN_ACCEPTED":
            return None
        return {"outcome": "APPLIED", "flags": dict(_FLAGS), "data": snapshot,
                "parent_after": {"revision": parent["revision"] + 1,
                                 "decision_sha256": semantic_sha256(snapshot)}}

    def effect(self, attempt_id, key, intent, external, receipt, recorded_at):
        return {
            "scope": self.case.scope, "attempt_id": attempt_id, "key": key,
            "intent_sha256": semantic_sha256(intent), "external_pins": external,
            "readback_sha256": external["readback"], "effect_recorded_at": recorded_at,
            "effect_parent": intent["parent"],
            "effect_decision_sha256": receipt["parent_after"]["decision_sha256"],
            "receipt": receipt,
        }

    def read_proofs(self):
        proofs = {}
        try:
            self.case.journal._parents()
            pins = self.effect_checkpoint_store.load()
            _require(type(pins) is dict, _CONFLICT)
            self.effect_pins = pins
            attempts = {key: attempt for key, attempt in self.history.attempts.items()
                        if attempt["intent"]["domain"] == _OPERATION}
            directory = _path_info(self.effects, stat.S_ISDIR, absent=True)
            entries = set(self.effects.iterdir()) if directory is not None else set()
            decisions = {item["data"]["decision_id"]: item["data"] for item in self.case.decisions}
            for attempt_id, pin in pins.items():
                attempt = attempts.get(attempt_id)
                _require(attempt is not None and type(pin) is list and len(pin) == 2, _CONFLICT)
                digest, stage_name = pin
                validate_preview_sha256(digest)
                _require(type(stage_name) is str and re.fullmatch(r"\.m3-cn-listing-[a-z0-9_]+", stage_name),
                         _CONFLICT)
                stage = self.effects.parent / stage_name
                path = self.effects / f"{attempt_id}-{digest}.json"
                if path not in entries:
                    # The prepared stage proves that exclusive publication has not started
                    # (or, on Windows, that its atomic rename has not happened).
                    _require(attempt["receipt_bytes"] is None and
                             raw_sha256(_read_file(stage)) == digest, _CONFLICT)
                    continue
                entries.remove(path)
                _require(_path_info(stage, stat.S_ISREG, absent=True) is None, _CONFLICT)
                links = 1
                if os.name != "nt":
                    publishing = stage.with_name(stage.name + ".publishing")
                    info = _path_info(publishing, stat.S_ISREG, absent=True, links=(1, 2))
                    if info is not None and os.path.samestat(info, path.lstat()):
                        links = 2
                raw = _read_file(path, links=links)
                _require(raw_sha256(raw) == digest, _CONFLICT)
                effect = json.loads(raw)
                stamp = effect["effect_recorded_at"]
                _require(_at(stamp) == _at(attempt["reserved_at"]), _CONFLICT)
                intent, external = attempt["intent"], attempt["external_pins"]
                snapshot = self.snapshot(external["snapshot"], decisions[intent["decision_id"]],
                                         stamp, active=False)
                receipt = self.receipt(snapshot, intent["parent"])
                _require(receipt is not None and raw == semantic_json_bytes(self.effect(
                    attempt_id, attempt["key"], intent, external, receipt, stamp)), _CONFLICT)
                effect.pop("readback_sha256")
                proof = effect | {"effect_byte_sha256": digest}
                _require(attempt["proof_sha256"] in (None, semantic_sha256(proof)), _CONFLICT)
                proofs[attempt_id] = proof
            _require(not entries and all(attempt["receipt_bytes"] is None or key in proofs
                                         for key, attempt in attempts.items()), _CONFLICT)
            self.case.journal._parents()
            if directory is not None:
                current = _path_info(self.effects, stat.S_ISDIR)
                _require(os.path.samestat(directory, current) and set(self.effects.iterdir()) == {
                    self.effects / f"{key}-{proof['effect_byte_sha256']}.json"
                    for key, proof in proofs.items()
                }, _CONFLICT)
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise CNListingError(_CONFLICT) from error
        _require(all(_at(proof["effect_recorded_at"]) <= _at(self.now) for proof in proofs.values()),
                 "CLOCK_ROLLBACK")
        return proofs

    def publish_effect(self, effect):
        content = semantic_json_bytes(effect)
        attempt_id, digest = effect["attempt_id"], raw_sha256(content)
        _require(attempt_id not in self.effect_pins, _CONFLICT)
        self.case.journal._parents()
        self.effects.mkdir(exist_ok=True)
        _path_info(self.effects, stat.S_ISDIR)
        path = self.effects / f"{attempt_id}-{digest}.json"
        descriptor, filename = mkstemp(prefix=".m3-cn-listing-", dir=self.effects.parent)
        stage = Path(filename)
        pin_started = False
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            _path_info(self.effects, stat.S_ISDIR)
            # Pin the exact candidate before the final filename can be visible.
            pin_started = True
            self.effect_checkpoint_store.save(self.effect_pins | {attempt_id: [digest, stage.name]})
            if os.name == "nt":
                os.rename(stage, path)
            else:
                publishing = stage.with_name(stage.name + ".publishing")
                os.rename(stage, publishing)
                os.link(publishing, path)
                publishing.unlink()
        except FileExistsError as error:
            raise CNListingError(_CONFLICT) from error
        finally:
            if not pin_started:
                stage.unlink(missing_ok=True)
        _require(_read_file(path) == content, _CONFLICT)

    def journal(self, parent, external, cutoff):
        args = self.case.journal_args() | {"read_state": lambda _intent, _now: {
            "parent": parent(), "external_pins": external, "linked_cutoffs": [cutoff], "block": None,
        }}
        return open_journal(self.root, **args)

    def commit(self, payload, key):
        validate_key(key)
        _require(type(payload) is dict and set(payload) == _REQUEST
                 and payload["operation"] == _OPERATION)
        snapshot_id = _choice(payload["choice"])
        validate_expected_revision(payload["expected_revision"])
        validate_preview_sha256(payload["preview_sha256"])
        _require(payload["case_id"] == self.identity["case_id"], "m1_conflict")
        decision_id = payload["decision_id"]
        validate_decision_id(decision_id, site_profile=self.case.scope["site_profile"])
        pending = self.history.pending is not None
        if pending:
            self.eligible_choice(decision_id)
        else:
            self.lifecycle(decision_id)
        saved = self.history.attempts.get(self.history.keys.get(key))
        key_matches = True
        if saved is not None:
            intent = saved["intent"]
            key_matches = (intent["domain"] == _OPERATION and _same(intent["choices"], payload["choice"])
                           and intent["decision_id"] == decision_id
                           and intent["parent"]["revision"] == payload["expected_revision"]
                           and intent["preview_sha256"] == payload["preview_sha256"])
        if pending:
            _require(key_matches, _CONFLICT)
            raise CNListingError(_PENDING)
        duplicate = saved is None and decision_id in self.listings
        if (_OPERATION, snapshot_id) not in self.latest:
            _require(key_matches and not duplicate, _CONFLICT)
        preview = self.preview(payload["choice"], decision_id)
        _require(_same(payload, preview["request"]), _STALE)
        _require(key_matches and not duplicate, _CONFLICT)
        snapshot = preview["snapshot"]
        parent = self.case.parent
        _, intent, external = self.binding(snapshot, parent, self.case.current)
        current = json.loads(saved["receipt_bytes"])["parent_after"] if saved else parent

        def complete(attempt_id, stamp):
            nonlocal current
            completed = self.snapshot(external["snapshot"], self.case.current, stamp, active=True)
            receipt = self.receipt(completed, parent)
            if receipt is not None:
                self.publish_effect(self.effect(attempt_id, key, intent, external, receipt, stamp))
                current = receipt["parent_after"]
            return receipt

        return self.journal(lambda: current, external, snapshot["cutoff"]).commit(
            key, intent, complete)

    def inspect(self, attempt_id):
        attempt = self.attempt(attempt_id)
        receipt = attempt["receipt_bytes"]
        block = None
        try:
            decision = self.lifecycle(attempt["intent"]["decision_id"], pending_id=attempt_id)
            self.snapshot(attempt["external_pins"]["snapshot"], decision, self.now, active=True)
        except IdentityError as error:
            block = error.code
        return {"attempt_id": attempt_id, "created": False, "receipt_bytes": receipt,
                "status": "UNCERTAIN" if receipt is None else "HISTORICAL" if block else "SETTLED",
                "block": block or (_PENDING if receipt is None else None),
                "reuse_allowed": receipt is not None and block is None}

    def attempt(self, attempt_id):
        validate_attempt_id(attempt_id)
        attempt = self.history.attempts.get(attempt_id)
        _require(attempt and attempt["intent"]["domain"] == _OPERATION, "M3_UNKNOWN_ATTEMPT")
        return attempt

    def reconcile(self, attempt_id):
        attempt = self.attempt(attempt_id)
        view = self.inspect(attempt_id)
        proof = self.proofs.get(attempt_id)
        if proof is None:
            return view
        if view["receipt_bytes"] is not None:
            return view
        intent = attempt["intent"]
        external = attempt["external_pins"]
        result = self.journal(lambda: intent["parent"], external,
                              proof["receipt"]["data"]["cutoff"]).reconcile(
            attempt_id, lambda _reservation, _stamp: proof)
        return result | {"block": view["block"] if view["block"] != _PENDING else None}


def _operate(workbench, action, *, workspace_root=None, identity=None, context=None,
             source_checkpoint=None, checkpoint_store=None, effect_checkpoint_store=None,
             cutoff=None, now=None):
    _require(workspace_root is not None, "m1_workspace_required")
    try:
        with workbench.gate:
            listing = _Listing(workbench, workspace_root, identity, context, source_checkpoint,
                               checkpoint_store, effect_checkpoint_store, cutoff, now)
            return action(listing) | _FLAGS
    except IdentityError as error:
        if isinstance(error, CNListingError):
            raise
        raise CNListingError("CLOCK_ROLLBACK" if error.code == "clock_rollback" else error.code) from error
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise CNListingError(_CORRUPT) from error


def preview_cn_listing(workbench, choice, *, decision_id, **custody):
    """Return a proposed snapshot and the exact event envelope without writes."""
    return _operate(workbench, lambda listing: listing.preview(choice, decision_id), **custody)


def record_cn_listing(workbench, payload, *, idempotency_key, **custody):
    """Journal an independently simulated outcome or a durable uncertainty."""
    return _operate(workbench, lambda listing: listing.commit(payload, idempotency_key), **custody)


def read_cn_listing(workbench, attempt_id, **custody):
    """Read the immutable bytes and current eligibility for a local attempt."""
    return _operate(workbench, lambda listing: listing.inspect(attempt_id), **custody)


def reconcile_cn_listing(workbench, attempt_id, **custody):
    """Link an exact pinned, validated readback to its interrupted reservation."""
    return _operate(workbench, lambda listing: listing.reconcile(attempt_id), **custody)
