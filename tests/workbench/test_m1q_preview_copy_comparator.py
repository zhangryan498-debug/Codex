"""M1-Q acceptance test suite: real M1-P Pass-1/Pass-2 previews + 7 seeded faults vs M1-A matrix.

Run (from repo root):
    python -B -X utf8 -m unittest tests/workbench/test_m1q_preview_copy_comparator.py -v
"""

import ast
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
COMPARATOR_SCRIPT = WORKBENCH_TESTS_DIR / "compare_m1q_preview_copy.py"
CAPTURE_SCRIPT = WORKBENCH_TESTS_DIR / "capture-m1q-real-previews.cjs"

if str(WORKBENCH_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(WORKBENCH_TESTS_DIR))

import compare_m1q_preview_copy as comparator  # noqa: E402
from test_m1a_seller_facts_copy_matrix import (  # noqa: E402
    FORBIDDEN_MEDIA_AND_FONT_SUFFIXES,
    load_matrix,
    validate_matrix,
)

FORBIDDEN_COMPARATOR_IMPORTS = {
    "urllib",
    "http",
    "requests",
    "httpx",
    "socket",
    "provider_google_flow",
    "PIL",
    "cv2",
    "moviepy",
    "imageio",
}


class M1QPreviewCopyComparatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="dt-m1q-test-"))
        cls.bundle_path = cls.temp_dir / "real-m1p-bundle.json"
        cls.matrix = load_matrix()
        cls.real_bundle = comparator.capture_real_bundle(out_path=cls.bundle_path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _run_cli(self, bundle_path, *, seed_fault=None, json_out=None):
        cmd = [sys.executable, "-B", "-X", "utf8", str(COMPARATOR_SCRIPT), "--bundle", str(bundle_path)]
        if seed_fault:
            cmd.extend(["--seed-fault", seed_fault])
        if json_out:
            cmd.extend(["--json-out", str(json_out)])
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def _assert_non_signoff(self, output_text, report_json=None):
        lower = output_text.casefold()
        self.assertIn("zero commercial sign-off", lower)
        self.assertIn("hs-08", lower)
        self.assertIn("commercial_signoff=false", lower)
        self.assertIn("native_language_hs08_signoff=false", lower)
        if report_json is not None:
            stmt = report_json["signoff_statement"]
            self.assertIs(stmt["commercial_signoff"], False)
            self.assertIs(stmt["commercial_signoff_claimed"], False)
            self.assertIs(stmt["native_language_hs08_signoff"], False)
            self.assertIs(stmt["hs08_signoff_claimed"], False)
            self.assertIn("ZERO commercial sign-off", stmt["disclaimer"])
            self.assertIn("HS-08", stmt["disclaimer"])

    def _write_mutated_and_run(self, name, mutated_bundle):
        bundle_file = self.temp_dir / f"mutated-{name}.json"
        report_file = self.temp_dir / f"report-{name}.json"
        bundle_file.write_text(json.dumps(mutated_bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        proc = self._run_cli(bundle_file, json_out=report_file)
        report = json.loads(report_file.read_text(encoding="utf-8"))
        return proc, report

    def test_intact_real_m1p_previews_exit_zero_with_non_signoff_statement(self):
        self.assertEqual(validate_matrix(self.matrix), [])
        report_file = self.temp_dir / "report-intact.json"
        proc = self._run_cli(self.bundle_path, json_out=report_file)
        self.assertEqual(proc.returncode, 0, f"Expected exit 0 on real M1-P previews:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        report = json.loads(report_file.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["fault_count"], 0)
        self.assertEqual(report["faults"], [])
        self.assertEqual(report["phases_checked"], ["pass_1_active", "pass_2_pre_stop", "pass_2_superseded"])
        self._assert_non_signoff(proc.stdout, report)

        # Confirm real provenance from M1-P run (not synthetic hand-typed fixtures).
        prov = self.real_bundle["provenance"]
        self.assertEqual(self.real_bundle["capture_mode"], "real_m1p_browser_and_server")
        self.assertNotEqual(prov["port"], 8788)
        self.assertTrue(prov["port_8788_closed_before"])
        self.assertTrue(prov["port_8788_closed_after"])
        self.assertEqual(prov["egress_attempts"], 0)
        self.assertEqual(prov["foreign_requests"], [])
        self.assertTrue(prov["harness_clean_shutdown"])
        self.assertEqual(
            self.real_bundle["pass_1_active"]["seller_evidence"]["draft_files"],
            self.real_bundle["pass_2_superseded"]["seller_evidence"]["draft_files"],
        )

    def test_all_seven_cli_seeded_faults_fail_closed_with_named_reasons(self):
        for fault_name, expected_code in comparator.SEEDED_FAULT_CODES.items():
            with self.subTest(fault=fault_name, expected_code=expected_code):
                report_file = self.temp_dir / f"report-seed-{fault_name}.json"
                proc = self._run_cli(self.bundle_path, seed_fault=fault_name, json_out=report_file)
                self.assertNotEqual(proc.returncode, 0, f"Seeded fault {fault_name} must fail closed (non-zero exit)")
                report = json.loads(report_file.read_text(encoding="utf-8"))
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(expected_code, report["fault_codes"], f"Missing {expected_code} in {report['faults']}")
                self.assertIn(expected_code, proc.stderr)
                self._assert_non_signoff(proc.stderr, report)

    def test_fault_a_seller_source_mismatch_variants(self):
        # Variant 1: DOM rendered source hash tampered while API stayed intact.
        dom_tampered = deepcopy(self.real_bundle)
        first_hash = str(next(iter(dom_tampered["pass_1_active"]["api_draft_view"]["current_draft"]["seller_source_sha256"].values())))[:12]
        dom_tampered["pass_1_active"]["dom"]["cards"][0]["sourceText"] = (
            dom_tampered["pass_1_active"]["dom"]["cards"][0]["sourceText"].replace(first_hash, "000000000000")
        )
        proc, report = self._write_mutated_and_run("source-dom", dom_tampered)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("SELLER_SOURCE_MISMATCH", report["fault_codes"])

        # Variant 2: Server seller evidence origin altered to competitor_catalog.
        origin_tampered = deepcopy(self.real_bundle)
        origin_tampered["pass_1_active"]["seller_evidence"]["seller_sources"]["SYN-SELLER-CAT-PH-DESK-001"]["record"]["origin"] = "competitor_catalog"
        proc2, report2 = self._write_mutated_and_run("source-origin", origin_tampered)
        self.assertNotEqual(proc2.returncode, 0)
        self.assertIn("SELLER_SOURCE_MISMATCH", report2["fault_codes"])

    def test_fault_b_unit_mismatch_variants(self):
        # Variant 1: Rendered DOM dimension unit swapped to inches ("in") while API stays "cm".
        dom_unit = deepcopy(self.real_bundle)
        dom_unit["pass_1_active"]["dom"]["cards"][0]["dimsDd"] = ["24 in", "16 in", "9 in"]
        proc, report = self._write_mutated_and_run("unit-dom", dom_unit)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("UNIT_MISMATCH", report["fault_codes"])

        # Variant 2: Title term unit swapped ("3 Cm" instead of "3 Compartments").
        title_unit = deepcopy(self.real_bundle)
        title_unit["pass_1_active"]["api_draft_view"]["current_draft"]["title"] = "Desk Organizer Pouch | 3 Cm | 1 Piece"
        title_unit["pass_1_active"]["dom"]["cards"][0]["titleText"] = "标题：Desk Organizer Pouch | 3 Cm | 1 Piece"
        proc2, report2 = self._write_mutated_and_run("unit-title", title_unit)
        self.assertNotEqual(proc2.returncode, 0)
        self.assertIn("UNIT_MISMATCH", report2["fault_codes"])

    def test_fault_g_hidden_historical_badge_still_fails_closed(self):
        # Even if textContent still says "historical · 已失效", a non-visible badge MUST fail closed.
        hidden_badge = deepcopy(self.real_bundle)
        hidden_badge["pass_2_superseded"]["dom"]["cards"][0]["badgeVisible"] = False
        hidden_badge["pass_2_superseded"]["dom"]["cards"][0]["badgeRect"] = {"width": 0, "height": 0}
        proc, report = self._write_mutated_and_run("hidden-historical-badge", hidden_badge)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("MISSING_HISTORICAL_LABEL", report["fault_codes"])

    def test_r1_p2_regression_1_wrong_displayed_sku_revision_fails_each_phase(self):
        # Finding 1: DOM-only change of "SKU PH-SYN-SKU 第 1 版" -> "SKU PH-SYN-SKU 第 2 版"
        # must exit 1 with SELLER_SOURCE_MISMATCH in each phase while "第 1 版决定" stays intact.
        for phase_name in ("pass_1_active", "pass_2_pre_stop", "pass_2_superseded"):
            with self.subTest(phase=phase_name):
                mutated = deepcopy(self.real_bundle)
                card = mutated[phase_name]["dom"]["cards"][0]
                self.assertIn("第 1 版决定", card["sourceText"])
                self.assertIn("SKU PH-SYN-SKU 第 1 版", card["sourceText"])
                card["sourceText"] = card["sourceText"].replace("SKU PH-SYN-SKU 第 1 版", "SKU PH-SYN-SKU 第 2 版", 1)
                card["cardText"] = card["cardText"].replace("SKU PH-SYN-SKU 第 1 版", "SKU PH-SYN-SKU 第 2 版", 1)
                proc, report = self._write_mutated_and_run(f"r1-p2-f1-sku-rev-{phase_name}", mutated)
                self.assertEqual(proc.returncode, 1, f"Expected exit 1 on {phase_name}, got {proc.returncode}")
                self.assertEqual(report["fault_codes"], ["SELLER_SOURCE_MISMATCH"], report["faults"])
                self.assertTrue(
                    any(
                        f["code"] == "SELLER_SOURCE_MISMATCH" and f["surface"] == f"{phase_name}.dom.sourceText"
                        for f in report["faults"]
                    ),
                    report["faults"],
                )

    def test_r1_p2_regression_2_source_owner_mismatch_draft_only_seller_shop(self):
        # Finding 2: Draft-only seller_shop change to another non-matrix shop with both source records
        # unchanged must exit 1 with SELLER_SOURCE_MISMATCH; consistent runtime workspace/shop stays valid.
        mutated = deepcopy(self.real_bundle)
        mutated["pass_1_active"]["api_draft_view"]["current_draft"]["seller_identity"]["seller_shop"] = (
            "SYN-other-runtime-shop"
        )
        proc, report = self._write_mutated_and_run("r1-p2-f2-source-owner-draft-shop", mutated)
        self.assertEqual(proc.returncode, 1, f"Expected exit 1 on draft-only seller_shop drift, got {proc.returncode}")
        self.assertEqual(report["fault_codes"], ["SELLER_SOURCE_MISMATCH"], report["faults"])
        flagged_surfaces = {f["surface"] for f in report["faults"]}
        self.assertIn("pass_1_active.seller_evidence.SYN-SELLER-CAT-PH-DESK-001.seller_identity", flagged_surfaces)
        self.assertIn("pass_1_active.seller_evidence.SYN-SELLER-SPEC-PH-DESK-001.seller_identity", flagged_surfaces)

    def test_r1_p2_regression_3_cn_only_product_copy_outside_title(self):
        # Finding 3: Appending only "桌面收纳袋" to rendered card copy with titles unchanged
        # must exit 1 with FORBIDDEN_CN_ONLY_STRING, while normal Chinese UI controls still pass.
        mutated = deepcopy(self.real_bundle)
        p1_card = mutated["pass_1_active"]["dom"]["cards"][0]
        p1_card["cardText"] = f"{p1_card['cardText']} 桌面收纳袋"
        proc, report = self._write_mutated_and_run("r1-p2-f3-cn-only-card-copy", mutated)
        self.assertEqual(proc.returncode, 1, f"Expected exit 1 on CN product copy outside title, got {proc.returncode}")
        self.assertEqual(report["fault_codes"], ["FORBIDDEN_CN_ONLY_STRING"], report["faults"])
        self.assertTrue(
            any(
                f["code"] == "FORBIDDEN_CN_ONLY_STRING" and f["surface"] == "pass_1_active.dom.cardText"
                for f in report["faults"]
            ),
            report["faults"],
        )

    def test_r1_p2_regression_4_hidden_historical_child_text_fails_closed(self):
        # Finding 4: A visible badge whose rendered text shows only "已失效" while "historical" sits in a
        # display:none child (so badgeText, badgeVisible, badgeRect, ariaLabel, and revisions stay intact)
        # must exit 1 with MISSING_HISTORICAL_LABEL.
        p2_card_intact = self.real_bundle["pass_2_superseded"]["dom"]["cards"][0]
        self.assertIn("historical", (p2_card_intact.get("badgeVisibleText") or "").casefold())

        mutated = deepcopy(self.real_bundle)
        card = mutated["pass_2_superseded"]["dom"]["cards"][0]
        self.assertTrue(card["badgeVisible"])
        self.assertGreater(card["badgeRect"]["width"], 0)
        self.assertGreater(card["badgeRect"]["height"], 0)
        self.assertIn("historical", card["badgeText"].casefold())
        self.assertIn("historical", mutated["pass_2_superseded"]["dom"]["ariaLabel"].casefold())
        card["badgeVisibleText"] = "已失效"
        proc, report = self._write_mutated_and_run("r1-p2-f4-hidden-historical-child", mutated)
        self.assertEqual(proc.returncode, 1, f"Expected exit 1 on hidden historical child text, got {proc.returncode}")
        self.assertEqual(report["fault_codes"], ["MISSING_HISTORICAL_LABEL"], report["faults"])
        self.assertTrue(
            any(
                f["code"] == "MISSING_HISTORICAL_LABEL" and f["surface"] == "pass_2_superseded.dom.card.badge"
                for f in report["faults"]
            ),
            report["faults"],
        )

    def test_r2_p2_regression_1_opposite_historical_badge_label_rejected_each_pass2_phase(self):
        # Round 2 P2 Finding 1: Replacing "historical" with "nonhistorical" or "not historical"
        # in badgeVisibleText, badgeText, and cardText while keeping ariaLabel and revisions intact
        # must exit 1 with MISSING_HISTORICAL_LABEL in each Pass-2 phase.
        for phase_name in ("pass_2_pre_stop", "pass_2_superseded"):
            for bad_label in ("nonhistorical", "not historical"):
                with self.subTest(phase=phase_name, bad_label=bad_label):
                    mutated = deepcopy(self.real_bundle)
                    card = mutated[phase_name]["dom"]["cards"][0]
                    bad_badge = f"{bad_label} · 已失效"
                    card["badgeText"] = bad_badge
                    card["badgeVisibleText"] = bad_badge
                    card["cardText"] = card["cardText"].replace("historical · 已失效", bad_badge, 1)
                    proc, report = self._write_mutated_and_run(
                        f"r2-p2-f1-{phase_name}-{bad_label.replace(' ', '_')}",
                        mutated,
                    )
                    self.assertEqual(proc.returncode, 1, f"Expected exit 1 for {bad_badge!r} on {phase_name}")
                    self.assertEqual(report["fault_codes"], ["MISSING_HISTORICAL_LABEL"], report["faults"])
                    self.assertTrue(
                        any(
                            f["code"] == "MISSING_HISTORICAL_LABEL" and f["surface"] == f"{phase_name}.dom.card.badge"
                            for f in report["faults"]
                        ),
                        report["faults"],
                    )

    def test_r2_p2_regression_2_extra_visible_card_in_pass1_fails_closed(self):
        # Round 2 P2 Finding 2: Appending an extra visible HISTORICAL card (with "FDA approved" in cardText)
        # to pass_1_active.dom.cards while leaving the original Pass-1 card and API untouched
        # must exit 1 with LIFECYCLE_STATE_MISMATCH on pass_1_active.dom.cards.
        mutated = deepcopy(self.real_bundle)
        extra_card = deepcopy(self.real_bundle["pass_2_superseded"]["dom"]["cards"][0])
        extra_card["cardText"] = f"{extra_card['cardText']} FDA approved"
        mutated["pass_1_active"]["dom"]["cards"].append(extra_card)
        proc, report = self._write_mutated_and_run("r2-p2-f2-pass1-extra-card", mutated)
        self.assertEqual(proc.returncode, 1, f"Expected exit 1 for extra Pass-1 card, got {proc.returncode}")
        self.assertEqual(report["fault_codes"], ["LIFECYCLE_STATE_MISMATCH"], report["faults"])
        self.assertTrue(
            any(
                f["code"] == "LIFECYCLE_STATE_MISMATCH" and f["surface"] == "pass_1_active.dom.cards"
                for f in report["faults"]
            ),
            report["faults"],
        )

    def test_rejects_fabricated_provenance_governance_drift_and_pass1_byte_tamper(self):
        # Fabricated capture mode rejected.
        fake_prov = deepcopy(self.real_bundle)
        fake_prov["capture_mode"] = "hand_typed_fixture"
        proc, report = self._write_mutated_and_run("fake-prov", fake_prov)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("INVALID_PROVENANCE", report["fault_codes"])

        # Coerced unknown policy_facts (None -> False) rejected.
        coerced_policy = deepcopy(self.real_bundle)
        coerced_policy["pass_1_active"]["api_draft_view"]["current_draft"]["policy_facts"]["returns"] = False
        proc2, report2 = self._write_mutated_and_run("coerced-policy", coerced_policy)
        self.assertNotEqual(proc2.returncode, 0)
        self.assertIn("UNKNOWN_POLICY_VIOLATION", report2["fault_codes"])

        # Pass-1 persisted bytes altered after Pass-2 rejected.
        mutated_bytes = deepcopy(self.real_bundle)
        first_file = next(iter(mutated_bytes["pass_2_superseded"]["seller_evidence"]["draft_files"]["files"]))
        mutated_bytes["pass_2_superseded"]["seller_evidence"]["draft_files"]["files"][first_file] = "0" * 64
        proc3, report3 = self._write_mutated_and_run("pass1-bytes", mutated_bytes)
        self.assertNotEqual(proc3.returncode, 0)
        self.assertIn("PASS1_BYTES_MODIFIED", report3["fault_codes"])

    def test_protected_boundaries_and_zero_pycache(self):
        # Comparator module must not import network, media, font, or gflow libraries.
        tree = ast.parse(COMPARATOR_SCRIPT.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported & FORBIDDEN_COMPARATOR_IMPORTS, set())

        # Capture script must not reference gflow or external font downloads.
        capture_src = CAPTURE_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("gflow", capture_src.casefold())
        self.assertNotIn("fonts.googleapis", capture_src.casefold())

        # No media or font binaries added under tests/workbench/M1-Q scope.
        for path in WORKBENCH_TESTS_DIR.iterdir():
            if path.is_file() and "m1q" in path.name.casefold():
                self.assertNotIn(path.suffix.lower(), FORBIDDEN_MEDIA_AND_FONT_SUFFIXES)

        caches = [p for p in WORKBENCH_TESTS_DIR.rglob("__pycache__") if p.is_dir()]
        self.assertEqual(caches, [], f"Unexpected __pycache__ directories left behind: {caches}")


if __name__ == "__main__":
    unittest.main()
