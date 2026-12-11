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
		root.append(element("h3", `Quét đơn AI — ${state}`));
		const error = element("p");
		error.style.color = "#b42318";
		root.append(error);
		// #105: five-step guide driven by workflow_state (scan_status is legacy).
		const STEPS = [
			["Tiếp nhận đơn", ["Pending", "Queued", "OCR Running", "Failed"]],
			["Kiểm tra OCR", ["OCR Review"]],
			["Đối chiếu thuốc", ["Matching"]],
			["Rà soát an toàn", ["Safety Review"]],
			["Xác nhận & chứng từ", ["Ready", "Prescribed", "Invoiced", "Cancelled", "Rejected"]],
		];
		const currentStep = STEPS.findIndex((s) => s[1].includes(state));
		const stepper = element("div");
		stepper.style.cssText = "display:flex;flex-wrap:wrap;gap:6px;margin:8px 0";
		STEPS.forEach((step, i) => {
			const chip = element(
				"span",
				`${i < currentStep || currentStep < 0 ? "✓ " : ""}${i + 1}. ${step[0]}`
			);
			chip.style.cssText =
				i === currentStep
					? "background:#1f6feb;color:#fff;padding:4px 10px;border-radius:999px;font-weight:600"
					: "background:#eef2f7;padding:4px 10px;border-radius:999px";
			stepper.append(chip);
		});
		root.append(stepper);
		// #106: assessment status is never presented as "safe".
		const assessmentStatus = doc.interaction_check_status || "Not Assessed";
		const assessmentText =
			assessmentStatus === "Assessed"
				? "Đã đánh giá tương tác theo rule/evidence đã duyệt. Không có finding không đồng nghĩa không có nguy cơ — dược sĩ vẫn rà soát lâm sàng."
				: "Chưa đánh giá đầy đủ (Not Assessed): thiếu mapping/rule/evidence đã duyệt hoặc chưa chạy Safety Review. Không kết luận phối hợp an toàn.";
		const assessmentBanner = element("p", `Đánh giá tương tác: ${assessmentText}`);
		assessmentBanner.style.cssText =
			"background:#fff7e6;border:1px solid #e6a817;padding:8px;border-radius:6px";
		root.append(assessmentBanner);
		// Inline reason form replacing window.prompt (#105).
		const reasonLabel = element("label", "Lý do / ghi chú quyết định");
		reasonLabel.style.cssText = "display:block;margin:8px 0";
		const reasonInput = element("textarea");
		reasonInput.className = "form-control";
		reasonInput.rows = 2;
		reasonInput.placeholder =
			"Bắt buộc khi Hủy/Từ chối/chuyển sang Xác nhận; ghi rõ căn cứ quyết định...";
		reasonLabel.append(document.createElement("br"));
		reasonLabel.append(reasonInput);
		root.append(reasonLabel);
		function takeReason(required) {
			const value = reasonInput.value.trim();
			if (required && !value) {
				error.textContent =
					"Vui lòng nhập lý do/ghi chú quyết định ở ô trên trước khi tiếp tục.";
				return null;
			}
			return value;
		}
		async function action(method, args) {
			try {
				const result = await call(`pharma_supply_chain.scan_review.${method}`, {
					name: doc.name,
					expected_modified: doc.modified,
					...args,
				});
				updated(result);
			} catch (err) {
				error.textContent = err.message || "Không thể lưu review; tải lại phiên quét.";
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
				button(state === "Failed" ? "Retry OCR" : "Xếp hàng OCR", () =>
					action("start_ocr", {})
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
				button("Hủy OCR", () => {
					const reason = takeReason(true);
					return reason !== null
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
				button(`Tiếp tục → ${next}`, () => {
					const reason = takeReason(next === "Ready");
					if (reason === null) return null;
					return action("advance_review", { target: next, reason });
				})
			);
		}
		if (canReview && ["Matching", "Safety Review", "Ready"].includes(state)) {
			root.append(
				button("Quay lại sửa OCR", () =>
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
					const reason = takeReason(true);
					return reason !== null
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
		const details = element("details");
		details.append(
			element(
				"p",
				`Model: ${doc.ocr_model_version}; prompt: ${doc.ocr_prompt_version}; schema: ${doc.ocr_data_version}`
			)
		);
		root.append(details);
		// #105/#109: patient name provenance + correction with reason.
		const patientBox = element("fieldset");
		patientBox.style.cssText = "border:1px solid #ddd;padding:10px;margin:8px 0";
		patientBox.append(element("legend", "Tên bệnh nhân (OCR trích xuất)"));
		const confidenceText =
			doc.patient_name_confidence == null
				? "chưa có"
				: `${Math.round(Number(doc.patient_name_confidence) * 100)}%`;
		patientBox.append(
			element(
				"p",
				`Tên đang dùng: ${doc.patient_name || "(chưa đọc được)"}; ` +
					`độ tin cậy OCR: ${confidenceText}; trang: ${doc.patient_name_page || "?"}; ` +
					`vùng nhận diện: ${doc.patient_name_bbox || "null"}`
			)
		);
		if (doc.patient_name_needs_review) {
			const warn = element(
				"p",
				"⚠️ Tên OCR độ tin cậy thấp/chưa xác nhận: sửa hoặc xác nhận tên (kèm lý do ở ô trên) trước khi tiếp tục và lập chứng từ."
			);
			warn.style.color = "#b42318";
			patientBox.append(warn);
		}
		if (canReview && ["OCR Review", "Matching", "Safety Review", "Ready"].includes(state)) {
			const nameInput = element("input");
			nameInput.type = "text";
			nameInput.className = "form-control";
			nameInput.value = doc.patient_name || "";
			nameInput.placeholder = "Nhập/sửa tên bệnh nhân đối chiếu đơn gốc...";
			patientBox.append(nameInput);
			patientBox.append(
				button("Lưu tên bệnh nhân (dùng ô Lý do ở trên)", () => {
					const reason = takeReason(true);
					if (reason === null) return null;
					return action("update_patient_name", {
						patient_name: nameInput.value.trim(),
						reason,
					});
				})
			);
		}
		root.append(patientBox);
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
							"BBox chuẩn hóa hiển thị trong từng dòng; trình xem PDF dùng trang gốc, không giả lập crop."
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
				preview.append(element("pre", `PDF text-layer (untrusted):\n${page.text_layer}`));
		}
		pageSelect.onchange = renderPage;
		renderPage();
		for (const row of doc.items || []) {
			const card = element("fieldset");
			card.style.cssText = "border:1px solid #ddd;padding:10px;margin:8px 0";
			card.append(
				element(
					"legend",
					`Dòng ${row.idx} — Trang ${row.page || "?"} — ${
						row.reviewed ? "Đã review" : "Chưa review"
					}`
				)
			);
			card.append(
				element(
					"p",
					`Confidence: ${row.field_confidence || "null"}; BBox: ${row.bbox || "null"}`
				)
			);
			// #104/#105: prescribed drug vs dispensed item stay separate concepts.
			if (["Matching", "Safety Review", "Ready"].includes(state)) {
				const stockBits = [
					`Thuốc trên đơn: ${row.extracted_drug_name || "?"} — SL kê: ${
						row.qty ?? "?"
					} (${row.dosage_instruction || ""})`,
					`Thuốc cấp phát đã chọn: ${row.matched_item || "Chưa chọn"}`,
				];
				if (row.matched_item) {
					stockBits.push(
						`Khớp: ${row.match_status || "?"} (${row.match_score ?? "?"}%) — ${
							row.match_reason || ""
						}`
					);
					stockBits.push(
						`Tồn khả dụng: ${row.available_qty ?? "?"} — Trạng thái: ${
							row.stock_status || "Unknown"
						}` + (row.shortage_qty ? ` — Thiếu: ${row.shortage_qty}` : "")
					);
					if (row.suggested_batch)
						stockBits.push(
							`Lô FEFO gợi ý: ${row.suggested_batch} (hạn ${
								row.batch_expiry || "?"
							})`
						);
					if (row.serial_no) stockBits.push(`Serial gợi ý:\n${row.serial_no}`);
				}
				for (const line of stockBits) {
					const p = element("p", line);
					p.style.cssText = "white-space:pre-wrap;margin:4px 0";
					card.append(p);
				}
				card.append(
					element(
						"p",
						"Lý do thay thuốc (bắt buộc nếu chọn mặt hàng khác kết quả khớp tự động):"
					)
				);
				const subReason = element("input");
				subReason.type = "text";
				subReason.className = "form-control";
				subReason.value = row.substitution_reason || "";
				subReason.placeholder =
					"VD: thuốc theo đơn hết hàng, chọn thuốc còn tồn do dược sĩ đánh giá...";
				subReason.disabled = !canReview || state !== "Matching";
				card.append(subReason);
				let candidates = [];
				try {
					candidates = row.candidate_items ? JSON.parse(row.candidate_items) : [];
				} catch {
					candidates = [];
				}
				if (Array.isArray(candidates) && candidates.length) {
					card.append(
						element(
							"p",
							"Ứng viên (gợi ý từ đối chiếu danh mục/RAG — hệ thống không tự chọn thuốc thay thế):"
						)
					);
					const select = element("select");
					select.className = "form-control";
					const placeholder = element("option", "— Chọn thuốc cấp phát —");
					placeholder.value = "";
					select.append(placeholder);
					for (const cand of candidates) {
						const code = cand.item_code || "";
						if (!code) continue;
						const label =
							`${cand.item_name || code} (${code})` +
							` — ${cand.source_label || cand.source || "AI"}` +
							(cand.stock_status
								? ` — tồn ${cand.available_qty ?? "?"} (${cand.stock_status}` +
								  (cand.shortage_qty ? `, thiếu ${cand.shortage_qty}` : "") +
								  ")"
								: "") +
							(cand.fefo_batch
								? ` — lô ${cand.fefo_batch} (hạn ${cand.fefo_expiry || "?"})`
								: "") +
							(cand.rag_score != null ? ` — RAG ${cand.rag_score}` : "");
						const option = element("option", label);
						option.value = code;
						if (code === row.matched_item) option.selected = true;
						select.append(option);
						const detail = element(
							"p",
							label +
								(cand.citation
									? ` — Nguồn: ${
											cand.citation.title || cand.citation.document || ""
									  } đoạn ${cand.citation.chunk_index ?? "?"}`
									: "") +
								(Array.isArray(cand.reasons) && cand.reasons.length
									? ` — Lý do khớp: ${cand.reasons.join("; ")}`
									: "")
						);
						detail.style.cssText = "margin:2px 0;color:#444";
						card.append(detail);
					}
					select.disabled = !canReview || state !== "Matching";
					select.onchange = async () => {
						const chosen = select.value;
						if (!chosen || chosen === row.matched_item) return;
						select.disabled = true;
						error.textContent = "Đang lưu lựa chọn thuốc cấp phát...";
						try {
							const items = (doc.items || []).map((item) => ({
								name: item.name,
								extracted_drug_name: item.extracted_drug_name,
								dosage_instruction: item.dosage_instruction,
								qty: item.qty,
								matched_item:
									item.name === row.name ? chosen : item.matched_item || "",
								serial_no: item.name === row.name ? "" : item.serial_no || "",
								resolution_status: item.resolution_status,
								resolution_reason: item.resolution_reason,
								substitution_reason:
									item.name === row.name
										? subReason.value.trim()
										: item.substitution_reason || "",
								uom: item.uom,
							}));
							const saved = await call(
								"pharma_supply_chain.api.portal.update_prescription_scan",
								{ name: doc.name, items: JSON.stringify(items) }
							);
							updated(saved);
						} catch (err) {
							error.textContent =
								err.message || "Không thể lưu lựa chọn thuốc; tải lại phiên quét.";
							select.disabled = false;
						}
					};
					card.append(select);
					card.append(
						element(
							"p",
							"Có thể tìm/nhập tay mã thuốc khác ở phần chọn thuốc; đổi thuốc cấp phát sẽ phải chạy lại Safety Review."
						)
					);
				} else if (state === "Matching") {
					card.append(
						element(
							"p",
							"Chưa có ứng viên còn tồn cho dòng này — tìm/nhập tay ở phần chọn thuốc bên dưới."
						)
					);
				}
			}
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
					button("Lưu review dòng", () =>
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
		// #106: findings come only from approved rules/evidence; RAG text
		// (shown in the assessment HTML) is reference only, never a finding.
		const findingsBox = element("fieldset");
		findingsBox.style.cssText = "border:1px solid #ddd;padding:10px;margin:10px 0";
		findingsBox.append(element("legend", "Findings tương tác (rule/evidence đã duyệt)"));
		findingsBox.append(
			element(
				"p",
				"Đoạn trích RAG nếu có chỉ là tài liệu tham khảo cho dược sĩ đối chiếu hoạt chất đã chọn; hệ thống không dùng RAG để tạo finding hay kết luận an toàn."
			)
		);
		const findingsList = element("div", "Đang tải findings...");
		findingsBox.append(findingsList);
		root.append(findingsBox);
		(async () => {
			let findings;
			try {
				findings = await call("pharma_supply_chain.finding_workflow.get_scan_findings", {
					scan: doc.name,
				});
			} catch {
				findingsList.textContent =
					"Không tải được findings (quyền truy cập hoặc lỗi máy chủ); tải lại trạng thái để thử lại.";
				return;
			}
			findingsList.replaceChildren();
			if (!Array.isArray(findings) || !findings.length) {
				findingsList.append(
					element(
						"p",
						assessmentStatus === "Assessed"
							? "Chưa có finding nào trên các thuốc đã chọn. Không có finding không đồng nghĩa không có nguy cơ."
							: "Chưa có finding vì chưa đánh giá đủ dữ liệu (Not Assessed). Không kết luận phối hợp an toàn."
					)
				);
				return;
			}
			for (const finding of findings) {
				const card = element("fieldset");
				card.style.cssText = "border:1px solid #ccc;padding:8px;margin:6px 0";
				card.append(
					element(
						"legend",
						`${finding.severity || "?"} — ${
							finding.ingredient_a_name || finding.ingredient_a
						} + ${finding.ingredient_b_name || finding.ingredient_b} — ${
							finding.status || "?"
						}`
					)
				);
				for (const line of [
					`Khuyến nghị: ${finding.recommendation || "(không có)"}`,
					`Nguồn: ${finding.source || "?"}${
						finding.source_version ? ` (phiên bản ${finding.source_version})` : ""
					}; bằng chứng: ${finding.evidence_names || "—"}`,
					`Rule: ${finding.rule || "?"}`,
					finding.acknowledged_by
						? `Đã ghi nhận bởi ${finding.acknowledged_by} lúc ${
								finding.acknowledged_on || "?"
						  }: ${finding.acknowledgement_note || ""}`
						: "",
					finding.resolved_by
						? `Đã giải quyết bởi ${finding.resolved_by} lúc ${
								finding.resolved_on || "?"
						  }`
						: "",
				]) {
					if (line) card.append(element("p", line));
				}
				if (canReview && ["Open", "Escalated"].includes(finding.status || "")) {
					const note = element("input");
					note.type = "text";
					note.className = "form-control";
					note.placeholder = "Ghi chú quyết định (bắt buộc)...";
					card.append(note);
					for (const [actionName, label] of [
						["acknowledge", "Xác nhận đã biết"],
						["escalate", "Chuyển cấp"],
						["resolve", "Giải quyết"],
					]) {
						card.append(
							button(label, async () => {
								const noteValue = note.value.trim();
								if (!noteValue) {
									error.textContent =
										"Cần ghi chú quyết định cho finding trước khi cập nhật.";
									return;
								}
								try {
									await call(
										`pharma_supply_chain.finding_workflow.${actionName}_finding`,
										{ finding: finding.name, note: noteValue }
									);
									updated(
										await call(
											"pharma_supply_chain.api.portal.get_prescription_scan",
											{ name: doc.name }
										)
									);
								} catch (err) {
									error.textContent =
										err.message || "Không thể cập nhật finding.";
								}
							})
						);
					}
				}
				findingsList.append(card);
			}
		})();
	};
})();
