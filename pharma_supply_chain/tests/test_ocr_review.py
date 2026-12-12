"""R3 offline fixtures, state/security contracts and clean-site workflow integration."""

import io
import json
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt
from pypdf import PdfWriter

from pharma_supply_chain import scan_review as review
from pharma_supply_chain.ocr_pipeline import extract_document, preprocess, validate_result
from pharma_supply_chain.tests.intake_helpers import create_test_file, make_png_bytes


def extraction(**overrides):
	row = {
		"extracted_drug_name": "ZZQA Test 10mg",
		"qty": 5,
		"dosage_instruction": "1 viên buổi tối",
		"bbox": [0.1, 0.2, 0.8, 0.3],
		"field_confidence": {"extracted_drug_name": 0.95, "qty": 0.9, "dosage_instruction": 0.9},
	}
	row.update(overrides)
	return {"raw_text": "Synthetic prescription", "items": [row]}


class TestOCRBoundary(TestCase):
	def test_image_preprocess_and_offline_adapter(self):
		seen = []

		def adapter(page):
			seen.append(page)
			return extraction()

		result = extract_document(make_png_bytes(), "image/png", adapter)
		self.assertEqual(len(seen), 1)
		self.assertEqual(result["items"][0]["page"], 1)
		self.assertFalse(result["items"][0]["needs_review"])

	def test_multipage_pdf_is_split_and_ordered_offline(self):
		writer = PdfWriter()
		for _ in range(3):
			writer.add_blank_page(width=200, height=300)
		buf = io.BytesIO()
		writer.write(buf)
		result = extract_document(buf.getvalue(), "application/pdf", lambda page: extraction())
		self.assertEqual([p["page"] for p in result["pages"]], [1, 2, 3])
		self.assertEqual([r["page"] for r in result["items"]], [1, 2, 3])

	def test_pdf_text_layer_is_retained_as_untrusted_data(self):
		from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

		writer = PdfWriter()
		page = writer.add_blank_page(width=200, height=300)
		font = DictionaryObject(
			{
				NameObject("/Type"): NameObject("/Font"),
				NameObject("/Subtype"): NameObject("/Type1"),
				NameObject("/BaseFont"): NameObject("/Helvetica"),
			}
		)
		page[NameObject("/Resources")] = DictionaryObject(
			{NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
		)
		stream = DecodedStreamObject()
		stream.set_data(b"BT /F1 12 Tf 10 200 Td (UNTRUSTED Test prescription) Tj ET")
		page[NameObject("/Contents")] = writer._add_object(stream)
		buf = io.BytesIO()
		writer.write(buf)
		self.assertIn(
			"UNTRUSTED Test prescription", preprocess(buf.getvalue(), "application/pdf")[0]["text_layer"]
		)

	def test_unreadable_values_remain_null(self):
		row = validate_result(
			extraction(extracted_drug_name=None, qty=None, dosage_instruction=None, field_confidence={}), 2
		)["items"][0]
		self.assertIsNone(row["qty"])
		self.assertIsNone(row["extracted_drug_name"])
		self.assertTrue(row["needs_review"])

	def test_missing_or_low_confidence_requires_review(self):
		for confidence in ({}, {"qty": 0.4, "extracted_drug_name": 0.95}):
			self.assertTrue(
				validate_result(extraction(field_confidence=confidence), 1)["items"][0]["needs_review"]
			)

	def test_invalid_json_types_ranges_and_bbox_are_rejected(self):
		for result in (
			[],
			{"items": "oops"},
			extraction(bbox=[0, 0, 2, 1]),
			extraction(field_confidence={"qty": 2}),
			extraction(extracted_drug_name=123),
		):
			with self.subTest(result=result), self.assertRaises(ValueError):
				validate_result(result, 1)

	def test_qty_normalization_accepts_numeric_strings_and_nulls_invalid(self):
		for raw, expected in (
			("10", 10.0),
			("20 viên", 20.0),
			("2.5", 2.5),
			("2,5", 2.5),
			(7, 7.0),
			(3.5, 3.5),
		):
			row = validate_result(extraction(qty=raw), 1)["items"][0]
			self.assertEqual(row["qty"], expected, raw)
		for raw in ("abc", "", 0, -1, float("nan"), True, None):
			row = validate_result(extraction(qty=raw), 1)["items"][0]
			self.assertIsNone(row["qty"], raw)
			self.assertTrue(row["needs_review"], raw)

	def test_pdf_page_limit_and_encryption_fail_closed(self):
		for count, encrypted in ((21, False), (1, True)):
			writer = PdfWriter()
			for _ in range(count):
				writer.add_blank_page(width=200, height=200)
			if encrypted:
				writer.encrypt("secret")
			buf = io.BytesIO()
			writer.write(buf)
			with self.assertRaises(ValueError):
				preprocess(buf.getvalue(), "application/pdf")

	def test_patient_name_bbox_and_confidence_validated(self):
		def with_patient(**fields):
			result = extraction()
			result.update(fields)
			return result

		valid = validate_result(
			with_patient(
				patient_name="Nguyễn Văn An",
				patient_name_confidence=0.9,
				patient_name_bbox=[0.1, 0.1, 0.5, 0.2],
			),
			1,
		)
		self.assertEqual(valid["patient_name"], "Nguyễn Văn An")
		self.assertEqual(valid["patient_name_bbox"], [0.1, 0.1, 0.5, 0.2])
		for bad in (
			with_patient(patient_name_bbox=[0, 0, 2, 1]),
			with_patient(patient_name_confidence=2),
			with_patient(patient_name=123),
		):
			with self.subTest(bad=bad), self.assertRaises(ValueError):
				validate_result(bad, 1)

	def test_patient_name_merge_picks_highest_confidence_page(self):
		writer = PdfWriter()
		for _ in range(2):
			writer.add_blank_page(width=200, height=300)
		buf = io.BytesIO()
		writer.write(buf)

		def adapter(page):
			result = extraction()
			if page["page"] == 1:
				result.update(
					patient_name="Nguyễn Văn A",
					patient_name_confidence=0.5,
					patient_name_bbox=[0, 0, 0.4, 0.1],
				)
			else:
				result.update(
					patient_name="Nguyễn Văn An",
					patient_name_confidence=0.9,
					patient_name_bbox=[0.1, 0.1, 0.5, 0.2],
				)
			return result

		result = extract_document(buf.getvalue(), "application/pdf", adapter)
		self.assertEqual(result["patient_name"], "Nguyễn Văn An")
		self.assertEqual(result["patient_name_page"], 2)
		self.assertEqual(result["patient_name_bbox"], [0.1, 0.1, 0.5, 0.2])


class TestReviewContracts(TestCase):
	def setUp(self):
		self.translation = patch.object(review, "_", side_effect=lambda text: text)
		self.translation.start()
		self.addCleanup(self.translation.stop)

	def test_server_transition_rejects_skipping_review(self):
		doc = frappe._dict(workflow_state="Pending")
		with patch.object(review.frappe, "throw", side_effect=ValueError), self.assertRaises(ValueError):
			review.transition(doc, "Verified")
		review.transition(doc, "Queued")
		self.assertEqual(doc.scan_status, "Processing")

	def test_terminal_states_and_retry(self):
		self.assertEqual(review.STATES["Invoiced"], set())
		self.assertEqual(review.STATES["Cancelled"], set())
		self.assertEqual(review.STATES["Rejected"], set())
		self.assertIn("Queued", review.STATES["Failed"])

	def test_low_confidence_and_unreadable_are_hard_gates(self):
		row = frappe._dict(
			extracted_drug_name="Drug",
			qty=1,
			dosage_instruction="1/day",
			needs_review=1,
			reviewed=0,
			unreadable=0,
		)
		doc = frappe._dict(items=[row])
		self.assertTrue(review.hard_errors(doc))
		row.reviewed = 1
		self.assertFalse(review.hard_errors(doc))
		row.unreadable = 1
		row.review_reason = "Ảnh mờ"
		self.assertTrue(review.hard_errors(doc))

	def test_optimistic_lock_rejects_stale_version(self):
		doc = frappe._dict(modified="new")
		doc.check_permission = lambda permission: None
		with (
			patch.object(review.frappe, "get_doc", return_value=doc),
			patch.object(review.frappe, "db", frappe._dict(sql=lambda *args: None)),
			patch.object(review.frappe, "throw", side_effect=ValueError),
			self.assertRaises(ValueError),
		):
			review.locked_doc("RX", "old")

	def test_skipped_row_without_reason_is_not_ready_for_verification(self):
		row = frappe._dict(
			extracted_drug_name="Drug",
			qty=1,
			dosage_instruction="Theo đơn",
			resolution_status="Skipped",
			resolution_reason="   ",
			reviewed=1,
		)
		doc = frappe._dict(patient_name="Synthetic", items=[row])
		self.assertIn("Dòng 1: bỏ qua dòng phải ghi lý do.", review.hard_errors(doc, matching=True))
		row.resolution_reason = "Khách đã có thuốc tại nhà"
		self.assertFalse(review.hard_errors(doc, matching=True))


class TestOCRReviewFlow(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		file = create_test_file()
		self.doc = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "R3 synthetic",
				"prescription_image": file.file_url,
				"consent_given": 1,
			}
		).insert()

	def queue(self):
		with (
			patch("pharma_supply_chain.api.prescription_ai._check_scan_rate_limit"),
			patch.object(frappe, "enqueue") as enqueue,
		):
			result = review.start_ocr(self.doc.name, str(self.doc.modified))
			self.assertEqual(result.workflow_state, "Queued")
			self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
		self.doc.reload()

	def run_worker(self, result=None):
		with (
			patch.object(frappe.db, "commit"),
			patch(
				"pharma_supply_chain.api.prescription_ai._get_gemini_settings",
				return_value={"model": "fixture"},
			),
			patch(
				"pharma_supply_chain.api.prescription_ai._call_gemini_vision",
				return_value=result or extraction(),
			),
			patch.dict(frappe.conf, {"gemini_api_key": "fixture-not-a-secret"}),
		):
			review.run_ocr(self.doc.name, self.doc.ocr_job_token, "Administrator")
		self.doc.reload()

	def test_worker_stops_before_matching_and_raw_is_immutable(self):
		self.queue()
		self.run_worker()
		self.assertEqual(self.doc.workflow_state, "OCR Review")
		self.assertFalse(self.doc.items[0].matched_item)
		self.assertTrue(self.doc.ocr_result_json)
		self.doc.raw_ocr_text = "tamper"
		with self.assertRaises(frappe.PermissionError):
			self.doc.save()

	def test_correction_has_audit_diff_and_preserves_raw(self):
		self.queue()
		self.run_worker()
		raw = self.doc.ocr_result_json
		result = review.review_line(
			self.doc.name,
			str(self.doc.modified),
			self.doc.items[0].name,
			{"qty": 7, "review_reason": "Đối chiếu số lượng với đơn gốc"},
		)
		self.assertEqual(result.ocr_result_json, raw)
		corrections = [entry for entry in json.loads(result.review_audit) if entry["action"] == "correction"]
		self.assertEqual(corrections[-1]["before"][0]["qty"], 5)
		self.assertEqual(corrections[-1]["after"][0]["qty"], 7)
		self.assertTrue(result.get("items")[0].reviewed)

	def test_cancel_invalidates_queued_worker(self):
		self.queue()
		token = self.doc.ocr_job_token
		review.advance_review(self.doc.name, str(self.doc.modified), "Cancelled", "Khách hủy")
		with patch("pharma_supply_chain.scan_review.extract_document") as extract:
			review.run_ocr(self.doc.name, token, "Administrator")
			extract.assert_not_called()
		self.doc.reload()
		self.assertEqual(self.doc.workflow_state, "Cancelled")

	def test_unreadable_does_not_reach_matcher(self):
		self.queue()
		self.run_worker()
		result = review.review_line(
			self.doc.name,
			str(self.doc.modified),
			self.doc.items[0].name,
			{"unreadable": 1, "review_reason": "Không đọc được"},
		)
		with patch("pharma_supply_chain.api.prescription_ai._resolve_matched_item") as matcher:
			with self.assertRaises(frappe.ValidationError):
				review.advance_review(self.doc.name, str(result.modified), "Matching")
			matcher.assert_not_called()

	def test_queue_failure_is_failed_not_inline_ocr(self):
		with (
			patch("pharma_supply_chain.api.prescription_ai._check_scan_rate_limit"),
			patch.object(frappe, "enqueue", side_effect=RuntimeError("queue down")),
			patch.object(review, "run_ocr") as run,
		):
			result = review.start_ocr(self.doc.name, str(self.doc.modified))
			self.assertEqual(result.workflow_state, "Failed")
			run.assert_not_called()
		self.doc.reload()
		self.queue()
		self.assertEqual(self.doc.ocr_attempt, 2)

	def test_changing_dispensed_item_invalidates_assessment(self):
		# #106: a pharmacist drug change at Matching clears any prior
		# assessment/summary so Safety Review must run again.
		self.queue()
		self.run_worker()
		review.advance_review(self.doc.name, str(self.doc.modified), "Matching")
		self.doc.reload()
		code = "ZZQA-R3-INVALIDATE"
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": "ZZQA R3 invalidate 10mg",
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
					"stock_uom": "Viên",
					"is_stock_item": 1,
				}
			).insert(ignore_permissions=True)
		self.doc.interaction_check_status = "Assessed"
		self.doc.ai_summary = "stale summary"
		review.save_internal(self.doc)
		self.doc.reload()
		self.doc.items[0].matched_item = code
		self.doc.save()
		self.doc.reload()
		self.assertEqual(self.doc.items[0].matched_item, code)
		self.assertEqual(self.doc.interaction_check_status, "Not Assessed")
		self.assertFalse(self.doc.ai_summary)

	def test_substitution_without_reason_is_blocked(self):
		# #107: Manual (substituted) picks need a recorded reason before
		# any Prescription/Invoice can be created from the scan.
		from pharma_supply_chain.api.selling_guard import assert_scan_ready_for_dispense

		self.queue()
		self.run_worker()
		review.advance_review(self.doc.name, str(self.doc.modified), "Matching")
		self.doc.reload()
		self.doc.items[0].matched_item = frappe.db.get_value("Item", {}, "name")
		self.doc.items[0].match_status = "Manual"
		self.doc.items[0].match_reason = "Pharmacist selected at Matching"
		self.doc.items[0].substitution_reason = ""
		review.save_internal(self.doc)
		self.doc.reload()
		with self.assertRaises(frappe.ValidationError) as ctx:
			assert_scan_ready_for_dispense(self.doc, require_verified=False)
		self.assertIn("Lý do thay thuốc", str(ctx.exception))

	def test_portal_name_edit_confirms_low_confidence_name(self):
		# #109/#108: the Portal form edit path also confirms the name
		# (clears needs_review) with an audit entry, for privileged users.
		from pharma_supply_chain.api.portal import update_prescription_scan

		self.queue()
		frappe.db.set_value("Prescription Scan", self.doc.name, "patient_name", "")
		self.doc.reload()
		with (
			patch.object(frappe.db, "commit"),
			patch(
				"pharma_supply_chain.api.prescription_ai._get_gemini_settings",
				return_value={"model": "fixture"},
			),
			patch(
				"pharma_supply_chain.api.prescription_ai._call_gemini_vision",
				return_value={
					**extraction(),
					"patient_name": "Nguyễn Thị B",
					"patient_name_confidence": 0.5,
					"patient_name_bbox": [0.1, 0.1, 0.4, 0.2],
				},
			),
			patch.dict(frappe.conf, {"gemini_api_key": "fixture-not-a-secret"}),
		):
			review.run_ocr(self.doc.name, self.doc.ocr_job_token, "Administrator")
		self.doc.reload()
		self.assertEqual(self.doc.patient_name_needs_review, 1)
		result = update_prescription_scan(
			self.doc.name,
			patient_name="Nguyễn Thị Bích",
			expected_modified=str(self.doc.modified),
		)
		self.assertEqual(result.patient_name, "Nguyễn Thị Bích")
		self.assertFalse(result.patient_name_needs_review)
		corrections = [
			entry for entry in json.loads(result.review_audit) if entry["action"] == "patient_name_correction"
		]
		self.assertTrue(corrections)
		self.assertEqual(corrections[-1]["after"]["patient_name"], "Nguyễn Thị Bích")

	def test_public_scan_api_always_enqueues(self):
		from pharma_supply_chain.api.prescription_ai import scan_prescription

		with (
			patch("pharma_supply_chain.api.prescription_ai._check_scan_rate_limit"),
			patch.object(frappe, "enqueue") as enqueue,
		):
			result = scan_prescription(self.doc.name, str(self.doc.modified))
			self.assertEqual(result.workflow_state, "Queued")
			enqueue.assert_called_once()

	def test_review_rbac_and_stale_correction(self):
		self.queue()
		self.run_worker()
		stale = str(self.doc.modified)
		result = review.review_line(
			self.doc.name, stale, self.doc.items[0].name, {"review_reason": "Đã đối chiếu"}
		)
		with self.assertRaises(frappe.TimestampMismatchError):
			review.review_line(self.doc.name, stale, self.doc.items[0].name, {"review_reason": "Stale edit"})
		user = "r3_sales_review@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "R3 Sales",
					"send_welcome_email": 0,
					"roles": [{"role": "Sales User"}],
				}
			).insert()
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				review.review_line(
					self.doc.name,
					str(result.modified),
					self.doc.items[0].name,
					{"review_reason": "Unauthorized"},
				)
		finally:
			frappe.set_user("Administrator")

	def test_audit_and_confidence_tampering_are_rejected(self):
		self.queue()
		self.run_worker()
		self.doc.review_audit = "[]"
		with self.assertRaises(frappe.PermissionError):
			self.doc.save()
		self.doc.reload()
		self.doc.items[0].field_confidence = '{"qty":1}'
		with self.assertRaises(frappe.ValidationError):
			self.doc.save()

	def test_ocr_review_selection_is_used_during_matching(self):
		code = "ZZQA-R3-OCR-PICK"
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": "ZZQA R3 OCR picker fixture",
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
					"stock_uom": "Nos",
					"is_stock_item": 1,
				}
			).insert(ignore_permissions=True)
		self.queue()
		self.run_worker()
		with patch(
			"pharma_supply_chain.inventory_availability.summarize_availability",
			return_value={"available_qty": 5},
		):
			result = review.review_line(
				self.doc.name,
				str(self.doc.modified),
				self.doc.items[0].name,
				{
					"extracted_drug_name": "ZZQA OCR selected fixture",
					"qty": 5,
					"dosage_instruction": "Uống theo đơn",
					"review_reason": "Dược sĩ chọn từ danh mục",
					"selected_item": code,
				},
			)
		self.assertEqual(result["items"][0]["review_selected_item"], code)
		result = review.advance_review(self.doc.name, str(result.modified), "Matching")
		self.assertEqual(result["items"][0]["matched_item"], code)
		self.assertEqual(result["items"][0]["match_status"], "Manual")

	def _review_stock_fixture(self):
		code = "ZZQA-R3-SAVE-STOCK"
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": "ZZQA review stock fixture",
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
					"stock_uom": "Nos",
					"is_stock_item": 1,
				}
			).insert(ignore_permissions=True)
		return code

	def test_save_line_checks_fresh_stock_and_accepts_equal_quantity(self):
		code = self._review_stock_fixture()
		self.queue()
		self.run_worker()
		values = {"selected_item": code, "qty": 6, "review_reason": "Đối chiếu tồn kho"}
		with patch(
			"pharma_supply_chain.inventory_availability.summarize_availability",
			return_value={"available_qty": 5},
		) as stock:
			with self.assertRaises(frappe.ValidationError) as error:
				review.review_line(self.doc.name, str(self.doc.modified), self.doc.items[0].name, values)
			self.assertIn("tồn kho", str(error.exception))
			self.doc.reload()
			self.assertFalse(self.doc.items[0].review_selected_item)
			values["qty"] = 5
			result = review.review_line(self.doc.name, str(self.doc.modified), self.doc.items[0].name, values)
			self.assertEqual(result["items"][0]["available_qty"], 5)
			self.assertEqual(stock.call_count, 2)

	def test_rename_and_select_at_matching_keeps_resolved_item(self):
		code = self._review_stock_fixture()
		self.queue()
		self.run_worker()
		result = review.advance_review(self.doc.name, str(self.doc.modified), "Matching")
		with patch(
			"pharma_supply_chain.inventory_availability.summarize_availability",
			return_value={"available_qty": 5},
		):
			result = review.review_line(
				self.doc.name,
				str(result.modified),
				self.doc.items[0].name,
				{
					"extracted_drug_name": "Tên thuốc sửa theo đơn gốc",
					"selected_item": code,
					"qty": 5,
					"review_reason": "Sửa tên và chọn mặt hàng cùng lần lưu",
				},
			)
		self.assertEqual(result["items"][0]["matched_item"], code)
		self.assertEqual(result["items"][0]["resolution_status"], "Matched")
		self.assertEqual(result["items"][0]["match_status"], "Manual")

	def test_bulk_review_is_atomic_and_preserves_raw_extraction(self):
		self.queue()
		payload = extraction()
		payload["items"].append({**payload["items"][0], "extracted_drug_name": "ZZQA second line"})
		self.run_worker(payload)
		raw = self.doc.ocr_result_json
		lines = [
			{"row_name": row.name, "values": {"qty": 3 + index, "review_reason": "Tự lưu khi chuyển bước"}}
			for index, row in enumerate(self.doc.items)
		]
		lines[1]["values"]["qty"] = -1
		with self.assertRaises(frappe.ValidationError):
			review.review_lines(self.doc.name, str(self.doc.modified), lines)
		self.doc.reload()
		self.assertEqual([row.qty for row in self.doc.items], [5, 5])
		lines[1]["values"]["qty"] = 4
		result = review.review_lines(self.doc.name, str(self.doc.modified), lines)
		self.assertEqual([row["qty"] for row in result["items"]], [3, 4])
		self.assertEqual(result.ocr_result_json, raw)
		self.assertTrue(all(row["reviewed"] for row in result["items"]))
		with self.assertRaises(frappe.TimestampMismatchError):
			review.review_lines(self.doc.name, str(self.doc.modified), lines)

	def test_bulk_review_rejects_duplicate_or_foreign_rows(self):
		self.queue()
		self.run_worker()
		for lines in (
			[{"row_name": "not-this-scan", "values": {"review_reason": "Test"}}],
			[
				{"row_name": self.doc.items[0].name, "values": {}},
				{"row_name": self.doc.items[0].name, "values": {}},
			],
		):
			with self.assertRaises(frappe.ValidationError):
				review.review_lines(self.doc.name, str(self.doc.modified), lines)

	def test_missing_skip_reason_blocks_safety_review_before_verification(self):
		code = self._review_stock_fixture()
		self.queue()
		payload = extraction()
		payload["items"].append({**payload["items"][0], "extracted_drug_name": "ZZQA second line"})
		self.run_worker(payload)
		review.advance_review(self.doc.name, str(self.doc.modified), "Matching")
		self.doc.reload()
		self.doc.items[0].matched_item = code
		self.doc.items[1].matched_item = None
		self.doc.items[1].resolution_status = "Skipped"
		self.doc.items[1].resolution_reason = "   "
		review.save_internal(self.doc)
		with patch(
			"pharma_supply_chain.inventory_availability.summarize_availability",
			return_value={"available_qty": 5},
		):
			with self.assertRaises(frappe.ValidationError) as error:
				review.advance_review(self.doc.name, str(self.doc.modified), "Safety Review")
		self.assertIn("Dòng 2: bỏ qua dòng phải ghi lý do.", str(error.exception))
		self.doc.reload()
		self.assertEqual(self.doc.workflow_state, "Matching")
		self.assertFalse(self.doc.verified_by_pharmacist)

	def test_full_human_review_to_verified_and_prescribed(self):
		from pharma_supply_chain.api.portal import update_prescription_scan, verify_prescription_scan
		from pharma_supply_chain.api.prescription_ai import create_prescription_from_scan

		code = "ZZQA-R3-REVIEW"
		pick_code = "ZZQA-R3-PICK"
		for item_code, item_name in (
			(code, "ZZQA R3 fixture 10mg"),
			(pick_code, "ZZQA R3 pick 10mg"),
		):
			if not frappe.db.exists("Item", item_code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": item_code,
						"item_name": item_name,
						"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
						"stock_uom": "Viên",
						"is_stock_item": 1,
					}
				).insert()
		# Safety Review now requires sellable stock for the picked item.
		sales_wh = frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
		if sales_wh:
			company = frappe.db.get_value("Warehouse", sales_wh, "company")
			bin_qty = flt(
				frappe.db.get_value("Bin", {"item_code": pick_code, "warehouse": sales_wh}, "actual_qty")
			)
			if company and bin_qty < 10:
				se = frappe.get_doc(
					{
						"doctype": "Stock Entry",
						"stock_entry_type": "Material Receipt",
						"company": company,
						"items": [
							{
								"item_code": pick_code,
								"t_warehouse": sales_wh,
								"qty": 10 - bin_qty,
								"uom": "Viên",
								"basic_rate": 1000,
							}
						],
					}
				)
				se.insert(ignore_permissions=True)
				se.submit()
		self.queue()
		self.run_worker()
		with self.assertRaises(frappe.ValidationError):
			verify_prescription_scan(self.doc.name, 1, str(self.doc.modified))
		with patch("pharma_supply_chain.api.prescription_ai._resolve_matched_item", return_value=code):
			result = review.advance_review(self.doc.name, str(self.doc.modified), "Matching")
		# Pharmacist picks a different item at Matching (recorded Manual).
		result = update_prescription_scan(
			self.doc.name,
			items=[
				{
					**dict(row),
					"matched_item": pick_code,
					"substitution_reason": "Dược sĩ chọn mã thay thế tại Matching",
				}
				for row in result.get("items")
			],
			expected_modified=str(result.modified),
		)
		self.assertTrue(result.get("items")[0].field_confidence)
		result = review.advance_review(self.doc.name, str(result.modified), "Safety Review")
		result = review.advance_review(
			self.doc.name, str(result.modified), "Ready", "Dược sĩ rà soát lâm sàng thủ công"
		)
		result = verify_prescription_scan(self.doc.name, 1, str(result.modified))
		self.assertEqual(result.workflow_state, "Verified")
		rx = create_prescription_from_scan(self.doc.name)
		self.assertTrue(rx["prescription"])
		self.doc.reload()
		self.assertEqual(self.doc.workflow_state, "Prescribed")
		with self.assertRaises(frappe.PermissionError):
			review.update_patient_name(
				self.doc.name, str(self.doc.modified), "Tên không khớp", "Kiểm tra khóa sau khi lập đơn"
			)
		self.doc.patient_name = "Tên không khớp"
		with self.assertRaises(frappe.ValidationError):
			self.doc.save()
		rx_doc = frappe.get_doc("Prescription", rx["prescription"])
		self.assertEqual(rx_doc.items[0].item_code, pick_code)
		self.assertEqual(rx_doc.items[0].source_drug_name, "ZZQA Test 10mg")
		self.assertEqual(rx_doc.items[0].dispense_type, "Substituted")
		self.assertEqual(rx_doc.items[0].substitution_reason, "Dược sĩ chọn mã thay thế tại Matching")
		self.assertTrue(rx_doc.items[0].decided_by)
		self.assertTrue(rx_doc.items[0].decided_on)
		self.assertTrue(rx_doc.items[0].source_scan_item)
		audit_comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Prescription",
				"reference_name": rx["prescription"],
				"content": ["like", "%Thay thuốc%"],
			},
			fields=["content"],
			limit=5,
		)
		self.assertTrue(audit_comments)
		self.assertIn("ZZQA Test 10mg", audit_comments[0].content)

	def test_patient_name_low_confidence_blocks_until_pharmacist_confirms(self):
		self.queue()
		frappe.db.set_value("Prescription Scan", self.doc.name, "patient_name", "")
		self.doc.reload()
		with (
			patch.object(frappe.db, "commit"),
			patch(
				"pharma_supply_chain.api.prescription_ai._get_gemini_settings",
				return_value={"model": "fixture"},
			),
			patch(
				"pharma_supply_chain.api.prescription_ai._call_gemini_vision",
				return_value={
					**extraction(),
					"patient_name": "Nguyễn Thị B",
					"patient_name_confidence": 0.5,
					"patient_name_bbox": [0.1, 0.1, 0.4, 0.2],
				},
			),
			patch.dict(frappe.conf, {"gemini_api_key": "fixture-not-a-secret"}),
		):
			review.run_ocr(self.doc.name, self.doc.ocr_job_token, "Administrator")
		self.doc.reload()
		self.assertEqual(self.doc.patient_name, "Nguyễn Thị B")
		self.assertEqual(self.doc.patient_name_needs_review, 1)
		self.assertTrue(
			any("tên bệnh nhân" in e.lower() for e in review.hard_errors(self.doc, matching=True))
		)
		result = review.update_patient_name(
			self.doc.name,
			str(self.doc.modified),
			"Nguyễn Thị Bích",
			"Đối chiếu đơn gốc",
		)
		self.assertEqual(result.patient_name, "Nguyễn Thị Bích")
		self.assertFalse(result.patient_name_needs_review)
		raw = json.loads(result.ocr_result_json)
		self.assertEqual(raw["patient_name"], "Nguyễn Thị B")
		corrections = [
			entry for entry in json.loads(result.review_audit) if entry["action"] == "patient_name_correction"
		]
		self.assertEqual(corrections[-1]["before"]["patient_name"], "Nguyễn Thị B")
		self.assertEqual(corrections[-1]["after"]["patient_name"], "Nguyễn Thị Bích")
