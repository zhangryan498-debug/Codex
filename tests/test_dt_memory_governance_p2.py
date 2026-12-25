"""Offline P2 checks with a fixed bilingual corpus."""
import json
import sqlite3
import unittest
from dataclasses import asdict, replace

from scripts import dt_memory_governance as g


def approval(n, action="accept"):
    return g.Approval("Wen", action, n.scope, n.key, n.digest())


class Governance(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.l = g.Ledger(db, "be", "lead", "lead")
        self.peer = g.Ledger(db, "be", "peer", "lead")
        self.old = g.Note("be", "A", "room#1", "lead", 1, "撤销订单 cancel purchase",
                          receipt="receipt#1", successor_ref="thread#2",
                          predecessor="thread#1", category="ops")
        self.current = replace(self.old, revision=2, supersedes=1, source="room#2",
                               detail="取消订单", receipt="receipt#2",
                               predecessor="thread#2", successor_ref="thread#3")
        self.en = g.Note("be", "B", "room#3", "lead", 1, "order cancellation")
        self.other = replace(self.en, key="C", detail="inventory counts 库存盘点")
        self.gone = replace(self.en, key="D", detail=self.old.detail)
        self.notes = (self.old, self.current, self.en, self.other, self.gone)
        self.l.apply([(n, approval(n)) for n in self.notes])
        self.l.review(self.gone, "Forget", approval(self.gone, "forget"))
        foreign = replace(self.old, scope="art", receipt="private")
        g.Ledger(db, "art", "lead", "lead").apply([(foreign, approval(foreign))])

    def test_legacy_bytes_and_bound_metadata(self):
        legacy = asdict(self.en)
        for field in ("category", "predecessor"):
            del legacy[field]
            with self.assertRaises(PermissionError):
                g.verify(approval(self.old), replace(self.old, **{field: "changed"}))
        self.assertEqual(self.en.encode(), json.dumps(legacy, sort_keys=True, separators=(",", ":")))

    def test_handoff_history(self):
        query = self.l.handoff_history
        rows = query("be", task="A", owner="lead", predecessor="thread#1")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["successor_ref"], rows[0]["receipt"]), ("thread#2", "receipt#1"))
        self.assertNotIn("detail", rows[0])
        self.assertEqual([r["receipt"] for r in query("be")], ["receipt#1", "receipt#2"])
        for filters in (dict(owner="peer"), dict(task="B"), dict(predecessor="unknown")):
            self.assertEqual(query("be", **filters), ())

    def test_paraphrase_recall_at_one(self):
        target = replace(self.en, key="Y", detail="办理退款")
        distractor = replace(self.en, key="X", detail="请款退回")
        self.l.apply([(n, approval(n)) for n in (target, distractor)])
        probes = [("申请退款", target), ("撤销订单", self.current), ("取消订单", self.current),
                  ("cancel purchase", self.en), ("order cancellation", self.en)]
        hits = []
        for semantic in (False, True):
            correct = []
            for query, expected in probes:
                found = self.l.search("be", query, semantic=semantic)
                if not semantic:
                    self.assertEqual(found, self.l.search("be", query))
                self.assertTrue(set(found) <= {self.current, self.en, self.other, target, distractor})
                correct.append(found[:1] == (expected,))
            self.assertEqual(correct, [semantic, True, True, semantic, True])
            hits.append(sum(correct))
        self.assertEqual(hits, [3, 5])
        self.assertEqual(hits[1], len(probes))
        with self.assertRaises(ValueError):
            self.l.search("be", "purchase", semantic="false")

    def test_admin(self):
        query = self.l.admin_search
        long = replace(self.en, key="E", detail="x" * 50000 + "交接完成")
        self.l.apply([(long, approval(long))])
        self.assertEqual(query("be", "交接"), (("current", long),))
        self.assertEqual(query("be", "转交", {"E": ("转交",)}), (("current", long),))
        self.assertEqual(query("be", "订单", category="ops", owner="lead", source="room#2"),
                         (("current", self.current),))
        for filters in (dict(category="bad"), dict(source="bad"), dict(owner="bad")):
            self.assertFalse(query("be", **filters))
        for state, note in (("superseded", self.old), ("forgotten", self.gone)):
            self.assertEqual(query("be", supersession_state=state), ((state, note),))
        self.assertEqual(len(query("be", supersession_state="all")), 6)
        with self.assertRaises(ValueError):
            query("be", supersession_state="stale")

    def test_usage(self):
        draft = replace(self.en, key="pending")
        fork = replace(self.en, detail="conflict")
        self.l.stage(draft)
        self.l.apply([(fork, approval(fork))])
        snap = g.Compaction("goal", "A", "a"*40, (), "lead", "next", ())
        self.l.compact("A", snap)
        size = sum(len(n.encode()) for n in (*self.notes, draft, fork, self.gone))
        size += len(json.dumps(asdict(snap)))
        active = sum(len(n.encode()) for n in (self.current, self.en, self.other))
        expected = dict(active=3, superseded=1, forgotten=1, pending=1, quarantined=1,
                        handoff=2, compaction=1, body_bytes=size,
                        estimated_context_tokens=(active+3)//4, cost="unknown")
        self.assertEqual(self.l.usage("be"), expected)
        self.assertEqual(self.l.usage("be"), expected)

    def test_retention_after_restore(self):
        draft = replace(self.en, key="draft")
        self.l.stage(draft)
        self.l.review(draft, "Forget", approval(draft, "forget"))
        restored = replace(self.gone, revision=2, supersedes=1, detail="restored")
        self.l.apply([(restored, approval(restored))])
        self.assertEqual(self.l.usage("be")["forgotten"], 2)
        self.assertEqual(self.l.admin_search("be", source="room#1"), ())
        self.assertEqual(self.l.admin_search("be", "restored"), (("current", restored),))
        self.assertEqual(self.l.search("be", "draft", semantic=True), ())

    def test_search_requires_boolean_flags(self):
        for invalid in ("false", 1, 0, None):
            for enabled in (False, True):
                for flags in (dict(audit=invalid, semantic=enabled),
                              dict(audit=enabled, semantic=invalid)):
                    with self.subTest(**flags), self.assertRaises(ValueError):
                        self.l.search("be", "purchase", **flags)

    def test_empty_and_explicit_audit(self):
        empty = g.Ledger(self.l.db, "empty", "lead", "lead")
        self.assertEqual(empty.usage("empty")["body_bytes"], 0)
        self.assertEqual(empty.search("empty", "cancel", semantic=True), ())
        found = self.l.search("be", "purchase cancellation", semantic=True, audit=True)
        self.assertEqual(found[0], self.en)
        self.assertIn(self.old, found)
        self.assertIn(self.gone, found)

    def test_scope_and_owner(self):
        for ledger, scope in ((self.peer, "be"), (self.l, "art")):
            for method in (ledger.handoff_history, ledger.admin_search, ledger.usage):
                with self.assertRaises(PermissionError):
                    method(scope)
            with self.assertRaises(PermissionError):
                ledger.search(scope, "purchase", semantic=True)
