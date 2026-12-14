"""CN research custody, domain rules and OPTION_A offline verification."""

import ast
from contextlib import contextmanager
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock
import tokenize
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import verify_m3_key as option


MODULE = "workflow_m3_cn_research"
SOURCE = option.PRODUCTION / (MODULE + ".py")
PRODUCTION = SOURCE.parent.relative_to(option.ROOT)
PARENTS = {"workflow_m3_identity", "workflow_m3_journal", "workflow_m3_sources"}
sys.path.insert(0, str(option.PRODUCTION))

import workflow_m3_identity as identity_helpers
import workflow_m3_journal as journal_helpers
import workflow_m3_sources as source_helpers


SITE = "CN/Douyin"
CUTOFF = "2026-12-14T08:00:00+08:00"
LATE = "2026-12-14T09:00:00+08:00"
NEXT = "2026-12-14T10:00:00+08:00"
EXPIRY = "2026-12-20T08:00:00+08:00"
OLD = "2026-12-14T07:00:00+08:00"
END = datetime.fromisoformat("2026-12-14T00:00:00+08:00")
ACTIVE = False
STARTUP = False
ATTRIBUTION = True
HITS = []
CALLS = set()
ROOT = None
cn = None


def scan(git, root):
    tracked = subprocess.check_output(
        [git, "ls-files", "-z", "--", PRODUCTION.as_posix()], cwd=root,
    ).decode("utf-8").split("\0")
    paths = {root / name for name in tracked if name.endswith(".py")}
    subject = root / PRODUCTION / SOURCE.name
    assert subject in paths
    for path in sorted(paths):
        data = path.read_bytes()
        for node in ast.walk(ast.parse(data, filename=str(path))):
            for module, member in option.imports(node):
                name = module.split(".")[0]
                assert name not in {"tests", "scripts"}, (path, node.lineno)
                assert module or member not in {"tests", "scripts"}, (path, node.lineno)
                if path == subject:
                    assert not getattr(node, "level", 0), node.lineno
                    assert name in PARENTS or (
                        name in sys.stdlib_module_names and name not in option.BLOCKED_MODULES
                    ), (path, node.lineno, name)
        if path == subject:
            banned = option.BLOCKED_NAMES | {"__loader__", "sys", "insert", "run_path", "run_module"}
            for token in tokenize.tokenize(io.BytesIO(data).readline):
                if token.type == tokenize.NAME:
                    assert token.string not in banned, token
                if token.type == tokenize.STRING:
                    assert not set(token.string.replace("\\", "/").strip("'\"").split("/")) & {
                        "tests", "scripts", "fixtures",
                    }, token
    return paths


def verify_inventory():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    assert git
    paths = scan(git, option.ROOT)
    with TemporaryDirectory(prefix="a4cn-", dir="C:/tmp") as temp:
        root = Path(temp)
        assert len(str(root)) <= 25
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        subprocess.run([git, "init", "-q"], cwd=root, check=True)
        copies = {root / path.relative_to(option.ROOT) for path in paths}
        for path in paths:
            pair = root / path.relative_to(option.ROOT)
            pair.parent.mkdir(parents=True, exist_ok=True)
            pair.write_bytes(path.read_bytes())
        probe = root / PRODUCTION / "option_a_inventory_probe.py"
        assert probe not in copies
        probe.write_text("import pathlib\n", encoding="utf-8")
        subprocess.run([git, "-c", "core.autocrlf=false", "add", "--force", "--",
                        PRODUCTION.as_posix()], cwd=root, check=True)
        expanded = scan(git, root)
        assert expanded == copies | {probe}
        for prohibited in ("import tests", "from scripts import forbidden"):
            probe.write_text(prohibited + "\n", encoding="utf-8")
            with unittest.TestCase().assertRaises(AssertionError) as caught:
                scan(git, root)
            assert caught.exception.args == ((probe, 1),), caught.exception
    assert not root.exists()
    print(f"OPTION_A static_files={len(paths)} expanded_static_files={len(expanded)} "
          "static_hits=0 prohibited_imports_denied=2")


def attributed(frame):
    while ATTRIBUTION and frame is not None:
        if frame.f_globals.get("__name__") == MODULE:
            return True
        frame = frame.f_back
    return False


def deny(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event == "call":
        module = frame.f_globals.get("__name__")
        if module == MODULE:
            CALLS.add(frame.f_code.co_name)
        if module in option.EXCLUDED and (STARTUP or attributed(frame.f_back)):
            deny(f"forbidden delegated call {module}.{frame.f_code.co_name}")


def audit(event, args):
    process = event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn"))
    if ACTIVE and (process or event in {"os.system", "os.startfile", "ctypes.dlopen"}):
        deny(f"forbidden egress or process {event}")
    watched = {"open", "exec", "os.listdir", "os.scandir", "os.mkdir", "os.remove",
               "os.rmdir", "os.rename", "os.link", "os.symlink", "os.chmod", "os.utime", "os.truncate"}
    if not ACTIVE or event not in watched or not (STARTUP or attributed(sys._getframe(1))):
        return
    if event == "open":
        target, mode, flags = args
        if type(target) is int and mode in ("r", "rb"):
            return
        path = Path(os.fsdecode(target)) if type(target) in (str, bytes) else None
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            deny("write during CN research")
        if STARTUP and path == SOURCE:
            return
        if (path is not None and path.is_relative_to(ROOT) and ".." not in path.parts
                and (path.parent.name, path.suffix) in {
                    ("m3-sources", ".source"), ("m3-journal", ".event"),
                }):
            return
        # The import system may probe a nonexistent pyc before opening source.
        if STARTUP and path is not None and path.parent == SOURCE.parent / "__pycache__":
            if path.name == f"{MODULE}.{sys.implementation.cache_tag}.pyc" and not path.exists():
                return
        deny("forbidden indirect open")
    if event in {"os.listdir", "os.scandir"}:
        path = Path(args[0])
        if (STARTUP and path == SOURCE.parent or path.is_relative_to(ROOT)
                and path.name in {"m3-sources", "m3-journal"}):
            return
        deny("forbidden directory read")
    if event == "exec" and (not STARTUP or Path(args[0].co_filename) != SOURCE):
        deny("forbidden dynamic execution")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link",
                 "os.symlink", "os.chmod", "os.utime", "os.truncate"}:
        deny(f"forbidden filesystem operation {event}")


@contextmanager
def traced(*, startup=False):
    global ACTIVE, STARTUP
    STARTUP = startup
    ACTIVE = True
    sys.setprofile(profile)
    try:
        yield
    finally:
        ACTIVE = STARTUP = False
        sys.setprofile(None)


class Checkpoint:
    state = (None, None, None)

    def load(self):
        return self.state

    def save(self, state):
        self.state = state


class VerifyCN(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="case-", dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.identity = dict(
            scope="synthetic_offline", site_profile=SITE, site="CN", platform="douyin",
            currency="CNY", timezone="Asia/Shanghai", profile="bava-tokenplan-new-test-design-qa-cn",
            case_id="a" * 32, workspace_id="workspace", loop_product_id="loop",
            observed_shop="observed", competitor_product_id="competitor", competitor_sku_id="observed-1",
            seller_shop="seller", product_id="product", sku_id="sku", sku_revision=2,
        )
        self.scope = dict(self.identity, sku_revision="2")
        self.context = self.identity.copy()
        self.profile = self.root / self.identity["profile"]
        self.workbench = SimpleNamespace(gate=RLock(), tasks_dir=self.profile / "tasks")
        self.workbench.tasks_dir.mkdir(parents=True)
        self.store = source_helpers.open_sources(self.root, identity=self.scope, now=CUTOFF)
        self.journal_checkpoint = None
        self.count = 0

    def add(self, kind, identifier, fields, *, observed=CUTOFF, received=CUTOFF,
            cutoff=CUTOFF, expiry=EXPIRY, recorded=CUTOFF, revision=1,
            previous=None, flags=None, scope=None, linked=(), rule_version="cn-r1",
            decision_id="b" * 32, parent_decision_id=None):
        self.count += 1
        body = dict(
            identity=self.scope if scope is None else scope,
            flags=identity_helpers.offline_flags() if flags is None else flags,
            event_id=f"{self.count:032x}", source_type="cn_" + kind, source_id=identifier,
            revision=revision, rule_version=rule_version, decision_id=decision_id,
            parent_decision_id=parent_decision_id, previous_source_byte_sha256=previous,
            receipt_id=identifier, receipt_sha256=f"{self.count:064x}",
            linked_cutoffs=list(linked), observed_at=observed, received_at=received,
            cutoff=cutoff, valid_until=expiry,
            data={"source_ref": identifier, **fields},
        )
        raw = json.dumps(body, ensure_ascii=False, indent=1).encode()
        expected = {key: value for key, value in body.items() if key != "data"}
        expected.update(source_byte_sha256=identity_helpers.raw_sha256(raw),
                        source_semantic_sha256=identity_helpers.semantic_sha256(body))
        record = self.store.put(raw, expected=expected, now=recorded)
        return record["source_byte_sha256"]

    def market(self, index, *, fields=None, identifier=None, **window):
        start = END - timedelta(days=(3 - index) * 7)
        return self.add("market", identifier or f"week-{index}", {
            "start": start.isoformat(), "end": (start + timedelta(days=7)).isoformat(),
            "full_window": True, "settled_units": (10, 15, 21)[index], "promotion": False,
            **(fields or {}),
        }, **window)

    def quote(self, fields=None, identifier="quote", **window):
        return self.add("quote", identifier, {
            "grade": "A_SYNTHETIC_EXACT_SKU", "currency": "CNY", "unit": "box",
            "pieces_per_unit": 2, "amount_minor": 1200, "moq": 5, "moq_unit": "box",
            "ordered_quantity": 5, "order_unit": "box", **(fields or {}),
        }, **window)

    def mapping(self, fields=None, identifier="map", **pins):
        return self.add("mapping", identifier, {
            **{key: self.identity[key] for key in cn.MAPPING[:-1]},
            "mapped_sku_revision": self.identity["sku_revision"],
            "unit": "box", "pieces_per_unit": 2, **(fields or {}),
        }, **pins)

    def fixture(self, *, weeks=(0, 1, 2), quote=True, mapping=True, skip_rating=None,
                hit=None, skip_gate=None, score_floor=20, rubric_pins=None):
        self.add("rubric", "rubric", {"score_floor": score_floor, "window_end": END.isoformat()},
                 **(rubric_pins or {}))
        for index in weeks:
            self.market(index)
        if quote:
            self.quote()
        if mapping:
            self.mapping()
        assessments = {}
        for dimension in cn.DIMENSIONS:
            if dimension != skip_rating:
                assessments[dimension] = self.add("rating", dimension, {
                    "dimension": dimension, "rating": 4,
                })
        for gate in cn.GATES:
            if gate != skip_gate:
                assessments[gate] = self.add("gate", gate, {"gate": gate, "hit": gate == hit})
        return assessments

    def read(self, **changes):
        with traced():
            return cn.read_cn_research(self.workbench, **{
                "workspace_root": self.root, "identity": self.identity, "context": self.context,
                "source_checkpoint": self.store.checkpoint, "journal_checkpoint": self.journal_checkpoint,
                "cutoff": CUTOFF, "now": CUTOFF, **changes,
            })

    def invalid(self, code, **changes):
        with self.assertRaises(cn.CNResearchError) as error:
            self.read(**changes)
        self.assertEqual(error.exception.code, code)

    def blocked(self, reason, **changes):
        result = self.read(**changes)
        self.assertFalse(result["preparation_eligible"])
        self.assertIn(reason, result["reason_codes"])
        return result

    def journal(self, *, uncertain=False, stamp=CUTOFF):
        cp = Checkpoint()
        parent = {"revision": 1, "decision_sha256": "e" * 64}
        pins = {"source_chain": self.store.checkpoint}
        journal = journal_helpers.open_journal(
            self.root, identity=self.scope, gate=self.workbench.gate, clock=lambda: stamp,
            checkpoint_store=cp, read_state=lambda _intent, _now: {
                "parent": parent, "external_pins": pins, "linked_cutoffs": [CUTOFF], "block": None,
            },
        )
        journal.commit("research-test", dict(
            decision_id="b" * 32, domain="research", operation="verify", channel=None,
            source_graph_sha256="c" * 64, parent=parent, preview_sha256="d" * 64, choices={},
        ), lambda _attempt, _stamp: None if uncertain else {
            "outcome": "FAILED", "parent_after": parent,
            "flags": identity_helpers.offline_flags(*journal_helpers._NON_EXECUTION), "data": {},
        })
        self.journal_checkpoint = journal.checkpoint

    def test_exact_sample_and_replay(self):
        self.fixture()
        self.journal()
        result = self.read()
        self.assertEqual(result, self.read())
        self.assertEqual(result["state"], "READY_FOR_OFFLINE_TRIAL_REVIEW")
        self.assertIs(result["preparation_eligible"], True)
        self.assertEqual(result["market_state"], "MATCHED_RISING_SAMPLE")
        self.assertEqual(result["settled_unit_deltas"], [5, 6])
        self.assertEqual((result["score"], result["score_floor"]), (20, 20))
        self.assertEqual(result["seller_mapping"]["mapped_sku_revision"], 2)
        self.assertEqual(result["supplier_quote"]["amount_minor"], 1200)
        self.assertEqual([row["settled_units"] for row in result["market_windows"]], [10, 15, 21])
        print("CN_RESEARCH_FIXTURE " + json.dumps(result, sort_keys=True), flush=True)
        self.assertIs(result["business_trend_confirmed"], False)
        self.assertIs(result["promotion_causation_established"], False)
        identity_helpers.validate_offline_flags(result, *identity_helpers._FALSE_FLAGS)
        self.assertEqual(result["source_graph"]["journal_checkpoint"], self.journal_checkpoint)
        self.assertEqual(result["source_graph_sha256"],
                         identity_helpers.semantic_sha256(result["source_graph"]))

    def test_ordinary_opt_out_and_pre_read_gate(self):
        with patch.object(cn, "open_sources", side_effect=AssertionError("pre-gate source read")), \
             patch.object(cn, "open_journal", side_effect=AssertionError("pre-gate journal read")):
            with traced():
                self.assertIsNone(cn.read_cn_research(self.workbench))
            ordinary = dict(self.identity, profile="ordinary")
            self.invalid("cn_workspace_required", identity=ordinary, context=ordinary.copy())
            self.invalid("cn_workspace_required", workspace_root=self.root.parent)
            self.invalid("cn_invalid_workspace", workspace_root=Path("relative"))
            self.invalid("identity_mismatch", context=dict(self.context, workspace_id="other"))
        self.assertFalse((self.profile / "m3-journal").exists())

    def test_missing_directory_pre_read(self):
        self.workbench.tasks_dir.rmdir()
        with patch.object(cn, "open_sources", side_effect=AssertionError("pre-gate source read")), \
             patch.object(cn, "open_journal", side_effect=AssertionError("pre-gate journal read")):
            self.invalid("missing_source_path")

    def test_strict_scope_and_revisions(self):
        for key, bad in (("site_profile", "TK/PH"), ("currency", "PHP"), ("platform", "tiktok"),
                         ("timezone", "Asia/Manila"), ("case_id", "abc"),
                         ("sku_revision", True), ("sku_revision", "02"), ("sku_revision", "2")):
            with self.subTest(key=key, bad=bad):
                changed = dict(self.identity, **{key: bad})
                with self.assertRaises(cn.CNResearchError):
                    self.read(identity=changed, context=changed.copy())
        for key in ("competitor_product_id", "competitor_sku_id", "observed_shop", "seller_shop",
                    "product_id", "sku_id", "loop_product_id", "workspace_id"):
            with self.subTest(key=key):
                self.invalid("identity_mismatch", identity=dict(self.identity, **{key: "other"}))

    def test_profile_and_source_reparse_points(self):
        from _winapi import CreateJunction

        target = self.root / "target"
        target.mkdir()
        source = self.profile / "m3-sources"
        CreateJunction(str(target), str(source))
        self.invalid("invalid_source_path")
        source.rmdir()
        self.workbench.tasks_dir.rmdir()
        self.profile.rmdir()
        CreateJunction(str(target), str(self.profile))
        with patch.object(cn, "open_sources", side_effect=AssertionError("pre-gate source read")):
            self.invalid("invalid_source_path")
        self.profile.rmdir()

    def test_source_byte_tamper_and_external_pin(self):
        self.market(0)
        self.invalid("custody_checkpoint_mismatch", source_checkpoint="0" * 64)
        file = next((self.profile / "m3-sources").iterdir())
        file.write_bytes(file.read_bytes() + b" ")
        self.invalid("event_byte_hash_mismatch")

    def test_source_semantic_hash_tamper_with_rehashed_bytes(self):
        self.market(0)
        file = next((self.profile / "m3-sources").iterdir())
        _, header, raw = file.read_bytes().split(b"\n", 2)
        parsed = json.loads(header)
        parsed["source_semantic_sha256"] = "0" * 64
        body = identity_helpers.semantic_json_bytes(parsed) + b"\n" + raw
        checkpoint = identity_helpers.raw_sha256(body)
        file.write_bytes(checkpoint.encode() + b"\n" + body)
        self.invalid("source_semantic_sha256_mismatch", source_checkpoint=checkpoint)

    def test_source_single_link(self):
        self.market(0)
        file = next((self.profile / "m3-sources").iterdir())
        os.link(file, self.root / "second-source-link")
        self.invalid("invalid_source_path")

    def test_journal_single_link_and_checkpoint(self):
        self.market(0)
        self.journal()
        self.invalid("M3_CORRUPT_HISTORY", journal_checkpoint="0" * 64)
        file = next((self.profile / "m3-journal").iterdir())
        os.link(file, self.root / "second-journal-link")
        self.invalid("M3_CORRUPT_HISTORY")

    def test_journal_tamper_and_rollback(self):
        self.market(0)
        self.journal(stamp=NEXT)
        self.invalid("CLOCK_ROLLBACK")
        file = next((self.profile / "m3-journal").iterdir())
        file.write_bytes(file.read_bytes()[:-1])
        self.invalid("M3_CORRUPT_HISTORY", now=NEXT)

    def test_pending_journal_blocks(self):
        self.fixture()
        self.journal(uncertain=True)
        self.blocked("journal_unresolved")

    def test_clock_and_expiry_boundaries(self):
        self.fixture()
        self.invalid("clock_rollback", now=OLD)
        self.invalid("clock_rollback", now=OLD, cutoff=OLD)
        self.invalid("invalid_site_timestamp", now="2026-12-14T08:00:00Z")
        self.assertTrue(self.read(now="2026-12-20T07:59:59.999999+08:00")["preparation_eligible"])
        result = self.blocked("quote_stale", now=EXPIRY)
        self.assertIn("rubric_stale", result["reason_codes"])
        self.assertNotIn("quote_missing", result["reason_codes"])
        self.assertEqual(result["state"], "BLOCKED")

    def test_expired_rubric_scopes_conflicting_and_disconnected_bindings(self):
        gate = "ad_eligibility"
        child = "c" * 32
        self.fixture(rubric_pins={"decision_id": child, "parent_decision_id": "b" * 32})
        fresh = "2026-12-21T08:00:00+08:00"
        self.quote(identifier="disconnected-quote", decision_id="e" * 32, expiry=fresh)
        self.add("gate", "disconnected-hit", {"gate": gate, "hit": True},
                 decision_id="e" * 32, expiry=fresh)
        result = self.blocked("quote_stale", now=EXPIRY)
        self.assertIn("decision_lineage_mismatch", result["reason_codes"])
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.assertIsNone(result["score_floor"])

        self.add("gate", "connected-conflict", {"gate": gate, "hit": True},
                 decision_id=child, expiry=fresh)
        result = self.blocked("rubric_stale", now=EXPIRY)
        self.assertIn("quote_stale", result["reason_codes"])
        self.assertIn("decision_lineage_mismatch", result["reason_codes"])
        self.assertNotIn("quote_conflict", result["reason_codes"])
        self.assertEqual(result["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["hit_gates"], [gate])

    def test_missing_and_duplicate_weeks(self):
        self.fixture(weeks=(0, 2))
        self.blocked("market_week_missing")
        self.market(1)
        self.assertTrue(self.read()["preparation_eligible"])
        self.market(1, identifier="duplicate")
        self.blocked("market_week_conflict")

    def test_market_row_length_and_overlap(self):
        self.fixture(weeks=(1, 2))
        self.market(0, fields={"end": (END - timedelta(days=15)).isoformat()})
        self.blocked("market_invalid_week")
        self.market(0, fields={"start": (END - timedelta(days=20)).isoformat()}, identifier="shifted")
        self.blocked("market_overlapping_week")

    def test_stale_market(self):
        self.fixture(weeks=(1, 2))
        self.market(0, expiry=LATE)
        self.blocked("market_week_stale", now=LATE)

    def test_late_market_requires_new_cutoff(self):
        self.fixture(weeks=(1, 2))
        late = self.market(0, observed=LATE, received=LATE, cutoff=NEXT, recorded=NEXT)
        result = self.blocked("market_week_missing", now=NEXT)
        self.assertEqual(result["late_market_rows"], [late])
        self.assertTrue(self.read(now=NEXT, cutoff=NEXT)["preparation_eligible"])

    def test_promotion_and_non_rising(self):
        self.fixture(weeks=(0,))
        ambiguous = self.market(1, fields={"promotion": None, "settled_units": 10})
        self.market(2, fields={"promotion": True})
        result = self.blocked("market_ambiguous_promotion")
        self.assertEqual(result["ambiguous_promotion_rows"], [ambiguous])
        self.assertIn("market_promotion_present", result["reason_codes"])
        self.assertIn("market_not_rising", result["reason_codes"])

    def test_quote_and_mapping_missing_near_conflicting(self):
        self.fixture(quote=False, mapping=False)
        result = self.blocked("quote_missing")
        self.assertIn("mapping_missing", result["reason_codes"])
        self.quote({"grade": "B_NEAR", "order_unit": "piece", "ordered_quantity": 4})
        result = self.blocked("quote_near")
        self.assertIn("quote_unit_mismatch", result["reason_codes"])
        self.assertIn("quote_insufficient_quantity", result["reason_codes"])
        self.mapping()
        self.quote(identifier="another")
        self.mapping(identifier="other-map")
        result = self.blocked("quote_conflict")
        self.assertIn("mapping_conflict", result["reason_codes"])

    def test_quote_linked_revision_and_strict_amount(self):
        self.fixture(quote=False)
        prior = self.quote({"grade": "B_NEAR"})
        self.blocked("quote_near")
        current = self.quote(revision=2, previous=prior, fields={"amount_minor": 0})
        self.assertTrue(self.read()["preparation_eligible"])
        self.quote(revision=3, previous=current, fields={"amount_minor": True})
        self.invalid("cn_invalid_evidence")

    def test_invalid_mapping_revision(self):
        self.fixture(mapping=False)
        self.mapping({"mapped_sku_revision": "02"})
        self.invalid("cn_mapping_mismatch")

    def assert_supplier_lineage_mismatch(self, kind, **pins):
        self.fixture(**{kind: False})
        getattr(self, kind)(**pins)
        self.assertEqual(self.blocked("decision_lineage_mismatch")["state"], "BLOCKED")

    def test_quote_with_unrelated_decision(self):
        self.assert_supplier_lineage_mismatch("quote", decision_id="c" * 32)

    def test_quote_with_conflicting_parent(self):
        self.assert_supplier_lineage_mismatch("quote", parent_decision_id="c" * 32)

    def test_mapping_with_unrelated_decision(self):
        self.assert_supplier_lineage_mismatch("mapping", decision_id="c" * 32)

    def test_mapping_with_conflicting_parent(self):
        self.assert_supplier_lineage_mismatch("mapping", parent_decision_id="c" * 32)

    def test_rubric_child_can_reuse_ancestor_evidence(self):
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        self.assertTrue(self.read()["preparation_eligible"])

    def test_superseded_foreign_rule_cannot_supply_missing_ancestor(self):
        self.fixture(quote=False, rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "d" * 32})
        prior = self.quote(rule_version="cn-r2", decision_id="d" * 32, parent_decision_id="b" * 32)
        self.quote(revision=2, previous=prior, linked=(CUTOFF,))
        for window in ({}, {"now": NEXT, "cutoff": LATE}):
            with self.subTest(window=window):
                result = self.blocked("decision_lineage_mismatch", **window)
                self.assertEqual(result["state"], "BLOCKED")

    def test_superseded_same_rule_establishes_ancestor(self):
        self.fixture(quote=False, rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "d" * 32})
        prior = self.quote(decision_id="d" * 32, parent_decision_id="b" * 32)
        self.quote(revision=2, previous=prior, linked=(CUTOFF,))
        for window in ({}, {"now": NEXT, "cutoff": LATE}):
            with self.subTest(window=window):
                result = self.read(**window)
                self.assertEqual(result["state"], "READY_FOR_OFFLINE_TRIAL_REVIEW")
                self.assertTrue(result["preparation_eligible"])

    def test_superseded_foreign_rule_cannot_contradict_ancestor(self):
        self.fixture(quote=False, rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "d" * 32})
        foreign = self.quote(rule_version="cn-r2", decision_id="d" * 32, parent_decision_id="c" * 32)
        prior = self.quote(revision=2, previous=foreign, linked=(CUTOFF,),
                           decision_id="d" * 32, parent_decision_id="b" * 32)
        self.quote(revision=3, previous=prior, linked=(CUTOFF,))
        for window in ({}, {"now": NEXT, "cutoff": LATE}):
            with self.subTest(window=window):
                result = self.read(**window)
                self.assertEqual(result["state"], "READY_FOR_OFFLINE_TRIAL_REVIEW")
                self.assertTrue(result["preparation_eligible"])

    def assert_superseded_history(self, original, *evidence_fields):
        history = self.blocked("historical_evidence_superseded", now=NEXT, cutoff=LATE)
        self.assertEqual(history["state"], "BLOCKED")
        for field in evidence_fields:
            self.assertEqual(history[field], original[field])
        self.assertEqual(history["hit_gates"], original["hit_gates"])
        self.assertEqual(history["source_graph"]["sources"], original["source_graph"]["sources"])
        self.assertEqual(history["source_graph"]["cutoff"], LATE)
        self.assertEqual(history["source_graph"]["source_checkpoint"], self.store.checkpoint)
        self.assertNotIn("evidence_cutoff_repin_required", history["reason_codes"])

    def test_late_quote_successor_requires_repin(self):
        self.fixture(quote=False)
        original = self.quote()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.assertEqual(historical["supplier_quote"]["grade"], "A_SYNTHETIC_EXACT_SKU")
        near = {"grade": "B_NEAR"}
        late = self.quote(near, revision=2, previous=original, linked=(CUTOFF,),
                          observed=LATE, cutoff=LATE, received=NEXT, recorded=NEXT)
        self.assert_superseded_history(historical, "supplier_quote")
        pending = self.blocked("evidence_cutoff_repin_required", now=NEXT, cutoff=NEXT)
        self.assertEqual(pending["state"], "BLOCKED")
        self.assertIsNone(pending["supplier_quote"])
        self.assertIn(late, {row["source_byte_sha256"] for row in pending["source_graph"]["sources"]})
        self.quote(near, revision=3, previous=late, linked=(LATE,),
                   observed=LATE, cutoff=NEXT, received=NEXT, recorded=NEXT)
        screened = self.blocked("quote_near", now=NEXT, cutoff=NEXT)
        self.assertEqual(screened["state"], "BLOCKED")
        self.assertNotIn("evidence_cutoff_repin_required", screened["reason_codes"])
        self.assert_superseded_history(historical, "supplier_quote")

    def test_successor_recorded_after_historical_cutoff(self):
        self.fixture(quote=False)
        original = self.quote()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.quote({"grade": "B_NEAR"}, revision=2, previous=original, linked=(CUTOFF,),
                   observed=LATE, received=LATE, cutoff=NEXT, recorded=NEXT)
        self.assert_superseded_history(historical, "supplier_quote")
        self.blocked("quote_near", now=NEXT, cutoff=NEXT)

    def test_late_gate_successor_requires_repin_then_eliminates(self):
        gate = "ad_eligibility"
        original = self.fixture()[gate]
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.assertFalse(historical["red_line_gates"][gate]["hit"])
        hit = {"gate": gate, "hit": True}
        late = self.add("gate", gate, hit, revision=2, previous=original, linked=(CUTOFF,),
                        observed=LATE, cutoff=LATE, received=NEXT, recorded=NEXT)
        self.assert_superseded_history(historical, "red_line_gates")
        pending = self.blocked("evidence_cutoff_repin_required", now=NEXT, cutoff=NEXT)
        self.assertEqual(pending["state"], "BLOCKED")
        self.assertEqual(pending["hit_gates"], [])
        self.add("gate", gate, hit, revision=3, previous=late, linked=(LATE,),
                 observed=LATE, cutoff=NEXT, received=NEXT, recorded=NEXT)
        current = self.read(now=NEXT, cutoff=NEXT)
        self.assertFalse(current["preparation_eligible"])
        self.assertEqual(current["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(current["hit_gates"], [gate])
        self.assertNotIn("evidence_cutoff_repin_required", current["reason_codes"])
        self.assert_superseded_history(historical, "red_line_gates")

    def test_independent_gate_hit_blocks_historical_preparation(self):
        gate = "ad_eligibility"
        self.fixture()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.assertFalse(historical["red_line_gates"][gate]["hit"])
        self.add("gate", "independent", {"gate": gate, "hit": True}, revision=1,
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.read(now=NEXT, cutoff=NEXT)
        self.assertFalse(current["preparation_eligible"])
        self.assertEqual(current["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(current["hit_gates"], [gate])
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def assert_independent_counter_blocks_history(self, observed):
        self.fixture()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("counter", "independent", {"against": "ad_eligibility"}, revision=1,
                 observed=observed, received=observed, cutoff=observed, recorded=NEXT)
        current = self.blocked("counterevidence_unresolved", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_independent_counter_observed_before_historical_cutoff(self):
        self.assert_independent_counter_blocks_history(CUTOFF)

    def test_independent_counter_observed_after_historical_cutoff(self):
        self.assert_independent_counter_blocks_history(NEXT)

    def test_ancestor_gate_hit_blocks_child_historical_preparation(self):
        gate = "ad_eligibility"
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.assertFalse(historical["red_line_gates"][gate]["hit"])
        self.add("gate", "ancestor-hit", {"gate": gate, "hit": True},
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.read(now=NEXT, cutoff=NEXT)
        self.assertFalse(current["preparation_eligible"])
        self.assertEqual(current["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(current["hit_gates"], [gate])
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def assert_linked_decision_blocks_history(self, decision, parent, *, rubric_pins=None,
                                              competing_rubric=False, unrepinned=False,
                                              revise_parent=False):
        self.fixture(rubric_pins=rubric_pins)
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        gate_pins = dict(decision_id=decision * 32, parent_decision_id=parent * 32)
        window = dict(observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        gate_window = window | (dict(observed=LATE, cutoff=LATE) if unrepinned else {})
        hit = {"gate": "ad_eligibility", "hit": True}
        previous = self.add("gate", "linked-hit", hit, **gate_pins, **gate_window)
        if competing_rubric:
            self.add("rubric", "linked-rubric", {"score_floor": 20, "window_end": END.isoformat()},
                     **gate_pins, **window)
        reason = ("rubric_conflict" if competing_rubric else
                  "evidence_cutoff_repin_required" if unrepinned else "decision_lineage_mismatch")
        current = self.blocked(reason, now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        if revise_parent:
            self.add("gate", "linked-hit", hit, revision=2, previous=previous, linked=(NEXT,),
                     decision_id=decision * 32, **window)
            current = self.blocked("decision_lineage_mismatch", now=NEXT, cutoff=NEXT)
            self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "market_windows", "settled_unit_deltas",
                                       "supplier_quote", "seller_mapping", "dimension_ratings",
                                       "red_line_gates", "score", "score_floor")

    def test_linked_successor_gate_blocks_historical_preparation(self):
        self.assert_linked_decision_blocks_history("c", "b")

    def test_linked_successor_rubric_and_gate_block_historical_preparation(self):
        self.assert_linked_decision_blocks_history("c", "b", competing_rubric=True)

    def test_linked_child_gate_blocks_historical_preparation(self):
        self.assert_linked_decision_blocks_history(
            "d", "c", rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})

    def test_unrepinned_child_gate_blocks_historical_preparation(self):
        self.assert_linked_decision_blocks_history(
            "d", "c", rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32},
            unrepinned=True)

    def test_revised_child_parent_still_blocks_historical_preparation(self):
        self.assert_linked_decision_blocks_history(
            "d", "c", rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32},
            revise_parent=True)

    def test_ancestor_branch_gate_blocks_historical_preparation(self):
        self.assert_linked_decision_blocks_history(
            "d", "b", rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})

    def assert_conflicting_parent_hit(self, decision_id, parent_decision_id):
        gate = "ad_eligibility"
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("gate", "conflicting-parent", {"gate": gate, "hit": True},
                 decision_id=decision_id, parent_decision_id=parent_decision_id,
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.blocked("decision_lineage_mismatch", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(current["hit_gates"], [gate])
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_child_conflicting_parent_blocks_historical_preparation(self):
        self.assert_conflicting_parent_hit("c" * 32, None)

    def test_ancestor_conflicting_parent_blocks_historical_preparation(self):
        self.assert_conflicting_parent_hit("b" * 32, "c" * 32)

    def test_later_source_revision_does_not_hide_current_parent_conflict(self):
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        fields = dict(against="ad_eligibility", counter_byte_sha256="1" * 64,
                      assessment_byte_sha256="2" * 64, cleared=True)
        window = dict(observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        previous = self.add("resolution", "unused", fields, decision_id="c" * 32, **window)
        self.add("resolution", "unused", fields, revision=2, previous=previous, linked=(NEXT,),
                 decision_id="c" * 32, parent_decision_id="b" * 32, **window)
        self.add("gate", "other-decision", {"gate": "ad_eligibility", "hit": True},
                 decision_id="e" * 32, **window)
        current = self.blocked("decision_lineage_mismatch", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assertEqual(current["hit_gates"], [])
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_independent_late_resolution_requires_repin_before_preparation(self):
        self.fixture()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("resolution", "unused", {
            "against": "ad_eligibility", "counter_byte_sha256": "1" * 64,
            "assessment_byte_sha256": "2" * 64, "cleared": True,
        }, observed=LATE, received=NEXT, cutoff=LATE, recorded=NEXT)
        current = self.blocked("evidence_cutoff_repin_required", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_ancestor_counter_blocks_child_historical_preparation(self):
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("counter", "ancestor-counter", {"against": "ad_eligibility"},
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.blocked("counterevidence_unresolved", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_second_quote_blocks_historical_preparation(self):
        self.fixture()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.assertEqual(historical["supplier_quote"]["amount_minor"], 1200)
        self.quote({"amount_minor": 1300}, identifier="second",
                   observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.blocked("quote_conflict", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "red_line_gates", "supplier_quote")

    def test_second_resolution_reopens_pre_cutoff_counter(self):
        ratings = self.fixture()
        counter = self.add("counter", "counter", {"against": "review_risk"})
        data = dict(against="review_risk", counter_byte_sha256=counter,
                    assessment_byte_sha256=ratings["review_risk"], cleared=True)
        self.add("resolution", "resolution", data)
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("resolution", "second-resolution", data,
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        current = self.blocked("counterevidence_unresolved", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "dimension_ratings", "supplier_quote")

    def test_resolved_independent_counter_leaves_history_eligible(self):
        gate = "ad_eligibility"
        assessments = self.fixture()
        counter = self.add("counter", "independent", {"against": gate}, recorded=NEXT)
        self.add("resolution", "independent-resolution", {
            "against": gate, "counter_byte_sha256": counter,
            "assessment_byte_sha256": assessments[gate], "cleared": True,
        }, observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        self.assertTrue(self.read(now=NEXT, cutoff=LATE)["preparation_eligible"])
        self.assertTrue(self.read(now=NEXT, cutoff=NEXT)["preparation_eligible"])

    def test_unrelated_gate_hits_leave_history_eligible(self):
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        hit = {"gate": "ad_eligibility", "hit": True}
        window = dict(observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        self.add("gate", "other-decision", hit, decision_id="d" * 32, **window)
        self.add("gate", "other-rule", hit, rule_version="cn-r2", decision_id="c" * 32, **window)
        self.assertTrue(self.read(now=NEXT, cutoff=LATE)["preparation_eligible"])

    def test_foreign_rule_child_with_same_parent_id_leaves_history_eligible(self):
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "b" * 32})
        self.add("gate", "foreign-child", {"gate": "ad_eligibility", "hit": True},
                 rule_version="cn-r2", decision_id="d" * 32, parent_decision_id="c" * 32,
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT)
        history = self.read(now=NEXT, cutoff=LATE)
        self.assertTrue(history["preparation_eligible"])
        self.assertEqual(history["hit_gates"], [])

    def test_mixed_currency_and_seller_alias_rejected_at_intake(self):
        for kind, data in (("quote", {"currency": "PHP"}),
                           ("mapping", {"seller_product_id": "invented"}),
                           ("market", {"competitor_sku_id": "near"})):
            with self.subTest(kind=kind), self.assertRaises(source_helpers.SourceError) as caught:
                self.add(kind, "swapped", data)
            self.assertEqual(caught.exception.code, "source_payload_identity_mismatch")

    def test_red_line_overrides_missing_dimensions_and_counterevidence(self):
        self.fixture(skip_rating="hook", hit="ad_eligibility")
        self.add("counter", "counter", {"against": "ad_eligibility"})
        result = self.blocked("hook_missing")
        self.assertEqual(result["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["hit_gates"], ["ad_eligibility"])
        self.assertIn("counterevidence_unresolved", result["reason_codes"])

    def test_same_scope_rubrics_keep_red_line_and_unresolved_evidence(self):
        self.fixture(skip_rating="hook", hit="ad_eligibility")
        self.add("counter", "counter", {"against": "ad_eligibility"})
        self.add("rubric", "second-rubric", {"score_floor": 20, "window_end": END.isoformat()})

        result = self.blocked("rubric_conflict")
        self.assertIn("hook_missing", result["reason_codes"])
        self.assertIn("counterevidence_unresolved", result["reason_codes"])
        self.assertEqual(result["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["hit_gates"], ["ad_eligibility"])
        self.assertIsNone(result["score_floor"])

    def test_same_scope_rubrics_block_preparation_without_connected_hit(self):
        gate = "ad_eligibility"
        assessments = self.fixture()
        self.add("rubric", "second-rubric", {"score_floor": 20, "window_end": END.isoformat()})
        result = self.blocked("rubric_conflict")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.assertEqual(result["score"], 20)
        self.assertIsNone(result["score_floor"])

        counter = self.add("counter", "counter", {"against": gate})
        self.add("gate", "other-decision-hit", {"gate": gate, "hit": True}, decision_id="e" * 32)
        self.add("resolution", "other-decision-clearance", {
            "against": gate, "counter_byte_sha256": counter,
            "assessment_byte_sha256": assessments[gate], "cleared": True,
        }, decision_id="e" * 32)
        result = self.blocked("rubric_conflict")
        self.assertIn("counterevidence_unresolved", result["reason_codes"])
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.assertIsNone(result["score_floor"])

    def assert_same_scope_rubrics_at_expiry(self, second_expiry):
        gate = "ad_eligibility"
        fresh_expiry = "2026-12-21T08:00:00+08:00"
        self.fixture(skip_gate=gate)
        self.add("rubric", "second-rubric", {"score_floor": 20, "window_end": END.isoformat()},
                 expiry=second_expiry)
        self.add("gate", "connected-hit", {"gate": gate, "hit": True}, expiry=fresh_expiry)
        self.add("gate", "disconnected-hit", {"gate": "unstable_supply", "hit": True},
                 decision_id="e" * 32, expiry=fresh_expiry)

        result = self.blocked("rubric_conflict", now=EXPIRY)
        self.assertEqual(result["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["hit_gates"], [gate])
        self.assertIn("quote_stale", result["reason_codes"])
        self.assertNotIn("quote_missing", result["reason_codes"])
        self.assertIsNone(result["score_floor"])

    def test_expired_same_scope_rubrics_keep_diagnostics(self):
        self.assert_same_scope_rubrics_at_expiry(EXPIRY)

    def test_active_and_expired_same_scope_rubrics_keep_diagnostics(self):
        self.assert_same_scope_rubrics_at_expiry("2026-12-21T08:00:00+08:00")

    def assert_divergent_rubrics_block_diagnostics(self, other_scope):
        gate = "ad_eligibility"
        assessments = self.fixture(hit=gate)
        counter = self.add("counter", "counter", {"against": gate})
        self.add("rubric", "second-rubric", {"score_floor": 20, "window_end": END.isoformat()},
                 **other_scope)
        self.add("gate", "other-scope-hit", {"gate": "unstable_supply", "hit": True}, **other_scope)
        self.add("resolution", "other-scope-clearance", {
            "against": gate, "counter_byte_sha256": counter,
            "assessment_byte_sha256": assessments[gate], "cleared": True,
        }, **other_scope)

        result = self.blocked("rubric_conflict")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.assertEqual(result["red_line_gates"], {})
        self.assertEqual(result["dimension_ratings"], {})
        self.assertIsNone(result["supplier_quote"])
        self.assertIsNone(result["score_floor"])

    def test_duplicate_rubrics_with_different_rules_have_no_common_scope(self):
        self.assert_divergent_rubrics_block_diagnostics({"rule_version": "cn-r2"})

    def test_duplicate_rubrics_with_different_decisions_have_no_common_scope(self):
        self.assert_divergent_rubrics_block_diagnostics({"decision_id": "e" * 32})

    def test_duplicate_rubrics_with_different_parents_have_no_common_scope(self):
        self.assert_divergent_rubrics_block_diagnostics({"parent_decision_id": "e" * 32})

    def assert_late_rubric_conflict_blocks_history(self, **scope):
        self.fixture()
        historical = self.read(now=LATE, cutoff=LATE)
        self.assertTrue(historical["preparation_eligible"])
        self.add("rubric", "late-rubric", {"score_floor": 20, "window_end": END.isoformat()},
                 observed=NEXT, received=NEXT, cutoff=NEXT, recorded=NEXT, **scope)
        current = self.blocked("rubric_conflict", now=NEXT, cutoff=NEXT)
        self.assertEqual(current["state"], "BLOCKED")
        self.assert_superseded_history(historical, "market_windows", "settled_unit_deltas",
                                       "supplier_quote", "seller_mapping", "dimension_ratings",
                                       "red_line_gates", "score", "score_floor")

    def test_late_same_scope_rubric_blocks_historical_preparation(self):
        self.assert_late_rubric_conflict_blocks_history()

    def test_late_divergent_decision_rubric_blocks_historical_preparation(self):
        self.assert_late_rubric_conflict_blocks_history(decision_id="e" * 32)

    def test_late_divergent_rule_rubric_blocks_historical_preparation(self):
        self.assert_late_rubric_conflict_blocks_history(rule_version="cn-r2")

    def test_score_below_floor_and_missing_gate(self):
        self.fixture(score_floor=21, skip_gate="unstable_supply")
        result = self.blocked("score_below_floor")
        self.assertIn("unstable_supply_missing", result["reason_codes"])

    def test_independently_attributed_and_bounded_ratings(self):
        self.fixture(skip_rating="hook")
        ref = self.add("rating", "first", {"dimension": "hook", "rating": 1, "source_ref": "qianchuan"})
        self.blocked("rating_source_reused")
        second = self.add("rating", "first", {"dimension": "hook", "rating": 5},
                          revision=2, previous=ref)
        self.assertTrue(self.read()["preparation_eligible"])
        self.add("rating", "first", {"dimension": "hook", "rating": 6}, revision=3, previous=second)
        self.invalid("cn_invalid_evidence")

    def assert_invalid_hook_rating(self, rating):
        self.fixture(skip_rating="hook")
        self.add("rating", "hook", {"dimension": "hook", "rating": rating})
        self.invalid("cn_invalid_evidence")

    def test_invalid_boolean_rating(self):
        self.assert_invalid_hook_rating(True)

    def test_invalid_string_rating(self):
        self.assert_invalid_hook_rating("4")

    def test_invalid_zero_rating(self):
        self.assert_invalid_hook_rating(0)

    def test_minimum_integer_rating_reaches_scoring(self):
        self.fixture(skip_rating="hook")
        self.add("rating", "hook", {"dimension": "hook", "rating": 1})
        self.assertEqual(self.blocked("score_below_floor")["score"], 17)

    def test_maximum_integer_rating_reaches_scoring(self):
        self.fixture(skip_rating="hook")
        self.add("rating", "hook", {"dimension": "hook", "rating": 5})
        result = self.read()
        self.assertEqual(result["score"], 21)
        self.assertTrue(result["preparation_eligible"])

    def test_missing_or_invalid_floor_and_rule_version(self):
        self.add("gate", "unscoped-hit", {"gate": "ad_eligibility", "hit": True})
        result = self.blocked("rubric_missing")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.add("rubric", "rubric", {"score_floor": 26, "window_end": END.isoformat()})
        self.invalid("cn_invalid_evidence")

    def test_rule_version_mismatch(self):
        self.fixture(skip_rating="hook")
        self.add("rating", "hook", {"dimension": "hook", "rating": 4}, rule_version="cn-r2")
        self.blocked("rule_version_mismatch")

    def test_out_of_scope_gate_hits_and_clearance_cannot_affect_screening(self):
        gate = "ad_eligibility"
        assessments = self.fixture()
        counter = self.add("counter", "counter", {"against": gate})
        hit = {"gate": gate, "hit": True}
        self.add("gate", "other-rule", hit, rule_version="cn-r2")
        self.add("gate", "other-decision", hit, decision_id="d" * 32)
        self.add("resolution", "other-rule-clearance", {
            "against": gate, "counter_byte_sha256": counter,
            "assessment_byte_sha256": assessments[gate], "cleared": True,
        }, rule_version="cn-r2")
        result = self.blocked("counterevidence_unresolved")
        self.assertIn("rule_version_mismatch", result["reason_codes"])
        self.assertIn("decision_lineage_mismatch", result["reason_codes"])
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])

    def test_missing_parent_does_not_follow_foreign_rule_parent_edges(self):
        gate = "ad_eligibility"
        self.fixture(hit=gate, rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "d" * 32})
        self.quote(identifier="foreign-edge", rule_version="cn-r2",
                   decision_id="d" * 32, parent_decision_id="b" * 32)
        self.add("counter", "disconnected-counter", {"against": gate})

        result = self.blocked("decision_lineage_mismatch")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["hit_gates"], [])
        self.assertIsNone(result["supplier_quote"])
        self.assertIsNone(result["seller_mapping"])
        self.assertNotIn("counterevidence_unresolved", result["reason_codes"])

    def test_cycle_keeps_connected_hit_and_ignores_disconnected_clearance(self):
        gate = "ad_eligibility"
        self.fixture(rubric_pins={"decision_id": "c" * 32, "parent_decision_id": "d" * 32})
        hit = self.add("gate", "connected-hit", {"gate": gate, "hit": True},
                       decision_id="c" * 32, parent_decision_id="d" * 32)
        counter = self.add("counter", "connected-counter", {"against": gate},
                           decision_id="d" * 32, parent_decision_id="c" * 32)
        self.add("resolution", "disconnected-clearance", {
            "against": gate, "counter_byte_sha256": counter,
            "assessment_byte_sha256": hit, "cleared": True,
        })

        result = self.blocked("decision_lineage_mismatch")
        self.assertEqual(result["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["hit_gates"], [gate])
        self.assertTrue(result["red_line_gates"][gate]["hit"])
        self.assertIn("counterevidence_unresolved", result["reason_codes"])

    def test_ph_dimension_rejected(self):
        self.add("rating", "bad", {"dimension": "logistics", "rating": 4})
        self.invalid("cn_invalid_evidence")

    def test_unattributed_rating_rejected(self):
        self.add("rating", "bad", {"dimension": "hook", "rating": 4, "source_ref": ""})
        with self.assertRaises(cn.CNResearchError):
            self.read()

    def test_counterevidence_separate_later_or_equal_matching_resolution(self):
        ratings = self.fixture()
        counter = self.add("counter", "counter", {"against": "review_risk"})
        self.blocked("counterevidence_unresolved")
        data = dict(against="review_risk", counter_byte_sha256=counter,
                    assessment_byte_sha256=ratings["review_risk"], cleared=True)
        prior = self.add("resolution", "resolution", data, observed=OLD)
        self.blocked("counterevidence_unresolved")
        newer = self.add("resolution", "resolution", {**data, "source_ref": "counter"},
                         revision=2, previous=prior)
        self.blocked("counterevidence_unresolved")
        self.add("resolution", "resolution", data, revision=3, previous=newer)
        self.assertTrue(self.read()["preparation_eligible"])

    def test_claims_and_contradictory_flags(self):
        with self.assertRaises(identity_helpers.IdentityError) as caught:
            self.add("quote", "bad", {}, flags=identity_helpers.offline_flags() | {"execution_authorized": True})
        self.assertEqual(caught.exception.code, "contradictory_offline_flags")
        self.market(0, fields={"business_trend_confirmed": True})
        self.invalid("cn_invalid_fields")


def run(mode):
    global ROOT, cn, ATTRIBUTION
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == "1"
    ATTRIBUTION = mode != "attribution-disabled"
    zone = ZoneInfo("Asia/Shanghai")
    assert zone.key == "Asia/Shanghai"
    sys.addaudithook(audit)
    with TemporaryDirectory(prefix="a4cn-", dir="C:/tmp") as temp:
        ROOT = Path(temp).resolve(strict=True)
        assert len(str(ROOT)) <= 25
        print(f"DISPOSABLE_ROOT {ROOT}", flush=True)
        with traced(startup=True):
            import workflow_m3_cn_research as cn
        if mode == "normal":
            tests = unittest.defaultTestLoader.loadTestsFromTestCase(VerifyCN)
            result = unittest.TextTestRunner(verbosity=2).run(tests)
            if not result.wasSuccessful() or result.skipped:
                return 1
            entrypoints = {"<module>", "read_cn_research", "_workspace", "_inventory",
                           "_payload", "_market", "_supplier", "_screen"}
            assert entrypoints <= CALLS and not HITS, (CALLS, HITS)
            print(f"OPTION_A runtime_entrypoints={len(entrypoints)} runtime_hits=0")
        else:
            case = VerifyCN()
            try:
                case.setUp()
                original = cn._inventory

                def delegated(*args):
                    Path(__file__).read_bytes()
                    return original(*args)

                with patch.object(cn, "_inventory", delegated):
                    try:
                        case.read()
                    except AssertionError as error:
                        assert str(error) == "forbidden indirect open" and HITS == [str(error)]
                        print("OPTION_A seeded_indirect_open_denied=1")
                        return 0
                print("Indirect read missed when attribution was disabled", file=sys.stderr)
                return 1
            finally:
                case.doCleanups()
    assert not ROOT.exists()
    print("ISOLATION owned_root_absent=1")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.exit(run(sys.argv[1]))
    verify_inventory()
    for mode, code in (("normal", 0), ("seed", 0), ("attribution-disabled", 1)):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, mode],
                                capture_output=True, text=True, encoding="utf-8", timeout=240)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        if result.returncode != code:
            sys.exit(1)
        if mode == "attribution-disabled":
            assert "Indirect read missed" in result.stderr
            print("OPTION_A attribution_disabled_exit=1")
