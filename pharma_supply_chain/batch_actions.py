"""Whitelisted Batch approval and hold actions for Stock Managers."""

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import flt, now_datetime


@frappe.whitelist()
def get_quarantine_batch_qty(batch_no: str):
	frappe.only_for(["Stock Manager", "System Manager", "Stock User"])
	if not batch_no or not frappe.db.exists("Batch", batch_no):
		return 0
	quarantine = frappe.db.get_single_value("Pharmacy Settings", "quarantine_warehouse")
	if not quarantine:
		return 0
	item_code = frappe.db.get_value("Batch", batch_no, "item")
	qty = get_batch_qty(
		batch_no=batch_no,
		item_code=item_code,
		warehouse=quarantine,
		for_stock_levels=True,
		ignore_reserved_stock=True,
	)
	return flt(qty)


@frappe.whitelist()
def release_batch_from_form(batch_no: str, qty: float, inspection_notes: str = "Approved via Batch form"):
	frappe.only_for(["Stock Manager", "System Manager"])
	if not batch_no or not frappe.db.exists("Batch", batch_no):
		frappe.throw(_("Batch {0} does not exist").format(batch_no))
	qty_val = flt(qty)
	if qty_val <= 0:
		frappe.throw(_("Quantity must be greater than zero"))
	notes = (inspection_notes or "").strip() or _("Approved via Batch form")

	release_doc = frappe.get_doc(
		{
			"doctype": "Pharma Batch Release",
			"batch_no": batch_no,
			"qty": qty_val,
			"inspection_notes": notes,
		}
	)
	release_doc.insert()
	release_doc.submit()
	return {
		"release": release_doc.name,
		"transfer": release_doc.transfer,
		"status": "Released",
	}


@frappe.whitelist()
def hold_batch(batch_no: str, reason: str):
	frappe.only_for(["Stock Manager", "System Manager"])
	if not batch_no or not frappe.db.exists("Batch", batch_no):
		frappe.throw(_("Batch {0} does not exist").format(batch_no))
	reason_text = (reason or "").strip()
	if not reason_text:
		frappe.throw(_("Please provide a reason for holding this batch."))

	batch = frappe.get_doc("Batch", batch_no)
	if batch.pharma_quality_status == "Recalled":
		frappe.throw(_("Recalled batches cannot be changed to Hold."))

	batch.pharma_quality_status = "Hold"
	batch.pharma_hold_reason = reason_text
	batch.pharma_approved_by = frappe.session.user
	batch.pharma_approved_on = now_datetime()
	batch.flags.pharma_hold_action = True
	batch.save(ignore_permissions=True)
	return {"batch": batch.name, "status": "Hold"}
