# POS chỉ hiện hàng còn tồn + ghi nhận thanh toán bằng Payment Entry (#88, #95)

## #88 — POS catalog chỉ gồm hàng còn tồn khả dụng

- `get_pos_catalog()` (api/portal.py) tính tồn bán được tại kho bán hàng đã
  cấu hình cho từng mặt hàng rồi **loại khỏi danh sách** khi
  `available_qty <= 0`. Tồn khả dụng dùng đúng định nghĩa FEFO: lô
  `Released`, chưa hết hạn, trừ lượng giữ chỗ; hàng Serial đếm Serial
  `Active` (không còn dùng danh sách bị cắt 20 để suy ra số lượng).
  Mặt hàng ngừng kinh doanh (`disabled`) vẫn bị loại như trước.
- Giao diện POS lọc phòng vệ lần nữa trước khi tìm kiếm/lọc nhóm
  (OTC/ETC/Thiết bị) để danh sách đã tải cũ cũng không hiện hàng hết tồn.
  Thẻ hết hàng không còn được render.
- Kiểm tra tồn vẫn giữ ở hai lớp sau đó: thêm vào giỏ (đã có) và
  recheck máy chủ tại `pos_checkout` — cộng dồn nhu cầu theo đơn vị tồn
  cho từng mặt hàng trong giỏ rồi so với tồn khả dụng hiện thời; thiếu
  thì từ chối thanh toán kèm số còn lại. Submit hóa đơn vẫn chịu
  validation tồn của ERPNext như lớp cuối.

## #95 — Ghi nhận thanh toán bằng Payment Entry

- API `get_invoice_payment_options(invoice)`: trả số còn nợ hiện tại,
  tiền tệ, danh sách Mode of Payment đang bật và tài khoản
  Cash/Bank chi tiết cùng công ty + cùng tiền tệ để chọn tài khoản nhận.
- API `record_sales_invoice_payment(invoice, amount, mode_of_payment,
  paid_to, posting_date, remarks, request_id)` (POST, quyền
  Payment Entry > create):
  - Chặn hóa đơn nháp, đã hủy, hóa đơn trả hàng, đã trả đủ; chặn số
    tiền ≤ 0 hoặc vượt số còn nợ; validate Mode of Payment tồn tại.
  - Tài khoản nhận tiền được validate cùng công ty, tài khoản chi tiết,
    chưa vô hiệu hóa, cùng tiền tệ với hóa đơn. Bỏ trống thì tự chọn
    mặc định theo công ty (cash/bank theo phương thức) hoặc tài khoản
    Cash/Bank phù hợp đầu tiên.
  - Tạo Payment Entry bằng `get_payment_entry("Sales Invoice", ...)`
    theo quy trình chuẩn ERPNext (Receive, tham chiếu đúng hóa đơn),
    ghi nhận đủ hoặc một phần rồi Submit. Trạng thái/số dư hóa đơn luôn
    do ERPNext tính từ `outstanding_amount` sau khi ghi sổ — không tự
    gán `Paid`.
  - Chống ghi nhận trùng: giao diện gửi `request_id` duy nhất cho mỗi
    lần mở biểu mẫu; marker được lưu vào `remarks` sau submit (ERPNext
    tự sinh lại remarks khi validate), lần gửi trùng cùng request_id
    bị từ chối. Số nợ đã giảm sau thanh toán thành công cũng chặn các
    lần gửi lặp thông thường.
- Giao diện: nút **Thanh toán** chỉ hiện trên hóa đơn đã gửi còn nợ với
  người dùng có quyền tạo Payment Entry (capability
  `can_record_payment`); biểu mẫu xác nhận gồm số tiền (mặc định = còn
  nợ), phương thức và tài khoản nhận tiền. Thao tác hủy hóa đơn giữ
  nguyên theo quyền hiện hành.

## Kiểm tra

```bash
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_pos_payment
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_sales_flows
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_portal_api
```

Bao phủ: POS không hiện hàng hết tồn/Hold/disabled, hiện Serial theo số
Active, checkout thành công và bị chặn khi tồn thay đổi; thanh toán đủ
(ERPNext chuyển Paid), thanh toán một phần còn nợ đúng, chặn nháp/đã
hủy/đã trả đủ, validate tiền/tài khoản/tiền tệ, chống trùng request_id,
và RBAC người không có quyền tạo Payment Entry.
