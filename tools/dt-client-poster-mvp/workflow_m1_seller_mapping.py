"""Trusted local provisioning and explicit M1 screening-to-seller links."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import workflow_m1_decision as decision
import workflow_ph_listing_library as listing
import workflow_selection_screen as selection
from workflow_lead_weekly import encode
from workflow_live_rehearsal import check, identify, stamp, task_id


CONTEXT = "m1-workspace.json"
RECEIPT = "m1-seller-mapping-receipt.json"
LINK = "m1-seller-mapping-link.json"
CROSSWALK = ("loop_product_id research_identity seller_identity source_ref mapping_revision "
             "observed_at valid_until dossier_task_id")
POST_FIELDS = ("screening parent_decision_id idempotency_key actor_choice reason")
PH = dict(zip(("site", "currency", "scope"), decision.PH))


def local_clock():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def digest(raw):
    return sha256(raw).hexdigest()


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A sourced local seller field is required.")
    return value


def read_bytes(path):
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("M1 path must be a regular local file.")
    return path.read_bytes()


def publish(path, raw):
    """Write once; retry only identical bytes. Readers never see partial files."""
    path.parent.mkdir(exist_ok=True)
    if path.parent.resolve(strict=True) != path.parent:
        raise ValueError("M1 destination is redirected.")
    temp = path.parent / f".{uuid4().hex}.tmp"
    try:
        with temp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            if read_bytes(path) != raw:
                raise decision.DecisionConflict("Local M1 evidence already has a different binding.")
    finally:
        temp.unlink(missing_ok=True)


def validate_context(context):
    check(context, "workspace_id seller_shop source_ref site currency scope execution_authorized", "M1 workspace")
    identify(context["workspace_id"], "Workspace")
    text(context["seller_shop"])
    text(context["source_ref"])
    if context["execution_authorized"] is not False or any(context[k] != v for k, v in PH.items()):
        raise ValueError("M1 workspace requires synthetic PH/PHP seller evidence.")
    return context


def load_context(profile, bind):
    path = profile / CONTEXT
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError("Invalid local M1 workspace.") from error
    try:
        if path.resolve(strict=True) != path or bind(profile, path) != path:
            raise ValueError("M1 workspace is redirected.")
        return validate_context(json.loads(read_bytes(path)))
    except (OSError, ValueError, RuntimeError, RecursionError) as error:
        raise ValueError("Invalid local M1 workspace.") from error


def provision_workspace(profile, *, seller_shop, source_ref, site, currency, scope, execution_authorized):
    """Initialize a profile from an explicit sourced offline seller context."""
    profile = Path(profile).resolve(strict=True)
    expected = {"seller_shop": seller_shop, "source_ref": source_ref, "site": site, "currency": currency,
                "scope": scope, "execution_authorized": execution_authorized}
    path = profile / CONTEXT
    created = validate_context({**expected, "workspace_id": uuid4().hex})
    if not os.path.lexists(path):
        try:
            publish(path, encode(created))
        except decision.DecisionConflict:
            pass  # A concurrent provision may have created the same context with its own ID.
    saved = validate_context(json.loads(read_bytes(path)))
    if {k: saved[k] for k in expected} != expected:
        raise decision.DecisionConflict("Profile already belongs to a different seller context.")
    return saved


def pin(ident, raw, receipt):
    return {"task_id": ident, "result_sha256": digest(raw), "receipt_sha256": digest(receipt)}


class _PreviewDecisionStore(decision.DecisionStore):
    """Validate an unpublished mapping with the same rules as its saved bytes."""

    def __init__(self, store, mapping):
        super().__init__(store.tasks_dir, workspace_id=store.workspace_id, seller_shop=store.seller_shop)
        self.mapping = mapping

    def _artifact(self, kind, request, files, tool):
        if kind != "mapping":
            return super()._artifact(kind, request, files, tool)
        raw = encode(self.mapping)
        if (self.mapping["task_id"] != request["source_task_ids"][kind]
                or self.mapping["tool_id"] != tool
                or digest(raw) != request["result_sha256"][kind]):
            raise decision.DecisionError("Unpublished mapping does not match its pin.")
        return self.mapping, {"json": raw}


class SellerMapping:
    """Local M1 case intake and readback over the active Workbench profile."""

    def __init__(self, tasks, context):
        self.decisions = decision.DecisionStore(tasks, workspace_id=context["workspace_id"],
                                                 seller_shop=context["seller_shop"])
        self.tasks = self.decisions.tasks_dir

    def _screening(self, ident):
        task_id(ident, "Screening")
        task = json.loads(read_bytes(self.tasks / ident / "task.json"))
        if (task["id"], task["site"], task["source"]["tool_id"], task["status"]) != (
                ident, "PH", selection.TOOL, "ready"):
            raise decision.DecisionError("A completed PH selection screening task is required.")
        raw = {key: read_bytes(self.tasks / ident / name) for key, name in selection.FILES.items()}
        selection.verify_saved(task, raw)
        return json.loads(raw["json"]), pin(ident, raw["json"], raw["receipt"])

    def _claim(self, link):
        # Each case has one first screening and each screening has one successor.
        # A pending claim reserves the slot and blocks its predecessor until retry.
        case = digest(encode([decision.MAPPING_TOOL, self.decisions.workspace_id,
                              self.decisions.seller_shop, link["loop_product_id"]]))[:32]
        previous = link["previous_screening"]
        if previous is not None:
            task_id(previous, "Previous screening")
        return self.tasks / case / (f"after-{previous}.json" if previous else "first.json")

    def _read_link(self, ident):
        task_id(ident, "Screening")
        try:
            raw = read_bytes(self.tasks / ident / LINK)
        except FileNotFoundError as error:
            raise decision.DecisionConflict("Screening has no published seller mapping.") from error
        link = json.loads(raw)
        check(link, "workspace_id seller_shop loop_product_id screening research dossier mapping "
                    "cutoff previous_screening previous_link_sha256", "Screening link")
        identify(link["loop_product_id"], "Case")
        if (link["workspace_id"], link["seller_shop"], link["screening"]["task_id"]) != (
                self.decisions.workspace_id, self.decisions.seller_shop, ident):
            raise decision.DecisionConflict("Screening link belongs to a different workspace, shop or task.")
        claim = self._claim(link)
        if not os.path.lexists(claim) or read_bytes(claim) != raw:
            raise decision.DecisionConflict("Screening link is unpinned or ambiguous.")
        return link, digest(raw)

    def _artifact_pin(self, ident, result, receipt):
        task_id(ident, "Evidence task")
        folder = self.tasks / ident
        return pin(ident, read_bytes(folder / result), read_bytes(folder / receipt))

    def _mapping_receipt(self, link):
        ident = link["mapping"]["task_id"]
        current = self._artifact_pin(ident, decision.MAPPING_FILE, RECEIPT)
        if link["mapping"] != current:
            raise decision.DecisionError("Mapping or receipt saved bytes changed.")
        receipt = json.loads(read_bytes(self.tasks / ident / RECEIPT))
        check(receipt, "mapping_task_id result_sha256 screening research dossier", "Mapping receipt")
        if (receipt["mapping_task_id"], receipt["result_sha256"], receipt["dossier"]) != (
                ident, current["result_sha256"], link["dossier"]):
            raise decision.DecisionError("Mapping receipt does not match its evidence.")
        if link["previous_screening"] is None:
            if link["previous_link_sha256"] is not None:
                raise decision.DecisionError("A first screening cannot pin a predecessor.")
            self._verify_origin(link, receipt)
        else:
            previous, previous_hash = self._read_link(link["previous_screening"])
            if (previous_hash != link["previous_link_sha256"]
                    or link["loop_product_id"] != previous["loop_product_id"]):
                raise decision.DecisionConflict("Screening predecessor link changed.")
            if previous["mapping"] != current:
                self._verify_origin(link, receipt)

    @staticmethod
    def _verify_origin(link, receipt):
        if (receipt["screening"], receipt["research"]) != (link["screening"], link["research"]):
            raise decision.DecisionError("Mapping origin pins do not match.")

    @staticmethod
    def _request(link, choice, *, parent=None, key="inspect-evidence", reason="Inspect local evidence."):
        pins = {kind: link[kind] for kind in ("mapping", "screening", "research", "dossier") if link[kind] is not None}
        return {"loop_product_id": link["loop_product_id"], "parent_decision_id": parent, "idempotency_key": key,
                "reason": reason, "actor_choice": choice, "cutoff": link["cutoff"],
                "source_task_ids": {kind: item["task_id"] for kind, item in pins.items()},
                "result_sha256": {kind: item["result_sha256"] for kind, item in pins.items()}}

    @staticmethod
    def _candidate(screening, research_identity):
        identity = [research_identity[key] for key in decision.RESEARCH_ID[1:]]
        rows = [row for row in screening["candidates"] if row["identity"] == identity]
        if len(rows) != 1:
            raise decision.DecisionError("Screening shop, product and SKU must match exactly once.")
        return rows[0]

    def _evidence(self, link, screen, now, *, staged_mapping=None):
        store = self.decisions
        if staged_mapping is None:
            self._mapping_receipt(link)
            ident = link["mapping"]["task_id"]
            mapping = json.loads(read_bytes(self.tasks / ident / decision.MAPPING_FILE))
        else:
            mapping = staged_mapping
            store = _PreviewDecisionStore(store, mapping)
        if link["dossier"] is not None:
            dossier_id = link["dossier"]["task_id"]
            dossier_path = self.tasks / dossier_id / listing.FILES["json"]
            if (self._artifact_pin(dossier_id, listing.FILES["json"], listing.FILES["receipt"]) != link["dossier"]
                    or json.loads(read_bytes(dossier_path)).get("seller_identity") != mapping["seller_identity"]):
                raise decision.DecisionError("Dossier bytes or seller identity changed.")
        candidate = self._candidate(screen, mapping["research_identity"])
        choice = None if candidate["state"] == decision.STOP else "defer"
        request = self._request(link, choice)
        return candidate, store.inspect_evidence(request, now=now)

    def intake(self, ident, crosswalk, *, now, previous_screening=None):
        """Publish a sourced crosswalk from local code; never registered as an HTTP action."""
        try:
            return self._intake(ident, crosswalk, now, previous_screening)
        except decision.DecisionError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
            raise decision.DecisionError("Mapping intake evidence is invalid or incomplete.") from error

    def _intake(self, ident, crosswalk, now, previous_screening):
        check(crosswalk, CROSSWALK, "Sourced mapping")
        identify(crosswalk["loop_product_id"], "Case")
        if stamp(crosswalk["observed_at"]) >= stamp(crosswalk["valid_until"]):
            raise decision.DecisionError("Mapping validity must follow its observation.")
        if previous_screening == ident:
            raise decision.DecisionConflict("A screening cannot succeed itself.")
        screen, screen_pin = self._screening(ident)
        research = screen["upstream"]["research"]
        dossier = crosswalk["dossier_task_id"]
        dossier_pin = self._artifact_pin(dossier, listing.FILES["json"], listing.FILES["receipt"]) if dossier else None
        previous, previous_hash = self._read_link(previous_screening) if previous_screening is not None else (None, None)
        if previous:
            self._mapping_receipt(previous)
        mapping = {**crosswalk, **PH, "tool_id": decision.MAPPING_TOOL}
        mapping["task_id"] = digest(encode(mapping))[:32]
        raw = encode(mapping)
        receipt = encode({"mapping_task_id": mapping["task_id"], "result_sha256": digest(raw),
                          "screening": screen_pin, "research": research, "dossier": dossier_pin})
        mapping_pin = pin(mapping["task_id"], raw, receipt)
        reused = previous is not None and previous["mapping"]["result_sha256"] == mapping_pin["result_sha256"]
        if reused:
            mapping_pin = previous["mapping"]
        link = {"workspace_id": self.decisions.workspace_id, "seller_shop": self.decisions.seller_shop,
                "loop_product_id": mapping["loop_product_id"], "screening": screen_pin, "mapping": mapping_pin,
                "research": research, "dossier": dossier_pin, "cutoff": screen["as_of"],
                "previous_screening": previous_screening, "previous_link_sha256": previous_hash}
        _, fields = self._evidence(link, screen, now, staged_mapping=mapping)
        if previous:
            # Validate the immutable predecessor at its own cutoff, even when superseded or expired.
            prior_screen, prior_pin = self._screening(previous_screening)
            if prior_pin != previous["screening"] or previous["loop_product_id"] != link["loop_product_id"]:
                raise decision.DecisionConflict("Screening predecessor does not match this case.")
            _, prior_fields = self._evidence(previous, prior_screen, previous["cutoff"])
            self.decisions.inspect_successor(self._request(link, None), fields, now,
                                             self._request(previous, None), prior_fields)
            if stamp(link["cutoff"]) <= stamp(previous["cutoff"]):
                raise decision.DecisionConflict("Successor screening must be newer.")
            if reused and link["dossier"] != previous["dossier"]:
                raise decision.DecisionConflict("An unchanged mapping requires unchanged dossier bytes.")
        elif mapping["mapping_revision"] != 1:
            raise decision.DecisionConflict("First mapping must start at revision 1.")
        raw_link = encode(link)
        path = self.tasks / ident / LINK
        # Reject different repeats before reserving another slot or publishing artifacts.
        if os.path.lexists(path):
            if read_bytes(path) != raw_link:
                raise decision.DecisionConflict("Screening is already linked to different seller evidence.")
            self._read_link(ident)
            self._mapping_receipt(link)
            return link
        if not reused:
            folder = self.tasks / mapping["task_id"]
            publish(folder / decision.MAPPING_FILE, raw)
            publish(folder / RECEIPT, receipt)
        publish(self._claim(link), raw_link)
        publish(path, raw_link)
        return link

    def _resolve(self, ident, now):
        try:
            link, _ = self._read_link(ident)
            successor = self._claim({**link, "previous_screening": ident})
            if os.path.lexists(successor):
                raise decision.DecisionConflict("Screening has a newer or pending successor.")
            screen, screen_pin = self._screening(ident)
            if (screen_pin, screen["upstream"]["research"], screen["as_of"]) != (
                    link["screening"], link["research"], link["cutoff"]):
                raise decision.DecisionError("Screening evidence or its pinned research changed.")
            candidate, fields = self._evidence(link, screen, now)
            return link, candidate, fields
        except decision.DecisionError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
            raise decision.DecisionError("Linked M1 evidence is malformed or unavailable.") from error

    def read(self, ident, *, now):
        link, candidate, fields = self._resolve(ident, now)
        decisions = self.decisions.with_trusted_history(now=now)
        history = decisions.read_history(link["loop_product_id"])
        current = history[-1] if history else None
        parent = current["decision_id"] if current else None
        allowed = []
        blocked = fields["system_block"]
        if not blocked:
            for choice in ("defer", "prepare"):
                request = self._request(link, choice, parent=parent)
                try:
                    decisions.inspect_choice(request, now=now)
                except decision.DecisionError as error:
                    if choice == "defer":
                        blocked = str(error)
                else:
                    allowed.append(choice)
        screening_reason = {
            "match_state": candidate["match_state"],
            "missing_dimensions": {key: candidate["dimensions"][key] for key in candidate["missing_dimensions"]},
            "pending_gates": candidate["pending_gates"],
            "counterevidence": candidate["counterevidence"],
        }
        return {"loop_product_id": link["loop_product_id"], **fields, "cutoff": link["cutoff"],
                "screening_reason": screening_reason, "proposed_action": candidate["proposed_action"],
                "can_save": bool(allowed),
                "allowed_choices": allowed, "blocked_reason": blocked,
                "current": current, "parent_decision_id": parent, "history": history}

    def save(self, payload, *, now):
        check(payload, POST_FIELDS, "Customer decision")
        if payload["actor_choice"] not in ("prepare", "defer"):
            raise decision.DecisionError("A customer can only prepare or defer.")
        link, _, _ = self._resolve(payload["screening"], now)
        request = self._request(link, payload["actor_choice"], parent=payload["parent_decision_id"],
                                key=payload["idempotency_key"], reason=payload["reason"])
        return self.decisions.with_trusted_history(now=now).save(request, now=now)

    def record_system_stop(self, ident, *, parent_decision_id, idempotency_key, reason, now):
        """Record a sourced stop through trusted M1 processing."""
        link, _, fields = self._resolve(ident, now)
        if fields["system_block"] != decision.STOP:
            raise decision.DecisionError("A system stop requires a sourced screening hit.")
        request = self._request(link, None, parent=parent_decision_id, key=idempotency_key, reason=reason)
        return self.decisions.with_trusted_history(now=now).save(request, now=now)
