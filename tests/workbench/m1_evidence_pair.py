"""Fixed, synthetic PH predecessors shared by the M1 workbench checks."""

from datetime import datetime, timedelta
from hashlib import sha256

from workflow_competitor_bulletin import TOOL as BULLETIN_TOOL
from workflow_competitor_dossier import TOOL as DOSSIER_TOOL
from workflow_lead_weekly import encode

PH_SCOPE = {"site": "PH", "currency": "PHP", "scope": "synthetic_offline"}
EXACT = ("SYN-observed-shop", "SYN-exact-product", "SYN-exact-sku")
NEAR = ("SYN-comparison-shop", "SYN-comparison-product", "SYN-comparison-sku")
BULLETIN_TASK = "1" * 32
DOSSIER_TASK = "2" * 32
RESEARCH_TASKS = ("3" * 32, "4" * 32)
WINDOW_END = datetime.fromisoformat("2026-12-11T00:00:00+08:00")
CUTOFFS = ("2026-12-11T12:00:00+08:00", "2026-12-12T12:00:00+08:00")
REVIEW_AT = "2026-12-14T12:00:00+08:00"
CAPTURED_AT = "2026-12-11T08:00:00+08:00"


def artifact_pin(task_id, result_bytes, receipt_bytes):
    return {
        "task_id": task_id,
        "result_sha256": sha256(result_bytes).hexdigest(),
        "receipt_sha256": sha256(receipt_bytes).hexdigest(),
    }


def predecessor_pin(result):
    result_bytes = encode(result)
    task_id = result["task_id"]
    receipt = encode({
        "task_id": task_id,
        "result_sha256": sha256(result_bytes).hexdigest(),
        "execution_authorized": False,
    })
    return artifact_pin(task_id, result_bytes, receipt)


def subject(identity, use, spec):
    return {
        "identity": list(identity),
        "detail": {"use": use, "listing_spec": spec, "listing_units": 1, "visual_ref": "SYN-dossier-visual"},
        "critical_conflicts": [],
        "ranking_evidence_gaps": [],
        "short_term_momentum": "UNKNOWN",
    }


def predecessors():
    """Supply the result fields consumed by research bind and compute."""
    start = (WINDOW_END - timedelta(days=7)).isoformat()
    end = WINDOW_END.isoformat()
    bulletin = {
        **PH_SCOPE,
        "task_id": BULLETIN_TASK,
        "tool_id": BULLETIN_TOOL,
        "cadence": "week",
        "cutoff_at": end,
        "coverage": {"current": {"start": start, "end_exclusive": end}},
    }
    dossier = {
        **PH_SCOPE,
        "task_id": DOSSIER_TASK,
        "tool_id": DOSSIER_TOOL,
        "upstream": {BULLETIN_TASK: predecessor_pin(bulletin)},
        "period": {"start": start, "end": end},
        "evaluated_at": CAPTURED_AT,
        "ranking": {"state": "CO_PRIORITY"},
        "subject_keys": [list(EXACT), list(NEAR)],
        "subjects": [
            subject(EXACT, "desk cable storage", "small clip"),
            subject(NEAR, "travel cable storage", "short sleeve"),
        ],
    }
    return bulletin, dossier


def candidate(candidate_id, product_id, sku_id, use, spec, manufacturer_code):
    return {
        "candidate_id": candidate_id,
        "platform": "tiktok",
        "site": "PH",
        "product_id": product_id,
        "sku_id": sku_id,
        "use": use,
        "spec": spec,
        "units": 1,
        "manufacturer_code": manufacturer_code,
        "disposition": "high",
        "source_ref": f"SYN-source-{candidate_id}",
    }


def supplier_row(listing_id, merchant_key, business_ref, candidate_id, spec, manufacturer_code):
    return {
        "listing_id": listing_id,
        "merchant_key": merchant_key,
        "business_ref": business_ref,
        "listing_ref": f"SYN-source-{listing_id}",
        "source_type": "merchant_profile",
        "captured_at": CAPTURED_AT,
        "candidate_id": candidate_id,
        "spec": spec,
        "units": 1,
        "manufacturer_code": manufacturer_code,
        "sku_proof_ref": "SYN-clip-proof" if candidate_id == "clip" else None,
        "quote": {
            "currency": "PHP", "amount_minor": 1200, "unit": "piece", "pieces_per_unit": 1,
            "moq": 20, "moq_unit": "piece", "source_ref": f"SYN-quote-{listing_id}",
        },
        "qualification_ref": None,
        "sample_ref": None,
    }


def settled_week(weeks_before_end, units):
    start = WINDOW_END - timedelta(weeks=weeks_before_end)
    end = (start + timedelta(weeks=1)).isoformat()
    shop, product, sku = EXACT
    return {
        "shop_id": shop, "product_id": product, "sku_id": sku,
        "start": start.isoformat(), "end": end, "observed_at": end,
        "same_basis_settled_units": units, "full_window": True, "promotion": False,
        "source_ref": f"SYN-settled-week-{weeks_before_end}",
    }


def research_input(revision):
    return {
        **PH_SCOPE,
        "research_id": "SYN-m1-ph-research",
        "revision": revision,
        "previous_task_id": RESEARCH_TASKS[0] if revision == 2 else None,
        "reason": "Reopen research at the later supply review cutoff." if revision == 2 else None,
        "evaluated_at": CUTOFFS[revision - 1],
        "dossier_task_id": DOSSIER_TASK,
        "bulletin_task_id": BULLETIN_TASK,
        "candidates": {
            "version": 1, "captured_at": CAPTURED_AT, "valid_until": REVIEW_AT,
            "source_ref": "SYN-ph-candidate-list",
            "rows": [
                candidate("clip", EXACT[1], EXACT[2], "desk cable storage", "small clip", "M1-CLIP"),
                candidate("sleeve", "SYN-alternative-product", "SYN-alternative-sku",
                          "travel cable storage", "long sleeve", "M1-SLEEVE"),
            ],
        },
        "suppliers": [
            supplier_row("exact-listing", "exact-merchant", "SYN-clip-business", "clip", "small clip", "M1-CLIP"),
            supplier_row("duplicate-listing", "duplicate-alias", "SYN-clip-business", "clip", "small clip", "M1-CLIP"),
            supplier_row("near-listing", "near-merchant", "SYN-sleeve-business", "sleeve", "long sleeve", "M1-SLEEVE"),
        ],
        "series": [settled_week(3, 10), settled_week(2, 15), settled_week(1, 21)],
        "owner": "tiktok-competitor-analyst",
        "due_at": REVIEW_AT,
    }


DIMENSION_OBSERVATIONS = {
    "logistics": "The synthetic trial parcel meets the test carrier limit.",
    "creator_demo": "The synthetic clip holds a cable in the desk demonstration.",
    "certification": "The synthetic category checklist records no missing document.",
    "cod_risk": "The synthetic trial records 2 terminal losses in 100 COD orders.",
    "localization": "The synthetic listing copy was reviewed for the PH fixture.",
    "site_fees": "The synthetic PH trial fee inputs were recorded in PHP.",
}
GATE_OBSERVATIONS = {
    "unsupported_claim": "The synthetic claim review found no unsupported claims.",
    "forced_bundle_or_review": "The synthetic offer includes no forced bundle or review.",
    "certification_and_fulfillment": "The synthetic readiness checklist records no exception.",
}


def observation(source, statement, captured_at=CAPTURED_AT):
    return {
        **PH_SCOPE, "identity": list(EXACT), "sku_revision": 1,
        "captured_at": captured_at, "statement": statement, "source_ref": f"SYN-{source}",
    }


def selection_input(revision):
    adverse = revision == 2
    supply_ref = f"supply-review-{revision}"
    supply_observation = (
        "The synthetic exact merchant withdrew its supply commitment for the SKU."
        if adverse else "The synthetic exact merchant confirmed the trial supply commitment for the SKU."
    )
    evidence = {key: observation(key, text) for key, text in DIMENSION_OBSERVATIONS.items()}
    evidence.update({key: observation(key, text) for key, text in GATE_OBSERVATIONS.items()})
    evidence[supply_ref] = observation(supply_ref, supply_observation, CUTOFFS[revision - 1])
    return {
        **PH_SCOPE,
        "screening_id": f"SYN-m1-ph-screen-{revision}",
        "as_of": CUTOFFS[revision - 1],
        "research_task_id": RESEARCH_TASKS[revision - 1],
        "rubric": {
            "source_ref": "SYN-ph-screen-rubric", "score_floor": 24,
            "rate_limit_bps": 500, "rate_comparison": "gte",
        },
        "candidates": [{
            "identity": list(EXACT),
            "sku_revision": 1,
            "dimensions": {
                key: {"rating": 5, "reason": text, "evidence_id": key}
                for key, text in DIMENSION_OBSERVATIONS.items()
            },
            "boolean_gates": {
                **{key: {"hit": False, "evidence_id": key} for key in GATE_OBSERVATIONS},
                "unstable_supply": {"hit": adverse, "evidence_id": supply_ref},
            },
            "rate_gate": {"numerator": 2, "denominator": 100, "evidence_id": "cod_risk"},
            "evidence": evidence,
            "counterevidence": [],
        }],
        "owner": "tiktok-selection",
        "next_review_at": REVIEW_AT,
    }
