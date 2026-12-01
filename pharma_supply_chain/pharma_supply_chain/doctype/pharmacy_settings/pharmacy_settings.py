import frappe
from frappe.model.document import Document


class PharmacySettings(Document):
    def validate(self):
        if self.quarantine_warehouse == self.sales_warehouse or self.expiry_alert_days < 0:
            frappe.throw("Select distinct warehouses and a non-negative expiry threshold.")
