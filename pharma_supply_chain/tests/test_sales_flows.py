import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from pharma_supply_chain.api.portal import create_sales_invoice, pos_checkout
from pharma_supply_chain.api.selling_guard import assert_prescription_allowed
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

COMPANY = "Test Sales Guard Co"
ABBR = "TSG"
SALES_WH = f"Sales - {ABBR}"
QUARANTINE_WH = f"Quarantine - {ABBR}"
RETURN_WH = f"Return - {ABBR}"
CUSTOMER = "TSG Walk-in Customer"
OTC_ITEM = "TSG-PARA-500"
ETC_ITEM = "TSG-AMOX-500"


def _make_prescription(status):
	doc = frappe.get_doc(
		{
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
	)
	doc.insert(ignore_permissions=True)
	return doc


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
