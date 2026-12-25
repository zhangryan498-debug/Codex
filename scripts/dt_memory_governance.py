"""Offline c3 ledger. Only the trusted host supplies identity, policy and approvals."""
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import contextmanager
from math import log1p, sqrt
from unicodedata import normalize
from types import MappingProxyType
from dataclasses import asdict, dataclass, fields, replace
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
    category: str = ""
    predecessor: str = ""

    def encode(self):
        data = asdict(self)
        for field in ("category", "predecessor"):
            if data[field] == "":
                del data[field]
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    def digest(self):
        return sha256(self.encode().encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True)
class Approval:
    relay: str
    action: str
    scope: str
    artifact_id: str
    artifact_sha256: str


@dataclass(frozen=True, slots=True)
class Compaction:
    objective: str
    artifact_id: str
    artifact_sha: str
    holds: tuple[str, ...]
    owner: str
    next_dependency: str
    unresolved: tuple[str, ...]

    def __post_init__(self):
        if type(self.holds) is not tuple or type(self.unresolved) is not tuple:
            raise ValueError("expected lists of holds and work")
        values = (self.objective, self.artifact_id, self.artifact_sha, self.owner,
                  self.next_dependency, *self.holds, *self.unresolved)
        if not all(type(x) is str and x.strip() for x in values) or not re.fullmatch(
                r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", self.artifact_sha):
            raise ValueError("invalid compaction")


def _tokens(text):
    for word in re.findall(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+",
                           normalize("NFKC", text).casefold()):
        yield word


def _text(note, aliases):
    names = (aliases or {}).get(note.key, ())
    if isinstance(names, str):
        names = (names,)
    return " ".join((note.key, note.detail, *names))


def _features(text):
    counts = Counter()
    for token in _tokens(text):
        if len(token) < 3:
            counts[token] += 1
        else:
            counts.update(token[i:i+3] for i in range(len(token)-2))
    for run in re.findall(r"[\u3400-\u9fff]+", normalize("NFKC", text)):
        for i in range(len(run)-1):
            counts[run[i:i+2]] += 2
    return counts


def _cosine(query, documents):
    """Local subword TF-IDF. Compute document frequencies only over eligible notes."""
    vectors = {n: _features(text) for n, text in documents.items()}
    df = Counter(t for vector in vectors.values() for t in vector)

    def unit(counts):
        weights = {t: count * log1p(len(vectors) / (1 + df[t]))
                   for t, count in counts.items()}
        norm = sqrt(sum(x*x for x in weights.values())) or 1
        return {t: w / norm for t, w in weights.items()}

    target = unit(_features(query))
    scores = {}
    for note, vector in vectors.items():
        score = sum(target.get(t, 0) * w for t, w in unit(vector).items())
        if score > 0:
            scores[note] = score
    return scores


def verify(approval, note):
    _verify_action(approval, note, "accept")


def _verify_action(approval, note, action):
    if (type(approval) is not Approval or approval.relay not in ("Ryan", "Wen", "Wen前台")
            or approval != Approval(approval.relay, action, note.scope, note.key, note.digest())):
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
        self.db.execute("""CREATE TABLE IF NOT EXISTS inbox(
            seq INTEGER PRIMARY KEY, scope TEXT, digest TEXT, body TEXT, relay TEXT,
            ack TEXT, UNIQUE(scope,digest))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS reviews(
            seq INTEGER PRIMARY KEY, scope TEXT, key TEXT, digest TEXT, body TEXT,
            decision TEXT, result TEXT, relay TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS snapshots(
            seq INTEGER PRIMARY KEY, scope TEXT, task TEXT, body TEXT)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS review_digest ON reviews(scope,digest,seq)")
        self.db.execute("CREATE INDEX IF NOT EXISTS review_key ON reviews(scope,key)")
        self.db.execute("CREATE INDEX IF NOT EXISTS snapshot_task ON snapshots(scope,task,seq)")
        for op in ("DELETE", "UPDATE"):
            self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{op}
                BEFORE {op} ON accepted BEGIN SELECT RAISE(ABORT,'immutable'); END""")
            for table in ("reviews", "snapshots"):
                self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{table}_{op}
                    BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'immutable'); END""")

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
        with self._transaction():
            return self._apply(tuple(pairs))

    def _apply(self, batch):
        plan = self.preview(n for n, _ in batch)
        for outcome, (note, approval) in zip(plan, batch):
            verify(approval, note)
            if outcome == "new":
                if self._decision(note) in ("Later", "Forget", "Edit"):
                    raise PermissionError("candidate requires review or was retired")
                self.db.execute("INSERT INTO accepted VALUES (?,?,?,?,?)",
                                (self.scope, note.key, note.revision, note.encode(), approval.relay))
            elif outcome == "conflict":
                self.db.execute("INSERT OR IGNORE INTO quarantine VALUES (?,?,?,?)",
                                (self.scope, note.key, note.digest(), note.encode()))
        return plan

    @contextmanager
    def _transaction(self):
        self._require_owner()
        if self.db.in_transaction:
            raise RuntimeError("dedicated idle connection required")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def enqueue(self, note, approval):
        """Persist an approved intent before delivery. Digest is the retry key."""
        with self._transaction():
            self._validate(note)
            verify(approval, note)
            self._durable()
            if self._decision(note) in ("Later", "Forget", "Edit"):
                raise PermissionError("candidate requires review or was retired")
            self.db.execute("""INSERT INTO inbox(scope,digest,body,relay) VALUES (?,?,?,?)
                ON CONFLICT(scope,digest) DO NOTHING""",
                (self.scope, note.digest(), note.encode(), approval.relay))
        return note.digest()

    def _durable(self):
        if (not self.db.execute("PRAGMA database_list").fetchone()[2]
                or self.db.execute("PRAGMA synchronous").fetchone()[0] < 2
                or self.db.execute("PRAGMA journal_mode").fetchone()[0] in ("off", "memory")):
            raise ValueError("durable file-backed database required")

    def drain(self):
        with self._transaction():
            self._durable()
            rows = self.db.execute("""SELECT seq,digest,body,relay FROM inbox
                WHERE scope=? AND ack IS NULL ORDER BY seq""", (self.scope,)).fetchall()
            pairs = []
            for _, digest, body, relay in rows:
                n = Note(**json.loads(body))
                pairs.append((n, Approval(relay, "accept", self.scope, n.key, digest)))
            results = self._apply(pairs)
            self.db.executemany("UPDATE inbox SET ack=? WHERE seq=?",
                                [(result, row[0]) for result, row in zip(results, rows)])
            return results

    def _retired(self, note):
        return (note.status.strip().casefold() in ("obsolete", "superseded")
                or self._decision(note) == "Forget")

    def _decision(self, note):
        row = self.db.execute("""SELECT decision FROM reviews WHERE scope=? AND digest=?
            ORDER BY seq DESC LIMIT 1""", (self.scope, note.digest())).fetchone()
        return row[0] if row else None

    def _record(self, note, decision, result=None, relay=None):
        self.db.execute("""INSERT INTO reviews(scope,key,digest,body,decision,result,relay)
            VALUES (?,?,?,?,?,?,?)""", (self.scope, note.key, note.digest(), note.encode(),
                                        decision, result, relay))

    def stage(self, note):
        with self._transaction():
            if self.preview([note]) != ("new",) or self._decision(note):
                raise ValueError("fresh candidate required")
            if self.db.execute("SELECT 1 FROM inbox WHERE scope=? AND digest=? AND ack IS NULL",
                               (self.scope, note.digest())).fetchone():
                raise ValueError("already queued")
            self._record(note, "Later")

    def pending(self):
        self._require_owner()
        rows = self.db.execute("""SELECT body FROM reviews WHERE seq IN
            (SELECT max(seq) FROM reviews WHERE scope=? GROUP BY digest)
            AND decision='Later' ORDER BY seq""", (self.scope,))
        notes = tuple(Note(**json.loads(body)) for body, in rows)
        for note in notes:
            self._validate(note)
        return notes

    def review(self, note, decision, approval=None, *, detail=None):
        with self._transaction():
            self._validate(note)
            pending = self._decision(note) == "Later"
            if decision != "Edit" and detail is not None:
                raise ValueError("only Edit takes detail")
            if decision == "Forget":
                if not pending and self.history(note.key)[-1:] != (note,):
                    raise ValueError("pending or current note required")
                _verify_action(approval, note, "forget")
                self._record(note, decision, relay=approval.relay)
                return
            if not pending or decision not in ("Keep", "Edit", "Later"):
                raise ValueError("invalid review")
            if decision == "Later":
                return
            final = replace(note, detail=detail) if decision == "Edit" else note
            if decision == "Edit" and final == note:
                raise ValueError("use Keep for unchanged detail")
            self._validate(final)
            verify(approval, final)
            if self.preview([final]) != ("new",):
                raise ValueError("stale candidate")
            self._record(note, decision, final.digest(), approval.relay)
            self._apply([(final, approval)])

    def compact(self, task, state):
        with self._transaction():
            if type(task) is not str or not task.strip() or type(state) is not Compaction:
                raise ValueError("invalid snapshot")
            if state.owner != self.owner:
                raise PermissionError("wrong owner")
            self.db.execute("INSERT INTO snapshots(scope,task,body) VALUES (?,?,?)",
                            (self.scope, task, json.dumps(asdict(state))))

    def reconstruct(self, scope, task):
        self._require_owner()
        if scope != self.scope:
            raise PermissionError("scope denied")
        row = self.db.execute("""SELECT body FROM snapshots WHERE scope=? AND task=?
            ORDER BY seq DESC LIMIT 1""", (scope, task)).fetchone()
        if not row:
            raise KeyError(task)
        data = json.loads(row[0])
        for name in ("holds", "unresolved"):
            if type(data[name]) is not list:
                raise ValueError("invalid snapshot")
            data[name] = tuple(data[name])
        state = Compaction(**data)
        if state.owner != self.owner:
            raise PermissionError("wrong owner")
        return state

    def _authorize(self, scope):
        self._require_owner()
        if scope != self.scope:
            raise PermissionError("scope denied")

    def _records(self):
        """Classify before filtering so an old source cannot become current."""
        seen = set()
        keys = self.db.execute("SELECT DISTINCT key FROM accepted WHERE scope=? ORDER BY key",
                               (self.scope,))
        for key, in keys:
            chain = self.history(key)
            for note in chain:
                if self._decision(note) == "Forget":
                    seen.add(note.digest())
                    yield "forgotten", note
                elif note != chain[-1] or note.status.strip().casefold() in ("obsolete", "superseded"):
                    yield "superseded", note
                else:
                    yield "current", note
        # Forgotten drafts have no accepted revision. Count each digest once.
        for digest, body in self.db.execute("""SELECT digest,body FROM reviews
                WHERE scope=? AND decision='Forget' ORDER BY seq""", (self.scope,)):
            if digest not in seen:
                note = Note(**json.loads(body))
                self._validate(note)
                seen.add(digest)
                yield "forgotten", note

    def admin_search(self, scope, query="", aliases=None, *, category=None, source=None,
                     owner=None, supersession_state="current"):
        self._authorize(scope)
        if supersession_state not in ("current", "superseded", "forgotten", "all"):
            raise ValueError("invalid supersession_state")
        needle = normalize("NFKC", query).casefold()
        with self._transaction():
            return tuple((state, n) for state, n in self._records()
                         if supersession_state in ("all", state)
                         and (category is None or category == n.category)
                         and (source is None or source == n.source)
                         and (owner is None or owner == n.owner)
                         and needle in normalize("NFKC", _text(n, aliases)).casefold())

    def _handoffs(self):
        for body, in self.db.execute("""SELECT body FROM accepted WHERE scope=?
                                       ORDER BY key,revision""", (self.scope,)):
            note = Note(**json.loads(body))
            self._validate(note)
            if note.successor_ref.strip() and note.receipt.strip():
                yield note

    def handoff_history(self, scope, *, task=None, owner=None, predecessor=None):
        self._authorize(scope)
        return tuple(dict(task=n.key, owner=n.owner, predecessor=n.predecessor,
                          revision=n.revision, successor_ref=n.successor_ref, receipt=n.receipt)
                     for n in self._handoffs()
                     if (task is None or task == n.key) and (owner is None or owner == n.owner)
                     and (predecessor is None or predecessor == n.predecessor))

    def usage(self, scope):
        self._authorize(scope)
        with self._transaction():
            counts = Counter()
            context = 0
            for state, note in self._records():
                counts[state] += 1
                if state == "current":
                    context += len(note.encode().encode("ascii"))
            sizes = {}
            for table in ("accepted", "quarantine", "inbox", "reviews", "snapshots"):
                sizes[table] = self.db.execute(
                    f"SELECT count(*),coalesce(sum(length(cast(body as blob))),0) "
                    f"FROM {table} WHERE scope=?", (scope,)).fetchone()
            return dict(active=counts["current"], superseded=counts["superseded"],
                        forgotten=counts["forgotten"], pending=len(self.pending()),
                        quarantined=sizes["quarantine"][0], handoff=sum(1 for _ in self._handoffs()),
                        compaction=sizes["snapshots"][0], body_bytes=sum(b for _, b in sizes.values()),
                        estimated_context_tokens=(context + 3) // 4, cost="unknown")

    def search(self, scope, query, aliases=None, *, audit=False, semantic=False):
        """Build a scoped in-memory postings index from a consistent snapshot."""
        self._authorize(scope)
        if not isinstance(audit, bool):
            raise ValueError("audit must be boolean")
        if not isinstance(semantic, bool):
            raise ValueError("semantic must be boolean")
        documents, active = {}, set()
        with self._transaction():
            keys = self.db.execute("SELECT DISTINCT key FROM accepted WHERE scope=?", (scope,))
            for key, in keys:
                chain = self.history(key)
                if not self._retired(chain[-1]):
                    active.add(chain[-1])
                for note in chain:
                    if audit or note in active:
                        documents[note] = _text(note, aliases)
        if semantic:
            scores = _cosine(query, documents)
        else:
            scores = self._keyword_scores(query, documents)
        for note in documents:
            if note.key == query:
                scores.setdefault(note, 1)
        return tuple(sorted(scores, key=lambda n: (n not in active, n.key != query,
                                                   -scores[n], n.key, -n.revision)))

    @staticmethod
    def _keyword_scores(query, documents):
        terms = set(_tokens(query))
        postings = defaultdict(dict)
        lengths = {}
        for note, text in documents.items():
            counts = Counter(_tokens(text))
            lengths[note] = sum(counts.values())
            for term, count in counts.items():
                postings[term][note] = count
        size = len(lengths)
        avg = sum(lengths.values()) / max(size, 1) or 1
        scores = Counter()
        for term in sorted(terms):
            hits = postings[term]
            weight = log1p((size - len(hits) + 0.5) / (len(hits) + 0.5))
            for note, freq in hits.items():
                scores[note] += weight * freq * 2.2 / (freq + 0.3 + 0.9 * lengths[note] / avg)
        return scores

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

    def _has_reviews(self, scope, key):
        return bool(self.db.execute(
            "SELECT 1 FROM reviews WHERE scope=? AND key=? LIMIT 1", (scope, key)).fetchone())

    def _read(self, scope, key, room, projection=False):
        if self.db.in_transaction:
            raise RuntimeError("dedicated idle connection required")
        if type(key) is not str or not key.strip():
            raise ValueError("invalid key")
        if scope != self.scope:
            raise PermissionError("scope denied")
        suppressed = self._has_reviews(scope, key)
        try:
            chain = self._history(key)
            value = chain[-1] if chain else None
            if value and self._retired(value):
                suppressed = True
                value = None
            outcome = "hit" if value else ("suppressed" if suppressed else "missing_confirmed")
            attempts = [("memory", outcome)]
        except (sqlite3.Error, TypeError, ValueError):
            value = None
            attempts = [("memory", "source_unavailable")]
        if not value and not projection and not suppressed:
            try:
                if room is None:
                    raise OSError("no authorized room adapter")
                candidate = room(scope, key)
                if candidate is not None:
                    self._validate(candidate)
                    if candidate.key != key or self._retired(candidate):
                        raise ValueError("wrong key")
                    value = candidate
                attempts.append(("room", "fallback_hit" if value else "missing_confirmed"))
            except Exception:
                # A broken adapter cannot certify absence. Never log its exception text.
                attempts.append(("room", "source_unavailable"))
        with self.db:
            if attempts[-1] == ("room", "fallback_hit"):
                # Serialize the post-callback check and receipt without locking across room I/O.
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    chain = self._history(key)
                    if chain or self._has_reviews(scope, key):
                        value = chain[-1] if chain and not self._retired(chain[-1]) else None
                        attempts[-1] = ("room", "suppressed")
                        if value:
                            attempts.append(("memory", "hit"))
                except (sqlite3.Error, TypeError, ValueError):
                    value = None
                    attempts[-1] = ("room", "suppressed")
                    attempts.append(("memory", "source_unavailable"))
            outcome = attempts[-1][1]
            if value is None and attempts[0][1] == "source_unavailable":
                outcome = "source_unavailable"
            source = value.source if value else None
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
