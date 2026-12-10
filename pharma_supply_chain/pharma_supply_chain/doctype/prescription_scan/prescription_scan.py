import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

VERIFIER_ROLES = {"Pharma Pharmacist", "System Manager"}


class PrescriptionScan(Document):
	def validate(self):
		previous = self.get_doc_before_save()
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
