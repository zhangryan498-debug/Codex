"""Replay the M1 two-pass workbench lifecycle with python -B -X utf8."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from run_workbench_tests import bind_qa_port, reserved_ports
import verify_m1_draft_route as fixture


DECISION = "/api/m1/decision"
DRAFT = fixture.PATH
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


class IntegratedReplay(unittest.TestCase):
    def test_linked_supply_stop_survives_workbench_restart(self):
        qa = fixture.DraftRouteTest()
        root = Path(self.enterContext(TemporaryDirectory(prefix="bava-tokenplan-new-test-design-qa-m1-r-"))).resolve()
        self.enterContext(patch.object(fixture.fixture.fixture, "HERE", root))
        outside_writes = []
        active = [root]
        ports = []
        unrelated_connects = []

        def guard_profile_and_ports(event, args):
            if not active:
                return
            if event == "socket.connect":
                address = args[1]
                if not isinstance(address, tuple) or address[:1] != ("127.0.0.1",) or address[1] not in ports:
                    unrelated_connects.append(event)
                    raise AssertionError("Connection outside this replay's loopback servers.")
                return
            if event == "open":
                paths = args[:1] if args[2] & WRITE_FLAGS else ()
            elif event in {"os.rename", "os.link", "os.symlink"}:
                paths = args[:2]
            elif event in {"os.mkdir", "os.rmdir", "os.remove", "os.chmod", "os.utime", "os.truncate"}:
                paths = args[:1]
            else:
                return
            for raw in paths:
                if isinstance(raw, (str, bytes, os.PathLike)):
                    path = Path(os.path.abspath(os.fsdecode(raw)))
                    if not path.is_relative_to(root):
                        outside_writes.append(event)
                        raise AssertionError(f"Write outside disposable profiles: {event}")

        sys.addaudithook(guard_profile_and_ports)
        qa.setUp()
        self.addCleanup(qa.doCleanups)
        self.addCleanup(active.clear)
        sys.addaudithook(fixture.record_writes)

        server = fixture.ThreadingHTTPServer

        def listen(address, handler):
            self.assertEqual(address, ("127.0.0.1", 0))
            listening = bind_qa_port(lambda port: server(("127.0.0.1", port), handler))
            ports.append(listening.server_port)
            return listening

        self.enterContext(patch.object(fixture, "ThreadingHTTPServer", listen))
        app, first, crosswalk, source = qa.provision()
        with qa.http(app) as call:
            prepared = qa.okay(call("POST", DECISION, qa.post(first)))["decision"]
            self.assertEqual((prepared["decision_revision"], prepared["actor_choice"], prepared["system_block"]),
                             (1, "prepare", None))
            payload = {"screening": first, "decision_id": prepared["decision_id"]}
            created = qa.okay(call("POST", DRAFT, payload))
            self.assertIs(created["created"], True)
            current = qa.view(call, first, "LOCAL_SYNTHETIC_DRAFT")["current_draft"]
            self.assertEqual(current["draft_task_id"], created["draft"]["draft_task_id"])
            self.assertEqual(current["seller_source_sha256"], {
                ref: sha256(fixture.encode(item)).hexdigest() for ref, item in source.sources.items()
            })
            for key in ("execution_authorized", "listing_publish_allowed", "model_called", "provider_called"):
                self.assertIs(current[key], False)
            folder = qa.folder(app, payload)
            original = self.draft_hashes(folder)
            original_draft = json.loads((folder / fixture.listing.FILES["json"]).read_bytes())
            first_records = [p.read_bytes() for p in app.tasks_dir.glob("*/m1-decision-000000000001.json")]
            self.assertEqual(len(first_records), 1)
            first_digest = sha256(first_records[0]).hexdigest()
            self.assertEqual((original_draft["decision_id"], original_draft["decision_sha256"]),
                             (prepared["decision_id"], first_digest))

            qa.now = fixture.fixture.LATER
            second = qa.screening(app, 2)
            app.intake_m1_seller_mapping(second, {**crosswalk, "mapping_revision": 2, "dossier_task_id": None},
                                         previous_screening=first)
            stopped, recorded = app.record_m1_system_stop(
                second, parent_decision_id=prepared["decision_id"], idempotency_key="m1-r-supply-stop",
                reason="The newer synthetic observation withdrew the supply commitment.",
            )
            self.assertIs(recorded, True)
        app.executor.shutdown()

        restarted = qa.workbench()
        case = crosswalk["loop_product_id"]
        self.assertEqual(restarted.m1.decisions.read_history(case), [prepared, stopped])
        self.assertEqual([p.read_bytes() for p in restarted.tasks_dir.glob("*/m1-decision-000000000001.json")],
                         first_records)
        self.assertEqual(stopped["parent_decision_sha256"], first_digest)
        self.assertEqual((stopped["decision_revision"], stopped["parent_decision_id"], stopped["actor_choice"],
                          stopped["system_block"], stopped["hit_gates"], stopped["system_evidence_refs"]),
                         (2, prepared["decision_id"], None, fixture.STOP, ["unstable_supply"],
                          ["SYN-supply-review-2"]))
        self.assert_source_chain(restarted, prepared, first, 1, "READY_FOR_OFFLINE_TRIAL_REVIEW")
        self.assert_source_chain(restarted, stopped, second, 2, fixture.STOP)

        with qa.http(restarted) as call:
            view = qa.view(call, second, fixture.INELIGIBLE, fixture.STOP)
            self.assertIsNone(view["current_draft"])
            self.assertEqual([row["decision_id"] for row in view["revision_history"]],
                             [stopped["decision_id"], prepared["decision_id"]])
            historical, = view["drafts"]
            self.assertEqual((historical["draft_task_id"], historical["draft_state"], historical["reuse_allowed"]),
                             (folder.name, "HISTORICAL", False))
            with qa.read_only():
                qa.error(call("POST", DRAFT, {**payload, "screening": second}), 409, fixture.HISTORICAL)
                qa.error(call("POST", DRAFT, {"screening": second, "decision_id": stopped["decision_id"]}),
                         422, fixture.INELIGIBLE)
        preserved = self.draft_hashes(qa.folder(restarted, payload))
        self.assertEqual(preserved, original)
        listing_results = restarted.tasks_dir.glob(f"*/{fixture.listing.FILES['json']}")
        self.assertEqual([p.parent for p in listing_results
                          if json.loads(p.read_bytes())["tool_id"] == fixture.listing.DRAFT], [folder])

        other_profile = root / "other"
        other_profile.mkdir()
        other = qa.configured(other_profile)
        same_sku = {**crosswalk["seller_identity"], "workspace_id": qa.context["workspace_id"]}
        self.assertNotEqual(same_sku["workspace_id"], crosswalk["seller_identity"]["workspace_id"])
        for item in source.sources.values():
            other.register_m1_seller_source({**item, "seller_identity": same_sku})
        qa.now = fixture.fixture.FIRST
        own = qa.screening(other, label="SYN-m1-r-other-workspace")
        self.assertNotIn(own, (first, second))
        other.intake_m1_seller_mapping(own, {**crosswalk, "seller_identity": same_sku, "dossier_task_id": None})
        qa.now = fixture.fixture.LATER
        with qa.http(other) as call:
            self.assertEqual(qa.okay(call("GET", f"{DECISION}?screening={own}"))["seller_identity"], same_sku)
            for screening in (first, second):
                for path in (DECISION, DRAFT):
                    qa.error(call("GET", f"{path}?screening={screening}"), 409, "m1_conflict")
                qa.error(call("POST", DRAFT, {**payload, "screening": screening}), 409, "m1_conflict")
        self.assertEqual(other.m1.decisions.read_history(case), [])
        self.assertFalse(qa.folder(other, payload).exists())
        self.assertEqual(len(ports), 3)
        self.assertFalse(set(ports) & reserved_ports())
        self.assertEqual((outside_writes, unrelated_connects), ([], []))
        print(json.dumps({
            "loopback_ports": ports, "decision_revisions": 2, "historical_drafts": 1, "usable_drafts": 0,
            "draft_sha256_before": original, "draft_sha256_after": preserved, "same_sku_workspace_isolated": True,
            "outbound_requests": len(unrelated_connects), "outbound_writes": len(outside_writes), "charges": 0,
        }, sort_keys=True), flush=True)

    def draft_hashes(self, folder):
        self.assertEqual({item.name for item in folder.iterdir()}, set(fixture.listing.FILES.values()))
        return {item.name: sha256(item.read_bytes()).hexdigest() for item in folder.iterdir()}

    def assert_source_chain(self, app, decision, screening, revision, state):
        sources = fixture.fixture
        self.assertEqual(decision["source_task_ids"]["screening"], screening)
        research = sources.evidence.RESEARCH_TASKS[revision - 1]
        self.assertEqual(decision["source_task_ids"]["research"], research)
        research_raw = (app.tasks_dir / research / sources.supplier.FILES["json"]).read_bytes()
        screening_raw = (app.tasks_dir / screening / sources.selection.FILES["json"]).read_bytes()
        research_digest = sha256(research_raw).hexdigest()
        self.assertEqual(research_digest, decision["result_sha256"]["research"])
        self.assertEqual(sha256(screening_raw).hexdigest(), decision["result_sha256"]["screening"])
        research_result, screening_result = json.loads(research_raw), json.loads(screening_raw)
        self.assertEqual(research_result["revision"], revision)
        pin = screening_result["upstream"]["research"]
        self.assertEqual((pin["task_id"], pin["result_sha256"]), (research, research_digest))
        if revision == 2:
            previous = sources.evidence.RESEARCH_TASKS[0]
            self.assertEqual(research_result["upstream"][previous]["task_id"], previous)
        selected = screening_result["candidates"][0]
        self.assertEqual((selected["match_state"], selected["state"]), ("EXACT_SKU", state))
        self.assertEqual(sum(row["rating"] for row in selected["dimensions"].values()), selected["max_score"])
        supply = selected["gates"]["unstable_supply"]
        observation = selected["evidence"][supply["evidence_id"]]
        self.assertIs(supply["hit"], revision == 2)
        self.assertEqual((observation["source_ref"], observation["captured_at"]),
                         (f"SYN-supply-review-{revision}", sources.evidence.CUTOFFS[revision - 1]))


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(fixture.fixture.guard)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(IntegratedReplay)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in fixture.fixture.fixture.ROOT.rglob("__pycache__"))
    attempts = len(fixture.fixture.EGRESS_ATTEMPTS)
    print(f"__pycache__ directories={caches} egress attempts={attempts}")
    return int(not result.wasSuccessful() or bool(caches or attempts))


if __name__ == "__main__":
    raise SystemExit(main())
