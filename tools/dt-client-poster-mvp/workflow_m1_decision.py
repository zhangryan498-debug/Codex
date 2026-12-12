"""Local PH decision revisions in the existing profile tasks directory.

Construct from trusted profile/workspace/shop context. save() accepts an expected
parent, case-scoped retry key, pinned task IDs and saved-result hashes, cutoff,
actor_choice (prepare/defer, or None for an observed system stop), and reason.
The mapping is a prior local task artifact (MAPPING_FILE) linking a workspace
case, both identities, its revision and validity, and an optional seller dossier.
read_current() rechecks the same evidence at the caller's trusted local clock.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import workflow_competitor_supplier as supplier
from workflow_lead_weekly import encode
from workflow_live_rehearsal import amount, check, identify, stamp, task_id
import workflow_ph_listing_library as listing
import workflow_selection_screen as selection
from role_tools import SYNTHETIC


PH = ("PH", "PHP", SYNTHETIC)
STOP = "ELIMINATE_RED_LINE"
MAPPING_FILE = "m1-seller-mapping.json"
MAPPING_TOOL = "m1-seller-mapping"
REQUEST_FIELDS = ("loop_product_id idempotency_key parent_decision_id source_task_ids "
                  "result_sha256 cutoff actor_choice reason")
RESEARCH_ID = ("site", "observed_shop", "product_id", "sku_id")
SELLER_ID = ("workspace_id", "site", "seller_shop", "product_id", "sku_id", "sku_revision")


class DecisionError(ValueError):
    """Invalid or unavailable local evidence, context, or transition."""


class DecisionConflict(DecisionError):
    """A retry key changed payload or the expected parent is stale."""


def _digest(raw):
    return sha256(raw).hexdigest()


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise DecisionError(f"{label} is required.")


def _validate_request(request):
    check(request, REQUEST_FIELDS, "Decision")
    identify(request["loop_product_id"], "Case")
    identify(request["idempotency_key"], "Retry key")
    if request["parent_decision_id"] is not None:
        task_id(request["parent_decision_id"], "Parent decision")
    _text(request["reason"], "Decision reason")
    if request["actor_choice"] not in (None, "prepare", "defer"):
        raise DecisionError("Invalid customer choice.")
    ids, hashes = request["source_task_ids"], request["result_sha256"]
    if not isinstance(ids, dict) or set(ids) not in (
        {"mapping", "research", "screening"}, {"mapping", "research", "screening", "dossier"}
    ):
        raise DecisionError("Mapping, research and screening are required.")
    check(hashes, " ".join(ids), "Saved-byte digests")
    for kind, ident in ids.items():
        task_id(ident, kind)
        identify(hashes[kind], kind, r"[a-f0-9]{64}")


class DecisionStore:
    """Append and read a local case. Validation raises ValueError or DecisionError.

    save returns (decision, created). An exact retry can return a historical
    decision with created=False. Consumers use read_current for eligibility.
    """

    def __init__(self, tasks_dir, *, workspace_id, seller_shop):
        _text(workspace_id, "Workspace")
        _text(seller_shop, "Seller shop")
        self.tasks_dir = Path(tasks_dir).resolve(strict=True)
        self.workspace_id = workspace_id
        self.seller_shop = seller_shop

    def _read(self, path):
        real = path.resolve(strict=True)
        if real != path or not real.is_relative_to(self.tasks_dir):
            raise DecisionError("Result path leaves its local task.")
        return real.read_bytes()

    def _artifact(self, kind, request, files, tool):
        ident = request["source_task_ids"][kind]
        folder = self.tasks_dir / ident
        raw = self._read(folder / files["json"])
        if _digest(raw) != request["result_sha256"][kind]:
            raise DecisionError(f"{kind} saved-byte digest mismatch.")
        result = json.loads(raw)
        if tuple(result[k] for k in ("site", "currency", "scope")) != PH:
            raise DecisionError(f"{kind} must have PH/PHP synthetic scope.")
        if (result["task_id"], result["tool_id"]) != (ident, tool):
            raise DecisionError(f"{kind} task identity mismatch.")
        return result, {k: raw if k == "json" else self._read(folder / name) for k, name in files.items()}

    def _bind(self, request, now):
        try:
            return self._bind_evidence(request, now)
        except DecisionError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise DecisionError("Decision evidence is unavailable or invalid.") from error

    def _bind_evidence(self, request, now):
        cutoff, clock = stamp(request["cutoff"]), stamp(now)
        mapping, _ = self._artifact("mapping", request, {"json": MAPPING_FILE}, MAPPING_TOOL)
        check(mapping, "site currency scope task_id tool_id loop_product_id mapping_revision "
              "research_identity seller_identity source_ref observed_at valid_until dossier_task_id", "Mapping")
        amount(mapping["mapping_revision"], "Mapping revision", lo=1, nullable=False)
        _text(mapping["source_ref"], "Mapping source")
        research_id, seller_id = mapping["research_identity"], mapping["seller_identity"]
        for identity, fields in ((research_id, RESEARCH_ID), (seller_id, SELLER_ID)):
            check(identity, " ".join(fields), "Mapped identity")
            for key in fields:
                if key != "sku_revision":
                    _text(identity[key], key)
        amount(seller_id["sku_revision"], "Seller SKU revision", lo=1, nullable=False)
        if (mapping["loop_product_id"], seller_id["workspace_id"], seller_id["seller_shop"],
                seller_id["site"], research_id["site"]) != (
                request["loop_product_id"], self.workspace_id, self.seller_shop, "PH", "PH"):
            raise DecisionError("Mapping belongs to another case, workspace, shop or site.")

        research, research_files = self._artifact("research", request, supplier.FILES, supplier.TOOL)
        screening, screen_files = self._artifact("screening", request, selection.FILES, selection.TOOL)
        pin = {"task_id": research["task_id"], "result_sha256": _digest(research_files["json"]),
               "receipt_sha256": _digest(research_files["receipt"])}
        if (json.loads(research_files["receipt"]) != supplier.receipt(
                research, research_files["json"], research_files["report"])
                or json.loads(screen_files["receipt"]) != selection.receipt(screening, screen_files)
                or screening["upstream"] != {"research": pin}
                or research["execution_authorized"] is not False or screening["execution_authorized"] is not False):
            raise DecisionError("Research or screening receipt does not match.")
        source = research["candidates"]
        times = {
            "mapping": {"observed_at": mapping["observed_at"], "valid_until": mapping["valid_until"]},
            "research": {"observed_at": source["captured_at"], "valid_until": source["valid_until"],
                         "evaluated_at": research["evaluated_at"]},
            "screening": {"observed_at": screening["as_of"], "valid_until": screening["next_review_at"]},
        }
        if not stamp(source["captured_at"]) <= stamp(research["evaluated_at"]) <= stamp(screening["as_of"]):
            raise DecisionError("Research and screening clocks disagree.")

        identity = [research_id[key] for key in RESEARCH_ID[1:]]
        products = [row for row in research["products"] if row["identity"] == identity]
        rows = [row for row in screening["candidates"] if row["identity"] == identity]
        if len(products) != 1 or len(rows) != 1:
            raise DecisionError("Mapped research shop/product/SKU is absent or ambiguous.")
        candidate = rows[0]
        observations = candidate["evidence"]
        times["screening"]["observations"] = {
            key: obs["captured_at"] for key, obs in observations.items()
        }
        if any(stamp(value) > stamp(screening["as_of"]) for value in times["screening"]["observations"].values()):
            raise DecisionError("Screening observation is later than its cutoff.")

        if mapping["dossier_task_id"] != request["source_task_ids"].get("dossier"):
            raise DecisionError("Dossier task must match the seller mapping.")
        if mapping["dossier_task_id"] is not None:
            dossier, files = self._artifact("dossier", request, listing.FILES, listing.DOSSIER)
            facts = ("product_id", "sku_id", "sku_revision")
            source = dossier["source"]
            seller_sku = tuple(seller_id[key] for key in facts)
            if (source is None or tuple(dossier[key] for key in facts) != seller_sku
                    or tuple(source["catalog"][key] for key in facts) != seller_sku
                    or dossier["execution_authorized"] is not False
                    or json.loads(files["receipt"]) != listing._receipt(dossier, files["json"], files["report"])
                    or not stamp(source["observed_at"]) <= stamp(dossier["as_of"]) <= cutoff):
                raise DecisionError("Dossier does not match the mapped seller evidence.")
            times["dossier"] = {key: source[key] for key in ("observed_at", "valid_until")}
        if not all(stamp(row["observed_at"]) <= cutoff <= clock < stamp(row["valid_until"])
                   for row in times.values()):
            raise DecisionError("Evidence is outside its valid interval.")

        complete_quote = False
        for row in products[0]["suppliers"]:
            if row["grade"] != "A_SYNTHETIC_EXACT_SKU":
                continue
            quote = row["quote"]
            if quote["currency"] not in (None, "PHP"):
                raise DecisionError("Supplier quote currency must be PHP.")
            amount(quote["amount_minor"], "Quote amount")
            amount(quote["moq"], "MOQ", lo=1)
            amount(quote["pieces_per_unit"], "Items per quote unit", lo=1)
            complete_quote |= all(quote[key] is not None for key in (
                "currency", "moq", "amount_minor", "pieces_per_unit", "unit", "moq_unit", "source_ref"))
        choice, state = request["actor_choice"], candidate["state"]
        system_block = STOP if state == STOP else None
        if (choice is None) != (system_block is not None):
            raise DecisionError("Customer choice and an observed system stop are mutually exclusive.")
        if choice == "prepare" and (state != "READY_FOR_OFFLINE_TRIAL_REVIEW" or not complete_quote):
            raise DecisionError("Prepare requires ready screening and a complete exact-SKU quote.")

        gate_rows = candidate["gates"]
        bool_keys = selection.BOOLEAN_GATES["PH"]
        if set(gate_rows) != {*bool_keys, selection.RATE_GATE["PH"]}:
            raise DecisionError("Screening gates are incomplete.")
        gates = {}
        for key in bool_keys:
            gate = gate_rows[key]
            value = gate["hit"]
            evidence = observations.get(gate["evidence_id"])
            if (value is not None and type(value) is not bool
                    or gate.get("initial_state", gate["review_state"]) != selection.gate_status(value, evidence)):
                raise DecisionError("Screening gate disagrees with its source.")
            gates[key] = None if gate["review_state"].startswith("PENDING") else value
        hits = [key for key, gate in gate_rows.items() if gate["review_state"] == "HIT"]
        if (set(hits) != set(candidate["hit_gates"]) or bool(hits) != bool(system_block)
                or any(gate_rows[key]["evidence_id"] not in observations for key in hits)):
            raise DecisionError("A system stop requires a sourced hit.")
        gate_observations = {}
        for key, gate in gate_rows.items():
            evidence_id = gate["evidence_id"]
            if gate["review_state"] not in ("HIT", "CLEARED_FIXTURE") or evidence_id not in observations:
                continue
            evidence = observations[evidence_id]
            _text(evidence["source_ref"], "Gate observation source")
            gate_observations[key] = {
                "review_state": gate["review_state"], "evidence_id": evidence_id,
                "captured_at": evidence["captured_at"], "source_ref": evidence["source_ref"],
            }
        times["screening"]["gate_observations"] = gate_observations
        return {
            "research_identity": research_id, "seller_identity": seller_id,
            "sku_revision": seller_id["sku_revision"], "mapping_revision": mapping["mapping_revision"],
            "mapping_source_ref": mapping["source_ref"], "evidence_times": times,
            "screening_state": state, "system_block": system_block, "hit_gates": candidate["hit_gates"],
            "system_evidence_refs": [gate_observations[key]["source_ref"] for key in hits],
            "boolean_gates": gates, "previous_research_task_id": research["previous_research_task_id"],
        }

    def _case(self, loop_product_id):
        identify(loop_product_id, "Case")
        case_id = _digest(encode(["m1-decision", self.workspace_id, loop_product_id]))[:32]
        return self.tasks_dir / case_id

    def _history(self, folder):
        history = []
        try:
            if folder.resolve() != folder:
                raise DecisionError("Decision folder leaves its local task.")
            paths = sorted(folder.glob("m1-decision-*.json"))
            for revision, path in enumerate(paths, 1):
                raw = self._read(path)
                record = json.loads(raw)
                request = {key: record[key] for key in REQUEST_FIELDS.split()}
                _validate_request(request)
                fields = self._bind(request, record["recorded_at"])
                parent = history[-1] if history else None
                self._validate_transition(request, fields, record["recorded_at"], parent)
                expected = self._record(request, fields, revision, record["recorded_at"], parent)
                if (self._case(request["loop_product_id"]) != folder or record != expected
                        or path.name != self._filename(revision)
                        or any(row[0]["idempotency_key"] == request["idempotency_key"] for row in history)):
                    raise DecisionError("Stored decision lineage is invalid.")
                history.append((record, _digest(raw)))
        except DecisionError:
            raise
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise DecisionError("Stored decision could not be verified.") from error
        return history

    @staticmethod
    def _validate_transition(request, fields, now, parent):
        previous = parent[0] if parent else None
        if request["parent_decision_id"] != (previous["decision_id"] if previous else None):
            raise DecisionConflict("Expected parent is stale.")
        if previous is None:
            return
        same_mapping = request["result_sha256"]["mapping"] == previous["result_sha256"]["mapping"]
        old_seller = previous["seller_identity"]
        new_seller = fields["seller_identity"]
        if (stamp(request["cutoff"]) < stamp(previous["cutoff"])
                or stamp(now) < stamp(previous["recorded_at"])
                or fields["research_identity"] != previous["research_identity"]
                or (new_seller["sku_revision"] == old_seller["sku_revision"] and new_seller != old_seller)
                or new_seller["sku_revision"] < old_seller["sku_revision"]
                or fields["mapping_revision"] != previous["mapping_revision"] + (0 if same_mapping else 1)
                or (request["source_task_ids"]["research"] != previous["source_task_ids"]["research"]
                    and (fields["previous_research_task_id"] != previous["source_task_ids"]["research"]
                         or stamp(fields["evidence_times"]["research"]["evaluated_at"])
                         <= stamp(previous["evidence_times"]["research"]["evaluated_at"])))
                or stamp(fields["evidence_times"]["screening"]["observed_at"])
                < stamp(previous["evidence_times"]["screening"]["observed_at"])
                or (previous["system_block"] and not fields["system_block"]
                    and request["source_task_ids"]["research"] == previous["source_task_ids"]["research"])):
            raise DecisionError("Invalid decision transition.")

    @staticmethod
    def _filename(revision):
        return f"m1-decision-{revision:012d}.json"

    def _record(self, request, fields, revision, now, parent):
        active = parent[0]["active_system_gates"].copy() if parent else {}
        observations = fields["evidence_times"]["screening"]["gate_observations"]
        for key, observation in observations.items():
            prior = active.get(key)
            newer = prior is None or stamp(observation["captured_at"]) > stamp(prior["captured_at"])
            if observation["review_state"] == "HIT" and newer:
                active[key] = observation
            elif observation["review_state"] == "CLEARED_FIXTURE" and prior and newer:
                del active[key]
        if active and fields["system_block"] is None:
            raise DecisionError("System stop requires newer sourced clearance for " + ", ".join(sorted(active)) + ".")
        return {
            **request, **fields, "recorded_at": now,
            "decision_id": _digest(encode([self._case(request["loop_product_id"]).name, revision]))[:32],
            "decision_revision": revision, "parent_decision_sha256": parent[1] if parent else None,
            "active_system_gates": active, "execution_authorized": False,
        }

    def save(self, request, *, now):
        """Atomically publish one revision or replay the original record."""
        _validate_request(request)
        folder = self._case(request["loop_product_id"])
        while True:
            history = self._history(folder)
            for record, _ in history:
                if record["idempotency_key"] == request["idempotency_key"]:
                    if encode({key: record[key] for key in REQUEST_FIELDS.split()}) != encode(request):
                        raise DecisionConflict("Retry key already binds a different request.")
                    return record, False
            parent = history[-1] if history else None
            if request["parent_decision_id"] != (parent[0]["decision_id"] if parent else None):
                raise DecisionConflict("Expected parent is stale.")
            fields = self._bind(request, now)
            self._validate_transition(request, fields, now, parent)
            revision = len(history) + 1
            record = self._record(request, fields, revision, now, parent)
            folder.mkdir(exist_ok=True)
            if folder.resolve(strict=True) != folder:
                raise DecisionError("Decision folder leaves its local task.")
            temp = folder / f".{uuid4().hex}.tmp"
            try:
                with temp.open("xb") as stream:
                    stream.write(encode(record))
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    # A complete file claims the next revision without replacing a competing writer.
                    os.link(temp, folder / self._filename(revision))
                except FileExistsError:
                    continue
                return record, True
            finally:
                temp.unlink(missing_ok=True)

    def read_current(self, loop_product_id, *, now):
        """Return the latest verified record, or None for a case with no decision."""
        history = self._history(self._case(loop_product_id))
        if not history:
            return None
        record, _ = history[-1]
        if stamp(now) < stamp(record["recorded_at"]):
            raise DecisionError("Read clock precedes the current decision.")
        self._bind({key: record[key] for key in REQUEST_FIELDS.split()}, now)
        return record

    def inspect_evidence(self, request, *, now):
        """Verify pinned evidence without reading or appending a decision."""
        _validate_request(request)
        return self._bind(request, now)

    def read_history(self, loop_product_id):
        """Return the verified lineage, validating each record at its recorded time."""
        return [record for record, _ in self._history(self._case(loop_product_id))]

    def inspect_choice(self, request, *, now):
        """Check whether a choice could append to the current lineage, without writing."""
        fields = self.inspect_evidence(request, now=now)
        history = self._history(self._case(request["loop_product_id"]))
        parent = history[-1] if history else None
        self._validate_transition(request, fields, now, parent)
        self._record(request, fields, len(history) + 1, now, parent)

    def inspect_successor(self, request, fields, now, previous_request, previous_fields):
        """Apply the decision lineage rules to two linked screenings before any save."""
        prior = {**previous_request, **previous_fields, "recorded_at": previous_request["cutoff"],
                 "decision_id": None}
        self._validate_transition(request, fields, now, (prior, None))

    def with_trusted_history(self, *, now):
        """Apply the request clock to each history snapshot read by this operation."""
        return _TrustedHistoryStore(self, now)


class _TrustedHistoryStore(DecisionStore):
    def __init__(self, store, now):
        self.tasks_dir = store.tasks_dir
        self.workspace_id = store.workspace_id
        self.seller_shop = store.seller_shop
        self._clock = stamp(now)

    def _history(self, folder):
        # Historical evidence keeps its original validation time. Check the same
        # snapshot that the caller will read or the atomic save loop may replay.
        history = super()._history(folder)
        if history and self._clock < stamp(history[-1][0]["recorded_at"]):
            raise DecisionError("Request clock precedes the current decision.")
        return history
