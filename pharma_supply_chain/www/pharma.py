import frappe

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.session_user = frappe.session.user or "Guest"
	context.site_name = frappe.local.site or "pharma.localhost"
	return context
