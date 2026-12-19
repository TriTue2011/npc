"""Test tính tiền điện (bậc thang, khung giờ, đơn giá) và tích hợp sensor.py.

Bao gồm:
1. Biểu cũ 6 bậc (trước 01/11/2026).
2. Biểu mới 5 bậc (QĐ 2892/QĐ-BCT, từ 01/11/2026) và mặc định date.today().
3. Kỳ vắt qua mốc đổi giá 01/11/2026 (kể cả BỔ SUNG 4A & 4B).
4. Đầu vào đặc biệt, fallback chia theo ngày, mở rộng bảng biểu.
5. Đầy đủ 15 loại giá trong BIEU_GIA_MAC_DINH (khung giờ & đơn giá).
6. Hàm xac_dinh_khung_gio (QĐ 963/QĐ-BCT), so_ho và lay_san_luong_khung_gio.
7. Tích hợp 4 vị trí gọi _tinh_tien_ky trong sensor.py.

Dữ liệu thông thường hoàn toàn tự tạo; riêng 2 bộ số công khai ở 4A/4B
chỉ dùng số liệu, không kèm tên hay mã khách hàng.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sqlite3
import sys
import tempfile
import types
import unittest
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from unittest import mock

import pytest

NPC_DIR = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "npc"
PKG_NAME = "npc_gia_dien_test_pkg"


def _load_npc_modules():
    """Load const.py, utils.py, sensor.py thật dưới package test riêng.

    Lưu và khôi phục sys.modules['homeassistant*'] để không ghi đè stub
    của các file test khác khi chạy pytest chung.
    """
    ha_names = [
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.sensor",
        "homeassistant.const",
        "homeassistant.helpers",
        "homeassistant.helpers.update_coordinator",
        "homeassistant.util",
        "homeassistant.util.dt",
    ]
    saved = {name: sys.modules.get(name) for name in ha_names}

    ha = types.ModuleType("homeassistant")
    ha.__path__ = []
    ha_components = types.ModuleType("homeassistant.components")
    ha_components.__path__ = []
    ha_sensor = types.ModuleType("homeassistant.components.sensor")

    class SensorEntity:
        pass

    ha_sensor.SensorEntity = SensorEntity
    ha_const = types.ModuleType("homeassistant.const")
    ha_const.STATE_UNKNOWN = "unknown"
    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []
    ha_upd = types.ModuleType("homeassistant.helpers.update_coordinator")

    class CoordinatorEntity:
        def __init__(self, coordinator, *args, **kwargs):
            self.coordinator = coordinator

    ha_upd.CoordinatorEntity = CoordinatorEntity
    ha_util = types.ModuleType("homeassistant.util")
    ha_util.__path__ = []
    ha_dt = types.ModuleType("homeassistant.util.dt")
    ha_dt.now = lambda tz=None: datetime(2026, 11, 20, 8, 0, 0)

    stubs = {
        "homeassistant": ha,
        "homeassistant.components": ha_components,
        "homeassistant.components.sensor": ha_sensor,
        "homeassistant.const": ha_const,
        "homeassistant.helpers": ha_helpers,
        "homeassistant.helpers.update_coordinator": ha_upd,
        "homeassistant.util": ha_util,
        "homeassistant.util.dt": ha_dt,
    }

    try:
        sys.modules.update(stubs)
        pkg = types.ModuleType(PKG_NAME)
        pkg.__path__ = [str(NPC_DIR)]
        sys.modules[PKG_NAME] = pkg

        modules = {}
        for mod_name in ("const", "utils", "sensor"):
            full_name = f"{PKG_NAME}.{mod_name}"
            spec = importlib.util.spec_from_file_location(
                full_name, NPC_DIR / f"{mod_name}.py"
            )
            mod = importlib.util.module_from_spec(spec)
            sys.modules[full_name] = mod
            spec.loader.exec_module(mod)
            modules[mod_name] = mod
        return modules["const"], modules["utils"], modules["sensor"]
    finally:
        for name, old_mod in saved.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod


C, U, S = _load_npc_modules()

BAC_CU = C.BIEU_GIA_DIEN[0]["bac"]
BAC_MOI = C.BIEU_GIA_DIEN[1]["bac"]
TEN_CU = C.BIEU_GIA_DIEN[0]["ten"]
TEN_MOI = C.BIEU_GIA_DIEN[1]["ten"]
VAT = C.THUE_GTGT_MAC_DINH


def _round_half_up_int(num, den):
    return int((Decimal(str(num)) / Decimal(str(den))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _tinh_vat(truoc_thue, thue_suat=VAT):
    return int(
        (Decimal(str(truoc_thue)) * Decimal(str(thue_suat))).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def _tinh_tay_bac(kwh, bac_list):
    """Tính tay tiền trước thuế từ danh sách (định mức, đơn giá)."""
    con_lai = Decimal(str(kwh))
    tong = Decimal("0")
    for limit, price in bac_list:
        sl = con_lai if limit is None else min(con_lai, Decimal(str(limit)))
        tong += sl * Decimal(str(price))
        con_lai -= sl
        if con_lai <= Decimal("1e-9"):
            break
    return float(tong) if tong != tong.to_integral_value() else int(tong)


def _patch_today(fake_today):
    """Patch U.date để date.today() trong utils.py trả về fake_today."""

    class _FakeDate(date):
        @classmethod
        def today(cls):
            return fake_today

    return mock.patch.object(U, "date", _FakeDate)


def _tao_states(mapping):
    """Tạo fake hass.states.get(entity_id)."""
    return types.SimpleNamespace(get=lambda entity_id: mapping.get(entity_id))


def _tao_sensor(
    sensor_type,
    ngaydauky=15,
    states_map=None,
    customer_id="MA_GIA_01",
    loai_gia=C.LOAI_GIA_MAC_DINH,
    so_ho=C.SO_HO_MAC_DINH,
    tariff_data=None,
):
    data = {}
    if tariff_data is not None:
        data[C.DOMAIN] = {"tariff_data": tariff_data}
    hass = types.SimpleNamespace(data=data, states=_tao_states(states_map or {}))
    coordinator = types.SimpleNamespace(hass=hass)
    unique_id = f"{customer_id}_{sensor_type}"
    return S.EVNSensor(
        coordinator,
        customer_id,
        sensor_type,
        unique_id,
        None,
        ngaydauky,
        loai_gia=loai_gia,
        so_ho=so_ho,
    )


def _lay_tham_so_ngay(call):
    """Trích (tu_ngay, den_ngay) từ lời gọi tinhtiendien (args hoặc kwargs)."""
    tu_ngay = call.kwargs.get("tu_ngay")
    den_ngay = call.kwargs.get("den_ngay")
    if tu_ngay is None and len(call.args) >= 2:
        tu_ngay = call.args[1]
    if den_ngay is None and len(call.args) >= 3:
        den_ngay = call.args[2]
    return tu_ngay, den_ngay


# ---------------------------------------------------------------------------
# 1. Biểu cũ 6 bậc (trước 01/11/2026)
# ---------------------------------------------------------------------------
class BieuCu6BacTest(unittest.TestCase):
    def test_cac_muc_san_luong_bieu_cu(self):
        expected_cases = [
            (40, 1, 79360),
            (80, 2, 160700),
            (150, 3, 320700),
            (260, 4, 619580),
            (350, 5, 907000),
            (480, 6, 1351300),
        ]
        for kwh, so_bac, truoc_thue in expected_cases:
            with self.subTest(kwh=kwh):
                tong, chi_tiet = U.tinhtiendien(kwh, "2026-10-01", "2026-10-31")
                vat = _tinh_vat(truoc_thue)
                self.assertEqual(chi_tiet["Biểu giá"], TEN_CU)
                self.assertEqual(chi_tiet["Tiền trước thuế"], truoc_thue)
                self.assertIn("Thuế 8%", chi_tiet)
                self.assertEqual(chi_tiet["Thuế 8%"], vat)
                self.assertEqual(tong, truoc_thue + vat)
                self.assertEqual(len(chi_tiet["Chi tiết bậc thang"]), so_bac)

    def test_ngay_bien_31_10_2026_van_ap_dung_bieu_cu(self):
        tong, chi_tiet = U.tinhtiendien(480, "31/10/2026", "31/10/2026")
        vat = _tinh_vat(1351300)
        self.assertEqual(chi_tiet["Biểu giá"], TEN_CU)
        self.assertEqual(len(chi_tiet["Chi tiết bậc thang"]), 6)
        self.assertEqual(chi_tiet["Thuế 8%"], vat)
        self.assertEqual(tong, 1351300 + vat)


# ---------------------------------------------------------------------------
# 2. Biểu mới 5 bậc (QĐ 2892/QĐ-BCT, từ 01/11/2026)
# ---------------------------------------------------------------------------
class BieuMoi5BacTest(unittest.TestCase):
    def test_cac_muc_san_luong_bieu_moi(self):
        expected_cases = [
            (60, 1, 114060),
            (150, 2, 304550),
            (320, 3, 766280),
            (550, 4, 1516200),
            (850, 5, 2611200),
        ]
        for kwh, so_bac, truoc_thue in expected_cases:
            with self.subTest(kwh=kwh):
                tong, chi_tiet = U.tinhtiendien(kwh, "2026-11-01", "2026-11-30")
                vat = _tinh_vat(truoc_thue)
                self.assertEqual(chi_tiet["Biểu giá"], TEN_MOI)
                self.assertEqual(chi_tiet["Tiền trước thuế"], truoc_thue)
                self.assertIn("Thuế 8%", chi_tiet)
                self.assertEqual(chi_tiet["Thuế 8%"], vat)
                self.assertEqual(tong, truoc_thue + vat)
                self.assertEqual(len(chi_tiet["Chi tiết bậc thang"]), so_bac)

    def test_chi_tiet_5_bac_dung_dinh_muc_va_don_gia(self):
        _, chi_tiet = U.tinhtiendien(850, "01/11/2026", "01/11/2026")
        tiers = chi_tiet["Chi tiết bậc thang"]
        expected = [
            ("Bậc thang 1", 100, 1901),
            ("Bậc thang 2", 100, 2289),
            ("Bậc thang 3", 200, 2894),
            ("Bậc thang 4", 300, 3456),
            ("Bậc thang 5", 150, 3844),
        ]
        self.assertEqual(len(tiers), 5)
        for item, (nhan, sl, gia) in zip(tiers, expected):
            info = item[nhan]
            self.assertEqual(info["kWh"], sl)
            self.assertEqual(info["VNĐ/kWh"], gia)
            self.assertEqual(info["Tính Tiền"], sl * gia)

    def test_ngay_hieu_luc_01_11_2026(self):
        tong, chi_tiet = U.tinhtiendien(150, date(2026, 11, 1), date(2026, 11, 1))
        vat = _tinh_vat(304550)
        self.assertEqual(chi_tiet["Biểu giá"], TEN_MOI)
        self.assertEqual(chi_tiet["Thuế 8%"], vat)
        self.assertEqual(tong, 304550 + vat)

    def test_khong_truyen_ngay_chon_bieu_theo_date_today(self):
        with _patch_today(date(2026, 10, 31)):
            tong_cu, ct_cu = U.tinhtiendien(150)
        self.assertEqual(ct_cu["Biểu giá"], TEN_CU)
        self.assertEqual(tong_cu, 320700 + _tinh_vat(320700))

        with _patch_today(date(2026, 11, 1)):
            tong_moi, ct_moi = U.tinhtiendien(150)
        self.assertEqual(ct_moi["Biểu giá"], TEN_MOI)
        self.assertEqual(tong_moi, 304550 + _tinh_vat(304550))


# ---------------------------------------------------------------------------
# 3. Kỳ vắt qua 01/11/2026 (kể cả BỔ SUNG 4A & 4B)
# ---------------------------------------------------------------------------
class KyVatQuaDoiGiaTest(unittest.TestCase):
    TU = "15/10/2026"
    DEN = "14/11/2026"
    NGAY_CU = 17
    NGAY_MOI = 14
    TONG_NGAY = 31

    def _dinh_muc_cu(self):
        return [
            (27, 1984),
            (27, 2050),
            (55, 2380),
            (55, 2998),
            (55, 3350),
            (None, 3460),
        ]

    def _dinh_muc_moi(self):
        return [
            (45, 1901),
            (45, 2289),
            (90, 2894),
            (135, 3456),
            (None, 3844),
        ]

    def test_dinh_muc_lam_tron_half_up_dung_cong_thuc(self):
        dm_cu = [_round_half_up_int(limit * self.NGAY_CU, self.TONG_NGAY) for limit, _ in BAC_CU[:-1]]
        dm_moi = [_round_half_up_int(limit * self.NGAY_MOI, self.TONG_NGAY) for limit, _ in BAC_MOI[:-1]]
        self.assertEqual(dm_cu, [27, 27, 55, 55, 55])
        self.assertEqual(dm_moi, [45, 45, 90, 135])

    def test_san_luong_nguyen_va_thap_phan(self):
        cases = [
            (120, 66, 54),
            (250, 137, 113),
            (500, 274, 226),
            (180.5, 98.98, 81.52),
            (0.5, 0.27, 0.23),
        ]
        for kwh, kwh_cu, kwh_moi in cases:
            with self.subTest(kwh=kwh):
                tong, chi_tiet = U.tinhtiendien(kwh, self.TU, self.DEN)
                self.assertIn("Chi tiết theo giai đoạn", chi_tiet)
                self.assertIn("Chi tiết bậc thang", chi_tiet)
                self.assertIn("Thuế 8%", chi_tiet)
                self.assertEqual(chi_tiet["Cách chia"], "Theo số ngày")

                stages = chi_tiet["Chi tiết theo giai đoạn"]
                self.assertEqual(len(stages), 2)
                s_cu, s_moi = stages

                self.assertEqual(s_cu["Biểu giá"], TEN_CU)
                self.assertEqual(s_cu["Từ ngày"], "15-10-2026")
                self.assertEqual(s_cu["Đến ngày"], "31-10-2026")
                self.assertEqual(s_cu["Số ngày"], self.NGAY_CU)
                self.assertAlmostEqual(s_cu["kWh"], kwh_cu, places=6)

                self.assertEqual(s_moi["Biểu giá"], TEN_MOI)
                self.assertEqual(s_moi["Từ ngày"], "01-11-2026")
                self.assertEqual(s_moi["Đến ngày"], "14-11-2026")
                self.assertEqual(s_moi["Số ngày"], self.NGAY_MOI)
                self.assertAlmostEqual(s_moi["kWh"], kwh_moi, places=6)

                self.assertAlmostEqual(s_cu["kWh"] + s_moi["kWh"], kwh, places=6)

                tien_cu = _tinh_tay_bac(kwh_cu, self._dinh_muc_cu())
                tien_moi = _tinh_tay_bac(kwh_moi, self._dinh_muc_moi())
                tong_truoc_thue = tien_cu + tien_moi
                vat = _tinh_vat(tong_truoc_thue)
                self.assertAlmostEqual(s_cu["Tiền trước thuế"], tien_cu, places=6)
                self.assertAlmostEqual(s_moi["Tiền trước thuế"], tien_moi, places=6)
                self.assertAlmostEqual(chi_tiet["Tiền trước thuế"], tong_truoc_thue, places=6)
                self.assertEqual(chi_tiet["Thuế 8%"], vat)
                self.assertAlmostEqual(tong, tong_truoc_thue + vat, places=6)

                so_dong_phang = len(s_cu["Chi tiết bậc thang"]) + len(s_moi["Chi tiết bậc thang"])
                self.assertEqual(len(chi_tiet["Chi tiết bậc thang"]), so_dong_phang)

    def test_bo_sung_4a_sinh_hoat_447_kwh_ky_vat_31_ngay(self):
        # Tái hiện chính xác từng con số trên bảng kê sinh hoạt kỳ vắt 31 ngày (không thông tin định danh).
        for kwargs in ({}, {"loai_gia": "sinh_hoat"}):
            with self.subTest(kwargs=kwargs):
                tong, chi_tiet = U.tinhtiendien(447, "15/10/2026", "14/11/2026", **kwargs)
                self.assertEqual(chi_tiet["Cách chia"], "Theo số ngày")
                stages = chi_tiet["Chi tiết theo giai đoạn"]
                self.assertEqual(len(stages), 2)
                s_cu, s_moi = stages

                self.assertEqual(s_cu["Số ngày"], 17)
                self.assertEqual(s_cu["kWh"], 245)
                expected_cu = [
                    ("Bậc thang 1", 27, 27, 1984, 53568),
                    ("Bậc thang 2", 27, 27, 2050, 55350),
                    ("Bậc thang 3", 55, 55, 2380, 130900),
                    ("Bậc thang 4", 55, 55, 2998, 164890),
                    ("Bậc thang 5", 55, 55, 3350, 184250),
                    ("Bậc thang 6", None, 26, 3460, 89960),
                ]
                self.assertEqual(len(s_cu["Chi tiết bậc thang"]), len(expected_cu))
                for item, (nhan, dm, sl, gia, thanh_tien) in zip(s_cu["Chi tiết bậc thang"], expected_cu):
                    info = item[nhan]
                    self.assertEqual(info["Định mức"], dm)
                    self.assertEqual(info["kWh"], sl)
                    self.assertEqual(info["VNĐ/kWh"], gia)
                    self.assertEqual(info["Tính Tiền"], thanh_tien)
                self.assertEqual(s_cu["Tiền trước thuế"], 678918)

                self.assertEqual(s_moi["Số ngày"], 14)
                self.assertEqual(s_moi["kWh"], 202)
                expected_moi = [
                    ("Bậc thang 1", 45, 45, 1901, 85545),
                    ("Bậc thang 2", 45, 45, 2289, 103005),
                    ("Bậc thang 3", 90, 90, 2894, 260460),
                    ("Bậc thang 4", 135, 22, 3456, 76032),
                ]
                self.assertEqual(len(s_moi["Chi tiết bậc thang"]), len(expected_moi))
                for item, (nhan, dm, sl, gia, thanh_tien) in zip(s_moi["Chi tiết bậc thang"], expected_moi):
                    info = item[nhan]
                    self.assertEqual(info["Định mức"], dm)
                    self.assertEqual(info["kWh"], sl)
                    self.assertEqual(info["VNĐ/kWh"], gia)
                    self.assertEqual(info["Tính Tiền"], thanh_tien)
                self.assertEqual(s_moi["Tiền trước thuế"], 525042)

                self.assertEqual(chi_tiet["Tiền trước thuế"], 1203960)
                self.assertEqual(chi_tiet["Thuế 8%"], 96317)
                self.assertEqual(tong, 1300277)

    def test_bo_sung_4b_kd_khac_ha_ap_1310_kwh_chot_chi_so(self):
        # Tái hiện chính xác từng con số trên bảng kê kinh doanh khác hạ áp kỳ vắt chốt chỉ số.
        tong, chi_tiet = U.tinhtiendien(
            1310,
            "24/10/2026",
            "23/11/2026",
            loai_gia="kd_khac_ha_ap",
            chi_so_dau_ky=4776,
            chi_so_moc={"2026-11-01": 5287},
        )
        self.assertEqual(chi_tiet["Cách chia"], "Theo chỉ số chốt")
        stages = chi_tiet["Chi tiết theo giai đoạn"]
        self.assertEqual(len(stages), 2)
        s_cu, s_moi = stages

        self.assertEqual(s_cu["kWh"], 511)
        self.assertEqual(s_cu["Chi tiết khung giờ"]["Bình thường"]["VNĐ/kWh"], 3152)
        self.assertEqual(s_cu["Chi tiết khung giờ"]["Bình thường"]["Tính Tiền"], 1610672)
        self.assertEqual(s_cu["Tiền trước thuế"], 1610672)

        self.assertEqual(s_moi["kWh"], 799)
        self.assertEqual(s_moi["Chi tiết khung giờ"]["Bình thường"]["VNĐ/kWh"], 3089)
        self.assertEqual(s_moi["Chi tiết khung giờ"]["Bình thường"]["Tính Tiền"], 2468111)
        self.assertEqual(s_moi["Tiền trước thuế"], 2468111)

        self.assertEqual(chi_tiet["Tiền trước thuế"], 4078783)
        self.assertEqual(chi_tiet["Thuế 8%"], 326303)
        self.assertEqual(tong, 4405086)

    def test_fallback_chia_theo_ngay_khi_thieu_hoac_sai_chi_so_moc(self):
        # 24/10..23/11 = 31 ngày: 8 ngày cũ (24..31/10), 23 ngày mới (01..23/11)
        expected_cu = _round_half_up_int(1310 * 8, 31)
        expected_moi = 1310 - expected_cu
        for loai_gia, gia_cu, gia_moi in (
            ("kd_khac_ha_ap", 3152, 3089),
            ("hcsn_chieu_sang_ha_ap", 2226, 2181),
        ):
            cases = [
                ("thieu_moc", 4776, None),
                ("moc_rong", 4776, {}),
                ("moc_giam", 4776, {"2026-11-01": 4700}),
                ("moc_vuot_cuoi", 4776, {"2026-11-01": 9000}),
                ("thieu_dau_ky", None, {"2026-11-01": 5287}),
                ("moc_am", 4776, {"2026-11-01": -10}),
            ]
            for label, dau_ky, moc in cases:
                with self.subTest(loai_gia=loai_gia, case=label):
                    tong, ct = U.tinhtiendien(
                        1310,
                        "24/10/2026",
                        "23/11/2026",
                        loai_gia=loai_gia,
                        chi_so_dau_ky=dau_ky,
                        chi_so_moc=moc,
                    )
                    self.assertEqual(ct["Cách chia"], "Theo số ngày")
                    s_cu, s_moi = ct["Chi tiết theo giai đoạn"]
                    self.assertEqual(s_cu["kWh"], expected_cu)
                    self.assertEqual(s_moi["kWh"], expected_moi)
                    pre = expected_cu * gia_cu + expected_moi * gia_moi
                    self.assertEqual(ct["Tiền trước thuế"], pre)
                    self.assertEqual(tong, pre + _tinh_vat(pre))


# ---------------------------------------------------------------------------
# 4. Đầu vào đặc biệt & mở rộng bảng biểu
# ---------------------------------------------------------------------------
class DauVaoDacBietVaMoRongTest(unittest.TestCase):
    def test_kwh_khong_duong_hoac_none(self):
        for kwh in (0, -5, None):
            with self.subTest(kwh=kwh):
                self.assertEqual(U.tinhtiendien(kwh, "2026-10-01", "2026-10-31"), (None, {}))

    def test_cac_dinh_dang_ngay(self):
        chuan_tong, chuan_ct = U.tinhtiendien(150, date(2026, 11, 1), date(2026, 11, 1))
        variants = [
            (date(2026, 11, 1), date(2026, 11, 1)),
            (datetime(2026, 11, 1, 9, 30, 0), datetime(2026, 11, 1, 18, 45, 0)),
            ("01-11-2026", "01-11-2026"),
            ("01/11/2026", "01/11/2026"),
            ("2026-11-01", "2026-11-01"),
            ("2026-11-01T07:15:30", "2026-11-01T22:00:00"),
        ]
        for tu, den in variants:
            with self.subTest(tu=tu, den=den):
                tong, ct = U.tinhtiendien(150, tu, den)
                self.assertEqual(tong, chuan_tong)
                self.assertEqual(ct["Biểu giá"], chuan_ct["Biểu giá"])

    def test_chi_truyen_mot_dau_ngay(self):
        tong1, ct1 = U.tinhtiendien(150, tu_ngay="2026-10-20")
        self.assertEqual(ct1["Biểu giá"], TEN_CU)
        self.assertEqual(tong1, 320700 + _tinh_vat(320700))

        tong2, ct2 = U.tinhtiendien(150, den_ngay="2026-11-05")
        self.assertEqual(ct2["Biểu giá"], TEN_MOI)
        self.assertEqual(tong2, 304550 + _tinh_vat(304550))

    def test_tu_ngay_lon_hon_den_ngay_tu_hoan_doi(self):
        tong_thuan, ct_thuan = U.tinhtiendien(250, "15/10/2026", "14/11/2026")
        tong_nguoc, ct_nguoc = U.tinhtiendien(250, "14/11/2026", "15/10/2026")
        self.assertEqual(tong_nguoc, tong_thuan)
        self.assertEqual(ct_nguoc["Chi tiết theo giai đoạn"], ct_thuan["Chi tiết theo giai đoạn"])

    def test_tham_so_bieu_ma_dict_va_khong_ton_tai(self):
        tong_cu, ct_cu = U.tinhtiendien(150, "2026-12-01", "2026-12-31", bieu="sh_6_bac_2025")
        self.assertEqual(ct_cu["Biểu giá"], TEN_CU)
        self.assertEqual(tong_cu, 320700 + _tinh_vat(320700))

        tong_moi, ct_moi = U.tinhtiendien(150, "2026-09-01", "2026-09-30", bieu="sh_5_bac_2026_11")
        self.assertEqual(ct_moi["Biểu giá"], TEN_MOI)
        self.assertEqual(tong_moi, 304550 + _tinh_vat(304550))

        bieu_dict = {
            "ma": "bieu_gia_thu",
            "ten": "Biểu thử nghiệm",
            "thue": 0.10,
            "bac": ((50, 1000), (None, 2000)),
        }
        tong_d, ct_d = U.tinhtiendien(80, bieu=bieu_dict)
        truoc_thue = 50 * 1000 + 30 * 2000
        vat_d = _tinh_vat(truoc_thue, 0.10)
        self.assertEqual(ct_d["Biểu giá"], "Biểu thử nghiệm")
        self.assertIn("Thuế 10%", ct_d)
        self.assertEqual(ct_d["Thuế 10%"], vat_d)
        self.assertEqual(tong_d, truoc_thue + vat_d)

        with pytest.raises(ValueError):
            U.tinhtiendien(150, bieu="khong_ton_tai")

    def test_bang_bieu_tuy_chinh_ba_giai_doan(self):
        bang_3 = [
            {
                "ma": "g1",
                "ten": "Giai đoạn 1",
                "tu_ngay": None,
                "thue": 0.08,
                "bac": ((None, 1000),),
            },
            {
                "ma": "g2",
                "ten": "Giai đoạn 2",
                "tu_ngay": "2026-06-11",
                "thue": 0.08,
                "bac": ((None, 2000),),
            },
            {
                "ma": "g3",
                "ten": "Giai đoạn 3",
                "tu_ngay": "2026-06-21",
                "thue": 0.10,
                "bac": ((None, 3000),),
            },
        ]
        # 01/06..30/06 = 30 ngày, mỗi giai đoạn 10 ngày => 30 + 30 + 30 = 90 kWh
        tong, ct = U.tinhtiendien(90, "2026-06-01", "2026-06-30", bieu=bang_3)
        stages = ct["Chi tiết theo giai đoạn"]
        self.assertEqual(len(stages), 3)
        self.assertEqual([s["Số ngày"] for s in stages], [10, 10, 10])
        self.assertEqual(sum(s["kWh"] for s in stages), 90)
        self.assertIn("Thuế GTGT", ct)
        expected_pre = 30 * 1000 + 30 * 2000 + 30 * 3000
        expected_tax = int(
            (
                Decimal(30 * 1000) * Decimal("0.08")
                + Decimal(30 * 2000) * Decimal("0.08")
                + Decimal(30 * 3000) * Decimal("0.10")
            ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        self.assertEqual(ct["Tiền trước thuế"], expected_pre)
        self.assertEqual(ct["Thuế GTGT"], expected_tax)
        self.assertEqual(tong, expected_pre + expected_tax)


# ---------------------------------------------------------------------------
# 5. Đầy đủ 15 loại giá trong BIEU_GIA_MAC_DINH (QĐ 2892/QĐ-BCT)
# ---------------------------------------------------------------------------
class MuoiLamLoaiGiaMacDinhTest(unittest.TestCase):
    def test_so_luong_bieu_gia_mac_dinh_la_15(self):
        self.assertEqual(len(C.BIEU_GIA_MAC_DINH), 15)

    def test_tat_ca_loai_khung_gio_chi_tong_kwh_va_du_3_khung(self):
        khung_gio_items = [
            (ma, cfg)
            for ma, cfg in C.BIEU_GIA_MAC_DINH.items()
            if cfg["kieu"] == C.KIEU_KHUNG_GIO
        ]
        self.assertEqual(len(khung_gio_items), 10)
        for ma, cfg in khung_gio_items:
            pb_moi = cfg["phien_ban"][-1]
            with self.subTest(ma=ma, mode="chi_tong"):
                tong, ct = U.tinhtiendien(100, "2026-11-01", "2026-11-30", loai_gia=ma)
                pre = 100 * pb_moi["bt"]
                self.assertEqual(ct["Kiểu giá"], C.KIEU_KHUNG_GIO)
                self.assertEqual(ct["Tiền trước thuế"], pre)
                self.assertEqual(ct["Chi tiết khung giờ"]["Bình thường"]["VNĐ/kWh"], pb_moi["bt"])
                self.assertEqual(tong, pre + _tinh_vat(pre))

            with self.subTest(ma=ma, mode="du_3_khung"):
                sl = {"bt": 50, "td": 30, "cd": 20}
                tong, ct = U.tinhtiendien(
                    100,
                    "2026-11-01",
                    "2026-11-30",
                    loai_gia=ma,
                    san_luong_khung_gio=sl,
                )
                pre = 50 * pb_moi["bt"] + 30 * pb_moi["td"] + 20 * pb_moi["cd"]
                self.assertEqual(ct["Tiền trước thuế"], pre)
                self.assertEqual(ct["Chi tiết khung giờ"]["Bình thường"]["Tính Tiền"], 50 * pb_moi["bt"])
                self.assertEqual(ct["Chi tiết khung giờ"]["Thấp điểm"]["Tính Tiền"], 30 * pb_moi["td"])
                self.assertEqual(ct["Chi tiết khung giờ"]["Cao điểm"]["Tính Tiền"], 20 * pb_moi["cd"])
                self.assertEqual(tong, pre + _tinh_vat(pre))

    def test_bieu_khung_gio_cu_thieu_td_cd_fallback_bt(self):
        sl = {"bt": 40, "td": 30, "cd": 30}
        tong, ct = U.tinhtiendien(
            100,
            "2026-10-01",
            "2026-10-31",
            loai_gia="kd_khac_ha_ap",
            san_luong_khung_gio=sl,
        )
        pre = 100 * 3152
        self.assertEqual(ct["Tiền trước thuế"], pre)
        self.assertEqual(ct["Chi tiết khung giờ"]["Thấp điểm"]["VNĐ/kWh"], 3152)
        self.assertEqual(ct["Chi tiết khung giờ"]["Cao điểm"]["VNĐ/kWh"], 3152)
        self.assertEqual(ct["Chi tiết khung giờ"]["Thấp điểm"]["Ghi chú"], "Áp dụng giá bình thường")
        self.assertEqual(ct["Chi tiết khung giờ"]["Cao điểm"]["Ghi chú"], "Áp dụng giá bình thường")
        self.assertEqual(tong, pre + _tinh_vat(pre))

    def test_tat_ca_loai_don_gia_moi_cu_va_ghi_chu_fallback(self):
        don_gia_items = [
            (ma, cfg)
            for ma, cfg in C.BIEU_GIA_MAC_DINH.items()
            if cfg["kieu"] == C.KIEU_DON_GIA
        ]
        self.assertEqual(len(don_gia_items), 4)
        for ma, cfg in don_gia_items:
            pb_moi = cfg["phien_ban"][-1]
            with self.subTest(ma=ma, ky="moi"):
                tong, ct = U.tinhtiendien(200, "2026-11-01", "2026-11-30", loai_gia=ma)
                pre = 200 * pb_moi["don_gia"]
                self.assertEqual(ct["Kiểu giá"], C.KIEU_DON_GIA)
                self.assertEqual(ct["Tiền trước thuế"], pre)
                self.assertEqual(ct["Chi tiết đơn giá"]["VNĐ/kWh"], pb_moi["don_gia"])
                self.assertEqual(tong, pre + _tinh_vat(pre))
                self.assertNotIn("Ghi chú", ct)

            with self.subTest(ma=ma, ky="truoc_01_11"):
                tong_cu, ct_cu = U.tinhtiendien(200, "2026-10-01", "2026-10-31", loai_gia=ma)
                if ma == "hcsn_chieu_sang_ha_ap":
                    pre_cu = 200 * 2226
                    self.assertEqual(ct_cu["Tiền trước thuế"], pre_cu)
                    self.assertEqual(tong_cu, pre_cu + _tinh_vat(pre_cu))
                    self.assertNotIn("Ghi chú", ct_cu)
                else:
                    pre_fb = 200 * pb_moi["don_gia"]
                    self.assertEqual(ct_cu["Tiền trước thuế"], pre_fb)
                    self.assertEqual(tong_cu, pre_fb + _tinh_vat(pre_fb))
                    self.assertIn("Ghi chú", ct_cu)


# ---------------------------------------------------------------------------
# 6. Khung giờ QĐ 963/QĐ-BCT, số hộ dùng chung & SQLite khung giờ
# ---------------------------------------------------------------------------
class KhungGioVaSoHoVaSQLiteTest(unittest.TestCase):
    def test_xac_dinh_khung_gio_qd_963(self):
        # 2026-11-02 là Thứ Hai, 2026-11-07 là Thứ Bảy, 2026-11-08 là Chủ nhật
        for day in (2, 3, 4, 5, 6, 7):
            with self.subTest(weekday_day=day):
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 17, 30)), "cd")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 22, 29)), "cd")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 0, 0)), "td")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 5, 59)), "td")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 6, 0)), "bt")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 17, 29)), "bt")
                self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, day, 22, 30)), "bt")

        # Chủ nhật
        self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, 8, 17, 30)), "bt")
        self.assertEqual(U.xac_dinh_khung_gio(datetime(2026, 11, 8, 22, 29)), "bt")
        self.assertEqual(
            U.xac_dinh_khung_gio(datetime(2026, 11, 8, 2, 0), thap_diem_chu_nhat=True),
            "td",
        )
        self.assertEqual(
            U.xac_dinh_khung_gio(datetime(2026, 11, 8, 2, 0), thap_diem_chu_nhat=False),
            "bt",
        )
        # Kiểm tra time thuần và chuỗi ISO
        self.assertEqual(U.xac_dinh_khung_gio(time(6, 0)), "bt")
        self.assertEqual(U.xac_dinh_khung_gio("2026-11-02T18:00:00"), "cd")

    def test_so_ho_dung_chung_tron_ky_va_ky_vat(self):
        # Trọn kỳ biểu mới với so_ho=2: định mức 200, 200, 400, 600, None
        tong_2, ct_2 = U.tinhtiendien(350, "2026-11-01", "2026-11-30", so_ho=2)
        pre_2 = 200 * 1901 + 150 * 2289
        self.assertEqual(ct_2["Số hộ dùng chung"], 2)
        self.assertEqual(ct_2["Tiền trước thuế"], pre_2)
        self.assertEqual(tong_2, pre_2 + _tinh_vat(pre_2))

        # Trọn kỳ biểu mới với so_ho=3: 250 kWh nằm trọn trong bậc 1 (300 kWh)
        tong_3, ct_3 = U.tinhtiendien(250, "2026-11-01", "2026-11-30", so_ho=3)
        pre_3 = 250 * 1901
        self.assertEqual(ct_3["Số hộ dùng chung"], 3)
        self.assertEqual(ct_3["Tiền trước thuế"], pre_3)
        self.assertEqual(len(ct_3["Chi tiết bậc thang"]), 1)
        self.assertEqual(tong_3, pre_3 + _tinh_vat(pre_3))

        # Kỳ vắt 15/10/2026..14/11/2026 (17/31 và 14/31) với so_ho=2
        tong_vat, ct_vat = U.tinhtiendien(447, "15/10/2026", "14/11/2026", so_ho=2)
        self.assertEqual(ct_vat["Số hộ dùng chung"], 2)
        s_cu, s_moi = ct_vat["Chi tiết theo giai đoạn"]
        dm_cu_2 = [_round_half_up_int(lim * 2 * 17, 31) for lim, _ in BAC_CU[:-1]] + [None]
        dm_moi_2 = [_round_half_up_int(lim * 2 * 14, 31) for lim, _ in BAC_MOI[:-1]] + [None]
        pre_cu = _tinh_tay_bac(245, list(zip(dm_cu_2, [p for _, p in BAC_CU])))
        pre_moi = _tinh_tay_bac(202, list(zip(dm_moi_2, [p for _, p in BAC_MOI])))
        self.assertEqual(s_cu["Tiền trước thuế"], pre_cu)
        self.assertEqual(s_moi["Tiền trước thuế"], pre_moi)
        self.assertEqual(ct_vat["Tiền trước thuế"], pre_cu + pre_moi)
        self.assertEqual(tong_vat, pre_cu + pre_moi + _tinh_vat(pre_cu + pre_moi))

    def test_lay_san_luong_khung_gio_sqlite_tam(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_old = str(pathlib.Path(tmpdir) / "old.db")
            conn = sqlite3.connect(db_old)
            conn.execute(
                "CREATE TABLE daily_consumption (userevn TEXT, ngay TEXT, chi_so REAL, dien_tieu_thu_kwh REAL)"
            )
            conn.execute("INSERT INTO daily_consumption VALUES ('MA_GIA_01', '01-11-2026', 100, 10)")
            conn.commit()
            conn.close()
            with mock.patch.object(U, "DB_PATH", db_old):
                self.assertIsNone(U.lay_san_luong_khung_gio("MA_GIA_01", "01-11-2026", "05-11-2026"))

            db_null = str(pathlib.Path(tmpdir) / "null_tou.db")
            conn = sqlite3.connect(db_null)
            conn.execute(
                "CREATE TABLE daily_consumption ("
                "userevn TEXT, ngay TEXT, chi_so REAL, dien_tieu_thu_kwh REAL, "
                "kwh_bt REAL, kwh_td REAL, kwh_cd REAL)"
            )
            conn.execute(
                "INSERT INTO daily_consumption VALUES ('MA_GIA_01', '01-11-2026', 100, 10, NULL, NULL, NULL)"
            )
            conn.commit()
            conn.close()
            with mock.patch.object(U, "DB_PATH", db_null):
                self.assertIsNone(U.lay_san_luong_khung_gio("MA_GIA_01", "01-11-2026", "05-11-2026"))

            db_ok = str(pathlib.Path(tmpdir) / "ok_tou.db")
            conn = sqlite3.connect(db_ok)
            conn.execute(
                "CREATE TABLE daily_consumption ("
                "userevn TEXT, ngay TEXT, chi_so REAL, dien_tieu_thu_kwh REAL, "
                "kwh_bt REAL, kwh_td REAL, kwh_cd REAL)"
            )
            rows = [
                ("MA_GIA_01", "31-10-2026", 90, 5, 2, 1, 2),  # ngoài khoảng
                ("MA_GIA_01", "01-11-2026", 100, 10, 5.5, 2, 2.5),
                ("MA_GIA_01", "02-11-2026", 112, 12, 6, 3.5, 2.5),
                ("MA_GIA_02", "02-11-2026", 200, 20, 10, 5, 5),  # khác khách
            ]
            conn.executemany("INSERT INTO daily_consumption VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
            conn.commit()
            conn.close()
            with mock.patch.object(U, "DB_PATH", db_ok):
                res = U.lay_san_luong_khung_gio("MA_GIA_01", "01-11-2026", "05-11-2026")
            self.assertEqual(res, {"bt": 11.5, "td": 5.5, "cd": 5})


# ---------------------------------------------------------------------------
# 7. Tích hợp sensor.py (4 vị trí gọi _tinh_tien_ky)
# ---------------------------------------------------------------------------
class TichHopSensorTest(unittest.TestCase):
    def test_tien_dien_ky_nay_doc_tu_state_tieu_thu_ky_nay(self):
        fake_state = types.SimpleNamespace(
            state="250",
            attributes={
                "Ngày bắt đầu": "15-10-2026",
                "Ngày kết thúc": "14-11-2026",
            },
        )
        sensor = _tao_sensor(
            "tien_dien_ky_nay",
            ngaydauky=15,
            states_map={"sensor.MA_GIA_01_tieu_thu_ky_nay": fake_state},
        )
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 14, 9, 0, 0)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        tu_ngay, den_ngay = _lay_tham_so_ngay(spy.call_args)
        self.assertEqual(U._chuan_hoa_ngay(tu_ngay), date(2026, 10, 15))
        self.assertEqual(U._chuan_hoa_ngay(den_ngay), date(2026, 11, 14))
        expected, _ = U.tinhtiendien(250, date(2026, 10, 15), date(2026, 11, 14))
        self.assertEqual(state, int(round(expected, 0)))
        self.assertEqual(sensor.extra_state_attributes["Chi tiết"]["Biểu giá"], "Chia kỳ đổi giá")

    def test_tien_dien_ky_nay_tinh_truc_tiep(self):
        sensor = _tao_sensor("tien_dien_ky_nay", ngaydauky=15, states_map={})

        def _fake_gan_nhat(_ma, _ngay, reverse=False):
            if reverse:
                return 1250.0, "14-11-2026"
            return None, None

        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 14, 9, 0, 0)),
            mock.patch.object(S, "laychisongaygannhat", side_effect=_fake_gan_nhat),
            mock.patch.object(S, "laychisongay", return_value=1000.0),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        tu_ngay, den_ngay = _lay_tham_so_ngay(spy.call_args)
        self.assertEqual(U._chuan_hoa_ngay(tu_ngay), date(2026, 10, 15))
        self.assertEqual(U._chuan_hoa_ngay(den_ngay), date(2026, 11, 14))
        expected, _ = U.tinhtiendien(250, date(2026, 10, 15), date(2026, 11, 14))
        self.assertEqual(state, int(round(expected, 0)))

    def test_tien_dien_ky_truoc_cong_thuc_ngaydauky_15(self):
        sensor = _tao_sensor("tien_dien_ky_truoc", ngaydauky=15)
        chi_so_map = {
            "2026-10-14": 2000.0,
            "2026-11-14": 2500.0,
        }
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 20, 9, 0, 0)),
            mock.patch.object(S, "laydientieuthuthang", return_value=(None, None)),
            mock.patch.object(S, "laychisongay", side_effect=lambda _ma, d: chi_so_map.get(d)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        tu_ngay, den_ngay = _lay_tham_so_ngay(spy.call_args)
        self.assertEqual(U._chuan_hoa_ngay(tu_ngay), date(2026, 10, 15))
        self.assertEqual(U._chuan_hoa_ngay(den_ngay), date(2026, 11, 14))
        expected, _ = U.tinhtiendien(500, date(2026, 10, 15), date(2026, 11, 14))
        self.assertEqual(state, int(round(expected, 0)))
        self.assertEqual(
            sensor.extra_state_attributes["Chi tiết tính tiền"]["Biểu giá"],
            "Chia kỳ đổi giá",
        )

    def test_tien_dien_ky_truoc_cong_thuc_ngaydauky_1(self):
        sensor = _tao_sensor("tien_dien_ky_truoc", ngaydauky=1)
        chi_so_map = {
            "2026-09-30": 3000.0,
            "2026-10-31": 3120.0,
        }
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 20, 9, 0, 0)),
            mock.patch.object(S, "laydientieuthuthang", return_value=(None, None)),
            mock.patch.object(S, "laychisongay", side_effect=lambda _ma, d: chi_so_map.get(d)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        tu_ngay, den_ngay = _lay_tham_so_ngay(spy.call_args)
        self.assertEqual(U._chuan_hoa_ngay(tu_ngay), date(2026, 10, 1))
        self.assertEqual(U._chuan_hoa_ngay(den_ngay), date(2026, 10, 31))
        expected, _ = U.tinhtiendien(120, date(2026, 10, 1), date(2026, 10, 31))
        self.assertEqual(state, int(round(expected, 0)))
        self.assertEqual(sensor.extra_state_attributes["Chi tiết tính tiền"]["Biểu giá"], TEN_CU)

    def test_tien_dien_ky_truoc_nua(self):
        sensor = _tao_sensor("tien_dien_ky_truoc_nua", ngaydauky=15)
        chi_so_map = {
            "2026-10-15": 4000.0,
            "2026-11-14": 4320.0,
        }
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 12, 20, 9, 0, 0)),
            mock.patch.object(S, "laychisongay", side_effect=lambda _ma, d: chi_so_map.get(d)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        tu_ngay, den_ngay = _lay_tham_so_ngay(spy.call_args)
        self.assertEqual(U._chuan_hoa_ngay(tu_ngay), date(2026, 10, 15))
        self.assertEqual(U._chuan_hoa_ngay(den_ngay), date(2026, 11, 14))
        expected, _ = U.tinhtiendien(320, date(2026, 10, 15), date(2026, 11, 14))
        self.assertEqual(state, int(round(expected, 0)))
        self.assertEqual(
            sensor.extra_state_attributes["Chi tiết tính tiền"]["Biểu giá"],
            "Chia kỳ đổi giá",
        )

    def test_tien_dien_ky_nay_so_ho_2(self):
        fake_state = types.SimpleNamespace(
            state="350",
            attributes={
                "Ngày bắt đầu": "01-11-2026",
                "Ngày kết thúc": "30-11-2026",
            },
        )
        sensor = _tao_sensor(
            "tien_dien_ky_nay",
            ngaydauky=1,
            so_ho=2,
            states_map={"sensor.MA_GIA_01_tieu_thu_ky_nay": fake_state},
        )
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 30, 9, 0, 0)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        self.assertEqual(spy.call_args.kwargs.get("so_ho"), 2)
        expected, _ = U.tinhtiendien(350, "01-11-2026", "30-11-2026", so_ho=2)
        self.assertEqual(state, expected)
        self.assertEqual(sensor.extra_state_attributes["Chi tiết"]["Số hộ dùng chung"], 2)

    def test_tien_dien_ky_truoc_kd_khac_ha_ap_co_chi_so_moc(self):
        sensor = _tao_sensor(
            "tien_dien_ky_truoc",
            ngaydauky=24,
            loai_gia="kd_khac_ha_ap",
        )
        chi_so_map = {
            "2026-10-23": 4776.0,
            "2026-10-31": 5287.0,
            "2026-11-23": 6086.0,
        }
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 25, 9, 0, 0)),
            mock.patch.object(S, "laydientieuthuthang", return_value=(None, None)),
            mock.patch.object(S, "laychisongay", side_effect=lambda _ma, d: chi_so_map.get(d)),
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        spy.assert_called_once()
        self.assertEqual(spy.call_args.kwargs.get("chi_so_dau_ky"), 4776.0)
        self.assertEqual(spy.call_args.kwargs.get("chi_so_moc"), {"2026-11-01": 5287.0})
        self.assertEqual(state, 4405086)
        self.assertEqual(
            sensor.extra_state_attributes["Chi tiết tính tiền"]["Cách chia"],
            "Theo chỉ số chốt",
        )

    def test_tien_dien_ky_nay_sx_ha_ap_mock_lay_san_luong_khung_gio(self):
        fake_state = types.SimpleNamespace(
            state="100",
            attributes={
                "Ngày bắt đầu": "01-11-2026",
                "Ngày kết thúc": "30-11-2026",
            },
        )
        sensor = _tao_sensor(
            "tien_dien_ky_nay",
            ngaydauky=1,
            loai_gia="sx_ha_ap",
            states_map={"sensor.MA_GIA_01_tieu_thu_ky_nay": fake_state},
        )
        sl_tou = {"bt": 50, "td": 30, "cd": 20}
        with (
            mock.patch.object(S.dt_util, "now", return_value=datetime(2026, 11, 30, 9, 0, 0)),
            mock.patch.object(S, "lay_san_luong_khung_gio", return_value=sl_tou) as mock_tou,
            mock.patch.object(S, "tinhtiendien", wraps=S.tinhtiendien) as spy,
        ):
            state = sensor.state

        mock_tou.assert_called_once_with("MA_GIA_01", "01-11-2026", "30-11-2026")
        spy.assert_called_once()
        self.assertEqual(spy.call_args.kwargs.get("san_luong_khung_gio"), sl_tou)
        expected_pre = 50 * 1966 + 30 * 1274 + 20 * 3586
        self.assertEqual(state, expected_pre + _tinh_vat(expected_pre))


if __name__ == "__main__":
    unittest.main()
