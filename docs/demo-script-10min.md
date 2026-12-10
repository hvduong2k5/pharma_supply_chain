# Kịch bản Trình diễn Live Demo 10 Phút — Pharma Supply Chain

## Chuẩn bị trước buổi Demo (5 phút trước khi trình bày)

### 1. Khởi động Server & Nạp dữ liệu chuẩn (Idempotent)
```powershell
docker exec -w /workspace/development/frappe-bench devcontainer-frappe-1 bench --site pharma.localhost execute pharma_supply_chain.demo_full.seed_all
```
*(Nếu chưa chạy server, mở `bench start` theo hướng dẫn tại `pharma_run_guide.md`.)*

### 2. Bảng Tài khoản Demo (Mở sẵn 3 cửa sổ / profile trình duyệt)
Truy cập: `http://pharma.localhost:8000` (hoặc `http://localhost:8000`)

| Vai trò | Email đăng nhập | Mật khẩu | Nhiệm vụ khi demo |
| :--- | :--- | :--- | :--- |
| **Thủ kho** | `thukho@pharma.local` | `Pharma@123` | Nhập kho cách ly (`Purchase Receipt`), tạo chuyển kho (`Stock Entry`), **bị chặn** duyệt nhả lô & bán POS |
| **Dược sĩ** | `duocsi@pharma.local` | `Pharma@123` | Mở POS (`Quầy Bán Lẻ 01`), bán hàng FEFO, dùng **Quét đơn AI (`Prescription Scan`)** |
| **Quản lý** | `quanly@pharma.local` | `Pharma@123` | Duyệt nhả lô / Giữ lô (`Batch`), xử lý `Sales Return`, Thu hồi (`Drug Recall`), xem báo cáo & cảnh báo cận hạn |

### 3. Cấu hình AI Live Mode (Tùy chọn) & Ảnh đơn thuốc mẫu
- **Ảnh đơn thuốc mẫu:** `apps/pharma_supply_chain/docs/samples/sample_prescription.png`
- **Bật Gemini Live Mode (nếu có API key):**
  ```powershell
  docker exec -w /workspace/development/frappe-bench devcontainer-frappe-1 bench --site pharma.localhost set-config gemini_api_key "YOUR_GEMINI_API_KEY"
  ```
  *(Chạy trên WSL/local thay vì Docker thì bỏ phần `docker exec ...`, chỉ chạy `bench --site pharma.localhost set-config gemini_api_key "YOUR_GEMINI_API_KEY"` trong thư mục bench.)*
- **Chế độ dự phòng (Mock Fallback):** Nếu không cấu hình key hoặc mất mạng lúc demo, hệ thống tự động chuyển sang `Mock Fallback` vẫn đọc đủ 3 thuốc, khớp tồn kho FEFO và hiển thị cảnh báo tương tác thuốc mà không làm gián đoạn buổi trình bày.

---

## Kịch bản Trình bày (0:00 → 10:00)

### Phút 0:00 – 1:30 | Tổng quan & Master Data (Tài khoản: `quanly@pharma.local`)
1. Mở Workspace **Tổng quan dược phẩm (`Pharma Overview`)**.
2. Mở **Mặt hàng (`Item`)** $\rightarrow$ `PARA-500` (**Paracetamol 500mg**): chỉ ra các trường dược phẩm (`Hoạt chất`, `Hàm lượng`, `Dạng bào chế`, `Số đăng ký`, `Điều kiện bảo quản`), quy đổi đơn vị (`Viên` $\leftrightarrow$ `Vỉ = 10` $\leftrightarrow$ `Hộp = 100`) và cấu hình Batch + Expiry.
3. Mở nhanh `AMOX-500` (có tick **Thuốc kê đơn ETC**) và `OMRON-BP` (**Máy đo huyết áp Omron** — quản lý theo **Serial No**).
4. Mở **Kho (`Warehouse`)** $\rightarrow$ chỉ ra 3 kho tách biệt: `Kho Cách Ly - PD` (tick *Restricted for Sale*), `Kho Bán Hàng - PD` và `Kho Chờ Đánh Giá / Thu Hồi - PD`.

### Phút 1:30 – 3:00 | Nhập Kho Cách Ly & Ca Âm Chặn Bán (Thủ kho + Dược sĩ)
1. *(Tab Thủ kho `thukho@pharma.local`)* Mở **Lô (`Batch`)** $\rightarrow$ `BATCH-EXPIRED` (đang ở trạng thái `Quarantine` tại `Kho Cách Ly - PD`). Nhấn mạnh: Thủ kho **không thấy** nút *Duyệt nhả lô*.
2. *(Tab Dược sĩ `duocsi@pharma.local`)* Thử tạo **Hóa đơn bán hàng (`Sales Invoice`, bật Update Stock)** xuất `PARA-500` từ `Kho Cách Ly - PD` (hoặc chọn `BATCH-EXPIRED`, `BATCH-HOLD`) $\rightarrow$ Bấm Lưu/Submit $\rightarrow$ **Hệ thống báo lỗi đỏ, chặn ngay ở tầng server!**
   - *Câu chốt:* "Mọi ràng buộc cách ly và hạn dùng được khóa ở server hook (`quality.py`, `batch_controls.py`) áp dụng đồng thời cho `Sales Invoice`, `POS Invoice`, `Delivery Note` và `Serial and Batch Bundle`."

### Phút 3:00 – 4:30 | Duyệt Nhả Lô & Audit Trail (Tài khoản: `quanly@pharma.local`)
1. Mở một lô `Quarantine` mới (hoặc chuyển sang `BATCH-HOLD`) $\rightarrow$ cho thấy nút xanh **Duyệt nhả lô (Release)** và nút đỏ **Giữ lô (Hold)** chỉ hiển thị với `Stock Manager`.
2. Mở chứng từ **Duyệt nhả lô (`Pharma Batch Release`)** đã tạo (ví dụ của `BATCH-NEAR`) $\rightarrow$ chỉ ra chứng từ **Điều chuyển kho (`Stock Entry`)** tự động sinh ra và các trường vết kiểm toán (`Approved By`, `Approved On`) trên `Batch`.

### Phút 4:30 – 6:00 | Bán Lẻ POS, Khách Hàng, Đơn Thuốc ETC & FEFO (Tài khoản: `duocsi@pharma.local`)
1. Trên cổng `/pharma` $\rightarrow$ mở **Quầy bán lẻ (POS)** (`#pos`).
2. Tìm kiếm khách hàng hoặc bấm **＋ Khách mới** để tạo nhanh khách hàng (kiểm tra chặn trùng SĐT, bắt buộc chọn khách hàng trước khi thanh toán).
3. Chọn `PARA-500` với số lượng `5 Viên` (hoặc đổi ĐVT sang `Vỉ`/`Hộp`), thanh toán `Cash` và Submit $\rightarrow$ chứng minh ERPNext tự động trừ từ lô **`BATCH-NEAR`** (hạn +20 ngày) trước **`BATCH-FAR`** (hạn +540 ngày) theo nguyên tắc **FEFO** và biên lai hiển thị đầy đủ khách hàng + đơn thuốc.
4. Thử thêm thuốc kê đơn `AMOX-500` (ETC) mà chưa chọn đơn `Verified` $\rightarrow$ bị chặn ngay bởi ETC Gate (`selling_guard.py`). Chọn đơn `Verified` đã duyệt $\rightarrow$ nạp thuốc từ đơn vào giỏ POS, thanh toán thành công và đơn chuyển sang `Dispensed`.

### Phút 6:00 – 7:30 | Hủy Hóa Đơn, Trả Hàng Về Kho Chờ Đánh Giá, Thu Hồi & Báo Cáo Cận Hạn (`quanly@pharma.local`)
1. Trên màn hình **Hóa đơn bán (`#sales-invoices`)**: thử bấm **✕ Hủy hóa đơn** cho hóa đơn gắn đơn thuốc $\rightarrow$ hệ thống thông báo **Đơn thuốc đã tự động mở lại trạng thái `Verified`** và ghi nhận audit trong Lịch sử đơn thuốc.
2. Khi thực hiện **Return / Credit Note** (về `Kho Chờ Đánh Giá / Thu Hồi - PD`): hệ thống chặn nếu chọn nhầm `Kho Bán Hàng - PD`; khi nhập kho thu hồi thành công, đơn thuốc liên quan **giữ nguyên trạng thái `Dispensed`** và tự động ghi chú audit trả hàng.
3. Mở báo cáo **Tồn kho theo lô dược (`Pharma Batch Balance`)**:
   - Chỉ ra bảng màu cảnh báo trực quan: **Đỏ đậm (Đã hết hạn)**, **Đỏ cam (Khẩn cấp ≤ 30 ngày)** cho `BATCH-NEAR`.
   - Bấm nút **Chạy cảnh báo cận hạn ngay** $\rightarrow$ mở biểu tượng chuông **Thông báo (`Notification Log`)** để xem cảnh báo 30/60/90 ngày vừa phát sinh.

### Phút 7:30 – 9:30 | AI Hỗ Trợ Dược Sĩ — Quét Đơn Thuốc (`duocsi@pharma.local`)
1. Mở **Quét đơn thuốc AI (`Prescription Scan`)** $\rightarrow$ Tạo mới, nhập tên bệnh nhân `Nguyễn Văn An`, upload file ảnh `sample_prescription.png` (private) và bấm Lưu.
2. Bấm **Quét đơn AI**:
   - Hệ thống hiển thị `AI Mode` (`Gemini Live` hoặc `Mock Fallback` kèm **banner cảnh báo rõ đang chạy dữ liệu giả lập**, không bao giờ fallback âm thầm), trích xuất `Paracetamol 500mg`, `Ibuprofen 400mg`, `Amoxicillin 500mg (ETC)`.
   - Tự động khớp tồn khả dụng (trừ phần đã giữ chỗ — `Reserved Qty`) và gợi ý lô FEFO (`BATCH-NEAR`, `BATCH-IBU-01`, `BATCH-AMOX-01`), hoặc tự động gợi ý **Serial No** khả dụng đối với thiết bị y tế như `OMRON-BP`.
   - Hiển thị hộp **Cảnh báo Tương tác & Kê đơn (AI)** và khóa danh sách thuốc nếu phiên quét đã tạo `Prescription`.
3. Thử bấm **Tạo hóa đơn nháp** khi chưa xác minh $\rightarrow$ bị chặn nhắc Dược sĩ xác minh (tài khoản chỉ có `Sales User` không có quyền xác minh).
4. Dược sĩ bấm **✓ Xác minh phiên quét** $\rightarrow$ bấm **Tạo hóa đơn nháp** $\rightarrow$ sinh `Sales Invoice` Draft (trạng thái phiên quét chuyển sang `Invoice Draft`, chỉ chuyển sang `Invoiced` khi hóa đơn được Submit) và tự sinh `Prescription` (`Verified`) cho thuốc ETC.

### Phút 9:30 – 10:00 | Tổng Kết & QA
- Chốt 3 giá trị cốt lõi: **Kiểm soát an toàn dược (Cách ly/FEFO/Thu hồi ở server)** — **Truy vết đầy đủ (Batch + Serial + Audit)** — **AI hỗ trợ có bước Dược sĩ kiểm duyệt (Human-in-the-loop)**.
