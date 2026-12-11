import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from scripts.rule_checks import a3_release_gates as check

ROOT = Path(__file__).resolve().parents[2]
SCOPE = dict(version="v1", ai_scene=True, fallback_images=True, commissioned_ph=True)
# Explicit fixtures prevent the tests from learning the required fields from the check.
RECEIPTS = {
    "HS-01": dict(physical_fidelity=True, written_signoff=True, ai_disclosure=True),
    "HS-02": dict(commercial_licence=True, written_clearance=True),
    "HS-03": dict(layout_reviewed=True, human_signoff_recorded=True,
                  cloud_http_simulated=False, takeout_version="v1"),
    "HS-04": dict(photoshop_reopen_verified_here=True, editable_layers=True, signed_reopen=True),
    "HS-05": dict(U01=True, U02=True, U03=True, U04=True, search_terms=True, written_approval=True),
    "HS-06": dict(non_designer=True, designer="artist", reviewer="inspector", thumbnail=True,
                  five_slots=True, ad_law=True, signed_qc=True, fallback_images_reviewed=True),
    "HS-07": dict(full_clip_screening=True, voiceover_licence=True, bgm_licence=True,
                  actual_crew_signoff=True, publication_authorized=True),
    "HS-08": dict(ph_native_review=True, ph_regulatory_clearance=True),
}


class ReleaseGates(unittest.TestCase):
    def assert_blocked(self, receipts, gate, scope=SCOPE):
        self.assertEqual(check.open_gates(receipts, **scope), [gate])
        for operation in ("listing", "publication"):
            adapter = Mock(name=operation)
            self.assertFalse(check.guarded_release(adapter, receipts, **scope))
            adapter.assert_not_called()

    def test_open_gate_blocks_both_adapters(self):
        for gate in RECEIPTS:
            with self.subTest(gate=gate):
                receipts = {key: value for key, value in RECEIPTS.items() if key != gate}
                receipts.update(a3_accepted=True, unified_draft_allowed=True, internal_qa_approved=True)
                self.assert_blocked(receipts, gate)

    def test_each_clearance_condition(self):
        for gate, fields in RECEIPTS.items():
            for field in fields:
                with self.subTest(gate=gate, field=field):
                    receipts = deepcopy(RECEIPTS)
                    del receipts[gate][field]
                    self.assert_blocked(receipts, gate)

    def test_simulation_wrong_version_and_self_review(self):
        for gate, key, value in (("HS-03", "cloud_http_simulated", True),
                                 ("HS-03", "takeout_version", "v2"),
                                 ("HS-06", "reviewer", " Artist ")):
            with self.subTest(key=key):
                receipts = deepcopy(RECEIPTS)
                receipts[gate][key] = value
                self.assert_blocked(receipts, gate)

    def test_cleared_and_conditional_paths(self):
        for operation in ("listing", "publication"):
            adapter = Mock(name=operation)
            self.assertTrue(check.guarded_release(adapter, RECEIPTS, **SCOPE))
            adapter.assert_called_once_with()
        receipts = deepcopy(RECEIPTS)
        del receipts["HS-08"], receipts["HS-01"]["ai_disclosure"]
        del receipts["HS-06"]["fallback_images_reviewed"]
        receipts["HS-02"] = dict(approved_substitution_complete=True, written_clearance=True)
        scope = dict(SCOPE, commissioned_ph=False, ai_scene=False, fallback_images=False)
        self.assertEqual(check.open_gates(receipts, **scope), [])
        receipts["HS-02"]["approved_substitution_complete"] = False
        self.assert_blocked(receipts, "HS-02", scope)

    def test_command_rejects_missing_registry_row(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / check.REGISTRY
            target.parent.mkdir(parents=True)
            lines = (ROOT / check.REGISTRY).read_text(encoding="utf-8").splitlines()
            target.write_text("\n".join(line for line in lines if not line.startswith("|\x60HS-01\x60")
                                        and not line.startswith("| \x60HS-01\x60")), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", check.__file__,
                                     "--root", str(root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("exactly once", result.stdout)
