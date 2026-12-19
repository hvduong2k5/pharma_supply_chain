"""Keep business roles inside the /pharma portal.

Pharmacists, storekeepers and stock managers must not open the ERPNext
Desk: any /desk (or legacy /app) page request from a user holding one of
those roles — and not System Manager — is redirected to /pharma. API
calls (/api/...) are untouched so portal screens keep working. Their boot
payload also hides the ERPNext/Framework app tiles on the apps screen.
"""

import frappe
from frappe.utils import cint

PORTAL_ROLES = ("Pharma Pharmacist", "Stock User", "Stock Manager")
DESK_PREFIXES = ("/desk", "/app")
HIDDEN_APPS = {"erpnext", "frappe"}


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


def _is_portal_only_user():
	user = getattr(frappe.session, "user", None)
	if not user or user == "Guest":
		return False
	roles = set(frappe.get_roles(user))
	if "System Manager" in roles:
		return False
	return bool(roles.intersection(PORTAL_ROLES))


def extend_bootinfo_hide_erpnext_app(bootinfo):
	"""Hide ERPNext/Framework tiles from the apps screen for portal-only roles.

	The Desk apps screen is rendered from ``bootinfo.app_data`` (each entry
	carries ``on_apps_screen``). Portal-only users (pharmacist, storekeeper,
	stock manager without System Manager) should only see the Pharma tile,
	so the ERPNext and Framework entries are flagged off-screen and their
	dock/route cleared. Everyone else keeps the stock payload untouched.
	"""
	if not _is_portal_only_user():
		return
	for entry in bootinfo.get("app_data") or []:
		if entry.get("app_name") in HIDDEN_APPS:
			entry["on_apps_screen"] = False
			entry["dock"] = []
			entry["app_route"] = ""
			entry["desk_route"] = ""

	apps_data = bootinfo.get("apps_data") or {}
	apps = apps_data.get("apps")
	if isinstance(apps, list):
		apps_data["apps"] = [app for app in apps if app.get("name") not in HIDDEN_APPS]
		apps_data["is_desk_apps"] = cint(bool(apps_data["apps"]))
