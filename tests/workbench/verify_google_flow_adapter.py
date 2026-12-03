"""Run offline with python -B tests/workbench/verify_google_flow_adapter.py."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import sys
from threading import Barrier, Event, Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))
from provider_google_flow import (
    CONSENT_SECONDS, Claim, Consent, Evidence, GoogleFlowAdapter, ImageQuota,
    MediaReceipt, Request, Result, Scope, VideoQuote,
)


NOW = datetime(2026, 12, 4, tzinfo=timezone.utc).timestamp()


class MemoryState:
    def __init__(self):
        self.lock = Lock()
        self.claims = {}
        self.results = {}
        self.after_claim = None
        self.before_compare_and_set = None

    def claim(self, intent: Claim):
        key = intent.scope.operation_id
        with self.lock:
            if key in self.claims:
                return False
            self.claims[key] = intent
            if self.after_claim:
                self.after_claim()
            return True

    def read(self, operation_id):
        with self.lock:
            return self.claims.get(operation_id)

    def compare_and_set_result(self, expected, result):
        key = result.scope.operation_id
        if self.before_compare_and_set:
            self.before_compare_and_set(result)
        with self.lock:
            assert self.claims[key].scope == result.scope
            if self.results.get(key) != expected:
                return False
            self.results[key] = result
            return True

    def result(self, operation_id):
        with self.lock:
            return self.results.get(operation_id)


class Stub:
    def __init__(self, request, state, clock=lambda: NOW):
        self.request = request
        self.state = state
        self.clock = clock
        self.image = request.modality == "image"
        self.operation = "gflow_generate_image" if self.image else "gflow_generate_video"
        self.billing = ImageQuota("quota-window", 4) if self.image else VideoQuote(5, True)
        operations = {self.operation, "tasks/get"}
        if not self.image:
            operations.add("gflow_download_media")
        self.evidence = Evidence(
            request.scope.profile, frozenset(operations),
            True, False, frozenset({(request.model, request.mode)}), True, None,
        )
        payload = b"synthetic-jpeg" if self.image else b"synthetic-mp4"
        mime = "image/jpeg" if self.image else "video/mp4"
        self.receipt = MediaReceipt("fixture-media", mime, len(payload), sha256(payload).hexdigest())
        self.completion = Result(request.scope, "completed", provider_job_id="fixture-job",
                                 media=self.receipt)
        self.commands = []
        self.submit_calls = 0
        self.quote_calls = 0
        self.lookups = []
        self.barrier = None
        self.timeout = False
        self.submit_result = self.completion
        self.before_launch = None

    def probe(self, selection):
        assert selection == self.request.selection
        if self.barrier:
            self.barrier.wait(timeout=5)
        return self.evidence

    def quote(self, request):
        assert request == self.request
        self.quote_calls += 1
        return self.billing

    def submit(self, command):
        self.submit_calls += 1
        assert self.state.read(command.request.scope.operation_id).scope == command.request.scope
        assert command.operation == self.operation
        assert command.request == self.request and command.request.count == 1
        assert command.max_credits == (None if self.image else 5)
        assert command.consent_expires_at == NOW + CONSENT_SECONDS
        if self.before_launch:
            self.before_launch()
        if self.clock() >= command.consent_expires_at:
            return Result(command.request.scope, "blocked", "consent_stale")
        if command.billing != self.billing:
            return Result(command.request.scope, "blocked", "billing_changed")
        self.commands.append(command)
        if self.timeout:
            raise TimeoutError("synthetic timeout after send")
        return self.submit_result

    def lookup(self, scope, job_id):
        assert scope == self.request.scope
        self.lookups.append((scope, job_id))
        return self.completion


def verify(modality):
    image = modality == "image"
    scope = Scope("fixture-profile", "fixture-task", f"fixture-{modality}", "fixture-project")
    request = Request(scope, modality, "nano2" if image else "veo_lite",
                      "t2i" if image else "t2v", "Synthetic studio shot", "9:16",
                      duration=None if image else 8)
    state = MemoryState()
    stub = Stub(request, state)
    adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
    evidence = stub.evidence
    billing = stub.billing
    stub.billing = None
    assert adapter.readiness(request.selection).ready
    assert stub.quote_calls == stub.submit_calls == 0
    stub.billing = billing
    ready, offer = adapter.offer(request)
    assert ready.ready and offer.billing == billing
    consent = Consent(offer, True, NOW)
    assert not stub.commands

    invalid_requests = (
        replace(request, model=request.model + "-alias"),
        replace(request, mode="i2i" if image else "i2v"),
        replace(request, count=True), replace(request, count=2),
        replace(request, aspect="2:1"), replace(request, duration=6),
        replace(request, prompt="@asset synthetic"),
    )
    for invalid in invalid_requests:
        assert adapter.offer(invalid)[1] is None
        assert adapter.submit(invalid, consent).status == "blocked"

    unsupported = (
        ({"operations": frozenset({"tasks/get", "gflow_download_media"})}, "operations_unavailable"),
        ({"profile": "other-profile"}, "profile_unavailable"),
        ({"signed_in": None}, "login_required"),
        ({"signed_in": False}, "login_required"),
        ({"busy": True}, "profile_busy_or_unknown"),
        ({"busy": None}, "profile_busy_or_unknown"),
        ({"model_modes": frozenset()}, "model_mode_unavailable"),
        ({"retirement_known": False}, "retirement_unknown"),
        ({"retires_on": "not-a-date"}, "retirement_unknown"),
        ({"retires_on": date(2026, 12, 4)}, "model_retired"),
        ({"retires_on": date(2026, 12, 5)}, "model_retired"),
    )
    if not image:
        unsupported += (({"operations": frozenset({stub.operation, "tasks/get"})},
                         "operations_unavailable"),)
    for changes, reason in unsupported:
        stub.evidence = replace(evidence, **changes)
        before = stub.quote_calls
        decision = adapter.readiness(request.selection)
        assert decision.reason == reason
        if reason == "model_retired":
            assert decision.retires_on == changes["retires_on"]
        assert adapter.offer(request)[0].reason == reason
        assert adapter.submit(request, consent).reason == reason
        assert stub.quote_calls == before and stub.submit_calls == 0
    stub.evidence = evidence
    unavailable = ImageQuota("quota-window", 0) if image else VideoQuote(5)
    expected = "image_quota_unavailable" if image else "video_quote_unavailable"
    for quote in (None, unavailable):
        stub.billing = quote
        assert adapter.readiness(request.selection).ready
        assert adapter.offer(request)[0].reason == expected
        assert adapter.submit(request, consent).reason == expected
    stub.billing = billing

    for invalid in (None, replace(consent, approved=False),
                    replace(consent, approved_at=NOW + 1)):
        assert adapter.submit(request, invalid).status == "blocked"
    stale = GoogleFlowAdapter(stub, state, lambda: NOW + CONSENT_SECONDS)
    assert stale.submit(request, consent).reason == "consent_stale"
    for field in ("profile", "task_id", "operation_id", "project_id"):
        changed = replace(request, scope=replace(scope, **{field: "other"}))
        assert adapter.submit(changed, consent).reason == "consent_required"
    for changed in (replace(request, aspect="16:9"), replace(request, prompt="Other prompt")):
        assert adapter.submit(changed, consent).reason == "consent_required"
    changed_billing = (ImageQuota("new-window", 4), ImageQuota("quota-window", 3)) if image else (
        VideoQuote(6, True), VideoQuote(4, True),
    )
    for quote in changed_billing:
        stub.billing = quote
        assert adapter.submit(request, consent).reason == "billing_changed"
    assert stub.submit_calls == 0 and not state.claims

    stub.billing = billing
    stub.barrier = Barrier(2)
    stub.timeout = True
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: adapter.submit(request, consent), range(2)))
    assert sorted(result.status for result in results) == ["blocked", "unknown"]
    assert any(result.reason == "operation_already_claimed" for result in results)
    assert len(stub.commands) == 1 and state.result(scope.operation_id).status == "unknown"
    stub.barrier = None
    reopened = GoogleFlowAdapter(stub, state, lambda: NOW)
    assert reopened.submit(request, consent).reason == "operation_already_claimed"
    for field in ("profile", "task_id", "operation_id", "project_id"):
        assert reopened.recover(replace(scope, **{field: "other"})).reason == "operation_not_found"
    assert not stub.lookups
    completed = stub.completion
    stub.completion = Result(scope, "running", provider_job_id="fixture-job")
    assert reopened.recover(scope) == stub.completion
    assert state.result(scope.operation_id) == stub.completion
    running = stub.completion
    stub.completion = Result(scope, "unknown")
    assert reopened.recover(scope) == running
    stub.completion = replace(completed, provider_job_id="other-job")
    assert reopened.recover(scope) == running
    assert state.result(scope.operation_id) == running
    stub.completion = completed
    assert reopened.recover(scope) == completed
    after_recovery = GoogleFlowAdapter(stub, state, lambda: NOW)
    stub.completion = replace(completed, provider_job_id="other-job",
                              media=replace(stub.receipt, media_id="other-media"))
    assert after_recovery.recover(scope) == completed
    assert stub.lookups == [(scope, None)] + [(scope, "fixture-job")] * 3
    assert len(stub.commands) == 1

    state = MemoryState()
    stub = Stub(request, state)
    adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
    stub.submit_result = replace(stub.completion, media=replace(stub.receipt, content_type="text/html"))
    assert adapter.submit(request, consent).status == "pickup_pending"
    assert adapter.recover(scope) == stub.completion
    assert stub.lookups == [(scope, "fixture-job")]
    assert len(stub.commands) == 1
    state = MemoryState()
    stub = Stub(request, state)
    adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
    assert adapter.submit(request, consent) == stub.completion
    assert adapter.submit(request, consent).reason == "operation_already_claimed"
    stub.completion = replace(stub.completion, media=None)
    assert adapter.recover(scope).media == stub.receipt and not stub.lookups
    assert len(stub.commands) == 1
    verify_expiry(request, consent)
    verify_recovery_race(request, consent)
    verify_post_claim_billing(request, consent)
    verify_blocked_results(request, consent)
    print(f"{modality}: expiry and post-claim billing drift launched 0; "
          "duplicates launched once; blocked replies preserved recovery")


def verify_expiry(request, consent):
    for delay_at_claim in (True, False):
        now = [NOW]

        def clock():
            return now[0]

        def expire():
            now[0] = NOW + CONSENT_SECONDS

        state = MemoryState()
        stub = Stub(request, state, clock)
        if delay_at_claim:
            state.after_claim = expire
        else:
            stub.before_launch = expire
        adapter = GoogleFlowAdapter(stub, state, clock)
        result = adapter.submit(request, consent)
        assert (result.status, result.reason) == ("blocked", "consent_stale")
        assert stub.submit_calls == (0 if delay_at_claim else 1)
        assert not stub.commands
        assert adapter.recover(request.scope) == result and not stub.lookups


def verify_recovery_race(request, consent):
    state = MemoryState()
    stub = Stub(request, state)
    stub.timeout = True
    adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
    assert adapter.submit(request, consent).status == "unknown"
    lookup_started, release_lookup = Event(), Event()
    lookup = stub.lookup

    def delayed_lookup(scope, job_id):
        assert job_id is None
        lookup_started.set()
        assert release_lookup.wait(timeout=5)
        return replace(stub.completion, provider_job_id="other-job",
                       media=replace(stub.receipt, media_id="other-media"))

    stub.lookup = delayed_lookup
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(adapter.recover, request.scope)
        try:
            assert lookup_started.wait(timeout=5)
            stub.lookup = lookup
            assert adapter.recover(request.scope) == stub.completion
        finally:
            release_lookup.set()
        assert delayed.result(timeout=5) == stub.completion
    assert state.result(request.scope.operation_id) == stub.completion
    assert stub.submit_calls == 1


def verify_post_claim_billing(request, consent):
    scope = request.scope
    for checkpoint in (
        None,
        Result(scope, "unknown", "reconcile_required"),
        Result(scope, "submitted"),
        Result(scope, "unknown", "reconcile_required", "fixture-job"),
    ):
        state = MemoryState()
        stub = Stub(request, state)
        adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
        completed = stub.completion

        def drift():
            assert state.read(scope.operation_id).scope == scope
            stub.billing = (ImageQuota("quota-window", 3) if stub.image else VideoQuote(6, True))

        def save_checkpoint(candidate):
            assert (candidate.status, candidate.reason) == ("blocked", "billing_changed")
            state.before_compare_and_set = None
            stub.completion = checkpoint
            assert adapter.recover(scope) == checkpoint

        stub.before_launch = drift
        if checkpoint is not None:
            state.before_compare_and_set = save_checkpoint
        result = adapter.submit(request, consent)
        assert state.result(scope.operation_id) == result
        reopened = GoogleFlowAdapter(stub, state, lambda: NOW)
        stub.completion = completed
        if checkpoint is None or (checkpoint.status == "unknown" and checkpoint.provider_job_id is None):
            assert (result.status, result.reason) == ("blocked", "billing_changed")
            lookups = list(stub.lookups)
            assert reopened.recover(scope) == result and stub.lookups == lookups
        else:
            assert result == checkpoint
            assert reopened.recover(scope) == completed
            assert stub.lookups[-1] == (scope, checkpoint.provider_job_id)
        assert stub.submit_calls == 1 and not stub.commands


def verify_blocked_results(request, consent):
    scope = request.scope
    for reason in ("billing_changed", "consent_stale"):
        for status, job_id in (
            ("blocked", "fixture-job"), ("submitted", None),
            ("unknown", None), ("running", "fixture-job"),
            ("pickup_pending", "fixture-job"),
        ):
            state = MemoryState()
            stub = Stub(request, state)
            adapter = GoogleFlowAdapter(stub, state, lambda: NOW)
            completed = stub.completion
            stub.submit_result = Result(scope, status, reason, job_id)
            stub.timeout = status == "unknown"
            submitted = adapter.submit(request, consent)
            expected = (Result(scope, "unknown", "reconcile_required", job_id)
                        if status in ("blocked", "unknown")
                        else Result(scope, status, provider_job_id=job_id))
            assert submitted == expected
            stub.completion = Result(scope, "blocked", reason, job_id or "unrelated-job")
            assert adapter.recover(scope) == expected
            assert state.result(scope.operation_id) == expected
            stub.completion = completed
            assert adapter.recover(scope) == completed
            assert state.result(scope.operation_id) == completed
            assert stub.lookups == [(scope, job_id), (scope, job_id)]
            assert stub.submit_calls == len(stub.commands) == 1


if __name__ == "__main__":
    verify("image")
    verify("video")
