"""Synthetic PH service terms bound to current M2-K evidence."""

import json
import re

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_sources import SourceError, SourceStore, _active, _record, _source_pin
from workflow_m2_variants import _matrix, _matrix_offers, _require_floor_seller, evaluate_variants


SOURCE_KIND = "synthetic_offline_shop_ops_fixture"
AUTHORITY_ROLE = "tiktok-shop-ops"
SLOTS = ("cod_fulfilment", "returns_policy", "warranty_policy", "delivery_sla",
         "category_certification")
POLICY_FIELDS = {
    "policy_source_kind", "policy_authority_role", "source_sha256", "id", "version",
    "site", "shop", "category", "sku_revisions", "observed_at", "valid_until",
    "execution_authorized", "platform_policy_verified", "regulated", "slots", "exclusions",
}
TERM_TYPES = {
    "cod_fulfilment": {"available": bool},
    "returns_policy": {"window_days": int, "method": str},
    "warranty_policy": {"coverage_days": int},
    "delivery_sla": {"min_days": int, "max_days": int},
    "category_certification": {"certificate_id": str},
}
KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _key(value):
    return isinstance(value, str) and KEY.fullmatch(value) is not None


def _reference(value):
    if (not isinstance(value, dict) or value.keys() != {"id", "version"}
            or not _key(value["id"]) or not _key(value["version"])):
        return None
    return value["id"], value["version"]


def _option_ref(option):
    return _reference({"id": option["id"], "version": option["version"]})


def _coverage(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise BindingError("POLICY_INVALID_SKU_COVERAGE")
    coverage = set()
    for row in value:
        if (not isinstance(row, dict) or row.keys() != {"sku_id", "sku_revision"}
                or not isinstance(row["sku_id"], str) or not row["sku_id"].strip()
                or type(row["sku_revision"]) is not int or row["sku_revision"] < 0):
            raise BindingError("POLICY_INVALID_SKU_COVERAGE")
        coverage.add((row["sku_id"], row["sku_revision"]))
    if len(coverage) != len(value):
        raise BindingError("POLICY_INVALID_SKU_COVERAGE")
    return coverage


def _terms(slot, terms):
    schema = TERM_TYPES[slot]
    if not isinstance(terms, dict) or terms.keys() != schema.keys():
        raise BindingError("POLICY_INVALID_TERMS")
    for field, field_type in schema.items():
        value = terms[field]
        if value is None:
            continue
        if (type(value) is not field_type or (field_type is int and value < 0)
                or (field_type is str and not _key(value))):
            raise BindingError("POLICY_INVALID_TERMS")
    if slot == "delivery_sla":
        start, end = terms["min_days"], terms["max_days"]
        if start is not None and end is not None and start > end:
            raise BindingError("POLICY_INVALID_TERMS")


def _slots(policy, covered):
    options = {}
    references = set()
    for slot in SLOTS:
        rule = policy["slots"][slot]
        if not isinstance(rule, dict) or rule.keys() != {"choices", "inapplicability"}:
            raise BindingError("POLICY_INVALID_SLOTS")
        choices, rule_ref = rule["choices"], rule["inapplicability"]
        if not isinstance(choices, list):
            raise BindingError("POLICY_INVALID_SLOTS")
        if rule_ref is not None:
            if (not isinstance(rule_ref, dict)
                    or rule_ref.keys() != {"id", "version", "reason"}
                    or not isinstance(rule_ref["reason"], str) or not rule_ref["reason"].strip()
                    or choices or (slot == "category_certification" and policy["regulated"])):
                raise BindingError("POLICY_INVALID_INAPPLICABILITY")
            ref = _option_ref(rule_ref)
            if ref is None or ref in references:
                raise BindingError("POLICY_INVALID_INAPPLICABILITY")
            references.add(ref)
        elif slot == "category_certification" and not policy["regulated"]:
            raise BindingError("POLICY_INVALID_INAPPLICABILITY")

        by_ref = {}
        for choice in choices:
            if (not isinstance(choice, dict)
                    or choice.keys() != {"id", "version", "sku_revisions", "terms"}):
                raise BindingError("POLICY_INVALID_CHOICE")
            ref = _option_ref(choice)
            if ref is None or ref in references:
                raise BindingError("POLICY_INVALID_CHOICE")
            references.add(ref)
            coverage = _coverage(choice["sku_revisions"])
            if not coverage <= covered:
                raise BindingError("POLICY_INVALID_SKU_COVERAGE")
            _terms(slot, choice["terms"])
            by_ref[ref] = (choice, coverage)
        options[slot] = by_ref
    return options


def _exclusions(raw, options):
    if not isinstance(raw, list):
        raise BindingError("POLICY_INVALID_EXCLUSIONS")
    pairs = set()
    for pair in raw:
        if not isinstance(pair, list) or len(pair) != 2:
            raise BindingError("POLICY_INVALID_EXCLUSIONS")
        entries = []
        for entry in pair:
            if not isinstance(entry, dict) or entry.keys() != {"slot", "id", "version"}:
                raise BindingError("POLICY_INVALID_EXCLUSIONS")
            slot = entry["slot"]
            ref = _option_ref(entry)
            if not isinstance(slot, str) or slot not in options or ref not in options[slot]:
                raise BindingError("POLICY_INVALID_EXCLUSIONS")
            entries.append((slot, ref))
        if entries[0][0] == entries[1][0]:
            raise BindingError("POLICY_INVALID_EXCLUSIONS")
        key = frozenset(entries)
        if key in pairs:
            raise BindingError("POLICY_INVALID_EXCLUSIONS")
        pairs.add(key)
    return pairs


def _validate_policy(row, binding, category, rows, seller_pin, floor_pin, now):
    if row["kind"] != "policy":
        raise BindingError("POLICY_INVALID_SOURCE")
    _active(row, stamp(now))
    values = row["values"]
    if values.keys() != POLICY_FIELDS:
        raise BindingError("POLICY_INVALID_SOURCE")
    if (values["policy_source_kind"] != SOURCE_KIND
            or values["policy_authority_role"] != AUTHORITY_ROLE
            or values["execution_authorized"] is not False
            or values["platform_policy_verified"] is not False):
        raise BindingError("POLICY_UNTRUSTED_SOURCE")
    if (not _key(values["id"]) or not _key(values["version"])
            or values["observed_at"] != row["observed_at"]
            or values["valid_until"] != row["valid_until"]
            or type(values["regulated"]) is not bool):
        raise BindingError("POLICY_INVALID_SOURCE")
    content = {key: value for key, value in values.items() if key != "source_sha256"}
    if values["source_sha256"] != digest(encode(content)):
        raise BindingError("POLICY_INVALID_DIGEST")
    if (values["site"] != "PH" or values["shop"] != binding["seller_identity"]["seller_shop"]
            or not _key(category) or values["category"] != category):
        raise BindingError("POLICY_FOREIGN_SCOPE")
    if len(row["references"]) != 2 or seller_pin not in row["references"] or floor_pin not in row["references"]:
        raise BindingError("POLICY_VARIANT_SOURCE_MISMATCH")
    covered = {(row["seller_identity"]["sku_id"], row["seller_identity"]["sku_revision"])
               for row in rows}
    if _coverage(values["sku_revisions"]) != covered:
        raise BindingError("POLICY_INVALID_SKU_COVERAGE")
    if not isinstance(values["slots"], dict) or values["slots"].keys() != set(SLOTS):
        raise BindingError("POLICY_INVALID_SLOTS")
    options = _slots(values, covered)
    return values, covered, options, _exclusions(values["exclusions"], options)


def _category(workbench, binding, seller, now):
    draft = workbench.m1_draft.store.reuse(binding["loop_product_id"], binding["decision_id"],
                                           mode="offline", now=now)
    category = seller["values"].get("category_id")
    if digest(encode(draft)) != binding["draft_sha256"] or category != draft["category"]:
        raise BindingError("POLICY_FOREIGN_SCOPE")
    return category


def intake_policy(workbench, screening, raw, *, origin, decision_id=None, now=None):
    """Check original policy bytes before returning the standard SourceStore intake receipt.

    The envelope is SourceStore kind policy. Its values bind the policy payload
    SHA-256 (canonical encode of values except source_sha256). Custody references
    must pin the current K seller and floor. Failures raise BindingError.
    """
    with workbench.gate:
        if origin != "trusted_local_python" or type(raw) is not bytes:
            raise SourceError("UNTRUSTED_SOURCE")
        sampled = workbench.m1_clock() if now is None else now
        store = SourceStore(workbench)
        binding, binding_sha = store._binding(screening, decision_id, sampled)
        m1_values = store._m1_values(binding)
        policy = _record(raw, binding, m1_values)

        # Resolve K independently of old P receipts so an expired policy can
        # be replaced. SourceStore.intake still checks the complete receipt graph.
        records = store._records(binding, binding_sha, m1_values)
        pins = {}
        for kind in ("seller", "floor"):
            key = max((key for key in records if key[0] == kind), default=None)
            if key is None:
                raise BindingError("POLICY_MISSING_VARIANT_SOURCE")
            record, sha, _ = records[key]
            _active(record, stamp(sampled))
            pins[kind] = (record, _source_pin(record, sha))
        seller, seller_pin = pins["seller"]
        floor, floor_pin = pins["floor"]
        _require_floor_seller(floor, seller_pin)
        _, rows = _matrix(seller, binding["seller_identity"])
        offers = _matrix_offers(floor, rows, sampled)
        if any(row["price_cents"] not in offers[row["seller_identity"]["sku_id"]] for row in rows):
            raise BindingError("VARIANT_MISSING_PRICE_EVIDENCE")
        _validate_policy(policy, binding, _category(workbench, binding, seller, sampled),
                         rows, seller_pin, floor_pin, sampled)
        return store.intake(screening, raw, origin=origin, decision_id=binding["decision_id"], now=sampled)


def _choice_status(slot, choice, coverage, covered):
    if coverage != covered:
        return "INCOMPLETE_SKU_COVERAGE"
    if any(value is None for value in choice["terms"].values()):
        return "MISSING_CERTIFICATE" if slot == "category_certification" else "UNKNOWN_TERMS"
    return "ELIGIBLE"


def _slot_outcome(slot, rule, options, covered, selection, supplied):
    marker = rule["inapplicability"]
    choices = [{**choice, "status": _choice_status(slot, choice, coverage, covered)}
               for choice, coverage in options.values()]
    result = {"choices": choices, "inapplicability": marker, "selection": None}
    unknown = "MISSING_CERTIFICATE" if slot == "category_certification" else "UNKNOWN_TERMS"
    if marker is None and not choices:
        return {**result, "status": unknown}, None
    if not supplied:
        if marker is not None or any(choice["status"] == "ELIGIBLE" for choice in choices):
            status = "SELECTION_REQUIRED"
        elif choices and all(choice["status"] == "INCOMPLETE_SKU_COVERAGE" for choice in choices):
            status = "INCOMPLETE_SKU_COVERAGE"
        else:
            status = unknown
        return {**result, "status": status}, None
    if marker is not None:
        if (isinstance(selection, dict) and selection.keys() == {"inapplicability_ref"}
                and _reference(selection["inapplicability_ref"]) == _option_ref(marker)):
            return {**result, "status": "INAPPLICABLE", "selection": selection}, None
        return {**result, "status": "INVALID_INAPPLICABILITY_REFERENCE"}, None

    ref = _reference(selection)
    if ref not in options:
        return {**result, "status": "INELIGIBLE_SELECTION"}, None
    choice, coverage = options[ref]
    status = _choice_status(slot, choice, coverage, covered)
    if status != "ELIGIBLE":
        return {**result, "status": status}, None
    return {**result, "status": "SELECTED", "selection": selection}, ref


def evaluate_policies(workbench, screening, *, decision_id=None, policy_selections=None, now=None):
    """Return read-only slot outcomes with current source and binding pins.

    Omit policy_selections to discover sourced choices. To select terms, send
    one object keyed by slot with {id, version} or a sourced
    {inapplicability_ref: {id, version}}. References identify one slot within
    the active policy. Unknown terms are represented by null
    and a blocking slot status. Invalid evidence or selection shape raises
    BindingError. A complete, compatible explicit selection yields VALID.
    """
    with workbench.gate:
        sampled = workbench.m1_clock() if now is None else now
        if policy_selections is None:
            policy_selections = {}
        if not isinstance(policy_selections, dict) or policy_selections.keys() - set(SLOTS):
            raise BindingError("POLICY_INVALID_SELECTIONS")
        binding = require_active_binding(workbench, screening, decision_id=decision_id, now=sampled)
        decision_id = binding["decision_id"]
        variants = evaluate_variants(workbench, screening, decision_id=decision_id, now=sampled)
        store = SourceStore(workbench)
        active = store.active(screening, decision_id=decision_id, now=sampled)
        policy_pin = active["sources"].get("policy")
        if policy_pin is None:
            return {
                "status": "BLOCKED", "binding_sha256": active["binding_sha256"],
                "source_fingerprint_sha256": active["fingerprint_sha256"],
                "policy_source": None, "policy": None, "execution_authorized": False,
                "platform_policy_verified": False,
                "slots": {slot: {"status": "UNKNOWN_TERMS", "choices": [],
                                 "inapplicability": None, "selection": None} for slot in SLOTS},
            }
        seller_pin, floor_pin = variants["seller_source"], variants["floor_source"]
        seller = json.loads(store.read_receipt(screening, decision_id, seller_pin, now=sampled))
        policy = json.loads(store.read_receipt(screening, decision_id, policy_pin, now=sampled))
        values, covered, options, exclusions = _validate_policy(
            policy, binding, _category(workbench, binding, seller, sampled),
            variants["rows"], seller_pin, floor_pin, sampled,
        )
        outcomes = {}
        selected = set()
        for slot in SLOTS:
            outcomes[slot], ref = _slot_outcome(
                slot, values["slots"][slot], options[slot], covered, policy_selections.get(slot),
                slot in policy_selections,
            )
            if ref is not None:
                selected.add((slot, ref))
        for pair in exclusions:
            if pair <= selected:
                for slot, _ in pair:
                    outcomes[slot].update(status="CONFLICTING_TERMS", selection=None)
        valid = all(row["status"] in ("SELECTED", "INAPPLICABLE") for row in outcomes.values())
        return {
            "status": "VALID" if valid else "BLOCKED",
            "binding_sha256": active["binding_sha256"],
            "source_fingerprint_sha256": active["fingerprint_sha256"],
            "policy_source": policy_pin,
            "policy": {key: values[key] for key in (
                "id", "version", "source_sha256", "site", "shop", "category", "observed_at",
                "valid_until", "policy_source_kind", "policy_authority_role",
            )},
            "execution_authorized": False, "platform_policy_verified": False,
            "slots": outcomes,
        }


def validate_policy_selections(workbench, screening, policy_selections, *, decision_id=None, now=None):
    """Rebuild every slot for submit validation. The result remains read-only."""
    return evaluate_policies(workbench, screening, decision_id=decision_id,
                             policy_selections=policy_selections, now=now)
