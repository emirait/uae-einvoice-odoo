# Changelog

## 17.0.1.1.1

- First version for Odoo 17, with the features of 18.0.1.1.1.
- A customer's Peppol address under the UAE scheme (0235) is sent as the 10-digit TIN, also when Odoo holds the whole TRN.
- The store summary lists the usual ways of searching for UAE e-invoicing (UAE e invoice, UAE einvoicing, UAE Peppol, UAE tax invoice and others), so the module is found by them.

## 18.0.1.1.0

- The PDF and compliance links are asked for again each time they are opened, because they expire.
- An invoice that EmiraIT is still processing is retried, not marked rejected.
- A 15-digit tax ID is read as a UAE TRN only when it starts with 1, so a Saudi VAT number no longer is.
- The settings say which data goes to the EmiraIT service, with a link to the privacy policy.
- The module is now called "UAE E-Invoicing (PINT AE)" and links to a live demo.

## 18.0.1.0.1

- The e-invoice PDF and compliance links show as "Open the PDF" and "Open the compliance record".
- The UAE VAT category and exemption fields are on the main tax form, next to Tax Type, not under Advanced Options.
- The status message in the chatter no longer repeats "Accepted".

## 18.0.1.0.0

First release:
- send customer invoices and credit notes through the EmiraIT simple invoice API;
- check an invoice for free before sending;
- status, messages and the PDF link on the invoice;
- received e-invoices become draft vendor bills;
- UAE VAT category, exemption code and reason on taxes;
- the UAE reason on credit notes.
