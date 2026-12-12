"""Interaction Rule/Evidence governance (#57), isolated test site only."""

import frappe

from pharma_supply_chain.interaction_rules import export_rules, get_effective_rules, import_rules
from pharma_supply_chain.tests.test_clinical_governance import TestClinicalIngredients


class TestInteractionRules(TestClinicalIngredients):
	def evidence(self, approve=True, **overrides):
		suffix = frappe.generate_hash(length=8)
		values = {
			"title": f"ZZQA Evidence {suffix}",
			"citation": f"ZZQA synthetic source paragraph {suffix}",
			"source": "ZZQA Synthetic Reference",
			"source_version": f"v{suffix}",
			"source_url": "https://example.invalid/zzqa",
			"excerpt": f"Synthetic excerpt {suffix}: monitor the pair.",
		}
		values.update(overrides)
		doc = frappe.get_doc({"doctype": "Pharma Interaction Evidence", **values}).insert()
		return self.approve(doc) if approve else doc

	def rule(self, first, second, ev_doc, approve=True, **overrides):
		values = {
			"ingredient_a": first.name,
			"ingredient_b": second.name,
			"severity": "Moderate",
			"recommendation": "Synthetic test recommendation, not clinical advice.",
			"effective_from": "2026-01-01",
			"source": "ZZQA Synthetic Reference",
			"source_version": "rule-" + frappe.generate_hash(length=8),
			"evidence": [{"evidence": ev_doc.name}],
		}
		values.update(overrides)
		doc = frappe.get_doc({"doctype": "Pharma Interaction Rule", **values}).insert()
		return self.approve(doc) if approve else doc

	def pair(self):
		return (
			self.approve(self.ingredient("ZZQA Rule A")),
			self.approve(self.ingredient("ZZQA Rule B")),
		)

	def test_rule_requires_evidence_and_distinct_ingredients(self):
		first, second = self.pair()
		with self.assertRaises(frappe.ValidationError):
			self.rule(first, second, self.evidence(approve=False), approve=False, evidence=[])
		with self.assertRaises(frappe.ValidationError):
			self.rule(first, first, self.evidence(approve=False), approve=False)

	def test_approval_blocked_without_approved_evidence_or_ingredients(self):
		draft_a = self.ingredient("ZZQA Draft A")
		draft_b = self.ingredient("ZZQA Draft B")
		rule = self.rule(draft_a, draft_b, self.evidence(approve=False), approve=False)
		rule.status = "Under Review"
		rule.save()
		rule.status = "Approved"
		rule.review_notes = "Synthetic test."
		with self.assertRaises(frappe.ValidationError):
			rule.save()

	def test_effective_rules_only_approved_current_and_audited(self):
		first, second = self.pair()
		current = self.rule(first, second, self.evidence())
		self.rule(first, second, self.evidence(approve=False), approve=False)
		expired = self.rule(first, second, self.evidence(), approve=True, effective_to="2026-06-01")
		future = self.rule(first, second, self.evidence(), approve=True, effective_from="2027-01-01")
		names = {row.name for row in get_effective_rules(on_date="2026-12-11")}
		self.assertIn(current.name, names)
		self.assertNotIn(expired.name, names)
		self.assertNotIn(future.name, names)
		self.assertEqual(get_effective_rules(ingredients={first.name}, on_date="2026-12-11"), [])

	def test_approved_evidence_content_is_immutable(self):
		doc = self.evidence()
		doc.excerpt = "Changed after approval."
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_export_import_round_trip_stays_draft_and_is_idempotent(self):
		first, second = self.pair()
		rule = self.rule(first, second, self.evidence(), approve=False)
		payload = export_rules()
		row = next(item for item in payload["rules"] if item["source_version"] == rule.source_version)
		self.assertEqual({row["ingredient_a"], row["ingredient_b"]}, {"ZZQA Rule A", "ZZQA Rule B"})
		self.assertNotIn("reviewed_by", row)
		first_import = import_rules(payload)
		second_import = import_rules(payload)
		self.assertEqual(first_import[0]["outcome"], "Unchanged")
		self.assertEqual(second_import[0]["outcome"], "Unchanged")
		imported = frappe.get_doc("Pharma Interaction Rule", rule.name)
		self.assertEqual(imported.status, "Draft")
		self.assertFalse(imported.reviewed_by)

	def test_import_rejects_forged_audit_fields_and_rolls_back(self):
		first, second = self.pair()
		evidence = self.evidence(approve=False)
		rule = self.rule(first, second, evidence, approve=False)
		payload = export_rules()
		payload["rules"][0]["reviewed_by"] = "Administrator"
		before = frappe.db.count("Pharma Interaction Rule")
		with self.assertRaises(Exception):
			import_rules(payload)
		self.assertEqual(frappe.db.count("Pharma Interaction Rule"), before)
		self.assertEqual(frappe.get_doc("Pharma Interaction Rule", rule.name).status, "Draft")
