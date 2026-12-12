"""Clinical data governance (#46/#55). No patient data or live AI calls."""

from unittest import TestCase
from unittest.mock import patch

import frappe

from pharma_supply_chain.clinical_data import get_item_ingredients, normalize_term, resolve_ingredient


class TestDrugInfoSnapshot(TestCase):
	def test_snapshot_copies_site_item_fields(self):
		from types import SimpleNamespace

		from pharma_supply_chain.api.prescription_ai import _drug_info_snapshot

		meta = SimpleNamespace(
			pharma_active_ingredient="Paracetamol",
			pharma_strength="500mg",
			pharma_dosage_form="Tablet",
			pharma_manufacturer_name="ACME",
			pharma_registration_number="VD-12345",
		)
		info = _drug_info_snapshot(meta)
		self.assertEqual(info["pharma_active_ingredient"], "Paracetamol")
		self.assertEqual(info["pharma_registration_number"], "VD-12345")
		self.assertEqual(info["normalized_ingredients"], "")

	def test_snapshot_blank_without_item(self):
		from pharma_supply_chain.api.prescription_ai import _drug_info_snapshot

		info = _drug_info_snapshot(None)
		self.assertTrue(all(value == "" for value in info.values()))


class TestIngredientLookup(TestCase):
	def test_normalization_is_unicode_and_whitespace_stable(self):
		self.assertEqual(
			normalize_term("  \uff30\uff21\uff32\uff21\uff23\uff25\uff34\uff21\uff2d\uff2f\uff2c\n "),
			"paracetamol",
		)
		self.assertEqual(normalize_term(" Acid   folic "), "acid folic")

	def test_lookup_supports_synonyms_without_fuzzy_matching(self):
		with patch(
			"frappe.get_all",
			return_value=[
				frappe._dict(name="ING-A", normalized_name="paracetamol", synonyms="acetaminophen")
			],
		):
			self.assertEqual(resolve_ingredient("Acetaminophen"), "ING-A")
			self.assertIsNone(resolve_ingredient("paraceta"))

	def test_ambiguous_alias_never_chooses_first_result(self):
		with patch(
			"frappe.get_all",
			return_value=[
				frappe._dict(name=name, normalized_name=name, synonyms="shared") for name in ("a", "b")
			],
		):
			self.assertIsNone(resolve_ingredient("shared"))

	def test_combination_preserves_all_components_in_order(self):
		rows = [
			frappe._dict(
				ingredient=ing, review_status="Approved", reviewed_by="reviewer", reviewed_on="2026-12-11"
			)
			for ing in ("b", "a")
		]
		with patch("frappe.get_all", side_effect=[rows, ["a", "b"]]):
			self.assertEqual([row.ingredient for row in get_item_ingredients("combo")], ["b", "a"])

	def test_partial_mapping_is_not_clinically_usable(self):
		rows = [
			frappe._dict(
				ingredient="a", review_status="Approved", reviewed_by="reviewer", reviewed_on="date"
			),
			frappe._dict(ingredient="b", review_status="Pending"),
		]
		with patch("frappe.get_all", return_value=rows):
			self.assertEqual(get_item_ingredients("combo"), [])

	def test_mapping_requires_audit_and_approved_ingredient(self):
		row = frappe._dict(
			ingredient="a", review_status="Approved", reviewed_by="reviewer", reviewed_on="date"
		)
		with patch("frappe.get_all", side_effect=[[row], []]):
			self.assertEqual(get_item_ingredients("a"), [])
		row.reviewed_by = None
		with patch("frappe.get_all", return_value=[row]):
			self.assertEqual(get_item_ingredients("a"), [])
