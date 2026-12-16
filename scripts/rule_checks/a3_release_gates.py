"""Check A3 registry and release decisions offline. Exit 0/pass, 1/fail, 2/error."""
import argparse
import re
from pathlib import Path

REGISTRY = "docs/acceptance/a3-release-checklist.md"
GATES = {
    "HS-01": ("physical_fidelity", "written_signoff"),
    "HS-02": ("written_clearance",),
    "HS-03": ("layout_reviewed", "human_signoff_recorded"),
    "HS-04": ("photoshop_reopen_verified_here", "editable_layers", "signed_reopen"),
    "HS-05": ("U01", "U02", "U03", "U04", "search_terms", "written_approval"),
    "HS-06": ("non_designer", "thumbnail", "five_slots", "ad_law", "signed_qc"),
    "HS-07": ("full_clip_screening", "voiceover_licence", "bgm_licence",
              "actual_crew_signoff", "publication_authorized"),
    "HS-08": ("ph_native_review", "ph_regulatory_clearance"),
}


def open_gates(receipts, *, version, ai_scene, fallback_images, commissioned_ph):
    """Evaluate evidence fields supplied by a trusted caller for one asset set."""
    if not isinstance(version, str) or not version.strip() or any(
        type(flag) is not bool for flag in (ai_scene, fallback_images, commissioned_ph)
    ):
        raise ValueError("asset version and explicit applicability flags required")
    blocked = []
    for gate, required in GATES.items():
        if gate == "HS-08" and not commissioned_ph:
            continue
        receipt = receipts.get(gate, {})
        if not isinstance(receipt, dict) or not all(receipt.get(key) is True for key in required):
            blocked.append(gate)
            continue
        if gate == "HS-01":
            cleared = not ai_scene or receipt.get("ai_disclosure") is True
        elif gate == "HS-02":
            cleared = (receipt.get("commercial_licence") is True
                       or receipt.get("approved_substitution_complete") is True)
        elif gate == "HS-03":
            cleared = (receipt.get("cloud_http_simulated") is False
                       and receipt.get("takeout_version") == version)
        elif gate == "HS-06":
            designer, reviewer = receipt.get("designer"), receipt.get("reviewer")
            cleared = (isinstance(designer, str) and bool(designer.strip())
                       and isinstance(reviewer, str) and bool(reviewer.strip())
                       and designer.strip().casefold() != reviewer.strip().casefold()
                       and (not fallback_images or receipt.get("fallback_images_reviewed") is True))
        else:
            cleared = True
        if not cleared:
            blocked.append(gate)
    return blocked


def guarded_release(adapter, receipts, **scope):
    if open_gates(receipts, **scope):
        return False
    adapter()
    return True


def check(root):
    try:
        registry = (root / REGISTRY).read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        print(f"ERROR {REGISTRY}: {exc}")
        return 2
    rows = re.findall(r"^\|\s*\x60(HS-\d+)\x60\s*\|(?:[^|\n]*\|){5}\s*([^|\n]+)\|", registry, re.M)
    if [gate for gate, _ in rows] != list(GATES):
        print("FAIL A3 registry must list HS-01 through HS-08 exactly once")
        return 1
    # This checkout is internal QA. A registry edit cannot act as release evidence.
    for gate, status in rows:
        if status.strip() != "\x60Open (Release Checklist — Clear Before Live Listing or Publication)\x60":
            print(f"FAIL {gate}: current registry requires separate release clearance")
            return 1
    print("PASS A3 registry lists eight open release gates")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    return check(args.root)


if __name__ == "__main__":
    raise SystemExit(main())
