"""AI-R4 tests (#61 deterministic matching, #62 inventory availability + invoice revalidation).

Unit tests inject catalog/batch rows exactly like ``test_prescription_ai``;
the integration class exercises the Approved-synonym tier and ambiguity
against a real site DB with synthetic ZZQA fixtures. No external AI calls.
"""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain import inventory_availability as fai
from pharma_supply_chain.api import prescription_ai as pai
from pharma_supply_chain.api.prescription_ai import _attach_batch_and_serial, _match_unique, match_drug


def _row(
	code,
	name="",
	ingredient="",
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
		stock_uom="Viên",
		pharma_is_prescription_drug=is_etc,
		pharma_strength=strength,
		pharma_dosage_form=dosage_form,
		disabled=disabled,
		is_stock_item=is_stock_item,
	)


def _item_get_all(rows, barcode_rows=None, ingredient_rows=None):
	def fake(doctype, **kwargs):
		if doctype == "Item Barcode":
			return barcode_rows or []
		if doctype == "Pharma Active Ingredient":
			return ingredient_rows or []
		if doctype == "Item":
			return list(rows)
		return []

	return fake


class TestDeterministicMatching(TestCase):
	"""#61: trust-ordered tiers, Exact/Multiple/No Match, never first-row fallback."""

	def test_exact_code_tier(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")

		def fake_get_value(doctype, name=None, field=None, **kwargs):
			return row if doctype == "Item" and name == "PARA-500" else None

		with (
			patch.object(pai.frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([])),
		):
			result = match_drug("PARA-500")
			self.assertEqual(result["status"], "Exact")
			self.assertEqual(result["via"], "item_code")
			self.assertEqual(result["matched_item"], "PARA-500")
			self.assertEqual(_match_unique("PARA-500").item_code, "PARA-500")

	def test_barcode_tier(self):
		row = _row("ZZQA-BAR-1", "ZZQA Barcode Drug 10mg", "zzqa-barcode")

		def fake_get_value(doctype, name=None, field=None, **kwargs):
			return row if doctype == "Item" and name == "ZZQA-BAR-1" else None

		with (
			patch.object(pai.frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(
				pai.frappe,
				"get_all",
				side_effect=_item_get_all([row], barcode_rows=[{"parent": "ZZQA-BAR-1"}]),
			),
		):
			result = match_drug("8936000012345")
			self.assertEqual(result["status"], "Exact")
			self.assertEqual(result["via"], "barcode")
			self.assertEqual(result["matched_item"], "ZZQA-BAR-1")

	def test_exact_normalized_name_ignores_case_and_accents(self):
		row = _row("PARA-500", "Paracetamol 500mg", "paracetamol")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([row])),
		):
			result = match_drug("PARACETAMOL 500MG")
			self.assertEqual(result["status"], "Exact")
			self.assertEqual(result["via"], "exact_normalized_name")

		accent_row = _row("ZZQA-BOI", "Thuốc Bôi ZZQA 10g", "zzqa-boi")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([accent_row])),
		):
			result = match_drug("Thuoc Boi ZZQA 10g")
			self.assertEqual(result["matched_item"], "ZZQA-BOI")

	def test_ambiguous_exact_name_is_multiple_not_first_row(self):
		rows = [
			_row("PARA-A", "Paracetamol 500mg", "paracetamol"),
			_row("PARA-B", "Paracetamol 500mg", "paracetamol"),
		]
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all(rows)),
		):
			result = match_drug("Paracetamol 500mg")
			self.assertEqual(result["status"], "Multiple")
			self.assertIsNone(result["matched_item"])
			self.assertIsNone(_match_unique("Paracetamol 500mg"))
			self.assertEqual({c["item_code"] for c in result["candidates"]}, {"PARA-A", "PARA-B"})

	def test_strength_conflict_blocks_auto_match_but_stays_visible(self):
		row = _row("PARA-650", "Paracetamol 650mg", "paracetamol", strength="650mg")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([row])),
		):
			result = match_drug("Paracetamol 500mg")
			self.assertIsNone(result["matched_item"])
			self.assertEqual(result["status"], "No Match")
			reasons = result["candidates"][0]["reasons"]
			self.assertTrue(any("Strength conflict" in reason for reason in reasons))

	def test_approved_synonym_ingredient_tier(self):
		row = _row(
			"PARA-500",
			"Paracetamol 500mg Tablet",
			"Paracetamol",
			strength="500mg",
			dosage_form="Tablet",
		)
		ingredient_rows = [
			SimpleNamespace(
				name="ING-ZZQA",
				normalized_name="paracetamol",
				synonyms="acetaminophen",
			)
		]

		def fake_get_value(doctype, name=None, field=None, **kwargs):
			if doctype == "Pharma Active Ingredient":
				return "Paracetamol"
			if doctype == "Item":
				return row if name == "PARA-500" else None
			return None

		with (
			patch.object(pai.frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(
				pai.frappe,
				"get_all",
				side_effect=_item_get_all([row], ingredient_rows=ingredient_rows),
			),
		):
			result = match_drug("Acetaminophen 500mg Tablet")
			self.assertEqual(result["status"], "Exact")
			self.assertEqual(result["via"], "ingredient_synonym")
			self.assertEqual(_match_unique("Acetaminophen 500mg Tablet").item_code, "PARA-500")

	def test_fuzzy_tier_auto_matches_only_unique_clear_winner(self):
		row = _row("PARA-500", "Paracetamol 500mg Tablets", "somethingelse")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([row])),
		):
			result = match_drug("Paracetamol 500mg Tablet")
			self.assertEqual(result["status"], "Exact")
			self.assertEqual(result["via"], "fuzzy")

		tied = [
			_row("PARA-A", "Paracetamol 500mg Tablets", "somethingelse"),
			_row("PARA-B", "Paracetamol 500mg Tabletx", "somethingelse"),
		]
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all(tied)),
		):
			result = match_drug("Paracetamol 500mg Tablet")
			self.assertIsNone(result["matched_item"])
			self.assertEqual(result["status"], "Multiple")

	def test_below_threshold_is_no_match_with_candidates(self):
		row = _row("PARA-500", "Paracetamol 500mg Tablet", "paracetamol")
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([row])),
		):
			result = match_drug("Paracetamol")
			self.assertEqual(result["status"], "No Match")
			self.assertIsNone(result["matched_item"])
			self.assertEqual([c["item_code"] for c in result["candidates"]], ["PARA-500"])
			self.assertGreater(result["candidates"][0]["score"], 0)

	def test_large_catalog_candidates_stay_bounded(self):
		rows = [_row(f"ZZQA-{i:02d}", f"ZZQA Drug {i:02d} 10mg", "zzqa") for i in range(30)]
		with (
			patch.object(pai.frappe.db, "get_value", return_value=None),
			patch.object(pai.frappe, "get_all", side_effect=_item_get_all([])),
			patch.object(pai, "_search_items", return_value=rows),
		):
			result = match_drug("ZZQA Drug", limit=5)
			self.assertLessEqual(len(result["candidates"]), 5)


def _batch(name, expiry_days, quality="Released", disabled=0):
	return SimpleNamespace(
		name=name,
		expiry_date=add_days(today(), expiry_days),
		pharma_quality_status=quality,
		disabled=disabled,
	)


class TestInventoryAvailability(TestCase):
	"""#62: physical/reserved/available, blocked batches, FEFO, serials, alternatives."""

	def _build(
		self,
		batches,
		qtys,
		*,
		restricted=False,
		has_batch=1,
		has_serial=0,
		bin_row=None,
		serial_count=0,
		serial_names=None,
		alternative_rows=None,
	):
		def fake_get_value(doctype, name=None, field=None, **kwargs):
			if doctype == "Item" and isinstance(field, list):
				return frappe._dict(has_batch_no=has_batch, has_serial_no=has_serial)
			if doctype == "Item" and field == "pharma_active_ingredient":
				return "paracetamol"
			if doctype == "Warehouse":
				return 1 if restricted else 0
			if doctype == "Bin":
				return bin_row
			return None

		def fake_get_all(doctype, **kwargs):
			if doctype == "Batch":
				return list(batches)
			if doctype == "Item":
				return list(alternative_rows or [])
			if doctype == "Serial No":
				return list(serial_names or [])
			return []

		def fake_batch_qty(
			batch_no=None,
			item_code=None,
			warehouse=None,
			for_stock_levels=True,
			ignore_reserved_stock=False,
			**kwargs,
		):
			return qtys.get((batch_no, ignore_reserved_stock), 0.0)

		with (
			patch.object(fai.frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(fai.frappe, "get_all", side_effect=fake_get_all),
			patch.object(fai.frappe.db, "count", return_value=serial_count),
			patch.object(
				fai.frappe,
				"get_meta",
				return_value=SimpleNamespace(has_field=lambda fieldname: True),
			),
			patch.object(fai, "get_batch_qty", side_effect=fake_batch_qty),
		):
			return fai._build_availability("PARA-500", "Sales - PAI")

	def test_reserved_quantities_and_fefo_order(self):
		result = self._build(
			[_batch("B2", 90), _batch("B1", 30)],
			{("B1", True): 10.0, ("B1", False): 6.0, ("B2", True): 5.0, ("B2", False): 5.0},
		)
		self.assertEqual(result["physical_qty"], 15.0)
		self.assertEqual(result["reserved_qty"], 4.0)
		self.assertEqual(result["available_qty"], 11.0)
		self.assertEqual(result["fefo_batch"], "B1")
		b1 = next(row for row in result["batches"] if row["batch_no"] == "B1")
		self.assertTrue(b1["sellable"])
		self.assertEqual(b1["fefo_rank"], 1)

	def test_expired_batch_is_blocked_and_skipped(self):
		result = self._build(
			[_batch("B-EXP", -1), _batch("B-OK", 10)],
			{("B-EXP", True): 99.0, ("B-EXP", False): 99.0, ("B-OK", True): 8.0, ("B-OK", False): 5.0},
		)
		expired = next(row for row in result["batches"] if row["batch_no"] == "B-EXP")
		self.assertFalse(expired["sellable"])
		self.assertIn("expired", expired["blocked_reasons"])
		self.assertEqual(result["fefo_batch"], "B-OK")
		self.assertEqual(result["available_qty"], 5.0)

	def test_quality_blocked_batches(self):
		for quality in ("Hold", "Quarantine", "Recalled"):
			with self.subTest(quality=quality):
				result = self._build(
					[_batch("B-BAD", 5, quality=quality), _batch("B-OK", 30)],
					{
						("B-BAD", True): 50.0,
						("B-BAD", False): 50.0,
						("B-OK", True): 2.0,
						("B-OK", False): 2.0,
					},
				)
				bad = next(row for row in result["batches"] if row["batch_no"] == "B-BAD")
				self.assertFalse(bad["sellable"])
				self.assertTrue(any(quality in reason for reason in bad["blocked_reasons"]))
				self.assertEqual(result["fefo_batch"], "B-OK")

	def test_fully_reserved_batch_is_blocked(self):
		result = self._build(
			[_batch("B1", 10), _batch("B2", 20)],
			{("B1", True): 10.0, ("B1", False): 0.0, ("B2", True): 5.0, ("B2", False): 5.0},
		)
		b1 = next(row for row in result["batches"] if row["batch_no"] == "B1")
		self.assertIn("fully reserved", b1["blocked_reasons"])
		self.assertEqual(result["fefo_batch"], "B2")

	def test_restricted_warehouse_blocks_everything(self):
		result = self._build(
			[_batch("B1", 10)],
			{("B1", True): 10.0, ("B1", False): 10.0},
			restricted=True,
		)
		self.assertEqual(result["available_qty"], 0.0)
		self.assertIsNone(result["fefo_batch"])
		self.assertIn("restricted warehouse", result["batches"][0]["blocked_reasons"])
		self.assertEqual(result["physical_qty"], 10.0)

	def test_non_batch_uses_bin_physical_minus_reserved(self):
		result = self._build(
			[],
			{},
			has_batch=0,
			bin_row=SimpleNamespace(actual_qty=10.0, reserved_qty=4.0),
		)
		self.assertEqual(result["available_qty"], 6.0)
		self.assertEqual(result["batches"], [])

	def test_serial_availability_counts_active_serials(self):
		result = self._build(
			[_batch("B1", 10)],
			{("B1", True): 3.0, ("B1", False): 3.0},
			has_serial=1,
			serial_count=3,
			serial_names=["S1", "S2", "S3"],
		)
		self.assertEqual(result["serial_available_count"], 3)
		self.assertEqual(result["available_serials"], ["S1", "S2", "S3"])

	def test_alternatives_are_reference_only_and_exclude_self(self):
		result = self._build(
			[_batch("B1", 10)],
			{("B1", True): 5.0, ("B1", False): 5.0},
			alternative_rows=[
				SimpleNamespace(name="PARA-500", item_name="Paracetamol 500mg", disabled=0, is_stock_item=1),
				SimpleNamespace(name="ZZQA-ALT", item_name="ZZQA Alt 500mg", disabled=0, is_stock_item=1),
			],
		)
		self.assertEqual([a["item_code"] for a in result["alternatives"]], ["ZZQA-ALT"])
		self.assertTrue(result["alternatives"][0]["reference_only"])


class TestInvoiceRevalidation(TestCase):
	"""#62: invoice creation revalidates today's stock instead of trusting the scan snapshot."""

	def test_plain_batch_uses_fresh_fefo_not_stale_suggestion(self):
		entry = {}
		with (
			patch.object(
				pai.frappe.db,
				"get_value",
				return_value=frappe._dict(has_batch_no=1, has_serial_no=0),
			),
			patch.object(pai, "_find_fefo_batch", return_value=(10.0, "B-NEW", None)),
		):
			_attach_batch_and_serial(entry, "PARA-500", 2, "Sales - PAI", suggested_batch="B-OLD")
		self.assertEqual(entry["batch_no"], "B-NEW")

	def test_no_current_stock_leaves_batch_unset_for_erpnext_validation(self):
		# Draft creation keeps prior semantics: no fresh FEFO batch -> no
		# batch pinned; ERPNext stock validation rejects at submit time.
		entry = {}
		with (
			patch.object(
				pai.frappe.db,
				"get_value",
				return_value=frappe._dict(has_batch_no=1, has_serial_no=0),
			),
			patch.object(pai, "_find_fefo_batch", return_value=(0.0, None, None)),
		):
			_attach_batch_and_serial(entry, "PARA-500", 5, "Sales - PAI", suggested_batch="B-STALE")
		self.assertNotIn("batch_no", entry)

	def test_serial_batch_wins_over_stale_suggestion(self):
		entry = {}
		serial_rows = [
			SimpleNamespace(name="SER-1", batch_no="B-SER"),
			SimpleNamespace(name="SER-2", batch_no="B-SER"),
		]
		with (
			patch.object(
				pai.frappe.db,
				"get_value",
				return_value=frappe._dict(has_batch_no=1, has_serial_no=1),
			),
			patch.object(pai, "_find_fefo_batch", return_value=(10.0, "B-FEFO", None)),
			patch.object(pai.frappe, "get_all", return_value=serial_rows),
		):
			_attach_batch_and_serial(
				entry,
				"OMRON-BP",
				2,
				"Sales - PAI",
				suggested_batch="B-OLD",
				saved_serial_no="SER-1\nSER-2",
			)
		self.assertEqual(entry["batch_no"], "B-SER")
		self.assertEqual(entry["serial_no"], "SER-1\nSER-2")

	def test_serials_spanning_batches_are_rejected(self):
		serial_rows = [
			SimpleNamespace(name="SER-1", batch_no="B1"),
			SimpleNamespace(name="SER-2", batch_no="B2"),
		]
		with (
			patch.object(
				pai.frappe.db,
				"get_value",
				return_value=frappe._dict(has_batch_no=1, has_serial_no=1),
			),
			patch.object(pai, "_find_fefo_batch", return_value=(10.0, "B1", None)),
			patch.object(pai.frappe, "get_all", return_value=serial_rows),
			self.assertRaises(frappe.ValidationError),
		):
			_attach_batch_and_serial(
				{},
				"OMRON-BP",
				2,
				"Sales - PAI",
				suggested_batch="B1",
				saved_serial_no="SER-1\nSER-2",
			)


def _force_item(code, name, ingredient, strength, dosage_form):
	values = {
		"item_name": name,
		"pharma_active_ingredient": ingredient,
		"pharma_strength": strength,
		"pharma_dosage_form": dosage_form,
		"stock_uom": "Viên",
		"is_stock_item": 1,
		"disabled": 0,
	}
	if frappe.db.exists("Item", code):
		frappe.db.set_value("Item", code, values, update_modified=False)
		return
	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	frappe.get_doc({"doctype": "Item", "item_code": code, "item_group": item_group, **values}).insert(
		ignore_permissions=True
	)


class TestR4MatchingFlow(IntegrationTestCase):
	"""#61 against a real site DB: Approved synonym tier + ambiguity."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		_force_item(
			"ZZQA-R4-SYN",
			"ZZQA R4 Paracetamol 500mg Tablet",
			"ZZQA R4 Paracetamol",
			"500mg",
			"Tablet",
		)
		_force_item("ZZQA-R4-AMB-A", "ZZQA R4 Ambiguous 250mg", "zzqa-r4-amb", "250mg", "")
		_force_item("ZZQA-R4-AMB-B", "ZZQA R4 Ambiguous 250mg", "zzqa-r4-amb", "250mg", "")
		existing = frappe.db.get_value(
			"Pharma Active Ingredient", {"ingredient_name": "ZZQA R4 Paracetamol"}, "name"
		)
		if not existing:
			doc = frappe.get_doc(
				{
					"doctype": "Pharma Active Ingredient",
					"ingredient_name": "ZZQA R4 Paracetamol",
					"synonyms": "ZZQA R4 Acetaminophen",
				}
			).insert(ignore_permissions=True)
			doc.status = "Under Review"
			doc.save(ignore_permissions=True)
			doc.status = "Approved"
			doc.review_notes = "R4 synthetic fixture"
			doc.save(ignore_permissions=True)

	def test_synonym_term_matches_canonical_item(self):
		result = match_drug("ZZQA R4 Acetaminophen 500mg Tablet")
		self.assertEqual(result["status"], "Exact")
		self.assertEqual(result["via"], "ingredient_synonym")
		self.assertEqual(result["matched_item"], "ZZQA-R4-SYN")

	def test_duplicate_exact_names_are_multiple(self):
		result = match_drug("ZZQA R4 Ambiguous 250mg")
		self.assertEqual(result["status"], "Multiple")
		self.assertIsNone(result["matched_item"])

	def test_unknown_drug_is_no_match(self):
		result = match_drug("ZZQA R4 Nonexistent Drug 999mg")
		self.assertEqual(result["status"], "No Match")
		self.assertIsNone(result["matched_item"])
