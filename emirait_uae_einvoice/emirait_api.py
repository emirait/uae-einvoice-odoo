# Part of EmiraIT UAE E-Invoicing. See LICENSE file for full copyright and licensing details.
"""
The EmiraIT e-invoicing API client and the helpers that do not need Odoo.

Kept free of Odoo imports so it can be tested on its own (tests/test_emirait_api.py) and shared with the other
EmiraIT ERP modules. The API is described at https://www.emirait.com/e-invoicing/api-integration/docs; this module only uses:

    GET  /v1/account                      test the key
    GET  /v1/vats/{trn}, POST /v1/vats    register the company's TRN
    POST /v1/invoices/simple[/validate]   send / validate an invoice (the gateway builds the PINT AE XML)
    GET  /v1/invoices/{uuid}              status, PDF and compliance links
    GET  /v1/invoices?direction=in        e-invoices received by the company
    GET  /v1/received/{uuid}              content of a received e-invoice
"""
import hashlib
import json
import re

import requests

BASE_URL = "https://einvoice-api.emirait-app.com"
MODULE_VERSION = "1.2.0"
TIMEOUT = 30

GET_KEY_URL = ("https://www.emirait.com/e-invoicing/integration-request"
               "?utm_source=odoo-module&utm_medium=erp-module&utm_campaign=api-key")

# Statuses of a sent document (GET /v1/invoices/{uuid}). Anything else is still in progress.
FINAL_STATUSES = ("success", "failed", "rejected", "error")

# Answers that mean "try again later": the invoice is left for the next cron run.
RETRYABLE_CODES = ("NETWORK_ERROR", "IN_PROGRESS", "RATE_LIMITED", "UPSTREAM_RATE_LIMITED", "UPSTREAM_UNAVAILABLE", "MAINTENANCE")

_PLAIN_MESSAGES = {
    "UNAUTHENTICATED": "The EmiraIT API key is not valid. Check it in Settings, or get one from EmiraIT.",
    "INVALID_API_KEY": "The EmiraIT API key is not valid. Check it in Settings, or get one from EmiraIT.",
    "SUBSCRIPTION_REQUIRED": "Your EmiraIT account is in sandbox. Contact EmiraIT to go live.",
    "SANDBOX_CLOSED": "Your EmiraIT account is live now: use your live API key instead of the sandbox key.",
    "SUBSCRIPTION_INACTIVE": "Your EmiraIT plan needs attention. Contact EmiraIT.",
    "CREDITS_EXHAUSTED": "Your EmiraIT plan has no documents left. Contact EmiraIT.",
    "VAT_LIMIT_REACHED": "This company's e-invoice limit is reached. Contact EmiraIT.",
    "VAT_NOT_ALLOWED": "This company's TRN is not registered with EmiraIT. Use Register company TRN in Settings.",
    "TRN_NOT_FOUND": "The invoice has no valid 15-digit company TRN. Set the company's Tax ID.",
    "ACCOUNT_SUSPENDED": "Your EmiraIT account is suspended. Contact EmiraIT.",
}


class EmiraitResponse:
    """One API answer: the HTTP status and the {ok, code, message, data} envelope."""

    def __init__(self, status, ok, code, message, data=None):
        self.status = status
        self.ok = ok
        self.code = code
        self.message = message
        self.data = data if isinstance(data, dict) else {}

    @property
    def retryable(self):
        return self.code in RETRYABLE_CODES or self.status == 429 or self.status >= 500

    def errors(self):
        """Every problem the API listed, as lines a bookkeeper can act on."""
        lines = []
        for field, messages in (self.data.get("errors") or {}).items():
            for text in messages if isinstance(messages, list) else [messages]:
                lines.append("%s: %s" % (field, text))
        for result in self.data.get("validation_results") or []:
            if isinstance(result, dict) and result.get("text"):
                lines.append(result["text"])
        return lines

    def explain(self):
        """The message to show: a plain one for account problems, else the API's own message and listed errors."""
        if self.ok:
            return self.message
        plain = _PLAIN_MESSAGES.get(self.code)
        if plain:
            return plain
        return "\n".join([self.message] + self.errors())


class EmiraitClient:
    def __init__(self, api_key, base_url=None, erp_version="", session=None):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.user_agent = "EmiraIT-Odoo/%s (Odoo %s)" % (MODULE_VERSION, erp_version or "?")
        self.session = session or requests

    @property
    def environment(self):
        if self.api_key.startswith("eim_live_"):
            return "live"
        if self.api_key.startswith("eim_test_"):
            return "sandbox"
        return None

    def request(self, method, path, body=None, params=None, headers=None):
        all_headers = {
            "Authorization": "Bearer %s" % self.api_key,
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        if body is not None:
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        try:
            res = self.session.request(
                method, self.base_url + path, params=params, headers=all_headers, timeout=TIMEOUT,
                data=json.dumps(body) if body is not None else None,
            )
        except requests.RequestException as e:
            return EmiraitResponse(0, False, "NETWORK_ERROR", "EmiraIT could not be reached: %s" % e)
        try:
            envelope = res.json()
        except ValueError:
            return EmiraitResponse(res.status_code, False, "BAD_RESPONSE",
                                   "Unexpected answer from EmiraIT (HTTP %s)." % res.status_code)
        if not isinstance(envelope, dict):
            envelope = {}
        return EmiraitResponse(res.status_code, bool(envelope.get("ok")), envelope.get("code") or "UNKNOWN",
                               envelope.get("message") or "", envelope.get("data"))

    def account(self):
        return self.request("GET", "/v1/account")

    def vat(self, trn):
        return self.request("GET", "/v1/vats/%s" % trn)

    def register_vat(self, fields):
        return self.request("POST", "/v1/vats", body=fields)

    def validate(self, invoice):
        return self.request("POST", "/v1/invoices/simple/validate", body=invoice)

    def send(self, invoice, idempotency_key):
        return self.request("POST", "/v1/invoices/simple", body=invoice, headers={"Idempotency-Key": idempotency_key})

    def status(self, uuid):
        return self.request("GET", "/v1/invoices/%s" % uuid)

    def received_list(self, per_page=50):
        return self.request("GET", "/v1/invoices", params={"direction": "in", "per_page": per_page})

    def received(self, uuid):
        return self.request("GET", "/v1/received/%s" % uuid)


# Why an exempt (E) supply is exempt (IBT-186): UAE VAT Decree-Law Article 46(1)-(4).
EXEMPTION_CODES = [
    ("DL8.46.1", "Financial services (Art. 46.1)"),
    ("DL8.46.2", "Residential building, lease or sale (Art. 46.2)"),
    ("DL8.46.3", "Bare land (Art. 46.3)"),
    ("DL8.46.4", "Local passenger transport (Art. 46.4)"),
]

# Why a credit note is issued (BTAE-03): Decree-Law Article 61(1)(a)-(e), or a volume discount.
CREDIT_REASONS = [
    ("DL8.61.1.A", "Supply cancelled"),
    ("DL8.61.1.B", "Tax treatment changed"),
    ("DL8.61.1.C", "Price or consideration changed"),
    ("DL8.61.1.D", "Goods or services returned"),
    ("DL8.61.1.E", "Tax charged in error"),
    ("VD", "Volume discount (no single invoice)"),
]
DEFAULT_CREDIT_REASON = "DL8.61.1.C"

def trn_of(value):
    """The 15-digit TRN in a tax id as people type it ("AE 100-123-456-700-003"), or None. UAE TRNs start with 1: a
    Saudi VAT number has 15 digits too, but starts and ends with 3."""
    digits = re.sub(r"\D", "", value or "")
    return digits if len(digits) == 15 and digits[0] == "1" else None


def idempotency_key(database_uuid, record_id, invoice):
    """One key per version of an invoice: a retry of the same content repeats it, a corrected invoice does not."""
    digest = hashlib.sha1(json.dumps(invoice, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return "odoo-%s-%s-%s" % ((database_uuid or "db")[:8], record_id, digest)


# Odoo units of measure to UN/ECE Recommendation 20 codes, by the unit's name (lower case).
_UNIT_CODES = {
    "units": "C62", "unit": "C62", "unit(s)": "C62", "each": "C62",
    "pcs": "H87", "piece": "H87", "pieces": "H87",
    "dozens": "DZN", "dozen": "DZN",
    "kg": "KGM", "g": "GRM", "t": "TNE", "lb": "LBR", "lbs": "LBR", "oz": "ONZ",
    "l": "LTR", "litre": "LTR", "liter": "LTR", "ml": "MLT", "m³": "MTQ", "m3": "MTQ",
    "m": "MTR", "cm": "CMT", "mm": "MMT", "km": "KMT", "ft": "FOT", "in": "INH",
    "m²": "MTK", "m2": "MTK",
    "hours": "HUR", "hour": "HUR", "days": "DAY", "day": "DAY",
}


def unit_code(uom_name):
    return _UNIT_CODES.get((uom_name or "").strip().lower(), "C62")


def tax_category(percent, configured=None):
    """The UAE VAT category for a tax: the one set on the tax, else S above 0% and Z at 0%."""
    if configured in ("S", "Z", "E", "O"):
        return configured
    return "S" if (percent or 0) > 0 else "Z"
