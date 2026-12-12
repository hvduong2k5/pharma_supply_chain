import frappe


def execute():
	# One-time rollout for the new gate switch: sites that saved Pharmacy
	# Settings after the field was added carry the Singles default-trap
	# value 0 even though the intended default is enabled (1). No operator
	# can have intentionally disabled the gate before this patch existed,
	# so seeding 1 here is safe; later explicit 0 values are never touched
	# because patches run once per site.
	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		return
	if not frappe.get_meta("Pharmacy Settings").has_field("block_contraindicated_sales"):
		return
	rows = frappe.db.sql(
		"SELECT value FROM tabSingles WHERE doctype=%s AND field=%s LIMIT 1",
		("Pharmacy Settings", "block_contraindicated_sales"),
	)
	if not rows or str(rows[0][0]) != "1":
		frappe.db.set_single_value("Pharmacy Settings", "block_contraindicated_sales", 1)
