"""Durable, profile-local custody for the pure M2 dry-run simulator.

Use one Workbench per profile, protected by its existing profile lease. The
shared gate covers the clock, evidence preflight and the full append, including
simulation. The optional proof reader is trusted local Python configured at
construction, never a request input. It takes an envelope ID and returns exact
D receipt bytes from a local execution witness, or None if proof is unavailable.
"""

import os
import re
import stat
from tempfile import NamedTemporaryFile

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_draft_route import _json_object
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, inspect_binding, require_active_binding
from workflow_m2_sources import (
    SLOT, SourceStore, _check_path, _read_regular, _verify_references,
)
import workflow_m2_simulation as simulation


INVALID = "M2_INVALID_EVIDENCE"
HISTORICAL = "M2_BLOCKED_HISTORICAL"
INELIGIBLE = "M2_BLOCKED_INELIGIBLE_DECISION"
CONFLICT = "M2_IDEMPOTENCY_CONFLICT"
LOCKED = "M2_UNCERTAIN_RECONCILIATION_REQUIRED"
DUPLICATE = "M2_ALREADY_ACCEPTED"
NOT_FOUND = "M2_ATTEMPT_NOT_FOUND"
ENTRY = re.compile(r"[0-9]{12}\.json")
EVENT_KEYS = {"version", "sequence", "previous_sha256", "kind", "recorded_at",
              "envelope_id", "value", "sha256"}


def _sha(value):
    return digest(encode(value))


def _payload_digest(envelope):
    payload = envelope["payload"]
    # D hashes each complete packet. Keep their contractual order explicit.
    return _sha([
        payload["binding"], payload["preview_sha256"], payload["source_pins"],
        payload["edits"], payload["policy_selections"], payload["selected_terms"],
        [payload["section_sha256"][section] for section in simulation.SECTIONS],
        payload["fields"],
    ])


def _outcome(attempt):
    receipt = attempt["resolution"] or attempt["result"]
    return receipt["outcome"] if receipt else simulation.UNCERTAIN


def _view(attempt, *, created=False, active=True):
    return {
        "envelope_id": attempt["envelope"]["envelope_id"],
        "idempotency_key": attempt["envelope"]["payload"]["idempotency_key"],
        "recorded_at": attempt["envelope"]["recorded_at"],
        "payload_sha256": attempt["payload_sha256"],
        "outcome": _outcome(attempt),
        "receipt": attempt["resolution"] or attempt["result"],
        "created": created,
        "lifecycle_state": "CURRENT" if active else "HISTORICAL",
        "reuse_allowed": active,
    }


def _proof(receipt):
    return receipt["outcome"] == simulation.ACCEPTED or receipt["completion"] == "terminal"


class JournalStore:
    """Inspect case history, submit a D request, or reconcile by envelope ID.

    Returns a view containing the original receipt (null for reservation-only),
    outcome, lifecycle, and a created flag for the operation. Domain denials
    raise BindingError with a stable code. An unexpected simulator exception
    propagates after the reservation has been committed.
    """

    def __init__(self, workbench, *, read_local_proof=None):
        self.workbench = workbench
        self.profile = workbench.tasks_dir.parent.absolute()
        self.root = self.profile / "m2-journal"
        self._read_local_proof = read_local_proof
        with workbench.gate:
            self._storage()

    def _storage(self):
        try:
            _check_path(self.profile, stat.S_ISDIR)
            return _check_path(self.root, stat.S_ISDIR, missing=True)
        except (ValueError, OSError) as error:
            raise BindingError(INVALID) from error

    def _sources(self, inspection, now):
        store = SourceStore(self.workbench)
        known = {}
        if _check_path(store.root, stat.S_ISDIR, missing=True):
            for slot in store.root.iterdir():
                if SLOT.fullmatch(slot.name) is None:
                    raise BindingError(INVALID)
                _check_path(slot, stat.S_ISDIR)
        for pins in inspection["drafts"]:
            immutable = {key: value for key, value in pins.items()
                         if key not in {"draft_state", "reuse_allowed"}}
            records = store._records(pins, _sha(immutable), store._m1_values(pins))
            _verify_references(records)
            for key, (source, _, _) in records.items():
                observed = stamp(source["observed_at"])
                if observed > now:
                    raise BindingError("CLOCK_ROLLBACK")
                _verify_references(records, active=(key,), clock=observed)
            known[pins["decision_id"]] = (immutable, records)
        return known

    def _original_binding(self, binding, when, history, sources, active):
        ident = binding["decision_id"]
        decision = history.get(ident)
        if ident not in sources or decision is None or stamp(decision["recorded_at"]) > when:
            raise BindingError(INVALID)
        if any(row["decision_revision"] > decision["decision_revision"]
               and stamp(row["recorded_at"]) < when for row in history.values()):
            raise BindingError(INVALID)
        immutable, records = sources[ident]
        expected = {**immutable, "draft_state": "CURRENT", "reuse_allowed": True}
        if not _same(binding, expected):
            raise BindingError(INVALID)

        # M1's historical decision/draft readers verify their original bytes.
        # Resolve the original link directly since M1's current reader rejects
        # superseded screenings even when called at an earlier clock.
        mapping = self.workbench.m1
        link, link_sha = mapping._read_link(binding["screening"])
        screen, screen_pin = mapping._screening(binding["screening"])
        if (screen_pin != link["screening"] or stamp(link["cutoff"]) > when
                or link["loop_product_id"] != binding["loop_product_id"]):
            raise BindingError(INVALID)
        successor = mapping._claim({**link, "previous_screening": binding["screening"]})
        if os.path.lexists(successor):
            newer = _json_object(_read_regular(successor))
            if (newer["previous_screening"] != binding["screening"]
                    or newer["previous_link_sha256"] != link_sha
                    or newer["loop_product_id"] != link["loop_product_id"]
                    or stamp(newer["cutoff"]) <= stamp(link["cutoff"])
                    or stamp(newer["cutoff"]) < when):
                raise BindingError(INVALID)
        _, fields = mapping._evidence(link, screen, when.isoformat())
        if fields["system_block"]:
            raise BindingError(INVALID)
        if not simulation._check_source_pins(active, binding):
            raise BindingError(INVALID)
        pinned = {}
        for pin in active["revisions"]:
            key = pin["kind"], pin["revision"]
            source = records.get(key)
            if source is None or source[1] != pin["sha256"] or stamp(source[0]["observed_at"]) > when:
                raise BindingError(INVALID)
            pinned[key] = source
        _verify_references(pinned, active=[(pin["kind"], pin["revision"])
                                          for pin in active["sources"].values()], clock=when)

    def _event(self, event, attempts, when, history, sources):
        ident, value = event["envelope_id"], event["value"]
        kind = event["kind"]
        if kind == "reservation":
            simulation.validate_envelope(value["envelope"])
            envelope = value["envelope"]
            key = envelope["payload"]["idempotency_key"]
            if (value.keys() != {"envelope", "payload_sha256"} or ident != envelope["envelope_id"]
                    or stamp(envelope["recorded_at"]) != when
                    or value["payload_sha256"] != _payload_digest(envelope)
                    or ident in attempts or any(
                        prior["envelope"]["payload"]["idempotency_key"] == key
                        or _outcome(prior) != simulation.TERMINAL for prior in attempts.values()
                    )):
                raise BindingError(INVALID)
            payload = envelope["payload"]
            self._original_binding(payload["binding"], when, history, sources, payload["source_pins"])
            attempts[ident] = {**value, "result": None, "resolution": None}
            return

        if kind not in ("result", "resolution") or ident not in attempts:
            raise BindingError(INVALID)
        attempt = attempts[ident]
        if kind == "resolution" and not simulation._shape(value, {"receipt", "source_pins"}):
            raise BindingError(INVALID)
        receipt = value if kind == "result" else value["receipt"]
        simulation.validate_receipt(receipt)
        if (attempt is not next(reversed(attempts.values())) or attempt[kind] is not None
                or _outcome(attempt) != simulation.UNCERTAIN
                or not _same(receipt["envelope"], attempt["envelope"])):
            raise BindingError(INVALID)
        if kind == "resolution":
            if not _proof(receipt):
                raise BindingError(INVALID)
            binding = attempt["envelope"]["payload"]["binding"]
            self._original_binding(binding, when, history, sources, value["source_pins"])
        elif stamp(attempt["envelope"]["recorded_at"]) != when:
            raise BindingError(INVALID)
        attempt[kind] = receipt

    def _read(self, folder, now, history, sources):
        attempts = {}
        sequence, previous = 0, None
        if not _check_path(folder, stat.S_ISDIR, missing=True):
            return attempts, sequence, previous
        latest = None
        for sequence, path in enumerate(sorted(folder.iterdir()), 1):
            if not ENTRY.fullmatch(path.name) or path.name != f"{sequence:012}.json":
                raise BindingError(INVALID)
            raw = _read_regular(path)
            event = _json_object(raw)
            if event.keys() != EVENT_KEYS or encode(event) != raw:
                raise BindingError(INVALID)
            sha = event.pop("sha256")
            if (event["version"] != "m2-journal-v1" or type(event["sequence"]) is not int
                    or event["sequence"] != sequence or event["previous_sha256"] != previous
                    or not simulation._matches(simulation.IDENT, event["envelope_id"])
                    or sha != _sha(event)):
                raise BindingError(INVALID)
            when = stamp(event["recorded_at"])
            if event["recorded_at"] != when.isoformat() or (latest and when < latest):
                raise BindingError(INVALID)
            if now < when:
                raise BindingError("CLOCK_ROLLBACK")
            self._event(event, attempts, when, history, sources)
            latest, previous = when, sha
        return attempts, sequence, previous

    def _preflight(self, screening, now):
        self._storage()
        inspection = inspect_binding(self.workbench, screening, now=now.isoformat())
        try:
            decisions = self.workbench.m1.decisions
            case = inspection["loop_product_id"]
            folder = self.root / _sha([decisions.workspace_id, decisions.seller_shop, case])
            if self.root.exists():
                for sibling in self.root.iterdir():
                    if not simulation._matches(simulation.SHA, sibling.name):
                        raise BindingError(INVALID)
                    _check_path(sibling, stat.S_ISDIR)
            history = {row["decision_id"]: row for row, _ in decisions._history(decisions._case(case))}
            sources = self._sources(inspection, now)
            return inspection, folder, self._read(folder, now, history, sources)
        except BindingError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
            raise BindingError(INVALID) from error

    def _append(self, folder, sequence, previous, kind, ident, now, value):
        self._storage()
        self.root.mkdir(exist_ok=True)
        _check_path(self.root, stat.S_ISDIR)
        folder.mkdir(exist_ok=True)
        _check_path(folder, stat.S_ISDIR)
        position = sequence + 1
        event = {
            "version": "m2-journal-v1", "sequence": position, "previous_sha256": previous,
            "kind": kind, "envelope_id": ident, "recorded_at": now.isoformat(), "value": value,
        }
        sha = _sha(event)
        raw = encode({**event, "sha256": sha})
        stage = None
        try:
            with NamedTemporaryFile(prefix=".record-", dir=folder, delete=False) as stream:
                stage = stream.name
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Exclusive publication prevents a second admission even if another
            # writer bypasses the shared gate and contends for this position.
            destination = folder / f"{position:012}.json"
            if os.name == "nt":
                # Windows rename is exclusive and consumes the staging file.
                os.rename(stage, destination)
                stage = None
            else:
                os.link(stage, destination)
        finally:
            if stage is not None:
                os.unlink(stage)
        if os.name == "posix":
            for directory in (folder, self.root, self.profile):
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        return position, sha

    def _require(self, screening, ident, now):
        try:
            return require_active_binding(self.workbench, screening, decision_id=ident,
                                          now=now.isoformat())
        except BindingError as error:
            if error.code in {"HISTORICAL", "RENEWAL_PENDING"}:
                raise BindingError(HISTORICAL) from error
            if error.code in {"ELIMINATE_RED_LINE", "INELIGIBLE_DECISION"}:
                raise BindingError(INELIGIBLE) from error
            raise

    def inspect(self, screening, *, idempotency_key=None):
        """Read verified history via the latest linked screening, optionally by key."""
        if idempotency_key is not None and not simulation._matches(simulation.KEY, idempotency_key):
            raise BindingError("INVALID_SIMULATION_REQUEST")
        with self.workbench.gate:
            now = stamp(self.workbench.m1_clock())
            binding, _, (attempts, _, _) = self._preflight(screening, now)
            history = [
                _view(attempt, active=binding["binding"] == attempt["envelope"]["payload"]["binding"])
                for attempt in reversed(attempts.values())
                if idempotency_key is None or attempt["envelope"]["payload"]["idempotency_key"] == idempotency_key
            ]
            return {"binding": binding, "history": history}

    def submit(self, request):
        """Preflight and rebuild, then replay or reserve and simulate once."""
        if (not simulation._shape(request, simulation.REQUEST_KEYS)
                or not simulation._matches(simulation.IDENT, request["screening"])
                or not simulation._matches(simulation.IDENT, request["decision_id"])
                or not simulation._matches(simulation.SHA, request["preview_sha256"])
                or not simulation._matches(simulation.KEY, request["idempotency_key"])):
            raise BindingError("INVALID_SIMULATION_REQUEST")
        screening, ident, key = request["screening"], request["decision_id"], request["idempotency_key"]
        with self.workbench.gate:
            now = stamp(self.workbench.m1_clock())
            _, folder, (attempts, sequence, previous) = self._preflight(screening, now)
            self._require(screening, ident, now)
            preview = simulation.preview_sha256(self.workbench, screening, ident, now=now.isoformat())
            if preview != request["preview_sha256"]:
                raise BindingError("STALE_PREVIEW")
            if any(_outcome(attempt) == simulation.UNCERTAIN for attempt in attempts.values()):
                raise BindingError(LOCKED)
            envelope = simulation.build_envelope(self.workbench, request, now=now.isoformat())
            fingerprint = _payload_digest(envelope)
            for attempt in attempts.values():
                if key == attempt["envelope"]["payload"]["idempotency_key"]:
                    if fingerprint != attempt["payload_sha256"]:
                        raise BindingError(CONFLICT)
                    return _view(attempt)
            if any(_outcome(attempt) == simulation.ACCEPTED for attempt in attempts.values()):
                raise BindingError(DUPLICATE)

            ident = envelope["envelope_id"]
            reservation = {"envelope": envelope, "payload_sha256": fingerprint}
            position, sha = self._append(folder, sequence, previous, "reservation", ident, now, reservation)
            receipt = simulation.simulate(_json_object(encode(envelope)))
            simulation.validate_receipt(receipt)
            if not _same(receipt["envelope"], envelope):
                raise BindingError(INVALID)
            self._append(folder, position, sha, "result", ident, now, receipt)
            return _view({**reservation, "result": receipt, "resolution": None}, created=True)

    def reconcile(self, screening, envelope_id):
        """Inspect an existing attempt and append only verified local settlement."""
        if not simulation._matches(simulation.IDENT, envelope_id):
            raise BindingError("INVALID_SIMULATION_REQUEST")
        with self.workbench.gate:
            now = stamp(self.workbench.m1_clock())
            _, folder, (attempts, sequence, previous) = self._preflight(screening, now)
            if envelope_id not in attempts:
                raise BindingError(NOT_FOUND)
            attempt = attempts[envelope_id]
            envelope = attempt["envelope"]
            decision = envelope["payload"]["binding"]["decision_id"]
            self._require(screening, decision, now)
            if _outcome(attempt) != simulation.UNCERTAIN or self._read_local_proof is None:
                return _view(attempt)
            raw = self._read_local_proof(envelope_id)
            if raw is None:
                return _view(attempt)
            receipt = simulation.load_receipt(raw)
            if not _same(receipt["envelope"], envelope):
                raise BindingError(INVALID)
            if not _proof(receipt):
                return _view(attempt)
            pins = SourceStore(self.workbench).active(screening, decision_id=decision, now=now.isoformat())
            resolution = {"receipt": receipt, "source_pins": pins}
            self._append(folder, sequence, previous, "resolution", envelope_id, now, resolution)
            return _view({**attempt, "resolution": receipt}, created=True)


def _same(left, right):
    return encode(left) == encode(right)
