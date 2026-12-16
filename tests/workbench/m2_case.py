"""Canonical synthetic PH binding case, using the M1-A matrix and M1 stores."""

import json
from pathlib import Path
from unittest.mock import patch

import verify_m1_decision as m1
import verify_m1_seller_draft as m1_draft
from server import Workbench
from workflow_m1_seller_mapping import CONTEXT, PH, digest, publish
from workflow_lead_weekly import encode


MATRIX = m1_draft.MATRIX
CASE_PIN = MATRIX["case_pin"]
CASE = CASE_PIN["loop_product_id"]
SELLER = CASE_PIN["seller_identity"]
FIRST = CASE_PIN["as_of"]
LATER = "2026-12-13T08:00:00+08:00"
EXPIRES = "2026-12-14T08:00:00+08:00"


class M2Case:
    """Build a ready link, then optionally append a second fixed observation."""

    def __init__(self, profile):
        self.profile = Path(profile).resolve(strict=True)
        self.now = FIRST
        self.crosswalk = {
            "loop_product_id": CASE,
            "research_identity": CASE_PIN["research_identity"],
            "seller_identity": SELLER,
            "dossier_task_id": m1_draft.DOSSIER,
            **{key: CASE_PIN["identity_mapping"][key] for key in (
                "mapping_revision", "source_ref", "observed_at", "valid_until")},
        }
        publish(self.profile / CONTEXT, encode({
            **PH, "workspace_id": SELLER["workspace_id"], "seller_shop": SELLER["seller_shop"],
            "source_ref": self.crosswalk["source_ref"], "execution_authorized": False,
        }))
        self.open()
        self.evidence = m1.DecisionTest()
        self.evidence.tasks = self.app.tasks_dir
        self.first = self._screening(1)

        # The M1 seller-draft fixture supplies the already accepted copy and
        # source records. Register those records through the real Workbench.
        source = m1_draft.SellerDraftTest()
        with patch.object(m1, "HERE", self.profile):
            source.setUp()
        try:
            for row in source.sources.values():
                self.app.register_m1_seller_source(row)
            request = source.dossier()
            self.app.intake_m1_seller_dossier(self.crosswalk["dossier_task_id"], request)
        finally:
            source.doCleanups()
        self.app.intake_m1_seller_mapping(self.first, self.crosswalk)

    def open(self):
        self.app = Workbench(self.profile, m1.ROOT, None, None, m1_clock=lambda: self.now)

    def close(self):
        self.app.executor.shutdown()

    def _screening(self, revision, *, stop=False):
        fixtures = m1.fixtures
        identity = self.crosswalk["research_identity"]
        with patch.multiple(
            fixtures,
            EXACT=tuple(identity[key] for key in ("observed_shop", "product_id", "sku_id")),
            WINDOW_END=m1.decision.stamp(FIRST).replace(hour=0),
            CUTOFFS=(FIRST, LATER),
            REVIEW_AT=EXPIRES,
            CAPTURED_AT=self.crosswalk["observed_at"],
        ):
            self.evidence.predecessors = {
                row["task_id"]: (row, fixtures.predecessor_pin(row)) for row in fixtures.predecessors()
            }
            if revision == 2:
                folder = self.app.tasks_dir / fixtures.RESEARCH_TASKS[0]
                raw = (folder / m1.supplier.FILES["json"]).read_bytes()
                receipt = (folder / m1.supplier.FILES["receipt"]).read_bytes()
                result = json.loads(raw)
                self.evidence.predecessors[result["task_id"]] = (
                    result, fixtures.artifact_pin(result["task_id"], raw, receipt)
                )
            options = {"supply_cleared_at": LATER} if revision == 2 and not stop else {}
            sources = self.evidence.evidence(revision, **options)
        screening = sources["screening"][0]
        folder = self.app.tasks_dir / screening
        result = json.loads((folder / m1.selection.FILES["json"]).read_bytes())
        publish(folder / "task.json", encode({
            "id": screening, "request_id": screening, "site": "PH", "status": "ready", "result": result,
            "local_files": m1.selection.FILES,
            "source": {"tool_id": m1.selection.TOOL, "role_packet_pins": result["upstream"]},
        }))
        return screening

    def successor(self, *, stop=False):
        self.now = LATER
        second = self._screening(2, stop=stop)
        mapping = {**self.crosswalk, "mapping_revision": 2, "dossier_task_id": None} if stop else self.crosswalk
        self.app.intake_m1_seller_mapping(second, mapping, previous_screening=self.first)
        return second

    def decide(self, screening, *, choice="prepare", parent=None, key="m2-prepare"):
        with self.app.gate:
            return self.app.m1.save({
                "screening": screening, "actor_choice": choice, "parent_decision_id": parent,
                "idempotency_key": key, "reason": "Reviewed the synthetic PH desk pouch.",
            }, now=self.app.m1_clock())[0]

    def save_draft(self, screening, record):
        with self.app.gate:
            return self.app.m1_draft.run(screening, record["decision_id"], now=self.app.m1_clock())

    def artifact_hashes(self):
        return {path.relative_to(self.profile).as_posix(): digest(path.read_bytes())
                for path in sorted(self.profile.rglob("*")) if path.is_file()}
