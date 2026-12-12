/* Knowledge Base desk actions (#66-#68): sync, process/embed, retrieval test. */
frappe.ui.form.on("Pharma Knowledge Document", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.source_type === "Site Item" && frm.doc.item_code) {
			frm.add_custom_button(__("Đồng bộ ngay"), () => {
				frappe.call({
					method: "pharma_supply_chain.knowledge_base.sync_item_document",
					args: { item_code: frm.doc.item_code },
					freeze: true,
					callback() {
						frappe.show_alert({
							message: __("Đã đồng bộ mặt hàng vào cơ sở tri thức."),
						});
						frm.reload_doc();
					},
				});
			});
		}
		frm.add_custom_button(__("Xử lý & tạo biểu diễn véc-tơ"), () => {
			frappe.call({
				method: "pharma_supply_chain.knowledge_base.process_document",
				args: { document_name: frm.doc.name },
				freeze: true,
				callback() {
					frappe.show_alert({
						message: __("Đã chia đoạn và tạo biểu diễn véc-tơ tài liệu."),
					});
					frm.reload_doc();
				},
			});
		});
		frm.add_custom_button(__("Kiểm tra truy xuất"), () => {
			frappe.prompt(
				[{ fieldname: "query", fieldtype: "Data", label: __("Truy vấn") }],
				(values) => {
					frappe.call({
						method: "pharma_supply_chain.knowledge_base.test_knowledge_retrieval",
						args: { query: values.query, limit: 5 },
						callback(r) {
							const rows = (r.message || [])
								.map(
									(x) =>
										`${x.item_code || x.document} (điểm ${
											x.score
										}): ${x.snippet.slice(0, 120)}`
								)
								.join("\n");
							frappe.msgprint({
								title: __("Kết quả truy xuất"),
								message: rows
									? `<pre>${frappe.utils.escape_html(rows)}</pre>`
									: __("Không có kết quả."),
							});
						},
					});
				},
				__("Kiểm tra truy xuất"),
				__("Tìm")
			);
		});
	},
});
