"""Issue #112 regression tests: prescription visibility for managers/admin,
catalog item deletion guards, and Stock User supplier quick-create."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from pharma_supply_chain.api.portal import (
	_compute_capabilities,
	create_prescription,
	create_prescription_scan,
	delete_catalog_item,
	get_prescription_detail,
	get_prescription_scan,
	list_prescriptions,
)
from pharma_supply_chain.api.suppliers import create_supplier
from pharma_supply_chain.scan_review import start_ocr
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file
from pharma_supply_chain.tests.test_prescription_ai import (
	COMPANY,
	Q_WH,
	R_WH,
	S_WH,
	_ensure_item_forced,
	_ensure_warehouse_forced,
	_force_pharmacy_settings,
)

SYSMGR_USER = "zz112_sysmgr@example.com"
SALESMGR_USER = "zz112_salesmgr@example.com"
STOCK_USER = "zz112_stock@example.com"
SALES_USER = "zz112_sales@example.com"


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


def _bin_qty(code):
	return flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": S_WH}, "actual_qty"))


class TestIssue112(IntegrationTestCase):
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
					"abbr": "PAI",
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)
		for full_name, wh_name, restricted in (
			(Q_WH, "Quarantine", 1),
			(S_WH, "Sales", 0),
			(R_WH, "Return", 1),
		):
			_ensure_warehouse_forced(full_name, wh_name, restricted)
		_ensure_item_forced("ZZ112-AVAIL", item_name="ZZ112 Avail Drug 10mg", ingredient="zz112-avail")
		_ensure_item_forced("ZZ112-STOCKED", item_name="ZZ112 Stocked Drug 10mg", ingredient="zz112-stocked")
		_ensure_item_forced("ZZ112-DELME", item_name="ZZ112 Delete Me 10mg", ingredient="zz112-delme")
		_ensure_item_forced("ZZ112-DELME2", item_name="ZZ112 Delete Me2 10mg", ingredient="zz112-delme2")
		if _bin_qty("ZZ112-STOCKED") < 5:
			se = frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": "Material Receipt",
					"company": COMPANY,
					"items": [
						{
							"item_code": "ZZ112-STOCKED",
							"t_warehouse": S_WH,
							"qty": 5 - _bin_qty("ZZ112-STOCKED"),
							"uom": "Viên",
							"basic_rate": 1000,
						}
					],
				}
			)
			se.insert(ignore_permissions=True)
			se.submit()
		_ensure_user(SYSMGR_USER, "ZZ112 SysManager", ["System Manager"])
		_ensure_user(SALESMGR_USER, "ZZ112 SalesManager", ["Sales Manager"])
		_ensure_user(STOCK_USER, "ZZ112 StockUser", ["Stock User"])
		_ensure_user(SALES_USER, "ZZ112 SalesUser", ["Sales User"])

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()

	def tearDown(self):
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		super().tearDown()

	def _make_prescription(self):
		fdoc = create_test_file(owner="Administrator")
		return create_prescription(
			{
				"patient_name": "ZZ112 Patient",
				"attachment": fdoc.file_url,
				"consent_given": 1,
				"items": [{"item_code": "ZZ112-AVAIL", "prescribed_qty": 2, "uom": "Viên"}],
			}
		)

	def test_system_manager_only_user_can_view_prescriptions(self):
		rx_name = self._make_prescription()["name"]
		frappe.set_user(SYSMGR_USER)
		rows = list_prescriptions(limit=50)["items"]
		self.assertTrue(any(r["name"] == rx_name for r in rows))
		self.assertEqual(get_prescription_detail(rx_name)["name"], rx_name)
		caps = _compute_capabilities(frappe.get_roles(SYSMGR_USER))
		self.assertTrue(caps["can_sell"])
		self.assertTrue(caps["can_verify_rx"])

	def test_sales_manager_can_view_prescriptions(self):
		rx_name = self._make_prescription()["name"]
		frappe.set_user(SALESMGR_USER)
		rows = list_prescriptions(limit=50)["items"]
		self.assertTrue(any(r["name"] == rx_name for r in rows))
		self.assertEqual(get_prescription_detail(rx_name)["name"], rx_name)

	def test_delete_catalog_item_guards_stock_and_permissions(self):
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError) as ctx:
			delete_catalog_item("ZZ112-STOCKED")
		self.assertIn("còn tồn kho", str(ctx.exception))
		self.assertTrue(frappe.db.exists("Item", "ZZ112-STOCKED"))

		result = delete_catalog_item("ZZ112-DELME")
		self.assertTrue(result["deleted"])
		self.assertFalse(frappe.db.exists("Item", "ZZ112-DELME"))

		frappe.set_user(SALES_USER)
		with self.assertRaises(frappe.PermissionError):
			delete_catalog_item("ZZ112-DELME2")
		self.assertTrue(frappe.db.exists("Item", "ZZ112-DELME2"))

	def test_manager_only_user_cannot_create_or_start_ai_scan(self):
		fdoc = create_test_file(owner="Administrator")
		scan = create_prescription_scan(
			patient_name="ZZ112 Mgr View",
			prescription_image=fdoc.file_url,
			consent_given=1,
		)
		frappe.set_user(SALESMGR_USER)
		# View-only: detail read works; create/start OCR are blocked.
		self.assertEqual(get_prescription_scan(scan["name"])["name"], scan["name"])
		self.assertFalse(frappe.has_permission("Prescription Scan", "create", user=SALESMGR_USER))
		caps = _compute_capabilities(frappe.get_roles(SALESMGR_USER))
		self.assertFalse(caps["can_create_ai_scan"])
		with self.assertRaises(frappe.PermissionError):
			create_prescription_scan(
				patient_name="ZZ112 Mgr Create",
				prescription_image=fdoc.file_url,
				consent_given=1,
			)
		with self.assertRaises(frappe.PermissionError):
			start_ocr(scan["name"], str(scan["modified"]))
		# Intake staff (Sales User) keep the create capability.
		self.assertTrue(_compute_capabilities(frappe.get_roles(SALES_USER))["can_create_ai_scan"])

	def test_stock_user_can_create_supplier_and_sees_capability(self):
		frappe.set_user(STOCK_USER)
		caps = _compute_capabilities(frappe.get_roles(STOCK_USER))
		self.assertTrue(caps["can_create_supplier"])
		supplier_name = f"ZZ112 Quick Supplier {frappe.generate_hash(length=6).upper()}"
		created = create_supplier({"supplier_name": supplier_name})
		self.assertEqual(created["supplier_name"], supplier_name)
		self.assertTrue(frappe.db.exists("Supplier", created["name"]))
