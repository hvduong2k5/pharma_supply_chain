"""Regression tests for UOM, Item Group masters, and custom Storage Condition (Issue #90)."""

import frappe
from frappe.tests import IntegrationTestCase

from pharma_supply_chain.api.catalog_masters import (
	create_item_group,
	create_uom,
	delete_item_group,
	delete_uom,
	search_item_groups,
	search_uoms,
	update_item_group,
	update_uom,
)
from pharma_supply_chain.api.portal import get_portal_bootstrap, list_items, save_item
from pharma_supply_chain.setup import ensure_erpnext_prerequisites, install_custom_fields

CM_MANAGER = "cm90_manager@example.com"
CM_STOCK_USER = "cm90_stockuser@example.com"
CM_PHARMACIST = "cm90_pharmacist@example.com"


def _ensure_user(email, first_name, roles):
	if not frappe.db.exists("User", email):
		u = frappe.new_doc("User")
		u.email = email
		u.first_name = first_name
		u.user_type = "System User"
		u.send_welcome_email = 0
		u.insert(ignore_permissions=True)
	else:
		u = frappe.get_doc("User", email)
	u.set("roles", [{"role": r} for r in roles])
	u.save(ignore_permissions=True)


class TestCatalogMastersAndStorageCondition(IntegrationTestCase):
	"""Issue #90: UOM & Item Group RBAC/CRUD/safe-delete + custom Storage Condition."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		ensure_erpnext_prerequisites(country="Vietnam", currency="VND")

		_ensure_user(CM_MANAGER, "CM Manager", ["Stock Manager", "Item Manager", "Sales Manager"])
		_ensure_user(CM_STOCK_USER, "CM Stock User", ["Stock User", "Purchase User"])
		_ensure_user(CM_PHARMACIST, "CM Pharmacist", ["Pharma Pharmacist", "Sales User"])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_bootstrap_capabilities_for_uom_and_item_groups(self):
		frappe.set_user(CM_MANAGER)
		mgr_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(mgr_caps["can_manage_uoms"])
		self.assertTrue(mgr_caps["can_manage_item_groups"])

		frappe.set_user(CM_STOCK_USER)
		su_caps = get_portal_bootstrap()["capabilities"]
		self.assertTrue(su_caps["can_manage_uoms"])
		self.assertFalse(su_caps["can_manage_item_groups"])

		frappe.set_user(CM_PHARMACIST)
		ph_caps = get_portal_bootstrap()["capabilities"]
		self.assertFalse(ph_caps["can_manage_uoms"])
		self.assertFalse(ph_caps["can_manage_item_groups"])

	def test_uom_crud_rbac_and_reference_blocking(self):
		tag = frappe.generate_hash(length=5).upper()
		uom_a = f"Tuýp-{tag}"
		uom_b = f"Tuýp-Mới-{tag}"

		# Pharmacist cannot create UOM
		frappe.set_user(CM_PHARMACIST)
		with self.assertRaises(frappe.PermissionError):
			create_uom({"uom_name": uom_a})

		# Stock User can create, search, update/rename, and delete an unreferenced UOM
		frappe.set_user(CM_STOCK_USER)
		created = create_uom({"uom_name": uom_a, "must_be_whole_number": 1})
		self.assertEqual(created["name"], uom_a)
		self.assertEqual(created["must_be_whole_number"], 1)

		with self.assertRaises(frappe.ValidationError):
			create_uom({"uom_name": uom_a})

		found = search_uoms(query=tag)
		self.assertTrue(any(u["name"] == uom_a for u in found["items"]))

		updated = update_uom(uom_a, {"uom_name": uom_b, "must_be_whole_number": 0})
		self.assertEqual(updated["name"], uom_b)
		self.assertEqual(updated["must_be_whole_number"], 0)

		deleted = delete_uom(uom_b)
		self.assertEqual(deleted["deleted"], uom_b)
		self.assertFalse(frappe.db.exists("UOM", uom_b))

		# Referenced UOM cannot be deleted
		ref_uom = f"Lọ-Ref-{tag}"
		create_uom({"uom_name": ref_uom})
		frappe.set_user(CM_MANAGER)
		save_item(
			{
				"item_code": f"UOM-REF-ITEM-{tag}",
				"item_name": f"Thuốc Dùng {ref_uom}",
				"item_group": "Thuốc không kê đơn (OTC)",
				"stock_uom": ref_uom,
				"has_batch_no": 0,
				"has_expiry_date": 0,
			}
		)

		frappe.set_user(CM_STOCK_USER)
		with self.assertRaises(frappe.ValidationError):
			delete_uom(ref_uom)
		self.assertTrue(frappe.db.exists("UOM", ref_uom))

	def test_item_group_crud_manager_only_and_reference_blocking(self):
		tag = frappe.generate_hash(length=5).upper()
		grp_a = f"Nhóm Dược {tag}"
		grp_b = f"Nhóm Dược Mới {tag}"

		# Stock User CANNOT create/update/delete Item Group
		frappe.set_user(CM_STOCK_USER)
		with self.assertRaises(frappe.PermissionError):
			create_item_group({"item_group_name": grp_a})

		# Manager creates, searches, renames, and deletes unreferenced Item Group
		frappe.set_user(CM_MANAGER)
		created = create_item_group({"item_group_name": grp_a})
		self.assertEqual(created["name"], grp_a)
		self.assertEqual(created["is_group"], 0)

		with self.assertRaises(frappe.ValidationError):
			create_item_group({"item_group_name": grp_a})

		found = search_item_groups(query=tag)
		self.assertTrue(any(g["name"] == grp_a for g in found["items"]))

		# Stock User cannot update or delete Manager's Item Group
		frappe.set_user(CM_STOCK_USER)
		with self.assertRaises(frappe.PermissionError):
			update_item_group(grp_a, {"item_group_name": grp_b})
		with self.assertRaises(frappe.PermissionError):
			delete_item_group(grp_a)

		frappe.set_user(CM_MANAGER)
		updated = update_item_group(grp_a, {"item_group_name": grp_b})
		self.assertEqual(updated["name"], grp_b)

		deleted = delete_item_group(grp_b)
		self.assertEqual(deleted["deleted"], grp_b)
		self.assertFalse(frappe.db.exists("Item Group", grp_b))

		# Referenced Item Group cannot be deleted
		ref_grp = f"Nhóm Đang Dùng {tag}"
		create_item_group({"item_group_name": ref_grp})
		save_item(
			{
				"item_code": f"IG-REF-ITEM-{tag}",
				"item_name": f"Thuốc Thuộc {ref_grp}",
				"item_group": ref_grp,
				"stock_uom": "Viên",
				"has_batch_no": 0,
				"has_expiry_date": 0,
			}
		)

		with self.assertRaises(frappe.ValidationError):
			delete_item_group(ref_grp)
		self.assertTrue(frappe.db.exists("Item Group", ref_grp))

		# Root group node cannot be deleted
		if frappe.db.exists("Item Group", "All Item Groups"):
			with self.assertRaises(frappe.ValidationError):
				delete_item_group("All Item Groups")

	def test_custom_storage_condition_save_and_read_preserves_legacy_values(self):
		tag = frappe.generate_hash(length=5).upper()
		legacy_code = f"ST-LEG-{tag}"
		custom_code = f"ST-CUS-{tag}"
		custom_text = "Bảo quản dưới 30°C, tránh ẩm và ánh sáng trực tiếp"

		frappe.set_user(CM_MANAGER)
		save_item(
			{
				"item_code": legacy_code,
				"item_name": f"Thuốc Lạnh {tag}",
				"item_group": "Thuốc kê đơn (ETC)",
				"stock_uom": "Viên",
				"pharma_storage_condition": "Refrigerated (2-8 C)",
				"has_batch_no": 0,
				"has_expiry_date": 0,
			}
		)
		save_item(
			{
				"item_code": custom_code,
				"item_name": f"Thuốc Bảo Quản Đặc Biệt {tag}",
				"item_group": "Thuốc không kê đơn (OTC)",
				"stock_uom": "Viên",
				"pharma_storage_condition": f"  {custom_text}  ",
				"has_batch_no": 0,
				"has_expiry_date": 0,
			}
		)

		res = list_items(search=tag, limit=20, start=0)
		by_code = {r["item_code"]: r for r in res["items"]}
		self.assertEqual(by_code[legacy_code]["pharma_storage_condition"], "Refrigerated (2-8 C)")
		self.assertEqual(by_code[custom_code]["pharma_storage_condition"], custom_text)
