"""Scheduled and on-demand near-expiry alerts (30 / 60 / 90 days + expired)."""

import frappe
from frappe import _
from frappe.utils import getdate, today

from pharma_supply_chain.pharma_supply_chain.report.pharma_batch_balance.pharma_batch_balance import (
	execute as run_balance_report,
)


def _classify_expiry(days_left):
	if days_left is None:
		return None
	if days_left <= 0:
		return _("Đã hết hạn")
	if days_left <= 30:
		return _("Khẩn cấp (≤ 30 ngày)")
	if days_left <= 60:
		return _("Cảnh báo (≤ 60 ngày)")
	if days_left <= 90:
		return _("Theo dõi (≤ 90 ngày)")
	return None


def near_expiry():
	_cols, balances = run_balance_report({"days_threshold": "90", "include_expired": 1})
	if not balances:
		return {"batches_alerted": 0, "notifications_created": 0, "todos_created": 0}

	manager_roles = ("Stock Manager", "Stock User")
	user_roles = frappe.get_all(
		"Has Role",
		filters={"role": ["in", list(manager_roles)], "parenttype": "User"},
		fields=["parent", "role"],
	)
	enabled_users = {}
	for entry in user_roles:
		uid = entry.parent
		if uid in ("Administrator", "Guest"):
			continue
		if uid not in enabled_users:
			if not frappe.db.get_value("User", uid, "enabled"):
				enabled_users[uid] = set()
				continue
			enabled_users[uid] = set()
		enabled_users[uid].add(entry.role)

	active_recipients = {uid: roles for uid, roles in enabled_users.items() if roles}
	current_day = today()
	notifications_created = 0
	todos_created = 0
	alerted_batches = set()

	# Aggregate worst/earliest row per batch
	batch_rows = {}
	for row in balances:
		level = _classify_expiry(row.get("days_to_expiry"))
		if not level:
			continue
		batch_name = row["batch"]
		alerted_batches.add(batch_name)
		if batch_name not in batch_rows:
			batch_rows[batch_name] = (row, level)

	for batch_name, (row, level) in sorted(batch_rows.items()):
		days_left = row.get("days_to_expiry")
		subject = _("[{0}] Lô {1} ({2}) tại {3} — còn {4} ngày (tồn {5})").format(
			level,
			batch_name,
			row.get("item"),
			row.get("warehouse"),
			days_left,
			row.get("qty"),
		)
		for user_id, roles in active_recipients.items():
			already_notified = frappe.db.exists(
				"Notification Log",
				{
					"for_user": user_id,
					"document_type": "Batch",
					"document_name": batch_name,
					"creation": [">=", f"{current_day} 00:00:00"],
				},
			)
			if not already_notified:
				frappe.get_doc(
					{
						"doctype": "Notification Log",
						"subject": subject,
						"for_user": user_id,
						"type": "Alert",
						"document_type": "Batch",
						"document_name": batch_name,
					}
				).insert(ignore_permissions=True)
				notifications_created += 1

			if "Stock Manager" in roles and days_left is not None and days_left <= 30:
				criteria = {
					"allocated_to": user_id,
					"reference_type": "Batch",
					"reference_name": batch_name,
					"description": "Review near-expiry stock",
					"status": "Open",
				}
				if not frappe.db.exists("ToDo", criteria):
					frappe.get_doc({"doctype": "ToDo", **criteria}).insert(ignore_permissions=True)
					todos_created += 1

	return {
		"batches_alerted": len(alerted_batches),
		"notifications_created": notifications_created,
		"todos_created": todos_created,
	}


@frappe.whitelist()
def run_expiry_alert_now():
	frappe.only_for(["Stock Manager", "Stock User", "System Manager"])
	return near_expiry()


@frappe.whitelist()
def get_near_expiry_card_count():
	_cols, balances = run_balance_report({"days_threshold": "90", "include_expired": 1})
	count = len({row["batch"] for row in (balances or []) if row.get("batch")})
	return {
		"value": count,
		"fieldtype": "Int",
		"route": ["query-report", "Pharma Batch Balance"],
	}
