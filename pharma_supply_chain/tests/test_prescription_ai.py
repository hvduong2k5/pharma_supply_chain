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
from pharma_supply_chain.api.prescription_ai import (
	_find_fefo_batch,
	_get_reserved_qty,
	_match_catalog_item,
	_mock_scan_result,
	create_sales_invoice_from_scan,
	scan_prescription,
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
