import frappe
from frappe import _


def _get_restricted_warehouses():
	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		return None, None
	quarantine = frappe.db.get_single_value("Pharmacy Settings", "quarantine_warehouse")
	return_wh = frappe.db.get_single_value("Pharmacy Settings", "return_warehouse")
	return quarantine, return_wh


def _is_restricted_warehouse(warehouse, quarantine=None, return_wh=None):
	if not warehouse:
		return False
	if warehouse in {w for w in (quarantine, return_wh) if w}:
		return True
	return bool(frappe.db.get_value("Warehouse", warehouse, "pharma_is_restricted_for_sale"))


def protect_batch(doc, method=None):
	old = doc.get_doc_before_save()
	status = doc.pharma_quality_status or "Quarantine"
	if old and old.pharma_quality_status == status:
		return
	if old and old.pharma_quality_status == "Recalled":
		frappe.throw(_("Submit a Batch Release or Drug Recall to change this status."))
	if doc.flags.pharma_hold_action and status == "Hold":
		# INV-07: stock keepers may hold via the hold_batch API (flagged path
		# only); direct status edits below stay manager-only.
		frappe.only_for(["Stock Manager", "System Manager", "Stock User"])
		return
	if status in ("Released", "Recalled"):
		frappe.throw(_("Submit a Batch Release or Drug Recall to change this status."))
	if status == "Hold":
		frappe.only_for(["Stock Manager", "System Manager"])


def protect_transfer(doc, method=None):
	quarantine, return_wh = _get_restricted_warehouses()
	restricted_sources = {w for w in (quarantine, return_wh) if w}
	if not restricted_sources:
		return
	if any(row.s_warehouse in restricted_sources for row in doc.items):
		if doc.flags.pharma_release:
			return
		if (
			doc.flags.pharma_disposal
			and doc.get("stock_entry_type") == "Material Issue"
			and all(not row.get("t_warehouse") for row in doc.items)
			and {"Stock Manager", "System Manager"}.intersection(frappe.get_roles())
		):
			return
		frappe.throw(_("Use Pharma Batch Release to move stock out of quarantine."))


def validate_purchase_receipt(doc, method=None):
	if doc.get("is_return"):
		return
	quarantine, _return_wh = _get_restricted_warehouses()
	if not quarantine:
		return
	q_company = frappe.db.get_value("Warehouse", quarantine, "company")
	if q_company and doc.get("company") and q_company != doc.get("company"):
		return
	for row in doc.get("items") or []:
		wh = row.get("warehouse")
		if wh and wh != quarantine:
			frappe.throw(
				_(
					"Nhập kho mới bắt buộc đưa vào Kho Cách Ly '{0}' để chờ kiểm định QC (không được nhập trực tiếp vào '{1}')."
				).format(quarantine, wh),
				title=_("Quarantine Receipt Violation"),
			)


def invoice(doc, method=None):
	from pharma_supply_chain.api.selling_guard import assert_prescription_allowed
	from pharma_supply_chain.batch_controls import validate_invoice

	is_sales_doc = doc.doctype in ("Sales Invoice", "POS Invoice")
	if doc.doctype == "Sales Invoice" and not doc.get("update_stock"):
		if not doc.get("is_return"):
			assert_prescription_allowed(
				doc.get("items") or [],
				doc.get("pharma_prescription"),
				invoice_name=doc.name,
			)
		return

	quarantine, return_wh = _get_restricted_warehouses()
	allowed_return_targets = {w for w in (return_wh, quarantine) if w}
	rows = list(doc.get("items") or []) + list(doc.get("packed_items") or [])

	for row in rows:
		warehouse = row.get("warehouse")
		if not doc.get("is_return"):
			if _is_restricted_warehouse(warehouse, quarantine, return_wh):
				frappe.throw(
					_("Sales from restricted or quarantine warehouse '{0}' are blocked.").format(warehouse),
					title=_("Quarantine Warehouse Violation"),
				)
		else:
			if allowed_return_targets and not _is_restricted_warehouse(warehouse, quarantine, return_wh):
				frappe.throw(
					_("Receive returned stock in the return/recall or quarantine warehouse."),
					title=_("Return Warehouse Violation"),
				)

	validate_invoice(doc, method)

	if is_sales_doc and not doc.get("is_return"):
		assert_prescription_allowed(
			doc.get("items") or [],
			doc.get("pharma_prescription"),
			invoice_name=doc.name,
		)


validate_outward_document = invoice
