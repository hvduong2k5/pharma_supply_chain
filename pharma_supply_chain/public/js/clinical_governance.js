// The server validates every transition, approval role and audit field.
for (const doctype of [
	"Pharma Active Ingredient",
	"Pharma Mapping Review",
	"Pharma Interaction Evidence",
	"Pharma Interaction Rule",
]) {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.is_new()) return;
			const transitions = {
				Draft: ["Under Review"],
				"Under Review": ["Approved", "Rejected"],
				Rejected: ["Draft"],
				Approved: ["Retired"],
				Retired: [],
			};
			const reviewer = ["System Manager", "Pharma Pharmacist"].some((role) =>
				frappe.user.has_role(role)
			);
			const statusLabels = {
				Draft: "Bản nháp",
				"Under Review": "Đang rà soát",
				Approved: "Đã phê duyệt",
				Rejected: "Đã từ chối",
				Retired: "Ngừng áp dụng",
			};
			for (const status of transitions[frm.doc.status] || []) {
				if (["Approved", "Rejected", "Retired"].includes(status) && !reviewer) continue;
				frm.add_custom_button(
					__(statusLabels[status] || status),
					() => {
						frappe.prompt(
							{
								fieldname: "notes",
								fieldtype: "Small Text",
								label: __("Ghi chú rà soát"),
								reqd: 1,
							},
							async ({ notes }) => {
								await frm.set_value("review_notes", notes);
								await frm.set_value("status", status);
								await frm.save();
							},
							__("Rà soát lâm sàng: {0}", [statusLabels[status] || status])
						);
					},
					__("Rà soát")
				);
			}
			if (doctype === "Pharma Interaction Rule" && reviewer) {
				frm.add_custom_button(
					__("Xuất bộ quy tắc"),
					async () => {
						const { message } = await frappe.call(
							"pharma_supply_chain.interaction_rules.export_rules"
						);
						const url = URL.createObjectURL(
							new Blob([JSON.stringify(message, null, 2)], {
								type: "application/json",
							})
						);
						const link = document.createElement("a");
						link.href = url;
						link.download = "clinical-rules.json";
						link.click();
						URL.revokeObjectURL(url);
					},
					__("Trao đổi dữ liệu")
				);
				frm.add_custom_button(
					__("Nhập bộ quy tắc nháp"),
					() => {
						frappe.prompt(
							{
								fieldname: "payload",
								fieldtype: "Code",
								options: "JSON",
								label: __("Dữ liệu trao đổi lâm sàng (JSON)"),
								reqd: 1,
							},
							async ({ payload }) => {
								const { message } = await frappe.call(
									"pharma_supply_chain.interaction_rules.import_rules",
									{ payload }
								);
								frappe.msgprint(
									__(
										"Số quy tắc đã nhập / không thay đổi: {0}. Nội dung nhập không bao giờ được tự động phê duyệt.",
										[message.length]
									)
								);
							},
							__("Nhập bộ quy tắc nháp")
						);
					},
					__("Trao đổi dữ liệu")
				);
			}
		},
	});
}
