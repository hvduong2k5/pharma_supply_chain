/* Pharma Supply Chain Portal — Views 11-12: Pharma Batch Balance Report (SCR-REP-001) & Pharmacy Settings (SCR-SET-001) */
(function () {
	const PP = window.PharmaPortal;

	/* 11. SCR-REP-001: Báo cáo tồn kho theo lô dược (Pharma Batch Balance) */
	PP.views.report = async function (container) {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		const parties = await PP.ensureParties();
		const warehouses = (parties && parties.warehouses) || [];

		let filters = {
			warehouse: "",
			days_threshold: "90",
			status: "",
			include_expired: 1,
		};
		let alertBannerHtml = "";
		let reportData = await PP.call(
			"pharma_supply_chain.api.portal.get_batch_balance_report",
			filters
		);

		function exportCsv(rows) {
			const headers = [
				"Mã thuốc",
				"Tên thuốc",
				"Hoạt chất",
				"Số lô",
				"Trạng thái QC",
				"Kho",
				"Hạn dùng",
				"Số ngày còn lại",
				"Số lượng tồn",
				"ĐVT",
			];
			const escapeCsv = (val) => {
				const s = val === null || val === undefined ? "" : String(val);
				return `"${s.replace(/"/g, '""')}"`;
			};
			const lines = [headers.map(escapeCsv).join(",")];
			for (const r of rows) {
				lines.push(
					[
						r.item,
						r.item_name,
						r.active_ingredient,
						r.batch,
						r.raw_status || r.status,
						r.warehouse,
						r.expiry,
						r.days_to_expiry,
						r.qty,
						r.uom,
					]
						.map(escapeCsv)
						.join(",")
				);
			}
			const blob = new Blob(["\uFEFF" + lines.join("\r\n")], {
				type: "text/csv;charset=utf-8;",
			});
			const url = URL.createObjectURL(blob);
			const a = document.createElement("a");
			a.href = url;
			a.download = `pharma_batch_balance_${new Date().toISOString().slice(0, 10)}.csv`;
			document.body.appendChild(a);
			a.click();
			document.body.removeChild(a);
			URL.revokeObjectURL(url);
		}

		function render() {
			const rows = (reportData && reportData.rows) || [];
			const expiredCount = rows.filter(
				(r) => r.days_to_expiry !== null && Number(r.days_to_expiry) <= 0
			).length;
			const urgentCount = rows.filter(
				(r) =>
					r.days_to_expiry !== null &&
					Number(r.days_to_expiry) > 0 &&
					Number(r.days_to_expiry) <= 30
			).length;
			const totalQty = rows.reduce((s, r) => s + Number(r.qty || 0), 0);

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Giám sát &amp; Cấu hình › Báo cáo tồn kho theo lô</div>
						<h1 class="pp-page-title">Báo cáo Tồn kho theo Lô dược (Pharma Batch Balance)</h1>
						<div class="pp-page-subtitle">Giám sát hạn dùng theo ngưỡng 30 / 60 / 90 / 180 ngày, trạng thái chất lượng QC và kích hoạt cảnh báo sớm</div>
					</div>
					<div class="pp-toolbar">
						${
							caps.can_run_alerts
								? `<button type="button" class="pp-btn" id="rep-run-alert">🔔 Chạy cảnh báo cận hạn ngay</button>`
								: ""
						}
						<button type="button" class="pp-btn" id="rep-export-csv">⬇ Xuất CSV</button>
					</div>
				</div>

				${alertBannerHtml}

				<div class="pp-kpi-grid">
					<div class="pp-kpi-card" style="cursor:default;">
						<div class="pp-kpi-label">Số dòng lô tồn khớp lọc</div>
						<div class="pp-kpi-value">${rows.length}</div>
						<div class="pp-kpi-hint">Tổng số lượng: ${PP.fmtNum(totalQty)} đơn vị</div>
					</div>
					<div class="pp-kpi-card" style="cursor:default;">
						<div class="pp-kpi-label">Lô đã hết hạn (≤ 0 ngày)</div>
						<div class="pp-kpi-value" style="color:var(--pp-error);">${expiredCount}</div>
						<div class="pp-kpi-hint">Tự động chặn xuất bán trên mọi kênh</div>
					</div>
					<div class="pp-kpi-card" style="cursor:default;">
						<div class="pp-kpi-label">Khẩn cấp (1 – 30 ngày)</div>
						<div class="pp-kpi-value" style="color:var(--pp-hold);">${urgentCount}</div>
						<div class="pp-kpi-hint">Tự động giao việc (ToDo) cho Quản lý kho</div>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar">
						<div class="pp-field" style="min-width:210px;">
							<label class="pp-label">Kho hàng</label>
							<select id="rep-f-wh" class="pp-select">
								<option value="">Tất cả kho</option>
								${warehouses
									.map(
										(w) =>
											`<option value="${PP.escape(w.name)}" ${
												w.name === filters.warehouse ? "selected" : ""
											}>${PP.escape(w.name)}</option>`
									)
									.join("")}
							</select>
						</div>
						<div class="pp-field" style="min-width:190px;">
							<label class="pp-label">Ngưỡng cảnh báo hạn dùng</label>
							<select id="rep-f-days" class="pp-select">
								<option value="" ${filters.days_threshold === "" ? "selected" : ""}>Tất cả hạn dùng</option>
								<option value="30" ${
									filters.days_threshold === "30" ? "selected" : ""
								}>≤ 30 ngày (Khẩn cấp)</option>
								<option value="60" ${
									filters.days_threshold === "60" ? "selected" : ""
								}>≤ 60 ngày (Cảnh báo)</option>
								<option value="90" ${
									filters.days_threshold === "90" ? "selected" : ""
								}>≤ 90 ngày (Theo dõi)</option>
								<option value="180" ${filters.days_threshold === "180" ? "selected" : ""}>≤ 180 ngày</option>
							</select>
						</div>
						<div class="pp-field" style="min-width:175px;">
							<label class="pp-label">Trạng thái QC</label>
							<select id="rep-f-status" class="pp-select">
								<option value="" ${filters.status === "" ? "selected" : ""}>Tất cả trạng thái</option>
								<option value="Quarantine" ${
									filters.status === "Quarantine" ? "selected" : ""
								}>Quarantine (Cách ly)</option>
								<option value="Released" ${
									filters.status === "Released" ? "selected" : ""
								}>Released (Đã nhả)</option>
								<option value="Hold" ${filters.status === "Hold" ? "selected" : ""}>Hold (Tạm giữ)</option>
								<option value="Recalled" ${
									filters.status === "Recalled" ? "selected" : ""
								}>Recalled (Thu hồi)</option>
							</select>
						</div>
						<label class="pp-check-row" style="height:36px;">
							<input type="checkbox" id="rep-f-exp" ${filters.include_expired ? "checked" : ""} />
							<span>Bao gồm lô đã hết hạn</span>
						</label>
						<button type="button" class="pp-btn pp-btn-primary" id="rep-apply-btn">▶ Lọc báo cáo</button>
					</div>

					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã thuốc</th>
									<th>Tên thuốc &amp; Hoạt chất</th>
									<th>Số lô (Batch)</th>
									<th>Trạng thái QC</th>
									<th>Kho lưu trữ</th>
									<th>Hạn dùng</th>
									<th>Thời hạn còn lại</th>
									<th class="pp-num">Tồn thực tế</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(r) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(r.item)}</strong></td>
											<td>
												<div style="font-weight:600;">${PP.escape(r.item_name)}</div>
												<div class="pp-help">${PP.escape(r.active_ingredient || "—")}</div>
											</td>
											<td><a href="#batches/${PP.escape(r.batch)}" class="pp-mono"><strong>${PP.escape(
														r.batch
													)}</strong></a></td>
											<td>${PP.statusPill(r.raw_status || r.status)}</td>
											<td>${PP.escape(r.warehouse)}</td>
											<td>${PP.fmtDate(r.expiry)}</td>
											<td>${PP.expiryBadge(r.days_to_expiry)}</td>
											<td class="pp-num"><strong>${PP.fmtNum(r.qty)}</strong> ${PP.escape(r.uom || "")}</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="8" class="pp-empty">Không có lô tồn kho nào trong ngưỡng lọc đã chọn.</td></tr>`
								}
							</tbody>
						</table>
					</div>
				</div>
			`;

			document.getElementById("rep-apply-btn").onclick = async () => {
				filters = {
					warehouse: document.getElementById("rep-f-wh").value,
					days_threshold: document.getElementById("rep-f-days").value,
					status: document.getElementById("rep-f-status").value,
					include_expired: document.getElementById("rep-f-exp").checked ? 1 : 0,
				};
				reportData = await PP.call(
					"pharma_supply_chain.api.portal.get_batch_balance_report",
					filters
				);
				render();
			};

			document.getElementById("rep-export-csv").onclick = () => exportCsv(rows);

			const alertBtn = document.getElementById("rep-run-alert");
			if (alertBtn) {
				alertBtn.onclick = async () => {
					alertBtn.disabled = true;
					alertBtn.textContent = "Đang quét cảnh báo...";
					try {
						const res = await PP.call(
							"pharma_supply_chain.alerts.run_expiry_alert_now"
						);
						await PP.refreshBootstrap();
						alertBannerHtml = `
							<div class="pp-alert pp-alert-success">
								<strong>Đã chạy bộ quét cảnh báo cận hạn (Idempotent):</strong>
								Phát hiện <strong>${res.batches_alerted}</strong> lô trong ngưỡng ≤ 90 ngày / hết hạn •
								Tạo mới <strong>${res.notifications_created}</strong> thông báo hệ thống (🔔) và <strong>${res.todos_created}</strong> công việc (ToDo) cho Quản lý kho.
							</div>
						`;
						PP.toast("Đã hoàn tất quét cảnh báo cận hạn.");
						render();
					} catch (err) {
						alertBtn.disabled = false;
						alertBtn.textContent = "🔔 Chạy cảnh báo cận hạn ngay";
						PP.toast(err.message, "error");
					}
				};
			}
		}

		render();
	};

	/* 12. SCR-SET-001: Cấu hình dược phẩm (Pharmacy Settings) */
	PP.views.settings = async function (container) {
		let data = await PP.call("pharma_supply_chain.api.portal.get_pharmacy_settings");
		let msgHtml = "";

		function render() {
			const s = (data && data.settings) || {};
			const warehouses = (data && data.warehouses) || [];

			const whOptions = (selected, allowEmpty = false) =>
				(allowEmpty ? `<option value="">-- Không cấu hình riêng --</option>` : "") +
				warehouses
					.map(
						(w) =>
							`<option value="${PP.escape(w.name)}" ${
								w.name === selected ? "selected" : ""
							}>${PP.escape(w.name)}</option>`
					)
					.join("");

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Giám sát &amp; Cấu hình › Cấu hình dược phẩm</div>
						<h1 class="pp-page-title">Cấu hình Kho &amp; Cảnh báo Dược phẩm (Pharmacy Settings)</h1>
						<div class="pp-page-subtitle">Thiết lập phân tách 3 phân vùng kho chuẩn GSP/GPP. Hệ thống tự động gắn cờ cấm xuất bán trực tiếp đối với Kho Cách Ly và Kho Thu Hồi.</div>
					</div>
				</div>

				${msgHtml}

				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Tham số vận hành chuỗi cung ứng dược</h2>
						<span class="pp-pill pp-pill-info">Chỉ Quản lý kho / Admin</span>
					</div>
					<div class="pp-panel-body">
						<div class="pp-form-grid" style="margin-bottom:16px;">
							<div class="pp-field">
								<label class="pp-label">Kho Cách Ly (Quarantine Warehouse) <span class="pp-req">*</span></label>
								<select id="set-q-wh" class="pp-select">${whOptions(s.quarantine_warehouse)}</select>
								<div class="pp-help">Kho mặc định khi nhập hàng mới chờ QC kiểm định; tự động khóa xuất bán trực tiếp.</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Kho Bán Hàng (Sales Warehouse) <span class="pp-req">*</span></label>
								<select id="set-s-wh" class="pp-select">${whOptions(s.sales_warehouse)}</select>
								<div class="pp-help">Kho thương mại chứa các lô đã duyệt nhả (Released) phục vụ POS &amp; Hóa đơn bán theo FEFO.</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Kho Thu Hồi / Chờ Hủy (Recall / Disposal Warehouse)</label>
								<select id="set-r-wh" class="pp-select">${whOptions(s.return_warehouse, true)}</select>
								<div class="pp-help">Kho cách ly các lô bị thu hồi (Drug Recall) và hàng hết hạn chờ xuất hủy; tự động khóa xuất bán trực tiếp.</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Ngưỡng ngày cảnh báo cận hạn mặc định <span class="pp-req">*</span></label>
								<input type="number" min="1" max="730" id="set-exp-days" class="pp-input" value="${PP.escape(
									s.expiry_alert_days || 90
								)}" />
								<div class="pp-help">Số ngày trước hạn dùng để đưa vào KPI Lô cận hạn trên Tổng quan (mặc định: 90 ngày).</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Thời hạn lưu tệp đơn thuốc riêng tư (ngày)</label>
								<input type="number" min="1" max="3650" id="set-retention-days" class="pp-input" value="${PP.escape(
									s.prescription_retention_days || 365
								)}" />
								<div class="pp-help">Số ngày lưu giữ tệp đơn thuốc để phục vụ kiểm toán và truy xuất (mặc định: 365 ngày).</div>
							</div>
						</div>

						<div style="margin-bottom:16px;display:flex;flex-direction:column;gap:8px;">
							<label class="pp-check-row">
								<input type="checkbox" id="set-allow-pharm-return" ${
									s.allow_pharmacist_sales_return ? "checked" : ""
								} />
								<span>Cho phép Dược sĩ (Pharma Pharmacist) lập Hóa đơn trả hàng (Sales Return) về Kho Thu Hồi / Cách Ly</span>
							</label>
							<label class="pp-check-row">
								<input type="checkbox" id="set-auto-submit-scan" ${s.auto_submit_scan_invoice ? "checked" : ""} />
								<span>Tự động Submit hóa đơn ngay khi tạo từ Phiên quét AI (mặc định tắt để giữ Hóa đơn nháp cho Dược sĩ rà soát)</span>
							</label>
						</div>

						<div style="display:flex;justify-content:flex-end;">
							<button type="button" class="pp-btn pp-btn-primary" id="set-save-btn">💾 Lưu cấu hình dược phẩm</button>
						</div>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title"> Trạng thái kiểm soát các Kho trực thuộc Công ty</h2>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã Kho (Warehouse)</th>
									<th>Vai trò trong chuỗi cung ứng</th>
									<th>Quyền xuất bán thương mại</th>
									<th class="pp-num">Tổng tồn kho hiện tại</th>
								</tr>
							</thead>
							<tbody>
								${warehouses
									.map(
										(w) => `
									<tr>
										<td class="pp-mono"><strong>${PP.escape(w.name)}</strong></td>
										<td>
											${
												w.role_tag === "Quarantine"
													? `<span class="pp-pill pp-pill-quarantine">Kho Cách Ly (Quarantine)</span>`
													: w.role_tag === "Sales"
													? `<span class="pp-pill pp-pill-released">Kho Bán Hàng (Sales)</span>`
													: w.role_tag === "Return"
													? `<span class="pp-pill pp-pill-hold">Kho Thu Hồi / Chờ Hủy</span>`
													: `<span class="pp-pill pp-pill-neutral">Kho thông thường</span>`
											}
										</td>
										<td>
											${
												w.pharma_is_restricted_for_sale
													? `<span class="pp-pill pp-pill-recalled">🔒 Cấm xuất bán trực tiếp</span>`
													: `<span class="pp-pill pp-pill-teal">✓ Được phép xuất bán</span>`
											}
										</td>
										<td class="pp-num"><strong>${PP.fmtNum(w.total_qty)}</strong></td>
									</tr>`
									)
									.join("")}
							</tbody>
						</table>
					</div>
				</div>
			`;

			document.getElementById("set-save-btn").onclick = async () => {
				const btn = document.getElementById("set-save-btn");
				btn.disabled = true;
				msgHtml = "";
				try {
					await PP.call("pharma_supply_chain.api.portal.save_pharmacy_settings", {
						quarantine_warehouse: document.getElementById("set-q-wh").value,
						sales_warehouse: document.getElementById("set-s-wh").value,
						return_warehouse: document.getElementById("set-r-wh").value,
						expiry_alert_days: Number(
							document.getElementById("set-exp-days").value || 90
						),
						allow_pharmacist_sales_return: document.getElementById(
							"set-allow-pharm-return"
						).checked
							? 1
							: 0,
						auto_submit_scan_invoice: document.getElementById("set-auto-submit-scan")
							.checked
							? 1
							: 0,
						prescription_retention_days: Number(
							document.getElementById("set-retention-days").value || 365
						),
					});
					await PP.ensureParties(true);
					await PP.refreshBootstrap();
					data = await PP.call("pharma_supply_chain.api.portal.get_pharmacy_settings");
					msgHtml = `<div class="pp-alert pp-alert-success">Đã lưu cấu hình Pharmacy Settings và đồng bộ cờ hạn chế xuất bán trên các kho.</div>`;
					PP.toast("Đã lưu cấu hình dược phẩm.");
					render();
				} catch (err) {
					btn.disabled = false;
					msgHtml = `<div class="pp-alert pp-alert-error">${PP.escape(
						err.message
					)}</div>`;
					render();
				}
			};
		}

		render();
	};
})();
