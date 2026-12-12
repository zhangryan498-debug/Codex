"""Screen PH synthetic candidates against pinned supplier research artifacts."""

from hashlib import sha256
import json

import workflow_competitor_supplier as supplier
import workflow_selection_screen as selection
from workflow_live_rehearsal import stamp


class WorkflowError(ValueError):
    pass


def run_workflow(project, site, parameters, folder, *, research_files, research_pin):
    """Return the existing screening result and paths using a trusted upstream pin.

    The pin must come from the upstream task record. Pass the saved JSON,
    report and receipt bytes by artifact kind. Invalid evidence raises ValueError.
    """
    if site != "PH":
        raise WorkflowError("M1 screening requires PH synthetic evidence.")

    def load(task_id, source_site, tool):
        try:
            pin = {
                "task_id": task_id,
                "result_sha256": sha256(research_files["json"]).hexdigest(),
                "receipt_sha256": sha256(research_files["receipt"]).hexdigest(),
            }
            if pin != research_pin:
                raise ValueError("Research pin mismatch.")
            result = json.loads(research_files["json"])
            if (result["task_id"], result["site"], result["tool_id"]) != (task_id, source_site, tool):
                raise ValueError("Research identity mismatch.")
            expected_receipt = supplier.receipt(result, research_files["json"], research_files["report"])
            if json.loads(research_files["receipt"]) != expected_receipt:
                raise ValueError("Research receipt mismatch.")
        except (KeyError, TypeError, ValueError) as error:
            raise WorkflowError("Pinned research artifacts failed verification.") from error
        return result, pin

    linked = selection.bind(site, selection.TOOL, parameters, load)
    research = linked[1]
    source = research["candidates"]
    cutoff = stamp(parameters["as_of"])
    current = stamp(source["captured_at"]) <= cutoff < stamp(source["valid_until"])
    products = {tuple(row["identity"]): row for row in research["products"]}
    for candidate in parameters["candidates"]:
        product = products[tuple(candidate["identity"])]
        if any(line["grade"] == "A_SYNTHETIC_EXACT_SKU" for line in product["suppliers"]):
            continue
        # Missing supply blocks trial readiness while preserving pending and red-line outcomes.
        review = selection.review_candidate(site, candidate, product, parameters["rubric"], current)
        if review["state"] == "READY_FOR_OFFLINE_TRIAL_REVIEW":
            raise WorkflowError("Trial review requires A-grade exact SKU supply.")

    return selection.run_workflow(
        project, site, selection.TOOL, parameters, folder, (), None, linked=linked,
    )
