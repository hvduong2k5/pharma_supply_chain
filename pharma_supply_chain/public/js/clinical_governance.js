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
			for (const status of transitions[frm.doc.status] || []) {
				if (["Approved", "Rejected", "Retired"].includes(status) && !reviewer) continue;
				frm.add_custom_button(
					__(status),
					() => {
						frappe.prompt(
							{
								fieldname: "notes",
								fieldtype: "Small Text",
								label: __("Review Notes"),
								reqd: 1,
							},
							async ({ notes }) => {
								await frm.set_value("review_notes", notes);
								await frm.set_value("status", status);
								await frm.save();
							},
							__("Clinical Review: {0}", [status])
						);
					},
					__("Review")
				);
			}
			if (doctype === "Pharma Interaction Rule" && reviewer) {
				frm.add_custom_button(
					__("Export Rules"),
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
					__("Exchange")
				);
				frm.add_custom_button(
					__("Import Draft Rules"),
					() => {
						frappe.prompt(
							{
								fieldname: "payload",
								fieldtype: "Code",
								options: "JSON",
								label: __("Clinical Exchange JSON"),
								reqd: 1,
							},
							async ({ payload }) => {
								const { message } = await frappe.call(
									"pharma_supply_chain.interaction_rules.import_rules",
									{ payload }
								);
								frappe.msgprint(
									__(
										"Imported / unchanged rules: {0}. Imported content is never automatically approved.",
										[message.length]
									)
								);
							},
							__("Import Draft Rules")
						);
					},
					__("Exchange")
				);
			}
		},
	});
}
