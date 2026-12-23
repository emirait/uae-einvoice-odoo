# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
import json
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..emirait_api import (
    CREDIT_REASONS,
    DEFAULT_CREDIT_REASON,
    FINAL_STATUSES,
    GET_KEY_URL,
    idempotency_key,
    tax_category,
    trn_of,
    unit_code,
)

_logger = logging.getLogger(__name__)

# A sent document with no final answer after this long is marked "unknown" and no longer polled.
POLL_DAYS = 7
CREDIT_TYPE_CODES = ("381", "81", "261")

# Words of a legal form, left out when a company name in a received e-invoice is compared with the companies' names.
LEGAL_FORM_WORDS = {"llc", "opc", "sp", "spc", "fze", "fzc", "fzco", "fzllc", "llcfz", "ltd", "limited", "company", "co",
                    "plc", "pjsc", "psc", "est", "establishment", "the"}


def _name_key(value, strip_legal_form=False):
    """A company name or ID reduced to lower-case letters and digits: "Orange Hub - L.L.C - O.P.C" is "orangehubllcopc"."""
    words = re.findall(r"[0-9a-z]+", str(value or "").lower().replace(".", ""))
    if strip_legal_form:
        words = [w for w in words if w not in LEGAL_FORM_WORDS]
    return "".join(words)


class AccountMove(models.Model):
    _inherit = "account.move"

    emirait_state = fields.Selection(
        [
            ("to_send", "To send"),
            ("queued", "Queued"),
            ("submitted", "Submitted"),
            ("success", "Accepted"),
            ("failed", "Failed"),
            ("rejected", "Rejected"),
            ("error", "Error"),
            ("unknown", "No final answer"),
            ("received", "Received"),
        ],
        string="E-invoice",
        copy=False,
        index=True,
        readonly=True,
    )
    emirait_uuid = fields.Char(string="E-invoice ID", copy=False, index=True, readonly=True)
    emirait_message = fields.Text(string="E-invoice message", copy=False, readonly=True)
    emirait_print_url = fields.Char(string="E-invoice PDF", copy=False, readonly=True)
    emirait_compliance_url = fields.Char(string="Compliance link", copy=False, readonly=True)
    emirait_sent_at = fields.Datetime(string="E-invoice sent", copy=False, readonly=True)
    emirait_credit_reason = fields.Selection(
        CREDIT_REASONS,
        string="Credit reason (UAE)",
        default=DEFAULT_CREDIT_REASON,
        copy=False,
        help="Why this credit note is issued, as UAE e-invoices state it. A volume discount does not refer to one "
        "invoice; every other reason refers to the invoice being credited.",
    )

    # ------------------------------------------------------------------
    # Which invoices are e-invoiced
    # ------------------------------------------------------------------

    def _emirait_is_outgoing(self):
        self.ensure_one()
        return self.move_type in ("out_invoice", "out_refund") and self.state == "posted"

    def _emirait_buyer_endpoint(self):
        """The customer's Peppol address as "scheme:id", when Odoo's Peppol fields are installed and filled."""
        partner = self.commercial_partner_id
        if "peppol_endpoint" in partner._fields and partner.peppol_endpoint and partner.peppol_eas:
            endpoint = partner.peppol_endpoint.replace(" ", "")
            if partner.peppol_eas == "0235" and len(endpoint) == 15 and endpoint.isdigit():
                # A UAE Peppol address is the 10-digit TIN, the start of the TRN. Some Odoo versions fill in the whole TRN.
                endpoint = endpoint[:10]
            return "%s:%s" % (partner.peppol_eas, endpoint)
        return None

    def _emirait_is_b2b(self):
        """UAE e-invoices go to business customers: the customer needs a TRN or a Peppol address."""
        self.ensure_one()
        return bool(trn_of(self.commercial_partner_id.vat) or self._emirait_buyer_endpoint())

    def _emirait_is_intra_group(self):
        """A customer with the company's own TRN: another member of its UAE VAT group. Supplies within a VAT group
        are outside UAE VAT, so they are not e-invoiced."""
        self.ensure_one()
        trn = trn_of(self.company_id.vat)
        return bool(trn) and trn_of(self.commercial_partner_id.vat) == trn

    def _emirait_number_taken_by(self):
        """Another invoice already sent under this number with the same TRN, by another company of a VAT group.
        Two e-invoices with one TRN and one number look like one invoice sent twice."""
        self.ensure_one()
        return self.sudo().search([
            ("id", "!=", self.id),
            ("name", "=", self.name),
            ("company_id", "in", self.company_id._emirait_trn_group().ids),
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("emirait_uuid", "!=", False),
        ], limit=1)

    def _emirait_number_taken_message(self, other):
        return _("Number %(number)s is already used by an e-invoice of %(company)s, which has the same TRN (a VAT "
                 "group). Each company of the group needs its own invoice numbers: give its sales journal its own "
                 "short code, then send this invoice under a new number.",
                 number=self.name, company=other.company_id.name)

    # ------------------------------------------------------------------
    # The simple invoice JSON (the gateway builds the PINT AE XML)
    # ------------------------------------------------------------------

    @staticmethod
    def _emirait_clean(value):
        """Drops empty values, so the API sees only what the ERP really holds."""
        if isinstance(value, dict):
            cleaned = {k: AccountMove._emirait_clean(v) for k, v in value.items()}
            # By identity for False: 0 == False in Python, and a 0% rate or a zero amount must stay.
            return {k: v for k, v in cleaned.items() if v is not None and v is not False and v not in ("", {}, [])}
        if isinstance(value, list):
            return [AccountMove._emirait_clean(v) for v in value]
        return value

    def _emirait_payload(self):
        self.ensure_one()
        company = self.company_id
        partner = self.commercial_partner_id
        is_credit = self.move_type == "out_refund"
        currency = self.currency_id.name

        payload = {
            "type": "credit_note" if is_credit else "invoice",
            "number": self.name,
            "issue_date": fields.Date.to_string(self.invoice_date),
            "currency": currency,
            "buyer_reference": (self.ref or "")[:200],
            "seller": {
                "trn": trn_of(company.vat),
                "name": company.name,
                "legal_id": company.company_registry,
                "address": {
                    "street": company.street,
                    "additional_street": company.street2,
                    "city": company.city,
                    "postal_code": company.zip,
                    "emirate": company.state_id.name,
                },
            },
            "buyer": {
                "name": partner.name,
                "trn": trn_of(partner.vat),
                "endpoint": self._emirait_buyer_endpoint(),
                "address": {
                    "street": partner.street,
                    "additional_street": partner.street2,
                    "city": partner.city,
                    "postal_code": partner.zip,
                    "emirate": partner.state_id.name,
                    "country": partner.country_id.code or "AE",
                },
            },
            "lines": self._emirait_lines(),
            "total": self.amount_total,
        }
        if not is_credit:
            payload["due_date"] = fields.Date.to_string(self.invoice_date_due or self.invoice_date)
            payload.update(self._emirait_payment_means())
        if is_credit:
            payload["credit_reason_code"] = self.emirait_credit_reason or DEFAULT_CREDIT_REASON
        if is_credit and self.reversed_entry_id and payload["credit_reason_code"] != "VD":
            payload["billing_reference"] = {
                "number": self.reversed_entry_id.name,
                "issue_date": fields.Date.to_string(self.reversed_entry_id.invoice_date),
            }
        if currency != "AED" and self.amount_total:
            payload["exchange_rate"] = round(abs(self.amount_total_signed) / self.amount_total, 6)
        return self._emirait_clean(payload)

    def _emirait_lines(self):
        lines = []
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == "product" and l.quantity):
            tax = line.tax_ids.filtered(lambda t: t.amount_type == "percent")[:1]
            percent = tax.amount if tax else 0.0
            category = tax_category(percent, tax.emirait_category if tax else None)
            item = {
                "name": (line.product_id.name or line.name or _("Item"))[:500],
                "description": (line.name or "")[:1000],
                "sku": line.product_id.default_code,
                "quantity": line.quantity,
                "unit_code": unit_code(line.product_uom_id.name),
                "unit_price": line.price_unit,
                # After the line discount, excluding VAT, in the invoice currency.
                "net_amount": line.price_subtotal,
                "tax_category": category,
                "tax_percent": percent,
            }
            if category == "E":
                item["exemption_reason_code"] = tax.emirait_exemption_code
                item["exemption_reason"] = tax.emirait_exemption_reason
            elif category == "O":
                item["exemption_reason"] = tax.emirait_exemption_reason or tax.description or tax.name
            lines.append(item)
        return lines

    def _emirait_payment_means(self):
        """A credit transfer to the invoice's bank account (an IBAN), else "not defined"."""
        account = (self.partner_bank_id.acc_number or "").replace(" ", "").upper()
        if len(account) >= 15 and account[:2].isalpha():
            return {"payment_means_code": "30", "payee_iban": account}
        return {"payment_means_code": "1"}

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------

    def _emirait_check_sendable(self):
        self.ensure_one()
        if not self._emirait_is_outgoing():
            raise UserError(_("Only posted customer invoices and credit notes can be sent as UAE e-invoices."))
        if not self.company_id._emirait_ready():
            raise UserError(_("Add your EmiraIT API key in Settings > Invoicing first. Get one at %s", GET_KEY_URL))
        if not self._emirait_is_b2b():
            raise UserError(_("%s has no TRN or Peppol address. UAE e-invoices are sent to business customers.",
                              self.commercial_partner_id.display_name))
        if self._emirait_is_intra_group():
            raise UserError(_("%s has this company's TRN, so it is in the same VAT group. Invoices within a VAT group "
                              "are not sent as UAE e-invoices.", self.commercial_partner_id.display_name))
        other = self._emirait_number_taken_by()
        if other:
            raise UserError(self._emirait_number_taken_message(other))

    def action_emirait_validate(self):
        self.ensure_one()
        self._emirait_check_sendable()
        res = self.company_id._emirait_client().validate(self._emirait_payload())
        message = _("The e-invoice is valid.") if res.ok else res.explain()
        return self._emirait_notify(message, res.ok)

    def action_emirait_send(self):
        moves = self.filtered(lambda m: m.emirait_state not in ("submitted", "queued", "success", "received"))
        for move in moves:
            move._emirait_check_sendable()
        for move in moves:
            move._emirait_send()
        if len(self) == 1:
            return self._emirait_notify(self.emirait_message or "", self.emirait_state in ("submitted", "queued", "success"))
        return self._emirait_notify(_("%s invoice(s) sent. Their status is updated every 15 minutes.", len(moves)), True)

    def action_emirait_refresh(self):
        for move in self.filtered(lambda m: m.emirait_uuid and m.emirait_state != "received"):
            move._emirait_poll()
        return True

    def action_emirait_open_pdf(self):
        return self._emirait_open_link("emirait_print_url", _("The e-invoice PDF is available once the e-invoice is accepted."))

    def action_emirait_open_compliance(self):
        return self._emirait_open_link("emirait_compliance_url", _("The compliance record is not available yet."))

    def _emirait_open_link(self, field, missing):
        """Opens a link of the e-invoice. Links expire, so they are asked for again each time."""
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        move = self.sudo()
        if move.emirait_uuid and move.company_id._emirait_ready():
            data = move.company_id._emirait_client().status(move.emirait_uuid).data
            for name, key in (("emirait_print_url", "print_url"), ("emirait_compliance_url", "compliance_url")):
                if data.get(key) and data[key] != move[name]:
                    move[name] = data[key]
        if not move[field]:
            raise UserError(missing)
        return {"type": "ir.actions.act_url", "url": move[field], "target": "new"}

    def _emirait_notify(self, message, ok):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("UAE E-Invoicing"),
                "message": message,
                "type": "success" if ok else "danger",
                "sticky": not ok,
            },
        }

    # ------------------------------------------------------------------
    # Sending and status
    # ------------------------------------------------------------------

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        for move in posted:
            if move._emirait_is_outgoing() and move.company_id.emirait_auto_send and move.company_id._emirait_ready() \
                    and move._emirait_is_b2b() and not move._emirait_is_intra_group() and not move.emirait_state:
                move.emirait_state = "to_send"
        return posted

    def _emirait_reject_taken_number(self, other):
        message = self._emirait_number_taken_message(other)
        self.write({"emirait_state": "rejected", "emirait_message": message})
        self.message_post(body=_("The UAE e-invoice was not sent: %s", message))

    def _emirait_send(self):
        self.ensure_one()
        other = self._emirait_number_taken_by()
        if other:
            # Sending would get the other company's e-invoice back as a "duplicate".
            return self._emirait_reject_taken_number(other)
        payload = self._emirait_payload()
        database_uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid")
        res = self.company_id._emirait_client().send(payload, idempotency_key(database_uuid, self.id, payload))
        duplicate_of = (res.data.get("existing") or {}).get("uuid") if res.code == "DUPLICATE_INVOICE" else None
        # A "duplicate" of another invoice of this database: its number, not this invoice, was sent before.
        duplicate_owner = duplicate_of and self.sudo().search([("emirait_uuid", "=", duplicate_of), ("id", "!=", self.id)], limit=1)

        if res.ok and self.emirait_state in FINAL_STATUSES and res.data.get("uuid") == self.emirait_uuid:
            pass  # A replay of a document that already has its final answer: nothing to change.
        elif res.ok:
            self.write({
                "emirait_state": "submitted" if res.code == "SUBMITTED" else "queued",
                "emirait_uuid": res.data.get("uuid") or res.data.get("queue_id"),
                "emirait_message": res.message,
                "emirait_sent_at": fields.Datetime.now(),
            })
            self.message_post(body=_("Sent as a UAE e-invoice (%s).", self.emirait_uuid))
        elif duplicate_owner:
            self._emirait_reject_taken_number(duplicate_owner)  # Never take over the other invoice's e-invoice.
        elif duplicate_of:
            self.write({
                "emirait_state": "submitted",
                "emirait_uuid": duplicate_of,
                "emirait_message": res.message,
                "emirait_sent_at": self.emirait_sent_at or fields.Datetime.now(),
            })
        elif res.retryable:
            # Left for the next cron run.
            self.write({"emirait_state": "to_send", "emirait_message": res.explain()})
        elif res.status in (400, 409, 422):
            self.write({"emirait_state": "rejected", "emirait_message": res.explain()})
            self.message_post(body=_("The UAE e-invoice was not accepted: %s", res.explain()))
        else:
            # Account problems (key, plan, TRN): nothing was sent; fix the account and send again.
            self.write({"emirait_state": False, "emirait_message": res.explain()})
        return res

    def _emirait_poll(self):
        self.ensure_one()
        res = self.company_id._emirait_client().status(self.emirait_uuid)
        if not res.ok:
            if res.status == 404 and self.emirait_state == "queued":
                return res  # Not replayed yet.
            if not res.retryable:
                self.emirait_message = res.explain()
            return res

        data = res.data
        values = {}
        if data.get("uuid") and data["uuid"] != self.emirait_uuid:
            values["emirait_uuid"] = data["uuid"]  # A queued invoice got its network id.
        # The links come as soon as there are any: the compliance record often before the final status.
        for field, key in (("emirait_print_url", "print_url"), ("emirait_compliance_url", "compliance_url")):
            if data.get(key) and data[key] != self[field]:
                values[field] = data[key]
        status = data.get("status")
        if status in FINAL_STATUSES:
            values.update({
                "emirait_state": status,
                "emirait_message": data.get("error_message") or (_("Accepted.") if status == "success" else status),
            })
        elif status == "submitted" and self.emirait_state == "queued":
            values["emirait_state"] = "submitted"
        elif self.emirait_sent_at and self.emirait_sent_at < fields.Datetime.now() - timedelta(days=POLL_DAYS):
            values["emirait_state"] = "unknown"
        if values:
            self.write(values)
            if values.get("emirait_state") in FINAL_STATUSES:
                label = dict(self._fields["emirait_state"].selection)[status]
                detail = (self.emirait_message or "").strip()
                if detail.rstrip(".").lower() == label.lower():
                    detail = ""  # "Accepted." says nothing the status does not.
                self.message_post(body=_("UAE e-invoice status: %(status)s. %(message)s", status=label, message=detail).strip())
        return res

    @api.model
    def _cron_emirait_process(self, limit=100):
        """Sends invoices waiting to be sent, then asks for the status of the ones on their way."""
        Move = self.sudo()
        for move in Move.search([("emirait_state", "=", "to_send")], limit=limit):
            if move.company_id._emirait_ready():
                try:
                    move._emirait_send()
                except Exception:  # One bad invoice must not stop the others.
                    _logger.exception("EmiraIT: sending %s failed", move.name)
        for move in Move.search([("emirait_state", "in", ("submitted", "queued")), ("emirait_uuid", "!=", False)], limit=limit):
            if move.company_id._emirait_ready():
                try:
                    move._emirait_poll()
                except Exception:
                    _logger.exception("EmiraIT: status of %s failed", move.name)

    # ------------------------------------------------------------------
    # Received e-invoices become draft vendor bills
    # ------------------------------------------------------------------

    @api.model
    def _cron_emirait_receive(self):
        # The companies of one TRN (a UAE VAT group) receive together: the TRN's e-invoices are listed once, and
        # each becomes one bill, in the company it is for.
        groups = {}
        for company in self.env["res.company"].sudo().search([]):
            trn = trn_of(company.vat)
            if trn and company._emirait_ready():
                groups[trn] = groups.get(trn, self.env["res.company"].sudo()) | company
        for trn, companies in groups.items():
            client = companies.sorted(lambda c: (not c.emirait_receive_default, c.id))[:1]._emirait_client()
            res = client.received_list()
            if not res.ok:
                continue
            items = [i for i in res.data.get("items") or [] if i.get("uuid") and i.get("trn") == trn]
            known = set(self.sudo().search([
                ("company_id", "in", companies.ids),
                ("emirait_uuid", "in", [i["uuid"] for i in items]),
                ("move_type", "in", ("in_invoice", "in_refund")),
            ]).mapped("emirait_uuid"))
            for item in items:
                if item["uuid"] in known:
                    continue
                try:
                    with self.env.cr.savepoint():
                        self._emirait_import_received(companies, client, item["uuid"])
                except Exception:
                    _logger.exception("EmiraIT: importing received e-invoice %s failed", item["uuid"])

    @api.model
    def _emirait_received_company(self, companies, payload):
        """The company a received e-invoice is for, and whether the e-invoice names it. Companies of a VAT group
        share one TRN, so the buyer's trade licence number tells them apart, then its name. An e-invoice that names
        none of them goes to the company set to receive the group's e-invoices."""
        if len(companies) == 1:
            return companies, True
        buyer = payload.get("AccountingCustomerParty") or {}
        legal = buyer.get("PartyLegalEntity") or {}

        legal_id = _name_key(legal.get("CompanyID"))
        if legal_id:
            match = companies.filtered(lambda c: _name_key(c.company_registry) == legal_id)
            if len(match) == 1:
                return match, True
        names = (buyer.get("PartyName"), legal.get("RegistrationName"))
        for strip in (False, True):  # The exact name first, then the name without its legal form (LLC, OPC, FZE...).
            keys = {_name_key(name, strip) for name in names} - {""}
            match = companies.filtered(lambda c: _name_key(c.name, strip) in keys)
            if len(match) == 1:
                return match, True
        default = companies.filtered("emirait_receive_default")[:1] or companies.sorted("id")[:1]
        return default, False

    @api.model
    def _emirait_import_received(self, companies, client, uuid):
        res = client.received(uuid)
        payload = res.data.get("requestPayload") if res.ok else None
        if not isinstance(payload, dict):
            return self.browse()

        company, named = self._emirait_received_company(companies, payload)
        invoice = payload.get("Invoice") or {}
        supplier = payload.get("AccountingSupplierParty") or {}
        move_type = "in_refund" if str(invoice.get("InvoiceTypeCode") or "") in CREDIT_TYPE_CODES else "in_invoice"
        Move = self.sudo().with_company(company).with_context(default_move_type=move_type)

        values = {
            "move_type": move_type,
            "company_id": company.id,
            "partner_id": self._emirait_supplier(company, supplier).id,
            "ref": invoice.get("InvoiceNumber"),
            "invoice_date": invoice.get("IssueDate"),
            "emirait_uuid": uuid,
            "emirait_state": "received",
            "emirait_message": _("Received as a UAE e-invoice."),
            "invoice_line_ids": [(0, 0, line) for line in self._emirait_received_lines(company, payload)],
        }
        currency = self.env["res.currency"].search([("name", "=", invoice.get("DocumentCurrencyCode") or "AED")], limit=1)
        if currency:
            values["currency_id"] = currency.id
        bill = Move.create(values)

        self.env["ir.attachment"].sudo().create({
            "name": "e-invoice-%s.json" % uuid,
            "res_model": "account.move",
            "res_id": bill.id,
            "mimetype": "application/json",
            "raw": json.dumps(res.data, indent=2, ensure_ascii=False).encode("utf-8"),
        })
        bill.message_post(body=_("Created from UAE e-invoice %(number)s of %(supplier)s.",
                                 number=invoice.get("InvoiceNumber") or uuid, supplier=bill.partner_id.display_name))
        if not named:
            buyer = payload.get("AccountingCustomerParty") or {}
            bill.message_post(body=_(
                "This e-invoice was sent to the VAT group's TRN and names none of its companies by trade licence number "
                "or name (it names %(buyer)s), so it was put in %(company)s. Check that it belongs here.",
                buyer=buyer.get("PartyName") or (buyer.get("PartyLegalEntity") or {}).get("RegistrationName") or "-",
                company=company.name))
        return bill

    @api.model
    def _emirait_supplier(self, company, supplier):
        trn = trn_of(str(supplier.get("PartyTaxCompanyID") or ""))
        Partner = self.env["res.partner"].sudo().with_company(company)
        if trn:
            for partner in Partner.search([("vat", "ilike", trn[-6:]), ("company_id", "in", (False, company.id))], limit=20):
                if trn_of(partner.vat) == trn:
                    return partner.commercial_partner_id
        legal = supplier.get("PartyLegalEntity") or {}
        address = supplier.get("PostalAddress") or {}
        return Partner.create({
            "name": supplier.get("PartyName") or legal.get("RegistrationName") or trn or _("E-invoice supplier"),
            "is_company": True,
            "vat": trn,
            "street": address.get("StreetName"),
            "city": address.get("CityName"),
            "country_id": self.env.ref("base.ae").id,
        })

    @api.model
    def _emirait_received_lines(self, company, payload):
        """Bill lines from a received e-invoice: its lines, then its document-level allowances and charges."""
        lines = []
        for line in payload.get("InvoiceLine") or payload.get("CreditNoteLine") or []:
            item = line.get("Item") or {}
            category, percent = self._emirait_received_category(item)
            quantity = float(line.get("InvoicedQuantity") or line.get("CreditedQuantity") or 1) or 1
            net = line.get("LineExtensionAmount")
            price = float(net) / quantity if net not in (None, "") else float((line.get("Price") or {}).get("PriceAmount") or 0)
            lines.append({
                "name": item.get("Name") or item.get("Description") or "/",
                "quantity": quantity,
                "price_unit": price,
                "tax_ids": [(6, 0, self._emirait_purchase_tax(company, category, percent).ids)],
            })
        # A discount or charge on the whole document (a PINT AE allowance or charge) becomes a line of its own.
        for key, sign, default in (("TotalAllowance", -1, _("Discount")), ("TotalCharge", 1, _("Charge"))):
            for entry in payload.get(key) or []:
                amount = float(entry.get("AmountValue") or entry.get("Amount") or 0)
                if not amount:
                    continue
                category, percent = self._emirait_received_category(entry)
                lines.append({
                    "name": entry.get("AllowanceReason") or entry.get("ChargeReason") or default,
                    "quantity": 1,
                    "price_unit": sign * amount,
                    "tax_ids": [(6, 0, self._emirait_purchase_tax(company, category, percent).ids)],
                })
        return lines

    @api.model
    def _emirait_received_category(self, node):
        """(category, rate) of a received line or allowance: flat on it, or in a ClassifiedTaxCategory / TaxCategory."""
        nested = node.get("ClassifiedTaxCategory") or node.get("TaxCategory")
        if isinstance(nested, list):
            nested = nested[0] if nested else None
        source = nested if isinstance(nested, dict) else node
        category = str(source.get("TaxCategoryID") or source.get("ID") or "").upper() or None
        try:
            percent = float(source.get("TaxCategoryPercent") or source.get("Percent") or 0)
        except (TypeError, ValueError):
            percent = 0.0
        return category or ("S" if percent else "Z"), percent

    @api.model
    def _emirait_purchase_tax(self, company, category, percent):
        """The company's purchase tax for a UAE category and rate: one mapped to the category first, then by name
        (exempt or not), never a reverse-charge tax when a plain one exists."""
        taxes = self.env["account.tax"].sudo().search([
            ("company_id", "=", company.id),
            ("type_tax_use", "=", "purchase"),
            ("amount_type", "=", "percent"),
            ("amount", "=", percent),
        ])
        if not taxes:
            return taxes

        def rank(tax):
            score = 0
            if tax.emirait_category == category:
                score += 8
            elif tax.emirait_category:
                score -= 8
            # price_include is computed in recent versions, so it is checked here rather than searched.
            if not tax.price_include:
                score += 1
            reverse_charge = any(r.factor_percent < 0 for r in tax.invoice_repartition_line_ids)
            if not reverse_charge:
                score += 4
            if category in ("E", "Z"):
                says_exempt = "exempt" in ("%s %s" % (tax.name, tax.tax_group_id.name)).lower()
                if says_exempt == (category == "E"):
                    score += 2
            return (-score, tax.sequence, tax.id)

        return taxes.sorted(rank)[:1]
