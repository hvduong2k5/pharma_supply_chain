/* Pharma Supply Chain Portal — Views 1-3: Overview, Item Catalog, Purchase Receipt */
(function () {
	const PP = window.PharmaPortal;

	/* 1. SCR-OVW-001: Tổng quan dược phẩm */
	PP.views.overview = async function (container) {
		const boot = await PP.refreshBootstrap();
		const kpis = boot.kpis || {};
		const caps = boot.capabilities || {};
		const settings = boot.settings || {};

		const groups = [
			{
				title: "Bán hàng, đơn thuốc & AI",
				subtitle: "Phạm vi chính: Dược sĩ · Quản lý",
				cards: [
					{
						id: "pos",
						title: "Quầy bán lẻ",
						desc: "Xuất bán nhanh theo FEFO tại quầy bán lẻ",
						show: caps.can_sell,
					},
					{
						id: "ai-scan",
						title: "Quét đơn thuốc AI",
						desc: "Gemini Vision / nhận dạng giả lập + gợi ý lô FEFO & tương tác",
						show: caps.can_sell || caps.can_verify_rx,
					},
					{
						id: "prescriptions",
						title: "Đơn thuốc",
						desc: "Quản lý đơn bệnh nhân, tệp riêng tư & xác minh bởi dược sĩ",
						show: caps.can_sell || caps.can_verify_rx,
					},
					{
						id: "sales-invoices",
						title: "Hóa đơn bán hàng",
						desc: "Xuất kho theo lô FEFO & kiểm soát đơn thuốc ETC",
						show: caps.can_sell,
					},
				],
			},
			{
				title: "Danh mục & nhập kho / kiểm soát chất lượng",
				subtitle: "Phạm vi chính: Thủ kho · Quản lý",
				cards: [
					{
						id: "items",
						title: "Danh mục thuốc & vật tư",
						desc: `${
							kpis.active_items_count || 0
						} mặt hàng (OTC, ETC, thiết bị theo sê-ri, vật tư)`,
						show: true,
					},
					{
						id: "purchase-receipts",
						title: "Phiếu nhập kho",
						desc: "Tiếp nhận lô mới mặc định vào kho cách ly",
						show: caps.can_buy_stock,
					},
					{
						id: "batches",
						title: "Quản lý lô thuốc",
						desc: "Tra cứu trạng thái chất lượng, hạn dùng & tồn theo từng kho",
						show: true,
					},
					{
						id: "batch-releases",
						title: "Phiếu duyệt lưu hành",
						desc: "Kiểm định chất lượng & tự động điều chuyển sang kho bán hàng",
						show: caps.can_manage_qc,
					},
				],
			},
			{
				title: "Thu hồi, cấu hình & báo cáo",
				subtitle: "Phạm vi chính: Quản lý · Thủ kho · Dược sĩ",
				cards: [
					{
						id: "report",
						title: "Tồn kho theo lô dược",
						desc: "Theo dõi cận hạn 30/60/90 ngày & phát cảnh báo ngay",
						show: caps.can_view_report,
					},
					{
						id: "drug-recalls",
						title: "Thu hồi lô thuốc",
						desc: "Khóa bán vĩnh viễn một hoặc nhiều lô bị ảnh hưởng",
						show: caps.can_manage_qc,
					},
					{
						id: "settings",
						title: "Cấu hình dược phẩm",
						desc: "Thiết lập 3 kho nghiệp vụ & ngưỡng ngày cảnh báo",
						show: caps.can_edit_settings,
					},
				],
			},
		];

		container.innerHTML = `
			<div class="pp-page-header">
				<div>
					<div class="pp-page-crumb">Trang chủ › Tổng quan dược phẩm</div>
					<h1 class="pp-page-title">Tổng quan dược phẩm</h1>
					<div class="pp-page-subtitle">Trung tâm điều hành chuỗi cung ứng, kiểm soát chất lượng lô và cấp phát thuốc an toàn</div>
				</div>
				<div class="pp-toolbar">
					${
						caps.can_sell
							? `<button class="pp-btn pp-btn-primary" onclick="PharmaPortal.navigate('pos')">⊞ Mở quầy bán lẻ</button>`
							: ""
					}
					${
						caps.can_sell || caps.can_verify_rx
							? `<button class="pp-btn" onclick="PharmaPortal.navigate('ai-scan')">⌖ Quét đơn AI</button>`
							: ""
					}
					${
						caps.can_buy_stock
							? `<button class="pp-btn" onclick="PharmaPortal.navigate('purchase-receipts')">↓ Nhập kho cách ly</button>`
							: ""
					}
				</div>
			</div>

			<div style="font-size:var(--pp-text-sm);font-weight:600;color:var(--pp-muted);margin-bottom:8px;">Theo dõi nhanh</div>
			<div class="pp-kpi-grid">
				<div class="pp-kpi-card" onclick="PharmaPortal.navigate('batches')">
					<div class="pp-kpi-label">Lô cần theo dõi (cách ly / tạm giữ)</div>
					<div class="pp-kpi-value" style="color:var(--pp-warning);">${PP.fmtNum(
						kpis.pending_qc_count
					)}</div>
					<div class="pp-kpi-hint">Đang khóa xuất bán chờ kiểm định hoặc tạm giữ</div>
				</div>
				<div class="pp-kpi-card" onclick="PharmaPortal.navigate('report')">
					<div class="pp-kpi-label">Lô cận hạn / quá hạn (≤ ${settings.expiry_alert_days || 90} ngày)</div>
					<div class="pp-kpi-value" style="color:var(--pp-hold);">${PP.fmtNum(kpis.near_expiry_count)}</div>
					<div class="pp-kpi-hint">Các lô còn tồn dương cần ưu tiên FEFO / xử lý</div>
				</div>
				<div class="pp-kpi-card" onclick="PharmaPortal.navigate('report')">
					<div class="pp-kpi-label">Cảnh báo đang mở</div>
					<div class="pp-kpi-value" style="color:var(--pp-error);">${PP.fmtNum(kpis.open_alerts_count)}</div>
					<div class="pp-kpi-hint">Nhiệm vụ rà soát lô khẩn cấp cho quản lý</div>
				</div>
				<div class="pp-kpi-card" onclick="PharmaPortal.navigate('${
					caps.can_sell || caps.can_verify_rx ? "prescriptions" : "items"
				}')">
					<div class="pp-kpi-label">Đơn thuốc chờ xác minh</div>
					<div class="pp-kpi-value" style="color:var(--pp-primary);">${PP.fmtNum(
						kpis.pending_rx_count
					)}</div>
					<div class="pp-kpi-hint">Cần dược sĩ duyệt trước khi cấp phát ETC</div>
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header">
					<h2 class="pp-panel-title">Cấu trúc 3 kho nghiệp vụ hiện hành</h2>
					${
						caps.can_edit_settings
							? `<button class="pp-btn pp-btn-sm" onclick="PharmaPortal.navigate('settings')">Cấu hình kho →</button>`
							: ""
					}
				</div>
				<div class="pp-panel-body" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;">
					<div style="padding:12px;border:1px solid var(--pp-border);border-radius:6px;background:var(--pp-bg);">
						<div style="display:flex;justify-content:space-between;align-items:center;">
							<strong>Kho cách ly</strong>
							<span class="pp-pill pp-pill-quarantine">Cấm xuất bán</span>
						</div>
						<div class="pp-mono" style="margin-top:6px;">${PP.escape(
							settings.quarantine_warehouse || "Chưa cấu hình"
						)}</div>
					</div>
					<div style="padding:12px;border:1px solid var(--pp-border);border-radius:6px;background:var(--pp-bg);">
						<div style="display:flex;justify-content:space-between;align-items:center;">
							<strong>Kho bán hàng</strong>
							<span class="pp-pill pp-pill-released">Xuất bán FEFO</span>
						</div>
						<div class="pp-mono" style="margin-top:6px;">${PP.escape(
							settings.sales_warehouse || "Chưa cấu hình"
						)}</div>
					</div>
					<div style="padding:12px;border:1px solid var(--pp-border);border-radius:6px;background:var(--pp-bg);">
						<div style="display:flex;justify-content:space-between;align-items:center;">
							<strong>Kho thu hồi / chờ hủy</strong>
							<span class="pp-pill pp-pill-hold">Thu hồi / chờ hủy</span>
						</div>
						<div class="pp-mono" style="margin-top:6px;">${PP.escape(
							settings.return_warehouse ||
								settings.quarantine_warehouse ||
								"Chưa cấu hình"
						)}</div>
					</div>
				</div>
			</div>

			${groups
				.map((g) => {
					const visibleCards = g.cards.filter((c) => c.show);
					if (!visibleCards.length) return "";
					return `
						<div style="margin-top:18px;">
							<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;">
								<h2 style="font-size:15.5px;font-weight:600;margin:0;">${PP.escape(g.title)}</h2>
								<span style="font-size:var(--pp-text-sm);color:var(--pp-muted);">${PP.escape(g.subtitle)}</span>
							</div>
							<div class="pp-shortcut-grid">
								${visibleCards
									.map(
										(c) => `
									<div class="pp-shortcut-card" onclick="PharmaPortal.navigate('${c.id}')">
										<div class="pp-shortcut-title"><span>${PP.escape(c.title)}</span><span>→</span></div>
										<div class="pp-shortcut-desc">${PP.escape(c.desc)}</div>
									</div>`
									)
									.join("")}
							</div>
						</div>
					`;
				})
				.join("")}
		`;
	};

	/* 2. Master Data: Danh mục thuốc & vật tư (Item) */
	PP.views["serial-numbers"] = async function (container, initialSearch = "") {
		let search = initialSearch;
		let warehouse = "";
		let status = "";
		const page = PP.pageState();
		const warehouses = await PP.list("pharma_supply_chain.api.portal.list_warehouses");
		const labels = {
			Active: "Đang trong kho",
			Inactive: "Chưa hoạt động",
			Consumed: "Đã sử dụng",
			Delivered: "Đã giao",
			Expired: "Đã hết hạn",
		};
		async function load(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_serial_numbers", {
				search,
				warehouse,
				status,
				limit: 20,
				start: append ? page.start : 0,
			});
			PP.applyPage(page, res, append);
		}
		function render() {
			container.innerHTML = `
				<div class="pp-page-header"><div><div class="pp-page-crumb">Danh mục &amp; kho › Theo dõi số sê-ri</div><h1 class="pp-page-title">Theo dõi số sê-ri</h1><div class="pp-page-subtitle">Tra cứu từng đơn vị hàng hóa, kho hiện tại và chứng từ nguồn. Số sê-ri và trạng thái được cập nhật bằng chứng từ kho, không sửa thủ công tại đây.</div></div></div>
				<div class="pp-panel"><div class="pp-filter-bar">
					<div class="pp-field"><label class="pp-label">Tìm số sê-ri / mặt hàng / lô</label><input id="serial-search" class="pp-input" value="${PP.escape(
						search
					)}" /></div>
					<div class="pp-field"><label class="pp-label">Kho hiện tại</label><select id="serial-warehouse" class="pp-select"><option value="">Tất cả kho</option>${warehouses
						.map(
							(w) =>
								`<option value="${PP.escape(w.name)}" ${
									w.name === warehouse ? "selected" : ""
								}>${PP.escape(w.name)}</option>`
						)
						.join("")}</select></div>
					<div class="pp-field"><label class="pp-label">Trạng thái</label><select id="serial-status" class="pp-select"><option value="">Tất cả trạng thái</option>${Object.entries(
						labels
					)
						.map(
							([key, label]) =>
								`<option value="${key}" ${
									key === status ? "selected" : ""
								}>${label}</option>`
						)
						.join(
							""
						)}</select></div><button class="pp-btn" id="serial-filter">Lọc</button>
				</div><div class="pp-panel-body"><div id="serial-error"></div><p class="pp-help">Hiển thị ${
					page.rows.length
				} / ${
				page.total
			} số sê-ri</p><div class="pp-table-wrap"><table class="pp-table"><thead><tr><th>Số sê-ri</th><th>Mặt hàng</th><th>Kho hiện tại</th><th>Lô</th><th>Trạng thái</th><th>Chứng từ nguồn</th></tr></thead><tbody>${
				page.rows
					.map(
						(row) => `<tr>
					<td class="pp-mono">${PP.escape(row.name)}</td><td>${PP.escape(
							row.item_code
						)}<div class="pp-help">${PP.escape(
							row.item_name || ""
						)}</div></td><td>${PP.escape(row.warehouse || "—")}</td><td>${PP.escape(
							row.batch_no || "—"
						)}</td><td>${PP.escape(
							labels[row.status] || row.status || "—"
						)}</td><td>${PP.escape(row.reference_doctype || "")} ${PP.escape(
							row.reference_name || "—"
						)}<div class="pp-help">${PP.fmtDate(row.posting_date)}</div></td>
				</tr>`
					)
					.join("") ||
				'<tr><td colspan="6" class="pp-empty">Không có số sê-ri phù hợp.</td></tr>'
			}</tbody></table></div>${PP.moreButtonHtml(page, "serial-more")}</div></div>`;
			const run = async (append) => {
				try {
					await load(append);
					render();
				} catch (err) {
					document.getElementById(
						"serial-error"
					).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
						err.message
					)}</div>`;
				}
			};
			document.getElementById("serial-filter").onclick = () => {
				search = document.getElementById("serial-search").value.trim();
				warehouse = document.getElementById("serial-warehouse").value;
				status = document.getElementById("serial-status").value;
				return run(false);
			};
			const more = document.getElementById("serial-more");
			if (more) more.onclick = () => run(true);
		}
		await load();
		render();
	};
	PP.views.items = async function (container, initialSearch = "", materialsOnly = false) {
		const caps = PP.state.boot.capabilities || {};
		const NON_DRUG_GROUPS = new Set(["Thiết bị y tế", "Vật tư y tế"]);
		let searchVal = initialSearch || "";
		let groupVal = "";
		let prescriptionVal = "";
		const page = PP.pageState();
		let parties = { item_groups: [] };

		async function load(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_items", {
				search: searchVal,
				item_group: groupVal,
				prescription_filter: prescriptionVal,
				materials_only: materialsOnly ? 1 : 0,
				limit: 20,
				start: append ? page.start : 0,
			});
			if (!append) page.rows = [];
			PP.applyPage(page, res, append);
		}

		function renderList() {
			const hasActiveFilter = Boolean(searchVal || groupVal || prescriptionVal);
			const rxLabel =
				prescriptionVal === "etc"
					? "Thuốc kê đơn (ETC)"
					: prescriptionVal === "otc"
					? "Thuốc không kê đơn (OTC)"
					: "Tất cả";
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; kho › ${
							materialsOnly ? "Quản lý vật tư" : "Danh mục thuốc &amp; vật tư"
						}</div>
						<h1 class="pp-page-title">${
							materialsOnly
								? "Quản lý vật tư &amp; thiết bị y tế"
								: "Danh mục thuốc &amp; vật tư"
						}</h1>
						<div class="pp-page-subtitle">${
							materialsOnly
								? "Quản lý vật tư, thiết bị y tế, giá và tồn kho theo lô hoặc số sê-ri"
								: "Quản lý thông tin hoạt chất, hàm lượng, số đăng ký, phân loại ETC/OTC, quản lý lô &amp; sê-ri"
						}</div>
					</div>
					<div class="pp-toolbar">
						${
							caps.can_manage_items
								? `<button class="pp-btn pp-btn-primary" id="pp-new-item-btn">+ Tạo mặt hàng mới</button>`
								: ""
						}
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="flex-wrap:wrap;gap:10px;align-items:flex-end;">
						<div class="pp-field" style="min-width:240px;">
							<label class="pp-label">Tìm kiếm</label>
							<input type="text" id="pp-item-search" class="pp-input" placeholder="Mã thuốc, tên, hoạt chất, số ĐK..." value="${PP.escape(
								searchVal
							)}" />
						</div>
						<div class="pp-field" style="min-width:190px;${materialsOnly ? "display:none;" : ""}">
							<label class="pp-label">Phân loại thuốc</label>
							<select id="pp-item-rx-filter" class="pp-select">
								<option value="" ${prescriptionVal === "" ? "selected" : ""}>Tất cả</option>
								<option value="etc" ${prescriptionVal === "etc" ? "selected" : ""}>Thuốc kê đơn (ETC)</option>
								<option value="otc" ${
									prescriptionVal === "otc" ? "selected" : ""
								}>Thuốc không kê đơn (OTC)</option>
							</select>
						</div>
						<div class="pp-field" style="min-width:200px;">
							<label class="pp-label">Nhóm hàng</label>
							<select id="pp-item-group-filter" class="pp-select">
								<option value="">Tất cả nhóm hàng</option>
								${(parties.item_groups || [])
									.filter((g) => !materialsOnly || NON_DRUG_GROUPS.has(g))
									.map(
										(g) =>
											`<option value="${PP.escape(g)}" ${
												g === groupVal ? "selected" : ""
											}>${PP.escape(g)}</option>`
									)
									.join("")}
							</select>
						</div>
						<div style="display:flex;gap:8px;align-items:center;">
							<button class="pp-btn" id="pp-item-filter-btn">Lọc</button>
							${hasActiveFilter ? `<button class="pp-btn" id="pp-item-reset-btn">Xóa lọc</button>` : ""}
						</div>
					</div>
					<div style="padding:8px 16px;border-bottom:1px solid var(--pp-border);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
						<span class="pp-help">Hiển thị <strong>${page.rows.length}</strong> / <strong>${
				page.total
			}</strong> mặt hàng${
				hasActiveFilter
					? ` · Bộ lọc: <strong>${PP.escape(rxLabel)}</strong>${
							groupVal ? ` · Nhóm: <strong>${PP.escape(groupVal)}</strong>` : ""
					  }${
							searchVal
								? ` · Từ khóa: <strong>"${PP.escape(searchVal)}"</strong>`
								: ""
					  }`
					: ""
			}</span>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã hàng</th>
									<th>Tên thuốc / vật tư</th>
									<th>Hoạt chất &amp; hàm lượng</th>
									<th>Phân loại &amp; theo dõi</th>
									<th class="pp-num">Tồn kho bán</th>
									<th class="pp-num">Tồn cách ly</th>
									<th class="pp-num">Giá bán</th>
									<th></th>
								</tr>
							</thead>
							<tbody>
								${
									page.rows.length
										? page.rows
												.map((it, idx) => {
													const badges = [];
													if (NON_DRUG_GROUPS.has(it.item_group)) {
														badges.push(
															`<span class="pp-pill pp-pill-neutral">${PP.escape(
																it.item_group
															)}</span>`
														);
													} else if (it.pharma_is_prescription_drug) {
														badges.push(
															`<span class="pp-pill pp-pill-quarantine">ETC</span>`
														);
													} else {
														badges.push(
															`<span class="pp-pill pp-pill-teal">OTC</span>`
														);
													}
													if (it.has_batch_no)
														badges.push(
															`<span class="pp-pill pp-pill-neutral">Theo lô</span>`
														);
													if (it.has_serial_no)
														badges.push(
															`<span class="pp-pill pp-pill-info">Theo sê-ri</span>`
														);
													return `
														<tr class="pp-clickable" data-item-idx="${idx}">
															<td class="pp-mono"><strong>${PP.escape(it.item_code)}</strong></td>
															<td>
																<div style="font-weight:600;">${PP.escape(it.item_name)}</div>
																<div class="pp-help">${PP.escape(it.item_group || "")} · ĐVT: ${PP.escape(it.stock_uom)}</div>
															</td>
															<td>
																<div>${PP.escape(it.pharma_active_ingredient || "—")} ${PP.escape(it.pharma_strength || "")}</div>
																<div class="pp-help">${PP.escape(it.pharma_registration_number || "")}</div>
															</td>
															<td><div style="display:flex;gap:4px;flex-wrap:wrap;">${badges.join("")}</div></td>
															<td class="pp-num"><strong>${PP.fmtNum(it.sales_qty)}</strong> ${PP.escape(it.stock_uom)}</td>
															<td class="pp-num">${PP.fmtNum(it.quarantine_qty)} ${PP.escape(it.stock_uom)}</td>
															<td class="pp-num">${PP.fmtMoney(it.sell_rate)}</td>
															<td class="pp-num"><button class="pp-btn pp-btn-sm">Chi tiết</button>${
																caps.can_manage_items
																	? ` <button type="button" class="pp-btn pp-btn-sm pp-btn-danger pp-item-del" data-code="${PP.escape(
																			it.item_code
																	  )}">Xóa</button>`
																	: ""
															}</td>
														</tr>
													`;
												})
												.join("")
										: `<tr><td colspan="8" class="pp-empty">${
												hasActiveFilter
													? `Không có mặt hàng nào khớp bộ lọc hiện tại (${PP.escape(
															rxLabel
													  )}).`
													: "Không tìm thấy mặt hàng phù hợp."
										  }</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${PP.moreButtonHtml(page, "pp-item-more")}
				</div>
			`;

			const applyFilters = async () => {
				searchVal = document.getElementById("pp-item-search").value.trim();
				groupVal = document.getElementById("pp-item-group-filter").value;
				prescriptionVal = document.getElementById("pp-item-rx-filter").value;
				await load(false);
				renderList();
			};
			document.getElementById("pp-item-filter-btn").onclick = applyFilters;
			document.getElementById("pp-item-rx-filter").onchange = applyFilters;
			document.getElementById("pp-item-group-filter").onchange = applyFilters;
			document.getElementById("pp-item-search").onkeydown = (e) => {
				if (e.key === "Enter") applyFilters();
			};

			const resetBtn = document.getElementById("pp-item-reset-btn");
			if (resetBtn) {
				resetBtn.onclick = async () => {
					searchVal = "";
					groupVal = "";
					prescriptionVal = "";
					await load(false);
					renderList();
				};
			}

			const moreBtn = document.getElementById("pp-item-more");
			if (moreBtn)
				moreBtn.onclick = async () => {
					moreBtn.disabled = true;
					await load(true);
					renderList();
				};

			const newBtn = document.getElementById("pp-new-item-btn");
			if (newBtn) newBtn.onclick = () => openItemModal(null);

			container.querySelectorAll("tr[data-item-idx]").forEach((tr) => {
				tr.onclick = () =>
					openItemModal(page.rows[Number(tr.getAttribute("data-item-idx"))]);
			});

			container.querySelectorAll(".pp-item-del").forEach((btn) => {
				btn.onclick = (ev) => {
					ev.stopPropagation();
					const code = btn.getAttribute("data-code");
					PP.openModal({
						title: `Xóa mặt hàng — ${code}`,
						bodyHtml: `
							<div id="pp-item-del-err"></div>
							<div class="pp-alert pp-alert-warning">Xóa vĩnh viễn mặt hàng <strong>${PP.escape(
								code
							)}</strong> khỏi danh mục? Hành động này không hoàn tác được. Mặt hàng còn tồn kho hoặc đang được chứng từ tham chiếu sẽ bị từ chối xóa.</div>
						`,
						footerHtml: `
							<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
							<button type="button" class="pp-btn pp-btn-danger" id="pp-item-del-confirm">✕ Xác nhận xóa</button>
						`,
						onMount() {
							document.getElementById("pp-item-del-confirm").onclick = async () => {
								const errBox = document.getElementById("pp-item-del-err");
								const confirmBtn = document.getElementById("pp-item-del-confirm");
								errBox.innerHTML = "";
								confirmBtn.disabled = true;
								try {
									await PP.call(
										"pharma_supply_chain.api.portal.delete_catalog_item",
										{ name: code }
									);
									PP.closeModal();
									PP.toast(`Đã xóa mặt hàng ${code}.`);
									await load(false);
									renderList();
								} catch (err) {
									confirmBtn.disabled = false;
									errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
										err.message
									)}</div>`;
								}
							};
						},
					});
				};
			});
		}

		async function openItemModal(item) {
			const isEdit = Boolean(item);
			const ro = caps.can_manage_items ? "" : "disabled";
			const it = item || {
				item_code: "",
				item_name: "",
				item_group: materialsOnly
					? "Vật tư y tế"
					: (parties.item_groups || [])[0] || "Thuốc không kê đơn (OTC)",
				stock_uom: materialsOnly ? "Cái" : "Viên",
				has_batch_no: 1,
				has_expiry_date: 1,
				has_serial_no: 0,
				pharma_is_prescription_drug: 0,
				buy_rate: 1000,
				sell_rate: 1500,
			};
			const dosageOpts = [
				"",
				"Tablet",
				"Capsule",
				"Syrup",
				"Injection",
				"Cream",
				"Ointment",
				"Drops",
				"Medical Device",
				"Medical Supply",
				"Other",
			];
			const storageOpts = [
				"",
				"Ambient",
				"Cool (15-25 C)",
				"Refrigerated (2-8 C)",
				"Frozen",
				"Protect from Light",
			];
			const optionLabels = {
				Tablet: "Viên nén",
				Capsule: "Viên nang",
				Syrup: "Siro",
				Injection: "Thuốc tiêm",
				Cream: "Kem",
				Ointment: "Thuốc mỡ",
				Drops: "Thuốc nhỏ giọt",
				"Medical Device": "Thiết bị y tế",
				"Medical Supply": "Vật tư y tế",
				Other: "Khác",
				Ambient: "Nhiệt độ môi trường",
				"Cool (15-25 C)": "Nơi mát (15–25 °C)",
				"Refrigerated (2-8 C)": "Bảo quản lạnh (2–8 °C)",
				Frozen: "Đông lạnh",
				"Protect from Light": "Tránh ánh sáng",
			};
			const curStorage = (it.pharma_storage_condition || "").trim();
			const isCustomStorage = Boolean(curStorage) && !storageOpts.includes(curStorage);
			const uomSummary = (it.uoms || [])
				.map((u) => `${u.uom} = ${u.conversion_factor}`)
				.join(" · ");

			const [groupInit, uomInit] = await Promise.all([
				PP.call("pharma_supply_chain.api.catalog_masters.search_item_groups", {
					query: "",
					limit: 20,
					offset: 0,
					leaf_only: 1,
				}).catch(() => ({
					items: (parties.item_groups || []).map((g) => ({
						name: g,
						item_group_name: g,
					})),
					total: (parties.item_groups || []).length,
					has_more: false,
				})),
				PP.call("pharma_supply_chain.api.catalog_masters.search_uoms", {
					query: "",
					limit: 20,
					offset: 0,
				}).catch(() => ({
					items: (parties.uoms || ["Viên", "Vỉ", "Hộp", "Cái"]).map((u) => ({
						name: u,
						uom_name: u,
					})),
					total: (parties.uoms || []).length,
					has_more: false,
				})),
			]);

			const groupState = {
				query: "",
				items: (groupInit && groupInit.items) || [],
				total: Number((groupInit && groupInit.total) || 0),
				has_more: Boolean(groupInit && groupInit.has_more),
				selected: it.item_group || "",
			};
			const uomState = {
				query: "",
				items: (uomInit && uomInit.items) || [],
				total: Number((uomInit && uomInit.total) || 0),
				has_more: Boolean(uomInit && uomInit.has_more),
				selected: it.stock_uom || "Viên",
			};

			function renderGroupOpts() {
				const list = groupState.items.slice();
				if (groupState.selected && !list.some((g) => g.name === groupState.selected)) {
					list.unshift({
						name: groupState.selected,
						item_group_name: groupState.selected,
					});
				}
				if (!list.length)
					return `<option value="">-- Không tìm thấy nhóm hàng --</option>`;
				return list
					.map(
						(g) =>
							`<option value="${PP.escape(g.name)}" ${
								g.name === groupState.selected ? "selected" : ""
							}>${PP.escape(g.item_group_name || g.name)}</option>`
					)
					.join("");
			}

			function renderUomOpts() {
				const list = uomState.items.slice();
				if (uomState.selected && !list.some((u) => u.name === uomState.selected)) {
					list.unshift({ name: uomState.selected, uom_name: uomState.selected });
				}
				if (!list.length) return `<option value="">-- Không tìm thấy ĐVT --</option>`;
				return list
					.map(
						(u) =>
							`<option value="${PP.escape(u.name)}" ${
								u.name === uomState.selected ? "selected" : ""
							}>${PP.escape(u.uom_name || u.name)}</option>`
					)
					.join("");
			}

			const canCreateGroup = Boolean(caps.can_manage_item_groups && !ro);
			const canCreateUom = Boolean(caps.can_manage_uoms && !isEdit && !ro);

			PP.openModal({
				title: isEdit
					? `Biểu mẫu mặt hàng — ${it.item_code}`
					: "Tạo mặt hàng dược / vật tư mới",
				large: true,
				bodyHtml: `
					<div id="pp-item-modal-err"></div>
					<div class="pp-form-grid">
						<div class="pp-field">
							<label class="pp-label">Mã hàng <span class="pp-req">*</span></label>
							<input id="f-item-code" class="pp-input pp-mono" value="${PP.escape(it.item_code)}" ${
					isEdit ? "readonly" : ro
				} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Tên thuốc / vật tư <span class="pp-req">*</span></label>
							<input id="f-item-name" class="pp-input" value="${PP.escape(it.item_name)}" ${ro} />
						</div>
						<div class="pp-field">
							<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
								<label class="pp-label">Nhóm hàng</label>
								${
									canCreateGroup
										? `<button type="button" class="pp-btn pp-btn-sm" id="f-ig-toggle-qc">＋ Tạo nhóm</button>`
										: ""
								}
							</div>
							${
								!ro
									? `<div style="display:flex;gap:4px;margin-bottom:4px;">
										<input type="search" id="f-ig-search" class="pp-input" placeholder="Tìm nhóm hàng..." />
										<button type="button" class="pp-btn pp-btn-sm" id="f-ig-more" style="display:${
											groupState.has_more ? "inline-flex" : "none"
										};white-space:nowrap;">Tải thêm</button>
									</div>`
									: ""
							}
							<select id="f-item-group" class="pp-select" ${ro}>
								${renderGroupOpts()}
							</select>
							<div class="pp-help" id="f-ig-hint">Hiển thị ${groupState.items.length}/${
					groupState.total
				} nhóm hàng</div>
							${
								canCreateGroup
									? `<div id="f-ig-qc-box" style="display:none;margin-top:6px;padding:8px;border:1px solid var(--pp-border);border-radius:8px;background:var(--pp-bg);">
										<div style="display:flex;gap:6px;">
											<input type="text" id="f-ig-qc-name" class="pp-input" placeholder="Nhập tên nhóm hàng mới..." />
											<button type="button" class="pp-btn pp-btn-sm pp-btn-primary" id="f-ig-qc-save">Lưu</button>
											<button type="button" class="pp-btn pp-btn-sm" id="f-ig-qc-cancel">Hủy</button>
										</div>
										<div id="f-ig-qc-err" class="pp-help" style="color:var(--pp-danger);margin-top:4px;"></div>
									</div>`
									: ""
							}
						</div>
						<div class="pp-field">
							<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
								<label class="pp-label">Đơn vị tính tồn kho</label>
								${
									canCreateUom
										? `<button type="button" class="pp-btn pp-btn-sm" id="f-uom-toggle-qc">＋ Tạo ĐVT</button>`
										: ""
								}
							</div>
							${
								!isEdit && !ro
									? `<div style="display:flex;gap:4px;margin-bottom:4px;">
										<input type="search" id="f-uom-search" class="pp-input" placeholder="Tìm đơn vị tính..." />
										<button type="button" class="pp-btn pp-btn-sm" id="f-uom-more" style="display:${
											uomState.has_more ? "inline-flex" : "none"
										};white-space:nowrap;">Tải thêm</button>
									</div>`
									: ""
							}
							<select id="f-item-uom" class="pp-select" ${isEdit ? "disabled" : ro}>
								${renderUomOpts()}
							</select>
							<div class="pp-help" id="f-uom-hint">${
								uomSummary
									? `Quy đổi hiện tại: ${PP.escape(uomSummary)}`
									: `Hiển thị ${uomState.items.length}/${uomState.total} đơn vị tính`
							}</div>
							${
								canCreateUom
									? `<div id="f-uom-qc-box" style="display:none;margin-top:6px;padding:8px;border:1px solid var(--pp-border);border-radius:8px;background:var(--pp-bg);">
										<div style="display:flex;gap:6px;">
											<input type="text" id="f-uom-qc-name" class="pp-input" placeholder="Nhập tên ĐVT mới (VD: Tuýp, Lọ)..." />
											<button type="button" class="pp-btn pp-btn-sm pp-btn-primary" id="f-uom-qc-save">Lưu</button>
											<button type="button" class="pp-btn pp-btn-sm" id="f-uom-qc-cancel">Hủy</button>
										</div>
										<div id="f-uom-qc-err" class="pp-help" style="color:var(--pp-danger);margin-top:4px;"></div>
									</div>`
									: ""
							}
						</div>
						<div class="pp-field">
							<label class="pp-label">Hoạt chất</label>
							<input id="f-item-ing" class="pp-input" value="${PP.escape(
								it.pharma_active_ingredient || ""
							)}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Hàm lượng</label>
							<input id="f-item-str" class="pp-input" value="${PP.escape(it.pharma_strength || "")}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Dạng bào chế</label>
							<select id="f-item-dosage" class="pp-select" ${ro}>
								${dosageOpts
									.map(
										(o) =>
											`<option value="${PP.escape(o)}" ${
												o === (it.pharma_dosage_form || "")
													? "selected"
													: ""
											}>${PP.escape(
												optionLabels[o] || o || "— Chọn —"
											)}</option>`
									)
									.join("")}
							</select>
						</div>
						<div class="pp-field">
							<label class="pp-label">Số đăng ký lưu hành</label>
							<input id="f-item-reg" class="pp-input" value="${PP.escape(
								it.pharma_registration_number || ""
							)}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Điều kiện bảo quản</label>
							<select id="f-item-storage" class="pp-select" ${ro}>
								${storageOpts
									.map(
										(o) =>
											`<option value="${PP.escape(o)}" ${
												!isCustomStorage && o === curStorage
													? "selected"
													: ""
											}>${PP.escape(
												optionLabels[o] || o || "— Chọn —"
											)}</option>`
									)
									.join("")}
								<option value="__other__" ${isCustomStorage ? "selected" : ""}>Khác (nhập tay)...</option>
							</select>
							<input type="text" id="f-item-storage-other" class="pp-input" style="margin-top:6px;display:${
								isCustomStorage ? "block" : "none"
							};" placeholder="Nhập mô tả điều kiện bảo quản (VD: Bảo quản dưới 30°C, tránh ẩm)..." value="${PP.escape(
					isCustomStorage ? curStorage : ""
				)}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Nhà sản xuất</label>
							<input id="f-item-mfg" class="pp-input" value="${PP.escape(
								it.pharma_manufacturer_name || ""
							)}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Giá mua chuẩn (VND)</label>
							<input type="number" id="f-item-buy" class="pp-input" value="${Number(it.buy_rate || 0)}" ${ro} />
						</div>
						<div class="pp-field">
							<label class="pp-label">Giá bán lẻ chuẩn (VND)</label>
							<input type="number" id="f-item-sell" class="pp-input" value="${Number(
								it.sell_rate || 0
							)}" ${ro} />
						</div>
						<div class="pp-col-span-2" style="display:flex;gap:18px;flex-wrap:wrap;padding-top:6px;">
							<label class="pp-check-row"><input type="checkbox" id="f-item-etc" ${
								it.pharma_is_prescription_drug ? "checked" : ""
							} ${ro} /> Thuốc kê đơn (ETC)</label>
							<div class="pp-field">
								<label class="pp-label">Theo dõi hàng hóa <span class="pp-req">*</span></label>
								<select id="f-item-tracking" class="pp-select" required ${
									isEdit && (it.has_batch_no || it.has_serial_no)
										? "disabled"
										: ro
								}>
									<option value="">— Chọn cách theo dõi —</option>
									<option value="batch" ${it.has_batch_no && !it.has_serial_no ? "selected" : ""}>Lô</option>
									<option value="serial" ${it.has_serial_no && !it.has_batch_no ? "selected" : ""}>Số sê-ri</option>
									${
										it.has_batch_no && it.has_serial_no
											? '<option value="legacy" selected>Lô &amp; sê-ri (dữ liệu cũ, giữ nguyên)</option>'
											: ""
									}
								</select>
								${
									isEdit
										? '<div class="pp-help">Không tự đổi cách theo dõi đã có. Mặt hàng chưa theo dõi cần chọn lô/sê-ri; ERPNext kiểm tra khả năng thay đổi theo lịch sử tồn kho.</div>'
										: ""
								}
							</div>
							<label class="pp-check-row"><input type="checkbox" id="f-item-exp" ${
								it.has_expiry_date ? "checked" : ""
							} ${isEdit ? "disabled" : ro} /> Có hạn dùng</label>
						</div>
					</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					${
						caps.can_manage_items
							? `<button class="pp-btn pp-btn-primary" id="f-item-save-btn">Lưu mặt hàng</button>`
							: ""
					}
				`,
				onMount() {
					const storageSel = document.getElementById("f-item-storage");
					const storageOther = document.getElementById("f-item-storage-other");
					if (storageSel && storageOther) {
						storageSel.onchange = () => {
							const isOther = storageSel.value === "__other__";
							storageOther.style.display = isOther ? "block" : "none";
							if (isOther) storageOther.focus();
						};
					}

					// Searchable Item Group picker + inline quick-create
					const igSearch = document.getElementById("f-ig-search");
					const igSel = document.getElementById("f-item-group");
					const igMore = document.getElementById("f-ig-more");
					const igHint = document.getElementById("f-ig-hint");
					async function loadGroups(append = false) {
						const res = await PP.call(
							"pharma_supply_chain.api.catalog_masters.search_item_groups",
							{
								query: groupState.query.trim(),
								limit: 20,
								offset: append ? groupState.items.length : 0,
								leaf_only: 1,
							}
						);
						const next = (res && res.items) || [];
						if (append) {
							const seen = new Set(groupState.items.map((g) => g.name));
							groupState.items = [
								...groupState.items,
								...next.filter((g) => !seen.has(g.name)),
							];
						} else {
							groupState.items = next;
						}
						groupState.total = Number((res && res.total) || groupState.items.length);
						groupState.has_more = Boolean(res && res.has_more);
						if (igSel) {
							igSel.innerHTML = renderGroupOpts();
							if (groupState.selected) igSel.value = groupState.selected;
						}
						if (igHint) {
							igHint.textContent =
								groupState.total === 0
									? `Không tìm thấy nhóm hàng khớp "${groupState.query}".`
									: `Hiển thị ${groupState.items.length}/${groupState.total} nhóm hàng`;
						}
						if (igMore) {
							igMore.style.display = groupState.has_more ? "inline-flex" : "none";
							igMore.disabled = false;
						}
					}
					if (igSel) {
						igSel.onchange = () => {
							groupState.selected = igSel.value;
						};
					}
					if (igSearch) {
						let t = null;
						igSearch.oninput = () => {
							groupState.query = igSearch.value;
							clearTimeout(t);
							t = setTimeout(() => loadGroups(false).catch(() => {}), 250);
						};
					}
					if (igMore) {
						igMore.onclick = () => {
							igMore.disabled = true;
							loadGroups(true).catch(() => {
								igMore.disabled = false;
							});
						};
					}
					const igToggleQc = document.getElementById("f-ig-toggle-qc");
					const igQcBox = document.getElementById("f-ig-qc-box");
					if (igToggleQc && igQcBox) {
						igToggleQc.onclick = () => {
							const show = igQcBox.style.display === "none";
							igQcBox.style.display = show ? "block" : "none";
							if (show) {
								const inp = document.getElementById("f-ig-qc-name");
								if (inp) {
									inp.value = groupState.query.trim();
									inp.focus();
								}
							}
						};
						document.getElementById("f-ig-qc-cancel").onclick = () => {
							igQcBox.style.display = "none";
						};
						document.getElementById("f-ig-qc-save").onclick = async () => {
							const errEl = document.getElementById("f-ig-qc-err");
							const inp = document.getElementById("f-ig-qc-name");
							const name = inp.value.trim();
							errEl.textContent = "";
							if (!name) {
								errEl.textContent = "Vui lòng nhập tên nhóm hàng.";
								return;
							}
							try {
								const created = await PP.call(
									"pharma_supply_chain.api.catalog_masters.create_item_group",
									{ payload: { item_group_name: name } }
								);
								groupState.items = [
									created,
									...groupState.items.filter((g) => g.name !== created.name),
								];
								groupState.total += 1;
								groupState.selected = created.name;
								if (igSel) {
									igSel.innerHTML = renderGroupOpts();
									igSel.value = created.name;
								}
								if (igHint)
									igHint.textContent = `Hiển thị ${groupState.items.length}/${groupState.total} nhóm hàng`;
								igQcBox.style.display = "none";
								PP.toast(`Đã tạo nhóm hàng ${created.item_group_name}.`);
							} catch (err) {
								errEl.textContent = err.message;
							}
						};
					}

					// Searchable UOM picker + inline quick-create
					const uomSearch = document.getElementById("f-uom-search");
					const uomSel = document.getElementById("f-item-uom");
					const uomMore = document.getElementById("f-uom-more");
					const uomHint = document.getElementById("f-uom-hint");
					async function loadUoms(append = false) {
						const res = await PP.call(
							"pharma_supply_chain.api.catalog_masters.search_uoms",
							{
								query: uomState.query.trim(),
								limit: 20,
								offset: append ? uomState.items.length : 0,
							}
						);
						const next = (res && res.items) || [];
						if (append) {
							const seen = new Set(uomState.items.map((u) => u.name));
							uomState.items = [
								...uomState.items,
								...next.filter((u) => !seen.has(u.name)),
							];
						} else {
							uomState.items = next;
						}
						uomState.total = Number((res && res.total) || uomState.items.length);
						uomState.has_more = Boolean(res && res.has_more);
						if (uomSel) {
							uomSel.innerHTML = renderUomOpts();
							if (uomState.selected) uomSel.value = uomState.selected;
						}
						if (uomHint && !uomSummary) {
							uomHint.textContent =
								uomState.total === 0
									? `Không tìm thấy ĐVT khớp "${uomState.query}".`
									: `Hiển thị ${uomState.items.length}/${uomState.total} đơn vị tính`;
						}
						if (uomMore) {
							uomMore.style.display = uomState.has_more ? "inline-flex" : "none";
							uomMore.disabled = false;
						}
					}
					if (uomSel) {
						uomSel.onchange = () => {
							uomState.selected = uomSel.value;
						};
					}
					if (uomSearch) {
						let t = null;
						uomSearch.oninput = () => {
							uomState.query = uomSearch.value;
							clearTimeout(t);
							t = setTimeout(() => loadUoms(false).catch(() => {}), 250);
						};
					}
					if (uomMore) {
						uomMore.onclick = () => {
							uomMore.disabled = true;
							loadUoms(true).catch(() => {
								uomMore.disabled = false;
							});
						};
					}
					const uomToggleQc = document.getElementById("f-uom-toggle-qc");
					const uomQcBox = document.getElementById("f-uom-qc-box");
					if (uomToggleQc && uomQcBox) {
						uomToggleQc.onclick = () => {
							const show = uomQcBox.style.display === "none";
							uomQcBox.style.display = show ? "block" : "none";
							if (show) {
								const inp = document.getElementById("f-uom-qc-name");
								if (inp) {
									inp.value = uomState.query.trim();
									inp.focus();
								}
							}
						};
						document.getElementById("f-uom-qc-cancel").onclick = () => {
							uomQcBox.style.display = "none";
						};
						document.getElementById("f-uom-qc-save").onclick = async () => {
							const errEl = document.getElementById("f-uom-qc-err");
							const inp = document.getElementById("f-uom-qc-name");
							const name = inp.value.trim();
							errEl.textContent = "";
							if (!name) {
								errEl.textContent = "Vui lòng nhập tên đơn vị tính.";
								return;
							}
							try {
								const created = await PP.call(
									"pharma_supply_chain.api.catalog_masters.create_uom",
									{ payload: { uom_name: name } }
								);
								uomState.items = [
									created,
									...uomState.items.filter((u) => u.name !== created.name),
								];
								uomState.total += 1;
								uomState.selected = created.name;
								if (uomSel) {
									uomSel.innerHTML = renderUomOpts();
									uomSel.value = created.name;
								}
								if (uomHint && !uomSummary)
									uomHint.textContent = `Hiển thị ${uomState.items.length}/${uomState.total} đơn vị tính`;
								uomQcBox.style.display = "none";
								PP.toast(`Đã tạo đơn vị tính ${created.uom_name}.`);
							} catch (err) {
								errEl.textContent = err.message;
							}
						};
					}

					const saveBtn = document.getElementById("f-item-save-btn");
					if (!saveBtn) return;
					saveBtn.onclick = async () => {
						document.getElementById("pp-item-modal-err").innerHTML = "";
						let storageVal = document.getElementById("f-item-storage").value;
						if (storageVal === "__other__") {
							storageVal = (
								document.getElementById("f-item-storage-other").value || ""
							).trim();
							if (!storageVal) {
								document.getElementById(
									"pp-item-modal-err"
								).innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng nhập mô tả điều kiện bảo quản khi chọn "Khác".</div>`;
								return;
							}
						}
						saveBtn.disabled = true;
						try {
							const tracking = document.getElementById("f-item-tracking").value;
							if (!["batch", "serial", "legacy"].includes(tracking))
								throw new Error("Vui lòng chọn cách theo dõi: Lô hoặc Số sê-ri.");
							const itemGroup = document.getElementById("f-item-group").value;
							if (materialsOnly && !NON_DRUG_GROUPS.has(itemGroup))
								throw new Error(
									"Vui lòng chọn nhóm Vật tư y tế hoặc Thiết bị y tế."
								);
							const payload = {
								item_code: document.getElementById("f-item-code").value.trim(),
								item_name: document.getElementById("f-item-name").value.trim(),
								item_group: document.getElementById("f-item-group").value,
								stock_uom: document.getElementById("f-item-uom").value,
								pharma_active_ingredient: document
									.getElementById("f-item-ing")
									.value.trim(),
								pharma_strength: document
									.getElementById("f-item-str")
									.value.trim(),
								pharma_dosage_form: document.getElementById("f-item-dosage").value,
								pharma_registration_number: document
									.getElementById("f-item-reg")
									.value.trim(),
								pharma_storage_condition: storageVal,
								pharma_manufacturer_name: document
									.getElementById("f-item-mfg")
									.value.trim(),
								buy_rate: Number(document.getElementById("f-item-buy").value || 0),
								sell_rate: Number(
									document.getElementById("f-item-sell").value || 0
								),
								pharma_is_prescription_drug: document.getElementById("f-item-etc")
									.checked
									? 1
									: 0,
								has_batch_no:
									tracking === "batch" || tracking === "legacy" ? 1 : 0,
								has_expiry_date: document.getElementById("f-item-exp").checked
									? 1
									: 0,
								has_serial_no:
									tracking === "serial" || tracking === "legacy" ? 1 : 0,
								tracking_mode: tracking,
							};
							await PP.call("pharma_supply_chain.api.portal.save_item", { payload });
							PP.closeModal();
							PP.toast("Đã lưu thông tin mặt hàng.");
							await PP.views.items(container, "", materialsOnly);
						} catch (err) {
							saveBtn.disabled = false;
							document.getElementById(
								"pp-item-modal-err"
							).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		}

		parties = (await PP.ensureParties()) || parties;
		await load(false);
		renderList();
	};

	/* 2B. Danh mục: Quản lý Nhà cung cấp (Supplier Master — Managers only, Issue #96) */
	PP.views.suppliers = async function (container, param = "") {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		if (!caps.can_manage_suppliers) {
			container.innerHTML = `<div class="pp-alert pp-alert-error">Chỉ quản lý mới có quyền truy cập màn hình quản lý nhà cung cấp.</div>`;
			return;
		}

		let query = param || "";
		let statusFilter = "active";
		let rows = [];
		let total = 0;
		let hasMore = false;
		let supplierGroups = [];

		async function load(append = false) {
			const res = await PP.call("pharma_supply_chain.api.suppliers.search_suppliers", {
				query,
				limit: 20,
				offset: append ? rows.length : 0,
				include_disabled: statusFilter === "" ? 1 : 0,
				status: statusFilter,
			});
			const nextItems = (res && res.items) || [];
			if (append) {
				const seen = new Set(rows.map((r) => r.name));
				rows = [...rows, ...nextItems.filter((r) => !seen.has(r.name))];
			} else {
				rows = nextItems;
			}
			total = Number((res && res.total) || rows.length);
			hasMore = Boolean(res && res.has_more);
			supplierGroups = (res && res.supplier_groups) || supplierGroups;
		}

		function openSupplierFormModal(sup) {
			const isEdit = Boolean(sup);
			const s = sup || {
				supplier_name: "",
				supplier_type: "Company",
				supplier_group: supplierGroups[0] || "",
				tax_id: "",
				mobile_no: "",
				email_id: "",
				country: "Vietnam",
			};
			PP.openModal({
				title: isEdit ? `Cập nhật nhà cung cấp — ${s.name}` : "Tạo nhà cung cấp mới",
				bodyHtml: `
					<div id="sup-form-err"></div>
					<div style="display:flex;flex-direction:column;gap:12px;">
						<div class="pp-field">
							<label class="pp-label">Tên nhà cung cấp <span class="pp-req">*</span></label>
							<input type="text" id="sup-f-name" class="pp-input" value="${PP.escape(
								s.supplier_name || ""
							)}" placeholder="VD: Công ty TNHH Dược phẩm An Khang" />
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Loại nhà cung cấp</label>
								<select id="sup-f-type" class="pp-select">
									${["Company", "Individual", "Partnership"]
										.map(
											(t) =>
												`<option value="${t}" ${
													t === (s.supplier_type || "Company")
														? "selected"
														: ""
												}>${t}</option>`
										)
										.join("")}
								</select>
							</div>
							<div class="pp-field">
								<label class="pp-label">Nhóm nhà cung cấp</label>
								<select id="sup-f-group" class="pp-select">
									<option value="">-- Mặc định --</option>
									${supplierGroups
										.map(
											(g) =>
												`<option value="${PP.escape(g)}" ${
													g === s.supplier_group ? "selected" : ""
												}>${PP.escape(g)}</option>`
										)
										.join("")}
								</select>
							</div>
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Mã số thuế</label>
								<input type="text" id="sup-f-tax" class="pp-input pp-mono" value="${PP.escape(
									s.tax_id || ""
								)}" placeholder="0301234567" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Số điện thoại</label>
								<input type="text" id="sup-f-phone" class="pp-input" value="${PP.escape(
									s.mobile_no || ""
								)}" placeholder="02838123456" />
							</div>
						</div>
						<div class="pp-form-grid">
							<div class="pp-field">
								<label class="pp-label">Thư điện tử liên hệ</label>
								<input type="email" id="sup-f-email" class="pp-input" value="${PP.escape(
									s.email_id || ""
								)}" placeholder="contact@nhacungcap.vn" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Quốc gia</label>
								<input type="text" id="sup-f-country" class="pp-input" value="${PP.escape(
									s.country || "Vietnam"
								)}" />
							</div>
						</div>
					</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button type="button" class="pp-btn pp-btn-primary" id="sup-f-save">${
						isEdit ? "Lưu thay đổi" : "＋ Tạo nhà cung cấp"
					}</button>
				`,
				onMount() {
					const nameEl = document.getElementById("sup-f-name");
					if (nameEl) nameEl.focus();
					document.getElementById("sup-f-save").onclick = async () => {
						const btn = document.getElementById("sup-f-save");
						const errBox = document.getElementById("sup-form-err");
						errBox.innerHTML = "";
						const supplierName = document.getElementById("sup-f-name").value.trim();
						if (!supplierName) {
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">Tên nhà cung cấp là bắt buộc.</div>`;
							return;
						}
						btn.disabled = true;
						try {
							const payload = {
								supplier_name: supplierName,
								supplier_type: document.getElementById("sup-f-type").value,
								supplier_group: document.getElementById("sup-f-group").value,
								tax_id: document.getElementById("sup-f-tax").value.trim(),
								mobile_no: document.getElementById("sup-f-phone").value.trim(),
								email_id: document.getElementById("sup-f-email").value.trim(),
								country: document.getElementById("sup-f-country").value.trim(),
							};
							if (isEdit) {
								await PP.call(
									"pharma_supply_chain.api.suppliers.update_supplier",
									{
										name: s.name,
										payload,
									}
								);
								PP.toast(`Đã cập nhật nhà cung cấp ${supplierName}.`);
							} else {
								await PP.call(
									"pharma_supply_chain.api.suppliers.create_supplier",
									{
										payload,
									}
								);
								PP.toast(`Đã tạo nhà cung cấp ${supplierName}.`);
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

		async function openToggleDisabledModal(sup) {
			const detail = await PP.call("pharma_supply_chain.api.suppliers.get_supplier", {
				name: sup.name,
			}).catch(() => sup);
			const willDisable = !sup.disabled;
			const blockers = (detail && detail.open_blockers) || [];
			const prCount = Number((detail && detail.purchase_receipt_count) || 0);

			PP.openModal({
				title: willDisable
					? `Xác nhận ngưng sử dụng — ${sup.supplier_name}`
					: `Kích hoạt lại — ${sup.supplier_name}`,
				bodyHtml: `
					<div id="sup-toggle-err"></div>
					${
						willDisable
							? `
						<p>Bạn có chắc muốn <strong>ngưng kích hoạt</strong> nhà cung cấp <strong>${PP.escape(
							sup.supplier_name
						)}</strong> (<span class="pp-mono">${PP.escape(sup.name)}</span>)?</p>
						<div class="pp-alert pp-alert-info">
							Hệ thống chỉ <strong>ngưng sử dụng</strong> để bảo toàn lịch sử chứng từ (hiện có <strong>${prCount}</strong> phiếu nhập kho đã ghi sổ), không xóa cứng bản ghi.
						</div>
						${
							blockers.length
								? `<div class="pp-alert pp-alert-error"><strong>Không thể ngưng kích hoạt ngay:</strong> ${PP.escape(
										blockers.join("; ")
								  )}</div>`
								: ""
						}`
							: `<p>Kích hoạt lại nhà cung cấp <strong>${PP.escape(
									sup.supplier_name
							  )}</strong> để có thể chọn lại khi lập phiếu nhập kho?</p>`
					}
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button type="button" class="pp-btn ${
						willDisable ? "pp-btn-danger" : "pp-btn-primary"
					}" id="sup-toggle-confirm" ${
					willDisable && blockers.length ? "disabled" : ""
				}>${willDisable ? "Ngưng sử dụng" : "Kích hoạt lại"}</button>
				`,
				onMount() {
					const btn = document.getElementById("sup-toggle-confirm");
					if (!btn) return;
					btn.onclick = async () => {
						btn.disabled = true;
						const errBox = document.getElementById("sup-toggle-err");
						errBox.innerHTML = "";
						try {
							await PP.call(
								"pharma_supply_chain.api.suppliers.set_supplier_disabled",
								{
									name: sup.name,
									disabled: willDisable ? 1 : 0,
								}
							);
							PP.closeModal();
							PP.toast(
								willDisable
									? `Đã ngưng kích hoạt nhà cung cấp ${sup.supplier_name}.`
									: `Đã kích hoạt lại nhà cung cấp ${sup.supplier_name}.`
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

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; kho / kiểm định › Nhà cung cấp</div>
						<h1 class="pp-page-title">Quản lý nhà cung cấp</h1>
						<div class="pp-page-subtitle">Tìm kiếm, tạo mới, cập nhật và ngưng kích hoạt an toàn nhà cung cấp dược phẩm (chỉ quản lý)</div>
					</div>
					<div class="pp-toolbar">
						<button type="button" class="pp-btn pp-btn-primary" id="sup-new-btn">+ Tạo nhà cung cấp</button>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="justify-content:space-between;flex-wrap:wrap;gap:10px;">
						<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
							<input type="search" id="sup-search-input" class="pp-input" style="min-width:260px;" placeholder="Tìm mã, tên, MST, SĐT hoặc email..." value="${PP.escape(
								query
							)}" />
							<button type="button" class="pp-btn" id="sup-search-btn">Tìm kiếm</button>
						</div>
						<div class="pp-tabs">
							<button type="button" class="pp-tab ${
								statusFilter === "active" ? "active" : ""
							}" data-st="active">Đang hoạt động</button>
							<button type="button" class="pp-tab ${
								statusFilter === "disabled" ? "active" : ""
							}" data-st="disabled">Ngưng sử dụng</button>
							<button type="button" class="pp-tab ${
								statusFilter === "" ? "active" : ""
							}" data-st="">Tất cả</button>
						</div>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã NCC</th>
									<th>Tên nhà cung cấp</th>
									<th>Nhóm / loại</th>
									<th>MST &amp; liên hệ</th>
									<th>Trạng thái</th>
									<th style="width:190px;">Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(s, idx) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(s.name)}</strong></td>
											<td>
												<div style="font-weight:600;">${PP.escape(s.supplier_name)}</div>
												${s.country ? `<div class="pp-help">${PP.escape(s.country)}</div>` : ""}
											</td>
											<td>
												<div>${PP.escape(s.supplier_group || "—")}</div>
												<div class="pp-help">${PP.escape(s.supplier_type || "Company")}</div>
											</td>
											<td>
												${s.tax_id ? `<div class="pp-mono">MST: ${PP.escape(s.tax_id)}</div>` : ""}
												<div class="pp-help">${PP.escape(
													[s.mobile_no, s.email_id]
														.filter(Boolean)
														.join(" · ") || "—"
												)}</div>
											</td>
											<td>
												${
													s.disabled
														? `<span class="pp-pill pp-pill-recalled">Ngưng sử dụng</span>`
														: `<span class="pp-pill pp-pill-released">Đang hoạt động</span>`
												}
											</td>
											<td>
												<div style="display:flex;gap:6px;flex-wrap:wrap;">
													<button type="button" class="pp-btn pp-btn-sm sup-edit-btn" data-idx="${idx}">Sửa</button>
													<button type="button" class="pp-btn pp-btn-sm ${
														s.disabled ? "" : "pp-btn-danger"
													} sup-toggle-btn" data-idx="${idx}">${
														s.disabled
															? "Kích hoạt lại"
															: "Ngưng sử dụng"
													}</button>
												</div>
											</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="6" class="pp-empty">Không tìm thấy nhà cung cấp phù hợp.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${
						hasMore
							? `<div style="padding:12px 16px;display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--pp-border);">
								<span class="pp-help">Đang hiển thị <strong>${rows.length}</strong> / ${total} nhà cung cấp</span>
								<button type="button" class="pp-btn pp-btn-sm" id="sup-more-btn">Tải thêm</button>
							</div>`
							: `<div style="padding:10px 16px;border-top:1px solid var(--pp-border);" class="pp-help">Tổng cộng <strong>${total}</strong> nhà cung cấp</div>`
					}
				</div>
			`;

			document.getElementById("sup-new-btn").onclick = () => openSupplierFormModal(null);

			const runSearch = async () => {
				query = document.getElementById("sup-search-input").value.trim();
				await load(false);
				render();
			};
			document.getElementById("sup-search-btn").onclick = runSearch;
			document.getElementById("sup-search-input").onkeydown = (e) => {
				if (e.key === "Enter") runSearch();
			};

			container.querySelectorAll(".pp-tab[data-st]").forEach((tab) => {
				tab.onclick = async () => {
					statusFilter = tab.getAttribute("data-st") || "";
					await load(false);
					render();
				};
			});

			const moreBtn = document.getElementById("sup-more-btn");
			if (moreBtn) {
				moreBtn.onclick = async () => {
					moreBtn.disabled = true;
					await load(true);
					render();
				};
			}

			container.querySelectorAll(".sup-edit-btn").forEach((btn) => {
				btn.onclick = () =>
					openSupplierFormModal(rows[Number(btn.getAttribute("data-idx"))]);
			});

			container.querySelectorAll(".sup-toggle-btn").forEach((btn) => {
				btn.onclick = () =>
					openToggleDisabledModal(rows[Number(btn.getAttribute("data-idx"))]);
			});
		}

		await load(false);
		render();
	};

	/* 3. Buying / Stock: Phiếu nhập kho (Purchase Receipt -> Kho Cách Ly) */
	PP.views["purchase-receipts"] = async function (container) {
		const settings = PP.state.boot.settings || {};
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		const [prs, supplierInit, itemInit, existingBatches] = await Promise.all([
			PP.list("pharma_supply_chain.api.portal.list_purchase_receipts", { limit: 100 }),
			PP.call("pharma_supply_chain.api.suppliers.search_suppliers", {
				query: "",
				limit: 20,
				offset: 0,
				include_disabled: 0,
			}).catch(() => ({ items: [], total: 0, has_more: false, supplier_groups: [] })),
			PP.call("pharma_supply_chain.api.portal.list_items", {
				search: "",
				active_only: 1,
				limit: 20,
				start: 0,
			}).catch(() => ({ items: [], total: 0, has_next: false })),
			PP.list("pharma_supply_chain.api.portal.list_batches", { limit: 100 }).catch(() => []),
		]);

		const itemCatalogByCode = {};
		function cacheItems(list) {
			(list || []).forEach((it) => {
				if (it && it.item_code) itemCatalogByCode[it.item_code] = it;
			});
		}
		const initialItems = (itemInit && itemInit.items) || [];
		cacheItems(initialItems);

		function makeRowPickerState() {
			return {
				query: "",
				items: initialItems.slice(),
				total: Number((itemInit && itemInit.total) || initialItems.length),
				has_next: Boolean(itemInit && itemInit.has_next),
			};
		}

		function formatPrItemOption(it) {
			if (!it) return "";
			const extra = [it.pharma_active_ingredient, it.pharma_registration_number]
				.filter(Boolean)
				.join(" · ");
			return `${it.item_code} — ${it.item_name || it.item_code}${
				extra ? ` (${extra})` : ""
			}`;
		}

		function renderPrItemOptions(picker, selectedCode) {
			const list = (picker && picker.items ? picker.items : []).slice();
			if (selectedCode && !list.some((it) => it.item_code === selectedCode)) {
				const cached = itemCatalogByCode[selectedCode] || {
					item_code: selectedCode,
					item_name: selectedCode,
				};
				list.unshift(cached);
			}
			if (!list.length) {
				return `<option value="">-- Không tìm thấy mặt hàng --</option>`;
			}
			return (
				`<option value="">-- Chọn mặt hàng --</option>` +
				list
					.map(
						(it) =>
							`<option value="${PP.escape(it.item_code)}" ${
								it.item_code === selectedCode ? "selected" : ""
							}>${PP.escape(formatPrItemOption(it))}${
								it.available_qty != null
									? ` (Tồn kho: ${PP.fmtNum(Number(it.available_qty || 0))})`
									: ""
							}</option>`
					)
					.join("")
			);
		}

		function prStockNoteText(row) {
			const item = row && row.item_code ? itemCatalogByCode[row.item_code] : null;
			if (!item || item.available_qty == null) return "";
			return `Tồn kho: ${PP.fmtNum(Number(item.available_qty || 0))} ${
				item.stock_uom || ""
			}`;
		}

		function prItemHintText(picker) {
			const shown = (picker && picker.items ? picker.items : []).length;
			const total = Number((picker && picker.total) || 0);
			if (total === 0) {
				return picker && picker.query
					? `Không tìm thấy mặt hàng khớp "${picker.query}".`
					: "Chưa có mặt hàng nào trong danh mục.";
			}
			if (total > shown) {
				return `Hiển thị ${shown}/${total} mặt hàng — nhập từ khóa hoặc bấm Tải thêm.`;
			}
			return `Hiển thị ${shown}/${total} mặt hàng.`;
		}

		const initialSuppliers = (supplierInit && supplierInit.items) || [];
		const firstActiveSupplier = initialSuppliers.find((s) => !Number(s.disabled || 0)) || null;
		const prSupplierState = {
			query: "",
			items: initialSuppliers,
			total: Number((supplierInit && supplierInit.total) || initialSuppliers.length),
			has_more: Boolean(supplierInit && supplierInit.has_more),
			supplierGroups: (supplierInit && supplierInit.supplier_groups) || [],
			selected: firstActiveSupplier ? firstActiveSupplier.name : "",
			selectedObj: firstActiveSupplier,
		};
		let prDateDraft = new Date().toISOString().slice(0, 10);

		function suggestExpiryForItem(itemObj) {
			if (!itemObj || !itemObj.has_batch_no) return "";
			const days = Number(itemObj.shelf_life_in_days || 0);
			if (days <= 0) return "";
			const d = new Date();
			d.setDate(d.getDate() + days);
			return d.toISOString().slice(0, 10);
		}

		function buildAutoBatchCode(itemCode, dateStr) {
			const clean =
				String(itemCode || "ITEM")
					.toUpperCase()
					.replace(/[^A-Z0-9-]+/g, "-")
					.replace(/^-+|-+$/g, "")
					.slice(0, 20) || "ITEM";
			const ymd = String(dateStr || new Date().toISOString().slice(0, 10)).replace(/-/g, "");
			const prefix = `LOT-${clean}-${ymd}`;
			const used = new Set([
				...(existingBatches || []).map((b) => b.name),
				...rowsDraft.map((r) => r.batch_no).filter(Boolean),
			]);
			let seq = 1;
			while (used.has(`${prefix}-${String(seq).padStart(2, "0")}`)) {
				seq += 1;
			}
			return `${prefix}-${String(seq).padStart(2, "0")}`;
		}

		const firstItem = initialItems[0] || null;
		let showForm = false;
		let rowsDraft = [
			{
				item_code: firstItem ? firstItem.item_code : "",
				qty: 50,
				uom: firstItem ? firstItem.stock_uom || "" : "",
				rate: firstItem ? firstItem.buy_rate || 0 : 0,
				batch_no: "",
				expiry_date: suggestExpiryForItem(firstItem),
				serial_no: "",
				picker: makeRowPickerState(),
			},
		];

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; kho › Phiếu nhập kho</div>
						<h1 class="pp-page-title">Phiếu nhập kho</h1>
						<div class="pp-page-subtitle">Tiếp nhận thuốc &amp; thiết bị y tế từ nhà cung cấp vào kho cách ly để chờ kiểm định</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn ${showForm ? "" : "pp-btn-primary"}" id="pp-toggle-pr-form">
							${showForm ? "← Danh sách phiếu nhập" : "+ Tạo phiếu nhập kho"}
						</button>
					</div>
				</div>

				${
					showForm
						? renderCreateForm()
						: `
					<div class="pp-panel">
						<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử phiếu nhập kho (${
							prs.length
						})</h2></div>
						<div class="pp-table-wrap">
							<table class="pp-table">
								<thead>
									<tr>
										<th>Mã phiếu</th>
										<th>Ngày nhập</th>
										<th>Nhà cung cấp</th>
										<th>Chi tiết hàng &amp; lô / sê-ri</th>
										<th class="pp-num">Tổng tiền</th>
										<th>Trạng thái</th>
									</tr>
								</thead>
								<tbody>
									${
										prs.length
											? prs
													.map(
														(pr) => `
											<tr>
												<td class="pp-mono"><strong>${PP.escape(pr.name)}</strong></td>
												<td>${PP.fmtDate(pr.posting_date)}</td>
												<td>${PP.escape(pr.supplier_name || pr.supplier)}</td>
												<td>
													${(pr.items || [])
														.map(
															(r) =>
																`<div><strong>${PP.escape(
																	r.item_code
																)}</strong> × ${PP.fmtNum(
																	r.qty
																)} ${PP.escape(
																	r.uom || ""
																)} → <span class="pp-mono">${PP.escape(
																	r.warehouse
																)}</span> ${
																	r.batch_no
																		? `<span class="pp-pill pp-pill-quarantine">Lô: ${PP.escape(
																				r.batch_no
																		  )}</span>`
																		: ""
																} ${
																	r.serial_no
																		? `<span class="pp-pill pp-pill-info">SN: ${PP.escape(
																				r.serial_no
																		  )}</span>`
																		: ""
																}</div>`
														)
														.join("")}
												</td>
												<td class="pp-num">${PP.fmtMoney(pr.grand_total)}</td>
												<td>${PP.statusPill(pr.docstatus === 1 ? "Submitted" : "Draft")}</td>
											</tr>`
													)
													.join("")
											: `<tr><td colspan="6" class="pp-empty">Chưa có phiếu nhập kho nào.</td></tr>`
									}
								</tbody>
							</table>
						</div>
					</div>`
				}
			`;

			document.getElementById("pp-toggle-pr-form").onclick = () => {
				showForm = !showForm;
				render();
			};

			if (showForm) bindFormEvents();
		}

		function renderCreateForm() {
			return `
				<div class="pp-alert pp-alert-warning">
					<strong>Quy tắc GSDP / kho cách ly:</strong> Hàng nhập mới mặc định đưa vào <strong>${PP.escape(
						settings.quarantine_warehouse || "Kho Cách Ly - PD"
					)}</strong>; mọi lô mới tự động mang trạng thái <strong>cách ly</strong> và bị khóa xuất bán cho tới khi quản lý duyệt lưu hành.
				</div>
				<div id="pp-pr-err"></div>
				<div class="pp-panel">
					<div class="pp-panel-header"><h2 class="pp-panel-title">Thông tin phiếu nhập</h2></div>
					<div class="pp-panel-body">
						<div class="pp-form-grid-3">
							<div class="pp-field">
								<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
									<label class="pp-label">Nhà cung cấp <span class="pp-req">*</span></label>
									${
										caps.can_create_supplier
											? `<button type="button" class="pp-btn pp-btn-sm" id="pr-add-supplier">＋ Tạo NCC</button>`
											: ""
									}
								</div>
								<div style="display:flex;gap:6px;align-items:center;">
									<input type="search" id="pr-supplier-search" class="pp-input" placeholder="Tìm mã, tên, MST hoặc SĐT NCC..." value="${PP.escape(
										prSupplierState.query
									)}" />
									<button type="button" class="pp-btn pp-btn-sm" id="pr-supplier-more" style="display:${
										prSupplierState.has_more ? "inline-flex" : "none"
									};white-space:nowrap;">Tải thêm</button>
								</div>
								<select id="pr-supplier" class="pp-select">
									${PP.renderSupplierOptionsHtml(
										prSupplierState.items,
										prSupplierState.selectedObj,
										prSupplierState.selected
									)}
								</select>
								<div class="pp-help" id="pr-supplier-hint">${PP.escape(
									PP.supplierPickerHintText(prSupplierState)
								)}</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Kho tiếp nhận (bắt buộc — chuẩn GSP) <span class="pp-req">*</span></label>
								<input type="text" id="pr-warehouse" class="pp-input pp-mono" value="${PP.escape(
									settings.quarantine_warehouse || ""
								)}" readonly />
								<div class="pp-help">Mọi phiếu nhập mới đều phải đi qua kho cách ly trước khi quản lý duyệt lưu hành và chuyển sang kho bán hàng.</div>
							</div>
							<div class="pp-field">
								<label class="pp-label">Ngày nhập kho</label>
								<input type="date" id="pr-date" class="pp-input" value="${PP.escape(prDateDraft)}" />
							</div>
						</div>

						<div style="margin-top:18px;display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
							<strong>Danh sách hàng nhập</strong>
							<button type="button" class="pp-btn pp-btn-sm" id="pr-add-row">+ Thêm dòng</button>
						</div>
						<div class="pp-table-wrap">
							<table class="pp-table">
								<thead>
									<tr>
										<th>Mặt hàng *</th>
										<th style="width:95px;">Số lượng *</th>
										<th style="width:120px;">ĐVT</th>
										<th style="width:125px;">Đơn giá (VND)</th>
										<th style="width:170px;">Số lô</th>
										<th style="width:140px;">Hạn dùng lô mới</th>
										<th style="width:145px;">Số sê-ri (nếu có)</th>
										<th style="width:46px;"></th>
									</tr>
								</thead>
								<tbody>
									${rowsDraft
										.map((r, idx) => {
											if (!r.picker) r.picker = makeRowPickerState();
											const itemObj = itemCatalogByCode[r.item_code] || null;
											const needsBatch = !itemObj || !!itemObj.has_batch_no;
											const uoms = PP.getItemUoms(itemObj);
											const activeUom =
												r.uom || (itemObj && itemObj.stock_uom) || "";
											const cf = PP.getConversionFactor(itemObj, activeUom);
											const baseUom = (itemObj && itemObj.stock_uom) || "";
											const matchingBatches = (existingBatches || []).filter(
												(b) =>
													b.item === r.item_code &&
													b.pharma_quality_status !== "Recalled" &&
													(b.days_to_expiry === null ||
														b.days_to_expiry === undefined ||
														Number(b.days_to_expiry) > 0)
											);
											return `
										<tr data-pr-idx="${idx}">
											<td style="min-width:280px;">
												<div style="display:flex;gap:4px;align-items:center;margin-bottom:4px;">
													<input type="search" class="pp-input pr-item-search" data-idx="${idx}" placeholder="Tìm mã, tên, hoạt chất, số ĐK..." value="${PP.escape(
												r.picker.query || ""
											)}" />
													<button type="button" class="pp-btn pp-btn-sm pr-item-more" data-idx="${idx}" style="display:${
												r.picker.has_next ? "inline-flex" : "none"
											};white-space:nowrap;">Tải thêm</button>
												</div>
												<div class="pp-help pr-item-stock" data-idx="${idx}" style="color:#b91c1c;font-weight:700;">${prStockNoteText(
												r
											)}</div>
												<select class="pp-select pr-item-sel" data-idx="${idx}">
													${renderPrItemOptions(r.picker, r.item_code)}
												</select>
												<div class="pp-help pr-item-hint" data-idx="${idx}">${PP.escape(prItemHintText(r.picker))}</div>
											</td>
											<td>
												<input type="number" min="1" class="pp-input pr-qty" data-idx="${idx}" value="${Number(
												r.qty || 1
											)}" />
												${
													cf > 1 && baseUom
														? `<div class="pp-help">= ${PP.fmtNum(
																Number(r.qty || 0) * cf
														  )} ${PP.escape(baseUom)}</div>`
														: ""
												}
											</td>
											<td>
												<select class="pp-select pr-uom" data-idx="${idx}">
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
											<td><input type="number" min="0" class="pp-input pr-rate" data-idx="${idx}" value="${Number(
												r.rate || 0
											)}" /></td>
											<td>
												<div style="display:flex;gap:4px;align-items:center;">
													<input type="text" list="pr-batch-list-${idx}" class="pp-input pp-mono pr-batch" data-idx="${idx}" placeholder="${
												needsBatch
													? "Trống = Tự sinh LOT-..."
													: "Không dùng lô"
											}" value="${PP.escape(r.batch_no || "")}" ${
												needsBatch ? "" : "disabled"
											} />
													${
														needsBatch
															? `<button type="button" class="pp-btn pp-btn-sm pr-gen-batch" data-idx="${idx}" title="Tự sinh mã lô chuẩn">⚡</button>`
															: ""
													}
												</div>
												<datalist id="pr-batch-list-${idx}">
													${matchingBatches
														.map(
															(b) =>
																`<option value="${PP.escape(
																	b.name
																)}">${PP.escape(
																	PP.statusLabel(
																		b.pharma_quality_status
																	)
																)} · HSD ${PP.fmtDate(
																	b.expiry_date
																)}</option>`
														)
														.join("")}
												</datalist>
											</td>
											<td><input type="date" class="pp-input pr-exp" data-idx="${idx}" value="${PP.escape(
												r.expiry_date || ""
											)}" ${needsBatch ? "" : "disabled"} /></td>
											<td><input type="text" class="pp-input pp-mono pr-serial" data-idx="${idx}" placeholder="Mỗi dòng/cách dấu phẩy" value="${PP.escape(
												r.serial_no || ""
											)}" /></td>
											<td>${
												rowsDraft.length > 1
													? `<button type="button" class="pp-btn pp-btn-sm pp-btn-danger pr-del" data-idx="${idx}">✕</button>`
													: ""
											}</td>
										</tr>`;
										})
										.join("")}
								</tbody>
							</table>
						</div>
						<div class="pp-help" style="margin-top:8px;">
							Với hàng quản lý theo lô: có thể chọn nhanh <strong>lô đã có</strong> từ danh sách gợi ý, nhấn <strong>⚡</strong> để điền mã chuẩn, hoặc <strong>để trống</strong> để máy chủ tự sinh mã <code>LOT-&lt;MÃ&gt;-YYYYMMDD-##</code> (trạng thái <strong>cách ly</strong>). Hạn dùng được gợi ý theo vòng đời chuẩn của thuốc — vui lòng kiểm tra khớp bao bì.
						</div>

						<div style="margin-top:16px;display:flex;justify-content:flex-end;gap:8px;">
							<button type="button" class="pp-btn" id="pr-cancel-btn">Hủy</button>
							<button type="button" class="pp-btn pp-btn-primary" id="pr-submit-btn">Lưu &amp; ghi sổ phiếu nhập</button>
						</div>
					</div>
				</div>
			`;
		}

		function syncRowsFromDom() {
			const dateEl = document.getElementById("pr-date");
			if (dateEl && dateEl.value) prDateDraft = dateEl.value;
			const supEl = document.getElementById("pr-supplier");
			if (supEl) prSupplierState.selected = supEl.value;
			container.querySelectorAll("tr[data-pr-idx]").forEach((tr) => {
				const i = Number(tr.getAttribute("data-pr-idx"));
				const uomEl = tr.querySelector(".pr-uom");
				const searchEl = tr.querySelector(".pr-item-search");
				const existingPicker =
					(rowsDraft[i] && rowsDraft[i].picker) || makeRowPickerState();
				if (searchEl) existingPicker.query = searchEl.value;
				rowsDraft[i] = {
					item_code: tr.querySelector(".pr-item-sel").value,
					qty: Number(tr.querySelector(".pr-qty").value || 0),
					uom: uomEl ? uomEl.value : "",
					rate: Number(tr.querySelector(".pr-rate").value || 0),
					batch_no: tr.querySelector(".pr-batch").value.trim(),
					expiry_date: tr.querySelector(".pr-exp").value,
					serial_no: tr.querySelector(".pr-serial").value.trim().replace(/,/g, "\n"),
					picker: existingPicker,
				};
			});
		}

		function bindFormEvents() {
			PP.bindSupplierPicker({
				searchInputId: "pr-supplier-search",
				selectId: "pr-supplier",
				addBtnId: "pr-add-supplier",
				moreBtnId: "pr-supplier-more",
				hintId: "pr-supplier-hint",
				state: prSupplierState,
				onSelect(val) {
					prSupplierState.selected = val;
				},
			});

			const prDateEl = document.getElementById("pr-date");
			if (prDateEl) {
				prDateEl.onchange = () => {
					prDateDraft = prDateEl.value;
				};
			}

			async function fetchRowItems(idx, append = false) {
				const row = rowsDraft[idx];
				if (!row) return;
				if (!row.picker) row.picker = makeRowPickerState();
				const res = await PP.call("pharma_supply_chain.api.portal.list_items", {
					search: (row.picker.query || "").trim(),
					active_only: 1,
					limit: 20,
					start: append ? row.picker.items.length : 0,
				});
				const nextItems = (res && res.items) || [];
				cacheItems(nextItems);
				if (append) {
					const seen = new Set(row.picker.items.map((it) => it.item_code));
					row.picker.items = [
						...row.picker.items,
						...nextItems.filter((it) => !seen.has(it.item_code)),
					];
				} else {
					row.picker.items = nextItems;
				}
				row.picker.total = Number((res && res.total) || row.picker.items.length);
				row.picker.has_next = Boolean(res && res.has_next);

				const tr = container.querySelector(`tr[data-pr-idx="${idx}"]`);
				if (!tr) return;
				const selEl = tr.querySelector(".pr-item-sel");
				const hintEl = tr.querySelector(".pr-item-hint");
				const moreBtn = tr.querySelector(".pr-item-more");
				if (selEl) {
					const currentCode = selEl.value || row.item_code;
					selEl.innerHTML = renderPrItemOptions(row.picker, currentCode);
					if (currentCode) selEl.value = currentCode;
				}
				if (hintEl) hintEl.textContent = prItemHintText(row.picker);
				const stockEl = tr.querySelector(".pr-item-stock");
				if (stockEl) {
					stockEl.textContent = prStockNoteText({
						item_code: selEl ? selEl.value : row.item_code,
					});
				}
				if (moreBtn) {
					moreBtn.style.display = row.picker.has_next ? "inline-flex" : "none";
					moreBtn.disabled = false;
				}
			}

			container.querySelectorAll(".pr-item-search").forEach((inp) => {
				let timer = null;
				inp.oninput = () => {
					const idx = Number(inp.getAttribute("data-idx"));
					if (!rowsDraft[idx]) return;
					if (!rowsDraft[idx].picker) rowsDraft[idx].picker = makeRowPickerState();
					rowsDraft[idx].picker.query = inp.value;
					clearTimeout(timer);
					timer = setTimeout(async () => {
						try {
							await fetchRowItems(idx, false);
						} catch (err) {
							PP.toast(err.message, "error");
						}
					}, 250);
				};
			});

			container.querySelectorAll(".pr-item-more").forEach((btn) => {
				btn.onclick = async () => {
					const idx = Number(btn.getAttribute("data-idx"));
					btn.disabled = true;
					try {
						await fetchRowItems(idx, true);
					} catch (err) {
						btn.disabled = false;
						PP.toast(err.message, "error");
					}
				};
			});

			container.querySelectorAll(".pr-item-sel").forEach((sel) => {
				sel.onchange = () => {
					syncRowsFromDom();
					const idx = Number(sel.getAttribute("data-idx"));
					const found = itemCatalogByCode[sel.value] || null;
					if (found) {
						rowsDraft[idx].item_code = found.item_code;
						rowsDraft[idx].uom = found.stock_uom || "";
						rowsDraft[idx].rate = found.buy_rate || 0;
						rowsDraft[idx].batch_no = "";
						rowsDraft[idx].expiry_date = suggestExpiryForItem(found);
						rowsDraft[idx].serial_no = "";
					}
					render();
				};
			});

			container.querySelectorAll(".pr-uom").forEach((sel) => {
				sel.onchange = () => {
					syncRowsFromDom();
					const idx = Number(sel.getAttribute("data-idx"));
					const found = itemCatalogByCode[rowsDraft[idx].item_code] || null;
					const cf = PP.getConversionFactor(found, sel.value);
					rowsDraft[idx].uom = sel.value;
					if (found) {
						rowsDraft[idx].rate =
							Math.round(Number(found.buy_rate || 0) * cf * 100) / 100;
					}
					render();
				};
			});

			container.querySelectorAll(".pr-batch").forEach((inp) => {
				inp.onchange = () => {
					const idx = Number(inp.getAttribute("data-idx"));
					const val = inp.value.trim();
					const matched = (existingBatches || []).find(
						(b) => b.name === val && b.item === rowsDraft[idx].item_code
					);
					if (matched && matched.expiry_date) {
						rowsDraft[idx].batch_no = val;
						rowsDraft[idx].expiry_date = String(matched.expiry_date).slice(0, 10);
						const expInput = container.querySelector(`.pr-exp[data-idx="${idx}"]`);
						if (expInput) expInput.value = rowsDraft[idx].expiry_date;
					}
				};
			});

			container.querySelectorAll(".pr-gen-batch").forEach((btn) => {
				btn.onclick = () => {
					syncRowsFromDom();
					const idx = Number(btn.getAttribute("data-idx"));
					const prDate =
						(document.getElementById("pr-date") &&
							document.getElementById("pr-date").value) ||
						"";
					rowsDraft[idx].batch_no = buildAutoBatchCode(rowsDraft[idx].item_code, prDate);
					if (!rowsDraft[idx].expiry_date) {
						const found = itemCatalogByCode[rowsDraft[idx].item_code] || null;
						rowsDraft[idx].expiry_date = suggestExpiryForItem(found);
					}
					render();
				};
			});

			document.getElementById("pr-add-row").onclick = () => {
				syncRowsFromDom();
				const defItem = initialItems[0] || null;
				rowsDraft.push({
					item_code: defItem ? defItem.item_code : "",
					qty: 10,
					uom: defItem ? defItem.stock_uom || "" : "",
					rate: defItem ? defItem.buy_rate || 0 : 0,
					batch_no: "",
					expiry_date: suggestExpiryForItem(defItem),
					serial_no: "",
					picker: makeRowPickerState(),
				});
				render();
			};

			container.querySelectorAll(".pr-del").forEach((btn) => {
				btn.onclick = () => {
					syncRowsFromDom();
					rowsDraft.splice(Number(btn.getAttribute("data-idx")), 1);
					render();
				};
			});

			document.getElementById("pr-cancel-btn").onclick = () => {
				showForm = false;
				render();
			};

			document.getElementById("pr-submit-btn").onclick = async () => {
				syncRowsFromDom();
				const selectedSupplier =
					(document.getElementById("pr-supplier") &&
						document.getElementById("pr-supplier").value) ||
					"";
				if (!selectedSupplier) {
					document.getElementById(
						"pp-pr-err"
					).innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng chọn hoặc tạo mới <strong>Nhà cung cấp</strong> trước khi nhập kho.</div>`;
					return;
				}
				const invalidRowIdx = rowsDraft.findIndex((r) => !r.item_code);
				if (invalidRowIdx !== -1) {
					document.getElementById(
						"pp-pr-err"
					).innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng chọn <strong>Mặt hàng</strong> cho dòng #${
						invalidRowIdx + 1
					}.</div>`;
					return;
				}
				const payloadItems = rowsDraft.map((r) => ({
					item_code: r.item_code,
					qty: r.qty,
					uom: r.uom,
					rate: r.rate,
					batch_no: r.batch_no,
					expiry_date: r.expiry_date,
					serial_no: r.serial_no,
				}));
				const submitBtn = document.getElementById("pr-submit-btn");
				submitBtn.disabled = true;
				submitBtn.textContent = "Đang ghi sổ kho...";
				document.getElementById("pp-pr-err").innerHTML = "";
				try {
					const res = await PP.call(
						"pharma_supply_chain.api.portal.create_purchase_receipt",
						{
							payload: {
								supplier: selectedSupplier,
								warehouse: document.getElementById("pr-warehouse").value,
								posting_date: document.getElementById("pr-date").value,
								items: payloadItems,
								submit: 1,
							},
						}
					);
					const batchMsg =
						res.batches && res.batches.length
							? ` — Lô: ${res.batches.join(", ")}`
							: "";
					PP.toast(`Đã nhập kho thành công (${res.name}${batchMsg}).`);
					await PP.refreshBootstrap();
					PP.views["purchase-receipts"](container);
				} catch (err) {
					submitBtn.disabled = false;
					submitBtn.textContent = "Lưu & ghi sổ phiếu nhập";
					document.getElementById(
						"pp-pr-err"
					).innerHTML = `<div class="pp-alert pp-alert-error"><strong>Lỗi nhập kho:</strong> ${PP.escape(
						err.message
					)}</div>`;
				}
			};
		}

		render();
	};

	/* 4. Catalog Masters: Quản lý Đơn vị tính (UOM — Stock User + Quản lý) */
	PP.views.uoms = async function (container) {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		if (!caps.can_manage_uoms) {
			container.innerHTML = `<div class="pp-alert pp-alert-error">Bạn không có quyền truy cập màn hình quản lý đơn vị tính.</div>`;
			return;
		}

		let query = "";
		let rows = [];
		let total = 0;
		let hasMore = false;

		async function load(append = false) {
			const res = await PP.call("pharma_supply_chain.api.catalog_masters.search_uoms", {
				query,
				limit: 20,
				offset: append ? rows.length : 0,
				include_disabled: 1,
			});
			const next = (res && res.items) || [];
			if (append) {
				const seen = new Set(rows.map((r) => r.name));
				rows = [...rows, ...next.filter((r) => !seen.has(r.name))];
			} else {
				rows = next;
			}
			total = Number((res && res.total) || rows.length);
			hasMore = Boolean(res && res.has_more);
		}

		await load(false);

		function openUomFormModal(existing = null) {
			const isEdit = Boolean(existing);
			const u = existing || {};
			PP.openModal({
				title: isEdit ? `Cập nhật đơn vị tính — ${u.uom_name}` : "Tạo đơn vị tính mới",
				bodyHtml: `
					<div id="uom-form-err"></div>
					<div style="display:flex;flex-direction:column;gap:12px;">
						<div class="pp-field">
							<label class="pp-label">Tên đơn vị tính <span class="pp-req">*</span></label>
							<input type="text" id="uom-f-name" class="pp-input" value="${PP.escape(
								u.uom_name || ""
							)}" placeholder="VD: Viên, Vỉ, Hộp, Tuýp, Lọ" />
						</div>
						<label class="pp-check-row">
							<input type="checkbox" id="uom-f-whole" ${u.must_be_whole_number ? "checked" : ""} />
							<span>Bắt buộc là số nguyên</span>
						</label>
					</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button type="button" class="pp-btn pp-btn-primary" id="uom-f-save">${
						isEdit ? "Lưu thay đổi" : "Tạo ĐVT"
					}</button>
				`,
				onMount() {
					const nameEl = document.getElementById("uom-f-name");
					if (nameEl) nameEl.focus();
					document.getElementById("uom-f-save").onclick = async () => {
						const btn = document.getElementById("uom-f-save");
						const errBox = document.getElementById("uom-form-err");
						errBox.innerHTML = "";
						const uomName = nameEl.value.trim();
						if (!uomName) {
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">Tên đơn vị tính là bắt buộc.</div>`;
							return;
						}
						btn.disabled = true;
						try {
							const payload = {
								uom_name: uomName,
								must_be_whole_number: document.getElementById("uom-f-whole")
									.checked
									? 1
									: 0,
							};
							if (isEdit) {
								await PP.call(
									"pharma_supply_chain.api.catalog_masters.update_uom",
									{ name: u.name, payload }
								);
								PP.toast(`Đã cập nhật đơn vị tính ${uomName}.`);
							} else {
								await PP.call(
									"pharma_supply_chain.api.catalog_masters.create_uom",
									{ payload }
								);
								PP.toast(`Đã tạo đơn vị tính ${uomName}.`);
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

		function openDeleteUomModal(u) {
			PP.openModal({
				title: `Xóa đơn vị tính — ${u.uom_name}`,
				bodyHtml: `
					<div id="uom-del-err"></div>
					<p>Bạn có chắc muốn xóa đơn vị tính <strong>${PP.escape(u.uom_name)}</strong>?</p>
					<div class="pp-alert pp-alert-info">Hệ thống sẽ chặn xóa nếu đơn vị tính đang được mặt hàng hoặc chứng từ tham chiếu.</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button type="button" class="pp-btn pp-btn-danger" id="uom-del-confirm">Xóa ĐVT</button>
				`,
				onMount() {
					document.getElementById("uom-del-confirm").onclick = async () => {
						const btn = document.getElementById("uom-del-confirm");
						const errBox = document.getElementById("uom-del-err");
						errBox.innerHTML = "";
						btn.disabled = true;
						try {
							await PP.call("pharma_supply_chain.api.catalog_masters.delete_uom", {
								name: u.name,
							});
							PP.closeModal();
							PP.toast(`Đã xóa đơn vị tính ${u.uom_name}.`);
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

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; kho / kiểm định › Đơn vị tính</div>
						<h1 class="pp-page-title">Quản lý đơn vị tính</h1>
						<div class="pp-page-subtitle">Tìm kiếm, tạo mới, cập nhật và xóa an toàn đơn vị tính (thủ kho &amp; quản lý)</div>
					</div>
					<div class="pp-toolbar">
						<button type="button" class="pp-btn pp-btn-primary" id="uom-new-btn">+ Tạo ĐVT</button>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="gap:8px;flex-wrap:wrap;">
						<input type="search" id="uom-search-input" class="pp-input" style="min-width:260px;" placeholder="Tìm tên đơn vị tính..." value="${PP.escape(
							query
						)}" />
						<button type="button" class="pp-btn" id="uom-search-btn">Tìm kiếm</button>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Tên đơn vị tính</th>
									<th>Số nguyên</th>
									<th>Trạng thái</th>
									<th style="width:160px;">Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(u, idx) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(u.uom_name)}</strong></td>
											<td>${
												u.must_be_whole_number
													? `<span class="pp-pill pp-pill-info">Số nguyên</span>`
													: "Cho phép thập phân"
											}</td>
											<td>${
												u.enabled
													? `<span class="pp-pill pp-pill-released">Đang dùng</span>`
													: `<span class="pp-pill pp-pill-recalled">Tạm tắt</span>`
											}</td>
											<td>
												<div style="display:flex;gap:6px;">
													<button type="button" class="pp-btn pp-btn-sm uom-edit-btn" data-idx="${idx}">Sửa</button>
													<button type="button" class="pp-btn pp-btn-sm pp-btn-danger uom-del-btn" data-idx="${idx}">Xóa</button>
												</div>
											</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="4" class="pp-empty">Không tìm thấy đơn vị tính phù hợp.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${
						hasMore
							? `<div style="padding:12px 16px;display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--pp-border);">
								<span class="pp-help">Đang hiển thị <strong>${rows.length}</strong> / ${total} đơn vị tính</span>
								<button type="button" class="pp-btn pp-btn-sm" id="uom-more-btn">Tải thêm</button>
							</div>`
							: `<div style="padding:10px 16px;border-top:1px solid var(--pp-border);" class="pp-help">Tổng cộng <strong>${total}</strong> đơn vị tính</div>`
					}
				</div>
			`;

			document.getElementById("uom-new-btn").onclick = () => openUomFormModal(null);
			const runSearch = async () => {
				query = document.getElementById("uom-search-input").value.trim();
				await load(false);
				render();
			};
			document.getElementById("uom-search-btn").onclick = runSearch;
			document.getElementById("uom-search-input").onkeydown = (e) => {
				if (e.key === "Enter") runSearch();
			};
			const moreBtn = document.getElementById("uom-more-btn");
			if (moreBtn) {
				moreBtn.onclick = async () => {
					moreBtn.disabled = true;
					await load(true);
					render();
				};
			}
			container.querySelectorAll(".uom-edit-btn").forEach((btn) => {
				btn.onclick = () => openUomFormModal(rows[Number(btn.getAttribute("data-idx"))]);
			});
			container.querySelectorAll(".uom-del-btn").forEach((btn) => {
				btn.onclick = () => openDeleteUomModal(rows[Number(btn.getAttribute("data-idx"))]);
			});
		}

		render();
	};

	/* 5. Catalog Masters: Quản lý Nhóm hàng (Item Group — Chỉ Quản lý) */
	PP.views["item-groups"] = async function (container) {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		if (!caps.can_manage_item_groups) {
			container.innerHTML = `<div class="pp-alert pp-alert-error">Chỉ quản lý mới có quyền truy cập màn hình quản lý nhóm hàng.</div>`;
			return;
		}

		let query = "";
		let rows = [];
		let total = 0;
		let hasMore = false;
		let parentGroups = [];

		async function load(append = false) {
			const res = await PP.call(
				"pharma_supply_chain.api.catalog_masters.search_item_groups",
				{
					query,
					limit: 20,
					offset: append ? rows.length : 0,
					leaf_only: 1,
				}
			);
			const next = (res && res.items) || [];
			if (append) {
				const seen = new Set(rows.map((r) => r.name));
				rows = [...rows, ...next.filter((r) => !seen.has(r.name))];
			} else {
				rows = next;
			}
			total = Number((res && res.total) || rows.length);
			hasMore = Boolean(res && res.has_more);
			parentGroups = (res && res.parent_groups) || parentGroups;
		}

		await load(false);

		function openGroupFormModal(existing = null) {
			const isEdit = Boolean(existing);
			const g = existing || {};
			PP.openModal({
				title: isEdit ? `Cập nhật nhóm hàng — ${g.item_group_name}` : "Tạo nhóm hàng mới",
				bodyHtml: `
					<div id="ig-form-err"></div>
					<div style="display:flex;flex-direction:column;gap:12px;">
						<div class="pp-field">
							<label class="pp-label">Tên nhóm hàng <span class="pp-req">*</span></label>
							<input type="text" id="ig-f-name" class="pp-input" value="${PP.escape(
								g.item_group_name || ""
							)}" placeholder="VD: Thực phẩm chức năng" />
						</div>
						<div class="pp-field">
							<label class="pp-label">Nhóm cha</label>
							<select id="ig-f-parent" class="pp-select">
								${parentGroups
									.map(
										(p) =>
											`<option value="${PP.escape(p)}" ${
												p === (g.parent_item_group || "All Item Groups")
													? "selected"
													: ""
											}>${PP.escape(p)}</option>`
									)
									.join("")}
							</select>
						</div>
					</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button type="button" class="pp-btn pp-btn-primary" id="ig-f-save">${
						isEdit ? "Lưu thay đổi" : "Tạo nhóm hàng"
					}</button>
				`,
				onMount() {
					const nameEl = document.getElementById("ig-f-name");
					if (nameEl) nameEl.focus();
					document.getElementById("ig-f-save").onclick = async () => {
						const btn = document.getElementById("ig-f-save");
						const errBox = document.getElementById("ig-form-err");
						errBox.innerHTML = "";
						const groupName = nameEl.value.trim();
						if (!groupName) {
							errBox.innerHTML = `<div class="pp-alert pp-alert-error">Tên nhóm hàng là bắt buộc.</div>`;
							return;
						}
						btn.disabled = true;
						try {
							const payload = {
								item_group_name: groupName,
								parent_item_group: document.getElementById("ig-f-parent").value,
							};
							if (isEdit) {
								await PP.call(
									"pharma_supply_chain.api.catalog_masters.update_item_group",
									{ name: g.name, payload }
								);
								PP.toast(`Đã cập nhật nhóm hàng ${groupName}.`);
							} else {
								await PP.call(
									"pharma_supply_chain.api.catalog_masters.create_item_group",
									{ payload }
								);
								PP.toast(`Đã tạo nhóm hàng ${groupName}.`);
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

		function openDeleteGroupModal(g) {
			PP.openModal({
				title: `Xóa nhóm hàng — ${g.item_group_name}`,
				bodyHtml: `
					<div id="ig-del-err"></div>
					<p>Bạn có chắc muốn xóa nhóm hàng <strong>${PP.escape(g.item_group_name)}</strong>?</p>
					<div class="pp-alert pp-alert-info">Hệ thống sẽ chặn xóa nếu nhóm hàng đang được mặt hàng, nhóm con hoặc chứng từ tham chiếu.</div>
				`,
				footerHtml: `
					<button type="button" class="pp-btn" onclick="PharmaPortal.closeModal()">Đóng</button>
					<button type="button" class="pp-btn pp-btn-danger" id="ig-del-confirm">Xóa nhóm hàng</button>
				`,
				onMount() {
					document.getElementById("ig-del-confirm").onclick = async () => {
						const btn = document.getElementById("ig-del-confirm");
						const errBox = document.getElementById("ig-del-err");
						errBox.innerHTML = "";
						btn.disabled = true;
						try {
							await PP.call(
								"pharma_supply_chain.api.catalog_masters.delete_item_group",
								{ name: g.name }
							);
							PP.closeModal();
							PP.toast(`Đã xóa nhóm hàng ${g.item_group_name}.`);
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

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; kho / kiểm định › Nhóm hàng</div>
						<h1 class="pp-page-title">Quản lý nhóm hàng</h1>
						<div class="pp-page-subtitle">Tìm kiếm, tạo mới, cập nhật và xóa an toàn nhóm hàng (chỉ quản lý)</div>
					</div>
					<div class="pp-toolbar">
						<button type="button" class="pp-btn pp-btn-primary" id="ig-new-btn">+ Tạo nhóm hàng</button>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="gap:8px;flex-wrap:wrap;">
						<input type="search" id="ig-search-input" class="pp-input" style="min-width:260px;" placeholder="Tìm tên nhóm hàng..." value="${PP.escape(
							query
						)}" />
						<button type="button" class="pp-btn" id="ig-search-btn">Tìm kiếm</button>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Tên nhóm hàng</th>
									<th>Nhóm cha</th>
									<th style="width:160px;">Thao tác</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(g, idx) => `
										<tr>
											<td><strong>${PP.escape(g.item_group_name)}</strong></td>
											<td class="pp-help">${PP.escape(g.parent_item_group || "—")}</td>
											<td>
												<div style="display:flex;gap:6px;">
													<button type="button" class="pp-btn pp-btn-sm ig-edit-btn" data-idx="${idx}">Sửa</button>
													<button type="button" class="pp-btn pp-btn-sm pp-btn-danger ig-del-btn" data-idx="${idx}">Xóa</button>
												</div>
											</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="3" class="pp-empty">Không tìm thấy nhóm hàng phù hợp.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${
						hasMore
							? `<div style="padding:12px 16px;display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--pp-border);">
								<span class="pp-help">Đang hiển thị <strong>${rows.length}</strong> / ${total} nhóm hàng</span>
								<button type="button" class="pp-btn pp-btn-sm" id="ig-more-btn">Tải thêm</button>
							</div>`
							: `<div style="padding:10px 16px;border-top:1px solid var(--pp-border);" class="pp-help">Tổng cộng <strong>${total}</strong> nhóm hàng</div>`
					}
				</div>
			`;

			document.getElementById("ig-new-btn").onclick = () => openGroupFormModal(null);
			const runSearch = async () => {
				query = document.getElementById("ig-search-input").value.trim();
				await load(false);
				render();
			};
			document.getElementById("ig-search-btn").onclick = runSearch;
			document.getElementById("ig-search-input").onkeydown = (e) => {
				if (e.key === "Enter") runSearch();
			};
			const moreBtn = document.getElementById("ig-more-btn");
			if (moreBtn) {
				moreBtn.onclick = async () => {
					moreBtn.disabled = true;
					await load(true);
					render();
				};
			}
			container.querySelectorAll(".ig-edit-btn").forEach((btn) => {
				btn.onclick = () => openGroupFormModal(rows[Number(btn.getAttribute("data-idx"))]);
			});
			container.querySelectorAll(".ig-del-btn").forEach((btn) => {
				btn.onclick = () =>
					openDeleteGroupModal(rows[Number(btn.getAttribute("data-idx"))]);
			});
		}

		render();
	};
})();
