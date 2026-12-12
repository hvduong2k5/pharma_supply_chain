/* Run: node --test pharma_supply_chain/tests/test_ocr_review_ui.js */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

// Small DOM fixture for the standalone OCR panel; no browser or patient data needed.
class NodeFixture {
	constructor(tag) {
		this.tagName = tag.toUpperCase();
		this.children = [];
		this.style = {};
		this.dataset = {};
		this.listeners = {};
		this.value = "";
		this.text = "";
	}
	set textContent(value) {
		this.text = String(value);
	}
	get textContent() {
		return this.text + this.children.map((child) => child.textContent).join("");
	}
	append(child) {
		this.children.push(child);
		child.parent = this;
	}
	appendChild(child) {
		this.append(child);
	}
	replaceChildren() {
		this.children = [];
		this.text = "";
	}
	addEventListener(event, listener) {
		this.listeners[event] = listener;
	}
	insertAdjacentElement(_position, child) {
		this.parent.append(child);
	}
	focus() {
		this.focused = true;
	}
	get options() {
		return this.children;
	}
	get selectedIndex() {
		return this.children.findIndex((child) => child.value === this.value);
	}
	querySelector(selector) {
		const match = selector.match(/^option\[value="(.+)"\]$/);
		return match ? this.children.find((child) => child.value === match[1]) : null;
	}
}
function descendants(root, predicate) {
	return root.children.flatMap((child) => [
		...(predicate(child) ? [child] : []),
		...descendants(child, predicate),
	]);
}
function fixture(overrides = {}, canReview = true) {
	const root = new NodeFixture("div");
	const context = vm.createContext({
		window: {},
		setTimeout,
		clearTimeout,
		CSS: { escape: (value) => value },
		document: {
			head: new NodeFixture("head"),
			createElement: (tag) => new NodeFixture(tag),
			getElementById: () => null,
		},
	});
	vm.runInContext(
		fs.readFileSync(path.join(__dirname, "../public/js/ocr_review.js"), "utf8"),
		context
	);
	let doc = {
		name: "SYNTHETIC-SCAN",
		modified: "v1",
		workflow_state: "OCR Review",
		patient_name: "Synthetic",
		ocr_attempt: 1,
		items: [1, 2].map((index) => ({
			name: `row-${index}`,
			extracted_drug_name: `Drug ${index}`,
			qty: 5,
			dosage_instruction: "Theo đơn",
			needs_review: 1,
			reviewed: 0,
			field_confidence: '{"qty":null}',
			review_selected_item: "ITEM-1",
		})),
		...overrides,
	};
	const calls = [];
	const call = async (method, args) => {
		if (method.endsWith("search_invoice_items"))
			return {
				items: [
					{
						item_code: "ITEM-1",
						item_name: "Drug fixture",
						stock_uom: "Nos",
						available_qty: 5,
					},
				],
			};
		calls.push({ method, args });
		const lines = args.lines || [{ row_name: args.row_name, values: args.values }];
		doc = {
			...doc,
			modified: `v${calls.length + 1}`,
			items: doc.items.map((row) => {
				const line = lines.find((entry) => entry.row_name === row.name);
				return line ? { ...row, ...line.values, reviewed: 1 } : row;
			}),
		};
		return doc;
	};
	const controller = context.window.PharmaOCRReview(root, doc, call, async () => {}, canReview, {
		ocrOnly: true,
	});
	const inputs = descendants(root, (node) => node.tagName === "INPUT");
	return {
		root,
		controller,
		calls,
		context,
		quantities: inputs.filter((node) => node.type === "number"),
		buttons: descendants(
			root,
			(node) => node.tagName === "BUTTON" && node.textContent === "Lưu dòng OCR"
		),
		reasons: inputs.filter(
			(node) => node.placeholder === "Đối chiếu với đơn gốc / nhãn thuốc"
		),
	};
}

test("patient name save button keeps its label before and after success", async () => {
	assert.doesNotMatch(
		fs.readFileSync(path.join(__dirname, "../public/js/ocr_review.js"), "utf8"),
		/\? "Xác nhận tên" : "Lưu tên"/
	);
	const view = fixture();
	const name = descendants(
		view.root,
		(node) => node.tagName === "INPUT" && node.maxLength === 140
	)[0];
	name.value = "Synthetic Updated";
	const confirm = descendants(
		view.root,
		(node) => node.tagName === "INPUT" && node.type === "checkbox"
	)[0];
	confirm.checked = true;
	const button = descendants(
		view.root,
		(node) => node.tagName === "BUTTON" && node.textContent === "Lưu tên bệnh nhân"
	)[0];
	assert.ok(button);
	await button.listeners.click({ currentTarget: button });
	assert.equal(button.textContent, "Lưu tên bệnh nhân");
	assert.equal(view.calls[0].args.patient_name, "Synthetic Updated");
});

test("hide raw confidence JSON without dropping metadata", () => {
	const view = fixture();
	assert.equal(view.root.textContent.includes('"qty":null'), false);
	assert.equal(view.root.textContent.includes("confidence"), false);
	assert.equal(view.root.textContent.includes("Giữ tên đọc từ đơn"), false);
});
test("auto-save every pending row in a single versioned request", async () => {
	const view = fixture();
	view.quantities[0].value = "4";
	view.quantities[1].value = "3";
	const doc = await view.controller.savePending();
	assert.equal(view.calls.length, 1);
	assert.equal(view.calls[0].args.expected_modified, "v1");
	assert.equal(view.calls[0].args.lines.length, 2);
	assert.deepEqual(
		Array.from(doc.items, (row) => row.qty),
		[4, 3]
	);
	await view.controller.savePending();
	assert.equal(view.calls.length, 1);
});
test("quantity above selected stock blocks auto-save before sending data", async () => {
	const view = fixture();
	await new Promise(setImmediate); // Finish the cross-realm mocked stock search.
	view.quantities[0].value = "6";
	await assert.rejects(view.controller.savePending(), /tồn kho/);
	assert.equal(view.calls.length, 0);
});
test("manual save accepts equal stock and preserves another row's unsaved edits", async () => {
	const view = fixture();
	await new Promise(setImmediate);
	view.quantities[1].value = "4";
	view.reasons[0].value = "Đối chiếu đơn gốc";
	await view.buttons[0].listeners.click({ currentTarget: view.buttons[0] });
	assert.equal(view.calls.length, 1);
	assert.equal(view.calls[0].args.values.qty, 5);
	assert.equal(view.quantities[1].value, "4");
	await view.controller.savePending();
	assert.equal(view.calls[1].args.expected_modified, "v2");
	assert.equal(view.calls[1].args.lines.length, 1);
	assert.equal(view.calls[1].args.lines[0].row_name, "row-2");
});
test("manual save rejects quantity above stock", async () => {
	const view = fixture();
	await new Promise(setImmediate);
	view.quantities[0].value = "6";
	view.reasons[0].value = "Đối chiếu đơn gốc";
	await view.buttons[0].listeners.click({ currentTarget: view.buttons[0] });
	assert.equal(view.calls.length, 0);
	assert.match(view.root.textContent, /tồn kho/);
});
test("missing quantity blocks auto-save rather than guessing one", async () => {
	const view = fixture();
	view.quantities[0].value = "";
	await assert.rejects(view.controller.savePending(), /số lượng/);
	assert.equal(view.calls.length, 0);
});
test("view-only manager cannot auto-save or edit lines", async () => {
	const view = fixture({}, false);
	await view.controller.savePending();
	assert.equal(view.calls.length, 0);
	assert.equal(view.buttons.length, 0);
	assert.equal(view.quantities[0].disabled, true);
	assert.equal(view.root.textContent.includes("Chỉ Dược sĩ hoặc Quản trị hệ thống"), false);
});
test("verification changes compare numeric quantity and dosage with immutable OCR", () => {
	const { context } = fixture();
	const original = { extracted_drug_name: "Drug", qty: "5", dosage_instruction: "Theo đơn" };
	const doc = { ocr_result_json: JSON.stringify({ items: [original] }) };
	const review = context.window.PharmaScanReview;
	assert.equal(review.changedFields(doc, { ...original, qty: 5 }, 0).length, 0);
	assert.deepEqual(
		Array.from(
			review.changedFields(doc, { ...original, qty: 4, dosage_instruction: "Sau ăn" }, 0)
		),
		["Số lượng", "Liều dùng"]
	);
});
test("a UI selection is not a resolved item; valid skipped rows do not trigger warning", () => {
	const review = fixture().context.window.PharmaScanReview;
	const warnings = review.unresolvedRows({
		items: [
			{ matched_item: "ITEM-1" },
			{ review_selected_item: "ITEM-2" },
			{ resolution_status: "Skipped", resolution_reason: "Đã có thuốc" },
			{ resolution_status: "Skipped", resolution_reason: "   " },
		],
	});
	assert.deepEqual(Array.from(warnings), [
		"Dòng 2: chưa chốt mã thuốc",
		"Dòng 4: chưa ghi lý do bỏ qua",
	]);
});
test("skipped rows have a separate gray color even when their OCR was edited", () => {
	const review = fixture().context.window.PharmaScanReview;
	assert.equal(review.rowAppearance(true, true).className, "scan-row-skipped");
	assert.match(review.rowAppearance(true, true).style, /#f1f5f9/);
	assert.match(review.rowAppearance(false, true).style, /#eff6ff/);
	assert.equal(review.rowAppearance(false, false).style, "");
});
test("skip reason pre-check identifies missing reasons before Safety Review", () => {
	const review = fixture().context.window.PharmaScanReview;
	assert.deepEqual(
		Array.from(
			review.missingSkipReasons([
				{ resolution_status: "Matched" },
				{ resolution_status: "Skipped", resolution_reason: "   " },
				{ resolution_status: "Skipped", resolution_reason: "Khách đã có thuốc" },
			])
		),
		[2]
	);
});
