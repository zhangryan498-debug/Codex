"""M2-A verifier for PH 2.2 visual manifest, claims fixture, and seeded-fault checks.

Run (from repo root):
    python -B -X utf8 tests/workbench/verify_m2_manifest.py
"""

from __future__ import annotations

import ast
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unicodedata
import zlib

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
TOOL_DIR = REPO_ROOT / "tools" / "dt-client-poster-mvp"
M2_FIXTURES_DIR = WORKBENCH_TESTS_DIR / "fixtures" / "m2"
MANIFEST_PATH = M2_FIXTURES_DIR / "ph-manifest.json"
CLAIMS_PATH = M2_FIXTURES_DIR / "ph-claims.json"
M1A_MATRIX_PATH = WORKBENCH_TESTS_DIR / "m1a_seller_facts_copy_matrix.json"
MAIN_IMAGES_PY = TOOL_DIR / "main_images.py"
LONG_DETAIL_PY = TOOL_DIR / "long_detail.py"

if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import visual_market  # noqa: E402
import workflow_ph_listing_library as ph_listing  # noqa: E402

PLAN_SHA256 = "826EC17EA0C67AD0411C12ECCC561E3EAD581CA937F57F579192F2ED7EA58F55"
REQUIRED_M2A_FIXTURE_FILES = {"ph-manifest.json", "ph-claims.json"}
ALLOWED_M2_FIXTURE_FILES = {
    "ph-manifest.json",
    "ph-claims.json",
    "seller.json",
    "ph-policies.json",
    "ph-preview-faults.json",
}
DESCRIPTION_WORDS_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
EXTERNAL_URL_RE = re.compile(
    r"(?:https?://|ftp://|wss?://|file://|data:[a-z0-9.+-]+/|//[^\s/]+\.[^\s/]+)",
    re.IGNORECASE,
)
FOREIGN_MARKET_RE = re.compile(
    r"(?:"
    r"\b(?:cny|rmb|yuan|renminbi|douyin|doudian|qianchuan|taobao|tmall|pinduoduo|pdd)\b|"
    r"\b(?:indonesia|idr|rupiah|tokopedia|bukalapak|bahasa\s+indonesia|id-id)\b|"
    r"\b(?:thailand|thb|baht|th-th)\b|"
    r"\b(?:vietnam|vnd|dong|vi-vn)\b|"
    r"\b(?:malaysia|myr|ringgit|ms-my)\b|"
    r"\b(?:singapore|sgd|usd|us\s*dollars?|zh-cn)\b|"
    r"[¥￥]"
    r")",
    re.IGNORECASE,
)
UNSUPPORTED_PROMISE_RE = re.compile(
    r"(?:"
    r"\bwarrant(?:y|ies)\b|\bguarantee(?:d|s)?\b|\bmoney[\s-]*back\b|"
    r"\bfree\s+returns?\b|\breturn\s+policy\b|\breturns?\s+accepted\b|"
    r"\bfree\s+replacement\b|\bno[\s-]*reason\s+return\b|\blifetime\s+cover\b|"
    r"\bfda\s*approved\b|\bdti\s*registered\b|\bps\s*mark\b|"
    r"\bicc\s*certif\w*\b|\bbps\s*certif\w*\b|\bce\s*certif\w*\b|"
    r"\biso\s*\d+\s*certif\w*\b|\bhalal\s*certif\w*\b|\bcertif(?:ied|ication)\b|"
    r"\bsame[\s-]*day\s+delivery\b|\bnext[\s-]*day\s+delivery\b|\bfree\s+shipping\b|"
    r"\bcod\s+available\b|\bcash\s+on\s+delivery\b|"
    r"ph-comp-|#\s*1\b|number\s*1\b|best\s*-?\s*seller|top\s*selling|"
    r"beats\s+(?:top\s+)?competitor|competitor\s+match|cheaper\s+than|"
    r"\b\d(?:\.\d)?\s*stars?\b|\b\d[\d,]*\+?\s*sold\b|"
    r"price\s*floor|margin\s*floor"
    r")",
    re.IGNORECASE,
)
FORBIDDEN_MEDIA_AND_FONT_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg",
    ".mp4", ".mov", ".mkv", ".avi", ".mp3", ".wav", ".aac",
    ".psd", ".ai", ".ae", ".ttf", ".otf", ".ttc", ".woff", ".woff2",
}
FORBIDDEN_RUNTIME_IMPORTS = {
    "urllib", "http", "requests", "httpx", "socket", "subprocess",
    "provider_google_flow", "PIL", "cv2", "moviepy", "imageio",
}
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HS_REQUIRED_KEYS = ("HS-01", "HS-02", "HS-06", "HS-08")
AFFIRMATIVE_CREATION_OR_PHOTO_RE = re.compile(
    r"(?:"
    r"one[\s-]*click\s+creation(?:\s+(?:verified|complete|confirmed|done|ready|passed))?|"
    r"generation\s+receipt(?:\s+(?:present|verified|confirmed|attached))?|"
    r"verified\s+(?:front\s+)?photo(?:graph)?|"
    r"actual\s+(?:product\s+)?angles?\s+verified|"
    r"actual\s+front\s+photo(?:graph)?|"
    r"rights\s+cleared|"
    r"upload\s+authorized|"
    r"commercial\s+sign[\s-]*off|"
    r"published\s+listing|live\s+listing\s+verified"
    r")",
    re.IGNORECASE,
)
APPROVED_FIXTURE_MANIFEST_PATH = "tools/dt-client-poster-mvp/fixtures/manifest.json"
APPROVED_FIXTURE_MANIFEST_SCOPE = (
    "Authorized synthetic offline testing only. "
    "Neither image depicts a real product. "
    "Both markets use the same geometric artwork with distinct market and SKU labels."
)
APPROVED_FIXTURE_PH_SHA256 = "958b765afddad30a01ac504c60dfac1b05efb6515ded832f1bc2e21d7410c6fb"
APPROVED_FIXTURE_PH_RECORD_FIELDS = {
    "file": "PH.png",
    "site": "PH",
    "sku": "SIM-PH-POUCH",
    "title": "Blue travel pouch",
    "subtitle": "Keep small essentials together",
    "source": "product-use-flow-item1-20261118-v1/visual-local/PH/synthetic-product.png",
    "sha256": APPROVED_FIXTURE_PH_SHA256,
}
APPROVED_FIXTURE_PH_RECORD_KEYS = set(APPROVED_FIXTURE_PH_RECORD_FIELDS)
APPROVED_LATER_SOURCE_ORIGINS = {
    "product_description_en_ph": "seller_listing_supplement",
    "selected_sku_price_php": "seller_price_supplement",
    "inapplicability_evidence": "seller_category_rule",
    "local_static_visual_sample_rights": "local_static_visual_fixture_manifest",
}
SLOT_REQUIRED_FACT_IDS = {
    "feature": ["SF-01", "SF-03", "SF-02"],
    "advantage": ["SF-03", "SF-01"],
    "benefit": ["SF-01", "SF-02"],
    "proof": ["SF-04"],
    "scene": ["SF-01", "SF-03", "SF-02", "SF-04"],
}
DETAIL_DESC_REQUIRED_FACT_IDS = ["SF-01", "SF-02", "SF-03", "SF-04"]
MODULE_REQUIRED_FACT_IDS = {
    "fit": ["SF-01", "SF-03", "SF-02"],
    "quality": ["SF-03", "SF-02"],
    "spec": ["SF-04"],
    "use": ["SF-03", "SF-02"],
    "value": [],
    "size_choice": [],
}


def _extract_module_constants(py_path: Path, names: tuple[str, ...]) -> dict:
    """Extract literal top-level constants from a module without importing Pillow."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    found = {}
    wanted = set(names)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            if target in wanted:
                found[target] = ast.literal_eval(node.value)
    missing = sorted(wanted - set(found))
    if missing:
        raise RuntimeError(f"Could not extract constants {missing} from {py_path}")
    return found


MAIN_IMAGE_CONSTS = _extract_module_constants(
    MAIN_IMAGES_PY, ("SLOTS", "SIZE", "COVER_FILE", "VIEWS")
)
LONG_DETAIL_CONSTS = _extract_module_constants(
    LONG_DETAIL_PY, ("PH_MODULES", "PH_TYPED_MODULES", "WIDTH", "MOBILE_WIDTH", "DESCRIPTION_FILE")
)

EXPECTED_MAIN_SLOTS = list(MAIN_IMAGE_CONSTS["SLOTS"])
EXPECTED_MAIN_SIZE = int(MAIN_IMAGE_CONSTS["SIZE"])
EXPECTED_COVER_FILE = str(MAIN_IMAGE_CONSTS["COVER_FILE"])
EXPECTED_VIEWS = set(MAIN_IMAGE_CONSTS["VIEWS"])
EXPECTED_PH_MODULES = LONG_DETAIL_CONSTS["PH_MODULES"]
EXPECTED_PH_MODULE_ORDER = list(EXPECTED_PH_MODULES.keys())
EXPECTED_PH_TYPED_MODULES = LONG_DETAIL_CONSTS["PH_TYPED_MODULES"]
EXPECTED_DETAIL_WIDTH = int(LONG_DETAIL_CONSTS["WIDTH"])
EXPECTED_DETAIL_MOBILE_WIDTH = int(LONG_DETAIL_CONSTS["MOBILE_WIDTH"])
EXPECTED_DESCRIPTION_FILE = str(LONG_DETAIL_CONSTS["DESCRIPTION_FILE"])


def canonical_json_bytes(obj: object) -> bytes:
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_payload_digest(doc: dict) -> str:
    payload = {k: v for k, v in doc.items() if k != "canonical_payload_sha256"}
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _strict_pairs_hook(pairs: list[tuple[str, object]]) -> dict:
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def load_strict_json(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw, object_pairs_hook=_strict_pairs_hook)
    if not isinstance(data, dict):
        raise ValueError(f"expected top-level JSON object in {path}")
    return data


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_exact_int(value: object) -> bool:
    return type(value) is int


def _exact_json_equal(a: object, b: object) -> bool:
    """Type-sensitive deep equality for JSON values (rejects True == 1, 1 == 1.0)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return False
        return all(_exact_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        if len(a) != len(b):
            return False
        return all(_exact_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _ordered_unique(items: list[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def _check_typed_source(
    typed_sources: dict,
    sref: object,
    *,
    label: str,
    expected_source_kind: str,
    expected_stage: str,
    expected_resolved_by: str,
    expected_fields_covered: list[str] | None = None,
    expected_field_kind: str | None = None,
    expected_unit: str | None = None,
    expected_applies_to_module: str | None = None,
    expected_rights_scope: str | None = None,
    expected_origin: str | None = None,
    min_words_at_least: int | None = None,
    tag: str = "[SOURCE_DRIFT]",
) -> list[str]:
    errs: list[str] = []
    if not _is_non_empty_str(sref) or sref not in typed_sources:
        return [f"{tag} {label} references unregistered source_ref: {sref!r}"]
    meta = typed_sources[sref]
    if not isinstance(meta, dict):
        return [f"{tag} {label} source metadata for {sref!r} must be an object"]
    if meta.get("owner_identity") != "seller_identity":
        errs.append(f"{tag} {label} source {sref!r} owner_identity must be 'seller_identity'")
    if meta.get("source_kind") != expected_source_kind:
        errs.append(
            f"{tag} {label} source {sref!r} source_kind {meta.get('source_kind')!r} != {expected_source_kind!r}"
        )
    if meta.get("resolution_stage") != expected_stage:
        errs.append(
            f"{tag} {label} source {sref!r} resolution_stage {meta.get('resolution_stage')!r} != {expected_stage!r}"
        )
    if meta.get("resolved_by") != expected_resolved_by:
        errs.append(
            f"{tag} {label} source {sref!r} resolved_by {meta.get('resolved_by')!r} != {expected_resolved_by!r}"
        )
    if expected_field_kind is not None and meta.get("field_kind") != expected_field_kind:
        errs.append(
            f"{tag} {label} source {sref!r} field_kind {meta.get('field_kind')!r} != {expected_field_kind!r}"
        )
    if expected_unit is not None and meta.get("unit") != expected_unit:
        errs.append(
            f"[UNIT_DRIFT] {label} source {sref!r} unit {meta.get('unit')!r} != {expected_unit!r}"
        )
    if expected_fields_covered is not None and not _exact_json_equal(
        meta.get("fields_covered"), expected_fields_covered
    ):
        errs.append(
            f"{tag} {label} source {sref!r} fields_covered {meta.get('fields_covered')!r} != {expected_fields_covered!r}"
        )
    if expected_applies_to_module is not None and meta.get("applies_to_module") != expected_applies_to_module:
        errs.append(
            f"{tag} {label} source {sref!r} applies_to_module {meta.get('applies_to_module')!r} != {expected_applies_to_module!r}"
        )
    if expected_rights_scope is not None and meta.get("rights_scope") != expected_rights_scope:
        errs.append(
            f"{tag} {label} source {sref!r} rights_scope {meta.get('rights_scope')!r} != {expected_rights_scope!r}"
        )
    resolved_expected_origin = expected_origin
    if resolved_expected_origin is None and expected_field_kind in APPROVED_LATER_SOURCE_ORIGINS:
        resolved_expected_origin = APPROVED_LATER_SOURCE_ORIGINS[expected_field_kind]
    if resolved_expected_origin is not None:
        actual_origin = meta.get("origin")
        if not _is_non_empty_str(actual_origin):
            errs.append(
                f"{tag} {label} source {sref!r} missing origin (expected {resolved_expected_origin!r})"
            )
        elif actual_origin != resolved_expected_origin:
            errs.append(
                f"{tag} {label} source {sref!r} origin {actual_origin!r} != {resolved_expected_origin!r}"
            )
    if min_words_at_least is not None:
        mw = meta.get("min_words")
        if not _is_exact_int(mw) or mw < min_words_at_least:
            errs.append(
                f"{tag} {label} source {sref!r} min_words must be int >= {min_words_at_least}, got {mw!r}"
            )
    return errs


def _validate_fixture_manifest_authorization(
    fixture_manifest: dict,
    *,
    manifest_key: str,
    label: str,
    sample_name: str | None = None,
    actual_sha: str | None = None,
) -> list[str]:
    errs: list[str] = []
    if "scope" not in fixture_manifest or not _is_non_empty_str(fixture_manifest.get("scope")):
        errs.append(f"[UNLICENSED_SAMPLE] {label} fixture manifest missing approved authorization scope")
    elif fixture_manifest.get("scope") != APPROVED_FIXTURE_MANIFEST_SCOPE:
        errs.append(
            f"[UNLICENSED_SAMPLE] {label} fixture manifest scope does not match approved synthetic offline authorization: "
            f"{fixture_manifest.get('scope')!r}"
        )
    if manifest_key != "PH":
        errs.append(f"[SWAPPED_SAMPLE] {label} fixture_manifest_key must be 'PH', got {manifest_key!r}")
    m_row = fixture_manifest.get(manifest_key)
    if not isinstance(m_row, dict):
        errs.append(f"[UNLICENSED_SAMPLE] {label} fixture_manifest_key {manifest_key!r} absent from manifest")
        return errs
    if m_row.get("site") != "PH":
        errs.append(f"[SWAPPED_SAMPLE] {label} fixture manifest entry site must be 'PH'")
    if sample_name is not None and m_row.get("file") != sample_name:
        errs.append(
            f"[SWAPPED_SAMPLE] {label} sample filename {sample_name!r} "
            f"!= fixture manifest file {m_row.get('file')!r}"
        )
    if actual_sha is not None and m_row.get("sha256") != actual_sha:
        errs.append(
            f"[SWAPPED_SAMPLE] {label} actual sample SHA-256 {actual_sha} "
            f"!= fixture manifest SHA-256 {m_row.get('sha256')}"
        )
    if actual_sha is not None and actual_sha != APPROVED_FIXTURE_PH_SHA256:
        errs.append(
            f"[UNLICENSED_SAMPLE] {label} actual sample SHA-256 {actual_sha} "
            f"!= approved base SHA-256 {APPROVED_FIXTURE_PH_SHA256}"
        )
    if set(m_row.keys()) != APPROVED_FIXTURE_PH_RECORD_KEYS:
        errs.append(
            f"[UNLICENSED_SAMPLE] {label} fixture manifest PH record keys {sorted(m_row.keys())!r} "
            f"!= approved {sorted(APPROVED_FIXTURE_PH_RECORD_KEYS)!r}"
        )
    for k, expected_val in APPROVED_FIXTURE_PH_RECORD_FIELDS.items():
        if m_row.get(k) != expected_val:
            errs.append(
                f"[UNLICENSED_SAMPLE] {label} fixture manifest PH record field {k!r} "
                f"{m_row.get(k)!r} != approved {expected_val!r}"
            )
    if not isinstance(m_row.get("sha256"), str) or not HEX64_RE.fullmatch(m_row["sha256"]):
        errs.append(f"[UNLICENSED_SAMPLE] {label} fixture manifest PH record sha256 must be 64-hex")
    return errs


def _build_expected_copy_templates(
    m1a_matrix: dict,
    expected_price_formatted: str | None,
) -> dict[tuple[str, str], tuple[str, str]]:
    """Derive exact approved en-PH visible wording templates from pinned M1-A seller facts & permitted_copy."""
    facts = {f["fact_id"]: f for f in m1a_matrix.get("seller_facts", [])}
    permitted = {p["copy_id"]: p["text"] for p in m1a_matrix.get("permitted_copy", []) if isinstance(p, dict)}

    name = str(facts["SF-01"]["value"])
    pack_val = facts["SF-02"]["value"]
    pack_unit = str(facts["SF-02"]["unit"])
    comp_val = facts["SF-03"]["value"]
    comp_unit = str(facts["SF-03"]["unit"])
    dims_val = facts["SF-04"]["value"]
    dim_unit = str(facts["SF-04"]["unit"])

    pc_title_01 = permitted.get("PC-TITLE-01", name)
    pc_title_02 = permitted.get("PC-TITLE-02", f"{comp_val} {comp_unit.capitalize()}")
    pc_title_03 = permitted.get("PC-TITLE-03", f"{pack_val} {pack_unit.capitalize()}")
    pc_composed = permitted.get("PC-TITLE-COMPOSED", f"{pc_title_01} | {pc_title_02} | {pc_title_03}")
    dim_line = " × ".join(map(str, dims_val)) + f" {dim_unit}"
    pc_dim_line = permitted.get("PC-DIM-LINE", dim_line)
    pc_dim_draft = permitted.get("PC-DIM-DRAFT", f"Fixture dimensions: {pc_dim_line}.")

    pack_lower = f"{pack_val} {pack_unit}"
    comp_lower = f"{comp_val} {comp_unit}"

    templates: dict[tuple[str, str], tuple[str, str]] = {
        ("main_image_slot", "feature"): (pc_title_01, f"{pc_title_02} | {pc_title_03}"),
        ("main_image_slot", "advantage"): (pc_title_02, "Separate sections for daily desk items"),
        ("main_image_slot", "benefit"): (pc_title_01, f"{pc_title_03} for tabletop storage"),
        ("main_image_slot", "proof"): (pc_dim_line, pc_dim_draft),
        ("main_image_slot", "scene"): (pc_composed, f"Compact {pc_dim_line} tabletop layout"),
        ("long_detail_description", "product_description"): (
            EXPECTED_DESCRIPTION_FILE,
            (
                f"This {name} is supplied as {pack_lower} with {comp_lower} for sorting everyday desk "
                f"essentials at home or in a study workspace. Overall dimensions measure {pc_dim_line} "
                f"from the seller specification record. Its structured layout helps keep pens, small "
                f"cables, and flat notes separated cleanly on a tabletop."
            ),
        ),
        ("long_detail_module", "fit"): (pc_title_01, pc_composed),
        ("long_detail_module", "quality"): (
            pc_title_02,
            f"{pc_title_03} organizer with {comp_lower} for sorting tabletop items.",
        ),
        ("long_detail_module", "spec"): (EXPECTED_PH_TYPED_MODULES["spec"][1], pc_dim_line),
        ("long_detail_module", "use"): (
            "Desk storage layout",
            f"Sort pens, cables, and small stationery across {comp_lower} in {pack_lower}.",
        ),
        ("long_detail_module", "size_choice"): (
            EXPECTED_PH_MODULES["size_choice"][0],
            "Wearable sizing does not apply",
        ),
        ("inapplicability_statement", "size_choice"): (
            "NON_WEARABLE_DESK_ORGANIZER",
            f"{name} is a non-wearable desk storage item; wearable sizing does not apply.",
        ),
    }
    if expected_price_formatted is not None:
        templates[("long_detail_module", "value")] = (
            EXPECTED_PH_TYPED_MODULES["value"][1],
            expected_price_formatted,
        )
    return templates


def _has_cjk(text: str) -> bool:
    return any("CJK" in unicodedata.name(ch, "") for ch in text)


def _walk_strings(obj: object, prefix: str = "$"):
    if isinstance(obj, str):
        yield prefix, obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from _walk_strings(value, f"{prefix}.{key}")
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            yield from _walk_strings(value, f"{prefix}[{idx}]")


def _resolve_repo_regular_file(rel_path: str, repo_root: Path) -> Path:
    if not _is_non_empty_str(rel_path):
        raise ValueError("PATH_EMPTY: local path must be a non-empty string")
    if EXTERNAL_URL_RE.search(rel_path):
        raise ValueError(f"EXTERNAL_URL: external URL forbidden in local path {rel_path!r}")
    if "\\" in rel_path or rel_path.startswith("/") or re.match(r"^[A-Za-z]:", rel_path):
        raise ValueError(f"PATH_ESCAPE: local path must be relative POSIX path, got {rel_path!r}")
    parts = rel_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"PATH_ESCAPE: path traversal or empty segment in {rel_path!r}")
    root_resolved = repo_root.resolve()
    current = root_resolved
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"SYMLINK_REJECTED: symlink component at {current}")
    if not current.exists():
        raise ValueError(f"SAMPLE_MISSING: local file does not exist: {rel_path}")
    if not current.is_file():
        raise ValueError(f"SAMPLE_NOT_FILE: local path is not a regular file: {rel_path}")
    resolved = current.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"PATH_ESCAPE: resolved path escapes repo root: {rel_path}") from exc
    return resolved


def decode_local_image(path: Path) -> tuple[str, list[int], int]:
    """Read local image bytes, compute SHA-256, and decode actual pixel dimensions (pure stdlib)."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) < 24:
        raise ValueError("IMAGE_DECODE_FAILED: file too small to be a valid image")

    # PNG validation: signature, chunk CRCs, IHDR dimensions, zlib-valid IDAT, and IEND.
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        offset = 8
        width = height = None
        idat_chunks = []
        seen_iend = False
        while offset + 12 <= len(raw):
            length = struct.unpack(">I", raw[offset:offset + 4])[0]
            ctype = raw[offset + 4:offset + 8]
            data_start = offset + 8
            data_end = data_start + length
            crc_end = data_end + 4
            if crc_end > len(raw):
                raise ValueError("IMAGE_DECODE_FAILED: truncated PNG chunk")
            chunk_data = raw[data_start:data_end]
            expected_crc = struct.unpack(">I", raw[data_end:crc_end])[0]
            actual_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
            if actual_crc != expected_crc:
                raise ValueError(f"IMAGE_DECODE_FAILED: PNG CRC mismatch in {ctype!r}")
            if ctype == b"IHDR":
                if length != 13 or width is not None:
                    raise ValueError("IMAGE_DECODE_FAILED: invalid PNG IHDR chunk")
                width, height = struct.unpack(">II", chunk_data[:8])
                if width <= 0 or height <= 0:
                    raise ValueError("IMAGE_DECODE_FAILED: non-positive PNG dimensions")
            elif ctype == b"IDAT":
                idat_chunks.append(chunk_data)
            elif ctype == b"IEND":
                seen_iend = True
                offset = crc_end
                break
            offset = crc_end
        if width is None or height is None or not idat_chunks or not seen_iend:
            raise ValueError("IMAGE_DECODE_FAILED: incomplete PNG structure")
        try:
            zlib.decompress(b"".join(idat_chunks))
        except zlib.error as exc:
            raise ValueError(f"IMAGE_DECODE_FAILED: corrupt PNG IDAT stream: {exc}") from exc
        return digest, [width, height], len(raw)

    # JPEG fallback (SOF0/SOF2 marker decoding)
    if raw[:2] == b"\xff\xd8":
        idx = 2
        while idx + 4 <= len(raw):
            if raw[idx] != 0xFF:
                raise ValueError("IMAGE_DECODE_FAILED: corrupt JPEG marker stream")
            while idx < len(raw) and raw[idx] == 0xFF:
                idx += 1
            if idx >= len(raw):
                break
            marker = raw[idx]
            idx += 1
            if marker in (0xD8, 0xD9):
                continue
            if idx + 2 > len(raw):
                raise ValueError("IMAGE_DECODE_FAILED: truncated JPEG segment")
            seg_len = struct.unpack(">H", raw[idx:idx + 2])[0]
            if seg_len < 2 or idx + seg_len > len(raw):
                raise ValueError("IMAGE_DECODE_FAILED: invalid JPEG segment length")
            if marker in (0xC0, 0xC1, 0xC2) and seg_len >= 7:
                height, width = struct.unpack(">HH", raw[idx + 3:idx + 7])
                if width > 0 and height > 0:
                    return digest, [width, height], len(raw)
            idx += seg_len
        raise ValueError("IMAGE_DECODE_FAILED: JPEG missing SOF dimensions")

    raise ValueError("IMAGE_DECODE_FAILED: unsupported or corrupt image bytes")


def _near_match_literals(m1a_matrix: dict) -> list[str]:
    literals = []
    research = m1a_matrix.get("case_pin", {}).get("research_identity", {})
    if isinstance(research, dict):
        for key in ("observed_shop", "product_id", "sku_id"):
            val = research.get(key)
            if _is_non_empty_str(val):
                literals.append(val.strip())
    near = m1a_matrix.get("near_match_comparison", {})
    ident = near.get("near_match_identity", {})
    if isinstance(ident, dict):
        for key in ("observed_shop", "product_id", "sku_id", "source_ref"):
            val = ident.get(key)
            if _is_non_empty_str(val):
                literals.append(val.strip())
    for fact in near.get("quarantined_facts", []):
        if isinstance(fact, dict):
            for key in ("value", "display_text"):
                val = fact.get(key)
                if _is_non_empty_str(val):
                    literals.append(val.strip())
    return literals


def _check_en_ph_copy(
    text: str,
    label: str,
    m1a_matrix: dict,
    *,
    allow_typed_php: bool = False,
    typed_php_exact: str | None = None,
) -> list[str]:
    errs = []
    if not _is_non_empty_str(text):
        return [f"[COPY_EMPTY] {label} must be a non-empty en-PH string"]
    if EXTERNAL_URL_RE.search(text):
        errs.append(f"[EXTERNAL_URL] {label} contains external URL: {text!r}")
    if _has_cjk(text) or FOREIGN_MARKET_RE.search(text):
        errs.append(f"[MARKET_LEAK] {label} contains Han/CN or foreign-market leak: {text!r}")

    if allow_typed_php:
        if typed_php_exact is None or text != typed_php_exact:
            errs.append(
                f"[TYPED_PHP_MISMATCH] {label} must equal typed PHP value {typed_php_exact!r}, got {text!r}"
            )
    else:
        try:
            visual_market.check_ph_copy(text)
        except ValueError as exc:
            errs.append(f"[INLINE_CURRENCY_OR_COPY] {label} failed visual_market.check_ph_copy: {exc}")

    if UNSUPPORTED_PROMISE_RE.search(text) or ph_listing.UNVERIFIED_CLAIMS.search(ph_listing._term_key(text)):
        errs.append(f"[UNSUPPORTED_PROMISE] {label} contains unsupported promise/claim: {text!r}")

    if AFFIRMATIVE_CREATION_OR_PHOTO_RE.search(text):
        errs.append(
            f"[CREATION_OR_PHOTO_ASSERTION] {label} makes forbidden affirmative creation/verified-photo assertion: {text!r}"
        )

    folded = text.casefold()
    for literal in _near_match_literals(m1a_matrix):
        if literal.casefold() in folded:
            errs.append(f"[COMPETITOR_LEAK] {label} leaks quarantined literal {literal!r}")
    if re.search(r"(?<!\d)28\s*[×x]\s*18\s*[×x]\s*10(?:\s*cm)?\b", text, re.IGNORECASE):
        errs.append(f"[COMPETITOR_LEAK] {label} leaks quarantined near-match dimensions 28x18x10")
    return errs


def _validate_asset_entry(
    entry: dict,
    label: str,
    typed_sources: dict,
    repo_root: Path,
) -> list[str]:
    errs = []
    if entry.get("rights_cleared") is not False:
        errs.append(f"[RIGHTS_FLAG] {label}.rights_cleared must be False")
    if entry.get("source_rights_status") != "SYNTHETIC_FIXTURE_ONLY":
        errs.append(f"[RIGHTS_STATUS] {label}.source_rights_status must be 'SYNTHETIC_FIXTURE_ONLY'")

    ev_ref = entry.get("fixture_use_evidence_ref")
    ev_meta = typed_sources.get(ev_ref) if isinstance(ev_ref, str) else None
    ev_errs = _check_typed_source(
        typed_sources,
        ev_ref,
        label=f"{label}.fixture_use_evidence_ref",
        expected_source_kind="synthetic_offline_fixture_rights_ref",
        expected_stage="M2-I_via_M2-S",
        expected_resolved_by="M2-I",
        expected_field_kind="local_static_visual_sample_rights",
        expected_fields_covered=["local_static_sample_fixture_use"],
        expected_rights_scope="SYNTHETIC_FIXTURE_ONLY",
        tag="[UNLICENSED_SAMPLE]",
    )
    if ev_errs:
        errs.extend(ev_errs)
    if isinstance(ev_meta, dict) and ev_meta.get("local_fixture_manifest") != APPROVED_FIXTURE_MANIFEST_PATH:
        errs.append(
            f"[UNLICENSED_SAMPLE] {label} evidence local_fixture_manifest "
            f"{ev_meta.get('local_fixture_manifest')!r} != approved {APPROVED_FIXTURE_MANIFEST_PATH!r}"
        )

    mode = entry.get("asset_mode")
    if mode == "supplied_local_static_sample":
        sample_path = entry.get("sample_path")
        expected_sha = entry.get("sample_sha256")
        expected_px = entry.get("sample_pixel_dimensions")
        manifest_rel = entry.get("fixture_manifest_path")
        manifest_key = entry.get("fixture_manifest_key")

        if not isinstance(expected_sha, str) or not HEX64_RE.fullmatch(expected_sha):
            errs.append(f"[SAMPLE_HASH_INVALID] {label}.sample_sha256 must be 64-hex")
        if (
            not isinstance(expected_px, list)
            or len(expected_px) != 2
            or not all(_is_exact_int(v) and v > 0 for v in expected_px)
        ):
            errs.append(f"[SAMPLE_PIXELS_INVALID] {label}.sample_pixel_dimensions must be [w, h] positive ints")

        try:
            resolved_sample = _resolve_repo_regular_file(sample_path, repo_root)
            actual_sha, actual_px, _ = decode_local_image(resolved_sample)
        except ValueError as exc:
            errs.append(f"[SAMPLE_CHECK_FAILED] {label}: {exc}")
            return errs

        if actual_sha != expected_sha:
            errs.append(
                f"[SAMPLE_HASH_MISMATCH] {label} actual SHA-256 {actual_sha} != declared {expected_sha}"
            )
        if actual_px != expected_px:
            errs.append(
                f"[SAMPLE_PIXEL_MISMATCH] {label} actual pixels {actual_px} != declared {expected_px}"
            )

        if not _is_non_empty_str(manifest_rel) or not _is_non_empty_str(manifest_key):
            errs.append(f"[UNLICENSED_SAMPLE] {label} missing fixture_manifest_path or fixture_manifest_key")
            return errs
        if isinstance(ev_meta, dict):
            if manifest_rel != ev_meta.get("local_fixture_manifest"):
                errs.append(
                    f"[UNLICENSED_SAMPLE] {label}.fixture_manifest_path {manifest_rel!r} "
                    f"!= evidence local_fixture_manifest {ev_meta.get('local_fixture_manifest')!r}"
                )
            if manifest_key != ev_meta.get("fixture_manifest_key"):
                errs.append(
                    f"[UNLICENSED_SAMPLE] {label}.fixture_manifest_key {manifest_key!r} "
                    f"!= evidence fixture_manifest_key {ev_meta.get('fixture_manifest_key')!r}"
                )
        try:
            resolved_manifest = _resolve_repo_regular_file(manifest_rel, repo_root)
            fixture_manifest = load_strict_json(resolved_manifest)
        except (ValueError, OSError) as exc:
            errs.append(f"[UNLICENSED_SAMPLE] {label} fixture manifest unreadable: {exc}")
            return errs
        if resolved_sample.parent != resolved_manifest.parent:
            errs.append(
                f"[UNLICENSED_SAMPLE] {label} sample parent {resolved_sample.parent} "
                f"!= fixture manifest parent {resolved_manifest.parent}"
            )

        errs.extend(
            _validate_fixture_manifest_authorization(
                fixture_manifest,
                manifest_key=manifest_key,
                label=label,
                sample_name=Path(sample_path).name,
                actual_sha=actual_sha,
            )
        )
    elif mode == "specification_only":
        if entry.get("sample_path") is not None:
            errs.append(f"[UNPROVIDED_ASSET_CLAIM] {label} specification_only must have sample_path=None")
        if entry.get("sample_sha256") is not None:
            errs.append(f"[UNPROVIDED_ASSET_CLAIM] {label} specification_only must have sample_sha256=None")
        if entry.get("sample_pixel_dimensions") is not None:
            errs.append(
                f"[UNPROVIDED_ASSET_CLAIM] {label} specification_only must have sample_pixel_dimensions=None"
            )
        if entry.get("fixture_manifest_path") is not None:
            errs.append(
                f"[UNPROVIDED_ASSET_CLAIM] {label} specification_only must have fixture_manifest_path=None"
            )
        if entry.get("fixture_manifest_key") is not None:
            errs.append(
                f"[UNPROVIDED_ASSET_CLAIM] {label} specification_only must have fixture_manifest_key=None"
            )
    else:
        errs.append(f"[ASSET_MODE_INVALID] {label}.asset_mode unrecognized: {mode!r}")

    return errs


def validate_m2_bundle(
    manifest: dict,
    claims: dict,
    *,
    repo_root: Path = REPO_ROOT,
    m1a_matrix: dict | None = None,
    m1a_sha256: str | None = None,
) -> list[str]:
    """Validate M2-A manifest + claims bundle end to end. Empty list == PASS."""
    errors: list[str] = []

    if m1a_matrix is None:
        m1a_path = repo_root / "tests" / "workbench" / "m1a_seller_facts_copy_matrix.json"
        m1a_matrix = load_strict_json(m1a_path)
    if m1a_sha256 is None:
        m1a_path = repo_root / "tests" / "workbench" / "m1a_seller_facts_copy_matrix.json"
        m1a_sha256 = file_sha256(m1a_path)

    # 0. External URL sweep across ALL string fields of both documents.
    for doc_name, doc in (("manifest", manifest), ("claims", claims)):
        for path_str, val in _walk_strings(doc, doc_name):
            if EXTERNAL_URL_RE.search(val):
                errors.append(f"[EXTERNAL_URL] {path_str} contains external URL: {val!r}")

    # 1. Canonical digests
    actual_manifest_digest = canonical_payload_digest(manifest)
    if manifest.get("canonical_payload_sha256") != actual_manifest_digest:
        errors.append(
            f"[DIGEST_MISMATCH] manifest canonical_payload_sha256 {manifest.get('canonical_payload_sha256')!r} "
            f"!= computed {actual_manifest_digest!r}"
        )
    actual_claims_digest = canonical_payload_digest(claims)
    if claims.get("canonical_payload_sha256") != actual_claims_digest:
        errors.append(
            f"[DIGEST_MISMATCH] claims canonical_payload_sha256 {claims.get('canonical_payload_sha256')!r} "
            f"!= computed {actual_claims_digest!r}"
        )
    manifest_pin = claims.get("manifest_pin", {})
    if not isinstance(manifest_pin, dict) or manifest_pin.get("manifest_canonical_sha256") != actual_manifest_digest:
        errors.append(
            "[DIGEST_MISMATCH] claims.manifest_pin.manifest_canonical_sha256 does not match manifest canonical digest"
        )

    # 2. Schema, owner, delegation, market scope
    if manifest.get("schema_version") != "m2a-ph-visual-manifest-v1":
        errors.append("[SCHEMA] manifest.schema_version must be 'm2a-ph-visual-manifest-v1'")
    if claims.get("schema_version") != "m2a-ph-claims-fixture-v1":
        errors.append("[SCHEMA] claims.schema_version must be 'm2a-ph-claims-fixture-v1'")
    for doc_name, doc in (("manifest", manifest), ("claims", claims)):
        if doc.get("slice_id") != "M2-A":
            errors.append(f"[SCHEMA] {doc_name}.slice_id must be 'M2-A'")
        if doc.get("plan_sha256") != PLAN_SHA256:
            errors.append(f"[PLAN_PIN] {doc_name}.plan_sha256 mismatch")
        if doc.get("owner") != "Art Director":
            errors.append(f"[OWNER] {doc_name}.owner must be 'Art Director'")
        deleg = doc.get("delegation", {})
        if not isinstance(deleg, dict) or deleg.get("direct_owner_only") is not True or deleg.get("assistants_assigned") != []:
            errors.append(f"[DELEGATION] {doc_name} must be direct Art Director ownership with zero assistants")
        if (doc.get("site"), doc.get("locale"), doc.get("currency"), doc.get("scope")) != (
            "PH", "en-PH", "PHP", "synthetic_offline"
        ):
            errors.append(f"[SCOPE] {doc_name} must pin PH / en-PH / PHP / synthetic_offline")

    # 3. M1-A identity & matrix pin (type-sensitive canonical equality: rejects True == 1)
    expected_case = m1a_matrix["case_pin"]
    expected_seller = expected_case["seller_identity"]
    expected_mapping = expected_case["identity_mapping"]

    m_pin = manifest.get("m1a_matrix_pin", {})
    if not isinstance(m_pin, dict):
        errors.append("[M1A_PIN] manifest.m1a_matrix_pin must be an object")
        m_pin = {}
    if not _exact_json_equal(m_pin.get("sha256"), m1a_sha256):
        errors.append(f"[M1A_PIN] manifest m1a_matrix_pin.sha256 {m_pin.get('sha256')!r} != {m1a_sha256!r}")
    m_case = m_pin.get("case_pin", {}) if isinstance(m_pin.get("case_pin"), dict) else {}
    if not _exact_json_equal(m_case.get("loop_product_id"), expected_case["loop_product_id"]):
        errors.append("[STALE_SKU] manifest loop_product_id drifted from M1-A")
    if not _exact_json_equal(m_case.get("category"), expected_case["category"]):
        errors.append("[M1A_PIN] manifest category drifted from M1-A")
    if not _exact_json_equal(m_case.get("template_id"), expected_case["template_id"]):
        errors.append("[M1A_PIN] manifest template_id drifted from M1-A")
    if not _exact_json_equal(m_case.get("as_of"), expected_case["as_of"]):
        errors.append(
            f"[M1A_PIN] manifest case_pin.as_of {m_case.get('as_of')!r} != pinned M1-A {expected_case['as_of']!r}"
        )
    m_seller = m_case.get("seller_identity")
    if not _exact_json_equal(m_seller, expected_seller):
        errors.append(f"[STALE_SKU] manifest seller_identity {m_seller!r} != pinned M1-A {expected_seller!r}")
    m_mapping = m_case.get("identity_mapping")
    if not _exact_json_equal(m_mapping, expected_mapping):
        errors.append(f"[M1A_PIN] manifest identity_mapping {m_mapping!r} drifted from M1-A {expected_mapping!r}")

    c_pin = claims.get("m1a_matrix_pin", {})
    if not isinstance(c_pin, dict):
        errors.append("[M1A_PIN] claims.m1a_matrix_pin must be an object")
        c_pin = {}
    if not _exact_json_equal(c_pin.get("sha256"), m1a_sha256):
        errors.append("[M1A_PIN] claims m1a_matrix_pin.sha256 mismatch")
    if not _exact_json_equal(c_pin.get("loop_product_id"), expected_case["loop_product_id"]):
        errors.append("[STALE_SKU] claims loop_product_id drifted from M1-A")
    if not _exact_json_equal(c_pin.get("seller_identity"), expected_seller):
        errors.append(f"[STALE_SKU] claims seller_identity {c_pin.get('seller_identity')!r} drifted from M1-A")

    # 4. Typed source references & units
    raw_units = manifest.get("allowed_units")
    required_units = {"cm", "piece", "compartments", "en-PH_label", "en-PH_text", "PHP", "inapplicability_rule"}
    if not isinstance(raw_units, list) or not all(isinstance(u, str) for u in raw_units):
        errors.append("[UNIT_DRIFT] manifest.allowed_units must be a list of strings")
        allowed_units: set[str] = set()
    else:
        allowed_units = set(raw_units)
        if len(raw_units) != len(allowed_units):
            errors.append(f"[UNIT_DRIFT] manifest.allowed_units contains duplicate entries: {raw_units!r}")
        if allowed_units != required_units:
            missing_units = sorted(required_units - allowed_units)
            extra_units = sorted(allowed_units - required_units)
            errors.append(
                f"[UNIT_DRIFT] manifest.allowed_units must equal required_units "
                f"(missing={missing_units}, extra={extra_units})"
            )

    typed_sources = manifest.get("typed_source_references", {})
    if not isinstance(typed_sources, dict) or not typed_sources:
        errors.append("[SOURCE_DRIFT] manifest.typed_source_references must be a non-empty object")
        typed_sources = {}
    valid_source_kinds = {
        "synthetic_offline_fixture",
        "synthetic_offline_seller_source_ref",
        "synthetic_offline_fixture_rights_ref",
    }
    valid_stages = {"M1-A", "M2-I_via_M2-S"}
    for sref, meta in typed_sources.items():
        if not isinstance(sref, str) or not sref.startswith("SYN-SELLER-"):
            errors.append(f"[SOURCE_DRIFT] source_ref must start with 'SYN-SELLER-': {sref!r}")
        if not isinstance(meta, dict) or meta.get("owner_identity") != "seller_identity":
            errors.append(f"[SOURCE_DRIFT] source {sref!r} must belong to seller_identity")
            continue
        source_kind = meta.get("source_kind")
        if not _is_non_empty_str(source_kind) or source_kind not in valid_source_kinds:
            errors.append(f"[SOURCE_DRIFT] source {sref!r} has invalid source_kind: {source_kind!r}")
        resolution_stage = meta.get("resolution_stage")
        if not _is_non_empty_str(resolution_stage) or resolution_stage not in valid_stages:
            errors.append(f"[SOURCE_DRIFT] source {sref!r} has invalid resolution_stage: {resolution_stage!r}")
        fc = meta.get("fields_covered")
        if not isinstance(fc, list) or not fc or not all(_is_non_empty_str(x) for x in fc):
            errors.append(f"[SOURCE_DRIFT] source {sref!r} must declare non-empty fields_covered list")
        if resolution_stage == "M2-I_via_M2-S":
            fkind = meta.get("field_kind")
            expected_origin = APPROVED_LATER_SOURCE_ORIGINS.get(fkind) if _is_non_empty_str(fkind) else None
            if expected_origin is None:
                errors.append(
                    f"[SOURCE_DRIFT] typed_source_references[{sref!r}] unapproved later field_kind {fkind!r}"
                )
            else:
                actual_origin = meta.get("origin")
                if not _is_non_empty_str(actual_origin):
                    errors.append(
                        f"[SOURCE_DRIFT] typed_source_references[{sref!r}] missing origin (expected {expected_origin!r})"
                    )
                elif actual_origin != expected_origin:
                    errors.append(
                        f"[SOURCE_DRIFT] typed_source_references[{sref!r}] origin {actual_origin!r} != approved {expected_origin!r}"
                    )
    for m1a_sref, m1a_smeta in m1a_matrix.get("seller_sources", {}).items():
        if m1a_sref not in typed_sources:
            errors.append(f"[SOURCE_DRIFT] manifest missing M1-A seller source {m1a_sref!r}")
        else:
            errors.extend(
                _check_typed_source(
                    typed_sources,
                    m1a_sref,
                    label=f"typed_source_references[{m1a_sref}]",
                    expected_source_kind=m1a_smeta["source_kind"],
                    expected_stage="M1-A",
                    expected_resolved_by="M1-A_pinned_matrix",
                    expected_fields_covered=m1a_smeta["fields_covered"],
                )
            )
            if isinstance(typed_sources[m1a_sref], dict) and typed_sources[m1a_sref].get("origin") != m1a_smeta.get("origin"):
                errors.append(
                    f"[SOURCE_DRIFT] typed_source_references[{m1a_sref}].origin mismatch M1-A {m1a_smeta.get('origin')!r}"
                )

    m1a_facts_by_id = {f["fact_id"]: f for f in m1a_matrix.get("seller_facts", [])}

    # 5. Creation proof (MANIFEST_SPEC_ONLY throughout)
    cp = manifest.get("creation_proof", {})
    if not isinstance(cp, dict):
        errors.append("[GENERATION_FLAG] creation_proof must be an object")
        cp = {}
    if cp.get("manifest_status") != "MANIFEST_SPEC_ONLY":
        errors.append(f"[GENERATION_FLAG] creation_proof.manifest_status must be 'MANIFEST_SPEC_ONLY', got {cp.get('manifest_status')!r}")
    for false_key in (
        "generation_receipt_present",
        "one_click_creation_verified",
        "verified_front_photograph_claimed",
        "actual_angles_verified",
    ):
        if cp.get(false_key) is not False:
            errors.append(f"[GENERATION_FLAG] creation_proof.{false_key} must be False")
    for null_key in ("generation_receipt_sha256", "main_bundle_sha256", "detail_bundle_sha256"):
        if cp.get(null_key) is not None:
            errors.append(f"[GENERATION_FLAG] creation_proof.{null_key} must be None")
    bundles = cp.get("generated_bundle_digests")
    if not isinstance(bundles, dict) or not bundles or any(v is not None for v in bundles.values()):
        errors.append("[GENERATION_FLAG] creation_proof.generated_bundle_digests must hold only null digests")

    # 6. Governance, rights, and HS-01/02/06/08 clearances
    gov = manifest.get("governance_and_rights", {})
    if not isinstance(gov, dict):
        errors.append("[RIGHTS_FLAG] governance_and_rights must be an object")
        gov = {}
    if gov.get("source_rights_status") != "SYNTHETIC_FIXTURE_ONLY":
        errors.append("[RIGHTS_FLAG] governance_and_rights.source_rights_status must be 'SYNTHETIC_FIXTURE_ONLY'")
    gov_ev_ref = gov.get("fixture_use_evidence_ref")
    gov_ev_meta = typed_sources.get(gov_ev_ref) if isinstance(gov_ev_ref, str) else None
    gov_ev_errs = _check_typed_source(
        typed_sources,
        gov_ev_ref,
        label="governance_and_rights.fixture_use_evidence_ref",
        expected_source_kind="synthetic_offline_fixture_rights_ref",
        expected_stage="M2-I_via_M2-S",
        expected_resolved_by="M2-I",
        expected_field_kind="local_static_visual_sample_rights",
        expected_fields_covered=["local_static_sample_fixture_use"],
        expected_rights_scope="SYNTHETIC_FIXTURE_ONLY",
        tag="[UNLICENSED_SAMPLE]",
    )
    if gov_ev_errs:
        errors.extend(gov_ev_errs)
    else:
        gov_ev_path = gov.get("fixture_use_evidence_path")
        expected_ev_path = gov_ev_meta.get("local_fixture_manifest")
        if expected_ev_path != APPROVED_FIXTURE_MANIFEST_PATH:
            errors.append(
                f"[UNLICENSED_SAMPLE] typed_sources[{gov_ev_ref!r}].local_fixture_manifest {expected_ev_path!r} "
                f"!= approved {APPROVED_FIXTURE_MANIFEST_PATH!r}"
            )
        if not _is_non_empty_str(gov_ev_path) or gov_ev_path != expected_ev_path:
            errors.append(
                f"[RIGHTS_FLAG] governance_and_rights.fixture_use_evidence_path {gov_ev_path!r} "
                f"!= typed_sources[{gov_ev_ref!r}].local_fixture_manifest {expected_ev_path!r}"
            )
        else:
            try:
                resolved_gov_fman = _resolve_repo_regular_file(gov_ev_path, repo_root)
                gov_fman = load_strict_json(resolved_gov_fman)
            except (ValueError, OSError) as exc:
                errors.append(
                    f"[UNLICENSED_SAMPLE] governance_and_rights.fixture_use_evidence_path unreadable: {exc}"
                )
            else:
                errors.extend(
                    _validate_fixture_manifest_authorization(
                        gov_fman,
                        manifest_key=str(gov_ev_meta.get("fixture_manifest_key", "")),
                        label="governance_and_rights",
                    )
                )
    for false_key in (
        "rights_cleared",
        "upload_authorized",
        "commercial_signoff_claimed",
        "listing_publish_allowed",
        "execution_authorized",
        "native_review_verified",
        "platform_policy_verified",
    ):
        if gov.get(false_key) is not False:
            errors.append(f"[RIGHTS_FLAG] governance_and_rights.{false_key} must be False")
    hs = gov.get("hs_clearances")
    if not isinstance(hs, dict) or set(hs.keys()) != set(HS_REQUIRED_KEYS):
        errors.append(f"[HS_CLEARANCE] governance_and_rights.hs_clearances must have exact keys {HS_REQUIRED_KEYS}")
    else:
        for hs_key in HS_REQUIRED_KEYS:
            if hs.get(hs_key) is not False:
                errors.append(f"[HS_CLEARANCE] governance_and_rights.hs_clearances.{hs_key} must be False")
    for zero_key in (
        "generated_media_count",
        "font_downloads",
        "gflow_calls",
        "outbound_network_calls",
        "h03_deletion_spans_edited",
    ):
        if not _is_exact_int(gov.get(zero_key)) or gov.get(zero_key) != 0:
            errors.append(f"[ZERO_COUNTER] governance_and_rights.{zero_key} must be integer 0")

    c_gov = claims.get("governance_and_creation_flags", {})
    if not isinstance(c_gov, dict):
        errors.append("[RIGHTS_FLAG] claims.governance_and_creation_flags must be an object")
        c_gov = {}
    if c_gov.get("manifest_status") != "MANIFEST_SPEC_ONLY":
        errors.append("[GENERATION_FLAG] claims.governance_and_creation_flags.manifest_status must be 'MANIFEST_SPEC_ONLY'")
    for false_key in (
        "generation_receipt_present",
        "one_click_creation_verified",
        "verified_front_photograph_claimed",
        "rights_cleared",
        "upload_authorized",
        "commercial_signoff_claimed",
        "listing_publish_allowed",
        "execution_authorized",
        "native_review_verified",
        "platform_policy_verified",
    ):
        if c_gov.get(false_key) is not False:
            errors.append(f"[RIGHTS_FLAG] claims.governance_and_creation_flags.{false_key} must be False")
    c_hs = c_gov.get("hs_clearances")
    if not isinstance(c_hs, dict) or set(c_hs.keys()) != set(HS_REQUIRED_KEYS) or any(c_hs.get(k) is not False for k in HS_REQUIRED_KEYS):
        errors.append("[HS_CLEARANCE] claims hs_clearances must keep HS-01/02/06/08 strictly False")

    # 7. Main images: P01 cover + 5 delivery positions + exact main_images.SLOTS order
    base_copy_templates = _build_expected_copy_templates(m1a_matrix, None)
    raw_ld_for_bindings = manifest.get("long_detail") if isinstance(manifest.get("long_detail"), dict) else {}
    raw_tf_for_bindings = (
        raw_ld_for_bindings.get("typed_facts")
        if isinstance(raw_ld_for_bindings.get("typed_facts"), dict)
        else {}
    )
    raw_price_for_binding = (
        raw_tf_for_bindings.get("price") if isinstance(raw_tf_for_bindings.get("price"), dict) else {}
    )
    raw_dim_for_binding = (
        raw_tf_for_bindings.get("dimensions") if isinstance(raw_tf_for_bindings.get("dimensions"), dict) else {}
    )

    main_img = manifest.get("main_images", {})
    if not isinstance(main_img, dict):
        errors.append("[MAIN_IMAGES] main_images must be an object")
        main_img = {}
    if not _exact_json_equal(main_img.get("design_dimensions_px"), [EXPECTED_MAIN_SIZE, EXPECTED_MAIN_SIZE]):
        errors.append(f"[MAIN_IMAGES] main_images.design_dimensions_px must be [{EXPECTED_MAIN_SIZE}, {EXPECTED_MAIN_SIZE}]")
    if not _is_exact_int(main_img.get("delivery_position_count")) or main_img.get("delivery_position_count") != 5:
        errors.append("[MAIN_IMAGES] main_images.delivery_position_count must be integer 5")

    positions = main_img.get("delivery_positions", [])
    expected_delivery_positions = [
        {
            "position": "P01",
            "role": "cover",
            "file": EXPECTED_COVER_FILE,
            "occupies_slot_position": EXPECTED_MAIN_SLOTS[0],
        }
    ] + [
        {
            "position": f"P{idx:02d}",
            "role": "main_slot",
            "slot": slot_name,
            "file": f"{idx:02d}-{slot_name}/original.png",
        }
        for idx, slot_name in enumerate(EXPECTED_MAIN_SLOTS[1:], 2)
    ]
    if not isinstance(positions, list) or len(positions) != 5:
        errors.append("[MAIN_IMAGES] main_images.delivery_positions must contain exactly 5 positions (P01..P05)")
    else:
        for idx, exp_row in enumerate(expected_delivery_positions):
            row = positions[idx]
            if not isinstance(row, dict) or not _exact_json_equal(row, exp_row):
                if idx == 0:
                    errors.append(
                        f"[MAIN_IMAGES] delivery_positions[0] P01 cover reference mismatch "
                        f"(expected occupies_slot_position={exp_row['occupies_slot_position']!r}, {exp_row!r}; got {row!r})"
                    )
                else:
                    errors.append(
                        f"[MAIN_IMAGES] delivery_positions[{idx}] {exp_row['position']} main_slot reference mismatch "
                        f"(expected slot={exp_row['slot']!r}, {exp_row!r}; got {row!r})"
                    )

    cover = main_img.get("cover")
    if not isinstance(cover, dict):
        errors.append("[WRONG_P01_COVER] main_images.cover missing")
    else:
        if cover.get("delivery_position") != "P01":
            errors.append("[WRONG_P01_COVER] cover.delivery_position must be 'P01'")
        if cover.get("file") != EXPECTED_COVER_FILE:
            errors.append(f"[WRONG_P01_COVER] cover.file must be {EXPECTED_COVER_FILE!r}")
        if cover.get("declared_view") != "front":
            errors.append("[WRONG_P01_COVER] cover.declared_view must be 'front'")
        if cover.get("verified_front_photograph") is not False:
            errors.append("[WRONG_P01_COVER] cover.verified_front_photograph must be False (zero claim of verified front photo)")
        if cover.get("background") != "#FFFFFF":
            errors.append("[WRONG_P01_COVER] cover.background must be pure white '#FFFFFF'")
        if cover.get("text_overlay_added") is not False:
            errors.append("[WRONG_P01_COVER] cover.text_overlay_added must be False (overlay-free)")
        if not _exact_json_equal(cover.get("design_dimensions_px"), [EXPECTED_MAIN_SIZE, EXPECTED_MAIN_SIZE]):
            errors.append(f"[WRONG_P01_COVER] cover.design_dimensions_px must be [{EXPECTED_MAIN_SIZE}, {EXPECTED_MAIN_SIZE}]")
        errors.extend(_validate_asset_entry(cover, "main_images.cover", typed_sources, repo_root))

    slots = main_img.get("slots", [])
    slots_by_name: dict[str, dict] = {}
    if not isinstance(slots, list):
        errors.append("[MAIN_SLOT_ORDER] main_images.slots must be a list")
    else:
        actual_slot_names = [s.get("slot") if isinstance(s, dict) else None for s in slots]
        if actual_slot_names != EXPECTED_MAIN_SLOTS:
            errors.append(
                f"[MAIN_SLOT_ORDER] main_images.slots order {actual_slot_names!r} != expected {EXPECTED_MAIN_SLOTS!r}"
            )
        if isinstance(positions, list) and len(positions) == 5 and len(slots) == 5:
            pos_slot_names = [
                positions[0].get("occupies_slot_position") if isinstance(positions[0], dict) else None
            ] + [
                positions[i].get("slot") if isinstance(positions[i], dict) else None for i in range(1, 5)
            ]
            if pos_slot_names != actual_slot_names:
                errors.append(
                    f"[MAIN_IMAGES] delivery_positions slot references {pos_slot_names!r} != ordered slots {actual_slot_names!r}"
                )
        for idx, slot_entry in enumerate(slots, 1):
            if not isinstance(slot_entry, dict):
                errors.append(f"[MAIN_SLOT_ORDER] slots[{idx - 1}] must be an object")
                continue
            sname = slot_entry.get("slot")
            if isinstance(sname, str):
                slots_by_name[sname] = slot_entry
            if (
                not _is_exact_int(slot_entry.get("order"))
                or slot_entry.get("order") != idx
                or slot_entry.get("piece") != f"P{idx:02d}"
            ):
                errors.append(f"[MAIN_SLOT_ORDER] slot {sname!r} has wrong order/piece")
            if not _exact_json_equal(slot_entry.get("design_dimensions_px"), [EXPECTED_MAIN_SIZE, EXPECTED_MAIN_SIZE]):
                errors.append(f"[MAIN_SLOT_SPEC] slot {sname!r} design_dimensions_px must be [1600, 1600]")
            if slot_entry.get("declared_view") not in EXPECTED_VIEWS:
                errors.append(f"[MAIN_SLOT_SPEC] slot {sname!r} declared_view invalid: {slot_entry.get('declared_view')!r}")
            if slot_entry.get("verified_front_photograph") is not False:
                errors.append(f"[WRONG_P01_COVER] slot {sname!r} verified_front_photograph must be False")
            errors.extend(_validate_asset_entry(slot_entry, f"main_images.slots[{sname}]", typed_sources, repo_root))

            # Inspect slot typed_fact_binding (benefit -> price, proof -> dimensions, others -> None)
            tfb = slot_entry.get("typed_fact_binding")
            if sname == "benefit":
                if not isinstance(tfb, dict):
                    errors.append("[TYPED_FACT_BINDING] slot 'benefit' typed_fact_binding must be an object")
                else:
                    if set(tfb.keys()) != {"fact_key", "source_ref", "currency", "inline_currency_in_copy"}:
                        errors.append(
                            f"[TYPED_FACT_BINDING] slot 'benefit' typed_fact_binding keys invalid: {sorted(tfb.keys())!r}"
                        )
                    if tfb.get("fact_key") != "price":
                        errors.append(
                            f"[TYPED_FACT_BINDING] slot 'benefit' typed_fact_binding.fact_key must be 'price', got {tfb.get('fact_key')!r}"
                        )
                    if tfb.get("currency") != "PHP" or tfb.get("currency") != raw_price_for_binding.get("currency"):
                        errors.append(
                            f"[UNIT_DRIFT] slot 'benefit' typed_fact_binding.currency must be 'PHP', got {tfb.get('currency')!r}"
                        )
                    if tfb.get("inline_currency_in_copy") is not False:
                        errors.append(
                            f"[INLINE_CURRENCY_OR_COPY] slot 'benefit' typed_fact_binding.inline_currency_in_copy must be False"
                        )
                    errors.extend(
                        _check_typed_source(
                            typed_sources,
                            tfb.get("source_ref"),
                            label="slot.benefit.typed_fact_binding.source_ref",
                            expected_source_kind="synthetic_offline_seller_source_ref",
                            expected_stage="M2-I_via_M2-S",
                            expected_resolved_by="M2-I",
                            expected_field_kind="selected_sku_price_php",
                            expected_unit="PHP",
                            expected_fields_covered=["price"],
                        )
                    )
                    if tfb.get("source_ref") != raw_price_for_binding.get("source_ref"):
                        errors.append(
                            f"[SOURCE_DRIFT] slot 'benefit' typed_fact_binding.source_ref {tfb.get('source_ref')!r} "
                            f"!= long_detail.typed_facts.price.source_ref {raw_price_for_binding.get('source_ref')!r}"
                        )
            elif sname == "proof":
                m1a_sf04 = m1a_facts_by_id.get("SF-04", {})
                if not isinstance(tfb, dict):
                    errors.append("[TYPED_FACT_BINDING] slot 'proof' typed_fact_binding must be an object")
                else:
                    if set(tfb.keys()) != {"fact_key", "source_ref", "unit"}:
                        errors.append(
                            f"[TYPED_FACT_BINDING] slot 'proof' typed_fact_binding keys invalid: {sorted(tfb.keys())!r}"
                        )
                    if tfb.get("fact_key") != "dimensions":
                        errors.append(
                            f"[TYPED_FACT_BINDING] slot 'proof' typed_fact_binding.fact_key must be 'dimensions', got {tfb.get('fact_key')!r}"
                        )
                    if tfb.get("unit") != m1a_sf04.get("unit") or tfb.get("unit") != raw_dim_for_binding.get("unit"):
                        errors.append(
                            f"[UNIT_DRIFT] slot 'proof' typed_fact_binding.unit must be {m1a_sf04.get('unit')!r}, got {tfb.get('unit')!r}"
                        )
                    errors.extend(
                        _check_typed_source(
                            typed_sources,
                            tfb.get("source_ref"),
                            label="slot.proof.typed_fact_binding.source_ref",
                            expected_source_kind="synthetic_offline_fixture",
                            expected_stage="M1-A",
                            expected_resolved_by="M1-A_pinned_matrix",
                            expected_fields_covered=["dimensions_cm"],
                        )
                    )
                    if tfb.get("source_ref") != m1a_sf04.get("seller_source_ref"):
                        errors.append(
                            f"[SOURCE_DRIFT] slot 'proof' typed_fact_binding.source_ref {tfb.get('source_ref')!r} "
                            f"!= M1-A SF-04 {m1a_sf04.get('seller_source_ref')!r}"
                        )
            elif sname in EXPECTED_MAIN_SLOTS:
                if tfb is not None:
                    errors.append(f"[TYPED_FACT_BINDING] slot {sname!r} typed_fact_binding must be null")

            copy_block = slot_entry.get("copy", {})
            if not isinstance(copy_block, dict):
                errors.append(f"[COPY_MISSING] slot {sname!r} missing copy block")
                continue
            errors.extend(_check_en_ph_copy(copy_block.get("title", ""), f"slot.{sname}.title", m1a_matrix))
            errors.extend(_check_en_ph_copy(copy_block.get("subtitle", ""), f"slot.{sname}.subtitle", m1a_matrix))
            if ("main_image_slot", sname) in base_copy_templates:
                exp_t, exp_sub = base_copy_templates[("main_image_slot", sname)]
                if copy_block.get("title") != exp_t:
                    errors.append(
                        f"[FACT_COPY_MISMATCH] slot.{sname}.title {copy_block.get('title')!r} != pinned fact template {exp_t!r}"
                    )
                if copy_block.get("subtitle") != exp_sub:
                    errors.append(
                        f"[FACT_COPY_MISMATCH] slot.{sname}.subtitle {copy_block.get('subtitle')!r} != pinned fact template {exp_sub!r}"
                    )
            srefs = copy_block.get("source_refs", [])
            if not isinstance(srefs, list) or not srefs or any(sr not in typed_sources for sr in srefs):
                errors.append(f"[SOURCE_DRIFT] slot {sname!r} invalid source_refs: {srefs!r}")
            units = copy_block.get("units", [])
            if not isinstance(units, list) or not units or any(u not in allowed_units for u in units):
                errors.append(f"[UNIT_DRIFT] slot {sname!r} invalid units: {units!r}")
            fids = copy_block.get("fact_ids", [])
            req_fids = SLOT_REQUIRED_FACT_IDS.get(sname)
            if not isinstance(fids, list) or not fids or any(fid not in m1a_facts_by_id for fid in fids):
                errors.append(f"[SOURCE_DRIFT] slot {sname!r} references unknown fact_ids: {fids!r}")
            else:
                if req_fids is not None and not _exact_json_equal(fids, req_fids):
                    errors.append(f"[SOURCE_DRIFT] slot {sname!r} fact_ids {fids!r} != required {req_fids!r}")
                expected_units = [m1a_facts_by_id[fid]["unit"] for fid in fids]
                if not _exact_json_equal(units, expected_units):
                    errors.append(f"[UNIT_DRIFT] slot {sname!r} units {units!r} != M1-A expected {expected_units!r}")
                expected_srefs = _ordered_unique([m1a_facts_by_id[fid]["seller_source_ref"] for fid in fids])
                if not _exact_json_equal(srefs, expected_srefs):
                    errors.append(f"[SOURCE_DRIFT] slot {sname!r} source_refs {srefs!r} != M1-A expected {expected_srefs!r}")

    # 8. Long detail: typed facts, >=30 word en-PH product description, exact 13 PH_MODULES
    ld = manifest.get("long_detail", {})
    if not isinstance(ld, dict):
        errors.append("[LONG_DETAIL] long_detail must be an object")
        ld = {}
    if (
        not _is_exact_int(ld.get("width_px"))
        or ld.get("width_px") != EXPECTED_DETAIL_WIDTH
        or not _is_exact_int(ld.get("mobile_preview_width_px"))
        or ld.get("mobile_preview_width_px") != EXPECTED_DETAIL_MOBILE_WIDTH
    ):
        errors.append("[LONG_DETAIL] long_detail widths must match integers 750 / 375")

    typed_facts = ld.get("typed_facts", {})
    if not isinstance(typed_facts, dict):
        errors.append("[TYPED_FACTS] long_detail.typed_facts must be an object")
        typed_facts = {}

    # Typed PHP price validation
    price_fact = typed_facts.get("price", {})
    expected_price_formatted = None
    if not isinstance(price_fact, dict):
        errors.append("[TYPED_PHP_PRICE] long_detail.typed_facts.price missing")
    else:
        if price_fact.get("status") != "provided":
            errors.append("[TYPED_PHP_PRICE] price.status must be 'provided'")
        if price_fact.get("currency") != "PHP" or price_fact.get("unit") != "PHP":
            errors.append("[UNIT_DRIFT] typed price currency/unit must be 'PHP'")
        amt_minor = price_fact.get("amount_minor")
        amt_disp = price_fact.get("amount_display")
        if not _is_exact_int(amt_minor) or amt_minor <= 0:
            errors.append("[TYPED_PHP_PRICE] price.amount_minor must be a positive int in PHP centavos")
        elif not isinstance(amt_disp, str) or not visual_market.NUMBER.fullmatch(amt_disp):
            errors.append("[TYPED_PHP_PRICE] price.amount_display must be exact decimal string")
        else:
            expected_disp = format(Decimal(amt_minor) / Decimal(100), ".2f")
            if amt_disp != expected_disp:
                errors.append(
                    f"[TYPED_PHP_PRICE] price.amount_display {amt_disp!r} != amount_minor {expected_disp!r}"
                )
            expected_price_formatted = f"PHP {amt_disp}"
            if price_fact.get("formatted_value") != expected_price_formatted:
                errors.append(
                    f"[TYPED_PHP_PRICE] price.formatted_value {price_fact.get('formatted_value')!r} != {expected_price_formatted!r}"
                )
        errors.extend(
            _check_typed_source(
                typed_sources,
                price_fact.get("source_ref"),
                label="long_detail.typed_facts.price.source_ref",
                expected_source_kind="synthetic_offline_seller_source_ref",
                expected_stage="M2-I_via_M2-S",
                expected_resolved_by="M2-I",
                expected_field_kind="selected_sku_price_php",
                expected_unit="PHP",
                expected_fields_covered=["price"],
            )
        )
        if price_fact.get("resolution_stage") != "M2-I_via_M2-S":
            errors.append(
                f"[SOURCE_DRIFT] price.resolution_stage must be 'M2-I_via_M2-S', got {price_fact.get('resolution_stage')!r}"
            )
        if price_fact.get("verified_against_floor") is not False:
            errors.append("[TYPED_PHP_PRICE] M2-A must not claim verified_against_floor=True")

    expected_copy_templates = _build_expected_copy_templates(m1a_matrix, expected_price_formatted)

    # Typed dimensions validation against M1-A SF-04
    dim_fact = typed_facts.get("dimensions", {})
    m1a_dim = m1a_facts_by_id.get("SF-04", {})
    expected_dim_formatted = None
    if not isinstance(dim_fact, dict):
        errors.append("[TYPED_DIMENSIONS] long_detail.typed_facts.dimensions missing")
    else:
        if dim_fact.get("status") != "provided":
            errors.append("[TYPED_DIMENSIONS] dimensions.status must be 'provided'")
        if dim_fact.get("unit") != "cm":
            errors.append("[UNIT_DRIFT] typed dimensions unit must be 'cm'")
        if not _exact_json_equal(dim_fact.get("values_cm"), m1a_dim.get("value")):
            errors.append(
                f"[UNIT_DRIFT] typed dimensions values_cm {dim_fact.get('values_cm')!r} != M1-A SF-04 {m1a_dim.get('value')!r}"
            )
        if not _exact_json_equal([dim_fact.get("width"), dim_fact.get("depth"), dim_fact.get("height")], m1a_dim.get("value")):
            errors.append("[TYPED_DIMENSIONS] typed dimensions axes mismatch M1-A SF-04")
        if dim_fact.get("m1a_fact_id") != "SF-04":
            errors.append(f"[SOURCE_DRIFT] typed dimensions m1a_fact_id must be 'SF-04', got {dim_fact.get('m1a_fact_id')!r}")
        if dim_fact.get("source_ref") != m1a_dim.get("seller_source_ref"):
            errors.append("[SOURCE_DRIFT] typed dimensions source_ref mismatch M1-A SF-04")
        errors.extend(
            _check_typed_source(
                typed_sources,
                dim_fact.get("source_ref"),
                label="long_detail.typed_facts.dimensions.source_ref",
                expected_source_kind="synthetic_offline_fixture",
                expected_stage="M1-A",
                expected_resolved_by="M1-A_pinned_matrix",
                expected_fields_covered=["dimensions_cm"],
            )
        )
        if isinstance(m1a_dim.get("value"), list) and len(m1a_dim["value"]) == 3:
            expected_dim_formatted = " × ".join(map(str, m1a_dim["value"])) + " cm"
            if dim_fact.get("formatted_value") != expected_dim_formatted:
                errors.append(
                    f"[TYPED_DIMENSIONS] formatted_value {dim_fact.get('formatted_value')!r} != {expected_dim_formatted!r}"
                )

    # Sourced en-PH detail product description (>= 30 words)
    desc = ld.get("product_description", {})
    if not isinstance(desc, dict):
        errors.append("[DETAIL_DESCRIPTION] long_detail.product_description missing")
    else:
        if desc.get("export_file") != EXPECTED_DESCRIPTION_FILE:
            errors.append(f"[DETAIL_DESCRIPTION] export_file must be {EXPECTED_DESCRIPTION_FILE!r}")
        if desc.get("locale") != "en-PH":
            errors.append("[DETAIL_DESCRIPTION] product_description.locale must be 'en-PH'")
        if not _is_exact_int(desc.get("min_words_required")) or desc.get("min_words_required") != 30:
            errors.append("[DETAIL_DESCRIPTION] product_description.min_words_required must be integer 30")
        errors.extend(
            _check_typed_source(
                typed_sources,
                desc.get("source_ref"),
                label="long_detail.product_description.source_ref",
                expected_source_kind="synthetic_offline_seller_source_ref",
                expected_stage="M2-I_via_M2-S",
                expected_resolved_by="M2-I",
                expected_field_kind="product_description_en_ph",
                expected_unit="en-PH_text",
                expected_fields_covered=["product_description"],
                min_words_at_least=30,
            )
        )
        desc_text = desc.get("text", "")
        if not isinstance(desc_text, str) or not all(
            ch.isprintable() or ch == "\n" for ch in desc_text.replace("\r\n", "\n")
        ):
            errors.append("[DETAIL_DESCRIPTION] product_description.text must be plain printable text")
        errors.extend(_check_en_ph_copy(desc_text, "long_detail.product_description.text", m1a_matrix))
        if isinstance(desc_text, str):
            word_count = len(DESCRIPTION_WORDS_RE.findall(desc_text))
            if word_count < 30:
                errors.append(f"[DESCRIPTION_TOO_SHORT] product_description has {word_count} words (< 30 required)")
        _, exp_desc_text = expected_copy_templates[("long_detail_description", "product_description")]
        if desc_text != exp_desc_text:
            errors.append(
                f"[FACT_COPY_MISMATCH] long_detail.product_description.text drifted from pinned fact template"
            )
        desc_fids = desc.get("fact_ids", [])
        if not _exact_json_equal(desc_fids, DETAIL_DESC_REQUIRED_FACT_IDS):
            errors.append(
                f"[SOURCE_DRIFT] product_description.fact_ids {desc_fids!r} != required {DETAIL_DESC_REQUIRED_FACT_IDS!r}"
            )
        expected_desc_units = ["en-PH_text"] + [m1a_facts_by_id[fid]["unit"] for fid in DETAIL_DESC_REQUIRED_FACT_IDS]
        desc_units = desc.get("units", [])
        if not _exact_json_equal(desc_units, expected_desc_units):
            errors.append(
                f"[UNIT_DRIFT] product_description.units {desc_units!r} != expected {expected_desc_units!r}"
            )

    # Exact 13 PH_MODULES in order
    modules = ld.get("modules", [])
    modules_by_name: dict[str, dict] = {}
    if not isinstance(modules, list):
        errors.append("[MODULE_ORDER] long_detail.modules must be a list")
    else:
        actual_mod_names = [m.get("module") if isinstance(m, dict) else None for m in modules]
        if actual_mod_names != EXPECTED_PH_MODULE_ORDER:
            errors.append(
                f"[MODULE_ORDER] long_detail.modules order {actual_mod_names!r} != expected {EXPECTED_PH_MODULE_ORDER!r}"
            )
        for idx, mod in enumerate(modules, 1):
            if not isinstance(mod, dict):
                errors.append(f"[MODULE_ORDER] modules[{idx - 1}] must be an object")
                continue
            mname = mod.get("module")
            if isinstance(mname, str):
                modules_by_name[mname] = mod
            if mname not in EXPECTED_PH_MODULES:
                errors.append(f"[MODULE_ORDER] unrecognized module {mname!r}")
                continue
            exp_label, exp_placeholder, exp_needs_image, _ = EXPECTED_PH_MODULES[mname]
            if (
                not _is_exact_int(mod.get("order"))
                or mod.get("order") != idx
                or mod.get("group") != f"S{idx:02d}"
            ):
                errors.append(f"[MODULE_ORDER] module {mname!r} has wrong order/group")
            if mod.get("buyer_question") != exp_label:
                errors.append(f"[MODULE_SPEC] module {mname!r} buyer_question {mod.get('buyer_question')!r} != {exp_label!r}")
            if mod.get("needs_image") is not exp_needs_image:
                errors.append(f"[MODULE_SPEC] module {mname!r} needs_image mismatch")
            errors.extend(_validate_asset_entry(mod, f"long_detail.modules[{mname}]", typed_sources, repo_root))

            status = mod.get("status")
            if mname == "size_choice" and status != "not_applicable":
                errors.append(
                    f"[INAPPLICABILITY_EVIDENCE] module 'size_choice' must have status='not_applicable', got {status!r}"
                )
            typed_info = EXPECTED_PH_TYPED_MODULES.get(mname)
            if typed_info is not None:
                fact_key, _ = typed_info
                typed_fact_obj = typed_facts.get(fact_key)
                if (
                    isinstance(typed_fact_obj, dict)
                    and typed_fact_obj.get("status") == "provided"
                    and status != "provided"
                ):
                    tag = "[TYPED_PHP_PRICE]" if fact_key == "price" else "[MODULE_SPEC]"
                    errors.append(
                        f"{tag} typed module {mname!r} must have status='provided' when "
                        f"typed_facts.{fact_key}.status == 'provided', got {status!r}"
                    )
            if status == "provided":
                if mod.get("inapplicability_evidence") is not None:
                    errors.append(
                        f"[INAPPLICABILITY_EVIDENCE] provided module {mname!r} must have inapplicability_evidence=None"
                    )
                if mod.get("fact_ref") not in typed_sources:
                    errors.append(f"[SOURCE_DRIFT] module {mname!r} invalid fact_ref: {mod.get('fact_ref')!r}")
                if typed_info is not None:
                    fact_key, expected_title = typed_info
                    if mod.get("typed_module") != fact_key or mod.get("title") != expected_title:
                        errors.append(f"[MODULE_SPEC] typed module {mname!r} title/typed_module mismatch")
                    if fact_key == "price":
                        if mod.get("fact_ref") != price_fact.get("source_ref"):
                            errors.append("[SOURCE_DRIFT] module.value.fact_ref mismatch typed price source_ref")
                        errors.extend(
                            _check_typed_source(
                                typed_sources,
                                mod.get("fact_ref"),
                                label="module.value.fact_ref",
                                expected_source_kind="synthetic_offline_seller_source_ref",
                                expected_stage="M2-I_via_M2-S",
                                expected_resolved_by="M2-I",
                                expected_field_kind="selected_sku_price_php",
                                expected_unit="PHP",
                                expected_fields_covered=["price"],
                            )
                        )
                        errors.extend(
                            _check_en_ph_copy(
                                mod.get("body", ""),
                                f"module.{mname}.body",
                                m1a_matrix,
                                allow_typed_php=True,
                                typed_php_exact=expected_price_formatted,
                            )
                        )
                    elif fact_key == "dimensions":
                        if mod.get("fact_ref") != dim_fact.get("source_ref"):
                            errors.append("[SOURCE_DRIFT] module.spec.fact_ref mismatch typed dimensions source_ref")
                        errors.extend(
                            _check_typed_source(
                                typed_sources,
                                mod.get("fact_ref"),
                                label="module.spec.fact_ref",
                                expected_source_kind="synthetic_offline_fixture",
                                expected_stage="M1-A",
                                expected_resolved_by="M1-A_pinned_matrix",
                                expected_fields_covered=["dimensions_cm"],
                            )
                        )
                        errors.extend(_check_en_ph_copy(mod.get("body", ""), f"module.{mname}.body", m1a_matrix))
                        if expected_dim_formatted is not None and mod.get("body") != expected_dim_formatted:
                            errors.append(
                                f"[UNIT_DRIFT] module.spec.body {mod.get('body')!r} != {expected_dim_formatted!r}"
                            )
                else:
                    req_mod_fids = MODULE_REQUIRED_FACT_IDS.get(mname, [])
                    exp_mod_srefs = _ordered_unique([m1a_facts_by_id[fid]["seller_source_ref"] for fid in req_mod_fids])
                    if len(exp_mod_srefs) == 1 and mod.get("fact_ref") != exp_mod_srefs[0]:
                        errors.append(
                            f"[SOURCE_DRIFT] module {mname!r} fact_ref {mod.get('fact_ref')!r} != M1-A expected {exp_mod_srefs[0]!r}"
                        )
                    if req_mod_fids:
                        cat_src = exp_mod_srefs[0]
                        m1a_src_meta = m1a_matrix["seller_sources"][cat_src]
                        errors.extend(
                            _check_typed_source(
                                typed_sources,
                                mod.get("fact_ref"),
                                label=f"module.{mname}.fact_ref",
                                expected_source_kind=m1a_src_meta["source_kind"],
                                expected_stage="M1-A",
                                expected_resolved_by="M1-A_pinned_matrix",
                                expected_fields_covered=m1a_src_meta["fields_covered"],
                            )
                        )
                    errors.extend(_check_en_ph_copy(mod.get("title", ""), f"module.{mname}.title", m1a_matrix))
                    errors.extend(_check_en_ph_copy(mod.get("body", ""), f"module.{mname}.body", m1a_matrix))
                    if ("long_detail_module", mname) in expected_copy_templates:
                        exp_mt, exp_mb = expected_copy_templates[("long_detail_module", mname)]
                        if mod.get("title") != exp_mt:
                            errors.append(
                                f"[FACT_COPY_MISMATCH] module.{mname}.title {mod.get('title')!r} != pinned fact template {exp_mt!r}"
                            )
                        if mod.get("body") != exp_mb:
                            errors.append(
                                f"[FACT_COPY_MISMATCH] module.{mname}.body {mod.get('body')!r} != pinned fact template {exp_mb!r}"
                            )
            elif status == "not_applicable":
                if mname != "size_choice":
                    errors.append(f"[INAPPLICABILITY_EVIDENCE] module {mname!r} does not allow status='not_applicable'")
                fref = mod.get("fact_ref")
                inapp = mod.get("inapplicability_evidence")
                errors.extend(
                    _check_typed_source(
                        typed_sources,
                        fref,
                        label=f"module.{mname}.fact_ref",
                        expected_source_kind="synthetic_offline_seller_source_ref",
                        expected_stage="M2-I_via_M2-S",
                        expected_resolved_by="M2-I",
                        expected_field_kind="inapplicability_evidence",
                        expected_unit="inapplicability_rule",
                        expected_applies_to_module="size_choice",
                        expected_fields_covered=["size_choice_inapplicability"],
                        tag="[INAPPLICABILITY_EVIDENCE]",
                    )
                )
                exp_reason_code, exp_inapp_stmt = expected_copy_templates[("inapplicability_statement", "size_choice")]
                if (
                    not isinstance(inapp, dict)
                    or inapp.get("reason_code") != exp_reason_code
                    or inapp.get("source_ref") != fref
                    or inapp.get("category") != expected_case["category"]
                    or not _is_non_empty_str(inapp.get("statement"))
                ):
                    errors.append(f"[INAPPLICABILITY_EVIDENCE] module {mname!r} missing structured inapplicability_evidence")
                else:
                    errors.extend(
                        _check_en_ph_copy(inapp["statement"], f"module.{mname}.inapplicability_evidence.statement", m1a_matrix)
                    )
                    if inapp["statement"] != exp_inapp_stmt:
                        errors.append(
                            f"[FACT_COPY_MISMATCH] module.{mname}.inapplicability_evidence.statement drifted from pinned fact template"
                        )
                exp_sc_t, exp_sc_b = expected_copy_templates[("long_detail_module", "size_choice")]
                if mod.get("title") != exp_sc_t or mod.get("body") != exp_sc_b:
                    errors.append(f"[MODULE_SPEC] size_choice not_applicable title/body mismatch: {(mod.get('title'), mod.get('body'))!r}")
            elif status == "unknown":
                if mod.get("inapplicability_evidence") is not None:
                    errors.append(
                        f"[INAPPLICABILITY_EVIDENCE] unknown module {mname!r} must have inapplicability_evidence=None"
                    )
                if exp_needs_image:
                    errors.append(f"[MODULE_SPEC] module {mname!r} requires provided content, cannot be unknown")
                if mod.get("fact_ref") is not None:
                    errors.append(f"[MODULE_SPEC] unknown module {mname!r} must have fact_ref=None")
                if mod.get("claim_ids") != []:
                    errors.append(f"[CLAIMS] unknown module {mname!r} must have empty claim_ids, got {mod.get('claim_ids')!r}")
                if mod.get("title") != exp_label or mod.get("body") != exp_placeholder:
                    errors.append(
                        f"[UNKNOWN_WORDING] unknown module {mname!r} title/body drifted from PH_MODULES neutral placeholder"
                    )
                if mname in ("payment", "local_returns"):
                    if mod.get("conflates_cod_with_returns_or_warranty") is not False:
                        errors.append(f"[COD_SEPARATION] module {mname!r} must set conflates_cod_with_returns_or_warranty=False")
                    expected_bref = "cod" if mname == "payment" else "returns"
                    m1a_unknown_bounds = m1a_matrix.get("unknown_boundaries", {})
                    if not isinstance(m1a_unknown_bounds, dict) or expected_bref not in m1a_unknown_bounds:
                        errors.append(
                            f"[COD_SEPARATION] M1-A matrix missing unknown_boundaries[{expected_bref!r}] for module {mname!r}"
                        )
                    elif mod.get("unknown_boundary_ref") != expected_bref:
                        errors.append(
                            f"[COD_SEPARATION] module {mname!r} unknown_boundary_ref {mod.get('unknown_boundary_ref')!r} != {expected_bref!r}"
                        )
            else:
                errors.append(f"[MODULE_SPEC] module {mname!r} invalid status: {status!r}")

    # 9. Cross-validate ph-claims.json against ph-manifest.json and M1-A
    claim_rows = claims.get("claims", [])
    if not isinstance(claim_rows, list) or not claim_rows:
        errors.append("[CLAIMS] claims.claims must be a non-empty list")
        claim_rows = []
    claims_by_id: dict[str, dict] = {}
    expected_claim_targets: dict[tuple[str, str], dict] = {}
    for sname, srow in slots_by_name.items():
        cb = srow.get("copy", {})
        if isinstance(cb, dict):
            req_fids = SLOT_REQUIRED_FACT_IDS.get(sname, [])
            exp_srefs = _ordered_unique([m1a_facts_by_id[fid]["seller_source_ref"] for fid in req_fids])
            exp_units = [m1a_facts_by_id[fid]["unit"] for fid in req_fids]
            cids = cb.get("claim_ids")
            if not isinstance(cids, list) or not cids or not all(_is_non_empty_str(x) for x in cids) or len(cids) != len(set(cids)):
                errors.append(f"[CLAIMS] slot {sname!r} copy.claim_ids must be a non-empty unique list of strings")
                cids = []
            expected_claim_targets[("main_image_slot", sname)] = {
                "title": cb.get("title", ""),
                "body": cb.get("subtitle", ""),
                "claim_ids": cids,
                "fact_ids": req_fids,
                "source_refs": exp_srefs,
                "units": exp_units,
                "requires_m2i_resolution": False,
                "inline_currency_allowed": False,
                "source_check": {
                    "expected_source_kind": "synthetic_offline_fixture",
                    "expected_stage": "M1-A",
                    "expected_resolved_by": "M1-A_pinned_matrix",
                },
            }
    if isinstance(desc, dict):
        desc_cid = desc.get("claim_id")
        if not _is_non_empty_str(desc_cid):
            errors.append("[CLAIMS] long_detail.product_description.claim_id must be a non-empty string")
            desc_cids: list[str] = []
        else:
            desc_cids = [desc_cid]
        expected_claim_targets[("long_detail_description", "product_description")] = {
            "title": desc.get("export_file", ""),
            "body": desc.get("text", ""),
            "claim_ids": desc_cids,
            "fact_ids": DETAIL_DESC_REQUIRED_FACT_IDS,
            "source_refs": [desc.get("source_ref")],
            "units": ["en-PH_text"] + [m1a_facts_by_id[fid]["unit"] for fid in DETAIL_DESC_REQUIRED_FACT_IDS],
            "requires_m2i_resolution": True,
            "inline_currency_allowed": False,
            "source_check": {
                "expected_source_kind": "synthetic_offline_seller_source_ref",
                "expected_stage": "M2-I_via_M2-S",
                "expected_resolved_by": "M2-I",
                "expected_field_kind": "product_description_en_ph",
                "expected_unit": "en-PH_text",
                "expected_fields_covered": ["product_description"],
                "min_words_at_least": 30,
            },
        }
    for mname, mrow in modules_by_name.items():
        mstatus = mrow.get("status")
        if (mname == "size_choice" and mstatus == "not_applicable") or (
            mname != "size_choice" and mstatus == "provided"
        ):
            cids = mrow.get("claim_ids")
            if not isinstance(cids, list) or not cids or not all(_is_non_empty_str(x) for x in cids) or len(cids) != len(set(cids)):
                errors.append(f"[CLAIMS] module {mname!r} claim_ids must be a non-empty unique list of strings")
                cids = []
            req_fids = MODULE_REQUIRED_FACT_IDS.get(mname, [])
            if mname == "value":
                spec_entry = {
                    "title": mrow.get("title", ""),
                    "body": mrow.get("body", ""),
                    "claim_ids": cids,
                    "fact_ids": [],
                    "source_refs": [price_fact.get("source_ref")] if isinstance(price_fact, dict) else [],
                    "units": ["PHP"],
                    "requires_m2i_resolution": True,
                    "inline_currency_allowed": True,
                    "source_check": {
                        "expected_source_kind": "synthetic_offline_seller_source_ref",
                        "expected_stage": "M2-I_via_M2-S",
                        "expected_resolved_by": "M2-I",
                        "expected_field_kind": "selected_sku_price_php",
                        "expected_unit": "PHP",
                        "expected_fields_covered": ["price"],
                    },
                }
            elif mname == "size_choice":
                spec_entry = {
                    "title": mrow.get("title", ""),
                    "body": mrow.get("body", ""),
                    "claim_ids": cids,
                    "fact_ids": [],
                    "source_refs": [mrow.get("fact_ref")],
                    "units": ["inapplicability_rule"],
                    "requires_m2i_resolution": True,
                    "inline_currency_allowed": False,
                    "source_check": {
                        "expected_source_kind": "synthetic_offline_seller_source_ref",
                        "expected_stage": "M2-I_via_M2-S",
                        "expected_resolved_by": "M2-I",
                        "expected_field_kind": "inapplicability_evidence",
                        "expected_unit": "inapplicability_rule",
                        "expected_applies_to_module": "size_choice",
                        "expected_fields_covered": ["size_choice_inapplicability"],
                    },
                }
            else:
                exp_srefs = _ordered_unique([m1a_facts_by_id[fid]["seller_source_ref"] for fid in req_fids])
                exp_units = [m1a_facts_by_id[fid]["unit"] for fid in req_fids]
                spec_entry = {
                    "title": mrow.get("title", ""),
                    "body": mrow.get("body", ""),
                    "claim_ids": cids,
                    "fact_ids": req_fids,
                    "source_refs": exp_srefs,
                    "units": exp_units,
                    "requires_m2i_resolution": False,
                    "inline_currency_allowed": False,
                    "source_check": {
                        "expected_source_kind": "synthetic_offline_fixture",
                        "expected_stage": "M1-A",
                        "expected_resolved_by": "M1-A_pinned_matrix",
                    },
                }
            expected_claim_targets[("long_detail_module", mname)] = spec_entry

    seen_targets = set()
    actual_cids_by_target: dict[tuple[str, str], list[str]] = {}
    for row in claim_rows:
        if not isinstance(row, dict):
            errors.append("[CLAIMS] claim row must be an object")
            continue
        cid = row.get("claim_id")
        if not _is_non_empty_str(cid) or cid in claims_by_id:
            errors.append(f"[CLAIMS] duplicate or missing claim_id: {cid!r}")
            continue
        claims_by_id[cid] = row
        if row.get("locale") != "en-PH" or row.get("match_class") != "EXACT_SKU":
            errors.append(f"[CLAIMS] {cid} must be en-PH and EXACT_SKU")

        srefs = row.get("source_refs", [])
        if not isinstance(srefs, list) or not srefs or any(sr not in typed_sources for sr in srefs):
            errors.append(f"[SOURCE_DRIFT] claim {cid} invalid source_refs: {srefs!r}")
        units = row.get("units", [])
        if not isinstance(units, list) or not units or any(u not in allowed_units for u in units):
            errors.append(f"[UNIT_DRIFT] claim {cid} invalid units: {units!r}")
        fids = row.get("fact_ids", [])
        if not isinstance(fids, list) or any(fid not in m1a_facts_by_id for fid in fids):
            errors.append(f"[SOURCE_DRIFT] claim {cid} references unknown M1-A fact_ids: {fids!r}")

        is_typed_price_claim = row.get("surface") == "long_detail_module" and row.get("target_key") == "value"
        inline_currency_flag = row.get("inline_currency_allowed")
        if type(inline_currency_flag) is not bool or inline_currency_flag is not is_typed_price_claim:
            errors.append(
                f"[INLINE_CURRENCY_OR_COPY] claim {cid} inline_currency_allowed must be exact bool {is_typed_price_claim}"
            )

        errors.extend(_check_en_ph_copy(row.get("title", ""), f"claim.{cid}.title", m1a_matrix))
        errors.extend(
            _check_en_ph_copy(
                row.get("body", ""),
                f"claim.{cid}.body",
                m1a_matrix,
                allow_typed_php=is_typed_price_claim,
                typed_php_exact=expected_price_formatted if is_typed_price_claim else None,
            )
        )

        target_key = (row.get("surface"), row.get("target_key"))
        if target_key not in expected_claim_targets:
            errors.append(f"[CLAIMS] claim {cid} points to unknown manifest target {target_key!r}")
        else:
            seen_targets.add(target_key)
            actual_cids_by_target.setdefault(target_key, []).append(cid)
            tspec = expected_claim_targets[target_key]
            req_m2i = row.get("requires_m2i_resolution")
            if type(req_m2i) is not bool or req_m2i is not tspec["requires_m2i_resolution"]:
                errors.append(
                    f"[RESOLUTION_FLAG] claim {cid} requires_m2i_resolution must be exact bool "
                    f"{tspec['requires_m2i_resolution']}, got {req_m2i!r}"
                )
            if not _exact_json_equal(fids, tspec["fact_ids"]):
                errors.append(f"[SOURCE_DRIFT] claim {cid} fact_ids {fids!r} != target expected {tspec['fact_ids']!r}")
            if not _exact_json_equal(units, tspec["units"]):
                errors.append(f"[UNIT_DRIFT] claim {cid} units {units!r} != target expected {tspec['units']!r}")
            if not _exact_json_equal(srefs, tspec["source_refs"]):
                errors.append(
                    f"[SOURCE_DRIFT] claim {cid} source_refs {srefs!r} != target expected {tspec['source_refs']!r}"
                )
            if isinstance(srefs, list):
                for sr in srefs:
                    errors.extend(
                        _check_typed_source(
                            typed_sources,
                            sr,
                            label=f"claim.{cid}.source_refs",
                            **tspec["source_check"],
                        )
                    )
            if cid not in tspec["claim_ids"]:
                errors.append(f"[CLAIMS] claim {cid} not listed in manifest target {target_key!r}")
            if row.get("title") != tspec["title"] or row.get("body") != tspec["body"]:
                errors.append(f"[CLAIMS] claim {cid} text drifted from manifest target {target_key!r}")
            if target_key in expected_copy_templates:
                exp_ct, exp_cb = expected_copy_templates[target_key]
                if row.get("title") != exp_ct or row.get("body") != exp_cb:
                    errors.append(
                        f"[FACT_COPY_MISMATCH] claim {cid} title/body drifted from pinned fact template for {target_key!r}"
                    )

    missing_claim_targets = sorted(set(expected_claim_targets) - seen_targets)
    if missing_claim_targets:
        errors.append(f"[CLAIMS] unmapped manifest surfaces in claims fixture: {missing_claim_targets!r}")

    # Complete bidirectional claim ID correspondence (reject dangling or mismatched claim IDs)
    for target_key, tspec in expected_claim_targets.items():
        exp_cids = tspec["claim_ids"]
        act_cids = actual_cids_by_target.get(target_key, [])
        dangling = [c for c in exp_cids if c not in claims_by_id or c not in act_cids]
        if dangling:
            errors.append(
                f"[CLAIMS] dangling or unbacked claim_id(s) on manifest target {target_key!r}: {dangling!r}"
            )
        elif act_cids != exp_cids:
            errors.append(
                f"[CLAIMS] claim_id list mismatch on target {target_key!r}: claims={act_cids!r} != manifest={exp_cids!r}"
            )

    unknown_bounds = claims.get("unknown_module_boundaries", {})
    expected_unknown_mods = [m for m, r in modules_by_name.items() if r.get("status") == "unknown"]
    if not isinstance(unknown_bounds, dict) or sorted(unknown_bounds.keys()) != sorted(expected_unknown_mods):
        errors.append("[UNKNOWN_WORDING] claims.unknown_module_boundaries must match all unknown modules")
    else:
        for mod_key in expected_unknown_mods:
            ub = unknown_bounds[mod_key]
            if (
                not isinstance(ub, dict)
                or ub.get("status") != "unknown"
                or ub.get("affirmative_promise_allowed") is not False
                or ub.get("expected_body") != EXPECTED_PH_MODULES[mod_key][1]
            ):
                errors.append(f"[UNKNOWN_WORDING] claims.unknown_module_boundaries.{mod_key} invalid")
            if isinstance(ub, dict):
                if mod_key == "payment" and ub.get("distinct_from_returns_and_warranty") is not True:
                    errors.append(
                        "[COD_SEPARATION] claims.unknown_module_boundaries.payment.distinct_from_returns_and_warranty must be True"
                    )
                if mod_key == "local_returns" and ub.get("distinct_from_cod") is not True:
                    errors.append(
                        "[COD_SEPARATION] claims.unknown_module_boundaries.local_returns.distinct_from_cod must be True"
                    )

    recheck = claims.get("recheck_at_d_contract", {})
    if (
        not isinstance(recheck, dict)
        or recheck.get("required_rechecks") != ["final_title", "selected_sku_price_php", "selected_policy_terms"]
        or recheck.get("must_match_all_visible_claims") is not True
    ):
        errors.append("[CLAIMS] claims.recheck_at_d_contract invalid")

    return errors


def _make_minimal_png(width: int, height: int, rgba: tuple[int, int, int, int] = (255, 255, 255, 255)) -> bytes:
    """Build a valid tiny PNG strictly in-memory for temp-dir fault simulation (never persisted in repo)."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    row = b"\x00" + bytes(rgba) * width
    idat = zlib.compress(row * height)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _restamp_digests(manifest: dict, claims: dict) -> tuple[dict, dict]:
    manifest["canonical_payload_sha256"] = canonical_payload_digest(manifest)
    claims["manifest_pin"]["manifest_canonical_sha256"] = manifest["canonical_payload_sha256"]
    claims["canonical_payload_sha256"] = canonical_payload_digest(claims)
    return manifest, claims


def _prepare_temp_repo(tmp_dir: Path, m1a_path: Path) -> Path:
    """Create a disposable repo root with copies of M1-A and local static fixture files."""
    m1a_dest = tmp_dir / "tests" / "workbench" / "m1a_seller_facts_copy_matrix.json"
    m1a_dest.parent.mkdir(parents=True, exist_ok=True)
    m1a_dest.write_bytes(m1a_path.read_bytes())

    fix_src = REPO_ROOT / "tools" / "dt-client-poster-mvp" / "fixtures"
    fix_dest = tmp_dir / "tools" / "dt-client-poster-mvp" / "fixtures"
    fix_dest.mkdir(parents=True, exist_ok=True)
    for name in ("PH.png", "CN.png", "manifest.json"):
        (fix_dest / name).write_bytes((fix_src / name).read_bytes())
    return tmp_dir


def run_hygiene_checks(fixtures_dir: Path = M2_FIXTURES_DIR) -> list[str]:
    errs = []
    # 1. Fixture directory contains required M2-A JSON files and only §4-planned JSON files (0 media/fonts).
    if not fixtures_dir.is_dir():
        errs.append(f"[HYGIENE] fixtures directory missing: {fixtures_dir}")
    else:
        actual_files = {p.name for p in fixtures_dir.iterdir() if p.is_file()}
        missing_required = sorted(REQUIRED_M2A_FIXTURE_FILES - actual_files)
        if missing_required:
            errs.append(f"[HYGIENE] fixtures/m2 missing required M2-A files: {missing_required}")
        unexpected_files = sorted(actual_files - ALLOWED_M2_FIXTURE_FILES)
        if unexpected_files:
            errs.append(f"[HYGIENE] fixtures/m2 contains unexpected files: {unexpected_files}")
        for p in fixtures_dir.rglob("*"):
            if p.is_file() and p.suffix.lower() in FORBIDDEN_MEDIA_AND_FONT_SUFFIXES:
                errs.append(f"[HYGIENE] forbidden media/font file in fixtures/m2: {p.name}")

    # 2. Zero __pycache__ directories under tests/workbench and tools/dt-client-poster-mvp.
    pycaches = [
        str(p.relative_to(REPO_ROOT))
        for root in (WORKBENCH_TESTS_DIR, TOOL_DIR)
        for p in root.rglob("__pycache__")
    ]
    if pycaches:
        errs.append(f"[HYGIENE] __pycache__ directories found: {pycaches}")

    # 3. Zero forbidden runtime imports or calls in verify_m2_manifest.py (no network, Pillow, gflow, subprocess).
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    imported_roots = set()
    called_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                called_names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                called_names.add(node.func.attr)
    bad_imports = sorted(imported_roots & FORBIDDEN_RUNTIME_IMPORTS)
    if bad_imports:
        errs.append(f"[HYGIENE] forbidden runtime imports in verifier: {bad_imports}")
    bad_calls = sorted(called_names & {"gflow", "system", "popen", "eval", "exec"})
    if bad_calls:
        errs.append(f"[HYGIENE] forbidden runtime calls in verifier: {bad_calls}")
    return errs


def run_seeded_fault_checks(base_manifest: dict, base_claims: dict, m1a_matrix: dict, m1a_sha: str) -> list[dict]:
    """Run >=12 distinct seeded faults and assert each is rejected with its expected fault code."""
    results: list[dict] = []

    def _record(
        fault_id: str,
        expected_code: str,
        m: dict,
        c: dict,
        repo_root: Path = REPO_ROOT,
        exact_count: int | None = None,
    ):
        errs = validate_m2_bundle(m, c, repo_root=repo_root, m1a_matrix=m1a_matrix, m1a_sha256=m1a_sha)
        matched_err = next((e for e in errs if expected_code in e), None)
        detected = matched_err is not None and (exact_count is None or len(errs) == exact_count)
        results.append({
            "fault_id": fault_id,
            "expected_code": expected_code,
            "detected": detected,
            "error_count": len(errs),
            "matched_error": matched_err,
        })

    # F01: Missing main-image slot
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"] = [s for s in m["main_images"]["slots"] if s["slot"] != "scene"]
    _restamp_digests(m, c)
    _record("F01_missing_main_slot", "[MAIN_SLOT_ORDER]", m, c)

    # F02: Reordered main-image slots
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][1], m["main_images"]["slots"][2] = (
        m["main_images"]["slots"][2],
        m["main_images"]["slots"][1],
    )
    _restamp_digests(m, c)
    _record("F02_reordered_main_slots", "[MAIN_SLOT_ORDER]", m, c)

    # F03a: Extra detail module
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    extra = deepcopy(m["long_detail"]["modules"][0])
    extra["module"] = "promo_banner"
    m["long_detail"]["modules"].append(extra)
    _restamp_digests(m, c)
    _record("F03a_extra_detail_module", "[MODULE_ORDER]", m, c)

    # F03b: Duplicate detail module (length stays 13, certification replaced with duplicate fit)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    dup = deepcopy(m["long_detail"]["modules"][0])
    dup["order"] = 13
    dup["group"] = "S13"
    m["long_detail"]["modules"][12] = dup
    _restamp_digests(m, c)
    _record("F03b_duplicate_detail_module", "[MODULE_ORDER]", m, c)

    # F04: Reordered detail modules (swap payment & local_returns)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][9], m["long_detail"]["modules"][10] = (
        m["long_detail"]["modules"][10],
        m["long_detail"]["modules"][9],
    )
    _restamp_digests(m, c)
    _record("F04_reordered_detail_modules", "[MODULE_ORDER]", m, c)

    # F05a: Wrong P01 cover (overlay added, non-white background, non-front view)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["cover"]["text_overlay_added"] = True
    m["main_images"]["cover"]["background"] = "#F2F2F2"
    m["main_images"]["cover"]["declared_view"] = "side"
    _restamp_digests(m, c)
    _record("F05a_wrong_p01_cover_spec", "[WRONG_P01_COVER]", m, c)

    # F05b: Cover falsely claims verified front photograph
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["cover"]["verified_front_photograph"] = True
    _restamp_digests(m, c)
    _record("F05b_cover_verified_front_photo_claim", "[WRONG_P01_COVER]", m, c)

    # F06: Unsupported promises (warranty / certification / free returns / COD / competitor)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["copy"]["subtitle"] = "1-year warranty and FDA approved 7-day free returns"
    c["claims"][0]["body"] = m["main_images"]["slots"][0]["copy"]["subtitle"]
    _restamp_digests(m, c)
    _record("F06_unsupported_promises", "[UNSUPPORTED_PROMISE]", m, c)

    # F07: Inline currency in free-text copy
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][2]["copy"]["subtitle"] = "Only PHP 199.00 for tabletop storage"
    c["claims"][2]["body"] = m["main_images"]["slots"][2]["copy"]["subtitle"]
    _restamp_digests(m, c)
    _record("F07_inline_currency_in_free_text", "[INLINE_CURRENCY_OR_COPY]", m, c)

    # F08: Han/CN and foreign-market leaks
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][1]["copy"]["subtitle"] = "桌面收纳袋 Bahasa Indonesia IDR 50000"
    c["claims"][1]["body"] = m["main_images"]["slots"][1]["copy"]["subtitle"]
    _restamp_digests(m, c)
    _record("F08_han_cn_or_foreign_market_leak", "[MARKET_LEAK]", m, c)

    # F09: Stale SKU revision
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["m1a_matrix_pin"]["case_pin"]["seller_identity"]["sku_revision"] = 2
    c["m1a_matrix_pin"]["seller_identity"]["sku_revision"] = 2
    _restamp_digests(m, c)
    _record("F09_stale_sku_revision", "[STALE_SKU]", m, c)

    # F10a: Unit drift (cm -> mm)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][3]["copy"]["units"] = ["mm"]
    c["claims"][3]["units"] = ["mm"]
    _restamp_digests(m, c)
    _record("F10a_unit_drift", "[UNIT_DRIFT]", m, c)

    # F10b: Competitor / unknown source drift
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["copy"]["source_refs"] = ["SYN-COMP-NEAR-PH-002"]
    c["claims"][0]["source_refs"] = ["SYN-COMP-NEAR-PH-002"]
    _restamp_digests(m, c)
    _record("F10b_source_drift", "[SOURCE_DRIFT]", m, c)

    # F10c: Detail product description under 30 words
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["product_description"]["text"] = "Short en-PH text."
    c["claims"][5]["body"] = "Short en-PH text."
    _restamp_digests(m, c)
    _record("F10c_short_detail_description", "[DESCRIPTION_TOO_SHORT]", m, c)

    # F10d: Missing inapplicability evidence on size_choice
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][8]["inapplicability_evidence"] = None
    _restamp_digests(m, c)
    _record("F10d_missing_inapplicability_evidence", "[INAPPLICABILITY_EVIDENCE]", m, c)

    # F11: External URL in manifest/claims
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["cover"]["sample_path"] = "https://example.invalid/ph-cover.png"
    _restamp_digests(m, c)
    _record("F11_external_url_in_manifest_or_claims", "[EXTERNAL_URL]", m, c)

    # F12a, F12b, F13, F14: Altered, swapped, and missing local static samples inside an isolated temp repo root
    with tempfile.TemporaryDirectory(prefix="m2a-faults-") as tmp_str:
        tmp_repo = _prepare_temp_repo(Path(tmp_str), M1A_MATRIX_PATH)
        fix_dir = tmp_repo / "tools" / "dt-client-poster-mvp" / "fixtures"
        orig_ph_bytes = (REPO_ROOT / "tools" / "dt-client-poster-mvp" / "fixtures" / "PH.png").read_bytes()

        # F12a: Altered sample bytes (same 100x80 dimensions, different SHA-256)
        (fix_dir / "PH.png").write_bytes(_make_minimal_png(100, 80, (12, 34, 56, 255)))
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        _restamp_digests(m, c)
        _record("F12a_altered_sample_bytes", "[SAMPLE_HASH_MISMATCH]", m, c, repo_root=tmp_repo)

        # Restore original PH.png before F12b so F12b varies ONLY declared dimensions in pure pixel isolation
        (fix_dir / "PH.png").write_bytes(orig_ph_bytes)

        # F12b: Altered sample pixel dimensions in pure isolation (approved 100x80 PH.png intact, declared pixels changed to 120x90)
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["sample_pixel_dimensions"] = [120, 90]
        _restamp_digests(m, c)
        _record(
            "F12b_altered_sample_dimensions_isolated",
            "[SAMPLE_PIXEL_MISMATCH]",
            m,
            c,
            repo_root=tmp_repo,
            exact_count=1,
        )

        # F13: Swapped sample asset (CN.png referenced under PH fixture key)
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["sample_path"] = "tools/dt-client-poster-mvp/fixtures/CN.png"
        _restamp_digests(m, c)
        _record("F13_swapped_sample_asset", "[SWAPPED_SAMPLE]", m, c, repo_root=tmp_repo)

        # F14: Missing referenced local static sample
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["sample_path"] = "tools/dt-client-poster-mvp/fixtures/does-not-exist-ph.png"
        _restamp_digests(m, c)
        _record("F14_missing_referenced_sample", "[SAMPLE_CHECK_FAILED]", m, c, repo_root=tmp_repo)

    # F15a: Unlicensed sample (missing fixture-use evidence ref)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["cover"]["fixture_use_evidence_ref"] = None
    _restamp_digests(m, c)
    _record("F15a_unlicensed_sample", "[UNLICENSED_SAMPLE]", m, c)

    # F15b: Non-null asset hash/pixel claim on specification_only asset
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][1]["sample_sha256"] = "a" * 64
    m["main_images"]["slots"][1]["sample_pixel_dimensions"] = [1600, 1600]
    _restamp_digests(m, c)
    _record("F15b_unprovided_asset_pixel_claim", "[UNPROVIDED_ASSET_CLAIM]", m, c)

    # F16: Contradictory generation flags (claiming one-click verified / receipt present on MANIFEST_SPEC_ONLY)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["creation_proof"]["generation_receipt_present"] = True
    m["creation_proof"]["one_click_creation_verified"] = True
    m["creation_proof"]["generation_receipt_sha256"] = "b" * 64
    m["creation_proof"]["main_bundle_sha256"] = "c" * 64
    _restamp_digests(m, c)
    _record("F16_contradictory_generation_flags", "[GENERATION_FLAG]", m, c)

    # F17a: Contradictory rights / upload / commercial signoff flags
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["governance_and_rights"]["rights_cleared"] = True
    m["governance_and_rights"]["upload_authorized"] = True
    m["governance_and_rights"]["commercial_signoff_claimed"] = True
    _restamp_digests(m, c)
    _record("F17a_contradictory_rights_flags", "[RIGHTS_FLAG]", m, c)

    # F17b: Contradictory HS clearance flag (HS-08 flipped True)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["governance_and_rights"]["hs_clearances"]["HS-08"] = True
    _restamp_digests(m, c)
    _record("F17b_contradictory_hs_clearance", "[HS_CLEARANCE]", m, c)

    # F18: Canonical digest tamper (field changed without matching canonical_payload_sha256)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][4]["copy"]["subtitle"] = "Tampered scene subtitle without restamp"
    _record("F18_canonical_digest_mismatch", "[DIGEST_MISMATCH]", m, c)

    # F19: COD conflated into local_returns / unknown module altered with affirmative promise
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][10]["conflates_cod_with_returns_or_warranty"] = True
    m["long_detail"]["modules"][10]["body"] = "COD orders include 7-day free returns"
    _restamp_digests(m, c)
    _record("F19_cod_conflated_in_returns", "[COD_SEPARATION]", m, c)

    # F20a-c: Isolated temp-dir cross-wave hygiene negative regressions (exact diagnostic matching)
    with tempfile.TemporaryDirectory(prefix="m2a-hygiene-faults-") as tmp_str:
        tmp_base = Path(tmp_str)

        d_unlisted_json = tmp_base / "unlisted_json"
        d_unlisted_json.mkdir()
        for fname in sorted(ALLOWED_M2_FIXTURE_FILES):
            (d_unlisted_json / fname).write_text("{}\n", encoding="utf-8")
        (d_unlisted_json / "rogue.json").write_text("{}\n", encoding="utf-8")
        h_errs = run_hygiene_checks(fixtures_dir=d_unlisted_json)
        exp_f20a = "[HYGIENE] fixtures/m2 contains unexpected files:"
        h_match = next((e for e in h_errs if exp_f20a in e), None)
        results.append({
            "fault_id": "F20a_hygiene_unlisted_json",
            "expected_code": exp_f20a,
            "detected": h_match is not None and len(h_errs) == 1,
            "error_count": len(h_errs),
            "matched_error": h_match,
        })

        # Place rogue.png in a nested subdir so ONLY the media-specific rglob check fires (never shadowed by top-level unexpected_files)
        d_unlisted_media = tmp_base / "unlisted_media"
        (d_unlisted_media / "nested").mkdir(parents=True)
        for fname in sorted(REQUIRED_M2A_FIXTURE_FILES):
            (d_unlisted_media / fname).write_text("{}\n", encoding="utf-8")
        (d_unlisted_media / "nested" / "rogue.png").write_bytes(_make_minimal_png(2, 2))
        h_errs = run_hygiene_checks(fixtures_dir=d_unlisted_media)
        exp_f20b = "[HYGIENE] forbidden media/font file in fixtures/m2:"
        h_match = next((e for e in h_errs if exp_f20b in e), None)
        results.append({
            "fault_id": "F20b_hygiene_unlisted_media",
            "expected_code": exp_f20b,
            "detected": h_match is not None and len(h_errs) == 1,
            "error_count": len(h_errs),
            "matched_error": h_match,
        })

        d_missing_req = tmp_base / "missing_required"
        d_missing_req.mkdir()
        (d_missing_req / "ph-manifest.json").write_text("{}\n", encoding="utf-8")
        h_errs = run_hygiene_checks(fixtures_dir=d_missing_req)
        exp_f20c = "[HYGIENE] fixtures/m2 missing required M2-A files:"
        h_match = next((e for e in h_errs if exp_f20c in e), None)
        results.append({
            "fault_id": "F20c_hygiene_missing_required",
            "expected_code": exp_f20c,
            "detected": h_match is not None and len(h_errs) == 1,
            "error_count": len(h_errs),
            "matched_error": h_match,
        })

    # F21a: Extra unapproved unit injected into manifest.allowed_units
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["allowed_units"].append("USD")
    _restamp_digests(m, c)
    _record("F21a_extra_unapproved_unit", "[UNIT_DRIFT]", m, c)

    # F21b: Duplicate unit injected into manifest.allowed_units
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["allowed_units"].append("cm")
    _restamp_digests(m, c)
    _record("F21b_duplicate_allowed_unit", "[UNIT_DRIFT]", m, c)

    # F22a: governance_and_rights.fixture_use_evidence_ref cleared
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["governance_and_rights"]["fixture_use_evidence_ref"] = None
    _restamp_digests(m, c)
    _record("F22a_gov_fixture_use_evidence_ref_cleared", "[UNLICENSED_SAMPLE]", m, c)

    # F22b: governance_and_rights.fixture_use_evidence_path mismatched from typed_sources
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["governance_and_rights"]["fixture_use_evidence_path"] = "tests/workbench/m1a_seller_facts_copy_matrix.json"
    _restamp_digests(m, c)
    _record("F22b_gov_fixture_use_evidence_path_mismatch", "[RIGHTS_FLAG]", m, c)

    # F22c: Supplied sample fixture_manifest_path mismatched from ev_meta ONLY (same parent dir -> 1 isolated diagnostic)
    with tempfile.TemporaryDirectory(prefix="m2a-fman-fault-") as tmp_str:
        tmp_repo = _prepare_temp_repo(Path(tmp_str), M1A_MATRIX_PATH)
        fix_dir = tmp_repo / "tools" / "dt-client-poster-mvp" / "fixtures"
        (fix_dir / "alt-manifest.json").write_bytes((fix_dir / "manifest.json").read_bytes())
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["fixture_manifest_path"] = "tools/dt-client-poster-mvp/fixtures/alt-manifest.json"
        _restamp_digests(m, c)
        _record(
            "F22c_asset_fixture_manifest_path_mismatch",
            "[UNLICENSED_SAMPLE] main_images.cover.fixture_manifest_path",
            m,
            c,
            repo_root=tmp_repo,
        )

        # F22e: Supplied sample parent dir mismatched from fixture manifest parent dir ONLY (1 isolated diagnostic)
        alt_dir = fix_dir / "alt"
        alt_dir.mkdir(parents=True, exist_ok=True)
        (alt_dir / "PH.png").write_bytes((fix_dir / "PH.png").read_bytes())
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["sample_path"] = "tools/dt-client-poster-mvp/fixtures/alt/PH.png"
        _restamp_digests(m, c)
        _record(
            "F22e_asset_sample_parent_dir_mismatch",
            "[UNLICENSED_SAMPLE] main_images.cover sample parent",
            m,
            c,
            repo_root=tmp_repo,
        )

    # F22d: specification_only asset carries non-null fixture_manifest_path / fixture_manifest_key
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][1]["fixture_manifest_path"] = "tools/dt-client-poster-mvp/fixtures/manifest.json"
    m["main_images"]["slots"][1]["fixture_manifest_key"] = "PH"
    _restamp_digests(m, c)
    _record("F22d_spec_only_non_null_fixture_manifest_binding", "[UNPROVIDED_ASSET_CLAIM]", m, c)

    # F23a: Typed module 'value' switched to status='unknown' while typed_facts.price.status == 'provided'
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    val_label, val_placeholder, _, _ = EXPECTED_PH_MODULES["value"]
    val_mod = m["long_detail"]["modules"][4]
    val_mod["status"] = "unknown"
    val_mod["title"] = val_label
    val_mod["body"] = val_placeholder
    val_mod["fact_ref"] = None
    val_mod["claim_ids"] = []
    val_mod["unknown_boundary_ref"] = "value"
    c["claims"] = [row for row in c["claims"] if row.get("claim_id") != "CLM-MOD-VALUE"]
    c["unknown_module_boundaries"]["value"] = {
        "status": "unknown",
        "expected_body": val_placeholder,
        "affirmative_promise_allowed": False,
    }
    _restamp_digests(m, c)
    _record("F23a_typed_value_module_switched_to_unknown", "[TYPED_PHP_PRICE]", m, c)

    # F23b: Typed module 'spec' switched to status='unknown' while typed_facts.dimensions.status == 'provided'
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    spec_label, spec_placeholder, _, _ = EXPECTED_PH_MODULES["spec"]
    spec_mod = m["long_detail"]["modules"][2]
    spec_mod["status"] = "unknown"
    spec_mod["title"] = spec_label
    spec_mod["body"] = spec_placeholder
    spec_mod["fact_ref"] = None
    spec_mod["claim_ids"] = []
    spec_mod["unknown_boundary_ref"] = "spec"
    c["claims"] = [row for row in c["claims"] if row.get("claim_id") != "CLM-MOD-SPEC"]
    c["unknown_module_boundaries"]["spec"] = {
        "status": "unknown",
        "expected_body": spec_placeholder,
        "affirmative_promise_allowed": False,
    }
    _restamp_digests(m, c)
    _record("F23b_typed_spec_module_switched_to_unknown", "[MODULE_SPEC]", m, c)

    # F23c: Boolean True supplied for main_images slot order == 1
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["order"] = True
    _restamp_digests(m, c)
    _record("F23c_bool_slot_order_rejected", "[MAIN_SLOT_ORDER]", m, c)

    # F23d: Boolean True supplied for long_detail module order == 1
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][0]["order"] = True
    _restamp_digests(m, c)
    _record("F23d_bool_module_order_rejected", "[MODULE_ORDER]", m, c)

    # F23e: Missing/None inline_currency_allowed on non-price claim rejected
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["claims"][0]["inline_currency_allowed"] = None
    _restamp_digests(m, c)
    _record("F23e_non_bool_inline_currency_rejected", "[INLINE_CURRENCY_OR_COPY]", m, c)

    # F24a-c: Type-sensitive identity comparison (boolean True != integer 1 in each revision field independently)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["m1a_matrix_pin"]["case_pin"]["seller_identity"]["sku_revision"] = True
    _restamp_digests(m, c)
    _record("F24a_bool_manifest_sku_revision_rejected", "[STALE_SKU] manifest seller_identity", m, c)

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["m1a_matrix_pin"]["seller_identity"]["sku_revision"] = True
    _restamp_digests(m, c)
    _record("F24b_bool_claims_sku_revision_rejected", "[STALE_SKU] claims seller_identity", m, c)

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["m1a_matrix_pin"]["case_pin"]["identity_mapping"]["mapping_revision"] = True
    _restamp_digests(m, c)
    _record("F24c_bool_manifest_mapping_revision_rejected", "[M1A_PIN] manifest identity_mapping", m, c)

    # F25a-b: Delivery positions vs ordered designs (wrong P01 occupancy; duplicated P05 slot at P02)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["delivery_positions"][0]["occupies_slot_position"] = "advantage"
    _restamp_digests(m, c)
    _record("F25a_wrong_p01_occupies_slot_position", "[MAIN_IMAGES] delivery_positions[0]", m, c)

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["delivery_positions"][1]["slot"] = "scene"
    _restamp_digests(m, c)
    _record("F25b_duplicate_p05_slot_at_p02", "[MAIN_IMAGES] delivery_positions[1]", m, c)

    # F26a-c: Fixture-use authorization binding in isolated disposable temp repo copies
    with tempfile.TemporaryDirectory(prefix="m2a-auth-faults-") as tmp_str:
        tmp_repo = _prepare_temp_repo(Path(tmp_str), M1A_MATRIX_PATH)
        fman_path = tmp_repo / "tools" / "dt-client-poster-mvp" / "fixtures" / "manifest.json"
        orig_fman = json.loads(fman_path.read_text(encoding="utf-8"))

        # F26a: Explicit denial containing substring "synthetic offline" with all PH bytes/names/hashes unchanged
        denied_fman = deepcopy(orig_fman)
        denied_fman["scope"] = "Synthetic offline use is prohibited"
        fman_path.write_text(json.dumps(denied_fman, indent=2) + "\n", encoding="utf-8")
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        _restamp_digests(m, c)
        _record(
            "F26a_fixture_manifest_explicit_denial",
            "[UNLICENSED_SAMPLE] main_images.cover fixture manifest scope does not match approved synthetic offline authorization",
            m,
            c,
            repo_root=tmp_repo,
        )

        # F26b: Missing scope key in local fixture manifest
        missing_scope_fman = deepcopy(orig_fman)
        del missing_scope_fman["scope"]
        fman_path.write_text(json.dumps(missing_scope_fman, indent=2) + "\n", encoding="utf-8")
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        _restamp_digests(m, c)
        _record(
            "F26b_fixture_manifest_missing_scope",
            "[UNLICENSED_SAMPLE] main_images.cover fixture manifest missing approved authorization scope",
            m,
            c,
            repo_root=tmp_repo,
        )

        # F26c: Tampered PH authorization record metadata (sku changed while bytes/hashes unchanged)
        tampered_ph_fman = deepcopy(orig_fman)
        tampered_ph_fman["PH"]["sku"] = "SIM-PH-UNAUTHORIZED"
        fman_path.write_text(json.dumps(tampered_ph_fman, indent=2) + "\n", encoding="utf-8")
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        _restamp_digests(m, c)
        _record(
            "F26c_fixture_manifest_ph_record_tampered",
            "[UNLICENSED_SAMPLE] main_images.cover fixture manifest PH record field 'sku'",
            m,
            c,
            repo_root=tmp_repo,
        )

    # F27a-h: Typed evidence consistency (wrong-but-listed source, cm price, wrong binding currency/unit, missing/non-bool resolution flag, dangling claim ID)
    # F27a: Wrong-but-listed source on CLM-MOD-VALUE (description ref used for price claim)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["claims"][10]["source_refs"] = ["SYN-SELLER-M2-DESC-PH-DESK-001"]
    _restamp_digests(m, c)
    _record("F27a_wrong_but_listed_claim_price_source", "[SOURCE_DRIFT] claim CLM-MOD-VALUE", m, c)

    # F27b: Synchronized wrong-but-listed source on price fact + value module + benefit binding + CLM-MOD-VALUE
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["typed_facts"]["price"]["source_ref"] = "SYN-SELLER-M2-DESC-PH-DESK-001"
    m["long_detail"]["modules"][4]["fact_ref"] = "SYN-SELLER-M2-DESC-PH-DESK-001"
    m["main_images"]["slots"][2]["typed_fact_binding"]["source_ref"] = "SYN-SELLER-M2-DESC-PH-DESK-001"
    c["claims"][10]["source_refs"] = ["SYN-SELLER-M2-DESC-PH-DESK-001"]
    _restamp_digests(m, c)
    _record("F27b_wrong_but_listed_manifest_price_source", "[SOURCE_DRIFT] long_detail.typed_facts.price.source_ref", m, c)

    # F27c: CLM-MOD-VALUE units changed to ["cm"] while PHP 199.00 stays unchanged
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["claims"][10]["units"] = ["cm"]
    _restamp_digests(m, c)
    _record("F27c_price_claim_cm_unit", "[UNIT_DRIFT] claim CLM-MOD-VALUE", m, c)

    # F27d: Wrong currency on slot 'benefit' typed_fact_binding
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][2]["typed_fact_binding"]["currency"] = "USD"
    _restamp_digests(m, c)
    _record("F27d_benefit_binding_wrong_currency", "[UNIT_DRIFT] slot 'benefit' typed_fact_binding.currency", m, c)

    # F27e: Wrong unit on slot 'proof' typed_fact_binding
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][3]["typed_fact_binding"]["unit"] = "mm"
    _restamp_digests(m, c)
    _record("F27e_proof_binding_wrong_unit", "[UNIT_DRIFT] slot 'proof' typed_fact_binding.unit", m, c)

    # F27f: Missing requires_m2i_resolution on CLM-MOD-VALUE
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    del c["claims"][10]["requires_m2i_resolution"]
    _restamp_digests(m, c)
    _record("F27f_missing_requires_m2i_resolution", "[RESOLUTION_FLAG] claim CLM-MOD-VALUE", m, c)

    # F27g: Non-boolean integer 0 in requires_m2i_resolution on CLM-SLOT-FEATURE
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["claims"][0]["requires_m2i_resolution"] = 0
    _restamp_digests(m, c)
    _record("F27g_non_bool_requires_m2i_resolution", "[RESOLUTION_FLAG] claim CLM-SLOT-FEATURE", m, c)

    # F27h: Dangling claim ID in manifest slot claim_ids
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["copy"]["claim_ids"].append("CLM-DANGLING-999")
    _restamp_digests(m, c)
    _record("F27h_dangling_claim_id_in_manifest", "[CLAIMS] dangling or unbacked claim_id", m, c)

    # F28a-d: Copy vs pinned facts and affirmative creation / verified-photo status (synchronized edits, unchanged flags)
    # F28a: Synchronized wrong compartment count ("4 Compartments | 1 Piece") with unchanged metadata/flags
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["copy"]["subtitle"] = "4 Compartments | 1 Piece"
    c["claims"][0]["body"] = "4 Compartments | 1 Piece"
    _restamp_digests(m, c)
    _record("F28a_sync_wrong_compartment_count", "[FACT_COPY_MISMATCH] slot.feature.subtitle", m, c)

    # F28b: Synchronized wrong dimension unit in visible copy ("24 × 16 × 9 mm") with units=["cm"] unchanged
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][3]["copy"]["title"] = "24 × 16 × 9 mm"
    m["main_images"]["slots"][3]["copy"]["subtitle"] = "Fixture dimensions: 24 × 16 × 9 mm."
    c["claims"][3]["title"] = "24 × 16 × 9 mm"
    c["claims"][3]["body"] = "Fixture dimensions: 24 × 16 × 9 mm."
    _restamp_digests(m, c)
    _record("F28b_sync_wrong_dimension_unit_in_copy", "[FACT_COPY_MISMATCH] slot.proof.title", m, c)

    # F28c: Synchronized affirmative creation text ("One-click creation verified") with flags still false
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["main_images"]["slots"][0]["copy"]["subtitle"] = "3 Compartments | 1 Piece. One-click creation verified"
    c["claims"][0]["body"] = m["main_images"]["slots"][0]["copy"]["subtitle"]
    _restamp_digests(m, c)
    _record("F28c_sync_affirmative_creation_text", "[CREATION_OR_PHOTO_ASSERTION] slot.feature.subtitle", m, c)

    # F28d: Synchronized verified front photograph assertion in description with flags still false
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["product_description"]["text"] = (
        m["long_detail"]["product_description"]["text"] + " Verified front photograph."
    )
    c["claims"][5]["body"] = m["long_detail"]["product_description"]["text"]
    _restamp_digests(m, c)
    _record(
        "F28d_sync_verified_front_photo_text",
        "[CREATION_OR_PHOTO_ASSERTION] long_detail.product_description.text",
        m,
        c,
    )

    # F29a-c: size_choice status enforcement & null inapplicability_evidence on provided/unknown modules
    # F29a: size_choice switched to status='provided' with inapplicability_evidence=None (claims untouched)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][8]["status"] = "provided"
    m["long_detail"]["modules"][8]["inapplicability_evidence"] = None
    _restamp_digests(m, c)
    _record(
        "F29a_size_choice_switched_to_provided",
        "[INAPPLICABILITY_EVIDENCE] module 'size_choice' must have status='not_applicable'",
        m,
        c,
    )

    # F29b: size_choice switched to status='unknown' with synced placeholder, claims, and unknown_module_boundaries
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    sc_label, sc_placeholder, _, _ = EXPECTED_PH_MODULES["size_choice"]
    sc_mod = m["long_detail"]["modules"][8]
    sc_mod["status"] = "unknown"
    sc_mod["title"] = sc_label
    sc_mod["body"] = sc_placeholder
    sc_mod["fact_ref"] = None
    sc_mod["claim_ids"] = []
    sc_mod["unknown_boundary_ref"] = "size_choice"
    sc_mod["inapplicability_evidence"] = None
    c["claims"] = [row for row in c["claims"] if row.get("claim_id") != "CLM-MOD-SIZE-CHOICE"]
    c["unknown_module_boundaries"]["size_choice"] = {
        "status": "unknown",
        "expected_body": sc_placeholder,
        "affirmative_promise_allowed": False,
    }
    _restamp_digests(m, c)
    _record(
        "F29b_size_choice_switched_to_unknown",
        "[INAPPLICABILITY_EVIDENCE] module 'size_choice' must have status='not_applicable'",
        m,
        c,
        exact_count=1,
    )

    # F29c: Non-null inapplicability_evidence injected on a provided module ('fit')
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][0]["inapplicability_evidence"] = {
        "statement": "1-year warranty. One-click creation verified."
    }
    _restamp_digests(m, c)
    _record(
        "F29c_non_null_inapplicability_evidence_on_provided",
        "[INAPPLICABILITY_EVIDENCE] provided module 'fit' must have inapplicability_evidence=None",
        m,
        c,
        exact_count=1,
    )

    # F30: Asset-level alternate fixture manifest ref pointing to alt/manifest.json + alt/PH.png (original PH bytes/record copied)
    with tempfile.TemporaryDirectory(prefix="m2a-alt-fman-fault-") as tmp_str:
        tmp_repo = _prepare_temp_repo(Path(tmp_str), M1A_MATRIX_PATH)
        fix_dir = tmp_repo / "tools" / "dt-client-poster-mvp" / "fixtures"
        alt_dir = fix_dir / "alt"
        alt_dir.mkdir(parents=True, exist_ok=True)
        (alt_dir / "PH.png").write_bytes((fix_dir / "PH.png").read_bytes())
        (alt_dir / "manifest.json").write_bytes((fix_dir / "manifest.json").read_bytes())

        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        alt_ev_meta = deepcopy(m["typed_source_references"]["SYN-SELLER-M2-VISUAL-FIXTURE-PH-001"])
        alt_ev_meta["local_fixture_manifest"] = "tools/dt-client-poster-mvp/fixtures/alt/manifest.json"
        m["typed_source_references"]["SYN-SELLER-M2-VISUAL-FIXTURE-ALT-001"] = alt_ev_meta
        m["main_images"]["cover"]["fixture_use_evidence_ref"] = "SYN-SELLER-M2-VISUAL-FIXTURE-ALT-001"
        m["main_images"]["cover"]["fixture_manifest_path"] = "tools/dt-client-poster-mvp/fixtures/alt/manifest.json"
        m["main_images"]["cover"]["sample_path"] = "tools/dt-client-poster-mvp/fixtures/alt/PH.png"
        _restamp_digests(m, c)
        _record(
            "F30_asset_alternate_fixture_manifest_ref",
            "[UNLICENSED_SAMPLE] main_images.cover evidence local_fixture_manifest",
            m,
            c,
            repo_root=tmp_repo,
            exact_count=1,
        )

    # F31a-b: COD-separation booleans in ph-claims.json unknown_module_boundaries flipped independently
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["unknown_module_boundaries"]["payment"]["distinct_from_returns_and_warranty"] = False
    _restamp_digests(m, c)
    _record(
        "F31a_claims_payment_distinct_from_returns_false",
        "[COD_SEPARATION] claims.unknown_module_boundaries.payment.distinct_from_returns_and_warranty",
        m,
        c,
        exact_count=1,
    )

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    c["unknown_module_boundaries"]["local_returns"]["distinct_from_cod"] = False
    _restamp_digests(m, c)
    _record(
        "F31b_claims_local_returns_distinct_from_cod_false",
        "[COD_SEPARATION] claims.unknown_module_boundaries.local_returns.distinct_from_cod",
        m,
        c,
        exact_count=1,
    )

    # F32a-b: Later seller-source origin provenance (changed price origin; missing description origin)
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["typed_source_references"]["SYN-SELLER-M2-PRICE-PH-DESK-001"]["origin"] = "competitor_price"
    _restamp_digests(m, c)
    _record(
        "F32a_changed_price_source_origin",
        "[SOURCE_DRIFT] typed_source_references['SYN-SELLER-M2-PRICE-PH-DESK-001'] origin 'competitor_price'",
        m,
        c,
    )

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    del m["typed_source_references"]["SYN-SELLER-M2-DESC-PH-DESK-001"]["origin"]
    _restamp_digests(m, c)
    _record(
        "F32b_missing_description_source_origin",
        "[SOURCE_DRIFT] typed_source_references['SYN-SELLER-M2-DESC-PH-DESK-001'] missing origin",
        m,
        c,
    )

    # F33a-b: Swapped COD vs returns unknown_boundary_ref with flags and wording unchanged
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][9]["unknown_boundary_ref"] = "returns"
    _restamp_digests(m, c)
    _record(
        "F33a_payment_unknown_boundary_ref_swapped_to_returns",
        "[COD_SEPARATION] module 'payment' unknown_boundary_ref 'returns' != 'cod'",
        m,
        c,
        exact_count=1,
    )

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["long_detail"]["modules"][10]["unknown_boundary_ref"] = "cod"
    _restamp_digests(m, c)
    _record(
        "F33b_local_returns_unknown_boundary_ref_swapped_to_cod",
        "[COD_SEPARATION] module 'local_returns' unknown_boundary_ref 'cod' != 'returns'",
        m,
        c,
        exact_count=1,
    )

    # F34a-b: Missing and expiry-time copied case_pin.as_of in manifest
    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    del m["m1a_matrix_pin"]["case_pin"]["as_of"]
    _restamp_digests(m, c)
    _record(
        "F34a_manifest_case_pin_missing_as_of",
        "[M1A_PIN] manifest case_pin.as_of None != pinned M1-A '2026-12-12T08:00:00+08:00'",
        m,
        c,
        exact_count=1,
    )

    m, c = deepcopy(base_manifest), deepcopy(base_claims)
    m["m1a_matrix_pin"]["case_pin"]["as_of"] = "2026-12-19T07:00:00+08:00"
    _restamp_digests(m, c)
    _record(
        "F34b_manifest_case_pin_expiry_as_of",
        "[M1A_PIN] manifest case_pin.as_of '2026-12-19T07:00:00+08:00' != pinned M1-A '2026-12-12T08:00:00+08:00'",
        m,
        c,
        exact_count=1,
    )

    # F35: Synchronized same-size (100x80) sample replacement at approved path in disposable copy
    with tempfile.TemporaryDirectory(prefix="m2a-sync-replace-fault-") as tmp_str:
        tmp_repo = _prepare_temp_repo(Path(tmp_str), M1A_MATRIX_PATH)
        fix_dir = tmp_repo / "tools" / "dt-client-poster-mvp" / "fixtures"
        rep_png = _make_minimal_png(100, 80, (30, 60, 90, 255))
        rep_sha = hashlib.sha256(rep_png).hexdigest()
        (fix_dir / "PH.png").write_bytes(rep_png)
        rep_fman = json.loads((fix_dir / "manifest.json").read_text(encoding="utf-8"))
        rep_fman["PH"]["sha256"] = rep_sha
        (fix_dir / "manifest.json").write_text(json.dumps(rep_fman, indent=2) + "\n", encoding="utf-8")

        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["main_images"]["cover"]["sample_sha256"] = rep_sha
        m["main_images"]["slots"][0]["sample_sha256"] = rep_sha
        m["long_detail"]["modules"][0]["sample_sha256"] = rep_sha
        _restamp_digests(m, c)
        _record(
            "F35_synchronized_same_size_sample_replacement",
            "[UNLICENSED_SAMPLE] main_images.cover fixture manifest PH record field 'sha256'",
            m,
            c,
            repo_root=tmp_repo,
        )

    # F36a-f: Unhashable JSON array/object values in typed_source_references loop (no TypeError)
    for fault_id, field_name, bad_val, expected_prefix in (
        (
            "F36a_unhashable_later_field_kind_list",
            "field_kind",
            [],
            "[SOURCE_DRIFT] typed_source_references['SYN-SELLER-M2-PRICE-PH-DESK-001'] unapproved later field_kind",
        ),
        (
            "F36b_unhashable_later_field_kind_dict",
            "field_kind",
            {},
            "[SOURCE_DRIFT] typed_source_references['SYN-SELLER-M2-PRICE-PH-DESK-001'] unapproved later field_kind",
        ),
        (
            "F36c_unhashable_source_kind_list",
            "source_kind",
            [],
            "[SOURCE_DRIFT] source 'SYN-SELLER-M2-PRICE-PH-DESK-001' has invalid source_kind",
        ),
        (
            "F36d_unhashable_source_kind_dict",
            "source_kind",
            {},
            "[SOURCE_DRIFT] source 'SYN-SELLER-M2-PRICE-PH-DESK-001' has invalid source_kind",
        ),
        (
            "F36e_unhashable_resolution_stage_list",
            "resolution_stage",
            [],
            "[SOURCE_DRIFT] source 'SYN-SELLER-M2-PRICE-PH-DESK-001' has invalid resolution_stage",
        ),
        (
            "F36f_unhashable_resolution_stage_dict",
            "resolution_stage",
            {},
            "[SOURCE_DRIFT] source 'SYN-SELLER-M2-PRICE-PH-DESK-001' has invalid resolution_stage",
        ),
    ):
        m, c = deepcopy(base_manifest), deepcopy(base_claims)
        m["typed_source_references"]["SYN-SELLER-M2-PRICE-PH-DESK-001"][field_name] = deepcopy(bad_val)
        _restamp_digests(m, c)
        _record(fault_id, expected_prefix, m, c)

    return results


def run_hygiene_five_file_tempdir_check() -> list[str]:
    """Verify all 5 §4-planned JSON fixtures pass run_hygiene_checks in an isolated temp dir."""
    with tempfile.TemporaryDirectory(prefix="m2a-hygiene-5file-") as tmp_str:
        five_dir = Path(tmp_str) / "m2"
        five_dir.mkdir()
        for fname in sorted(ALLOWED_M2_FIXTURE_FILES):
            (five_dir / fname).write_text("{}\n", encoding="utf-8")
        return run_hygiene_checks(fixtures_dir=five_dir)


def main() -> int:
    manifest = load_strict_json(MANIFEST_PATH)
    claims = load_strict_json(CLAIMS_PATH)
    m1a_matrix = load_strict_json(M1A_MATRIX_PATH)
    m1a_sha = file_sha256(M1A_MATRIX_PATH)

    hygiene_errors = run_hygiene_checks()
    hygiene_five_file_errors = run_hygiene_five_file_tempdir_check()
    intact_errors = validate_m2_bundle(
        manifest,
        claims,
        repo_root=REPO_ROOT,
        m1a_matrix=m1a_matrix,
        m1a_sha256=m1a_sha,
    )
    fault_results = run_seeded_fault_checks(manifest, claims, m1a_matrix, m1a_sha)
    detected_count = sum(1 for r in fault_results if r["detected"])
    all_faults_detected = detected_count == len(fault_results) and detected_count >= 12

    summary = {
        "slice_id": "M2-A",
        "manifest_path": "tests/workbench/fixtures/m2/ph-manifest.json",
        "manifest_file_sha256": file_sha256(MANIFEST_PATH),
        "manifest_canonical_sha256": manifest.get("canonical_payload_sha256"),
        "claims_path": "tests/workbench/fixtures/m2/ph-claims.json",
        "claims_file_sha256": file_sha256(CLAIMS_PATH),
        "claims_canonical_sha256": claims.get("canonical_payload_sha256"),
        "m1a_matrix_sha256": m1a_sha,
        "hygiene_pass": not hygiene_errors,
        "hygiene_errors": hygiene_errors,
        "hygiene_five_file_tempdir_pass": not hygiene_five_file_errors,
        "hygiene_five_file_tempdir_errors": hygiene_five_file_errors,
        "intact_pass": not intact_errors,
        "intact_errors": intact_errors,
        "seeded_faults_total": len(fault_results),
        "seeded_faults_detected": detected_count,
        "seeded_faults_pass": all_faults_detected,
        "seeded_faults": fault_results,
        "overall_pass": (
            (not hygiene_errors)
            and (not hygiene_five_file_errors)
            and (not intact_errors)
            and all_faults_detected
        ),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["overall_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
