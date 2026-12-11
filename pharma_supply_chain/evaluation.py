"""Golden-dataset evaluation harness for AI Prescription Scan (AI-R7.1, #69).

The dataset in ``data/golden_cases.json`` is fully synthetic and
anonymised (``ZZQA-*`` codes, ``BN-...`` patient aliases) — no real
prescription content ever enters the repo. The harness measures the
pipelines that exist today (extraction contract, DB drug matching,
ETC flagging, FEFO inventory contract) with no external service calls,
so it can run in CI. Categories whose engines are not built yet
(deterministic interaction rules #49, RAG citations #50) are reported
as ``unsupported`` instead of silently passing.

Live run (creates/forces the synthetic ``ZZQA-*`` fixture Items):

    bench --site <site> execute pharma_supply_chain.evaluation.run_evaluation
"""

import json
from pathlib import Path

import frappe
from frappe.utils import cint, flt

DATASET_FILE = Path(__file__).resolve().parent / "data" / "golden_cases.json"

# Regression thresholds (design doc 14.2 "đề xuất, chốt sau baseline").
# The signed baseline lives in docs/evaluation-baseline.md.
THRESHOLDS = {
	"extraction_field_accuracy_min": 0.95,
	"ocr_cer_max": 0.05,
	"matching_precision_min": 0.98,
	"matching_recall_min": 0.90,
	"etc_recall_min": 1.0,
	"inventory_exact_min": 1.0,
	"rag_top1_min": 1.0,
}

UNSUPPORTED_CATEGORIES = {
	# Interaction findings are measured by the R5 suites
	# (test_interaction_engine/test_finding_workflow), not this harness.
	"interaction": "Interaction được đo bằng R5 suites (test_interaction_engine/test_finding_workflow).",
}


def load_dataset(file_path=None):
	path = Path(file_path) if file_path else DATASET_FILE
	return json.loads(path.read_text(encoding="utf-8"))


def _edit_distance(a, b):
	if a == b:
		return 0
	if not a:
		return len(b)
	if not b:
		return len(a)
	previous = list(range(len(b) + 1))
	for i, char_a in enumerate(a, start=1):
		current = [i]
		for j, char_b in enumerate(b, start=1):
			current.append(
				min(
					previous[j] + 1,
					current[j - 1] + 1,
					previous[j - 1] + (0 if char_a == char_b else 1),
				)
			)
		previous = current
	return previous[-1]


def _cer(expected, actual):
	"""Character error rate between expected and OCR-extracted text."""
	expected_norm = " ".join((expected or "").split())
	actual_norm = " ".join((actual or "").split())
	if not expected_norm and not actual_norm:
		return 0.0
	if not expected_norm:
		return 1.0
	return _edit_distance(expected_norm, actual_norm) / len(expected_norm)


def _row_value(row, key, default=None):
	if row is None:
		return default
	if isinstance(row, dict):
		return row.get(key, default)
	return getattr(row, key, default)


def _row_code(row):
	return _row_value(row, "item_code") or _row_value(row, "name")


def _norm_name(value):
	return " ".join((value or "").split()).lower()


def evaluate_cases(dataset, matcher=None, fefo_fn=None, rag_fn=None, thresholds=None):
	"""Score golden cases. ``matcher(term) -> row|None`` and
	``fefo_fn(case) -> (available_qty, batch_no|None)`` are injected so
	unit tests can run DB-free fakes while ``run_evaluation`` binds the
	real production functions.
	"""
	limits = dict(THRESHOLDS)
	limits.update(thresholds or {})
	failures = []
	unsupported = []

	field_total = field_correct = 0
	cers = []

	matching_predicted = matching_correct = matching_expected = 0
	etc_tp = etc_fp = etc_fn = 0
	inventory_total = inventory_correct = 0
	rag_total = rag_correct = 0

	for case in dataset.get("cases") or []:
		case_id = case.get("id") or "?"
		category = case.get("category") or ""

		if category in UNSUPPORTED_CATEGORIES:
			unsupported.append(
				{"id": case_id, "category": category, "reason": UNSUPPORTED_CATEGORIES[category]}
			)
			continue

		if category == "extraction":
			if case.get("expected_text") is not None:
				cers.append(_cer(case.get("expected_text"), case.get("ocr_text")))
			provided = case.get("provided_items") or []
			for index, expected in enumerate(case.get("expected_items") or []):
				got = provided[index] if index < len(provided) else {}
				field_total += 2
				if _norm_name(got.get("extracted_drug_name")) == _norm_name(
					expected.get("extracted_drug_name")
				):
					field_correct += 1
				else:
					failures.append(f"{case_id}: extracted name mismatch at item {index + 1}")
				if flt(got.get("qty")) == flt(expected.get("qty")):
					field_correct += 1
				else:
					failures.append(f"{case_id}: qty mismatch at item {index + 1}")
			continue

		if category == "matching":
			if matcher is None:
				unsupported.append(
					{"id": case_id, "category": category, "reason": "Không có matcher được truyền vào."}
				)
				continue
			expected_code = case.get("expected_item_code")
			predicted_code = _row_code(matcher(case.get("term")))
			if expected_code:
				matching_expected += 1
			if predicted_code:
				matching_predicted += 1
			if predicted_code == expected_code:
				if expected_code:
					matching_correct += 1
			else:
				failures.append(
					f"{case_id}: matched {predicted_code or 'None'} != expected {expected_code or 'None'}"
				)
			continue

		if category == "etc_flag":
			if matcher is None:
				unsupported.append(
					{"id": case_id, "category": category, "reason": "Không có matcher được truyền vào."}
				)
				continue
			for item in case.get("items") or []:
				row = matcher(item.get("term"))
				predicted_etc = bool(row) and cint(_row_value(row, "pharma_is_prescription_drug", 0)) == 1
				if item.get("expected_etc") and predicted_etc:
					etc_tp += 1
				elif item.get("expected_etc"):
					etc_fn += 1
					failures.append(f"{case_id}: missed ETC flag for {item.get('term')}")
				elif predicted_etc:
					etc_fp += 1
					failures.append(f"{case_id}: false ETC flag for {item.get('term')}")
			continue

		if category == "rag":
			if rag_fn is None:
				unsupported.append(
					{
						"id": case_id,
						"category": category,
						"reason": "Chưa truyền rag_fn; RAG thật đo bằng run_evaluation (Knowledge Base) khi đã sync.",
					}
				)
				continue
			rag_total += 1
			predicted_code = rag_fn(case)
			if predicted_code == case.get("expected_source_item_code"):
				rag_correct += 1
			else:
				failures.append(
					f"{case_id}: RAG top-1 {predicted_code or 'None'} != expected "
					f"{case.get('expected_source_item_code') or 'None'}"
				)
			continue

		if category == "inventory":
			if fefo_fn is None:
				unsupported.append(
					{
						"id": case_id,
						"category": category,
						"reason": "Chưa truyền fefo_fn; inventory thật đo bằng integration test FEFO hiện có.",
					}
				)
				continue
			inventory_total += 1
			available, batch_no = fefo_fn(case)
			if flt(available) == flt(case.get("expected_available_qty")) and batch_no == case.get(
				"expected_fefo_batch"
			):
				inventory_correct += 1
			else:
				failures.append(
					f"{case_id}: FEFO ({available}, {batch_no}) != expected "
					f"({case.get('expected_available_qty')}, {case.get('expected_fefo_batch')})"
				)
			continue

		unsupported.append(
			{"id": case_id, "category": category, "reason": "Danh mục case chưa được harness hỗ trợ."}
		)

	if matching_predicted:
		matching_precision = matching_correct / matching_predicted
	elif matching_expected:
		matching_precision = 0.0
	else:
		matching_precision = 1.0
	metrics = {
		"extraction_field_accuracy": (field_correct / field_total) if field_total else None,
		"ocr_cer_mean": (sum(cers) / len(cers)) if cers else None,
		"matching_precision": matching_precision if (matching_predicted or matching_expected) else None,
		"matching_recall": (matching_correct / matching_expected) if matching_expected else None,
		"etc_recall": (etc_tp / (etc_tp + etc_fn)) if (etc_tp + etc_fn) else None,
		"etc_false_positives": etc_fp,
		"inventory_exact_rate": (inventory_correct / inventory_total) if inventory_total else None,
		"rag_top1_accuracy": (rag_correct / rag_total) if rag_total else None,
	}

	passed = True
	if metrics["extraction_field_accuracy"] is not None and (
		metrics["extraction_field_accuracy"] < limits["extraction_field_accuracy_min"]
	):
		passed = False
	if metrics["ocr_cer_mean"] is not None and metrics["ocr_cer_mean"] > limits["ocr_cer_max"]:
		passed = False
	if metrics["matching_precision"] is not None and (
		metrics["matching_precision"] < limits["matching_precision_min"]
	):
		passed = False
	if metrics["matching_recall"] is not None and (
		metrics["matching_recall"] < limits["matching_recall_min"]
	):
		passed = False
	if metrics["etc_recall"] is not None and metrics["etc_recall"] < limits["etc_recall_min"]:
		passed = False
	if metrics["etc_false_positives"]:
		passed = False
	if metrics["inventory_exact_rate"] is not None and (
		metrics["inventory_exact_rate"] < limits["inventory_exact_min"]
	):
		passed = False
	if metrics["rag_top1_accuracy"] is not None and metrics["rag_top1_accuracy"] < limits["rag_top1_min"]:
		passed = False

	return {
		"dataset_version": dataset.get("dataset_version"),
		"passed": passed,
		"thresholds": limits,
		"metrics": metrics,
		"counts": {
			"cases": len(dataset.get("cases") or []),
			"unsupported": len(unsupported),
			"matching_expected": matching_expected,
			"matching_predicted": matching_predicted,
			"inventory_total": inventory_total,
			"rag_total": rag_total,
		},
		"unsupported": unsupported,
		"failures": failures,
	}


def ensure_synthetic_items(dataset):
	"""Create or force the synthetic ``ZZQA-*`` fixture Items (live mode only)."""
	specs = {}
	for case in dataset.get("cases") or []:
		for spec in case.get("synthetic_items") or []:
			specs[spec["item_code"]] = spec

	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	for code in sorted(specs):
		spec = specs[code]
		values = {
			"item_name": spec["item_name"],
			"item_group": item_group,
			"stock_uom": "Viên",
			"is_stock_item": 1,
			"disabled": 0,
			"pharma_active_ingredient": spec.get("ingredient") or "",
			"pharma_is_prescription_drug": cint(spec.get("is_etc")),
		}
		if not frappe.db.exists("Item", code):
			frappe.get_doc({"doctype": "Item", "item_code": code, **values}).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("Item", code, values, update_modified=False)
	return sorted(specs)


def _prepare_rag_fn(item_codes):
	"""Sync+embed+approve Knowledge docs for synthetic items; return rag_fn (#68)."""
	try:
		from pharma_supply_chain.kb_vector import search_knowledge
		from pharma_supply_chain.knowledge_base import process_document, sync_item_document
	except Exception:
		return None
	for code in item_codes:
		# ETC-flag fixtures (ZZQA-ETC*) are near-duplicates of the plain
		# items (e.g. ZZQA-ETC-CET vs ZZQA-CET-10) built for the etc_flag
		# category; indexing them would make RAG top-1 a coin flip on
		# shared name tokens, so the RAG index holds the main fixtures.
		if code.startswith("ZZQA-ETC"):
			continue
		docname = sync_item_document(code)
		if not docname:
			continue
		process_document(docname)
		doc = frappe.get_doc("Pharma Knowledge Document", docname)
		if (doc.status or "") == "Embedded":
			doc.status = "Under Review"
			doc.save(ignore_permissions=True)
			doc.status = "Approved"
			doc.review_notes = "Golden evaluation synthetic fixture."
			doc.save(ignore_permissions=True)

	def rag_fn(case):
		results = search_knowledge(case.get("question") or "", limit=1)
		return results[0].get("item_code") if results else None

	return rag_fn


def run_evaluation():
	"""Live evaluation against this site's DB (no external calls)."""
	from pharma_supply_chain.api.prescription_ai import _match_unique

	dataset = load_dataset()
	synthetic_codes = ensure_synthetic_items(dataset)
	rag_fn = _prepare_rag_fn(synthetic_codes)
	report = evaluate_cases(dataset, matcher=_match_unique, fefo_fn=None, rag_fn=rag_fn)
	frappe.logger("pharma_ai").info(
		f"Golden evaluation v{dataset.get('dataset_version')}: passed={report['passed']} "
		f"metrics={report['metrics']} unsupported={report['counts']['unsupported']}"
	)
	return report
