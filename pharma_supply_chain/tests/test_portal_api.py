import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.api.portal import (
	create_batch_release,
	create_purchase_receipt,
	create_sales_return,
	get_batch_detail,
	get_portal_bootstrap,
	pos_checkout,
	save_pharmacy_settings,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

COMPANY = "Test Portal API Co"
ABBR = "TPA"
Q_WH = f"Quarantine - {ABBR}"
S_WH = f"Sales - {ABBR}"
R_WH = f"Return - {ABBR}"
ITEM = "TPA-PARA-500"
SUPPLIER = "TPA Pharma Supplier"
CUSTOMER = "TPA Walk-in Customer"
STOREKEEPER = "tpa_storekeeper@example.com"
PHARMACIST = "tpa_pharmacist@example.com"
MANAGER = "tpa_manager@example.com"


def _ensure_user(email, first_name, roles):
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


class TestPortalAPI(IntegrationTestCase):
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

		parent_wh = f"All Warehouses - {ABBR}"
		for full_name, wh_name, restricted in (
			(Q_WH, "Quarantine", 1),
			(S_WH, "Sales", 0),
			(R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": wh_name,
						"company": COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Supplier", SUPPLIER):
			sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": SUPPLIER,
					"supplier_group": sg,
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Customer", CUSTOMER):
			cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
			terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": CUSTOMER,
					"customer_type": "Individual",
					"customer_group": cg,
					"territory": terr,
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": "TPA Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"create_new_batch": 1,
					"has_expiry_date": 1,
					"shelf_life_in_days": 730,
					"pharma_active_ingredient": "Paracetamol",
				}
			).insert(ignore_permissions=True)

		_ensure_user(STOREKEEPER, "TPA Storekeeper", ["Stock User", "Purchase User"])
		_ensure_user(PHARMACIST, "TPA Pharmacist", ["Sales User", "Pharma Pharmacist"])
		_ensure_user(
			MANAGER, "TPA Manager", ["Stock Manager", "Purchase Manager", "Sales Manager", "Accounts Manager"]
		)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = Q_WH
		settings.sales_warehouse = S_WH
		settings.return_warehouse = R_WH
		settings.expiry_alert_days = 90
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_portal_bootstrap_rbac_flags(self):
		frappe.set_user(STOREKEEPER)
		boot_sk = get_portal_bootstrap()
		self.assertTrue(boot_sk["capabilities"]["can_buy_stock"])
		self.assertFalse(boot_sk["capabilities"]["can_manage_qc"])
		self.assertFalse(boot_sk["capabilities"]["can_sell"])
		self.assertFalse(boot_sk["capabilities"]["can_edit_settings"])

		frappe.set_user(PHARMACIST)
		boot_ph = get_portal_bootstrap()
		self.assertTrue(boot_ph["capabilities"]["can_sell"])
		self.assertTrue(boot_ph["capabilities"]["can_verify_rx"])
		self.assertFalse(boot_ph["capabilities"]["can_manage_qc"])

		frappe.set_user(MANAGER)
		boot_mgr = get_portal_bootstrap()
		self.assertTrue(boot_mgr["capabilities"]["can_manage_qc"])
		self.assertTrue(boot_mgr["capabilities"]["can_edit_settings"])
		self.assertTrue(boot_mgr["capabilities"]["can_return"])

	def test_portal_purchase_receipt_and_batch_release(self):
		batch_id = f"TPA-REL-{frappe.generate_hash(length=5).upper()}"

		frappe.set_user(STOREKEEPER)
		pr_res = create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [
					{
						"item_code": ITEM,
						"qty": 50,
						"rate": 1000,
						"batch_no": batch_id,
						"expiry_date": add_days(today(), 180),
					}
				],
			}
		)
		self.assertEqual(pr_res["docstatus"], 1)

		detail_before = get_batch_detail(batch_id)
		self.assertEqual(detail_before["batch"]["pharma_quality_status"], "Quarantine")

		frappe.set_user(MANAGER)
		rel_res = create_batch_release(
			batch_no=batch_id, qty=50, inspection_notes="QC portal release test OK"
		)
		self.assertTrue(rel_res["release"])
		self.assertTrue(rel_res["transfer"])

		detail_after = get_batch_detail(batch_id)
		self.assertEqual(detail_after["batch"]["pharma_quality_status"], "Released")
		sales_bal = next((r["qty"] for r in detail_after["balances"] if r["warehouse"] == S_WH), 0)
		self.assertEqual(sales_bal, 50)

	def test_portal_pos_checkout_fefo_and_return_guard(self):
		near_batch = f"TPA-NEAR-{frappe.generate_hash(length=5).upper()}"
		far_batch = f"TPA-FAR-{frappe.generate_hash(length=5).upper()}"

		frappe.set_user(MANAGER)
		create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [
					{
						"item_code": ITEM,
						"qty": 30,
						"rate": 1000,
						"batch_no": far_batch,
						"expiry_date": add_days(today(), 300),
					},
					{
						"item_code": ITEM,
						"qty": 30,
						"rate": 1000,
						"batch_no": near_batch,
						"expiry_date": add_days(today(), 45),
					},
				],
			}
		)
		create_batch_release(batch_no=far_batch, qty=30, inspection_notes="Release far batch")
		create_batch_release(batch_no=near_batch, qty=30, inspection_notes="Release near batch")

		# Pharmacist performs POS checkout without explicit batch -> FEFO must pick near_batch
		frappe.set_user(PHARMACIST)
		receipt = pos_checkout(
			customer=CUSTOMER,
			warehouse=S_WH,
			items=[{"item_code": ITEM, "qty": 10, "rate": 2500}],
		)
		self.assertTrue(receipt["name"])
		self.assertIn(near_batch, receipt["deducted_items"][0]["batches"])

		# Manager tries returning directly into Sales warehouse -> must be rejected by quality.py
		frappe.set_user(MANAGER)
		with self.assertRaises(frappe.ValidationError):
			create_sales_return(source_invoice=receipt["name"], warehouse=S_WH)

		# Returning into Return warehouse succeeds
		ret_res = create_sales_return(source_invoice=receipt["name"], warehouse=R_WH)
		self.assertEqual(ret_res["return_against"], receipt["name"])
		self.assertEqual(ret_res["warehouse"], R_WH)

	def test_portal_settings_permission_and_validation(self):
		frappe.set_user(STOREKEEPER)
		with self.assertRaises(frappe.PermissionError):
			save_pharmacy_settings(quarantine_warehouse=Q_WH, sales_warehouse=S_WH, return_warehouse=R_WH)

		frappe.set_user(MANAGER)
		with self.assertRaises(frappe.ValidationError):
			save_pharmacy_settings(quarantine_warehouse=S_WH, sales_warehouse=S_WH, return_warehouse=R_WH)

		saved = save_pharmacy_settings(
			quarantine_warehouse=Q_WH,
			sales_warehouse=S_WH,
			return_warehouse=R_WH,
			expiry_alert_days=60,
		)
		self.assertEqual(saved["expiry_alert_days"], 60)
