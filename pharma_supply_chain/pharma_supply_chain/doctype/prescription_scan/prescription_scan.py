import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class PrescriptionScan(Document):
	def validate(self):
		if self.verified_by_pharmacist:
			if not self.verified_by:
				self.verified_by = frappe.session.user
			if not self.verified_on:
				self.verified_on = now_datetime()
		else:
			self.verified_by = None
			self.verified_on = None
