"""Checkpoint A HTTP orchestration over explicitly configured local custody."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json

from workflow_m1_decision import DecisionError
from workflow_m2_context import BindingError
from workflow_m3_identity import IdentityError, offline_flags, semantic_sha256, validate_case_id, validate_key
from workflow_m3_sources import SourceError, _QA_PREFIXES
from workflow_m3_transport import RouteError as WireError, request


_INVALID = "M3_INVALID_EVIDENCE"
_CORRUPT = "M3_CORRUPT_HISTORY"
_HISTORICAL = "M3_BLOCKED_HISTORICAL"
_INELIGIBLE = "M3_BLOCKED_INELIGIBLE_DECISION"
_RENEWAL = "M3_RENEWAL_REQUIRED"
_STALE = "M3_STALE_PREVIEW"
_CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
_PENDING = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
_STOP = "ELIMINATE_RED_LINE"
_CLOCK_MAX = datetime.max.replace(tzinfo=timezone.utc)
_ERRORS = {
    "m1_workspace_required": (409, "A configured local workspace is required."),
    "m1_conflict": (409, "Refresh the local case selection."),
    _CORRUPT: (422, "The stored history could not be verified."),
    "CLOCK_ROLLBACK": (422, "The local clock precedes recorded evidence."),
    _INVALID: (422, "The requested operation or its evidence is invalid."),
    _HISTORICAL: (409, "This decision is historical."),
    _INELIGIBLE: (422, "The current decision does not allow this operation."),
    _RENEWAL: (409, "A screening renewal requires a current decision."),
    _STALE: (409, "Refresh the preview before submitting."),
    _CONFLICT: (409, "The submission conflicts with a stored attempt."),
    _PENDING: (409, "Resolve the pending attempt before submitting."),
    "internal_error": (500, "The local workbench could not complete the request."),
}


class RouteError(Exception):
    def __init__(self, code, field=None):
        self.code = code
        self.status, self.message = _ERRORS[code]
        self.field = field
        super().__init__(self.message)

    def response_body(self):
        body = {**offline_flags(), "error": {"code": self.code, "message": self.message}}
        if self.field:
            body["field_errors"] = [self.field]
        return body


@dataclass(frozen=True)
class CaseConfig:
    """Trusted local intake supplies the stable case, screening and custody pins.

    CN intake replaces the configuration under the gate when it pins a new
    linked screening. PH intake supplies the independently bound screenings.
    The logical identity and its case ID are also the stores' immutable scope.
    """

    identity: dict
    screening_id: str
    sources: object
    journal_checkpoint: object
    content_checkpoint: object
    cn_context: dict | None = None
    cn_cutoff: str | None = None
    cn_listing_checkpoint: object = None
    ph_bindings: dict | None = None
    ph_envelope_sha256: str | None = None
    cn_reason_ids: frozenset[str] = frozenset()

    def checked(self, app):
        name = app.root.name
        if (self.identity["profile"] != name
                or not any(name.startswith(p) and len(name) > len(p) for p in _QA_PREFIXES)):
            raise ValueError("M3 requires a disposable synthetic profile.")
        validate_case_id(self.identity["case_id"])
        validate_case_id(self.screening_id)
        if self.identity["scope"] != "synthetic_offline":
            raise ValueError("M3 requires synthetic offline custody.")
        if self.identity["site_profile"] == "TK/PH":
            if app.m1 is None or not self.ph_bindings:
                raise ValueError("M3 PH requires an independently bound seller mapping.")
        elif (self.identity["site_profile"] != "CN/Douyin" or self.cn_context is None
              or self.cn_cutoff is None or self.cn_listing_checkpoint is None):
            raise ValueError("M3 CN requires an independently bound screening.")
        if not isinstance(self.cn_reason_ids, frozenset):
            raise ValueError("M3 CN reason references must be immutable.")
        for reason in self.cn_reason_ids:
            validate_key(reason)
        return self


class Route:
    def __init__(self, app, config=None):
        self.app = app
        self.config = config.checked(app) if config is not None else None
        if self.config is not None:
            with app.gate:
                try:
                    self.preflight(self.screening(), app.m1_clock())
                except (RouteError, IdentityError, BindingError):
                    # Keep the configured profile inspectable after invalid local custody.
                    # Every request independently verifies its current state before use.
                    pass

    def screening(self):
        config = self.config
        if config.identity["site_profile"] == "CN/Douyin":
            return config.screening_id
        from workflow_m3_ph import AMBIGUOUS, SWAPPED, _latest

        try:
            screening, link = _latest(self.app.m1, config.screening_id, config.identity, _CLOCK_MAX)
            if link is None or config.ph_bindings.get(screening) != config.identity:
                raise RouteError("m1_conflict")
        except (IdentityError, OSError, ValueError, KeyError) as error:
            if isinstance(error, (IdentityError, BindingError)) and error.code not in (AMBIGUOUS, SWAPPED):
                raise domain_error(error) from None
            raise RouteError("m1_conflict") from None
        return screening

    def handle(self, screening):
        return semantic_sha256({
            "scope": self.config.identity, "profile_path": str(self.app.root),
            "screening": screening,
        })[:32]

    def capability(self):
        if self.config is None:
            return {}
        with self.app.gate:
            try:
                screening = self.screening()
            except RouteError:
                return {"m3_cases": []}
            return {"m3_cases": [{"case_id": self.handle(screening),
                                  "line": self.config.identity["site_profile"], "screening": screening}]}

    def dispatch(self, handler):
        action, payload = request(handler)
        with self.app.gate:
            now = self.app.m1_clock()
            if self.config is None:
                raise RouteError("m1_workspace_required")
            screening = self.screening()
            if payload["case_id"] != self.handle(screening):
                raise RouteError("m1_conflict")
            try:
                case = self.preflight(screening, now)
                if action == "case":
                    return case.inspect(payload.get("idempotency_key"))
                if action == "reconcile":
                    result = case.reconcile(payload["attempt_id"])
                else:
                    result = case.transition(action, payload)
                if result.get("created"):
                    current = self.preflight(screening, now)
                    result.update(revision=current.revision, preview_sha256=current.preview,
                                  decision_id=current.current)
                return result
            except (IdentityError, BindingError) as error:
                raise domain_error(error) from None
            except RouteError:
                raise
            except Exception:
                raise RouteError("internal_error") from None

    def preflight(self, screening, now):
        from workflow_m3_content import _Content

        config = self.config
        cn = ph = None
        if config.identity["site_profile"] == "CN/Douyin":
            cn = {"context": config.cn_context, "cutoff": config.cn_cutoff,
                  "effect_checkpoint_store": config.cn_listing_checkpoint}
        else:
            ph = {"screening": config.screening_id, "case_bindings": config.ph_bindings,
                  "request_envelope_sha256": config.ph_envelope_sha256}
        try:
            content = _Content(self.app, self.app.root.parent, config.identity,
                               config.journal_checkpoint, config.content_checkpoint,
                               config.sources.checkpoint, now, cn, ph)
        except (DecisionError, OSError, KeyError, TypeError, AttributeError):
            raise RouteError(_CORRUPT) from None
        return Case(content, screening, self.handle(screening), config.sources.checkpoint, config.cn_reason_ids)


def domain_error(error, field=None):
    cause = error
    while cause is not None:
        if isinstance(cause, SourceError) and cause.code in (
            "custody_checkpoint_mismatch", "invalid_source_directory_contents", "source_directory_changed",
            "invalid_source_event", "source_byte_hash_mismatch", "event_byte_hash_mismatch",
        ):
            return RouteError(_CORRUPT)
        cause = cause.__cause__
    code = error.code
    if code.lower().endswith("clock_rollback"):
        code = "CLOCK_ROLLBACK"
    elif code in ("identity_mismatch", "decision_lineage_mismatch"):
        code = "m1_conflict"
    elif code in ("CN_ACTIVE_SYSTEM_STOP", "CN_CURRENT_DEFER"):
        code = _INELIGIBLE
    elif code in ("CN_SCREENING_SUPERSEDED", "M3_CONTENT_RENEWAL_REQUIRED"):
        code = _RENEWAL
    elif code not in _ERRORS:
        code = _INVALID
    return RouteError(code, field if code == _INVALID else None)


# Wire names are also the domain intent names, except for the single choice intent.
_OPERATIONS = {
    "cn_choice": "cn_choice", "cn_listing": "cn_listing", "content_v1": "content",
    "observe": "content", "content_v2": "content",
}


class Case:
    def __init__(self, content, screening, handle, source_checkpoint, cn_reason_ids):
        self.content = content
        self.listing = content.listing
        self.choice = self.listing.case if self.listing else None
        self.history = content.history
        self.handle, self.screening = handle, screening
        self.current = content.current
        self.decision = content.decisions.get(self.current)
        self.cn_reason_ids = cn_reason_ids
        self.cn_view = self.choice.inspect() if self.choice else None
        if self.choice:
            pin = self.choice.screen()
            if (pin is not None and pin["decision_id"] != screening
                    or "decision_lineage_mismatch" in self.choice.research["reason_codes"]):
                raise RouteError("m1_conflict")
        self.block = self.lifecycle(self.decision)
        self.revision = self.history.count
        self.preview = semantic_sha256({
            "case_id": handle, "decision": self.decision, "source_checkpoint": source_checkpoint,
            "journal": self.history.last_digest, "revision": self.revision,
            "ph": content.ph_view["sha256"] if not self.choice else None,
            "cn": self.choice.research["source_graph_sha256"] if self.choice else None,
        })

    def cn_prepare_block(self):
        if "rubric_stale" in self.choice.research["reason_codes"]:
            return "CN_SCREENING_EXPIRED"
        block = self.choice.block("prepare", False, self.choice.current)
        if block is not None or self.decision is None:
            return block
        attempt = self.history.attempts[self.choice.decisions[-1]["attempt_id"]]
        terms = attempt["intent"]["choices"]
        graph = self.choice.graph | {"journal_checkpoint": terms["journal_pin"]}
        if (self.decision["screening"] != self.choice.screen()
                or self.choice.rate_pin != terms["rate_source"]
                or not any(semantic_sha256(graph | {"source_checkpoint": checkpoint})
                           == self.decision["source_graph_sha256"]
                           for checkpoint in self.content.screening_checkpoints)):
            return _STALE
        return None

    def lifecycle(self, decision):
        if (self.cn_view and self.cn_view["system_block"] == _STOP
                or decision and decision["system_block"]):
            return _INELIGIBLE
        if not self.choice:
            from workflow_m3_ph import WITHDRAWN

            if (self.content.ph_view["reason"] == WITHDRAWN
                    and (not decision or decision["actor_choice"] != "defer")):
                return _INELIGIBLE
        if decision:
            decision_screen = (decision["screening"]["decision_id"] if self.choice
                               else decision["source_task_ids"]["screening"])
            if decision_screen != self.screening:
                return _RENEWAL
            if decision["actor_choice"] != "prepare":
                return _INELIGIBLE
        return None

    def membership(self, decision_id, *, initial=False):
        if decision_id is None:
            if not initial or self.choice is None or self.current is not None:
                raise RouteError(_INVALID, "decision_id")
        elif decision_id not in self.content.decisions:
            raise RouteError(_INVALID, "decision_id")
        elif decision_id != self.current:
            raise RouteError(_HISTORICAL)
        if self.block:
            raise RouteError(self.block)

    def format(self, result):
        result = dict(result)
        raw = result.pop("receipt_bytes", None)
        if raw is not None:
            result["receipt"] = json.loads(raw)
            if result["receipt"]["outcome"] == "FAILED" and result.get("status") != "HISTORICAL":
                result["status"] = "TERMINAL_FAILURE"
        if "request" in result:
            request_fields = dict(result["request"])
            request_fields["case_id"] = self.handle
            request_fields["choices"] = request_fields.pop("choice")
            result["request"] = request_fields
        return {**result, **offline_flags(), "case_id": self.handle, "line": self.content.site,
                "screening": self.screening, "revision": self.revision, "preview_sha256": self.preview,
                "decision_id": result.get("decision_id", self.current)}

    def attempt_view(self, attempt):
        raw = attempt["receipt_bytes"]
        owner = self.attempt_decision(attempt)
        historical = owner is not None and (owner != self.current or self.block is not None)
        domain = attempt["intent"]["domain"]
        if raw is not None and domain == "cn_choice" and self.cn_prepare_block() not in (None, _PENDING):
            historical = True
        if not historical and domain == "content":
            return self.content.inspect(attempt["attempt_id"])
        if not historical and attempt["intent"]["domain"] == "cn_listing":
            return self.listing.inspect(attempt["attempt_id"])
        if historical:
            status = "HISTORICAL"
        else:
            status = "SETTLED" if raw is not None else "UNCERTAIN"
        return {"attempt_id": attempt["attempt_id"], "decision_id": owner, "status": status,
                "receipt_bytes": raw, "created": False, "reuse_allowed": status == "SETTLED"}

    def attempt_decision(self, attempt):
        intent = attempt["intent"]
        if intent["domain"] == "cn_choice" and attempt["receipt_bytes"] is not None:
            return intent["choices"]["decision_id"]
        return intent["decision_id"]

    def inspect(self, key):
        decision_history = list(self.content.decisions.values())
        view = self.content.inspect(None)
        choice_block = self.cn_prepare_block() if self.choice else None
        if choice_block:
            view.update(status="BLOCKED", block=choice_block, reuse_allowed=False)
        elif self.choice and self.current is None:
            view.update(status="READY", block=None, reuse_allowed=False)
        eligibility = self.block or choice_block or view["block"]
        if self.history.pending and eligibility in (None, _PENDING):
            view.update(status="UNCERTAIN", block=_PENDING, reuse_allowed=False)
        if self.block:
            view.update(status="HISTORICAL" if decision_history else "BLOCKED",
                        block=self.block, reuse_allowed=False)
        history = [{"decision": row,
                    "status": "CURRENT" if row["decision_id"] == self.current
                    and eligibility in (None, _PENDING) else "HISTORICAL",
                    "reuse_allowed": bool(row["decision_id"] == self.current and eligibility is None
                                          and self.history.pending is None
                                          and row["actor_choice"] == "prepare")}
                   for row in decision_history]

        def attempt_view(attempt):
            result = self.attempt_view(attempt)
            if self.history.pending:
                result["reuse_allowed"] = False
            return self.format(result)

        refs = [(pins["source_type"], pins["source_id"], digest)
                for digest in self.content.latest.values()
                for pins, _ in (self.content.records[digest],)]
        lookup = self.history.attempts.get(self.history.keys.get(key))
        view.update(history=history, source_refs=refs, blockers=[view["block"]] if view["block"] else [],
                    attempts=[attempt_view(a) for a in self.history.attempts.values()],
                    lookup=attempt_view(lookup) if lookup else None)
        if not self.choice:
            view["listing"] = self.content.ph_view["listing"]
            view["listing_history"] = self.content.ph_view["history"]
        return self.format(view)

    def reconcile(self, attempt_id):
        attempt = self.history.attempts.get(attempt_id)
        if attempt is None:
            raise RouteError(_INVALID, "attempt_id")
        domain = attempt["intent"]["domain"]
        self.membership(self.attempt_decision(attempt), initial=domain == "cn_choice")
        if domain == "cn_choice":
            self.check_choice_repair(attempt)
            result = self.choice.reconcile(attempt_id)
        elif domain == "cn_listing":
            view = self.listing.inspect(attempt_id)
            if view["block"] not in (None, _PENDING):
                raise RouteError(_STALE if view["block"] == _STALE else _INVALID, "attempt_id")
            result = self.listing.reconcile(attempt_id)
        elif domain == "content":
            result = self.content.inspect(attempt_id, reconcile=True)
        else:
            raise RouteError(_INVALID, "attempt_id")
        return self.format(result)

    def transition(self, action, payload):
        operation = payload["operation"]
        choices = payload["choices"]
        decision = payload["decision_id"]
        domain = _OPERATIONS[operation]
        self.membership(decision, initial=domain == "cn_choice")
        if domain != "content" and self.choice is None:
            raise RouteError(_INVALID, "operation")
        key = payload.get("idempotency_key")
        saved = self.history.attempts.get(self.history.keys.get(key))
        native = {"case_id": self.content.scope["case_id"], "operation": operation,
                  "decision_id": decision, "choice": choices,
                  "expected_revision": payload["expected_revision"], "preview_sha256": payload["preview_sha256"]}
        try:
            if domain == "cn_choice":
                return self.format(self.choose(action, native, key))
            if action == "event":
                if domain == "content":
                    self.check_content_event(native, saved)
                result = (self.listing.commit(native, key) if domain == "cn_listing"
                          else self.content.commit(native, key))
            else:
                result = (self.listing.preview(choices, decision) if domain == "cn_listing"
                          else self.content.validate(decision, operation, choices))
                self.check_preview(native, result["request"])
                result.setdefault("status", "READY")
                result.setdefault("created", False)
            return self.format(result)
        except IdentityError as error:
            raise domain_error(error, "choices") from None

    def check_choice_repair(self, attempt):
        from workflow_m3_cn_choice import _active

        choice = self.choice
        intent = attempt["intent"]
        terms = intent["choices"]
        if attempt["receipt_bytes"] is not None:
            block = self.cn_prepare_block()
            if block:
                raise domain_error(IdentityError(block), "attempt_id")
            return
        if attempt["attempt_id"] not in choice.proofs:
            return
        block = choice.block(terms["choice"], False, choice.current)
        if block not in (None, _PENDING, "CN_SCREENING_SUPERSEDED"):
            raise domain_error(IdentityError(block), "attempt_id")
        if terms["rate_source"] is not None and not _active(
                choice.source_pins[terms["rate_source"]][0], choice.now):
            raise RouteError(_INVALID, "attempt_id")
        if (block == "CN_SCREENING_SUPERSEDED" or terms["screening"] != choice.screen()
                or intent["parent"] != choice.parent or terms["rate_source"] != choice.rate_pin
                or choice.request(terms["choice"], terms["reason_id"], False, choice.parent,
                                  choice.current, terms["journal_pin"]) != terms["request"]):
            raise RouteError(_STALE)
        if terms["choice"] == "prepare" and (
                choice.rate is not False or set(choice.research["reason_codes"]) - {"journal_unresolved"}):
            raise RouteError(_INVALID, "attempt_id")
        self.check_reason(terms["reason_id"], field="attempt_id")

    def check_content_event(self, request, saved):
        content = self.content
        decision, operation, choices = (request[k] for k in ("decision_id", "operation", "choice"))
        anchor = content.anchor(self.decision)
        if anchor["listing_sha256"] is None:
            raise RouteError(_INVALID, "choices")
        rows = content.rows
        parent = content.parent(anchor, rows)
        intent = saved["intent"] if saved else None
        exact = intent and (intent["domain"], intent["decision_id"], intent["operation"],
                            intent["choices"], intent["parent"]["revision"], intent["preview_sha256"]) == (
            "content", decision, operation, choices, request["expected_revision"], request["preview_sha256"])
        active = [row for row in rows if row["anchor"] == anchor]
        content.require_fresh_sources(active, when=content.now)
        if exact and not self.history.pending:
            # The domain replays against the recorded parent and checks all external pins.
            return

        journal_head = None
        pending = self.history.attempts.get(self.history.pending)
        if pending and pending["intent"]["domain"] == "content":
            journal_head = pending["external_pins"]["journal_head"]
        # Check retries against the inputs of the completed stage and the current parent.
        matching = next((i for i, row in enumerate(rows)
                         if row["anchor"] == anchor and
                         self.history.attempts[row["attempt_id"]]["intent"]["operation"] == operation
                         and (operation == "content_v1" or
                              self.history.attempts[row["attempt_id"]]["intent"]["choices"] == choices)), None)
        prior = rows if matching is None else rows[:matching]
        expected, _, _, _, _ = content.proposal(
            decision, operation, choices, anchor, prior, parent, when=content.now, journal_head=journal_head,
        )
        if request != expected:
            raise RouteError(_STALE)
        duplicate = matching is not None and self.history.attempts[
            rows[matching]["attempt_id"]]["intent"]["choices"] == choices
        if (saved and not exact) or duplicate:
            raise RouteError(_CONFLICT)
        if pending:
            raise RouteError(_PENDING)

    def check_preview(self, requested, computed):
        pin = requested["expected_revision"], requested["preview_sha256"]
        if pin not in ((self.revision, self.preview),
                       (computed["expected_revision"], computed["preview_sha256"])):
            raise RouteError(_STALE)

    def check_reason(self, reason, field="choices.reason_id"):
        if reason not in self.cn_reason_ids:
            raise RouteError(_INVALID, field)

    def choose(self, action, native, key):
        values = native["choice"]
        self.check_reason(values["reason_id"])
        proposed = self.choice.proposal(values["choice"], values["reason_id"], False)
        if action == "event":
            if (native["expected_revision"], native["preview_sha256"]) != (
                    proposed["expected_revision"], proposed["preview_sha256"]):
                raise RouteError(_STALE)
            return self.choice.commit(proposed, key, False)
        self.check_preview(native, proposed)
        return {"status": "READY", "created": False, "request": native | {
            "expected_revision": proposed["expected_revision"], "preview_sha256": proposed["preview_sha256"],
        }}
