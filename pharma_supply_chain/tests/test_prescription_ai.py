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
import threading
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.api import prescription_ai as pai
from pharma_supply_chain.api.portal import (
	create_prescription,
	create_prescription_scan,
	get_portal_bootstrap,
	get_prescription_history,
	pos_checkout,
	update_prescription_items,
	update_prescription_scan,
	verify_prescription,
)
from pharma_supply_chain.api.prescription_ai import (
	_call_gemini_vision,
	_check_scan_rate_limit,
	_find_fefo_batch,
	_find_match_candidates,
	_format_warning_html,
	_get_gemini_settings,
	_get_reserved_qty,
	_has_sufficient_strength_or_form,
	_load_image_bytes,
	_match_unique,
	_maybe_compress_image,
	_mock_scan_result,
	_resolve_matched_item,
	_run_scan,
	_sanitize_ai_error,
	_search_items,
	_validate_image_size,
	create_prescription_from_scan,
	create_sales_invoice_from_scan,
	get_match_candidates,
	unlink_scan_draft_invoice,
)
from pharma_supply_chain.api.prescription_ai import (
	_legacy_scan_prescription as scan_prescription,  # Historical projection/R1 regressions; R3 in test_ocr_review.
)
from pharma_supply_chain.intake import (
	detect_real_mime,
	safe_private_file_path,
	validate_and_read_private_prescription_file,
)
from pharma_supply_chain.setup import (
	EXPECTED_INVOICE_CUSTOM_FIELDS,
	EXPECTED_PHARMACY_SETTINGS_FIELDS,
	EXPECTED_PRESCRIPTION_GATE_FIELDS,
	EXPECTED_SCAN_INTAKE_FIELDS,
	EXPECTED_SCAN_ITEM_FIELDS,
	ensure_erpnext_prerequisites,
	install_custom_fields,
	run_pre_deploy_check,
)
from pharma_supply_chain.tests.intake_helpers import (
	create_test_file,
	make_jpeg_bytes,
	make_pdf_bytes,
	make_png_bytes,
)

COMPANY = "Test Prescription AI Co"
ABBR = "PAI"
S_WH = f"Sales - {ABBR}"
Q_WH = f"Quarantine - {ABBR}"
R_WH = f"Return - {ABBR}"
CUSTOMER = "ZZ91 Prescription AI Customer"


def _default_item_group():
	return frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"


def _ensure_item_forced(
	code,
	*,
	item_name,
	ingredient="",
	is_etc=0,
	stock_uom="Viên",
	has_batch_no=0,
	has_serial_no=0,
	has_expiry_date=0,
	shelf_life_in_days=0,
	create_new_batch=0,
	uoms=None,
):
	"""Insert an Item, or force an existing one back to the expected state (#52).

	Fixtures must not depend on whatever a previous run or demo data left
	behind (wrong item name/ETC flag, disabled item, missing batch flags,
	...), so pre-existing rows are reset field-by-field. Scalar fields go
	through ``db.set_value`` so resetting batch/serial flags cannot trip
	Item validation against historical transactions; the UOM table, when
	given, is synced through the document instead.
	"""
	values = {
		"item_name": item_name,
		"item_group": _default_item_group(),
		"stock_uom": stock_uom,
		"is_stock_item": 1,
		"disabled": 0,
		"has_batch_no": has_batch_no,
		"has_serial_no": has_serial_no,
		"has_expiry_date": has_expiry_date,
		"shelf_life_in_days": shelf_life_in_days,
		"pharma_active_ingredient": ingredient,
		"pharma_is_prescription_drug": is_etc,
	}
	if has_batch_no:
		values["create_new_batch"] = create_new_batch

	if not frappe.db.exists("Item", code):
		doc_values = dict(values)
		if uoms:
			doc_values["uoms"] = uoms
		frappe.get_doc({"doctype": "Item", "item_code": code, **doc_values}).insert(ignore_permissions=True)
		return

	frappe.db.set_value("Item", code, values, update_modified=False)
	if uoms is not None:
		doc = frappe.get_doc("Item", code)
		doc.uoms = uoms
		doc.save(ignore_permissions=True)


def _ensure_warehouse_forced(full_name, warehouse_name, restricted):
	"""Insert a warehouse, or force its sale-restriction flag (#52)."""
	if not frappe.db.exists("Warehouse", full_name):
		parent_wh = f"All Warehouses - {ABBR}"
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": warehouse_name,
				"company": COMPANY,
				"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
				"pharma_is_restricted_for_sale": restricted,
			}
		).insert(ignore_permissions=True)
		return
	frappe.db.set_value(
		"Warehouse", full_name, "pharma_is_restricted_for_sale", restricted, update_modified=False
	)


def _force_pharmacy_settings(**overrides):
	"""Pin Pharmacy Settings to known values, ignoring leftovers from other tests (#52)."""
	values = {
		"quarantine_warehouse": Q_WH,
		"sales_warehouse": S_WH,
		"return_warehouse": R_WH,
		"expiry_alert_days": 90,
		"enforce_verifier_segregation": 0,
		"allow_pharmacist_sales_return": 0,
		"auto_submit_scan_invoice": 0,
		"enable_ai_scan": 1,
	}
	values.update(overrides)
	settings = frappe.get_single("Pharmacy Settings")
	for fieldname, value in values.items():
		setattr(settings, fieldname, value)
	settings.save(ignore_permissions=True)
	return settings


def _row(
	code,
	name="",
	ingredient="",
	stock_uom="Viên",
	is_etc=0,
	strength="",
	dosage_form="",
	disabled=None,
	is_stock_item=None,
):
	return SimpleNamespace(
		item_code=code,
		item_name=name,
		pharma_active_ingredient=ingredient,
		stock_uom=stock_uom,
		pharma_is_prescription_drug=is_etc,
		pharma_strength=strength,
		pharma_dosage_form=dosage_form,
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
		with (
			patch.object(pai.frappe.db, "get_value", return_value=row),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", return_value=[]),
		):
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

	def test_strips_etc_suffix_before_exact_name_match(self):
		row = _row("AMOX-500", "Amoxicillin 500mg", "amoxicillin", strength="500mg")

		def fake_get_all(doctype, **kwargs):
			name_filter = kwargs.get("filters", {}).get("item_name", "")
			return [row] if name_filter == "Amoxicillin 500mg" else []

		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=fake_get_all),
		):
			self.assertEqual(_match_unique("Amoxicillin 500mg (ETC)").item_code, "AMOX-500")

	def test_blocks_weak_unique_like_hit_even_when_only_one_candidate(self):
		"""AI-R1.5 (#73): a single LIKE hit must NEVER auto-assign a drug."""
		only_candidate = _row(
			"PARA-500", "Paracetamol 500mg Tablet", "Paracetamol", strength="500mg", dosage_form="Tablet"
		)
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[]),
			patch.object(pai, "_search_items", return_value=[only_candidate]),
		):
			self.assertIsNone(_match_unique("Paracetamol"))
			self.assertIsNone(_match_unique("Para"))
			self.assertIsNone(_match_unique("Paracetamol 500mg"))
			cands = _find_match_candidates("Paracetamol")
			self.assertEqual([c["item_code"] for c in cands], ["PARA-500"])

	def test_blocks_missing_strength_form_or_conflicting_strength_on_exact_name(self):
		"""AI-R1.5 (#73): exact item_name without strength/form or with conflicting strength stays unmatched."""
		no_strength_row = _row("PARA-GENERIC", "Paracetamol", "Paracetamol", strength="500mg")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[no_strength_row]),
		):
			self.assertIsNone(_match_unique("Paracetamol"))

		form_only_row = _row("AMOX-CAP", "Amoxicillin Capsule", "Amoxicillin", strength="500mg")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[form_only_row]),
		):
			self.assertIsNone(_match_unique("Amoxicillin Capsule"))

		wrong_strength_row = _row("PARA-650", "Paracetamol 500mg", "Paracetamol", strength="650mg")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", return_value=[wrong_strength_row]),
		):
			self.assertIsNone(_match_unique("Paracetamol 500mg"))

		weak_code_row = _row("Amoxicillin", "Amoxicillin", "Amoxicillin", strength="500mg")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=weak_code_row),
			patch.object(pai.frappe, "get_all", return_value=[weak_code_row]),
		):
			self.assertIsNone(_match_unique("Amoxicillin"))

		self.assertFalse(_has_sufficient_strength_or_form("Paracetamol"))
		self.assertTrue(_has_sufficient_strength_or_form("Paracetamol 500mg"))
		self.assertTrue(_has_sufficient_strength_or_form("Nước muối 0,9% 500ml"))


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
		# AI-R1.3 (#54): Mock must never fabricate clinical interaction warnings.
		self.assertEqual(result["interaction_warnings"], [])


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
		self.assertNotIn("?key=", args[0])
		self.assertEqual(kwargs["headers"].get("x-goog-api-key"), "k")
		prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
		self.assertNotIn("Danh mục Item ERPNext", prompt)
		self.assertNotIn("PARA-500", prompt)
		self.assertNotIn("matched_item", prompt)
		self.assertNotIn("interaction_warnings", prompt)
		self.assertEqual(result["items"][0]["extracted_drug_name"], "Paracetamol 500mg")

	def test_api_key_sent_via_header_never_in_url(self):
		"""AI-R1.7 (#75): Gemini API key must be sent in x-goog-api-key header, never URL query string."""
		secret_key = "AIzaSySecretKey1234567890abcdef"
		resp = FakeResp(200, GOOD_ENVELOPE)
		with (
			patch.object(pai.requests, "post", return_value=resp) as mock_post,
			patch.object(pai.time, "sleep"),
		):
			_call_gemini_vision(secret_key, b"img-bytes", "image/png", SETTINGS)
		args, kwargs = mock_post.call_args
		self.assertNotIn(secret_key, args[0])
		self.assertNotIn("key=", args[0].lower())
		self.assertEqual(kwargs["headers"]["x-goog-api-key"], secret_key)

	def test_sanitize_ai_error_redacts_keys_urls_headers_base64_and_patient_pii(self):
		"""AI-R1.7 (#75): Error sanitizer strips credentials, image data, and patient PII."""
		secret = "AIzaSyTestSecret9999888877776666"
		b64_blob = "A" * 160
		raw_exc = RuntimeError(
			f"HTTP 500 for https://generativelanguage.googleapis.com/v1beta?key={secret} "
			f"x-goog-api-key: {secret} Authorization: Bearer tok12345 "
			f"patient=Nguyen Van Bi Mat data={b64_blob}"
		)
		fake_doc = frappe._dict({"patient_name": "Nguyen Van Bi Mat", "customer": "CUST-SECRET"})
		cleaned = _sanitize_ai_error(raw_exc, api_key=secret, doc=fake_doc)
		self.assertNotIn(secret, cleaned)
		self.assertNotIn("tok12345", cleaned)
		self.assertNotIn("Nguyen Van Bi Mat", cleaned)
		self.assertNotIn(b64_blob, cleaned)
		self.assertIn("[REDACTED_KEY]", cleaned)
		self.assertIn("[REDACTED_PATIENT]", cleaned)
		self.assertIn("[REDACTED_DATA]", cleaned)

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

	def test_strips_unsolicited_interaction_warnings_from_gemini_response(self):
		"""AI-R1.4 (#72): unsolicited model interaction_warnings are dropped at the boundary."""
		noisy_json = json.dumps(
			{
				"raw_text": "1. Paracetamol 500mg x 10",
				"items": [{"extracted_drug_name": "Paracetamol 500mg", "qty": 10, "dosage_instruction": ""}],
				"interaction_warnings": ["FABRICATED CRITICAL INTERACTION"],
			}
		)
		resp = FakeResp(200, {"candidates": [{"content": {"parts": [{"text": noisy_json}]}}]})
		with (
			patch.object(pai.requests, "post", return_value=resp),
			patch.object(pai.time, "sleep"),
		):
			result = _call_gemini_vision("k", b"img-bytes", "image/png", SETTINGS)
		self.assertNotIn("interaction_warnings", result)

	def test_format_warning_html_always_shows_not_assessed_never_claims_safety(self):
		"""AI-R1.4 (#72): empty operational notices still display Not Assessed, never claim safety."""
		html = _format_warning_html([], [])
		self.assertNotIn("Not Assessed", html)
		self.assertNotIn("AI/mock", html)
		self.assertIn("Không có cảnh báo không đồng nghĩa với an toàn", html)
		self.assertIn("Chưa được đánh giá", html)
		self.assertNotIn("Không ghi nhận cảnh báo tương tác nghiêm trọng", html)
		self.assertNotIn("Đánh giá lâm sàng AI", html)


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
		self.assertEqual(settings["cost_per_scan_usd"], 0.0)

	def test_env_overrides(self):
		env = {
			"GEMINI_MODEL": "gemini-2.0-flash",
			"GEMINI_TIMEOUT_SECONDS": "10",
			"GEMINI_MAX_IMAGE_MB": "2",
			"GEMINI_MAX_RETRIES": "2",
			"GEMINI_SCANS_PER_HOUR": "5",
			"GEMINI_COST_PER_SCAN_USD": "0.25",
		}
		with patch.dict(pai.os.environ, env, clear=True):
			settings = _get_gemini_settings()
		self.assertEqual(settings["model"], "gemini-2.0-flash")
		self.assertEqual(settings["timeout_seconds"], 10)
		self.assertEqual(settings["max_image_mb"], 2)
		self.assertEqual(settings["max_retries"], 2)
		self.assertEqual(settings["scans_per_hour"], 5)
		self.assertEqual(settings["cost_per_scan_usd"], 0.25)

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


class TestPreDeployCheck(TestCase):
	"""AI-R1.1 (#52): after migrate, scan statuses and settings fields must exist."""

	SETTINGS_FIELDS = EXPECTED_PHARMACY_SETTINGS_FIELDS
	SCAN_INTAKE_FIELDS = EXPECTED_SCAN_INTAKE_FIELDS
	ITEM_CUSTOM_FIELDS = (
		"pharma_active_ingredient",
		"pharma_strength",
		"pharma_dosage_form",
		"pharma_registration_number",
		"pharma_storage_condition",
		"pharma_manufacturer_name",
		"pharma_is_prescription_drug",
	)

	def test_scan_status_options_include_processing_and_failed(self):
		options = [
			opt.strip()
			for opt in frappe.get_meta("Prescription Scan").get_field("scan_status").options.splitlines()
			if opt.strip()
		]
		self.assertIn("Processing", options)
		self.assertIn("Failed", options)

	def test_pharmacy_settings_has_expected_fields(self):
		meta = frappe.get_meta("Pharmacy Settings")
		for fieldname in self.SETTINGS_FIELDS:
			self.assertTrue(meta.has_field(fieldname), fieldname)

	def test_run_pre_deploy_check_passes_on_migrated_site(self):
		result = run_pre_deploy_check()
		self.assertIn("Processing", result["scan_status_options"])
		self.assertIn("Failed", result["scan_status_options"])
		self.assertEqual(set(result["pharmacy_settings_fields"]), set(self.SETTINGS_FIELDS))
		self.assertEqual(set(result["item_custom_fields"]), set(self.ITEM_CUSTOM_FIELDS))

	def test_run_pre_deploy_check_throws_when_a_field_is_missing(self):
		class FakeMeta:
			def __init__(self, fields=(), scan_options=""):
				self._fields = set(fields)
				self._scan_options = scan_options

			def has_field(self, fieldname):
				return fieldname in self._fields

			def get_field(self, fieldname):
				return SimpleNamespace(options=self._scan_options)

		def fake_get_meta(doctype):
			if doctype == "Prescription Scan":
				return FakeMeta(
					fields=self.SCAN_INTAKE_FIELDS,
					scan_options="Pending\nProcessing\nScanned\nFailed\nInvoice Draft\nInvoiced\nCancelled",
				)
			if doctype == "Prescription Scan Item":
				return FakeMeta(fields=EXPECTED_SCAN_ITEM_FIELDS)
			if doctype == "Prescription":
				return FakeMeta(fields=EXPECTED_PRESCRIPTION_GATE_FIELDS)
			if doctype in ("Sales Invoice", "POS Invoice"):
				return FakeMeta(fields=EXPECTED_INVOICE_CUSTOM_FIELDS)
			if doctype == "Pharmacy Settings":
				# Missing every field except the quarantine warehouse.
				return FakeMeta(fields=("quarantine_warehouse",))
			return FakeMeta(fields=self.ITEM_CUSTOM_FIELDS)

		with (
			patch.object(frappe, "get_meta", side_effect=fake_get_meta),
			patch.object(frappe.db, "exists", return_value=1),
		):
			with self.assertRaises(frappe.ValidationError) as ctx:
				run_pre_deploy_check()
		self.assertIn("auto_submit_scan_invoice", str(ctx.exception))
		self.assertIn("bench migrate", str(ctx.exception))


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

		for code, name, ingredient, is_etc in (
			("PARA-500", "Paracetamol 500mg", "paracetamol", 0),
			("IBU-400", "Ibuprofen 400mg", "ibuprofen", 0),
			("AMOX-500", "Amoxicillin 500mg", "amoxicillin", 1),
		):
			_ensure_item_forced(
				code,
				item_name=name,
				ingredient=ingredient,
				is_etc=is_etc,
				has_batch_no=1,
				create_new_batch=1,
				has_expiry_date=1,
				shelf_life_in_days=730,
			)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_fixture_forces_item_and_settings_back_to_expected_state(self):
		"""#52: polluted pre-existing Item/Settings are reset by the fixture helpers."""
		frappe.db.set_value(
			"Item",
			"PARA-500",
			{
				"item_name": "Polluted Name",
				"pharma_active_ingredient": "wrong-ingredient",
				"pharma_is_prescription_drug": 1,
				"disabled": 1,
				"is_stock_item": 0,
			},
			update_modified=False,
		)
		_ensure_item_forced(
			"PARA-500",
			item_name="Paracetamol 500mg",
			ingredient="paracetamol",
			is_etc=0,
			has_batch_no=1,
			create_new_batch=1,
			has_expiry_date=1,
			shelf_life_in_days=730,
		)
		row = frappe.db.get_value(
			"Item",
			"PARA-500",
			[
				"item_name",
				"pharma_active_ingredient",
				"pharma_is_prescription_drug",
				"disabled",
				"is_stock_item",
			],
			as_dict=True,
		)
		self.assertEqual(row["item_name"], "Paracetamol 500mg")
		self.assertEqual(row["pharma_active_ingredient"], "paracetamol")
		self.assertEqual(row["pharma_is_prescription_drug"], 0)
		self.assertEqual(row["disabled"], 0)
		self.assertEqual(row["is_stock_item"], 1)

		settings = frappe.get_single("Pharmacy Settings")
		settings.auto_submit_scan_invoice = 1
		settings.enforce_verifier_segregation = 1
		settings.save(ignore_permissions=True)
		_force_pharmacy_settings()
		settings.reload()
		self.assertEqual(settings.quarantine_warehouse, Q_WH)
		self.assertEqual(settings.sales_warehouse, S_WH)
		self.assertEqual(settings.return_warehouse, R_WH)
		self.assertEqual(settings.auto_submit_scan_invoice, 0)
		self.assertEqual(settings.enforce_verifier_segregation, 0)

	def _make_scan(self):
		fdoc = create_test_file()
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Test Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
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
		# #52: patch the matcher (like the sibling tests below) so the result
		# does not depend on the site catalog containing other items with the
		# same generic name (e.g. several "Amoxicillin 500mg" rows), which
		# would make the real name search ambiguous.
		scan = self._make_scan()

		def fake_match(term):
			if "Ibuprofen" in term:
				return _row("IBU-400", "Ibuprofen 400mg", "ibuprofen")
			if "Amoxicillin" in term:
				return _row("AMOX-500", "Amoxicillin 500mg", "amoxicillin", is_etc=1)
			return _row("PARA-500", "Paracetamol 500mg", "paracetamol")

		with patch.object(pai, "_match_unique", side_effect=fake_match):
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
		"""AI-02: matching uses DB search, so catalog size does not matter.

		#52: the searched item uses a synthetic unique name ("ZZQA ...")
		so a real catalog row with the same generic name ("Cetirizine
		10mg") cannot make the exact-name search ambiguous.
		"""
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
		_ensure_item_forced("ZZ-CET-500", item_name="ZZQA Cetirizine 10mg", ingredient="zzqa-cetirizine")
		row = _match_unique("ZZQA Cetirizine 10mg")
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

		_ensure_item_forced(
			SYNC_PAI_ITEM,
			item_name="PAI Sync Paracetamol 500mg",
			ingredient="paracetamol",
			is_etc=0,
			uoms=[
				{"uom": "Viên", "conversion_factor": 1},
				{"uom": "Vỉ", "conversion_factor": 10},
			],
		)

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
		_force_pharmacy_settings()

	def tearDown(self):
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		super().tearDown()

	def _make_verified_scan(self, qty=10, uom="Viên"):
		fdoc = create_test_file()
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Sync Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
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

	def test_portal_explicit_draft_overrides_auto_submit_setting(self):
		frappe.db.set_single_value("Pharmacy Settings", "auto_submit_scan_invoice", 1)
		scan = self._make_verified_scan(qty=1)
		result = create_sales_invoice_from_scan(scan.name, submit=0)
		self.assertEqual(result["docstatus"], 0)
		inv = frappe.get_doc("Sales Invoice", result["sales_invoice"])
		self.assertEqual(inv.docstatus, 0)
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoice Draft")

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

		# Simulate stale/drifted qty on scan child row (12 vs Rx 10):
		# AI-R1.3 (#54): Rx dispensing less than scanned qty requires an explicit partial-sale reason.
		scan.reload()
		frappe.db.set_value("Prescription Scan Item", scan.items[0].name, "qty", 12)

		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

		inv_res = create_sales_invoice_from_scan(
			scan.name, partial_sale_reason="Khách chỉ lấy 10 viên theo đơn dược sĩ xác nhận"
		)
		inv = frappe.get_doc("Sales Invoice", inv_res["sales_invoice"])
		self.assertEqual(inv.items[0].qty, 10)
		self.assertEqual(inv.pharma_partial_sale_reason, "Khách chỉ lấy 10 viên theo đơn dược sĩ xác nhận")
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
		# Auto-submit must have a real sales price; zero-price drafts are reviewed in Portal.
		frappe.db.set_single_value("Selling Settings", "selling_price_list", "Standard Selling")
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": SYNC_PAI_ITEM,
				"price_list": "Standard Selling",
				"currency": "VND",
				"price_list_rate": 2000,
			}
		).insert(ignore_permissions=True)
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


SER_BATCH_ONLY_ITEM = "PAI-BATCH-ONLY"
SER_ONLY_ITEM = "PAI-SER-ONLY"
SER_BATCH_ITEM = "PAI-BATCH-SER"


class TestAIScanSerialItems(IntegrationTestCase):
	"""AI-05: Serial No and Batch+Serial item suggestions, validations, and invoice submission."""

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

		for code, name, has_batch, has_serial in (
			(SER_BATCH_ONLY_ITEM, "PAI Batch Only Drug", 1, 0),
			(SER_ONLY_ITEM, "PAI Serial Only Device", 0, 1),
			(SER_BATCH_ITEM, "PAI Batch+Serial Pump", 1, 1),
		):
			_ensure_item_forced(
				code,
				item_name=name,
				has_batch_no=has_batch,
				create_new_batch=0,
				has_serial_no=has_serial,
				has_expiry_date=has_batch,
				shelf_life_in_days=365 if has_batch else 0,
			)

		cls.batch_only_id = "PAI-LOT-BO-01"
		cls.batch_ser_id = "PAI-LOT-BS-01"
		for b_id, b_item in (
			(cls.batch_only_id, SER_BATCH_ONLY_ITEM),
			(cls.batch_ser_id, SER_BATCH_ITEM),
		):
			if not frappe.db.exists("Batch", b_id):
				frappe.get_doc(
					{
						"doctype": "Batch",
						"batch_id": b_id,
						"item": b_item,
						"expiry_date": add_days(today(), 180),
					}
				).insert(ignore_permissions=True)
				frappe.db.set_value("Batch", b_id, "pharma_quality_status", "Released")

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": SER_BATCH_ONLY_ITEM,
						"t_warehouse": S_WH,
						"qty": 10,
						"uom": "Viên",
						"basic_rate": 1000,
						"batch_no": cls.batch_only_id,
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": SER_ONLY_ITEM,
						"t_warehouse": S_WH,
						"qty": 2,
						"uom": "Viên",
						"basic_rate": 50000,
						"serial_no": "PAI-SN-01\nPAI-SN-02",
						"use_serial_batch_fields": 1,
					},
					{
						"item_code": SER_BATCH_ITEM,
						"t_warehouse": S_WH,
						"qty": 2,
						"uom": "Viên",
						"basic_rate": 80000,
						"batch_no": cls.batch_ser_id,
						"serial_no": "PAI-BSN-01\nPAI-BSN-02",
						"use_serial_batch_fields": 1,
					},
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _make_scan_with_item(self, item_code, qty=1):
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Serial Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 0,
			}
		).insert(ignore_permissions=True)
		update_prescription_scan(
			name=scan.name,
			items=[{"extracted_drug_name": item_code, "matched_item": item_code, "qty": qty}],
		)
		scan.reload()
		scan.verified_by_pharmacist = 1
		scan.save(ignore_permissions=True)
		scan.reload()
		return scan

	def test_serial_only_scan_suggests_serials_and_submit_delivers(self):
		scan = self._make_scan_with_item(SER_ONLY_ITEM, qty=2)
		self.assertEqual(scan.items[0].serial_no.splitlines(), ["PAI-SN-01", "PAI-SN-02"])

		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]
		inv = frappe.get_doc("Sales Invoice", inv_name)
		inv.submit()

		for sn in ("PAI-SN-01", "PAI-SN-02"):
			self.assertEqual(frappe.db.get_value("Serial No", sn, "status"), "Delivered")

	def test_batch_and_serial_item_scan_and_submit(self):
		scan = self._make_scan_with_item(SER_BATCH_ITEM, qty=2)
		self.assertEqual(scan.items[0].suggested_batch, self.batch_ser_id)
		self.assertEqual(scan.items[0].serial_no.splitlines(), ["PAI-BSN-01", "PAI-BSN-02"])

		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]
		inv = frappe.get_doc("Sales Invoice", inv_name)
		inv.submit()

		for sn in ("PAI-BSN-01", "PAI-BSN-02"):
			self.assertEqual(frappe.db.get_value("Serial No", sn, "status"), "Delivered")

	def test_batch_only_item_still_works_without_serial(self):
		scan = self._make_scan_with_item(SER_BATCH_ONLY_ITEM, qty=3)
		self.assertEqual(scan.items[0].suggested_batch, self.batch_only_id)
		self.assertFalse(scan.items[0].serial_no)

		inv_name = create_sales_invoice_from_scan(scan.name)["sales_invoice"]
		inv = frappe.get_doc("Sales Invoice", inv_name)
		inv.submit()
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")

	def test_serial_item_rejects_fractional_qty(self):
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Fractional Serial",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": 1,
				"items": [
					{
						"extracted_drug_name": SER_ONLY_ITEM,
						"matched_item": SER_ONLY_ITEM,
						"qty": 1.5,
					}
				],
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError):
			update_prescription_scan(
				name=scan.name,
				items=[{"matched_item": SER_ONLY_ITEM, "qty": 1.5}],
			)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

	def test_serial_item_insufficient_stock_raises_vietnamese_error(self):
		# Seed an independent item with only 1 active serial so other tests don't interfere
		limited_item = "PAI-SER-LIMITED"
		_ensure_item_forced(
			limited_item,
			item_name="PAI Limited Serial Device",
			has_batch_no=0,
			has_serial_no=1,
		)
		if not frappe.db.exists("Serial No", "PAI-LIM-01"):
			se = frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": "Material Receipt",
					"company": COMPANY,
					"items": [
						{
							"item_code": limited_item,
							"t_warehouse": S_WH,
							"qty": 1,
							"uom": "Viên",
							"basic_rate": 10000,
							"serial_no": "PAI-LIM-01",
							"use_serial_batch_fields": 1,
						}
					],
				}
			)
			se.insert(ignore_permissions=True)
			se.submit()

		scan = self._make_scan_with_item(limited_item, qty=5)
		with self.assertRaises(frappe.ValidationError) as ctx:
			create_sales_invoice_from_scan(scan.name)
		self.assertIn("Serial", str(ctx.exception))
		self.assertIn(limited_item, str(ctx.exception))


class TestPrivatePrescriptionIntake(IntegrationTestCase):
	"""AI-R1.2 (#53): Private file intake, consent, real MIME, bounded size, confinement, ownership."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		for email, first_name, roles in (
			("intake_sales_a@example.com", "Intake Sales A", ["Sales User"]),
			("intake_sales_b@example.com", "Intake Sales B", ["Sales User"]),
			("intake_pharm@example.com", "Intake Pharm", ["Sales User", "Pharma Pharmacist"]),
		):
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

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_accepts_valid_private_png_jpeg_and_pdf_with_audit_and_retention(self):
		cases = (
			("png", f"rx_ok_{frappe.generate_hash(length=6)}.png", make_png_bytes(), "image/png"),
			("jpg", f"rx_ok_{frappe.generate_hash(length=6)}.jpg", make_jpeg_bytes(), "image/jpeg"),
			("pdf", f"rx_ok_{frappe.generate_hash(length=6)}.pdf", make_pdf_bytes(), "application/pdf"),
		)
		for _label, fname, raw, expected_mime in cases:
			fdoc = create_test_file(filename=fname, content=raw, is_private=1)
			scan = frappe.get_doc(
				{
					"doctype": "Prescription Scan",
					"patient_name": f"Intake Valid {fname}",
					"prescription_image": fdoc.file_url,
					"consent_given": 1,
					"consent_note": "Patient agreed verbally at counter",
				}
			).insert(ignore_permissions=True)

			self.assertEqual(scan.source_file, fdoc.name)
			self.assertEqual(scan.source_file_mime, expected_mime)
			self.assertEqual(scan.source_file_size, len(raw))
			self.assertEqual(len(scan.source_file_sha256), 64)
			self.assertEqual(scan.source_file_owner, "Administrator")
			self.assertEqual(scan.consent_by, "Administrator")
			self.assertTrue(scan.consent_on)
			self.assertEqual(str(scan.retention_until), str(add_days(today(), 365)))

			# Unattached private file was bound to this scan for Frappe File RBAC
			bound = frappe.db.get_value(
				"File", fdoc.name, ["attached_to_doctype", "attached_to_name"], as_dict=True
			)
			self.assertEqual(bound.attached_to_doctype, "Prescription Scan")
			self.assertEqual(bound.attached_to_name, scan.name)

			loaded_bytes, loaded_mime = _load_image_bytes(
				scan.prescription_image, target_doctype="Prescription Scan", target_name=scan.name
			)
			self.assertEqual(loaded_bytes, raw)
			self.assertEqual(loaded_mime, expected_mime)

		# PDF passes through _maybe_compress_image untouched
		pdf_raw = make_pdf_bytes()
		out_bytes, out_mime = _maybe_compress_image(pdf_raw, "application/pdf")
		self.assertEqual(out_bytes, pdf_raw)
		self.assertEqual(out_mime, "application/pdf")

	def test_blocks_path_traversal_arbitrary_urls_and_symlink_escape(self):
		import os
		import tempfile

		bad_urls = (
			"",
			"   ",
			"https://evil.example.com/rx.png",
			"http://localhost/private/files/rx.png",
			"file:///etc/passwd.png",
			"data:image/png;base64,iVBORw0KGgo=",
			"/private/files/../../site_config.json",
			"/private/files/..%2fsite_config.json",
			"/private/files/..%5csite_config.json",
			"/private/files/sub/../../secret.png",
			"/private/files/rx.png?download=1",
			"/private/files/rx.png#frag",
			"/private/files/bad\\slash.png",
			"/private/files/null\x00byte.png",
		)
		for url in bad_urls:
			with self.assertRaises(frappe.ValidationError, msg=f"Should reject {url!r}"):
				safe_private_file_path(url)
			with self.assertRaises(frappe.ValidationError, msg=f"Scan should reject {url!r}"):
				frappe.get_doc(
					{
						"doctype": "Prescription Scan",
						"patient_name": "Traversal Test",
						"prescription_image": url,
						"consent_given": 1,
					}
				).insert(ignore_permissions=True)

		# Symlink inside private/files escaping outside site private/files must be blocked
		private_dir = frappe.get_site_path("private", "files")
		os.makedirs(private_dir, exist_ok=True)
		sym_name = f"rx_symlink_{frappe.generate_hash(length=6)}.png"
		sym_path = os.path.join(private_dir, sym_name)
		with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
			tmp.write(make_png_bytes())
			outside_target = tmp.name
		try:
			os.symlink(outside_target, sym_path)
			with self.assertRaises(frappe.ValidationError):
				safe_private_file_path(f"/private/files/{sym_name}")
		finally:
			if os.path.lexists(sym_path):
				os.unlink(sym_path)
			if os.path.exists(outside_target):
				os.unlink(outside_target)

	def test_blocks_public_file_and_unregistered_disk_file(self):
		import os

		# 1. Public /files/ upload is blocked on scan creation, portal API, and _load_image_bytes
		pub_file = create_test_file(
			filename=f"rx_pub_{frappe.generate_hash(length=6)}.png",
			content=make_png_bytes(),
			is_private=0,
		)
		self.assertTrue(pub_file.file_url.startswith("/files/"))
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Prescription Scan",
					"patient_name": "Public File Test",
					"prescription_image": pub_file.file_url,
					"consent_given": 1,
				}
			).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			create_prescription_scan(
				patient_name="Public Portal Test",
				prescription_image=pub_file.file_url,
				consent_given=1,
			)
		with self.assertRaises(frappe.ValidationError):
			_load_image_bytes(pub_file.file_url)

		# 2. File dropped directly into private/files with NO File DocType record is blocked
		private_dir = frappe.get_site_path("private", "files")
		os.makedirs(private_dir, exist_ok=True)
		orphan_name = f"rx_orphan_{frappe.generate_hash(length=6)}.png"
		orphan_path = os.path.join(private_dir, orphan_name)
		try:
			with open(orphan_path, "wb") as handle:
				handle.write(make_png_bytes())
			with self.assertRaises(frappe.ValidationError):
				validate_and_read_private_prescription_file(f"/private/files/{orphan_name}")
		finally:
			if os.path.exists(orphan_path):
				os.unlink(orphan_path)

	def test_blocks_spoofed_mime_and_unsupported_extensions(self):
		# Fake HTML renamed to .png
		fake_png = create_test_file(
			filename=f"rx_fake_{frappe.generate_hash(length=6)}.png",
			content=b"<html><body><script>alert(1)</script></body></html>",
			is_private=1,
		)
		with self.assertRaises(frappe.ValidationError):
			validate_and_read_private_prescription_file(fake_png.file_url)

		# Real PDF bytes disguised with .png extension (extension/MIME mismatch)
		pdf_as_png = create_test_file(
			filename=f"rx_disguised_{frappe.generate_hash(length=6)}.png",
			content=make_pdf_bytes(note=f"disguised-{frappe.generate_hash(length=6)}"),
			is_private=1,
		)
		self.assertTrue(pdf_as_png.file_url.endswith(".png"))
		with self.assertRaises(frappe.ValidationError):
			validate_and_read_private_prescription_file(pdf_as_png.file_url)

		# Real JPEG bytes disguised with .png extension (extension/MIME mismatch)
		jpg_as_png = create_test_file(
			filename=f"rx_jpg_as_png_{frappe.generate_hash(length=6)}.png",
			content=make_jpeg_bytes(width=11, height=13),
			is_private=1,
		)
		self.assertTrue(jpg_as_png.file_url.endswith(".png"))
		with self.assertRaises(frappe.ValidationError):
			validate_and_read_private_prescription_file(jpg_as_png.file_url)

		# Tampered .pdf on disk whose bytes are actually PNG -> blocked by real MIME check
		tampered_pdf = create_test_file(
			filename=f"rx_tampered_{frappe.generate_hash(length=6)}.pdf",
			content=make_pdf_bytes(note=f"tampered-{frappe.generate_hash(length=6)}"),
			is_private=1,
		)
		pdf_disk_path = safe_private_file_path(tampered_pdf.file_url)[0]
		with open(pdf_disk_path, "wb") as handle:
			handle.write(make_png_bytes(width=11, height=13))
		with self.assertRaises(frappe.ValidationError):
			validate_and_read_private_prescription_file(tampered_pdf.file_url)

		# Unsupported .txt extension
		txt_file = create_test_file(
			filename=f"rx_notes_{frappe.generate_hash(length=6)}.txt",
			content=b"Paracetamol 500mg x 10",
			is_private=1,
		)
		with self.assertRaises(frappe.ValidationError):
			validate_and_read_private_prescription_file(txt_file.file_url)

		self.assertIsNone(detect_real_mime(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"))

	def test_blocks_oversize_file_before_reading_and_via_bounded_read(self):
		fdoc = create_test_file(
			filename=f"rx_big_{frappe.generate_hash(length=6)}.png",
			content=make_png_bytes(width=64, height=64),
			is_private=1,
		)
		# Tiny limit (~10 bytes): os.path.getsize must reject BEFORE open() is ever called
		with patch("builtins.open", side_effect=AssertionError("Must check size before opening file")):
			with self.assertRaises(frappe.ValidationError):
				validate_and_read_private_prescription_file(
					fdoc.file_url,
					settings={"max_image_mb": 0.00001},
				)

		# TOCTOU defense: if os.path.getsize under-reports, bounded read(max_bytes + 1) still blocks
		with patch("pharma_supply_chain.intake.os.path.getsize", return_value=5):
			with self.assertRaises(frappe.ValidationError):
				validate_and_read_private_prescription_file(
					fdoc.file_url,
					settings={"max_image_mb": 0.00001},
				)

	def test_blocks_no_consent_and_no_file_scan_server_side(self):
		fdoc = create_test_file(filename=f"rx_noconsent_{frappe.generate_hash(length=6)}.png")

		# Missing consent on Desk/ORM insert
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Prescription Scan",
					"patient_name": "No Consent Patient",
					"prescription_image": fdoc.file_url,
					"consent_given": 0,
				}
			).insert(ignore_permissions=True)

		# Missing consent via Portal API
		with self.assertRaises(frappe.ValidationError):
			create_prescription_scan(
				patient_name="No Consent Portal",
				prescription_image=fdoc.file_url,
				consent_given=0,
			)

		# Missing file on Portal API
		with self.assertRaises(frappe.ValidationError):
			create_prescription_scan(
				patient_name="No File Portal",
				prescription_image="",
				consent_given=1,
			)

		# Even if DB is tampered to strip consent or file later, scan_prescription & _run_scan reject
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Tampered Scan Patient",
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		frappe.db.set_value("Prescription Scan", scan.name, "consent_given", 0)
		with self.assertRaises(frappe.ValidationError):
			scan_prescription(scan.name)
		with self.assertRaises(frappe.ValidationError):
			_run_scan(scan.name)

		frappe.db.set_value("Prescription Scan", scan.name, {"consent_given": 1, "prescription_image": ""})
		with self.assertRaises(frappe.ValidationError):
			scan_prescription(scan.name)
		with self.assertRaises(frappe.ValidationError):
			_run_scan(scan.name)

	def test_blocks_unauthorized_cross_user_and_cross_doc_private_file_reuse(self):
		# User A uploads a private file and creates Scan A
		frappe.set_user("intake_sales_a@example.com")
		file_a = create_test_file(
			filename=f"rx_owner_a_{frappe.generate_hash(length=6)}.png",
			owner="intake_sales_a@example.com",
		)
		scan_a = create_prescription_scan(
			patient_name="Owner A Patient",
			prescription_image=file_a.file_url,
			consent_given=1,
		)
		unattached_a = create_test_file(
			filename=f"rx_unattached_a_{frappe.generate_hash(length=6)}.png",
			owner="intake_sales_a@example.com",
		)

		# User B cannot hijack User A's attached file onto a new Scan B
		frappe.set_user("intake_sales_b@example.com")
		with self.assertRaises(frappe.PermissionError):
			create_prescription_scan(
				patient_name="Hijack Attached",
				prescription_image=file_a.file_url,
				consent_given=1,
			)

		# User B cannot hijack User A's unattached private file either
		with self.assertRaises(frappe.PermissionError):
			create_prescription_scan(
				patient_name="Hijack Unattached",
				prescription_image=unattached_a.file_url,
				consent_given=1,
			)

		# Legitimate handoff: Pharmacist (different user) CAN scan Scan A using Scan A's bound file
		frappe.set_user("intake_pharm@example.com")
		res = scan_prescription(scan_a["name"])
		self.assertEqual(res["scan_status"], "Scanned")


GATE_ETC_ITEM = "PAI-GATE-AMOX"
GATE_OTC_ITEM = "PAI-GATE-PARA"
GATE_PHARMACIST = "gate_pharmacist@example.com"
GATE_SALES_USER = "gate_sales_only@example.com"


class TestETCAndUnresolvedRowGates(IntegrationTestCase):
	"""AI-R1.3 (#54): Hard ETC gate, unresolved-row blocking, partial-sale audit, and Not Assessed interactions."""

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

		_ensure_item_forced(
			GATE_ETC_ITEM,
			item_name="PAI Gate Amoxicillin 500mg",
			ingredient="amoxicillin",
			is_etc=1,
			has_batch_no=0,
			has_serial_no=0,
		)
		_ensure_item_forced(
			GATE_OTC_ITEM,
			item_name="PAI Gate Paracetamol 500mg",
			ingredient="paracetamol",
			is_etc=0,
			has_batch_no=0,
			has_serial_no=0,
		)

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": GATE_ETC_ITEM,
						"t_warehouse": S_WH,
						"qty": 200,
						"uom": "Viên",
						"basic_rate": 2500,
					},
					{
						"item_code": GATE_OTC_ITEM,
						"t_warehouse": S_WH,
						"qty": 200,
						"uom": "Viên",
						"basic_rate": 1000,
					},
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

		for email, first_name, roles in (
			(GATE_PHARMACIST, "Gate Pharmacist", ["Sales User", "Pharma Pharmacist"]),
			(GATE_SALES_USER, "Gate Sales User", ["Sales User"]),
		):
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

		if not frappe.db.exists("POS Profile", "PAI Gate POS Profile"):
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
					"name": "PAI Gate POS Profile",
					"__newname": "PAI Gate POS Profile",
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

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()

	def tearDown(self):
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		super().tearDown()

	def _make_rx(self, items, *, status="Verified", attachment=None, consent_given=1):
		if attachment is None:
			attachment = create_test_file(owner=frappe.session.user or "Administrator").file_url
		return frappe.get_doc(
			{
				"doctype": "Prescription",
				"naming_series": "RX-.YYYY-.#####",
				"prescription_date": today(),
				"patient_name": "PAI Gate Patient",
				"customer": CUSTOMER,
				"attachment": attachment,
				"consent_given": consent_given,
				"status": status,
				"items": items,
			}
		).insert(ignore_permissions=True)

	def _make_scan(self, items, *, verified=1):
		fdoc = create_test_file(owner=frappe.session.user or "Administrator")
		return frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "PAI Gate Scan Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
				"scan_status": "Scanned",
				"verified_by_pharmacist": verified,
				"items": items,
			}
		).insert(ignore_permissions=True)

	def _make_desk_sales_invoice(self, items, *, prescription=None, update_stock=1, partial_reason=None):
		inv = frappe.get_doc(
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
				"update_stock": update_stock,
				"set_warehouse": S_WH,
				"pharma_prescription": prescription,
				"pharma_partial_sale_reason": partial_reason,
				"items": items,
			}
		)
		return inv

	def test_verified_prescription_blocks_missing_attachment_consent_or_segregation(self):
		# Missing private attachment -> blocked on direct Verified creation
		with self.assertRaises(frappe.ValidationError):
			self._make_rx(
				[{"item_code": GATE_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}],
				status="Verified",
				attachment="",
				consent_given=1,
			)

		# Missing consent -> blocked on direct Verified creation
		with self.assertRaises(frappe.ValidationError):
			self._make_rx(
				[{"item_code": GATE_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}],
				status="Verified",
				consent_given=0,
			)

		# Pending Verification without attachment/consent cannot transition to Verified via Portal or ORM
		pending = self._make_rx(
			[{"item_code": GATE_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}],
			status="Pending Verification",
			attachment="",
			consent_given=0,
		)
		with self.assertRaises(frappe.ValidationError):
			verify_prescription(pending.name)

		# Sales User cannot verify Prescription even when attachment & consent are valid
		valid_pending = self._make_rx(
			[{"item_code": GATE_ETC_ITEM, "prescribed_qty": 5, "uom": "Viên"}],
			status="Pending Verification",
		)
		frappe.set_user(GATE_SALES_USER)
		rx_doc = frappe.get_doc("Prescription", valid_pending.name)
		rx_doc.status = "Verified"
		with self.assertRaises(frappe.PermissionError):
			rx_doc.save(ignore_permissions=True)

		# Desk/ORM verifier segregation blocks self-verification of ETC Prescription
		frappe.set_user("Administrator")
		_force_pharmacy_settings(enforce_verifier_segregation=1)
		frappe.set_user(GATE_PHARMACIST)
		rx_file = create_test_file(owner=GATE_PHARMACIST)
		own_etc_rx = create_prescription(
			{
				"patient_name": "Desk Segregation Patient",
				"attachment": rx_file.file_url,
				"consent_given": 1,
				"items": [{"item_code": GATE_ETC_ITEM, "prescribed_qty": 4, "uom": "Viên"}],
			}
		)
		own_doc = frappe.get_doc("Prescription", own_etc_rx["name"])
		own_doc.status = "Verified"
		with self.assertRaises(frappe.PermissionError):
			own_doc.save()

	def test_desk_sales_invoice_and_pos_invoice_enforce_etc_gate_everywhere(self):
		# 1. Desk Sales Invoice (update_stock=1) with ETC item and NO prescription -> blocked
		si_no_rx = self._make_desk_sales_invoice(
			[{"item_code": GATE_ETC_ITEM, "qty": 2, "uom": "Viên", "rate": 3000, "warehouse": S_WH}],
			prescription=None,
			update_stock=1,
		)
		with self.assertRaises(frappe.ValidationError):
			si_no_rx.insert(ignore_permissions=True)

		# 2. Desk Sales Invoice (update_stock=0) with ETC item and NO prescription -> STILL blocked!
		si_no_stock = self._make_desk_sales_invoice(
			[{"item_code": GATE_ETC_ITEM, "qty": 2, "uom": "Viên", "rate": 3000, "warehouse": S_WH}],
			prescription=None,
			update_stock=0,
		)
		with self.assertRaises(frappe.ValidationError):
			si_no_stock.insert(ignore_permissions=True)

		# 3. Desk POS Invoice with ETC item and NO prescription -> blocked!
		if frappe.db.exists("DocType", "POS Invoice"):
			pos_inv = frappe.get_doc(
				{
					"doctype": "POS Invoice",
					"company": COMPANY,
					"customer": CUSTOMER,
					"pos_profile": "PAI Gate POS Profile",
					"currency": "VND",
					"conversion_rate": 1,
					"selling_price_list": "Standard Selling",
					"price_list_currency": "VND",
					"plc_conversion_rate": 1,
					"posting_date": today(),
					"due_date": today(),
					"update_stock": 1,
					"payments": [{"mode_of_payment": "Cash", "amount": 6000}],
					"items": [
						{
							"item_code": GATE_ETC_ITEM,
							"qty": 2,
							"uom": "Viên",
							"rate": 3000,
							"warehouse": S_WH,
						}
					],
				}
			)
			with self.assertRaises(frappe.ValidationError):
				pos_inv.insert(ignore_permissions=True)

		# 4. Tampered Verified Prescription (consent or attachment cleared in DB) -> blocked on invoice!
		tampered_rx = self._make_rx([{"item_code": GATE_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}])
		frappe.db.set_value("Prescription", tampered_rx.name, "consent_given", 0)
		si_bad_consent = self._make_desk_sales_invoice(
			[{"item_code": GATE_ETC_ITEM, "qty": 2, "uom": "Viên", "rate": 3000, "warehouse": S_WH}],
			prescription=tampered_rx.name,
		)
		with self.assertRaises(frappe.ValidationError):
			si_bad_consent.insert(ignore_permissions=True)

		frappe.db.set_value("Prescription", tampered_rx.name, {"consent_given": 1, "attachment": ""})
		si_bad_att = self._make_desk_sales_invoice(
			[{"item_code": GATE_ETC_ITEM, "qty": 2, "uom": "Viên", "rate": 3000, "warehouse": S_WH}],
			prescription=tampered_rx.name,
		)
		with self.assertRaises(frappe.ValidationError):
			si_bad_att.insert(ignore_permissions=True)

		# 5. Valid Verified Prescription (private attachment + consent + pharmacist verification) -> passes!
		valid_rx = self._make_rx([{"item_code": GATE_ETC_ITEM, "prescribed_qty": 2, "uom": "Viên"}])
		si_ok = self._make_desk_sales_invoice(
			[{"item_code": GATE_ETC_ITEM, "qty": 2, "uom": "Viên", "rate": 3000, "warehouse": S_WH}],
			prescription=valid_rx.name,
		)
		si_ok.insert(ignore_permissions=True)
		si_ok.submit()
		valid_rx.reload()
		self.assertEqual(valid_rx.status, "Dispensed")
		self.assertEqual(valid_rx.sales_invoice, si_ok.name)

	def test_create_prescription_from_scan_blocks_unresolved_row_and_never_skips_silently(self):
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 5,
					"uom": "Viên",
				},
				{
					"extracted_drug_name": "Unknown Foreign Drug XYZ",
					"matched_item": None,
					"qty": 2,
				},
			],
			verified=1,
		)
		self.assertEqual(scan.items[1].resolution_status, "Unresolved")

		with self.assertRaises(frappe.ValidationError) as ctx:
			create_prescription_from_scan(scan.name)
		self.assertIn("Unknown Foreign Drug XYZ", str(ctx.exception))
		scan.reload()
		self.assertFalse(scan.prescription)

		# Tampered scan without consent or attachment also cannot create Prescription
		clean_scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 5,
					"uom": "Viên",
				}
			],
			verified=1,
		)
		frappe.db.set_value("Prescription Scan", clean_scan.name, "prescription_image", "")
		with self.assertRaises(frappe.ValidationError):
			create_prescription_from_scan(clean_scan.name)

	def test_create_invoice_from_scan_blocks_unresolved_row_even_when_prescription_linked(self):
		# Create a valid scan and a linked Verified Prescription
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 4,
					"uom": "Viên",
				}
			],
			verified=1,
		)
		rx_name = create_prescription_from_scan(scan.name)["prescription"]
		self.assertTrue(rx_name)

		# Simulate an unresolved row remaining on the linked scan (previously bypassed because has_rx=True!)
		frappe.get_doc(
			{
				"doctype": "Prescription Scan Item",
				"parent": scan.name,
				"parenttype": "Prescription Scan",
				"parentfield": "items",
				"idx": 2,
				"extracted_drug_name": "Unresolved Mystery Tablet",
				"matched_item": None,
				"resolution_status": "Unresolved",
				"qty": 1,
			}
		).db_insert()

		with self.assertRaises(frappe.ValidationError) as ctx:
			create_sales_invoice_from_scan(scan.name)
		self.assertIn("Unresolved Mystery Tablet", str(ctx.exception))

	def test_linked_prescription_omitting_scan_row_requires_partial_reason_and_audits(self):
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 6,
					"uom": "Viên",
				},
				{
					"extracted_drug_name": "Paracetamol 500mg",
					"matched_item": GATE_OTC_ITEM,
					"qty": 10,
					"uom": "Viên",
				},
			],
			verified=1,
		)
		rx_name = create_prescription_from_scan(scan.name)["prescription"]

		# Edit Prescription to omit Paracetamol 500mg (keeps only Amoxicillin)
		update_prescription_items(
			rx_name,
			[{"item_code": GATE_ETC_ITEM, "prescribed_qty": 6, "uom": "Viên", "instructions": "Sau ăn"}],
		)

		# Without partial_sale_reason -> BLOCKED!
		with self.assertRaises(frappe.ValidationError) as ctx:
			create_sales_invoice_from_scan(scan.name)
		self.assertIn(GATE_OTC_ITEM, str(ctx.exception))

		# With explicit partial_sale_reason -> SUCCEEDS and writes audit comments on both docs!
		reason = "Khách đã có sẵn Paracetamol tại nhà, chỉ mua Amoxicillin theo đơn"
		res = create_sales_invoice_from_scan(scan.name, partial_sale_reason=reason)
		inv = frappe.get_doc("Sales Invoice", res["sales_invoice"])
		self.assertEqual(inv.pharma_partial_sale_reason, reason)
		self.assertEqual(len(inv.items), 1)
		self.assertEqual(inv.items[0].item_code, GATE_ETC_ITEM)

		rx = frappe.get_doc("Prescription", rx_name)
		self.assertEqual(rx.partial_dispense_reason, reason)
		scan.reload()
		self.assertEqual(scan.partial_sale_reason, reason)

		rx_history = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx_name))
		self.assertIn(reason, rx_history)
		scan_comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Prescription Scan", "reference_name": scan.name},
			pluck="content",
		)
		self.assertTrue(any(reason in (c or "") for c in scan_comments))

	def test_explicit_skipped_row_requires_reason_and_audits_partial_sale(self):
		# Skipped without reason saves as-is but is blocked at dispensing
		# conversion (selling_guard.assert_scan_ready_for_dispense).
		skip_scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 4,
					"uom": "Viên",
				},
				{
					"extracted_drug_name": "Imported Vitamin Z",
					"matched_item": None,
					"resolution_status": "Skipped",
					"resolution_reason": "   ",
					"qty": 1,
				},
			],
			verified=1,
		)
		with self.assertRaises(frappe.ValidationError) as error:
			create_prescription_from_scan(skip_scan.name)
		self.assertIn("bắt buộc có lý do", str(error.exception))

		# Skipped WITH explicit reason -> succeeds for both Rx and Invoice creation, with audit trail
		skip_reason = "Thuốc không kinh doanh tại quầy, khách tự mua ngoài"
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 4,
					"uom": "Viên",
				},
				{
					"extracted_drug_name": "Imported Vitamin Z",
					"matched_item": None,
					"resolution_status": "Skipped",
					"resolution_reason": skip_reason,
					"qty": 1,
				},
			],
			verified=1,
		)
		rx_name = create_prescription_from_scan(scan.name)["prescription"]
		rx = frappe.get_doc("Prescription", rx_name)
		self.assertEqual(len(rx.items), 1)
		self.assertEqual(rx.items[0].item_code, GATE_ETC_ITEM)
		self.assertEqual(rx.source_scan, scan.name)
		self.assertEqual(rx.consent_given, 1)
		self.assertEqual(rx.attachment, scan.prescription_image)
		self.assertIn(skip_reason, rx.partial_dispense_reason or "")

		inv_res = create_sales_invoice_from_scan(scan.name)
		inv = frappe.get_doc("Sales Invoice", inv_res["sales_invoice"])
		self.assertIn(skip_reason, inv.pharma_partial_sale_reason or "")
		inv.submit()

		rx_history = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx_name))
		self.assertIn(skip_reason, rx_history)
		self.assertIn("[Bán một phần / Bỏ qua dòng]", rx_history)

	def test_direct_partial_dispense_requires_reason_blocks_over_dispense_and_audits(self):
		rx = self._make_rx(
			[
				{"item_code": GATE_ETC_ITEM, "prescribed_qty": 10, "uom": "Viên"},
				{"item_code": GATE_OTC_ITEM, "prescribed_qty": 6, "uom": "Viên"},
			]
		)

		# 1. Partial dispense without reason -> blocked
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer=CUSTOMER,
				warehouse=S_WH,
				prescription=rx.name,
				items=[{"item_code": GATE_ETC_ITEM, "qty": 6, "uom": "Viên", "rate": 3000}],
			)

		# 2. Over-dispense (> prescribed qty) EVEN WITH reason -> STILL blocked!
		with self.assertRaises(frappe.ValidationError):
			pos_checkout(
				customer=CUSTOMER,
				warehouse=S_WH,
				prescription=rx.name,
				partial_sale_reason="Cố tình bán vượt đơn",
				items=[
					{"item_code": GATE_ETC_ITEM, "qty": 12, "uom": "Viên", "rate": 3000},
					{"item_code": GATE_OTC_ITEM, "qty": 6, "uom": "Viên", "rate": 1500},
				],
			)

		# 3. Partial dispense WITH explicit reason -> succeeds and logs [Bán một phần] audit comment!
		partial_reason = "Bệnh nhân chỉ mua trước 6 viên kháng sinh dùng 3 ngày"
		receipt = pos_checkout(
			customer=CUSTOMER,
			warehouse=S_WH,
			prescription=rx.name,
			partial_sale_reason=partial_reason,
			items=[{"item_code": GATE_ETC_ITEM, "qty": 6, "uom": "Viên", "rate": 3000}],
		)
		self.assertTrue(receipt["name"])
		rx.reload()
		self.assertEqual(rx.status, "Dispensed")
		self.assertEqual(rx.partial_dispense_reason, partial_reason)

		history_texts = " ".join(str(h.get("to") or "") for h in get_prescription_history(rx.name))
		self.assertIn("[Bán một phần]", history_texts)
		self.assertIn(partial_reason, history_texts)

	def test_interaction_warnings_suppressed_and_deterministic_not_assessed(self):
		# 1. Live Gemini returning fabricated positive interaction_warnings -> suppressed!
		fdoc1 = create_test_file()
		scan1 = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Interaction Suppress Live",
				"customer": CUSTOMER,
				"prescription_image": fdoc1.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		fabricated_live_result = {
			"raw_text": "1. PAI Gate Paracetamol 500mg x 4",
			"items": [
				{
					"extracted_drug_name": "PAI Gate Paracetamol 500mg",
					"dosage_instruction": "Uống khi sốt",
					"qty": 4,
				}
			],
			"interaction_warnings": ["CRITICAL FAKE INTERACTION: deadly combination hallucinated by LLM"],
		}
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_call_gemini_vision", return_value=fabricated_live_result),
			patch.object(
				pai,
				"_match_unique",
				return_value=_row(GATE_OTC_ITEM, "PAI Gate Paracetamol 500mg", "paracetamol", is_etc=0),
			),
		):
			res1 = _run_scan(scan1.name)

		self.assertEqual(res1["interaction_check_status"], "Not Assessed")
		scan1.reload()
		self.assertEqual(scan1.interaction_check_status, "Not Assessed")
		self.assertIn("Chưa được đánh giá", scan1.ai_interaction_warning)
		self.assertNotIn("Not Assessed", scan1.ai_interaction_warning)
		self.assertNotIn("CRITICAL FAKE INTERACTION", scan1.ai_interaction_warning)
		self.assertNotIn("Không ghi nhận cảnh báo tương tác nghiêm trọng", scan1.ai_interaction_warning)

		# 2. Live Gemini returning empty interaction_warnings -> still Not Assessed, NEVER claims safety!
		fdoc2 = create_test_file()
		scan2 = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Interaction Empty Live",
				"customer": CUSTOMER,
				"prescription_image": fdoc2.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		empty_live_result = {
			"raw_text": "1. PAI Gate Paracetamol 500mg x 2",
			"items": [{"extracted_drug_name": "PAI Gate Paracetamol 500mg", "qty": 2}],
			"interaction_warnings": [],
		}
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_call_gemini_vision", return_value=empty_live_result),
			patch.object(
				pai,
				"_match_unique",
				return_value=_row(GATE_OTC_ITEM, "PAI Gate Paracetamol 500mg", "paracetamol", is_etc=0),
			),
		):
			_run_scan(scan2.name)

		scan2.reload()
		self.assertEqual(scan2.interaction_check_status, "Not Assessed")
		self.assertIn("Chưa được đánh giá", scan2.ai_interaction_warning)
		self.assertNotIn("Không ghi nhận cảnh báo tương tác nghiêm trọng", scan2.ai_interaction_warning)

		# Deterministic verification and invoice flow still works cleanly
		scan1.verified_by_pharmacist = 1
		scan1.save()
		inv_res = create_sales_invoice_from_scan(scan1.name)
		self.assertTrue(inv_res["sales_invoice"])

	def test_mock_and_forged_interaction_status_cannot_bypass_not_assessed_or_gate(self):
		"""AI-R1.4 (#72): fabricated mock warnings & forged Assessed status are blocked."""
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Mock Suppress Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		# #63: interaction status is system-owned; an external forge attempt is
		# rejected outright instead of being silently normalized away.
		scan.interaction_check_status = "Assessed"
		with self.assertRaises(frappe.PermissionError):
			scan.save(ignore_permissions=True)
		scan.reload()
		self.assertEqual(scan.interaction_check_status, "Not Assessed")

		fabricated_mock = {
			"raw_text": "1. PAI Gate Paracetamol 500mg x 2",
			"items": [{"extracted_drug_name": "PAI Gate Paracetamol 500mg", "qty": 2, "matched_item": ""}],
			"interaction_warnings": ["FATAL MOCK INTERACTION: must never surface"],
		}
		with (
			patch.dict(pai.os.environ, {}, clear=False),
			patch.object(pai.frappe, "conf", frappe._dict()),
			patch.object(pai, "_mock_scan_result", return_value=fabricated_mock),
			patch.object(
				pai,
				"_match_unique",
				return_value=_row(GATE_OTC_ITEM, "PAI Gate Paracetamol 500mg", "paracetamol", is_etc=0),
			),
		):
			pai.os.environ.pop("GEMINI_API_KEY", None)
			res = _run_scan(scan.name)

		self.assertEqual(res["interaction_check_status"], "Not Assessed")
		scan.reload()
		self.assertEqual(scan.interaction_check_status, "Not Assessed")
		self.assertIn("Chưa được đánh giá", scan.ai_interaction_warning)
		self.assertNotIn("FATAL MOCK INTERACTION", scan.ai_interaction_warning)
		self.assertNotIn("Không ghi nhận cảnh báo tương tác nghiêm trọng", scan.ai_interaction_warning)

		# Fabricated warnings must not block or alter verification / invoice gate
		scan.verified_by_pharmacist = 1
		scan.save()
		inv_res = create_sales_invoice_from_scan(scan.name)
		self.assertTrue(inv_res["sales_invoice"])

	def test_single_misleading_catalog_candidate_stays_unmatched_and_blocks_rx_and_invoice(self):
		"""AI-R1.5 (#73): unique weak LIKE hit or missing strength/form remains unmatched and blocks dispense."""
		mislead_code = "PAI-MISLEAD-CEFIX-500"
		no_strength_code = "PAI-NOSTRENGTH-01"

		_ensure_item_forced(
			mislead_code,
			item_name="ZZMisleadCefixime 500mg Tablet",
			ingredient="ZZMisleadCefixime",
			is_etc=1,
			has_batch_no=0,
			has_serial_no=0,
		)
		frappe.db.set_value(
			"Item",
			mislead_code,
			{"pharma_strength": "500mg", "pharma_dosage_form": "Tablet"},
			update_modified=False,
		)
		_ensure_item_forced(
			no_strength_code,
			item_name="ZZNoStrengthOnlyDrug",
			ingredient="ZZNoStrengthOnlyDrug",
			is_etc=0,
			has_batch_no=0,
			has_serial_no=0,
		)
		frappe.db.set_value(
			"Item",
			no_strength_code,
			{"pharma_strength": "250mg", "pharma_dosage_form": "Capsule"},
			update_modified=False,
		)

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": COMPANY,
				"items": [
					{
						"item_code": mislead_code,
						"t_warehouse": S_WH,
						"qty": 50,
						"uom": "Viên",
						"basic_rate": 5000,
					}
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

		# Verify direct matching behavior against real DB with a single misleading candidate
		self.assertIsNone(_match_unique("ZZMisleadCefixime"))
		self.assertIsNone(_match_unique("ZZMisleadCef"))
		self.assertIsNone(_match_unique("ZZMisleadCefixime 200mg"))
		self.assertIsNone(_match_unique("ZZNoStrengthOnlyDrug"))
		# Exact name with explicit strength & form succeeds (even with trailing (ETC) tag)
		exact_hit = _match_unique("ZZMisleadCefixime 500mg Tablet (ETC)")
		self.assertIsNotNone(exact_hit)
		self.assertEqual(exact_hit.item_code, mislead_code)

		# Candidate API exposes the single LIKE hit for manual selection without auto-assigning
		cands = get_match_candidates("ZZMisleadCefixime")
		self.assertEqual([c["item_code"] for c in cands], [mislead_code])

		# End-to-end scan: weak/missing-strength OCR rows stay Unresolved with candidates populated
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Weak Match Guard Patient",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		ocr_payload = {
			"raw_text": "1. ZZMisleadCefixime x 5\n2. ZZNoStrengthOnlyDrug x 2",
			"items": [
				{"extracted_drug_name": "ZZMisleadCefixime", "dosage_instruction": "Sáng 1 viên", "qty": 5},
				{"extracted_drug_name": "ZZNoStrengthOnlyDrug", "dosage_instruction": "Tối 1 viên", "qty": 2},
			],
		}
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": "test-key"}),
			patch.object(pai, "_call_gemini_vision", return_value=ocr_payload),
		):
			_run_scan(scan.name)

		scan.reload()
		self.assertEqual(len(scan.items), 2)
		for row in scan.items:
			self.assertFalse(row.matched_item)
			self.assertEqual(row.resolution_status, "Unresolved")

		row0_cands = json.loads(scan.items[0].candidate_items or "[]")
		self.assertEqual([c["item_code"] for c in row0_cands], [mislead_code])
		row1_cands = json.loads(scan.items[1].candidate_items or "[]")
		self.assertEqual([c["item_code"] for c in row1_cands], [no_strength_code])

		# Verify as Pharmacist -> BOTH Prescription and Invoice creation MUST remain blocked!
		scan.verified_by_pharmacist = 1
		scan.save()
		with self.assertRaises(frappe.ValidationError):
			create_prescription_from_scan(scan.name)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

		# Pharmacist explicitly resolves row 0 by selecting candidate & skips row 1 with reason -> now succeeds!
		update_prescription_scan(
			name=scan.name,
			items=[
				{
					"extracted_drug_name": "ZZMisleadCefixime",
					"matched_item": mislead_code,
					"qty": 5,
					"dosage_instruction": "Sáng 1 viên",
					"substitution_reason": "Dược sĩ chọn ứng viên sau khi đối chiếu đơn gốc",
				},
				{
					"extracted_drug_name": "ZZNoStrengthOnlyDrug",
					"matched_item": "",
					"resolution_status": "Skipped",
					"resolution_reason": "Bác sĩ đổi phác đồ, không cấp phát dòng này",
					"qty": 2,
				},
			],
		)
		scan.reload()
		self.assertEqual(scan.items[0].matched_item, mislead_code)
		self.assertEqual(scan.items[0].resolution_status, "Matched")
		self.assertFalse(scan.items[0].candidate_items)
		self.assertEqual(scan.items[1].resolution_status, "Skipped")
		# AI-R1.6 (#74): Material edit of items cleared prior verification; pharmacist must re-verify.
		self.assertEqual(scan.verified_by_pharmacist, 0)
		scan.verified_by_pharmacist = 1
		scan.save()

		rx_res = create_prescription_from_scan(scan.name)
		self.assertTrue(rx_res["prescription"])
		inv_res = create_sales_invoice_from_scan(scan.name)
		self.assertTrue(inv_res["sales_invoice"])
		inv = frappe.get_doc("Sales Invoice", inv_res["sales_invoice"])
		inv.submit()
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoiced")

	def test_material_edits_after_verification_reject_non_verifier_and_revoke_for_verifier(self):
		"""AI-R1.6 (#74): non-verifiers cannot alter verified scan; verifier edits revoke verification + audit."""
		sales_mgr = "gate_sales_mgr@example.com"
		if not frappe.db.exists("User", sales_mgr):
			u = frappe.new_doc("User")
			u.email = sales_mgr
			u.first_name = "Gate Sales Mgr"
			u.user_type = "System User"
			u.send_welcome_email = 0
			u.insert(ignore_permissions=True)
		else:
			u = frappe.get_doc("User", sales_mgr)
		u.set("roles", [{"role": "Sales Manager"}])
		u.save(ignore_permissions=True)

		frappe.set_user(GATE_PHARMACIST)
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "PAI Gate Paracetamol 500mg",
					"matched_item": GATE_OTC_ITEM,
					"qty": 4,
					"uom": "Viên",
				}
			],
			verified=1,
		)
		self.assertEqual(scan.verified_by_pharmacist, 1)
		self.assertEqual(scan.verified_by, GATE_PHARMACIST)

		# 1. Sales User & Sales Manager are blocked on BOTH Portal API and generic ORM save + re-scan
		for non_verifier in (GATE_SALES_USER, sales_mgr):
			frappe.set_user(non_verifier)
			with self.assertRaises(frappe.PermissionError):
				update_prescription_scan(
					name=scan.name,
					items=[{"extracted_drug_name": "Tampered", "matched_item": GATE_OTC_ITEM, "qty": 99}],
				)
			doc = frappe.get_doc("Prescription Scan", scan.name)
			doc.patient_name = "Tampered Patient"
			with self.assertRaises(frappe.PermissionError):
				doc.save()
			with self.assertRaises(frappe.PermissionError):
				scan_prescription(scan.name)

		# Verification remains intact after blocked tamper attempts
		frappe.set_user("Administrator")
		scan.reload()
		self.assertEqual(scan.verified_by_pharmacist, 1)
		self.assertEqual(scan.patient_name, "PAI Gate Scan Patient")

		# 2. Pharmacist material edit via Portal API atomically revokes verification + records audit comment
		frappe.set_user(GATE_PHARMACIST)
		updated = update_prescription_scan(
			name=scan.name,
			items=[
				{
					"extracted_drug_name": "PAI Gate Paracetamol 500mg",
					"matched_item": GATE_OTC_ITEM,
					"qty": 6,
					"uom": "Viên",
				}
			],
		)
		self.assertEqual(updated["verified_by_pharmacist"], 0)
		self.assertFalse(updated["verified_by"])
		self.assertFalse(updated["verified_on"])

		# Cannot create Rx or Invoice until re-verified
		with self.assertRaises(frappe.ValidationError):
			create_prescription_from_scan(scan.name)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice_from_scan(scan.name)

		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Prescription Scan", "reference_name": scan.name},
			pluck="content",
		)
		self.assertTrue(any("[Thu hồi xác minh]" in (c or "") and "items" in (c or "") for c in comments))

		# 3. Re-verify, then test generic ORM edit (replacing prescription_image) ALSO revokes verification
		scan.reload()
		scan.verified_by_pharmacist = 1
		scan.save()
		self.assertEqual(scan.verified_by_pharmacist, 1)

		new_file = create_test_file(
			filename=f"rx_replace_{frappe.generate_hash(length=6)}.jpg",
			content=make_jpeg_bytes(),
			owner=GATE_PHARMACIST,
		)
		scan.prescription_image = new_file.file_url
		scan.save()
		scan.reload()
		self.assertEqual(scan.verified_by_pharmacist, 0)
		self.assertFalse(scan.verified_by)

		# 4. Re-verify, create Invoice Draft -> material edit is frozen while draft invoice is linked
		scan.verified_by_pharmacist = 1
		scan.save()
		inv_res = create_sales_invoice_from_scan(scan.name)
		self.assertEqual(inv_res["scan_status"], "Invoice Draft")
		scan.reload()
		scan.patient_name = "Edit While Draft Linked"
		with self.assertRaises(frappe.ValidationError):
			scan.save()

	def test_gemini_failure_redacts_api_key_and_patient_data_from_scan_and_error_log(self):
		"""AI-R1.7 (#75): Failed scan fields and Error Log never expose API key, image data, or patient PII."""
		secret_key = "AIzaSyLeakCheckSecret001122334455"
		patient_pii = "Tran Thi Rieng Tu"
		b64_chunk = "B" * 150
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": patient_pii,
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert(ignore_permissions=True)

		before_logs = set(
			frappe.get_all("Error Log", filters={"method": "Gemini Prescription Scan Failed"}, pluck="name")
		)
		leaky_exc = requests.HTTPError(
			f"500 Server Error for url: https://generativelanguage.googleapis.com/v1beta?key={secret_key} "
			f"patient={patient_pii} payload={b64_chunk}"
		)
		with (
			patch.dict(pai.os.environ, {"GEMINI_API_KEY": secret_key}),
			patch.object(pai, "_call_gemini_vision", side_effect=leaky_exc),
		):
			res = _run_scan(scan.name)

		self.assertEqual(res["scan_status"], "Failed")
		scan.reload()
		self.assertEqual(scan.scan_status, "Failed")
		self.assertNotIn(secret_key, scan.ai_scan_error or "")
		self.assertNotIn(patient_pii, scan.ai_scan_error or "")
		self.assertNotIn(b64_chunk, scan.ai_scan_error or "")
		self.assertIn("[REDACTED_KEY]", scan.ai_scan_error or "")

		after_logs = frappe.get_all(
			"Error Log",
			filters={"method": "Gemini Prescription Scan Failed"},
			fields=["name", "error"],
		)
		new_logs = [row for row in after_logs if row.name not in before_logs]
		self.assertTrue(new_logs, "Expected Error Log entry for failed scan")
		for log_row in new_logs:
			body = log_row.error or ""
			self.assertNotIn(secret_key, body)
			self.assertNotIn(patient_pii, body)
			self.assertNotIn(b64_chunk, body)

	def test_idempotent_retries_and_reverse_link_recovery_for_rx_and_invoice(self):
		"""AI-R1.8 (#76): Row lock FOR UPDATE, retried calls, and reverse-link recovery prevent duplicates."""
		frappe.set_user(GATE_PHARMACIST)
		scan = self._make_scan(
			[
				{
					"extracted_drug_name": "Amoxicillin 500mg",
					"matched_item": GATE_ETC_ITEM,
					"qty": 4,
					"uom": "Viên",
					"is_prescription_drug": 1,
				}
			],
			verified=1,
		)

		# 1. Verify _lock_scan_row issues FOR UPDATE on tabPrescription Scan
		seen_sql = []
		real_sql = frappe.db.sql

		def spy_sql(query, *args, **kwargs):
			seen_sql.append(str(query))
			return real_sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=spy_sql):
			rx1 = create_prescription_from_scan(scan.name)["prescription"]
			rx2 = create_prescription_from_scan(scan.name)["prescription"]

		self.assertEqual(rx1, rx2)
		self.assertEqual(frappe.db.count("Prescription", {"source_scan": scan.name}), 1)
		self.assertTrue(
			any("tabPrescription Scan" in q and "FOR UPDATE" in q.upper() for q in seen_sql),
			"Expected SELECT ... FOR UPDATE on tabPrescription Scan",
		)

		# 2. Reverse-link recovery: stale blank scan.prescription must re-link existing Rx, not duplicate
		frappe.db.set_value("Prescription Scan", scan.name, "prescription", None, update_modified=False)
		rx3 = create_prescription_from_scan(scan.name)["prescription"]
		self.assertEqual(rx3, rx1)
		self.assertEqual(frappe.db.count("Prescription", {"source_scan": scan.name}), 1)
		self.assertEqual(frappe.db.get_value("Prescription Scan", scan.name, "prescription"), rx1)

		# 3. Retried create_sales_invoice_from_scan returns the exact same Draft invoice
		inv1 = create_sales_invoice_from_scan(scan.name)
		inv2 = create_sales_invoice_from_scan(scan.name)
		self.assertEqual(inv1["sales_invoice"], inv2["sales_invoice"])
		self.assertEqual(
			frappe.db.count("Sales Invoice", {"pharma_prescription": rx1, "docstatus": ["in", [0, 1]]}),
			1,
		)

		# 4. Submit invoice, simulate stale blank scan.sales_invoice -> recovers submitted invoice
		inv_doc = frappe.get_doc("Sales Invoice", inv1["sales_invoice"])
		inv_doc.submit()
		frappe.db.set_value(
			"Prescription Scan",
			scan.name,
			{"sales_invoice": None, "scan_status": "Scanned"},
			update_modified=False,
		)
		inv3 = create_sales_invoice_from_scan(scan.name)
		self.assertEqual(inv3["sales_invoice"], inv1["sales_invoice"])
		self.assertEqual(inv3["docstatus"], 1)
		self.assertEqual(inv3["scan_status"], "Invoiced")
		self.assertEqual(
			frappe.db.count("Sales Invoice", {"pharma_prescription": rx1, "docstatus": ["in", [0, 1]]}),
			1,
		)

	def test_concurrent_create_prescription_and_invoice_from_same_scan_never_duplicates(self):
		"""AI-R1.8 (#76): Overlapping concurrent threads create at most 1 Rx and 1 Sales Invoice per scan."""
		site = frappe.local.site
		sites_path = frappe.local.sites_path
		created_files = []
		created_scans = []

		def make_committed_etc_scan(label):
			frappe.set_user(GATE_PHARMACIST)
			fdoc = create_test_file(
				filename=f"rx_conc_{label}_{frappe.generate_hash(length=6)}.png",
				owner=GATE_PHARMACIST,
			)
			created_files.append(fdoc.name)
			scan = frappe.get_doc(
				{
					"doctype": "Prescription Scan",
					"patient_name": f"Concurrent Patient {label}",
					"customer": CUSTOMER,
					"prescription_image": fdoc.file_url,
					"consent_given": 1,
					"scan_status": "Scanned",
					"verified_by_pharmacist": 1,
					"items": [
						{
							"extracted_drug_name": "Amoxicillin 500mg",
							"matched_item": GATE_ETC_ITEM,
							"qty": 2,
							"uom": "Viên",
							"is_prescription_drug": 1,
						}
					],
				}
			).insert(ignore_permissions=True)
			created_scans.append(scan.name)
			frappe.db.commit()
			return scan.name

		def run_pair(target_fn, docname, *, disable_cache_lock=False):
			barrier = threading.Barrier(2)
			results = []
			errors = []

			def worker():
				try:
					frappe.init(site=site, sites_path=sites_path)
					frappe.connect()
					frappe.set_user(GATE_PHARMACIST)
					# Open a read view before waiting to verify REPEATABLE READ safety too.
					frappe.db.get_value("Prescription Scan", docname, "scan_status")
					barrier.wait(timeout=15)
					res = target_fn(docname)
					frappe.db.commit()
					results.append(res)
				except Exception as exc:
					try:
						frappe.db.rollback()
					except Exception:
						pass
					errors.append(exc)
				finally:
					frappe.destroy()

			t1 = threading.Thread(target=worker)
			t2 = threading.Thread(target=worker)
			if disable_cache_lock:
				with patch.object(pai, "_acquire_scan_cache_lock", return_value=(None, False)):
					t1.start()
					t2.start()
					t1.join(timeout=30)
					t2.join(timeout=30)
			else:
				t1.start()
				t2.start()
				t1.join(timeout=30)
				t2.join(timeout=30)
			self.assertFalse(t1.is_alive(), "Worker thread 1 timed out")
			self.assertFalse(t2.is_alive(), "Worker thread 2 timed out")
			self.assertEqual(errors, [], f"Concurrent workers raised errors: {errors!r}")
			self.assertEqual(len(results), 2)
			return results

		try:
			# Case 1: Concurrent create_prescription_from_scan
			scan_rx = make_committed_etc_scan("rx")
			rx_results = run_pair(create_prescription_from_scan, scan_rx)
			frappe.db.commit()
			self.assertEqual(rx_results[0]["prescription"], rx_results[1]["prescription"])
			self.assertEqual(frappe.db.count("Prescription", {"source_scan": scan_rx}), 1)

			# Case 2: Concurrent create_sales_invoice_from_scan (creates Rx + Draft Invoice atomically)
			scan_inv = make_committed_etc_scan("inv")
			inv_results = run_pair(create_sales_invoice_from_scan, scan_inv)
			frappe.db.commit()
			self.assertEqual(inv_results[0]["prescription"], inv_results[1]["prescription"])
			self.assertEqual(inv_results[0]["sales_invoice"], inv_results[1]["sales_invoice"])
			self.assertEqual(frappe.db.count("Prescription", {"source_scan": scan_inv}), 1)
			self.assertEqual(
				frappe.db.count("Sales Invoice", {"pharma_prescription": inv_results[0]["prescription"]}),
				1,
			)

			# Case 3: Concurrent create_sales_invoice_from_scan with Redis offline (DB FOR UPDATE only)
			scan_db_only = make_committed_etc_scan("dbonly")
			db_results = run_pair(create_sales_invoice_from_scan, scan_db_only, disable_cache_lock=True)
			frappe.db.commit()
			self.assertEqual(db_results[0]["prescription"], db_results[1]["prescription"])
			self.assertEqual(db_results[0]["sales_invoice"], db_results[1]["sales_invoice"])
			self.assertEqual(frappe.db.count("Prescription", {"source_scan": scan_db_only}), 1)
			self.assertEqual(
				frappe.db.count("Sales Invoice", {"pharma_prescription": db_results[0]["prescription"]}),
				1,
			)
		finally:
			frappe.set_user("Administrator")
			frappe.db.commit()
			for scan_name in created_scans:
				rx_names = frappe.get_all("Prescription", filters={"source_scan": scan_name}, pluck="name")
				inv_names = set()
				scan_inv_name = frappe.db.get_value("Prescription Scan", scan_name, "sales_invoice")
				if scan_inv_name:
					inv_names.add(scan_inv_name)
				for rx_name in rx_names:
					for si_name in frappe.get_all(
						"Sales Invoice", filters={"pharma_prescription": rx_name}, pluck="name"
					):
						inv_names.add(si_name)
				frappe.db.set_value(
					"Prescription Scan",
					scan_name,
					{"sales_invoice": None, "prescription": None, "prescription_image": None},
					update_modified=False,
				)
				for si_name in inv_names:
					if frappe.db.exists("Sales Invoice", si_name):
						si = frappe.get_doc("Sales Invoice", si_name)
						if si.docstatus == 1:
							si.cancel()
						frappe.delete_doc("Sales Invoice", si_name, force=True, ignore_permissions=True)
				if frappe.db.exists("Prescription Scan", scan_name):
					frappe.delete_doc("Prescription Scan", scan_name, force=True, ignore_permissions=True)
				for rx_name in rx_names:
					if frappe.db.exists("Prescription", rx_name):
						frappe.db.set_value(
							"Prescription",
							rx_name,
							{"source_scan": None, "attachment": None},
							update_modified=False,
						)
						frappe.delete_doc("Prescription", rx_name, force=True, ignore_permissions=True)
			for file_name in created_files:
				if frappe.db.exists("File", file_name):
					frappe.delete_doc("File", file_name, force=True, ignore_permissions=True)
			frappe.db.commit()
