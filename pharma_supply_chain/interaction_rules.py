"""Evidence-backed, governed interaction data (#57), not the decision engine (#49)."""

import hashlib
import json
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, today

from pharma_supply_chain.clinical_data import require_reviewer, resolve_ingredient, validate_governance

EVIDENCE_FIELDS = ("title", "citation", "source", "source_version", "source_url", "published_on", "excerpt")
RULE_FIELDS = (
	"ingredient_a",
	"ingredient_b",
	"severity",
	"recommendation",
	"effective_from",
	"effective_to",
	"source",
	"source_version",
	"evidence",
)
EXCHANGE_SCHEMA = "pharma-clinical-rules-v1"


def stable_key(values):
	return hashlib.sha256(
		json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode()
	).hexdigest()


class PharmaInteractionEvidence(Document):
	def autoname(self):
		self.name = "EVD-" + stable_key([self.source, self.source_version, self.citation, self.excerpt])[:24]

	def validate(self):
		if self.source_url and urlparse(self.source_url).scheme not in ("https", "http"):
			frappe.throw(_("Evidence URL must be HTTP(S); no automatic fetching is performed."))
		if not all(
			str(self.get(field) or "").strip()
			for field in ("citation", "source", "source_version", "excerpt")
		):
			frappe.throw(_("Evidence requires a citation, source, version and supporting excerpt."))
		validate_governance(self, EVIDENCE_FIELDS)


class PharmaInteractionRule(Document):
	def autoname(self):
		self.name = (
			"RULE-"
			+ stable_key([*sorted((self.ingredient_a, self.ingredient_b)), self.source, self.source_version])[
				:24
			]
		)

	def validate(self):
		if self.ingredient_a == self.ingredient_b:
			frappe.throw(_("Interaction rules require two distinct ingredients."))
		self.ingredient_a, self.ingredient_b = sorted((self.ingredient_a, self.ingredient_b))
		self.rule_key = stable_key([self.ingredient_a, self.ingredient_b, self.source, self.source_version])
		if not self.evidence:
			frappe.throw(_("Every interaction rule must link supporting evidence, including drafts."))
		if self.effective_to and getdate(self.effective_to) < getdate(self.effective_from):
			frappe.throw(_("Effective end date cannot precede start date."))
		if len({row.evidence for row in self.evidence}) != len(self.evidence):
			frappe.throw(_("Duplicate evidence links are not allowed."))
		validate_governance(self, RULE_FIELDS)
		if self.status == "Approved":
			for ingredient in (self.ingredient_a, self.ingredient_b):
				if frappe.db.get_value("Pharma Active Ingredient", ingredient, "status") != "Approved":
					frappe.throw(_("Rule approval requires approved ingredients."))
			for row in self.evidence:
				doc = frappe.get_doc("Pharma Interaction Evidence", row.evidence)
				if not is_audited_approval(doc):
					frappe.throw(_("Rule approval requires approved, audited evidence."))


def is_audited_approval(doc):
	return doc.status == "Approved" and bool(
		doc.reviewed_by and doc.reviewed_on and (doc.review_notes or "").strip()
	)


def get_effective_rules(ingredients=None, on_date=None):
	"""Internal engine data accessor. Fail closed on retired/missing/unaudited data.

	Returns data only: does not mark a prescription assessed or make a dispensing decision.
	"""
	date = getdate(on_date or today())
	ingredients = set(ingredients) if ingredients is not None else None
	result = []
	for name in frappe.get_all(
		"Pharma Interaction Rule",
		filters={"status": "Approved", "effective_from": ["<=", date]},
		pluck="name",
		order_by="name asc",
	):
		rule = frappe.get_doc("Pharma Interaction Rule", name)
		if not is_audited_approval(rule) or (rule.effective_to and getdate(rule.effective_to) < date):
			continue
		if ingredients is not None and not {rule.ingredient_a, rule.ingredient_b}.issubset(ingredients):
			continue
		if any(
			frappe.db.get_value("Pharma Active Ingredient", ingredient, "status") != "Approved"
			for ingredient in (rule.ingredient_a, rule.ingredient_b)
		):
			continue
		evidence = []
		for row in rule.evidence:
			if not frappe.db.exists("Pharma Interaction Evidence", row.evidence):
				break
			doc = frappe.get_doc("Pharma Interaction Evidence", row.evidence)
			if not is_audited_approval(doc):
				break
			evidence.append(doc.as_dict())
		else:
			if evidence:
				data = rule.as_dict()
				data["evidence_details"] = evidence
				result.append(data)
	return result


@frappe.whitelist()
def export_rules():
	require_reviewer()
	rules, evidence = [], {}
	for name in frappe.get_list("Pharma Interaction Rule", pluck="name", limit=201, order_by="name asc"):
		if len(rules) == 200:
			frappe.throw(_("Export is limited to 200 rules; use Desk Data Export for larger catalogs."))
		doc = frappe.get_doc("Pharma Interaction Rule", name)
		doc.check_permission("read")
		row = {field: doc.get(field) for field in RULE_FIELDS if field != "evidence"}
		for field in ("ingredient_a", "ingredient_b"):
			row[field] = frappe.db.get_value("Pharma Active Ingredient", doc.get(field), "ingredient_name")
		row["evidence"] = []
		for link in doc.evidence:
			source = frappe.get_doc("Pharma Interaction Evidence", link.evidence)
			source.check_permission("read")
			key = stable_key([source.get(field) for field in EVIDENCE_FIELDS])
			evidence[key] = {field: source.get(field) for field in EVIDENCE_FIELDS}
			row["evidence"].append(key)
		row["exported_status"] = doc.status
		rules.append(row)
	return {"schema": EXCHANGE_SCHEMA, "rules": rules, "evidence": evidence}


@frappe.whitelist()
def import_rules(payload: str | dict):
	"""JSON round trip always stages Draft; never trusts imported status or audit."""
	require_reviewer()
	if isinstance(payload, str):
		if len(payload) > 2_000_000:
			frappe.throw(_("Rule import exceeds the 2 MB limit."))
		payload = json.loads(payload)
	if not isinstance(payload, dict) or payload.get("schema") != EXCHANGE_SCHEMA:
		frappe.throw(_("Unsupported clinical exchange schema."))
	rules, sources = payload.get("rules"), payload.get("evidence")
	if not isinstance(rules, list) or not isinstance(sources, dict) or len(rules) > 200 or len(sources) > 400:
		frappe.throw(_("Invalid or oversized clinical import."))
	# Savepoint protects bench callers that catch exceptions; no partial clinical import.
	frappe.db.savepoint("clinical_rule_import")
	try:
		links = {}
		for key, values in sources.items():
			if not isinstance(values, dict) or set(values) - set(EVIDENCE_FIELDS):
				frappe.throw(_("Unknown evidence fields (imported audit/status is prohibited)."))
			doc = frappe.get_doc({"doctype": "Pharma Interaction Evidence", **values, "status": "Draft"})
			doc.autoname()
			if not frappe.db.exists(doc.doctype, doc.name):
				doc.insert()
			else:
				existing = frappe.get_doc(doc.doctype, doc.name)
				if any(str(existing.get(f) or "") != str(doc.get(f) or "") for f in EVIDENCE_FIELDS):
					frappe.throw(_("Evidence identity collision; create a distinct source version."))
			links[key] = doc.name
		report = []
		for values in rules:
			if not isinstance(values, dict) or set(values) - {*RULE_FIELDS, "exported_status"}:
				frappe.throw(_("Unknown rule fields (imported audit/status is prohibited)."))
			data = {field: values.get(field) for field in RULE_FIELDS if field != "evidence"}
			for field in ("ingredient_a", "ingredient_b"):
				data[field] = resolve_ingredient(data[field])
				if not data[field]:
					frappe.throw(_("Resolve canonical ingredients before importing rules."))
			data["evidence"] = [{"evidence": links[key]} for key in values.get("evidence", [])]
			doc = frappe.get_doc({"doctype": "Pharma Interaction Rule", **data, "status": "Draft"})
			doc.autoname()
			if frappe.db.exists(doc.doctype, doc.name):
				existing = frappe.get_doc(doc.doctype, doc.name)
				for field in RULE_FIELDS:
					old = (
						sorted(r.evidence for r in existing.evidence)
						if field == "evidence"
						else str(existing.get(field) or "")
					)
					new = (
						sorted(r.evidence for r in doc.evidence)
						if field == "evidence"
						else str(doc.get(field) or "")
					)
					if old != new:
						frappe.throw(_("Rule version already exists with different content."))
				report.append({"rule": doc.name, "outcome": "Unchanged"})
			else:
				doc.insert()
				report.append({"rule": doc.name, "outcome": "Draft imported"})
		return report
	except Exception:
		frappe.db.rollback(save_point="clinical_rule_import")
		raise
