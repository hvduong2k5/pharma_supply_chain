import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class Prescription(Document):
	def validate(self):
		for row in self.items:
			if row.prescribed_qty <= 0:
				frappe.throw(_("Quantity must be greater than zero"))
		if self.attachment:
			if not self.attachment.startswith("/private/files/"):
				frappe.throw(_("Prescription attachment must be private"))
			if not frappe.db.exists("File", {"file_url": self.attachment, "is_private": 1}):
				frappe.throw(_("Private prescription file not found"))
		previous = self.get_doc_before_save()
		if self.status == "Verified" and (not previous or previous.status != "Verified"):
			if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
				frappe.throw(
					_("Only an authorized verifier may verify a prescription"), frappe.PermissionError
				)
			self.verified_by = frappe.session.user
			self.verified_on = now_datetime()
		if self.status == "Dispensed":
			if not self.verified_by or not self.verified_on or not self.sales_invoice:
				frappe.throw(_("Verification and Sales Invoice are required before dispensing"))
			if frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") != 1:
				frappe.throw(_("Sales Invoice must be submitted"))
