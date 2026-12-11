import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from pharma_supply_chain.intake import (
	bind_private_file_to_doc,
	compute_retention_until,
	validate_and_read_private_prescription_file,
	validate_consent,
)

VERIFIER_ROLES = {"Pharma Pharmacist", "System Manager"}


class PrescriptionScan(Document):
	def validate(self):
		previous = self.get_doc_before_save()
		self._validate_consent(previous)
		self._validate_private_intake()
		self._normalize_and_validate_items()
		self._normalize_interaction_status()
		self._validate_verification(previous)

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
				if status == "Skipped":
					if not (row.get("resolution_reason") or "").strip():
						frappe.throw(
							_(
								"Dòng thuốc '{0}' được đánh dấu Bỏ qua (Skipped) bắt buộc phải có lý do rõ ràng."
							).format(row.get("extracted_drug_name") or _("Unknown Drug")),
							title=_("Thiếu lý do bỏ qua dòng thuốc"),
						)
				else:
					row.resolution_status = "Unresolved"

	def _normalize_interaction_status(self):
		# AI-R1.4 (#72): Until deterministic clinical interaction rules exist,
		# every scan must remain strictly in Not Assessed state.
		self.interaction_check_status = "Not Assessed"

	def _validate_verification(self, previous):
		old_verified = cint(previous.verified_by_pharmacist) if previous else 0
		new_verified = cint(self.verified_by_pharmacist)

		if new_verified != old_verified:
			if not VERIFIER_ROLES.intersection(frappe.get_roles()):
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

	def on_update(self):
		bind_private_file_to_doc(self.source_file, "Prescription Scan", self.name, "prescription_image")
