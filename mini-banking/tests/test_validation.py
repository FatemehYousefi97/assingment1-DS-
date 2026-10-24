"""Step 5: pure unit tests for strict banking JSON protocol validation."""
from __future__ import annotations

import json
import unittest

from server.protocol import (
    BankRequest, MAX_AMOUNT_UNITS, ProtocolError, error_response, parse_request,
)


def payload(**changes) -> bytes:
    base = {"request_id": "req-123", "action": "balance", "account": "A1001"}
    base.update(changes)
    return json.dumps(base, separators=(",", ":")).encode("utf-8")


class ProtocolValidationTests(unittest.TestCase):
    def assert_code(self, data: bytes, expected: str) -> None:
        with self.assertRaises(ProtocolError) as caught:
            parse_request(data)
        self.assertEqual(caught.exception.code, expected)

    def test_valid_balance(self):
        self.assertEqual(parse_request(payload()), BankRequest("req-123", "balance", "A1001"))

    def test_valid_deposit(self):
        self.assertEqual(parse_request(payload(action="deposit", amount=25)).amount, 25)

    def test_valid_withdraw(self):
        req = parse_request(payload(action="withdraw", amount=1))
        self.assertEqual((req.action, req.amount), ("withdraw", 1))

    def test_max_positive_sqlite_integer(self):
        self.assertEqual(parse_request(payload(action="deposit", amount=MAX_AMOUNT_UNITS)).amount,
                         MAX_AMOUNT_UNITS)

    def test_non_utf8_rejected(self):
        self.assert_code(b'\xff\n', "INVALID_ENCODING")

    def test_empty_and_incomplete_json(self):
        for data in (b"", b"{", b"{bad}", b" "):
            with self.subTest(data=data):
                self.assert_code(data, "INVALID_JSON")

    def test_root_must_be_object(self):
        for data in (b'[]', b'"text"', b'123', b'true', b'null'):
            with self.subTest(data=data):
                self.assert_code(data, "INVALID_REQUEST")

    def test_duplicate_keys_are_rejected(self):
        self.assert_code(b'{"request_id":"one","request_id":"two"}', "INVALID_JSON")

    def test_duplicate_keys_in_nested_objects_are_rejected(self):
        self.assert_code(b'{"request_id":"a","item":{"x":1,"x":2}}', "INVALID_JSON")

    def test_nonstandard_numeric_constants_rejected(self):
        for token in (b'NaN', b'Infinity', b'-Infinity'):
            with self.subTest(token=token):
                self.assert_code(
                    b'{"request_id":"x","action":"deposit","account":"A1001","amount":' + token + b'}',
                    "INVALID_JSON",
                )

    def test_missing_invalid_request_id(self):
        for value in (None, 1, True, "", "bad id", "r" * 65, "نامعتبر"):
            with self.subTest(value=value):
                self.assert_code(payload(request_id=value), "INVALID_REQUEST_ID")
        self.assert_code(b'{"action":"balance","account":"A1001"}', "INVALID_REQUEST_ID")

    def test_action_must_be_supported(self):
        for action in (None, 1, "transfer", "Balance", ""):
            with self.subTest(action=action):
                self.assert_code(payload(action=action), "INVALID_ACTION")

    def test_invalid_account_identifier(self):
        for account in (None, True, 5, "", "A 1", "a" * 33, "../a"):
            with self.subTest(account=account):
                self.assert_code(payload(account=account), "INVALID_ACCOUNT")

    def test_balance_forbids_amount_and_extra_keys(self):
        self.assert_code(payload(amount=5), "INVALID_REQUEST")
        self.assert_code(payload(note="extra"), "INVALID_REQUEST")

    def test_money_requests_require_amount_and_no_extra_fields(self):
        self.assert_code(payload(action="deposit"), "INVALID_REQUEST")
        self.assert_code(payload(action="withdraw", amount=2, note="extra"), "INVALID_REQUEST")

    def test_money_must_be_positive_exact_integer(self):
        for amount in (-1, 0, 1.5, "5", True, False, None, [], {}, MAX_AMOUNT_UNITS+1):
            with self.subTest(amount=amount):
                self.assert_code(payload(action="deposit", amount=amount), "INVALID_AMOUNT")

    def test_rejected_request_keeps_valid_request_id_for_correlation(self):
        with self.assertRaises(ProtocolError) as err:
            parse_request(payload(action="withdraw", amount=-100))
        self.assertEqual(err.exception.request_id, "req-123")

    def test_error_response_consistent_envelope(self):
        self.assertEqual(
            error_response("INVALID_AMOUNT", "Bad amount", request_id="req-123"),
            {"status": "error", "error": {"code": "INVALID_AMOUNT", "message": "Bad amount"},
             "request_id": "req-123"},
        )
        self.assertNotIn("request_id", error_response("INVALID_JSON", "Bad JSON"))


if __name__ == "__main__":
    unittest.main()
