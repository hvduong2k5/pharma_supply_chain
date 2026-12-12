"""Governed clinical terminology. Never infer clinical approval from imported text."""

import hashlib
import re
import unicodedata

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

REVIEW_ROLES = ("System Manager", "Pharma Pharmacist")


def normalize_term(value):
	return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip().casefold()


def require_reviewer():
	frappe.only_for(list(REVIEW_ROLES))


class PharmaActiveIngredient(Document):
	def autoname(self):
		self.name = "ING-" + hashlib.sha256(normalize_term(self.ingredient_name).encode()).hexdigest()[:24]

	def validate(self):
		self.ingredient_name = str(self.ingredient_name or "").strip()
		self.normalized_name = normalize_term(self.ingredient_name)
		self.normalized_key = hashlib.sha256(self.normalized_name.encode()).hexdigest()
		if not self.normalized_name:
			frappe.throw(_("Ingredient name is required."))
		terms = {normalize_term(v) for v in (self.synonyms or "").splitlines() if normalize_term(v)}
		terms.discard(self.normalized_name)
		self.synonyms = "\n".join(sorted(terms))
		# A synonym collision is not resolved by choosing the first database row.
		for other in frappe.get_all(
			"Pharma Active Ingredient", fields=["name", "normalized_name", "synonyms"]
		):
			if other.name != self.name and (
				{self.normalized_name, *terms} & {other.normalized_name, *(other.synonyms or "").splitlines()}
			):
				frappe.throw(_("Ingredient name or synonym is already assigned to another ingredient."))
		validate_governance(self, ("ingredient_name", "normalized_name", "synonyms"))


def validate_governance(doc, content_fields):
	"""Also enforce workflow invariants on REST/ORM saves, not just Desk buttons."""
	before = doc.get_doc_before_save()
	old_status = before.status if before else "Draft"
	status = doc.status or "Draft"
	allowed = {
		"Draft": {"Draft", "Under Review"},
		"Under Review": {"Under Review", "Approved", "Rejected"},
		"Rejected": {"Rejected", "Draft"},
		"Approved": {"Approved", "Retired"},
		"Retired": {"Retired"},
	}
	if status not in allowed.get(old_status, set()):
		frappe.throw(_("Invalid clinical review transition."))
	if before and old_status in ("Approved", "Retired"):

		def content(value):
			if not isinstance(value, list):
				return "" if value is None else str(value)
			volatile = {"name", "creation", "modified", "modified_by", "owner"}
			return [
				{
					key: ("" if val is None else str(val))
					for key, val in row.as_dict().items()
					if key not in volatile and not key.startswith("_")
				}
				for row in value
			]

		if any(content(doc.get(field)) != content(before.get(field)) for field in content_fields):
			frappe.throw(_("Reviewed clinical content is immutable; create a new version."))
	if status != old_status and status in ("Approved", "Rejected", "Retired"):
		require_reviewer()
		if not (doc.review_notes or "").strip():
			frappe.throw(_("A clinical review decision requires review notes."))
		doc.reviewed_by = frappe.session.user
		doc.reviewed_on = now_datetime()
	else:
		doc.reviewed_by = before.reviewed_by if before else None
		doc.reviewed_on = before.reviewed_on if before else None
	doc.status = status


def resolve_ingredient(term, approved_only=False):
	"""Exact canonical/synonym lookup only; unknown or ambiguous input stays unresolved."""
	key = normalize_term(term)
	if not key:
		return None
	filters = {"status": "Approved"} if approved_only else {}
	matches = [
		row.name
		for row in frappe.get_all(
			"Pharma Active Ingredient", filters=filters, fields=["name", "normalized_name", "synonyms"]
		)
		if key in {row.normalized_name, *(row.synonyms or "").splitlines()}
	]
	return matches[0] if len(matches) == 1 else None


def get_item_ingredients(item_code, approved_only=True):
	"""Read every component, in stable order; no fallback to the legacy first ingredient."""
	rows = frappe.get_all(
		"Pharma Item Ingredient",
		filters={"parent": item_code, "parenttype": "Item", "parentfield": "pharma_ingredients"},
		fields=[
			"ingredient",
			"strength",
			"dosage_form",
			"route",
			"mapping_review",
			"review_status",
			"reviewed_by",
			"reviewed_on",
			"idx",
		],
		order_by="idx asc, ingredient asc",
	)
	if not approved_only:
		return rows
	# A partially approved combination must never masquerade as a complete mapping.
	if not rows or any(
		row.review_status != "Approved" or not row.reviewed_by or not row.reviewed_on for row in rows
	):
		return []
	approved = set(frappe.get_all("Pharma Active Ingredient", filters={"status": "Approved"}, pluck="name"))
	for row in rows:
		if (
			row.mapping_review
			and frappe.db.get_value("Pharma Mapping Review", row.mapping_review, "status") != "Approved"
		):
			return []
	return rows if all(row.ingredient in approved for row in rows) else []


def validate_item_ingredients(doc, method=None):
	before = doc.get_doc_before_save()
	old_rows = {row.ingredient: row for row in (before.pharma_ingredients or [])} if before else {}
	seen = set()
	if any(row.review_status == "Approved" for row in old_rows.values()):
		old_content = [
			(r.ingredient, r.strength, r.dosage_form, r.route, r.review_status)
			for r in before.pharma_ingredients
		]
		new_content = [
			(r.ingredient, r.strength, r.dosage_form, r.route, r.review_status)
			for r in doc.get("pharma_ingredients") or []
		]
		if old_content != new_content:
			require_reviewer()
	for row in doc.get("pharma_ingredients") or []:
		if row.ingredient in seen:
			frappe.throw(_("An Item cannot contain the same normalized ingredient twice."))
		seen.add(row.ingredient)
		old = old_rows.get(row.ingredient)
		unchanged = old and all(
			row.get(f) == old.get(f)
			for f in ("ingredient", "strength", "dosage_form", "route", "review_status")
		)
		if unchanged:
			row.reviewed_by, row.reviewed_on = old.reviewed_by, old.reviewed_on
		elif row.review_status == "Approved":
			require_reviewer()
			if frappe.db.get_value("Pharma Active Ingredient", row.ingredient, "status") != "Approved":
				frappe.throw(_("Only an approved ingredient can be mapped as Approved."))
			row.reviewed_by, row.reviewed_on = frappe.session.user, now_datetime()
		else:
			row.reviewed_by, row.reviewed_on = None, None


def install_ingredient_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(
		{
			"Item": [
				{
					"fieldname": "pharma_route",
					"label": "Administration Route",
					"fieldtype": "Data",
					"insert_after": "pharma_dosage_form",
				},
				{
					"fieldname": "pharma_ingredients",
					"label": "Normalized Ingredients",
					"fieldtype": "Table",
					"options": "Pharma Item Ingredient",
					"insert_after": "pharma_active_ingredient",
				},
			]
		},
		update=True,
	)


def migrate_legacy_ingredients():
	"""Keep the original text byte-for-byte; stage only unambiguous plain names."""
	if not frappe.get_meta("Item").has_field("pharma_ingredients"):
		install_ingredient_fields()
	mapped_items = set(
		frappe.get_all("Pharma Item Ingredient", filters={"parenttype": "Item"}, pluck="parent")
	)
	vocabulary = {}
	for row in frappe.get_all("Pharma Active Ingredient", fields=["name", "normalized_name", "synonyms"]):
		for term in {row.normalized_name, *(row.synonyms or "").splitlines()}:
			vocabulary.setdefault(term, set()).add(row.name)
	for item in frappe.get_all(
		"Item",
		fields=["name", "pharma_active_ingredient", "pharma_strength", "pharma_dosage_form", "pharma_route"],
	):
		text = item.pharma_active_ingredient or ""
		if not text.strip() or item.name in mapped_items:
			continue
		# Do not turn an old first-ingredient field or a chemical salt into guessed components.
		if re.search(r"[;+\n]|\d", text) or len(text.strip()) > 140:
			continue
		matches = vocabulary.get(normalize_term(text), set())
		if len(matches) > 1:
			continue
		ingredient = next(iter(matches)) if matches else None
		if not ingredient:
			ingredient = (
				frappe.get_doc(
					{
						"doctype": "Pharma Active Ingredient",
						"ingredient_name": text.strip(),
						"status": "Draft",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
			vocabulary[normalize_term(text)] = {ingredient}
		# Migration adds only a new child: saving Item would rewrite UOMs, defaults,
		# prices and other unrelated child tables thousands of times. No commits here:
		# the install/patch caller owns the transaction (including test rollback).
		frappe.get_doc(
			{
				"doctype": "Pharma Item Ingredient",
				"parent": item.name,
				"parenttype": "Item",
				"parentfield": "pharma_ingredients",
				"idx": 1,
				"ingredient": ingredient,
				"strength": item.pharma_strength,
				"dosage_form": item.pharma_dosage_form,
				"route": item.pharma_route,
				"review_status": "Pending",
			}
		).db_insert()
