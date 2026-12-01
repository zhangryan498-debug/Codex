"""Offline HTTP fixtures for the Wan media CLI."""
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import hashlib
import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_wan_media.py"
SPEC = importlib.util.spec_from_file_location("generate_wan_media", SCRIPT)
wan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wan)

KEY = "fake-wan-test-key-not-real"
PROMPT = "A ceramic mug on a pale blue table.\r\nSoft window light. \u7b80\u6d01\u80cc\u666f"
BASE = "https://llm-test.ap-southeast-1.maas.aliyuncs.com/api/v1"
IMAGE_URL = "https://dashscope-test.oss-ap-southeast-1.aliyuncs.com/generated.png?signature=signed-value"
VIDEO_URL = "https://dashscope-test.oss-cn-beijing.aliyuncs.com/generated.mp4?signature=signed-value"
PNG = b"\x89PNG\r\n\x1a\npng-fixture"
MP4 = b"\x00\x00\x00\x18ftypmp42mp4-fixture"


class HttpResponse(io.BytesIO):
    def __init__(self, data, content_length=None):
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Length"] = str(len(data) if content_length is None else content_length)


def body(value):
    return HttpResponse(json.dumps(value).encode())


def image_response(url=IMAGE_URL, request_id="image-request"):
    return {"request_id": request_id, "output": {"choices": [
        {"message": {"content": [{"type": "image", "image": url}]}},
    ]}}


def video_response(status, *, request_id="video-status-request", **output):
    return {"request_id": request_id, "output": {"task_id": "video-task", "task_status": status, **output}}


class Clock:
    def __init__(self):
        self.now = 0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class WanMediaTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.assets = self.root / "assets"
        self.prompt_file = self.root / "prompt.txt"
        self.prompt_file.write_bytes(PROMPT.encode("utf-8-sig"))
        self.clock = Clock()
        self.http = Mock()
        self.opener = self.enterContext(patch.object(wan, "build_opener", return_value=self.http))
        self.enterContext(patch.object(wan, "ASSET_ROOT", self.assets))
        self.enterContext(patch.object(wan, "time", self.clock))
        self.enterContext(patch.dict(os.environ, {"DASHSCOPE_API_KEY": KEY}))
        self.logs = self.enterContext(patch.object(logging.Logger, "handle"))

    def cli(self, kind, expected, *args, destination=None):
        self.output = destination if destination is not None else self.assets / f"test{wan.SUFFIXES[kind]}"
        self.receipt_path = self.output.with_suffix(".receipt.json")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                exit_code = wan.main([
                    kind, "--region", "ap-southeast-1", "--workspace-id", "llm-test",
                    "--prompt-file", str(self.prompt_file), "--output", str(self.output), *args,
                ])
            except SystemExit as exc:
                exit_code = exc.code
        text = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn(KEY, text)
        self.assertNotIn("signed-value", text)
        self.logs.assert_not_called()
        self.assertEqual(exit_code, expected, text)
        return stdout.getvalue(), stderr.getvalue()

    def requests(self):
        return [call.args[0] for call in self.http.open.call_args_list]

    def assert_receipt(self, model, request_id, task_id, expected_bytes, stdout):
        self.assertEqual(self.output.read_bytes(), expected_bytes)
        receipt_text = self.receipt_path.read_text(encoding="utf-8")
        self.assertNotIn(KEY, receipt_text)
        self.assertNotIn("signed-value", receipt_text)
        receipt = json.loads(receipt_text)
        sha = hashlib.sha256(expected_bytes).hexdigest()
        self.assertEqual(receipt, {
            "model": model, "request_id": request_id, "task_id": task_id,
            "timestamp": receipt["timestamp"], "prompt": PROMPT, "output_file": str(self.output),
            "output_sha256": sha,
        })
        self.assertRegex(receipt["timestamp"], r"^\d{4}-\d{2}-\d{2}T.+\+00:00$")
        self.assertEqual(json.loads(stdout), {
            "request_id": request_id, "task_id": task_id, "output_sha256": sha,
        })

    def assert_no_outputs(self):
        self.assertFalse(self.output.exists())
        self.assertFalse(self.receipt_path.exists())

    def test_image_success(self):
        response = image_response()
        response["output"]["choices"][0]["message"]["content"].append({"type": "text", "text": KEY})
        self.http.open.side_effect = [body(response), HttpResponse(PNG)]
        stdout, stderr = self.cli("image", 0)
        creation, download = self.requests()
        self.assertEqual(creation.get_method(), "POST")
        self.assertEqual(creation.full_url, BASE + "/services/aigc/multimodal-generation/generation")
        self.assertEqual(creation.get_header("Authorization"), f"Bearer {KEY}")
        self.assertFalse(creation.has_header("X-dashscope-async"))
        self.assertEqual(json.loads(creation.data), {
            "model": "wan2.7-image-pro", "input": {"messages": [
                {"role": "user", "content": [{"text": PROMPT}]},
            ]}, "parameters": {"size": "1K", "n": 1},
        })
        self.assertEqual((download.get_method(), download.full_url), ("GET", IMAGE_URL))
        self.assertFalse(download.has_header("Authorization"))
        self.assertEqual(stderr, "")
        self.assert_receipt("wan2.7-image-pro", "image-request", None, PNG, stdout)

    def test_video_async_success(self):
        success = video_response("SUCCEEDED", video_url=VIDEO_URL)
        success["usage"] = {"served_model": "wan3.0-video"}
        self.http.open.side_effect = [
            body(video_response("PENDING", request_id="video-creation-request")),
            body(video_response("RUNNING")), body(success), HttpResponse(MP4),
        ]
        stdout, stderr = self.cli("video", 0)
        creation, poll_1, poll_2, download = self.requests()
        self.assertEqual(creation.get_method(), "POST")
        self.assertEqual(creation.full_url, BASE + "/services/aigc/video-generation/video-synthesis")
        self.assertEqual(creation.get_header("X-dashscope-async"), "enable")
        self.assertEqual(json.loads(creation.data), {
            "model": "wan3.0-video", "input": {"prompt": PROMPT},
            "parameters": {"resolution": "480P", "ratio": "9:16", "duration": 5},
        })
        for poll in (poll_1, poll_2):
            self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "/tasks/video-task"))
            self.assertEqual(poll.get_header("Authorization"), f"Bearer {KEY}")
        self.assertEqual(self.clock.sleeps, [15, 15])
        self.assertEqual(download.full_url, VIDEO_URL)
        self.assertFalse(download.has_header("Authorization"))
        self.assertEqual(stderr, "")
        self.assert_receipt("wan3.0-video", "video-creation-request", "video-task", MP4, stdout)

    def test_video_deadline_caps_sleep_and_prevents_new_poll(self):
        self.http.open.side_effect = [
            body(video_response("PENDING", request_id="video-creation-request")),
            body(video_response("RUNNING")),
        ]
        with patch.object(wan, "VIDEO_TIMEOUT", 20):
            stdout, stderr = self.cli("video", 1)
        self.assertEqual(self.clock.sleeps, [15, 5])
        self.assertEqual([request.get_method() for request in self.requests()], ["POST", "GET"])
        self.assertEqual([call.kwargs["timeout"] for call in self.http.open.call_args_list], [20, 5])
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "wan: video status | deadline exceeded | request_id=video-creation-request | task_id=video-task\n")
        self.assert_no_outputs()

    def test_ambiguous_creation_timeout_stops_after_one_post(self):
        self.http.open.side_effect = URLError(TimeoutError(KEY))
        stdout, stderr = self.cli("video", 1)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "wan: video creation | request timed out\n")
        self.assertEqual([request.get_method() for request in self.requests()], ["POST"])
        self.assert_no_outputs()

    def test_unavailable_model_http_error_preserves_only_safe_fields(self):
        response = {"code": "ModelNotFound", "message": f"private provider text {KEY} {IMAGE_URL}",
                    "request_id": "provider-refused"}
        self.http.open.side_effect = HTTPError(BASE, 404, KEY, {}, body(response))
        stdout, stderr = self.cli("image", 1)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "wan: image creation | HTTP 404 | code=ModelNotFound | request_id=provider-refused\n")
        self.assertEqual([request.get_method() for request in self.requests()], ["POST"])
        self.assert_no_outputs()

    def test_video_provider_task_failure_preserves_ids(self):
        self.http.open.side_effect = [
            body(video_response("PENDING", request_id="video-creation-request")),
            body(video_response("FAILED", code="DataInspectionFailed", message=f"{KEY} {VIDEO_URL}")),
        ]
        stdout, stderr = self.cli("video", 1)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "wan: video status | FAILED | code=DataInspectionFailed"
                                 " | request_id=video-status-request | task_id=video-task\n")
        self.assertEqual([request.get_method() for request in self.requests()], ["POST", "GET"])
        self.assert_no_outputs()

    def test_wrong_served_model_refuses_video_without_downloading(self):
        success = video_response("SUCCEEDED", video_url=VIDEO_URL)
        success["usage"] = {"served_model": "wan3.0-video-prime"}
        self.http.open.side_effect = [body(video_response("PENDING")), body(success)]
        _, stderr = self.cli("video", 1)
        self.assertIn("unexpected served model", stderr)
        self.assertEqual([request.get_method() for request in self.requests()], ["POST", "GET"])
        self.assert_no_outputs()

    def test_key_in_structured_provider_fields_is_suppressed(self):
        response = {"code": KEY, "message": KEY, "request_id": KEY,
                    "output": {"task_id": KEY}}
        self.http.open.side_effect = [body(response)]
        stdout, stderr = self.cli("video", 1)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "wan: video creation | provider rejected request\n")
        self.assert_no_outputs()

    def test_no_model_override_and_parser_does_not_echo_values(self):
        _, stderr = self.cli("image", 2, "--model", f"wan-test-{KEY}")
        self.assertIn("invalid arguments", stderr)
        self.opener.assert_not_called()
        self.assert_no_outputs()

    def test_private_key_file_is_exclusive(self):
        private_key = "fake-wan-test-file-key"
        key_file = self.root / "private-key.txt"
        key_file.write_text(f"{private_key}\n", encoding="utf-8-sig")
        self.http.open.side_effect = [body(image_response()), HttpResponse(PNG)]
        stdout, stderr = self.cli("image", 0, "--key-file", str(key_file))
        self.assertEqual(self.requests()[0].get_header("Authorization"), f"Bearer {private_key}")
        self.assertNotIn(private_key, stdout + stderr + self.receipt_path.read_text(encoding="utf-8"))

    def test_missing_key_stops_before_opening_http(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""}):
            _, stderr = self.cli("image", 2)
        self.assertIn("missing or invalid Model Studio API key", stderr)
        self.opener.assert_not_called()
        self.assert_no_outputs()

    def test_key_in_prompt_stops_before_opening_http(self):
        self.prompt_file.write_text(f"Do not send this {KEY}", encoding="utf-8")
        _, stderr = self.cli("image", 2)
        self.assertIn("credential found in a generation input", stderr)
        self.opener.assert_not_called()
        self.assert_no_outputs()

    def test_existing_receipt_prevents_post_and_is_preserved(self):
        self.assets.mkdir()
        existing = self.assets / "test.receipt.json"
        existing.write_bytes(b"previous receipt")
        _, stderr = self.cli("image", 2)
        self.http.open.assert_not_called()
        self.assertIn("already exists", stderr)
        self.assertFalse(self.output.exists())
        self.assertEqual(existing.read_bytes(), b"previous receipt")

    def test_output_outside_asset_root_stops_before_opening_http(self):
        self.cli("image", 2, destination=self.root / "outside.png")
        self.opener.assert_not_called()
        self.assert_no_outputs()

    def test_untrusted_media_url_is_not_fetched(self):
        self.http.open.side_effect = [body(image_response("https://example.com/fake.png"))]
        _, stderr = self.cli("image", 1)
        self.assertIn("invalid signed OSS URL", stderr)
        self.assertIn("request_id=image-request", stderr)
        self.assertEqual([request.get_method() for request in self.requests()], ["POST"])
        self.assert_no_outputs()

    def test_invalid_media_is_not_reported_as_success(self):
        self.http.open.side_effect = [body(image_response()), HttpResponse(f"<html>{KEY}</html>".encode())]
        _, stderr = self.cli("image", 1)
        self.assertIn("response is not a .png file", stderr)
        self.assert_no_outputs()

    def test_truncated_media_is_not_reported_as_success(self):
        self.http.open.side_effect = [
            body(image_response()), HttpResponse(PNG, content_length=len(PNG) + 200),
        ]
        _, stderr = self.cli("image", 1)
        self.assertIn("Content-Length did not match response bytes", stderr)
        self.assert_no_outputs()


if __name__ == "__main__":
    unittest.main()
