"""Regression tests for Supplier management & Purchase Receipt supplier picker (Issues #96 & #97)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.api.portal import create_purchase_receipt, get_portal_bootstrap
from pharma_supply_chain.api.suppliers import (
	create_supplier,
	get_supplier,
	search_suppliers,
	set_supplier_disabled,
	update_supplier,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

SUP_COMPANY = "Test Supplier Flow Co"
SUP_ABBR = "TSF"
SUP_Q_WH = f"Quarantine - {SUP_ABBR}"
SUP_S_WH = f"Sales - {SUP_ABBR}"
SUP_R_WH = f"Return - {SUP_ABBR}"
SUP_ITEM = "TSF-PARA-500"

SUP_MANAGER = "tsf_manager@example.com"
SUP_STOREKEEPER = "tsf_storekeeper@example.com"
SUP_PHARMACIST = "tsf_pharmacist@example.com"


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


class TestSupplierManagementAndPicker(IntegrationTestCase):
	"""Issues #96 & #97: Supplier RBAC, search/pagination, quick-create, safe disable & PR guard."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", SUP_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": SUP_COMPANY,
					"abbr": SUP_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		parent_wh = f"All Warehouses - {SUP_ABBR}"
		for full_name, short_name, restricted in (
			(SUP_Q_WH, "Quarantine", 1),
			(SUP_S_WH, "Sales", 0),
			(SUP_R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": SUP_COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", SUP_ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": SUP_ITEM,
					"item_name": "TSF Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 0,
					"has_serial_no": 0,
				}
			).insert(ignore_permissions=True)

		_ensure_user(
			SUP_MANAGER,
			"TSF Manager",
			["Stock Manager", "Purchase Manager", "Sales Manager", "Accounts Manager"],
		)
		_ensure_user(SUP_STOREKEEPER, "TSF Storekeeper", ["Stock User", "Purchase User"])
		_ensure_user(SUP_PHARMACIST, "TSF Pharmacist", ["Pharma Pharmacist", "Sales User"])

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = SUP_Q_WH
		settings.sales_warehouse = SUP_S_WH
		settings.return_warehouse = SUP_R_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_bootstrap_supplier_capabilities_by_role(self):
		frappe.set_user(SUP_MANAGER)
		mgr_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(mgr_caps["can_manage_suppliers"])
		self.assertTrue(mgr_caps["can_create_supplier"])

		frappe.set_user(SUP_STOREKEEPER)
		sk_caps = get_portal_bootstrap()["capabilities"]
		self.assertFalse(sk_caps["can_manage_suppliers"])
		self.assertTrue(sk_caps["can_create_supplier"])

		frappe.set_user(SUP_PHARMACIST)
		ph_caps = get_portal_bootstrap()["capabilities"]
		self.assertFalse(ph_caps["can_manage_suppliers"])
		self.assertFalse(ph_caps["can_create_supplier"])

	def test_create_supplier_validation_duplicates_and_rbac(self):
		# Pharmacist without Supplier.create cannot create or search suppliers
		frappe.set_user(SUP_PHARMACIST)
		with self.assertRaises(frappe.PermissionError):
			create_supplier({"supplier_name": "TSF Unauthorized Supplier"})
		with self.assertRaises(frappe.PermissionError):
			search_suppliers(query="")

		# Storekeeper (Purchase User with Supplier.create) can quick-create
		frappe.set_user(SUP_STOREKEEPER)
		with self.assertRaises(frappe.ValidationError):
			create_supplier({"supplier_name": "   "})

		created = create_supplier(
			{
				"supplier_name": "TSF Quick Pharma Co",
				"tax_id": "0309988776",
				"mobile_no": "02838998877",
				"email_id": "quick@tsfpharma.vn",
			}
		)
		self.assertEqual(created["supplier_name"], "TSF Quick Pharma Co")
		self.assertEqual(created["disabled"], 0)
		self.assertNotIn("bank_account", created)
		self.assertNotIn("iban", created)

		# Duplicate tax_id, phone, and name must be rejected
		with self.assertRaises(frappe.ValidationError):
			create_supplier({"supplier_name": "TSF Other Tax", "tax_id": "0309988776"})
		with self.assertRaises(frappe.ValidationError):
			create_supplier({"supplier_name": "TSF Other Phone", "mobile_no": "02838998877"})
		with self.assertRaises(frappe.ValidationError):
			create_supplier({"supplier_name": "tsf   quick pharma co"})

	def test_search_suppliers_pagination_beyond_100_and_status_filter(self):
		sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
		for idx in range(1, 106):
			sup_name = f"TSF Bulk Supplier {idx:03d}"
			if not frappe.db.exists("Supplier", sup_name):
				frappe.get_doc(
					{
						"doctype": "Supplier",
						"supplier_name": sup_name,
						"supplier_group": sg,
						"supplier_type": "Company",
					}
				).insert(ignore_permissions=True)

		frappe.set_user(SUP_STOREKEEPER)
		page1 = search_suppliers(query="TSF Bulk Supplier", limit=20, offset=0)
		self.assertEqual(len(page1["items"]), 20)
		self.assertGreaterEqual(page1["total"], 105)
		self.assertTrue(page1["has_more"])

		# Can find supplier #105 (beyond the first 100 results)
		found_105 = search_suppliers(query="TSF Bulk Supplier 105", limit=20, offset=0)
		self.assertEqual(found_105["total"], 1)
		self.assertEqual(found_105["items"][0]["supplier_name"], "TSF Bulk Supplier 105")
		self.assertNotIn("payment_terms", found_105["items"][0])

	def test_update_and_disable_supplier_rbac_and_pr_history(self):
		frappe.set_user(SUP_MANAGER)
		sup = create_supplier(
			{
				"supplier_name": "TSF Managed Vendor",
				"tax_id": "0105556667",
				"mobile_no": "0901555666",
			}
		)

		# Storekeeper & Pharmacist cannot update or disable
		for unauthorized_user in (SUP_STOREKEEPER, SUP_PHARMACIST):
			frappe.set_user(unauthorized_user)
			with self.assertRaises(frappe.PermissionError):
				update_supplier(sup["name"], {"supplier_name": "TSF Hacked Name"})
			with self.assertRaises(frappe.PermissionError):
				set_supplier_disabled(sup["name"], 1)

		# Manager updates supplier cleanly
		frappe.set_user(SUP_MANAGER)
		updated = update_supplier(
			sup["name"],
			{"supplier_name": "TSF Managed Vendor Updated", "email_id": "vendor@tsf.vn"},
		)
		self.assertEqual(updated["supplier_name"], "TSF Managed Vendor Updated")
		self.assertEqual(updated["email_id"], "vendor@tsf.vn")

		# Submit a Purchase Receipt referencing this supplier
		pr_res = create_purchase_receipt(
			{
				"supplier": sup["name"],
				"warehouse": SUP_Q_WH,
				"posting_date": today(),
				"items": [
					{
						"item_code": SUP_ITEM,
						"qty": 10,
						"uom": "Viên",
						"rate": 1000,
						"expiry_date": add_days(today(), 365),
					}
				],
			}
		)
		self.assertTrue(pr_res["name"])

		# Disabling supplier with submitted PR succeeds and preserves history
		disabled_sup = set_supplier_disabled(sup["name"], 1)
		self.assertEqual(disabled_sup["disabled"], 1)
		detail = get_supplier(sup["name"])
		self.assertEqual(detail["disabled"], 1)
		self.assertGreaterEqual(detail["purchase_receipt_count"], 1)
		self.assertTrue(frappe.db.exists("Purchase Receipt", pr_res["name"]))

		# Disabled supplier appears in disabled filter & include_disabled=1, excluded from active
		active_search = search_suppliers(query="TSF Managed Vendor Updated", status="active")
		self.assertEqual(active_search["total"], 0)
		disabled_search = search_suppliers(query="TSF Managed Vendor Updated", status="disabled")
		self.assertEqual(disabled_search["total"], 1)
		picker_search = search_suppliers(query="TSF Managed Vendor Updated", include_disabled=1)
		self.assertEqual(picker_search["total"], 1)
		self.assertEqual(picker_search["items"][0]["disabled"], 1)

		# Creating a new Purchase Receipt with a disabled supplier must be blocked
		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"supplier": sup["name"],
					"warehouse": SUP_Q_WH,
					"posting_date": today(),
					"items": [{"item_code": SUP_ITEM, "qty": 5, "uom": "Viên", "rate": 1000}],
				}
			)

		# Re-enabling works
		reenabled = set_supplier_disabled(sup["name"], 0)
		self.assertEqual(reenabled["disabled"], 0)

	def test_disable_supplier_blocked_by_draft_purchase_receipt(self):
		frappe.set_user(SUP_MANAGER)
		sup = create_supplier({"supplier_name": "TSF Draft Blocker Vendor"})

		# Insert a Draft Purchase Receipt (docstatus = 0)
		draft_pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": SUP_COMPANY,
				"supplier": sup["name"],
				"currency": "VND",
				"conversion_rate": 1,
				"posting_date": today(),
				"set_warehouse": SUP_Q_WH,
				"items": [
					{
						"item_code": SUP_ITEM,
						"qty": 5,
						"uom": "Viên",
						"rate": 1000,
						"warehouse": SUP_Q_WH,
					}
				],
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError) as ctx:
			set_supplier_disabled(sup["name"], 1)
		self.assertIn(draft_pr.name, str(ctx.exception))

		# After deleting the draft PR, disabling succeeds
		frappe.delete_doc("Purchase Receipt", draft_pr.name, ignore_permissions=True)
		res = set_supplier_disabled(sup["name"], 1)
		self.assertEqual(res["disabled"], 1)
