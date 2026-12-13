"""Offline custody and recovery checks against the accepted M1 and M2 stores."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from threading import Barrier
import unittest
from unittest.mock import Mock, patch

from verify_m2_context import EGRESS, block_egress

if __name__ == "__main__":
    sys.addaudithook(block_egress)

import verify_m2_simulation as fixture
from m2_case import EXPIRES, FIRST, LATER, m1
from workflow_m2_context import BindingError
import workflow_m2_journal as journal
import workflow_m2_simulation as simulation


class JournalTest(unittest.TestCase):
    setUp = fixture.SimulationTest.setUp
    configure = fixture.SimulationTest.configure
    intake = fixture.SimulationTest.intake
    policy = fixture.SimulationTest.policy
    ready = fixture.SimulationTest.ready
    request = fixture.SimulationTest.request
    read_only = fixture.SimulationTest.read_only

    def start(self, **kwargs):
        self.ready()
        self.journal = journal.JournalStore(self.app, **kwargs)
        return self.request()

    def records(self):
        return sorted(self.journal.root.rglob("*.json"))

    def denied(self, code, operation, *args):
        with self.assertRaises(BindingError) as raised:
            self.read_only(operation, *args)
        self.assertEqual(raised.exception.code, code)

    def inspect(self, screening=None, **kwargs):
        return self.read_only(self.journal.inspect, screening or self.screening, **kwargs)

    def restart(self, **kwargs):
        self.case.close()
        self.case.open()
        self.app = self.case.app
        self.journal = journal.JournalStore(self.app, **kwargs)

    def reservation(self, request):
        class StopAfterReservation(Exception):
            pass

        def crash(envelope):
            paths = self.records()
            self.assertEqual(len(paths), 1)
            event = json.loads(paths[0].read_bytes())
            self.assertEqual(event["kind"], "reservation")
            self.assertEqual(event["value"]["envelope"], envelope)
            raise StopAfterReservation()

        with patch.object(simulation, "simulate", side_effect=crash) as run:
            with self.assertRaises(StopAfterReservation):
                self.journal.submit(request)
        run.assert_called_once()
        return run.call_args.args[0]

    def test_absence_is_read_only_and_clock_is_sampled_once(self):
        request = self.start()
        self.assertEqual(self.inspect()["history"], [])
        self.assertFalse(self.journal.root.exists())
        with patch.object(self.app, "m1_clock", return_value=FIRST) as clock:
            accepted = self.journal.submit(request)
            clock.assert_called_once()
        self.assertEqual(accepted["outcome"], simulation.ACCEPTED)
        with patch.object(self.app, "m1_clock", return_value=FIRST) as clock:
            self.inspect(idempotency_key=request["idempotency_key"])
            clock.assert_called_once()

    def race(self, same_key):
        request = self.start()
        other = request if same_key else {**request, "idempotency_key": "competing"}
        barrier = Barrier(2, timeout=10)

        def submit(payload):
            barrier.wait()
            try:
                return self.journal.submit(payload)
            except BindingError as error:
                return error.code

        with patch.object(simulation, "simulate", wraps=simulation.simulate) as run:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(submit, request)
                second = pool.submit(submit, other)
                results = [first.result(timeout=30), second.result(timeout=30)]
        run.assert_called_once()
        self.assertEqual(len(self.records()), 2)
        self.assertEqual(len(self.inspect()["history"]), 1)
        views = [row for row in results if isinstance(row, dict)]
        self.assertEqual(sum(row["created"] for row in views), 1)
        self.assertTrue(all(row["outcome"] == simulation.ACCEPTED for row in views))
        if same_key:
            self.assertEqual(len(views), 2)
            self.assertEqual(views[0]["receipt"], views[1]["receipt"])
        else:
            self.assertIn(journal.DUPLICATE, results)

    def test_same_key_race(self):
        self.race(same_key=True)

    def test_competing_keys_race(self):
        self.race(same_key=False)

    def test_settled_replay_conflict_and_success_fence(self):
        request = self.start()
        accepted = self.journal.submit(request)
        self.restart()
        self.case.now = (simulation.stamp(FIRST).replace(second=1)).isoformat()
        with patch.object(simulation, "simulate", side_effect=AssertionError("duplicate simulator call")):
            replay = self.read_only(self.journal.submit, request)
            self.assertEqual(replay, {**accepted, "created": False})
            self.assertEqual(self.inspect(idempotency_key="absent")["history"], [])
            # Explicitly choosing the existing evidenced row price changes the
            # normalized intent without changing the validated listing claims.
            fields = accepted["receipt"]["envelope"]["payload"]["fields"]
            row = next(item for item in fields if item["path"].endswith(".price_cents"))
            ref = row["path"].split(".")[-2]
            changed = {**request, "edits": {"price_edits": {ref: row["proposed"]}}}
            self.denied(journal.CONFLICT, self.journal.submit, changed)
            self.denied(journal.DUPLICATE, self.journal.submit, {**request, "idempotency_key": "new"})

    def test_restart_and_proven_completion(self):
        request = self.start()
        envelope = self.reservation(request)
        ident = envelope["envelope_id"]
        untouched = self.records()[0].read_bytes()
        proof = {"raw": None}
        self.restart(read_local_proof=lambda key: proof["raw"] if key == ident else None)
        self.case.now = simulation.stamp(FIRST).replace(second=2).isoformat()

        with patch.object(simulation, "simulate", side_effect=AssertionError("recovery simulated")) as run:
            pending = self.inspect()["history"][0]
            self.assertEqual(pending["outcome"], simulation.UNCERTAIN)
            self.assertIsNone(pending["receipt"])
            uncertain = simulation.finish_simulation(envelope, {}, completion="uncertain")
            for raw in (None, fixture.encode(uncertain)):
                proof["raw"] = raw
                self.assertEqual(self.read_only(self.journal.reconcile, self.screening, ident), pending)
                for key in (request["idempotency_key"], "fresh"):
                    self.denied(journal.LOCKED, self.journal.submit, {**request, "idempotency_key": key})
            foreign = simulation.build_envelope(self.app, {**request, "idempotency_key": "foreign"})
            proof["raw"] = fixture.encode(simulation.finish_simulation(foreign, {}, completion="terminal"))
            self.denied(journal.INVALID, self.journal.reconcile, self.screening, ident)
            actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
            proof["raw"] = fixture.encode(simulation.finish_simulation(envelope, actual, completion="complete"))
            with patch.object(self.app, "m1_clock", side_effect=[self.case.now]) as clock:
                resolved = self.journal.reconcile(self.screening, ident)
            clock.assert_called_once_with()
            self.assertTrue(resolved["created"])
            self.assertEqual(resolved["outcome"], simulation.ACCEPTED)
            self.assertEqual(self.records()[0].read_bytes(), untouched)
            self.assertEqual(len(self.records()), 2)
            self.restart(read_local_proof=lambda _: self.fail("settled attempt looked up proof"))
            self.assertEqual(self.read_only(self.journal.reconcile, self.screening, ident),
                             {**resolved, "created": False})
            self.assertEqual(self.read_only(self.journal.submit, request), {**resolved, "created": False})
        run.assert_not_called()

    def check_completed_terminal_proof(self, path, status, reason):
        request = self.start()

        def readback(envelope):
            actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
            if status == "MISSING":
                del actual[path]
            else:
                actual[path] += 1
            return simulation.finish_simulation(envelope, actual, completion="complete")

        # Simulate a reservation surviving a restart before its result was stored.
        envelope = self.reservation(request)
        ident = envelope["envelope_id"]
        proof = readback(envelope)
        self.assertEqual(proof["outcome"], simulation.TERMINAL)
        self.assertEqual([(row["path"], row["status"], row["reason"])
                          for row in proof["fields"] if row["status"] != "MATCH"],
                         [(path, status, reason)])
        reservation, = self.records()
        original = reservation.read_bytes()
        reader = Mock(return_value=fixture.encode(proof))
        self.restart(read_local_proof=reader)
        self.case.now = simulation.stamp(FIRST).replace(second=2).isoformat()

        with patch.object(simulation, "simulate", side_effect=AssertionError("recovery simulated")) as run:
            resolved = self.journal.reconcile(self.screening, ident)
            self.assertTrue(resolved["created"])
            self.assertEqual(resolved["envelope_id"], ident)
            self.assertEqual(resolved["outcome"], simulation.TERMINAL)
            self.assertEqual(resolved["receipt"], proof)
            reader.assert_called_once_with(ident)
            original_path, resolution_path = self.records()
            self.assertEqual(original_path, reservation)
            self.assertEqual(original_path.read_bytes(), original)
            event = json.loads(resolution_path.read_bytes())
            self.assertEqual((event["kind"], event["envelope_id"], event["previous_sha256"]),
                             ("resolution", ident, json.loads(original)["sha256"]))
            self.assertEqual(event["value"]["receipt"], proof)

            reader.reset_mock()
            self.restart(read_local_proof=reader)
            replay = {**resolved, "created": False}
            self.assertEqual(self.inspect()["history"], [replay])
            self.assertEqual(self.read_only(self.journal.reconcile, self.screening, ident), replay)
            self.assertEqual(self.read_only(self.journal.submit, request), replay)
            reader.assert_not_called()
        run.assert_not_called()

        fresh = {**request, "idempotency_key": "explicit-retry"}
        with patch.object(simulation, "build_envelope", wraps=simulation.build_envelope) as build:
            with patch.object(simulation, "simulate", side_effect=readback) as run:
                accepted_intent = self.journal.submit(fresh)
        build.assert_called_once_with(self.app, fresh, now=self.case.now)
        run.assert_called_once()
        self.assertTrue(accepted_intent["created"])
        self.assertNotEqual(accepted_intent["envelope_id"], ident)
        self.assertEqual(accepted_intent["outcome"], resolved["outcome"])
        self.assertEqual(accepted_intent["receipt"]["fields"], resolved["receipt"]["fields"])
        self.assertEqual(len(self.records()), 4)

    def test_completed_proof_with_missing_title_settles_terminal(self):
        self.check_completed_terminal_proof("2.1.title", "MISSING", "REQUIRED_READBACK_MISSING")

    def test_completed_proof_with_divergent_weight_settles_terminal(self):
        self.check_completed_terminal_proof("2.1.package_weight_g", "MISMATCH", "DIVERGENT_READBACK")

    def test_uncertain_result_resolution_and_terminal_retry(self):
        request = self.start()

        def uncertain(envelope):
            return simulation.finish_simulation(envelope, {}, completion="uncertain")

        with patch.object(simulation, "simulate", side_effect=uncertain) as run:
            pending = self.journal.submit(request)
        run.assert_called_once()
        before = {path: path.read_bytes() for path in self.records()}
        terminal = simulation.finish_simulation(pending["receipt"]["envelope"], {}, completion="terminal")
        self.restart(read_local_proof=lambda _: fixture.encode(terminal))
        fresh = {**request, "idempotency_key": "second-intent"}
        self.denied(journal.LOCKED, self.journal.submit, fresh)
        resolved = self.journal.reconcile(self.screening, pending["envelope_id"])
        self.assertEqual(resolved["outcome"], simulation.TERMINAL)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(len(self.records()), 3)
        self.assertEqual(self.read_only(self.journal.submit, request), {**resolved, "created": False})
        with patch.object(simulation, "simulate", wraps=simulation.simulate) as run:
            self.assertEqual(self.journal.submit(fresh)["outcome"], simulation.ACCEPTED)
        run.assert_called_once()
        self.denied(journal.DUPLICATE, self.journal.submit, {**fresh, "idempotency_key": "third-intent"})

    def test_resolution_and_offline_invariants_are_rechecked_on_reload(self):
        request = self.start()
        envelope = self.reservation(request)
        proof = simulation.finish_simulation(envelope, {}, completion="terminal")
        self.restart(read_local_proof=lambda _: fixture.encode(proof))
        self.journal.reconcile(self.screening, envelope["envelope_id"])
        resolution = self.records()[-1]
        for mutation in ("break_link", "permit_publish", "foreign_envelope"):
            with self.subTest(mutation=mutation):
                good = resolution.read_bytes()
                event = json.loads(good)
                if mutation == "break_link":
                    event["previous_sha256"] = "0" * 64
                elif mutation == "permit_publish":
                    receipt = event["value"]["receipt"]
                    receipt["listing_publish_allowed"] = True
                    receipt.pop("receipt_sha256")
                    receipt["receipt_sha256"] = fixture.digest(fixture.encode(receipt))
                else:
                    foreign = simulation.build_envelope(self.app, {**request, "idempotency_key": "foreign"})
                    event["value"]["receipt"] = simulation.finish_simulation(foreign, {}, completion="terminal")
                event.pop("sha256")
                event["sha256"] = fixture.digest(fixture.encode(event))
                code = "INVALID_SIMULATION_RECEIPT" if mutation == "permit_publish" else journal.INVALID
                self.check_corruption(request, envelope["envelope_id"], code,
                                      self.damaged_bytes(resolution, fixture.encode(event)))

    def test_terminal_result_allows_only_explicit_fresh_intent(self):
        request = self.start()
        with patch.object(simulation, "simulate", side_effect=lambda envelope:
                          simulation.finish_simulation(envelope, {}, completion="terminal")) as run:
            terminal = self.journal.submit(request)
            run.assert_called_once()
            self.assertEqual(self.read_only(self.journal.submit, request), {**terminal, "created": False})
            run.assert_called_once()
        self.assertEqual(self.journal.submit({**request, "idempotency_key": "retry"})["outcome"],
                         simulation.ACCEPTED)

    def check_historical(self, screening, request, accepted, reason, code):
        inspection = self.inspect(screening)
        self.assertEqual(inspection["binding"]["reason"], reason)
        self.assertEqual(inspection["history"], [
            {**accepted, "created": False, "lifecycle_state": "HISTORICAL", "reuse_allowed": False}
        ])
        req = {**request, "screening": screening}
        for key in (req["idempotency_key"], "fresh"):
            self.denied(code, self.journal.submit, {**req, "idempotency_key": key})
        self.denied(code, self.journal.reconcile, screening, accepted["envelope_id"])

    def test_stop_and_decision_precedence(self):
        request = self.start()
        accepted = self.journal.submit(request)
        second = self.case.successor(stop=True)
        self.check_historical(second, request, accepted, "ELIMINATE_RED_LINE", journal.INELIGIBLE)
        stop = self.app.m1.record_system_stop(second, parent_decision_id=self.decision_id,
                                             idempotency_key="stop", reason="Unstable supply.", now=LATER)[0]
        self.restart()
        self.check_historical(second, request, accepted, "ELIMINATE_RED_LINE", journal.HISTORICAL)
        self.denied(journal.INELIGIBLE, self.journal.submit,
                    {**request, "screening": second, "decision_id": stop["decision_id"]})
        self.denied("SUPERSEDED_SCREENING", self.journal.submit, request)

    def test_pending_renewal_and_later_defer(self):
        request = self.start()
        envelope = self.reservation(request)
        proof = Mock(return_value=fixture.encode(simulation.simulate(envelope)))
        self.restart(read_local_proof=proof)
        pending = self.inspect()["history"][0]
        self.assertEqual(pending["envelope_id"], envelope["envelope_id"])
        self.assertEqual(pending["outcome"], simulation.UNCERTAIN)
        second = self.case.successor()
        with patch.object(simulation, "simulate", side_effect=AssertionError("historical simulation")) as run:
            self.check_historical(second, request, pending, "RENEWAL_PENDING", journal.HISTORICAL)
            defer = self.case.decide(second, choice="defer", parent=self.decision_id, key="defer")
            self.check_historical(second, request, pending, "INELIGIBLE_DECISION", journal.HISTORICAL)
            self.denied(journal.INELIGIBLE, self.journal.submit,
                        {**request, "screening": second, "decision_id": defer["decision_id"]})
        proof.assert_not_called()
        run.assert_not_called()

    def test_current_submission_rejects_nonmember_and_stale_preview(self):
        request = self.start()
        self.read_only(simulation.build_envelope, self.app, request)
        with patch.object(simulation, "simulate", side_effect=AssertionError("invalid simulation")) as run:
            self.denied("NONMEMBER_DECISION", self.journal.submit, {**request, "decision_id": "f" * 32})
            self.denied("STALE_PREVIEW", self.journal.submit, {**request, "preview_sha256": "0" * 64})
        run.assert_not_called()
        self.assertFalse(self.journal.root.exists())

    def test_fresh_key_after_terminal_still_requires_fresh_evidence(self):
        expiry = simulation.stamp(FIRST).replace(second=2).isoformat()
        row = self.configure(floor_valid_until=expiry)
        self.intake(row)
        self.policy(row)
        self.journal = journal.JournalStore(self.app)
        request = self.request()
        with patch.object(simulation, "simulate", side_effect=lambda envelope:
                          simulation.finish_simulation(envelope, {}, completion="terminal")):
            terminal = self.journal.submit(request)
        self.assertEqual(terminal["outcome"], simulation.TERMINAL)
        fresh = {**request, "idempotency_key": "new-with-expired-floor"}
        self.read_only(simulation.build_envelope, self.app, fresh)
        self.case.now = expiry
        with patch.object(self.journal, "_append", side_effect=AssertionError("stale reservation")) as append:
            with patch.object(simulation, "simulate", side_effect=AssertionError("stale simulation")) as run:
                self.denied("SOURCE_EXPIRED", self.journal.submit, fresh)
        append.assert_not_called()
        run.assert_not_called()

    def test_expired_history_and_rollback(self):
        request = self.start()
        self.case.now = (simulation.stamp(FIRST).replace(second=1)).isoformat()
        accepted = self.journal.submit(request)
        self.case.now = FIRST
        self.denied("CLOCK_ROLLBACK", self.journal.inspect, self.screening)
        self.denied("CLOCK_ROLLBACK", self.journal.submit, request)
        self.denied("CLOCK_ROLLBACK", self.journal.reconcile, self.screening, accepted["envelope_id"])
        self.case.now = EXPIRES
        self.check_historical(self.screening, request, accepted, "HISTORICAL", "EXPIRED_EVIDENCE")

    def check_corruption(self, request, ident, code, damage):
        screening = request["screening"]
        operations = ((self.journal.inspect, (screening,)),
                      (self.journal.submit, (request,)),
                      (self.journal.reconcile, (screening, ident)))
        with patch.object(simulation, "simulate", side_effect=AssertionError("corruption admitted")) as run:
            baseline = fixture.snapshot(self.case.profile)
            history, replay, reconciled = [self.read_only(fn, *args) for fn, args in operations]
            self.assertEqual(replay, reconciled)
            self.assertFalse(replay["created"])
            self.assertIn(replay["outcome"], (simulation.ACCEPTED, simulation.TERMINAL))
            self.assertEqual(replay["envelope_id"], ident)
            self.assertIn(replay, history["history"])
            with damage:
                for fn, args in operations:
                    with self.subTest(operation=fn.__name__):
                        self.denied(code, fn, *args)
            self.assertEqual(fixture.snapshot(self.case.profile), baseline)
            self.assertEqual([self.read_only(fn, *args) for fn, args in operations],
                             [history, replay, reconciled])
        run.assert_not_called()

    @staticmethod
    @contextmanager
    def damaged_bytes(path, bad):
        original = path.read_bytes() if path.exists() else None
        path.write_bytes(bad)
        try:
            yield
        finally:
            if original is None:
                path.unlink()
            else:
                path.write_bytes(original)

    @staticmethod
    @contextmanager
    def directory_in_place_of(path):
        original = path.read_bytes()
        path.unlink()
        path.mkdir()
        try:
            yield
        finally:
            path.rmdir()
            path.write_bytes(original)

    def test_corrupt_paths_records_and_links_prevent_all_operations(self):
        request = self.start()
        accepted = self.journal.submit(request)
        reservation, result = self.records()
        good = result.read_bytes()
        ident = accepted["envelope_id"]
        event = json.loads(good)
        event["previous_sha256"] = "0" * 64
        event.pop("sha256")
        event["sha256"] = fixture.digest(fixture.encode(event))
        for label, code, damage in (
            ("partial reservation", journal.INVALID, self.damaged_bytes(reservation, b'{"partial":')),
            ("broken result link", journal.INVALID, self.damaged_bytes(result, fixture.encode(event))),
            ("rogue record", journal.INVALID, self.damaged_bytes(result.parent / "rogue", good)),
            ("event directory", "INVALID_SOURCE_PATH", self.directory_in_place_of(result)),
            ("redirected case", "INVALID_SOURCE_PATH", self.redirected(result.parent)),
            ("redirected event", "INVALID_SOURCE_PATH", self.redirected(result)),
        ):
            with self.subTest(fault=label):
                self.check_corruption(request, ident, code, damage)

    def test_older_evidence_corruption_prevents_all_operations(self):
        first = self.start()
        with patch.object(simulation, "simulate", side_effect=lambda envelope:
                          simulation.finish_simulation(envelope, {}, completion="terminal")):
            terminal = self.journal.submit(first)
        payload = terminal["receipt"]["envelope"]["payload"]
        draft = self.app.tasks_dir / payload["binding"]["draft_task_id"] / m1.listing.FILES["report"]
        folder = self.app.m1.decisions._case(self.case.crosswalk["loop_product_id"])
        decision, = folder.glob("m1-decision-*.json")
        source_pin = payload["source_pins"]["sources"]["seller"]
        source, = self.store.root.rglob(source_pin["sha256"] + ".receipt")

        self.case.now = simulation.stamp(FIRST).replace(second=2).isoformat()
        renewal = self.case.decide(self.screening, parent=self.decision_id, key="later-prepare")
        self.case.save_draft(self.screening, renewal)
        self.decision_id = renewal["decision_id"]
        self.ready()
        request = self.request(idempotency_key="later-intent")
        accepted = self.journal.submit(request)
        self.assertEqual(accepted["outcome"], simulation.ACCEPTED)
        self.assertEqual([row["lifecycle_state"] for row in self.inspect()["history"]],
                         ["CURRENT", "HISTORICAL"])

        for path, code in ((draft, "INVALID_EVIDENCE"), (decision, "INVALID_EVIDENCE"),
                           (source, "INVALID_SOURCE_DIGEST")):
            with self.subTest(fault=path.name):
                self.check_corruption(request, accepted["envelope_id"], code,
                                      self.damaged_bytes(path, path.read_bytes() + b"\n"))

    @staticmethod
    def symlink(path, target):
        try:
            path.symlink_to(target, target_is_directory=target.is_dir())
        except OSError:
            # Windows can create directory junctions without symlink privilege.
            # The fallback remains in the disposable profile and uses no network.
            if os.name != "nt" or not target.is_dir():
                raise
            import _winapi
            _winapi.CreateJunction(str(target), str(path))

    @contextmanager
    def redirected(self, path):
        directory = path.is_dir()
        target = self.case.profile / "redirect-target"
        path.rename(target)
        try:
            self.symlink(path, target)
            try:
                yield
            finally:
                if directory and os.name == "nt":
                    path.rmdir()
                else:
                    path.unlink()
        finally:
            target.rename(path)

    def test_redirected_storage_fails_at_initialization_and_access(self):
        self.ready()
        self.journal = journal.JournalStore(self.app)
        target = self.case.profile / "decoy"
        target.mkdir()
        self.symlink(self.journal.root, target)
        self.denied(journal.INVALID, journal.JournalStore, self.app)
        self.denied(journal.INVALID, self.journal.inspect, self.screening)
        if os.name == "nt":
            self.journal.root.rmdir()
        else:
            self.journal.root.unlink()
        self.journal.root.write_bytes(b"not a directory")
        self.denied(journal.INVALID, journal.JournalStore, self.app)
        self.denied(journal.INVALID, self.journal.inspect, self.screening)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(fixture.audit_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(JournalTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    root = Path(__file__).resolve().parents[2]
    caches = list(root.rglob("__pycache__"))
    bytecode = list(root.rglob("*.pyc"))
    print(json.dumps({
        "tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
        "skips": len(result.skipped), "outbound_network_calls": len(EGRESS),
        "__pycache__": len(caches), "pyc": len(bytecode),
    }, sort_keys=True))
    return int(not result.wasSuccessful() or bool(result.skipped or EGRESS or caches or bytecode))


if __name__ == "__main__":
    raise SystemExit(main())
