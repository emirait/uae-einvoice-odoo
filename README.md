# UAE E-Invoicing for Odoo (PINT AE)

A free Odoo module by [EmiraIT](https://www.emirait.com/e-invoicing/erp/odoo?utm_source=github&utm_medium=readme&utm_campaign=odoo-module).
It sends customer invoices and credit notes as **UAE e-invoices** in the Peppol **PINT AE** format, exchanged through
an accredited service provider. It shows each e-invoice's status on the invoice and brings the e-invoices you receive
into Odoo as draft vendor bills.

![UAE e-invoicing for Odoo](emirait_uae_einvoice/static/description/banner.png)

| | |
|---|---|
| Odoo | 17.0 (this branch): Community and Enterprise, self-hosted or Odoo.sh. Branches 16.0, 18.0, 19.0 hold the other versions. |
| Module | `emirait_uae_einvoice` |
| License | LGPL-3 |
| Needs | An EmiraIT API key: **[get one here](https://www.emirait.com/e-invoicing/integration-request?utm_source=github&utm_medium=readme&utm_campaign=api-key)** (a sandbox to test, then a plan to go live) |

## Features

- **Send** posted customer invoices and credit notes: one at a time, from the list (*Action > Send UAE e-invoice*),
  or automatically when they are posted.
- **Check** an invoice for free before sending. Missing fields are listed by name.
- **Status** on every invoice: submitted, accepted, rejected with the reasons, and a link to the e-invoice PDF.
  The status is updated every 15 minutes.
- **Receive** e-invoices addressed to your TRN as draft vendor bills, with the original document attached. They are
  checked every hour.
- **Tax mapping:** set each tax's UAE VAT category (standard, zero rated, exempt or out of scope) and, for exempt
  taxes, the article of the VAT law that exempts the supply.
- **Credit notes** state their UAE reason (cancelled, returned, price changed, tax error, volume discount).
- **Several companies** in one database, each with its own API key and settings, including the companies of a
  **UAE VAT group** that share one TRN (see below).

The UAE rules (the 10-digit Peppol address, emirate codes, tax subtotals, rounding) are applied by the EmiraIT API,
so they stay current without updating this module.

## Try it

A live demo with sample data is at **[odoo.emirait-app.com](https://odoo.emirait-app.com)**. The user name, password and
test steps are on its login page. It uses the sandbox and is reset every night.

## Install

1. Download the [latest release](../../releases/latest) and unzip `emirait_uae_einvoice` into your addons path. Or
   clone this repository, branch `17.0`.
2. Restart Odoo, update the apps list and install **UAE E-Invoicing (PINT AE)**.
3. In *Settings > Invoicing > UAE E-Invoicing (EmiraIT)*, paste your API key and click **Test connection**.
4. Make sure the company's **Tax ID** is its 15-digit TRN and that its street, city and **State** (the emirate) are
   filled in. Then click **Register company TRN**.
5. Optional: on each tax (*Invoicing > Configuration > Taxes*), set the **UAE VAT category**. Exempt and
   out-of-scope taxes also need a reason: an exemption code (financial services, residential building, bare land or
   local passenger transport) for exempt taxes, a short text for out-of-scope ones.
6. Open a posted invoice to a business customer that has a TRN and an address with its emirate, and click
   **Send UAE e-invoice**. On a credit note, first choose its **Credit reason (UAE)**: the default is a price change.

Sandbox keys (`eim_test_…`) send nothing real: use them to test. Live keys (`eim_live_…`) send real e-invoices.

## Several companies and VAT groups

Each company has its own API key, automatic sending and TRN registration: switch to the company, then set them in
*Settings > Invoicing*. When several companies are members of one **UAE VAT group**, they all have the group's TRN as
their Tax ID:

- Use API keys of **one EmiraIT account** for all of them: a TRN belongs to one account. Click **Register company
  TRN** in the first company; the others then show it as registered.
- Give each company **its own invoice numbers**, for example a different short code on each sales journal. Two
  e-invoices with the same TRN and number look like one invoice sent twice, so the module does not send an invoice
  whose number another company of the group already sent.
- A received e-invoice is addressed to the group's TRN. It becomes one draft bill, in the company it names by trade
  licence number (the company's **Company Registry**) or by name. Tick **Receives the VAT group's e-invoices** on
  one company: e-invoices that name none of them go there, with a note on the bill.
- Invoices between companies of the group (a customer with the group's own TRN) are not sent as e-invoices.

## Need help?

EmiraIT can install, configure and support the module for you, including adapting it to your customisations:
[talk to us](https://www.emirait.com/e-invoicing/integration-request?utm_source=github&utm_medium=readme&utm_campaign=support)
or write to sales@emirait.com.

## Development

```bash
# Odoo tests (API mocked)
odoo-bin -d test_db -i emirait_uae_einvoice --test-tags /emirait_uae_einvoice --stop-after-init
# The API client alone, without Odoo
python -m unittest discover -s emirait_uae_einvoice/tests -p "test_emirait_api.py"
```

API reference: <https://www.emirait.com/e-invoicing/api-integration/docs>. To point the module at another server, set the system
parameter `emirait_uae_einvoice.base_url`.

---

Odoo is a trademark of Odoo S.A. EmiraIT is an independent integrator, not affiliated with or endorsed by Odoo S.A.
