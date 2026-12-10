"""Shared guard for selling prescription-only (ETC) medicine.

Every sale path (POS, Sales Invoice form, Prescription Scan) must call
:func:`assert_prescription_allowed` before creating a Sales Invoice so that an
ETC item can never be sold without a Verified, unused Prescription.
"""

import frappe
from frappe import _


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


def assert_prescription_allowed(items, prescription=None):
	"""Block selling ETC items unless a Verified, unused Prescription is linked.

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

	rx = frappe.db.get_value(
		"Prescription",
		prescription,
		["name", "status", "sales_invoice"],
		as_dict=True,
	)
	if not rx:
		frappe.throw(
			_("Không tìm thấy Đơn thuốc {0}.").format(prescription),
			title=_("Đơn thuốc không hợp lệ"),
		)
	if rx.status != "Verified":
		frappe.throw(
			_(
				"Đơn thuốc {0} đang ở trạng thái {1}; cần đơn đã Xác minh (Verified) "
				"cho thuốc ETC: {2}."
			).format(rx.name, rx.status, items_label),
			title=_("Đơn thuốc chưa xác minh"),
		)
	if rx.sales_invoice:
		frappe.throw(
			_("Đơn thuốc {0} đã được dùng cho hóa đơn {1}.").format(rx.name, rx.sales_invoice),
			title=_("Đơn thuốc đã dùng"),
		)
	return rx.name
