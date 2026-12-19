/* Human review and decision panel for Desk Prescription Scan. OCR text is always rendered as text. */
(function () {
	function el(tag, text, cls) {
		const node = document.createElement(tag);
		if (text !== undefined && text !== null) node.textContent = String(text);
		if (cls) node.className = cls;
		return node;
	}
	function add(parent, tag, text, cls) {
		const node = el(tag, text, cls);
		parent.append(node);
		return node;
	}
	function safeJson(value, fallback) {
		try {
			return typeof value === "string" ? JSON.parse(value || "") : value || fallback;
		} catch (_err) {
			return fallback;
		}
	}
	function safeText(value, fallback) {
		return value === undefined || value === null || value === ""
			? fallback || "—"
			: String(value);
	}
	function displayLabel(value) {
		const labels = {
			Open: "Chưa xử lý",
			Acknowledged: "Đã ghi nhận",
			Escalated: "Đã chuyển cấp",
			Resolved: "Đã giải quyết",
			Minor: "Nhẹ",
			Moderate: "Trung bình",
			Major: "Nghiêm trọng",
			Contraindicated: "Chống chỉ định",
			Manual: "Chọn thủ công",
			Exact: "Khớp chính xác",
			Matched: "Đã đối chiếu",
			Suggested: "Có gợi ý",
			Unmatched: "Chưa đối chiếu",
			"Not Assessed": "Chưa được đánh giá",
		};
		return labels[value] || safeText(value);
	}
	function button(label, fn, primary) {
		const b = el("button", label, "rxr-btn" + (primary ? " rxr-primary" : ""));
		b.type = "button";
		b.addEventListener("click", fn);
		return b;
	}
	function installStyles() {
		if (document.getElementById("rxr-styles")) return;
		const css = el("style");
		css.id = "rxr-styles";
		css.textContent =
			".rxr{color:#172b4d;font-size:13px}.rxr *{box-sizing:border-box}.rxr-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:2px 0 12px}.rxr-head h3{font-size:18px;margin:0}.rxr-pill{background:#eaf2ff;color:#175bb5;border-radius:99px;padding:5px 10px;font-weight:700}.rxr-steps{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;list-style:none;padding:0;margin:0 0 12px}.rxr-step{border:1px solid #dbe4ee;border-radius:7px;padding:8px;color:#64748b;background:#f8fafc;font-size:11px}.rxr-step.active{background:#eef6ff;color:#124f9a;border-color:#77aef7;font-weight:700}.rxr-step.done{background:#f0fbf5;color:#17613a;border-color:#9ed8bd}.rxr-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.rxr-card{border:1px solid #dbe4ee;border-radius:8px;background:#fff;padding:12px;margin:0 0 10px;min-width:0}.rxr-card h4{font-size:14px;margin:0 0 9px;color:#183b63}.rxr-muted{color:#64748b;font-size:12px}.rxr-alert{border:1px solid #f2c98c;background:#fff8e8;color:#774500;border-radius:7px;padding:9px 11px;margin:7px 0;white-space:pre-wrap}.rxr-error{border-color:#f4b4b4;background:#fff1f0;color:#8b1e1e}.rxr-row{display:flex;align-items:center;gap:7px;flex-wrap:wrap}.rxr-btn{border:1px solid #cbd5e1;background:#fff;color:#17436f;border-radius:5px;padding:7px 10px;cursor:pointer;font-weight:600}.rxr-btn:hover{background:#f2f7fc}.rxr-btn:disabled{opacity:.55;cursor:wait}.rxr-primary{background:#1473e6;border-color:#1473e6;color:#fff}.rxr-primary:hover{background:#0d5fc4;color:#fff}.rxr-field{display:block;margin:7px 0}.rxr-field label{display:block;font-weight:600;margin-bottom:4px}.rxr-input,.rxr-textarea{width:100%;border:1px solid #cbd5e1;border-radius:5px;padding:8px;background:#fff;color:#172b4d}.rxr-textarea{min-height:54px;resize:vertical}.rxr-table-wrap{overflow:auto}.rxr-table{width:100%;border-collapse:collapse;min-width:700px}.rxr-table th,.rxr-table td{border-bottom:1px solid #e5eaf0;padding:7px;text-align:left;vertical-align:top}.rxr-table th{background:#f6f9fc;color:#41566e;font-size:11px}.rxr-tag{display:inline-block;border-radius:99px;padding:3px 7px;background:#eef2f7;font-size:11px}.rxr-good{background:#e8f7ee;color:#17613a}.rxr-warn{background:#fff1db;color:#845400}.rxr-bad{background:#fde8e7;color:#8b1e1e}.rxr-pre{white-space:pre-wrap;max-height:180px;overflow:auto;background:#f6f8fb;border-radius:5px;padding:9px;font-family:ui-monospace,monospace;font-size:12px}.rxr-preview{position:relative;display:inline-block;max-width:100%;margin:8px 0}.rxr-preview img{display:block;max-width:100%;max-height:400px;border:1px solid #dbe4ee;border-radius:5px}.rxr-box{position:absolute;pointer-events:none;border:2px solid #df3a3a;background:#df3a3a12}.rxr-find{border:1px solid #dbe4ee;border-radius:6px;padding:9px;margin:7px 0}.rxr-find.rxr-bad{border-color:#e9a6a1;background:#fffafa}.rxr-find h5{margin:0 0 5px}.rxr-details summary{cursor:pointer;font-weight:600;color:#36516f}@media(max-width:760px){.rxr-grid{grid-template-columns:1fr}.rxr-steps{grid-template-columns:1fr 1fr}.rxr-step:last-child{grid-column:span 2}.rxr-head{align-items:flex-start;flex-direction:column}}";
		css.textContent +=
			".rxr{font-size:16px;line-height:1.55}.rxr-muted,.rxr-step,.rxr-tag{font-size:14px}.rxr-card h4{font-size:16px}.rxr-input,.rxr-textarea,.rxr-btn{font:inherit;min-height:44px}.rxr-btn:focus-visible{outline:3px solid #1473e6;outline-offset:2px}";
		document.head.append(css);
	}
	function stripHtml(value) {
		return (
			new DOMParser().parseFromString(String(value || ""), "text/html").body.textContent ||
			""
		);
	}
	window.PharmaScanReview = {
		missingSkipReasons(rows) {
			return (rows || []).flatMap((row, index) =>
				row.resolution_status === "Skipped" && !(row.resolution_reason || "").trim()
					? [index + 1]
					: []
			);
		},
		unresolvedRows(doc) {
			return (doc.items || []).flatMap((row, index) =>
				!row.matched_item &&
				!(row.resolution_status === "Skipped" && (row.resolution_reason || "").trim())
					? [
							`Dòng ${index + 1}: ${
								row.resolution_status === "Skipped"
									? "chưa ghi lý do bỏ qua"
									: "chưa chốt mã thuốc"
							}`,
					  ]
					: []
			);
		},
		changedFields(doc, row, index) {
			const ocr = safeJson(doc.ocr_result_json, {}) || {};
			const audit = safeJson(doc.review_audit, []) || [];
			const initial =
				(ocr.items && ocr.items[index]) ||
				(
					(Array.isArray(audit) &&
						audit.find(
							(entry) => entry.action === "correction" && Array.isArray(entry.before)
						)) ||
					{}
				).before?.[index];
			const changes = [];
			if (initial) {
				const text = (value) =>
					String(value || "")
						.replace(/\s+/g, " ")
						.trim();
				if (text(initial.extracted_drug_name) !== text(row.extracted_drug_name))
					changes.push("Tên thuốc");
				if (Number(initial.qty) !== Number(row.qty)) changes.push("Số lượng");
				if (text(initial.dosage_instruction) !== text(row.dosage_instruction))
					changes.push("Liều dùng");
			}
			if (row.match_status === "Manual" && row.matched_item) changes.push("Thuốc cấp phát");
			if (row.resolution_status === "Skipped") changes.push("Bỏ qua dòng");
			return changes;
		},
		rowAppearance(isSkipped, changed) {
			if (isSkipped)
				return {
					className: "scan-row-skipped",
					style: "background:#f1f5f9;border-left:4px solid #64748b;",
				};
			if (changed)
				return {
					className: "scan-row-changed",
					style: "background:#eff6ff;border-left:4px solid #2563eb;",
				};
			return { className: "", style: "" };
		},
	};
	function renderOcrOnly(root, doc, call, updated, canReview) {
		root.replaceChildren();
		const pendingRows = [];
		let pendingPatient = null;
		let saving = false;
		const wrap = add(root, "section", undefined, "rxr");
		const state = doc.workflow_state || "Pending";
		const scanOcr = safeJson(doc.ocr_result_json, {}) || {};
		const extractedPatientName = scanOcr.patient_name || "";
		const extractedConfidence =
			scanOcr.patient_name_confidence == null
				? doc.patient_name_confidence
				: scanOcr.patient_name_confidence;
		const extractedPage = scanOcr.patient_name_page || doc.patient_name_page;
		const normalizeName = (value) =>
			String(value || "")
				.replace(/\s+/g, " ")
				.trim()
				.toLocaleLowerCase();
		const nameMismatch = Boolean(
			extractedPatientName &&
				normalizeName(extractedPatientName) !== normalizeName(doc.patient_name)
		);
		const reviewAudit = safeJson(doc.review_audit, []) || [];
		const nameReviewSaved =
			Array.isArray(reviewAudit) &&
			reviewAudit.some(
				(entry) =>
					entry.action === "patient_name_correction" &&
					(entry.after || {}).patient_name === (doc.patient_name || "")
			);
		let requiresNameConfirmation = Boolean(
			doc.patient_name_needs_review || (nameMismatch && !nameReviewSaved)
		);
		const canEdit =
			canReview &&
			["OCR Review", "Matching"].includes(state) &&
			!doc.prescription &&
			!doc.sales_invoice;
		add(wrap, "h4", "Đối chiếu dữ liệu OCR với danh mục thuốc");
		const error = add(wrap, "div", "", "rxr-alert rxr-error");
		error.hidden = true;
		const showErrorUnderButton = (sourceButton, message) => {
			error.textContent = message;
			error.hidden = false;
			sourceButton.insertAdjacentElement("afterend", error);
		};
		const patient = add(wrap, "section", undefined, "rxr-card");
		add(patient, "h4", "Xác nhận tên bệnh nhân");
		const confidenceText =
			(extractedConfidence == null
				? ""
				: Math.round(Number(extractedConfidence) * 100) + "%") +
			(extractedPage ? " · trang " + extractedPage : "");
		if (canEdit) {
			add(
				patient,
				"div",
				"AI đọc được: " +
					safeText(extractedPatientName, "chưa đọc được") +
					(confidenceText ? " · " + confidenceText : "") +
					(requiresNameConfirmation ? " · cần xác nhận" : ""),
				"rxr-muted"
			);
			if (nameMismatch)
				add(
					patient,
					"div",
					nameReviewSaved
						? "Dược sĩ đã xác nhận dùng tên hiện tại; vẫn có thể cập nhật và lưu lại khi cần."
						: "Tên AI đọc được khác tên bệnh nhân đã có. Hãy đối chiếu ảnh đơn, sửa ô bên dưới rồi xác nhận.",
					"rxr-alert"
				);
			const nameLabel = add(patient, "label", undefined, "rxr-field");
			add(nameLabel, "span", "Tên bệnh nhân (đã điền từ OCR, có thể chỉnh sửa)");
			const nameInput = add(nameLabel, "input", undefined, "rxr-input");
			nameInput.value = doc.patient_name || extractedPatientName || "";
			nameInput.maxLength = 140;
			const confirmRow = add(patient, "label", undefined, "rxr-row");
			const confirmation = add(confirmRow, "input");
			confirmation.type = "checkbox";
			confirmation.style.width = "auto";
			add(confirmRow, "span", "Tôi xác nhận đã đối chiếu tên bệnh nhân với đơn gốc.");
			pendingPatient = {
				getValues() {
					if (!requiresNameConfirmation && nameInput.value.trim() === doc.patient_name)
						return null;
					if (!nameInput.value.trim() || !confirmation.checked) {
						nameInput.focus();
						throw new Error("Điền tên bệnh nhân và đánh dấu xác nhận đã đối chiếu.");
					}
					return { patient_name: nameInput.value.trim(), confirmed: 1 };
				},
			};
			patient.append(
				button(
					"Lưu tên bệnh nhân",
					async (event) => {
						const sourceButton = event.currentTarget;
						error.hidden = true;
						if (!nameInput.value.trim() || !confirmation.checked) {
							showErrorUnderButton(
								sourceButton,
								"Điền tên bệnh nhân và đánh dấu xác nhận đã đối chiếu."
							);
							return;
						}
						if (saving) {
							showErrorUnderButton(sourceButton, "Đang lưu OCR, vui lòng chờ.");
							return;
						}
						try {
							saving = true;
							sourceButton.disabled = true;
							const result = await call(
								"pharma_supply_chain.scan_review.update_patient_name",
								{
									name: doc.name,
									expected_modified: doc.modified,
									patient_name: nameInput.value.trim(),
									confirmed: 1,
								}
							);
							if (result) {
								doc = result;
								requiresNameConfirmation = false;
								await updated(result, { preserveEdits: true });
								sourceButton.textContent = "Lưu tên bệnh nhân";
							}
						} catch (err) {
							showErrorUnderButton(
								sourceButton,
								(err && err.message) || "Không lưu được tên bệnh nhân."
							);
						} finally {
							saving = false;
							sourceButton.disabled = false;
						}
					},
					Boolean(doc.patient_name_needs_review)
				)
			);
		} else {
			add(
				patient,
				"div",
				"AI đọc được: " +
					safeText(extractedPatientName, "chưa đọc được") +
					(confidenceText ? " · " + confidenceText : ""),
				"rxr-muted"
			);
			add(
				patient,
				"div",
				"Tên đang dùng: " + safeText(doc.patient_name, "chưa có"),
				"rxr-muted"
			);
			if (nameMismatch || doc.patient_name_needs_review)
				add(patient, "div", "Tên bệnh nhân cần Dược sĩ xác nhận.", "rxr-alert");
		}
		if (String(doc.prescription_image || "").startsWith("/private/files/")) {
			const evidence = add(wrap, "details", undefined, "rxr-card rxr-details");
			add(evidence, "summary", "Ảnh đơn gốc để đối chiếu OCR");
			if (doc.source_file_mime === "application/pdf") {
				const frame = add(evidence, "iframe");
				frame.title = "Đơn thuốc gốc";
				frame.src = doc.prescription_image;
				frame.style.cssText =
					"width:min(760px,100%);height:380px;border:1px solid #dbe4ee";
			} else {
				const image = add(evidence, "img");
				image.src = doc.prescription_image;
				image.alt = "Ảnh đơn thuốc gốc";
				image.style.cssText =
					"display:block;max-width:100%;max-height:460px;border:1px solid #dbe4ee;border-radius:5px";
			}
		}
		if (doc.raw_ocr_text) {
			const details = add(wrap, "details", undefined, "rxr-card rxr-details");
			add(details, "summary", "Xem văn bản OCR gốc");
			add(details, "pre", doc.raw_ocr_text, "rxr-pre");
		}
		const rows = doc.items || [];
		if (!rows.length) add(wrap, "div", "OCR chưa trích xuất được dòng thuốc.", "rxr-alert");
		rows.forEach((row, index) => {
			const card = add(wrap, "section", undefined, "rxr-card");
			add(card, "h4", `Dòng ${index + 1}`);
			const grid = add(card, "div", undefined, "rxr-grid");
			const nameField = add(grid, "label", undefined, "rxr-field");
			add(nameField, "span", "Tên thuốc đọc từ đơn");
			const nameInput = add(nameField, "input", undefined, "rxr-input");
			nameInput.value = row.extracted_drug_name || "";
			nameInput.disabled = !canEdit;
			const picker = add(grid, "div", undefined, "rxr-field");
			add(picker, "label", "Chọn và tìm thuốc trong danh mục");
			const search = add(picker, "input", undefined, "rxr-input");
			search.type = "search";
			search.placeholder = "Tìm mã, tên, hoạt chất hoặc hàm lượng...";
			search.disabled = !canEdit;
			const select = add(picker, "select", undefined, "rxr-input");
			select.disabled = !canEdit;
			const suggestionGroup = add(picker, "div", undefined, "rxr-suggestion-group");
			const suggestionTitle = add(
				suggestionGroup,
				"label",
				"Chọn thuốc gợi ý AI/RAG",
				"rxr-suggest-title"
			);
			const suggestionSelect = add(suggestionGroup, "select", undefined, "rxr-input");
			suggestionSelect.disabled = !canEdit;
			const suggestionNote = add(
				suggestionGroup,
				"div",
				"Chọn một thuốc gợi ý để xem ghi chú AI/RAG.",
				"rxr-suggest-note rxr-muted"
			);
			const stock = add(picker, "div", "", "rxr-muted");
			let selectedCode = row.review_selected_item || row.matched_item || "";
			let candidateRows = safeJson(row.candidate_items, []) || [];
			if (!Array.isArray(candidateRows)) candidateRows = [];
			const hasSuggestionChoices = candidateRows.some((item) => item && item.item_code);
			suggestionGroup.style.display = hasSuggestionChoices ? "" : "none";
			let optionRows = [];
			let searchTimer = null;
			let requestSeq = 0;
			function showCandidateNote(candidate) {
				suggestionNote.replaceChildren();
				if (!candidate) {
					add(suggestionNote, "div", "Chọn một thuốc gợi ý để xem ghi chú AI/RAG.");
					return;
				}
				add(suggestionNote, "strong", candidate.source_label || "Ghi chú AI/RAG");
				const reasons = Array.isArray(candidate.reasons)
					? candidate.reasons.filter(Boolean)
					: [];
				const reasonLabel = (reason) => {
					if (reason === "Exact normalized item name")
						return "Tên thuốc trùng với tên chuẩn hóa trong danh mục.";
					if (reason === "Ingredient, strength and dosage form match")
						return "Khớp hoạt chất, hàm lượng và dạng bào chế.";
					if (reason === "Strength conflict with catalog item")
						return "Hàm lượng không khớp với mặt hàng trong danh mục.";
					if (reason === "Missing strength/form identity for auto-match")
						return "Chưa đủ thông tin hàm lượng hoặc dạng bào chế để tự động xác nhận.";
					if (reason === "Exact barcode") return "Mã vạch trùng khớp.";
					if (reason === "Exact item code") return "Mã thuốc trùng khớp.";
					const synonym = reason.match(/^Approved ingredient synonym resolves to (.+)$/);
					if (synonym)
						return `Tên đồng nghĩa đã duyệt khớp với hoạt chất ${synonym[1]}.`;
					const fuzzy = reason.match(/^Fuzzy name similarity ([0-9.]+)$/);
					if (fuzzy)
						return `Tên thuốc gần giống (điểm tương đồng ${Math.round(
							Number(fuzzy[1]) * 100
						)}%).`;
					return reason;
				};
				if (reasons.length)
					add(
						suggestionNote,
						"div",
						`Giải thích đối chiếu: ${reasons.map(reasonLabel).join("; ")}`
					);
				if (
					candidate.score !== undefined &&
					candidate.score !== null &&
					candidate.score !== "" &&
					Number.isFinite(Number(candidate.score))
				) {
					add(
						suggestionNote,
						"div",
						`Điểm đối chiếu danh mục: ${Number(
							candidate.score
						)}/100 (chỉ để tham khảo, không phải độ chính xác OCR).`
					);
				}
				if (candidate.rag_excerpt) {
					const citationTitle = candidate.citation && candidate.citation.title;
					add(
						suggestionNote,
						"div",
						`${citationTitle ? `Nguồn: ${citationTitle}. ` : "Nguồn RAG. "}${
							candidate.rag_excerpt
						}`
					);
				}
				if (Number.isFinite(Number(candidate.rag_score)))
					add(
						suggestionNote,
						"div",
						`Mức liên quan của kết quả RAG: ${Math.round(
							Number(candidate.rag_score) * 100
						)}% (tham khảo).`
					);
				if (
					!reasons.length &&
					!candidate.rag_excerpt &&
					!candidate.match_via &&
					!(
						candidate.score !== undefined &&
						candidate.score !== null &&
						candidate.score !== "" &&
						Number.isFinite(Number(candidate.score))
					)
				) {
					add(suggestionNote, "div", "Không có giải thích chi tiết cho gợi ý này.");
				}
			}
			function renderOptions(items) {
				optionRows = items || [];
				select.replaceChildren();
				const placeholder = add(select, "option", "-- Chọn mặt hàng còn tồn --");
				placeholder.value = "";
				optionRows.forEach((item) => {
					const label = `${item.item_code} — ${item.item_name}${
						item.pharma_strength ? ` (${item.pharma_strength})` : ""
					}${item.pharma_is_prescription_drug ? " [ETC]" : ""}`;
					const option = add(
						select,
						"option",
						`${label} (Tồn: ${Number(item.available_qty || 0)} ${
							item.stock_uom || ""
						})`
					);
					option.value = item.item_code;
					option.dataset.label = label;
				});
				const suggestionCodes = new Set(
					candidateRows.map((item) => item.item_code).filter(Boolean)
				);
				optionRows.forEach((item) => {
					if (suggestionCodes.has(item.item_code)) {
						const option = select.querySelector(
							`option[value="${CSS.escape(item.item_code)}"]`
						);
						if (option && !option.textContent.includes("AI/RAG"))
							option.textContent = "AI/RAG gợi ý · " + option.textContent;
					}
				});
				suggestionSelect.replaceChildren();
				const suggestionPlaceholder = add(
					suggestionSelect,
					"option",
					"-- Chọn thuốc gợi ý AI/RAG --"
				);
				suggestionPlaceholder.value = "";
				candidateRows.forEach((candidate) => {
					if (!candidate.item_code) return;
					const label = `${candidate.item_code} — ${
						candidate.item_name || candidate.item_code
					}${candidate.pharma_strength ? ` (${candidate.pharma_strength})` : ""}`;
					let option = Array.from(select.options).find(
						(item) => item.value === candidate.item_code
					);
					if (!option) {
						option = add(
							select,
							"option",
							`${label}${
								candidate.available_qty != null
									? ` (Tồn: ${Number(candidate.available_qty || 0)} ${
											candidate.stock_uom || ""
									  })`
									: ""
							}`
						);
						option.value = candidate.item_code;
						option.dataset.label = label;
					}
					const suggestionOption = add(
						suggestionSelect,
						"option",
						`${label}${
							candidate.available_qty != null
								? ` · Tồn ${Number(candidate.available_qty || 0)} ${
										candidate.stock_uom || ""
								  }`
								: ""
						}`
					);
					suggestionOption.value = candidate.item_code;
				});
				if (
					selectedCode &&
					!optionRows.some((item) => item.item_code === selectedCode) &&
					!candidateRows.some((item) => item.item_code === selectedCode)
				) {
					const option = add(
						select,
						"option",
						selectedCode + " (không còn trong danh sách hàng tồn)"
					);
					option.value = selectedCode;
				}
				select.value = selectedCode;
				suggestionSelect.value = selectedCode;
				const selected =
					optionRows.find((item) => item.item_code === selectedCode) ||
					candidateRows.find((item) => item.item_code === selectedCode);
				if (selected) {
					search.value =
						select.options[select.selectedIndex].dataset.label || selected.item_name;
					stock.textContent =
						selected.available_qty === null || selected.available_qty === undefined
							? "Tồn kho: chưa xác định"
							: `Tồn kho: ${Number(selected.available_qty)} ${
									selected.stock_uom || ""
							  }`;
				} else {
					stock.textContent = selectedCode
						? "Mặt hàng hiện không còn trong danh sách có tồn kho; tìm mặt hàng khác."
						: "";
				}
				showCandidateNote(candidateRows.find((item) => item.item_code === selectedCode));
			}
			async function searchItems(query) {
				const currentSeq = ++requestSeq;
				try {
					const result = await call(
						"pharma_supply_chain.api.portal.search_invoice_items",
						{
							search: query || "",
							limit: 20,
							start: 0,
						}
					);
					if (currentSeq !== requestSeq) return;
					renderOptions((result && result.items) || []);
				} catch (err) {
					if (currentSeq === requestSeq)
						stock.textContent =
							"Không tải được danh sách hàng tồn: " +
							((err && err.message) || "lỗi");
				}
			}
			search.addEventListener("input", () => {
				clearTimeout(searchTimer);
				searchTimer = setTimeout(() => searchItems(search.value.trim()), 300);
			});
			select.addEventListener("change", () => {
				selectedCode = select.value || "";
				suggestionSelect.value = selectedCode;
				const selected = optionRows.find((item) => item.item_code === selectedCode);
				stock.textContent = selected
					? `Tồn kho: ${Number(selected.available_qty || 0)} ${selected.stock_uom || ""}`
					: "";
				if (selected)
					search.value =
						select.options[select.selectedIndex].dataset.label || selected.item_name;
				showCandidateNote(candidateRows.find((item) => item.item_code === selectedCode));
			});
			suggestionSelect.addEventListener("change", () => {
				selectedCode = suggestionSelect.value || "";
				select.value = selectedCode;
				const candidate = candidateRows.find((item) => item.item_code === selectedCode);
				if (candidate) {
					search.value = `${candidate.item_code} — ${
						candidate.item_name || candidate.item_code
					}${candidate.pharma_strength ? ` (${candidate.pharma_strength})` : ""}`;
					stock.textContent = `Tồn kho: ${Number(candidate.available_qty || 0)} ${
						candidate.stock_uom || ""
					}`;
				} else {
					stock.textContent = "";
				}
				showCandidateNote(candidate);
			});
			const qtyField = add(grid, "label", undefined, "rxr-field");
			add(qtyField, "span", "Số lượng");
			const qtyInput = add(qtyField, "input", undefined, "rxr-input");
			qtyInput.type = "number";
			qtyInput.min = "0.001";
			qtyInput.step = "any";
			qtyInput.value = row.qty == null ? "" : row.qty;
			qtyInput.disabled = !canEdit;
			const doseField = add(grid, "label", undefined, "rxr-field");
			add(doseField, "span", "Liều dùng");
			const doseInput = add(doseField, "input", undefined, "rxr-input");
			doseInput.value = row.dosage_instruction || "";
			doseInput.disabled = !canEdit;
			const reasonField = add(card, "label", undefined, "rxr-field");
			add(reasonField, "span", "Lý do xác nhận hoặc sửa OCR");
			const reasonInput = add(reasonField, "input", undefined, "rxr-input");
			reasonInput.placeholder = "Đối chiếu với đơn gốc / nhãn thuốc";
			reasonInput.value = row.review_reason || "";
			reasonInput.disabled = !canEdit;
			const currentValues = () => ({
				extracted_drug_name: nameInput.value.trim(),
				qty: qtyInput.value === "" ? null : Number(qtyInput.value),
				dosage_instruction: doseInput.value.trim(),
				review_reason: reasonInput.value.trim(),
				selected_item: selectedCode,
			});
			let savedValues = JSON.stringify(currentValues());
			let pendingSignature = savedValues;
			const validateValues = (values) => {
				if (
					!values.extracted_drug_name ||
					!Number.isFinite(values.qty) ||
					values.qty <= 0 ||
					!values.dosage_instruction ||
					!values.review_reason
				) {
					throw new Error(
						`Dòng ${index + 1}: nhập tên thuốc, số lượng, liều dùng và lý do hợp lệ.`
					);
				}
				const selected =
					optionRows.find((item) => item.item_code === selectedCode) ||
					candidateRows.find((item) => item.item_code === selectedCode);
				if (
					selectedCode &&
					selected &&
					selected.available_qty != null &&
					values.qty > Number(selected.available_qty)
				) {
					qtyInput.focus();
					throw new Error(
						`Dòng ${index + 1}: số lượng (${
							values.qty
						}) không được vượt quá tồn kho (${Number(
							selected.available_qty
						)}) của ${selectedCode}.`
					);
				}
				return values;
			};
			pendingRows.push({
				row_name: row.name,
				getValues() {
					const values = currentValues();
					pendingSignature = JSON.stringify(values);
					if (
						JSON.stringify(values) === savedValues &&
						(!row.needs_review || row.reviewed)
					)
						return null;
					values.review_reason ||=
						"Dược sĩ đối chiếu dữ liệu OCR với đơn gốc trước khi chuyển bước";
					return validateValues(values);
				},
				markSaved() {
					savedValues = pendingSignature;
					row.reviewed = 1;
				},
			});
			if (canEdit) {
				card.append(
					button(
						"Lưu dòng OCR",
						async (event) => {
							const sourceButton = event.currentTarget;
							error.hidden = true;
							if (saving) {
								showErrorUnderButton(sourceButton, "Đang lưu OCR, vui lòng chờ.");
								return;
							}
							try {
								const values = validateValues(currentValues());
								saving = true;
								sourceButton.disabled = true;
								const result = await call(
									"pharma_supply_chain.scan_review.review_line",
									{
										name: doc.name,
										expected_modified: doc.modified,
										row_name: row.name,
										values,
									}
								);
								if (result) {
									doc = result;
									savedValues = JSON.stringify(values);
									row.reviewed = 1;
									await updated(result, { preserveEdits: true });
									sourceButton.textContent = "Đã lưu dòng OCR";
								}
							} catch (err) {
								showErrorUnderButton(
									sourceButton,
									(err && err.message) || "Không lưu được dòng OCR."
								);
							} finally {
								saving = false;
								sourceButton.disabled = false;
							}
						},
						true
					)
				);
			}
			searchItems(selectedCode);
		});
		return {
			async savePending() {
				if (!canEdit) return doc;
				if (saving) throw new Error("Đang lưu OCR, vui lòng chờ rồi chuyển bước.");
				const lines = pendingRows
					.map((entry) => ({ row_name: entry.row_name, values: entry.getValues() }))
					.filter((entry) => entry.values);
				const patientValues = pendingPatient && pendingPatient.getValues();
				saving = true;
				try {
					if (patientValues) {
						doc = await call("pharma_supply_chain.scan_review.update_patient_name", {
							name: doc.name,
							expected_modified: doc.modified,
							...patientValues,
						});
						await updated(doc, { preserveEdits: true });
						requiresNameConfirmation = false;
					}
					if (lines.length) {
						doc = await call("pharma_supply_chain.scan_review.review_lines", {
							name: doc.name,
							expected_modified: doc.modified,
							lines,
						});
						pendingRows.forEach((entry) => entry.markSaved());
						await updated(doc, { preserveEdits: true });
					}
					return doc;
				} finally {
					saving = false;
				}
			},
		};
	}
	window.PharmaOCRReview = function (root, doc, call, updated, canReview, options) {
		const canCreateScan = !options || options.canCreateScan !== false;
		if (options && options.ocrOnly) {
			if (root && doc) {
				installStyles();
				return renderOcrOnly(root, doc, call, updated, canReview);
			}
			return;
		}
		if (!root || !doc) return;
		installStyles();
		root.replaceChildren();
		const state = doc.workflow_state || "Pending";
		const busy = ["Queued", "OCR Running"].includes(state);
		const linked = Boolean(doc.sales_invoice || doc.prescription);
		const canEdit =
			canReview &&
			Boolean(doc.ocr_attempt) &&
			!linked &&
			!["Queued", "OCR Running", "Invoiced"].includes(state);
		const wrap = add(root, "section", undefined, "rxr");
		const head = add(wrap, "div", undefined, "rxr-head");
		add(head, "h3", "Quét đơn thuốc AI");
		const labels = {
			Pending: "Tiếp nhận",
			Queued: "Đang chờ OCR",
			"OCR Running": "Đang quét",
			"OCR Review": "Kiểm tra OCR",
			Matching: "Đối chiếu thuốc",
			"Safety Review": "Rà soát an toàn",
			Ready: "Chờ xác minh",
			Verified: "Đã xác minh",
			Prescribed: "Đã tạo đơn",
			"Invoice Draft": "Hóa đơn nháp",
			Invoiced: "Đã lập hóa đơn",
			Failed: "Quét lỗi",
			Rejected: "Bị từ chối",
			Cancelled: "Đã hủy",
		};
		add(head, "span", labels[state] || state, "rxr-pill");
		const steps = add(wrap, "ol", undefined, "rxr-steps");
		const stepNames = [
			"Tiếp nhận",
			"Quét & OCR",
			"Đối chiếu tồn kho",
			"Rà soát an toàn",
			"Xác minh & chứng từ",
		];
		let active = 0;
		if (["Queued", "OCR Running", "OCR Review", "Failed"].includes(state)) active = 1;
		else if (state === "Matching") active = 2;
		else if (state === "Safety Review") active = 3;
		else if (["Ready", "Verified", "Prescribed", "Invoice Draft", "Invoiced"].includes(state))
			active = 4;
		stepNames.forEach((name, i) =>
			add(
				steps,
				"li",
				i + 1 + ". " + name,
				"rxr-step" + (i < active ? " done" : i === active ? " active" : "")
			)
		);
		const error = add(wrap, "div", "", "rxr-card rxr-error");
		error.hidden = true;
		async function invoke(method, args) {
			try {
				error.hidden = true;
				return await call(method, args || {});
			} catch (err) {
				error.textContent =
					(err && err.message) ||
					"Thao tác không thành công. Tải lại phiên quét rồi thử lại.";
				error.hidden = false;
				return null;
			}
		}
		async function transition(target, reason) {
			if (
				["Ready", "Cancelled", "Rejected"].includes(target) &&
				!String(reason || "").trim()
			) {
				error.textContent = "Nhập ghi chú hoặc lý do trước khi tiếp tục.";
				error.hidden = false;
				return;
			}
			const result = await invoke("pharma_supply_chain.scan_review.advance_review", {
				name: doc.name,
				expected_modified: doc.modified,
				target: target,
				reason: reason || "",
			});
			if (result) await updated(result);
		}
		function card(title) {
			const node = add(wrap, "section", undefined, "rxr-card");
			add(node, "h4", title);
			return node;
		}
		const grid = add(wrap, "div", undefined, "rxr-grid");
		const info = add(grid, "section", undefined, "rxr-card");
		add(info, "h4", "Thông tin đơn thuốc");
		add(info, "div", "Bệnh nhân: " + safeText(doc.patient_name, "Chưa nhận diện"));
		add(info, "div", "Khách hàng: " + safeText(doc.customer, "Chưa chọn"), "rxr-muted");
		add(
			info,
			"div",
			"Tệp: " + safeText((doc.prescription_image || "").split("/").pop(), "Chưa tải lên"),
			"rxr-muted"
		);
		add(
			info,
			"div",
			"Đồng ý xử lý: " + (Number(doc.consent_given) ? "Đã ghi nhận" : "Chưa ghi nhận"),
			"rxr-muted"
		);
		if (doc.ai_mode) add(info, "div", "Chế độ OCR: " + doc.ai_mode, "rxr-muted");
		if (doc.verified_by)
			add(
				info,
				"div",
				"Người xác minh: " +
					doc.verified_by +
					(doc.verified_on ? " · " + doc.verified_on : ""),
				"rxr-muted"
			);
		const links = add(info, "div", undefined, "rxr-row");
		if (doc.prescription)
			links.append(
				button("Mở đơn " + doc.prescription, () =>
					frappe.set_route("Form", "Prescription", doc.prescription)
				)
			);
		if (doc.sales_invoice)
			links.append(
				button("Mở hóa đơn " + doc.sales_invoice, () =>
					frappe.set_route("Form", "Sales Invoice", doc.sales_invoice)
				)
			);
		const safety = add(grid, "section", undefined, "rxr-card");
		add(safety, "h4", "Kết quả nhận dạng & an toàn");
		const interaction = doc.interaction_check_status || "Not Assessed";
		add(
			safety,
			"div",
			interaction === "Not Assessed"
				? "Tương tác thuốc chưa được đánh giá. Không có cảnh báo không đồng nghĩa là an toàn; dược sĩ cần rà soát trước khi xác minh."
				: "Tương tác đã được đánh giá bằng quy tắc đã duyệt.",
			"rxr-alert"
		);
		if (doc.ai_interaction_warning)
			add(
				safety,
				"div",
				stripHtml(doc.ai_interaction_warning)
					.replace(/\s*\(Not Assessed\)/g, "")
					.replace(
						/hệ thống không dùng kết quả AI\/(?:mock|giả lập) làm cảnh báo tương tác\.\s*/gi,
						""
					),
				"rxr-muted"
			);
		if (doc.ai_scan_error && state === "Failed")
			add(safety, "div", "Lỗi OCR: " + doc.ai_scan_error, "rxr-card rxr-error");
		if (doc.ai_summary_status)
			add(safety, "div", "Tóm tắt AI: " + doc.ai_summary_status, "rxr-muted");

		if (doc.ocr_attempt) {
			const patient = card("Xác nhận tên bệnh nhân");
			const confidence =
				doc.patient_name_confidence == null
					? "độ tin cậy chưa có"
					: Math.round(Number(doc.patient_name_confidence) * 100) + "%";
			add(
				patient,
				"div",
				"OCR: " +
					safeText(doc.patient_name, "chưa đọc được") +
					" · " +
					confidence +
					(doc.patient_name_page ? " · trang " + doc.patient_name_page : "") +
					(doc.patient_name_needs_review ? " · cần xác nhận" : ""),
				"rxr-muted"
			);
			if (canEdit) {
				const n = add(patient, "label", undefined, "rxr-field");
				add(n, "span", "Tên đang dùng");
				const nameInput = add(n, "input", undefined, "rxr-input");
				nameInput.value = doc.patient_name || "";
				nameInput.maxLength = 140;
				const confirmRow = add(patient, "label", undefined, "rxr-row");
				const confirmation = add(confirmRow, "input");
				confirmation.type = "checkbox";
				confirmation.style.width = "auto";
				add(confirmRow, "span", "Tôi xác nhận đã đối chiếu tên bệnh nhân với đơn gốc.");
				patient.append(
					button(
						"Lưu tên bệnh nhân",
						async () => {
							if (!nameInput.value.trim() || !confirmation.checked) {
								error.textContent =
									"Điền tên bệnh nhân và đánh dấu xác nhận đã đối chiếu.";
								error.hidden = false;
								return;
							}
							const result = await invoke(
								"pharma_supply_chain.scan_review.update_patient_name",
								{
									name: doc.name,
									expected_modified: doc.modified,
									patient_name: nameInput.value.trim(),
									confirmed: 1,
								}
							);
							if (result) await updated(result);
						},
						Boolean(doc.patient_name_needs_review)
					)
				);
			} else if (doc.patient_name_needs_review) {
				add(
					patient,
					"div",
					"Cần Dược sĩ hoặc Quản trị hệ thống xác nhận tên trước khi tiếp tục.",
					"rxr-alert"
				);
			}
		}

		const ocr = safeJson(doc.ocr_result_json, null);
		if (ocr) {
			const details = add(wrap, "details", undefined, "rxr-card rxr-details");
			add(details, "summary", "Ảnh đơn gốc, vùng OCR và văn bản trích xuất");
			const select = add(details, "select", undefined, "rxr-input");
			for (const page of ocr.pages || []) {
				const op = add(select, "option", "Trang " + page.page);
				op.value = page.page;
			}
			const preview = add(details, "div", undefined, "rxr-preview");
			const pageText = add(details, "pre", "", "rxr-pre");
			const drawPage = () => {
				preview.replaceChildren();
				const page = (ocr.pages || []).find(
					(p) => Number(p.page) === Number(select.value)
				);
				if (!page) return;
				if (String(doc.prescription_image || "").startsWith("/private/files/")) {
					if (doc.source_file_mime === "application/pdf") {
						const frame = add(preview, "iframe");
						frame.title = "Đơn gốc trang " + page.page;
						frame.src = doc.prescription_image + "#page=" + page.page;
						frame.style.cssText =
							"width:min(760px,100%);height:360px;border:1px solid #dbe4ee";
					} else {
						const img = add(preview, "img");
						img.src = doc.prescription_image;
						img.alt = "Ảnh đơn gốc";
						img.addEventListener("load", () => {
							preview.querySelectorAll(".rxr-box").forEach((x) => x.remove());
							const boxes = [];
							const patientBox = safeJson(doc.patient_name_bbox, null);
							if (doc.patient_name_page === page.page && patientBox)
								boxes.push(patientBox);
							(page.items || []).forEach((row) => {
								if (row.bbox) boxes.push(row.bbox);
							});
							boxes.forEach((bbox) => {
								if (!Array.isArray(bbox) || bbox.length !== 4) return;
								const box = add(preview, "div", undefined, "rxr-box");
								box.style.left = bbox[0] * 100 + "%";
								box.style.top = bbox[1] * 100 + "%";
								box.style.width = (bbox[2] - bbox[0]) * 100 + "%";
								box.style.height = (bbox[3] - bbox[1]) * 100 + "%";
							});
						});
					}
				}
				pageText.textContent = page.raw_text || "(Không đọc được văn bản)";
			};
			select.addEventListener("change", drawPage);
			if ((ocr.pages || []).length) drawPage();
			else
				pageText.textContent =
					ocr.raw_text || doc.raw_ocr_text || "(Không có văn bản OCR)";
			if (doc.raw_ocr_text) {
				const raw = add(details, "details");
				add(raw, "summary", "Văn bản OCR thô");
				add(raw, "pre", doc.raw_ocr_text, "rxr-pre");
			}
		} else if (doc.raw_ocr_text) {
			const raw = add(wrap, "details", undefined, "rxr-card rxr-details");
			add(raw, "summary", "Văn bản OCR thô");
			add(raw, "pre", doc.raw_ocr_text, "rxr-pre");
		}

		if ((doc.items || []).length) {
			const itemsCard = card("Thuốc đọc được từ đơn và đối chiếu kho");
			add(
				itemsCard,
				"div",
				state === "Matching"
					? "Chỉnh mặt hàng và số lượng trong bảng Scanned Items bên dưới; lưu trước khi tiếp tục."
					: "Tồn kho và lô FEFO là ảnh chụp tham khảo; backend kiểm tra lại trước khi tạo hóa đơn.",
				"rxr-muted"
			);
			const table = add(
				add(itemsCard, "div", undefined, "rxr-table-wrap"),
				"table",
				undefined,
				"rxr-table"
			);
			const hr = add(add(table, "thead"), "tr");
			[
				"Thuốc kê trên đơn",
				"Liều dùng",
				"SL",
				"Mặt hàng khớp",
				"Tồn khả dụng",
				"Lô FEFO / hạn",
				"Trạng thái",
			].forEach((x) => add(hr, "th", x));
			const body = add(table, "tbody");
			(doc.items || []).forEach((r) => {
				const tr = add(body, "tr");
				add(tr, "td", safeText(r.extracted_drug_name));
				add(tr, "td", safeText(r.dosage_instruction));
				add(tr, "td", safeText(r.qty));
				add(tr, "td", safeText(r.matched_item, "Chưa khớp"));
				add(tr, "td", safeText(r.available_qty, "Chưa kiểm tra"));
				add(
					tr,
					"td",
					safeText(r.suggested_batch) + (r.batch_expiry ? " · " + r.batch_expiry : "")
				);
				const statusText = r.unreadable
					? "Không đọc được"
					: r.resolution_status === "Skipped"
					? "Đã bỏ qua"
					: r.matched_item
					? r.match_status
						? displayLabel(r.match_status)
						: "Đã khớp"
					: "Cần chọn";
				add(
					tr,
					"td",
					statusText,
					"rxr-tag " +
						(!r.matched_item
							? "rxr-warn"
							: Number(r.available_qty || 0) <= 0
							? "rxr-bad"
							: "rxr-good")
				);
			});
			if (state === "Matching" && canReview)
				add(
					itemsCard,
					"div",
					"Mặt hàng được chọn không tự động coi là tương đương thuốc kê; Dược sĩ chịu trách nhiệm xác nhận lựa chọn.",
					"rxr-alert"
				);
			if (["OCR Review", "Matching"].includes(state) && canReview) {
				add(itemsCard, "h4", "Sửa dòng OCR");
				(doc.items || []).forEach((r) => {
					const line = add(itemsCard, "div", undefined, "rxr-find");
					add(line, "strong", "Dòng " + safeText(r.idx));
					const inputs = {};
					[
						["extracted_drug_name", "Tên thuốc"],
						["qty", "Số lượng"],
						["dosage_instruction", "Liều dùng"],
						["review_reason", "Lý do kiểm tra"],
					].forEach(([key, label]) => {
						const lab = add(line, "label", undefined, "rxr-field");
						add(lab, "span", label);
						const input = add(lab, "input", undefined, "rxr-input");
						input.value = r[key] == null ? "" : r[key];
						input.type = key === "qty" ? "number" : "text";
						inputs[key] = input;
					});
					line.append(
						button("Lưu chỉnh sửa dòng", async () => {
							if (!inputs.review_reason.value.trim()) {
								error.textContent = "Ghi lý do sửa/xác nhận dòng thuốc.";
								error.hidden = false;
								return;
							}
							const result = await invoke(
								"pharma_supply_chain.scan_review.review_line",
								{
									name: doc.name,
									expected_modified: doc.modified,
									row_name: r.name,
									values: {
										extracted_drug_name: inputs.extracted_drug_name.value,
										qty: Number(inputs.qty.value),
										dosage_instruction: inputs.dosage_instruction.value,
										review_reason: inputs.review_reason.value,
									},
								}
							);
							if (result) await updated(result);
						})
					);
				});
			}
		}

		if (
			[
				"Safety Review",
				"Ready",
				"Verified",
				"Prescribed",
				"Invoice Draft",
				"Invoiced",
			].includes(state)
		) {
			const findings = card("Cảnh báo tương tác từ quy tắc đã duyệt");
			const list = add(findings, "div", "Đang tải…", "rxr-muted");
			call("pharma_supply_chain.finding_workflow.get_scan_findings", { scan: doc.name })
				.then((rows) => {
					list.replaceChildren();
					if (!Array.isArray(rows) || !rows.length) {
						add(
							list,
							"div",
							interaction === "Not Assessed"
								? "Chưa được đánh giá. Không có dữ liệu không đồng nghĩa an toàn."
								: "Không có cảnh báo từ quy tắc đã duyệt.",
							"rxr-muted"
						);
						return;
					}
					rows.forEach((f) => {
						const box = add(
							list,
							"article",
							undefined,
							"rxr-find" +
								(["Major", "Contraindicated"].includes(f.severity)
									? " rxr-bad"
									: "")
						);
						add(
							box,
							"h5",
							displayLabel(f.severity) +
								" · " +
								safeText(f.ingredient_a_name || f.ingredient_a) +
								" + " +
								safeText(f.ingredient_b_name || f.ingredient_b)
						);
						add(box, "div", safeText(f.recommendation), "rxr-muted");
						add(
							box,
							"div",
							"Trạng thái: " +
								displayLabel(f.status) +
								" · Nguồn: " +
								safeText(f.source) +
								" " +
								safeText(f.source_version),
							"rxr-muted"
						);
						add(
							box,
							"div",
							"Bằng chứng: " +
								safeText(safeJson(f.evidence_names, []).join(", "), "Chưa có"),
							"rxr-muted"
						);
						if (f.acknowledgement_note)
							add(
								box,
								"div",
								"Ghi chú: " +
									f.acknowledgement_note +
									(f.acknowledged_by ? " · " + f.acknowledged_by : ""),
								"rxr-muted"
							);
						if (canReview && f.status !== "Resolved") {
							const note = add(box, "input", undefined, "rxr-input");
							note.placeholder = "Ghi chú quyết định bắt buộc";
							const actions = add(box, "div", undefined, "rxr-row");
							["acknowledge", "escalate", "resolve"].forEach((actionName) => {
								if (actionName === "acknowledge" && f.status !== "Open") return;
								if (actionName === "escalate" && f.status === "Escalated") return;
								const actionLabel = {
									acknowledge: "Xác nhận",
									escalate: "Chuyển cấp",
									resolve: "Giải quyết",
								}[actionName];
								actions.append(
									button(actionLabel, async () => {
										if (!note.value.trim()) {
											error.textContent = "Ghi chú quyết định là bắt buộc.";
											error.hidden = false;
											return;
										}
										const result = await invoke(
											"pharma_supply_chain.finding_workflow." +
												actionName +
												"_finding",
											{ finding: f.name, note: note.value.trim() }
										);
										if (result) await updated(result);
									})
								);
							});
						}
					});
				})
				.catch((err) => {
					list.textContent =
						"Không tải được cảnh báo tương tác: " + ((err && err.message) || "lỗi");
				});
		}

		const actions = card("Bước tiếp theo");
		const reasonLabel = add(actions, "label", undefined, "rxr-field");
		add(reasonLabel, "span", "Ghi chú quyết định / lý do");
		const reason = add(reasonLabel, "textarea", undefined, "rxr-textarea");
		reason.placeholder = "Bắt buộc khi xác nhận an toàn, hủy hoặc từ chối.";
		const buttons = add(actions, "div", undefined, "rxr-row");
		if (
			(state === "Pending" || (state === "Failed" && !doc.ocr_result_json)) &&
			!busy &&
			canCreateScan
		) {
			buttons.append(
				button(
					state === "Failed" ? "Quét lại đơn" : "Bắt đầu OCR",
					async () => {
						const result = await invoke("pharma_supply_chain.scan_review.start_ocr", {
							name: doc.name,
							expected_modified: doc.modified,
						});
						if (result) await updated(result);
					},
					true
				)
			);
		} else if (state === "Failed" && doc.ocr_result_json) {
			buttons.append(
				el(
					"div",
					"Phiên đã có dữ liệu OCR; hãy tạo phiên mới nếu cần quét lại để giữ nguyên dấu vết.",
					"rxr-alert"
				)
			);
		} else if (state === "OCR Review" && canReview)
			buttons.append(
				button("Tiếp tục: đối chiếu thuốc", () => transition("Matching", ""), true)
			);
		else if (state === "Matching" && canReview)
			buttons.append(
				button("Tiếp tục: rà soát an toàn", () => transition("Safety Review", ""), true)
			);
		else if (state === "Safety Review" && canReview)
			buttons.append(
				button("Xác nhận đã rà soát", () => transition("Ready", reason.value.trim()), true)
			);
		else if (state === "Ready" && canReview)
			buttons.append(
				button(
					"Xác minh dược sĩ",
					async () => {
						const result = await invoke(
							"pharma_supply_chain.api.portal.verify_prescription_scan",
							{ name: doc.name, expected_modified: doc.modified, verified: 1 }
						);
						if (result) await updated(result);
					},
					true
				)
			);
		if (["Verified", "Prescribed"].includes(state) && canReview && !doc.prescription) {
			buttons.append(
				button("Tạo đơn thuốc", async () => {
					const result = await invoke(
						"pharma_supply_chain.api.prescription_ai.create_prescription_from_scan",
						{
							docname: doc.name,
							partial_sale_reason: doc.partial_sale_reason || reason.value.trim(),
						}
					);
					if (result) await updated(result);
				})
			);
		}
		if (["Verified", "Prescribed"].includes(state) && canReview && !doc.sales_invoice) {
			buttons.append(
				button(
					"Tạo hóa đơn",
					async () => {
						const result = await invoke(
							"pharma_supply_chain.api.prescription_ai.create_sales_invoice_from_scan",
							{
								docname: doc.name,
								submit: 0,
								partial_sale_reason:
									doc.partial_sale_reason || reason.value.trim(),
							}
						);
						if (result) {
							await updated(result);
							if (result.sales_invoice)
								frappe.set_route("Form", "Sales Invoice", result.sales_invoice);
						}
					},
					true
				)
			);
		}
		if (state === "Invoice Draft" && doc.sales_invoice)
			buttons.append(
				button(
					"Mở hóa đơn để ghi sổ",
					() => frappe.set_route("Form", "Sales Invoice", doc.sales_invoice),
					true
				)
			);
		if (canReview && ["OCR Review", "Matching", "Safety Review", "Ready"].includes(state))
			buttons.append(button("Quay lại OCR", () => transition("OCR Review", "")));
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
			buttons.append(
				button("Hủy phiên", () => transition("Cancelled", reason.value.trim()))
			);
			if (
				canReview &&
				["OCR Review", "Matching", "Safety Review", "Ready", "Failed"].includes(state)
			)
				buttons.append(
					button("Từ chối", () => transition("Rejected", reason.value.trim()))
				);
		}
		buttons.append(button("Tải lại trạng thái", () => updated(doc)));
	};
})();
