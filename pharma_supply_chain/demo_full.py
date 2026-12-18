"""Idempotent full-featured demo seeder for pharma.localhost."""

import frappe
from frappe import _
from frappe.utils import add_days, now_datetime, today

from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

COMPANY = "Nhà thuốc Pharma Demo"
ABBR = "PD"
QUARANTINE_WH = f"Kho Cách Ly - {ABBR}"
SALES_WH = f"Kho Bán Hàng - {ABBR}"
RETURN_WH = f"Kho Chờ Đánh Giá / Thu Hồi - {ABBR}"
PARENT_WH = f"All Warehouses - {ABBR}"


def _ensure_company():
	if not frappe.db.exists("Company", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": "VND",
				"country": "Vietnam",
			}
		).insert(ignore_permissions=True)
	return COMPANY


def _ensure_warehouses():
	specs = [
		(QUARANTINE_WH, "Kho Cách Ly", 1),
		(SALES_WH, "Kho Bán Hàng", 0),
		(RETURN_WH, "Kho Chờ Đánh Giá / Thu Hồi", 1),
	]
	for full_name, wh_name, restricted in specs:
		if not frappe.db.exists("Warehouse", full_name):
			frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": wh_name,
					"company": COMPANY,
					"parent_warehouse": PARENT_WH if frappe.db.exists("Warehouse", PARENT_WH) else None,
					"pharma_is_restricted_for_sale": restricted,
				}
			).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("Warehouse", full_name, "pharma_is_restricted_for_sale", restricted)

	settings = frappe.get_single("Pharmacy Settings")
	settings.quarantine_warehouse = QUARANTINE_WH
	settings.sales_warehouse = SALES_WH
	settings.return_warehouse = RETURN_WH
	settings.expiry_alert_days = 90
	settings.save(ignore_permissions=True)


def _ensure_parties():
	if not frappe.db.exists("Supplier Group", "Pharmaceutical"):
		parent_sg = frappe.db.get_value("Supplier Group", {"is_group": 1}, "name") or "All Supplier Groups"
		frappe.get_doc(
			{
				"doctype": "Supplier Group",
				"supplier_group_name": "Pharmaceutical",
				"parent_supplier_group": parent_sg,
			}
		).insert(ignore_permissions=True)

	for sup_name in (
		"Công ty Dược phẩm Hậu Giang (DHG)",
		"Công ty Thiết bị Y tế MedTech",
	):
		if not frappe.db.exists("Supplier", sup_name):
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": sup_name,
					"supplier_group": "Pharmaceutical",
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)

	customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "Individual"
	territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
	for cust_name, cust_type in (
		("Khách lẻ (Walk-in)", "Individual"),
		("Nguyễn Văn An (Bệnh nhân định danh)", "Individual"),
	):
		if not frappe.db.exists("Customer", cust_name):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": cust_name,
					"customer_type": cust_type,
					"customer_group": customer_group,
					"territory": territory,
				}
			).insert(ignore_permissions=True)


def _ensure_price_lists():
	for pl_name, buying, selling in (("Standard Buying", 1, 0), ("Standard Selling", 0, 1)):
		if not frappe.db.exists("Price List", pl_name):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": pl_name,
					"currency": "VND",
					"buying": buying,
					"selling": selling,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)


def _ensure_items():
	_ensure_price_lists()
	items_spec = [
		{
			"item_code": "PARA-500",
			"item_name": "Paracetamol 500mg",
			"item_group": "Thuốc không kê đơn (OTC)",
			"stock_uom": "Viên",
			"has_batch_no": 1,
			"has_expiry_date": 1,
			"shelf_life_in_days": 730,
			"create_new_batch": 1,
			"pharma_active_ingredient": "Paracetamol",
			"pharma_strength": "500mg",
			"pharma_dosage_form": "Tablet",
			"pharma_registration_number": "VD-21450-24",
			"pharma_storage_condition": "Ambient",
			"pharma_manufacturer_name": "DHG Pharma",
			"pharma_is_prescription_drug": 0,
			"uoms": [{"uom": "Vỉ", "conversion_factor": 10}, {"uom": "Hộp", "conversion_factor": 100}],
			"buy_rate": 800,
			"sell_rate": 1500,
		},
		{
			"item_code": "AMOX-500",
			"item_name": "Amoxicillin 500mg",
			"item_group": "Thuốc kê đơn (ETC)",
			"stock_uom": "Viên",
			"has_batch_no": 1,
			"has_expiry_date": 1,
			"shelf_life_in_days": 730,
			"create_new_batch": 1,
			"pharma_active_ingredient": "Amoxicillin",
			"pharma_strength": "500mg",
			"pharma_dosage_form": "Capsule",
			"pharma_registration_number": "VD-30812-24",
			"pharma_storage_condition": "Cool (15-25 C)",
			"pharma_manufacturer_name": "DHG Pharma",
			"pharma_is_prescription_drug": 1,
			"uoms": [{"uom": "Vỉ", "conversion_factor": 10}, {"uom": "Hộp", "conversion_factor": 100}],
			"buy_rate": 1800,
			"sell_rate": 3200,
		},
		{
			"item_code": "IBU-400",
			"item_name": "Ibuprofen 400mg",
			"item_group": "Thuốc không kê đơn (OTC)",
			"stock_uom": "Viên",
			"has_batch_no": 1,
			"has_expiry_date": 1,
			"shelf_life_in_days": 730,
			"create_new_batch": 1,
			"pharma_active_ingredient": "Ibuprofen",
			"pharma_strength": "400mg",
			"pharma_dosage_form": "Tablet",
			"pharma_registration_number": "VD-19880-24",
			"pharma_storage_condition": "Ambient",
			"pharma_manufacturer_name": "DHG Pharma",
			"pharma_is_prescription_drug": 0,
			"uoms": [{"uom": "Vỉ", "conversion_factor": 10}, {"uom": "Hộp", "conversion_factor": 100}],
			"buy_rate": 1200,
			"sell_rate": 2200,
		},
		{
			"item_code": "OMRON-BP",
			"item_name": "Máy đo huyết áp Omron",
			"item_group": "Thiết bị y tế",
			"stock_uom": "Cái",
			"has_serial_no": 1,
			"pharma_dosage_form": "Medical Device",
			"pharma_registration_number": "2400123/BYT-TB-CT",
			"pharma_storage_condition": "Ambient",
			"pharma_manufacturer_name": "Omron Healthcare",
			"pharma_is_prescription_drug": 0,
			"uoms": [],
			"buy_rate": 950000,
			"sell_rate": 1290000,
		},
		{
			"item_code": "MASK-MED",
			"item_name": "Khẩu trang y tế 4 lớp",
			"item_group": "Vật tư y tế",
			"stock_uom": "Hộp",
			"pharma_dosage_form": "Medical Supply",
			"pharma_registration_number": "2300456/BYT-TB-CT",
			"pharma_storage_condition": "Ambient",
			"pharma_manufacturer_name": "MedTech VN",
			"pharma_is_prescription_drug": 0,
			"uoms": [],
			"buy_rate": 25000,
			"sell_rate": 40000,
		},
	]

	for spec in items_spec:
		buy_rate = spec.pop("buy_rate")
		sell_rate = spec.pop("sell_rate")
		uoms = spec.pop("uoms")
		code = spec["item_code"]
		if not frappe.db.exists("Item", code):
			doc = frappe.get_doc({"doctype": "Item", "is_stock_item": 1, **spec})
			for u in uoms:
				doc.append("uoms", u)
			doc.insert(ignore_permissions=True)

		for pl, rate in (("Standard Buying", buy_rate), ("Standard Selling", sell_rate)):
			if not frappe.db.exists("Item Price", {"item_code": code, "price_list": pl}):
				frappe.get_doc(
					{
						"doctype": "Item Price",
						"item_code": code,
						"price_list": pl,
						"price_list_rate": rate,
						"currency": "VND",
					}
				).insert(ignore_permissions=True)


def _apply_pharma_user_ux(user_doc):
	"""Send demo roles to /pharma (Role.home_page) and hide unused ERPNext modules.

	The per-user default_workspace used to pin these accounts to the Desk
	workspace, which overrides Role.home_page in get_home_page(); roles now
	carry home_page=/pharma instead (hooks.role_home_page)."""
	user_meta = frappe.get_meta("User")
	changed = False

	if user_meta.has_field("default_workspace") and user_doc.get("default_workspace"):
		user_doc.default_workspace = None
		changed = True

	allowed_modules = {
		"Pharma Supply Chain",
		"Stock",
		"Selling",
		"Buying",
		"Accounts",
		"Core",
		"Desk",
		"Setup",
	}
	all_modules = set(frappe.get_all("Module Def", pluck="name"))
	to_block = sorted(all_modules - allowed_modules)
	existing_blocked = {row.module for row in (user_doc.get("block_modules") or [])}
	if set(to_block) != existing_blocked:
		user_doc.set("block_modules", [{"module": m} for m in to_block])
		changed = True

	return changed


def _ensure_users():
	users_spec = [
		(
			"thukho@pharma.local",
			"Thủ Kho",
			"Pharma Storekeeper",
			["Stock User", "Purchase User"],
		),
		(
			"duocsi@pharma.local",
			"Dược Sĩ",
			"Pharma Pharmacist Profile",
			["Pharma Pharmacist", "Sales User"],
		),
		(
			"quanly@pharma.local",
			"Quản Lý Nhà Thuốc",
			"Pharma Manager",
			["Stock Manager", "Sales Manager", "Accounts Manager", "Purchase Manager"],
		),
	]
	for email, first_name, role_profile, roles in users_spec:
		if not frappe.db.exists("User", email):
			user_doc = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": first_name,
					"user_type": "System User",
					"language": "vi",
					"send_welcome_email": 0,
					"new_password": "Pharma@123",
					"role_profile_name": role_profile
					if frappe.db.exists("Role Profile", role_profile)
					else None,
					"roles": [{"role": r} for r in roles],
				}
			)
			_apply_pharma_user_ux(user_doc)
			user_doc.insert(ignore_permissions=True)
		else:
			user_doc = frappe.get_doc("User", email)
			changed = False
			if frappe.db.exists("Role Profile", role_profile) and user_doc.role_profile_name != role_profile:
				user_doc.role_profile_name = role_profile
				changed = True
			if _apply_pharma_user_ux(user_doc):
				changed = True
			if changed:
				user_doc.save(ignore_permissions=True)


def _ensure_pos_profile():
	pos_name = "Quầy Bán Lẻ 01"
	if frappe.db.exists("POS Profile", pos_name):
		return pos_name

	cash_account = frappe.db.get_value(
		"Account", {"company": COMPANY, "account_type": "Cash", "is_group": 0}, "name"
	)
	bank_account = frappe.db.get_value(
		"Account", {"company": COMPANY, "account_type": "Bank", "is_group": 0}, "name"
	)
	income_account = frappe.db.get_value(
		"Account", {"company": COMPANY, "root_type": "Income", "is_group": 0}, "name"
	)
	expense_account = frappe.db.get_value(
		"Account", {"company": COMPANY, "root_type": "Expense", "is_group": 0}, "name"
	)
	cost_center = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 0}, "name")

	for mop_name, mop_type, acc in (
		("Cash", "Cash", cash_account),
		("Bank Draft", "Bank", bank_account or cash_account),
	):
		if not frappe.db.exists("Mode of Payment", mop_name):
			mop = frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": mop_name, "type": mop_type}
			)
			mop.insert(ignore_permissions=True)
		else:
			mop = frappe.get_doc("Mode of Payment", mop_name)
		if acc and not any(row.company == COMPANY for row in mop.accounts):
			mop.append("accounts", {"company": COMPANY, "default_account": acc})
			mop.save(ignore_permissions=True)

	pos = frappe.get_doc(
		{
			"doctype": "POS Profile",
			"name": pos_name,
			"__newname": pos_name,
			"company": COMPANY,
			"warehouse": SALES_WH,
			"currency": "VND",
			"selling_price_list": "Standard Selling",
			"update_stock": 1,
			"customer": "Khách lẻ (Walk-in)",
			"write_off_account": expense_account,
			"write_off_cost_center": cost_center,
			"write_off_limit": 1000,
			"income_account": income_account,
			"expense_account": expense_account,
			"cost_center": cost_center,
			"payments": [
				{"mode_of_payment": "Cash", "default": 1},
				{"mode_of_payment": "Bank Draft", "default": 0},
			],
			"applicable_for_users": [
				{"user": "duocsi@pharma.local", "default": 1},
				{"user": "quanly@pharma.local", "default": 0},
				{"user": "Administrator", "default": 0},
			],
		}
	)
	pos.insert(ignore_permissions=True)
	return pos.name


def _ensure_batches_and_stock():
	batches_spec = [
		("BATCH-EXPIRED", "PARA-500", 30),  # Received valid, then backdated to -30d after PR submit
		("BATCH-NEAR", "PARA-500", 20),
		("BATCH-FAR", "PARA-500", 540),
		("BATCH-HOLD", "PARA-500", 120),
		("BATCH-AMOX-01", "AMOX-500", 180),
		("BATCH-IBU-01", "IBU-400", 150),
	]
	for batch_id, item_code, offset_days in batches_spec:
		if not frappe.db.exists("Batch", batch_id):
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": batch_id,
					"item": item_code,
					"expiry_date": add_days(today(), offset_days),
					"pharma_quality_status": "Quarantine",
				}
			).insert(ignore_permissions=True)

	# Idempotency sentinel: check if BATCH-NEAR already has a submitted Pharma Batch Release
	if frappe.db.exists("Pharma Batch Release", {"batch_no": "BATCH-NEAR", "docstatus": 1}):
		return

	# Ensure Purchase Receipt into Kho Cách Ly - PD
	if not frappe.db.exists(
		"Purchase Receipt",
		{"company": COMPANY, "supplier": "Công ty Dược phẩm Hậu Giang (DHG)", "docstatus": 1},
	):
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"company": COMPANY,
				"supplier": "Công ty Dược phẩm Hậu Giang (DHG)",
				"currency": "VND",
				"schedule_date": today(),
				"items": [
					{
						"item_code": "PARA-500",
						"qty": 450,
						"rate": 800,
						"warehouse": QUARANTINE_WH,
						"schedule_date": today(),
					},
					{
						"item_code": "AMOX-500",
						"qty": 100,
						"rate": 1800,
						"warehouse": QUARANTINE_WH,
						"schedule_date": today(),
					},
					{
						"item_code": "IBU-400",
						"qty": 100,
						"rate": 1200,
						"warehouse": QUARANTINE_WH,
						"schedule_date": today(),
					},
					{
						"item_code": "MASK-MED",
						"qty": 50,
						"rate": 25000,
						"warehouse": QUARANTINE_WH,
						"schedule_date": today(),
					},
				],
			}
		)
		po.insert(ignore_permissions=True)
		po.submit()

		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": "Công ty Dược phẩm Hậu Giang (DHG)",
				"currency": "VND",
				"posting_date": today(),
				"items": [
					{
						"item_code": "PARA-500",
						"qty": 100,
						"rate": 800,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-EXPIRED",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": "PARA-500",
						"qty": 100,
						"rate": 800,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-NEAR",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": "PARA-500",
						"qty": 200,
						"rate": 800,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-FAR",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": "PARA-500",
						"qty": 50,
						"rate": 800,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-HOLD",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": "AMOX-500",
						"qty": 100,
						"rate": 1800,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-AMOX-01",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": "IBU-400",
						"qty": 100,
						"rate": 1200,
						"warehouse": QUARANTINE_WH,
						"batch_no": "BATCH-IBU-01",
						"use_serial_batch_fields": 1,
					},
					{"item_code": "MASK-MED", "qty": 50, "rate": 25000, "warehouse": QUARANTINE_WH},
				],
			}
		)
		pr.insert(ignore_permissions=True)
		pr.submit()

	# Backdate BATCH-EXPIRED so it remains quarantined & expired for negative demo checks
	frappe.db.set_value("Batch", "BATCH-EXPIRED", "expiry_date", add_days(today(), -30))

	if not frappe.db.exists(
		"Purchase Receipt", {"company": COMPANY, "supplier": "Công ty Thiết bị Y tế MedTech", "docstatus": 1}
	):
		pr_dev = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": "Công ty Thiết bị Y tế MedTech",
				"currency": "VND",
				"posting_date": today(),
				"items": [
					{
						"item_code": "OMRON-BP",
						"qty": 2,
						"rate": 950000,
						"warehouse": QUARANTINE_WH,
						"serial_no": "OMRON-001\nOMRON-002",
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		pr_dev.insert(ignore_permissions=True)
		pr_dev.submit()

	# Place BATCH-HOLD into Hold status
	hold_doc = frappe.get_doc("Batch", "BATCH-HOLD")
	if hold_doc.pharma_quality_status != "Hold":
		hold_doc.pharma_quality_status = "Hold"
		hold_doc.pharma_hold_reason = "Tạm giữ mẫu kiểm tra độ ẩm định kỳ."
		hold_doc.pharma_approved_by = "Administrator"
		hold_doc.pharma_approved_on = now_datetime()
		hold_doc.flags.pharma_hold_action = True
		hold_doc.save(ignore_permissions=True)

	# Release saleable batches to Kho Bán Hàng - PD
	for batch_id, qty in (
		("BATCH-NEAR", 100),
		("BATCH-FAR", 200),
		("BATCH-AMOX-01", 100),
		("BATCH-IBU-01", 100),
	):
		if not frappe.db.exists("Pharma Batch Release", {"batch_no": batch_id, "docstatus": 1}):
			rel = frappe.get_doc(
				{
					"doctype": "Pharma Batch Release",
					"batch_no": batch_id,
					"qty": qty,
					"inspection_notes": "Đạt kiểm định nhập kho ban đầu (Demo Seed).",
				}
			)
			rel.insert(ignore_permissions=True)
			rel.submit()

	# Move non-batch items (OMRON-BP, MASK-MED) to Kho Bán Hàng - PD
	if not frappe.db.exists(
		"Stock Entry", {"company": COMPANY, "remarks": "DEMO-NON-BATCH-TRANSFER", "docstatus": 1}
	):
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Transfer",
				"company": COMPANY,
				"remarks": "DEMO-NON-BATCH-TRANSFER",
				"items": [
					{
						"item_code": "OMRON-BP",
						"qty": 2,
						"serial_no": "OMRON-001\nOMRON-002",
						"use_serial_batch_fields": 1,
						"s_warehouse": QUARANTINE_WH,
						"t_warehouse": SALES_WH,
					},
					{
						"item_code": "MASK-MED",
						"qty": 50,
						"s_warehouse": QUARANTINE_WH,
						"t_warehouse": SALES_WH,
					},
				],
			}
		)
		se.flags.pharma_release = "DEMO-NON-BATCH"
		se.insert(ignore_permissions=True)
		se.submit()


def seed_all(force=False):
	if not force and frappe.local.site != "pharma.localhost":
		frappe.throw(_("Use pharma.localhost for demo seeding (or pass force=True)."))

	install_custom_fields()
	ensure_erpnext_prerequisites(country="Vietnam", currency="VND")
	_ensure_company()
	global_defaults = frappe.get_doc("Global Defaults", "Global Defaults")
	global_defaults.update(
		{
			"default_company": COMPANY,
			"default_currency": "VND",
			"country": "Vietnam",
		}
	)
	global_defaults.save(ignore_permissions=True)
	if not frappe.db.get_single_value("System Settings", "setup_complete"):
		frappe.db.set_single_value("System Settings", "setup_complete", 1)
	frappe.db.set_default("setup_complete", 1)
	_ensure_warehouses()
	_ensure_parties()
	_ensure_items()
	_ensure_users()
	pos_profile = _ensure_pos_profile()
	_ensure_batches_and_stock()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- demo seeder commits the seeded dataset

	return {
		"company": COMPANY,
		"warehouses": [QUARANTINE_WH, SALES_WH, RETURN_WH],
		"pos_profile": pos_profile,
		"users": ["thukho@pharma.local", "duocsi@pharma.local", "quanly@pharma.local"],
		"batches": [
			"BATCH-EXPIRED",
			"BATCH-NEAR",
			"BATCH-FAR",
			"BATCH-HOLD",
			"BATCH-AMOX-01",
			"BATCH-IBU-01",
		],
	}
