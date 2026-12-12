import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class DrugRecall(Document):
	def validate(self):
		for row in self.batches:
			if frappe.db.get_value("Batch", row.batch_no, "item") != row.item_code:
				frappe.throw(_("Batch must belong to the selected item."))

	def before_submit(self):
		self.approved_by = frappe.session.user

	def on_submit(self):
		for row in self.batches:
			frappe.db.set_value("Batch", row.batch_no, "pharma_quality_status", "Recalled")

		if not frappe.db.exists("DocType", "Pharmacy Settings"):
			return

		settings = frappe.get_single("Pharmacy Settings")
		return_wh = settings.return_warehouse
		if not return_wh or not frappe.db.exists("Warehouse", return_wh):
			return

		target_company = frappe.db.get_value("Warehouse", return_wh, "company")
		source_warehouses = []
		for candidate in (settings.sales_warehouse, settings.quarantine_warehouse):
			if (
				candidate
				and candidate != return_wh
				and candidate not in source_warehouses
				and frappe.db.exists("Warehouse", candidate)
			):
				if (
					not target_company
					or frappe.db.get_value("Warehouse", candidate, "company") == target_company
				):
					source_warehouses.append(candidate)

		if not source_warehouses:
			return

		transfer_rows = []
		seen_pairs = set()
		for row in self.batches:
			pair = (row.item_code, row.batch_no)
			if pair in seen_pairs:
				continue
			seen_pairs.add(pair)
			for src_wh in source_warehouses:
				qty = flt(
					get_batch_qty(
						batch_no=row.batch_no,
						item_code=row.item_code,
						warehouse=src_wh,
						for_stock_levels=True,
						ignore_reserved_stock=True,
					)
				)
				if qty > 0:
					transfer_rows.append(
						{
							"item_code": row.item_code,
							"qty": qty,
							"batch_no": row.batch_no,
							"use_serial_batch_fields": 1,
							"s_warehouse": src_wh,
							"t_warehouse": return_wh,
						}
					)

		if not transfer_rows:
			return

		transfer = frappe.new_doc("Stock Entry")
		transfer.stock_entry_type = "Material Transfer"
		transfer.company = target_company
		transfer.remarks = _("Tự động chuyển sang Kho Thu Hồi / Chờ Hủy theo lệnh {0}: {1}").format(
			self.name, (self.reason or "").strip()
		)
		for tr in transfer_rows:
			transfer.append("items", tr)
		transfer.flags.pharma_release = self.name
		transfer.insert()
		transfer.submit()
		self.flags.recall_transfer = transfer.name
