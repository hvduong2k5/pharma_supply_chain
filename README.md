# Pharma Supply Chain (Frappe / ERPNext v16)

Ứng dụng quản lý **Chuỗi cung ứng & Bán lẻ Dược phẩm chuẩn GSP/GPP** phát triển trên nền **Frappe v16** và **ERPNext v16**.

Hệ thống cung cấp **Cổng điều hành hợp nhất `/pharma`** (12 màn hình thao tác khép kín, tự chủ hoàn toàn cả khi Offline) kế thừa 100% động cơ Backend, Sổ kho (`Stock Ledger`), Sổ cái Kế toán (`GL Entry`), xuất kho tự động theo **FEFO**, phân quyền **RBAC** và các chốt chặn kiểm soát chất lượng dược phẩm ở tầng Server.

---

## Tính năng cốt lõi

- **Cổng điều hành hợp nhất `/pharma` (12 màn hình nghiệp vụ):**
  - **Điều hành:** Tổng quan KPI thời gian thực (`#overview`), chuông thông báo cận hạn (`Notification Log`).
  - **Bán hàng & Lâm sàng:** Quầy bán lẻ POS xuất lô FEFO tự động (`#pos`), Quét đơn thuốc AI (`#ai-scan`), Quản lý & Xác minh Đơn thuốc (`#prescriptions`), Hóa đơn bán & Trả hàng (`#sales-invoices`).
  - **Danh mục & Kho / QC:** Danh mục thuốc & đa ĐVT (`#items`), Nhập kho Cách ly (`#purchase-receipts`), Quản lý & Chi tiết Lô thuốc (`#batches`), Duyệt nhả lô (`#batch-releases`), Thu hồi thuốc (`#drug-recalls`).
  - **Giám sát & Cấu hình:** Báo cáo tồn kho theo lô 30/60/90/180 ngày & xuất CSV (`#report`), Cấu hình 3 phân vùng kho GSP/GPP (`#settings`).
- **Kiểm soát 3 phân vùng kho chuẩn GSP/GPP:**
  - Tự động tách biệt **Kho Cách Ly (`Quarantine`)**, **Kho Bán Hàng (`Sales`)** và **Kho Hàng Trả / Thu Hồi (`Return`)**.
  - Chặn xuất bán trực tiếp từ kho cách ly/hạn chế, chặn xuất lô chưa `Released`, lô `Hold`, lô `Recalled` hoặc lô đã hết hạn trên mọi kênh (`Sales Invoice`, `POS Invoice`, `Delivery Note`, `Serial and Batch Bundle`).
  - Bắt buộc hàng khách trả lại (`Sales Return`) phải nhập vào kho cách ly/thu hồi để QC đánh giá lại.
- **Vòng đời kiểm định Lô & Xuất bán FEFO:**
  - Nhập kho mặc định đưa lô vào trạng thái `Quarantine`.
  - Chỉ Quản lý (`Stock Manager`) mới được **Duyệt nhả lô (`Pharma Batch Release`)** (tự động tạo `Stock Entry` chuyển tồn sang Kho Bán Hàng và ghi dấu vết người duyệt), **Tạm giữ (`Hold`)** hoặc **Thu hồi (`Drug Recall`)**.
  - Cấu hình `Stock Settings` tự động xuất bán theo lô gần hạn nhất (**FEFO** — *First Expired, First Out*) và cấm xuất âm kho.
- **Quản lý Đơn thuốc (ETC), Khách hàng & AI Quét đơn thuốc (`Prescription Scan`):**
  - **Chốt chặn thuốc kê đơn (ETC Gate):** Chặn bán thuốc ETC trên mọi kênh (POS, Hóa đơn bán, Quét đơn AI) nếu chưa gắn Đơn thuốc ở trạng thái `Verified` chưa sử dụng (`api/selling_guard.py`).
  - **Vòng đời Đơn thuốc (`prescription_state.py`):** Hỗ trợ đầy đủ luồng `Draft → Pending Verification → Verified → Dispensed`, kèm `Rejected` (từ chối), `Reopen` (mở lại có lý do) và `Cancelled`, ghi vết kiểm toán lịch sử trạng thái và ghi chú kiểm toán.
  - **Đồng bộ Đơn thuốc ↔ Hóa đơn (`dispensing.py`):** Tự động quy đổi UOM (`UOM Conversion Detail`) và gộp dòng theo thuốc khi so khớp; báo lỗi chi tiết từng thuốc lệch ngay trước khi submit; hủy hóa đơn bán tự động mở lại đơn về `Verified`, còn phiếu trả hàng giữ nguyên trạng thái `Dispensed` và ghi audit lên đơn thuốc.
  - **Quản lý Khách hàng chuẩn hóa (`api/customers.py`):** Tìm kiếm phân trang theo tên/SĐT/MST, tạo nhanh khách hàng ngay trên POS/Hóa đơn/Quét đơn AI, chặn trùng SĐT/MST/tên và không tự động fallback sang khách lẻ ẩn ở backend.
  - **AI Quét đơn thuốc (`Prescription Scan`):** Tệp đơn thuốc đính kèm lưu riêng tư (`/private/files/`, `is_private = 1`); hỗ trợ **Gemini 2.5 Flash Live Mode** và tự động chuyển **Mock Fallback**; chỉ Dược sĩ (`Pharma Pharmacist`) hoặc `System Manager` mới được xác minh và lập chứng từ; trạng thái chuyển đúng `Pending → Scanned → Invoice Draft → Invoiced` (chỉ đặt `Invoiced` khi Hóa đơn được submit `docstatus = 1`).
- **Phân quyền RBAC theo 3 vai trò nghiệp vụ:**
  - **Thủ kho (`Pharma Storekeeper`):** Nhập hàng vào Kho Cách Ly, xem danh mục/lô và báo cáo tồn; không được tự ý nhả lô hoặc xuất bán.
  - **Dược sĩ (`Pharma Pharmacist Profile`):** Bán hàng POS/Hóa đơn, quét đơn AI, xác minh đơn thuốc ETC; không được duyệt nhả lô/thu hồi hay đổi cấu hình kho.
  - **Quản lý (`Pharma Manager`):** Toàn quyền duyệt nhả lô, giữ lô, thu hồi thuốc, xử lý trả hàng, chạy cảnh báo cận hạn và cấu hình kho.

---

## Yêu cầu hệ thống

- **Frappe Framework:** `v16` (`version-16`)
- **ERPNext:** `v16` (`version-16`) + `payments`
- **Python:** `>= 3.14`
- **Database & Cache:** MariaDB `11.8+`, Redis
- **Node.js & Yarn:** Node `20+` / `24+`, Yarn `1.22+`
- Có thể chạy trên môi trường `frappe-bench` chuẩn (Linux/macOS) hoặc **Docker (`frappe_docker` / devcontainer)** trên Windows.

---

## Hướng dẫn Cài đặt & Triển khai từ đầu

### Bước 1: Tải ứng dụng về `frappe-bench`

```bash
cd /path/to/frappe-bench
bench get-app https://github.com/hvduong2k5/pharma_supply_chain.git --branch main
```

### Bước 2: Tạo site (nếu chưa có) & cài đặt `erpnext` + `pharma_supply_chain`

```bash
# Tạo site mới (bỏ qua nếu bạn đã có sẵn site)
bench new-site pharma.localhost

# Đặt site làm mặc định
bench use pharma.localhost

# Cài ERPNext và Pharma Supply Chain
bench --site pharma.localhost install-app erpnext
bench --site pharma.localhost install-app pharma_supply_chain
```

### Bước 3: Đồng bộ Custom Fields, Phân quyền RBAC & Build Assets

```bash
bench --site pharma.localhost migrate
bench --site pharma.localhost execute pharma_supply_chain.setup.install_custom_fields
bench build --app pharma_supply_chain
bench --site pharma.localhost clear-cache
```

Trước khi deploy lên site thật, chạy pre-deploy check (migrate + clear-cache + kiểm tra schema đã migrate — `Prescription Scan.scan_status` có `Processing`/`Failed`, đủ field `Pharmacy Settings`, đủ custom field trên `Item`). Lệnh dừng ngay và báo rõ phần thiếu nếu schema chưa migrate:

```bash
cd apps/pharma_supply_chain
./scripts/pre_deploy_check.sh pharma.localhost
# tương đương:
# bench --site pharma.localhost migrate
# bench --site pharma.localhost clear-cache
# bench --site pharma.localhost execute pharma_supply_chain.setup.run_pre_deploy_check
```

> **Lưu ý khi dùng Docker trên Windows:** Nếu bạn chỉ kéo code giao diện/API mới mà không thay đổi schema DocType, có thể bỏ qua lệnh `bench migrate` và chỉ chạy `install_custom_fields` + `bench build` + `clear-cache` để tránh bước `Removing orphan doctypes` quét thư mục bind-mount NTFS lâu.

### Bước 4: Dữ liệu mẫu tự động khi cài đặt (khuyến nghị)

Khi cài app, `after_install` tự nạp **2.280 mặt hàng thật** từ bảng giá Bệnh viện Đa khoa Văn Bàn (Sở Y tế Lào Cai) — toàn bộ dòng có đơn giá trong bảng giá gốc — thay vì import toàn bộ 54.000 dòng danh mục quốc gia (không giá/tồn). Dữ liệu gồm:

- **Đơn vị tính thật:** Viên, Vỉ, Hộp, Cái, Ống, Lọ, Gói, Chai, Bộ, Đôi, Test, Lít, Gam…
- **Nhóm hàng:** 995 Thuốc không kê đơn (OTC), 406 Thuốc kê đơn (ETC), 652 Vật tư y tế, 39 Thiết bị y tế, 188 Hóa chất xét nghiệm.
- **Nhà cung cấp thật:** Dược Hậu Giang (DHG Pharma), Imexpharm, Danameco, Omron Healthcare Việt Nam, B. Braun Việt Nam, Roche Diagnostics Việt Nam.
- **Giá bán theo bảng giá gốc**, giá mua mẫu bằng 72% giá bán (làm tròn) để có biên lợi nhuận thực tế.
- **Tồn kho thật:** phiếu nhập kho (theo mẻ ≤300 dòng) vào Kho Cách Ly → duyệt lô (`Pharma Batch Release`) → chuyển kho bán hàng; 1.597 lô có hạn dùng và 21 số sê-ri thiết bị.
- **Phủ thuốc trong ảnh đơn mẫu OCR:** mọi dòng thuốc đã phiên âm tại `docs/samples/ocr_prescriptions.json` đều có mặt hàng khớp trong danh mục (kiểm chứng bằng test `test_sample_prescription_drugs_are_in_catalog`), sẵn sàng để chạy thử Quét đơn AI bằng ảnh gốc upload qua portal.

Seeder **idempotent** (chạy lại không nhân đôi dữ liệu). Chạy lại thủ công khi cần:

```bash
bench --site pharma.localhost execute pharma_supply_chain.demo_catalog.seed_demo_catalog
```

Tắt dữ liệu mẫu (site thật, tự nhập danh mục):

```bash
bench --site pharma.localhost set-config pharma_seed_demo_catalog_on_install 0
```

Vẫn muốn nhập toàn bộ danh mục quốc gia `ds-thuoc.xlsx` (54k dòng, không có giá/tồn):

```bash
bench --site pharma.localhost set-config pharma_import_full_catalog_on_install 1
bench --site pharma.localhost execute pharma_supply_chain.catalog_import.import_drug_catalog
```

> Seeder chỉ tạo giá và tồn khi công ty mặc định dùng tiền tệ **VND**; nếu không, app vẫn tạo mặt hàng nhưng bỏ qua giá/tồn và ghi cảnh báo.

### Bước 4b (tùy chọn): Bộ demo nâng cao cho `pharma.localhost`

Script `demo_full.seed_all` bổ sung Quầy POS, 5 mặt hàng/lô kịch bản xấu (lô quá hạn, lô Hold, lô cận hạn) và 3 tài khoản RBAC. Script cũng **idempotent**:

```bash
bench --site pharma.localhost execute pharma_supply_chain.demo_full.seed_all

# Kích hoạt bộ quét cảnh báo cận hạn để tạo sẵn Notification Log & ToDo
bench --site pharma.localhost execute pharma_supply_chain.alerts.run_expiry_alert_now
```

**Dữ liệu bổ sung gồm:**
- **5 Mặt hàng & Bảng giá VND:** `PARA-500` (OTC, Batch, `Viên`/`Vỉ=10`/`Hộp=100`), `AMOX-500` (ETC kê đơn, Batch), `IBU-400` (OTC, Batch), `OMRON-BP` (Thiết bị y tế theo Serial `OMRON-001`, `OMRON-002`), `MASK-MED` (Vật tư y tế).
- **6 Lô mẫu:** `BATCH-EXPIRED` (`Quarantine`, quá hạn), `BATCH-HOLD` (`Hold`), `BATCH-NEAR` (`Released`, +20 ngày), `BATCH-FAR` (`Released`, +540 ngày), `BATCH-AMOX-01` (`Released`), `BATCH-IBU-01` (`Released`).
- **3 Tài khoản nghiệp vụ mẫu:** `thukho@pharma.local` (Thủ kho), `duocsi@pharma.local` (Dược sĩ), `quanly@pharma.local` (Quản lý) — xem hoặc tùy chỉnh thông tin khởi tạo tài khoản mẫu tại `pharma_supply_chain/demo_full.py`.

### Bước 5: Cấu hình AI Quét đơn thuốc (Tùy chọn)

- **Chế độ mặc định (`Mock Fallback`):** Không cần cấu hình API key, hệ thống vẫn trích xuất 3 thuốc mẫu, gợi ý lô FEFO và hiển thị cảnh báo tương tác/ETC ổn định kể cả khi không có Internet.
- **Bật `Gemini Live Mode` (`gemini-2.5-flash`):**
  ```bash
  bench --site pharma.localhost set-config gemini_api_key "<YOUR_GEMINI_API_KEY>"
  ```
  *(Đặt lại `""` nếu muốn quay về chế độ `Mock Fallback`.)*
- Ảnh đơn thuốc mẫu để kiểm thử upload nằm tại: `docs/samples/sample_prescription.png`.
- **Công tắc khẩn cấp:** `Pharmacy Settings.enable_ai_scan = 0` sẽ chặn mọi lần quét AI mới (nhập tay của dược sĩ không bị ảnh hưởng) — dùng khi cần dừng tính năng nhanh trong pilot/sự cố, xem runbook tại [docs/ai-go-live.md](docs/ai-go-live.md).
- **Đánh giá chất lượng (không gọi AI ngoài):**
  ```bash
  bench --site pharma.localhost execute pharma_supply_chain.evaluation.run_evaluation
  ```
  Ngưỡng regression và trạng thái ký baseline nằm tại [docs/evaluation-baseline.md](docs/evaluation-baseline.md). Số liệu vận hành (tổng phiên, tỉ lệ lỗi, độ trễ, chi phí Gemini ước tính) lấy qua API `pharma_supply_chain.api.ai_metrics.get_ai_scan_metrics` — payload không chứa dữ liệu bệnh nhân.

### Bước 6: Khởi chạy Server & Truy cập ứng dụng

```bash
bench start
```

*(Nếu chạy bằng Docker devcontainer từ PowerShell trên Windows:)*
```powershell
docker exec -it -w /workspace/development/frappe-bench devcontainer-frappe-1 bench start
```

Sau khi server khởi động trên cổng `8000`, mở trình duyệt và truy cập:
- **Cổng ứng dụng chính (12 màn hình hợp nhất):** `http://pharma.localhost:8000/pharma`
- **Frappe Desk (Admin kỹ thuật):** `http://pharma.localhost:8000/desk/pharma-overview`

Xem kịch bản trình diễn chi tiết từng bước tại [docs/demo-script-10min.md](docs/demo-script-10min.md).

---

## Chạy Bộ Kiểm thử Tự động (Automated Integration Tests)

Dự án đi kèm bộ kiểm thử tích hợp toàn diện (**79 integration tests** trên 4 module) kiểm tra toàn bộ chốt chặn kho/lô, FEFO, RBAC, cảnh báo cận hạn, AI Scan, Khách hàng, Đơn thuốc ETC, quy đổi UOM, POS và hủy/trả hàng:

```bash
# Bật chế độ cho phép chạy test trên site
bench --site pharma.localhost set-config allow_tests true

# Chạy toàn bộ test suite của app
bench --site pharma.localhost run-tests --app pharma_supply_chain

# Chạy riêng bộ test luồng bán hàng / đơn thuốc / khách hàng / POS
bench --site pharma.localhost run-tests --app pharma_supply_chain --module pharma_supply_chain.tests.test_sales_flows
```

*(Nếu chạy bằng Docker devcontainer từ PowerShell trên Windows:)*
```powershell
docker exec -w /workspace/development/frappe-bench devcontainer-frappe-1 bench --site pharma.localhost run-tests --app pharma_supply_chain
```

| Test Suite | Nội dung kiểm thử |
| :--- | :--- |
| `tests/test_sales_flows.py` | Chốt chặn ETC trên POS/Hóa đơn/Scan, thẩm quyền verify `Prescription` & `Prescription Scan` (`Sales User` bị chặn, `Pharma Pharmacist` được duyệt), tách người tạo/người duyệt, CRUD & chống trùng Khách hàng (`api/customers.py`), state machine đơn thuốc (`Reject`/`Reopen`/`Cancel`), nạp đơn vào giỏ POS & chặn lệch SL, quy đổi UOM & gộp dòng, vòng đời `Invoice Draft → Invoiced`, hủy hóa đơn mở lại đơn + audit, trả hàng giữ `Dispensed` + cấu hình quyền trả hàng cho Dược sĩ, AI Scan dùng mock patch (không gọi mạng thật) |
| `tests/test_portal_api.py` | Cờ năng lực RBAC trong `get_portal_bootstrap`, phân quyền API đọc, luồng Nhập kho $\rightarrow$ Duyệt nhả lô (Batch/Non-batch/Serial), đa ĐVT trên PR/POS/Invoice, POS Checkout tự động FEFO, hủy hóa đơn, phân quyền & đồng bộ cờ kho trong `Pharmacy Settings` |
| `tests/test_batch_approval_rbac.py` | Phân quyền Thủ kho vs Quản lý khi nhả/giữ lô, xuất hủy lô hạn chế, thu hồi thuốc khóa bán vĩnh viễn, báo cáo & cảnh báo cận hạn, AI Scan Mock Mode & chốt chặn Dược sĩ xác minh |
| `tests/test_stock_validation.py` | Chặn nhập thẳng vào Kho Bán Hàng, chặn xuất từ Kho Cách Ly, chặn xuất lô hết hạn / chưa nhả / Hold / Recalled, FEFO chọn lô gần hạn nhất, luồng xác minh & cấp phát đơn thuốc, bắt buộc kho trả hàng |

---

## Cấu trúc mã nguồn chính

```text
pharma_supply_chain/
├── docs/
│   ├── demo-script-10min.md            # Kịch bản demo nghiệp vụ chi tiết
│   └── samples/sample_prescription.png # Ảnh đơn thuốc mẫu test AI Scan
├── pharma_supply_chain/
│   ├── api/
│   │   ├── customers.py                # API tìm kiếm, tạo nhanh & quản lý Khách hàng
│   │   ├── portal.py                   # Backend API facade cho 12 màn hình /pharma
│   │   ├── prescription_ai.py          # AI Quét đơn (Gemini Live + Mock Fallback)
│   │   └── selling_guard.py            # Chốt chặn thuốc kê đơn (ETC) dùng chung
│   ├── prescription_state.py           # State machine vòng đời Đơn thuốc
│   ├── public/
│   │   ├── css/pharma_portal.css       # Design System CSS tự chủ (Offline-ready)
│   │   ├── css/pharma_desk.css         # Theme mở rộng cho Frappe Desk
│   │   └── js/pharma_portal/           # 6 module Vanilla JS cho cổng /pharma
│   ├── www/
│   │   ├── pharma.py & pharma.html     # Entry point trang web độc lập /pharma
│   ├── pharma_supply_chain/
│   │   ├── doctype/                    # Pharmacy Settings, Batch Release, Drug Recall, Prescription, Prescription Scan
│   │   ├── report/pharma_batch_balance/# Script Report tồn kho theo lô & hạn dùng
│   │   ├── number_card/                # 3 KPI Number Cards cho Desk Workspace
│   │   └── workspace/pharma_overview/  # Workspace Pharma Overview trên Desk
│   ├── alerts.py                       # Cảnh báo cận hạn 30/60/90 ngày + ToDo
│   ├── batch_actions.py                # API Duyệt nhả lô & Giữ lô
│   ├── batch_controls.py               # Chốt chặn chất lượng & hạn dùng lô
│   ├── dispensing.py                   # Kiểm soát xuất bán thuốc kê đơn (ETC)
│   ├── quality.py                      # Chốt chặn Kho Cách Ly & Kho Trả Hàng
│   ├── setup.py                        # Custom Fields, Role Profiles, Custom DocPerms, Stock Settings FEFO
│   ├── demo_catalog.py                 # Vietnamese catalog (2,280 items) + stock/serial seeder (after_install)
│   ├── demo_full.py                    # Idempotent advanced demo seeder for pharma.localhost
│   └── tests/                          # Automated unit/integration tests
└── .github/workflows/ci.yml            # GitHub Actions CI (Frappe + ERPNext v16)
```

---

## Contributing & CI

- Chạy kiểm tra linter trước khi commit (`ruff`, `ruff-format`, `eslint`, `prettier`):
  ```bash
  cd apps/pharma_supply_chain
  pre-commit install
  pre-commit run --all-files
  ```
- GitHub Actions CI tự động cài đặt `erpnext` (`version-16`) + `pharma_supply_chain` trên site sạch, chạy pre-deploy check (`migrate` + `clear-cache` + `setup.run_pre_deploy_check`, issue #52) rồi chạy toàn bộ bộ kiểm thử tự động.

## License

MIT
