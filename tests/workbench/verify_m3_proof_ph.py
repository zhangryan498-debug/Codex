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
REQUIRED_TMP_ROOT = Path(r"C:\tmp")
MAX_TMP_ROOT_LEN = 25
TEMP_DIR_PREFIX = "pph-"
TEMP_RANDOM_LEN = 8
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
    r"(?<![A-Za-z])(?:douyin|doudian|qianchuan|taobao|tmall|pinduoduo|tokopedia|bukalapak)|"
    r"\b(?:cny|rmb|yuan|renminbi|pdd)\b|"
    r"\b(?:indonesia|idr|rupiah|bahasa\s+indonesia|id-id)\b|"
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

    # Optional sibling seal/receipt freshness cross-checks (fail closed on link/parse/omission/mismatch).
    receipt_path = snapshots_dir / "receipt.json"
    if receipt_path.exists() or receipt_path.is_symlink():
        if _is_reparse_or_link(receipt_path) or not receipt_path.is_file():
            _add_diag(
                diags,
                "stale_export",
                "receipt.json",
                "sibling receipt.json is symlink/reparse point or non-regular file",
            )
        else:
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
                rec_tree = rec_doc.get("tree")
                if isinstance(ph_doc, dict) and rec_tree != ph_doc.get("tree"):
                    _add_diag(
                        diags,
                        "stale_export",
                        "receipt.json.tree",
                        f"sibling receipt tree {rec_tree!r} != PH.json tree {ph_doc.get('tree')!r}",
                    )
                rec_exports = rec_doc.get("exports")
                if not isinstance(rec_exports, dict):
                    _add_diag(
                        diags,
                        "stale_export",
                        "receipt.json.exports",
                        "sibling receipt.json missing exports digest map",
                    )
                else:
                    for fname, actual_sha in ((json_name, json_sha), (text_name, txt_sha)):
                        exp_sha = rec_exports.get(fname)
                        if not isinstance(exp_sha, str) or not HEX64_RE.fullmatch(exp_sha.lower()):
                            _add_diag(
                                diags,
                                "stale_export",
                                f"receipt.json.exports.{fname}",
                                f"sibling receipt.json.exports missing or invalid SHA-256 for {fname}",
                            )
                        elif exp_sha.upper() != actual_sha:
                            _add_diag(
                                diags,
                                "stale_export",
                                f"receipt.json.exports.{fname}",
                                f"receipt SHA-256 {exp_sha.upper()} != actual {actual_sha}",
                            )

    sums_path = snapshots_dir / "SHA256SUMS.txt"
    if sums_path.exists() or sums_path.is_symlink():
        if _is_reparse_or_link(sums_path) or not sums_path.is_file():
            _add_diag(
                diags,
                "stale_export",
                "SHA256SUMS.txt",
                "sibling SHA256SUMS.txt is symlink/reparse point or non-regular file",
            )
        else:
            try:
                sums_text = sums_path.read_bytes().decode("utf-8")
            except UnicodeDecodeError as exc:
                _add_diag(
                    diags,
                    "stale_export",
                    "SHA256SUMS.txt",
                    f"invalid UTF-8 in sibling SHA256SUMS.txt: {exc}",
                )
                sums_text = None
            if sums_text is not None:
                seen_names: set[str] = set()
                sums_map: dict[str, str] = {}
                for line_no, ln in enumerate(sums_text.splitlines(), start=1):
                    if not ln.strip():
                        continue
                    parts = ln.split(None, 1)
                    if (
                        len(parts) != 2
                        or not HEX64_RE.fullmatch(parts[0].lower())
                        or not parts[1].strip()
                    ):
                        _add_diag(
                            diags,
                            "stale_export",
                            f"SHA256SUMS.txt:{line_no}",
                            f"malformed checksum line: {ln!r}",
                        )
                        continue
                    digest, rel = parts[0].upper(), parts[1].lstrip("*")
                    if rel in seen_names:
                        _add_diag(
                            diags,
                            "duplicate_export",
                            "SHA256SUMS.txt",
                            f"duplicate entry {rel!r}",
                        )
                    seen_names.add(rel)
                    sums_map[rel] = digest
                for fname, actual_sha in ((json_name, json_sha), (text_name, txt_sha)):
                    if fname not in sums_map:
                        _add_diag(
                            diags,
                            "stale_export",
                            f"SHA256SUMS.txt:{fname}",
                            f"sibling SHA256SUMS.txt omits {fname}",
                        )
                    elif sums_map[fname] != actual_sha:
                        _add_diag(
                            diags,
                            "stale_export",
                            f"SHA256SUMS.txt:{fname}",
                            f"manifest SHA-256 {sums_map[fname]} != actual {actual_sha}",
                        )

    if not isinstance(ph_doc, dict):
        if not json_fmt_diags:
            _add_diag(
                diags,
                "format",
                json_name,
                f"{json_name} root must be a JSON object, got {type(ph_doc).__name__}",
            )
        return None, ph_txt, diags, meta
    if ph_txt is None:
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
    m2_claims = matrices["m2_ph_claims"]
    m2_policies = matrices["m2_ph_policies"]
    m2_seller = matrices["m2_seller"]

    expected_seller_id = sc["seller_identity"]
    # Explicit non-strippable cross-checks of upstream matrices against spec seller identity and facts
    if m3_copy.get("case_pin", {}).get("seller_identity") != expected_seller_id:
        _add_diag(diags, "identity", "upstream:m3_copy_ph", "m3_copy_ph seller_identity mismatch vs spec")
    if m2_seller.get("seller_identity") != expected_seller_id:
        _add_diag(diags, "identity", "upstream:m2_seller", "m2_seller seller_identity mismatch vs spec")
    if m1a.get("case_pin", {}).get("seller_identity") != expected_seller_id:
        _add_diag(diags, "identity", "upstream:m1a", "m1a seller_identity mismatch vs spec")
    if m2_claims.get("m1a_matrix_pin", {}).get("seller_identity") != expected_seller_id:
        _add_diag(diags, "identity", "upstream:m2_ph_claims", "m2_ph_claims seller_identity mismatch vs spec")
    if m2_manifest.get("m1a_matrix_pin", {}).get("case_pin", {}).get("seller_identity") != expected_seller_id:
        _add_diag(diags, "identity", "upstream:m2_ph_manifest", "m2_ph_manifest seller_identity mismatch vs spec")
    if m2_claims.get("manifest_pin", {}).get("manifest_canonical_sha256") != m2_manifest.get("canonical_payload_sha256"):
        _add_diag(diags, "stale_export", "upstream:m2_ph_claims", "m2_ph_claims manifest_canonical_sha256 mismatch vs m2_ph_manifest")

    m2_vals = m2_seller["values"]
    m2_title_terms = m2_vals["title_terms"]
    derived_seller_facts = {f"title-{idx + 1}": term for idx, term in enumerate(m2_title_terms)}
    m1a_title_terms = [
        pc["text"]
        for pc in m1a.get("permitted_copy", [])
        if isinstance(pc, dict) and pc.get("slot") == "title_term"
    ]
    m1a_composed_title = next(
        (
            pc.get("text")
            for pc in m1a.get("permitted_copy", [])
            if isinstance(pc, dict) and pc.get("slot") == "composed_title"
        ),
        None,
    )
    m1a_facts_by_field = {
        f["field"]: f.get("value")
        for f in m1a.get("seller_facts", [])
        if isinstance(f, dict) and isinstance(f.get("field"), str)
    }
    m3_facts_by_field = {
        f["field"]: f.get("value")
        for f in m3_copy.get("seller_facts", [])
        if isinstance(f, dict) and isinstance(f.get("field"), str)
    }
    if m2_title_terms != m1a_title_terms or derived_seller_facts != cc["expected_seller_facts"]:
        _add_diag(diags, "seller_mismatch", "upstream:title_terms", "m2_seller title_terms mismatch vs m1a/spec seller_facts")
    if m1a_facts_by_field.get("product_name") != m2_vals.get("product_name") or m3_facts_by_field.get("product_name") != m2_vals.get("product_name"):
        _add_diag(diags, "seller_mismatch", "upstream:product_name", "m1a/m3_copy_ph product_name mismatch vs m2_seller")
    if m1a_facts_by_field.get("dimensions_cm") != m2_vals.get("dimensions_cm") or m3_facts_by_field.get("dimensions_cm") != m2_vals.get("dimensions_cm"):
        _add_diag(diags, "seller_mismatch", "upstream:dimensions_cm", "m1a/m3_copy_ph dimensions_cm mismatch vs m2_seller")

    seller = ph_doc.get("seller")
    receipt_raw_sha: str | None = None
    canonical_receipt_raw_sha: str | None = None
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
            canonical_receipt_raw_sha = hashlib.sha256(backend_encode(receipt)).hexdigest()
            receipt_raw_sha = seller.get("receipt_raw_sha256")
            if not isinstance(receipt_raw_sha, str) or not HEX64_RE.fullmatch(receipt_raw_sha):
                _add_diag(diags, "missing_ref", "$.seller.receipt_raw_sha256", "missing/invalid receipt_raw_sha256")
            elif canonical_receipt_raw_sha != receipt_raw_sha:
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
            source_pins_by_kind: dict[str, str] = {}
            env_field_by_path: dict[str, dict[str, Any]] = {}
            env_fields_present = False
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
                if not isinstance(payload, dict):
                    _add_diag(
                        diags,
                        "missing_ref",
                        "$.seller.receipt.envelope.payload",
                        "missing receipt envelope payload",
                    )
                else:
                    if env.get("payload_sha256") != backend_hash(payload):
                        _add_diag(diags, "stale_export", "$.seller.receipt.envelope.payload_sha256", "payload_sha256 mismatch")
                    binding = payload.get("binding")
                    if not isinstance(binding, dict):
                        _add_diag(
                            diags,
                            "missing_ref",
                            "$.seller.receipt.envelope.payload.binding",
                            "missing receipt envelope payload binding",
                        )
                    else:
                        raw_draft_sha = binding.get("draft_sha256")
                        if not isinstance(raw_draft_sha, str) or not HEX64_RE.fullmatch(raw_draft_sha):
                            _add_diag(
                                diags,
                                "missing_ref",
                                "$.seller.receipt.envelope.payload.binding.draft_sha256",
                                f"missing/invalid binding draft_sha256: {raw_draft_sha!r}",
                            )
                        else:
                            draft_sha_from_binding = raw_draft_sha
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
                    spins = payload.get("source_pins")
                    spins_sources = spins.get("sources") if isinstance(spins, dict) else None
                    if not isinstance(spins_sources, dict):
                        _add_diag(diags, "missing_ref", "$.seller.receipt.envelope.payload.source_pins", "missing source_pins.sources")
                    else:
                        for skind in ("visual", "seller", "floor", "policy"):
                            sobj = spins_sources.get(skind)
                            ssha = sobj.get("sha256") if isinstance(sobj, dict) else None
                            if not isinstance(ssha, str) or not HEX64_RE.fullmatch(ssha):
                                _add_diag(diags, "missing_ref", f"$.seller.receipt.envelope.payload.source_pins.sources.{skind}", f"missing/invalid {skind} source pin sha256")
                            else:
                                source_pins_by_kind[skind] = ssha

                    env_fields = payload.get("fields")
                    if not isinstance(env_fields, list) or not env_fields:
                        _add_diag(
                            diags,
                            "missing_ref",
                            "$.seller.receipt.envelope.payload.fields",
                            "envelope payload fields missing",
                        )
                    else:
                        env_fields_present = True
                        for eidx, eitem in enumerate(env_fields):
                            if not isinstance(eitem, dict):
                                _add_diag(diags, "format", f"$.seller.receipt.envelope.payload.fields[{eidx}]", "envelope field entry must be object")
                                continue
                            efp = eitem.get("path")
                            if not _is_non_empty_str(efp):
                                _add_diag(diags, "format", f"$.seller.receipt.envelope.payload.fields[{eidx}].path", "missing envelope field path")
                                continue
                            if efp in env_field_by_path:
                                _add_diag(diags, "duplicate_export", f"$.seller.receipt.envelope.payload.fields[{eidx}].path", f"duplicate envelope field path {efp!r}")
                                continue
                            for req_ek in ("proposed", "source", "unit"):
                                if req_ek not in eitem:
                                    _add_diag(
                                        diags,
                                        "missing_ref",
                                        f"$.seller.receipt.envelope.payload.fields[{efp}].{req_ek}",
                                        f"envelope field missing required key {req_ek!r}",
                                    )
                            env_field_by_path[efp] = eitem

            # Audit seller.receipt.fields (2.1, 2.2, 2.3, 2.4) joined with envelope.payload.fields
            fields = receipt.get("fields")
            if not isinstance(fields, list) or not fields:
                _add_diag(diags, "missing_ref", "$.seller.receipt.fields", "seller receipt fields missing")
            else:
                seen_fpaths: set[str] = set()
                field_by_path: dict[str, dict[str, Any]] = {}
                expected_2_1_source = m2_seller["source_ref"]
                all_source_pins_present = all(k in source_pins_by_kind for k in ("visual", "seller", "floor", "policy"))
                visual_pin = source_pins_by_kind.get("visual")
                seller_pin = source_pins_by_kind.get("seller")
                floor_pin = source_pins_by_kind.get("floor")
                policy_pin = source_pins_by_kind.get("policy")
                floor_2_3_suffixes = (".currency", ".price_cents", ".floor_cents", ".floor_inclusive", ".lower_bound_cents")
                seller_2_3_suffixes = (".seller_identity", ".axis_values", ".package_weight_g", ".dimensions_cm", ".packaged_dimensions_cm", ".stock")
                all_2_3_suffixes = seller_2_3_suffixes + floor_2_3_suffixes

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

                    for req_rk in ("proposed", "returned", "source", "unit"):
                        if req_rk not in item:
                            _add_diag(
                                diags,
                                "missing_ref",
                                f"$.seller.receipt.fields[{fp}].{req_rk}",
                                f"receipt field missing required key {req_rk!r}",
                            )

                    if "source" in item:
                        src = item["source"]
                        if not _is_non_empty_str(src):
                            _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp}].source", "missing source reference")
                        else:
                            exp_src: str | None = None
                            known_cat = True
                            if fp.startswith("2.1."):
                                exp_src = expected_2_1_source
                            elif fp.startswith("2.2."):
                                exp_src = visual_pin
                            elif fp == "2.3.axes" or (fp.startswith("2.3.rows.") and fp.endswith(seller_2_3_suffixes)):
                                exp_src = seller_pin
                            elif fp.startswith("2.3.rows.") and fp.endswith(floor_2_3_suffixes):
                                exp_src = floor_pin
                            elif fp.startswith("2.4."):
                                exp_src = policy_pin
                            else:
                                known_cat = False
                            if not known_cat:
                                _add_diag(diags, "format", f"$.seller.receipt.fields[{fp}]", f"unexpected field path {fp!r}")
                            elif exp_src is None:
                                if all_source_pins_present:
                                    _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp}].source", f"no pinned source for {fp!r}")
                            elif src != exp_src:
                                _add_diag(
                                    diags,
                                    "missing_ref",
                                    f"$.seller.receipt.fields[{fp}].source",
                                    f"source {src!r} != expected pinned source {exp_src!r}",
                                )
                    if item.get("status") != "MATCH":
                        _add_diag(diags, "seller_mismatch", f"$.seller.receipt.fields[{fp}].status", f"expected MATCH, got {item.get('status')!r}")
                    if "proposed" in item and "returned" in item and not _exact_json_equal(item["proposed"], item["returned"]):
                        _add_diag(diags, "seller_mismatch", f"$.seller.receipt.fields[{fp}]", "proposed != returned")

                # Join envelope.payload.fields and receipt.fields by unique path with exact type/proposal/source/unit parity
                if env_fields_present:
                    env_paths = set(env_field_by_path.keys())
                    rec_paths = set(field_by_path.keys())
                    for missing_rec_fp in sorted(env_paths - rec_paths):
                        _add_diag(
                            diags,
                            "missing_ref",
                            f"$.seller.receipt.fields[{missing_rec_fp}]",
                            "envelope.payload.fields path missing from receipt.fields",
                        )
                    for extra_rec_fp in sorted(rec_paths - env_paths):
                        _add_diag(
                            diags,
                            "missing_ref",
                            f"$.seller.receipt.envelope.payload.fields[{extra_rec_fp}]",
                            "receipt.fields path missing from envelope.payload.fields",
                        )
                    for joined_fp in sorted(env_paths & rec_paths):
                        ef = env_field_by_path[joined_fp]
                        rf = field_by_path[joined_fp]
                        if "proposed" in ef and "proposed" in rf and not _exact_json_equal(ef["proposed"], rf["proposed"]):
                            _add_diag(
                                diags,
                                "seller_mismatch",
                                f"$.seller.receipt.fields[{joined_fp}].proposed",
                                "envelope proposed != receipt proposed (value or type mismatch)",
                            )
                        if "source" in ef and "source" in rf and not _exact_json_equal(ef["source"], rf["source"]):
                            _add_diag(
                                diags,
                                "missing_ref",
                                f"$.seller.receipt.fields[{joined_fp}].source",
                                "envelope source != receipt source",
                            )
                        if "unit" in ef and "unit" in rf and not _exact_json_equal(ef["unit"], rf["unit"]):
                            _add_diag(
                                diags,
                                "unit",
                                f"$.seller.receipt.fields[{joined_fp}].unit",
                                "envelope unit != receipt unit",
                            )

                # 2.1 checks against M2 seller + M2 manifest + M1A + M3 copy PH
                for fp, exp_unit in sc["expected_2_1_units"].items():
                    fobj = field_by_path.get(fp)
                    if fobj is None:
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp}]", "missing 2.1 field")
                        continue
                    if "unit" in fobj and fobj["unit"] != exp_unit:
                        _add_diag(diags, "unit", f"$.seller.receipt.fields[{fp}].unit", f"expected {exp_unit!r}, got {fobj['unit']!r}")

                expected_composed_title = " | ".join(m2_vals["title_terms"])
                actual_title = field_by_path.get("2.1.title", {}).get("returned")
                if actual_title != expected_composed_title or (m1a_composed_title is not None and actual_title != m1a_composed_title):
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.title]", "title mismatch vs M2 seller title_terms / M1A composed_title")
                if field_by_path.get("2.1.description", {}).get("returned") != m2_manifest["long_detail"]["product_description"]["text"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.description]", "description mismatch vs M2 manifest")
                actual_dims = field_by_path.get("2.1.dimensions_cm", {}).get("returned")
                if (
                    actual_dims != m2_vals["dimensions_cm"]
                    or actual_dims != m1a_facts_by_field.get("dimensions_cm")
                    or actual_dims != m3_facts_by_field.get("dimensions_cm")
                ):
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.dimensions_cm]", "dimensions mismatch vs M2/M1A/M3 seller facts")
                if field_by_path.get("2.1.package_weight_g", {}).get("returned") != m2_vals["package_weight_g"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.package_weight_g]", "package_weight_g mismatch")
                if field_by_path.get("2.1.brand_status", {}).get("returned") != m2_vals["brand_status"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.brand_status]", "brand_status mismatch")
                if field_by_path.get("2.1.category_id", {}).get("returned") != m2_vals["category_id"]:
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.category_id]", "category_id mismatch")
                if not _exact_json_equal(field_by_path.get("2.1.required_attributes", {}).get("returned"), m2_vals["required_attributes"]):
                    _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.1.required_attributes]", "required_attributes mismatch vs M2 seller")

                # Null-preserved unknowns in 2.1 (never coerced to 0 / false / string)
                pkg_dims_obj = field_by_path.get("2.1.packaged_dimensions_cm")
                if pkg_dims_obj is not None and "returned" in pkg_dims_obj and pkg_dims_obj["returned"] is not None:
                    _add_diag(diags, "unknown", "$.seller.receipt.fields[2.1.packaged_dimensions_cm]", f"unknown packaged_dimensions_cm must stay null, got {pkg_dims_obj['returned']!r}")
                pfacts = field_by_path.get("2.1.policy_facts", {}).get("returned")
                if not isinstance(pfacts, dict) or pfacts != {"certification": None, "cod": None, "delivery": None, "returns": None}:
                    _add_diag(diags, "unknown", "$.seller.receipt.fields[2.1.policy_facts]", f"2.1.policy_facts unknowns must all stay null, got {pfacts!r}")

                # Scan 2.1 text fields for en-PH & forbidden claims
                for text_fp in ("2.1.title", "2.1.description", "2.1.brand_status"):
                    val = field_by_path.get(text_fp, {}).get("returned")
                    if isinstance(val, str):
                        _scan_content_text(diags, f"$.seller.receipt.fields[{text_fp}]", val)
                for list_fp, m2_key in (("2.1.search_terms", "search_terms"), ("2.1.hashtags", "hashtags")):
                    vals = field_by_path.get(list_fp, {}).get("returned")
                    exp_list = m2_vals[m2_key]
                    before_scan = len(diags)
                    if isinstance(vals, str):
                        _scan_content_text(diags, f"$.seller.receipt.fields[{list_fp}]", vals)
                        matches_exp = vals in (", ".join(exp_list), " ".join(exp_list))
                        if not matches_exp and len(diags) == before_scan:
                            _add_diag(
                                diags,
                                "seller_mismatch",
                                f"$.seller.receipt.fields[{list_fp}]",
                                f"{list_fp} string {vals!r} != approved {exp_list!r}",
                            )
                    elif isinstance(vals, list) and all(isinstance(x, str) for x in vals):
                        for item_idx, item_str in enumerate(vals):
                            _scan_content_text(diags, f"$.seller.receipt.fields[{list_fp}][{item_idx}]", item_str)
                        if vals != exp_list and len(diags) == before_scan:
                            _add_diag(
                                diags,
                                "seller_mismatch",
                                f"$.seller.receipt.fields[{list_fp}]",
                                f"{list_fp} list {vals!r} != approved {exp_list!r}",
                            )
                    else:
                        _add_diag(
                            diags,
                            "seller_mismatch",
                            f"$.seller.receipt.fields[{list_fp}]",
                            f"{list_fp} must be str or list[str] matching {exp_list!r}, got {vals!r}",
                        )

                # 2.2 visual manifest & claims audit (all 20 fields: cover, 5 slots, 13 modules, claims)
                expected_2_2_digests: dict[str, str] = {
                    "2.2.cover": backend_hash(m2_manifest["main_images"]["cover"]),
                    "2.2.claims": m2_claims["canonical_payload_sha256"],
                }
                manifest_slots = {sl["slot"]: sl for sl in m2_manifest["main_images"]["slots"] if isinstance(sl, dict) and "slot" in sl}
                for slot_name in sc["expected_2_2_slots"]:
                    if slot_name not in manifest_slots:
                        _add_diag(diags, "missing_ref", f"upstream:m2_ph_manifest.slots.{slot_name}", "missing expected slot in m2_ph_manifest")
                    else:
                        expected_2_2_digests[f"2.2.slots.{slot_name}"] = backend_hash(manifest_slots[slot_name])
                manifest_modules = {mod["module"]: mod for mod in m2_manifest["long_detail"]["modules"] if isinstance(mod, dict) and "module" in mod}
                for mod_name in sc["expected_2_2_modules"]:
                    if mod_name not in manifest_modules:
                        _add_diag(diags, "missing_ref", f"upstream:m2_ph_manifest.modules.{mod_name}", "missing expected module in m2_ph_manifest")
                    else:
                        expected_2_2_digests[f"2.2.modules.{mod_name}"] = backend_hash(manifest_modules[mod_name])

                actual_2_2_paths = {fp for fp in field_by_path if fp.startswith("2.2.")}
                extra_2_2 = sorted(actual_2_2_paths - set(expected_2_2_digests.keys()))
                if extra_2_2:
                    _add_diag(diags, "format", "$.seller.receipt.fields[2.2.*]", f"unexpected extra 2.2 fields: {extra_2_2}")
                for fp_22, exp_dig in expected_2_2_digests.items():
                    fobj = field_by_path.get(fp_22)
                    if fobj is None:
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{fp_22}]", f"missing 2.2 field {fp_22}")
                        continue
                    if "unit" in fobj and fobj["unit"] != "sha256":
                        _add_diag(diags, "unit", f"$.seller.receipt.fields[{fp_22}].unit", f"expected 'sha256', got {fobj['unit']!r}")
                    ret_dig = fobj.get("returned")
                    if not isinstance(ret_dig, str) or not HEX64_RE.fullmatch(ret_dig) or ret_dig != exp_dig:
                        _add_diag(
                            diags,
                            "stale_export",
                            f"$.seller.receipt.fields[{fp_22}]",
                            f"2.2 digest mismatch: expected {exp_dig!r}, got {ret_dig!r}",
                        )

                # 2.3 axes & both SKU rows (selected PH-SYN-SKU + sibling SYN-SIBLING-1)
                axes_obj = field_by_path.get("2.3.axes")
                if axes_obj is None:
                    _add_diag(diags, "missing_ref", "$.seller.receipt.fields[2.3.axes]", "missing 2.3.axes field")
                else:
                    if "unit" in axes_obj and axes_obj["unit"] is not None:
                        _add_diag(diags, "unit", "$.seller.receipt.fields[2.3.axes].unit", f"expected None, got {axes_obj['unit']!r}")
                    if not _exact_json_equal(axes_obj.get("returned"), sc["expected_2_3_axes"]):
                        _add_diag(diags, "seller_mismatch", "$.seller.receipt.fields[2.3.axes]", f"2.3.axes mismatch: got {axes_obj.get('returned')!r}")

                sku_exp = sc["selected_sku_2_3_expectations"]
                sib_exp = sc["sibling_sku_2_3_expectations"]
                sib_sid_exp = sib_exp["seller_identity"]
                matched_row_prefixes: set[str] = set()

                def _audit_sku_row(
                    target_sid: dict[str, Any],
                    target_axes: list[str],
                    target_exp: dict[str, Any],
                    missing_code: str,
                    label: str,
                ) -> None:
                    row_prefix = None
                    row_sid_obj: dict[str, Any] | None = None
                    row_sid_val: dict[str, Any] | None = None
                    for fp, fobj in field_by_path.items():
                        if fp.startswith("2.3.rows.") and fp.endswith(".seller_identity"):
                            ret_sid = fobj.get("returned")
                            if isinstance(ret_sid, dict) and ret_sid.get("sku_id") == target_sid["sku_id"]:
                                row_prefix = fp[: -len(".seller_identity")]
                                row_sid_obj = fobj
                                row_sid_val = ret_sid
                                break
                    if row_prefix is None or row_sid_val is None or row_sid_obj is None:
                        _add_diag(diags, missing_code, "$.seller.receipt.fields[2.3.rows]", f"{label} SKU row {target_sid['sku_id']!r} not found")
                        return
                    matched_row_prefixes.add(row_prefix)
                    if "unit" in row_sid_obj and row_sid_obj["unit"] is not None:
                        _add_diag(
                            diags,
                            "unit",
                            f"$.seller.receipt.fields[{row_prefix}.seller_identity].unit",
                            f"expected None, got {row_sid_obj['unit']!r}",
                        )
                    if row_sid_val.get("site") != target_sid["site"]:
                        _add_diag(
                            diags,
                            "site",
                            f"$.seller.receipt.fields[{row_prefix}.seller_identity].site",
                            f"expected {target_sid['site']!r}, got {row_sid_val.get('site')!r}",
                        )
                    for sid_k in ("workspace_id", "seller_shop", "product_id", "sku_id", "sku_revision"):
                        if not _exact_json_equal(row_sid_val.get(sid_k), target_sid[sid_k]):
                            _add_diag(
                                diags,
                                "identity",
                                f"$.seller.receipt.fields[{row_prefix}.seller_identity].{sid_k}",
                                f"expected {target_sid[sid_k]!r}, got {row_sid_val.get(sid_k)!r}",
                            )
                    if set(row_sid_val.keys()) != set(target_sid.keys()):
                        _add_diag(
                            diags,
                            "identity",
                            f"$.seller.receipt.fields[{row_prefix}.seller_identity]",
                            f"unexpected seller_identity keys: {sorted(row_sid_val.keys())}",
                        )

                    row_checks = [
                        (".axis_values", target_axes, None, "seller_mismatch"),
                        (".currency", target_exp["currency"], None, "unit"),
                        (".price_cents", target_exp["price_cents"], target_exp["price_unit"], "unit"),
                        (".floor_cents", target_exp["floor_cents"], target_exp["price_unit"], "unit"),
                        (".floor_inclusive", target_exp["floor_inclusive"], None, "seller_mismatch"),
                        (".lower_bound_cents", target_exp["lower_bound_cents"], target_exp["price_unit"], "unit"),
                        (".stock", target_exp["stock"], target_exp["stock_unit"], "unit"),
                        (".package_weight_g", target_exp["package_weight_g"], target_exp["weight_unit"], "unit"),
                        (".dimensions_cm", target_exp["dimensions_cm"], target_exp["dimensions_unit"], "unit"),
                    ]
                    for suffix, exp_v, exp_u, code in row_checks:
                        rfobj = field_by_path.get(row_prefix + suffix)
                        if rfobj is None:
                            _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{row_prefix + suffix}]", "missing 2.3 field")
                        else:
                            if "unit" in rfobj and rfobj["unit"] != exp_u:
                                _add_diag(diags, "unit", f"$.seller.receipt.fields[{row_prefix + suffix}].unit", f"expected {exp_u!r}, got {rfobj['unit']!r}")
                            if "returned" in rfobj and not _exact_json_equal(rfobj["returned"], exp_v):
                                _add_diag(diags, code, f"$.seller.receipt.fields[{row_prefix + suffix}]", f"expected {exp_v!r}, got {rfobj['returned']!r}")
                    row_pdims = field_by_path.get(row_prefix + ".packaged_dimensions_cm")
                    if row_pdims is None:
                        _add_diag(
                            diags,
                            "missing_ref",
                            f"$.seller.receipt.fields[{row_prefix}.packaged_dimensions_cm]",
                            "missing 2.3 packaged_dimensions_cm field",
                        )
                    else:
                        exp_pdims_unit = target_exp["packaged_dimensions_unit"]
                        if "unit" in row_pdims and row_pdims["unit"] != exp_pdims_unit:
                            _add_diag(
                                diags,
                                "unit",
                                f"$.seller.receipt.fields[{row_prefix}.packaged_dimensions_cm].unit",
                                f"expected {exp_pdims_unit!r}, got {row_pdims['unit']!r}",
                            )
                        if "returned" in row_pdims and row_pdims["returned"] is not None:
                            _add_diag(
                                diags,
                                "unknown",
                                f"$.seller.receipt.fields[{row_prefix}.packaged_dimensions_cm]",
                                f"{label} SKU packaged_dimensions_cm must remain null",
                            )

                _audit_sku_row(expected_seller_id, sc["expected_2_3_selected_axis_values"], sku_exp, "identity", "selected")
                _audit_sku_row(sib_sid_exp, sib_exp["axis_values"], sib_exp, "missing_ref", "sibling")

                # Reject missing or extra rows across 2.1, 2.2, 2.3, and 2.4
                expected_all_field_paths: set[str] = (
                    set(sc["expected_2_1_units"].keys())
                    | set(expected_2_2_digests.keys())
                    | {"2.3.axes"}
                    | {prefix + suffix for prefix in matched_row_prefixes for suffix in all_2_3_suffixes}
                    | set(sc["expected_2_4_slots"])
                )
                extra_field_paths = sorted(set(field_by_path.keys()) - expected_all_field_paths)
                if extra_field_paths:
                    _add_diag(
                        diags,
                        "format",
                        "$.seller.receipt.fields",
                        f"unexpected extra seller receipt field paths: {extra_field_paths}",
                    )

                # 2.4 policy slots verified strictly against tests/workbench/fixtures/m2/ph-policies.json
                expected_sku_rev = {
                    "sku_id": expected_seller_id["sku_id"],
                    "sku_revision": expected_seller_id["sku_revision"],
                }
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
                if not policy_set or expected_sku_rev not in policy_set.get("sku_revisions", []):
                    _add_diag(
                        diags,
                        "seller_mismatch",
                        "$.seller.receipt.fields[2.4.*]",
                        f"approved policy_set missing or inapplicable to {expected_sku_rev!r}",
                    )
                policy_slots_map = policy_set.get("slots", {})
                selected_policy_keys: dict[str, tuple[str, str]] = {}
                for pfp in sc["expected_2_4_slots"]:
                    slot_name = pfp.split(".", 2)[2]
                    fobj = field_by_path.get(pfp)
                    if fobj is None:
                        _add_diag(diags, "missing_ref", f"$.seller.receipt.fields[{pfp}]", "missing 2.4 policy slot")
                        continue
                    if "unit" in fobj and fobj["unit"] is not None:
                        _add_diag(
                            diags,
                            "unit",
                            f"$.seller.receipt.fields[{pfp}].unit",
                            f"expected None for 2.4 policy slot unit, got {fobj['unit']!r}",
                        )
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
                        choice_by_key = {(c["id"], c["version"]): c for c in choices if isinstance(c, dict) and "id" in c and "version" in c}
                        sel = ret_val.get("selection")
                        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
                        matched_choice = choice_by_key.get(key) if key is not None else None
                        if (
                            matched_choice is None
                            or not _exact_json_equal(ret_val.get("terms"), matched_choice.get("terms"))
                            or expected_sku_rev not in matched_choice.get("sku_revisions", [])
                        ):
                            fault_code = "warranty" if slot_name == "warranty_policy" else "seller_mismatch"
                            _add_diag(diags, fault_code, f"$.seller.receipt.fields[{pfp}]", f"policy selection/terms/sku_revisions mismatch vs ph-policies.json: {ret_val!r}")
                        elif isinstance(key[0], str) and isinstance(key[1], str):
                            selected_policy_keys[slot_name] = (key[0], key[1])

                for excl_idx, excl_group in enumerate(policy_set.get("exclusions", [])):
                    if not isinstance(excl_group, list) or not excl_group:
                        continue
                    if all(
                        isinstance(entry, dict)
                        and selected_policy_keys.get(entry.get("slot")) == (entry.get("id"), entry.get("version"))
                        for entry in excl_group
                    ):
                        _add_diag(
                            diags,
                            "seller_mismatch",
                            f"$.seller.receipt.fields[2.4.exclusions[{excl_idx}]]",
                            f"mutually exclusive 2.4 policy combination selected: {excl_group!r}",
                        )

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

            pkg_lsha = pkg.get("listing_sha256")
            if (
                not isinstance(pkg_lsha, str)
                or not HEX64_RE.fullmatch(pkg_lsha)
                or (receipt_raw_sha is not None and pkg_lsha != receipt_raw_sha)
            ):
                _add_diag(diags, "missing_ref", f"{ppath}.listing_sha256", "package listing_sha256 missing/invalid or does not pin accepted listing receipt")
            pkg_dsha = pkg.get("draft_sha256")
            if (
                not isinstance(pkg_dsha, str)
                or not HEX64_RE.fullmatch(pkg_dsha)
                or (draft_sha_from_binding is not None and pkg_dsha != draft_sha_from_binding)
            ):
                _add_diag(diags, "missing_ref", f"{ppath}.draft_sha256", "package draft_sha256 missing/invalid or does not pin binding draft")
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
            if sfacts != derived_seller_facts or sfacts != cc["expected_seller_facts"]:
                _add_diag(diags, "seller_mismatch", f"{ppath}.creative.seller_facts", f"seller_facts mismatch vs M2/M1A/M3 approved title_terms: {sfacts!r}")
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
                actual_shot_specs = [
                    (s.get("shot_id"), s.get("from_ms"), s.get("to_ms"))
                    for s in sb
                    if isinstance(s, dict)
                ]
                expected_shot_specs = [
                    (es["shot_id"], es["from_ms"], es["to_ms"]) for es in cc["expected_shots"]
                ]
                if len(actual_shot_specs) == len(sb) and actual_shot_specs != expected_shot_specs:
                    _add_diag(
                        diags,
                        "timing",
                        f"{ppath}.creative.storyboard",
                        f"storyboard shot specs {actual_shot_specs!r} != expected {expected_shot_specs!r}",
                    )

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
                    if not isinstance(sb_row, dict):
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
    obs_wrap_by_id: dict[str, dict[str, Any]] = {}
    obs_body_by_id: dict[str, dict[str, Any]] = {}
    obs_offsets_by_id: dict[str, list[int]] = {}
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
            if oid in obs_wrap_by_id:
                _add_diag(diags, "duplicate_export", f"{opath}.observation_id", f"duplicate observation_id {oid!r}")
                continue
            obs_wrap_by_id[oid] = owrap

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
                anc_lsha = anchor.get("listing_sha256")
                if (
                    not isinstance(anc_lsha, str)
                    or not HEX64_RE.fullmatch(anc_lsha)
                    or (receipt_raw_sha is not None and anc_lsha != receipt_raw_sha)
                ):
                    _add_diag(diags, "missing_ref", f"{opath}.anchor.listing_sha256", "observation anchor listing_sha256 missing/invalid or mismatch")
                anc_dsha = anchor.get("draft_sha256")
                if (
                    not isinstance(anc_dsha, str)
                    or not HEX64_RE.fullmatch(anc_dsha)
                    or (draft_sha_from_binding is not None and anc_dsha != draft_sha_from_binding)
                ):
                    _add_diag(diags, "missing_ref", f"{opath}.anchor.draft_sha256", "observation anchor draft_sha256 missing/invalid or mismatch")

            obs = owrap.get("observation")
            if not isinstance(obs, dict):
                _add_diag(diags, "format", f"{opath}.observation", "missing observation body")
                continue
            obs_body_by_id[oid] = obs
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
                    if not isinstance(pt, dict):
                        _add_diag(diags, "timing", ptpath, "observation point must be object")
                        continue
                    off, ret, vws = pt.get("offset_ms"), pt.get("retained"), pt.get("viewers")
                    if not (_is_exact_int(off) and _is_exact_int(ret) and _is_exact_int(vws)):
                        _add_diag(diags, "timing", ptpath, "offset_ms, retained, viewers must be exact integers")
                        continue
                    if not (0 <= off < cc["duration_ms"]):
                        _add_diag(diags, "timing", f"{ptpath}.offset_ms", f"offset_ms {off} out of [0, {cc['duration_ms']})")
                    if not (vws > 0 and 0 <= ret <= vws):
                        _add_diag(diags, "unknown", ptpath, f"invalid retention bounds retained={ret} viewers={vws}")
                    offsets.append(off)
                obs_offsets_by_id[oid] = offsets
                if offsets != oc["expected_offsets_ms"]:
                    _add_diag(diags, "timing", f"{opath}.observation.points", f"expected offsets {oc['expected_offsets_ms']}, got {offsets}")

        # Independent sample IDs & comparison parity (only over validated observation bodies)
        if "obs-1" in obs_body_by_id and "obs-2" in obs_body_by_id:
            o1 = obs_wrap_by_id["obs-1"]
            o2 = obs_wrap_by_id["obs-2"]
            o1_body = obs_body_by_id["obs-1"]
            o2_body = obs_body_by_id["obs-2"]
            if o1_body.get("sample_id") == o2_body.get("sample_id"):
                _add_diag(diags, "duplicate_export", "$.observations", "obs-1 and obs-2 must have distinct independent sample_ids")
            if o1.get("comparison") is not None:
                _add_diag(diags, "unknown", "$.observations[obs-1].comparison", "first observation comparison must be null")
            comp = o2.get("comparison")
            if not isinstance(comp, dict) or comp.get("status") != oc["final_comparison_status"] or comp.get("basis") != oc["expected_basis"]:
                _add_diag(diags, "unknown", "$.observations[obs-2].comparison", "second observation must have COMPARED same-window comparison")
            else:
                p1 = o1_body.get("points")
                p2 = o2_body.get("points")
                if (
                    isinstance(p1, list)
                    and isinstance(p2, list)
                    and len(p1) == len(p2)
                    and all(
                        isinstance(a, dict)
                        and isinstance(b, dict)
                        and all(k in a for k in ("offset_ms", "retained", "viewers"))
                        and all(k in b for k in ("offset_ms", "retained", "viewers"))
                        for a, b in zip(p1, p2)
                    )
                ):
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
                else:
                    _add_diag(diags, "unknown", "$.observations[obs-2].comparison.points", "malformed observation points for comparison")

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
                o1_wrap = obs_wrap_by_id.get("obs-1")
                o1_sha = o1_wrap.get("evidence_sha256") if isinstance(o1_wrap, dict) else None
                if not o1_sha or factor.get("evidence_sha256") != o1_sha:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor.evidence_sha256", "factor evidence_sha256 must match obs-1")
                if factor.get("signal") != cit_exp["signal"] or factor.get("limitation") != cit_exp["limitation"]:
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor", "factor signal/limitation mismatch")
                factor_note = factor.get("note")
                o1_body = obs_body_by_id.get("obs-1")
                if _is_non_empty_str(factor_note):
                    _scan_content_text(diags, "$.packages[v2].citation.factor.note", factor_note)
                    if isinstance(o1_body, dict) and _is_non_empty_str(o1_body.get("note")) and factor_note != o1_body["note"]:
                        _add_diag(
                            diags,
                            "hook_attribution",
                            "$.packages[v2].citation.factor.note",
                            f"factor note {factor_note!r} != cited observation note {o1_body['note']!r}",
                        )
                else:
                    _add_diag(diags, "format", "$.packages[v2].citation.factor.note", "factor note missing")

                # Factor [from_ms, to_ms) must be nonempty, inside bound shot, and include an observed offset
                v1_sb = v1.get("creative", {}).get("storyboard")
                v1_shots = {s.get("shot_id"): s for s in v1_sb if isinstance(s, dict)} if isinstance(v1_sb, list) else {}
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
                elif isinstance(o1_body, dict):
                    cited_offsets = obs_offsets_by_id.get("obs-1", [])
                    if not any(ffm <= off < ftm for off in cited_offsets):
                        _add_diag(
                            diags,
                            "timing",
                            "$.packages[v2].citation.factor",
                            f"factor interval [{ffm}, {ftm}) does not include any observed offset from obs-1: {cited_offsets!r}",
                        )

                cit_fsha = cit.get("factor_sha256")
                cit_csha = cit.get("change_sha256")
                if not isinstance(cit_fsha, str) or not HEX64_RE.fullmatch(cit_fsha):
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.factor_sha256", f"invalid factor_sha256: {cit_fsha!r}")
                if not isinstance(cit_csha, str) or not HEX64_RE.fullmatch(cit_csha):
                    _add_diag(diags, "hook_attribution", "$.packages[v2].citation.change_sha256", f"invalid change_sha256: {cit_csha!r}")

                if (
                    change.get("version_id") != cit_exp["source_version_id"]
                    or change.get("version_sha256") != v1.get("sha256")
                    or change.get("factor_id") != cit.get("factor_id")
                    or change.get("factor_sha256") != cit_fsha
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
            if oid in obs_wrap_by_id and ("content_observation", oid) in sr_map:
                if sr_map[("content_observation", oid)] != obs_wrap_by_id[oid].get("evidence_sha256"):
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

        all_steps_valid_dicts = all(
            isinstance(s, dict) and isinstance(s.get("visible"), str) for s in steps
        )
        if not all_steps_valid_dicts:
            _add_diag(diags, "format", "$.steps", "every step must be an object with string visible field")
        elif isinstance(doc_head, str):
            reconstructed = (
                f"{tp['header_prefix']}{doc_head}\n"
                + tp["step_joiner"].join(s["visible"] for s in steps)
                + tp["trailing_newline"]
            )
            if ph_txt != reconstructed and not any(d["code"] in ("stale_export", "wrong_head") for d in diags):
                _add_diag(
                    diags,
                    "stale_export",
                    "PH.txt",
                    "PH.txt does not match commit_head + PH.json steps[].visible byte-for-byte",
                )

        # Bounded chrome allowlist (no unconstrained ASCII content, digest, interval, or count wildcards)
        chrome_exact = set(cp["allowed_visible_chrome_exact"])
        chrome_regexes = [re.compile(pat) for pat in cp["allowed_visible_chrome_patterns"]]

        # Derive exact verified expected visible lines from approved spec/matrices + validated JSON
        expected_seller_line = (
            f"{expected_seller_id['seller_shop']} · {expected_seller_id['product_id']} · "
            f"{expected_seller_id['sku_id']} · 修订 {expected_seller_id['sku_revision']}"
        )
        expected_price_line = f"{sc['price_cents']} {ec['unit']} · 库存 {sc['stock']}"
        expected_receipt_line = (
            f"上架回执 SHA-256 · {canonical_receipt_raw_sha}"
            if isinstance(canonical_receipt_raw_sha, str) and HEX64_RE.fullmatch(canonical_receipt_raw_sha)
            else ""
        )

        v1_canonical_sha = semantic_sha256(pkg_by_id["v1"], exclude_key="sha256") if "v1" in pkg_by_id else ""
        v2_canonical_sha = semantic_sha256(pkg_by_id["v2"], exclude_key="sha256") if "v2" in pkg_by_id else ""
        cit_exp = cc["v2_citation_contract"]
        expected_fact_lines = {f"{fk} · {fv}" for fk, fv in derived_seller_facts.items()}

        def _fmt_obs_line(obs_body: dict[str, Any] | None) -> str:
            if not isinstance(obs_body, dict):
                return ""
            pts_list = obs_body.get("points")
            if not isinstance(pts_list, list) or len(pts_list) != 2:
                return ""
            if not all(
                isinstance(p, dict)
                and _is_exact_int(p.get("offset_ms"))
                and _is_exact_int(p.get("retained"))
                and _is_exact_int(p.get("viewers"))
                for p in pts_list
            ):
                return ""
            return " ｜ ".join(f"{p['offset_ms']} ms · {p['retained']}/{p['viewers']}" for p in pts_list)

        expected_obs1_counts = _fmt_obs_line(obs_body_by_id.get("obs-1"))
        expected_obs2_counts = _fmt_obs_line(obs_body_by_id.get("obs-2"))
        expected_comp_lines: list[str] = []
        o1_body_vis = obs_body_by_id.get("obs-1")
        o2_body_vis = obs_body_by_id.get("obs-2")
        o1_pts = o1_body_vis.get("points") if isinstance(o1_body_vis, dict) else None
        o2_pts = o2_body_vis.get("points") if isinstance(o2_body_vis, dict) else None
        if (
            isinstance(o1_pts, list)
            and isinstance(o2_pts, list)
            and len(o1_pts) == len(o2_pts)
            and all(
                isinstance(a, dict)
                and isinstance(b, dict)
                and _is_exact_int(a.get("offset_ms"))
                and _is_exact_int(a.get("retained"))
                and _is_exact_int(a.get("viewers"))
                and _is_exact_int(b.get("retained"))
                and _is_exact_int(b.get("viewers"))
                for a, b in zip(o1_pts, o2_pts)
            )
        ):
            expected_comp_lines = [
                f"{a['offset_ms']} ms · V1 {a['retained']}/{a['viewers']} · V2 {b['retained']}/{b['viewers']}"
                for a, b in zip(o1_pts, o2_pts)
            ]

        # Build exact ordered block expectations from validated JSON (bound per version, observation, citation, and shot)
        def _build_expected_pkg_card(pid_k: str, pkg_sha: str) -> tuple[list[str], list[str]] | None:
            pkg_obj = pkg_by_id.get(pid_k)
            if not isinstance(pkg_obj, dict) or not pkg_sha:
                return None
            cr = pkg_obj.get("creative")
            if not isinstance(cr, dict):
                return None
            dur_val = cr.get("duration_ms")
            hooks_obj = cr.get("hooks")
            sb_obj = cr.get("storyboard")
            if not _is_exact_int(dur_val) or not isinstance(hooks_obj, dict) or not isinstance(sb_obj, list):
                return None
            exp_lines: list[str] = [
                f"{pid_k} · {cc['basis']}",
                f"SHA-256 {pkg_sha}",
                f"synthetic_material=true · {dur_val} ms",
            ]
            slot_kinds: list[str] = ["header", "sha", "timing"]
            sel_h = cr.get("selected_hook_id")
            for hid in cc["hook_ids"]:
                hobj = hooks_obj.get(hid)
                if not isinstance(hobj, dict) or not isinstance(hobj.get("text"), str) or not isinstance(hobj.get("fact_ref"), str):
                    return None
                prefix = "已选 " if hid == sel_h else ""
                exp_lines.append(f"{prefix}{hid} {hobj['text']} · {hobj['fact_ref']}")
                slot_kinds.append("hook")
            for shot in sb_obj:
                if not isinstance(shot, dict):
                    return None
                sid_v = shot.get("shot_id")
                fms_v, tms_v = shot.get("from_ms"), shot.get("to_ms")
                vd_v = shot.get("visual_direction")
                sp_v = shot.get("spoken_line")
                cap_v = shot.get("caption")
                fref_v = shot.get("fact_ref")
                if not (
                    isinstance(sid_v, str)
                    and _is_exact_int(fms_v)
                    and _is_exact_int(tms_v)
                    and isinstance(vd_v, str)
                    and isinstance(sp_v, str)
                    and isinstance(cap_v, str)
                    and isinstance(fref_v, str)
                    and fref_v in derived_seller_facts
                ):
                    return None
                exp_lines.extend(
                    [
                        f"{sid_v} · [{fms_v}, {tms_v}) ms",
                        vd_v,
                        f"口播 · {sp_v}",
                        f"字幕 · {cap_v}",
                        f"{fref_v} · {derived_seller_facts[fref_v]}",
                    ]
                )
                slot_kinds.extend(["timing", "visual", "spoken", "caption", "fact"])
            return exp_lines, slot_kinds

        expected_pkg_cards: dict[str, tuple[list[str], list[str]]] = {}
        for pid_k, pkg_sha in (("v1", v1_canonical_sha), ("v2", v2_canonical_sha)):
            built_card = _build_expected_pkg_card(pid_k, pkg_sha)
            if built_card is not None:
                expected_pkg_cards[pid_k] = built_card

        expected_citation_block: tuple[list[str], list[str]] | None = None
        if "v2" in pkg_by_id and isinstance(pkg_by_id["v2"].get("citation"), dict):
            v2_cit = pkg_by_id["v2"]["citation"]
            v2_fac = v2_cit.get("factor")
            v2_chg = v2_cit.get("change")
            if (
                isinstance(v2_fac, dict)
                and isinstance(v2_chg, dict)
                and isinstance(v2_cit.get("change_id"), str)
                and isinstance(v2_cit.get("factor_id"), str)
                and isinstance(v2_chg.get("field_path"), str)
                and isinstance(v2_chg.get("before"), str)
                and isinstance(v2_chg.get("after"), str)
                and isinstance(v2_chg.get("rationale"), str)
                and isinstance(v2_fac.get("category"), str)
                and isinstance(v2_fac.get("version_id"), str)
                and isinstance(v2_fac.get("version_sha256"), str)
                and isinstance(v2_fac.get("shot_id"), str)
                and _is_exact_int(v2_fac.get("from_ms"))
                and _is_exact_int(v2_fac.get("to_ms"))
                and isinstance(v2_fac.get("observation_id"), str)
                and isinstance(v2_fac.get("note"), str)
                and isinstance(v2_fac.get("signal"), str)
                and isinstance(v2_fac.get("limitation"), str)
                and isinstance(v2_fac.get("evidence_sha256"), str)
            ):
                expected_citation_block = (
                    [
                        f"开场变更 · {v2_cit['change_id']}",
                        f"{v2_chg['field_path']} · {v2_chg['before']} → {v2_chg['after']} · {v2_chg['rationale']}",
                        "其他创意字段与商家事实保持不变",
                        f"{v2_cit['factor_id']} · {v2_fac['category']} · {v2_fac['version_id']} · {v2_fac['version_sha256']}",
                        f"{v2_fac['shot_id']} · [{v2_fac['from_ms']}, {v2_fac['to_ms']}) ms · {v2_fac['observation_id']}",
                        f"{v2_fac['note']} · {v2_fac['signal']} · {v2_fac['limitation']}",
                        f"证据 {v2_fac['evidence_sha256']}",
                    ],
                    ["citation", "citation", "citation", "citation", "timing", "factor_note", "evidence"],
                )

        expected_obs1_block: list[str] | None = (
            [
                "v1 · obs-1",
                v1_canonical_sha,
                f"{oc['expected_samples']['obs-1']} · {oc['expected_basis']}",
                expected_obs1_counts,
                "暂停对比 · 等待同口径证据",
            ]
            if v1_canonical_sha and expected_obs1_counts
            else None
        )
        expected_obs2_block: list[str] | None = (
            [
                "v2 · obs-2",
                v2_canonical_sha,
                f"{oc['expected_samples']['obs-2']} · {oc['expected_basis']}",
                expected_obs2_counts,
                "同口径独立样本 · 留存人数 / 观看人数",
                *expected_comp_lines,
            ]
            if v2_canonical_sha and expected_obs2_counts and len(expected_comp_lines) == 2
            else None
        )

        # Validate matching PARTIAL obs-missing API reply before visible partial block binding
        partial_vid = oc["partial_version_id"]
        partial_oid = oc["partial_observation_id"]
        partial_sample_id = oc["partial_sample_id"]
        partial_blocker = oc["partial_blocker_code"]
        partial_comp_status = oc["partial_comparison_status"]
        partial_exp_pts = oc["partial_expected_points"]
        expected_partial_block: list[str] | None = None

        api_rows = ph_doc.get("api")
        if not isinstance(api_rows, list) or not api_rows:
            _add_diag(diags, "missing_ref", "$.api", "missing API replay trace")
        else:
            partial_matches: list[tuple[int, dict[str, Any]]] = []
            for aidx, row in enumerate(api_rows):
                rep = row.get("reply") if isinstance(row, dict) else None
                if not isinstance(rep, dict):
                    continue
                req_obj = rep.get("request")
                req_choices = req_obj.get("choices") if isinstance(req_obj, dict) else None
                data_obj = rep.get("data")
                data_oid = data_obj.get("observation_id") if isinstance(data_obj, dict) else None
                if rep.get("status") == "PARTIAL" and (
                    (isinstance(req_choices, dict) and req_choices.get("observation_id") == partial_oid)
                    or data_oid == partial_oid
                ):
                    partial_matches.append((aidx, rep))

            if len(partial_matches) == 0:
                _add_diag(
                    diags,
                    "unknown",
                    "$.api",
                    f"missing PARTIAL {partial_oid} reply holding {partial_blocker} in API trace",
                )
            elif len(partial_matches) > 1:
                _add_diag(
                    diags,
                    "duplicate_export",
                    "$.api",
                    f"duplicate PARTIAL {partial_oid} replies in API trace (count={len(partial_matches)})",
                )
            else:
                p_aidx, p_rep = partial_matches[0]
                p_path = f"$.api[{p_aidx}].reply"
                p_req = p_rep.get("request")
                p_choices = p_req.get("choices") if isinstance(p_req, dict) else None
                if (
                    not isinstance(p_req, dict)
                    or p_req.get("operation") != "observe"
                    or not isinstance(p_choices, dict)
                    or p_choices.get("version_id") != partial_vid
                    or p_choices.get("observation_id") != partial_oid
                ):
                    _add_diag(
                        diags,
                        "unknown",
                        f"{p_path}.request",
                        f"partial reply request must observe ({partial_vid}, {partial_oid})",
                    )
                if p_rep.get("block") != partial_blocker or partial_blocker not in (p_rep.get("blockers") or []):
                    _add_diag(
                        diags,
                        "unknown",
                        p_path,
                        f"partial reply missing blocker {partial_blocker!r}",
                    )
                p_data = p_rep.get("data")
                if not isinstance(p_data, dict):
                    _add_diag(diags, "format", f"{p_path}.data", "partial reply data must be object")
                else:
                    if p_data.get("observation_id") != partial_oid:
                        _add_diag(
                            diags,
                            "unknown",
                            f"{p_path}.data.observation_id",
                            f"expected {partial_oid!r}, got {p_data.get('observation_id')!r}",
                        )
                    p_ev = p_data.get("evidence_sha256")
                    if not isinstance(p_ev, str) or not HEX64_RE.fullmatch(p_ev):
                        _add_diag(
                            diags,
                            "missing_ref",
                            f"{p_path}.data.evidence_sha256",
                            "partial reply missing valid 64-hex evidence_sha256",
                        )
                    p_comp = p_data.get("comparison")
                    if (
                        not isinstance(p_comp, dict)
                        or p_comp.get("status") != partial_comp_status
                        or p_comp.get("reason") != partial_blocker
                    ):
                        _add_diag(
                            diags,
                            "unknown",
                            f"{p_path}.data.comparison",
                            f"partial comparison must be HELD with reason {partial_blocker!r}, got {p_comp!r}",
                        )
                    p_obs = p_data.get("observation")
                    if not isinstance(p_obs, dict):
                        _add_diag(diags, "format", f"{p_path}.data.observation", "partial observation body must be object")
                    else:
                        if p_obs.get("version_id") != partial_vid:
                            _add_diag(
                                diags,
                                "unknown",
                                f"{p_path}.data.observation.version_id",
                                f"expected {partial_vid!r}, got {p_obs.get('version_id')!r}",
                            )
                        p_vsha = p_obs.get("version_sha256")
                        if not isinstance(p_vsha, str) or not HEX64_RE.fullmatch(p_vsha):
                            _add_diag(
                                diags,
                                "missing_ref",
                                f"{p_path}.data.observation.version_sha256",
                                "partial observation missing valid 64-hex version_sha256",
                            )
                        elif v2_canonical_sha and p_vsha != v2_canonical_sha:
                            _add_diag(
                                diags,
                                "stale_export",
                                f"{p_path}.data.observation.version_sha256",
                                f"partial version_sha256 {p_vsha!r} != v2 canonical sha256 {v2_canonical_sha!r}",
                            )
                        if p_obs.get("sample_id") != partial_sample_id:
                            _add_diag(
                                diags,
                                "unknown",
                                f"{p_path}.data.observation.sample_id",
                                f"expected {partial_sample_id!r}, got {p_obs.get('sample_id')!r}",
                            )
                        if "basis" not in p_obs or p_obs["basis"] is not None:
                            _add_diag(
                                diags,
                                "unknown",
                                f"{p_path}.data.observation.basis",
                                f"partial observation basis must be explicit null, got {p_obs.get('basis')!r}",
                            )
                        p_pts = p_obs.get("points")
                        pts_valid = (
                            isinstance(p_pts, list)
                            and len(p_pts) == len(partial_exp_pts)
                            and all(
                                isinstance(pt, dict)
                                and _is_exact_int(pt.get("offset_ms"))
                                and _is_exact_int(pt.get("retained"))
                                and _is_exact_int(pt.get("viewers"))
                                and pt["viewers"] > 0
                                and 0 <= pt["retained"] <= pt["viewers"]
                                and pt["offset_ms"] == exp_pt["offset_ms"]
                                and pt["retained"] == exp_pt["retained"]
                                and pt["viewers"] == exp_pt["viewers"]
                                for pt, exp_pt in zip(p_pts, partial_exp_pts)
                            )
                        )
                        if not pts_valid:
                            _add_diag(
                                diags,
                                "unknown",
                                f"{p_path}.data.observation.points",
                                f"partial observation points mismatch: got {p_pts!r}, expected {partial_exp_pts!r}",
                            )
                        expected_partial_counts = _fmt_obs_line(p_obs)
                        if v2_canonical_sha and expected_partial_counts:
                            expected_partial_block = [
                                f"{partial_vid} · {partial_oid}",
                                v2_canonical_sha,
                                f"{partial_sample_id} · 口径未知",
                                expected_partial_counts,
                                f"暂停对比 · {partial_blocker}",
                            ]

        # Only step-level seller/receipt lines are allowed outside bound package/citation/observation blocks
        step_header_verified_lines: set[str] = {
            ln
            for ln in (expected_seller_line, expected_price_line, expected_receipt_line)
            if ln
        }

        hook_line_re = re.compile(r"^(?:已选 )?(h-[123]) (.+) · (title-[123])$")
        spoken_line_re = re.compile(r"^口播 · (.+)$")
        caption_line_re = re.compile(r"^字幕 · (.+)$")
        fact_line_re = re.compile(r"^(title-[123]) · (.+)$")
        seller_line_re = re.compile(r"^.+ · .+ · .+ · 修订 \d+$")
        price_line_re = re.compile(r"^\d+ .+ · 库存 \d+$")
        digest_line_re = re.compile(r"^(?:上架回执 SHA-256 · |SHA-256 |证据 )?[0-9a-f]{64}$")
        factor_line_re = re.compile(r"^factor · ")
        interval_line_re = re.compile(r"^(?:first|second) · \[\d+, \d+\) ms(?: · obs-\d+)?$")
        counts_line_re = re.compile(r"^(?:\d+ ms · \d+/\d+ ｜ \d+ ms · \d+/\d+|\d+ ms · V1 \d+/\d+ · V2 \d+/\d+)$")
        duration_row_re = re.compile(r"^synthetic_material=(?:true|false) · \d+ ms$")
        sample_row_re = re.compile(r"^obs-(?:\d+|missing)-sample · (?:same-window|口径未知)$")
        change_row_re = re.compile(r"^(?:开场变更 · .+|selected_hook_id · h-[123] → h-[123] · .+)$")
        unbound_header_re = re.compile(r"^v[12] · (?:planned_fixture|obs-\d+|obs-missing|h-[123](?: · .+ · .+)?)$")

        has_partial_stage = False
        last_idx = len(steps) - 1
        content_fault_codes = frozenset(
            {"locale", "medical", "warranty", "certification", "publication", "commercial", "native", "release"}
        )

        def _scan_card_content_line(lpath: str, ln: str, kind: str) -> bool:
            before = len(diags)
            if kind == "hook":
                hm = hook_line_re.fullmatch(ln)
                _scan_content_text(diags, lpath, hm.group(2) if hm else ln)
            elif kind == "spoken":
                sm = spoken_line_re.fullmatch(ln)
                _scan_content_text(diags, lpath, sm.group(1) if sm else ln)
            elif kind == "caption":
                cm = caption_line_re.fullmatch(ln)
                _scan_content_text(diags, lpath, cm.group(1) if cm else ln)
            elif kind == "fact":
                fm = fact_line_re.fullmatch(ln)
                _scan_content_text(diags, lpath, fm.group(2) if fm else ln)
            elif kind == "visual":
                _scan_content_text(diags, lpath, ln)
            return any(d["code"] in content_fault_codes for d in diags[before:])

        def _find_block_starts(
            lines: list[str],
            header: str,
            *,
            preview_anchors: tuple[str, ...] = (),
        ) -> tuple[list[int], list[int]]:
            """Find card starts for header and record immediately preceding local preview title duplicates."""
            starts: list[int] = []
            preview_indices: list[int] = []
            for idx_i, line_v in enumerate(lines):
                if line_v != header:
                    continue
                if (
                    preview_anchors
                    and idx_i > 0
                    and lines[idx_i - 1] in preview_anchors
                    and idx_i + 1 < len(lines)
                    and lines[idx_i + 1] == header
                ):
                    preview_indices.append(idx_i)
                    continue
                starts.append(idx_i)
            return starts, preview_indices

        for sidx, step in enumerate(steps):
            if not isinstance(step, dict) or not isinstance(step.get("visible"), str):
                _add_diag(diags, "format", f"$.steps[{sidx}]", "step must be object with string visible field")
                continue
            vis = step["visible"]
            stage = step.get("stage", "") if isinstance(step.get("stage"), str) else ""
            vlines = [ln.strip() for ln in vis.splitlines() if ln.strip()]
            vset = set(vlines)

            # Positive required invariants on every step
            if tp["required_simulation_badge"] not in vset:
                _add_diag(
                    diags,
                    "simulation",
                    f"$.steps[{sidx}].visible",
                    "required synthetic simulation badge missing from visible step text",
                )
            if tp["required_signoff_line"] not in vset:
                _add_diag(
                    diags,
                    "commercial",
                    f"$.steps[{sidx}].visible",
                    "required execution/commercial/native false signoff line missing",
                )
            if "3 ↔ 7 · 内容复核" in vset and tp["required_noncausal_line"] not in vset:
                _add_diag(
                    diags,
                    "simulation",
                    f"$.steps[{sidx}].visible",
                    "required non-causal planning/observation disclaimer missing from content review step",
                )
            if expected_seller_line not in vset:
                _add_diag(
                    diags,
                    "identity",
                    f"$.steps[{sidx}].visible",
                    f"approved seller identity line missing: {expected_seller_line!r}",
                )
            if "SIMULATED_DRY_RUN_ACCEPTED" not in vset:
                _add_diag(
                    diags,
                    "seller_mismatch",
                    f"$.steps[{sidx}].visible",
                    "SIMULATED_DRY_RUN_ACCEPTED missing from visible step text",
                )
            if "reuse_allowed=true" not in vset:
                _add_diag(
                    diags,
                    "seller_mismatch",
                    f"$.steps[{sidx}].visible",
                    "reuse_allowed=true missing from visible step text",
                )
            if expected_price_line not in vset:
                _add_diag(
                    diags,
                    "unit",
                    f"$.steps[{sidx}].visible",
                    f"approved price/unit/stock line missing: {expected_price_line!r}",
                )
            if expected_receipt_line and expected_receipt_line not in vset:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible",
                    f"pinned receipt SHA-256 line missing: {expected_receipt_line!r}",
                )

            bound_indices: set[int] = set()

            # A. Package card blocks (v1 / v2): bind every row to its version & shot with exact order and multiplicity
            for pid_k in ("v1", "v2"):
                card_header = f"{pid_k} · {cc['basis']}"
                card_starts = [i for i, ln in enumerate(vlines) if ln == card_header]
                if len(card_starts) > 1:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[{pid_k}]",
                        f"duplicate {card_header!r} card in step {sidx} (count={len(card_starts)})",
                    )
                if sidx == last_idx and len(card_starts) != 1:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[{pid_k}]",
                        f"expected exactly 1 {card_header!r} card in final step, found {len(card_starts)}",
                    )
                exp_card_pair = expected_pkg_cards.get(pid_k)
                for c_start in card_starts:
                    try:
                        c_end = vlines.index("脚本与商家事实", c_start + 1)
                    except ValueError:
                        _add_diag(
                            diags,
                            "stale_export",
                            f"$.steps[{sidx}].visible[{pid_k}]",
                            f"unterminated {card_header!r} card (missing '脚本与商家事实')",
                        )
                        continue
                    bound_indices.update(range(c_start, c_end + 1))
                    actual_card = vlines[c_start:c_end]
                    if exp_card_pair is None:
                        for offset_k, act_ln in enumerate(actual_card):
                            lpath_fb = f"$.steps[{sidx}].visible[{c_start + offset_k}]"
                            if (
                                offset_k == 0
                                or digest_line_re.fullmatch(act_ln)
                                or duration_row_re.fullmatch(act_ln)
                                or interval_line_re.fullmatch(act_ln)
                            ):
                                continue
                            if hook_line_re.fullmatch(act_ln):
                                _scan_card_content_line(lpath_fb, act_ln, "hook")
                            elif spoken_line_re.fullmatch(act_ln):
                                _scan_card_content_line(lpath_fb, act_ln, "spoken")
                            elif caption_line_re.fullmatch(act_ln):
                                _scan_card_content_line(lpath_fb, act_ln, "caption")
                            elif fact_line_re.fullmatch(act_ln):
                                _scan_card_content_line(lpath_fb, act_ln, "fact")
                            else:
                                _scan_card_content_line(lpath_fb, act_ln, "visual")
                        continue
                    exp_lines, slot_kinds = exp_card_pair
                    if len(actual_card) != len(exp_lines):
                        for offset_k, act_ln in enumerate(actual_card):
                            if hook_line_re.fullmatch(act_ln):
                                _scan_card_content_line(f"$.steps[{sidx}].visible[{c_start + offset_k}]", act_ln, "hook")
                            elif spoken_line_re.fullmatch(act_ln):
                                _scan_card_content_line(f"$.steps[{sidx}].visible[{c_start + offset_k}]", act_ln, "spoken")
                            elif caption_line_re.fullmatch(act_ln):
                                _scan_card_content_line(f"$.steps[{sidx}].visible[{c_start + offset_k}]", act_ln, "caption")
                        _add_diag(
                            diags,
                            "stale_export",
                            f"$.steps[{sidx}].visible[{pid_k}]",
                            f"package card {pid_k} row count/multiplicity mismatch: got {len(actual_card)}, expected {len(exp_lines)}",
                        )
                        continue
                    for offset_k, (act_ln, exp_ln, skind) in enumerate(zip(actual_card, exp_lines, slot_kinds)):
                        lpath = f"$.steps[{sidx}].visible[{c_start + offset_k}]"
                        had_content_fault = False
                        if skind in ("hook", "visual", "spoken", "caption", "fact"):
                            had_content_fault = _scan_card_content_line(lpath, act_ln, skind)
                        if act_ln != exp_ln:
                            if had_content_fault:
                                continue
                            if skind == "timing":
                                _add_diag(
                                    diags,
                                    "timing",
                                    lpath,
                                    f"displayed {pid_k} timing {act_ln!r} != validated JSON {exp_ln!r}",
                                )
                            elif skind == "fact":
                                _add_diag(
                                    diags,
                                    "seller_mismatch",
                                    lpath,
                                    f"displayed {pid_k} seller fact {act_ln!r} != approved {exp_ln!r}",
                                )
                            else:
                                _add_diag(
                                    diags,
                                    "stale_export",
                                    lpath,
                                    f"displayed {pid_k} row[{offset_k}] {act_ln!r} != validated JSON {exp_ln!r}",
                                )

            # B. V2 citation & change block (bound in exact order to validated JSON v2.citation)
            cit_header = f"开场变更 · {cit_exp['change_id']}"
            cit_starts = [i for i, ln in enumerate(vlines) if ln == cit_header]
            if len(cit_starts) > 1:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible[citation]",
                    f"duplicate citation block in step {sidx} (count={len(cit_starts)})",
                )
            if sidx == last_idx and len(cit_starts) != 1:
                _add_diag(
                    diags,
                    "hook_attribution",
                    f"$.steps[{sidx}].visible[citation]",
                    f"expected exactly 1 citation block in final step, found {len(cit_starts)}",
                )
            for cit_start in cit_starts:
                try:
                    cit_end = vlines.index("引用与变更记录", cit_start + 1)
                except ValueError:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[citation]",
                        "unterminated citation block (missing '引用与变更记录')",
                    )
                    continue
                bound_indices.update(range(cit_start, cit_end + 1))
                actual_cit = vlines[cit_start:cit_end]
                if expected_citation_block is None:
                    continue
                exp_cit_lines, cit_kinds = expected_citation_block
                if len(actual_cit) != len(exp_cit_lines):
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[citation]",
                        f"citation block row count mismatch: got {len(actual_cit)}, expected {len(exp_cit_lines)}",
                    )
                    continue
                for offset_k, (act_ln, exp_ln, ckind) in enumerate(zip(actual_cit, exp_cit_lines, cit_kinds)):
                    lpath = f"$.steps[{sidx}].visible[{cit_start + offset_k}]"
                    if ckind == "factor_note":
                        b_note = len(diags)
                        note_part = act_ln.split(" · ", 1)[0]
                        _scan_content_text(diags, lpath, note_part)
                        if act_ln != exp_ln and not any(d["code"] in content_fault_codes for d in diags[b_note:]):
                            _add_diag(
                                diags,
                                "hook_attribution",
                                lpath,
                                f"displayed factor note/signal {act_ln!r} != validated JSON {exp_ln!r}",
                            )
                    elif act_ln != exp_ln:
                        if ckind == "timing":
                            _add_diag(
                                diags,
                                "timing",
                                lpath,
                                f"displayed factor window {act_ln!r} != validated JSON {exp_ln!r}",
                            )
                        elif ckind == "evidence":
                            _add_diag(
                                diags,
                                "stale_export",
                                lpath,
                                f"displayed factor evidence {act_ln!r} != validated JSON {exp_ln!r}",
                            )
                        else:
                            _add_diag(
                                diags,
                                "hook_attribution",
                                lpath,
                                f"displayed citation row[{offset_k}] {act_ln!r} != validated JSON {exp_ln!r}",
                            )

            # C. Observation blocks bound to their exact version & observation (v1·obs-1, v2·obs-2+comparison, partial)
            # Consume legitimate local content-preview summary labels strictly in their local preview context
            if stage == "content_v1-preview":
                v1_preview_lbl = f"v1 · {cc['expected_selected_hooks']['v1']}"
                for p_idx in range(1, len(vlines) - 1):
                    if (
                        vlines[p_idx] == v1_preview_lbl
                        and vlines[p_idx - 1] == "模拟提交前核对"
                        and vlines[p_idx + 1] == "3 ↔ 7 · 内容复核"
                    ):
                        bound_indices.add(p_idx)
                        break
            elif stage == "content_v2-preview":
                v2_preview_lbl = f"v2 · {cc['expected_selected_hooks']['v2']} · {cit_exp['factor_id']} · {cit_exp['change_id']}"
                for p_idx in range(1, len(vlines) - 1):
                    if (
                        vlines[p_idx] == v2_preview_lbl
                        and vlines[p_idx - 1] == "模拟提交前核对"
                        and vlines[p_idx + 1] == "3 ↔ 7 · 内容复核"
                    ):
                        bound_indices.add(p_idx)
                        break

            obs1_anchors = ("模拟提交前核对",) if stage == "observe-preview" else ()
            obs1_starts, obs1_previews = _find_block_starts(vlines, "v1 · obs-1", preview_anchors=obs1_anchors)
            if len(obs1_starts) > 1:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible[obs-1]",
                    f"duplicate v1 · obs-1 block in step {sidx}",
                )
            if sidx == last_idx and len(obs1_starts) != 1:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible[obs-1]",
                    f"expected exactly 1 v1 · obs-1 block in final step, found {len(obs1_starts)}",
                )
            if len(obs1_starts) == 1:
                bound_indices.update(obs1_previews)
            for o1_start in obs1_starts:
                if expected_obs1_block is None:
                    bound_indices.update(range(o1_start, min(o1_start + 5, len(vlines))))
                    continue
                actual_o1 = vlines[o1_start : o1_start + len(expected_obs1_block)]
                bound_indices.update(range(o1_start, o1_start + len(actual_o1)))
                if actual_o1 != expected_obs1_block:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[obs-1]",
                        f"v1 · obs-1 block mismatch: got {actual_o1!r}, expected {expected_obs1_block!r}",
                    )

            obs2_anchors = ("模拟提交前核对",) if stage == "observe-preview" else ()
            obs2_starts, obs2_previews = _find_block_starts(vlines, "v2 · obs-2", preview_anchors=obs2_anchors)
            if len(obs2_starts) > 1:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible[obs-2]",
                    f"duplicate v2 · obs-2 block in step {sidx}",
                )
            if sidx == last_idx and len(obs2_starts) != 1:
                _add_diag(
                    diags,
                    "stale_export",
                    f"$.steps[{sidx}].visible[obs-2]",
                    f"expected exactly 1 v2 · obs-2 block in final step, found {len(obs2_starts)}",
                )
            if len(obs2_starts) == 1:
                bound_indices.update(obs2_previews)
            for o2_start in obs2_starts:
                if expected_obs2_block is None:
                    bound_indices.update(range(o2_start, min(o2_start + 7, len(vlines))))
                    continue
                actual_o2 = vlines[o2_start : o2_start + len(expected_obs2_block)]
                bound_indices.update(range(o2_start, o2_start + len(actual_o2)))
                if actual_o2 != expected_obs2_block:
                    _add_diag(
                        diags,
                        "stale_export",
                        f"$.steps[{sidx}].visible[obs-2]",
                        f"v2 · obs-2 comparison block mismatch: got {actual_o2!r}, expected {expected_obs2_block!r}",
                    )

            if stage == oc["partial_stage_name"]:
                has_partial_stage = True
                partial_hdr = f"{partial_vid} · {partial_oid}"
                om_starts, om_previews = _find_block_starts(
                    vlines,
                    partial_hdr,
                    preview_anchors=("证据不完整 · 暂不可提交",),
                )
                if len(om_starts) != 1:
                    _add_diag(
                        diags,
                        "unknown",
                        f"$.steps[{sidx}].visible[partial]",
                        f"expected exactly 1 {partial_hdr!r} block in partial stage, found {len(om_starts)}",
                    )
                else:
                    om_start = om_starts[0]
                    bound_indices.update(om_previews)
                    if expected_partial_block is None:
                        bound_indices.update(range(om_start, min(om_start + 5, len(vlines))))
                    else:
                        actual_om = vlines[om_start : om_start + len(expected_partial_block)]
                        bound_indices.update(range(om_start, om_start + len(actual_om)))
                        if actual_om != expected_partial_block:
                            _add_diag(
                                diags,
                                "stale_export",
                                f"$.steps[{sidx}].visible[partial]",
                                f"partial {partial_hdr} block mismatch: got {actual_om!r}, expected {expected_partial_block!r}",
                            )

            # D. Audit all remaining lines outside bound blocks (zero orphaned digests/counts/intervals/block rows/content allowed)
            for lidx, ln in enumerate(vlines):
                if lidx in bound_indices:
                    continue
                lpath = f"$.steps[{sidx}].visible[{lidx}]"
                if ln in chrome_exact or ln in step_header_verified_lines:
                    continue
                if any(rx.fullmatch(ln) for rx in chrome_regexes):
                    continue

                if seller_line_re.fullmatch(ln):
                    _add_diag(diags, "identity", lpath, f"visible seller identity mismatch: {ln!r}")
                    continue
                if price_line_re.fullmatch(ln):
                    _add_diag(diags, "unit", lpath, f"visible price/unit/stock mismatch: {ln!r}")
                    continue
                if digest_line_re.fullmatch(ln):
                    _add_diag(diags, "stale_export", lpath, f"forged or unbound visible digest: {ln!r}")
                    continue
                if factor_line_re.match(ln):
                    _add_diag(diags, "hook_attribution", lpath, f"unbound or mismatched visible factor line: {ln!r}")
                    continue
                if interval_line_re.fullmatch(ln):
                    _add_diag(diags, "timing", lpath, f"unbound or mismatched visible timing line: {ln!r}")
                    continue
                if counts_line_re.fullmatch(ln):
                    _add_diag(diags, "stale_export", lpath, f"forged or unbound visible retention count: {ln!r}")
                    continue
                if (
                    duration_row_re.fullmatch(ln)
                    or sample_row_re.fullmatch(ln)
                    or change_row_re.fullmatch(ln)
                    or unbound_header_re.fullmatch(ln)
                ):
                    _add_diag(diags, "stale_export", lpath, f"unbound block-only visible row outside owning block: {ln!r}")
                    continue

                b = len(diags)
                _scan_content_text(diags, lpath, ln)
                if len(diags) == b:
                    _add_diag(diags, "chrome_separation", lpath, f"unrecognized visible line: {ln!r}")

        if not has_partial_stage:
            _add_diag(diags, "unknown", "$.steps", "missing partial missing-basis observation step")

        last_step = steps[-1]
        if not isinstance(last_step, dict) or not isinstance(last_step.get("visible"), str):
            _add_diag(diags, "format", "$.steps[-1].visible", "final step missing string visible text")
        else:
            final_lines = [ln.strip() for ln in last_step["visible"].splitlines() if ln.strip()]
            final_set = set(final_lines)
            if not final_lines or final_lines[0] != tp["required_final_status_line"]:
                _add_diag(diags, "stale_export", "$.steps[-1].visible", "final step does not show completed two-version status")
            if tp["required_final_footer_line"] not in final_set:
                _add_diag(diags, "simulation", "$.steps[-1].visible", "final offline review footer missing")
            if tp["required_noncausal_line"] not in final_set:
                _add_diag(diags, "simulation", "$.steps[-1].visible", "final step missing required non-causal disclaimer line")

    return diags


def _rebuild_ph_txt(doc: dict[str, Any]) -> str:
    return f"commit_head={doc['commit_head']}\n" + "\n\n".join(s["visible"] for s in doc["steps"]) + "\n"


def _replace_in_steps(doc: dict[str, Any], old: str, new: str) -> None:
    for step in doc["steps"]:
        step["visible"] = step["visible"].replace(old, new)


def _sync_receipt_hashes(doc: dict[str, Any]) -> None:
    """Recompute internal envelope/receipt/package/observation hashes after an isolated mutation so only the target fault fires."""
    rec = doc["seller"]["receipt"]
    env = rec.get("envelope")
    if isinstance(env, dict) and isinstance(env.get("payload"), dict):
        env["payload_sha256"] = backend_hash(env["payload"])
        doc["seller"]["envelope_raw_sha256"] = hashlib.sha256(backend_encode(env)).hexdigest()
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


def _sync_seller_field_lists(
    doc: dict[str, Any],
    field_path: str,
    *,
    set_proposed: Any = ...,
    set_source: Any = ...,
    set_unit: Any = ...,
) -> None:
    """Keep envelope.payload.fields and receipt.fields synchronized for isolated seller field mutations."""
    env_fields = doc["seller"]["receipt"]["envelope"]["payload"]["fields"]
    rec_fields = doc["seller"]["receipt"]["fields"]
    for ef in env_fields:
        if ef.get("path") == field_path:
            if set_proposed is not ...:
                ef["proposed"] = deepcopy(set_proposed)
            if set_source is not ...:
                ef["source"] = set_source
            if set_unit is not ...:
                ef["unit"] = set_unit
            break
    for rf in rec_fields:
        if rf.get("path") == field_path:
            if set_proposed is not ...:
                rf["proposed"] = deepcopy(set_proposed)
                rf["returned"] = deepcopy(set_proposed)
            if set_source is not ...:
                rf["source"] = set_source
            if set_unit is not ...:
                rf["unit"] = set_unit
            break


def _find_sku_row_prefix(doc: dict[str, Any], sku_id: str) -> str:
    for fobj in doc["seller"]["receipt"]["fields"]:
        fp = fobj.get("path", "")
        if fp.startswith("2.3.rows.") and fp.endswith(".seller_identity"):
            ret_sid = fobj.get("returned")
            if isinstance(ret_sid, dict) and ret_sid.get("sku_id") == sku_id:
                return fp[: -len(".seller_identity")]
    raise ValueError(f"SKU row not found for {sku_id!r}")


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
        for row in doc.get("api", []):
            rep = row.get("reply") if isinstance(row, dict) else None
            if isinstance(rep, dict) and rep.get("status") == "PARTIAL":
                pobs = (rep.get("data") or {}).get("observation") if isinstance(rep.get("data"), dict) else None
                if isinstance(pobs, dict) and pobs.get("version_id") == "v2":
                    pobs["version_sha256"] = new_v2_sha
        _replace_in_steps(doc, old_v2_sha, new_v2_sha)


def _replace_after_marker_in_steps(doc: dict[str, Any], marker: str, old: str, new: str) -> None:
    for step in doc["steps"]:
        vis = step["visible"]
        idx = vis.find(marker)
        if idx != -1:
            step["visible"] = vis[:idx] + vis[idx:].replace(old, new, 1)


def _apply_isolated_mutation(
    base_doc: dict[str, Any],
    base_txt: str,
    mutation_id: str,
) -> tuple[dict[str, Any], str]:
    """Produce an isolated mutated copy of (PH.json, PH.txt) without touching real exports."""
    doc = deepcopy(base_doc)
    txt = base_txt

    if mutation_id == "M01_omit_source":
        first_path = doc["seller"]["receipt"]["fields"][0]["path"]
        _sync_seller_field_lists(doc, first_path, set_source=None)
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
        _sync_seller_field_lists(doc, "2.1.packaged_dimensions_cm", set_proposed=0)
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
        _replace_after_marker_in_steps(doc, "v2 · planned_fixture", old_vd, new_vd)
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
    elif mutation_id == "M19_visible_only_medical_claim":
        doc["steps"][-1]["visible"] = doc["steps"][-1]["visible"].replace(
            "h-1 Take a look at Desk Organizer Pouch. · title-1",
            "h-1 Clinically proven cure for wrist pain · title-1",
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M20_visible_only_foreign_locale":
        doc["steps"][-1]["visible"] = doc["steps"][-1]["visible"].replace(
            "口播 · Desk Organizer Pouch",
            "口播 · Ships from China in CNY RMB",
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M21_visible_forged_digest":
        real_rec_sha = doc["seller"]["receipt_raw_sha256"]
        doc["steps"][0]["visible"] = doc["steps"][0]["visible"].replace(
            f"上架回执 SHA-256 · {real_rec_sha}",
            "上架回执 SHA-256 · " + ("0" * 64),
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M22_visible_forged_retention":
        doc["steps"][-1]["visible"] = doc["steps"][-1]["visible"].replace(
            "1000 ms · V1 8/10 · V2 3/12",
            "1000 ms · V1 99/99 · V2 0/1",
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M23_remove_noncausal_line":
        noncausal = "仅为合成策划与独立观察，不能推断因果或实绩。"
        doc["steps"][-1]["visible"] = "\n".join(
            ln for ln in doc["steps"][-1]["visible"].splitlines() if ln.strip() != noncausal
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M24_2_1_search_terms_forbidden":
        _sync_seller_field_lists(doc, "2.1.search_terms", set_proposed="desk organizer pouch FDA approved")
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M25_2_1_hashtags_foreign_locale":
        _sync_seller_field_lists(doc, "2.1.hashtags", set_proposed=["#DeskOrganizerPouch", "#DouyinCNY"])
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M26_2_2_claims_digest_tamper":
        _sync_seller_field_lists(doc, "2.2.claims", set_proposed="f" * 64)
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M27_2_3_floor_inclusive_drift":
        row_prefix = _find_sku_row_prefix(doc, "PH-SYN-SKU")
        _sync_seller_field_lists(doc, row_prefix + ".floor_inclusive", set_proposed=False)
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M28_2_3_seller_identity_drift":
        row_prefix = _find_sku_row_prefix(doc, "PH-SYN-SKU")
        sid_fp = row_prefix + ".seller_identity"
        drifted_sid = next(
            deepcopy(fobj["returned"])
            for fobj in doc["seller"]["receipt"]["fields"]
            if fobj["path"] == sid_fp
        )
        drifted_sid["seller_shop"] = "PH-SELLER-SHOP-OTHER-99"
        _sync_seller_field_lists(doc, sid_fp, set_proposed=drifted_sid)
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M29_visible_swap_obs_counts":
        # Swap PH.txt:1081 (obs-1 counts) and PH.txt:1091 (obs-2 counts) in final steps[].visible + PH.txt
        obs1_ln = "1000 ms · 8/10 ｜ 7000 ms · 4/10"
        obs2_ln = "1000 ms · 3/12 ｜ 7000 ms · 2/11"
        placeholder = "__SWAP_OBS_COUNTS_PLACEHOLDER__"
        vis = doc["steps"][-1]["visible"]
        vis = vis.replace(obs1_ln, placeholder, 1).replace(obs2_ln, obs1_ln, 1).replace(placeholder, obs2_ln, 1)
        doc["steps"][-1]["visible"] = vis
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M30_visible_omit_second_shot_spoken":
        # Omit PH.txt:1020 (second shot spoken line in V1 card) in final steps[].visible + PH.txt
        vis_lines = doc["steps"][-1]["visible"].splitlines()
        marker_idx = vis_lines.index("Show the sourced detail")
        omit_idx = next(i for i in range(marker_idx + 1, len(vis_lines)) if vis_lines[i].strip() == "口播 · Desk Organizer Pouch")
        del vis_lines[omit_idx]
        doc["steps"][-1]["visible"] = "\n".join(vis_lines)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M31_factor_note_drift":
        doc["observations"][0]["observation"]["note"] = "Independent synthetic retention log"
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M32_factor_window_without_sample":
        doc["packages"][1]["citation"]["factor"]["from_ms"] = 2000
        doc["packages"][1]["citation"]["factor"]["to_ms"] = 3000
        _sync_package_hashes(doc)
        _replace_in_steps(doc, "first · [0, 5000) ms · obs-1", "first · [2000, 3000) ms · obs-1")
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M33_visible_stale_shot_timing":
        doc["steps"][-1]["visible"] = doc["steps"][-1]["visible"].replace(
            "first · [0, 5000) ms\n",
            "first · [0, 4500) ms\n",
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M34_visible_stale_factor_timing":
        doc["steps"][-1]["visible"] = doc["steps"][-1]["visible"].replace(
            "first · [0, 5000) ms · obs-1",
            "first · [0, 4500) ms · obs-1",
            1,
        )
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M35_missing_binding_draft_sha":
        del doc["seller"]["receipt"]["envelope"]["payload"]["binding"]["draft_sha256"]
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M36_omit_sibling_sku_row":
        sib_prefix = _find_sku_row_prefix(doc, "SYN-SIBLING-1") + "."
        doc["seller"]["receipt"]["envelope"]["payload"]["fields"] = [
            f for f in doc["seller"]["receipt"]["envelope"]["payload"]["fields"] if not f["path"].startswith(sib_prefix)
        ]
        doc["seller"]["receipt"]["fields"] = [
            f for f in doc["seller"]["receipt"]["fields"] if not f["path"].startswith(sib_prefix)
        ]
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M37_packaged_dims_unit_cm_to_mm":
        row_prefix = _find_sku_row_prefix(doc, "PH-SYN-SKU")
        _sync_seller_field_lists(doc, row_prefix + ".packaged_dimensions_cm", set_unit="mm")
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M38_policy_slot_null_to_unit":
        _sync_seller_field_lists(doc, "2.4.cod_fulfilment", set_unit="days")
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M39_partial_visible_comparison_row":
        # Replace PH.txt:804 partial counts with PH.txt:1095 V1/V2 comparison row inside partial block
        partial_step = next(s for s in doc["steps"] if s.get("stage") == "partial")
        marker = "obs-missing-sample · 口径未知"
        vis = partial_step["visible"]
        m_idx = vis.index(marker)
        old_ln = "1000 ms · 8/10 ｜ 7000 ms · 4/10"
        new_ln = "1000 ms · V1 8/10 · V2 3/12"
        after = vis[m_idx:]
        if old_ln not in after:
            raise ValueError(f"partial counts row not found after {marker!r}")
        partial_step["visible"] = vis[:m_idx] + after.replace(old_ln, new_ln, 1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M40_partial_visible_count_change":
        # Change one count in PH.txt:804 inside partial block
        partial_step = next(s for s in doc["steps"] if s.get("stage") == "partial")
        marker = "obs-missing-sample · 口径未知"
        vis = partial_step["visible"]
        m_idx = vis.index(marker)
        old_ln = "1000 ms · 8/10 ｜ 7000 ms · 4/10"
        new_ln = "1000 ms · 7/10 ｜ 7000 ms · 4/10"
        after = vis[m_idx:]
        if old_ln not in after:
            raise ValueError(f"partial counts row not found after {marker!r}")
        partial_step["visible"] = vis[:m_idx] + after.replace(old_ln, new_ln, 1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M41_unbound_obs_sample_row":
        # Insert duplicate PH.txt:1079 after PH.txt:1097 in final step and rebuild PH.txt
        anchor = "7000 ms · V1 4/10 · V2 2/11"
        dup_ln = "obs-1-sample · same-window"
        vis = doc["steps"][-1]["visible"]
        if anchor not in vis:
            raise ValueError(f"final step anchor not found: {anchor!r}")
        doc["steps"][-1]["visible"] = vis.replace(anchor, f"{anchor}\n\n{dup_ln}", 1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M42_unbound_hook_change_row":
        # Insert duplicate PH.txt:1062 after PH.txt:1097 in final step and rebuild PH.txt
        anchor = "7000 ms · V1 4/10 · V2 2/11"
        dup_ln = "selected_hook_id · h-1 → h-2 · compare_planned_hook_variants"
        vis = doc["steps"][-1]["visible"]
        if anchor not in vis:
            raise ValueError(f"final step anchor not found: {anchor!r}")
        doc["steps"][-1]["visible"] = vis.replace(anchor, f"{anchor}\n\n{dup_ln}", 1)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M43_omit_env_policy_unit_key":
        # Omit PH.json:531 unit key on 2.4.cod_fulfilment in envelope.payload.fields and refresh hashes
        ef = next(f for f in doc["seller"]["receipt"]["envelope"]["payload"]["fields"] if f.get("path") == "2.4.cod_fulfilment")
        del ef["unit"]
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M44_omit_env_pdims_proposed_key":
        # Omit PH.json:399 proposed key on selected SKU packaged_dimensions_cm in envelope.payload.fields and refresh hashes
        target_fp = _find_sku_row_prefix(doc, "PH-SYN-SKU") + ".packaged_dimensions_cm"
        ef = next(f for f in doc["seller"]["receipt"]["envelope"]["payload"]["fields"] if f.get("path") == target_fp)
        del ef["proposed"]
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    elif mutation_id == "M45_omit_receipt_pdims_returned_key":
        # Omit PH.json:1146 returned key on selected SKU packaged_dimensions_cm in receipt.fields and refresh hashes
        target_fp = _find_sku_row_prefix(doc, "PH-SYN-SKU") + ".packaged_dimensions_cm"
        rf = next(f for f in doc["seller"]["receipt"]["fields"] if f.get("path") == target_fp)
        del rf["returned"]
        _sync_receipt_hashes(doc)
        txt = _rebuild_ph_txt(doc)
    else:
        raise ValueError(f"unknown mutation_id: {mutation_id}")

    return doc, txt


def _ensure_disposable_tmp_root(tmp_root: Path, *, prefix: str = TEMP_DIR_PREFIX) -> Path:
    """Enforce final-plan-r1.md:246 before creating any disposable control directory (zero system-temp fallback)."""
    if not tmp_root.exists() or not tmp_root.is_dir() or _is_reparse_or_link(tmp_root):
        raise RuntimeError(
            f"required disposable root unavailable (fallback to system temp forbidden): {tmp_root}"
        )
    if tmp_root != REQUIRED_TMP_ROOT:
        raise RuntimeError(
            f"disposable root must be {REQUIRED_TMP_ROOT} per final-plan-r1.md:246 (no fallback), got {tmp_root}"
        )
    predicted_len = len(str(tmp_root / (prefix + ("x" * TEMP_RANDOM_LEN))))
    if predicted_len > MAX_TMP_ROOT_LEN:
        raise RuntimeError(
            f"predicted disposable root length {predicted_len} exceeds {MAX_TMP_ROOT_LEN} chars under {tmp_root}"
        )
    return tmp_root


def _run_negative_export_controls(
    snapshots_dir: Path,
    spec: dict[str, Any],
    matrices: dict[str, dict[str, Any]],
    expected_head: str,
    *,
    tmp_root: Path = REQUIRED_TMP_ROOT,
) -> list[dict[str, Any]]:
    """Verify missing, stale, duplicate, wrong-head, malformed, and isolation controls under C:\\tmp (<=25 chars)."""
    validated_root = _ensure_disposable_tmp_root(tmp_root)
    results: list[dict[str, Any]] = []

    ph_json_bytes = (snapshots_dir / spec["export_contract"]["json_filename"]).read_bytes()
    ph_txt_bytes = (snapshots_dir / spec["export_contract"]["text_filename"]).read_bytes()
    ph_json_sha = hashlib.sha256(ph_json_bytes).hexdigest().upper()
    ph_txt_sha = hashlib.sha256(ph_txt_bytes).hexdigest().upper()
    ph_doc_ref = json.loads(ph_json_bytes.decode("utf-8"))

    for ctrl in spec["negative_export_controls"]:
        cid = ctrl["id"]
        exp_code = ctrl["expected_code"]

        if cid == "NEG09_unavailable_tmp_root":
            substitute = Path(r"C:\nonexistent-pph-tmp")
            sys_tmp = Path(tempfile.gettempdir())
            before_sys_pph = {p.name for p in sys_tmp.glob(f"{TEMP_DIR_PREFIX}*")} if sys_tmp.is_dir() else set()
            before_c_pph = {p.name for p in validated_root.glob(f"{TEMP_DIR_PREFIX}*")}
            unavailable_rejected = False
            sys_tmp_rejected = False
            long_prefix_rejected = False
            try:
                _ensure_disposable_tmp_root(substitute)
            except RuntimeError as exc:
                unavailable_rejected = "unavailable" in str(exc)
            try:
                _ensure_disposable_tmp_root(sys_tmp)
            except RuntimeError as exc:
                sys_tmp_rejected = str(REQUIRED_TMP_ROOT) in str(exc)
            try:
                _ensure_disposable_tmp_root(validated_root, prefix="pph-too-long-prefix-")
            except RuntimeError as exc:
                long_prefix_rejected = str(MAX_TMP_ROOT_LEN) in str(exc)
            after_sys_pph = {p.name for p in sys_tmp.glob(f"{TEMP_DIR_PREFIX}*")} if sys_tmp.is_dir() else set()
            after_c_pph = {p.name for p in validated_root.glob(f"{TEMP_DIR_PREFIX}*")}
            no_fallback = (
                unavailable_rejected
                and sys_tmp_rejected
                and long_prefix_rejected
                and not substitute.exists()
                and after_sys_pph == before_sys_pph
                and after_c_pph == before_c_pph
            )
            observed_codes = ["isolation"] if no_fallback else []
            results.append(
                {
                    "id": cid,
                    "expected_code": exp_code,
                    "observed_codes": observed_codes,
                    "diagnostic_count": 1 if no_fallback else 0,
                    "unavailable_rejected": unavailable_rejected,
                    "sys_tmp_rejected": sys_tmp_rejected,
                    "long_prefix_rejected": long_prefix_rejected,
                    "passed": observed_codes == [exp_code],
                }
            )
            continue

        created_path: Path | None = None
        dir_len = 0
        under_allowed_root = False
        with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX, dir=validated_root) as td:
            tpath = Path(td)
            created_path = tpath
            dir_len = len(str(tpath))
            under_allowed_root = tpath.parent == validated_root and dir_len <= MAX_TMP_ROOT_LEN
            if not under_allowed_root:
                raise RuntimeError(f"disposable control root violates C:\\tmp <= {MAX_TMP_ROOT_LEN} chars: {tpath}")
            check_head = expected_head
            exact_match = True
            if cid == "NEG01_missing_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                # Intentionally omit PH.txt
            elif cid == "NEG02_stale_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                stale_digest = "0" * 64
                stale_receipt = {
                    "commit_head": ph_doc_ref["commit_head"],
                    "tree": ph_doc_ref["tree"],
                    "exports": {
                        "PH.json": stale_digest,
                        "PH.txt": ph_txt_sha,
                    },
                }
                (tpath / "receipt.json").write_bytes(backend_encode(stale_receipt))
                (tpath / "SHA256SUMS.txt").write_bytes(
                    f"{stale_digest}  PH.json\n{ph_txt_sha}  PH.txt\n".encode("utf-8")
                )
            elif cid == "NEG03_duplicate_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                (tpath / "PH-duplicate.json").write_bytes(ph_json_bytes)
            elif cid == "NEG04_wrong_head_export":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                check_head = "0" * 40
            elif cid == "NEG05_stale_txt_vs_json":
                (tpath / "PH.json").write_bytes(ph_json_bytes)
                stale_txt = ph_txt_bytes + b"stale trailing line\n"
                (tpath / "PH.txt").write_bytes(stale_txt)
            elif cid == "NEG06_non_object_ph_root":
                (tpath / "PH.json").write_bytes(b"[]\n")
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
            elif cid == "NEG07_null_observation_body":
                mal_doc = deepcopy(ph_doc_ref)
                mal_doc["observations"][0]["observation"] = None
                (tpath / "PH.json").write_bytes(backend_encode(mal_doc))
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                exact_match = False
            elif cid == "NEG08_null_storyboard_shot":
                mal_doc = deepcopy(ph_doc_ref)
                mal_doc["packages"][0]["creative"]["storyboard"][0] = None
                (tpath / "PH.json").write_bytes(backend_encode(mal_doc))
                (tpath / "PH.txt").write_bytes(ph_txt_bytes)
                exact_match = False
            else:
                raise ValueError(f"unknown negative control {cid}")

            pdoc, ptxt, intake_diags, _ = _load_export_bundle_from_dir(tpath, spec, check_head)
            all_diags = list(intake_diags)
            if pdoc is not None and ptxt is not None:
                all_diags.extend(audit_ph_export(pdoc, ptxt, spec, matrices, check_head))
            observed_codes = sorted({d["code"] for d in all_diags})

        leftover_absent = created_path is not None and not created_path.exists()
        code_ok = observed_codes == [exp_code] if exact_match else (exp_code in observed_codes)
        passed = code_ok and under_allowed_root and leftover_absent
        results.append(
            {
                "id": cid,
                "expected_code": exp_code,
                "observed_codes": observed_codes,
                "diagnostic_count": len(all_diags),
                "dir_under_allowed_root": under_allowed_root,
                "dir_len": dir_len,
                "leftover_absent": leftover_absent,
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
    parser.add_argument(
        "--tmp-root",
        default=str(REQUIRED_TMP_ROOT),
        help="Disposable temp root for negative controls (must be C:\\tmp per final-plan-r1.md:246; fails explicitly if unavailable).",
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

    clean_passed = len(clean_diags) == 0 and len(ast_hits) == 0 and ph_doc is not None and ph_txt is not None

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

        try:
            negative_controls = _run_negative_export_controls(
                snapshots_dir, spec, matrices, expected_head, tmp_root=Path(args.tmp_root)
            )
            missed_negatives = sum(1 for r in negative_controls if not r["passed"])
        except RuntimeError as exc:
            _add_diag(clean_diags, "isolation", str(args.tmp_root), str(exc))
            clean_passed = False
            missed_negatives = len(spec["negative_export_controls"])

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
