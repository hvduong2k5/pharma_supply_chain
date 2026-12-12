/* Pharma Supply Chain Portal — Views 9-10: Sales Invoices (SCR-SALE-001) and Retail POS (SCR-POS-001) */
(function () {
	const PP = window.PharmaPortal;

	/* 9. SCR-SALE-001: Hóa đơn bán hàng (Sales Invoice) */
	PP.views["sales-invoices"] = async function (container, param = "") {
		const boot = PP.state.boot;
		const caps = (boot && boot.capabilities) || {};
		const settings = (boot && boot.settings) || {};
		// Fresh validated sales-warehouse state (#92): refreshed on load and
		// every time the create form opens so config changes never go stale.
		let salesWhConfig = {
			warehouse: settings.sales_warehouse || "",
			valid: !!settings.sales_warehouse,
			reason: "",
		};
		const rowSearchQueries = {};
		const rowItemOptions = {};
		const searchTimers = {};

		let showCreate = false;

		const invPage = PP.pageState();
		let invoices = [];

		async function loadInvoices(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_sales_invoices", {
				is_return: "0",
				limit: 20,
				start: append ? invPage.start : 0,
			});
			if (!append) invPage.rows = [];
			PP.applyPage(invPage, res, append);
			invoices = invPage.rows;
		}

		let allPrescriptions = [];

		async function loadPrescriptions() {
			allPrescriptions = await PP.list("pharma_supply_chain.api.portal.list_prescriptions", {
				status: "Verified",
				available_only: 1,
				limit: 100,
			}).catch(() => []);
		}

		const [, parties, customerSearchInit, catalogItems, allBatches, , salesWhCfg] =
			await Promise.all([
				loadInvoices(),
				PP.ensureParties(),
				PP.call("pharma_supply_chain.api.customers.search_customers", {
					query: "",
					limit: 20,
					offset: 0,
				}),
				PP.list("pharma_supply_chain.api.portal.search_invoice_items", {
					limit: 50,
					non_prescription_only: 1,
				}).catch(() => []),
				PP.list("pharma_supply_chain.api.portal.list_batches", { limit: 100 }),
				loadPrescriptions(),
				PP.call("pharma_supply_chain.api.portal.get_sales_warehouse_config").catch(
					() => null
				),
			]);
		if (salesWhCfg) salesWhConfig = salesWhCfg;
		const itemMap = {};
		catalogItems.forEach((it) => {
			itemMap[it.item_code] = it;
		});

		const sinvCustomerState = {
			query: "",
			items: (customerSearchInit && customerSearchInit.items) || [],
			total: Number((customerSearchInit && customerSearchInit.total) || 0),
			selected: "",
			selectedObj: null,
		};
		let formHeader = {
			customer: "",
			warehouse: salesWhConfig.warehouse || settings.sales_warehouse || "",
			pharma_prescription: "",
		};
		let formLines = [
			{
				item_code: "",
				qty: 1,
				uom: "",
				rate: 0,
				batch_no: "",
				serial_no: "",
			},
		];

		function openCancelInvoiceModal(inv) {
			const rxNotice = inv.pharma_prescription
				? `<li>Đơn thuốc liên kết <strong class="pp-mono">${PP.escape(
						inv.pharma_prescription
				  )}</strong> sẽ tự động mở lại từ <strong>đã cấp thuốc</strong> → <strong>đã xác minh</strong> để có thể cấp phát lại.</li>`
				: "";
			PP.openModal({
				title: `Xác nhận hủy hóa đơn — ${inv.name}`,
				bodyHtml: `
					<div id="sinv-cancel-modal-err"></div>
					<div class="pp-alert pp-alert-warning">
						<strong>Lưu ý khi hủy hóa đơn đã ghi sổ:</strong>
						<ul style="margin:6px 0 0 18px;padding:0;">
							<li>Tồn kho đã xuất của các dòng hàng trong hóa đơn sẽ được <strong>hoàn lại kho xuất</strong>.</li>
							<li>Các bút toán doanh thu / sổ cái kế toán của chứng từ sẽ bị hủy đảo ngược.</li>
							${rxNotice}
						</ul>
					</div>
					<div style="font-size:var(--pp-text-sm);color:var(--pp-muted);">
						Khách hàng: <strong>${PP.escape(
							inv.customer_name || inv.customer || "—"
						)}</strong> · Tổng tiền: <strong>${PP.fmtMoney(inv.grand_total)}</strong>
					</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button class="pp-btn pp-btn-danger" id="sinv-cancel-confirm">✕ Xác nhận hủy hóa đơn</button>
				`,
				onMount() {
					document.getElementById("sinv-cancel-confirm").onclick = async () => {
						const btn = document.getElementById("sinv-cancel-confirm");
						const errBox = document.getElementById("sinv-cancel-modal-err");
						errBox.innerHTML = "";
						btn.disabled = true;
						btn.textContent = "Đang hủy...";
						try {
							const res = await PP.call(
								"pharma_supply_chain.api.portal.cancel_sales_invoice",
								{ name: inv.name }
							);
							PP.closeModal();
							const rxToast =
								res && res.reopened_prescription
									? ` Đơn thuốc ${res.reopened_prescription} đã tự động mở lại trạng thái đã xác minh.`
									: "";
							PP.toast(`Đã hủy hóa đơn ${inv.name}.${rxToast}`, "warning");
							await Promise.all([
								PP.refreshBootstrap(),
								loadInvoices(false),
								loadPrescriptions(),
							]);
							render();
						} catch (err) {
							btn.disabled = false;
							btn.textContent = "✕ Xác nhận hủy hóa đơn";
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		}

		function openPaymentModal(inv) {
			const requestId =
				window.crypto && crypto.randomUUID ? crypto.randomUUID() : `req-${Date.now()}`;
			PP.openModal({
				title: `Ghi nhận thanh toán — ${inv.name}`,
				bodyHtml: `
					<div id="sinv-pay-modal-err"></div>
					<div class="pp-help" style="margin-bottom:10px;">
						Khách hàng: <strong>${PP.escape(inv.customer_name || inv.customer || "—")}</strong> · Còn nợ:
						<strong>${PP.fmtMoney(Number(inv.outstanding_amount || 0))} ${PP.escape(
					inv.currency || ""
				)}</strong>
					</div>
					<div class="pp-form-grid">
						<div class="pp-field">
							<label class="pp-label">Số tiền thu <span class="pp-req">*</span></label>
							<input type="number" min="0" step="any" class="pp-input" id="sinv-pay-amount" value="${Number(
								inv.outstanding_amount || 0
							)}" />
						</div>
						<div class="pp-field">
							<label class="pp-label">Phương thức thanh toán</label>
							<select id="sinv-pay-mode" class="pp-select"><option>Đang tải...</option></select>
						</div>
						<div class="pp-field">
							<label class="pp-label">Tài khoản nhận tiền</label>
							<input id="sinv-pay-account" class="pp-input" readonly value="" />
							<div class="pp-help">Tài khoản kế toán của quỹ tiền mặt hoặc ngân hàng, không phải tài khoản đăng nhập. Tự lấy theo phương thức và công ty của hóa đơn.</div>
						</div>
					</div>
					<div class="pp-help" style="margin-top:8px;">Có thể thu toàn bộ hoặc một phần số còn nợ. Hóa đơn tự cập nhật sau khi ghi sổ phiếu thanh toán.</div>
					<div id="sinv-pay-bank-fields" class="pp-form-grid" style="display:none;margin-top:12px;">
						<div class="pp-field"><label class="pp-label">Mã giao dịch chuyển khoản <span class="pp-req">*</span></label><input id="sinv-pay-reference" class="pp-input" /></div>
						<div class="pp-field"><label class="pp-label">Ngày giao dịch <span class="pp-req">*</span></label><input id="sinv-pay-reference-date" type="date" class="pp-input" /></div>
					</div>
					<details style="margin-top:12px;"><summary>Cấu hình nhận tiền ở đâu?</summary><p class="pp-help">Quản lý mở <a href="/app/mode-of-payment" target="_blank" rel="noopener">Mode of Payment</a> → Accounts, chọn Company và Default Account. Nếu chưa gắn tài khoản ở đó, dùng tài khoản tiền mặt/ngân hàng mặc định trong <a href="/app/company" target="_blank" rel="noopener">Company</a>. Tài khoản phải là tài khoản chi tiết đang hoạt động, đúng loại tiền mặt/ngân hàng và tiền tệ hóa đơn. Portal chỉ hiện Tiền mặt / Chuyển khoản như tại quầy.</p></details>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button class="pp-btn pp-btn-primary" id="sinv-pay-confirm" disabled>✓ Ghi nhận thanh toán</button>
				`,
				async onMount() {
					const amountEl = document.getElementById("sinv-pay-amount");
					const modeEl = document.getElementById("sinv-pay-mode");
					const acctEl = document.getElementById("sinv-pay-account");
					const errBox = document.getElementById("sinv-pay-modal-err");
					const confirmBtn = document.getElementById("sinv-pay-confirm");
					let outstanding = 0;
					let methods = [];
					const updateAccount = () => {
						const method = methods.find((m) => m.mode_of_payment === modeEl.value);
						acctEl.value = method?.account || "";
						document.getElementById("sinv-pay-bank-fields").style.display =
							method?.account_type === "Bank" ? "grid" : "none";
						confirmBtn.disabled = !acctEl.value;
						errBox.innerHTML = acctEl.value
							? ""
							: `<div class="pp-alert pp-alert-error">${PP.escape(
									method?.error ||
										"Chưa cấu hình phương thức hoặc tài khoản nhận tiền."
							  )}</div>`;
					};
					try {
						const opts = await PP.call(
							"pharma_supply_chain.api.portal.get_invoice_payment_options",
							{ invoice: inv.name }
						);
						if (!opts.can_pay)
							throw new Error("Hóa đơn không còn đủ điều kiện thanh toán.");
						methods = opts.payment_methods || [];
						modeEl.innerHTML = methods
							.map(
								(m) =>
									`<option value="${PP.escape(m.mode_of_payment)}">${PP.escape(
										m.label
									)}</option>`
							)
							.join("");
						modeEl.value =
							(methods.find((m) => m.account) || methods[0])?.mode_of_payment || "";
						modeEl.onchange = updateAccount;
						outstanding = Number(opts.outstanding_amount || 0);
						amountEl.value = outstanding;
						amountEl.max = outstanding;
						updateAccount();
					} catch (err) {
						errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
					document.getElementById("sinv-pay-confirm").onclick = async () => {
						const btn = document.getElementById("sinv-pay-confirm");
						errBox.innerHTML = "";
						btn.disabled = true;
						btn.textContent = "Đang ghi nhận...";
						try {
							const amount = Number(amountEl.value);
							if (!Number.isFinite(amount) || amount <= 0 || amount > outstanding) {
								throw new Error(
									"Số tiền thu phải lớn hơn 0 và không vượt quá số còn nợ."
								);
							}
							if (
								!methods.some(
									(m) => m.mode_of_payment === modeEl.value && m.account
								)
							)
								throw new Error(
									"Chưa cấu hình tài khoản nhận tiền cho phương thức này."
								);
							const bank =
								methods.find((m) => m.mode_of_payment === modeEl.value)
									?.account_type === "Bank";
							const reference = document
								.getElementById("sinv-pay-reference")
								.value.trim();
							const referenceDate = document.getElementById(
								"sinv-pay-reference-date"
							).value;
							if (bank && (!reference || !referenceDate))
								throw new Error(
									"Nhập mã và ngày giao dịch chuyển khoản để ghi sổ phiếu thanh toán."
								);
							const res = await PP.call(
								"pharma_supply_chain.api.portal.record_sales_invoice_payment",
								{
									invoice: inv.name,
									amount,
									mode_of_payment: modeEl.value || "Cash",
									paid_to: acctEl.value || "",
									request_id: requestId,
									reference_no: bank ? reference : "",
									reference_date: bank ? referenceDate : "",
								}
							);
							PP.closeModal();
							PP.toast(
								`Đã ghi nhận thanh toán ${res.payment_entry} cho hóa đơn ${
									inv.name
								}. Còn nợ: ${PP.fmtMoney(Number(res.outstanding_amount || 0))}.`
							);
							await Promise.all([PP.refreshBootstrap(), loadInvoices(false)]);
							render();
						} catch (err) {
							btn.disabled = !methods.some(
								(m) => m.mode_of_payment === modeEl.value && m.account
							);
							btn.textContent = "✓ Ghi nhận thanh toán";
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		}

		async function openInvoice(name) {
			try {
				const doc = await PP.call("pharma_supply_chain.api.portal.get_sales_invoice", {
					name,
				});
				const editable = Number(doc.docstatus) === 0;
				PP.openModal({
					title: `Hóa đơn ${doc.name}`,
					bodyHtml: `
						<div id="sinv-edit-error"></div>
						<div class="pp-alert pp-alert-info">${
							editable
								? "Kiểm tra đơn giá rồi bấm Lưu hóa đơn để ghi sổ và xuất kho. Sau đó bấm Thanh toán để ghi nhận tiền; lưu hóa đơn không có nghĩa là đã thanh toán."
								: "Hóa đơn đã ghi sổ. Trạng thái thanh toán được tính theo tiền đã nhận."
						}</div>
						<p>Khách hàng: <strong>${PP.escape(doc.customer_name || doc.customer)}</strong></p>
						<div class="pp-table-wrap"><table class="pp-table">
							<thead><tr><th>Mặt hàng</th><th>Số lượng</th><th>Kho / lô</th><th>Đơn giá</th></tr></thead>
							<tbody>${(doc.items || [])
								.map(
									(row, index) => `<tr>
								<td>${PP.escape(row.item_code)} — ${PP.escape(row.item_name || "")}</td>
								<td>${PP.fmtNum(row.qty)} ${PP.escape(row.uom || "")}</td>
								<td>${PP.escape(row.warehouse || "")}<div>${PP.escape(
										row.batch_no || row.serial_no || ""
									)}</div></td>
								<td><input type="number" id="sinv-edit-rate-${index}" class="pp-input sinv-edit-rate" data-row="${PP.escape(
										row.name
									)}" min="0.01" step="any" value="${PP.escape(
										row.rate || 0
									)}" ${editable ? "" : "disabled"} /></td>
							</tr>`
								)
								.join("")}</tbody>
						</table></div>`,
					footerHtml: `<button class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>${
						editable
							? '<button type="button" class="pp-btn pp-btn-primary" id="sinv-edit-save">Lưu hóa đơn</button>'
							: ""
					}`,
					onMount() {
						const save = document.getElementById("sinv-edit-save");
						if (!save) return;
						save.onclick = async () => {
							const error = document.getElementById("sinv-edit-error");
							error.innerHTML = "";
							save.disabled = true;
							try {
								const items = (doc.items || []).map((row, index) => ({
									name: row.name,
									rate: Number(
										document.getElementById(`sinv-edit-rate-${index}`).value
									),
								}));
								if (
									items.some(
										(row) => !Number.isFinite(row.rate) || row.rate <= 0
									)
								)
									throw new Error(
										"Vui lòng nhập đơn giá lớn hơn 0 cho tất cả mặt hàng."
									);
								await PP.call(
									"pharma_supply_chain.api.portal.save_sales_invoice",
									{ name: doc.name, items }
								);
								PP.closeModal();
								PP.toast(
									`Đã lưu và xuất kho hóa đơn ${doc.name}. Bấm Thanh toán để ghi nhận tiền.`
								);
								await Promise.all([PP.refreshBootstrap(), loadInvoices(false)]);
								render();
							} catch (err) {
								save.disabled = false;
								error.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
									err.message
								)}</div>`;
							}
						};
					},
				});
			} catch (err) {
				PP.toast(err.message, "error");
			}
		}

		function render() {
			Object.values(searchTimers).forEach(clearTimeout);
			const warehouses = (parties && parties.warehouses) || [];

			const batchOptionsForItem = (itemCode, selectedBatch) => {
				const matching = allBatches.filter((b) => !itemCode || b.item === itemCode);
				return (
					`<option value="">Tự động chọn lô FEFO (gần hạn nhất)</option>` +
					matching
						.map(
							(b) =>
								`<option value="${PP.escape(b.name)}" ${
									b.name === selectedBatch ? "selected" : ""
								}>${PP.escape(b.name)} [${PP.escape(
									PP.statusLabel(b.pharma_quality_status)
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
						<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Hóa đơn bán hàng</div>
						<h1 class="pp-page-title">Hóa đơn bán hàng</h1>
						<div class="pp-page-subtitle">Ghi nhận doanh thu, tự động xuất kho theo lô FEFO và kiểm soát đơn thuốc ETC</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('pos')">⊞ Mở quầy bán lẻ</button>
						<button class="pp-btn pp-btn-primary" id="sinv-toggle-new">${
							showCreate ? "Đóng biểu mẫu" : "+ Lập hóa đơn bán mới"
						}</button>
					</div>
				</div>

				${
					showCreate
						? `
				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Lập hóa đơn bán hàng</h2>
						<span class="pp-pill pp-pill-teal">Tự động cập nhật tồn kho</span>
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
									${PP.renderCustomerOptionsHtml(
										sinvCustomerState.items,
										sinvCustomerState.selectedObj,
										sinvCustomerState.selected
									)}
								</select>
								<div class="pp-help" id="sinv-cust-hint">${PP.escape(
									PP.customerPickerHintText(sinvCustomerState)
								)}</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Kho xuất hàng <span class="pp-req">*</span></label>
								${
									salesWhConfig.valid
										? `<select id="sinv-warehouse" class="pp-select" disabled>
												<option value="${PP.escape(salesWhConfig.warehouse)}">${PP.escape(
												salesWhConfig.warehouse
										  )}</option>
											</select>
											<div class="pp-help">Chỉ xuất từ kho bán hàng trong cài đặt kho.</div>`
										: `<div class="pp-alert pp-alert-error">${PP.escape(
												salesWhConfig.reason ||
													"Chưa cấu hình kho bán hàng hợp lệ."
										  )} Quản lý vui lòng mở cài đặt kho.</div>
											<select id="sinv-warehouse" class="pp-select" disabled>
												<option value="">-- Chưa cấu hình kho bán hàng --</option>
											</select>`
								}
							</div>
							<div class="pp-field">
								<label class="pp-label">Đơn thuốc đính kèm (bắt buộc nếu có thuốc kê đơn(ETC))</label>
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
								<button type="button" class="pp-btn pp-btn-sm" id="sinv-rx-add" ${
									formHeader.pharma_prescription ? "" : "disabled"
								}>Thêm thuốc từ đơn</button>
								<div class="pp-help">Chọn đơn đã xác minh rồi thêm thuốc vào hóa đơn. Tìm mặt hàng thông thường chỉ hiện hàng không kê đơn còn tồn tại Kho xuất hàng.</div>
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
										<th style="width:27%;">Mặt hàng</th>
										<th style="width:10%;">Số lượng</th>
										<th style="width:13%;">ĐVT</th>
										<th style="width:14%;">Đơn giá (VND)</th>
										<th>Lô xuất (để trống = tự động FEFO)</th>
										<th style="width:13%;">Sê-ri (nếu có)</th>
										<th style="width:46px;"></th>
									</tr>
								</thead>
								<tbody>
									${formLines
										.map((ln, idx) => {
											const itemObj = itemMap[ln.item_code];
											const uoms = PP.getItemUoms(itemObj);
											const activeUom =
												ln.uom || (itemObj && itemObj.stock_uom) || "";
											const cf = PP.getConversionFactor(itemObj, activeUom);
											const baseUom = (itemObj && itemObj.stock_uom) || "";
											const pickerPool = [
												...(rowItemOptions[idx] || catalogItems),
											].filter(
												(it) =>
													!Number(it.pharma_is_prescription_drug) &&
													Number(it.available_qty) > 0 &&
													!Number(it.disabled)
											);
											if (
												ln.item_code &&
												itemObj &&
												!pickerPool.some(
													(it) => it.item_code === ln.item_code
												)
											) {
												pickerPool.unshift({
													...itemObj,
													selected_only: true,
												});
											}
											const stockNote =
												ln.item_code && itemObj
													? `Tồn kho: ${PP.fmtNum(
															Number(itemObj.available_qty || 0)
													  )} ${PP.escape(itemObj.stock_uom || "")}`
													: "";
											return `
										<tr>
											<td>
												<input type="search" class="pp-input sinv-ln-search" data-idx="${idx}" ${
												ln.from_prescription ? "disabled" : ""
											} placeholder="Tìm mã, tên, hoạt chất..." value="${PP.escape(
												rowSearchQueries[idx] || ""
											)}" />
												<div class="pp-help sinv-ln-stock" data-idx="${idx}" style="color:#b91c1c;font-weight:700;">${stockNote}</div>
												${
													ln.from_prescription
														? `<div class="pp-help">Thuốc từ đơn ${PP.escape(
																ln.from_prescription
														  )}</div>`
														: ""
												}
												<select class="pp-select sinv-ln-item" data-idx="${idx}" ${ln.from_prescription ? "disabled" : ""}>
													<option value="">Chọn mặt hàng</option>
													${pickerPool
														.map(
															(it) =>
																`<option ${
																	it.selected_only
																		? "disabled"
																		: ""
																} value="${PP.escape(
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
																} (Tồn kho: ${PP.fmtNum(
																	Number(it.available_qty || 0)
																)})</option>`
														)
														.join("")}
												</select>
											</td>
											<td>
												<input type="number" min="1" step="any" class="pp-input sinv-ln-qty" data-idx="${idx}" value="${PP.escape(
												ln.qty
											)}" />
												${
													cf > 1 && baseUom
														? `<div class="pp-help">= ${PP.fmtNum(
																Number(ln.qty || 0) * cf
														  )} ${PP.escape(baseUom)}</div>`
														: ""
												}
											</td>
											<td>
												<select class="pp-select sinv-ln-uom" data-idx="${idx}">
													${
														uoms.length
															? uoms
																	.map(
																		(u) =>
																			`<option value="${PP.escape(
																				u.uom
																			)}" ${
																				u.uom === activeUom
																					? "selected"
																					: ""
																			}>${PP.escape(u.uom)}${
																				u.conversion_factor >
																				1
																					? ` (×${PP.fmtNum(
																							u.conversion_factor
																					  )})`
																					: ""
																			}</option>`
																	)
																	.join("")
															: `<option value="${PP.escape(
																	activeUom
															  )}">${PP.escape(
																	activeUom || "—"
															  )}</option>`
													}
												</select>
											</td>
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
										</tr>`;
										})
										.join("")}
								</tbody>
							</table>
						</div>

						<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
							<div class="pp-help">Tạo hóa đơn → kiểm tra giá và lưu hóa đơn → thanh toán</div>
							<div style="display:flex;gap:8px;">
								<button type="button" class="pp-btn" id="sinv-cancel-btn">Hủy</button>
								<button type="button" class="pp-btn pp-btn-primary" id="sinv-save-btn" ${
									salesWhConfig.valid ? "" : "disabled"
								}>Tạo hóa đơn</button>
							</div>
						</div>
					</div>
				</div>`
						: ""
				}

				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Danh sách hóa đơn bán hàng</h2>
						<span class="pp-help">Hiển thị <strong>${invoices.length}</strong> chứng từ gần nhất</span>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã hóa đơn</th>
									<th>Ngày chứng từ</th>
									<th>Khách hàng</th>
									<th>Mặt hàng &amp; lô FEFO / kho</th>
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
																? ` • Sê-ri: <span class="pp-mono">${PP.escape(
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
													${inv.is_pos ? `<span class="pp-pill pp-pill-teal">Bán lẻ</span>` : ""}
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
														? `<a href="#prescriptions/${PP.escape(
																inv.pharma_prescription
														  )}" class="pp-mono">${PP.escape(
																inv.pharma_prescription
														  )}</a>`
														: `<span class="pp-help">—</span>`
												}
											</td>
											<td class="pp-num"><strong>${PP.fmtMoney(inv.grand_total)}</strong>
												${
													inv.docstatus === 1 && !inv.is_return
														? `<div class="pp-help">Còn nợ: ${PP.fmtMoney(
																inv.outstanding_amount || 0
														  )}</div>`
														: ""
												}
											</td>
											<td>${PP.statusPill(inv.docstatus === 0 ? "Draft" : inv.status)}</td>
											<td>
												<div style="display:flex;gap:6px;flex-wrap:wrap;">
												${
													inv.docstatus === 0
														? `<button type="button" class="pp-btn pp-btn-primary pp-btn-sm sinv-submit-row" data-name="${PP.escape(
																inv.name
														  )}">Kiểm tra &amp; lưu hóa đơn</button>`
														: ""
												}
												${
													inv.docstatus === 1 &&
													!inv.is_return &&
													caps.can_record_payment &&
													Number(inv.outstanding_amount || 0) > 0
														? `<button type="button" class="pp-btn pp-btn-primary pp-btn-sm sinv-pay-row" data-name="${PP.escape(
																inv.name
														  )}">💵 Thanh toán</button>`
														: ""
												}
												${
													inv.docstatus === 1 &&
													!inv.is_return &&
													caps.can_cancel_invoice
														? `<button type="button" class="pp-btn pp-btn-danger pp-btn-sm sinv-cancel-row" data-name="${PP.escape(
																inv.name
														  )}">✕ Hủy hóa đơn</button>`
														: ""
												}
												${inv.docstatus === 1 || inv.docstatus === 0 ? "" : `<span class="pp-help">—</span>`}
												</div>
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

			document.getElementById("sinv-toggle-new").onclick = async () => {
				showCreate = !showCreate;
				if (showCreate) {
					// Re-read the configured warehouse every time the form opens
					// so a manager config change is never served stale (#92).
					const cfg = await PP.call(
						"pharma_supply_chain.api.portal.get_sales_warehouse_config"
					).catch(() => null);
					if (cfg) {
						salesWhConfig = cfg;
						formHeader.warehouse = cfg.warehouse || "";
					}
					const freshItems = salesWhConfig.valid
						? await PP.list("pharma_supply_chain.api.portal.search_invoice_items", {
								limit: 50,
								non_prescription_only: 1,
						  })
						: [];
					catalogItems.splice(0, catalogItems.length, ...freshItems);
					freshItems.forEach((it) => {
						itemMap[it.item_code] = it;
					});
					Object.keys(rowItemOptions).forEach((key) => delete rowItemOptions[key]);
					Object.keys(rowSearchQueries).forEach((key) => delete rowSearchQueries[key]);
				}
				render();
			};

			const invMoreBtn = document.getElementById("sinv-more");
			if (invMoreBtn)
				invMoreBtn.onclick = async () => {
					invMoreBtn.disabled = true;
					await loadInvoices(true);
					render();
				};

			container.querySelectorAll(".sinv-submit-row").forEach((btn) => {
				btn.onclick = () => openInvoice(btn.getAttribute("data-name"));
			});

			container.querySelectorAll(".sinv-cancel-row").forEach((btn) => {
				btn.onclick = () => {
					const inv = invoices.find((i) => i.name === btn.getAttribute("data-name"));
					if (inv) openCancelInvoiceModal(inv);
				};
			});

			container.querySelectorAll(".sinv-pay-row").forEach((btn) => {
				btn.onclick = () => {
					const inv = invoices.find((i) => i.name === btn.getAttribute("data-name"));
					if (inv) openPaymentModal(inv);
				};
			});

			if (showCreate) {
				PP.bindCustomerPicker({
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
					container.querySelectorAll(".sinv-ln-item").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].item_code = el.value;
					});
					container.querySelectorAll(".sinv-ln-qty").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].qty = Number(el.value || 1);
					});
					container.querySelectorAll(".sinv-ln-uom").forEach((el) => {
						formLines[Number(el.getAttribute("data-idx"))].uom = el.value;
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

				document.getElementById("sinv-rx").onchange = () => {
					const selected = document.getElementById("sinv-rx").value;
					if (
						formLines.some(
							(row) => row.from_prescription && row.from_prescription !== selected
						)
					) {
						document.getElementById("sinv-rx").value = formHeader.pharma_prescription;
						PP.toast(
							"Hãy xóa các dòng thuốc từ đơn cũ trước khi đổi đơn đính kèm.",
							"error"
						);
						return;
					}
					syncFormState();
					render();
				};
				document.getElementById("sinv-rx-add").onclick = async () => {
					syncFormState();
					const name = formHeader.pharma_prescription;
					if (!name) return;
					const button = document.getElementById("sinv-rx-add");
					button.disabled = true;
					try {
						if (formLines.some((row) => row.from_prescription === name))
							throw new Error(
								"Thuốc từ đơn này đã được thêm. Hãy chỉnh số lượng trên các dòng hiện có."
							);
						const rx = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_cart",
							{ name }
						);
						// Ignore an old response if the attached prescription or form changed.
						if (
							!button.isConnected ||
							document.getElementById("sinv-rx").value !== name
						)
							return;
						syncFormState();
						if (!(rx.items || []).length)
							throw new Error("Đơn thuốc không có dòng thuốc để thêm.");
						(rx.items || []).forEach((it) => {
							itemMap[it.item_code] = {
								...it,
								sell_rate: Number(it.base_rate || 0),
								pharma_is_prescription_drug: Number(it.is_etc || 0),
							};
							const row = {
								item_code: it.item_code,
								qty: Number(it.qty),
								uom: it.uom,
								rate: Number(it.rate || 0),
								batch_no: it.fefo_batch || "",
								serial_no: "",
								from_prescription: name,
							};
							const empty = formLines.findIndex((line) => !line.item_code);
							if (empty >= 0) {
								formLines[empty] = row;
								delete rowItemOptions[empty];
								delete rowSearchQueries[empty];
							} else formLines.push(row);
						});
						render();
						PP.toast(
							"Đã thêm thuốc theo số lượng và đơn vị trên đơn. Kiểm tra giá và tồn kho trước khi lưu."
						);
					} catch (err) {
						button.disabled = false;
						PP.toast(err.message, "error");
					}
				};

				container.querySelectorAll(".sinv-ln-item").forEach((sel) => {
					sel.onchange = () => {
						syncFormState();
						const idx = Number(sel.getAttribute("data-idx"));
						const chosen = itemMap[sel.value];
						formLines[idx].uom = chosen ? chosen.stock_uom || "" : "";
						formLines[idx].rate = chosen ? chosen.sell_rate || 0 : 0;
						formLines[idx].batch_no = "";
						render();
					};
				});

				const updateStockNote = (idx) => {
					const note = container.querySelector(`.sinv-ln-stock[data-idx="${idx}"]`);
					const item = itemMap[formLines[idx].item_code];
					if (note) {
						note.textContent =
							item && item.available_qty != null
								? `Tồn kho: ${PP.fmtNum(Number(item.available_qty || 0))} ${
										item.stock_uom || ""
								  }`
								: "";
					}
				};

				const loadItemOptions = async (idx, query) => {
					const sel = container.querySelector(`.sinv-ln-item[data-idx="${idx}"]`);
					if (!sel) return;
					try {
						const res = await PP.call(
							"pharma_supply_chain.api.portal.search_invoice_items",
							{ search: query, limit: 20, start: 0, non_prescription_only: 1 }
						);
						const rows = ((res && res.items) || []).filter(
							(it) =>
								!Number(it.pharma_is_prescription_drug) &&
								Number(it.available_qty) > 0 &&
								!Number(it.disabled)
						);
						// A slower old search must not overwrite a newer query or a rerendered row.
						if (!sel.isConnected || (rowSearchQueries[idx] || "").trim() !== query)
							return;
						rowItemOptions[idx] = rows;
						rows.forEach((it) => {
							itemMap[it.item_code] = it;
						});
						const current = formLines[idx].item_code;
						const optionHtml = (it) =>
							`<option ${it.selected_only ? "disabled" : ""} value="${PP.escape(
								it.item_code
							)}" ${it.item_code === current ? "selected" : ""}>${PP.escape(
								it.item_code
							)} — ${PP.escape(it.item_name)}${
								it.pharma_is_prescription_drug ? " [ETC]" : ""
							} (Tồn kho: ${PP.fmtNum(Number(it.available_qty || 0))})</option>`;
						let html = rows.map(optionHtml).join("");
						if (
							current &&
							itemMap[current] &&
							!rows.some((r) => r.item_code === current)
						) {
							html = optionHtml({ ...itemMap[current], selected_only: true }) + html;
						}
						sel.innerHTML =
							`<option value="">Chọn mặt hàng</option>` +
							(html ||
								`<option value="" disabled>-- Không có mặt hàng còn tồn --</option>`);
						updateStockNote(idx);
					} catch (err) {
						const note = container.querySelector(`.sinv-ln-stock[data-idx="${idx}"]`);
						if (note) {
							note.textContent = "Không tải được danh sách hàng tồn: " + err.message;
						}
					}
				};

				container.querySelectorAll(".sinv-ln-search").forEach((input) => {
					input.oninput = () => {
						const idx = Number(input.getAttribute("data-idx"));
						rowSearchQueries[idx] = input.value;
						clearTimeout(searchTimers[idx]);
						searchTimers[idx] = setTimeout(
							() => loadItemOptions(idx, input.value.trim()),
							300
						);
					};
				});

				container.querySelectorAll(".sinv-ln-uom").forEach((sel) => {
					sel.onchange = () => {
						syncFormState();
						const idx = Number(sel.getAttribute("data-idx"));
						const chosen = itemMap[formLines[idx].item_code];
						const cf = PP.getConversionFactor(chosen, sel.value);
						formLines[idx].uom = sel.value;
						if (chosen) {
							formLines[idx].rate =
								Math.round(Number(chosen.sell_rate || 0) * cf * 100) / 100;
						}
						render();
					};
				});

				document.getElementById("sinv-add-line").onclick = () => {
					syncFormState();
					formLines.push({
						item_code: "",
						qty: 1,
						uom: "",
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
						// Row indices have changed; discard only their search-result caches.
						Object.keys(rowItemOptions).forEach((key) => delete rowItemOptions[key]);
						Object.keys(rowSearchQueries).forEach(
							(key) => delete rowSearchQueries[key]
						);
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
					if (!salesWhConfig.valid) {
						errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							salesWhConfig.reason || "Chưa cấu hình kho bán hàng hợp lệ."
						)} Quản lý vui lòng mở cài đặt kho.</div>`;
						return;
					}
					btn.disabled = true;
					try {
						const res = await PP.call(
							"pharma_supply_chain.api.portal.create_sales_invoice",
							{
								payload: {
									customer: formHeader.customer,
									warehouse: formHeader.warehouse,
									pharma_prescription: formHeader.pharma_prescription,
									submit: 0,
									update_stock: 1,
									items: formLines.filter((l) => l.item_code),
								},
							}
						);
						PP.toast(
							`Đã lập hóa đơn bán ${res.name} (${PP.fmtMoney(res.grand_total)}).`
						);
						showCreate = false;
						await PP.refreshBootstrap();
						await loadInvoices(false);
						render();
						await openInvoice(res.name);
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
		if (param) await openInvoice(param);
	};

	/* 10. SCR-POS-001: Quầy bán lẻ nhà thuốc (Retail POS) */
	PP.views.pos = async function (container) {
		let posData = await PP.call("pharma_supply_chain.api.portal.get_pos_catalog");
		const boot = PP.state.boot || {};
		const draftScope = `${(boot.user && boot.user.email) || ""}:${boot.company || ""}`;
		const draft = PP.state.retailDraft?.scope === draftScope ? PP.state.retailDraft : {};
		let categoryFilter = draft.categoryFilter || "ALL";
		let searchKw = draft.searchKw || "";
		let cart = draft.cart || [];
		let selectedCustomer = draft.selectedCustomer || "";
		let posCustomerState = draft.posCustomerState || {
			query: "",
			items: posData.customers || [],
			total: Number(posData.customers_total || (posData.customers || []).length),
			selected: "",
			selectedObj: null,
		};
		let selectedPrescription = draft.selectedPrescription || "";
		let rxDetail = draft.rxDetail || null;
		let rxRequest = 0;
		let paymentMode = draft.paymentMode || "Cash";
		const paymentMethods = posData.payment_methods || [];
		if (!paymentMethods.some((m) => m.mode_of_payment === paymentMode))
			paymentMode =
				(paymentMethods.find((m) => m.account) || paymentMethods[0])?.mode_of_payment ||
				"";
		let posErrorMsg = "";

		// Keep the sale in this login session, not in browser storage. Re-entering
		// the counter refreshes availability without changing quantities or UOMs.
		cart.forEach((row) => {
			const current = (posData.items || []).find((it) => it.item_code === row.item_code);
			row.available_qty = Number(current?.available_qty || 0);
			row.available_serials = current?.available_serials || [];
			row.fefo_batch = current?.fefo_batch || "";
		});
		function saveDraft() {
			PP.state.retailDraft = {
				scope: draftScope,
				categoryFilter,
				searchKw,
				cart,
				selectedCustomer,
				posCustomerState,
				selectedPrescription,
				rxDetail,
				paymentMode,
			};
		}

		function usedBaseQtyForItem(itemCode, excludeIdx = -1) {
			return cart.reduce((sum, c, i) => {
				if (i === excludeIdx || c.item_code !== itemCode) return sum;
				return sum + Number(c.qty || 0) * Number(c.conversion_factor || 1);
			}, 0);
		}

		function addToCart(item) {
			posErrorMsg = "";
			const available = Number(item.available_qty || 0);
			if (available <= 0) {
				PP.toast(`${item.item_name || item.item_code} đã hết tồn khả dụng.`, "error");
				return;
			}
			const existing = cart.find(
				(c) => c.item_code === item.item_code && c.uom === item.stock_uom
			);
			const usedBase = usedBaseQtyForItem(item.item_code);
			if (usedBase + 1 > available) {
				PP.toast(
					`Chỉ còn ${PP.fmtNum(available)} ${item.stock_uom} cho ${item.item_name}.`,
					"error"
				);
				return;
			}
			if (existing) {
				existing.qty += 1;
			} else {
				const uoms = PP.getItemUoms(item);
				cart.push({
					item_code: item.item_code,
					item_name: item.item_name,
					stock_uom: item.stock_uom,
					uom: item.stock_uom,
					conversion_factor: 1,
					uoms,
					base_rate: Number(item.sell_rate || 0),
					rate: Number(item.sell_rate || 0),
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
			{
				(rxDetail.items || []).forEach((it) => {
					if (Number(it.available_qty || 0) <= 0) {
						PP.toast(`${it.item_name || it.item_code} đã hết tồn khả dụng.`, "error");
						return;
					}
					const catalogRef = (posData.items || []).find(
						(p) => p.item_code === it.item_code
					);
					const uoms = PP.getItemUoms(it.uoms ? it : catalogRef || it);
					const cf =
						Number(it.conversion_factor || 0) ||
						PP.getConversionFactor({ stock_uom: it.stock_uom, uoms }, it.uom);
					const baseRate =
						Number(it.base_rate || 0) ||
						Number((catalogRef && catalogRef.sell_rate) || it.rate || 0);
					const existing = cart.find(
						(c) => c.item_code === it.item_code && c.uom === it.uom
					);
					if (existing) {
						existing.qty += Number(it.qty || 0);
					} else {
						cart.push({
							item_code: it.item_code,
							item_name: it.item_name,
							stock_uom: it.stock_uom || it.uom,
							uom: it.uom,
							conversion_factor: cf,
							uoms,
							base_rate: baseRate,
							rate: Number(it.rate || baseRate * cf || 0),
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
						)}</strong> đã được ghi sổ cái kế toán và trừ tồn kho tự động theo chuẩn <strong>FEFO</strong>.
					</div>
					<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;margin-bottom:12px;font-size:var(--pp-text-base);background:var(--pp-bg);padding:10px 12px;border-radius:6px;border:1px solid var(--pp-border);">
						<div>Khách hàng: <strong>${PP.escape(
							receipt.customer_name || receipt.customer || "—"
						)}</strong></div>
						<div>Đơn thuốc: ${
							receipt.prescription
								? `<span class="pp-pill pp-pill-verified pp-mono">${PP.escape(
										receipt.prescription
								  )}</span>`
								: `<span class="pp-help">Không có (bán lẻ OTC)</span>`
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
									<th>Lô FEFO / sê-ri đã trừ kho</th>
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
										<td class="pp-num">${PP.fmtNum(d.qty)} ${PP.escape(d.uom || "")}${
											d.stock_qty &&
											d.uom &&
											d.stock_uom &&
											d.uom !== d.stock_uom
												? ` <span class="pp-help">(= ${PP.fmtNum(
														d.stock_qty
												  )} ${PP.escape(d.stock_uom)})</span>`
												: ""
										}</td>
										<td class="pp-mono">
											${
												(d.batches || []).length
													? `<span class="pp-pill pp-pill-released">Lô: ${PP.escape(
															d.batches.join(", ")
													  )}</span>`
													: d.serial_no
													? `<span class="pp-pill pp-pill-info">Sê-ri: ${PP.escape(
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
					<td class="pp-num">${PP.fmtNum(c.qty)} ${PP.escape(c.uom)}${
						Number(c.conversion_factor || 1) > 1
							? ` <span class="pp-help">(= ${PP.fmtNum(
									Number(c.qty) * Number(c.conversion_factor)
							  )} ${PP.escape(c.stock_uom || "")})</span>`
							: ""
					}</td>
					<td class="pp-mono">${
						c.fefo_batch
							? `Lô ${PP.escape(c.fefo_batch)}`
							: (c.available_serials || []).length
							? `Sê-ri: ${PP.escape(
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
					<div class="pp-help" style="margin-bottom:8px;">Lô/sê-ri dưới đây là dự kiến (FEFO); nếu lô không đủ, hệ thống có thể chọn lô gần hết hạn kế tiếp.</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead><tr><th>Thuốc</th><th class="pp-num">Số lượng</th><th>Lô / sê-ri dự kiến</th></tr></thead>
							<tbody>${lines}</tbody>
						</table>
					</div>
					<div style="margin-top:10px;font-size:var(--pp-text-base);">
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
						return doCheckout();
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
				saveDraft();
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
			saveDraft();
			const items = (posData.items || []).filter((it) => {
				// Defense in depth (#88): never render zero-availability items.
				if (Number(it.available_qty || 0) <= 0) return false;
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
						<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Quầy bán lẻ</div>
						<h1 class="pp-page-title">Quầy bán lẻ nhà thuốc</h1>
						<div class="pp-page-subtitle">
							Kho xuất: <strong>${PP.escape(posData.sales_warehouse || "Chưa cấu hình")}</strong>
							${posData.pos_profile ? ` • Ca quầy: <strong>${PP.escape(posData.pos_profile)}</strong>` : ""}
						</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('ai-scan')">⌖ Quét đơn AI</button>
						<button class="pp-btn" onclick="PharmaPortal.navigate('sales-invoices')">Lịch sử hóa đơn →</button>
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
													? `<span class="pp-pill pp-pill-recalled">ETC</span>`
													: it.category === "DEVICE_SUPPLY"
													? `<span class="pp-pill pp-pill-neutral">Thiết bị/vật tư</span>`
													: `<span class="pp-pill pp-pill-teal">OTC</span>`;
												const trackingInfo = it.has_batch_no
													? it.fefo_batch
														? `Lô FEFO: <strong class="pp-mono">${PP.escape(
																it.fefo_batch
														  )}</strong> (${PP.fmtDate(
																it.fefo_expiry
														  )})`
														: `Chưa có lô được phép lưu hành còn hạn`
													: it.has_serial_no
													? `Theo sê-ri (${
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
											<div style="font-weight:700;font-size:var(--pp-text-base);line-height:1.4;">${PP.escape(
												it.item_name
											)}</div>
											<div class="pp-help" style="margin-top:2px;">${PP.escape(
												[it.active_ingredient, it.strength]
													.filter(Boolean)
													.join(" ") || it.item_group
											)}</div>
										</div>
										<div style="border-top:1px solid var(--pp-border);padding-top:8px;">
											<div class="pp-help" style="margin-bottom:5px;">${trackingInfo}</div>
											<div style="display:flex;justify-content:space-between;align-items:baseline;">
												<strong style="color:var(--pp-primary);font-size:var(--pp-text-base);">${PP.fmtMoney(
													it.sell_rate
												)}</strong>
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
						<div class="pp-panel-body pp-pos-scroll" tabindex="0" aria-label="Thông tin khách hàng, đơn thuốc và giỏ hàng">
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
									${PP.renderCustomerOptionsHtml(
										posCustomerState.items,
										posCustomerState.selectedObj,
										posCustomerState.selected
									)}
								</select>
								<div class="pp-help" id="pos-cust-hint">${PP.escape(
									PP.customerPickerHintText(posCustomerState)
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
									<strong style="font-size:var(--pp-text-base);">Thuốc trong đơn ${PP.escape(rxDetail.name)}</strong>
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
												`<div class="pp-alert pp-alert-warning" style="margin-top:6px;">${PP.escape(
													w
												)}</div>`
										)
										.join("")}
									<div style="display:flex;gap:6px;margin-top:8px;">
										<button type="button" class="pp-btn pp-btn-sm pp-btn-primary" id="pos-rx-replace">Thay giỏ</button>
										<button type="button" class="pp-btn pp-btn-sm" id="pos-rx-merge">Gộp vào giỏ</button>
									</div>
								</div>
							</div>`
									: ""
							}

							${
								cartHasEtc && !selectedPrescription
									? `<div class="pp-alert pp-alert-warning">Giỏ hàng có <strong>thuốc kê đơn (ETC)</strong>. Vui lòng chọn Đơn thuốc đã xác minh ở trên.</div>`
									: ""
							}

							<div style="max-height:290px;overflow-y:auto;margin-bottom:14px;">
								${
									cart.length
										? cart
												.map((c, idx) => {
													const uoms = c.uoms || [];
													const cf = Number(c.conversion_factor || 1);
													const uomSelector =
														uoms.length > 1
															? `<select class="pp-select pos-cart-uom" data-idx="${idx}" style="min-height:36px;padding:4px 6px;font-size:var(--pp-text-sm);width:auto;display:inline-block;margin-left:6px;">
																${uoms
																	.map(
																		(u) =>
																			`<option value="${PP.escape(
																				u.uom
																			)}" ${
																				u.uom === c.uom
																					? "selected"
																					: ""
																			}>${PP.escape(u.uom)}${
																				u.conversion_factor >
																				1
																					? ` (×${PP.fmtNum(
																							u.conversion_factor
																					  )})`
																					: ""
																			}</option>`
																	)
																	.join("")}
															</select>`
															: "";
													return `
										<div class="pp-cart-row">
											<div style="min-width:0;flex:1;">
												<div style="font-weight:600;font-size:var(--pp-text-base);display:flex;align-items:center;flex-wrap:wrap;gap:4px;">
													<span>${PP.escape(c.item_name)}</span>
													${c.is_etc ? `<span class="pp-pill pp-pill-recalled" style="padding:0 6px;">ETC</span>` : ""}
													${uomSelector}
												</div>
												<div class="pp-help">${PP.fmtMoney(c.rate)} / ${PP.escape(c.uom)}${
														cf > 1 && c.stock_uom
															? ` • Quy đổi: <strong>${PP.fmtNum(
																	Number(c.qty) * cf
															  )} ${PP.escape(
																	c.stock_uom
															  )}</strong>`
															: ""
													}${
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
											<div style="text-align:right;min-width:86px;font-weight:600;font-size:var(--pp-text-base);">
												${PP.fmtMoney(c.qty * c.rate)}
											</div>
										</div>`;
												})
												.join("")
										: `<div class="pp-empty" style="padding:22px 10px;">Chọn thuốc ở danh mục bên trái để thêm vào giỏ hàng.</div>`
								}
							</div>

						</div>
						<div class="pp-pos-checkout-footer">
							<div class="pp-field" style="margin-bottom:14px;">
								<label class="pp-label">Phương thức thanh toán</label>
								<div class="pp-tabs" style="width:100%;display:grid;grid-template-columns:1fr 1fr;">
									${paymentMethods
										.map(
											(m) =>
												`<button type="button" class="pp-tab ${
													paymentMode === m.mode_of_payment
														? "active"
														: ""
												}" data-pm="${PP.escape(
													m.mode_of_payment
												)}">${PP.escape(m.label)}</button>`
										)
										.join("")}
								</div>
								<div class="pp-help">${PP.escape(
									paymentMethods.find((m) => m.mode_of_payment === paymentMode)
										?.account ||
										"Chưa cấu hình tài khoản nhận tiền trong Mode of Payment / Company."
								)}</div>
							</div>

							<div style="display:flex;justify-content:space-between;align-items:baseline;padding:10px 0;border-top:1px solid var(--pp-border);margin-bottom:10px;">
								<span style="font-weight:600;">Tổng thanh toán</span>
								<strong style="font-family:var(--pp-font-title);font-size:22px;color:var(--pp-primary);">${PP.fmtMoney(
									cartTotal
								)}</strong>
							</div>

							<button type="button" class="pp-btn pp-btn-primary" id="pos-checkout-btn" style="width:100%;" ${
								cart.length &&
								paymentMethods.some(
									(m) => m.mode_of_payment === paymentMode && m.account
								)
									? ""
									: "disabled"
							}>
								✓ Hoàn tất thanh toán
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

			PP.bindCustomerPicker({
				searchInputId: "pos-cust-search",
				selectId: "pos-customer",
				addBtnId: "pos-add-cust",
				hintId: "pos-cust-hint",
				state: posCustomerState,
				onSelect(val) {
					selectedCustomer = val;
					posErrorMsg = "";
					saveDraft();
				},
			});

			document.getElementById("pos-rx").onchange = async (e) => {
				const request = ++rxRequest;
				selectedPrescription = e.target.value;
				const name = selectedPrescription;
				rxDetail = null;
				posErrorMsg = "";
				saveDraft();
				if (selectedPrescription) {
					try {
						const detail = await PP.call(
							"pharma_supply_chain.api.portal.get_prescription_cart",
							{ name }
						);
						if (request !== rxRequest) return;
						rxDetail = detail;
					} catch (err) {
						if (request !== rxRequest) return;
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

			container.querySelectorAll(".pos-cart-uom").forEach((sel) => {
				sel.onchange = () => {
					const idx = Number(sel.getAttribute("data-idx"));
					const row = cart[idx];
					const newUom = sel.value;
					const newCf = PP.getConversionFactor(row, newUom);
					const otherBase = usedBaseQtyForItem(row.item_code, idx);
					const avail = Number(row.available_qty || 0);
					if (otherBase + newCf > avail) {
						PP.toast(
							`Tồn khả dụng (${PP.fmtNum(avail)} ${
								row.stock_uom || ""
							}) không đủ cho 1 ${newUom} (cần ${PP.fmtNum(newCf)}).`,
							"error"
						);
						render();
						return;
					}
					const maxQtyForNewUom = Math.floor((avail - otherBase) / newCf);
					if (row.qty > maxQtyForNewUom) {
						row.qty = Math.max(1, maxQtyForNewUom);
					}
					row.uom = newUom;
					row.conversion_factor = newCf;
					row.rate = Math.round(Number(row.base_rate || 0) * newCf * 100) / 100;
					render();
				};
			});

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
					const row = cart[idx];
					const cf = Number(row.conversion_factor || 1);
					const otherBase = usedBaseQtyForItem(row.item_code, idx);
					const nextBase = otherBase + (Number(row.qty) + 1) * cf;
					if (nextBase > Number(row.available_qty || 0)) {
						PP.toast(
							`Chỉ còn ${PP.fmtNum(row.available_qty)} ${
								row.stock_uom || row.uom
							} cho ${row.item_name}.`,
							"error"
						);
						return;
					}
					row.qty += 1;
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
			const cartBox = container.querySelector(".pp-pos-cart");
			if (cartBox?.getBoundingClientRect) {
				// Account for the page header as well as the topbar, including tablet layout.
				const offset = Math.max(78, cartBox.getBoundingClientRect().top) + 16;
				cartBox.style.setProperty("--pp-pos-offset", `${offset}px`);
			}
		}

		render();
	};

	/* ======================== CUSTOMERS (Role-based Management) ======================== */
	PP.views.customers = async function (container) {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		if (!caps.can_manage_customers) {
			container.innerHTML = `<div class="pp-alert pp-alert-error">Bạn không có quyền truy cập màn hình quản lý khách hàng.</div>`;
			return;
		}
		const canDisable = Boolean(caps.can_disable_customers);

		let query = "";
		let statusFilter = "active";
		let rows = [];
		let total = 0;
		let hasMore = false;
		let customerGroups = [];
		let territories = [];

		async function load(append = false) {
			const res = await PP.call("pharma_supply_chain.api.customers.search_customers", {
				query,
				status: statusFilter || "all",
				limit: 20,
				offset: append ? rows.length : 0,
			});
			const items = (res && res.items) || [];
			if (append) {
				const seen = new Set(rows.map((r) => r.name));
				rows = [...rows, ...items.filter((r) => !seen.has(r.name))];
			} else {
				rows = items;
			}
			total = Number((res && res.total) || rows.length);
			hasMore = Boolean(res && res.has_more);
			customerGroups = (res && res.customer_groups) || customerGroups;
			territories = (res && res.territories) || territories;
		}

		await load(false);

		function openCustomerFormModal(existing = null) {
			const isEdit = Boolean(existing);
			const c = existing || {};
			const groupOptions = customerGroups.slice();
			if (c.customer_group && !groupOptions.includes(c.customer_group)) {
				groupOptions.unshift(c.customer_group);
			}
			const terrOptions = territories.slice();
			if (c.territory && !terrOptions.includes(c.territory)) {
				terrOptions.unshift(c.territory);
			}

			PP.openModal({
				title: isEdit ? `Cập nhật khách hàng — ${c.customer_name}` : "Tạo khách hàng mới",
				bodyHtml: `
					<div id="cust-form-err"></div>
					<div style="display:flex;flex-direction:column;gap:12px;">
						<div class="pp-field">
							<label class="pp-label">Tên khách hàng <span class="pp-req">*</span></label>
							<input type="text" id="cust-f-name" class="pp-input" value="${PP.escape(
								c.customer_name || ""
							)}" placeholder="VD: Nguyễn Văn An" />
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Loại khách hàng</label>
								<select id="cust-f-type" class="pp-select">
									${["Individual", "Company", "Partnership"]
										.map(
											(t) =>
												`<option value="${t}" ${
													(c.customer_type || "Individual") === t
														? "selected"
														: ""
												}>${t}</option>`
										)
										.join("")}
								</select>
							</div>
							<div class="pp-field">
								<label class="pp-label">Nhóm khách hàng</label>
								<select id="cust-f-group" class="pp-select">
									<option value="">-- Mặc định --</option>
									${groupOptions
										.map(
											(g) =>
												`<option value="${PP.escape(g)}" ${
													c.customer_group === g ? "selected" : ""
												}>${PP.escape(g)}</option>`
										)
										.join("")}
								</select>
							</div>
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Số điện thoại</label>
								<input type="text" id="cust-f-phone" class="pp-input" value="${PP.escape(
									c.mobile_no || ""
								)}" placeholder="0901234567" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Mã số thuế</label>
								<input type="text" id="cust-f-tax" class="pp-input pp-mono" value="${PP.escape(
									c.tax_id || ""
								)}" placeholder="0301234567" />
							</div>
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Thư điện tử liên hệ</label>
								<input type="email" id="cust-f-email" class="pp-input" value="${PP.escape(
									c.email_id || ""
								)}" placeholder="khachhang@example.com" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Khu vực</label>
								<select id="cust-f-terr" class="pp-select">
									<option value="">-- Mặc định --</option>
									${terrOptions
										.map(
											(t) =>
												`<option value="${PP.escape(t)}" ${
													c.territory === t ? "selected" : ""
												}>${PP.escape(t)}</option>`
										)
										.join("")}
								</select>
							</div>
						</div>
						<label style="display:flex;align-items:center;gap:8px;font-size:var(--pp-text-base);color:var(--pp-muted);cursor:pointer;">
							<input type="checkbox" id="cust-f-dup-name" />
							<span>Cho phép trùng tên khách hàng (nếu khác SĐT/MST)</span>
						</label>
					</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button type="button" class="pp-btn pp-btn-primary" id="cust-f-save">${
						isEdit ? "Lưu thay đổi" : "Tạo khách hàng"
					}</button>
				`,
				onMount() {
					const nameEl = document.getElementById("cust-f-name");
					if (nameEl) nameEl.focus();
					document.getElementById("cust-f-save").onclick = async () => {
						const btn = document.getElementById("cust-f-save");
						const errBox = document.getElementById("cust-form-err");
						errBox.innerHTML = "";
						const customerName = document.getElementById("cust-f-name").value.trim();
						if (!customerName) {
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">Tên khách hàng là bắt buộc.</div>`;
							return;
						}
						btn.disabled = true;
						try {
							const payload = {
								customer_name: customerName,
								customer_type: document.getElementById("cust-f-type").value,
								mobile_no: document.getElementById("cust-f-phone").value.trim(),
								email_id: document.getElementById("cust-f-email").value.trim(),
								tax_id: document.getElementById("cust-f-tax").value.trim(),
								allow_duplicate_name: document.getElementById("cust-f-dup-name")
									.checked
									? 1
									: 0,
							};
							const groupVal = document.getElementById("cust-f-group").value;
							if (groupVal) payload.customer_group = groupVal;
							const terrVal = document.getElementById("cust-f-terr").value;
							if (terrVal) payload.territory = terrVal;

							if (isEdit) {
								await PP.call(
									"pharma_supply_chain.api.customers.update_customer",
									{
										name: c.name,
										payload,
									}
								);
								PP.toast(`Đã cập nhật khách hàng ${customerName}.`);
							} else {
								await PP.call(
									"pharma_supply_chain.api.customers.create_customer",
									{
										payload,
									}
								);
								PP.toast(`Đã tạo khách hàng ${customerName}.`);
							}
							PP.closeModal();
							await load(false);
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

		async function openToggleDisabledModal(cust) {
			if (!canDisable) return;
			const detail = await PP.call("pharma_supply_chain.api.customers.get_customer", {
				name: cust.name,
				invoice_limit: 5,
			}).catch(() => null);
			const willDisable = !cust.disabled;
			const invCount = Number(
				(detail && detail.summary && detail.summary.total_invoices) || 0
			);

			PP.openModal({
				title: willDisable
					? `Ngưng kích hoạt khách hàng — ${cust.customer_name}`
					: `Kích hoạt lại khách hàng — ${cust.customer_name}`,
				bodyHtml: `
					<div id="cust-toggle-err"></div>
					${
						willDisable
							? `
						<p>Bạn có chắc muốn <strong>ngưng kích hoạt</strong> khách hàng <strong>${PP.escape(
							cust.customer_name
						)}</strong> (<span class="pp-mono">${PP.escape(cust.name)}</span>)?</p>
						<div class="pp-alert pp-alert-info">
							Hệ thống chỉ <strong>ngưng kích hoạt</strong> để bảo toàn liên kết hóa đơn (hiện có <strong>${invCount}</strong> hóa đơn đã ghi sổ) và lịch sử kiểm toán, không xóa cứng hồ sơ.
						</div>`
							: `<p>Kích hoạt lại khách hàng <strong>${PP.escape(
									cust.customer_name
							  )}</strong> để có thể chọn lại tại quầy bán lẻ và bán hàng?</p>`
					}
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button type="button" class="pp-btn ${
						willDisable ? "pp-btn-danger" : "pp-btn-primary"
					}" id="cust-toggle-confirm">${
					willDisable ? "Ngưng kích hoạt" : "Kích hoạt lại"
				}</button>
				`,
				onMount() {
					const btn = document.getElementById("cust-toggle-confirm");
					if (!btn) return;
					btn.onclick = async () => {
						btn.disabled = true;
						const errBox = document.getElementById("cust-toggle-err");
						errBox.innerHTML = "";
						try {
							await PP.call(
								"pharma_supply_chain.api.customers.set_customer_disabled",
								{
									name: cust.name,
									disabled: willDisable ? 1 : 0,
								}
							);
							PP.closeModal();
							PP.toast(
								willDisable
									? `Đã ngưng kích hoạt khách hàng ${cust.customer_name}.`
									: `Đã kích hoạt lại khách hàng ${cust.customer_name}.`
							);
							await load(false);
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

		async function openCustomerDetailModal(cust) {
			try {
				const res = await PP.call("pharma_supply_chain.api.customers.get_customer", {
					name: cust.name,
					invoice_limit: 20,
				});
				const c = (res && res.customer) || cust;
				const invoices = (res && res.invoices) || [];
				const summary = (res && res.summary) || { total_invoices: 0, total_spent: 0 };

				PP.openModal({
					title: `Hồ sơ khách hàng — ${c.customer_name}`,
					large: true,
					bodyHtml: `
						<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-bottom:16px;">
							<div class="pp-panel" style="padding:12px;">
								<div class="pp-help">Mã khách hàng</div>
								<div class="pp-mono" style="font-weight:700;margin-top:4px;">${PP.escape(c.name)}</div>
							</div>
							<div class="pp-panel" style="padding:12px;">
								<div class="pp-help">Trạng thái</div>
								<div style="margin-top:4px;">${
									c.disabled
										? `<span class="pp-pill pp-pill-recalled">Ngưng sử dụng</span>`
										: `<span class="pp-pill pp-pill-released">Đang hoạt động</span>`
								}</div>
							</div>
							<div class="pp-panel" style="padding:12px;">
								<div class="pp-help">Hóa đơn đã ghi sổ</div>
								<div style="font-size:18px;font-weight:700;margin-top:2px;">${PP.fmtNum(
									summary.total_invoices
								)}</div>
							</div>
							<div class="pp-panel" style="padding:12px;">
								<div class="pp-help">Tổng chi tiêu</div>
								<div style="font-size:18px;font-weight:700;color:var(--pp-primary);margin-top:2px;">${PP.fmtMoney(
									summary.total_spent
								)}</div>
							</div>
						</div>

						<div class="pp-panel" style="padding:14px;margin-bottom:16px;">
							<div style="font-weight:600;margin-bottom:8px;">Thông tin liên hệ</div>
							<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px;font-size:var(--pp-text-base);">
								<div><span class="pp-help">Loại KH:</span> ${PP.escape(c.customer_type || "Individual")}</div>
								<div><span class="pp-help">Nhóm KH:</span> ${PP.escape(c.customer_group || "—")}</div>
								<div><span class="pp-help">Khu vực:</span> ${PP.escape(c.territory || "—")}</div>
								<div><span class="pp-help">Số điện thoại:</span> <span class="pp-mono">${PP.escape(
									c.mobile_no || "—"
								)}</span></div>
								<div><span class="pp-help">Thư điện tử:</span> ${PP.escape(c.email_id || "—")}</div>
								<div><span class="pp-help">Mã số thuế:</span> <span class="pp-mono">${PP.escape(
									c.tax_id || "—"
								)}</span></div>
							</div>
						</div>

						<div>
							<div style="font-weight:600;margin-bottom:8px;">Lịch sử mua hàng gần nhất (tối đa 20 hóa đơn)</div>
							<div class="pp-table-wrap">
								<table class="pp-table">
									<thead>
										<tr>
											<th>Mã hóa đơn</th>
											<th>Ngày lập</th>
											<th>Kênh / đơn thuốc</th>
											<th>Tổng tiền</th>
											<th>Trạng thái</th>
										</tr>
									</thead>
									<tbody>
										${
											invoices.length
												? invoices
														.map(
															(inv) => `
											<tr>
												<td class="pp-mono"><strong>${PP.escape(inv.name)}</strong></td>
												<td>${PP.fmtDate(inv.posting_date)}</td>
												<td>
													${
														inv.is_return
															? `<span class="pp-pill pp-pill-hold">Trả hàng</span>`
															: inv.is_pos
															? `<span class="pp-pill pp-pill-info">Bán lẻ</span>`
															: `<span class="pp-pill pp-pill-neutral">Hóa đơn</span>`
													}
													${
														inv.pharma_prescription
															? `<span class="pp-help pp-mono" style="margin-left:6px;">Rx: ${PP.escape(
																	inv.pharma_prescription
															  )}</span>`
															: ""
													}
												</td>
												<td class="pp-mono">${PP.fmtMoney(inv.grand_total)}</td>
												<td>${PP.statusPill(inv.status)}</td>
											</tr>`
														)
														.join("")
												: `<tr><td colspan="5" class="pp-empty">Khách hàng chưa có hóa đơn mua hàng nào.</td></tr>`
										}
									</tbody>
								</table>
							</div>
						</div>
					`,
					footerHtml: `
						<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
						<button type="button" class="pp-btn" id="cust-detail-edit-btn">Sửa hồ sơ</button>
						${
							canDisable
								? `<button type="button" class="pp-btn ${
										c.disabled ? "pp-btn-primary" : "pp-btn-danger"
								  }" id="cust-detail-toggle-btn">${
										c.disabled ? "Kích hoạt lại" : "Ngưng kích hoạt"
								  }</button>`
								: ""
						}
					`,
					onMount() {
						const editBtn = document.getElementById("cust-detail-edit-btn");
						if (editBtn) {
							editBtn.onclick = () => {
								PP.closeModal();
								openCustomerFormModal(c);
							};
						}
						const toggleBtn = document.getElementById("cust-detail-toggle-btn");
						if (toggleBtn && canDisable) {
							toggleBtn.onclick = () => {
								PP.closeModal();
								openToggleDisabledModal(c);
							};
						}
					},
				});
			} catch (err) {
				PP.toast(err.message, "error");
			}
		}

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Bán hàng &amp; lâm sàng › Khách hàng</div>
						<h1 class="pp-page-title">Quản lý khách hàng</h1>
						<div class="pp-page-subtitle">${
							canDisable
								? "Tìm kiếm, tạo mới, cập nhật, xem lịch sử mua hàng và bật/ngưng kích hoạt khách hàng (Quản lý)"
								: "Tìm kiếm, tạo mới, cập nhật hồ sơ và xem lịch sử mua hàng của khách hàng"
						}</div>
					</div>
					<div class="pp-toolbar">
						<button type="button" class="pp-btn pp-btn-primary" id="cust-new-btn">+ Tạo khách hàng</button>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="justify-content:space-between;flex-wrap:wrap;gap:10px;">
						<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
							<input type="search" id="cust-search-input" class="pp-input" style="min-width:260px;" placeholder="Tìm mã, tên, SĐT, email hoặc MST..." value="${PP.escape(
								query
							)}" />
							<button type="button" class="pp-btn" id="cust-search-btn">Tìm kiếm</button>
						</div>
						<div class="pp-tabs">
							<button type="button" class="pp-tab ${
								statusFilter === "active" ? "active" : ""
							}" data-st="active">Đang hoạt động</button>
							<button type="button" class="pp-tab ${
								statusFilter === "disabled" ? "active" : ""
							}" data-st="disabled">Ngưng sử dụng</button>
							<button type="button" class="pp-tab ${
								statusFilter === "all" ? "active" : ""
							}" data-st="all">Tất cả</button>
						</div>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã KH</th>
									<th>Tên khách hàng</th>
									<th>Nhóm / khu vực</th>
									<th>SĐT, thư điện tử &amp; MST</th>
									<th>Trạng thái</th>
									<th style="width:${canDisable ? "250px" : "150px"};">Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(c, idx) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(c.name)}</strong></td>
											<td>
												<div style="font-weight:600;">${PP.escape(c.customer_name)}</div>
												<div class="pp-help">${PP.escape(c.customer_type || "Individual")}</div>
											</td>
											<td>
												<div>${PP.escape(c.customer_group || "—")}</div>
												<div class="pp-help">${PP.escape(c.territory || "—")}</div>
											</td>
											<td>
												${c.mobile_no ? `<div class="pp-mono">${PP.escape(c.mobile_no)}</div>` : ""}
												<div class="pp-help">${PP.escape(
													[
														c.email_id,
														c.tax_id ? `MST: ${c.tax_id}` : "",
													]
														.filter(Boolean)
														.join(" · ") || "—"
												)}</div>
											</td>
											<td>
												${
													c.disabled
														? `<span class="pp-pill pp-pill-recalled">Ngưng sử dụng</span>`
														: `<span class="pp-pill pp-pill-released">Đang hoạt động</span>`
												}
											</td>
											<td>
												<div style="display:flex;gap:6px;flex-wrap:wrap;">
													<button type="button" class="pp-btn pp-btn-sm cust-detail-btn" data-idx="${idx}">Chi tiết</button>
													<button type="button" class="pp-btn pp-btn-sm cust-edit-btn" data-idx="${idx}">Sửa</button>
													${
														canDisable
															? `<button type="button" class="pp-btn pp-btn-sm ${
																	c.disabled
																		? ""
																		: "pp-btn-danger"
															  } cust-toggle-btn" data-idx="${idx}">${
																	c.disabled
																		? "Kích hoạt lại"
																		: "Ngưng sử dụng"
															  }</button>`
															: ""
													}
												</div>
											</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="6" class="pp-empty">Không tìm thấy khách hàng phù hợp.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${
						hasMore
							? `<div style="padding:12px 16px;display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--pp-border);">
								<span class="pp-help">Đang hiển thị <strong>${rows.length}</strong> / ${total} khách hàng</span>
								<button type="button" class="pp-btn pp-btn-sm" id="cust-more-btn">Tải thêm</button>
							</div>`
							: `<div style="padding:10px 16px;border-top:1px solid var(--pp-border);" class="pp-help">Tổng cộng <strong>${total}</strong> khách hàng</div>`
					}
				</div>
			`;

			document.getElementById("cust-new-btn").onclick = () => openCustomerFormModal(null);

			const runSearch = async () => {
				query = document.getElementById("cust-search-input").value.trim();
				await load(false);
				render();
			};
			document.getElementById("cust-search-btn").onclick = runSearch;
			document.getElementById("cust-search-input").onkeydown = (e) => {
				if (e.key === "Enter") runSearch();
			};

			container.querySelectorAll(".pp-tab[data-st]").forEach((tab) => {
				tab.onclick = async () => {
					statusFilter = tab.getAttribute("data-st") || "all";
					await load(false);
					render();
				};
			});

			const moreBtn = document.getElementById("cust-more-btn");
			if (moreBtn) {
				moreBtn.onclick = async () => {
					moreBtn.disabled = true;
					await load(true);
					render();
				};
			}

			container.querySelectorAll(".cust-detail-btn").forEach((btn) => {
				btn.onclick = () =>
					openCustomerDetailModal(rows[Number(btn.getAttribute("data-idx"))]);
			});

			container.querySelectorAll(".cust-edit-btn").forEach((btn) => {
				btn.onclick = () =>
					openCustomerFormModal(rows[Number(btn.getAttribute("data-idx"))]);
			});

			if (canDisable) {
				container.querySelectorAll(".cust-toggle-btn").forEach((btn) => {
					btn.onclick = () =>
						openToggleDisabledModal(rows[Number(btn.getAttribute("data-idx"))]);
				});
			}
		}

		render();
	};
})();
