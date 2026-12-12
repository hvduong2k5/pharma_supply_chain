"""Unified backend API facade for the /pharma web portal.

All writes strictly go through standard Frappe/ERPNext Document lifecycles (.insert/.save/.submit/.cancel)
so RBAC permissions, Stock Ledger, GL Entries, FEFO bundles, and pharma_supply_chain server hooks
(quality.py, batch_controls.py, dispensing.py) remain 100% authoritative.
"""

import json
import re
from math import isfinite

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate, now_datetime, today

from pharma_supply_chain.alerts import get_near_expiry_card_count
from pharma_supply_chain.api.catalog_masters import ITEM_GROUP_MANAGE_ROLES, UOM_MANAGE_ROLES
from pharma_supply_chain.api.customers import CUSTOMER_MANAGER_ROLES, CUSTOMER_UPDATE_ROLES
from pharma_supply_chain.api.prescription_ai import (
	_allocate_fefo_batches,
	_count_available_serials,
	_find_available_serials,
	_find_fefo_batch,
	_parse_serial_list,
	_valid_fefo_batches,
	_validate_serial_qty,
	match_drug,
)
from pharma_supply_chain.api.selling_guard import assert_prescription_allowed, get_etc_items
from pharma_supply_chain.api.suppliers import SUPPLIER_CREATE_ROLES, SUPPLIER_MANAGER_ROLES
from pharma_supply_chain.batch_actions import (
	dispose_restricted_stock as _dispose_restricted_stock,
)
from pharma_supply_chain.batch_actions import (
	list_disposal_entries as _list_disposal_entries,
)
from pharma_supply_chain.batch_actions import (
	list_quarantine_non_batch_items as _list_quarantine_non_batch_items,
)
from pharma_supply_chain.batch_actions import (
	release_batch_from_form,
)
from pharma_supply_chain.batch_actions import (
	release_non_batch_item as _release_non_batch_item,
)
from pharma_supply_chain.pharma_supply_chain.report.pharma_batch_balance.pharma_batch_balance import (
	execute as run_balance_report,
)
from pharma_supply_chain.prescription_rag import get_drug_suggestions


def _require_authenticated():
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Vui lòng đăng nhập để sử dụng hệ thống."), frappe.AuthenticationError)


def _parse_json(value, default=None):
	if value is None or value == "":
		return default
	if isinstance(value, (dict, list)):
		return value
	if isinstance(value, str):
		return json.loads(value)
	return value


def _get_settings_dict():
	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		return {
			"quarantine_warehouse": "",
			"sales_warehouse": "",
			"return_warehouse": "",
			"expiry_alert_days": 90,
			"allow_pharmacist_sales_return": 0,
			"auto_submit_scan_invoice": 0,
			"enable_ai_scan": 1,
			"prescription_retention_days": 365,
		}
	doc = frappe.get_single("Pharmacy Settings")
	# Missing Singles row = not seeded yet (meta default 1); see
	# prescription_ai._ai_scan_enabled for why get_single_value is avoided.
	enable_rows = frappe.db.sql(
		"SELECT value FROM tabSingles WHERE doctype=%s AND field=%s LIMIT 1",
		("Pharmacy Settings", "enable_ai_scan"),
	)
	enable_ai_scan = cint(enable_rows[0][0]) if enable_rows else 1
	return {
		"quarantine_warehouse": doc.quarantine_warehouse or "",
		"sales_warehouse": doc.sales_warehouse or "",
		"return_warehouse": doc.return_warehouse or "",
		"expiry_alert_days": cint(doc.expiry_alert_days if doc.expiry_alert_days is not None else 90),
		"allow_pharmacist_sales_return": cint(doc.get("allow_pharmacist_sales_return")),
		"auto_submit_scan_invoice": cint(doc.get("auto_submit_scan_invoice")),
		"enable_ai_scan": enable_ai_scan,
		"prescription_retention_days": cint(doc.get("prescription_retention_days")) or 365,
	}


def _get_sales_return_roles():
	roles = ["Sales Manager", "Accounts Manager", "System Manager"]
	if frappe.db.exists("DocType", "Pharmacy Settings") and cint(
		frappe.db.get_single_value("Pharmacy Settings", "allow_pharmacist_sales_return")
	):
		roles.append("Pharma Pharmacist")
	return roles


def _expected_warehouse_company(settings):
	"""Reference company for sales-warehouse validation (#92): other configured
	warehouses first, then Global Defaults, then the first Company."""
	for wh_key in ("quarantine_warehouse", "return_warehouse"):
		wh = settings.get(wh_key)
		if wh and frappe.db.exists("Warehouse", wh):
			comp = frappe.db.get_value("Warehouse", wh, "company")
			if comp:
				return comp
	default_comp = frappe.db.get_single_value("Global Defaults", "default_company")
	if default_comp and frappe.db.exists("Company", default_comp):
		return default_comp
	return frappe.db.get_value("Company", {}, "name")


def _warehouse_validation_state(settings=None):
	"""Describe whether Pharmacy Settings.sales_warehouse is a usable sales
	warehouse: configured, exists, leaf, same company, not restricted (#92)."""
	settings = settings or _get_settings_dict()
	wh = (settings.get("sales_warehouse") or "").strip()
	state = {"warehouse": wh, "valid": False, "reason": "", "company": None}
	if not wh:
		state["reason"] = "Chưa cấu hình kho bán hàng trong Pharmacy Settings."
		return state
	if not frappe.db.exists("Warehouse", wh):
		state["reason"] = f"Kho bán hàng đã cấu hình '{wh}' không tồn tại."
		return state
	meta = frappe.get_meta("Warehouse")
	fields = ["is_group", "company"]
	optional = {}
	for fieldname in ("pharma_is_restricted_for_sale", "disabled"):
		if meta.has_field(fieldname):
			fields.append(fieldname)
			optional[fieldname] = True
	row = frappe.db.get_value("Warehouse", wh, fields, as_dict=True)
	state["company"] = row.company
	if cint(row.is_group):
		state["reason"] = (
			f"Kho bán hàng đã cấu hình '{wh}' là kho tổng (nhóm), không xuất bán trực tiếp được."
		)
	elif optional.get("pharma_is_restricted_for_sale") and cint(row.get("pharma_is_restricted_for_sale")):
		state["reason"] = f"Kho bán hàng đã cấu hình '{wh}' bị cấm bán."
	elif optional.get("disabled") and cint(row.get("disabled")):
		state["reason"] = f"Kho bán hàng đã cấu hình '{wh}' đã bị vô hiệu hóa."
	else:
		expected_company = _expected_warehouse_company(settings)
		if expected_company and row.company != expected_company:
			state["reason"] = f"Kho bán hàng đã cấu hình '{wh}' thuộc công ty khác ({row.company})."
		else:
			state["valid"] = True
	return state


def _require_valid_sales_warehouse(settings=None):
	state = _warehouse_validation_state(settings)
	if not state["valid"]:
		frappe.throw(
			_(
				"{0} Quản lý vui lòng mở Cài đặt kho (Pharmacy Settings) để cấu hình kho bán hàng hợp lệ."
			).format(state["reason"])
		)
	return state["warehouse"], state["company"]


@frappe.whitelist()
def get_sales_warehouse_config():
	"""Current validated sales-warehouse state for the invoice form (#92)."""
	_require_authenticated()
	state = _warehouse_validation_state()
	return {
		"warehouse": state["warehouse"],
		"valid": state["valid"],
		"reason": state["reason"],
		"company": state["company"],
	}


def _get_default_company(settings=None):
	settings = settings or _get_settings_dict()
	for wh_key in ("sales_warehouse", "quarantine_warehouse", "return_warehouse"):
		wh = settings.get(wh_key)
		if wh and frappe.db.exists("Warehouse", wh):
			comp = frappe.db.get_value("Warehouse", wh, "company")
			if comp:
				return comp
	default_comp = frappe.db.get_single_value("Global Defaults", "default_company")
	if default_comp and frappe.db.exists("Company", default_comp):
		return default_comp
	return frappe.db.get_value("Company", {}, "name")


def _paginate(
	doctype,
	*,
	filters=None,
	fields=None,
	order_by=None,
	limit=20,
	start=0,
	max_limit=100,
):
	"""Return a standard page: {items, total, has_next, limit, start}."""
	limit = min(max(cint(limit) or 20, 1), max_limit)
	start = max(cint(start), 0)
	total = frappe.db.count(doctype, filters or {})
	items = frappe.get_all(
		doctype,
		filters=filters,
		fields=fields,
		order_by=order_by,
		limit_start=start,
		limit_page_length=limit,
	)
	return {
		"items": items,
		"total": total,
		"has_next": start + limit < total,
		"limit": limit,
		"start": start,
	}


SELL_ROLES = (
	"Sales User",
	"Sales Manager",
	"Sales Master Manager",
	"Pharma Pharmacist",
	"Accounts User",
	"Accounts Manager",
	"System Manager",
)


def _can_record_invoice_payment():
	return bool(
		frappe.has_permission("Payment Entry", "create") and frappe.has_permission("Payment Entry", "submit")
	)


def _compute_capabilities(roles):
	role_set = set(roles or [])
	is_admin = "System Manager" in role_set
	# #112: supplier quick-create is gated by the chốt role matrix
	# (SUPPLIER_CREATE_ROLES), not only ERPNext DocPerm — Stock User must
	# see the add-supplier action on Purchase Receipts alike.
	can_create_supplier = bool(set(SUPPLIER_CREATE_ROLES).intersection(role_set))
	if not can_create_supplier and frappe.has_permission("Supplier", "create"):
		can_create_supplier = True
	can_manage_customers = False
	if set(CUSTOMER_UPDATE_ROLES).intersection(role_set):
		if frappe.has_permission("Customer", "read"):
			can_manage_customers = True
	can_disable_customers = False
	if set(CUSTOMER_MANAGER_ROLES).intersection(role_set):
		if frappe.has_permission("Customer", "write"):
			can_disable_customers = True
	return {
		"is_admin": is_admin,
		"can_manage_qc": bool({"Stock Manager", "System Manager"}.intersection(role_set)),
		"can_hold_batch": bool({"Stock Manager", "Stock User", "System Manager"}.intersection(role_set)),
		"can_edit_settings": bool({"Stock Manager", "System Manager"}.intersection(role_set)),
		"can_manage_items": bool({"Stock Manager", "Item Manager", "System Manager"}.intersection(role_set)),
		"can_manage_uoms": bool(set(UOM_MANAGE_ROLES).intersection(role_set)),
		"can_manage_item_groups": bool(set(ITEM_GROUP_MANAGE_ROLES).intersection(role_set)),
		"can_manage_customers": can_manage_customers,
		"can_disable_customers": can_disable_customers,
		"can_manage_suppliers": bool(set(SUPPLIER_MANAGER_ROLES).intersection(role_set)),
		"can_create_supplier": can_create_supplier,
		"can_buy_stock": bool(
			{
				"Stock User",
				"Purchase User",
				"Stock Manager",
				"Purchase Manager",
				"System Manager",
			}.intersection(role_set)
		),
		"can_sell": bool(set(SELL_ROLES).intersection(role_set)),
		"can_cancel_invoice": bool(
			{"Sales Manager", "Sales Master Manager", "Accounts Manager", "System Manager"}.intersection(
				role_set
			)
		),
		"can_record_payment": _can_record_invoice_payment(),
		"can_return": bool(set(_get_sales_return_roles()).intersection(role_set)),
		"can_verify_rx": bool({"Pharma Pharmacist", "System Manager"}.intersection(role_set)),
		"can_create_ai_scan": bool(set(AI_SCAN_CREATE_ROLES).intersection(role_set)),
		"can_run_alerts": bool({"Stock Manager", "Stock User", "System Manager"}.intersection(role_set)),
		"can_view_report": bool(
			{"Stock User", "Stock Manager", "Pharma Pharmacist", "System Manager"}.intersection(role_set)
		),
	}


@frappe.whitelist()
def get_portal_bootstrap():
	_require_authenticated()
	user = frappe.session.user
	roles = frappe.get_roles(user)
	user_info = (
		frappe.db.get_value(
			"User",
			user,
			["full_name", "first_name", "role_profile_name", "email"],
			as_dict=True,
		)
		or frappe._dict()
	)

	settings = _get_settings_dict()
	company = _get_default_company(settings)
	caps = _compute_capabilities(roles)

	pending_qc_count = frappe.db.count(
		"Batch",
		{"pharma_quality_status": ["in", ["Quarantine", "Hold"]], "disabled": 0},
	)
	near_expiry_count = cint(get_near_expiry_card_count().get("value"))
	open_alerts_count = frappe.db.count(
		"ToDo",
		{"status": "Open", "reference_type": "Batch"},
	)

	notifications = frappe.get_all(
		"Notification Log",
		filters={"for_user": user},
		fields=["name", "subject", "document_type", "document_name", "read", "creation"],
		order_by="creation desc",
		limit=10,
	)

	invoiced_scan_links = frappe.get_all(
		"Prescription Scan",
		filters={"scan_status": "Invoiced", "sales_invoice": ["is", "set"]},
		pluck="sales_invoice",
	)
	ai_invoiced_count = (
		frappe.db.count("Sales Invoice", {"name": ["in", invoiced_scan_links], "docstatus": 1})
		if invoiced_scan_links
		else 0
	)

	return {
		"user": {
			"id": user,
			"email": user_info.get("email") or user,
			"full_name": user_info.get("full_name") or user_info.get("first_name") or user,
			"role_profile": user_info.get("role_profile_name")
			or ("System Manager" if caps["is_admin"] else ""),
			"roles": sorted(roles),
		},
		"capabilities": caps,
		"settings": settings,
		"company": company,
		"kpis": {
			"pending_qc_count": pending_qc_count,
			"near_expiry_count": near_expiry_count,
			"open_alerts_count": open_alerts_count,
			"active_items_count": frappe.db.count("Item", {"is_stock_item": 1, "disabled": 0}),
			"pending_rx_count": frappe.db.count(
				"Prescription", {"status": ["in", ["Draft", "Pending Verification"]]}
			),
			"ai_invoiced_count": ai_invoiced_count,
		},
		"notifications": notifications,
	}


@frappe.whitelist()
def list_parties():
	_require_authenticated()
	suppliers = frappe.get_all(
		"Supplier",
		filters={"disabled": 0},
		fields=["name", "supplier_name", "supplier_group"],
		order_by="name asc",
		limit=100,
	)
	customers = frappe.get_all(
		"Customer",
		filters={"disabled": 0},
		fields=["name", "customer_name", "customer_group"],
		order_by="name asc",
		limit=100,
	)
	item_groups = frappe.get_all(
		"Item Group",
		filters={"is_group": 0},
		pluck="name",
		order_by="name asc",
		limit=100,
	)
	uoms = frappe.get_all("UOM", pluck="name", order_by="name asc", limit=100)
	warehouses = list_warehouses()
	return {
		"suppliers": suppliers,
		"customers": customers,
		"item_groups": item_groups,
		"uoms": uoms,
		"warehouses": warehouses,
	}


@frappe.whitelist()
def list_warehouses():
	_require_authenticated()
	settings = _get_settings_dict()
	company = _get_default_company(settings)
	filters = {"is_group": 0}
	if company:
		filters["company"] = company
	rows = frappe.get_all(
		"Warehouse",
		filters=filters,
		fields=["name", "warehouse_name", "company", "pharma_is_restricted_for_sale"],
		order_by="name asc",
		limit=100,
	)
	for r in rows:
		role_tag = "Normal"
		if r.name == settings["quarantine_warehouse"]:
			role_tag = "Quarantine"
		elif r.name == settings["sales_warehouse"]:
			role_tag = "Sales"
		elif r.name == settings["return_warehouse"]:
			role_tag = "Return"
		r["role_tag"] = role_tag
		qty_sum = frappe.db.sql(
			"SELECT COALESCE(SUM(actual_qty), 0) FROM `tabBin` WHERE warehouse = %s",
			(r.name,),
		)[0][0]
		r["total_qty"] = flt(qty_sum)
	return rows


def _normalize_item_uoms(uoms, stock_uom: str) -> list[dict]:
	rows = []
	seen = set()
	base_uom = (stock_uom or "").strip()
	for u in uoms or []:
		name = (u.get("uom") or "").strip()
		cf = flt(u.get("conversion_factor")) or 1.0
		if name and name not in seen:
			seen.add(name)
			rows.append({"uom": name, "conversion_factor": cf})
	if base_uom and base_uom not in seen:
		rows.insert(0, {"uom": base_uom, "conversion_factor": 1.0})
	rows.sort(key=lambda r: (flt(r["conversion_factor"]), r["uom"]))
	return rows


def _get_uom_conversion_factor(item_code: str, uom: str, stock_uom: str) -> float:
	if not uom or uom == stock_uom:
		return 1.0
	cf = frappe.db.get_value(
		"UOM Conversion Detail",
		{"parent": item_code, "parenttype": "Item", "uom": uom},
		"conversion_factor",
	)
	return flt(cf) or 1.0


NON_DRUG_ITEM_GROUPS = ("Thiết bị y tế", "Vật tư y tế")


@frappe.whitelist()
def list_items(
	search: str = "",
	item_group: str = "",
	prescription_filter: str = "",
	active_only: int = 0,
	limit: int = 20,
	start: int = 0,
	materials_only: int = 0,
):
	_require_authenticated()
	settings = _get_settings_dict()
	filters = [["is_stock_item", "=", 1]]
	if cint(materials_only):
		filters.append(["item_group", "in", list(NON_DRUG_ITEM_GROUPS)])

	if cint(active_only):
		filters.append(["disabled", "=", 0])

	if item_group:
		filters.append(["item_group", "=", item_group])

	rx_mode = (prescription_filter or "").strip().lower()
	rx_flag = ""
	if rx_mode in ("etc", "prescription", "1"):
		filters.append(["pharma_is_prescription_drug", "=", 1])
		filters.append(["item_group", "not in", list(NON_DRUG_ITEM_GROUPS)])
		rx_flag = "etc"
	elif rx_mode in ("otc", "non_prescription", "0"):
		filters.append(["pharma_is_prescription_drug", "=", 0])
		filters.append(["item_group", "not in", list(NON_DRUG_ITEM_GROUPS)])
		rx_flag = "otc"

	kw = (search or "").strip()
	or_filters = None
	like = ""
	if kw:
		# #91: user input is a literal substring, not a LIKE pattern.
		like = "%" + kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
		or_filters = [
			["item_code", "like", like],
			["item_name", "like", like],
			["pharma_active_ingredient", "like", like],
			["pharma_registration_number", "like", like],
		]

	limit = min(max(cint(limit) or 20, 1), 100)
	start = max(cint(start), 0)

	total = frappe.db.sql(
		"""select count(*) from `tabItem`
		   where is_stock_item = 1
		     and (%(active_only)s = 0 or IFNULL(disabled, 0) = 0)
		     and (%(materials_only)s = 0 or item_group in %(non_drug_groups)s)
		     and (%(item_group)s = '' or item_group = %(item_group)s)
		     and (
		          %(rx_flag)s = ''
		          or (%(rx_flag)s = 'etc' and IFNULL(pharma_is_prescription_drug, 0) = 1
		              and IFNULL(item_group, '') not in %(non_drug_groups)s)
		          or (%(rx_flag)s = 'otc' and IFNULL(pharma_is_prescription_drug, 0) = 0
		              and IFNULL(item_group, '') not in %(non_drug_groups)s)
		     )
		     and (
		          %(like)s = ''
		          or item_code like %(like)s
		          or item_name like %(like)s
		          or pharma_active_ingredient like %(like)s
		          or pharma_registration_number like %(like)s
		     )""",
		{
			"active_only": 1 if cint(active_only) else 0,
			"materials_only": 1 if cint(materials_only) else 0,
			"item_group": item_group or "",
			"rx_flag": rx_flag,
			"non_drug_groups": NON_DRUG_ITEM_GROUPS,
			"like": like,
		},
	)[0][0]

	items = frappe.get_all(
		"Item",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name as item_code",
			"item_name",
			"item_group",
			"stock_uom",
			"disabled",
			"has_batch_no",
			"has_expiry_date",
			"has_serial_no",
			"shelf_life_in_days",
			"pharma_active_ingredient",
			"pharma_strength",
			"pharma_dosage_form",
			"pharma_registration_number",
			"pharma_storage_condition",
			"pharma_manufacturer_name",
			"pharma_is_prescription_drug",
		],
		order_by="modified desc, name asc",
		limit_start=start,
		limit_page_length=limit,
	)

	codes = [it.item_code for it in items]
	prices = {}
	if codes:
		for pr in frappe.get_all(
			"Item Price",
			filters={
				"item_code": ["in", codes],
				"price_list": ["in", ["Standard Buying", "Standard Selling"]],
			},
			fields=["item_code", "price_list", "price_list_rate"],
		):
			prices.setdefault(pr.item_code, {})[pr.price_list] = flt(pr.price_list_rate)

	sales_wh = settings.get("sales_warehouse")
	quar_wh = settings.get("quarantine_warehouse")

	bin_qty = {}
	warehouses = [w for w in (sales_wh, quar_wh) if w]
	if codes and warehouses:
		for row in frappe.db.sql(
			"""select item_code, warehouse, sum(actual_qty) as qty
			   from `tabBin`
			   where item_code in %(codes)s and warehouse in %(warehouses)s
			   group by item_code, warehouse""",
			{"codes": codes, "warehouses": warehouses},
			as_dict=True,
		):
			bin_qty[(row.item_code, row.warehouse)] = flt(row.qty)

	uoms = {}
	if codes:
		for row in frappe.get_all(
			"UOM Conversion Detail",
			filters={"parent": ["in", codes], "parenttype": "Item"},
			fields=["parent", "uom", "conversion_factor"],
			order_by="conversion_factor asc",
		):
			uoms.setdefault(row.parent, []).append(
				{"uom": row.uom, "conversion_factor": row.conversion_factor}
			)

	for it in items:
		p = prices.get(it.item_code) or {}
		it["buy_rate"] = p.get("Standard Buying", 0.0)
		it["sell_rate"] = p.get("Standard Selling", 0.0)
		it["sales_qty"] = bin_qty.get((it.item_code, sales_wh), 0.0)
		it["quarantine_qty"] = bin_qty.get((it.item_code, quar_wh), 0.0)
		it["uoms"] = _normalize_item_uoms(uoms.get(it.item_code, []), it.stock_uom)
		# Sellable availability at the configured sales warehouse (#93):
		# FEFO batches only (Released, unexpired, physical minus reserved);
		# serial-managed items count Active serials instead.
		avail_qty, fefo_batch, _fefo_exp = (0.0, None, None)
		if sales_wh:
			avail_qty, fefo_batch, _fefo_exp = _find_fefo_batch(it.item_code, sales_wh)
			if cint(it.get("has_serial_no")):
				avail_qty = float(_count_available_serials(it.item_code, sales_wh))
		it["available_qty"] = flt(avail_qty)
		it["fefo_batch"] = fefo_batch

	return {
		"items": items,
		"total": total,
		"has_next": start + limit < total,
		"limit": limit,
		"start": start,
	}


@frappe.whitelist()
def search_invoice_items(search: str = "", limit: int = 20, start: int = 0, non_prescription_only: int = 0):
	"""Search sellable items with available stock at the configured sales
	warehouse for the invoice form. Disabled items are filtered before paging;
	FEFO/serial availability is checked at this warehouse, not total stock."""
	_require_authenticated()
	sales_wh, _company = _require_valid_sales_warehouse()
	bounded_limit = min(max(cint(limit) or 20, 1), 50)
	bounded_start = max(cint(start), 0)
	need = bounded_start + bounded_limit + 1
	collected = []
	scanned = 0
	offset = 0
	while len(collected) < need:
		page = list_items(search=search, active_only=1, limit=100, start=offset)
		page_items = page.get("items") or []
		if not page_items:
			break
		for it in page_items:
			scanned += 1
			if cint(it.get("disabled")):
				continue
			if cint(non_prescription_only) and cint(it.get("pharma_is_prescription_drug")):
				continue
			if flt(it.get("available_qty")) <= 0:
				continue
			collected.append(
				{
					"item_code": it["item_code"],
					"item_name": it["item_name"],
					"stock_uom": it["stock_uom"],
					"sell_rate": flt(it.get("sell_rate")),
					"uoms": it.get("uoms") or [],
					"has_batch_no": cint(it.get("has_batch_no")),
					"has_serial_no": cint(it.get("has_serial_no")),
					"pharma_active_ingredient": it.get("pharma_active_ingredient") or "",
					"pharma_strength": it.get("pharma_strength") or "",
					"pharma_dosage_form": it.get("pharma_dosage_form") or "",
					"pharma_is_prescription_drug": cint(it.get("pharma_is_prescription_drug")),
					"available_qty": flt(it.get("available_qty")),
					"fefo_batch": it.get("fefo_batch"),
				}
			)
			if len(collected) >= need:
				break
		offset += len(page_items)
		if not page.get("has_next"):
			break
	return {
		"items": collected[bounded_start : bounded_start + bounded_limit],
		"scanned": scanned,
		"has_next": len(collected) > bounded_start + bounded_limit,
		"warehouse": sales_wh,
		"limit": bounded_limit,
		"start": bounded_start,
	}


@frappe.whitelist()
def list_serial_numbers(
	search: str = "", warehouse: str = "", status: str = "", limit: int = 20, start: int = 0
):
	"""Read stock-authoritative Serial No records with normal record permissions."""
	_require_authenticated()
	frappe.has_permission("Serial No", "read", throw=True)
	filters = {}
	if warehouse:
		filters["warehouse"] = warehouse
	if status:
		filters["status"] = status
	kw = (search or "").strip()
	or_filters = (
		{field: ["like", f"%{kw}%"] for field in ("name", "item_code", "item_name", "batch_no")}
		if kw
		else None
	)
	bounded_limit = min(max(cint(limit) or 20, 1), 100)
	bounded_start = max(cint(start), 0)
	rows = frappe.get_list(
		"Serial No",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"item_code",
			"item_name",
			"batch_no",
			"warehouse",
			"status",
			"company",
			"reference_doctype",
			"reference_name",
			"posting_date",
		],
		order_by="modified desc, name asc",
		limit_start=bounded_start,
		limit_page_length=bounded_limit,
	)
	count = frappe.get_list(
		"Serial No",
		filters=filters,
		or_filters=or_filters,
		fields=[{"COUNT": "name", "as": "total"}],
		order_by="",
		limit_page_length=1,
	)
	total = cint(count[0].total) if count else 0
	return {
		"items": rows,
		"total": total,
		"has_next": bounded_start + len(rows) < total,
		"limit": bounded_limit,
		"start": bounded_start,
	}


@frappe.whitelist()
def save_item(payload: str | dict):
	_require_authenticated()
	frappe.only_for(["Stock Manager", "Item Manager", "System Manager"])
	data = frappe._dict(_parse_json(payload, {}))
	item_code = (data.get("item_code") or "").strip()
	if not item_code:
		frappe.throw(_("Mã hàng (Item Code) là bắt buộc."))

	is_existing = frappe.db.exists("Item", item_code)
	if is_existing:
		doc = frappe.get_doc("Item", item_code)
	else:
		doc = frappe.new_doc("Item")
		doc.item_code = item_code
		doc.is_stock_item = 1

	old_tracking = (cint(doc.has_batch_no), cint(doc.has_serial_no))

	for field in (
		"item_name",
		"item_group",
		"stock_uom",
		"pharma_active_ingredient",
		"pharma_strength",
		"pharma_dosage_form",
		"pharma_registration_number",
		"pharma_storage_condition",
		"pharma_manufacturer_name",
	):
		if field in data and data.get(field) is not None:
			doc.set(field, data.get(field))

	for flag_field in ("has_batch_no", "has_expiry_date", "has_serial_no", "pharma_is_prescription_drug"):
		if flag_field in data:
			doc.set(flag_field, cint(data.get(flag_field)))

	# The portal UI always sends an explicit choice. Programmatic/legacy callers may
	# omit it and keep ERPNext's own tracking flags untouched.
	if "tracking_mode" in data:
		tracking_mode = str(data.get("tracking_mode") or "").strip().lower()
		if tracking_mode == "batch":
			doc.has_batch_no, doc.has_serial_no = 1, 0
		elif tracking_mode == "serial":
			doc.has_batch_no, doc.has_serial_no = 0, 1
		elif tracking_mode == "legacy" and old_tracking == (1, 1):
			doc.has_batch_no, doc.has_serial_no = 1, 1
		else:
			frappe.throw(_("Vui lòng chọn đúng một cách theo dõi: Lô hoặc Số sê-ri."))

	tracking = (cint(doc.has_batch_no), cint(doc.has_serial_no))
	# Dual tracking is legacy data only; never create it silently from a form/API call.
	if tracking == (1, 1) and not (is_existing and old_tracking == (1, 1)):
		frappe.throw(_("Vui lòng chọn đúng một cách theo dõi: Lô hoặc Số sê-ri."))
	if is_existing and any(old_tracking) and tracking != old_tracking:
		frappe.throw(_("Không đổi cách theo dõi của mặt hàng đã quản lý lô/sê-ri. Hãy tạo mã hàng mới."))

	if cint(doc.has_batch_no):
		doc.create_new_batch = 1
	if cint(doc.has_expiry_date):
		doc.shelf_life_in_days = cint(data.get("shelf_life_in_days")) or cint(doc.shelf_life_in_days) or 730

	if isinstance(data.get("uoms"), list) and data.get("uoms"):
		doc.set("uoms", [])
		seen = set()
		# Always keep stock_uom = 1
		if doc.stock_uom:
			doc.append("uoms", {"uom": doc.stock_uom, "conversion_factor": 1})
			seen.add(doc.stock_uom)
		for u in data.get("uoms"):
			uom_name = u.get("uom")
			cf = flt(u.get("conversion_factor"))
			if uom_name and cf > 0 and uom_name not in seen:
				doc.append("uoms", {"uom": uom_name, "conversion_factor": cf})
				seen.add(uom_name)

	if doc.get("pharma_storage_condition") is not None:
		doc.pharma_storage_condition = " ".join(str(doc.pharma_storage_condition).strip().split())

	if is_existing:
		doc.save()
	else:
		doc.insert()

	for pl_name, rate_key in (("Standard Buying", "buy_rate"), ("Standard Selling", "sell_rate")):
		if (
			data.get(rate_key) is not None
			and flt(data.get(rate_key)) > 0
			and frappe.db.exists("Price List", pl_name)
		):
			rate_val = flt(data.get(rate_key))
			existing_price = frappe.db.get_value(
				"Item Price", {"item_code": doc.name, "price_list": pl_name}, "name"
			)
			if existing_price:
				frappe.db.set_value("Item Price", existing_price, "price_list_rate", rate_val)
			else:
				frappe.get_doc(
					{
						"doctype": "Item Price",
						"item_code": doc.name,
						"price_list": pl_name,
						"price_list_rate": rate_val,
						"currency": "VND",
					}
				).insert(ignore_permissions=True)

	return {"item_code": doc.name, "item_name": doc.item_name}


@frappe.whitelist(methods=["POST"])
def delete_catalog_item(name: str):
	"""Delete a catalog Item with no sellable stock and no referencing
	transactions (#112). Managers only, same roles as item management."""
	_require_authenticated()
	frappe.only_for(["Stock Manager", "Item Manager", "System Manager"])
	frappe.has_permission("Item", "delete", throw=True)
	item_code = (name or "").strip()
	if not item_code or not frappe.db.exists("Item", item_code):
		frappe.throw(_("Mặt hàng {0} không tồn tại.").format(item_code or "?"))
	total_qty = flt(
		frappe.db.sql(
			"SELECT COALESCE(SUM(actual_qty), 0) FROM `tabBin` WHERE item_code = %s",
			(item_code,),
		)[0][0]
	)
	if flt(total_qty) != 0:
		frappe.throw(
			_(
				"Không xóa được mặt hàng {0} khi còn tồn kho ({1}). Hãy dùng hàng hết trước hoặc điều chỉnh tồn kho."
			).format(item_code, flt(total_qty))
		)
	doc = frappe.get_doc("Item", item_code)
	try:
		doc.delete()
	except frappe.LinkExistsError:
		frappe.throw(
			_(
				"Không xóa được mặt hàng {0} vì đang được chứng từ khác tham chiếu. Hãy vô hiệu hóa (disable) mặt hàng thay thế."
			).format(item_code)
		)
	return {"name": item_code, "deleted": True}


@frappe.whitelist()
def list_purchase_receipts(limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Purchase Receipt", "read", throw=True)
	page = _paginate(
		"Purchase Receipt",
		fields=[
			"name",
			"supplier",
			"supplier_name",
			"company",
			"posting_date",
			"grand_total",
			"currency",
			"status",
			"docstatus",
		],
		order_by="creation desc",
		limit=limit,
		start=start,
	)
	names = [pr.name for pr in page["items"]]
	items_map = {}
	if names:
		for row in frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": ["in", names]},
			fields=[
				"parent",
				"item_code",
				"item_name",
				"qty",
				"uom",
				"rate",
				"amount",
				"warehouse",
				"batch_no",
				"serial_no",
			],
			order_by="idx asc",
		):
			items_map.setdefault(row.pop("parent"), []).append(row)
	for pr in page["items"]:
		pr["items"] = items_map.get(pr.name, [])
	return page


def _generate_batch_id(item_code: str, posting_date=None, reserved: set | None = None) -> str:
	clean_code = re.sub(r"[^A-Z0-9-]+", "-", (item_code or "ITEM").upper()).strip("-")[:20] or "ITEM"
	date_str = getdate(posting_date or today()).strftime("%Y%m%d")
	prefix = f"LOT-{clean_code}-{date_str}"
	existing = set(frappe.get_all("Batch", filters={"name": ["like", f"{prefix}-%"]}, pluck="name") or [])
	if reserved:
		existing.update(reserved)
	seq = 1
	while True:
		candidate = f"{prefix}-{seq:02d}"
		if candidate not in existing and not frappe.db.exists("Batch", candidate):
			return candidate
		seq += 1


@frappe.whitelist()
def create_purchase_receipt(payload: str | dict):
	_require_authenticated()
	frappe.only_for(["Stock User", "Purchase User", "Stock Manager", "Purchase Manager", "System Manager"])
	data = frappe._dict(_parse_json(payload, {}))
	settings = _get_settings_dict()
	company = data.get("company") or _get_default_company(settings)
	currency = frappe.db.get_value("Company", company, "default_currency") or "VND"
	quarantine_wh = settings.get("quarantine_warehouse")
	requested_wh = (data.get("warehouse") or "").strip()
	if quarantine_wh and requested_wh and requested_wh != quarantine_wh:
		frappe.throw(
			_(
				"Nhập kho mới bắt buộc đưa vào Kho Cách Ly '{0}' để chờ kiểm định QC (không được nhập trực tiếp vào '{1}')."
			).format(quarantine_wh, requested_wh),
			title=_("Quarantine Receipt Violation"),
		)
	default_wh = quarantine_wh or requested_wh
	if not default_wh:
		frappe.throw(_("Vui lòng cấu hình Kho Cách Ly trong Pharmacy Settings trước khi nhập kho."))

	requested_supplier = (data.get("supplier") or "").strip()
	if requested_supplier:
		sup_meta = frappe.db.get_value(
			"Supplier", requested_supplier, ["name", "supplier_name", "disabled"], as_dict=True
		)
		if not sup_meta:
			frappe.throw(_("Nhà cung cấp {0} không tồn tại.").format(requested_supplier))
		if cint(sup_meta.disabled):
			frappe.throw(
				_("Nhà cung cấp {0} ({1}) đã ngưng hoạt động, không thể lập phiếu nhập kho.").format(
					sup_meta.supplier_name or sup_meta.name, sup_meta.name
				)
			)
		supplier = sup_meta.name
	else:
		supplier = frappe.db.get_value("Supplier", {"disabled": 0}, "name")
	if not supplier:
		frappe.throw(_("Vui lòng chọn Nhà cung cấp (Supplier)."))

	rows = _parse_json(data.get("items"), [])
	if not rows:
		frappe.throw(_("Phiếu nhập kho cần ít nhất 1 dòng hàng hóa."))

	buying_pl = frappe.db.get_single_value("Buying Settings", "buying_price_list") or "Standard Buying"
	pr = frappe.new_doc("Purchase Receipt")
	pr.company = company
	pr.supplier = supplier
	pr.currency = currency
	pr.conversion_rate = 1
	if frappe.db.exists("Price List", buying_pl):
		pr.buying_price_list = buying_pl
		pr.price_list_currency = frappe.db.get_value("Price List", buying_pl, "currency") or currency
		pr.plc_conversion_rate = 1
	pr.posting_date = data.get("posting_date") or today()

	created_batches = set()
	resolved_batches = []
	today_date = getdate(today())

	for r in rows:
		item_code = (r.get("item_code") or "").strip()
		qty = flt(r.get("qty"))
		if not item_code or qty <= 0:
			frappe.throw(_("Mỗi dòng nhập kho phải có Mã hàng và Số lượng > 0."))
		item_meta = frappe.db.get_value(
			"Item",
			item_code,
			["stock_uom", "has_batch_no", "has_serial_no", "shelf_life_in_days"],
			as_dict=True,
		)
		if not item_meta:
			frappe.throw(_("Không tìm thấy mặt hàng {0}.").format(item_code))

		wh = r.get("warehouse") or default_wh
		chosen_uom = (r.get("uom") or item_meta.stock_uom or "").strip()
		rate = flt(r.get("rate"))
		if rate <= 0:
			base_rate = flt(
				frappe.db.get_value(
					"Item Price", {"item_code": item_code, "price_list": "Standard Buying"}, "price_list_rate"
				)
			)
			rate = base_rate * _get_uom_conversion_factor(item_code, chosen_uom, item_meta.stock_uom)

		entry = {
			"item_code": item_code,
			"qty": qty,
			"uom": chosen_uom,
			"rate": rate,
			"warehouse": wh,
		}

		batch_id = (r.get("batch_no") or "").strip()
		if cint(item_meta.has_batch_no):
			if not batch_id:
				batch_id = _generate_batch_id(item_code, pr.posting_date, reserved=created_batches)

			if frappe.db.exists("Batch", batch_id):
				existing_batch = frappe.db.get_value(
					"Batch",
					batch_id,
					["item", "pharma_quality_status", "expiry_date"],
					as_dict=True,
				)
				if existing_batch.item != item_code:
					frappe.throw(
						_("Mã lô '{0}' thuộc mặt hàng '{1}', không khớp với '{2}'.").format(
							batch_id, existing_batch.item, item_code
						)
					)
				if existing_batch.pharma_quality_status == "Recalled":
					frappe.throw(
						_("Lô '{0}' đã bị thu hồi (Recalled), không thể nhập thêm vào kho.").format(batch_id)
					)
				if existing_batch.expiry_date and getdate(existing_batch.expiry_date) <= today_date:
					frappe.throw(
						_("Lô '{0}' đã hết hạn sử dụng ({1}), không thể nhập kho.").format(
							batch_id, existing_batch.expiry_date
						)
					)
			else:
				raw_exp = (
					(r.get("expiry_date") or "").strip()
					if isinstance(r.get("expiry_date"), str)
					else r.get("expiry_date")
				)
				if raw_exp:
					exp_date = getdate(raw_exp)
				elif cint(item_meta.shelf_life_in_days) > 0:
					exp_date = getdate(add_days(today_date, cint(item_meta.shelf_life_in_days)))
				else:
					frappe.throw(
						_("Vui lòng nhập Hạn sử dụng (Expiry Date) cho lô mới của mặt hàng '{0}'.").format(
							item_code
						)
					)
				if exp_date <= today_date:
					frappe.throw(
						_("Hạn sử dụng của lô mới '{0}' ({1}) phải lớn hơn ngày hôm nay.").format(
							batch_id, exp_date
						)
					)
				frappe.get_doc(
					{
						"doctype": "Batch",
						"batch_id": batch_id,
						"item": item_code,
						"expiry_date": exp_date,
						"pharma_quality_status": "Quarantine",
					}
				).insert(ignore_permissions=True)
				created_batches.add(batch_id)

			entry["batch_no"] = batch_id
			entry["use_serial_batch_fields"] = 1
			resolved_batches.append(batch_id)

		serial_no = (r.get("serial_no") or "").strip()
		if item_meta.has_serial_no and serial_no:
			entry["serial_no"] = serial_no
			entry["use_serial_batch_fields"] = 1

		pr.append("items", entry)

	pr.insert()
	if cint(data.get("submit", 1)):
		pr.submit()

	return {
		"name": pr.name,
		"docstatus": pr.docstatus,
		"status": pr.status,
		"batches": resolved_batches,
	}


@frappe.whitelist()
def list_batches(status: str = "", search: str = "", limit: int = 20, start: int = 0):
	_require_authenticated()
	settings = _get_settings_dict()
	filters = {}
	if status:
		filters["pharma_quality_status"] = status

	kw = (search or "").strip()
	or_filters = None
	if kw:
		like = f"%{kw}%"
		or_filters = [["name", "like", like], ["item", "like", like], ["item_name", "like", like]]

	limit = min(max(cint(limit) or 20, 1), 100)
	start = max(cint(start), 0)
	if or_filters:
		total = frappe.db.sql(
			"""select count(*) from `tabBatch`
			   where (%(status)s = '' or pharma_quality_status = %(status)s)
			     and (name like %(like)s or item like %(like)s or item_name like %(like)s)""",
			{"status": status or "", "like": f"%{kw}%"},
		)[0][0]
	else:
		total = frappe.db.count("Batch", filters)

	batches = frappe.get_all(
		"Batch",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"batch_id",
			"item",
			"item_name",
			"stock_uom",
			"expiry_date",
			"disabled",
			"pharma_quality_status",
			"pharma_approved_by",
			"pharma_approved_on",
			"pharma_hold_reason",
		],
		order_by="modified desc",
		limit_start=start,
		limit_page_length=limit,
	)

	today_date = getdate()
	q_wh = settings.get("quarantine_warehouse")
	s_wh = settings.get("sales_warehouse")
	r_wh = settings.get("return_warehouse")

	for b in batches:
		b["days_to_expiry"] = date_diff(b.expiry_date, today_date) if b.expiry_date else None
		b["quarantine_qty"] = (
			flt(
				get_batch_qty(
					batch_no=b.name,
					item_code=b.item,
					warehouse=q_wh,
					for_stock_levels=True,
					ignore_reserved_stock=True,
				)
			)
			if q_wh
			else 0.0
		)
		b["sales_qty"] = (
			flt(
				get_batch_qty(
					batch_no=b.name,
					item_code=b.item,
					warehouse=s_wh,
					for_stock_levels=True,
					ignore_reserved_stock=True,
				)
			)
			if s_wh
			else 0.0
		)
		b["return_qty"] = (
			flt(
				get_batch_qty(
					batch_no=b.name,
					item_code=b.item,
					warehouse=r_wh,
					for_stock_levels=True,
					ignore_reserved_stock=True,
				)
			)
			if r_wh
			else 0.0
		)
	return {
		"items": batches,
		"total": total,
		"has_next": start + limit < total,
		"limit": limit,
		"start": start,
	}


@frappe.whitelist()
def get_batch_detail(batch_no: str):
	_require_authenticated()
	if not batch_no or not frappe.db.exists("Batch", batch_no):
		frappe.throw(_("Batch {0} does not exist").format(batch_no), frappe.DoesNotExistError)

	b = frappe.get_doc("Batch", batch_no)
	item_meta = (
		frappe.db.get_value(
			"Item",
			b.item,
			["item_name", "stock_uom", "pharma_active_ingredient", "pharma_strength", "pharma_dosage_form"],
			as_dict=True,
		)
		or frappe._dict()
	)

	warehouses = list_warehouses()
	balances = []
	for wh in warehouses:
		qty = flt(
			get_batch_qty(
				batch_no=b.name,
				item_code=b.item,
				warehouse=wh["name"],
				for_stock_levels=True,
				ignore_reserved_stock=True,
			)
		)
		if qty != 0 or wh["role_tag"] in ("Quarantine", "Sales", "Return"):
			balances.append(
				{
					"warehouse": wh["name"],
					"role_tag": wh["role_tag"],
					"restricted": cint(wh["pharma_is_restricted_for_sale"]),
					"qty": qty,
				}
			)

	releases = frappe.get_all(
		"Pharma Batch Release",
		filters={"batch_no": b.name},
		fields=["name", "qty", "inspection_notes", "transfer", "docstatus", "owner", "creation"],
		order_by="creation desc",
	)

	recall_rows = frappe.get_all(
		"Drug Recall Batch",
		filters={"batch_no": b.name},
		fields=["parent"],
	)
	recall_names = [r.parent for r in recall_rows]
	recalls = (
		frappe.get_all(
			"Drug Recall",
			filters={"name": ["in", recall_names]},
			fields=["name", "reason", "approved_by", "docstatus", "creation"],
			order_by="creation desc",
		)
		if recall_names
		else []
	)

	return {
		"batch": {
			"name": b.name,
			"batch_id": b.batch_id,
			"item": b.item,
			"item_name": item_meta.get("item_name") or b.item_name or b.item,
			"stock_uom": item_meta.get("stock_uom") or b.stock_uom or "Viên",
			"active_ingredient": item_meta.get("pharma_active_ingredient") or "",
			"strength": item_meta.get("pharma_strength") or "",
			"expiry_date": b.expiry_date,
			"days_to_expiry": date_diff(b.expiry_date, getdate()) if b.expiry_date else None,
			"disabled": cint(b.disabled),
			"pharma_quality_status": b.pharma_quality_status or "Quarantine",
			"pharma_approved_by": b.pharma_approved_by,
			"pharma_approved_on": b.pharma_approved_on,
			"pharma_hold_reason": b.pharma_hold_reason,
		},
		"balances": balances,
		"releases": releases,
		"recalls": recalls,
	}


@frappe.whitelist()
def list_batch_releases(limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Pharma Batch Release", "read", throw=True)
	page = _paginate(
		"Pharma Batch Release",
		fields=["name", "batch_no", "qty", "inspection_notes", "transfer", "docstatus", "owner", "creation"],
		order_by="creation desc",
		limit=limit,
		start=start,
	)
	batch_names = [r.batch_no for r in page["items"] if r.batch_no]
	info = {}
	if batch_names:
		for row in frappe.get_all(
			"Batch",
			filters={"name": ["in", batch_names]},
			fields=["name", "item", "item_name", "stock_uom", "expiry_date"],
		):
			info[row.name] = row
	for r in page["items"]:
		b = info.get(r.batch_no) or frappe._dict()
		r["item"] = b.get("item") or ""
		r["item_name"] = b.get("item_name") or ""
		r["uom"] = b.get("stock_uom") or ""
		r["expiry_date"] = b.get("expiry_date")
	return page


@frappe.whitelist()
def create_batch_release(batch_no: str, qty: float, inspection_notes: str = ""):
	_require_authenticated()
	return release_batch_from_form(batch_no=batch_no, qty=qty, inspection_notes=inspection_notes)


@frappe.whitelist()
def list_quarantine_non_batch_items():
	_require_authenticated()
	return _list_quarantine_non_batch_items()


@frappe.whitelist()
def release_non_batch_item(
	item_code: str,
	qty: float,
	inspection_notes: str = "",
	serial_nos: str | list | None = None,
):
	_require_authenticated()
	return _release_non_batch_item(
		item_code=item_code,
		qty=qty,
		inspection_notes=inspection_notes,
		serial_nos=serial_nos,
	)


@frappe.whitelist()
def list_drug_recalls(limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Drug Recall", "read", throw=True)
	page = _paginate(
		"Drug Recall",
		fields=["name", "reason", "approved_by", "docstatus", "owner", "creation"],
		order_by="creation desc",
		limit=limit,
		start=start,
	)
	names = [rec.name for rec in page["items"]]
	batches_map = {}
	if names:
		for row in frappe.get_all(
			"Drug Recall Batch",
			filters={"parent": ["in", names]},
			fields=["parent", "item_code", "batch_no"],
			order_by="idx asc",
		):
			batches_map.setdefault(row.pop("parent"), []).append(row)
	for rec in page["items"]:
		rec["batches"] = batches_map.get(rec.name, [])
	return page


@frappe.whitelist()
def create_drug_recall(reason: str, batches: str | list):
	_require_authenticated()
	frappe.only_for(["Stock Manager", "System Manager"])
	batch_rows = _parse_json(batches, [])
	if not batch_rows:
		frappe.throw(_("Vui lòng chọn ít nhất 1 lô thuốc bị ảnh hưởng."))
	clean_rows = []
	for r in batch_rows:
		b_no = (r.get("batch_no") or "").strip()
		if not b_no:
			continue
		item_code = (r.get("item_code") or "").strip() or frappe.db.get_value("Batch", b_no, "item")
		clean_rows.append({"item_code": item_code, "batch_no": b_no})
	if not clean_rows:
		frappe.throw(_("Vui lòng chọn ít nhất 1 lô thuốc hợp lệ."))

	doc = frappe.get_doc(
		{
			"doctype": "Drug Recall",
			"reason": (reason or "").strip(),
			"batches": clean_rows,
		}
	)
	doc.insert()
	doc.submit()
	return {
		"name": doc.name,
		"approved_by": doc.approved_by,
		"batches_count": len(clean_rows),
		"transfer": doc.flags.get("recall_transfer"),
	}


@frappe.whitelist()
def list_disposal_entries():
	_require_authenticated()
	return _list_disposal_entries()


@frappe.whitelist()
def dispose_restricted_stock(
	warehouse: str,
	item_code: str,
	qty: float,
	reason: str,
	batch_no: str | None = None,
	serial_nos: str | list | None = None,
):
	_require_authenticated()
	return _dispose_restricted_stock(
		warehouse=warehouse,
		item_code=item_code,
		qty=qty,
		reason=reason,
		batch_no=batch_no,
		serial_nos=serial_nos,
	)


@frappe.whitelist()
def list_prescriptions(status: str = "", available_only: int = 0, limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Prescription", "read", throw=True)
	filters = {}
	if status:
		filters["status"] = status
	if cint(available_only):
		filters["sales_invoice"] = ["is", "not set"]
	page = _paginate(
		"Prescription",
		filters=filters,
		fields=[
			"name",
			"prescription_date",
			"patient_name",
			"customer",
			"prescriber_name",
			"attachment",
			"consent_given",
			"source_scan",
			"partial_dispense_reason",
			"status",
			"verified_by",
			"verified_on",
			"sales_invoice",
			"creation",
		],
		order_by="creation desc",
		limit=limit,
		start=start,
	)
	names = [rx.name for rx in page["items"]]
	items_map = {}
	if names:
		for row in frappe.get_all(
			"Prescription Item",
			filters={"parent": ["in", names]},
			fields=["parent", "item_code", "prescribed_qty", "uom", "instructions"],
			order_by="idx asc",
		):
			items_map.setdefault(row.pop("parent"), []).append(row)
	for rx in page["items"]:
		rx["items"] = items_map.get(rx.name, [])
	return page


@frappe.whitelist()
def create_prescription(payload: str | dict):
	_require_authenticated()
	frappe.has_permission("Prescription", "create", throw=True)
	data = frappe._dict(_parse_json(payload, {}))
	items = _parse_json(data.get("items"), [])
	if not (data.get("patient_name") or "").strip():
		frappe.throw(_("Vui lòng nhập họ tên bệnh nhân."))
	if not items:
		frappe.throw(_("Đơn thuốc cần ít nhất 1 dòng thuốc."))

	rx_rows = []
	for r in items:
		code = (r.get("item_code") or "").strip()
		qty = flt(r.get("prescribed_qty") or r.get("qty"))
		if not code or not isfinite(qty) or qty <= 0:
			frappe.throw(_("Mỗi dòng đơn thuốc phải có mã thuốc và số lượng lớn hơn 0."))
		uom = r.get("uom") or frappe.db.get_value("Item", code, "stock_uom") or "Viên"
		rx_rows.append(
			{
				"item_code": code,
				"prescribed_qty": qty,
				"uom": uom,
				"instructions": r.get("instructions") or "",
			}
		)

	doc = frappe.get_doc(
		{
			"doctype": "Prescription",
			"naming_series": "RX-.YYYY.-.#####",
			"prescription_date": data.get("prescription_date") or today(),
			"patient_name": (data.get("patient_name") or "").strip(),
			"prescriber_name": (data.get("prescriber_name") or "").strip(),
			"attachment": data.get("attachment") or None,
			"consent_given": 1 if cint(data.get("consent_given")) else 0,
			"partial_dispense_reason": (data.get("partial_dispense_reason") or "").strip() or None,
			"customer": data.get("customer") or None,
			"status": "Pending Verification",
			"items": rx_rows,
		}
	)
	doc.insert()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def verify_prescription(name: str):
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	if not doc.items:
		frappe.throw(_("Đơn thuốc chưa có dòng thuốc nào."))
	doc.status = "Verified"
	doc.save()
	return {
		"name": doc.name,
		"status": doc.status,
		"verified_by": doc.verified_by,
		"verified_on": doc.verified_on,
	}


@frappe.whitelist()
def list_prescription_scans(limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Prescription Scan", "read", throw=True)
	return _paginate(
		"Prescription Scan",
		fields=[
			"name",
			"patient_name",
			"customer",
			"prescription_image",
			"consent_given",
			"consent_by",
			"consent_on",
			"source_file_mime",
			"source_file_size",
			"retention_until",
			"interaction_check_status",
			"partial_sale_reason",
			"scan_status",
			"ai_mode",
			"verified_by_pharmacist",
			"verified_by",
			"verified_on",
			"prescription",
			"sales_invoice",
			"creation",
		],
		order_by="creation desc",
		limit=limit,
		start=start,
	)


@frappe.whitelist()
def get_prescription_scan(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Prescription Scan", name)
	doc.check_permission("read")
	data = doc.as_dict()
	# Refresh stock for display from the selected OCR-stage item; skipped rows remain unassigned.
	if doc.get("workflow_state") == "Matching":
		sales_wh = _get_settings_dict().get("sales_warehouse")
		if sales_wh:
			for row in data.get("items") or []:
				item_code = row.get("matched_item") or row.get("review_selected_item")
				if not item_code or not frappe.db.exists("Item", item_code):
					continue
				available, batch, expiry = _find_fefo_batch(item_code, sales_wh)
				meta = frappe.db.get_value("Item", item_code, ["has_serial_no", "stock_uom"], as_dict=True)
				if cint(meta.has_serial_no):
					available = flt(_count_available_serials(item_code, sales_wh))
				row["available_qty"] = flt(available)
				row["suggested_batch"] = batch
				row["batch_expiry"] = expiry
				row["uom"] = row.get("uom") or meta.stock_uom
	return data


# Roles allowed to create AI scan sessions / start OCR. Manager-only
# users (Sales Manager, Sales Master Manager) are view-only for scans.
AI_SCAN_CREATE_ROLES = ("Pharma Pharmacist", "Sales User", "System Manager")


def _assert_can_create_ai_scan():
	if frappe.session.user == "Administrator":
		return
	if not set(AI_SCAN_CREATE_ROLES).intersection(frappe.get_roles()):
		frappe.throw(
			_("Quản lý chỉ được xem phiên quét đơn thuốc, không tạo phiên quét AI mới."),
			frappe.PermissionError,
		)


@frappe.whitelist()
def create_prescription_scan(
	patient_name: str = "",
	customer: str = "",
	prescription_image: str = "",
	consent_given: int = 0,
	consent_note: str = "",
):
	_require_authenticated()
	_assert_can_create_ai_scan()
	frappe.has_permission("Prescription Scan", "create", throw=True)
	# #109: patient name is extracted by OCR after the scan starts; creating
	# the session without a typed name is allowed (confirmation is gated later).
	doc = frappe.get_doc(
		{
			"doctype": "Prescription Scan",
			"patient_name": (patient_name or "").strip(),
			"customer": customer or None,
			"prescription_image": (prescription_image or "").strip() or None,
			"consent_given": 1 if cint(consent_given) else 0,
			"consent_note": (consent_note or "").strip(),
		}
	)
	doc.insert()
	return doc.as_dict()


@frappe.whitelist()
def update_prescription_scan(
	name: str,
	prescription_image: str | None = None,
	customer: str | None = None,
	patient_name: str | None = None,
	items: str | list | None = None,
	consent_given: int | None = None,
	consent_note: str | None = None,
	partial_sale_reason: str | None = None,
	expected_modified: str | None = None,
):
	_require_authenticated()
	doc = frappe.get_doc("Prescription Scan", name)
	doc.check_permission("write")
	if doc.get("ocr_attempt"):
		from pharma_supply_chain.scan_review import locked_doc

		doc = locked_doc(name, expected_modified)
		if items is not None and doc.get("workflow_state") != "Matching":
			frappe.throw(_("Sửa trích xuất qua OCR Review; chọn mã thuốc ở bước Matching."))
	settings = _get_settings_dict()
	sales_wh = settings.get("sales_warehouse")
	before_patient_name = doc.get("patient_name") or ""
	patient_name_confirmed = False

	if prescription_image is not None:
		doc.prescription_image = (prescription_image or "").strip() or None
	if customer is not None:
		doc.customer = customer or None
	if patient_name is not None:
		if doc.workflow_state in ("Queued", "OCR Running"):
			frappe.throw(_("Chỉ sửa tên bệnh nhân sau khi OCR hoàn tất."))
		if (doc.prescription or doc.sales_invoice) and (patient_name or "").strip() != (
			doc.patient_name or ""
		).strip():
			frappe.throw(_("Không thể đổi bệnh nhân sau khi đã tạo đơn thuốc hoặc hóa đơn."))
		doc.patient_name = (patient_name or "").strip()
		# #109: a pharmacist/manager submitting a name through the portal
		# form confirms it (flag cleared + audited at save time below).
		if (
			doc.get("ocr_attempt")
			and doc.patient_name
			and {"Pharma Pharmacist", "System Manager"}.intersection(frappe.get_roles())
		):
			patient_name_confirmed = True
	if consent_given is not None:
		doc.consent_given = 1 if cint(consent_given) else 0
	if consent_note is not None:
		doc.consent_note = (consent_note or "").strip()
	if partial_sale_reason is not None:
		doc.partial_sale_reason = (partial_sale_reason or "").strip()

	parsed_items = _parse_json(items, None)
	if isinstance(parsed_items, list):
		if doc.prescription:
			existing_sig = [
				(
					(r.matched_item or "").strip(),
					flt(r.qty) or 1,
					(r.uom or "").strip(),
					(r.get("resolution_status") or ("Matched" if r.matched_item else "Unresolved")).strip(),
					(r.get("resolution_reason") or "").strip(),
				)
				for r in doc.items
			]
			incoming_sig = []
			for r in parsed_items:
				matched = (r.get("matched_item") or "").strip()
				uom = (r.get("uom") or "").strip()
				if not uom and matched and frappe.db.exists("Item", matched):
					uom = frappe.db.get_value("Item", matched, "stock_uom") or ""
				res_status = (
					"Matched"
					if matched
					else (
						"Skipped" if (r.get("resolution_status") or "").strip() == "Skipped" else "Unresolved"
					)
				)
				incoming_sig.append(
					(
						matched,
						flt(r.get("qty")) or 1,
						uom,
						res_status,
						(r.get("resolution_reason") or "").strip(),
					)
				)
			if incoming_sig != existing_sig:
				frappe.throw(
					_(
						"Đơn thuốc {0} đã được tạo — không thể sửa danh sách thuốc trên phiên quét. "
						"Hãy cập nhật trực tiếp trên Đơn thuốc."
					).format(doc.prescription),
					title=_("Phiên quét đã khóa theo Đơn thuốc"),
				)
			parsed_items = None

	if isinstance(parsed_items, list):
		original_rows = {row.name: row for row in doc.items}
		doc.set("items", [])
		for r in parsed_items:
			original = original_rows.get(r.get("name")) if doc.get("ocr_attempt") else None
			if doc.get("ocr_attempt") and not original:
				frappe.throw(_("Thiếu định danh dòng OCR; tải lại phiên quét."))
			matched = (r.get("matched_item") or "").strip() or None
			res_status = (
				"Skipped"
				if (r.get("resolution_status") or "").strip() == "Skipped"
				else ("Matched" if matched else "Unresolved")
			)
			# Keep the pharmacist's OCR-stage choice for display/stock context when
			# the row is skipped; it must not become a dispensed matched item.
			stock_item = matched
			if res_status == "Skipped" and original:
				stock_item = original.get("review_selected_item") or original.get("matched_item") or None
			uom = r.get("uom")
			qty = flt(r.get("qty")) if doc.get("ocr_attempt") else (flt(r.get("qty")) or 1)
			avail, fefo_batch, fefo_exp = 0.0, None, None
			is_etc = 0
			serial_no_str = ""
			if stock_item and frappe.db.exists("Item", stock_item):
				meta = frappe.db.get_value(
					"Item",
					stock_item,
					["stock_uom", "pharma_is_prescription_drug", "has_batch_no", "has_serial_no"],
					as_dict=True,
				)
				uom = uom or meta.stock_uom
				is_etc = cint(meta.pharma_is_prescription_drug)
				if sales_wh:
					avail, fefo_batch, fefo_exp = _find_fefo_batch(stock_item, sales_wh)
				if matched and cint(meta.has_serial_no):
					needed_serials = _validate_serial_qty(matched, qty)
					manual_serials = _parse_serial_list(r.get("serial_no"))
					if manual_serials:
						serial_no_str = "\n".join(manual_serials)
					elif sales_wh:
						batch_filter = fefo_batch if cint(meta.has_batch_no) else None
						serial_no_str = "\n".join(
							_find_available_serials(matched, sales_wh, needed_serials, batch_no=batch_filter)
						)
					if not cint(meta.has_batch_no) and sales_wh:
						avail = float(_count_available_serials(matched, sales_wh))
			extracted_name = r.get("extracted_drug_name") or matched or _("Unknown Drug")
			match_result = match_drug(extracted_name, limit=5)
			match_candidates = match_result["candidates"]
			cands = get_drug_suggestions(
				extracted_name,
				match_candidates,
				selected_code=matched,
				limit=5,
				warehouse=sales_wh,
				required_qty=qty,
			)
			stock_status = "No Match" if not matched else "Unknown"
			shortage_qty = 0.0
			if matched and sales_wh:
				from pharma_supply_chain.inventory_availability import summarize_availability

				summary = summarize_availability(matched, sales_wh, qty)
				stock_status = summary["stock_status"]
				shortage_qty = summary["shortage_qty"]
			cand_json = json.dumps(cands, ensure_ascii=False) if cands else ""
			# AI-R4.1 (#61): keep the deterministic result for unchanged rows;
			# a pharmacist pick at Matching is recorded as Manual.
			if original and matched == (original.get("matched_item") or None):
				match_status = original.get("match_status") or ("Exact" if matched else "No Match")
				match_score = original.get("match_score") or 0
				match_reason = original.get("match_reason") or ""
			elif matched:
				match_status = "Manual"
				match_score = 100
				match_reason = "Pharmacist selected at Matching"
			else:
				match_status = match_result["status"]
				match_score = cint(match_result.get("score"))
				match_reason = (
					match_result.get("reason") or "No catalog item reached the auto-match threshold"
				)
			doc.append(
				"items",
				{
					**(
						{
							key: original.get(key)
							for key in (
								"name",
								"page",
								"bbox",
								"field_confidence",
								"needs_review",
								"reviewed",
								"unreadable",
								"review_reason",
								"review_selected_item",
								"match_status",
								"match_score",
								"match_reason",
							)
						}
						if original
						else {}
					),
					"extracted_drug_name": extracted_name,
					"dosage_instruction": r.get("dosage_instruction") or "",
					"qty": qty,
					"matched_item": matched,
					"resolution_status": res_status,
					"resolution_reason": (r.get("resolution_reason") or "").strip(),
					"substitution_reason": (r.get("substitution_reason") or "").strip(),
					"candidate_items": cand_json,
					"match_status": match_status,
					"match_score": match_score,
					"match_reason": match_reason,
					"uom": uom,
					"available_qty": avail,
					"stock_status": stock_status,
					"shortage_qty": shortage_qty,
					"suggested_batch": fefo_batch,
					"batch_expiry": fefo_exp,
					"serial_no": serial_no_str,
					"is_prescription_drug": is_etc,
				},
			)

	if patient_name_confirmed:
		from pharma_supply_chain.scan_review import audit, save_internal

		doc.patient_name_needs_review = 0
		audit(
			doc,
			"patient_name_correction",
			{"patient_name": before_patient_name},
			{"patient_name": doc.patient_name, "reason": "portal_confirm"},
		)
		save_internal(doc)
	else:
		doc.save()
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def verify_prescription_scan(name: str, verified: int = 1, expected_modified: str | None = None):
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	doc = frappe.get_doc("Prescription Scan", name)
	doc.check_permission("write")
	if doc.get("ocr_attempt"):
		from pharma_supply_chain.scan_review import locked_doc

		doc = locked_doc(name, expected_modified)
	doc.verified_by_pharmacist = 1 if cint(verified) else 0
	doc.save()
	return doc.as_dict()


@frappe.whitelist()
def list_sales_invoices(is_return: int | str | None = None, limit: int = 20, start: int = 0):
	_require_authenticated()
	frappe.has_permission("Sales Invoice", "read", throw=True)
	filters = {}
	if is_return is not None and is_return != "":
		filters["is_return"] = cint(is_return)

	page = _paginate(
		"Sales Invoice",
		filters=filters,
		fields=[
			"name",
			"customer",
			"customer_name",
			"company",
			"posting_date",
			"grand_total",
			"outstanding_amount",
			"currency",
			"status",
			"docstatus",
			"is_return",
			"is_pos",
			"return_against",
			"update_stock",
			"pharma_prescription",
			"creation",
		],
		order_by="creation desc",
		limit=limit,
		start=start,
	)
	names = [inv.name for inv in page["items"]]
	items_map = {}
	if names:
		item_rows = frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": ["in", names]},
			fields=[
				"parent",
				"item_code",
				"item_name",
				"qty",
				"uom",
				"rate",
				"amount",
				"warehouse",
				"batch_no",
				"serial_no",
				"serial_and_batch_bundle",
			],
			order_by="idx asc",
		)
		bundle_names = [
			row.serial_and_batch_bundle
			for row in item_rows
			if row.serial_and_batch_bundle and not row.batch_no
		]
		bundle_batches = {}
		if bundle_names:
			for row in frappe.get_all(
				"Serial and Batch Entry",
				filters={"parent": ["in", bundle_names]},
				fields=["parent", "batch_no"],
			):
				if row.batch_no:
					bundle_batches.setdefault(row.parent, []).append(row.batch_no)
		for row in item_rows:
			if not row.batch_no and row.serial_and_batch_bundle:
				row["resolved_batches"] = bundle_batches.get(row.serial_and_batch_bundle, [])
			else:
				row["resolved_batches"] = [row.batch_no] if row.batch_no else []
			items_map.setdefault(row.pop("parent"), []).append(row)
	for inv in page["items"]:
		inv["items"] = items_map.get(inv.name, [])
	return page


@frappe.whitelist()
def create_sales_invoice(payload: str | dict):
	_require_authenticated()
	frappe.has_permission("Sales Invoice", "create", throw=True)
	data = frappe._dict(_parse_json(payload, {}))
	settings = _get_settings_dict()
	# AI-R4 follow-up (#92): invoices may only leave the configured sales
	# warehouse; a payload naming any other warehouse is rejected outright.
	sales_wh, sales_company = _require_valid_sales_warehouse(settings)
	payload_company = (data.get("company") or "").strip()
	if payload_company and sales_company and payload_company != sales_company:
		frappe.throw(
			_("Công ty trên hóa đơn ({0}) không khớp công ty của kho bán hàng đã cấu hình ({1}).").format(
				payload_company, sales_company
			)
		)
	company = sales_company or payload_company or _get_default_company(settings)
	currency = frappe.db.get_value("Company", company, "default_currency") or "VND"
	payload_wh = (data.get("warehouse") or "").strip()
	if payload_wh and payload_wh != sales_wh:
		frappe.throw(
			_(
				"Hóa đơn chỉ được xuất từ kho bán hàng đã cấu hình ({0}); kho gửi lên ({1}) bị từ chối."
			).format(sales_wh, payload_wh)
		)
	default_wh = sales_wh
	customer = (data.get("customer") or "").strip()
	if not customer:
		frappe.throw(_("Vui lòng chọn Khách hàng."))
	if not frappe.db.exists("Customer", {"name": customer, "disabled": 0}):
		frappe.throw(_("Khách hàng {0} không tồn tại hoặc đã bị vô hiệu hóa.").format(customer))

	rows = _parse_json(data.get("items"), [])
	if not rows:
		frappe.throw(_("Hóa đơn bán cần ít nhất 1 dòng hàng hóa."))

	selling_pl = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
	inv = frappe.new_doc("Sales Invoice")
	inv.company = company
	inv.customer = customer
	inv.currency = currency
	inv.conversion_rate = 1
	if frappe.db.exists("Price List", selling_pl):
		inv.selling_price_list = selling_pl
		inv.price_list_currency = frappe.db.get_value("Price List", selling_pl, "currency") or currency
		inv.plc_conversion_rate = 1
	inv.posting_date = data.get("posting_date") or today()
	inv.due_date = data.get("due_date") or inv.posting_date
	inv.update_stock = cint(data.get("update_stock", 1))
	if default_wh:
		inv.set_warehouse = default_wh
	if data.get("pharma_prescription"):
		inv.pharma_prescription = data.get("pharma_prescription")
	partial_reason = (data.get("pharma_partial_sale_reason") or data.get("partial_sale_reason") or "").strip()
	if partial_reason:
		inv.pharma_partial_sale_reason = partial_reason

	for r in rows:
		item_code = (r.get("item_code") or "").strip()
		qty = flt(r.get("qty"))
		if not item_code or qty <= 0:
			frappe.throw(_("Mỗi dòng bán hàng phải có Mã hàng và Số lượng > 0."))
		row_wh = (r.get("warehouse") or "").strip()
		if row_wh and row_wh != sales_wh:
			frappe.throw(
				_("Dòng {0} gửi kho ({1}) khác kho bán hàng đã cấu hình ({2}); giao dịch bị từ chối.").format(
					item_code, row_wh, sales_wh
				)
			)
		stock_uom = frappe.db.get_value("Item", item_code, "stock_uom") or "Viên"
		chosen_uom = (r.get("uom") or stock_uom).strip()
		rate = flt(r.get("rate"))
		if rate <= 0:
			base_rate = flt(
				frappe.db.get_value(
					"Item Price",
					{"item_code": item_code, "price_list": "Standard Selling"},
					"price_list_rate",
				)
			)
			rate = base_rate * _get_uom_conversion_factor(item_code, chosen_uom, stock_uom)
		entry = {
			"item_code": item_code,
			"qty": qty,
			"uom": chosen_uom,
			"rate": rate,
			"warehouse": default_wh,
		}
		batch_no = (r.get("batch_no") or "").strip()
		if batch_no:
			entry["batch_no"] = batch_no
			entry["use_serial_batch_fields"] = 1
		serial_no = (r.get("serial_no") or "").strip()
		if serial_no:
			entry["serial_no"] = serial_no
			entry["use_serial_batch_fields"] = 1
		inv.append("items", entry)

	assert_prescription_allowed(inv.items, data.get("pharma_prescription"))
	inv.insert()
	if cint(data.get("submit", 1)):
		_validate_invoice_for_sale(inv)
		inv.submit()

	return {"name": inv.name, "docstatus": inv.docstatus, "grand_total": inv.grand_total}


def _validate_invoice_for_sale(doc):
	"""Friendly prechecks only; ERPNext submit remains authoritative for stock/valuation."""
	if cint(doc.is_return):
		return
	sales_wh, company = _require_valid_sales_warehouse(_get_settings_dict())
	if doc.company != company or not cint(doc.update_stock):
		frappe.throw(_("Hóa đơn phải xuất kho bán hàng của đúng công ty đã cấu hình."))
	totals = {}
	batch_totals = {}
	for row in doc.items:
		if not isfinite(flt(row.rate)) or flt(row.rate) <= 0:
			frappe.throw(
				_(
					"Mặt hàng {0} chưa có giá bán. Vui lòng nhập đơn giá lớn hơn 0 trước khi lưu hóa đơn."
				).format(row.item_code)
			)
		if flt(row.qty) <= 0 or row.warehouse != sales_wh:
			frappe.throw(
				_("Mặt hàng {0} phải có số lượng lớn hơn 0 và xuất từ kho {1}.").format(
					row.item_code, sales_wh
				)
			)
		if not frappe.db.exists("Item", {"name": row.item_code, "disabled": 0}):
			frappe.throw(_("Mặt hàng {0} không tồn tại hoặc đã bị vô hiệu hóa.").format(row.item_code))
		qty = flt(row.qty) * (flt(row.conversion_factor) or 1)
		totals[row.item_code] = totals.get(row.item_code, 0) + qty
		if row.batch_no:
			key = (row.item_code, row.batch_no)
			batch_totals[key] = batch_totals.get(key, 0) + qty
	for code, needed in totals.items():
		available, _batch, _expiry = _find_fefo_batch(code, sales_wh)
		if needed > flt(available) + 1e-6:
			frappe.throw(
				_(
					"Không đủ tồn bán được cho {0} tại {1}: cần {2}, hiện có {3} (đã trừ giữ chỗ). Hãy bổ sung/chuyển kho hợp lệ hoặc giảm số lượng."
				).format(code, sales_wh, needed, flt(available))
			)
	for (code, batch), needed in batch_totals.items():
		available = flt(
			get_batch_qty(
				batch_no=batch,
				item_code=code,
				warehouse=sales_wh,
				for_stock_levels=True,
				ignore_reserved_stock=False,
			)
		)
		if needed > available + 1e-6:
			frappe.throw(
				_(
					"Lô {0} của {1} tại {2} không đủ tồn: cần {3}, hiện có {4}. Hãy chọn lô đã phát hành còn tồn."
				).format(batch, code, sales_wh, needed, available)
			)


@frappe.whitelist()
def get_sales_invoice(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Sales Invoice", name)
	doc.check_permission("read")
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def save_sales_invoice(name: str, items: str | list):
	"""Review draft prices, then save/submit normally; payment is a separate action."""
	_require_authenticated()
	doc = frappe.get_doc("Sales Invoice", name)
	doc.check_permission("write")
	doc.check_permission("submit")
	if cint(doc.docstatus) != 0 or cint(doc.is_return):
		frappe.throw(_("Chỉ lưu được hóa đơn bán hàng chưa ghi sổ."))
	rows = _parse_json(items, [])
	by_name = {row.get("name"): row for row in rows}
	if len(by_name) != len(rows) or set(by_name) != {row.name for row in doc.items}:
		frappe.throw(_("Các dòng hóa đơn đã thay đổi. Vui lòng mở lại hóa đơn."))
	for row in doc.items:
		row.rate = flt(by_name[row.name].get("rate"))
	_validate_invoice_for_sale(doc)
	doc.save()
	doc.submit()
	return {"name": doc.name, "docstatus": doc.docstatus, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def submit_sales_invoice(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Sales Invoice", name)
	doc.check_permission("submit")
	_validate_invoice_for_sale(doc)
	doc.submit()
	return {"name": doc.name, "docstatus": doc.docstatus}


def _receipt_account_type(mode_of_payment):
	mode = frappe.db.get_value("Mode of Payment", mode_of_payment, ["type", "enabled"], as_dict=True)
	if not mode or not cint(mode.enabled):
		frappe.throw(_("Phương thức thanh toán không tồn tại hoặc đã bị vô hiệu hóa."))
	if mode.type not in ("Cash", "Bank"):
		frappe.throw(_("Portal chỉ nhận tiền mặt hoặc chuyển khoản ngân hàng."))
	return mode.type


def _resolve_receipt_account(company, currency, mode_of_payment, paid_to=""):
	"""Resolve and validate the cash/bank receipt account for a payment."""
	requested = (paid_to or "").strip()
	account_type = _receipt_account_type(mode_of_payment)
	if requested:
		if not frappe.db.exists("Account", requested):
			frappe.throw(_("Tài khoản nhận tiền {0} không tồn tại.").format(requested))
		row = frappe.db.get_value(
			"Account",
			requested,
			["company", "account_currency", "is_group", "disabled", "account_type"],
			as_dict=True,
		)
		if row.company != company:
			frappe.throw(_("Tài khoản nhận tiền thuộc công ty khác, không ghi nhận được."))
		if cint(row.is_group):
			frappe.throw(_("Tài khoản nhận tiền phải là tài khoản chi tiết, không phải tài khoản tổng."))
		if cint(row.get("disabled")):
			frappe.throw(_("Tài khoản nhận tiền đã bị vô hiệu hóa."))
		if row.account_type != account_type:
			frappe.throw(
				_("Tài khoản nhận tiền không đúng loại tiền mặt/ngân hàng của phương thức thanh toán.")
			)
		if currency and row.account_currency and row.account_currency != currency:
			frappe.throw(
				_("Tài khoản nhận tiền bằng {0} không khớp tiền tệ hóa đơn ({1}).").format(
					row.account_currency, currency
				)
			)
		return requested
	mapped = frappe.db.get_value(
		"Mode of Payment Account",
		{"parent": mode_of_payment, "parenttype": "Mode of Payment", "company": company},
		"default_account",
	)
	default = mapped or frappe.db.get_value(
		"Company", company, "default_cash_account" if account_type == "Cash" else "default_bank_account"
	)
	if default:
		return _resolve_receipt_account(company, currency, mode_of_payment, default)
	frappe.throw(
		_(
			"Chưa cấu hình tài khoản nhận tiền. Mở Mode of Payment → Accounts, chọn công ty và tài khoản mặc định; hoặc cấu hình tài khoản tiền mặt/ngân hàng mặc định trong Company."
		)
	)


def _portal_payment_methods(company, currency):
	"""Two counter choices, using actual enabled modes and validated account mappings."""
	modes = frappe.get_all(
		"Mode of Payment",
		filters={"enabled": 1, "type": ["in", ["Cash", "Bank"]]},
		fields=["name", "type"],
		order_by="name asc",
		limit=0,
	)
	choices = []
	for kind, preferred, label in (("Cash", "Cash", "Tiền mặt"), ("Bank", "Bank Draft", "Chuyển khoản")):
		matching = [row for row in modes if row.type == kind]
		matching.sort(key=lambda row: row.name != preferred)
		choice = None
		for row in matching:
			candidate = {
				"mode_of_payment": row.name,
				"label": label,
				"account_type": kind,
				"account": "",
				"error": "",
			}
			try:
				candidate["account"] = _resolve_receipt_account(company, currency, row.name)
			except frappe.ValidationError as exc:
				candidate["error"] = str(exc)
				# This is an options read, not a failed payment request.
				frappe.clear_messages()
			choice = choice or candidate
			if candidate["account"]:
				choice = candidate
				break
		if choice:
			choices.append(choice)
	return choices


@frappe.whitelist()
def get_invoice_payment_options(invoice: str):
	"""Outstanding + receipt choices for the payment modal (#95)."""
	_require_authenticated()
	inv = frappe.get_doc("Sales Invoice", invoice)
	inv.check_permission("read")
	methods = _portal_payment_methods(inv.company, inv.currency)
	outstanding = flt(inv.outstanding_amount)
	return {
		"invoice": inv.name,
		"customer": inv.customer,
		"company": inv.company,
		"currency": inv.currency,
		"outstanding_amount": outstanding,
		"grand_total": flt(inv.grand_total),
		"can_pay": _can_record_invoice_payment()
		and cint(inv.docstatus) == 1
		and not cint(inv.is_return)
		and outstanding > 0,
		"payment_methods": methods,
		"modes_of_payment": [m["mode_of_payment"] for m in methods],
		"accounts": [
			{"name": m["account"], "account_type": m["account_type"]} for m in methods if m["account"]
		],
	}


@frappe.whitelist(methods=["POST"])
def record_sales_invoice_payment(
	invoice: str,
	amount: float = 0,
	mode_of_payment: str = "Cash",
	paid_to: str = "",
	posting_date: str = "",
	remarks: str = "",
	request_id: str = "",
	reference_no: str = "",
	reference_date: str = "",
):
	"""Record a (full or partial) receipt against a submitted Sales Invoice
	via a standard ERPNext Payment Entry (#95). Invoice status/outstanding
	are always ERPNext-computed after submit; never set manually here."""
	_require_authenticated()
	frappe.has_permission("Payment Entry", "create", throw=True)
	frappe.has_permission("Payment Entry", "submit", throw=True)
	inv = frappe.get_doc("Sales Invoice", invoice)
	inv.check_permission("read")
	if cint(inv.docstatus) == 0:
		frappe.throw(_("Hóa đơn nháp không ghi nhận thanh toán được. Hãy gửi (Submit) hóa đơn trước."))
	if cint(inv.docstatus) == 2 or cint(inv.is_return):
		frappe.throw(_("Hóa đơn đã hủy/hóa đơn trả hàng không ghi nhận thanh toán được."))
	outstanding = flt(inv.outstanding_amount)
	if outstanding <= 0:
		frappe.throw(_("Hóa đơn {0} đã được thanh toán đủ, không còn số tiền phải thu.").format(inv.name))
	amt = flt(amount)
	if not isfinite(amt) or amt <= 0:
		frappe.throw(_("Số tiền thanh toán phải lớn hơn 0."))
	if amt > outstanding + 0.01:
		frappe.throw(_("Số tiền thanh toán ({0}) vượt quá số còn nợ ({1}).").format(amt, outstanding))
	mode = (mode_of_payment or "Cash").strip() or "Cash"
	if frappe.db.exists("DocType", "Mode of Payment") and not frappe.db.exists("Mode of Payment", mode):
		frappe.throw(_("Phương thức thanh toán '{0}' không tồn tại.").format(mode))
	receipt_account = _resolve_receipt_account(inv.company, inv.currency, mode, paid_to)

	marker = f"PortalReq:{request_id.strip()}" if (request_id or "").strip() else ""
	if marker:
		duplicate = frappe.db.sql(
			"SELECT p.name FROM `tabPayment Entry Reference` r"
			" JOIN `tabPayment Entry` p ON p.name = r.parent"
			" WHERE r.reference_doctype='Sales Invoice' AND r.reference_name=%s"
			" AND p.docstatus=1 AND p.payment_type='Receive' AND p.remarks LIKE %s LIMIT 1",
			(inv.name, f"%{marker}%"),
		)
		if duplicate:
			frappe.throw(
				_(
					"Yêu cầu thanh toán này đã được ghi nhận trước đó (trùng request). Vui lòng tải lại hóa đơn."
				)
			)

	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	pe = get_payment_entry("Sales Invoice", inv.name)
	pe.payment_type = "Receive"
	pe.mode_of_payment = mode
	pe.paid_to = receipt_account
	pe.reference_no = (reference_no or "").strip() or None
	pe.reference_date = (reference_date or "").strip() or None
	pe.paid_amount = amt
	pe.received_amount = amt
	if (posting_date or "").strip():
		pe.posting_date = posting_date.strip()
	if remarks.strip() or marker:
		pe.remarks = " ".join(part for part in ((remarks or "").strip(), marker) if part)
	for ref in pe.get("references") or []:
		if ref.reference_doctype == "Sales Invoice" and ref.reference_name == inv.name:
			ref.allocated_amount = amt
	pe.insert()
	pe.submit()
	if marker:
		# ERPNext regenerates remarks during validate, so persist the
		# idempotency marker afterwards (db.set_value bypasses validate).
		frappe.db.set_value("Payment Entry", pe.name, "remarks", f"{pe.remarks or ''}\n{marker}".strip())
	inv.reload()
	return {
		"payment_entry": pe.name,
		"invoice": inv.name,
		"outstanding_amount": flt(inv.outstanding_amount),
		"status": inv.status,
	}


@frappe.whitelist()
def cancel_sales_invoice(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Sales Invoice", name)
	doc.check_permission("cancel")
	linked_rx = (
		""
		if doc.is_return
		else (frappe.db.get_value("Prescription", {"sales_invoice": doc.name}, "name") or "")
	)
	doc.cancel()
	reopened_rx = ""
	if linked_rx and frappe.db.get_value("Prescription", linked_rx, "status") == "Verified":
		reopened_rx = linked_rx
	return {
		"name": doc.name,
		"docstatus": doc.docstatus,
		"reopened_prescription": reopened_rx,
	}


@frappe.whitelist()
def create_sales_return(source_invoice: str, warehouse: str, return_qty_map: str | dict | None = None):
	_require_authenticated()
	allowed_roles = _get_sales_return_roles()
	frappe.only_for(allowed_roles)
	if not source_invoice or not frappe.db.exists("Sales Invoice", source_invoice):
		frappe.throw(_("Không tìm thấy hóa đơn gốc {0}.").format(source_invoice))

	source_rx = (
		frappe.db.get_value("Sales Invoice", source_invoice, "pharma_prescription")
		or frappe.db.get_value("Prescription", {"sales_invoice": source_invoice}, "name")
		or ""
	)
	qty_map = _parse_json(return_qty_map, {}) or {}
	ret = make_return_doc("Sales Invoice", source_invoice)
	ret.update_stock = 1
	ret.set_warehouse = warehouse

	for row in ret.items:
		# Resolve original batch if source used Serial and Batch Bundle
		orig_batch = row.batch_no
		if not orig_batch and row.serial_and_batch_bundle:
			orig_batch = frappe.db.get_value(
				"Serial and Batch Entry", {"parent": row.serial_and_batch_bundle}, "batch_no"
			)
		requested = flt(qty_map.get(row.item_code)) if qty_map else abs(flt(row.qty))
		if requested <= 0:
			requested = abs(flt(row.qty))
		row.qty = -abs(requested)
		row.warehouse = warehouse
		row.serial_and_batch_bundle = None
		if orig_batch:
			row.batch_no = orig_batch
			row.use_serial_batch_fields = 1

	# When Pharma Pharmacist is explicitly enabled via Pharmacy Settings, allow return submission
	# even if their ERPNext role lacks direct Sales Invoice submit permission.
	if not frappe.has_permission("Sales Invoice", "submit"):
		ret.flags.ignore_permissions = True
	ret.insert(ignore_permissions=bool(ret.flags.ignore_permissions))
	ret.submit()
	return {
		"name": ret.name,
		"return_against": source_invoice,
		"warehouse": warehouse,
		"grand_total": ret.grand_total,
		"prescription": source_rx,
	}


@frappe.whitelist()
def get_pos_catalog():
	_require_authenticated()
	frappe.only_for(SELL_ROLES)
	settings = _get_settings_dict()
	sales_wh = settings.get("sales_warehouse")
	items = list_items(limit=100)["items"]

	catalog = []
	for it in items:
		if cint(it.get("disabled")):
			continue
		avail_qty, fefo_batch, fefo_exp = (0.0, None, None)
		if sales_wh:
			avail_qty, fefo_batch, fefo_exp = _find_fefo_batch(it["item_code"], sales_wh)

		serials = []
		if cint(it.get("has_serial_no")) and sales_wh:
			serials = frappe.get_all(
				"Serial No",
				filters={"item_code": it["item_code"], "warehouse": sales_wh, "status": "Active"},
				pluck="name",
				order_by="creation asc",
				limit=20,
			)
			avail_qty = float(_count_available_serials(it["item_code"], sales_wh))

		# AI-R4 follow-up (#88): POS only lists items with sellable stock at
		# the configured sales warehouse (FEFO excludes expired/Hold/Recalled
		# batches and reserved qty; serial items count Active serials).
		if flt(avail_qty) <= 0:
			continue

		if cint(it.get("pharma_is_prescription_drug")):
			category = "ETC"
		elif it.get("pharma_dosage_form") in ("Medical Device", "Medical Supply") or it.get("item_group") in (
			"Thiết bị y tế",
			"Vật tư y tế",
		):
			category = "DEVICE_SUPPLY"
		else:
			category = "OTC"

		catalog.append(
			{
				"item_code": it["item_code"],
				"item_name": it["item_name"],
				"item_group": it["item_group"],
				"stock_uom": it["stock_uom"],
				"uoms": _normalize_item_uoms(it.get("uoms"), it["stock_uom"]),
				"sell_rate": flt(it["sell_rate"]),
				"has_batch_no": cint(it["has_batch_no"]),
				"has_serial_no": cint(it["has_serial_no"]),
				"is_etc": cint(it["pharma_is_prescription_drug"]),
				"active_ingredient": it.get("pharma_active_ingredient") or "",
				"strength": it.get("pharma_strength") or "",
				"category": category,
				"available_qty": flt(avail_qty),
				"fefo_batch": fefo_batch,
				"fefo_expiry": fefo_exp,
				"available_serials": serials,
			}
		)

	customers = frappe.get_all(
		"Customer",
		filters={"disabled": 0},
		fields=["name", "customer_name", "mobile_no"],
		order_by="modified desc, customer_name asc",
		limit=20,
	)
	customers_total = frappe.db.count("Customer", {"disabled": 0})
	verified_prescriptions = frappe.get_all(
		"Prescription",
		filters={"status": "Verified"},
		fields=["name", "patient_name", "prescription_date"],
		order_by="creation desc",
		limit=30,
	)
	company = _get_default_company(settings)
	pos_profile_name = (
		frappe.db.get_value("POS Profile", {"company": company, "disabled": 0}, "name") if company else None
	) or ""
	return {
		"sales_warehouse": sales_wh,
		"pos_profile": pos_profile_name,
		"items": catalog,
		"customers": customers,
		"customers_total": customers_total,
		"verified_prescriptions": verified_prescriptions,
		"payment_methods": _portal_payment_methods(
			company, frappe.db.get_value("Company", company, "default_currency") or "VND"
		),
	}


@frappe.whitelist()
def get_prescription_cart(name: str):
	"""Return POS-ready rows for a verified Prescription."""
	_require_authenticated()
	rx = frappe.get_doc("Prescription", name)
	rx.check_permission("read")
	if rx.status != "Verified":
		frappe.throw(_("Chỉ đơn thuốc đã xác minh (Verified) mới dùng được ở POS."))

	settings = _get_settings_dict()
	sales_wh = settings.get("sales_warehouse")
	rows = []
	warnings = []
	for item in rx.items:
		meta = frappe.db.get_value(
			"Item",
			item.item_code,
			[
				"item_name",
				"stock_uom",
				"has_batch_no",
				"has_serial_no",
				"disabled",
				"pharma_is_prescription_drug",
			],
			as_dict=True,
		)
		if not meta or meta.disabled:
			warnings.append(_("{0} không còn bán được.").format(item.item_code))
			continue

		uom = item.uom or meta.stock_uom
		if uom != meta.stock_uom:
			warnings.append(
				_("{0}: đơn vị tính {1} khác đơn vị tồn {2}; cần dược sĩ kiểm tra.").format(
					item.item_code, uom, meta.stock_uom
				)
			)

		available, fefo_batch, fefo_expiry = (0.0, None, None)
		if sales_wh:
			available, fefo_batch, fefo_expiry = _find_fefo_batch(item.item_code, sales_wh)

		serials = []
		if cint(meta.has_serial_no) and sales_wh:
			serials = frappe.get_all(
				"Serial No",
				filters={"item_code": item.item_code, "warehouse": sales_wh, "status": "Active"},
				pluck="name",
				order_by="creation asc",
				limit=20,
			)
			available = len(serials)

		base_rate = flt(
			frappe.db.get_value(
				"Item Price",
				{"item_code": item.item_code, "price_list": "Standard Selling"},
				"price_list_rate",
			)
		)
		uoms = _normalize_item_uoms(
			frappe.get_all(
				"UOM Conversion Detail",
				filters={"parent": item.item_code, "parenttype": "Item"},
				fields=["uom", "conversion_factor"],
				order_by="conversion_factor asc",
			),
			meta.stock_uom,
		)
		cf = _get_uom_conversion_factor(item.item_code, uom, meta.stock_uom)
		rate = base_rate * cf
		rows.append(
			{
				"item_code": item.item_code,
				"item_name": meta.item_name,
				"uom": uom,
				"stock_uom": meta.stock_uom,
				"conversion_factor": cf,
				"uoms": uoms,
				"qty": flt(item.prescribed_qty),
				"base_rate": base_rate,
				"rate": rate,
				"is_etc": cint(meta.pharma_is_prescription_drug),
				"has_batch_no": cint(meta.has_batch_no),
				"has_serial_no": cint(meta.has_serial_no),
				"available_qty": flt(available),
				"fefo_batch": fefo_batch,
				"fefo_expiry": fefo_expiry,
				"available_serials": serials,
			}
		)

	return {
		"name": rx.name,
		"patient_name": rx.patient_name,
		"customer": rx.customer,
		"status": rx.status,
		"items": rows,
		"warnings": warnings,
	}


@frappe.whitelist()
def pos_checkout(
	customer: str = "",
	items: str | list | None = None,
	mode_of_payment: str = "Cash",
	prescription: str = "",
	warehouse: str = "",
	partial_sale_reason: str = "",
):
	_require_authenticated()
	frappe.has_permission("Sales Invoice", "create", throw=True)
	cart = _parse_json(items, [])
	if not cart:
		frappe.throw(_("Giỏ hàng đang trống."))

	settings = _get_settings_dict()
	target_wh = warehouse or settings.get("sales_warehouse")
	if not target_wh:
		frappe.throw(_("Chưa cấu hình Kho Bán Hàng trong Pharmacy Settings."))

	company = _get_default_company(settings)
	currency = frappe.db.get_value("Company", company, "default_currency") or "VND"
	cust = (customer or "").strip()
	if not cust:
		frappe.throw(_("Vui lòng chọn Khách hàng."))
	if not frappe.db.exists("Customer", {"name": cust, "disabled": 0}):
		frappe.throw(_("Khách hàng {0} không tồn tại hoặc đã bị vô hiệu hóa.").format(cust))
	selling_pl = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"

	inv = frappe.new_doc("Sales Invoice")
	inv.company = company
	inv.customer = cust
	inv.currency = currency
	inv.conversion_rate = 1
	if frappe.db.exists("Price List", selling_pl):
		inv.selling_price_list = selling_pl
		inv.price_list_currency = frappe.db.get_value("Price List", selling_pl, "currency") or currency
		inv.plc_conversion_rate = 1
	inv.posting_date = today()
	inv.due_date = today()
	inv.update_stock = 1
	inv.set_warehouse = target_wh
	if prescription:
		inv.pharma_prescription = prescription
	if (partial_sale_reason or "").strip():
		inv.pharma_partial_sale_reason = partial_sale_reason.strip()

	pos_profile = frappe.db.get_value("POS Profile", {"company": company, "disabled": 0}, "name")
	if pos_profile:
		inv.is_pos = 1
		inv.pos_profile = pos_profile

	# AI-R4 follow-up (#88): revalidate sellable stock at checkout time;
	# availability shown in the catalog may have changed since page load.
	demand = {}
	avail_cache = {}
	allocated_batches = {}
	for row_idx, r in enumerate(cart, start=1):
		code = (r.get("item_code") or "").strip()
		qty = flt(r.get("qty"))
		if not code or qty <= 0:
			frappe.throw(_("Dòng {0} trong giỏ không có mã hàng hoặc số lượng <= 0.").format(row_idx))
		meta = (
			frappe.db.get_value("Item", code, ["stock_uom", "has_serial_no", "has_batch_no"], as_dict=True)
			or frappe._dict()
		)
		stock_uom = meta.get("stock_uom") or "Viên"
		chosen_uom = (r.get("uom") or stock_uom).strip()
		cf = _get_uom_conversion_factor(code, chosen_uom, stock_uom)
		demand[code] = demand.get(code, 0.0) + qty * cf
		if code not in avail_cache:
			if cint(meta.get("has_serial_no")):
				avail_cache[code] = float(_count_available_serials(code, target_wh))
			else:
				avail_cache[code] = flt(_find_fefo_batch(code, target_wh)[0])
		if demand[code] > avail_cache[code] + 1e-9:
			frappe.throw(
				_("Tồn khả dụng của {0} tại kho {1} không đủ (cần {2}, còn {3}).").format(
					code, target_wh, flt(demand[code]), flt(avail_cache[code])
				)
			)
		rate = flt(r.get("rate"))
		if rate <= 0:
			base_rate = flt(
				frappe.db.get_value(
					"Item Price", {"item_code": code, "price_list": "Standard Selling"}, "price_list_rate"
				)
			)
			rate = base_rate * _get_uom_conversion_factor(code, chosen_uom, stock_uom)
		entry = {
			"item_code": code,
			"qty": qty,
			"uom": chosen_uom,
			"rate": rate,
			"warehouse": r.get("warehouse") or target_wh,
		}
		# Explicit batch_no stays as sent (e.g. negative demo test: selling
		# a held batch by name must still be blocked by the quality guard).
		if r.get("batch_no"):
			entry["batch_no"] = r.get("batch_no")
			entry["use_serial_batch_fields"] = 1
			inv.append("items", entry)
		elif cint(meta.get("has_serial_no")):
			serials = r.get("serial_no")
			if not serials:
				serial_rows = frappe.get_all(
					"Serial No",
					filters={"item_code": code, "warehouse": entry["warehouse"], "status": "Active"},
					fields=["name", "batch_no"],
					order_by="creation asc",
				)
				if cint(meta.get("has_batch_no")):
					# Skip serials sitting in Hold/Quarantine/Recalled/expired
					# batches, same FEFO sellable rule as batch items below.
					sellable = {b.name for b in _valid_fefo_batches(code)}
					serial_rows = [s for s in serial_rows if not s.batch_no or s.batch_no in sellable]
				serials = "\n".join(s.name for s in serial_rows[: cint(qty) or 1])
			if serials:
				entry["serial_no"] = serials
				entry["use_serial_batch_fields"] = 1
			inv.append("items", entry)
		elif cint(meta.get("has_batch_no")):
			# Allocate sellable batches explicitly in FEFO order. Leaving
			# batch_no empty lets ERPNext pick the earliest-expiry batch
			# regardless of pharma_quality_status, so a held nearest-expiry
			# batch blocked the whole sale even when the next batch had
			# enough stock.
			alloc_key = (code, entry["warehouse"])
			allocations = _allocate_fefo_batches(
				code,
				entry["warehouse"],
				qty * cf,
				allocated=allocated_batches.setdefault(alloc_key, {}),
			)
			if sum(alloc_qty for _batch, alloc_qty in allocations) < qty * cf - 1e-9:
				frappe.throw(
					_("Tồn khả dụng của {0} tại kho {1} không đủ (cần {2}, còn {3}).").format(
						code, entry["warehouse"], flt(qty * cf), flt(avail_cache[code])
					)
				)
			for batch_no, alloc_qty in allocations:
				inv.append(
					"items",
					{
						**entry,
						"qty": alloc_qty / cf if cf else alloc_qty,
						"batch_no": batch_no,
						"use_serial_batch_fields": 1,
					},
				)
		else:
			inv.append("items", entry)

	assert_prescription_allowed(inv.items, prescription)

	inv.set_missing_values()
	inv.calculate_taxes_and_totals()
	if inv.is_pos:
		pay_amt = flt(inv.rounded_total or inv.grand_total)
		account = _resolve_receipt_account(company, currency, mode_of_payment or "Cash")
		inv.set(
			"payments",
			[{"mode_of_payment": mode_of_payment or "Cash", "amount": pay_amt, "account": account}],
		)

	inv.insert()
	inv.submit()
	inv.reload()

	deducted = []
	for it in inv.items:
		batches_used = []
		if it.batch_no:
			batches_used = [it.batch_no]
		elif it.serial_and_batch_bundle:
			batches_used = [
				b
				for b in frappe.get_all(
					"Serial and Batch Entry",
					filters={"parent": it.serial_and_batch_bundle},
					pluck="batch_no",
				)
				if b
			]
		deducted.append(
			{
				"item_code": it.item_code,
				"item_name": it.item_name,
				"qty": it.qty,
				"uom": it.uom,
				"stock_qty": flt(it.stock_qty),
				"stock_uom": it.stock_uom,
				"amount": it.amount,
				"batches": batches_used,
				"serial_no": it.serial_no or "",
			}
		)

	return {
		"name": inv.name,
		"customer": inv.customer,
		"customer_name": inv.customer_name or inv.customer,
		"prescription": inv.pharma_prescription or "",
		"grand_total": inv.grand_total,
		"mode_of_payment": mode_of_payment or "Cash",
		"deducted_items": deducted,
	}


@frappe.whitelist()
def get_batch_balance_report(
	warehouse: str = "", days_threshold: str = "90", status: str = "", include_expired: int = 1
):
	_require_authenticated()
	frappe.only_for(["Stock User", "Stock Manager", "Pharma Pharmacist", "System Manager"])
	filters = {
		"warehouse": warehouse or "",
		"days_threshold": str(days_threshold)
		if days_threshold is not None and str(days_threshold) != ""
		else "",
		"status": status or "",
		"include_expired": cint(include_expired),
	}
	columns, rows = run_balance_report(filters)
	return {"columns": columns, "rows": rows}


@frappe.whitelist()
def get_pharmacy_settings():
	_require_authenticated()
	frappe.has_permission("Pharmacy Settings", "read", throw=True)
	return {
		"settings": _get_settings_dict(),
		"warehouses": list_warehouses(),
	}


@frappe.whitelist()
def save_pharmacy_settings(
	quarantine_warehouse: str,
	sales_warehouse: str,
	return_warehouse: str = "",
	expiry_alert_days: int = 90,
	allow_pharmacist_sales_return: int | None = None,
	auto_submit_scan_invoice: int | None = None,
	enable_ai_scan: int | None = None,
	prescription_retention_days: int | None = None,
):
	_require_authenticated()
	frappe.has_permission("Pharmacy Settings", "write", throw=True)
	doc = frappe.get_single("Pharmacy Settings")
	doc.quarantine_warehouse = quarantine_warehouse
	doc.sales_warehouse = sales_warehouse
	doc.return_warehouse = return_warehouse or None
	doc.expiry_alert_days = cint(expiry_alert_days)
	if allow_pharmacist_sales_return is not None:
		doc.allow_pharmacist_sales_return = cint(allow_pharmacist_sales_return)
	if auto_submit_scan_invoice is not None:
		doc.auto_submit_scan_invoice = cint(auto_submit_scan_invoice)
	if enable_ai_scan is not None:
		doc.enable_ai_scan = cint(enable_ai_scan)
	if prescription_retention_days is not None:
		days = cint(prescription_retention_days)
		if days <= 0:
			frappe.throw(_("Thời hạn lưu trữ tệp đơn thuốc phải lớn hơn 0 ngày."))
		doc.prescription_retention_days = days
	doc.save()
	return _get_settings_dict()


@frappe.whitelist()
def update_prescription_items(name: str, items: str | list):
	"""Update items on an un-dispensed Prescription as the single source of truth (AI-04)."""
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	if doc.status in ("Dispensed", "Cancelled") or doc.sales_invoice:
		frappe.throw(
			_("Không thể sửa danh sách thuốc của Đơn thuốc {0} khi đã cấp phát hoặc gắn hóa đơn.").format(
				doc.name
			)
		)
	parsed = _parse_json(items, []) or []
	clean_rows = []
	for r in parsed:
		code = (r.get("item_code") or "").strip()
		qty = flt(r.get("prescribed_qty") or r.get("qty"))
		if not code or qty <= 0:
			continue
		uom = (r.get("uom") or "").strip() or frappe.db.get_value("Item", code, "stock_uom") or "Viên"
		clean_rows.append(
			{
				"item_code": code,
				"prescribed_qty": qty,
				"uom": uom,
				"instructions": r.get("instructions") or "",
			}
		)
	if not clean_rows:
		frappe.throw(_("Đơn thuốc cần ít nhất 1 dòng thuốc với Số lượng > 0."))
	doc.set("items", clean_rows)
	doc.save()
	return doc.as_dict()


@frappe.whitelist()
def submit_prescription(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	doc.status = "Pending Verification"
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def reject_prescription(name: str, reason: str):
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	if not (reason or "").strip():
		frappe.throw(_("Vui lòng ghi lý do từ chối."))
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	doc.status = "Rejected"
	doc.rejection_reason = reason.strip()
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def reopen_prescription(name: str, reason: str):
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	if not (reason or "").strip():
		frappe.throw(_("Vui lòng ghi lý do mở lại."))
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	if doc.sales_invoice:
		frappe.throw(
			_("Đơn thuốc đã gắn hóa đơn {0}; hãy hủy hóa đơn trước khi mở lại.").format(doc.sales_invoice)
		)
	doc.status = "Pending Verification"
	doc.reopened_reason = reason.strip()
	doc.verified_by = None
	doc.verified_on = None
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def cancel_prescription(name: str, reason: str):
	_require_authenticated()
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	if not (reason or "").strip():
		frappe.throw(_("Vui lòng ghi lý do hủy."))
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("write")
	if doc.sales_invoice:
		frappe.throw(_("Đơn thuốc đã gắn hóa đơn {0}; hãy hủy hóa đơn trước.").format(doc.sales_invoice))
	doc.status = "Cancelled"
	doc.cancelled_reason = reason.strip()
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def get_prescription_detail(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("read")
	data = doc.as_dict()
	data["items"] = [
		{
			"item_code": row.item_code,
			"prescribed_qty": row.prescribed_qty,
			"uom": row.uom,
			"instructions": row.instructions,
		}
		for row in doc.items
	]
	data["history"] = _prescription_history(doc)
	return data


@frappe.whitelist()
def get_prescription_history(name: str):
	_require_authenticated()
	doc = frappe.get_doc("Prescription", name)
	doc.check_permission("read")
	return _prescription_history(doc)


def _prescription_history(doc):
	history = [
		{
			"when": doc.creation,
			"by": doc.owner,
			"from": None,
			"to": "Draft",
			"label": _("Tạo đơn thuốc"),
		}
	]
	versions = frappe.db.get_all(
		"Version",
		filters={"ref_doctype": "Prescription", "docname": doc.name},
		fields=["creation", "owner", "data"],
		order_by="creation asc",
		limit=200,
	)
	for version in versions:
		try:
			changed = json.loads(version.data or "{}").get("changed") or []
		except ValueError:
			continue
		for change in changed:
			if not change or change[0] != "status":
				continue
			history.append(
				{
					"when": version.creation,
					"by": version.owner,
					"from": change[1] if len(change) > 1 else None,
					"to": change[2] if len(change) > 2 else None,
					"label": _("Đổi trạng thái"),
				}
			)
	comments = frappe.db.get_all(
		"Comment",
		filters={
			"reference_doctype": "Prescription",
			"reference_name": doc.name,
			"comment_type": "Comment",
		},
		fields=["creation", "owner", "content"],
		order_by="creation asc",
		limit=100,
	)
	for cm in comments:
		text = frappe.utils.strip_html(cm.content or "").strip()
		if not text:
			continue
		history.append(
			{
				"when": cm.creation,
				"by": cm.owner,
				"from": None,
				"to": text,
				"label": _("Ghi chú kiểm toán"),
			}
		)
	history.sort(key=lambda item: str(item.get("when") or ""))
	return history
