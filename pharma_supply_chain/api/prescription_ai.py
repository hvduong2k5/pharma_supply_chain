"""AI Prescription OCR, Catalog Matching, FEFO Batch Suggestion & Clinical Warnings."""

import base64
import datetime
import io
import json
import mimetypes
import os
import re
import time
from decimal import Decimal

import frappe
import requests
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.utils import cint, flt, getdate, today

from pharma_supply_chain.api.selling_guard import assert_prescription_allowed
from pharma_supply_chain.dispensing import QTY_TOLERANCE, _fmt_decimal, _stock_quantities_with_uom

# Fields read for every catalog row. Plain column names only — no SQL
# aliases inside API calls: `name` is mapped to `item_code` in Python
# (_normalize_item_row), so matching never depends on how a Frappe
# version spells an aliased select, and no multi-field filter dict is
# needed to decide whether a row may be sold (see _is_sellable_row).
_ITEM_FIELDS = [
	"name",
	"item_name",
	"stock_uom",
	"has_batch_no",
	"has_serial_no",
	"pharma_active_ingredient",
	"pharma_strength",
	"pharma_is_prescription_drug",
	"disabled",
	"is_stock_item",
]

# Upload whitelist for prescription images (AI-R7.2). Anything else is
# treated as "no usable image" (mock/manual path) instead of being sent
# to the AI provider.
_ALLOWED_IMAGE_MIME_TYPES = {
	"image/png",
	"image/jpeg",
	"image/jpg",
	"image/webp",
	"image/gif",
	"image/heic",
	"image/heif",
	"image/bmp",
}


def _row_value(row, key, default=None):
	"""Read a field from a dict row or an object row (AI-02)."""
	if row is None:
		return default
	if isinstance(row, dict):
		return row.get(key, default)
	return getattr(row, key, default)


def _normalize_item_row(row):
	"""Normalize a catalog row to one object shape (AI-02).

	``frappe.get_all``/``get_value`` rows and stubbed rows disagree about
	whether the code lives under ``item_code`` (aliased select) or ``name``,
	and about dict vs attribute access. Normalize once here so every
	caller can rely on ``row.item_code`` and the other fields.
	"""
	if not row:
		return None
	return frappe._dict(
		{
			"item_code": _row_value(row, "item_code") or _row_value(row, "name"),
			"item_name": _row_value(row, "item_name"),
			"stock_uom": _row_value(row, "stock_uom"),
			"has_batch_no": _row_value(row, "has_batch_no"),
			"has_serial_no": _row_value(row, "has_serial_no"),
			"pharma_active_ingredient": _row_value(row, "pharma_active_ingredient"),
			"pharma_strength": _row_value(row, "pharma_strength"),
			"pharma_is_prescription_drug": _row_value(row, "pharma_is_prescription_drug"),
			"disabled": _row_value(row, "disabled"),
			"is_stock_item": _row_value(row, "is_stock_item"),
		}
	)


def _is_sellable_row(row):
	"""Disabled items and non-stock items must never match (AI-02).

	A missing flag (e.g. a stubbed row in pure tests) counts as sellable —
	only an explicit ``disabled`` or ``is_stock_item = 0`` excludes a row.
	"""
	if not row:
		return False
	if _row_value(row, "disabled"):
		return False
	is_stock = _row_value(row, "is_stock_item")
	if is_stock is not None and not is_stock:
		return False
	return True


def _fetch_item_row(item_code):
	"""Fetch one Item row by code, normalized (AI-02).

	Plain scalar name lookup — the simplest ``get_value`` shape — so the
	result never depends on filter-dict or field-alias handling.
	"""
	if not (item_code or "").strip():
		return None
	row = frappe.db.get_value("Item", item_code, _ITEM_FIELDS, as_dict=True)
	return _normalize_item_row(row)


def _escape_like(term):
	"""Escape LIKE wildcards so a drug name is matched literally."""
	return (term or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_items(term, limit=5):
	"""Structured DB search for Items (AI-02).

	Replaces stuffing the whole catalog into the Gemini prompt: only the
	rows matching this drug name are fetched, at most ``limit`` of them,
	so prompt size and matching no longer depend on total catalog size.

	Three single-field LIKE queries (name / active ingredient / code),
	merged and de-duplicated in Python — no ``or_filters`` and no aliased
	selects, so the search does not depend on how a Frappe version
	combines OR filters or spells aliases.
	"""
	term = (term or "").strip()
	if not term:
		return []
	like = f"%{_escape_like(term)}%"
	found = {}
	for field in ("item_name", "pharma_active_ingredient", "name"):
		rows = frappe.get_all(
			"Item",
			filters={field: ["like", like]},
			fields=_ITEM_FIELDS,
			limit=limit,
			order_by="name",
		)
		for raw in rows or []:
			row = _normalize_item_row(raw)
			if row and row.item_code and _is_sellable_row(row):
				found.setdefault(row.item_code, row)
	return [found[code] for code in sorted(found)][:limit]


def _match_unique(term, limit=5):
	"""Return the single Item matching ``term``, else None (AI-02).

	Trust order: exact item code, then exact item name (deterministic even
	when other items contain the term, e.g. "TPR Amoxicillin 500mg"), then
	a unique LIKE search. Ambiguous or missing matches return None and are
	logged — never guess (AI-01 fail closed).
	"""
	term = (term or "").strip()
	if not term:
		return None
	exact_code = _fetch_item_row(term)
	if exact_code and _is_sellable_row(exact_code):
		return exact_code
	# OCR names often carry annotations, e.g. "Amoxicillin 500mg (ETC)".
	cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", term).strip() or term
	for candidate_term in dict.fromkeys((term, cleaned)):
		rows = frappe.get_all(
			"Item",
			filters={"item_name": candidate_term},
			fields=_ITEM_FIELDS,
			limit=2,
		)
		exact = [r for r in (_normalize_item_row(raw) for raw in rows or []) if _is_sellable_row(r)]
		if len(exact) == 1:
			return exact[0]
		if len(exact) > 1:
			frappe.logger("pharma_ai").info(
				f"Ambiguous drug name (exact item_name): {term} -> {len(exact)} items"
			)
			return None
	candidates = _search_items(cleaned, limit=limit)
	if len(candidates) == 1:
		return candidates[0]
	if candidates:
		frappe.logger("pharma_ai").info(f"Ambiguous drug name: {term} -> {len(candidates)} items")
	else:
		frappe.logger("pharma_ai").info(f"No catalog match for drug: {term}")
	return None


def _resolve_matched_item(entry):
	"""Resolve one OCR row to an Item code via DB search (AI-02).

	An explicit ``matched_item`` code is trusted only if that Item exists;
	otherwise the extracted drug name is matched uniquely. Returns "" when
	the drug cannot be matched unambiguously (AI-01 fail closed).
	"""
	code = (entry.get("matched_item") or "").strip()
	if code:
		row = _match_unique(code)
		if row:
			return row.item_code
	row = _match_unique(entry.get("extracted_drug_name") or "")
	return row.item_code if row else ""


def _valid_fefo_batches(item_code):
	"""Released, non-expired batches for an item, in FEFO order (earliest expiry first)."""
	batches = frappe.get_all(
		"Batch",
		filters={"item": item_code, "disabled": 0, "pharma_quality_status": "Released"},
		fields=["name", "expiry_date"],
	)
	today_date = getdate()
	valid_batches = [
		batch for batch in batches if not (batch.expiry_date and getdate(batch.expiry_date) < today_date)
	]
	valid_batches.sort(
		key=lambda b: (
			b.expiry_date is None,
			getdate(b.expiry_date) if b.expiry_date else datetime.date.max,
			b.name,
		)
	)
	return valid_batches


def _get_reserved_qty(item_code, warehouse):
	"""Quantity already reserved for other documents in a warehouse (not sellable)."""
	if not item_code or not warehouse:
		return 0.0

	has_batch = frappe.db.get_value("Item", item_code, "has_batch_no")
	if not has_batch:
		bin_row = frappe.db.get_value(
			"Bin",
			{"item_code": item_code, "warehouse": warehouse},
			["actual_qty", "reserved_qty"],
			as_dict=True,
		)
		return max(flt(bin_row.reserved_qty) if bin_row else 0.0, 0.0)

	total_reserved = 0.0
	for batch in _valid_fefo_batches(item_code):
		physical = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=True,
			)
		)
		available = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=False,
			)
		)
		total_reserved += max(physical - available, 0.0)
	return total_reserved


def _find_fefo_batch(item_code, warehouse):
	if not item_code or not warehouse:
		return 0.0, None, None

	has_batch = frappe.db.get_value("Item", item_code, "has_batch_no")
	if not has_batch:
		# Non-batch items: sellable qty is physical stock minus reserved stock (#6).
		bin_row = frappe.db.get_value(
			"Bin",
			{"item_code": item_code, "warehouse": warehouse},
			["actual_qty", "reserved_qty"],
			as_dict=True,
		)
		actual = flt(bin_row.actual_qty) if bin_row else 0.0
		reserved = flt(bin_row.reserved_qty) if bin_row else 0.0
		return max(actual - reserved, 0.0), None, None

	valid_batches = _valid_fefo_batches(item_code)

	total_qty = 0.0
	suggested_batch = None
	suggested_expiry = None
	for batch in valid_batches:
		qty = flt(
			get_batch_qty(
				batch_no=batch.name,
				item_code=item_code,
				warehouse=warehouse,
				for_stock_levels=True,
				ignore_reserved_stock=False,
			)
		)
		if qty > 0:
			total_qty += qty
			if suggested_batch is None:
				suggested_batch = batch.name
				suggested_expiry = batch.expiry_date

	return total_qty, suggested_batch, suggested_expiry


def _parse_serial_list(serial_text: str | None) -> list[str]:
	if not serial_text:
		return []
	parts = []
	for line in str(serial_text).replace(",", "\n").splitlines():
		token = line.strip()
		if token and token not in parts:
			parts.append(token)
	return parts


def _validate_serial_qty(item_code: str, qty) -> int:
	qty_val = flt(qty)
	if qty_val <= 0 or qty_val != int(qty_val):
		frappe.throw(
			_(
				"Mặt hàng quản lý Serial {0} chỉ chấp nhận số lượng nguyên dương (không được nhập {1})."
			).format(item_code, qty_val),
			title=_("Số lượng Serial không hợp lệ"),
		)
	return int(qty_val)


def _count_available_serials(item_code: str, warehouse: str, batch_no: str | None = None) -> int:
	if not item_code or not warehouse:
		return 0
	filters = {"item_code": item_code, "warehouse": warehouse, "status": "Active"}
	if batch_no:
		filters["batch_no"] = batch_no
	return cint(frappe.db.count("Serial No", filters))


def _find_available_serials(
	item_code: str, warehouse: str, qty: int | float, batch_no: str | None = None
) -> list[str]:
	if not item_code or not warehouse:
		return []
	filters = {"item_code": item_code, "warehouse": warehouse, "status": "Active"}
	if batch_no:
		filters["batch_no"] = batch_no
	limit = max(cint(qty), 1)
	return frappe.get_all(
		"Serial No",
		filters=filters,
		pluck="name",
		order_by="creation asc",
		limit=limit,
	)


def _attach_batch_and_serial(
	item_entry: dict,
	item_code: str,
	qty,
	sales_warehouse: str,
	suggested_batch: str | None = None,
	saved_serial_no: str | None = None,
):
	item_flags = (
		frappe.db.get_value("Item", item_code, ["has_batch_no", "has_serial_no"], as_dict=True)
		or frappe._dict()
	)
	has_batch = cint(item_flags.get("has_batch_no"))
	has_serial = cint(item_flags.get("has_serial_no"))

	if has_batch and not suggested_batch:
		_avail, suggested_batch, _exp = _find_fefo_batch(item_code, sales_warehouse)

	if has_serial:
		needed = _validate_serial_qty(item_code, qty)
		serials = _parse_serial_list(saved_serial_no)
		if not serials:
			serials = _find_available_serials(
				item_code,
				sales_warehouse,
				needed,
				batch_no=suggested_batch if has_batch else None,
			)
		if len(serials) < needed:
			frappe.throw(
				_("Mặt hàng {0} không đủ Serial khả dụng tại kho {1} (cần {2}, hiện có {3}).").format(
					item_code, sales_warehouse, needed, len(serials)
				),
				title=_("Thiếu số Serial"),
			)
		if len(serials) > needed:
			frappe.throw(
				_(
					"Mặt hàng {0} có {1} số Serial nhưng số lượng bán là {2}. Vui lòng nhập đúng {2} serial."
				).format(item_code, len(serials), needed),
				title=_("Số lượng Serial không khớp"),
			)
		active_rows = frappe.get_all(
			"Serial No",
			filters={
				"name": ["in", serials],
				"item_code": item_code,
				"warehouse": sales_warehouse,
				"status": "Active",
			},
			fields=["name", "batch_no"],
		)
		active_map = {r.name: r.batch_no for r in active_rows}
		invalid = [s for s in serials if s not in active_map]
		if invalid:
			frappe.throw(
				_("Serial không khả dụng tại kho {0} cho {1}: {2}").format(
					sales_warehouse, item_code, ", ".join(invalid)
				),
				title=_("Serial không hợp lệ"),
			)
		if has_batch:
			if suggested_batch:
				mismatched_batch = [
					s for s in serials if active_map.get(s) and active_map.get(s) != suggested_batch
				]
				if mismatched_batch:
					frappe.throw(
						_("Serial {0} không thuộc lô {1} đã chọn.").format(
							", ".join(mismatched_batch), suggested_batch
						),
						title=_("Serial lệch lô"),
					)
			elif active_map.get(serials[0]):
				suggested_batch = active_map.get(serials[0])

		item_entry["serial_no"] = "\n".join(serials)
		item_entry["use_serial_batch_fields"] = 1

	if has_batch and suggested_batch:
		item_entry["batch_no"] = suggested_batch
		item_entry["use_serial_batch_fields"] = 1


def _safe_site_file_path(base_dir, relative_path):
	"""Resolve a path and refuse anything escaping base_dir."""
	base = os.path.realpath(base_dir)
	path = os.path.realpath(os.path.join(base, relative_path))
	if path != base and not path.startswith(base + os.sep):
		return None
	return path


def _load_image_bytes(file_url):
	if not file_url:
		return None, None
	if file_url.startswith("/private/files/"):
		path = _safe_site_file_path(
			frappe.get_site_path("private", "files"), file_url[len("/private/files/") :]
		)
	elif file_url.startswith("/files/"):
		path = _safe_site_file_path(frappe.get_site_path("public", "files"), file_url[len("/files/") :])
	else:
		return None, None

	if not path or not os.path.isfile(path):
		return None, None
	# The path is confined to the site files directory by _safe_site_file_path.
	with open(path, "rb") as f:  # nosemgrep: frappe-security-file-traversal
		data = f.read()
	mime_type = mimetypes.guess_type(path)[0]
	if mime_type not in _ALLOWED_IMAGE_MIME_TYPES:
		return None, None
	return data, mime_type


def _strip_json_fences(text):
	text = (text or "").strip()
	if text.startswith("```"):
		lines = text.splitlines()
		if lines and lines[0].startswith("```"):
			lines = lines[1:]
		if lines and lines[-1].strip() == "```":
			lines = lines[:-1]
		text = "\n".join(lines).strip()
	return text


def _call_gemini_vision(api_key, image_bytes, mime_type, settings=None):
	"""Call Gemini Vision for OCR only (AI-02, AI-08).

	The prompt asks for raw text + raw drug rows only — it never receives
	the item catalog, so prompt size no longer depends on catalog size and
	matching is done server-side afterwards via :func:`_match_unique`.
	Transient 429/5xx errors and network errors are retried with
	exponential backoff; other failures raise immediately.
	"""
	settings = settings or _get_gemini_settings()
	prompt = (
		"Bạn là trợ lý dược sĩ lâm sàng. Hãy đọc ảnh đơn thuốc đính kèm và trích xuất văn bản gốc "
		"cùng danh sách thuốc thô (tên thuốc, số lượng, hướng dẫn dùng, cảnh báo tương tác).\n"
		"Chỉ trả về JSON theo schema, KHÔNG tự khớp mã thuốc với danh mục — việc khớp mã do hệ thống thực hiện sau.\n"
		"Trả về DUY NHẤT JSON hợp lệ theo schema:\n"
		'{"raw_text": "...", "items": [{"extracted_drug_name": "...", "dosage_instruction": "...", '
		'"qty": 10}], "interaction_warnings": ["..."]}'
	)
	payload = {
		"contents": [
			{
				"parts": [
					{"text": prompt},
					{
						"inline_data": {
							"mime_type": mime_type,
							"data": base64.b64encode(image_bytes).decode("ascii"),
						}
					},
				]
			}
		],
		"generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
	}
	model = settings.get("model") or "gemini-2.5-flash"
	timeout = settings.get("timeout_seconds") or 25
	max_attempts = max(1, int(settings.get("max_retries") or 3))
	url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
	last_exc = None
	for attempt in range(max_attempts):
		try:
			resp = requests.post(url, json=payload, timeout=timeout)
		except requests.RequestException as exc:
			last_exc = exc
			if attempt < max_attempts - 1:
				time.sleep(2**attempt)
				continue
			raise
		if resp.status_code in (429, 500, 502, 503):
			last_exc = requests.HTTPError(f"Gemini API returned HTTP {resp.status_code}")
			if attempt < max_attempts - 1:
				time.sleep(2**attempt)
				continue
			raise last_exc
		resp.raise_for_status()
		break
	body = resp.json()
	candidates = body.get("candidates") or []
	if not candidates:
		raise ValueError("Empty Gemini candidates")
	parts = candidates[0].get("content", {}).get("parts", [])
	raw_content = "".join(p.get("text", "") for p in parts)
	return json.loads(_strip_json_fences(raw_content))


def _mock_scan_result():
	"""Demo OCR output for the no-API-key path (AI-02).

	Returns raw rows only — ``matched_item`` is always blank here; matching
	is done afterwards by :func:`_resolve_matched_item` against the DB, so
	a demo catalog can never silently assign the wrong drug (AI-01).
	"""
	items = [
		{
			"extracted_drug_name": "Paracetamol 500mg",
			"dosage_instruction": "Uống 1 viên/lần x 2 lần/ngày khi sốt >= 38.5°C",
			"qty": 20,
			"matched_item": "",
		},
		{
			"extracted_drug_name": "Ibuprofen 400mg",
			"dosage_instruction": "Uống 1 viên/lần sau ăn khi đau nhiều (tối đa 3 viên/ngày)",
			"qty": 10,
			"matched_item": "",
		},
		{
			"extracted_drug_name": "Amoxicillin 500mg (ETC)",
			"dosage_instruction": "Uống 1 viên/lần x 2 lần/ngày, dùng đủ liệu trình",
			"qty": 20,
			"matched_item": "",
		},
	]
	raw_text = (
		"ĐƠN THUỐC ĐIỆN TỬ (OCR)\n"
		"1. Paracetamol 500mg — SL: 20 Viên — Uống 1 viên x 2 lần/ngày khi sốt.\n"
		"2. Ibuprofen 400mg — SL: 10 Viên — Uống 1 viên sau ăn khi đau.\n"
		"3. Amoxicillin 500mg — SL: 20 Viên — Uống 1 viên x 2 lần/ngày sau ăn."
	)
	warnings = [
		"Lưu ý phối hợp giảm đau/hạ sốt (Paracetamol + NSAID Ibuprofen): kiểm tra tổng liều Paracetamol trong ngày, uống Ibuprofen sau ăn và thận trọng ở bệnh nhân loét dạ dày hoặc suy thận.",
		"Phát hiện thuốc kê đơn (ETC): Amoxicillin 500mg — bắt buộc kiểm tra đơn hợp lệ và xác nhận của Dược sĩ trước khi xuất bán.",
	]
	return {"raw_text": raw_text, "items": items, "interaction_warnings": warnings}


def _format_warning_html(warnings, etc_items):
	notes = list(warnings or [])
	if etc_items:
		etc_note = _(
			"Thuốc kê đơn (ETC) trong đơn: {0} — yêu cầu Dược sĩ xác nhận trước khi lập hóa đơn."
		).format(", ".join(sorted(set(etc_items))))
		if etc_note not in notes:
			notes.append(etc_note)
	if not notes:
		return (
			'<div style="padding:10px 12px;border-left:4px solid #16a34a;background:#f0fdf4;color:#166534;">'
			"<strong>Đánh giá lâm sàng AI:</strong> Không ghi nhận cảnh báo tương tác nghiêm trọng."
			"</div>"
		)
	items_html = "".join(f"<li>{frappe.utils.escape_html(str(w))}</li>" for w in notes)
	return (
		'<div style="padding:10px 12px;border-left:4px solid #dc2626;background:#fef2f2;color:#991b1b;">'
		"<strong>⚠️ Cảnh báo Tương tác & Kê đơn (AI):</strong>"
		f"<ul style='margin:6px 0 0 18px;'>{items_html}</ul>"
		"</div>"
	)


def _ai_scan_enabled():
	"""AI kill switch (AI-R7.3): Pharmacy Settings.enable_ai_scan.

	Frappe casts a missing Singles row for a Check field to 0, even when
	the meta default is 1 — so "no stored row" (site not seeded/migrated
	yet; see ``setup_pharma_defaults``) means enabled, while an explicit
	stored 0 stops new scans and manual pharmacist entry keeps working.
	"""
	if not frappe.db.exists("DocType", "Pharmacy Settings"):
		return True
	# tabSingles has no `creation` column, so query it directly.
	rows = frappe.db.sql(
		"SELECT value FROM tabSingles WHERE doctype=%s AND field=%s LIMIT 1",
		("Pharmacy Settings", "enable_ai_scan"),
	)
	if not rows:
		return True
	return cint(rows[0][0]) == 1


def _get_gemini_settings():
	"""Gemini settings from site config, then env, then defaults (AI-08).

	Keys are never logged. ``gemini_api_key`` itself is intentionally not
	returned here — it is read separately from site config / env only.
	"""
	conf = {}
	try:
		conf = frappe.conf or {}
	except Exception:
		conf = {}

	def _get(conf_key, env_key, default, cast):
		value = None
		try:
			value = conf.get(conf_key)
		except Exception:
			value = None
		if value in (None, ""):
			value = os.environ.get(env_key)
		if value in (None, ""):
			return default
		try:
			return cast(value)
		except (TypeError, ValueError):
			return default

	return {
		"model": _get("gemini_model", "GEMINI_MODEL", "gemini-2.5-flash", str),
		"timeout_seconds": _get("gemini_timeout_seconds", "GEMINI_TIMEOUT_SECONDS", 25, int),
		"max_image_mb": _get("gemini_max_image_mb", "GEMINI_MAX_IMAGE_MB", 5, float),
		"max_retries": _get("gemini_max_retries", "GEMINI_MAX_RETRIES", 3, int),
		"scans_per_hour": _get("gemini_scans_per_hour", "GEMINI_SCANS_PER_HOUR", 30, int),
		# Operator-entered estimate (USD per Gemini scan) for the
		# observability dashboard (AI-R7.2); 0 = not configured.
		"cost_per_scan_usd": _get("gemini_cost_per_scan_usd", "GEMINI_COST_PER_SCAN_USD", 0.0, float),
	}


def _validate_image_size(image_bytes, settings):
	"""Reject oversized prescription images before any upload (AI-08)."""
	limit_mb = float(settings.get("max_image_mb") or 5)
	if image_bytes and len(image_bytes) > limit_mb * 1024 * 1024:
		raise ValueError(_("Ảnh đơn thuốc vượt quá giới hạn {0} MB.").format(limit_mb))


def _maybe_compress_image(image_bytes, mime_type):
	"""Downscale large prescription images before sending them to Gemini (AI-08).

	Best effort: any failure (not a real image, Pillow missing, unsupported
	mode) returns the original bytes unchanged instead of failing the scan.
	"""
	try:
		from PIL import Image

		with io.BytesIO(image_bytes) as buf:
			img = Image.open(buf)
			if max(img.size) <= 1600:
				return image_bytes, mime_type
			img.thumbnail((1600, 1600))
			out = io.BytesIO()
			is_jpeg = (mime_type or "").lower() in ("image/jpeg", "image/jpg")
			img.save(out, format="JPEG" if is_jpeg else "PNG")
			return out.getvalue(), "image/jpeg" if is_jpeg else "image/png"
	except Exception:
		return image_bytes, mime_type


def _check_scan_rate_limit():
	"""Per-user Gemini scan quota, best effort (AI-08).

	Counts live-AI scans per hour in the cache. A cache failure never
	blocks a scan — the limiter is skipped and the incident is logged.
	"""
	settings = _get_gemini_settings()
	limit = int(settings.get("scans_per_hour") or 30)
	key = f"gemini_scan_count:{frappe.session.user}"
	try:
		cache = frappe.cache()
		count = cache.get_value(key)
		count = int(count) if count is not None else 0
		if count >= limit:
			frappe.throw(_("Đã vượt quá giới hạn quét AI ({0} lần/giờ). Vui lòng thử lại sau.").format(limit))
		cache.set_value(key, count + 1, expires_in_sec=3600)
	except frappe.ValidationError:
		raise
	except Exception as exc:
		frappe.logger("pharma_ai").warning(f"Rate-limit check skipped (cache unavailable): {exc}")


def _mark_scan_failed(doc, exc):
	"""Record a failed live-AI scan visibly instead of swallowing it (AI-08)."""
	doc.scan_status = "Failed"
	doc.ai_scan_error = str(exc)[:1000]
	doc.ai_mode = "Gemini Failed"
	doc.save()
	frappe.log_error(message=str(exc), title="Gemini Prescription Scan Failed")


@frappe.whitelist(methods=["POST"])
def scan_prescription(docname: str):
	"""Start an AI prescription scan (AI-08).

	POST-only: the scan mutates state (sets ``Processing`` and enqueues a
	background job), which must not be reachable via GET — GET requests
	skip CSRF checks and their DB changes are rolled back, but the
	enqueued job would escape that rollback.

	Returns immediately (<1s). When live Gemini is needed (API key + image),
	the scan runs in a background job and the doc is left in ``Processing``
	— the UI polls until it becomes ``Scanned`` or ``Failed``. The mock
	path (no API key or no image) is fast and still runs synchronously,
	so existing callers and tests keep working.
	"""
	doc = frappe.get_doc("Prescription Scan", docname)
	doc.check_permission("write")

	if not _ai_scan_enabled():
		frappe.throw(
			_("Tính năng quét đơn AI đang tắt trong Pharmacy Settings. Hãy bật lại để quét đơn mới.")
		)

	settings = _get_gemini_settings()
	api_key = frappe.conf.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY")
	image_bytes, _mime_type = _load_image_bytes(doc.prescription_image)

	if api_key and image_bytes:
		# Fail fast, before enqueueing: oversized image / quota errors
		# must surface immediately instead of failing silently later.
		_validate_image_size(image_bytes, settings)
		_check_scan_rate_limit()
		doc.scan_status = "Processing"
		doc.ai_scan_error = ""
		doc.save()
		try:
			frappe.enqueue(
				"pharma_supply_chain.api.prescription_ai._run_scan",
				queue="long",
				timeout=180,
				docname=docname,
			)
		except Exception as exc:
			# Queue unavailable: run inline so the scan still completes.
			frappe.logger("pharma_ai").warning(f"Enqueue failed, running scan inline: {exc}")
			return _run_scan(docname)
		return {"name": doc.name, "ai_mode": "", "items_count": 0, "scan_status": "Processing"}

	return _run_scan(docname)


def _run_scan(docname: str):
	"""Do the actual scan work: OCR (Gemini or mock) + DB matching (AI-02, AI-08).

	Runs in a background job for live Gemini, or synchronously for the mock
	path. A live-AI failure marks the scan ``Failed`` with a visible error
	instead of silently falling back to mock data.
	"""
	doc = frappe.get_doc("Prescription Scan", docname)
	started_at = time.time()
	sales_warehouse = (
		frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
		if frappe.db.exists("DocType", "Pharmacy Settings")
		else None
	)

	settings = _get_gemini_settings()
	api_key = frappe.conf.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY")
	image_bytes, mime_type = _load_image_bytes(doc.prescription_image)

	ai_mode = "Mock Fallback"
	result = None
	if api_key and image_bytes:
		try:
			_validate_image_size(image_bytes, settings)
			image_bytes, mime_type = _maybe_compress_image(image_bytes, mime_type)
			result = _call_gemini_vision(api_key, image_bytes, mime_type, settings)
			ai_mode = f"Gemini Live ({settings.get('model') or 'gemini-2.5-flash'})"
		except Exception as exc:
			doc.ai_latency_ms = int((time.time() - started_at) * 1000)
			_mark_scan_failed(doc, exc)
			return {
				"name": doc.name,
				"ai_mode": doc.ai_mode,
				"items_count": 0,
				"scan_status": "Failed",
				"ai_scan_error": doc.ai_scan_error,
			}

	if not result:
		result = _mock_scan_result()
		ai_mode = "Mock Fallback"

	doc.set("items", [])
	etc_items = []
	unmatched_names = []
	short_serial_warnings = []
	for entry in result.get("items") or []:
		matched_code = _resolve_matched_item(entry)
		if not matched_code:
			# AI-01: keep the row so the pharmacist can match it by hand,
			# but flag it instead of silently invoicing a wrong item.
			unmatched_names.append(entry.get("extracted_drug_name") or _("Unknown Drug"))
		# Item meta via one normalized row lookup (AI-02): plain `name`
		# lookup, so stock_uom / ETC flag never depend on row shape.
		item_meta = _fetch_item_row(matched_code) if matched_code else None

		entry_qty = flt(entry.get("qty")) or 1
		avail_qty, suggested_batch, batch_expiry = (0.0, None, None)
		reserved_qty = 0.0
		is_etc = 0
		uom = None
		serial_no_str = ""
		if item_meta:
			uom = getattr(item_meta, "stock_uom", None)
			is_etc = int(bool(getattr(item_meta, "pharma_is_prescription_drug", 0)))
			has_batch = cint(getattr(item_meta, "has_batch_no", 0))
			has_serial = cint(getattr(item_meta, "has_serial_no", 0))
			if is_etc:
				etc_items.append(f"{matched_code} ({item_meta.item_name})")
			if sales_warehouse:
				avail_qty, suggested_batch, batch_expiry = _find_fefo_batch(matched_code, sales_warehouse)
				reserved_qty = _get_reserved_qty(matched_code, sales_warehouse)
				if has_serial:
					needed_serials = max(cint(entry_qty), 1)
					batch_filter = suggested_batch if has_batch else None
					serials = _find_available_serials(
						matched_code, sales_warehouse, needed_serials, batch_no=batch_filter
					)
					serial_no_str = "\n".join(serials)
					if not has_batch:
						avail_qty = float(_count_available_serials(matched_code, sales_warehouse))
					if len(serials) < needed_serials:
						short_serial_warnings.append(
							_(
								"Mặt hàng {0} không đủ serial khả dụng tại kho bán (cần {1}, hiện có {2})."
							).format(matched_code, needed_serials, len(serials))
						)

		doc.append(
			"items",
			{
				"extracted_drug_name": entry.get("extracted_drug_name") or _("Unknown Drug"),
				"dosage_instruction": entry.get("dosage_instruction") or "",
				"qty": entry_qty,
				"matched_item": matched_code or None,
				"uom": uom,
				"available_qty": avail_qty,
				"reserved_qty": reserved_qty,
				"suggested_batch": suggested_batch,
				"batch_expiry": batch_expiry,
				"serial_no": serial_no_str,
				"is_prescription_drug": is_etc,
			},
		)

	doc.ai_mode = ai_mode
	doc.ai_latency_ms = int((time.time() - started_at) * 1000)
	doc.raw_ocr_text = result.get("raw_text") or ""
	warnings = list(result.get("interaction_warnings") or [])
	if unmatched_names:
		warnings.append(
			_("Không khớp được mã thuốc — dược sĩ chọn tay: {0}").format(", ".join(unmatched_names))
		)
	warnings.extend(short_serial_warnings)
	doc.ai_interaction_warning = _format_warning_html(warnings, etc_items)
	doc.scan_status = "Scanned"
	doc.save()

	return {
		"name": doc.name,
		"ai_mode": doc.ai_mode,
		"items_count": len(doc.items),
		"scan_status": doc.scan_status,
	}


def _create_prescription_record(scan_doc):
	if scan_doc.prescription and frappe.db.exists("Prescription", scan_doc.prescription):
		return scan_doc.prescription

	rx_items = []
	for row in scan_doc.items:
		if not row.matched_item:
			continue
		uom = row.uom or frappe.db.get_value("Item", row.matched_item, "stock_uom")
		rx_items.append(
			{
				"item_code": row.matched_item,
				"prescribed_qty": flt(row.qty) or 1,
				"uom": uom,
				"instructions": row.dosage_instruction or "",
			}
		)
	if not rx_items:
		frappe.throw(_("At least one matched Item is required to create a Prescription."))

	attachment = None
	if scan_doc.prescription_image and scan_doc.prescription_image.startswith("/private/files/"):
		if frappe.db.exists("File", {"file_url": scan_doc.prescription_image, "is_private": 1}):
			attachment = scan_doc.prescription_image

	can_verify = bool({"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()))
	rx = frappe.get_doc(
		{
			"doctype": "Prescription",
			"naming_series": "RX-.YYYY.-.#####",
			"patient_name": scan_doc.patient_name,
			"prescription_date": today(),
			"attachment": attachment,
			"status": "Verified" if can_verify else "Pending Verification",
			"items": rx_items,
		}
	)
	rx.insert()
	scan_doc.prescription = rx.name
	scan_doc.save()
	return rx.name


@frappe.whitelist()
def create_prescription_from_scan(docname: str):
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được tạo Đơn thuốc từ phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.verified_by_pharmacist:
		frappe.throw(_("Pharmacist must verify the scanned result before creating a Prescription."))
	rx_name = _create_prescription_record(scan_doc)
	return {"prescription": rx_name}


def _diff_prescription_vs_scan(rx_items, scan_items) -> list[str]:
	"""Compare Prescription items against matched Prescription Scan items in stock UOM."""
	rx_totals, rx_uoms = _stock_quantities_with_uom(rx_items, "prescribed_qty")
	normalized_scan = [
		frappe._dict(
			{
				"item_code": r.get("matched_item"),
				"qty": flt(r.get("qty")) or 1,
				"uom": r.get("uom"),
			}
		)
		for r in (scan_items or [])
		if r.get("matched_item")
	]
	scan_totals, scan_uoms = _stock_quantities_with_uom(normalized_scan, "qty")
	diffs = []
	for item_code in sorted(set(rx_totals) | set(scan_totals)):
		rx_qty = rx_totals.get(item_code, Decimal("0"))
		scan_qty = scan_totals.get(item_code, Decimal("0"))
		if abs(rx_qty - scan_qty) <= QTY_TOLERANCE:
			continue
		uom = rx_uoms.get(item_code) or scan_uoms.get(item_code) or ""
		unit = f" {uom}" if uom else ""
		diffs.append(
			_("{0} (đơn {1}{2} vs phiên quét {3}{2})").format(
				item_code, _fmt_decimal(rx_qty), unit, _fmt_decimal(scan_qty)
			)
		)
	return diffs


@frappe.whitelist()
def create_sales_invoice_from_scan(docname: str):
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được tạo Hóa đơn bán từ phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.verified_by_pharmacist:
		frappe.throw(_("Pharmacist verification is required before creating a Sales Invoice."))
	if scan_doc.sales_invoice and frappe.db.exists("Sales Invoice", scan_doc.sales_invoice):
		inv_docstatus = cint(frappe.db.get_value("Sales Invoice", scan_doc.sales_invoice, "docstatus"))
		return {
			"sales_invoice": scan_doc.sales_invoice,
			"prescription": scan_doc.prescription,
			"docstatus": inv_docstatus,
			"scan_status": scan_doc.scan_status,
		}

	sales_warehouse = frappe.db.get_single_value("Pharmacy Settings", "sales_warehouse")
	if not sales_warehouse:
		frappe.throw(_("Configure Pharmacy Settings first."))

	matched_rows = [row for row in scan_doc.items if row.matched_item]
	has_rx = bool(scan_doc.prescription and frappe.db.exists("Prescription", scan_doc.prescription))
	if not has_rx:
		if not matched_rows:
			frappe.throw(_("No matched items found in Prescription Scan."))

		# AI-01 (fail closed): never invoice a scan that still has unmatched rows —
		# the pharmacist must match or remove those rows first.
		unmatched_rows = [row for row in scan_doc.items if not row.matched_item]
		if unmatched_rows:
			names = ", ".join(row.extracted_drug_name or _("Unknown Drug") for row in unmatched_rows)
			frappe.throw(_("Còn dòng thuốc chưa khớp mã hệ thống, không thể tạo hóa đơn: {0}").format(names))

		has_etc = any(row.is_prescription_drug for row in matched_rows)
		if has_etc:
			_create_prescription_record(scan_doc)
			has_rx = True

	company = frappe.db.get_value("Warehouse", sales_warehouse, "company")
	company_currency = frappe.db.get_value("Company", company, "default_currency") or "VND"
	customer = (scan_doc.customer or "").strip()
	if not customer:
		frappe.throw(_("Vui lòng chọn Khách hàng."))
	if not frappe.db.exists("Customer", {"name": customer, "disabled": 0}):
		frappe.throw(_("Khách hàng {0} không tồn tại hoặc đã bị vô hiệu hóa.").format(customer))

	selling_pl = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
	if not frappe.db.exists("Price List", selling_pl):
		selling_pl = None

	inv = frappe.new_doc("Sales Invoice")
	inv.company = company
	inv.customer = customer
	inv.currency = company_currency
	inv.conversion_rate = 1
	if selling_pl:
		inv.selling_price_list = selling_pl
		inv.price_list_currency = (
			frappe.db.get_value("Price List", selling_pl, "currency") or company_currency
		)
		inv.plc_conversion_rate = 1
	inv.posting_date = today()
	inv.due_date = today()
	inv.update_stock = 1
	inv.set_warehouse = sales_warehouse

	serial_by_item = {row.matched_item: row.serial_no for row in matched_rows if row.get("serial_no")}
	if has_rx:
		rx = frappe.get_doc("Prescription", scan_doc.prescription)
		if rx.status == "Verified":
			inv.pharma_prescription = scan_doc.prescription
		diff = _diff_prescription_vs_scan(rx.items, matched_rows)
		if diff:
			frappe.msgprint(
				_(
					"Đơn thuốc {0} và phiên quét đang khác nhau ở: {1}. Hóa đơn sẽ dùng số liệu của đơn thuốc."
				).format(rx.name, "; ".join(diff)),
				indicator="orange",
				alert=True,
			)
		batch_by_item = {row.matched_item: row.suggested_batch for row in matched_rows if row.suggested_batch}
		for row in rx.items:
			uom = row.uom or frappe.db.get_value("Item", row.item_code, "stock_uom")
			item_entry = {
				"item_code": row.item_code,
				"qty": flt(row.prescribed_qty) or 1,
				"uom": uom,
				"warehouse": sales_warehouse,
			}
			_attach_batch_and_serial(
				item_entry,
				row.item_code,
				item_entry["qty"],
				sales_warehouse,
				suggested_batch=batch_by_item.get(row.item_code),
				saved_serial_no=serial_by_item.get(row.item_code),
			)
			inv.append("items", item_entry)
	else:
		for row in matched_rows:
			uom = row.uom or frappe.db.get_value("Item", row.matched_item, "stock_uom")
			item_entry = {
				"item_code": row.matched_item,
				"qty": flt(row.qty) or 1,
				"uom": uom,
				"warehouse": sales_warehouse,
			}
			_attach_batch_and_serial(
				item_entry,
				row.matched_item,
				item_entry["qty"],
				sales_warehouse,
				suggested_batch=row.suggested_batch,
				saved_serial_no=row.get("serial_no"),
			)
			inv.append("items", item_entry)

	assert_prescription_allowed(inv.items, scan_doc.prescription)
	inv.insert()
	if cint(frappe.db.get_single_value("Pharmacy Settings", "auto_submit_scan_invoice")):
		inv.submit()
	scan_doc.sales_invoice = inv.name
	scan_doc.scan_status = "Invoiced" if inv.docstatus == 1 else "Invoice Draft"
	scan_doc.save()
	return {
		"sales_invoice": inv.name,
		"prescription": scan_doc.prescription,
		"docstatus": inv.docstatus,
		"scan_status": scan_doc.scan_status,
	}


@frappe.whitelist()
def unlink_scan_draft_invoice(docname: str):
	"""Unlink a draft Sales Invoice from Prescription Scan and revert scan_status to Scanned."""
	scan_doc = frappe.get_doc("Prescription Scan", docname)
	scan_doc.check_permission("write")
	if not {"System Manager", "Pharma Pharmacist"}.intersection(frappe.get_roles()):
		frappe.throw(
			_("Chỉ Dược sĩ (Pharma Pharmacist) mới được hủy liên kết hóa đơn nháp trên phiên quét AI."),
			frappe.PermissionError,
		)
	if not scan_doc.sales_invoice:
		return {
			"name": scan_doc.name,
			"scan_status": scan_doc.scan_status,
			"sales_invoice": None,
		}
	if frappe.db.exists("Sales Invoice", scan_doc.sales_invoice):
		inv_docstatus = cint(frappe.db.get_value("Sales Invoice", scan_doc.sales_invoice, "docstatus"))
		if inv_docstatus == 1:
			frappe.throw(
				_("Hóa đơn {0} đã Submit; vui lòng hủy hóa đơn trước khi hủy liên kết.").format(
					scan_doc.sales_invoice
				)
			)
	scan_doc.sales_invoice = None
	scan_doc.scan_status = "Scanned"
	scan_doc.save()
	return {
		"name": scan_doc.name,
		"scan_status": scan_doc.scan_status,
		"sales_invoice": None,
	}
