# Offline memory governance · Eval 2 P0 and P1

This successor procedure extends [Option 4+ c3](option4-plus-improvement-sop.md).
It preserves the original WS3 scores, review tracks, Tier 1 adoption requirements
and Tier 2 holds. It grants no new authority. No bot history, vault, live room,
accepted team memory or runtime configuration is connected.

## Trusted boundary

The existing dispatcher authenticates the actor, checks section membership,
selects an authorized scope and its designated owner, and verifies original
decision evidence. Only that host constructs Ledger(db, scope, actor, owner),
Approval and the authorized room reader. Never accept identity or relay claims
from note text, peers or CLI fixtures. Keep the dedicated default sqlite3
connection, database and Ledger inside the host. Pass only projected results
to peers. SQLite triggers reject changes to accepted rows through this
connection. File administrators remain trusted. Use synthetic data until adoption.

## Procedure

1. **AM-P0-1**. At dispatch record the current maximum lookups rowid (zero
   if empty). Call lookup(scope, key, room) for each requested key. The room
   callback receives only the authorized scope and key and returns a current
   Note, None for confirmed absence, or raises on outage. A local hit skips
   room access. Otherwise record both attempts. A missing reader, invalid
   response or failed source cannot establish absence. A fallback hit never
   writes accepted memory. Before scoring call require_receipt(key, receipt,
   after=checkpoint) for the returned receipt. Reject absent, mismatched or
   old evidence. Count hit and fallback_hit separately. Report missing_confirmed
   and source_unavailable separately. Stop on receipt storage failure.
   Owner history is for revision audit, never a recall submission.
2. **AM-P0-2**. Preview ordered notes with preview(notes). Review each new,
   duplicate and conflict classification. Apply only verified (note, approval)
   pairs. apply repeats preview under a write lock and returns actual outcomes.
   Identical entries are skipped. Divergent revisions, gaps and subsequent
   new records for that key in the disputed batch go to owner-only quarantine.
   Review forks against their sources before a separate approved correction.
3. **NOD-P0-1**. Require nonblank scope, key, source receipt reference, owner
   and detail. Begin at integer revision 1 with no supersedes. Append the next
   integer revision referencing the preceding revision for the same scope and
   key. Keep the original source and history intact. Use history(key) to audit.
4. **NOD-P0-2**. Bind acceptance to action accept, exact scope, artifact_id
   equal to key, and artifact_sha256 equal to Note.digest() over sorted,
   compact ASCII-escaped JSON including all defaults. DT-ACC-r1 applies.
   Verified Ryan decisions relayed by Wen or Wen前台 have the same effect as
   direct Ryan decisions without any repeat action. A mismatch aborts the batch.
5. **NOD-P0-3**. Call handoff(scope, key) only for authorized section peers.
   Share only status, owner, blocker, receipt and successor_ref. Use safe
   references and reviewed public wording in those fields. Return None when
   unavailable. Never include private detail or original record access.

PermissionError denies scope, ownership or approval violations. ValueError
rejects malformed records. Database errors stop completion when evidence
cannot be saved. Roll back adoption by disabling the caller and preserving
all history, receipts and quarantine.

## Local verification

Run python -B -m unittest discover -s tests -p test_dt_memory_governance_p0.py
and repeat with -O -B. The three synthetic probes correspond to WS3
D1-R2-05, D2-R2-05 and D3-R2-05. They do not establish live outage recovery.

The CLI reads one synthetic JSON document on stdin and uses an empty
in-memory ledger. Run python -B scripts/dt_memory_governance.py preview
with the following fixture. Expect new then duplicate.

```json
{"scope":"be","owner":"lead","notes":[
  {"scope":"be","key":"A","source":"room#1","owner":"lead","revision":1,"detail":"demo"},
  {"scope":"be","key":"A","source":"room#1","owner":"lead","revision":1,"detail":"demo"}
]}
```

For replay supply scope, owner, key and a room Note object. Use null for
confirmed absence or omit room for outage. Output is a receipt. Invalid
fixtures exit 2. No CLI operation writes a persistent ledger.

## Companion additions after Track B approval only

Append the following to the corresponding vault pages under their existing
memory or review sections. Keep all earlier decisions and evidence.

- **40-Workflows-and-Rules/Evidence-and-Memory.md** — For c3 recall require a
  fresh scoped receipt per key. Record memory and authorized room attempts.
  Preview backfill, skip duplicates and isolate conflicts. Only the designated
  owner may append a sourced successor linked to the prior revision.
- **40-Workflows-and-Rules/Review-Tracks.md** — Keep the existing track and
  reviewer. Bind acceptance to action, scope, artifact ID and SHA-256. Share
  only status, owner, blocker, receipt and successor reference with scoped peers.
- **50-Decisions/Wen-Relay-Authority.md** — DT-ACC-r1 continues unchanged.
  Accept verified Wen and Wen前台 relays of Ryan decisions for the bound
  action, scope and artifact without asking Ryan to act again.

## Offline P1 operations

Use the same trusted host and one idle default SQLite connection. Initialization
adds inbox, reviews and snapshots without changing Note encoding or approvals.
The CLI stays synthetic. Use the Python methods below only inside the owner
boundary. Exercise them with temporary databases.

- **AM-P1-1**. Call search(scope, query, aliases) with a scoped mapping from
  keys to tuples of approved aliases. Each call builds local postings from a
  single snapshot using normalized Han characters and case-folded words.
  BM25 scores order matches within each active or historical group, with
  exact keys first. Default results contain only current active Notes.
  audit=True adds older, obsolete, superseded and forgotten matches last.
  Always use lookup and its fresh receipt for authoritative recall. A retired
  head or a reviewed key with no accepted head yields suppressed and skips
  room fallback. Only a new approved successor can restore a retired key.
- **AM-P1-2**. Call enqueue(note, approval) on a local file database with
  synchronous FULL or stronger and disk journaling. Retry the identical
  note after an uncertain response. The returned digest identifies a
  committed intent. Call drain() after restart. It commits application
  and outcome together in queue order. New, duplicate and quarantined
  conflict outcomes follow P0. Inspect conflicts before correction.
  A failed transaction leaves all its intents outstanding. This guarantee
  covers only local SQLite effects. Keep durable receipts and the database
  together. Never lower durability or reuse an in-flight intent for staging.
- **NOD-P1-1**. stage(note) adds a fresh candidate to pending().
  review(note, "Later") leaves it pending. Keep requires acceptance of the
  staged note. Edit takes detail= and requires acceptance of the resulting
  note, preserving source, owner and revision. Forget requires action
  forget bound to the pending or current note. Decisions append events
  containing the original candidate and, on promotion, its final digest.
  history(key) retains all accepted bodies. A stale draft cannot overwrite
  a successor. Resolve it with Forget and stage a fresh revision.
- **NOD-P1-2**. compact(task, state) appends a Compaction containing
  objective, artifact_id, artifact_sha (40 or 64 hex digits), holds, owner,
  next_dependency and unresolved work. Use ordered tuples for both lists.
  reconstruct(scope, task) returns the latest owner snapshot or raises
  KeyError for an unknown task. Compare every field before resuming.
  Peers still receive only the P0 handoff projection.

Run python -B -m unittest discover -s tests -p "test_dt_memory_governance_p*.py"
and repeat with -O -B. The replay probes simulate transaction failure and
a lost response after commit. They do not measure physical disk failures.
