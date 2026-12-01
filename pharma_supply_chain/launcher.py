import frappe


def can_open():
    return frappe.has_permission("Prescription", "read")
