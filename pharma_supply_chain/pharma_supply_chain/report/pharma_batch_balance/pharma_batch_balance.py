import datetime

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import add_days, cint, date_diff, getdate


def execute(filters=None):
	filters = frappe._dict(filters or {})
	criteria = {}
	if filters.status:
		criteria["pharma_quality_status"] = filters.status

	today_date = getdate()
	threshold = None
	if filters.get("days_threshold"):
		threshold = cint(filters.days_threshold)
	elif filters.get("near_expiry"):
		days = frappe.db.get_single_value("Pharmacy Settings", "expiry_alert_days")
		threshold = 90 if days is None else cint(days)

	include_expired = cint(filters.get("include_expired", 1))

	if threshold is not None:
		upper_date = add_days(today_date, threshold)
		if include_expired:
			criteria["expiry_date"] = ["<=", upper_date]
		else:
			criteria["expiry_date"] = ["between", [today_date, upper_date]]

	columns = [
		{"fieldname": "item", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{
			"fieldname": "active_ingredient",
			"label": _("Active Ingredient"),
			"fieldtype": "Data",
			"width": 140,
		},
		{"fieldname": "batch", "label": _("Batch"), "fieldtype": "Link", "options": "Batch", "width": 150},
		{"fieldname": "status", "label": _("Quality Status"), "fieldtype": "Data", "width": 120},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 180,
		},
		{"fieldname": "expiry", "label": _("Expiry Date"), "fieldtype": "Date", "width": 110},
		{"fieldname": "days_to_expiry", "label": _("Days Remaining"), "fieldtype": "Int", "width": 120},
		{"fieldname": "qty", "label": _("Stock Qty"), "fieldtype": "Float", "width": 100},
		{"fieldname": "uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 80},
	]

	if filters.get("warehouse"):
		warehouses = [filters.warehouse]
	else:
		warehouses = frappe.get_all("Warehouse", filters={"is_group": 0}, pluck="name", limit=0)

	batches = frappe.get_all(
		"Batch",
		filters=criteria,
		fields=["name", "item", "expiry_date", "pharma_quality_status"],
		limit=0,
	)
	if not batches or not warehouses:
		return columns, []

	item_codes = list({b.item for b in batches if b.item})
	item_info = {}
	if item_codes:
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", item_codes]},
			fields=["name", "item_name", "pharma_active_ingredient", "stock_uom"],
		):
			item_info[row.name] = row

	rows = []
	for batch in batches:
		if threshold is not None and not batch.expiry_date:
			continue
		days_left = date_diff(batch.expiry_date, today_date) if batch.expiry_date else None
		if threshold is not None and not include_expired and days_left is not None and days_left < 0:
			continue

		meta = item_info.get(batch.item) or frappe._dict()
		for warehouse in warehouses:
			qty = get_batch_qty(
				batch_no=batch.name,
				item_code=batch.item,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=True,
			)
			if qty and qty > 0:
				rows.append(
					{
						"item": batch.item,
						"item_name": meta.get("item_name") or batch.item,
						"active_ingredient": meta.get("pharma_active_ingredient") or "",
						"batch": batch.name,
						"status": _(batch.pharma_quality_status or "Quarantine"),
						"raw_status": batch.pharma_quality_status or "Quarantine",
						"warehouse": warehouse,
						"expiry": batch.expiry_date,
						"days_to_expiry": days_left,
						"qty": qty,
						"uom": meta.get("stock_uom") or "",
					}
				)

	rows.sort(
		key=lambda r: (
			r["expiry"] is None,
			getdate(r["expiry"]) if r["expiry"] else datetime.date.max,
			r["item"],
			r["batch"],
		)
	)
	return columns, rows
