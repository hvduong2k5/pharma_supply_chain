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

	transfer_name = None
	transferred_qty = 0.0
	if frappe.db.exists("DocType", "Pharmacy Settings"):
		settings = frappe.get_single("Pharmacy Settings")
		sales_wh = settings.sales_warehouse
		quarantine_wh = settings.quarantine_warehouse
		if sales_wh and quarantine_wh and sales_wh != quarantine_wh:
			sales_qty = flt(
				get_batch_qty(
					batch_no=batch.name,
					item_code=batch.item,
					warehouse=sales_wh,
					for_stock_levels=True,
					ignore_reserved_stock=True,
				)
			)
			if sales_qty > 0:
				company = frappe.db.get_value("Warehouse", sales_wh, "company")
				transfer = frappe.new_doc("Stock Entry")
				transfer.stock_entry_type = "Material Transfer"
				transfer.company = company
				transfer.remarks = _("Tự động chuyển về Kho Cách Ly khi Giữ lô (Hold): {0}").format(
					reason_text
				)
				transfer.append(
					"items",
					{
						"item_code": batch.item,
						"qty": sales_qty,
						"batch_no": batch.name,
						"use_serial_batch_fields": 1,
						"s_warehouse": sales_wh,
						"t_warehouse": quarantine_wh,
					},
				)
				transfer.insert()
				transfer.submit()
				transfer_name = transfer.name
				transferred_qty = sales_qty
				batch.reload()

	batch.pharma_quality_status = "Hold"
	batch.pharma_hold_reason = reason_text
	batch.pharma_approved_by = frappe.session.user
	batch.pharma_approved_on = now_datetime()
	batch.flags.pharma_hold_action = True
	batch.save(ignore_permissions=True)
	return {
		"batch": batch.name,
		"status": "Hold",
		"transfer": transfer_name,
		"transferred_qty": transferred_qty,
	}
