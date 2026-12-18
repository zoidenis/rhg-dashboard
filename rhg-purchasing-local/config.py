"""Loads settings from the .env file next to this script (no extra packages needed)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env():
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


_load_env()


def get(key, default=None):
    return os.environ.get(key, default)


BC_BASE_URL = get("BC_BASE_URL", "http://92.205.182.52:8348/RHG/ODataV4").rstrip("/")
BC_USERNAME = get("BC_USERNAME", "")
BC_PASSWORD = get("BC_PASSWORD", "")          # web service access key (Basic) or Windows password (NTLM)
BC_AUTH_MODE = get("BC_AUTH_MODE", "basic").lower()   # basic | ntlm
BC_COMPANY = get("BC_COMPANY", "SALT")
BC_ENTITY = get("BC_ENTITY", "ValueEntries")
BC_VENDOR_ENTITY = get("BC_VENDOR_ENTITY", "VendorLedgerEntries")
BC_PO_ENTITY = get("BC_PO_ENTITY", "PurchaseOrderList")
# Purchase Order card (page 50) with its lines part: read when the list above answers with no rows, and for the
# purchaser performance (amounts, received, invoiced and expected dates per line). Blank disables.
BC_PO_CARD_ENTITY = get("BC_PO_CARD_ENTITY", "PurchaseOrder")
BC_PO_LINES_PART = get("BC_PO_LINES_PART", "PurchaseOrderPurchLines")
BC_VAT_SETUP_ENTITY = get("BC_VAT_SETUP_ENTITY", "VATPostingSetup")
# Vendor Card (page 26): the Purchaser Code of each supplier, and its balance
BC_VENDOR_CARD_ENTITY = get("BC_VENDOR_CARD_ENTITY", "VendorCard")
# Requisition Worksheet published as a web service (see README); blank disables the feature
BC_REQ_ENTITY = get("BC_REQ_ENTITY", "RequisitionLines")
BC_LINE_ENTITY = get("BC_LINE_ENTITY", "PurchaseLineBI")
BC_BUDGET_ENTITY = get("BC_BUDGET_ENTITY", "G_LBudgetEntries")
BC_GL_ENTITY = get("BC_GL_ENTITY", "G_LEntries")
# Purchase price list published as a web service (Purchase Prices / Price List Lines); blank disables the check
# Contracted purchase prices. Newer Business Central keeps them in price lists, so the
# app tries each of these service names in turn and uses the first that returns rows.
BC_PRICE_ENTITY = get("BC_PRICE_ENTITY", "PurchasePrices")
BC_PRICE_ENTITIES = [e.strip() for e in get(
    "BC_PRICE_ENTITIES", "PriceListLines,PurchasePrices").split(",") if e.strip()]
# the price list card (page 7016): its "Price Includes VAT" decides whether its prices are taken back to excluding VAT
BC_PRICE_HEADER_ENTITY = get("BC_PRICE_HEADER_ENTITY", "PurchasePriceList")
# price lists whose prices include VAT although their card in BC does not say so ("company|code", separated by ";"):
# RKS P00001 holds the prices with VAT 18% (Geri, 2026-11-10). Ticking "Price Includes VAT" on the card in BC does the
# same, and then the entry here is no longer needed.
BC_PRICE_LISTS_INCL_VAT = {tuple(x.split("|", 1)) for x in get(
    "BC_PRICE_LISTS_INCL_VAT", "RKS Revo Hospitality Group|P00001").split(";") if "|" in x}
BC_ITEMS_ENTITY = get("BC_ITEMS_ENTITY", "PbItems")
BC_ILE_ENTITY = get("BC_ILE_ENTITY", "ItemLedgerEntries")
BC_LOCATIONS_ENTITY = get("BC_LOCATIONS_ENTITY", "NavLocations")
# Stockkeeping Unit List (page 5701) published as a web service; blank disables the checks
BC_SKU_ENTITY = get("BC_SKU_ENTITY", "StockkeepingUnits")
# Posted purchase invoices and their lines: the only place BC publishes the order
# number behind an invoice, which is what proves a purchase had an order first.
BC_PINV_ENTITY = get("BC_PINV_ENTITY", "PostedPurchaseInvoices")
BC_PINV_LINE_ENTITY = get("BC_PINV_LINE_ENTITY", "PostedPurchaseInvoiceLines")
# posted purchase credit memos (pages 147 and 530, published 9 Nov 2026) and the exchange rates (page 483)
BC_PCR_ENTITY = get("BC_PCR_ENTITY", "PostedPurchaseCrMemos")
BC_PCR_LINE_ENTITY = get("BC_PCR_LINE_ENTITY", "PostedPurchaseCrMemoLines")
BC_FX_ENTITY = get("BC_FX_ENTITY", "CurrencyExchangeRates")
FINANCE_URL = get("FINANCE_URL", "http://finance:8766")
BC_ACCOUNTS_ENTITY = get("BC_ACCOUNTS_ENTITY", "Chart_of_Accounts")
BC_GL_ENTITY = get("BC_GL_ENTITY", "G_LEntries")
BC_PURCHASE_SOURCE_CODE = get("BC_PURCHASE_SOURCE_CODE", "PURCHASES")
# Standard page 117 "Item Registers" published as a web service; gives the user who posted each document
BC_REGISTER_ENTITY = get("BC_REGISTER_ENTITY", "ItemRegisters")
BC_PURCHASE_FILTER = get("BC_PURCHASE_FILTER", "Item_Ledger_Entry_Type eq 'Purchase'")
BC_TIMEOUT = int(get("BC_TIMEOUT", "180"))
BC_VERIFY_SSL = get("BC_VERIFY_SSL", "true").lower() != "false"

# Background warm-up: reads the current and previous month before anyone asks, so the
# first person in the morning does not wait for them. "" disables it.
WARM_AT = get("WARM_AT", "05:00")
WARM_ON_START = get("WARM_ON_START", "true").lower() != "false"
# Serve the figures already held while the new ones are being read, instead of making
# the screen wait. The screen says when what it shows is being refreshed.
SERVE_WHILE_REFRESHING = get("SERVE_WHILE_REFRESHING", "true").lower() != "false"

APP_HOST = get("APP_HOST", "127.0.0.1")      # 0.0.0.0 to share on the office network
APP_PORT = int(get("APP_PORT", "8765"))
REFRESH_SECONDS = int(get("REFRESH_SECONDS", "30"))
# a long period (a year to date) is built again only when Business Central has new ledger entries for it, or at the
# latest after this many seconds (its open orders, requisitions and prices); a short period still every REFRESH_SECONDS
HEAVY_REBUILD_SECONDS = int(get("HEAVY_REBUILD_SECONDS", "600"))

# Thresholds used to decide what counts as a price mover / exception (ALL, ex-VAT).
# Service-level thresholds used by the exceptions engine live in data/settings.json
# and are editable from the Settings page.
MIN_SPEND_FOR_MOVER = float(get("MIN_SPEND_FOR_MOVER", "5000"))
MIN_PCT_FOR_MOVER = float(get("MIN_PCT_FOR_MOVER", "3"))
PRICE_ALERT_PCT = float(get("PRICE_ALERT_PCT", "25"))
EXCEPTION_SPEND = float(get("EXCEPTION_SPEND", "100000"))

# Count received-but-not-yet-invoiced goods at their expected cost (recommended for a live view)
INCLUDE_EXPECTED_COST = get("INCLUDE_EXPECTED_COST", "true").lower() != "false"
LOCATION_SPREAD_PCT = float(get("LOCATION_SPREAD_PCT", "20"))

LATE_POSTING_DAYS = int(get("LATE_POSTING_DAYS", "7"))

# ---- Email notices (Settings → Email notifications decides who gets what, and when) ----
# Microsoft 365: SMTP_HOST=smtp.office365.com, SMTP_PORT=587, SMTP_SECURITY=starttls, and a
# mailbox with "Authenticated SMTP" turned on. SMTP_FROM must be that mailbox (or one it may send as).
SMTP_HOST = get("SMTP_HOST", "")
SMTP_SECURITY = get("SMTP_SECURITY", "starttls").lower()          # starttls | ssl | none
SMTP_PORT = int(get("SMTP_PORT", "465" if SMTP_SECURITY == "ssl" else "587"))
SMTP_USER = get("SMTP_USER", "")
SMTP_PASSWORD = get("SMTP_PASSWORD", "")
SMTP_FROM = get("SMTP_FROM", SMTP_USER)
# Microsoft Graph (OAuth) in place of SMTP AUTH, which Microsoft turns off by default at the end of December 2026.
# Set the tenant and the app registration; the certificate (private key + certificate, PEM or .pfx) stays on the
# server. MAIL_TRANSPORT: graph | smtp; blank means Graph once GRAPH_TENANT_ID and GRAPH_CLIENT_ID are set.
# The From address in Settings is the mailbox Graph sends from.
MAIL_TRANSPORT = get("MAIL_TRANSPORT", "")
GRAPH_TENANT_ID = get("GRAPH_TENANT_ID", "")
GRAPH_CLIENT_ID = get("GRAPH_CLIENT_ID", "")
GRAPH_CERT_PATH = get("GRAPH_CERT_PATH", "")
GRAPH_CERT_PASSWORD = get("GRAPH_CERT_PASSWORD", "")
# RHG Home on SharePoint, read with the same app (Sites.Selected, "read" granted on this one site): its navigation
# register is shown in the Control center (sharepoint.py).
SP_HOME_SITE = get("SP_HOME_SITE", "revoal.sharepoint.com:/sites/RHG-Home")
SP_NAV_LIST = get("SP_NAV_LIST", "Regjistri Navigimit RHG")
# Contracts and policies: each file's columns (never its content), "read" granted on these two sites only
SP_CONTRACTS_SITE = get("SP_CONTRACTS_SITE", "revoal.sharepoint.com:/sites/RHG-KONTRATA")
SP_POLICIES_SITE = get("SP_POLICIES_SITE", "revoal.sharepoint.com:/sites/RHG-Politika")
# Address the emails link to, so a reader lands on the right screen
PUBLIC_URL = get("PUBLIC_URL", "https://dashboard.rhg.al")
