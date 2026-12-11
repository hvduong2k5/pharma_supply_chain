# Pilot, phát hành & rollback AI Prescription Scan (AI-R7.3, #71)

Tài liệu vận hành cho đợt pilot giới hạn của tính năng quét đơn AI. Phần đo lường/đánh giá xem `docs/evaluation-baseline.md` (#69); dashboard và kiểm thử bảo mật nằm ở `tests/test_ai_r7_security.py` (#70).

## 1. Cổng go-live (đối chiếu Epic #44)

| Cổng an toàn | Trạng thái hiện tại | Bằng chứng |
|---|---|---|
| Không tự đổi thuốc / tự duyệt / tự xuất kho | Đạt | Mock/Gemini chỉ trả dòng thô; khớp mã chạy phía server; mọi hóa đơn từ scan đều qua xác minh dược sĩ |
| Không kết luận "an toàn" chỉ vì không thấy tương tác | Đạt một phần | Giao diện ghi rõ cảnh báo AI; chưa có interaction engine bằng rule (#49) nên **pilot không được dựa vào cảnh báo tương tác tự sinh** để quyết định lâm sàng |
| Không khuyến cáo nếu chưa xác định chính xác thuốc | Đạt | Dòng không khớp bị chặn ở bước tạo hóa đơn (fail-closed), dược sĩ chọn tay |
| Mọi cảnh báo nặng có nguồn + người xác nhận | **Chưa đạt** | Cần evidence-backed rules (#49/#57) — điều kiện tiên quyết trước khi mở rộng ngoài pilot |
| Dữ liệu tương tác đã thẩm định, có version | **Chưa đạt** | Cùng #49; pilot giới hạn trong phạm vi đã nêu ở trên |
| Đơn ETC hợp lệ đã xác minh mới bán được | Đạt | ETC gate phía server trên mọi kênh bán |
| Consent + retention cho ảnh đơn | **Chưa đạt hoàn toàn** | Ảnh lưu private; consent gửi ảnh ra Gemini thuộc #53. Pilot chỉ bật Gemini Live ở site đã có quy trình consent bằng giấy/quy trình tương đương, còn lại dùng Mock/nhập tay |
| Migration CI trên DB sạch | Đạt | Pre-deploy gate #52: `scripts/pre_deploy_check.sh`, CI migrate + clear-cache trước integration tests |

**Kết luận pilot:** chỉ mở pilot giới hạn (một site, người dùng đã huấn luyện, có dược sĩ phụ trách trực) khi các cổng "Chưa đạt" được chấp nhận bằng văn bản trong biên bản pilot — không mở bán rộng.

## 2. Feature flag

- `Pharmacy Settings.enable_ai_scan` (mặc định 1): tắt (0) sẽ chặn mọi lần quét mới (`scan_prescription` ném lỗi rõ ràng), luồng nhập tay của dược sĩ và toàn bộ POS/Hóa đơn thông thường **không bị ảnh hưởng**.
- Bật/tắt qua Desk (Pharmacy Settings) hoặc API portal `save_pharmacy_settings(..., enable_ai_scan=0)`.
- Đây là công tắc dừng khẩn cấp cấp 1 trong rollback (mục 5).

## 3. Chủ sở hữu (điền tên trước pilot)

| Vai trò | Họ tên | Trách nhiệm |
|---|---|---|
| Owner vận hành / release | _Điền trước pilot_ (mặc định vai trò: Pharma Manager) | Chạy checklist mục 4, quyết định rollback |
| Owner lâm sàng | _Điền trước pilot_ (mặc định vai trò: Dược sĩ phụ trách) | Ký baseline #69, xử lý sự cố nội dung đơn thuốc |
| Owner kỹ thuật | _Điền trước pilot_ (mặc định vai trò: System Manager) | Metric/alert mục 6, backup/restore |

## 4. Checklist phát hành

```bash
# 1) Sao lưu trước khi đổi máy thật
bench --site pharma.localhost backup --with-files --compress

# 2) Pre-deploy gate: migrate + clear-cache + kiểm tra schema
cd apps/pharma_supply_chain
./scripts/pre_deploy_check.sh pharma.localhost

# 3) Kiểm thử liên quan AI trên đúng site đó
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_prescription_ai
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ai_evaluation
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ai_r7_security

# 4) Golden evaluation (không gọi AI ngoài)
bench --site pharma.localhost execute pharma_supply_chain.evaluation.run_evaluation
```

- Chỉ phát hành khi cả 4 bước trên xanh và CI của PR tương ứng xanh.
- Sau phát hành: quét thử 1 đơn mock trên site thật, xác nhận trạng thái `Scanned`, ảnh vẫn ở private files, log không chứa nội dung đơn (mục 6).

## 5. Rollback runbook

Theo thứ tự tăng dần mức ảnh hưởng — dừng ở cấp vừa đủ:

1. **Tắt tính năng (nhanh nhất):** đặt `enable_ai_scan = 0` trong Pharmacy Settings. Dược sĩ quay lại nhập tay; không cần deploy/migrate.
2. **Hạ code:** revert commit/PR của đợt phát hành, rồi chạy lại pre-deploy gate:
   ```bash
   ./scripts/pre_deploy_check.sh pharma.localhost
   bench --site pharma.localhost clear-cache
   ```
   Trường/mục dữ liệu mới thêm (ví dụ `ai_latency_ms`) giữ nguyên trong DB là vô hại; không xóa cột bằng tay.
3. **Khôi phục dữ liệu:** chỉ khi migrate làm hỏng dữ liệu nghiệp vụ — restore bản backup ở mục 4:
   ```bash
   bench --site pharma.localhost restore <database.sql.gz> --with-private-files <private-files.tar.gz>
   ```
   rồi chạy lại bước 2 và kiểm tra lại mục 4 trước khi mở lại tính năng.

Sau rollback cấp 2–3, ghi lại nguyên nhân vào biên bản pilot và chỉ mở lại khi test liên quan đã xanh trên site khôi phục.

## 6. Vận hành & lưu trữ

- **Dashboard tối thiểu:** gọi API `pharma_supply_chain.api.ai_metrics.get_ai_scan_metrics(days=30)` (quyền đọc Prescription Scan) — trả tổng phiên, theo trạng thái/ai_mode, tỉ lệ lỗi, độ trễ trung bình (`ai_latency_ms`), chi phí Gemini ước tính (số lượt Gemini × `gemini_cost_per_scan_usd` cấu hình ở site config/env, mặc định 0 = chưa cấu hình), số đã xác minh, số bản nháp hóa đơn và proxy "sửa sau xác minh". Payload **không chứa** tên bệnh nhân, ảnh, OCR hay nội dung lỗi.
  - Proxy `edited_after_verify_count` là cận trên (kể cả lần lưu hệ thống sau xác minh); tín hiệu override chính xác cần review log ở #47.
  - Chưa có hệ thống alert tự động: trong pilot, owner vận hành xem số liệu này hằng ngày; `failure_rate` tăng đột biến là tín hiệu cân nhắc dùng kill switch ở mục 5.1.
- **Log:** log ứng dụng/log_error không được chứa nội dung đơn, ảnh hay API key (đã có test prompt/meter; lỗi Gemini chỉ lưu thông điệp lỗi tối đa 1000 ký tự ở field lỗi của phiên quét).
- **Retention:** chính sách tạm theo thiết kế: giữ ảnh/kết quả **365 ngày** (thời hạn chính thức cần phê duyệt khi pilot) — quy trình review định kỳ hằng tháng bởi System Manager: liệt kê phiên quá hạn, xóa file ảnh trong private files, **giữ lại metadata của phiên quét** để truy vết. Không tự xóa hàng loạt bằng truy vấn trực tiếp.
- **Huấn luyện:** dược sĩ/thủ kho dùng thử trên dữ liệu tổng hợp (`ZZQA-*`/mock) gồm: quét mock, xử lý dòng không khớp, xác minh, tạo hóa đơn nháp, tắt kill switch. Chỉ người đã hoàn thành mới được cấp quyền quét trên đơn thật trong pilot.

## 7. Điều kiện dừng pilot

Dừng pilot và họp nghiệm thu (không mở rộng) nếu xảy ra bất kỳ điều nào: sai mã thuốc được tự động gán mà dược sĩ không phát hiện ở khâu xác minh; rò rỉ ảnh/nội dung đơn ra log hoặc ra ngoài site; tỉ lệ phiên `Failed` tăng bất thường không rõ nguyên nhân; phát hiện bán ETC khi chưa có đơn đã xác minh.
