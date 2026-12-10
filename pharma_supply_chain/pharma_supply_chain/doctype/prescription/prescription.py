import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from pharma_supply_chain.prescription_state import assert_transition


class Prescription(Document):
	def validate(self):
		previous = self.get_doc_before_save()
		self.validate_items()
		self.validate_attachment()
		self.validate_status(previous)
		self.validate_verification(previous)
		self.validate_dispensing()

	def validate_items(self):
		for row in self.items:
			if row.prescribed_qty <= 0:
				frappe.throw(_("Quantity must be greater than zero"))

	def validate_attachment(self):
		if not self.attachment:
			return
		if not self.attachment.startswith("/private/files/"):
			frappe.throw(_("Prescription attachment must be private"))
		if not frappe.db.exists("File", {"file_url": self.attachment, "is_private": 1}):
			frappe.throw(_("Private prescription file not found"))

	def validate_status(self, previous):
		if previous and previous.status != self.status:
			assert_transition(previous.status, self.status)
		if self.status == "Rejected" and not self.rejection_reason:
			frappe.throw(_("Vui lòng ghi lý do từ chối đơn thuốc."))
		if self.status == "Cancelled" and not self.cancelled_reason:
			frappe.throw(_("Vui lòng ghi lý do hủy đơn thuốc."))

	def validate_verification(self, previous):
		just_verified = self.status == "Verified" and (not previous or previous.status != "Verified")
		if not just_verified:
			return
		if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
			frappe.throw(_("Only an authorized verifier may verify a prescription"), frappe.PermissionError)
		self.verified_by = frappe.session.user
		self.verified_on = now_datetime()

	def validate_dispensing(self):
		if self.status != "Dispensed":
			return
		if not self.verified_by or not self.verified_on or not self.sales_invoice:
			frappe.throw(_("Verification and Sales Invoice are required before dispensing"))
		if frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") != 1:
			frappe.throw(_("Sales Invoice must be submitted"))
