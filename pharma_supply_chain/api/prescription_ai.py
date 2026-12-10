"""AI Prescription OCR, Catalog Matching, FEFO Batch Suggestion & Clinical Warnings."""

import base64
import datetime
import json
import mimetypes
import os
from decimal import Decimal

import frappe
import requests
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import cint, flt, getdate, today

from pharma_supply_chain.api.selling_guard import assert_prescription_allowed
from pharma_supply_chain.dispensing import QTY_TOLERANCE, _fmt_decimal, _stock_quantities_with_uom


def _get_item_catalog():
	return frappe.get_all(
		"Item",
		filters={"disabled": 0, "is_stock_item": 1},
		fields=[
			"name as item_code",
			"item_name",
			"stock_uom",
			"has_batch_no",
			"pharma_active_ingredient",
			"pharma_strength",
			"pharma_is_prescription_drug",
		],
		limit=200,
	)


def _valid_fefo_batches(item_code):
	"""Released, non-expired batches for an item, in FEFO order (earliest expiry first)."""
	batches = frappe.get_all(
		"Batch",
		filters={"item": item_code, "disabled": 0, "pharma_quality_status": "Released"},
		fields=["name", "expiry_date"],
	)
	today_date = getdate()
	valid_batches = [
		batch for batch in batches if not (batch.expiry_date and getdate(batch.expiry_date) < today_date)
	]
	valid_batches.sort(
		key=lambda b: (
			b.expiry_date is None,
			getdate(b.expiry_date) if b.expiry_date else datetime.date.max,
			b.name,
		)
	)
	return valid_batches


def _get_reserved_qty(item_code, warehouse):
	"""Quantity already reserved for other documents in a warehouse (not sellable)."""
	if not item_code or not warehouse:
		return 0.0

	has_batch = frappe.db.get_value("Item", item_code, "has_batch_no")
	if not has_batch:
		bin_row = frappe.db.get_value(
			"Bin",
			{"item_code": item_code, "warehouse": warehouse},
			["actual_qty", "reserved_qty"],
			as_dict=True,
		)
		return max(flt(bin_row.reserved_qty) if bin_row else 0.0, 0.0)

	total_reserved = 0.0
	for batch in _valid_fefo_batches(item_code):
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
		total_reserved += max(physical - available, 0.0)
	return total_reserved


def _find_fefo_batch(item_code, warehouse):
	if not item_code or not warehouse:
		return 0.0, None, None

	has_batch = frappe.db.get_value("Item", item_code, "has_batch_no")
	if not has_batch:
		# Non-batch items: sellable qty is physical stock minus reserved stock (#6).
		bin_row = frappe.db.get_value(
			"Bin",
			{"item_code": item_code, "warehouse": warehouse},
			["actual_qty", "reserved_qty"],
			as_dict=True,
		)
		actual = flt(bin_row.actual_qty) if bin_row else 0.0
		reserved = flt(bin_row.reserved_qty) if bin_row else 0.0
		return max(actual - reserved, 0.0), None, None

	valid_batches = _valid_fefo_batches(item_code)

	total_qty = 0.0
	suggested_batch = None
	suggested_expiry = None
	for batch in valid_batches:
		qty = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=False,
			)
		)
		if qty > 0:
			total_qty += qty
			if suggested_batch is None:
				suggested_batch = batch.name
				suggested_expiry = batch.expiry_date

	return total_qty, suggested_batch, suggested_expiry


def _safe_site_file_path(base_dir, relative_path):
	"""Resolve a path and refuse anything escaping base_dir."""
	base = os.path.realpath(base_dir)
	path = os.path.realpath(os.path.join(base, relative_path))
	if path != base and not path.startswith(base + os.sep):
		return None
	return path


def _load_image_bytes(file_url):
	if not file_url:
		return None, None
	if file_url.startswith("/private/files/"):
		path = _safe_site_file_path(
			frappe.get_site_path("private", "files"), file_url[len("/private/files/") :]
		)
	elif file_url.startswith("/files/"):
		path = _safe_site_file_path(frappe.get_site_path("public", "files"), file_url[len("/files/") :])
	else:
		return None, None

	if not path or not os.path.isfile(path):
		return None, None
	# The path is confined to the site files directory by _safe_site_file_path.
	with open(path, "rb") as f:  # nosemgrep: frappe-security-file-traversal
		data = f.read()
	mime_type = mimetypes.guess_type(path)[0] or "image/png"
	return data, mime_type


def _strip_json_fences(text):
	text = (text or "").strip()
	if text.startswith("```"):
		lines = text.splitlines()
		if lines and lines[0].startswith("```"):
			lines = lines[1:]
		if lines and lines[-1].strip() == "```":
			lines = lines[:-1]
		text = "\n".join(lines).strip()
	return text


def _call_gemini_vision(api_key, image_bytes, mime_type, catalog):
	catalog_summary = [
		{
			"item_code": row.item_code,
			"item_name": row.item_name,
			"active_ingredient": row.pharma_active_ingredient,
			"strength": row.pharma_strength,
			"is_etc": row.pharma_is_prescription_drug,
		}
		for row in catalog
	]
	prompt = (
		"Bạn là trợ lý dược sĩ lâm sàng. Hãy đọc ảnh đơn thuốc đính kèm, trích xuất văn bản gốc, "
		"khớp từng thuốc với danh mục ERPNext sau đây và phân tích cảnh báo tương tác thuốc / thuốc kê đơn ETC.\n"
		f"Danh mục Item ERPNext: {json.dumps(catalog_summary, ensure_ascii=False)}\n"
		"Trả về DUY NHẤT JSON hợp lệ theo schema:\n"
		'{"raw_text": "...", "items": [{"extracted_drug_name": "...", "dosage_instruction": "...", '
		'"qty": 10, "matched_item": "ITEM_CODE_OR_EMPTY"}], "interaction_warnings": ["..."]}'
	)
	payload = {
		"contents": [
			{
				"parts": [
					{"text": prompt},
					{
						"inline_data": {
							"mime_type": mime_type,
							"data": base64.b64encode(image_bytes).decode("ascii"),
						}
					},
				]
			}
		],
		"generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
	}
	url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
	resp = requests.post(url, json=payload, timeout=25)
	resp.raise_for_status()
	body = resp.json()
	candidates = body.get("candidates") or []
	if not candidates:
		raise ValueError("Empty Gemini candidates")
	parts = candidates[0].get("content", {}).get("parts", [])
	raw_content = "".join(p.get("text", "") for p in parts)
	return json.loads(_strip_json_fences(raw_content))


def _match_catalog_item(catalog, preferred_codes, ingredient_keyword):
	by_code = {row.item_code: row for row in catalog}
	for code in preferred_codes:
		if code in by_code:
			return by_code[code]
	kw = (ingredient_keyword or "").lower()
	for row in catalog:
		if kw and (kw in (row.pharma_active_ingredient or "").lower() or kw in (row.item_name or "").lower()):
			return row
	# AI-01: never guess — no match means no item. Returning the first
	# catalog row here once assigned a face mask (MASK-MED) to Paracetamol.
	return None


def _mock_scan_result(catalog):
	para = _match_catalog_item(catalog, ["PARA-500"], "paracetamol")
	ibu = _match_catalog_item(catalog, ["IBU-400"], "ibuprofen")
	amox = _match_catalog_item(catalog, ["AMOX-500"], "amoxicillin")

	items = [
		{
			"extracted_drug_name": "Paracetamol 500mg",
			"dosage_instruction": "Uống 1 viên/lần x 2 lần/ngày khi sốt >= 38.5°C",
			"qty": 20,
			"matched_item": para.item_code if para else "",
		},
		{
			"extracted_drug_name": "Ibuprofen 400mg",
			"dosage_instruction": "Uống 1 viên/lần sau ăn khi đau nhiều (tối đa 3 viên/ngày)",
			"qty": 10,
			"matched_item": ibu.item_code if ibu else "",
		},
		{
			"extracted_drug_name": "Amoxicillin 500mg (ETC)",
			"dosage_instruction": "Uống 1 viên/lần x 2 lần/ngày, dùng đủ liệu trình",
			"qty": 20,
			"matched_item": amox.item_code if amox else "",
		},
	]
	raw_text = (
		"ĐƠN THUỐC ĐIỆN TỬ (OCR)\n"
		"1. Paracetamol 500mg — SL: 20 Viên — Uống 1 viên x 2 lần/ngày khi sốt.\n"
		"2. Ibuprofen 400mg — SL: 10 Viên — Uống 1 viên sau ăn khi đau.\n"
		"3. Amoxicillin 500mg — SL: 20 Viên — Uống 1 viên x 2 lần/ngày sau ăn."
	)
	warnings = [
		"Lưu ý phối hợp giảm đau/hạ sốt (Paracetamol + NSAID Ibuprofen): kiểm tra tổng liều Paracetamol trong ngày, uống Ibuprofen sau ăn và thận trọng ở bệnh nhân loét dạ dày hoặc suy thận.",
		"Phát hiện thuốc kê đơn (ETC): Amoxicillin 500mg — bắt buộc kiểm tra đơn hợp lệ và xác nhận của Dược sĩ trước khi xuất bán.",
	]
	return {"raw_text": raw_text, "items": items, "interaction_warnings": warnings}


def _format_warning_html(warnings, etc_items):
	notes = list(warnings or [])
	if etc_items:
		etc_note = _(
			"Thuốc kê đơn (ETC) trong đơn: {0} — yêu cầu Dược sĩ xác nhận trước khi lập hóa đơn."
		).format(", ".join(sorted(set(etc_items))))
		if etc_note not in notes:
			notes.append(etc_note)
	if not notes:
		return (
			'<div style="padding:10px 12px;border-left:4px solid #16a34a;background:#f0fdf4;color:#166534;">'
			"<strong>Đánh giá lâm sàng AI:</strong> Không ghi nhận cảnh báo tương tác nghiêm trọng."
			"</div>"
		)
	items_html = "".join(f"<li>{frappe.utils.escape_html(str(w))}</li>" for w in notes)
	return (
		'<div style="padding:10px 12px;border-left:4px solid #dc2626;background:#fef2f2;color:#991b1b;">'
		"<strong>⚠️ Cảnh báo Tương tác & Kê đơn (AI):</strong>"
		f"<ul style='margin:6px 0 0 18px;'>{items_html}</ul>"
		"</div>"
	)


@frappe.whitelist()
def scan_prescription(docname: str):
	doc = frappe.get_doc("Prescription Scan", docname)
	doc.check_permission("write")

	catalog = _get_item_catalog()
	catalog_map = {row.item_code: row for row in catalog}
	sales_warehouse = (
		frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
		if frappe.db.exists("DocType", "Pharmacy Settings")
		else None
	)

	api_key = frappe.conf.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY")
	image_bytes, mime_type = _load_image_bytes(doc.prescription_image)

	ai_mode = "Mock Fallback"
	result = None
	if api_key and image_bytes:
		try:
			result = _call_gemini_vision(api_key, image_bytes, mime_type, catalog)
			ai_mode = "Gemini Live (gemini-2.5-flash)"
		except Exception as exc:
			frappe.log_error(message=str(exc), title="Gemini Prescription Scan Fallback")
			result = None

	if not result:
		result = _mock_scan_result(catalog)
		ai_mode = "Mock Fallback"

	doc.set("items", [])
	etc_items = []
	unmatched_names = []
	for entry in result.get("items") or []:
		matched_code = entry.get("matched_item") or ""
		if matched_code and matched_code not in catalog_map:
			matched_code = ""
		if not matched_code:
			# AI-01: keep the row so the pharmacist can match it by hand,
			# but flag it instead of silently invoicing a wrong item.
			unmatched_names.append(entry.get("extracted_drug_name") or _("Unknown Drug"))
		item_meta = catalog_map.get(matched_code)

		avail_qty, suggested_batch, batch_expiry = (0.0, None, None)
		reserved_qty = 0.0
		is_etc = 0
		uom = None
		if item_meta:
			uom = getattr(item_meta, "stock_uom", None)
			is_etc = int(bool(getattr(item_meta, "pharma_is_prescription_drug", 0)))
			if is_etc:
				etc_items.append(f"{item_meta.item_code} ({item_meta.item_name})")
			if sales_warehouse:
				avail_qty, suggested_batch, batch_expiry = _find_fefo_batch(matched_code, sales_warehouse)
				reserved_qty = _get_reserved_qty(matched_code, sales_warehouse)

		doc.append(
			"items",
			{
				"extracted_drug_name": entry.get("extracted_drug_name") or _("Unknown Drug"),
				"dosage_instruction": entry.get("dosage_instruction") or "",
				"qty": flt(entry.get("qty")) or 1,
				"matched_item": matched_code or None,
				"uom": uom,
				"available_qty": avail_qty,
				"reserved_qty": reserved_qty,
				"suggested_batch": suggested_batch,
				"batch_expiry": batch_expiry,
				"is_prescription_drug": is_etc,
			},
		)

	doc.ai_mode = ai_mode
	doc.raw_ocr_text = result.get("raw_text") or ""
	warnings = list(result.get("interaction_warnings") or [])
	if unmatched_names:
		warnings.append(
			_("Không khớp được mã thuốc — dược sĩ chọn tay: {0}").format(", ".join(unmatched_names))
		)
	doc.ai_interaction_warning = _format_warning_html(warnings, etc_items)
	doc.scan_status = "Scanned"
	doc.save()

	return {
		"name": doc.name,
		"ai_mode": doc.ai_mode,
		"items_count": len(doc.items),
		"scan_status": doc.scan_status,
	}


def _create_prescription_record(scan_doc):
	if scan_doc.prescription and frappe.db.exists("Prescription", scan_doc.prescription):
		return scan_doc.prescription

	rx_items = []
	for row in scan_doc.items:
		if not row.matched_item:
			continue
		uom = row.uom or frappe.db.get_value("Item", row.matched_item, "stock_uom")
		rx_items.append(
			{
				"item_code": row.matched_item,
				"prescribed_qty": flt(row.qty) or 1,
				"uom": uom,
				"instructions": row.dosage_instruction or "",
			}
		)
	if not rx_items:
		frappe.throw(_("At least one matched Item is required to create a Prescription."))

	attachment = None
	if scan_doc.prescription_image and scan_doc.prescription_image.startswith("/private/files/"):
		if frappe.db.exists("File", {"file_url": scan_doc.prescription_image, "is_private": 1}):
			attachment = scan_doc.prescription_image

	can_verify = bool({"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()))
	rx = frappe.get_doc(
		{
			"doctype": "Prescription",
			"naming_series": "RX-.YYYY.-.#####",
			"patient_name": scan_doc.patient_name,
			"prescription_date": today(),
			"attachment": attachment,
			"status": "Verified" if can_verify else "Pending Verification",
			"items": rx_items,
		}
	)
	rx.insert()
	scan_doc.prescription = rx.name
	scan_doc.save()
	return rx.name


@frappe.whitelist()
def create_prescription_from_scan(docname: str):
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được tạo Đơn thuốc từ phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.verified_by_pharmacist:
		frappe.throw(_("Pharmacist must verify the scanned result before creating a Prescription."))
	rx_name = _create_prescription_record(scan_doc)
	return {"prescription": rx_name}


def _diff_prescription_vs_scan(rx_items, scan_items) -> list[str]:
	"""Compare Prescription items against matched Prescription Scan items in stock UOM."""
	rx_totals, rx_uoms = _stock_quantities_with_uom(rx_items, "prescribed_qty")
	normalized_scan = [
		frappe._dict(
			{
				"item_code": r.get("matched_item"),
				"qty": flt(r.get("qty")) or 1,
				"uom": r.get("uom"),
			}
		)
		for r in (scan_items or [])
		if r.get("matched_item")
	]
	scan_totals, scan_uoms = _stock_quantities_with_uom(normalized_scan, "qty")
	diffs = []
	for item_code in sorted(set(rx_totals) | set(scan_totals)):
		rx_qty = rx_totals.get(item_code, Decimal("0"))
		scan_qty = scan_totals.get(item_code, Decimal("0"))
		if abs(rx_qty - scan_qty) <= QTY_TOLERANCE:
			continue
		uom = rx_uoms.get(item_code) or scan_uoms.get(item_code) or ""
		unit = f" {uom}" if uom else ""
		diffs.append(
			_("{0} (đơn {1}{2} vs phiên quét {3}{2})").format(
				item_code, _fmt_decimal(rx_qty), unit, _fmt_decimal(scan_qty)
			)
		)
	return diffs


@frappe.whitelist()
def create_sales_invoice_from_scan(docname: str):
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được tạo Hóa đơn bán từ phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.verified_by_pharmacist:
		frappe.throw(_("Pharmacist verification is required before creating a Sales Invoice."))
	if scan_doc.sales_invoice and frappe.db.exists("Sales Invoice", scan_doc.sales_invoice):
		inv_docstatus = cint(frappe.db.get_value("Sales Invoice", scan_doc.sales_invoice, "docstatus"))
		return {
			"sales_invoice": scan_doc.sales_invoice,
			"prescription": scan_doc.prescription,
			"docstatus": inv_docstatus,
			"scan_status": scan_doc.scan_status,
		}

	sales_warehouse = frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
	if not sales_warehouse:
		frappe.throw(_("Configure Pharmacy Settings first."))

	matched_rows = [row for row in scan_doc.items if row.matched_item]
	has_rx = bool(scan_doc.prescription and frappe.db.exists("Prescription", scan_doc.prescription))
	if not has_rx:
		if not matched_rows:
			frappe.throw(_("No matched items found in Prescription Scan."))

		# AI-01 (fail closed): never invoice a scan that still has unmatched rows —
		# the pharmacist must match or remove those rows first.
		unmatched_rows = [row for row in scan_doc.items if not row.matched_item]
		if unmatched_rows:
			names = ", ".join(row.extracted_drug_name or _("Unknown Drug") for row in unmatched_rows)
			frappe.throw(_("Còn dòng thuốc chưa khớp mã hệ thống, không thể tạo hóa đơn: {0}").format(names))

		has_etc = any(row.is_prescription_drug for row in matched_rows)
		if has_etc:
			_create_prescription_record(scan_doc)
			has_rx = True

	company = frappe.db.get_value("Warehouse", sales_warehouse, "company")
	company_currency = frappe.db.get_value("Company", company, "default_currency") or "VND"
	customer = (scan_doc.customer or "").strip()
	if not customer:
		frappe.throw(_("Vui lòng chọn Khách hàng."))
	if not frappe.db.exists("Customer", {"name": customer, "disabled": 0}):
		frappe.throw(_("Khách hàng {0} không tồn tại hoặc đã bị vô hiệu hóa.").format(customer))

	selling_pl = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
	if not frappe.db.exists("Price List", selling_pl):
		selling_pl = None

	inv = frappe.new_doc("Sales Invoice")
	inv.company = company
	inv.customer = customer
	inv.currency = company_currency
	inv.conversion_rate = 1
	if selling_pl:
		inv.selling_price_list = selling_pl
		inv.price_list_currency = (
			frappe.db.get_value("Price List", selling_pl, "currency") or company_currency
		)
		inv.plc_conversion_rate = 1
	inv.posting_date = today()
	inv.due_date = today()
	inv.update_stock = 1
	inv.set_warehouse = sales_warehouse

	if has_rx:
		rx = frappe.get_doc("Prescription", scan_doc.prescription)
		if rx.status == "Verified":
			inv.pharma_prescription = scan_doc.prescription
		diff = _diff_prescription_vs_scan(rx.items, matched_rows)
		if diff:
			frappe.msgprint(
				_(
					"Đơn thuốc {0} và phiên quét đang khác nhau ở: {1}. Hóa đơn sẽ dùng số liệu của đơn thuốc."
				).format(rx.name, "; ".join(diff)),
				indicator="orange",
				alert=True,
			)
		batch_by_item = {row.matched_item: row.suggested_batch for row in matched_rows if row.suggested_batch}
		for row in rx.items:
			uom = row.uom or frappe.db.get_value("Item", row.item_code, "stock_uom")
			item_entry = {
				"item_code": row.item_code,
				"qty": flt(row.prescribed_qty) or 1,
				"uom": uom,
				"warehouse": sales_warehouse,
			}
			suggested_batch = batch_by_item.get(row.item_code)
			if suggested_batch:
				item_entry["batch_no"] = suggested_batch
				item_entry["use_serial_batch_fields"] = 1
			inv.append("items", item_entry)
	else:
		for row in matched_rows:
			uom = row.uom or frappe.db.get_value("Item", row.matched_item, "stock_uom")
			item_entry = {
				"item_code": row.matched_item,
				"qty": flt(row.qty) or 1,
				"uom": uom,
				"warehouse": sales_warehouse,
			}
			if row.suggested_batch:
				item_entry["batch_no"] = row.suggested_batch
				item_entry["use_serial_batch_fields"] = 1
			inv.append("items", item_entry)

	assert_prescription_allowed(inv.items, scan_doc.prescription)
	inv.insert()
	if cint(frappe.db.get_single_value("Pharmacy Settings", "auto_submit_scan_invoice")):
		inv.submit()
	scan_doc.sales_invoice = inv.name
	scan_doc.scan_status = "Invoiced" if inv.docstatus == 1 else "Invoice Draft"
	scan_doc.save()
	return {
		"sales_invoice": inv.name,
		"prescription": scan_doc.prescription,
		"docstatus": inv.docstatus,
		"scan_status": scan_doc.scan_status,
	}


@frappe.whitelist()
def unlink_scan_draft_invoice(docname: str):
	"""Unlink a draft Sales Invoice from Prescription Scan and revert scan_status to Scanned."""
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được hủy liên kết hóa đơn nháp trên phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.sales_invoice:
		return {
			"name": scan_doc.name,
			"scan_status": scan_doc.scan_status,
			"sales_invoice": None,
		}
	if frappe.db.exists("Sales Invoice", scan_doc.sales_invoice):
		inv_docstatus = cint(frappe.db.get_value("Sales Invoice", scan_doc.sales_invoice, "docstatus"))
		if inv_docstatus == 1:
			frappe.throw(
				_("Hóa đơn {0} đã Submit; vui lòng hủy hóa đơn trước khi hủy liên kết.").format(
					scan_doc.sales_invoice
				)
			)
	scan_doc.sales_invoice = None
	scan_doc.scan_status = "Scanned"
	scan_doc.save()
	return {
		"name": scan_doc.name,
		"scan_status": scan_doc.scan_status,
		"sales_invoice": None,
	}
