/* Pharma Supply Chain Portal — Views 9-10: Sales Invoices & Returns (SCR-SALE-001) and Retail POS (SCR-POS-001) */
(function () {
	const PP = window.PharmaPortal;

	function renderCustomerOptionsHtml(customers, selectedObj, selectedValue) {
		const rows = [...(customers || [])];
		if (selectedValue && selectedObj && !rows.some((c) => c.name === selectedValue)) {
			rows.unshift(selectedObj);
		}
		return (
			`<option value="">-- Chọn khách hàng --</option>` +
			rows
				.map((c) => {
					const label = `${c.customer_name || c.name}${
						c.mobile_no ? " — " + c.mobile_no : ""
					}`;
					return `<option value="${PP.escape(c.name)}" ${
						c.name === selectedValue ? "selected" : ""
					}>${PP.escape(label)}</option>`;
				})
				.join("")
		);
	}

	function customerPickerHintText(state) {
		const shown = (state.items || []).length;
		const total = Number(state.total || shown);
		return `Hiển thị ${shown}/${total} khách hàng — nhập tên, SĐT hoặc MST để tìm kiếm`;
	}

	function openQuickCreateCustomerModal(onCreated) {
		PP.openModal({
			title: "Thêm khách hàng mới",
			bodyHtml: `
				<div id="qc-cust-err"></div>
				<div style="display:flex;flex-direction:column;gap:12px;">
					<div class="pp-field">
						<label class="pp-label">Tên khách hàng <span class="pp-req">*</span></label>
						<input type="text" id="qc-cust-name" class="pp-input" placeholder="VD: Nguyễn Văn A" />
					</div>
					<div class="pp-field">
						<label class="pp-label">Số điện thoại</label>
						<input type="text" id="qc-cust-phone" class="pp-input" placeholder="VD: 0901 234 567" />
					</div>
					<div class="pp-form-grid">
						<div class="pp-field">
							<label class="pp-label">Email</label>
							<input type="email" id="qc-cust-email" class="pp-input" placeholder="email@example.com" />
						</div>
						<div class="pp-field">
							<label class="pp-label">Mã số thuế</label>
							<input type="text" id="qc-cust-tax" class="pp-input" placeholder="Tùy chọn" />
						</div>
					</div>
				</div>
			`,
			footerHtml: `
				<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
				<button type="button" class="pp-btn pp-btn-primary" id="qc-cust-save">✓ Lưu &amp; Chọn khách</button>
			`,
			onMount() {
				const nameEl = document.getElementById("qc-cust-name");
				if (nameEl) nameEl.focus();
				document.getElementById("qc-cust-save").onclick = async () => {
					const btn = document.getElementById("qc-cust-save");
					const errBox = document.getElementById("qc-cust-err");
					errBox.innerHTML = "";
					btn.disabled = true;
					try {
						const created = await PP.call(
							"pharma_supply_chain.api.customers.create_customer",
							{
								payload: {
									customer_name: document
										.getElementById("qc-cust-name")
										.value.trim(),
									mobile_no: document
										.getElementById("qc-cust-phone")
										.value.trim(),
									email_id: document
										.getElementById("qc-cust-email")
										.value.trim(),
									tax_id: document.getElementById("qc-cust-tax").value.trim(),
								},
							}
						);
						PP.closeModal();
						PP.toast(`Đã tạo khách hàng ${created.customer_name}.`);
						if (typeof onCreated === "function") onCreated(created);
					} catch (err) {
						btn.disabled = false;
						errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			},
		});
	}

	function bindCustomerPicker({ searchInputId, selectId, addBtnId, hintId, state, onSelect }) {
		const searchEl = document.getElementById(searchInputId);
		const selectEl = document.getElementById(selectId);
		const addBtn = document.getElementById(addBtnId);
		const hintEl = document.getElementById(hintId);

		let debounceTimer = null;
		if (searchEl && selectEl) {
			searchEl.oninput = () => {
				state.query = searchEl.value;
				clearTimeout(debounceTimer);
				debounceTimer = setTimeout(async () => {
					try {
						const res = await PP.call(
							"pharma_supply_chain.api.customers.search_customers",
							{
								query: state.query.trim(),
								limit: 20,
								offset: 0,
							}
						);
						state.items = (res && res.items) || [];
						state.total = Number((res && res.total) || state.items.length);
						selectEl.innerHTML = renderCustomerOptionsHtml(
							state.items,
							state.selectedObj,
							state.selected
						);
						if (hintEl) hintEl.textContent = customerPickerHintText(state);
					} catch (err) {
						PP.toast(err.message, "error");
					}
				}, 250);
			};
		}

		if (selectEl) {
			selectEl.onchange = () => {
				state.selected = selectEl.value;
				state.selectedObj =
					(state.items || []).find((c) => c.name === state.selected) ||
					(state.selectedObj && state.selectedObj.name === state.selected
						? state.selectedObj
						: null);
				if (typeof onSelect === "function") onSelect(state.selected, state.selectedObj);
			};
		}

		if (addBtn && selectEl) {
			addBtn.onclick = () => {
				openQuickCreateCustomerModal((created) => {
					state.items = [
						created,
						...(state.items || []).filter((c) => c.name !== created.name),
					];
					state.total = Number(state.total || 0) + 1;
					state.selected = created.name;
					state.selectedObj = created;
					selectEl.innerHTML = renderCustomerOptionsHtml(
						state.items,
						state.selectedObj,
						state.selected
					);
					selectEl.value = created.name;
					if (hintEl) hintEl.textContent = customerPickerHintText(state);
					if (typeof onSelect === "function") onSelect(created.name, created);
				});
			};
		}
	}

	/* 9. SCR-SALE-001: Hóa đơn bán & Trả hàng (Sales Invoice & Sales Return) */
	PP.views["sales-invoices"] = async function (container, param = "") {
		const boot = PP.state.boot;
		const caps = (boot && boot.capabilities) || {};
		const settings = (boot && boot.settings) || {};

		let returnFilter = "";
		let showCreate = false;

		const invPage = PP.pageState();
		let invoices = [];

		async function loadInvoices(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_sales_invoices", {
				is_return: returnFilter,
				limit: 20,
				start: append ? invPage.start : 0,
			});
			if (!append) invPage.rows = [];
			PP.applyPage(invPage, res, append);
			invoices = invPage.rows;
		}

		const [, parties, customerSearchInit, catalogItems, allBatches, allPrescriptions] =
			await Promise.all([
				loadInvoices(),
				PP.ensureParties(),
				PP.call("pharma_supply_chain.api.customers.search_customers", {
					query: "",
					limit: 20,
					offset: 0,
				}),
				PP.list("pharma_supply_chain.api.portal.list_items", { limit: 100 }),
				PP.list("pharma_supply_chain.api.portal.list_batches", { limit: 100 }),
				PP.list("pharma_supply_chain.api.portal.list_prescriptions", {
					status: "Verified",
					available_only: 1,
					limit: 100,
				}).catch(() => []),
			]);
		const itemMap = {};
		catalogItems.forEach((it) => {
			itemMap[it.item_code] = it;
		});

		const firstOtc =
			catalogItems.find((i) => !i.pharma_is_prescription_drug) || catalogItems[0] || {};
		const sinvCustomerState = {
			query: "",
			items: (customerSearchInit && customerSearchInit.items) || [],
			total: Number((customerSearchInit && customerSearchInit.total) || 0),
			selected: "",
			selectedObj: null,
		};
		let formHeader = {
			customer: "",
			warehouse: settings.sales_warehouse || "",
			pharma_prescription: "",
			submit: true,
		};
		let formLines = [
			{
				item_code: firstOtc.item_code || "",
				qty: 10,
				rate: firstOtc.sell_rate || 0,
				batch_no: "",
				serial_no: "",
			},
		];

		function openReturnModal(inv) {
			const warehouses = (parties && parties.warehouses) || [];
			const defaultRetWh = settings.return_warehouse || settings.quarantine_warehouse || "";
			PP.openModal({
				title: `Tạo Hóa đơn trả hàng (Sales Return) — từ ${inv.name}`,
				large: true,
				bodyHtml: `
					<div id="ret-modal-err"></div>
					<div class="pp-alert pp-alert-info">
						Theo quy chuẩn GDP/GPP, hàng khách trả lại phải nhập vào <strong>Kho Thu Hồi / Kho Cách Ly</strong> (kho có cờ hạn chế bán) để QC đánh giá lại — hệ thống sẽ chặn nếu chọn nhầm Kho Bán Hàng.
					</div>
					<div class="pp-field" style="margin-bottom:14px;">
						<label class="pp-label">Kho tiếp nhận hàng trả lại <span class="pp-req">*</span></label>
						<select id="ret-wh-select" class="pp-select">
							${warehouses
								.map(
									(w) =>
										`<option value="${PP.escape(w.name)}" ${
											w.name === defaultRetWh ? "selected" : ""
										}>${PP.escape(w.name)} — [${PP.escape(w.role_tag)}] ${
											w.pharma_is_restricted_for_sale
												? "(Kho hạn chế bán - Hợp lệ nhận hàng trả)"
												: "(Kho thương mại)"
										}</option>`
								)
								.join("")}
						</select>
					</div>
					<div class="pp-table-wrap" style="border:1px solid var(--pp-border);border-radius:6px;">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Thuốc</th>
									<th>Lô đã xuất</th>
									<th class="pp-num">SL đã bán</th>
									<th style="width:140px;">SL trả lại</th>
								</tr>
							</thead>
							<tbody>
								${(inv.items || [])
									.map(
										(it) => `
									<tr>
										<td>
											<div style="font-weight:600;">${PP.escape(it.item_name || it.item_code)}</div>
											<div class="pp-help pp-mono">${PP.escape(it.item_code)}</div>
										</td>
										<td class="pp-mono">${PP.escape((it.resolved_batches || []).join(", ") || "—")}</td>
										<td class="pp-num">${PP.fmtNum(it.qty)} ${PP.escape(it.uom || "")}</td>
										<td>
											<input type="number" min="1" max="${Math.abs(
												Number(it.qty || 1)
											)}" step="any" class="pp-input ret-qty-in" data-code="${PP.escape(
											it.item_code
										)}" value="${Math.abs(Number(it.qty || 1))}" />
										</td>
									</tr>`
									)
									.join("")}
							</tbody>
						</table>
					</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button class="pp-btn pp-btn-warning" id="ret-confirm-btn">↩ Xác nhận nhập hàng trả</button>
				`,
				onMount() {
					document.getElementById("ret-confirm-btn").onclick = async () => {
						const btn = document.getElementById("ret-confirm-btn");
						const errBox = document.getElementById("ret-modal-err");
						errBox.innerHTML = "";
						btn.disabled = true;
						const qtyMap = {};
						document.querySelectorAll(".ret-qty-in").forEach((el) => {
							qtyMap[el.getAttribute("data-code")] = Number(el.value || 0);
						});
						try {
							const res = await PP.call(
								"pharma_supply_chain.api.portal.create_sales_return",
								{
									source_invoice: inv.name,
									warehouse: document.getElementById("ret-wh-select").value,
									return_qty_map: qtyMap,
								}
							);
							PP.closeModal();
							PP.toast(`Đã lập phiếu trả hàng ${res.name} về ${res.warehouse}.`);
							await PP.refreshBootstrap();
							await loadInvoices(false);
							render();
						} catch (err) {
							btn.disabled = false;
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		}

		function render() {
			const warehouses = (parties && parties.warehouses) || [];

			const batchOptionsForItem = (itemCode, selectedBatch) => {
				const matching = allBatches.filter((b) => !itemCode || b.item === itemCode);
				return (
					`<option value="">Tự động chọn lô FEFO (Gần hạn nhất)</option>` +
					matching
						.map(
							(b) =>
								`<option value="${PP.escape(b.name)}" ${
									b.name === selectedBatch ? "selected" : ""
								}>${PP.escape(b.name)} [${PP.escape(
									b.pharma_quality_status
								)}] — HSD: ${PP.fmtDate(b.expiry_date)} (Tồn bán: ${PP.fmtNum(
									b.sales_qty
								)})</option>`
						)
						.join("")
				);
			};

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Bán hàng &amp; Lâm sàng › Hóa đơn bán &amp; Trả hàng</div>
						<h1 class="pp-page-title">Hóa đơn bán hàng &amp; Trả hàng (Sales Invoice)</h1>
						<div class="pp-page-subtitle">Ghi nhận doanh thu, tự động xuất kho theo lô FEFO, kiểm soát đơn thuốc ETC và luồng trả hàng vào kho cách ly/thu hồi</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('pos')">⊞ Mở Quầy POS</button>
						<button class="pp-btn pp-btn-primary" id="sinv-toggle-new">${
							showCreate ? "Đóng biểu mẫu" : "+ Lập Hóa đơn bán mới"
						}</button>
					</div>
				</div>

				${
					showCreate
						? `
				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Lập Hóa đơn bán hàng (Kiểm soát FEFO &amp; Gác cổng QC/ETC)</h2>
						<span class="pp-pill pp-pill-teal">update_stock = 1</span>
					</div>
					<div class="pp-panel-body">
						<div id="sinv-form-err"></div>
						<div class="pp-form-grid-3" style="margin-bottom:14px;">
							<div class="pp-field">
								<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
									<label class="pp-label">Khách hàng <span class="pp-req">*</span></label>
									<button type="button" class="pp-btn pp-btn-sm" id="sinv-add-cust">＋ Khách mới</button>
								</div>
								<input type="search" id="sinv-cust-search" class="pp-input" placeholder="Tìm tên, SĐT hoặc MST..." value="${PP.escape(
									sinvCustomerState.query
								)}" />
								<select id="sinv-customer" class="pp-select">
									${renderCustomerOptionsHtml(
										sinvCustomerState.items,
										sinvCustomerState.selectedObj,
										sinvCustomerState.selected
									)}
								</select>
								<div class="pp-help" id="sinv-cust-hint">${PP.escape(
									customerPickerHintText(sinvCustomerState)
								)}</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Kho xuất hàng <span class="pp-req">*</span></label>
								<select id="sinv-warehouse" class="pp-select">
									${warehouses
										.map(
											(w) =>
												`<option value="${PP.escape(w.name)}" ${
													w.name === formHeader.warehouse
														? "selected"
														: ""
												}>${PP.escape(w.name)} ${
													w.pharma_is_restricted_for_sale
														? "(Cấm xuất bán)"
														: "(Kho thương mại)"
												}</option>`
										)
										.join("")}
								</select>
							</div>
							<div class="pp-field">
								<label class="pp-label">Đơn thuốc đính kèm (bắt buộc nếu có thuốc ETC)</label>
								<select id="sinv-rx" class="pp-select">
									<option value="">-- Không đính kèm đơn thuốc --</option>
									${allPrescriptions
										.filter(
											(rx) => rx.status === "Verified" && !rx.sales_invoice
										)
										.map(
											(rx) =>
												`<option value="${PP.escape(rx.name)}" ${
													rx.name === formHeader.pharma_prescription
														? "selected"
														: ""
												}>${PP.escape(rx.name)} — ${PP.escape(
													rx.patient_name
												)} [Đã xác minh]</option>`
										)
										.join("")}
								</select>
							</div>
						</div>

						<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
							<label class="pp-label">Chi tiết dòng hàng xuất bán <span class="pp-req">*</span></label>
							<button type="button" class="pp-btn pp-btn-sm" id="sinv-add-line">+ Thêm dòng hàng</button>
						</div>
						<div class="pp-table-wrap" style="border:1px solid var(--pp-border);border-radius:6px;margin-bottom:14px;">
							<table class="pp-table">
								<thead>
									<tr>
										<th style="width:30%;">Mặt hàng</th>
										<th style="width:11%;">Số lượng</th>
										<th style="width:16%;">Đơn giá (VND)</th>
										<th>Lô xuất (Để trống = Tự động FEFO)</th>
										<th style="width:14%;">Serial (nếu có)</th>
										<th style="width:50px;"></th>
									</tr>
								</thead>
								<tbody>
									${formLines
										.map(
											(ln, idx) => `
										<tr>
											<td>
												<select class="pp-select sinv-ln-item" data-idx="${idx}">
													<option value="">-- Chọn mặt hàng --</option>
													${catalogItems
														.map(
															(it) =>
																`<option value="${PP.escape(
																	it.item_code
																)}" ${
																	it.item_code === ln.item_code
																		? "selected"
																		: ""
																}>${PP.escape(
																	it.item_code
																)} — ${PP.escape(it.item_name)}${
																	it.pharma_is_prescription_drug
																		? " [ETC]"
																		: ""
																}</option>`
														)
														.join("")}
												</select>
											</td>
											<td><input type="number" min="1" step="any" class="pp-input sinv-ln-qty" data-idx="${idx}" value="${PP.escape(
												ln.qty
											)}" /></td>
											<td><input type="number" min="0" step="any" class="pp-input sinv-ln-rate" data-idx="${idx}" value="${PP.escape(
												ln.rate
											)}" /></td>
											<td>
												<select class="pp-select sinv-ln-batch" data-idx="${idx}">
													${batchOptionsForItem(ln.item_code, ln.batch_no)}
												</select>
											</td>
											<td><input type="text" class="pp-input sinv-ln-serial" data-idx="${idx}" value="${PP.escape(
												ln.serial_no
											)}" placeholder="VD: OMRON-001" /></td>
											<td style="text-align:center;">
												${
													formLines.length > 1
														? `<button type="button" class="pp-btn pp-btn-sm sinv-ln-del" data-idx="${idx}">✕</button>`
														: ""
												}
											</td>
										</tr>`
										)
										.join("")}
								</tbody>
							</table>
						</div>

						<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
							<label class="pp-check-row">
								<input type="checkbox" id="sinv-submit-chk" ${formHeader.submit ? "checked" : ""} />
								<span>Gửi &amp; trừ tồn kho ngay sau khi lưu (Submit)</span>
							</label>
							<div style="display:flex;gap:8px;">
								<button type="button" class="pp-btn" id="sinv-cancel-btn">Hủy</button>
								<button type="button" class="pp-btn pp-btn-primary" id="sinv-save-btn">Lưu Hóa đơn bán</button>
							</div>
						</div>
					</div>
				</div>`
						: ""
				}

				<div class="pp-panel">
					<div class="pp-filter-bar" style="justify-content:space-between;">
						<div class="pp-tabs">
							<button type="button" class="pp-tab ${
								returnFilter === "" ? "active" : ""
							}" data-rf="">Tất cả hóa đơn</button>
							<button type="button" class="pp-tab ${
								returnFilter === "0" ? "active" : ""
							}" data-rf="0">Hóa đơn bán</button>
							<button type="button" class="pp-tab ${
								returnFilter === "1" ? "active" : ""
							}" data-rf="1">Hóa đơn trả hàng (Return)</button>
						</div>
						<span class="pp-help">Hiển thị <strong>${invoices.length}</strong> chứng từ gần nhất</span>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã Hóa đơn</th>
									<th>Ngày chứng từ</th>
									<th>Khách hàng</th>
									<th>Mặt hàng &amp; Lô FEFO / Kho</th>
									<th>Đơn thuốc</th>
									<th class="pp-num">Tổng tiền</th>
									<th>Trạng thái</th>
									<th>Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									invoices.length
										? invoices
												.map((inv) => {
													const isHighlighted =
														param && inv.name === param;
													const itemsSummary = (inv.items || [])
														.map((it) => {
															const batchesTxt = (
																it.resolved_batches || []
															).length
																? ` • Lô: <span class="pp-mono">${PP.escape(
																		it.resolved_batches.join(
																			", "
																		)
																  )}</span>`
																: it.serial_no
																? ` • Serial: <span class="pp-mono">${PP.escape(
																		it.serial_no
																  )}</span>`
																: "";
															return `<div><strong>${PP.escape(
																it.item_code
															)}</strong> × ${PP.fmtNum(
																it.qty
															)} ${PP.escape(
																it.uom || ""
															)}${batchesTxt} <span class="pp-help">(${PP.escape(
																it.warehouse || ""
															)})</span></div>`;
														})
														.join("");
													return `
										<tr style="${isHighlighted ? "background:var(--pp-primary-container);" : ""}">
											<td>
												<div class="pp-mono"><strong>${PP.escape(inv.name)}</strong></div>
												<div style="margin-top:3px;display:flex;gap:4px;flex-wrap:wrap;">
													${inv.is_pos ? `<span class="pp-pill pp-pill-teal">POS</span>` : ""}
													${
														inv.is_return
															? `<span class="pp-pill pp-pill-hold">Trả cho ${PP.escape(
																	inv.return_against || ""
															  )}</span>`
															: ""
													}
												</div>
											</td>
											<td>${PP.fmtDate(inv.posting_date)}</td>
											<td>${PP.escape(inv.customer_name || inv.customer)}</td>
											<td>${itemsSummary || "—"}</td>
											<td>
												${
													inv.pharma_prescription
														? `<a href="#prescriptions" class="pp-mono">${PP.escape(
																inv.pharma_prescription
														  )}</a>`
														: `<span class="pp-help">—</span>`
												}
											</td>
											<td class="pp-num"><strong>${PP.fmtMoney(inv.grand_total)}</strong></td>
											<td>${PP.statusPill(inv.docstatus === 0 ? "Draft" : inv.status)}</td>
											<td>
												${
													inv.docstatus === 0
														? `<button type="button" class="pp-btn pp-btn-primary pp-btn-sm sinv-submit-row" data-name="${PP.escape(
																inv.name
														  )}">✓ Gửi &amp; Xuất kho</button>`
														: inv.docstatus === 1 &&
														  !inv.is_return &&
														  caps.can_return
														? `<button type="button" class="pp-btn pp-btn-sm sinv-return-row" data-name="${PP.escape(
																inv.name
														  )}">↩ Trả hàng</button>`
														: `<span class="pp-help">—</span>`
												}
											</td>
										</tr>`;
												})
												.join("")
										: `<tr><td colspan="8" class="pp-empty">Chưa có hóa đơn nào khớp bộ lọc.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${PP.moreButtonHtml(invPage, "sinv-more")}
				</div>
			`;

			document.getElementById("sinv-toggle-new").onclick = () => {
				showCreate = !showCreate;
				render();
			};

			container.querySelectorAll(".pp-tab[data-rf]").forEach((tab) => {
				tab.onclick = async () => {
					returnFilter = tab.getAttribute("data-rf");
					await loadInvoices(false);
					render();
				};
			});

			const invMoreBtn = document.getElementById("sinv-more");
			if (invMoreBtn)
				invMoreBtn.onclick = async () => {
					invMoreBtn.disabled = true;
					await loadInvoices(true);
					render();
				};

			container.querySelectorAll(".sinv-submit-row").forEach((btn) => {
				btn.onclick = async () => {
					const name = btn.getAttribute("data-name");
					btn.disabled = true;
					btn.textContent = "Đang gửi...";
					try {
						await PP.call("pharma_supply_chain.api.portal.submit_sales_invoice", {
							name,
						});
						PP.toast(`Đã xác nhận (Submit) và trừ tồn kho hóa đơn ${name}.`);
						await PP.refreshBootstrap();
						await loadInvoices(false);
						render();
					} catch (err) {
						btn.disabled = false;
						btn.textContent = "✓ Gửi & Xuất kho";
						PP.toast(err.message, "error");
					}
				};
			});

			container.querySelectorAll(".sinv-return-row").forEach((btn) => {
				btn.onclick = () => {
					const inv = invoices.find((i) => i.name === btn.getAttribute("data-name"));
					if (inv) openReturnModal(inv);
				};
			});

			if (showCreate) {
				bindCustomerPicker({
					searchInputId: "sinv-cust-search",
					selectId: "sinv-customer",
					addBtnId: "sinv-add-cust",
					hintId: "sinv-cust-hint",
					state: sinvCustomerState,
					onSelect(val) {
						formHeader.customer = val;
					},
				});

				const syncFormState = () => {
					formHeader.customer = document.getElementById("sinv-customer").value;
					sinvCustomerState.selected = formHeader.customer;
					formHeader.warehouse = document.getElementById("sinv-warehouse").value;
					formHeader.pharma_prescription = document.getElementById("sinv-rx").value;
					formHeader.submit = document.getElementById("sinv-submit-chk").checked;
					container.querySelectorAll(".sinv-ln-item").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].item_code = el.value;
					});
					container.querySelectorAll(".sinv-ln-qty").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].qty = Number(el.value || 1);
					});
					container.querySelectorAll(".sinv-ln-rate").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].rate = Number(
							el.value || 0
						);
					});
					container.querySelectorAll(".sinv-ln-batch").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].batch_no = el.value;
					});
					container.querySelectorAll(".sinv-ln-serial").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].serial_no = el.value.trim();
					});
				};

				container.querySelectorAll(".sinv-ln-item").forEach((sel) => {
					sel.onchange = () => {
						syncFormState();
						const idx = Number(sel.getAttribute("data-idx"));
						const chosen = itemMap[sel.value];
						formLines[idx].rate = chosen ? chosen.sell_rate || 0 : 0;
						formLines[idx].batch_no = "";
						render();
					};
				});

				document.getElementById("sinv-add-line").onclick = () => {
					syncFormState();
					formLines.push({
						item_code: "",
						qty: 1,
						rate: 0,
						batch_no: "",
						serial_no: "",
					});
					render();
				};

				container.querySelectorAll(".sinv-ln-del").forEach((btn) => {
					btn.onclick = () => {
						syncFormState();
						formLines.splice(Number(btn.getAttribute("data-idx")), 1);
						render();
					};
				});

				document.getElementById("sinv-cancel-btn").onclick = () => {
					showCreate = false;
					render();
				};

				document.getElementById("sinv-save-btn").onclick = async () => {
					syncFormState();
					const btn = document.getElementById("sinv-save-btn");
					const errBox = document.getElementById("sinv-form-err");
					errBox.innerHTML = "";
					btn.disabled = true;
					try {
						const res = await PP.call(
							"pharma_supply_chain.api.portal.create_sales_invoice",
							{
								payload: {
									customer: formHeader.customer,
									warehouse: formHeader.warehouse,
									pharma_prescription: formHeader.pharma_prescription,
									submit: formHeader.submit ? 1 : 0,
									update_stock: 1,
									items: formLines.filter((l) => l.item_code),
								},
							}
						);
						PP.toast(
							`Đã lập Hóa đơn bán ${res.name} (${PP.fmtMoney(res.grand_total)}).`
						);
						showCreate = false;
						await PP.refreshBootstrap();
						await loadInvoices(false);
						render();
					} catch (err) {
						btn.disabled = false;
						errBox.innerHTML = `<div class="pp-alert pp-alert-error"><strong>Chốt chặn nghiệp vụ đã từ chối giao dịch:</strong> ${PP.escape(
							err.message
						)}</div>`;
					}
				};
			}
		}

		render();
	};

	/* 10. SCR-POS-001: Quầy bán lẻ nhà thuốc (Retail POS) */
	PP.views.pos = async function (container) {
		let posData = await PP.call("pharma_supply_chain.api.portal.get_pos_catalog");
		let categoryFilter = "ALL";
		let searchKw = "";
		let cart = [];
		let selectedCustomer = "";
		let posCustomerState = {
			query: "",
			items: posData.customers || [],
			total: Number(posData.customers_total || (posData.customers || []).length),
			selected: "",
			selectedObj: null,
		};
		let selectedPrescription = "";
		let rxDetail = null;
		let paymentMode = "Cash";
		let posErrorMsg = "";

		function addToCart(item) {
			posErrorMsg = "";
			const available = Number(item.available_qty || 0);
			if (available <= 0) {
				PP.toast(`${item.item_name || item.item_code} đã hết tồn khả dụng.`, "error");
				return;
			}
			const existing = cart.find((c) => c.item_code === item.item_code);
			if (existing) {
				if (existing.qty + 1 > Number(existing.available_qty || 0)) {
					PP.toast(
						`Chỉ còn ${PP.fmtNum(existing.available_qty)} ${existing.uom} cho ${
							existing.item_name
						}.`,
						"error"
					);
					return;
				}
				existing.qty += 1;
			} else {
				cart.push({
					item_code: item.item_code,
					item_name: item.item_name,
					uom: item.stock_uom,
					rate: item.sell_rate || 0,
					qty: 1,
					is_etc: item.is_etc,
					fefo_batch: item.fefo_batch,
					available_qty: available,
					available_serials: item.available_serials || [],
				});
			}
			render();
		}

		function applyPrescription(mode) {
			if (!rxDetail) return;
			if (mode === "replace") cart = [];
			if (mode !== "link") {
				(rxDetail.items || []).forEach((it) => {
					if (Number(it.available_qty || 0) <= 0) {
						PP.toast(`${it.item_name || it.item_code} đã hết tồn khả dụng.`, "error");
						return;
					}
					const existing = cart.find(
						(c) => c.item_code === it.item_code && c.uom === it.uom
					);
					if (existing) {
						existing.qty += Number(it.qty || 0);
					} else {
						cart.push({
							item_code: it.item_code,
							item_name: it.item_name,
							uom: it.uom,
							rate: it.rate || 0,
							qty: Number(it.qty || 0),
							is_etc: it.is_etc,
							fefo_batch: it.fefo_batch,
							available_qty: it.available_qty,
							available_serials: it.available_serials || [],
						});
					}
				});
			}
			posErrorMsg = "";
			render();
		}

		function rxCartMismatch() {
			if (!selectedPrescription || !rxDetail) return [];
			const expected = {};
			(rxDetail.items || []).forEach((it) => {
				const key = `${it.item_code}||${it.uom}`;
				expected[key] = (expected[key] || 0) + Number(it.qty || 0);
			});
			const actual = {};
			cart.forEach((c) => {
				const key = `${c.item_code}||${c.uom}`;
				actual[key] = (actual[key] || 0) + Number(c.qty || 0);
			});
			const issues = [];
			Object.keys(expected).forEach((key) => {
				if (Number(expected[key]) !== Number(actual[key] || 0)) {
					issues.push(
						`${key.split("||")[0]}: đơn ${PP.fmtNum(expected[key])} / giỏ ${PP.fmtNum(
							actual[key] || 0
						)}`
					);
				}
			});
			Object.keys(actual).forEach((key) => {
				if (!(key in expected)) {
					issues.push(`${key.split("||")[0]}: có trong giỏ nhưng không có trong đơn`);
				}
			});
			return issues;
		}

		function showReceiptModal(receipt) {
			PP.openModal({
				title: `Thanh toán thành công — ${receipt.name}`,
				large: true,
				bodyHtml: `
					<div class="pp-alert pp-alert-success">
						Hóa đơn bán lẻ <strong>${PP.escape(
							receipt.name
						)}</strong> đã được Submit, ghi sổ cái kế toán và trừ tồn kho tự động theo chuẩn <strong>FEFO</strong>.
					</div>
					<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;margin-bottom:12px;font-size:13.5px;background:var(--pp-bg);padding:10px 12px;border-radius:6px;border:1px solid var(--pp-border);">
						<div>Khách hàng: <strong>${PP.escape(
							receipt.customer_name || receipt.customer || "—"
						)}</strong></div>
						<div>Đơn thuốc: ${
							receipt.prescription
								? `<span class="pp-pill pp-pill-verified pp-mono">${PP.escape(
										receipt.prescription
								  )}</span>`
								: `<span class="pp-help">Không có (Bán lẻ OTC)</span>`
						}</div>
						<div>Phương thức: <strong>${
							receipt.mode_of_payment === "Cash" ? "Tiền mặt (Cash)" : "Chuyển khoản"
						}</strong></div>
						<div>Tổng thanh toán: <strong style="color:var(--pp-primary);font-size:16px;">${PP.fmtMoney(
							receipt.grand_total
						)}</strong></div>
					</div>
					<div class="pp-table-wrap" style="border:1px solid var(--pp-border);border-radius:6px;">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mặt hàng</th>
									<th class="pp-num">SL xuất</th>
									<th>Lô FEFO / Serial đã trừ kho</th>
									<th class="pp-num">Thành tiền</th>
								</tr>
							</thead>
							<tbody>
								${(receipt.deducted_items || [])
									.map(
										(d) => `
									<tr>
										<td>
											<div style="font-weight:600;">${PP.escape(d.item_name || d.item_code)}</div>
											<div class="pp-help pp-mono">${PP.escape(d.item_code)}</div>
										</td>
										<td class="pp-num">${PP.fmtNum(d.qty)}</td>
										<td class="pp-mono">
											${
												(d.batches || []).length
													? `<span class="pp-pill pp-pill-released">Lô: ${PP.escape(
															d.batches.join(", ")
													  )}</span>`
													: d.serial_no
													? `<span class="pp-pill pp-pill-info">Serial: ${PP.escape(
															d.serial_no
													  )}</span>`
													: `<span class="pp-help">Không quản lý lô</span>`
											}
										</td>
										<td class="pp-num">${PP.fmtMoney(d.amount)}</td>
									</tr>`
									)
									.join("")}
							</tbody>
						</table>
					</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal();PharmaPortal.navigate('sales-invoices', '${PP.escape(
						receipt.name
					)}')">Xem trên danh sách Hóa đơn</button>
					<button class="pp-btn pp-btn-primary" onclick="PharmaPortal.closeModal()">Tiếp tục bán hàng</button>
				`,
			});
		}

		function showCheckoutConfirm() {
			const total = cart.reduce((sum, c) => sum + Number(c.qty) * Number(c.rate), 0);
			const lines = cart
				.map(
					(c) => `
				<tr>
					<td>${PP.escape(c.item_name)}</td>
					<td class="pp-num">${PP.fmtNum(c.qty)} ${PP.escape(c.uom)}</td>
					<td class="pp-mono">${
						c.fefo_batch
							? `Lô ${PP.escape(c.fefo_batch)}`
							: (c.available_serials || []).length
							? `Serial: ${PP.escape(
									(c.available_serials || [])
										.slice(0, Math.ceil(c.qty))
										.join(", ")
							  )}`
							: "Không quản lý lô/serial"
					}</td>
				</tr>`
				)
				.join("");
			PP.openModal({
				title: "Xác nhận thanh toán",
				large: true,
				bodyHtml: `
					<div class="pp-help" style="margin-bottom:8px;">Lô/serial dưới đây là dự kiến (FEFO); nếu lô không đủ, hệ thống có thể chọn lô gần hết hạn kế tiếp.</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead><tr><th>Thuốc</th><th class="pp-num">Số lượng</th><th>Lô / Serial dự kiến</th></tr></thead>
							<tbody>${lines}</tbody>
						</table>
					</div>
					<div style="margin-top:10px;font-size:13px;">
						Khách hàng: <strong>${PP.escape(selectedCustomer || "—")}</strong>
						${
							selectedPrescription
								? ` • Đơn thuốc: <strong class="pp-mono">${PP.escape(
										selectedPrescription
								  )}</strong>`
								: ""
						}
					</div>
					<div style="margin-top:4px;">Tổng thanh toán: <strong>${PP.fmtMoney(total)}</strong></div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button class="pp-btn pp-btn-primary" id="pos-confirm-pay">Xác nhận thanh toán</button>`,
				onMount() {
					document.getElementById("pos-confirm-pay").onclick = () => {
						PP.closeModal();
						doCheckout();
					};
				},
			});
		}

		async function doCheckout() {
			posErrorMsg = "";
			try {
				const receipt = await PP.call("pharma_supply_chain.api.portal.pos_checkout", {
					customer: selectedCustomer,
					prescription: selectedPrescription,
					mode_of_payment: paymentMode,
					items: cart,
				});
				cart = [];
				selectedPrescription = "";
				rxDetail = null;
				selectedCustomer = "";
				posCustomerState.selected = "";
				posCustomerState.selectedObj = null;
				posCustomerState.query = "";
				posData = await PP.call("pharma_supply_chain.api.portal.get_pos_catalog");
				posCustomerState.items = posData.customers || [];
				posCustomerState.total = Number(
					posData.customers_total || (posData.customers || []).length
				);
				await PP.refreshBootstrap();
				render();
				showReceiptModal(receipt);
			} catch (err) {
				posErrorMsg = err.message;
				render();
			}
		}

		function render() {
			const items = (posData.items || []).filter((it) => {
				if (categoryFilter !== "ALL" && it.category !== categoryFilter) return false;
				if (searchKw) {
					const kw = searchKw.toLowerCase();
					return (
						(it.item_code || "").toLowerCase().includes(kw) ||
						(it.item_name || "").toLowerCase().includes(kw) ||
						(it.active_ingredient || "").toLowerCase().includes(kw)
					);
				}
				return true;
			});

			const cartTotal = cart.reduce((sum, c) => sum + Number(c.qty) * Number(c.rate), 0);
			const cartHasEtc = cart.some((c) => c.is_etc);

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Bán hàng &amp; Lâm sàng › Quầy bán lẻ (POS)</div>
						<h1 class="pp-page-title">Quầy Bán Lẻ Nhà Thuốc (POS — FEFO Tự động)</h1>
						<div class="pp-page-subtitle">
							Kho xuất: <strong>${PP.escape(posData.sales_warehouse || "Chưa cấu hình")}</strong>
							${posData.pos_profile ? ` • Ca quầy: <strong>${PP.escape(posData.pos_profile)}</strong>` : ""}
						</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('ai-scan')">⌖ Quét đơn AI</button>
						<button class="pp-btn" onclick="PharmaPortal.navigate('sales-invoices')">Lịch sử Hóa đơn →</button>
					</div>
				</div>

				<div class="pp-pos-layout">
					<div class="pp-panel" style="margin-bottom:0;">
						<div class="pp-filter-bar" style="justify-content:space-between;">
							<div class="pp-tabs">
								<button type="button" class="pp-tab ${
									categoryFilter === "ALL" ? "active" : ""
								}" data-cat="ALL">Tất cả</button>
								<button type="button" class="pp-tab ${
									categoryFilter === "OTC" ? "active" : ""
								}" data-cat="OTC">Thuốc OTC</button>
								<button type="button" class="pp-tab ${
									categoryFilter === "ETC" ? "active" : ""
								}" data-cat="ETC">Thuốc kê đơn (ETC)</button>
								<button type="button" class="pp-tab ${
									categoryFilter === "DEVICE_SUPPLY" ? "active" : ""
								}" data-cat="DEVICE_SUPPLY">Vật tư &amp; Thiết bị</button>
							</div>
							<input type="search" id="pos-search" class="pp-input" style="width:240px;" placeholder="Tìm tên thuốc, hoạt chất..." value="${PP.escape(
								searchKw
							)}" />
						</div>

						<div class="pp-pos-grid">
							${
								items.length
									? items
											.map((it) => {
												const outOfStock =
													Number(it.available_qty || 0) <= 0;
												const catPill = it.is_etc
													? `<span class="pp-pill pp-pill-recalled">ETC Kê đơn</span>`
													: it.category === "DEVICE_SUPPLY"
													? `<span class="pp-pill pp-pill-neutral">Thiết bị/Vật tư</span>`
													: `<span class="pp-pill pp-pill-teal">OTC</span>`;
												const trackingInfo = it.has_batch_no
													? it.fefo_batch
														? `Lô FEFO: <strong class="pp-mono">${PP.escape(
																it.fefo_batch
														  )}</strong> (${PP.fmtDate(
																it.fefo_expiry
														  )})`
														: `Chưa có lô Released còn hạn`
													: it.has_serial_no
													? `Theo Serial (${
															(it.available_serials || [])
																.slice(0, 2)
																.join(", ") || "Hết serial"
													  })`
													: `Không theo dõi lô`;

												return `
									<div class="pp-pos-item ${outOfStock ? "out-of-stock" : ""}" data-code="${PP.escape(
													it.item_code
												)}">
										<div>
											<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:6px;">
												<span class="pp-mono" style="color:var(--pp-muted);">${PP.escape(it.item_code)}</span>
												${catPill}
											</div>
											<div style="font-weight:700;font-size:14px;line-height:1.3;">${PP.escape(it.item_name)}</div>
											<div class="pp-help" style="margin-top:2px;">${PP.escape(
												[it.active_ingredient, it.strength]
													.filter(Boolean)
													.join(" ") || it.item_group
											)}</div>
										</div>
										<div style="border-top:1px solid var(--pp-border);padding-top:8px;">
											<div class="pp-help" style="margin-bottom:5px;">${trackingInfo}</div>
											<div style="display:flex;justify-content:space-between;align-items:baseline;">
												<strong style="color:var(--pp-primary);font-size:14px;">${PP.fmtMoney(it.sell_rate)}</strong>
												<span class="pp-help">Tồn: <strong>${PP.fmtNum(it.available_qty)}</strong> ${PP.escape(
													it.stock_uom
												)}</span>
											</div>
										</div>
									</div>`;
											})
											.join("")
									: `<div class="pp-empty" style="grid-column:1/-1;">Không tìm thấy mặt hàng phù hợp.</div>`
							}
						</div>
					</div>

					<div class="pp-pos-cart">
						<div class="pp-panel-header">
							<h2 class="pp-panel-title">Giỏ hàng tại quầy (${cart.reduce((n, i) => n + Number(i.qty), 0)})</h2>
							${
								cart.length
									? `<button type="button" class="pp-btn pp-btn-sm" id="pos-clear-cart">Xóa giỏ</button>`
									: ""
							}
						</div>
						<div class="pp-panel-body">
							${posErrorMsg ? `<div class="pp-alert pp-alert-error">${PP.escape(posErrorMsg)}</div>` : ""}

							<div class="pp-field" style="margin-bottom:10px;">
								<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
									<label class="pp-label">Khách hàng <span class="pp-req">*</span></label>
									<button type="button" class="pp-btn pp-btn-sm" id="pos-add-cust">＋ Khách mới</button>
								</div>
								<input type="search" id="pos-cust-search" class="pp-input" placeholder="Tìm tên, SĐT hoặc MST..." value="${PP.escape(
									posCustomerState.query
								)}" />
								<select id="pos-customer" class="pp-select">
									${renderCustomerOptionsHtml(
										posCustomerState.items,
										posCustomerState.selectedObj,
										posCustomerState.selected
									)}
								</select>
								<div class="pp-help" id="pos-cust-hint">${PP.escape(
									customerPickerHintText(posCustomerState)
								)}</div>
							</div>

							<div class="pp-field" style="margin-bottom:12px;">
								<label class="pp-label">Đơn thuốc đã xác minh ${
									cartHasEtc
										? `<span class="pp-req">* (Bắt buộc cho ETC)</span>`
										: ""
								}</label>
								<select id="pos-rx" class="pp-select">
									<option value="">-- Bán lẻ OTC không cần đơn --</option>
									${(posData.verified_prescriptions || [])
										.map(
											(rx) =>
												`<option value="${PP.escape(rx.name)}" ${
													rx.name === selectedPrescription
														? "selected"
														: ""
												}>${PP.escape(rx.name)} — ${PP.escape(
													rx.patient_name
												)}</option>`
										)
										.join("")}
								</select>
							</div>

							${
								rxDetail
									? `
							<div class="pp-panel" style="margin-bottom:12px;border:1px solid var(--pp-border);border-radius:6px;">
								<div class="pp-panel-header" style="padding:8px 12px;">
									<strong style="font-size:13px;">Thuốc trong đơn ${PP.escape(rxDetail.name)}</strong>
									<span class="pp-help">${PP.escape(rxDetail.patient_name || "")}</span>
								</div>
								<div class="pp-panel-body" style="padding:8px 12px;">
									<table class="pp-table">
										<thead><tr><th>Thuốc</th><th class="pp-num">SL</th><th>ĐVT</th><th class="pp-num">Khả dụng</th></tr></thead>
										<tbody>
											${(rxDetail.items || [])
												.map(
													(it) => `
											<tr>
												<td><span class="pp-mono">${PP.escape(it.item_code)}</span> ${PP.escape(it.item_name || "")}</td>
												<td class="pp-num">${PP.fmtNum(it.qty)}</td>
												<td>${PP.escape(it.uom || "")}</td>
												<td class="pp-num">${PP.fmtNum(it.available_qty)}</td>
											</tr>`
												)
												.join("")}
										</tbody>
									</table>
									${(rxDetail.warnings || [])
										.map(
											(w) =>
												`<div class="pp-alert pp-alert-warning" style="font-size:12px;margin-top:6px;">${PP.escape(
													w
												)}</div>`
										)
										.join("")}
									<div style="display:flex;gap:6px;margin-top:8px;">
										<button type="button" class="pp-btn pp-btn-sm pp-btn-primary" id="pos-rx-replace">Thay giỏ</button>
										<button type="button" class="pp-btn pp-btn-sm" id="pos-rx-merge">Gộp vào giỏ</button>
										<button type="button" class="pp-btn pp-btn-sm" id="pos-rx-link">Chỉ gắn đơn</button>
									</div>
								</div>
							</div>`
									: ""
							}

							${
								cartHasEtc && !selectedPrescription
									? `<div class="pp-alert pp-alert-warning" style="font-size:12px;">Giỏ hàng có <strong>thuốc kê đơn (ETC)</strong>. Vui lòng chọn Đơn thuốc đã xác minh ở trên (nếu cố thanh toán không đơn, chốt chặn server sẽ từ chối).</div>`
									: ""
							}

							<div style="max-height:290px;overflow-y:auto;margin-bottom:14px;">
								${
									cart.length
										? cart
												.map(
													(c, idx) => `
										<div class="pp-cart-row">
											<div style="min-width:0;flex:1;">
												<div style="font-weight:600;font-size:13px;">${PP.escape(c.item_name)} ${
														c.is_etc
															? `<span class="pp-pill pp-pill-recalled" style="padding:0 6px;font-size:10px;">ETC</span>`
															: ""
													}</div>
												<div class="pp-help">${PP.fmtMoney(c.rate)} / ${PP.escape(c.uom)}${
														c.fefo_batch
															? ` • FEFO: ${PP.escape(c.fefo_batch)}`
															: ""
													}</div>
											</div>
											<div class="pp-qty-stepper">
												<button type="button" class="pos-step-minus" data-idx="${idx}">−</button>
												<span>${PP.fmtNum(c.qty)}</span>
												<button type="button" class="pos-step-plus" data-idx="${idx}">+</button>
											</div>
											<div style="text-align:right;min-width:86px;font-weight:600;font-size:12.5px;">
												${PP.fmtMoney(c.qty * c.rate)}
											</div>
										</div>`
												)
												.join("")
										: `<div class="pp-empty" style="padding:22px 10px;">Chọn thuốc ở danh mục bên trái để thêm vào giỏ hàng.</div>`
								}
							</div>

							<div class="pp-field" style="margin-bottom:14px;">
								<label class="pp-label">Phương thức thanh toán</label>
								<div class="pp-tabs" style="width:100%;display:grid;grid-template-columns:1fr 1fr;">
									<button type="button" class="pp-tab ${
										paymentMode === "Cash" ? "active" : ""
									}" data-pm="Cash">💵 Tiền mặt</button>
									<button type="button" class="pp-tab ${
										paymentMode === "Bank Draft" ? "active" : ""
									}" data-pm="Bank Draft">🏦 Chuyển khoản</button>
								</div>
							</div>

							<div style="display:flex;justify-content:space-between;align-items:baseline;padding:10px 0;border-top:1px solid var(--pp-border);margin-bottom:10px;">
								<span style="font-weight:600;">Tổng thanh toán</span>
								<strong style="font-family:var(--pp-font-title);font-size:22px;color:var(--pp-primary);">${PP.fmtMoney(
									cartTotal
								)}</strong>
							</div>

							<button type="button" class="pp-btn pp-btn-primary" id="pos-checkout-btn" style="width:100%;height:42px;font-size:14px;" ${
								cart.length ? "" : "disabled"
							}>
								✓ Hoàn tất thanh toán (Xuất FEFO)
							</button>
						</div>
					</div>
				</div>
			`;

			container.querySelectorAll(".pp-tab[data-cat]").forEach((tab) => {
				tab.onclick = () => {
					categoryFilter = tab.getAttribute("data-cat");
					render();
				};
			});

			const searchInput = document.getElementById("pos-search");
			searchInput.oninput = () => {
				searchKw = searchInput.value;
				const pos = searchInput.selectionStart;
				render();
				const nextInput = document.getElementById("pos-search");
				nextInput.focus();
				nextInput.setSelectionRange(pos, pos);
			};

			container.querySelectorAll(".pp-pos-item").forEach((card) => {
				card.onclick = () => {
					const code = card.getAttribute("data-code");
					const found = (posData.items || []).find((i) => i.item_code === code);
					if (found) addToCart(found);
				};
			});

			bindCustomerPicker({
				searchInputId: "pos-cust-search",
				selectId: "pos-customer",
				addBtnId: "pos-add-cust",
				hintId: "pos-cust-hint",
				state: posCustomerState,
				onSelect(val) {
					selectedCustomer = val;
					posErrorMsg = "";
				},
			});

			document.getElementById("pos-rx").onchange = async (e) => {
				selectedPrescription = e.target.value;
				rxDetail = null;
				posErrorMsg = "";
				if (selectedPrescription) {
					try {
						rxDetail = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_cart",
							{ name: selectedPrescription }
						);
					} catch (err) {
						selectedPrescription = "";
						PP.toast(err.message, "error");
					}
				}
				render();
			};

			const bindRxAction = (id, mode) => {
				const el = document.getElementById(id);
				if (el) el.onclick = () => applyPrescription(mode);
			};
			bindRxAction("pos-rx-replace", "replace");
			bindRxAction("pos-rx-merge", "merge");
			bindRxAction("pos-rx-link", "link");

			container.querySelectorAll(".pp-tab[data-pm]").forEach((btn) => {
				btn.onclick = () => {
					paymentMode = btn.getAttribute("data-pm");
					render();
				};
			});

			const clearBtn = document.getElementById("pos-clear-cart");
			if (clearBtn) {
				clearBtn.onclick = () => {
					cart = [];
					posErrorMsg = "";
					render();
				};
			}

			container.querySelectorAll(".pos-step-minus").forEach((btn) => {
				btn.onclick = () => {
					const idx = Number(btn.getAttribute("data-idx"));
					if (cart[idx].qty <= 1) cart.splice(idx, 1);
					else cart[idx].qty -= 1;
					render();
				};
			});

			container.querySelectorAll(".pos-step-plus").forEach((btn) => {
				btn.onclick = () => {
					const idx = Number(btn.getAttribute("data-idx"));
					if (cart[idx].qty + 1 > Number(cart[idx].available_qty || 0)) {
						PP.toast(
							`Chỉ còn ${PP.fmtNum(cart[idx].available_qty)} cho ${
								cart[idx].item_name
							}.`,
							"error"
						);
						return;
					}
					cart[idx].qty += 1;
					render();
				};
			});

			document.getElementById("pos-checkout-btn").onclick = () => {
				const issues = rxCartMismatch();
				if (issues.length) {
					posErrorMsg = `Giỏ hàng lệch với đơn thuốc: ${issues.join("; ")}`;
					render();
					return;
				}
				showCheckoutConfirm();
			};
		}

		render();
	};
})();
