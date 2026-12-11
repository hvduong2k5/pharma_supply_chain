import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

REVIEW_ROLES = ("System Manager", "Pharma Pharmacist")
ALLOWED_TRANSITIONS = {
	"Draft": {"Draft", "Chunked", "Under Review", "Retired"},
	"Chunked": {"Chunked", "Embedded", "Under Review", "Retired"},
	"Embedded": {"Embedded", "Under Review", "Approved", "Retired"},
	"Under Review": {"Under Review", "Approved", "Rejected", "Retired"},
	"Approved": {"Approved", "Chunked", "Retired"},
	"Rejected": {"Rejected", "Draft", "Retired"},
	# Retired -> Chunked is the system re-sync path for a re-enabled Site
	# Item only (see validate); uploaded documents stay terminally retired.
	"Retired": {"Retired", "Chunked"},
}
UPLOAD_CONTENT_FIELDS = ("title", "attached_file", "access_level", "publisher", "license")


class PharmaKnowledgeDocument(Document):
	def validate(self):
		before = self.get_doc_before_save()
		old_status = before.status if before else "Draft"
		status = self.status or "Draft"
		if status not in ALLOWED_TRANSITIONS.get(old_status, set()):
			frappe.throw(_("Invalid knowledge document transition: {0} -> {1}.").format(old_status, status))
		if old_status == "Retired" and status == "Chunked" and self.source_type != "Site Item":
			frappe.throw(_("Retired uploaded documents cannot be resurrected; create a new version."))
		if before and old_status == "Approved" and self.source_type == "Uploaded Document":
			if any(self.get(field) != before.get(field) for field in UPLOAD_CONTENT_FIELDS):
				frappe.throw(_("Approved uploaded content is immutable; retire it and create a new version."))
		if status != old_status and status in ("Approved", "Rejected"):
			frappe.only_for(list(REVIEW_ROLES))
			if not (self.review_notes or "").strip():
				frappe.throw(_("A review decision requires review notes."))
			if status == "Approved" and self.source_type == "Uploaded Document":
				if not (self.publisher or "").strip() or not (self.license or "").strip():
					frappe.throw(_("Approved uploaded documents require publisher and license."))
			self.reviewed_by = frappe.session.user
			self.reviewed_on = now_datetime()
		else:
			self.reviewed_by = before.reviewed_by if before else None
			self.reviewed_on = before.reviewed_on if before else None
		self.status = status
