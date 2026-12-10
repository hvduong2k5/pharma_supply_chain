"""Fictional records for the local Desk demo."""

import frappe
from frappe.utils import add_days, today


def seed():
	if frappe.local.site != "pharma.localhost":
		frappe.throw("Use pharma.localhost for the demo.")
	code = "PHARMA-DEMO-01"
	if not frappe.db.exists("UOM", "Nos"):
		frappe.get_doc(dict(doctype="UOM", uom_name="Nos", must_be_whole_number=1)).insert()
	frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)
	group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
	if not group:
		root = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
		group = (
			frappe.get_doc(
				dict(doctype="Item Group", item_group_name="Demo Medicines", parent_item_group=root)
			)
			.insert()
			.name
		)
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			dict(
				doctype="Item",
				item_code=code,
				item_name="Demo Tablet A",
				item_group=group,
				stock_uom="Nos",
				is_stock_item=1,
				has_batch_no=1,
				pharma_dosage_form="Tablet",
			)
		).insert()
	if not frappe.db.exists("Batch", "PHARMA-DEMO-LOT-01"):
		frappe.get_doc(
			dict(
				doctype="Batch",
				batch_id="PHARMA-DEMO-LOT-01",
				item=code,
				expiry_date=add_days(today(), 60),
				pharma_quality_status="Quarantine",
			)
		).insert()
	patient = "Demo Patient A"
	if not frappe.db.exists("Prescription", {"patient_name": patient}):
		frappe.get_doc(
			dict(
				doctype="Prescription",
				naming_series="RX-.YYYY.-.#####",
				patient_name=patient,
				prescription_date=today(),
				status="Pending Verification",
				items=[dict(item_code=code, prescribed_qty=2, uom="Nos")],
			)
		).insert()
	return frappe.db.get_value("Prescription", {"patient_name": patient}, "name")
