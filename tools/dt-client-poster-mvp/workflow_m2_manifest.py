"""Bind the accepted M2-A specification to the current synthetic PH listing.

Reviewed canonical digests authorize exact wording, structure and rights
metadata. Current seller custody, 2.1, 2.3 and local fixture bytes must agree
with that specification before it can be stored or shown.
"""

import json
from pathlib import Path
import re
from struct import unpack
from zlib import crc32

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_draft_route import _json_object
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_fields import _copy_error, _evaluate as _evaluate_fields, evaluate_fields
from workflow_m2_sources import (
    SourceError, SourceStore, _active, _read_regular, _record, _source_pin, _verify_references,
)
from workflow_m2_variants import _matrix, _matrix_offers, _require_floor_seller, evaluate_variants


MANIFEST_SHA256 = "beba069ea4e81f34628ef05ced4932915b898c7f23b43a5aa5a9260b7fc62e60"
CLAIMS_SHA256 = "0a026dd00376b9b289b98231b3de3a31e63d918cad26b6ed6e079eb6178dd3b6"
FIXTURE_REGISTRY = "tools/dt-client-poster-mvp/fixtures/manifest.json"
FIXTURE_REGISTRY_SHA256 = "23714439ca571020f541dcf624561844c6ed327bd6f227d607b09e534d416933"
VISUAL_RIGHTS_REF = "SYN-SELLER-M2-VISUAL-FIXTURE-PH-001"
# Keep these in parity with the render contracts without importing their renderers.
MAIN_SLOTS = ("feature", "advantage", "benefit", "proof", "scene")
DETAIL_MODULES = (
    "fit", "quality", "spec", "use", "value", "support", "delivery", "demand",
    "size_choice", "payment", "local_returns", "dispatch", "certification",
)
WORDS = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")


def _reviewed(document, expected):
    if not isinstance(document, dict):
        raise BindingError("VISUAL_INVALID_DOCUMENT")
    try:
        canonical = digest(json.dumps(
            {key: value for key, value in document.items() if key != "canonical_payload_sha256"},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8"))
    except (ValueError, TypeError, RecursionError) as error:
        raise BindingError("VISUAL_INVALID_DOCUMENT") from error
    if document.get("canonical_payload_sha256") != canonical:
        raise BindingError("VISUAL_DIGEST_MISMATCH")
    if canonical != expected:
        raise BindingError("VISUAL_SPEC_NOT_APPROVED")
    # Only the authenticated envelope has a trusted nested schema.
    return document


def _same(left, right):
    return encode(left) == encode(right)


def _png_dimensions(raw):
    # The licensed registry supplies PNG. Verify its IHDR before reading size.
    if (len(raw) < 33 or raw[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or crc32(raw[12:29]) != int.from_bytes(raw[29:33], "big")):
        raise BindingError("VISUAL_INVALID_SAMPLE_HEADER")
    width, height = unpack(">II", raw[16:24])
    if not (0 < width < 2**31 and 0 < height < 2**31):
        raise BindingError("VISUAL_INVALID_SAMPLE_HEADER")
    return [width, height]


def _verify_assets(project, assets):
    """Verify each declared sample against the authorized local registry."""
    supplied = []
    for asset in assets:
        if asset["asset_mode"] == "supplied_local_static_sample":
            supplied.append(asset)
        elif asset["asset_mode"] != "specification_only" or any(
                asset[key] is not None for key in (
                    "sample_path", "sample_sha256", "sample_pixel_dimensions",
                    "fixture_manifest_path", "fixture_manifest_key")):
            raise BindingError("VISUAL_UNSUPPORTED_PIXEL_CLAIM")
    if not supplied:
        return

    registry_path = project / FIXTURE_REGISTRY
    registry_bytes = _read_regular(registry_path)
    if digest(registry_bytes) != FIXTURE_REGISTRY_SHA256:
        raise BindingError("VISUAL_FIXTURE_RIGHTS_MISMATCH")
    registry = _json_object(registry_bytes)["PH"]
    sample = registry_path.parent / registry["file"]
    sample_path = sample.relative_to(project).as_posix()
    for asset in supplied:
        if (asset["fixture_manifest_path"] != FIXTURE_REGISTRY
                or asset["fixture_manifest_key"] != "PH"
                or asset["fixture_use_evidence_ref"] != VISUAL_RIGHTS_REF
                or asset["sample_path"] != sample_path
                or asset["sample_sha256"] != registry["sha256"]):
            raise BindingError("VISUAL_FIXTURE_RIGHTS_MISMATCH")
    raw = _read_regular(sample)
    pixels = _png_dimensions(raw)
    if any(asset["sample_pixel_dimensions"] != pixels for asset in supplied):
        raise BindingError("VISUAL_SAMPLE_DIMENSIONS_MISMATCH")
    if digest(raw) != registry["sha256"]:
        raise BindingError("VISUAL_SAMPLE_DIGEST_MISMATCH")


def _listing(workbench, screening, decision_id, now, field_edits, price_edits):
    binding = require_active_binding(workbench, screening, decision_id=decision_id, now=now)
    decision_id = binding["decision_id"]
    store = SourceStore(workbench)
    fields = evaluate_fields(workbench, screening, decision_id=decision_id, edits=field_edits, now=now)
    variants = evaluate_variants(
        workbench, screening, decision_id=decision_id, price_edits=price_edits, now=now,
    )
    active = store.active(screening, decision_id=decision_id, now=now)
    if fields["status"] != "VALID":
        raise BindingError("VISUAL_FIELDS_BLOCKED")
    if (variants["status"] != "VALID"
            or any(result["binding_sha256"] != active["binding_sha256"]
                   or result["source_fingerprint_sha256"] != active["fingerprint_sha256"]
                   or result["seller_source"] != active["sources"]["seller"]
                   for result in (fields, variants))
            or variants["floor_source"] != active["sources"]["floor"]):
        raise BindingError("VISUAL_LISTING_DRIFT")
    selected = [row for row in variants["rows"] if row["selected_m1_sku"] is True]
    if len(selected) != 1 or not _same(selected[0]["seller_identity"], binding["seller_identity"]):
        raise BindingError("VISUAL_SKU_MISMATCH")
    return store, binding, active, {field["path"]: field for field in fields["fields"]}, selected[0]


def _replacement_listing(workbench, screening, decision_id, raw, now):
    """Preflight the prospective active graph when stored evidence is expired."""
    store = SourceStore(workbench)
    binding, binding_sha = store._binding(screening, decision_id, now)
    m1_values = store._m1_values(binding)
    records = store._records(binding, binding_sha, m1_values)
    _verify_references(records)
    candidate = _record(raw, binding, m1_values)
    if candidate["kind"] != "visual":
        raise BindingError("VISUAL_INVALID_SOURCE")

    latest = {kind: (kind, revision) for kind, revision in sorted(records)}
    candidate_key = ("visual", candidate["revision"])
    if "visual" not in latest or candidate_key <= latest["visual"]:
        raise SourceError("SOURCE_EXPIRED")
    records[candidate_key] = candidate, digest(raw), raw
    latest["visual"] = candidate_key
    _verify_references(records, active=latest.values(), clock=stamp(now))

    pins = {
        "binding_sha256": binding_sha,
        "sources": {kind: _source_pin(*records[key][:2]) for kind, key in latest.items()},
        "revisions": [_source_pin(*records[key][:2]) for key in sorted(records)],
    }
    active = {**pins, "fingerprint_sha256": digest(encode(pins))}
    sources = active["sources"]
    if "seller" not in sources or "floor" not in sources:
        raise BindingError("VARIANT_MISSING_SOURCE")
    seller = records[latest["seller"]][0]
    floor = records[latest["floor"]][0]

    # The public E/K readers use the stored active graph, which cannot yet
    # include the candidate. Apply their field, matrix and offer checks here
    # to the prospective graph. Intake has no title or price edits.
    draft = workbench.m1_draft.store.reuse(
        binding["loop_product_id"], binding["decision_id"], mode="offline", now=now,
    )
    if digest(encode(draft)) != binding["draft_sha256"]:
        raise BindingError("INVALID_EVIDENCE")
    fields = _evaluate_fields(seller, draft, active, sources["seller"], None)
    if fields["status"] != "VALID":
        raise BindingError("VISUAL_FIELDS_BLOCKED")
    _require_floor_seller(floor, sources["seller"])
    _, rows = _matrix(seller, binding["seller_identity"])
    offers = _matrix_offers(floor, rows, now)
    for row in rows:
        if row["price_cents"] not in offers[row["seller_identity"]["sku_id"]]:
            raise BindingError("VARIANT_MISSING_PRICE_EVIDENCE")
    selected = next(row for row in rows if row["selected_m1_sku"])
    return store, binding, active, {field["path"]: field for field in fields["fields"]}, {
        **selected, "currency": floor["currency"],
    }


def _validate(workbench, screening, raw, listing, now):
    store, binding, active, fields, selected = listing
    decision_id = binding["decision_id"]
    m1_values = store._m1_values(binding)
    visual = _record(raw, binding, m1_values)
    if visual["kind"] != "visual" or set(visual["values"]) != {"manifest", "claims"}:
        raise BindingError("VISUAL_INVALID_SOURCE")
    _active(visual, stamp(now))
    seller_pin = active["sources"]["seller"]
    if visual["references"] != [seller_pin, active["sources"]["floor"]]:
        raise BindingError("VISUAL_SOURCE_PIN_MISMATCH")
    seller = _json_object(store.read_receipt(screening, decision_id, seller_pin, now=now))

    manifest = _reviewed(visual["values"]["manifest"], MANIFEST_SHA256)
    claims = _reviewed(visual["values"]["claims"], CLAIMS_SHA256)
    if claims["manifest_pin"]["manifest_canonical_sha256"] != manifest["canonical_payload_sha256"]:
        raise BindingError("VISUAL_CLAIM_PIN_MISMATCH")
    case = manifest["m1a_matrix_pin"]["case_pin"]
    if (not _same(case["seller_identity"], selected["seller_identity"])
            or case["loop_product_id"] != binding["loop_product_id"]
            or case["identity_mapping"]["mapping_revision"] != binding["mapping_revision"]):
        raise BindingError("VISUAL_SKU_MISMATCH")

    main, detail = manifest["main_images"], manifest["long_detail"]
    slots, modules = main["slots"], detail["modules"]
    cover = main["cover"]
    if (tuple(slot["slot"] for slot in slots) != MAIN_SLOTS
            or tuple(module["module"] for module in modules) != DETAIL_MODULES
            or len(main["delivery_positions"]) != 5
            or main["delivery_positions"][0] != {
                "position": "P01", "role": "cover", "file": "cover.png",
                "occupies_slot_position": "feature",
            }
            or (cover["delivery_position"], cover["file"], cover["declared_view"], cover["background"])
            != ("P01", "cover.png", "front", "#FFFFFF")
            or cover["text_overlay_added"] is not False
            or any(asset["design_dimensions_px"] != [1600, 1600] for asset in (cover, *slots))):
        raise BindingError("VISUAL_LAYOUT_MISMATCH")
    m1_refs = {
        ref for ref, descriptor in manifest["typed_source_references"].items()
        if descriptor["resolution_stage"] == "M1-A"
    }
    if m1_refs != binding["seller_source_sha256"].keys():
        raise BindingError("VISUAL_SOURCE_PIN_MISMATCH")
    title = fields["title"]["proposed"]
    title_terms = (
        seller["values"].get("product_name"), f'{seller["values"].get("compartment_count")} Compartments',
        f'{seller["values"].get("pack_count")} Piece',
    )
    if (title != slots[-1]["copy"]["title"] or tuple(m1_values["title_terms"]) != title_terms
            or _copy_error(title)):
        raise BindingError("VISUAL_TITLE_MISMATCH")

    dimensions = detail["typed_facts"]["dimensions"]
    field_dimensions = fields["dimensions_cm"]
    if (field_dimensions["unit"] != dimensions["unit"]
            or not _same(dimensions["values_cm"], field_dimensions["proposed"])
            or not _same(dimensions["values_cm"], selected["dimensions_cm"])):
        raise BindingError("VISUAL_DIMENSIONS_MISMATCH")
    price = detail["typed_facts"]["price"]
    if price["currency"] != selected["currency"] or price["amount_minor"] != selected["price_cents"]:
        raise BindingError("VISUAL_PRICE_MISMATCH")

    # A's description and inapplicability aliases resolve through seller custody.
    # The only PHP copy is the reviewed projection of the typed K price.
    description = detail["product_description"]
    text = fields["description"]["proposed"]
    if _copy_error(text) or len(WORDS.findall(text)) < 30:
        raise BindingError("VISUAL_DETAIL_COPY_REQUIRED")
    size_choice = modules[DETAIL_MODULES.index("size_choice")]
    size_evidence = size_choice["inapplicability_evidence"]
    expected_evidence = {
        description["source_ref"]: {"field": "description", "unit": "en-PH_text"},
        size_choice["fact_ref"]: size_evidence,
    }
    if (text != description["text"] or not _same(seller["values"].get("visual_source_refs"), expected_evidence)
            or size_evidence["category"] != fields["category_id"]["proposed"]):
        raise BindingError("VISUAL_DETAIL_SOURCE_MISMATCH")

    _verify_assets(Path(workbench.project).absolute(), (cover, *slots, *modules))
    return {
        **manifest["creation_proof"], **manifest["governance_and_rights"],
        "binding_sha256": active["binding_sha256"],
        "source_fingerprint_sha256": active["fingerprint_sha256"],
        "manifest_sha256": MANIFEST_SHA256,
        "claims_sha256": CLAIMS_SHA256,
        "seller_source": seller_pin,
        "floor_source": active["sources"]["floor"],
        "seller_identity": selected["seller_identity"],
        "selected_sku_price": {"currency": selected["currency"], "amount_minor": selected["price_cents"],
                               "source_ref": price["source_ref"]},
        "title": title,
        "product_description": description,
        "delivery_positions": main["delivery_positions"],
        "cover": cover,
        "slots": slots,
        "modules": modules,
        "claims": claims["claims"],
    }


def intake_visual_manifest(workbench, screening, raw, *, origin, decision_id=None, now=None):
    """Validate and publish exact visual bytes from trusted local Python.

    The SourceStore envelope contains values {manifest, claims} and ordered
    references [current seller pin, current floor pin]. Seller custody
    supplies the description and its alias plus the category inapplicability
    rule under visual_source_refs. Return the standard SourceStore receipt.
    Failures raise BindingError before any visual publication.
    """
    with workbench.gate:
        if origin != "trusted_local_python" or type(raw) is not bytes:
            raise SourceError("UNTRUSTED_SOURCE")
        sampled = workbench.m1_clock() if now is None else now
        try:
            try:
                listing = _listing(workbench, screening, decision_id, sampled, None, None)
            except SourceError as error:
                if error.code != "SOURCE_EXPIRED":
                    raise
                listing = _replacement_listing(workbench, screening, decision_id, raw, sampled)
            _validate(workbench, screening, raw, listing, sampled)
            store, binding, _, _, _ = listing
            return store.intake(
                screening, raw, origin=origin, decision_id=binding["decision_id"], now=sampled,
            )
        except OSError as error:
            raise BindingError("VISUAL_INVALID_LOCAL_EVIDENCE") from error


def evaluate_manifest(workbench, screening, *, decision_id=None, field_edits=None, price_edits=None,
                      now=None):
    """Return the ordered MANIFEST_SPEC_ONLY readback and current evidence pins.

    Edits use the M2-E and M2-K contracts. Reject drift with BindingError
    codes. This readback writes no bytes and accepts no generation input.
    """
    with workbench.gate:
        sampled = workbench.m1_clock() if now is None else now
        try:
            listing = _listing(workbench, screening, decision_id, sampled, field_edits, price_edits)
            store, binding, active, _, _ = listing
            pin = active["sources"].get("visual")
            if pin is None:
                raise BindingError("VISUAL_MISSING_SOURCE")
            raw = store.read_receipt(screening, binding["decision_id"], pin, now=sampled)
            return {**_validate(workbench, screening, raw, listing, sampled), "visual_source": pin}
        except OSError as error:
            raise BindingError("VISUAL_INVALID_LOCAL_EVIDENCE") from error
