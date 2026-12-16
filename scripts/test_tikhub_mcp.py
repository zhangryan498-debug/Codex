"""Exercise the TikHub CLI against local mock HTTP responses."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-pipeline" / "collectors"))
import tikhub_mcp


class TikHubMCPTests(unittest.TestCase):
    def test_http_200_tool_auth_error_reports_only_classification(self):
        upstream_text = "401 Unauthorized: synthetic upstream response text"
        for content in (
            {"content": [{"type": "text", "text": upstream_text}]},
            {"structuredContent": {"status": 401, "title": upstream_text}},
        ):
            with self.subTest(response_format=next(iter(content))):
                results = iter([
                    {"result": {}},
                    {},
                    {"result": {"tools": [{"name": "mock-tool"}]}},
                    {"result": {"isError": True, **content}},
                ])

                def respond(request, timeout):
                    response = io.BytesIO(json.dumps(next(results)).encode("utf-8"))
                    response.status = 200
                    response.headers = {}
                    return response

                console = io.StringIO()
                with (
                    patch.object(tikhub_mcp, "get_token", return_value="fixture"),
                    patch.object(tikhub_mcp.urllib.request, "urlopen", side_effect=respond),
                    patch.object(tikhub_mcp, "write_records") as write_records,
                    patch.object(tikhub_mcp, "append_manifest") as append_manifest,
                    patch.object(sys, "argv", ["tikhub_mcp", "--call", "mock-tool", "--save", "mock"]),
                    contextlib.redirect_stdout(console),
                    contextlib.redirect_stderr(console),
                ):
                    with self.assertRaises(SystemExit) as failure:
                        tikhub_mcp.main()
                    print(failure.exception.code, file=sys.stderr)

                self.assertIn("authentication_failed", console.getvalue())
                self.assertNotIn(upstream_text, console.getvalue())
                write_records.assert_not_called()
                append_manifest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
