"""AI Prescription Scan observability aggregates (AI-R7.2, SCR-EVAL-001).

Privacy rule (design doc 7.9): this module only aggregates counts,
statuses and latency. It never selects patient, customer, image,
raw OCR text or error-text fields, so dashboard payloads can be
displayed and logged without leaking prescription contents.
"""

from collections import Counter

import frappe
from frappe.utils import add_days, cint, flt, today

from pharma_supply_chain.api.prescription_ai import _get_gemini_settings

_SAFE_FIELDS = [
	"scan_status",
	"ai_mode",
	"ai_latency_ms",
	"verified_by_pharmacist",
	"verified_on",
	"modified",
]


def _normalise_ai_mode(value: str | None) -> str:
	mode = (value or "").strip()
	if mode.startswith("Gemini Live"):
		return "Gemini Live"
	if mode in ("Gemini Failed", "Mock Fallback"):
		return mode
	return "Unknown" if not mode else "Other"


@frappe.whitelist()
def get_ai_scan_metrics(days: int = 30) -> dict:
	"""Return sanitised AI-scan quality/cost/latency aggregates.

	``edited_after_verify_count`` is a proxy: the scan document changed
	after pharmacist verification (``modified > verified_on``). The
	exact pharmacist-override signal needs the review log from the OCR
	review wave (#47), so treat this number as an upper-bound indicator,
	not a precise override rate.
	"""
	frappe.has_permission("Prescription Scan", "read", throw=True)

	window_days = cint(days) or 30
	window_days = max(1, min(window_days, 365))
	cutoff = add_days(today(), -window_days)

	rows = frappe.get_all(
		"Prescription Scan",
		filters={"creation": [">=", cutoff]},
		fields=_SAFE_FIELDS,
		limit=0,
	)

	by_status = Counter(row.scan_status or "Unknown" for row in rows)
	by_ai_mode = Counter(_normalise_ai_mode(row.ai_mode) for row in rows)
	total = len(rows)
	gemini_live = by_ai_mode.get("Gemini Live", 0)
	gemini_failed = by_ai_mode.get("Gemini Failed", 0)
	latencies = [cint(row.ai_latency_ms) for row in rows if row.ai_latency_ms is not None]

	edited_after_verify = 0
	for row in rows:
		if (
			cint(row.verified_by_pharmacist)
			and row.verified_on
			and row.modified
			and row.modified > row.verified_on
		):
			edited_after_verify += 1

	settings = _get_gemini_settings()
	cost_per_scan = flt(settings.get("cost_per_scan_usd"))
	gemini_calls = gemini_live + gemini_failed

	return {
		"window_days": window_days,
		"total_scans": total,
		"by_status": dict(sorted(by_status.items())),
		"by_ai_mode": dict(sorted(by_ai_mode.items())),
		"gemini_live_share": round(gemini_live / total, 4) if total else 0.0,
		"failure_rate": round(by_status.get("Failed", 0) / total, 4) if total else 0.0,
		"avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
		"max_latency_ms": max(latencies) if latencies else None,
		"latency_sample_count": len(latencies),
		"verified_count": sum(1 for row in rows if cint(row.verified_by_pharmacist)),
		"invoiced_count": by_status.get("Invoiced", 0),
		"draft_invoice_count": by_status.get("Invoice Draft", 0),
		"edited_after_verify_count": edited_after_verify,
		"gemini_calls": gemini_calls,
		"cost_per_scan_usd": cost_per_scan,
		"estimated_cost_usd": round(gemini_calls * cost_per_scan, 4),
	}
