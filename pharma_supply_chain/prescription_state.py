"""Allowed status transitions for Prescription documents."""

import frappe
from frappe import _

ALLOWED_TRANSITIONS = {
	"Draft": {"Pending Verification", "Cancelled"},
	"Pending Verification": {"Verified", "Rejected", "Cancelled"},
	"Verified": {"Dispensed", "Rejected"},
	# Dispensed -> Verified happens when the Sales Invoice is cancelled;
	# Dispensed -> Pending Verification is a manual reopen (only without invoice).
	"Dispensed": {"Verified", "Pending Verification"},
	"Rejected": {"Pending Verification", "Cancelled"},
	"Cancelled": set(),
}


def assert_transition(doc_or_status, new_status):
	"""Raise unless moving to ``new_status`` is allowed from the current status.

	Accepts either a Prescription document or a status string.
	"""
	old_status = getattr(doc_or_status, "status", doc_or_status)
	if old_status == new_status:
		return
	if new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
		frappe.throw(
			_("Không thể chuyển trạng thái đơn thuốc từ {0} sang {1}.").format(old_status, new_status),
			title=_("Trạng thái đơn thuốc không hợp lệ"),
		)
