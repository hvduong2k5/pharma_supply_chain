"""Server-side private prescription file intake, consent, MIME, size, and ownership guards (#53)."""

import hashlib
import io
import os
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, today

ALLOWED_MIME_TO_EXTS = {
	"image/jpeg": {".jpg", ".jpeg"},
	"image/png": {".png"},
	"application/pdf": {".pdf"},
}
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
DEFAULT_MAX_FILE_MB = 5.0
DEFAULT_RETENTION_DAYS = 365

_PDF_HEADER_RE = re.compile(rb"^%PDF-[12]\.\d")
_ENCODED_TRAVERSAL_RE = re.compile(r"%(2e|2f|5c)", re.IGNORECASE)


def get_max_file_bytes(settings: dict | None = None) -> int:
	"""Return maximum allowed prescription file size in bytes."""
	limit_mb = None
	if settings and settings.get("max_image_mb") is not None:
		limit_mb = settings.get("max_image_mb")
	if limit_mb is None:
		conf = getattr(frappe, "conf", None) or {}
		limit_mb = conf.get("gemini_max_image_mb")
	if limit_mb in (None, ""):
		limit_mb = os.environ.get("GEMINI_MAX_IMAGE_MB")
	try:
		parsed = float(limit_mb) if limit_mb not in (None, "") else DEFAULT_MAX_FILE_MB
	except (TypeError, ValueError):
		parsed = DEFAULT_MAX_FILE_MB
	if parsed <= 0:
		parsed = DEFAULT_MAX_FILE_MB
	return int(parsed * 1024 * 1024)


def get_retention_days() -> int:
	"""Return configured prescription retention period in days (default 365)."""
	if frappe.db.exists("DocType", "Pharmacy Settings"):
		meta = frappe.get_meta("Pharmacy Settings")
		if meta and meta.has_field("prescription_retention_days"):
			days = cint(frappe.db.get_single_value("Pharmacy Settings", "prescription_retention_days"))
			if days > 0:
				return days
	return DEFAULT_RETENTION_DAYS


def compute_retention_until(base_date=None) -> str:
	"""Return ISO retention expiry date based on Pharmacy Settings."""
	return add_days(base_date or today(), get_retention_days())


def validate_consent(consent_given) -> None:
	"""Ensure patient/customer consent has been explicitly recorded."""
	if not cint(consent_given):
		frappe.throw(
			_(
				"Cần xác nhận đồng ý của bệnh nhân/khách hàng (Consent) trước khi tiếp nhận và xử lý đơn thuốc."
			),
			title=_("Thiếu xác nhận đồng ý (Consent)"),
		)


def detect_real_mime(data: bytes) -> str | None:
	"""Detect actual content type from magic bytes and file structure (never trust extension)."""
	if not data or len(data) < 8:
		return None

	# PNG magic bytes + structural verification via Pillow
	if data.startswith(b"\x89PNG\r\n\x1a\n"):
		try:
			from PIL import Image

			with io.BytesIO(data) as buf:
				img = Image.open(buf)
				if img.format != "PNG":
					return None
				img.verify()
			return "image/png"
		except Exception:
			return None

	# JPEG magic bytes + structural verification via Pillow
	if data.startswith(b"\xff\xd8\xff"):
		try:
			from PIL import Image

			with io.BytesIO(data) as buf:
				img = Image.open(buf)
				if img.format != "JPEG":
					return None
				img.verify()
			return "image/jpeg"
		except Exception:
			return None

	# PDF magic header + EOF trailer marker
	if _PDF_HEADER_RE.match(data[:16]) and b"%%EOF" in data[-4096:]:
		return "application/pdf"

	return None


def safe_private_file_path(file_url: str) -> tuple[str, str]:
	"""Validate URL format, enforce /private/files/ confinement, and return (realpath, ext)."""
	if not file_url or not isinstance(file_url, str) or not file_url.strip():
		frappe.throw(
			_("Bắt buộc đính kèm tệp đơn thuốc riêng tư (/private/files/) trước khi tiếp tục."),
			title=_("Thiếu tệp đơn thuốc"),
		)

	raw_url = file_url.strip()
	if (
		"\x00" in raw_url
		or "\\" in raw_url
		or "?" in raw_url
		or "#" in raw_url
		or "://" in raw_url
		or raw_url.startswith("//")
		or raw_url.lower().startswith(("data:", "javascript:"))
	):
		frappe.throw(
			_("Đường dẫn tệp đơn thuốc không hợp lệ. Chỉ chấp nhận tệp riêng tư nội bộ (/private/files/)."),
			title=_("Đường dẫn tệp không hợp lệ"),
		)

	if raw_url.startswith("/files/"):
		frappe.throw(
			_("Tệp đơn thuốc không được ở thư mục công khai (/files/). Vui lòng tải lên tệp riêng tư."),
			title=_("Từ chối tệp công khai"),
		)

	if not raw_url.startswith("/private/files/"):
		frappe.throw(
			_("Chỉ chấp nhận tệp đơn thuốc thuộc /private/files/ của site hiện tại."),
			title=_("Đường dẫn tệp không hợp lệ"),
		)

	rel_path = raw_url[len("/private/files/") :]
	if not rel_path or rel_path.startswith("/") or _ENCODED_TRAVERSAL_RE.search(rel_path):
		frappe.throw(
			_("Đường dẫn tệp đơn thuốc chứa ký tự điều hướng không hợp lệ."),
			title=_("Vi phạm đường dẫn tệp"),
		)

	segments = rel_path.split("/")
	if any(seg in ("", ".", "..") for seg in segments):
		frappe.throw(
			_("Đường dẫn tệp đơn thuốc không được chứa thành phần duyệt thư mục (..)."),
			title=_("Vi phạm đường dẫn tệp"),
		)

	ext = os.path.splitext(segments[-1])[1].lower()
	if ext not in ALLOWED_EXTENSIONS:
		frappe.throw(
			_("Định dạng tệp '{0}' không được hỗ trợ. Chỉ chấp nhận JPG, PNG hoặc PDF.").format(
				ext or _("(không có đuôi)")
			),
			title=_("Định dạng tệp không hợp lệ"),
		)

	base_dir = os.path.realpath(frappe.get_site_path("private", "files"))
	raw_joined = os.path.normpath(os.path.join(base_dir, *segments))
	if os.path.islink(raw_joined):
		frappe.throw(
			_("Không chấp nhận liên kết tượng trưng (symlink) cho tệp đơn thuốc."),
			title=_("Vi phạm đường dẫn tệp"),
		)

	resolved = os.path.realpath(raw_joined)
	try:
		common = os.path.commonpath([base_dir, resolved])
	except ValueError:
		common = ""
	if common != base_dir or resolved == base_dir:
		frappe.throw(
			_("Đường dẫn tệp vượt ra ngoài thư mục riêng tư của site."),
			title=_("Vi phạm đường dẫn tệp"),
		)

	if not os.path.isfile(resolved):
		frappe.throw(
			_("Không tìm thấy tệp đơn thuốc riêng tư trên máy chủ."),
			title=_("Không tìm thấy tệp"),
		)

	return resolved, ext


def _resolve_authorized_private_file(
	file_url: str,
	*,
	target_doctype: str | None = None,
	target_name: str | None = None,
	allowed_source_links: list[tuple[str, str]] | None = None,
):
	"""Resolve an authorized private File DocType record for ``file_url``."""
	private_files = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1},
		fields=[
			"name",
			"file_url",
			"file_name",
			"owner",
			"is_private",
			"attached_to_doctype",
			"attached_to_name",
			"creation",
		],
		order_by="creation desc",
	)
	if not private_files:
		if frappe.db.exists("File", {"file_url": file_url, "is_private": 0}):
			frappe.throw(
				_("Tệp đơn thuốc phải được đánh dấu riêng tư (is_private = 1)."),
				title=_("Từ chối tệp công khai"),
			)
		frappe.throw(
			_("Không tìm thấy bản ghi File riêng tư hợp lệ cho tệp đơn thuốc này."),
			title=_("Tệp không hợp lệ"),
		)

	user = frappe.session.user or "Guest"
	roles = set(frappe.get_roles(user))
	is_admin = user == "Administrator" or "System Manager" in roles

	allowed_targets: set[tuple[str, str]] = set()
	if target_doctype and target_name:
		allowed_targets.add((target_doctype, target_name))
	for dt, dn in allowed_source_links or []:
		if dt and dn:
			allowed_targets.add((dt, dn))

	existing_source_file = None
	if target_doctype and target_name and frappe.db.exists(target_doctype, target_name):
		meta = frappe.get_meta(target_doctype)
		if meta and meta.has_field("source_file"):
			existing_source_file = frappe.db.get_value(target_doctype, target_name, "source_file")

	# Prefer File rows already attached to the target or its allowed source, then owned by caller.
	def _rank(row):
		pair = (row.get("attached_to_doctype"), row.get("attached_to_name"))
		if pair in allowed_targets:
			return 0
		if existing_source_file and row.get("name") == existing_source_file:
			return 1
		if not pair[0] and not pair[1] and row.get("owner") == user:
			return 2
		if not pair[0] and not pair[1]:
			return 3
		return 4

	private_files.sort(key=_rank)

	foreign_attached = False
	unowned_unattached = False
	for frow in private_files:
		att_dt = frow.get("attached_to_doctype")
		att_dn = frow.get("attached_to_name")
		if att_dt and att_dn:
			if (att_dt, att_dn) in allowed_targets:
				if is_admin or frow.get("owner") == user or frappe.has_permission(att_dt, "read", att_dn):
					return frappe._dict(frow)
				foreign_attached = True
				continue
			foreign_attached = True
			continue

		# Unattached private File
		if is_admin or frow.get("owner") == user:
			return frappe._dict(frow)
		if (
			existing_source_file
			and frow.get("name") == existing_source_file
			and target_doctype
			and target_name
			and frappe.has_permission(target_doctype, "read", target_name)
		):
			return frappe._dict(frow)
		unowned_unattached = True

	if foreign_attached:
		frappe.throw(
			_("Tệp đơn thuốc riêng tư này thuộc chứng từ khác hoặc bạn không có quyền truy cập."),
			frappe.PermissionError,
		)
	if unowned_unattached:
		frappe.throw(
			_("Bạn không có quyền sử dụng tệp đơn thuốc riêng tư thuộc sở hữu người dùng khác."),
			frappe.PermissionError,
		)
	frappe.throw(
		_("Không có quyền truy cập tệp đơn thuốc riêng tư này."),
		frappe.PermissionError,
	)


def validate_and_read_private_prescription_file(
	file_url: str,
	*,
	target_doctype: str | None = None,
	target_name: str | None = None,
	allowed_source_links: list[tuple[str, str]] | None = None,
	settings: dict | None = None,
	read_bytes: bool = True,
):
	"""Enforce private File record, ownership, path confinement, pre-read size, and real MIME.

	Returns a dict containing file metadata (and ``bytes`` when ``read_bytes=True``).
	"""
	resolved_path, ext = safe_private_file_path(file_url)
	file_row = _resolve_authorized_private_file(
		file_url.strip(),
		target_doctype=target_doctype,
		target_name=target_name,
		allowed_source_links=allowed_source_links,
	)

	max_bytes = get_max_file_bytes(settings)
	max_mb_display = round(max_bytes / (1024 * 1024), 2)

	# Inspect actual size via stat BEFORE reading any bytes.
	stat_size = os.path.getsize(resolved_path)
	if stat_size <= 0:
		frappe.throw(_("Tệp đơn thuốc rỗng hoặc không có dữ liệu."), title=_("Tệp không hợp lệ"))
	if stat_size > max_bytes:
		frappe.throw(
			_("Tệp đơn thuốc vượt quá giới hạn dung lượng cho phép ({0} MB).").format(max_mb_display),
			title=_("Tệp vượt quá dung lượng"),
		)

	# Bounded read protects against TOCTOU / growing files (never unbounded f.read()).
	# Path is confined to sites/<site>/private/files by safe_private_file_path.
	with open(resolved_path, "rb") as handle:  # nosemgrep: frappe-security-file-traversal
		data = handle.read(max_bytes + 1)

	if not data:
		frappe.throw(_("Tệp đơn thuốc rỗng hoặc không thể đọc."), title=_("Tệp không hợp lệ"))
	if len(data) > max_bytes:
		frappe.throw(
			_("Tệp đơn thuốc vượt quá giới hạn dung lượng cho phép ({0} MB).").format(max_mb_display),
			title=_("Tệp vượt quá dung lượng"),
		)

	real_mime = detect_real_mime(data)
	if not real_mime:
		frappe.throw(
			_("Nội dung tệp không phải ảnh JPG, PNG hoặc tài liệu PDF hợp lệ."),
			title=_("MIME tệp không hợp lệ"),
		)

	if ext not in ALLOWED_MIME_TO_EXTS[real_mime]:
		frappe.throw(
			_("Phần mở rộng tệp ({0}) không khớp với định dạng nội dung thực tế ({1}).").format(
				ext, real_mime
			),
			title=_("Giả mạo định dạng tệp"),
		)

	sha256 = hashlib.sha256(data).hexdigest()
	return frappe._dict(
		{
			"file_name": file_row.name,
			"file_url": file_row.file_url,
			"file_owner": file_row.owner,
			"mime_type": real_mime,
			"file_size": len(data),
			"sha256": sha256,
			"bytes": data if read_bytes else None,
		}
	)


def bind_private_file_to_doc(file_docname: str | None, doctype: str, docname: str, fieldname: str) -> None:
	"""Bind an unattached private File to its owning Prescription Scan / Prescription record."""
	if not file_docname or not doctype or not docname:
		return
	existing = frappe.db.get_value(
		"File",
		file_docname,
		["attached_to_doctype", "attached_to_name", "is_private"],
		as_dict=True,
	)
	if not existing or not cint(existing.is_private):
		return
	if not existing.attached_to_doctype and not existing.attached_to_name:
		frappe.db.set_value(
			"File",
			file_docname,
			{
				"attached_to_doctype": doctype,
				"attached_to_name": docname,
				"attached_to_field": fieldname,
			},
			update_modified=False,
		)
