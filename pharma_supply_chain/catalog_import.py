"""Import the national drug catalog (ds-thuoc.xlsx) into ERPNext Item records."""

import re
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import cstr, now

CATALOG_FILE = Path(__file__).resolve().parent / "data" / "ds-thuoc.xlsx"
DEFAULT_UOM = "Hộp"
ITEM_GROUP_ROOT = "All Item Groups"
FALLBACK_ITEM_GROUP = "Thuốc khác"

ITEM_FIELDS = [
	"name",
	"creation",
	"modified",
	"modified_by",
	"owner",
	"docstatus",
	"idx",
	"item_code",
	"item_name",
	"item_group",
	"stock_uom",
	"description",
	"disabled",
	"is_stock_item",
	"is_sales_item",
	"is_purchase_item",
	"has_batch_no",
	"has_expiry_date",
	"pharma_active_ingredient",
	"pharma_strength",
	"pharma_dosage_form",
	"pharma_registration_number",
	"pharma_manufacturer_name",
	"pharma_is_prescription_drug",
]

COLUMN_LABELS = [
	"Nhóm thuốc",
	"Mã định danh thuốc",
	"Tên thuốc",
	"Loại kiểm soát đặc biệt",
	"Là thuốc kê đơn",
	"Số đăng ký lưu hành",
	"Ngày cấp số giấy phép lưu hành",
	"Ngày hết hiệu lực lưu hành",
	"Hàm lượng",
	"Nhà sản xuất",
	"Nước sản xuất",
	"Quy cách đóng gói",
	"Đường dùng",
	"Thành phần",
	"Chỉ định",
	"Chống chỉ định",
	"Cách bảo quản",
	"Tác dụng",
	"Tác dụng phụ",
	"Khuyến cáo",
	"Liều lượng",
]

STRENGTH_RE = re.compile(r"(\d[\d.,]*\s*(?:mg|g|mcg|µg|ug|ml|iu|đvc|%))", re.IGNORECASE)


def _clean(value, limit=140):
	text = re.sub(r"\s+", " ", cstr(value or "")).strip()
	return text[:limit]


def _identifier(value):
	if isinstance(value, float) and value.is_integer():
		value = int(value)
	return _clean(value)


def _load_workbook(file_path=None):
	try:
		import openpyxl
	except ImportError:
		frappe.throw(_("Cần cài openpyxl để import ds-thuoc.xlsx"))

	path = Path(file_path) if file_path else CATALOG_FILE
	if not path.exists():
		frappe.throw(f"Không tìm thấy file danh mục: {path}")
	return openpyxl.load_workbook(path, read_only=True, data_only=True)


def _drug_rows(wb):
	ws = wb["DanhSach"]
	rows = ws.iter_rows(values_only=True)
	header = next(rows)
	for row in rows:
		yield tuple(row) + (None,) * (len(header) - len(row))


def _unit_map(wb):
	ws = wb["DonVi"]
	rows = ws.iter_rows(values_only=True)
	next(rows)
	units = {}
	for row in rows:
		row = tuple(row) + (None,) * (3 - len(row))
		reg, _code, uom = _identifier(row[0]), _clean(row[1]), _clean(row[2])
		if reg and uom:
			units.setdefault(reg, []).append(uom)
	return units


def _ensure_uoms(names):
	existing = set(frappe.get_all("UOM", pluck="name", limit=0))
	for name in sorted(n for n in names if n):
		if name in existing:
			continue
		frappe.get_doc({"doctype": "UOM", "uom_name": name}).insert(ignore_permissions=True)
		existing.add(name)


def _ensure_item_groups(names):
	root = ITEM_GROUP_ROOT
	if not frappe.db.exists("Item Group", root):
		root = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
	if not root:
		root = ITEM_GROUP_ROOT
		frappe.get_doc({"doctype": "Item Group", "item_group_name": root, "is_group": 1}).insert(
			ignore_permissions=True
		)
	for name in sorted(n for n in names if n):
		if name == root or frappe.db.exists("Item Group", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": name,
				"parent_item_group": root,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)


def _description(row):
	parts = []
	for label, value in zip(COLUMN_LABELS, row, strict=False):
		value = cstr(value).strip()
		if value:
			parts.append(f"{label}: {value}")
	return "\n".join(parts)


def _first_ingredient(composition):
	first = cstr(composition).split(";")[0]
	first = re.sub(r"\([^)]*\)", " ", first)
	first = re.split(r"\d", first)[0]
	return _clean(first)


def _strength(value, composition):
	value = _clean(value)
	if value:
		return value
	match = STRENGTH_RE.search(cstr(composition))
	return _clean(match.group(1)) if match else ""


def _dosage_form(name, package):
	text = f"{name} {package}".lower()
	if "nang" in text:
		return "Capsule"
	if "viên" in text:
		return "Tablet"
	if "tiêm" in text:
		return "Injection"
	if "nhỏ" in text:
		return "Drops"
	if "kem" in text:
		return "Cream"
	if "mỡ" in text:
		return "Ointment"
	if any(key in text for key in ("siro", "sirô", "dung dịch", "hỗn dịch")):
		return "Syrup"
	return "Other"


def _item_values(row, units, timestamp, owner):
	code = _identifier(row[1])
	if not code:
		return None

	name = _clean(row[2]) or code
	group = _clean(row[0]) or FALLBACK_ITEM_GROUP
	uom = (units.get(code) or [DEFAULT_UOM])[0]
	description = _description(row)

	return (
		code,  # name
		timestamp,  # creation
		timestamp,  # modified
		owner,  # modified_by
		owner,  # owner
		0,  # docstatus
		0,  # idx
		code,  # item_code
		name,  # item_name
		group,  # item_group
		uom,  # stock_uom
		description,  # description
		0,  # disabled
		1,  # is_stock_item
		1,  # is_sales_item
		1,  # is_purchase_item
		1,  # has_batch_no
		1,  # has_expiry_date
		_first_ingredient(row[13]),  # pharma_active_ingredient
		_strength(row[8], row[13]),  # pharma_strength
		_dosage_form(name, row[11]),  # pharma_dosage_form
		_identifier(row[5]) or code,  # pharma_registration_number
		_clean(row[9]),  # pharma_manufacturer_name
		1 if cstr(row[4]).strip().lower() == "có" else 0,  # pharma_is_prescription_drug
	)


def import_drug_catalog(file_path=None, limit=None, batch_size=1000, commit=True):
	"""Import Item records from ds-thuoc.xlsx. Idempotent by item_code."""
	frappe.only_for(["System Manager"])
	wb = _load_workbook(file_path)
	units = _unit_map(wb)

	groups = set()
	for row in _drug_rows(wb):
		groups.add(_clean(row[0]) or FALLBACK_ITEM_GROUP)

	uom_names = {uom for names in units.values() for uom in names} | {DEFAULT_UOM}
	_ensure_uoms(uom_names)
	_ensure_item_groups(groups)

	existing = set(frappe.get_all("Item", pluck="name", limit=0))
	timestamp = now()
	owner = frappe.session.user or "Administrator"

	inserted = 0
	skipped = 0
	buffer = []

	def flush():
		nonlocal inserted
		if not buffer:
			return
		frappe.db.bulk_insert("Item", fields=ITEM_FIELDS, values=buffer, ignore_duplicates=True)
		if commit:
			# Import danh mục chạy lâu (54k dòng): commit theo batch để tránh
			# transaction quá lớn và có thể chạy tiếp nếu bị ngắt giữa chừng.
			frappe.db.commit()  # nosemgrep
		inserted += len(buffer)
		buffer.clear()

	for row in _drug_rows(wb):
		values = _item_values(row, units, timestamp, owner)
		code = values[7] if values else None
		if not values or code in existing:
			skipped += 1
			continue
		buffer.append(values)
		existing.add(code)
		if len(buffer) >= batch_size:
			flush()
		if limit and inserted + len(buffer) >= limit:
			break

	flush()
	if commit:
		frappe.clear_cache()

	return {"inserted": inserted, "skipped": skipped}
