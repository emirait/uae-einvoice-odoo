# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
{
    "name": "UAE E-Invoicing (PINT AE)",
    "version": "18.0.1.1.0",
    "summary": "Send customer invoices and credit notes as UAE e-invoices (Peppol PINT AE) and receive supplier "
               "e-invoices as draft bills, through the EmiraIT e-invoicing API.",
    "description": "Sends posted customer invoices and credit notes as UAE e-invoices (Peppol PINT AE) through "
                   "the EmiraIT e-invoicing API, shows their status and PDF on each invoice, and imports received "
                   "e-invoices as draft vendor bills. The e-invoicing service is external: an EmiraIT account and API "
                   "key are needed, and the data of each e-invoice is sent to that service.",
    "author": "EmiraIT",
    "website": "https://www.emirait.com/e-invoicing/erp/odoo",
    "support": "sales@emirait.com",
    "live_test_url": "https://odoo.emirait-app.com",
    "category": "Accounting/Localizations/EDI",
    "license": "LGPL-3",
    "depends": ["account"],
    "data": [
        "data/ir_cron.xml",
        "views/account_move_views.xml",
        "views/account_tax_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "images": ["static/description/banner.png", "static/description/invoice_screenshot.png"],
    "installable": True,
    "application": False,
}
