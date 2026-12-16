"""Offline Beijing Token Plan contract for a single wan3.0-video text prompt."""

from bisect import bisect_right
from http.client import HTTPException
import json
import re
from struct import unpack_from
from unicodedata import normalize
from urllib.parse import urlsplit

from provider_inference_wire import (
    DOWNLOAD_HOSTS, MAX_ASSET, MAX_DOCUMENT, TASK_PATH, TOKEN_PLAN_MEDIA_UNSUPPORTED,
    TOKEN_PLAN_ORIGIN, VIDEO_PATH, InferenceWireError,
)
from provider_task_state import OperationSpec, OperationStateError, sha256


MODEL = "wan3.0-video"
EDITIONS = ("personal", "team")
MODE = "text-to-video"
RESOLUTIONS = ("480P", "720P", "1080P")
RATIOS = ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16")
STATES = {"PENDING", "RUNNING", "SUCCEEDED", "FAILED", "CANCELED", "UNKNOWN"}
TERMINAL_ERRORS = {"FAILED", "CANCELED", "UNKNOWN"}
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I | re.ASCII)
PERMISSION_CODES = {"InvalidApiKey", "AccessDenied", "Model.AccessDenied", "PermissionDenied"}
SAFE_CODES = PERMISSION_CODES | {
    "InvalidParameter", "DataInspectionFailed", "ModelNotFound", "TaskNotFound",
    "Throttling", "Throttling.RateQuota", "InternalError", "ServiceUnavailable", "Arrearage",
}
SAFE_MESSAGES = {
    "No API-key provided.", "Invalid API-key provided.", "An internal error has occurred.",
    "The task does not exist.",
}


class TokenPlanVideoError(InferenceWireError):
    """Fixed local code and bounded, sanitized diagnostics for one exchange."""

    def __init__(self, code, *, http_status=None, upstream_code=None, upstream_message=None,
                 request_id=None, task_status=None):
        super().__init__(code)
        self.http_status = http_status
        self.upstream_code = upstream_code
        self.upstream_message = upstream_message
        self.request_id = request_id
        self.task_status = task_status


def _compact(value):
    return "".join(char for char in normalize("NFKC", value).casefold() if char.isalnum())


def _safe(value, kind, prompt):
    if not isinstance(value, str) or not kind(value):
        return None
    normalized_prompt = normalize("NFKC", prompt).strip().casefold()
    normalized_value = normalize("NFKC", value).casefold()
    compact = _compact(prompt)
    if (prompt.strip().casefold() in value.casefold()
            or bool(normalized_prompt and normalized_prompt in normalized_value)
            or bool(compact and compact in _compact(value))):
        return None
    return value


def _document(data):
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _diagnostics(document, output, http_status, prompt):
    # The first error envelope owns both code and message, even when its text is filtered.
    envelopes = []
    failures = []
    malformed = False
    for parent in (output, document):
        nested = parent.get("error")
        if isinstance(nested, dict):
            envelopes.append(nested)
            failures.append(nested)
            code = nested.get("code")
            message = nested.get("message")
            if code is not None and not isinstance(code, str):
                malformed = True
            elif code in (None, "") and not (isinstance(message, str) and message):
                malformed = True
        code = parent.get("code")
        parent_malformed = ((nested is not None and not isinstance(nested, (dict, str)))
                            or (code is not None and not isinstance(code, str)))
        malformed = malformed or parent_malformed
        if parent_malformed or (isinstance(code, str) and code) or (isinstance(nested, str) and nested):
            failures.append(parent)
        envelopes.append(parent)

    error = next(iter(failures), None)
    request_id = next((ident for entry in (document, *envelopes)
                       if (ident := _safe(entry.get("request_id"), UUID.fullmatch, prompt))), None)
    diagnostic = {"http_status": http_status, "request_id": request_id}
    provider_code = None
    if error is not None:
        raw_code = error.get("code")
        if isinstance(raw_code, str) and raw_code in SAFE_CODES:
            provider_code = raw_code
        diagnostic["upstream_code"] = _safe(provider_code, SAFE_CODES.__contains__, prompt)
        if "message" in error:
            diagnostic["upstream_message"] = (
                _safe(error["message"], SAFE_MESSAGES.__contains__, prompt)
                or "Provider error details withheld."
            )
    return malformed, error is not None, provider_code in PERMISSION_CODES, diagnostic


def _exchange(transport, method, url, *, body=None, asset=False, request_id=None):
    headers = {"Accept": "video/mp4" if asset else "application/json"}
    if method == "POST":
        headers.update({"Content-Type": "application/json", "X-DashScope-Async": "enable"})
    limit = MAX_ASSET if asset else MAX_DOCUMENT
    try:
        response = transport(method, url, headers=headers, body=body, max_bytes=limit,
                             follow_redirects=False)
    except TimeoutError:
        failure = "asset_unavailable" if asset else "provider_timeout"
    except (OSError, ValueError, HTTPException):
        failure = "asset_unavailable" if asset else "provider_unavailable"
    else:
        failure = "asset_unavailable" if asset else "invalid_provider_response"
        if (isinstance(response, tuple) and len(response) == 3 and type(response[0]) is int
                and 100 <= response[0] <= 599):
            status, data, _ = response
            if isinstance(data, bytes) and len(data) <= limit:
                return response
            raise TokenPlanVideoError(failure, http_status=status, request_id=request_id)
    raise TokenPlanVideoError(failure, request_id=request_id)


def _allowed_asset(url):
    if (not isinstance(url, str) or len(url) > 8192 or not url.isascii()
            or re.search(r"[\x00-\x20\x7f#\\]", url)):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc in DOWNLOAD_HOSTS and parts.path.startswith("/")


def _boxes(data):
    offset = 0
    while offset < len(data):
        if len(data) - offset < 8:
            raise ValueError("truncated MP4 box")
        size, kind = unpack_from(">I4s", data, offset)
        header = 8
        if size == 1:
            header = 16
            if len(data) - offset < header:
                raise ValueError("truncated MP4 box")
            size = unpack_from(">Q", data, offset + 8)[0]
        if size < header or offset + size > len(data):
            raise ValueError("invalid MP4 box length")
        yield kind, offset + header, data[offset + header:offset + size]
        offset += size


def _box_map(data):
    return {kind: contents for kind, _, contents in _boxes(data)}


def _sample_table(samples, media_ranges):
    sizes = samples.get(b"stsz", b"")
    mapping = samples.get(b"stsc", b"")
    offset_kind, width, offset_format = (
        (b"co64", 8, ">Q") if b"co64" in samples else (b"stco", 4, ">I")
    )
    offsets = samples.get(offset_kind, b"")
    descriptions = samples.get(b"stsd", b"")
    tables = (sizes, mapping, offsets, descriptions)
    if (min(map(len, tables)) < 8 or len(sizes) < 12
            or any(table[:4] != b"\0\0\0\0" for table in tables)
            or (b"co64" in samples and b"stco" in samples)):
        return False
    fixed_size, count = unpack_from(">II", sizes, 4)
    runs = unpack_from(">I", mapping, 4)[0]
    chunks = unpack_from(">I", offsets, 4)[0]
    # Bound work even for small inputs that declare billions of fixed-size samples.
    if (not 0 < runs <= chunks <= count <= 100_000
            or len(sizes) != 12 + (0 if fixed_size else count * 4)
            or len(mapping) != 8 + runs * 12 or len(offsets) != 8 + chunks * width):
        return False

    description_count = unpack_from(">I", descriptions, 4)[0]
    if not 0 < description_count <= 16:
        return False
    entries = [contents for _, _, contents in _boxes(descriptions[8:])]
    if len(entries) != description_count or any(len(entry) < 78 for entry in entries):
        return False

    starts = [start for start, _ in media_ranges]
    first, per_chunk, description = unpack_from(">III", mapping, 8)
    if first != 1:
        return False
    sample = 0
    previous_end = 0
    for run in range(runs):
        next_run = (unpack_from(">III", mapping, 8 + (run + 1) * 12)
                    if run + 1 < runs else (chunks + 1, 0, 0))
        stop = next_run[0]
        if (not first < stop <= chunks + 1 or not per_chunk or not 1 <= description <= description_count
                or sample + (stop - first) * per_chunk > count):
            return False
        for chunk in range(first, stop):
            offset = unpack_from(offset_format, offsets, 8 + (chunk - 1) * width)[0]
            if fixed_size:
                length = fixed_size * per_chunk
            else:
                length = 0
                for index in range(sample, sample + per_chunk):
                    size = unpack_from(">I", sizes, 12 + index * 4)[0]
                    if not size:
                        return False
                    length += size
            end = offset + length
            area = bisect_right(starts, offset) - 1
            if offset < previous_end or area < 0 or end > media_ranges[area][1]:
                return False
            sample += per_chunk
            previous_end = end
        first, per_chunk, description = next_run
    return sample == count


def _video_track(movie, media_ranges):
    found = False
    for kind, _, track in _boxes(movie):
        if kind != b"trak":
            continue
        for track_kind, _, media in _boxes(track):
            if track_kind != b"mdia":
                continue
            entries = _box_map(media)
            handler = entries.get(b"hdlr", b"")
            if handler[8:12] != b"vide":
                continue
            tables = _box_map(entries.get(b"minf", b""))
            samples = _box_map(tables.get(b"stbl", b""))
            if not _sample_table(samples, media_ranges):
                return False
            found = True
    return found


def _valid_mp4(data):
    # The fixture bounds are complete, nonfragmented MP4 containers with a video sample table.
    # This validates container structure, not codec-level decodability of arbitrary payloads.
    try:
        boxes = iter(_boxes(memoryview(data)))
        kind, _, brand = next(boxes, (None, 0, b""))
        if kind != b"ftyp" or not 8 <= len(brand) <= 4096 or len(brand) % 4:
            return False
        brands = {bytes(brand[i:i + 4]) for i in range(0, len(brand), 4) if i != 4}
        if not brands & {b"isom", b"iso2", b"mp41", b"mp42", b"avc1"}:
            return False
        movie = None
        media_ranges = []
        for kind, start, contents in boxes:
            if kind == b"moov":
                if movie is not None:
                    return False
                movie = contents
            elif kind == b"mdat" and contents:
                media_ranges.append((start, start + len(contents)))
            elif kind in (b"ftyp", b"moof"):
                return False
        return movie is not None and bool(media_ranges) and _video_track(movie, media_ranges)
    except ValueError:
        return False


class VideoFixture:
    """One bound operation. The injected transport returns (status, bytes, MIME type).

    Transport must enforce the supplied read limit and return redirects without following
    them. The fixture sends no credentials. Resume with the same task input and store.
    """

    def __init__(self, *, caller, edition, model_id, mode, payload, store, transport,
                 task_id, task_version, task_revision, provider_account):
        if caller != "fixture":
            raise TokenPlanVideoError(TOKEN_PLAN_MEDIA_UNSUPPORTED)
        if edition not in EDITIONS or model_id != MODEL or mode != MODE:
            raise TokenPlanVideoError("unsupported_route")
        if not callable(transport):
            raise TokenPlanVideoError("invalid_fixture")
        if not isinstance(payload, dict) or set(payload) - {"prompt", "resolution", "ratio", "duration"}:
            raise TokenPlanVideoError("invalid_payload")
        prompt = payload.get("prompt")
        parameters = {"resolution": payload.get("resolution", "1080P"),
                      "ratio": payload.get("ratio", "adaptive"), "duration": payload.get("duration", 5)}
        duration = parameters["duration"]
        if (not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 20_000
                or parameters["resolution"] not in RESOLUTIONS or parameters["ratio"] not in RATIOS
                or type(duration) is not int or (duration != -1 and not 2 <= duration <= 30)):
            raise TokenPlanVideoError("invalid_payload")
        try:
            prompt_data = prompt.encode("utf-8")
        except UnicodeError:
            prompt_data = None
        if prompt_data is None:
            raise TokenPlanVideoError("invalid_payload")
        options = json.dumps({"edition": edition, **parameters}, sort_keys=True).encode()
        self.spec = OperationSpec(task_id, task_version, task_revision, "video", provider_account,
                                  MODEL, sha256(prompt_data), sha256(options))
        self._prompt = prompt
        self._body = json.dumps({"model": MODEL, "input": {"prompt": prompt}, "parameters": parameters},
                                ensure_ascii=False).encode("utf-8")
        self._store = store
        self._transport = transport

    def _status(self, method, *, job_id=None):
        url = TOKEN_PLAN_ORIGIN + (VIDEO_PATH if job_id is None else TASK_PATH + job_id)
        http, data, _ = _exchange(self._transport, method, url,
                                  body=self._body if method == "POST" else None)
        document = _document(data)
        output = document.get("output")
        output = output if isinstance(output, dict) else {}
        malformed, failed, permission_denied, diagnostics = _diagnostics(document, output, http, self._prompt)
        state = output.get("task_status")
        state = state if isinstance(state, str) and state in STATES else None
        returned_id = output.get("task_id")
        has_id = "task_id" in output
        if job_id is not None and has_id and returned_id != job_id:
            raise TokenPlanVideoError("task_mismatch", http_status=http, request_id=diagnostics["request_id"])
        if malformed:
            raise TokenPlanVideoError("invalid_provider_response", **diagnostics)
        owned = job_id is not None and returned_id == job_id
        if http != 200 or failed or state in TERMINAL_ERRORS:
            if state in TERMINAL_ERRORS and http == 200 and owned:
                code = "task_" + state.lower()
            elif http in (401, 403) or permission_denied:
                code = "provider_permission_denied"
            else:
                code = "provider_rate_limited" if http == 429 else "provider_request_failed"
            raise TokenPlanVideoError(code, task_status=state if owned else None, **diagnostics)
        if (not isinstance(returned_id, str) or not UUID.fullmatch(returned_id) or state is None
                or (job_id is not None and not owned)
                or (job_id is None and state not in ("PENDING", "RUNNING"))):
            raise TokenPlanVideoError("invalid_provider_response", **diagnostics)
        return output, state, diagnostics["request_id"]

    def submit(self):
        """Reserve once, then persist the returned job ID before any poll."""
        record, reserved = self._store.start(self.spec)
        if not reserved:
            return record
        try:
            output, _, _ = self._status("POST")
            return self._store.submitted(self.spec, output["task_id"])
        except TokenPlanVideoError as error:
            if error.http_status in (400, 401, 403, 404, 422, 429) and error.code != "invalid_provider_response":
                self._store.failed(self.spec, error.code)
            else:
                self._store.unknown(self.spec, "submission_uncertain")
            raise
        except OperationStateError:
            self._store.unknown(self.spec, "submission_uncertain")
            raise

    def poll(self):
        """Observe the stored job once and pick up verified bytes on success."""
        record = self._store.get(self.spec)
        if record is None or record["job_id"] is None:
            raise TokenPlanVideoError("operation_job_unavailable")
        if record["state"] in ("done", "failed"):
            return {"receipt": record}
        job_id = record["job_id"]
        try:
            output, state, request_id = self._status("GET", job_id=job_id)
        except TokenPlanVideoError as error:
            if error.http_status == 200 and error.task_status in TERMINAL_ERRORS:
                self._store.failed(self.spec, error.code, job_id=job_id)
            raise
        if state in ("PENDING", "RUNNING"):
            record = self._store.pending(self.spec, job_id)
        else:
            url = output.get("video_url")
            if not _allowed_asset(url):
                raise TokenPlanVideoError("asset_unavailable", request_id=request_id)
            status, data, mime_type = _exchange(self._transport, "GET", url, asset=True, request_id=request_id)
            if status != 200 or mime_type not in ("video/mp4", "application/octet-stream") or not _valid_mp4(data):
                raise TokenPlanVideoError("asset_unavailable", http_status=status, request_id=request_id)
            record = self._store.finish(self.spec, data, media_type="video/mp4", job_id=job_id)
        return {"receipt": record, "task_status": state, "request_id": request_id}
