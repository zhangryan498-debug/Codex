"""Local HTTP contract for inspecting and simulating a seller listing."""

import os
import re
from types import SimpleNamespace
from urllib.parse import parse_qs

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_decision import DecisionConflict
from workflow_m1_draft_route import _json_object, _read_body
from workflow_m2_context import BindingError
from workflow_m2_fields import evaluate_fields
from workflow_m2_manifest import evaluate_manifest
from workflow_m2_policies import evaluate_policies
from workflow_m2_sources import SourceStore
from workflow_m2_variants import evaluate_variants
import workflow_m2_journal as journal
import workflow_m2_simulation as simulation


LISTING = "/api/m2/listing"
POST_OPERATIONS = {f"{LISTING}/{name}": name for name in ("validate", "dry-run", "reconcile")}
MAX_BODY = 12288
SECTION_READERS = {
    "2.1": evaluate_fields, "2.2": evaluate_manifest,
    "2.3": evaluate_variants, "2.4": evaluate_policies,
}
STATUSES = {
    journal.HISTORICAL: 409,
    journal.INELIGIBLE: 422,
    journal.CONFLICT: 409,
    journal.LOCKED: 409,
    journal.DUPLICATE: 409,
    "STALE_PREVIEW": 409,
}
MESSAGES = {
    "m2_invalid_evidence": "Local listing input or evidence is invalid or unavailable.",
    "m1_conflict": "The screening is not the active link in this workspace.",
    journal.HISTORICAL: "The decision belongs to a historical listing.",
    journal.INELIGIBLE: "The current decision does not allow a listing simulation.",
    journal.CONFLICT: "The key already identifies a different listing request.",
    journal.LOCKED: "Check the unresolved attempt before submitting again.",
    journal.DUPLICATE: "This listing already has an accepted simulation.",
    "STALE_PREVIEW": "Refresh the listing preview before submitting.",
}
FIELD_PATHS = {
    "INVALID_TITLE_CHOICE": "2.1.title",
    "INVALID_SIMULATION_EDITS": "edits",
    "INVALID_SIMULATION_SELECTIONS": "policy_selections",
    "VARIANT_INVALID_PRICE": "2.3.rows",
    "VARIANT_INVALID_PRICE_EDITS": "2.3.rows",
    "VARIANT_UNKNOWN_ROW_REFERENCE": "2.3.rows",
    "VARIANT_UNSUPPORTED_PRICE": "2.3.rows",
    "VISUAL_TITLE_MISMATCH": "2.1.title",
    "VISUAL_PRICE_MISMATCH": "2.3.rows",
    "SIMULATION_TITLE_CLAIM_DRIFT": "2.1.title",
    "SIMULATION_PRICE_CLAIM_DRIFT": "2.3.rows",
    "SIMULATION_POLICY_CLAIM_DRIFT": "2.4",
}
MISSING_SOURCES = {"MISSING_SELLER_SOURCE", "VARIANT_MISSING_SOURCE", "VISUAL_MISSING_SOURCE"}
SCREENING_CONFLICTS = {"FOREIGN_BINDING", "SUPERSEDED_SCREENING"}


class RouteError(Exception):
    def __init__(self, status, code, message, *, field_errors=()):
        super().__init__(message)
        self.status = status
        self.code = code
        self.field_errors = field_errors


def _invalid(*, field_errors=()):
    return RouteError(422, "m2_invalid_evidence", MESSAGES["m2_invalid_evidence"],
                      field_errors=field_errors)


def _headers(handler, write):
    if handler.client_address[0] != "127.0.0.1":
        raise RouteError(403, "m1_loopback_required", "M2 requires the local workbench.")
    headers = handler.headers
    expected = f"127.0.0.1:{handler.server.server_port}"
    if headers.get_all("Host", []) != [expected]:
        raise RouteError(403, "invalid_host", "Use the local workbench address.")
    origins = headers.get_all("Origin", [])
    if write and not origins:
        raise RouteError(403, "m1_same_origin_required", "Submit from the local workbench.")
    if origins and origins != ["http://" + expected]:
        raise RouteError(403, "invalid_origin", "The request must come from the local workbench.")
    if write and (headers.get_all("X-DT-Local", []) != ["1"]
                  or headers.get_all("Content-Type", []) != ["application/json"]):
        raise RouteError(403, "invalid_request", "Submit a JSON request from the local workbench.")


def _body_waiting(handler):
    connection = handler.connection
    previous = connection.gettimeout()
    try:
        connection.settimeout(0.05)
        return bool(handler.rfile.peek(1))
    except (BlockingIOError, TimeoutError):
        return False
    finally:
        connection.settimeout(previous)


def _framing(handler, write):
    # The M2 API handles one request per connection. Buffered extra bytes
    # cannot become a second request or be silently accepted as a body.
    handler.close_connection = True
    lengths = handler.headers.get_all("Content-Length", [])
    try:
        if handler.headers.get_all("Transfer-Encoding", []):
            raise ValueError
        if not write:
            if lengths not in ([], ["0"]) or _body_waiting(handler):
                raise ValueError
            return None
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise ValueError
        length = int(lengths[0].lstrip("0") or "0")
        if not 2 <= length <= MAX_BODY:
            raise ValueError
        payload = _json_object(_read_body(handler, length))
        # Reject lone JSON surrogate escapes and non-finite numeric overflow.
        encode(payload)
        if _body_waiting(handler):
            raise ValueError
        return payload
    except (ValueError, RecursionError, TimeoutError):
        raise RouteError(400, "invalid_payload", "Invalid request body or body length.") from None


def _parameters(query, operation, payload):
    matches = simulation._matches
    if operation == "inspect":
        params = parse_qs(query, keep_blank_values=True, max_num_fields=2)
        if (params.keys() - {"screening", "idempotency_key"} or "screening" not in params
                or any(len(values) != 1 for values in params.values())):
            raise _invalid()
        payload = {key: values[0] for key, values in params.items()}
    else:
        keys = {"screening", "envelope_id"} if operation == "reconcile" else simulation.REQUEST_KEYS
        if operation == "validate":
            keys = keys - {"idempotency_key"}
        if query or payload.keys() != keys:
            raise _invalid()

    formats = {"screening": simulation.IDENT, "decision_id": simulation.IDENT,
               "envelope_id": simulation.IDENT, "preview_sha256": simulation.SHA,
               "idempotency_key": simulation.KEY}
    if any(key in payload and not matches(pattern, payload[key]) for key, pattern in formats.items()):
        raise _invalid()
    if "edits" in payload:
        edits, selections = payload["edits"], payload["policy_selections"]
        if (type(edits) is not dict or edits.keys() - {"title_choice_id", "price_edits"}
                or type(selections) is not dict or selections.keys() - set(simulation.SLOTS)):
            raise _invalid()
        prices = edits.get("price_edits", {})
        if (type(prices) is not dict or len(prices) > 50
                or any(not matches(simulation.SHA, ref) or type(price) is not int
                       for ref, price in prices.items())
                or ("title_choice_id" in edits and not matches(simulation.KEY, edits["title_choice_id"]))):
            raise _invalid()
        for selection in selections.values():
            ref = selection["inapplicability_ref"] if simulation._shape(selection, {"inapplicability_ref"}) else selection
            if simulation._reference(ref) is None:
                raise _invalid()
    return payload


def request(handler, url, operation):
    write = operation != "inspect"
    _headers(handler, write)
    payload = _framing(handler, write)
    if write and "?" in handler.path:
        raise _invalid()
    try:
        return _parameters(url.query, operation, payload)
    except ValueError:
        raise _invalid() from None


def _preview(workbench, inspection, attempts, key, scope):
    screening = inspection["screening"]
    decisions = workbench.m1.decisions
    records = decisions._history(decisions._case(inspection["loop_product_id"]))
    revision_history = [
        {**{name: record[name] for name in ("decision_id", "decision_revision", "actor_choice",
                                            "system_block", "recorded_at")},
         "screening": record["source_task_ids"]["screening"]}
        for record, _ in reversed(records)
    ]
    result = {**inspection, "revision_history": revision_history,
              "section_readback": {}, "preview_sha256": None, "blockers": []}
    if inspection["eligible"]:
        _preview_sections(workbench, screening, scope, result)
    else:
        result["blockers"].append({"path": "listing", "reason": inspection["reason"]})

    preview = result["preview_sha256"]
    history = [
        journal._view(attempt, active=preview == attempt["envelope"]["payload"]["preview_sha256"])
        for attempt in reversed(attempts.values())
    ]
    result["history"] = history
    if key is not None:
        result["lookup"] = next((row for row in history if row["idempotency_key"] == key), None)
    return result


def _preview_sections(workbench, screening, scope, result):
    try:
        pins, preview = simulation._active_preview(workbench, screening, scope["decision_id"], scope["now"])
    except BindingError as error:
        if error.code != "SOURCE_EXPIRED":
            raise
        result.update(eligible=False, can_reuse=False, binding=None, reason=error.code)
        result["blockers"].append({"path": "listing", "reason": error.code})
        return
    result.update(preview_sha256=preview, source_pins=pins["source_pins"])
    packets = result["section_readback"]
    for section, reader in SECTION_READERS.items():
        try:
            packets[section] = reader(workbench, screening, **scope)
        except BindingError as error:
            blocked_by_fields = (section == "2.2" and error.code == "VISUAL_FIELDS_BLOCKED"
                                 and packets.get("2.1", {}).get("status") == "BLOCKED")
            if error.code not in MISSING_SOURCES and not blocked_by_fields:
                raise
            result["blockers"].append({"path": section, "reason": error.code})
    for row in packets.get("2.1", {}).get("fields", ()):
        if row["status"] == "BLOCKED":
            result["blockers"].append({"path": f'2.1.{row["path"]}', "reason": row["reason"]})
    for slot, row in packets.get("2.4", {}).get("slots", {}).items():
        if row["status"] != "SELECTION_REQUIRED":
            result["blockers"].append({"path": f"2.4.{slot}", "reason": row["status"]})


def _validate(workbench, payload, scope):
    candidate = {"idempotency_key": "validate", **payload}
    try:
        return simulation.build_envelope(workbench, candidate, now=scope["now"])["payload"]
    except BindingError as error:
        field = FIELD_PATHS.get(error.code)
        if field:
            raise _invalid(field_errors=[{"path": field, "reason": error.code}]) from None

        args = workbench, payload["screening"]
        if error.code == "SIMULATION_FIELDS_BLOCKED":
            edits = {key: value for key, value in payload["edits"].items() if key != "price_edits"}
            fields = evaluate_fields(*args, edits=edits, **scope)["fields"]
            errors = [{"path": f'2.1.{row["path"]}', "reason": row["reason"]}
                      for row in fields if row["status"] == "BLOCKED"]
        elif error.code == "SIMULATION_POLICIES_BLOCKED":
            slots = evaluate_policies(*args, policy_selections=payload["policy_selections"], **scope)["slots"]
            errors = [{"path": f"2.4.{slot}", "reason": row["status"]}
                      for slot, row in slots.items() if row["status"] not in {"SELECTED", "INAPPLICABLE"}]
        else:
            raise
        raise _invalid(field_errors=errors) from None


def _operation(workbench, store, operation, payload, now):
    screening = payload["screening"]
    inspected, _, (attempts, _, _) = store._preflight(screening, now)
    key = payload.get("idempotency_key")
    scope = {"decision_id": inspected["current_decision_id"], "now": now.isoformat()}
    if operation == "inspect":
        return _preview(workbench, inspected, attempts, key, scope)

    if operation == "reconcile":
        ident = payload["envelope_id"]
        if ident not in attempts:
            raise _invalid()
        pinned = attempts[ident]["envelope"]["payload"]
        decision_id = pinned["binding"]["decision_id"]
    else:
        decision_id = payload["decision_id"]
    # J/B apply membership, supersession, stop, renewal and customer choice.
    store._require(screening, decision_id, now)
    scope["decision_id"] = decision_id
    preview = simulation.preview_sha256(workbench, screening, **scope)
    if operation == "reconcile":
        if preview != pinned["preview_sha256"]:
            raise BindingError("STALE_PREVIEW")
        return store.reconcile(screening, ident)

    if preview != payload["preview_sha256"]:
        raise BindingError("STALE_PREVIEW")
    if operation == "dry-run":
        for attempt in attempts.values():
            pinned = attempt["envelope"]["payload"]
            if pinned["idempotency_key"] != key:
                continue
            edits = {"price_edits": {}, **payload["edits"]}
            if any(encode(left) != encode(right) for left, right in (
                (decision_id, pinned["binding"]["decision_id"]),
                (preview, pinned["preview_sha256"]), (edits, pinned["edits"]),
                (payload["policy_selections"], pinned["policy_selections"]),
            )):
                raise BindingError(journal.CONFLICT)
        if any(journal._outcome(attempt) == simulation.UNCERTAIN for attempt in attempts.values()):
            raise BindingError(journal.LOCKED)

    validated = _validate(workbench, payload, scope)
    if operation == "dry-run":
        try:
            return store.submit(payload)
        except BindingError as error:
            if error.code in STATUSES:
                raise
            # Validation completed before J ran. Hide any execution failure.
            raise RouteError(500, "internal_error", "The local request did not complete.") from None
    return {
        "status": "VALID", "screening": screening, "decision_id": decision_id,
        "preview_sha256": preview,
        "fields": [{**row, "returned": None, "status": "VALID", "reason": None}
                   for row in validated["fields"]],
    }


def _resolve_screening(mapping, screening):
    try:
        link, _ = mapping._read_link(screening)
        if os.path.lexists(mapping._claim({**link, "previous_screening": screening})):
            raise DecisionConflict
    except DecisionConflict:
        raise RouteError(409, "m1_conflict", MESSAGES["m1_conflict"]) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        raise _invalid() from None


def run(workbench, operation, payload, *, read_local_proof):
    with workbench.gate:
        now = stamp(workbench.m1_clock())
        mapping = workbench.require_m1()
        _resolve_screening(mapping, payload["screening"])
        # The existing journal samples its Workbench clock internally. Give the
        # request's journal the same clock and gate without changing shared state.
        scoped = SimpleNamespace(gate=workbench.gate, m1_clock=lambda: now.isoformat(),
                                 m1=mapping, m1_draft=workbench.m1_draft,
                                 tasks_dir=workbench.tasks_dir, project=workbench.project)
        try:
            store = journal.JournalStore(scoped, read_local_proof=read_local_proof)
            return _operation(scoped, store, operation, payload, now)
        except BindingError as error:
            if error.code in SCREENING_CONFLICTS:
                raise RouteError(409, "m1_conflict", MESSAGES["m1_conflict"]) from None
            if error.code in STATUSES:
                raise RouteError(STATUSES[error.code], error.code, MESSAGES[error.code]) from None
            raise _invalid() from None
