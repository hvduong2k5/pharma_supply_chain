"""Integrity checks for the curated Vietnamese demo catalog (no database needed).

The catalog replaces the 54k-row national import on ``after_install``; these
tests keep it realistic and correctly sized (the full priced hospital price
list, not the 54k code-only national catalog) and safe to seed on sites.
"""

import json
import re
import unicodedata

from frappe.tests import UnitTestCase

from pharma_supply_chain import demo_catalog

PLACEHOLDER_RE = re.compile(r"(demo|placeholder|sample|test)[\s\-_]*\d", re.IGNORECASE)
ALLOWED_UOMS = {
	"Viên",
	"Vỉ",
	"Hộp",
	"Cái",
	"Ống",
	"Lọ",
	"Gói",
	"Chai",
	"Bộ",
	"Tuýp",
	"Cuộn",
	"Sợi",
	"Lít",
	"Kg",
	"ml",
	"Túi",
	"Miếng",
	"Can",
	"Thùng",
	"Tờ",
	"Đôi",
	"Gam",
	"Test",
}
ALLOWED_DOSAGE_FORMS = {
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
}
ALLOWED_SUPPLIERS = {
	"Công ty Cổ phần Dược Hậu Giang (DHG Pharma)",
	"Công ty Cổ phần Dược phẩm Imexpharm",
	"Tổng Công ty Cổ phần Y tế Danameco",
	"Công ty TNHH Omron Healthcare Việt Nam",
	"Công ty TNHH B. Braun Việt Nam",
	"Công ty TNHH Roche Diagnostics Việt Nam",
}


class TestDemoCatalogData(UnitTestCase):
	@classmethod
	def setUpClass(cls):
		cls.catalog = demo_catalog.load_catalog()
		cls.items = cls.catalog["items"]

	def test_catalog_size_is_install_sized(self):
		self.assertGreaterEqual(len(self.items), 500, "Demo catalog must feel like a real pharmacy")
		self.assertLess(len(self.items), 4000, "Install must not seed the 50k national catalog")
		self.assertIn("Bệnh viện Đa khoa Văn Bàn", self.catalog["source"])

	def test_item_codes_are_unique_and_readable(self):
		codes = [row["item_code"] for row in self.items]
		self.assertEqual(len(codes), len(set(codes)))
		for code in codes:
			self.assertRegex(code, r"^(OTC|ETC|VT|TB|HC)-[A-Z0-9-]+$")
			self.assertNotRegex(code, PLACEHOLDER_RE)

	def test_names_groups_and_units_are_real_vietnamese(self):
		for row in self.items:
			self.assertTrue(row["item_name"].strip())
			self.assertNotRegex(row["item_name"], PLACEHOLDER_RE)
			self.assertIn(row["item_group"], demo_catalog.ITEM_GROUPS)
			self.assertIn(row["stock_uom"], ALLOWED_UOMS)
			self.assertRegex(row["pharma_manufacturer_name"], r"[A-Za-zÀ-ỹ]")
			self.assertTrue(row["country_of_origin"])

	def test_prices_are_positive_with_realistic_margin(self):
		for row in self.items:
			sell, buy = row["sell_rate"], row["buy_rate"]
			self.assertIsInstance(sell, int)
			self.assertIsInstance(buy, int)
			self.assertGreater(sell, 0, row["item_code"])
			self.assertGreater(buy, 0, row["item_code"])
			self.assertLess(buy, sell, row["item_code"])
			self.assertGreaterEqual(buy / sell, 0.5, row["item_code"])

	def test_prescription_flag_matches_group(self):
		for row in self.items:
			expected = 1 if row["item_group"] == "Thuốc kê đơn (ETC)" else 0
			self.assertEqual(row["is_rx"], expected, row["item_code"])

	def test_dosage_forms_match_item_select_options(self):
		for row in self.items:
			self.assertIn(row["pharma_dosage_form"], ALLOWED_DOSAGE_FORMS, row["item_code"])

	def test_suppliers_are_real_vietnamese_companies(self):
		suppliers = {row["supplier"] for row in self.items}
		self.assertTrue(suppliers.issubset(ALLOWED_SUPPLIERS))
		self.assertGreaterEqual(len(suppliers), 5)

	def test_batch_items_have_matching_batches(self):
		batch_items = [row for row in self.items if row["tracking"] == "batch"]
		self.assertGreaterEqual(len(batch_items), 20)
		for row in batch_items:
			self.assertFalse(row["serials"], row["item_code"])
			self.assertGreaterEqual(len(row["batches"]), 1)
			self.assertEqual(sum(b["qty"] for b in row["batches"]), row["stock_qty"])
			for batch in row["batches"]:
				self.assertGreater(batch["qty"], 0)
				self.assertGreater(batch["expiry_days"], 0)
				self.assertRegex(batch["batch_no"], r"^[A-Z]{2,4}-\d{5}[AB]$")

	def test_serial_items_have_one_unique_serial_per_unit(self):
		serial_items = [row for row in self.items if row["tracking"] == "serial"]
		self.assertGreaterEqual(len(serial_items), 5)
		seen = set()
		for row in serial_items:
			self.assertFalse(row["batches"], row["item_code"])
			self.assertEqual(len(row["serials"]), row["stock_qty"])
			for serial in row["serials"]:
				self.assertNotIn(serial, seen, f"Duplicate serial {serial}")
				seen.add(serial)

	def test_all_batch_and_serial_ids_are_unique(self):
		batch_ids = [b["batch_no"] for row in self.items for b in row["batches"]]
		serial_ids = [s for row in self.items for s in row["serials"]]
		self.assertEqual(len(batch_ids), len(set(batch_ids)))
		self.assertEqual(len(serial_ids), len(set(serial_ids)))

	def test_stock_quantities_are_positive(self):
		for row in self.items:
			self.assertGreater(row["stock_qty"], 0, row["item_code"])

	def test_item_description_includes_manufacturer_and_origin(self):
		for row in self.items:
			description = demo_catalog._item_description(row)
			self.assertIn(row["item_name"], description)
			self.assertIn(row["pharma_manufacturer_name"], description)
			self.assertIn(row["country_of_origin"], description)

	def test_seed_markers_are_stable(self):
		supplier = "Công ty Cổ phần Dược Hậu Giang (DHG Pharma)"
		self.assertEqual(
			demo_catalog._purchase_receipt_marker(supplier),
			"PHARMA-SEED-RECEIPT::Công ty Cổ phần Dược Hậu Giang (DHG Pharma)",
		)
		self.assertEqual(
			demo_catalog._purchase_receipt_marker(supplier), demo_catalog._purchase_receipt_marker(supplier)
		)

	def test_coded_markers_are_order_independent_and_top_up_missing_rows(self):
		supplier = "Supplier"
		coded = demo_catalog._purchase_receipt_marker(supplier, ["B-2", "A-1"])
		self.assertEqual(coded, demo_catalog._purchase_receipt_marker(supplier, ["A-1", "B-2"]))
		self.assertTrue(coded.startswith(demo_catalog._purchase_receipt_marker(supplier) + "::"))
		self.assertNotEqual(coded, demo_catalog._purchase_receipt_marker(supplier, ["A-1"]))

		rows = [{"item_code": "A-1"}, {"item_code": "B-2"}, {"item_code": "C-3"}]
		self.assertEqual(
			[row["item_code"] for row in demo_catalog._missing_rows(rows, {"A-1"})],
			["B-2", "C-3"],
		)
		self.assertEqual(demo_catalog._missing_rows(rows, {"A-1", "B-2", "C-3"}), [])

	def test_text_fields_fit_erpnext_limits(self):
		for row in self.items:
			for field in (
				"item_name",
				"pharma_manufacturer_name",
				"pharma_active_ingredient",
				"pharma_strength",
				"pharma_storage_condition",
				"country_of_origin",
			):
				self.assertLessEqual(len(row.get(field) or ""), 140, f"{row['item_code']} {field}")
		long_text = "A" * 50 + " (Cơ sở xuất xưởng: " + "B" * 120 + ")"
		self.assertLessEqual(len(demo_catalog._short_text(long_text)), 140)
		self.assertEqual(demo_catalog._short_text("Ngắn"), "Ngắn")

	def test_sample_prescription_drugs_are_in_catalog(self):
		# Every drug line transcribed from the sample prescription photos
		# (docs/samples/ocr_prescriptions.json) must resolve to a catalog item
		# by active ingredient / name plus strength, so OCR trial runs match.
		def _norm(text):
			text = unicodedata.normalize("NFD", str(text or ""))
			text = "".join(c for c in text if unicodedata.category(c) != "Mn")
			text = text.lower().replace("đ", "d")
			return re.sub(r"[^a-z0-9]+", " ", text).strip()

		required = [
			("cefuroxim", "250"),
			("methylprednisolon", "4mg"),
			("paracetamol", "500mg"),
			("alpha chymotrypsin", "4200"),
			("huyết thanh kháng uốn ván", "1500"),
			("cefalexin", "500mg"),
			("alpha chymotrypsin", "21"),
			("seolocac", "200mg"),
			("độc hoạt tks", ""),
			("đại tần giao", ""),
			("rheumatin", ""),
			("ginkobil", ""),
			("jex", ""),
			("cồn xoa bóp", ""),
			("cetirizine", "10mg"),
			("hightamine", ""),
			("kẽm gluconat", "10mg"),
			("mometason", "0"),
			("euralcin", "450mg"),
			("methac", "16mg"),
			("esonic", "20mg"),
			("exome", ""),
		]
		for fragment, strength in required:
			nf, ns = _norm(fragment), _norm(strength)
			found = []
			for row in self.items:
				hay = _norm(row["item_name"]) + " " + _norm(row.get("pharma_active_ingredient", ""))
				if nf not in hay:
					continue
				if (
					ns
					and ns not in _norm(row.get("pharma_strength", ""))
					and ns not in _norm(row["item_name"])
				):
					continue
				found.append(row["item_code"])
			self.assertTrue(found, f"No catalog item for sample prescription drug: {fragment} {strength}")

	def test_supplier_grouping_covers_every_item(self):
		grouped = demo_catalog._supplier_items(self.items)
		self.assertEqual(sum(len(rows) for rows in grouped.values()), len(self.items))
		for supplier, rows in grouped.items():
			self.assertIn(supplier, ALLOWED_SUPPLIERS)
			self.assertTrue(rows)

	def test_catalog_file_is_valid_utf8_json(self):
		with demo_catalog.DATA_FILE.open(encoding="utf-8") as fh:
			json.load(fh)

	def test_purchase_receipt_lines_keep_batches_and_serials(self):
		lines = demo_catalog._purchase_receipt_lines(self.items, "Kho Cách Ly")
		self.assertTrue(lines)
		by_item = {}
		for line in lines:
			by_item.setdefault(line["item_code"], []).append(line)
			self.assertEqual(line["warehouse"], "Kho Cách Ly")
			self.assertGreater(line["qty"], 0)
			self.assertGreater(line["rate"], 0)

		for row in self.items:
			item_lines = by_item[row["item_code"]]
			if row["tracking"] == "batch":
				self.assertEqual(
					sorted(line["batch_no"] for line in item_lines),
					sorted(batch["batch_no"] for batch in row["batches"]),
				)
				self.assertEqual(sum(line["qty"] for line in item_lines), row["stock_qty"])
			elif row["tracking"] == "serial":
				self.assertEqual(len(item_lines), 1)
				self.assertEqual(item_lines[0]["serial_no"].splitlines(), row["serials"])
				self.assertEqual(item_lines[0]["qty"], len(row["serials"]))
			else:
				self.assertEqual(len(item_lines), 1)
				self.assertEqual(item_lines[0]["qty"], row["stock_qty"])

	def test_transfer_lines_only_move_non_batch_items(self):
		lines = demo_catalog._transfer_lines(self.items, "Kho Cách Ly", "Kho Bán Hàng")
		moved = {line["item_code"] for line in lines}
		for row in self.items:
			if row["tracking"] == "batch":
				self.assertNotIn(row["item_code"], moved)
			else:
				self.assertIn(row["item_code"], moved)
		serial_line = next(line for line in lines if line.get("serial_no"))
		self.assertEqual(serial_line["s_warehouse"], "Kho Cách Ly")
		self.assertEqual(serial_line["t_warehouse"], "Kho Bán Hàng")
		self.assertEqual(serial_line["qty"], len(serial_line["serial_no"].splitlines()))
