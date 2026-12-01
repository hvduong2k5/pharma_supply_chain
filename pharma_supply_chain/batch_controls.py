"""Additional demo safeguards for batch sales; validation is not yet tested."""

import frappe
from frappe import _
from frappe.utils import getdate, nowdate


def check_batch(batch_no, posting_date=None):
	if not batch_no:
		return
	batch = frappe.db.get_value("Batch", batch_no, ["expiry_date", "disabled", "pharma_quality_status"], as_dict=True)
	if not batch:
		frappe.throw(_("Batch {0} does not exist").format(batch_no))
	if batch.disabled:
		frappe.throw(_("Batch {0} is disabled and cannot be sold").format(batch_no))
	if batch.pharma_quality_status != "Released":
		frappe.throw(_("Batch {0} is not released for sale (status: {1})").format(
			batch_no, batch.pharma_quality_status or _("not set")))
	if batch.expiry_date and getdate(batch.expiry_date) < getdate(posting_date or nowdate()):
		frappe.throw(_("Batch {0} is expired and cannot be sold").format(batch_no))


def validate_invoice(doc, method=None):
	if not doc.update_stock or doc.is_return:
		return
	for item in doc.items:
		check_batch(item.batch_no, doc.posting_date)
		if item.serial_and_batch_bundle:
			bundle = frappe.get_doc("Serial and Batch Bundle", item.serial_and_batch_bundle)
			for entry in bundle.entries:
				check_batch(entry.batch_no, doc.posting_date)


def validate_bundle(doc, method=None):
	if doc.voucher_type != "Sales Invoice" or doc.type_of_transaction != "Outward":
		return
	posting_date = getdate(doc.posting_datetime) if doc.posting_datetime else None
	for entry in doc.entries:
		check_batch(entry.batch_no, posting_date)
