import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from pharma_supply_chain.api.selling_guard import (
	assert_scan_ready_for_dispense,
	get_etc_items,
)
from pharma_supply_chain.intake import (
	bind_private_file_to_doc,
	validate_and_read_private_prescription_file,
	validate_consent,
)
from pharma_supply_chain.prescription_state import assert_transition


class Prescription(Document):
	def validate(self):
		previous = self.get_doc_before_save()
		self.validate_items()
		self.validate_status(previous)
		self.validate_attachment()
		self.validate_consent_and_source_scan()
		self.validate_verification(previous)
		self.validate_dispensing()

	def validate_items(self):
		if not self.get("items"):
			frappe.throw(_("Đơn thuốc cần ít nhất 1 dòng thuốc."))
		for row in self.items:
			if row.prescribed_qty <= 0:
				frappe.throw(_("Quantity must be greater than zero"))

	def _resolve_source_scan(self) -> str | None:
		source_scan = (self.get("source_scan") or "").strip() or self.flags.get("pharma_source_scan")
		if source_scan:
			return source_scan
		if not self.is_new():
			return frappe.db.get_value("Prescription Scan", {"prescription": self.name}, "name")
		return None

	def validate_attachment(self):
		if not self.attachment:
			if self.status in ("Verified", "Dispensed"):
				frappe.throw(
					_(
						"Đơn thuốc ở trạng thái {0} bắt buộc phải có tệp đơn thuốc riêng tư (private attachment) hợp lệ."
					).format(self.status),
					title=_("Thiếu tệp đơn thuốc"),
				)
			return
		allowed_links = []
		source_scan = self._resolve_source_scan()
		if source_scan:
			allowed_links.append(("Prescription Scan", source_scan))
		info = validate_and_read_private_prescription_file(
			self.attachment,
			target_doctype="Prescription",
			target_name=self.name if not self.is_new() else None,
			allowed_source_links=allowed_links or None,
			read_bytes=False,
		)
		self.attachment = info.file_url
		self.flags._validated_attachment_file = info.file_name

	def validate_consent_and_source_scan(self):
		if self.status not in ("Verified", "Dispensed"):
			return
		validate_consent(self.get("consent_given"))
		source_scan = self._resolve_source_scan()
		if source_scan and frappe.db.exists("Prescription Scan", source_scan):
			if not self.get("source_scan"):
				self.source_scan = source_scan
			assert_scan_ready_for_dispense(source_scan, require_verified=True)

	def after_insert(self):
		bind_private_file_to_doc(
			self.flags.get("_validated_attachment_file"), "Prescription", self.name, "attachment"
		)

	def on_update(self):
		bind_private_file_to_doc(
			self.flags.get("_validated_attachment_file"), "Prescription", self.name, "attachment"
		)

	def validate_status(self, previous):
		if previous and previous.status != self.status:
			assert_transition(previous.status, self.status)
		if self.status == "Rejected" and not self.rejection_reason:
			frappe.throw(_("Vui lòng ghi lý do từ chối đơn thuốc."))
		if self.status == "Cancelled" and not self.cancelled_reason:
			frappe.throw(_("Vui lòng ghi lý do hủy đơn thuốc."))

	def validate_verification(self, previous):
		just_verified = self.status == "Verified" and (not previous or previous.status != "Verified")
		if just_verified:
			if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
				frappe.throw(
					_("Only an authorized verifier may verify a prescription"), frappe.PermissionError
				)
			if (
				frappe.db.exists("DocType", "Pharmacy Settings")
				and cint(frappe.db.get_single_value("Pharmacy Settings", "enforce_verifier_segregation"))
				and get_etc_items(self.items)
				and (self.is_new() or self.owner == frappe.session.user)
			):
				frappe.throw(
					_(
						"Người tạo đơn không được tự xác minh đơn thuốc kê đơn (ETC). Cần dược sĩ khác kiểm tra."
					),
					frappe.PermissionError,
				)
			self.verified_by = frappe.session.user
			self.verified_on = now_datetime()
		elif self.status in ("Verified", "Dispensed"):
			if not (self.verified_by or "").strip() or not self.verified_on:
				frappe.throw(
					_("Đơn thuốc ở trạng thái {0} bắt buộc có thông tin Dược sĩ xác minh.").format(
						self.status
					),
					title=_("Thiếu xác minh Dược sĩ"),
				)

	def validate_dispensing(self):
		if self.status != "Dispensed":
			return
		if not self.verified_by or not self.verified_on or not self.sales_invoice:
			frappe.throw(_("Verification and Sales Invoice are required before dispensing"))
		if frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") != 1:
			frappe.throw(_("Sales Invoice must be submitted"))
