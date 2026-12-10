from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _


def quantities(rows, field):
    totals = defaultdict(Decimal)
    for row in rows:
        totals[(row.item_code, row.uom)] += Decimal(str(row.get(field)))
    return totals


def match_invoice(rx, invoice):
    if invoice.is_return or not invoice.update_stock:
        frappe.throw(_("Select a stock-updating sale."))
    if quantities(rx.items, "prescribed_qty") != quantities(invoice.items, "qty"):
        frappe.throw(_("Invoice items, units and quantities must match the verified prescription."))


def dispense(doc, method=None):
    if not doc.get("pharma_prescription") or doc.is_return:
        return
    rx = frappe.get_doc("Prescription", doc.pharma_prescription, for_update=True)
    if rx.status != "Verified" or rx.sales_invoice:
        frappe.throw(_("Select an available verified prescription."))
    match_invoice(rx, doc)
    rx.status, rx.sales_invoice = "Dispensed", doc.name
    rx.save(ignore_permissions=True)


def undo_dispense(doc, method=None):
    if doc.is_return:
        return
    rx = frappe.db.get_value("Prescription", {"sales_invoice":doc.name}, "name")
    if rx:
        frappe.db.set_value("Prescription", rx, {"status":"Verified","sales_invoice":None})
