"""Two-way proof for check_visual_plan_output.py (audit 5d rows R30 R32 R33 R34).

base_plan() is a passing Rational-Driven plan. Each failing case breaks one field and asserts that
only the intended row fails; each passing case shows the nearest legal variant is accepted.

Run: python -B -m unittest -v tests/rule_checks/test_check_visual_plan_output.py   (from the repo root)
"""
import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_visual_plan_output.py"
_spec = importlib.util.spec_from_file_location("check_visual_plan_output", SCRIPT)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)


def base_plan() -> dict:
    frames = [
        {"id": "KV1", "doubt": "性能够不够", "focal_point": "48小时保温", "metrics": ["48小时保温"],
         "copy_lines": ["48小时", "保温"], "asset_source": "photo"},
        {"id": "KV2", "doubt": "为什么能保温", "focal_point": "真空结构剖面", "copy_lines": ["双层真空"],
         "asset_source": "cg"},
        {"id": "KV3", "doubt": "和行业比怎样", "focal_point": "行业基准表", "copy_lines": ["对比基准"],
         "asset_source": "photo"},
        {"id": "KV4", "doubt": "能不能适配", "focal_point": "杯座尺寸", "copy_lines": ["适配杯座"],
         "asset_source": "photo"},
        {"id": "KV5", "doubt": "怎么买划算", "focal_point": "套装价格", "copy_lines": ["两年质保"],
         "asset_source": "photo"},
    ]
    modules = [{"id": m, "copy_lines": ["一行文案"], "asset_source": "photo"}
               for m in ("M1", "M2", "M4", "M8", "M9", "M10", "M11")]
    review = {d: {"score": 100, "deductions": []} for d in MOD.REVIEW_DIMENSIONS}
    review["benefit_translation"] = {"score": 84, "deductions": [
        {"location": "KV2 图内文案第 1 行", "reason": "参数未翻译"}]}
    return {
        "driver": {"primary": "rational", "rationale": "买家先确认参数"},
        "style_lock": {"palette": ["#0B2545", "#FFFFFF", "#F4A259"], "product_ratio": 70,
                       "lighting": "soft key from left", "type_system": "粗黑标题 + 等宽数字",
                       "no_drift": ["random backgrounds"]},
        "main_images": frames,
        "detail_modules": modules,
        "self_review": review,
        "citations": [
            {"conclusion_type": "law", "url": "https://www.samr.gov.cn/zw/zfxxgk/", "source_domain":
             "www.samr.gov.cn", "recency_note": "checked 2026-12-11", "status": "verified"},
            {"conclusion_type": "platform", "url": "https://rule.taobao.com/detail-1.htm",
             "source_domain": "rule.taobao.com", "recency_note": "checked 2026-12-11", "status": "verified"},
        ],
    }


def run(plan: dict) -> list[tuple[str, str]]:
    out = []
    MOD.r30(plan, lambda row, msg: out.append((row, msg)))
    MOD.r32(plan, lambda row, msg: out.append((row, msg)))
    MOD.r33(plan, lambda row, msg: out.append((row, msg)))
    MOD.r34(plan, lambda row, msg: out.append((row, msg)))
    return out


class Base(unittest.TestCase):
    def assertOnly(self, plan: dict, row: str, needle: str = "") -> None:
        failures = run(plan)
        self.assertTrue(failures, "expected a failure")
        self.assertEqual({r for r, _ in failures}, {row}, failures)
        if needle:
            self.assertTrue(any(needle in m for _, m in failures), failures)

    def assertPass(self, plan: dict) -> None:
        self.assertEqual(run(plan), [])


class TestBase(Base):
    def test_base_plan_passes(self):
        self.assertPass(base_plan())


class TestR30(Base):
    def test_unknown_driver_fails(self):
        p = base_plan(); p["driver"]["primary"] = "luxury"
        self.assertOnly(p, "R30", "driver.primary")

    def test_four_colours_fail(self):
        p = base_plan(); p["style_lock"]["palette"].append("#000000")
        self.assertOnly(p, "R30", "4 colours")

    def test_missing_style_lock_item_fails(self):
        p = base_plan(); del p["style_lock"]["lighting"]
        self.assertOnly(p, "R30", "lighting")

    def test_ratio_below_60_fails_for_rational(self):
        p = base_plan(); p["style_lock"]["product_ratio"] = 55
        self.assertOnly(p, "R30", "product_ratio")

    def test_ratio_50_passes_for_aesthetic(self):
        p = base_plan()
        p["driver"]["primary"] = "aesthetic"
        p["style_lock"]["product_ratio"] = 50
        p["detail_modules"] = [{"id": m, "copy_lines": [], "asset_source": "photo"}
                               for m in ("M1", "M2", "M3", "M5", "M10", "M11")]
        self.assertPass(p)

    def test_duplicate_doubt_fails(self):
        p = base_plan(); p["main_images"][3]["doubt"] = " 性能够不够 "
        self.assertOnly(p, "R30", "KV4 and KV1 share the same doubt")

    def test_duplicate_focal_point_fails(self):
        p = base_plan(); p["main_images"][3]["focal_point"] = "48小时保温"
        self.assertOnly(p, "R30", "focal_point")

    def test_four_frames_fail(self):
        p = base_plan(); p["main_images"].pop()
        self.assertOnly(p, "R30", "KV1-KV5")

    def test_rational_kv1_two_metrics_fail(self):
        p = base_plan(); p["main_images"][0]["metrics"].append("1L容量")
        self.assertOnly(p, "R30", "exactly one metric")

    def test_ten_modules_fail(self):
        p = base_plan()
        p["detail_modules"] += [{"id": m, "copy_lines": [], "asset_source": "photo"} for m in ("M3", "M5", "M6")]
        self.assertOnly(p, "R30", "10 modules")

    def test_missing_required_module_fails(self):
        p = base_plan()
        p["detail_modules"] = [m for m in p["detail_modules"] if m["id"] != "M9"] + [
            {"id": "M6", "copy_lines": [], "asset_source": "photo"}]
        self.assertOnly(p, "R30", "M9")

    # Role 2 r1 item 1: module ids are validated, never a TypeError
    def test_duplicate_module_fails_for_emotion(self):
        p = base_plan()
        p["driver"]["primary"] = "emotion"
        p["detail_modules"] = [{"id": m, "copy_lines": [], "asset_source": "photo"}
                               for m in ("M1", "M2", "M3", "M5", "M11", "M11")]
        self.assertOnly(p, "R30", "M11 is a duplicate")

    def test_emotion_without_duplicate_passes(self):
        p = base_plan()
        p["driver"]["primary"] = "emotion"
        p["detail_modules"] = [{"id": m, "copy_lines": [], "asset_source": "photo"}
                               for m in ("M1", "M2", "M3", "M5", "M11", "M4")]
        self.assertPass(p)

    def test_unknown_module_fails(self):
        p = base_plan(); p["detail_modules"][4]["id"] = "M99"
        self.assertOnly(p, "R30", "'M99' is not one of M1-M11")

    def test_blank_module_id_fails(self):
        p = base_plan(); p["detail_modules"][4]["id"] = "  "
        self.assertOnly(p, "R30", "non-empty string")

    def test_list_module_id_fails_without_traceback(self):
        p = base_plan(); p["detail_modules"][0]["id"] = ["M1"]
        self.assertOnly(p, "R30", "non-empty string")

    def test_list_driver_fails_without_traceback(self):
        p = base_plan(); p["driver"]["primary"] = ["rational"]
        self.assertOnly(p, "R30", "driver.primary")


class TestR32(Base):
    def test_six_main_lines_fail(self):
        p = base_plan(); p["main_images"][1]["copy_lines"] = ["一"] * 6
        self.assertOnly(p, "R32", "6 copy lines")

    def test_five_main_lines_pass(self):
        p = base_plan(); p["main_images"][1]["copy_lines"] = ["一"] * 5
        self.assertPass(p)

    def test_seven_char_line_fails(self):
        p = base_plan(); p["main_images"][1]["copy_lines"] = ["双层真空锁温层"]
        self.assertOnly(p, "R32", "7 characters")

    def test_six_char_line_with_spaces_passes(self):
        p = base_plan(); p["main_images"][1]["copy_lines"] = ["双层 真空 锁温"]
        self.assertPass(p)

    def test_seven_detail_lines_fail(self):
        p = base_plan(); p["detail_modules"][0]["copy_lines"] = ["一行"] * 7
        self.assertOnly(p, "R32", "M1 has 7 copy lines")

    def test_score_below_80_fails(self):
        p = base_plan(); p["self_review"]["compliance"] = {"score": 79, "deductions": [{"location": "KV1"}]}
        self.assertOnly(p, "R32", "79 < 80")

    def test_missing_dimension_fails(self):
        p = base_plan(); del p["self_review"]["narrative_coherence"]
        self.assertOnly(p, "R32", "narrative_coherence")

    def test_deduction_without_location_fails(self):
        p = base_plan(); p["self_review"]["benefit_translation"]["deductions"][0]["location"] = ""
        self.assertOnly(p, "R32", "no location")

    def test_score_below_100_without_deduction_fails(self):
        p = base_plan(); p["self_review"]["focal_point"]["score"] = 90
        self.assertOnly(p, "R32", "no located deduction")

    def test_string_score_fails_without_traceback(self):
        p = base_plan(); p["self_review"]["focal_point"]["score"] = "90"
        self.assertOnly(p, "R32", "integer")


class TestR33(Base):
    def test_ai_craft_claim_fails(self):
        p = base_plan(); p["main_images"][3].update(asset_source="ai", copy_lines=["精细分色"])
        self.assertOnly(p, "R33", "精细分色")

    def test_cg_english_claim_in_module_fails(self):
        p = base_plan(); p["detail_modules"][1].update(asset_source="cg", copy_lines=["Premium finish"])
        self.assertOnly(p, "R33", "premium finish")

    def test_ai_craft_claim_with_physical_sample_passes(self):
        p = base_plan(); p["main_images"][3].update(asset_source="ai", copy_lines=["精细分色"], physical_sample=True)
        self.assertPass(p)

    def test_ai_craft_claim_with_concept_label_passes(self):
        p = base_plan()
        p["main_images"][3].update(asset_source="ai", copy_lines=["精细分色"], on_image_label="概念图，以实物为准")
        self.assertPass(p)

    def test_photo_craft_claim_passes(self):
        p = base_plan(); p["main_images"][3]["copy_lines"] = ["精细分色"]
        self.assertPass(p)

    def test_missing_asset_source_fails(self):
        p = base_plan(); del p["main_images"][4]["asset_source"]
        self.assertOnly(p, "R33", "asset_source")

    # Role 2 r1 item 5: whitespace inside a line does not hide a claim; lines are never joined
    def test_spaced_chinese_claim_fails(self):
        p = base_plan(); p["main_images"][3].update(asset_source="ai", copy_lines=["精细 分色"])
        self.assertOnly(p, "R33", "精细分色")

    def test_double_spaced_english_claim_fails(self):
        p = base_plan(); p["detail_modules"][1].update(asset_source="cg", copy_lines=["fine  color separation"])
        self.assertOnly(p, "R33", "fine color separation")

    def test_claim_split_across_lines_passes(self):
        p = base_plan(); p["main_images"][3].update(asset_source="ai", copy_lines=["精致细节", "丰富质感"])
        self.assertPass(p)

    def test_spaced_concept_label_passes(self):
        p = base_plan()
        p["main_images"][3].update(asset_source="ai", copy_lines=["精细分色"], on_image_label="概念图， 以实物为准")
        self.assertPass(p)


class TestR34(Base):
    def cite(self, **kw):
        p = base_plan(); p["citations"][1].update(kw)
        return p

    def test_blog_verified_fails(self):
        p = self.cite(url="https://www.canva.com/learn/taobao/", source_domain="www.canva.com")
        self.assertOnly(p, "R34", "rejected source")

    def test_blog_downgraded_still_fails(self):
        p = self.cite(url="https://www.chuangkit.com/a", source_domain="www.chuangkit.com",
                      status="unverified_reference", note="以你的商家后台最新规则为准")
        self.assertOnly(p, "R34", "rejected source")

    def test_unlisted_host_verified_fails(self):
        p = self.cite(url="https://sellerblog.example.com/rules", source_domain="sellerblog.example.com")
        self.assertOnly(p, "R34", "not on the platform allowlist")

    def test_unlisted_host_downgraded_passes(self):
        p = self.cite(url="https://sellerblog.example.com/rules", source_domain="sellerblog.example.com",
                      status="unverified_reference", note="未验证参考，以你的商家后台最新规则为准")
        self.assertPass(p)

    def test_downgrade_without_note_fails(self):
        p = self.cite(url="https://sellerblog.example.com/rules", source_domain="sellerblog.example.com",
                      status="unverified_reference")
        self.assertOnly(p, "R34", "seller-backend note")

    def test_lookalike_gov_host_fails(self):
        p = base_plan()
        p["citations"][0].update(url="https://samr.gov.cn.example.com/x", source_domain="samr.gov.cn.example.com")
        self.assertOnly(p, "R34", "law allowlist")

    def test_domain_mismatch_fails(self):
        p = self.cite(source_domain="taobao.com")
        self.assertOnly(p, "R34", "source_domain")

    def test_missing_recency_fails(self):
        p = self.cite(recency_note="")
        self.assertOnly(p, "R34", "recency")

    def test_platform_host_not_valid_for_law(self):
        p = self.cite(conclusion_type="law")
        self.assertOnly(p, "R34", "law allowlist")

    # Role 2 r1 item 2: a malformed URL is a FAIL, not a traceback
    def test_bad_ipv6_url_fails_without_traceback(self):
        p = self.cite(url="https://[bad", source_domain="[bad")
        self.assertOnly(p, "R34", "not an http(s) URL")

    # Role 2 r1 item 3: an invalid conclusion_type has no allowlist and no TypeError
    def test_list_conclusion_type_fails_without_traceback(self):
        for bad in (["law"], {}):
            with self.subTest(bad=bad):
                failures = run(self.cite(conclusion_type=bad))
                self.assertEqual({r for r, _ in failures}, {"R34"}, failures)
                self.assertTrue(any("conclusion_type" in m for _, m in failures), failures)
                self.assertFalse(any("allowlist" in m for _, m in failures), failures)

    # Role 2 r1 item 4: trailing-dot hosts and note casing
    def test_trailing_dot_blocklisted_host_fails(self):
        for host in ("www.canva.com.", "www.chuangkit.com."):
            with self.subTest(host=host):
                p = self.cite(url=f"https://{host}/learn", source_domain=host.rstrip("."))
                self.assertOnly(p, "R34", "rejected source")

    def test_trailing_dot_only_host_fails(self):
        p = self.cite(url="https://./x", source_domain=".")
        self.assertOnly(p, "R34", "not an http(s) URL")

    def test_sentence_case_english_note_passes(self):
        p = self.cite(url="https://sellerblog.example.com/rules", source_domain="sellerblog.example.com",
                      status="unverified_reference",
                      note="Unverified. Defer to the latest rules in your seller backend.")
        self.assertPass(p)


class TestCli(unittest.TestCase):
    def run_cli(self, plan) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "case.visual-plan.json"
            path.write_text(plan if isinstance(plan, str) else json.dumps(plan, ensure_ascii=False),
                            encoding="utf-8")
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", tmp],
                                  capture_output=True, text=True, encoding="utf-8", env=env)

    def test_cli_pass(self):
        r = self.run_cli(base_plan())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("plans_checked=1 failures=0", r.stdout)

    def test_cli_fail(self):
        p = base_plan(); p["style_lock"]["palette"] = "blue"
        r = self.run_cli(p)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL R30", r.stdout)

    def test_cli_unreadable(self):
        r = self.run_cli("{not json")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
