"""Append-only custody for a locally configured synthetic M3 case.

The Workbench supplies its shared gate, clock, and trusted lifecycle readback.
The Workbench also persists a trusted checkpoint outside the event directory.
A mismatch without a matching pending transition fails closed.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
from tempfile import mkstemp

from workflow_m3_identity import (
    IdentityError, bind_identity, raw_sha256, require_canonical_json,
    semantic_json_bytes, semantic_sha256, site_timestamp, validate_attempt_id,
    validate_channel, validate_decision_id, validate_expected_revision, validate_key,
    validate_offline_flags, validate_preview_sha256,
)


_QA_PREFIXES = ("bava-tokenplan-new-test-design-qa-", "bava-tokenplan-new-test-customer-qa-")
_STAGE_PREFIX = ".m3-journal-"
_PREPARED_PREFIX = _STAGE_PREFIX + "prepared_"
_CORRUPT = "M3_CORRUPT_HISTORY"
_CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
_UNCERTAIN = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
_STALE = "M3_STALE_PREVIEW"
_NON_EXECUTION = (
    "provider_called", "model_called", "media_generated", "generation_verified",
    "ffmpeg_called", "gflow_called", "asr_executed", "source_media_copied",
    "publication_authorized", "live_performance_verified", "causal_roi_proven",
    "registration_submitted", "coupon_written", "inventory_locked",
    "price_written_to_store", "live_stream_captured", "alert_dispatched_externally",
    "intervention_executed", "account_mutated", "campaign_created", "bid_written",
    "spend_executed",
)


class JournalError(IdentityError):
    """Stable local error code for custody, replay, and reconciliation."""


def _require(condition, code=_CORRUPT):
    if not condition:
        raise JournalError(code)


def _fields(value, *keys, code=_CORRUPT):
    _require(type(value) is dict and value.keys() == set(keys), code)


def _digest(value, *, optional=False):
    if value is not None or not optional:
        validate_preview_sha256(value)


def _object(data):
    value = json.loads(data)
    require_canonical_json(data, value)
    return value


def _path_info(path, kind, *, absent=False, links=(1,)):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if absent:
            return None
        raise JournalError(_CORRUPT) from None
    _require(kind(info.st_mode)
             and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
             and path.resolve(strict=True) == path
             and (kind is not stat.S_ISREG or info.st_nlink in links))
    return info


def _read_file(path, *, links=1):
    before = _path_info(path, stat.S_ISREG, links=(links,))
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        _require(stat.S_ISREG(opened.st_mode) and os.path.samestat(before, opened))
        data = stream.read()
        after = _path_info(path, stat.S_ISREG, links=(links,))
        _require(os.path.samestat(opened, after)
                 and (opened.st_size, opened.st_mtime_ns) == (after.st_size, after.st_mtime_ns))
    return data


def _name(sequence):
    return f"{sequence:016d}.event"


def _parent(value):
    _fields(value, "revision", "decision_sha256", code="M3_INVALID_EVIDENCE")
    validate_expected_revision(value["revision"])
    _digest(value["decision_sha256"], optional=True)


def _intent(value, site):
    code = "M3_INVALID_EVIDENCE"
    _fields(value, "decision_id", "domain", "operation", "channel", "source_graph_sha256",
            "parent", "preview_sha256", "choices", code=code)
    _parent(value["parent"])
    initial_cn_choice = value["parent"] == {"revision": 0, "decision_sha256": None}
    validate_decision_id(value["decision_id"], site_profile=site, initial_cn_choice=initial_cn_choice)
    _require((value["decision_id"] is None) == (value["parent"]["decision_sha256"] is None), code)
    validate_key(value["domain"])
    validate_key(value["operation"])
    if value["channel"] is not None:
        _fields(value["channel"], "kind", "id", code=code)
        validate_channel(site, value["channel"]["kind"], value["channel"]["id"])
    _digest(value["source_graph_sha256"])
    _digest(value["preview_sha256"])
    semantic_json_bytes(value["choices"])
    return semantic_sha256(value)


def _pins(value):
    _require(type(value) is dict and bool(value), "M3_INVALID_EVIDENCE")
    for key, digest in value.items():
        validate_key(key)
        _digest(digest)


def _receipt(value, parent):
    code = "M3_INVALID_EVIDENCE"
    _fields(value, "outcome", "parent_after", "flags", "data", code=code)
    validate_offline_flags(value["flags"], *_NON_EXECUTION)
    semantic_json_bytes(value["data"])
    after = value["parent_after"]
    _parent(after)
    if value["outcome"] == "FAILED":
        _require(after == parent, code)
    else:
        _require(value["outcome"] == "APPLIED" and after["revision"] == parent["revision"] + 1
                 and after["decision_sha256"] is not None, code)


class _History:
    def __init__(self, identity):
        self.identity = identity
        self.site = identity["site_profile"]
        self.last_digest = None
        self.last_recorded = None
        self.count = 0
        self.keys = {}
        self.attempts = {}
        self.intents = set()
        self.pending = None

    def accept(self, data):
        envelope = _object(data)
        _fields(envelope, "event", "event_semantic_sha256")
        event = envelope["event"]
        _require(semantic_sha256(event) == envelope["event_semantic_sha256"])
        _fields(event, "scope", "sequence", "event_id", "previous_byte_sha256", "recorded_at",
                "kind", "payload")
        scope = event["scope"]
        bind_identity(scope, expected=self.identity)
        _require(type(event["sequence"]) is int and event["sequence"] == self.count + 1
                 and event["previous_byte_sha256"] == self.last_digest)
        event_id = semantic_sha256({key: value for key, value in event.items() if key != "event_id"})[:32]
        _require(event["event_id"] == event_id)
        now = site_timestamp(event["recorded_at"], site_profile=self.site)
        _require(self.last_recorded is None or now >= self.last_recorded)
        kind, payload = event["kind"], event["payload"]
        if kind == "RESERVED":
            self._reserve(payload, event_id, now)
        else:
            self._finish(kind, payload, now)
        self.last_digest = raw_sha256(data)
        self.last_recorded = now
        self.count += 1

    def _reserve(self, payload, event_id, now):
        _fields(payload, "key", "intent", "external_pins", "linked_cutoffs")
        key = validate_key(payload["key"])
        intent_digest = _intent(payload["intent"], self.site)
        _pins(payload["external_pins"])
        self.check_cutoffs(payload["linked_cutoffs"], now, _CORRUPT)
        _require(self.pending is None and key not in self.keys and intent_digest not in self.intents)
        self.pending = event_id
        self.keys[key] = event_id
        self.intents.add(intent_digest)
        self.attempts[event_id] = {
            **payload, "intent_sha256": intent_digest, "attempt_id": event_id,
            "reserved_at": now.isoformat(), "receipt_bytes": None, "proof_sha256": None,
            "uncertain_marker": False, "terminal_sequence": None,
        }

    def _finish(self, kind, payload, now):
        _require(self.pending is not None and type(payload) is dict
                 and payload.get("attempt_id") == self.pending)
        attempt = self.attempts[self.pending]
        if kind == "UNCERTAIN":
            _fields(payload, "attempt_id")
            _require(not attempt["uncertain_marker"])
            attempt["uncertain_marker"] = True
            return
        _require(kind in ("RESULT", "RESOLUTION"))
        if kind == "RESULT":
            _fields(payload, "attempt_id", "receipt")
            _require(not attempt["uncertain_marker"])
        else:
            _fields(payload, "attempt_id", "receipt", "proof")
            self.validate_proof(payload["proof"], attempt, now)
            _require(payload["receipt"] == payload["proof"]["receipt"])
            attempt["proof_sha256"] = semantic_sha256(payload["proof"])
        _receipt(payload["receipt"], attempt["intent"]["parent"])
        attempt["receipt_bytes"] = semantic_json_bytes({
            "scope": self.identity, "attempt_id": attempt["attempt_id"], **payload["receipt"],
        }, self_digest_field="receipt_sha256")
        attempt["terminal_sequence"] = self.count + 1
        self.pending = None

    def check_cutoffs(self, cutoffs, now, code):
        _require(type(cutoffs) is list, "M3_INVALID_EVIDENCE")
        _require(all(site_timestamp(cutoff, site_profile=self.site) <= now for cutoff in cutoffs), code)

    def validate_proof(self, proof, attempt, now):
        _fields(proof, "scope", "attempt_id", "key", "intent_sha256", "external_pins",
                "effect_byte_sha256", "effect_recorded_at", "effect_parent",
                "effect_decision_sha256", "receipt", code=_CONFLICT)
        bind_identity(proof["scope"], expected=self.identity)
        _require(all(proof[field] == attempt[field] for field in (
            "attempt_id", "key", "intent_sha256", "external_pins",
        )), _CONFLICT)
        _digest(proof["effect_byte_sha256"])
        time = site_timestamp(proof["effect_recorded_at"], site_profile=self.site)
        _require(site_timestamp(attempt["reserved_at"], site_profile=self.site) <= time <= now, _CONFLICT)
        _receipt(proof["receipt"], attempt["intent"]["parent"])
        _parent(proof["effect_parent"])
        _require(proof["effect_parent"] == attempt["intent"]["parent"]
                 and proof["effect_decision_sha256"] == proof["receipt"]["parent_after"]["decision_sha256"],
                 _CONFLICT)
        semantic_json_bytes(proof)


def _view(attempt, *, created=False, block=None):
    return {
        "attempt_id": attempt["attempt_id"],
        "status": "SETTLED" if attempt["receipt_bytes"] is not None else "UNCERTAIN",
        "receipt_bytes": attempt["receipt_bytes"],
        "created": created,
        "block": block,
    }


class JournalStore:
    """One append-only stream for the complete identity of an opted-in profile.

    read_state(intent_or_none, now) returns parent, external_pins, linked_cutoffs
    and block (a lifecycle/fence error code or None). It revalidates trusted
    evidence and eligibility each time, including inspection during uncertainty.
    Parent combines a monotonically increasing revision and decision byte digest.

    checkpoint_store.load() returns (committed_digest, pending_digest, stage_name).
    An empty store returns (None, None, None). save(state) atomically and durably
    replaces that tuple for this exact identity, under the shared Workbench gate.
    A digest-only checkpoint remains usable for opening existing history read-only.
    Startup and writers finish validated pending transitions. Inspection and a
    reconciliation without proof only validate the history and checkpoint.
    """

    def __init__(self, root, *, identity, checkpoint, gate, clock, read_state, checkpoint_store=None):
        self._root = Path(root)
        _require(self._root.is_absolute() and not self._root.drive.startswith("\\\\")
                 and all(part != ".." and not part.endswith((" ", ".")) and ":" not in part
                         for part in self._root.parts[1:]))
        self._identity = dict(bind_identity(identity, expected=identity))
        profile = self._identity["profile"]
        _require(any(profile.startswith(prefix) and len(profile) > len(prefix) for prefix in _QA_PREFIXES),
                 "M3_INVALID_EVIDENCE")
        self._profile = self._root / profile
        self._directory = self._profile / "m3-journal"
        _digest(checkpoint, optional=True)
        self._checkpoint = checkpoint
        self._checkpoint_store = checkpoint_store
        self._gate, self._clock, self._read_state = gate, clock, read_state
        with self._operation(recover=True):
            _require(checkpoint is None or checkpoint == self._checkpoint)

    @property
    def checkpoint(self):
        return self._checkpoint

    def _parents(self):
        for path in (*reversed(self._root.parents), self._root, self._profile):
            _path_info(path, stat.S_ISDIR)

    def _preflight(self, now, *, recover=False):
        history = _History(self._identity)
        try:
            self._parents()
            committed, pending, stage_name = self._load_checkpoint()
            stage = self._root / stage_name if stage_name is not None else None
            stage_info = _path_info(stage, stat.S_ISREG, absent=True, links=(1, 2)) if stage else None
            prepared = stage_name is not None and stage_name.startswith(_PREPARED_PREFIX)
            unpublished = stage_info is not None and (os.name == "nt" or prepared)
            if prepared:
                # A surviving hard link cannot distinguish an unpublished event
                # from a published event whose directory entry was later lost.
                publishing_stage = stage.with_name(stage.name + "_publishing")
                publishing_info = _path_info(publishing_stage, stat.S_ISREG, absent=True, links=(1, 2))
                if publishing_info is not None:
                    _require(stage_info is None)
                    stage, stage_info = publishing_stage, publishing_info
            directory = _path_info(self._directory, stat.S_ISDIR, absent=True)
            linked_stage = False
            previous = None
            if directory is not None:
                entries = sorted(self._directory.iterdir())
                for sequence, path in enumerate(entries, 1):
                    _require(path.name == _name(sequence))
                    previous = history.last_digest
                    linked = (sequence == len(entries) and stage_info is not None
                              and stage_info.st_nlink == 2
                              and os.path.samestat(stage_info, path.lstat()))
                    history.accept(_read_file(path, links=2 if linked else 1))
                    linked_stage = linked
                self._parents()
                _require(os.path.samestat(directory, _path_info(self._directory, stat.S_ISDIR))
                         and sorted(self._directory.iterdir()) == entries)
            published = pending is not None and history.last_digest == pending and previous == committed
            _require(history.last_digest == committed or published)
            _require(stage_info is None or stage_info.st_nlink == 1 or (published and linked_stage))
            if pending is not None:
                _require(published or unpublished)
                if stage_info is not None:
                    _require(raw_sha256(_read_file(stage, links=stage_info.st_nlink)) == pending)
        except (OSError, ValueError, RuntimeError) as error:
            raise JournalError(_CORRUPT) from error
        _require(history.last_recorded is None or now >= history.last_recorded, "CLOCK_ROLLBACK")
        if recover:
            if pending is not None:
                self._finish_checkpoint(history.last_digest, stage if stage_info is not None else None,
                                        published=published)
            self._checkpoint = history.last_digest
        return history

    def _finish_checkpoint(self, digest, stage, *, published):
        try:
            if published and stage is not None:
                stage.unlink()
            self._checkpoint_store.save((digest, None, None))
            # Preserve the only proof of nonpublication until rollback is durable.
            if not published and stage is not None:
                stage.unlink()
        except OSError as error:
            raise JournalError("M3_JOURNAL_IO_ERROR") from error

    def _load_checkpoint(self):
        if self._checkpoint_store is None:
            return self._checkpoint, None, None
        state = self._checkpoint_store.load()
        _require(type(state) is tuple and len(state) == 3)
        committed, pending, stage_name = state
        _digest(committed, optional=True)
        _digest(pending, optional=True)
        if pending is None:
            _require(stage_name is None)
        else:
            _require(pending != committed and type(stage_name) is str
                     and stage_name.startswith(_STAGE_PREFIX)
                     and stage_name.removeprefix(_STAGE_PREFIX).replace("_", "").isalnum()
                     and stage_name.isascii())
        return committed, pending, stage_name

    @contextmanager
    def _operation(self, *, recover=False):
        with self._gate:
            stamp = self._clock()
            now = site_timestamp(stamp, site_profile=self._identity["site_profile"])
            yield self._preflight(now, recover=recover), now, stamp

    def _state(self, history, intent, now, stamp):
        state = self._read_state(intent, stamp)
        _fields(state, "parent", "external_pins", "linked_cutoffs", "block", code="M3_INVALID_EVIDENCE")
        _parent(state["parent"])
        _pins(state["external_pins"])
        history.check_cutoffs(state["linked_cutoffs"], now, "CLOCK_ROLLBACK")
        block = state["block"]
        if block is not None:
            validate_key(block)
        return _object(semantic_json_bytes(state))

    def _append(self, history, now, stamp, kind, payload):
        _require(self._checkpoint_store is not None, "M3_JOURNAL_IO_ERROR")
        previous = history.last_digest
        event = {
            "scope": self._identity, "sequence": history.count + 1, "previous_byte_sha256": previous,
            "recorded_at": stamp, "kind": kind, "payload": payload,
        }
        event["event_id"] = semantic_sha256(event)[:32]
        content = semantic_json_bytes({"event": event, "event_semantic_sha256": semantic_sha256(event)})
        name = _name(event["sequence"])
        history.accept(content)
        try:
            prefix = _STAGE_PREFIX if os.name == "nt" else _PREPARED_PREFIX
            descriptor, filename = mkstemp(prefix=prefix, dir=self._root)
            stage = Path(filename)
            checkpoint_started = False
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                _require(self._preflight(now, recover=True).last_digest == previous, _CONFLICT)
                self._directory.mkdir(exist_ok=True)
                _path_info(self._directory, stat.S_ISDIR)
                target = self._directory / name
                checkpoint_started = True
                self._checkpoint_store.save((previous, raw_sha256(content), stage.name))
                if os.name == "nt":
                    os.rename(stage, target)
                else:
                    publishing_stage = stage.with_name(stage.name + "_publishing")
                    os.rename(stage, publishing_stage)
                    os.link(publishing_stage, target)
            finally:
                if not checkpoint_started:
                    stage.unlink(missing_ok=True)
        except FileExistsError:
            raise JournalError(_CONFLICT) from None
        except OSError as error:
            raise JournalError("M3_JOURNAL_IO_ERROR") from error
        return event["event_id"], self._preflight(now, recover=True)

    def inspect(self, attempt_id):
        with self._operation() as (history, now, stamp):
            attempt = self._lookup(history, attempt_id)
            state = self._state(history, _object(semantic_json_bytes(attempt["intent"])), now, stamp)
            return _view(attempt, block=state["block"])

    def commit(self, key, intent, execute):
        """Reserve then execute once. execute(attempt_id, now) returns a receipt
        after trusted local work, or None for uncertainty. Exceptions leave
        the durable reservation or result visible to inspection.
        """
        with self._operation(recover=True) as (history, now, stamp):
            validate_key(key)
            intent = _object(semantic_json_bytes(intent))
            intent_digest = _intent(intent, history.site)
            state = self._state(history, _object(semantic_json_bytes(intent)), now, stamp)
            _require(state["block"] is None, state["block"])
            if key in history.keys:
                attempt = history.attempts[history.keys[key]]
                _require(attempt["intent_sha256"] == intent_digest, _CONFLICT)
                _require(attempt["receipt_bytes"] is not None, _UNCERTAIN)
                receipt = _object(attempt["receipt_bytes"])
                _require(attempt["external_pins"] == state["external_pins"]
                         and attempt["linked_cutoffs"] == state["linked_cutoffs"]
                         and attempt["terminal_sequence"] == history.count
                         and receipt["parent_after"] == state["parent"], _STALE)
                return _view(attempt)
            _require(history.pending is None, _UNCERTAIN)
            _require(intent_digest not in history.intents, _CONFLICT)
            _require(intent["parent"] == state["parent"], _STALE)
            attempt_id, history = self._append(history, now, stamp, "RESERVED", {
                "key": key, "intent": intent, "external_pins": state["external_pins"],
                "linked_cutoffs": state["linked_cutoffs"],
            })
            receipt = execute(attempt_id, stamp)
            if receipt is None:
                _, history = self._append(history, now, stamp, "UNCERTAIN", {"attempt_id": attempt_id})
                return _view(history.attempts[attempt_id], created=True)
            _receipt(receipt, intent["parent"])
            readback = self._state(history, _object(semantic_json_bytes(intent)), now, stamp)
            _require(readback["parent"] == receipt["parent_after"], "M3_INVALID_EVIDENCE")
            _, history = self._append(history, now, stamp, "RESULT", {
                "attempt_id": attempt_id, "receipt": receipt,
            })
            return _view(history.attempts[attempt_id], created=True, block=readback["block"])

    def _lookup(self, history, attempt_id):
        validate_attempt_id(attempt_id)
        _require(attempt_id in history.attempts, "M3_UNKNOWN_ATTEMPT")
        return history.attempts[attempt_id]

    def reconcile(self, attempt_id, read_proof):
        """Link an existing effect only. The trusted local reader verifies original
        history bytes, intent fields, and immediate parent at original record times.
        It receives a detached reservation and sampled time and returns the proof
        envelope or None. A fence remains visible even after a proven link.
        """
        with self._operation() as (history, now, stamp):
            attempt = self._lookup(history, attempt_id)
            state = self._state(history, _object(semantic_json_bytes(attempt["intent"])), now, stamp)
            block = state["block"]
            if attempt["receipt_bytes"] is not None and attempt["proof_sha256"] is None:
                return _view(attempt, block=block)
            reservation = {field: attempt[field] for field in (
                "key", "intent", "external_pins", "linked_cutoffs", "intent_sha256",
                "attempt_id", "reserved_at",
            )}
            proof = read_proof({"scope": dict(self._identity), **_object(semantic_json_bytes(reservation))}, stamp)
            if proof is None:
                return _view(attempt, block=block)
            try:
                proof = _object(semantic_json_bytes(proof))
                history.validate_proof(proof, attempt, now)
            except IdentityError as error:
                raise JournalError(_CONFLICT) from error
            if attempt["proof_sha256"] is not None:
                _require(semantic_sha256(proof) == attempt["proof_sha256"], _CONFLICT)
                return _view(attempt, block=block)
            _, history = self._append(history, now, stamp, "RESOLUTION", {
                "attempt_id": attempt_id, "receipt": proof["receipt"], "proof": proof,
            })
            return _view(history.attempts[attempt_id], created=True, block=block)


def open_journal(workspace_root=None, *, identity=None, checkpoint=None, gate=None,
                 clock=None, read_state=None, checkpoint_store=None):
    """Open the configured synthetic case, or return None for an ordinary profile."""
    if workspace_root is None:
        _require(checkpoint is None and checkpoint_store is None, _CORRUPT)
        return None
    return JournalStore(workspace_root, identity=identity, checkpoint=checkpoint, gate=gate,
                        clock=clock, read_state=read_state, checkpoint_store=checkpoint_store)
