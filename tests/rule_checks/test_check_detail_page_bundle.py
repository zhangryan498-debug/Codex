"""Two-way proof for check_detail_page_bundle.py (audit 5d rows R23 R24 R25 R27 R28).

The passing bundle is generated from the live D13 templates (every enum gets a legal value), then
filled with a six-page plan. Each failing case breaks only one row's field and asserts that only
that row fails.

Run: python -B -m unittest -v tests/rule_checks/test_check_detail_page_bundle.py   (from the repo root)
"""
import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_detail_page_bundle.py"
_spec = importlib.util.spec_from_file_location("check_detail_page_bundle", SCRIPT)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)
TEMPLATES = MOD.load_templates(MOD.DEFAULT_SKILL)
PAGES = 6


def fill(template):
    if isinstance(template, dict):
        return {k: fill(v) for k, v in template.items()}
    if isinstance(template, list):
        return [fill(template[0])] if template and isinstance(template[0], dict) else list(template)
    if isinstance(template, str):
        options = MOD.enum_of(template)
        return options[0] if options else "示例内容"
    return template


def base_bundle() -> dict:
    s = {sid: fill(t) for sid, t in TEMPLATES.items()}
    s["page_strategy"]["page_strategy"]["page_count"] = PAGES
    s["page_strategy"]["pages"] = [
        dict(fill(TEMPLATES["page_strategy"]["pages"][0]), page_number=n, buyer_question="这是什么？",
             objection_to_resolve="怕买错", decision_stage=MOD.DECISION_STAGES[n - 1],
             evidence_role="visible_product_proof") for n in range(1, PAGES + 1)]
    s["copywriting"]["pages"] = [
        dict(fill(TEMPLATES["copywriting"]["pages"][0]), page_number=n, main_title="一只好用的保温杯子",
             sub_title="早晚通勤都能带着走", selling_points=["316 钢", "轻量", "易清洗"])
        for n in range(1, PAGES + 1)]
    pack = s["image_prompt_pack"]["image_prompt_pack"]
    pack["pages"] = [dict(fill(TEMPLATES["image_prompt_pack"]["image_prompt_pack"]["pages"][0]), page_number=n)
                     for n in range(1, PAGES + 1)]
    s["layout_spec"]["layout_spec"]["canvas"]["safe_margin"] = {"top": "6%", "bottom": "6%", "left": "6%", "right": "6%"}
    layout_page = s["layout_spec"]["layout_spec"]["pages"][0]
    layout_page["text_blocks"][0]["position"] = {"x": "6%", "y": "8%", "width": "88%", "height": "12.5%"}
    s["layout_spec"]["layout_spec"]["pages"] = [dict(copy.deepcopy(layout_page), page_number=n)
                                                for n in range(1, PAGES + 1)]
    first = s["buyer_decision_map"]["buyer_decision_map"]["first_three_page_requirement"]
    for key in first:
        first[key] = True
    s["claim_evidence_map"]["claim_evidence_map"]["claims"] = [
        dict(fill(TEMPLATES["claim_evidence_map"]["claim_evidence_map"]["claims"][0]), claim="316 不锈钢内胆",
             claim_type="feature", source="user_provided", claim_strength="strong", evidence_available=True),
        dict(fill(TEMPLATES["claim_evidence_map"]["claim_evidence_map"]["claims"][0]), claim="适合通勤",
             claim_type="experience", source="derived_from_category", claim_strength="soft"),
    ]
    s["qc"]["overall_qc"].update(score=92, recommended_action="approve")
    return {"report_sections": list(MOD.REPORT_SECTIONS), "sections": s}


class DetailPageBundleTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_check(self, bundle: dict, *extra: str) -> subprocess.CompletedProcess:
        (self.dir / "cup.detail-page-bundle.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.dir), *extra],
                              capture_output=True, text=True, encoding="utf-8")

    def assert_pass(self, bundle: dict):
        result = self.run_check(bundle)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SUMMARY bundles_checked=1 failures=0", result.stdout)

    def assert_only_row(self, row: str, bundle: dict, needle: str = ""):
        result = self.run_check(bundle)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        rows = {line.split()[1] for line in result.stdout.splitlines() if line.startswith("FAIL ")}
        self.assertEqual(rows, {row}, result.stdout)
        self.assertIn(needle, result.stdout)

    # baseline
    def test_complete_bundle_passes(self):
        self.assert_pass(base_bundle())

    def test_no_bundle_passes(self):
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.dir)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0)
        self.assertIn("bundles_checked=0", result.stdout)

    def test_unreadable_bundle_exits_2(self):
        (self.dir / "bad.detail-page-bundle.json").write_text("{", encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.dir)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2, result.stdout)

    def test_missing_rule_source_exits_2(self):
        result = self.run_check(base_bundle(), "--skill-dir", str(self.dir / "nowhere"))
        self.assertEqual(result.returncode, 2, result.stdout)

    # R23
    def test_r23_strong_claim_without_evidence_fails(self):
        b = base_bundle()
        b["sections"]["claim_evidence_map"]["claim_evidence_map"]["claims"][0]["evidence_available"] = False
        self.assert_only_row("R23", b, "strong claim without evidence_available")

    def test_r23_category_claim_above_soft_fails(self):
        b = base_bundle()
        b["sections"]["claim_evidence_map"]["claim_evidence_map"]["claims"][1]["claim_strength"] = "moderate"
        self.assert_only_row("R23", b, "must be soft")

    def test_r23_proof_without_user_source_fails(self):
        b = base_bundle()
        claim = b["sections"]["claim_evidence_map"]["claim_evidence_map"]["claims"][0]
        claim.update(claim_type="proof", source="visible_product_proof")
        self.assert_only_row("R23", b, "explicit user evidence")

    def test_r23_empty_claims_fails(self):
        b = base_bundle()
        b["sections"]["claim_evidence_map"]["claim_evidence_map"]["claims"] = []
        self.assert_only_row("R23", b, "claims is empty")

    # R24
    def test_r24_page_count_above_ten_fails(self):
        b = base_bundle()
        b["sections"]["page_strategy"]["page_strategy"]["page_count"] = 11
        self.assert_only_row("R24", b, "outside 6-10")

    def test_r24_missing_buyer_question_fails(self):
        b = base_bundle()
        b["sections"]["page_strategy"]["pages"][2]["buyer_question"] = " "
        self.assert_only_row("R24", b, "buyer_question blank")

    def test_r24_first_three_false_fails(self):
        b = base_bundle()
        b["sections"]["buyer_decision_map"]["buyer_decision_map"]["first_three_page_requirement"][
            "core_purchase_reason_answered"] = False
        self.assert_only_row("R24", b, "core_purchase_reason_answered")

    def test_r24_short_title_fails(self):
        b = base_bundle()
        b["sections"]["copywriting"]["pages"][0]["main_title"] = "保温杯"
        self.assert_only_row("R24", b, "main_title length 3")

    def test_r24_pixel_position_fails(self):
        b = base_bundle()
        b["sections"]["layout_spec"]["layout_spec"]["pages"][0]["text_blocks"][0]["position"]["x"] = "40px"
        self.assert_only_row("R24", b, "not a percentage")

    def test_r24_prompt_pages_not_one_to_one_fails(self):
        b = base_bundle()
        b["sections"]["image_prompt_pack"]["image_prompt_pack"]["pages"].pop()
        self.assert_only_row("R24", b, "image prompt pages are not 1:1")

    def test_r24_report_sections_out_of_order_fails(self):
        b = base_bundle()
        b["report_sections"].reverse()
        self.assert_only_row("R24", b, "12 D07 titles")

    # R25
    def test_r25_missing_section_key_fails(self):
        b = base_bundle()
        del b["sections"]["visual_system"]["visual_system"]["brand_mood"]
        self.assert_only_row("R25", b, "visual_system.visual_system.brand_mood missing")

    def test_r25_bad_enum_fails(self):
        b = base_bundle()
        b["sections"]["platform_adapter"]["platform_adapter"]["platform"] = "weibo"
        self.assert_only_row("R25", b, "not in taobao")

    def test_r25_wrong_type_fails(self):
        b = base_bundle()
        b["sections"]["product_brief"]["platform_requirements"]["mobile_first"] = "yes"
        self.assert_only_row("R25", b, "must be true or false")

    def test_r25_banned_word_dropped_fails(self):
        b = base_bundle()
        b["sections"]["compliance_profile"]["absolute_words_to_avoid"].remove("根治")
        self.assert_only_row("R25", b, "根治")

    # R27
    def test_r27_blank_negative_prompt_fails(self):
        b = base_bundle()
        b["sections"]["image_prompt_pack"]["image_prompt_pack"]["pages"][3]["negative_prompt_en"] = ""
        self.assert_only_row("R27", b, "negative_prompt_en blank")

    def test_r27_blank_reserved_text_area_fails(self):
        b = base_bundle()
        b["sections"]["image_prompt_pack"]["image_prompt_pack"]["pages"][0]["reserved_text_area"] = "  "
        self.assert_only_row("R27", b, "reserved_text_area blank")

    def test_r27_d15_with_eleven_templates_fails(self):
        skill = self.dir / "skill"
        shutil.copytree(MOD.DEFAULT_SKILL, skill)
        d15 = skill / "references" / "prompt-pack.md"
        d15.write_text(d15.read_text(encoding="utf-8").replace("## 12.", "### 12.", 1), encoding="utf-8")
        result = self.run_check(base_bundle(), "--skill-dir", str(skill))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL R27", result.stdout)

    # R28
    def test_r28_action_outside_band_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["overall_qc"]["score"] = 85
        self.assert_only_row("R28", b, "requires minor_fix")

    def test_r28_score_over_100_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["page_qc"][0]["score"] = 120
        self.assert_only_row("R28", b, "not in 0-100")

    def test_r28_critical_issue_with_approve_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["page_qc"][0]["issues"][0]["severity"] = "critical"
        self.assert_only_row("R28", b, "critical issue present")

    def test_r28_retry_without_reason_fails(self):
        b = base_bundle()
        page = b["sections"]["qc"]["page_qc"][0]
        page.update(retry_needed=True, retry_reason="")
        self.assert_only_row("R28", b, "retry_needed without retry_reason")

    def test_r28_conversion_score_out_of_range_fails(self):
        b = base_bundle()
        b["sections"]["conversion_qc"]["conversion_qc"]["cta_clarity"]["score"] = -1
        self.assert_only_row("R28", b, "cta_clarity.score")

    # Role 2 r1 remediation (review acff0056 on 564c51e)
    def skill_with_d15(self, edit) -> Path:
        skill = self.dir / "skill"
        shutil.copytree(MOD.DEFAULT_SKILL, skill)
        d15 = skill / "references" / "prompt-pack.md"
        d15.write_text(edit(d15.read_text(encoding="utf-8")), encoding="utf-8")
        return skill

    def run_root(self, root: Path, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root), *extra],
                              capture_output=True, text=True, encoding="utf-8")

    def test_rem1a_broken_d15_fails_with_zero_bundles(self):
        skill = self.skill_with_d15(lambda t: t.replace("## 12.", "### 12.", 1))
        empty = self.dir / "empty"
        empty.mkdir()
        result = self.run_root(empty, "--skill-dir", str(skill))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL R27 references/prompt-pack.md", result.stdout)
        self.assertIn("bundles_checked=0", result.stdout)

    def test_rem1b_duplicate_heading_with_bad_placeholder_fails(self):
        skill = self.skill_with_d15(lambda t: t.replace("## 1.", "## 1. 复制\n{{Bad Var}}\n\n## 1.", 1))
        result = self.run_check(base_bundle(), "--skill-dir", str(skill))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("in order", result.stdout)
        self.assertIn("'Bad Var'", result.stdout)

    def test_rem1c_non_snake_case_placeholders_fail(self):
        for bad in ("{{Brief}}", "{{brief\n}}"):
            with self.subTest(bad=bad):
                skill = self.skill_with_d15(lambda t: t.replace("{{brief}}", bad, 1))
                result = self.run_check(base_bundle(), "--skill-dir", str(skill))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("is not snake_case", result.stdout)
                shutil.rmtree(skill)

    def test_rem1d_broken_d15_reported_once_for_two_bundles(self):
        skill = self.skill_with_d15(lambda t: t.replace("## 12.", "### 12.", 1))
        (self.dir / "b.detail-page-bundle.json").write_text(json.dumps(base_bundle(), ensure_ascii=False),
                                                           encoding="utf-8")
        result = self.run_check(base_bundle(), "--skill-dir", str(skill))
        self.assertIn("bundles_checked=2", result.stdout)
        self.assertEqual(result.stdout.count("FAIL R27"), 1, result.stdout)

    def test_rem2a_low_score_retry_all_with_pass_true_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["overall_qc"].update(score=65, recommended_action="retry_all", **{"pass": True})
        self.assert_only_row("R28", b, "overall_qc.pass is true")

    def test_rem2b_conversion_critical_with_approve_fails(self):
        b = base_bundle()
        b["sections"]["conversion_qc"]["conversion_qc"]["page_level_conversion_issues"][0]["severity"] = "critical"
        self.assert_only_row("R28", b, "critical issue present")

    def test_rem2c_critical_high_score_retry_some_pages_passes(self):
        b = base_bundle()
        b["sections"]["qc"]["page_qc"][0]["issues"][0]["severity"] = "critical"
        b["sections"]["qc"]["overall_qc"].update(score=92, recommended_action="retry_some_pages", **{"pass": False})
        self.assert_pass(b)

    def test_rem2d_critical_high_score_minor_fix_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["page_qc"][0]["issues"][0]["severity"] = "critical"
        b["sections"]["qc"]["overall_qc"].update(score=92, recommended_action="minor_fix", **{"pass": False})
        self.assert_only_row("R28", b, "requires retry_some_pages|retry_all")

    def test_rem2e_empty_page_qc_fails(self):
        b = base_bundle()
        b["sections"]["qc"]["page_qc"] = []
        self.assert_only_row("R28", b, "page_qc is empty")

    def test_rem3_layout_and_numbering_bypasses_fail(self):
        def layout(b):
            return b["sections"]["layout_spec"]["layout_spec"]

        cases = {
            "empty layout pages": lambda b: layout(b).update(pages=[]),
            "partial layout pages": lambda b: layout(b)["pages"].pop(),
            "newline percent": lambda b: layout(b)["canvas"]["safe_margin"].update(top="6%\n"),
            "over 100 percent": lambda b: layout(b)["pages"][0]["text_blocks"][0]["position"].update(width="150%"),
            "float page number": lambda b: b["sections"]["copywriting"]["pages"][0].update(page_number=1.0),
            "page count 5": lambda b: b["sections"]["page_strategy"]["page_strategy"].update(page_count=5),
        }
        for name, breaker in cases.items():
            with self.subTest(case=name):
                b = base_bundle()
                breaker(b)
                self.assert_only_row("R24", b)

    def test_rem4_unsupported_with_evidence_fails(self):
        b = base_bundle()
        b["sections"]["claim_evidence_map"]["claim_evidence_map"]["claims"][1].update(
            source="unsupported", evidence_available=True)
        self.assert_only_row("R23", b, "unsupported claim cannot have evidence_available true")

    def test_r28_low_score_retry_all_passes(self):
        b = base_bundle()
        b["sections"]["qc"]["overall_qc"].update(score=65, recommended_action="retry_all", **{"pass": False})
        self.assert_pass(b)


if __name__ == "__main__":
    unittest.main()
