"""Whitelisted Batch approval, hold, and non-batch release actions for Stock Managers."""

import json

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import cint, flt, now_datetime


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
	# INV-07: stock keepers may hold a batch (reason mandatory, Recalled
	# batches excluded); releasing stays Stock Manager/System Manager only.
	frappe.only_for(["Stock Manager", "System Manager", "Stock User"])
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


def _parse_serial_list(serial_nos) -> list[str]:
	if not serial_nos:
		return []
	raw_items = serial_nos
	if isinstance(serial_nos, str):
		stripped = serial_nos.strip()
		if stripped.startswith("["):
			try:
				raw_items = json.loads(stripped)
			except Exception:
				raw_items = [stripped]
		else:
			raw_items = stripped.replace(",", "\n").splitlines()
	result = []
	seen = set()
	for entry in raw_items:
		s = str(entry or "").strip()
		if s and s not in seen:
			seen.add(s)
			result.append(s)
	return result


@frappe.whitelist()
def list_quarantine_non_batch_items():
	frappe.only_for(["Stock Manager", "System Manager"])
	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		return {"quarantine_warehouse": "", "sales_warehouse": "", "items": [], "history": []}

	settings = frappe.get_single("Pharmacy Settings")
	quarantine_wh = settings.quarantine_warehouse or ""
	sales_wh = settings.sales_warehouse or ""
	items = []
	if quarantine_wh:
		rows = frappe.db.sql(
			"""
			SELECT
				i.name AS item_code,
				i.item_name,
				i.item_group,
				i.stock_uom,
				i.has_serial_no,
				b.actual_qty AS quarantine_qty
			FROM `tabBin` b
			INNER JOIN `tabItem` i ON i.name = b.item_code
			WHERE b.warehouse = %s
				AND b.actual_qty > 0
				AND i.is_stock_item = 1
				AND i.has_batch_no = 0
				AND i.disabled = 0
			ORDER BY i.item_name ASC
			""",
			(quarantine_wh,),
			as_dict=True,
		)
		for r in rows:
			serials = []
			if cint(r.has_serial_no):
				serials = frappe.get_all(
					"Serial No",
					filters={"item_code": r.item_code, "warehouse": quarantine_wh, "status": "Active"},
					pluck="name",
					order_by="creation asc",
					limit=200,
				)
			items.append(
				{
					"item_code": r.item_code,
					"item_name": r.item_name,
					"item_group": r.item_group,
					"stock_uom": r.stock_uom,
					"has_serial_no": cint(r.has_serial_no),
					"quarantine_qty": flt(r.quarantine_qty),
					"available_serials": serials,
				}
			)

	transfers = frappe.get_all(
		"Stock Entry",
		filters={
			"docstatus": 1,
			"stock_entry_type": "Material Transfer",
			"remarks": ["like", "NON-BATCH-RELEASE%"],
		},
		fields=["name", "posting_date", "owner", "creation", "remarks"],
		order_by="creation desc",
		limit=30,
	)
	history = []
	for se in transfers:
		se_items = frappe.get_all(
			"Stock Entry Detail",
			filters={"parent": se.name},
			fields=["item_code", "item_name", "qty", "uom", "serial_no", "s_warehouse", "t_warehouse"],
			order_by="idx asc",
		)
		se["items"] = se_items
		history.append(se)

	return {
		"quarantine_warehouse": quarantine_wh,
		"sales_warehouse": sales_wh,
		"items": items,
		"history": history,
	}


@frappe.whitelist()
def release_non_batch_item(
	item_code: str,
	qty: float,
	inspection_notes: str = "",
	serial_nos: str | list | None = None,
):
	frappe.only_for(["Stock Manager", "System Manager"])
	code = (item_code or "").strip()
	if not code or not frappe.db.exists("Item", code):
		frappe.throw(_("Mặt hàng '{0}' không tồn tại.").format(code))

	meta = frappe.db.get_value(
		"Item",
		code,
		["item_name", "is_stock_item", "has_batch_no", "has_serial_no", "stock_uom", "disabled"],
		as_dict=True,
	)
	if cint(meta.disabled) or not cint(meta.is_stock_item):
		frappe.throw(_("Mặt hàng '{0}' không phải hàng tồn kho đang hoạt động.").format(code))
	if cint(meta.has_batch_no):
		frappe.throw(
			_(
				"Mặt hàng '{0}' quản lý theo Lô (Batch); vui lòng dùng Phiếu duyệt nhả lô (Pharma Batch Release)."
			).format(code)
		)

	notes = (inspection_notes or "").strip()
	if not notes:
		frappe.throw(_("Vui lòng nhập kết quả kiểm nhận QC trước khi duyệt nhả."))

	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		frappe.throw(_("Configure Pharmacy Settings first."))
	settings = frappe.get_single("Pharmacy Settings")
	quarantine_wh = settings.quarantine_warehouse
	sales_wh = settings.sales_warehouse
	if not quarantine_wh or not sales_wh:
		frappe.throw(_("Vui lòng cấu hình Kho Cách Ly và Kho Bán Hàng trong Pharmacy Settings."))
	if quarantine_wh == sales_wh:
		frappe.throw(_("Kho Cách Ly và Kho Bán Hàng không được trùng nhau."))

	qty_val = flt(qty)
	if qty_val <= 0:
		frappe.throw(_("Số lượng duyệt nhả phải lớn hơn 0."))

	avail_qty = flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": quarantine_wh}, "actual_qty"))
	if qty_val > avail_qty:
		frappe.throw(
			_("Tồn khả dụng của '{0}' tại Kho Cách Ly ({1}) không đủ để nhả {2}.").format(
				code, avail_qty, qty_val
			)
		)

	clean_serials = _parse_serial_list(serial_nos)
	if cint(meta.has_serial_no):
		if qty_val != int(qty_val):
			frappe.throw(_("Số lượng thiết bị theo Serial phải là số nguyên dương."))
		expected_count = int(qty_val)
		if len(clean_serials) != expected_count:
			frappe.throw(
				_("Thiết bị theo Serial '{0}' yêu cầu chọn chính xác {1} mã Serial tại Kho Cách Ly.").format(
					code, expected_count
				)
			)
		active_serials = set(
			frappe.get_all(
				"Serial No",
				filters={
					"name": ["in", clean_serials],
					"item_code": code,
					"warehouse": quarantine_wh,
					"status": "Active",
				},
				pluck="name",
			)
			or []
		)
		invalid_serials = [s for s in clean_serials if s not in active_serials]
		if invalid_serials:
			frappe.throw(
				_("Các mã Serial không khả dụng tại Kho Cách Ly: {0}").format(", ".join(invalid_serials))
			)

	company = frappe.db.get_value("Warehouse", sales_wh, "company")
	row_data = {
		"item_code": code,
		"qty": qty_val,
		"s_warehouse": quarantine_wh,
		"t_warehouse": sales_wh,
	}
	if cint(meta.has_serial_no):
		row_data["serial_no"] = "\n".join(clean_serials)
		row_data["use_serial_batch_fields"] = 1

	transfer = frappe.new_doc("Stock Entry")
	transfer.stock_entry_type = "Material Transfer"
	transfer.company = company
	transfer.remarks = f"NON-BATCH-RELEASE | Approver: {frappe.session.user} | Notes: {notes}"
	transfer.append("items", row_data)
	transfer.flags.pharma_release = f"NON-BATCH-RELEASE:{code}"
	transfer.insert()
	transfer.submit()

	return {
		"transfer": transfer.name,
		"item_code": code,
		"item_name": meta.item_name,
		"qty": qty_val,
		"uom": meta.stock_uom,
		"serial_nos": clean_serials,
		"approved_by": frappe.session.user,
		"approved_on": now_datetime(),
	}


@frappe.whitelist()
def list_disposal_entries():
	frappe.only_for(["Stock Manager", "System Manager"])
	entries = frappe.get_all(
		"Stock Entry",
		filters={
			"docstatus": 1,
			"stock_entry_type": "Material Issue",
			"remarks": ["like", "PHARMA-DISPOSAL%"],
		},
		fields=["name", "posting_date", "owner", "creation", "remarks"],
		order_by="creation desc",
		limit=30,
	)
	for se in entries:
		se["items"] = frappe.get_all(
			"Stock Entry Detail",
			filters={"parent": se.name},
			fields=["item_code", "item_name", "qty", "uom", "batch_no", "serial_no", "s_warehouse"],
			order_by="idx asc",
		)
	return entries


@frappe.whitelist()
def dispose_restricted_stock(
	warehouse: str,
	item_code: str,
	qty: float,
	reason: str,
	batch_no: str | None = None,
	serial_nos: str | list | None = None,
):
	frappe.only_for(["Stock Manager", "System Manager"])
	reason_text = (reason or "").strip()
	if not reason_text:
		frappe.throw(_("Vui lòng nhập lý do / số biên bản xuất hủy hàng."))

	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		frappe.throw(_("Configure Pharmacy Settings first."))
	settings = frappe.get_single("Pharmacy Settings")
	allowed_warehouses = {w for w in (settings.quarantine_warehouse, settings.return_warehouse) if w}
	wh = (warehouse or "").strip()
	if not wh or wh not in allowed_warehouses:
		frappe.throw(
			_(
				"Chỉ cho phép xuất hủy hàng từ Kho Cách Ly hoặc Kho Thu Hồi / Chờ Hủy (không hợp lệ: '{0}')."
			).format(wh or "")
		)

	code = (item_code or "").strip()
	if not code or not frappe.db.exists("Item", code):
		frappe.throw(_("Mặt hàng '{0}' không tồn tại.").format(code))

	meta = frappe.db.get_value(
		"Item",
		code,
		["item_name", "is_stock_item", "has_batch_no", "has_serial_no", "stock_uom"],
		as_dict=True,
	)
	if not cint(meta.is_stock_item):
		frappe.throw(_("Mặt hàng '{0}' không phải hàng tồn kho.").format(code))

	qty_val = flt(qty)
	if qty_val <= 0:
		frappe.throw(_("Số lượng xuất hủy phải lớn hơn 0."))

	clean_batch = (batch_no or "").strip()
	clean_serials = _parse_serial_list(serial_nos)
	row_data = {
		"item_code": code,
		"qty": qty_val,
		"s_warehouse": wh,
	}

	if cint(meta.has_batch_no):
		if not clean_batch or not frappe.db.exists("Batch", clean_batch):
			frappe.throw(_("Vui lòng chọn mã lô (Batch) hợp lệ để xuất hủy."))
		if frappe.db.get_value("Batch", clean_batch, "item") != code:
			frappe.throw(_("Mã lô '{0}' không thuộc mặt hàng '{1}'.").format(clean_batch, code))
		avail_qty = flt(
			get_batch_qty(
				batch_no=clean_batch,
				item_code=code,
				warehouse=wh,
				for_stock_levels=True,
				ignore_reserved_stock=True,
			)
		)
		if qty_val > avail_qty:
			frappe.throw(
				_("Tồn khả dụng của lô '{0}' tại '{1}' ({2}) không đủ để xuất hủy {3}.").format(
					clean_batch, wh, avail_qty, qty_val
				)
			)
		row_data["batch_no"] = clean_batch
		row_data["use_serial_batch_fields"] = 1
	elif cint(meta.has_serial_no):
		if qty_val != int(qty_val) or len(clean_serials) != int(qty_val):
			frappe.throw(
				_("Thiết bị theo Serial yêu cầu chọn chính xác {0} mã Serial tại '{1}'.").format(
					int(qty_val), wh
				)
			)
		active_serials = set(
			frappe.get_all(
				"Serial No",
				filters={
					"name": ["in", clean_serials],
					"item_code": code,
					"warehouse": wh,
					"status": "Active",
				},
				pluck="name",
			)
			or []
		)
		invalid = [s for s in clean_serials if s not in active_serials]
		if invalid:
			frappe.throw(_("Các mã Serial không khả dụng tại '{0}': {1}").format(wh, ", ".join(invalid)))
		row_data["serial_no"] = "\n".join(clean_serials)
		row_data["use_serial_batch_fields"] = 1
	else:
		avail_qty = flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": wh}, "actual_qty"))
		if qty_val > avail_qty:
			frappe.throw(
				_("Tồn khả dụng của '{0}' tại '{1}' ({2}) không đủ để xuất hủy {3}.").format(
					code, wh, avail_qty, qty_val
				)
			)

	company = frappe.db.get_value("Warehouse", wh, "company")
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Material Issue"
	se.company = company
	se.remarks = f"PHARMA-DISPOSAL | Approver: {frappe.session.user} | Reason: {reason_text}"
	se.append("items", row_data)
	se.flags.pharma_disposal = True
	se.insert()
	se.submit()

	return {
		"stock_entry": se.name,
		"warehouse": wh,
		"item_code": code,
		"item_name": meta.item_name,
		"batch_no": clean_batch or None,
		"serial_nos": clean_serials,
		"qty": qty_val,
		"uom": meta.stock_uom,
		"reason": reason_text,
		"approved_by": frappe.session.user,
		"approved_on": now_datetime(),
	}
