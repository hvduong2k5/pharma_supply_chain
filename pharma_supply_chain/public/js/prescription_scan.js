frappe.ui.form.on("Prescription Scan", {
	refresh(frm) {
		const canVerify =
			frappe.user.has_role("Pharma Pharmacist") || frappe.user.has_role("System Manager");
		frm.set_df_property("verified_by_pharmacist", "read_only", canVerify ? 0 : 1);
		frm.set_df_property("items", "read_only", frm.doc.prescription ? 1 : 0);

		if (frm.is_new()) return;
		frappe.require("/assets/pharma_supply_chain/js/ocr_review.js", () => {
			const root = frm.fields_dict.ocr_review_panel.$wrapper[0];
			window.PharmaOCRReview(
				root,
				frm.doc,
				async (method, args) => {
					const response = await frappe.call({ method, args });
					return response.message;
				},
				() => frm.reload_doc(),
				canVerify,
				{
					canCreateScan: ["Pharma Pharmacist", "Sales User", "System Manager"].some(
						(r) => frappe.user.has_role(r)
					),
				}
			);
		});
		if (frm.doc.ocr_attempt) {
			[
				"patient_name",
				"patient_name_confidence",
				"patient_name_page",
				"patient_name_bbox",
				"patient_name_needs_review",
				"workflow_state",
				"scan_status",
				"ocr_job_token",
				"ocr_attempt",
				"ocr_model_version",
				"ocr_prompt_version",
				"ocr_data_version",
				"ocr_result_json",
				"review_audit",
				"ai_mode",
				"ai_scan_error",
				"ai_latency_ms",
				"raw_ocr_text",
				"interaction_check_status",
				"ai_interaction_warning",
				"ai_summary",
				"ai_summary_citations",
				"ai_summary_status",
				"ai_summary_model",
				"ai_summary_trace",
				"verified_by_pharmacist",
				"verified_by",
				"verified_on",
				"prescription",
				"sales_invoice",
			].forEach((field) => frm.toggle_display(field, false));
			frm.set_df_property("patient_name", "read_only", 1);
			frm.set_df_property("verified_by_pharmacist", "read_only", 1);
			frm.set_df_property("items", "read_only", frm.doc.workflow_state !== "Matching");
			return;
		}

		let status = frm.doc.scan_status || "Pending";
		if (frm.doc.ocr_attempt) {
			// #105: workflow_state is the primary state; scan_status is legacy.
			const stepIntro = {
				Pending:
					"Bước 1 — Tiếp nhận đơn: tải tệp đơn riêng tư, đồng ý xử lý rồi nhấn xếp hàng OCR. Tên bệnh nhân sẽ do OCR tự đọc, không cần nhập trước.",
				Queued: "Bước 1 — Tiếp nhận đơn: OCR đang chờ xử lý ở tiến trình nền.",
				"OCR Running": "Bước 1 — Tiếp nhận đơn: OCR đang đọc đơn thuốc, vui lòng đợi.",
				"OCR Review":
					"Bước 2 — Kiểm tra OCR: xem ảnh đơn gốc cạnh từng dòng, sửa tên thuốc/số lượng/liều dùng, sửa hoặc xác nhận tên bệnh nhân nếu OCR thiếu/sai, rồi tiếp tục.",
				Matching:
					"Bước 3 — Đối chiếu thuốc trong kho: thuốc trên đơn giữ nguyên; chọn thuốc cấp phát từ ứng viên còn tồn hoặc tìm tay. Hệ thống không tự thay thuốc.",
				"Safety Review":
					"Bước 4 — Rà soát an toàn: hệ thống đánh giá tương tác trên đúng thuốc cấp phát đã chọn theo rule/evidence đã duyệt; xem findings và ghi nhận quyết định.",
				Ready: "Bước 5 — Xác nhận & chứng từ: dược sĩ xác minh lần cuối rồi mới tạo Đơn thuốc/Hóa đơn; tồn kho và chốt an toàn được kiểm lại tại thời điểm ghi sổ.",
				Failed: "OCR xử lý thất bại. Xem lỗi ở panel bên dưới và thử lại hoặc hủy phiên.",
				Prescribed: "Đã tạo Đơn thuốc từ lựa chọn cuối của dược sĩ.",
				Invoiced: "Đã tạo Hóa đơn từ lựa chọn cuối của dược sĩ.",
				Cancelled: "Phiên quét đã hủy.",
				Rejected: "Phiên quét đã bị từ chối.",
			};
			let stepText = stepIntro[frm.doc.workflow_state] || "Đang ở bước xử lý đơn thuốc.";
			if (String(frm.doc.ai_mode || "").includes("Mock")) {
				stepText +=
					" Lưu ý: chế độ giả lập (Mock Fallback) — dữ liệu mẫu, đối chiếu ảnh đơn gốc trước khi xác minh.";
			}
			frm.set_intro(__(stepText), "blue");
			status = "__workflow__";
		}
		if (status === "Pending") {
			frm.set_intro(
				__(
					"Nhấn 'Quét đơn AI' để trích xuất tên thuốc và gợi ý lô FEFO. Kiểm tra tương tác giữ ở trạng thái Not Assessed — Dược sĩ bắt buộc rà soát lâm sàng trước khi xác minh."
				),
				"blue"
			);
		} else if (status === "Processing") {
			frm.set_intro(
				__("AI đang xử lý đơn thuốc ở tiến trình nền, vui lòng đợi trong giây lát."),
				"blue"
			);
		} else if (status === "Failed") {
			frm.set_intro(
				__(
					"Không gọi được AI: {0}. Bạn có thể nhập tay hoặc bấm 'Quét đơn AI' để thử lại.",
					[frappe.utils.escape_html(frm.doc.ai_scan_error || "lỗi không xác định")]
				),
				"red"
			);
		} else if (status === "Scanned") {
			const isMock = String(frm.doc.ai_mode || "").includes("Mock");
			const mode = frm.doc.ai_mode ? ` (${frappe.utils.escape_html(frm.doc.ai_mode)})` : "";
			const mockBanner = isMock
				? " " +
				  __(
						"⚠️ Chế độ giả lập (Mock Fallback) — dữ liệu mẫu, không phải AI thực; vui lòng đối chiếu ảnh đơn gốc trước khi xác minh."
				  )
				: "";
			const interactionNotice =
				" " +
				__(
					"Kiểm tra tương tác thuốc: Chưa được đánh giá (Not Assessed) — Dược sĩ bắt buộc rà soát lâm sàng."
				);
			if (frm.doc.verified_by_pharmacist) {
				frm.set_intro(
					__(
						"Đã quét đơn{0} và Dược sĩ đã xác nhận. Có thể tạo Đơn thuốc hoặc Hóa đơn bán.",
						[mode]
					) +
						interactionNotice +
						mockBanner,
					isMock ? "orange" : "green"
				);
			} else {
				frm.set_intro(
					__(
						"Đã quét đơn{0}. Dược sĩ cần rà soát, tích 'Verified by Pharmacist' và Lưu trước khi tạo Đơn thuốc hoặc Hóa đơn bán.",
						[mode]
					) +
						interactionNotice +
						mockBanner,
					"orange"
				);
			}
		} else if (status === "Invoice Draft") {
			frm.set_intro(
				__(
					"Đã tạo Hóa đơn nháp {0} (chưa trừ kho / chưa ghi sổ). Vui lòng mở hóa đơn để Submit hoặc hủy liên kết nháp.",
					[frappe.utils.escape_html(frm.doc.sales_invoice || "")]
				),
				"orange"
			);
		} else if (status === "Invoiced") {
			frm.set_intro(
				__("Đã hoàn tất lập Hóa đơn bán {0} từ kết quả quét AI.", [
					frappe.utils.escape_html(frm.doc.sales_invoice || ""),
				]),
				"green"
			);
		}

		if (!frm.doc.ocr_attempt && ["Scanned"].includes(frm.doc.scan_status)) {
			const scan_btn = frm.add_custom_button(__("Quét đơn AI"), () => {
				frappe.call({
					method: "pharma_supply_chain.api.prescription_ai.scan_prescription",
					args: { docname: frm.doc.name },
					freeze: true,
					freeze_message: __("AI đang đọc đơn thuốc và gợi ý lô FEFO..."),
					callback(r) {
						if (r.message) {
							// AI-08: live Gemini runs in a background job — poll
							// until the scan is Scanned or Failed (max 60s).
							if (r.message.scan_status === "Processing") {
								frm.set_intro(
									__(
										"AI đang xử lý đơn thuốc ở tiến trình nền, vui lòng đợi trong giây lát."
									),
									"blue"
								);
								let attempts = 0;
								const poll = () => {
									attempts++;
									frappe.call({
										method: "frappe.client.get",
										args: { doctype: "Prescription Scan", name: frm.doc.name },
										callback(res) {
											const latest = res.message || {};
											if (latest.scan_status === "Scanned") {
												frappe.show_alert({
													message: __(
														"Đã quét xong ({0}) — {1} thuốc.",
														[
															latest.ai_mode,
															(latest.items || []).length,
														]
													),
													indicator: "green",
												});
												frm.reload_doc();
											} else if (latest.scan_status === "Failed") {
												frappe.msgprint(
													__("Không gọi được AI: {0}", [
														latest.ai_scan_error ||
															"lỗi không xác định",
													])
												);
												frm.reload_doc();
											} else if (attempts < 30) {
												setTimeout(poll, 2000);
											} else {
												frappe.show_alert({
													message: __(
														"AI vẫn đang xử lý, vui lòng tải lại sau ít phút."
													),
													indicator: "orange",
												});
												frm.reload_doc();
											}
										},
									});
								};
								setTimeout(poll, 2000);
								return;
							}
							frappe.show_alert({
								message: __("Đã quét xong ({0}) — {1} thuốc.", [
									r.message.ai_mode,
									r.message.items_count,
								]),
								indicator: "green",
							});
							frm.reload_doc();
						}
					},
				});
			});
			if (frm.doc.scan_status === "Pending") {
				scan_btn.addClass("btn-primary");
			}
		}

		if (
			frm.doc.scan_status === "Scanned" &&
			!frm.doc.prescription &&
			(!frm.doc.ocr_attempt || frm.doc.workflow_state === "Ready")
		) {
			frm.add_custom_button(__("Tạo Đơn thuốc (Prescription)"), () => {
				if (!frm.doc.verified_by_pharmacist) {
					frappe.msgprint(
						__(
							"Vui lòng tích 'Verified by Pharmacist' và Lưu trước khi tạo Đơn thuốc."
						)
					);
					return;
				}
				frappe.call({
					method: "pharma_supply_chain.api.prescription_ai.create_prescription_from_scan",
					args: {
						docname: frm.doc.name,
						partial_sale_reason: frm.doc.partial_sale_reason || "",
					},
					freeze: true,
					callback(r) {
						if (r.message && r.message.prescription) {
							frappe.show_alert({
								message: __("Đã tạo Đơn thuốc {0}", [r.message.prescription]),
								indicator: "green",
							});
							frm.reload_doc();
						}
					},
				});
			});
		}

		if (
			frm.doc.scan_status === "Scanned" &&
			!frm.doc.sales_invoice &&
			(!frm.doc.ocr_attempt || frm.doc.workflow_state === "Ready")
		) {
			const inv_btn = frm.add_custom_button(__("Tạo Hóa Đơn Nháp"), () => {
				if (!frm.doc.verified_by_pharmacist) {
					frappe.msgprint(
						__(
							"Dược sĩ phải tích 'Verified by Pharmacist' và Lưu trước khi tạo Hóa đơn bán!"
						)
					);
					return;
				}
				frappe.call({
					method: "pharma_supply_chain.api.prescription_ai.create_sales_invoice_from_scan",
					args: {
						docname: frm.doc.name,
						partial_sale_reason: frm.doc.partial_sale_reason || "",
					},
					freeze: true,
					callback(r) {
						if (r.message && r.message.sales_invoice) {
							frappe.show_alert({
								message: __("Đã tạo Hóa đơn nháp {0} — cần Submit để trừ kho.", [
									r.message.sales_invoice,
								]),
								indicator: "green",
							});
							frappe.set_route("Form", "Sales Invoice", r.message.sales_invoice);
						}
					},
				});
			});
			inv_btn.addClass("btn-primary");
		}

		if (frm.doc.scan_status === "Invoice Draft" && frm.doc.sales_invoice) {
			const open_btn = frm.add_custom_button(__("Mở hóa đơn để Submit"), () => {
				frappe.set_route("Form", "Sales Invoice", frm.doc.sales_invoice);
			});
			open_btn.addClass("btn-primary");
			frm.add_custom_button(__("Hủy liên kết nháp"), () => {
				frappe.call({
					method: "pharma_supply_chain.api.prescription_ai.unlink_scan_draft_invoice",
					args: { docname: frm.doc.name },
					freeze: true,
					callback() {
						frappe.show_alert({
							message: __("Đã hủy liên kết hóa đơn nháp."),
							indicator: "orange",
						});
						frm.reload_doc();
					},
				});
			});
		}
	},
});
