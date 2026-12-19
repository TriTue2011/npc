"""Test HTTP API WebUI (views.py) đồng bộ giá điện với sensor.py và utils.py.

Cô lập sys.modules['homeassistant*'] trong try/finally để không xung đột
với các tệp test khác khi chạy pytest chung.
Toàn bộ dữ liệu trong tệp là dữ liệu giả trong SQLite tạm.
"""
from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import pathlib
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from unittest.mock import patch

NPC_DIR = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "npc"
WEBUI_JS_DIR = NPC_DIR / "webui" / "assets" / "js"
PKG_NAME = "npc_webui_api_test_pkg"

ACC_SH = "PD1300999999"
ACC_KD = "PD1300999998"
ACC_OLD = "PD1300999997"


def _load_modules():
    """Load const, utils, sensor, views với stub homeassistant cô lập."""
    ha_names = [
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.http",
        "homeassistant.components.sensor",
        "homeassistant.const",
        "homeassistant.helpers",
        "homeassistant.helpers.update_coordinator",
        "homeassistant.util",
    ]
    saved = {name: sys.modules.get(name) for name in ha_names}

    ha = types.ModuleType("homeassistant")
    ha.__path__ = []

    ha_components = types.ModuleType("homeassistant.components")
    ha_components.__path__ = []

    ha_http = types.ModuleType("homeassistant.components.http")

    class HomeAssistantView:
        url = ""
        name = ""
        requires_auth = False

    ha_http.HomeAssistantView = HomeAssistantView

    ha_sensor = types.ModuleType("homeassistant.components.sensor")

    class SensorEntity:
        pass

    ha_sensor.SensorEntity = SensorEntity

    ha_const = types.ModuleType("homeassistant.const")
    ha_const.STATE_UNKNOWN = "unknown"

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []

    ha_coord = types.ModuleType("homeassistant.helpers.update_coordinator")

    class CoordinatorEntity:
        def __init__(self, coordinator):
            self.coordinator = coordinator

        async def async_added_to_hass(self):
            return None

    ha_coord.CoordinatorEntity = CoordinatorEntity

    ha_util = types.ModuleType("homeassistant.util")
    ha_util.dt = types.SimpleNamespace(now=lambda: datetime.now())

    stubs = {
        "homeassistant": ha,
        "homeassistant.components": ha_components,
        "homeassistant.components.http": ha_http,
        "homeassistant.components.sensor": ha_sensor,
        "homeassistant.const": ha_const,
        "homeassistant.helpers": ha_helpers,
        "homeassistant.helpers.update_coordinator": ha_coord,
        "homeassistant.util": ha_util,
    }

    try:
        sys.modules.update(stubs)
        pkg = types.ModuleType(PKG_NAME)
        pkg.__path__ = [str(NPC_DIR)]
        sys.modules[PKG_NAME] = pkg

        modules = {}
        for mod_name in ("const", "utils", "sensor", "views"):
            full_name = f"{PKG_NAME}.{mod_name}"
            spec = importlib.util.spec_from_file_location(
                full_name, NPC_DIR / f"{mod_name}.py"
            )
            mod = importlib.util.module_from_spec(spec)
            sys.modules[full_name] = mod
            spec.loader.exec_module(mod)
            modules[mod_name] = mod

        return (
            modules["const"],
            modules["utils"],
            modules["sensor"],
            modules["views"],
        )
    finally:
        for name, old_mod in saved.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod


C, U, S, V = _load_modules()


def _tao_db(db_path: pathlib.Path, daily_rows=(), bill_rows=()):
    """Tạo SQLite tạm với bảng daily_consumption và monthly_bill."""
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE daily_consumption (
            userevn TEXT,
            ngay TEXT,
            chi_so REAL,
            dien_tieu_thu_kwh REAL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE monthly_bill (
            userevn TEXT,
            thang INTEGER,
            nam INTEGER,
            tien_dien REAL,
            san_luong_kwh REAL
        )
        """
    )
    if daily_rows:
        cur.executemany(
            "INSERT INTO daily_consumption (userevn, ngay, chi_so, dien_tieu_thu_kwh) "
            "VALUES (?, ?, ?, ?)",
            daily_rows,
        )
    if bill_rows:
        cur.executemany(
            "INSERT INTO monthly_bill (userevn, thang, nam, tien_dien, san_luong_kwh) "
            "VALUES (?, ?, ?, ?, ?)",
            bill_rows,
        )
    conn.commit()
    conn.close()


def _tao_entry(
    customer_id: str,
    *,
    ngaydauky: int = 1,
    loai_gia: str = "sinh_hoat",
    so_ho: int = 1,
    entry_id: str | None = None,
):
    return types.SimpleNamespace(
        entry_id=entry_id or f"entry_{customer_id}",
        data={
            C.CONF_CUSTOMER_ID: customer_id,
            C.CONF_NGAYDAUKY: ngaydauky,
        },
        options={
            C.CONF_NGAYDAUKY: ngaydauky,
            C.CONF_LOAI_GIA: loai_gia,
            C.CONF_SO_HO: so_ho,
        },
    )


class _FakeStates:
    def __init__(self, states_map=None):
        self._map = dict(states_map or {})

    def get(self, entity_id):
        return self._map.get(entity_id)

    def set_state(self, entity_id, state, attributes=None):
        self._map[entity_id] = types.SimpleNamespace(
            state=str(state),
            attributes=dict(attributes or {}),
        )


def _tao_hass(entries, tariff_data=None):
    states = _FakeStates()

    class _FakeConfigEntries:
        def async_entries(self, domain):
            if domain == C.DOMAIN:
                return list(entries)
            return []

    async def _async_add_executor_job(func, *args):
        return func(*args)

    domain_data = {}
    if tariff_data is not None:
        domain_data["tariff_data"] = tariff_data

    return types.SimpleNamespace(
        data={C.DOMAIN: domain_data},
        config_entries=_FakeConfigEntries(),
        states=states,
        async_add_executor_job=_async_add_executor_job,
    )


def _tao_request(hass, query=None):
    return types.SimpleNamespace(
        app={"hass": hass},
        query=dict(query or {}),
    )


def _doc_json(response):
    return json.loads(response.body.decode("utf-8"))


def _tao_sensor(hass, customer_id, sensor_type, *, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1):
    coord = types.SimpleNamespace(hass=hass, data={})
    return S.EVNSensor(
        coord,
        customer_id,
        sensor_type,
        f"{customer_id}_{sensor_type}",
        None,
        ngaydauky=ngaydauky,
        loai_gia=loai_gia,
        so_ho=so_ho,
    )


def _dong_bo_sensor_ky_nay(hass, customer_id, *, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1):
    """Chạy chuỗi sensor giống HA (chi_so -> tieu_thu -> tien_dien)."""
    s_tam = _tao_sensor(
        hass, customer_id, "chi_so_tam_chot",
        ngaydauky=ngaydauky, loai_gia=loai_gia, so_ho=so_ho,
    )
    v_tam = s_tam.state
    hass.states.set_state(f"sensor.{customer_id}_chi_so_tam_chot", v_tam, s_tam.extra_state_attributes)

    s_cuoi = _tao_sensor(
        hass, customer_id, "chi_so_cuoi_ky",
        ngaydauky=ngaydauky, loai_gia=loai_gia, so_ho=so_ho,
    )
    v_cuoi = s_cuoi.state
    hass.states.set_state(f"sensor.{customer_id}_chi_so_cuoi_ky", v_cuoi, s_cuoi.extra_state_attributes)

    s_tt = _tao_sensor(
        hass, customer_id, "tieu_thu_ky_nay",
        ngaydauky=ngaydauky, loai_gia=loai_gia, so_ho=so_ho,
    )
    v_tt = s_tt.state
    hass.states.set_state(f"sensor.{customer_id}_tieu_thu_ky_nay", v_tt, s_tt.extra_state_attributes)

    s_tien = _tao_sensor(
        hass, customer_id, "tien_dien_ky_nay",
        ngaydauky=ngaydauky, loai_gia=loai_gia, so_ho=so_ho,
    )
    v_tien = s_tien.state
    return v_tt, v_tien, s_tien


@contextmanager
def _moi_truong(db_path: pathlib.Path, frozen_today: date):
    """Trỏ DB_PATH sang file tạm và đóng băng ngày cho utils/sensor/views."""
    orig_tinh_ky = U.tinh_ky_hien_tai_cong_to

    def _wrapped_tinh_ky(*args, **kwargs):
        if kwargs.get("today") is None:
            kwargs["today"] = frozen_today
        return orig_tinh_ky(*args, **kwargs)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(frozen_today.year, frozen_today.month, frozen_today.day, 12, 0, 0, tzinfo=tz)

    with (
        patch.object(U, "DB_PATH", str(db_path)),
        patch.object(U, "tinh_ky_hien_tai_cong_to", side_effect=_wrapped_tinh_ky),
        patch.object(S.dt_util, "now", return_value=datetime(frozen_today.year, frozen_today.month, frozen_today.day, 12, 0, 0)),
        patch.object(V, "datetime", _FrozenDatetime),
    ):
        yield


def _tao_chuoi_ngay(userevn: str, start_d: date, daily_kwh_list: list[float], chi_so_dau: float):
    """Sinh các dòng (userevn, dd-mm-yyyy, chi_so, dien_tieu_thu_kwh)."""
    rows = []
    chi_so = chi_so_dau
    cur = start_d
    for kwh in daily_kwh_list:
        if kwh is not None:
            chi_so = round(chi_so + kwh, 2)
        rows.append((userevn, cur.strftime("%d-%m-%Y"), chi_so, kwh))
        cur += timedelta(days=1)
    return rows


class WebUIApiGiaDienTest(unittest.TestCase):
    def _run_get(self, view, request, **kwargs):
        return asyncio.run(view.get(request, **kwargs))

    def test_a_sinh_hoat_daily_sap_xep_va_doi_gia_01_11(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            # Tạo dữ liệu qua ranh giới tháng 10/2026 -> 11/2026 và 12/2025 -> 01/2026
            rows = [
                # Cố tình chèn lộn xộn để kiểm tra sort theo date, không sort chuỗi dd-mm-yyyy
                (ACC_SH, "15-11-2026", 1360, 20),
                (ACC_SH, "31-12-2025", 100, 10),
                (ACC_SH, "01-01-2026", 112, 12),
                (ACC_SH, "05-10-2026", 1060, 60),
                (ACC_SH, "15-10-2026", 1130, 70),
                (ACC_SH, "25-10-2026", 1230, 100),
                (ACC_SH, "01-11-2026", 1280, 50),
                (ACC_SH, "08-11-2026", 1340, 60),
            ]
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1)
            hass = _tao_hass([entry])
            view = V.EVNDailyDataView(hass)

            with _moi_truong(db_path, date(2026, 12, 19)):
                resp = self._run_get(view, _tao_request(hass), account=ACC_SH)

            self.assertEqual(resp.status, 200)
            data = _doc_json(resp)
            expected_keys = {
                "Ngày",
                "Điện tiêu thụ (kWh)",
                "Tiền điện (VND)",
                "Tiền lũy kế kỳ (VND)",
                "Tiêu thụ lũy kế kỳ (kWh)",
                "Đơn giá TB (VND/kWh)",
                "Kỳ",
                "CHISO",
            }
            for item in data:
                self.assertTrue(expected_keys.issubset(item.keys()))

            ngay_list = [item["Ngày"] for item in data]
            self.assertEqual(
                ngay_list,
                [
                    "31-12-2025",
                    "01-01-2026",
                    "05-10-2026",
                    "15-10-2026",
                    "25-10-2026",
                    "01-11-2026",
                    "08-11-2026",
                    "15-11-2026",
                ],
            )

            # Kiểm tra tháng 10 theo biểu cũ 6 bậc (tổng 230 kWh)
            oct_rows = [r for r in data if r["Kỳ"] == "2026-10-01"]
            self.assertEqual(len(oct_rows), 3)
            oct_expected, oct_ct = U.tinhtiendien(
                230, tu_ngay="2026-10-01", den_ngay="2026-10-25", loai_gia="sinh_hoat"
            )
            self.assertIn("6 bậc", oct_ct["Biểu giá"])
            self.assertEqual(sum(r["Tiền điện (VND)"] for r in oct_rows), oct_rows[-1]["Tiền lũy kế kỳ (VND)"])
            self.assertEqual(oct_rows[-1]["Tiền lũy kế kỳ (VND)"], oct_expected)

            # Kiểm tra tháng 11 theo biểu mới 5 bậc QĐ 2892 (tổng 130 kWh)
            nov_rows = [r for r in data if r["Kỳ"] == "2026-11-01"]
            self.assertEqual(len(nov_rows), 3)
            nov_expected, nov_ct = U.tinhtiendien(
                130, tu_ngay="2026-11-01", den_ngay="2026-11-15", loai_gia="sinh_hoat"
            )
            self.assertIn("2892", nov_ct["Biểu giá"])
            self.assertEqual(sum(r["Tiền điện (VND)"] for r in nov_rows), nov_rows[-1]["Tiền lũy kế kỳ (VND)"])
            self.assertEqual(nov_rows[-1]["Tiền lũy kế kỳ (VND)"], nov_expected)

    def test_b_current_period_sinh_hoat_thieu_ngay_giua_ky_khop_sensor(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            # Kỳ tháng 12/2026 (ngaydauky=1), chốt 30-11 = 5000.
            # Ngày 05-12 thiếu dien_tieu_thu_kwh=None nhưng chi_so vẫn tăng đầy đủ.
            rows = [
                (ACC_SH, "30-11-2026", 5000, 12),
                (ACC_SH, "01-12-2026", 5015, 15),
                (ACC_SH, "02-12-2026", 5030, 15),
                (ACC_SH, "05-12-2026", 5090, None),
                (ACC_SH, "10-12-2026", 5160, 14),
                (ACC_SH, "18-12-2026", 5280, 15),
            ]
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1)
            hass = _tao_hass([entry])
            view = V.EVNCurrentPeriodView(hass)

            with _moi_truong(db_path, date(2026, 12, 19)):
                resp = self._run_get(view, _tao_request(hass), account=ACC_SH)
                api_data = _doc_json(resp)
                tieu_thu_sensor, tien_sensor, _ = _dong_bo_sensor_ky_nay(
                    hass, ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1
                )

            self.assertEqual(resp.status, 200)
            self.assertTrue(api_data["has_data"])
            self.assertEqual(api_data["tieu_thu_kwh"], 280)
            self.assertEqual(api_data["tieu_thu_kwh"], tieu_thu_sensor)
            self.assertEqual(api_data["tien_dien"], tien_sensor)

    def test_c_tuy_chinh_vat_10_va_so_ho_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            rows = [
                (ACC_SH, "30-11-2026", 2000, 10),
                (ACC_SH, "10-12-2026", 2150, 150),
                (ACC_SH, "18-12-2026", 2320, 170),
            ]
            _tao_db(db_path, daily_rows=rows)
            custom_bieu = copy.deepcopy(C.BIEU_GIA_MAC_DINH)
            custom_bieu["sinh_hoat"]["phien_ban"][-1]["thue"] = 0.10
            tariff_data = {"loai_gia": custom_bieu}

            entry = _tao_entry(ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=2)
            hass = _tao_hass([entry], tariff_data=tariff_data)
            view = V.EVNCurrentPeriodView(hass)

            with _moi_truong(db_path, date(2026, 12, 19)):
                resp = self._run_get(view, _tao_request(hass), account=ACC_SH)
                api_data = _doc_json(resp)
                _, tien_sensor, _ = _dong_bo_sensor_ky_nay(
                    hass, ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=2
                )

            expected, _ = U.tinhtiendien(
                320,
                tu_ngay="2026-12-01",
                den_ngay="2026-12-18",
                loai_gia="sinh_hoat",
                so_ho=2,
                bang_loai_gia=custom_bieu,
            )
            self.assertEqual(resp.status, 200)
            self.assertEqual(api_data["nhan_thue"], "Thuế 10%")
            self.assertEqual(api_data["so_ho"], 2)
            self.assertEqual(api_data["tien_dien"], expected)
            self.assertEqual(api_data["tien_dien"], tien_sensor)

    def test_d_kinh_doanh_kd_khac_ha_ap_daily_va_current_period(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            rows = [
                (ACC_KD, "30-09-2026", 1000, 10),
                (ACC_KD, "15-10-2026", 1100, 100),
                (ACC_KD, "31-10-2026", 1200, 100),
                (ACC_KD, "10-11-2026", 1320, 120),
                (ACC_KD, "20-11-2026", 1400, 80),
            ]
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_KD, ngaydauky=1, loai_gia="kd_khac_ha_ap", so_ho=1)
            hass = _tao_hass([entry])
            daily_view = V.EVNDailyDataView(hass)
            cur_view = V.EVNCurrentPeriodView(hass)

            with _moi_truong(db_path, date(2026, 11, 20)):
                daily_resp = self._run_get(daily_view, _tao_request(hass), account=ACC_KD)
                daily_data = _doc_json(daily_resp)
                cur_resp = self._run_get(cur_view, _tao_request(hass), account=ACC_KD)
                cur_data = _doc_json(cur_resp)
                _, tien_sensor, _ = _dong_bo_sensor_ky_nay(
                    hass, ACC_KD, ngaydauky=1, loai_gia="kd_khac_ha_ap", so_ho=1
                )

            self.assertEqual(daily_resp.status, 200)
            self.assertEqual(cur_resp.status, 200)

            oct_end = [r for r in daily_data if r["Ngày"] == "31-10-2026"][0]
            expected_oct_kd = round(200 * 3152 * 1.08)
            expected_oct_sh, _ = U.tinhtiendien(
                200, tu_ngay="2026-10-01", den_ngay="2026-10-31", loai_gia="sinh_hoat"
            )
            self.assertEqual(oct_end["Tiền lũy kế kỳ (VND)"], expected_oct_kd)
            self.assertNotEqual(oct_end["Tiền lũy kế kỳ (VND)"], expected_oct_sh)

            nov_end = [r for r in daily_data if r["Ngày"] == "20-11-2026"][0]
            expected_nov_kd = round(200 * 3089 * 1.08)
            self.assertEqual(nov_end["Tiền lũy kế kỳ (VND)"], expected_nov_kd)
            self.assertEqual(cur_data["tien_dien"], expected_nov_kd)
            self.assertEqual(cur_data["tien_dien"], tien_sensor)

    def test_e_ky_vat_qua_ngay_doi_gia_01_11_sinh_hoat_va_kinh_doanh(self):
        # Case 1: sinh_hoat, ngaydauky=15, 15-10-2026..14-11-2026 (31 ngày), tổng 447 kWh -> 1.300.277 đ
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "case1.db"
            kwh_list = [14] * 18 + [15] * 13  # 252 + 195 = 447 kWh (31 ngày)
            self.assertEqual(sum(kwh_list), 447)
            rows = [(ACC_SH, "14-10-2026", 1000, 12)] + _tao_chuoi_ngay(
                ACC_SH, date(2026, 10, 15), kwh_list, 1000
            )
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_SH, ngaydauky=15, loai_gia="sinh_hoat", so_ho=1)
            hass = _tao_hass([entry])

            with _moi_truong(db_path, date(2026, 11, 14)):
                daily_data = _doc_json(
                    self._run_get(V.EVNDailyDataView(hass), _tao_request(hass), account=ACC_SH)
                )
                cur_data = _doc_json(
                    self._run_get(V.EVNCurrentPeriodView(hass), _tao_request(hass), account=ACC_SH)
                )
                _, tien_sensor, _ = _dong_bo_sensor_ky_nay(
                    hass, ACC_SH, ngaydauky=15, loai_gia="sinh_hoat", so_ho=1
                )

            row_14_11 = [r for r in daily_data if r["Ngày"] == "14-11-2026"][0]
            self.assertEqual(row_14_11["Tiền lũy kế kỳ (VND)"], 1300277)
            self.assertEqual(cur_data["tien_dien"], 1300277)
            self.assertEqual(cur_data["tien_dien"], tien_sensor)

        # Case 2: kd_khac_ha_ap, ngaydauky=24, 24-10-2026..23-11-2026,
        # chi_so mốc 23-10=4776, 31-10=5287 (+511), 23-11=6086 (+799), tổng 1310 kWh -> 4.405.086 đ
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "case2.db"
            oct_kwh = [64] * 7 + [63]  # 8 ngày: 24-10..31-10 = 511 kWh
            nov_kwh = [35] * 17 + [34] * 6  # 23 ngày: 01-11..23-11 = 799 kWh
            self.assertEqual(sum(oct_kwh), 511)
            self.assertEqual(sum(nov_kwh), 799)
            rows = (
                [(ACC_KD, "23-10-2026", 4776, 0)]
                + _tao_chuoi_ngay(ACC_KD, date(2026, 10, 24), oct_kwh, 4776)
                + _tao_chuoi_ngay(ACC_KD, date(2026, 11, 1), nov_kwh, 5287)
            )
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_KD, ngaydauky=24, loai_gia="kd_khac_ha_ap", so_ho=1)
            hass = _tao_hass([entry])

            with _moi_truong(db_path, date(2026, 11, 23)):
                daily_data = _doc_json(
                    self._run_get(V.EVNDailyDataView(hass), _tao_request(hass), account=ACC_KD)
                )
                cur_data = _doc_json(
                    self._run_get(V.EVNCurrentPeriodView(hass), _tao_request(hass), account=ACC_KD)
                )
                _, tien_sensor, _ = _dong_bo_sensor_ky_nay(
                    hass, ACC_KD, ngaydauky=24, loai_gia="kd_khac_ha_ap", so_ho=1
                )

            row_23_11 = [r for r in daily_data if r["Ngày"] == "23-11-2026"][0]
            self.assertEqual(row_23_11["Tiền lũy kế kỳ (VND)"], 4405086)
            self.assertEqual(cur_data["tien_dien"], 4405086)
            self.assertEqual(cur_data["tien_dien"], tien_sensor)

    def test_f_monthly_bill_query_ngaydauky_va_options_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            daily_rows = [
                (ACC_SH, "14-10-2026", 1000, 10),
                (ACC_SH, "20-10-2026", 1060, 60),
                (ACC_SH, "10-11-2026", 1160, 100),
                (ACC_SH, "20-11-2026", 1220, 60),
            ]
            bill_rows = [
                (ACC_SH, 10, 2026, None, 250),
                (ACC_SH, 11, 2026, 1061996, 380),
            ]
            _tao_db(db_path, daily_rows=daily_rows, bill_rows=bill_rows)
            entry = _tao_entry(ACC_SH, ngaydauky=1, loai_gia="sinh_hoat", so_ho=2)
            hass = _tao_hass([entry])

            with _moi_truong(db_path, date(2026, 11, 20)):
                # 1) /api/npc/monthly
                monthly_resp = self._run_get(
                    V.EVNMonthlyDataView(hass), _tao_request(hass), account=ACC_SH
                )
                self.assertEqual(monthly_resp.status, 200)
                monthly_data = _doc_json(monthly_resp)
                self.assertEqual(len(monthly_data["SanLuong"]), 2)
                self.assertEqual(len(monthly_data["TienDien"]), 1)
                self.assertEqual(monthly_data["TienDien"][0]["Tháng"], 11)
                self.assertEqual(monthly_data["TienDien"][0]["Năm"], 2026)
                self.assertEqual(monthly_data["TienDien"][0]["Tiền Điện"], 1061996)
                self.assertIn("current_period", monthly_data)
                self.assertIn("tariff_info", monthly_data)
                self.assertEqual(monthly_data["tariff_info"]["loai_gia"], "sinh_hoat")
                self.assertEqual(monthly_data["tariff_info"]["so_ho"], 2)

                # 2) /api/npc/daily?ngaydauky=15
                daily_15_resp = self._run_get(
                    V.EVNDailyDataView(hass),
                    _tao_request(hass, {"ngaydauky": "15"}),
                    account=ACC_SH,
                )
                self.assertEqual(daily_15_resp.status, 200)
                daily_15 = _doc_json(daily_15_resp)
                by_date = {r["Ngày"]: r["Kỳ"] for r in daily_15}
                self.assertEqual(by_date["14-10-2026"], "2026-09-15")
                self.assertEqual(by_date["20-10-2026"], "2026-10-15")
                self.assertEqual(by_date["10-11-2026"], "2026-10-15")
                self.assertEqual(by_date["20-11-2026"], "2026-11-15")

                # 3) /api/npc/daily?ngaydauky=invalid không lỗi 500
                daily_bad_resp = self._run_get(
                    V.EVNDailyDataView(hass),
                    _tao_request(hass, {"ngaydauky": "invalid"}),
                    account=ACC_SH,
                )
                self.assertEqual(daily_bad_resp.status, 200)

                # 4) /api/npc/options
                opt_resp = self._run_get(V.EVNOptionsView(hass), _tao_request(hass))
                self.assertEqual(opt_resp.status, 200)
                accounts = json.loads(_doc_json(opt_resp)["accounts_json"])
                self.assertEqual(len(accounts), 1)
                self.assertEqual(accounts[0]["ngaydauky"], 1)
                self.assertEqual(accounts[0]["loai_gia"], "sinh_hoat")
                self.assertEqual(accounts[0]["so_ho"], 2)

    def test_g_cong_to_ngung_ghi_du_lieu_cu(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "test.db"
            rows = [
                (ACC_OLD, "15-08-2026", 800, 10),
                (ACC_OLD, "31-08-2026", 960, 12),
            ]
            _tao_db(db_path, daily_rows=rows)
            entry = _tao_entry(ACC_OLD, ngaydauky=1, loai_gia="sinh_hoat", so_ho=1)
            hass = _tao_hass([entry])

            with _moi_truong(db_path, date(2026, 12, 19)):
                resp = self._run_get(
                    V.EVNCurrentPeriodView(hass), _tao_request(hass), account=ACC_OLD
                )
            self.assertEqual(resp.status, 200)
            data = _doc_json(resp)
            self.assertFalse(data["has_data"])
            self.assertEqual(data["tieu_thu_kwh"], 0)
            self.assertEqual(data["tien_dien"], 0)

    def test_h_chong_hoi_quy_webui_js_khong_hardcode_bang_gia(self):
        forbidden_tokens = (
            "1984",
            "2050",
            "2380",
            "2998",
            "3350",
            "3460",
            "0.08",
            "Thuế 8%",
            "tinhTienDien",
            "calculateDailyCostWithTiers",
            "calculateCostFromTiers",
        )
        js_files = sorted(WEBUI_JS_DIR.glob("*.js"))
        self.assertGreater(len(js_files), 0)
        offenders = []
        for js_file in js_files:
            content = js_file.read_text(encoding="utf-8")
            for token in forbidden_tokens:
                if token in content:
                    offenders.append(f"{js_file.name}: {token}")
        self.assertEqual(offenders, [], f"Phát hiện bảng giá/VAT/hàm cũ trong JS: {offenders}")


if __name__ == "__main__":
    unittest.main()
