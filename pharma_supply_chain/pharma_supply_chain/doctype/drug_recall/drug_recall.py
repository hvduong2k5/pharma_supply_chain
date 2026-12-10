import frappe
from frappe import _
from frappe.model.document import Document


class DrugRecall(Document):
    def validate(self):
        for row in self.batches:
            if frappe.db.get_value("Batch", row.batch_no, "item") != row.item_code:
                frappe.throw(_("Batch must belong to the selected item."))

    def before_submit(self):
        self.approved_by = frappe.session.user

    def on_submit(self):
        for row in self.batches:
            frappe.db.set_value("Batch", row.batch_no, "pharma_quality_status", "Recalled")
