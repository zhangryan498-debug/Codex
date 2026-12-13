"""Read and validate the 2.1 product fields for an offline listing preview."""

import json
import math
import re

from visual_market import check_ph_copy
from workflow_lead_weekly import encode
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_sources import SourceStore
from workflow_ph_listing_library import POLICY_FACTS, UNVERIFIED_CLAIMS, _term_key


CHOICE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
HASHTAG = re.compile(r"#[a-zA-Z0-9_]+")
UNKNOWN = {"unknown", "unspecified", "not available", "not provided", "n/a", "null", "none"}
CLAIM_PHRASES = (
    r"clinically[\s_-]*(?:proven|tested|validated)|medical[\s_-]*grade|"
    r"(?:doctor|physician)[\s_-]*(?:recommended|approved)|"
    r"(?:miracle|zero[\s_-]*risk|risk[\s_-]*free)|"
    r"(?:always[\s_-]*works|works[\s_-]*every[\s_-]*time|best[\s_-]*ever|most[\s_-]*effective)|"
    r"100[\s_-]*(?:%|percent)[\s_-]*(?:effective(?:ness)?|efficacy|efficacious|"
    r"guaranteed|safe|risk[\s_-]*free)|"
    r"absolute(?:ly)?[\s_-]+(?:effective(?:ness)?|efficacy|efficacious)|"
    r"(?:medical|permanent|proven)[\s_-]+cures?"
)
UNVERIFIED_FIELD_CLAIMS = re.compile(
    rf"\b(?:{CLAIM_PHRASES})\b|"
    r"\bcures?[\s_-]+for[\s_-]+\w|"
    r"\b(?:cures?|heals?|treats)[\s_-]+(?!and\b|or\b|for\b)\w|"
    rf"#(?:{CLAIM_PHRASES}|(?:cures?|heals?|treats?)_?[a-z]|1[\s_-]*best)|"
    r"\b(?:number|no\.?)[\s_-]*1[\s_-]*best\b",
    re.IGNORECASE,
)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _copy_error(value, *, unknown_reason=None):
    if not _text(value):
        return "INVALID_TEXT"
    if unknown_reason and " ".join(value.split()).casefold() in UNKNOWN:
        return unknown_reason
    try:
        check_ph_copy(value)
    except ValueError:
        return "INVALID_PH_COPY"
    if UNVERIFIED_CLAIMS.search(_term_key(value)) or UNVERIFIED_FIELD_CLAIMS.search(value):
        return "UNVERIFIED_CLAIM"
    return None


def _terms_error(value, *, hashtags=False, unknown_reason=None):
    if not isinstance(value, list) or not value:
        return "INVALID_TERMS"
    for word in value:
        reason = _copy_error(word, unknown_reason=unknown_reason)
        if reason:
            return reason
        if hashtags and not HASHTAG.fullmatch(word):
            return "INVALID_TERMS"
        if not hashtags and word.lstrip().startswith("#"):
            return "INVALID_TERMS"
    return None


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _dimensions_error(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 3:
        return "INVALID_DIMENSIONS"
    if not all(_number(part) and part > 0 for part in value):
        return "INVALID_DIMENSIONS"
    return None


def _attributes_error(value):
    if not isinstance(value, dict):
        return "MISSING_REQUIRED_ATTRIBUTES"
    for name, fact in value.items():
        reason = _copy_error(name)
        if reason:
            return reason
        if _number(fact):
            continue
        reason = _copy_error(fact, unknown_reason="UNKNOWN_REQUIRED_ATTRIBUTE")
        if reason == "INVALID_TEXT":
            return "UNKNOWN_REQUIRED_ATTRIBUTE"
        if reason:
            return reason
    return None


def _title_choices(value):
    if not isinstance(value, dict):
        return {}, "INVALID_TITLE_CHOICES"
    for ident, title in value.items():
        if not CHOICE_ID.fullmatch(ident):
            return {}, "INVALID_TITLE_CHOICES"
        reason = _copy_error(title, unknown_reason="UNKNOWN_TITLE")
        if reason:
            return {}, reason
    return value, None


def _row(path, source_ref, value, reason=None, *, unit=None):
    return {
        "path": path,
        "source_ref": source_ref,
        "unit": unit,
        "proposed": None if reason else value,
        "returned": None,
        "status": "BLOCKED" if reason else "VALID",
        "reason": reason,
    }


def evaluate_fields(workbench, screening, *, decision_id=None, edits=None, now=None):
    """Return the 2.1 status, field rows and seller choices from current evidence.

    Seller title_terms supply the preview title. An optional seller title_choices
    map supplies selectable IDs and their exact copy. The only edit key is
    title_choice_id. Binding, custody and invalid edits raise BindingError with
    a stable code. Invalid fields produce BLOCKED rows with reason codes.
    Returned values are reserved for simulation.
    Pass now only from trusted Python already holding the Workbench gate.
    """
    with workbench.gate:
        try:
            sampled = workbench.m1_clock() if now is None else now
            binding = require_active_binding(workbench, screening, decision_id=decision_id, now=sampled)
            decision_id = binding["decision_id"]
            store = SourceStore(workbench)
            active = store.active(screening, decision_id=decision_id, now=sampled)
            pin = active["sources"].get("seller")
            if pin is None:
                raise BindingError("MISSING_SELLER_SOURCE")
            seller = json.loads(store.read_receipt(screening, decision_id, pin, now=sampled))
            draft = workbench.m1_draft.store.reuse(
                binding["loop_product_id"], decision_id, mode="offline", now=sampled,
            )
            if digest(encode(draft)) != binding["draft_sha256"]:
                raise BindingError("INVALID_EVIDENCE")
        except BindingError:
            raise
        except (OSError, ValueError) as error:
            raise BindingError("INVALID_EVIDENCE") from error

        return _evaluate(seller, draft, active, pin, edits)


def _evaluate(seller, draft, active, pin, edits):
    if edits is None:
        edits = {}
    if not isinstance(edits, dict) or set(edits) - {"title_choice_id"}:
        raise BindingError("INVALID_FIELD_EDITS")

    values = seller["values"]
    source = seller["source_ref"]
    terms = values.get("title_terms")
    title_reason = _terms_error(terms, unknown_reason="UNKNOWN_TITLE")
    title = None
    if title_reason is None:
        title_reason = _copy_error(" ".join(terms), unknown_reason="UNKNOWN_TITLE")
        title = " | ".join(terms)
    choices, choice_reason = _title_choices(values.get("title_choices", {}))
    selected = edits.get("title_choice_id")
    if "title_choice_id" in edits:
        if not isinstance(selected, str) or selected not in choices:
            raise BindingError("INVALID_TITLE_CHOICE")
        title = choices[selected]

    description = values.get("description")
    search = values.get("search_terms")
    hashtags = values.get("hashtags")
    brand = values.get("brand_status")
    category = values.get("category_id")
    attributes = values.get("required_attributes")
    dimensions = values.get("dimensions_cm")
    packaged = values.get("packaged_dimensions_cm")
    grams = values.get("package_weight_g")
    policies = values.get("policy_facts")

    if not _text(category):
        category_reason = "MISSING_CATEGORY_ID"
    elif category != draft["category"]:
        category_reason = "CATEGORY_MISMATCH"
    else:
        category_reason = None
    policy_reason = None
    if policies != dict.fromkeys(POLICY_FACTS) or policies != draft["policy_facts"]:
        policy_reason = "INVALID_POLICY_FACTS"

    fields = [
        _row("title", source, title, title_reason or choice_reason),
        _row("description", source, description, _copy_error(description) if description is not None else None),
        _row("search_terms", source, search, _terms_error(search)),
        _row("hashtags", source, hashtags, _terms_error(hashtags, hashtags=True)),
        _row("brand_status", source, brand, _copy_error(brand, unknown_reason="UNKNOWN_BRAND_STATUS")),
        _row("category_id", source, category, category_reason),
        _row("required_attributes", source, attributes, _attributes_error(attributes)),
        _row("dimensions_cm", source, dimensions, _dimensions_error(dimensions), unit="cm"),
        _row("packaged_dimensions_cm", source, packaged, _dimensions_error(packaged), unit="cm"),
        _row("package_weight_g", source, grams,
             None if type(grams) is int and grams > 0 else "INVALID_PACKAGE_WEIGHT", unit="g"),
        _row("policy_facts", source, policies, policy_reason),
    ]
    return {
        "status": "BLOCKED" if any(row["status"] == "BLOCKED" for row in fields) else "VALID",
        "binding_sha256": active["binding_sha256"],
        "source_fingerprint_sha256": active["fingerprint_sha256"],
        "seller_source": pin,
        "fields": fields,
        "title_choices": choices,
        "title_choice_id": selected,
    }
