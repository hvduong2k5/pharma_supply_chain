"""Seed a realistic Vietnamese pharmacy catalog (500+ items) on install.

The app used to import the whole 54k-row national drug list on ``after_install``.
That produced sites full of code-only items without prices, batches or stock.
This module ships a curated catalog derived from a real Vietnamese hospital
price list (Bệnh viện Đa khoa Văn Bàn) with real units, item groups, suppliers,
selling/buying prices, batches and serial numbers so a fresh site is usable
immediately.

The full national catalog import remains available as an explicit opt-in via
``pharma_import_full_catalog_on_install`` or ``catalog_import.import_drug_catalog``.
"""

import hashlib
import json
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, today

DATA_FILE = Path(__file__).resolve().parent / "data" / "demo_catalog.json"

FALLBACK_COMPANY = "Nhà thuốc Pharma Demo"
FALLBACK_ABBR = "PD"
WARNING_TITLE = "Pharma demo catalog seed"

UOM_DECIMALS = {"Lít", "ml", "Kg", "Gam", "m"}

ITEM_GROUPS = (
	"Thuốc kê đơn (ETC)",
	"Thuốc không kê đơn (OTC)",
	"Vật tư y tế",
	"Thiết bị y tế",
	"Hóa chất xét nghiệm",
)

SUPPLIER_GROUPS = {
	"Thuốc kê đơn (ETC)": "Dược phẩm",
	"Thuốc không kê đơn (OTC)": "Dược phẩm",
	"Vật tư y tế": "Vật tư y tế",
	"Thiết bị y tế": "Thiết bị y tế",
	"Hóa chất xét nghiệm": "Hóa chất xét nghiệm",
}

CUSTOMERS = ("Khách lẻ", "Nguyễn Văn An", "Trần Thị Bích", "Lê Minh Châu")


def load_catalog():
	"""Return the curated catalog payload committed with the app."""
	with DATA_FILE.open(encoding="utf-8") as fh:
		return json.load(fh)


def _load_catalog_or_throw():
	catalog = load_catalog()
	if not catalog.get("items"):
		frappe.throw(_("Danh mục dữ liệu mẫu trống: {0}").format(DATA_FILE))
	return catalog


def _default_company(company=None):
	if company:
		if not frappe.db.exists("Company", company):
			frappe.throw(_("Không tìm thấy công ty {0}.").format(company))
		return company

	company = frappe.defaults.get_global_default("company")
	if company and frappe.db.exists("Company", company):
		return company

	company = frappe.db.get_value("Company", {}, "name", order_by="creation asc")
	if company:
		return company

	from pharma_supply_chain.setup import ensure_erpnext_prerequisites

	ensure_erpnext_prerequisites(country="Vietnam", currency="VND")
	doc = frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": FALLBACK_COMPANY,
			"abbr": FALLBACK_ABBR,
			"default_currency": "VND",
			"country": "Vietnam",
		}
	)
	doc.insert(ignore_permissions=True)
	frappe.db.set_default("company", doc.name)
	frappe.db.set_single_value("Global Defaults", "default_company", doc.name)
	return doc.name


def _company_currency(company):
	return frappe.db.get_value("Company", company, "default_currency") or "VND"


def _ensure_warehouse(company, abbr, parent, warehouse_name, restricted):
	"""Return a warehouse owned by ``company``, creating it when missing."""
	existing = frappe.db.get_value(
		"Warehouse", {"company": company, "warehouse_name": warehouse_name}, "name"
	)
	if existing:
		frappe.db.set_value("Warehouse", existing, "pharma_is_restricted_for_sale", restricted)
		return existing, False

	doc = frappe.get_doc(
		{
			"doctype": "Warehouse",
			"warehouse_name": warehouse_name,
			"company": company,
			"parent_warehouse": parent,
			"pharma_is_restricted_for_sale": restricted,
		}
	)
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		# The derived name ("<name> - <abbr>") is taken by a different company.
		doc = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": f"{warehouse_name} ({abbr})",
				"company": company,
				"parent_warehouse": parent,
				"pharma_is_restricted_for_sale": restricted,
			}
		)
		doc.insert(ignore_permissions=True)
	return doc.name, True


def _ensure_warehouses(company):
	abbr = frappe.db.get_value("Company", company, "abbr") or FALLBACK_ABBR
	parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name")
	if not parent:
		parent = f"All Warehouses - {abbr}"
		if not frappe.db.exists("Warehouse", parent):
			parent = None

	specs = (
		("sales", "Kho Bán Hàng", 0),
		("quarantine", "Kho Cách Ly", 1),
		("return", "Kho Chờ Đánh Giá / Thu Hồi", 1),
	)
	created = []
	names = {}
	for key, warehouse_name, restricted in specs:
		name, was_created = _ensure_warehouse(company, abbr, parent, warehouse_name, restricted)
		names[key] = name
		if was_created:
			created.append(name)

	settings = frappe.get_single("Pharmacy Settings")
	changed = False
	for fieldname, key in (
		("sales_warehouse", "sales"),
		("quarantine_warehouse", "quarantine"),
		("return_warehouse", "return"),
	):
		current = settings.get(fieldname)
		# Global single values may point at another company's warehouse (shared
		# test sites); only reuse a warehouse that belongs to this company.
		if not current or not frappe.db.exists("Warehouse", current):
			settings.set(fieldname, names[key])
			changed = True
		elif frappe.db.get_value("Warehouse", current, "company") != company:
			settings.set(fieldname, names[key])
			changed = True
	if not settings.expiry_alert_days:
		settings.expiry_alert_days = 90
		changed = True
	if changed:
		settings.save(ignore_permissions=True)

	return {
		"sales": settings.sales_warehouse,
		"quarantine": settings.quarantine_warehouse,
		"return": settings.return_warehouse,
		"created": created,
	}


def _ensure_uoms(items):
	names = {row["stock_uom"] for row in items}
	names.update({"Viên", "Vỉ", "Hộp", "Cái", "Ống", "Lọ", "Gói", "Chai", "Bộ", "Test"})
	for name in sorted(names):
		if not name or frappe.db.exists("UOM", name):
			continue
		frappe.get_doc(
			{
				"doctype": "UOM",
				"uom_name": name,
				"must_be_whole_number": 0 if name in UOM_DECIMALS else 1,
			}
		).insert(ignore_permissions=True)


def _ensure_item_groups():
	parent = "All Item Groups"
	if not frappe.db.exists("Item Group", parent):
		parent = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
	for group in ITEM_GROUPS:
		if frappe.db.exists("Item Group", group):
			continue
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": group,
				"parent_item_group": parent,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)


def _ensure_supplier_groups():
	parent = "All Supplier Groups"
	if not frappe.db.exists("Supplier Group", parent):
		parent = frappe.db.get_value("Supplier Group", {"is_group": 1}, "name")
	for group in sorted(set(SUPPLIER_GROUPS.values())):
		if frappe.db.exists("Supplier Group", group):
			continue
		frappe.get_doc(
			{
				"doctype": "Supplier Group",
				"supplier_group_name": group,
				"parent_supplier_group": parent,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)


def _ensure_suppliers(items):
	_ensure_supplier_groups()
	seen = set()
	for row in items:
		supplier = row["supplier"]
		if supplier in seen:
			continue
		seen.add(supplier)
		if frappe.db.exists("Supplier", supplier):
			continue
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": supplier,
				"supplier_group": SUPPLIER_GROUPS.get(row["item_group"], "Dược phẩm"),
				"supplier_type": "Company",
				"country": "Vietnam",
			}
		).insert(ignore_permissions=True)


def _ensure_customers():
	customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "Individual"
	territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
	for name in CUSTOMERS:
		if frappe.db.exists("Customer", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Individual",
				"customer_group": customer_group,
				"territory": territory,
			}
		).insert(ignore_permissions=True)


def _ensure_price_lists(currency):
	for name, buying, selling in (
		("Standard Buying", 1, 0),
		("Standard Selling", 0, 1),
	):
		if frappe.db.exists("Price List", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": currency,
				"buying": buying,
				"selling": selling,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


def _item_description(row):
	parts = [row["item_name"]]
	if row.get("country_of_origin"):
		parts.append(f"Xuất xứ: {row['country_of_origin']}")
	if row.get("pharma_manufacturer_name"):
		parts.append(f"Nhà sản xuất: {row['pharma_manufacturer_name']}")
	return ". ".join(parts) + "."


def _short_text(value, limit=140):
	"""Truncate catalog text to the ERPNext Data field limit (140 chars)."""
	text = str(value or "")
	if len(text) <= limit:
		return text
	idx = text.find(" (")
	if idx > 20:
		return text[:idx].rstrip(" ,;.-")
	return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;.-") if " " in text[:limit] else text[:limit]


def _ensure_items(items, currency):
	created = 0
	prices = 0
	price_currency_ok = currency == "VND"
	for row in items:
		code = row["item_code"]
		if not frappe.db.exists("Item", code):
			has_batch = row["tracking"] == "batch"
			doc = frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": _short_text(row["item_name"]),
					"description": _item_description(row),
					"item_group": row["item_group"],
					"stock_uom": row["stock_uom"],
					"is_stock_item": 1,
					"is_sales_item": 1,
					"is_purchase_item": 1,
					"has_batch_no": 1 if has_batch else 0,
					"has_expiry_date": 1 if has_batch else 0,
					"has_serial_no": 1 if row["tracking"] == "serial" else 0,
					"shelf_life_in_days": 730 if has_batch else 0,
					"pharma_active_ingredient": _short_text(row.get("pharma_active_ingredient") or ""),
					"pharma_strength": _short_text(row.get("pharma_strength") or ""),
					"pharma_dosage_form": row.get("pharma_dosage_form") or "",
					"pharma_storage_condition": _short_text(row.get("pharma_storage_condition") or ""),
					"pharma_manufacturer_name": _short_text(row.get("pharma_manufacturer_name") or ""),
					"pharma_is_prescription_drug": cint(row.get("is_rx")),
				}
			)
			doc.insert(ignore_permissions=True)
			created += 1

		if not price_currency_ok:
			continue
		for price_list, rate in (
			("Standard Buying", row["buy_rate"]),
			("Standard Selling", row["sell_rate"]),
		):
			if flt(rate) <= 0:
				continue
			if frappe.db.exists("Item Price", {"item_code": code, "price_list": price_list}):
				continue
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": code,
					"price_list": price_list,
					"price_list_rate": flt(rate),
					"currency": currency,
					"uom": row["stock_uom"],
				}
			).insert(ignore_permissions=True)
			prices += 1
	return {"items_created": created, "item_prices_created": prices}


def _ensure_batches(items):
	created = 0
	for row in items:
		for batch in row.get("batches") or []:
			if frappe.db.exists("Batch", batch["batch_no"]):
				continue
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": batch["batch_no"],
					"item": row["item_code"],
					"manufacturing_date": add_days(today(), -30),
					"expiry_date": add_days(today(), cint(batch["expiry_days"])),
					"pharma_quality_status": "Quarantine",
				}
			).insert(ignore_permissions=True)
			created += 1
	return created


def _supplier_items(items):
	grouped = {}
	for row in items:
		grouped.setdefault(row["supplier"], []).append(row)
	return grouped


def _marker_suffix(codes):
	payload = ",".join(sorted(set(codes or [])))
	return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]


def _purchase_receipt_marker(supplier, codes=None):
	marker = f"PHARMA-SEED-RECEIPT::{supplier}"
	return f"{marker}::{_marker_suffix(codes)}" if codes else marker


def _transfer_marker(supplier, codes=None):
	marker = f"PHARMA-SEED-TRANSFER::{supplier}"
	return f"{marker}::{_marker_suffix(codes)}" if codes else marker


def _missing_rows(rows, seeded_codes):
	"""Catalog rows whose opening stock has not been seeded yet."""
	return [row for row in rows if row["item_code"] not in seeded_codes]


def _chunks(rows, size=300):
	"""Split rows into receipt-sized groups (avoid thousand-line documents)."""
	return [rows[i : i + size] for i in range(0, len(rows), size)]


def _seeded_receipt_codes(company, supplier):
	rows = frappe.db.sql(
		"""
		select distinct item.item_code
		from `tabPurchase Receipt` receipt
		inner join `tabPurchase Receipt Item` item on item.parent = receipt.name
		where receipt.company = %s and receipt.supplier = %s and receipt.docstatus = 1
		  and receipt.remarks like %s
		""",
		(company, supplier, _purchase_receipt_marker(supplier) + "%"),
	)
	return {row[0] for row in rows}


def _seeded_transfer_codes(company, supplier):
	rows = frappe.db.sql(
		"""
		select distinct item.item_code
		from `tabStock Entry` entry
		inner join `tabStock Entry Detail` item on item.parent = entry.name
		where entry.company = %s and entry.docstatus = 1 and entry.remarks like %s
		""",
		(company, _transfer_marker(supplier) + "%"),
	)
	return {row[0] for row in rows}


def _purchase_receipt_lines(rows, warehouse):
	"""Build Purchase Receipt rows for the quarantine warehouse."""
	lines = []
	for row in rows:
		if row["tracking"] == "batch":
			for batch in row["batches"]:
				if cint(batch["qty"]) <= 0:
					continue
				lines.append(
					{
						"item_code": row["item_code"],
						"qty": cint(batch["qty"]),
						"rate": flt(row["buy_rate"]),
						"warehouse": warehouse,
						"batch_no": batch["batch_no"],
						"use_serial_batch_fields": 1,
					}
				)
		elif row["tracking"] == "serial":
			serials = row.get("serials") or []
			if not serials:
				continue
			lines.append(
				{
					"item_code": row["item_code"],
					"qty": len(serials),
					"rate": flt(row["buy_rate"]),
					"warehouse": warehouse,
					"serial_no": "\n".join(serials),
					"use_serial_batch_fields": 1,
				}
			)
		else:
			qty = cint(row.get("stock_qty"))
			if qty <= 0:
				continue
			lines.append(
				{
					"item_code": row["item_code"],
					"qty": qty,
					"rate": flt(row["buy_rate"]),
					"warehouse": warehouse,
				}
			)
	return lines


def _transfer_lines(rows, source, target):
	"""Build the quarantine → sales transfer rows for non-batch items."""
	items = []
	for row in rows:
		if row["tracking"] == "batch":
			continue
		item = {
			"item_code": row["item_code"],
			"qty": len(row.get("serials") or [])
			if row["tracking"] == "serial"
			else cint(row.get("stock_qty")),
			"s_warehouse": source,
			"t_warehouse": target,
		}
		if row["tracking"] == "serial":
			item["serial_no"] = "\n".join(row.get("serials") or [])
			item["use_serial_batch_fields"] = 1
		if cint(item["qty"]) <= 0:
			continue
		items.append(item)
	return items


def _create_purchase_receipt(company, supplier, rows, quarantine, currency, remarks=None):
	lines = _purchase_receipt_lines(rows, quarantine)
	if not lines:
		return None

	pr = frappe.get_doc(
		{
			"doctype": "Purchase Receipt",
			"company": company,
			"supplier": supplier,
			"currency": currency,
			"posting_date": today(),
			"remarks": remarks or _purchase_receipt_marker(supplier, [r["item_code"] for r in rows]),
			"items": lines,
		}
	)
	pr.insert(ignore_permissions=True)
	pr.submit()
	return pr.name


def _batch_available_qty(item_code, warehouse, batch_no):
	"""Stock on hand for one batch in one warehouse.

	ERPNext v16 keeps batch/serial quantities in ``Serial and Batch Entry``
	(with signed quantities), not on ``Bin`` or ``Stock Ledger Entry``.
	"""
	value = frappe.db.sql(
		"""
		select sum(entry.qty)
		from `tabSerial and Batch Entry` entry
		inner join `tabSerial and Batch Bundle` bundle on bundle.name = entry.parent
		where bundle.docstatus = 1
		  and bundle.item_code = %s
		  and bundle.warehouse = %s
		  and entry.batch_no = %s
		""",
		(item_code, warehouse, batch_no),
	)
	return flt(value[0][0]) if value else 0.0


def _release_batches(rows, quarantine):
	released = 0
	for row in rows:
		if row["tracking"] != "batch":
			continue
		for batch in row["batches"]:
			batch_no = batch["batch_no"]
			if frappe.db.exists("Pharma Batch Release", {"batch_no": batch_no, "docstatus": 1}):
				continue
			qty = min(cint(batch["qty"]), _batch_available_qty(row["item_code"], quarantine, batch_no))
			if qty <= 0:
				continue
			release = frappe.get_doc(
				{
					"doctype": "Pharma Batch Release",
					"batch_no": batch_no,
					"qty": qty,
					"inspection_notes": "Đạt kiểm định nhập kho ban đầu (dữ liệu khởi tạo).",
				}
			)
			release.insert(ignore_permissions=True)
			release.submit()
			released += 1
	return released


def _transfer_non_batch(company, supplier, rows, quarantine, sales, remarks=None):
	items = _transfer_lines(rows, quarantine, sales)
	if not items:
		return None

	marker = remarks or _transfer_marker(supplier, [r["item_code"] for r in rows])
	entry = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Transfer",
			"company": company,
			"remarks": marker,
			"items": items,
		}
	)
	entry.flags.pharma_release = marker
	entry.insert(ignore_permissions=True)
	entry.submit()
	return entry.name


def _seed_stock(company, items, warehouses, currency):
	"""Receive stock into quarantine, then release it to the sales warehouse."""
	result = {"purchase_receipts": [], "batch_releases": 0, "transfers": [], "warnings": []}
	quarantine, sales = warehouses["quarantine"], warehouses["sales"]
	if (
		not quarantine
		or not sales
		or not frappe.db.exists("Warehouse", quarantine)
		or not frappe.db.exists("Warehouse", sales)
	):
		result["warnings"].append("Thiếu kho cách ly hoặc kho bán hàng; bỏ qua tạo tồn kho.")
		return result

	for supplier, rows in _supplier_items(items).items():
		try:
			# Seed only items not received yet, so expanding the catalog later
			# tops up stock instead of duplicating opening receipts.
			missing = _missing_rows(rows, _seeded_receipt_codes(company, supplier))
			for chunk in _chunks(missing):
				name = _create_purchase_receipt(
					company,
					supplier,
					chunk,
					quarantine,
					currency,
					remarks=_purchase_receipt_marker(supplier, [r["item_code"] for r in chunk]),
				)
				if name:
					result["purchase_receipts"].append(name)
		except Exception as exc:  # pragma: no cover - depends on site accounting setup
			result["warnings"].append(f"Không tạo được phiếu nhập cho {supplier}: {exc}")
			frappe.logger("pharma").warning("Pharma seed purchase receipt failed for %s: %s", supplier, exc)
			frappe.clear_messages()

		try:
			result["batch_releases"] += _release_batches(rows, quarantine)
		except Exception as exc:  # pragma: no cover - depends on stock state
			result["warnings"].append(f"Không duyệt được lô của {supplier}: {exc}")
			frappe.logger("pharma").warning("Pharma seed batch release failed for %s: %s", supplier, exc)
			frappe.clear_messages()

		try:
			pending = _missing_rows(rows, _seeded_transfer_codes(company, supplier))
			for chunk in _chunks(pending):
				name = _transfer_non_batch(
					company,
					supplier,
					chunk,
					quarantine,
					sales,
					remarks=_transfer_marker(supplier, [r["item_code"] for r in chunk]),
				)
				if name:
					result["transfers"].append(name)
		except Exception as exc:  # pragma: no cover - depends on stock state
			result["warnings"].append(f"Không chuyển được tồn của {supplier}: {exc}")
			frappe.logger("pharma").warning("Pharma seed stock transfer failed for %s: %s", supplier, exc)
			frappe.clear_messages()

	return result


def seed_demo_catalog(company=None, force=False):
	"""Create the curated catalog, prices, batches and opening stock.

	Idempotent: existing items, batches, receipts and transfers are left alone.
	``force`` re-runs the checks (useful after a partial failure) but still
	never duplicates documents.
	"""
	catalog = _load_catalog_or_throw()
	items = catalog["items"]
	company = _default_company(company)
	currency = _company_currency(company)

	from pharma_supply_chain.setup import ensure_erpnext_prerequisites

	ensure_erpnext_prerequisites(country="Vietnam", currency=currency)
	_ensure_uoms(items)
	_ensure_item_groups()
	_ensure_price_lists(currency)
	_ensure_suppliers(items)
	_ensure_customers()

	summary = {"company": company, "currency": currency, "items": len(items)}
	summary.update(_ensure_items(items, currency))
	summary["batches_created"] = _ensure_batches(items)

	if currency != "VND":
		summary["warnings"] = [
			f"Đơn vị tiền tệ công ty là {currency}; bỏ qua giá và tồn kho mẫu vì bảng giá gốc bằng VND."
		]
		summary["purchase_receipts"] = []
		summary["batch_releases"] = 0
		summary["transfers"] = []
		return summary

	warehouses = _ensure_warehouses(company)
	stock = _seed_stock(company, items, warehouses, currency)
	summary.update(stock)
	summary["warehouses"] = [warehouses["sales"], warehouses["quarantine"], warehouses["return"]]
	return summary
