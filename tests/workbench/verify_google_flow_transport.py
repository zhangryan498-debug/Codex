"""Exercise the reviewed CLI grammar and the generation deny paths entirely offline."""

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, call, patch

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

    def poll(self):
        return None if self.hangs and not self.killed else self.exit_code

    def wait(self, *, timeout):
        assert 0 <= timeout <= 5
        if self.poll() is None:
            raise subprocess.TimeoutExpired("fake", timeout)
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
        for process in (
            FakeProcess(b"private diagnostic"),
            FakeProcess(b"x" * (_MAX_OUTPUT + 1)),
            FakeProcess(b"[" * 4000),
            FakeProcess(json.dumps({**payload, "version": "0.112.0"}).encode()),
            FakeProcess(json.dumps(payload).encode(), exit_code=1),
            FakeProcess(json.dumps(payload).encode(), hangs=True),
        ):
            self.launch.return_value = process
            evidence = self.transport.probe(request.selection)
            self.assertFalse(evidence.model_modes or evidence.operations)
            self.assertNotIn("private diagnostic", repr(evidence))
            self.assertTrue(process.stdout.closed)
            if process.hangs:
                self.assertTrue(process.killed)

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
        self.assertEqual(process.mock_calls, [call.poll(), call.kill(), call.wait(timeout=1)])
        self.assertTrue(child.stdout.closed)

    def test_no_launch_for_billing_denials_unsafe_inputs_expiry_or_recovery(self):
        for command in self.requests():
            request = command.request
            scope = request.scope
            self.assertIsNone(self.transport.quote(request))
            self.assertEqual(self.transport.submit(command), Result(scope, "blocked", "billing_changed"))
            expired = replace(command, consent_expires_at=NOW)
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
            self.assertEqual(self.transport.lookup(scope, "--unsafe"), ambiguous)
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)