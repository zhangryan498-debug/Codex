"""Synthetic offline P1 checks."""
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from scripts import dt_memory_governance as g


def approval(n, action="accept"):
    return g.Approval("Wen", action, n.scope, n.key, n.digest())


class Recovery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "ledger.db"
        self.n = g.Note("be", "A", "room#1", "lead", 1, "old old old legacy")
        self.new = replace(self.n, revision=2, supersedes=1, detail="new current", source="room#2")
        self.open_db()

    def open_db(self):
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.l = g.Ledger(self.db, "be", "lead", "lead")
        self.peer = g.Ledger(self.db, "be", "peer", "lead")

    def test_index(self):
        self.l.apply([(n, approval(n)) for n in (self.n, self.new)])
        aliases = {"A": ("交接记录", "Transfer")}
        for q in ("交接", "TRANSFER", "current", "A"):
            self.assertEqual(self.l.search("be", q, aliases), (self.new,))
        self.assertEqual(self.l.search("be", "legacy"), ())
        self.assertEqual(self.l.search("be", "transfer old", aliases, audit=True),
                         (self.new, self.n))
        self.assertEqual(self.l.lookup("be", "A")[0], self.new)
        for ledger, scope in ((self.peer, "be"), (self.l, "art")):
            with self.assertRaises(PermissionError):
                ledger.search(scope, "legacy", audit=True)

    def test_replay_across_ack(self):
        for n in (self.n, self.new, self.n):
            self.l.enqueue(n, approval(n))
        self.db.execute("""CREATE TEMP TRIGGER interrupt BEFORE UPDATE OF ack ON inbox
            BEGIN SELECT RAISE(ABORT, 'before ack'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "before ack"):
            self.l.drain()
        self.db.close()
        self.open_db()
        self.assertEqual(self.l.history("A"), ())
        self.assertEqual(self.l.drain(), ("new", "new"))
        self.db.close()  # committed, response lost
        self.open_db()
        self.l.enqueue(self.n, approval(self.n))
        self.assertEqual(self.l.drain(), ())
        self.assertEqual(self.l.history("A"), (self.n, self.new))
        self.assertEqual(self.db.execute("SELECT ack FROM inbox").fetchall(), [("new",)] * 2)

    def test_stage_during_fallback_suppresses_hit(self):
        def room(scope, key):
            self.l.stage(self.n)
            return self.n

        value, receipt = self.l.lookup("be", "A", room)
        self.assertEqual(self.l.pending(), (self.n,))
        self.assertIsNone(value)
        self.assertEqual(receipt.outcome, "suppressed")
        self.assertIsNone(receipt.source)
        self.assertNotIn(("room", "fallback_hit"), receipt.attempts)
        self.l.require_receipt("A", receipt)

    def test_acceptance_during_fallback_wins(self):
        def room(scope, key):
            self.l.apply([(n, approval(n)) for n in (self.n, self.new)])
            return self.n

        value, receipt = self.l.lookup("be", "A", room)
        self.assertEqual(value, self.new)
        self.assertEqual(receipt.outcome, "hit")
        self.assertEqual(receipt.source, self.new.source)
        self.assertNotIn(("room", "fallback_hit"), receipt.attempts)

    def test_review(self):
        n = self.n
        self.l.stage(n)
        self.l.review(n, "Later")
        self.assertEqual(self.l.pending(), (n,))
        self.assertIsNone(self.l.lookup("be", "A", lambda *_: n)[0])
        self.assertEqual(self.l.search("be", "legacy", audit=True), ())
        self.l.review(n, "Keep", approval(n))
        self.assertEqual(self.l.lookup("be", "A")[0], n)
        draft = replace(self.new, detail="draft")
        self.l.stage(draft)
        with self.assertRaises(PermissionError):
            self.l.review(draft, "Edit", approval(draft), detail=self.new.detail)
        self.assertEqual(self.l.pending(), (draft,))
        self.l.review(draft, "Edit", approval(self.new), detail=self.new.detail)
        self.assertEqual(self.l.lookup("be", "A")[0], self.new)
        with self.assertRaises(PermissionError):
            self.l.review(self.new, "Forget", approval(self.new))
        self.l.review(self.new, "Forget", approval(self.new, "forget"))
        self.db.close()
        self.open_db()
        self.assertIsNone(self.l.lookup("be", "A", lambda *_: self.new)[0])
        self.assertIsNone(self.peer.handoff("be", "A"))
        self.assertEqual(self.l.search("be", "current"), ())
        self.assertEqual(self.l.history("A"), (n, self.new))
        self.assertEqual(self.l.pending(), ())

    def test_pending_forget_and_owner(self):
        self.l.stage(self.n)
        with self.assertRaises(PermissionError):
            self.peer.pending()
        with self.assertRaises(PermissionError):
            self.peer.drain()
        self.l.review(self.n, "Forget", approval(self.n, "forget"))
        self.assertEqual(self.l.pending(), ())
        self.assertEqual(self.l.history("A"), ())
        self.assertIsNone(self.l.lookup("be", "A", lambda *_: self.n)[0])

    def test_rotation(self):
        state = g.Compaction("restore", "PR-1", "a"*64, ("hold publish", "hold release"),
                             "lead", "review", ("check receipt", "复核"))
        self.l.compact("task", state)
        self.db.close()
        self.open_db()
        self.assertEqual(self.l.reconstruct("be", "task"), state)
        with self.assertRaises(PermissionError):
            self.peer.reconstruct("be", "task")
        with self.assertRaises(PermissionError):
            self.l.reconstruct("art", "task")
        with self.assertRaises(ValueError):
            self.l.compact("task", replace(state, artifact_sha="bad"))

    def test_retired_head_never_falls_back(self):
        for status in ("obsolete", "superseded"):
            n = replace(self.n, key=status, status=status)
            self.l.apply([(n, approval(n))])
            self.assertIsNone(self.l.lookup("be", status, lambda *_: n)[0])
            self.assertEqual(self.l.search("be", "legacy"), ())

    def test_queue_and_staging_are_exclusive(self):
        self.l.stage(self.n)
        with self.assertRaises(PermissionError):
            self.l.enqueue(self.n, approval(self.n))
        other = replace(self.n, key="other")
        self.l.enqueue(other, approval(other))
        with self.assertRaises(ValueError):
            self.l.stage(other)
        self.assertEqual(self.l.drain(), ("new",))

    def test_durability_policy(self):
        self.l.enqueue(self.n, approval(self.n))
        self.db.execute("PRAGMA synchronous=OFF")
        with self.assertRaises(ValueError):
            self.l.drain()
        self.assertEqual(self.l.history("A"), ())
