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

	def on_update(self):
		self.sync_warehouse_sale_restrictions()

	def sync_warehouse_sale_restrictions(self):
		"""Keep Warehouse.pharma_is_restricted_for_sale aligned with configured GSP zones.

		Quarantine and Return/Recall warehouses are marked restricted (1), while the active
		Sales warehouse is marked unrestricted (0). Previously restricted warehouses that are
		replaced keep their existing flag so quarantine/recall stock is never exposed for sale.
		"""
		if not frappe.db.has_column("Warehouse", "pharma_is_restricted_for_sale"):
			return

		for wh in (self.quarantine_warehouse, self.return_warehouse):
			if wh and frappe.db.exists("Warehouse", wh):
				frappe.db.set_value("Warehouse", wh, "pharma_is_restricted_for_sale", 1)

		if self.sales_warehouse and frappe.db.exists("Warehouse", self.sales_warehouse):
			frappe.db.set_value("Warehouse", self.sales_warehouse, "pharma_is_restricted_for_sale", 0)
