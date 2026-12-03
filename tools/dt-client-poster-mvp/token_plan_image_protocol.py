"""Offline contract for one Beijing Token Plan text-to-image operation."""

from http.client import HTTPException
import json
import re
import struct
from unicodedata import normalize
from urllib.parse import urlsplit
import zlib

from provider_inference_wire import (
    DOWNLOAD_HOSTS,
    IMAGE_PATH,
    MAX_ASSET,
    MAX_DOCUMENT,
    TOKEN_PLAN_MEDIA_UNSUPPORTED,
    TOKEN_PLAN_ORIGIN,
    InferenceWireError,
)


# Alibaba lists all three exact IDs in Personal and Team, independently of seat entitlement.
# Custom sizes are bounded by pixel area and aspect ratio, not by either dimension alone.
IMAGE_SIZES = {
    "wan2.7-image": (768, 2048, {"1K", "2K"}),
    "wan2.7-image-pro": (768, 4096, {"1K", "2K", "4K"}),
    "qwen-image-3.0-pro": (512, 2048, set()),
}
CUSTOM_SIZE = re.compile(r"([1-9][0-9]{0,4})\*([1-9][0-9]{0,4})")
# Exact Model Studio error codes and the hyphenated UUID shape used in image API examples.
# https://help.aliyun.com/en/model-studio/error-code
PERMISSION_CODES = {"InvalidApiKey", "invalid_api_key", "AccessDenied", "access_denied",
                    "Model.AccessDenied", "Workspace.AccessDenied", "AccessDenied.Unpurchased"}
UPSTREAM_CODES = PERMISSION_CODES | {
    "InvalidParameter", "DataInspectionFailed", "data_inspection_failed", "ModelNotFound", "NotFound",
    "Throttling", "Throttling.RateQuota", "Throttling.AllocationQuota", "insufficient_quota",
    "InternalError", "ServiceUnavailable", "Arrearage",
}
REQUEST_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I | re.ASCII)
SAFE_PROVIDER_MESSAGES = {
    "An internal error has occurred.",
    "Invalid API-key provided.",
    "num_images_per_prompt must be 1",
}
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
MAX_PNG_PIXELS = 4096 ** 2
# PNG color type: (samples per pixel, permitted sample depths).
PNG_COLOR = {0: (1, (1, 2, 4, 8, 16)), 2: (3, (8, 16)), 3: (1, (1, 2, 4, 8)),
             4: (2, (8, 16)), 6: (4, (8, 16))}
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


class TokenPlanImageError(InferenceWireError):
    """Fixed local code with optional provider diagnostics from the submission."""

    def __init__(self, code, *, http_status=None, upstream_code=None, upstream_message=None, request_id=None):
        super().__init__(code)
        self.http_status = http_status
        self.upstream_code = upstream_code
        self.upstream_message = upstream_message
        self.request_id = request_id


def _valid_size(model_id, size):
    if not isinstance(size, str):
        return False
    minimum, maximum, shorthands = IMAGE_SIZES[model_id]
    if size in shorthands:
        return True
    match = CUSTOM_SIZE.fullmatch(size)
    if match is None:
        return False
    width, height = map(int, match.groups())
    return minimum ** 2 <= width * height <= maximum ** 2 and max(width, height) <= 8 * min(width, height)


def _without_separators(value):
    return "".join(char for char in value if char.isalnum())


def _overlaps_prompt(value, prompt):
    folded_prompt, normalized_prompt, compact_prompt = prompt
    folded = value.casefold()
    normalized = normalize("NFKC", value).casefold()
    return (folded_prompt in folded
            or bool(normalized_prompt and normalized_prompt in normalized)
            or bool(compact_prompt and compact_prompt in _without_separators(normalized)))


def _safe_request_id(value, prompt):
    if isinstance(value, str) and REQUEST_UUID.fullmatch(value) and not _overlaps_prompt(value, prompt):
        return value
    return None


def _provider_failure(document, http_status, prompt):
    output = document.get("output")
    output = output if isinstance(output, dict) else {}
    envelopes = [output.get("error"), output, document.get("error"), document]
    envelopes = [envelope for envelope in envelopes if isinstance(envelope, dict)]
    failed = (output.get("task_status") in ("FAILED", "CANCELED", "UNKNOWN")
              or any(envelope.get("code") not in (None, "") or envelope.get("error") not in (None, "")
                     for envelope in envelopes))
    if http_status == 200 and not failed:
        return None

    recognized_code, message = next(((value, envelope.get("message")) for envelope in envelopes
                                     if isinstance((value := envelope.get("code")), str) and value in UPSTREAM_CODES),
                                    (None, None))
    if recognized_code is None:
        message = next((envelope["message"] for envelope in envelopes if "message" in envelope), None)
    # Arbitrary text can carry echoed prompts, headers, credentials, or signed URLs.
    if message is not None and (not isinstance(message, str) or message not in SAFE_PROVIDER_MESSAGES
                                or _overlaps_prompt(message, prompt)):
        message = "Provider error details withheld."

    code = "provider_request_failed"
    if http_status in (401, 403) or recognized_code in PERMISSION_CODES:
        code = "provider_permission_denied"
    elif http_status == 429:
        code = "provider_rate_limited"
    request_id = next((ident for envelope in (document, *envelopes[:-1])
                       if (ident := _safe_request_id(envelope.get("request_id"), prompt))), None)
    upstream_code = recognized_code if recognized_code and not _overlaps_prompt(recognized_code, prompt) else None
    return TokenPlanImageError(code, http_status=http_status, upstream_code=upstream_code,
                               upstream_message=message, request_id=request_id)


def _image_url(output):
    if (not isinstance(output, dict) or output.get("finished", True) is not True
            or output.get("task_status", "SUCCEEDED") != "SUCCEEDED"
            or not isinstance(output.get("choices"), list)):
        return None

    images = []
    for choice in output["choices"]:
        if not isinstance(choice, dict) or choice.get("finish_reason", "stop") != "stop":
            return None
        message = choice.get("message")
        if (not isinstance(message, dict) or message.get("role", "assistant") != "assistant"
                or not isinstance(message.get("content"), list)):
            return None
        for item in message["content"]:
            if not isinstance(item, dict):
                return None
            if "image" in item or item.get("type") == "image":
                if item.get("type", "image") != "image" or not isinstance(item.get("image"), str):
                    return None
                images.append(item["image"])
    return images[0] if len(images) == 1 else None


def _allowed_image_url(url):
    if len(url) > 8192 or not url.isascii() or re.search(r"[\x00-\x20\x7f#\\]", url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc in DOWNLOAD_HOSTS and parts.path.startswith("/")


def _exchange(transport, method, url, *, headers, body=None, request_id=None):
    pickup = method == "GET"
    try:
        reply = transport(method, url, headers=headers, body=body)
    except TimeoutError:
        failure = "asset_unavailable" if pickup else "provider_timeout"
    except (OSError, ValueError, HTTPException):
        failure = "asset_unavailable" if pickup else "provider_unavailable"
    else:
        if (isinstance(reply, tuple) and len(reply) == 3 and type(reply[0]) is int
                and 100 <= reply[0] <= 599 and isinstance(reply[1], bytes)):
            return reply
        failure = "asset_unavailable" if pickup else "invalid_provider_response"
    raise TokenPlanImageError(failure, request_id=request_id)


def _json_document(data):
    if 0 < len(data) <= MAX_DOCUMENT:
        try:
            document = json.loads(data)
        except (ValueError, RecursionError):
            return None
        if isinstance(document, dict):
            return document
    return None


def _valid_scanlines(compressed, width, height, bits_per_pixel, interlace):
    passes = ADAM7 if interlace else ((0, 0, 1, 1),)
    layout = []
    for x, y, x_step, y_step in passes:
        if x < width and y < height:
            columns = (width - x + x_step - 1) // x_step
            rows = (height - y + y_step - 1) // y_step
            layout.append((1 + (columns * bits_per_pixel + 7) // 8, rows))
    expected = sum(stride * rows for stride, rows in layout)
    decoder = zlib.decompressobj()
    try:
        scanlines = decoder.decompress(compressed, expected + 1)
    except zlib.error:
        return False
    if len(scanlines) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        return False

    offset = 0
    for stride, rows in layout:
        end = offset + stride * rows
        if any(filter_type > 4 for filter_type in scanlines[offset:end:stride]):
            return False
        offset = end
    return True


def _valid_png(data):
    if not 45 <= len(data) <= MAX_ASSET or not data.startswith(PNG_HEADER):
        return False
    width, height, depth, color, compression, filtering, interlace = struct.unpack_from(
        ">IIBBBBB", data, len(PNG_HEADER))
    samples, depths = PNG_COLOR.get(color, (0, ()))
    if (not 0 < width * height <= MAX_PNG_PIXELS or depth not in depths
            or compression or filtering or interlace not in (0, 1)):
        return False

    view = memoryview(data)
    compressed = bytearray()
    previous = None
    seen_idat = palette = False
    offset = 8
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", view, offset)
        end = offset + 8 + length
        if end + 4 > len(data) or not kind.isalpha() or kind[2:3].islower():
            return False
        checksum = struct.unpack_from(">I", view, end)[0]
        if zlib.crc32(view[offset + 4:end]) != checksum:
            return False
        if kind == b"IHDR":
            if offset != 8:
                return False
        elif kind == b"PLTE":
            max_colors = 2 ** depth if color == 3 else 256
            if palette or seen_idat or color in (0, 4) or not 0 < length <= 3 * max_colors or length % 3:
                return False
            palette = True
        elif kind == b"IDAT":
            if (seen_idat and previous != b"IDAT") or (color == 3 and not palette):
                return False
            seen_idat = True
            compressed.extend(view[offset + 8:end])
        elif kind == b"IEND":
            return (length == 0 and end + 4 == len(data) and seen_idat
                    and _valid_scanlines(compressed, width, height, samples * depth, interlace))
        elif kind[:1].isupper() or kind in (b"acTL", b"fcTL", b"fdAT"):
            return False
        previous = kind
        offset = end + 4
    return False


def run_image_fixture(*, caller, edition, model_id, mode, payload, transport):
    """Use an injected offline transport returning (HTTP status, bytes, MIME type).

    The payload accepts prompt and optional size. Success returns PNG bytes and a
    sanitized request ID when present. The seam accepts no credentials or origin.
    """
    if caller != "fixture":
        raise TokenPlanImageError(TOKEN_PLAN_MEDIA_UNSUPPORTED)
    if (edition not in ("personal", "team") or not isinstance(model_id, str) or model_id not in IMAGE_SIZES
            or mode != "text-to-image"):
        raise TokenPlanImageError("unsupported_route")
    if not callable(transport):
        raise TokenPlanImageError("invalid_fixture")
    if not isinstance(payload, dict) or set(payload) - {"prompt", "size"}:
        raise TokenPlanImageError("invalid_payload")

    # Keep the existing Workbench character cap below the provider's token budget.
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or len(prompt) > 2100 or not prompt.strip():
        raise TokenPlanImageError("invalid_payload")
    body = {"model": model_id, "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]}}
    if "size" in payload:
        if not _valid_size(model_id, payload["size"]):
            raise TokenPlanImageError("invalid_payload")
        body["parameters"] = {"size": payload["size"]}
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    except UnicodeError:
        data = None
    if data is None:
        raise TokenPlanImageError("invalid_payload")

    http_status, data, _ = _exchange(transport, "POST", TOKEN_PLAN_ORIGIN + IMAGE_PATH,
                                     headers={"Accept": "application/json", "Content-Type": "application/json"},
                                     body=data)
    document = _json_document(data)
    folded_prompt = prompt.strip().casefold()
    normalized_prompt = normalize("NFKC", prompt).strip().casefold()
    prompt = (folded_prompt, normalized_prompt, _without_separators(normalized_prompt))
    failure = _provider_failure(document or {}, http_status, prompt)
    if failure:
        raise failure
    document = document or {}
    request_id = _safe_request_id(document.get("request_id"), prompt)
    url = _image_url(document.get("output"))
    if url is None:
        raise TokenPlanImageError("invalid_provider_response", http_status=http_status, request_id=request_id)
    if not _allowed_image_url(url):
        raise TokenPlanImageError("asset_unavailable", request_id=request_id)

    pickup_status, image, mime_type = _exchange(transport, "GET", url, headers={"Accept": "image/png"},
                                                request_id=request_id)
    if (pickup_status != 200 or mime_type not in ("image/png", "application/octet-stream")
            or not _valid_png(image)):
        raise TokenPlanImageError("asset_unavailable", request_id=request_id)
    result = {"status": "succeeded", "media": image, "mime_type": "image/png"}
    if request_id is not None:
        result["request_id"] = request_id
    return result
