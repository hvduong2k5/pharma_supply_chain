/* Pharma Supply Chain Portal — Views 7-8: Prescriptions (SCR-RX-001) & AI Prescription Scan (SCR-SCAN-001) */
(function () {
	const PP = window.PharmaPortal;

	function todayIso() {
		return new Date().toISOString().slice(0, 10);
	}

	// Shared searchable drug picker (#91). The hidden input keeps the legacy
	// classes (.rx-ln-item / .scan-in-match) so existing collect/sync logic
	// reads the selected code unchanged; only the visible select is replaced.
	PP.bindDrugPickers = function (container, initialItems = []) {
		container.querySelectorAll(".drug-picker").forEach((picker) => {
			const searchEl = picker.querySelector(".drug-search");
			const codeEl = picker.querySelector(".drug-code");
			const selectEl = picker.querySelector(".drug-select");
			const stockEl = picker.querySelector(".drug-stock");
			const etcEl = picker.querySelector(".drug-etc");
			if (!searchEl || !codeEl || !selectEl || selectEl.disabled) return;
			let timer = null;
			let seq = 0;
			let lastQuery = "";
			let shownItems = Array.isArray(initialItems) ? initialItems.slice(0, 100) : [];
			const labelFor = (it) =>
				`${it.item_code} — ${it.item_name}${
					it.pharma_strength ? ` (${it.pharma_strength})` : ""
				}`;
			const stockTextFor = (it) =>
				it && it.available_qty != null
					? `Tồn kho: ${PP.fmtNum(Number(it.available_qty || 0))} ${it.stock_uom || ""}`
					: "";
			const updateStock = () => {
				if (!stockEl) return;
				const found = shownItems.find((it) => it.item_code === codeEl.value);
				stockEl.textContent = codeEl.value ? stockTextFor(found) : "";
			};
			const renderOptions = () => {
				const current = codeEl.value;
				let html = `<option value="">-- Chọn thuốc --</option>`;
				html += shownItems
					.map(
						(it) =>
							`<option value="${PP.escape(it.item_code)}" ${
								it.item_code === current ? "selected" : ""
							}>${PP.escape(labelFor(it))}${
								it.pharma_is_prescription_drug ? " [ETC]" : ""
							}${
								it.available_qty != null ? ` (${PP.escape(stockTextFor(it))})` : ""
							}</option>`
					)
					.join("");
				if (current && !shownItems.some((it) => it.item_code === current)) {
					const label =
						searchEl.value && searchEl.value.includes("—") ? searchEl.value : current;
					html += `<option value="${PP.escape(current)}" selected>${PP.escape(
						label
					)}</option>`;
				}
				selectEl.innerHTML = html;
				updateStock();
			};
			const fetchItems = async (query) => {
				const mySeq = ++seq;
				try {
					const res = await PP.call("pharma_supply_chain.api.portal.list_items", {
						search: query,
						limit: 20,
						start: 0,
					});
					if (mySeq !== seq) return;
					shownItems = (res && res.items) || [];
					renderOptions();
				} catch (err) {
					if (mySeq === seq && stockEl) {
						stockEl.textContent = "Không tải được tồn kho: " + err.message;
					}
				}
			};
			const doSearch = (q) => {
				lastQuery = q;
				fetchItems(q);
			};
			searchEl.addEventListener("input", () => {
				clearTimeout(timer);
				timer = setTimeout(() => doSearch(searchEl.value.trim()), 300);
			});
			searchEl.addEventListener("focus", () => {
				if (codeEl.value && !shownItems.length) {
					lastQuery = codeEl.value;
					fetchItems(codeEl.value);
				}
			});
			selectEl.addEventListener("change", () => {
				codeEl.value = selectEl.value;
				const found = shownItems.find((it) => it.item_code === codeEl.value);
				if (found) {
					searchEl.value = labelFor(found);
					if (etcEl) {
						etcEl.textContent = found.pharma_is_prescription_drug ? "[ETC]" : "";
					}
				} else if (!codeEl.value && etcEl) {
					etcEl.textContent = "";
				}
				updateStock();
				codeEl.dispatchEvent(new Event("change", { bubbles: true }));
			});
			renderOptions();
			if (codeEl.value) {
				lastQuery = codeEl.value;
				fetchItems(codeEl.value);
			}
		});
	};

	/* 7. SCR-RX-001: Đơn thuốc (Prescription) */
	PP.views.prescriptions = async function (container, param = "") {
		if (param) {
			return renderPrescriptionDetail(container, param);
		}
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		let currentStatus = "";
		let showCreate = false;
		let uploadedAttachment = "";

		const page = PP.pageState();
		let rows = [];

		async function loadPrescriptions(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_prescriptions", {
				status: currentStatus,
				limit: 20,
				start: append ? page.start : 0,
			});
			if (!append) page.rows = [];
			PP.applyPage(page, res, append);
			rows = page.rows;
		}

		const [, catalogItems] = await Promise.all([
			loadPrescriptions(),
			PP.list("pharma_supply_chain.api.portal.list_items", { limit: 100 }),
		]);

		let draftLines = [{ item_code: "", prescribed_qty: 1, instructions: "" }];

		function render() {
			const tabs = [
				{ id: "", label: "Tất cả" },
				{ id: "Draft", label: "Bản nháp" },
				{ id: "Pending Verification", label: "Chờ xác minh" },
				{ id: "Verified", label: "Đã xác minh" },
				{ id: "Rejected", label: "Bị từ chối" },
				{ id: "Dispensed", label: "Đã cấp thuốc" },
				{ id: "Cancelled", label: "Đã hủy" },
			];

			const pickerItem = (code) => catalogItems.find((it) => it.item_code === code);
			const pickerLabel = (code) => {
				const it = pickerItem(code);
				return it ? `${it.item_code} — ${it.item_name}` : code || "";
			};
			const pickerEtc = (code) => {
				const it = pickerItem(code);
				return it && it.pharma_is_prescription_drug ? "[ETC]" : "";
			};

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Đơn thuốc</div>
						<h1 class="pp-page-title">Quản lý đơn thuốc</h1>
						<div class="pp-page-subtitle">Lưu trữ đơn thuốc đính kèm riêng tư và xác minh lâm sàng trước khi xuất thuốc kê đơn (ETC)</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('ai-scan')">⌖ Quét đơn bằng AI</button>
						${
							caps.can_verify_rx
								? `<button class="pp-btn pp-btn-primary" id="rx-toggle-new">${
										showCreate ? "Đóng biểu mẫu" : "+ Tạo đơn thuốc mới"
								  }</button>`
								: ""
						}
					</div>
				</div>

				${
					caps.can_verify_rx && showCreate
						? `
				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Tiếp nhận đơn thuốc mới</h2>
						<span class="pp-pill pp-pill-info">Tệp đính kèm bắt buộc lưu ở chế độ riêng tư</span>
					</div>
					<div class="pp-panel-body">
						<div id="rx-form-err"></div>
						<div class="pp-form-grid-3" style="margin-bottom:14px;">
							<div class="pp-field">
								<label class="pp-label">Họ tên bệnh nhân <span class="pp-req">*</span></label>
								<input type="text" id="rx-patient" class="pp-input" maxlength="140" placeholder="Nhập họ tên bệnh nhân" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Bác sĩ kê đơn / cơ sở y tế</label>
								<input type="text" id="rx-prescriber" class="pp-input" placeholder="BS. Trần Minh — BV Đa khoa" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Ngày kê đơn <span class="pp-req">*</span></label>
								<input type="date" id="rx-date" class="pp-input" value="${todayIso()}" />
							</div>
						</div>

						<div class="pp-field" style="margin-bottom:16px;">
							<label class="pp-label">Tệp đơn thuốc đính kèm riêng tư (JPG, PNG, PDF ≤ 5 MB) <span class="pp-req">*</span></label>
							<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
								<input type="file" id="rx-file-input" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf" class="pp-input" style="max-width:340px;" />
								<span id="rx-file-status" class="pp-help">${
									uploadedAttachment
										? `🔒 Đã tải lên riêng tư: <code>${PP.escape(
												uploadedAttachment
										  )}</code>`
										: "Bắt buộc trước khi xác minh — tệp tự động lưu ở chế độ riêng tư"
								}</span>
							</div>
						</div>

						<div class="pp-field" style="margin-bottom:16px;">
							<label class="pp-check-row">
								<input type="checkbox" id="rx-consent-given" />
								<span>Bệnh nhân/khách hàng đã đồng ý tiếp nhận và xử lý đơn thuốc (bắt buộc khi xác minh) <span class="pp-req">*</span></span>
							</label>
						</div>

						<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
							<label class="pp-label">Danh mục thuốc kê trong đơn <span class="pp-req">*</span></label>
							<button type="button" class="pp-btn pp-btn-sm" id="rx-add-line">+ Thêm dòng thuốc</button>
						</div>
						<div class="pp-table-wrap" style="border:1px solid var(--pp-border);border-radius:6px;margin-bottom:16px;">
							<table class="pp-table">
								<thead>
									<tr>
										<th style="width:36%;">Thuốc</th>
										<th style="width:16%;">Số lượng kê</th>
										<th>Hướng dẫn liều dùng</th>
										<th style="width:60px;"></th>
									</tr>
								</thead>
								<tbody id="rx-lines-body">
									${draftLines
										.map(
											(ln, idx) => `
										<tr data-idx="${idx}">
											<td><div class="drug-picker"><input type="text" class="pp-input drug-search" data-idx="${idx}" placeholder="Tìm theo mã/tên/hoạt chất/SĐK..." value="${PP.escape(
												pickerLabel(ln.item_code)
											)}" /><input type="hidden" class="drug-code rx-ln-item" data-idx="${idx}" value="${PP.escape(
												ln.item_code || ""
											)}" /><select class="pp-select drug-select" data-idx="${idx}"></select><div class="drug-stock pp-help" style="color:#b91c1c;font-weight:700;"></div><span class="drug-etc pp-help">${pickerEtc(
												ln.item_code
											)}</span></div></td>
											<td><input type="number" min="1" step="any" class="pp-input rx-ln-qty" data-idx="${idx}" value="${PP.escape(
												ln.prescribed_qty
											)}" /></td>
											<td><input type="text" class="pp-input rx-ln-ins" data-idx="${idx}" value="${PP.escape(
												ln.instructions
											)}" placeholder="Liều dùng, thời điểm uống..." /></td>
											<td style="text-align:center;">
												${
													draftLines.length > 1
														? `<button type="button" class="pp-btn pp-btn-sm rx-ln-del" data-idx="${idx}">✕</button>`
														: ""
												}
											</td>
										</tr>`
										)
										.join("")}
								</tbody>
							</table>
						</div>

						<div style="display:flex;justify-content:flex-end;gap:8px;">
							<button type="button" class="pp-btn" id="rx-cancel-btn">Hủy</button>
							<button type="button" class="pp-btn pp-btn-primary" id="rx-save-btn">Lưu đơn thuốc</button>
						</div>
					</div>
				</div>`
						: ""
				}

				<div class="pp-panel">
					<div class="pp-filter-bar" style="justify-content:space-between;">
						<div class="pp-tabs">
							${tabs
								.map(
									(t) =>
										`<button type="button" class="pp-tab ${
											currentStatus === t.id ? "active" : ""
										}" data-st="${t.id}">${PP.escape(t.label)}</button>`
								)
								.join("")}
						</div>
						<span class="pp-help">Tổng cộng: <strong>${rows.length}</strong> đơn thuốc</span>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã đơn</th>
									<th>Ngày kê</th>
									<th>Bệnh nhân / bác sĩ</th>
									<th>Chi tiết thuốc kê</th>
									<th>Tệp đơn gốc</th>
									<th>Trạng thái</th>
									<th>Hóa đơn liên kết</th>
									<th>Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map((rx) => {
													const itemsHtml = (rx.items || [])
														.map(
															(it) =>
																`<div><span class="pp-mono">${PP.escape(
																	it.item_code
																)}</span> × <strong>${PP.fmtNum(
																	it.prescribed_qty
																)}</strong> ${PP.escape(
																	it.uom || ""
																)}${
																	it.instructions
																		? ` <span class="pp-help">(${PP.escape(
																				it.instructions
																		  )})</span>`
																		: ""
																}</div>`
														)
														.join("");
													return `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(rx.name)}</strong></td>
											<td>${PP.fmtDate(rx.prescription_date)}</td>
											<td>
												<div style="font-weight:600;">${PP.escape(rx.patient_name)}</div>
												<div class="pp-help">${PP.escape(rx.prescriber_name || "—")}</div>
											</td>
											<td>${itemsHtml || "—"}</td>
											<td>
												${
													rx.attachment
														? `<a href="${PP.escape(
																rx.attachment
														  )}" target="_blank" rel="noopener" class="pp-pill pp-pill-neutral">🔒 Tệp riêng tư</a>`
														: `<span class="pp-help">Không đính kèm</span>`
												}
											</td>
											<td>
												${PP.statusPill(rx.status)}
												${
													rx.verified_by
														? `<div class="pp-help" style="margin-top:3px;">Bởi: ${PP.escape(
																rx.verified_by
														  )}</div>`
														: ""
												}
											</td>
											<td>
												${
													rx.sales_invoice
														? `<a href="#sales-invoices/${PP.escape(
																rx.sales_invoice
														  )}" class="pp-mono">${PP.escape(
																rx.sales_invoice
														  )}</a>`
														: `<span class="pp-help">—</span>`
												}
											</td>
											<td>
												<button type="button" class="pp-btn pp-btn-sm rx-view-btn" data-rx="${PP.escape(
													rx.name
												)}">Xem chi tiết</button>
											</td>
										</tr>`;
												})
												.join("")
										: `<tr><td colspan="8" class="pp-empty">Chưa có đơn thuốc nào trong trạng thái này.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${PP.moreButtonHtml(page, "rx-more")}
				</div>
			`;

			const toggleNewBtn = document.getElementById("rx-toggle-new");
			if (toggleNewBtn) {
				toggleNewBtn.onclick = () => {
					showCreate = !showCreate;
					render();
				};
			}

			container.querySelectorAll(".pp-tab[data-st]").forEach((btn) => {
				btn.onclick = async () => {
					currentStatus = btn.getAttribute("data-st") || "";
					await loadPrescriptions(false);
					render();
				};
			});

			const rxMoreBtn = document.getElementById("rx-more");
			if (rxMoreBtn)
				rxMoreBtn.onclick = async () => {
					rxMoreBtn.disabled = true;
					await loadPrescriptions(true);
					render();
				};

			container.querySelectorAll(".rx-view-btn").forEach((btn) => {
				btn.onclick = () => PP.navigate("prescriptions", btn.getAttribute("data-rx"));
			});

			if (caps.can_verify_rx && showCreate) {
				const syncDraftLines = () => {
					container.querySelectorAll(".rx-ln-item").forEach((el) => {
						draftLines[Number(el.getAttribute("data-idx"))].item_code = el.value;
					});
					container.querySelectorAll(".rx-ln-qty").forEach((el) => {
						draftLines[Number(el.getAttribute("data-idx"))].prescribed_qty = Number(
							el.value
						);
					});
					container.querySelectorAll(".rx-ln-ins").forEach((el) => {
						draftLines[Number(el.getAttribute("data-idx"))].instructions = el.value;
					});
				};

				PP.bindDrugPickers(container, catalogItems);

				const fileInput = document.getElementById("rx-file-input");
				fileInput.onchange = async () => {
					const file = fileInput.files && fileInput.files[0];
					if (!file) return;
					const statusEl = document.getElementById("rx-file-status");
					statusEl.textContent =
						"Đang tải tệp lên kho lưu trữ riêng tư (/private/files/)...";
					try {
						uploadedAttachment = await PP.uploadPrivateFile(file);
						statusEl.innerHTML = `🔒 Đã tải lên riêng tư: <code>${PP.escape(
							uploadedAttachment
						)}</code>`;
					} catch (err) {
						statusEl.textContent = "Lỗi tải tệp: " + err.message;
						PP.toast(err.message, "error");
					}
				};

				document.getElementById("rx-add-line").onclick = () => {
					syncDraftLines();
					const patientVal = document.getElementById("rx-patient").value;
					const prescVal = document.getElementById("rx-prescriber").value;
					const dateVal = document.getElementById("rx-date").value;
					const consentChecked = document.getElementById("rx-consent-given").checked;
					draftLines.push({ item_code: "", prescribed_qty: 1, instructions: "" });
					render();
					document.getElementById("rx-patient").value = patientVal;
					document.getElementById("rx-prescriber").value = prescVal;
					document.getElementById("rx-date").value = dateVal;
					document.getElementById("rx-consent-given").checked = consentChecked;
				};

				container.querySelectorAll(".rx-ln-del").forEach((btn) => {
					btn.onclick = () => {
						syncDraftLines();
						const patientVal = document.getElementById("rx-patient").value;
						const prescVal = document.getElementById("rx-prescriber").value;
						const dateVal = document.getElementById("rx-date").value;
						const consentChecked = document.getElementById("rx-consent-given").checked;
						draftLines.splice(Number(btn.getAttribute("data-idx")), 1);
						render();
						document.getElementById("rx-patient").value = patientVal;
						document.getElementById("rx-prescriber").value = prescVal;
						document.getElementById("rx-date").value = dateVal;
						document.getElementById("rx-consent-given").checked = consentChecked;
					};
				});

				document.getElementById("rx-cancel-btn").onclick = () => {
					showCreate = false;
					render();
				};

				document.getElementById("rx-save-btn").onclick = async () => {
					syncDraftLines();
					const saveBtn = document.getElementById("rx-save-btn");
					const errBox = document.getElementById("rx-form-err");
					errBox.innerHTML = "";
					saveBtn.disabled = true;
					try {
						const payload = {
							patient_name: document.getElementById("rx-patient").value.trim(),
							prescriber_name: document.getElementById("rx-prescriber").value.trim(),
							prescription_date: document.getElementById("rx-date").value,
							attachment: uploadedAttachment || null,
							consent_given: document.getElementById("rx-consent-given").checked
								? 1
								: 0,
							items: draftLines.filter((l) => l.item_code),
						};
						if (!payload.patient_name)
							throw new Error("Vui lòng nhập họ tên bệnh nhân.");
						if (!payload.items.length)
							throw new Error("Vui lòng chọn ít nhất một thuốc trong đơn.");
						if (
							payload.items.some(
								(line) =>
									!Number.isFinite(line.prescribed_qty) ||
									line.prescribed_qty <= 0
							)
						)
							throw new Error("Số lượng kê phải lớn hơn 0.");
						const res = await PP.call(
							"pharma_supply_chain.api.portal.create_prescription",
							{ payload }
						);
						PP.toast(`Đã tạo đơn thuốc ${res.name} (${res.status}).`);
						showCreate = false;
						uploadedAttachment = "";
						await PP.refreshBootstrap();
						await loadPrescriptions(false);
						render();
					} catch (err) {
						saveBtn.disabled = false;
						errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}
		}

		render();
	};

	/* Chi tiết đơn thuốc (SCR-RX-002) */

	async function renderPrescriptionDetail(container, name) {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		const rx = await PP.call("pharma_supply_chain.api.portal.get_prescription_detail", {
			name,
		});

		const runAction = async (method, args = {}) => {
			try {
				await PP.call(`pharma_supply_chain.api.portal.${method}`, {
					name: rx.name,
					...args,
				});
				PP.toast(`Đã cập nhật đơn ${rx.name}.`);
				await PP.refreshBootstrap();
				PP.navigate("prescriptions", rx.name);
			} catch (err) {
				PP.toast(err.message, "error");
			}
		};

		const promptReason = (title, method) => {
			PP.openModal({
				title,
				bodyHtml: `
					<div class="pp-field">
						<label class="pp-label">Lý do <span class="pp-req">*</span></label>
						<textarea id="rx-reason-input" class="pp-input" rows="3"></textarea>
					</div>
					<div id="rx-reason-err"></div>`,
				footerHtml: `
					<button class="pp-btn" id="rx-reason-cancel">Hủy</button>
					<button class="pp-btn pp-btn-primary" id="rx-reason-ok">Xác nhận</button>`,
				onMount() {
					document.getElementById("rx-reason-cancel").onclick = () => PP.closeModal();
					document.getElementById("rx-reason-ok").onclick = () => {
						const reason = document.getElementById("rx-reason-input").value.trim();
						if (!reason) {
							document.getElementById(
								"rx-reason-err"
							).innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng nhập lý do.</div>`;
							return;
						}
						PP.closeModal();
						runAction(method, { reason });
					};
				},
			});
		};

		const actions = [];
		if (caps.can_verify_rx) {
			if (rx.status === "Draft") {
				actions.push(
					`<button class="pp-btn pp-btn-primary" id="rx-do-submit">Gửi duyệt</button>`
				);
			}
			if (rx.status === "Pending Verification") {
				actions.push(
					`<button class="pp-btn pp-btn-primary" id="rx-do-verify">✓ Xác minh</button>`
				);
				actions.push(`<button class="pp-btn" id="rx-do-reject">Từ chối</button>`);
				actions.push(
					`<button class="pp-btn pp-btn-danger" id="rx-do-cancel">Hủy đơn</button>`
				);
			}
			if (rx.status === "Verified") {
				actions.push(`<button class="pp-btn" id="rx-do-reject">Từ chối</button>`);
			}
			if (rx.status === "Rejected") {
				actions.push(`<button class="pp-btn" id="rx-do-reopen">Mở lại</button>`);
				actions.push(
					`<button class="pp-btn pp-btn-danger" id="rx-do-cancel">Hủy đơn</button>`
				);
			}
		}

		const infoRow = (label, value) => `
			<div class="pp-field">
				<label class="pp-label">${PP.escape(label)}</label>
				<div>${value || "—"}</div>
			</div>`;

		container.innerHTML = `
			<div class="pp-page-header">
				<div>
					<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Đơn thuốc › Chi tiết</div>
					<h1 class="pp-page-title">Đơn thuốc <span class="pp-mono">${PP.escape(rx.name)}</span></h1>
					<div class="pp-page-subtitle">${PP.statusPill(rx.status)}</div>
				</div>
				<div class="pp-toolbar">
					<button class="pp-btn" id="rx-back">← Danh sách đơn</button>
					${actions.join("")}
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header"><h2 class="pp-panel-title">Thông tin đơn</h2></div>
				<div class="pp-panel-body pp-form-grid-3">
					${infoRow("Bệnh nhân", PP.escape(rx.patient_name))}
					${infoRow("Khách hàng", rx.customer ? PP.escape(rx.customer) : "")}
					${infoRow("Bác sĩ kê đơn", PP.escape(rx.prescriber_name || ""))}
					${infoRow("Ngày kê đơn", PP.fmtDate(rx.prescription_date))}
					${infoRow("Người tạo", PP.escape(rx.owner))}
					${infoRow(
						"Người xác minh",
						rx.verified_by
							? `${PP.escape(rx.verified_by)} · ${PP.fmtDateTime(rx.verified_on)}`
							: ""
					)}
					${infoRow(
						"Sự đồng ý của bệnh nhân",
						rx.consent_given
							? `<span class="pp-pill pp-pill-verified">✓ Đã xác nhận</span>`
							: `<span class="pp-pill pp-pill-quarantine">Chưa xác nhận</span>`
					)}
					${infoRow(
						"Phiên quét nguồn",
						rx.source_scan
							? `<a href="#ai-scan/${PP.escape(
									rx.source_scan
							  )}" class="pp-mono">${PP.escape(rx.source_scan)}</a>`
							: ""
					)}
					${infoRow(
						"Lý do bán một phần",
						rx.partial_dispense_reason ? PP.escape(rx.partial_dispense_reason) : ""
					)}
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header">
					<h2 class="pp-panel-title">Thuốc trong đơn</h2>
					${
						rx.attachment
							? `<a href="${PP.escape(
									rx.attachment
							  )}" target="_blank" rel="noopener" class="pp-pill pp-pill-neutral">🔒 Tệp đơn riêng tư</a>`
							: ""
					}
				</div>
				<div class="pp-table-wrap">
					<table class="pp-table">
						<thead>
							<tr>
								<th>Thuốc</th>
								<th class="pp-num">Số lượng</th>
								<th>Đơn vị</th>
								<th>Hướng dẫn</th>
							</tr>
						</thead>
						<tbody>
							${
								(rx.items || [])
									.map(
										(it) => `
								<tr>
									<td class="pp-mono">${PP.escape(it.item_code)}</td>
									<td class="pp-num">${PP.fmtNum(it.prescribed_qty)}</td>
									<td>${PP.escape(it.uom || "")}</td>
									<td>${PP.escape(it.instructions || "")}</td>
								</tr>`
									)
									.join("") ||
								`<tr><td colspan="4" class="pp-empty">Chưa có thuốc.</td></tr>`
							}
						</tbody>
					</table>
				</div>
			</div>

			${
				rx.sales_invoice
					? `<div class="pp-panel">
						<div class="pp-panel-header"><h2 class="pp-panel-title">Hóa đơn liên kết</h2></div>
						<div class="pp-panel-body">
							<a href="#sales-invoices/${PP.escape(rx.sales_invoice)}" class="pp-mono">${PP.escape(
							rx.sales_invoice
					  )}</a>
						</div>
					</div>`
					: ""
			}

			${
				rx.rejection_reason || rx.reopened_reason || rx.cancelled_reason
					? `<div class="pp-panel">
						<div class="pp-panel-header"><h2 class="pp-panel-title">Lý do</h2></div>
						<div class="pp-panel-body">
							${
								rx.rejection_reason
									? `<div><strong>Từ chối:</strong> ${PP.escape(
											rx.rejection_reason
									  )}</div>`
									: ""
							}
							${rx.reopened_reason ? `<div><strong>Mở lại:</strong> ${PP.escape(rx.reopened_reason)}</div>` : ""}
							${rx.cancelled_reason ? `<div><strong>Hủy:</strong> ${PP.escape(rx.cancelled_reason)}</div>` : ""}
						</div>
					</div>`
					: ""
			}

			<div class="pp-panel">
				<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử trạng thái</h2></div>
				<div class="pp-panel-body">
					${
						(rx.history || [])
							.map(
								(h) => `
						<div style="padding:6px 0;border-bottom:1px solid var(--pp-border);">
							<strong>${PP.escape(h.label || "Đổi trạng thái")}</strong>${
									h.from
										? `: ${PP.escape(h.from)} → ${PP.escape(h.to)}`
										: h.to
										? `: ${PP.escape(h.to)}`
										: ""
								}
							<span class="pp-help"> · ${PP.fmtDateTime(h.when)} · ${PP.escape(h.by)}</span>
						</div>`
							)
							.join("") || `<div class="pp-help">Chưa có lịch sử.</div>`
					}
				</div>
			</div>
		`;

		document.getElementById("rx-back").onclick = () => PP.navigate("prescriptions");
		const bind = (id, handler) => {
			const el = document.getElementById(id);
			if (el) el.onclick = handler;
		};
		bind("rx-do-submit", () => runAction("submit_prescription"));
		bind("rx-do-verify", () => runAction("verify_prescription"));
		bind("rx-do-reject", () => promptReason("Từ chối đơn thuốc", "reject_prescription"));
		bind("rx-do-reopen", () => promptReason("Mở lại đơn thuốc", "reopen_prescription"));
		bind("rx-do-cancel", () => promptReason("Hủy đơn thuốc", "cancel_prescription"));
	}

	/* 8. SCR-SCAN-001: Quét đơn thuốc AI (Gemini Live + Mock Fallback) */
	PP.views["ai-scan"] = async function (container, param = "") {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		const [scansList, catalogItems, customerSearchInit] = await Promise.all([
			PP.list("pharma_supply_chain.api.portal.list_prescription_scans", { limit: 100 }),
			PP.list("pharma_supply_chain.api.portal.list_items", { limit: 100 }),
			PP.call("pharma_supply_chain.api.customers.search_customers", {
				query: "",
				limit: 20,
				offset: 0,
			}),
		]);

		let scans = scansList || [];
		let activeName = param || (scans[0] && scans[0].name) || "";
		let activeDoc = activeName
			? await PP.call("pharma_supply_chain.api.portal.get_prescription_scan", {
					name: activeName,
			  }).catch(() => null)
			: null;

		const scanCustomerState = {
			query: "",
			items: (customerSearchInit && customerSearchInit.items) || [],
			total: Number((customerSearchInit && customerSearchInit.total) || 0),
			selected: "",
			selectedObj: null,
		};

		function syncCustomerStateForActiveDoc() {
			const cust = (activeDoc && activeDoc.customer) || "";
			scanCustomerState.selected = cust;
			if (!cust) {
				scanCustomerState.selectedObj = null;
				return;
			}
			const found = (scanCustomerState.items || []).find((c) => c.name === cust);
			if (found) {
				scanCustomerState.selectedObj = found;
			} else if (
				!scanCustomerState.selectedObj ||
				scanCustomerState.selectedObj.name !== cust
			) {
				scanCustomerState.selectedObj = { name: cust, customer_name: cust };
			}
		}
		let scanFindings = [];
		async function refreshFindings() {
			const res = activeName
				? await PP.call("pharma_supply_chain.finding_workflow.get_scan_findings", {
						scan: activeName,
				  }).catch(() => [])
				: [];
			scanFindings = Array.isArray(res) ? res : res.items || res.findings || [];
		}
		await refreshFindings();
		syncCustomerStateForActiveDoc();

		function openNewScanModal() {
			let modalFileUrl = "";
			const modalCustomerState = {
				query: "",
				items: [...(scanCustomerState.items || [])],
				total: Number(scanCustomerState.total || 0),
				selected: "",
				selectedObj: null,
			};
			PP.openModal({
				title: "Tạo phiên quét đơn thuốc AI mới",
				bodyHtml: `
					<div id="scan-new-err"></div>
					<div style="display:flex;flex-direction:column;gap:13px;">
						<div class="pp-help">
							Tên bệnh nhân sẽ được OCR tự đọc từ đơn sau khi quét; dược sĩ sửa/xác nhận ở bước Kiểm tra OCR nếu thiếu hoặc đọc sai.
						</div>
						<div class="pp-field">
							<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
								<label class="pp-label">Khách hàng (để lập hóa đơn bán)</label>
								<button type="button" class="pp-btn pp-btn-sm" id="scan-new-add-cust">＋ Khách mới</button>
							</div>
							<input type="search" id="scan-new-cust-search" class="pp-input" placeholder="Tìm tên, SĐT hoặc MST..." value="" />
							<select id="scan-new-customer" class="pp-select">
								${PP.renderCustomerOptionsHtml(
									modalCustomerState.items,
									modalCustomerState.selectedObj,
									modalCustomerState.selected
								)}
							</select>
							<div class="pp-help" id="scan-new-cust-hint">${PP.escape(
								PP.customerPickerHintText(modalCustomerState)
							)}</div>
						</div>
						<div class="pp-field">
							<label class="pp-label">Tệp đơn thuốc riêng tư (JPG, PNG, PDF ≤ 5 MB) <span class="pp-req">*</span></label>
							<input type="file" id="scan-new-file" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf" class="pp-input" />
							<div id="scan-new-file-hint" class="pp-help">Bắt buộc tải tệp riêng tư (/private/files/). Hệ thống kiểm tra định dạng thực tế, kích thước và quyền sở hữu trên máy chủ.</div>
						</div>
						<div class="pp-field">
							<label class="pp-check-row">
								<input type="checkbox" id="scan-new-consent" />
								<span>Bệnh nhân/khách hàng đã đồng ý tiếp nhận và xử lý tệp đơn thuốc <span class="pp-req">*</span></span>
							</label>
							<input type="text" id="scan-new-consent-note" class="pp-input" placeholder="Ghi chú xác nhận đồng ý (tùy chọn)..." />
						</div>
					</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button class="pp-btn pp-btn-primary" id="scan-new-submit">Tạo &amp; mở phiên quét</button>
				`,
				onMount() {
					PP.bindCustomerPicker({
						searchInputId: "scan-new-cust-search",
						selectId: "scan-new-customer",
						addBtnId: "scan-new-add-cust",
						hintId: "scan-new-cust-hint",
						state: modalCustomerState,
						getDefaultName: () => "",
						onSelect(val, obj) {
							if (obj && !scanCustomerState.items.some((c) => c.name === obj.name)) {
								scanCustomerState.items = [obj, ...scanCustomerState.items];
								scanCustomerState.total = Number(scanCustomerState.total || 0) + 1;
							}
						},
					});

					const fileEl = document.getElementById("scan-new-file");
					fileEl.onchange = async () => {
						const f = fileEl.files && fileEl.files[0];
						if (!f) return;
						const hint = document.getElementById("scan-new-file-hint");
						hint.textContent = "Đang tải ảnh đơn thuốc riêng tư...";
						try {
							modalFileUrl = await PP.uploadPrivateFile(f);
							hint.innerHTML = `🔒 Đã tải ảnh riêng tư: <code>${PP.escape(
								modalFileUrl
							)}</code>`;
						} catch (err) {
							hint.textContent = "Lỗi tải ảnh: " + err.message;
						}
					};

					document.getElementById("scan-new-submit").onclick = async () => {
						const btn = document.getElementById("scan-new-submit");
						btn.disabled = true;
						document.getElementById("scan-new-err").innerHTML = "";
						try {
							const created = await PP.call(
								"pharma_supply_chain.api.portal.create_prescription_scan",
								{
									patient_name: "",
									customer: document.getElementById("scan-new-customer").value,
									prescription_image: modalFileUrl,
									consent_given: document.getElementById("scan-new-consent")
										.checked
										? 1
										: 0,
									consent_note: document
										.getElementById("scan-new-consent-note")
										.value.trim(),
								}
							);
							PP.closeModal();
							PP.toast(
								`Đã tạo phiên quét ${created.name}. Nhấn "Quét đơn AI" để phân tích.`
							);
							scans = await PP.list(
								"pharma_supply_chain.api.portal.list_prescription_scans"
							);
							activeName = created.name;
							activeDoc = created;
							syncCustomerStateForActiveDoc();
							render();
						} catch (err) {
							btn.disabled = false;
							document.getElementById(
								"scan-new-err"
							).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		}

		function collectEditedItemsFromDom() {
			if (!activeDoc) return [];
			const rowsOut = [];
			const sharedSkipReason =
				document.getElementById("scan-skip-reason")?.value.trim() || "";
			container.querySelectorAll("tr.scan-item-row").forEach((tr, index) => {
				const source = activeDoc.ocr_attempt ? activeDoc.items[index] : null;
				const serialEl = tr.querySelector(".scan-in-serial");
				const selectedItem = source
					? source.matched_item || source.review_selected_item || ""
					: tr.querySelector(".scan-in-match").value;
				const skipEl = tr.querySelector(".scan-in-skip");
				const isSkipped = Boolean(skipEl && skipEl.checked);
				const matchedItem = isSkipped ? "" : selectedItem;
				rowsOut.push({
					extracted_drug_name: source
						? source.extracted_drug_name
						: tr.querySelector(".scan-in-drug").value.trim(),
					matched_item: matchedItem,
					resolution_status: isSkipped
						? "Skipped"
						: matchedItem
						? "Matched"
						: "Unresolved",
					resolution_reason: isSkipped
						? sharedSkipReason || source?.resolution_reason || ""
						: "",
					qty: source ? source.qty : Number(tr.querySelector(".scan-in-qty").value || 1),
					dosage_instruction: source
						? source.dosage_instruction
						: tr.querySelector(".scan-in-dose").value.trim(),
					serial_no: source
						? source.serial_no || ""
						: serialEl
						? serialEl.value.trim()
						: "",
					substitution_reason: source?.substitution_reason || "",
				});
			});
			return rowsOut;
		}

		let scanRefreshTimer = null;
		let scanRefreshBusy = false;
		let preferredScanStage = null;
		let ocrReviewController = null;
		async function savePendingOcr() {
			if (ocrReviewController) activeDoc = await ocrReviewController.savePending();
		}

		function render() {
			ocrReviewController = null;
			if (scanRefreshTimer) {
				clearInterval(scanRefreshTimer);
				scanRefreshTimer = null;
			}
			syncCustomerStateForActiveDoc();
			const scanPickerLabel = (row) => {
				const code = (row && row.matched_item) || "";
				const it = catalogItems.find((i) => i.item_code === code);
				return it ? `${it.item_code} — ${it.item_name}` : code;
			};
			const canEditPatientName = Boolean(
				activeDoc &&
					!activeDoc.ocr_attempt &&
					!activeDoc.prescription &&
					!activeDoc.sales_invoice
			);
			const scanLinked = Boolean(
				activeDoc && (activeDoc.prescription || activeDoc.sales_invoice)
			);
			const workflowState =
				(activeDoc && activeDoc.workflow_state) ||
				(activeDoc &&
					{
						Pending: "Pending",
						Processing: "OCR Running",
						Failed: "Failed",
						Scanned: "Matching",
						"Invoice Draft": "Invoice Draft",
						Invoiced: "Invoiced",
						Cancelled: "Cancelled",
					}[activeDoc.scan_status]) ||
				"Pending";
			const stageByState = {
				Pending: "ocr",
				Queued: "ocr",
				"OCR Running": "ocr",
				"OCR Review": "ocr",
				Failed: "ocr",
				Matching: "matching",
				"Safety Review": "safety",
				Ready: "verification",
				Verified: "verification",
				Prescribed: "verification",
				"Invoice Draft": "verification",
				Invoiced: "verification",
				Rejected: "verification",
				Cancelled: "verification",
			};
			const defaultStageId =
				(activeDoc && stageByState[workflowState]) ||
				(activeDoc && activeDoc.scan_status === "Scanned" ? "matching" : "intake");
			const preferredStageAllowed =
				(preferredScanStage === "ocr" &&
					["OCR Review", "Matching"].includes(workflowState)) ||
				(preferredScanStage === "matching" && workflowState === "Matching");
			const activeStageId = scanLinked
				? "verification"
				: preferredStageAllowed
				? preferredScanStage
				: defaultStageId;
			const scanStageTabs = [
				{ id: "intake", label: "Tiếp nhận" },
				{ id: "ocr", label: "Quét & OCR" },
				{ id: "matching", label: "Đối chiếu thuốc" },
				{ id: "safety", label: "Rà soát an toàn" },
				{ id: "verification", label: "Xác minh & chứng từ" },
			];
			const activeStageIndex = scanLinked
				? scanStageTabs.length - 1
				: Math.max(
						0,
						scanStageTabs.findIndex((stage) => stage.id === activeStageId)
				  );
			const canAdvanceToMatching =
				workflowState === "OCR Review" && Boolean(caps.can_verify_rx);
			const unresolvedRows = activeDoc
				? window.PharmaScanReview.unresolvedRows(activeDoc)
				: [];
			const canCreateDocuments = Boolean(
				activeDoc &&
					activeDoc.verified_by_pharmacist &&
					(activeDoc.items || []).some((row) => row.matched_item) &&
					!unresolvedRows.length
			);
			const scanStageTabsHtml = scanStageTabs
				.map(
					(stage, index) => `
				<button type="button" class="pp-tab scan-workflow-tab ${
					stage.id === activeStageId ? "active" : ""
				}"
					data-scan-tab="${stage.id}" role="tab" aria-selected="${
						stage.id === activeStageId ? "true" : "false"
					}"
					${index > activeStageIndex + (canAdvanceToMatching ? 1 : 0) ? "disabled" : ""}>${
						index + 1
					}. ${PP.escape(stage.label)}</button>`
				)
				.join("");

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Quét đơn thuốc AI</div>
						<h1 class="pp-page-title">Quét đơn thuốc AI &amp; gợi ý lô FEFO</h1>
						<div class="pp-page-subtitle">OCR trích xuất đơn thuốc; AI đối chiếu danh mục và RAG tìm gợi ý có nguồn. Cảnh báo tương tác chính thức đến từ quy tắc đã duyệt; dược sĩ xác nhận trước khi lập đơn hoặc hóa đơn.</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn pp-btn-primary" id="scan-btn-new" ${
							caps.can_create_ai_scan ? "" : 'style="display:none;"'
						}>+ Tạo phiên quét đơn mới</button>
					</div>
				</div>

				<div style="display:grid;grid-template-columns:280px 1fr;gap:18px;align-items:start;">
					<div class="pp-panel">
						<div class="pp-panel-header">
							<h2 class="pp-panel-title">Phiên quét gần đây</h2>
							<span class="pp-help">${scans.length}</span>
						</div>
						<div style="max-height:580px;overflow-y:auto;">
							${
								scans.length
									? scans
											.map(
												(s) => `
									<div class="scan-hist-item" data-name="${PP.escape(
										s.name
									)}" style="padding:11px 14px;border-bottom:1px solid var(--pp-border);cursor:pointer;background:${
													s.name === activeName
														? "var(--pp-primary-container)"
														: "transparent"
												};">
										<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
											<span class="pp-mono" style="font-weight:700;">${PP.escape(s.name)}</span>
											${PP.statusPill(s.scan_status)}
										</div>
										<div style="font-weight:600;margin-top:3px;">${PP.escape(s.patient_name)}</div>
										<div class="pp-help" style="margin-top:2px;">${PP.escape(s.ai_mode || "Chưa chạy AI")}</div>
									</div>`
											)
											.join("")
									: `<div class="pp-empty">Chưa có phiên quét nào.</div>`
							}
						</div>
					</div>

					<div>
						${
							!activeDoc
								? `<div class="pp-panel"><div class="pp-empty">Hãy chọn một phiên quét bên trái hoặc nhấn <strong>+ Tạo phiên quét đơn mới</strong> để bắt đầu.</div></div>`
								: `
						<div class="pp-panel">
							<div class="pp-panel-header">
								<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
									<h2 class="pp-panel-title"><span class="pp-mono">${PP.escape(activeDoc.name)}</span> — ${PP.escape(
										activeDoc.patient_name
								  )}</h2>
									${PP.statusPill(activeDoc.scan_status)}
									${
										activeDoc.ai_mode
											? `<span class="pp-pill ${
													String(activeDoc.ai_mode).includes("Gemini")
														? "pp-pill-teal"
														: "pp-pill-neutral"
											  }">AI: ${PP.escape(activeDoc.ai_mode)}</span>`
											: ""
									}
									<span class="pp-pill pp-pill-neutral">Tương tác: ${PP.escape(
										PP.statusLabel(
											activeDoc.interaction_check_status || "Not Assessed"
										)
									)}</span>
								</div>
								<div class="pp-toolbar">
									<button type="button" class="pp-btn pp-btn-primary" id="scan-run-ai" ${
										caps.can_create_ai_scan ? "" : 'style="display:none;"'
									}>⌖ Quét đơn AI ngay</button>
								</div>
							</div>
							<div class="pp-panel-body">
								<div id="scan-detail-msg"></div>
								<div class="pp-tabs scan-workflow-tabs" role="tablist" aria-label="Các bước quét đơn thuốc">${scanStageTabsHtml}</div>
								<div id="scan-ocr-review"></div>
								${
									activeDoc.ai_mode && String(activeDoc.ai_mode).includes("Mock")
										? `<div class="pp-alert pp-alert-warning" data-scan-stage="ocr" style="margin-bottom:14px;">
											<strong>⚠️ Chế độ giả lập:</strong> Kết quả trích xuất là dữ liệu mẫu (chưa gọi Gemini AI thực). Dược sĩ vui lòng đối chiếu ảnh đơn thuốc gốc trước khi xác minh.
										</div>`
										: ""
								}

								<div class="pp-form-grid" style="margin-bottom:14px;">
									<div class="pp-field">
										<label class="pp-label">Họ tên bệnh nhân</label>
										<input type="text" id="scan-patient-name" class="pp-input" value="${PP.escape(
											activeDoc.patient_name || ""
										)}" ${canEditPatientName ? "" : "disabled"} />
										<div class="pp-help">OCR tự đọc tên trên đơn. Dược sĩ có thể sửa sau khi quét nếu nhận diện sai hoặc chưa rõ.</div>
									</div>
									<div class="pp-field">
										<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
											<label class="pp-label">Khách hàng mua thuốc <span class="pp-req">*</span></label>
												${
													scanLinked
														? ""
														: '<button type="button" class="pp-btn pp-btn-sm" id="scan-add-cust">＋ Khách mới</button>'
												}
										</div>
										<input type="search" id="scan-cust-search" class="pp-input" placeholder="Tìm tên, SĐT hoặc MST..." value="${PP.escape(
											scanCustomerState.query
										)}" ${scanLinked ? "disabled" : ""} />
										<select id="scan-customer" class="pp-select" ${scanLinked ? "disabled" : ""}>
											${PP.renderCustomerOptionsHtml(
												scanCustomerState.items,
												scanCustomerState.selectedObj,
												scanCustomerState.selected
											)}
										</select>
										<div class="pp-help" id="scan-cust-hint">${PP.escape(
											PP.customerPickerHintText(scanCustomerState)
										)}</div>
									</div>
									<div class="pp-field">
										<label class="pp-label">Tệp đơn thuốc riêng tư (JPG/PNG/PDF)</label>
										<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
											<input type="file" id="scan-replace-img" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf" class="pp-input" ${
												activeDoc.ocr_attempt ||
												activeDoc.prescription ||
												activeDoc.sales_invoice
													? "disabled"
													: ""
											} />
											${
												activeDoc.prescription_image
													? `<a href="${PP.escape(
															activeDoc.prescription_image
													  )}" target="_blank" rel="noopener" class="pp-pill pp-pill-neutral">🔒 Xem tệp</a>`
													: ""
											}
										</div>
										<div class="pp-help">
											${
												activeDoc.source_file_mime
													? `${PP.escape(
															activeDoc.source_file_mime
													  )} • ${PP.fmtNum(
															Math.round(
																(activeDoc.source_file_size || 0) /
																	1024
															)
													  )} KB`
													: ""
											}${
										activeDoc.retention_until
											? ` • Lưu đến: ${PP.fmtDate(
													activeDoc.retention_until
											  )}`
											: ""
								  }${
										activeDoc.consent_given
											? ` • ✓ Đã ghi nhận sự đồng ý của bệnh nhân${
													activeDoc.consent_by
														? ` (${PP.escape(activeDoc.consent_by)})`
														: ""
											  }`
											: ` • ⚠️ Chưa có sự đồng ý của bệnh nhân`
								  }
										</div>
									</div>
								</div>

								${
									activeDoc.ai_interaction_warning
										? `<div data-scan-stage="safety" style="margin-bottom:16px;border-radius:6px;overflow:hidden;">${PP.cleanInteractionWarning(
												activeDoc.ai_interaction_warning
										  )}</div>`
										: `<div data-scan-stage="safety" style="margin-bottom:16px;padding:10px 12px;border-left:4px solid #64748b;background:#f8fafc;color:#334155;border-radius:6px;">
											<strong>Kiểm tra tương tác thuốc: Chưa được đánh giá</strong>
											<div style="margin-top:4px;font-size:var(--pp-text-sm);">
												Bộ quy tắc tương tác lâm sàng tất định chưa được kích hoạt. Không có cảnh báo không đồng nghĩa với an toàn — dược sĩ bắt buộc tự rà soát lâm sàng trước khi xác minh.
											</div>
										</div>`
								}

								${(() => {
									const summaryStatus = activeDoc.ai_summary_status || "";
									if (!summaryStatus && !(scanFindings && scanFindings.length))
										return "";
									let summaryHtml = "";
									if (summaryStatus === "Valid" && activeDoc.ai_summary) {
										let cites = [];
										try {
											cites = JSON.parse(
												activeDoc.ai_summary_citations || "[]"
											);
										} catch (e) {
											cites = [];
										}
										summaryHtml = `<div class="pp-field" style="margin-bottom:10px;"><label class="pp-label">Tóm tắt AI (đã kiểm chứng trích dẫn)</label><div class="pp-help">${PP.escape(
											activeDoc.ai_summary
										)}</div>${
											cites.length
												? `<div class="pp-help">Trích dẫn: ${cites
														.map((c) => PP.escape(c))
														.join(", ")}</div>`
												: ""
										}</div>`;
									} else if (summaryStatus) {
										summaryHtml = `<div class="pp-alert pp-alert-warning" style="margin-bottom:10px;">Tóm tắt AI: <strong>${PP.escape(
											summaryStatus
										)}</strong>${
											activeDoc.ai_summary
												? `<div class="pp-help" style="margin-top:4px;">${PP.escape(
														activeDoc.ai_summary
												  )}</div>`
												: ""
										}</div>`;
									}
									const findingRows = (scanFindings || [])
										.map((f) => {
											let evNames = [];
											try {
												evNames = JSON.parse(f.evidence_names || "[]");
											} catch (e) {
												evNames = [];
											}
											const head = `<div><strong>${PP.escape(
												f.severity
											)}</strong> — ${PP.escape(
												f.ingredient_a_name || f.ingredient_a
											)} + ${PP.escape(
												f.ingredient_b_name || f.ingredient_b
											)} <span class="pp-help">(${PP.escape(
												f.status
											)})</span></div>`;
											const rec = `<div class="pp-help">${PP.escape(
												f.recommendation || ""
											)}</div>`;
											const src = `<div class="pp-help">Nguồn: ${PP.escape(
												f.source || ""
											)} ${PP.escape(f.source_version || "")}${
												evNames.length
													? ` • Bằng chứng: ${evNames
															.map((e) => PP.escape(e))
															.join(", ")}`
													: ""
											}</div>`;
											const note = f.acknowledgement_note
												? `<div class="pp-help">Ghi chú: ${PP.escape(
														f.acknowledgement_note
												  )}${
														f.acknowledged_by
															? ` — ${PP.escape(f.acknowledged_by)}`
															: ""
												  }</div>`
												: "";
											let actions = "";
											if (f.status !== "Resolved") {
												const ackBtn =
													f.status === "Open"
														? `<button type="button" class="pp-btn pp-btn-sm scan-finding-act" data-finding="${PP.escape(
																f.name
														  )}" data-action="acknowledge">Xác nhận</button>`
														: "";
												const escBtn =
													f.status !== "Escalated"
														? `<button type="button" class="pp-btn pp-btn-sm scan-finding-act" data-finding="${PP.escape(
																f.name
														  )}" data-action="escalate">Escalate</button>`
														: "";
												actions = `<div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap;"><input type="text" class="pp-input scan-finding-note" data-finding="${PP.escape(
													f.name
												)}" placeholder="Ghi chú quyết định (bắt buộc)..." style="flex:1;min-width:180px;" />${ackBtn}${escBtn}<button type="button" class="pp-btn pp-btn-sm scan-finding-act" data-finding="${PP.escape(
													f.name
												)}" data-action="resolve">Resolved</button></div>`;
											}
											return `<div style="border:1px solid #e5e7eb;border-radius:6px;padding:8px 10px;margin-bottom:8px;">${head}${rec}${src}${note}${actions}</div>`;
										})
										.join("");
									return `<div style="margin-bottom:16px;"><label class="pp-label">Tương tác thuốc đã duyệt trên đơn này</label>${
										findingRows ||
										'<div class="pp-help">Chưa có cảnh báo tương tác.</div>'
									}${summaryHtml}<button type="button" class="pp-btn pp-btn-sm" id="scan-summary-btn">Tạo tóm tắt AI</button></div>`;
								})()}

								${
									activeDoc.scan_status === "Invoice Draft" &&
									activeDoc.sales_invoice
										? `<div class="pp-alert pp-alert-warning" data-scan-stage="verification" style="margin-bottom:14px;">
											Hóa đơn <strong>${PP.escape(
												activeDoc.sales_invoice
											)}</strong> đang ở trạng thái <strong>nháp</strong> — chưa trừ tồn kho và chưa ghi doanh thu. Vui lòng mở hóa đơn để ghi sổ hoặc hủy liên kết nháp.
										</div>`
										: ""
								}

								${
									activeDoc.prescription
										? `<div class="pp-alert pp-alert-info" style="margin-bottom:14px;">
											Đơn thuốc <a href="#prescriptions/${PP.escape(
												activeDoc.prescription
											)}" class="pp-mono"><strong>${PP.escape(
												activeDoc.prescription
										  )}</strong></a> đã được tạo — danh sách thuốc được khóa theo đơn để tránh lệch số lượng khi lập hóa đơn.
										</div>`
										: ""
								}

										<div data-scan-stage="matching" style="margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;">
									<label class="pp-label">Đối chiếu thuốc đã chọn</label>
									<span class="pp-help">Chọn thuốc ở phần 2. Nếu bỏ qua dòng, có thể nhập một lý do chung cạnh nút tiếp tục.</span>
								</div>
								<div class="pp-table-wrap" style="border:1px solid var(--pp-border);border-radius:6px;margin-bottom:16px;">
									<table class="pp-table">
										<thead>
										<tr>
											<th>Thuốc đọc được và quyết định</th>
											<th style="width:75px;">SL</th>
											<th>Liều dùng</th>
											<th>Gợi ý lô FEFO &amp; tồn bán</th>
										<th style="width:180px;">Bỏ qua dòng</th>
										</tr>
									</thead>
									<tbody>
										${
											(activeDoc.items || []).length
												? (activeDoc.items || [])
														.map((row) => {
															const isSkipped =
																row.resolution_status ===
																"Skipped";
															const canSkipRow =
																workflowState === "Matching" &&
																!activeDoc.prescription &&
																!activeDoc.sales_invoice;
															const selectedCode =
																row.review_selected_item ||
																row.matched_item ||
																"";
															const selectedLabel = selectedCode
																? scanPickerLabel({
																		...row,
																		matched_item: selectedCode,
																  })
																: "Chưa chọn thuốc ở phần 2";
															const originalName =
																row.extracted_drug_name || "";
															return `<tr class="scan-item-row"${
																isSkipped
																	? ' style="background:#f1f5f9;opacity:0.9;"'
																	: !selectedCode
																	? ' style="background:#fef9c3;"'
																	: ""
															}>
														<td>
															<div><span class="pp-help">Tên thuốc đọc từ đơn</span><div><strong>${PP.escape(
																originalName
															)}</strong></div></div>
															<div style="margin-top:8px;"><span class="pp-help">Thuốc được dược sĩ quyết định</span><div>${PP.escape(
																selectedLabel
															)}</div></div>
															<input type="hidden" class="scan-in-drug" value="${PP.escape(originalName)}" />
										<input type="hidden" class="scan-in-match" value="${PP.escape(selectedCode)}" />
															<input type="hidden" class="scan-in-qty" value="${PP.escape(row.qty || 1)}" />
															<input type="hidden" class="scan-in-dose" value="${PP.escape(row.dosage_instruction || "")}" />
															<input type="hidden" class="scan-in-serial" value="${PP.escape(row.serial_no || "")}" />
														</td>
														<td>${PP.fmtNum(row.qty || 1)}</td>
														<td>${PP.escape(row.dosage_instruction || "—")}</td>
														<td>${
															row.suggested_batch
																? `<div><a href="#batches/${PP.escape(
																		row.suggested_batch
																  )}" class="pp-mono"><strong>${PP.escape(
																		row.suggested_batch
																  )}</strong></a></div><div class="pp-help">HSD: ${PP.fmtDate(
																		row.batch_expiry
																  )} · Tồn: <strong>${PP.fmtNum(
																		row.available_qty
																  )}</strong> ${PP.escape(
																		row.uom || ""
																  )}</div>`
																: `<span class="pp-help">Tồn khả dụng: ${PP.fmtNum(
																		row.available_qty || 0
																  )} ${PP.escape(
																		row.uom || ""
																  )}</span>`
														}</td>
										<td><label class="pp-check-row" style="font-size:var(--pp-text-sm);"><input type="checkbox" class="scan-in-skip" ${
											isSkipped ? "checked" : ""
										} ${
																canSkipRow ? "" : "disabled"
															} /><span>Bỏ qua dòng này</span></label></td>
													</tr>`;
														})
														.join("")
												: `<tr><td colspan="5" class="pp-empty">Chưa có dòng thuốc OCR.</td></tr>`
										}
									</tbody>
								</table>
							</div>
											${
												workflowState === "Matching"
													? `<div id="scan-match-actions" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:14px;"><button type="button" class="pp-btn pp-btn-primary" id="scan-continue-safety-btn">Tiếp tục: Rà soát an toàn</button><label id="scan-skip-reason-wrap" class="pp-field" style="display:${
															(activeDoc.items || []).some(
																(item) =>
																	item.resolution_status ===
																	"Skipped"
															)
																? "flex"
																: "none"
													  };margin:0;min-width:240px;flex:1;max-width:480px;"><span class="pp-label">Lý do bỏ qua (nếu cần)</span><input type="text" class="pp-input" id="scan-skip-reason" placeholder="Nhập lý do chung nếu cần..." value="${PP.escape(
															activeDoc.partial_sale_reason ||
																(activeDoc.items || []).find(
																	(item) =>
																		item.resolution_status ===
																			"Skipped" &&
																		item.resolution_reason
																)?.resolution_reason ||
																""
													  )}" /></label></div>`
													: ""
											}

								<div style="background:var(--pp-bg);border:1px solid var(--pp-border);border-radius:8px;padding:14px 16px;display:flex;flex-direction:column;gap:12px;">
									<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
										<div>
											<div style="font-weight:600;margin-bottom:4px;">
												Trạng thái xác minh chuyên môn của dược sĩ:
												${
													activeDoc.verified_by_pharmacist
														? `<span class="pp-pill pp-pill-verified">✓ Đã xác minh</span>`
														: `<span class="pp-pill pp-pill-quarantine">Chưa xác minh</span>`
												}
											</div>
											${
												activeDoc.verified_by
													? `<div class="pp-help">Đã xác minh bởi <strong>${PP.escape(
															activeDoc.verified_by
													  )}</strong> lúc ${PP.fmtDateTime(
															activeDoc.verified_on
													  )}</div>`
													: `<div class="pp-help">${
															caps.can_verify_rx
																? "Dược sĩ đối chiếu ảnh đơn gốc và tự rà soát lâm sàng (kiểm tra tương tác chưa được đánh giá), sau đó nhấn xác minh phiên quét trước khi tạo chứng từ."
																: "Chỉ dược sĩ mới có quyền xác minh phiên quét đơn thuốc."
													  }</div>`
											}
										</div>
										<div style="display:flex;gap:8px;flex-wrap:wrap;">
											${
												caps.can_verify_rx &&
												!scanLinked &&
												!activeDoc.verified_by_pharmacist
													? `<button type="button" class="pp-btn pp-btn-primary" id="scan-verify-btn">✓ Xác minh phiên quét</button>`
													: ""
											}
											${
												caps.can_verify_rx &&
												!scanLinked &&
												activeDoc.verified_by_pharmacist &&
												activeDoc.scan_status !== "Invoiced" &&
												activeDoc.scan_status !== "Invoice Draft"
													? `<button type="button" class="pp-btn" id="scan-unverify-btn">↺ Bỏ xác minh</button>`
													: ""
											}
										</div>
									</div>

									<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;border-top:1px solid var(--pp-border);padding-top:10px;">
										<div style="display:flex;gap:8px;flex-wrap:wrap;">
											${
												activeDoc.prescription
													? `<a href="#prescriptions" class="pp-pill pp-pill-verified">Đơn thuốc: ${PP.escape(
															activeDoc.prescription
													  )}</a>`
													: ""
											}
											${
												activeDoc.sales_invoice
													? `<a href="#sales-invoices/${PP.escape(
															activeDoc.sales_invoice
													  )}" class="pp-pill pp-pill-released">Hóa đơn: ${PP.escape(
															activeDoc.sales_invoice
													  )}</a>`
													: ""
											}
										</div>
										<div style="display:flex;gap:8px;flex-wrap:wrap;">
											${
												caps.can_verify_rx &&
												activeDoc.scan_status === "Invoice Draft" &&
												activeDoc.sales_invoice
													? `<a href="#sales-invoices/${PP.escape(
															activeDoc.sales_invoice
													  )}" class="pp-btn pp-btn-primary">↗ Mở hóa đơn để ghi sổ</a>
													   ${
															scanLinked
																? ""
																: '<button type="button" class="pp-btn" id="scan-unlink-draft">✕ Hủy liên kết nháp</button>'
														}`
													: caps.can_verify_rx
													? `${
															!scanLinked
																? `<button type="button" class="pp-btn" id="scan-create-rx" ${
																		canCreateDocuments
																			? ""
																			: "disabled"
																  }>✚ Tạo đơn thuốc</button>`
																: ""
													  }
													   ${
															!activeDoc.sales_invoice
																? `<button type="button" class="pp-btn pp-btn-primary" id="scan-create-sinv" ${
																		canCreateDocuments
																			? ""
																			: "disabled"
																  }>▤ Tạo hóa đơn</button>`
																: ""
														}`
													: `<span class="pp-help">Chỉ dược sĩ mới được lập đơn thuốc / hóa đơn từ phiên quét AI.</span>`
											}
											${
												unresolvedRows.length
													? `<div class="pp-help" style="color:#991b1b;">⚠️ ${PP.escape(
															unresolvedRows.join("; ")
													  )}. Quay lại Đối chiếu thuốc để chốt mã thuốc hoặc bỏ qua kèm lý do, rồi tiếp tục rà soát và xác minh.</div>`
													: ""
											}
										</div>
									</div>
								</div>
							</div>
						</div>`
						}
					</div>
				</div>
			`;

			const stageBody = container.querySelector(".pp-panel-body");
			if (stageBody) {
				const stageNav = stageBody.querySelector(".scan-workflow-tabs");
				const stageMessage = stageBody.querySelector("#scan-detail-msg");
				const stagePanels = Object.fromEntries(
					scanStageTabs.map((stage) => {
						const panel = document.createElement("section");
						panel.className = "scan-stage-panel";
						panel.dataset.scanStagePanel = stage.id;
						panel.setAttribute("role", "tabpanel");
						panel.hidden = true;
						return [stage.id, panel];
					})
				);
				const existingNodes = Array.from(stageBody.children).filter(
					(node) => node !== stageNav && node !== stageMessage
				);
				const stageForNode = (node) => {
					const declaredStage = node.dataset.scanStage;
					if (stagePanels[declaredStage]) return declaredStage;
					const has = (selector) =>
						node.matches(selector) || Boolean(node.querySelector(selector));
					if (node.id === "scan-ocr-review" || has("textarea[readonly]")) return "ocr";
					if (node.matches(".pp-form-grid")) return "intake";
					if (has("#scan-summary-btn")) return "safety";
					if (has(".scan-item-row") || has("#scan-continue-safety-btn"))
						return "matching";
					if (
						has(
							"#scan-verify-btn, #scan-unverify-btn, #scan-create-rx, #scan-create-sinv, #scan-unlink-draft, a[href^='#prescriptions'], a[href^='#sales-invoices']"
						)
					)
						return "verification";
					return "intake";
				};
				existingNodes.forEach((node) => stagePanels[stageForNode(node)].append(node));
				scanStageTabs.forEach((stage) => stageBody.append(stagePanels[stage.id]));
				const verificationSummary = document.createElement("div");
				verificationSummary.className = "pp-panel";
				verificationSummary.style.cssText = "margin-bottom:14px;padding:14px;";
				const verificationItems = (activeDoc.items || [])
					.map((row, index) => {
						const changedFields = window.PharmaScanReview.changedFields(
							activeDoc,
							row,
							index
						);
						const isSkipped = row.resolution_status === "Skipped";
						const appearance = window.PharmaScanReview.rowAppearance(
							isSkipped,
							changedFields.length > 0
						);
						const decidedCode = row.matched_item || row.review_selected_item || "";
						const decidedLabel =
							row.resolution_status === "Skipped"
								? "Đã bỏ qua dòng này"
								: decidedCode
								? scanPickerLabel({ matched_item: decidedCode })
								: "Chưa có thuốc được dược sĩ chọn";
						return `<div class="scan-verification-row ${
							appearance.className
						}" style="padding:10px;border-top:1px solid var(--pp-border);${
							appearance.style
						}">
						${
							changedFields.length
								? `<div style="color:${
										isSkipped ? "#475569" : "#1d4ed8"
								  };font-weight:600;">${
										isSkipped ? "Đã bỏ qua" : "Đã thay đổi / quyết định"
								  }: ${PP.escape(changedFields.join(", "))}</div>`
								: ""
						}
						<div class="pp-help">Dòng ${index + 1} · Tên thuốc đọc từ đơn (OCR)</div>
						<div><strong>${PP.escape(row.extracted_drug_name || "—")}</strong></div>
						<div class="pp-help" style="margin-top:6px;">Thuốc được dược sĩ quyết định</div>
						<div>${PP.escape(decidedLabel)}</div>
						${
							isSkipped
								? `<div class="pp-help">Lý do bỏ qua: ${PP.escape(
										row.resolution_reason || "Chưa ghi lý do"
								  )}</div>`
								: ""
						}
						<div class="pp-help">Số lượng: ${PP.fmtNum(row.qty || 0)} · Liều dùng: ${PP.escape(
							row.dosage_instruction || "—"
						)}</div>
					</div>`;
					})
					.join("");
				verificationSummary.innerHTML = `${
					scanLinked
						? '<div class="pp-alert pp-alert-info">Phiên quét đã liên kết chứng từ — đang ở chế độ chỉ xem.</div>'
						: ""
				}
					<div style="font-size:16px;font-weight:700;margin-bottom:10px;">Thông tin xác minh &amp; chứng từ</div>
					<div style="margin-bottom:10px;"><span class="pp-help">Tên bệnh nhân</span><div><strong>${PP.escape(
						activeDoc.patient_name || "Chưa có tên bệnh nhân"
					)}</strong></div></div>
					<div style="font-weight:600;">Danh sách thuốc đã chốt</div>
					${
						verificationItems ||
						'<div class="pp-help" style="padding-top:8px;">Chưa có dòng thuốc OCR.</div>'
					}`;
				stagePanels.verification.prepend(verificationSummary);
				if (scanLinked) {
					[
						stagePanels.intake,
						stagePanels.ocr,
						stagePanels.matching,
						stagePanels.safety,
					].forEach((panel) => {
						panel
							.querySelectorAll("button, input, select, textarea")
							.forEach((control) => {
								control.disabled = true;
							});
					});
				}
				const continueSafetyWrapper = stageBody.querySelector(
					"#scan-continue-safety-btn"
				)?.parentElement;
				if (continueSafetyWrapper) {
					continueSafetyWrapper.style.justifyContent = "flex-start";
					stagePanels.matching.prepend(continueSafetyWrapper);
				}
				if (workflowState === "Safety Review" && caps.can_verify_rx && !scanLinked) {
					const continueVerification = document.createElement("div");
					continueVerification.style.cssText =
						"display:flex;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:14px;padding:12px;border:1px solid var(--pp-border);border-radius:8px;background:var(--pp-bg);";
					const reasonField = document.createElement("label");
					reasonField.className = "pp-field";
					reasonField.style.cssText = "flex:1;min-width:260px;margin:0;";
					const reasonLabel = document.createElement("span");
					reasonLabel.className = "pp-label";
					reasonLabel.textContent = "Ghi chú rà soát lâm sàng (bắt buộc)";
					const reasonInput = document.createElement("input");
					reasonInput.type = "text";
					reasonInput.id = "scan-safety-ready-reason";
					reasonInput.className = "pp-input";
					reasonInput.placeholder = "Ghi nhận kết luận rà soát trước khi xác minh...";
					reasonField.append(reasonLabel, reasonInput);
					const continueButton = document.createElement("button");
					continueButton.type = "button";
					continueButton.className = "pp-btn pp-btn-primary";
					continueButton.id = "scan-continue-verification-btn";
					continueButton.textContent = "Tiếp tục: Xác minh & chứng từ";
					continueButton.onclick = async () => {
						const reason = reasonInput.value.trim();
						if (!reason) {
							msgBox.innerHTML =
								'<div class="pp-alert pp-alert-error">Nhập ghi chú rà soát lâm sàng trước khi tiếp tục.</div>';
							reasonInput.focus();
							return;
						}
						continueButton.disabled = true;
						msgBox.innerHTML = "";
						try {
							activeDoc = await PP.call(
								"pharma_supply_chain.scan_review.advance_review",
								{
									name: activeDoc.name,
									expected_modified: activeDoc.modified,
									target: "Ready",
									reason,
								}
							);
							scans = await PP.list(
								"pharma_supply_chain.api.portal.list_prescription_scans"
							);
							preferredScanStage = "verification";
							PP.toast(
								"Đã hoàn tất rà soát an toàn. Có thể xác minh và lập chứng từ."
							);
							render();
						} catch (err) {
							continueButton.disabled = false;
							msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message || "Không thể chuyển sang bước xác minh."
							)}</div>`;
						}
					};
					continueVerification.append(reasonField, continueButton);
					stagePanels.safety.prepend(continueVerification);
				}
				const scanRunButton = container.querySelector("#scan-run-ai");
				if (scanRunButton) {
					const slot = document.createElement("div");
					slot.className = "scan-ocr-run-slot";
					scanRunButton.hidden =
						!["Pending", "Failed"].includes(workflowState) ||
						Boolean(activeDoc && activeDoc.ocr_result_json);
					if (["Queued", "Processing", "OCR Running"].includes(workflowState)) {
						const note = document.createElement("span");
						note.className = "pp-help";
						note.textContent = "AI đang xử lý; trạng thái tự cập nhật mỗi 5 giây.";
						slot.append(note);
					}
					slot.append(scanRunButton);
					const refreshButton = document.createElement("button");
					refreshButton.type = "button";
					refreshButton.className = "pp-btn";
					refreshButton.id = "scan-refresh-status";
					refreshButton.textContent = "↻ Tải lại trạng thái";
					refreshButton.onclick = async () => {
						const requestedName = activeName;
						refreshButton.disabled = true;
						refreshButton.textContent = "Đang tải...";
						try {
							const latest = await PP.call(
								"pharma_supply_chain.api.portal.get_prescription_scan",
								{ name: requestedName }
							);
							if (requestedName !== activeName) return;
							activeDoc = latest;
							scans = await PP.list(
								"pharma_supply_chain.api.portal.list_prescription_scans"
							);
							render();
						} catch (err) {
							PP.toast(
								err.message || "Không tải được trạng thái phiên quét.",
								"error"
							);
							refreshButton.disabled = false;
							refreshButton.textContent = "↻ Tải lại trạng thái";
						}
					};
					if (["OCR Review", "Matching"].includes(workflowState) && caps.can_verify_rx) {
						const nextStepButton = document.createElement("button");
						nextStepButton.type = "button";
						nextStepButton.className = "pp-btn pp-btn-primary";
						nextStepButton.textContent = "Tiếp tục: đối chiếu thuốc";
						nextStepButton.onclick = async () => {
							nextStepButton.disabled = true;
							try {
								await savePendingOcr();
								if (workflowState !== "Matching")
									activeDoc = await PP.call(
										"pharma_supply_chain.scan_review.advance_review",
										{
											name: activeDoc.name,
											expected_modified: activeDoc.modified,
											target: "Matching",
											reason: "",
										}
									);
								scans = await PP.list(
									"pharma_supply_chain.api.portal.list_prescription_scans"
								);
								preferredScanStage = "matching";
								render();
							} catch (err) {
								PP.toast(
									err.message || "Không chuyển được sang bước đối chiếu thuốc.",
									"error"
								);
								nextStepButton.disabled = false;
							}
						};
						slot.append(nextStepButton);
					}
					slot.append(refreshButton);
					stagePanels.ocr.prepend(slot);
				}
				const showScanStage = (stageId) => {
					Object.entries(stagePanels).forEach(([id, panel]) => {
						panel.hidden = id !== stageId;
					});
					stageNav.querySelectorAll(".scan-workflow-tab").forEach((button) => {
						const selected = button.dataset.scanTab === stageId;
						button.classList.toggle("active", selected);
						button.setAttribute("aria-selected", selected ? "true" : "false");
					});
				};
				stageNav
					.querySelectorAll(".scan-workflow-tab:not(:disabled)")
					.forEach((button) => {
						button.onclick = async () => {
							const targetStage = button.dataset.scanTab;
							if (
								targetStage === "matching" &&
								workflowState === "Matching" &&
								caps.can_verify_rx
							) {
								button.disabled = true;
								try {
									await savePendingOcr();
									preferredScanStage = "matching";
									render();
								} catch (err) {
									PP.toast(
										err.message || "Không lưu được OCR trước khi chuyển bước.",
										"error"
									);
									button.disabled = false;
								}
								return;
							}
							if (
								caps.can_verify_rx &&
								["Safety Review", "Ready"].includes(workflowState) &&
								["ocr", "matching"].includes(targetStage)
							) {
								button.disabled = true;
								try {
									let reopenedDoc = await PP.call(
										"pharma_supply_chain.scan_review.advance_review",
										{
											name: activeDoc.name,
											expected_modified: activeDoc.modified,
											target: "OCR Review",
											reason: "",
										}
									);
									if (targetStage === "matching") {
										reopenedDoc = await PP.call(
											"pharma_supply_chain.scan_review.advance_review",
											{
												name: reopenedDoc.name,
												expected_modified: reopenedDoc.modified,
												target: "Matching",
												reason: "",
											}
										);
									}
									activeDoc = reopenedDoc;
									scans = await PP.list(
										"pharma_supply_chain.api.portal.list_prescription_scans"
									);
									preferredScanStage = targetStage;
									render();
								} catch (err) {
									try {
										activeDoc = await PP.call(
											"pharma_supply_chain.api.portal.get_prescription_scan",
											{ name: activeName }
										);
										scans = await PP.list(
											"pharma_supply_chain.api.portal.list_prescription_scans"
										);
										preferredScanStage = null;
										render();
									} catch (_refreshErr) {
										// Keep the current scan visible if refreshing also fails.
									}
									PP.toast(
										err.message || "Không thể quay lại bước chỉnh sửa.",
										"error"
									);
								}
								return;
							}
							if (targetStage === "matching" && canAdvanceToMatching) {
								button.disabled = true;
								try {
									await savePendingOcr();
									activeDoc = await PP.call(
										"pharma_supply_chain.scan_review.advance_review",
										{
											name: activeDoc.name,
											expected_modified: activeDoc.modified,
											target: "Matching",
											reason: "",
										}
									);
									scans = await PP.list(
										"pharma_supply_chain.api.portal.list_prescription_scans"
									);
									preferredScanStage = "matching";
									render();
								} catch (err) {
									PP.toast(
										err.message ||
											"Không chuyển được sang bước đối chiếu thuốc.",
										"error"
									);
									button.disabled = false;
								}
								return;
							}
							preferredScanStage = targetStage;
							showScanStage(targetStage);
						};
					});
				showScanStage(activeStageId);
			}

			if (["Queued", "Processing", "OCR Running"].includes(workflowState)) {
				scanRefreshTimer = setInterval(async () => {
					if (scanRefreshBusy || !activeName || !activeDoc) return;
					scanRefreshBusy = true;
					const requestedName = activeName;
					try {
						const latest = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_scan",
							{ name: requestedName }
						);
						if (
							requestedName === activeName &&
							(latest.modified !== activeDoc.modified ||
								latest.scan_status !== activeDoc.scan_status ||
								latest.workflow_state !== activeDoc.workflow_state)
						) {
							activeDoc = latest;
							scans = await PP.list(
								"pharma_supply_chain.api.portal.list_prescription_scans"
							);
							render();
						}
					} catch (err) {
						console.warn("Could not refresh prescription scan status", err);
					} finally {
						scanRefreshBusy = false;
					}
				}, 5000);
			}

			document.getElementById("scan-btn-new").onclick = openNewScanModal;

			container.querySelectorAll(".scan-hist-item").forEach((el) => {
				el.onclick = async () => {
					activeName = el.getAttribute("data-name");
					preferredScanStage = null;
					activeDoc = await PP.call(
						"pharma_supply_chain.api.portal.get_prescription_scan",
						{ name: activeName }
					);
					syncCustomerStateForActiveDoc();
					await refreshFindings();
					render();
				};
			});

			if (!activeDoc) return;

			const msgBox = document.getElementById("scan-detail-msg");
			if (activeDoc.ocr_attempt) {
				ocrReviewController = window.PharmaOCRReview(
					document.getElementById("scan-ocr-review"),
					activeDoc,
					PP.call,
					(doc, options) => {
						activeDoc = doc;
						if (!options || !options.preserveEdits) render();
					},
					caps.can_verify_rx,
					{ ocrOnly: true, canCreateScan: Boolean(caps.can_create_ai_scan) }
				);
			} else {
				document.getElementById("scan-ocr-review").replaceChildren();
			}
			if (activeDoc.ocr_attempt) {
				container
					.querySelectorAll(".scan-item-row input, .scan-item-row select")
					.forEach((input) => {
						input.disabled =
							activeDoc.workflow_state !== "Matching" ||
							input.matches(".scan-in-drug, .scan-in-qty, .scan-in-dose");
					});
				document.getElementById("scan-run-ai").disabled = !["Pending", "Failed"].includes(
					activeDoc.workflow_state
				);
			}

			container.querySelectorAll(".scan-finding-act").forEach((btn) => {
				btn.onclick = async () => {
					const fname = btn.getAttribute("data-finding");
					const action = btn.getAttribute("data-action");
					const noteInput = container.querySelector(
						`.scan-finding-note[data-finding="${CSS.escape(fname)}"]`
					);
					const note = noteInput ? noteInput.value.trim() : "";
					if (!note) {
						PP.toast("Cần ghi chú quyết định cho cảnh báo tương tác.", "error");
						return;
					}
					try {
						await PP.call(`pharma_supply_chain.finding_workflow.${action}_finding`, {
							finding: fname,
							note,
						});
						PP.toast("Đã cập nhật cảnh báo tương tác.");
						await refreshFindings();
						render();
					} catch (err) {
						PP.toast(err.message, "error");
					}
				};
			});
			const summaryBtn = document.getElementById("scan-summary-btn");
			if (summaryBtn) {
				summaryBtn.onclick = async () => {
					try {
						await PP.call(
							"pharma_supply_chain.finding_workflow.generate_scan_summary",
							{
								scan: activeName,
							}
						);
						activeDoc = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_scan",
							{ name: activeName }
						);
						await refreshFindings();
						render();
					} catch (err) {
						PP.toast(err.message, "error");
					}
				};
			}
			PP.bindDrugPickers(container);

			container.querySelectorAll(".scan-rag-pick").forEach((select) => {
				select.onchange = () => {
					const tr = select.closest("tr.scan-item-row");
					if (!tr) return;
					const code = select.value || "";
					const hidden = tr.querySelector(".scan-in-match");
					const selectedOption = select.options[select.selectedIndex];
					if (hidden) hidden.value = code;
					const searchEl = tr.querySelector(".drug-search");
					if (searchEl && selectedOption && code) {
						searchEl.value =
							selectedOption.dataset.label || selectedOption.textContent.trim();
					}
					const skipEl = tr.querySelector(".scan-in-skip");
					if (skipEl) skipEl.checked = false;
					syncSkipReasonVisibility();
				};
			});
			const syncSkipReasonVisibility = () => {
				const reasonWrap = document.getElementById("scan-skip-reason-wrap");
				if (!reasonWrap) return;
				const anySkipped = Array.from(container.querySelectorAll(".scan-in-skip")).some(
					(checkbox) => checkbox.checked
				);
				reasonWrap.style.display = anySkipped ? "flex" : "none";
			};
			container.querySelectorAll(".scan-in-skip").forEach((checkbox) => {
				checkbox.onchange = () => {
					const row = checkbox.closest("tr.scan-item-row");
					if (row) row.classList.toggle("scan-item-skipped", checkbox.checked);
					syncSkipReasonVisibility();
				};
			});
			syncSkipReasonVisibility();

			PP.bindCustomerPicker({
				searchInputId: "scan-cust-search",
				selectId: "scan-customer",
				addBtnId: "scan-add-cust",
				hintId: "scan-cust-hint",
				state: scanCustomerState,
				getDefaultName: () => (activeDoc && activeDoc.patient_name) || "",
				onSelect(val) {
					if (activeDoc) activeDoc.customer = val;
				},
			});

			document.getElementById("scan-replace-img").onchange = async (e) => {
				const f = e.target.files && e.target.files[0];
				if (!f) return;
				msgBox.innerHTML = `<div class="pp-alert pp-alert-info">Đang tải ảnh đơn thuốc riêng tư...</div>`;
				try {
					const url = await PP.uploadPrivateFile(f, "Prescription Scan", activeDoc.name);
					activeDoc = await PP.call(
						"pharma_supply_chain.api.portal.update_prescription_scan",
						{
							name: activeDoc.name,
							expected_modified: activeDoc.modified,
							prescription_image: url,
						}
					);
					PP.toast("Đã cập nhật ảnh đơn thuốc riêng tư.");
					render();
				} catch (err) {
					msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
						err.message
					)}</div>`;
				}
			};

			document.getElementById("scan-run-ai").onclick = async () => {
				const btn = document.getElementById("scan-run-ai");
				btn.disabled = true;
				btn.textContent = "Đang phân tích AI...";
				msgBox.innerHTML = `<div class="pp-alert pp-alert-info">AI đang đọc đơn thuốc, đối chiếu danh mục hoạt chất và tìm lô FEFO khả dụng...</div>`;
				try {
					let res = await PP.call("pharma_supply_chain.scan_review.start_ocr", {
						name: activeDoc.name,
						expected_modified: activeDoc.modified,
					});
					// AI-08: live Gemini runs in a background job — poll every
					// 2s (max 60s) until the scan is Scanned or Failed.
					if (res.scan_status === "Processing") {
						let done = false;
						for (let i = 0; i < 30; i++) {
							await new Promise((r) => setTimeout(r, 2000));
							const latest = await PP.call(
								"pharma_supply_chain.api.portal.get_prescription_scan",
								{ name: activeDoc.name }
							);
							if (latest.scan_status === "Scanned") {
								res = latest;
								done = true;
								break;
							}
							if (latest.scan_status === "Failed") {
								msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
									`Không gọi được AI: ${
										latest.ai_scan_error || "lỗi không xác định"
									}. Bạn có thể nhập tay hoặc bấm quét lại.`
								)}</div>`;
								btn.disabled = false;
								btn.textContent = "⌖ Quét đơn AI ngay";
								scans = await PP.list(
									"pharma_supply_chain.api.portal.list_prescription_scans"
								);
								activeDoc = latest;
								render();
								return;
							}
						}
						if (!done) {
							msgBox.innerHTML = `<div class="pp-alert pp-alert-info">AI vẫn đang xử lý, vui lòng tải lại trang sau ít phút để xem kết quả.</div>`;
							btn.disabled = false;
							btn.textContent = "⌖ Quét đơn AI ngay";
							scans = await PP.list(
								"pharma_supply_chain.api.portal.list_prescription_scans"
							);
							activeDoc = await PP.call(
								"pharma_supply_chain.api.portal.get_prescription_scan",
								{ name: activeDoc.name }
							);
							render();
							return;
						}
					}
					PP.toast(
						`Quét AI hoàn tất (${res.ai_mode}): nhận diện ${
							res.items_count != null ? res.items_count : (res.items || []).length
						} thuốc.`
					);
					scans = await PP.list(
						"pharma_supply_chain.api.portal.list_prescription_scans"
					);
					activeDoc = await PP.call(
						"pharma_supply_chain.api.portal.get_prescription_scan",
						{ name: activeDoc.name }
					);
					render();
				} catch (err) {
					btn.disabled = false;
					btn.textContent = "⌖ Quét đơn AI ngay";
					msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
						err.message
					)}</div>`;
				}
			};

			async function saveCurrentEdits() {
				if (
					activeDoc.ocr_attempt &&
					["OCR Review", "Matching"].includes(activeDoc.workflow_state)
				)
					await savePendingOcr();
				const editedItems =
					activeDoc.prescription ||
					(activeDoc.ocr_attempt && activeDoc.workflow_state !== "Matching")
						? []
						: collectEditedItemsFromDom();
				if (activeDoc.ocr_attempt)
					editedItems.forEach((row, i) => {
						row.name = activeDoc.items[i].name;
					});
				const cust = document.getElementById("scan-customer").value;
				activeDoc = await PP.call(
					"pharma_supply_chain.api.portal.update_prescription_scan",
					{
						name: activeDoc.name,
						expected_modified: activeDoc.modified,
						customer: cust,
						patient_name: document.getElementById("scan-patient-name").value.trim(),
						items: editedItems.length ? editedItems : undefined,
					}
				);
				scans = await PP.list("pharma_supply_chain.api.portal.list_prescription_scans");
			}

			const continueSafetyBtn = document.getElementById("scan-continue-safety-btn");
			if (continueSafetyBtn) {
				continueSafetyBtn.onclick = async () => {
					continueSafetyBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						const missingSkipReasons = window.PharmaScanReview.missingSkipReasons(
							collectEditedItemsFromDom()
						);
						if (missingSkipReasons.length) {
							document.getElementById("scan-skip-reason")?.focus();
							throw new Error(
								`Dòng ${missingSkipReasons.join(
									", "
								)}: chưa ghi lý do bỏ qua. Dược sĩ cần nhập lý do bỏ qua trước khi chuyển sang bước 4 — Rà soát an toàn.`
							);
						}
						await saveCurrentEdits();
						activeDoc = await PP.call(
							"pharma_supply_chain.scan_review.advance_review",
							{
								name: activeDoc.name,
								expected_modified: activeDoc.modified,
								target: "Safety Review",
								reason: "",
							}
						);
						scans = await PP.list(
							"pharma_supply_chain.api.portal.list_prescription_scans"
						);
						preferredScanStage = "safety";
						PP.toast("Đã lưu đối chiếu thuốc và chuyển sang rà soát an toàn.");
						render();
					} catch (err) {
						continueSafetyBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message || "Không thể chuyển bước."
						)}</div>`;
					}
				};
			}

			const verifyBtn = document.getElementById("scan-verify-btn");
			if (verifyBtn) {
				verifyBtn.onclick = async () => {
					verifyBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						await saveCurrentEdits();
						activeDoc = await PP.call(
							"pharma_supply_chain.api.portal.verify_prescription_scan",
							{
								name: activeDoc.name,
								verified: 1,
								expected_modified: activeDoc.modified,
							}
						);
						scans = await PP.list(
							"pharma_supply_chain.api.portal.list_prescription_scans",
							{ limit: 100 }
						);
						PP.toast("Dược sĩ đã xác minh phiên quét đơn thuốc.");
						render();
					} catch (err) {
						verifyBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}

			const unverifyBtn = document.getElementById("scan-unverify-btn");
			if (unverifyBtn) {
				unverifyBtn.onclick = async () => {
					unverifyBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						activeDoc = await PP.call(
							"pharma_supply_chain.api.portal.verify_prescription_scan",
							{
								name: activeDoc.name,
								verified: 0,
								expected_modified: activeDoc.modified,
							}
						);
						scans = await PP.list(
							"pharma_supply_chain.api.portal.list_prescription_scans",
							{ limit: 100 }
						);
						PP.toast("Đã hủy trạng thái xác minh phiên quét.");
						render();
					} catch (err) {
						unverifyBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}

			const createRxBtn = document.getElementById("scan-create-rx");
			if (createRxBtn) {
				createRxBtn.onclick = async () => {
					createRxBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						await saveCurrentEdits();
						const res = await PP.call(
							"pharma_supply_chain.api.prescription_ai.create_prescription_from_scan",
							{
								docname: activeDoc.name,
							}
						);
						PP.toast(`Đã tạo chứng từ đơn thuốc ${res.prescription}.`);
						await PP.refreshBootstrap();
						activeDoc = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_scan",
							{ name: activeDoc.name }
						);
						render();
					} catch (err) {
						createRxBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}

			const createSinvBtn = document.getElementById("scan-create-sinv");
			if (createSinvBtn) {
				createSinvBtn.onclick = async () => {
					const selectedCust =
						(document.getElementById("scan-customer") &&
							document.getElementById("scan-customer").value) ||
						"";
					if (!selectedCust) {
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng chọn hoặc tạo mới <strong>khách hàng</strong> trước khi lập hóa đơn bán.</div>`;
						const searchEl = document.getElementById("scan-cust-search");
						if (searchEl) searchEl.focus();
						return;
					}
					createSinvBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						await saveCurrentEdits();
						const res = await PP.call(
							"pharma_supply_chain.api.prescription_ai.create_sales_invoice_from_scan",
							{
								docname: activeDoc.name,
								submit: 0,
							}
						);
						PP.toast(
							res.docstatus === 1
								? `Đã tạo và ghi sổ hóa đơn ${res.sales_invoice}!`
								: `Đã tạo hóa đơn ${res.sales_invoice} — vui lòng nhập giá, lưu hóa đơn rồi thanh toán.`
						);
						await PP.refreshBootstrap();
						PP.navigate("sales-invoices", res.sales_invoice);
					} catch (err) {
						createSinvBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}

			const unlinkDraftBtn = document.getElementById("scan-unlink-draft");
			if (unlinkDraftBtn) {
				unlinkDraftBtn.onclick = async () => {
					unlinkDraftBtn.disabled = true;
					msgBox.innerHTML = "";
					try {
						await PP.call(
							"pharma_supply_chain.api.prescription_ai.unlink_scan_draft_invoice",
							{ docname: activeDoc.name }
						);
						PP.toast(
							"Đã hủy liên kết hóa đơn nháp; phiên quét quay lại trạng thái Scanned."
						);
						await PP.refreshBootstrap();
						scans = await PP.list(
							"pharma_supply_chain.api.portal.list_prescription_scans",
							{ limit: 100 }
						);
						activeDoc = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_scan",
							{ name: activeDoc.name }
						);
						render();
					} catch (err) {
						unlinkDraftBtn.disabled = false;
						msgBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}
		}

		render();
	};
})();
