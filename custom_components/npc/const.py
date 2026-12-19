DOMAIN = "npc"

# Config keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_CUSTOMER_ID = "customer_id"
CONF_REGION = "region"
CONF_NGAYDAUKY = "ngaydauky"

# Regions
REGION_HN = "HN"
REGION_NPC = "NPC"
REGION_CPC = "CPC"
REGION_SPC = "SPC"
REGION_HCMC = "HCMC"

# Tiền tố mã khách hàng của từng tổng công ty điện lực.
# Chọn sai khu vực thì đăng nhập và API tra cứu đều hỏng, nên dùng bảng này
# để cảnh báo ngay lúc cấu hình. Tiền tố lạ (không có trong bảng) thì bỏ qua.
CUSTOMER_ID_PREFIX_REGION = {
    "PD": REGION_HN,
    "PE": REGION_HCMC,
    "PA": REGION_NPC,
    "PH": REGION_NPC,
    "PM": REGION_NPC,
    "PN": REGION_NPC,
    "PC": REGION_CPC,
    "PP": REGION_CPC,
    "PQ": REGION_CPC,
    "PB": REGION_SPC,
    "PK": REGION_SPC,
}

# Database path
DB_PATH = "/config/evnvn/evndata.db"

# Scan interval
# EVN chỉ chốt chỉ số mỗi ngày một lần (số của hôm nay lên vào hôm sau), nên
# hỏi dày hơn 1 giờ chỉ tốn request mà không có dữ liệu mới.
SCAN_INTERVAL = 3600  # 1 hour

# Mỗi lần cập nhật chỉ tải lại ngần này ngày gần nhất. Dữ liệu cũ hơn không
# đổi nữa; toàn bộ lịch sử chỉ tải một lần khi database còn rỗng. Giữ vài ngày
# để đón các bản ghi EVN chốt muộn hoặc chốt gộp nhiều ngày.
REFRESH_WINDOW_DAYS = 7

# Thuế GTGT mặc định áp dụng cho hóa đơn tiền điện
THUE_GTGT_MAC_DINH = 0.08

# Bảng biểu giá điện sinh hoạt theo ngày hiệu lực (sắp xếp tăng dần theo tu_ngay).
# Khi EVN đổi giá sau này chỉ cần thêm một mục mới vào cuối danh sách.
# Mỗi mục gồm: ma, ten, tu_ngay (YYYY-MM-DD hoặc None cho biểu gốc), thue, bac.
# Trong "bac": mỗi phần tử là (dinh_muc_kwh, don_gia_chua_vat); dinh_muc_kwh = None
# biểu thị bậc cuối không giới hạn sản lượng.
BIEU_GIA_DIEN = (
    {
        "ma": "sh_6_bac_2025",
        "ten": "Sinh hoạt 6 bậc (trước 01/11/2026)",
        "tu_ngay": None,
        "thue": THUE_GTGT_MAC_DINH,
        "bac": (
            (50, 1984),
            (50, 2050),
            (100, 2380),
            (100, 2998),
            (100, 3350),
            (None, 3460),
        ),
    },
    {
        "ma": "sh_5_bac_2026_11",
        "ten": "Sinh hoạt 5 bậc (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
        "tu_ngay": "2026-11-01",
        "thue": THUE_GTGT_MAC_DINH,
        "bac": (
            (100, 1901),
            (100, 2289),
            (200, 2894),
            (300, 3456),
            (None, 3844),
        ),
    },
)

# Khóa cấu hình loại giá điện & số hộ dùng chung
CONF_LOAI_GIA = "loai_gia"
CONF_SO_HO = "so_ho"
LOAI_GIA_MAC_DINH = "sinh_hoat"
SO_HO_MAC_DINH = 1

# Các kiểu tính tiền điện
KIEU_BAC_THANG = "bac_thang"
KIEU_KHUNG_GIO = "khung_gio"
KIEU_DON_GIA = "don_gia"

# Lưu trữ biểu giá điện & lịch sử
TARIFF_STORAGE_KEY = f"{DOMAIN}.bieu_gia_dien"
TARIFF_STORAGE_VERSION = 1
TARIFF_HISTORY_RETENTION_DAYS = 180

# Khung giờ áp dụng giá điện theo QĐ 963/QĐ-BCT
KHUNG_GIO_MAC_DINH = {
    "cao_diem": ("17:30", "22:30"),  # Thứ Hai – Thứ Bảy (Chủ nhật không có cao điểm)
    "thap_diem": ("00:00", "06:00"),
    "thap_diem_chu_nhat": True,
}

# Danh mục 15 loại giá điện mặc định theo QĐ 2892/QĐ-BCT (hiệu lực 01/11/2026, chưa VAT 8%).
# Mỗi phiên bản đã sắp xếp tăng dần theo "tu_ngay"; dùng list để dễ deepcopy/serialize JSON.
BIEU_GIA_MAC_DINH = {
    "sinh_hoat": {
        "ma": "sinh_hoat",
        "ten": "Sinh hoạt (bậc thang)",
        "kieu": KIEU_BAC_THANG,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "sh_6_bac_2025",
                "ten": "Sinh hoạt 6 bậc (trước 01/11/2026)",
                "tu_ngay": None,
                "thue": THUE_GTGT_MAC_DINH,
                "bac": [
                    [50, 1984],
                    [50, 2050],
                    [100, 2380],
                    [100, 2998],
                    [100, 3350],
                    [None, 3460],
                ],
            },
            {
                "ma": "sh_5_bac_2026_11",
                "ten": "Sinh hoạt 5 bậc (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bac": [
                    [100, 1901],
                    [100, 2289],
                    [200, 2894],
                    [300, 3456],
                    [None, 3844],
                ],
            },
        ],
    },
    "sx_220kv": {
        "ma": "sx_220kv",
        "ten": "Sản xuất – Từ 220 kV trở lên",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "sx_220kv_2026_11",
                "ten": "Sản xuất từ 220 kV (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1771,
                "td": 1101,
                "cd": 3110,
            },
        ],
    },
    "sx_35_220kv": {
        "ma": "sx_35_220kv",
        "ten": "Sản xuất – Trên 35 kV đến dưới 220 kV",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "sx_35_220kv_2026_11",
                "ten": "Sản xuất 35–220 kV (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1792,
                "td": 1123,
                "cd": 3218,
            },
        ],
    },
    "sx_trung_ap": {
        "ma": "sx_trung_ap",
        "ten": "Sản xuất – Trung áp (trên 1 kV đến 35 kV)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "sx_trung_ap_2026_11",
                "ten": "Sản xuất trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1814,
                "td": 1166,
                "cd": 3348,
            },
        ],
    },
    "sx_ha_ap": {
        "ma": "sx_ha_ap",
        "ten": "Sản xuất – Hạ áp (đến 1 kV)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "sx_ha_ap_2026_11",
                "ten": "Sản xuất hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1966,
                "td": 1274,
                "cd": 3586,
            },
        ],
    },
    "kd_luu_tru_trung_ap": {
        "ma": "kd_luu_tru_trung_ap",
        "ten": "Kinh doanh – Lưu trú du lịch (Trung áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_luu_tru_trung_ap_2026_11",
                "ten": "Lưu trú du lịch trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1814,
                "td": 1166,
                "cd": 3348,
            },
        ],
    },
    "kd_luu_tru_ha_ap": {
        "ma": "kd_luu_tru_ha_ap",
        "ten": "Kinh doanh – Lưu trú du lịch (Hạ áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_luu_tru_ha_ap_2026_11",
                "ten": "Lưu trú du lịch hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 1966,
                "td": 1274,
                "cd": 3586,
            },
        ],
    },
    "kd_sac_xe_trung_ap": {
        "ma": "kd_sac_xe_trung_ap",
        "ten": "Kinh doanh – Sạc xe điện (Trung áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_sac_xe_trung_ap_2026_11",
                "ten": "Sạc xe điện trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 2549,
                "td": 1534,
                "cd": 3758,
            },
        ],
    },
    "kd_sac_xe_ha_ap": {
        "ma": "kd_sac_xe_ha_ap",
        "ten": "Kinh doanh – Sạc xe điện (Hạ áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_sac_xe_ha_ap_2026_11",
                "ten": "Sạc xe điện hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 2700,
                "td": 1620,
                "cd": 4212,
            },
        ],
    },
    "kd_khac_trung_ap": {
        "ma": "kd_khac_trung_ap",
        "ten": "Kinh doanh – Hoạt động kinh doanh khác (Trung áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_khac_trung_ap_2026_11",
                "ten": "Kinh doanh khác trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 2829,
                "td": 1577,
                "cd": 4924,
            },
        ],
    },
    "kd_khac_ha_ap": {
        "ma": "kd_khac_ha_ap",
        "ten": "Kinh doanh – Hoạt động kinh doanh khác (Hạ áp)",
        "kieu": KIEU_KHUNG_GIO,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "kd_khac_ha_ap_cu",
                "ten": "Kinh doanh hạ áp cũ (trước 01/11/2026)",
                "tu_ngay": None,
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 3152,
                "td": None,
                "cd": None,
            },
            {
                "ma": "kd_khac_ha_ap_2026_11",
                "ten": "Kinh doanh khác hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "bt": 3089,
                "td": 1880,
                "cd": 5313,
            },
        ],
    },
    "hcsn_y_te_giao_duc_trung_ap": {
        "ma": "hcsn_y_te_giao_duc_trung_ap",
        "ten": "HCSN – Khám chữa bệnh & giáo dục (Trung áp trở lên)",
        "kieu": KIEU_DON_GIA,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "hcsn_y_te_giao_duc_trung_ap_2026_11",
                "ten": "HCSN y tế & giáo dục trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "don_gia": 1901,
            },
        ],
    },
    "hcsn_y_te_giao_duc_ha_ap": {
        "ma": "hcsn_y_te_giao_duc_ha_ap",
        "ten": "HCSN – Khám chữa bệnh & giáo dục (Hạ áp)",
        "kieu": KIEU_DON_GIA,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "hcsn_y_te_giao_duc_ha_ap_2026_11",
                "ten": "HCSN y tế & giáo dục hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "don_gia": 2030,
            },
        ],
    },
    "hcsn_chieu_sang_trung_ap": {
        "ma": "hcsn_chieu_sang_trung_ap",
        "ten": "HCSN – Chiếu sáng công cộng & đơn vị HCSN (Trung áp trở lên)",
        "kieu": KIEU_DON_GIA,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "hcsn_chieu_sang_trung_ap_2026_11",
                "ten": "HCSN chiếu sáng & đơn vị HCSN trung áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "don_gia": 2095,
            },
        ],
    },
    "hcsn_chieu_sang_ha_ap": {
        "ma": "hcsn_chieu_sang_ha_ap",
        "ten": "HCSN – Chiếu sáng công cộng & đơn vị HCSN (Hạ áp)",
        "kieu": KIEU_DON_GIA,
        "mac_dinh": True,
        "phien_ban": [
            {
                "ma": "hcsn_chieu_sang_ha_ap_cu",
                "ten": "HCSN chiếu sáng & đơn vị HCSN hạ áp cũ (trước 01/11/2026)",
                "tu_ngay": None,
                "thue": THUE_GTGT_MAC_DINH,
                "don_gia": 2226,
            },
            {
                "ma": "hcsn_chieu_sang_ha_ap_2026_11",
                "ten": "HCSN chiếu sáng & đơn vị HCSN hạ áp (QĐ 2892/QĐ-BCT, từ 01/11/2026)",
                "tu_ngay": "2026-11-01",
                "thue": THUE_GTGT_MAC_DINH,
                "don_gia": 2181,
            },
        ],
    },
}