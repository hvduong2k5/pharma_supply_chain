"""Reproducible pharmacy customizations on ERPNext standard records."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import getdate, today

# Schema pieces the AI Prescription Scan flow depends on (issue #52).
# ``run_pre_deploy_check`` below fails the deploy when any of these is
# missing after ``bench migrate``, instead of letting scans/settings
# break at runtime with obscure errors.
EXPECTED_SCAN_STATUSES = (
	"Pending",
	"Processing",
	"Scanned",
	"Failed",
	"Invoice Draft",
	"Invoiced",
	"Cancelled",
)
EXPECTED_PHARMACY_SETTINGS_FIELDS = (
	"quarantine_warehouse",
	"sales_warehouse",
	"return_warehouse",
	"expiry_alert_days",
	"enforce_verifier_segregation",
	"allow_pharmacist_sales_return",
	"auto_submit_scan_invoice",
	"enable_ai_scan",
	"block_contraindicated_sales",
	"prescription_retention_days",
)
EXPECTED_SCAN_INTAKE_FIELDS = (
	"consent_given",
	"consent_by",
	"consent_on",
	"source_file",
	"source_file_mime",
	"source_file_size",
	"source_file_sha256",
	"source_file_owner",
	"retention_until",
	"interaction_check_status",
	"partial_sale_reason",
	"workflow_state",
	"ocr_job_token",
	"ocr_attempt",
	"ocr_result_json",
	"review_audit",
	"ocr_model_version",
	"ocr_prompt_version",
	"ocr_data_version",
)
EXPECTED_SCAN_ITEM_FIELDS = (
	"resolution_status",
	"resolution_reason",
	"candidate_items",
	"page",
	"bbox",
	"field_confidence",
	"needs_review",
	"reviewed",
	"unreadable",
	"review_reason",
	"match_status",
	"match_score",
	"match_reason",
)
EXPECTED_KNOWLEDGE_DOCUMENT_FIELDS = (
	"title",
	"source_type",
	"item_code",
	"source_checksum",
	"sync_status",
	"access_level",
	"status",
	"version",
)
EXPECTED_KNOWLEDGE_CHUNK_FIELDS = (
	"document",
	"item_code",
	"chunk_index",
	"content",
	"content_hash",
	"status",
	"embedding_model",
	"embedding_json",
)
EXPECTED_PRESCRIPTION_GATE_FIELDS = (
	"consent_given",
	"source_scan",
	"partial_dispense_reason",
)
EXPECTED_INVOICE_CUSTOM_FIELDS = (
	"pharma_prescription",
	"pharma_partial_sale_reason",
)
EXPECTED_ITEM_CUSTOM_FIELDS = (
	"pharma_active_ingredient",
	"pharma_strength",
	"pharma_dosage_form",
	"pharma_registration_number",
	"pharma_storage_condition",
	"pharma_manufacturer_name",
	"pharma_is_prescription_drug",
)


def install_custom_fields():
	"""Install approved pharmacy custom fields and default settings idempotently."""
	item_fields = [
		{"fieldname": "pharma_active_ingredient", "label": "Active Ingredient", "fieldtype": "Data"},
		{"fieldname": "pharma_strength", "label": "Strength", "fieldtype": "Data"},
		{
			"fieldname": "pharma_dosage_form",
			"label": "Dosage Form",
			"fieldtype": "Select",
			"options": "\nTablet\nCapsule\nSyrup\nInjection\nCream\nOintment\nDrops\nMedical Device\nMedical Supply\nOther",
		},
		{"fieldname": "pharma_registration_number", "label": "Registration Number", "fieldtype": "Data"},
		{
			"fieldname": "pharma_storage_condition",
			"label": "Storage Condition",
			"fieldtype": "Data",
		},
		{"fieldname": "pharma_manufacturer_name", "label": "Manufacturer", "fieldtype": "Data"},
		{
			"fieldname": "pharma_is_prescription_drug",
			"label": "Prescription Drug (ETC)",
			"fieldtype": "Check",
			"default": "0",
		},
	]
	previous = "item_name"
	for field in item_fields:
		field["insert_after"] = previous
		previous = field["fieldname"]

	warehouse_fields = [
		{
			"fieldname": "pharma_is_restricted_for_sale",
			"label": "Restricted for Sale",
			"fieldtype": "Check",
			"default": "0",
			"insert_after": "warehouse_type",
		}
	]

	batch_fields = [
		{
			"fieldname": "pharma_quality_status",
			"label": "Pharma Quality Status",
			"fieldtype": "Select",
			"options": "Quarantine\nReleased\nHold\nRecalled",
			"default": "Quarantine",
			"reqd": 1,
			"insert_after": "expiry_date",
			"description": "Controlled by Pharma Batch Release, Drug Recall, and Stock Manager Hold actions.",
		},
		{
			"fieldname": "pharma_approved_by",
			"label": "Approved / Updated By",
			"fieldtype": "Link",
			"options": "User",
			"read_only": 1,
			"insert_after": "pharma_quality_status",
		},
		{
			"fieldname": "pharma_approved_on",
			"label": "Approved / Updated On",
			"fieldtype": "Datetime",
			"read_only": 1,
			"insert_after": "pharma_approved_by",
		},
		{
			"fieldname": "pharma_hold_reason",
			"label": "Hold Reason",
			"fieldtype": "Small Text",
			"depends_on": "eval:doc.pharma_quality_status=='Hold'",
			"insert_after": "pharma_approved_on",
		},
	]

	invoice_fields = [
		{
			"fieldname": "pharma_prescription",
			"label": "Verified Prescription",
			"fieldtype": "Link",
			"options": "Prescription",
			"insert_after": "customer",
			"no_copy": 1,
		},
		{
			"fieldname": "pharma_partial_sale_reason",
			"label": "Partial Sale / Omission Reason",
			"fieldtype": "Small Text",
			"insert_after": "pharma_prescription",
			"no_copy": 1,
			"description": "Bắt buộc ghi lý do khi xuất bán một phần hoặc lược bớt dòng thuốc so với đơn gốc.",
		},
	]

	custom_fields_map = {
		"Item": item_fields,
		"Warehouse": warehouse_fields,
		"Batch": batch_fields,
		"Sales Invoice": invoice_fields,
	}
	if frappe.db.exists("DocType", "POS Invoice"):
		custom_fields_map["POS Invoice"] = [dict(f) for f in invoice_fields]

	create_custom_fields(custom_fields_map, update=True)
	setup_pharma_defaults()


def run_pre_deploy_check():
	"""Verify the migrated schema before deploy (issue #52, AI-R1.1).

		Run after ``bench migrate`` and ``bench clear-cache``::

		    bench --site <site> execute pharma_supply_chain.setup.run_pre_deploy_check

		Throws ``frappe.ValidationError`` listing *every* missing piece so the
		deploy stops here instead of failing later inside Prescription Scan or
	the Pharmacy Settings screens. Returns a summary dict for CI logs.
	"""
	missing = []

	if not frappe.db.exists("DocType", "Prescription Scan"):
		missing.append("DocType Prescription Scan")
		scan_options = []
	else:
		scan_meta = frappe.get_meta("Prescription Scan")
		scan_field = scan_meta.get_field("scan_status") if scan_meta else None
		scan_options = (
			[opt.strip() for opt in (scan_field.options or "").splitlines() if opt.strip()]
			if scan_field
			else []
		)
		for status in EXPECTED_SCAN_STATUSES:
			if status not in scan_options:
				missing.append(f"Prescription Scan.scan_status option '{status}'")
		for fieldname in EXPECTED_SCAN_INTAKE_FIELDS:
			if not scan_meta.has_field(fieldname):
				missing.append(f"Prescription Scan.{fieldname}")

	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		missing.append("DocType Pharmacy Settings")
		settings_fields = []
	else:
		settings_meta = frappe.get_meta("Pharmacy Settings")
		settings_fields = [f for f in EXPECTED_PHARMACY_SETTINGS_FIELDS if settings_meta.has_field(f)]
		for fieldname in EXPECTED_PHARMACY_SETTINGS_FIELDS:
			if fieldname not in settings_fields:
				missing.append(f"Pharmacy Settings.{fieldname}")

	item_meta = frappe.get_meta("Item") if frappe.db.exists("DocType", "Item") else None
	item_fields = [f for f in EXPECTED_ITEM_CUSTOM_FIELDS if item_meta.has_field(f)] if item_meta else []
	for fieldname in EXPECTED_ITEM_CUSTOM_FIELDS:
		if fieldname not in item_fields:
			missing.append(f"Item.{fieldname}")

	scan_item_meta = (
		frappe.get_meta("Prescription Scan Item")
		if frappe.db.exists("DocType", "Prescription Scan Item")
		else None
	)
	for fieldname in EXPECTED_SCAN_ITEM_FIELDS:
		if not scan_item_meta or not scan_item_meta.has_field(fieldname):
			missing.append(f"Prescription Scan Item.{fieldname}")

	rx_meta = frappe.get_meta("Prescription") if frappe.db.exists("DocType", "Prescription") else None
	for fieldname in EXPECTED_PRESCRIPTION_GATE_FIELDS:
		if not rx_meta or not rx_meta.has_field(fieldname):
			missing.append(f"Prescription.{fieldname}")

	for kb_dt, kb_fields in (
		("Pharma Knowledge Document", EXPECTED_KNOWLEDGE_DOCUMENT_FIELDS),
		("Pharma Knowledge Chunk", EXPECTED_KNOWLEDGE_CHUNK_FIELDS),
	):
		kb_meta = frappe.get_meta(kb_dt) if frappe.db.exists("DocType", kb_dt) else None
		for fieldname in kb_fields:
			if not kb_meta or not kb_meta.has_field(fieldname):
				missing.append(f"{kb_dt}.{fieldname}")

	for inv_dt in ("Sales Invoice", "POS Invoice"):
		if frappe.db.exists("DocType", inv_dt):
			inv_meta = frappe.get_meta(inv_dt)
			for fieldname in EXPECTED_INVOICE_CUSTOM_FIELDS:
				if not inv_meta or not inv_meta.has_field(fieldname):
					missing.append(f"{inv_dt}.{fieldname}")

	if missing:
		frappe.throw(
			_(
				"Pre-deploy check thất bại, thiếu: {0}. Hãy chạy lại 'bench migrate' rồi 'bench clear-cache'."
			).format("; ".join(missing))
		)

	return {
		"scan_status_options": scan_options,
		"pharmacy_settings_fields": settings_fields,
		"item_custom_fields": item_fields,
	}


def after_install():
	install_custom_fields()

	for doctype in ("Item", "Warehouse", "Batch", "Sales Invoice", "POS Invoice"):
		if frappe.db.exists("DocType", doctype):
			frappe.db.updatedb(doctype)

	# A new site gets a small, realistic Vietnamese catalog (units, groups,
	# suppliers, prices, batches, stock, serial numbers) instead of the whole
	# 54k-row national list. Set pharma_seed_demo_catalog_on_install = 0 to skip.
	if frappe.conf.get("pharma_seed_demo_catalog_on_install", 1) not in (0, "0", False):
		from pharma_supply_chain.demo_catalog import seed_demo_catalog

		summary = seed_demo_catalog()
		frappe.logger("pharma").info("Seeded demo catalog: %s", summary)

	# The full national catalog remains an explicit opt-in for production sites.
	if frappe.conf.get("pharma_import_full_catalog_on_install", 0) in (1, "1", True):
		from pharma_supply_chain.catalog_import import import_drug_catalog

		import_drug_catalog()

		if frappe.conf.get("pharma_load_dav_updates_on_install", 1) not in (0, "0", False):
			from pharma_supply_chain.dav_import import apply_updates_file

			apply_updates_file(apply=True)


def setup_pharma_defaults():
	"""Create Pharma Pharmacist role, standard UOMs, Item Groups, and FEFO Stock Settings."""
	if not frappe.db.exists("Role", "Pharma Pharmacist"):
		frappe.get_doc({"doctype": "Role", "role_name": "Pharma Pharmacist", "desk_access": 1}).insert(
			ignore_permissions=True
		)

	# Pharmacist, storekeeper and stock manager land in the /pharma portal
	# (Role.home_page wins over the hooks fallback; hooks.role_home_page mirrors it).
	for role_name in ("Pharma Pharmacist", "Stock User", "Stock Manager"):
		if frappe.db.exists("Role", role_name) and not frappe.db.get_value("Role", role_name, "home_page"):
			frappe.db.set_value("Role", role_name, "home_page", "/pharma", update_modified=False)

	# A per-user default_workspace overrides Role.home_page; clear it for
	# business-role users so the portal landing applies on every site.
	if frappe.get_meta("User").has_field("default_workspace"):
		portal_users = frappe.get_all(
			"Has Role",
			filters={"role": ["in", ["Pharma Pharmacist", "Stock User", "Stock Manager"]]},
			fields=["parent", "role"],
			limit=0,
		)
		for row in portal_users:
			if row.role == "Stock Manager" and not frappe.db.get_value(
				"Has Role",
				{"parent": row.parent, "role": "System Manager"},
				"name",
			):
				frappe.db.set_value("User", row.parent, "default_workspace", "", update_modified=False)
			elif row.role in ("Pharma Pharmacist", "Stock User"):
				frappe.db.set_value("User", row.parent, "default_workspace", "", update_modified=False)

	role_profiles = {
		"Pharma Storekeeper": ["Stock User", "Purchase User"],
		"Pharma Pharmacist Profile": ["Pharma Pharmacist", "Sales User"],
		"Pharma Manager": ["Stock Manager", "Sales Manager", "Accounts Manager", "Purchase Manager"],
	}
	if frappe.db.exists("DocType", "Role Profile"):
		for profile_name, role_list in role_profiles.items():
			valid_roles = [r for r in role_list if frappe.db.exists("Role", r)]
			if not valid_roles:
				continue
			if not frappe.db.exists("Role Profile", profile_name):
				frappe.get_doc(
					{
						"doctype": "Role Profile",
						"role_profile": profile_name,
						"roles": [{"role": r} for r in valid_roles],
					}
				).insert(ignore_permissions=True)

	if frappe.db.exists("DocType", "Batch"):
		from frappe.permissions import add_permission, update_permission_property

		for role, ptypes in (
			("Stock Manager", ("select", "read")),
			("Stock User", ("select", "read")),
			("Pharma Pharmacist", ("select", "read")),
		):
			if not frappe.db.exists(
				"Custom DocPerm", {"parent": "Batch", "role": role, "permlevel": 0, "select": 1}
			):
				add_permission("Batch", role, 0, ptype="select")
				for ptype in ptypes:
					update_permission_property("Batch", role, 0, ptype, 1)

	for target_dt, role_grants in (
		(
			"Payment Entry",
			(("Pharma Pharmacist", ("select", "read", "create", "write", "submit")),),
		),
		(
			"Account",
			# ERPNext's standard receipt builder checks read access to cash/bank accounts.
			(("Pharma Pharmacist", ("select", "read")),),
		),
		(
			"Sales Invoice",
			(
				("Pharma Pharmacist", ("select", "read", "create", "write", "submit", "print")),
				("Sales User", ("select", "read", "create", "write", "submit", "print")),
			),
		),
		(
			"Serial and Batch Bundle",
			(
				("Pharma Pharmacist", ("select", "read", "create", "write", "submit")),
				("Sales User", ("select", "read", "create", "write", "submit")),
			),
		),
		(
			"Serial No",
			(
				("Pharma Pharmacist", ("select", "read", "write")),
				("Sales User", ("select", "read", "write")),
			),
		),
		(
			"Item",
			(
				("Stock Manager", ("select", "read", "create", "write")),
				# ERPNext checks Item read access while validating invoice rows.
				("Pharma Pharmacist", ("select", "read")),
			),
		),
		(
			"Customer",
			(
				("Sales Manager", ("select", "read", "create", "write")),
				("Pharma Pharmacist", ("select", "read", "create", "write")),
				("Sales User", ("select", "read", "create", "write")),
			),
		),
		(
			"Supplier",
			(
				("Purchase Manager", ("select", "read", "create", "write")),
				("Stock Manager", ("select", "read", "create", "write")),
				("Purchase User", ("select", "read", "create")),
				# #112: Stock User quick-creates suppliers on Purchase Receipts.
				("Stock User", ("select", "read", "create")),
			),
		),
		(
			"UOM",
			(
				("Stock User", ("select", "read", "create", "write", "delete")),
				("Stock Manager", ("select", "read", "create", "write", "delete")),
				("Item Manager", ("select", "read", "create", "write", "delete")),
			),
		),
		(
			"Item Group",
			(
				("Stock Manager", ("select", "read", "create", "write", "delete")),
				("Item Manager", ("select", "read", "create", "write", "delete")),
			),
		),
		# #112: legacy Custom DocPerms on Prescription (Pharmacist/System
		# Manager only) override the standard DocPerms and lock out sales
		# managers, who must be able to view prescriptions read-only.
		(
			"Prescription",
			(
				("Sales Manager", ("select", "read", "report", "print")),
				("Sales Master Manager", ("select", "read", "report", "print")),
				("Sales User", ("select", "read")),
			),
		),
		# ERPNext get_pos_profile() requires read on POS Profile during POS
		# checkout / sales return, but its standard DocPerms only grant read
		# to Accounts Manager/Accounts User (Sales Manager is select-only),
		# so pharmacists (Pharma Pharmacist + Sales User) hit a 403 on a
		# fresh site. Grant read to every POS-facing role and restate the
		# standard Accounts grants, because Custom DocPerms replace the
		# standard DocPerms for the whole DocType once any exist.
		(
			"POS Profile",
			(
				(
					"Accounts Manager",
					("select", "read", "create", "write", "delete", "report", "print", "email", "share"),
				),
				("Accounts User", ("select", "read", "report", "print", "email")),
				("Sales Manager", ("select", "read")),
				("Sales User", ("select", "read")),
				("Pharma Pharmacist", ("select", "read")),
			),
		),
	):
		if frappe.db.exists("DocType", target_dt):
			from frappe.permissions import add_permission, update_permission_property

			for role, ptypes in role_grants:
				if not frappe.db.exists("Role", role):
					continue
				if target_dt in ("Payment Entry", "Account"):
					# Repair partial grants on existing sites as well as new installs.
					# No cancellation/deletion or Accounts User role is granted.
					if not frappe.db.exists(
						"Custom DocPerm", {"parent": target_dt, "role": role, "permlevel": 0}
					):
						add_permission(target_dt, role, 0, ptype="read")
					for ptype in ptypes:
						update_permission_property(target_dt, role, 0, ptype, 1)
					continue
				check_key = "delete" if "delete" in ptypes else ("write" if "write" in ptypes else "create")
				if not frappe.db.exists(
					"Custom DocPerm",
					{"parent": target_dt, "role": role, "permlevel": 0, check_key: 1},
				):
					add_permission(target_dt, role, 0, ptype="read")
					for ptype in ptypes:
						update_permission_property(target_dt, role, 0, ptype, 1)

	for uom_name in (
		"Viên",
		"Vỉ",
		"Hộp",
		"Cái",
		"Ống",
		"Lọ",
		"Gói",
		"Chai",
		"Bộ",
		"Tuýp",
		"Cuộn",
		"Sợi",
		"Lít",
		"Kg",
		"ml",
		"Túi",
		"Miếng",
		"Can",
		"Thùng",
		"Tờ",
		"Đôi",
		"Gam",
		"Test",
	):
		if not frappe.db.exists("UOM", uom_name):
			frappe.get_doc(
				{
					"doctype": "UOM",
					"uom_name": uom_name,
					"must_be_whole_number": 0 if uom_name in ("Lít", "Kg", "ml", "Gam") else 1,
				}
			).insert(ignore_permissions=True)

	parent_group = None
	if frappe.db.exists("Item Group", "All Item Groups"):
		parent_group = "All Item Groups"
	else:
		parent_group = frappe.db.get_value("Item Group", {"is_group": 1}, "name")

	if parent_group:
		for group_name in (
			"Thuốc kê đơn (ETC)",
			"Thuốc không kê đơn (OTC)",
			"Thiết bị y tế",
			"Vật tư y tế",
			"Hóa chất xét nghiệm",
		):
			if not frappe.db.exists("Item Group", group_name):
				frappe.get_doc(
					{
						"doctype": "Item Group",
						"item_group_name": group_name,
						"parent_item_group": parent_group,
						"is_group": 0,
					}
				).insert(ignore_permissions=True)

	if frappe.db.exists("DocType", "Stock Settings"):
		stock_meta = frappe.get_meta("Stock Settings")
		defaults = {
			"pick_serial_and_batch_based_on": "Expiry",
			"allow_negative_stock": 0,
			"allow_negative_stock_for_batch": 0,
			"use_serial_batch_fields": 1,
			"auto_create_serial_and_batch_bundle_for_outward": 1,
			"enable_serial_and_batch_no_for_item": 1,
		}
		for fieldname, value in defaults.items():
			if stock_meta.has_field(fieldname):
				frappe.db.set_single_value("Stock Settings", fieldname, value)

	if frappe.db.exists("DocType", "Pharmacy Settings"):
		# AI-R7.3 kill switch and the #63 contraindicated-sales gate default
		# ON (meta default "1"), but Frappe casts a missing Singles row for a
		# Check field to 0 — seed missing rows once so migrated/existing
		# sites are not silently disabled. An explicit stored 0 (operator
		# turned it off) is never overwritten.
		# tabSingles has no `creation` column, so get_all's default ordering
		# fails on it — query the table directly (parameterised).
		for fieldname in ("enable_ai_scan", "block_contraindicated_sales"):
			if not frappe.get_meta("Pharmacy Settings").has_field(fieldname):
				continue
			has_row = frappe.db.sql(
				"SELECT value FROM tabSingles WHERE doctype=%s AND field=%s LIMIT 1",
				("Pharmacy Settings", fieldname),
			)
			if not has_row:
				frappe.db.set_single_value("Pharmacy Settings", fieldname, 1)


def ensure_erpnext_prerequisites(country="Vietnam", currency="VND"):
	"""Ensure ERPNext setup-wizard base records exist on fresh sites before Company creation."""
	if not frappe.db.exists("Warehouse Type", "Transit") or not frappe.db.exists(
		"Stock Entry Type", "Material Transfer"
	):
		from erpnext.setup.setup_wizard.operations.install_fixtures import (
			install as install_erpnext_fixtures,
		)

		install_erpnext_fixtures(country=country)

	if frappe.db.exists("Currency", currency):
		frappe.db.set_value("Currency", currency, "enabled", 1)

	for pl_name, buying, selling in (("Standard Buying", 1, 0), ("Standard Selling", 0, 1)):
		if not frappe.db.exists("Price List", pl_name):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": pl_name,
					"currency": currency,
					"buying": buying,
					"selling": selling,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)

	if frappe.db.exists("DocType", "Selling Settings") and not frappe.db.get_single_value(
		"Selling Settings", "selling_price_list"
	):
		frappe.db.set_single_value("Selling Settings", "selling_price_list", "Standard Selling")
	if frappe.db.exists("DocType", "Buying Settings") and not frappe.db.get_single_value(
		"Buying Settings", "buying_price_list"
	):
		frappe.db.set_single_value("Buying Settings", "buying_price_list", "Standard Buying")

	current_date = getdate(today())
	year_str = str(current_date.year)
	has_fy = frappe.db.exists(
		"Fiscal Year",
		{"year_start_date": ["<=", current_date], "year_end_date": [">=", current_date]},
	)
	if not has_fy and not frappe.db.exists("Fiscal Year", year_str):
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": year_str,
				"year_start_date": f"{year_str}-01-01",
				"year_end_date": f"{year_str}-12-31",
			}
		).insert(ignore_permissions=True)

	setup_pharma_defaults()
