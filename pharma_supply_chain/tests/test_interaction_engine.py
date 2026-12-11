"""Interaction engine core (#63): approved-rule lookup -> findings. No scan/sales wiring."""

from unittest import TestCase
from unittest.mock import patch

import frappe

from pharma_supply_chain.interaction_engine import (
	assess_scan_items,
	contraindicated_sale_blocked,
	evaluate_ingredients,
	evaluate_items,
	validate_no_contraindicated_sale,
)
from pharma_supply_chain.tests.test_clinical_governance import TestClinicalIngredients


def _rule(name, a, b, severity):
	return {
		"name": name,
		"ingredient_a": a,
		"ingredient_b": b,
		"severity": severity,
		"recommendation": "Synthetic recommendation.",
		"source": "ZZQA Source",
		"source_version": "v1",
		"effective_from": "2026-01-01",
		"effective_to": None,
		"evidence_details": [
			{
				"name": "EVD-1",
				"title": "ZZQA Evidence",
				"citation": "ZZQA citation",
				"source": "ZZQA Source",
				"source_version": "v1",
			}
		],
	}


class TestEvaluateIngredientsCore(TestCase):
	def test_findings_deduped_sorted_and_coverage_reported(self):
		rules = [
			_rule("RULE-B", "ING-B", "ING-A", "Major"),
			_rule("RULE-A", "ING-A", "ING-C", "Contraindicated"),
			_rule("RULE-B", "ING-B", "ING-A", "Major"),
		]
		with patch(
			"pharma_supply_chain.interaction_engine.get_effective_rules", return_value=rules
		) as mock_lookup:
			result = evaluate_ingredients(["ING-C", "ING-A", "ING-B", "ING-A"], on_date="2026-12-11")
		mock_lookup.assert_called_once()
		self.assertEqual(result["ingredients"], ["ING-A", "ING-B", "ING-C"])
		self.assertEqual(result["pairs_checked"], 3)
		self.assertEqual(result["pairs_with_rules"], 2)
		self.assertEqual(result["pairs_without_approved_rule"], 1)
		self.assertEqual([f["severity"] for f in result["findings"]], ["Contraindicated", "Major"])
		self.assertTrue(result["has_contraindicated"])
		self.assertTrue(result["findings"][0]["blocks_sale_by_severity"])
		self.assertEqual(result["findings"][0]["evidence"][0]["citation"], "ZZQA citation")
		self.assertEqual(result["conclusion"], "findings_present")

	def test_no_rules_never_concludes_safe(self):
		with patch("pharma_supply_chain.interaction_engine.get_effective_rules", return_value=[]):
			result = evaluate_ingredients(["ING-A", "ING-B"])
		self.assertEqual(result["findings"], [])
		self.assertEqual(result["conclusion"], "no_findings_in_approved_rules")
		self.assertNotIn("safe", result["conclusion"])

	def test_insufficient_ingredients_skips_lookup(self):
		with patch("pharma_supply_chain.interaction_engine.get_effective_rules") as mock_lookup:
			result = evaluate_ingredients(["ING-A", " "])
		mock_lookup.assert_not_called()
		self.assertEqual(result["pairs_checked"], 0)
		self.assertEqual(result["conclusion"], "insufficient_ingredients")


class TestInteractionEngineItems(TestClinicalIngredients):
	def evidence_doc(self):
		suffix = frappe.generate_hash(length=8)
		doc = frappe.get_doc(
			{
				"doctype": "Pharma Interaction Evidence",
				"title": f"ZZQA Engine Evidence {suffix}",
				"citation": f"ZZQA synthetic citation {suffix}",
				"source": "ZZQA Synthetic Reference",
				"source_version": f"v{suffix}",
				"excerpt": f"Synthetic excerpt {suffix}.",
			}
		).insert()
		return self.approve(doc)

	def approved_rule(self, first, second, evidence, severity="Major"):
		doc = frappe.get_doc(
			{
				"doctype": "Pharma Interaction Rule",
				"ingredient_a": first.name,
				"ingredient_b": second.name,
				"severity": severity,
				"recommendation": "Synthetic recommendation, not clinical advice.",
				"effective_from": "2026-01-01",
				"source": "ZZQA Synthetic Reference",
				"source_version": "rule-" + frappe.generate_hash(length=8),
				"evidence": [{"evidence": evidence.name}],
			}
		).insert()
		return self.approve(doc)

	def item_with_ingredients(self, ingredients):
		item = self.item()
		for ingredient in ingredients:
			item.append(
				"pharma_ingredients",
				{"ingredient": ingredient.name, "strength": "5mg", "review_status": "Approved"},
			)
		item.save()
		return item

	def test_evaluate_items_finds_approved_rule_with_evidence(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		evidence = self.evidence_doc()
		self.approved_rule(first, second, evidence)
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		result = evaluate_items([item_a.name, item_b.name], on_date="2026-12-11")
		self.assertTrue(result["complete"])
		self.assertEqual(result["assessment_status"], "Assessed")
		self.assertEqual(result["pairs_checked"], 1)
		self.assertEqual(len(result["findings"]), 1)
		self.assertEqual(result["findings"][0]["evidence"][0]["name"], evidence.name)
		self.assertEqual(result["findings"][0]["evidence"][0]["source_version"], evidence.source_version)

	def test_retired_rule_is_excluded_from_findings(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		rule = self.approved_rule(first, second, self.evidence_doc())
		rule.status = "Retired"
		rule.review_notes = "Synthetic retire."
		rule.save()
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		result = evaluate_items([item_a.name, item_b.name], on_date="2026-12-11")
		self.assertEqual(result["findings"], [])
		self.assertEqual(result["pairs_checked"], 1)
		self.assertEqual(result["pairs_without_approved_rule"], 1)
		self.assertEqual(result["conclusion"], "no_findings_in_approved_rules")

	def test_unmapped_item_makes_assessment_incomplete(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		self.approved_rule(first, second, self.evidence_doc(), severity="Contraindicated")
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		unmapped = self.item()
		result = evaluate_items([item_a.name, item_b.name, unmapped.name], on_date="2026-12-11")
		self.assertFalse(result["complete"])
		self.assertEqual(result["assessment_status"], "Not Assessed")
		self.assertEqual(result["unmapped_items"][0]["item"], unmapped.name)
		self.assertEqual(len(result["findings"]), 1)
		self.assertTrue(result["findings"][0]["blocks_sale_by_severity"])

	def test_multi_ingredient_items_union_pairs(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		third = self.approve(self.ingredient("ZZQA Engine C"))
		self.approved_rule(second, third, self.evidence_doc())
		combo = self.item_with_ingredients([first, second])
		single = self.item_with_ingredients([third])
		result = evaluate_items([combo.name, single.name], on_date="2026-12-11")
		self.assertEqual(result["pairs_checked"], 3)
		self.assertEqual(len(result["findings"]), 1)
		self.assertEqual(
			{result["findings"][0]["ingredient_a"], result["findings"][0]["ingredient_b"]},
			{second.name, third.name},
		)

	def test_assess_scan_items_status_and_notices(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		self.approved_rule(first, second, self.evidence_doc(), severity="Contraindicated")
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		status, notices, _findings = assess_scan_items([item_a.name, item_b.name])
		self.assertEqual(status, "Assessed")
		self.assertEqual(len(notices), 1)
		self.assertIn("Contraindicated", notices[0])
		unmapped = self.item()
		status, notices, _findings = assess_scan_items([item_a.name, unmapped.name])
		self.assertEqual(status, "Not Assessed")
		self.assertEqual(notices, [])

	def invoice_doc(self, item_codes, is_return=0):
		return frappe._dict(
			{"is_return": is_return, "items": [frappe._dict({"item_code": code}) for code in item_codes]}
		)

	def test_gate_blocks_contraindicated_by_default(self):
		self.assertTrue(contraindicated_sale_blocked())
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		self.approved_rule(first, second, self.evidence_doc(), severity="Contraindicated")
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		with self.assertRaises(frappe.ValidationError):
			validate_no_contraindicated_sale(self.invoice_doc([item_a.name, item_b.name]))

	def test_gate_disabled_return_and_unmapped_do_not_block(self):
		first = self.approve(self.ingredient("ZZQA Engine A"))
		second = self.approve(self.ingredient("ZZQA Engine B"))
		self.approved_rule(first, second, self.evidence_doc(), severity="Contraindicated")
		item_a = self.item_with_ingredients([first])
		item_b = self.item_with_ingredients([second])
		doc = self.invoice_doc([item_a.name, item_b.name])
		with patch("pharma_supply_chain.interaction_engine.contraindicated_sale_blocked", return_value=False):
			validate_no_contraindicated_sale(doc)
		validate_no_contraindicated_sale(self.invoice_doc([item_a.name, item_b.name], is_return=1))
		unmapped = self.item()
		validate_no_contraindicated_sale(self.invoice_doc([item_a.name, unmapped.name]))
