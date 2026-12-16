"""Offline content planning and observation for the accepted PH and CN lines.

The local caller supplies custody and the Workbench gate. Business requests
contain only scoped references. Content inputs are immutable m3-sources records.
The independent content checkpoint contains each complete local effect and its
byte digest, keyed by reservation. Its load/save contract is an empty dict at
genesis and atomic durable replacement under the gate.
"""

from contextlib import nullcontext
from pathlib import Path

from workflow_lead_weekly import encode
from workflow_m3_cn_listing import _Listing, _copy_fields
from workflow_m3_identity import (
    IdentityError, _FALSE_FLAGS, offline_flags, raw_sha256, semantic_json_bytes,
    semantic_sha256, site_timestamp, validate_active_evidence, validate_attempt_id,
    validate_case_id, validate_expected_revision, validate_key,
    validate_offline_flags, validate_preview_sha256,
)
from workflow_m3_journal import JournalStore, open_journal
from workflow_m3_ph import read_ph
from workflow_m3_sources import _decode, _window, open_sources


_FLAGS = offline_flags(*sorted(_FALSE_FLAGS))
_DOMAIN = "content"
_KEYS = {
    "content_v1": {"package_id", "hook_id"},
    "observe": {"version_id", "observation_id"},
    "content_v2": {"package_id", "hook_id", "factor_id", "change_id"},
}
_REQUEST = {"case_id", "decision_id", "expected_revision", "preview_sha256", "operation", "choice"}
_KINDS = {"content_package", "content_observation", "content_factor", "content_change"}
_CATEGORIES = {"hook", "selling_point", "demonstration", "trust", "cta", "emotion"}
_INVALID = "M3_INVALID_EVIDENCE"
_CORRUPT = "M3_CORRUPT_HISTORY"
_HISTORICAL = "M3_BLOCKED_HISTORICAL"
_INELIGIBLE = "M3_BLOCKED_INELIGIBLE_DECISION"
_PENDING = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
_CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
_STALE = "M3_STALE_PREVIEW"
_RULE = "m3-content-r1"
# Text is rendered exclusively from approved seller values and local templates.
_LOCALE = {
    "TK/PH": ("en-PH", ("Take a look at {fact}.", "See {fact} up close.", "Here is {fact}."),
              {"show": "Show the item", "detail": "Show the sourced detail", "close": "Return to the item"}),
    "CN/Douyin": ("zh-CN", ("来看{fact}。", "近看{fact}。", "这里是{fact}。"),
                   {"show": "展示商品", "detail": "展示有证据的细节", "close": "镜头回到商品"}),
}


class ContentError(IdentityError):
    """Stable, scoped M3 denial with offline declarations."""

    flags = _FLAGS.copy()


def _require(ok, code=_INVALID):
    if not ok:
        raise ContentError(code)


def _fields(value, keys):
    _require(type(value) is dict and value.keys() == keys)


def _reference(check, value):
    try:
        return check(value)
    except IdentityError as error:
        raise ContentError(_INVALID) from error


def _choice(operation, choice):
    _require(type(operation) is str and operation in _KEYS)
    _fields(choice, _KEYS[operation])
    for reference in choice.values():
        _reference(validate_key, reference)


def _integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _creative(source, package_id, selection, facts, site):
    _fields(source, {"duration_ms", "hooks", "shots", "basis", "synthetic_material", "rights"})
    duration = source["duration_ms"]
    _require(_integer(duration, 1000, 120000) and source["basis"] == "planned_fixture"
             and source["synthetic_material"] is True and source["rights"] == "synthetic_planning_only")
    locale, templates, directions = _LOCALE[site]

    def fact(ref):
        validate_key(ref)
        _require(ref in facts, "M3_CONTENT_SELLER_FACT_REQUIRED")
        return facts[ref]

    hooks = {}
    _require(type(source["hooks"]) is list and len(source["hooks"]) == 3)
    for item in source["hooks"]:
        _fields(item, {"hook_id", "fact_ref", "template"})
        hook_id, ref = validate_key(item["hook_id"]), item["fact_ref"]
        _require(hook_id not in hooks and _integer(item["template"], 0, len(templates) - 1))
        hooks[hook_id] = {"text": templates[item["template"]].format(fact=fact(ref)), "fact_ref": ref}
    _require(selection in hooks and len({hook["text"] for hook in hooks.values()}) == 3)
    _require(type(source["shots"]) is list and source["shots"])
    end, seen, shots = 0, set(), []
    for item in source["shots"]:
        _fields(item, {"shot_id", "from_ms", "to_ms", "fact_ref", "direction"})
        ident, ref = validate_key(item["shot_id"]), item["fact_ref"]
        direction = validate_key(item["direction"])
        _require(ident not in seen and _integer(item["from_ms"], end, end)
                 and _integer(item["to_ms"], end + 1, duration) and direction in directions)
        seen.add(ident)
        end = item["to_ms"]
        shots.append({**item, "spoken_line": fact(ref), "caption": fact(ref),
                      "visual_direction": directions[direction]})
    _require(end == duration)
    script = [{key: shot[key] for key in ("shot_id", "spoken_line", "caption", "fact_ref")}
              for shot in shots]
    return {"package_id": package_id, "locale": locale, "duration_ms": duration, "hooks": hooks,
            "selected_hook_id": selection, "script": script, "storyboard": shots,
            "seller_facts": facts, "basis": source["basis"], "synthetic_material": True,
            "rights": source["rights"]}


def _edit(previous, candidate, factor, change, choices):
    _fields(factor, {"version_id", "version_sha256", "shot_id", "from_ms", "to_ms",
                     "observation_id", "evidence_sha256", "category", "signal", "limitation"})
    _fields(change, {"version_id", "version_sha256", "factor_id", "factor_sha256",
                     "shot_id", "field_path", "before", "after", "rationale"})
    # Package IDs identify versions. All other canonical creative fields participate.
    old, new = previous["creative"], candidate
    changed = {key for key in old.keys() | new.keys()
               if key != "package_id" and semantic_json_bytes({"value": old[key]}) != semantic_json_bytes({"value": new[key]})}
    _require(changed == {"selected_hook_id"}, "M3_CONTENT_EDIT_COUNT")
    _require(new["package_id"] != old["package_id"])
    for value in (factor, change):
        _require((value["version_id"], value["version_sha256"]) ==
                 (old["package_id"], previous["sha256"]), "M3_CONTENT_CITATION")
    _require(change["factor_id"] == choices["factor_id"] and change["shot_id"] == factor["shot_id"]
             and change["field_path"] == "selected_hook_id" and change["before"] == old["selected_hook_id"]
             and change["after"] == new["selected_hook_id"]
             and change["rationale"] == "compare_planned_hook_variants", "M3_CONTENT_CITATION")
    shot = next((shot for shot in old["storyboard"] if shot["shot_id"] == factor["shot_id"]), None)
    category = validate_key(factor["category"])
    _require(shot is not None
             and _integer(factor["from_ms"], shot["from_ms"], shot["to_ms"] - 1)
             and _integer(factor["to_ms"], factor["from_ms"] + 1, shot["to_ms"])
             and category in _CATEGORIES and factor["signal"] == "retention_sample"
             and factor["limitation"] == "synthetic_noncausal", "M3_CONTENT_CITATION")


def _observed(source, package):
    _require(type(source) is dict)
    source = {"basis": None, **source}
    _fields(source, {"version_id", "version_sha256", "basis", "sample_id", "points"})
    creative = package["creative"]
    _require((source["version_id"], source["version_sha256"]) ==
             (creative["package_id"], package["sha256"]), "M3_CONTENT_OBSERVATION_VERSION")
    validate_key(source["sample_id"])
    if source["basis"] is not None:
        validate_key(source["basis"])
    _require(type(source["points"]) is list and source["points"])
    offset = -1
    for point in source["points"]:
        _fields(point, {"offset_ms", "retained", "viewers"})
        _require(_integer(point["offset_ms"], offset + 1, creative["duration_ms"] - 1)
                 and _integer(point["viewers"], 1, 2**53 - 1)
                 and _integer(point["retained"], 0, point["viewers"]))
        offset = point["offset_ms"]
    return {**source, "note": "Independent synthetic retention counts"}


def _compare(first, second):
    _require(first["sample_id"] != second["sample_id"], "M3_CONTENT_SAMPLE_REUSED")
    offsets = [row["offset_ms"] for row in first["points"]]
    if (first["basis"] is None or first["basis"] != second["basis"]
            or offsets != [row["offset_ms"] for row in second["points"]]):
        return {"status": "HELD", "reason": "M3_CONTENT_NONCOMPARABLE_SAMPLE"}
    return {"status": "COMPARED", "points": [
        {"offset_ms": a["offset_ms"], "v1_retained": a["retained"], "v1_viewers": a["viewers"],
         "v2_retained": b["retained"], "v2_viewers": b["viewers"]}
        for a, b in zip(first["points"], second["points"])
    ], "basis": first["basis"]}

class _ReadJournal(JournalStore):
    def _preflight(self, now, *, recover=False):
        return super()._preflight(now, recover=False)


class _Content:
    def __init__(self, workbench, root, identity, checkpoint_store, effect_store, source_checkpoint,
                 now, cn, ph):
        self.root = Path(root)
        self.site, self.now = identity["site_profile"], now
        self.stamp = self.time(now)
        self.workbench, self.cn, self.ph = workbench, cn, ph
        self.scope = identity
        self.effect_store = effect_store
        self.listing = None
        _require(checkpoint_store is not None and effect_store is not None
                 and effect_store is not checkpoint_store, "M3_CONTENT_CHECKPOINT_REQUIRED")
        if self.site == "CN/Douyin":
            _require(ph is None and effect_store is not cn["effect_checkpoint_store"])
            self.listing = _Listing(
                workbench, self.root, identity, cn["context"], source_checkpoint, checkpoint_store,
                cn["effect_checkpoint_store"], cn["cutoff"], now,
            )
            self.scope = self.listing.case.scope
            self.decisions = {row["data"]["decision_id"]: row["data"] for row in self.listing.case.decisions}
        else:
            _require(self.site == "TK/PH" and cn is None)
            # The accepted reader validates workspace ownership before mapping access.
            self.ph_view = read_ph(workbench, **ph, workspace_root=self.root, identity=self.scope,
                                   now=now, source_checkpoint=source_checkpoint)
            decisions = workbench.m1.decisions
            chain = decisions._history(decisions._case(self.scope["loop_product_id"]))
            self.decisions = {row["decision_id"]: row | {"decision_sha256": digest}
                              for row, digest in chain}
        self.current = next(reversed(self.decisions), None)
        store = open_sources(self.root, identity=self.scope, checkpoint=source_checkpoint, now=now)
        chain = store._preflight(now)
        self.records = {pins["source_byte_sha256"]: (pins, record) for pins, record in chain.records.values()}
        self.latest = {key: value[0]["source_byte_sha256"] for key, value in chain.revisions.items()}
        # CN choice seals the shared source checkpoint. Subsequent content-only
        # intake can extend that seal without changing the approved screening.
        self.screening_checkpoints = [source_checkpoint]
        records = list(chain.records.values())
        for index in range(len(records) - 1, -1, -1):
            if records[index][0]["source_type"] not in _KINDS:
                break
            self.screening_checkpoints.append(records[index - 1][1]["event_byte_sha256"] if index else None)
        self.journal_args = dict(identity=self.scope, checkpoint=None, gate=nullcontext(), clock=lambda: self.now,
                                 checkpoint_store=checkpoint_store, read_state=None)
        self.history = _ReadJournal(self.root, **self.journal_args)._preflight(self.stamp)
        self.effects = self.effect_store.load()
        _require(type(self.effects) is dict, _CORRUPT)
        self.proofs, self.rows = self.preflight()

    def time(self, value):
        return site_timestamp(value, site_profile=self.site)

    def membership(self, decision_id):
        _require(decision_id in self.decisions, "M3_UNKNOWN_DECISION")
        _require(decision_id == self.current, _HISTORICAL)
        decision = self.decisions[decision_id]
        sourced_stop = self.listing and self.listing.case.inspect()["system_block"]
        _require(not decision["system_block"] and not sourced_stop, _INELIGIBLE)
        if self.listing and "historical_evidence_superseded" in self.listing.case.research["reason_codes"]:
            raise ContentError("M3_CONTENT_RENEWAL_REQUIRED")
        _require(decision["actor_choice"] == "prepare", _INELIGIBLE)
        return decision

    def cn_anchor(self, decision):
        listing, case = self.listing, self.listing.case
        screen = decision["screening"]
        terms = case.history.attempts[case.decisions[-1]["attempt_id"]]["intent"]["choices"]
        graph_matches = any(
            semantic_sha256(case.graph | {"source_checkpoint": checkpoint,
                                         "journal_checkpoint": terms["journal_pin"]})
            == decision["source_graph_sha256"] for checkpoint in self.screening_checkpoints
        )
        reasons = set(case.research["reason_codes"])
        _require(screen == case.screen() and graph_matches and case.rate_pin == terms["rate_source"]
                 and case.rate is False and reasons <= {"journal_unresolved"}, "CN_SCREENING_STALE")
        decision_id = decision["decision_id"]
        attempt = listing.listings.get(decision_id)
        if attempt:
            snapshot = listing.snapshot(attempt["external_pins"]["snapshot"], decision, self.now, active=True)
            receipt = _decode(attempt["receipt_bytes"])
            _require(snapshot["sections"]["2.5"]["status"] == "SIMULATED_DRY_RUN_ACCEPTED",
                     "CN_LISTING_FAILED")
            facts = {"product_name": snapshot["sections"]["2.1"]["title"]}
            listing_sha = raw_sha256(attempt["receipt_bytes"])
            parent = receipt["parent_after"]
        else:
            _require(not any(a["intent"]["decision_id"] == decision_id for a in self.history.attempts.values()
                             if a["intent"]["domain"] == "cn_listing"), "CN_LISTING_UNCERTAIN")
            copies = [digest for (kind, _), digest in self.latest.items() if kind == "cn_copy_approved"
                      and self.records[digest][0]["decision_id"] == screen["decision_id"]]
            _require(len(copies) == 1, "CN_APPROVED_SELLER_FACTS_REQUIRED")
            source, _ = listing._source(copies[0], "cn_copy_approved", screen, self.time(screen["cutoff"]),
                                        self.now, active=True)
            approved = _decode(source["approved_projection"].encode("utf-8"))
            seller, _ = _copy_fields(approved, listing.identity, self.time(screen["cutoff"]), self.stamp)
            facts = {"product_name": seller["title"]}
            listing_sha, parent = None, case.parent
        return {"listing_sha256": listing_sha, "base": parent, "facts": facts,
                "decision_id": decision_id, "source_decision_id": screen["decision_id"],
                "source_parent_id": screen["parent_decision_id"], "rule": screen["rule_version"],
                "cutoff": screen["cutoff"], "draft_sha256": semantic_sha256(decision["draft"])}

    def ph_anchor(self, decision):
        view = self.ph_view
        _require(view["state"] in ("prepared", "accepted_listing"), view["reason"] or _INELIGIBLE)
        listing = view["listing"]
        _require(listing is not None or view["reason"] == "PH_ABSENT_PROOF", view["reason"])
        binding = view["binding"]
        _require(binding["decision_id"] == decision["decision_id"], _HISTORICAL)
        facts = {}
        for ref, digest in sorted(binding["seller_source_sha256"].items()):
            source = self.workbench.m1_draft.load_seller_source(ref)
            _require(source is not None and raw_sha256(encode(source)) == digest, "PH_SELLER_SOURCE_CHANGED")
            if source["origin"] == "seller_catalog":
                for index, title in enumerate(source["values"]["title_terms"]):
                    facts[f"title-{index + 1}"] = title
        _require(facts, "PH_APPROVED_SELLER_FACTS_REQUIRED")
        listing_sha = listing and listing["receipt_raw_sha256"]
        return {"listing_sha256": listing_sha, "facts": facts,
                "base": {"revision": binding["decision_revision"], "decision_sha256": semantic_sha256({
                    "decision": binding["decision_sha256"], "listing": listing_sha,
                })}, "decision_id": decision["decision_id"], "source_decision_id": decision["decision_id"],
                "source_parent_id": decision["parent_decision_id"], "rule": _RULE,
                "cutoff": decision["cutoff"], "draft_sha256": binding["draft_sha256"]}

    def anchor(self, decision):
        return self.cn_anchor(decision) if self.listing else self.ph_anchor(decision)

    def source(self, kind, identifier, anchor, used, *, when, original):
        key = kind, identifier
        slot = f"{kind}-{len(used)}"
        digest = self.latest.get(key) if original is None else original.get(slot)
        _require(digest in self.records, "M3_CONTENT_SOURCE_REQUIRED")
        pins, record = self.records[digest]
        _require((pins["source_type"], pins["source_id"]) == key
                 and (pins["decision_id"], pins["parent_decision_id"], pins["rule_version"]) ==
                 (anchor["source_decision_id"], anchor["source_parent_id"], anchor["rule"]),
                 "M3_CONTENT_SOURCE_LINEAGE")
        _require(self.time(record["recorded_at"]) <= self.time(when)
                 and self.time(pins["received_at"]) <= self.time(pins["cutoff"]), "M3_CONTENT_SOURCE_STALE")
        validate_active_evidence(**_window(pins), now=when)
        value = _decode(record["raw_bytes"])
        validate_offline_flags(value["flags"])
        data = value["data"]
        _require(data.pop("source_ref", None) == identifier)
        _require(data != {"withdrawn": True}, "M3_CONTENT_SOURCE_WITHDRAWN")
        used[slot] = digest
        return data, digest

    def require_fresh_sources(self, rows, *, when):
        for row in rows:
            for kind, identifier, digest in row["source_refs"]:
                _require(self.latest.get((kind, identifier)) == digest, "M3_CONTENT_SOURCE_WITHDRAWN")
                validate_active_evidence(**_window(self.records[digest][0]), now=when)

    def proposal(self, decision_id, operation, choice, anchor, rows, parent, *, when, original=None, journal_head=None):
        _choice(operation, choice)
        used = {}

        def source(kind, identifier):
            return self.source(kind, identifier, anchor, used, when=when, original=original)

        active = [row for row in rows if row["anchor"] == anchor]
        if original is None:
            self.require_fresh_sources(active, when=when)
        versions = [row["package"] for row in active if "package" in row]
        observations = [row for row in active if "observation" in row]
        if operation == "observe":
            _require(len(versions) == len(observations) + 1, "M3_CONTENT_VERSION_REQUIRED")
            version = versions[-1]
            _require(choice["version_id"] == version["creative"]["package_id"],
                     "M3_CONTENT_OBSERVATION_VERSION")
            data, evidence = source("content_observation", choice["observation_id"])
            observation = _observed(data, version)
            comparison = _compare(observations[0]["observation"], observation) if observations else None
            result = {"observation": observation, "observation_id": choice["observation_id"],
                      "evidence_sha256": evidence, "comparison": comparison}
        else:
            first = operation == "content_v1"
            _require(len(versions) == len(observations) == (0 if first else 1),
                     "M3_CONTENT_STAGE_REQUIRED")
            candidate, _ = source("content_package", choice["package_id"])
            creative = _creative(candidate, choice["package_id"], choice["hook_id"], anchor["facts"], self.site)
            citation = None
            if not first:
                factor, factor_hash = source("content_factor", choice["factor_id"])
                change, change_hash = source("content_change", choice["change_id"])
                _edit(versions[0], creative, factor, change, choice)
                observation = observations[0]
                _require(factor["observation_id"] == observation["observation_id"]
                         and factor["evidence_sha256"] == observation["evidence_sha256"]
                         and change["factor_sha256"] == factor_hash
                         and any(factor["from_ms"] <= pt["offset_ms"] < factor["to_ms"]
                                 for pt in observation["observation"]["points"]), "M3_CONTENT_CITATION")
                citation = {"factor": {**factor, "note": observation["observation"]["note"]},
                            "factor_id": choice["factor_id"], "factor_sha256": factor_hash,
                            "change": change, "change_id": choice["change_id"], "change_sha256": change_hash}
            package = {"creative": creative, "citation": citation, "scope_pin": semantic_sha256(self.scope),
                       "draft_sha256": anchor["draft_sha256"], "listing_sha256": anchor["listing_sha256"]}
            package["sha256"] = semantic_sha256(package)
            result = {"package": package}
        refs = [[self.records[digest][0]["source_type"], self.records[digest][0]["source_id"], digest]
                for digest in used.values()]
        data = result | {"anchor": anchor, "source_refs": refs}
        if journal_head is None:
            journal_head = original["journal_head"] if original else self.history.last_digest
        used["journal_head"] = journal_head or semantic_sha256({"journal": "genesis"})
        graph = semantic_sha256({"rule": _RULE, "identity": self.scope, "anchor": anchor,
                                 "prior": active, "sources": used})
        request = {"case_id": self.scope["case_id"], "decision_id": decision_id,
                   "operation": operation, "choice": choice, "expected_revision": parent["revision"]}
        preview = semantic_sha256({"request": request, "graph": graph, "parent": parent})
        request["preview_sha256"] = preview
        intent = {"decision_id": decision_id, "domain": _DOMAIN, "operation": operation,
                  "channel": None, "source_graph_sha256": graph, "parent": parent,
                  "preview_sha256": preview, "choices": choice}
        cutoff = [anchor["cutoff"], *(self.records[digest][0]["cutoff"] for _, _, digest in refs)]
        return request, intent, used, cutoff, data

    def preflight(self):
        proofs, rows = {}, []
        content_attempts = {ident for ident, attempt in self.history.attempts.items()
                            if attempt["intent"]["domain"] == _DOMAIN}
        _require(self.effects.keys() <= content_attempts, _CORRUPT)
        for ident, attempt in self.history.attempts.items():
            if ident not in content_attempts:
                continue
            pin = self.effects.get(ident)
            receipt = attempt["receipt_bytes"]
            if pin is None:
                _require(receipt is None, _CORRUPT)
                continue
            _require(type(pin) is dict and pin.keys() == {"payload", "sha256"}
                     and type(pin["payload"]) is str, _CORRUPT)
            try:
                encoded = pin["payload"].encode("utf-8")
                payload = _decode(encoded)
                canonical = semantic_json_bytes(payload)
                recorded = self.time(payload["effect_recorded_at"])
            except (ValueError, KeyError) as error:
                raise ContentError(_CORRUPT) from error
            _require(raw_sha256(encoded) == pin["sha256"] and canonical == encoded, _CORRUPT)
            _require(recorded <= self.stamp, "CLOCK_ROLLBACK")
            at = attempt["reserved_at"]
            _require(payload["effect_recorded_at"] == at, _CORRUPT)
            intent = attempt["intent"]
            anchor = payload["receipt"]["data"]["anchor"]
            decision = self.decisions.get(intent["decision_id"])
            _require(decision is not None and anchor["decision_id"] == intent["decision_id"]
                     and anchor["listing_sha256"] is not None and decision["actor_choice"] == "prepare"
                     and not decision["system_block"], _CORRUPT)
            prior = self.parent(anchor, rows)
            try:
                _, expected, pins, cutoffs, data = self.proposal(
                    intent["decision_id"], intent["operation"], intent["choices"], anchor,
                    rows, prior, when=at, original=attempt["external_pins"],
                )
            except IdentityError as error:
                raise ContentError(_CORRUPT) from error
            _require(expected == intent and pins == attempt["external_pins"]
                     and cutoffs == attempt["linked_cutoffs"], _CORRUPT)
            reconstructed = self.effect(ident, attempt["key"], intent, pins, data, at)
            _require(encoded == semantic_json_bytes(reconstructed), _CORRUPT)
            proof = reconstructed | {"effect_byte_sha256": pin["sha256"]}
            self.history.validate_proof(proof, attempt, self.stamp)
            _require(attempt["proof_sha256"] in (None, semantic_sha256(proof)), _CORRUPT)
            proofs[ident] = proof
            if receipt is not None:
                expected_receipt = reconstructed["receipt"] | {"scope": self.scope, "attempt_id": ident}
                _require(receipt == semantic_json_bytes(expected_receipt, self_digest_field="receipt_sha256"),
                         _CORRUPT)
                rows.append(data | {"parent_after": reconstructed["receipt"]["parent_after"], "attempt_id": ident})
        return proofs, rows

    def parent(self, anchor, rows):
        return next((row["parent_after"] for row in reversed(rows) if row["anchor"] == anchor), anchor["base"])

    def effect(self, ident, key, intent, pins, data, now):
        after = {"revision": intent["parent"]["revision"] + 1, "decision_sha256": semantic_sha256(data)}
        return {"scope": self.scope, "attempt_id": ident, "key": key, "intent_sha256": semantic_sha256(intent),
                "external_pins": pins, "effect_parent": intent["parent"],
                "effect_decision_sha256": after["decision_sha256"], "effect_recorded_at": now,
                "receipt": {"outcome": "APPLIED", "flags": _FLAGS, "data": data, "parent_after": after}}

    def view(self, result, *, anchor=None, predicted=None):
        receipt_bytes = result.get("receipt_bytes")
        receipt = _decode(receipt_bytes) if receipt_bytes else None
        data = receipt["data"] if receipt else predicted
        status = result["status"]
        if receipt and receipt["outcome"] == "FAILED" and status != "HISTORICAL":
            status = "TERMINAL_FAILURE"
        comparison = data and data.get("comparison")
        if comparison and comparison["status"] == "HELD" and status in ("READY", "SETTLED"):
            status = "PARTIAL"
            result = result | {"block": comparison["reason"]}
        package = data and data.get("package")
        selected = package and package["creative"]["hooks"][package["creative"]["selected_hook_id"]]
        draft_only = anchor is not None and anchor["listing_sha256"] is None
        return {**result, **_FLAGS, "case_id": self.scope["case_id"], "status": status,
                "decision_id": (anchor or (data or {}).get("anchor") or {}).get(
                    "decision_id", result.get("decision_id", self.current)),
                "draft_only": draft_only, "ads_evaluation_eligible": False,
                "reuse_allowed": status in ("READY", "SETTLED") and not draft_only,
                "source_refs": data["source_refs"] if data else [], "data": data,
                "selected_hook_text": selected and selected["text"]}

    def validate(self, decision_id, operation, choice):
        decision = self.membership(decision_id)
        _require(self.history.pending is None, _PENDING)
        anchor = self.anchor(decision)
        parent = self.parent(anchor, self.rows)
        request, _, _, _, data = self.proposal(
            decision_id, operation, choice, anchor, self.rows, parent, when=self.now,
        )
        return self.view({"status": "READY", "request": request, "block": None, "created": False},
                         anchor=anchor, predicted=data)

    def journal(self, parent, pins, cutoffs):
        return open_journal(self.root, **(self.journal_args | {
            "read_state": lambda _intent, _stamp: {
                "parent": parent(), "external_pins": pins, "linked_cutoffs": cutoffs, "block": None,
            },
        }))

    def commit(self, request, key):
        decision_id, operation, choice = (request[field] for field in ("decision_id", "operation", "choice"))
        _require(request["case_id"] == self.scope["case_id"], "m1_conflict")
        decision = self.membership(decision_id)
        saved = self.history.attempts.get(self.history.keys.get(key))
        exact = bool(saved and all((
            saved["intent"]["domain"] == _DOMAIN, saved["intent"]["decision_id"] == decision_id,
            saved["intent"]["operation"] == operation, saved["intent"]["choices"] == choice,
            saved["intent"]["parent"]["revision"] == request["expected_revision"],
            saved["intent"]["preview_sha256"] == request["preview_sha256"],
        )))
        if self.history.pending:
            _require(saved is None or exact, _CONFLICT)
            raise ContentError(_PENDING)
        anchor = self.anchor(decision)
        _require(anchor["listing_sha256"] is not None, "M3_CONTENT_ACCEPTED_LISTING_REQUIRED")
        current = self.parent(anchor, self.rows)
        if exact:
            _require(saved["terminal_sequence"] == self.history.count, _STALE)
            _, intent, pins, cutoffs, _ = self.proposal(
                decision_id, operation, choice, anchor, self.rows[:-1], saved["intent"]["parent"],
                when=self.now, journal_head=saved["external_pins"]["journal_head"],
            )
            _require(intent == saved["intent"] and pins == saved["external_pins"]
                     and cutoffs == saved["linked_cutoffs"], _STALE)
            return self.view(self.journal(lambda: current, pins, cutoffs).commit(key, intent, None),
                             anchor=anchor)

        _require(request["expected_revision"] == current["revision"], _STALE)
        rows = self.rows
        # Verify a duplicate request against the current parent before returning
        # a key conflict. For generation of its graph, use the original inputs.
        duplicates = [a for a in self.history.attempts.values() if a["intent"]["domain"] == _DOMAIN
                      and a["intent"]["decision_id"] == decision_id and a["intent"]["operation"] == operation
                      and a["intent"]["choices"] == choice]
        if duplicates:
            index = next(i for i, row in enumerate(rows) if row["attempt_id"] == duplicates[-1]["attempt_id"])
            rows = rows[:index]
        expected, intent, pins, cutoffs, data = self.proposal(
            decision_id, operation, choice, anchor, rows, current, when=self.now,
        )
        _require(expected == request, _STALE)
        _require(saved is None and not duplicates, _CONFLICT)
        _require(current["revision"] < 2**53 - 1, "M3_CONTENT_REVISION_EXHAUSTED")

        def complete(ident, now):
            nonlocal current
            # Match the journal's serialization of the same reservation clock sample.
            effect = self.effect(ident, key, intent, pins, data, self.time(now).isoformat())
            encoded = semantic_json_bytes(effect)
            checkpoint = self.effects | {ident: {
                "payload": encoded.decode("utf-8"), "sha256": raw_sha256(encoded),
            }}
            expected_bytes = semantic_json_bytes(checkpoint)
            self.effect_store.save(checkpoint)
            _require(semantic_json_bytes(self.effect_store.load()) == expected_bytes, _CORRUPT)
            current = effect["receipt"]["parent_after"]
            return effect["receipt"]

        return self.view(self.journal(lambda: current, pins, cutoffs).commit(key, intent, complete), anchor=anchor)

    def inspect(self, attempt_id, *, reconcile=False):
        if attempt_id is None:
            _require(not reconcile)
            if self.current is None:
                return self.view({"status": "BLOCKED", "block": "M3_CONTENT_PREPARED_REQUIRED"})
            try:
                decision = self.membership(self.current)
                anchor = self.anchor(decision)
            except IdentityError as error:
                return self.view({"status": "BLOCKED", "block": error.code})
            active = [row for row in self.rows if row["anchor"] == anchor]
            revision = self.parent(anchor, active)["revision"]
            try:
                self.require_fresh_sources(active, when=self.now)
            except IdentityError as error:
                return self.view({"status": "BLOCKED", "block": error.code, "revision": revision}, anchor=anchor)
            latest = active[-1] if active else {}
            comparison = latest.get("comparison")
            held = comparison and comparison["status"] == "HELD"
            data = self.proofs[latest["attempt_id"]]["receipt"]["data"] if held else None
            return self.view({"status": "UNCERTAIN" if self.history.pending else "READY",
                              "block": _PENDING if self.history.pending else None,
                              "revision": revision}, anchor=anchor, predicted=data)
        attempt = self.history.attempts.get(attempt_id)
        _require(attempt and attempt["intent"]["domain"] == _DOMAIN, "M3_UNKNOWN_ATTEMPT")
        intent = attempt["intent"]
        receipt = attempt["receipt_bytes"]
        try:
            decision = self.membership(intent["decision_id"])
        except IdentityError as error:
            if reconcile:
                raise
            return self.view({"attempt_id": attempt_id, "decision_id": intent["decision_id"],
                              "status": "HISTORICAL", "receipt_bytes": receipt,
                              "created": False, "block": error.code})
        proof = self.proofs.get(attempt_id)
        try:
            anchor = self.anchor(decision)
            _require(anchor["listing_sha256"] is not None, "M3_CONTENT_ACCEPTED_LISTING_REQUIRED")
            if proof:
                data = proof["receipt"]["data"]
                _require(data["anchor"] == anchor, _HISTORICAL)
                prior = []
                for row in self.rows:
                    if row["attempt_id"] == attempt_id:
                        break
                    if row["anchor"] == anchor:
                        prior.append(row)
                self.require_fresh_sources([*prior, data], when=self.now)
        except IdentityError as error:
            if reconcile:
                raise
            return self.view({"attempt_id": attempt_id, "decision_id": intent["decision_id"],
                              "status": "HISTORICAL", "receipt_bytes": receipt,
                              "created": False, "block": error.code})
        if reconcile and proof and receipt is None:
            _require(self.parent(anchor, self.rows) == intent["parent"], _STALE)
            return self.view(self.journal(
                lambda: intent["parent"], attempt["external_pins"], attempt["linked_cutoffs"],
            ).reconcile(
                attempt_id, lambda _reservation, _stamp: proof,
            ), anchor=anchor)
        return self.view({"attempt_id": attempt_id, "status": "SETTLED" if receipt else "UNCERTAIN",
                          "receipt_bytes": receipt, "block": None if receipt else _PENDING,
                          "created": False}, anchor=anchor)


def _operate(workbench, action, *, workspace_root=None, identity=None, checkpoint_store=None,
             effect_checkpoint_store=None, source_checkpoint=None, now=None, cn=None, ph=None):
    _require(workspace_root is not None, "m1_workspace_required")
    try:
        with workbench.gate:
            stamp = workbench.m1_clock() if now is None else now
            return action(_Content(workbench, workspace_root, identity, checkpoint_store,
                                   effect_checkpoint_store, source_checkpoint, stamp, cn, ph))
    except ContentError:
        raise
    except (IdentityError, ValueError) as error:
        code = getattr(error, "code", _CORRUPT)
        if code.lower().endswith("clock_rollback"):
            code = "CLOCK_ROLLBACK"
        raise ContentError(code) from error
    except (OSError, TypeError, KeyError, AttributeError) as error:
        raise ContentError(_CORRUPT) from error


def validate_content(workbench, operation, choice, *, decision_id, **custody):
    """Validate the source-derived proposal without writing, including draft-only plans."""
    _reference(validate_attempt_id, decision_id)
    _choice(operation, choice)
    return _operate(workbench, lambda case: case.validate(decision_id, operation, choice), **custody)


def commit_content(workbench, request, *, idempotency_key, **custody):
    """Commit the exact preview or replay the latest active receipt."""
    _reference(validate_key, idempotency_key)
    _fields(request, _REQUEST)
    _reference(validate_case_id, request["case_id"])
    _reference(validate_attempt_id, request["decision_id"])
    _reference(validate_expected_revision, request["expected_revision"])
    _reference(validate_preview_sha256, request["preview_sha256"])
    _choice(request["operation"], request["choice"])
    return _operate(workbench, lambda case: case.commit(request, idempotency_key), **custody)


def read_content(workbench, attempt_id=None, **custody):
    """Inspect the current case or an immutable attempt without writing."""
    if attempt_id is not None:
        _reference(validate_attempt_id, attempt_id)
    return _operate(workbench, lambda case: case.inspect(attempt_id), **custody)


def reconcile_content(workbench, attempt_id, **custody):
    """Settle a current reservation only when independently pinned local proof exists."""
    _reference(validate_attempt_id, attempt_id)
    return _operate(workbench, lambda case: case.inspect(attempt_id, reconcile=True), **custody)
