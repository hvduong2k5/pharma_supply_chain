"""Regression tests for ETC/OTC catalog filtering (#94) and PR item search picker (#99)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, today

from pharma_supply_chain.api.portal import create_purchase_receipt, list_items, save_item
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

I94_COMPANY = "Test Catalog PR Co"
I94_ABBR = "TCP"
I94_Q_WH = f"Quarantine - {I94_ABBR}"
I94_S_WH = f"Sales - {I94_ABBR}"
I94_R_WH = f"Return - {I94_ABBR}"
I94_SUPPLIER = "TCP Test Pharma Supplier"


def _make_item(
	item_code,
	item_name,
	item_group,
	*,
	is_rx=0,
	ingredient="",
	reg_no="",
	has_batch=1,
	shelf_life=365,
	disabled=0,
	buy_rate=0,
	box_cf=0,
):
	if frappe.db.exists("Item", item_code):
		return item_code
	uoms = [{"uom": "Viên", "conversion_factor": 1}]
	if box_cf:
		uoms.append({"uom": "Hộp", "conversion_factor": box_cf})
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_name,
			"item_group": item_group,
			"stock_uom": "Viên",
			"is_stock_item": 1,
			"has_batch_no": has_batch,
			"has_expiry_date": has_batch,
			"shelf_life_in_days": shelf_life if has_batch else 0,
			"disabled": disabled,
			"pharma_is_prescription_drug": is_rx,
			"pharma_active_ingredient": ingredient,
			"pharma_registration_number": reg_no,
			"uoms": uoms,
		}
	).insert(ignore_permissions=True)
	if buy_rate:
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": "Standard Buying",
				"price_list_rate": buy_rate,
				"currency": "VND",
			}
		).insert(ignore_permissions=True)
	return item_code


class TestItemsFilterAndPRItemPicker(IntegrationTestCase):
	"""Issues #94 & #99: ETC/OTC catalog filtering and searchable PR item picker."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		if not frappe.db.exists("Company", I94_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": I94_COMPANY,
					"abbr": I94_ABBR,
					"default_currency": "VND",
					"country": "Vietnam",
				}
			).insert(ignore_permissions=True)

		parent_wh = f"All Warehouses - {I94_ABBR}"
		for full_name, short_name, restricted in (
			(I94_Q_WH, "Quarantine", 1),
			(I94_S_WH, "Sales", 0),
			(I94_R_WH, "Return", 1),
		):
			if not frappe.db.exists("Warehouse", full_name):
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": short_name,
						"company": I94_COMPANY,
						"parent_warehouse": parent_wh if frappe.db.exists("Warehouse", parent_wh) else None,
						"pharma_is_restricted_for_sale": restricted,
					}
				).insert(ignore_permissions=True)

		if not frappe.db.exists("Supplier", I94_SUPPLIER):
			sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": I94_SUPPLIER,
					"supplier_group": sg,
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		settings = frappe.get_single("Pharmacy Settings")
		settings.quarantine_warehouse = I94_Q_WH
		settings.sales_warehouse = I94_S_WH
		settings.return_warehouse = I94_R_WH
		settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_etc_otc_filter_excludes_non_drug_devices_and_supplies(self):
		tag = frappe.generate_hash(length=5).upper()
		etc_codes = [
			_make_item(f"ETC-{tag}-{i}", f"Thuốc Kê Đơn {tag} {i}", "Thuốc kê đơn (ETC)", is_rx=1)
			for i in range(3)
		]
		otc_codes = [
			_make_item(f"OTC-{tag}-{i}", f"Thuốc Không Kê Đơn {tag} {i}", "Thuốc không kê đơn (OTC)", is_rx=0)
			for i in range(3)
		]
		dev_code = _make_item(f"DEV-{tag}", f"Máy Đo Huyết Áp {tag}", "Thiết bị y tế", is_rx=0, has_batch=0)
		sup_code = _make_item(f"SUP-{tag}", f"Bông Y Tế {tag}", "Vật tư y tế", is_rx=0, has_batch=0)

		res_all = list_items(search=tag, prescription_filter="", limit=20, start=0)
		self.assertEqual(res_all["total"], 8)
		self.assertEqual(len(res_all["items"]), 8)

		res_etc = list_items(search=tag, prescription_filter="etc", limit=20, start=0)
		self.assertEqual(res_etc["total"], 3)
		self.assertEqual({r["item_code"] for r in res_etc["items"]}, set(etc_codes))

		res_otc = list_items(search=tag, prescription_filter="otc", limit=20, start=0)
		self.assertEqual(res_otc["total"], 3)
		otc_returned = {r["item_code"] for r in res_otc["items"]}
		self.assertEqual(otc_returned, set(otc_codes))
		self.assertNotIn(dev_code, otc_returned)
		self.assertNotIn(sup_code, otc_returned)
		materials = list_items(search=tag, materials_only=1, limit=1)
		self.assertEqual(materials["total"], 2)
		self.assertTrue(materials["has_next"])
		second = list_items(search=tag, materials_only=1, limit=1, start=1)
		self.assertEqual(
			{materials["items"][0].item_code, second["items"][0].item_code}, {dev_code, sup_code}
		)

	def test_save_requires_one_tracking_mode_and_preserves_legacy_dual_tracking(self):
		tag = frappe.generate_hash(length=5).upper()
		base = {
			"item_code": f"TRACK-{tag}",
			"item_name": f"Tracking {tag}",
			"item_group": "Vật tư y tế",
			"stock_uom": "Viên",
		}
		# The portal form always sends tracking_mode; a blank/unknown choice is rejected.
		for mode in ("", "both", "legacy"):
			with self.assertRaisesRegex(frappe.ValidationError, "đúng một cách theo dõi"):
				save_item(
					{
						**base,
						"item_code": f"TRACK-{mode or 'empty'}-{tag}",
						"tracking_mode": mode,
					}
				)
		# Legacy/programmatic saves keep their ERPNext tracking flags untouched.
		untracked = f"TRACK-NONE-{tag}"
		save_item({**base, "item_code": untracked, "has_batch_no": 0, "has_expiry_date": 0})
		self.assertEqual(
			frappe.db.get_value("Item", untracked, ["has_batch_no", "has_serial_no"]),
			(0, 0),
		)
		# Dual tracking may only be kept for legacy records, never created from a payload.
		with self.assertRaisesRegex(frappe.ValidationError, "đúng một cách theo dõi"):
			save_item(
				{
					**base,
					"item_code": f"TRACK-BOTH-{tag}",
					"has_batch_no": 1,
					"has_serial_no": 1,
				}
			)
		for mode, batch, serial in (("batch", 1, 0), ("serial", 0, 1)):
			result = save_item(
				{
					**base,
					"item_code": f"TRACK-{mode.upper()}-{tag}",
					"tracking_mode": mode,
					"has_batch_no": batch,
					"has_serial_no": serial,
				}
			)
			self.assertEqual(
				frappe.db.get_value("Item", result["item_code"], ["has_batch_no", "has_serial_no"]),
				(batch, serial),
			)
		# The UI may still set tracking once on an item that has no stock history.
		save_item({**base, "item_code": f"TRACK-LATER-{tag}", "has_batch_no": 0, "has_serial_no": 0})
		save_item({"item_code": f"TRACK-LATER-{tag}", "tracking_mode": "batch"})
		self.assertEqual(
			frappe.db.get_value("Item", f"TRACK-LATER-{tag}", ["has_batch_no", "has_serial_no"]),
			(1, 0),
		)
		legacy = _make_item(f"LEGACY-{tag}", f"Legacy {tag}", "Thiết bị y tế")
		doc = frappe.get_doc("Item", legacy)
		doc.has_serial_no = 1
		doc.save()
		save_item({"item_code": legacy, "item_name": "Legacy retained"})
		self.assertEqual(frappe.db.get_value("Item", legacy, ["has_batch_no", "has_serial_no"]), (1, 1))
		save_item({"item_code": legacy, "item_name": "Legacy retained v2", "tracking_mode": "legacy"})
		self.assertEqual(frappe.db.get_value("Item", legacy, ["has_batch_no", "has_serial_no"]), (1, 1))
		with self.assertRaisesRegex(frappe.ValidationError, "Không đổi cách theo dõi"):
			save_item({"item_code": legacy, "has_batch_no": 0, "has_serial_no": 1})
		with self.assertRaisesRegex(frappe.ValidationError, "Không đổi cách theo dõi"):
			save_item({"item_code": legacy, "tracking_mode": "batch"})

	def test_etc_otc_filter_combines_with_item_group_search_and_pagination(self):
		tag = frappe.generate_hash(length=5).upper()
		for i in range(3):
			_make_item(f"PG-ETC-{tag}-{i}", f"Kháng Sinh {tag} {i}", "Thuốc kê đơn (ETC)", is_rx=1)
		_make_item(f"PG-OTC-{tag}", f"Vitamin {tag}", "Thuốc không kê đơn (OTC)", is_rx=0)
		_make_item(f"PG-DEV-{tag}", f"Nhiệt Kế {tag}", "Thiết bị y tế", is_rx=0, has_batch=0)

		page1 = list_items(
			search=tag,
			item_group="Thuốc kê đơn (ETC)",
			prescription_filter="etc",
			limit=2,
			start=0,
		)
		self.assertEqual(page1["total"], 3)
		self.assertEqual(len(page1["items"]), 2)
		self.assertTrue(page1["has_next"])

		page2 = list_items(
			search=tag,
			item_group="Thuốc kê đơn (ETC)",
			prescription_filter="etc",
			limit=2,
			start=2,
		)
		self.assertEqual(page2["total"], 3)
		self.assertEqual(len(page2["items"]), 1)
		self.assertFalse(page2["has_next"])

		# Non-drug group + OTC filter must return 0 items (never misclassify devices as OTC)
		empty_res = list_items(
			search=tag,
			item_group="Thiết bị y tế",
			prescription_filter="otc",
			limit=20,
			start=0,
		)
		self.assertEqual(empty_res["total"], 0)
		self.assertEqual(empty_res["items"], [])

	def test_pr_item_search_by_code_name_ingredient_reg_and_beyond_100(self):
		tag = frappe.generate_hash(length=5).upper()
		target_code = f"TARGET-{tag}"
		target_ingredient = f"Azithromycin-{tag}"
		target_reg = f"VD-{tag}-99"

		_make_item(
			target_code,
			f"Thuốc Đích Nhập Kho {tag}",
			"Thuốc kê đơn (ETC)",
			is_rx=1,
			ingredient=target_ingredient,
			reg_no=target_reg,
			has_batch=1,
			shelf_life=540,
			buy_rate=1250,
			box_cf=10,
		)
		disabled_code = _make_item(
			f"DIS-{tag}",
			f"Thuốc Đã Khóa {tag}",
			"Thuốc không kê đơn (OTC)",
			disabled=1,
		)

		# Seed 102 more items so total catalog exceeds 100 items and pushes target beyond page 1
		for idx in range(102):
			_make_item(
				f"BULK-{tag}-{idx:03d}",
				f"Thuốc Đại Trà {tag} {idx:03d}",
				"Thuốc không kê đơn (OTC)",
				has_batch=0,
			)

		first_page = list_items(search=tag, active_only=1, limit=20, start=0)
		self.assertEqual(first_page["total"], 103)
		self.assertEqual(len(first_page["items"]), 20)
		self.assertTrue(first_page["has_next"])

		# Disabled item is excluded when active_only=1
		dis_res = list_items(search=disabled_code, active_only=1, limit=20, start=0)
		self.assertEqual(dis_res["total"], 0)

		# Search by item_code, item_name, active_ingredient, registration_number all find target
		for kw in (target_code, f"Đích Nhập Kho {tag}", target_ingredient, target_reg):
			found = list_items(search=kw, active_only=1, limit=20, start=0)
			self.assertEqual(found["total"], 1, f"Expected 1 match for keyword={kw}")
			it = found["items"][0]
			self.assertEqual(it["item_code"], target_code)
			self.assertEqual(flt(it["buy_rate"]), 1250.0)
			self.assertEqual(it["stock_uom"], "Viên")
			self.assertEqual(it["has_batch_no"], 1)
			self.assertEqual(it["shelf_life_in_days"], 540)
			uom_map = {u["uom"]: flt(u["conversion_factor"]) for u in it["uoms"]}
			self.assertEqual(uom_map.get("Hộp"), 10.0)

	def test_purchase_receipt_with_searched_item_and_uom_conversion(self):
		tag = frappe.generate_hash(length=5).upper()
		item_a = _make_item(
			f"PR-A-{tag}",
			f"Paracetamol Hộp {tag}",
			"Thuốc không kê đơn (OTC)",
			has_batch=1,
			shelf_life=365,
			buy_rate=500,
			box_cf=10,
		)
		item_b = _make_item(
			f"PR-B-{tag}",
			f"Bông Băng {tag}",
			"Vật tư y tế",
			has_batch=0,
			buy_rate=2000,
		)

		res = create_purchase_receipt(
			{
				"supplier": I94_SUPPLIER,
				"warehouse": I94_Q_WH,
				"posting_date": today(),
				"items": [
					{
						"item_code": item_a,
						"qty": 2,
						"uom": "Hộp",
						"rate": 5000,
						"batch_no": "",
						"expiry_date": add_days(today(), 365),
					},
					{
						"item_code": item_b,
						"qty": 5,
						"uom": "Viên",
						"rate": 2000,
						"batch_no": "",
						"expiry_date": "",
					},
				],
				"submit": 1,
			}
		)
		pr_doc = frappe.get_doc("Purchase Receipt", res["name"])
		self.assertEqual(pr_doc.docstatus, 1)
		self.assertEqual(len(pr_doc.items), 2)
		self.assertEqual(pr_doc.items[0].item_code, item_a)
		self.assertEqual(pr_doc.items[0].uom, "Hộp")
		self.assertEqual(flt(pr_doc.items[0].stock_qty), 20.0)
		self.assertEqual(pr_doc.items[1].item_code, item_b)
		self.assertEqual(flt(pr_doc.items[1].stock_qty), 5.0)
