"""Two-way proof for check_copy_compliance_lint.py (audit 5d rows R38 R40).

Each passing delivery is clean; each failing case breaks one thing and asserts the expected
row fails (and, where it matters, that the other row still passes).

Run: python -B -m unittest -v tests/rule_checks/test_check_copy_compliance_lint.py   (from the repo root)
"""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_copy_compliance_lint.py"
SKILLS = ROOT / ".agents" / "skills"
_spec = importlib.util.spec_from_file_location("check_copy_compliance_lint", SCRIPT)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)
RULES = MOD.build_rules(MOD.Sources(SKILLS))

FOOD = {
    "category": "ordinary_food", "risk_level": "high",
    "compliance_note": "本方案采用生活方式与日常使用表达，已规避治疗与绝对化承诺。",
    "copy": ["云南小粒咖啡 冷萃工艺", "冲泡即饮 口感顺滑", "最佳赏味期 30 天"],
    "exemptions": [{"phrase": "最佳赏味期", "basis": "usage_tip", "evidence": "包装标注保质期"}],
    "claims": [], "disclaimers": ["本品为普通食品，非保健食品，非药品。", "不具有保健功能或治疗作用。"],
}
CUP = {
    "category": "general", "risk_level": "low",
    "copy": ["316 不锈钢 500ml", "24 小时保温"],
    "claims": [{"text": "24 小时保温", "kind": "data", "strength": "strong",
                "evidence_source": "user_provided", "test_org": "某检测中心", "report_no": "R-001",
                "test_conditions": "初始 95℃，环境 20℃，500ml"}],
}
BOX = {
    "category": "blind_box", "risk_level": "high", "compliance_note": "盲盒信息已按规范公示。",
    "copy": ["星眠系列 12 款常规 + 1 款隐藏", "隐藏款概率 1/144，概率固定"],
    "image_prompts": ["半开的盲盒，探出的小角色，暖光桌面"],
    "claims": [],
    "blind_box": {
        "disclosures": {"name": "星眠系列", "type": "PVC 摆件", "style": "12 款见系列图",
                        "draw_rule": "随机抽取，不可换", "distribution": "一端 12 盒，每款 1 盒",
                        "limited_quantity": "隐藏款限量 500 只", "probability": "隐藏款 1/144",
                        "value_range": "59-69 元"},
        "hidden_probability": "1/144",
        "kv5": {"price": "59 元", "probability": "隐藏款 1/144", "distribution": "一端 12 盒",
                "limited_quantity": "隐藏款 500 只"},
        "detail_modules": ["M1", "M7", "M8"], "min_age": 15, "age_label": "15+ 收藏摆件",
        "guardian_notice": "8 周岁及以上未成年人购买须取得监护人同意",
        "ip_names": ["某授权角色"],
    },
}


def run(doc):
    fails = []
    MOD.check_r38(doc, RULES, fails)
    MOD.check_r40(doc, RULES, fails)
    return fails


def rows(fails):
    return {f.split()[1] for f in fails}


def mutate(base, fn):
    d = copy.deepcopy(base)
    fn(d)
    return d


class R38(unittest.TestCase):
    def test_clean_deliveries_pass(self):
        for doc in (FOOD, CUP, BOX):
            self.assertEqual(run(doc), [], doc["category"])

    def test_absolute_word_fails(self):
        self.assertEqual(rows(run(mutate(CUP, lambda d: d["copy"].append("行业第一品牌")))), {"R38"})

    def test_exemption_needs_listed_basis(self):
        f = run(mutate(FOOD, lambda d: d["exemptions"][0].update(basis="marketing")))
        self.assertTrue(any("absolute word" in x for x in f))

    def test_medical_term_fails_every_category(self):
        self.assertEqual(rows(run(mutate(CUP, lambda d: d["copy"].append("改善失眠")))), {"R38"})

    def test_food_function_word_fails(self):
        self.assertTrue(run(mutate(FOOD, lambda d: d["copy"].append("每天一杯增强免疫"))))

    def test_food_disclaimer_required(self):
        f = run(mutate(FOOD, lambda d: d["disclaimers"].pop()))
        self.assertTrue(any("disclaimer line missing" in x for x in f))

    def test_health_food_approved_function_only(self):
        doc = {"category": "health_food", "risk_level": "high", "compliance_note": "x",
               "copy": ["有助于改善睡眠"], "approved_functions": ["改善睡眠"],
               "disclaimers": RULES["disclaimers"]["health_food"]}
        self.assertEqual(run(doc), [])
        self.assertTrue(run(mutate(doc, lambda d: d.update(approved_functions=[]))))
        self.assertTrue(run(mutate(doc, lambda d: d["copy"].append("糖友可吃"))))

    def test_cosmetics_whitening_needs_certificate(self):
        doc = {"category": "cosmetics", "risk_level": "medium", "compliance_note": "x",
               "copy": ["提亮肤色 美白"]}
        self.assertTrue(run(doc))
        self.assertEqual(run(mutate(doc, lambda d: d.update(qualified_terms={"美白": "国妆特字 G000"}))), [])

    def test_fitness_terms_and_disclaimer(self):
        doc = {"category": "fitness_equipment", "risk_level": "medium", "compliance_note": "x",
               "copy": ["体态管理训练带"], "disclaimers": RULES["disclaimers"]["fitness_equipment"]}
        self.assertEqual(run(doc), [])
        self.assertTrue(run(mutate(doc, lambda d: d["copy"].append("矫正骨盆前倾"))))

    def test_electronics_waterproof_needs_ip_rating(self):
        doc = {"category": "electronics", "risk_level": "low", "copy": ["IPX7 防水"]}
        self.assertEqual(run(doc), [])
        self.assertTrue(run(mutate(doc, lambda d: d.update(copy=["防水耳机"]))))

    def test_data_claim_needs_citation_metadata(self):
        f = run(mutate(CUP, lambda d: d["claims"][0].pop("report_no")))
        self.assertTrue(any("lacks report_no" in x for x in f))
        f = run(mutate(CUP, lambda d: d.update(claims=[])))
        self.assertTrue(any("has no cited claim" in x for x in f))

    def test_strong_claim_needs_user_evidence(self):
        f = run(mutate(CUP, lambda d: d["claims"][0].update(evidence_source="derived_from_category")))
        self.assertTrue(any("evidence_source" in x for x in f))

    def test_compliance_note_for_medium_high_risk(self):
        f = run(mutate(FOOD, lambda d: d.pop("compliance_note")))
        self.assertTrue(any("compliance_note" in x for x in f))

    def test_wrong_types_fail_without_traceback(self):
        f = run({"category": 3, "risk_level": None, "copy": "text", "claims": "x", "exemptions": 1})
        self.assertEqual(rows(f), {"R38"})


class R40(unittest.TestCase):
    def test_each_disclosure_item_required(self):
        for key, _, _ in MOD.BLIND_ITEMS:
            f = run(mutate(BOX, lambda d: d["blind_box"]["disclosures"].pop(key)))
            self.assertEqual(rows(f), {"R40"}, key)

    def test_probability_needs_a_figure(self):
        f = run(mutate(BOX, lambda d: d["blind_box"].update(hidden_probability="稀有")))
        self.assertEqual(rows(f), {"R40"})

    def test_kv5_disclosure(self):
        f = run(mutate(BOX, lambda d: d["blind_box"]["kv5"].pop("limited_quantity")))
        self.assertEqual(rows(f), {"R40"})

    def test_modules_m7_m8(self):
        self.assertEqual(rows(run(mutate(BOX, lambda d: d["blind_box"].update(detail_modules=["M7"])))), {"R40"})

    def test_minor_age_and_guardian_notice(self):
        self.assertTrue(run(mutate(BOX, lambda d: d["blind_box"].update(min_age=6))))
        self.assertTrue(run(mutate(BOX, lambda d: d["blind_box"].update(guardian_notice="请理性消费"))))

    def test_hype_and_minor_terms(self):
        for term in ("隐藏款必中", "收藏升值", "学生党必入"):
            self.assertIn("R40", rows(run(mutate(BOX, lambda d: d["copy"].append(term)))), term)

    def test_box_guarantee_needs_mechanism(self):
        doc = mutate(BOX, lambda d: d["copy"].append("一箱必出隐藏款"))
        self.assertIn("R40", rows(run(doc)))
        doc["blind_box"]["box_guarantee_mechanism"] = "整箱 12 盒含 1 隐藏款，出厂抽检"
        self.assertEqual(run(doc), [])

    def test_ip_names_and_homage_in_prompts(self):
        self.assertEqual(rows(run(mutate(BOX, lambda d: d["image_prompts"].append("某授权角色 站在桌上")))), {"R40"})
        self.assertEqual(rows(run(mutate(BOX, lambda d: d["image_prompts"].append("致敬经典动画")))), {"R40"})

    def test_non_blind_box_skips_r40(self):
        self.assertEqual(run(CUP), [])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def cli(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True,
                           text=True, encoding="utf-8", env=env)
        return p.returncode, p.stdout

    def test_exit_codes(self):
        good = self.tmp / "a.copy-compliance.json"
        good.write_text(json.dumps(BOX, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.cli("--root", str(self.tmp))[0], 0)
        bad = self.tmp / "b.copy-compliance.json"
        bad.write_text(json.dumps(mutate(CUP, lambda d: d["copy"].append("最好用")), ensure_ascii=False),
                       encoding="utf-8")
        code, out = self.cli("--root", str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn("FAIL R38", out)
        (self.tmp / "c.copy-compliance.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.cli("--file", str(self.tmp / "c.copy-compliance.json"))[0], 2)

    def test_no_delivery_passes(self):
        code, out = self.cli("--root", str(self.tmp))
        self.assertEqual(code, 0)
        self.assertIn("SUMMARY 0", out)

    def test_source_drift_exits_2(self):
        skills = self.tmp / "skills"
        shutil.copytree(SKILLS / "ecommerce-visual-planning-skill", skills / "ecommerce-visual-planning-skill")
        shutil.copytree(SKILLS / "ecommerce-detail-page-generator-zh", skills / "ecommerce-detail-page-generator-zh")
        d26 = skills / MOD.D26
        d26.write_text(d26.read_text(encoding="utf-8").replace("最便宜、", ""), encoding="utf-8")
        code, out = self.cli("--root", str(self.tmp / "none"), "--skills-dir", str(skills))
        self.assertEqual(code, 2)
        self.assertIn("pinned term", out)


if __name__ == "__main__":
    unittest.main()
