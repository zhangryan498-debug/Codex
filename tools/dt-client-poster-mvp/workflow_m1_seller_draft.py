"""Offline seller dossier and draft adapter for an existing DecisionStore.

Pass trusted local time and mode to every operation. save_dossier takes a
PH dossier request and its sourced seller identity. save and reload take the
case and saved decision ID. Both return a state and an optional draft. reuse
returns only a currently eligible draft. Invalid context, evidence or mode
raises ValueError. Existing unbound listing tools keep their own contract.
"""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import workflow_ph_listing_library as listing
from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp, task_id


MISSING_TERMS = "DRAFT_BLOCKED_MISSING_TERM_EVIDENCE"


class DraftError(ValueError):
    """A draft request or its saved evidence cannot be used."""


def _offline(mode):
    if mode != "offline":
        raise DraftError("LIVE_MODE_DENIED")


class SellerDraftStore:
    def __init__(self, decisions):
        self.decisions = decisions

    def _folder(self, ident):
        return self.decisions.tasks_dir / ident

    def _read(self, folder):
        try:
            return {key: self.decisions._read(folder / name) for key, name in listing.FILES.items()}
        except OSError as error:
            raise DraftError("Listing artifact is incomplete or unavailable.") from error

    def _save_once(self, folder, files):
        if not folder.exists():
            with TemporaryDirectory(prefix=".m1-listing-", dir=folder.parent) as temp:
                # Publish the complete artifact in one same-volume directory rename.
                staged = Path(temp) / folder.name
                staged.mkdir()
                for key, raw in files.items():
                    (staged / listing.FILES[key]).write_bytes(raw)
                try:
                    staged.rename(folder)
                except OSError:
                    if not folder.exists():
                        raise
        if self._read(folder) != files:
            raise DraftError("Listing artifact bytes conflict with the expected result.")

    def save_dossier(self, ident, request, seller_identity, *, mode, now):
        """Save an immutable seller dossier and return its result with its byte digest."""
        _offline(mode)
        task_id(ident, "Seller dossier")
        at = listing.validate("PH", listing.DOSSIER, request)
        expected = {"workspace_id": self.decisions.workspace_id, "seller_shop": self.decisions.seller_shop,
                    **{key: request[key] for key in ("site", "product_id", "sku_id", "sku_revision")}}
        source = request["evidence"]
        if (encode(seller_identity) != encode(expected) or source is None
                or not at <= stamp(now) < stamp(source["valid_until"])):
            raise DraftError("Seller dossier identity or validity does not match.")
        result, files = listing.render_workflow(
            "PH", listing.DOSSIER, request, ident, linked=({}, None),
            seller_binding={"seller_identity": expected},
        )
        self._save_once(self._folder(ident), files)
        return result, sha256(files["json"]).hexdigest()

    def _render_draft(self, record, decision_digest):
        if record["actor_choice"] != "prepare" or record["system_block"] is not None:
            raise DraftError("DRAFT_BLOCKED_INELIGIBLE_DECISION")
        ident = record["source_task_ids"].get("dossier")
        if ident is None:
            return None, None
        dossier, files = self.decisions._artifact("dossier", record, listing.FILES, listing.DOSSIER)
        seller = record["seller_identity"]
        link = {"loop_product_id": record["loop_product_id"], "seller_identity": seller,
                "decision_id": record["decision_id"], "decision_sha256": decision_digest,
                "decision_revision": record["decision_revision"], "mapping_revision": record["mapping_revision"],
                "mapping_task_id": record["source_task_ids"]["mapping"],
                "mapping_result_sha256": record["result_sha256"]["mapping"]}
        digest = record["result_sha256"]["dossier"]
        request = {**{key: dossier[key] for key in listing.LISTING_IDENTITY},
                   "as_of": record["recorded_at"], "job_id": f"m1-draft-{record['decision_id']}",
                   "dossier_task_id": ident, "dossier_version": dossier["dossier_version"],
                   "dossier_result_sha256": digest}

        def load(_ident, _site, _tool):
            return dossier, {"task_id": ident, "result_sha256": digest,
                             "receipt_sha256": sha256(files["receipt"]).hexdigest()}

        bound = listing.bind("PH", listing.DRAFT, request, load, None, seller_binding=link)
        return listing.render_workflow("PH", listing.DRAFT, request, self._draft_id(record["decision_id"]),
                                       linked=bound, seller_binding=link)

    @staticmethod
    def _draft_id(decision_id):
        return sha256(encode(["m1-seller-draft", decision_id])).hexdigest()[:32]

    def _decision(self, case, ident, now, *, require_current):
        task_id(ident, "Customer decision")
        history = self.decisions._history(self.decisions._case(case))
        if not history or stamp(now) < stamp(history[-1][0]["recorded_at"]):
            raise DraftError("Customer decision is unavailable at this clock.")
        for record, digest in history:
            if record["decision_id"] == ident:
                break
        else:
            raise DraftError("Customer decision does not belong to this case.")
        current = record == history[-1][0]
        if current:
            current = self.decisions.read_current(case, now=now) == record
        if require_current and not current:
            raise DraftError("DRAFT_BLOCKED_HISTORICAL")
        return record, digest, current

    def save(self, case, decision_id, *, mode, now):
        """Create at most one draft for an eligible decision, or replay its saved bytes."""
        _offline(mode)
        record, digest, _ = self._decision(case, decision_id, now, require_current=True)
        draft, files = self._render_draft(record, digest)
        if draft is None or draft["state"] == MISSING_TERMS:
            return {"state": MISSING_TERMS, "draft": None}
        self._save_once(self._folder(draft["task_id"]), files)
        draft = self.reuse(case, decision_id, mode=mode, now=now)
        return {"state": draft["state"], "draft": draft}

    def reload(self, case, decision_id, *, mode, now):
        """Verify saved bytes and distinguish a current draft from a superseded draft."""
        _offline(mode)
        record, digest, current = self._decision(case, decision_id, now, require_current=False)
        draft, expected = self._render_draft(record, digest)
        if draft is None or draft["state"] == MISSING_TERMS:
            raise DraftError(MISSING_TERMS)
        if self._read(self._folder(draft["task_id"])) != expected:
            raise DraftError("Saved draft bytes do not match the decision and dossier.")
        return {"state": "CURRENT" if current else "HISTORICAL", "draft": draft}

    def reuse(self, case, decision_id, *, mode, now):
        """Read current draft content for offline reuse."""
        saved = self.reload(case, decision_id, mode=mode, now=now)
        if saved["state"] != "CURRENT":
            raise DraftError("DRAFT_BLOCKED_HISTORICAL")
        return saved["draft"]
