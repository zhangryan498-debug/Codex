"""Offline seam for Google Flow's structured gflow-cli operations."""

from dataclasses import dataclass, field, replace
from datetime import date
from hashlib import sha256
import json
import math
import re
from typing import Callable, Literal, Protocol


PROVIDER = "google-flow"
METHOD = "gflow-cli"
CONSENT_SECONDS = 120
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_CHOICES = {
    "image": ("nano2", "t2i", "gflow_generate_image", "image/jpeg"),
    "video": ("veo_lite", "t2v", "gflow_generate_video", "video/mp4"),
}
_RESULT_ORDER = {
    "unknown": 0, "submitted": 1, "running": 2, "pickup_pending": 3,
    "completed": 4, "failed": 4, "blocked": 4,
}


@dataclass(frozen=True)
class Scope:
    profile: str
    task_id: str
    operation_id: str
    project_id: str


@dataclass(frozen=True)
class Selection:
    profile: str
    modality: str
    model: str
    mode: str


@dataclass(frozen=True)
class Request:
    scope: Scope
    modality: str
    model: str
    mode: str
    prompt: str = field(repr=False)
    aspect: str
    count: int = 1
    duration: int | None = None

    @property
    def selection(self) -> Selection:
        return Selection(self.scope.profile, self.modality, self.model, self.mode)


@dataclass(frozen=True)
class ImageQuota:
    window_id: str
    remaining: int


@dataclass(frozen=True)
class VideoQuote:
    credits: int
    exact_enforcement: bool = False


@dataclass(frozen=True)
class Evidence:
    profile: str
    operations: frozenset[str]
    signed_in: bool | None
    busy: bool | None
    model_modes: frozenset[tuple[str, str]]
    retirement_known: bool
    retires_on: date | None


@dataclass(frozen=True)
class Readiness:
    reason: str
    retires_on: date | None = None

    @property
    def ready(self) -> bool:
        return self.reason == "ready"


@dataclass(frozen=True)
class Offer:
    fingerprint: str
    billing: ImageQuota | VideoQuote
    issued_at: float


@dataclass(frozen=True)
class Consent:
    """Trusted server-side approval. Never build this from client claims alone."""

    offer: Offer
    approved: bool
    approved_at: float


@dataclass(frozen=True)
class Command:
    operation: str
    request: Request
    billing: ImageQuota | VideoQuote
    max_credits: int | None
    consent_expires_at: float


@dataclass(frozen=True)
class MediaReceipt:
    media_id: str
    content_type: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Result:
    scope: Scope
    status: str
    reason: str | None = None
    provider_job_id: str | None = None
    media: MediaReceipt | None = None


@dataclass(frozen=True)
class Claim:
    scope: Scope
    modality: str
    fingerprint: str


class State(Protocol):
    def claim(self, intent: Claim) -> bool:
        """Atomically persist by operation ID before returning True once."""

    def read(self, operation_id: str) -> Claim | None:
        """Read a previously committed intent."""

    def compare_and_set_result(self, expected: Result | None, result: Result) -> bool:
        """Atomically write for the claimed scope only if its current result equals expected."""

    def result(self, operation_id: str) -> Result | None:
        """Read the current persisted result."""


class Transport(Protocol):
    def probe(self, selection: Selection) -> Evidence:
        """Read local capabilities and retirement without a task or generation."""

    def quote(self, request: Request) -> ImageQuota | VideoQuote | None:
        """Read the exact job's billing evidence without generation."""

    def submit(self, command: Command) -> Result:
        """Send once, preserving scope for lookup even if the caller times out.

        Guard the approved billing at the send boundary. For Video require
        exact quote equality and enforce max_credits. For Image require the
        approved quota snapshot. Refuse if either guard can't be enforced.
        Immediately before launch, compare the UTC epoch clock with
        consent_expires_at and return blocked/consent_stale at or after it.
        """

    def lookup(self, scope: Scope, provider_job_id: str | None) -> Result:
        """Reconcile by known job ID or trusted scope correlation. Read only."""


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _valid_scope(scope: Scope) -> bool:
    return isinstance(scope, Scope) and all(_valid_id(value) for value in (
        scope.profile, scope.task_id, scope.operation_id, scope.project_id,
    ))


def _choice(selection: Selection) -> tuple[str, str, str, str] | None:
    choice = _CHOICES.get(selection.modality) if isinstance(selection.modality, str) else None
    if choice and (selection.model, selection.mode) == choice[:2]:
        return choice
    return None


def _request_error(request: Request) -> str | None:
    if not _valid_scope(request.scope):
        return "invalid_scope"
    if _choice(request.selection) is None:
        return "unsupported_model_mode"
    if (not isinstance(request.prompt, str) or not request.prompt.strip()
            or len(request.prompt) > 4000 or "@" in request.prompt
            or "\x00" in request.prompt):
        return "invalid_prompt"
    aspects = ("9:16", "16:9")
    if request.modality == "image":
        aspects += ("1:1", "4:3", "3:4")
        valid_duration = request.duration is None
    else:
        valid_duration = type(request.duration) is int and request.duration == 8
    if (type(request.count) is not int or request.count != 1
            or request.aspect not in aspects or not valid_duration):
        return "invalid_options"
    return None


def _fingerprint(request: Request) -> str:
    scope = request.scope
    payload = (
        PROVIDER, METHOD, scope.profile, scope.task_id, scope.operation_id,
        scope.project_id, request.modality, request.model, request.mode,
        request.prompt, request.aspect, request.count, request.duration,
    )
    return sha256(json.dumps(payload, ensure_ascii=True).encode("ascii")).hexdigest()


def _positive_int(value: object) -> bool:
    return type(value) is int and value > 0


def _unknown(scope: Scope, provider_job_id: str | None = None) -> Result:
    return Result(scope, "unknown", "reconcile_required", provider_job_id)


def _checked_result(scope: Scope, modality: str, result: Result,
                    provider_job_id: str | None = None, *,
                    allow_blocked: bool = False) -> Result:
    if not isinstance(result, Result) or result.scope != scope:
        return _unknown(scope, provider_job_id)
    if result.status == "blocked" and not allow_blocked:
        return _unknown(scope, provider_job_id)
    if result.provider_job_id is not None:
        if (not _valid_id(result.provider_job_id)
                or provider_job_id not in (None, result.provider_job_id)):
            return _unknown(scope, provider_job_id)
        provider_job_id = result.provider_job_id
    if result.status == "completed":
        media = result.media
        if (isinstance(media, MediaReceipt) and _valid_id(media.media_id)
                and media.content_type == _CHOICES[modality][3]
                and _positive_int(media.size) and isinstance(media.sha256, str)
                and re.fullmatch(r"[a-f0-9]{64}", media.sha256)):
            return Result(scope, "completed", provider_job_id=provider_job_id, media=media)
        return Result(scope, "pickup_pending", "invalid_media_receipt", provider_job_id)
    if result.status in ("submitted", "running", "pickup_pending", "failed"):
        return Result(scope, result.status, provider_job_id=provider_job_id)
    if (result.status == "blocked" and provider_job_id is None
            and result.reason in ("billing_changed", "consent_stale")):
        return Result(scope, "blocked", result.reason)
    return _unknown(scope, provider_job_id)


@dataclass(frozen=True)
class KnownVideoBinding:
    """Trusted fixture receipt. The claim's scope includes the owning profile and project."""

    claim: Claim
    job_id: str
    media_id: str
    workflow_id: str


@dataclass(frozen=True)
class OfflineVideoRecovery:
    """Host-injected fixture reads. Neither callback can be supplied by a task."""

    # Return the unique pre-existing binding, or None if missing or ambiguous.
    read_binding: Callable[[str], KnownVideoBinding | None]
    check_status: Callable[[str, str], object]
    surface: Literal["cli", "mcp"]

    def lookup(self, claim: Claim, saved: Result | None) -> Result:
        scope = claim.scope
        job_id = saved.provider_job_id if saved and saved.scope == scope else None
        unknown = _unknown(scope, job_id)
        if (claim.modality != "video" or not _valid_id(job_id)
                or self.surface not in ("cli", "mcp")):
            return unknown
        try:
            binding = self.read_binding(scope.operation_id)
            if (not isinstance(binding, KnownVideoBinding)
                    or binding.claim != claim or binding.job_id != job_id
                    or not isinstance(binding.media_id, str) or not binding.media_id.strip()
                    or not isinstance(binding.workflow_id, str) or not binding.workflow_id.strip()):
                return unknown
            answer = self.check_status(binding.media_id, scope.profile)
        except (OSError, ValueError, RuntimeError):
            return unknown
        if not isinstance(answer, dict):
            return unknown
        if (self.surface == "mcp" or "status" in answer) and answer.get("status") != "ok":
            return unknown
        if (answer.get("media_id"), answer.get("profile"), answer.get("project_id"),
                answer.get("workflow_id")) != (
                binding.media_id, scope.profile, scope.project_id, binding.workflow_id):
            return unknown
        state, raw = answer.get("state"), answer.get("flow_status")
        if not isinstance(state, str) or type(raw) is not int:
            return unknown
        status = {
            ("generated", 3): "pickup_pending",
            ("still_running", 2): "running",
            ("still_running", 6): "running",
            ("failed", 4): "failed",
        }.get((state, raw))
        return Result(scope, status, provider_job_id=job_id) if status else unknown


class GoogleFlowAdapter:
    def __init__(self, transport: Transport, state: State,
                 clock: Callable[[], float], *, offline_video: OfflineVideoRecovery | None = None):
        self.transport = transport
        self.state = state
        self.clock = clock
        self._offline_video = offline_video

    def readiness(self, selection: Selection) -> Readiness:
        if not _valid_id(selection.profile):
            return Readiness("profile_unavailable")
        choice = _choice(selection)
        if choice is None:
            return Readiness("unsupported_model_mode")
        try:
            evidence = self.transport.probe(selection)
        except OSError:
            return Readiness("probe_unavailable")
        if not isinstance(evidence, Evidence):
            return Readiness("probe_unavailable")
        required = {choice[2], "tasks/get"}
        if selection.modality == "video":
            required.add("gflow_download_media")
        if (not isinstance(evidence.operations, frozenset)
                or not required <= evidence.operations):
            return Readiness("operations_unavailable")
        if evidence.profile != selection.profile:
            return Readiness("profile_unavailable")
        if evidence.signed_in is not True:
            return Readiness("login_required")
        if evidence.busy is not False:
            return Readiness("profile_busy_or_unknown")
        if (not isinstance(evidence.model_modes, frozenset)
                or (selection.model, selection.mode) not in evidence.model_modes):
            return Readiness("model_mode_unavailable")
        retirement = evidence.retires_on
        if (evidence.retirement_known is not True
                or (retirement is not None and type(retirement) is not date)):
            return Readiness("retirement_unknown")
        if retirement is not None:
            return Readiness("model_retired", retirement)
        return Readiness("ready")

    def offer(self, request: Request) -> tuple[Readiness, Offer | None]:
        error = _request_error(request)
        if error:
            return Readiness(error), None
        readiness = self.readiness(request.selection)
        if not readiness.ready:
            return readiness, None
        try:
            billing = self.transport.quote(request)
        except OSError:
            billing = None
        if request.modality == "image":
            if (not isinstance(billing, ImageQuota) or not _valid_id(billing.window_id)
                    or not _positive_int(billing.remaining)):
                return Readiness("image_quota_unavailable"), None
        elif (not isinstance(billing, VideoQuote) or not _positive_int(billing.credits)
              or billing.exact_enforcement is not True):
            return Readiness("video_quote_unavailable"), None
        return readiness, Offer(_fingerprint(request), billing, self.clock())

    def submit(self, request: Request, consent: Consent | None) -> Result:
        scope = request.scope
        error = _request_error(request)
        if error:
            return Result(scope, "blocked", error)
        fingerprint = _fingerprint(request)
        if (not isinstance(consent, Consent) or consent.approved is not True
                or not isinstance(consent.offer, Offer)
                or consent.offer.fingerprint != fingerprint):
            return Result(scope, "blocked", "consent_required")
        readiness, current_offer = self.offer(request)
        if current_offer is None:
            return Result(scope, "blocked", readiness.reason)
        if current_offer.billing != consent.offer.billing:
            return Result(scope, "blocked", "billing_changed")
        issued, approved, now = consent.offer.issued_at, consent.approved_at, self.clock()
        if (not all(type(value) in (int, float) and math.isfinite(value)
                    for value in (issued, approved, now))
                or not issued <= approved <= now < issued + CONSENT_SECONDS):
            return Result(scope, "blocked", "consent_stale")
        if not self.state.claim(Claim(scope, request.modality, fingerprint)):
            return Result(scope, "blocked", "operation_already_claimed")
        expires_at = issued + CONSENT_SECONDS
        if not approved <= self.clock() < expires_at:
            return self._persist(Result(scope, "blocked", "consent_stale"))
        billing = current_offer.billing
        cap = billing.credits if isinstance(billing, VideoQuote) else None
        command = Command(_CHOICES[request.modality][2], request, billing, cap, expires_at)
        try:
            result = _checked_result(scope, request.modality, self.transport.submit(command),
                                     allow_blocked=True)
        except OSError:
            result = _unknown(scope)
        return self._persist(result)

    def _persist(self, result: Result) -> Result:
        while True:
            saved = self.state.result(result.scope.operation_id)
            updated = result
            if saved is not None:
                if saved.status in ("completed", "failed", "blocked"):
                    return saved
                if result.status == "blocked" and (saved.status != "unknown"
                                                   or saved.provider_job_id is not None):
                    return saved
                if saved.provider_job_id and result.provider_job_id != saved.provider_job_id:
                    return saved
                if _RESULT_ORDER[result.status] <= _RESULT_ORDER[saved.status]:
                    if saved.provider_job_id == result.provider_job_id:
                        return saved
                    updated = replace(saved, provider_job_id=result.provider_job_id)
            if self.state.compare_and_set_result(saved, updated):
                return updated

    def recover(self, scope: Scope) -> Result:
        if not _valid_scope(scope):
            return Result(scope, "blocked", "invalid_scope")
        claim = self.state.read(scope.operation_id)
        if claim is None or claim.scope != scope:
            return Result(scope, "blocked", "operation_not_found")
        saved = self.state.result(scope.operation_id)
        if self._offline_video is not None and saved and saved.scope != scope:
            return _unknown(scope)
        if saved and saved.status in ("completed", "failed", "blocked"):
            return saved
        job_id = saved.provider_job_id if saved else None
        try:
            if self._offline_video is None:
                observation = self.transport.lookup(scope, job_id)
            else:
                observation = self._offline_video.lookup(claim, saved)
            result = _checked_result(scope, claim.modality, observation, job_id)
        except OSError:
            result = _unknown(scope, job_id)
        return self._persist(result)
