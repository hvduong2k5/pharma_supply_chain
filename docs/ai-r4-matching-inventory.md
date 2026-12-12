# AI-R4: Matching thuốc, tồn kho theo lô và Serial (#48, #61, #62)

## #61 — Deterministic matching engine

`match_drug(term)` trong `pharma_supply_chain/api/prescription_ai.py` đánh giá theo thứ tự tier, chỉ tự khớp khi đúng một item đạt tier mạnh:

1. **Exact item_code** (sellable) — từ chối nếu term chỉ là tên hoạt chất mà không có strength/form.
2. **Exact barcode** — tra `Item Barcode.barcode` (ERPNext core).
3. **Exact-normalized item_name** — chuẩn hóa không phân biệt hoa/thường/dấu câu; vẫn yêu cầu sufficient strength/form và không xung đột strength (#73).
4. **Ingredient + strength + form** — cụm hoạt chất tách khỏi term phải khớp `pharma_active_ingredient` của item, strength giao nhau, form giao nhau. Synonym đi qua `clinical_data.resolve_ingredient(approved_only=True)` (R2/#55): chỉ ingredient đã Approved mới được dùng; synonym mơ hồ/không duyệt thì không auto-match.
5. **Fuzzy** — `SequenceMatcher` trên tên chuẩn hóa ≥ 0.92, đủ margin ≥ 0.03 so với ứng viên thứ hai, đủ strength/form identity và không xung đột strength.

Kết quả: `status` Exact/Multiple/No Match, `matched_item`, `score`, `via`, `reason`, và `candidates[]` (item_code/item_name/ingredient/strength/form/is_prescription_drug/**score/match_via/reasons**). Multiple khi có ≥2 item cùng tier mạnh hoặc ứng viên đầu sát nhau; No Match khi không đạt ngưỡng — không bao giờ fallback item đầu tiên. `_match_unique` chỉ trả row khi Exact; `_find_match_candidates`/`get_match_candidates` trả candidates đã chấm điểm; API mới `get_match_result(term)` trả toàn bộ kết quả.

Chạy ở cả hai đường quét: `_run_scan` (legacy) và bước Matching của R3 (`scan_review.advance_review`). Row lưu thêm `match_status` (Exact/Multiple/No Match/Manual), `match_score`, `match_reason`. Chọn tay ở Matching (portal) ghi `Manual`/100. Mã do extraction đưa ra chỉ được tin sau khi validate qua catalog và cũng ghi `Manual`.

Giới hạn: item dùng trường phẳng `pharma_active_ingredient/pharma_strength/pharma_dosage_form` của site; mapping child `Pharma Item Ingredient` đã duyệt hiện chỉ dùng cho snapshot lâm sàng, chưa dùng làm nguồn matching. Fuzzy so trên tên item đã chuẩn hóa, không dùng embedding.

## #62 — Inventory Availability API

`pharma_supply_chain.inventory_availability.get_item_availability(item_code, warehouse=None)` (quyền đọc Item; warehouse mặc định từ Pharmacy Settings):

- Trả `physical_qty`, `reserved_qty` (physical − available), `available_qty` (chỉ tính lô sellable), `has_batch_no`, `has_serial_no`.
- `batches[]`: từng lô với physical/reserved/available tại kho, expiry, quality status, `sellable`, `blocked_reasons` (hết hạn, Hold/Quarantine/Recalled/chưa Released, disabled, restricted warehouse, fully reserved/out of stock) và `fefo_rank` cho lô bán được.
- `fefo_batch/fefo_expiry`: FEFO hiện thời (lô Released, chưa hết hạn, còn available, hạn sớm nhất; không hạn xếp cuối).
- Item không quản lý lô: lấy Bin `actual_qty − reserved_qty`.
- Item quản lý Serial: `serial_available_count` + danh sách tối đa 100 serial Active tại kho.
- `alternatives[]`: item cùng hoạt chất, gắn `reference_only: true` — chỉ tham khảo, không bao giờ tự thay thế thuốc đã khớp.

**Revalidate khi lập hóa đơn:** batch gợi ý lúc quét chỉ là snapshot. `create_sales_invoice_from_scan` qua `_attach_batch_and_serial` luôn tính lại FEFO hiện thời cho item lô thường; item Serial dùng lô thực của các serial đã validate Active (mọi serial phải cùng một lô). Không còn tồn khả dụng thì không pin lô cũ — ERPNext chặn theo validation tồn kho khi submit như trước.

## Nghiệm thu tự động

`tests/test_ai_r4_matching_inventory.py`: exact code/barcode/exact-normalized, ambiguity → Multiple, strength conflict bị chặn nhưng vẫn hiển thị kèm lý do, synonym tier (unit + integration với ingredient Approved trên DB thật), fuzzy ngưỡng/margin, catalog lớn vẫn bị giới hạn số candidate; reserved/expired/Hold/Quarantine/Recalled/restricted warehouse/fully-reserved, non-batch Bin, serial count, alternatives reference-only; invoice dùng FEFO tươi và lô của serial.

Lệnh cục bộ:

```bash
bench --site pharma.localhost migrate
bench --site pharma.localhost execute pharma_supply_chain.setup.run_pre_deploy_check
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ai_r4_matching_inventory
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ocr_review
```

Chưa tuyên bố độ chính xác matching trên danh mục thật 54k item ngoài các fixture tổng hợp; ngưỡng fuzzy 0.92 là chốt kỹ thuật hiện tại, cần rà soát lại khi có dữ liệu đơn thật được phép sử dụng.
