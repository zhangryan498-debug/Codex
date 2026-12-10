import contextlib
import io
import unittest
from unittest.mock import Mock

from tiktok_data_source import fetch_monid, fetch_tiktok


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


if __name__ == "__main__":
    unittest.main()
