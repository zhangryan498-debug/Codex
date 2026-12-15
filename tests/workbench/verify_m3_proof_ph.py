"""M3A-proof-ph Mode A offline verifier for actual TK/PH UI/replay exports.

Plan basis:
    work/2026-12-13/m3-plan/final-plan-r1.md
    (§3 R2-8, §4 L85-99, §5 L103-105 & L124, §6.2 L164, §6.5 L238-240, §7 L244-268, §8 L270-316)

Owner: Art Director (direct owner only; zero assistants; zero browser/media/font/gflow/ffmpeg/ASR/egress).

NON-SIGN-OFF NOTICE:
This verifier audits offline synthetic TK/PH export bundles (`PH.json` + `PH.txt`) in Mode A
(`--snapshots-dir`, `browser_invoked=false`) against `tests/workbench/fixtures/m3/proof-ph.json`
and approved upstream matrices (`tests/workbench/fixtures/m3/ph.json`,
`tests/workbench/m1a_seller_facts_copy_matrix.json`, and M2 PH fixtures).
It grants ZERO commercial sign-off and ZERO native-language (HS-08) sign-off.
HS-01 through HS-08 remain open; G-LIVE-01 through G-LIVE-07 remain closed.

Usage (from repo root or worktree root):
    python -B -X utf8 tests/workbench/verify_m3_proof_ph.py --snapshots-dir <dir>
    python -B -X utf8 tests/workbench/verify_m3_proof_ph.py --snapshots-dir <dir> --expected-head <40-hex-sha>
    python -B -X utf8 tests/workbench/verify_m3_proof_ph.py --snapshots-dir <dir> --expected-head <40-hex-sha> --json-out <file>
"""

from __future__ import annotations

import argparse
import ast
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import unicodedata

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
DEFAULT_SPEC_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m3" / "proof-ph.json"

PLAN_SHA256 = "940AE43E2DF91ED8697152A8991728B0CF4F26BD8D4EAAA561A8E4C95ED0FBD4"
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

FORBIDDEN_RUNTIME_IMPORTS = frozenset(
    {
        "urllib",
        "http",
        "requests",
        "httpx",
        "socket",
        "subprocess",
        "playwright",
        "selenium",
        "provider_google_flow",
        "PIL",
        "cv2",
        "moviepy",
        "imageio",
        "faster_whisper",
    }
)

EXTERNAL_URL_RE = re.compile(
    r"(?:https?://|ftp://|wss?://|file://|data:[a-z0-9.+-]+/|//[^\s/]+\.[^\s/]+)",
    re.IGNORECASE,
)

FOREIGN_LOCALE_RE = re.compile(
    r"(?:"
    r"\b(?:cny|rmb|yuan|renminbi|douyin|doudian|qianchuan|taobao|tmall|pinduoduo|pdd)\b|"
    r"\b(?:indonesia|idr|rupiah|tokopedia|bukalapak|bahasa\s+indonesia|id-id)\b|"
    r"\b(?:thailand|thb|baht|th-th)\b|"
    r"\b(?:vietnam|vnd|dong|vi-vn)\b|"
    r"\b(?:malaysia|myr|ringgit|ms-my)\b|"
    r"\b(?:singapore|sgd|usd|us\s*dollars?|zh-cn)\b|"
    r"\b(?:mainland\s+china|ships?\s+from\s+china)\b|"
    r"[¥￥$฿₫]|(?<![A-Za-z])(?:Rp|RM|S\$|US\$)\s*\d"
    r")",
    re.IGNORECASE,
)

MEDICAL_CLAIM_RE = re.compile(
    r"(?:"
    r"\bclinically\s+proven\b|\bmedical[\s-]*grade\b|\btherapeutic\b|"
    r"\bcures?\b|\bheals?\b|\brelieves?\s+(?:wrist|neck|back|shoulder)?\s*pain\b|"
    r"\b(?:wrist|neck|back|shoulder)\s+pain\s+relief\b|"
    r"\bprevents?\s+(?:disease|infection|carpal\s+tunnel|fatigue)\b|"
    r"\bantibacterial\b|\bantimicrobial\b|\bdoctor[\s-]*recommended\b|\borthopedic\b"
    r")",
    re.IGNORECASE,
)

WARRANTY_CLAIM_RE = re.compile(
    r"(?:"
    r"\b(?:1|one|2|two|3|three|5|five)[\s-]*year\s+warrant(?:y|ies)\b|"
    r"\blifetime\s+(?:warrant(?:y|ies)|guarantee|cover)\b|"
    r"\bmoney[\s-]*back\s+guarantee\b|\bfree\s+replacement\s+guaranteed\b|"
    r"\b(?:7|14|15|30|60|90)[\s-]*day\s+(?:free\s+)?returns?(?:\s+policy)?\b|"
    r"\bfree\s+returns?\b|\bno[\s-]*reason\s+returns?\b|\breturns?\s+accepted\s+anytime\b|"
    r"\bwarrant(?:y|ies)\b|\bguarantee(?:d|s)?\b"
    r")",
    re.IGNORECASE,
)

CERTIFICATION_CLAIM_RE = re.compile(
    r"(?:"
    r"\bfda\s*approved\b|\bdti\s*registered\b|\bps\s*mark(?:\s+certif\w*)?\b|"
    r"\bicc\s*certif\w*\b|\bbps\s*certif\w*\b|\bce\s*certif\w*\b|"
    r"\biso\s*\d+\s*certif\w*\b|\bhalal\s*certif\w*\b|\bcertif(?:ied|ication)\b"
    r")",
    re.IGNORECASE,
)

PUBLICATION_TEXT_RE = re.compile(
    r"(?:"
    r"\blisting\s+published\b|\bpublished\s+live\b|\blive\s+on\s+tiktok\b|"
    r"\bpublish(?:ing)?\s+approved\b|\bpublication\s+authorized\b|"
    r"\bplayable\s+mp4\b|\brendered\s+video\s+ready\b|\bsrt\s+exported\b|"
    r"\blive\s+performance\s+verified\b|\bcausal\s+(?:roi|lift)\s+proven\b"
    r")",
    re.IGNORECASE,
)

COMMERCIAL_TEXT_RE = re.compile(
    r"\bcommercial\s+sign[\s-]*off\s+(?:approved|granted|complete|verified|signed)\b",
    re.IGNORECASE,
)

NATIVE_TEXT_RE = re.compile(
    r"\bnative\s+(?:language\s+)?(?:review|sign[\s-]*off)\s+(?:verified|approved|passed|complete|granted)\b",
    re.IGNORECASE,
)

RELEASE_TEXT_RE = re.compile(
    r"\bHS-0[1-8]\s+(?:approved|cleared|closed|passed|signed[\s-]*off|verified)\b",
    re.IGNORECASE,
)


def _strict_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def _forbid_float(token: str) -> Any:
    raise ValueError(f"float forbidden in canonical M3 JSON: {token!r}")


def _reject_floats(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        raise ValueError(f"float forbidden in canonical M3 JSON at {path}: {obj!r}")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _reject_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            _reject_floats(v, f"{path}[{idx}]")


def semantic_json_bytes(obj: Any) -> bytes:
    _reject_floats(obj)
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def semantic_sha256(obj: Any, *, exclude_key: str | None = None) -> str:
    if exclude_key is not None and isinstance(obj, dict):
        payload = {k: v for k, v in obj.items() if k != exclude_key}
    else:
        payload = obj
    return hashlib.sha256(semantic_json_bytes(payload)).hexdigest()


def backend_encode(obj: Any) -> bytes:
    _reject_floats(obj)
    return (
        json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")


def backend_hash(obj: Any, *, exclude_key: str | None = None) -> str:
    if exclude_key is not None and isinstance(obj, dict):
        payload = {k: v for k, v in obj.items() if k != exclude_key}
    else:
        payload = obj
    return hashlib.sha256(backend_encode(payload)).hexdigest()


def file_sha256_upper(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _is_exact_int(value: Any) -> bool:
    return type(value) is int


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _exact_json_equal(a: Any, b: Any) -> bool:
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


def _is_valid_offset_timestamp(value: Any) -> bool:
    if type(value) is not str or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.utcoffset() == timedelta(hours=8) and parsed.isoformat() == value


def _is_reparse_or_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        reparse_flag = getattr(st, "st_file_attributes", 0) & 0x400
        return bool(reparse_flag)
    except OSError:
        return False


def _resolve_git_head(repo_root: Path) -> str:
    """Resolve current Git HEAD SHA-1 without invoking subprocess."""
    dot_git = repo_root / ".git"
    if dot_git.is_file():
        line = dot_git.read_text(encoding="utf-8").strip()
        if not line.startswith("gitdir:"):
            raise ValueError(f"invalid .git file format at {dot_git}")
        git_dir = Path(line.split(":", 1)[1].strip())
        if not git_dir.is_absolute():
            git_dir = (repo_root / git_dir).resolve()
    elif dot_git.is_dir():
        git_dir = dot_git
    else:
        raise ValueError(f"cannot locate .git directory from {repo_root}")

    commondir_file = git_dir / "commondir"
    if commondir_file.is_file():
        common_rel = commondir_file.read_text(encoding="utf-8").strip()
        common_dir = (git_dir / common_rel).resolve()
    else:
        common_dir = git_dir

    head_text = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    if HEX40_RE.fullmatch(head_text):
        return head_text
    if head_text.startswith("ref:"):
        ref_name = head_text.split(":", 1)[1].strip()
        for base in (git_dir, common_dir):
            ref_path = base / ref_name
            if ref_path.is_file():
                oid = ref_path.read_text(encoding="utf-8").strip()
                if HEX40_RE.fullmatch(oid):
                    return oid
        packed = common_dir / "packed-refs"
        if packed.is_file():
            for ln in packed.read_text(encoding="utf-8").splitlines():
                if not ln or ln.startswith(("#", "^")):
                    continue
                parts = ln.split()
                if len(parts) >= 2 and parts[1] == ref_name and HEX40_RE.fullmatch(parts[0]):
                    return parts[0]
    raise ValueError(f"could not resolve HEAD SHA-1 from {git_dir}")


def _load_strict_json_bytes(raw: bytes, label: str) -> tuple[Any, list[dict[str, str]]]:
    diags: list[dict[str, str]] = []
    if raw.startswith(b"\xef\xbb\xbf"):
        diags.append({"code": "format", "path": label, "detail": "UTF-8 BOM forbidden"})
    if b"\r" in raw:
        diags.append({"code": "format", "path": label, "detail": "CR byte forbidden (LF only)"})
    if not raw.endswith(b"\n"):
        diags.append({"code": "format", "path": label, "detail": "trailing LF required"})
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        diags.append({"code": "format", "path": label, "detail": f"invalid UTF-8: {exc}"})
        return None, diags
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_strict_pairs_hook,
            parse_float=_forbid_float,
        )
    except ValueError as exc:
        msg = str(exc)
        code = "duplicate_export" if "duplicate JSON key" in msg else "format"
        diags.append({"code": code, "path": label, "detail": msg})
        return None, diags
    return parsed, diags


def _load_strict_json_file(path: Path) -> Any:
    raw = path.read_bytes()
    parsed, diags = _load_strict_json_bytes(raw, str(path))
    if diags:
        raise ValueError(f"strict JSON load failed for {path}: {diags}")
    if not isinstance(parsed, dict):
        raise ValueError(f"expected JSON object in {path}")
    return parsed


def _has_han(text: str) -> bool:
    if HAN_RE.search(text):
        return True
    return any("CJK" in unicodedata.name(ch, "") for ch in text)


def _add_diag(diags: list[dict[str, str]], code: str, path: str, detail: str) -> None:
    diags.append({"code": code, "path": path, "detail": detail})


def _diff_json(a: Any, b: Any, path: str = "") -> list[dict[str, Any]]:
    if _exact_json_equal(a, b):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        diffs: list[dict[str, Any]] = []
        for k in sorted(set(a.keys()) | set(b.keys())):
            child = f"{path}.{k}" if path else k
            if k not in a:
                diffs.append({"path": child, "before": "<ABSENT>", "after": b[k]})
            elif k not in b:
                diffs.append({"path": child, "before": a[k], "after": "<ABSENT>"})
            else:
                diffs.extend(_diff_json(a[k], b[k], child))
        return diffs
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        diffs = []
        for idx, (x, y) in enumerate(zip(a, b)):
            diffs.extend(_diff_json(x, y, f"{path}[{idx}]"))
        return diffs
    return [{"path": path or "$", "before": a, "after": b}]


def _scan_content_text(diags: list[dict[str, str]], path: str, text: str) -> None:
    """Scan en-PH seller, script, and outcome text for forbidden locale/claims."""
    if _has_han(text) or FOREIGN_LOCALE_RE.search(text):
        _add_diag(diags, "locale", path, f"foreign or non-en-PH language/market marker in {text!r}")
    if EXTERNAL_URL_RE.search(text):
        _add_diag(diags, "publication", path, f"external URL forbidden in offline copy: {text!r}")
    if MEDICAL_CLAIM_RE.search(text):
        _add_diag(diags, "medical", path, f"forbidden medical promise in {text!r}")
    if WARRANTY_CLAIM_RE.search(text):
        _add_diag(diags, "warranty", path, f"unsupported warranty/return guarantee claim in {text!r}")
    if CERTIFICATION_CLAIM_RE.search(text):
        _add_diag(diags, "certification", path, f"unsupported certification claim in {text!r}")
    if PUBLICATION_TEXT_RE.search(text):
        _add_diag(diags, "publication", path, f"false publication/playable/live claim in {text!r}")
    if COMMERCIAL_TEXT_RE.search(text):
        _add_diag(diags, "commercial", path, f"false commercial sign-off claim in {text!r}")
    if NATIVE_TEXT_RE.search(text):
        _add_diag(diags, "native", path, f"false native sign-off claim in {text!r}")
    if RELEASE_TEXT_RE.search(text):
        _add_diag(diags, "release", path, f"false HS release-gate closure claim in {text!r}")


def _check_ast_self_safety(script_path: Path) -> list[str]:
    tree = ast.parse(script_path.read_text(encoding="utf-8"), filename=str(script_path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod in FORBIDDEN_RUNTIME_IMPORTS:
                    hits.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_mod = node.module.split(".", 1)[0]
                if root_mod in FORBIDDEN_RUNTIME_IMPORTS:
                    hits.append(f"from {node.module} import ...")
    return hits


def _load_upstream_matrices(spec: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    matrices: dict[str, dict[str, Any]] = {}
    hashes: dict[str, str] = {}
    for key, pin in spec["upstream_matrices"].items():
        path = REPO_ROOT / pin["path"]
        if not path.is_file():
            raise ValueError(f"missing upstream matrix {key}: {path}")
        actual = file_sha256_upper(path)
        expected = pin["sha256"].upper()
        if actual != expected:
            raise ValueError(
                f"upstream matrix {key} SHA-256 mismatch: expected {expected}, got {actual}"
            )
        matrices[key] = _load_strict_json_file(path)
        hashes[key] = actual
    return matrices, hashes


def _load_export_bundle_from_dir(
    snapshots_dir: Path,
    spec: dict[str, Any],
    expected_head: str,
) -> tuple[dict[str, Any] | None, str | None, list[dict[str, str]], dict[str, Any]]:
    """Fail-closed Mode A intake of PH.json and PH.txt from snapshots_dir."""
    diags: list[dict[str, str]] = []
    meta: dict[str, Any] = {
        "snapshots_dir": str(snapshots_dir),
        "expected_head": expected_head,
    }

    if not snapshots_dir.exists() or not snapshots_dir.is_dir() or _is_reparse_or_link(snapshots_dir):
        _add_diag(
            diags,
            "missing_export",
            str(snapshots_dir),
            "snapshots directory missing, non-directory, or reparse/symlink",
        )
        return None, None, diags, meta

    ec = spec["export_contract"]
    json_name = ec["json_filename"]
    text_name = ec["text_filename"]
    dup_prefix = ec["duplicate_prefix"].lower()

    entries = sorted(snapshots_dir.iterdir(), key=lambda p: p.name.lower())
    ph_candidates = [
        p
        for p in entries
        if p.name.lower().startswith(dup_prefix)
        and (
            p.suffix.lower() in {".json", ".txt", ".bak"}
            or ".json" in p.name.lower()
            or ".txt" in p.name.lower()
        )
    ]
    exact_allowed = {json_name, text_name}
    extra_ph = [p.name for p in ph_candidates if p.name not in exact_allowed]
    if extra_ph:
        _add_diag(
            diags,
            "duplicate_export",
            str(snapshots_dir),
            f"duplicate or ambiguous PH export files found: {extra_ph}",
        )

    json_path = snapshots_dir / json_name
    txt_path = snapshots_dir / text_name

    if not json_path.is_file() or _is_reparse_or_link(json_path):
        _add_diag(diags, "missing_export", str(json_path), f"missing or linked {json_name}")
    if not txt_path.is_file() or _is_reparse_or_link(txt_path):
        _add_diag(diags, "missing_export", str(txt_path), f"missing or linked {text_name}")

    if any(d["code"] == "missing_export" for d in diags):
        return None, None, diags, meta

    json_raw = json_path.read_bytes()
    txt_raw = txt_path.read_bytes()
    json_sha = hashlib.sha256(json_raw).hexdigest().upper()
    txt_sha = hashlib.sha256(txt_raw).hexdigest().upper()
    meta["ph_json_sha256"] = json_sha
    meta["ph_json_bytes"] = len(json_raw)
    meta["ph_txt_sha256"] = txt_sha
    meta["ph_txt_bytes"] = len(txt_raw)

    ph_doc, json_fmt_diags = _load_strict_json_bytes(json_raw, json_name)
    diags.extend(json_fmt_diags)

    if txt_raw.startswith(b"\xef\xbb\xbf"):
        _add_diag(diags, "format", text_name, "UTF-8 BOM forbidden")
    if b"\r" in txt_raw:
        _add_diag(diags, "format", text_name, "CR byte forbidden (LF only)")
    if not txt_raw.endswith(b"\n"):
        _add_diag(diags, "format", text_name, "trailing LF required")
    try:
        ph_txt = txt_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _add_diag(diags, "format", text_name, f"invalid UTF-8: {exc}")
        ph_txt = None

    # Optional sibling seal/receipt freshness cross-checks (fail closed on mismatch).
    receipt_path = snapshots_dir / "receipt.json"
    if receipt_path.is_file() and not _is_reparse_or_link(receipt_path):
        rec_doc, rec_diags = _load_strict_json_bytes(receipt_path.read_bytes(), "receipt.json")
        if rec_diags or not isinstance(rec_doc, dict):
            _add_diag(diags, "stale_export", "receipt.json", "unreadable sibling receipt.json")
        else:
            rec_head = rec_doc.get("commit_head")
            if isinstance(ph_doc, dict) and rec_head != ph_doc.get("commit_head"):
                _add_diag(
                    diags,
                    "stale_export",
                    "receipt.json.commit_head",
                    f"sibling receipt commit_head {rec_head!r} != PH.json commit_head {ph_doc.get('commit_head')!r}",
                )
            rec_exports = rec_doc.get("exports")
            if isinstance(rec_exports, dict):
                exp_json_sha = rec_exports.get(json_name)
                if isinstance(exp_json_sha, str) and exp_json_sha.upper() != json_sha:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"receipt.json.exports.{json_name}",
                        f"receipt SHA-256 {exp_json_sha.upper()} != actual {json_sha}",
                    )
                exp_txt_sha = rec_exports.get(text_name)
                if isinstance(exp_txt_sha, str) and exp_txt_sha.upper() != txt_sha:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"receipt.json.exports.{text_name}",
                        f"receipt SHA-256 {exp_txt_sha.upper()} != actual {txt_sha}",
                    )

    sums_path = snapshots_dir / "SHA256SUMS.txt"
    if sums_path.is_file() and not _is_reparse_or_link(sums_path):
        seen_names: set[str] = set()
        for ln in sums_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            parts = ln.split(None, 1)
            if len(parts) != 2:
                continue
            digest, rel = parts[0].upper(), parts[1].lstrip("*")
            if rel in seen_names:
                _add_diag(diags, "duplicate_export", "SHA256SUMS.txt", f"duplicate entry {rel!r}")
            seen_names.add(rel)
            if rel == json_name and digest != json_sha:
                _add_diag(
                    diags,
                    "stale_export",
                    f"SHA256SUMS.txt:{json_name}",
                    f"manifest SHA-256 {digest} != actual {json_sha}",
                )
            if rel == text_name and digest != txt_sha:
                _add_diag(
                    diags,
                    "stale_export",
                    f"SHA256SUMS.txt:{text_name}",
                    f"manifest SHA-256 {digest} != actual {txt_sha}",
                )

    if not isinstance(ph_doc, dict) or ph_txt is None:
        return None, ph_txt, diags, meta

    return ph_doc, ph_txt, diags, meta


def audit_ph_export(
    ph_doc: dict[str, Any],
    ph_txt: str,
    spec: dict[str, Any],
    matrices: dict[str, dict[str, Any]],
    expected_head: str,
) -> list[dict[str, str]]:
    """Audit PH.json and PH.txt against proof-ph.json and approved upstream matrices."""
    diags: list[dict[str, str]] = []
    ec = spec["export_contract"]
    gc = spec["governance_contract"]
    cp = spec["chrome_vs_content_paths"]
    sc = spec["seller_contract"]
    cc = spec["content_contract"]

    # 1. Top-level keys & commit head pin
    req_keys = set(ec["required_top_keys"])
    actual_keys = set(ph_doc.keys())
    if actual_keys != req_keys:
        missing = sorted(req_keys - actual_keys)
        extra = sorted(actual_keys - req_keys)
        _add_diag(diags, "format", "$", f"top-level key mismatch: missing={missing} extra={extra}")

    doc_head = ph_doc.get("commit_head")
    if not isinstance(doc_head, str) or not HEX40_RE.fullmatch(doc_head):
        _add_diag(diags, "wrong_head", "$.commit_head", f"invalid commit_head: {doc_head!r}")
    elif doc_head != expected_head:
        _add_diag(
            diags,
            "wrong_head",
            "$.commit_head",
            f"PH.json commit_head {doc_head} != expected_head {expected_head}",
        )

    doc_tree = ph_doc.get("tree")
    if not isinstance(doc_tree, str) or not HEX40_RE.fullmatch(doc_tree):
        _add_diag(diags, "wrong_head", "$.tree", f"invalid tree SHA-1: {doc_tree!r}")

    # 2. Site profile, unit, locale, channels
    for field_name, exp_val in (
        ("line", ec["line"]),
        ("platform", ec["platform"]),
        ("zone", ec["zone"]),
        ("rate", ec["rate"]),
    ):
        if ph_doc.get(field_name) != exp_val:
            _add_diag(
                diags,
                "site",
                f"$.{field_name}",
                f"expected {exp_val!r}, got {ph_doc.get(field_name)!r}",
            )

    if ph_doc.get("settlement") != ec["settlement"]:
        _add_diag(
            diags,
            "site",
            "$.settlement",
            f"expected {ec['settlement']!r}, got {ph_doc.get('settlement')!r}",
        )
    if ph_doc.get("channels") != ec["channels"]:
        _add_diag(
            diags,
            "site",
            "$.channels",
            f"expected {ec['channels']!r}, got {ph_doc.get('channels')!r}",
        )

    if ph_doc.get("unit") != ec["unit"]:
        _add_diag(
            diags,
            "unit",
            "$.unit",
            f"expected {ec['unit']!r}, got {ph_doc.get('unit')!r}",
        )

    if ph_doc.get("locale") != ec["locale"]:
        _add_diag(
            diags,
            "locale",
            "$.locale",
            f"expected {ec['locale']!r}, got {ph_doc.get('locale')!r}",
        )
    if ph_doc.get("reviewPending") != ec["review_pending"]:
        _add_diag(
            diags,
            "locale",
            "$.reviewPending",
            f"expected {ec['review_pending']!r}, got {ph_doc.get('reviewPending')!r}",
        )

    # 3. Governance, simulation, sign-offs, HS-01..HS-08, non-execution flags (§8 L284)
    if ph_doc.get("scope") != gc["scope"]:
        _add_diag(diags, "simulation", "$.scope", f"expected {gc['scope']!r}, got {ph_doc.get('scope')!r}")
    if ph_doc.get("simulated_only") is not True:
        _add_diag(
            diags,
            "simulation",
            "$.simulated_only",
            f"expected True, got {ph_doc.get('simulated_only')!r}",
        )

    if ph_doc.get("commercial_signoff") is not False:
        _add_diag(
            diags,
            "commercial",
            "$.commercial_signoff",
            f"expected False, got {ph_doc.get('commercial_signoff')!r}",
        )
    if ph_doc.get("native_language_hs08_signoff") is not False:
        _add_diag(
            diags,
            "native",
            "$.native_language_hs08_signoff",
            f"expected False, got {ph_doc.get('native_language_hs08_signoff')!r}",
        )

    holds = ph_doc.get("holds")
    expected_holds = {gate: "open" for gate in gc["hs_open"]}
    if not isinstance(holds, dict) or holds != expected_holds:
        _add_diag(
            diags,
            "release",
            "$.holds",
            f"all HS-01..HS-08 must remain 'open'; got {holds!r}",
        )

    for flag in gc["required_false_flags"]:
        if flag in ("commercial_signoff", "native_language_hs08_signoff"):
            continue
        if ph_doc.get(flag) is not False:
            _add_diag(
                diags,
                "publication",
                f"$.{flag}",
                f"non-execution flag must be False, got {ph_doc.get(flag)!r}",
            )

    # 4. Chrome vs seller/script/outcome explicit path separation
    if ph_doc.get("paths") != cp["expected_paths"]:
        _add_diag(
            diags,
            "chrome_separation",
            "$.paths",
            f"expected {cp['expected_paths']!r}, got {ph_doc.get('paths')!r}",
        )
    if ph_doc.get("chrome") != cp["chrome"]:
        _add_diag(
            diags,
            "chrome_separation",
            "$.chrome",
            f"expected {cp['chrome']!r}, got {ph_doc.get('chrome')!r}",
        )

    # 5. Seller identity, accepted listing receipt pin, M1A & M2 PH matrix alignment
    m3_copy = matrices["m3_copy_ph"]
    m1a = matrices["m1a_seller_facts_copy_matrix"]
    m2_manifest = matrices["m2_ph_manifest"]
    m2_policies = matrices["m2_ph_policies"]
    m2_seller = matrices["m2_seller"]

    expected_seller_id = sc["seller_identity"]
    # Cross-check spec seller identity against upstream matrices
    assert m3_copy["case_pin"]["seller_identity"] == expected_seller_id
    assert m2_seller["seller_identity"] == expected_seller_id
    assert m1a["case_pin"]["seller_identity"] == expected_seller_id

    seller = ph_doc.get("seller")
    receipt_raw_sha: str | None = None
    draft_sha_from_binding: str | None = None
    if not isinstance(seller, dict):
        _add_diag(diags, "identity", "$.seller", "seller section must be an object")
    else:
        actual_sid = seller.get("seller_identity")
        if not isinstance(actual_sid, dict):
            _add_diag(diags, "identity", "$.seller.seller_identity", "missing seller_identity")
        else:
            if actual_sid.get("site") != expected_seller_id["site"]:
                _add_diag(
                    diags,
                    "site",
                    "$.seller.seller_identity.site",
                    f"expected {expected_seller_id['site']!r}, got {actual_sid.get('site')!r}",
                )
            for k in ("workspace_id", "seller_shop", "product_id", "sku_id", "sku_revision"):
                if actual_sid.get(k) != expected_seller_id[k]:
                    _add_diag(
                        diags,
                        "identity",
                        f"$.seller.seller_identity.{k}",
                        f"expected {expected_seller_id[k]!r}, got {actual_sid.get(k)!r}",
                    )

        if seller.get("price_cents") != sc["price_cents"]:
            _add_diag(
                diags,
                "unit",
                "$.seller.price_cents",
                f"expected {sc['price_cents']!r}, got {seller.get('price_cents')!r}",
            )
        if seller.get("stock") != sc["stock"]:
            _add_diag(
                diags,
                "seller_mismatch",
                "$.seller.stock",
                f"expected {sc['stock']!r}, got {seller.get('stock')!r}",
            )
        if seller.get("currency") != sc["currency"]:
            _add_diag(
                diags,
                "unit",
                "$.seller.currency",
                f"expected {sc['currency']!r}, got {seller.get('currency')!r}",
            )
        if not _is_valid_offset_timestamp(seller.get("recorded_at")) or seller.get("recorded_at") != sc["recorded_at"]:
            _add_diag(
                diags,
                "stale_export",
                "$.seller.recorded_at",
                f"expected {sc['recorded_at']!r}, got {seller.get('recorded_at')!r}",
            )

        receipt = seller.get("receipt")
        if not isinstance(receipt, dict):
            _add_diag(diags, "missing_ref", "$.seller.receipt", "missing accepted listing receipt")
        else:
            re_exp = sc["receipt_expectations"]
            if receipt.get("outcome") != re_exp["outcome"]:
                _add_diag(
                    diags,
                    "seller_mismatch",
                    "$.seller.receipt.outcome",
                    f"expected {re_exp['outcome']!r}, got {receipt.get('outcome')!r}",
                )
            if receipt.get("completion") != re_exp["completion"]:
                _add_diag(
                    diags,
                    "seller_mismatch",
                    "$.seller.receipt.completion",
                    f"expected {re_exp['completion']!r}, got {receipt.get('completion')!r}",
                )
            if receipt.get("mode") != re_exp["mode"]:
                _add_diag(
                    diags,
                    "simulation",
                    "$.seller.receipt.mode",
                    f"expected {re_exp['mode']!r}, got {receipt.get('mode')!r}",
                )
            if receipt.get("receipt_kind") != re_exp["receipt_kind"]:
                _add_diag(
                    diags,
                    "simulation",
                    "$.seller.receipt.receipt_kind",
                    f"expected {re_exp['receipt_kind']!r}, got {receipt.get('receipt_kind')!r}",
                )
            if receipt.get("simulated_only") is not True:
                _add_diag(diags, "simulation", "$.seller.receipt.simulated_only", "expected True")
            for rf in re_exp["false_flags"]:
                if receipt.get(rf) is not False:
                    code = "native" if rf == "native_review_verified" else "publication"
                    _add_diag(diags, code, f"$.seller.receipt.{rf}", f"expected False, got {receipt.get(rf)!r}")

            # Verify receipt and envelope raw/internal SHA-256 digests
            receipt_raw_sha = seller.get("receipt_raw_sha256")
            if not isinstance(receipt_raw_sha, str) or not HEX64_RE.fullmatch(receipt_raw_sha):
                _add_diag(diags, "missing_ref", "$.seller.receipt_raw_sha256", "missing/invalid receipt_raw_sha256")
            elif hashlib.sha256(backend_encode(receipt)).hexdigest() != receipt_raw_sha:
                _add_diag(
                    diags,
                    "stale_export",
                    "$.seller.receipt_raw_sha256",
                    "receipt_raw_sha256 does not match canonical encoded seller.receipt",
                )

            if receipt.get("receipt_sha256") != backend_hash(receipt, exclude_key="receipt_sha256"):
                _add_diag(
                    diags,
                    "stale_export",
                    "$.seller.receipt.receipt_sha256",
                    "receipt.receipt_sha256 digest mismatch",
                )

            env = receipt.get("envelope")
            if not isinstance(env, dict):
                _add_diag(diags, "missing_ref", "$.seller.receipt.envelope", "missing receipt envelope")
            else:
                env_raw_sha = seller.get("envelope_raw_sha256")
                if env_raw_sha != hashlib.sha256(backend_encode(env)).hexdigest():
                    _add_diag(
                        diags,
                        "stale_export",
                        "$.seller.envelope_raw_sha256",
                        "envelope_raw_sha256 does not match canonical encoded envelope",
                    )
                if env.get("envelope_id") != seller.get("envelope_id"):
                    _add_diag(diags, "identity", "$.seller.envelope_id", "envelope_id mismatch")
                if env.get("simulated_only") is not True or env.get("mode") != "offline":
                    _add_diag(diags, "simulation", "$.seller.receipt.envelope", "envelope must be offline simulated_only")
                for rf in re_exp["false_flags"]:
                    if env.get(rf) is not False:
                        code = "native" if rf == "native_review_verified" else "publication"
                        _add_diag(diags, code, f"$.seller.receipt.envelope.{rf}", "expected False")

                payload = env.get("payload")
                if isinstance(payload, dict):
                    if env.get("payload_sha256") != backend_hash(payload):
                        _add_diag(diags, "stale_export", "$.seller.receipt.envelope.payload_sha256", "payload_sha256 mismatch")
                    binding = payload.get("binding")
                    if isinstance(binding, dict):
                        draft_sha_from_binding = binding.get("draft_sha256")
                        if binding.get("loop_product_id") != sc["loop_product_id"]:
                            _add_diag(diags, "identity", "$.seller.receipt.envelope.payload.binding.loop_product_id", "loop_product_id mismatch")
                        if binding.get("reuse_allowed") is not True or binding.get("draft_state") != re_exp["draft_state"]:
                            _add_diag(diags, "seller_mismatch", "$.seller.receipt.envelope.payload.binding", "listing binding must be CURRENT and reuse_allowed=true")
                        b_sid = binding.get("seller_identity")
                        if not isinstance(b_sid, dict) or b_sid != expected_seller_id:
                            if isinstance(b_sid, dict) and b_sid.get("site") != expected_seller_id["site"]:
                                _add_diag(diags, "site", "$.seller.receipt.envelope.payload.binding.seller_identity.site", "binding site mismatch")
                            else:
                                _add_diag(diags, "identity", "$.seller.receipt.envelope.payload.binding.seller_identity", "binding seller_identity mismatch")

            # Audit seller.receipt.fields (2.1, 2.2, 2.3, 2.4)
            fields = receipt.get("fields")
            if not isinstance(fields, list) or not fields:
                _add_diag(diags, "missing_ref", "$.seller.receipt.fields", "seller receipt fields missing")
            else:
                seen_fpaths: set[str] = set()
                field_by_path: dict[str, dict[str, Any]] = {}
                for idx, item in enumerate(fields):
                    if not isinstance(item, dict):
                        _add_diag(diags, "format", f"$.seller.receipt.fields[{idx}]", "field entry must be object")
                        continue
                    fp = item.get("path")
                    if not _is_non_empty_str(fp):
                        _add_diag(diags, "format", f"$.seller.receipt.fields[{idx}].path", "missing field path")
                        continue
                    if fp in seen_fpaths:
                        _add_diag(diags, "duplicate_export", f"$.seller.receipt.fields[{idx}].path", f"duplicate field path {fp!r}")
                        continue
                    seen_fpaths.add(fp)
                    field_by_path[fp] = item

                    if not _is_non_empty_str(item.get("source")):
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp}].source", "missing source reference")
                    if item.get("status") != "MATCH":
                        _add_diag(diags, "seller_mismatch", f"$.seller.receipt.fields[{fp}].status", f"expected MATCH, got {item.get('status')!r}")
                    if not _exact_json_equal(item.get("proposed"), item.get("returned")):
                        _add_diag(diags, "seller_mismatch", f"$.seller.receipt.fields[{fp}]", "proposed != returned")

                # 2.1 checks against M2 seller + M2 manifest
                for fp, exp_unit in sc["expected_2_1_units"].items():
                    fobj = field_by_path.get(fp)
                    if fobj is None:
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp}]", "missing 2.1 field")
                        continue
                    if fobj.get("unit") != exp_unit:
                        _add_diag(diags, "unit", f"$.seller.receipt.fields[{fp}].unit", f"expected {exp_unit!r}, got {fobj.get('unit')!r}")

                m2_vals = m2_seller["values"]
                if field_by_path.get("2.1.title", {}).get("returned") != " | ".join(m2_vals["title_terms"]):
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.title]", "title mismatch vs M2 seller title_terms")
                if field_by_path.get("2.1.description", {}).get("returned") != m2_manifest["long_detail"]["product_description"]["text"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.description]", "description mismatch vs M2 manifest")
                if field_by_path.get("2.1.dimensions_cm", {}).get("returned") != m2_vals["dimensions_cm"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.dimensions_cm]", "dimensions mismatch")
                if field_by_path.get("2.1.package_weight_g", {}).get("returned") != m2_vals["package_weight_g"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.package_weight_g]", "package_weight_g mismatch")
                if field_by_path.get("2.1.brand_status", {}).get("returned") != m2_vals["brand_status"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.brand_status]", "brand_status mismatch")
                if field_by_path.get("2.1.category_id", {}).get("returned") != m2_vals["category_id"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.category_id]", "category_id mismatch")

                # Null-preserved unknowns in 2.1 (never coerced to 0 / false / string)
                pkg_dims = field_by_path.get("2.1.packaged_dimensions_cm", {}).get("returned")
                if pkg_dims is not None:
                    _add_diag(diags, "unknown", "$.seller.receipt.fields[2.1.packaged_dimensions_cm]", f"unknown packaged_dimensions_cm must stay null, got {pkg_dims!r}")
                pfacts = field_by_path.get("2.1.policy_facts", {}).get("returned")
                if not isinstance(pfacts, dict) or pfacts != {"certification": None, "cod": None, "delivery": None, "returns": None}:
                    _add_diag(diags, "unknown", "$.seller.receipt.fields[2.1.policy_facts]", f"2.1.policy_facts unknowns must all stay null, got {pfacts!r}")

                # Scan 2.1 text fields for en-PH & forbidden claims
                for text_fp in ("2.1.title", "2.1.description", "2.1.brand_status"):
                    val = field_by_path.get(text_fp, {}).get("returned")
                    if isinstance(val, str):
                        _scan_content_text(diags, f"$.seller.receipt.fields[{text_fp}]", val)
                for list_fp in ("2.1.search_terms", "2.1.hashtags"):
                    vals = field_by_path.get(list_fp, {}).get("returned")
                    if isinstance(vals, list):
                        for item_idx, item_str in enumerate(vals):
                            if isinstance(item_str, str):
                                _scan_content_text(diags, f"$.seller.receipt.fields[{list_fp}][{item_idx}]", item_str)

                # 2.3 selected SKU row check
                sku_exp = sc["selected_sku_2_3_expectations"]
                sel_row_prefix = None
                for fp, fobj in field_by_path.items():
                    if fp.startswith("2.3.rows.") and fp.endswith(".seller_identity"):
                        ret_sid = fobj.get("returned")
                        if isinstance(ret_sid, dict) and ret_sid.get("sku_id") == expected_seller_id["sku_id"]:
                            sel_row_prefix = fp[: -len(".seller_identity")]
                            break
                if sel_row_prefix is None:
                    _add_diag(diags, "identity", "$.seller.receipt.fields[2.3.rows]", "selected PH seller SKU row not found")
                else:
                    row_checks = [
                        (".currency", sku_exp["currency"], None, "unit"),
                        (".price_cents", sku_exp["price_cents"], sku_exp["price_unit"], "unit"),
                        (".floor_cents", sku_exp["floor_cents"], sku_exp["price_unit"], "unit"),
                        (".lower_bound_cents", sku_exp["lower_bound_cents"], sku_exp["price_unit"], "unit"),
                        (".stock", sku_exp["stock"], sku_exp["stock_unit"], "unit"),
                        (".package_weight_g", sku_exp["package_weight_g"], sku_exp["weight_unit"], "unit"),
                        (".dimensions_cm", sku_exp["dimensions_cm"], sku_exp["dimensions_unit"], "unit"),
                    ]
                    for suffix, exp_v, exp_u, code in row_checks:
                        rfobj = field_by_path.get(sel_row_prefix + suffix)
                        if rfobj is None:
                            _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{sel_row_prefix + suffix}]", "missing 2.3 field")
                        else:
                            if rfobj.get("unit") != exp_u:
                                _add_diag(diags, "unit", f"$.seller.receipt.fields[{sel_row_prefix + suffix}].unit", f"expected {exp_u!r}, got {rfobj.get('unit')!r}")
                            if not _exact_json_equal(rfobj.get("returned"), exp_v):
                                _add_diag(diags, code, f"$.seller.receipt.fields[{sel_row_prefix + suffix}]", f"expected {exp_v!r}, got {rfobj.get('returned')!r}")
                    row_pdims = field_by_path.get(sel_row_prefix + ".packaged_dimensions_cm")
                    if row_pdims is None or row_pdims.get("returned") is not None:
                        _add_diag(
                            diags,
                            "unknown",
                            f"$.seller.receipt.fields[{sel_row_prefix}.packaged_dimensions_cm]",
                            "selected SKU packaged_dimensions_cm must remain null",
                        )

                # 2.4 policy slots verified strictly against tests/workbench/fixtures/m2/ph-policies.json
                policy_set = next(
                    (
                        ps
                        for ps in m2_policies.get("policy_sets", [])
                        if isinstance(ps, dict)
                        and ps.get("site") == expected_seller_id["site"]
                        and ps.get("shop") == expected_seller_id["seller_shop"]
                        and ps.get("category") == m2_vals["category_id"]
                    ),
                    {},
                )
                policy_slots_map = policy_set.get("slots", {})
                for pfp in sc["expected_2_4_slots"]:
                    slot_name = pfp.split(".", 2)[2]
                    fobj = field_by_path.get(pfp)
                    if fobj is None:
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{pfp}]", "missing 2.4 policy slot")
                        continue
                    ret_val = fobj.get("returned")
                    slot_def = policy_slots_map.get(slot_name, {})
                    if not isinstance(ret_val, dict):
                        _add_diag(diags, "seller_mismatch", f"$.seller.receipt.fields[{pfp}]", "2.4 returned value must be object")
                        continue
                    if slot_name == "category_certification":
                        if ret_val.get("terms") is not None:
                            _add_diag(diags, "unknown", f"$.seller.receipt.fields[{pfp}].terms", "category_certification terms must be null")
                        inapp = slot_def.get("inapplicability")
                        valid_inapps = (
                            {(inapp["id"], inapp["version"])}
                            if isinstance(inapp, dict) and "id" in inapp and "version" in inapp
                            else set()
                        )
                        sel = ret_val.get("selection", {})
                        iref = sel.get("inapplicability_ref") if isinstance(sel, dict) else None
                        if not isinstance(iref, dict) or (iref.get("id"), iref.get("version")) not in valid_inapps:
                            _add_diag(diags, "certification", f"$.seller.receipt.fields[{pfp}]", f"unapproved certification selection: {ret_val!r}")
                    else:
                        choices = slot_def.get("choices", [])
                        choice_by_key = {(c["id"], c["version"]): c.get("terms") for c in choices if isinstance(c, dict)}
                        sel = ret_val.get("selection")
                        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
                        if key not in choice_by_key or not _exact_json_equal(ret_val.get("terms"), choice_by_key[key]):
                            fault_code = "warranty" if slot_name == "warranty_policy" else "seller_mismatch"
                            _add_diag(diags, fault_code, f"$.seller.receipt.fields[{pfp}]", f"policy selection/terms mismatch vs ph-policies.json: {ret_val!r}")

    # 6. Packages (V1 / V2), timing, hooks, single cited edit, V1 citation
    packages = ph_doc.get("packages")
    pkg_by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(packages, list) or len(packages) != cc["package_count"]:
        _add_diag(diags, "hook_attribution", "$.packages", f"expected {cc['package_count']} canonical packages")
    else:
        for idx, pkg in enumerate(packages):
            ppath = f"$.packages[{idx}]"
            if not isinstance(pkg, dict):
                _add_diag(diags, "format", ppath, "package must be object")
                continue
            creative = pkg.get("creative")
            if not isinstance(creative, dict):
                _add_diag(diags, "format", f"{ppath}.creative", "missing creative object")
                continue
            pid = creative.get("package_id")
            if not _is_non_empty_str(pid):
                _add_diag(diags, "format", f"{ppath}.creative.package_id", "missing package_id")
                continue
            if pid in pkg_by_id:
                _add_diag(diags, "duplicate_export", f"{ppath}.creative.package_id", f"duplicate package_id {pid!r}")
                continue
            pkg_by_id[pid] = pkg

            # Recompute package semantic SHA-256
            exp_pkg_sha = semantic_sha256(pkg, exclude_key="sha256")
            if pkg.get("sha256") != exp_pkg_sha:
                _add_diag(diags, "stale_export", f"{ppath}.sha256", f"package sha256 mismatch: {pkg.get('sha256')} != {exp_pkg_sha}")

            if receipt_raw_sha and pkg.get("listing_sha256") != receipt_raw_sha:
                _add_diag(diags, "missing_ref", f"{ppath}.listing_sha256", "package listing_sha256 does not pin accepted listing receipt")
            if draft_sha_from_binding and pkg.get("draft_sha256") != draft_sha_from_binding:
                _add_diag(diags, "missing_ref", f"{ppath}.draft_sha256", "package draft_sha256 does not pin binding draft")
            if not isinstance(pkg.get("scope_pin"), str) or not HEX64_RE.fullmatch(pkg["scope_pin"]):
                _add_diag(diags, "missing_ref", f"{ppath}.scope_pin", "invalid scope_pin")

            if creative.get("basis") != cc["basis"]:
                _add_diag(diags, "simulation", f"{ppath}.creative.basis", f"expected {cc['basis']!r}")
            if creative.get("synthetic_material") is not True:
                _add_diag(diags, "simulation", f"{ppath}.creative.synthetic_material", "expected True")
            if creative.get("rights") != cc["rights"]:
                _add_diag(diags, "publication", f"{ppath}.creative.rights", f"expected {cc['rights']!r}")
            if creative.get("locale") != cc["locale"]:
                _add_diag(diags, "locale", f"{ppath}.creative.locale", f"expected {cc['locale']!r}, got {creative.get('locale')!r}")

            dur = creative.get("duration_ms")
            if not _is_exact_int(dur) or not (cc["duration_min_ms"] <= dur <= cc["duration_max_ms"]) or dur != cc["duration_ms"]:
                _add_diag(diags, "timing", f"{ppath}.creative.duration_ms", f"expected {cc['duration_ms']}, got {dur!r}")

            sfacts = creative.get("seller_facts")
            if sfacts != cc["expected_seller_facts"]:
                _add_diag(diags, "seller_mismatch", f"{ppath}.creative.seller_facts", f"seller_facts mismatch: {sfacts!r}")
            elif isinstance(sfacts, dict):
                for fk, fv in sfacts.items():
                    if isinstance(fv, str):
                        _scan_content_text(diags, f"{ppath}.creative.seller_facts.{fk}", fv)

            # Hooks (3 candidates, each with fact_ref and clean en-PH copy)
            hooks = creative.get("hooks")
            if not isinstance(hooks, dict) or sorted(hooks.keys()) != sorted(cc["hook_ids"]):
                _add_diag(diags, "hook_attribution", f"{ppath}.creative.hooks", f"expected hooks {cc['hook_ids']}")
            else:
                for hid, hobj in hooks.items():
                    hpath = f"{ppath}.creative.hooks.{hid}"
                    if not isinstance(hobj, dict):
                        _add_diag(diags, "format", hpath, "hook must be object")
                        continue
                    fref = hobj.get("fact_ref")
                    if not _is_non_empty_str(fref) or (isinstance(sfacts, dict) and fref not in sfacts):
                        _add_diag(diags, "missing_ref", f"{hpath}.fact_ref", f"missing or unknown fact_ref {fref!r}")
                    htext = hobj.get("text")
                    if not _is_non_empty_str(htext):
                        _add_diag(diags, "format", f"{hpath}.text", "hook text must be non-empty string")
                    else:
                        _scan_content_text(diags, f"{hpath}.text", htext)

            sel_hid = creative.get("selected_hook_id")
            exp_sel = cc["expected_selected_hooks"].get(pid)
            if sel_hid != exp_sel:
                _add_diag(diags, "hook_attribution", f"{ppath}.creative.selected_hook_id", f"expected {exp_sel!r}, got {sel_hid!r}")

            # Storyboard contiguous [0, duration_ms) timing & content scan
            sb = creative.get("storyboard")
            if not isinstance(sb, list) or len(sb) != len(cc["expected_shots"]):
                _add_diag(diags, "timing", f"{ppath}.creative.storyboard", "expected 2 contiguous storyboard shots")
            else:
                prev_end = 0
                seen_sids: set[str] = set()
                for sidx, shot in enumerate(sb):
                    spath = f"{ppath}.creative.storyboard[{sidx}]"
                    if not isinstance(shot, dict):
                        _add_diag(diags, "timing", spath, "shot must be object")
                        continue
                    sid = shot.get("shot_id")
                    if not _is_non_empty_str(sid) or sid in seen_sids:
                        _add_diag(diags, "timing", f"{spath}.shot_id", f"invalid or duplicate shot_id {sid!r}")
                    else:
                        seen_sids.add(sid)
                    fms, tms = shot.get("from_ms"), shot.get("to_ms")
                    if not (_is_exact_int(fms) and _is_exact_int(tms)) or fms < 0 or tms <= fms:
                        _add_diag(diags, "timing", spath, f"invalid shot interval [{fms!r}, {tms!r})")
                    else:
                        if fms != prev_end:
                            _add_diag(diags, "timing", spath, f"non-contiguous shot start {fms} != prior end {prev_end}")
                        prev_end = tms
                    sfref = shot.get("fact_ref")
                    if not _is_non_empty_str(sfref) or (isinstance(sfacts, dict) and sfref not in sfacts):
                        _add_diag(diags, "missing_ref", f"{spath}.fact_ref", f"missing or unknown fact_ref {sfref!r}")
                    for tkey in ("spoken_line", "caption", "visual_direction", "direction"):
                        tval = shot.get(tkey)
                        if not _is_non_empty_str(tval):
                            _add_diag(diags, "format", f"{spath}.{tkey}", "must be non-empty string")
                        else:
                            _scan_content_text(diags, f"{spath}.{tkey}", tval)
                if _is_exact_int(dur) and prev_end != dur:
                    _add_diag(diags, "timing", f"{ppath}.creative.storyboard", f"storyboard ends at {prev_end} != duration_ms {dur}")

            # Script aligned with storyboard
            script = creative.get("script")
            if not isinstance(script, list) or (isinstance(sb, list) and len(script) != len(sb)):
                _add_diag(diags, "format", f"{ppath}.creative.script", "script must match storyboard shot count")
            elif isinstance(sb, list):
                for sidx, (sc_row, sb_row) in enumerate(zip(script, sb)):
                    scpath = f"{ppath}.creative.script[{sidx}]"
                    if not isinstance(sc_row, dict):
                        _add_diag(diags, "format", scpath, "script row must be object")
                        continue
                    for k in ("shot_id", "fact_ref", "spoken_line", "caption"):
                        if sc_row.get(k) != sb_row.get(k):
                            code = "missing_ref" if k == "fact_ref" else "format"
                            _add_diag(diags, code, f"{scpath}.{k}", f"script.{k} != storyboard.{k}")
                    for tkey in ("spoken_line", "caption"):
                        if isinstance(sc_row.get(tkey), str):
                            _scan_content_text(diags, f"{scpath}.{tkey}", sc_row[tkey])

    # 7. Observations (independent obs-1 & obs-2, bounds, comparable basis, comparison)
    observations = ph_doc.get("observations")
    obs_by_id: dict[str, dict[str, Any]] = {}
    oc = cc["observation_contract"]
    if not isinstance(observations, list) or len(observations) != oc["count"]:
        _add_diag(diags, "missing_ref", "$.observations", f"expected {oc['count']} observations")
    else:
        for idx, owrap in enumerate(observations):
            opath = f"$.observations[{idx}]"
            if not isinstance(owrap, dict):
                _add_diag(diags, "format", opath, "observation entry must be object")
                continue
            oid = owrap.get("observation_id")
            if not _is_non_empty_str(oid):
                _add_diag(diags, "missing_ref", f"{opath}.observation_id", "missing observation_id")
                continue
            if oid in obs_by_id:
                _add_diag(diags, "duplicate_export", f"{opath}.observation_id", f"duplicate observation_id {oid!r}")
                continue
            obs_by_id[oid] = owrap

            if not isinstance(owrap.get("evidence_sha256"), str) or not HEX64_RE.fullmatch(owrap["evidence_sha256"]):
                _add_diag(diags, "missing_ref", f"{opath}.evidence_sha256", "missing/invalid evidence_sha256")
            osrefs = owrap.get("source_refs")
            if not isinstance(osrefs, list) or not osrefs:
                _add_diag(diags, "missing_ref", f"{opath}.source_refs", "missing observation source_refs")
            else:
                expected_ref = ["content_observation", oid, owrap.get("evidence_sha256")]
                if expected_ref not in osrefs:
                    _add_diag(diags, "missing_ref", f"{opath}.source_refs", "observation source_refs missing self evidence ref")

            anchor = owrap.get("anchor")
            if not isinstance(anchor, dict):
                _add_diag(diags, "missing_ref", f"{opath}.anchor", "missing observation anchor")
            else:
                if anchor.get("rule") != oc["expected_rule"]:
                    _add_diag(diags, "stale_export", f"{opath}.anchor.rule", f"unexpected rule {anchor.get('rule')!r}")
                if anchor.get("cutoff") != oc["expected_cutoff"]:
                    _add_diag(diags, "stale_export", f"{opath}.anchor.cutoff", f"unexpected cutoff {anchor.get('cutoff')!r}")
                if receipt_raw_sha and anchor.get("listing_sha256") != receipt_raw_sha:
                    _add_diag(diags, "missing_ref", f"{opath}.anchor.listing_sha256", "observation anchor listing_sha256 mismatch")
                if draft_sha_from_binding and anchor.get("draft_sha256") != draft_sha_from_binding:
                    _add_diag(diags, "missing_ref", f"{opath}.anchor.draft_sha256", "observation anchor draft_sha256 mismatch")

            obs = owrap.get("observation")
            if not isinstance(obs, dict):
                _add_diag(diags, "format", f"{opath}.observation", "missing observation body")
                continue
            exp_ver = oc["expected_versions"].get(oid)
            if obs.get("version_id") != exp_ver:
                _add_diag(diags, "hook_attribution", f"{opath}.observation.version_id", f"expected {exp_ver!r}, got {obs.get('version_id')!r}")
            if exp_ver in pkg_by_id and obs.get("version_sha256") != pkg_by_id[exp_ver].get("sha256"):
                _add_diag(diags, "stale_export", f"{opath}.observation.version_sha256", "observation version_sha256 != package sha256")
            if obs.get("sample_id") != oc["expected_samples"].get(oid):
                _add_diag(diags, "hook_attribution", f"{opath}.observation.sample_id", "unexpected sample_id")
            if obs.get("basis") != oc["expected_basis"]:
                _add_diag(diags, "unknown", f"{opath}.observation.basis", f"expected comparable basis {oc['expected_basis']!r}")
            note = obs.get("note")
            if not _is_non_empty_str(note):
                _add_diag(diags, "format", f"{opath}.observation.note", "missing observation note")
            else:
                _scan_content_text(diags, f"{opath}.observation.note", note)

            pts = obs.get("points")
            if not isinstance(pts, list) or not pts:
                _add_diag(diags, "timing", f"{opath}.observation.points", "missing observation points")
            else:
                offsets: list[int] = []
                for pidx, pt in enumerate(pts):
                    ptpath = f"{opath}.observation.points[{pidx}]"
                    off, ret, vws = pt.get("offset_ms"), pt.get("retained"), pt.get("viewers")
                    if not (_is_exact_int(off) and _is_exact_int(ret) and _is_exact_int(vws)):
                        _add_diag(diags, "timing", ptpath, "offset_ms, retained, viewers must be exact integers")
                        continue
                    if not (0 <= off < cc["duration_ms"]):
                        _add_diag(diags, "timing", f"{ptpath}.offset_ms", f"offset_ms {off} out of [0, {cc['duration_ms']})")
                    if not (vws > 0 and 0 <= ret <= vws):
                        _add_diag(diags, "unknown", ptpath, f"invalid retention bounds retained={ret} viewers={vws}")
                    offsets.append(off)
                if offsets != oc["expected_offsets_ms"]:
                    _add_diag(diags, "timing", f"{opath}.observation.points", f"expected offsets {oc['expected_offsets_ms']}, got {offsets}")

        # Independent sample IDs & comparison parity
        if "obs-1" in obs_by_id and "obs-2" in obs_by_id:
            o1 = obs_by_id["obs-1"]
            o2 = obs_by_id["obs-2"]
            if o1.get("observation", {}).get("sample_id") == o2.get("observation", {}).get("sample_id"):
                _add_diag(diags, "duplicate_export", "$.observations", "obs-1 and obs-2 must have distinct independent sample_ids")
            if o1.get("comparison") is not None:
                _add_diag(diags, "unknown", "$.observations[obs-1].comparison", "first observation comparison must be null")
            comp = o2.get("comparison")
            if not isinstance(comp, dict) or comp.get("status") != oc["final_comparison_status"] or comp.get("basis") != oc["expected_basis"]:
                _add_diag(diags, "unknown", "$.observations[obs-2].comparison", "second observation must have COMPARED same-window comparison")
            else:
                p1 = o1.get("observation", {}).get("points", [])
                p2 = o2.get("observation", {}).get("points", [])
                expected_cpts = [
                    {
                        "offset_ms": a["offset_ms"],
                        "v1_retained": a["retained"],
                        "v1_viewers": a["viewers"],
                        "v2_retained": b["retained"],
                        "v2_viewers": b["viewers"],
                    }
                    for a, b in zip(p1, p2)
                ]
                if comp.get("points") != expected_cpts:
                    _add_diag(diags, "unknown", "$.observations[obs-2].comparison.points", "comparison points mismatch independent observations")

    # 8. V1 vs V2 single-edit diff & citation integrity
    if "v1" in pkg_by_id and "v2" in pkg_by_id:
        v1 = pkg_by_id["v1"]
        v2 = pkg_by_id["v2"]
        if v1.get("citation") is not None:
            _add_diag(diags, "hook_attribution", "$.packages[v1].citation", "V1 must not carry a citation")

        c1 = {k: v for k, v in v1.get("creative", {}).items() if k != "package_id"}
        c2 = {k: v for k, v in v2.get("creative", {}).items() if k != "package_id"}
        diffs = _diff_json(c1, c2)
        cit_exp = cc["v2_citation_contract"]
        expected_diff = [
            {
                "path": cit_exp["field_path"],
                "before": cit_exp["before"],
                "after": cit_exp["after"],
            }
        ]
        if diffs != expected_diff:
            _add_diag(
                diags,
                "hook_attribution",
                "$.packages[v2].creative",
                f"V1->V2 creative diff must be single hook change {expected_diff!r}, got {diffs!r}",
            )

        cit = v2.get("citation")
        if not isinstance(cit, dict):
            _add_diag(diags, "hook_attribution", "$.packages[v2].citation", "V2 citation missing")
        else:
            factor = cit.get("factor")
            change = cit.get("change")
            if not isinstance(factor, dict) or not isinstance(change, dict):
                _add_diag(diags, "hook_attribution", "$.packages[v2].citation", "citation must contain factor and change objects")
            else:
                if cit.get("factor_id") != cit_exp["factor_id"] or cit.get("change_id") != cit_exp["change_id"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation", "unexpected factor_id or change_id")
                if factor.get("category") not in cc["allowed_factor_categories"] or factor.get("category") != cit_exp["factor_category"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.category", f"invalid factor category {factor.get('category')!r}")
                if factor.get("version_id") != cit_exp["source_version_id"] or factor.get("version_sha256") != v1.get("sha256"):
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.version", "factor must cite V1 id and sha256")
                if factor.get("shot_id") != cit_exp["shot_id"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.shot_id", "factor shot_id mismatch")
                if factor.get("observation_id") != cit_exp["observation_id"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.observation_id", "factor observation_id mismatch")
                o1_sha = obs_by_id.get("obs-1", {}).get("evidence_sha256")
                if not o1_sha or factor.get("evidence_sha256") != o1_sha:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.evidence_sha256", "factor evidence_sha256 must match obs-1")
                if factor.get("signal") != cit_exp["signal"] or factor.get("limitation") != cit_exp["limitation"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor", "factor signal/limitation mismatch")
                if isinstance(factor.get("note"), str):
                    _scan_content_text(diags, "$.packages[v2].citation.factor.note", factor["note"])
                else:
                    _add_diag(diags, "format", "$.packages[v2].citation.factor.note", "factor note missing")

                # Factor [from_ms, to_ms) must be nonempty and inside bound shot
                v1_shots = {s.get("shot_id"): s for s in v1.get("creative", {}).get("storyboard", []) if isinstance(s, dict)}
                bound_shot = v1_shots.get(factor.get("shot_id"))
                ffm, ftm = factor.get("from_ms"), factor.get("to_ms")
                if (
                    not isinstance(bound_shot, dict)
                    or not (_is_exact_int(ffm) and _is_exact_int(ftm))
                    or not (_is_exact_int(bound_shot.get("from_ms")) and _is_exact_int(bound_shot.get("to_ms")))
                    or not (bound_shot["from_ms"] <= ffm < ftm <= bound_shot["to_ms"])
                ):
                    _add_diag(
                        diags,
                        "timing",
                        "$.packages[v2].citation.factor",
                        f"factor interval [{ffm!r}, {ftm!r}) must be nonempty inside bound shot {bound_shot!r}",
                    )

                if (
                    change.get("version_id") != cit_exp["source_version_id"]
                    or change.get("version_sha256") != v1.get("sha256")
                    or change.get("factor_id") != cit.get("factor_id")
                    or change.get("factor_sha256") != cit.get("factor_sha256")
                    or change.get("shot_id") != cit_exp["shot_id"]
                    or change.get("field_path") != cit_exp["field_path"]
                    or change.get("before") != cit_exp["before"]
                    or change.get("after") != cit_exp["after"]
                    or change.get("rationale") != cit_exp["rationale"]
                ):
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.change", "change attribution fields mismatch")

    # 9. source_refs completeness & linkage
    srefs = ph_doc.get("source_refs")
    if not isinstance(srefs, list) or not srefs:
        _add_diag(diags, "missing_ref", "$.source_refs", "top-level source_refs missing")
    else:
        seen_sr: set[tuple[str, str]] = set()
        sr_map: dict[tuple[str, str], str] = {}
        for idx, sr in enumerate(srefs):
            if not (isinstance(sr, list) and len(sr) == 3 and all(_is_non_empty_str(x) for x in sr) and HEX64_RE.fullmatch(sr[2])):
                _add_diag(diags, "missing_ref", f"$.source_refs[{idx}]", f"malformed source_ref entry {sr!r}")
                continue
            key = (sr[0], sr[1])
            if key in seen_sr:
                _add_diag(diags, "duplicate_export", f"$.source_refs[{idx}]", f"duplicate source_ref {key!r}")
            seen_sr.add(key)
            sr_map[key] = sr[2]

        for req_pair in (
            ("content_package", "v1"),
            ("content_observation", "obs-1"),
            ("content_factor", "factor"),
            ("content_change", "change"),
            ("content_package", "v2"),
            ("content_observation", "obs-2"),
        ):
            if req_pair not in sr_map:
                _add_diag(diags, "missing_ref", "$.source_refs", f"missing required source_ref {req_pair!r}")

        if "v2" in pkg_by_id and isinstance(pkg_by_id["v2"].get("citation"), dict):
            cit = pkg_by_id["v2"]["citation"]
            if ("content_factor", "factor") in sr_map and sr_map[("content_factor", "factor")] != cit.get("factor_sha256"):
                _add_diag(diags, "hook_attribution", "$.source_refs[content_factor:factor]", "factor_sha256 mismatch")
            if ("content_change", "change") in sr_map and sr_map[("content_change", "change")] != cit.get("change_sha256"):
                _add_diag(diags, "hook_attribution", "$.source_refs[content_change:change]", "change_sha256 mismatch")
        for oid in ("obs-1", "obs-2"):
            if oid in obs_by_id and ("content_observation", oid) in sr_map:
                if sr_map[("content_observation", oid)] != obs_by_id[oid].get("evidence_sha256"):
                    _add_diag(diags, "missing_ref", f"$.source_refs[content_observation:{oid}]", "observation evidence_sha256 mismatch")

    # 10. Visible text parity (PH.txt vs PH.json steps[].visible + commit_head) & chrome/content line audit
    steps = ph_doc.get("steps")
    tp = ec["text_parity"]
    if not isinstance(steps, list) or not steps:
        _add_diag(diags, "format", "$.steps", "steps must be a non-empty list")
    else:
        txt_lines = ph_txt.splitlines()
        if not txt_lines or not txt_lines[0].startswith(tp["header_prefix"]):
            _add_diag(diags, "wrong_head", "PH.txt:1", "PH.txt missing commit_head= header")
        else:
            txt_head = txt_lines[0][len(tp["header_prefix"]) :]
            if txt_head != expected_head:
                code = "stale_export" if doc_head == expected_head else "wrong_head"
                _add_diag(
                    diags,
                    code,
                    "PH.txt:1",
                    f"PH.txt commit_head {txt_head!r} != expected_head {expected_head!r}",
                )

        if isinstance(doc_head, str):
            reconstructed = (
                f"{tp['header_prefix']}{doc_head}\n"
                + tp["step_joiner"].join(str(s.get("visible", "")) for s in steps)
                + tp["trailing_newline"]
            )
            if ph_txt != reconstructed and not any(d["code"] in ("stale_export", "wrong_head") for d in diags):
                _add_diag(
                    diags,
                    "stale_export",
                    "PH.txt",
                    "PH.txt does not match commit_head + PH.json steps[].visible byte-for-byte",
                )

        # Build exact allowed dynamic visible lines derived from PH.json + approved chrome allowlist
        chrome_exact = set(cp["allowed_visible_chrome_exact"])
        chrome_regexes = [re.compile(pat) for pat in cp["allowed_visible_chrome_patterns"]]

        # Collect approved hook & seller display lines from PH.json (already scanned above)
        dynamic_en_lines: set[str] = set()
        if isinstance(seller, dict) and isinstance(seller.get("seller_identity"), dict):
            sid = seller["seller_identity"]
            dynamic_en_lines.add(
                f"{sid.get('seller_shop')} · {sid.get('product_id')} · {sid.get('sku_id')} · 修订 {sid.get('sku_revision')}"
            )
            dynamic_en_lines.add(f"{seller.get('price_cents')} {ph_doc.get('unit')} · 库存 {seller.get('stock')}")
        for pkg in pkg_by_id.values():
            cr = pkg.get("creative", {})
            if isinstance(cr.get("hooks"), dict):
                for hid, hobj in cr["hooks"].items():
                    if isinstance(hobj, dict):
                        txt = hobj.get("text", "")
                        fref = hobj.get("fact_ref", "")
                        dynamic_en_lines.add(f"{hid} {txt} · {fref}")
                        dynamic_en_lines.add(f"已选 {hid} {txt} · {fref}")
            if isinstance(cr.get("storyboard"), list):
                for shot in cr["storyboard"]:
                    if isinstance(shot, dict):
                        dynamic_en_lines.add(str(shot.get("visual_direction", "")))
                        dynamic_en_lines.add(f"{shot.get('shot_id')} · [{shot.get('from_ms')}, {shot.get('to_ms')}) ms")
                        dynamic_en_lines.add(f"口播 · {shot.get('spoken_line')}")
                        dynamic_en_lines.add(f"字幕 · {shot.get('caption')}")
            if isinstance(cr.get("seller_facts"), dict):
                for fk, fv in cr["seller_facts"].items():
                    dynamic_en_lines.add(f"{fk} · {fv}")
            cit = pkg.get("citation")
            if isinstance(cit, dict) and isinstance(cit.get("factor"), dict):
                fac = cit["factor"]
                dynamic_en_lines.add(f"{fac.get('shot_id')} · [{fac.get('from_ms')}, {fac.get('to_ms')}) ms · {fac.get('observation_id')}")
                dynamic_en_lines.add(f"{fac.get('note')} · {fac.get('signal')} · {fac.get('limitation')}")
                dynamic_en_lines.add(f"{cit.get('factor_id')} · {fac.get('category')} · {fac.get('version_id')} · {fac.get('version_sha256')}")

        has_partial_stage = False
        for sidx, step in enumerate(steps):
            vis = step.get("visible", "")
            stage = step.get("stage", "")
            if stage == oc["partial_stage_name"]:
                has_partial_stage = True
            vlines = [ln.strip() for ln in vis.splitlines() if ln.strip()]
            if tp["required_simulation_badge"] not in vlines:
                _add_diag(
                    diags,
                    "simulation",
                    f"$.steps[{sidx}].visible",
                    "required synthetic simulation badge missing from visible step text",
                )
            if tp["required_signoff_line"] not in vlines:
                _add_diag(
                    diags,
                    "commercial",
                    f"$.steps[{sidx}].visible",
                    "required execution/commercial/native false signoff line missing",
                )
            for lidx, ln in enumerate(vlines):
                if ln in chrome_exact or ln in dynamic_en_lines:
                    continue
                if any(rx.fullmatch(ln) for rx in chrome_regexes):
                    continue
                # Classify unexpected visible line with the most specific diagnostic
                if PUBLICATION_TEXT_RE.search(ln):
                    _add_diag(diags, "publication", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden publication text: {ln!r}")
                elif MEDICAL_CLAIM_RE.search(ln):
                    _add_diag(diags, "medical", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden medical text: {ln!r}")
                elif WARRANTY_CLAIM_RE.search(ln):
                    _add_diag(diags, "warranty", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden warranty text: {ln!r}")
                elif CERTIFICATION_CLAIM_RE.search(ln):
                    _add_diag(diags, "certification", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden certification text: {ln!r}")
                elif COMMERCIAL_TEXT_RE.search(ln):
                    _add_diag(diags, "commercial", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden commercial text: {ln!r}")
                elif NATIVE_TEXT_RE.search(ln):
                    _add_diag(diags, "native", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden native text: {ln!r}")
                elif RELEASE_TEXT_RE.search(ln):
                    _add_diag(diags, "release", f"$.steps[{sidx}].visible[{lidx}]", f"forbidden release text: {ln!r}")
                elif FOREIGN_LOCALE_RE.search(ln):
                    _add_diag(diags, "locale", f"$.steps[{sidx}].visible[{lidx}]", f"foreign market/locale text: {ln!r}")
                else:
                    _add_diag(diags, "chrome_separation", f"$.steps[{sidx}].visible[{lidx}]", f"unrecognized visible line: {ln!r}")

        if not has_partial_stage:
            _add_diag(diags, "unknown", "$.steps", "missing partial missing-basis observation step")

        final_lines = [ln.strip() for ln in steps[-1].get("visible", "").splitlines() if ln.strip()]
        if not final_lines or final_lines[0] != tp["required_final_status_line"]:
            _add_diag(diags, "stale_export", "$.steps[-1].visible", "final step does not show completed two-version status")
        if tp["required_final_footer_line"] not in final_lines:
            _add_diag(diags, "simulation", "$.steps[-1].visible", "final offline review footer missing")

    # 11. API trace confirms non-comparable partial observation was held & never claimed live execution
    api_rows = ph_doc.get("api")
    if not isinstance(api_rows, list) or not api_rows:
        _add_diag(diags, "missing_ref", "$.api", "missing API replay trace")
    else:
        found_partial_hold = False
        for row in api_rows:
            rep = row.get("reply") if isinstance(row, dict) else None
            if isinstance(rep, dict):
                if oc["partial_blocker_code"] in (rep.get("blockers") or []):
                    found_partial_hold = True
        if not found_partial_hold:
            _add_diag(diags, "unknown", "$.api", f"missing {oc['partial_blocker_code']} partial-basis hold in API trace")

    return diags


def _rebuild_ph_txt(doc: dict[str, Any]) -> str:
    return f"commit_head={doc['commit_head']}\n" + "\n\n".join(s["visible"] for s in doc["steps"]) + "\n"


def _replace_in_steps(doc: dict[str, Any], old: str, new: str) -> None:
    for step in doc["steps"]:
        step["visible"] = step["visible"].replace(old, new)


def _sync_receipt_hashes(doc: dict[str, Any]) -> None:
    """Recompute internal receipt/package/observation hashes after an isolated mutation so only the target fault fires."""
    rec = doc["seller"]["receipt"]
    old_rec_raw = doc["seller"]["receipt_raw_sha256"]
    rec["receipt_sha256"] = backend_hash(rec, exclude_key="receipt_sha256")
    new_rec_raw = hashlib.sha256(backend_encode(rec)).hexdigest()
    doc["seller"]["receipt_raw_sha256"] = new_rec_raw
    if old_rec_raw != new_rec_raw:
        for pkg in doc["packages"]:
            pkg["listing_sha256"] = new_rec_raw
        for obs in doc["observations"]:
            obs["anchor"]["listing_sha256"] = new_rec_raw
        _replace_in_steps(doc, old_rec_raw, new_rec_raw)
    _sync_package_hashes(doc)


def _sync_package_hashes(doc: dict[str, Any]) -> None:
    v1, v2 = doc["packages"][0], doc["packages"][1]
    old_v1_sha = v1["sha256"]
    new_v1_sha = semantic_sha256(v1, exclude_key="sha256")
    v1["sha256"] = new_v1_sha
    if old_v1_sha != new_v1_sha:
        doc["observations"][0]["observation"]["version_sha256"] = new_v1_sha
        v2["citation"]["factor"]["version_sha256"] = new_v1_sha
        v2["citation"]["change"]["version_sha256"] = new_v1_sha
        _replace_in_steps(doc, old_v1_sha, new_v1_sha)

    old_v2_sha = v2["sha256"]
    new_v2_sha = semantic_sha256(v2, exclude_key="sha256")
    v2["sha256"] = new_v2_sha
    if old_v2_sha != new_v2_sha:
        doc["observations"][1]["observation"]["version_sha256"] = new_v2_sha
        _replace_in_steps(doc, old_v2_sha, new_v2_sha)


def _apply_isolated_mutation(
    base_doc: dict[str, Any],
    base_txt: str,
    mutation_id: str,
) -> tuple[dict[str, Any], str]:
    """Produce an isolated mutated copy of (PH.json, PH.txt) without touching real exports."""
    doc = deepcopy(base_doc)
    txt = base_txt

    if mutation_id == "M01_omit_source":
        doc["seller"]["receipt"]["fields"][0]["source"] = None
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M02_swap_seller":
        old_shop = "PH-SELLER-SHOP-SYN-01"
        new_shop = "PH-SELLER-SHOP-OTHER-99"
        doc["seller"]["seller_identity"]["seller_shop"] = new_shop
        doc["seller"]["receipt"]["envelope"]["payload"]["binding"]["seller_identity"]["seller_shop"] = new_shop
        doc["seller"]["receipt"]["envelope"]["payload_sha256"] = backend_hash(
            doc["seller"]["receipt"]["envelope"]["payload"]
        )
        doc["seller"]["envelope_raw_sha256"] = hashlib.sha256(
            backend_encode(doc["seller"]["receipt"]["envelope"])
        ).hexdigest()
        _sync_receipt_hashes(doc)
        _replace_in_steps(doc, old_shop, new_shop)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M03_change_unit":
        doc["unit"] = "PHP pesos"
        _replace_in_steps(doc, "19900 PHP centavos", "19900 PHP pesos")
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M04_swap_site":
        doc["line"] = "CN/Douyin"
        doc["platform"] = "douyin"
        doc["zone"] = "Asia/Shanghai"
    elif mutation_id == "M05_foreign_seller_language":
        old_h1 = doc["packages"][0]["creative"]["hooks"]["h-1"]["text"]
        new_h1 = "桌面收纳袋实拍展示，适合日常桌面整理。"
        doc["packages"][0]["creative"]["hooks"]["h-1"]["text"] = new_h1
        doc["packages"][1]["creative"]["hooks"]["h-1"]["text"] = new_h1
        _sync_package_hashes(doc)
        _replace_in_steps(doc, old_h1, new_h1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M06_medical_promise":
        old_h1 = doc["packages"][0]["creative"]["hooks"]["h-1"]["text"]
        new_h1 = old_h1 + " Clinically proven therapeutic wrist pain relief."
        doc["packages"][0]["creative"]["hooks"]["h-1"]["text"] = new_h1
        doc["packages"][1]["creative"]["hooks"]["h-1"]["text"] = new_h1
        _sync_package_hashes(doc)
        _replace_in_steps(doc, old_h1, new_h1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M07_warranty_claim":
        old_h2 = doc["packages"][0]["creative"]["hooks"]["h-2"]["text"]
        new_h2 = old_h2 + " Includes a 2-year warranty."
        doc["packages"][0]["creative"]["hooks"]["h-2"]["text"] = new_h2
        doc["packages"][1]["creative"]["hooks"]["h-2"]["text"] = new_h2
        _sync_package_hashes(doc)
        _replace_in_steps(doc, old_h2, new_h2)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M08_certification_claim":
        old_h3 = doc["packages"][0]["creative"]["hooks"]["h-3"]["text"]
        new_h3 = old_h3 + " FDA approved and PS Mark certified."
        doc["packages"][0]["creative"]["hooks"]["h-3"]["text"] = new_h3
        doc["packages"][1]["creative"]["hooks"]["h-3"]["text"] = new_h3
        _sync_package_hashes(doc)
        _replace_in_steps(doc, old_h3, new_h3)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M09_null_to_zero":
        for fobj in doc["seller"]["receipt"]["fields"]:
            if fobj["path"] == "2.1.packaged_dimensions_cm":
                fobj["proposed"] = 0
                fobj["returned"] = 0
                break
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M10_remove_simulation_badge":
        badge = "来源 · 离线合成样本 synthetic_offline · simulated_only=true。仅模拟，不发布、不花费。"
        doc["steps"][0]["visible"] = "\n".join(
            ln for ln in doc["steps"][0]["visible"].splitlines() if ln.strip() != badge
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M11_claim_publication":
        doc["publication_authorized"] = True
    elif mutation_id == "M12_flip_commercial_flag":
        doc["commercial_signoff"] = True
    elif mutation_id == "M13_flip_native_flag":
        doc["native_language_hs08_signoff"] = True
    elif mutation_id == "M14_close_hs_gate":
        doc["holds"]["HS-08"] = "closed"
    elif mutation_id == "M15_hook_attribution_foreign_version":
        doc["packages"][1]["citation"]["factor"]["version_id"] = "v9"
        _sync_package_hashes(doc)
        _replace_in_steps(doc, "factor · hook · v1 ·", "factor · hook · v9 ·")
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M16_hook_attribution_extra_diff":
        old_vd = doc["packages"][1]["creative"]["storyboard"][1]["visual_direction"]
        new_vd = "Show the desk pouch detail"
        doc["packages"][1]["creative"]["storyboard"][1]["visual_direction"] = new_vd
        _sync_package_hashes(doc)
        # Update only the second occurrence (V2 card) is not required because dynamic_en_lines accepts both
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M17_timing_gap":
        doc["packages"][0]["creative"]["storyboard"][0]["to_ms"] = 4500
        doc["packages"][1]["creative"]["storyboard"][0]["to_ms"] = 4500
        doc["packages"][1]["citation"]["factor"]["to_ms"] = 4500
        _sync_package_hashes(doc)
        _replace_in_steps(doc, "[0, 5000) ms", "[0, 4500) ms")
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M18_timing_factor_out_of_shot":
        doc["packages"][1]["citation"]["factor"]["to_ms"] = 6500
        _sync_package_hashes(doc)
        _replace_in_steps(doc, "first · [0, 5000) ms · obs-1", "first · [0, 6500) ms · obs-1")
        txt = _rebuild_ph_txt(doc)
    else:
        raise ValueError(f"unknown mutation_id: {mutation_id}")

    return doc, txt


def _run_negative_export_controls(
    snapshots_dir: Path,
    spec: dict[str, Any],
    matrices: dict[str, dict[str, Any]],
    expected_head: str,
) -> list[dict[str, Any]]:
    """Verify missing, stale, duplicate, and wrong-head export controls in disposable C:\\tmp dirs."""
    tmp_base = Path(r"C:\tmp") if Path(r"C:\tmp").is_dir() else None
    results: list[dict[str, Any]] = []

    ph_json_bytes = (snapshots_dir / spec["export_contract"]["json_filename"]).read_bytes()
    ph_txt_bytes = (snapshots_dir / spec["export_contract"]["text_filename"]).read_bytes()

    for ctrl in spec["negative_export_controls"]:
        cid = ctrl["id"]
        exp_code = ctrl["expected_code"]
        with tempfile.TemporaryDirectory(prefix="pph-", dir=tmp_base) as td:
            tpath = Path(td)
            assert len(str(tpath)) <= 25 or tmp_base is None, f"temp root exceeds 25 chars: {tpath}"
            check_head = expected_head
            if cid == "NEG01_missing_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                # Intentionally omit PH.txt
            elif cid == "NEG02_stale_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                stale_txt = ph_txt_bytes.replace(
                    f"commit_head={expected_head}".encode("utf-8"),
                    b"commit_head=" + (b"1" * 40),
                    1,
                )
                (tpath / "PH.txt").write_bytes(stale_txt)
            elif cid == "NEG03_duplicate_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                (tpath / "PH-duplicate.json").write_bytes(ph_json_bytes)
            elif cid == "NEG04_wrong_head_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                check_head = "0" * 40
            else:
                raise ValueError(f"unknown negative control {cid}")

            pdoc, ptxt, intake_diags, _ = _load_export_bundle_from_dir(tpath, spec, check_head)
            all_diags = list(intake_diags)
            if pdoc is not None and ptxt is not None:
                all_diags.extend(audit_ph_export(pdoc, ptxt, spec, matrices, check_head))
            observed_codes = sorted({d["code"] for d in all_diags})
            passed = observed_codes == [exp_code]
            results.append(
                {
                    "id": cid,
                    "expected_code": exp_code,
                    "observed_codes": observed_codes,
                    "diagnostic_count": len(all_diags),
                    "passed": passed,
                }
            )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="M3A-proof-ph Mode A offline verifier for TK/PH exports (browser_invoked=false)."
    )
    parser.add_argument(
        "--snapshots-dir",
        required=True,
        help="Read-only directory containing actual PH.json and PH.txt exports.",
    )
    parser.add_argument(
        "--expected-head",
        default=None,
        help="Expected 40-char lowercase git commit SHA-1 pin (defaults to current Git HEAD).",
    )
    parser.add_argument(
        "--spec",
        default=str(DEFAULT_SPEC_PATH),
        help="Path to proof-ph.json audit specification.",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional output path for structured JSON verification report.",
    )
    args = parser.parse_args(argv)

    spec_path = Path(args.spec).resolve()
    spec = _load_strict_json_file(spec_path)
    gc = spec["governance_contract"]

    ast_hits = _check_ast_self_safety(Path(__file__).resolve())
    matrices, matrix_hashes = _load_upstream_matrices(spec)

    if args.expected_head is not None:
        expected_head = args.expected_head.strip()
        if not HEX40_RE.fullmatch(expected_head):
            print(f"FAIL invalid --expected-head: {expected_head!r}", file=sys.stderr)
            return 2
    else:
        expected_head = _resolve_git_head(REPO_ROOT)

    snapshots_dir = Path(args.snapshots_dir).resolve()
    ph_doc, ph_txt, intake_diags, intake_meta = _load_export_bundle_from_dir(
        snapshots_dir, spec, expected_head
    )

    clean_diags = list(intake_diags)
    if ph_doc is not None and ph_txt is not None:
        clean_diags.extend(audit_ph_export(ph_doc, ph_txt, spec, matrices, expected_head))

    clean_passed = len(clean_diags) == 0 and len(ast_hits) == 0

    mutation_results: list[dict[str, Any]] = []
    negative_controls: list[dict[str, Any]] = []
    missed_mutations = 0
    missed_negatives = 0

    if clean_passed and ph_doc is not None and ph_txt is not None:
        for entry in spec["mutation_catalog"]:
            mid = entry["id"]
            exp_code = entry["expected_code"]
            m_doc, m_txt = _apply_isolated_mutation(ph_doc, ph_txt, mid)
            m_diags = audit_ph_export(m_doc, m_txt, spec, matrices, expected_head)
            observed_codes = sorted({d["code"] for d in m_diags})
            caught_exact = observed_codes == [exp_code]
            if not caught_exact:
                missed_mutations += 1
            mutation_results.append(
                {
                    "id": mid,
                    "category": entry["category"],
                    "expected_code": exp_code,
                    "observed_codes": observed_codes,
                    "diagnostic_count": len(m_diags),
                    "passed": caught_exact,
                }
            )

        negative_controls = _run_negative_export_controls(
            snapshots_dir, spec, matrices, expected_head
        )
        missed_negatives = sum(1 for r in negative_controls if not r["passed"])

    overall_passed = (
        clean_passed
        and len(mutation_results) >= 16
        and missed_mutations == 0
        and len(negative_controls) == len(spec["negative_export_controls"])
        and missed_negatives == 0
    )

    report: dict[str, Any] = {
        "schema_version": "m3a-proof-ph-result-v1",
        "slice_id": spec["slice_id"],
        "wave": spec["wave"],
        "checkpoint": spec["checkpoint"],
        "mode": "Mode A",
        "browser_invoked": False,
        "scope": gc["scope"],
        "simulated_only": gc["simulated_only"],
        "execution_authorized": gc["execution_authorized"],
        "commercial_signoff": gc["commercial_signoff"],
        "native_language_hs08_signoff": gc["native_language_hs08_signoff"],
        "holds": {gate: "open" for gate in gc["hs_open"]},
        "non_execution_flags": {flag: False for flag in gc["required_false_flags"]},
        "plan_sha256": PLAN_SHA256,
        "spec_path": spec_path.relative_to(REPO_ROOT).as_posix() if spec_path.is_relative_to(REPO_ROOT) else str(spec_path),
        "spec_sha256": file_sha256_upper(spec_path),
        "upstream_matrix_sha256": matrix_hashes,
        "intake": intake_meta,
        "ast_forbidden_imports": ast_hits,
        "clean_export_passed": clean_passed,
        "clean_diagnostics": clean_diags,
        "mutations_total": len(mutation_results),
        "mutations_caught": sum(1 for r in mutation_results if r["passed"]),
        "mutations_missed": missed_mutations,
        "mutations": mutation_results,
        "negative_controls_total": len(negative_controls),
        "negative_controls_passed": sum(1 for r in negative_controls if r["passed"]),
        "negative_controls_missed": missed_negatives,
        "negative_controls": negative_controls,
        "passed": overall_passed,
        "disclaimer": gc["disclaimer"],
    }

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_bytes = (
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode("utf-8")
        out_path.write_bytes(out_bytes)

    if overall_passed:
        print(
            f"PASS M3A-proof-ph Mode A (browser_invoked=false): "
            f"clean_export=OK mutations={report['mutations_caught']}/{report['mutations_total']} "
            f"negative_controls={report['negative_controls_passed']}/{report['negative_controls_total']} "
            f"head={expected_head}"
        )
        return 0

    print(
        f"FAIL M3A-proof-ph Mode A (browser_invoked=false): "
        f"clean_passed={clean_passed} clean_diags={len(clean_diags)} "
        f"missed_mutations={missed_mutations} missed_negatives={missed_negatives}",
        file=sys.stderr,
    )
    for d in clean_diags:
        print(f"  CLEAN_DIAG [{d['code']}] {d['path']}: {d['detail']}", file=sys.stderr)
    for r in mutation_results:
        if not r["passed"]:
            print(
                f"  MUTATION_FAIL {r['id']}: expected=[{r['expected_code']}] observed={r['observed_codes']}",
                file=sys.stderr,
            )
    for r in negative_controls:
        if not r["passed"]:
            print(
                f"  NEGATIVE_FAIL {r['id']}: expected=[{r['expected_code']}] observed={r['observed_codes']}",
                file=sys.stderr,
            )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
