"""Two-way proof for check_visual_brief_and_assets.py (audit 5d rows R08 R09 R10 R11 R13 R15 R17 R18 R19).

Each row has a passing case on a complete planted delivery and at least one failing case where
only that row's field is broken. Image and video files are built byte by byte (PNG, JPEG, MP4
headers), so no media tool, network or install is needed.

Run: python -B -m unittest -v tests/rule_checks/test_check_visual_brief_and_assets.py   (from the repo root)
"""
import copy
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_visual_brief_and_assets.py"


def png(width: int, height: int, color_type: int = 2) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + chunk + struct.pack(">I", zlib.crc32(chunk))


def jpeg(width: int, height: int, comps: int = 3, fill: bytes = b"") -> bytes:
    sof = struct.pack(">BHHB", 8, height, width, comps) + b"\x11\x00\x00" * comps
    return (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00"
            + fill + b"\xff\xc0" + struct.pack(">H", 2 + len(sof)) + sof)


def box(kind: str, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind.encode()) + body


def mp4(seconds: float, width: int, height: int) -> bytes:
    mvhd = struct.pack(">IIIII", 0, 0, 0, 1000, int(seconds * 1000)) + b"\x00" * 80
    tkhd = b"\x00" * 76 + struct.pack(">II", width << 16, height << 16)
    return box("ftyp", b"isom\x00\x00\x02\x00") + box("moov", box("mvhd", mvhd) + box("trak", box("tkhd", tkhd)))


def base_brief(platform: str = "douyin") -> dict:
    brief = {
        "platform": platform,
        "max_kb": 500,
        "copy_gate": {"receipt": "receipts/copy-gate.json", "explicit_user_copy": True, "rotation_applied": False,
                      "preserved": {"psd": True, "ids": True, "model_settings": True}},
        "main_image": {"slots": {s: "x" for s in ("feature", "advantage", "benefit", "proof", "scenario")},
                       "selling_points": ["a", "b"], "messages": ["a", "b", "c"], "font_levels": 3},
        "assets": [
            {"path": "out/SKU1-main.png", "kind": "image", "license": "own shoot", "ai_disclosure": "none"},
            {"path": "out/SKU1-main.jpg", "kind": "image", "license": "own shoot", "ai_disclosure": "labelled",
             "ai_generated": True},
            {"path": "out/SKU1-hero.mp4", "kind": "hero_video", "license": "own shoot", "ai_disclosure": "none"},
        ],
        "detail_page": {"modules": [f"M{i}" for i in range(1, 11)],
                        "doubt_map": {f"S{i}": f"M{i}" for i in range(1, 9)}},
        "fact_card": "facts.json",
        "copy_sheet_values": [{"sku": "SKU1", "price": "59.90", "promo": "-10", "spec": "500ml"}],
        "delivery": {"sources": ["SKU1-main.psd"], "exports": ["SKU1-main.png"], "copy_sheet": "SKU1-copy.xlsx",
                     "name_prefix": "SKU1-", "archive_path": "C:\\assets\\D&T\\douyin\\SKU1",
                     "author": "Image Assistant", "reviewer": "Art Director"},
    }
    if platform == "tiktok":
        brief["image_ratio"] = "1:1"
        brief["detail_page"]["doubt_map"].update(
            {"SEA_SIZE": "M6", "SEA_RETURNS": "M9", "SEA_SHIPPING": "M9", "SEA_CERTS": "M7"})
        brief["localization"] = {
            "layers": {k: {"signed_off_by": "native reviewer"} for k in ("language", "currency", "scene", "culture")},
            "fx": {"rate_basis": "BI mid rate", "timestamp": "2026-12-10T09:00:00+07:00"},
            "size_chart": True, "local_returns": "7-day returns, wa.me/62000", "category_certs": ["BPOM"]}
    return brief


class VisualBriefCheck(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.files = {
            "receipts/copy-gate.json": b"{}",
            "out/SKU1-main.png": png(800, 800),
            "out/SKU1-main.jpg": jpeg(800, 800),
            "out/SKU1-hero.mp4": mp4(8.0, 720, 1280),
            "facts.json": json.dumps({"skus": {"SKU1": {"price": "59.90", "promo": "-10", "spec": "500ml"}}}).encode(),
        }

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self, brief: dict, **overrides: bytes) -> subprocess.CompletedProcess:
        for rel, data in {**self.files, **overrides}.items():
            target = self.dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        path = self.dir / "SKU1.visual-brief.json"
        path.write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.dir)],
                              capture_output=True, text=True, encoding="utf-8")

    def assert_pass(self, brief: dict, **overrides: bytes):
        result = self.run_check(brief, **overrides)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SUMMARY briefs_checked=1 failures=0", result.stdout)

    def assert_only_row(self, row: str, brief: dict, needle: str = "", **overrides: bytes):
        result = self.run_check(brief, **overrides)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        rows = {line.split()[1] for line in result.stdout.splitlines() if line.startswith("FAIL")}
        self.assertEqual(rows, {row}, result.stdout)
        self.assertIn(needle, result.stdout)

    # ---- R08 copy gate ----
    def test_R08_pass_receipt_and_rotation_isolated(self):
        self.assert_pass(base_brief())

    def test_R08_fail_missing_receipt(self):
        b = base_brief(); b["copy_gate"]["receipt"] = "receipts/gone.json"
        self.assert_only_row("R08", b, "receipt not found")

    def test_R08_fail_rotation_on_explicit_user_copy(self):
        b = base_brief(); b["copy_gate"]["rotation_applied"] = True
        self.assert_only_row("R08", b, "skip rotation")

    def test_R08_fail_psd_not_preserved(self):
        b = base_brief(); b["copy_gate"]["preserved"]["psd"] = False
        self.assert_only_row("R08", b, "psd")

    # ---- R09 five slots ----
    def test_R09_pass_all_five_slots(self):
        self.assert_pass(base_brief())

    def test_R09_fail_missing_proof_slot(self):
        b = base_brief(); del b["main_image"]["slots"]["proof"]
        self.assert_only_row("R09", b, "slot proof")

    def test_R09_fail_empty_scenario_slot(self):
        b = base_brief(); b["main_image"]["slots"]["scenario"] = " "
        self.assert_only_row("R09", b, "slot scenario")

    # ---- R10 thresholds ----
    def test_R10_pass_at_caps(self):
        self.assert_pass(base_brief())

    def test_R10_fail_three_selling_points(self):
        b = base_brief(); b["main_image"]["selling_points"] = ["a", "b", "c"]
        self.assert_only_row("R10", b, "selling_points=3 exceeds 2")

    def test_R10_fail_four_messages(self):
        b = base_brief(); b["main_image"]["messages"] = ["a", "b", "c", "d"]
        self.assert_only_row("R10", b, "messages=4 exceeds 3")

    def test_R10_fail_four_font_levels(self):
        b = base_brief(); b["main_image"]["font_levels"] = 4
        self.assert_only_row("R10", b, "font_levels=4 exceeds 3")

    # ---- R11 asset headers ----
    def test_R11_pass_square_rgb_and_vertical_6s_video(self):
        self.assert_pass(base_brief(), **{"out/SKU1-hero.mp4": mp4(6.0, 720, 1280)})

    def test_R11_fail_douyin_image_not_square(self):
        self.assert_only_row("R11", base_brief(), "is not 1:1", **{"out/SKU1-main.png": png(800, 1000)})

    def test_R11_fail_grayscale_png_and_cmyk_jpeg(self):
        result = self.run_check(base_brief(), **{"out/SKU1-main.png": png(800, 800, 0),
                                                 "out/SKU1-main.jpg": jpeg(800, 800, 4)})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("png-type0 is not RGB", result.stdout)
        self.assertIn("jpeg-4ch is not RGB", result.stdout)

    def test_R11_fail_over_size_cap(self):
        b = base_brief(); b["max_kb"] = 0.01
        self.assert_only_row("R11", b, "exceeds 0.01 KB")

    def test_R11_fail_size_cap_not_declared(self):
        b = base_brief(); del b["max_kb"]
        self.assert_only_row("R11", b, "max_kb")

    def test_R11_fail_short_video(self):
        self.assert_only_row("R11", base_brief(), "under 6s", **{"out/SKU1-hero.mp4": mp4(5.5, 720, 1280)})

    def test_R11_fail_horizontal_video(self):
        self.assert_only_row("R11", base_brief(), "not vertical", **{"out/SKU1-hero.mp4": mp4(8.0, 1280, 720)})

    # ---- R13 doubt map ----
    def test_R13_pass_douyin_eight_doubts(self):
        self.assert_pass(base_brief())

    def test_R13_pass_tiktok_eight_plus_four(self):
        self.assert_pass(base_brief("tiktok"))

    def test_R13_fail_unmapped_standard_doubt(self):
        b = base_brief(); del b["detail_page"]["doubt_map"]["S5"]
        self.assert_only_row("R13", b, "doubt S5 has no answering module")

    def test_R13_fail_tiktok_missing_sea_doubt(self):
        b = base_brief("tiktok"); del b["detail_page"]["doubt_map"]["SEA_RETURNS"]
        self.assert_only_row("R13", b, "SEA_RETURNS")

    def test_R13_fail_module_not_in_skeleton(self):
        b = base_brief(); b["detail_page"]["doubt_map"]["S1"] = "M99"
        self.assert_only_row("R13", b, "not a skeleton module")

    def test_R13_fail_skeleton_not_ten_modules(self):
        b = base_brief(); b["detail_page"]["modules"] = [f"M{i}" for i in range(1, 10)]
        result = self.run_check(b)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("must list 10 distinct non-empty modules", result.stdout)

    # ---- R15 licences and AI disclosure ----
    def test_R15_pass_licensed_and_labelled(self):
        self.assert_pass(base_brief())

    def test_R15_fail_missing_licence(self):
        b = base_brief(); b["assets"][0]["license"] = ""
        self.assert_only_row("R15", b, "licence not recorded")

    def test_R15_fail_ai_generated_not_labelled(self):
        b = base_brief(); b["assets"][1]["ai_disclosure"] = "none"
        self.assert_only_row("R15", b, "not labelled")

    def test_R15_fail_disclosure_missing(self):
        b = base_brief(); del b["assets"][2]["ai_disclosure"]
        self.assert_only_row("R15", b, "ai_disclosure must be one of")

    # ---- R17 facts ----
    def test_R17_pass_matches_fact_card(self):
        self.assert_pass(base_brief())

    def test_R17_fail_price_mismatch(self):
        b = base_brief(); b["copy_sheet_values"][0]["price"] = "49.90"
        self.assert_only_row("R17", b, "price: copy '49.90' != fact card '59.90'")

    def test_R17_fail_unknown_sku(self):
        b = base_brief(); b["copy_sheet_values"][0]["sku"] = "SKU9"
        self.assert_only_row("R17", b, "not in approved fact card")

    # ---- R18 delivery ----
    def test_R18_pass_complete_delivery(self):
        self.assert_pass(base_brief())

    def test_R18_fail_reviewer_is_author(self):
        b = base_brief(); b["delivery"]["reviewer"] = "image assistant"
        self.assert_only_row("R18", b, "second person")

    def test_R18_fail_no_editable_source(self):
        b = base_brief(); b["delivery"]["sources"] = ["SKU1-main.png"]
        self.assert_only_row("R18", b, ".psd/.ai")

    def test_R18_fail_archive_outside_assets_root(self):
        b = base_brief(); b["delivery"]["archive_path"] = "D:\\tmp\\SKU1"
        self.assert_only_row("R18", b, "not strictly under C:\\assets\\D&T")

    def test_R18_fail_naming_not_unified(self):
        b = base_brief(); b["delivery"]["exports"] = ["final_v2.png"]
        self.assert_only_row("R18", b, "does not follow name prefix")

    # ---- R19 TikTok localisation ----
    def test_R19_pass_tiktok_localisation_complete(self):
        self.assert_pass(base_brief("tiktok"))

    def test_R19_pass_not_required_on_douyin(self):
        self.assert_pass(base_brief("douyin"))

    def test_R19_fail_layer_not_signed_off(self):
        b = base_brief("tiktok"); b["localization"]["layers"]["culture"] = {}
        self.assert_only_row("R19", b, "layer culture not signed off")

    def test_R19_fail_three_layers(self):
        b = base_brief("tiktok"); del b["localization"]["layers"]["scene"]
        self.assert_only_row("R19", b, "layer scene not signed off")

    def test_R19_fail_fx_timestamp_missing(self):
        b = base_brief("tiktok"); del b["localization"]["fx"]["timestamp"]
        self.assert_only_row("R19", b, "FX timestamp")

    def test_R19_fail_no_size_chart_returns_or_certs(self):
        b = base_brief("tiktok")
        b["localization"].update(size_chart=False, local_returns="", category_certs=[])
        result = self.run_check(b)
        self.assertEqual(result.returncode, 1, result.stdout)
        for needle in ("size chart", "local returns", "category certs"):
            self.assertIn(needle, result.stdout)

    # ---- Role 2 r1 remediation (PR #57, head e70acf6) ----
    def test_R17_fail_missing_required_fact_fields(self):  # item 1
        b = base_brief(); b["copy_sheet_values"] = [{"sku": "SKU1"}]
        self.assert_only_row("R17", b, "price: missing from copy sheet")
        b = base_brief(); del b["copy_sheet_values"][0]["spec"]
        self.assert_only_row("R17", b, "spec: missing from copy sheet")

    def test_R17_fail_promo_or_spec_mismatch(self):  # item 1
        b = base_brief(); b["copy_sheet_values"][0]["promo"] = "-20"
        self.assert_only_row("R17", b, "promo: copy '-20'")
        b = base_brief(); b["copy_sheet_values"][0]["spec"] = "750ml"
        self.assert_only_row("R17", b, "spec: copy '750ml'")

    def test_R11_fail_zero_or_non_string_ratio(self):  # item 2
        for ratio in ("0:0", "1:0", 1):
            b = base_brief("tiktok"); b["image_ratio"] = ratio
            with self.subTest(ratio=ratio):
                self.assert_only_row("R11", b, "image_ratio not declared")

    def test_R11_fail_zero_dimension_png(self):  # item 3
        self.assert_only_row("R11", base_brief(), "not positive", **{"out/SKU1-main.png": png(0, 0)})

    def test_R11_pass_jpeg_fill_bytes_before_sof(self):  # item 3
        self.assert_pass(base_brief(), **{"out/SKU1-main.jpg": jpeg(800, 800, fill=b"\xff\xff")})

    def test_R11_fail_zero_width_video(self):  # item 3
        self.assert_only_row("R11", base_brief(), "positive dimensions", **{"out/SKU1-hero.mp4": mp4(8.0, 0, 100)})

    def test_R11_fail_video_without_tkhd(self):  # item 3
        mvhd = struct.pack(">IIIII", 0, 0, 0, 1000, 8000) + b"\x00" * 80
        bare = box("ftyp", b"isom\x00\x00\x02\x00") + box("moov", box("mvhd", mvhd))
        self.assert_only_row("R11", base_brief(), "positive dimensions", **{"out/SKU1-hero.mp4": bare})

    def test_R19_fail_wrong_layer_names(self):  # item 4
        b = base_brief("tiktok")
        b["localization"]["layers"] = {k: {"signed_off_by": "x"} for k in ("a", "b", "c", "d")}
        self.assert_only_row("R19", b, "layer language not signed off")

    def test_R19_fail_blank_category_cert(self):  # item 4
        b = base_brief("tiktok"); b["localization"]["category_certs"] = [""]
        self.assert_only_row("R19", b, "category certs missing or blank")

    def test_R19_pass_certs_not_required(self):  # item 4
        b = base_brief("tiktok"); b["localization"].update(category_certs=[], certs_not_required=True)
        self.assert_pass(b)

    def test_R18_fail_archive_path_traversal(self):  # item 5
        b = base_brief(); b["delivery"]["archive_path"] = "C:\\assets\\D&T\\..\\outside\\SKU1"
        self.assert_only_row("R18", b, "not strictly under")

    def test_R18_fail_archive_is_root_itself(self):  # item 5
        b = base_brief(); b["delivery"]["archive_path"] = "C:\\assets\\D&T"
        self.assert_only_row("R18", b, "not strictly under")

    def test_R18_fail_sources_not_list(self):  # item 5
        b = base_brief(); b["delivery"]["sources"] = "SKU1-main.psd"
        self.assert_only_row("R18", b, "sources must be a list")

    def test_R10_fail_zero_font_levels(self):  # item 6
        b = base_brief(); b["main_image"]["font_levels"] = 0
        self.assert_only_row("R10", b, "must be at least 1")

    def test_R13_fail_duplicate_or_blank_modules(self):  # item 6
        for modules in (["M1"] * 10, [""] * 10):
            b = base_brief(); b["detail_page"]["modules"] = modules
            with self.subTest(modules=modules[0]):
                self.assert_only_row("R13", b, "10 distinct non-empty modules")

    def test_wrong_typed_fields_fail_without_traceback(self):  # item 7
        b = base_brief("tiktok")
        b["copy_gate"]["preserved"] = ["psd"]
        b["main_image"]["slots"] = ["feature"]
        b["assets"] = ["out/SKU1-main.png"]
        b["detail_page"]["doubt_map"] = ["S1"]
        b["copy_sheet_values"] = ["SKU1"]
        b["localization"]["layers"] = ["language"]
        b["localization"]["fx"] = "BI"
        result = self.run_check(b)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        rows = {line.split()[1] for line in result.stdout.splitlines() if line.startswith("FAIL")}
        self.assertEqual(rows, {"R08", "R09", "R11", "R13", "R15", "R17", "R19"}, result.stdout)

    # ---- driver ----
    def test_unreadable_brief_exits_2(self):
        (self.dir / "bad.visual-brief.json").write_text("{not json", encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.dir)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2, result.stdout)

    def test_real_repo_runs_offline(self):
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(ROOT)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        self.assertIn("SUMMARY briefs_checked=", result.stdout)


if __name__ == "__main__":
    unittest.main()
