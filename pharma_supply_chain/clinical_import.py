"""Catalog mapping staging (#56). Import is not pharmacist approval."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document

from pharma_supply_chain.catalog_import import CATALOG_FILE, _drug_rows
from pharma_supply_chain.clinical_data import normalize_term, require_reviewer, validate_governance

PARSER_VERSION = "clinical-mapping-v1"
STRENGTH = r"\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|µg|μg|ug|ml|IU|UI|%)\s*(?:/\s*\d*(?:[.,]\d+)?\s*(?:ml|g|mg|viên))?"


def parse_composition(text, strength=""):
	"""Conservative grammar; no guessing equivalence, salt conversions or abbreviations."""
	text = str(text or "").strip()
	if not text or re.search(r"[()+/]", text):
		raise ValueError("Missing or ambiguous composition/equivalence; manual review required")
	parts = re.split(r"[;\n]|,(?!\d)", text)
	components, seen = [], set()
	for part in parts:
		part = part.strip()
		match = re.fullmatch(rf"(.+?)\s+({STRENGTH})", part, re.IGNORECASE)
		name, dose = (match.group(1), match.group(2)) if match else (part, "")
		# B1/B12/D3 are names, but bare B2 in a list is not expanded to 'Vitamin B2'.
		if not name or re.search(r"[;,:=]|\b(?:tương ứng|equivalent|hoặc)\b", name, re.I):
			raise ValueError("Unsupported component syntax")
		without_vitamin = re.sub(r"\bvitamin\s+[a-z]\d*\b", "vitamin", name, flags=re.I)
		if re.search(r"\d", without_vitamin) or not re.fullmatch(
			r"[^\W\d_][\w\s.'\u2019\-]*", name, re.UNICODE
		):
			raise ValueError("Ambiguous component name/strength")
		key = normalize_term(name)
		if key in seen:
			raise ValueError("Duplicate normalized component")
		seen.add(key)
		components.append({"ingredient_name": name, "strength": dose})
	if (
		len(components) == 1
		and not components[0]["strength"]
		and re.fullmatch(STRENGTH, str(strength or "").strip(), re.I)
	):
		components[0]["strength"] = str(strength).strip()
	return components


class PharmaCatalogImport(Document):
	def validate(self):
		require_reviewer()
		if not self.is_new():
			frappe.throw(_("Import reports are immutable; import a new source version."))


class PharmaMappingReview(Document):
	def validate(self):
		before = self.get_doc_before_save()
		batch = frappe.db.get_value(
			"Pharma Catalog Import", self.import_batch, ["source_checksum", "source_version"], as_dict=True
		)
		if (
			not batch
			or self.source_checksum != batch.source_checksum
			or self.source_version != batch.source_version
		):
			frappe.throw(_("Mapping provenance must match its import batch."))
		if before:
			for field in (
				"import_batch",
				"source_row",
				"registration_number",
				"catalog_code",
				"raw_composition",
				"source_checksum",
				"source_version",
				"parse_error",
				"candidates",
			):
				if self.get(field) != before.get(field):
					frappe.throw(_("Source provenance is immutable."))
		validate_governance(self, ("item", "components", "composition_confirmed"))
		for row in self.components or []:
			# Mapping audit is minted by the Item hook only when actually applied.
			row.review_status = "Pending"
			row.reviewed_by = row.reviewed_on = None
		if self.status == "Approved":
			if not self.item or not self.components or not self.composition_confirmed:
				frappe.throw(_("Confirm the full source composition and select an Item before approval."))
			seen = set()
			for row in self.components:
				if (
					row.ingredient in seen
					or frappe.db.get_value("Pharma Active Ingredient", row.ingredient, "status") != "Approved"
				):
					frappe.throw(_("Every component must be unique and refer to an approved ingredient."))
				seen.add(row.ingredient)

	def on_update(self):
		before = self.get_doc_before_save()
		if self.status != "Approved" or (before and before.status == "Approved"):
			return
		item = frappe.get_doc("Item", self.item)
		item.check_permission("write")
		if any(row.review_status == "Approved" for row in item.get("pharma_ingredients") or []):
			frappe.throw(
				_("An approved mapping already exists; retire/review it explicitly before replacement.")
			)
		item.set("pharma_ingredients", [])
		for row in self.components:
			item.append(
				"pharma_ingredients",
				{field: row.get(field) for field in ("ingredient", "strength", "dosage_form", "route")},
			)
			item.pharma_ingredients[-1].update({"review_status": "Approved", "mapping_review": self.name})
		item.save()


def _vocabulary():
	vocabulary = {}
	for row in frappe.get_all("Pharma Active Ingredient", fields=["name", "normalized_name", "synonyms"]):
		for term in {row.normalized_name, *(row.synonyms or "").splitlines()}:
			vocabulary.setdefault(term, set()).add(row.name)
	return vocabulary


def import_catalog_mappings(
	file_path=None, source_version=None, limit=None, batch_size=1000, commit_batches=False
):
	"""Bench entry point; repeatable by checksum + parser/source version.

	Default has no commits: the caller owns rollback/commit (tests, install).
	For the full 54k-row catalog run via bench/background with
	``commit_batches=True``: progress commits every ``batch_size`` queue rows
	and an interrupted run resumes from the rows already queued for this batch.
	``limit`` processes at most that many new rows (sample verification).
	Does not create or alter sellable Items or infer approval from the source.
	"""
	import io

	from openpyxl import load_workbook

	require_reviewer()
	data = Path(file_path or CATALOG_FILE).read_bytes()
	checksum = hashlib.sha256(data).hexdigest()
	version = str(source_version or PARSER_VERSION)
	key = hashlib.sha256(f"{checksum}:{version}:{PARSER_VERSION}".encode()).hexdigest()
	wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
	try:
		rows = list(_drug_rows(wb))
	finally:
		wb.close()
	existing_batch = frappe.db.get_value("Pharma Catalog Import", key, ["report", "total_rows"], as_dict=True)
	# Complete only when every source row is accounted for; a limited or
	# interrupted run leaves total_rows < len(rows) and resumes below.
	if (
		existing_batch
		and existing_batch.report not in (None, "", "[]")
		and (existing_batch.total_rows or 0) >= len(rows)
	):
		return frappe.get_doc("Pharma Catalog Import", key).as_dict()
	items = frappe.get_all(
		"Item", fields=["name", "pharma_registration_number", "pharma_dosage_form", "pharma_route"]
	)
	by_code = {item.name: item for item in items}
	by_reg = {}
	for item in items:
		if normalize_term(item.pharma_registration_number):
			by_reg.setdefault(normalize_term(item.pharma_registration_number), []).append(item.name)
	regs = Counter(normalize_term(row[5]) for row in rows if row[5])
	vocabulary = _vocabulary()
	report, done_rows = [], set()
	if existing_batch:
		# Resume an interrupted import: rebuild the report from queued rows.
		for queued in frappe.get_all(
			"Pharma Mapping Review",
			filters={"import_batch": key},
			fields=["name", "source_row", "catalog_code", "registration_number", "item", "parse_error"],
			order_by="source_row asc",
		):
			done_rows.add(queued.source_row)
			report.append(
				{
					"row": queued.source_row,
					"code": queued.catalog_code,
					"registration": queued.registration_number,
					"item": queued.item,
					"review": queued.name,
					"outcome": "Rejected for automatic mapping"
					if queued.parse_error
					else "Pending pharmacist review",
					"reason": queued.parse_error or "",
				}
			)
	else:
		# Create report before linked queue rows. Report becomes immutable once saved.
		frappe.get_doc(
			{
				"doctype": "Pharma Catalog Import",
				"name": key,
				"source_checksum": checksum,
				"source_version": version,
				"parser_version": PARSER_VERSION,
				"source_file": Path(file_path or CATALOG_FILE).name,
				"report": "[]",
			}
		).insert()
	processed = 0
	for index, row in enumerate(rows, start=2):
		if index in done_rows or (limit is not None and processed >= limit):
			continue
		code, reg = str(row[1] or "").strip(), str(row[5] or "").strip()
		candidates = by_reg.get(normalize_term(reg), [])
		item = candidates[0] if len(candidates) == 1 and regs[normalize_term(reg)] == 1 else None
		if code in by_code and (
			item != code or normalize_term(by_code[code].pharma_registration_number) != normalize_term(reg)
		):
			item = None
		error = "" if item else "Registration reconciliation ambiguous, missing or conflicting"
		try:
			components = parse_composition(row[13], row[8])
		except ValueError as exc:
			components, error = [], "; ".join(part for part in (error, str(exc)) if part)
		queue = frappe.get_doc(
			{
				"doctype": "Pharma Mapping Review",
				"import_batch": key,
				"source_row": index,
				"catalog_code": code,
				"registration_number": reg,
				"raw_composition": str(row[13] or ""),
				"source_checksum": checksum,
				"source_version": version,
				"parse_error": error,
				"candidates": json.dumps(candidates),
				"item": item,
				"status": "Draft",
			}
		)
		ambiguous = False
		for component in components:
			matches = vocabulary.get(normalize_term(component["ingredient_name"]), set())
			if len(matches) > 1:
				ambiguous = True
				break
			ingredient = next(iter(matches)) if matches else None
			if not ingredient:
				ingredient = (
					frappe.get_doc(
						{
							"doctype": "Pharma Active Ingredient",
							"ingredient_name": component["ingredient_name"],
							"status": "Draft",
						}
					)
					.insert()
					.name
				)
				vocabulary[normalize_term(component["ingredient_name"])] = {ingredient}
			queue.append(
				"components",
				{
					"ingredient": ingredient,
					"strength": component["strength"],
					"dosage_form": by_code[item].pharma_dosage_form if item else "",
					"route": by_code[item].pharma_route if item else "",
					"review_status": "Pending",
				},
			)
		if ambiguous:
			queue.set("components", [])
			queue.parse_error = "; ".join(
				part for part in (error, "Ambiguous ingredient synonym; manual review required") if part
			)
			error = queue.parse_error
		queue.insert()
		report.append(
			{
				"row": index,
				"code": code,
				"registration": reg,
				"item": item,
				"review": queue.name,
				"outcome": "Rejected for automatic mapping" if error else "Pending pharmacist review",
				"reason": error,
			}
		)
		processed += 1
		if commit_batches and processed % batch_size == 0:
			frappe.db.commit()  # nosemgrep
	report.sort(key=lambda entry: entry["row"])
	# Internal finalization only; external report ORM saves are prohibited.
	frappe.db.set_value(
		"Pharma Catalog Import",
		key,
		{
			"report": json.dumps(report, ensure_ascii=False),
			"total_rows": len(report),
			"rejected_rows": sum(bool(r["reason"]) for r in report),
			"pending_rows": sum(not r["reason"] for r in report),
		},
	)
	if commit_batches:
		frappe.db.commit()  # nosemgrep
	return frappe.get_doc("Pharma Catalog Import", key).as_dict()
