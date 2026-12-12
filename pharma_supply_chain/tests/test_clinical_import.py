import json
import tempfile
from pathlib import Path
from unittest import TestCase

import frappe
from openpyxl import Workbook

from pharma_supply_chain.clinical_data import get_item_ingredients
from pharma_supply_chain.clinical_import import import_catalog_mappings, parse_composition
from pharma_supply_chain.tests.test_clinical_governance import TestClinicalIngredients


class TestCompositionParser(TestCase):
	def test_combination_and_decimal_commas(self):
		result = parse_composition("Vitamin B1 12,5mg, Vitamin B6 12,5mg, Vitamin B12 50mcg")
		self.assertEqual(len(result), 3)
		self.assertEqual(result[0]["strength"], "12,5mg")

	def test_plain_ingredient_and_single_strength(self):
		self.assertEqual(
			parse_composition("Paracetamol", "500mg"),
			[{"ingredient_name": "Paracetamol", "strength": "500mg"}],
		)

	def test_ambiguous_sources_fail_closed(self):
		for value in (
			"Vitamin B1, B2, B6, B12, PP",
			"Chymotrypsin (tương ứng 21 microkatals)",
			"A + B",
			"A 5 xyz",
			"A 5mg; A 10mg",
			"A;",
			"",
		):
			with self.subTest(value=value), self.assertRaises(ValueError):
				parse_composition(value)


class TestCatalogMappingImport(TestClinicalIngredients):
	def source(self, rows):
		directory = tempfile.TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		path = Path(directory.name) / "mapping.xlsx"
		wb = Workbook()
		ws = wb.active
		ws.title = "DanhSach"
		ws.append(["header"] * 14)
		for code, reg, composition in rows:
			row = [None] * 14
			row[1], row[2], row[5], row[13] = code, code, reg, composition
			ws.append(row)
		wb.save(path)
		wb.close()
		return str(path)

	def test_import_idempotent_and_never_approves(self):
		item = self.item(pharma_registration_number="ZZQA-REG")
		path = self.source([(item.name, "ZZQA-REG", "ZZQA Compound 5mg; ZZQA Other 10mg")])
		first = import_catalog_mappings(path)
		second = import_catalog_mappings(path)
		self.assertEqual(first.name, second.name)
		self.assertEqual(first.pending_rows, 1)
		review = frappe.get_doc("Pharma Mapping Review", json.loads(first.report)[0]["review"])
		self.assertEqual(len(review.components), 2)
		self.assertEqual(review.status, "Draft")
		self.assertEqual(get_item_ingredients(item.name), [])
		for row in review.components:
			self.approve(frappe.get_doc("Pharma Active Ingredient", row.ingredient))
		review.composition_confirmed = 1
		self.approve(review)
		self.assertEqual(len(get_item_ingredients(item.name)), 2)

	def test_limit_then_resume_completes_same_batch(self):
		item = self.item(pharma_registration_number="ZZQA-RESUME")
		path = self.source(
			[
				(item.name, "ZZQA-RESUME", "ZZQA Compound 5mg"),
				(item.name, "ZZQA-RESUME", "ZZQA Other 10mg"),
			]
		)
		partial = import_catalog_mappings(path, limit=1)
		self.assertEqual(partial.total_rows, 1)
		complete = import_catalog_mappings(path)
		self.assertEqual(complete.name, partial.name)
		self.assertEqual(complete.total_rows, 2)
		again = import_catalog_mappings(path)
		self.assertEqual(again.total_rows, 2)

	def test_ambiguous_registration_and_composition_have_reject_report(self):
		self.item(pharma_registration_number="ZZQA-DUPREG")
		self.item(pharma_registration_number="ZZQA-DUPREG")
		batch = import_catalog_mappings(self.source([("unknown", "ZZQA-DUPREG", "A (equivalent 5mg)")]))
		self.assertEqual(batch.rejected_rows, 1)
		review = frappe.get_doc("Pharma Mapping Review", json.loads(batch.report)[0]["review"])
		self.assertFalse(review.item)
		self.assertFalse(review.components)
		self.assertIn("Registration", review.parse_error)
		self.assertFalse(review.reviewed_by)
