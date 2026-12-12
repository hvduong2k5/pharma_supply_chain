# Kế hoạch gia cố tính năng Quét đơn thuốc AI (Prescription Scan)

> Tài liệu dành cho cả người mới. Đọc mục **1** và **2** để hiểu bối cảnh, mục **4** để biết bắt đầu từ đâu.
> Danh sách issue: [Epic #12](https://github.com/hvduong2k5/pharma_supply_chain/issues/12)

---

## 1. Bối cảnh: tính năng này làm gì?

`Prescription Scan` là phiên quét một **ảnh đơn thuốc**:

```
Ảnh đơn (private)
   → AI đọc chữ (OCR) + gợi ý thuốc trong danh mục ERPNext
   → Server tính tồn kho khả dụng + gợi ý lô FEFO (lô gần hết hạn nhất)
   → Cảnh báo tương tác thuốc + thuốc kê đơn (ETC)
   → Dược sĩ rà soát, tick "Verified by Pharmacist"
   → Tạo Prescription (đơn thuốc) → Tạo Sales Invoice (hóa đơn)
```

Thành phần:

| Lớp | File | Vai trò |
|---|---|---|
| DocType | `pharma_supply_chain/doctype/prescription_scan/` | Lưu phiên quét, trạng thái, kết quả AI |
| DocType con | `pharma_supply_chain/doctype/prescription_scan_item/` | Từng dòng thuốc: tên đọc được, mã Item khớp, tồn, lô gợi ý, cờ ETC |
| API | `api/prescription_ai.py` | Gọi Gemini, matching, FEFO, tạo Prescription/Invoice |
| API portal | `api/portal.py` | Tạo/sửa phiên quét, danh sách phiên quét |
| UI Desk | `public/js/prescription_scan.js` | Nút "Quét đơn AI", "Tạo Đơn thuốc", "Tạo Hóa đơn" |
| UI Portal | `public/js/pharma_portal/views_clinical.js` | Màn hình đầy đủ trong portal |

---

## 2. Hiện trạng đã kiểm chứng (site `pharma.localhost`)

| Hạng mục | Giá trị thực tế |
|---|---|
| `gemini_api_key` | **chưa cấu hình** (site config, common config, env đều không có) |
| Chế độ AI đang chạy | **Mock Fallback** (3 thuốc hardcode) |
| Số phiên quét đã tạo | **0** |
| Danh mục Item gửi cho AI | 6 item |
| Kho bán | `Kho Bán Hàng - PD` |
| FEFO hiện tại | `PARA-500` → 300 viên, lô `BATCH-NEAR` (2026-12-29); `IBU-400` → `BATCH-IBU-01`; `AMOX-500` → `BATCH-AMOX-01`; `OMRON-BP` → 2 cái, không có lô |

Điều này có nghĩa: **mọi buổi demo hiện nay đều đi qua đường Mock**, nên các lỗi liên quan mock (#1) và chế độ hiển thị (#8, #9) ảnh hưởng trực tiếp.

---

## 3. Danh sách vấn đề

| # | Issue | Loại | Độ khó | Ưu tiên |
|---|---|---|---|---|
| 1 | [AI-01 Mock fallback gán sai thuốc](https://github.com/hvduong2k5/pharma_supply_chain/issues/1) | Bug – an toàn dược | Dễ | P1 |
| 2 | [AI-02 Danh mục cắt cứng 200 item](https://github.com/hvduong2k5/pharma_supply_chain/issues/2) | Bug – giới hạn | Trung bình | P1 |
| 3 | [AI-03 ETC chưa bị chặn cứng](https://github.com/hvduong2k5/pharma_supply_chain/issues/3) | Bug – pháp lý | Trung bình | **P0** |
| 4 | [AI-04 Hóa đơn lệch số lượng đơn thuốc](https://github.com/hvduong2k5/pharma_supply_chain/issues/4) | Bug – toàn vẹn | Trung bình | P1 |
| 5 | [AI-05 Chưa hỗ trợ Serial](https://github.com/hvduong2k5/pharma_supply_chain/issues/5) | Thiếu tính năng | TB–khó | P2 |
| 6 | [AI-06 FEFO bỏ qua reserved](https://github.com/hvduong2k5/pharma_supply_chain/issues/6) | Bug – tồn kho | Dễ–TB | P1 |
| 7 | [AI-07 Tự gán khách hàng đầu tiên](https://github.com/hvduong2k5/pharma_supply_chain/issues/7) | Bug – dữ liệu | Dễ | P1 |
| 8 | [AI-08 Gọi Gemini đồng bộ, không retry](https://github.com/hvduong2k5/pharma_supply_chain/issues/8) | Vận hành | Khó | P1 |
| 9 | [AI-09 Thiếu test + tài liệu mâu thuẫn](https://github.com/hvduong2k5/pharma_supply_chain/issues/9) | Chất lượng | Trung bình | **P0** |
| 10 | [AI-10 Trạng thái `Invoiced` sai](https://github.com/hvduong2k5/pharma_supply_chain/issues/10) | Bug – kế toán | Dễ–TB | P1 |
| 11 | [AI-11 Path traversal ảnh đơn thuốc](https://github.com/hvduong2k5/pharma_supply_chain/issues/11) | **Bảo mật** | Trung bình | **P0** |

Mỗi issue có đủ: hiện tượng + bằng chứng `file:dòng`, nguyên nhân, kế hoạch sửa từng bước, tiêu chí hoàn thành, cách kiểm thử, kiến thức nền, ước lượng.

---

## 4. Thứ tự thực hiện

### Phase 0 — Chuẩn bị môi trường (0.5 ngày)

```bash
cd ~/frappe/frappe-bench

# Bật chế độ dev để sửa DocType qua UI + không cache asset
bench --site pharma.localhost set-config developer_mode 1
bench --site pharma.localhost set-config allow_tests true
bench --site pharma.localhost clear-cache
```

Kiểm tra:
```bash
bench --site pharma.localhost execute "frappe.conf.developer_mode"
bench --site pharma.localhost run-tests --app pharma_supply_chain   # phải xanh trước khi sửa
```

### Phase 1 — An toàn & bảo mật (P0)

1. **#11 Path traversal** — chặn ngay, không phụ thuộc issue khác.
2. **#3 ETC gate** — thay đổi hành vi nghiệp vụ, cần cấu hình bật/tắt.
3. **#9 Khung test** — tạo `tests/test_prescription_ai.py` với patch `_call_gemini_vision`.

### Phase 2 — Toàn vẹn dữ liệu

`#1` → `#7` → `#4` → `#10`

### Phase 3 — Tồn kho đúng nghiệp vụ

`#6` → `#2`

### Phase 4 — Vận hành

`#8` → `#5`

### Phase 5 — Dọn dẹp

- Cập nhật `docs/architecture/decisions.md` (bỏ câu "OCR/LLM out of scope").
- Cập nhật `docs/demo-script-10min.md` (lệnh `bench set-config`, không dùng `docker exec`).
- Ghi CHANGELOG/release note, đặc biệt cảnh báo #3 làm thay đổi hành vi bán ETC.

---

## 5. Quy trình làm một issue (dành cho người mới)

1. **Đọc issue** — chọn issue có nhãn `good first issue` nếu là lần đầu.
2. **Tạo nhánh**:
   ```bash
   cd ~/frappe/frappe-bench/apps/pharma_supply_chain
   git checkout -b fix/ai-11-path-traversal
   ```
3. **Đọc code liên quan** — mỗi issue có mục "File liên quan" với số dòng.
4. **Viết test trước** (nếu có thể) → chạy cho fail → sửa code → chạy cho pass.
5. **Chạy toàn bộ test app**:
   ```bash
   bench --site pharma.localhost run-tests --app pharma_supply_chain
   ```
6. **Thử tay trên portal** `http://pharma.localhost:8000/pharma` với `duocsi@pharma.local` / `Pharma@123`.
7. **Commit** theo Conventional Commits:
   ```
   fix(ai): block path traversal in prescription image (#11)
   ```
8. **Mở PR**, mô tả ngắn gọn + `Fixes #11`, kèm ảnh/log chứng minh.

### Quy ước code

- Python: tab thụt lề (theo chuẩn Frappe), dùng `frappe._()` cho mọi chuỗi hiển thị.
- JS: theo style hiện có trong `public/js/pharma_portal/`.
- Không sửa file trong `apps/erpnext` hay `apps/frappe`.
- Thêm field vào doctype chuẩn → dùng `setup.py` + `create_custom_fields`, không sửa tay.

### Lệnh hay dùng

```bash
# sau khi sửa JSON doctype
bench --site pharma.localhost migrate
bench --site pharma.localhost clear-cache

# chạy 1 file test
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai

# xem log lỗi AI
grep "Gemini Prescription Scan Fallback" -r sites/pharma.localhost/logs/ | tail
```

---

## 6. Kiến thức nền tối thiểu

| Khái niệm | Giải thích ngắn |
|---|---|
| `Batch` / lô | Nhóm thuốc cùng một lần sản xuất, có hạn dùng chung |
| `Serial No` | Định danh từng đơn vị (mỗi máy đo huyết áp 1 số) |
| FEFO | First Expired, First Out — bán lô gần hết hạn trước |
| ETC | Prescription-only — thuốc kê đơn, phải có đơn |
| `docstatus` | 0 = nháp, 1 = đã submit, 2 = đã hủy. Chỉ 1 mới trừ kho |
| `frappe.throw` vs `msgprint` | `throw` chặn + rollback; `msgprint` chỉ hiện thông báo |
| `frappe.whitelist()` | Cho phép gọi từ client; **không** validate dữ liệu đầu vào |
| `Serial and Batch Bundle` | Cách ERPNext 16 lưu batch/serial của một dòng chứng từ |
| `frappe.enqueue` | Đẩy việc nặng sang worker chạy nền |
| `get_batch_qty(..., ignore_reserved_stock=...)` | `False` = trừ hàng đã giữ chỗ (tồn khả dụng) |

---

## 7. Rủi ro & lưu ý

| Rủi ro | Giảm thiểu |
|---|---|
| Sửa ETC gate làm site đang bán ETC bị chặn | Đưa sau cờ cấu hình `enforce_etc_prescription`, mặc định `1` nhưng ghi release note rõ |
| Sửa JSON doctype quên `migrate` | Luôn chạy `migrate` + `clear-cache`, kiểm tra bằng `frappe.get_meta` |
| Test gọi Gemini thật gây tốn tiền | Bắt buộc patch `_call_gemini_vision` trong test |
| `DocumentLockedError` khi chạy test/seed | Xoá `sites/pharma.localhost/locks/*.lock` (hết hạn sau 3h) |
| Sửa nhiều issue trong 1 PR | Mỗi PR 1 issue, dễ review và dễ revert |
| Demo bị gián đoạn khi AI lỗi | Phase 1–2 xong mới đổi hành vi mock; giữ Mock là lựa chọn **tường minh** |

---

## 8. Checklist tổng

- [ ] Phase 0: bật `developer_mode`, `allow_tests`, test nền xanh
- [ ] #11 Path traversal
- [ ] #3 ETC gate
- [ ] #9 Khung test + sửa tài liệu kiến trúc
- [ ] #1 Mock không gán bừa
- [ ] #7 Khách hàng mặc định
- [ ] #4 Đồng bộ số lượng đơn thuốc ↔ hóa đơn
- [ ] #10 Trạng thái `Invoice Draft` / `Invoiced`
- [ ] #6 Reserved stock
- [ ] #2 Catalog không giới hạn 200
- [ ] #8 Background job + rate limit + retry
- [ ] #5 Serial support
- [ ] Cập nhật `docs/demo-script-10min.md`, `docs/architecture/decisions.md`
- [ ] Chạy lại toàn bộ test + demo thử 1 vòng
