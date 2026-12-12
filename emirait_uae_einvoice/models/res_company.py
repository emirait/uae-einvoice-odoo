# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
from odoo import fields, models, release

from ..emirait_api import EmiraitClient


class ResCompany(models.Model):
    _inherit = "res.company"

    emirait_api_key = fields.Char(string="EmiraIT API key", groups="base.group_system", copy=False)
    emirait_auto_send = fields.Boolean(
        string="Send e-invoices automatically",
        help="Send customer invoices and credit notes as UAE e-invoices when they are posted.",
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
