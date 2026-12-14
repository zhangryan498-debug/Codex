"""Read verified synthetic PH eligibility under the shared Workbench gate."""

from pathlib import Path
import stat

from workflow_lead_weekly import encode
from workflow_m1_decision import DecisionConflict, STOP
from workflow_m1_seller_mapping import LINK
from workflow_m2_context import BindingError
from workflow_m2_journal import JournalStore
import workflow_m2_simulation as simulation
from workflow_m3_identity import (
    IdentityError, _validate_identity, bind_identity, offline_flags, raw_sha256, semantic_sha256,
    site_timestamp, validate_active_evidence, validate_offline_flags, validate_preview_sha256,
    validate_recorded_evidence,
)
from workflow_m3_sources import _QA_PREFIXES, _decode, _file_bytes, _path_info, open_sources


SITE = "TK/PH"
FLAGS = offline_flags("provider_called", "model_called", "generation_verified",
                      "publication_authorized", "account_mutated", "price_written_to_store",
                      "inventory_locked", "campaign_created", "bid_written", "spend_executed")
ABSENT = "PH_ABSENT_PROOF"
AMBIGUOUS = "PH_AMBIGUOUS_PROOF"
UNCERTAIN = "PH_UNCERTAIN_PROOF"
TERMINAL = "PH_TERMINAL_PROOF"
STALE = "PH_STALE_PROOF"
WITHDRAWN = "PH_WITHDRAWN_PROOF"
SWAPPED = "PH_SWAPPED_PROOF"
HISTORICAL = "PH_HISTORICAL_PROOF"
EXPIRED = "PH_EXPIRED_EVIDENCE"
ROLLBACK = "PH_CLOCK_ROLLBACK"
INVALID = "PH_INVALID_EVIDENCE"


class PHError(BindingError):
    """Stable local reason code for evidence or eligibility denial."""


def _clock(value):
    return site_timestamp(value, site_profile=SITE)


def _link(mapping, ident):
    if not simulation._matches(simulation.IDENT, ident):
        raise PHError(SWAPPED)
    path = mapping.tasks / ident / LINK
    if _path_info(path, stat.S_ISREG, absent=True) is None:
        return None
    try:
        raw = _file_bytes(path)
        parsed = _decode(raw)
        link, sha = mapping._read_link(ident)
    except DecisionConflict as error:
        raise PHError(AMBIGUOUS) from error
    if sha != raw_sha256(raw) or link != parsed:
        raise PHError(INVALID)
    return link, sha


def _latest(mapping, anchor, identity, clock):
    selected = _link(mapping, anchor)
    if selected is None:
        return None, None
    ident, (link, sha) = anchor, selected
    case = identity["loop_product_id"]
    if link["loop_product_id"] != case:
        raise PHError(SWAPPED)
    while link["previous_screening"] is not None:
        parent = link["previous_screening"]
        prior = _link(mapping, parent)
        if (prior is None or prior[1] != link["previous_link_sha256"]
                or prior[0]["loop_product_id"] != case
                or _clock(prior[0]["cutoff"]) >= _clock(link["cutoff"])):
            raise PHError(AMBIGUOUS)
        ident, (link, sha) = parent, prior
    if link["previous_link_sha256"] is not None:
        raise PHError(AMBIGUOUS)
    while True:
        if _clock(link["cutoff"]) > clock:
            raise PHError(ROLLBACK)
        claim = mapping._claim({**link, "previous_screening": ident})
        if _path_info(claim, stat.S_ISREG, absent=True) is None:
            return ident, link
        raw = _file_bytes(claim)
        successor = _decode(raw)
        if (successor["loop_product_id"] != case or successor["previous_screening"] != ident
                or successor["previous_link_sha256"] != sha
                or _clock(successor["cutoff"]) <= _clock(link["cutoff"])):
            raise PHError(AMBIGUOUS)
        ident = successor["screening"]["task_id"]
        if not simulation.IDENT.fullmatch(ident):
            raise PHError(SWAPPED)
        matched = _link(mapping, ident)
        if matched != (successor, raw_sha256(raw)):
            raise PHError(AMBIGUOUS)
        link, sha = matched


def _check_tuple(fields, identity):
    research = fields["research_identity"]
    seller = fields["seller_identity"]
    if (research != {"site": "PH", "observed_shop": identity["observed_shop"],
                     "product_id": identity["competitor_product_id"],
                     "sku_id": identity["competitor_sku_id"]}
            or type(seller["sku_revision"]) is not int
            or {**seller, "sku_revision": str(seller["sku_revision"])} != {
                "site": "PH", **{name: identity[name] for name in (
                    "seller_shop", "workspace_id", "product_id", "sku_id", "sku_revision")}}):
        raise PHError(SWAPPED)


def _windows(fields, cutoff, *, recorded_at, now):
    expired = False
    for row in fields["evidence_times"].values():
        # M1 pins receipt bytes, with verification at the first recorded intake
        # or decision. It has no separate transport receipt clock.
        received_at = row.get("received_at", recorded_at)
        pins = dict(site_profile=SITE, observed_at=row["observed_at"], cutoff=cutoff,
                    received_at=received_at, valid_until=row["valid_until"])
        validate_recorded_evidence(**pins, recorded_at=recorded_at)
        if _clock(now) >= _clock(row["valid_until"]):
            expired = True
        else:
            validate_active_evidence(**pins, now=now)
    return expired


def _claims(value):
    """Enforce M3 non-execution flags when present inside legacy evidence."""
    if type(value) is dict:
        present = {name: value[name] for name in FLAGS.keys() & value.keys()}
        if present:
            try:
                validate_offline_flags({**FLAGS, **present})
            except IdentityError as error:
                raise PHError("PH_CONTRADICTORY_FLAGS") from error
        for member in value.values():
            _claims(member)
    elif type(value) is list:
        for member in value:
            _claims(member)


def _proof_files(folder):
    if _path_info(folder, stat.S_ISDIR, absent=True) is None:
        return {}
    files = {}
    for path in folder.iterdir():
        info = _path_info(path, stat.S_ISREG)
        files[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    return files


def _source_files(root, bindings):
    if _path_info(root, stat.S_ISDIR, absent=True) is None:
        return {}
    # M2 source slots are scoped by the digest of the immutable draft binding.
    prefixes = tuple(raw_sha256(encode({key: value for key, value in binding.items()
                                        if key not in {"draft_state", "reuse_allowed"}}))
                     for binding in bindings)
    files = {}
    for slot in root.iterdir():
        if slot.name.lower().startswith(prefixes):
            files.update(_proof_files(slot))
    return files


class _ReadbackJournal(JournalStore):
    def _sources(self, inspection, now):
        root = self.profile / "m2-sources"
        files = _source_files(root, inspection["drafts"])
        verified = super()._sources(inspection, now)
        if files != _source_files(root, inspection["drafts"]):
            raise PHError(INVALID)
        for _, records in verified.values():
            for row, _, _ in records.values():
                _claims(row)
                _clock(row["valid_until"])
                if _clock(row["observed_at"]) > now:
                    raise PHError(ROLLBACK)
        return verified

    def _read(self, folder, now, history, sources):
        files = _proof_files(folder)
        result = super()._read(folder, now, history, sources)
        if files != _proof_files(folder):
            raise PHError(INVALID)
        return result

    def _event(self, event, attempts, when, history, sources):
        _clock(event["recorded_at"])
        _claims(event["value"])
        super()._event(event, attempts, when, history, sources)


def _receipt(attempt):
    return attempt["resolution"] or attempt["result"]


def _listing(attempt, binding, workbench, screening, now, request_envelope_sha256):
    envelope = attempt["envelope"]
    payload = envelope["payload"]
    receipt = _receipt(attempt)
    if receipt is None or receipt["outcome"] == simulation.UNCERTAIN:
        return UNCERTAIN, None
    simulation.validate_receipt(receipt)
    if encode(receipt["envelope"]) != encode(envelope):
        raise PHError(SWAPPED)
    if receipt["outcome"] == simulation.TERMINAL:
        if receipt["completion"] == "complete":
            return "PH_READBACK_MISMATCH", None
        return TERMINAL, None
    if receipt["outcome"] != simulation.ACCEPTED or encode(binding) != encode(payload["binding"]):
        raise PHError(SWAPPED)
    recorded_at = envelope["recorded_at"]
    _clock(recorded_at)
    root = workbench.tasks_dir.parent / "m2-sources"
    files = _source_files(root, (binding,))
    active, preview = simulation._active_preview(workbench, screening, binding["decision_id"], now)
    if files != _source_files(root, (binding,)):
        raise PHError(INVALID)
    if encode(payload["source_pins"]) != encode(active["source_pins"]) or payload["preview_sha256"] != preview:
        return STALE, None

    # Reuse the exact issued envelope pin. Rebuilding the visual packet would
    # reopen its original sample registry through the M2 manifest evaluator.
    envelope_hash = raw_sha256(encode(envelope))
    if request_envelope_sha256 is None:
        return "PH_REQUEST_PIN_REQUIRED", None
    if envelope_hash != request_envelope_sha256:
        raise PHError("PH_ENVELOPE_MISMATCH")
    values = {row["path"]: row["returned"] for row in receipt["fields"]}
    rows = [path.removesuffix(".seller_identity") for path, value in values.items()
            if path.startswith("2.3.rows.") and path.endswith(".seller_identity")
            and encode(value) == encode(binding["seller_identity"])]
    if len(rows) != 1:
        raise PHError(AMBIGUOUS if rows else SWAPPED)
    row, = rows
    if values[f"{row}.currency"] != "PHP":
        raise PHError(SWAPPED)
    return None, {
        "envelope_id": envelope["envelope_id"], "seller_identity": binding["seller_identity"],
        "price_cents": values[f"{row}.price_cents"], "stock": values[f"{row}.stock"],
        "currency": "PHP", "recorded_at": recorded_at,
        "envelope_raw_sha256": envelope_hash,
        "receipt_raw_sha256": raw_sha256(encode(receipt)), "receipt": receipt,
    }


def _read(workbench, anchor, identity, case_bindings, now, workspace_root,
          source_checkpoint, envelope_id, request_envelope_sha256):
    mapping = workbench.m1
    screening, link = _latest(mapping, anchor, identity, _clock(now))
    if link is not None:
        expected = case_bindings.get(screening) if case_bindings is not None else None
        if expected is None:
            raise PHError(SWAPPED)
        identity = bind_identity(identity, expected=expected)
    open_sources(workspace_root, identity=identity, checkpoint=source_checkpoint, now=now)
    if link is None:
        return "unbound", ABSENT, None, None, []
    screen, screen_pin = mapping._screening(screening)
    if (screen_pin, screen["upstream"], screen["as_of"]) != (
            link["screening"], {"research": link["research"]}, link["cutoff"]):
        raise PHError(SWAPPED)
    _claims(screen)
    _, fields = mapping._evidence(link, screen, link["cutoff"])
    _check_tuple(fields, identity)
    expired = _windows(fields, link["cutoff"], recorded_at=link["cutoff"], now=now)
    decisions = mapping.decisions
    for decision, _ in decisions._history(decisions._case(identity["loop_product_id"])):
        if _clock(decision["recorded_at"]) > _clock(now):
            raise PHError(ROLLBACK)
        _windows(decision, decision["cutoff"], recorded_at=decision["recorded_at"], now=now)
    inspected, _, (attempts, _, _) = _ReadbackJournal(workbench)._preflight(screening, _clock(now))
    binding = inspected["binding"]
    history = []
    for ident, attempt in attempts.items():
        receipt = _receipt(attempt)
        if receipt is not None:
            history.append({"envelope_id": ident, "recorded_at": attempt["envelope"]["recorded_at"],
                            "receipt": receipt, "receipt_raw_sha256": raw_sha256(encode(receipt)),
                            "reuse_allowed": False})
    if inspected["reason"] in (STOP, "INELIGIBLE_DECISION"):
        return "screened", WITHDRAWN, None, None, history
    if expired:
        return "screened", EXPIRED, None, None, history
    if binding is None:
        return "screened", HISTORICAL if attempts else ABSENT, None, None, history
    candidates = [attempt for attempt in attempts.values()
                  if encode(attempt["envelope"]["payload"]["binding"]) == encode(binding)]
    if envelope_id is not None and envelope_id not in attempts:
        return "prepared", SWAPPED if attempts else ABSENT, binding, None, history
    if not candidates:
        return "prepared", HISTORICAL if attempts else ABSENT, binding, None, history
    unresolved = [attempt for attempt in candidates
                  if _receipt(attempt) is None or _receipt(attempt)["outcome"] != simulation.TERMINAL]
    if len(unresolved) > 1:
        raise PHError(AMBIGUOUS)
    selected = unresolved[0] if unresolved else candidates[-1]
    if envelope_id is not None and selected["envelope"]["envelope_id"] != envelope_id:
        return "prepared", HISTORICAL, binding, None, history
    try:
        reason, listing = _listing(selected, binding, workbench, screening, now, request_envelope_sha256)
    except BindingError as error:
        if error.code != "SOURCE_EXPIRED":
            raise
        reason, listing = EXPIRED, None
    return ("accepted_listing" if listing is not None else "prepared"), reason, binding, listing, history


def read_ph(workbench, screening, *, workspace_root=None, identity=None, now=None,
            case_bindings=None, source_checkpoint=None, envelope_id=None, request_envelope_sha256=None,
            operation=None, phase=None):
    """Inspect PH eligibility, or require eligibility for operation 3 through 7.

    Trusted local callers supply a disposable workspace, complete M3 identity
    and anchor screening ID. Case evidence requires a trusted local mapping
    from the latest linked screening ID to its complete M3 identity, sourced
    independently of the request. Acceptance also requires the byte SHA-256
    of the original M2 request envelope from trusted local issuance. The latest
    link and its identity are checked under the same gate.
    With no operation, return read-only history and a current eligibility state.
    A downstream denial raises PHError.code. Consumers that commit must retain
    the Workbench gate across this read and their own operation.
    """
    if workspace_root is None:
        if any(value is not None for value in (identity, case_bindings, source_checkpoint, envelope_id,
                                               request_envelope_sha256, operation, phase)):
            raise PHError("PH_WORKSPACE_REQUIRED")
        return None
    if ((operation is None and phase is not None)
            or (operation is not None and (type(operation) is not int
                or operation not in range(3, 8) or phase not in ("validate", "commit")))):
        raise PHError("PH_INVALID_OPERATION")
    if not simulation._matches(simulation.IDENT, screening) or (
            envelope_id is not None and not simulation._matches(simulation.IDENT, envelope_id)):
        raise PHError(SWAPPED)

    try:
        if request_envelope_sha256 is not None:
            validate_preview_sha256(request_envelope_sha256)
        _validate_identity(identity)
        scoped = identity.copy()
        if scoped["site_profile"] != SITE:
            raise PHError(SWAPPED)
        with workbench.gate:
            root = Path(workspace_root)
            if (not root.is_absolute() or root.drive.startswith("\\\\")
                    or any(part in (".", "..") or part.endswith((" ", ".")) or ":" in part
                           for part in root.parts[1:])):
                raise PHError(INVALID)
            name = scoped["profile"]
            if not any(name.startswith(prefix) and len(name) > len(prefix) for prefix in _QA_PREFIXES):
                raise PHError("PH_WORKSPACE_REQUIRED")
            profile = root / name
            if workbench.tasks_dir != profile / "tasks" or workbench.m1 is None:
                raise PHError("PH_WORKSPACE_REQUIRED")
            now = workbench.m1_clock() if now is None else now
            _clock(now)
            for path in (*reversed(root.parents), root, profile, workbench.tasks_dir):
                _path_info(path, stat.S_ISDIR)
            mapping = workbench.m1
            if (mapping.tasks != workbench.tasks_dir
                    or (mapping.decisions.workspace_id, mapping.decisions.seller_shop)
                    != (scoped["workspace_id"], scoped["seller_shop"])):
                raise PHError(SWAPPED)
            state, reason, binding, listing, history = _read(
                workbench, screening, scoped, case_bindings, now, workspace_root,
                source_checkpoint, envelope_id, request_envelope_sha256)
    except PHError:
        raise
    except (BindingError, IdentityError) as error:
        codes = {"CLOCK_ROLLBACK": ROLLBACK, "SOURCE_CLOCK_ROLLBACK": ROLLBACK,
                 "clock_rollback": ROLLBACK, "invalid_site_timestamp": "PH_INVALID_CLOCK",
                 "AMBIGUOUS_SOURCE_REVISION": AMBIGUOUS, "FOREIGN_SOURCE": SWAPPED,
                 "identity_mismatch": SWAPPED,
                 "source_profile_not_disposable": "PH_WORKSPACE_REQUIRED",
                 "INVALID_SIMULATION_RECEIPT": "PH_READBACK_MISMATCH",
                 "INVALID_SIMULATION_ENVELOPE": "PH_ENVELOPE_MISMATCH"}
        raise PHError(codes.get(error.code, INVALID)) from error
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
        raise PHError(INVALID) from error

    draft_only = (state == "prepared" and reason == ABSENT and envelope_id is None
                  and operation in (3, 7) and phase == "validate")
    if operation is not None and listing is None and not draft_only:
        raise PHError(reason)
    result = {**FLAGS, "identity": scoped, "state": state, "reason": reason,
              "draft_only": draft_only, "reuse_allowed": listing is not None,
              "ads_evaluation_eligible": listing is not None, "binding": binding, "listing": listing,
              "history": history}
    pins = {"identity": scoped, "state": state, "reason": reason, "draft_only": draft_only,
            "binding": binding, "receipt_raw_sha256": listing and listing["receipt_raw_sha256"]}
    result["sha256"] = semantic_sha256(pins)
    return result
