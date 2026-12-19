app_name = "pharma_supply_chain"
app_title = "Pharma Supply Chain"
app_publisher = "hvd"
app_description = "Pharma Supply Chain"
app_email = "hd2005555@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext"]
add_to_apps_screen = [
	{
		"name": app_name,
		"title": app_title,
		"logo": "/assets/pharma_supply_chain/pharma.svg",
		"route": "/pharma",
		"sequence_id": 2,
	}
]
after_install = [
	"pharma_supply_chain.setup.after_install",
	"pharma_supply_chain.clinical_data.migrate_legacy_ingredients",
]
after_migrate = "pharma_supply_chain.setup.install_custom_fields"

doctype_js = {
	"Pharma Active Ingredient": "public/js/clinical_governance.js",
	"Pharma Mapping Review": "public/js/clinical_governance.js",
	"Pharma Interaction Evidence": "public/js/clinical_governance.js",
	"Pharma Interaction Rule": "public/js/clinical_governance.js",
	"Pharma Knowledge Document": "public/js/pharma_knowledge_document.js",
}

scheduler_events = {
	"daily": ["pharma_supply_chain.alerts.near_expiry"],
	"cron": {"*/10 * * * *": ["pharma_supply_chain.scan_review.expire_stale_jobs"]},
}
doc_events = {
	"Item": {
		"validate": "pharma_supply_chain.clinical_data.validate_item_ingredients",
		"after_insert": "pharma_supply_chain.knowledge_base.enqueue_item_sync_from_doc",
		"on_update": "pharma_supply_chain.knowledge_base.enqueue_item_sync_from_doc",
		"on_trash": "pharma_supply_chain.knowledge_base.enqueue_item_sync_from_doc",
	},
	"Sales Invoice": {
		"validate": [
			"pharma_supply_chain.quality.invoice",
			"pharma_supply_chain.dispensing.validate_prescription_invoice",
			"pharma_supply_chain.interaction_engine.validate_no_contraindicated_sale",
		],
		"before_submit": [
			"pharma_supply_chain.quality.invoice",
			"pharma_supply_chain.dispensing.validate_prescription_invoice",
			"pharma_supply_chain.interaction_engine.validate_no_contraindicated_sale",
		],
		"on_submit": "pharma_supply_chain.dispensing.dispense",
		"on_cancel": "pharma_supply_chain.dispensing.undo_dispense",
		"on_trash": "pharma_supply_chain.dispensing.unlink_draft_invoice",
	},
	"POS Invoice": {
		"validate": [
			"pharma_supply_chain.quality.invoice",
			"pharma_supply_chain.dispensing.validate_prescription_invoice",
			"pharma_supply_chain.interaction_engine.validate_no_contraindicated_sale",
		],
		"before_submit": [
			"pharma_supply_chain.quality.invoice",
			"pharma_supply_chain.dispensing.validate_prescription_invoice",
			"pharma_supply_chain.interaction_engine.validate_no_contraindicated_sale",
		],
	},
	"Delivery Note": {
		"validate": "pharma_supply_chain.quality.invoice",
		"before_submit": "pharma_supply_chain.quality.invoice",
	},
	"Purchase Receipt": {
		"validate": "pharma_supply_chain.quality.validate_purchase_receipt",
		"before_submit": "pharma_supply_chain.quality.validate_purchase_receipt",
	},
	"Batch": {
		"validate": "pharma_supply_chain.quality.protect_batch",
		"on_update": "pharma_supply_chain.knowledge_base.enqueue_stock_item_sync",
	},
	"Stock Entry": {"before_submit": "pharma_supply_chain.quality.protect_transfer"},
	"Stock Ledger Entry": {
		"on_submit": "pharma_supply_chain.knowledge_base.enqueue_stock_item_sync",
	},
	"Stock Reservation Entry": {
		"on_submit": "pharma_supply_chain.knowledge_base.enqueue_stock_item_sync",
		"on_cancel": "pharma_supply_chain.knowledge_base.enqueue_stock_item_sync",
	},
	"Serial and Batch Bundle": {"validate": "pharma_supply_chain.batch_controls.validate_bundle"},
}

app_include_css = "/assets/pharma_supply_chain/css/pharma_desk.css"
app_include_js = "/assets/pharma_supply_chain/js/pharma_desk.js"

doctype_js = {
	"Batch": "public/js/batch.js",
	"Prescription": "public/js/prescription.js",
	"Pharma Batch Release": "public/js/pharma_batch_release.js",
	"Prescription Scan": "public/js/prescription_scan.js",
}

fixtures = [
	{"dt": "Role", "filters": [["name", "in", ["Pharma Pharmacist"]]]},
]


# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "pharma_supply_chain",
# 		"logo": "/assets/pharma_supply_chain/logo.png",
# 		"title": "Pharma Supply Chain",
# 		"route": "/pharma_supply_chain",
# 		"has_permission": "pharma_supply_chain.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `pharma_supply_chain/dock/pharma_supply_chain/pharma_supply_chain.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/pharma_supply_chain/css/pharma_supply_chain.css"
# app_include_js = "/assets/pharma_supply_chain/js/pharma_supply_chain.js"

# include js, css files in header of web template
# web_include_css = "/assets/pharma_supply_chain/css/pharma_supply_chain.css"
# web_include_js = "/assets/pharma_supply_chain/js/pharma_supply_chain.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "pharma_supply_chain/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "pharma_supply_chain/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

before_request = ["pharma_supply_chain.portal_guard.before_request"]

extend_bootinfo = ["pharma_supply_chain.portal_guard.extend_bootinfo_hide_erpnext_app"]

# website user home page (by Role)
# Pharmacist, storekeeper and stock manager work in the /pharma portal only;
# Desk stays for administrators (System Manager) and support.
role_home_page = {
	"Pharma Pharmacist": "/pharma",
	"Stock User": "/pharma",
	"Stock Manager": "/pharma",
}

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "pharma_supply_chain.utils.jinja_methods",
# 	"filters": "pharma_supply_chain.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "pharma_supply_chain.install.before_install"
# after_install = "pharma_supply_chain.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "pharma_supply_chain.uninstall.before_uninstall"
# after_uninstall = "pharma_supply_chain.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "pharma_supply_chain.utils.before_app_install"
# after_app_install = "pharma_supply_chain.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "pharma_supply_chain.utils.before_app_uninstall"
# after_app_uninstall = "pharma_supply_chain.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "pharma_supply_chain.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "pharma_supply_chain.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "pharma_supply_chain.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["pharma_supply_chain.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"pharma_supply_chain.tasks.all"
# 	],
# 	"daily": [
# 		"pharma_supply_chain.tasks.daily"
# 	],
# 	"hourly": [
# 		"pharma_supply_chain.tasks.hourly"
# 	],
# 	"weekly": [
# 		"pharma_supply_chain.tasks.weekly"
# 	],
# 	"monthly": [
# 		"pharma_supply_chain.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "pharma_supply_chain.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "pharma_supply_chain.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "pharma_supply_chain.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "pharma_supply_chain.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["pharma_supply_chain.utils.before_request"]
# after_request = ["pharma_supply_chain.utils.after_request"]

# Job Events
# ----------
# before_job = ["pharma_supply_chain.utils.before_job"]
# after_job = ["pharma_supply_chain.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"pharma_supply_chain.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
