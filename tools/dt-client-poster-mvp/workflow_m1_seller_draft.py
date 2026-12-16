"""Offline seller dossier and draft adapter for an existing DecisionStore.

Pass trusted local time and mode to every operation. The caller supplies a
trusted local seller-source reader at construction. It resolves source refs
independently of the dossier request to records with seller identity, origin,
original validity, and supported terms or dimensions. The reader returns None
for unknown refs and reads only the existing local evidence. save_dossier takes a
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
TERMS = ("search_terms", "title_terms", "hashtags")


class DraftError(ValueError):
    """A draft request or its saved evidence cannot be used."""


def _offline(mode):
    if mode != "offline":
        raise DraftError("LIVE_MODE_DENIED")


class SellerDraftStore:
    def __init__(self, decisions, *, load_seller_source):
        self.decisions = decisions
        self.load_seller_source = load_seller_source

    def _source(self, ref, seller, origin):
        source = self.load_seller_source(ref)
        if (not isinstance(source, dict) or source.get("source_ref") != ref
                or source.get("kind") != "synthetic_offline_fixture" or source.get("origin") != origin
                or encode(source.get("seller_identity")) != encode(seller)
                or not isinstance(source.get("values"), dict)):
            raise DraftError("Seller source ownership does not match the mapped SKU.")
        return source

    def _verify_sources(self, evidence, terms, seller, *, at):
        catalog = evidence["catalog"]
        sku = ("product_id", "sku_id", "sku_revision")
        if (evidence["kind"] != "synthetic_offline_fixture"
                or encode([catalog[key] for key in sku]) != encode([seller[key] for key in sku])):
            raise DraftError("Seller source catalog does not match the mapped SKU revision.")
        words = self._source(evidence["source_ref"], seller, "seller_catalog")
        dimensions = self._source(catalog["source_ref"], seller, "seller_spec_sheet")
        observed = max(stamp(row.get("observed_at")) for row in (words, dimensions))
        expires = min(stamp(row.get("valid_until")) for row in (words, dimensions))
        if (stamp(evidence["observed_at"]) != observed or stamp(evidence["valid_until"]) != expires
                or not observed <= stamp(at) < expires):
            raise DraftError("Seller source validity does not match the original evidence.")
        for key in TERMS:
            permitted = words["values"].get(key)
            group = terms.get(key) if isinstance(terms, dict) else None
            if (not isinstance(group, list) or not isinstance(permitted, list)
                    or any(term not in permitted for term in group)):
                raise DraftError("Listing term is unsupported by seller evidence.")
        if (catalog["dimensions_cm"] is not None
                and encode(catalog["dimensions_cm"]) != encode(dimensions["values"].get("dimensions_cm"))):
            raise DraftError("Listing dimensions are unsupported by seller evidence.")
        return {row["source_ref"]: sha256(encode(row)).hexdigest() for row in (words, dimensions)}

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
        source_pins = self._verify_sources(source, source, expected, at=request["as_of"])
        result, files = listing.render_workflow(
            "PH", listing.DOSSIER, request, ident, linked=({}, None),
            seller_binding={"seller_identity": expected, "seller_source_sha256": source_pins},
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
        if dossier.get("seller_identity") != seller:
            raise DraftError("The seller dossier requires a matching customer decision.")
        groups = dossier["groups"]
        source_pins = self._verify_sources(dossier["source"], groups, seller, at=dossier["as_of"])
        if source_pins != dossier.get("seller_source_sha256"):
            raise DraftError("Seller source evidence changed after dossier save.")
        if not all(groups[key] for key in TERMS):
            return None, None
        link = {"loop_product_id": record["loop_product_id"], "seller_identity": seller,
                "seller_source_sha256": source_pins,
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

    def draft_task_id(self, decision_id):
        """Return the deterministic task ID without touching storage."""
        task_id(decision_id, "Customer decision")
        return self._draft_id(decision_id)

    def inspect(self, case, decision_id, *, mode, now, screening=None):
        """Verify one revision at its proper clock and inspect its draft without writes."""
        import os

        _offline(mode)
        folder = self._folder(self.draft_task_id(decision_id))
        history = self.decisions._history(self.decisions._case(case))
        if not history or stamp(now) < stamp(history[-1][0]["recorded_at"]):
            raise DraftError("Customer decision is unavailable at this clock.")
        for record, digest in history:
            if record["decision_id"] == decision_id:
                break
        else:
            raise DraftError("Customer decision does not belong to this case.")

        current = record == history[-1][0] and (screening is None or record["source_task_ids"]["screening"] == screening)
        if current and self.decisions.read_current(case, now=now) != record:
            raise DraftError("Customer decision changed during inspection.")
        exists = os.path.lexists(folder)
        if record["actor_choice"] != "prepare" or record["system_block"] is not None:
            if exists:
                raise DraftError("An ineligible decision cannot have a saved draft.")
            if "dossier" in record["source_task_ids"]:
                dossier, _ = self.decisions._artifact("dossier", record, listing.FILES, listing.DOSSIER)
                seller = record["seller_identity"]
                if (dossier.get("seller_identity") != seller
                        or self._verify_sources(dossier["source"], dossier["groups"], seller, at=dossier["as_of"])
                        != dossier.get("seller_source_sha256")):
                    raise DraftError("Seller source evidence changed after dossier save.")
            return {"state": "DRAFT_BLOCKED_INELIGIBLE_DECISION" if current else "DRAFT_BLOCKED_HISTORICAL",
                    "draft": None}

        draft, expected = self._render_draft(record, digest)
        missing = draft is None or draft["state"] == MISSING_TERMS
        if not exists:
            state = MISSING_TERMS if missing else "READY_TO_PREPARE"
            return {"state": state if current else "DRAFT_BLOCKED_HISTORICAL", "draft": None}
        if (missing or folder.is_symlink() or folder.resolve(strict=True) != folder or not folder.is_dir()
                or {path.name for path in folder.iterdir()} != set(listing.FILES.values())
                or any(path.is_symlink() or not path.is_file() for path in folder.iterdir())):
            raise DraftError("Listing artifact is incomplete or unavailable.")
        if current:
            return {"state": "CURRENT", "draft": self.reuse(case, decision_id, mode=mode, now=now)}
        if self._read(folder) != expected:
            raise DraftError("Saved draft bytes do not match the decision and dossier.")
        return {"state": "HISTORICAL", "draft": draft}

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
