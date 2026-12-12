import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, now_datetime

from pharma_supply_chain.dispensing import add_audit_comment
from pharma_supply_chain.intake import (
	bind_private_file_to_doc,
	compute_retention_until,
	validate_and_read_private_prescription_file,
	validate_consent,
)

VERIFIER_ROLES = {"Pharma Pharmacist", "System Manager"}
MATERIAL_HEADER_FIELDS = (
	"patient_name",
	"customer",
	"prescription_image",
	"consent_given",
	"partial_sale_reason",
)


def _normalize_scalar(fieldname: str, value):
	if fieldname == "consent_given":
		return cint(value)
	return (value or "").strip() if isinstance(value, str) else (value or "")


def _items_material_signature(doc) -> list[tuple]:
	sig = []
	for row in doc.get("items") or []:
		matched = (row.get("matched_item") or "").strip()
		res_status = (row.get("resolution_status") or ("Matched" if matched else "Unresolved")).strip()
		sig.append(
			(
				(row.get("extracted_drug_name") or "").strip(),
				matched,
				res_status,
				(row.get("resolution_reason") or "").strip(),
				round(flt(row.get("qty")), 6),
				(row.get("uom") or "").strip(),
				(row.get("dosage_instruction") or "").strip(),
				(row.get("serial_no") or "").strip(),
				cint(row.get("is_prescription_drug")),
			)
		)
	return sig


class PrescriptionScan(Document):
	def validate(self):
		previous = self.get_doc_before_save()
		self._validate_consent(previous)
		self._validate_private_intake()
		self._normalize_and_validate_items()
		self._validate_interaction_protection()
		self._validate_verification(previous)
		# Do not retrofit immutable raw enforcement onto pre-R3 legacy scans.
		if (
			self.get("ocr_attempt")
			or self.get("ocr_result_json")
			or self.get("review_audit")
			or (previous and previous.get("ocr_attempt"))
		):
			from pharma_supply_chain.scan_review import validate_review

			validate_review(self, previous)
		elif self.get("workflow_state") not in (None, "", "Pending"):
			frappe.throw(_("Dùng API OCR để bắt đầu workflow review."), frappe.PermissionError)

	def _validate_consent(self, previous):
		validate_consent(self.consent_given)
		old_consent = cint(previous.consent_given) if previous else 0
		if not old_consent or not self.consent_by:
			self.consent_by = frappe.session.user
		if not old_consent or not self.consent_on:
			self.consent_on = now_datetime()

	def _validate_private_intake(self):
		allowed_links = [("Prescription", self.prescription)] if self.prescription else None
		info = validate_and_read_private_prescription_file(
			self.prescription_image,
			target_doctype="Prescription Scan",
			target_name=self.name if not self.is_new() else None,
			allowed_source_links=allowed_links,
			read_bytes=False,
		)
		self.prescription_image = info.file_url
		self.source_file = info.file_name
		self.source_file_mime = info.mime_type
		self.source_file_size = info.file_size
		self.source_file_sha256 = info.sha256
		self.source_file_owner = info.file_owner
		if not self.retention_until:
			self.retention_until = compute_retention_until()

	def _normalize_and_validate_items(self):
		for row in self.get("items") or []:
			matched = (row.get("matched_item") or "").strip()
			if matched:
				row.resolution_status = "Matched"
				row.candidate_items = ""
				if frappe.db.exists("Item", matched):
					row.is_prescription_drug = cint(
						frappe.db.get_value("Item", matched, "pharma_is_prescription_drug")
					)
			else:
				row.is_prescription_drug = 0
				status = (row.get("resolution_status") or "").strip()
				if status != "Skipped":
					row.resolution_status = "Unresolved"

	def _validate_interaction_protection(self):
		# Interaction assessment/summary are system-written (#63/#65). Compare
		# against the DB row (not in-memory before-save state, which can be
		# absent for cache-loaded docs) so external saves cannot forge them,
		# while internal system saves (scan_review.save_internal) pass.
		if self.is_new():
			return
		from pharma_supply_chain.scan_review import INTERNAL

		if INTERNAL.get():
			return
		for field in (
			"patient_name_confidence",
			"patient_name_page",
			"patient_name_bbox",
			"patient_name_needs_review",
			"interaction_check_status",
			"ai_interaction_warning",
			"ai_summary",
			"ai_summary_citations",
			"ai_summary_status",
			"ai_summary_model",
			"ai_summary_trace",
		):
			db_value = frappe.db.get_value("Prescription Scan", self.name, field)
			if (self.get(field) or "") != (db_value or ""):
				frappe.throw(
					_("Kết quả đánh giá tương tác/tóm tắt AI chỉ được ghi bởi hệ thống."),
					frappe.PermissionError,
				)

	def _detect_material_changes(self, previous) -> list[str]:
		if not previous:
			return []
		changed = []
		is_lifecycle_link = bool(self.flags.get("pharma_lifecycle_link"))
		for fieldname in MATERIAL_HEADER_FIELDS:
			if is_lifecycle_link and fieldname == "partial_sale_reason":
				continue
			if _normalize_scalar(fieldname, previous.get(fieldname)) != _normalize_scalar(
				fieldname, self.get(fieldname)
			):
				changed.append(fieldname)
		if _items_material_signature(previous) != _items_material_signature(self):
			changed.append("items")
		return changed

	def _validate_verification(self, previous):
		old_verified = cint(previous.verified_by_pharmacist) if previous else 0
		new_verified = cint(self.verified_by_pharmacist)
		is_verifier = bool(VERIFIER_ROLES.intersection(frappe.get_roles()))
		changed_fields = self._detect_material_changes(previous)

		# Keep a linked Prescription in sync with its source scan. Otherwise an
		# edit could revoke verification while leaving the created Prescription stale.
		if previous and previous.get("prescription") and changed_fields:
			frappe.throw(
				_(
					"Phiên quét đã gắn Đơn thuốc {0} — không thể chỉnh sửa nội dung ({1}). "
					"Tạo phiên quét mới nếu cần cập nhật đơn."
				).format(previous.prescription, ", ".join(changed_fields)),
				title=_("Phiên quét đã khóa theo đơn thuốc"),
			)

		# AI-R1.6 (#74): Block material edits once a Sales Invoice is linked.
		if (
			previous
			and previous.get("sales_invoice")
			and previous.get("scan_status") in ("Invoice Draft", "Invoiced")
			and changed_fields
			and not self.flags.get("pharma_lifecycle_link")
		):
			frappe.throw(
				_(
					"Phiên quét đã gắn hóa đơn {0} — không thể chỉnh sửa nội dung ({1}). "
					"Vui lòng hủy hoặc gỡ hóa đơn nháp trước."
				).format(previous.sales_invoice, ", ".join(changed_fields)),
				title=_("Phiên quét đã khóa theo hóa đơn"),
			)

		# AI-R1.6 (#74): Material changes after pharmacist verification:
		# - Non-verifiers (Sales User / Sales Manager) are strictly rejected.
		# - Verifiers atomically revoke verification and record an audit comment.
		if old_verified and changed_fields:
			if not is_verifier:
				frappe.throw(
					_(
						"Phiên quét đã được Dược sĩ xác minh — chỉ Dược sĩ hoặc Quản trị hệ thống mới "
						"được chỉnh sửa nội dung ({0}) sau xác minh."
					).format(", ".join(changed_fields)),
					frappe.PermissionError,
				)
			self.verified_by_pharmacist = 0
			self.verified_by = None
			self.verified_on = None
			self.flags._verification_revoked_audit = {
				"old_verified_by": previous.get("verified_by") or "",
				"changed_fields": changed_fields,
			}
			return

		if new_verified != old_verified:
			if not is_verifier:
				frappe.throw(
					_(
						"Chỉ Dược sĩ (Pharma Pharmacist) hoặc Quản trị hệ thống mới được xác minh phiên quét đơn thuốc."
					),
					frappe.PermissionError,
				)

		if new_verified:
			if not old_verified or not self.verified_by:
				self.verified_by = frappe.session.user
			if not old_verified or not self.verified_on:
				self.verified_on = now_datetime()
		else:
			self.verified_by = None
			self.verified_on = None

	def after_insert(self):
		bind_private_file_to_doc(self.source_file, "Prescription Scan", self.name, "prescription_image")

	def on_trash(self):
		if self.get("ocr_attempt") or self.get("review_audit"):
			frappe.throw(_("Giữ metadata/audit phiên OCR; hủy phiên thay vì xóa."))

	def _audit_patient_name_change(self):
		# Standard Desk/REST edits of patient_name are audited best-effort
		# (the sanctioned update_patient_name API records an explicit review
		# reason or confirmation and already audits). Internal saves skip to avoid double entries.
		if self.flags.get("_patient_name_audited"):
			return
		from pharma_supply_chain.scan_review import INTERNAL

		if INTERNAL.get():
			return
		previous = self.get_doc_before_save()
		if not previous or previous.get("patient_name") == self.patient_name:
			return
		from pharma_supply_chain.scan_review import audit, save_internal

		self.flags._patient_name_audited = True
		audit(
			self,
			"patient_name_correction",
			{"patient_name": previous.get("patient_name") or ""},
			{"patient_name": self.patient_name or "", "reason": "desk_edit"},
		)
		save_internal(self)
		# A verifier editing the name on Desk confirms it (#109).
		if VERIFIER_ROLES.intersection(frappe.get_roles()) and (self.patient_name or "").strip():
			frappe.db.set_value(
				"Prescription Scan",
				self.name,
				"patient_name_needs_review",
				0,
				update_modified=False,
			)

	def on_update(self):
		bind_private_file_to_doc(self.source_file, "Prescription Scan", self.name, "prescription_image")
		self._audit_patient_name_change()
		revoked = self.flags.pop("_verification_revoked_audit", None)
		if revoked:
			actor = frappe.session.user or "Administrator"
			fields_text = ", ".join(revoked.get("changed_fields") or [])
			old_verifier = revoked.get("old_verified_by") or _("N/A")
			add_audit_comment(
				"Prescription Scan",
				self.name,
				_(
					"[Thu hồi xác minh] Phiên quét bị chỉnh sửa ({0}) bởi {1} sau khi đã xác minh bởi {2}. "
					"Trạng thái xác minh đã tự động đặt về chưa xác minh — cần Dược sĩ rà soát và xác minh lại."
				).format(fields_text, actor, old_verifier),
			)
