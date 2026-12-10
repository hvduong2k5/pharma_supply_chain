/* Pharma Supply Chain Portal — Core Shell, Auth, CSRF Client, Router & UI Helpers */
(function () {
	const PP = {
		state: {
			boot: null,
			parties: null,
			route: "overview",
			param: "",
			notifOpen: false,
		},
		views: {},
	};

	const NAV_ITEMS = [
		{
			id: "overview",
			section: "Điều hành",
			label: "Tổng quan",
			crumb: "Tổng quan dược phẩm",
			icon: "◫",
			show: () => true,
		},
		{
			id: "pos",
			section: "Bán hàng & Lâm sàng",
			label: "Quầy bán lẻ (POS)",
			crumb: "Quầy bán lẻ",
			icon: "⊞",
			show: (c) => c.can_sell,
		},
		{
			id: "ai-scan",
			section: "Bán hàng & Lâm sàng",
			label: "Quét đơn AI",
			crumb: "Quét đơn thuốc AI",
			icon: "⌖",
			show: (c) => c.can_sell || c.can_verify_rx,
		},
		{
			id: "prescriptions",
			section: "Bán hàng & Lâm sàng",
			label: "Đơn thuốc",
			crumb: "Đơn thuốc (Prescription)",
			icon: "✚",
			show: (c) => c.can_sell || c.can_verify_rx,
		},
		{
			id: "sales-invoices",
			section: "Bán hàng & Lâm sàng",
			label: "Hóa đơn bán & Trả hàng",
			crumb: "Hóa đơn bán hàng",
			icon: "▤",
			show: (c) => c.can_sell,
		},
		{
			id: "items",
			section: "Danh mục & Kho / QC",
			label: "Danh mục thuốc",
			crumb: "Danh mục thuốc & vật tư",
			icon: "◈",
			show: () => true,
		},
		{
			id: "purchase-receipts",
			section: "Danh mục & Kho / QC",
			label: "Nhập kho",
			crumb: "Phiếu nhập kho (Cách ly)",
			icon: "↓",
			show: (c) => c.can_buy_stock,
		},
		{
			id: "batches",
			section: "Danh mục & Kho / QC",
			label: "Lô thuốc",
			crumb: "Quản lý lô thuốc (Batch)",
			icon: "⬡",
			show: () => true,
		},
		{
			id: "batch-releases",
			section: "Danh mục & Kho / QC",
			label: "Duyệt nhả lô",
			crumb: "Phiếu duyệt nhả lô",
			icon: "✓",
			show: (c) => c.can_manage_qc,
		},
		{
			id: "drug-recalls",
			section: "Danh mục & Kho / QC",
			label: "Thu hồi thuốc",
			crumb: "Phiếu thu hồi lô thuốc",
			icon: "⚠",
			show: (c) => c.can_manage_qc,
		},
		{
			id: "report",
			section: "Giám sát & Cấu hình",
			label: "Báo cáo tồn theo lô",
			crumb: "Tồn kho theo lô dược",
			icon: "▥",
			show: (c) => c.can_view_report,
		},
		{
			id: "settings",
			section: "Giám sát & Cấu hình",
			label: "Cấu hình dược phẩm",
			crumb: "Cấu hình kho & cảnh báo",
			icon: "⚙",
			show: (c) => c.can_edit_settings,
		},
	];

	PP.escape = function (val) {
		if (val === null || val === undefined) return "";
		return String(val)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	};

	PP.stripHtml = function (html) {
		const tmp = document.createElement("div");
		tmp.innerHTML = html || "";
		return (tmp.textContent || tmp.innerText || "").trim();
	};

	PP.fmtMoney = function (val) {
		const n = Number(val || 0);
		return new Intl.NumberFormat("vi-VN").format(Math.round(n)) + " VND";
	};

	PP.fmtNum = function (val) {
		const n = Number(val || 0);
		return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(n);
	};

	PP.fmtDate = function (iso) {
		if (!iso) return "—";
		const s = String(iso).slice(0, 10);
		const parts = s.split("-");
		if (parts.length !== 3) return PP.escape(iso);
		return `${parts[2]}/${parts[1]}/${parts[0]}`;
	};

	PP.fmtDateTime = function (dt) {
		if (!dt) return "—";
		const s = String(dt);
		return `${PP.fmtDate(s.slice(0, 10))} ${PP.escape(s.slice(11, 16))}`.trim();
	};

	PP.statusPill = function (status) {
		const raw = String(status || "Draft");
		const map = {
			Quarantine: ["Cách ly (Quarantine)", "pp-pill-quarantine"],
			Released: ["Đã duyệt nhả (Released)", "pp-pill-released"],
			Hold: ["Tạm giữ (Hold)", "pp-pill-hold"],
			Recalled: ["Đã thu hồi (Recalled)", "pp-pill-recalled"],
			Verified: ["Đã xác minh", "pp-pill-verified"],
			"Pending Verification": ["Chờ xác minh", "pp-pill-quarantine"],
			Dispensed: ["Đã cấp thuốc", "pp-pill-released"],
			Rejected: ["Đã từ chối", "pp-pill-recalled"],
			Pending: ["Chờ quét", "pp-pill-draft"],
			Scanned: ["Đã quét AI", "pp-pill-verified"],
			"Invoice Draft": ["Hóa đơn nháp", "pp-pill-quarantine"],
			Invoiced: ["Đã lập hóa đơn", "pp-pill-released"],
			Draft: ["Bản nháp", "pp-pill-draft"],
			Submitted: ["Đã xác nhận", "pp-pill-released"],
			Paid: ["Đã thanh toán", "pp-pill-released"],
			Unpaid: ["Chưa thanh toán", "pp-pill-quarantine"],
			Overdue: ["Quá hạn TT", "pp-pill-hold"],
			Return: ["Trả hàng", "pp-pill-hold"],
			"Credit Note Issued": ["Đã có trả hàng", "pp-pill-info"],
			Cancelled: ["Đã hủy", "pp-pill-recalled"],
			Completed: ["Hoàn tất", "pp-pill-released"],
			"To Bill": ["Đã nhập kho", "pp-pill-released"],
		};
		const pair = map[raw] || [raw, "pp-pill-neutral"];
		return `<span class="pp-pill ${pair[1]}">${PP.escape(pair[0])}</span>`;
	};

	PP.expiryBadge = function (days) {
		if (days === null || days === undefined || days === "") return "—";
		const d = Number(days);
		if (d <= 0) return `<span class="pp-pill pp-pill-recalled">${d} ngày (Đã hết hạn)</span>`;
		if (d <= 30) return `<span class="pp-pill pp-pill-hold">${d} ngày (Khẩn cấp)</span>`;
		if (d <= 60) return `<span class="pp-pill pp-pill-quarantine">${d} ngày (Cảnh báo)</span>`;
		if (d <= 90) return `<span class="pp-pill pp-pill-info">${d} ngày (Theo dõi)</span>`;
		return `<span class="pp-pill pp-pill-released">${d} ngày (An toàn)</span>`;
	};

	PP.extractErrorMessage = function (data, fallbackStatus) {
		if (!data) return `Lỗi máy chủ (HTTP ${fallbackStatus || 500})`;
		if (data._server_messages) {
			try {
				const arr = JSON.parse(data._server_messages);
				const msgs = arr
					.map((item) => {
						try {
							const obj = JSON.parse(item);
							return PP.stripHtml(obj.message || item);
						} catch (_) {
							return PP.stripHtml(item);
						}
					})
					.filter(Boolean);
				if (msgs.length) return msgs.join(" • ");
			} catch (_) {
				// fall through
			}
		}
		if (data.message && typeof data.message === "string") return PP.stripHtml(data.message);
		if (data.exception) {
			const lines = String(data.exception).trim().split("\n");
			return PP.stripHtml(lines[lines.length - 1]);
		}
		if (data.exc_type === "PermissionError")
			return "Bạn không có quyền thực hiện thao tác này (HTTP 403).";
		return `Yêu cầu không thành công (HTTP ${fallbackStatus || 417}).`;
	};

	PP.call = async function (method, args = {}) {
		const csrf = (window.PHARMA_BOOT && window.PHARMA_BOOT.csrf_token) || "";
		const resp = await fetch(`/api/method/${method}`, {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				Accept: "application/json",
				"X-Frappe-CSRF-Token": csrf,
			},
			credentials: "same-origin",
			body: JSON.stringify(args || {}),
		});
		let data = null;
		try {
			data = await resp.json();
		} catch (_) {
			data = null;
		}
		if (!resp.ok) {
			const msg = PP.extractErrorMessage(data, resp.status);
			const err = new Error(msg);
			err.status = resp.status;
			err.exc_type = data && data.exc_type;
			throw err;
		}
		return data ? data.message : null;
	};

	// Normalizes paginated list responses ({items,total,has_next}) and legacy arrays.
	PP.list = async function (method, args = {}) {
		const res = await PP.call(method, args);
		return Array.isArray(res) ? res : (res && res.items) || [];
	};

	PP.pageState = function (extra = {}) {
		return Object.assign({ rows: [], start: 0, limit: 20, total: 0, hasNext: false }, extra);
	};

	PP.applyPage = function (state, res, append = true) {
		const items = res.items || [];
		state.rows = append ? state.rows.concat(items) : items;
		state.start = (res.start || 0) + (res.limit || items.length);
		state.total = res.total || state.rows.length;
		state.hasNext = !!res.has_next;
		return state.rows;
	};

	PP.moreButtonHtml = function (state, id, label = "Tải thêm") {
		if (!state.hasNext) return "";
		return `<div style="display:flex;justify-content:center;padding:10px;">
			<button type="button" class="pp-btn pp-btn-sm" id="${id}">${label} (${state.rows.length}/${state.total})</button>
		</div>`;
	};

	PP.uploadPrivateFile = async function (file, doctype, docname) {
		const csrf = (window.PHARMA_BOOT && window.PHARMA_BOOT.csrf_token) || "";
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", "1");
		if (doctype) fd.append("doctype", doctype);
		if (docname) fd.append("docname", docname);

		const resp = await fetch("/api/method/upload_file", {
			method: "POST",
			headers: {
				Accept: "application/json",
				"X-Frappe-CSRF-Token": csrf,
			},
			credentials: "same-origin",
			body: fd,
		});
		const data = await resp.json();
		if (!resp.ok) {
			throw new Error(PP.extractErrorMessage(data, resp.status));
		}
		return data && data.message ? data.message.file_url : "";
	};

	PP.toast = function (message, type = "success") {
		const root = document.getElementById("pp-toast-root");
		if (!root) return;
		const el = document.createElement("div");
		const cls =
			type === "error"
				? "pp-toast pp-toast-error"
				: type === "warning"
				? "pp-toast pp-toast-warning"
				: "pp-toast";
		el.className = cls;
		el.textContent = message;
		root.appendChild(el);
		setTimeout(() => {
			if (el.parentNode) el.parentNode.removeChild(el);
		}, 4600);
	};

	PP.openModal = function ({ title, bodyHtml, footerHtml = "", large = false, onMount = null }) {
		const root = document.getElementById("pp-modal-root");
		if (!root) return;
		root.innerHTML = `
			<div class="pp-modal-backdrop" id="pp-modal-backdrop">
				<div class="pp-modal ${large ? "pp-modal-lg" : ""}" role="dialog" aria-modal="true">
					<div class="pp-modal-header">
						<h3 class="pp-modal-title">${PP.escape(title)}</h3>
						<button type="button" class="pp-btn pp-btn-sm" id="pp-modal-close-x">✕</button>
					</div>
					<div class="pp-modal-body">${bodyHtml}</div>
					${footerHtml ? `<div class="pp-modal-footer">${footerHtml}</div>` : ""}
				</div>
			</div>
		`;
		const closeBtn = document.getElementById("pp-modal-close-x");
		if (closeBtn) closeBtn.onclick = () => PP.closeModal();
		const backdrop = document.getElementById("pp-modal-backdrop");
		if (backdrop) {
			backdrop.addEventListener("click", (e) => {
				if (e.target === backdrop) PP.closeModal();
			});
		}
		if (typeof onMount === "function") onMount(root);
	};

	PP.closeModal = function () {
		const root = document.getElementById("pp-modal-root");
		if (root) root.innerHTML = "";
	};

	PP.ensureParties = async function (force = false) {
		if (!PP.state.parties || force) {
			PP.state.parties = await PP.call("pharma_supply_chain.api.portal.list_parties");
		}
		return PP.state.parties;
	};

	PP.refreshBootstrap = async function () {
		PP.state.boot = await PP.call("pharma_supply_chain.api.portal.get_portal_bootstrap");
		const badgeEl = document.getElementById("pp-notif-count");
		if (badgeEl && PP.state.boot) {
			const unread = (PP.state.boot.notifications || []).filter((n) => !n.read).length;
			badgeEl.textContent =
				unread > 0 ? String(unread) : String((PP.state.boot.notifications || []).length);
		}
		return PP.state.boot;
	};

	PP.renderLogin = function (errorMsg = "") {
		const app = document.getElementById("pharma-app");
		app.innerHTML = `
			<div class="pp-login-wrap">
				<div class="pp-login-card">
					<div style="display:flex;align-items:center;gap:12px;margin-bottom:18px;">
						<div class="pp-brand-mark">PD</div>
						<div>
							<div style="font-family:var(--pp-font-title);font-size:20px;">Pharma Supply Chain</div>
							<div style="font-size:12.5px;color:var(--pp-muted);">Hệ thống Quản lý Chuỗi cung ứng &amp; Bán lẻ Dược</div>
						</div>
					</div>
					${errorMsg ? `<div class="pp-alert pp-alert-error">${PP.escape(errorMsg)}</div>` : ""}
					<form id="pp-login-form" style="display:flex;flex-direction:column;gap:13px;">
						<div class="pp-field">
							<label class="pp-label">Email / Tài khoản <span class="pp-req">*</span></label>
							<input type="text" id="pp-login-usr" class="pp-input" placeholder="quanly@pharma.local" required />
						</div>
						<div class="pp-field">
							<label class="pp-label">Mật khẩu <span class="pp-req">*</span></label>
							<input type="password" id="pp-login-pwd" class="pp-input" placeholder="Nhập mật khẩu" required />
						</div>
						<button type="submit" class="pp-btn pp-btn-primary" id="pp-login-submit" style="width:100%;margin-top:4px;">
							Đăng nhập vào Pharma Supply Chain
						</button>
					</form>
					<div class="pp-demo-personas">
						<div class="pp-help">Chọn nhanh tài khoản theo 3 vai trò nghiệp vụ (sau đó nhập mật khẩu):</div>
						<div class="pp-persona-grid">
							<button type="button" class="pp-persona-btn" data-email="thukho@pharma.local">
								<strong>Thủ kho</strong><br/><span>Nhập &amp; Cách ly</span>
							</button>
							<button type="button" class="pp-persona-btn" data-email="duocsi@pharma.local">
								<strong>Dược sĩ</strong><br/><span>POS &amp; AI Đơn</span>
							</button>
							<button type="button" class="pp-persona-btn" data-email="quanly@pharma.local">
								<strong>Quản lý</strong><br/><span>Nhả lô &amp; QC</span>
							</button>
						</div>
					</div>
				</div>
			</div>
		`;

		app.querySelectorAll(".pp-persona-btn").forEach((btn) => {
			btn.addEventListener("click", () => {
				const usrInput = document.getElementById("pp-login-usr");
				const pwdInput = document.getElementById("pp-login-pwd");
				usrInput.value = btn.getAttribute("data-email") || "";
				pwdInput.focus();
			});
		});

		document.getElementById("pp-login-form").addEventListener("submit", async (e) => {
			e.preventDefault();
			const usr = document.getElementById("pp-login-usr").value.trim();
			const pwd = document.getElementById("pp-login-pwd").value;
			const btn = document.getElementById("pp-login-submit");
			btn.disabled = true;
			btn.textContent = "Đang xác thực...";
			try {
				const resp = await fetch("/api/method/login", {
					method: "POST",
					headers: { "Content-Type": "application/json", Accept: "application/json" },
					credentials: "same-origin",
					body: JSON.stringify({ usr, pwd }),
				});
				if (!resp.ok) {
					const errData = await resp.json().catch(() => ({}));
					throw new Error(errData.message || "Sai tài khoản hoặc mật khẩu.");
				}
				window.location.reload();
			} catch (err) {
				PP.renderLogin(err.message || "Đăng nhập không thành công.");
			}
		});
	};

	PP.logout = async function () {
		const csrf = (window.PHARMA_BOOT && window.PHARMA_BOOT.csrf_token) || "";
		try {
			const resp = await fetch("/api/method/logout", {
				method: "POST",
				headers: {
					Accept: "application/json",
					"X-Frappe-CSRF-Token": csrf,
				},
				credentials: "same-origin",
			});
			if (!resp.ok) {
				await fetch("/api/method/logout", {
					method: "GET",
					credentials: "same-origin",
				});
			}
		} catch (_) {
			// fallback below
		}
		window.location.href = "/pharma";
	};

	PP.getAllowedNav = function () {
		const caps = (PP.state.boot && PP.state.boot.capabilities) || {};
		return NAV_ITEMS.filter((item) => item.show(caps));
	};

	PP.renderShell = function () {
		const boot = PP.state.boot;
		const user = boot.user;
		const initials = (user.full_name || user.email || "PD")
			.split(/\s+/)
			.slice(0, 2)
			.map((s) => s[0] || "")
			.join("")
			.toUpperCase();
		const allowedNav = PP.getAllowedNav();

		let navHtml = "";
		let lastSection = "";
		for (const item of allowedNav) {
			if (item.section !== lastSection) {
				navHtml += `<div class="pp-nav-section-label">${PP.escape(item.section)}</div>`;
				lastSection = item.section;
			}
			navHtml += `
				<button type="button" class="pp-nav-item" data-nav="${PP.escape(item.id)}">
					<span class="pp-nav-icon">${item.icon}</span>
					<span>${PP.escape(item.label)}</span>
				</button>
			`;
		}

		const app = document.getElementById("pharma-app");
		app.innerHTML = `
			<div class="pp-shell">
				<header class="pp-topbar">
					<div class="pp-topbar-left">
						<div class="pp-brand-mark" style="cursor:pointer;" id="pp-logo-home">PD</div>
						<div>
							<div class="pp-app-title">Pharma Supply Chain</div>
							<div class="pp-breadcrumb-top">
								<span>${PP.escape(boot.company || "Nhà thuốc Pharma Demo")}</span>
								<span>›</span>
								<span id="pp-top-crumb">Tổng quan</span>
							</div>
						</div>
					</div>
					<div class="pp-topbar-right">
						<input type="search" id="pp-global-search" class="pp-quick-search" placeholder="Tìm nhanh mã thuốc hoặc số lô (Enter)..." />
						<div class="pp-popover-wrap">
							<button type="button" class="pp-btn pp-btn-sm" id="pp-notif-btn" title="Thông báo cảnh báo cận hạn">
								🔔 <span id="pp-notif-count">${(boot.notifications || []).length}</span>
							</button>
							<div id="pp-notif-popover" class="pp-popover" style="display:none;"></div>
						</div>
						<div class="pp-user-chip">
							<span class="pp-avatar">${PP.escape(initials)}</span>
							<div>
								<div style="font-weight:600;line-height:1.15;">${PP.escape(user.full_name)}</div>
								<div style="font-size:11px;color:var(--pp-muted);line-height:1.1;">${PP.escape(
									user.role_profile || user.email
								)}</div>
							</div>
						</div>
						${
							boot.capabilities.is_admin
								? `<a href="/desk/pharma-overview" class="pp-btn pp-btn-sm" title="Mở Frappe Desk cho Admin kỹ thuật">Desk ↗</a>`
								: ""
						}
						<button type="button" class="pp-btn pp-btn-sm" id="pp-logout-btn">Đăng xuất</button>
					</div>
				</header>
				<div class="pp-body">
					<aside class="pp-sidebar">
						<div id="pp-sidebar-nav">${navHtml}</div>
						<div class="pp-sidebar-footer">
							<div>Site: <strong class="pp-mono">${PP.escape(
								(window.PHARMA_BOOT && window.PHARMA_BOOT.site_name) ||
									"pharma.localhost"
							)}</strong></div>
							<div style="margin-top:2px;">Hiển thị theo phân quyền vai trò</div>
						</div>
					</aside>
					<main class="pp-main" id="pp-view-container"></main>
				</div>
			</div>
		`;

		document.getElementById("pp-logo-home").onclick = () => PP.navigate("overview");
		document.getElementById("pp-logout-btn").onclick = () => PP.logout();

		document.querySelectorAll("#pp-sidebar-nav .pp-nav-item").forEach((btn) => {
			btn.addEventListener("click", () => {
				PP.navigate(btn.getAttribute("data-nav"));
			});
		});

		const searchInput = document.getElementById("pp-global-search");
		searchInput.addEventListener("keydown", (e) => {
			if (e.key === "Enter") {
				const q = searchInput.value.trim();
				if (!q) return;
				if (q.toUpperCase().startsWith("BATCH") || q.toUpperCase().includes("LOT")) {
					PP.navigate("batches", q);
				} else {
					PP.navigate("items", q);
				}
			}
		});

		const notifBtn = document.getElementById("pp-notif-btn");
		const notifPop = document.getElementById("pp-notif-popover");
		notifBtn.addEventListener("click", (e) => {
			e.stopPropagation();
			PP.state.notifOpen = !PP.state.notifOpen;
			if (PP.state.notifOpen) {
				const list = (PP.state.boot && PP.state.boot.notifications) || [];
				notifPop.innerHTML = `
					<div style="padding:11px 14px;border-bottom:1px solid var(--pp-border);font-weight:600;display:flex;justify-content:space-between;">
						<span>Thông báo hệ thống</span>
						<a href="#report" style="font-size:12px;" id="pp-notif-goto-rep">Xem báo cáo →</a>
					</div>
					<div>
						${
							list.length
								? list
										.map(
											(n) => `
									<div style="padding:10px 14px;border-bottom:1px solid var(--pp-border);font-size:12.5px;">
										<div>${PP.escape(PP.stripHtml(n.subject))}</div>
										<div style="font-size:11px;color:var(--pp-muted);margin-top:3px;">${PP.fmtDateTime(
											n.creation
										)}</div>
									</div>`
										)
										.join("")
								: `<div class="pp-empty" style="padding:20px;">Chưa có thông báo mới.</div>`
						}
					</div>
				`;
				notifPop.style.display = "block";
				const gotoRep = document.getElementById("pp-notif-goto-rep");
				if (gotoRep) {
					gotoRep.onclick = () => {
						notifPop.style.display = "none";
						PP.state.notifOpen = false;
					};
				}
			} else {
				notifPop.style.display = "none";
			}
		});
		document.addEventListener("click", () => {
			if (PP.state.notifOpen) {
				PP.state.notifOpen = false;
				notifPop.style.display = "none";
			}
		});
	};

	PP.navigate = function (route, param = "") {
		const targetHash = param ? `#${route}/${encodeURIComponent(param)}` : `#${route}`;
		if (window.location.hash !== targetHash) {
			window.location.hash = targetHash;
		} else {
			PP.handleHash();
		}
	};

	PP.handleHash = async function () {
		if (!PP.state.boot) return;
		const raw = (window.location.hash || "#overview").replace(/^#/, "");
		const slashIdx = raw.indexOf("/");
		const route = slashIdx >= 0 ? raw.slice(0, slashIdx) : raw || "overview";
		const param = slashIdx >= 0 ? decodeURIComponent(raw.slice(slashIdx + 1)) : "";

		const allowed = PP.getAllowedNav();
		const navEntry = allowed.find((n) => n.id === route);
		const container = document.getElementById("pp-view-container");
		if (!container) return;

		document.querySelectorAll("#pp-sidebar-nav .pp-nav-item").forEach((btn) => {
			btn.classList.toggle("active", btn.getAttribute("data-nav") === route);
		});

		const crumbEl = document.getElementById("pp-top-crumb");
		if (crumbEl) crumbEl.textContent = navEntry ? navEntry.crumb : route;

		if (!navEntry) {
			container.innerHTML = `
				<div class="pp-alert pp-alert-error">
					<strong>Không có quyền truy cập (HTTP 403):</strong> Vai trò hiện tại của bạn (${PP.escape(
						PP.state.boot.user.role_profile || PP.state.boot.user.email
					)}) không được phép mở màn hình này.
				</div>
				<button class="pp-btn pp-btn-primary" onclick="PharmaPortal.navigate('overview')">← Quay về Tổng quan</button>
			`;
			return;
		}

		PP.state.route = route;
		PP.state.param = param;
		container.innerHTML = `<div class="pp-empty"><div class="pp-spinner" style="margin:0 auto 10px;"></div>Đang tải dữ liệu...</div>`;

		const viewFn = PP.views[route];
		if (typeof viewFn === "function") {
			try {
				await viewFn(container, param);
			} catch (err) {
				container.innerHTML = `
					<div class="pp-alert pp-alert-error">
						<strong>Không thể tải dữ liệu:</strong> ${PP.escape(err.message || String(err))}
					</div>
				`;
			}
		}
	};

	PP.init = async function () {
		const sessionUser = window.PHARMA_BOOT && window.PHARMA_BOOT.session_user;
		if (!sessionUser || sessionUser === "Guest") {
			PP.renderLogin();
			return;
		}
		try {
			await PP.refreshBootstrap();
			PP.renderShell();
			window.addEventListener("hashchange", () => PP.handleHash());
			await PP.handleHash();
		} catch (err) {
			PP.renderLogin(err.message || "Phiên đăng nhập đã hết hạn.");
		}
	};

	window.PharmaPortal = PP;
})();
