"""Finding workflow (#64) and grounded LLM summary/decision gate (#65)."""

import json
import os
from unittest.mock import patch

import frappe

from pharma_supply_chain.finding_workflow import (
	acknowledge_finding,
	create_findings_for_scan,
	generate_scan_summary,
	resolve_finding,
	validate_scan_decision_gate,
)
from pharma_supply_chain.interaction_engine import evaluate_items
from pharma_supply_chain.tests.intake_helpers import create_test_file
from pharma_supply_chain.tests.test_clinical_governance import TestClinicalIngredients

SALES_USER = "zzqa_finding_sales@test.local"


class TestFindingWorkflow(TestClinicalIngredients):
	def evidence_doc(self):
		suffix = frappe.generate_hash(length=8)
		doc = frappe.get_doc(
			{
				"doctype": "Pharma Interaction Evidence",
				"title": f"ZZQA Finding Evidence {suffix}",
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

	def item_with(self, ingredient):
		item = self.item()
		item.append(
			"pharma_ingredients",
			{"ingredient": ingredient.name, "strength": "5mg", "review_status": "Approved"},
		)
		item.save()
		return item

	def setup_pair(self, severity="Major", suffix=""):
		first = self.approve(self.ingredient(f"ZZQA Finding A{suffix}"))
		second = self.approve(self.ingredient(f"ZZQA Finding B{suffix}"))
		evidence = self.evidence_doc()
		rule = self.approved_rule(first, second, evidence, severity=severity)
		item_a = self.item_with(first)
		item_b = self.item_with(second)
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "ZZQA synthetic",
				"prescription_image": create_test_file().file_url,
				"consent_given": 1,
			}
		).insert()
		result = evaluate_items([item_a.name, item_b.name], on_date="2026-12-11")
		names = create_findings_for_scan(scan.name, result["findings"])
		return scan, names[0], evidence, rule, result["findings"]

	def sales_user(self):
		if not frappe.db.exists("User", SALES_USER):
			user = frappe.get_doc(
				{"doctype": "User", "email": SALES_USER, "first_name": "ZZQA Sales"}
			).insert(ignore_permissions=True)
			user.add_roles("Sales User")
		return SALES_USER

	def test_create_findings_idempotent_and_content_immutable(self):
		scan, name, _evidence, _rule, findings = self.setup_pair()
		again = create_findings_for_scan(scan.name, findings)
		self.assertEqual(again, [name])
		self.assertEqual(frappe.db.count("Pharma Interaction Finding", {"prescription_scan": scan.name}), 1)
		doc = frappe.get_doc("Pharma Interaction Finding", name)
		doc.recommendation = "Tampered recommendation."
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		doc = frappe.get_doc("Pharma Interaction Finding", name)
		doc.severity = "Minor"
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_transitions_require_note_and_mint_audit(self):
		_scan, name, _e, _r, _findings = self.setup_pair()
		doc = frappe.get_doc("Pharma Interaction Finding", name)
		doc.status = "Acknowledged"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		done = acknowledge_finding(name, "Dược sĩ đã rà soát.")
		self.assertEqual(done["status"], "Acknowledged")
		self.assertEqual(done["acknowledged_by"], "Administrator")
		self.assertTrue(done["acknowledged_on"])
		resolved = resolve_finding(name, "Đã xử lý theo khuyến nghị.")
		self.assertEqual(resolved["status"], "Resolved")
		self.assertEqual(resolved["resolved_by"], "Administrator")
		doc = frappe.get_doc("Pharma Interaction Finding", name)
		doc.status = "Acknowledged"
		doc.acknowledgement_note = "Quay lại."
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_sales_user_ack_minor_only(self):
		_scan, major_name, _e, _r, _f = self.setup_pair(severity="Major", suffix=" M1")
		_scan2, minor_name, _e2, _r2, _f2 = self.setup_pair(severity="Minor", suffix=" M2")
		frappe.set_user(self.sales_user())
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			acknowledge_finding(major_name, "Sales xác nhận.")
		done = acknowledge_finding(minor_name, "Sales đã ghi nhận.")
		self.assertEqual(done["status"], "Acknowledged")
		with self.assertRaises(frappe.PermissionError):
			resolve_finding(minor_name, "Sales tự resolve.")
		frappe.set_user("Administrator")

	def test_decision_gate_blocks_until_major_acknowledged(self):
		scan, name, _e, _r, _findings = self.setup_pair(severity="Major")
		with self.assertRaises(frappe.ValidationError):
			validate_scan_decision_gate(scan.name)
		acknowledge_finding(name, "Đã rà soát với dược sĩ.")
		validate_scan_decision_gate(scan.name)
		doc = frappe.get_doc("Pharma Interaction Finding", name)
		doc.status = "Escalated"
		doc.acknowledgement_note = "Cần hội chẩn thêm."
		doc.save()
		with self.assertRaises(frappe.ValidationError):
			validate_scan_decision_gate(scan.name)

	def test_external_scan_save_cannot_forge_assessment(self):
		scan, _name, _e, _r, _findings = self.setup_pair()
		doc = frappe.get_doc("Prescription Scan", scan.name)
		doc.interaction_check_status = "Assessed"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_summary_unavailable_without_api_key(self):
		scan, _name, _e, _r, _findings = self.setup_pair()
		with patch.dict(frappe.conf, {"gemini_api_key": ""}), patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
			result = generate_scan_summary(scan.name)
		self.assertEqual(result["status"], "Unavailable")
		reloaded = frappe.get_doc("Prescription Scan", scan.name)
		self.assertEqual(reloaded.ai_summary_status, "Unavailable")
		self.assertFalse(reloaded.ai_summary)

	def test_summary_valid_citations_and_trace(self):
		scan, name, _e, _r, _findings = self.setup_pair()
		captured = {}

		def fake_call(api_key, prompt, settings):
			captured["prompt"] = prompt
			return {"summary": "Tóm tắt ZZQA cho dược sĩ.", "citations": [name]}

		with (
			patch.dict(frappe.conf, {"gemini_api_key": "fixture-key"}),
			patch("pharma_supply_chain.finding_workflow._call_gemini_text", side_effect=fake_call),
		):
			result = generate_scan_summary(scan.name)
		self.assertEqual(result["status"], "Valid")
		self.assertIn(name, captured["prompt"])
		reloaded = frappe.get_doc("Prescription Scan", scan.name)
		self.assertEqual(reloaded.ai_summary_status, "Valid")
		self.assertIn(name, json.loads(reloaded.ai_summary_citations))
		trace = json.loads(reloaded.ai_summary_trace)
		self.assertEqual(trace["prompt_version"], "scan-summary-v1")
		self.assertTrue(trace["rule_versions"])

	def test_summary_invalid_citation_is_rejected(self):
		scan, _name, _e, _r, _findings = self.setup_pair()
		with (
			patch.dict(frappe.conf, {"gemini_api_key": "fixture-key"}),
			patch(
				"pharma_supply_chain.finding_workflow._call_gemini_text",
				return_value={"summary": "Tóm tắt bịa.", "citations": ["FIND-HALLUCINATED"]},
			),
		):
			result = generate_scan_summary(scan.name)
		self.assertTrue(result["status"].startswith("Rejected"))
		reloaded = frappe.get_doc("Prescription Scan", scan.name)
		self.assertTrue(reloaded.ai_summary_status.startswith("Rejected"))
