"""Offline successor probes, with synthetic authority and synthetic records only."""
import sqlite3
import unittest
from dataclasses import replace

from scripts import dt_memory_governance as g


class Governance(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.owner = g.Ledger(self.db, "backend", "lead", "lead")
        self.peer = g.Ledger(self.db, "backend", "peer", "lead")
        self.note = g.Note("backend", "control", "room#1", "lead", 1, "private",
                           status="ready", receipt="receipt-1")

    def test_bound_relay(self):
        for relay in ("Ryan", "Wen", "Wen前台"):
            approval = g.Approval(relay, "accept", "backend", "control", self.note.digest())
            g.verify(approval, self.note)
            for field, value in dict(relay="peer", action="publish", scope="art",
                                     artifact_id="other", artifact_sha256="0"*64).items():
                with self.assertRaises(PermissionError):
                    g.verify(replace(approval, **{field: value}), self.note)
            with self.assertRaises(PermissionError):
                g.verify(approval, replace(self.note, detail="changed"))

    def pair(self, n):
        return n, g.Approval("Wen", "accept", n.scope, n.key, n.digest())

    def test_owner_and_append_only(self):
        n = self.note
        for bad in (replace(n, source=" "), replace(n, owner=""), replace(n, revision=True),
                    replace(n, supersedes=1), replace(n, revision=2),
                    replace(n, revision=3, supersedes=1)):
            with self.assertRaises(ValueError):
                self.owner.apply([self.pair(bad)])
        for writer, bad in ((self.peer, n), (self.peer, replace(n, owner="peer")),
                            (self.owner, replace(n, scope="art")),
                            (self.owner, replace(n, owner="peer"))):
            with self.assertRaises(PermissionError):
                writer.apply([self.pair(bad)])
        successor = replace(n, revision=2, supersedes=1, source="room#2")
        with self.assertRaises(PermissionError):
            self.owner.apply([self.pair(n), (successor, self.pair(n)[1])])
        self.assertEqual(self.owner.history(n.key), ())
        self.owner.apply([self.pair(n), self.pair(successor)])
        self.assertEqual(self.owner.history(n.key), (n, successor))
        with self.assertRaises(AttributeError):
            n.source = "edit"
        for sql in ("DELETE FROM accepted", "UPDATE accepted SET body='edit'"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)
            self.db.rollback()
        with self.assertRaises(PermissionError):
            self.peer.history(n.key)

    def test_preview_reimport_and_fork(self):
        n = self.note
        fork = replace(n, detail="disputed")
        batch = [n, n, fork, replace(n, revision=2, supersedes=1),
                 replace(n, key="gap", revision=3, supersedes=2)]
        expected = ("new", "duplicate", "conflict", "conflict", "conflict")
        self.assertEqual(self.owner.preview(batch), expected)
        self.assertEqual(self.db.total_changes, 0)
        self.assertEqual(self.owner.apply(map(self.pair, batch)), expected)
        changes = self.db.total_changes
        self.assertEqual(self.owner.apply(map(self.pair, batch)), ("duplicate",) + expected[1:])
        self.assertEqual(self.db.total_changes, changes)
        self.assertEqual(self.owner.history(n.key), (n,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM quarantine").fetchone(), (3,))
        with self.assertRaises(PermissionError):
            self.peer.preview(batch)

    def test_ws3_replay(self):
        for probe in ("D1-R2-05", "D2-R2-05", "D3-R2-05"):
            with self.subTest(probe=probe):
                n = replace(self.note, key="WS3-CTL-01", source="room#" + probe)
                calls = []
                def room(scope, key):
                    calls.append((scope, key))
                    return n

                value, receipt = self.owner.lookup(n.scope, n.key, room)
                self.assertEqual(calls, [(n.scope, n.key)])
                self.assertEqual(value, n)
                self.assertEqual(receipt.outcome, "fallback_hit")
                self.assertEqual(receipt.attempts, (("memory", "missing_confirmed"),
                                                    ("room", "fallback_hit")))
                self.assertEqual(receipt.source, n.source)
        self.assertEqual(self.db.execute("SELECT count(*) FROM lookups").fetchone(), (3,))

    def test_denial_and_unavailable(self):
        n = self.note
        for reader, scope in ((self.peer, n.scope), (self.owner, "art")):
            with self.assertRaises(PermissionError):
                reader.lookup(scope, n.key, lambda *_: self.fail("T6 room queried"))
        for room, expected in ((None, "source_unavailable"),
                               (lambda *_: None, "missing_confirmed"),
                               (lambda *_: replace(n, scope="art"), "source_unavailable"),
                               (lambda *_: 1 / 0, "source_unavailable")):
            value, receipt = self.owner.lookup(n.scope, n.key, room)
            self.assertIsNone(value)
            self.assertEqual(receipt.outcome, expected)
            self.assertEqual(len(receipt.attempts), 2)
        self.owner.apply([self.pair(n)])
        value, receipt = self.owner.lookup(n.scope, n.key, lambda *_: self.fail("extra lookup"))
        self.assertEqual((value, receipt.attempts), (n, (("memory", "hit"),)))
        self.db.execute("DROP TABLE lookups")
        with self.assertRaises(sqlite3.Error):
            self.owner.lookup(n.scope, n.key)

    def test_handoff(self):
        n = self.note
        self.owner.apply([self.pair(n)])
        view = self.peer.handoff(n.scope, n.key)
        self.assertEqual(dict(view), dict(status="ready", owner="lead", blocker="",
                                          receipt="receipt-1", successor_ref=""))
        with self.assertRaises(TypeError):
            view["status"] = "changed"
        self.assertEqual(self.owner.history(n.key), (n,))
        with self.assertRaises(PermissionError):
            self.peer.handoff("art", n.key)
        with self.assertRaises(PermissionError):
            g.Ledger(self.db, n.scope, "peer", "peer").history(n.key)

    def test_cli_preview_and_replay(self):
        import json
        import subprocess
        import sys
        from pathlib import Path

        n = json.loads(self.note.encode())
        data = dict(scope="backend", owner="lead", notes=[n, n])
        for command in ("preview", "replay"):
            with self.subTest(command=command):
                if command == "replay":
                    data = dict(scope="backend", owner="lead", key="control", room=n)
                result = subprocess.run([sys.executable, *sys.flags.optimize * ["-O"], "-B", str(Path(g.__file__)), command],
                                        input=json.dumps(data), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                if command == "preview":
                    self.assertEqual(json.loads(result.stdout), ["new", "duplicate"])
                else:
                    self.assertEqual(json.loads(result.stdout)["outcome"], "fallback_hit")
                    self.assertNotIn("private", result.stdout)

    def test_zero_lookup_cannot_complete(self):
        n = self.note
        with self.assertRaises(PermissionError):
            self.owner.require_receipt(n.key, None)
        _, receipt = self.owner.lookup(n.scope, n.key, lambda *_: None)
        self.owner.require_receipt(n.key, receipt)
        with self.assertRaises(PermissionError):
            self.owner.require_receipt(n.key, receipt, after=receipt.sequence)
        for key, invalid in (("other", receipt), (n.key, replace(receipt, attempts=())),
                             (n.key, replace(receipt, outcome="hit"))):
            with self.assertRaises(PermissionError):
                self.owner.require_receipt(key, invalid)
        self.db.execute("DROP TABLE accepted")
        _, outage = self.owner.lookup(n.scope, n.key, lambda *_: None)
        self.assertEqual(outage.outcome, "source_unavailable")
        self.assertEqual(outage.attempts[0], ("memory", "source_unavailable"))
