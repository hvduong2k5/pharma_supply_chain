frappe.ui.form.on("Prescription", {
	refresh(frm) {
		const status = frm.doc.status || "Draft";
		const can_verify =
			frappe.user.has_role("Pharma Pharmacist") || frappe.user.has_role("System Manager");

		// Status only changes through the action buttons / state machine.
		frm.set_df_property("status", "read_only", 1);

		if (!frm.is_new()) {
			if (status === "Draft" || status === "Pending Verification") {
				frm.set_intro(
					__("Đơn thuốc đang chờ Dược sĩ kiểm tra và xác minh trước khi cấp phát."),
					"orange"
				);
			} else if (status === "Verified") {
				frm.set_intro(
					__(
						"Đơn thuốc đã được xác minh bởi Dược sĩ. Có thể liên kết vào Hóa đơn bán hàng (Sales Invoice)."
					),
					"blue"
				);
			} else if (status === "Dispensed") {
				frm.set_intro(
					__("Đơn thuốc đã hoàn tất cấp phát theo hóa đơn {0}.", [
						frm.doc.sales_invoice || "",
					]),
					"green"
				);
			} else if (status === "Rejected") {
				frm.set_intro(
					__("Đơn thuốc đã bị từ chối: {0}", [frm.doc.rejection_reason || ""]),
					"red"
				);
			} else if (status === "Cancelled") {
				frm.set_intro(
					__("Đơn thuốc đã bị hủy: {0}", [frm.doc.cancelled_reason || ""]),
					"red"
				);
			}
		}

		if (frm.is_new() || !can_verify) return;

		const call = (method, args) =>
			frappe.call({
				method: `pharma_supply_chain.api.portal.${method}`,
				args,
				callback: () => frm.reload_doc(),
			});

		const prompt_reason = (title, method) =>
			frappe.prompt(
				[
					{
						fieldname: "reason",
						fieldtype: "Small Text",
						label: __("Lý do"),
						reqd: 1,
					},
				],
				(values) => call(method, { name: frm.doc.name, reason: values.reason }),
				title,
				__("Xác nhận")
			);

		if (status === "Draft") {
			frm.add_custom_button(__("Gửi duyệt"), () =>
				call("submit_prescription", { name: frm.doc.name })
			);
		} else if (status === "Pending Verification") {
			const verify_btn = frm.add_custom_button(__("Xác minh đơn thuốc"), () =>
				call("verify_prescription", { name: frm.doc.name })
			);
			verify_btn.addClass("btn-primary");
			frm.add_custom_button(__("Từ chối"), () =>
				prompt_reason(__("Từ chối đơn thuốc"), "reject_prescription")
			);
			frm.add_custom_button(__("Hủy đơn"), () =>
				prompt_reason(__("Hủy đơn thuốc"), "cancel_prescription")
			);
		} else if (status === "Verified") {
			frm.add_custom_button(__("Từ chối"), () =>
				prompt_reason(__("Từ chối đơn thuốc"), "reject_prescription")
			);
		} else if (status === "Rejected") {
			frm.add_custom_button(__("Mở lại"), () =>
				prompt_reason(__("Mở lại đơn thuốc"), "reopen_prescription")
			);
			frm.add_custom_button(__("Hủy đơn"), () =>
				prompt_reason(__("Hủy đơn thuốc"), "cancel_prescription")
			);
		}
	},
});
