"""Pure M2 listing assembly and simulated readback for the local journal.

The request is the dry-run object from M2 section 6. Only trusted Python may
pass a sampled clock or supply a local readback. The journal will hold the
shared gate across validation, reservation and simulation.
"""

import re

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_draft_route import _json_object
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_fields import evaluate_fields
from workflow_m2_manifest import DETAIL_MODULES, MAIN_SLOTS, evaluate_manifest
from workflow_m2_policies import SLOTS, TERM_TYPES, _reference, _terms, evaluate_policies
from workflow_m2_sources import SourceStore
from workflow_m2_variants import evaluate_variants


ACCEPTED = "SIMULATED_DRY_RUN_ACCEPTED"
UNCERTAIN = "SIMULATED_SUBMIT_UNCERTAIN"
TERMINAL = "SIMULATED_DRY_RUN_FAILED_TERMINAL"

OFFLINE = {
    "mode": "offline",
    "simulated_only": True,
    "receipt_kind": "SIMULATED_OFFLINE_DRY_RUN_RECEIPT",
    "listing_publish_allowed": False,
    "execution_authorized": False,
    "provider_called": False,
    "model_called": False,
    "native_review_verified": False,
    "platform_policy_verified": False,
    "provider_api_mapping": None,
    "provider_dom_mapping": None,
}
REQUEST_KEYS = {"screening", "decision_id", "preview_sha256", "edits",
                "policy_selections", "idempotency_key"}
PAYLOAD_KEYS = REQUEST_KEYS - {"screening", "decision_id"} | {
    "binding", "source_pins", "section_sha256", "selected_terms", "fields",
}
ENVELOPE_KEYS = OFFLINE.keys() | {"schema_version", "envelope_id", "payload_sha256",
                                  "recorded_at", "payload"}
SECTIONS = ("2.1", "2.2", "2.3", "2.4")
SOURCE_KINDS = {"seller", "floor", "visual", "policy"}
KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
IDENT = re.compile(r"[a-f0-9]{32}")
SHA = re.compile(r"[a-f0-9]{64}")
FIELD_NAMES = (
    "title", "description", "search_terms", "hashtags", "brand_status", "category_id",
    "required_attributes", "dimensions_cm", "packaged_dimensions_cm", "package_weight_g",
    "policy_facts",
)
VARIANT_UNITS = {
    "seller_identity": None, "axis_values": None, "package_weight_g": "g",
    "dimensions_cm": "cm", "packaged_dimensions_cm": "cm", "currency": None,
    "price_cents": "PHP_centavos", "floor_cents": "PHP_centavos",
    "floor_inclusive": None, "lower_bound_cents": "PHP_centavos", "stock": "units",
}
FLOOR_FIELDS = {"currency", "price_cents", "floor_cents", "floor_inclusive", "lower_bound_cents"}
BINDING_KEYS = {
    "workspace_id", "loop_product_id", "screening", "decision_id", "decision_revision",
    "decision_sha256", "source_task_ids", "result_sha256", "mapping_revision", "dossier_version",
    "draft_task_id", "draft_sha256", "seller_source_sha256", "seller_identity",
    "draft_state", "state", "reuse_allowed",
}
# The reviewed visual copy makes these statements about verification. Synthetic
# selections never establish the corresponding native terms.
POLICY_COPY = {
    "support": ("warranty_policy", "Support terms not provided"),
    "delivery": ("delivery_sla", "Delivery and returns not confirmed"),
    "payment": ("cod_fulfilment", "COD availability not confirmed"),
    "local_returns": ("returns_policy", "Return terms not confirmed\nSupport channel not confirmed"),
    "dispatch": ("delivery_sla", "Delivery timing not confirmed"),
    "certification": ("category_certification", "Certification not confirmed"),
}
FORBIDDEN_KEYS = OFFLINE.keys() | {
    "api_path", "api_url", "dom_selector", "selector", "cookie", "cookies", "token",
    "tokens", "access_token", "authorization",
}


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _shape(value, keys):
    return type(value) is dict and value.keys() == keys


def _hash(value):
    try:
        return digest(encode(value))
    except (TypeError, ValueError, RecursionError) as error:
        raise BindingError("INVALID_SIMULATION_DATA") from error


def _choices(edits, selections):
    if type(edits) is not dict or edits.keys() - {"title_choice_id", "price_edits"}:
        raise BindingError("INVALID_SIMULATION_EDITS")
    if "title_choice_id" in edits and not _matches(KEY, edits["title_choice_id"]):
        raise BindingError("INVALID_SIMULATION_EDITS")
    prices = edits.get("price_edits", {})
    if (type(prices) is not dict or len(prices) > 50
            or any(not _matches(SHA, ref) or type(price) is not int or price <= 0
                   for ref, price in prices.items())):
        raise BindingError("INVALID_SIMULATION_EDITS")
    if type(selections) is not dict or selections.keys() - set(SLOTS):
        raise BindingError("INVALID_SIMULATION_SELECTIONS")
    for selection in selections.values():
        ref = selection["inapplicability_ref"] if _shape(selection, {"inapplicability_ref"}) else selection
        if _reference(ref) is None:
            raise BindingError("INVALID_SIMULATION_SELECTIONS")
    return {**edits, "price_edits": dict(sorted(prices.items()))}


def _active_preview(workbench, screening, decision_id, now):
    binding = require_active_binding(workbench, screening, decision_id=decision_id, now=now)
    active = SourceStore(workbench).active(screening, decision_id=decision_id, now=now)
    pins = {"binding": binding, "source_pins": active}
    return pins, _hash(pins)


def preview_sha256(workbench, screening, decision_id, *, now=None):
    """Return the hash of the active binding and the entire custody graph."""
    if not _matches(IDENT, screening) or not _matches(IDENT, decision_id):
        raise BindingError("INVALID_SIMULATION_REQUEST")
    with workbench.gate:
        sampled = workbench.m1_clock() if now is None else now
        return _active_preview(workbench, screening, decision_id, sampled)[1]


def _selected_terms(policies):
    selected = {}
    for slot in SLOTS:
        row = policies["slots"][slot]
        selection = row["selection"]
        if row["status"] == "INAPPLICABLE":
            selected[slot] = {"selection": selection, "terms": None}
        else:
            choice = next(choice for choice in row["choices"]
                          if all(choice[key] == value for key, value in selection.items()))
            selected[slot] = {"selection": selection, "terms": choice["terms"]}
    return selected


def _recheck_claims(fields, visual, variants, selected_terms):
    title = next(row["proposed"] for row in fields["fields"] if row["path"] == "title")
    picked = next(row for row in variants["rows"] if row["selected_m1_sku"])
    price = picked["price_cents"]
    price_copy = f'PHP {price // 100}.{price % 100:02d}'
    modules = {row["module"]: row for row in visual["modules"]}
    slots = {row["slot"]: row["copy"] for row in visual["slots"]}
    if not title == visual["title"] == slots["scene"]["title"] == modules["fit"]["body"]:
        raise BindingError("SIMULATION_TITLE_CLAIM_DRIFT")
    if (picked["seller_identity"] != visual["seller_identity"]
            or picked["currency"] != visual["selected_sku_price"]["currency"]
            or price != visual["selected_sku_price"]["amount_minor"]
            or price_copy != modules["value"]["body"]):
        raise BindingError("SIMULATION_PRICE_CLAIM_DRIFT")

    for module, (slot, copy) in POLICY_COPY.items():
        row = modules[module]
        term = selected_terms[slot]
        if (row["status"] != "unknown" or row["body"] != copy or row["claim_ids"]
                or (term["terms"] is None) != ("inapplicability_ref" in term["selection"])):
            raise BindingError("SIMULATION_POLICY_CLAIM_DRIFT")
    if modules["demand"]["status"] != "unknown" or modules["demand"]["claim_ids"]:
        raise BindingError("SIMULATION_CLAIM_DRIFT")

    detail = visual["product_description"]
    projections = {
        ("main_image_slot", key): (row["title"], row["subtitle"]) for key, row in slots.items()
    }
    projections.update({
        ("long_detail_module", key): (row["title"], row["body"])
        for key, row in modules.items() if row["claim_ids"]
    })
    projections["long_detail_description", "product_description"] = detail["export_file"], detail["text"]
    for claim in visual["claims"]:
        key = claim["surface"], claim["target_key"]
        if projections.pop(key, None) != (claim["title"], claim["body"]):
            raise BindingError("SIMULATION_CLAIM_DRIFT")
    if projections:
        raise BindingError("SIMULATION_CLAIM_DRIFT")


def _proposal(fields, visual, variants, policies, terms):
    def field(path, source, value, unit=None):
        return {"path": path, "source": source, "unit": unit, "proposed": value}

    rows = [field(f'2.1.{row["path"]}', row["source_ref"], row["proposed"], row["unit"])
            for row in fields["fields"]]
    visual_pin = visual["visual_source"]["sha256"]
    rows.append(field("2.2.cover", visual_pin, _hash(visual["cover"]), "sha256"))
    for section, key in (("slots", "slot"), ("modules", "module")):
        rows.extend(field(f'2.2.{section}.{row[key]}', visual_pin, _hash(row), "sha256")
                    for row in visual[section])
    rows.append(field("2.2.claims", visual_pin, visual["claims_sha256"], "sha256"))
    rows.append(field("2.3.axes", variants["seller_source"]["sha256"], variants["axes"]))
    for row in variants["rows"]:
        for key, unit in VARIANT_UNITS.items():
            pin = "floor_source_sha256" if key in FLOOR_FIELDS else "seller_source_sha256"
            rows.append(field(f'2.3.rows.{row["row_ref"]}.{key}', row[pin], row[key], unit))
    rows.extend(field(f"2.4.{slot}", policies["policy_source"]["sha256"], terms[slot])
                for slot in SLOTS)
    return rows


def build_envelope(workbench, request, *, now=None):
    """Rebuild 2.1–2.4 and seal an envelope, or raise a stable BindingError."""
    if (not _shape(request, REQUEST_KEYS) or not _matches(IDENT, request["screening"])
            or not _matches(IDENT, request["decision_id"]) or not _matches(SHA, request["preview_sha256"])
            or not _matches(KEY, request["idempotency_key"])):
        raise BindingError("INVALID_SIMULATION_REQUEST")
    edits = _choices(request["edits"], request["policy_selections"])
    selections = _json_object(encode(request["policy_selections"]))
    field_edits = {key: value for key, value in edits.items() if key != "price_edits"}

    with workbench.gate:
        sampled = workbench.m1_clock() if now is None else now
        screening, decision_id = request["screening"], request["decision_id"]
        pins, preview = _active_preview(workbench, screening, decision_id, sampled)
        if preview != request["preview_sha256"]:
            raise BindingError("STALE_PREVIEW")
        args = (workbench, screening)
        scope = {"decision_id": decision_id, "now": sampled}
        fields = evaluate_fields(*args, edits=field_edits, **scope)
        if fields["status"] != "VALID":
            raise BindingError("SIMULATION_FIELDS_BLOCKED")
        visual = evaluate_manifest(*args, field_edits=field_edits, price_edits=edits["price_edits"], **scope)
        if visual["manifest_status"] != "MANIFEST_SPEC_ONLY":
            raise BindingError("SIMULATION_VISUAL_BLOCKED")
        visual = {**visual, "status": "VALID"}
        variants = evaluate_variants(*args, price_edits=edits["price_edits"], **scope)
        policies = evaluate_policies(*args, policy_selections=selections, **scope)
        if variants["status"] != "VALID" or policies["status"] != "VALID":
            raise BindingError("SIMULATION_VARIANTS_BLOCKED" if variants["status"] != "VALID"
                               else "SIMULATION_POLICIES_BLOCKED")
        packets = (fields, visual, variants, policies)
        active = pins["source_pins"]
        if any(packet["binding_sha256"] != active["binding_sha256"]
               or packet["source_fingerprint_sha256"] != active["fingerprint_sha256"]
               for packet in packets):
            raise BindingError("SIMULATION_EVIDENCE_DRIFT")
        terms = _selected_terms(policies)
        _recheck_claims(fields, visual, variants, terms)
        payload = {
            **pins, "preview_sha256": preview, "edits": edits, "policy_selections": selections,
            "selected_terms": terms, "idempotency_key": request["idempotency_key"],
            "section_sha256": {key: _hash(packet) for key, packet in zip(SECTIONS, packets)},
            "fields": _proposal(fields, visual, variants, policies, terms),
        }
        payload_sha = _hash(payload)
        recorded_at = stamp(sampled).isoformat()
        envelope = {
            **OFFLINE, "schema_version": "m2-listing-envelope-v1", "payload": payload,
            "envelope_id": _hash([payload_sha, recorded_at])[:32], "payload_sha256": payload_sha,
            "recorded_at": recorded_at,
        }
        validate_envelope(envelope)
        return envelope


def _plain_json(value):
    """Accept finite JSON data with string object keys and no transport controls."""
    if type(value) is dict:
        return all(type(key) is str and key.lower() not in FORBIDDEN_KEYS and _plain_json(item)
                   for key, item in value.items())
    if type(value) is list:
        return all(_plain_json(item) for item in value)
    return value is None or type(value) in (str, bool, int, float)


def _offline_shape(value, keys, version):
    return (_shape(value, keys) and value["schema_version"] == version
            and all(type(value[key]) is type(expected) and value[key] == expected
                    for key, expected in OFFLINE.items()))


def _field_paths(rows):
    if type(rows) is not list or any(
        not _shape(row, {"path", "source", "unit", "proposed"})
        or type(row["path"]) is not str or type(row["source"]) is not str or not row["source"]
        or (row["unit"] is not None and type(row["unit"]) is not str)
        or (row["proposed"] is None and not row["path"].endswith((".dimensions_cm", ".packaged_dimensions_cm")))
        for row in rows
    ):
        return False
    paths = [row["path"] for row in rows]
    prefix = [f"2.1.{key}" for key in FIELD_NAMES] + ["2.2.cover"]
    prefix += [f"2.2.slots.{key}" for key in MAIN_SLOTS]
    prefix += [f"2.2.modules.{key}" for key in DETAIL_MODULES] + ["2.2.claims", "2.3.axes"]
    suffix = [f"2.4.{slot}" for slot in SLOTS]
    variant_paths = paths[len(prefix):-len(suffix)]
    refs = [parts[3] for path in variant_paths if len(parts := path.split(".")) == 5]
    refs = list(dict.fromkeys(refs))
    return (paths[:len(prefix)] == prefix and paths[-len(suffix):] == suffix
            and 1 <= len(refs) <= 50 and all(_matches(SHA, ref) for ref in refs)
            and variant_paths == [f"2.3.rows.{ref}.{key}" for ref in refs for key in VARIANT_UNITS])


def _check_source_pins(active, binding):
    if (not _shape(active, {"binding_sha256", "fingerprint_sha256", "sources", "revisions"})
            or not _shape(active["sources"], SOURCE_KINDS) or type(active["revisions"]) is not list):
        return False
    if any(not _shape(pin, {"kind", "revision", "sha256"}) or type(pin["kind"]) is not str
           or pin["kind"] not in SOURCE_KINDS or type(pin["revision"]) is not int or pin["revision"] < 1
           or not _matches(SHA, pin["sha256"]) for pin in active["revisions"]):
        return False
    latest = {pin["kind"]: pin for pin in active["revisions"]}
    order = [(pin["kind"], pin["revision"]) for pin in active["revisions"]]
    immutable = {key: value for key, value in binding.items() if key not in {"draft_state", "reuse_allowed"}}
    return (order == sorted(set(order)) and latest == active["sources"]
            and _hash(immutable) == active["binding_sha256"]
            and _hash({key: value for key, value in active.items() if key != "fingerprint_sha256"})
            == active["fingerprint_sha256"])


def validate_envelope(envelope):
    """Validate the complete versioned save/reload shape and canonical pins."""
    if not _offline_shape(envelope, ENVELOPE_KEYS, "m2-listing-envelope-v1"):
        raise BindingError("INVALID_SIMULATION_ENVELOPE")
    payload = envelope["payload"]
    try:
        if not _shape(payload, PAYLOAD_KEYS) or not _plain_json(payload):
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
        recorded_at = envelope["recorded_at"]
        if type(recorded_at) is not str or stamp(recorded_at).isoformat() != recorded_at:
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
        binding = payload["binding"]
        if (not _shape(binding, BINDING_KEYS) or not _matches(IDENT, binding["screening"])
                or not _matches(IDENT, binding["decision_id"]) or binding["draft_state"] != "CURRENT"
                or binding["state"] != "LOCAL_SYNTHETIC_DRAFT" or binding["reuse_allowed"] is not True
                or not _check_source_pins(payload["source_pins"], binding)
                or not _matches(KEY, payload["idempotency_key"])
                or payload["preview_sha256"] != _hash({"binding": binding, "source_pins": payload["source_pins"]})
                or not _shape(payload["section_sha256"], set(SECTIONS))
                or not all(_matches(SHA, sha) for sha in payload["section_sha256"].values())
                or not _field_paths(payload["fields"])):
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
        selections = payload["policy_selections"]
        if not _shape(selections, set(SLOTS)) or _choices(payload["edits"], selections) != payload["edits"]:
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
        terms = payload["selected_terms"]
        if not _shape(terms, set(SLOTS)):
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
        for slot, field in zip(SLOTS, payload["fields"][-len(SLOTS):]):
            selected = terms[slot]
            selection = selections[slot]
            if (not _shape(selected, {"selection", "terms"}) or selected["selection"] != selection
                    or encode(selected) != encode(field["proposed"])):
                raise BindingError("INVALID_SIMULATION_ENVELOPE")
            if "inapplicability_ref" in selection:
                if selected["terms"] is not None:
                    raise BindingError("INVALID_SIMULATION_ENVELOPE")
            else:
                _terms(slot, selected["terms"])
                if any(selected["terms"][key] is None for key in TERM_TYPES[slot]):
                    raise BindingError("INVALID_SIMULATION_ENVELOPE")
        payload_sha = _hash(payload)
        if (envelope["payload_sha256"] != payload_sha
                or envelope["envelope_id"] != _hash([payload_sha, recorded_at])[:32]):
            raise BindingError("INVALID_SIMULATION_ENVELOPE")
    except BindingError:
        raise
    except (TypeError, ValueError, RecursionError) as error:
        raise BindingError("INVALID_SIMULATION_ENVELOPE") from error


def _readback(envelope, actual, completion):
    if type(completion) is not str or completion not in ("complete", "uncertain", "terminal"):
        raise BindingError("INVALID_SIMULATION_READBACK")
    proposed = envelope["payload"]["fields"]
    if actual is None:
        actual = {}
    if type(actual) is not dict or actual.keys() - {row["path"] for row in proposed}:
        raise BindingError("INVALID_SIMULATION_READBACK")
    try:
        if not _plain_json(actual):
            raise BindingError("INVALID_SIMULATION_READBACK")
        rows = []
        for row in proposed:
            path = row["path"]
            returned = actual.get(path)
            if path not in actual:
                status, reason = "MISSING", "REQUIRED_READBACK_MISSING"
            elif encode(returned) != encode(row["proposed"]):
                status, reason = "MISMATCH", "DIVERGENT_READBACK"
            else:
                status, reason = "MATCH", None
            rows.append({**row, "returned": returned, "status": status, "reason": reason})
    except (TypeError, ValueError, RecursionError) as error:
        raise BindingError("INVALID_SIMULATION_READBACK") from error
    outcome = TERMINAL
    if completion == "uncertain":
        outcome = UNCERTAIN
    elif completion == "complete" and all(row["status"] == "MATCH" for row in rows):
        outcome = ACCEPTED
    return outcome, rows


def finish_simulation(envelope, actual, *, completion):
    """Compare trusted local readback. Missing keys differ from explicit nulls."""
    validate_envelope(envelope)
    outcome, rows = _readback(envelope, actual, completion)
    receipt = {
        **OFFLINE, "schema_version": "m2-listing-receipt-v1", "envelope": envelope,
        "completion": completion, "outcome": outcome, "fields": rows,
    }
    return {**receipt, "receipt_sha256": _hash(receipt)}


def simulate(envelope):
    """Locally round-trip a listing after the caller reserves the attempt."""
    validate_envelope(envelope)
    actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
    return finish_simulation(envelope, _json_object(encode(actual)), completion="complete")


def validate_receipt(receipt):
    """Recompute the receipt digest, field comparisons and terminal outcome."""
    keys = OFFLINE.keys() | {"schema_version", "envelope", "completion", "outcome",
                             "fields", "receipt_sha256"}
    if not _offline_shape(receipt, keys, "m2-listing-receipt-v1"):
        raise BindingError("INVALID_SIMULATION_RECEIPT")
    if type(receipt["fields"]) is not list:
        raise BindingError("INVALID_SIMULATION_RECEIPT")
    try:
        actual = {row["path"]: row["returned"] for row in receipt["fields"] if row["status"] != "MISSING"}
        expected = finish_simulation(receipt["envelope"], actual, completion=receipt["completion"])
        if encode(receipt) != encode(expected):
            raise BindingError("INVALID_SIMULATION_RECEIPT")
    except (TypeError, ValueError, KeyError, RecursionError) as error:
        raise BindingError("INVALID_SIMULATION_RECEIPT") from error


def _load(raw, validate, error_code):
    if type(raw) is not bytes:
        raise BindingError(error_code)
    try:
        value = _json_object(raw)
        validate(value)
    except (ValueError, RecursionError) as error:
        raise BindingError(error_code) from error
    return value


def load_envelope(raw):
    """Decode and validate a stored envelope from UTF-8 JSON bytes."""
    return _load(raw, validate_envelope, "INVALID_SIMULATION_ENVELOPE")


def load_receipt(raw):
    """Decode and validate a stored receipt from UTF-8 JSON bytes."""
    return _load(raw, validate_receipt, "INVALID_SIMULATION_RECEIPT")
