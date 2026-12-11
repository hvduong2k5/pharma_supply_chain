frappe.ui.form.on("Batch", {
	refresh(frm) {
		// Prevent direct manual dropdown edits on UI; state changes must go through Release/Hold/Recall
		frm.set_df_property("pharma_quality_status", "read_only", 1);

		const status = frm.doc.pharma_quality_status || "Quarantine";
		const approver = frm.doc.pharma_approved_by
			? ` (${__("Người duyệt")}: ${frappe.utils.escape_html(frm.doc.pharma_approved_by)})`
			: "";

		if (!frm.is_new()) {
			if (status === "Quarantine") {
				frm.set_intro(
					__(
						"Trạng thái Cách ly (Quarantine): Lô chưa được phép xuất bán. Quản lý cần duyệt nhả lô để chuyển sang kho bán hàng."
					),
					"orange"
				);
			} else if (status === "Released") {
				frm.set_intro(
					__(
						"Trạng thái Đã duyệt nhả (Released){0}: Được phép xuất bán theo FEFO khi còn hạn sử dụng.",
						[approver]
					),
					"green"
				);
			} else if (status === "Hold") {
				const reason = frm.doc.pharma_hold_reason
					? ` — ${__("Lý do")}: ${frappe.utils.escape_html(frm.doc.pharma_hold_reason)}`
					: "";
				frm.set_intro(
					__("Trạng thái Tạm giữ (Hold){0}{1}: Đang khóa xuất bán trên mọi kênh.", [
						approver,
						reason,
					]),
					"red"
				);
			} else if (status === "Recalled") {
				frm.set_intro(
					__(
						"Trạng thái Đã thu hồi (Recalled): Lô bị khóa bán vĩnh viễn và không thể mở bán lại."
					),
					"red"
				);
			}
		}

		if (frm.is_new()) return;
		const can_manage =
			frappe.user.has_role("Stock Manager") || frappe.user.has_role("System Manager");
		const can_hold = can_manage || frappe.user.has_role("Stock User");
		if (status === "Recalled") return;

		if (can_manage && ["Quarantine", "Hold"].includes(status)) {
			const release_btn = frm.add_custom_button(__("Duyệt nhả lô (Release)"), () => {
				frappe.call({
					method: "pharma_supply_chain.batch_actions.get_quarantine_batch_qty",
					args: { batch_no: frm.doc.name },
					callback(res) {
						const default_qty = flt(res.message) || 1;
						const d = new frappe.ui.Dialog({
							title: __("Duyệt nhả lô (Release)"),
							fields: [
								{
									fieldname: "qty",
									label: __("Release Quantity in Stock UOM"),
									fieldtype: "Float",
									reqd: 1,
									default: default_qty,
								},
								{
									fieldname: "inspection_notes",
									label: __("Inspection Result"),
									fieldtype: "Small Text",
									reqd: 1,
									default: __("Đạt kiểm định cảm quan, nhãn và hạn dùng."),
								},
							],
							primary_action_label: __("Duyệt nhả lô"),
							primary_action(values) {
								frappe.call({
									method: "pharma_supply_chain.batch_actions.release_batch_from_form",
									args: {
										batch_no: frm.doc.name,
										qty: values.qty,
										inspection_notes: values.inspection_notes,
									},
									freeze: true,
									callback(r) {
										d.hide();
										if (r.message) {
											frappe.show_alert({
												message: __(
													"Đã duyệt nhả lô ({0}) và chuyển kho ({1})",
													[r.message.release, r.message.transfer]
												),
												indicator: "green",
											});
											frm.reload_doc();
										}
									},
								});
							},
						});
						d.show();
					},
				});
			});
			release_btn.addClass("btn-primary");
		}

		if (can_hold && ["Quarantine", "Released"].includes(status)) {
			const hold_btn = frm.add_custom_button(__("Giữ lô (Hold)"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Giữ lô (Hold)"),
					fields: [
						{
							fieldname: "reason",
							label: __("Hold Reason"),
							fieldtype: "Small Text",
							reqd: 1,
						},
					],
					primary_action_label: __("Xác nhận giữ lô"),
					primary_action(values) {
						frappe.call({
							method: "pharma_supply_chain.batch_actions.hold_batch",
							args: {
								batch_no: frm.doc.name,
								reason: values.reason,
							},
							freeze: true,
							callback(r) {
								d.hide();
								const msg =
									r.message && r.message.transfer
										? __(
												"Lô đã chuyển sang Tạm giữ (Hold) và chuyển tồn về Kho Cách Ly ({0}).",
												[r.message.transfer]
										  )
										: __("Lô đã chuyển sang trạng thái Tạm giữ (Hold).");
								frappe.show_alert({
									message: msg,
									indicator: "orange",
								});
								frm.reload_doc();
							},
						});
					},
				});
				d.show();
			});
			hold_btn.addClass("btn-danger");
		}
	},
});
