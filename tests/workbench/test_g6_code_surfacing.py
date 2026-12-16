"""G6 surfacing: role_source_unreadable / copy_executor_rejected reach the ordinary chain output unchanged.

Run: python tests/workbench/test_g6_code_surfacing.py  (from the repo root)
"""
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

TOOL = Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"
sys.path.insert(0, str(TOOL))

import fresh_poster_agent_runtime as runtime  # noqa: E402
import ordinary_visual_chain as chain  # noqa: E402
import planned_poster  # noqa: E402
from interactive_agent_bridge import SessionError  # noqa: E402

CODES = ("role_source_unreadable", "copy_executor_rejected")


class FakeBench:
    def __init__(self, stored):
        self.gate = threading.Lock()
        self.stored = stored
        self.agent_active = self.foreground_active = "x"

    def run_reviewed_poster_copy(self, task, scope, execute, target):
        return None  # the real one records the rejection on the task; stored already holds it

    def task(self, ident):
        return self.stored


def fake_session(stored):
    return SimpleNamespace(bench=FakeBench(stored), record={"events": []}, mock_scope=lambda: None)


def rejected(code):
    return {"id": "t1", "status": "awaiting_selling_points", "run": {"workflow": {}},
            "copy_intake": {"state": "rejected", "layout_allowed": False, "error_code": code}}


class SellingPointNew(unittest.TestCase):
    def test_named_codes_pass_through_unchanged(self):
        for code in CODES:
            with self.subTest(code=code):
                with self.assertRaises(SessionError) as caught:
                    chain.OrdinaryVisualChain.selling_point_new(fake_session(rejected(code)), {"id": "t1"}, None, "c1")
                self.assertEqual(str(caught.exception), code)

    def test_other_rejections_still_local_skill_rejected(self):
        for code in (None, "provider_limit", "something_else"):
            with self.subTest(code=code):
                with self.assertRaises(SessionError) as caught:
                    chain.OrdinaryVisualChain.selling_point_new(fake_session(rejected(code)), {"id": "t1"}, None, "c1")
                self.assertEqual(str(caught.exception), "local_skill_rejected")

    def test_awaiting_plan_with_stale_code_not_misreported(self):
        stored = {**rejected("copy_executor_rejected"), "status": planned_poster.AWAITING_PLAN}
        stored["run"]["workflow"] = {"execution_kind": "other", "invocation_id": "i"}
        with self.assertRaises(SessionError) as caught:
            chain.OrdinaryVisualChain.selling_point_new(fake_session(stored), {"id": "t1"}, None, "c1")
        self.assertEqual(str(caught.exception), "local_skill_rejected")


class RunBlockedReason(unittest.TestCase):
    """The runtime raises Denied(code) for these codes; run() must publish it as the blocked reason."""

    def run_with(self, error):
        updates = []
        session = SimpleNamespace(bench=FakeBench(None), models=0, notes=[])
        session.bootstrap = lambda: (_ for _ in ()).throw(error)
        session.note = lambda *a, **k: session.notes.append((a, k))
        session.update = lambda state, **k: updates.append((state, k))
        session.on_blocked = lambda: None
        chain.OrdinaryVisualChain.run(session)
        return updates

    def test_denied_codes_become_blocked_reason(self):
        for code in CODES:
            with self.subTest(code=code):
                self.assertEqual(self.run_with(runtime.Denied(code)), [("blocked", {"reason": code, "model_turns": 0})])

    def test_session_error_codes_become_blocked_reason(self):
        for code in CODES:
            with self.subTest(code=code):
                self.assertEqual(self.run_with(SessionError(code))[0][1]["reason"], code)


if __name__ == "__main__":
    unittest.main(verbosity=2)
