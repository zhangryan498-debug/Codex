"""Exercise the reviewed CLI grammar and the generation deny paths entirely offline."""

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import unittest
from queue import Queue
from threading import Event, current_thread
from time import sleep
from unittest.mock import Mock, patch

from verify_google_flow_adapter import MemoryState, NOW

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))
from provider_google_flow import (
    CONSENT_SECONDS, Claim, Command, Consent, GoogleFlowAdapter, ImageQuota,
    Offer, Request, Result, Scope, VideoQuote, _fingerprint,
)
from provider_google_flow_transport import GoogleFlowCliTransport, _MAX_OUTPUT


class FakeProcess:
    def __init__(self, output, exit_code=0, *, hangs=False):
        self.stdout = BytesIO(output)
        self.exit_code = exit_code
        self.hangs = hangs
        self.killed = False
        self.reaped = False

    def poll(self):
        return None if self.hangs and not self.killed else self.exit_code

    def wait(self, *, timeout):
        assert 0 <= timeout <= 5
        if self.poll() is None:
            raise subprocess.TimeoutExpired("fake", timeout)
        self.reaped = True
        return self.exit_code

    def kill(self):
        self.killed = True


class TransportTests(unittest.TestCase):
    def setUp(self):
        # This is only an existing absolute executable path. Popen is always mocked.
        self.executable = Path(sys.executable).resolve()
        self.transport = GoogleFlowCliTransport(self.executable, clock=lambda: NOW)
        self.launch = self.enterContext(patch("provider_google_flow_transport.subprocess.Popen"))

    def requests(self):
        for modality, model, mode, billing, cap, duration in (
            ("image", "nano2", "t2i", ImageQuota("quota-window", 4), None, None),
            ("video", "veo_lite", "t2v", VideoQuote(5, True), 5, 8),
        ):
            scope = Scope("fixture-profile", "fixture-task", f"fixture-{modality}", "fixture-project")
            request = Request(scope, modality, model, mode, "Synthetic shot", "9:16", duration=duration)
            yield Command("gflow_generate_" + modality, request, billing, cap, NOW + CONSENT_SECONDS)

    def payload(self, request):
        return {
            "schema": 1, "name": "gflow", "version": "0.111.0",
            "commands": [{
                "path": [request.modality, request.mode],
                "params": [{"name": "--model", "choices": [
                    "nano2" if request.modality == "image" else "veo-lite",
                ]}],
            }],
        }

    def test_both_schema_probes_use_fixed_read_only_argv(self):
        for command in self.requests():
            request = command.request
            self.launch.return_value = FakeProcess(json.dumps(self.payload(request)).encode())
            evidence = self.transport.probe(request.selection)
            self.assertEqual(evidence.model_modes, {(request.model, request.mode)})
            self.assertEqual(evidence.operations, frozenset())
            self.assertIsNone(evidence.signed_in)
            self.assertIsNone(evidence.busy)
            self.assertFalse(evidence.retirement_known)
            args, kwargs = self.launch.call_args
            self.assertEqual(args, ((str(self.executable), request.modality, request.mode,
                                     "--help", "--json"),))
            self.assertIs(kwargs["shell"], False)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stdout"], subprocess.PIPE)
            self.assertLessEqual(set(kwargs["env"]), {"SystemRoot"})
        self.assertEqual(self.launch.call_count, 2)

    def test_untrusted_schema_output_is_dropped(self):
        request = next(self.requests()).request
        payload = self.payload(request)
        raw = json.dumps(payload).encode()
        at_limit = raw.ljust(_MAX_OUTPUT)
        for name, process in (
            ("malformed", FakeProcess(b"private diagnostic")),
            ("over limit", FakeProcess(at_limit + b" ")),
            ("recursive", FakeProcess(b"[" * 4000)),
            ("invalid UTF-8", FakeProcess(raw + b"\xff")),
            ("boolean schema", FakeProcess(json.dumps({**payload, "schema": True}).encode())),
            ("version drift", FakeProcess(json.dumps({**payload, "version": "0.112.0"}).encode())),
            ("nonzero exit", FakeProcess(raw, exit_code=1)),
        ):
            with self.subTest(name=name):
                self.launch.return_value = process
                evidence = self.transport.probe(request.selection)
                self.assertFalse(evidence.model_modes or evidence.operations)
                self.assertNotIn("private diagnostic", repr(evidence))
                self.assertTrue(process.stdout.closed)
        self.launch.return_value = FakeProcess(at_limit)
        self.assertEqual(self.transport.probe(request.selection).model_modes,
                         {(request.model, request.mode)})

    def test_process_wait_timeout_kills_and_reaps_child_and_closes_stdout(self):
        request = next(self.requests()).request
        child = FakeProcess(json.dumps(self.payload(request)).encode(), hangs=True)
        process = Mock(wraps=child, stdout=child.stdout)
        self.launch.return_value = process

        evidence = self.transport.probe(request.selection)

        self.assertFalse(evidence.model_modes or evidence.operations)
        self.assertEqual([entry[0] for entry in process.mock_calls], ["wait", "poll", "kill", "wait"])
        self.assertTrue(child.killed and child.reaped and child.stdout.closed)

    def test_blocking_stdout_timeout_reaps_child_and_joins_reader_before_return(self):
        request = next(self.requests()).request
        child = FakeProcess(json.dumps(self.payload(request)).encode(), hangs=True)
        reading = Event()
        killed = Event()
        readers = []
        read = child.stdout.read

        def blocking_read(size):
            readers.append(current_thread())
            reading.set()
            if not killed.wait(timeout=2):
                raise OSError("test child remained alive")
            sleep(0.2)
            return read(size)

        def kill():
            child.kill()
            killed.set()

        output = Queue()

        def get(*, timeout):
            self.assertTrue(reading.wait(timeout=1))
            return output.get(timeout=timeout)

        child.stdout.read = blocking_read
        process = Mock(wraps=child, stdout=child.stdout)
        process.kill.side_effect = kill
        self.launch.return_value = process
        with (patch("provider_google_flow_transport._TIMEOUT", 0.05),
              patch("provider_google_flow_transport.Queue",
                    return_value=Mock(get=get, put_nowait=output.put_nowait))):
            evidence = self.transport.probe(request.selection)

        self.assertFalse(evidence.model_modes or evidence.operations)
        self.assertEqual([entry[0] for entry in process.mock_calls], ["poll", "kill", "wait"])
        self.assertTrue(child.killed and child.reaped)
        self.assertTrue(child.stdout.closed)
        self.assertFalse(readers[0].is_alive())

    def test_reader_start_failure_kills_and_reaps_child_and_closes_stdout(self):
        request = next(self.requests()).request
        child = FakeProcess(json.dumps(self.payload(request)).encode(), hangs=True)
        process = Mock(wraps=child)
        process.stdout = child.stdout
        self.launch.return_value = process
        with patch("provider_google_flow_transport.Thread.start", side_effect=RuntimeError):
            evidence = self.transport.probe(request.selection)

        self.launch.assert_called_once()
        self.assertFalse(evidence.model_modes or evidence.operations)
        self.assertEqual([entry[0] for entry in process.mock_calls], ["poll", "kill", "wait"])
        self.assertTrue(child.killed and child.reaped)
        self.assertTrue(child.stdout.closed)

    def test_schema_support_still_blocks_readiness_offer_and_approved_submit(self):
        for command in self.requests():
            request = command.request
            with self.subTest(modality=request.modality):
                raw = json.dumps(self.payload(request)).encode()
                self.launch.reset_mock()
                self.launch.side_effect = [FakeProcess(raw) for _ in range(4)]
                state = MemoryState()
                adapter = GoogleFlowAdapter(self.transport, state, lambda: NOW)
                self.assertEqual(self.transport.probe(request.selection).model_modes,
                                 {(request.model, request.mode)})
                readiness = adapter.readiness(request.selection)
                self.assertEqual(readiness.reason, "operations_unavailable")
                self.assertEqual(adapter.offer(request), (readiness, None))
                consent = Consent(Offer(_fingerprint(request), command.billing, NOW), True, NOW)
                self.assertEqual(adapter.submit(request, consent),
                                 Result(request.scope, "blocked", readiness.reason))
                self.assertEqual(state.claims, {})
                self.assertEqual(state.results, {})
                self.assertEqual(self.launch.call_count, 4)
                for launch in self.launch.call_args_list:
                    self.assertEqual(launch.args, ((str(self.executable), request.modality,
                                                    request.mode, "--help", "--json"),))

    def test_unsafe_or_missing_executable_and_cli_model_alias_do_not_launch(self):
        with self.assertRaisesRegex(ValueError, "invalid CLI executable"):
            GoogleFlowCliTransport(Path("untrusted.exe"))
        if sys.platform == "win32":
            with self.assertRaisesRegex(ValueError, "invalid CLI executable"):
                GoogleFlowCliTransport(self.executable.with_suffix(".cmd"))
        missing = GoogleFlowCliTransport(self.executable / "missing.exe")
        _, video = self.requests()
        evidence = missing.probe(video.request.selection)
        self.assertFalse(evidence.model_modes or evidence.operations)
        alias = replace(video.request.selection, model="veo-lite")
        self.assertFalse(self.transport.probe(alias).model_modes)
        self.launch.assert_not_called()

    def test_no_launch_for_billing_denials_unsafe_inputs_expiry_or_recovery(self):
        for command in self.requests():
            request = command.request
            scope = request.scope
            self.assertIsNone(self.transport.quote(request))
            self.assertEqual(self.transport.submit(command), Result(scope, "blocked", "billing_changed"))
            for expiry in (NOW, NOW + CONSENT_SECONDS + 1, float("inf"), -float("inf"),
                           float("nan"), True):
                with self.subTest(modality=request.modality, expiry=expiry):
                    expired = replace(command, consent_expires_at=expiry)
                    self.assertEqual(self.transport.submit(expired), Result(scope, "blocked", "consent_stale"))
            self.assertEqual(self.transport.submit(replace(command, max_credits=999)).status, "blocked")
            for unsafe in (replace(request, prompt="@file"), replace(request, prompt="a\x00b"),
                           replace(request, prompt="--count 4"), replace(request, count=2)):
                self.assertEqual(self.transport.submit(replace(command, request=unsafe)).status, "blocked")
            self.assertFalse(self.transport.probe(replace(request.selection, model="--profile")).model_modes)
            self.assertFalse(self.transport.probe(replace(request.selection, profile="../other")).model_modes)

            state = MemoryState()
            adapter = GoogleFlowAdapter(self.transport, state, lambda: NOW)
            self.assertEqual(adapter.submit(request, None).reason, "consent_required")
            fingerprint = _fingerprint(request)
            mismatched = Consent(Offer("other-job", command.billing, NOW), True, NOW)
            self.assertEqual(adapter.submit(request, mismatched).reason, "consent_required")
            self.assertTrue(state.claim(Claim(scope, request.modality, fingerprint)))
            ambiguous = Result(scope, "unknown", "reconcile_required")
            self.assertEqual(adapter.recover(scope), ambiguous)
            self.assertEqual(adapter.recover(scope), ambiguous)
            with_id = replace(ambiguous, provider_job_id="original-job")
            self.assertTrue(state.compare_and_set_result(ambiguous, with_id))
            self.assertEqual(adapter.recover(scope), with_id)
            self.assertEqual(adapter.recover(scope), with_id)
            saved = with_id
            for status in ("submitted", "running", "pickup_pending"):
                with self.subTest(modality=request.modality, status=status):
                    current = Result(scope, status, provider_job_id="original-job")
                    self.assertTrue(state.compare_and_set_result(saved, current))
                    self.assertEqual(adapter.recover(scope), current)
                    self.assertEqual(state.result(scope.operation_id), current)
                    saved = current
            self.assertEqual(self.transport.lookup(scope, "--unsafe"), ambiguous)
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
