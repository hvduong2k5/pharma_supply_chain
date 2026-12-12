# Hóa đơn: kho bán đã cấu hình + tìm thuốc theo tồn khả dụng (#92, #93)

## #92 — Chỉ xuất từ kho bán hàng đã cấu hình

- `Pharmacy Settings.sales_warehouse` là nguồn sự thật duy nhất. Helper
  `_warehouse_validation_state()` trong `api/portal.py` xác thực kho: đã
  cấu hình, tồn tại, là kho chi tiết (không phải kho tổng/nhóm), không bị
  cấm bán (`pharma_is_restricted_for_sale`), không disabled, và cùng công
  ty với các kho đã cấu hình khác/Global Defaults.
- API `get_sales_warehouse_config` trả trạng thái hợp lệ + lý do để biểu
  mẫu khóa/lưu và hướng dẫn Quản lý mở Cài đặt kho khi cấu hình sai.
- `create_sales_invoice` từ chối payload/header hoặc từng dòng gửi kho
  khác kho đã cấu hình (kể cả gọi API trực tiếp), đồng thời từ chối
  company lệch với công ty của kho. Mọi dòng hóa đơn luôn ghi kho đã cấu
  hình. Biểu mẫu Portal hiển thị kho dạng khóa-chọn (disabled) và đọc lại
  cấu hình mỗi lần mở biểu mẫu, nên đổi cấu hình không dùng giá trị cũ.

## #93 — Tìm thuốc có tồn khi lập hóa đơn

- `list_items` bổ sung `available_qty` bán được tại kho bán đã cấu hình:
  theo FEFO (lô Released, chưa hết hạn, tồn vật lý trừ giữ chỗ) cho hàng
  quản lý lô; tồn Bin trừ giữ chỗ cho hàng thường; số Serial Active cho
  hàng quản lý Serial. `sales_qty` cũ (tồn vật lý) vẫn giữ nguyên.
- API `search_invoice_items(search, limit, start)` tìm theo mã/tên/hoạt
  chất/registration trên toàn danh mục có phân trang, chỉ trả item còn
  `available_qty > 0`, kèm `sell_rate`, UOM, FEFO batch. Quét ứng viên có
  giới hạn (tối đa 500) để tránh tải toàn bộ danh mục 54k.
- Trên biểu mẫu, mỗi dòng có ô tìm kiếm nối API trên (debounce), danh
  sách chọn chỉ gồm hàng còn tồn, và ghi chú đỏ "Còn X khả dụng tại kho
  bán" cạnh bộ chọn — ghi chú thuần hiển thị: không tạo dòng hàng, không
  gửi vào payload hóa đơn, không ảnh hưởng tổng tiền. Đổi thuốc/kho
  (kho luôn là kho đã cấu hình) cập nhật ghi chú; kết quả rỗng và lỗi tải
  đều có trạng thái rõ trên giao diện.
- Kiểm tra tồn phía máy chủ khi lưu/submit vẫn giữ nguyên (ERPNext +
  các gate tồn/lô/ETC hiện hành) cho trường hợp tồn thay đổi sau tìm kiếm.

## Kiểm tra

```bash
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_invoice_warehouse_picker
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_portal_api
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_sales_flows
```

Bao phủ: kho hợp lệ, kho cách ly/thu hồi, kho khác công ty, kho tổng,
chưa cấu hình, payload header/dòng/company giả mạo; tìm hàng còn/hết tồn,
lô Hold/hết hạn, Serial, phân trang vượt 100 item, item disabled, và
field ghi chú tồn không cộng vào tổng tiền.
