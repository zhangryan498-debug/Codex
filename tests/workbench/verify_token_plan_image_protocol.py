"""Exercise the native image contract with in-memory, network-denied fixtures."""

from io import BytesIO
import json
from pathlib import Path
import socket
import struct
import sys
import traceback
import unittest
from unittest.mock import patch
from zlib import crc32

from PIL import Image


def deny_network(event, args):
    if event.startswith("socket."):
        raise AssertionError("Network denied in the Token Plan image fixture")


if __name__ == "__main__":
    sys.addaudithook(deny_network)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))
import provider_inference_wire as existing_wire
from token_plan_image_protocol import run_image_fixture


ENDPOINT = "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
IMAGE_URL = "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/fixture.png?Expires=123&Signature=synthetic-signature"
PROMPT = "Synthetic prompt \u753b a paper lantern"
REQUEST_ID = "571ae02f-5c9d-436c-83c2-f221e6df0111"
PIXEL = (12, 34, 56)

with BytesIO() as png, Image.new("RGB", (2, 1), PIXEL) as sample:
    sample.save(png, format="PNG")
    IMAGE = png.getvalue()


def image_response(*items, **output):
    return {"request_id": REQUEST_ID, "output": {**output, "choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": list(items),
    }}]}}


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
        if __name__ != "__main__":
            self.skipTest("Run as a script to install the process audit hook")
        with self.assertRaisesRegex(AssertionError, "Network denied"):
            socket.getaddrinfo("fixture.invalid", 443)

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
        with Image.open(BytesIO(result["media"])) as image:
            image.load()
            self.assertEqual((image.format, image.size), ("PNG", (2, 1)))
            self.assertEqual(image.getpixel((0, 0)), PIXEL)
            self.assertEqual(image.getpixel((1, 0)), PIXEL)

    def test_corrupt_idat_with_intact_header_and_trailer_is_rejected(self):
        chunk = IMAGE.index(b"IDAT")
        start = chunk + 4
        length = struct.unpack_from(">I", IMAGE, chunk - 4)[0]
        end = start + length
        bad_crc = IMAGE[:end] + bytes([IMAGE[end] ^ 1]) + IMAGE[end + 1:]
        bad_stream = b"\0" * length
        bad_data = IMAGE[:start] + bad_stream + struct.pack(">I", crc32(b"IDAT" + bad_stream)) + IMAGE[end + 4:]
        with Image.open(BytesIO(bad_data)) as image:
            image.verify()
        with Image.open(BytesIO(bad_data)) as image, self.assertRaises(OSError):
            image.load()
        for name, data in (("checksum", bad_crc), ("compressed data", bad_data)):
            with self.subTest(name=name):
                self.assertTrue(data.startswith(IMAGE[:chunk]))
                self.assertTrue(data.endswith(IMAGE[end + 4:]))
                error = self.reject("asset_unavailable", 2, FixtureTransport(pickup=(200, data, "image/png")))
                self.assertEqual((error.http_status, error.upstream_code, error.request_id), (None, None, REQUEST_ID))
                self.assertIsNone(error.__context__)

    def test_png_pixel_limit_precedes_decoder(self):
        ihdr = b"IHDR" + struct.pack(">II", 4097, 4096) + IMAGE[24:29]
        oversized = IMAGE[:12] + ihdr + struct.pack(">I", crc32(ihdr)) + IMAGE[33:]
        with patch.object(Image, "open", side_effect=AssertionError("Decoder called for oversized PNG")):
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
