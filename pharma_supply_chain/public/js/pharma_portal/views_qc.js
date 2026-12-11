/* Pharma Supply Chain Portal — Views 4-6: Batch Detail (Release/Hold), Batch Release, Drug Recall */
(function () {
	const PP = window.PharmaPortal;

	/* Shared Dialogs for Batch Release & Batch Hold */
	PP.openReleaseDialog = async function (batchNo, onDone) {
		let availQty = 0;
		try {
			availQty =
				Number(
					await PP.call("pharma_supply_chain.batch_actions.get_quarantine_batch_qty", {
						batch_no: batchNo,
					})
				) || 0;
		} catch (_) {
			availQty = 0;
		}
		const defaultQty = availQty > 0 ? availQty : 1;

		PP.openModal({
			title: `Duyệt nhả lô (Release) — ${batchNo}`,
			bodyHtml: `
				<div id="pp-rel-err"></div>
				<div class="pp-alert pp-alert-info">
					Tồn khả dụng hiện tại ở <strong>Kho Cách Ly</strong>: <strong>${PP.fmtNum(availQty)}</strong>.
					Khi xác nhận sẽ tự động tạo &amp; Submit chứng từ <strong>Pharma Batch Release</strong> + <strong>Stock Entry</strong> chuyển sang Kho Bán Hàng.
				</div>
				<div style="display:flex;flex-direction:column;gap:12px;">
					<div class="pp-field">
						<label class="pp-label">Số lượng nhả (theo ĐVT tồn kho) <span class="pp-req">*</span></label>
						<input type="number" step="any" min="0.01" id="dlg-rel-qty" class="pp-input" value="${defaultQty}" />
					</div>
					<div class="pp-field">
						<label class="pp-label">Kết quả kiểm nhận QC <span class="pp-req">*</span></label>
						<textarea id="dlg-rel-notes" class="pp-textarea">Đạt kiểm định cảm quan, bao bì nguyên vẹn và hạn dùng hợp lệ.</textarea>
					</div>
				</div>
			`,
			footerHtml: `
				<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
				<button class="pp-btn pp-btn-primary" id="dlg-rel-confirm">Xác nhận nhả lô</button>
			`,
			onMount() {
				document.getElementById("dlg-rel-confirm").onclick = async () => {
					const btn = document.getElementById("dlg-rel-confirm");
					btn.disabled = true;
					document.getElementById("pp-rel-err").innerHTML = "";
					try {
						const res = await PP.call(
							"pharma_supply_chain.batch_actions.release_batch_from_form",
							{
								batch_no: batchNo,
								qty: Number(document.getElementById("dlg-rel-qty").value || 0),
								inspection_notes: document
									.getElementById("dlg-rel-notes")
									.value.trim(),
							}
						);
						PP.closeModal();
						PP.toast(
							`Đã duyệt nhả lô (${res.release}) và chuyển kho (${res.transfer}).`
						);
						await PP.refreshBootstrap();
						if (typeof onDone === "function") onDone(res);
					} catch (err) {
						btn.disabled = false;
						document.getElementById(
							"pp-rel-err"
						).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			},
		});
	};

	PP.openHoldDialog = function (batchNo, onDone) {
		PP.openModal({
			title: `Tạm giữ lô thuốc (Hold) — ${batchNo}`,
			bodyHtml: `
				<div id="pp-hold-err"></div>
				<div class="pp-alert pp-alert-warning">
					Lô chuyển sang <strong>Hold</strong> sẽ bị chặn xuất bán ngay lập tức trên mọi kênh; nếu lô đang có tồn ở <strong>Kho Bán Hàng</strong>, hệ thống tự động tạo phiếu chuyển kho đưa tồn về <strong>Kho Cách Ly</strong> (chuẩn GSP).
				</div>
				<div class="pp-field">
					<label class="pp-label">Lý do tạm giữ <span class="pp-req">*</span></label>
					<textarea id="dlg-hold-reason" class="pp-textarea" placeholder="Nhập lý do kiểm tra chất lượng / nghi ngờ cảm quan..."></textarea>
				</div>
			`,
			footerHtml: `
				<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
				<button class="pp-btn pp-btn-warning" id="dlg-hold-confirm">Xác nhận tạm giữ</button>
			`,
			onMount() {
				document.getElementById("dlg-hold-confirm").onclick = async () => {
					const btn = document.getElementById("dlg-hold-confirm");
					btn.disabled = true;
					document.getElementById("pp-hold-err").innerHTML = "";
					try {
						const res = await PP.call("pharma_supply_chain.batch_actions.hold_batch", {
							batch_no: batchNo,
							reason: document.getElementById("dlg-hold-reason").value.trim(),
						});
						PP.closeModal();
						const transferNote =
							res && res.transfer
								? ` và đã tự động chuyển ${PP.fmtNum(
										res.transferred_qty
								  )} về Kho Cách Ly (${res.transfer})`
								: "";
						PP.toast(
							`Lô ${batchNo} đã chuyển sang Tạm giữ (Hold)${transferNote}.`,
							"warning"
						);
						await PP.refreshBootstrap();
						if (typeof onDone === "function") onDone(res);
					} catch (err) {
						btn.disabled = false;
						document.getElementById(
							"pp-hold-err"
						).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			},
		});
	};

	PP.openDisposeDialog = function (
		{ itemCode, itemName, stockUom = "", batchNo = "", restrictedBalances = [] },
		onDone
	) {
		const validBalances = (restrictedBalances || []).filter((w) => Number(w.qty || 0) > 0);
		if (!validBalances.length) {
			PP.toast(
				"Không có tồn khả dụng tại Kho Cách Ly hoặc Kho Thu Hồi / Chờ Hủy để xuất hủy.",
				"warning"
			);
			return;
		}
		const firstBal = validBalances[0];
		PP.openModal({
			title: `Xuất hủy hàng (Material Issue) — ${batchNo || itemCode}`,
			bodyHtml: `
				<div id="pp-disp-err"></div>
				<div class="pp-alert pp-alert-error">
					<strong>Hành động xuất hủy kho không thể hoàn tác trên tồn khả dụng:</strong> Hệ thống sẽ lập &amp; Submit phiếu <strong>Stock Entry (Material Issue)</strong> trừ tồn vĩnh viễn tại kho hạn chế kèm biên bản lý do.
				</div>
				<div style="display:flex;flex-direction:column;gap:12px;">
					<div style="font-size:13px;">
						Mặt hàng: <strong>${PP.escape(itemName || itemCode)}</strong> (<span class="pp-mono">${PP.escape(
				itemCode
			)}</span>)${
				batchNo ? ` · Lô: <strong class="pp-mono">${PP.escape(batchNo)}</strong>` : ""
			}
					</div>
					<div class="pp-field">
						<label class="pp-label">Kho xuất hủy (Chỉ Kho Cách Ly / Kho Thu Hồi) <span class="pp-req">*</span></label>
						<select id="dlg-disp-wh" class="pp-select">
							${validBalances
								.map(
									(w) =>
										`<option value="${PP.escape(
											w.warehouse
										)}" data-max="${Number(w.qty || 0)}">${PP.escape(
											w.warehouse
										)} — Tồn: ${PP.fmtNum(w.qty)} ${PP.escape(
											stockUom
										)}</option>`
								)
								.join("")}
						</select>
					</div>
					<div class="pp-field">
						<label class="pp-label">Số lượng xuất hủy (${PP.escape(
							stockUom || "ĐVT tồn kho"
						)}) <span class="pp-req">*</span></label>
						<input type="number" step="any" min="0.01" max="${Number(
							firstBal.qty || 0
						)}" id="dlg-disp-qty" class="pp-input" value="${Number(
				firstBal.qty || 0
			)}" />
					</div>
					<div class="pp-field">
						<label class="pp-label">Lý do / Số biên bản xuất hủy <span class="pp-req">*</span></label>
						<textarea id="dlg-disp-reason" class="pp-textarea" placeholder="VD: Biên bản hủy số BBH-2026-01 — Lô quá hạn sử dụng / bị thu hồi theo công văn..."></textarea>
					</div>
				</div>
			`,
			footerHtml: `
				<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
				<button class="pp-btn pp-btn-danger" id="dlg-disp-confirm">🗑 Xác nhận xuất hủy</button>
			`,
			onMount() {
				const whSel = document.getElementById("dlg-disp-wh");
				const qtyEl = document.getElementById("dlg-disp-qty");
				whSel.onchange = () => {
					const opt = whSel.options[whSel.selectedIndex];
					const maxQ = Number((opt && opt.getAttribute("data-max")) || 0);
					qtyEl.max = String(maxQ);
					qtyEl.value = String(maxQ);
				};
				document.getElementById("dlg-disp-confirm").onclick = async () => {
					const btn = document.getElementById("dlg-disp-confirm");
					const errBox = document.getElementById("pp-disp-err");
					errBox.innerHTML = "";
					btn.disabled = true;
					try {
						const res = await PP.call(
							"pharma_supply_chain.api.portal.dispose_restricted_stock",
							{
								warehouse: whSel.value,
								item_code: itemCode,
								batch_no: batchNo || null,
								qty: Number(qtyEl.value || 0),
								reason: document.getElementById("dlg-disp-reason").value.trim(),
							}
						);
						PP.closeModal();
						PP.toast(
							`Đã xuất hủy ${PP.fmtNum(res.qty)} ${res.uom} tại ${res.warehouse} (${
								res.stock_entry
							}).`,
							"warning"
						);
						await PP.refreshBootstrap();
						if (typeof onDone === "function") onDone(res);
					} catch (err) {
						btn.disabled = false;
						errBox.innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
							err.message
						)}</div>`;
					}
				};
			},
		});
	};

	/* 4. SCR-BAT-001: Lô thuốc & Chi tiết lô */
	PP.views.batches = async function (container, param = "") {
		const caps = PP.state.boot.capabilities || {};

		// If param matches an exact batch ID, show detail screen
		if (param) {
			try {
				const detail = await PP.call("pharma_supply_chain.api.portal.get_batch_detail", {
					batch_no: param,
				});
				return renderBatchDetail(detail);
			} catch (_) {
				// Fallback to search list if param is a search keyword
			}
		}

		let currentStatus = "";
		let currentSearch = param || "";
		const batchPage = PP.pageState();
		let rows = [];

		async function loadBatches(append = false) {
			const res = await PP.call("pharma_supply_chain.api.portal.list_batches", {
				status: currentStatus,
				search: currentSearch,
				limit: 20,
				start: append ? batchPage.start : 0,
			});
			if (!append) batchPage.rows = [];
			PP.applyPage(batchPage, res, append);
			rows = batchPage.rows;
		}

		function renderBatchList() {
			const statuses = ["", "Quarantine", "Released", "Hold", "Recalled"];
			const statusLabels = {
				"": "Tất cả",
				Quarantine: "Quarantine",
				Released: "Released",
				Hold: "Hold",
				Recalled: "Recalled",
			};

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; Kho › Lô thuốc (Batch)</div>
						<h1 class="pp-page-title">Quản lý Lô thuốc (Batch)</h1>
						<div class="pp-page-subtitle">Kiểm soát hạn dùng, trạng thái chất lượng QC và truy vết tồn kho theo từng lô</div>
					</div>
					<div class="pp-toolbar">
						${
							caps.can_manage_qc
								? `<button class="pp-btn" onclick="PharmaPortal.navigate('batch-releases')">Phiếu duyệt nhả lô →</button>`
								: ""
						}
						${
							caps.can_manage_qc
								? `<button class="pp-btn pp-btn-danger" onclick="PharmaPortal.navigate('drug-recalls')">⚠ Thu hồi lô</button>`
								: ""
						}
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-filter-bar" style="justify-content:space-between;">
						<div class="pp-tabs">
							${statuses
								.map(
									(st) =>
										`<button type="button" class="pp-tab ${
											currentStatus === st ? "active" : ""
										}" data-st="${st}">${statusLabels[st]}</button>`
								)
								.join("")}
						</div>
						<div style="display:flex;gap:8px;">
							<input type="text" id="bat-search" class="pp-input" style="width:240px;" placeholder="Tìm mã lô hoặc mã thuốc..." value="${PP.escape(
								currentSearch
							)}" />
							<button class="pp-btn" id="bat-search-btn">Tìm</button>
						</div>
					</div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã lô (Batch ID)</th>
									<th>Thuốc</th>
									<th>Hạn dùng</th>
									<th>Thời hạn còn lại</th>
									<th>Trạng thái QC</th>
									<th class="pp-num">Tồn Cách Ly</th>
									<th class="pp-num">Tồn Kho Bán</th>
									<th>Người duyệt / Cập nhật</th>
								</tr>
							</thead>
							<tbody>
								${
									rows.length
										? rows
												.map(
													(b) => `
										<tr class="pp-clickable" data-batch="${PP.escape(b.name)}">
											<td class="pp-mono"><strong>${PP.escape(b.name)}</strong></td>
											<td>
												<div style="font-weight:600;">${PP.escape(b.item_name || b.item)}</div>
												<div class="pp-help pp-mono">${PP.escape(b.item)}</div>
											</td>
											<td>${PP.fmtDate(b.expiry_date)}</td>
											<td>${PP.expiryBadge(b.days_to_expiry)}</td>
											<td>${PP.statusPill(b.pharma_quality_status)}</td>
											<td class="pp-num">${PP.fmtNum(b.quarantine_qty)} ${PP.escape(b.stock_uom || "")}</td>
											<td class="pp-num"><strong>${PP.fmtNum(b.sales_qty)}</strong> ${PP.escape(b.stock_uom || "")}</td>
											<td class="pp-help">${PP.escape(b.pharma_approved_by || "—")}</td>
										</tr>`
												)
												.join("")
										: `<tr><td colspan="8" class="pp-empty">Không có lô thuốc nào khớp bộ lọc.</td></tr>`
								}
							</tbody>
						</table>
					</div>
					${PP.moreButtonHtml(batchPage, "bat-more")}
				</div>
			`;

			container.querySelectorAll(".pp-tab[data-st]").forEach((tab) => {
				tab.onclick = async () => {
					currentStatus = tab.getAttribute("data-st");
					currentSearch = document.getElementById("bat-search").value.trim();
					await loadBatches(false);
					renderBatchList();
				};
			});

			document.getElementById("bat-search-btn").onclick = async () => {
				currentSearch = document.getElementById("bat-search").value.trim();
				await loadBatches(false);
				renderBatchList();
			};

			const batMore = document.getElementById("bat-more");
			if (batMore)
				batMore.onclick = async () => {
					batMore.disabled = true;
					await loadBatches(true);
					renderBatchList();
				};

			container.querySelectorAll("tr[data-batch]").forEach((tr) => {
				tr.onclick = () => PP.navigate("batches", tr.getAttribute("data-batch"));
			});
		}

		function renderBatchDetail(detail) {
			const b = detail.batch;
			const st = b.pharma_quality_status;
			const canRelease = caps.can_manage_qc && ["Quarantine", "Hold"].includes(st);
			const canHold =
				(caps.can_hold_batch ?? caps.can_manage_qc) &&
				["Quarantine", "Released"].includes(st);
			const restrictedBalances = (detail.balances || []).filter(
				(w) =>
					(w.role_tag === "Quarantine" || w.role_tag === "Return") &&
					Number(w.qty || 0) > 0
			);
			const canDispose = caps.can_manage_qc && restrictedBalances.length > 0;

			let bannerHtml = "";
			if (st === "Quarantine") {
				bannerHtml = `<div class="pp-alert pp-alert-warning"><strong>Cách ly (Quarantine):</strong> Lô đang chờ kiểm định chất lượng và bị khóa xuất bán. Chỉ Quản lý (Stock Manager) mới có quyền Duyệt nhả lô.</div>`;
			} else if (st === "Released") {
				bannerHtml = `<div class="pp-alert pp-alert-success"><strong>Đã duyệt nhả (Released):</strong> Lô đủ điều kiện xuất bán theo nguyên tắc FEFO khi còn hạn sử dụng.</div>`;
			} else if (st === "Hold") {
				bannerHtml = `<div class="pp-alert pp-alert-error"><strong>Đang tạm giữ (Hold):</strong> Đang khóa xuất bán trên toàn hệ thống. Lý do: <em>${PP.escape(
					b.pharma_hold_reason || "Không ghi chú"
				)}</em></div>`;
			} else if (st === "Recalled") {
				bannerHtml = `<div class="pp-alert pp-alert-error"><strong>Đã thu hồi (Recalled — Trạng thái cuối):</strong> Lô bị khóa bán vĩnh viễn và không thể mở bán hay chuyển trạng thái lại.</div>`;
			}

			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb"><a href="#batches">Lô thuốc</a> › ${PP.escape(b.name)}</div>
						<h1 class="pp-page-title">
							<span class="pp-mono">${PP.escape(b.name)}</span>
							${PP.statusPill(st)}
						</h1>
						<div class="pp-page-subtitle">${PP.escape(b.item_name)} (${PP.escape(b.item)}) — ${PP.escape(
				b.active_ingredient
			)} ${PP.escape(b.strength)}</div>
					</div>
					<div class="pp-toolbar">
						<button class="pp-btn" onclick="PharmaPortal.navigate('batches')">← Danh sách lô</button>
						${
							canRelease
								? `<button class="pp-btn pp-btn-primary" id="bat-btn-release">✓ Duyệt nhả lô (Release)</button>`
								: ""
						}
						${
							canHold
								? `<button class="pp-btn pp-btn-warning" id="bat-btn-hold">⏸ Giữ lô (Hold)</button>`
								: ""
						}
						${
							canDispose
								? `<button class="pp-btn pp-btn-danger" id="bat-btn-dispose">🗑 Xuất hủy hàng</button>`
								: ""
						}
					</div>
				</div>

				${bannerHtml}

				<div class="pp-form-grid">
					<div class="pp-panel">
						<div class="pp-panel-header"><h2 class="pp-panel-title">Thông tin Lô &amp; Trạng thái Chất lượng</h2></div>
						<div class="pp-panel-body">
							<div class="pp-form-grid">
								<div class="pp-field">
									<label class="pp-label">Mã lô (Batch ID)</label>
									<input class="pp-input pp-mono" value="${PP.escape(b.name)}" readonly />
								</div>
								<div class="pp-field">
									<label class="pp-label">Trạng thái QC (Chỉ đọc — bảo vệ bởi Server Hook)</label>
									<input class="pp-input" value="${PP.escape(st)}" readonly />
								</div>
								<div class="pp-field">
									<label class="pp-label">Hạn sử dụng</label>
									<input class="pp-input" value="${PP.fmtDate(b.expiry_date)}" readonly />
								</div>
								<div class="pp-field">
									<label class="pp-label">Đánh giá hạn dùng</label>
									<div style="padding-top:6px;">${PP.expiryBadge(b.days_to_expiry)}</div>
								</div>
								<div class="pp-field">
									<label class="pp-label">Người phê duyệt / cập nhật cuối</label>
									<input class="pp-input" value="${PP.escape(b.pharma_approved_by || "—")}" readonly />
								</div>
								<div class="pp-field">
									<label class="pp-label">Thời điểm phê duyệt / cập nhật</label>
									<input class="pp-input" value="${PP.fmtDateTime(b.pharma_approved_on)}" readonly />
								</div>
								${
									b.pharma_hold_reason
										? `<div class="pp-field pp-col-span-2">
											<label class="pp-label">Lý do tạm giữ (Hold Reason)</label>
											<input class="pp-input" value="${PP.escape(b.pharma_hold_reason)}" readonly />
										</div>`
										: ""
								}
							</div>
						</div>
					</div>

					<div class="pp-panel">
						<div class="pp-panel-header"><h2 class="pp-panel-title">Số dư Tồn kho theo Kho (Stock Ledger)</h2></div>
						<div class="pp-table-wrap">
							<table class="pp-table">
								<thead>
									<tr>
										<th>Kho</th>
										<th>Phân quyền bán</th>
										<th class="pp-num">Số lượng tồn</th>
									</tr>
								</thead>
								<tbody>
									${(detail.balances || [])
										.map(
											(w) => `
										<tr>
											<td class="pp-mono">${PP.escape(w.warehouse)}</td>
											<td>${
												w.restricted
													? `<span class="pp-pill pp-pill-quarantine">Cấm bán</span>`
													: `<span class="pp-pill pp-pill-released">Kho bán</span>`
											}</td>
											<td class="pp-num"><strong>${PP.fmtNum(w.qty)}</strong> ${PP.escape(b.stock_uom)}</td>
										</tr>`
										)
										.join("")}
								</tbody>
							</table>
						</div>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử Chứng từ Duyệt nhả &amp; Thu hồi liên quan</h2></div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Loại chứng từ</th>
									<th>Mã chứng từ</th>
									<th>Chi tiết / Kết quả kiểm nhận</th>
									<th>Chứng từ kho sinh tự động</th>
									<th>Thời gian</th>
								</tr>
							</thead>
							<tbody>
								${(detail.releases || [])
									.map(
										(r) => `
									<tr>
										<td><span class="pp-pill pp-pill-released">Duyệt nhả lô</span></td>
										<td class="pp-mono"><strong>${PP.escape(r.name)}</strong></td>
										<td>Nhả <strong>${PP.fmtNum(r.qty)} ${PP.escape(b.stock_uom)}</strong> — ${PP.escape(
											r.inspection_notes
										)}</td>
										<td class="pp-mono">${PP.escape(r.transfer || "—")}</td>
										<td>${PP.fmtDateTime(r.creation)}</td>
									</tr>`
									)
									.join("")}
								${(detail.recalls || [])
									.map(
										(rc) => `
									<tr>
										<td><span class="pp-pill pp-pill-recalled">Thu hồi lô</span></td>
										<td class="pp-mono"><strong>${PP.escape(rc.name)}</strong></td>
										<td>${PP.escape(rc.reason)} (Duyệt bởi: ${PP.escape(rc.approved_by || "—")})</td>
										<td>Khóa bán vĩnh viễn</td>
										<td>${PP.fmtDateTime(rc.creation)}</td>
									</tr>`
									)
									.join("")}
								${
									!detail.releases.length && !detail.recalls.length
										? `<tr><td colspan="5" class="pp-empty">Chưa phát sinh chứng từ duyệt nhả hoặc thu hồi cho lô này.</td></tr>`
										: ""
								}
							</tbody>
						</table>
					</div>
				</div>
			`;

			const relBtn = document.getElementById("bat-btn-release");
			if (relBtn)
				relBtn.onclick = () =>
					PP.openReleaseDialog(b.name, () => PP.views.batches(container, b.name));

			const holdBtn = document.getElementById("bat-btn-hold");
			if (holdBtn)
				holdBtn.onclick = () =>
					PP.openHoldDialog(b.name, () => PP.views.batches(container, b.name));

			const disposeBtn = document.getElementById("bat-btn-dispose");
			if (disposeBtn)
				disposeBtn.onclick = () =>
					PP.openDisposeDialog(
						{
							itemCode: b.item,
							itemName: b.item_name,
							stockUom: b.stock_uom,
							batchNo: b.name,
							restrictedBalances,
						},
						() => PP.views.batches(container, b.name)
					);
		}

		await loadBatches();
		renderBatchList();
	};

	/* 5. SCR-PBR-001: Phiếu duyệt nhả lô (Pharma Batch Release) & Vật tư / Thiết bị Serial */
	PP.views["batch-releases"] = async function (container, param = "") {
		const [releases, batches, nonBatchData] = await Promise.all([
			PP.list("pharma_supply_chain.api.portal.list_batch_releases", { limit: 100 }),
			PP.list("pharma_supply_chain.api.portal.list_batches", { limit: 100 }),
			PP.call("pharma_supply_chain.api.portal.list_quarantine_non_batch_items").catch(
				() => ({
					items: [],
					history: [],
				})
			),
		]);
		const eligibleBatches = batches.filter((b) => b.pharma_quality_status !== "Recalled");
		const nonBatchItems = (nonBatchData && nonBatchData.items) || [];
		const nonBatchHistory = (nonBatchData && nonBatchData.history) || [];
		let activeTab = param === "non-batch" ? "non-batch" : "batch";

		function render() {
			container.innerHTML = `
				<div class="pp-page-header">
					<div>
						<div class="pp-page-crumb">Danh mục &amp; Kho › Duyệt nhả hàng từ Kho Cách Ly</div>
						<h1 class="pp-page-title">Duyệt nhả lô &amp; Vật tư / Thiết bị</h1>
						<div class="pp-page-subtitle">Phê duyệt QC và tự động điều chuyển hàng từ Kho Cách Ly sang Kho Bán Hàng</div>
					</div>
				</div>

				<div class="pp-tabs" style="margin-bottom:14px;">
					<button type="button" class="pp-tab ${
						activeTab === "batch" ? "active" : ""
					}" data-pbr-tab="batch">Duyệt nhả theo Lô (Batch)</button>
					<button type="button" class="pp-tab ${
						activeTab === "non-batch" ? "active" : ""
					}" data-pbr-tab="non-batch">Duyệt nhả Vật tư / Thiết bị Serial ${
				nonBatchItems.length
					? `<span class="pp-pill pp-pill-quarantine" style="margin-left:6px;padding:0 6px;font-size:11px;">${nonBatchItems.length}</span>`
					: ""
			}</button>
				</div>

				${activeTab === "batch" ? renderBatchTab() : renderNonBatchTab()}
			`;

			container.querySelectorAll(".pp-tab[data-pbr-tab]").forEach((tab) => {
				tab.onclick = () => {
					activeTab = tab.getAttribute("data-pbr-tab");
					render();
				};
			});

			if (activeTab === "batch") bindBatchTabEvents();
			else bindNonBatchTabEvents();
		}

		function renderBatchTab() {
			return `
				<div id="pbr-err"></div>
				<div class="pp-panel">
					<div class="pp-panel-header"><h2 class="pp-panel-title">Lập Phiếu duyệt nhả lô mới</h2></div>
					<div class="pp-panel-body">
						<div id="pbr-stock-banner" class="pp-alert pp-alert-info">Chọn một lô để kiểm tra tồn khả dụng tại Kho Cách Ly.</div>
						<div class="pp-form-grid-3">
							<div class="pp-field">
								<label class="pp-label">Mã lô (Batch) <span class="pp-req">*</span></label>
								<select id="pbr-batch" class="pp-select">
									<option value="">— Chọn lô cần duyệt nhả —</option>
									${eligibleBatches
										.map(
											(b) =>
												`<option value="${PP.escape(b.name)}">${PP.escape(
													b.name
												)} — ${PP.escape(b.item_name || b.item)} (${
													b.pharma_quality_status
												}, tồn cách ly: ${b.quarantine_qty})</option>`
										)
										.join("")}
								</select>
							</div>
							<div class="pp-field">
								<label class="pp-label">Số lượng nhả (Stock UOM) <span class="pp-req">*</span></label>
								<input type="number" step="any" min="0.01" id="pbr-qty" class="pp-input" value="" placeholder="Nhập số lượng > 0" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Phiếu điều chuyển (Stock Entry)</label>
								<input class="pp-input" value="Tự động sinh MAT-STE khi Gửi (Submit)" readonly />
							</div>
							<div class="pp-field pp-col-span-2" style="grid-column:span 3;">
								<label class="pp-label">Kết quả kiểm nhận <span class="pp-req">*</span></label>
								<textarea id="pbr-notes" class="pp-textarea">Đạt kiểm tra cảm quan, bao bì nguyên vẹn, nhãn phụ và hạn dùng hợp lệ.</textarea>
							</div>
						</div>
						<div style="margin-top:14px;display:flex;justify-content:flex-end;">
							<button class="pp-btn pp-btn-primary" id="pbr-submit">Lưu &amp; Gửi (Submit) Duyệt nhả lô</button>
						</div>
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-panel-header"><h2 class="pp-panel-title">Danh sách Phiếu duyệt nhả lô đã xác nhận (${
						releases.length
					})</h2></div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã phiếu</th>
									<th>Mã lô</th>
									<th>Thuốc</th>
									<th class="pp-num">Số lượng nhả</th>
									<th>Kết quả kiểm nhận</th>
									<th>Phiếu chuyển kho (Stock Entry)</th>
									<th>Thời gian</th>
								</tr>
							</thead>
							<tbody>
								${
									releases.length
										? releases
												.map(
													(r) => `
											<tr>
												<td class="pp-mono"><strong>${PP.escape(r.name)}</strong></td>
												<td><a href="#batches/${encodeURIComponent(r.batch_no)}" class="pp-mono">${PP.escape(
														r.batch_no
													)}</a></td>
												<td>${PP.escape(r.item_name || r.item)}</td>
												<td class="pp-num"><strong>${PP.fmtNum(r.qty)}</strong> ${PP.escape(r.uom || "")}</td>
												<td>${PP.escape(r.inspection_notes)}</td>
												<td class="pp-mono">${PP.escape(r.transfer || "—")}</td>
												<td>${PP.fmtDateTime(r.creation)}</td>
											</tr>`
												)
												.join("")
										: `<tr><td colspan="7" class="pp-empty">Chưa có phiếu duyệt nhả lô nào.</td></tr>`
								}
							</tbody>
						</table>
					</div>
				</div>
			`;
		}

		function renderNonBatchTab() {
			return `
				<div id="nb-err"></div>
				<div class="pp-panel">
					<div class="pp-panel-header">
						<h2 class="pp-panel-title">Duyệt nhả Vật tư &amp; Thiết bị Serial từ Kho Cách Ly</h2>
						<span class="pp-pill pp-pill-info">Chỉ Quản lý kho / Admin</span>
					</div>
					<div class="pp-panel-body">
						<div class="pp-alert pp-alert-info">
							Dành cho vật tư y tế và thiết bị theo số Serial (<code>has_batch_no = 0</code>) đang nằm tại <strong>${PP.escape(
								(nonBatchData && nonBatchData.quarantine_warehouse) ||
									"Kho Cách Ly"
							)}</strong>. Hệ thống tự động tạo <strong>Stock Entry (Material Transfer)</strong> sang <strong>${PP.escape(
				(nonBatchData && nonBatchData.sales_warehouse) || "Kho Bán Hàng"
			)}</strong> kèm dấu vết kiểm nhận QC.
						</div>
						${
							nonBatchItems.length
								? `
						<div class="pp-form-grid-3">
							<div class="pp-field">
								<label class="pp-label">Mặt hàng tại Kho Cách Ly <span class="pp-req">*</span></label>
								<select id="nb-item" class="pp-select">
									<option value="">— Chọn vật tư / thiết bị —</option>
									${nonBatchItems
										.map(
											(it) =>
												`<option value="${PP.escape(
													it.item_code
												)}">${PP.escape(it.item_code)} — ${PP.escape(
													it.item_name
												)} (Tồn: ${PP.fmtNum(
													it.quarantine_qty
												)} ${PP.escape(it.stock_uom)}${
													it.has_serial_no ? " · Serial" : ""
												})</option>`
										)
										.join("")}
								</select>
							</div>
							<div class="pp-field">
								<label class="pp-label">Số lượng duyệt nhả <span class="pp-req">*</span></label>
								<input type="number" step="any" min="1" id="nb-qty" class="pp-input" value="" placeholder="Nhập số lượng > 0" />
							</div>
							<div class="pp-field">
								<label class="pp-label">Phân loại theo dõi</label>
								<input id="nb-tracking-info" class="pp-input" value="—" readonly />
							</div>
							<div id="nb-serial-box" class="pp-field" style="grid-column:span 3;display:none;"></div>
							<div class="pp-field" style="grid-column:span 3;">
								<label class="pp-label">Kết quả kiểm nhận QC <span class="pp-req">*</span></label>
								<textarea id="nb-notes" class="pp-textarea">Đạt kiểm tra cảm quan, tem nhãn và tình trạng thiết bị/vật tư nguyên vẹn.</textarea>
							</div>
						</div>
						<div style="margin-top:14px;display:flex;justify-content:flex-end;">
							<button type="button" class="pp-btn pp-btn-primary" id="nb-submit">✓ Duyệt nhả sang Kho Bán Hàng</button>
						</div>`
								: `<div class="pp-empty">Hiện không có vật tư hoặc thiết bị Serial nào đang chờ duyệt nhả tại Kho Cách Ly.</div>`
						}
					</div>
				</div>

				<div class="pp-panel">
					<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử Duyệt nhả Vật tư / Thiết bị Serial (${
						nonBatchHistory.length
					})</h2></div>
					<div class="pp-table-wrap">
						<table class="pp-table">
							<thead>
								<tr>
									<th>Mã phiếu kho (Stock Entry)</th>
									<th>Chi tiết mặt hàng &amp; Serial</th>
									<th>Ghi chú kiểm nhận QC</th>
									<th>Người duyệt</th>
									<th>Thời gian</th>
								</tr>
							</thead>
							<tbody>
								${
									nonBatchHistory.length
										? nonBatchHistory
												.map(
													(h) => `
											<tr>
												<td class="pp-mono"><strong>${PP.escape(h.name)}</strong></td>
												<td>${(h.items || [])
													.map(
														(it) =>
															`<div><strong>${PP.escape(
																it.item_code
															)}</strong> × ${PP.fmtNum(
																it.qty
															)} ${PP.escape(it.uom || "")}${
																it.serial_no
																	? ` <span class="pp-pill pp-pill-info pp-mono">SN: ${PP.escape(
																			String(it.serial_no)
																				.split("\n")
																				.join(", ")
																	  )}</span>`
																	: ""
															}</div>`
													)
													.join("")}</td>
												<td>${PP.escape(h.remarks || "—")}</td>
												<td>${PP.escape(h.owner || "—")}</td>
												<td>${PP.fmtDateTime(h.creation)}</td>
											</tr>`
												)
												.join("")
										: `<tr><td colspan="5" class="pp-empty">Chưa có phiếu duyệt nhả vật tư / thiết bị nào.</td></tr>`
								}
							</tbody>
						</table>
					</div>
				</div>
			`;
		}

		function bindBatchTabEvents() {
			const batchSel = document.getElementById("pbr-batch");
			const banner = document.getElementById("pbr-stock-banner");
			const qtyInput = document.getElementById("pbr-qty");

			batchSel.onchange = async () => {
				if (!batchSel.value) return;
				const avail =
					Number(
						await PP.call(
							"pharma_supply_chain.batch_actions.get_quarantine_batch_qty",
							{
								batch_no: batchSel.value,
							}
						)
					) || 0;
				const found = eligibleBatches.find((b) => b.name === batchSel.value);
				banner.className =
					avail > 0 ? "pp-alert pp-alert-info" : "pp-alert pp-alert-warning";
				banner.innerHTML = `Lô <strong>${PP.escape(batchSel.value)}</strong> (${PP.escape(
					(found && found.item_name) || ""
				)}) — Hạn dùng: <strong>${PP.fmtDate(
					found && found.expiry_date
				)}</strong> — Tồn khả dụng tại Kho Cách Ly: <strong>${PP.fmtNum(avail)}</strong>.`;
				if (avail > 0) qtyInput.value = avail;
			};

			document.getElementById("pbr-submit").onclick = async () => {
				const btn = document.getElementById("pbr-submit");
				btn.disabled = true;
				document.getElementById("pbr-err").innerHTML = "";
				try {
					const res = await PP.call(
						"pharma_supply_chain.api.portal.create_batch_release",
						{
							batch_no: batchSel.value,
							qty: Number(qtyInput.value || 0),
							inspection_notes: document.getElementById("pbr-notes").value.trim(),
						}
					);
					PP.toast(
						`Đã duyệt nhả lô (${res.release}) và tạo phiếu chuyển kho (${res.transfer}).`
					);
					await PP.refreshBootstrap();
					PP.views["batch-releases"](container, "batch");
				} catch (err) {
					btn.disabled = false;
					document.getElementById(
						"pbr-err"
					).innerHTML = `<div class="pp-alert pp-alert-error"><strong>Không thể duyệt nhả lô:</strong> ${PP.escape(
						err.message
					)}</div>`;
				}
			};
		}

		function bindNonBatchTabEvents() {
			const itemSel = document.getElementById("nb-item");
			const qtyInput = document.getElementById("nb-qty");
			const trackInput = document.getElementById("nb-tracking-info");
			const serialBox = document.getElementById("nb-serial-box");
			const submitBtn = document.getElementById("nb-submit");
			if (!itemSel || !submitBtn) return;

			itemSel.onchange = () => {
				const found = nonBatchItems.find((it) => it.item_code === itemSel.value);
				if (!found) {
					qtyInput.value = "";
					qtyInput.readOnly = false;
					trackInput.value = "—";
					serialBox.style.display = "none";
					serialBox.innerHTML = "";
					return;
				}
				if (found.has_serial_no) {
					const serials = found.available_serials || [];
					trackInput.value = `Quản lý theo Serial (${serials.length} mã khả dụng)`;
					qtyInput.value = serials.length;
					qtyInput.readOnly = true;
					serialBox.style.display = "block";
					serialBox.innerHTML = `
						<label class="pp-label">Chọn mã Serial cần duyệt nhả <span class="pp-req">*</span></label>
						<div style="max-height:160px;overflow-y:auto;border:1px solid var(--pp-border);border-radius:6px;padding:10px;display:flex;flex-wrap:wrap;gap:8px;">
							${serials
								.map(
									(sn) => `
								<label class="pp-check-row" style="padding:4px 8px;border:1px solid var(--pp-border);border-radius:6px;">
									<input type="checkbox" class="nb-serial-chk" value="${PP.escape(sn)}" checked />
									<span class="pp-mono">${PP.escape(sn)}</span>
								</label>`
								)
								.join("")}
						</div>
					`;
					serialBox.querySelectorAll(".nb-serial-chk").forEach((chk) => {
						chk.onchange = () => {
							qtyInput.value =
								serialBox.querySelectorAll(".nb-serial-chk:checked").length;
						};
					});
				} else {
					trackInput.value = `Vật tư thường (ĐVT: ${found.stock_uom})`;
					qtyInput.value = found.quarantine_qty;
					qtyInput.readOnly = false;
					serialBox.style.display = "none";
					serialBox.innerHTML = "";
				}
			};

			submitBtn.onclick = async () => {
				const found = nonBatchItems.find((it) => it.item_code === itemSel.value);
				const errBox = document.getElementById("nb-err");
				errBox.innerHTML = "";
				if (!found) {
					errBox.innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng chọn mặt hàng cần duyệt nhả.</div>`;
					return;
				}
				const serials = found.has_serial_no
					? Array.from(serialBox.querySelectorAll(".nb-serial-chk:checked")).map(
							(el) => el.value
					  )
					: [];
				submitBtn.disabled = true;
				try {
					const res = await PP.call(
						"pharma_supply_chain.api.portal.release_non_batch_item",
						{
							item_code: found.item_code,
							qty: Number(qtyInput.value || 0),
							inspection_notes: document.getElementById("nb-notes").value.trim(),
							serial_nos: serials,
						}
					);
					PP.toast(
						`Đã duyệt nhả ${PP.fmtNum(res.qty)} ${res.uom} ${
							res.item_code
						} sang Kho Bán Hàng (${res.transfer}).`
					);
					await PP.refreshBootstrap();
					PP.views["batch-releases"](container, "non-batch");
				} catch (err) {
					submitBtn.disabled = false;
					errBox.innerHTML = `<div class="pp-alert pp-alert-error"><strong>Không thể duyệt nhả:</strong> ${PP.escape(
						err.message
					)}</div>`;
				}
			};
		}

		render();
	};

	/* 6. SCR-REC-001: Phiếu thu hồi lô thuốc (Drug Recall) & Xuất hủy hàng */
	PP.views["drug-recalls"] = async function (container) {
		const settings = (PP.state.boot && PP.state.boot.settings) || {};
		const [recalls, batches, disposals] = await Promise.all([
			PP.list("pharma_supply_chain.api.portal.list_drug_recalls", { limit: 100 }),
			PP.list("pharma_supply_chain.api.portal.list_batches", { limit: 100 }),
			PP.call("pharma_supply_chain.api.portal.list_disposal_entries").catch(() => []),
		]);
		const recallable = batches.filter((b) => b.pharma_quality_status !== "Recalled");
		const disposableBatches = batches.filter(
			(b) =>
				Number(b.return_qty || 0) > 0 ||
				(Number(b.quarantine_qty || 0) > 0 &&
					(b.pharma_quality_status === "Recalled" ||
						b.pharma_quality_status === "Hold" ||
						(b.days_to_expiry !== null &&
							b.days_to_expiry !== undefined &&
							Number(b.days_to_expiry) <= 0)))
		);

		container.innerHTML = `
			<div class="pp-page-header">
				<div>
					<div class="pp-page-crumb">Thu hồi &amp; Báo cáo › Thu hồi lô &amp; Xuất hủy hàng</div>
					<h1 class="pp-page-title">Thu hồi lô thuốc &amp; Xuất hủy hàng</h1>
					<div class="pp-page-subtitle">Phát lệnh thu hồi (tự động chuyển tồn về Kho Thu Hồi / Chờ Hủy) và lập phiếu xuất hủy (Material Issue) cho hàng thu hồi / hết hạn</div>
				</div>
			</div>

			<div id="rec-err"></div>
			<div class="pp-panel">
				<div class="pp-panel-header"><h2 class="pp-panel-title">Phát lệnh Thu hồi lô mới</h2></div>
				<div class="pp-panel-body">
					<div class="pp-alert pp-alert-warning">
						Khi xác nhận thu hồi, các lô được chọn sẽ chuyển sang <strong>Recalled</strong> (khóa bán vĩnh viễn) và toàn bộ tồn kho dương tại <strong>Kho Bán Hàng / Kho Cách Ly</strong> sẽ tự động chuyển về <strong>${PP.escape(
							settings.return_warehouse || "Kho Thu Hồi / Chờ Hủy"
						)}</strong>.
					</div>
					<div class="pp-field" style="margin-bottom:14px;">
						<label class="pp-label">Lý do &amp; nguồn thông báo thu hồi <span class="pp-req">*</span></label>
						<textarea id="rec-reason" class="pp-textarea" placeholder="VD: Công văn thu hồi từ Cục Quản lý Dược / Nhà sản xuất do không đạt chỉ tiêu độ hòa tan..."></textarea>
					</div>
					<div class="pp-field">
						<label class="pp-label">Chọn các lô bị ảnh hưởng (Giữ Ctrl để chọn nhiều lô hoặc tích chọn bên dưới) <span class="pp-req">*</span></label>
						<div style="max-height:200px;overflow-y:auto;border:1px solid var(--pp-border);border-radius:6px;padding:10px;display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;">
							${
								recallable.length
									? recallable
											.map(
												(b) => `
										<label class="pp-check-row" style="padding:6px 8px;border:1px solid var(--pp-border);border-radius:6px;">
											<input type="checkbox" class="rec-batch-chk" value="${PP.escape(b.name)}" data-item="${PP.escape(
													b.item
												)}" />
											<span><strong class="pp-mono">${PP.escape(b.name)}</strong> — ${PP.escape(
													b.item_name || b.item
												)} (${PP.escape(b.pharma_quality_status)})</span>
										</label>`
											)
											.join("")
									: `<div class="pp-help">Tất cả các lô hiện tại đã ở trạng thái Recalled.</div>`
							}
						</div>
					</div>
					<div style="margin-top:14px;display:flex;justify-content:flex-end;">
						<button class="pp-btn pp-btn-danger" id="rec-open-confirm">⚠ Xác nhận &amp; Gửi lệnh Thu hồi</button>
					</div>
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header">
					<h2 class="pp-panel-title">Lô chờ xử lý / Xuất hủy tại Kho Thu Hồi &amp; Kho Cách Ly (${
						disposableBatches.length
					})</h2>
					<span class="pp-pill pp-pill-recalled">Material Issue</span>
				</div>
				<div class="pp-table-wrap">
					<table class="pp-table">
						<thead>
							<tr>
								<th>Mã lô</th>
								<th>Thuốc</th>
								<th>Trạng thái QC / HSD</th>
								<th class="pp-num">Tồn Kho Thu Hồi</th>
								<th class="pp-num">Tồn Kho Cách Ly</th>
								<th>Thao tác</th>
							</tr>
						</thead>
						<tbody>
							${
								disposableBatches.length
									? disposableBatches
											.map(
												(b) => `
										<tr>
											<td class="pp-mono"><a href="#batches/${encodeURIComponent(b.name)}"><strong>${PP.escape(
													b.name
												)}</strong></a></td>
											<td>${PP.escape(b.item_name || b.item)}</td>
											<td>${PP.statusPill(b.pharma_quality_status)} ${PP.expiryBadge(b.days_to_expiry)}</td>
											<td class="pp-num"><strong>${PP.fmtNum(b.return_qty || 0)}</strong> ${PP.escape(
													b.stock_uom || ""
												)}</td>
											<td class="pp-num">${PP.fmtNum(b.quarantine_qty || 0)} ${PP.escape(b.stock_uom || "")}</td>
											<td><button type="button" class="pp-btn pp-btn-danger pp-btn-sm rec-dispose-btn" data-batch="${PP.escape(
												b.name
											)}">🗑 Xuất hủy</button></td>
										</tr>`
											)
											.join("")
									: `<tr><td colspan="6" class="pp-empty">Hiện không có lô thu hồi hoặc hết hạn nào còn tồn tại kho hạn chế.</td></tr>`
							}
						</tbody>
					</table>
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử Lệnh thu hồi lô (${
					recalls.length
				})</h2></div>
				<div class="pp-table-wrap">
					<table class="pp-table">
						<thead>
							<tr>
								<th>Mã lệnh</th>
								<th>Lý do và nguồn thông tin</th>
								<th>Các lô bị thu hồi</th>
								<th>Người phê duyệt</th>
								<th>Thời gian</th>
							</tr>
						</thead>
						<tbody>
							${
								recalls.length
									? recalls
											.map(
												(rc) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(rc.name)}</strong></td>
											<td>${PP.escape(rc.reason)}</td>
											<td>${(rc.batches || [])
												.map(
													(b) =>
														`<a href="#batches/${encodeURIComponent(
															b.batch_no
														)}" class="pp-pill pp-pill-recalled pp-mono" style="margin-right:4px;">${PP.escape(
															b.batch_no
														)}</a>`
												)
												.join("")}</td>
											<td>${PP.escape(rc.approved_by || "—")}</td>
											<td>${PP.fmtDateTime(rc.creation)}</td>
										</tr>`
											)
											.join("")
									: `<tr><td colspan="5" class="pp-empty">Chưa có lệnh thu hồi nào.</td></tr>`
							}
						</tbody>
					</table>
				</div>
			</div>

			<div class="pp-panel">
				<div class="pp-panel-header"><h2 class="pp-panel-title">Lịch sử Phiếu Xuất hủy hàng (${
					disposals.length
				})</h2></div>
				<div class="pp-table-wrap">
					<table class="pp-table">
						<thead>
							<tr>
								<th>Mã phiếu kho</th>
								<th>Chi tiết hàng &amp; Lô / Kho xuất hủy</th>
								<th>Lý do / Biên bản hủy</th>
								<th>Người duyệt</th>
								<th>Thời gian</th>
							</tr>
						</thead>
						<tbody>
							${
								disposals.length
									? disposals
											.map(
												(d) => `
										<tr>
											<td class="pp-mono"><strong>${PP.escape(d.name)}</strong></td>
											<td>${(d.items || [])
												.map(
													(it) =>
														`<div><strong>${PP.escape(
															it.item_code
														)}</strong> × ${PP.fmtNum(
															it.qty
														)} ${PP.escape(it.uom || "")}${
															it.batch_no
																? ` · Lô <span class="pp-mono">${PP.escape(
																		it.batch_no
																  )}</span>`
																: ""
														} <span class="pp-help">(${PP.escape(
															it.s_warehouse || ""
														)})</span></div>`
												)
												.join("")}</td>
											<td>${PP.escape(d.remarks || "—")}</td>
											<td>${PP.escape(d.owner || "—")}</td>
											<td>${PP.fmtDateTime(d.creation)}</td>
										</tr>`
											)
											.join("")
									: `<tr><td colspan="5" class="pp-empty">Chưa có phiếu xuất hủy nào.</td></tr>`
							}
						</tbody>
					</table>
				</div>
			</div>
		`;

		container.querySelectorAll(".rec-dispose-btn").forEach((btn) => {
			btn.onclick = () => {
				const b = disposableBatches.find((x) => x.name === btn.getAttribute("data-batch"));
				if (!b) return;
				const restrictedBalances = [];
				if (Number(b.return_qty || 0) > 0 && settings.return_warehouse) {
					restrictedBalances.push({
						warehouse: settings.return_warehouse,
						role_tag: "Return",
						qty: Number(b.return_qty),
					});
				}
				if (Number(b.quarantine_qty || 0) > 0 && settings.quarantine_warehouse) {
					restrictedBalances.push({
						warehouse: settings.quarantine_warehouse,
						role_tag: "Quarantine",
						qty: Number(b.quarantine_qty),
					});
				}
				PP.openDisposeDialog(
					{
						itemCode: b.item,
						itemName: b.item_name,
						stockUom: b.stock_uom,
						batchNo: b.name,
						restrictedBalances,
					},
					() => PP.views["drug-recalls"](container)
				);
			};
		});

		document.getElementById("rec-open-confirm").onclick = () => {
			const reason = document.getElementById("rec-reason").value.trim();
			const selected = Array.from(container.querySelectorAll(".rec-batch-chk:checked")).map(
				(chk) => ({
					batch_no: chk.value,
					item_code: chk.getAttribute("data-item"),
				})
			);
			if (!reason || !selected.length) {
				document.getElementById(
					"rec-err"
				).innerHTML = `<div class="pp-alert pp-alert-error">Vui lòng nhập lý do thu hồi và tích chọn ít nhất 1 lô bị ảnh hưởng.</div>`;
				return;
			}
			PP.openModal({
				title: "Xác nhận thu hồi vĩnh viễn các lô đã chọn?",
				bodyHtml: `
					<div class="pp-alert pp-alert-error">
						<strong>Cảnh báo hành động không thể hoàn tác:</strong> ${selected.length} lô được chọn (${selected
					.map((s) => PP.escape(s.batch_no))
					.join(
						", "
					)}) sẽ chuyển sang <strong>Recalled</strong>, khóa xuất bán vĩnh viễn và tự động chuyển tồn hiện có sang <strong>${PP.escape(
					settings.return_warehouse || "Kho Thu Hồi / Chờ Hủy"
				)}</strong>.
					</div>
					<div><strong>Lý do:</strong> ${PP.escape(reason)}</div>
				`,
				footerHtml: `
					<button class="pp-btn" onclick="PharmaPortal.closeModal()">Hủy</button>
					<button class="pp-btn pp-btn-danger" id="rec-final-submit">Xác nhận thu hồi</button>
				`,
				onMount() {
					document.getElementById("rec-final-submit").onclick = async () => {
						const btn = document.getElementById("rec-final-submit");
						btn.disabled = true;
						try {
							const res = await PP.call(
								"pharma_supply_chain.api.portal.create_drug_recall",
								{
									reason,
									batches: selected,
								}
							);
							PP.closeModal();
							const trNote = res.transfer
								? ` và tự động chuyển tồn về Kho Thu Hồi (${res.transfer})`
								: "";
							PP.toast(
								`Đã ban hành lệnh thu hồi ${res.name} cho ${res.batches_count} lô${trNote}.`,
								"warning"
							);
							await PP.refreshBootstrap();
							PP.views["drug-recalls"](container);
						} catch (err) {
							PP.closeModal();
							document.getElementById(
								"rec-err"
							).innerHTML = `<div class="pp-alert pp-alert-error">${PP.escape(
								err.message
							)}</div>`;
						}
					};
				},
			});
		};
	};
})();
