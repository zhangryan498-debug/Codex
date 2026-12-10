import contextlib
import io
import json
import unittest
from unittest.mock import Mock, patch

from tiktok_data_source import (
    fastmoss_product_video, fetch_content_video, fetch_monid, fetch_tiktok,
)


class TikTokRoutingTest(unittest.TestCase):
    identity = {"provider": "fixture", "endpoint": "/free/tiktok/video"}

    def route(self, *, output=None, amount=0, fee=None, status=200, error=False):
        post = Mock(side_effect=[
            {**self.identity, "price": {"currency": "USD", "type": "PER_CALL",
                                       "amount": amount, "flatFee": fee}},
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
        result, post, fallback, log = self.route(output={"views": 0})
        self.assertEqual(result, {"source": "Monid", "data": {"views": 0}, "fallback_reason": None})
        self.assertEqual([call.args[0] for call in post.call_args_list], ["inspect", "run"])
        self.assertEqual(post.call_args.args[1],
                         {**self.identity, "input": {"queryParams": {"videoId": "123"}}})
        self.assertIn("price=0 confirmed", log)
        fallback.assert_not_called()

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
        ):
            with self.subTest(args=args):
                result, post, fallback, log = self.route(**args)
                post.assert_called_once_with("inspect", self.identity)
                fallback.assert_called_once()
                self.assertEqual(log, "")
                self.assertEqual(result["fallback_reason"], reason)


    def test_content_route_prefers_free_exact_video(self):
        identity = {"provider": "litescrape", "endpoint": "/free/tiktok/video"}
        post = Mock(side_effect=[
            {**identity, "price": {"type": "PER_CALL", "currency": "USD", "amount": 0}},
            {"status": "COMPLETED", "providerResponse": {"httpStatus": 200},
             "output": {"item": {"id": "123", "stats": {"playCount": 0}}}},
        ])
        fallback = Mock()
        result = fetch_content_video("123", post, fallback)
        self.assertEqual(result["source"], "Monid")
        self.assertEqual(result["data"]["stats"]["playCount"], 0)
        post.assert_called_with("run", {**identity, "input": {"queryParams": {"video_id": "123"}}})
        fallback.assert_not_called()

    @patch("tiktok_data_source.subprocess.run")
    def test_content_fallback_reuses_fastmoss_and_matches_product_and_video(self, run):
        expected = {"video_id": "123", "product_id": "456", "play_count": 0}
        rows = [{**expected, "product_id": "999"}, {**expected, "video_id": "999"}, expected]
        run.return_value.stdout = json.dumps({"response": {"data": {"list": rows}}})
        post = Mock(side_effect=[
            {"provider": "litescrape", "endpoint": "/free/tiktok/video",
             "price": {"type": "PER_CALL", "currency": "USD", "amount": 0}},
            {"status": "COMPLETED", "providerResponse": {"httpStatus": 200},
             "output": {"item": {"id": "999", "stats": {"playCount": 3}}}},
        ])
        result = fetch_content_video("123", post, lambda: fastmoss_product_video("123", "456"))
        self.assertEqual(result, {"data": expected, "source": "FastMoss",
                                  "fallback_reason": "Monid video ID mismatch"})
        self.assertIn("/product/v1/videoList", run.call_args.args[0])
        self.assertEqual(json.loads(run.call_args.kwargs["input"])["filter"], {"product_id": "456"})


if __name__ == "__main__":
    unittest.main()
