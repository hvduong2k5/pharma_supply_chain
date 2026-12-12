/* Dependency-free Portal regressions: run with node --test. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const source = (name) => fs.readFileSync(path.join(root, "public/js/pharma_portal", name), "utf8");

function portalHarness({ canPay = true, invoices = [], items = [], batches = [], call } = {}) {
	const ids = new Map();
	const matches = (el, selector) => {
		const cls = /^\.([\w-]+)/.exec(selector)?.[1];
		const attr = /\[([\w-]+)(?:="([^"]*)")?\]/.exec(selector);
		return (
			(!cls || el.classes.split(" ").includes(cls)) &&
			(!attr ||
				(attr[2] === undefined
					? el.getAttribute(attr[1]) !== null
					: el.getAttribute(attr[1]) === attr[2])) &&
			(!selector.includes(":checked") || el.checked)
		);
	};
	function domRoot() {
		return {
			elements: [],
			set innerHTML(html) {
				for (const el of this.elements) {
					el.isConnected = false;
					if (el.id) ids.delete(el.id);
				}
				this.html = html;
				this.elements = [];
				for (const match of html.matchAll(/<(\w+)\b[^>]*>/g)) {
					const attrs = Object.fromEntries(
						[...match[0].matchAll(/([\w-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]])
					);
					const el = {
						id: attrs.id,
						classes: attrs.class || "",
						value: attrs.value || "",
						checked: /\schecked(?:\s|>|\/)/.test(match[0]),
						disabled: /\sdisabled(?:\s|>|\/)/.test(match[0]),
						isConnected: true,
						style: {},
						focus() {},
						setSelectionRange() {},
						getAttribute: (key) => attrs[key] ?? null,
						set innerHTML(value) {
							this.html = value;
							if (match[1] === "select") {
								const options = [...value.matchAll(/<option\b([^>]*)>/g)];
								const selected =
									options.find((o) => /\bselected\b/.test(o[1])) || options[0];
								this.value =
									/value="([^"]*)"/.exec(selected?.[1] || "")?.[1] || "";
							}
						},
					};
					if (["select", "textarea"].includes(match[1])) {
						const body = html
							.slice(match.index + match[0].length)
							.split(`</${match[1]}>`)[0];
						if (match[1] === "select") el.innerHTML = body;
						else el.value = body;
					}
					if (el.id) ids.set(el.id, el);
					this.elements.push(el);
				}
			},
			querySelectorAll(selector) {
				return this.elements.filter((el) => matches(el, selector));
			},
			querySelector(selector) {
				return this.querySelectorAll(selector)[0] || null;
			},
		};
	}
	const container = domRoot();
	const modalRoot = domRoot();
	const timers = new Map();
	let timerId = 0;
	const context = {
		window: { crypto: { randomUUID: () => "ui-request" } },
		document: { getElementById: (id) => ids.get(id) },
		crypto: { randomUUID: () => "ui-request" },
		setTimeout: (fn) => {
			timers.set(++timerId, fn);
			return timerId;
		},
		clearTimeout: (id) => timers.delete(id),
	};
	vm.runInNewContext(source("core.js"), context);
	const PP = context.window.PharmaPortal;
	const calls = [];
	const requests = [];
	const toasts = [];
	let modal;
	Object.assign(PP, {
		ensureParties: async () => ({}),
		refreshBootstrap: async () => {},
		call: async (method, args = {}) => {
			calls.push(method);
			requests.push({ method, args });
			if (call) {
				const response = await call(method, args);
				if (response !== undefined) return response;
			}
			if (method.endsWith("list_sales_invoices")) return { items: invoices };
			if (method.endsWith("get_sales_warehouse_config"))
				return { valid: true, warehouse: "Sales - PAI" };
			if (method.endsWith("search_invoice_items")) return { items };
			if (method.endsWith("list_prescriptions"))
				return {
					items: [{ name: "RX-TEST", patient_name: "Synthetic", status: "Verified" }],
				};
			if (method.endsWith("list_batches")) return { items: batches };
			return { items: [] };
		},
		fmtNum: (value) => String(value),
		stripHtml: (value) => String(value).replace(/<[^>]*>/g, ""),
		fmtMoney: (value) => String(value),
		fmtDate: (value) => value || "",
		toast: (message) => toasts.push(message),
		openModal: (options) => {
			modal = options;
			modalRoot.innerHTML = options.bodyHtml + options.footerHtml;
		},
		closeModal: () => {
			modalRoot.innerHTML = "";
		},
	});
	PP.state.boot = {
		capabilities: { can_record_payment: canPay, can_manage_qc: true },
		user: { email: "pharmacist@example.test" },
		company: "PAI",
		settings: { sales_warehouse: "Sales - PAI", return_warehouse: "Return - PAI" },
	};
	vm.runInNewContext(source("views_sales.js"), context);
	vm.runInNewContext(source("views_qc.js"), context);
	vm.runInNewContext(source("views_catalog.js"), context);
	vm.runInNewContext(source("views_clinical.js"), context);
	return {
		PP,
		container,
		calls,
		requests,
		ids,
		toasts,
		get modal() {
			return modal;
		},
		runTimers() {
			const pending = [...timers.values()];
			timers.clear();
			return Promise.all(pending.map((fn) => fn()));
		},
	};
}

async function invoiceView(canPay, invoices, options = {}) {
	const view = portalHarness({ canPay, invoices, ...options });
	await view.PP.views["sales-invoices"](view.container);
	return view;
}

const invoice = (overrides = {}) => ({
	name: "UI-SINV",
	docstatus: 1,
	outstanding_amount: 4000,
	grand_total: 4000,
	customer: "Test Customer",
	status: "Unpaid",
	...overrides,
});
const item = (code = "UI-ITEM") => ({
	item_code: code,
	item_name: `Thuốc ${code}`,
	available_qty: 8,
	stock_uom: "Viên",
	sell_rate: 500,
	uoms: [{ uom: "Hộp", conversion_factor: 12 }],
});
const deferred = () => {
	let resolve;
	const promise = new Promise((done) => {
		resolve = done;
	});
	return { promise, resolve };
};

const paymentMethods = [
	{ mode_of_payment: "Cash", label: "Tiền mặt", account: "Cash - PAI", account_type: "Cash" },
	{
		mode_of_payment: "Bank Draft",
		label: "Chuyển khoản",
		account: "Bank - PAI",
		account_type: "Bank",
	},
];

test("sidebar uses the site name and removes the role footer without changing company scope", () => {
	const core = source("core.js");
	assert.doesNotMatch(core, /Hiển thị theo phân quyền vai trò/);
	assert.doesNotMatch(core, /PP\.escape\(boot\.company/);
	assert.match(core, /label: "Danh mục thuốc & vật tư"/);
	assert.match(core, /label: "Theo dõi số sê-ri"/);
	assert.doesNotMatch(core, /label: "Quản lý vật tư"/);
	assert.match(core, /window\.PHARMA_BOOT\.site_name/);
});

test("legacy interaction warning loses English and AI/mock sentence but keeps clinical warning", () => {
	const { PP } = portalHarness();
	const clean = PP.cleanInteractionWarning(
		"Chưa được đánh giá (Not Assessed). hệ thống không dùng kết quả AI/mock làm cảnh báo tương tác. Không có cảnh báo không đồng nghĩa với an toàn"
	);
	assert.doesNotMatch(clean, /Not Assessed|AI\/mock/);
	assert.match(clean, /Không có cảnh báo không đồng nghĩa với an toàn/);
	assert.equal(PP.statusLabel("Not Assessed"), "Chưa được đánh giá");
});

test("error extraction prefers fatal stock error over repeated valuation notifications", () => {
	const { PP } = portalHarness();
	const message = "Không đủ tồn tại kho bán";
	assert.equal(
		PP.extractErrorMessage({
			_server_messages: JSON.stringify([
				JSON.stringify({ message: "zero valuation warning" }),
				JSON.stringify({ message, raise_exception: 1 }),
				JSON.stringify({ message, raise_exception: 1 }),
			]),
		}),
		message
	);
});

test("prescription creation starts blank, preserves patient through add/remove and saves without null field error", async () => {
	const view = portalHarness();
	view.PP.state.boot.capabilities.can_verify_rx = true;
	view.PP.bindDrugPickers = () => {};
	await view.PP.views.prescriptions(view.container);
	view.ids.get("rx-toggle-new").onclick();
	assert.equal(view.container.querySelector(".rx-ln-item").value, "");
	assert.equal(view.container.querySelector(".rx-ln-qty").value, "1");
	assert.equal(view.container.querySelector(".rx-ln-ins").value, "");
	view.ids.get("rx-patient").value = "Synthetic Patient";
	view.ids.get("rx-add-line").onclick();
	assert.equal(view.ids.get("rx-patient").value, "Synthetic Patient");
	view.container.querySelector('.rx-ln-del[data-idx="1"]').onclick();
	assert.equal(view.ids.get("rx-patient").value, "Synthetic Patient");
	view.container.querySelector(".rx-ln-item").value = "UI-ITEM";
	await view.ids.get("rx-save-btn").onclick();
	const saved = view.requests.find((r) => r.method.endsWith("create_prescription"));
	assert.equal(saved.args.payload.patient_name, "Synthetic Patient");
	assert.equal(saved.args.payload.items[0].item_code, "UI-ITEM");
});

test("serial view reads real serial records and filters without editing stock status", async () => {
	const view = portalHarness({
		call: async (method) =>
			method.endsWith("list_serial_numbers")
				? {
						items: [
							{
								name: "SN-1",
								item_code: "DEVICE",
								warehouse: "Sales - PAI",
								status: "Active",
								reference_doctype: "Stock Entry",
								reference_name: "STE-1",
							},
						],
						total: 1,
				  }
				: undefined,
	});
	await view.PP.views["serial-numbers"](view.container);
	assert.match(view.container.html, /Theo dõi số sê-ri/);
	assert.match(view.container.html, /SN-1/);
	assert.match(view.container.html, /STE-1/);
	assert.doesNotMatch(view.container.html, /Tạo mặt hàng mới|pp-new-item-btn/);
	view.ids.get("serial-search").value = "SN-1";
	view.ids.get("serial-status").value = "Delivered";
	await view.ids.get("serial-filter").onclick();
	const request = view.requests.filter((r) => r.method.endsWith("list_serial_numbers")).at(-1);
	assert.equal(request.args.search, "SN-1");
	assert.equal(request.args.status, "Delivered");
});

test("catalog retains a single required tracking dropdown", async () => {
	const view = portalHarness();
	view.PP.state.boot.capabilities.can_manage_items = true;
	await view.PP.views.items(view.container);
	await view.ids.get("pp-new-item-btn").onclick();
	assert.match(view.modal.bodyHtml, /id="f-item-tracking"[^>]*required/);
	assert.match(view.modal.bodyHtml, /value="batch"/);
	assert.match(view.modal.bodyHtml, /value="serial"/);
	assert.doesNotMatch(view.modal.bodyHtml, /id="f-item-(?:batch|serial)"/);
	await view.modal.onMount();
	view.ids.get("f-item-tracking").value = "serial";
	await view.ids.get("f-item-save-btn").onclick();
	const payload = view.requests.filter((r) => r.method.endsWith("save_item")).at(-1)
		.args.payload;
	assert.equal(payload.tracking_mode, "serial");
	assert.equal(payload.has_serial_no, 1);
	assert.equal(payload.has_batch_no, 0);
});

test("invoice route opens draft price review; save is separate and never calls payment", async () => {
	const draft = invoice({
		docstatus: 0,
		status: "Draft",
		items: [{ name: "ROW-1", item_code: "UI-ITEM", qty: 1, rate: 0 }],
	});
	const view = portalHarness({
		invoices: [draft],
		call: async (method) => (method.endsWith("get_sales_invoice") ? draft : undefined),
	});
	await view.PP.views["sales-invoices"](view.container, draft.name);
	assert.match(view.modal.footerHtml, /Lưu hóa đơn/);
	view.modal.onMount();
	await view.ids.get("sinv-edit-save").onclick();
	assert.equal(
		view.requests.some((r) => r.method.endsWith("save_sales_invoice")),
		false
	);
	view.ids.get("sinv-edit-rate-0").value = "2500";
	await view.ids.get("sinv-edit-save").onclick();
	const saved = view.requests.find((r) => r.method.endsWith("save_sales_invoice"));
	assert.equal(saved.args.items[0].rate, 2500);
	assert.equal(
		view.requests.some((r) => r.method.endsWith("record_sales_invoice_payment")),
		false
	);
	assert.match(view.toasts.at(-1), /Bấm Thanh toán/);
});

test("invoice create form forces a draft before review/save and removes auto-submit checkbox", async () => {
	const view = await invoiceView(true, [], {
		items: [item()],
		call: async (method) => {
			if (method.endsWith("create_sales_invoice")) return { name: "UI-NEW", docstatus: 0 };
			if (method.endsWith("get_sales_invoice"))
				return invoice({ name: "UI-NEW", docstatus: 0, items: [] });
		},
	});
	await view.ids.get("sinv-toggle-new").onclick();
	assert.doesNotMatch(view.container.html, /sinv-submit-chk/);
	const selected = view.container.querySelector(".sinv-ln-item");
	selected.value = "UI-ITEM";
	selected.onchange();
	await view.ids.get("sinv-save-btn").onclick();
	assert.equal(
		view.requests.find((r) => r.method.endsWith("create_sales_invoice")).args.payload.submit,
		0
	);
	assert.match(view.modal.footerHtml, /Lưu hóa đơn/);
});

test("invoice create form renders stock and UOM options without referencing the wrong item variable", async () => {
	const view = await invoiceView(true, [], { items: [item()] });
	await view.ids.get("sinv-toggle-new").onclick();
	assert.match(view.container.html, /Lập hóa đơn bán hàng<\/h2>/);
	assert.match(view.container.html, /<option value="Sales - PAI">Sales - PAI<\/option>/);
	assert.equal(view.container.querySelector(".sinv-ln-item").value, "");
	assert.match(view.container.html, /<option value="">Chọn mặt hàng<\/option>/);
	const select = view.container.querySelector(".sinv-ln-item");
	select.value = "UI-ITEM";
	select.onchange();
	assert.match(view.container.html, /Tồn kho: 8/);
	assert.match(view.container.html, /Hộp \(×12\)/);
	assert.equal(view.container.querySelector(".sinv-ln-qty").value, "1");
	assert.equal(view.container.querySelector(".sinv-ln-uom").value, "Viên");
});

test("row-specific drug search results survive another row's selection and rerender", async () => {
	const view = await invoiceView(true, [], {
		items: [item("BASE")],
		call: async (method, args) =>
			method.endsWith("search_invoice_items") && args.search !== undefined
				? { items: [item(args.search)] }
				: undefined,
	});
	await view.ids.get("sinv-toggle-new").onclick();
	view.ids.get("sinv-add-line").onclick();
	for (const [index, query] of ["ROW-A", "ROW-B"].entries()) {
		const input = view.container.querySelector(`.sinv-ln-search[data-idx="${index}"]`);
		input.value = query;
		input.oninput();
		await view.runTimers();
	}
	const second = view.container.querySelector('.sinv-ln-item[data-idx="1"]');
	second.value = "ROW-B";
	second.onchange();
	assert.match(view.container.querySelector('.sinv-ln-item[data-idx="0"]').html, /ROW-A/);
	assert.match(view.container.querySelector('.sinv-ln-item[data-idx="1"]').html, /ROW-B/);
	assert.doesNotMatch(view.container.querySelector('.sinv-ln-item[data-idx="0"]').html, /ROW-B/);
});

test("ordinary invoice choices exclude ETC, disabled and zero stock on load and search", async () => {
	const view = await invoiceView(true, [], {
		items: [
			item("OTC"),
			{ ...item("ETC"), pharma_is_prescription_drug: 1 },
			{ ...item("ZERO"), available_qty: 0 },
			{ ...item("DISABLED"), disabled: 1 },
		],
	});
	await view.ids.get("sinv-toggle-new").onclick();
	for (const code of ["ETC", "ZERO", "DISABLED"])
		assert.ok(!view.container.querySelector(".sinv-ln-item").html.includes(`value="${code}"`));
	const search = view.container.querySelector(".sinv-ln-search");
	search.value = "drug";
	search.oninput();
	await view.runTimers();
	for (const code of ["ETC", "ZERO", "DISABLED"])
		assert.ok(!view.container.querySelector(".sinv-ln-item").html.includes(`value="${code}"`));
	assert.ok(
		view.requests
			.filter((r) => r.method.endsWith("search_invoice_items"))
			.every((r) => r.args.non_prescription_only === 1)
	);
});

test("prescription import preserves manual edits, search caches, prescribed UOM and quantities and prevents duplicates", async () => {
	const view = await invoiceView(true, [], {
		items: [item("OTC")],
		call: async (method) =>
			method.endsWith("get_prescription_cart")
				? {
						name: "RX-TEST",
						items: [
							{
								...item("ETC"),
								is_etc: 1,
								uom: "Hộp",
								qty: 2,
								conversion_factor: 12,
								base_rate: 500,
								rate: 6000,
							},
						],
				  }
				: undefined,
	});
	await view.ids.get("sinv-toggle-new").onclick();
	const select = view.container.querySelector(".sinv-ln-item");
	select.value = "OTC";
	select.onchange();
	view.container.querySelector(".sinv-ln-qty").value = "3";
	view.container.querySelector(".sinv-ln-rate").value = "777";
	const search = view.container.querySelector(".sinv-ln-search");
	search.value = "OTC search";
	search.oninput();
	await view.runTimers();
	view.ids.get("sinv-rx").value = "RX-TEST";
	view.ids.get("sinv-rx").onchange();
	await view.ids.get("sinv-rx-add").onclick();
	assert.equal(view.container.querySelector('.sinv-ln-item[data-idx="0"]').value, "OTC");
	assert.equal(
		view.container.querySelector('.sinv-ln-search[data-idx="0"]').value,
		"OTC search"
	);
	assert.equal(view.container.querySelector('.sinv-ln-rate[data-idx="0"]').value, "777");
	assert.equal(view.container.querySelector('.sinv-ln-qty[data-idx="0"]').value, "3");
	assert.equal(view.container.querySelector('.sinv-ln-item[data-idx="1"]').value, "ETC");
	assert.equal(view.container.querySelector('.sinv-ln-item[data-idx="1"]').disabled, true);
	assert.equal(view.container.querySelector('.sinv-ln-uom[data-idx="1"]').value, "Hộp");
	assert.equal(view.container.querySelector('.sinv-ln-qty[data-idx="1"]').value, "2");
	await view.ids.get("sinv-rx-add").onclick();
	assert.equal(view.container.querySelectorAll(".sinv-ln-item").length, 2);
	assert.match(view.toasts.at(-1), /đã được thêm/);
});

test("failed prescription verification leaves invoice lines unchanged", async () => {
	const view = await invoiceView(true, [], {
		call: async (method) => {
			if (method.endsWith("get_prescription_cart")) throw new Error("Chỉ đơn đã xác minh");
		},
	});
	await view.ids.get("sinv-toggle-new").onclick();
	view.ids.get("sinv-rx").value = "RX-TEST";
	view.ids.get("sinv-rx").onchange();
	await view.ids.get("sinv-rx-add").onclick();
	assert.equal(view.container.querySelector(".sinv-ln-item").value, "");
	assert.match(view.toasts.at(-1), /đã xác minh/);
});

test("unconfigured receipt method never enables payment or sends a receipt", async () => {
	const view = await invoiceView(true, [invoice()], {
		call: async (method) =>
			method.endsWith("get_invoice_payment_options")
				? {
						can_pay: true,
						outstanding_amount: 4000,
						payment_methods: [
							{
								mode_of_payment: "Cash",
								label: "Tiền mặt",
								account: "",
								error: "Chưa cấu hình tài khoản",
							},
						],
				  }
				: undefined,
	});
	view.container.querySelector(".sinv-pay-row").onclick();
	await view.modal.onMount();
	assert.equal(view.ids.get("sinv-pay-confirm").disabled, true);
	assert.match(view.ids.get("sinv-pay-modal-err").html, /Chưa cấu hình/);
	assert.match(view.modal.bodyHtml, /Mode of Payment/);
	await view.ids.get("sinv-pay-confirm").onclick();
	assert.equal(
		view.requests.some((r) => r.method.endsWith("record_sales_invoice_payment")),
		false
	);
});

test("a slower old drug search cannot overwrite the latest response", async () => {
	const old = deferred();
	const view = await invoiceView(true, [], {
		items: [item()],
		call: async (method, args) => {
			if (!method.endsWith("search_invoice_items") || args.search === undefined)
				return undefined;
			return args.search === "old" ? old.promise : { items: [item("NEW-RESULT")] };
		},
	});
	await view.ids.get("sinv-toggle-new").onclick();
	const input = view.container.querySelector(".sinv-ln-search");
	input.value = "old";
	input.oninput();
	const pending = view.runTimers();
	input.value = "new";
	input.oninput();
	await view.runTimers();
	old.resolve({ items: [item("OLD-RESULT")] });
	await pending;
	const options = view.container.querySelector(".sinv-ln-item").html;
	assert.match(options, /NEW-RESULT/);
	assert.doesNotMatch(options, /OLD-RESULT/);
});

test("payment options keep confirmation disabled while loading, then accept a partial receipt", async () => {
	const options = deferred();
	const view = await invoiceView(true, [invoice()], {
		call: async (method) => {
			if (method.endsWith("get_invoice_payment_options")) return options.promise;
			if (method.endsWith("record_sales_invoice_payment"))
				return { payment_entry: "PAY-UI", outstanding_amount: 3000 };
		},
	});
	view.container.querySelector(".sinv-pay-row").onclick();
	const pending = view.modal.onMount();
	const confirm = view.ids.get("sinv-pay-confirm");
	assert.equal(confirm.disabled, true);
	options.resolve({
		can_pay: true,
		outstanding_amount: 4000,
		payment_methods: paymentMethods,
	});
	await pending;
	assert.equal(confirm.disabled, false);
	assert.match(view.ids.get("sinv-pay-mode").html, /value="Cash">Tiền mặt/);
	assert.match(view.ids.get("sinv-pay-mode").html, /value="Bank Draft">Chuyển khoản/);
	const mode = view.ids.get("sinv-pay-mode");
	mode.value = "Bank Draft";
	mode.onchange();
	assert.equal(view.ids.get("sinv-pay-account").value, "Bank - PAI");
	assert.equal(view.ids.get("sinv-pay-bank-fields").style.display, "grid");
	view.ids.get("sinv-pay-reference").value = "UI-TRANSFER";
	view.ids.get("sinv-pay-reference-date").value = "2026-12-12";
	view.ids.get("sinv-pay-amount").value = "1000";
	await confirm.onclick();
	const receipt = view.requests.find((r) => r.method.endsWith("record_sales_invoice_payment"));
	assert.equal(receipt.args.amount, 1000);
	assert.equal(receipt.args.invoice, "UI-SINV");
	assert.equal(receipt.args.request_id, "ui-request");
	assert.equal(receipt.args.mode_of_payment, "Bank Draft");
	assert.equal(receipt.args.paid_to, "Bank - PAI");
	assert.match(view.toasts[0], /Còn nợ: 3000/);
});

test("invalid payment amounts never reach the payment API", async () => {
	const view = await invoiceView(true, [invoice()], {
		call: async (method) =>
			method.endsWith("get_invoice_payment_options")
				? {
						can_pay: true,
						outstanding_amount: 4000,
						payment_methods: paymentMethods,
				  }
				: undefined,
	});
	view.container.querySelector(".sinv-pay-row").onclick();
	await view.modal.onMount();
	for (const amount of ["0", "-1", "4001", "NaN"]) {
		view.ids.get("sinv-pay-amount").value = amount;
		await view.ids.get("sinv-pay-confirm").onclick();
		assert.match(view.ids.get("sinv-pay-modal-err").html, /Số tiền thu phải lớn hơn 0/);
	}
	assert.ok(!view.calls.some((m) => m.endsWith("record_sales_invoice_payment")));
});

test("release dropdown only offers active unrecalled batches with positive quarantine stock", async () => {
	const batches = [
		{ name: "POSITIVE", quarantine_qty: "2.5", pharma_quality_status: "Quarantine" },
		{ name: "ZERO", quarantine_qty: 0 },
		{ name: "NEGATIVE", quarantine_qty: -1 },
		{ name: "UNKNOWN" },
		{ name: "INVALID", quarantine_qty: "bad" },
		{ name: "RECALLED", quarantine_qty: 4, pharma_quality_status: "Recalled" },
		{ name: "DISABLED", quarantine_qty: 4, disabled: "1" },
	];
	const view = portalHarness({ batches });
	await view.PP.views["batch-releases"](view.container);
	const choices = view.ids.get("pbr-batch").html;
	assert.match(choices, /value="POSITIVE"/);
	assert.match(choices, /Cách ly, tồn cách ly: 2.5/);
	for (const batch of batches.slice(1))
		assert.ok(!choices.includes(`value="${batch.name}"`), batch.name);
});

test("recall wording is concise and uses the configured return warehouse dynamically", async () => {
	const view = portalHarness();
	view.PP.state.boot.settings.return_warehouse = "Return - OTHER";
	await view.PP.views["drug-recalls"](view.container);
	assert.match(view.container.html, /<label class="pp-label">Chọn các lô bị ảnh hưởng<\/label>/);
	assert.doesNotMatch(view.container.html, /Giữ Ctrl|Recalled/);
	assert.match(view.container.html, /khóa bán vĩnh viễn/);
	assert.match(view.container.html, /toàn bộ tồn kho còn lại/);
	assert.match(view.container.html, /chuyển về kho: <strong>Return - OTHER/);
});

test("pharmacist payment button opens the existing standard receipt modal", async () => {
	const view = await invoiceView(true, [invoice()]);
	const buttons = view.container.querySelectorAll(".sinv-pay-row");
	assert.equal(buttons.length, 1);
	buttons[0].onclick();
	assert.match(view.modal.title, /Ghi nhận thanh toán/);
	assert.match(view.modal.bodyHtml, /Số tiền thu/);
	assert.match(view.modal.footerHtml, /id="sinv-pay-confirm" disabled/);
	assert.match(view.container.html, /Còn nợ: 4000/);
});

test("payment action stays hidden without permission, or on drafts, returns and paid invoices", async () => {
	const denied = await invoiceView(false, [invoice()]);
	assert.equal(denied.container.querySelectorAll(".sinv-pay-row").length, 0);
	const view = await invoiceView(true, [
		invoice({ docstatus: 0 }),
		invoice({ docstatus: 2 }),
		invoice({ is_return: 1 }),
		invoice({ outstanding_amount: 0 }),
	]);
	assert.equal(view.container.querySelectorAll(".sinv-pay-row").length, 0);
});

test("invoice initial choices use the stocked warehouse search, not the whole catalog", async () => {
	const view = await invoiceView(true, []);
	assert.ok(view.calls.includes("pharma_supply_chain.api.portal.search_invoice_items"));
	assert.ok(!view.calls.includes("pharma_supply_chain.api.portal.list_items"));
	assert.match(source("views_sales.js"), /!sel\.isConnected/);
	assert.match(source("views_sales.js"), /rowItemOptions\[idx\] = rows/);
});

test("requested Vietnamese titles and warehouse label remain concise", () => {
	const sales = source("views_sales.js");
	for (const label of [
		"Quầy bán lẻ nhà thuốc</h1>",
		"Quản lý khách hàng</h1>",
		"Lập hóa đơn bán hàng</h2>",
		"Đơn thuốc đính kèm (bắt buộc nếu có thuốc kê đơn(ETC))",
	]) {
		assert.ok(sales.includes(label), label);
	}
	assert.ok(!sales.includes("(Kho bán hàng đã cấu hình)"));
	for (const name of ["core.js", "views_sales.js", "views_catalog.js", "views_admin.js"]) {
		const withoutComments = source(name).replace(/\/\*[\s\S]*?\*\//g, "");
		assert.ok(!/\bPOS\b/.test(withoutComments), name);
	}
});

test("release wording changes display labels but preserves the Released status code", () => {
	for (const name of ["core.js", "views_qc.js", "views_catalog.js", "views_admin.js"]) {
		assert.ok(!/duyệt nhả|nhả lô|đã nhả/i.test(source(name)), name);
	}
	assert.match(source("core.js"), /Released: \["Được phép lưu hành", "pp-pill-released"\]/);
	assert.ok(source("views_qc.js").includes('"Released"'));
	assert.ok(source("views_qc.js").includes("Duyệt lưu hành"));
});

test("shared typography and controls are larger without disabling zoom", () => {
	const css = fs.readFileSync(path.join(root, "public/css/pharma_portal.css"), "utf8");
	assert.match(css, /--pp-text-base: 16px/);
	assert.match(css, /--pp-text-sm: 14px/);
	assert.match(css, /\.pp-btn \{[^}]+min-height: 44px/s);
	assert.match(css, /\.pp-textarea \{[^}]+min-height: 44px/s);
	assert.match(css, /:focus-visible/);
	assert.ok(!source("views_sales.js").match(/font-size:1[0-3](?:\.\d+)?px/));
	const html = fs.readFileSync(path.join(root, "www/pharma.html"), "utf8");
	assert.ok(!/user-scalable=no|maximum-scale=1/.test(html));
});

test("consolidated AI view retains all five tabs and the OCR autosave and skip-reason controls", () => {
	const clinical = source("views_clinical.js");
	for (const id of ["intake", "ocr", "matching", "safety", "verification"])
		assert.ok(clinical.includes(`{ id: "${id}", label:`), id);
	assert.match(clinical, /scan-workflow-tabs.*role="tablist"/);
	assert.match(clinical, /data-scan-tab="\$\{stage\.id\}" role="tab" aria-selected=/);
	assert.match(clinical, /ocrReviewController\.savePending\(\)/);
	assert.match(clinical, /PharmaScanReview\.missingSkipReasons/);
	assert.match(clinical, /PharmaScanReview\.rowAppearance/);
	assert.match(clinical, /canCreateDocuments/);
	const html = fs.readFileSync(path.join(root, "www/pharma.html"), "utf8");
	assert.match(html, /ocr_review\.js\?v=2026\.25/);
	assert.match(html, /views_clinical\.js\?v=2026\.25/);
});

test("AI panels use stable markup rather than translated warning text", () => {
	const clinical = source("views_clinical.js");
	const classifier =
		/const stageForNode = (\(node\) => \{[\s\S]*?\n\t{4}\});\n\t{4}existingNodes/.exec(
			clinical
		);
	assert.ok(classifier, "stage classifier is present");
	const stageForNode = vm.runInNewContext(`(${classifier[1]})`, {
		stagePanels: Object.fromEntries(
			["intake", "ocr", "matching", "safety", "verification"].map((id) => [id, {}])
		),
	});
	for (const [stage, text] of [
		["ocr", "⚠️ Chế độ giả lập: Kết quả trích xuất là dữ liệu mẫu."],
		["verification", "Hóa đơn đang ở trạng thái nháp — chưa trừ tồn kho."],
		["safety", "Nội dung rà soát tương tác đã được đổi nhãn."],
		["matching", "Đối chiếu thuốc đã chọn"],
	]) {
		assert.ok(clinical.includes(`data-scan-stage="${stage}"`), stage);
		for (const textContent of [text, "Nhãn mới không ảnh hưởng đến tab"]) {
			assert.equal(
				stageForNode({
					dataset: { scanStage: stage },
					textContent,
					matches: () => false,
					querySelector: () => null,
				}),
				stage
			);
		}
	}
	for (const [selector, stage] of [
		["textarea[readonly]", "ocr"],
		[".pp-form-grid", "intake"],
		["#scan-summary-btn", "safety"],
		[".scan-item-row", "matching"],
		["#scan-continue-safety-btn", "matching"],
		["#scan-verify-btn", "verification"],
	]) {
		assert.equal(
			stageForNode({
				dataset: {},
				textContent: "Nhãn tiếng Việt",
				matches: (s) => s === selector,
				querySelector: (s) => (s.split(", ").includes(selector) ? {} : null),
			}),
			stage
		);
	}
	assert.doesNotMatch(classifier[1], /textContent|text\.includes/);
});

async function retailView(call) {
	const view = portalHarness({
		call: async (method, args) => {
			const result = call ? await call(method, args) : undefined;
			if (result !== undefined) return result;
			if (method.endsWith("get_pos_catalog"))
				return {
					items: [
						{ ...item(), available_qty: 60, category: "OTC", fefo_batch: "BATCH-OLD" },
					],
					customers: [{ name: "CUSTOMER", customer_name: "Khách kiểm thử" }],
					verified_prescriptions: [{ name: "RX-TEST", patient_name: "Người bệnh" }],
					payment_methods: paymentMethods,
					sales_warehouse: "Sales - PAI",
				};
		},
	});
	await view.PP.views.pos(view.container);
	view.container.querySelector(".pp-pos-item").onclick();
	return view;
}

async function confirmRetailCheckout(view) {
	view.ids.get("pos-checkout-btn").onclick();
	view.modal.onMount();
	await view.ids.get("pos-confirm-pay").onclick();
}

test("long retail prescriptions scroll separately from checkout footer and selection already links", async () => {
	const view = await retailView(async (method) =>
		method.endsWith("get_prescription_cart")
			? {
					name: "RX-TEST",
					items: Array.from({ length: 30 }, (_, index) => ({
						...item(`RX-${index}`),
						qty: 1,
						uom: "Viên",
					})),
			  }
			: undefined
	);
	await view.ids.get("pos-rx").onchange({ target: { value: "RX-TEST" } });
	assert.equal(view.PP.state.retailDraft.selectedPrescription, "RX-TEST");
	assert.match(view.container.html, /pp-pos-scroll/);
	assert.match(view.container.html, /pp-pos-checkout-footer[\s\S]*pos-checkout-btn/);
	assert.doesNotMatch(view.container.html, /Chỉ gắn đơn|pos-rx-link/);
	assert.equal(view.ids.get("pos-checkout-btn").disabled, false);
	const css = fs.readFileSync(path.join(root, "public/css/pharma_portal.css"), "utf8");
	assert.match(css, /\.pp-pos-cart \{[^}]*max-height: calc\(100dvh/s);
	assert.match(css, /\.pp-pos-scroll \{[^}]*overflow-y: auto/s);
	assert.match(css, /\.pp-pos-checkout-footer \{[^}]*flex: 0 0 auto/s);
});

test("retail navigation preserves cart quantities, UOM, customer, prescription and payment while refreshing stock", async () => {
	let refreshed = false;
	const view = await retailView(async (method) => {
		if (method.endsWith("get_prescription_cart")) return { name: "RX-TEST", items: [] };
		if (refreshed && method.endsWith("get_pos_catalog"))
			return {
				items: [{ ...item(), available_qty: 30, fefo_batch: "BATCH-NEW" }],
				verified_prescriptions: [{ name: "RX-TEST" }],
				payment_methods: paymentMethods,
			};
	});
	const uom = view.container.querySelector(".pos-cart-uom");
	uom.value = "Hộp";
	uom.onchange();
	view.container.querySelector(".pos-step-plus").onclick();
	const customer = view.ids.get("pos-customer");
	customer.value = "CUSTOMER";
	customer.onchange();
	await view.ids.get("pos-rx").onchange({ target: { value: "RX-TEST" } });
	view.container.querySelector('.pp-tab[data-pm="Bank Draft"]').onclick();
	view.container.querySelector('.pp-tab[data-cat="OTC"]').onclick();
	view.ids.get("pos-search").value = "Thuốc";
	view.ids.get("pos-search").oninput();
	await view.PP.views["sales-invoices"](view.container);
	refreshed = true;
	await view.PP.views.pos(view.container);
	const draft = view.PP.state.retailDraft;
	assert.equal(draft.cart.length, 1);
	assert.equal(draft.cart[0].qty, 2);
	assert.equal(draft.cart[0].uom, "Hộp");
	assert.equal(draft.cart[0].conversion_factor, 12);
	assert.equal(draft.cart[0].rate, 6000);
	assert.equal(draft.cart[0].available_qty, 30);
	assert.equal(draft.cart[0].fefo_batch, "BATCH-NEW");
	assert.equal(draft.selectedCustomer, "CUSTOMER");
	assert.equal(view.ids.get("pos-customer").value, "CUSTOMER");
	assert.equal(draft.selectedPrescription, "RX-TEST");
	assert.equal(draft.rxDetail.name, "RX-TEST");
	assert.equal(draft.paymentMode, "Bank Draft");
	assert.equal(draft.categoryFilter, "OTC");
	assert.equal(view.ids.get("pos-search").value, "Thuốc");
	assert.match(view.container.html, /✓ Hoàn tất thanh toán/);
	assert.doesNotMatch(view.container.html, /\(Xuất FEFO\)/);
});

test("explicit clearing stays cleared after returning to retail", async () => {
	const view = await retailView();
	view.ids.get("pos-clear-cart").onclick();
	await view.PP.views.pos(view.container);
	assert.equal(view.PP.state.retailDraft.cart.length, 0);
	assert.equal(view.ids.get("pos-checkout-btn").disabled, true);
});

test("failed checkout retains the draft and does not remove cart rows", async () => {
	const view = await retailView(async (method) => {
		if (method.endsWith("pos_checkout")) throw new Error("Không đủ tồn kho");
	});
	await confirmRetailCheckout(view);
	assert.match(view.container.html, /Không đủ tồn kho/);
	await view.PP.views.pos(view.container);
	assert.equal(view.PP.state.retailDraft.cart.length, 1);
	assert.equal(view.PP.state.retailDraft.cart[0].qty, 1);
});

test("successful checkout clears the draft before the asynchronous catalog refresh", async () => {
	const catalog = deferred();
	let paid = false;
	const view = await retailView(async (method) => {
		if (method.endsWith("pos_checkout")) {
			paid = true;
			return { name: "SINV-RETAIL", grand_total: 500 };
		}
		if (paid && method.endsWith("get_pos_catalog")) return catalog.promise;
	});
	const pending = confirmRetailCheckout(view);
	for (let i = 0; i < 8; i++) await Promise.resolve();
	assert.equal(paid, true);
	assert.equal(view.PP.state.retailDraft.cart.length, 0);
	assert.equal(view.PP.state.retailDraft.selectedCustomer, "");
	catalog.resolve({ items: [], customers: [] });
	await pending;
	assert.match(view.modal.title, /Thanh toán thành công/);
	await view.PP.views.pos(view.container);
	assert.equal(view.PP.state.retailDraft.cart.length, 0);
});

test("retail draft cannot leak to another user or company", async () => {
	for (const change of [
		(boot) => {
			boot.user.email = "other@example.test";
		},
		(boot) => {
			boot.company = "OTHER";
		},
	]) {
		const view = await retailView();
		change(view.PP.state.boot);
		await view.PP.views.pos(view.container);
		assert.equal(view.PP.state.retailDraft.cart.length, 0);
	}
});

test("returning to retail keeps unavailable rows but prevents increasing their quantities", async () => {
	let noStock = false;
	const view = await retailView(async (method) => {
		if (noStock && method.endsWith("get_pos_catalog")) return { items: [] };
	});
	noStock = true;
	await view.PP.views.pos(view.container);
	view.container.querySelector(".pos-step-plus").onclick();
	assert.equal(view.PP.state.retailDraft.cart[0].qty, 1);
	assert.equal(view.PP.state.retailDraft.cart[0].available_qty, 0);
	assert.equal(view.PP.state.retailDraft.cart[0].fefo_batch, "");
	assert.match(view.toasts[0], /Chỉ còn 0/);
});

test("supplier choices omit disabled suppliers, including a previously selected supplier", () => {
	const { PP } = portalHarness();
	const suppliers = [
		{ name: "ACTIVE", disabled: "0" },
		{ name: "DISABLED", disabled: "1" },
	];
	assert.match(PP.renderSupplierOptionsHtml(suppliers, null, ""), /value="ACTIVE"/);
	assert.doesNotMatch(
		PP.renderSupplierOptionsHtml(suppliers, null, "DISABLED"),
		/value="DISABLED"/
	);
	assert.doesNotMatch(PP.renderSupplierOptionsHtml([], suppliers[1], "DISABLED"), /DISABLED/);
	assert.equal(
		PP.supplierPickerHintText({ items: suppliers, total: 10 }),
		"Hiển thị 1 nhà cung cấp."
	);
	assert.equal(PP.supplierPickerHintText({ items: [], total: 0 }), "Hiển thị 0 nhà cung cấp.");
});

test("purchase receipt supplier searches exclude disabled suppliers initially and after filtering", async () => {
	const view = portalHarness({
		call: async (method) => {
			if (method.endsWith("search_suppliers"))
				return {
					items: [
						{ name: "ACTIVE", disabled: 0 },
						{ name: "DISABLED", disabled: 1 },
					],
					total: 2,
				};
		},
	});
	await view.PP.views["purchase-receipts"](view.container);
	const searches = () => view.requests.filter((r) => r.method.endsWith("search_suppliers"));
	assert.equal(searches()[0].args.include_disabled, 0);
	view.ids.get("pp-toggle-pr-form").onclick();
	const search = view.container.querySelector('input[id="pr-supplier-search"]');
	assert.ok(search);
	search.value = "ACTIVE";
	search.oninput();
	await view.runTimers();
	assert.equal(searches().length, 2);
	assert.ok(searches().every((r) => r.args.include_disabled === 0));
	assert.doesNotMatch(view.ids.get("pr-supplier").html, /value="DISABLED"/);
	assert.equal(view.ids.get("pr-supplier-hint").textContent, "Hiển thị 1 nhà cung cấp.");
});
