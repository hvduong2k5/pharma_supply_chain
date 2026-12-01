"""Local Desk demonstration users and fictional records."""
import os
import secrets
from pathlib import Path

import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.utils import add_days, today

from pharma_supply_chain.demo import seed


def provision():
    if frappe.local.site != "pharma.localhost":
        frappe.throw("This seed is for pharma.localhost only")
    seed()
    role = "Pharma Pharmacist"
    if not frappe.db.exists("Role", role):
        frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
    add_permission("Prescription", role, ptype="read")
    for right in ("write", "create"):
        update_permission_property("Prescription", role, 0, right, 1)
    accounts = {
        "admin": ["System Manager"],
        "manager": ["Stock Manager", "Sales Manager", "Purchase Manager"],
        "storekeeper": ["Stock User", "Purchase User"],
        "pharmacist": [role, "Sales User"],
        "sales": ["Sales User"],
        "accounts": ["Accounts User"],
    }
    directory = Path(frappe.get_site_path("private", "demo-logins"))
    directory.mkdir(mode=0o700, exist_ok=True)
    for name, roles in accounts.items():
        email = name + "@pharma.example"
        if frappe.db.exists("User", email):
            continue
        password = secrets.token_urlsafe(24)
        user = frappe.get_doc(dict(doctype="User", email=email, first_name="Demo " + name.title(),
            user_type="System User", send_welcome_email=0, new_password=password,
            roles=[dict(role=r) for r in roles]))
        user.insert()
        path = directory / (name + ".txt")
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
            output.write(email + "\n" + password + "\n")
        frappe.db.commit()
    for index, status in enumerate(("Released", "Hold", "Recalled"), start=2):
        batch = f"PHARMA-DEMO-LOT-{index:02}"
        if not frappe.db.exists("Batch", batch):
            frappe.get_doc(dict(doctype="Batch", batch_id=batch, item="PHARMA-DEMO-01",
                expiry_date=add_days(today(), 15 * index), pharma_quality_status=status)).insert()
    return {"users": list(accounts), "batches": frappe.get_all("Batch", filters={"item":"PHARMA-DEMO-01"}, pluck="name")}
