# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
{
    "name": "UAE E-Invoicing (PINT AE) by EmiraIT",
    "version": "18.0.1.0.1",
    "summary": "Send customer invoices and credit notes as UAE e-invoices (Peppol PINT AE) and receive supplier "
               "e-invoices as draft bills, through the EmiraIT e-invoicing API.",
    "description": "Sends posted customer invoices and credit notes as UAE e-invoices (Peppol PINT AE) through "
                   "the EmiraIT e-invoicing API, shows their status and PDF on each invoice, and imports received "
                   "e-invoices as draft vendor bills. Needs an EmiraIT API key: https://www.emirait.com/e-invoicing/erp/odoo",
    "author": "EmiraIT",
    "website": "https://www.emirait.com/e-invoicing/erp/odoo",
    "support": "sales@emirait.com",
    "category": "Accounting/Localizations/EDI",
    "license": "LGPL-3",
    "depends": ["account"],
    "data": [
        "data/ir_cron.xml",
        "views/account_move_views.xml",
        "views/account_tax_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "images": ["static/description/banner.png"],
    "installable": True,
    "application": False,
}
