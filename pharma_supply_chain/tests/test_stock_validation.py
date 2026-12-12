import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file

COMPANY = "Test Pharma Validation Co"
ABBR = "TPV"
Q_WH = f"Quarantine - {ABBR}"
S_WH = f"Sales - {ABBR}"
R_WH = f"Return - {ABBR}"
ITEM = "TPV-PARA-500"
SUPPLIER = "TPV Pharma Supplier"
CUSTOMER = "TPV Walk-in Customer"


class TestStockValidation(IntegrationTestCase):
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
					"item_name": "TPV Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"has_expiry_date": 1,
					"pharma_active_ingredient": "Paracetamol",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("POS Profile", "TPV POS Profile"):
			cash_acc = frappe.db.get_value(
				"Account", {"company": COMPANY, "account_type": "Cash", "is_group": 0}, "name"
			)
			exp_acc = frappe.db.get_value(
				"Account", {"company": COMPANY, "root_type": "Expense", "is_group": 0}, "name"
			)
			cc = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 0}, "name")
			if cash_acc and frappe.db.exists("Mode of Payment", "Cash"):
				mop = frappe.get_doc("Mode of Payment", "Cash")
				if not any(a.company == COMPANY for a in mop.accounts):
					mop.append("accounts", {"company": COMPANY, "default_account": cash_acc})
					mop.save(ignore_permissions=True)
			frappe.get_doc(
				{
					"doctype": "POS Profile",
					"name": "TPV POS Profile",
					"__newname": "TPV POS Profile",
					"company": COMPANY,
					"warehouse": S_WH,
					"currency": "VND",
					"selling_price_list": "Standard Selling",
					"update_stock": 1,
					"write_off_account": exp_acc,
					"write_off_cost_center": cc,
					"write_off_limit": 1000,
					"payments": [{"mode_of_payment": "Cash", "default": 1}],
					"applicable_for_users": [{"user": "Administrator", "default": 1}],
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists(
			"POS Opening Entry", {"pos_profile": "TPV POS Profile", "status": "Open", "docstatus": 1}
		):
			poe = frappe.get_doc(
				{
					"doctype": "POS Opening Entry",
					"period_start_date": frappe.utils.now_datetime(),
					"company": COMPANY,
					"user": "Administrator",
					"pos_profile": "TPV POS Profile",
					"balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}],
				}
			)
			poe.insert(ignore_permissions=True)
			poe.submit()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = Q_WH
		settings.sales_warehouse = S_WH
		settings.return_warehouse = R_WH
		settings.expiry_alert_days = 90
		settings.save(ignore_permissions=True)
		frappe.db.set_single_value("Stock Settings", "pick_serial_and_batch_based_on", "Expiry")
		frappe.db.set_single_value("Stock Settings", "auto_create_serial_and_batch_bundle_for_outward", 1)
		frappe.db.set_single_value("Stock Settings", "use_serial_batch_fields", 1)

	def _create_batch(self, batch_id, offset_days=90):
		if not frappe.db.exists("Batch", batch_id):
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": batch_id,
					"item": ITEM,
					"expiry_date": add_days(today(), offset_days),
					"pharma_quality_status": "Quarantine",
				}
			).insert(ignore_permissions=True)
		return batch_id

	def _receive_stock(self, warehouse, batch_id, qty=10):
		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"currency": "VND",
				"posting_date": today(),
				"items": [
					{
						"item_code": ITEM,
						"qty": qty,
						"rate": 1000,
						"warehouse": warehouse,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		pr.insert(ignore_permissions=True)
		pr.submit()
		return pr

	def _release_batch(self, batch_id, qty=10):
		rel = frappe.get_doc(
			{
				"doctype": "Pharma Batch Release",
				"batch_no": batch_id,
				"qty": qty,
				"inspection_notes": "Unit test QC pass",
			}
		)
		rel.insert(ignore_permissions=True)
		rel.submit()
		return rel

	def _make_sales_invoice(self, warehouse, batch_id=None, qty=1, prescription=None):
		row = {
			"item_code": ITEM,
			"qty": qty,
			"rate": 1500,
			"warehouse": warehouse,
		}
		if batch_id:
			row["batch_no"] = batch_id
			row["use_serial_batch_fields"] = 1
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"currency": "VND",
				"conversion_rate": 1,
				"selling_price_list": "Standard Selling",
				"price_list_currency": "VND",
				"plc_conversion_rate": 1,
				"posting_date": today(),
				"due_date": today(),
				"update_stock": 1,
				"pharma_prescription": prescription,
				"items": [row],
			}
		)
		return si

	def test_block_sale_from_quarantine_warehouse(self):
		batch_id = self._create_batch("TPV-LOT-QUAR", 60)
		self._receive_stock(Q_WH, batch_id, 10)

		si = self._make_sales_invoice(Q_WH, batch_id, 1)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)(quarantine|restricted)", si.insert)

		if frappe.db.exists("DocType", "POS Settings"):
			pos_meta = frappe.get_meta("POS Settings")
			if pos_meta.has_field("invoice_type"):
				frappe.db.set_single_value("POS Settings", "invoice_type", "POS Invoice")

		pos_inv = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"pos_profile": "TPV POS Profile",
				"currency": "VND",
				"conversion_rate": 1,
				"selling_price_list": "Standard Selling",
				"price_list_currency": "VND",
				"plc_conversion_rate": 1,
				"posting_date": today(),
				"due_date": today(),
				"update_stock": 1,
				"payments": [{"mode_of_payment": "Cash", "amount": 1500}],
				"items": [
					{
						"item_code": ITEM,
						"qty": 1,
						"rate": 1500,
						"warehouse": Q_WH,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)(quarantine|restricted)", pos_inv.insert)

	def _seed_stock_entry_receipt(self, warehouse, batch_id, qty=10):
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": ITEM,
						"qty": qty,
						"basic_rate": 1000,
						"t_warehouse": warehouse,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()
		return se

	def test_block_purchase_receipt_directly_into_sales_warehouse(self):
		batch_id = self._create_batch("TPV-LOT-DIRECT-SALES", 90)
		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"currency": "VND",
				"posting_date": today(),
				"items": [
					{
						"item_code": ITEM,
						"qty": 5,
						"rate": 1000,
						"warehouse": S_WH,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)kho cách ly|quarantine", pr.insert)

		from pharma_supply_chain.api.portal import create_purchase_receipt

		with self.assertRaises(frappe.ValidationError):
			create_purchase_receipt(
				{
					"company": COMPANY,
					"supplier": SUPPLIER,
					"warehouse": S_WH,
					"items": [{"item_code": ITEM, "qty": 5, "batch_no": batch_id}],
				}
			)

	def test_block_sale_unreleased_hold_recalled_batch(self):
		batch_id = self._create_batch("TPV-LOT-STAT", 90)
		self._seed_stock_entry_receipt(S_WH, batch_id, 10)

		# Quarantine in sales warehouse is still blocked
		si_q = self._make_sales_invoice(S_WH, batch_id, 1)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)not released for sale", si_q.insert)

		# Hold status is blocked
		frappe.db.set_value("Batch", batch_id, "pharma_quality_status", "Hold")
		si_h = self._make_sales_invoice(S_WH, batch_id, 1)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)not released for sale", si_h.insert)

		# Recalled status is blocked
		frappe.db.set_value("Batch", batch_id, "pharma_quality_status", "Recalled")
		si_r = self._make_sales_invoice(S_WH, batch_id, 1)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)not released for sale", si_r.insert)

	def test_block_sale_expired_batch(self):
		batch_id = self._create_batch("TPV-LOT-EXP", 30)
		self._receive_stock(Q_WH, batch_id, 10)
		self._release_batch(batch_id, 10)
		frappe.db.set_value(
			"Batch",
			batch_id,
			{"pharma_quality_status": "Released", "expiry_date": add_days(today(), -5)},
		)

		si = self._make_sales_invoice(S_WH, batch_id, 1)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)expired", si.insert)

	def test_block_direct_stock_entry_out_of_quarantine(self):
		batch_id = self._create_batch("TPV-LOT-SE", 60)
		self._receive_stock(Q_WH, batch_id, 10)

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Transfer",
				"company": COMPANY,
				"items": [
					{
						"item_code": ITEM,
						"qty": 5,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
						"s_warehouse": Q_WH,
						"t_warehouse": S_WH,
					}
				],
			}
		)
		se.insert(ignore_permissions=True)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)Pharma Batch Release", se.submit)

	def test_fefo_sale_picks_near_expiry_first(self):
		near_batch = self._create_batch("TPV-LOT-NEAR", 15)
		far_batch = self._create_batch("TPV-LOT-FAR", 400)
		self._receive_stock(Q_WH, near_batch, 10)
		self._receive_stock(Q_WH, far_batch, 20)
		self._release_batch(near_batch, 10)
		self._release_batch(far_batch, 20)

		# Sell without specifying batch_no -> ERPNext FEFO picks near_batch first
		si = self._make_sales_invoice(S_WH, batch_id=None, qty=3)
		si.insert(ignore_permissions=True)
		si.submit()

		near_qty = get_batch_qty(
			batch_no=near_batch,
			item_code=ITEM,
			warehouse=S_WH,
			for_stock_levels=True,
			ignore_reserved_stock=True,
		)
		far_qty = get_batch_qty(
			batch_no=far_batch,
			item_code=ITEM,
			warehouse=S_WH,
			for_stock_levels=True,
			ignore_reserved_stock=True,
		)
		self.assertEqual(near_qty, 7)
		self.assertEqual(far_qty, 20)

	def test_sales_return_warehouse_enforcement(self):
		batch_id = self._create_batch("TPV-LOT-RET", 100)
		self._receive_stock(Q_WH, batch_id, 10)
		self._release_batch(batch_id, 10)

		si = self._make_sales_invoice(S_WH, batch_id=batch_id, qty=4)
		si.insert(ignore_permissions=True)
		si.submit()

		# Return to Sales warehouse must be blocked
		ret_bad = make_return_doc("Sales Invoice", si.name)
		ret_bad.update_stock = 1
		ret_bad.items[0].update(
			{
				"qty": -1,
				"warehouse": S_WH,
				"batch_no": batch_id,
				"serial_and_batch_bundle": None,
				"use_serial_batch_fields": 1,
			}
		)
		self.assertRaisesRegex(
			frappe.ValidationError, r"(?i)return/recall or quarantine warehouse", ret_bad.insert
		)

		# Return to Return / Recall warehouse must succeed
		ret_ok = make_return_doc("Sales Invoice", si.name)
		ret_ok.update_stock = 1
		ret_ok.items[0].update(
			{
				"qty": -1,
				"warehouse": R_WH,
				"batch_no": batch_id,
				"serial_and_batch_bundle": None,
				"use_serial_batch_fields": 1,
			}
		)
		ret_ok.insert(ignore_permissions=True)
		ret_ok.submit()
		self.assertEqual(ret_ok.docstatus, 1)

	def test_prescription_verify_and_dispense_flow(self):
		batch_id = self._create_batch("TPV-LOT-RX", 120)
		self._receive_stock(Q_WH, batch_id, 10)
		self._release_batch(batch_id, 10)

		rx_file = create_test_file()
		rx = frappe.get_doc(
			{
				"doctype": "Prescription",
				"naming_series": "RX-.YYYY.-.#####",
				"patient_name": "Test Patient RX",
				"prescription_date": today(),
				"attachment": rx_file.file_url,
				"consent_given": 1,
				"status": "Pending Verification",
				"items": [{"item_code": ITEM, "prescribed_qty": 2, "uom": "Viên"}],
			}
		).insert(ignore_permissions=True)

		rx.status = "Verified"
		rx.save(ignore_permissions=True)
		self.assertEqual(rx.verified_by, "Administrator")
		self.assertIsNotNone(rx.verified_on)

		si = self._make_sales_invoice(S_WH, batch_id=batch_id, qty=2, prescription=rx.name)
		si.insert(ignore_permissions=True)
		si.submit()

		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.sales_invoice, si.name)

		si.cancel()
		rx.reload()
		self.assertEqual(rx.status, "Verified")
		self.assertFalse(rx.sales_invoice)
