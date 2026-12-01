import frappe
from frappe.utils import getdate


def protect_batch(doc, method=None):
    old = doc.get_doc_before_save()
    status = doc.pharma_quality_status or "Quarantine"
    if old and old.pharma_quality_status == status:
        return
    if status in ("Released", "Recalled") or (old and old.pharma_quality_status == "Recalled"):
        frappe.throw("Submit a Batch Release or Drug Recall to change this status.")
    if status == "Hold":
        frappe.only_for(["Stock Manager", "System Manager"])


def protect_transfer(doc, method=None):
    quarantine = frappe.db.get_single_value("Pharmacy Settings", "quarantine_warehouse")
    if quarantine and any(row.s_warehouse == quarantine for row in doc.items):
        if not doc.flags.pharma_release:
            frappe.throw("Use Pharma Batch Release to move stock out of quarantine.")


def invoice(doc, method=None):
    from pharma_supply_chain.batch_controls import validate_invoice
    if not doc.update_stock:
        return
    quarantine = frappe.db.get_single_value("Pharmacy Settings", "quarantine_warehouse")
    for row in list(doc.items) + list(doc.get("packed_items") or []):
        if quarantine and row.warehouse == quarantine and not doc.is_return:
            frappe.throw("Sales from quarantine are blocked.")
        if doc.is_return and quarantine and row.warehouse != quarantine:
            frappe.throw("Receive returned stock in the quarantine warehouse.")
    validate_invoice(doc, method)
