"""Offline fixtures for the isolated Beijing Token Plan video contract."""

from base64 import b64decode
import json
from pathlib import Path
from struct import pack_into, unpack_from
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))

from provider_inference_wire import dispatch_inference, InferenceWireError
from provider_task_state import OperationStateError, OperationStore, sha256
from token_plan_video_protocol import TokenPlanVideoError, VideoFixture


ORIGIN = "https://token-plan.cn-beijing.maas.aliyuncs.com"
SUBMIT = ORIGIN + "/api/v1/services/aigc/video-generation/video-synthesis"
JOB = "cbb3a357-0d7d-49fa-b196-123456789abc"
POLL = ORIGIN + "/api/v1/tasks/" + JOB
ASSET = "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/fixture.mp4?signature=toy"
REQUEST = "9e43f7e8-9d11-4a05-a642-123456789abc"
PROMPT = "Synthetic red square"
MALFORMED_DIAGNOSTICS = (
    {"error": {}}, {"error": []}, {"error": False}, {"code": []}, {"code": False},
    {"error": {"code": False}}, {"error": {"request_id": REQUEST}},
)
# One synthetic red frame, encoded offline with ffmpeg as MPEG-4 Visual in MP4.
MP4 = b64decode(
    "AAAAHGZ0eXBpc29tAAACAGlzb21pc28ybXA0MQAAAAhmcmVlAAAAHG1kYXQAAAGzABAHAAABthYFGFBtgsgeDwAA"
    "Awttb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAD6AABAAABAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAA"
    "AAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAACWnRyYWsAAABcdGtoZAAA"
    "AAMAAAAAAAAAAAAAAAEAAAAAAAAD6AAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAA"
    "AAAAAEAAAAAAEAAAABAAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAA+gAAAAAAAEAAAAAAdJtZGlhAAAAIG1k"
    "aGQAAAAAAAAAAAAAAAAAAEAAAABAAFXEAAAAAAAtaGRscgAAAAAAAAAAdmlkZQAAAAAAAAAAAAAAAFZpZGVvSGFu"
    "ZGxlcgAAAAF9bWluZgAAABR2bWhkAAAAAQAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAA"
    "AAABAAABPXN0YmwAAADZc3RzZAAAAAAAAAABAAAAyW1wNHYAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAEAAQAEgA"
    "AABIAAAAAAAAAAEKTGF2YyBtcGVnNAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAY//8AAABPZXNkcwAAAAADgICAPgAB"
    "AASAgIAwIBEAAAAAAw1AAAAAoAWAgIAeAAABsAEAAAG1iRMAAAEAAAABIADEjYgADQCEAhRjBoCAgAECAAAAEHBh"
    "c3AAAAABAAAAAQAAABRidHJ0AAAAAAADDUAAAACgAAAAGHN0dHMAAAAAAAAAAQAAAAEAAEAAAAAAHHN0c2MAAAAA"
    "AAAAAQAAAAEAAAABAAAAAQAAABRzdHN6AAAAAAAAABQAAAABAAAAFHN0Y28AAAAAAAAAAQAAACwAAAA9dWR0YQAA"
    "ADVtZXRhAAAAAAAAACFoZGxyAAAAAAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAAAhpbHN0"
)


def json_reply(document, status=200):
    return status, json.dumps(document).encode(), "application/json"


def task_reply(state, *, job=JOB, status=200, **fields):
    return json_reply({"request_id": REQUEST,
                       "output": {"task_id": job, "task_status": state, **fields}}, status)


class VideoFixtureTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.socket", "socket.create_connection", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("socket access denied"))
            guard.start()
            self.addCleanup(guard.stop)
        scratch = TemporaryDirectory(prefix="dt-video-protocol-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.store = OperationStore(self.root)
        self.calls = []
        self.replies = []

    def transport(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        self.assertFalse(kwargs["follow_redirects"])
        self.assertNotIn("Authorization", kwargs["headers"])
        self.assertTrue(self.replies, "unexpected transport call")
        reply = self.replies.pop(0)
        return reply() if callable(reply) else reply

    def fixture(self, **overrides):
        inputs = dict(caller="fixture", edition="personal", model_id="wan3.0-video",
                      mode="text-to-video", payload={"prompt": PROMPT}, store=self.store,
                      transport=self.transport, task_id="fixture-task", task_version=1,
                      task_revision=sha256(b"fixture revision"), provider_account="fixture-account")
        return VideoFixture(**(inputs | overrides))

    def assert_error(self, code, action):
        with self.assertRaises(TokenPlanVideoError) as failure:
            action()
        self.assertEqual(failure.exception.code, code)
        self.assertIsNone(failure.exception.__context__)
        self.assertIsNone(failure.exception.__cause__)
        return failure.exception

    def test_wire_restart_and_atomic_pickup(self):
        fixture = self.fixture(payload={"prompt": PROMPT, "resolution": "480P", "ratio": "21:9",
                                        "duration": 30})

        def send():
            self.assertEqual(self.store.get(fixture.spec)["state"], "submitting")
            self.assertEqual(fixture.submit()["state"], "submitting")
            return task_reply("PENDING")

        self.replies = [
            send, task_reply("PENDING"), task_reply("RUNNING"),
            task_reply("SUCCEEDED", video_url=ASSET, orig_prompt=PROMPT),
            (200, MP4, "video/mp4"),
        ]
        initial = fixture.submit()
        self.assertEqual((initial["state"], initial["job_id"]), ("submitted", JOB))
        self.assertEqual(fixture.submit(), initial)
        self.store = OperationStore(self.root)
        fixture = self.fixture(payload={"prompt": PROMPT, "resolution": "480P", "ratio": "21:9",
                                        "duration": 30})
        self.assertEqual(self.store.lookup("fixture-task", fixture.spec.operation_id), initial)
        self.assertEqual(fixture.poll()["task_status"], "PENDING")
        self.assertEqual(fixture.poll()["task_status"], "RUNNING")
        result = fixture.poll()
        self.assertEqual((result["task_status"], result["request_id"]), ("SUCCEEDED", REQUEST))
        receipt = result["receipt"]
        self.assertEqual(receipt["binding"], initial["binding"])
        self.assertEqual((receipt["job_id"], receipt["media_type"], receipt["output_bytes"],
                          receipt["output_sha256"]), (JOB, "video/mp4", len(MP4), sha256(MP4)))
        reopened = OperationStore(self.root)
        self.assertEqual(reopened.read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual(sha256(MP4), "7cc20bd2982e32c0920ea4a599f11cd79aae66a75ccb49f509bdff773e88c683")
        self.assertEqual(reopened.get(fixture.spec), receipt)
        self.assertEqual(fixture.poll(), {"receipt": receipt})
        self.assertEqual(fixture.submit(), receipt)
        self.assertNotIn(PROMPT.encode(), reopened.path.read_bytes())
        self.assertNotIn(ASSET.encode(), reopened.path.read_bytes())
        self.assertEqual([(method, url) for method, url, _ in self.calls],
                         [("POST", SUBMIT), ("GET", POLL), ("GET", POLL), ("GET", POLL), ("GET", ASSET)])
        headers = self.calls[0][2]["headers"]
        self.assertEqual(headers, {"Accept": "application/json", "Content-Type": "application/json",
                                   "X-DashScope-Async": "enable"})
        self.assertEqual(json.loads(self.calls[0][2]["body"]),
                         {"model": "wan3.0-video", "input": {"prompt": PROMPT},
                          "parameters": {"resolution": "480P", "ratio": "21:9", "duration": 30}})
        self.assertTrue(all(call[2]["body"] is None for call in self.calls[1:]))
        self.assertEqual(self.calls[-1][2]["headers"], {"Accept": "video/mp4"})

    def test_route_refusals_and_native_defaults(self):
        for change, code in (
            ({"caller": "workbench"}, "token_plan_media_unsupported"),
            ({"edition": "enterprise"}, "unsupported_route"),
            ({"model_id": "wan3.0-video-prime"}, "unsupported_route"),
            ({"mode": "image-to-video"}, "unsupported_route"),
        ):
            with self.subTest(change=change):
                self.assert_error(code, lambda: self.fixture(**change))
        invalid_options = ({"resolution": "4K"}, {"resolution": []}, {"ratio": "2:1"},
                           {"duration": True}, {"duration": 1}, {"duration": 31},
                           {"duration": -2}, {"duration": 5.0}, {"media": []}, {"prompt": " "},
                           {"prompt": "a" * 20001}, {"prompt": "\ud800"})
        for fields in invalid_options:
            with self.subTest(fields=tuple(fields)):
                self.assert_error("invalid_payload", lambda: self.fixture(payload={"prompt": PROMPT} | fields))
        self.assertEqual(self.calls, [])
        with patch("provider_inference_wire.build_opener") as opener:
            for operation, payload in (("video_submit", {"prompt": PROMPT}),
                                       ("video_status", {"job_id": JOB})):
                with self.subTest(operation=operation), self.assertRaises(InferenceWireError) as failure:
                    dispatch_inference("bailian", "personal-token-plan", None, None, operation,
                                       "wan3.0-video", payload)
                self.assertEqual(failure.exception.code, "token_plan_media_unsupported")
            opener.assert_not_called()
        self.replies = [task_reply("PENDING"), task_reply("PENDING", job=REQUEST)]
        self.fixture(edition="team").submit()
        self.fixture(edition="personal", payload={"prompt": PROMPT, "duration": -1,
                                                  "ratio": "9:16", "resolution": "720P"}).submit()
        params = [json.loads(call[2]["body"])["parameters"] for call in self.calls]
        self.assertEqual(params, [{"resolution": "1080P", "ratio": "adaptive", "duration": 5},
                                  {"resolution": "720P", "ratio": "9:16", "duration": -1}])

    def test_ambiguous_submit_never_replays(self):
        def timeout():
            raise TimeoutError("Bearer synthetic-canary")
        cases = (
            (timeout, "provider_timeout", None, "unknown"),
            (json_reply({}, 502), "provider_request_failed", 502, "unknown"),
            ((200, b"{", "application/json"), "invalid_provider_response", 200, "unknown"),
            (task_reply("PENDING", job="../wrong"), "invalid_provider_response", 200, "unknown"),
            (json_reply({"request_id": REQUEST, "code": "InvalidApiKey",
                         "message": "No API-key provided."}, 401),
             "provider_permission_denied", 401, "failed"),
        )
        for index, (reply, code, status, state) in enumerate(cases):
            with self.subTest(code=code, index=index):
                config = {"task_id": f"submit-{index}"}
                self.replies = [reply]
                fixture = self.fixture(**config)
                error = self.assert_error(code, fixture.submit)
                self.assertEqual(error.http_status, status)
                if status == 401:
                    self.assertEqual((error.upstream_code, error.upstream_message, error.request_id),
                                     ("InvalidApiKey", "No API-key provided.", REQUEST))
                self.assertNotIn("synthetic-canary", repr(vars(error)))
                reopened = self.fixture(store=OperationStore(self.root), **config)
                record = reopened.submit()
                self.assertEqual((record["state"], record["job_id"]), (state, None))
                self.assert_error("operation_job_unavailable", reopened.poll)
        self.assertEqual([call[0] for call in self.calls], ["POST"] * len(cases))

    def test_wrong_binding_or_response_cannot_pick_up(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        fixture.submit()
        for fields in ({"task_id": "wrong"}, {"task_version": 2}, {"task_revision": sha256(b"wrong")},
                       {"provider_account": "wrong"}, {"edition": "team"},
                       {"payload": {"prompt": PROMPT, "duration": 6}}):
            with self.subTest(fields=fields):
                wrong = self.fixture(**fields)
                self.assert_error("operation_job_unavailable", wrong.poll)
                with self.assertRaises(OperationStateError):
                    self.store.read_output(wrong.spec)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.store.lookup("wrong", fixture.spec.operation_id))
        for reply, code in (
            (task_reply("SUCCEEDED", job=REQUEST, video_url=ASSET), "task_mismatch"),
            (task_reply("new-state"), "invalid_provider_response"),
            (json_reply({"output": ["wrong"]}), "invalid_provider_response"),
        ):
            self.replies = [reply]
            self.assert_error(code, fixture.poll)
            self.assertEqual(self.store.get(fixture.spec)["job_id"], JOB)
        self.assertEqual([call[1] for call in self.calls], [SUBMIT, POLL, POLL, POLL])

    def test_malformed_submit_never_binds_or_replays(self):
        for index, fields in enumerate(MALFORMED_DIAGNOSTICS):
            with self.subTest(fields=fields):
                config = {"provider_account": f"malformed-submit-{index}"}
                fixture = self.fixture(**config)
                self.replies = [task_reply("PENDING", **fields)]
                error = self.assert_error("invalid_provider_response", fixture.submit)
                self.assertEqual((error.http_status, error.request_id), (200, REQUEST))
                reopened = self.fixture(store=OperationStore(self.root), **config)
                record = reopened.submit()
                self.assertEqual((record["state"], record["reason_code"], record["job_id"]),
                                 ("unknown", "submission_uncertain", None))
                self.assert_error("operation_job_unavailable", reopened.poll)
        self.assertEqual([(method, url) for method, url, _ in self.calls],
                         [("POST", SUBMIT)] * len(MALFORMED_DIAGNOSTICS))

    def test_malformed_poll_cannot_publish_and_same_job_recovers(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING", code=None, error="")]
        initial = fixture.submit()
        for fields in MALFORMED_DIAGNOSTICS:
            for location in ("output", "document"):
                with self.subTest(fields=fields, location=location):
                    output = {"task_id": JOB, "task_status": "SUCCEEDED", "video_url": ASSET}
                    document = {"output": output, "request_id": REQUEST}
                    (output if location == "output" else document).update(fields)
                    self.replies = [json_reply(document)]
                    error = self.assert_error("invalid_provider_response", fixture.poll)
                    self.assertEqual((error.http_status, error.request_id), (200, REQUEST))
                    self.assertEqual(self.calls[-1][1], POLL)
                    self.assertEqual(self.store.get(fixture.spec), initial)
                    with self.assertRaises(OperationStateError):
                        self.store.read_output(fixture.spec)
        self.replies = [task_reply("FAILED", code=False)]
        self.assert_error("invalid_provider_response", fixture.poll)
        self.assertEqual(self.store.get(fixture.spec), initial)
        self.replies = [json_reply({"request_id": REQUEST, "code": False, "output": {
            "task_id": JOB, "task_status": "SUCCEEDED", "video_url": ASSET,
            "error": {"code": "Model.AccessDenied", "message": "An internal error has occurred."},
        }})]
        error = self.assert_error("invalid_provider_response", fixture.poll)
        self.assertEqual((error.http_status, error.request_id, error.upstream_code, error.upstream_message),
                         (200, REQUEST, "Model.AccessDenied", "An internal error has occurred."))
        self.assertEqual(self.store.get(fixture.spec), initial)
        reopened = self.fixture(store=OperationStore(self.root))
        document = {"request_id": REQUEST, "code": None, "error": "",
                    "output": {"task_id": JOB, "task_status": "SUCCEEDED", "video_url": ASSET,
                               "code": "", "error": None}}
        self.replies = [json_reply(document), (200, MP4, "video/mp4")]
        receipt = reopened.poll()["receipt"]
        self.assertEqual((receipt["job_id"], receipt["output_sha256"]), (JOB, sha256(MP4)))
        self.assertEqual(OperationStore(self.root).read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual([(method, url) for method, url, _ in self.calls],
                         [("POST", SUBMIT)] + [("GET", POLL)] * (2 * len(MALFORMED_DIAGNOSTICS) + 3)
                         + [("GET", ASSET)])

    def test_malformed_output_diagnostics_own_their_message_on_submit_and_poll(self):
        cases = [
            (field, message, expected)
            for field in ("code", "error")
            for message, expected in (
                ("No API-key provided.", "No API-key provided."),
                (f"{PROMPT} {ASSET}", "Provider error details withheld."),
            )
        ]
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        initial = fixture.submit()
        for index, (field, message, expected) in enumerate(cases):
            for operation in ("submit", "poll"):
                with self.subTest(field=field, operation=operation, expected=expected):
                    submitting = operation == "submit"
                    current = self.fixture(provider_account=f"malformed-output-{index}") if submitting else fixture
                    output = {"task_id": JOB, "task_status": "PENDING" if submitting else "SUCCEEDED",
                              "video_url": ASSET, "message": message, field: False}
                    self.replies = [json_reply({
                        "output": output, "request_id": REQUEST, "code": "InternalError",
                        "message": "An internal error has occurred.",
                    })]
                    start = len(self.calls)
                    error = self.assert_error("invalid_provider_response", getattr(current, operation))
                    self.assertEqual((error.http_status, error.request_id, error.upstream_code,
                                      error.upstream_message), (200, REQUEST, None, expected))
                    expected_call = ("POST", SUBMIT) if submitting else ("GET", POLL)
                    self.assertEqual([(method, url) for method, url, _ in self.calls[start:]], [expected_call])
                    if submitting:
                        record = current.submit()
                        self.assertEqual((record["state"], record["job_id"]), ("unknown", None))
                        self.assertEqual(len(self.calls), start + 1)
                    else:
                        self.assertEqual(self.store.get(fixture.spec), initial)
                        with self.assertRaises(OperationStateError):
                            self.store.read_output(fixture.spec)
        reopened_store = OperationStore(self.root)
        reopened = self.fixture(store=reopened_store)
        self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, MP4, "video/mp4")]
        self.assertEqual(reopened.poll()["receipt"]["job_id"], JOB)
        self.assertEqual(reopened_store.read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), len(cases) + 1)

    def test_nested_error_owns_diagnostics_even_when_its_code_is_malformed(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        initial = fixture.submit()
        safe_message = "No API-key provided."
        cases = (
            ({"code": False, "message": safe_message}, "InternalError", "invalid_provider_response",
             None, safe_message),
            ({"code": [], "message": f"{PROMPT} {ASSET}"}, "InternalError", "invalid_provider_response",
             None, "Provider error details withheld."),
            ({}, "InternalError", "invalid_provider_response", None, None),
            ({"message": safe_message}, "InternalError", "provider_request_failed", None, safe_message),
            ({"code": None, "message": safe_message}, "InternalError", "provider_request_failed",
             None, safe_message),
            ({"code": "", "message": safe_message}, "InternalError", "provider_request_failed",
             None, safe_message),
            ({"code": "Model.AccessDenied", "message": safe_message}, False, "invalid_provider_response",
             "Model.AccessDenied", safe_message),
        )
        for location in ("output", "document"):
            for inner, outer_code, expected, upstream_code, message in cases:
                with self.subTest(location=location, inner=inner, outer_code=outer_code):
                    output = {"task_id": JOB, "task_status": "SUCCEEDED", "video_url": ASSET}
                    document = {"output": output, "request_id": REQUEST}
                    parent = output if location == "output" else document
                    parent.update(error=inner, code=outer_code, message="An internal error has occurred.")
                    self.replies = [json_reply(document)]
                    error = self.assert_error(expected, fixture.poll)
                    self.assertEqual((error.http_status, error.request_id, error.upstream_code,
                                      error.upstream_message), (200, REQUEST, upstream_code, message))
                    self.assertEqual(self.store.get(fixture.spec), initial)
                    with self.assertRaises(OperationStateError):
                        self.store.read_output(fixture.spec)
        self.assertEqual([(method, url) for method, url, _ in self.calls],
                         [("POST", SUBMIT)] + [("GET", POLL)] * (2 * len(cases)))
        self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, MP4, "video/mp4")]
        reopened_store = OperationStore(self.root)
        reopened = self.fixture(store=reopened_store)
        self.assertEqual(reopened.poll()["receipt"]["job_id"], JOB)
        self.assertEqual(reopened_store.read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)

    def test_terminal_status_and_nested_diagnostics(self):
        for state in ("FAILED", "CANCELED", "UNKNOWN", "SUCCEEDED"):
            with self.subTest(state=state):
                fixture = self.fixture(provider_account=f"fixture-{state}")
                self.replies = [task_reply("PENDING"), json_reply({
                    "request_id": REQUEST, "code": "AccessDenied",
                    "output": {"task_id": JOB, "task_status": state, "video_url": ASSET,
                               "error": {"code": "InvalidParameter",
                                         "message": f"Synthetic―RED－Square Bearer not-a-key {ASSET}"}},
                })]
                fixture.submit()
                code = "provider_request_failed" if state == "SUCCEEDED" else "task_" + state.lower()
                error = self.assert_error(code, fixture.poll)
                self.assertEqual((error.http_status, error.upstream_code, error.upstream_message,
                                  error.request_id, error.task_status),
                                 (200, "InvalidParameter", "Provider error details withheld.", REQUEST, state))
                record = self.store.get(fixture.spec)
                self.assertEqual(record["job_id"], JOB)
                self.assertEqual(record["state"], "submitted" if state == "SUCCEEDED" else "failed")
                self.assertEqual(fixture.submit(), record)
        self.assertEqual([call[1] for call in self.calls], [SUBMIT, POLL] * 4)

    def test_prompt_equivalents_filtered_even_in_allowed_fields(self):
        fixture = self.fixture(payload={"prompt": "  Ｉｎｖａｌｉｄ．Ｐａｒａｍｅｔｅｒ  "})
        self.replies = [task_reply("PENDING"), task_reply("FAILED", code="InvalidParameter")]
        fixture.submit()
        self.assertIsNone(self.assert_error("task_failed", fixture.poll).upstream_code)
        fixture = self.fixture(provider_account="fixture-second",
                               payload={"prompt": " no.API—KEY provided "})
        self.replies = [task_reply("PENDING"), task_reply("FAILED", code="InvalidApiKey",
                                                        message="No API-key provided.")]
        fixture.submit()
        self.assertEqual(self.assert_error("task_failed", fixture.poll).upstream_message,
                         "Provider error details withheld.")

    def test_permission_classification_and_missing_id(self):
        for index, (prompt, expected_code) in enumerate((
            ("access denied", None), (PROMPT, "Model.AccessDenied"), ("－", "Model.AccessDenied")
        )):
            with self.subTest(prompt=prompt):
                fixture = self.fixture(provider_account=f"permission-{index}", payload={"prompt": prompt})
                self.replies = [task_reply("PENDING")]
                receipt = fixture.submit()
                for returned in ({"task_id": JOB}, {}, {"task_id": REQUEST}):
                    self.replies = [json_reply({"request_id": REQUEST, "output": {
                        **returned, "task_status": "SUCCEEDED", "video_url": ASSET,
                        "error": {"code": "Model.AccessDenied", "message": "An internal error has occurred."},
                    }})]
                    mismatch = returned.get("task_id") == REQUEST
                    error = self.assert_error("task_mismatch" if mismatch else "provider_permission_denied",
                                              fixture.poll)
                    self.assertEqual(error.http_status, 200)
                    self.assertEqual(error.upstream_code, None if mismatch else expected_code)
                    self.assertEqual(error.request_id, None if prompt == "－" else REQUEST)
                    self.assertEqual(error.upstream_message, None if mismatch else "An internal error has occurred.")
                    self.assertEqual(self.store.get(fixture.spec), receipt)
                for state in ("FAILED", "SUCCEEDED"):
                    self.replies = [json_reply({"output": {"task_status": state, "video_url": ASSET}})]
                    code = "provider_request_failed" if state == "FAILED" else "invalid_provider_response"
                    self.assert_error(code, fixture.poll)
                    self.assertEqual(self.store.get(fixture.spec), receipt)
        self.assertFalse(any(url == ASSET for _, url, _ in self.calls))

    def test_transport_errors_do_not_expose_raw_context(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        receipt = fixture.submit()

        def timeout():
            raise TimeoutError(f"Bearer unsafe-fixture-header {PROMPT} {ASSET}")

        self.replies = [timeout, task_reply("SUCCEEDED", video_url=ASSET), timeout]
        error = self.assert_error("provider_timeout", fixture.poll)
        self.assertIsNone(error.request_id)
        error = self.assert_error("asset_unavailable", fixture.poll)
        self.assertEqual(error.request_id, REQUEST)
        self.assertEqual(self.store.get(fixture.spec), receipt)

    def test_sample_spans_must_fit_media_data(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        initial = fixture.submit()

        def change_table(marker, offset, value):
            invalid = bytearray(MP4)
            pack_into(">I", invalid, invalid.index(marker) + offset, value)
            return bytes(invalid)

        size_offset = 8 if unpack_from(">I", MP4, MP4.index(b"stsz") + 8)[0] else 16
        broken_files = {
            "sample extends past mdat": change_table(b"stsz", size_offset, len(MP4) * 2),
            "chunk points outside mdat": change_table(b"stco", 12, 0),
            "sample table missing": MP4.replace(b"stsc", b"free", 1),
            "chunk declares too many samples": change_table(b"stsc", 16, 2),
            "missing sample description": change_table(b"stsc", 20, 2),
        }
        for reason, broken in broken_files.items():
            with self.subTest(reason=reason):
                self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, broken, "video/mp4")]
                self.assert_error("asset_unavailable", fixture.poll)
                self.assertEqual(self.store.get(fixture.spec), initial)
                with self.assertRaises(OperationStateError):
                    self.store.read_output(fixture.spec)
        self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, MP4, "video/mp4")]
        result = fixture.poll()["receipt"]
        self.assertEqual(result["job_id"], JOB)
        self.assertEqual(OperationStore(self.root).read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)

    def test_bad_destinations_and_pickup_recovery(self):
        fixture = self.fixture()
        self.replies = [task_reply("PENDING")]
        initial = fixture.submit()
        bad_urls = (None, ASSET.replace("https:", "http:"), ASSET.replace(".com", ".com.evil.invalid"),
                    "https://127.0.0.1/fixture.mp4", ASSET.replace(".com/", ".com:444/"),
                    ASSET.replace(".com/", ".com@evil.invalid/"), ASSET + "#redirect")
        for url in bad_urls:
            with self.subTest(url=url):
                self.replies = [task_reply("SUCCEEDED", video_url=url)]
                self.assert_error("asset_unavailable", fixture.poll)
                self.assertEqual(self.store.get(fixture.spec), initial)
        self.assertEqual(len(self.calls), 1 + len(bad_urls))
        for status, media, mime in (
            (302, b"", "text/plain"), (403, b"expired", "text/xml"),
            (206, MP4, "video/mp4"), (200, MP4, "image/png"), (200, b"<html>", "video/mp4"),
            (200, MP4[:-1], "video/mp4"),
        ):
            with self.subTest(status=status, mime=mime, length=len(media)):
                self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (status, media, mime)]
                error = self.assert_error("asset_unavailable", fixture.poll)
                self.assertEqual((error.http_status, error.request_id), (status, REQUEST))
                self.assertEqual(self.store.get(fixture.spec), initial)
        with patch("token_plan_video_protocol.MAX_ASSET", len(MP4) - 1):
            self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, MP4, "video/mp4")]
            self.assert_error("asset_unavailable", fixture.poll)
            self.assertEqual(self.calls[-1][2]["max_bytes"], len(MP4) - 1)
        with self.assertRaises(OperationStateError):
            self.store.read_output(fixture.spec)
        fixture = self.fixture(store=OperationStore(self.root))
        self.replies = [task_reply("SUCCEEDED", video_url=ASSET), (200, MP4, "application/octet-stream")]
        self.assertEqual(fixture.poll()["receipt"]["job_id"], JOB)
        self.assertEqual(self.store.read_output(fixture.spec), (MP4, "video/mp4"))
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)


if __name__ == "__main__":
    unittest.main()
