"""Steps 1–3 of the local M3 HTTP contract, before workspace access."""

from decimal import Decimal
import json
from math import isfinite
import re
from time import monotonic
from types import MappingProxyType
from urllib.parse import parse_qsl

from workflow_m3_identity import (
    IdentityError,
    offline_flags,
    validate_attempt_id,
    validate_case_id,
    validate_decision_id,
    validate_expected_revision,
    validate_key,
    validate_preview_sha256,
)


ROUTES = MappingProxyType({
    ("GET", "/api/m3/case"): "case",
    ("POST", "/api/m3/validate"): "validate",
    ("POST", "/api/m3/event"): "event",
    ("POST", "/api/m3/reconcile"): "reconcile",
})
MAX_BODY = 12_288
_LENGTH = re.compile(r"[0-9]+")
_RESPONSE_HEADERS = (
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
)
_ERRORS = {
    "m1_loopback_required": (403, "M3 requires the local workbench."),
    "invalid_host": (403, "Use the local workbench address."),
    "m1_same_origin_required": (403, "Submit from the local workbench."),
    "invalid_origin": (403, "The request must come from the local workbench."),
    "invalid_request": (403, "Submit a JSON request from the local workbench."),
    "invalid_payload": (400, "Invalid request body or body length."),
    "M3_INVALID_EVIDENCE": (422, "Invalid M3 request fields."),
}
_TRANSITION_FIELDS = {
    "case_id", "decision_id", "expected_revision", "preview_sha256", "operation", "choices",
}
_POST_FIELDS = {
    "validate": _TRANSITION_FIELDS,
    "event": _TRANSITION_FIELDS | {"idempotency_key"},
    "reconcile": {"case_id", "attempt_id"},
}
_A_CHOICES = {
    "cn_choice": ("choice", "reason_id"),
    "cn_listing": ("snapshot_id",),
    "content_v1": ("package_id", "hook_id"),
    "observe": ("version_id", "observation_id"),
    "content_v2": ("package_id", "hook_id", "factor_id", "change_id"),
}
_FIELD_VALIDATORS = {
    "case_id": validate_case_id,
    "attempt_id": validate_attempt_id,
    "expected_revision": validate_expected_revision,
    "preview_sha256": validate_preview_sha256,
    "idempotency_key": validate_key,
}


class RouteError(Exception):
    """Safe denial for Handler.as_json and the strict-wire bounded drain."""

    def __init__(self, code, *, field=None):
        self.status, message = _ERRORS[code]
        super().__init__(message)
        self.code = code
        self.field_errors = (field,) if field else ()

    def response_body(self):
        body = {**offline_flags(), "error": {"code": self.code, "message": str(self)}}
        if self.field_errors:
            body["field_errors"] = list(self.field_errors)
        return body


def response_headers():
    """Return the fixed headers to use alongside the server's existing CSP."""
    return _RESPONSE_HEADERS


def _headers(handler, post):
    if handler.client_address[0] != "127.0.0.1":
        raise RouteError("m1_loopback_required")
    headers = handler.headers
    expected = f"127.0.0.1:{handler.server.server_port}"
    if headers.get_all("Host", []) != [expected]:
        raise RouteError("invalid_host")
    origins = headers.get_all("Origin", [])
    if not origins and post:
        raise RouteError("m1_same_origin_required")
    if origins and origins != ["http://" + expected]:
        raise RouteError("invalid_origin")
    if post and (headers.get_all("X-DT-Local", []) != ["1"]
                 or headers.get_all("Content-Type", []) != ["application/json"]):
        raise RouteError("invalid_request")


def _read_body(handler, length):
    deadline = monotonic() + 2
    connection = handler.connection
    previous = connection.gettimeout()
    body = bytearray()
    try:
        while len(body) < length:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            connection.settimeout(remaining)
            chunk = handler.rfile.read1(length - len(body))
            if not chunk:
                raise ValueError("Incomplete request body.")
            body.extend(chunk)
    finally:
        connection.settimeout(previous)
    return body


def _body_waiting(handler):
    connection = handler.connection
    previous = connection.gettimeout()
    try:
        connection.settimeout(0.05)
        return bool(handler.rfile.peek(1))
    except (BlockingIOError, TimeoutError):
        return False
    finally:
        connection.settimeout(previous)


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return value


def _invalid_constant(_value):
    raise ValueError("Non-finite JSON number.")


def _json_int(value):
    # Preserve an oversized integer as a number without relying on the
    # interpreter's decimal string limit. Step 3 rejects it as a revision.
    return int(value) if len(value.lstrip("-")) <= 16 else Decimal(value)


def _validate_json_values(value):
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _validate_json_values(item)
    elif isinstance(value, list):
        for item in value:
            _validate_json_values(item)
    elif isinstance(value, float) and not isfinite(value):
        raise ValueError("Non-finite JSON number.")


def _framing(handler, post):
    lengths = handler.headers.get_all("Content-Length", [])
    try:
        if handler.headers.get_all("Transfer-Encoding", []):
            raise ValueError
        if not post:
            if lengths not in ([], ["0"]) or _body_waiting(handler):
                raise ValueError
            return None
        if len(lengths) != 1 or _LENGTH.fullmatch(lengths[0]) is None:
            raise ValueError
        digits = lengths[0].lstrip("0")
        if not digits or len(digits) > len(str(MAX_BODY)):
            raise ValueError
        length = int(digits)
        if not 2 <= length <= MAX_BODY:
            raise ValueError
        body = _read_body(handler, length)
        if _body_waiting(handler):
            raise ValueError
        payload = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object,
                             parse_constant=_invalid_constant, parse_int=_json_int)
        if not isinstance(payload, dict):
            raise ValueError
        _validate_json_values(payload)
        return payload
    except (ValueError, RecursionError, OSError):
        raise RouteError("invalid_payload") from None


def _query_parameters(query):
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                          errors="strict", max_num_fields=2)
    except ValueError:
        raise RouteError("M3_INVALID_EVIDENCE") from None
    payload = dict(pairs)
    if ("case_id" not in payload or payload.keys() - {"case_id", "idempotency_key"}
            or len(pairs) != len(payload)):
        raise RouteError("M3_INVALID_EVIDENCE")
    return payload


def _transition(payload):
    operation = payload["operation"]
    if type(operation) is not str or operation not in _A_CHOICES:
        raise RouteError("M3_INVALID_EVIDENCE", field="operation")
    # Null is syntactically eligible here. The route must verify in Step 6
    # that the stored case really is awaiting its initial CN choice.
    try:
        validate_decision_id(payload["decision_id"], site_profile="CN/Douyin",
                             initial_cn_choice=operation == "cn_choice")
    except IdentityError:
        raise RouteError("M3_INVALID_EVIDENCE", field="decision_id") from None
    choices = payload["choices"]
    fields = _A_CHOICES[operation]
    if type(choices) is not dict or choices.keys() != set(fields):
        raise RouteError("M3_INVALID_EVIDENCE", field="choices")
    for field in fields:
        if field == "choice":
            if choices[field] not in ("prepare", "defer"):
                raise RouteError("M3_INVALID_EVIDENCE", field="choices.choice")
        else:
            try:
                validate_key(choices[field])
            except IdentityError:
                raise RouteError("M3_INVALID_EVIDENCE", field=f"choices.{field}") from None


def request(handler):
    """Return (route action, validated fields) for an M3 request handler.

    Always close the connection. On a 400 or 403, the caller must send the
    JSON denial and run its bounded drain. Domain and storage checks follow
    this function, including whether a CN case may use a null decision ID.
    """
    handler.close_connection = True
    post = handler.command == "POST"
    _headers(handler, post)
    payload = _framing(handler, post)
    path, query_marker, query = handler.path.partition("?")
    action = ROUTES.get((handler.command, path))
    if action is None or (post and query_marker):
        raise RouteError("M3_INVALID_EVIDENCE")
    if action == "case":
        payload = _query_parameters(query)
    elif payload.keys() != _POST_FIELDS[action]:
        raise RouteError("M3_INVALID_EVIDENCE")
    for field, validate in _FIELD_VALIDATORS.items():
        if field in payload:
            try:
                validate(payload[field])
            except IdentityError:
                raise RouteError("M3_INVALID_EVIDENCE", field=field) from None
    if action in ("validate", "event"):
        _transition(payload)
    return action, payload
