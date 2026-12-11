/* Knowledge Base desk actions (#66-#68): sync, process/embed, retrieval test. */
frappe.ui.form.on("Pharma Knowledge Document", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.source_type === "Site Item" && frm.doc.item_code) {
			frm.add_custom_button(__("Sync Now"), () => {
				frappe.call({
					method: "pharma_supply_chain.knowledge_base.sync_item_document",
					args: { item_code: frm.doc.item_code },
					freeze: true,
					callback() {
						frappe.show_alert({ message: __("Đã đồng bộ Item vào Knowledge Base.") });
						frm.reload_doc();
					},
				});
			});
		}
		frm.add_custom_button(__("Process & Embed"), () => {
			frappe.call({
				method: "pharma_supply_chain.knowledge_base.process_document",
				args: { document_name: frm.doc.name },
				freeze: true,
				callback() {
					frappe.show_alert({ message: __("Đã chunk và embed tài liệu.") });
					frm.reload_doc();
				},
			});
		});
		frm.add_custom_button(__("Test Retrieval"), () => {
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
										`${x.item_code || x.document} (score ${
											x.score
										}): ${x.snippet.slice(0, 120)}`
								)
								.join("\n");
							frappe.msgprint({
								title: __("Kết quả retrieval"),
								message: rows
									? `<pre>${frappe.utils.escape_html(rows)}</pre>`
									: __("Không có kết quả."),
							});
						},
					});
				},
				__("Test Retrieval"),
				__("Tìm")
			);
		});
	},
});
