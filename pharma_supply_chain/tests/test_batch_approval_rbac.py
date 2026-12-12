from types import SimpleNamespace
from unittest.mock import patch

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pharma_supply_chain.alerts import run_expiry_alert_now
from pharma_supply_chain.api.prescription_ai import (
	_legacy_scan_prescription as scan_prescription,
)
from pharma_supply_chain.api.prescription_ai import (
	create_sales_invoice_from_scan,
)
from pharma_supply_chain.batch_actions import (
	dispose_restricted_stock,
	hold_batch,
	list_disposal_entries,
	release_batch_from_form,
)
from pharma_supply_chain.pharma_supply_chain.report.pharma_batch_balance.pharma_batch_balance import (
	execute as run_balance_report,
)
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file

COMPANY = "Test Pharma RBAC Co"
ABBR = "TPR"
Q_WH = f"Quarantine - {ABBR}"
S_WH = f"Sales - {ABBR}"
R_WH = f"Return - {ABBR}"
ITEM = "TPR-AMOX-500"
SUPPLIER = "TPR Pharma Supplier"
CUSTOMER = "TPR Walk-in Customer"
STOCK_USER = "tpr_stock_user@example.com"
STOCK_MGR = "tpr_stock_mgr@example.com"


class TestBatchApprovalRBAC(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": COMPANY,
					"abbr": ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		parent_wh = f"All Warehouses - {ABBR}"
		for full_name, wh_name, restricted in (
			(Q_WH, "Quarantine", 1),
			(S_WH, "Sales", 0),
			(R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": wh_name,
						"company": COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Supplier", SUPPLIER):
			sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": SUPPLIER,
					"supplier_group": sg,
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)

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

		if not frappe.db.exists("Item", ITEM):
			ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": "TPR Amoxicillin 500mg",
					"item_group": ig,
					"stock_uom": "Viên",
					"is_stock_item": 1,
					"has_batch_no": 1,
					"has_expiry_date": 1,
					"pharma_active_ingredient": "Amoxicillin",
					"pharma_is_prescription_drug": 1,
				}
			).insert(ignore_permissions=True)

		# AI-01: the mock scan returns Paracetamol and Ibuprofen rows too.
		# They must match catalog items, otherwise the fail-closed invoice
		# check in create_sales_invoice_from_scan blocks the invoice below.
		for code, name, ingredient in (
			("PARA-500", "Paracetamol 500mg", "paracetamol"),
			("IBU-400", "Ibuprofen 400mg", "ibuprofen"),
		):
			if not frappe.db.exists("Item", code):
				ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": name,
						"item_group": ig,
						"stock_uom": "Viên",
						"is_stock_item": 1,
						"has_batch_no": 1,
						"create_new_batch": 1,
						"has_expiry_date": 1,
						"shelf_life_in_days": 730,
						"pharma_active_ingredient": ingredient,
						"pharma_is_prescription_drug": 0,
					}
				).insert(ignore_permissions=True)

		for email, roles in (
			(STOCK_USER, ["Stock User"]),
			(STOCK_MGR, ["Stock Manager", "Stock User"]),
		):
			if not frappe.db.exists("User", email):
				frappe.get_doc(
					{
						"doctype": "User",
						"email": email,
						"first_name": email.split("@")[0],
						"user_type": "System User",
						"send_welcome_email": 0,
						"roles": [{"role": r} for r in roles],
					}
				).insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = Q_WH
		settings.sales_warehouse = S_WH
		settings.return_warehouse = R_WH
		settings.expiry_alert_days = 90
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _seed_quarantine_batch(self, batch_id, offset_days=25, qty=10):
		if not frappe.db.exists("Batch", batch_id):
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": batch_id,
					"item": ITEM,
					"expiry_date": add_days(today(), offset_days),
					"pharma_quality_status": "Quarantine",
				}
			).insert(ignore_permissions=True)
		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"currency": "VND",
				"posting_date": today(),
				"items": [
					{
						"item_code": ITEM,
						"qty": qty,
						"rate": 1800,
						"warehouse": Q_WH,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		pr.insert(ignore_permissions=True)
		pr.submit()
		return batch_id

	def test_stock_user_cannot_release_but_can_hold_batch(self):
		# INV-07: stock keeper may hold (reason mandatory); release stays manager-only.
		batch_id = self._seed_quarantine_batch("TPR-LOT-USER", 60, 10)
		frappe.set_user(STOCK_USER)
		self.assertRaises(frappe.PermissionError, release_batch_from_form, batch_id, 5, "Attempt")
		self.assertRaises(frappe.ValidationError, hold_batch, batch_id, "   ")
		hold_res = hold_batch(batch_id, "Nghi ngờ cảm quan")
		self.assertEqual(hold_res["status"], "Hold")
		batch_doc = frappe.get_doc("Batch", batch_id)
		self.assertEqual(batch_doc.pharma_quality_status, "Hold")
		self.assertEqual(batch_doc.pharma_hold_reason, "Nghi ngờ cảm quan")
		self.assertEqual(batch_doc.pharma_approved_by, STOCK_USER)
		self.assertIsNotNone(batch_doc.pharma_approved_on)

	def test_stock_user_hold_transfers_sales_stock_to_quarantine(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-USER2", 60, 10)
		frappe.set_user(STOCK_MGR)
		release_batch_from_form(batch_id, 10, "Released for hold transfer")
		frappe.set_user(STOCK_USER)
		hold_res = hold_batch(batch_id, "Kiểm tra lại cảm quan")
		self.assertEqual(hold_res["status"], "Hold")
		self.assertTrue(hold_res["transfer"])
		self.assertEqual(hold_res["transferred_qty"], 10)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=S_WH), 0)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=Q_WH), 10)

	def test_stock_user_cannot_hold_recalled_batch(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-USER-REC", 60, 10)
		frappe.set_user(STOCK_MGR)
		recall = frappe.get_doc(
			{
				"doctype": "Drug Recall",
				"reason": "Supplier recall notice",
				"batches": [{"item_code": ITEM, "batch_no": batch_id}],
			}
		)
		recall.insert()
		recall.submit()
		frappe.set_user(STOCK_USER)
		self.assertRaises(frappe.ValidationError, hold_batch, batch_id, "Attempt hold recalled")

	def test_stock_manager_release_and_hold_audit_trail(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-MGR", 60, 10)
		frappe.set_user(STOCK_MGR)

		res = release_batch_from_form(batch_id, 5, "Passed lab QC")
		self.assertEqual(res["status"], "Released")

		batch_doc = frappe.get_doc("Batch", batch_id)
		self.assertEqual(batch_doc.pharma_quality_status, "Released")
		self.assertEqual(batch_doc.pharma_approved_by, STOCK_MGR)
		self.assertIsNotNone(batch_doc.pharma_approved_on)

		hold_res = hold_batch(batch_id, "Moisture check")
		self.assertEqual(hold_res["status"], "Hold")
		self.assertTrue(hold_res["transfer"])
		self.assertEqual(hold_res["transferred_qty"], 5)
		batch_doc.reload()
		self.assertEqual(batch_doc.pharma_quality_status, "Hold")
		self.assertEqual(batch_doc.pharma_hold_reason, "Moisture check")
		self.assertEqual(batch_doc.pharma_approved_by, STOCK_MGR)

		# Stock moved physically from Sales back to Quarantine (GSP)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=S_WH), 0)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=Q_WH), 10)

		# Re-releasing the Held batch via Pharma Batch Release now succeeds cleanly
		rerelease_res = release_batch_from_form(batch_id, 10, "Re-verified QC passed")
		self.assertEqual(rerelease_res["status"], "Released")
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=S_WH), 10)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=Q_WH), 0)

	def test_hold_quarantine_batch_with_zero_sales_stock_creates_no_transfer(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-HOLD-Q", 60, 8)
		frappe.set_user(STOCK_MGR)

		hold_res = hold_batch(batch_id, "Quarantine inspection hold")
		self.assertEqual(hold_res["status"], "Hold")
		self.assertIsNone(hold_res["transfer"])
		self.assertEqual(hold_res["transferred_qty"], 0)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=Q_WH), 8)

	def test_drug_recall_sets_approved_by_and_blocks_sale(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-REC", 90, 10)
		frappe.set_user(STOCK_MGR)
		release_batch_from_form(batch_id, 10, "Released before recall")

		recall = frappe.get_doc(
			{
				"doctype": "Drug Recall",
				"reason": "Supplier recall notice",
				"batches": [{"item_code": ITEM, "batch_no": batch_id}],
			}
		)
		recall.insert()
		recall.submit()

		self.assertEqual(recall.approved_by, STOCK_MGR)
		self.assertEqual(frappe.db.get_value("Batch", batch_id, "pharma_quality_status"), "Recalled")
		# Recall automatically transfers recalled stock from Sales WH to Recall / Disposal WH
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=S_WH), 0)
		self.assertEqual(get_batch_qty(batch_no=batch_id, item_code=ITEM, warehouse=R_WH), 10)

		frappe.set_user("Administrator")
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"currency": "VND",
				"conversion_rate": 1,
				"selling_price_list": "Standard Selling",
				"price_list_currency": "VND",
				"plc_conversion_rate": 1,
				"posting_date": today(),
				"due_date": today(),
				"update_stock": 1,
				"items": [
					{
						"item_code": ITEM,
						"qty": 1,
						"rate": 3200,
						"warehouse": S_WH,
						"batch_no": batch_id,
						"use_serial_batch_fields": 1,
					}
				],
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, r"(?i)not released for sale", si.insert)

	def test_dispose_restricted_stock_rbac_and_guards(self):
		recalled_batch = self._seed_quarantine_batch("TPR-LOT-DISP-R", 90, 10)
		quarantine_batch = self._seed_quarantine_batch("TPR-LOT-DISP-Q", 30, 5)

		frappe.set_user(STOCK_MGR)
		release_batch_from_form(recalled_batch, 10, "Release before recall & disposal")
		recall = frappe.get_doc(
			{
				"doctype": "Drug Recall",
				"reason": "Recall for disposal test",
				"batches": [{"item_code": ITEM, "batch_no": recalled_batch}],
			}
		)
		recall.insert()
		recall.submit()
		self.assertEqual(get_batch_qty(batch_no=recalled_batch, item_code=ITEM, warehouse=S_WH), 0)
		self.assertEqual(get_batch_qty(batch_no=recalled_batch, item_code=ITEM, warehouse=R_WH), 10)

		# Stock User cannot dispose restricted stock
		frappe.set_user(STOCK_USER)
		with self.assertRaises(frappe.PermissionError):
			dispose_restricted_stock(R_WH, ITEM, 5, "Unauthorized attempt", batch_no=recalled_batch)

		frappe.set_user(STOCK_MGR)
		# Disposal from Sales WH is blocked
		with self.assertRaises(frappe.ValidationError):
			dispose_restricted_stock(S_WH, ITEM, 1, "Invalid WH", batch_no=recalled_batch)

		# Blank reason is blocked
		with self.assertRaises(frappe.ValidationError):
			dispose_restricted_stock(R_WH, ITEM, 1, "   ", batch_no=recalled_batch)

		# Direct Material Transfer out of Return WH to Sales WH remains blocked even with pharma_disposal flag
		sneaky_se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Transfer",
				"company": COMPANY,
				"items": [
					{
						"item_code": ITEM,
						"qty": 2,
						"batch_no": recalled_batch,
						"use_serial_batch_fields": 1,
						"s_warehouse": R_WH,
						"t_warehouse": S_WH,
					}
				],
			}
		)
		sneaky_se.flags.pharma_disposal = True
		sneaky_se.insert()
		with self.assertRaises(frappe.ValidationError):
			sneaky_se.submit()

		# Valid Material Issue disposals from Return WH and Quarantine WH succeed
		disp_r = dispose_restricted_stock(
			R_WH, ITEM, 10, "BBH-2026-01: Tiêu hủy lô thu hồi", batch_no=recalled_batch
		)
		self.assertTrue(disp_r["stock_entry"])
		self.assertEqual(get_batch_qty(batch_no=recalled_batch, item_code=ITEM, warehouse=R_WH), 0)

		disp_q = dispose_restricted_stock(
			Q_WH, ITEM, 5, "BBH-2026-02: Tiêu hủy hàng hư hỏng cách ly", batch_no=quarantine_batch
		)
		self.assertTrue(disp_q["stock_entry"])
		self.assertEqual(get_batch_qty(batch_no=quarantine_batch, item_code=ITEM, warehouse=Q_WH), 0)

		entries = list_disposal_entries()
		entry_names = {e["name"] for e in entries}
		self.assertIn(disp_r["stock_entry"], entry_names)
		self.assertIn(disp_q["stock_entry"], entry_names)

	def test_prescription_scan_mock_mode_and_verify_gate(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-AI", 25, 30)
		frappe.set_user(STOCK_MGR)
		release_batch_from_form(batch_id, 30, "Released for AI FEFO test")

		frappe.set_user("Administrator")
		fdoc = create_test_file()
		scan = frappe.get_doc(
			{
				"doctype": "Prescription Scan",
				"patient_name": "Nguyen Van AI",
				"customer": CUSTOMER,
				"prescription_image": fdoc.file_url,
				"consent_given": 1,
			}
		).insert()

		# Isolation (#52): the imported 54k catalog has many items with the
		# same generic names the mock scan returns (e.g. dozens of
		# "Paracetamol 500mg"), so real name matching is ambiguous and
		# matches nothing on a fresh site. Patch the matcher to the fixture
		# items, like the sibling tests in test_prescription_ai.
		def fake_match(term):
			if "Ibuprofen" in term:
				code, name, ingredient, is_etc = "IBU-400", "Ibuprofen 400mg", "ibuprofen", 0
			elif "Amoxicillin" in term:
				code, name, ingredient, is_etc = ITEM, "TPR Amoxicillin 500mg", "Amoxicillin", 1
			elif "Paracetamol" in term:
				code, name, ingredient, is_etc = "PARA-500", "Paracetamol 500mg", "paracetamol", 0
			else:
				return None
			return SimpleNamespace(
				item_code=code,
				item_name=name,
				pharma_active_ingredient=ingredient,
				stock_uom="Viên",
				pharma_is_prescription_drug=is_etc,
				pharma_strength="",
				disabled=0,
				is_stock_item=1,
			)

		with patch("pharma_supply_chain.api.prescription_ai._match_unique", side_effect=fake_match):
			res = scan_prescription(scan.name)
		self.assertEqual(res["scan_status"], "Scanned")
		self.assertEqual(res["ai_mode"], "Mock Fallback")

		scan.reload()
		self.assertTrue(len(scan.items) >= 1)
		self.assertIn("Cảnh báo", scan.ai_interaction_warning)

		# Must block Sales Invoice creation before pharmacist verification
		self.assertRaises(frappe.ValidationError, create_sales_invoice_from_scan, scan.name)

		scan.verified_by_pharmacist = 1
		scan.save()
		self.assertEqual(scan.verified_by, "Administrator")

		# R8 (#109): OCR patient name must be pharmacist-confirmed first.
		from pharma_supply_chain.scan_review import update_patient_name

		scan.reload()
		update_patient_name(
			scan.name,
			str(scan.modified),
			scan.patient_name or "Bệnh nhân TPR",
			"Xác nhận tên bệnh nhân từ đơn gốc",
		)

		inv_res = create_sales_invoice_from_scan(scan.name)
		self.assertTrue(inv_res.get("sales_invoice"))
		scan.reload()
		self.assertEqual(scan.scan_status, "Invoice Draft")
		self.assertEqual(frappe.db.get_value("Sales Invoice", inv_res["sales_invoice"], "docstatus"), 0)

	def test_near_expiry_report_and_alerts(self):
		batch_id = self._seed_quarantine_batch("TPR-LOT-ALRT", 20, 10)
		frappe.set_user(STOCK_MGR)
		release_batch_from_form(batch_id, 10, "Released for alert test")

		_, rows = run_balance_report({"warehouse": S_WH, "days_threshold": "30", "include_expired": 1})
		batches_found = [r["batch"] for r in rows]
		self.assertIn(batch_id, batches_found)

		summary = run_expiry_alert_now()
		self.assertGreaterEqual(summary["batches_alerted"], 1)
		self.assertGreaterEqual(summary["notifications_created"], 1)
