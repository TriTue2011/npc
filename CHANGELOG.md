# Changelog

## 2026.12.1 (2026-12-19)

- Nạp sẵn **15 loại biểu giá điện** hiện hành theo **QĐ 2892/QĐ-BCT** (hiệu lực từ 01/11/2026, chưa gồm VAT 8%) cùng lịch sử giá cũ đã kiểm chứng (Sinh hoạt 6 bậc, Kinh doanh khác hạ áp, HCSN chiếu sáng & đơn vị HCSN hạ áp).
- Hỗ trợ khung giờ theo **QĐ 963/QĐ-BCT** (cao điểm `17:30–22:30` Thứ Hai–Thứ Bảy, thấp điểm `00:00–06:00`, có tùy chọn tắt thấp điểm Chủ nhật) và lưu/tính sản lượng 3 giá `BT/TĐ/CĐ` cho công tơ HCMC/SPC.
- Chuẩn hóa quy tắc chia kỳ đổi giá & làm tròn theo bảng kê thực tế của EVN: sinh hoạt chia sản lượng/định mức theo tổng số ngày cả kỳ, loại không bậc thang ưu tiên chỉ số chốt tại ngày đổi giá, làm tròn kWh, định mức và thuế VAT bằng `Decimal` + `ROUND_HALF_UP` đến đồng.
- Lưu trữ biểu giá dùng chung qua Home Assistant Storage (`tariff_store.py`), không ghi đè dữ liệu người dùng khi nâng cấp, áp dụng ngay khi lưu.
- Nâng cấp Options Flow: chọn loại giá & số hộ dùng chung cho từng công tơ; chỉnh sửa trực tiếp 1 biểu hiện hành kèm «Ngày áp dụng» (tự giữ lịch sử cũ ở hậu trường và tự dọn lịch sử quá 180 ngày); thêm/xóa loại giá tùy chỉnh (3 kiểu: bậc thang, khung giờ, đơn giá); tùy chọn thấp điểm Chủ nhật.
- Bổ sung script đối chiếu `scripts/doi_chieu_hoa_don.py` (hỗ trợ `--loai-gia`, `--tu-chon-bieu`, chỉ số chốt, chẩn đoán top 5 loại giá) và bộ test tự động (`tests/test_tinh_tien_dien.py`, `tests/test_bieu_gia_va_options.py`).
- Cập nhật `README.md` mục «Biểu giá điện», song ngữ `vi.json` / `en.json` và nâng phiên bản `custom_components/npc/manifest.json` lên `2026.12.1`.

## 2026.11.8 (2026-11-08)

- Cập nhật state cảm biến lịch cắt điện liệt kê mọi đợt cắt điện trong cùng ngày.

## 2026.11.7 (2026-11-07)

- State cảm biến lịch cắt điện lấy đợt sớm nhất (ngày, giờ bắt đầu).
- Trích xuất khu vực và lý do ngắn từ mẫu thông báo mới.
