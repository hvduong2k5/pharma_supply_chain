"""R3 state, immutable OCR and review audit. Legacy status is a compatibility projection."""

import json
import math
import time
import uuid
from contextvars import ContextVar

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, now_datetime

from pharma_supply_chain.ocr_pipeline import DATA_VERSION, PROMPT_VERSION, extract_document
from pharma_supply_chain.prescription_rag import get_drug_suggestions, interaction_reference_html

INTERNAL = ContextVar("scan_review_internal", default=False)
STATES = {
	"Pending": {"Queued", "Cancelled", "Rejected"},
	"Queued": {"OCR Running", "Failed", "Cancelled"},
	"OCR Running": {"OCR Review", "Failed", "Cancelled"},
	"OCR Review": {"Matching", "Cancelled", "Rejected"},
	"Matching": {"Safety Review", "OCR Review", "Cancelled", "Rejected"},
	"Safety Review": {"Ready", "OCR Review", "Cancelled", "Rejected"},
	"Ready": {"Verified", "OCR Review", "Cancelled", "Rejected"},
	"Verified": {"Prescribed", "Invoice Draft", "Invoiced", "OCR Review"},
	"Prescribed": {"Invoice Draft", "Invoiced"},
	"Invoice Draft": {"Invoiced", "Prescribed", "Verified"},
	"Invoiced": set(),
	"Failed": {"Queued", "Cancelled", "Rejected"},
	"Cancelled": set(),
	"Rejected": set(),
}
REVIEW_FIELDS = (
	"extracted_drug_name",
	"review_selected_item",
	"qty",
	"dosage_instruction",
	"reviewed",
	"unreadable",
	"review_reason",
	"matched_item",
	"resolution_status",
	"resolution_reason",
	"uom",
	"match_status",
	"match_score",
	"match_reason",
)
PROTECTED = (
	"raw_ocr_text",
	"ocr_result_json",
	"review_audit",
	"ocr_job_token",
	"ocr_attempt",
	"ocr_model_version",
	"ocr_prompt_version",
	"ocr_data_version",
	"patient_name_confidence",
	"patient_name_page",
	"patient_name_bbox",
	"patient_name_needs_review",
	# Interaction assessment/summary are system-written (#63/#65): external
	# scan edits must never forge an assessment or a cited summary.
	"interaction_check_status",
	"ai_interaction_warning",
	"ai_summary",
	"ai_summary_citations",
	"ai_summary_status",
	"ai_summary_model",
	"ai_summary_trace",
)


def dumps(value):
	return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def audit(doc, action: str, before=None, after=None):
	entries = json.loads(doc.get("review_audit") or "[]")
	entries.append(
		{
			"action": action,
			"actor": frappe.session.user,
			"time": str(now_datetime()),
			"attempt": cint(doc.get("ocr_attempt")),
			"before": before,
			"after": after,
		}
	)
	doc.review_audit = dumps(entries)


def row_signature(doc):
	return [{key: row.get(key) for key in REVIEW_FIELDS} for row in doc.get("items") or []]


def _normalize_patient_name(value):
	return " ".join(str(value or "").split()).casefold()


def patient_name_requires_review(doc):
	if cint(doc.get("patient_name_needs_review")):
		return True
	try:
		ocr_result = json.loads(doc.get("ocr_result_json") or "{}")
		extracted_name = (ocr_result or {}).get("patient_name")
	except (TypeError, ValueError):
		extracted_name = None
	current_name = (doc.get("patient_name") or "").strip()
	if not extracted_name or _normalize_patient_name(extracted_name) == _normalize_patient_name(current_name):
		return False
	try:
		audit_entries = json.loads(doc.get("review_audit") or "[]")
	except (TypeError, ValueError):
		audit_entries = []
	return not any(
		entry.get("action") == "patient_name_correction"
		and (entry.get("after") or {}).get("patient_name") == current_name
		for entry in audit_entries
		if isinstance(entry, dict)
	)


def apply_ocr_patient_name(doc, result):
	"""Fill patient name from OCR when empty; record confidence/page/bbox (#109)."""
	patient_name = (result or {}).get("patient_name")
	if not patient_name:
		return
	confidence = result.get("patient_name_confidence")
	doc.patient_name_confidence = confidence
	doc.patient_name_page = result.get("patient_name_page")
	bbox = result.get("patient_name_bbox")
	doc.patient_name_bbox = dumps(bbox) if bbox is not None else None
	existing_name = (doc.get("patient_name") or "").strip()
	name_mismatch = bool(
		existing_name and _normalize_patient_name(existing_name) != _normalize_patient_name(patient_name)
	)
	doc.patient_name_needs_review = 1 if confidence is None or flt(confidence) < 0.7 or name_mismatch else 0
	if not existing_name:
		doc.patient_name = patient_name


def hard_errors(doc, *, matching=False) -> list[str]:
	errors = []
	if matching and not (doc.get("patient_name") or "").strip():
		errors.append("Chưa đọc được tên bệnh nhân; Dược sĩ nhập tên sau OCR trước khi tiếp tục.")
	if patient_name_requires_review(doc):
		errors.append(
			"Tên bệnh nhân OCR độ tin cậy thấp hoặc khác tên đang dùng; Dược sĩ cần sửa/xác nhận trước khi tiếp tục."
		)
	if not doc.get("items"):
		errors.append("Không có dòng thuốc; cần nhập tay và đối chiếu đơn gốc.")
	for index, row in enumerate(doc.get("items") or [], 1):
		if cint(row.get("unreadable")):
			if not (row.get("review_reason") or "").strip():
				errors.append(f"Dòng {index}: cần lý do không đọc được.")
			errors.append(f"Dòng {index}: không đọc được, không thể tiếp tục.")
		if not (row.get("extracted_drug_name") or "").strip() or flt(row.get("qty")) <= 0:
			errors.append(f"Dòng {index}: thiếu tên thuốc/số lượng hợp lệ.")
		if not math.isfinite(flt(row.get("qty"))) or not (row.get("dosage_instruction") or "").strip():
			errors.append(f"Dòng {index}: số lượng/liều dùng chưa hợp lệ.")
		if cint(row.get("needs_review")) and not cint(row.get("reviewed")):
			errors.append(f"Dòng {index}: cần xác nhận trường confidence thấp/thiếu.")
		if matching and (not row.get("matched_item") and row.get("resolution_status") != "Skipped"):
			errors.append(f"Dòng {index}: chưa xác định thuốc.")
		if (
			matching
			and row.get("resolution_status") == "Skipped"
			and not (row.get("resolution_reason") or "").strip()
		):
			errors.append(f"Dòng {index}: bỏ qua dòng phải ghi lý do.")
		if matching and row.get("resolution_status") != "Skipped" and row.get("matched_item"):
			sales_warehouse = (
				frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
				if frappe.db.exists("DocType", "Pharmacy Settings")
				else None
			)
			if not sales_warehouse:
				errors.append(f"Dòng {index}: chưa cấu hình kho bán để kiểm tra tồn khả dụng.")
			else:
				from pharma_supply_chain.inventory_availability import summarize_availability

				available = flt(
					summarize_availability(row.get("matched_item"), sales_warehouse).get("available_qty")
				)
				qty = flt(row.get("qty"))
				if qty > available:
					errors.append(
						f"Dòng {index}: số lượng yêu cầu ({qty:g}) không được vượt quá tồn khả dụng ({available:g}) "
						"hoặc đánh dấu bỏ qua dòng thuốc."
					)
	return errors


def validate_review(doc, previous):
	"""Called on every save, including REST/Desk; read_only alone is not a security boundary."""
	if not INTERNAL.get():
		for field in PROTECTED:
			if previous:
				old = previous.get(field)
			elif doc.get("name"):
				old = frappe.db.get_value(doc.doctype, doc.name, field)
			else:
				old = None
			if (doc.get(field) or "") != (old or ""):
				frappe.throw(_("OCR/audit metadata chỉ được ghi bởi hệ thống."), frappe.PermissionError)
		if (doc.get("workflow_state") or "Pending") != (
			previous.get("workflow_state") or "Pending" if previous else "Pending"
		):
			frappe.throw(_("Dùng API chuyển trạng thái phiên quét."), frappe.PermissionError)
	if previous and previous.get("ocr_result_json"):
		# The initial raw extraction is immutable even to internal retry jobs.
		for field in ("raw_ocr_text", "ocr_result_json"):
			if doc.get(field) != previous.get(field):
				frappe.throw(_("Kết quả OCR gốc là bất biến."))
		if doc.prescription_image != previous.prescription_image:
			frappe.throw(_("Tạo phiên mới khi thay tệp đơn gốc."))
		old_rows = previous.get("items") or []
		if len(old_rows) != len(doc.get("items") or []) or {row.name for row in old_rows} != {
			row.name for row in doc.get("items") or []
		}:
			frappe.throw(_("Không được bỏ/thay dòng OCR; đánh dấu không đọc được hoặc tạo phiên mới."))
		for index, row in enumerate(doc.get("items") or []):
			old = old_rows[index] if index < len(old_rows) else None
			if not INTERNAL.get():
				if (
					old
					and row.get("matched_item") != old.get("matched_item")
					and previous.get("workflow_state") != "Matching"
				):
					frappe.throw(_("Chọn mã thuốc chỉ ở bước Matching."))
				if old and row.get("matched_item") != old.get("matched_item"):
					# #106: changing the dispensed item invalidates any prior
					# assessment/summary; Safety Review must run again.
					doc.interaction_check_status = "Not Assessed"
					doc.ai_interaction_warning = ""
					doc.ai_summary = ""
					doc.ai_summary_citations = ""
					doc.ai_summary_status = ""
					doc.ai_summary_model = ""
					doc.ai_summary_trace = ""
				for field in ("needs_review", "field_confidence", "page", "bbox"):
					if (row.get(field) or "") != (old.get(field) or "" if old else ""):
						frappe.throw(_("Không được sửa metadata confidence/trang."))
				if (row.get("review_selected_item") or "") != (
					old.get("review_selected_item") or "" if old else ""
				):
					frappe.throw(_("Dùng giao diện review OCR để chọn mặt hàng."), frappe.PermissionError)
				if row.get("reviewed") and (not old or not old.get("reviewed")):
					frappe.throw(_("Dùng API review để xác nhận dòng thuốc."))
				if (
					not INTERNAL.get()
					and old
					and any(
						row.get(k) != old.get(k) for k in ("extracted_drug_name", "qty", "dosage_instruction")
					)
				):
					row.reviewed = 0
					row.needs_review = 1
			if row.get("unreadable") and not (row.get("review_reason") or "").strip():
				frappe.throw(_("Không đọc được phải ghi lý do."))
			if row.get("matched_item") and (
				row.get("unreadable") or (row.get("needs_review") and not row.get("reviewed"))
			):
				frappe.throw(_("Không khớp thuốc trước khi review trường chưa chắc chắn."))
		if row_signature(doc) != row_signature(previous):
			if previous.get("workflow_state") in ("Queued", "OCR Running", "Cancelled", "Rejected"):
				frappe.throw(_("Không sửa phiên đang chạy hoặc đã kết thúc."))
			audit(doc, "correction", row_signature(previous), row_signature(doc))
		if doc.verified_by_pharmacist and not previous.verified_by_pharmacist:
			if doc.get("workflow_state") != "Ready" or hard_errors(doc, matching=True):
				frappe.throw(_("Hoàn tất OCR, matching và safety review trước khi xác minh."))
		if previous.verified_by_pharmacist and not doc.verified_by_pharmacist:
			doc.workflow_state = "OCR Review"
		elif doc.verified_by_pharmacist:
			doc.workflow_state = (
				"Invoiced"
				if doc.scan_status == "Invoiced"
				else (
					"Invoice Draft"
					if doc.scan_status == "Invoice Draft"
					else ("Prescribed" if doc.prescription else "Verified")
				)
			)
	if previous and doc.get("workflow_state") != previous.get("workflow_state"):
		audit(doc, "transition", previous.get("workflow_state"), doc.get("workflow_state"))
	if previous and previous.get("ocr_attempt"):
		if doc.prescription_image != previous.prescription_image:
			frappe.throw(_("Tệp gốc đã khóa khi bắt đầu OCR."))
		if not INTERNAL.get() and doc.scan_status != previous.scan_status:
			if not doc.verified_by_pharmacist or not (doc.prescription or doc.sales_invoice):
				frappe.throw(_("Không được sửa trực tiếp trạng thái OCR."))


def save_internal(doc):
	token = INTERNAL.set(True)
	try:
		doc.save()
	finally:
		INTERNAL.reset(token)


def locked_doc(name: str, expected_modified: str):
	if not expected_modified:
		frappe.throw(_("Thiếu phiên bản modified; tải lại phiên quét."))
	frappe.db.sql("SELECT name FROM `tabPrescription Scan` WHERE name=%s FOR UPDATE", (name,))
	doc = frappe.get_doc("Prescription Scan", name)
	doc.check_permission("write")
	if str(doc.modified) != str(expected_modified):
		frappe.throw(_("Phiên quét đã thay đổi; tải lại trước khi lưu."), frappe.TimestampMismatchError)
	return doc


def transition(doc, target: str):
	current = doc.get("workflow_state") or "Pending"
	if target not in STATES.get(current, set()):
		frappe.throw(_("Chuyển trạng thái không hợp lệ: {0} → {1}").format(current, target))
	doc.workflow_state = target
	if target in ("Queued", "OCR Running"):
		doc.scan_status = "Processing"
	elif target in ("Failed", "Cancelled"):
		doc.scan_status = target
	elif target == "Rejected":
		doc.scan_status = "Cancelled"
	else:
		doc.scan_status = "Scanned"


@frappe.whitelist(methods=["POST"])
def start_ocr(name: str, expected_modified: str):
	from pharma_supply_chain.api import prescription_ai as ai

	doc = locked_doc(name, expected_modified)
	if frappe.session.user != "Administrator" and not {
		"Pharma Pharmacist",
		"Sales User",
		"System Manager",
	}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Quản lý chỉ được xem phiên quét đơn thuốc, không chạy quét AI."),
			frappe.PermissionError,
		)
	if not ai._ai_scan_enabled():
		frappe.throw(_("Quét AI đang tắt."))
	if doc.prescription or doc.sales_invoice or doc.verified_by_pharmacist or doc.get("ocr_result_json"):
		frappe.throw(_("Phiên đã có kết quả/đơn/hóa đơn; tạo phiên mới để quét lại."))
	ai.validate_consent(doc.consent_given)
	ai._check_scan_rate_limit()
	transition(doc, "Queued")
	doc.ocr_job_token = str(uuid.uuid4())
	doc.ocr_attempt = cint(doc.get("ocr_attempt")) + 1
	doc.ai_scan_error = ""
	save_internal(doc)
	try:
		frappe.enqueue(
			"pharma_supply_chain.scan_review.run_ocr",
			queue="long",
			timeout=1200,
			enqueue_after_commit=True,
			name=name,
			job_token=doc.ocr_job_token,
			actor=frappe.session.user,
		)
	except Exception:
		transition(doc, "Failed")
		doc.ai_scan_error = "Không thể xếp hàng OCR. Hãy thử lại."
		save_internal(doc)
	return doc.as_dict()


def run_ocr(name: str, job_token: str, actor: str):
	from pharma_supply_chain.api import prescription_ai as ai

	# Frappe's execute_job restores the enqueueing user before calling us.
	# Never impersonate an actor supplied by a job/API payload.
	if frappe.session.user != actor:
		frappe.throw(_("OCR worker actor mismatch."), frappe.PermissionError)
	started_at = time.monotonic()
	key = None
	frappe.db.sql("SELECT name FROM `tabPrescription Scan` WHERE name=%s FOR UPDATE", (name,))
	doc = frappe.get_doc("Prescription Scan", name)
	doc.check_permission("write")
	if doc.get("workflow_state") != "Queued" or doc.ocr_job_token != job_token:
		return
	transition(doc, "OCR Running")
	save_internal(doc)
	# Worker-only transaction boundary: release the row lock BEFORE remote OCR,
	# so another HTTP transaction can cancel it. The final write locks/rechecks token.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	try:
		if not ai._ai_scan_enabled():
			raise ValueError("AI disabled")
		ai.validate_consent(doc.consent_given)
		settings = ai._get_gemini_settings()
		data, mime = ai._load_image_bytes(
			doc.prescription_image, target_doctype="Prescription Scan", target_name=name, settings=settings
		)
		key = frappe.conf.get("gemini_api_key") or ai.os.environ.get("GEMINI_API_KEY")

		def adapter(page):
			if key:
				return ai._call_gemini_vision(
					key, page["bytes"], page["mime"], settings, text_layer=page["text_layer"]
				)
			# Explicitly labelled demo output, never disguised as actual OCR.
			return ai._mock_scan_result()

		result = extract_document(data, mime, adapter)
		error = None
	except Exception as exc:
		result = None
		error = ai._sanitize_ai_error(exc, api_key=key, doc=doc)
	frappe.db.sql("SELECT name FROM `tabPrescription Scan` WHERE name=%s FOR UPDATE", (name,))
	doc = frappe.get_doc("Prescription Scan", name)
	if doc.get("workflow_state") != "OCR Running" or doc.ocr_job_token != job_token:
		return  # stale/duplicate/cancelled worker cannot publish
	doc.ai_latency_ms = int((time.monotonic() - started_at) * 1000)
	if error:
		transition(doc, "Failed")
		doc.ai_scan_error = error
	else:
		doc.ocr_model_version = settings.get("model") if key else "offline-demo"
		doc.ai_mode = f"Gemini Live ({doc.ocr_model_version})" if key else "Mock Fallback"
		doc.ocr_prompt_version = PROMPT_VERSION
		doc.ocr_data_version = DATA_VERSION
		doc.raw_ocr_text = result["raw_text"]
		apply_ocr_patient_name(doc, result)
		doc.ocr_result_json = dumps(result)
		doc.set("items", [])
		for row in result["items"]:
			try:
				match_result = ai.match_drug(row.get("extracted_drug_name") or "", limit=5)
				sales_warehouse = (
					frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
					if frappe.db.exists("DocType", "Pharmacy Settings")
					else None
				)
				candidates = get_drug_suggestions(
					row.get("extracted_drug_name") or "",
					match_result["candidates"],
					selected_code=None,
					warehouse=sales_warehouse,
					required_qty=flt(row.get("qty")),
				)
			except Exception:
				# Catalog suggestions are optional during OCR; a matching service error
				# must not discard a successful text extraction.
				match_result = {"status": "No Match", "score": 0, "reason": "", "candidates": []}
				candidates = []
			doc.append(
				"items",
				{
					**row,
					"needs_review": int(row["needs_review"]),
					"field_confidence": dumps(row["field_confidence"]),
					"bbox": dumps(row["bbox"]),
					"matched_item": None,
					"candidate_items": dumps(candidates) if candidates else "",
					"match_status": match_result.get("status") or "No Match",
					"match_score": cint(match_result.get("score")),
					"match_reason": match_result.get("reason") or "",
					"resolution_status": "Unresolved",
				},
			)
		transition(doc, "OCR Review")
		audit(
			doc,
			"extraction",
			after={
				"model": doc.ocr_model_version,
				"prompt": PROMPT_VERSION,
				"data": DATA_VERSION,
				"source_sha256": doc.source_file_sha256,
			},
		)
	save_internal(doc)


def expire_stale_jobs():
	"""Recover jobs lost after transaction commit/worker crash without publishing stale OCR."""
	cutoff = add_to_date(now_datetime(), minutes=-30)
	for name in frappe.get_all(
		"Prescription Scan",
		filters={"workflow_state": ["in", ["Queued", "OCR Running"]], "modified": ["<", cutoff]},
		pluck="name",
	):
		frappe.db.sql("SELECT name FROM `tabPrescription Scan` WHERE name=%s FOR UPDATE", (name,))
		doc = frappe.get_doc("Prescription Scan", name)
		if doc.workflow_state not in ("Queued", "OCR Running") or doc.modified >= cutoff:
			continue
		transition(doc, "Failed")
		doc.ocr_job_token = ""
		doc.ai_scan_error = "OCR job hết thời gian chờ; có thể thử lại."
		save_internal(doc)


@frappe.whitelist(methods=["POST"])
def review_line(name: str, expected_modified: str, row_name: str, values: str | dict):
	return review_lines(name, expected_modified, [{"row_name": row_name, "values": values}])


@frappe.whitelist(methods=["POST"])
def review_lines(name: str, expected_modified: str, lines: str | list):
	"""Save pending OCR edits together; never persist only half a reviewed form."""
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	doc = locked_doc(name, expected_modified)
	if doc.get("workflow_state") not in ("OCR Review", "Matching"):
		frappe.throw(_("Chỉ sửa OCR ở bước Kiểm tra OCR hoặc Đối chiếu thuốc."))
	lines = json.loads(lines) if isinstance(lines, str) else lines
	if not isinstance(lines, list) or not lines or len(lines) > len(doc.items):
		frappe.throw(_("Danh sách dòng review không hợp lệ."))
	seen = set()
	for line in lines:
		if not isinstance(line, dict) or set(line) != {"row_name", "values"}:
			frappe.throw(_("Dòng review không hợp lệ."))
		row_name = line["row_name"]
		if not isinstance(row_name, str) or row_name in seen:
			frappe.throw(_("Định danh dòng review không hợp lệ hoặc bị trùng."))
		seen.add(row_name)
		_apply_review_line(doc, row_name, line["values"])
	save_internal(doc)
	return doc.as_dict()


def _apply_review_line(doc, row_name, values):
	values = json.loads(values) if isinstance(values, str) else values
	if not isinstance(values, dict) or set(values) - {
		"extracted_drug_name",
		"qty",
		"dosage_instruction",
		"unreadable",
		"review_reason",
		"selected_item",
	}:
		frappe.throw(_("Trường review không hợp lệ."))
	row = next((row for row in doc.items if row.name == row_name), None)
	if row is None:
		frappe.throw(_("Dòng thuốc không tồn tại."))
	previous_drug_name = row.get("extracted_drug_name") or ""
	if "selected_item" in values:
		raw_selected_item = values.get("selected_item")
		if raw_selected_item is not None and not isinstance(raw_selected_item, str):
			frappe.throw(_("Mặt hàng đã chọn không hợp lệ."))
		selected_item = (raw_selected_item or "").strip()
		if selected_item:
			disabled = frappe.db.get_value("Item", selected_item, "disabled")
			if disabled is None or cint(disabled):
				frappe.throw(_("Mặt hàng đã chọn không tồn tại hoặc đã bị vô hiệu hóa."))
		row.review_selected_item = selected_item or None
	for key, value in values.items():
		if key == "selected_item":
			continue
		if key in ("extracted_drug_name", "dosage_instruction", "review_reason") and (
			value is not None and (not isinstance(value, str) or len(value) > 2000)
		):
			frappe.throw(_("Giá trị review không hợp lệ."))
		if (
			key == "qty"
			and value is not None
			and (
				isinstance(value, bool)
				or not isinstance(value, (int, float))
				or not math.isfinite(value)
				or value <= 0
			)
		):
			frappe.throw(_("Số lượng review phải là số dương hữu hạn."))
		row.set(key, value)
	if not (row.get("review_reason") or "").strip():
		frappe.throw(_("Ghi lý do sửa/xác nhận/không đọc được."))
	row.reviewed = 0 if cint(row.get("unreadable")) else 1
	if (row.get("extracted_drug_name") or "") != previous_drug_name:
		row.matched_item = None
		# A selection made in this same review call was chosen against the
		# new name; only clear selections from earlier calls on rename.
		if "selected_item" not in values:
			row.review_selected_item = None
		row.resolution_status = "Unresolved"
		row.resolution_reason = None
		row.match_status = "No Match"
		row.match_score = 0
		row.match_reason = None
		row.suggested_batch = None
		row.batch_expiry = None
		row.available_qty = 0
	if doc.get("workflow_state") == "Matching":
		selected_item = row.get("review_selected_item") or (
			row.get("matched_item") if "selected_item" not in values else None
		)
		row.matched_item = selected_item or None
		row.resolution_status = "Matched" if selected_item else "Unresolved"
		row.resolution_reason = None
		row.match_status = "Manual" if selected_item else "No Match"
		row.match_score = 100 if selected_item else 0
		row.match_reason = "Dược sĩ chọn mặt hàng trong bước review OCR" if selected_item else None
	selected_item = row.get("review_selected_item") or row.get("matched_item")
	if selected_item and not cint(row.get("unreadable")):
		from pharma_supply_chain.inventory_availability import summarize_availability

		warehouse = frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
		if not warehouse:
			frappe.throw(_("Chưa cấu hình kho bán để kiểm tra tồn kho khi lưu dòng OCR."))
		summary = summarize_availability(selected_item, warehouse, flt(row.get("qty")))
		available = flt(summary.get("available_qty"))
		qty = flt(row.get("qty"))
		if qty > available:
			frappe.throw(
				_("Dòng {0}: số lượng ({1}) không được vượt quá tồn kho khả dụng ({2}) của {3}.").format(
					row.idx, f"{qty:g}", f"{available:g}", selected_item
				)
			)
		row.available_qty = available
		row.reserved_qty = summary.get("reserved_qty")
		row.suggested_batch = summary.get("fefo_batch")
		row.batch_expiry = summary.get("fefo_expiry")
		row.stock_status = summary.get("stock_status")
		row.shortage_qty = summary.get("shortage_qty")


@frappe.whitelist(methods=["POST"])
def update_patient_name(
	name: str, expected_modified: str, patient_name: str, reason: str = "", confirmed: int = 0
):
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	doc = locked_doc(name, expected_modified)
	value = (patient_name or "").strip()
	if not value or len(value) > 140:
		frappe.throw(_("Tên bệnh nhân không hợp lệ."))
	if not (reason or "").strip() and not cint(confirmed):
		frappe.throw(_("Dược sĩ cần đánh dấu xác nhận đã đối chiếu tên bệnh nhân."))
	before_name = doc.get("patient_name") or ""
	if value != before_name and (doc.get("prescription") or doc.get("sales_invoice")):
		frappe.throw(
			_(
				"Phiên quét đã liên kết đơn thuốc/hóa đơn; không thể sửa tên bệnh nhân. Tạo phiên mới nếu cần."
			),
			frappe.PermissionError,
		)
	doc.patient_name = value
	doc.patient_name_needs_review = 0
	audit(
		doc,
		"patient_name_correction",
		{"patient_name": before_name},
		{
			"patient_name": value,
			"reason": (reason or "").strip() or "Dược sĩ xác nhận đã đối chiếu tên bệnh nhân với đơn gốc.",
			"confirmed": bool(cint(confirmed)),
		},
	)
	save_internal(doc)
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def advance_review(name: str, expected_modified: str, target: str, reason: str = ""):
	from pharma_supply_chain.api import prescription_ai as ai

	doc = locked_doc(name, expected_modified)
	if target not in ("Cancelled",):
		frappe.only_for(["Pharma Pharmacist", "System Manager"])
	if target not in ("Cancelled", "Rejected", "Matching", "Safety Review", "Ready", "OCR Review"):
		frappe.throw(_("Trạng thái này chỉ do hệ thống ghi."))
	if target in ("Cancelled", "Rejected", "Ready") and not reason.strip():
		frappe.throw(_("Cần lý do/xác nhận rà soát lâm sàng."))
	if target in ("Matching", "Safety Review", "Ready"):
		errors = hard_errors(doc, matching=target in ("Safety Review", "Ready"))
		if errors:
			frappe.throw("\n".join(errors))
	transition(doc, target)
	if target == "Matching":
		sales_warehouse = (
			frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
			if frappe.db.exists("DocType", "Pharmacy Settings")
			else None
		)
		for row in doc.items:
			was_skipped = row.get("resolution_status") == "Skipped"
			# AI-R4.1 (#61): deterministic tier result with status/score/reason.
			# The legacy resolver stays in the loop for explicit-code rows; a
			# validated code differing from the engine result is Manual.
			match_result = ai.match_drug(row.extracted_drug_name, limit=5)
			selected_code = row.get("review_selected_item")
			if selected_code:
				disabled = frappe.db.get_value("Item", selected_code, "disabled")
				if disabled is None or cint(disabled):
					frappe.throw(_("Mặt hàng đã chọn trong review OCR không còn khả dụng."))
			resolved_code = (
				selected_code or ai._resolve_matched_item(row.as_dict()) or match_result["matched_item"]
			)
			if selected_code:
				row.matched_item = selected_code
				row.match_status = "Manual"
				row.match_score = 100
				row.match_reason = "Dược sĩ chọn mặt hàng trong bước review OCR"
			elif resolved_code and resolved_code == match_result["matched_item"]:
				row.matched_item = resolved_code
				row.match_status = match_result["status"]
				row.match_score = match_result["score"]
				row.match_reason = match_result["reason"]
			elif resolved_code:
				row.matched_item = resolved_code
				row.match_status = "Manual"
				row.match_score = 100
				row.match_reason = "Explicit item code validated against catalog"
			else:
				row.matched_item = None
				row.match_status = match_result["status"]
				row.match_score = match_result["score"]
				row.match_reason = match_result["reason"]
			# Re-entering Matching from Safety Review must not turn an explicitly
			# skipped line back into a line that needs dispensing.
			row.resolution_status = (
				"Skipped" if was_skipped else ("Matched" if row.matched_item else "Unresolved")
			)
			row.candidate_items = dumps(
				get_drug_suggestions(
					row.extracted_drug_name,
					match_result["candidates"],
					selected_code=row.matched_item,
					warehouse=sales_warehouse,
					required_qty=flt(row.get("qty")),
				)
			)
			if row.matched_item and sales_warehouse:
				# Snapshot at Matching time; invoice creation revalidates (#62/#104).
				from pharma_supply_chain.inventory_availability import summarize_availability

				summary = summarize_availability(row.matched_item, sales_warehouse, flt(row.get("qty")))
				row.available_qty = summary["available_qty"]
				row.reserved_qty = summary["reserved_qty"]
				row.suggested_batch = summary["fefo_batch"]
				row.batch_expiry = summary["fefo_expiry"]
				row.stock_status = summary["stock_status"]
				row.shortage_qty = summary["shortage_qty"]
				if summary.get("has_serial_no"):
					needed = int(flt(row.get("qty"))) if flt(row.get("qty")) else 0
					serials = summary.get("available_serials") or []
					row.serial_no = "\n".join(serials[:needed]) if needed else "\n".join(serials)
			elif row.matched_item:
				row.stock_status = "Unknown"
				row.shortage_qty = 0
			else:
				row.available_qty = 0
				row.reserved_qty = 0
				row.suggested_batch = None
				row.batch_expiry = None
				row.stock_status = "No Match"
				row.shortage_qty = 0
			if row.matched_item:
				snapshot = ai._drug_info_snapshot(ai._fetch_item_row(row.matched_item), row.matched_item)
				for field, value in snapshot.items():
					row.set(field, value)
	assessment = {}
	if target == "Safety Review":
		from pharma_supply_chain.interaction_engine import assess_scan_items

		codes = [
			row.matched_item
			for row in doc.items
			if row.matched_item and row.get("resolution_status") != "Skipped"
		]
		status, notices, findings = assess_scan_items(codes)
		from pharma_supply_chain.finding_workflow import create_findings_for_scan

		created = create_findings_for_scan(doc.name, findings)
		doc.interaction_check_status = status
		etc_items = [
			row.matched_item
			for row in doc.items
			if row.matched_item and cint(row.get("is_prescription_drug"))
		]
		doc.ai_interaction_warning = ai._format_warning_html(notices, etc_items, interaction_status=status)
		doc.ai_interaction_warning += interaction_reference_html(codes)
		assessment = {"interaction_status": status, "findings": len(created)}
	if target in ("Cancelled", "Rejected"):
		doc.ocr_job_token = ""
	audit(doc, "human_decision", after={"state": target, "reason": reason, **assessment})
	save_internal(doc)
	return doc.as_dict()
