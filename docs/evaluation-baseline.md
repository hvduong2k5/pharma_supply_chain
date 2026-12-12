# Baseline đánh giá AI Prescription Scan (AI-R7.1, #69)

> Trạng thái ký baseline: **CHƯA KÝ** — chờ Dược sĩ phụ trách xem xét và ký ở mục cuối tài liệu này trước khi dùng làm cổng regression cho pilot (xem `docs/ai-go-live.md`). Repository không tự ký thay người có thẩm quyền lâm sàng.

## Bộ dữ liệu vàng

- File: `pharma_supply_chain/data/golden_cases.json`, `dataset_version` hiện hành: **2026.1**.
- Toàn bộ là dữ liệu **tổng hợp đã ẩn danh**: mã thuốc tổng hợp `ZZQA-*`, alias bệnh nhân `BN-...`, không chứa tên/SĐT/email thật (có test tự kiểm tra trong `tests/test_ai_evaluation.py`).
- Thành phần (16 case):

  | Category | Số case | Đo cái gì |
  |---|---|---|
  | `extraction` | 3 | Độ chính xác trường trích xuất (tên thuốc, số lượng) + CER của raw OCR, gồm 1 case OCR có lỗi ký tự |
  | `matching` | 5 | Khớp đúng mã, khớp theo mã, No Match đúng, mơ hồ trùng tên → `None`, bóc hậu tố `(ETC)` |
  | `etc_flag` | 2 | Phát hiện thuốc kê đơn (ETC) đúng/sai (recall + false positive) |
  | `inventory` | 3 | FEFO: bỏ qua lô đã giữ chỗ toàn bộ, lô hết hạn, lô `Hold`; chỉ tính tồn khả dụng |
  | `interaction` | 1 | Cặp chống chỉ định mẫu — đo bằng R5 suites (`test_interaction_engine`/`test_finding_workflow`); harness này vẫn báo cáo `unsupported` |
  | `rag` | 2 | Truy vấn trích dẫn nguồn thuốc — đo bằng Knowledge Base thật trong `run_evaluation` (sync/embed/approve fixture Item rồi retrieval top-1) |

- Case `unsupported` được báo cáo rõ trong kết quả chạy và **không** tính pass giả.

## Cách chạy

Không gọi dịch vụ ngoài (Gemini/Internet) ở bất kỳ chế độ nào:

```bash
# Trên site thật: tạo/ép Item tổng hợp ZZQA-*, chạy matcher thật, in báo cáo
bench --site pharma.localhost execute pharma_supply_chain.evaluation.run_evaluation

# Trong CI: tests/test_ai_evaluation.py dùng matcher/FEFO giả xác định
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_ai_evaluation
```

Inventory thật (tồn theo lô trong DB) hiện được đo bằng integration test sẵn có (`TestFindFefoBatch`, `TestPrescriptionScanFlow` trong `tests/test_prescription_ai.py`); harness nhận thêm `fefo_fn` khi muốn đo inventory bằng chính golden case trong một môi trường đã seed kho.

## Ngưỡng regression (chốt cho dataset 2026.1)

Theo ngưỡng đề xuất ở tài liệu thiết kế mục 14.2, thu hẹp về những gì hệ thống hiện có đo được:

| Chỉ số | Ngưỡng | Ghi chú |
|---|---|---|
| Độ chính xác trường trích xuất | ≥ 95% | Tên thuốc (không phân biệt hoa thường) + số lượng từng dòng |
| OCR CER (mean) | ≤ 5% | Case mẫu gồm 1 văn bản có lỗi ký tự |
| Matching precision | ≥ 98% | Sai mã ở bất kỳ case nào cũng làm giảm mạnh vì tập nhỏ |
| Matching recall | ≥ 90% | |
| ETC recall | = 100% | Không được sót thuốc kê đơn trong tập mẫu |
| ETC false positive | = 0 | |
| Inventory exact (FEFO + tồn khả dụng) | = 100% khi có `fefo_fn` | Lệch tồn là lỗi chặn release |

Ngưỡng interaction/RAG: interaction đo ở R5 suites theo ngưỡng của #49; RAG top-1 trong harness này yêu cầu = 100% trên 2 case mẫu (đã có mặt từ #66–#68). Baseline vẫn cần dược sĩ ký lại khi dùng cho pilot.

## Ký baseline

| Mục | Giá trị |
|---|---|
| Dataset version | 2026.1 |
| Dược sĩ phụ trách (họ tên/chữ ký) | _Chưa ký — điền khi duyệt_ |
| Ngày ký | _Chưa ký_ |
| Kết quả lần chạy gần nhất | `run_evaluation` trên site + `test_ai_evaluation` trong CI (pass/fail ghi trong log CI của PR) |
| Quyết định | _Chấp nhận ngưỡng ở trên cho pilot giới hạn_ / _Từ chối (ghi lý do)_ |

Sau khi ký, mọi thay đổi ngưỡng phải sửa cả `THRESHOLDS` trong `pharma_supply_chain/evaluation.py`, tài liệu này và tăng `dataset_version`.
