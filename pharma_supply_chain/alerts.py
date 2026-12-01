import frappe
from pharma_supply_chain.pharma_supply_chain.report.pharma_batch_balance.pharma_batch_balance import execute


def near_expiry():
    _, balances = execute({"near_expiry": 1})
    managers = frappe.get_all("Has Role", filters={"role":"Stock Manager","parenttype":"User"}, pluck="parent")
    for user in set(managers):
        if not frappe.db.get_value("User",user,"enabled"):
            continue
        for batch in sorted({row["batch"] for row in balances}):
            criteria = dict(allocated_to=user, reference_type="Batch", reference_name=batch,
                            description="Review near-expiry stock",status="Open")
            if not frappe.db.exists("ToDo",criteria):
                frappe.get_doc(dict(doctype="ToDo", **criteria)).insert(ignore_permissions=True)
