"""Rule checks R08 R09 R10 R11 R13 R15 R17 R18 R19: visual brief and delivered assets.

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that
name this script. Canonical lines: D01 = .agents/skills/douyin-visual-designer-playbook/SKILL.md,
D02 = .agents/skills/tiktok-visual-designer-playbook/SKILL.md, D33 = templates/美工设计/视觉验收清单.md.

A delivery is described by one structured brief, a JSON file named *.visual-brief.json.
Paths inside a brief are relative to the brief's folder unless absolute. Per row:

  R08 copy gate (D01 L19-21): copy_gate.receipt exists; explicit user copy means no
      rotation was applied; PSD, IDs and model settings are recorded as preserved.
  R09 five slots (D01 L74-82, D33 L18): main_image.slots has feature, advantage, benefit,
      proof and scenario, each non-empty.
  R10 thresholds (D01 L74, L90-91): selling_points <= 2, messages <= 3, font_levels <= 3.
  R11 asset headers (D01 L84, D33 L8-11): every image is RGB (PNG/JPEG header), within the
      brief's declared max_kb, and matches the ratio (Douyin 1:1; TikTok the declared
      image_ratio). Every hero video (MP4 header) is >= 6 s and vertical (height > width).
      The size cap is the brief's own number: the rule sources give no figure to hard-code.
  R13 doubt map (D01 L104-129, D02 L166-177): all 8 standard doubts (S1-S8), plus the 4
      non-COD SEA doubts on TikTok, map to a module of the 10-module detail skeleton.
  R15 licences (D33 L28-30): every asset records a licence and an AI-disclosure status;
      AI-generated assets must be labelled. Face-swap judgement stays human review.
  R17 facts (D33 L21, L32): copy-sheet price/promo/spec values equal the approved fact card.
  R18 delivery (D33 L58-74): editable source (.psd/.ai), exports, copy sheet, unified name
      prefix, archive path under C:\\assets\\D&T, and reviewer != author.
  R19 TikTok localisation (D02 L71-148, D33 L46-54): 4 layers signed off, FX basis and
      timestamp, size chart, local returns contact, category certs (or a recorded
      not-required). Cultural naturalness stays human review.

No network, no installs. Headers are read with the standard library only.

Usage: python -B scripts/rule_checks/check_visual_brief_and_assets.py [--root <repo root>] [--brief <file> ...]
Without --brief, every *.visual-brief.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no brief exists; the SUMMARY line says so), 1 = rule failures,
2 = a brief is unreadable.
"""
import argparse
import json
import os
import re
import struct
import sys
from datetime import datetime
from pathlib import Path

SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}
SLOTS = ("feature", "advantage", "benefit", "proof", "scenario")
STANDARD_DOUBTS = tuple(f"S{i}" for i in range(1, 9))
SEA_DOUBTS = ("SEA_SIZE", "SEA_RETURNS", "SEA_SHIPPING", "SEA_CERTS")  # COD line is X17, not here
MODULE_COUNT = 10
MAX_SELLING_POINTS, MAX_MESSAGES, MAX_FONT_LEVELS = 2, 3, 3
MIN_VIDEO_SECONDS = 6.0
AI_DISCLOSURE = {"none", "labelled"}
ARCHIVE_ROOT = "c:/assets/d&t/"


def text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def resolve(brief: Path, rel: str) -> Path:
    path = Path(rel)
    return path if path.is_absolute() else brief.parent / path


# ---- header probes -------------------------------------------------------------------------

def probe_image(path: Path) -> dict:
    """Width, height and RGB flag from a PNG IHDR or JPEG SOF header."""
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height, _depth, color_type = struct.unpack(">IIBB", data[16:26])
        return {"width": width, "height": height, "rgb": color_type in (2, 3, 6), "mode": f"png-type{color_type}"}
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 4 <= len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                comps = data[i + 9]
                return {"width": width, "height": height, "rgb": comps == 3, "mode": f"jpeg-{comps}ch"}
            i += 2 + length
    raise ValueError("not a PNG or JPEG header")


def mp4_boxes(data: bytes, start: int, end: int):
    i = start
    while i + 8 <= end:
        size, kind = struct.unpack(">I4s", data[i:i + 8])
        header = 8
        if size == 1:
            size = struct.unpack(">Q", data[i + 8:i + 16])[0]
            header = 16
        elif size == 0:
            size = end - i
        if size < header:
            return
        yield kind.decode("latin-1"), i + header, i + size
        i += size


def probe_video(path: Path) -> dict:
    """Duration (mvhd) and the largest track width/height (tkhd) from an MP4/MOV header."""
    data = path.read_bytes()
    duration = None
    width = height = 0
    for kind, body, end in mp4_boxes(data, 0, len(data)):
        if kind != "moov":
            continue
        for sub, sbody, send in mp4_boxes(data, body, end):
            if sub == "mvhd":
                if data[sbody] == 1:
                    timescale, length = struct.unpack(">IQ", data[sbody + 20:sbody + 32])
                else:
                    timescale, length = struct.unpack(">II", data[sbody + 12:sbody + 20])
                duration = length / timescale if timescale else None
            elif sub == "trak":
                for leaf, lbody, lend in mp4_boxes(data, sbody, send):
                    if leaf == "tkhd":
                        w, h = struct.unpack(">II", data[lend - 8:lend])
                        if (w >> 16) * (h >> 16) > width * height:
                            width, height = w >> 16, h >> 16
    if duration is None:
        raise ValueError("no moov/mvhd box")
    return {"duration": duration, "width": width, "height": height}


def parse_ratio(value: str):
    match = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", value or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


# ---- rows ----------------------------------------------------------------------------------

def r08(brief: Path, b: dict, fail) -> None:
    gate = b.get("copy_gate")
    if not isinstance(gate, dict):
        return fail("R08", "copy_gate record missing")
    if not text(gate.get("receipt")) or not resolve(brief, gate["receipt"]).is_file():
        fail("R08", f"copy-gate receipt not found: {gate.get('receipt')!r}")
    if gate.get("explicit_user_copy") is True and gate.get("rotation_applied") is not False:
        fail("R08", "explicit user copy must skip rotation (rotation_applied must be false)")
    preserved = gate.get("preserved") or {}
    for key in ("psd", "ids", "model_settings"):
        if preserved.get(key) is not True:
            fail("R08", f"copy gate did not record {key} as preserved")


def r09_r10(b: dict, fail) -> None:
    main = b.get("main_image")
    if not isinstance(main, dict):
        fail("R09", "main_image record missing")
        return fail("R10", "main_image record missing")
    slots = main.get("slots") or {}
    for slot in SLOTS:
        if not text(slots.get(slot)):
            fail("R09", f"main-image slot {slot} missing or empty")
    for key, cap in (("selling_points", MAX_SELLING_POINTS), ("messages", MAX_MESSAGES)):
        items = main.get(key)
        if not isinstance(items, list):
            fail("R10", f"{key} must be a list")
        elif len(items) > cap:
            fail("R10", f"{key}={len(items)} exceeds {cap}")
    levels = main.get("font_levels")
    if not isinstance(levels, int) or isinstance(levels, bool):
        fail("R10", "font_levels must be an integer")
    elif levels > MAX_FONT_LEVELS:
        fail("R10", f"font_levels={levels} exceeds {MAX_FONT_LEVELS}")


def r11_r15(brief: Path, b: dict, fail) -> None:
    platform = b.get("platform")
    assets = b.get("assets")
    if not isinstance(assets, list) or not assets:
        fail("R11", "assets list missing or empty")
        return fail("R15", "assets list missing or empty")
    max_kb = b.get("max_kb")
    ratio = parse_ratio("1:1" if platform == "douyin" else b.get("image_ratio", ""))
    if not isinstance(max_kb, (int, float)) or isinstance(max_kb, bool) or max_kb <= 0:
        fail("R11", "max_kb (platform size cap) not declared")
        max_kb = None
    if ratio is None:
        fail("R11", "image_ratio not declared for this platform")
    for asset in assets:
        rel = asset.get("path", "")
        path = resolve(brief, rel)
        # R15 metadata first: it does not depend on the file being readable.
        if not text(asset.get("license")):
            fail("R15", f"{rel}: licence not recorded")
        disclosure = asset.get("ai_disclosure")
        if disclosure not in AI_DISCLOSURE:
            fail("R15", f"{rel}: ai_disclosure must be one of {sorted(AI_DISCLOSURE)}")
        elif asset.get("ai_generated") is True and disclosure != "labelled":
            fail("R15", f"{rel}: AI-generated asset is not labelled")
        if not path.is_file():
            fail("R11", f"{rel}: asset file not found")
            continue
        try:
            if asset.get("kind") == "image":
                info = probe_image(path)
                if not info["rgb"]:
                    fail("R11", f"{rel}: colour mode {info['mode']} is not RGB")
                if max_kb is not None and path.stat().st_size > max_kb * 1024:
                    fail("R11", f"{rel}: {path.stat().st_size // 1024} KB exceeds {max_kb} KB")
                if ratio and info["width"] * ratio[1] != info["height"] * ratio[0]:
                    fail("R11", f"{rel}: {info['width']}x{info['height']} is not {ratio[0]}:{ratio[1]}")
            elif asset.get("kind") == "hero_video":
                info = probe_video(path)
                if info["duration"] < MIN_VIDEO_SECONDS:
                    fail("R11", f"{rel}: hero video {info['duration']:.2f}s is under {MIN_VIDEO_SECONDS:g}s")
                if not info["height"] > info["width"]:
                    fail("R11", f"{rel}: hero video {info['width']}x{info['height']} is not vertical")
            else:
                fail("R11", f"{rel}: kind must be image or hero_video")
        except (ValueError, struct.error, IndexError) as exc:
            fail("R11", f"{rel}: header unreadable ({exc})")


def r13(b: dict, fail) -> None:
    page = b.get("detail_page")
    if not isinstance(page, dict):
        return fail("R13", "detail_page record missing")
    modules = page.get("modules")
    if not isinstance(modules, list) or len(modules) != MODULE_COUNT:
        fail("R13", f"detail skeleton must list {MODULE_COUNT} modules")
        modules = modules if isinstance(modules, list) else []
    mapping = page.get("doubt_map") or {}
    required = STANDARD_DOUBTS + (SEA_DOUBTS if b.get("platform") == "tiktok" else ())
    for doubt in required:
        target = mapping.get(doubt)
        if not text(target):
            fail("R13", f"doubt {doubt} has no answering module")
        elif target not in modules:
            fail("R13", f"doubt {doubt} maps to {target!r}, not a skeleton module")


def r17(brief: Path, b: dict, fail) -> None:
    rows = b.get("copy_sheet_values")
    if not isinstance(rows, list) or not rows:
        return fail("R17", "copy_sheet_values missing or empty")
    card_rel = b.get("fact_card")
    try:
        card = json.loads(resolve(brief, card_rel or "").read_text(encoding="utf-8-sig"))
        skus = card["skus"]
    except (OSError, ValueError, KeyError, TypeError):
        return fail("R17", f"approved fact card unreadable: {card_rel!r}")
    for row in rows:
        sku = row.get("sku")
        fact = skus.get(sku) if isinstance(skus, dict) else None
        if fact is None:
            fail("R17", f"SKU {sku!r} not in approved fact card")
            continue
        for field in ("price", "promo", "spec"):
            if field in row and str(row[field]).strip() != str(fact.get(field, "")).strip():
                fail("R17", f"SKU {sku} {field}: copy {row[field]!r} != fact card {fact.get(field)!r}")


def r18(brief: Path, b: dict, fail) -> None:
    d = b.get("delivery")
    if not isinstance(d, dict):
        return fail("R18", "delivery record missing")
    sources = d.get("sources") or []
    if not any(str(s).lower().endswith((".psd", ".ai")) for s in sources):
        fail("R18", "no editable source (.psd/.ai) delivered")
    exports = d.get("exports") or []
    if not exports:
        fail("R18", "no exports delivered")
    if not text(d.get("copy_sheet")):
        fail("R18", "copy sheet not delivered")
    prefix = d.get("name_prefix")
    if not text(prefix):
        fail("R18", "name_prefix (unified naming) not declared")
    else:
        for name in list(sources) + list(exports):
            if not Path(str(name)).name.startswith(prefix):
                fail("R18", f"{name} does not follow name prefix {prefix!r}")
    archive = str(d.get("archive_path", "")).replace("\\", "/").lower().rstrip("/") + "/"
    if not archive.startswith(ARCHIVE_ROOT):
        fail("R18", f"archive path {d.get('archive_path')!r} is not under C:\\assets\\D&T")
    author, reviewer = d.get("author"), d.get("reviewer")
    if not text(author) or not text(reviewer):
        fail("R18", "author and reviewer must both be recorded")
    elif author.strip().lower() == reviewer.strip().lower():
        fail("R18", "reviewer must be a second person (reviewer == author)")


def r19(b: dict, fail) -> None:
    if b.get("platform") != "tiktok":
        return
    loc = b.get("localization")
    if not isinstance(loc, dict):
        return fail("R19", "localization record missing")
    layers = loc.get("layers") or {}
    if len(layers) != 4:
        fail("R19", f"expected 4 localisation layers, found {len(layers)}")
    for name, layer in layers.items():
        if not isinstance(layer, dict) or not text(layer.get("signed_off_by")):
            fail("R19", f"localisation layer {name} not signed off")
    fx = loc.get("fx") or {}
    if not text(fx.get("rate_basis")):
        fail("R19", "FX rate basis not recorded")
    try:
        datetime.fromisoformat(str(fx.get("timestamp", "")).replace("Z", "+00:00"))
    except ValueError:
        fail("R19", f"FX timestamp missing or not ISO 8601: {fx.get('timestamp')!r}")
    if loc.get("size_chart") is not True:
        fail("R19", "size chart not provided")
    if not text(loc.get("local_returns")):
        fail("R19", "local returns policy and contact not written")
    certs = loc.get("category_certs")
    if not (isinstance(certs, list) and certs) and loc.get("certs_not_required") is not True:
        fail("R19", "category certs missing (or certs_not_required not recorded)")


# ---- driver --------------------------------------------------------------------------------

def find_briefs(root: Path) -> list[Path]:
    out = []
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_WALK]
        out.extend(Path(current) / f for f in filenames if f.endswith(".visual-brief.json"))
    return sorted(out)


def check(root: Path, briefs: list[Path]) -> int:
    failures = 0
    for brief in briefs:
        label = brief.relative_to(root).as_posix() if root in brief.parents else str(brief)
        try:
            data = json.loads(brief.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as exc:
            print(f"ERROR {label}: {exc}")
            return 2

        def fail(row: str, message: str) -> None:
            nonlocal failures
            failures += 1
            print(f"FAIL {row} {label}: {message}")

        if data.get("platform") not in ("douyin", "tiktok"):
            fail("R11", "platform must be douyin or tiktok")
        r08(brief, data, fail)
        r09_r10(data, fail)
        r11_r15(brief, data, fail)
        r13(data, fail)
        r17(brief, data, fail)
        r18(brief, data, fail)
        r19(data, fail)
    print(f"SUMMARY briefs_checked={len(briefs)} failures={failures}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--brief", action="append", default=[])
    args = parser.parse_args()
    root = Path(args.root).resolve()
    briefs = [Path(p).resolve() for p in args.brief] or find_briefs(root)
    return check(root, briefs)


if __name__ == "__main__":
    sys.exit(main())
