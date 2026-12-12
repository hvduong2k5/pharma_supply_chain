# Thiết kế đầy đủ: AI Prescription Assistant (OCR + LLM + tương tác thuốc + tồn kho + RAG)

> DocType mục tiêu: `pharma_supply_chain` trên nền Frappe/ERPNext v16.
> Tài liệu liên quan: `docs/plans/ai-prescription-hardening-plan.md` (11 issue #1–#11, epic #12); dữ liệu danh mục `ds-thuoc.xlsx`; spec liên thông `api-lien-thong-quoc-gia.openapi.yaml`.
> Trạng thái: **thiết kế đề xuất** — chưa phải mô tả code đã có.
> Cập nhật 2026-12-10: Knowledge Base cho RAG ưu tiên **đồng bộ từ dữ liệu thuốc của site hiện tại** (`Item` + hoạt chất/hàm lượng/dạng bào chế); tài liệu dược tải lên chỉ là nguồn bổ sung.

---

## Mục lục

1. [Mục tiêu và phạm vi](#1-mục-tiêu-và-phạm-vi)
2. [Nguyên tắc thiết kế](#2-nguyên-tắc-thiết-kế)
3. [Các bên liên quan](#3-các-bên-liên-quan)
4. [Luồng tổng thể](#4-luồng-tổng-thể)
5. [Trạng thái và vòng đời](#5-trạng-thái-và-vòng-đời)
6. [Màn hình và section](#6-màn-hình-và-section)
7. [Nghiệp vụ chi tiết theo module](#7-nghiệp-vụ-chi-tiết-theo-module)
8. [DocType](#8-doctype)
9. [API](#9-api)
10. [Phân quyền](#10-phân-quyền)
11. [Dữ liệu và Vector Database](#11-dữ-liệu-và-vector-database)
12. [Xử lý lỗi và ngoại lệ](#12-xử-lý-lỗi-và-ngoại-lệ)
13. [Yêu cầu phi chức năng](#13-yêu-cầu-phi-chức-năng)
14. [Nghiệm thu và kiểm thử](#14-nghiệm-thu-và-kiểm-thử)
15. [Lộ trình triển khai](#15-lộ-trình-triển-khai)
16. [Quyết định đã chốt và câu hỏi mở](#16-quyết-định-đã-chốt-và-câu-hỏi-mở)

---

## 1. Mục tiêu và phạm vi

Xây dựng tính năng **AI hỗ trợ kiểm tra đơn thuốc** cho nhân viên bán hàng và dược sĩ:

```
Ảnh/PDF đơn thuốc
  → OCR + trích xuất có cấu trúc
  → Đối chiếu thuốc với danh mục ERPNext
  → Kiểm tra tồn kho thực tế theo lô
  → Kiểm tra tương tác thuốc bằng dữ liệu chuyên môn có cấu trúc
  → (tùy chọn) RAG tra Knowledge Base: dữ liệu thuốc của site + tài liệu dược đã thẩm định
  → LLM tổng hợp giải thích CÓ DẪN NGUỒN
  → Dược sĩ rà soát và quyết định
```

### Trong phạm vi

- OCR đơn in, đơn viết tay, ảnh điện thoại, PDF nhiều trang.
- Trích xuất: ngày kê, bệnh nhân, từng dòng thuốc (tên, hàm lượng, dạng bào chế, liều, tần suất, thời gian, số lượng).
- Đối chiếu thuốc với `Item`, cảnh báo khi nhiều ứng viên hoặc không khớp.
- Kiểm tra tồn kho khả dụng theo kho bán, từng lô, hạn dùng, trạng thái chất lượng, thu hồi, hàng đã giữ.
- Kiểm tra tương tác hoạt chất–hoạt chất từ bộ quy tắc có cấu trúc.
- Cổng thuốc kê đơn (ETC) và xác nhận của dược sĩ.
- Lưu vết kiểm toán, báo cáo độ chính xác của AI.
- Lớp RAG tùy chọn cho giải thích; **Knowledge Base lấy từ dữ liệu thuốc của site hiện tại** (`Item`, hoạt chất, hàm lượng, dạng bào chế…) là nguồn mặc định, tài liệu dược đã thẩm định là nguồn bổ sung.

### Ngoài phạm vi

- AI tự phê duyệt đơn, tự thay thuốc, tự xuất kho.
- Chẩn đoán bệnh, kê đơn thay bác sĩ.
- Tính liều theo cân nặng/thận (chỉ cảnh báo nếu có dữ liệu, giai đoạn sau).
- Kê đơn điện tử liên thông cổng đơn thuốc quốc gia (có thể tích hợp sau).

---

## 2. Nguyên tắc thiết kế

| # | Nguyên tắc | Hệ quả |
|---|---|---|
| 1 | **AI gợi ý, người có chuyên môn quyết định** | Không có nút "AI tự duyệt". Mọi chuyển trạng thái quan trọng cần người thật |
| 2 | **Quyết định lâm sàng tất định** | Tương tác thuốc kiểm tra bằng quy tắc có cấu trúc, không hỏi LLM |
| 3 | **Tồn kho là sự thật duy nhất từ ERPNext** | LLM không bao giờ tự tính hay đọc SQL tồn kho |
| 4 | **LLM chỉ trích xuất và diễn giải** | Không tự tạo kết luận dược lý khi thiếu bằng chứng |
| 5 | **Mọi cảnh báo phải truy được nguồn** | Finding gắn Evidence + version dữ liệu |
| 6 | **Không chắc chắn thì hỏi người** | Trường confidence thấp phải review, không đoán |
| 7 | **Không có quy tắc ≠ an toàn** | UI luôn hiển thị phạm vi dữ liệu tương tác |
| 8 | **Dữ liệu bệnh nhân là dữ liệu nhạy cảm** | Hạn chế gửi ảnh ra dịch vụ ngoài; có consent, retention, che log |
| 9 | **Tái lập được** | Lưu model, prompt version, ngưỡng, version dữ liệu tương tác |

### Phân chia trách nhiệm

| Thành phần | Trách nhiệm |
|---|---|
| OCR | Đọc chữ và bố cục |
| Extraction (LLM) | Chuẩn hóa thành JSON theo schema |
| Drug Matching | Xác định chính xác `Item` |
| Interaction Engine | Kết luận tương tác theo quy tắc |
| ERPNext | Tồn kho, lô, hạn dùng, thu hồi |
| Vector DB | Index Knowledge Base (dữ liệu thuốc của site + tài liệu đã thẩm định) phục vụ giải thích (RAG) |
| LLM Agent | Tổng hợp, giải thích, trình bày |
| Dược sĩ | Quyết định nghiệp vụ |

---

## 3. Các bên liên quan

| Bên | Vai trò | Quan tâm chính |
|---|---|---|
| **Nhân viên bán hàng** | Tải đơn, sửa OCR, khởi tạo | Nhanh, ít nhập tay, thấy rõ trường nào sai |
| **Dược sĩ** | Xác minh, xử lý cảnh báo, duyệt | Cảnh báo có bằng chứng, không bỏ sót, không quá tải |
| **Quản lý nhà thuốc** | Cấu hình, báo cáo, tuân thủ | Audit, tỷ lệ AI sai, chi phí, GPP |
| **Thủ kho** | Tồn kho, lô, thay lô | Số khả dụng đúng, lô FEFO, trạng thái lô |
| **Người phụ trách chuyên môn** | Thẩm định quy tắc tương tác | Rule đúng nguồn, có phiên bản, có người ký |
| **Bệnh nhân/khách** | Người được phục vụ | Được giải thích đơn, quyền riêng tư |
| **Kỹ sư AI/Dev** | Bảo trì, đánh giá mô hình | Log, metric, test, tái lập |
| **Cơ quan quản lý (Sở Y tế)** | Giám sát GPP/GDP | Lưu vết, đúng thẩm quyền, thu hồi |

---

## 4. Luồng tổng thể

```
[1] Nhân viên tạo phiên quét (Upload)
        │  ảnh/PDF + bệnh nhân + khách + consent
        ▼
[2] OCR Job (background queue)
        │  tiền xử lý → phân loại đơn → OCR → layout → confidence
        ▼
[3] LLM Extraction (structured output + schema validation)
        │  JSON: ngày, bệnh nhân, items thô
        ▼
[4] OCR Review (người sửa) ──────────────┐
        │  confidence thấp, trường thiếu  │
        ▼                                │
[5] Drug Matching (tất định)              │
        │  Exact / Multiple / No Match   │
        ▼                                │
[6] Inventory Checker (ERPNext) ──────────┤
        │  khả dụng theo lô, FEFO,       │
        │  cách ly, thu hồi, giữ chỗ     │
        ▼                                │
[7] Interaction Engine (tất định)         │
        │  mọi cặp hoạt chất, severity   │
        ▼                                │
[8] RAG (tùy chọn)                        │
        │  tài liệu dược đã thẩm định    │
        ▼                                │
[9] LLM Agent tổng hợp                   │
        │  giải thích + trích dẫn,       │
        │  KHÔNG tạo kết luận mới        │
        ▼                                │
[10] Dược sĩ Review & Acknowledge ────────┘
        │  xử lý từng cảnh báo, lý do
        ▼
[11] Verify → Tạo Prescription (ETC gate)
        ▼
[12] Tạo Sales Invoice Draft (lô/serial, số lượng khớp)
        ▼
[13] Audit log, báo cáo, đánh giá AI
```

Điểm quay lại: từ [10] có thể về [4] (sửa OCR), [5] (chọn thuốc khác), hoặc từ chối đơn.

---

## 5. Trạng thái và vòng đời

### 5.1 Prescription Scan

```
Pending
  → Queued → OCR Running → OCR Review
  → Matching → Safety Review → Ready
  → Verified → Prescribed → Invoice Draft → Invoiced
Bất kỳ bước nào: → Failed (retry được) | Rejected | Cancelled
```

| Trạng thái | Ý nghĩa | Ai chuyển được |
|---|---|---|
| `Pending` | Mới tạo, chưa chạy | Sales, Pharmacist |
| `Queued` | Đã đưa vào hàng đợi | Hệ thống |
| `OCR Running` | Đang OCR/extract | Hệ thống |
| `OCR Review` | Cần người sửa trích xuất | Hệ thống |
| `Matching` | Đang đối chiếu thuốc | Hệ thống |
| `Safety Review` | Có cảnh báo cần xử lý | Hệ thống |
| `Ready` | Đủ điều kiện xác minh | Hệ thống |
| `Verified` | Dược sĩ đã xác nhận | Pharmacist |
| `Prescribed` | Đã tạo `Prescription` | Pharmacist |
| `Invoice Draft` | Đã tạo `Sales Invoice` nháp | Pharmacist/Sales |
| `Invoiced` | Hóa đơn đã submit | Sales |
| `Rejected` | Dược sĩ từ chối | Pharmacist |
| `Failed` | OCR/LLM lỗi | Hệ thống (retry) |

### 5.2 Finding

```
Open → Acknowledged → Resolved
     ↘ Escalated → Resolved
```

### 5.3 Quy tắc tương tác

```
Draft → Under Review → Approved → Retired
                     ↘ Rejected
```

### 5.4 Tài liệu tri thức (RAG)

```
Draft → Approved → Retired
      ↘ Rejected
```

Áp dụng cho tài liệu tải lên thủ công. Với KB sinh tự động từ dữ liệu thuốc của site:

```
Item tạo/sửa → Pending Sync → Synced (Embedded)
Item disable/xóa → Stale → Retired (xóa vector)
```

---

## 6. Màn hình và section

Giao diện chính nằm trong portal `/pharma` (`public/js/pharma_portal/`), màn hình quản trị nằm trong Desk.

### 6.1 SCR-SCAN-001: Prescription Upload

| Section | Thành phần | Hành động |
|---|---|---|
| **1.1 Thông tin đơn** | Bệnh nhân*, số điện thoại, khách hàng (Link Customer), ngày kê, bác sĩ/cơ sở kê, loại đơn (in/viết tay/PDF) | Validate bắt buộc |
| **1.2 Consent & riêng tư** | Checkbox đồng ý xử lý ảnh đơn, ghi chú chính sách | Bắt buộc trước khi upload |
| **1.3 Vùng tải file** | Drag & drop, chụp ảnh, preview, giới hạn JPG/PNG/PDF ≤ 10MB, nhiều trang | Thêm/xóa trang |
| **1.4 Hướng dẫn chất lượng ảnh** | Checklist: đủ sáng, không mờ, thấy đủ chữ, không bóng | — |
| **1.5 Trạng thái xử lý** | Timeline: Queued → Preprocess → OCR → Extract → Ready; nút Retry/Cancel | Retry khi Failed |
| **1.6 Phiên gần đây** | Danh sách 20–40 phiên: mã, bệnh nhân, trạng thái, AI mode, người tạo, ngày | Mở phiên |

**Quy tắc:** không cho tạo phiên nếu thiếu bệnh nhân hoặc consent; file quá lớn/không đúng loại bị chặn ngay ở client và server.

### 6.2 SCR-OCR-001: OCR Review

| Section | Thành phần | Hành động |
|---|---|---|
| **2.1 Trình xem ảnh** | Zoom, xoay, chuyển trang, overlay bounding box, highlight dòng tương ứng field đang chọn | Click dòng ↔ click field |
| **2.2 Form trích xuất** | Ngày, bệnh nhân; bảng item: tên thô, hàm lượng, dạng bào chế, liều, tần suất, thời gian, số lượng | Sửa từng ô |
| **2.3 Confidence** | Badge Cao/Vừa/Thấp theo trường; filter "chỉ hiện trường thấp" | Click để nhảy tới ảnh |
| **2.4 Raw OCR text** | Panel thu gọn, có thể sửa làm fallback, hiển thị engine | So sánh |
| **2.5 Danh sách phải xử lý** | Trường thiếu, không đọc rõ, số lượng = 0, ngày không hợp lệ | Chặn nút Continue nếu còn lỗi cứng |
| **2.6 Ghi chú** | Ghi chú review, lý do nếu đánh dấu "không đọc được" | Lưu vết |

**Quy tắc:** mỗi item phải có tên thuốc; nếu không đọc được phải đánh dấu `unreadable` + lý do, **không được** để LLM tự đoán.

### 6.3 SCR-MATCH-001: Drug Recognition

| Section | Thành phần | Hành động |
|---|---|---|
| **3.1 Bảng đối chiếu** | Tên thô → Item khớp, hoạt chất, hàm lượng, dạng bào chế; trạng thái Exact/Multiple/No Match; confidence | Xác nhận từng dòng |
| **3.2 Ứng viên** | Danh sách Item ứng viên kèm hoạt chất, hàm lượng, tồn, giá; ô tìm kiếm | Chọn ứng viên |
| **3.3 Hàng đợi chưa khớp** | Item cần tạo mới hoặc đánh dấu bỏ qua | Tạo Item nháp (nếu có quyền), Skip có lý do |
| **3.4 Tổng kết** | X chính xác, Y cần chọn, Z chưa khớp | Chặn Continue nếu còn Z > 0 |

**Quy tắc:** tuyệt đối không tự gán item đầu tiên của catalog; nếu Multiple thì bắt buộc người chọn.

### 6.4 SCR-STOCK-001: Inventory Availability

| Section | Thành phần | Hành động |
|---|---|---|
| **4.1 Tóm tắt theo thuốc** | SL kê, tồn vật lý, đã giữ, khả dụng sau giữ, số lô bán được, số lô cách ly/hết hạn/thu hồi | Làm mới |
| **4.2 Chi tiết lô** | Bảng: lô, hạn dùng, kho, SL khả dụng, trạng thái chất lượng, số ngày còn, FEFO gợi ý | Chọn lô thủ công (lưu lý do) |
| **4.3 Thiếu hàng & thay thế** | SL thiếu; thuốc cùng hoạt chất/hàm lượng còn hàng — **chỉ gợi ý tham khảo**, không tự đổi | Xem, không tự áp dụng |
| **4.4 Bộ lọc kho** | Kho bán (từ `Pharmacy Settings`), hiện read-only với người không phải quản lý | — |

**Quy tắc:** số khả dụng lấy từ ERPNext với `ignore_reserved_stock=False`; loại hết hạn, không `Released`, thu hồi, kho không được bán.

### 6.5 SCR-SAFETY-001: Interaction & Safety Review

| Section | Thành phần | Hành động |
|---|---|---|
| **5.1 Danh sách tương tác** | Cặp hoạt chất, mức độ (Chống chỉ định/Nặng/Trung bình/Nhẹ), hậu quả, khuyến cáo, nguồn + phiên bản | Xem bằng chứng |
| **5.2 Bối cảnh bệnh nhân** | Tuổi, thai, suy gan/thận, dị ứng, thuốc đang dùng (nếu nhập) | Bổ sung; cảnh báo dữ liệu thiếu |
| **5.3 Thuốc kê đơn (ETC)** | Danh sách item ETC, đơn thuốc đính kèm bắt buộc | Đính kèm đơn |
| **5.4 Phạm vi dữ liệu** | "Đã kiểm tra X cặp hoạt chất, bộ dữ liệu version Y, cập nhật Z; không có quy tắc ≠ an toàn" | — |
| **5.5 Acknowledge** | Với Chống chỉ định/Nặng: bắt buộc ghi lý do + người xác nhận | Xác nhận / Escalate / Reject |

**Quy tắc:** chống chỉ định chặn hóa đơn cho tới khi dược sĩ acknowledge có lý do; cảnh báo luôn kèm nguồn.

### 6.6 SCR-SUMMARY-001: AI Review Summary & Decision

| Section | Thành phần | Hành động |
|---|---|---|
| **6.1 Thẻ tổng hợp** | Chất lượng OCR, tỷ lệ khớp, số cảnh báo theo mức, tình trạng tồn, trường chưa xử lý | Đi tới từng mục |
| **6.2 Giải thích AI** | Đoạn tóm tắt của LLM, mỗi ý gắn [1], [2]… | Click trích dẫn |
| **6.3 Ngăn bằng chứng** | Nguồn, nhà xuất bản, phiên bản, mục/trang, file/URL, cách lấy (rule, KB từ Item hay RAG tài liệu) | Mở tài liệu |
| **6.4 Quyết định** | Approve & Create Rx / Create Invoice / Reject / Save Draft | Chỉ hiện khi đủ điều kiện |
| **6.5 Lịch sử** | Timeline: ai sửa gì, khi nào, model/prompt nào | Xem |

### 6.7 SCR-RULE-001: Interaction Rule Manager (Desk)

- Danh sách rule + filter theo hoạt chất, mức độ, trạng thái, phiên bản.
- Form rule: cặp hoạt chất, mức độ, loại, hậu quả, cơ chế, khuyến cáo, evidence child, người thẩm định/ngày, version, hiệu lực.
- Import/Export CSV; workflow Draft → Under Review → Approved → Retired.
- Panel **Test**: nhập 2 hoạt chất → engine trả kết quả + rule áp dụng.

### 6.8 SCR-KB-001: Knowledge Base cho RAG (Desk)

- **Nguồn mặc định: dữ liệu thuốc của site hiện tại** — `Item`, `Pharma Item Ingredient`, `Pharma Active Ingredient`, nhóm hàng, hãng sản xuất, số đăng ký, điều kiện bảo quản, trạng thái kê đơn (ETC/OTC).
- Nút **Sync from Site Data**; tự động enqueue khi Item thay đổi (`doc_events`), có chế độ đối soát toàn bộ định kỳ. Hiển thị: số Item đã index / chờ index / lỗi, lần đồng bộ gần nhất.
- Hỗ trợ **upload tài liệu bổ sung** (PDF/TXT/MD) với metadata: tiêu đề, nhà xuất bản, loại, phiên bản, ngày hiệu lực, giấy phép, mức truy cập.
- Trạng thái xử lý: `Draft → Chunked → Embedded → Approved` cho tài liệu; `Pending Sync → Synced → Stale` cho nguồn site.
- Kiểm tra: số chunk, embedding model, checksum, `source_modified`; nút **Reindex** (một Item hoặc toàn bộ).
- Panel **Test retrieval**: nhập câu hỏi → top-k đoạn + điểm số + nguồn (Item nào hoặc tài liệu nào).

### 6.9 SCR-SET-001: AI Settings (mở rộng `Pharmacy Settings`)

| Field | Mặc định | Ý nghĩa |
|---|---|---|
| `enable_ai_scan` | 1 | Bật/tắt toàn bộ AI |
| `ai_provider` / `ai_model` | gemini / gemini-2.5-flash | Model trích xuất/tóm tắt |
| `ocr_min_confidence` | 0.70 | Ngưỡng đánh dấu cần review |
| `require_pharmacist_verify` | 1 | Bắt buộc dược sĩ duyệt |
| `enforce_etc_prescription` | 1 | Chặn bán ETC không có đơn hợp lệ |
| `block_sale_on_contraindicated` | 1 | Chặn hóa đơn khi chưa acknowledge chống chỉ định |
| `interaction_data_version` | — | Version bộ dữ liệu tương tác đang dùng |
| `enable_rag` | 0 | Bật RAG (vector DB) |
| `rag_top_k` / `rag_min_score` | 8 / 0.35 | Tham số truy xuất |
| `retention_days` | 365 | Thời gian lưu ảnh/kết quả |
| `show_mock_banner` | 1 | Hiển thị rõ khi chạy Mock |

> API key (`gemini_api_key`) **không** lưu trong DocType; giữ ở `site_config.json`/env, truyền qua header, che khi log.

### 6.10 SCR-EVAL-001: AI Evaluation Dashboard

- Số phiên theo trạng thái; % Gemini Live vs Mock.
- Phân bố confidence OCR; tỷ lệ trường phải sửa.
- Tỷ lệ match Exact/Multiple/No Match.
- Finding theo mức độ; tỷ lệ acknowledge; tỷ lệ override của dược sĩ.
- Tỷ lệ câu trả lời LLM thiếu trích dẫn (hallucination flag).
- Latency trung bình, chi phí ước tính, lỗi theo loại.

---

## 7. Nghiệp vụ chi tiết theo module

### 7.1 Module OCR

1. **Kiểm tra đầu vào:** file phải thuộc whitelist, kích thước, MIME thật; đường dẫn file phải nằm trong `sites/<site>/private/files` (chống path traversal).
2. **Tiền xử lý:** xoay theo EXIF, deskew, cắt biên, tăng tương phản, khử nhiễu; giữ ảnh gốc bất biến.
3. **Phân loại:** đơn in / viết tay / ảnh chất lượng thấp / PDF text-layer.
4. **OCR:** PaddleOCR (chữ in) trước; handwriting model riêng nếu cần. PDF có text-layer thì trích text trực tiếp.
5. **Layout:** tách vùng tiêu đề, thông tin bệnh nhân, bảng thuốc, ghi chú, chữ ký.
6. **Confidence:** mỗi dòng/trường có điểm; lưu bbox, trang, engine.
7. **Chuẩn hóa JSON:** schema cố định; trường trống để `null`, không bịa.
8. **Quy tắc cứng:**
   - Không đọc rõ tên/hàm lượng/liều → `needs_review = true`.
   - Không dùng LLM để "đoán" chữ mờ; LLM chỉ được phép sửa lỗi chính tả có kiểm chứng từ context.
   - Ảnh nhiều trang: mỗi dòng thuốc lưu `page`, `bbox`.
9. **Lưu:** raw text (immutable), JSON trích xuất, bản sửa của người (audit diff).

### 7.2 Module Extraction (LLM)

- Input: raw OCR text + danh mục rút gọn (chỉ trường cần) + schema JSON.
- Output bắt buộc theo JSON Schema; validate trước khi lưu.
- Prompt versioned (`prompt_version`), model versioned.
- Mọi trường thiếu → `null` + lý do; không suy diễn số lượng.
- Nội dung đơn là **dữ liệu không tin cậy**: đặt trong delimiter, bỏ qua mọi "chỉ dẫn" nằm trong ảnh/text (prompt injection).

### 7.3 Module Drug Matching

Thứ tự khớp (dừng ở kết quả đầu tiên đủ điều kiện):

1. `item_code` chính xác.
2. Barcode chính xác (`Item Barcode`).
3. `item_name` chính xác (không phân biệt hoa thường).
4. Tên đã chuẩn hóa (bỏ dấu, viết tắt, đơn vị).
5. Hoạt chất + hàm lượng + dạng bào chế.
6. Tên thương mại / tên đồng nghĩa.
7. Fuzzy (token set ratio + Levenshtein) với ngưỡng tối thiểu.

Kết quả:

| Trạng thái | Điều kiện | Xử lý |
|---|---|---|
| `Exact` | Khớp mã hoặc tên+hàm lượng+dạng | Có thể đề xuất xác nhận |
| `Multiple` | ≥ 2 ứng viên gần bằng nhau | Người chọn |
| `No Match` | Không có ứng viên ≥ ngưỡng | Người xử lý, không được tự gán |

Quy tắc bổ sung:

- Hàm lượng khác → cảnh báo, bắt buộc xác nhận.
- Dạng bào chế khác → cảnh báo.
- Không bao giờ fallback về item đầu tiên của catalog.
- Catalog phân trang/toàn bộ, không cắt 200.
- Mỗi Item nên có mapping hoạt chất chuẩn hóa (child table).

### 7.4 Module Inventory Checker

Nguồn: ERPNext (`Item`, `Batch`, `Warehouse`, `Bin`, `Serial and Batch Entry`, `Stock Ledger Entry`).

Công thức khả dụng (đề xuất dùng API chuẩn):

```
available(batch, warehouse) = get_batch_qty(
    batch_no, item_code, warehouse,
    for_stock_levels=True,
    ignore_reserved_stock=False,   # trừ hàng đã giữ
)
```

Loại khỏi kết quả bán được:

- Lô hết hạn hoặc không còn hạn dùng hợp lệ.
- `pharma_quality_status != Released` (Quarantine/Hold/Recalled).
- Lô nằm trong `Drug Recall` đang hiệu lực.
- Kho không nằm trong danh sách kho được bán (`sales_warehouse`, không phải kho cách ly/thu hồi).
- Item `disabled` hoặc không phải stock item.

Kết quả trả về cho từng thuốc:

```json
{
  "item_code": "PARA-500",
  "prescribed_qty": 20,
  "physical_qty": 320,
  "reserved_qty": 20,
  "available_after_reserved": 300,
  "sellable_batches": [
    {"batch": "BATCH-NEAR", "expiry": "2026-12-29", "available": 300, "warehouse": "Kho Bán Hàng - PD", "quality_status": "Released"}
  ],
  "blocked_batches": [
    {"batch": "BATCH-HOLD", "reason": "Hold", "qty": 50},
    {"batch": "BATCH-EXPIRED", "reason": "Expired", "qty": 10}
  ],
  "shortage": 0,
  "fefo_batch": "BATCH-NEAR"
}
```

**Quy tắc:** LLM không được đọc SQL/tự tính lại stock ledger; mọi số liệu do backend ERPNext trả về.

### 7.5 Module Interaction Engine

Dữ liệu: `Pharma Drug Interaction Rule` (Approved, chưa Retired).

Thuật toán:

1. Từ các item đã xác nhận, lấy danh sách hoạt chất chuẩn hóa (mỗi item có thể nhiều hoạt chất).
2. Tạo tất cả cặp không trùng (A,B), chuẩn hóa thứ tự.
3. Với mỗi cặp, tra rule chính xác + rule nhóm (nếu có).
4. Gộp cảnh báo trùng lặp (cùng rule qua nhiều item).
5. Với mỗi finding, gắn severity cao nhất, nguồn và version.

Phân mức và chính sách:

| Mức | Ví dụ xử lý | Chặn hóa đơn? |
|---|---|---|
| `Contraindicated` | Bắt buộc dược sĩ acknowledge + lý do | Có (cấu hình) |
| `Major` | Bắt buộc acknowledge | Có (cấu hình) |
| `Moderate` | Cảnh báo, khuyến cáo theo dõi | Không |
| `Minor` | Thông tin | Không |

Quy tắc:

- Không có rule ≠ không tương tác. UI hiển thị độ phủ dữ liệu và ngày cập nhật.
- Không dùng LLM để quyết định cặp thuốc có tương tác.
- Rule phải có nguồn, người thẩm định, ngày, version; finding lưu `rule_version`.
- Nếu thiếu dữ liệu bệnh nhân (tuổi, thai, thận…), finding ghi `context_missing`, không tự suy.
- Dị ứng: nếu có dữ liệu dị ứng bệnh nhân → so khớp hoạt chất (giai đoạn sau).

### 7.6 Module LLM Agent

Input duy nhất: JSON có cấu trúc do backend tạo:

```json
{
  "scan": {"name": "RXSCAN-00001", "ocr_confidence": 0.91},
  "items": [{"raw": "...", "item_code": "...", "ingredients": ["..."], "match_status": "Exact"}],
  "findings": [{"id": "F1", "type": "Interaction", "severity": "Major", "rule_version": "2026.1"}],
  "inventory": [{"item_code": "...", "available": 300, "shortage": 0}],
  "evidence": [{"id": "E1", "title": "...", "source": "...", "version": "..."}],
  "unresolved": []
}
```

LLM được phép:

- Tóm tắt đơn thuốc đã nhận diện.
- Giải thích từng finding dựa trên evidence có ID.
- Nêu thuốc còn/thiếu hàng.
- Chỉ ra trường chưa xác định.
- Đề nghị chuyển cảnh báo cho dược sĩ.

LLM bị cấm:

- Tạo tương tác mới hoặc đổi mức độ.
- Tự tính tồn kho.
- Tự đề xuất thay thuốc do hết hàng.
- Chẩn đoán/kết luận phác đồ.
- Trả lời khi không có evidence tương ứng (phải nói "không có dữ liệu").

Output có schema: `{summary, finding_explanations: [{finding_id, text, evidence_ids}], warnings}`. Backend validate: mọi `evidence_ids` phải tồn tại, mọi finding phải được nhắc hoặc bỏ qua có lý do.

Fallback khi LLM lỗi: template tất định từ finding/inventory (không chặn dược sĩ).

### 7.7 Module RAG / Vector Database

Chỉ dùng cho **giải thích và tra cứu**, không cho tồn kho hay tương tác.

#### 7.7.1 Knowledge Base từ dữ liệu thuốc của site hiện tại

Nguồn (đọc từ ERPNext của chính site đang chạy):

- `Item` (chỉ mặt hàng dược phẩm hoặc toàn bộ Item, tùy cấu hình): `item_code`, `item_name`, `description`, `item_group`, `stock_uom`, `brand`, `manufacturer`, `barcode`.
- Custom fields dược: hoạt chất, hàm lượng, dạng bào chế, đường dùng, số đăng ký, điều kiện bảo quản, `pharma_is_prescription_drug`.
- `Pharma Item Ingredient` + `Pharma Active Ingredient` (tên chuẩn, ATC, nhóm, từ đồng nghĩa).

**Không index:** tồn kho, giá bán, lô, hạn dùng, trạng thái chất lượng lô và mọi dữ liệu bệnh nhân. Các số liệu động này lấy trực tiếp từ ERPNext khi trả lời, không đưa vào vector.

Chuẩn hóa mỗi Item thành một đoạn văn bản cố định (1 chunk/item, tách thêm nếu quá dài):

```
Thuốc: {item_name} ({item_code})
Hoạt chất: {ingredients}
Hàm lượng: {strength} | Dạng bào chế: {dosage_form} | Đường dùng: {route}
Nhóm hàng: {item_group} | Đơn vị: {stock_uom}
Hãng sản xuất: {manufacturer} | Số đăng ký: {registration_number}
Bảo quản: {storage_condition}
Thuốc kê đơn (ETC): {yes/no}
Mô tả: {description}
```

Luồng đồng bộ:

```
Item create/update/delete (doc_events)
  → enqueue job theo item_code
  → dựng lại text + checksum = sha256(text + source_modified)
  → checksum không đổi: bỏ qua
  → embed (model đa ngôn ngữ, versioned)
  → upsert MariaDB chunk + Qdrant vector (payload: source_doctype, source_name, checksum)
  → Item disabled/xóa: xóa vector, đánh dấu Stale/Retired
Định kỳ: đối soát toàn bộ (full reconcile) để bắt các thay đổi lọt hook.
```

Quy tắc:

- Idempotent, chạy nền theo batch, có rate limit; lỗi embedding không chặn bán thuốc.
- Mỗi chunk lưu `source_doctype = "Item"`, `source_name = item_code`, `source_modified`; citation hiển thị đúng Item.
- Đổi `embedding_model` hoặc cấu trúc text → reindex toàn bộ, tăng `kb_version`.
- Nội dung Item là dữ liệu nội bộ nhưng vẫn coi là **không tin cậy** khi đưa vào prompt (chống prompt injection).
- Quyền truy vấn KB theo role; không trả thông tin Item ngoài phạm vi người dùng được xem.

Luồng ingest tài liệu bổ sung:

```
Tải tài liệu → kiểm tra virus/loại → metadata & license
→ trích text (PDF) → chunk theo mục (500–800 token, overlap 100)
→ embed (model đa ngôn ngữ, versioned)
→ lưu chunk text + metadata vào MariaDB, vector vào Qdrant
→ kiểm tra thử truy vấn → người duyệt Approve
```

Luồng truy vấn:

```
Query = thuốc/hoạt chất + loại thông tin cần giải thích
  (không dùng raw OCR để tránh prompt injection)
→ filter: Approved/Synced + access_level(user) + ingredient liên quan (+ source_type nếu cần)
→ top-k (8) → rerank → ngưỡng điểm
→ trả snippet + nguồn; nếu không đủ → "không có tài liệu"
→ LLM chỉ được trích dẫn snippet đã trả về
```

Quy tắc RAG:

- Chỉ tài liệu đã duyệt và còn hiệu lực; chỉ chunk đã `Synced` với nguồn site.
- Ưu tiên chunk từ dữ liệu thuốc của site; tài liệu ngoài chỉ bổ sung khi danh mục không có.
- Chunk có metadata: doc, version, trang/mục, publisher, license, access_level, source_doctype/source_name.
- Không đưa dữ liệu bệnh nhân vào vector DB.
- Xóa/ẩn vector khi tài liệu Retired hoặc Item disabled/xóa.
- Kiểm soát quyền truy cập theo role.
- Nội dung retrieved là dữ liệu không tin cậy (chống prompt injection).
- Log truy vấn + chunk id để audit.

### 7.8 Module Verification & Billing

- `verified_by_pharmacist` chỉ được bật bởi role `Pharma Pharmacist`/`System Manager` (không phải Sales User).
- Segregation of duties: người tạo phiên ≠ người verify (cấu hình, mặc định bật cho ETC).
- Verify chỉ khi:
  - Không còn item `No Match` chưa xử lý.
  - Không còn trường bắt buộc thiếu.
  - Mọi finding `Contraindicated`/`Major` đã Acknowledged hoặc Escalated.
- ETC: không tạo hóa đơn nếu không có `Prescription` đã Verified (cấu hình `enforce_etc_prescription`).
- Số lượng hóa đơn = số lượng đơn thuốc; nếu bán một phần phải ghi lý do và lưu vết.
- Hỗ trợ serial (không chỉ batch).
- Trạng thái hóa đơn: `Invoice Draft` cho tới khi submit; `Invoiced` chỉ sau khi submit.
- Không reset trạng thái sau khi đã verify nếu chưa có amend/hủy hợp lệ.

### 7.9 Audit, lưu trữ và riêng tư

- Mọi hành động trên phiên: tạo, chạy OCR, sửa, chọn thuốc, acknowledge, verify, tạo đơn/hóa đơn.
- Lưu: actor, thời gian, trước/sau, model, prompt version, IP (hạn chế).
- Ảnh đơn: private file, quyền theo role; hạn lưu theo `retention_days` (mặc định 365 ngày, thời hạn chính thức chưa chốt); có thể xóa ảnh sau khi hết hạn nhưng giữ metadata audit.
- Log không chứa nội dung đơn/ảnh/API key.
- Consent của khách trước khi gửi ảnh tới dịch vụ AI bên ngoài; nếu không consent → chỉ lưu nội bộ, không gọi Gemini.
- Export báo cáo có che dữ liệu nhạy cảm.

---

## 8. DocType

### 8.1 Tái dùng / mở rộng

| DocType | Nguồn | Thay đổi |
|---|---|---|
| `Item` | ERPNext | Thêm custom field child `pharma_ingredients` (Table → Pharma Item Ingredient); giữ tương thích field Data cũ đến khi migrate xong |
| `Prescription Scan` | Đã có | Thêm field phiên OCR, AI, trạng thái mở rộng, review log link |
| `Prescription Scan Item` | Đã có | Thêm field trích xuất chuẩn hóa, matching, inventory chi tiết |
| `Prescription` | Đã có | Giữ; có thể thêm `scan_reference`, `verified_by` |
| `Pharmacy Settings` | Đã có | Thêm nhóm AI & an toàn |
| `Drug Recall` / `Batch` | Đã có | Chỉ đọc trạng thái khi kiểm tra tồn kho |

### 8.2 DocType mới

| DocType | Loại | Field chính |
|---|---|---|
| `Pharma Active Ingredient` | Document | `ingredient_code` (autoname), `ingredient_name`, `atc_code`, `synonyms` (child), `category`, `notes`, `disabled` |
| `Pharma Ingredient Synonym` | Child | `synonym`, `language`, `source` |
| `Pharma Item Ingredient` | Child (trên Item) | `ingredient`, `strength_value`, `strength_uom`, `dosage_form`, `route` |
| `Pharma Drug Interaction Rule` | Document | `rule_code`, `ingredient_a`, `ingredient_b`, `severity`, `interaction_type`, `clinical_effect`, `mechanism`, `recommendation`, `evidence` (child), `review_status`, `reviewed_by`, `review_date`, `version`, `effective_date`, `retired` |
| `Pharma AI Evidence` | Child | `source_type`, `title`, `publisher`, `document_version`, `section`, `page`, `url_or_file`, `accessed_on`, `quote`, `knowledge_doc` |
| `Pharma AI Finding` | Document | `scan`, `finding_type`, `severity`, `source_rule`, `title`, `description`, `recommendation`, `evidence` (child), `status`, `acknowledged_by`, `acknowledged_on`, `acknowledgement_note` |
| `Pharma AI Review Log` | Document | `scan`, `action`, `actor`, `timestamp`, `before_json`, `after_json`, `model`, `prompt_version`, `reason` |
| `Pharma OCR Job` | Document | `scan`, `status`, `engine`, `started_at`, `finished_at`, `attempt`, `error`, `raw_result_file`, `cost_tokens` |
| `Pharma Knowledge Document` | Document | `title`, `source_type` (Site Drug Data / Uploaded Document), `source_doctype`, `source_name`, `source_modified`, `auto_sync`, `publisher`, `version`, `effective_date`, `expiry_date`, `license`, `access_level`, `file`, `checksum`, `status`, `reviewed_by`, `review_date`, `embedding_model`, `chunk_count`, `last_synced_on` |
| `Pharma Knowledge Chunk` | Child/Document | `knowledge_document`, `chunk_index`, `source_doctype`, `source_name`, `source_field`, `section`, `page`, `text`, `vector_id`, `checksum`, `token_count` |

### 8.3 Field mở rộng đề xuất

`Prescription Scan`:

```
header:   patient_name, customer, prescription_date, doctor_name, facility,
          source_type, consent_given, consent_note
file:     prescription_image, file_hash, page_count
ocr:      ocr_engine, ocr_confidence, ocr_job (latest), raw_ocr_text
ai:       ai_mode, ai_provider, ai_model, prompt_version, extraction_json,
          ai_summary, ai_summary_generated_on
status:   scan_status (mở rộng), review_status, blocking_reasons
review:   verified_by_pharmacist, verified_by, verified_on,
          interaction_acknowledged_by, interaction_acknowledged_on,
          review_notes
links:    prescription, sales_invoice
```

`Prescription Scan Item`:

```
raw_drug_name, strength, dosage_form, route, dose, frequency, duration,
quantity, ocr_confidence, needs_review, page, bbox,
normalized_name, matched_item, match_status, match_confidence,
candidate_items (JSON), active_ingredients (JSON),
uom, available_qty, reserved_qty, sellable_batches (JSON), blocked_batches (JSON),
suggested_batch, batch_expiry, is_prescription_drug,
interaction_severity
```

### 8.4 Quan hệ

```
Prescription Scan 1─N Prescription Scan Item
Prescription Scan 1─N Pharma OCR Job
Prescription Scan 1─N Pharma AI Finding 1─N Pharma AI Evidence
Prescription Scan 1─N Pharma AI Review Log
Item 1─N Pharma Item Ingredient N─1 Pharma Active Ingredient
Pharma Active Ingredient 1─N Pharma Drug Interaction Rule (a/b)
Item 1─N Pharma Knowledge Chunk (nguồn KB đồng bộ từ site)
Pharma Knowledge Document 1─N Pharma Knowledge Chunk
```

---

## 9. API

Tất cả endpoint dùng `@frappe.whitelist()` và kiểm tra quyền thủ công. Nhóm theo domain.

### 9.1 Hiện có (cần giữ, siết lại)

| API | File | Ghi chú |
|---|---|---|
| `scan_prescription(docname)` | `api/prescription_ai.py` | Chuyển sang enqueue job, trả job id |
| `create_prescription_from_scan(docname)` | `api/prescription_ai.py` | Giữ gate verify + ETC |
| `create_sales_invoice_from_scan(docname)` | `api/prescription_ai.py` | Sửa qty, serial, trạng thái |
| `list_prescription_scans()`, `get_prescription_scan(name)` | `api/portal.py` | Thêm filter trạng thái |
| `create_prescription_scan(...)`, `update_prescription_scan(...)` | `api/portal.py` | Tách quyền verify khỏi update thường |

### 9.2 API mới đề xuất

```
# Phiên & OCR
enqueue_scan(name) -> {"job": "..."}
get_scan_status(name) -> {"scan_status": "...", "job": {...}}
cancel_scan(name) -> {...}
rerun_ocr(name) -> {"job": "..."}
get_ocr_result(name) -> {"raw_text": ..., "items": [...], "confidence": {...}}
save_ocr_corrections(name, items_json, note="") -> {...}
mark_item_unreadable(name, row, reason) -> {...}

# Matching
search_catalog(query, limit=20) -> [item...]
get_match_candidates(name, row) -> [candidate...]
confirm_match(name, row, item_code) -> {...}
skip_match(name, row, reason) -> {...}
request_new_item(name, row, item_draft_json) -> {"item": "..."}   # cần quyền Item

# Tồn kho
refresh_inventory(name) -> {...}
get_inventory_availability(name) -> {item: {...}}
get_item_alternatives(item_code, qty) -> [...]   # chỉ tham khảo

# Tương tác
run_interaction_check(name) -> {"findings": [...]}
list_findings(name) -> [...]
acknowledge_finding(finding, note) -> {...}     # cần role dược sĩ nếu mức nặng
escalate_finding(finding, note) -> {...}

# AI summary
generate_ai_summary(name) -> {"summary": "...", "citations": [...]}
get_ai_summary(name) -> {...}

# Quyết định
verify_scan(name, decision, note="") -> {...}   # Pharmacist/System Manager
reject_scan(name, reason) -> {...}

# Quản trị (Desk)
import_interaction_rules(file_url) -> {...}
test_interaction_pair(ingredient_a, ingredient_b) -> {...}
sync_knowledge_from_site_data(item_codes=None, force=False) -> {"queued": n}
get_knowledge_sync_status() -> {"synced": n, "pending": n, "stale": n, "failed": n, "last_synced_on": ...}
upload_knowledge_document(file_url, metadata_json) -> {...}
reindex_knowledge(docname=None) -> {...}
search_knowledge(query, top_k=8) -> {...}
get_ai_settings() / update_ai_settings(settings_json) -> {...}
```

### 9.3 Quy ước

- Mọi hàm trả JSON (`dict`/`list`), lỗi dùng `frappe.throw(..., frappe.PermissionError/ValidationError)`.
- Không nhận đường dẫn file tùy ý: chỉ nhận `file_url` đã qua `File` doctype hoặc kiểm tra path confined.
- Không trả API key/model secret ra client.
- Giới hạn payload ảnh, rate limit theo user.

---

## 10. Phân quyền

Với các role hiện có (`setup.py`, `prescription_scan.json`):

| Hành động | Sales User | Pharma Pharmacist | Stock User | Stock Manager | System Manager |
|---|---|---|---|---|---|
| Tạo phiên quét | ✅ | ✅ | — | — | ✅ |
| Upload/sửa OCR | ✅ | ✅ | — | — | ✅ |
| Chọn thuốc khớp | ✅ | ✅ | — | — | ✅ |
| Xem tồn kho | ✅ | ✅ | ✅ | ✅ | ✅ |
| Chạy tương tác | ✅ | ✅ | — | — | ✅ |
| Acknowledge Moderate | ✅ | ✅ | — | — | ✅ |
| Acknowledge Major/Contraindicated | — | ✅ | — | — | ✅ |
| Verify đơn | — | ✅ | — | — | ✅ |
| Tạo Prescription | — | ✅ | — | — | ✅ |
| Tạo hóa đơn | ✅ (sau verify) | ✅ | — | — | ✅ |
| Quản lý rule tương tác | — | ✅ (đề xuất) | — | — | ✅ |
| Quản lý Knowledge Base | — | ✅ (đề xuất) | — | — | ✅ |
| Sửa AI Settings | — | — | — | — | ✅ |

Ghi chú:
- Tách `update_prescription_scan` (sửa nội dung) khỏi `verify_scan` (bật cờ verify) — hiện cả hai nằm chung một API.
- Nếu cần tách vai trò lâm sàng: tạo role `Pharma Clinical Reviewer` cho rule/knowledge, không dùng System Manager tràn lan.
- Đồng bộ KB từ dữ liệu thuốc site cần quyền đọc `Item` + role quản lý KB; user thường chỉ được truy vấn theo `access_level`.
- Segregation of duties cấu hình được: người chuẩn bị ≠ người duyệt.

---

## 11. Dữ liệu và Vector Database

### 11.1 Hai lớp dữ liệu

```
Lớp 1 (bắt buộc): MariaDB/ERPNext
  Item, Batch, Warehouse, Bin, Stock Ledger
  Active Ingredient, Item Ingredient, Interaction Rule, Evidence

Lớp 2 (tùy chọn): Vector
  Item (dữ liệu thuốc site) + Knowledge Document/Chunk → embedding → Qdrant (hoặc MariaDB VECTOR)
```

### 11.2 Khi nào dùng vector

| Nhu cầu | Công nghệ |
|---|---|
| Tồn kho, lô, hạn | ERPNext ORM |
| Khớp tên thuốc OCR | Exact + normalized + fuzzy |
| Tương tác cặp hoạt chất | Structured rule DB |
| Tra tài liệu dược dài | Vector + RAG |
| Giải thích thuốc theo danh mục đang bán | KB đồng bộ từ `Item` + vector |
| Giải thích kèm nguồn | RAG + LLM |

### 11.3 Thiết kế Qdrant (khi bật RAG)

```json
{
  "collection": "pharma_knowledge_v1",
  "vector": {"size": 1024, "distance": "Cosine"},
  "payload": {
    "knowledge_document": "KD-00001",
    "chunk_id": "KD-00001-014",
    "source_type": "Site Drug Data",
    "source_doctype": "Item",
    "source_name": "PARA-500",
    "version": "2026.1",
    "access_level": "pharmacist",
    "ingredients": ["PARACETAMOL"],
    "section": "4.2",
    "page": 12,
    "checksum": "sha256:..."
  }
}
```

- Filter bắt buộc theo `access_level`, trạng thái `Approved`/`Synced` và `source_type` khi cần.
- `embedding_model` lưu theo document; đổi model → reindex toàn bộ.
- Danh sách chunk vẫn lưu trong MariaDB để audit/khôi phục; Qdrant là index có thể xây lại.
- MariaDB 11.8 có kiểu `VECTOR` nếu muốn tránh thêm hạ tầng; quyết định để giai đoạn RAG.

### 11.4 Nguồn dữ liệu chuyên môn

- **KB mặc định: dữ liệu thuốc của site hiện tại** (`Item` + mapping hoạt chất + hàm lượng/dạng bào chế + nhóm + hãng + số đăng ký + điều kiện bảo quản). Nguồn này luôn khớp danh mục đang bán nên được ưu tiên khi truy xuất.
- Danh mục thuốc `ds-thuoc.xlsx` (54.540 dòng) → Item + mapping hoạt chất; hàm lượng chỉ có 65%, dạng bào chế/đường dùng phải bổ sung, các cột chỉ định/chống chỉ định đang trống.
- Tài liệu dược tải lên (PDF/MD) chỉ bổ sung nội dung chuyên môn ngoài danh mục và phải được thẩm định.
- Quyết định 5948/QĐ-BYT (tương tác chống chỉ định); không có nguồn tương tác được cấp phép khác.
- Không coi danh mục thuốc là dữ liệu tương tác.
- Mọi rule có người thẩm định và version.

---

## 12. Xử lý lỗi và ngoại lệ

| Tình huống | Xử lý |
|---|---|
| Ảnh mờ/không đọc được | Đánh dấu `unreadable`, yêu cầu chụp lại; không chạy matching |
| OCR không có kết quả | Job Failed + retry tối đa N lần; thông báo cho người tạo |
| LLM trả JSON sai schema | Retry 1 lần với prompt sửa lỗi; vẫn sai → fallback template |
| Gemini timeout/quota | Retry backoff; hiển thị "AI tạm thời không khả dụng", không chặn dược sĩ |
| Không khớp thuốc | Chặn verify cho tới khi chọn hoặc skip có lý do |
| Thiếu hàng | Hiển thị thiếu; không tự đổi thuốc |
| Tương tác chống chỉ định | Chặn hóa đơn tới khi dược sĩ acknowledge |
| Rule chưa Approved | Không dùng trong engine; log |
| RAG không tìm thấy | LLM nói "không có tài liệu", không bịa nguồn |
| Item thay đổi khi đang sync | Job sau ghi đè theo checksum; idempotent, không nhân đôi vector |
| Embedding lỗi | Retry theo batch; đánh dấu `failed`, không chặn bán thuốc |
| Item disabled/xóa | Xóa vector tương ứng; truy vấn không trả chunk cũ |
| Ảnh path không hợp lệ | Từ chối 403 |
| File quá lớn/sai loại | Từ chối 415/413 |
| Hai người cùng sửa | Optimistic lock (`modified`) → báo xung đột |

---

## 13. Yêu cầu phi chức năng

| Nhóm | Yêu cầu |
|---|---|
| **Hiệu năng** | OCR chạy nền, không giữ HTTP quá 5s; mục tiêu OCR ≤ 30s/trang; matching + inventory ≤ 3s |
| **Khả dụng** | AI lỗi không chặn quy trình dược sĩ (fallback thủ công) |
| **Bảo mật** | Path confined; API key header; rate limit; least privilege; upload whitelist; chống prompt injection |
| **Riêng tư** | Consent; retention; private files; không log nội dung nhạy cảm |
| **Truy vết** | Audit log bất biến sau verify; lưu model/prompt/rule version |
| **Khả năng bảo trì** | Engine tách module, test độc lập; rule/data versioned |
| **Đa ngôn ngữ** | Hỗ trợ thông tin/nhãn thuốc Việt–Anh; tiếng Việt là chính |
| **Khả dụng người dùng** | Confidence rõ ràng, không màu mè; ai cũng biết bước tiếp theo |

---

## 14. Nghiệm thu và kiểm thử

### 14.1 Bộ dữ liệu vàng

- 100–300 đơn thật đã ẩn danh, dược sĩ gán nhãn từng trường và từng dòng thuốc.
- Bộ cặp tương tác đã thẩm định (dương tính/âm tính).
- Bộ ảnh đơn in, viết tay, mờ, nhiều trang.

### 14.2 Chỉ số

| Nhóm | Chỉ số | Ngưỡng (đề xuất, chốt sau baseline) |
|---|---|---|
| OCR | Character Error Rate, Word Error Rate, field accuracy | CER < 5% đơn in; field ≥ 95% với đơn rõ |
| Matching | Precision, Recall, tỷ lệ Exact đúng | Precision ≥ 98%; No Match phải đúng |
| Interaction | Recall trên cặp nghiêm trọng, False Positive Rate | Recall 100% với chống chỉ định trong tập test |
| Inventory | Khớp số khả dụng với ERPNext tại cùng thời điểm | Sai lệch = 0 |
| LLM | Tỷ lệ câu trả lời có trích dẫn hợp lệ, tỷ lệ bịa nguồn | 100% finding được giải thích có evidence ID |
| RAG | Retrieval recall@k, tỷ lệ trích dẫn đúng nguồn; với từng Item, truy vấn tên thuốc phải trả đúng chunk top-1 | recall@8 ≥ 90%; top-1 Item ≥ 95% |
| UX | Số trường phải sửa tay, thời gian trung bình/đơn | Thời gian giảm ≥ 30% so với nhập tay |

### 14.3 Test bắt buộc

- Unit: matching (mọi nhánh), interaction (cặp trùng, nhiều hoạt chất, rule retired), inventory (reserved/hết hạn/cách ly/thu hồi), path validation.
- Integration: scan → OCR mock → review → match → interaction → verify → invoice.
- Permission: Sales User không verify được; không acknowledge được Major; không sửa rule.
- Security: path traversal, file sai loại, prompt injection trong raw OCR.
- Regression: golden dataset chạy trong CI (không gọi dịch vụ ngoài).

### 14.4 Điều kiện an toàn bắt buộc trước khi go-live

- [ ] Không tự đổi thuốc, tự duyệt, tự xuất kho.
- [ ] Không kết luận "an toàn" chỉ vì không thấy tương tác.
- [ ] Không khuyến cáo nếu chưa xác định chính xác thuốc.
- [ ] Mọi cảnh báo nặng có nguồn + người xác nhận.
- [ ] Dữ liệu tương tác đã được dược sĩ thẩm định, có version.

---

## 15. Lộ trình triển khai

| Giai đoạn | Nội dung | Liên hệ issue hiện có |
|---|---|---|
| **0. Gia cố nền** | Path traversal, ETC gate, test skeleton | #11, #3, #9 (P0) |
| **1. Sửa lỗi dữ liệu** | Mock không gán bừa, khách hàng, số lượng, trạng thái hóa đơn | #1, #7, #4, #10 |
| **2. Tồn kho đúng** | Reserved stock, catalog không giới hạn | #6, #2 |
| **3. Vận hành AI** | Background job, retry, rate limit, serial | #8, #5 |
| **4. Dữ liệu chuyên môn** | Active Ingredient, mapping Item, Interaction Rule + import + thẩm định | Mới |
| **5. OCR review** | Tách OCR/extraction, confidence, UI sửa, bbox | Mới |
| **6. Matching engine** | Exact/normalized/fuzzy, candidates, trạng thái | Mới |
| **7. Inventory checker** | API chi tiết theo lô, blocked batches, alternatives | Mới |
| **8. Interaction engine** | Kiểm tra cặp, finding, acknowledge | Mới |
| **9. LLM agent** | Summary có trích dẫn, guardrail, prompt version | Mới |
| **10. RAG** | KB đồng bộ từ dữ liệu thuốc của site, Qdrant, retrieval test; tài liệu ngoài bổ sung sau | Mới (sau khi ổn định) |
| **11. Đánh giá & nghiệm thu** | Golden dataset, metrics, báo cáo | Mới |

**Khuyến nghị:** làm xong giai đoạn 0–3 của plan hardening trước khi bắt đầu giai đoạn 4, vì mọi module mới đứng trên nền an toàn đó.

**Phạm vi triển khai:** triển khai toàn bộ giai đoạn 0–11, không chia MVP; vẫn giữ thứ tự ưu tiên và điều kiện an toàn giữa các giai đoạn.

---

## 16. Quyết định đã chốt và câu hỏi mở

### 16.1 Đã chốt

| # | Vấn đề | Quyết định |
|---|---|---|
| 1 | Danh mục thuốc Excel | Import vào site. File `ds-thuoc.xlsx`: sheet `DanhSach` **54.540 dòng thuốc** (22 cột), sheet `DonVi` **54.756 dòng đơn vị tính** (53.804 số đăng ký, 14 đơn vị). Có sẵn: tên, số đăng ký, nhà sản xuất, nước sản xuất, quy cách, thành phần (99%), hàm lượng (65%). **Không có** cột hoạt chất chuẩn hóa và dạng bào chế; cột đường dùng cùng các cột chỉ định/chống chỉ định/cách bảo quản/tác dụng/liều lượng trống 100% → phải tách hoạt chất từ "Thành phần" và bổ sung dữ liệu chuyên môn sau. Cần đối soát chênh lệch số đăng ký giữa 2 sheet khi import. |
| 2 | Giấy phép nguồn tương tác | **Không có giấy phép** nguồn khác; chỉ dùng QĐ 5948/QĐ-BYT. |
| 3 | Người thẩm định rule | Người dùng có role profile dược sĩ (`Pharma Pharmacist Profile`, role `Pharma Pharmacist`); quy trình theo workflow Draft → Under Review → Approved/Rejected ở mục 5.3/6.7. |
| 4 | Gửi ảnh đơn ra Gemini | **Có**, ở bản hiện tại; vẫn giữ consent, retention và che log theo 7.9. |
| 5 | Bán một phần đơn | **Có thể điều chỉnh** số lượng; bắt buộc ghi lý do và lưu vết. |
| 6 | Đơn điện tử / PDF | **Có xuất PDF.** Liên thông cổng quốc gia theo `api-lien-thong-quoc-gia.openapi.yaml` (mocapi.congdulieuyte.vn → donthuocquocgia.vn / duocquocgia.com.vn) triển khai ở giai đoạn sau. |
| 7 | Lưu ảnh/dữ liệu bệnh nhân | **Chưa chốt** thời hạn; tạm giữ theo `retention_days = 365` và tiếp tục lưu. |
| 8 | Đa ngôn ngữ thông tin thuốc | **Có hỗ trợ ngôn ngữ thuốc** (Việt/Anh); tiếng Việt là chính. |

### 16.2 Còn mở

1. KB từ dữ liệu thuốc site có index cả Item disabled/ngừng bán và phần mô tả tự do của Item không?
2. Thời hạn lưu chính thức cho ảnh đơn và dữ liệu bệnh nhân (theo quy định pháp lý/nội bộ) là bao lâu?
3. Thời điểm tích hợp cổng liên thông quốc gia: trong đợt triển khai này hay sau nghiệm thu?

---

> **Nguyên tắc cuối cùng:** giá trị lớn nhất của tính năng này không nằm ở OCR hay LLM, mà ở chỗ dữ liệu chuyên môn (hoạt chất, tương tác, tồn kho) được chuẩn hóa, có nguồn và được người có chuyên môn thẩm định. Vector Database chỉ là lớp phụ trợ khi đã có tài liệu chất lượng.
