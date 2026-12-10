frappe.ui.form.on("Prescription", {
	refresh(frm) {
		const status = frm.doc.status || "Draft";
		const can_verify =
			frappe.user.has_role("Pharma Pharmacist") || frappe.user.has_role("System Manager");

		frm.set_df_property("status", "read_only", status === "Dispensed" || !can_verify ? 1 : 0);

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
				frm.set_intro(__("Đơn thuốc đã bị từ chối và không thể dùng để cấp phát."), "red");
			}
		}

		if (!frm.is_new() && ["Draft", "Pending Verification"].includes(status) && can_verify) {
			const verify_btn = frm.add_custom_button(__("Xác minh đơn thuốc"), () => {
				frm.set_value("status", "Verified");
				frm.save();
			});
			verify_btn.addClass("btn-primary");
		}
	},
});
