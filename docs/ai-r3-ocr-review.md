# AI-R3: Intake OCR và human review (#47, #58–#60)

## Workflow và tương thích

- `workflow_state` là trạng thái chi tiết phía server:
  `Pending → Queued → OCR Running → OCR Review → Matching → Safety Review → Ready → Verified → Prescribed → Invoice Draft → Invoiced`.
- `Failed → Queued` cho retry; `Cancelled`/`Rejected` kết thúc phiên. Worker dùng token từng lần chạy; kết quả job cũ không thể ghi vào phiên đã hủy/retry.
- `scan_status` là projection cho luồng hóa đơn/API cũ: Queued/Running = Processing; các bước review = Scanned. Không xóa hay viết lại dữ liệu lịch sử. Các test R1/hóa đơn cũ dùng helper **không whitelist** `_legacy_scan_prescription`; API công khai `scan_prescription` hiện luôn enqueue, kể cả mock.
- Hủy hóa đơn là sự kiện tài chính đáng tin cậy, có audit riêng và đưa workflow về Prescribed/Verified; không tự động mở lại OCR.
- Không được quét lại sau khi đã lưu raw extraction: tạo phiên mới để có ảnh/kết quả gốc độc lập. Retry dành cho lần chạy Failed chưa có extraction.

## Các API POST

Trong `pharma_supply_chain.scan_review`:

| API | Tham số chính | Kiểm soát |
|---|---|---|
| `start_ocr` | name, expected_modified | write permission, consent, private File, kill switch, rate limit, enqueue-after-commit |
| `review_line` | name, expected_modified, row_name, values | Dược sĩ/System Manager; OCR Review; reason bắt buộc |
| `advance_review` | name, expected_modified, target, reason | chuyển trạng thái hợp lệ; quyền review; gate lỗi cứng |

- API review khóa hàng DB và so `modified` để từ chối sửa trên phiên bản cũ. Desk cũng dùng optimistic locking chuẩn của Frappe.
- `verify_prescription_scan` nhận `expected_modified` bắt buộc cho phiên R3; chỉ xác minh sau Ready và không còn lỗi review/matching.
- Metadata, confidence, bbox, token, raw và audit được bảo vệ trong controller (không chỉ bằng `read_only`). Ngữ cảnh ghi nội bộ dùng ContextVar, không tin flags do client gửi.
- `raw_ocr_text` và `ocr_result_json` bất biến sau lần extraction đầu tiên. `review_audit` chỉ được nối thêm bởi server, chứa actor/time/before/after; không được xóa phiên có audit. Đây là kiểm soát ứng dụng, không phải WORM chống quản trị viên DB sửa trực tiếp.

## Pipeline

- JPG/PNG: kiểm tra intake R1, EXIF transpose, RGB và thumbnail tối đa 2400×2400; giới hạn 25 triệu pixel.
- PDF: không chấp nhận mã hóa; tối đa 20 trang, tách mỗi trang thành PDF riêng, lấy text-layer nếu có. Text-layer vẫn là dữ liệu **untrusted**, không phải chỉ dẫn cho model.
- OCR adapter: Gemini nhận từng trang và text-layer, không có danh mục thuốc; prompt có delimiter và quy tắc null/needs_review. Transient HTTP/network retry dùng exponential backoff hiện có. Mock không gọi mạng và luôn gắn nhãn `Mock Fallback`, không giả là OCR ảnh thật.
- Schema boundary kiểm tra object/list, kiểu dữ liệu, quantity hữu hạn/dương, confidence 0..1, bbox chuẩn hóa; tối đa 200 dòng. Giá trị không đọc được giữ `null` trong raw JSON. Cột Float của Frappe có thể biểu diễn null bằng 0 ở bảng chỉnh sửa, **không** tự thay bằng số lượng 1.
- Không tự matching trong worker. Confidence thiếu/thấp hơn 0.70 hoặc trường thiếu cần human review. Unreadable luôn chặn continue; phải có reason, không tự bỏ dòng để đi tiếp.
- Queue lỗi không fallback gọi AI trong HTTP. Job Queued/Running quá 30 phút được cron 10 phút/lần chuyển Failed để retry; cần scheduler được bật. Nếu enqueue-after-commit thất bại sau khi HTTP hoàn tất, cơ chế này khôi phục phiên.

## UI

- Desk và Portal dùng chung `public/js/ocr_review.js`: chọn trang, preview file private, raw OCR/text-layer, confidence từng trường, sửa/xác nhận từng dòng, unreadable + reason, continue/reject/cancel/retry.
- Ảnh có bbox overlay khi adapter cung cấp. PDF dùng trình xem trang gốc của browser và hiển thị tọa độ bbox từng dòng; **chưa có raster crop/overlay chính xác trên PDF**. Nếu adapter không cung cấp bbox, UI hiển thị null, không tự dựng tọa độ giả.
- Lưu lựa chọn Item ở Matching, sau đó sang Safety Review. Ready cần ghi xác nhận rà soát lâm sàng thủ công. Interaction engine vẫn `Not Assessed`; không có cảnh báo **không** có nghĩa là an toàn. R3 không thay thế các task interaction/evidence #49.

## Kiểm thử / vận hành

```bash
bench --site pharma.localhost migrate
bench --site pharma.localhost execute pharma_supply_chain.setup.run_pre_deploy_check
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ocr_review
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ai_r7_security
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_batch_approval_rbac
```

Fixtures image/PDF/multi-page được tạo tổng hợp trong test, không có dữ liệu bệnh nhân thật hay request AI ngoài. Test bao gồm schema, text-layer, giới hạn trang, state transitions, retry/cancel, stale edit, RBAC, immutable raw/audit, unreadable gate và chuỗi human review → verify → Prescription.

Chưa tuyên bố nghiệm thu lâm sàng, độ chính xác OCR thực tế hay latency ≤30s/trang: cần dataset/đơn thực đã được phép sử dụng và dược sĩ nghiệm thu. Full clean-site CI cần pass trước merge; lỗi quyền Prescription trên DB local cũ phải được phân biệt với CI sạch.
