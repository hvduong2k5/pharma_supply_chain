"""Tests for AI Prescription Scan (AI-09).

Covers AI-01 (mock must never fall back to the first catalog item) and
AI-06 (FEFO must use available stock, i.e. physical minus reserved).

No test here calls the real Gemini API: `_call_gemini_vision` is patched
where a live call could happen, and the mock path is used by default.
Run with:
    bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai
"""

import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from pharma_supply_chain.api import prescription_ai as pai
from pharma_supply_chain.api.portal import (
	get_portal_bootstrap,
	update_prescription_items,
	update_prescription_scan,
)
from pharma_supply_chain.api.prescription_ai import (
	_find_fefo_batch,
	_get_reserved_qty,
	_match_catalog_item,
	_mock_scan_result,
	create_prescription_from_scan,
	create_sales_invoice_from_scan,
	scan_prescription,
	unlink_scan_draft_invoice,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

COMPANY = "Test Prescription AI Co"
ABBR = "PAI"
S_WH = f"Sales - {ABBR}"
Q_WH = f"Quarantine - {ABBR}"
R_WH = f"Return - {ABBR}"
CUSTOMER = "PAI Walk-in Customer"


def _row(code, name="", ingredient="", stock_uom="Viên", is_etc=0, strength=""):
	return SimpleNamespace(
		item_code=code,
		item_name=name,
		pharma_active_ingredient=ingredient,
		stock_uom=stock_uom,
		pharma_is_prescription_drug=is_etc,
		pharma_strength=strength,
	)


class TestCatalogMatching(TestCase):
	"""AI-01: _match_catalog_item must fail closed, never guess."""

	def test_returns_none_when_no_match(self):
		catalog = [
			_row("MASK-MED", "Khẩu trang y tế", ""),
			_row("OMRON-BP", "Máy đo huyết áp Omron", ""),
			_row("IBU-400", "Ibuprofen 400mg", "ibuprofen"),
		]
		self.assertIsNone(_match_catalog_item(catalog, ["PARA-500"], "paracetamol"))

	def test_returns_none_for_empty_catalog(self):
		self.assertIsNone(_match_catalog_item([], ["PARA-500"], "paracetamol"))

	def test_matches_by_preferred_code(self):
		catalog = [
			_row("MASK-MED", "Khẩu trang y tế", ""),
			_row("PARA-500", "Paracetamol 500mg", "paracetamol"),
		]
		self.assertEqual(_match_catalog_item(catalog, ["PARA-500"], "paracetamol").item_code, "PARA-500")

	def test_matches_by_ingredient_keyword(self):
		catalog = [
			_row("MASK-MED", "Khẩu trang y tế", ""),
			_row("PARA-500", "Paracetamol 500mg", "paracetamol"),
		]
		self.assertEqual(_match_catalog_item(catalog, ["UNKNOWN-CODE"], "paracetamol").item_code, "PARA-500")


class TestMockScanResult(TestCase):
	"""AI-01: the mock fallback leaves unmatched rows blank."""

	def test_mock_leaves_unmatched_blank(self):
		catalog = [_row("MASK-MED", "Khẩu trang y tế", ""), _row("IBU-400", "Ibuprofen 400mg", "ibuprofen")]
		result = _mock_scan_result(catalog)
		para_row = next(i for i in result["items"] if "Paracetamol" in i["extracted_drug_name"])
		self.assertEqual(para_row["matched_item"], "")
		self.assertNotEqual(para_row["matched_item"], "MASK-MED")

	def test_mock_matches_known_drugs(self):
		catalog = [
			_row("PARA-500", "Paracetamol 500mg", "paracetamol"),
			_row("IBU-400", "Ibuprofen 400mg", "ibuprofen"),
			_row("AMOX-500", "Amoxicillin 500mg", "amoxicillin"),
		]
		result = _mock_scan_result(catalog)
		by_name = {i["extracted_drug_name"]: i["matched_item"] for i in result["items"]}
		self.assertEqual(by_name["Paracetamol 500mg"], "PARA-500")
		self.assertEqual(by_name["Ibuprofen 400mg"], "IBU-400")
		self.assertEqual(by_name["Amoxicillin 500mg (ETC)"], "AMOX-500")


def _fake_batch_qty(batch_no, item_code, warehouse, for_stock_levels=True, ignore_reserved_stock=False):
	"""B1: 10 physical, fully reserved. B2: 5 physical, none reserved."""
	physical = {"B1": 10.0, "B2": 5.0}[batch_no]
	reserved = {"B1": 10.0, "B2": 0.0}[batch_no]
	return physical if ignore_reserved_stock else physical - reserved


def _batches():
	return [
		SimpleNamespace(name="B1", expiry_date=datetime.date(2027, 1, 1)),
		SimpleNamespace(name="B2", expiry_date=datetime.date(2027, 6, 1)),
	]


class TestFindFefoBatch(TestCase):
	"""AI-06: FEFO uses available stock (physical minus reserved)."""

	def test_fully_reserved_batch_is_skipped(self):
		with (
			patch.object(pai.frappe.db, "get_value", return_value=1),
			patch.object(pai.frappe, "get_all", return_value=_batches()),
			patch.object(pai, "get_batch_qty", side_effect=_fake_batch_qty),
		):
			total, batch, _expiry = _find_fefo_batch("PARA-500", "Sales - PAI")
		self.assertEqual(batch, "B2")
		self.assertEqual(total, 5.0)

	def test_partially_reserved_batch_returns_remainder(self):
		def qty(batch_no, item_code, warehouse, for_stock_levels=True, ignore_reserved_stock=False):
			if batch_no == "B1":
				return 10.0 if ignore_reserved_stock else 6.0
			return 5.0

		with (
			patch.object(pai.frappe.db, "get_value", return_value=1),
			patch.object(pai.frappe, "get_all", return_value=_batches()),
			patch.object(pai, "get_batch_qty", side_effect=qty),
		):
			total, batch, _expiry = _find_fefo_batch("PARA-500", "Sales - PAI")
		self.assertEqual(batch, "B1")
		self.assertEqual(total, 11.0)

	def test_non_batch_subtracts_reserved(self):
		def get_value(doctype, name_or_filters, field, **kwargs):
			if doctype == "Item":
				return 0
			return SimpleNamespace(actual_qty=10.0, reserved_qty=4.0)

		with patch.object(pai.frappe.db, "get_value", side_effect=get_value):
			total, batch, _expiry = _find_fefo_batch("OMRON-BP", "Sales - PAI")
		self.assertEqual(total, 6.0)
		self.assertIsNone(batch)

	def test_non_batch_fully_reserved_returns_zero(self):
		def get_value(doctype, name_or_filters, field, **kwargs):
			if doctype == "Item":
				return 0
			return SimpleNamespace(actual_qty=10.0, reserved_qty=10.0)

		with patch.object(pai.frappe.db, "get_value", side_effect=get_value):
			total, batch, _expiry = _find_fefo_batch("OMRON-BP", "Sales - PAI")
		self.assertEqual(total, 0.0)
		self.assertIsNone(batch)


class TestReservedQty(TestCase):
	"""AI-06: reserved quantities are reported per item/warehouse."""

	def test_non_batch_reserved_qty(self):
		def get_value(doctype, name_or_filters, field, **kwargs):
			if doctype == "Item":
				return 0
			return SimpleNamespace(actual_qty=10.0, reserved_qty=4.0)

		with patch.object(pai.frappe.db, "get_value", side_effect=get_value):
			self.assertEqual(_get_reserved_qty("OMRON-BP", "Sales - PAI"), 4.0)

	def test_batch_reserved_qty(self):
		with (
			patch.object(pai.frappe.db, "get_value", return_value=1),
			patch.object(pai.frappe, "get_all", return_value=_batches()),
			patch.object(pai, "get_batch_qty", side_effect=_fake_batch_qty),
		):
			self.assertEqual(_get_reserved_qty("PARA-500", "Sales - PAI"), 10.0)


class TestPrescriptionScanFlow(IntegrationTestCase):
	"""AI-09: end-to-end scan flow, mock-first, no real Gemini calls."""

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

		for code, name, ingredient, is_etc in (
			("PARA-500", "Paracetamol 500mg", "paracetamol", 0),
			("IBU-400", "Ibuprofen 400mg", "ibuprofen", 0),
			("AMOX-500", "Amoxicillin 500mg", "amoxicillin", 1),
		):
			if not frappe.db.exists("Item", code):
				ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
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
						"pharma_active_ingredient": ingredient,
						"pharma_is_prescription_drug": is_etc,
					}
				).insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = Q_WH
		settings.sales_warehouse = S_WH
		settings.return_warehouse = R_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _make_scan(self):
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Test Patient",
				"customer": CUSTOMER,
				"scan_status": "Pending",
			}
		).insert(ignore_permissions=True)

	def test_scan_uses_mock_when_no_api_key(self):
		scan = self._make_scan()
		res = scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", res["name"])
		self.assertEqual(doc.ai_mode, "Mock Fallback")
		self.assertEqual(doc.scan_status, "Scanned")
		self.assertEqual(len(doc.items), 3)

	def test_scan_flags_etc_items(self):
		scan = self._make_scan()
		scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		amox = next(i for i in doc.items if "Amoxicillin" in i.extracted_drug_name)
		self.assertEqual(amox.is_prescription_drug, 1)
		self.assertIn("ETC", doc.ai_interaction_warning)

	def test_scan_warns_on_unmatched_items(self):
		"""AI-01: catalog without PARA-500 leaves the row blank and warns."""
		scan = self._make_scan()
		catalog = [
			_row("IBU-400", "Ibuprofen 400mg", "ibuprofen"),
			_row("AMOX-500", "Amoxicillin 500mg", "amoxicillin"),
		]
		with patch.object(pai, "_get_item_catalog", return_value=catalog):
			scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		para = next(i for i in doc.items if "Paracetamol" in i.extracted_drug_name)
		self.assertFalse(para.matched_item)
		self.assertIn("Không khớp được mã thuốc", doc.ai_interaction_warning)

	def test_scan_is_idempotent(self):
		scan = self._make_scan()
		scan_prescription(scan.name)
		scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		self.assertEqual(len(doc.items), 3)

	def test_gemini_error_falls_back_to_mock(self):
		scan = self._make_scan()
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_load_image_bytes", return_value=(b"fake-bytes", "image/png")),
			patch.object(pai, "_call_gemini_vision", side_effect=RuntimeError("Gemini down")),
		):
			res = scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", res["name"])
		self.assertEqual(doc.ai_mode, "Mock Fallback")
		self.assertEqual(len(doc.items), 3)

	def test_create_invoice_blocked_when_unmatched_row(self):
		"""AI-01: no invoice while any scanned row is still unmatched."""
		scan = self._make_scan()
		catalog = [
			_row("IBU-400", "Ibuprofen 400mg", "ibuprofen"),
			_row("AMOX-500", "Amoxicillin 500mg", "amoxicillin"),
		]
		with patch.object(pai, "_get_item_catalog", return_value=catalog):
			scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		doc.verified_by_pharmacist = 1
		doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)


SYNC_PAI_ITEM = "PAI-SYNC-PARA"


class TestAIScanSyncAndDraftLifecycle(IntegrationTestCase):
	"""AI-04 & AI-10: single source of truth with Prescription + Invoice Draft lifecycle."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		for uom_name in ("Viên", "Vỉ"):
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

		if not frappe.db.exists("Item", SYNC_PAI_ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": SYNC_PAI_ITEM,
					"item_name": "PAI Sync Paracetamol 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 0,
					"pharma_active_ingredient": "paracetamol",
					"pharma_is_prescription_drug": 0,
					"uoms": [
						{"uom": "Viên", "conversion_factor": 1},
						{"uom": "Vỉ", "conversion_factor": 10},
					],
				}
			).insert(ignore_permissions=True)

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": SYNC_PAI_ITEM,
						"t_warehouse": S_WH,
						"qty": 200,
						"uom": "Viên",
						"basic_rate": 1500,
					}
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = Q_WH
		settings.sales_warehouse = S_WH
		settings.return_warehouse = R_WH
		settings.auto_submit_scan_invoice = 0
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.auto_submit_scan_invoice = 0
		settings.save(ignore_permissions=True)
		super().tearDown()

	def _make_verified_scan(self, qty=10, uom="Viên"):
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Sync Patient",
				"customer": CUSTOMER,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 1,
				"items": [
					{
						"extracted_drug_name": "PAI Sync Paracetamol 500mg",
						"matched_item": SYNC_PAI_ITEM,
						"qty": qty,
						"uom": uom,
						"dosage_instruction": "Uống 2 lần/ngày",
						"is_prescription_drug": 0,
					}
				],
			}
		).insert(ignore_permissions=True)

	def test_update_scan_items_blocked_after_prescription_created(self):
		scan = self._make_verified_scan(qty=10)
		rx_res = create_prescription_from_scan(scan.name)
		self.assertTrue(rx_res["prescription"])

		with self.assertRaises(frappe.ValidationError):
			update_prescription_scan(
				name=scan.name,
				items=[{"matched_item": SYNC_PAI_ITEM, "qty": 12, "uom": "Viên"}],
			)

		# Updating customer alone (without mutating items) remains allowed
		updated = update_prescription_scan(name=scan.name, customer=CUSTOMER)
		self.assertEqual(updated["customer"], CUSTOMER)

	def test_invoice_uses_prescription_qty_even_if_scan_drifted(self):
		scan = self._make_verified_scan(qty=10)
		create_prescription_from_scan(scan.name)

		# Simulate stale/drifted qty on scan child row (12 vs Rx 10)
		scan.reload()
		frappe.db.set_value("Prescription Scan Item", scan.items[0].name, "qty", 12)

		inv_res = create_sales_invoice_from_scan(scan.name)
		inv = frappe.get_doc("Sales Invoice", inv_res["sales_invoice"])
		self.assertEqual(inv.items[0].qty, 10)
		inv.submit()
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")

	def test_update_prescription_items_and_uom_mismatch_vs_match(self):
		scan = self._make_verified_scan(qty=10, uom="Viên")
		rx_name = create_prescription_from_scan(scan.name)["prescription"]

		# Update Rx to 1 Vỉ (= 10 Viên) via the authoritative endpoint
		update_prescription_items(
			rx_name,
			[{"item_code": SYNC_PAI_ITEM, "prescribed_qty": 1, "uom": "Vỉ", "instructions": "Sau ăn"}],
		)
		rx = frappe.get_doc("Prescription", rx_name)
		self.assertEqual(rx.items[0].uom, "Vỉ")
		self.assertEqual(rx.items[0].prescribed_qty, 1)

		# Manual invoice with mismatched 8 Viên fails with clear item & qty details
		bad_inv = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"currency": "VND",
				"conversion_rate": 1,
				"update_stock": 1,
				"set_warehouse": S_WH,
				"pharma_prescription": rx_name,
				"items": [{"item_code": SYNC_PAI_ITEM, "qty": 8, "uom": "Viên", "warehouse": S_WH}],
			}
		)
		with self.assertRaises(frappe.ValidationError) as ctx:
			bad_inv.insert(ignore_permissions=True)
		self.assertIn(SYNC_PAI_ITEM, str(ctx.exception))
		self.assertIn("10", str(ctx.exception))
		self.assertIn("8", str(ctx.exception))

		# Invoice created from scan uses Rx's 1 Vỉ and submits cleanly
		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]
		inv = frappe.get_doc("Sales Invoice", inv_name)
		self.assertEqual(inv.items[0].qty, 1)
		self.assertEqual(inv.items[0].uom, "Vỉ")
		inv.submit()
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")

	def test_invoice_draft_does_not_mark_invoiced_and_idempotent(self):
		baseline_count = get_portal_bootstrap()["kpis"]["ai_invoiced_count"]
		scan = self._make_verified_scan(qty=4)

		res1 = create_sales_invoice_from_scan(scan.name)
		inv_name = res1["sales_invoice"]
		self.assertEqual(res1["docstatus"], 0)
		self.assertEqual(res1["scan_status"], "Invoice Draft")
		self.assertEqual(frappe.db.get_value("Sales Invoice", inv_name, "docstatus"), 0)

		# Calling a second time must be idempotent (return same draft invoice)
		res2 = create_sales_invoice_from_scan(scan.name)
		self.assertEqual(res2["sales_invoice"], inv_name)

		# KPI must NOT count draft invoices
		self.assertEqual(get_portal_bootstrap()["kpis"]["ai_invoiced_count"], baseline_count)

	def test_submit_syncs_invoiced_and_cancel_resets_to_scanned(self):
		baseline_count = get_portal_bootstrap()["kpis"]["ai_invoiced_count"]
		scan = self._make_verified_scan(qty=3)
		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]

		inv = frappe.get_doc("Sales Invoice", inv_name)
		inv.submit()
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")
		self.assertEqual(get_portal_bootstrap()["kpis"]["ai_invoiced_count"], baseline_count + 1)

		inv.cancel()
		scan.reload()
		self.assertEqual(scan.scan_status, "Scanned")
		self.assertFalse(scan.sales_invoice)

	def test_unlink_draft_invoice_resets_scan_but_blocks_submitted(self):
		scan = self._make_verified_scan(qty=2)
		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]

		unlink_res = unlink_scan_draft_invoice(scan.name)
		self.assertEqual(unlink_res["scan_status"], "Scanned")
		self.assertIsNone(unlink_res["sales_invoice"])

		# Re-create draft, submit it, then unlink must fail
		inv_name_2 = create_sales_invoice_from_scan(scan.name)["sales_invoice"]
		frappe.get_doc("Sales Invoice", inv_name_2).submit()
		with self.assertRaises(frappe.ValidationError):
			unlink_scan_draft_invoice(scan.name)

		# Clean up draft from first creation
		frappe.delete_doc("Sales Invoice", inv_name, ignore_permissions=True)

	def test_auto_submit_scan_invoice_setting(self):
		settings = frappe.get_single("Pharmacy Settings")
		settings.auto_submit_scan_invoice = 1
		settings.save(ignore_permissions=True)

		scan = self._make_verified_scan(qty=2)
		res = create_sales_invoice_from_scan(scan.name)
		self.assertEqual(res["docstatus"], 1)
		self.assertEqual(res["scan_status"], "Invoiced")
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")
		self.assertEqual(frappe.db.get_value("Sales Invoice", res["sales_invoice"], "docstatus"), 1)
