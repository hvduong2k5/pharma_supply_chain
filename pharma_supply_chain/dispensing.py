from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _

QTY_TOLERANCE = Decimal("0.000001")


def _fmt_decimal(value: Decimal) -> str:
	normalized = value.normalize()
	text = format(normalized, "f")
	if "." in text:
		text = text.rstrip("0").rstrip(".")
	return text or "0"


def _get_uom_conversion_factor(item_code: str, uom: str | None) -> tuple[Decimal, str]:
	stock_uom = frappe.db.get_value("Item", item_code, "stock_uom") or (uom or "")
	if not uom or uom == stock_uom:
		return Decimal("1"), stock_uom

	factor = frappe.db.get_value(
		"UOM Conversion Detail",
		{"parent": item_code, "parenttype": "Item", "uom": uom},
		"conversion_factor",
	)
	if not factor:
		factor = frappe.db.get_value(
			"UOM Conversion Factor",
			{"from_uom": uom, "to_uom": stock_uom},
			"value",
		)
	if not factor or Decimal(str(factor)) <= 0:
		frappe.throw(
			_("Thuốc {0} chưa có hệ số quy đổi từ đơn vị '{1}' sang đơn vị tồn kho '{2}'.").format(
				item_code, uom, stock_uom
			),
			title=_("Thiếu hệ số quy đổi UOM"),
		)
	return Decimal(str(factor)), stock_uom


def _stock_quantities_with_uom(rows, field) -> tuple[dict[str, Decimal], dict[str, str]]:
	totals = defaultdict(Decimal)
	stock_uoms = {}
	for row in rows or []:
		item_code = row.get("item_code")
		if not item_code:
			continue
		qty = Decimal(str(row.get(field) or 0))
		factor, stock_uom = _get_uom_conversion_factor(item_code, row.get("uom"))
		totals[item_code] += qty * factor
		stock_uoms[item_code] = stock_uom
	return dict(totals), stock_uoms


def quantities(rows, field):
	totals, _ = _stock_quantities_with_uom(rows, field)
	return totals


def match_invoice(rx, invoice):
	if invoice.is_return or not invoice.update_stock:
		frappe.throw(_("Select a stock-updating sale."))

	rx_totals, rx_uoms = _stock_quantities_with_uom(rx.items, "prescribed_qty")
	inv_totals, inv_uoms = _stock_quantities_with_uom(invoice.items, "qty")

	mismatches = []
	for item_code in sorted(set(rx_totals) | set(inv_totals)):
		rx_qty = rx_totals.get(item_code, Decimal("0"))
		inv_qty = inv_totals.get(item_code, Decimal("0"))
		if abs(rx_qty - inv_qty) <= QTY_TOLERANCE:
			continue
		uom = rx_uoms.get(item_code) or inv_uoms.get(item_code) or ""
		unit = f" {uom}" if uom else ""
		if item_code not in inv_totals:
			mismatches.append(
				_("{0}: đơn kê {1}{2}, hóa đơn thiếu (0{2})").format(item_code, _fmt_decimal(rx_qty), unit)
			)
		elif item_code not in rx_totals:
			mismatches.append(
				_("{0}: không có trong đơn (0{2}), hóa đơn bán {1}{2}").format(
					item_code, _fmt_decimal(inv_qty), unit
				)
			)
		else:
			mismatches.append(
				_("{0}: đơn kê {1}{2}, hóa đơn bán {3}{2}").format(
					item_code, _fmt_decimal(rx_qty), unit, _fmt_decimal(inv_qty)
				)
			)

	if mismatches:
		frappe.throw(
			_("Hóa đơn không khớp với đơn thuốc {0}: {1}").format(rx.name, "; ".join(mismatches)),
			title=_("Lệch số lượng đơn thuốc"),
		)


def validate_prescription_invoice(doc, method=None):
	if not doc.get("pharma_prescription") or doc.get("is_return"):
		return
	rx = frappe.get_doc("Prescription", doc.pharma_prescription)
	if rx.status != "Verified" or (rx.sales_invoice and rx.sales_invoice != doc.name):
		frappe.throw(
			_(
				"Đơn thuốc {0} không hợp lệ để xuất bán (trạng thái: {1}). "
				"Chỉ chấp nhận đơn ở trạng thái Verified chưa sử dụng."
			).format(rx.name, rx.status),
			title=_("Đơn thuốc không hợp lệ"),
		)
	match_invoice(rx, doc)


def _sync_prescription_scan_status(invoice_name: str, target_status: str, clear_invoice: bool = False):
	scans = frappe.get_all("Prescription Scan", filters={"sales_invoice": invoice_name}, pluck="name")
	for scan_name in scans:
		updates = {"scan_status": target_status}
		if clear_invoice:
			updates["sales_invoice"] = None
		frappe.db.set_value("Prescription Scan", scan_name, updates)


def dispense(doc, method=None):
	if doc.is_return:
		return
	if doc.get("pharma_prescription"):
		rx = frappe.get_doc("Prescription", doc.pharma_prescription, for_update=True)
		if rx.status != "Verified" or rx.sales_invoice:
			frappe.throw(_("Select an available verified prescription."))
		match_invoice(rx, doc)
		rx.status, rx.sales_invoice = "Dispensed", doc.name
		rx.save(ignore_permissions=True)

	_sync_prescription_scan_status(doc.name, "Invoiced")


def undo_dispense(doc, method=None):
	if doc.is_return:
		return
	rx = frappe.db.get_value("Prescription", {"sales_invoice": doc.name}, "name")
	if rx:
		frappe.db.set_value("Prescription", rx, {"status": "Verified", "sales_invoice": None})
	_sync_prescription_scan_status(doc.name, "Scanned", clear_invoice=True)


def unlink_draft_invoice(doc, method=None):
	if doc.is_return:
		return
	_sync_prescription_scan_status(doc.name, "Scanned", clear_invoice=True)
