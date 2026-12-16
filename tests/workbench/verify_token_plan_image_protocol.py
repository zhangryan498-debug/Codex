"""Exercise the native image contract with in-memory, network-denied fixtures."""

import json
from pathlib import Path
import socket
import struct
import sys
import traceback
import unittest
from unittest.mock import patch
from zlib import compress, crc32, decompress


_network_guard_installed = False
_deny_socket_events = False


def deny_network(event, args):
    if _deny_socket_events and event.startswith("socket."):
        raise AssertionError("Network denied in the Token Plan image fixture")


def allow_network():
    global _deny_socket_events
    _deny_socket_events = False


def setUpModule():
    global _network_guard_installed, _deny_socket_events
    if not _network_guard_installed:
        sys.addaudithook(deny_network)
        _network_guard_installed = True
    unittest.addModuleCleanup(allow_network)
    _deny_socket_events = True

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))
import provider_inference_wire as existing_wire
from token_plan_image_protocol import TokenPlanImageError, run_image_fixture


ENDPOINT = "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
IMAGE_URL = "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/fixture.png?Expires=123&Signature=synthetic-signature"
PROMPT = "Synthetic prompt \u753b a paper lantern"
REQUEST_ID = "571ae02f-5c9d-436c-83c2-f221e6df0111"
PIXEL = (12, 34, 56)
SIGNATURE = b"\x89PNG\r\n\x1a\n"
SCANLINE = b"\0" + bytes(PIXEL) * 2


def png_chunk(kind, payload=b""):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc32(kind + payload))


def png_header(width=2, height=1, depth=8, color=2, interlace=0):
    return SIGNATURE + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace))


HEADER = png_header()
IDAT = png_chunk(b"IDAT", compress(SCANLINE))
IEND = png_chunk(b"IEND")
IMAGE = HEADER + IDAT + IEND


def image_response(*items, **output):
    return {"request_id": REQUEST_ID, "output": {**output, "choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": list(items),
    }}]}}


def fullwidth(value):
    return "".join(chr(ord(char) + 0xFEE0) if "!" <= char <= "~" else char for char in value)


class FixtureTransport:
    def __init__(self, document=None, *, status=200, pickup=(200, IMAGE, "image/png")):
        if document is None:
            document = image_response({"image": IMAGE_URL})
        data = document if isinstance(document, bytes) else json.dumps(document).encode("utf-8")
        self.submission = (status, data, "application/json")
        self.pickup = pickup
        self.calls = []

    def __call__(self, method, url, *, headers, body):
        self.calls.append((method, url, headers, body))
        reply = {"POST": self.submission, "GET": self.pickup}[method]
        if isinstance(reply, Exception):
            raise reply
        return reply


class TokenPlanImageProtocolTests(unittest.TestCase):
    def run_protocol(self, transport, **changes):
        options = {"caller": "fixture", "edition": "personal", "model_id": "wan2.7-image",
                   "mode": "text-to-image", "payload": {"prompt": PROMPT}}
        return run_image_fixture(transport=transport, **(options | changes))

    def reject(self, code, count, transport, **changes):
        with self.assertRaises(existing_wire.InferenceWireError) as caught:
            self.run_protocol(transport, **changes)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertEqual(len(transport.calls), count)
        return caught.exception

    def test_network_is_denied(self):
        with self.assertRaisesRegex(AssertionError, "Network denied"):
            socket.getaddrinfo("127.0.0.1", 443, flags=socket.AI_NUMERICHOST)
        with self.assertRaisesRegex(AssertionError, "Network denied"), socket.socket():
            pass

    def test_exact_sync_wire_for_each_model_in_both_editions(self):
        for model, size in (("wan2.7-image", "2K"), ("wan2.7-image-pro", "4K"),
                            ("qwen-image-3.0-pro", "1024*768")):
            for edition in ("personal", "team"):
                with self.subTest(model=model, edition=edition):
                    item = {"image": IMAGE_URL}
                    output = {}
                    if model.startswith("wan"):
                        item["type"] = "image"
                        output["finished"] = True
                    transport = FixtureTransport(image_response({"type": "text", "text": "fixture"}, item, **output))
                    result = self.run_protocol(transport, model_id=model, edition=edition,
                                               payload={"prompt": PROMPT, "size": size})
                    self.assertEqual(result, {"status": "succeeded", "media": IMAGE, "mime_type": "image/png",
                                              "request_id": REQUEST_ID})
                    method, url, headers, body = transport.calls[0]
                    self.assertEqual((method, url), ("POST", ENDPOINT))
                    self.assertEqual(headers, {"Accept": "application/json", "Content-Type": "application/json"})
                    self.assertEqual(json.loads(body), {"model": model, "input": {"messages": [
                        {"role": "user", "content": [{"text": PROMPT}]},
                    ]}, "parameters": {"size": size}})
                    self.assertEqual(transport.calls[1:], [("GET", IMAGE_URL, {"Accept": "image/png"}, None)])

    def test_optional_size_and_valid_area_and_ratio_boundaries(self):
        cases = {"wan2.7-image": (None, "1K", "768*768", "2688*1536", "2048*2048"),
                 "wan2.7-image-pro": ("2304*4096", "4096*4096"),
                 "qwen-image-3.0-pro": ("512*512", "512*4096", "2048*2048")}
        for model, sizes in cases.items():
            for size in sizes:
                with self.subTest(model=model, size=size):
                    transport = FixtureTransport()
                    payload = {"prompt": PROMPT} if size is None else {"prompt": PROMPT, "size": size}
                    self.run_protocol(transport, model_id=model, payload=payload)
                    body = json.loads(transport.calls[0][-1])
                    if size is None:
                        self.assertNotIn("parameters", body)
                    else:
                        self.assertEqual(body["parameters"], {"size": size})

    def test_unsupported_model_edition_mode_and_caller_send_nothing(self):
        for change in ({"model_id": "wan2.7-image-unknown"}, {"model_id": "qwen-image-2.0-pro"},
                       {"model_id": []}, {"edition": "workspace-payg"}, {"edition": None},
                       {"mode": "image-to-image"}, {"mode": "text-to-image-set"}):
            with self.subTest(change=change):
                self.reject("unsupported_route", 0, FixtureTransport(), **change)
        for caller in (None, "workbench", "interactive-host"):
            with self.subTest(caller=caller):
                self.reject("token_plan_media_unsupported", 0, FixtureTransport(), caller=caller)

    def test_existing_workbench_media_gate_never_opens_a_transport(self):
        with patch.object(existing_wire, "build_opener", side_effect=AssertionError("Unexpected transport")) as opener:
            for operation, model in (("image", "wan2.7-image"), ("image", "wan2.7-image-pro"),
                                     ("image", "qwen-image-3.0-pro"), ("video_submit", "wan3.0-video")):
                with self.subTest(operation=operation, model=model):
                    with self.assertRaisesRegex(existing_wire.InferenceWireError, "^token_plan_media_unsupported$"):
                        existing_wire.dispatch_inference("bailian", "personal-token-plan", None, None,
                                                         operation, model, {"prompt": PROMPT})
            opener.assert_not_called()

    def test_invalid_payloads_send_nothing(self):
        for model, size in (("wan2.7-image", "4K"), ("wan2.7-image", "2048*2049"),
                            ("wan2.7-image-pro", "4096*4097"), ("wan2.7-image-pro", "767*768"),
                            ("qwen-image-3.0-pro", "2K"), ("qwen-image-3.0-pro", "511*512"),
                            ("qwen-image-3.0-pro", "512*4097"), ("qwen-image-3.0-pro", "1024x1024"),
                            ("qwen-image-3.0-pro", None), ("wan2.7-image", "0*2048")):
            with self.subTest(model=model, size=size):
                self.reject("invalid_payload", 0, FixtureTransport(), model_id=model,
                            payload={"prompt": PROMPT, "size": size})
        for payload in ({}, {"prompt": "  "}, {"prompt": "a" * 2101}, {"prompt": "\ud800"},
                        {"prompt": PROMPT, "n": 2}, {"prompt": PROMPT, "image": IMAGE_URL}):
            self.reject("invalid_payload", 0, FixtureTransport(), payload=payload)
        with self.assertRaisesRegex(existing_wire.InferenceWireError, "^invalid_fixture$"):
            self.run_protocol(None)

    def test_invalid_prompt_has_consistent_local_error_without_context(self):
        for payload in ({}, {"prompt": None}, {"prompt": [PROMPT]}, {"prompt": "\t "},
                        {"prompt": "p" * 2101}, {"prompt": "\ud800" + PROMPT}):
            error = self.reject("invalid_payload", 0, FixtureTransport(), payload=payload)
            self.assertIs(type(error), TokenPlanImageError)
            self.assertEqual((error.http_status, error.upstream_code, error.upstream_message, error.request_id),
                             (None, None, None, None))
            self.assertIsNone(error.__context__)
            self.assertIsNone(error.__cause__)

    def test_retains_actual_provider_code_status_and_safe_message(self):
        for status, upstream_code, message, code in (
                (401, "InvalidApiKey", "Invalid API-key provided.", "provider_permission_denied"),
                (429, "Throttling.RateQuota", "Rate exceeded.", "provider_rate_limited"),
                (503, "InternalError", "An internal error has occurred.", "provider_request_failed")):
            with self.subTest(status=status):
                transport = FixtureTransport({"request_id": REQUEST_ID, "code": upstream_code, "message": message},
                                             status=status)
                error = self.reject(code, 1, transport)
                self.assertEqual((error.http_status, error.upstream_code, error.request_id),
                                 (status, upstream_code, REQUEST_ID))
                self.assertEqual(error.upstream_message, "Provider error details withheld." if status == 429 else message)

    def test_nested_and_malformed_provider_failures_win_over_image_on_http_200(self):
        for fields, upstream_code in (({"error": {"code": "Model.AccessDenied"}}, "Model.AccessDenied"),
                                      ({"code": "DataInspectionFailed"}, "DataInspectionFailed"),
                                      ({"error": {"code": ["invalid"]}}, None),
                                      ({"error": {"error": "malformed"}}, None),
                                      ({"error": "malformed"}, None), ({"task_status": "FAILED"}, None)):
            with self.subTest(fields=fields):
                transport = FixtureTransport(image_response({"image": IMAGE_URL}, **fields))
                code = "provider_permission_denied" if upstream_code == "Model.AccessDenied" else "provider_request_failed"
                error = self.reject(code, 1, transport)
                self.assertEqual((error.http_status, error.upstream_code, error.request_id),
                                 (200, upstream_code, REQUEST_ID))
        nested = FixtureTransport({"error": {"code": "InvalidParameter", "request_id": REQUEST_ID,
                                             "message": "num_images_per_prompt must be 1"}})
        error = self.reject("provider_request_failed", 1, nested)
        self.assertEqual((error.http_status, error.upstream_code, error.request_id, error.upstream_message),
                         (200, "InvalidParameter", REQUEST_ID, "num_images_per_prompt must be 1"))
        malformed = image_response({"image": IMAGE_URL}, error={"code": ["invalid"]})
        malformed["code"] = "InternalError"
        error = self.reject("provider_request_failed", 1, FixtureTransport(malformed))
        self.assertEqual(error.upstream_code, "InternalError")

    def test_raw_and_malformed_responses_are_bounded(self):
        for body in (b"<html>synthetic error</html>", b"[]", b"\xff", b"{" * 2048, b" " * (1024 * 1024 + 1)):
            with self.subTest(length=len(body)):
                for status, code in ((200, "invalid_provider_response"), (502, "provider_request_failed")):
                    error = self.reject(code, 1, FixtureTransport(body, status=status))
                    self.assertEqual((error.http_status, error.upstream_code, error.request_id), (status, None, None))

    def test_error_metadata_omits_prompts_headers_keys_signed_urls_and_overlong_ids(self):
        key = "sk-sp-DEMOfixtureKeyOnly"
        header = "Authorization: Bearer " + key
        private_values = (PROMPT, header, key, IMAGE_URL, "synthetic-signature")
        message = "\r\n".join(private_values) + "x" * 1000
        for code, request_id in ((key, key), (IMAGE_URL, IMAGE_URL), ("x" * 65, "y" * 129),
                                 ("EchoedFixturePrompt", "EchoedFixturePrompt")):
            transport = FixtureTransport({"code": code, "message": message, "request_id": request_id}, status=500)
            error = self.reject("provider_request_failed", 1, transport, payload={"prompt": "EchoedFixturePrompt"})
            self.assertEqual((error.upstream_code, error.request_id), (None, None))
            self.assertEqual(error.upstream_message, "Provider error details withheld.")
            diagnostics = repr((error.__dict__, error.args, traceback.format_exception(error)))
            for value in private_values:
                self.assertNotIn(value, diagnostics)

    def test_diagnostics_reject_embedded_credential_markers_and_unknown_identifiers(self):
        # Fabricated markers exercise the same fields on HTTP 500 and HTTP 200.
        for value in ("prefixsK-sP-fixture123", "Echo_sk_Fixture456", "prefixBEARERfixture789",
                      "Tag-eyJhbGciOiJ.fixture.signature", "prefixeyJhbGciOiJfixture",
                      "echoLTAIFixture", "echo_ghp_fixture", "echo_github_pat_fixture",
                      "echo_AKFixture", "echo_PKFixture", "echo_RKFixture", "echoAIzaFixture", "echo_xoxb-fixture",
                      "UnknownProviderError", "req-Image_12", REQUEST_ID.replace("-", ""),
                      "{" + REQUEST_ID + "}", REQUEST_ID + "\n", fullwidth(REQUEST_ID), fullwidth("InternalError")):
            with self.subTest(value=value):
                failed = FixtureTransport({"code": value, "request_id": value}, status=500)
                error = self.reject("provider_request_failed", 1, failed)
                self.assertEqual((error.http_status, error.upstream_code, error.request_id), (500, None, None))
                self.assertNotIn(value, repr((error.__dict__, error.args)))
                document = image_response({"image": IMAGE_URL})
                document["request_id"] = value
                result = self.run_protocol(FixtureTransport(document))
                self.assertNotIn("request_id", result)
                self.assertEqual(result["media"], IMAGE)

    def test_diagnostics_redact_short_prompt_echoes_even_in_allowlisted_values(self):
        for prompt, safe_code, safe_id in (("  571AE02  ", "InternalError", None),
                                           (" nTeRnAl ", None, REQUEST_ID), ("A", None, None)):
            with self.subTest(prompt=prompt):
                payload = {"prompt": prompt}
                failed = FixtureTransport({"code": "InternalError", "request_id": REQUEST_ID}, status=500)
                error = self.reject("provider_request_failed", 1, failed, payload=payload)
                self.assertEqual((error.http_status, error.upstream_code, error.request_id), (500, safe_code, safe_id))
                self.assertEqual(self.run_protocol(FixtureTransport(), payload=payload).get("request_id"), safe_id)

    def test_diagnostics_keep_documented_codes_and_uuid_on_each_path(self):
        for request_id in (REQUEST_ID, REQUEST_ID.upper()):
            failed = FixtureTransport({"code": "Model.AccessDenied", "request_id": request_id}, status=403)
            error = self.reject("provider_permission_denied", 1, failed)
            self.assertEqual((error.http_status, error.upstream_code, error.request_id),
                             (403, "Model.AccessDenied", request_id))
            document = image_response({"image": IMAGE_URL}) | {"request_id": request_id}
            self.assertEqual(self.run_protocol(FixtureTransport(document))["request_id"], request_id)

    def test_permission_classification_survives_redaction(self):
        for status, nested in ((200, True), (500, True), (500, False)):
            for prompt, expected in ((PROMPT, "Model.AccessDenied"), ("Denied", None),
                                     ("MoDeL_access / denied", None), (fullwidth("Model.AccessDenied"), None)):
                with self.subTest(status=status, nested=nested, prompt=prompt):
                    fields = {"code": "Model.AccessDenied", "request_id": REQUEST_ID}
                    document = {"output": {"error": fields}} if nested else fields
                    error = self.reject("provider_permission_denied", 1, FixtureTransport(document, status=status),
                                        payload={"prompt": prompt})
                    self.assertEqual((error.http_status, error.upstream_code, error.request_id),
                                     (status, expected, REQUEST_ID))

    def test_normalized_prompt_overlap_in_provider_messages(self):
        message = "An internal error has occurred."
        for status in (200, 500):
            for prompt, expected in ((PROMPT, message), ("INTERnal_error-has", "Provider error details withheld.")):
                with self.subTest(status=status, prompt=prompt):
                    document = {"output": {"error": {"code": "InternalError", "message": message}}}
                    error = self.reject("provider_request_failed", 1, FixtureTransport(document, status=status),
                                        payload={"prompt": prompt})
                    self.assertEqual((error.http_status, error.upstream_code, error.upstream_message),
                                     (status, "InternalError", expected))

    def test_fullwidth_prompt_redacts_provider_message(self):
        message = "Invalid API-key provided."
        for prompt, expected in ((fullwidth("Invalid API-key provided"), "Provider error details withheld."),
                                 ("\u98ce\u666f", message), ("!!!", message), (fullwidth("."), "Provider error details withheld.")):
            with self.subTest(prompt=prompt):
                reply = FixtureTransport({"code": "InvalidApiKey", "message": message}, status=401)
                error = self.reject("provider_permission_denied", 1, reply, payload={"prompt": prompt})
                self.assertEqual((error.http_status, error.upstream_code, error.upstream_message),
                                 (401, "InvalidApiKey", expected))

    def test_error_message_comes_only_from_the_selected_code_envelope(self):
        outer_message = "An internal error has occurred."
        inner_message = "Invalid API-key provided."
        for status in (200, 500):
            for inner_fields in ({}, {"message": None}, {"message": inner_message}):
                for prompt, expected_code, redact_message in ((PROMPT, "Model.AccessDenied", False),
                        (fullwidth("access denied"), None, False),
                        (fullwidth("Invalid API-key provided"), "Model.AccessDenied", True)):
                    with self.subTest(status=status, inner_fields=inner_fields, prompt=prompt):
                        document = {"code": "InternalError", "message": outer_message, "output": {
                            "error": {"code": "Model.AccessDenied", **inner_fields},
                        }}
                        error = self.reject("provider_permission_denied", 1, FixtureTransport(document, status=status),
                                            payload={"prompt": prompt})
                        expected_message = inner_fields.get("message")
                        if expected_message and redact_message:
                            expected_message = "Provider error details withheld."
                        self.assertEqual((error.http_status, error.upstream_code, error.upstream_message),
                                         (status, expected_code, expected_message))

    def test_normalized_uuid_overlap_in_failure_and_pickup(self):
        for prompt, expected in ((PROMPT, REQUEST_ID), ("\u98ce\u666f", REQUEST_ID), ("!!!", REQUEST_ID),
                                 ("2F 5C", None), ("5 C", None), ("-", None),
                                 (fullwidth("571ae02f"), None), (fullwidth("2F 5C"), None)):
            with self.subTest(prompt=prompt):
                payload = {"prompt": prompt}
                failed = FixtureTransport({"request_id": REQUEST_ID, "code": "InternalError"}, status=500)
                upstream = self.reject("provider_request_failed", 1, failed, payload=payload)
                self.assertEqual((upstream.http_status, upstream.request_id), (500, expected))
                success = self.run_protocol(FixtureTransport(), payload=payload)
                self.assertEqual((success["media"], success.get("request_id")), (IMAGE, expected))
                expired = self.reject("asset_unavailable", 2, FixtureTransport(pickup=(403, b"expired", "text/plain")),
                                      payload=payload)
                self.assertEqual(expired.request_id, expected)

    def test_only_one_completed_image_can_be_picked_up(self):
        for document in (image_response({"type": "text", "text": IMAGE_URL}),
                         image_response({"image": IMAGE_URL, "type": "text"}), image_response({"type": "image"}),
                         image_response({"image": 123}), image_response({"image": IMAGE_URL}, finished=False),
                         image_response({"image": IMAGE_URL}, task_status="PENDING"),
                         image_response({"image": IMAGE_URL}, {"image": IMAGE_URL}), {"output": {"choices": "junk"}}):
            self.reject("invalid_provider_response", 1, FixtureTransport(document))

    def test_bad_asset_urls_and_pickup_failures_are_local(self):
        for url in ("http://127.0.0.1:1/image.png", "https://fixture.invalid/image.png", IMAGE_URL + "#fragment",
                    IMAGE_URL.replace("https://", "https://user:pass@"), IMAGE_URL.replace("https://", "https://\t")):
            error = self.reject("asset_unavailable", 1, FixtureTransport(image_response({"image": url})))
            self.assertEqual((error.http_status, error.upstream_code, error.request_id), (None, None, REQUEST_ID))
        for pickup in ((403, b"expired", "text/plain"), (302, b"redirect", "text/plain"), (200, IMAGE, "text/html"),
                       (200, IMAGE[:16], "image/png"), (200, b"not png", "image/png"),
                       (200, b"x" * (24 * 1024 * 1024 + 1), "image/png"), TimeoutError(IMAGE_URL)):
            error = self.reject("asset_unavailable", 2, FixtureTransport(pickup=pickup))
            self.assertEqual((error.http_status, error.upstream_code, error.request_id), (None, None, REQUEST_ID))
            self.assertIsNone(error.__context__)

    def test_valid_png_round_trip_preserves_pixels_and_exact_bytes(self):
        result = self.run_protocol(FixtureTransport(pickup=(200, IMAGE, "application/octet-stream")))
        self.assertEqual(result["media"], IMAGE)
        png = result["media"]
        self.assertEqual(struct.unpack_from(">II", png, 16), (2, 1))
        scanline = decompress(png[len(HEADER) + 8:-len(IEND) - 4])
        self.assertEqual(scanline[0], 0)
        self.assertEqual((tuple(scanline[1:4]), tuple(scanline[4:7])), (PIXEL, PIXEL))

    def test_corrupt_png_chunks_or_stream_are_rejected(self):
        cases = {
            "IHDR checksum": HEADER[:-1] + bytes([HEADER[-1] ^ 1]) + IDAT + IEND,
            "IDAT checksum": HEADER + IDAT[:-1] + bytes([IDAT[-1] ^ 1]) + IEND,
            "IEND checksum": IMAGE[:-1] + bytes([IMAGE[-1] ^ 1]),
            "invalid compressed data with good CRC": HEADER + png_chunk(b"IDAT", b"x00") + IEND,
            "missing IDAT": HEADER + IEND,
            "missing IEND": HEADER + IDAT,
            "duplicate IEND": IMAGE + IEND,
            "trailing bytes": IMAGE + b"tail",
            "middle garbage": HEADER + b"garbage" + IDAT + IEND,
            "duplicate IHDR": HEADER + HEADER[len(SIGNATURE):] + IDAT + IEND,
            "zero width": png_header(width=0) + IDAT + IEND,
            "zero height": png_header(height=0) + IDAT + IEND,
            "invalid filter": HEADER + png_chunk(b"IDAT", compress(b"\5" + SCANLINE[1:])) + IEND,
            "short scanline": HEADER + png_chunk(b"IDAT", compress(SCANLINE[:-1])) + IEND,
            "excess decompressed bytes": HEADER + png_chunk(b"IDAT", compress(SCANLINE + b"x" * 1000)) + IEND,
            "extra zlib stream": HEADER + png_chunk(b"IDAT", compress(SCANLINE) * 2) + IEND,
            "nonconsecutive IDAT": HEADER + IDAT + png_chunk(b"tEXt", b"comment\0fixture") + IDAT + IEND,
            "indexed image without palette": png_header(color=3) + png_chunk(b"IDAT", compress(b"\0\0\0")) + IEND,
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                error = self.reject("asset_unavailable", 2, FixtureTransport(pickup=(200, data, "image/png")))
                self.assertEqual((error.http_status, error.upstream_code, error.request_id), (None, None, REQUEST_ID))
                self.assertIsNone(error.__context__)

    def test_valid_split_idat_adam7_and_indexed_pngs(self):
        stream = compress(b"\0" + bytes(PIXEL) + b"\0" + bytes(PIXEL))
        interlaced = png_header(interlace=1) + png_chunk(b"IDAT", stream[:4]) + png_chunk(b"IDAT", stream[4:]) + IEND
        indexed = (png_header(depth=1, color=3) + png_chunk(b"PLTE", bytes(PIXEL))
                   + png_chunk(b"IDAT", compress(b"\0\0")) + IEND)
        for png in (interlaced, indexed):
            self.assertEqual(self.run_protocol(FixtureTransport(pickup=(200, png, "image/png")))["media"], png)

    def test_png_pixel_limit_precedes_decoder(self):
        oversized = png_header(4097, 4096) + IDAT + IEND
        with patch("token_plan_image_protocol.zlib.decompressobj", side_effect=AssertionError("Oversized PNG decoded")):
            self.reject("asset_unavailable", 2, FixtureTransport(pickup=(200, oversized, "image/png")))

    def test_transport_timeout_and_failure_stay_distinct_from_upstream_errors(self):
        for failure, code in ((TimeoutError(PROMPT), "provider_timeout"), (OSError(IMAGE_URL), "provider_unavailable"),
                              ((True, b"{}", "application/json"), "invalid_provider_response")):
            transport = FixtureTransport()
            transport.submission = failure
            error = self.reject(code, 1, transport)
            self.assertEqual((error.http_status, error.upstream_code, error.request_id), (None, None, None))
            self.assertIsNone(error.__context__)


if __name__ == "__main__":
    unittest.main()
