# Architecture Decisions

## Status legend

- **Observed**: confirmed from the current workspace.
- **Approved**: authorized target architecture; implementation remains subject to the stated safeguards.

## Decision record ? 2026-12-01

The architecture decisions below are approved. No schema, fixture, migration, DocType, database, site or Bench creation has occurred as part of this decision record.

The existing PostgreSQL site `site-pharma.localhost`, its data, and the existing Bench must be preserved. They must not be deleted, migrated, overwritten, reinstalled or otherwise modified automatically.

## ADR-001 ? Target platform

- **Status:** Approved
- **Observed:** The current Bench is Frappe/ERPNext `version-16`; Frappe is `16.52.0` and ERPNext source is `16.51.1`. The existing site does not have ERPNext installed.
- **Decision:** Use the existing Frappe v16 and ERPNext `version-16` baseline. Do not upgrade or change versions during demo implementation.
- **Pinned commits:** Frappe `4515014c87ece6cb20ee91d2cfb121c5cbd1ff4a`; ERPNext `5af6561f5aa48104559692fb4fd82f2580e8d338`.

## ADR-002 ? Database and target site

- **Status:** Approved with conditions
- **Observed:** `site-pharma.localhost` uses PostgreSQL. The plan recommends MariaDB unless a PostgreSQL spike has passed. No such spike evidence is present, and ERPNext is not installed on this site.
- **Decision:** Use MariaDB 11.8 for a new ERPNext v16 demo site named `pharma.localhost`, with Frappe, ERPNext and `pharma_supply_chain` installed.
- **Conditions:** Do not implement ERPNext v16 on PostgreSQL. First verify that mixed MariaDB/PostgreSQL sites are supported in one Bench. If that is not verified, create an isolated MariaDB-based Bench/Compose stack for this demo. The existing PostgreSQL site is out of scope for any automated change.

## ADR-003 ? ERPNext application dependency

- **Status:** Approved
- **Observed:** The custom app is installed without ERPNext and does not set `required_apps`.
- **Decision:** Declare `required_apps = ["erpnext"]` in `pharma_supply_chain/hooks.py`. Reuse standard ERPNext DocTypes and transactions wherever possible. Do not modify Frappe or ERPNext core.

## ADR-004 ? Standard sales flow

- **Status:** Approved
- **Decision:** Use Sales Invoice with Update Stock as the sole primary demo selling flow. It must support Item, Warehouse and Batch selection, and tests must verify stock and accounting effects after submission.
- **Excluded:** POS Closing Entry and advanced POS features.

## ADR-005 ? Quarantine and expiry alert defaults

- **Status:** Approved with conditions
- **Decision:** Create a dedicated Quarantine Warehouse. Release is permitted only after workflow approval and a Stock Entry Material Transfer. Pharmacy Settings will have a configurable expiry-alert threshold with default 90 days.
- **Required implementation controls:** Server-side validation must prevent sale of expired, quarantined or recalled batches; automated tests must prove each restriction.

## Non-decisions / explicit exclusions

E-invoice, external government/payment integrations, customer portal, and production HA/DR are out of scope for this demo.

## AI Prescription Scan (implemented, hardened Mock-first)

OCR/LLM medication-interaction automation is implemented via the AI Prescription Scan
(`pharma_supply_chain/api/prescription_ai.py`), contrary to the earlier exclusion above.
It runs in **Mock Fallback** mode by default when `gemini_api_key` is unset (no image is
sent to a third party). Both the `/pharma` portal and Frappe Desk render an explicit
warning banner whenever Mock Fallback is active so the pharmacist is never silently misled.
Set `gemini_api_key` (`bench --site pharma.localhost set-config gemini_api_key "<key>"`)
to enable Gemini Live mode, in which the prescription image is sent to Google's
Generative Language API.

Hardened safeguards implemented across the AI Scan pipeline (`#1`–`#12`):
- **Fail-closed matching (AI-01):** Unmatched drugs remain blank (`matched_item = None`) and block `create_sales_invoice_from_scan` until matched or removed.
- **Server ETC gate (AI-03):** `assert_prescription_allowed` blocks ETC sales on POS, Sales Invoice, and AI Scan without an unused `Verified` Prescription.
- **Single source of truth (AI-04):** Once a `Prescription` is created from a scan, scan items are locked; edits go through `update_prescription_items`, and `create_sales_invoice_from_scan` bills strictly from `Prescription.items`.
- **Serial & Batch+Serial support (AI-05):** `_find_available_serials` and `Prescription Scan Item.serial_no` suggest active serials, reject fractional quantities on serial items, and validate active availability in the sales warehouse before invoice insertion.
- **FEFO minus reserved stock (AI-06):** `_find_fefo_batch` and `_get_reserved_qty` compute sellable stock excluding reserved quantities.
- **Mandatory Customer (AI-07):** Silent fallback to a random customer is removed; valid enabled `Customer` selection is enforced on scan/POS/invoice.
- **Invoice Draft lifecycle (AI-10):** `create_sales_invoice_from_scan` sets `scan_status = "Invoice Draft"` (`docstatus = 0`), transitions to `"Invoiced"` only upon `Sales Invoice` submit (`docstatus = 1`) unless `Pharmacy Settings.auto_submit_scan_invoice` is enabled, supports `unlink_scan_draft_invoice`, and excludes drafts from `ai_invoiced_count`.
- **Private image security (AI-11):** Prescription images are stored under `/private/files/` and guarded against path traversal.

See `pharma_supply_chain/tests/test_prescription_ai.py` and `pharma_supply_chain/tests/test_sales_flows.py`.

How it works since AI-02/AI-08: Gemini only does OCR — it returns raw text and raw
drug rows, never a catalog, so prompt size does not depend on catalog size. Matching
runs server-side afterwards as a bounded DB search (`_search_items` / `_match_unique`):
an exact item code, then an exact item name, then a unique LIKE search; ambiguous or
missing matches stay blank (fail closed, AI-01). Live Gemini calls run in a background
job (`frappe.enqueue`, queue `long`): `scan_prescription` returns immediately with
`scan_status = "Processing"` and the UI polls until the scan is `Scanned` or `Failed`.
The call retries transient 429/5xx errors (3 attempts, exponential backoff), is rate
limited to 30 live scans/hour/user, rejects images over 5 MB, and downscales large
images to 1600px before upload. A live-AI failure marks the scan `Failed` with a
visible `ai_scan_error` instead of silently falling back to mock data; mock is only
used when no API key (or no image) is present. Settings (`gemini_model`,
`gemini_timeout_seconds`, `gemini_max_image_mb`, `gemini_max_retries`,
`gemini_scans_per_hour`) come from site config, then env, then defaults.

## Implementation gate

Before creating the target Bench/site, report system dependencies, MariaDB availability/version, port conflicts, disk space, exact commands and their expected changes. Do not create DocTypes, fixtures or migrations until the isolated target Bench and `pharma.localhost` are verified.

Each implementation phase must report exact versions, commits, database engine, site name and test results. A feature is not complete until its test evidence is recorded.
