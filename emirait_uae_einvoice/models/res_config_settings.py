# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
from odoo import _, fields, models

from ..emirait_api import GET_KEY_URL, trn_of


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    emirait_api_key = fields.Char(related="company_id.emirait_api_key", readonly=False)
    emirait_auto_send = fields.Boolean(related="company_id.emirait_auto_send", readonly=False)
    emirait_receive_default = fields.Boolean(related="company_id.emirait_receive_default", readonly=False)

    def _emirait_notify(self, response_or_text, ok=None, title=None):
        text = response_or_text if isinstance(response_or_text, str) else response_or_text.explain()
        if ok is None:
            ok = not isinstance(response_or_text, str) and response_or_text.ok
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": title or _("UAE E-Invoicing"),
                "message": text,
                "type": "success" if ok else "danger",
                "sticky": not ok,
            },
        }

    def action_emirait_test_connection(self):
        self.ensure_one()
        client = self.company_id._emirait_client(self.emirait_api_key or "")
        if not client.environment:
            return self._emirait_notify(_("Enter an EmiraIT API key (eim_test_… or eim_live_…). Get one at %s", GET_KEY_URL), ok=False)
        res = client.account()
        if res.ok:
            env = _("Live") if client.environment == "live" else _("Sandbox")
            return self._emirait_notify(_("Connected to EmiraIT (%s).", env), ok=True)
        return self._emirait_notify(res)

    def action_emirait_register_trn(self):
        """Registers the company's TRN with EmiraIT, so its invoices can be sent and its received e-invoices read."""
        self.ensure_one()
        company = self.company_id
        client = company._emirait_client(self.emirait_api_key or "")
        trn = trn_of(company.vat)
        if not trn:
            return self._emirait_notify(_("Set the company's Tax ID to its 15-digit TRN first."), ok=False)

        existing = client.vat(trn)
        if existing.ok:
            status = existing.data.get("status") or "?"
            return self._emirait_notify(_("TRN %(trn)s is registered with EmiraIT (status: %(status)s).", trn=trn, status=status),
                                        ok=status == "active")
        if existing.status != 404:
            return self._emirait_notify(existing)

        res = client.register_vat({
            "trn": trn,
            "tin": trn[:10],
            "company_name": company.name,
            "company_street": company.street or "",
            "company_city": company.city or "",
            "company_state": company.state_id.name or "",
            "company_zip": company.zip or "",
        })
        return self._emirait_notify(res)
