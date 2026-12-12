function show_quarantine_stock(frm) {
	if (!frm.doc.batch_no || frm.doc.docstatus !== 0) return;

	frappe.call({
		method: "pharma_supply_chain.batch_actions.get_quarantine_batch_qty",
		args: { batch_no: frm.doc.batch_no },
		callback(res) {
			const avail = flt(res.message);
			const indicator = avail > 0 ? "blue" : "orange";
			frm.set_intro(
				__(
					"Tồn khả dụng tại kho cách ly cho lô {0}: {1} (theo đơn vị tính tồn kho). Khi ghi sổ sẽ tự động tạo phiếu chuyển kho sang kho bán hàng.",
					[frappe.utils.escape_html(frm.doc.batch_no), avail]
				),
				indicator
			);
			if (!frm.doc.qty && avail > 0) {
				frm.set_value("qty", avail);
			}
		},
	});
}

frappe.ui.form.on("Pharma Batch Release", {
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.transfer) {
			frm.set_intro(
				__("Đã duyệt lưu hành và tự động tạo phiếu điều chuyển kho {0}.", [
					frappe.utils.escape_html(frm.doc.transfer),
				]),
				"green"
			);
			return;
		}
		show_quarantine_stock(frm);
	},

	batch_no(frm) {
		show_quarantine_stock(frm);
	},
});
