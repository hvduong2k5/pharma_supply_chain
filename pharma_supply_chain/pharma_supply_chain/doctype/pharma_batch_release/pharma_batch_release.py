import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime


class PharmaBatchRelease(Document):
	def on_submit(self):
		batch = frappe.get_doc("Batch", self.batch_no, for_update=True)
		settings = frappe.get_single("Pharmacy Settings")
		if not settings.quarantine_warehouse or not settings.sales_warehouse:
			frappe.throw(_("Configure Pharmacy Settings first."))
		if self.qty <= 0 or batch.disabled or batch.pharma_quality_status == "Recalled":
			frappe.throw(_("This batch or quantity is not eligible for release."))
		if batch.expiry_date and getdate(batch.expiry_date) < getdate():
			frappe.throw(_("Expired batch."))
		transfer = frappe.new_doc("Stock Entry")
		transfer.stock_entry_type = "Material Transfer"
		transfer.company = frappe.db.get_value("Warehouse", settings.sales_warehouse, "company")
		transfer.append(
			"items",
			dict(
				item_code=batch.item,
				qty=self.qty,
				batch_no=batch.name,
				use_serial_batch_fields=1,
				s_warehouse=settings.quarantine_warehouse,
				t_warehouse=settings.sales_warehouse,
			),
		)
		transfer.flags.pharma_release = self.name
		transfer.insert()
		transfer.submit()
		self.db_set("transfer", transfer.name)
		frappe.db.set_value(
			"Batch",
			batch.name,
			{
				"pharma_quality_status": "Released",
				"pharma_approved_by": frappe.session.user,
				"pharma_approved_on": now_datetime(),
			},
		)
