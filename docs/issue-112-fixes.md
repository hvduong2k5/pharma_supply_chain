# Xử lý lỗi #112: quyền đơn thuốc, xóa mặt hàng, tạo nhà cung cấp, ghi chú tồn kho

## Quyền xem đơn thuốc cho Quản lý/Admin

- Nguyên nhân: Custom DocPerm cũ trên DocType `Prescription` chỉ có
  Pharma Pharmacist + System Manager; khi đã có Custom DocPerm, Frappe
  dùng chúng thay cho quyền chuẩn nên Sales Manager (dù DocPerm chuẩn
  cho đọc) bị từ chối ở `list_prescriptions`.
- Sửa: `setup_pharma_defaults()` (chạy qua `after_migrate`) cấp lại
  Custom DocPerm đọc đơn thuốc cho Sales Manager, Sales Master Manager
  và Sales User; thêm Sales Master Manager vào quyền chuẩn của DocType,
  vào `SELL_ROLES` (hiển thị điều hướng POS/đơn thuốc) và nhóm được hủy
  hóa đơn. Người dùng chỉ có role System Manager cũng được kiểm thử
  xem danh sách + chi tiết đơn thuốc qua Portal API.

## Xóa thuốc/vật tư trong danh mục

- API `delete_catalog_item` (POST): chỉ Stock Manager/Item Manager/
  System Manager và có quyền Item > delete; từ chối khi mặt hàng còn
  tồn kho (tổng Bin khác 0) hoặc đang được chứng từ tham chiếu
  (hướng dẫn vô hiệu hóa thay thế).
- Giao diện danh mục thuốc có nút **Xóa** cạnh Chi tiết (chỉ hiện với
  quyền quản lý mặt hàng), kèm modal xác nhận và thông báo lỗi rõ ràng.

## Thêm nhà cung cấp cho thủ kho

- Capability `can_create_supplier` chuyển sang ma trận role
  `SUPPLIER_CREATE_ROLES` (gồm Stock User) thay vì chỉ dựa DocPerm;
  `create_supplier` bỏ lớp kiểm tra DocPerm trùng lặp để role matrix
  là cổng duy nhất.
- `setup_pharma_defaults()` cấp Custom DocPerm tạo Supplier cho
  Stock User để `doc.insert()` qua được kiểm tra quyền của ERPNext.

## Bộ chọn thuốc đồng nhất + ghi chú tồn kho đỏ

- Picker thuốc dùng chung (đơn thuốc + đối chiếu khi quét đơn) chuyển
  từ danh sách nút bấm sang mẫu như lập hóa đơn: ô tìm kiếm trên,
  dropdown chọn bên dưới; input ẩn giữ nguyên lớp cũ để logic thu thập
  không đổi.
- Ghi chú tồn kho đổi wording thành **"Tồn kho: X"**, đặt trước ô chọn,
  tô đỏ đậm, áp dụng thống nhất tại: lập hóa đơn bán hàng, tạo đơn
  thuốc, đối chiếu khi quét đơn và phiếu nhập kho (kèm hậu tố trong
  từng option). Ghi chú thuần thông tin, không đi vào dữ liệu chứng từ.
