"""Shared guards for ETC prescriptions, scan readiness, and verified evidence (#54).

Every sale path (Desk Sales Invoice, POS Invoice, Portal Sales Invoice, POS Checkout,
Prescription Scan -> Prescription / Invoice) routes through these helpers so that:
- ETC items can never be sold without a Verified, unused Prescription backed by a valid
  private attachment, patient consent, and pharmacist verification.
- Any linked Prescription Scan must also have valid private evidence, consent,
  pharmacist verification, and zero unresolved drug rows.
"""

import frappe
from frappe import _
from frappe.utils import cint

from pharma_supply_chain.intake import (
	validate_and_read_private_prescription_file,
	validate_consent,
)


def get_etc_items(items):
	"""Return sorted unique ETC item codes from cart rows or document rows."""
	etc_items = set()
	for row in items or []:
		item_code = (row.get("item_code") or "").strip()
		if not item_code:
			continue
		if frappe.get_cached_value("Item", item_code, "pharma_is_prescription_drug"):
			etc_items.add(item_code)
	return sorted(etc_items)


def assert_scan_ready_for_dispense(scan_doc, *, require_verified: bool = True):
	"""Validate a Prescription Scan before creating a Prescription or Invoice (#53, #54).

	Ensures:
	1. Explicit patient consent is recorded.
	2. Private prescription attachment exists, is authorized, confined, size-checked, and real-MIME valid.
	3. Pharmacist verification is recorded (when ``require_verified=True``).
	4. Zero unresolved drug rows exist — every row is either Matched to a sellable Item or explicitly
	   Skipped with a non-empty reason — and at least one Matched row exists.

	Returns ``(matched_rows, skipped_rows)``.
	"""
	if isinstance(scan_doc, str):
		scan_doc = frappe.get_doc("Prescription Scan", scan_doc)

	validate_consent(scan_doc.get("consent_given"))

	allowed_links = [("Prescription", scan_doc.prescription)] if scan_doc.get("prescription") else None
	validate_and_read_private_prescription_file(
		scan_doc.get("prescription_image"),
		target_doctype="Prescription Scan",
		target_name=scan_doc.name if not scan_doc.is_new() else None,
		allowed_source_links=allowed_links,
		read_bytes=False,
	)

	if require_verified:
		if (
			not cint(scan_doc.get("verified_by_pharmacist"))
			or not (scan_doc.get("verified_by") or "").strip()
		):
			frappe.throw(
				_(
					"Phiên quét {0} chưa được Dược sĩ xác minh (Verified by Pharmacist) — không thể tạo đơn thuốc hoặc hóa đơn."
				).format(scan_doc.name),
				title=_("Chưa xác minh phiên quét"),
			)

	rows = list(scan_doc.get("items") or [])
	if not rows:
		frappe.throw(
			_("Phiên quét {0} chưa có dòng thuốc nào.").format(scan_doc.name),
			title=_("Thiếu danh sách thuốc"),
		)

	matched_rows = []
	skipped_rows = []
	unresolved_names = []
	missing_skip_reason = []
	missing_substitution_reason = []
	substitution_cache = {}
	invalid_items = []

	for row in rows:
		matched_code = (row.get("matched_item") or "").strip()
		drug_label = (row.get("extracted_drug_name") or "").strip() or _("Unknown Drug")
		status = (row.get("resolution_status") or "").strip()
		reason = (row.get("resolution_reason") or "").strip()

		if matched_code:
			item_meta = frappe.db.get_value(
				"Item", matched_code, ["name", "disabled", "is_stock_item"], as_dict=True
			)
			if not item_meta or cint(item_meta.disabled):
				invalid_items.append(f"{drug_label} ({matched_code})")
			else:
				matched_rows.append(row)
				# #107: a pharmacist substitution (Manual pick) must carry
				# its reason so the trace from prescribed to dispensed drug
				# is auditable on the Prescription/Invoice.
				if (row.get("match_status") or "").strip() == "Manual" and not (
					(row.get("substitution_reason") or "").strip() or reason
				):
					# Only pharmacist picks differing from the deterministic
					# auto-match are substitutions (#107); system-resolved
					# Manual rows stay 'Matched'.
					cache_key = (drug_label, matched_code, row.get("match_reason") or "")
					if cache_key not in substitution_cache:
						try:
							from pharma_supply_chain.api.prescription_ai import _row_is_substituted

							substitution_cache[cache_key] = _row_is_substituted(row)
						except Exception:
							substitution_cache[cache_key] = True
					if substitution_cache[cache_key]:
						missing_substitution_reason.append(f"{drug_label} → {matched_code}")
			continue

		if status == "Skipped":
			if not reason:
				missing_skip_reason.append(drug_label)
			else:
				skipped_rows.append(row)
		else:
			unresolved_names.append(drug_label)

	if invalid_items:
		frappe.throw(
			_("Phiên quét {0} chứa mã thuốc không tồn tại hoặc đã ngừng kinh doanh: {1}.").format(
				scan_doc.name, ", ".join(invalid_items)
			),
			title=_("Mã thuốc không hợp lệ"),
		)

	if missing_substitution_reason:
		frappe.throw(
			_("Dòng thuốc thay thế trên phiên quét {0} bắt buộc ghi Lý do thay thuốc: {1}.").format(
				scan_doc.name, "; ".join(missing_substitution_reason)
			),
			title=_("Thiếu lý do thay thuốc"),
		)

	if missing_skip_reason:
		frappe.throw(
			_(
				"Dòng thuốc đánh dấu Bỏ qua (Skipped) trên phiên quét {0} bắt buộc có lý do rõ ràng: {1}."
			).format(scan_doc.name, ", ".join(missing_skip_reason)),
			title=_("Thiếu lý do bỏ qua dòng thuốc"),
		)

	if unresolved_names:
		frappe.throw(
			_(
				"Còn dòng thuốc chưa khớp mã hệ thống (Unresolved) trên phiên quét {0}, không thể tiếp tục: {1}. "
				"Vui lòng khớp mã thuốc hoặc đánh dấu Bỏ qua (Skipped) kèm lý do."
			).format(scan_doc.name, ", ".join(unresolved_names)),
			title=_("Còn dòng thuốc chưa xử lý"),
		)

	if not matched_rows:
		frappe.throw(
			_("Phiên quét {0} cần ít nhất 1 dòng thuốc đã khớp mã hệ thống để tiếp tục.").format(
				scan_doc.name
			),
			title=_("Không có thuốc khớp mã"),
		)

	return matched_rows, skipped_rows


def validate_verified_prescription(
	prescription,
	*,
	invoice_name: str | None = None,
	items_label: str | None = None,
):
	"""Validate that a Prescription is Verified, unused, backed by private evidence + consent + verified scan."""
	if isinstance(prescription, str):
		if not prescription or not frappe.db.exists("Prescription", prescription):
			frappe.throw(
				_("Không tìm thấy Đơn thuốc {0}.").format(prescription or _("(trống)")),
				title=_("Đơn thuốc không hợp lệ"),
			)
		rx = frappe.get_doc("Prescription", prescription)
	else:
		rx = prescription

	if rx.status != "Verified":
		if items_label:
			frappe.throw(
				_(
					"Đơn thuốc {0} đang ở trạng thái {1}; cần đơn đã Xác minh (Verified) cho thuốc ETC: {2}."
				).format(rx.name, rx.status, items_label),
				title=_("Đơn thuốc chưa xác minh"),
			)
		frappe.throw(
			_(
				"Đơn thuốc {0} không hợp lệ để xuất bán (trạng thái: {1}). "
				"Chỉ chấp nhận đơn ở trạng thái Verified chưa sử dụng."
			).format(rx.name, rx.status),
			title=_("Đơn thuốc không hợp lệ"),
		)

	if rx.sales_invoice and rx.sales_invoice != invoice_name:
		frappe.throw(
			_("Đơn thuốc {0} đã được dùng cho hóa đơn {1}.").format(rx.name, rx.sales_invoice),
			title=_("Đơn thuốc đã dùng"),
		)

	if not (rx.get("verified_by") or "").strip() or not rx.get("verified_on"):
		frappe.throw(
			_("Đơn thuốc {0} thiếu dấu vết Dược sĩ xác minh (verified_by / verified_on).").format(rx.name),
			title=_("Thiếu xác minh Dược sĩ"),
		)

	validate_consent(rx.get("consent_given"))

	source_scan = rx.get("source_scan") or frappe.db.get_value(
		"Prescription Scan", {"prescription": rx.name}, "name"
	)
	allowed_links = [("Prescription Scan", source_scan)] if source_scan else None

	if not (rx.get("attachment") or "").strip():
		frappe.throw(
			_(
				"Đơn thuốc {0} thiếu tệp đính kèm riêng tư (private attachment) — không được phép cấp phát."
			).format(rx.name),
			title=_("Thiếu tệp đơn thuốc"),
		)

	validate_and_read_private_prescription_file(
		rx.attachment,
		target_doctype="Prescription",
		target_name=rx.name,
		allowed_source_links=allowed_links,
		read_bytes=False,
	)

	if source_scan and frappe.db.exists("Prescription Scan", source_scan):
		assert_scan_ready_for_dispense(source_scan, require_verified=True)

	return rx


def assert_prescription_allowed(items, prescription=None, *, invoice_name: str | None = None):
	"""Block selling ETC items unless a Verified, unused Prescription with valid private evidence is linked.

	Unconditionally fail-closed across every sales channel (Desk, POS, Portal, API, AI Scan).
	Raises :class:`frappe.ValidationError` when the sale is not allowed.
	Returns the Prescription name when one is required and valid, else ``None``.
	"""
	etc_items = get_etc_items(items)
	if not etc_items:
		return None

	items_label = ", ".join(etc_items)
	if not prescription:
		frappe.throw(
			_(
				"Thuốc kê đơn (ETC) cần Đơn thuốc đã xác minh: {0}. "
				"Vui lòng chọn Đơn thuốc trước khi thanh toán."
			).format(items_label),
			title=_("Thiếu đơn thuốc"),
		)

	rx = validate_verified_prescription(
		prescription,
		invoice_name=invoice_name,
		items_label=items_label,
	)
	return rx.name
