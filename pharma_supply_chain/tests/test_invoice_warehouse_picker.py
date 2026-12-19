"""Issue #92/#93 regression tests: configured sales warehouse only, and
invoice item search limited to items with sellable available stock.

Fixtures reuse the shared helpers from test_prescription_ai (#52) so item
and settings state is forced back to known values regardless of site data.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, now_datetime, today

from pharma_supply_chain.api.portal import (
	create_sales_invoice,
	get_sales_warehouse_config,
	list_serial_numbers,
	search_invoice_items,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.test_prescription_ai import (
	COMPANY,
	Q_WH,
	R_WH,
	S_WH,
	_ensure_item_forced,
	_ensure_warehouse_forced,
	_force_pharmacy_settings,
)

OTHER_COMPANY = "ZZ92 Other Company"
CUSTOMER = "ZZ92 Invoice Picker Customer"
AVAIL_ITEM = "ZZ92-AVAIL"
SERIAL_ITEM = "ZZ92-SERIAL"


def _stock_entry(rows):
	se = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": COMPANY,
			"items": rows,
		}
	)
	se.insert(ignore_permissions=True)
	se.submit()
	return se


def _make_batch(batch_id, item_code, expiry_days, quality="Released"):
	if not frappe.db.exists("Batch", batch_id):
		frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": batch_id,
				"item": item_code,
				"expiry_date": add_days(today(), 180),
			}
		).insert(ignore_permissions=True)
	frappe.db.set_value("Batch", batch_id, "pharma_quality_status", quality)
	frappe.db.set_value("Batch", batch_id, "expiry_date", add_days(today(), expiry_days))


class TestInvoiceWarehouseAndPicker(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		# Clean CI sites may lack base fixtures (e.g. Warehouse Type
		# "Transit") that Company.on_update needs for default warehouses.
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")
		if not frappe.db.exists("Company", COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": COMPANY,
					"abbr": "PAI",
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Company", OTHER_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": OTHER_COMPANY,
					"abbr": "ZO",
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)
		for full_name, wh_name, restricted in (
			(Q_WH, "Quarantine", 1),
			(S_WH, "Sales", 0),
			(R_WH, "Return", 1),
		):
			_ensure_warehouse_forced(full_name, wh_name, restricted)
		if not frappe.db.exists("Customer", CUSTOMER):
			cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
			terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": CUSTOMER,
					"customer_type": "Individual",
					"customer_group": cg,
					"territory": terr,
				}
			).insert(ignore_permissions=True)

		_ensure_item_forced(AVAIL_ITEM, item_name="ZZ92 Avail Drug 10mg", ingredient="zz92-avail")
		_ensure_item_forced("ZZ92-NOSTOCK", item_name="ZZ92 Nostock Drug 10mg", ingredient="zz92-nostock")
		_ensure_item_forced("ZZ92-QONLY", item_name="ZZ92 Qonly Drug 10mg", ingredient="zz92-qonly")
		_ensure_item_forced(
			"ZZ92-HOLD",
			item_name="ZZ92 Hold Drug 10mg",
			ingredient="zz92-hold",
			has_batch_no=1,
			create_new_batch=0,
			has_expiry_date=1,
			shelf_life_in_days=365,
		)
		_ensure_item_forced(
			"ZZ92-EXPIRED",
			item_name="ZZ92 Expired Drug 10mg",
			ingredient="zz92-expired",
			has_batch_no=1,
			create_new_batch=0,
			has_expiry_date=1,
			shelf_life_in_days=365,
		)
		_ensure_item_forced(
			"ZZ92-BATCH",
			item_name="ZZ92 Batch Drug 10mg",
			ingredient="zz92-batch",
			has_batch_no=1,
			create_new_batch=0,
			has_expiry_date=1,
			shelf_life_in_days=365,
		)
		_ensure_item_forced(
			SERIAL_ITEM, item_name="ZZ92 Serial Device", ingredient="zz92-serial", has_serial_no=1
		)

		_make_batch("ZZ92-LOT-HOLD", "ZZ92-HOLD", 180, quality="Hold")
		# Expired only after receipt: Stock Entry refuses already-expired batches.
		_make_batch("ZZ92-LOT-EXP", "ZZ92-EXPIRED", 180, quality="Released")
		_make_batch("ZZ92-LOT-OK", "ZZ92-BATCH", 180, quality="Released")

		# Receipts are topped up to known levels only, so committed leftovers
		# from a previous local run cannot duplicate serials or inflate stock.
		def _bin_qty(code, warehouse):
			return flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": warehouse}, "actual_qty"))

		rows = []
		for code, warehouse, target, extra in (
			(AVAIL_ITEM, S_WH, 50, {}),
			("ZZ92-QONLY", Q_WH, 30, {}),
			("ZZ92-HOLD", S_WH, 20, {"batch_no": "ZZ92-LOT-HOLD", "use_serial_batch_fields": 1}),
			("ZZ92-EXPIRED", S_WH, 20, {"batch_no": "ZZ92-LOT-EXP", "use_serial_batch_fields": 1}),
			("ZZ92-BATCH", S_WH, 40, {"batch_no": "ZZ92-LOT-OK", "use_serial_batch_fields": 1}),
		):
			missing = target - _bin_qty(code, warehouse)
			if missing > 0:
				rows.append(
					{
						"item_code": code,
						"t_warehouse": warehouse,
						"qty": missing,
						"uom": "Viên",
						"basic_rate": 1000,
						**extra,
					}
				)
		existing_serials = set(
			frappe.get_all(
				"Serial No",
				filters={"name": ["in", ["ZZ92-SN-01", "ZZ92-SN-02", "ZZ92-SN-03"]]},
				pluck="name",
				limit=0,
			)
			or []
		)
		missing_serials = [s for s in ("ZZ92-SN-01", "ZZ92-SN-02", "ZZ92-SN-03") if s not in existing_serials]
		if missing_serials:
			rows.append(
				{
					"item_code": SERIAL_ITEM,
					"t_warehouse": S_WH,
					"qty": len(missing_serials),
					"uom": "Viên",
					"basic_rate": 5000,
					"serial_no": "\n".join(missing_serials),
					"use_serial_batch_fields": 1,
				}
			)
		if rows:
			_stock_entry(rows)

		frappe.db.set_value("Batch", "ZZ92-LOT-EXP", "expiry_date", add_days(today(), -5))
		cls._seed_pagination_items()

	@classmethod
	def _seed_pagination_items(cls):
		frappe.db.sql("DELETE FROM `tabBin` WHERE name LIKE 'ZZ92-PG-BIN-%'")
		now = str(now_datetime())
		for i in range(1, 106):
			code = f"ZZ92-PG-{i:03d}"
			_ensure_item_forced(code, item_name=f"ZZ92 PG Drug {i:03d}", ingredient="zz92-pg")
			frappe.db.sql(
				"INSERT INTO `tabBin` (name, creation, modified, modified_by, owner, docstatus,"
				" idx, item_code, warehouse, actual_qty, reserved_qty, projected_qty, valuation_rate)"
				" VALUES (%s,%s,%s,%s,%s,0,0,%s,%s,7,0,7,1000)",
				(f"ZZ92-PG-BIN-{i:03d}", now, now, "Administrator", "Administrator", code, S_WH),
			)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		self._ensure_fixture_stock()

	def _ensure_fixture_stock(self):
		# Top fixture stock back up to known levels so each test is
		# independent of execution order / earlier invoice submissions.
		rows = []
		avail = flt(frappe.db.get_value("Bin", {"item_code": AVAIL_ITEM, "warehouse": S_WH}, "actual_qty"))
		if avail < 50:
			rows.append(
				{
					"item_code": AVAIL_ITEM,
					"t_warehouse": S_WH,
					"qty": 50 - avail,
					"uom": "Viên",
					"basic_rate": 1000,
				}
			)
		batch_qty = flt(
			frappe.db.get_value("Bin", {"item_code": "ZZ92-BATCH", "warehouse": S_WH}, "actual_qty")
		)
		if batch_qty < 40:
			rows.append(
				{
					"item_code": "ZZ92-BATCH",
					"t_warehouse": S_WH,
					"qty": 40 - batch_qty,
					"uom": "Viên",
					"basic_rate": 1000,
					"batch_no": "ZZ92-LOT-OK",
					"use_serial_batch_fields": 1,
				}
			)
		active_serials = frappe.db.count(
			"Serial No",
			{"item_code": SERIAL_ITEM, "warehouse": S_WH, "status": "Active"},
		)
		if active_serials < 3:
			missing = 3 - active_serials
			serial_names = "\n".join(f"ZZ92-SN-T{frappe.generate_hash(length=4)}-{i}" for i in range(missing))
			rows.append(
				{
					"item_code": SERIAL_ITEM,
					"t_warehouse": S_WH,
					"qty": missing,
					"uom": "Viên",
					"basic_rate": 5000,
					"serial_no": serial_names,
					"use_serial_batch_fields": 1,
				}
			)
		if rows:
			_stock_entry(rows)

	def tearDown(self):
		frappe.set_user("Administrator")
		_force_pharmacy_settings()
		super().tearDown()

	def _payload(self, **overrides):
		payload = {
			"customer": CUSTOMER,
			"submit": 1,
			"update_stock": 1,
			"items": [{"item_code": AVAIL_ITEM, "qty": 2, "uom": "Viên", "rate": 2000}],
		}
		payload.update(overrides)
		return payload

	# --- #92 warehouse configuration ---

	def test_valid_config_and_invoice_uses_configured_warehouse(self):
		config = get_sales_warehouse_config()
		self.assertTrue(config["valid"], config)
		self.assertEqual(config["warehouse"], S_WH)
		result = create_sales_invoice(self._payload())
		inv = frappe.get_doc("Sales Invoice", result["name"])
		self.assertEqual(inv.set_warehouse, S_WH)
		self.assertEqual(inv.items[0].warehouse, S_WH)
		self.assertEqual(inv.docstatus, 1)

	def test_payload_other_warehouse_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(self._payload(warehouse=Q_WH))
		row_spoof = self._payload(
			items=[{"item_code": AVAIL_ITEM, "qty": 1, "uom": "Viên", "rate": 2000, "warehouse": R_WH}]
		)
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(row_spoof)

	def test_unconfigured_sales_warehouse_blocks_create(self):
		# Bypass the Settings document validate (mandatory/distinct rules)
		# to simulate a cleared/misconfigured sales warehouse row.
		frappe.db.set_single_value("Pharmacy Settings", "sales_warehouse", "")
		try:
			config = get_sales_warehouse_config()
			self.assertFalse(config["valid"])
			with self.assertRaises(frappe.ValidationError):
				create_sales_invoice(self._payload())
			with self.assertRaises(frappe.ValidationError):
				search_invoice_items(search="ZZ92")
		finally:
			_force_pharmacy_settings()

	def _ensure_named_warehouse(self, warehouse_name, company, is_group=0):
		existing = frappe.db.get_value(
			"Warehouse", {"warehouse_name": warehouse_name, "company": company}, "name"
		)
		if existing:
			return frappe._dict(name=existing)
		return frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": warehouse_name,
				"company": company,
				"is_group": is_group,
			}
		).insert(ignore_permissions=True)

	def test_invalid_sales_warehouse_configs(self):
		other_wh = self._ensure_named_warehouse("ZZ92 Other Wh", OTHER_COMPANY)
		group_wh = self._ensure_named_warehouse("ZZ92 Group Wh", COMPANY, is_group=1)
		for label, wh in (
			("quarantine", Q_WH),
			("return", R_WH),
			("other-company", other_wh.name),
			("group", group_wh.name),
		):
			with self.subTest(config=label):
				# Bypass Settings validate (distinct-warehouse rules) to
				# simulate a misconfigured sales warehouse row.
				frappe.db.set_single_value("Pharmacy Settings", "sales_warehouse", wh)
				try:
					config = get_sales_warehouse_config()
					self.assertFalse(config["valid"], config)
					with self.assertRaises(frappe.ValidationError):
						create_sales_invoice(self._payload())
				finally:
					_force_pharmacy_settings()

	def test_company_spoof_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(self._payload(company=OTHER_COMPANY))

	# --- #93 invoice item search with available stock ---

	def test_ordinary_picker_excludes_prescription_drugs_before_paging_but_shared_search_keeps_them(self):
		original = frappe.db.get_value("Item", AVAIL_ITEM, "pharma_is_prescription_drug")
		frappe.db.set_value("Item", AVAIL_ITEM, "pharma_is_prescription_drug", 1)
		self.assertEqual(search_invoice_items(search="ZZ92 Avail", non_prescription_only=1)["items"], [])
		self.assertEqual(search_invoice_items(search="ZZ92 Avail")["items"][0]["item_code"], AVAIL_ITEM)
		frappe.db.set_value("Item", AVAIL_ITEM, "pharma_is_prescription_drug", original)
		frappe.db.set_value("Item", "ZZ92-PG-001", "pharma_is_prescription_drug", 1)
		page = search_invoice_items(search="ZZ92 PG", non_prescription_only=1, limit=20)
		self.assertEqual(len(page["items"]), 20)
		self.assertTrue(page["has_next"])
		self.assertTrue(all(not row["pharma_is_prescription_drug"] for row in page["items"]))
		frappe.db.set_value("Item", "ZZ92-PG-001", "pharma_is_prescription_drug", 0)
		for term in ("ZZ92 Nostock", "ZZ92 Qonly", "ZZ92 Hold", "ZZ92 Expired"):
			self.assertEqual(search_invoice_items(search=term, non_prescription_only=1)["items"], [])

	def test_serial_list_uses_real_stock_records_and_permission_aware_pagination(self):
		before = frappe.db.count("Serial No")
		page = list_serial_numbers(search=SERIAL_ITEM, warehouse=S_WH, status="Active", limit=1)
		self.assertEqual(len(page["items"]), 1)
		self.assertGreaterEqual(page["total"], 3)
		self.assertTrue(page["has_next"])
		row = page["items"][0]
		self.assertEqual(row["item_code"], SERIAL_ITEM)
		self.assertEqual(row["warehouse"], S_WH)
		self.assertEqual(row["status"], "Active")
		self.assertEqual(
			frappe.db.get_value("Serial No", row["name"], "reference_name"), row["reference_name"]
		)
		self.assertNotEqual(
			row["name"],
			list_serial_numbers(search=SERIAL_ITEM, warehouse=S_WH, status="Active", limit=1, start=1)[
				"items"
			][0]["name"],
		)
		self.assertEqual(frappe.db.count("Serial No"), before)
		with patch(
			"pharma_supply_chain.api.portal.frappe.has_permission", side_effect=frappe.PermissionError
		):
			with self.assertRaises(frappe.PermissionError):
				list_serial_numbers()

	def test_search_only_returns_available_stock(self):
		avail = search_invoice_items(search="ZZ92 Avail", limit=5)
		self.assertEqual(avail["warehouse"], S_WH)
		self.assertEqual([row["item_code"] for row in avail["items"]], [AVAIL_ITEM])
		# Compare against the live Bin quantity: a prior failed-submit test
		# can leave Bin at an intermediate value despite fixture top-ups.
		bin_avail = flt(
			frappe.db.get_value("Bin", {"item_code": AVAIL_ITEM, "warehouse": S_WH}, "actual_qty")
		)
		self.assertGreater(bin_avail, 0)
		self.assertEqual(avail["items"][0]["available_qty"], bin_avail)

		batch = search_invoice_items(search="zz92-batch", limit=5)
		bin_batch = flt(
			frappe.db.get_value("Bin", {"item_code": "ZZ92-BATCH", "warehouse": S_WH}, "actual_qty")
		)
		self.assertEqual(batch["items"][0]["available_qty"], bin_batch)
		self.assertEqual(batch["items"][0]["fefo_batch"], "ZZ92-LOT-OK")

		serial = search_invoice_items(search="ZZ92 Serial", limit=5)
		active_serials = frappe.db.count(
			"Serial No",
			{"item_code": SERIAL_ITEM, "warehouse": S_WH, "status": "Active"},
		)
		self.assertEqual(serial["items"][0]["available_qty"], float(active_serials))
		self.assertGreater(active_serials, 0)

		for term in ("ZZ92 Nostock", "ZZ92 Qonly", "ZZ92 Hold", "ZZ92 Expired"):
			with self.subTest(term=term):
				self.assertEqual(search_invoice_items(search=term, limit=5)["items"], [])

	def test_search_pagination_beyond_first_100_items(self):
		page0 = search_invoice_items(search="ZZ92 PG", limit=20, start=0)
		self.assertEqual(len(page0["items"]), 20)
		self.assertTrue(page0["has_next"])
		page5 = search_invoice_items(search="ZZ92 PG", limit=20, start=100)
		self.assertEqual(len(page5["items"]), 5)
		self.assertFalse(page5["has_next"])
		self.assertFalse(
			{row["item_code"] for row in page0["items"]} & {row["item_code"] for row in page5["items"]}
		)

	def test_search_does_not_hide_stock_after_500_unavailable_candidates(self):
		def candidate_page(*, start, **kwargs):
			rows = []
			for index in range(start, min(start + 100, 502)):
				rows.append(
					{
						"item_code": f"ZZ92-MOCK-{index}",
						"item_name": "Search candidate",
						"stock_uom": "Viên",
						"available_qty": 5 if index >= 500 else 0,
					}
				)
			return {"items": rows, "has_next": start + 100 < 502}

		with patch("pharma_supply_chain.api.portal.list_items", side_effect=candidate_page) as listing:
			first = search_invoice_items(limit=1)
			self.assertEqual(first["items"][0]["item_code"], "ZZ92-MOCK-500")
			self.assertTrue(first["has_next"])
			last = search_invoice_items(limit=1, start=1)
			self.assertEqual(last["items"][0]["item_code"], "ZZ92-MOCK-501")
			self.assertFalse(last["has_next"])
			self.assertTrue(all(call.kwargs["active_only"] == 1 for call in listing.call_args_list))

	def test_disabled_item_with_stock_is_excluded_from_search(self):
		_ensure_item_forced("ZZ92-DISABLED", item_name="ZZ92 Disabled Drug", ingredient="zz92-disabled")
		frappe.db.set_value("Item", "ZZ92-DISABLED", "disabled", 1, update_modified=False)
		now = str(now_datetime())
		frappe.db.sql(
			"INSERT INTO `tabBin` (name, creation, modified, modified_by, owner, docstatus,"
			" idx, item_code, warehouse, actual_qty, reserved_qty, projected_qty, valuation_rate)"
			" VALUES (%s,%s,%s,%s,%s,0,0,%s,%s,9,0,9,1000)",
			("ZZ92-DISABLED-BIN", now, now, "Administrator", "Administrator", "ZZ92-DISABLED", S_WH),
		)
		result = search_invoice_items(search="ZZ92 Disabled", limit=5)
		self.assertNotIn("ZZ92-DISABLED", [row["item_code"] for row in result["items"]])

	def test_available_qty_note_fields_do_not_affect_invoice_total(self):
		payload = self._payload(
			items=[
				{
					"item_code": AVAIL_ITEM,
					"qty": 2,
					"uom": "Viên",
					"rate": 2000,
					"available_qty": 999,
					"sales_qty": 999,
				}
			]
		)
		result = create_sales_invoice(payload)
		self.assertEqual(flt(result["grand_total"]), 4000.0)
		inv = frappe.get_doc("Sales Invoice", result["name"])
		self.assertEqual(len(inv.items), 1)

	def test_create_invoice_rechecks_stock_at_submit(self):
		payload = self._payload(items=[{"item_code": AVAIL_ITEM, "qty": 60, "uom": "Viên", "rate": 2000}])
		with self.assertRaises(frappe.ValidationError):
			create_sales_invoice(payload)

	def test_summarize_availability_classifications(self):
		# #104: in-stock / insufficient / out-of-stock / blocked snapshots.
		from pharma_supply_chain.inventory_availability import summarize_availability

		in_stock = summarize_availability(AVAIL_ITEM, S_WH, 10)
		self.assertEqual(in_stock["stock_status"], "In Stock")
		self.assertTrue(in_stock["sellable"])
		self.assertGreaterEqual(in_stock["available_qty"], 10)

		insufficient = summarize_availability(AVAIL_ITEM, S_WH, 99999)
		self.assertEqual(insufficient["stock_status"], "Insufficient Qty")
		self.assertEqual(insufficient["shortage_qty"], 99999 - insufficient["available_qty"])

		out = summarize_availability("ZZ92-NOSTOCK", S_WH, 5)
		self.assertEqual(out["stock_status"], "Out of Stock")
		self.assertFalse(out["sellable"])

		hold = summarize_availability("ZZ92-HOLD", S_WH, 5)
		self.assertEqual(hold["stock_status"], "Blocked")
		self.assertFalse(hold["sellable"])

		expired = summarize_availability("ZZ92-EXPIRED", S_WH, 5)
		self.assertEqual(expired["stock_status"], "Blocked")

		restricted = summarize_availability("ZZ92-QONLY", Q_WH, 5)
		self.assertEqual(restricted["stock_status"], "Blocked")

		serial = summarize_availability(SERIAL_ITEM, S_WH, 99999)
		self.assertEqual(serial["stock_status"], "Insufficient Qty")
		self.assertGreater(serial["shortage_qty"], 0)

	def test_rag_suggestions_only_add_sellable_items(self):
		# #113/#104: RAG-only additions must be currently sellable; catalog
		# candidates stay visible carrying their stock status.
		# #136c4a4: unindexed, out-of-stock Items no longer get a Knowledge
		# Document at all, so their sync returns None and there is nothing to
		# embed or approve — the RAG-hit filtering below therefore uses a
		# stand-in document name (the mocked _search bypasses retrieval).
		from unittest.mock import patch

		from pharma_supply_chain.knowledge_base import (
			process_document,
			review_document,
			sync_item_document,
		)
		from pharma_supply_chain.prescription_rag import get_drug_suggestions

		def _approved_site_doc(code):
			docname = sync_item_document(code)
			if not docname:
				return None
			process_document(docname)
			if frappe.db.get_value("Pharma Knowledge Document", docname, "status") != "Approved":
				review_document(docname, "Approved", "ZZ92 availability fixture.")
			return docname

		avail_doc = _approved_site_doc(AVAIL_ITEM)
		nostock_doc = _approved_site_doc("ZZ92-NOSTOCK")
		self.assertIsNone(nostock_doc, "Out-of-stock items must not be indexed into the Knowledge Base")
		hits = [
			{
				"item_code": AVAIL_ITEM,
				"document": avail_doc,
				"score": 0.9,
				"snippet": "ZZ92 avail snapshot",
				"citation": {"document": avail_doc, "chunk": "c1"},
			},
			{
				"item_code": "ZZ92-NOSTOCK",
				"document": nostock_doc,
				"score": 0.95,
				"snippet": "ZZ92 nostock snapshot",
				"citation": {"document": nostock_doc, "chunk": "c2"},
			},
		]
		with patch("pharma_supply_chain.prescription_rag._search", return_value=hits):
			rag_only = get_drug_suggestions("ZZ92", [], limit=5, warehouse=S_WH, required_qty=1)
			self.assertEqual([row["item_code"] for row in rag_only], [AVAIL_ITEM])
			self.assertEqual(rag_only[0]["source"], "RAG")
			self.assertTrue(rag_only[0]["sellable"])

			catalog_candidate = {
				"item_code": "ZZ92-NOSTOCK",
				"item_name": "ZZ92 Nostock Drug 10mg",
				"score": 90,
			}
			merged = get_drug_suggestions(
				"ZZ92",
				[catalog_candidate],
				limit=5,
				warehouse=S_WH,
				required_qty=1,
			)
			by_code = {row["item_code"]: row for row in merged}
			self.assertEqual(by_code["ZZ92-NOSTOCK"]["stock_status"], "Out of Stock")
			self.assertIn(by_code["ZZ92-NOSTOCK"]["source"], ("AI", "AI+RAG"))
			self.assertEqual(by_code[AVAIL_ITEM]["stock_status"], "In Stock")

	def test_serial_item_search_and_invoice(self):
		result = search_invoice_items(search="ZZ92 Serial", limit=5)
		self.assertEqual(result["items"][0]["available_qty"], 3.0)
		payload = self._payload(
			items=[
				{
					"item_code": SERIAL_ITEM,
					"qty": 1,
					"uom": "Viên",
					"rate": 5000,
					"serial_no": "ZZ92-SN-01",
				}
			]
		)
		created = create_sales_invoice(payload)
		self.assertEqual(created["docstatus"], 1)
