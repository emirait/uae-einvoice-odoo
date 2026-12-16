# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
"""
Odoo tests. Run with:

    odoo-bin -d test_db -i emirait_uae_einvoice --test-tags /emirait_uae_einvoice --stop-after-init

The API is mocked: these tests check what the module sends and how it stores each answer. What the gateway makes of
the simple JSON is tested in the gateway against the shared fixtures (connectors/fixtures in the EmiraIT repo).
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.emirait_uae_einvoice.emirait_api import EmiraitClient, EmiraitResponse
from odoo.tests import tagged

SELLER_TRN = "104325221000003"
BUYER_TRN = "100987654300003"


@tagged("post_install", "-at_install")
class TestEmiraitInvoice(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ae = cls.env.ref("base.ae")
        State = cls.env["res.country.state"]
        dubai = State.create({"name": "Dubai", "code": "EIM-DU", "country_id": ae.id})
        abu_dhabi = State.create({"name": "Abu Dhabi", "code": "EIM-AZ", "country_id": ae.id})

        cls.company = cls.company_data["company"]
        cls.company.write({
            "vat": SELLER_TRN,
            "street": "Bay Square, Building 5",
            "city": "Dubai",
            "state_id": dubai.id,
            "country_id": ae.id,
            "emirait_api_key": "eim_test_" + "a" * 40,
        })
        cls.aed = cls.env.ref("base.AED")
        cls.aed.active = True

        cls.buyer = cls.env["res.partner"].create({
            "name": "Sample Buyer LLC",
            "is_company": True,
            "vat": BUYER_TRN,
            "street": "Corniche Road",
            "city": "Abu Dhabi",
            "state_id": abu_dhabi.id,
            "country_id": ae.id,
        })
        cls.consumer = cls.env["res.partner"].create({"name": "Walk-in customer", "country_id": ae.id})

        cls.vat5 = cls.env["account.tax"].create({
            "name": "VAT 5%", "amount": 5, "amount_type": "percent", "type_tax_use": "sale", "company_id": cls.company.id,
        })
        cls.exempt = cls.env["account.tax"].create({
            "name": "Exempt", "amount": 0, "amount_type": "percent", "type_tax_use": "sale", "company_id": cls.company.id,
            "emirait_category": "E", "emirait_exemption_code": "DL8.46.2",
        })
        cls.purchase_vat5 = cls.env["account.tax"].create({
            "name": "Purchase VAT 5%", "amount": 5, "amount_type": "percent", "type_tax_use": "purchase", "company_id": cls.company.id,
        })
        cls.purchase_exempt = cls.env["account.tax"].create({
            "name": "Purchase 0% Exempt", "amount": 0, "amount_type": "percent", "type_tax_use": "purchase",
            "company_id": cls.company.id,
        })
        cls.purchase_zero = cls.env["account.tax"].create({
            "name": "Purchase 0%", "amount": 0, "amount_type": "percent", "type_tax_use": "purchase", "company_id": cls.company.id,
        })

    def _invoice(self, partner=None, lines=None, move_type="out_invoice", post=True, **values):
        move = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": (partner or self.buyer).id,
            "invoice_date": "2027-01-15",
            "invoice_date_due": "2027-02-14",
            "currency_id": self.aed.id,
            "ref": "PO-4521",
            "invoice_line_ids": [(0, 0, line) for line in (lines or [
                {"product_id": self.product_a.id, "name": "Ergonomic office chair", "quantity": 10, "price_unit": 100, "tax_ids": [(6, 0, self.vat5.ids)]},
                {"name": "Installation", "quantity": 2, "price_unit": 150, "discount": 10, "tax_ids": [(6, 0, self.vat5.ids)]},
            ])],
            **values,
        })
        if post:
            move.action_post()
        return move

    def _answer(self, status, code, data=None, message=""):
        return EmiraitResponse(status, 200 <= status < 300, code, message, data or {})

    # ------------------------------------------------------------------

    def test_payload_is_the_simple_invoice_the_gateway_expects(self):
        payload = self._invoice()._emirait_payload()

        self.assertEqual(payload["type"], "invoice")
        self.assertEqual((payload["issue_date"], payload["due_date"], payload["currency"]), ("2027-01-15", "2027-02-14", "AED"))
        self.assertEqual(payload["buyer_reference"], "PO-4521")
        self.assertEqual(payload["payment_means_code"], "1")
        self.assertEqual(payload["seller"]["trn"], SELLER_TRN)
        self.assertEqual(payload["seller"]["address"], {"street": "Bay Square, Building 5", "city": "Dubai", "emirate": "Dubai"})
        self.assertEqual(payload["buyer"]["trn"], BUYER_TRN)
        self.assertEqual(payload["buyer"]["address"]["emirate"], "Abu Dhabi")
        self.assertEqual(payload["buyer"]["address"]["country"], "AE")
        # Odoo derives the Peppol address from the TRN; it is sent as the 10-digit TIN under 0235, even when Odoo
        # filled in the whole TRN.
        self.assertIn(payload["buyer"].get("endpoint"), (None, "0235:1009876543"))

        chair, installation = payload["lines"]
        self.assertEqual((chair["quantity"], chair["net_amount"], chair["tax_category"], chair["tax_percent"]), (10, 1000.0, "S", 5.0))
        self.assertEqual(chair["description"], "Ergonomic office chair")
        self.assertEqual(installation["net_amount"], 270.0)  # 300 less 10%
        self.assertEqual(payload["total"], 1333.5)

    def test_exempt_lines_carry_their_reason_and_credit_notes_their_invoice(self):
        invoice = self._invoice(lines=[{"name": "Rent", "quantity": 1, "price_unit": 5000, "tax_ids": [(6, 0, self.exempt.ids)]}])
        line = invoice._emirait_payload()["lines"][0]
        self.assertEqual((line["tax_category"], line["exemption_reason_code"]), ("E", "DL8.46.2"))
        self.assertEqual(line["tax_percent"], 0.0)  # Zero is a value, not an empty field.

        reversal = self.env["account.move.reversal"].with_context(active_model="account.move", active_ids=invoice.ids).create({
            "reason": "Returned", "journal_id": invoice.journal_id.id, "date": fields.Date.from_string("2027-01-20"),
        })
        credit = self.env["account.move"].browse(reversal.refund_moves()["res_id"])
        credit.auto_post = "no"  # dated in the future in this test, which Odoo would otherwise post later
        credit.action_post()
        payload = credit._emirait_payload()

        self.assertEqual(payload["type"], "credit_note")
        self.assertEqual(payload["billing_reference"], {"number": invoice.name, "issue_date": "2027-01-15"})
        self.assertEqual(payload["credit_reason_code"], "DL8.61.1.C")

        # A volume discount refers to no single invoice, so the reference is left out.
        credit.emirait_credit_reason = "VD"
        payload = credit._emirait_payload()
        self.assertEqual(payload["credit_reason_code"], "VD")
        self.assertNotIn("billing_reference", payload)
        self.assertNotIn("due_date", payload)
        self.assertGreater(payload["lines"][0]["net_amount"], 0)

    def test_auto_send_queues_on_post_and_the_cron_sends_then_follows_the_status(self):
        self.company.emirait_auto_send = True
        invoice = self._invoice()
        b2c = self._invoice(partner=self.consumer)
        self.assertEqual(invoice.emirait_state, "to_send")
        self.assertFalse(b2c.emirait_state, "Customers with no TRN or Peppol address are not e-invoiced")

        sent = {}

        def fake_request(client, method, path, body=None, params=None, headers=None):
            if path == "/v1/invoices/simple":
                sent.update(body=body, key=headers["Idempotency-Key"])
                return self._answer(201, "SUBMITTED", {"uuid": "u-123"}, "Document validated and queued")
            if path == "/v1/invoices/u-123":
                return self._answer(200, "OK", {"uuid": "u-123", "status": "success", "print_url": "https://pdf.test/u-123"})
            raise AssertionError(path)

        with patch.object(EmiraitClient, "request", fake_request):
            self.env["account.move"]._cron_emirait_process()

        self.assertEqual(sent["body"]["number"], invoice.name)
        self.assertTrue(sent["key"].startswith("odoo-"))
        self.assertEqual((invoice.emirait_state, invoice.emirait_uuid, invoice.emirait_print_url),
                         ("success", "u-123", "https://pdf.test/u-123"))

    def test_a_rejected_invoice_shows_why_and_an_account_problem_leaves_it_unsent(self):
        invoice = self._invoice()
        rejected = self._answer(422, "INVALID_FIELDS", {"errors": {"buyer.address.emirate": ["A UAE buyer's emirate must be one of AUH, DXB."]}}, "1 field is wrong.")
        with patch.object(EmiraitClient, "request", lambda *a, **k: rejected):
            invoice.action_emirait_send()
        self.assertEqual(invoice.emirait_state, "rejected")
        self.assertIn("buyer.address.emirate", invoice.emirait_message)

        invoice.emirait_state = False
        sandbox = self._answer(402, "SUBSCRIPTION_REQUIRED", message="raw")
        with patch.object(EmiraitClient, "request", lambda *a, **k: sandbox):
            invoice.action_emirait_send()
        self.assertFalse(invoice.emirait_state)
        self.assertIn("sandbox", invoice.emirait_message)

    def test_the_pdf_link_is_asked_for_again_when_opened(self):
        invoice = self._invoice()
        invoice.write({"emirait_state": "success", "emirait_uuid": "u-5", "emirait_print_url": "https://pdf.test/old"})
        fresh = self._answer(200, "OK", {"status": "success", "print_url": "https://pdf.test/new"})
        with patch.object(EmiraitClient, "request", lambda *a, **k: fresh):
            self.assertEqual(invoice.action_emirait_open_pdf()["url"], "https://pdf.test/new")
        down = self._answer(503, "MAINTENANCE")
        with patch.object(EmiraitClient, "request", lambda *a, **k: down):
            self.assertEqual(invoice.action_emirait_open_pdf()["url"], "https://pdf.test/new")

    def test_an_invoice_with_no_final_answer_stops_being_polled(self):
        invoice = self._invoice()
        invoice.write({"emirait_state": "submitted", "emirait_uuid": "u-9",
                       "emirait_sent_at": fields.Datetime.now() - timedelta(days=8)})
        with patch.object(EmiraitClient, "request", lambda *a, **k: self._answer(200, "OK", {"status": "submitted"})):
            invoice._emirait_poll()
        self.assertEqual(invoice.emirait_state, "unknown")

    def test_received_e_invoices_become_draft_vendor_bills_once(self):
        listed = self._answer(200, "OK", {"items": [
            {"uuid": "r-1", "trn": SELLER_TRN, "direction": "in"},
            {"uuid": "r-2", "trn": "100000000000003", "direction": "in"},  # another company's
        ]})
        detail = self._answer(200, "OK", {"requestPayload": {
            "Invoice": {"InvoiceNumber": "SUP-77", "IssueDate": "2027-01-10", "InvoiceTypeCode": "380", "DocumentCurrencyCode": "AED"},
            "AccountingSupplierParty": {"PartyName": "Supplier Trading LLC", "PartyTaxCompanyID": "100555666700003"},
            # The shape the API answers with: the tax category is flat on the item ("5." is how rates come).
            "InvoiceLine": [
                {"InvoicedQuantity": "4.000000", "LineExtensionAmount": "200.000",
                 "Item": {"Name": "Printer paper", "TaxCategoryID": "S", "TaxCategoryPercent": "5."},
                 "Price": {"PriceAmount": "50.000000"}},
                {"InvoicedQuantity": "1.000000", "LineExtensionAmount": "1000.000",
                 "Item": {"Name": "Flat rent", "TaxCategoryID": "E", "TaxCategoryPercent": ""}},
                {"InvoicedQuantity": "1.000000", "LineExtensionAmount": "300.000",
                 "Item": {"Name": "Export freight", "TaxCategoryID": "Z", "TaxCategoryPercent": "0."}},
            ],
            "TotalAllowance": [{"AmountValue": "20.000", "TaxCategoryID": "S", "TaxCategoryPercent": "5.00",
                                "AllowanceReason": "Loyalty discount"}],
        }})

        def fake_request(client, method, path, body=None, params=None, headers=None):
            return listed if path == "/v1/invoices" else detail

        with patch.object(EmiraitClient, "request", fake_request):
            self.env["account.move"]._cron_emirait_receive()
            self.env["account.move"]._cron_emirait_receive()

        bills = self.env["account.move"].search([("emirait_uuid", "=", "r-1")])
        self.assertEqual(len(bills), 1)
        self.assertEqual((bills.move_type, bills.state, bills.ref, bills.emirait_state), ("in_invoice", "draft", "SUP-77", "received"))
        self.assertEqual(bills.partner_id.name, "Supplier Trading LLC")
        paper, rent, freight, discount = bills.invoice_line_ids
        self.assertEqual((paper.price_unit, paper.tax_ids), (50.0, self.purchase_vat5))
        self.assertEqual(rent.tax_ids, self.purchase_exempt)
        # A zero-rated line gets a plain 0% purchase tax: the test's own or, in Odoo 19, the chart's.
        self.assertEqual((len(freight.tax_ids), freight.tax_ids.amount), (1, 0.0))
        self.assertNotEqual(freight.tax_ids, self.purchase_exempt)
        self.assertEqual((discount.name, discount.price_unit, discount.tax_ids), ("Loyalty discount", -20.0, self.purchase_vat5))
        self.assertAlmostEqual(bills.amount_total, 1300 + 180 * 1.05)
        self.assertFalse(self.env["account.move"].search([("emirait_uuid", "=", "r-2")]))
