"""Read M2 bindings from the existing local M1 evidence stores.

Both entry points accept a caller-sampled clock under the shared Workbench
gate or sample it once inside the gate. Callers that act on a binding must
hold that same gate through the action.
"""

import os

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp, task_id
from workflow_m1_decision import DecisionConflict, STOP
from workflow_m1_seller_mapping import LINK, digest


class BindingError(ValueError):
    """A stable local rejection code for the calling workflow."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _draft_pins(record, decision_sha256, inspected):
    draft = inspected["draft"]
    return {
        "workspace_id": record["seller_identity"]["workspace_id"],
        "loop_product_id": record["loop_product_id"],
        "screening": record["source_task_ids"]["screening"],
        "decision_id": record["decision_id"],
        "decision_revision": record["decision_revision"],
        "decision_sha256": decision_sha256,
        "source_task_ids": record["source_task_ids"],
        "result_sha256": record["result_sha256"],
        "mapping_revision": record["mapping_revision"],
        "dossier_version": draft["dossier_version"],
        "draft_task_id": draft["task_id"],
        "draft_sha256": digest(encode(draft)),
        "seller_source_sha256": draft["seller_source_sha256"],
        "seller_identity": record["seller_identity"],
        "draft_state": inspected["state"],
        "state": draft["state"],
        "reuse_allowed": inspected["state"] == "CURRENT",
    }


def _inspect(workbench, screening, decision_id, now):
    mapping = workbench.m1
    if mapping is None:
        raise BindingError("M1_WORKSPACE_REQUIRED")

    task_id(screening, "Screening")
    if decision_id is not None:
        task_id(decision_id, "Customer decision")
    path = mapping.tasks / screening / LINK
    if not os.path.lexists(path):
        raise BindingError("FOREIGN_BINDING")

    try:
        link, _ = mapping._read_link(screening)
    except DecisionConflict as error:
        raise BindingError("INVALID_EVIDENCE") from error
    if os.path.lexists(mapping._claim({**link, "previous_screening": screening})):
        raise BindingError("SUPERSEDED_SCREENING")

    case = link["loop_product_id"]
    decisions = mapping.decisions
    history = decisions._history(decisions._case(case))
    current = history[-1][0] if history else None
    clock = stamp(now)
    if clock < stamp(link["cutoff"]) or (current and clock < stamp(current["recorded_at"])):
        raise BindingError("CLOCK_ROLLBACK")

    # Resolve at the pinned cutoff first so only verified expiry can take the
    # historical path. Other failures from SellerMapping.read fail closed.
    _, _, fields = mapping._resolve(screening, link["cutoff"])
    fresh = all(clock < stamp(row["valid_until"]) for row in fields["evidence_times"].values())
    if fresh:
        fields = mapping.read(screening, now=now)

    route = workbench.m1_draft
    route._verify_historical_receipts(None, [record for record, _ in history])
    drafts = []
    active = None
    for record, decision_hash in history:
        # An expired latest link still has immutable receipts. Passing a
        # nonmatching screening selects M1's historical verification path.
        inspected = route.store.inspect(case, record["decision_id"], mode="offline", now=now,
                                        screening=screening if fresh else "")
        if inspected["draft"] is None:
            continue
        pins = _draft_pins(record, decision_hash, inspected)
        drafts.append(pins)
        if pins["reuse_allowed"] and pins["state"] == "LOCAL_SYNTHETIC_DRAFT":
            active = pins

    system_block = fields["system_block"] or (current and current["system_block"])
    if decision_id is not None and not any(record["decision_id"] == decision_id for record, _ in history):
        raise BindingError("NONMEMBER_DECISION")
    if decision_id is not None and decision_id != current["decision_id"]:
        reason = "HISTORICAL"
    elif system_block:
        reason = STOP
    elif current is None:
        reason = "NO_DECISION"
    elif current["source_task_ids"]["screening"] != screening:
        reason = "RENEWAL_PENDING"
    elif current["actor_choice"] != "prepare":
        reason = "INELIGIBLE_DECISION"
    elif not fresh:
        reason = "HISTORICAL"
    elif active is None:
        reason = "MISSING_DRAFT"
    else:
        reason = None

    return {
        "workspace_id": decisions.workspace_id,
        "loop_product_id": case,
        "screening": screening,
        "seller_identity": fields["seller_identity"],
        "screening_state": fields["screening_state"],
        "system_block": system_block,
        "current_decision_id": current and current["decision_id"],
        "fresh": fresh,
        "eligible": reason is None,
        "can_reuse": reason is None,
        "reason": reason,
        "binding": active if reason is None else None,
        "drafts": list(reversed(drafts)),
    }


def inspect_binding(workbench, screening, *, decision_id=None, now=None):
    """Expose verified current and historical receipts without writing."""
    with workbench.gate:
        try:
            sampled = workbench.m1_clock() if now is None else now
            return _inspect(workbench, screening, decision_id, sampled)
        except BindingError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
            raise BindingError("INVALID_EVIDENCE") from error


def require_active_binding(workbench, screening, *, decision_id=None, now=None):
    """Return the current pins or raise BindingError before any simulation."""
    # M1 inspect delegates CURRENT draft verification to SellerDraftStore.reuse
    # with this same clock and offline mode.
    result = inspect_binding(workbench, screening, decision_id=decision_id, now=now)
    if not result["eligible"]:
        if (
            result["reason"] == "HISTORICAL"
            and not result["fresh"]
            and (decision_id is None or decision_id == result["current_decision_id"])
        ):
            raise BindingError("EXPIRED_EVIDENCE")
        raise BindingError(result["reason"])
    return result["binding"]
