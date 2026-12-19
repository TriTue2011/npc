## ❓ Nhóm Support:
- Zalo: https://zalo.me/g/alvkgn274
- Telegram: https://t.me/smarthomeblack

---

# 🔌 EVN VN Electricity MQTT Bridge

---

## 🚀 Cách sử dụng

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TriTue2011&repository=npc)

- Tải về sau đó khởi động lại Home Assistant
- Vào Thiết Bị Thêm EVN VN, Điền Tên Đăng Nhập, Mật Khẩu, Mã Khách Hàng Trên Ứng Dụng EVN(Ứng dụng mới dùng chung cho toàn bộ khu vực)

<img title="EVNVN VN" src="https://raw.githubusercontent.com/TriTue2011/npc/refs/heads/main/1.png" width="100%"></img>

<img title="EVNVN VN" src="https://raw.githubusercontent.com/TriTue2011/npc/refs/heads/main/2.png" width="100%"></img>

<img title="EVNVN VN" src="https://raw.githubusercontent.com/TriTue2011/npc/refs/heads/main/3.png" width="100%"></img>

<img title="EVNVN VN" src="https://raw.githubusercontent.com/TriTue2011/npc/refs/heads/main/4.png" width="100%"></img>

## ⚡ Biểu giá điện

Tích hợp nạp sẵn **15 loại biểu giá** bán lẻ điện theo **QĐ 2892/QĐ-BCT** (hiệu lực từ **01/11/2026**, đơn giá đ/kWh **chưa gồm VAT 8%**).

### Sinh hoạt (bậc thang)

| Bậc | Sản lượng (kWh) | Đơn giá (đ/kWh) |
| --- | --- | ---: |
| Bậc 1 | 0–100 | 1.901 |
| Bậc 2 | 101–200 | 2.289 |
| Bậc 3 | 201–400 | 2.894 |
| Bậc 4 | 401–700 | 3.456 |
| Bậc 5 | ≥ 701 | 3.844 |

- **Biểu cũ 6 bậc** (áp dụng trước **01/11/2026**) vẫn được giữ để tính đúng các kỳ trước mốc đổi giá: `50×1.984 · 50×2.050 · 100×2.380 · 100×2.998 · 100×3.350 · ≥401: 3.460` (đ/kWh, chưa gồm VAT 8%).
- **Hộ sinh hoạt** (kể cả công tơ 1 pha hay 3 pha / công tơ điện tử 3 giá) vẫn tính theo biểu bậc thang sinh hoạt.

### Sản xuất & Kinh doanh (theo khung giờ)

| Nhóm / Cấp điện áp | Bình thường (đ/kWh) | Thấp điểm (đ/kWh) | Cao điểm (đ/kWh) |
| --- | ---: | ---: | ---: |
| Sản xuất – Từ 220 kV trở lên | 1.771 | 1.101 | 3.110 |
| Sản xuất – Trên 35 kV đến dưới 220 kV | 1.792 | 1.123 | 3.218 |
| Sản xuất – Trung áp (trên 1 kV đến 35 kV) | 1.814 | 1.166 | 3.348 |
| Sản xuất – Hạ áp (đến 1 kV) | 1.966 | 1.274 | 3.586 |
| Kinh doanh – Lưu trú du lịch (Trung áp) | 1.814 | 1.166 | 3.348 |
| Kinh doanh – Lưu trú du lịch (Hạ áp) | 1.966 | 1.274 | 3.586 |
| Kinh doanh – Sạc xe điện (Trung áp) | 2.549 | 1.534 | 3.758 |
| Kinh doanh – Sạc xe điện (Hạ áp) | 2.700 | 1.620 | 4.212 |
| Kinh doanh – Hoạt động kinh doanh khác (Trung áp) | 2.829 | 1.577 | 4.924 |
| Kinh doanh – Hoạt động kinh doanh khác (Hạ áp)* | 3.089 | 1.880 | 5.313 |

\* Giá cũ trước **01/11/2026** đã kiểm cho **Kinh doanh – Hoạt động kinh doanh khác (Hạ áp)**: `3.152 đ/kWh` (chưa gồm VAT 8%).

### Hành chính sự nghiệp (đơn giá)

| Nhóm / Cấp điện áp | Đơn giá (đ/kWh) |
| --- | ---: |
| Khám chữa bệnh & giáo dục (Trung áp trở lên) | 1.901 |
| Khám chữa bệnh & giáo dục (Hạ áp) | 2.030 |
| Chiếu sáng công cộng & đơn vị HCSN (Trung áp trở lên) | 2.095 |
| Chiếu sáng công cộng & đơn vị HCSN (Hạ áp)* | 2.181 |

\* Giá cũ trước **01/11/2026** đã kiểm cho **Chiếu sáng công cộng & đơn vị HCSN (Hạ áp)**: `2.226 đ/kWh` (chưa gồm VAT 8%).

### Khung giờ áp dụng (theo QĐ 963/QĐ-BCT)

- **Giờ cao điểm**: `17:30–22:30` từ Thứ Hai đến Thứ Bảy (**Chủ nhật không có giờ cao điểm**).
- **Giờ thấp điểm**: `00:00–06:00` (mặc định áp dụng mọi ngày; có tùy chọn tắt giờ thấp điểm vào Chủ nhật).
- **Giờ bình thường**: các khung giờ còn lại.

### Quy tắc tính kỳ vắt qua ngày đổi giá

- **Sinh hoạt bậc thang**: chia sản lượng theo tỷ lệ số ngày của từng giai đoạn; định mức mỗi bậc = `định mức gốc × số hộ × (số ngày phần đó / tổng số ngày cả kỳ)`; làm tròn kWh, định mức và thuế VAT đến đồng (`ROUND_HALF_UP`).
- **Loại không bậc thang (Kinh doanh, Sản xuất, HCSN)**: ưu tiên chia sản lượng theo **chỉ số chốt tại ngày đổi giá** nếu có trong dữ liệu ngày, nếu không thì chia theo tỷ lệ số ngày. Công tơ chỉ có tổng sản lượng dùng giá giờ bình thường; công tơ 3 giá (`BT`/`TĐ`/`CĐ` từ HCMC/SPC) tính theo từng khung giờ.

### Cấu hình trong Home Assistant

- **Cài đặt công tơ**: chọn **Ngày đầu kỳ**, **Loại biểu giá** (mặc định `Sinh hoạt`), và **Số hộ dùng chung** (mặc định `1`, dùng để nhân định mức bậc thang).
- **Chỉnh sửa biểu giá dùng chung**: mỗi loại giá chỉ hiển thị **1 biểu hiện hành**. Khi EVN đổi giá, chỉ cần bấm sửa loại đó, nhập giá mới và **Ngày áp dụng** (mặc định hôm nay) — tích hợp tự giữ lịch sử giá cũ ở hậu trường để tính đúng các kỳ vắt qua ngày đổi giá và tự dọn lịch sử quá **180 ngày**.
- **Thêm loại giá tùy chỉnh**: hỗ trợ cả 3 kiểu (`bậc thang`, `theo khung giờ`, `đơn giá`). Với kiểu bậc thang, nhập dạng văn bản `100:1901, 200:2289, 400:2894, 700:3456, :3844`.
- **Cài đặt khung giờ**: bật/tắt áp dụng giờ thấp điểm vào Chủ nhật.
- Dữ liệu biểu giá được lưu trong **Storage của Home Assistant**, không bị ghi đè khi cập nhật tích hợp.

## ❤️ Đóng góp

Nếu bạn có câu hỏi hoặc muốn cải tiến, hãy mở [Issue](https://github.com/TriTue2011/npc/issues) hoặc gửi PR.

---

## 📜 License

MIT License.
