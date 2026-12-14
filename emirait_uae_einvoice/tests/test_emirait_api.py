# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
"""
Tests of the Odoo-free API client and helpers. Run without Odoo:

    python -m unittest discover -s emirait_uae_einvoice/tests -p "test_emirait_api.py"
"""
import importlib.util
import json
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "emirait_api", pathlib.Path(__file__).resolve().parent.parent / "emirait_api.py")
api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(api)


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.error:
            raise self.error
        return self.response


class TestHelpers(unittest.TestCase):
    def test_trn_of_reads_a_typed_tax_id(self):
        self.assertEqual(api.trn_of("AE 100-123-456-700-003"), "100123456700003")
        self.assertIsNone(api.trn_of("1234"))
        self.assertIsNone(api.trn_of("310122393500003"))  # a Saudi VAT number
        self.assertIsNone(api.trn_of(None))

    def test_idempotency_key_changes_only_with_the_content(self):
        invoice = {"number": "INV/1", "lines": [{"quantity": 1}]}
        same = api.idempotency_key("abcdef1234", 7, dict(invoice))
        self.assertEqual(api.idempotency_key("abcdef1234", 7, invoice), same)
        self.assertTrue(same.startswith("odoo-abcdef12-7-"))
        self.assertNotEqual(api.idempotency_key("abcdef1234", 7, {**invoice, "number": "INV/2"}), same)
        self.assertLessEqual(len(same), 100)

    def test_units_and_categories(self):
        self.assertEqual(api.unit_code("Units"), "C62")
        self.assertEqual(api.unit_code("kg"), "KGM")
        self.assertEqual(api.unit_code("Hours"), "HUR")
        self.assertEqual(api.unit_code("Pallet"), "C62")
        self.assertEqual(api.tax_category(5.0), "S")
        self.assertEqual(api.tax_category(0.0), "Z")
        self.assertEqual(api.tax_category(0.0, "E"), "E")


class TestClient(unittest.TestCase):
    def test_sends_the_key_user_agent_and_idempotency_key(self):
        session = FakeSession(FakeResponse(201, {"ok": True, "code": "SUBMITTED", "message": "queued", "data": {"uuid": "u-1"}}))
        client = api.EmiraitClient("eim_test_" + "a" * 40, base_url="https://api.test/", erp_version="18.0", session=session)

        res = client.send({"number": "INV/1"}, "odoo-k-1")

        method, url, kwargs = session.calls[0]
        self.assertEqual((method, url), ("POST", "https://api.test/v1/invoices/simple"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer eim_test_" + "a" * 40)
        self.assertEqual(kwargs["headers"]["Idempotency-Key"], "odoo-k-1")
        self.assertEqual(kwargs["headers"]["User-Agent"], "EmiraIT-Odoo/%s (Odoo 18.0)" % api.MODULE_VERSION)
        self.assertEqual(json.loads(kwargs["data"]), {"number": "INV/1"})
        self.assertTrue(res.ok)
        self.assertEqual(res.data["uuid"], "u-1")
        self.assertEqual(client.environment, "sandbox")

    def test_lists_field_errors_and_validation_rules(self):
        session = FakeSession(FakeResponse(422, {
            "ok": False, "code": "INVALID_FIELDS", "message": "2 fields are missing or wrong.",
            "data": {"errors": {"seller.address.emirate": ["The seller's emirate must be one of AUH, DXB."]},
                     "validation_results": [{"flag": "fatal", "text": "[ibr-127-ae]-Due date missing"}]},
        }))
        res = api.EmiraitClient("eim_test_x", session=session).validate({})

        self.assertFalse(res.ok)
        self.assertFalse(res.retryable)
        self.assertIn("seller.address.emirate: The seller's emirate must be one of AUH, DXB.", res.explain())
        self.assertIn("[ibr-127-ae]-Due date missing", res.explain())

    def test_account_problems_get_a_plain_message(self):
        session = FakeSession(FakeResponse(402, {"ok": False, "code": "SUBSCRIPTION_REQUIRED", "message": "raw", "data": {}}))
        res = api.EmiraitClient("eim_live_x", session=session).send({}, "k")
        self.assertIn("sandbox", res.explain())

    def test_network_errors_and_outages_are_retried_later(self):
        down = api.EmiraitClient("eim_test_x", session=FakeSession(error=api.requests.ConnectionError("refused"))).account()
        self.assertEqual(down.code, "NETWORK_ERROR")
        self.assertTrue(down.retryable)

        busy = api.EmiraitClient("eim_test_x", session=FakeSession(FakeResponse(503, {"ok": False, "code": "MAINTENANCE"}))).account()
        self.assertTrue(busy.retryable)

        working = api.EmiraitClient("eim_test_x", session=FakeSession(FakeResponse(409, {"ok": False, "code": "IN_PROGRESS"}))).account()
        self.assertTrue(working.retryable)

        html = api.EmiraitClient("eim_test_x", session=FakeSession(FakeResponse(502, ValueError("not json")))).account()
        self.assertEqual(html.code, "BAD_RESPONSE")
        self.assertTrue(html.retryable)


if __name__ == "__main__":
    unittest.main()
