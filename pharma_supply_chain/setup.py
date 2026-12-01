"""Reproducible pharmacy customizations on ERPNext standard records."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def install_custom_fields():
	"""Install the approved optional attributes on the standard Item master."""
	fields = [
		{"fieldname": "pharma_active_ingredient", "label": "Active Ingredient", "fieldtype": "Data"},
		{"fieldname": "pharma_strength", "label": "Strength", "fieldtype": "Data"},
		{
			"fieldname": "pharma_dosage_form",
			"label": "Dosage Form",
			"fieldtype": "Select",
			"options": "\nTablet\nCapsule\nSyrup\nInjection\nCream\nOintment\nDrops\nOther",
		},
		{"fieldname": "pharma_registration_number", "label": "Registration Number", "fieldtype": "Data"},
		{
			"fieldname": "pharma_storage_condition",
			"label": "Storage Condition",
			"fieldtype": "Select",
			"options": "\nAmbient\nCool (15-25 C)\nRefrigerated (2-8 C)\nFrozen\nProtect from Light",
		},
		{"fieldname": "pharma_manufacturer_name", "label": "Manufacturer", "fieldtype": "Data"},
	]
	previous = "item_name"
	for field in fields:
		field["insert_after"] = previous
		previous = field["fieldname"]
	batch_fields = [{
		"fieldname": "pharma_quality_status",
		"label": "Pharma Quality Status",
		"fieldtype": "Select",
		"options": "Quarantine\nReleased\nHold\nRecalled",
		"default": "Quarantine",
		"reqd": 1,
		"insert_after": "expiry_date",
		"description": "Demo status only; approval workflow and permissions are not yet implemented.",
	}]
	invoice_fields = [dict(fieldname="pharma_prescription", label="Verified Prescription",
		fieldtype="Link", options="Prescription", insert_after="customer", no_copy=1)]
	create_custom_fields({"Item": fields, "Batch": batch_fields, "Sales Invoice": invoice_fields}, update=True)
