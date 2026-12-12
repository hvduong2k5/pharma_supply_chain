"""Offline ETL: Bộ Y tế contraindicated-interaction catalog (PDF) -> governed Draft rules (#57 data).

Source document: "Danh mục tương tác thuốc chống chỉ định trong thực hành lâm sàng
tại các cơ sở khám bệnh, chữa bệnh" (Bộ Y tế, signed PDF 29/12/2021), Bảng 3.1
per-ingredient pairs: STT | Hoạt chất 1 | Hoạt chất 2 | Cơ chế | Hậu quả | Xử trí.

Everything produced here is Draft (ingredients, evidence, rules). Nothing is
approved, and nothing is fetched at runtime: pharmacists review/approve in Desk
before any rule can be used clinically. Rows that cannot be extracted cleanly
(watermark noise, group entries such as "NSAID khác", ambiguous synonyms,
conflicting duplicates) are rejected with reasons instead of being guessed.
"""

import hashlib
import io
import re

import frappe
from frappe import _

from pharma_supply_chain.clinical_data import normalize_term, require_reviewer

MOH_SOURCE = "Bộ Y tế — Cục Quản lý Khám, chữa bệnh"
DEFAULT_EFFECTIVE_FROM = "2021-12-29"
_DEBRIS_TOKEN = re.compile(r"^[\d:/._\-\u2013\u2014+*]+$")
_VITAMIN_TOKEN = re.compile(r"vitamin\s*[a-z]\d*", re.I)
_SHORT_CODE_TOKEN = re.compile(r"\b[a-z]\d{1,2}\b", re.I)
_GROUP_PATTERNS = (" khác", " nhóm ", " hoặc ", " và các")


class _Reject(Exception):
	pass


def map_severity(management_text):
	"""Conservative severity mapping from the catalog "Xử trí" column.

	The catalog is a contraindication list, so the default is Major when the
	management prose carries no softer instruction; a pharmacist confirms the
	mapping when approving each rule.
	"""
	text = normalize_term(management_text)
	if "chống chỉ định" in text:
		return "Contraindicated"
	if any(
		phrase in text
		for phrase in (
			"tránh phối hợp",
			"không nên phối hợp",
			"cân nhắc tránh",
			"hạn chế phối hợp",
			"tránh dùng",
		)
	):
		return "Major"
	if "theo dõi" in text:
		return "Moderate"
	return "Major"


def _collapse(text):
	return re.sub(r"\s+", " ", str(text or "")).strip()


def clean_ingredient_cell(text):
	"""Drop watermark/assistant debris tokens (bare digits, stamps) from a cell."""
	tokens = [tok for tok in _collapse(text).split(" ") if tok and not _DEBRIS_TOKEN.match(tok)]
	return " ".join(tokens).strip(" _-:")


def is_plausible_ingredient_name(name):
	"""Fail closed on group entries and extraction noise masquerading as a name."""
	name = clean_ingredient_cell(name)
	if not name or len(name) > 80:
		return False
	normalized = normalize_term(name)
	if (
		normalized.startswith(("các ", "nhóm "))
		or any(p in normalized for p in _GROUP_PATTERNS)
		or "/" in name
	):
		return False
	if not re.fullmatch(r"[^\W\d_][\w\s.'\u2019\-]*", name, re.UNICODE):
		return False
	stripped = _VITAMIN_TOKEN.sub("", name)
	stripped = _SHORT_CODE_TOKEN.sub("", stripped)
	return not re.search(r"\d", stripped)


def extract_rows(pdf_bytes):
	"""Extract Bảng 3.1 rows from the MOH PDF. Returns (rows, rejects)."""
	try:
		import pdfplumber
	except ImportError:
		frappe.throw(_("Cần pdfplumber để trích xuất PDF danh mục tương tác của Bộ Y tế."))
	rows, rejects, previous = [], [], None
	with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
		for page_no, page in enumerate(pdf.pages, start=1):
			for table in page.extract_tables() or []:
				colmap, header_at = None, None
				for idx, raw_row in enumerate(table):
					cells = [normalize_term(c) for c in raw_row]
					found = {}
					for col, cell in enumerate(cells):
						if cell.startswith("stt"):
							found["stt"] = col
						elif "hoạt chất 1" in cell:
							found["a"] = col
						elif "hoạt chất 2" in cell:
							found["b"] = col
						elif cell.startswith("cơ chế"):
							found["mechanism"] = col
						elif cell.startswith("hậu quả"):
							found["consequence"] = col
						elif cell.startswith("xử trí"):
							found["management"] = col
					if len(found) == 6:
						colmap, header_at = found, idx
						break
				if colmap is None:
					continue
				width = max(colmap.values()) + 1
				for raw_row in table[header_at + 1 :]:
					cells = list(raw_row) + [""] * width
					stt_raw = _collapse(cells[colmap["stt"]])
					values = {
						key: _collapse(cells[colmap[key]])
						for key in ("mechanism", "consequence", "management")
					}
					a_raw = clean_ingredient_cell(cells[colmap["a"]])
					b_raw = clean_ingredient_cell(cells[colmap["b"]])
					if not stt_raw.isdigit():
						if previous is None:
							rejects.append({"page": page_no, "stt": stt_raw, "reason": "orphan_continuation"})
							continue
						for key, value in values.items():
							if value:
								previous[key] = _collapse(f"{previous[key]} {value}")
						if a_raw:
							previous["ingredient_a"] = _collapse(f"{previous['ingredient_a']} {a_raw}")
						if b_raw:
							previous["ingredient_b"] = _collapse(f"{previous['ingredient_b']} {b_raw}")
						continue
					row = {
						"stt": int(stt_raw),
						"ingredient_a": a_raw,
						"ingredient_b": b_raw,
						"page": page_no,
						**values,
					}
					if not is_plausible_ingredient_name(a_raw) or not is_plausible_ingredient_name(b_raw):
						rejects.append(
							{
								"page": page_no,
								"stt": row["stt"],
								"reason": "unreadable_or_group_ingredient",
								"ingredient_a": a_raw,
								"ingredient_b": b_raw,
							}
						)
						previous = None
						continue
					if not row["management"] and not row["consequence"]:
						rejects.append({"page": page_no, "stt": row["stt"], "reason": "incomplete_row"})
						previous = None
						continue
					rows.append(row)
					previous = row
	return rows, rejects


def _vocabulary():
	vocabulary = {}
	for row in frappe.get_all("Pharma Active Ingredient", fields=["name", "normalized_name", "synonyms"]):
		for term in {row.normalized_name, *(row.synonyms or "").splitlines()}:
			vocabulary.setdefault(term, set()).add(row.name)
	return vocabulary


def _rule_content_equal(existing, data):
	if {existing.ingredient_a, existing.ingredient_b} != {data["ingredient_a"], data["ingredient_b"]}:
		return False
	if sorted(r.evidence for r in existing.evidence) != sorted(e["evidence"] for e in data["evidence"]):
		return False
	for field in ("severity", "recommendation", "effective_from", "effective_to", "source", "source_version"):
		if str(existing.get(field) or "") != str(data.get(field) or ""):
			return False
	return True


def import_moh_rows(
	rows,
	source_checksum="",
	source_version=None,
	effective_from=DEFAULT_EFFECTIVE_FROM,
	commit_batches=False,
	batch_size=200,
):
	"""Create Draft ingredients/evidence/rules from parsed rows. Returns a report dict."""
	require_reviewer()
	version = source_version or f"BYT-QD-2021-{source_checksum[:12] or 'manual'}"
	vocabulary = _vocabulary()
	report = {
		"source_version": version,
		"source_checksum": source_checksum,
		"total_rows": len(rows),
		"rules_created": 0,
		"rules_unchanged": 0,
		"evidence_created": 0,
		"ingredients_created": 0,
		"rejected": [],
	}
	processed = 0
	for row in rows:
		frappe.db.savepoint("moh_etl_row")
		created_terms = []
		counts = {"rules": 0, "unchanged": 0, "evidence": 0, "ingredients": 0}
		try:
			if not is_plausible_ingredient_name(row["ingredient_a"]) or not is_plausible_ingredient_name(
				row["ingredient_b"]
			):
				raise _Reject("unreadable_or_group_ingredient")
			if not row.get("management") and not row.get("consequence"):
				raise _Reject("incomplete_row")
			resolved = []
			for raw_name in (row["ingredient_a"], row["ingredient_b"]):
				term = normalize_term(raw_name)
				matches = vocabulary.get(term, set())
				if len(matches) > 1:
					raise _Reject("ambiguous_ingredient_synonym")
				if matches:
					resolved.append(next(iter(matches)))
					continue
				doc = frappe.get_doc(
					{
						"doctype": "Pharma Active Ingredient",
						"ingredient_name": clean_ingredient_cell(raw_name),
						"status": "Draft",
					}
				).insert()
				vocabulary[term] = {doc.name}
				created_terms.append(term)
				resolved.append(doc.name)
				counts["ingredients"] += 1
			if resolved[0] == resolved[1]:
				raise _Reject("same_ingredient_pair")
			citation = (
				"Quyết định của Bộ Y tế về việc ban hành Danh mục tương tác thuốc chống chỉ định "
				f"trong thực hành lâm sàng tại cơ sở khám bệnh, chữa bệnh, Bảng 3.1 STT {row['stt']} "
				f"(PDF trang {row['page']})"
			)
			if source_checksum:
				citation += f"; file signed sha256:{source_checksum[:16]}"
			excerpt = (
				f"Cơ chế: {row['mechanism']}. Hậu quả: {row['consequence']}. Xử trí: {row['management']}"
			)
			evidence = frappe.get_doc(
				{
					"doctype": "Pharma Interaction Evidence",
					"title": f"Danh mục tương tác thuốc chống chỉ định (Bộ Y tế) — {row['ingredient_a']} x {row['ingredient_b']}",
					"citation": citation,
					"source": MOH_SOURCE,
					"source_version": version,
					"published_on": effective_from,
					"excerpt": excerpt,
					"status": "Draft",
				}
			)
			evidence.autoname()
			if frappe.db.exists(evidence.doctype, evidence.name):
				existing_evidence = frappe.get_doc(evidence.doctype, evidence.name)
				fields = (
					"title",
					"citation",
					"source",
					"source_version",
					"source_url",
					"published_on",
					"excerpt",
				)
				if any(str(existing_evidence.get(f) or "") != str(evidence.get(f) or "") for f in fields):
					raise _Reject("evidence_identity_collision")
			else:
				evidence.insert()
				counts["evidence"] += 1
			data = {
				"ingredient_a": resolved[0],
				"ingredient_b": resolved[1],
				"severity": map_severity(row["management"]),
				"recommendation": f"Hậu quả: {row['consequence']}. Xử trí: {row['management']}",
				"effective_from": effective_from,
				"source": MOH_SOURCE,
				"source_version": version,
				"evidence": [{"evidence": evidence.name}],
			}
			rule = frappe.get_doc({"doctype": "Pharma Interaction Rule", **data, "status": "Draft"})
			rule.autoname()
			if frappe.db.exists(rule.doctype, rule.name):
				if not _rule_content_equal(frappe.get_doc(rule.doctype, rule.name), data):
					raise _Reject("duplicate_pair_conflicting_content")
				counts["unchanged"] += 1
			else:
				rule.insert()
				counts["rules"] += 1
			report["rules_created"] += counts["rules"]
			report["rules_unchanged"] += counts["unchanged"]
			report["evidence_created"] += counts["evidence"]
			report["ingredients_created"] += counts["ingredients"]
		except _Reject as exc:
			frappe.db.rollback(save_point="moh_etl_row")
			for term in created_terms:
				vocabulary.pop(term, None)
			report["rejected"].append(
				{
					"stt": row.get("stt"),
					"page": row.get("page"),
					"reason": str(exc),
					"ingredient_a": row.get("ingredient_a"),
					"ingredient_b": row.get("ingredient_b"),
				}
			)
		except Exception as exc:
			frappe.db.rollback(save_point="moh_etl_row")
			for term in created_terms:
				vocabulary.pop(term, None)
			report["rejected"].append(
				{
					"stt": row.get("stt"),
					"page": row.get("page"),
					"reason": f"error: {exc}"[:200],
					"ingredient_a": row.get("ingredient_a"),
					"ingredient_b": row.get("ingredient_b"),
				}
			)
		processed += 1
		if commit_batches and processed % batch_size == 0:
			frappe.db.commit()  # nosemgrep
	if commit_batches:
		frappe.db.commit()  # nosemgrep
	return report


def import_moh_pdf(
	pdf_path=None, pdf_bytes=None, effective_from=DEFAULT_EFFECTIVE_FROM, commit_batches=False, batch_size=200
):
	"""Extract the MOH PDF and import Draft rules. Returns the combined report."""
	require_reviewer()
	if pdf_bytes is None:
		from pathlib import Path

		pdf_bytes = Path(pdf_path).read_bytes()
	checksum = hashlib.sha256(pdf_bytes).hexdigest()
	rows, extraction_rejects = extract_rows(pdf_bytes)
	report = import_moh_rows(
		rows,
		source_checksum=checksum,
		effective_from=effective_from,
		commit_batches=commit_batches,
		batch_size=batch_size,
	)
	report["extraction_rejected"] = extraction_rejects
	report["extraction_rejected_count"] = len(extraction_rejects)
	return report
