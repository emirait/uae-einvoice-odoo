# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
from odoo import fields, models

from ..emirait_api import EXEMPTION_CODES


class AccountTax(models.Model):
    _inherit = "account.tax"

    emirait_category = fields.Selection(
        [("S", "Standard rated (S)"), ("Z", "Zero rated (Z)"), ("E", "Exempt (E)"), ("O", "Out of scope (O)")],
        string="UAE VAT category",
        help="The category this tax has on UAE e-invoices. When empty: standard rated above 0%, zero rated at 0%.",
    )
    emirait_exemption_code = fields.Selection(
        EXEMPTION_CODES,
        string="UAE exemption code",
        help="Required on e-invoices for exempt (E) taxes: the article of the VAT Decree-Law that exempts the supply.",
    )
    emirait_exemption_reason = fields.Char(
        string="UAE exemption reason",
        help="Required on e-invoices for out-of-scope (O) taxes, e.g. 'Disbursement'. Optional for exempt (E) taxes.",
    )
