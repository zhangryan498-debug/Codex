"""Offline c3 ledger. Only the trusted host supplies identity, policy and approvals."""
import json
import sqlite3
from types import MappingProxyType
from dataclasses import asdict, dataclass, fields
from hashlib import sha256


@dataclass(frozen=True, slots=True)
class Note:
    scope: str
    key: str
    source: str
    owner: str
    revision: int
    detail: str
    supersedes: int | None = None
    status: str = ""
    blocker: str = ""
    receipt: str = ""
    successor_ref: str = ""

    def encode(self):
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    def digest(self):
        return sha256(self.encode().encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True)
class Approval:
    relay: str
    action: str
    scope: str
    artifact_id: str
    artifact_sha256: str


def verify(approval, note):
    if (type(approval) is not Approval or approval.relay not in ("Ryan", "Wen", "Wen前台")
            or approval != Approval(approval.relay, "accept", note.scope, note.key, note.digest())):
        raise PermissionError("approval mismatch")


@dataclass(frozen=True, slots=True)
class Ledger:
    db: sqlite3.Connection
    scope: str
    actor: str
    owner: str

    def __post_init__(self):
        if not all(type(s) is str and s.strip() for s in (self.scope, self.actor, self.owner)):
            raise ValueError("missing policy")
        if getattr(self.db, "autocommit", -1) != -1:
            raise ValueError("use sqlite3 default transaction control")
        self.db.execute("PRAGMA recursive_triggers=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS accepted(
            scope TEXT, key TEXT, revision INTEGER, body TEXT, relay TEXT,
            PRIMARY KEY(scope,key,revision))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS quarantine(
            scope TEXT, key TEXT, digest TEXT, body TEXT, PRIMARY KEY(scope,key,digest))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS lookups(
            scope TEXT, actor TEXT, key TEXT, attempts TEXT, outcome TEXT, source TEXT,
            revision INTEGER, projection INTEGER, recorded TEXT DEFAULT CURRENT_TIMESTAMP)""")
        for op in ("DELETE", "UPDATE"):
            self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{op}
                BEFORE {op} ON accepted BEGIN SELECT RAISE(ABORT,'immutable'); END""")

    def _require_owner(self):
        if self.actor != self.owner:
            raise PermissionError("owner only")

    def history(self, key):
        self._require_owner()
        return self._history(key)

    def _history(self, key):
        rows = self.db.execute("""SELECT body FROM accepted WHERE scope=? AND key=?
                                  ORDER BY revision""", (self.scope, key))
        chain = tuple(Note(**json.loads(body)) for body, in rows)
        for note in chain:
            self._validate(note)
        return chain

    def _validate(self, note):
        if type(note) is not Note:
            raise ValueError("invalid note")
        for field in fields(note):
            if field.name in ("revision", "supersedes"):
                continue
            value = getattr(note, field.name)
            if type(value) is not str or (field.default != "" and not value.strip()):
                raise ValueError(field.name)
        r, prev = note.revision, note.supersedes
        if (type(r) is not int or r < 1 or
                (prev is not None and type(prev) is not int) or
                prev != (r - 1 if r > 1 else None)):
            raise ValueError("invalid revision link")
        if note.scope != self.scope or note.owner != self.owner:
            raise PermissionError("wrong scope or owner")

    def preview(self, notes):
        self._require_owner()
        histories, disputed, result = {}, set(), []
        for note in notes:
            self._validate(note)
            if note.key not in histories:
                histories[note.key] = list(self.history(note.key))
            chain = histories[note.key]
            if note.revision <= len(chain) and chain[note.revision - 1] == note:
                result.append("duplicate")
            elif note.key in disputed or note.revision != len(chain) + 1:
                disputed.add(note.key)
                result.append("conflict")
            else:
                chain.append(note)
                result.append("new")
        return tuple(result)

    def apply(self, pairs):
        self._require_owner()
        batch = tuple(pairs)
        if self.db.in_transaction:
            raise RuntimeError("dedicated idle connection required")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            plan = self.preview(n for n, _ in batch)
            for outcome, (note, approval) in zip(plan, batch):
                verify(approval, note)
                if outcome == "new":
                    self.db.execute("INSERT INTO accepted VALUES (?,?,?,?,?)",
                                    (self.scope, note.key, note.revision, note.encode(), approval.relay))
                elif outcome == "conflict":
                    self.db.execute("INSERT OR IGNORE INTO quarantine VALUES (?,?,?,?)",
                                    (self.scope, note.key, note.digest(), note.encode()))
            return plan

    def lookup(self, scope, key, room=None):
        self._require_owner()
        return self._read(scope, key, room)

    def require_receipt(self, key, receipt, *, after=0):
        """Check a recall submission against the ledger after a host checkpoint."""
        self._require_owner()
        if type(receipt) is not Receipt or not receipt.attempts:
            raise PermissionError("lookup required")
        evidence = self.db.execute("""SELECT attempts,outcome,source FROM lookups
            WHERE rowid=? AND rowid>? AND scope=? AND actor=? AND key=? AND projection=0""",
            (receipt.sequence, after, self.scope, self.actor, key)).fetchone()
        if evidence != (json.dumps(receipt.attempts), receipt.outcome, receipt.source):
            raise PermissionError("unverified receipt")

    def handoff(self, scope, key):
        note, _ = self._read(scope, key, None, projection=True)
        if note is None:
            return None
        return MappingProxyType({name: getattr(note, name) for name in
                                 ("status", "owner", "blocker", "receipt", "successor_ref")})

    def _read(self, scope, key, room, projection=False):
        if self.db.in_transaction:
            raise RuntimeError("dedicated idle connection required")
        if type(key) is not str or not key.strip():
            raise ValueError("invalid key")
        if scope != self.scope:
            raise PermissionError("scope denied")
        try:
            chain = self._history(key)
            value = chain[-1] if chain else None
            attempts = [("memory", "hit" if value else "missing_confirmed")]
        except (sqlite3.Error, TypeError, ValueError):
            value = None
            attempts = [("memory", "source_unavailable")]
        if not value and not projection:
            try:
                if room is None:
                    raise OSError("no authorized room adapter")
                candidate = room(scope, key)
                if candidate is not None:
                    self._validate(candidate)
                    if candidate.key != key:
                        raise ValueError("wrong key")
                    value = candidate
                attempts.append(("room", "fallback_hit" if value else "missing_confirmed"))
            except Exception:
                # A broken adapter cannot certify absence. Never log its exception text.
                attempts.append(("room", "source_unavailable"))
        outcome = attempts[-1][1]
        if value is None and attempts[0][1] == "source_unavailable":
            outcome = "source_unavailable"
        source = value.source if value else None
        with self.db:
            row = self.db.execute("""INSERT INTO lookups
                (scope,actor,key,attempts,outcome,source,revision,projection) VALUES (?,?,?,?,?,?,?,?)""",
                (scope, self.actor, key, json.dumps(attempts), outcome, source,
                 value.revision if value else None, projection))
        receipt = Receipt(row.lastrowid, tuple(attempts), outcome, source)
        if not projection:
            self.require_receipt(key, receipt)
        return value, receipt


@dataclass(frozen=True, slots=True)
class Receipt:
    sequence: int
    attempts: tuple
    outcome: str
    source: str | None


def main():
    """Run synthetic probes only. No filesystem or live approval inputs."""
    import argparse
    import sys
    from contextlib import closing

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("command", choices=("preview", "replay"))
    args = parser.parse_args()
    try:
        data = json.load(sys.stdin.buffer)
        with closing(sqlite3.connect(":memory:")) as db:
            ledger = Ledger(db, data["scope"], data["owner"], data["owner"])
            if args.command == "preview":
                result = ledger.preview(Note(**item) for item in data["notes"])
            else:
                room = None
                if "room" in data:
                    candidate = None if data["room"] is None else Note(**data["room"])

                    def room(scope, key):
                        return candidate

                _, receipt = ledger.lookup(data["scope"], data["key"], room)
                result = asdict(receipt)
        print(json.dumps(result))
    except (KeyError, TypeError, ValueError, sqlite3.Error, PermissionError):
        parser.error("invalid or unauthorized fixture")


if __name__ == "__main__":
    main()
