"""Tests for AI Prescription Scan (AI-09, AI-02, AI-08).

Covers AI-01 (mock must never fall back to the first catalog item),
AI-06 (FEFO must use available stock, i.e. physical minus reserved),
AI-02 (matching uses a bounded DB search — no 200-item catalog dump
into the Gemini prompt, ambiguous matches return None) and AI-08
(Gemini runs in a background job with retry + rate limit, and a live-AI
failure marks the scan Failed instead of silently falling back to mock).

No test here calls the real Gemini API: `_call_gemini_vision` is patched
where a live call could happen, and the mock path is used by default.
Run with:
    bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai
"""

import datetime
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from pharma_supply_chain.api import prescription_ai as pai
from pharma_supply_chain.api.prescription_ai import (
	_call_gemini_vision,
	_check_scan_rate_limit,
	_find_fefo_batch,
	_get_gemini_settings,
	_get_reserved_qty,
	_match_unique,
	_mock_scan_result,
	_resolve_matched_item,
	_run_scan,
	_search_items,
	_validate_image_size,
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


def _row(
	code, name="", ingredient="", stock_uom="Viên", is_etc=0, strength="", disabled=None, is_stock_item=None
):
	return SimpleNamespace(
		item_code=code,
		item_name=name,
		pharma_active_ingredient=ingredient,
		stock_uom=stock_uom,
		pharma_is_prescription_drug=is_etc,
		pharma_strength=strength,
		disabled=disabled,
		is_stock_item=is_stock_item,
	)


class TestNormalizeItemRow(TestCase):
	"""AI-02: catalog rows are normalized before matching (row-shape bug)."""

	def test_dict_row_maps_name_to_item_code(self):
		row = pai._normalize_item_row(
			{"name": "PARA-500", "item_name": "Paracetamol 500mg", "pharma_is_prescription_drug": 0}
		)
		self.assertEqual(row.item_code, "PARA-500")
		self.assertEqual(row.item_name, "Paracetamol 500mg")

	def test_object_row_without_name_keeps_item_code(self):
		row = pai._normalize_item_row(_row("PARA-500", "Paracetamol 500mg"))
		self.assertEqual(row.item_code, "PARA-500")

	def test_disabled_row_is_not_sellable(self):
		self.assertFalse(pai._is_sellable_row(_row("BAD-1", disabled=1)))

	def test_non_stock_row_is_not_sellable(self):
		self.assertFalse(pai._is_sellable_row(_row("BAD-2", is_stock_item=0)))

	def test_row_with_missing_flags_is_sellable(self):
		self.assertTrue(pai._is_sellable_row(_row("PARA-500")))


class TestMatchUnique(TestCase):
	"""AI-02: _match_unique returns a row only for a unique match."""

	def test_returns_none_when_no_match(self):
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", return_value=[]),
		):
			self.assertIsNone(_match_unique("Paracetamol 500mg"))

	def test_returns_none_for_empty_term(self):
		self.assertIsNone(_match_unique(""))

	def test_matches_by_exact_code(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")
		with patch.object(pai.frappe.db, "get_value", return_value=row):
			self.assertEqual(_match_unique("PARA-500").item_code, "PARA-500")

	def test_matches_by_exact_item_name(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[row]),
		):
			self.assertEqual(_match_unique("Paracetamol 500mg").item_code, "PARA-500")

	def test_ambiguous_exact_name_returns_none(self):
		rows = [
			_row("PARA-A", "Paracetamol 500mg", "paracetamol"),
			_row("PARA-B", "Paracetamol 500mg", "paracetamol"),
		]
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=rows),
		):
			self.assertIsNone(_match_unique("Paracetamol 500mg"))

	def test_ambiguous_like_search_returns_none(self):
		rows = [
			_row("PARA-A", "Paracetamol 500mg", "paracetamol"),
			_row("PARA-B", "Paracetamol 500mg", "paracetamol"),
		]
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", return_value=rows),
		):
			self.assertIsNone(_match_unique("Paracetamol"))

	def test_exact_code_disabled_item_falls_through_to_none(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol", disabled=1)
		with (
			patch.object(pai.frappe.db, "get_value", return_value=row),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", return_value=[]),
		):
			self.assertIsNone(_match_unique("PARA-500"))

	def test_strips_etc_suffix_before_search(self):
		row = _row("AMOX-500", "Amoxicillin 500mg", "amoxicillin")

		def fake_search(term, limit=5):
			return [] if term.endswith("(ETC)") else [row]

		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", side_effect=fake_search),
		):
			self.assertEqual(_match_unique("Amoxicillin 500mg (ETC)").item_code, "AMOX-500")


class TestSearchItems(TestCase):
	"""AI-02: _search_items queries the DB with a bounded LIKE search."""

	def test_uses_like_filters_with_limit(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")
		with patch.object(pai.frappe, "get_all", return_value=[row]) as mock_get_all:
			found = _search_items("Paracetamol")
		self.assertEqual([r.item_code for r in found], ["PARA-500"])
		# One single-field LIKE query per searchable field, merged in Python
		# (no or_filters) — each bounded to the same limit.
		self.assertEqual(mock_get_all.call_count, 3)
		seen_fields = []
		for _args, kwargs in mock_get_all.call_args_list:
			self.assertEqual(kwargs["limit"], 5)
			self.assertEqual(kwargs["order_by"], "name")
			filters = kwargs["filters"]
			self.assertEqual(len(filters), 1)
			field, (op, like) = next(iter(filters.items()))
			seen_fields.append(field)
			self.assertEqual(op, "like")
			self.assertEqual(like, "%Paracetamol%")
		self.assertEqual(seen_fields, ["item_name", "pharma_active_ingredient", "name"])

	def test_merges_and_dedupes_across_fields(self):
		def fake_get_all(doctype, **kwargs):
			field = next(iter(kwargs["filters"]))
			if field == "item_name":
				return [_row("PARA-500", "Paracetamol 500mg", "paracetamol")]
			if field == "pharma_active_ingredient":
				return [
					_row("PARA-500", "Paracetamol 500mg", "paracetamol"),
					_row("PARA-900", "Paracetamol 900mg", "paracetamol"),
				]
			return [_row("PARA-900", "Paracetamol 900mg", "paracetamol")]

		with patch.object(pai.frappe, "get_all", side_effect=fake_get_all):
			found = _search_items("Paracetamol")
		self.assertEqual([r.item_code for r in found], ["PARA-500", "PARA-900"])

	def test_excludes_disabled_and_non_stock_rows(self):
		rows = [
			_row("BAD-1", "Paracetamol 500mg", "paracetamol", disabled=1),
			_row("BAD-2", "Paracetamol 500mg", "paracetamol", is_stock_item=0),
		]
		with patch.object(pai.frappe, "get_all", return_value=rows):
			self.assertEqual(_search_items("Paracetamol"), [])

	def test_escapes_like_wildcards(self):
		with patch.object(pai.frappe, "get_all", return_value=[]) as mock_get_all:
			_search_items("100%_x")
		like = mock_get_all.call_args_list[0].kwargs["filters"]["item_name"][1]
		self.assertEqual(like, "%100\\%\\_x%")

	def test_empty_term_does_not_query(self):
		with patch.object(pai.frappe, "get_all") as mock_get_all:
			self.assertEqual(_search_items("  "), [])
		mock_get_all.assert_not_called()


class TestResolveMatchedItem(TestCase):
	"""AI-02: _resolve_matched_item trusts a real code, else searches by name."""

	def test_resolves_by_explicit_code(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")
		with patch.object(pai, "_match_unique", return_value=row):
			self.assertEqual(
				_resolve_matched_item(
					{"matched_item": "PARA-500", "extracted_drug_name": "Paracetamol 500mg"}
				),
				"PARA-500",
			)

	def test_falls_back_to_name_when_code_unknown(self):
		calls = []

		def fake_match(term):
			calls.append(term)
			return _row("PARA-500", "Paracetamol 500mg", "paracetamol") if "Paracetamol" in term else None

		with patch.object(pai, "_match_unique", side_effect=fake_match):
			self.assertEqual(
				_resolve_matched_item({"matched_item": "BOGUS", "extracted_drug_name": "Paracetamol 500mg"}),
				"PARA-500",
			)
		self.assertIn("BOGUS", calls)

	def test_returns_blank_when_unmatched(self):
		with patch.object(pai, "_match_unique", return_value=None):
			self.assertEqual(
				_resolve_matched_item({"matched_item": "", "extracted_drug_name": "Unknown Drug XYZ"}),
				"",
			)


class TestMockScanResult(TestCase):
	"""AI-02: the mock returns raw OCR rows; matching happens server-side."""

	def test_mock_returns_raw_rows_without_matching(self):
		result = _mock_scan_result()
		self.assertEqual(len(result["items"]), 3)
		for item in result["items"]:
			self.assertEqual(item["matched_item"], "")

	def test_mock_rows_have_expected_drugs(self):
		result = _mock_scan_result()
		by_name = {i["extracted_drug_name"]: i for i in result["items"]}
		self.assertEqual(by_name["Paracetamol 500mg"]["qty"], 20)
		self.assertEqual(by_name["Ibuprofen 400mg"]["qty"], 10)
		self.assertEqual(by_name["Amoxicillin 500mg (ETC)"]["qty"], 20)
		self.assertTrue(result["raw_text"])
		self.assertTrue(result["interaction_warnings"])


GOOD_JSON = json.dumps(
	{
		"raw_text": "OCR text",
		"items": [{"extracted_drug_name": "Paracetamol 500mg", "qty": 20, "dosage_instruction": ""}],
		"interaction_warnings": [],
	}
)
# What Gemini actually returns: an envelope whose first candidate part
# holds the OCR JSON as text.
GOOD_ENVELOPE = {"candidates": [{"content": {"parts": [{"text": GOOD_JSON}]}}]}


class FakeResp:
	"""Minimal stand-in for requests.Response."""

	def __init__(self, status_code, body=None):
		self.status_code = status_code
		self._body = body

	def json(self):
		return self._body

	def raise_for_status(self):
		if self.status_code >= 400:
			raise requests.HTTPError(f"HTTP {self.status_code}")


SETTINGS = {"model": "gemini-2.5-flash", "timeout_seconds": 25, "max_retries": 3}


class TestCallGeminiVision(TestCase):
	"""AI-08: the Gemini call retries transient errors and never sends the catalog."""

	def test_prompt_has_no_catalog(self):
		resp = FakeResp(200, GOOD_ENVELOPE)
		with (
			patch.object(pai.requests, "post", return_value=resp) as mock_post,
			patch.object(pai.time, "sleep"),
		):
			result = _call_gemini_vision("k", b"img-bytes", "image/png", SETTINGS)
		args, kwargs = mock_post.call_args
		self.assertIn("gemini-2.5-flash", args[0])
		prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
		self.assertNotIn("Danh mục Item ERPNext", prompt)
		self.assertNotIn("PARA-500", prompt)
		self.assertNotIn("matched_item", prompt)
		self.assertEqual(result["items"][0]["extracted_drug_name"], "Paracetamol 500mg")

	def test_retries_on_429_then_success(self):
		responses = [FakeResp(429), FakeResp(200, GOOD_ENVELOPE)]
		with (
			patch.object(pai.requests, "post", side_effect=responses) as mock_post,
			patch.object(pai.time, "sleep") as mock_sleep,
		):
			result = _call_gemini_vision("k", b"img", "image/png", SETTINGS)
		self.assertEqual(mock_post.call_count, 2)
		mock_sleep.assert_called_once_with(1)
		self.assertIn("items", result)

	def test_retries_exhausted_raises(self):
		responses = [FakeResp(503), FakeResp(503), FakeResp(503)]
		with (
			patch.object(pai.requests, "post", side_effect=responses) as mock_post,
			patch.object(pai.time, "sleep"),
		):
			with self.assertRaises(requests.HTTPError):
				_call_gemini_vision("k", b"img", "image/png", SETTINGS)
		self.assertEqual(mock_post.call_count, 3)

	def test_no_retry_on_400(self):
		with (
			patch.object(pai.requests, "post", return_value=FakeResp(400)) as mock_post,
			patch.object(pai.time, "sleep") as mock_sleep,
		):
			with self.assertRaises(requests.HTTPError):
				_call_gemini_vision("k", b"img", "image/png", SETTINGS)
		self.assertEqual(mock_post.call_count, 1)
		mock_sleep.assert_not_called()


class TestGeminiSettings(TestCase):
	"""AI-08: Gemini settings come from site config/env, else defaults."""

	def test_defaults_when_unconfigured(self):
		with patch.dict(pai.os.environ, {}, clear=True):
			settings = _get_gemini_settings()
		self.assertEqual(settings["model"], "gemini-2.5-flash")
		self.assertEqual(settings["timeout_seconds"], 25)
		self.assertEqual(settings["max_image_mb"], 5)
		self.assertEqual(settings["max_retries"], 3)
		self.assertEqual(settings["scans_per_hour"], 30)

	def test_env_overrides(self):
		env = {
			"GEMINI_MODEL": "gemini-2.0-flash",
			"GEMINI_TIMEOUT_SECONDS": "10",
			"GEMINI_MAX_IMAGE_MB": "2",
			"GEMINI_MAX_RETRIES": "2",
			"GEMINI_SCANS_PER_HOUR": "5",
		}
		with patch.dict(pai.os.environ, env, clear=True):
			settings = _get_gemini_settings()
		self.assertEqual(settings["model"], "gemini-2.0-flash")
		self.assertEqual(settings["timeout_seconds"], 10)
		self.assertEqual(settings["max_image_mb"], 2)
		self.assertEqual(settings["max_retries"], 2)
		self.assertEqual(settings["scans_per_hour"], 5)

	def test_invalid_values_fall_back_to_defaults(self):
		with patch.dict(pai.os.environ, {"GEMINI_TIMEOUT_SECONDS": "not-a-number"}, clear=True):
			self.assertEqual(_get_gemini_settings()["timeout_seconds"], 25)


class TestValidateImageSize(TestCase):
	"""AI-08: oversized prescription images are rejected before upload."""

	def test_rejects_oversized_image(self):
		with self.assertRaises(ValueError):
			_validate_image_size(b"x" * (6 * 1024 * 1024), {"max_image_mb": 5})

	def test_accepts_small_image(self):
		_validate_image_size(b"x" * 100, {"max_image_mb": 5})


class FakeCache:
	"""Minimal stand-in for frappe.cache()."""

	def __init__(self):
		self.store = {}

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value


class TestScanRateLimit(TestCase):
	"""AI-08: the per-user scan quota blocks over-limit scans, never crashes."""

	def test_blocks_after_limit(self):
		cache = FakeCache()
		with (
			patch.object(pai, "_get_gemini_settings", return_value={"scans_per_hour": 2}),
			patch.object(pai.frappe, "cache", return_value=cache),
			patch.object(pai.frappe, "session", SimpleNamespace(user="test@example.com")),
		):
			_check_scan_rate_limit()
			_check_scan_rate_limit()
			with self.assertRaises(frappe.ValidationError):
				_check_scan_rate_limit()

	def test_cache_failure_does_not_block(self):
		with (
			patch.object(pai, "_get_gemini_settings", return_value={"scans_per_hour": 1}),
			patch.object(pai.frappe, "cache", side_effect=RuntimeError("redis down")),
			patch.object(pai.frappe, "session", SimpleNamespace(user="test@example.com")),
		):
			_check_scan_rate_limit()  # must not raise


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

		def fake_match(term):
			if "Ibuprofen" in term:
				return _row("IBU-400", "Ibuprofen 400mg", "ibuprofen")
			if "Amoxicillin" in term:
				return _row("AMOX-500", "Amoxicillin 500mg", "amoxicillin")
			return None

		with patch.object(pai, "_match_unique", side_effect=fake_match):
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

	def test_gemini_error_marks_scan_failed(self):
		"""AI-08: a live-AI failure marks the scan Failed, never silently mocks."""
		scan = self._make_scan()
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_load_image_bytes", return_value=(b"fake-bytes", "image/png")),
			patch.object(pai, "_call_gemini_vision", side_effect=RuntimeError("Gemini down")),
		):
			res = _run_scan(scan.name)
		self.assertEqual(res["scan_status"], "Failed")
		doc = frappe.get_doc("Prescription Scan", scan.name)
		self.assertEqual(doc.scan_status, "Failed")
		self.assertIn("Gemini down", doc.ai_scan_error)
		self.assertEqual(doc.ai_mode, "Gemini Failed")
		self.assertEqual(len(doc.items), 0)

	def test_scan_returns_processing_when_live_ai(self):
		"""AI-08: a live-AI scan returns immediately with Processing status."""
		scan = self._make_scan()
		enqueue = MagicMock()
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_load_image_bytes", return_value=(b"fake-bytes", "image/png")),
			patch.object(pai.frappe, "enqueue", enqueue),
		):
			res = scan_prescription(scan.name)
		self.assertEqual(res["scan_status"], "Processing")
		enqueue.assert_called_once()
		args, kwargs = enqueue.call_args
		self.assertIn("_run_scan", args[0])
		self.assertEqual(kwargs.get("queue"), "long")
		doc = frappe.get_doc("Prescription Scan", scan.name)
		self.assertEqual(doc.scan_status, "Processing")

	def test_catalog_size_does_not_affect_matching(self):
		"""AI-02: matching uses DB search, so catalog size does not matter."""
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		for i in range(25):
			code = f"ZZ-JUNK-{i:03d}"
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": f"Junk Drug {i:03d}",
						"item_group": ig,
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"pharma_active_ingredient": "junk",
					}
				).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", "ZZ-CET-500"):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": "ZZ-CET-500",
					"item_name": "Cetirizine 10mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"pharma_active_ingredient": "cetirizine",
				}
			).insert(ignore_permissions=True)
		row = _match_unique("Cetirizine 10mg")
		self.assertIsNotNone(row)
		self.assertEqual(row.item_code, "ZZ-CET-500")

	def test_create_invoice_blocked_when_unmatched_row(self):
		"""AI-01: no invoice while any scanned row is still unmatched."""
		scan = self._make_scan()

		def fake_match(term):
			if "Ibuprofen" in term:
				return _row("IBU-400", "Ibuprofen 400mg", "ibuprofen")
			if "Amoxicillin" in term:
				return _row("AMOX-500", "Amoxicillin 500mg", "amoxicillin")
			return None

		with patch.object(pai, "_match_unique", side_effect=fake_match):
			scan_prescription(scan.name)
		doc = frappe.get_doc("Prescription Scan", scan.name)
		doc.verified_by_pharmacist = 1
		doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)
