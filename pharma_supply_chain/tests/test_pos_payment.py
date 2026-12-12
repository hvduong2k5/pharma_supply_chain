"""Issue #88 (POS shows only sellable stock) and #95 (record payment via
Payment Entry) regression tests. Fixtures reuse test_prescription_ai helpers.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, today

from pharma_supply_chain.api.portal import (
	_compute_capabilities,
	_resolve_receipt_account,
	cancel_sales_invoice,
	create_sales_invoice,
	get_invoice_payment_options,
	get_pos_catalog,
	get_sales_invoice,
	pos_checkout,
	record_sales_invoice_payment,
	save_sales_invoice,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.test_prescription_ai import (
	COMPANY,
	Q_WH,
	R_WH,
	S_WH,
	_ensure_item_forced,
	_ensure_warehouse_forced,
	_force_pharmacy_settings,
)

AVAIL_ITEM = "ZZ95-AVAIL"
CUSTOMER = "ZZ95 Payment Customer"
SERIAL_ITEM = "ZZ95-SERIAL"
CHECK_ITEM = "ZZ95-CHECK"


def _stock_entry(rows):
	se = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": COMPANY,
			"items": rows,
		}
	)
	se.insert(ignore_permissions=True)
	se.submit()
	return se


def _bin_qty(code, warehouse=S_WH):
	return flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": warehouse}, "actual_qty"))


def _active_serial_count(code):
	return frappe.db.count("Serial No", {"item_code": code, "warehouse": S_WH, "status": "Active"})


class TestPosAvailabilityAndPayment(IntegrationTestCase):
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

		_ensure_item_forced(AVAIL_ITEM, item_name="ZZ95 Avail Drug 10mg", ingredient="zz95-avail")
		_ensure_item_forced("ZZ95-NOSTOCK", item_name="ZZ95 Nostock Drug 10mg", ingredient="zz95-nostock")
		_ensure_item_forced(
			"ZZ95-HOLDONLY",
			item_name="ZZ95 Holdonly Drug 10mg",
			ingredient="zz95-hold",
			has_batch_no=1,
			create_new_batch=0,
			has_expiry_date=1,
			shelf_life_in_days=365,
		)
		_ensure_item_forced(
			SERIAL_ITEM, item_name="ZZ95 Serial Device", ingredient="zz95-serial", has_serial_no=1
		)
		_ensure_item_forced(CHECK_ITEM, item_name="ZZ95 Check Drug 10mg", ingredient="zz95-check")
		_ensure_item_forced("ZZ95-DISABLED", item_name="ZZ95 Disabled Drug 10mg", ingredient="zz95-disabled")

		if not frappe.db.exists("Batch", "ZZ95-LOT-HOLD"):
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": "ZZ95-LOT-HOLD",
					"item": "ZZ95-HOLDONLY",
					"expiry_date": add_days(today(), 180),
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Batch", "ZZ95-LOT-HOLD", "pharma_quality_status", "Hold")
		frappe.db.set_value("Batch", "ZZ95-LOT-HOLD", "expiry_date", add_days(today(), 180))

		rows = []
		if _bin_qty(AVAIL_ITEM) < 50:
			rows.append(
				{
					"item_code": AVAIL_ITEM,
					"t_warehouse": S_WH,
					"qty": 50 - _bin_qty(AVAIL_ITEM),
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		if _bin_qty(CHECK_ITEM) < 5:
			rows.append(
				{
					"item_code": CHECK_ITEM,
					"t_warehouse": S_WH,
					"qty": 5 - _bin_qty(CHECK_ITEM),
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		if _bin_qty("ZZ95-HOLDONLY") < 20:
			rows.append(
				{
					"item_code": "ZZ95-HOLDONLY",
					"t_warehouse": S_WH,
					"qty": 20 - _bin_qty("ZZ95-HOLDONLY"),
					"uom": "Viên",
					"basic_rate": 1000,
					"batch_no": "ZZ95-LOT-HOLD",
					"use_serial_batch_fields": 1,
				}
			)
		if _bin_qty("ZZ95-DISABLED") < 10:
			rows.append(
				{
					"item_code": "ZZ95-DISABLED",
					"t_warehouse": S_WH,
					"qty": 10 - _bin_qty("ZZ95-DISABLED"),
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		existing_serials = set(
			frappe.get_all(
				"Serial No",
				filters={"name": ["in", ["ZZ95-SN-01", "ZZ95-SN-02", "ZZ95-SN-03"]]},
				pluck="name",
				limit=0,
			)
			or []
		)
		missing_serials = [s for s in ("ZZ95-SN-01", "ZZ95-SN-02", "ZZ95-SN-03") if s not in existing_serials]
		if missing_serials:
			rows.append(
				{
					"item_code": SERIAL_ITEM,
					"t_warehouse": S_WH,
					"qty": len(missing_serials),
					"uom": "Viên",
					"basic_rate": 5000,
					"serial_no": "\n".join(missing_serials),
					"use_serial_batch_fields": 1,
				}
			)
		if rows:
			_stock_entry(rows)
		frappe.db.set_value("Item", "ZZ95-DISABLED", "disabled", 1, update_modified=False)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		frappe.db.set_value("Company", COMPANY, "default_cash_account", self._cash_account())
		rows = []
		if _bin_qty(AVAIL_ITEM) < 50:
			rows.append(
				{
					"item_code": AVAIL_ITEM,
					"t_warehouse": S_WH,
					"qty": 50 - _bin_qty(AVAIL_ITEM),
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		if _bin_qty(CHECK_ITEM) < 5:
			rows.append(
				{
					"item_code": CHECK_ITEM,
					"t_warehouse": S_WH,
					"qty": 5 - _bin_qty(CHECK_ITEM),
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		active = _active_serial_count(SERIAL_ITEM)
		if active < 3:
			serial_names = "\n".join(
				f"ZZ95-SN-T{frappe.generate_hash(length=4)}-{i}" for i in range(3 - active)
			)
			rows.append(
				{
					"item_code": SERIAL_ITEM,
					"t_warehouse": S_WH,
					"qty": 3 - active,
					"uom": "Viên",
					"basic_rate": 5000,
					"serial_no": serial_names,
					"use_serial_batch_fields": 1,
				}
			)
		if rows:
			_stock_entry(rows)

	def tearDown(self):
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		super().tearDown()

	def _cash_account(self):
		account = frappe.db.get_value("Company", COMPANY, "default_cash_account")
		if account and frappe.db.exists("Account", account):
			return account
		found = frappe.get_all(
			"Account",
			filters={"company": COMPANY, "account_type": "Cash", "is_group": 0},
			pluck="name",
			order_by="name asc",
			limit=1,
		)
		if found:
			return found[0]
		root = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "account_type": "Cash"}, "name"
		)
		doc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "ZZ95 Cash Test",
				"parent_account": root,
				"company": COMPANY,
				"account_type": "Cash",
			}
		).insert(ignore_permissions=True)
		return doc.name

	def _make_invoice(self, qty=2, rate=2000, submit=1, item_code=AVAIL_ITEM):
		result = create_sales_invoice(
			{
				"customer": CUSTOMER,
				"submit": submit,
				"update_stock": 1,
				"items": [{"item_code": item_code, "qty": qty, "uom": "Viên", "rate": rate}],
			}
		)
		return frappe.get_doc("Sales Invoice", result["name"])

	# --- #88 POS availability ---

	def test_pos_catalog_only_lists_available_items(self):
		catalog = get_pos_catalog()
		by_code = {row["item_code"]: row for row in catalog["items"]}
		self.assertIn(AVAIL_ITEM, by_code)
		self.assertEqual(by_code[AVAIL_ITEM]["available_qty"], _bin_qty(AVAIL_ITEM))
		self.assertEqual(by_code[SERIAL_ITEM]["available_qty"], float(_active_serial_count(SERIAL_ITEM)))
		for hidden in ("ZZ95-NOSTOCK", "ZZ95-HOLDONLY", "ZZ95-DISABLED"):
			self.assertNotIn(hidden, by_code)
		self.assertTrue(all(flt(row["available_qty"]) > 0 for row in catalog["items"]))

	def _make_fefo_item(self, batches):
		"""Batch item with ``batches`` = [(suffix, expiry_offset, status, qty)] in S_WH."""
		suffix = frappe.generate_hash(length=6).upper()
		code = f"ZZ95-FEFO-{suffix}"
		_ensure_item_forced(
			code,
			item_name=f"ZZ95 FEFO Drug {suffix}",
			ingredient=f"zz95-fefo-{suffix.lower()}",
			has_batch_no=1,
			create_new_batch=0,
			has_expiry_date=1,
			shelf_life_in_days=365,
		)
		names = {}
		rows = []
		for label, offset, status, qty in batches:
			batch_id = f"ZZ95-{label}-{suffix}"
			names[label] = batch_id
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": batch_id,
					"item": code,
					"expiry_date": add_days(today(), offset),
				}
			).insert(ignore_permissions=True)
			frappe.db.set_value("Batch", batch_id, "pharma_quality_status", status)
			rows.append(
				{
					"item_code": code,
					"t_warehouse": S_WH,
					"qty": qty,
					"uom": "Viên",
					"basic_rate": 1000,
					"batch_no": batch_id,
					"use_serial_batch_fields": 1,
				}
			)
		_stock_entry(rows)
		return code, names

	def test_pos_fefo_skips_held_nearest_batch(self):
		# Regression (found while recording the demo): the nearest-expiry
		# batch is on Hold in the sales warehouse, the next batch is
		# Released with enough stock. POS used to leave batch_no empty,
		# ERPNext FEFO picked the held batch, and the quality guard
		# blocked the whole sale.
		code, names = self._make_fefo_item([("HOLDNEAR", 20, "Hold", 20), ("RELFAR", 180, "Released", 20)])
		receipt = pos_checkout(
			customer=CUSTOMER,
			items=[{"item_code": code, "qty": 5, "rate": 1000}],
		)
		self.assertTrue(receipt["name"])
		self.assertEqual(receipt["deducted_items"][0]["batches"], [names["RELFAR"]])

	def test_pos_fefo_splits_across_released_batches_skipping_hold(self):
		code, names = self._make_fefo_item(
			[
				("HOLDNEAR", 20, "Hold", 20),
				("RELNEAR", 60, "Released", 3),
				("RELFAR", 180, "Released", 20),
			]
		)
		receipt = pos_checkout(
			customer=CUSTOMER,
			items=[{"item_code": code, "qty": 5, "rate": 1000}],
		)
		used = [batch for row in receipt["deducted_items"] for batch in row["batches"]]
		self.assertEqual(used, [names["RELNEAR"], names["RELFAR"]])
		self.assertEqual(
			[row["stock_qty"] for row in receipt["deducted_items"]],
			[3.0, 2.0],
		)

	def test_pos_fefo_still_blocks_when_only_held_stock(self):
		code, _names = self._make_fefo_item([("HOLDONLY", 20, "Hold", 20)])
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer=CUSTOMER,
				items=[{"item_code": code, "qty": 5, "rate": 1000}],
			)

	def test_pos_checkout_rechecks_stock_at_payment(self):
		receipt = pos_checkout(
			customer=CUSTOMER,
			items=[{"item_code": CHECK_ITEM, "qty": 5, "rate": 1000}],
		)
		self.assertTrue(receipt["name"])
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer=CUSTOMER,
				items=[{"item_code": CHECK_ITEM, "qty": 1, "rate": 1000}],
			)

	# --- #95 Payment Entry recording ---

	def test_create_review_save_then_payment_is_the_only_paid_transition(self):
		before = _bin_qty(AVAIL_ITEM)
		inv = self._make_invoice(submit=0)
		self.assertEqual(_bin_qty(AVAIL_ITEM), before)
		self.assertEqual(inv.docstatus, 0)
		draft = get_sales_invoice(inv.name)
		save_sales_invoice(inv.name, [{"name": row.name, "rate": 2500} for row in draft["items"]])
		inv.reload()
		self.assertEqual(inv.docstatus, 1)
		self.assertEqual(_bin_qty(AVAIL_ITEM), before - 2)
		self.assertNotEqual(inv.status, "Paid")
		self.assertEqual(flt(inv.outstanding_amount), 5000)
		record_sales_invoice_payment(invoice=inv.name, amount=5000, paid_to=self._cash_account())
		inv.reload()
		self.assertEqual(inv.status, "Paid")

	def test_save_rejects_missing_price_and_unknown_rows(self):
		inv = self._make_invoice(submit=0)
		with self.assertRaisesRegex(frappe.ValidationError, "chưa có giá bán"):
			save_sales_invoice(inv.name, [{"name": row.name, "rate": 0} for row in inv.items])
		with self.assertRaises(frappe.ValidationError):
			save_sales_invoice(inv.name, [{"name": "other-row", "rate": 2000}])
		inv.reload()
		self.assertEqual(inv.docstatus, 0)

	def test_save_rechecks_aggregate_stock_with_clear_error(self):
		inv = self._make_invoice(qty=_bin_qty(AVAIL_ITEM) + 1, submit=0)
		with self.assertRaisesRegex(frappe.ValidationError, "Không đủ tồn bán được"):
			save_sales_invoice(inv.name, [{"name": row.name, "rate": 2000} for row in inv.items])
		inv.reload()
		self.assertEqual(inv.docstatus, 0)

	def test_full_payment_clears_outstanding(self):
		inv = self._make_invoice()
		self.assertEqual(flt(inv.outstanding_amount), 4000.0)
		result = record_sales_invoice_payment(
			invoice=inv.name, amount=4000, mode_of_payment="Cash", paid_to=self._cash_account()
		)
		self.assertTrue(result["payment_entry"])
		self.assertEqual(flt(result["outstanding_amount"]), 0.0)
		pe = frappe.get_doc("Payment Entry", result["payment_entry"])
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.payment_type, "Receive")
		self.assertEqual(flt(pe.references[0].allocated_amount), 4000.0)
		inv.reload()
		self.assertEqual(flt(inv.outstanding_amount), 0.0)
		self.assertEqual(inv.status, "Paid")

	def test_partial_payment_keeps_remaining_outstanding(self):
		inv = self._make_invoice()
		result = record_sales_invoice_payment(
			invoice=inv.name, amount=1500, mode_of_payment="Cash", paid_to=self._cash_account()
		)
		self.assertEqual(flt(result["outstanding_amount"]), 2500.0)
		inv.reload()
		self.assertEqual(flt(inv.outstanding_amount), 2500.0)
		self.assertNotEqual(inv.status, "Paid")

	def test_payment_blocked_for_draft_cancelled_and_paid_invoices(self):
		draft = self._make_invoice(submit=0)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=draft.name, amount=100, paid_to=self._cash_account())

		paid = self._make_invoice()
		record_sales_invoice_payment(invoice=paid.name, amount=4000, paid_to=self._cash_account())
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=paid.name, amount=100, paid_to=self._cash_account())

		cancelled = self._make_invoice()
		cancel_sales_invoice(cancelled.name)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=cancelled.name, amount=100, paid_to=self._cash_account())

	def test_payment_amount_and_account_validation(self):
		inv = self._make_invoice()
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=inv.name, amount=0, paid_to=self._cash_account())
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=inv.name, amount=4001, paid_to=self._cash_account())
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=inv.name, amount=100, paid_to="ZZ95 No Such Account")
		root = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "account_type": "Cash"}, "name"
		)
		usd_account = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "ZZ95 USD Cash",
				"parent_account": root,
				"company": COMPANY,
				"account_type": "Cash",
				"account_currency": "USD",
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(invoice=inv.name, amount=100, paid_to=usd_account.name)

	def test_duplicate_request_id_is_rejected_but_new_request_works(self):
		inv = self._make_invoice()
		record_sales_invoice_payment(
			invoice=inv.name, amount=1000, paid_to=self._cash_account(), request_id="zz95-req-1"
		)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(
				invoice=inv.name, amount=1000, paid_to=self._cash_account(), request_id="zz95-req-1"
			)
		result = record_sales_invoice_payment(
			invoice=inv.name, amount=1000, paid_to=self._cash_account(), request_id="zz95-req-2"
		)
		self.assertTrue(result["payment_entry"])
		self.assertEqual(flt(result["outstanding_amount"]), 2000.0)

	def test_payment_options_and_rbac(self):
		inv = self._make_invoice()
		options = get_invoice_payment_options(inv.name)
		self.assertTrue(options["can_pay"])
		self.assertEqual(flt(options["outstanding_amount"]), 4000.0)
		self.assertTrue(options["accounts"])
		self.assertIn("Cash", options["modes_of_payment"])
		self.assertLessEqual(len(options["payment_methods"]), 2)

		if not frappe.db.exists("Role", "ZZ95 NoPay Role"):
			frappe.get_doc({"doctype": "Role", "role_name": "ZZ95 NoPay Role", "desk_access": 1}).insert(
				ignore_permissions=True
			)
		user = "zz95_nopay@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "zz95_nopay",
					"send_welcome_email": 0,
					"roles": [{"role": "ZZ95 NoPay Role"}],
				}
			).insert(ignore_permissions=True)
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				record_sales_invoice_payment(invoice=inv.name, amount=100, paid_to=self._cash_account())
		finally:
			frappe.set_user("Administrator")

	def test_bank_mapping_is_used_by_invoice_and_counter_and_full_receipt_is_standard(self):
		bank = frappe.db.get_value(
			"Account",
			{
				"company": COMPANY,
				"account_type": "Bank",
				"is_group": 0,
				"disabled": 0,
				"account_currency": "VND",
			},
			"name",
		)
		if not bank:
			root = frappe.db.get_value(
				"Account", {"company": COMPANY, "account_type": "Bank", "is_group": 1}, "name"
			)
			bank = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"account_name": "ZZ95 Bank Test",
						"parent_account": root,
						"company": COMPANY,
						"account_type": "Bank",
						"account_currency": "VND",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		if not frappe.db.exists("Mode of Payment", "Bank Draft"):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": "Bank Draft", "type": "Bank", "enabled": 1}
			).insert(ignore_permissions=True)
		mode = frappe.get_doc("Mode of Payment", "Bank Draft")
		mode.type = "Bank"
		mode.enabled = 1
		mode.set("accounts", [row for row in mode.accounts if row.company != COMPANY])
		mode.append("accounts", {"company": COMPANY, "default_account": bank})
		mode.save(ignore_permissions=True)
		frappe.db.set_value("Company", COMPANY, "default_bank_account", None)
		self.assertEqual(_resolve_receipt_account(COMPANY, "VND", "Bank Draft"), bank)
		inv = self._make_invoice()
		methods = get_invoice_payment_options(inv.name)["payment_methods"]
		self.assertEqual(methods, get_pos_catalog()["payment_methods"])
		self.assertEqual(next(m for m in methods if m["account_type"] == "Bank")["account"], bank)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(
				inv.name, amount=4000, mode_of_payment="Bank Draft", paid_to=self._cash_account()
			)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(inv.name, amount=4000, mode_of_payment="Bank Draft")
		result = record_sales_invoice_payment(
			inv.name,
			amount=4000,
			mode_of_payment="Bank Draft",
			reference_no="ZZ95-TRANSFER-REF",
			reference_date=today(),
		)
		pe = frappe.get_doc("Payment Entry", result["payment_entry"])
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.paid_to, bank)
		self.assertEqual(pe.reference_no, "ZZ95-TRANSFER-REF")
		self.assertEqual(result["status"], "Paid")

	def test_missing_bank_configuration_cannot_fall_back_to_cash_and_disabled_mode_is_rejected(self):
		name = "ZZ95 Unconfigured Transfer"
		if not frappe.db.exists("Mode of Payment", name):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": name, "type": "Bank", "enabled": 1}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Company", COMPANY, "default_bank_account", None)
		with self.assertRaisesRegex(frappe.ValidationError, "Chưa cấu hình tài khoản"):
			_resolve_receipt_account(COMPANY, "VND", name)
		frappe.db.set_value("Mode of Payment", name, "enabled", 0)
		with self.assertRaisesRegex(frappe.ValidationError, "vô hiệu hóa"):
			_resolve_receipt_account(COMPANY, "VND", name, self._cash_account())

	def test_pharmacist_only_role_can_record_partial_and_full_receipts(self):
		user = "zz95_pharmacist_only@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "ZZ95 Pharmacist",
					"send_welcome_email": 0,
					"roles": [{"role": "Pharma Pharmacist"}],
				}
			).insert(ignore_permissions=True)
		inv = self._make_invoice(submit=0)
		account = self._cash_account()
		frappe.set_user(user)
		self.assertEqual(get_sales_invoice(inv.name)["docstatus"], 0)
		self.assertTrue(frappe.has_permission("Item", "read"))
		self.assertFalse(frappe.has_permission("Item", "write"))
		save_sales_invoice(inv.name, [{"name": row.name, "rate": 2000} for row in inv.items])
		inv.reload()
		self.assertEqual(inv.docstatus, 1)
		self.assertNotEqual(inv.status, "Paid")
		self.assertNotIn("Accounts User", frappe.get_roles())
		self.assertTrue(_compute_capabilities(frappe.get_roles())["can_record_payment"])
		self.assertTrue(get_invoice_payment_options(inv.name)["can_pay"])
		self.assertFalse(frappe.has_permission("Payment Entry", "cancel"))
		self.assertFalse(frappe.has_permission("Payment Entry", "delete"))
		partial = record_sales_invoice_payment(
			invoice=inv.name, amount=1500, paid_to=account, request_id="zz95-pharmacist-partial"
		)
		self.assertEqual(flt(partial["outstanding_amount"]), 2500)
		with self.assertRaises(frappe.ValidationError):
			record_sales_invoice_payment(
				invoice=inv.name, amount=1500, paid_to=account, request_id="zz95-pharmacist-partial"
			)
		full = record_sales_invoice_payment(invoice=inv.name, amount=2500, paid_to=account)
		self.assertEqual(flt(full["outstanding_amount"]), 0)
		self.assertEqual(full["status"], "Paid")
		for result in (partial, full):
			pe = frappe.get_doc("Payment Entry", result["payment_entry"])
			self.assertEqual(pe.docstatus, 1)
			self.assertEqual(pe.payment_type, "Receive")
			self.assertEqual(pe.owner, user)
		self.assertFalse(get_invoice_payment_options(inv.name)["can_pay"])

	def test_pos_profile_read_granted_to_pos_roles(self):
		# Regression: ERPNext get_pos_profile() checks POS Profile read
		# during checkout, but the standard DocPerms omit Sales User /
		# Pharma Pharmacist, so a fresh seeded pharmacist got a 403.
		# install_custom_fields() (after_install/after_migrate) must grant
		# read to every POS-facing role without dropping the standard
		# Accounts grants that Custom DocPerms replace.
		frappe.set_user("Administrator")
		install_custom_fields()
		for role in (
			"Pharma Pharmacist",
			"Sales User",
			"Sales Manager",
			"Accounts User",
			"Accounts Manager",
		):
			self.assertEqual(
				frappe.db.get_value(
					"Custom DocPerm",
					{"parent": "POS Profile", "role": role, "permlevel": 0},
					"read",
				),
				1,
				f"POS Profile read missing for {role}",
			)
		# Standard Accounts Manager write access survives the custom perms.
		self.assertEqual(
			frappe.db.get_value(
				"Custom DocPerm",
				{"parent": "POS Profile", "role": "Accounts Manager", "permlevel": 0},
				"write",
			),
			1,
		)
		# A pharmacist-only user passes the exact check get_pos_profile makes.
		user = "zz95_pos_profile_pharmacist@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "ZZ95 POS Pharmacist",
					"send_welcome_email": 0,
					"roles": [{"role": "Pharma Pharmacist"}, {"role": "Sales User"}],
				}
			).insert(ignore_permissions=True)
		frappe.set_user(user)
		self.assertTrue(frappe.has_permission("POS Profile", "read"))
		self.assertFalse(frappe.has_permission("POS Profile", "write"))

	def test_create_without_submit_permission_cannot_start_a_payment(self):
		inv = self._make_invoice()
		account = self._cash_account()
		original_permission = frappe.has_permission

		def permission(doctype, ptype="read", *args, **kwargs):
			if doctype == "Payment Entry" and ptype == "submit":
				if kwargs.get("throw"):
					raise frappe.PermissionError
				return False
			return original_permission(doctype, ptype, *args, **kwargs)

		before = frappe.db.count("Payment Entry")
		with patch("pharma_supply_chain.api.portal.frappe.has_permission", side_effect=permission):
			self.assertFalse(_compute_capabilities(frappe.get_roles())["can_record_payment"])
			self.assertFalse(get_invoice_payment_options(inv.name)["can_pay"])
			with self.assertRaises(frappe.PermissionError):
				record_sales_invoice_payment(invoice=inv.name, amount=100, paid_to=account)
		self.assertEqual(frappe.db.count("Payment Entry"), before)
