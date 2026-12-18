"""Inventory availability detail for scanned/matched items (AI-R4.2, #62).

Returns physical/reserved/available quantities per warehouse with every
batch classified sellable or blocked (expiry, quality Hold/Quarantine/
Recalled, disabled, restricted warehouse, fully reserved/out of stock),
the current FEFO suggestion, serial availability for serial-managed
items, and same-ingredient alternatives marked reference-only. The
suggestion is a snapshot: invoice creation always revalidates current
stock (see ``prescription_ai._attach_batch_and_serial``).
"""

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import cint, flt, getdate, today

_SERIAL_LIST_LIMIT = 100
_ALTERNATIVES_LIMIT = 5


def _warehouse_restricted(warehouse):
	if not warehouse:
		return False
	try:
		if not frappe.get_meta("Warehouse").has_field("pharma_is_restricted_for_sale"):
			return False
	except Exception:
		return False
	return cint(frappe.db.get_value("Warehouse", warehouse, "pharma_is_restricted_for_sale")) == 1


def _default_warehouse():
	if frappe.db.exists("DocType", "Pharmacy Settings"):
		return frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
	return None


def _batch_rows(item_code, warehouse, restricted):
	batches = (
		frappe.get_all(
			"Batch",
			filters={"item": item_code},
			fields=["name", "expiry_date", "disabled", "pharma_quality_status"],
			limit=0,
		)
		or []
	)
	today_date = getdate(today())
	rows = []
	for batch in batches:
		physical = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=True,
			)
		)
		available = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=False,
			)
		)
		blocked_reasons = []
		if cint(getattr(batch, "disabled", 0)):
			blocked_reasons.append("disabled batch")
		if batch.expiry_date and getdate(batch.expiry_date) < today_date:
			blocked_reasons.append("expired")
		quality = (getattr(batch, "pharma_quality_status", None) or "").strip()
		if quality != "Released":
			blocked_reasons.append(f"quality status: {quality or 'not released'}")
		if restricted:
			blocked_reasons.append("restricted warehouse")
		if available <= 0:
			blocked_reasons.append("fully reserved" if physical > 0 else "out of stock")
		rows.append(
			{
				"batch_no": batch.name,
				"expiry_date": str(batch.expiry_date) if batch.expiry_date else None,
				"quality_status": quality or None,
				"disabled": cint(getattr(batch, "disabled", 0)),
				"physical_qty": physical,
				"reserved_qty": max(physical - available, 0.0),
				"available_qty": max(available, 0.0),
				"sellable": not blocked_reasons,
				"blocked_reasons": blocked_reasons,
			}
		)
	rows.sort(
		key=lambda row: (
			row["expiry_date"] is None,
			row["expiry_date"] or "9999-12-31",
			row["batch_no"],
		)
	)
	return rows


def _summarize_batches(rows):
	sellable_rows = [row for row in rows if row["sellable"]]
	fefo = sellable_rows[0] if sellable_rows else None
	for rank, row in enumerate(sellable_rows, start=1):
		row["fefo_rank"] = rank
	return {
		"physical_qty": sum(row["physical_qty"] for row in rows),
		"reserved_qty": sum(row["reserved_qty"] for row in rows),
		"available_qty": sum(row["available_qty"] for row in sellable_rows),
		"fefo_batch": fefo["batch_no"] if fefo else None,
		"fefo_expiry": fefo["expiry_date"] if fefo else None,
	}


def _alternatives(item_code, warehouse, restricted):
	ingredient = (frappe.db.get_value("Item", item_code, "pharma_active_ingredient") or "").strip()
	if not ingredient:
		return []
	rows = (
		frappe.get_all(
			"Item",
			filters={"pharma_active_ingredient": ingredient},
			fields=["name", "item_name", "disabled", "is_stock_item"],
			limit=_ALTERNATIVES_LIMIT + 1,
			order_by="name asc",
		)
		or []
	)
	alternatives = []
	for row in rows:
		code = row.name
		if not code or code == item_code:
			continue
		if cint(getattr(row, "disabled", 0)) or cint(getattr(row, "is_stock_item", 1)) == 0:
			continue
		summary = _summarize_batches(_batch_rows(code, warehouse, restricted))
		alternatives.append(
			{
				"item_code": code,
				"item_name": row.item_name or code,
				"available_qty": summary["available_qty"],
				"fefo_batch": summary["fefo_batch"],
				# Reference only: never auto-substituted for the matched item.
				"reference_only": True,
			}
		)
		if len(alternatives) >= _ALTERNATIVES_LIMIT:
			break
	return alternatives


def _build_availability(item_code, warehouse, include_alternatives=True):
	flags = (
		frappe.db.get_value("Item", item_code, ["has_batch_no", "has_serial_no"], as_dict=True)
		or frappe._dict()
	)
	has_batch = cint(flags.get("has_batch_no"))
	has_serial = cint(flags.get("has_serial_no"))
	restricted = _warehouse_restricted(warehouse)

	result = {
		"item_code": item_code,
		"warehouse": warehouse,
		"warehouse_restricted": restricted,
		"has_batch_no": has_batch,
		"has_serial_no": has_serial,
		"batches": [],
		"fefo_batch": None,
		"fefo_expiry": None,
		"blocked_reasons": ["restricted warehouse"] if restricted else [],
		"serial_available_count": None,
		"available_serials": [],
		"alternatives": [],
	}

	if has_batch:
		rows = _batch_rows(item_code, warehouse, restricted)
		summary = _summarize_batches(rows)
		result["batches"] = rows
		result.update(summary)
	else:
		bin_row = (
			frappe.db.get_value(
				"Bin",
				{"item_code": item_code, "warehouse": warehouse},
				["actual_qty", "reserved_qty"],
				as_dict=True,
			)
			if warehouse
			else None
		)
		physical = flt(bin_row.actual_qty) if bin_row else 0.0
		reserved = flt(bin_row.reserved_qty) if bin_row else 0.0
		result["physical_qty"] = physical
		result["reserved_qty"] = reserved
		result["available_qty"] = 0.0 if restricted else max(physical - reserved, 0.0)

	if has_serial and warehouse and not restricted:
		serial_filters = {
			"item_code": item_code,
			"warehouse": warehouse,
			"status": "Active",
		}
		result["serial_available_count"] = cint(frappe.db.count("Serial No", serial_filters))
		result["available_serials"] = (
			frappe.get_all(
				"Serial No",
				filters=serial_filters,
				pluck="name",
				order_by="creation asc",
				limit=_SERIAL_LIST_LIMIT,
			)
			or []
		)

	result["alternatives"] = _alternatives(item_code, warehouse, restricted) if include_alternatives else []
	return result


def _classify_stock(result, required_qty=0):
	"""Classify sellable stock for a required quantity (#104)."""
	required = flt(required_qty)
	available = flt(result.get("available_qty"))
	batch_reasons = {
		reason for batch in result.get("batches") or [] for reason in batch.get("blocked_reasons") or []
	}
	hard_blocked = batch_reasons - {"fully reserved", "out of stock"}
	if result.get("warehouse_restricted") or hard_blocked:
		status = "Blocked"
	elif available <= 0:
		status = "Out of Stock"
	elif required > 0 and available < required:
		status = "Insufficient Qty"
	elif (
		cint(result.get("has_serial_no"))
		and result.get("serial_available_count") is not None
		and required > 0
		and flt(result.get("serial_available_count")) < required
	):
		status = "Insufficient Qty"
	else:
		status = "In Stock"
	shortage = 0.0
	if status == "Insufficient Qty":
		if cint(result.get("has_serial_no")) and result.get("serial_available_count") is not None:
			shortage = max(required - flt(result.get("serial_available_count")), 0.0)
		shortage = max(shortage, required - available)
	return status, shortage


def summarize_availability(item_code, warehouse=None, required_qty=0):
	"""Compact availability snapshot for one candidate/matched item (#104).

	Never raises for a missing item: returns an Unknown summary. The
	snapshot is informational only — invoice creation revalidates stock.
	"""
	warehouse = (warehouse or "").strip() or _default_warehouse()
	if not item_code or not frappe.db.exists("Item", item_code):
		return {
			"item_code": item_code,
			"warehouse": warehouse,
			"available_qty": 0.0,
			"reserved_qty": 0.0,
			"physical_qty": 0.0,
			"fefo_batch": None,
			"fefo_expiry": None,
			"serial_available_count": None,
			"available_serials": [],
			"sellable": False,
			"stock_status": "Unknown",
			"shortage_qty": 0.0,
			"blocked_reasons": ["item not found"],
		}
	result = _build_availability(item_code, warehouse, include_alternatives=False)
	status, shortage = _classify_stock(result, required_qty)
	blocked_reasons = []
	seen = set()
	for batch in result.get("batches") or []:
		for reason in batch.get("blocked_reasons") or []:
			if reason not in seen:
				seen.add(reason)
				blocked_reasons.append(reason)
	return {
		"item_code": item_code,
		"warehouse": warehouse,
		"warehouse_restricted": cint(result.get("warehouse_restricted")),
		"has_batch_no": cint(result.get("has_batch_no")),
		"has_serial_no": cint(result.get("has_serial_no")),
		"available_qty": flt(result.get("available_qty")),
		"reserved_qty": flt(result.get("reserved_qty")),
		"physical_qty": flt(result.get("physical_qty")),
		"fefo_batch": result.get("fefo_batch"),
		"fefo_expiry": result.get("fefo_expiry"),
		"serial_available_count": result.get("serial_available_count"),
		"available_serials": result.get("available_serials") or [],
		"sellable": flt(result.get("available_qty")) > 0 and not cint(result.get("warehouse_restricted")),
		"stock_status": status,
		"shortage_qty": shortage,
		"blocked_reasons": blocked_reasons,
	}


def has_sellable_stock(item_code):
	"""Whether an item has any unreserved, saleable stock in the configured sales warehouse."""
	warehouse = _default_warehouse()
	if not warehouse:
		return False
	summary = summarize_availability(item_code, warehouse=warehouse)
	return bool(summary.get("sellable")) and flt(summary.get("available_qty")) > 0


@frappe.whitelist()
def get_item_availability(item_code: str, warehouse: str | None = None) -> dict:
	"""Physical/reserved/available + sellable/blocked batches + FEFO for one item (#62)."""
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Vui lòng đăng nhập để sử dụng hệ thống."), frappe.AuthenticationError)
	frappe.has_permission("Item", "read", throw=True)
	item_code = (item_code or "").strip()
	if not item_code or not frappe.db.exists("Item", item_code):
		frappe.throw(_("Item {0} không tồn tại.").format(item_code or "?"), frappe.DoesNotExistError)
	warehouse = (warehouse or "").strip() or _default_warehouse()
	return _build_availability(item_code, warehouse)
