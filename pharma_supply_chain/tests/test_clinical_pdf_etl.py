"""MOH contraindicated-interaction PDF ETL (#57 data): Draft-only, fail-closed."""

from unittest import TestCase

import frappe

from pharma_supply_chain.clinical_rules_etl import (
	clean_ingredient_cell,
	import_moh_rows,
	is_plausible_ingredient_name,
	map_severity,
)
from pharma_supply_chain.interaction_rules import get_effective_rules
from pharma_supply_chain.tests.test_clinical_governance import TestClinicalIngredients


class TestMohEtlPure(TestCase):
	def test_severity_mapping_is_conservative(self):
		self.assertEqual(map_severity("Chống chỉ định phối hợp."), "Contraindicated")
		self.assertEqual(map_severity("Tránh phối hợp thuốc này với thuốc khác"), "Major")
		self.assertEqual(map_severity("Cân nhắc giảm liều và theo dõi chặt chẽ"), "Moderate")
		self.assertEqual(map_severity(""), "Major")

	def test_plausible_names_reject_groups_and_noise(self):
		self.assertTrue(is_plausible_ingredient_name("Paracetamol"))
		self.assertTrue(is_plausible_ingredient_name("Vitamin B12"))
		self.assertTrue(is_plausible_ingredient_name("Acid tranexamic"))
		self.assertFalse(is_plausible_ingredient_name("NSAID khác"))
		self.assertFalse(is_plausible_ingredient_name("Nhóm NSAID khác"))
		self.assertFalse(is_plausible_ingredient_name("Ketorola5c"))

	def test_clean_drops_watermark_debris_tokens(self):
		self.assertEqual(clean_ingredient_cell("0 Ketorolac 2 5:"), "Ketorolac")


class TestMohEtlImport(TestClinicalIngredients):
	def rows(self):
		return [
			{
				"stt": 1,
				"ingredient_a": "ZZQA Alpha",
				"ingredient_b": "ZZQA Beta",
				"page": 11,
				"mechanism": "Ức chế CYP2C9",
				"consequence": "Tăng nguy cơ xuất huyết",
				"management": "Chống chỉ định phối hợp",
			},
			{
				"stt": 2,
				"ingredient_a": "ZZQA Alpha",
				"ingredient_b": "ZZQA Beta",
				"page": 11,
				"mechanism": "Ức chế CYP2C9",
				"consequence": "Tăng nhẹ",
				"management": "Theo dõi chặt chẽ",
			},
			{
				"stt": 3,
				"ingredient_a": "ZZQA Gamma",
				"ingredient_b": "Nhóm NSAID khác",
				"page": 12,
				"mechanism": "",
				"consequence": "Tăng nguy cơ",
				"management": "Chống chỉ định phối hợp",
			},
			{
				"stt": 4,
				"ingredient_a": "ZZQA Delta",
				"ingredient_b": "ZZQA Epsilon",
				"page": 12,
				"mechanism": "",
				"consequence": "",
				"management": "",
			},
		]

	def test_import_creates_only_draft_rules_with_reject_report(self):
		report = import_moh_rows(self.rows(), source_checksum="abc123", source_version="TEST-MOH-1")
		self.assertEqual(report["rules_created"], 1)
		self.assertEqual(
			{entry["reason"] for entry in report["rejected"]},
			{"duplicate_pair_conflicting_content", "unreadable_or_group_ingredient", "incomplete_row"},
		)
		rules = frappe.get_all(
			"Pharma Interaction Rule",
			filters={"source_version": "TEST-MOH-1"},
			fields=["name", "status", "severity"],
		)
		self.assertEqual(len(rules), 1)
		self.assertEqual(rules[0].status, "Draft")
		self.assertEqual(rules[0].severity, "Contraindicated")
		rule = frappe.get_doc("Pharma Interaction Rule", rules[0].name)
		self.assertEqual(len(rule.evidence), 1)
		self.assertEqual(
			frappe.db.get_value("Pharma Interaction Evidence", rule.evidence[0].evidence, "status"), "Draft"
		)
		self.assertEqual(
			frappe.db.get_value("Pharma Active Ingredient", {"ingredient_name": "ZZQA Alpha"}, "status"),
			"Draft",
		)
		self.assertEqual(get_effective_rules(), [])

	def test_reimport_is_unchanged(self):
		import_moh_rows(self.rows()[:1], source_checksum="abc123", source_version="TEST-MOH-1")
		again = import_moh_rows(self.rows()[:1], source_checksum="abc123", source_version="TEST-MOH-1")
		self.assertEqual(again["rules_created"], 0)
		self.assertEqual(again["rules_unchanged"], 1)
		self.assertEqual(again["rejected"], [])
