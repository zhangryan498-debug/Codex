"""Rule checks R08 R09 R10 R11 R13 R15 R17 R18 R19: visual brief and delivered assets.

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that
name this script. Canonical lines: D01 = .agents/skills/douyin-visual-designer-playbook/SKILL.md,
D02 = .agents/skills/tiktok-visual-designer-playbook/SKILL.md, D33 = templates/美工设计/视觉验收清单.md.

A delivery is described by one structured brief, a JSON file named *.visual-brief.json.
Paths inside a brief are relative to the brief's folder unless absolute. Per row:

  R08 copy gate (D01 L19-21): copy_gate.receipt exists; explicit user copy means no
      rotation was applied; PSD, IDs and model settings are recorded as preserved.
  R09 five slots (D01 L74-82, D33 L17): main_image.slots has feature, advantage, benefit,
      proof and scenario, each non-empty.
  R10 thresholds (D01 L74, L90-91): selling_points <= 2, messages <= 3, 1 <= font_levels <= 3.
  R11 asset headers (D01 L84, D33 L8-11): every image is RGB (PNG/JPEG header) with positive
      dimensions, within the brief's declared max_kb, and matches the ratio (Douyin 1:1;
      TikTok the declared image_ratio). Every hero video (MP4 header) is >= 6 s and vertical
      (height > width > 0). The size cap is the brief's own number: the rule sources give no
      figure to hard-code.
  R13 doubt map (D01 L104-129, D02 L166-177): the skeleton lists 10 distinct non-empty modules;
      all 8 standard doubts (S1-S8), plus the 4 non-COD SEA doubts on TikTok, map to one of them.
  R15 licences (D33 L28-30): every asset records a licence and an AI-disclosure status;
      AI-generated assets must be labelled. Face-swap judgement stays human review.
  R17 facts (D33 L21, L32): every price/promo/spec the approved fact card holds for a SKU is
      present in the copy sheet row and equal to it.
  R18 delivery (D33 L58-74): editable source (.psd/.ai), exports, copy sheet, unified name
      prefix, archive path (normalised) strictly under C:\\assets\\D&T, and reviewer != author.
  R19 TikTok localisation (D02 L71-148, D33 L46-54): the 4 D02 layers (language L71,
      currency L77, scene L82, culture L88) signed off, FX basis and timestamp, size chart,
      local returns contact, non-blank category certs (or a recorded not-required).
      Cultural naturalness stays human review.

A field of the wrong JSON type is reported as FAIL for its row, never as a traceback.
No network, no installs. Headers are read with the standard library only.

Usage: python -B scripts/rule_checks/check_visual_brief_and_assets.py [--root <repo root>] [--brief <file> ...]
Without --brief, every *.visual-brief.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no brief exists; the SUMMARY line says so), 1 = rule failures,
2 = a brief is unreadable.
"""
import argparse
import json
import ntpath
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
LOCALIZATION_LAYERS = ("language", "currency", "scene", "culture")  # D02 L71, L77, L82, L88
FACT_FIELDS = ("price", "promo", "spec")
MODULE_COUNT = 10
MAX_SELLING_POINTS, MAX_MESSAGES, MAX_FONT_LEVELS = 2, 3, 3
MIN_VIDEO_SECONDS = 6.0
AI_DISCLOSURE = {"none", "labelled"}
ARCHIVE_ROOT = "c:/assets/d&t/"
JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def resolve(brief: Path, rel: str) -> Path:
    path = Path(rel)
    return path if path.is_absolute() else brief.parent / path


# ---- header probes -------------------------------------------------------------------------

def probe_image(path: Path) -> dict:
    """Width, height and RGB flag from a PNG IHDR or JPEG SOF header."""
    data = path.read_bytes()
    info = None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height, _depth, color_type = struct.unpack(">IIBB", data[16:26])
        info = {"width": width, "height": height, "rgb": color_type in (2, 3, 6), "mode": f"png-type{color_type}"}
    elif data[:2] == b"\xff\xd8":
        i = 2
        while i < len(data) and info is None:
            if data[i] != 0xFF:
                raise ValueError(f"JPEG marker expected at byte {i}")
            while i < len(data) and data[i] == 0xFF:  # fill bytes before a marker are legal
                i += 1
            if i >= len(data):
                break
            marker = data[i]
            i += 1
            if marker == 0x01 or 0xD0 <= marker <= 0xD9:  # standalone markers carry no length
                continue
            if marker == 0xDA:  # start of scan: no frame header came first
                break
            length = struct.unpack(">H", data[i:i + 2])[0]
            if length < 2:
                raise ValueError(f"JPEG segment length {length} < 2")
            if marker in JPEG_SOF:
                height, width = struct.unpack(">HH", data[i + 3:i + 7])
                comps = data[i + 7]
                info = {"width": width, "height": height, "rgb": comps == 3, "mode": f"jpeg-{comps}ch"}
            i += length
    if info is None:
        raise ValueError("no PNG IHDR or JPEG frame header")
    if info["width"] <= 0 or info["height"] <= 0:
        raise ValueError(f"dimensions {info['width']}x{info['height']} are not positive")
    return info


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
                for leaf, _lbody, lend in mp4_boxes(data, sbody, send):
                    if leaf == "tkhd":
                        w, h = struct.unpack(">II", data[lend - 8:lend])
                        if (w >> 16) * (h >> 16) > width * height:
                            width, height = w >> 16, h >> 16
    if duration is None:
        raise ValueError("no moov/mvhd box")
    if width <= 0 or height <= 0:
        raise ValueError(f"no track with positive dimensions ({width}x{height})")
    return {"duration": duration, "width": width, "height": height}


def parse_ratio(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", value)
    if not match:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    return (a, b) if a > 0 and b > 0 else None


# ---- rows ----------------------------------------------------------------------------------

def r08(brief: Path, b: dict, fail) -> None:
    gate = b.get("copy_gate")
    if not isinstance(gate, dict):
        return fail("R08", "copy_gate record missing")
    receipt = gate.get("receipt")
    if not text(receipt) or not resolve(brief, receipt).is_file():
        fail("R08", f"copy-gate receipt not found: {receipt!r}")
    if gate.get("explicit_user_copy") is True and gate.get("rotation_applied") is not False:
        fail("R08", "explicit user copy must skip rotation (rotation_applied must be false)")
    preserved = as_dict(gate.get("preserved"))
    for key in ("psd", "ids", "model_settings"):
        if preserved.get(key) is not True:
            fail("R08", f"copy gate did not record {key} as preserved")


def r09_r10(b: dict, fail) -> None:
    main = b.get("main_image")
    if not isinstance(main, dict):
        fail("R09", "main_image record missing")
        return fail("R10", "main_image record missing")
    slots = as_dict(main.get("slots"))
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
    elif levels < 1:
        fail("R10", f"font_levels={levels} must be at least 1")


def r11_r15(brief: Path, b: dict, fail) -> None:
    platform = b.get("platform")
    assets = b.get("assets")
    if not isinstance(assets, list) or not assets:
        fail("R11", "assets list missing or empty")
        return fail("R15", "assets list missing or empty")
    max_kb = b.get("max_kb")
    ratio = parse_ratio("1:1" if platform == "douyin" else b.get("image_ratio"))
    if not isinstance(max_kb, (int, float)) or isinstance(max_kb, bool) or max_kb <= 0:
        fail("R11", "max_kb (platform size cap) not declared")
        max_kb = None
    if ratio is None:
        fail("R11", "image_ratio not declared as a positive W:H for this platform")
    for index, asset in enumerate(assets):
        if not isinstance(asset, dict):
            fail("R11", f"assets[{index}] is not an object")
            fail("R15", f"assets[{index}] is not an object")
            continue
        rel = asset.get("path")
        label = rel if text(rel) else f"assets[{index}]"
        # R15 metadata first: it does not depend on the file being readable.
        if not text(asset.get("license")):
            fail("R15", f"{label}: licence not recorded")
        disclosure = asset.get("ai_disclosure")
        if not isinstance(disclosure, str) or disclosure not in AI_DISCLOSURE:
            fail("R15", f"{label}: ai_disclosure must be one of {sorted(AI_DISCLOSURE)}")
        elif asset.get("ai_generated") is True and disclosure != "labelled":
            fail("R15", f"{label}: AI-generated asset is not labelled")
        if not text(rel) or not resolve(brief, rel).is_file():
            fail("R11", f"{label}: asset file not found")
            continue
        path = resolve(brief, rel)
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
    if not isinstance(modules, list):
        modules = []
    names = [m.strip() for m in modules if text(m)]
    if len(modules) != MODULE_COUNT or len(names) != MODULE_COUNT or len(set(names)) != MODULE_COUNT:
        fail("R13", f"detail skeleton must list {MODULE_COUNT} distinct non-empty modules")
    mapping = as_dict(page.get("doubt_map"))
    required = STANDARD_DOUBTS + (SEA_DOUBTS if b.get("platform") == "tiktok" else ())
    for doubt in required:
        target = mapping.get(doubt)
        if not text(target):
            fail("R13", f"doubt {doubt} has no answering module")
        elif target.strip() not in names:
            fail("R13", f"doubt {doubt} maps to {target!r}, not a skeleton module")


def r17(brief: Path, b: dict, fail) -> None:
    rows = b.get("copy_sheet_values")
    if not isinstance(rows, list) or not rows:
        return fail("R17", "copy_sheet_values missing or empty")
    card_rel = b.get("fact_card")
    try:
        card = json.loads(resolve(brief, card_rel).read_text(encoding="utf-8-sig"))
        skus = card["skus"]
        if not isinstance(skus, dict):
            raise TypeError("skus is not an object")
    except (OSError, ValueError, KeyError, TypeError):
        return fail("R17", f"approved fact card unreadable: {card_rel!r}")
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            fail("R17", f"copy_sheet_values[{index}] is not an object")
            continue
        sku = row.get("sku")
        fact = skus.get(sku) if isinstance(sku, str) else None
        if not isinstance(fact, dict):
            fail("R17", f"SKU {sku!r} not in approved fact card")
            continue
        fields = [f for f in FACT_FIELDS if f in row or not blank(fact.get(f))]
        if not fields:
            fail("R17", f"SKU {sku}: neither copy sheet nor fact card gives price, promo or spec")
        for field in fields:
            if field not in row:
                fail("R17", f"SKU {sku} {field}: missing from copy sheet (fact card {fact.get(field)!r})")
            elif str(row[field]).strip() != str(fact.get(field, "")).strip():
                fail("R17", f"SKU {sku} {field}: copy {row[field]!r} != fact card {fact.get(field)!r}")


def r18(b: dict, fail) -> None:
    d = b.get("delivery")
    if not isinstance(d, dict):
        return fail("R18", "delivery record missing")
    sources, exports = d.get("sources"), d.get("exports")
    if not isinstance(sources, list):
        fail("R18", "sources must be a list")
        sources = []
    if not isinstance(exports, list):
        fail("R18", "exports must be a list")
        exports = []
    if not any(isinstance(s, str) and s.lower().endswith((".psd", ".ai")) for s in sources):
        fail("R18", "no editable source (.psd/.ai) delivered")
    if not exports:
        fail("R18", "no exports delivered")
    if not text(d.get("copy_sheet")):
        fail("R18", "copy sheet not delivered")
    prefix = d.get("name_prefix")
    if not text(prefix):
        fail("R18", "name_prefix (unified naming) not declared")
    else:
        for name in sources + exports:
            if not isinstance(name, str) or not ntpath.basename(name.replace("/", "\\")).startswith(prefix):
                fail("R18", f"{name!r} does not follow name prefix {prefix!r}")
    archive_raw = d.get("archive_path")
    archive = ""
    if text(archive_raw):
        archive = ntpath.normpath(archive_raw.replace("/", "\\")).replace("\\", "/").lower().rstrip("/") + "/"
    if not archive.startswith(ARCHIVE_ROOT) or archive == ARCHIVE_ROOT:
        fail("R18", f"archive path {archive_raw!r} is not strictly under C:\\assets\\D&T")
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
    layers = as_dict(loc.get("layers"))
    for name in LOCALIZATION_LAYERS:
        if not text(as_dict(layers.get(name)).get("signed_off_by")):
            fail("R19", f"localisation layer {name} not signed off")
    fx = as_dict(loc.get("fx"))
    if not text(fx.get("rate_basis")):
        fail("R19", "FX rate basis not recorded")
    stamp = fx.get("timestamp")
    try:
        if not text(stamp):
            raise ValueError
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        fail("R19", f"FX timestamp missing or not ISO 8601: {stamp!r}")
    if loc.get("size_chart") is not True:
        fail("R19", "size chart not provided")
    if not text(loc.get("local_returns")):
        fail("R19", "local returns policy and contact not written")
    certs = loc.get("category_certs")
    certs_ok = isinstance(certs, list) and certs and all(text(c) for c in certs)
    if not certs_ok and loc.get("certs_not_required") is not True:
        fail("R19", "category certs missing or blank (or certs_not_required not recorded)")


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
        r18(data, fail)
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
