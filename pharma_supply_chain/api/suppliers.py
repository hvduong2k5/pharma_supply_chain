"""Supplier management APIs for the /pharma portal (Issues #96 & #97).

All writes strictly go through ERPNext's standard `Supplier` DocType so RBAC,
`track_changes`, and purchasing audit trails remain authoritative.
Hard deletion is intentionally not supported; Managers disable Suppliers instead
and are blocked while open purchasing documents still reference the Supplier.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, validate_email_address

SUPPLIER_READ_ROLES = (
	"Stock User",
	"Purchase User",
	"Stock Manager",
	"Purchase Manager",
	"Purchase Master Manager",
	"Accounts User",
	"Accounts Manager",
	"System Manager",
)
SUPPLIER_CREATE_ROLES = (
	"Purchase User",
	"Stock User",
	"Purchase Manager",
	"Purchase Master Manager",
	"Stock Manager",
	"Accounts Manager",
	"System Manager",
)
SUPPLIER_MANAGER_ROLES = (
	"Purchase Manager",
	"Purchase Master Manager",
	"Stock Manager",
	"Accounts Manager",
	"System Manager",
)

ALLOWED_SUPPLIER_TYPES = ("Company", "Individual", "Partnership")
SAFE_SUPPLIER_FIELDS = (
	"name",
	"supplier_name",
	"supplier_group",
	"supplier_type",
	"country",
	"tax_id",
	"mobile_no",
	"email_id",
	"disabled",
	"modified",
)

_SENTINEL = object()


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


def _normalize_phone(phone, throw=True):
	raw = (phone or "").strip()
	if not raw:
		return ""
	cleaned = re.sub(r"[\s\-.()]+", "", raw)
	if not re.fullmatch(r"\+?\d+", cleaned):
		if throw:
			frappe.throw(_("Số điện thoại không hợp lệ."))
		return cleaned

	digits = cleaned[1:] if cleaned.startswith("+") else cleaned
	if not (8 <= len(digits) <= 15):
		if throw:
			frappe.throw(_("Số điện thoại không hợp lệ."))
		return cleaned

	if cleaned.startswith("+84") and len(digits) in (11, 12):
		return "0" + digits[2:]
	if not cleaned.startswith("+") and cleaned.startswith("84") and len(digits) == 11:
		return "0" + digits[2:]
	return cleaned


def _normalize_tax_id(tax_id):
	raw = (tax_id or "").strip()
	if not raw:
		return ""
	return re.sub(r"[\s\-]+", "", raw).upper()


def _normalize_name(name):
	return " ".join((name or "").strip().split()).lower()


def _validate_email(email_id):
	clean = (email_id or "").strip()
	if clean:
		validate_email_address(clean, throw=True)
	return clean


def _get_default_supplier_group():
	return frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"


def _list_supplier_groups():
	groups = frappe.get_all(
		"Supplier Group",
		filters={"is_group": 0},
		pluck="name",
		order_by="name asc",
		limit=100,
	)
	if not groups and frappe.db.exists("Supplier Group", "All Supplier Groups"):
		return ["All Supplier Groups"]
	return groups


def _validate_supplier_group(supplier_group):
	if not supplier_group:
		return
	sg_info = frappe.db.get_value("Supplier Group", supplier_group, ["name", "is_group"], as_dict=True)
	if not sg_info:
		frappe.throw(_("Nhóm nhà cung cấp {0} không tồn tại.").format(supplier_group))
	if cint(sg_info.is_group) and supplier_group != "All Supplier Groups":
		frappe.throw(_("Vui lòng chọn Nhóm nhà cung cấp chi tiết (không chọn nhóm cha)."))


def _sync_primary_contact(supplier_doc, mobile_no=_SENTINEL, email_id=_SENTINEL):
	if not supplier_doc.supplier_primary_contact:
		return
	if not frappe.db.exists("Contact", supplier_doc.supplier_primary_contact):
		return

	contact = frappe.get_doc("Contact", supplier_doc.supplier_primary_contact)
	changed = False

	if mobile_no is not _SENTINEL:
		kept_phones = [
			{
				"phone": p.phone,
				"is_primary_phone": cint(p.is_primary_phone),
				"is_primary_mobile_no": 0,
			}
			for p in (contact.phone_nos or [])
			if not cint(p.is_primary_mobile_no) and p.phone != mobile_no
		]
		contact.set("phone_nos", kept_phones)
		if mobile_no:
			contact.append("phone_nos", {"phone": mobile_no, "is_primary_mobile_no": 1})
		changed = True

	if email_id is not _SENTINEL:
		kept_emails = [
			{"email_id": e.email_id, "is_primary": 0}
			for e in (contact.email_ids or [])
			if not cint(e.is_primary) and e.email_id != email_id
		]
		contact.set("email_ids", kept_emails)
		if email_id:
			contact.append("email_ids", {"email_id": email_id, "is_primary": 1})
		changed = True

	if changed:
		contact.save()


def _serialize_supplier(doc_or_row):
	return {
		"name": doc_or_row.get("name") or "",
		"supplier_name": doc_or_row.get("supplier_name") or doc_or_row.get("name") or "",
		"supplier_group": doc_or_row.get("supplier_group") or "",
		"supplier_type": doc_or_row.get("supplier_type") or "Company",
		"country": doc_or_row.get("country") or "",
		"tax_id": doc_or_row.get("tax_id") or "",
		"mobile_no": doc_or_row.get("mobile_no") or "",
		"email_id": doc_or_row.get("email_id") or "",
		"disabled": cint(doc_or_row.get("disabled")),
		"modified": doc_or_row.get("modified"),
	}


def _check_supplier_duplicates(
	supplier_name="",
	mobile_no="",
	tax_id="",
	exclude_name=None,
	allow_duplicate_name=False,
	check_name=True,
):
	norm_phone = _normalize_phone(mobile_no, throw=False)
	norm_tax = _normalize_tax_id(tax_id)
	norm_name = _normalize_name(supplier_name)

	existing = frappe.get_all(
		"Supplier",
		fields=["name", "supplier_name", "mobile_no", "tax_id", "disabled"],
		limit=0,
	)

	if norm_tax:
		for row in existing:
			if row.name == exclude_name:
				continue
			if row.tax_id and _normalize_tax_id(row.tax_id) == norm_tax:
				frappe.throw(
					_("Mã số thuế {0} đã tồn tại ở nhà cung cấp {1} ({2}).").format(
						tax_id, row.supplier_name, row.name
					),
					frappe.ValidationError,
				)

	if norm_phone:
		for row in existing:
			if row.name == exclude_name:
				continue
			if row.mobile_no and _normalize_phone(row.mobile_no, throw=False) == norm_phone:
				frappe.throw(
					_("Số điện thoại {0} đã tồn tại ở nhà cung cấp {1} ({2}).").format(
						mobile_no, row.supplier_name, row.name
					),
					frappe.ValidationError,
				)

	if check_name and norm_name and not cint(allow_duplicate_name):
		for row in existing:
			if row.name == exclude_name:
				continue
			if _normalize_name(row.supplier_name) == norm_name:
				frappe.throw(
					_(
						"Nhà cung cấp trùng tên đã tồn tại: {0} ({1}). "
						"Vui lòng chọn nhà cung cấp hiện có hoặc xác nhận tạo mới."
					).format(row.supplier_name, row.name),
					frappe.ValidationError,
				)


def _get_open_supplier_blockers(supplier_name: str) -> list[str]:
	"""Return open purchasing documents that must be resolved before disabling a Supplier."""
	blockers = []
	draft_prs = frappe.get_all(
		"Purchase Receipt",
		filters={"supplier": supplier_name, "docstatus": 0},
		pluck="name",
		limit=10,
	)
	if draft_prs:
		blockers.append(_("Phiếu nhập kho nháp: {0}").format(", ".join(draft_prs)))

	if frappe.db.exists("DocType", "Purchase Order"):
		open_pos = frappe.get_all(
			"Purchase Order",
			filters={
				"supplier": supplier_name,
				"docstatus": 1,
				"status": ["not in", ["Completed", "Closed", "Cancelled"]],
			},
			pluck="name",
			limit=10,
		)
		if open_pos:
			blockers.append(_("Đơn mua hàng đang mở: {0}").format(", ".join(open_pos)))

	return blockers


@frappe.whitelist()
def search_suppliers(
	query: str = "",
	limit: int = 20,
	offset: int = 0,
	include_disabled: int = 0,
	status: str = "",
	supplier_group: str = "",
):
	"""Search and paginate Suppliers by code, name, tax ID, or phone."""
	_require_authenticated()
	frappe.only_for(SUPPLIER_READ_ROLES)
	frappe.has_permission("Supplier", "read", throw=True)

	limit = min(max(cint(limit) or 20, 1), 100)
	offset = max(cint(offset), 0)
	q = (query or "").strip()
	st = (status or "").strip().lower()
	sg = (supplier_group or "").strip()

	filters = {}
	if st == "active":
		filters["disabled"] = 0
	elif st == "disabled":
		filters["disabled"] = 1
	elif not cint(include_disabled):
		filters["disabled"] = 0

	if sg:
		filters["supplier_group"] = sg

	all_rows = frappe.get_all(
		"Supplier",
		filters=filters,
		fields=list(SAFE_SUPPLIER_FIELDS),
		order_by="disabled asc, supplier_name asc, name asc",
		limit=0,
	)

	if q:
		q_low = q.lower()
		q_norm_phone = _normalize_phone(q, throw=False)
		q_norm_tax = _normalize_tax_id(q)
		filtered = []
		for row in all_rows:
			hay_name = (row.name or "").lower()
			hay_title = (row.supplier_name or "").lower()
			hay_tax = _normalize_tax_id(row.tax_id)
			hay_phone = _normalize_phone(row.mobile_no, throw=False)
			hay_email = (row.email_id or "").lower()
			if (
				q_low in hay_name
				or q_low in hay_title
				or q_low in hay_email
				or (q_norm_tax and q_norm_tax in hay_tax)
				or (q_norm_phone and q_norm_phone in hay_phone)
			):
				filtered.append(row)
		all_rows = filtered

	total = len(all_rows)
	page_rows = [_serialize_supplier(r) for r in all_rows[offset : offset + limit]]
	return {
		"items": page_rows,
		"total": total,
		"limit": limit,
		"offset": offset,
		"has_more": offset + limit < total,
		"supplier_groups": _list_supplier_groups(),
	}


@frappe.whitelist()
def get_supplier(name: str):
	"""Return safe Supplier details and purchasing reference summary."""
	_require_authenticated()
	frappe.only_for(SUPPLIER_READ_ROLES)
	doc = frappe.get_doc("Supplier", name)
	doc.check_permission("read")

	data = _serialize_supplier(doc)
	data["purchase_receipt_count"] = frappe.db.count(
		"Purchase Receipt", {"supplier": doc.name, "docstatus": 1}
	)
	data["draft_pr_count"] = frappe.db.count("Purchase Receipt", {"supplier": doc.name, "docstatus": 0})
	data["open_blockers"] = _get_open_supplier_blockers(doc.name)
	data["recent_receipts"] = frappe.get_all(
		"Purchase Receipt",
		filters={"supplier": doc.name},
		fields=["name", "posting_date", "grand_total", "docstatus", "status"],
		order_by="posting_date desc, creation desc",
		limit=10,
	)
	return data


@frappe.whitelist()
def create_supplier(payload: str | dict):
	"""Create a standard ERPNext Supplier with duplicate validation and server RBAC."""
	_require_authenticated()
	# Role matrix is authoritative (#112): Stock User quick-creates suppliers
	# on Purchase Receipts even where ERPNext DocPerm create is not granted.
	frappe.only_for(SUPPLIER_CREATE_ROLES)

	data = frappe._dict(_parse_json(payload, {}))
	supplier_name = " ".join((data.get("supplier_name") or "").strip().split())
	if not supplier_name:
		frappe.throw(_("Tên nhà cung cấp là bắt buộc."))

	supplier_type = (data.get("supplier_type") or "Company").strip()
	if supplier_type not in ALLOWED_SUPPLIER_TYPES:
		frappe.throw(_("Loại nhà cung cấp không hợp lệ: {0}.").format(supplier_type))

	supplier_group = (data.get("supplier_group") or "").strip() or _get_default_supplier_group()
	_validate_supplier_group(supplier_group)

	mobile_no = _normalize_phone(data.get("mobile_no"), throw=True)
	email_id = _validate_email(data.get("email_id"))
	tax_id = _normalize_tax_id(data.get("tax_id"))
	country = (data.get("country") or "").strip()
	allow_duplicate_name = cint(data.get("allow_duplicate_name", 0))

	_check_supplier_duplicates(
		supplier_name=supplier_name,
		mobile_no=mobile_no,
		tax_id=tax_id,
		allow_duplicate_name=allow_duplicate_name,
	)

	doc = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": supplier_name,
			"supplier_type": supplier_type,
			"supplier_group": supplier_group,
			"country": country or None,
			"tax_id": tax_id or None,
			"mobile_no": mobile_no or None,
			"email_id": email_id or None,
		}
	)
	doc.insert()
	return _serialize_supplier(doc)


@frappe.whitelist()
def update_supplier(name: str, payload: str | dict):
	"""Update Supplier master data (Managers only)."""
	_require_authenticated()
	frappe.only_for(SUPPLIER_MANAGER_ROLES)
	doc = frappe.get_doc("Supplier", name)
	doc.check_permission("write")

	data = frappe._dict(_parse_json(payload, {}))
	allow_duplicate_name = cint(data.get("allow_duplicate_name", 0))

	new_name = doc.supplier_name
	name_changed = False
	if "supplier_name" in data:
		cleaned = " ".join((data.get("supplier_name") or "").strip().split())
		if not cleaned:
			frappe.throw(_("Tên nhà cung cấp là bắt buộc."))
		if _normalize_name(cleaned) != _normalize_name(doc.supplier_name):
			name_changed = True
		new_name = cleaned

	new_type = doc.supplier_type
	if "supplier_type" in data:
		candidate_type = (data.get("supplier_type") or "").strip()
		if candidate_type not in ALLOWED_SUPPLIER_TYPES:
			frappe.throw(_("Loại nhà cung cấp không hợp lệ: {0}.").format(candidate_type))
		new_type = candidate_type

	new_group = doc.supplier_group
	if "supplier_group" in data:
		candidate_group = (data.get("supplier_group") or "").strip()
		if candidate_group:
			_validate_supplier_group(candidate_group)
			new_group = candidate_group

	new_mobile = doc.mobile_no or ""
	if "mobile_no" in data:
		new_mobile = _normalize_phone(data.get("mobile_no"), throw=True)

	new_email = doc.email_id or ""
	if "email_id" in data:
		new_email = _validate_email(data.get("email_id"))

	new_tax = doc.tax_id or ""
	if "tax_id" in data:
		new_tax = _normalize_tax_id(data.get("tax_id"))

	_check_supplier_duplicates(
		supplier_name=new_name,
		mobile_no=new_mobile,
		tax_id=new_tax,
		exclude_name=doc.name,
		allow_duplicate_name=allow_duplicate_name,
		check_name=name_changed,
	)

	_sync_primary_contact(
		doc,
		mobile_no=new_mobile if "mobile_no" in data else _SENTINEL,
		email_id=new_email if "email_id" in data else _SENTINEL,
	)

	doc.supplier_name = new_name
	doc.supplier_type = new_type
	doc.supplier_group = new_group
	if "country" in data:
		doc.country = (data.get("country") or "").strip() or None
	doc.mobile_no = new_mobile or None
	doc.email_id = new_email or None
	doc.tax_id = new_tax or None
	doc.save()
	return _serialize_supplier(doc)


@frappe.whitelist()
def set_supplier_disabled(name: str, disabled: int = 1):
	"""Disable or re-enable a Supplier safely instead of hard deletion (Managers only)."""
	_require_authenticated()
	frappe.only_for(SUPPLIER_MANAGER_ROLES)
	doc = frappe.get_doc("Supplier", name)
	doc.check_permission("write")

	target = 1 if cint(disabled) else 0
	if target == 1:
		blockers = _get_open_supplier_blockers(doc.name)
		if blockers:
			frappe.throw(
				_(
					"Không thể ngưng kích hoạt nhà cung cấp {0} vì vẫn còn chứng từ đang xử lý: {1}. "
					"Vui lòng hoàn tất hoặc hủy các chứng từ này trước."
				).format(doc.supplier_name or doc.name, "; ".join(blockers)),
				title=_("Còn ràng buộc nghiệp vụ"),
			)

	doc.disabled = target
	doc.save()
	return _serialize_supplier(doc)
