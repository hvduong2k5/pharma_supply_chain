"""Golden-dataset evaluation tests (AI-R7.1, #69).

The harness must be deterministic and offline: matcher/FEFO are
injected fakes here, exactly like the sibling unit tests inject rows
for ``_match_unique``/``_find_fefo_batch``. Live-mode binding is
``pharma_supply_chain.evaluation.run_evaluation``.
"""

import copy
import re
from collections import Counter
from types import SimpleNamespace
from unittest import TestCase

from pharma_supply_chain.evaluation import (
	DATASET_FILE,
	THRESHOLDS,
	_cer,
	evaluate_cases,
	load_dataset,
)


def _row(code, name, is_etc=0):
	return SimpleNamespace(
		item_code=code,
		item_name=name,
		pharma_active_ingredient="zzqa",
		pharma_is_prescription_drug=is_etc,
	)


_FAKE_ROWS = {}
for _code, _name, _etc in (
	("ZZQA-PARA-500", "ZZQA Paracetamol 500mg", 0),
	("ZZQA-IBU-400", "ZZQA Ibuprofen 400mg", 0),
	("ZZQA-CET-10", "ZZQA Golden Cetirizine 10mg", 0),
	("ZZQA-ETC-AMOX", "ZZQA ETCflag Amoxicillin 500mg", 1),
	("ZZQA-ETC-CET", "ZZQA ETCflag Cetirizine 10mg", 0),
	("ZZQA-ETC-PARA", "ZZQA ETCflag Paracetamol 500mg", 0),
):
	_FAKE_ROWS[_name] = _row(_code, _name, _etc)
	_FAKE_ROWS[_code] = _FAKE_ROWS[_name]


def _fake_matcher(term):
	# Mirror the production suffix stripping ("... (ETC)") by hand.
	cleaned = (term or "").removesuffix(" (ETC)").strip()
	return _FAKE_ROWS.get(cleaned)


def _fake_fefo(case):
	eligible = [
		b
		for b in case.get("batches") or []
		if b.get("quality_status") == "Released"
		and b.get("expiry_in_days", 0) > 0
		and (b.get("qty", 0) - b.get("reserved_qty", 0)) > 0
	]
	available = sum(b["qty"] - b["reserved_qty"] for b in eligible)
	batch = min(eligible, key=lambda b: b["expiry_in_days"])["batch_no"] if eligible else None
	return available, batch


class TestGoldenDataset(TestCase):
	"""#69: the bundled dataset is anonymised and covers every category."""

	def test_dataset_covers_all_categories(self):
		dataset = load_dataset()
		counts = Counter(case["category"] for case in dataset["cases"])
		self.assertGreaterEqual(counts["extraction"], 3)
		self.assertGreaterEqual(counts["matching"], 5)
		self.assertGreaterEqual(counts["etc_flag"], 2)
		self.assertGreaterEqual(counts["inventory"], 3)
		self.assertGreaterEqual(counts["interaction"], 1)
		self.assertGreaterEqual(counts["rag"], 2)

	def test_dataset_has_no_patient_pii(self):
		raw = DATASET_FILE.read_text(encoding="utf-8")
		self.assertIsNone(re.search(r"\b0\d{9}\b", raw), "VN phone-like number in dataset")
		self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", raw), "email in dataset")
		for case in load_dataset()["cases"]:
			self.assertTrue(case["patient_alias"].startswith("BN-"), case["id"])


class TestCer(TestCase):
	def test_identical_text_has_zero_cer(self):
		self.assertEqual(_cer("abc def", "abc def"), 0.0)
		self.assertEqual(_cer("", ""), 0.0)

	def test_single_substitution(self):
		self.assertAlmostEqual(_cer("abc", "adc"), 1 / 3)


class TestEvaluateCases(TestCase):
	def test_golden_dataset_meets_thresholds_with_fakes(self):
		report = evaluate_cases(load_dataset(), matcher=_fake_matcher, fefo_fn=_fake_fefo)
		self.assertTrue(report["passed"], report["failures"])
		metrics = report["metrics"]
		self.assertEqual(metrics["extraction_field_accuracy"], 1.0)
		self.assertGreater(metrics["ocr_cer_mean"], 0.0)  # EXT-03 has OCR typos
		self.assertLess(metrics["ocr_cer_mean"], THRESHOLDS["ocr_cer_max"])
		self.assertEqual(metrics["matching_precision"], 1.0)
		self.assertEqual(metrics["matching_recall"], 1.0)
		self.assertEqual(metrics["etc_recall"], 1.0)
		self.assertEqual(metrics["etc_false_positives"], 0)
		self.assertEqual(metrics["inventory_exact_rate"], 1.0)
		unsupported_ids = {entry["id"] for entry in report["unsupported"]}
		self.assertEqual(unsupported_ids, {"INT-01", "RAG-01", "RAG-02"})

	def test_wrong_matcher_fails_regression(self):
		def wrong_matcher(term):
			row = _fake_matcher(term)
			return _row("ZZQA-WRONG", "Wrong Item") if row else None

		report = evaluate_cases(load_dataset(), matcher=wrong_matcher, fefo_fn=_fake_fefo)
		self.assertFalse(report["passed"])
		self.assertTrue(any("MAT-01" in failure for failure in report["failures"]))

	def test_wrong_fefo_fails_regression(self):
		report = evaluate_cases(load_dataset(), matcher=_fake_matcher, fefo_fn=lambda case: (0, None))
		self.assertFalse(report["passed"])
		self.assertTrue(any("INV-01" in failure for failure in report["failures"]))

	def test_missing_matcher_reports_unsupported_not_pass(self):
		dataset = copy.deepcopy(load_dataset())
		report = evaluate_cases(dataset)
		unsupported_ids = {entry["id"] for entry in report["unsupported"]}
		self.assertIn("MAT-01", unsupported_ids)
		self.assertIn("INV-01", unsupported_ids)
		self.assertIsNone(report["metrics"]["matching_precision"])
