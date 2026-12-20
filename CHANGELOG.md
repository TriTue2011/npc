# Changelog

## 2026.12.5 (2026-12-20)

- Bớt nhật ký: các dòng chẩn đoán lịch cắt điện (`npc detail ...`, `npc lich cat dien ...`) chuyển từ WARNING xuống DEBUG; lỗi thật vẫn là WARNING.
- Nhớ kết quả đọc chi tiết tin ngừng điện theo id tin, không gọi lại API chi tiết cho cùng tin ở mỗi chu kỳ cập nhật.

## 2026.12.4 (2026-12-19)

- Cải thiện giao diện **EVN Monitor (WebUI) trên điện thoại** (360–414px, chế độ tối và các chủ đề sáng):
  - **Hàng nút dưới bộ chọn tự xuống dòng gọn gàng**: thông tin chu kỳ chiếm trọn 1 hàng; nút «Cấu hình chu kỳ» luôn hiển thị đủ chữ (không cắt, không ẩn chữ thành icon) và ô chọn chủ đề tự xuống dòng khi hẹp (`min-width: 180px`, `min-height: 44px`).
  - **Đồng bộ bộ chọn năm & tháng**: hiển thị nhãn `Năm YYYY` / `Tất cả các năm` khớp trạng thái lọc `currentYear`; tự chuyển về năm có dữ liệu gần nhất khi đổi công tơ; sửa lỗi lọc năm cũ bị gán nhầm nhãn «Kỳ này» của năm hiện tại; truyền đủ mảng tháng để thẻ thứ 4 vẫn so sánh được với kỳ trước; sửa click biểu đồ/thẻ khi đang xem «Tất cả các năm».
  - **Rõ nghĩa so sánh trên thẻ tổng quan**: ghi rõ đơn vị và mốc (`kWh/ngày (...) so với kỳ trước`), tách `Thấp nhất` / `Cao nhất` / `TB ngày`, sửa lại màu tăng tiêu thụ (đỏ) và giảm tiêu thụ (xanh), chuyển lưới sang 1 cột dưới `640px`.
  - **Định dạng số kiểu Việt Nam thống nhất** (`window.VNFormat`): dấu phẩy thập phân, dấu chấm hàng nghìn (ví dụ `202,9`, `378,17`, `546.035`), không bị `-0,0`, thống nhất đơn vị `VND` (bỏ `VNĐ`) trên toàn WebUI, biểu đồ và bảng chi tiết.
  - **Chữ dễ đọc (`>= 14px`) & vùng bấm chạm (`>= 44px`)**, thêm trạng thái rỗng/lỗi kèm nút «Thử lại» (`#appStatusBanner`), thanh tải nổi ở đầu màn hình (`#mainLoader`), guard khi Chart.js không tải được, tắt animation nặng trên di động và bỏ liên kết `manifest.webmanifest` gây lỗi 404 console.
  - **Tải nhanh hơn & hết ghi đè biểu đồ**: gọi song song 3 API bằng `Promise.all`, bỏ `setTimeout(500)` khởi động và bỏ `setTimeout(1000)` ghi đè biểu đồ ngày sau khi tải trang.
  - Việt hóa nhãn chủ đề, ô tìm kiếm, bảng chi tiết, modal cấu hình và bổ sung bộ kiểm thử tự động `tests/test_webui_mobile_ui.py`; nâng `manifest.json` lên `2026.12.4`.

## 2026.12.3 (2026-12-19)

- Đồng bộ **một nguồn tính giá điện** giữa cảm biến custom và giao diện EVN Monitor (WebUI): tách lõi tính chung (`tinh_tien_ky_cong_to`, `tinh_ky_hien_tai_cong_to`, `tinh_chi_phi_theo_ngay`) trong `utils.py` và nối `sensor.py` dùng chung.
- Cập nhật HTTP API (`views.py`): thêm endpoint `/api/npc/current-period/{account}`; `/api/npc/daily/{account}` trả tiền điện từng ngày, tiền lũy kế kỳ, tiêu thụ lũy kế kỳ, đơn giá TB và mã kỳ theo đúng loại giá/phiên bản ngày/VAT/số hộ; `/api/npc/monthly/{account}` giữ nguyên tiền hóa đơn EVN đã chốt (không ghi `0` giả cho dòng `NULL`) và kèm `current_period`/`tariff_info`; `/api/npc/options` bổ sung `ngaydauky`, `loai_gia`, `so_ho`.
- Xóa sạch bảng giá 6 bậc cũ (`1984/2050/2380/2998/3350/3460`) và VAT cứng `8%` trong WebUI JS (`data.js`, `main.js`, `charts.js`); hiển thị trực tiếp số tiền từ server cho «Kỳ này», bảng chi tiết ngày và tooltip biểu đồ.
- Bổ sung bộ test `tests/test_webui_api_gia_dien.py` (sinh hoạt, kinh doanh `kd_khac_ha_ap`, kỳ vắt `01/11`, tùy chỉnh VAT/số hộ, hóa đơn `monthly_bill`, chống hồi quy JS) và nâng phiên bản `manifest.json` lên `2026.12.3`.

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
