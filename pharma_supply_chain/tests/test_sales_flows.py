from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, today

from pharma_supply_chain.api.customers import (
	create_customer,
	get_customer,
	search_customers,
	update_customer,
)
from pharma_supply_chain.api.portal import (
	cancel_prescription,
	cancel_sales_invoice,
	create_batch_release,
	create_prescription,
	create_purchase_receipt,
	create_sales_invoice,
	create_sales_return,
	get_portal_bootstrap,
	get_prescription_cart,
	get_prescription_history,
	list_batches,
	list_items,
	list_prescriptions,
	list_sales_invoices,
	pos_checkout,
	reject_prescription,
	reopen_prescription,
	update_prescription_scan,
	verify_prescription,
	verify_prescription_scan,
)
from pharma_supply_chain.api.prescription_ai import (
	_legacy_scan_prescription as scan_prescription,
)
from pharma_supply_chain.api.prescription_ai import (
	create_prescription_from_scan,
	create_sales_invoice_from_scan,
)
from pharma_supply_chain.api.selling_guard import assert_prescription_allowed
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file

COMPANY = "Test Sales Guard Co"
ABBR = "TSG"
SALES_WH = f"Sales - {ABBR}"
QUARANTINE_WH = f"Quarantine - {ABBR}"
RETURN_WH = f"Return - {ABBR}"
CUSTOMER = "TSG Walk-in Customer"
OTC_ITEM = "TSG-PARA-500"
ETC_ITEM = "TSG-AMOX-500"

CUST_COMPANY = "Test Customer API Co"
CUST_ABBR = "TCA"
CUST_ITEM = "TCA-CONSULT-OTC"
CUST_STOREKEEPER = "tca_storekeeper@example.com"
CUST_PHARMACIST = "tca_pharmacist@example.com"
CUST_MANAGER = "tca_manager@example.com"


def _make_prescription(status, *, with_evidence=True):
	doc_dict = {
		"doctype": "Prescription",
		"naming_series": "RX-.YYYY-.#####",
		"prescription_date": today(),
		"patient_name": "TSG Test Patient",
		"status": status,
		"items": [
			{
				"item_code": ETC_ITEM,
				"prescribed_qty": 10,
				"uom": "Viên",
				"instructions": "Uống 2 lần/ngày",
			}
		],
	}
	if with_evidence:
		fdoc = create_test_file(owner=frappe.session.user or "Administrator")
		doc_dict["attachment"] = fdoc.file_url
		doc_dict["consent_given"] = 1
	doc = frappe.get_doc(doc_dict)
	doc.insert(ignore_permissions=True)
	return doc


def _ensure_cust_user(email, first_name, roles):
	if not frappe.db.exists("User", email):
		u = frappe.new_doc("User")
		u.email = email
		u.first_name = first_name
		u.user_type = "System User"
		u.send_welcome_email = 0
		u.insert(ignore_permissions=True)
	else:
		u = frappe.get_doc("User", email)
	u.set("roles", [{"role": r} for r in roles])
	u.save(ignore_permissions=True)


class TestSalesGuard(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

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

		for full_name, short_name, restricted in (
			(SALES_WH, "Sales", 0),
			(QUARANTINE_WH, "Quarantine", 1),
			(RETURN_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": COMPANY,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Customer", CUSTOMER):
			group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
			territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": CUSTOMER,
					"customer_type": "Individual",
					"customer_group": group,
					"territory": territory,
				}
			).insert(ignore_permissions=True)

		for code, name, is_etc in (
			(OTC_ITEM, "TSG Paracetamol 500mg", 0),
			(ETC_ITEM, "TSG Amoxicillin 500mg", 1),
		):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": name,
						"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name")
						or "All Item Groups",
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"pharma_is_prescription_drug": is_etc,
					}
				).insert(ignore_permissions=True)

		cls.pending_rx = _make_prescription("Pending Verification")
		cls.verified_rx = _make_prescription("Verified")

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = QUARANTINE_WH
		settings.sales_warehouse = SALES_WH
		settings.return_warehouse = RETURN_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_otc_cart_needs_no_prescription(self):
		self.assertIsNone(assert_prescription_allowed([{"item_code": OTC_ITEM}]))

	def test_etc_cart_without_prescription_is_blocked(self):
		with self.assertRaises(frappe.ValidationError):
			assert_prescription_allowed([{"item_code": ETC_ITEM}])

	def test_etc_cart_with_pending_prescription_is_blocked(self):
		with self.assertRaises(frappe.ValidationError):
			assert_prescription_allowed([{"item_code": ETC_ITEM}], self.pending_rx.name)

	def test_etc_cart_with_verified_prescription_passes(self):
		self.assertEqual(
			assert_prescription_allowed([{"item_code": ETC_ITEM}], self.verified_rx.name),
			self.verified_rx.name,
		)

	def test_pos_checkout_blocks_etc_without_prescription(self):
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(customer=CUSTOMER, items=[{"item_code": ETC_ITEM, "qty": 1, "rate": 1000}])

	def test_pos_checkout_blocks_etc_with_pending_prescription(self):
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer=CUSTOMER,
				items=[{"item_code": ETC_ITEM, "qty": 1, "rate": 1000}],
				prescription=self.pending_rx.name,
			)

	def test_create_sales_invoice_blocks_etc_without_prescription(self):
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(
				{"customer": CUSTOMER, "items": [{"item_code": ETC_ITEM, "qty": 1, "rate": 1000}]}
			)

	def test_prescription_invalid_transition_is_blocked(self):
		rx = _make_prescription("Draft")
		rx.status = "Verified"
		with self.assertRaises(frappe.ValidationError):
			rx.save()

	def test_reject_requires_reason(self):
		rx = _make_prescription("Pending Verification")
		rx.status = "Rejected"
		with self.assertRaises(frappe.ValidationError):
			rx.save()

	def test_reject_and_reopen_prescription(self):
		rx = _make_prescription("Pending Verification")
		self.assertEqual(reject_prescription(rx.name, "Liều không hợp lý")["status"], "Rejected")
		self.assertEqual(reopen_prescription(rx.name, "Bác sĩ đã sửa đơn")["status"], "Pending Verification")
		rx.reload()
		self.assertIsNone(rx.verified_by)

	def test_cancel_prescription(self):
		rx = _make_prescription("Pending Verification")
		self.assertEqual(cancel_prescription(rx.name, "Bệnh nhân hủy")["status"], "Cancelled")

	def test_verify_prescription_sets_audit(self):
		rx = _make_prescription("Pending Verification")
		res = verify_prescription(rx.name)
		self.assertEqual(res["status"], "Verified")
		self.assertTrue(res["verified_by"])

	def test_verify_blocks_draft(self):
		rx = _make_prescription("Draft")
		with self.assertRaises(frappe.ValidationError):
			verify_prescription(rx.name)

	def test_verifier_segregation_blocks_self_verification(self):
		settings = frappe.get_single("Pharmacy Settings")
		settings.enforce_verifier_segregation = 1
		settings.save(ignore_permissions=True)
		try:
			rx = _make_prescription("Pending Verification")
			with self.assertRaises(frappe.PermissionError):
				verify_prescription(rx.name)
		finally:
			settings.enforce_verifier_segregation = 0
			settings.save(ignore_permissions=True)

	def test_create_prescription_forces_pending_status(self):
		res = create_prescription(
			{
				"patient_name": "TSG Force Status",
				"items": [{"item_code": ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}],
				"status": "Verified",
			}
		)
		self.assertEqual(res["status"], "Pending Verification")

	def test_prescription_cart_returns_items(self):
		rows = get_prescription_cart(self.verified_rx.name)
		self.assertEqual(rows["name"], self.verified_rx.name)
		self.assertEqual(len(rows["items"]), 1)
		self.assertEqual(rows["items"][0]["item_code"], ETC_ITEM)
		self.assertEqual(rows["items"][0]["qty"], 10)

	def test_prescription_cart_rejects_unverified(self):
		with self.assertRaises(frappe.ValidationError):
			get_prescription_cart(self.pending_rx.name)

	def test_pos_checkout_rejects_invalid_rows(self):
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(customer=CUSTOMER, items=[{"item_code": "", "qty": 1}])
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(customer=CUSTOMER, items=[{"item_code": ETC_ITEM, "qty": 0}])

	def test_list_items_paginates_and_searches_server_side(self):
		first = list_items(limit=1, start=0)
		self.assertEqual(len(first["items"]), 1)
		self.assertGreaterEqual(first["total"], 2)
		self.assertTrue(first["has_next"])

		found = list_items(search=ETC_ITEM, limit=5)
		self.assertIn(ETC_ITEM, [row.item_code for row in found["items"]])

	def test_list_prescriptions_paginates_with_prefetched_items(self):
		first = list_prescriptions(limit=1, start=0)
		self.assertEqual(len(first["items"]), 1)
		self.assertTrue(first["has_next"])
		self.assertTrue(first["items"][0]["items"])
		second = list_prescriptions(limit=1, start=1)
		self.assertNotEqual(first["items"][0]["name"], second["items"][0]["name"])

	def test_list_sales_invoices_returns_page_shape(self):
		res = list_sales_invoices(limit=5)
		self.assertIn("items", res)
		self.assertIn("total", res)
		self.assertIn("has_next", res)

	def test_list_batches_returns_page_shape(self):
		res = list_batches(limit=5)
		self.assertIn("items", res)
		self.assertIn("total", res)


class TestCustomerAPI(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", CUST_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": CUST_COMPANY,
					"abbr": CUST_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", CUST_ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": CUST_ITEM,
					"item_name": "TCA OTC Vitamin C",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 0,
					"pharma_is_prescription_drug": 0,
				}
			).insert(ignore_permissions=True)

		_ensure_cust_user(CUST_STOREKEEPER, "TCA Storekeeper", ["Stock User", "Purchase User"])
		_ensure_cust_user(CUST_PHARMACIST, "TCA Pharmacist", ["Sales User", "Pharma Pharmacist"])
		_ensure_cust_user(
			CUST_MANAGER,
			"TCA Manager",
			["Stock Manager", "Purchase Manager", "Sales Manager", "Accounts Manager"],
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_pharmacist_can_create_customer_with_name_and_phone(self):
		frappe.set_user(CUST_PHARMACIST)
		tag = frappe.generate_hash(length=5).upper()
		created = create_customer(
			{
				"customer_name": f"  Nguyễn   Văn  {tag} ",
				"mobile_no": "0901 234 567",
				"email_id": f"khach.{tag.lower()}@example.com",
				"tax_id": f"010-{tag}",
			}
		)

		self.assertEqual(created["customer_name"], f"Nguyễn Văn {tag}")
		self.assertEqual(created["mobile_no"], "0901234567")
		self.assertEqual(created["tax_id"], f"010{tag}")
		self.assertTrue(created["customer_primary_contact"])

		fetched = get_customer(created["name"])
		self.assertEqual(fetched["customer"]["name"], created["name"])
		self.assertEqual(fetched["customer"]["mobile_no"], "0901234567")
		self.assertEqual(fetched["invoices"], [])
		self.assertEqual(fetched["summary"]["total_invoices"], 0)

	def test_create_customer_requires_name(self):
		frappe.set_user(CUST_PHARMACIST)
		with self.assertRaises(frappe.ValidationError):
			create_customer({"customer_name": "   ", "mobile_no": "0902333444"})

	def test_duplicate_mobile_tax_id_and_name_rejected(self):
		frappe.set_user(CUST_PHARMACIST)
		tag = frappe.generate_hash(length=5).upper()
		first = create_customer(
			{
				"customer_name": f"Trần Thị Trùng {tag}",
				"mobile_no": "0903 111 222",
				"tax_id": f"MST-{tag}",
			}
		)
		self.assertEqual(first["mobile_no"], "0903111222")

		with self.assertRaises(frappe.ValidationError):
			create_customer(
				{
					"customer_name": f"Khách Khác A {tag}",
					"mobile_no": "+84903111222",
				}
			)

		with self.assertRaises(frappe.ValidationError):
			create_customer(
				{
					"customer_name": f"Khách Khác B {tag}",
					"mobile_no": "0903-111-222",
				}
			)

		with self.assertRaises(frappe.ValidationError):
			create_customer(
				{
					"customer_name": f"Khách Khác C {tag}",
					"mobile_no": "0903444555",
					"tax_id": f"mst {tag.lower()}",
				}
			)

		with self.assertRaises(frappe.ValidationError):
			create_customer(
				{
					"customer_name": f"  trần thị trùng   {tag.lower()} ",
					"mobile_no": "0903666777",
				}
			)

		second = create_customer(
			{
				"customer_name": f"Trần Thị Trùng {tag}",
				"mobile_no": "0903666777",
				"allow_duplicate_name": 1,
			}
		)
		self.assertNotEqual(second["name"], first["name"])
		self.assertEqual(second["mobile_no"], "0903666777")

	def test_weak_role_cannot_create_or_update_customer(self):
		frappe.set_user(CUST_PHARMACIST)
		tag = frappe.generate_hash(length=5).upper()
		cust = create_customer(
			{
				"customer_name": f"Khách Quyền {tag}",
				"mobile_no": "0904555666",
			}
		)

		frappe.set_user(CUST_STOREKEEPER)
		with self.assertRaises(frappe.PermissionError):
			create_customer(
				{
					"customer_name": f"Thủ Kho Tạo {tag}",
					"mobile_no": "0904777888",
				}
			)

		with self.assertRaises(frappe.PermissionError):
			update_customer(cust["name"], {"customer_name": "Thủ kho sửa"})

		frappe.set_user(CUST_PHARMACIST)
		with self.assertRaises(frappe.PermissionError):
			update_customer(cust["name"], {"disabled": 1})

	def test_manager_can_update_and_disable_customer_with_audit_trail(self):
		frappe.set_user(CUST_PHARMACIST)
		tag = frappe.generate_hash(length=5).upper()
		cust = create_customer(
			{
				"customer_name": f"Lê Văn Cũ {tag}",
				"mobile_no": "0905111222",
				"email_id": f"old.{tag.lower()}@example.com",
			}
		)

		frappe.set_user(CUST_MANAGER)
		updated = update_customer(
			cust["name"],
			{
				"customer_name": f"Lê Văn Mới {tag}",
				"mobile_no": "+84 905 999 888",
				"email_id": f"new.{tag.lower()}@example.com",
				"tax_id": f"030-{tag}",
				"disabled": 1,
			},
		)

		self.assertEqual(updated["customer_name"], f"Lê Văn Mới {tag}")
		self.assertEqual(updated["mobile_no"], "0905999888")
		self.assertEqual(updated["email_id"], f"new.{tag.lower()}@example.com")
		self.assertEqual(updated["tax_id"], f"030{tag}")
		self.assertEqual(updated["disabled"], 1)

		reloaded_cust = frappe.get_doc("Customer", cust["name"])
		self.assertEqual(reloaded_cust.mobile_no, "0905999888")
		self.assertEqual(reloaded_cust.email_id, f"new.{tag.lower()}@example.com")

		contact_doc = frappe.get_doc("Contact", reloaded_cust.customer_primary_contact)
		self.assertEqual(contact_doc.mobile_no, "0905999888")
		self.assertEqual(contact_doc.email_id, f"new.{tag.lower()}@example.com")

		res_default = search_customers(query=tag)
		self.assertFalse(any(r["name"] == cust["name"] for r in res_default["items"]))
		res_with_disabled = search_customers(query=tag, include_disabled=1)
		self.assertTrue(any(r["name"] == cust["name"] for r in res_with_disabled["items"]))

		self.assertTrue(frappe.db.exists("Version", {"ref_doctype": "Customer", "docname": cust["name"]}))

	def test_search_customers_pagination_and_get_customer_history(self):
		frappe.set_user(CUST_PHARMACIST)
		tag = frappe.generate_hash(length=5).upper()
		created_list = []
		base_digits = str(abs(hash(tag)))[:6].ljust(6, "0")
		for idx in range(5):
			created_list.append(
				create_customer(
					{
						"customer_name": f"Phân Trang {tag} #{idx}",
						"mobile_no": f"091{idx}{base_digits}",
					}
				)
			)

		target = created_list[0]
		target_phone = f"0988{base_digits}"
		update_customer(target["name"], {"mobile_no": target_phone})

		page1 = search_customers(query=tag, limit=2, offset=0)
		self.assertEqual(page1["total"], 5)
		self.assertEqual(len(page1["items"]), 2)
		self.assertTrue(page1["has_more"])

		page3 = search_customers(query=tag, limit=2, offset=4)
		self.assertEqual(page3["total"], 5)
		self.assertEqual(len(page3["items"]), 1)
		self.assertFalse(page3["has_more"])

		by_phone = search_customers(query=f"{target_phone[:4]} {target_phone[4:]}")
		self.assertTrue(any(r["name"] == target["name"] for r in by_phone["items"]))

		frappe.set_user(CUST_MANAGER)
		inv = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": CUST_COMPANY,
				"customer": target["name"],
				"currency": "VND",
				"conversion_rate": 1,
				"selling_price_list": "Standard Selling",
				"price_list_currency": "VND",
				"plc_conversion_rate": 1,
				"posting_date": today(),
				"due_date": today(),
				"update_stock": 0,
				"items": [
					{
						"item_code": CUST_ITEM,
						"qty": 2,
						"rate": 15000,
					}
				],
			}
		)
		inv.insert()
		inv.submit()

		frappe.set_user(CUST_PHARMACIST)
		details = get_customer(target["name"])
		self.assertEqual(details["summary"]["total_invoices"], 1)
		self.assertEqual(flt(details["summary"]["total_spent"]), flt(inv.grand_total))
		self.assertEqual(len(details["invoices"]), 1)
		self.assertEqual(details["invoices"][0]["name"], inv.name)


SCR_COMPANY = "Test Sales Customer Req Co"
SCR_ABBR = "SCR"
SCR_Q_WH = f"Quarantine - {SCR_ABBR}"
SCR_S_WH = f"Sales - {SCR_ABBR}"
SCR_R_WH = f"Return - {SCR_ABBR}"
SCR_SUPPLIER = "SCR Pharma Supplier"
SCR_OTC_ITEM = "SCR-PARA-500"
SCR_ETC_ITEM = "SCR-AMOX-500"
SCR_PHARMACIST = "scr_pharmacist@example.com"
SCR_MANAGER = "scr_manager@example.com"


class TestSalesCustomerRequirements(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", SCR_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": SCR_COMPANY,
					"abbr": SCR_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		parent_wh = f"All Warehouses - {SCR_ABBR}"
		for full_name, short_name, restricted in (
			(SCR_Q_WH, "Quarantine", 1),
			(SCR_S_WH, "Sales", 0),
			(SCR_R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": SCR_COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Supplier", SCR_SUPPLIER):
			sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": SCR_SUPPLIER,
					"supplier_group": sg,
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)

		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		for code, name, is_etc in (
			(SCR_OTC_ITEM, "SCR Paracetamol 500mg", 0),
			(SCR_ETC_ITEM, "SCR Amoxicillin 500mg", 1),
		):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": name,
						"item_group": ig,
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"has_batch_no": 1,
						"create_new_batch": 1,
						"has_expiry_date": 1,
						"shelf_life_in_days": 730,
						"pharma_is_prescription_drug": is_etc,
					}
				).insert(ignore_permissions=True)

		_ensure_cust_user(SCR_PHARMACIST, "SCR Pharmacist", ["Sales User", "Pharma Pharmacist"])
		_ensure_cust_user(
			SCR_MANAGER,
			"SCR Manager",
			["Stock Manager", "Purchase Manager", "Sales Manager", "Accounts Manager"],
		)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = SCR_Q_WH
		settings.sales_warehouse = SCR_S_WH
		settings.return_warehouse = SCR_R_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_pos_checkout_rejects_missing_customer(self):
		frappe.set_user(SCR_PHARMACIST)
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer="", warehouse=SCR_S_WH, items=[{"item_code": SCR_OTC_ITEM, "qty": 1, "rate": 1500}]
			)

	def test_create_sales_invoice_rejects_missing_customer(self):
		frappe.set_user(SCR_PHARMACIST)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(
				{
					"company": SCR_COMPANY,
					"warehouse": SCR_S_WH,
					"customer": "",
					"items": [{"item_code": SCR_OTC_ITEM, "qty": 1, "rate": 1500}],
				}
			)

	def test_create_sales_invoice_from_scan_rejects_missing_customer(self):
		frappe.set_user("Administrator")
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "SCR Patient No Customer",
				"customer": None,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"verified_by_pharmacist": 1,
				"scan_status": "Scanned",
				"items": [
					{
						"extracted_drug_name": "SCR Paracetamol 500mg",
						"matched_item": SCR_OTC_ITEM,
						"qty": 2,
						"uom": "Viên",
						"is_prescription_drug": 0,
					}
				],
			}
		).insert(ignore_permissions=True)

		frappe.set_user(SCR_PHARMACIST)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

	def test_new_customer_checkout_and_invoice_preserve_customer_and_receipt_info(self):
		tag = frappe.generate_hash(length=5).upper()
		otc_batch = f"SCR-OTC-{tag}"
		etc_batch = f"SCR-ETC-{tag}"

		frappe.set_user(SCR_MANAGER)
		create_purchase_receipt(
			{
				"company": SCR_COMPANY,
				"supplier": SCR_SUPPLIER,
				"warehouse": SCR_Q_WH,
				"items": [
					{
						"item_code": SCR_OTC_ITEM,
						"qty": 30,
						"rate": 800,
						"batch_no": otc_batch,
						"expiry_date": add_days(today(), 120),
					},
					{
						"item_code": SCR_ETC_ITEM,
						"qty": 30,
						"rate": 1200,
						"batch_no": etc_batch,
						"expiry_date": add_days(today(), 150),
					},
				],
			}
		)
		create_batch_release(batch_no=otc_batch, qty=30, inspection_notes="SCR OTC OK")
		create_batch_release(batch_no=etc_batch, qty=30, inspection_notes="SCR ETC OK")

		frappe.set_user(SCR_PHARMACIST)
		new_cust = create_customer(
			{
				"customer_name": f"Khách Quầy Mới {tag}",
				"mobile_no": f"0976{str(abs(hash(tag)))[:6].ljust(6, '0')}",
			}
		)

		# OTC POS checkout returns customer_name and empty prescription
		otc_receipt = pos_checkout(
			customer=new_cust["name"],
			warehouse=SCR_S_WH,
			items=[{"item_code": SCR_OTC_ITEM, "qty": 2, "rate": 1500}],
		)
		self.assertEqual(otc_receipt["customer"], new_cust["name"])
		self.assertEqual(otc_receipt["customer_name"], new_cust["customer_name"])
		self.assertEqual(otc_receipt["prescription"], "")
		self.assertEqual(
			frappe.db.get_value("Sales Invoice", otc_receipt["name"], "customer"), new_cust["name"]
		)

		# ETC POS checkout with Verified prescription returns customer_name and prescription ID
		rx_file = create_test_file(owner=SCR_PHARMACIST)
		rx = frappe.get_doc(
			{
				"doctype": "Prescription",
				"naming_series": "RX-.YYYY-.#####",
				"prescription_date": today(),
				"patient_name": new_cust["customer_name"],
				"attachment": rx_file.file_url,
				"consent_given": 1,
				"status": "Verified",
				"items": [
					{
						"item_code": SCR_ETC_ITEM,
						"prescribed_qty": 2,
						"uom": "Viên",
						"instructions": "Uống sau ăn",
					}
				],
			}
		).insert()

		etc_receipt = pos_checkout(
			customer=new_cust["name"],
			warehouse=SCR_S_WH,
			prescription=rx.name,
			items=[{"item_code": SCR_ETC_ITEM, "qty": 2, "rate": 3000}],
		)
		self.assertEqual(etc_receipt["customer"], new_cust["name"])
		self.assertEqual(etc_receipt["customer_name"], new_cust["customer_name"])
		self.assertEqual(etc_receipt["prescription"], rx.name)

		# Sales Invoice form API preserves the selected customer
		inv_res = create_sales_invoice(
			{
				"company": SCR_COMPANY,
				"warehouse": SCR_S_WH,
				"customer": new_cust["name"],
				"items": [{"item_code": SCR_OTC_ITEM, "qty": 3, "rate": 1500}],
			}
		)
		self.assertEqual(frappe.db.get_value("Sales Invoice", inv_res["name"], "customer"), new_cust["name"])

	def test_search_customers_handles_over_50_customers(self):
		tag = frappe.generate_hash(length=5).upper()
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
		terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"

		frappe.set_user("Administrator")
		for idx in range(54):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": f"Over50 {tag} {idx:02d}",
					"customer_type": "Individual",
					"customer_group": cg,
					"territory": terr,
				}
			).insert(ignore_permissions=True)

		frappe.set_user(SCR_PHARMACIST)
		phone_55 = f"0977{str(abs(hash(tag)))[:6].ljust(6, '0')}"
		cust_55 = create_customer(
			{
				"customer_name": f"Over50 {tag} 55th",
				"mobile_no": phone_55,
			}
		)

		res = search_customers(query=tag, limit=20, offset=0)
		self.assertEqual(res["total"], 55)
		self.assertEqual(len(res["items"]), 20)
		self.assertTrue(res["has_more"])

		found_by_phone = search_customers(query=phone_55, limit=20, offset=0)
		self.assertTrue(any(r["name"] == cust_55["name"] for r in found_by_phone["items"]))


SCAN_SALES_ONLY = "scan_sales_only@example.com"
SCAN_PHARMACIST = "scan_pharmacist@example.com"
SCAN_CUSTOMER = "SCAN RBAC Customer"


class TestPrescriptionScanVerificationRBAC(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", SCR_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": SCR_COMPANY,
					"abbr": SCR_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		parent_wh = f"All Warehouses - {SCR_ABBR}"
		for full_name, short_name, restricted in (
			(SCR_Q_WH, "Quarantine", 1),
			(SCR_S_WH, "Sales", 0),
			(SCR_R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": SCR_COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Customer", SCAN_CUSTOMER):
			cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
			terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": SCAN_CUSTOMER,
					"customer_type": "Individual",
					"customer_group": cg,
					"territory": terr,
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", SCR_OTC_ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": SCR_OTC_ITEM,
					"item_name": "SCR Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"create_new_batch": 1,
					"has_expiry_date": 1,
					"shelf_life_in_days": 730,
					"pharma_is_prescription_drug": 0,
				}
			).insert(ignore_permissions=True)

		_ensure_cust_user(SCAN_SALES_ONLY, "Scan Sales Only", ["Sales User"])
		_ensure_cust_user(SCAN_PHARMACIST, "Scan Pharmacist", ["Sales User", "Pharma Pharmacist"])

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = SCR_Q_WH
		settings.sales_warehouse = SCR_S_WH
		settings.return_warehouse = SCR_R_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _create_scanned_doc(self):
		fdoc = create_test_file()
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Bệnh nhân Kiểm Quyền Scan",
				"customer": SCAN_CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"items": [
					{
						"extracted_drug_name": "SCR Paracetamol 500mg",
						"matched_item": SCR_OTC_ITEM,
						"qty": 2,
						"uom": "Viên",
						"is_prescription_drug": 0,
					}
				],
			}
		).insert(ignore_permissions=True)

	def test_sales_user_only_cannot_verify_scan_via_api(self):
		scan = self._create_scanned_doc()
		frappe.set_user(SCAN_SALES_ONLY)
		with self.assertRaises(frappe.PermissionError):
			verify_prescription_scan(scan.name, 1)

	def test_sales_user_only_cannot_toggle_verified_flag_via_doc_save(self):
		scan = self._create_scanned_doc()
		frappe.set_user(SCAN_SALES_ONLY)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		doc.verified_by_pharmacist = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_sales_user_only_can_still_edit_customer_and_items(self):
		scan = self._create_scanned_doc()
		frappe.set_user(SCAN_SALES_ONLY)
		updated = update_prescription_scan(
			name=scan.name,
			customer=SCAN_CUSTOMER,
			items=[
				{
					"extracted_drug_name": "Paracetamol 500mg (edited)",
					"matched_item": SCR_OTC_ITEM,
					"qty": 4,
					"dosage_instruction": "Uống sau ăn",
				}
			],
		)
		self.assertEqual(updated["verified_by_pharmacist"], 0)
		self.assertEqual(len(updated["items"]), 1)
		self.assertEqual(updated["items"][0]["qty"], 4)

	def test_sales_user_only_cannot_create_rx_or_invoice_from_verified_scan(self):
		scan = self._create_scanned_doc()
		frappe.set_user(SCAN_PHARMACIST)
		verify_prescription_scan(scan.name, 1)

		frappe.set_user(SCAN_SALES_ONLY)
		with self.assertRaises(frappe.PermissionError):
			create_prescription_from_scan(scan.name)
		with self.assertRaises(frappe.PermissionError):
			create_sales_invoice_from_scan(scan.name)

	def test_pharmacist_with_sales_user_can_verify_and_create_rx_and_invoice(self):
		scan = self._create_scanned_doc()
		frappe.set_user(SCAN_PHARMACIST)
		verified = verify_prescription_scan(scan.name, 1)
		self.assertEqual(verified["verified_by_pharmacist"], 1)
		self.assertEqual(verified["verified_by"], SCAN_PHARMACIST)
		self.assertTrue(verified["verified_on"])

		rx_res = create_prescription_from_scan(scan.name)
		self.assertTrue(rx_res["prescription"])

		inv_res = create_sales_invoice_from_scan(scan.name)
		self.assertTrue(inv_res["sales_invoice"])
		self.assertEqual(
			frappe.db.get_value("Sales Invoice", inv_res["sales_invoice"], "customer"), SCAN_CUSTOMER
		)

	def test_system_manager_can_verify_and_unverify_scan(self):
		scan = self._create_scanned_doc()
		frappe.set_user("Administrator")
		verified = verify_prescription_scan(scan.name, 1)
		self.assertEqual(verified["verified_by_pharmacist"], 1)
		self.assertEqual(verified["verified_by"], "Administrator")
		self.assertTrue(verified["verified_on"])

		unverified = verify_prescription_scan(scan.name, 0)
		self.assertEqual(unverified["verified_by_pharmacist"], 0)
		self.assertIsNone(unverified["verified_by"])
		self.assertIsNone(unverified["verified_on"])


SYNC_ETC_ITEM = "SYNC-AMOX-500"
SYNC_OTC_ITEM = "SYNC-PARA-500"
SYNC_CUSTOMER = "SYNC Test Customer"


class TestPrescriptionInvoiceSync(IntegrationTestCase):
	"""SALE-08 (#20): UOM conversion matching, clear mismatch errors, Verified-only filter, Invoice Draft."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		for uom_name in ("Viên", "Hộp"):
			if not frappe.db.exists("UOM", uom_name):
				frappe.get_doc({"doctype": "UOM", "uom_name": uom_name}).insert(ignore_permissions=True)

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

		for full_name, short_name, restricted in (
			(SALES_WH, "Sales", 0),
			(QUARANTINE_WH, "Quarantine", 1),
			(RETURN_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": COMPANY,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Customer", SYNC_CUSTOMER):
			group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
			territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": SYNC_CUSTOMER,
					"customer_type": "Individual",
					"customer_group": group,
					"territory": territory,
				}
			).insert(ignore_permissions=True)

		item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		for code, name, is_etc in (
			(SYNC_ETC_ITEM, "SYNC Amoxicillin 500mg", 1),
			(SYNC_OTC_ITEM, "SYNC Paracetamol 500mg", 0),
		):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": name,
						"item_group": item_group,
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"has_batch_no": 0,
						"pharma_is_prescription_drug": is_etc,
						"uoms": [
							{"uom": "Viên", "conversion_factor": 1},
							{"uom": "Hộp", "conversion_factor": 10},
						],
					}
				).insert(ignore_permissions=True)

		# Seed plenty of stock in SALES_WH for both non-batch items
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": SYNC_ETC_ITEM,
						"t_warehouse": SALES_WH,
						"qty": 200,
						"uom": "Viên",
						"basic_rate": 2000,
					},
					{
						"item_code": SYNC_OTC_ITEM,
						"t_warehouse": SALES_WH,
						"qty": 200,
						"uom": "Viên",
						"basic_rate": 1000,
					},
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = QUARANTINE_WH
		settings.sales_warehouse = SALES_WH
		settings.return_warehouse = RETURN_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _make_rx(self, items, status="Verified"):
		fdoc = create_test_file(owner=frappe.session.user or "Administrator")
		rx = frappe.get_doc(
			{
				"doctype": "Prescription",
				"naming_series": "RX-.YYYY-.#####",
				"prescription_date": today(),
				"patient_name": "SYNC Patient",
				"attachment": fdoc.file_url,
				"consent_given": 1,
				"status": status,
				"items": items,
			}
		)
		rx.insert(ignore_permissions=True)
		return rx

	def _make_invoice(self, items, prescription=None):
		inv = frappe.new_doc("Sales Invoice")
		inv.company = COMPANY
		inv.customer = SYNC_CUSTOMER
		inv.currency = "VND"
		inv.conversion_rate = 1
		inv.posting_date = today()
		inv.due_date = today()
		inv.update_stock = 1
		inv.set_warehouse = SALES_WH
		if prescription:
			inv.pharma_prescription = prescription
		for row in items:
			inv.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": row["qty"],
					"uom": row["uom"],
					"rate": row.get("rate", 3000),
					"warehouse": SALES_WH,
				},
			)
		return inv

	def test_uom_conversion_and_line_grouping_passes_submit(self):
		# Prescription: 1 Hộp (= 10 Viên)
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 1, "uom": "Hộp"}])
		# Invoice split into 2 lines: 4 Viên + 6 Viên = 10 Viên
		inv = self._make_invoice(
			[
				{"item_code": SYNC_ETC_ITEM, "qty": 4, "uom": "Viên"},
				{"item_code": SYNC_ETC_ITEM, "qty": 6, "uom": "Viên"},
			],
			prescription=rx.name,
		)
		inv.insert(ignore_permissions=True)
		inv.submit()
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, inv.name)

	def test_reverse_uom_conversion_vien_to_hop_passes_submit(self):
		# Prescription: 10 Viên; Invoice: 1 Hộp (= 10 Viên)
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 10, "uom": "Viên"}])
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 1, "uom": "Hộp", "rate": 30000}],
			prescription=rx.name,
		)
		inv.insert(ignore_permissions=True)
		inv.submit()
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")

	def test_quantity_mismatch_fails_before_submit_with_item_details(self):
		# Prescription: 1 Hộp (= 10 Viên); Invoice: 8 Viên (short by 2)
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 1, "uom": "Hộp"}])
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 8, "uom": "Viên"}],
			prescription=rx.name,
		)
		with self.assertRaises(frappe.ValidationError) as ctx:
			inv.insert(ignore_permissions=True)
		msg = str(ctx.exception)
		self.assertIn(SYNC_ETC_ITEM, msg)
		self.assertIn("10", msg)
		self.assertIn("8", msg)

	def test_non_verified_prescription_is_rejected_on_invoice_validate(self):
		pending_rx = self._make_rx(
			[{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}],
			status="Pending Verification",
		)
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 5, "uom": "Viên"}],
			prescription=pending_rx.name,
		)
		with self.assertRaises(frappe.ValidationError):
			inv.insert(ignore_permissions=True)

	def test_list_prescriptions_verified_available_filter(self):
		rx_pending = self._make_rx(
			[{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}],
			status="Pending Verification",
		)
		rx_verified = self._make_rx(
			[{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}],
			status="Verified",
		)
		page = list_prescriptions(status="Verified", available_only=1, limit=100)
		rows = page["items"]
		names = {r["name"] for r in rows}
		self.assertIn(rx_verified.name, names)
		self.assertNotIn(rx_pending.name, names)
		for r in rows:
			self.assertEqual(r["status"], "Verified")
			self.assertFalse(r.get("sales_invoice"))

	def test_prescription_scan_invoice_draft_to_invoiced_lifecycle(self):
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "SYNC Scan Patient",
				"customer": SYNC_CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 1,
				"items": [
					{
						"extracted_drug_name": "SYNC Paracetamol 500mg",
						"matched_item": SYNC_OTC_ITEM,
						"qty": 3,
						"uom": "Viên",
						"is_prescription_drug": 0,
					}
				],
			}
		).insert(ignore_permissions=True)

		res = create_sales_invoice_from_scan(scan.name)
		inv_name = res["sales_invoice"]
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoice Draft")
		self.assertEqual(scan.sales_invoice, inv_name)
		self.assertEqual(frappe.db.get_value("Sales Invoice", inv_name, "docstatus"), 0)

		# Submit transitions scan_status -> Invoiced
		inv = frappe.get_doc("Sales Invoice", inv_name)
		inv.submit()
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")

		# Cancel reverts scan_status -> Scanned and clears sales_invoice
		inv.cancel()
		scan.reload()
		self.assertEqual(scan.scan_status, "Scanned")
		self.assertFalse(scan.sales_invoice)

	def test_deleting_draft_invoice_reverts_scan_status(self):
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "SYNC Draft Delete Patient",
				"customer": SYNC_CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 1,
				"items": [
					{
						"extracted_drug_name": "SYNC Paracetamol 500mg",
						"matched_item": SYNC_OTC_ITEM,
						"qty": 2,
						"uom": "Viên",
						"is_prescription_drug": 0,
					}
				],
			}
		).insert(ignore_permissions=True)

		res = create_sales_invoice_from_scan(scan.name)
		inv_name = res["sales_invoice"]
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoice Draft")

		frappe.delete_doc("Sales Invoice", inv_name, ignore_permissions=True)
		scan.reload()
		self.assertEqual(scan.scan_status, "Scanned")
		self.assertFalse(scan.sales_invoice)

	def test_cancel_invoice_reopens_prescription_and_adds_audit(self):
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 3, "uom": "Viên"}])
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 3, "uom": "Viên"}],
			prescription=rx.name,
		)
		inv.insert(ignore_permissions=True)
		inv.submit()

		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, inv.name)

		res = cancel_sales_invoice(inv.name)
		self.assertEqual(res["docstatus"], 2)
		self.assertEqual(res["reopened_prescription"], rx.name)

		rx.reload()
		self.assertEqual(rx.status, "Verified")
		self.assertFalse(rx.sales_invoice)

		history_texts = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx.name))
		self.assertIn("[Hủy hóa đơn]", history_texts)
		self.assertIn(inv.name, history_texts)

	def test_sales_return_keeps_prescription_dispensed_and_records_audit(self):
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 4, "uom": "Viên"}])
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 4, "uom": "Viên"}],
			prescription=rx.name,
		)
		inv.insert(ignore_permissions=True)
		inv.submit()

		ret_res = create_sales_return(inv.name, RETURN_WH, {SYNC_ETC_ITEM: 2})
		self.assertEqual(ret_res["prescription"], rx.name)
		self.assertEqual(ret_res["warehouse"], RETURN_WH)

		# Business rule (SALE-09): Return keeps Prescription Dispensed & linked to original invoice
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, inv.name)

		history_texts = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx.name))
		self.assertIn("[Trả hàng]", history_texts)
		self.assertIn(ret_res["name"], history_texts)

		# Cancelling the return invoice must NOT reopen the Prescription
		cancel_ret = cancel_sales_invoice(ret_res["name"])
		self.assertEqual(cancel_ret["reopened_prescription"], "")
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, inv.name)

		history_texts_after = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx.name))
		self.assertIn("[Hủy phiếu trả hàng]", history_texts_after)

	def test_pharmacist_sales_return_permission_controlled_by_settings(self):
		pharm_email = "sync_pharmacist_ret@example.com"
		_ensure_cust_user(pharm_email, "Sync Pharmacist", ["Pharma Pharmacist", "Sales User"])

		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}])
		inv = self._make_invoice(
			[{"item_code": SYNC_ETC_ITEM, "qty": 2, "uom": "Viên"}],
			prescription=rx.name,
		)
		inv.insert(ignore_permissions=True)
		inv.submit()

		# Default: allow_pharmacist_sales_return = 0 -> Pharmacist blocked
		settings = frappe.get_single("Pharmacy Settings")
		settings.allow_pharmacist_sales_return = 0
		settings.save(ignore_permissions=True)

		frappe.set_user(pharm_email)
		self.assertFalse(get_portal_bootstrap()["capabilities"]["can_return"])
		with self.assertRaises(frappe.PermissionError):
			create_sales_return(inv.name, RETURN_WH, {SYNC_ETC_ITEM: 1})

		# Enabled: allow_pharmacist_sales_return = 1 -> Pharmacist allowed
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.allow_pharmacist_sales_return = 1
		settings.save(ignore_permissions=True)

		try:
			frappe.set_user(pharm_email)
			self.assertTrue(get_portal_bootstrap()["capabilities"]["can_return"])
			ret_res = create_sales_return(inv.name, RETURN_WH, {SYNC_ETC_ITEM: 1})
			self.assertTrue(ret_res["name"])
			self.assertEqual(ret_res["prescription"], rx.name)
			rx.reload()
			self.assertEqual(rx.status, "Dispensed")
		finally:
			frappe.set_user("Administrator")
			settings = frappe.get_single("Pharmacy Settings")
			settings.allow_pharmacist_sales_return = 0
			settings.save(ignore_permissions=True)

	def test_ai_scan_uses_patched_mock_without_real_ai_call(self):
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "SYNC Patched AI Patient",
				"customer": SYNC_CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		with patch(
			"pharma_supply_chain.api.prescription_ai._call_gemini_vision",
			side_effect=AssertionError("Must not call real Gemini AI service in unit tests"),
		):
			res = scan_prescription(scan.name)

		self.assertEqual(res["scan_status"], "Scanned")
		self.assertEqual(res["ai_mode"], "Mock Fallback")
		self.assertGreaterEqual(res["items_count"], 1)

	def test_etc_blocked_at_scan_when_linked_prescription_not_verified(self):
		pending_rx = self._make_rx(
			[{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}],
			status="Pending Verification",
		)
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "SYNC Unverified Rx Scan",
				"customer": SYNC_CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 1,
				"prescription": pending_rx.name,
				"items": [
					{
						"extracted_drug_name": "SYNC Amoxicillin 500mg",
						"matched_item": SYNC_ETC_ITEM,
						"qty": 2,
						"uom": "Viên",
						"is_prescription_drug": 1,
					}
				],
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

	def test_pos_checkout_matches_or_blocks_mismatched_prescription(self):
		rx = self._make_rx([{"item_code": SYNC_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}])

		# Mismatched qty (3 vs 5) must be rejected with clear item detail
		with self.assertRaises(frappe.ValidationError) as ctx:
			pos_checkout(
				customer=SYNC_CUSTOMER,
				items=[{"item_code": SYNC_ETC_ITEM, "qty": 3, "uom": "Viên", "rate": 3000}],
				prescription=rx.name,
			)
		self.assertIn(SYNC_ETC_ITEM, str(ctx.exception))

		# Matching qty (5 vs 5) succeeds and dispenses the prescription
		receipt = pos_checkout(
			customer=SYNC_CUSTOMER,
			items=[{"item_code": SYNC_ETC_ITEM, "qty": 5, "uom": "Viên", "rate": 3000}],
			prescription=rx.name,
		)
		self.assertTrue(receipt["name"])
		self.assertEqual(receipt["prescription"], rx.name)
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, receipt["name"])
