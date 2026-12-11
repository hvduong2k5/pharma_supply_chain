"""Regression tests for role-based Customer management (Issue #98)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from pharma_supply_chain.api.customers import (
	create_customer,
	get_customer,
	search_customers,
	set_customer_disabled,
	update_customer,
)
from pharma_supply_chain.api.portal import _compute_capabilities, get_portal_bootstrap
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

CUST98_COMPANY = "Test Customer Mgmt Co"
CUST98_ABBR = "TCM"
CUST98_ITEM = "TCM-VITC-500"

CUST98_MANAGER = "tcm_manager@example.com"
CUST98_STAFF = "tcm_staff@example.com"
CUST98_SALES_ONLY = "tcm_sales_user@example.com"
CUST98_STOREKEEPER = "tcm_storekeeper@example.com"
CUST98_NO_ROLE = "tcm_norole@example.com"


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


class TestCustomerManagementByRole(IntegrationTestCase):
	"""Issue #98: Role-based Customer management screen, capabilities, RBAC, and invoice history."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", CUST98_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": CUST98_COMPANY,
					"abbr": CUST98_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", CUST98_ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": CUST98_ITEM,
					"item_name": "TCM Vitamin C 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 0,
				}
			).insert(ignore_permissions=True)

		_ensure_user(
			CUST98_MANAGER,
			"TCM Manager",
			["Sales Manager", "Accounts Manager", "Stock Manager"],
		)
		_ensure_user(CUST98_STAFF, "TCM Pharmacist", ["Pharma Pharmacist", "Sales User"])
		_ensure_user(CUST98_SALES_ONLY, "TCM Sales User", ["Sales User"])
		_ensure_user(CUST98_STOREKEEPER, "TCM Storekeeper", ["Stock User", "Purchase User"])
		_ensure_user(CUST98_NO_ROLE, "TCM Website Only", ["Website Manager"])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_bootstrap_customer_capabilities_by_role(self):
		frappe.set_user(CUST98_MANAGER)
		mgr_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(mgr_caps["can_manage_customers"])
		self.assertTrue(mgr_caps["can_disable_customers"])

		frappe.set_user(CUST98_STAFF)
		staff_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(staff_caps["can_manage_customers"])
		self.assertFalse(staff_caps["can_disable_customers"])

		frappe.set_user(CUST98_SALES_ONLY)
		sales_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(sales_caps["can_manage_customers"])
		self.assertFalse(sales_caps["can_disable_customers"])

		frappe.set_user(CUST98_STOREKEEPER)
		store_caps = get_portal_bootstrap()["capabilities"]
		self.assertFalse(store_caps["can_manage_customers"])
		self.assertFalse(store_caps["can_disable_customers"])

		frappe.set_user(CUST98_NO_ROLE)
		no_caps = _compute_capabilities(frappe.get_roles(CUST98_NO_ROLE))
		self.assertFalse(no_caps["can_manage_customers"])
		self.assertFalse(no_caps["can_disable_customers"])

	def test_staff_can_create_view_edit_but_cannot_disable(self):
		tag = frappe.generate_hash(length=5).upper()
		phone = f"097{abs(hash(tag)) % 10000000:07d}"
		tax_id = f"031{tag}"

		frappe.set_user(CUST98_STAFF)
		created = create_customer(
			{
				"customer_name": f"Nguyễn Thị Nhân Viên {tag}",
				"mobile_no": phone,
				"tax_id": tax_id,
				"email_id": f"staff.{tag.lower()}@example.com",
			}
		)
		self.assertEqual(created["disabled"], 0)

		by_tax = search_customers(query=tax_id)
		self.assertTrue(any(r["name"] == created["name"] for r in by_tax["items"]))
		self.assertIn("customer_groups", by_tax)
		self.assertIn("territories", by_tax)

		detail = get_customer(created["name"])
		self.assertEqual(detail["customer"]["name"], created["name"])
		self.assertEqual(detail["summary"]["total_invoices"], 0)

		updated = update_customer(
			created["name"],
			{
				"customer_name": f"Nguyễn Thị Đã Sửa {tag}",
				"email_id": f"edited.{tag.lower()}@example.com",
			},
		)
		self.assertEqual(updated["customer_name"], f"Nguyễn Thị Đã Sửa {tag}")
		self.assertEqual(updated["email_id"], f"edited.{tag.lower()}@example.com")

		# Staff cannot disable via set_customer_disabled or update_customer
		with self.assertRaises(frappe.PermissionError):
			set_customer_disabled(created["name"], disabled=1)
		with self.assertRaises(frappe.PermissionError):
			update_customer(created["name"], {"disabled": 1})

		self.assertEqual(frappe.db.get_value("Customer", created["name"], "disabled"), 0)

	def test_unauthorized_users_blocked_by_api_and_doctype_permissions(self):
		tag = frappe.generate_hash(length=5).upper()
		frappe.set_user(CUST98_STAFF)
		cust = create_customer({"customer_name": f"Khách Bảo Vệ {tag}"})

		# Storekeeper has no create/update/disable rights on Customer
		frappe.set_user(CUST98_STOREKEEPER)
		with self.assertRaises(frappe.PermissionError):
			create_customer({"customer_name": f"Thủ Kho Tạo {tag}"})
		with self.assertRaises(frappe.PermissionError):
			update_customer(cust["name"], {"customer_name": "Bị Chặn"})
		with self.assertRaises(frappe.PermissionError):
			set_customer_disabled(cust["name"], disabled=1)

		# User without Customer roles is blocked even from reading/searching
		frappe.set_user(CUST98_NO_ROLE)
		with self.assertRaises(frappe.PermissionError):
			search_customers(query=tag)
		with self.assertRaises(frappe.PermissionError):
			get_customer(cust["name"])
		with self.assertRaises(frappe.PermissionError):
			set_customer_disabled(cust["name"], disabled=1)

	def test_manager_disable_and_reenable_preserves_invoice_history_and_picker(self):
		tag = frappe.generate_hash(length=5).upper()
		frappe.set_user(CUST98_STAFF)
		cust = create_customer(
			{
				"customer_name": f"Khách Có Hóa Đơn {tag}",
				"mobile_no": f"096{abs(hash(tag)) % 10000000:07d}",
			}
		)

		# Create and submit a real Sales Invoice linked to this Customer
		frappe.set_user("Administrator")
		inv = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": CUST98_COMPANY,
				"customer": cust["name"],
				"posting_date": today(),
				"currency": "VND",
				"update_stock": 0,
				"items": [
					{
						"item_code": CUST98_ITEM,
						"qty": 2,
						"rate": 50000,
					}
				],
			}
		)
		inv.insert(ignore_permissions=True)
		inv.submit()

		# Manager disables customer instead of hard deleting
		frappe.set_user(CUST98_MANAGER)
		disabled_res = set_customer_disabled(cust["name"], disabled=1)
		self.assertEqual(disabled_res["disabled"], 1)

		# Record and Sales Invoice history + audit trail are preserved
		self.assertTrue(frappe.db.exists("Customer", cust["name"]))
		detail = get_customer(cust["name"])
		self.assertEqual(detail["customer"]["disabled"], 1)
		self.assertGreaterEqual(detail["summary"]["total_invoices"], 1)
		self.assertGreaterEqual(detail["summary"]["total_spent"], 100000)
		self.assertTrue(any(row["name"] == inv.name for row in detail["invoices"]))
		self.assertTrue(frappe.db.exists("Version", {"ref_doctype": "Customer", "docname": cust["name"]}))

		# Default POS/Sales picker (include_disabled=0) hides disabled customer
		picker_res = search_customers(query=tag)
		self.assertFalse(any(r["name"] == cust["name"] for r in picker_res["items"]))

		# Status filter tabs work accurately
		only_active = search_customers(query=tag, status="active")
		self.assertFalse(any(r["name"] == cust["name"] for r in only_active["items"]))

		only_disabled = search_customers(query=tag, status="disabled")
		self.assertTrue(any(r["name"] == cust["name"] for r in only_disabled["items"]))

		all_status = search_customers(query=tag, status="all")
		self.assertTrue(any(r["name"] == cust["name"] for r in all_status["items"]))

		# Manager re-enables customer -> visible again in POS/Sales picker
		reenabled_res = set_customer_disabled(cust["name"], disabled=0)
		self.assertEqual(reenabled_res["disabled"], 0)
		picker_after = search_customers(query=tag)
		self.assertTrue(any(r["name"] == cust["name"] for r in picker_after["items"]))
