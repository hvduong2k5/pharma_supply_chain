"""Keep business roles inside the /pharma portal.

Pharmacists, storekeepers and stock managers must not open the ERPNext
Desk: any /desk (or legacy /app) page request from a user holding one of
those roles — and not System Manager — is redirected to /pharma. API
calls (/api/...) are untouched so portal screens keep working.
"""

import frappe

PORTAL_ROLES = ("Pharma Pharmacist", "Stock User", "Stock Manager")
DESK_PREFIXES = ("/desk", "/app")


def _is_desk_path(path):
	path = path or ""
	return path == "/desk" or path.startswith("/desk/") or path == "/app" or path.startswith("/app/")


def before_request():
	request = getattr(frappe.local, "request", None)
	if request is None:
		return
	path = getattr(request, "path", "") or ""
	if not _is_desk_path(path):
		return
	user = getattr(frappe.session, "user", None)
	if not user or user == "Guest":
		return
	roles = set(frappe.get_roles(user))
	if "System Manager" in roles:
		return
	if roles.intersection(PORTAL_ROLES):
		frappe.redirect("/pharma")
