frappe.query_reports["Pharma Batch Balance"] = {
	filters: [
		{
			fieldname: "warehouse",
			label: __("Warehouse"),
			fieldtype: "Link",
			options: "Warehouse",
		},
		{
			fieldname: "days_threshold",
			label: __("Days Threshold"),
			fieldtype: "Select",
			options: "\n30\n60\n90\n180",
			default: "90",
		},
		{
			fieldname: "status",
			label: __("Quality Status"),
			fieldtype: "Select",
			options: "\nQuarantine\nReleased\nHold\nRecalled",
		},
		{
			fieldname: "include_expired",
			label: __("Include Expired"),
			fieldtype: "Check",
			default: 1,
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		if (
			column.fieldname === "days_to_expiry" &&
			data.days_to_expiry !== null &&
			data.days_to_expiry !== undefined
		) {
			const days = cint(data.days_to_expiry);
			let color = "#0053DB";
			let tag = __("Theo dõi");
			if (days <= 0) {
				color = "#BA1A1A";
				tag = __("Đã hết hạn");
			} else if (days <= 30) {
				color = "#D04B00";
				tag = __("Khẩn cấp");
			} else if (days <= 60) {
				color = "#B56100";
				tag = __("Cảnh báo");
			} else if (days > 90) {
				color = "#006E2D";
				tag = __("An toàn");
			}
			value = `<span style="color:${color}; font-weight:600;">${days} (${tag})</span>`;
		}

		if (column.fieldname === "status" && data.raw_status) {
			const pillClasses = {
				Released: "pharma-pill-released",
				Quarantine: "pharma-pill-quarantine",
				Hold: "pharma-pill-hold",
				Recalled: "pharma-pill-recalled",
			};
			const pillClass = pillClasses[data.raw_status] || "pharma-pill-draft";
			value = `<span class="pharma-pill ${pillClass}">${frappe.utils.escape_html(
				data.status
			)}</span>`;
		}

		return value;
	},

	onload(report) {
		report.page.add_inner_button(__("Chạy cảnh báo cận hạn ngay"), () => {
			frappe.call({
				method: "pharma_supply_chain.alerts.run_expiry_alert_now",
				freeze: true,
				callback(r) {
					if (r.message) {
						frappe.msgprint({
							title: __("Cảnh báo cận hạn"),
							indicator: "blue",
							message: __(
								"Đã kiểm tra {0} lô cận hạn/hết hạn; tạo {1} thông báo (Notification Log) và {2} việc cần làm (ToDo).",
								[
									r.message.batches_alerted || 0,
									r.message.notifications_created || 0,
									r.message.todos_created || 0,
								]
							),
						});
					}
				},
			});
		});
	},
};
