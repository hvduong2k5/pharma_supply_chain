"""Database acceptance tests for #55 -> #56 -> #57, on an isolated test site only."""

import frappe
from frappe.tests import IntegrationTestCase

from pharma_supply_chain.clinical_data import get_item_ingredients, migrate_legacy_ingredients


class TestClinicalIngredients(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.local.site.startswith("test"):
			self.skipTest("Clinical integration tests require an isolated test site.")
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)

	def ingredient(self, name="ZZQA Ingredient"):
		return frappe.get_doc({"doctype": "Pharma Active Ingredient", "ingredient_name": name}).insert()

	def approve(self, doc):
		doc.status = "Under Review"
		doc.save()
		doc.status = "Approved"
		doc.review_notes = "Synthetic test fixture reviewed, not clinical advice."
		doc.save()
		return doc

	def item(self, code="ZZQA-CLINICAL", **values):
		code += "-" + frappe.generate_hash(length=8)
		return frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": "All Item Groups",
				"stock_uom": "Hộp",
				**values,
			}
		).insert()

	def test_combination_mapping_is_complete_and_audited(self):
		first = self.approve(self.ingredient("ZZQA Compound A"))
		second = self.approve(self.ingredient("ZZQA Compound B"))
		item = self.item()
		for ingredient in (second.name, first.name):
			item.append(
				"pharma_ingredients",
				{"ingredient": ingredient, "strength": "5mg", "review_status": "Approved"},
			)
		item.save()
		self.assertEqual([r.ingredient for r in get_item_ingredients(item.name)], [second.name, first.name])
		self.assertEqual(get_item_ingredients(item.name)[0].reviewed_by, "Administrator")
		item.pharma_ingredients[1].review_status = "Pending"
		item.save()
		self.assertEqual(get_item_ingredients(item.name), [])

	def test_legacy_migration_is_idempotent_and_preserves_text(self):
		text = "  ZZQA Legacy substance  "
		item = self.item(pharma_active_ingredient=text, pharma_strength="5mg")
		migrate_legacy_ingredients()
		migrate_legacy_ingredients()
		item.reload()
		self.assertEqual(item.pharma_active_ingredient, text)
		self.assertEqual(len(item.pharma_ingredients), 1)
		self.assertEqual(item.pharma_ingredients[0].review_status, "Pending")
		self.assertEqual(get_item_ingredients(item.name), [])

	def test_ambiguous_legacy_composition_is_not_split_or_overwritten(self):
		item = self.item(pharma_active_ingredient="ZZQA A; ZZQA B 5mg")
		migrate_legacy_ingredients()
		item.reload()
		self.assertFalse(item.pharma_ingredients)
		self.assertEqual(item.pharma_active_ingredient, "ZZQA A; ZZQA B 5mg")

	def test_synonym_collision_and_forged_approval_are_blocked(self):
		first = self.ingredient("ZZQA Alias A")
		first.synonyms = "zzqa shared alias"
		first.save()
		second = self.ingredient("ZZQA Alias B")
		second.synonyms = "zzqa shared alias"
		with self.assertRaises(frappe.ValidationError):
			second.save()
		first.status = "Approved"
		with self.assertRaises(frappe.ValidationError):
			first.save()

	def test_reviewed_content_is_immutable(self):
		doc = self.approve(self.ingredient())
		doc.synonyms = "new unreviewed alias"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
