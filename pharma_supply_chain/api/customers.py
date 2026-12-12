"""Customer management APIs for the /pharma portal and POS (SALE-03 / Issue #15).

All operations strictly use ERPNext's standard `Customer` and linked primary `Contact`
DocTypes so `track_changes`, permissions, and Ledger/Audit trails stay authoritative.
Hard deletion is intentionally not supported; only Managers may disable a Customer.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, validate_email_address

CUSTOMER_READ_ROLES = (
	"Pharma Pharmacist",
	"Sales User",
	"Sales Manager",
	"Sales Master Manager",
	"Accounts User",
	"Accounts Manager",
	"Stock User",
	"Stock Manager",
	"System Manager",
)
CUSTOMER_CREATE_ROLES = (
	"Pharma Pharmacist",
	"Sales User",
	"Sales Manager",
	"Sales Master Manager",
	"System Manager",
)
CUSTOMER_UPDATE_ROLES = (
	"Pharma Pharmacist",
	"Sales User",
	"Sales Manager",
	"Sales Master Manager",
	"System Manager",
)
CUSTOMER_MANAGER_ROLES = (
	"Sales Manager",
	"Sales Master Manager",
	"Accounts Manager",
	"System Manager",
)

ALLOWED_CUSTOMER_TYPES = ("Individual", "Company", "Partnership")
ALLOWED_BASIC_UPDATE_FIELDS = (
	"customer_name",
	"customer_type",
	"customer_group",
	"territory",
	"mobile_no",
	"email_id",
	"tax_id",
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


def _get_default_customer_group():
	return frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"


def _get_default_territory():
	return frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"


def _validate_group_and_territory(customer_group=None, territory=None):
	if customer_group:
		cg_info = frappe.db.get_value("Customer Group", customer_group, ["name", "is_group"], as_dict=True)
		if not cg_info:
			frappe.throw(_("Nhóm khách hàng {0} không tồn tại.").format(customer_group))
		if cint(cg_info.is_group):
			frappe.throw(_("Vui lòng chọn Nhóm khách hàng chi tiết (không chọn nhóm cha)."))
	if territory and not frappe.db.exists("Territory", territory):
		frappe.throw(_("Khu vực (Territory) {0} không tồn tại.").format(territory))


def _check_duplicates(
	customer_name="",
	mobile_no="",
	tax_id="",
	exclude_name=None,
	allow_duplicate_name=False,
	check_name=True,
):
	norm_phone = _normalize_phone(mobile_no, throw=False)
	norm_tax = _normalize_tax_id(tax_id)
	norm_name = _normalize_name(customer_name)

	existing_customers = frappe.get_all(
		"Customer",
		fields=["name", "customer_name", "mobile_no", "tax_id", "disabled"],
		limit=0,
	)

	if norm_phone:
		for row in existing_customers:
			if row.name == exclude_name:
				continue
			if row.mobile_no and _normalize_phone(row.mobile_no, throw=False) == norm_phone:
				frappe.throw(
					_("Số điện thoại {0} đã tồn tại ở khách hàng {1} ({2}).").format(
						mobile_no, row.customer_name, row.name
					),
					frappe.ValidationError,
				)

		contact_phones = frappe.db.sql(
			"""
			SELECT dl.link_name AS customer, cp.phone AS phone, c.customer_name AS customer_name
			FROM `tabContact Phone` cp
			INNER JOIN `tabDynamic Link` dl
				ON dl.parent = cp.parent
				AND dl.parenttype = 'Contact'
				AND dl.link_doctype = 'Customer'
			INNER JOIN `tabCustomer` c
				ON c.name = dl.link_name
			WHERE IFNULL(cp.phone, '') != ''
			""",
			as_dict=True,
		)
		for row in contact_phones:
			if row.customer == exclude_name:
				continue
			if _normalize_phone(row.phone, throw=False) == norm_phone:
				frappe.throw(
					_("Số điện thoại {0} đã tồn tại ở khách hàng {1} ({2}).").format(
						mobile_no, row.customer_name, row.customer
					),
					frappe.ValidationError,
				)

	if norm_tax:
		for row in existing_customers:
			if row.name == exclude_name:
				continue
			if row.tax_id and _normalize_tax_id(row.tax_id) == norm_tax:
				frappe.throw(
					_("Mã số thuế {0} đã tồn tại ở khách hàng {1} ({2}).").format(
						tax_id, row.customer_name, row.name
					),
					frappe.ValidationError,
				)

	if check_name and norm_name and not cint(allow_duplicate_name):
		for row in existing_customers:
			if row.name == exclude_name:
				continue
			if _normalize_name(row.customer_name) == norm_name:
				frappe.throw(
					_(
						"Khách hàng trùng tên đã tồn tại: {0} ({1}). Vui lòng chọn khách hàng hiện có hoặc xác nhận tạo mới."
					).format(row.customer_name, row.name),
					frappe.ValidationError,
				)


def _sync_primary_contact(customer_doc, mobile_no=_SENTINEL, email_id=_SENTINEL):
	if not customer_doc.customer_primary_contact:
		return
	if not frappe.db.exists("Contact", customer_doc.customer_primary_contact):
		return

	contact = frappe.get_doc("Contact", customer_doc.customer_primary_contact)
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


def _serialize_customer(doc):
	return {
		"name": doc.name,
		"customer_name": doc.customer_name,
		"customer_type": doc.customer_type,
		"customer_group": doc.customer_group,
		"territory": doc.territory,
		"mobile_no": doc.mobile_no or "",
		"email_id": doc.email_id or "",
		"tax_id": doc.tax_id or "",
		"disabled": cint(doc.disabled),
		"customer_primary_contact": doc.customer_primary_contact or "",
		"modified": doc.modified,
	}


@frappe.whitelist()
def create_customer(payload: str | dict):
	"""Create a standard ERPNext Customer with phone/tax/name deduplication."""
	_require_authenticated()
	frappe.only_for(CUSTOMER_CREATE_ROLES)
	frappe.has_permission("Customer", "create", throw=True)

	data = frappe._dict(_parse_json(payload, {}))
	customer_name = " ".join((data.get("customer_name") or "").strip().split())
	if not customer_name:
		frappe.throw(_("Tên khách hàng là bắt buộc."))

	customer_type = (data.get("customer_type") or "Individual").strip()
	if customer_type not in ALLOWED_CUSTOMER_TYPES:
		frappe.throw(_("Loại khách hàng không hợp lệ: {0}.").format(customer_type))

	customer_group = (data.get("customer_group") or "").strip() or _get_default_customer_group()
	territory = (data.get("territory") or "").strip() or _get_default_territory()
	_validate_group_and_territory(customer_group, territory)

	mobile_no = _normalize_phone(data.get("mobile_no"), throw=True)
	email_id = _validate_email(data.get("email_id"))
	tax_id = _normalize_tax_id(data.get("tax_id"))
	allow_duplicate_name = cint(data.get("allow_duplicate_name", 0))

	_check_duplicates(
		customer_name=customer_name,
		mobile_no=mobile_no,
		tax_id=tax_id,
		allow_duplicate_name=allow_duplicate_name,
		check_name=True,
	)

	doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": customer_name,
			"customer_type": customer_type,
			"customer_group": customer_group,
			"territory": territory,
			"mobile_no": mobile_no or None,
			"email_id": email_id or None,
			"tax_id": tax_id or None,
		}
	)
	doc.insert()
	doc.reload()
	return _serialize_customer(doc)


@frappe.whitelist()
def update_customer(name: str, payload: str | dict):
	"""Update whitelisted Customer fields; only Managers may disable/re-enable."""
	_require_authenticated()
	frappe.only_for(CUSTOMER_UPDATE_ROLES)

	if not name or not frappe.db.exists("Customer", name):
		frappe.throw(_("Không tìm thấy khách hàng {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("Customer", name)
	doc.check_permission("write")

	data = frappe._dict(_parse_json(payload, {}))

	if "disabled" in data:
		if not set(CUSTOMER_MANAGER_ROLES).intersection(frappe.get_roles()):
			frappe.throw(
				_("Chỉ Quản lý mới có quyền vô hiệu hóa hoặc kích hoạt lại khách hàng."),
				frappe.PermissionError,
			)

	updates = {}
	if "customer_name" in data:
		clean_name = " ".join((data.get("customer_name") or "").strip().split())
		if not clean_name:
			frappe.throw(_("Tên khách hàng không được để trống."))
		updates["customer_name"] = clean_name

	if "customer_type" in data:
		ctype = (data.get("customer_type") or "").strip()
		if ctype not in ALLOWED_CUSTOMER_TYPES:
			frappe.throw(_("Loại khách hàng không hợp lệ: {0}.").format(ctype))
		updates["customer_type"] = ctype

	if "customer_group" in data:
		cg = (data.get("customer_group") or "").strip()
		if not cg:
			frappe.throw(_("Nhóm khách hàng không được để trống."))
		_validate_group_and_territory(customer_group=cg)
		updates["customer_group"] = cg

	if "territory" in data:
		terr = (data.get("territory") or "").strip()
		if not terr:
			frappe.throw(_("Khu vực (Territory) không được để trống."))
		_validate_group_and_territory(territory=terr)
		updates["territory"] = terr

	new_mobile = _SENTINEL
	if "mobile_no" in data:
		new_mobile = _normalize_phone(data.get("mobile_no"), throw=True)
		updates["mobile_no"] = new_mobile or None

	new_email = _SENTINEL
	if "email_id" in data:
		new_email = _validate_email(data.get("email_id"))
		updates["email_id"] = new_email or None

	if "tax_id" in data:
		updates["tax_id"] = _normalize_tax_id(data.get("tax_id")) or None

	if "disabled" in data:
		updates["disabled"] = 1 if cint(data.get("disabled")) else 0

	target_name = updates.get("customer_name", doc.customer_name)
	name_changed = _normalize_name(target_name) != _normalize_name(doc.customer_name)
	_check_duplicates(
		customer_name=target_name,
		mobile_no=new_mobile if new_mobile is not _SENTINEL else "",
		tax_id=updates.get("tax_id", ""),
		exclude_name=doc.name,
		allow_duplicate_name=cint(data.get("allow_duplicate_name", 0)),
		check_name=name_changed,
	)

	if new_mobile is not _SENTINEL or new_email is not _SENTINEL:
		_sync_primary_contact(doc, mobile_no=new_mobile, email_id=new_email)

	for fieldname, value in updates.items():
		if fieldname in ALLOWED_BASIC_UPDATE_FIELDS or fieldname == "disabled":
			doc.set(fieldname, value)

	doc.save()
	doc.reload()
	return _serialize_customer(doc)


@frappe.whitelist()
def set_customer_disabled(name: str, disabled: int = 1):
	"""Manager-only safe disable/re-enable of a Customer (no hard delete)."""
	_require_authenticated()
	frappe.only_for(CUSTOMER_MANAGER_ROLES)

	if not name or not frappe.db.exists("Customer", name):
		frappe.throw(_("Không tìm thấy khách hàng {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("Customer", name)
	doc.check_permission("write")

	doc.disabled = 1 if cint(disabled) else 0
	doc.save()
	doc.reload()
	return _serialize_customer(doc)


@frappe.whitelist()
def search_customers(
	query: str = "",
	limit: int = 20,
	offset: int = 0,
	include_disabled: int = 0,
	status: str = "",
):
	"""Search and paginate standard Customer records."""
	_require_authenticated()
	frappe.only_for(CUSTOMER_READ_ROLES)
	frappe.has_permission("Customer", "read", throw=True)

	limit_val = min(100, max(1, cint(limit) or 20))
	offset_val = max(0, cint(offset))

	filters = {}
	status_clean = (status or "").strip().lower()
	if status_clean == "active":
		filters["disabled"] = 0
	elif status_clean == "disabled":
		filters["disabled"] = 1
	elif status_clean == "all":
		pass
	elif not cint(include_disabled):
		filters["disabled"] = 0

	rows = frappe.get_all(
		"Customer",
		filters=filters,
		fields=[
			"name",
			"customer_name",
			"customer_type",
			"customer_group",
			"territory",
			"mobile_no",
			"email_id",
			"tax_id",
			"disabled",
			"customer_primary_contact",
			"modified",
		],
		order_by="modified desc, customer_name asc",
		limit=0,
	)

	kw = (query or "").strip().lower()
	if kw:
		kw_digits = re.sub(r"[\s\-.()]+", "", kw)
		if kw_digits.startswith("+84") and len(kw_digits) >= 4:
			kw_digits = "0" + kw_digits[3:]

		def _matches(r):
			haystack = (
				(r.name or "").lower(),
				(r.customer_name or "").lower(),
				(r.mobile_no or "").lower(),
				(r.email_id or "").lower(),
				(r.tax_id or "").lower(),
			)
			if any(kw in val for val in haystack):
				return True
			if kw_digits and any(ch.isdigit() for ch in kw_digits):
				norm_row_phone = _normalize_phone(r.mobile_no, throw=False).lower()
				if kw_digits in norm_row_phone:
					return True
			return False

		rows = [r for r in rows if _matches(r)]

	total = len(rows)
	page = rows[offset_val : offset_val + limit_val]
	customer_groups = frappe.get_all(
		"Customer Group",
		filters={"is_group": 0},
		pluck="name",
		order_by="name asc",
		limit=100,
	)
	territories = frappe.get_all(
		"Territory",
		filters={"is_group": 0},
		pluck="name",
		order_by="name asc",
		limit=100,
	)
	return {
		"items": page,
		"total": total,
		"limit": limit_val,
		"offset": offset_val,
		"has_more": (offset_val + len(page)) < total,
		"customer_groups": customer_groups,
		"territories": territories,
	}


@frappe.whitelist()
def get_customer(name: str, invoice_limit: int = 20):
	"""Fetch Customer details along with recent Sales Invoice purchase history."""
	_require_authenticated()
	frappe.only_for(CUSTOMER_READ_ROLES)

	if not name or not frappe.db.exists("Customer", name):
		frappe.throw(_("Không tìm thấy khách hàng {0}.").format(name or ""), frappe.DoesNotExistError)

	doc = frappe.get_doc("Customer", name)
	doc.check_permission("read")

	inv_limit = min(100, max(1, cint(invoice_limit) or 20))
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"customer": doc.name},
		fields=[
			"name",
			"posting_date",
			"grand_total",
			"currency",
			"status",
			"docstatus",
			"is_pos",
			"is_return",
			"return_against",
			"pharma_prescription",
			"creation",
		],
		order_by="posting_date desc, creation desc",
		limit=inv_limit,
	)

	summary_rows = frappe.get_all(
		"Sales Invoice",
		filters={"customer": doc.name, "docstatus": 1},
		fields=["grand_total"],
		limit=0,
	)
	total_invoices = len(summary_rows)
	total_spent = sum(flt(r.grand_total) for r in summary_rows)

	return {
		"customer": _serialize_customer(doc),
		"invoices": invoices,
		"summary": {
			"total_invoices": total_invoices,
			"total_spent": total_spent,
		},
	}
