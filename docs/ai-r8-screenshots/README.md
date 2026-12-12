# AI-R8 (#103) — ảnh chụp từng bước (dữ liệu demo tổng hợp, Mock Fallback)

Chụp từ site demo với dữ liệu giả lập (không chứa thông tin bệnh nhân thật;
tên hiển thị là dữ liệu mẫu của Mock Fallback).

1. `1-step1-create-session.png` — Tạo phiên quét mới: tên bệnh nhân để trống, chỉ bắt buộc tệp đơn riêng tư + đồng ý xử lý.
2. `2-step2-ocr-review.png` — Bước Kiểm tra OCR (RXSCAN-00010): stepper 5 bước, banner đánh giá tương tác, khối tên bệnh nhân (confidence/trang/bbox), ảnh/PDF đơn gốc cạnh từng dòng.
3. `3-step3-matching.png` — Bước Đối chiếu thuốc (RXSCAN-00011): thuốc trên đơn tách riêng thuốc cấp phát, ứng viên kèm nguồn/tồn/FEFO và dropdown chọn do dược sĩ quyết định.
4. `4-step4-safety-review.png` — Bước Rà soát an toàn (RXSCAN-00012): findings từ rule/evidence đã duyệt + ghi chú RAG chỉ là tham khảo.
5. `5-step5-ready-confirm.png` — Bước Xác nhận & chứng từ (RXSCAN-00013): sẵn sàng xác minh để tạo Prescription/Hóa đơn.
