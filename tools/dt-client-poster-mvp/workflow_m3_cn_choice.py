"""Synthetic CN choice transitions with Workbench-owned checkpoints and clock.

Trusted callers supply the accepted research context, cutoff and +08:00 sample,
the source-chain checkpoint, and the journal's durable checkpoint store. The
optional cn_choice_rate source binds n, d, rate_limit_bps and comparator to the
same screening. One scoped effect file per attempt proves the local decision
for recovery. Only a settled journal receipt exposes the decision for reuse.
"""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import stat
from tempfile import mkstemp
from types import SimpleNamespace

from workflow_m3_cn_research import GATES, SITE, _workspace, read_cn_research
from workflow_m3_identity import (
    IdentityError, _FALSE_FLAGS, offline_flags, raw_sha256, semantic_json_bytes,
    semantic_sha256, site_timestamp, validate_active_evidence, validate_attempt_id,
    validate_decision_id, validate_expected_revision, validate_key, validate_preview_sha256,
)
from workflow_m3_journal import JournalStore, _read_file, open_journal
from workflow_m3_sources import _path_info, _window, open_sources


class CNChoiceError(IdentityError):
    """A stable machine-readable denial or custody error."""


_STOP = "ELIMINATE_RED_LINE"
_SUPERSEDED_REASONS = {
    "historical_evidence_superseded",
    "evidence_cutoff_repin_required",
    "decision_lineage_mismatch",
    "rule_version_mismatch",
}
_STALE = "M3_STALE_PREVIEW"
_CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
_PENDING = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
_CORRUPT = "M3_CORRUPT_HISTORY"
_EMPTY_PARENT = {"revision": 0, "decision_sha256": None}
_FLAGS = {
    **offline_flags(*sorted(_FALSE_FLAGS)),
    "full_cn_five_action_ui_accepted": False,
    "listing_publish_allowed": False,
}
_REQUEST = {"decision_id", "parent_decision_id", "expected_revision", "preview_sha256",
            "source_graph_sha256", "rule_version", "choice", "reason_id"}


def _require(condition, code):
    if not condition:
        raise CNChoiceError(code)


def evaluate_cn_rate(n, d, rate_limit_bps, comparator):
    """Compare evidenced minor units with a pinned basis-point threshold."""
    _require(type(n) is int and n >= 0 and type(d) is int and d > 0
             and type(rate_limit_bps) is int and 0 <= rate_limit_bps <= 10000
             and type(comparator) is str and comparator in ("gt", "gte"), "CN_INVALID_RATE")
    left, right = n * 10000, d * rate_limit_bps
    return left > right if comparator == "gt" else left >= right


def _at(value):
    return site_timestamp(value, site_profile=SITE)


def _active(pins, now):
    try:
        validate_active_evidence(**_window(pins), now=now)
    except IdentityError as error:
        if error.code != "invalid_evidence_window":
            raise
        return False
    return True


class _ReadJournal(JournalStore):
    def _preflight(self, now, *, recover=False):
        return super()._preflight(now, recover=False)


def _receipt(effect, digest):
    choice = effect["intent"]["choices"]
    data = {
        "decision_id": choice["decision_id"], "parent_decision_id": choice["parent_decision_id"],
        "actor_choice": choice["choice"], "system_block": choice["system_block"],
        "reason_id": choice["reason_id"], "screening": choice["screening"],
        "source_graph_sha256": effect["intent"]["source_graph_sha256"],
        "rule_version": choice["rule_version"], "recorded_at": effect["recorded_at"],
        "draft": choice["draft"], "listings": [], "packages": [],
    }
    return {"outcome": "APPLIED", "flags": _FLAGS.copy(), "data": data,
            "parent_after": {"revision": effect["intent"]["parent"]["revision"] + 1,
                             "decision_sha256": digest}}


class _Choice:
    def __init__(self, workbench, root, identity, context, source_checkpoint,
                 checkpoint_store, cutoff, now):
        self.root, self.now, self.cutoff = Path(root), now, cutoff
        self.scope = _workspace(workbench, self.root, identity, context)
        _require(_at(cutoff) <= _at(now), "CLOCK_ROLLBACK")
        _require(checkpoint_store is not None, "CN_CHECKPOINT_REQUIRED")
        self.checkpoint_store = checkpoint_store
        self.gate = nullcontext()
        self.effects = self.root / self.scope["profile"] / "m3-cn-choice"
        self.args = dict(workspace_root=self.root, identity=identity, context=context,
                         source_checkpoint=source_checkpoint, cutoff=cutoff, now=now)
        self.workbench = SimpleNamespace(gate=self.gate, tasks_dir=workbench.tasks_dir)
        self.source_pins = {}
        self.source_data = {}
        store = open_sources(self.root, identity=self.scope, checkpoint=source_checkpoint, now=now)
        for pins, record in store._preflight(now).records.values():
            digest = record["source_byte_sha256"]
            self.source_pins[digest] = pins, record["recorded_at"]
            if pins["source_type"] in ("cn_gate", "cn_choice_rate"):
                self.source_data[digest] = json.loads(record["raw_bytes"])["data"]
        self.journal = _ReadJournal(self.root, **self.journal_args())
        self.read()

    def journal_args(self):
        return dict(identity=self.scope, checkpoint=None, gate=self.gate, clock=lambda: self.now,
                    read_state=self.state, checkpoint_store=self.checkpoint_store)

    def read(self):
        with self.journal._operation() as (history, _, _):
            self.history = history
        self.research = read_cn_research(
            self.workbench, **self.args, journal_checkpoint=self.history.last_digest,
        )
        self.graph = self.research["source_graph"]
        self.rubric = self.screening_pin()
        self.rate, self.rate_pin = self.read_rate()
        self.decisions = []
        self.proofs = {}
        self.parent = _EMPTY_PARENT
        directory = _path_info(self.effects, stat.S_ISDIR, absent=True)
        files = set(self.effects.iterdir()) if directory else set()
        for attempt_id, attempt in self.history.attempts.items():
            if attempt["intent"]["domain"] != "cn_choice":
                continue
            path = self.effects / (attempt_id + ".choice")
            proof = self.effect_proof(attempt, path) if path in files else None
            files.discard(path)
            if proof:
                self.proofs[attempt_id] = proof
            data = attempt["receipt_bytes"]
            if data is not None:
                receipt = json.loads(data)
                _require(proof is not None and all(receipt[k] == v
                         for k, v in proof["receipt"].items()), _CORRUPT)
                self.parent = receipt["parent_after"]
                self.decisions.append(receipt)
        _require(not files, _CORRUPT)
        self.current = self.decisions[-1]["data"] if self.decisions else None

    def screening_pin(self):
        rows = [row for row in self.graph["sources"] if row["source_type"] == "cn_rubric"]
        return rows[0] if len(rows) == 1 else None

    def read_rate(self):
        if self.rubric is None:
            return None, None
        latest = {}
        for digest, (pins, recorded) in self.source_pins.items():
            if pins["source_type"] == "cn_choice_rate":
                latest[pins["source_id"]] = digest, pins, recorded
        rows = [(digest, pins) for digest, pins, recorded in latest.values()
                if all(pins[k] == self.rubric[k] for k in
                       ("decision_id", "parent_decision_id", "rule_version"))
                and _at(recorded) <= _at(self.cutoff) and _active(pins, self.now)
                and _at(pins["received_at"]) <= _at(pins["cutoff"]) <= _at(self.cutoff)]
        if len(rows) != 1:
            return None, None
        digest, _ = rows[0]
        rate = self.source_data[digest]
        fields = ("n", "d", "rate_limit_bps", "comparator")
        _require(set(rate) == set(fields) | {"source_ref"}, "CN_INVALID_RATE")
        validate_key(rate["source_ref"])
        return evaluate_cn_rate(*(rate[k] for k in fields)), digest

    def effect_proof(self, attempt, path):
        raw = _read_file(path)
        data = json.loads(raw)
        expected = self.effect(attempt, data.get("recorded_at"))
        _require(raw == semantic_json_bytes(expected), _CORRUPT)
        recorded = _at(data["recorded_at"])
        _require(recorded <= _at(self.now), "CLOCK_ROLLBACK")
        _require(recorded == _at(attempt["reserved_at"]), _CORRUPT)
        _require(attempt["intent"]["parent"] == self.parent, _CORRUPT)
        digest = raw_sha256(raw)
        receipt = _receipt(data, digest)
        return {
            "scope": self.scope.copy(), "attempt_id": attempt["attempt_id"], "key": attempt["key"],
            "intent_sha256": attempt["intent_sha256"], "external_pins": attempt["external_pins"],
            "effect_byte_sha256": digest, "effect_recorded_at": data["recorded_at"],
            "effect_parent": attempt["intent"]["parent"], "effect_decision_sha256": digest,
            "receipt": receipt,
        }

    def effect(self, attempt, recorded_at):
        return {"scope": self.scope.copy(), "attempt_id": attempt["attempt_id"],
                "recorded_at": recorded_at, "key": attempt["key"], "intent": attempt["intent"],
                "external_pins": attempt["external_pins"]}

    def screen(self):
        if self.rubric is None:
            return None
        row = self.rubric
        return {
            "decision_id": row["decision_id"], "parent_decision_id": row["parent_decision_id"],
            "rule_version": row["rule_version"], "cutoff": self.cutoff,
            "gate_sources": [item["source_byte_sha256"] for item in self.graph["sources"]
                             if item["source_type"] == "cn_gate"],
        }

    def successor(self, prior):
        current = self.screen()
        return bool(prior and current and current["rule_version"] == prior["rule_version"]
                    and current["parent_decision_id"] == prior["decision_id"]
                    and current["decision_id"] != prior["decision_id"]
                    and _at(current["cutoff"]) > _at(prior["cutoff"]))

    def sourced_hit(self, prior):
        current = self.screen()
        previous_refs = {self.source_data[d]["source_ref"] for d in prior["gate_sources"]}
        # A renewal can move the active rate to a new decision. Earlier
        # rate revisions can still be the provenance of the reported loss.
        scope_fields = ("decision_id", "parent_decision_id", "rule_version")
        rate_scopes = {tuple(screen[k] for k in scope_fields) for screen in (prior, current)}
        previous_refs.update(
            self.source_data[digest]["source_ref"]
            for digest, (pins, recorded) in self.source_pins.items()
            if pins["source_type"] == "cn_choice_rate"
            and tuple(pins[k] for k in scope_fields) in rate_scopes
            and _at(recorded) <= _at(self.cutoff)
            and _at(pins["received_at"]) <= _at(pins["cutoff"]) <= _at(self.cutoff)
        )
        for digest in current["gate_sources"]:
            gate = self.source_data[digest]
            pins, recorded = self.source_pins[digest]
            if (gate["hit"] is True and gate["gate"] in self.research["hit_gates"]
                    and gate["gate"] in GATES and gate["source_ref"] not in previous_refs
                    and pins["decision_id"] == self.rubric["decision_id"]
                    and pins["parent_decision_id"] == prior["decision_id"]
                    and min(_at(pins["observed_at"]), _at(recorded)) > _at(prior["cutoff"])
                    and _active(pins, self.now)):
                return True
        return False

    def block(self, choice, stop, prior):
        if self.rubric is None:
            return "CN_SCREENING_REQUIRED"
        pins, _ = self.source_pins[self.rubric["source_byte_sha256"]]
        if not _active(pins, self.now):
            return "CN_SCREENING_EXPIRED"
        if choice == "defer" and any(
            not _active(self.source_pins[row["source_byte_sha256"]][0], self.now)
            for row in self.graph["sources"]
        ):
            return "CN_SCREENING_EXPIRED"
        if _SUPERSEDED_REASONS.intersection(self.research["reason_codes"]):
            return "CN_SCREENING_SUPERSEDED"
        if prior and prior["system_block"]:
            return "CN_ACTIVE_SYSTEM_STOP"
        old_screen = prior["screening"] if prior else None
        if stop:
            if (self.research["state"] == _STOP and self.successor(old_screen)
                    and self.sourced_hit(old_screen)):
                return _PENDING if self.history.pending else None
            return "CN_SOURCED_STOP_REQUIRED"
        if self.research["state"] == _STOP:
            return "CN_ACTIVE_SYSTEM_STOP"
        if prior and prior["actor_choice"] == "defer" and not self.successor(old_screen):
            return "CN_CURRENT_DEFER"
        if prior and old_screen != self.screen() and not self.successor(old_screen):
            return "CN_SCREENING_SUPERSEDED"
        if self.history.pending:
            return _PENDING
        if choice == "prepare":
            if self.research["state"] != "READY_FOR_OFFLINE_TRIAL_REVIEW":
                return "CN_PREPARATION_BLOCKED"
            if self.rate is None:
                return "CN_RATE_UNKNOWN"
            if self.rate:
                return "CN_RATE_BREACHED"
        return None

    def graph_sha(self, journal_pin):
        return semantic_sha256({**self.graph, "journal_checkpoint": journal_pin})

    def request(self, choice, reason, stop, parent, prior, journal_pin):
        graph_sha = self.graph_sha(journal_pin)
        fields = {
            "parent_decision_id": prior["decision_id"] if prior else None,
            "expected_revision": parent["revision"], "rule_version": self.rubric["rule_version"],
            "source_graph_sha256": graph_sha, "choice": choice, "reason_id": reason,
        }
        binding = {"request": fields, "parent": parent, "rate_source": self.rate_pin,
                   "system_block": _STOP if stop else None}
        digest = semantic_sha256(binding)
        return {**fields, "decision_id": digest[:32], "preview_sha256": digest}

    def state(self, intent, _now):
        if intent is None:
            return {"parent": self.parent, "external_pins": {"source_graph": semantic_sha256(self.graph)},
                    "linked_cutoffs": [self.cutoff], "block": None}
        choice = intent["choices"]
        external = {"source_graph": intent["source_graph_sha256"]}
        if choice["rate_source"] is not None:
            external["rate_source"] = choice["rate_source"]
        return {"parent": self.parent, "external_pins": external,
                "linked_cutoffs": [choice["screening"]["cutoff"]], "block": None}

    def proposal(self, choice, reason, stop):
        validate_key(reason)
        _require(choice in ("prepare", "defer") or (choice is None and stop), "CN_INVALID_CHOICE")
        code = self.block(choice, stop, self.current)
        _require(code is None, code)
        return self.request(choice, reason, stop, self.parent, self.current, self.history.last_digest)

    def commit(self, payload, key, stop):
        validate_key(key)
        _require(type(payload) is dict and set(payload) == _REQUEST, "CN_INVALID_CHOICE")
        for field in ("decision_id", "parent_decision_id"):
            validate_decision_id(payload[field], site_profile=SITE, initial_cn_choice=field.startswith("parent"))
        validate_expected_revision(payload["expected_revision"])
        validate_key(payload["rule_version"])
        validate_key(payload["reason_id"])
        for field in ("preview_sha256", "source_graph_sha256"):
            validate_preview_sha256(payload[field])
        choice = payload["choice"]
        _require(choice is None if stop else choice in ("prepare", "defer"), "CN_INVALID_CHOICE")
        attempt = self.history.attempts.get(self.history.keys.get(key))
        if attempt is not None:
            saved = attempt["intent"]
            values = saved["choices"]
            _require(saved["domain"] == "cn_choice" and values["request"] == payload
                     and (values["system_block"] is not None) == stop, _CONFLICT)
            _require(attempt["receipt_bytes"] is not None, _PENDING)
            _require(attempt["terminal_sequence"] == self.history.count, _STALE)
            prior = self.decisions[-2]["data"] if len(self.decisions) > 1 else None
            parent, journal_pin = saved["parent"], values["journal_pin"]
        else:
            _require(not any(item["intent"]["domain"] == "cn_choice"
                             and item["intent"]["choices"]["request"] == payload
                             for item in self.history.attempts.values()
                             if item["receipt_bytes"] is not None), _CONFLICT)
            _require(not self.history.pending, _PENDING)
            prior, parent, journal_pin = self.current, self.parent, self.history.last_digest
        _require(payload["parent_decision_id"] == (prior["decision_id"] if prior else None)
                 and payload["expected_revision"] == parent["revision"], _STALE)
        code = self.block(choice, stop, prior)
        _require(code is None, code)
        _require(payload == self.request(choice, payload["reason_id"], stop, parent, prior, journal_pin),
                 _STALE)
        if attempt is None:
            draft = self.research["seller_mapping"] if choice == "prepare" else None
            saved = {
                "domain": "cn_choice", "operation": "system_stop" if stop else "record",
                "channel": None, "decision_id": payload["parent_decision_id"], "parent": parent,
                "source_graph_sha256": payload["source_graph_sha256"], "preview_sha256": payload["preview_sha256"],
                "choices": {
                    "request": payload, "decision_id": payload["decision_id"],
                    "parent_decision_id": payload["parent_decision_id"], "choice": choice,
                    "reason_id": payload["reason_id"], "rule_version": payload["rule_version"],
                    "system_block": _STOP if stop else None, "screening": self.screen(),
                    "rate_source": self.rate_pin, "draft": draft, "journal_pin": journal_pin,
                },
            }
        return open_journal(self.root, **self.journal_args()).commit(key, saved, self.publish)

    def publish(self, attempt_id, now):
        with self.journal._operation() as (history, _, _):
            attempt = history.attempts[attempt_id]
        content = semantic_json_bytes(self.effect(attempt, now))
        self.effects.mkdir(exist_ok=True)
        _path_info(self.effects, stat.S_ISDIR)
        path = self.effects / (attempt_id + ".choice")
        descriptor, filename = mkstemp(prefix=".m3-cn-choice-", dir=self.root)
        stage = Path(filename)
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            if os.name == "nt":
                os.rename(stage, path)
            else:
                os.link(stage, path)
        finally:
            stage.unlink(missing_ok=True)
        proof = self.effect_proof(attempt, path)
        self.parent = proof["receipt"]["parent_after"]
        return proof["receipt"]

    def inspect(self):
        last = (self.history.attempts[self.decisions[-1]["attempt_id"]]["intent"]["choices"]
                if self.decisions else None)
        active = bool(self.current and not self.history.pending
                      and self.current["actor_choice"] == "prepare"
                      and self.current["screening"] == self.screen()
                      and self.current["source_graph_sha256"] == self.graph_sha(last["journal_pin"])
                      and self.rate_pin == last["rate_source"]
                      and self.block("prepare", False, self.current) is None)
        history = []
        for index, receipt in enumerate(self.decisions):
            current = index == len(self.decisions) - 1
            reusable = active and current
            status = "CURRENT" if current and (reusable or self.current["actor_choice"] != "prepare") else "HISTORICAL"
            history.append({**receipt, "state": status, "reuse_allowed": reusable})
        return {**_FLAGS, "history": history, "pending_attempt_id": self.history.pending,
                "reuse_allowed": active, "source_graph_sha256": self.research["source_graph_sha256"],
                "system_block": _STOP if self.research["state"] == _STOP or
                (self.current and self.current["system_block"]) else None}

    def reconcile(self, attempt_id):
        validate_attempt_id(attempt_id)
        attempt = self.history.attempts.get(attempt_id)
        _require(attempt and attempt["intent"]["domain"] == "cn_choice", "M3_UNKNOWN_ATTEMPT")
        proof = self.proofs.get(attempt_id)
        pending_proof = proof is not None and attempt["receipt_bytes"] is None
        journal = open_journal(self.root, **self.journal_args()) if pending_proof else self.journal
        result = journal.reconcile(attempt_id, lambda _reservation, _now: proof)
        if not proof:
            return {**result, "block": _PENDING}
        if pending_proof:
            self.read()
        if attempt_id != self.decisions[-1]["attempt_id"]:
            return {**result, "block": "M3_BLOCKED_HISTORICAL"}
        view = self.inspect()
        if view["system_block"] is not None:
            block = view["system_block"]
        elif self.rubric is None:
            block = "CN_SCREENING_REQUIRED"
        elif (self.current["screening"] != self.screen()
              or _SUPERSEDED_REASONS.intersection(self.research["reason_codes"])):
            block = "CN_SCREENING_SUPERSEDED"
        elif self.current["actor_choice"] == "defer":
            block = "CN_CURRENT_DEFER"
        else:
            block = self.block("prepare", False, self.current)
            if block is None and not view["reuse_allowed"]:
                block = _STALE
        return {**result, "block": block}


def _operate(workbench, action, *, workspace_root=None, identity=None, context=None,
             source_checkpoint=None, checkpoint_store=None, cutoff=None, now=None):
    if workspace_root is None:
        _require(all(value is None for value in (
            identity, context, source_checkpoint, checkpoint_store, cutoff, now,
        )), "CN_WORKSPACE_REQUIRED")
        return None
    try:
        with workbench.gate:
            return action(_Choice(workbench, workspace_root, identity, context, source_checkpoint,
                                  checkpoint_store, cutoff, now))
    except IdentityError as error:
        if isinstance(error, CNChoiceError):
            raise
        code = "CLOCK_ROLLBACK" if error.code == "clock_rollback" else error.code
        raise CNChoiceError(code) from error
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise CNChoiceError("CN_INVALID_CUSTODY") from error


def preview_cn_choice(workbench, *, choice, reason_id, system_stop=False, **custody):
    """Return exact commit fields using trusted local pins, without disk writes."""
    _require(type(system_stop) is bool and (not system_stop or choice is None), "CN_INVALID_CHOICE")
    return _operate(workbench, lambda case: case.proposal(choice, reason_id, system_stop), **custody)


def record_cn_choice(workbench, payload, *, idempotency_key, **custody):
    """Commit an explicit prepare or defer and return the original journal receipt."""
    return _operate(workbench, lambda case: case.commit(payload, idempotency_key, False), **custody)


def record_cn_system_stop(workbench, payload, *, idempotency_key, **custody):
    """Commit a trusted, separately sourced red-line renewal."""
    return _operate(workbench, lambda case: case.commit(payload, idempotency_key, True), **custody)


def read_cn_choices(workbench, **custody):
    """Inspect immutable choices at recorded times and current reuse eligibility."""
    return _operate(workbench, lambda case: case.inspect(), **custody)


def reconcile_cn_choice(workbench, attempt_id, **custody):
    """Link the exact durable local effect, with no business execution on recovery."""
    return _operate(workbench, lambda case: case.reconcile(attempt_id), **custody)
