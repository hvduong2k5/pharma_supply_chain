import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.api.customers import create_customer
from pharma_supply_chain.api.portal import (
	cancel_prescription,
	cancel_sales_invoice,
	create_batch_release,
	create_prescription,
	create_prescription_scan,
	create_purchase_receipt,
	create_sales_invoice,
	create_sales_return,
	get_batch_detail,
	get_pharmacy_settings,
	get_portal_bootstrap,
	get_pos_catalog,
	get_prescription_cart,
	get_prescription_detail,
	list_batch_releases,
	list_drug_recalls,
	list_items,
	list_prescriptions,
	list_quarantine_non_batch_items,
	pos_checkout,
	reject_prescription,
	release_non_batch_item,
	save_pharmacy_settings,
	update_prescription_scan,
	verify_prescription,
	verify_prescription_scan,
)
from pharma_supply_chain.api.prescription_ai import (
	_legacy_scan_prescription as scan_prescription,
)
from pharma_supply_chain.api.prescription_ai import (
	create_sales_invoice_from_scan,
)
from pharma_supply_chain.portal_guard import extend_bootinfo_hide_erpnext_app
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file

COMPANY = "Test Portal API Co"
ABBR = "TPA"
Q_WH = f"Quarantine - {ABBR}"
S_WH = f"Sales - {ABBR}"
R_WH = f"Return - {ABBR}"
ITEM = "TPA-PARA-500"
SUPPLIER = "ZZ Portal API Supplier"
CUSTOMER = "ZZ Portal API Walk-in Customer"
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

	def _fake_bootinfo(self):
		return frappe._dict(
			app_data=[
				{
					"app_name": "frappe",
					"on_apps_screen": True,
					"app_route": "/desk/build",
					"desk_route": "",
					"dock": [{"title": "Build"}],
				},
				{
					"app_name": "erpnext",
					"on_apps_screen": True,
					"app_route": "/desk/home",
					"desk_route": "",
					"dock": [{"title": "Stock"}],
				},
				{
					"app_name": "pharma_supply_chain",
					"on_apps_screen": True,
					"app_route": "/pharma",
					"desk_route": "",
					"dock": [],
				},
			],
			apps_data={
				"apps": [
					{"name": "erpnext", "route": "/desk/home"},
					{"name": "pharma_supply_chain", "route": "/pharma"},
				],
				"is_desk_apps": 0,
			},
		)

	def test_bootinfo_hides_erpnext_app_for_portal_roles(self):
		for user in (PHARMACIST, STOREKEEPER, MANAGER):
			with self.subTest(user=user):
				frappe.set_user(user)
				bootinfo = self._fake_bootinfo()
				extend_bootinfo_hide_erpnext_app(bootinfo)
				by_name = {entry["app_name"]: entry for entry in bootinfo.app_data}
				self.assertFalse(by_name["erpnext"]["on_apps_screen"])
				self.assertFalse(by_name["frappe"]["on_apps_screen"])
				self.assertEqual(by_name["erpnext"]["dock"], [])
				self.assertEqual(by_name["erpnext"]["app_route"], "")
				self.assertTrue(by_name["pharma_supply_chain"]["on_apps_screen"])
				names = [app["name"] for app in bootinfo.apps_data["apps"]]
				self.assertNotIn("erpnext", names)
				self.assertIn("pharma_supply_chain", names)

	def test_bootinfo_keeps_erpnext_app_for_system_manager(self):
		frappe.set_user("Administrator")
		bootinfo = self._fake_bootinfo()
		extend_bootinfo_hide_erpnext_app(bootinfo)
		by_name = {entry["app_name"]: entry for entry in bootinfo.app_data}
		self.assertTrue(by_name["erpnext"]["on_apps_screen"])
		self.assertTrue(by_name["frappe"]["on_apps_screen"])
		self.assertEqual(by_name["erpnext"]["app_route"], "/desk/home")
		self.assertIn("erpnext", [app["name"] for app in bootinfo.apps_data["apps"]])

	def test_portal_bootstrap_rbac_flags(self):
		frappe.set_user(STOREKEEPER)
		boot_sk = get_portal_bootstrap()
		self.assertTrue(boot_sk["capabilities"]["can_buy_stock"])
		self.assertFalse(boot_sk["capabilities"]["can_manage_qc"])
		self.assertFalse(boot_sk["capabilities"]["can_sell"])
		self.assertFalse(boot_sk["capabilities"]["can_cancel_invoice"])
		self.assertFalse(boot_sk["capabilities"]["can_edit_settings"])

		frappe.set_user(PHARMACIST)
		boot_ph = get_portal_bootstrap()
		self.assertTrue(boot_ph["capabilities"]["can_sell"])
		self.assertTrue(boot_ph["capabilities"]["can_verify_rx"])
		self.assertFalse(boot_ph["capabilities"]["can_cancel_invoice"])
		self.assertFalse(boot_ph["capabilities"]["can_manage_qc"])

		frappe.set_user(MANAGER)
		boot_mgr = get_portal_bootstrap()
		self.assertTrue(boot_mgr["capabilities"]["can_manage_qc"])
		self.assertTrue(boot_mgr["capabilities"]["can_edit_settings"])
		self.assertTrue(boot_mgr["capabilities"]["can_cancel_invoice"])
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

	def test_pharmacy_settings_syncs_warehouse_restricted_flags(self):
		parent_wh = f"All Warehouses - {ABBR}"
		new_q = f"Alt Quarantine - {ABBR}"
		new_r = f"Alt Recall - {ABBR}"
		new_s = f"Alt Sales - {ABBR}"

		frappe.set_user("Administrator")
		for full_name, short_name, initial_flag in (
			(new_q, "Alt Quarantine", 0),
			(new_r, "Alt Recall", 0),
			(new_s, "Alt Sales", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": initial_flag,
					}
				).insert(ignore_permissions=True)
			else:
				frappe.db.set_value("Warehouse", full_name, "pharma_is_restricted_for_sale", initial_flag)

		frappe.db.set_value("Warehouse", Q_WH, "pharma_is_restricted_for_sale", 1)
		frappe.db.set_value("Warehouse", R_WH, "pharma_is_restricted_for_sale", 1)

		# Stock Manager saves new warehouse assignments via portal API
		frappe.set_user(MANAGER)
		save_pharmacy_settings(
			quarantine_warehouse=new_q,
			sales_warehouse=new_s,
			return_warehouse=new_r,
			expiry_alert_days=90,
		)

		self.assertEqual(frappe.db.get_value("Warehouse", new_q, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", new_r, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", new_s, "pharma_is_restricted_for_sale"), 0)
		# Replaced quarantine/recall warehouses keep restricted=1 for GSP safety
		self.assertEqual(frappe.db.get_value("Warehouse", Q_WH, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", R_WH, "pharma_is_restricted_for_sale"), 1)

		# Restore original test warehouses via Desk-style save (verifies PharmacySettings.on_update directly)
		settings_doc = frappe.get_single("Pharmacy Settings")
		settings_doc.quarantine_warehouse = Q_WH
		settings_doc.sales_warehouse = S_WH
		settings_doc.return_warehouse = R_WH
		settings_doc.save()

		self.assertEqual(frappe.db.get_value("Warehouse", Q_WH, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", R_WH, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", S_WH, "pharma_is_restricted_for_sale"), 0)
		self.assertEqual(frappe.db.get_value("Warehouse", new_q, "pharma_is_restricted_for_sale"), 1)
		self.assertEqual(frappe.db.get_value("Warehouse", new_r, "pharma_is_restricted_for_sale"), 1)

	def test_portal_read_api_rbac_guards(self):
		# Storekeeper must be denied QC release/recall lists, settings, and POS catalog
		frappe.set_user(STOREKEEPER)
		for fn in (list_batch_releases, list_drug_recalls, get_pharmacy_settings, get_pos_catalog):
			with self.assertRaises(frappe.PermissionError):
				fn()

		# Pharmacist must be denied QC release/recall lists and settings, but allowed POS catalog
		frappe.set_user(PHARMACIST)
		for fn in (list_batch_releases, list_drug_recalls, get_pharmacy_settings):
			with self.assertRaises(frappe.PermissionError):
				fn()
		pos_data = get_pos_catalog()
		self.assertIn("items", pos_data)

		# Manager is allowed all four read endpoints
		frappe.set_user(MANAGER)
		self.assertIn("items", list_batch_releases())
		self.assertIsInstance(list_batch_releases()["items"], list)
		self.assertIn("items", list_drug_recalls())
		self.assertIsInstance(list_drug_recalls()["items"], list)
		self.assertIn("settings", get_pharmacy_settings())
		self.assertIn("items", get_pos_catalog())

	def test_sales_manager_prescription_read_only_access(self):
		# Pharmacist creates and verifies a prescription
		frappe.set_user(PHARMACIST)
		rx_file = create_test_file(owner=PHARMACIST)
		created = create_prescription(
			{
				"patient_name": "TPA Manager Read Test",
				"attachment": rx_file.file_url,
				"consent_given": 1,
				"items": [{"item_code": ITEM, "prescribed_qty": 5, "uom": "Viên"}],
			}
		)
		rx_name = created["name"]
		verify_prescription(rx_name)

		# Manager (Sales Manager without Pharma Pharmacist) can read list, detail, and load POS cart
		frappe.set_user(MANAGER)
		rows = list_prescriptions()["items"]
		self.assertTrue(any(r["name"] == rx_name for r in rows))
		detail = get_prescription_detail(rx_name)
		self.assertEqual(detail["name"], rx_name)
		cart = get_prescription_cart(rx_name)
		self.assertEqual(cart["name"], rx_name)
		self.assertEqual(len(cart["items"]), 1)

		# Manager cannot create, verify, reject, or cancel prescriptions
		with self.assertRaises(frappe.PermissionError):
			create_prescription(
				{
					"patient_name": "Unauthorized Manager Rx",
					"items": [{"item_code": ITEM, "prescribed_qty": 2, "uom": "Viên"}],
				}
			)
		with self.assertRaises(frappe.PermissionError):
			verify_prescription(rx_name)
		with self.assertRaises(frappe.PermissionError):
			reject_prescription(rx_name, "Manager should not reject")
		with self.assertRaises(frappe.PermissionError):
			cancel_prescription(rx_name, "Manager should not cancel")

	def test_cancel_sales_invoice_rbac_and_reopens_prescription(self):
		batch_id = f"TPA-CAN-{frappe.generate_hash(length=5).upper()}"

		frappe.set_user(MANAGER)
		create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [
					{
						"item_code": ITEM,
						"qty": 20,
						"rate": 1000,
						"batch_no": batch_id,
						"expiry_date": add_days(today(), 180),
					}
				],
			}
		)
		create_batch_release(batch_no=batch_id, qty=20, inspection_notes="Release for cancel test")

		frappe.set_user(PHARMACIST)
		rx_file = create_test_file(owner=PHARMACIST)
		rx = create_prescription(
			{
				"patient_name": "TPA Cancel Invoice Rx",
				"attachment": rx_file.file_url,
				"consent_given": 1,
				"items": [{"item_code": ITEM, "prescribed_qty": 5, "uom": "Viên"}],
			}
		)
		rx_name = rx["name"]
		verify_prescription(rx_name)

		inv = create_sales_invoice(
			{
				"company": COMPANY,
				"customer": CUSTOMER,
				"warehouse": S_WH,
				"pharma_prescription": rx_name,
				"submit": 1,
				"items": [{"item_code": ITEM, "qty": 5, "rate": 2500, "batch_no": batch_id}],
			}
		)
		self.assertEqual(inv["docstatus"], 1)
		self.assertEqual(frappe.db.get_value("Prescription", rx_name, "status"), "Dispensed")
		self.assertEqual(frappe.db.get_value("Prescription", rx_name, "sales_invoice"), inv["name"])

		# Pharmacist cannot cancel submitted sales invoices
		with self.assertRaises(frappe.PermissionError):
			cancel_sales_invoice(inv["name"])

		# Manager cancels invoice -> invoice cancelled and linked prescription reopened to Verified
		frappe.set_user(MANAGER)
		res = cancel_sales_invoice(inv["name"])
		self.assertEqual(res["docstatus"], 2)
		self.assertEqual(res["reopened_prescription"], rx_name)
		self.assertEqual(frappe.db.get_value("Prescription", rx_name, "status"), "Verified")
		self.assertFalse(frappe.db.get_value("Prescription", rx_name, "sales_invoice"))

	def test_purchase_receipt_blank_batch_auto_generates_and_validates(self):
		other_item = "TPA-OTHER-ITEM"
		frappe.set_user("Administrator")
		if not frappe.db.exists("Item", other_item):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": other_item,
					"item_name": "TPA Other Batch Drug",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"create_new_batch": 1,
					"has_expiry_date": 1,
					"shelf_life_in_days": 365,
				}
			).insert(ignore_permissions=True)

		other_batch = f"TPA-OTH-{frappe.generate_hash(length=5).upper()}"
		frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": other_batch,
				"item": other_item,
				"expiry_date": add_days(today(), 180),
				"pharma_quality_status": "Quarantine",
			}
		).insert(ignore_permissions=True)

		recalled_batch = f"TPA-REC-{frappe.generate_hash(length=5).upper()}"
		frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": recalled_batch,
				"item": ITEM,
				"expiry_date": add_days(today(), 180),
				"pharma_quality_status": "Quarantine",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Batch", recalled_batch, "pharma_quality_status", "Recalled")

		expired_batch = f"TPA-EXP-{frappe.generate_hash(length=5).upper()}"
		frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": expired_batch,
				"item": ITEM,
				"expiry_date": add_days(today(), -5),
				"pharma_quality_status": "Quarantine",
			}
		).insert(ignore_permissions=True)

		# 1. Storekeeper leaves batch_no & expiry_date blank -> auto-generates readable Quarantine batch without PermissionError
		frappe.set_user(STOREKEEPER)
		pr_res = create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [{"item_code": ITEM, "qty": 25, "rate": 1000, "batch_no": ""}],
			}
		)
		self.assertEqual(pr_res["docstatus"], 1)
		self.assertEqual(len(pr_res["batches"]), 1)
		auto_batch = pr_res["batches"][0]
		self.assertTrue(auto_batch.startswith("LOT-TPA-PARA-500-"))
		self.assertEqual(frappe.db.get_value("Batch", auto_batch, "pharma_quality_status"), "Quarantine")
		self.assertEqual(frappe.db.get_value("Batch", auto_batch, "item"), ITEM)

		# 2. Existing batch belonging to another item -> rejected
		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"company": COMPANY,
					"supplier": SUPPLIER,
					"warehouse": Q_WH,
					"items": [{"item_code": ITEM, "qty": 5, "rate": 1000, "batch_no": other_batch}],
				}
			)

		# 3. Existing Recalled batch -> rejected
		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"company": COMPANY,
					"supplier": SUPPLIER,
					"warehouse": Q_WH,
					"items": [{"item_code": ITEM, "qty": 5, "rate": 1000, "batch_no": recalled_batch}],
				}
			)

		# 4. Existing expired batch -> rejected
		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"company": COMPANY,
					"supplier": SUPPLIER,
					"warehouse": Q_WH,
					"items": [{"item_code": ITEM, "qty": 5, "rate": 1000, "batch_no": expired_batch}],
				}
			)

		# 5. New batch with expiry_date <= today -> rejected
		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"company": COMPANY,
					"supplier": SUPPLIER,
					"warehouse": Q_WH,
					"items": [
						{
							"item_code": ITEM,
							"qty": 5,
							"rate": 1000,
							"batch_no": f"TPA-PAST-{frappe.generate_hash(length=4).upper()}",
							"expiry_date": today(),
						}
					],
				}
			)

	def test_ai_scan_quick_create_customer_and_create_invoice(self):
		batch_id = f"TPA-SCAN-{frappe.generate_hash(length=5).upper()}"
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
						"batch_no": batch_id,
						"expiry_date": add_days(today(), 180),
					}
				],
			}
		)
		create_batch_release(batch_no=batch_id, qty=30, inspection_notes="Release for AI scan picker test")

		frappe.set_user(PHARMACIST)
		patient = f"Bệnh nhân AI {frappe.generate_hash(length=4).upper()}"
		fdoc = create_test_file(owner=PHARMACIST)
		scan_doc = create_prescription_scan(
			patient_name=patient,
			customer="",
			prescription_image=fdoc.file_url,
			consent_given=1,
		)
		scan_prescription(scan_doc["name"])

		# Quick-create customer prefilled with patient_name, attach to scan, verify, and invoice
		phone = f"098{int(frappe.generate_hash(length=7), 16) % 10_000_000:07d}"
		cust = create_customer({"customer_name": patient, "mobile_no": phone})
		update_prescription_scan(
			name=scan_doc["name"],
			customer=cust["name"],
			items=[
				{
					"extracted_drug_name": "Paracetamol 500mg",
					"matched_item": ITEM,
					"qty": 4,
					"substitution_reason": "Dược sĩ chọn mặt hàng cấp phát tại Matching",
				}
			],
		)
		verify_prescription_scan(name=scan_doc["name"], verified=1)

		# R8 (#109): OCR-filled patient name must be pharmacist-confirmed
		# before invoicing (decision gate in finding_workflow).
		from pharma_supply_chain.scan_review import update_patient_name

		current = frappe.get_doc("Prescription Scan", scan_doc["name"])
		confirmed = update_patient_name(
			scan_doc["name"],
			str(current.modified),
			patient,
			"Xác nhận tên bệnh nhân từ đơn gốc",
		)
		self.assertFalse(confirmed.get("patient_name_needs_review"))

		inv_res = create_sales_invoice_from_scan(scan_doc["name"])
		self.assertTrue(inv_res.get("sales_invoice"))
		self.assertEqual(
			frappe.db.get_value("Sales Invoice", inv_res["sales_invoice"], "customer"),
			cust["name"],
		)

	def test_create_prescription_scan_allows_empty_patient_name(self):
		# #109: sessions are created without a typed patient name; OCR
		# fills it after the scan and the pharmacist confirms it then.
		frappe.set_user("Administrator")
		fdoc = create_test_file(owner="Administrator")
		created = create_prescription_scan(
			patient_name="  ", prescription_image=fdoc.file_url, consent_given=1
		)
		self.assertFalse(created.get("patient_name"))

	def test_release_non_batch_and_serial_items_from_quarantine(self):
		mask_code = "TPA-MASK-MED"
		serial_code = "TPA-OMRON-BP"
		frappe.set_user("Administrator")
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"

		if not frappe.db.exists("Item", mask_code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": mask_code,
					"item_name": "TPA Khẩu trang y tế",
					"item_group": ig,
					"stock_uom": "Hộp",
					"is_stock_item": 1,
					"has_batch_no": 0,
					"has_serial_no": 0,
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", serial_code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": serial_code,
					"item_name": "TPA Máy đo huyết áp Omron",
					"item_group": ig,
					"stock_uom": "Cái",
					"is_stock_item": 1,
					"has_batch_no": 0,
					"has_serial_no": 1,
				}
			).insert(ignore_permissions=True)

		sn1 = f"TPA-SN-{frappe.generate_hash(length=5).upper()}-1"
		sn2 = f"TPA-SN-{frappe.generate_hash(length=5).upper()}-2"

		# Storekeeper receives both items into Quarantine
		frappe.set_user(STOREKEEPER)
		pr_res = create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [
					{"item_code": mask_code, "qty": 20, "rate": 25000},
					{
						"item_code": serial_code,
						"qty": 2,
						"rate": 850000,
						"serial_no": f"{sn1}\n{sn2}",
					},
				],
			}
		)
		self.assertEqual(pr_res["docstatus"], 1)

		# Storekeeper & Pharmacist cannot inspect/release non-batch quarantine stock
		with self.assertRaises(frappe.PermissionError):
			list_quarantine_non_batch_items()
		with self.assertRaises(frappe.PermissionError):
			release_non_batch_item(mask_code, 10, "Storekeeper attempt")

		frappe.set_user(PHARMACIST)
		with self.assertRaises(frappe.PermissionError):
			list_quarantine_non_batch_items()
		with self.assertRaises(frappe.PermissionError):
			release_non_batch_item(mask_code, 10, "Pharmacist attempt")

		# Manager lists quarantine non-batch items and releases both supply and serial devices
		frappe.set_user(MANAGER)
		nb_data = list_quarantine_non_batch_items()
		by_code = {r["item_code"]: r for r in nb_data["items"]}
		self.assertIn(mask_code, by_code)
		self.assertIn(serial_code, by_code)
		self.assertGreaterEqual(by_code[mask_code]["quarantine_qty"], 20)
		self.assertIn(sn1, by_code[serial_code]["available_serials"])
		self.assertIn(sn2, by_code[serial_code]["available_serials"])

		# Batch-tracked item must be rejected by non-batch release endpoint
		with self.assertRaises(frappe.ValidationError):
			release_non_batch_item(ITEM, 1, "Should use Pharma Batch Release")

		# Serial item with mismatched serial count must be rejected
		with self.assertRaises(frappe.ValidationError):
			release_non_batch_item(serial_code, 2, "Missing 2nd serial", serial_nos=[sn1])

		res_mask = release_non_batch_item(mask_code, 20, "QC passed medical mask")
		self.assertTrue(res_mask["transfer"])
		res_dev = release_non_batch_item(serial_code, 2, "QC passed Omron calibration", serial_nos=[sn1, sn2])
		self.assertTrue(res_dev["transfer"])
		self.assertEqual(frappe.db.get_value("Serial No", sn1, "warehouse"), S_WH)
		self.assertEqual(frappe.db.get_value("Serial No", sn2, "warehouse"), S_WH)

		# Pharmacist can now sell both on POS from Sales warehouse
		frappe.set_user(PHARMACIST)
		receipt = pos_checkout(
			customer=CUSTOMER,
			warehouse=S_WH,
			items=[
				{"item_code": mask_code, "qty": 2, "rate": 35000},
				{"item_code": serial_code, "qty": 1, "rate": 1200000, "serial_no": sn1},
			],
		)
		self.assertTrue(receipt["name"])

	def test_multi_uom_purchase_pos_and_sales_invoice(self):
		uom_item = "TPA-UOM-PARA"
		frappe.set_user("Administrator")
		for uom_name in ("Viên", "Vỉ", "Hộp"):
			if not frappe.db.exists("UOM", uom_name):
				frappe.get_doc({"doctype": "UOM", "uom_name": uom_name}).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", uom_item):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": uom_item,
					"item_name": "TPA Multi-UOM Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"create_new_batch": 1,
					"has_expiry_date": 1,
					"shelf_life_in_days": 730,
					"uoms": [
						{"uom": "Viên", "conversion_factor": 1},
						{"uom": "Vỉ", "conversion_factor": 10},
						{"uom": "Hộp", "conversion_factor": 100},
					],
				}
			).insert(ignore_permissions=True)

		batch_id = f"TPA-UOM-{frappe.generate_hash(length=5).upper()}"

		# 1. Storekeeper receives 1 Hộp (= 100 Viên) into Quarantine
		frappe.set_user(STOREKEEPER)
		pr_res = create_purchase_receipt(
			{
				"company": COMPANY,
				"supplier": SUPPLIER,
				"warehouse": Q_WH,
				"items": [
					{
						"item_code": uom_item,
						"qty": 1,
						"uom": "Hộp",
						"rate": 80000,
						"batch_no": batch_id,
						"expiry_date": add_days(today(), 365),
					}
				],
			}
		)
		self.assertEqual(pr_res["docstatus"], 1)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=uom_item, warehouse=Q_WH), 100)

		# 2. Manager releases all 100 Viên to Sales WH
		frappe.set_user(MANAGER)
		create_batch_release(batch_no=batch_id, qty=100, inspection_notes="QC passed multi-UOM batch")
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=uom_item, warehouse=S_WH), 100)

		# 3. Pharmacist sees uoms in POS catalog and sells 2 Vỉ (= 20 Viên) on POS
		frappe.set_user(PHARMACIST)
		catalog = get_pos_catalog()
		cat_item = next((i for i in catalog["items"] if i["item_code"] == uom_item), None)
		self.assertIsNotNone(cat_item)
		uom_map = {u["uom"]: u["conversion_factor"] for u in cat_item["uoms"]}
		self.assertEqual(uom_map.get("Viên"), 1)
		self.assertEqual(uom_map.get("Vỉ"), 10)
		self.assertEqual(uom_map.get("Hộp"), 100)

		pos_res = pos_checkout(
			customer=CUSTOMER,
			warehouse=S_WH,
			items=[{"item_code": uom_item, "qty": 2, "uom": "Vỉ", "rate": 25000}],
		)
		self.assertEqual(pos_res["grand_total"], 50000)
		self.assertEqual(pos_res["deducted_items"][0]["uom"], "Vỉ")
		self.assertEqual(pos_res["deducted_items"][0]["stock_qty"], 20)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=uom_item, warehouse=S_WH), 80)

		# 4. Pharmacist sells 1 Vỉ (= 10 Viên) via Sales Invoice -> 70 Viên remaining
		sinv_res = create_sales_invoice(
			{
				"company": COMPANY,
				"customer": CUSTOMER,
				"warehouse": S_WH,
				"submit": 1,
				"items": [
					{
						"item_code": uom_item,
						"qty": 1,
						"uom": "Vỉ",
						"rate": 25000,
						"batch_no": batch_id,
					}
				],
			}
		)
		self.assertEqual(sinv_res["docstatus"], 1)
		self.assertEqual(sinv_res["grand_total"], 25000)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=uom_item, warehouse=S_WH), 70)

	def test_list_items_search_fields_and_pagination(self):
		# #91: catalog picker search by code/name/ingredient/registration + paging.
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		codes = []
		for i in range(3):
			code = f"TPA-SRCH91-{i}"
			codes.append(code)
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": f"TPA Search91 Drug {i}",
						"item_group": ig,
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"pharma_active_ingredient": "ZZQASRCHING91",
						"pharma_registration_number": f"ZZQA-REG91-{i}",
					}
				).insert(ignore_permissions=True)
		by_ingredient = list_items(search="ZZQASRCHING91", limit=100)
		self.assertEqual({it["item_code"] for it in by_ingredient["items"]}, set(codes))
		by_registration = list_items(search="ZZQA-REG91-1", limit=100)
		self.assertEqual([it["item_code"] for it in by_registration["items"]], [codes[1]])
		by_name = list_items(search="Search91 Drug 2", limit=100)
		self.assertEqual([it["item_code"] for it in by_name["items"]], [codes[2]])
		by_code = list_items(search=codes[0], limit=100)
		self.assertEqual([it["item_code"] for it in by_code["items"]], [codes[0]])
		page1 = list_items(search="ZZQASRCHING91", limit=2, start=0)
		self.assertEqual(len(page1["items"]), 2)
		self.assertTrue(page1["has_next"])
		self.assertEqual(page1["total"], 3)
		page2 = list_items(search="ZZQASRCHING91", limit=2, start=2)
		self.assertEqual(len(page2["items"]), 1)
		self.assertFalse(page2["has_next"])
		# LIKE wildcards in the query are literal substrings, not patterns.
		wildcard = list_items(search="ZZQA%", limit=100)
		self.assertEqual(wildcard["items"], [])
