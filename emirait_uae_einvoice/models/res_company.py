# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
from odoo import fields, models, release

from ..emirait_api import EmiraitClient, trn_of


class ResCompany(models.Model):
    _inherit = "res.company"

    emirait_api_key = fields.Char(string="EmiraIT API key", groups="base.group_system", copy=False)
    emirait_auto_send = fields.Boolean(
        string="Send e-invoices automatically",
        help="Send customer invoices and credit notes as UAE e-invoices when they are posted.",
    )
    emirait_receive_default = fields.Boolean(
        string="Receives the VAT group's e-invoices",
        help="For companies that share one TRN (a UAE VAT group). A received e-invoice goes to the company it names, "
             "by trade licence number or name. One that names none of them goes to this company.",
    )

    def _emirait_client(self, api_key=None):
        self.ensure_one()
        base_url = self.env["ir.config_parameter"].sudo().get_param("emirait_uae_einvoice.base_url")
        key = api_key if api_key is not None else self.sudo().emirait_api_key
        return EmiraitClient(key, base_url=base_url, erp_version=release.version)

    def _emirait_ready(self):
        """Has a key: the company takes part in e-invoicing."""
        self.ensure_one()
        return bool(self.sudo().emirait_api_key)

    def _emirait_trn_group(self):
        """The companies with this company's TRN: the members of its UAE VAT group, or this company alone."""
        self.ensure_one()
        trn = trn_of(self.vat)
        if not trn:
            return self
        return self.sudo().search([("vat", "!=", False)]).filtered(lambda c: trn_of(c.vat) == trn)
