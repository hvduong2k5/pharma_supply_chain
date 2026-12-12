"""Catalog master data APIs for UOM and Item Group management (Issue #90).

Permission matrix (server-authoritative):
- UOM management (create / update / delete): Stock User + Managers (Stock Manager, Item Manager, System Manager)
- Item Group management (create / update / delete): Managers only (Stock Manager, Item Manager, System Manager)
- Deletion is blocked whenever the UOM or Item Group is referenced by any Item or transaction.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint

UOM_MANAGE_ROLES = (
	"Stock User",
	"Stock Manager",
	"Item Manager",
	"System Manager",
)

ITEM_GROUP_MANAGE_ROLES = (
	"Stock Manager",
	"Item Manager",
	"System Manager",
)


def _require_authenticated():
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Vui lòng đăng nhập để sử dụng hệ thống."), frappe.AuthenticationError)


def _parse_json(value, default=None):
	if value is None or value == "":
		return default
	if isinstance(value, (dict, list)):
		return value
	if isinstance(value, str):
		return json.loads(value)
	return value


def _serialize_uom(row):
	return {
		"name": row.name,
		"uom_name": row.uom_name or row.name,
		"enabled": cint(row.enabled),
		"must_be_whole_number": cint(row.must_be_whole_number),
	}


def _serialize_item_group(row):
	return {
		"name": row.name,
		"item_group_name": row.item_group_name or row.name,
		"parent_item_group": row.parent_item_group or "",
		"is_group": cint(row.is_group),
	}


def _get_uom_references(uom_name: str) -> list[str]:
	refs = []
	item_count = frappe.db.sql(
		"""select count(*) from `tabItem`
		   where stock_uom = %(u)s or purchase_uom = %(u)s or sales_uom = %(u)s""",
		{"u": uom_name},
	)[0][0]
	if item_count:
		refs.append(_("{0} mặt hàng (Item)").format(item_count))

	conv_count = frappe.db.count("UOM Conversion Detail", {"uom": uom_name})
	if conv_count:
		refs.append(_("{0} bảng quy đổi ĐVT").format(conv_count))

	if frappe.db.exists("DocType", "Purchase Receipt Item"):
		pr_cnt = frappe.db.sql(
			"select count(*) from `tabPurchase Receipt Item` where uom = %(u)s or stock_uom = %(u)s",
			{"u": uom_name},
		)[0][0]
		if pr_cnt:
			refs.append(_("{0} dòng phiếu nhập kho").format(pr_cnt))

	if frappe.db.exists("DocType", "Sales Invoice Item"):
		si_cnt = frappe.db.sql(
			"select count(*) from `tabSales Invoice Item` where uom = %(u)s or stock_uom = %(u)s",
			{"u": uom_name},
		)[0][0]
		if si_cnt:
			refs.append(_("{0} dòng hóa đơn bán hàng").format(si_cnt))

	if frappe.db.exists("DocType", "Stock Entry Detail"):
		se_cnt = frappe.db.sql(
			"select count(*) from `tabStock Entry Detail` where uom = %(u)s or stock_uom = %(u)s",
			{"u": uom_name},
		)[0][0]
		if se_cnt:
			refs.append(_("{0} dòng phiếu điều chuyển kho").format(se_cnt))

	return refs


def _get_item_group_references(group_name: str) -> list[str]:
	refs = []
	child_count = frappe.db.count("Item Group", {"parent_item_group": group_name})
	if child_count:
		refs.append(_("{0} nhóm hàng con").format(child_count))

	item_count = frappe.db.count("Item", {"item_group": group_name})
	if item_count:
		refs.append(_("{0} mặt hàng (Item)").format(item_count))

	for dt, label in (
		("Purchase Receipt Item", "phiếu nhập kho"),
		("Sales Invoice Item", "hóa đơn bán hàng"),
	):
		if not frappe.db.exists("DocType", dt):
			continue
		cnt = frappe.db.count(dt, {"item_group": group_name})
		if cnt:
			refs.append(_("{0} dòng {1}").format(cnt, label))

	return refs


def _get_default_parent_item_group() -> str:
	if frappe.db.exists("Item Group", "All Item Groups"):
		return "All Item Groups"
	return frappe.db.get_value("Item Group", {"is_group": 1}, "name") or ""


@frappe.whitelist()
def search_uoms(query: str = "", limit: int = 20, offset: int = 0, include_disabled: int = 0):
	"""Search and paginate UOM master records."""
	_require_authenticated()
	frappe.has_permission("UOM", "read", throw=True)

	limit_val = min(100, max(1, cint(limit) or 20))
	offset_val = max(0, cint(offset))

	filters = {}
	if not cint(include_disabled):
		filters["enabled"] = 1

	rows = frappe.get_all(
		"UOM",
		filters=filters,
		fields=["name", "uom_name", "enabled", "must_be_whole_number"],
		order_by="uom_name asc",
		limit=0,
	)

	kw = (query or "").strip().lower()
	if kw:
		rows = [r for r in rows if kw in (r.uom_name or r.name or "").lower()]

	total = len(rows)
	page = [_serialize_uom(r) for r in rows[offset_val : offset_val + limit_val]]
	return {
		"items": page,
		"total": total,
		"limit": limit_val,
		"offset": offset_val,
		"has_more": (offset_val + len(page)) < total,
	}


@frappe.whitelist()
def create_uom(payload: str | dict):
	"""Create a new UOM (Stock User + Managers)."""
	_require_authenticated()
	frappe.only_for(UOM_MANAGE_ROLES)
	frappe.has_permission("UOM", "create", throw=True)

	data = frappe._dict(_parse_json(payload, {}))
	uom_name = " ".join((data.get("uom_name") or "").strip().split())
	if not uom_name:
		frappe.throw(_("Tên đơn vị tính (UOM) là bắt buộc."))

	if frappe.db.exists("UOM", uom_name):
		frappe.throw(_("Đơn vị tính {0} đã tồn tại.").format(uom_name), frappe.ValidationError)

	existing_ci = frappe.db.sql(
		"select name from `tabUOM` where lower(uom_name) = lower(%s) limit 1",
		(uom_name,),
	)
	if existing_ci:
		frappe.throw(
			_("Đơn vị tính {0} đã tồn tại ({1}).").format(uom_name, existing_ci[0][0]),
			frappe.ValidationError,
		)

	doc = frappe.get_doc(
		{
			"doctype": "UOM",
			"uom_name": uom_name,
			"enabled": 1,
			"must_be_whole_number": 1 if cint(data.get("must_be_whole_number")) else 0,
		}
	)
	doc.insert()
	return _serialize_uom(doc)


@frappe.whitelist()
def update_uom(name: str, payload: str | dict):
	"""Update or rename an existing UOM (Stock User + Managers)."""
	_require_authenticated()
	frappe.only_for(UOM_MANAGE_ROLES)

	if not name or not frappe.db.exists("UOM", name):
		frappe.throw(_("Không tìm thấy đơn vị tính {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("UOM", name)
	doc.check_permission("write")
	data = frappe._dict(_parse_json(payload, {}))

	target_name = name
	if "uom_name" in data:
		new_name = " ".join((data.get("uom_name") or "").strip().split())
		if not new_name:
			frappe.throw(_("Tên đơn vị tính (UOM) không được để trống."))
		if new_name != name:
			if frappe.db.exists("UOM", new_name):
				frappe.throw(_("Đơn vị tính {0} đã tồn tại.").format(new_name), frappe.ValidationError)
			frappe.rename_doc("UOM", name, new_name, force=False)
			target_name = new_name
			doc = frappe.get_doc("UOM", target_name)

	if "must_be_whole_number" in data:
		doc.must_be_whole_number = 1 if cint(data.get("must_be_whole_number")) else 0
	if "enabled" in data:
		doc.enabled = 1 if cint(data.get("enabled")) else 0

	doc.save()
	doc.reload()
	return _serialize_uom(doc)


@frappe.whitelist()
def delete_uom(name: str):
	"""Safely delete an unreferenced UOM (Stock User + Managers)."""
	_require_authenticated()
	frappe.only_for(UOM_MANAGE_ROLES)

	if not name or not frappe.db.exists("UOM", name):
		frappe.throw(_("Không tìm thấy đơn vị tính {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("UOM", name)
	doc.check_permission("delete")

	refs = _get_uom_references(name)
	if refs:
		frappe.throw(
			_("Không thể xóa đơn vị tính {0} vì đang được sử dụng bởi: {1}.").format(name, ", ".join(refs)),
			frappe.ValidationError,
		)

	doc.delete()
	return {"deleted": name}


@frappe.whitelist()
def search_item_groups(query: str = "", limit: int = 20, offset: int = 0, leaf_only: int = 1):
	"""Search and paginate Item Group master records."""
	_require_authenticated()
	frappe.has_permission("Item Group", "read", throw=True)

	limit_val = min(100, max(1, cint(limit) or 20))
	offset_val = max(0, cint(offset))

	filters = {}
	if cint(leaf_only):
		filters["is_group"] = 0

	rows = frappe.get_all(
		"Item Group",
		filters=filters,
		fields=["name", "item_group_name", "parent_item_group", "is_group"],
		order_by="item_group_name asc",
		limit=0,
	)

	kw = (query or "").strip().lower()
	if kw:
		rows = [
			r
			for r in rows
			if kw in (r.item_group_name or r.name or "").lower() or kw in (r.parent_item_group or "").lower()
		]

	total = len(rows)
	page = [_serialize_item_group(r) for r in rows[offset_val : offset_val + limit_val]]
	parent_groups = frappe.get_all(
		"Item Group",
		filters={"is_group": 1},
		pluck="name",
		order_by="name asc",
		limit=50,
	)
	return {
		"items": page,
		"total": total,
		"limit": limit_val,
		"offset": offset_val,
		"has_more": (offset_val + len(page)) < total,
		"parent_groups": parent_groups,
	}


@frappe.whitelist()
def create_item_group(payload: str | dict):
	"""Create a new leaf Item Group (Managers only)."""
	_require_authenticated()
	frappe.only_for(ITEM_GROUP_MANAGE_ROLES)
	frappe.has_permission("Item Group", "create", throw=True)

	data = frappe._dict(_parse_json(payload, {}))
	group_name = " ".join((data.get("item_group_name") or "").strip().split())
	if not group_name:
		frappe.throw(_("Tên nhóm hàng (Item Group) là bắt buộc."))

	if frappe.db.exists("Item Group", group_name):
		frappe.throw(_("Nhóm hàng {0} đã tồn tại.").format(group_name), frappe.ValidationError)

	existing_ci = frappe.db.sql(
		"select name from `tabItem Group` where lower(item_group_name) = lower(%s) limit 1",
		(group_name,),
	)
	if existing_ci:
		frappe.throw(
			_("Nhóm hàng {0} đã tồn tại ({1}).").format(group_name, existing_ci[0][0]),
			frappe.ValidationError,
		)

	parent = (data.get("parent_item_group") or "").strip() or _get_default_parent_item_group()
	if not parent or not frappe.db.exists("Item Group", parent):
		frappe.throw(_("Nhóm hàng cha {0} không tồn tại.").format(parent or ""))

	doc = frappe.get_doc(
		{
			"doctype": "Item Group",
			"item_group_name": group_name,
			"parent_item_group": parent,
			"is_group": 0,
		}
	)
	doc.insert()
	return _serialize_item_group(doc)


@frappe.whitelist()
def update_item_group(name: str, payload: str | dict):
	"""Update or rename an existing Item Group (Managers only)."""
	_require_authenticated()
	frappe.only_for(ITEM_GROUP_MANAGE_ROLES)

	if not name or not frappe.db.exists("Item Group", name):
		frappe.throw(_("Không tìm thấy nhóm hàng {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("Item Group", name)
	doc.check_permission("write")
	data = frappe._dict(_parse_json(payload, {}))

	target_name = name
	if "item_group_name" in data:
		new_name = " ".join((data.get("item_group_name") or "").strip().split())
		if not new_name:
			frappe.throw(_("Tên nhóm hàng (Item Group) không được để trống."))
		if new_name != name:
			if frappe.db.exists("Item Group", new_name):
				frappe.throw(_("Nhóm hàng {0} đã tồn tại.").format(new_name), frappe.ValidationError)
			frappe.rename_doc("Item Group", name, new_name, force=False)
			target_name = new_name
			doc = frappe.get_doc("Item Group", target_name)

	if "parent_item_group" in data:
		parent = (data.get("parent_item_group") or "").strip()
		if parent:
			if parent == target_name:
				frappe.throw(_("Nhóm hàng cha không thể là chính nhóm hàng này."))
			if not frappe.db.exists("Item Group", parent):
				frappe.throw(_("Nhóm hàng cha {0} không tồn tại.").format(parent))
			doc.parent_item_group = parent

	doc.save()
	doc.reload()
	return _serialize_item_group(doc)


@frappe.whitelist()
def delete_item_group(name: str):
	"""Safely delete an unreferenced leaf Item Group (Managers only)."""
	_require_authenticated()
	frappe.only_for(ITEM_GROUP_MANAGE_ROLES)

	if not name or not frappe.db.exists("Item Group", name):
		frappe.throw(_("Không tìm thấy nhóm hàng {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("Item Group", name)
	doc.check_permission("delete")

	if cint(doc.is_group):
		frappe.throw(_("Không thể xóa nhóm hàng cha (Group node) {0}.").format(name), frappe.ValidationError)

	refs = _get_item_group_references(name)
	if refs:
		frappe.throw(
			_("Không thể xóa nhóm hàng {0} vì đang được sử dụng bởi: {1}.").format(name, ", ".join(refs)),
			frappe.ValidationError,
		)

	doc.delete()
	return {"deleted": name}
