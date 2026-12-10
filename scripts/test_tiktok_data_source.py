import contextlib
import io
import json
import unittest
from unittest.mock import Mock, call, patch

from tiktok_data_source import (
    fetch_monid, fetch_tiktok, main,
)


class TikTokRoutingTest(unittest.TestCase):
    identity = {"provider": "fixture", "endpoint": "/free/tiktok/video"}
    video_id = "7106686413101468970"
    video_route = {"provider": "sft", "endpoint": "/free/tiktok/video"}
    video_quote = {"type": "PER_CALL", "amount": {"value": 0, "currency": "USD"}}

    def route(self, *, output=None, amount=0, fee=None, status=200, error=False, price=None):
        if price is None:
            price = {"currency": "USD", "type": "PER_CALL", "amount": amount, "flatFee": fee}
        post = Mock(side_effect=[
            {**self.identity, "price": price},
            OSError() if error else {"status": "COMPLETED",
                                     "providerResponse": {"httpStatus": status}, "output": output},
        ])
        fallback = Mock(return_value={"views": 10})
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            result = fetch_tiktok(
                lambda: fetch_monid(post, **self.identity, body={"query": {"videoId": "123"}}, required=["/views"]),
                fallback, "FastMoss",
            )
        return result, post, fallback, log.getvalue()

    def test_zero_is_valid_data_from_monid(self):
        argv = ["tiktok_data_source.py", "run", "--provider", self.identity["provider"],
                "--endpoint", self.identity["endpoint"], "--require", "/views"]
        scalar_quote = {"type": "PER_RESULT", "currency": "USD", "amount": 0}
        for quote in (scalar_quote, {**scalar_quote, "flatFee": None},
                      {**self.video_quote, "type": "PER_RESULT"}):
            with self.subTest(quote=quote):
                replies = [{**self.identity, "price": quote},
                           {"status": "COMPLETED", "providerResponse": {"httpStatus": 200},
                            "output": {"views": 0}}]
                stdout, stderr = io.StringIO(), io.StringIO()
                with (patch("sys.argv", argv), patch("sys.stdin", io.StringIO('{"query":{"videoId":"123"}}')),
                      patch("tiktok_data_source.read_key", return_value="fixture"),
                      patch("tiktok_data_source.request", side_effect=replies) as request,
                      contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
                    self.assertEqual(main(), 0)
                self.assertEqual(request.call_args_list, [
                    call("fixture", "inspect", self.identity),
                    call("fixture", "run", {**self.identity, "input": {"queryParams": {"videoId": "123"}}}),
                ])
                self.assertEqual(json.loads(stdout.getvalue()),
                                 {"source": "Monid", "data": {"views": 0}, "fallback_reason": None})
                self.assertIn("price=0 confirmed", stderr.getvalue())

    def test_missing_data_and_errors_fall_back_with_reason(self):
        for args, reason in (
            ({}, "Monid empty"),
            ({"output": {"likes": 2}}, "Monid field missing"),
            ({"error": True}, "Monid error"),
            ({"status": 404}, "Monid error"),
        ):
            with self.subTest(reason=reason):
                result, _, fallback, _ = self.route(**args)
                self.assertEqual(result, {"source": "FastMoss", "data": {"views": 10},
                                          "fallback_reason": reason})
                fallback.assert_called_once()

    def test_paid_or_unknown_price_never_dispatches(self):
        for args, reason in (
            ({"amount": 0.001}, "paid endpoint, skipped"),
            ({"fee": 0.001}, "paid endpoint, skipped"),
            ({"amount": False}, "Monid price unconfirmed"),
            ({"amount": None}, "Monid price unconfirmed"),
            ({"price": {**self.video_quote, "amount": {"value": 1, "currency": "USD"}}}, "paid endpoint, skipped"),
            ({"price": {**self.video_quote, "amount": {"currency": "USD"}}}, "Monid price unconfirmed"),
            ({"price": {**self.video_quote, "amount": {"value": 0, "currency": "EUR"}}}, "Monid price unconfirmed"),
            ({"price": {**self.video_quote, "flatFee": {"value": 1, "currency": "USD"}}}, "paid endpoint, skipped"),
            ({"price": {**self.video_quote, "flatFee": {"value": False, "currency": "USD"}}}, "Monid price unconfirmed"),
        ):
            with self.subTest(args=args):
                result, post, fallback, log = self.route(**args)
                post.assert_called_once_with("inspect", self.identity)
                fallback.assert_called_once()
                self.assertEqual(log, "")
                self.assertEqual(result["fallback_reason"], reason)

    def video_cli(self, output, *options):
        argv = ["tiktok_data_source.py", "video", self.video_id, *options]
        replies = [
            {**self.video_route, "price": self.video_quote},
            {"status": "COMPLETED", "providerResponse": {"httpStatus": 200}, "output": output},
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (patch("sys.argv", argv), patch("tiktok_data_source.read_key", return_value="fixture"),
              patch("tiktok_data_source.request", side_effect=replies) as request,
              contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
            result = main()
        self.assertEqual(request.call_args_list, [
            call("fixture", "inspect", self.video_route),
            call("fixture", "run", {**self.video_route, "input": {"body": {"video": self.video_id}}}),
        ])
        self.assertIn("price=0 confirmed", stderr.getvalue())
        return result, json.loads(stdout.getvalue())

    @patch("tiktok_data_source.subprocess.run")
    def test_content_route_prefers_free_exact_video(self, run):
        for views in (0, 3472):
            with self.subTest(views=views):
                output = {"id": self.video_id, "views": views, "likes": 5}
                code, result = self.video_cli(output, "--fastmoss-product-id", "456")
                self.assertEqual(code, 0)
                self.assertEqual(result, {"source": "Monid", "data": output, "fallback_reason": None})
        run.assert_not_called()

    @patch("tiktok_data_source.subprocess.run")
    def test_content_fallback_reuses_fastmoss_and_matches_product_and_video(self, run):
        expected = {"video_id": self.video_id, "product_id": "456", "play_count": 0}
        rows = [{**expected, "product_id": "999"}, {**expected, "video_id": "999"}, expected]
        run.return_value.stdout = json.dumps({"response": {"data": {"list": rows}}})
        for data, reason in (
            ({"id": "999", "views": 3}, "Monid video ID mismatch"),
            ({"id": self.video_id}, "Monid field missing"),
            ({"id": self.video_id, "views": -1}, "Monid field invalid"),
            ({"id": self.video_id, "views": True}, "Monid field invalid"),
            ({"id": self.video_id, "views": 1.5}, "Monid field invalid"),
            ({"id": self.video_id, "views": "0"}, "Monid field invalid"),
        ):
            with self.subTest(data=data):
                code, result = self.video_cli(data)
                self.assertEqual(code, 2)
                self.assertEqual(result, {"data": None, "source": None, "fallback_reason": reason})
        run.assert_not_called()

        code, result = self.video_cli({"id": "999", "views": 3}, "--fastmoss-product-id", "456")
        self.assertEqual(code, 0)
        self.assertEqual(result, {"data": expected, "source": "FastMoss",
                                  "fallback_reason": "Monid video ID mismatch"})
        self.assertIn("/product/v1/videoList", run.call_args.args[0])
        self.assertEqual(json.loads(run.call_args.kwargs["input"])["filter"], {"product_id": "456"})
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
