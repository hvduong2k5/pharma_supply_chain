import frappe
from frappe import _
from frappe.model.document import Document


class PharmacySettings(Document):
	def validate(self):
		if self.quarantine_warehouse and self.quarantine_warehouse == self.sales_warehouse:
			frappe.throw(_("Select distinct quarantine and sales warehouses."))
		if self.return_warehouse and self.return_warehouse == self.sales_warehouse:
			frappe.throw(_("Return / Recall Warehouse must be distinct from Sales Warehouse."))
		if self.expiry_alert_days is not None and self.expiry_alert_days < 0:
			frappe.throw(_("Expiry Alert Days cannot be negative."))
