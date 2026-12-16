"""Tests for scripts/rule_checks/check_video_script_and_teardown.py (R06 R20 R41 R42 R44 R45 R48 R51 R52)."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "check_video_script_and_teardown", REPO / "scripts" / "rule_checks" / "check_video_script_and_teardown.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
RULES = M.build_rules(M.Sources(REPO))
PID = "3712345678901234567"
BASE = "播放量 ≥ 该账号中位数 × 3 倍"


def script(platform="douyin"):
    zh = platform == "douyin"
    doc = {
        "kind": "script", "platform": platform, "stage": "design", "language": "zh" if zh else "id",
        "sources": [{"ref": "work/2026-12-11/products.json#/0"}, {"ref": "https://example.com/item/1"}],
        "metrics": {"cod_return_rate": None, "overall_return_rate": None},
        "judgements": [{"text": "需求确定性中等", "confidence": "medium", "verification_owner": "投手"}],
        "topic_source": "爆款拆解", "certainty_score": 4, "scheduled": True,
        "fact_cards": [{"product_id": PID, "shop_id": "88001",
                        "source": {"file": "raw/p.json", "captured_at": "2026-12-10T08:00:00Z",
                                   "json_pointer": "/data/0", "sha256": "a" * 64},
                        "scopes": {"catalog": {}, "visible_material": {}, "merchant_claims": {},
                                   "our_production": {}},
                        "publish_product_id": None}],
        "hooks": [{"product_id": PID, "shot_action": f"手持杯子{i}", "line": "看这个杯子" if zh else "Lihat botol ini",
                   "end_s": 3} for i in range(3)],
        "storyboard": [
            {"镜号": "1", "时间": {"start": 0, "end": 3}, "画面": "特写", "口播/字幕": "看这个杯子" if zh else "Lihat botol ini",
             "音效/BGM": "环境音", "商品露出": "全貌", "拍摄要点": "手部稳定"},
            {"镜号": "2", "时间": {"start": 3, "end": 10}, "画面": "倒热水",
             "口播/字幕": "倒热水进去十秒后摸外壁不烫手" if zh else "Air panas tetap panas",
             "音效/BGM": "水声", "商品露出": "杯身", "拍摄要点": "不加速"}],
        "cta": "点击下方小黄车查看" if zh else "Cek keranjang kuning",
        "asset_names": ["抖音-20261211-保温杯-S01-01-v1" if zh else "TK-20261211-botol-S01-01-v1"],
        "render": {"tool": "scripts/render_real_footage.py", "output_dirs": ["out/v1", "out/v2"]},
        "competitor_handoff": {"upstream_status": "PENDING", "status": "PENDING"},
        "acceptance": {"script_design": True, "trial_shoot": False, "native_signoff": False, "published": False},
        "live_metrics": {"ctr": None, "cvr": None},
    }
    if zh:
        doc.update(search_words=["保温杯", "保温杯 不烫手", "办公室水杯"], search_words_status="candidate")
    else:
        doc.update(localization={"language": "AI拟稿，母语确认待做", "currency_units": "IDR / ml",
                                 "scene_people": "本地家庭厨房", "cultural_symbols": "无中国特有元素"},
                   structural_diff={"钩子机制": "效果冲击", "叙事结构": "对比测评", "出镜形式": "手部特写",
                                    "节奏": "快切", "时长": "15s", "BGM 与音效": "环境音"},
                   festival={"date": "2027-03-01", "start_date": "2027-01-10"})
    return doc


def teardown(platform="douyin", base=BASE, tracker="T-01"):
    fields = RULES["fields_tiktok"] if platform == "tiktok" else RULES["fields_douyin"]
    element = {f: "开场左右两件同款不同色对比，第三秒打出价格差" for f in fields}
    element["可复制度"] = "高"
    if platform == "tiktok":
        element["本地化改造难度"] = RULES["tiers"][0]
        element["COD 履约兼容性"] = "低风险"
    return {"kind": "teardown", "platform": platform, "sources": [{"ref": "work/teardown/v1.json"}],
            "sections": {s: "内容" for s in RULES["sections"]}, "elements": [element],
            "viral_baseline": base, "viral_baseline_sha256": hashlib.sha256(base.encode("utf-8")).hexdigest(),
            "tracker_id": tracker}


def review():
    return {"kind": "hook_review", "platform": "douyin", "sources": [{"ref": "work/review/script.md"}],
            "reviewed_modalities": ["script_storyboard"],
            "clip_refs": [{"time": "0:00-0:03", "time_source": "proposed"}],
            "new_shots": [{"desc": "新首镜", "label": "reshoot_proposal"}],
            "conclusion": "前3秒主体出现太晚；不承诺播放或销量，仅为离线诊断。"}


class Base(unittest.TestCase):
    def run_docs(self, *docs, raw=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        args = []
        for i, d in enumerate(docs):
            p = tmp / f"d{i}{M.SUFFIX}"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            args += ["--file", str(p)]
        if raw is not None:
            p = tmp / f"raw{M.SUFFIX}"
            p.write_text(raw, encoding="utf-8")
            args += ["--file", str(p)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = M.main(args + ["--sources-root", str(REPO)])
        return code, out.getvalue()

    def assertFails(self, doc, row, needle=""):
        code, out = self.run_docs(doc)
        self.assertEqual(code, 1, out)
        lines = [l for l in out.splitlines() if l.startswith(f"FAIL {row} ")]
        self.assertTrue(lines, out)
        if needle:
            self.assertTrue(any(needle in l for l in lines), out)


class TreeAndValid(Base):
    def test_current_tree_passes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["--root", str(REPO)]), 0, out.getvalue())

    def test_valid_docs_pass(self):
        code, out = self.run_docs(script(), script("tiktok"), teardown(), teardown("tiktok", tracker="T-02"), review())
        self.assertEqual(code, 0, out)
        for row in ("R06", "R20", "R41", "R42", "R44", "R45", "R48", "R51", "R52"):
            self.assertIn(f"PASS {row} ", out)

    def test_pin_moved_exits_2(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for doc in M.DOCS:
            (tmp / doc).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / doc, tmp / doc)
        lines = (tmp / M.D03).read_text(encoding="utf-8").splitlines()
        lines[73] = "排期规则已删除"
        (tmp / M.D03).write_text("\n".join(lines), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["--root", str(tmp), "--sources-root", str(tmp)]), 2)
        self.assertIn("ERROR pinned phrase", out.getvalue())


class Common(Base):
    def test_r06_no_sources(self):
        d = script(); del d["sources"]
        self.assertFails(d, "R06", "no sources")

    def test_r06_demo_label_required(self):
        d = script(); del d["sources"]; d["demo_input"] = True
        self.assertFails(d, "R06", "demo_label")

    def test_r06_malformed_urls(self):
        for ref in ("http://[::1", "https://", "http://exa mple.com/x", "https://host:99999/x"):
            d = script(); d["sources"] = [{"ref": ref}]
            self.assertFails(d, "R06", "malformed URL")

    def test_r06_fabricated_metric(self):
        d = script(); d["metrics"]["ctr"] = {"value": 0.08}
        self.assertFails(d, "R06", "metrics.ctr")

    def test_r06_bool_metric_value(self):
        d = script(); d["metrics"]["ctr"] = {"value": True, "source": "x", "definition": "x"}
        self.assertFails(d, "R06", "metrics.ctr")

    def test_r20_ambiguous_return_rate(self):
        for key in ("return_rate", " Return_Rate ", "退货率"):
            d = script(); d["metrics"][key] = None
            self.assertFails(d, "R20", "cod_return_rate")

    def test_r20_ctr_needs_definition(self):
        d = script(); d["metrics"]["ctr"] = {"value": 0.05, "source": "后台导出"}
        self.assertFails(d, "R20", "definition")

    def test_r20_judgement_fields(self):
        d = script(); d["judgements"] = [{"text": "x", "confidence": ["high"], "verification_owner": " "}]
        code, out = self.run_docs(d)
        self.assertEqual(code, 1)
        self.assertIn("confidence", out)
        self.assertIn("verification_owner", out)


class Script(Base):
    def test_r41_render_tool(self):
        d = script(); d["render"]["tool"] = "ffmpeg"
        self.assertFails(d, "R41", "render.tool")

    def test_r41_reused_dir_whitespace_variant(self):
        d = script(); d["render"]["output_dirs"] = ["out/v1", " out\\v1/ "]
        self.assertFails(d, "R41", "reused")

    def test_r41_status_relaxed(self):
        d = script(); d["competitor_handoff"] = {"upstream_status": "BLOCKED", "status": " ready "}
        self.assertFails(d, "R41", "looser")

    def test_r41_status_wrong_type(self):
        d = script(); d["competitor_handoff"] = {"upstream_status": ["BLOCKED"], "status": {"a": 1}}
        self.assertFails(d, "R41", "BLOCKED|PENDING|READY")

    def test_r42_topic_source(self):
        d = script(); d["topic_source"] = "灵感"
        self.assertFails(d, "R42", "topic_source")

    def test_r42_scheduled_low_certainty(self):
        d = script(); d["certainty_score"] = 2
        self.assertFails(d, "R42", "< 3")

    def test_r42_too_few_hooks(self):
        d = script(); d["hooks"] = d["hooks"][:2]
        self.assertFails(d, "R42", "needs >= 3")

    def test_r42_hook_past_3s(self):
        d = script(); d["hooks"][0]["end_s"] = 5
        self.assertFails(d, "R42", "first 3 s")

    def test_r42_storyboard_column(self):
        d = script(); d["storyboard"][1]["商品露出"] = "  "
        self.assertFails(d, "R42", "商品露出")

    def test_r42_search_words(self):
        d = script(); d["search_words"] = ["保温杯", " 保温杯", "水杯"]
        self.assertFails(d, "R42", "3 distinct")
        d = script(); d["search_words_status"] = "已定坑"
        self.assertFails(d, "R42", "candidate")

    def test_r42_asset_name(self):
        for bad in ("抖音-20261340-保温杯-S01-01-v1", "抖音-20261211-保温杯-S01", "抖音 -20261211-a-b-c-d"):
            d = script(); d["asset_names"] = [bad]
            self.assertFails(d, "R42", "asset_names")

    def test_r44_localization_layer(self):
        d = script("tiktok"); d["localization"]["cultural_symbols"] = ""
        self.assertFails(d, "R44", "cultural_symbols")

    def test_r44_structural_diff(self):
        d = script("tiktok"); d["structural_diff"].pop("节奏")
        self.assertFails(d, "R44", "节奏")

    def test_r44_festival_lead(self):
        d = script("tiktok"); d["festival"] = {"date": "2027-03-01", "start_date": "2027-02-01"}
        self.assertFails(d, "R44", "6 weeks")

    def test_r44_bad_dates(self):
        d = script("tiktok"); d["festival"] = {"date": "next spring", "start_date": 20270101}
        self.assertFails(d, "R44", "ISO dates")

    def test_r51_int_product_id(self):
        d = script(); d["fact_cards"][0]["product_id"] = 3712345678901234567
        self.assertFails(d, "R51", "product_id")

    def test_r51_publish_id_in_design(self):
        d = script(); d["fact_cards"][0]["publish_product_id"] = "999"
        self.assertFails(d, "R51", "publish_product_id")

    def test_r51_missing_scope(self):
        d = script(); del d["fact_cards"][0]["scopes"]["merchant_claims"]
        self.assertFails(d, "R51", "merchant_claims")

    def test_r51_gap_in_cuts(self):
        d = script(); d["storyboard"][1]["时间"]["start"] = 4
        self.assertFails(d, "R51", "continuously")

    def test_r51_speech_rate(self):
        d = script(); d["storyboard"][0]["口播/字幕"] = "这个杯子真的特别好用保温效果十分出色"
        self.assertFails(d, "R51", "speech load")
        d = script("tiktok"); d["storyboard"][0]["口播/字幕"] = "Botol ini sangat bagus untuk kopi panas setiap hari ya"
        self.assertFails(d, "R51", "speech load")

    def test_r51_placeholders(self):
        for text in ("只要【价格】", "材质待 补", "现价 [价格]"):
            d = script(); d["cta"] = text
            self.assertFails(d, "R51", "placeholder")

    def test_r52_precheck(self):
        d = script(); d["acceptance"]["native_signoff"] = True
        self.assertFails(d, "R52", "native_signoff")
        d = script(); d["acceptance"]["published"] = "false"
        self.assertFails(d, "R52", "published")

    def test_r52_live_metric_in_design(self):
        d = script(); d["live_metrics"]["ctr"] = {"value": 0.1, "source": "x", "definition": "x"}
        self.assertFails(d, "R52", "live_metrics.ctr")

    def test_r52_trial_stage_allows_trial(self):
        d = script(); d["stage"] = "trial_shoot"; d["acceptance"]["trial_shoot"] = True
        code, out = self.run_docs(d)
        self.assertEqual(code, 0, out)


class Teardown(Base):
    def test_r45_missing_section(self):
        d = teardown(); d["sections"].pop(RULES["sections"][4])
        self.assertFails(d, "R45", "section")

    def test_r45_section_whitespace_key_ok(self):
        d = teardown(); name = RULES["sections"][0]
        d["sections"][name.replace(" ", "")] = d["sections"].pop(name)
        code, out = self.run_docs(d)
        self.assertEqual(code, 0, out)

    def test_r45_missing_field(self):
        d = teardown(); d["elements"][0]["底层机制"] = ""
        self.assertFails(d, "R45", "底层机制")

    def test_r45_buzzword_whitespace(self):
        d = teardown(); d["elements"][0]["具体内容"] = "开场 情绪 拉满"
        self.assertFails(d, "R45", "情绪拉满")

    def test_r45_tiktok_tier_and_cod(self):
        d = teardown("tiktok"); d["elements"][0]["本地化改造难度"] = "简单"; del d["elements"][0]["COD 履约兼容性"]
        code, out = self.run_docs(d)
        self.assertEqual(code, 1)
        self.assertIn("本地化改造难度", out)
        self.assertIn("COD", out)

    def test_r45_baseline_hash(self):
        d = teardown(); d["viral_baseline"] = "销量 ≥ 20"
        self.assertFails(d, "R45", "does not match")

    def test_r45_tracker_baseline_changed(self):
        code, out = self.run_docs(teardown(), teardown(base="销量 ≥ 20"))
        self.assertEqual(code, 1, out)
        self.assertIn("changed its viral baseline", out)


class HookReview(Base):
    def test_r48_modalities(self):
        for bad in (None, [], ["watched"], ["script_storyboard", "script_storyboard"], [["idea"]]):
            d = review(); d["reviewed_modalities"] = bad
            self.assertFails(d, "R48", "reviewed_modalities")

    def test_r48_observed_without_footage(self):
        d = review(); d["clip_refs"][0]["time_source"] = "observed"
        self.assertFails(d, "R48", "observed timestamp")
        d["reviewed_modalities"] = ["frames_asr"]
        self.assertEqual(self.run_docs(d)[0], 0)

    def test_r48_reshoot_label(self):
        d = review(); d["new_shots"][0]["label"] = "existing"
        self.assertFails(d, "R48", "reshoot_proposal")

    def test_r48_promises(self):
        for text in ("改完保证 上热门", "这条一定能爆", "This will go viral", "guaranteed 1M views"):
            d = review(); d["conclusion"] = text
            self.assertFails(d, "R48", "promises")

    def test_r48_nested_promise(self):
        d = review(); d["issues"] = [{"fix": {"note": "确保出单"}}]
        self.assertFails(d, "R48", "promises")


class Role2R1(Base):
    """Role 2 r1 rejection of PR #73 at b436036: one block per item."""

    # item 1 -- R45 empty elements
    def test_r45_empty_elements_fails_both_platforms(self):
        for platform in ("douyin", "tiktok"):
            d = teardown(platform); d["elements"] = []
            self.assertFails(d, "R45", "elements is empty")

    # item 2 -- R42 empty asset_names, empty hooks, blank hook product_id
    def test_r42_empty_asset_names(self):
        d = script(); d["asset_names"] = []
        self.assertFails(d, "R42", "asset_names is empty")

    def test_r42_empty_hooks(self):
        d = script(); d["hooks"] = []
        self.assertFails(d, "R42", "hooks is empty")

    def test_r42_empty_hooks_and_no_fact_cards(self):
        d = script(); d["hooks"] = []; d["fact_cards"] = []
        self.assertFails(d, "R42", "hooks is empty")

    def test_r42_blank_hook_product_id(self):
        for blank_id in ("", "   "):
            d = script()
            for h in d["hooks"]:
                h["product_id"] = blank_id
            self.assertFails(d, "R42", "product_id is blank")

    # item 3 -- R41 canonical statuses from docs/竞品交接提案状态与事实用途规范.md L7-11
    def test_r41_canonical_statuses_accepted(self):
        ok = [("BLOCK_COMPARISON", "BLOCKED"), ("PENDING_EVIDENCE", "PENDING"),
              ("PASS_RESEARCH", "RESEARCH_ONLY"), ("RESEARCH_ONLY", "RESEARCH_ONLY"),
              ("PASS_RESEARCH", "PENDING"), ("PENDING_EVIDENCE", "BLOCKED"), ("BLOCKED", "BLOCK_COMPARISON")]
        for up, own in ok:
            d = script(); d["competitor_handoff"] = {"upstream_status": up, "status": own}
            code, out = self.run_docs(d)
            self.assertEqual(code, 0, f"{up}->{own}: {out}")

    def test_r41_canonical_statuses_looser_fail(self):
        bad = [("BLOCK_COMPARISON", "PENDING"), ("BLOCK_COMPARISON", "RESEARCH_ONLY"),
               ("PENDING_EVIDENCE", "RESEARCH_ONLY"), ("PENDING", "PASS_RESEARCH"),
               ("PASS_RESEARCH", "READY"), ("BLOCKED", "PENDING_EVIDENCE")]
        for up, own in bad:
            d = script(); d["competitor_handoff"] = {"upstream_status": up, "status": own}
            self.assertFails(d, "R41", "looser")

    def test_r41_status_pin_moved_exits_2(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for doc in M.DOCS:
            (tmp / doc).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / doc, tmp / doc)
        lines = (tmp / M.D_STATUS).read_text(encoding="utf-8").splitlines()
        lines[9] = "| 已删除 | 无 | 无 |"
        (tmp / M.D_STATUS).write_text("\n".join(lines), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["--root", str(tmp), "--sources-root", str(tmp)]), 2)
        self.assertIn("ERROR pinned phrase", out.getvalue())

    # item 4 -- R48 promise regex and negation
    def test_r48_formatted_numbers(self):
        for text in ("guaranteed 100,000 views", "We guarantee $10,000 in sales", "guaranteed $10,000",
                     "promised 1.5 million views", "保证 10万 播放", "确保 100,000 销量"):
            d = review(); d["conclusion"] = text
            self.assertFails(d, "R48", "promises")

    def test_r48_clause_punctuation_is_not_negation(self):
        for text in ("不，确保出单", "不。保证上热门", "No, guaranteed viral", "not! guaranteed 1M views"):
            d = review(); d["conclusion"] = text
            self.assertFails(d, "R48", "promises")

    def test_r48_no_inside_word_is_not_negation(self):
        for text in ("casino guaranteed viral", "piano promised views"):
            d = review(); d["conclusion"] = text
            self.assertFails(d, "R48", "promises")

    def test_r48_contractions_negate(self):
        for text in ("This doesn't guarantee views", "We won't promise sales", "I can't guarantee virality",
                     "We do not guarantee 100,000 views", "不保证上热门", "不 能 保证出单", "never guaranteed viral"):
            d = review(); d["conclusion"] = text
            code, out = self.run_docs(d)
            self.assertEqual(code, 0, f"{text}: {out}")

    # item 5 -- R51 / R06 non-finite numbers
    def test_r51_infinite_shot_end_fails(self):
        for value in (float("inf"), float("nan")):
            d = script(); d["storyboard"][1]["时间"]["end"] = value
            d["storyboard"][1]["口播/字幕"] = "这个杯子真的特别好用保温效果十分出色真的真的真的"
            self.assertFails(d, "R51", "not finite")

    def test_r51_infinite_start_fails(self):
        d = script(); d["storyboard"][0]["时间"]["start"] = float("-inf")
        self.assertFails(d, "R51", "not finite")

    def test_r06_non_finite_metric_fails(self):
        for value in (float("inf"), float("-inf"), float("nan")):
            for key in ("metrics", "live_metrics"):
                d = script(); d["stage"] = "live"
                d["acceptance"].update(trial_shoot=True, native_signoff=True, published=True)
                d[key]["ctr"] = {"value": value, "source": "后台", "definition": "点击/曝光"}
                self.assertFails(d, "R06", f"{key}.ctr")

    def test_non_finite_raw_json_never_passes(self):
        d = script()
        raw = json.dumps(d, ensure_ascii=False).replace('"end": 10', '"end": Infinity')
        self.assertIn("Infinity", raw)
        code, out = self.run_docs(raw=raw)
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)

    def test_non_finite_hook_and_certainty(self):
        d = script(); d["hooks"][0]["end_s"] = float("nan")
        self.assertFails(d, "R42", "first 3 s")
        d = script(); d["certainty_score"] = float("inf")
        self.assertFails(d, "R42", "certainty_score")


class Robustness(Base):
    def test_wrong_types_never_traceback(self):
        cases = [("kind", ["script"]), ("platform", {"x": 1}), ("topic_source", ["爆款拆解"]),
                 ("hooks", "three"), ("storyboard", [1, 2]), ("metrics", [1]), ("sources", "x"),
                 ("fact_cards", {"a": 1}), ("acceptance", []), ("language", ["zh"]), ("stage", {}),
                 ("render", "out"), ("asset_names", [1]), ("search_words", None), ("cta", 5),
                 ("judgements", "x"), ("live_metrics", ["x"]), ("certainty_score", "4")]
        for key, value in cases:
            d = script(); d[key] = value
            code, out = self.run_docs(d)
            self.assertEqual(code, 1, f"{key}: {out}")
            self.assertNotIn("Traceback", out)
        for key, value in [("sections", ["a"]), ("elements", "x"), ("viral_baseline", 1), ("tracker_id", [])]:
            d = teardown(); d[key] = value
            self.assertEqual(self.run_docs(d)[0], 1, key)
        for key, value in [("clip_refs", "x"), ("new_shots", [None])]:
            d = review(); d[key] = value
            self.assertEqual(self.run_docs(d)[0], 1, key)

    def test_storyboard_time_string(self):
        d = script(); d["storyboard"][0]["时间"] = "0-3"
        self.assertFails(d, "R42", "时间")

    def test_top_level_array_exits_2(self):
        code, out = self.run_docs(raw="[1, 2]")
        self.assertEqual(code, 2)
        self.assertIn("ERROR unreadable delivery", out)

    def test_invalid_json_exits_2(self):
        self.assertEqual(self.run_docs(raw="{bad")[0], 2)


if __name__ == "__main__":
    unittest.main()
