/* Shared Desk/Portal human-review panel. All OCR strings are rendered as text, never HTML. */
(function () {
	function element(tag, text = "") {
		const node = document.createElement(tag);
		node.textContent = text;
		return node;
	}
	window.PharmaOCRReview = function (root, doc, call, updated, canReview) {
		root.replaceChildren();
		const state = doc.workflow_state || "Pending";
		const stateLabels = {
			Pending: "Chờ quét",
			Queued: "Đang chờ xử lý",
			"OCR Running": "Đang nhận dạng đơn",
			"OCR Review": "Kiểm tra nội dung đơn",
			Matching: "Đối chiếu thuốc",
			"Safety Review": "Rà soát an toàn",
			Ready: "Sẵn sàng xác minh",
			Failed: "Quét lỗi",
			Cancelled: "Đã hủy",
			Rejected: "Đã từ chối",
			Invoiced: "Đã lập hóa đơn",
		};
		root.append(
			element("h3", `Nhận dạng và kiểm tra đơn thuốc — ${stateLabels[state] || state}`)
		);
		const error = element("p");
		error.style.color = "#b42318";
		root.append(error);
		async function action(method, args) {
			try {
				const result = await call(`pharma_supply_chain.scan_review.${method}`, {
					name: doc.name,
					expected_modified: doc.modified,
					...args,
				});
				updated(result);
			} catch (err) {
				error.textContent =
					err.message || "Không thể lưu kết quả kiểm tra; tải lại phiên quét.";
			}
		}
		function button(label, fn) {
			const btn = element("button", label);
			btn.type = "button";
			btn.className = "btn btn-default btn-sm";
			btn.style.margin = "4px";
			btn.onclick = async () => {
				btn.disabled = true;
				await fn();
				btn.disabled = false;
			};
			return btn;
		}
		if (["Pending", "Failed"].includes(state) && !doc.ocr_result_json) {
			root.append(
				button(
					state === "Failed" ? "Thử nhận dạng lại" : "Đưa vào hàng chờ nhận dạng",
					() => action("start_ocr", {})
				)
			);
		}
		if (
			[
				"Pending",
				"Queued",
				"OCR Running",
				"OCR Review",
				"Matching",
				"Safety Review",
				"Ready",
				"Failed",
			].includes(state)
		) {
			root.append(
				button("Hủy nhận dạng", () => {
					const reason = window.prompt("Lý do hủy");
					return reason
						? action("advance_review", { target: "Cancelled", reason })
						: null;
				})
			);
		}
		root.append(
			button("Tải lại trạng thái", async () => {
				updated(
					await call("pharma_supply_chain.api.portal.get_prescription_scan", {
						name: doc.name,
					})
				);
			})
		);
		const next = {
			"OCR Review": "Matching",
			Matching: "Safety Review",
			"Safety Review": "Ready",
		}[state];
		if (canReview && next) {
			root.append(
				button(`Tiếp tục → ${stateLabels[next] || next}`, () => {
					const reason =
						window.prompt(
							next === "Ready"
								? "Xác nhận đã rà soát lâm sàng thủ công (kiểm tra tương tác chưa được đánh giá) và ghi nhận quyết định"
								: "Ghi chú kiểm tra"
						) || "";
					return action("advance_review", { target: next, reason });
				})
			);
		}
		if (canReview && ["Matching", "Safety Review", "Ready"].includes(state)) {
			root.append(
				button("Quay lại sửa nội dung nhận dạng", () =>
					action("advance_review", { target: "OCR Review" })
				)
			);
		}
		if (
			canReview &&
			["OCR Review", "Matching", "Safety Review", "Ready", "Failed"].includes(state)
		) {
			root.append(
				button("Từ chối", () => {
					const reason = window.prompt("Lý do từ chối");
					return reason
						? action("advance_review", { target: "Rejected", reason })
						: null;
				})
			);
		}
		if (!doc.ocr_result_json) return;
		let result;
		try {
			result = JSON.parse(doc.ocr_result_json);
		} catch {
			return;
		}
		root.append(
			element(
				"p",
				`Mô hình: ${doc.ocr_model_version}; phiên bản chỉ dẫn: ${doc.ocr_prompt_version}; cấu trúc dữ liệu: ${doc.ocr_data_version}`
			)
		);
		const pageSelect = element("select");
		for (const page of result.pages || []) {
			const option = element("option", `Trang ${page.page}`);
			option.value = page.page;
			pageSelect.append(option);
		}
		root.append(pageSelect);
		const preview = element("div");
		root.append(preview);
		function renderPage() {
			preview.replaceChildren();
			const page = (result.pages || []).find((p) => p.page === Number(pageSelect.value));
			if (!page) return;
			if (String(doc.prescription_image).startsWith("/private/files/")) {
				if (doc.source_file_mime === "application/pdf") {
					const frame = element("iframe");
					frame.title = `Đơn gốc trang ${page.page}`;
					frame.src = `${doc.prescription_image}#page=${page.page}`;
					frame.style.cssText = "width:100%;height:380px;border:1px solid #ddd";
					preview.append(frame);
					preview.append(
						element(
							"p",
							"Tọa độ vùng nhận dạng chuẩn hóa hiển thị trong từng dòng; trình xem PDF dùng trang gốc, không giả lập cắt ảnh."
						)
					);
				} else {
					const wrap = element("div");
					wrap.style.cssText = "position:relative;display:inline-block;max-width:100%";
					const img = element("img");
					img.src = doc.prescription_image;
					img.alt = "Đơn gốc";
					img.style.cssText = "display:block;max-width:100%;max-height:500px";
					wrap.append(img);
					for (const row of page.items || []) {
						const b = row.bbox;
						if (
							!Array.isArray(b) ||
							b.length !== 4 ||
							!b.every((n) => Number.isFinite(n) && n >= 0 && n <= 1)
						)
							continue;
						const box = element("div");
						box.style.cssText = `position:absolute;pointer-events:none;border:2px solid #b42318;left:${
							b[0] * 100
						}%;top:${b[1] * 100}%;width:${(b[2] - b[0]) * 100}%;height:${
							(b[3] - b[1]) * 100
						}%`;
						wrap.append(box);
					}
					preview.append(wrap);
				}
			}
			const raw = element("pre", page.raw_text || "(Không đọc được văn bản)");
			raw.style.cssText = "white-space:pre-wrap;max-height:220px;overflow:auto";
			preview.append(raw);
			if (page.text_layer)
				preview.append(
					element("pre", `Lớp văn bản PDF (chưa xác thực):\n${page.text_layer}`)
				);
		}
		pageSelect.onchange = renderPage;
		renderPage();
		for (const row of doc.items || []) {
			const card = element("fieldset");
			card.style.cssText = "border:1px solid #ddd;padding:10px;margin:8px 0";
			card.append(
				element(
					"legend",
					`Dòng ${row.idx} — trang ${row.page || "?"} — ${
						row.reviewed ? "đã kiểm tra" : "chưa kiểm tra"
					}`
				)
			);
			card.append(
				element(
					"p",
					`Độ tin cậy: ${row.field_confidence || "chưa có"}; tọa độ vùng nhận dạng: ${
						row.bbox || "chưa có"
					}`
				)
			);
			const inputs = {};
			for (const [key, label] of [
				["extracted_drug_name", "Tên thuốc"],
				["qty", "Số lượng"],
				["dosage_instruction", "Liều dùng"],
				["review_reason", "Lý do sửa/xác nhận/không đọc được"],
			]) {
				const lab = element("label", label);
				lab.style.cssText = "display:block;margin:5px 0";
				const input = element("input");
				input.type = key === "qty" ? "number" : "text";
				input.value = row[key] == null ? "" : row[key];
				input.disabled = !canReview || state !== "OCR Review";
				input.className = "form-control";
				lab.append(input);
				card.append(lab);
				inputs[key] = input;
			}
			const unreadable = element("input");
			unreadable.type = "checkbox";
			unreadable.checked = Boolean(row.unreadable);
			unreadable.disabled = !canReview || state !== "OCR Review";
			const label = element("label", " Không đọc được (chặn tiếp tục)");
			label.prepend(unreadable);
			card.append(label);
			if (canReview && state === "OCR Review") {
				card.append(
					button("Lưu kết quả kiểm tra dòng", () =>
						action("review_line", {
							row_name: row.name,
							values: {
								extracted_drug_name: inputs.extracted_drug_name.value || null,
								qty: inputs.qty.value ? Number(inputs.qty.value) : null,
								dosage_instruction: inputs.dosage_instruction.value || null,
								review_reason: inputs.review_reason.value,
								unreadable: unreadable.checked ? 1 : 0,
							},
						})
					)
				);
			}
			root.append(card);
		}
	};
})();
