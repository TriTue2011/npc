"""Test parse/format bậc thang, tariff_store.py và EVNOptionsFlowHandler.

Cô lập sys.modules['homeassistant*'] trong try/finally để không xung đột
với các tệp test khác khi chạy pytest chung.
Toàn bộ dữ liệu trong tệp là dữ liệu tự tạo.
"""
from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from datetime import date

import pytest

NPC_DIR = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "npc"
PKG_NAME = "npc_options_test_pkg"


class _FakeStore:
    """Stub nhẹ thay homeassistant.helpers.storage.Store."""

    instances: dict[tuple[int, str], "_FakeStore"] = {}

    def __init__(self, hass, version, key):
        self.hass = hass
        self.version = version
        self.key = key
        self.saved = None
        self.save_count = 0
        self.load_count = 0
        _FakeStore.instances[(version, key)] = self

    async def async_load(self):
        self.load_count += 1
        return copy.deepcopy(self.saved)

    async def async_save(self, data):
        self.save_count += 1
        self.saved = copy.deepcopy(data)


def _load_modules():
    """Load const, utils, tariff_store, config_flow với stub HA cô lập."""
    ha_names = [
        "homeassistant",
        "homeassistant.config_entries",
        "homeassistant.helpers",
        "homeassistant.helpers.selector",
        "homeassistant.helpers.storage",
    ]
    saved = {name: sys.modules.get(name) for name in ha_names}

    ha = types.ModuleType("homeassistant")
    ha.__path__ = []

    ha_cfg = types.ModuleType("homeassistant.config_entries")

    class _BaseFlow:
        def __init__(self):
            self.hass = None
            self.context = {}

        def async_show_form(
            self,
            *,
            step_id,
            data_schema=None,
            errors=None,
            description_placeholders=None,
        ):
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders or {},
            }

        def async_show_menu(self, *, step_id, menu_options):
            return {
                "type": "menu",
                "step_id": step_id,
                "menu_options": list(menu_options),
            }

        def async_create_entry(self, *, title, data):
            return {"type": "create_entry", "title": title, "data": data}

        def async_abort(self, *, reason):
            return {"type": "abort", "reason": reason}

    class ConfigFlow(_BaseFlow):
        def __init_subclass__(cls, domain=None, **kwargs):
            super().__init_subclass__(**kwargs)
            cls.domain = domain

    class OptionsFlow(_BaseFlow):
        pass

    ha_cfg.ConfigFlow = ConfigFlow
    ha_cfg.OptionsFlow = OptionsFlow

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []

    ha_selector = types.ModuleType("homeassistant.helpers.selector")

    class _DummySelector:
        def __init__(self, config=None):
            self.config = config

        def __call__(self, value):
            return value

    class _DummyConfig:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    ha_selector.SelectSelector = _DummySelector
    ha_selector.SelectSelectorConfig = _DummyConfig
    ha_selector.SelectSelectorMode = types.SimpleNamespace(DROPDOWN="dropdown", LIST="list")
    ha_selector.TextSelector = _DummySelector
    ha_selector.TextSelectorConfig = _DummyConfig
    ha_selector.TextSelectorType = types.SimpleNamespace(TEXT="text", PASSWORD="password")
    ha_selector.NumberSelector = _DummySelector
    ha_selector.NumberSelectorConfig = _DummyConfig
    ha_selector.NumberSelectorMode = types.SimpleNamespace(BOX="box", SLIDER="slider")
    ha_selector.BooleanSelector = _DummySelector

    ha_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_storage.Store = _FakeStore

    stubs = {
        "homeassistant": ha,
        "homeassistant.config_entries": ha_cfg,
        "homeassistant.helpers": ha_helpers,
        "homeassistant.helpers.selector": ha_selector,
        "homeassistant.helpers.storage": ha_storage,
    }

    try:
        sys.modules.update(stubs)
        pkg = types.ModuleType(PKG_NAME)
        pkg.__path__ = [str(NPC_DIR)]
        sys.modules[PKG_NAME] = pkg

        modules = {}
        for mod_name in ("const", "utils", "tariff_store", "npc_api", "config_flow"):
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
            modules["tariff_store"],
            modules["config_flow"],
        )
    finally:
        for name, old_mod in saved.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod


C, U, TS, CF = _load_modules()


def _with_storage_stub(coro_fn):
    """Chạy coroutine có stub homeassistant.helpers.storage.Store rồi khôi phục."""
    ha_names = [
        "homeassistant",
        "homeassistant.helpers",
        "homeassistant.helpers.storage",
    ]
    saved = {name: sys.modules.get(name) for name in ha_names}
    ha = types.ModuleType("homeassistant")
    ha.__path__ = []
    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []
    ha_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_storage.Store = _FakeStore
    try:
        sys.modules.update(
            {
                "homeassistant": ha,
                "homeassistant.helpers": ha_helpers,
                "homeassistant.helpers.storage": ha_storage,
            }
        )
        return asyncio.run(coro_fn())
    finally:
        for name, old_mod in saved.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod


class _FakeCoordinator:
    def __init__(self, data=None):
        self.data = data if data is not None else {"ok": True}
        self.updated_calls = []

    def async_set_updated_data(self, data):
        self.updated_calls.append(data)


def _tao_hass(store=None, coordinators=None):
    domain_data = {}
    if store is not None:
        domain_data["tariff_store"] = store
    if coordinators:
        for entry_id, coord in coordinators.items():
            domain_data[entry_id] = {"coordinator": coord}
    return types.SimpleNamespace(data={C.DOMAIN: domain_data})


def _tao_entry(data=None, options=None, entry_id="entry_1"):
    return types.SimpleNamespace(
        entry_id=entry_id,
        data=data or {C.CONF_NGAYDAUKY: 1},
        options=options if options is not None else {},
    )


# ---------------------------------------------------------------------------
# 1. parse_chuoi_bac_thang & format_chuoi_bac_thang
# ---------------------------------------------------------------------------
class ParseFormatBacThangTest(unittest.TestCase):
    def test_parse_hop_le_5_bac_6_bac_va_dau_phan_tach(self):
        s5 = "100:1901, 200:2289, 400:2894, 700:3456, :3844"
        expected5 = [
            (100, 1901),
            (100, 2289),
            (200, 2894),
            (300, 3456),
            (None, 3844),
        ]
        self.assertEqual(U.parse_chuoi_bac_thang(s5), expected5)
        self.assertEqual(U.format_chuoi_bac_thang(U.parse_chuoi_bac_thang(s5)), s5)

        s6 = "50:1984; 100:2050\n200:2380, 300:2998; 400:3350\n:3460"
        expected6 = [
            (50, 1984),
            (50, 2050),
            (100, 2380),
            (100, 2998),
            (100, 3350),
            (None, 3460),
        ]
        parsed6 = U.parse_chuoi_bac_thang(s6)
        self.assertEqual(parsed6, expected6)
        chuan_s6 = "50:1984, 100:2050, 200:2380, 300:2998, 400:3350, :3460"
        self.assertEqual(U.format_chuoi_bac_thang(parsed6), chuan_s6)
        self.assertEqual(U.format_chuoi_bac_thang(U.parse_chuoi_bac_thang(chuan_s6)), chuan_s6)

    def test_parse_loi_dau_vao(self):
        bad_inputs = [
            "",
            "   ",
            "100-1901, :2000",
            "100:1901:2, :2000",
            "200:1901, 100:2289, :3000",
            "100:1901, 100:2289, :3000",
            "0:1901, :2000",
            "-50:1901, :2000",
            "50.5:1901, :2000",
            "100:0, :2000",
            "100:-1901, :2000",
            "100:1901, 200:2289",
            ":1901, 200:2289",
            ":1901, :2289",
        ]
        for raw in bad_inputs:
            with self.subTest(raw=raw):
                with pytest.raises(ValueError):
                    U.parse_chuoi_bac_thang(raw)


# ---------------------------------------------------------------------------
# 2. tariff_store.py
# ---------------------------------------------------------------------------
class TariffStoreTest(unittest.TestCase):
    def test_tao_du_lieu_mac_dinh_15_loai_va_json_serializable(self):
        data = TS.tao_du_lieu_bieu_gia_mac_dinh()
        self.assertEqual(len(data["loai_gia"]), 15)
        self.assertEqual(data["version"], C.TARIFF_STORAGE_VERSION)
        self.assertTrue(data["thap_diem_chu_nhat"])
        roundtrip = json.loads(json.dumps(data, ensure_ascii=False))
        self.assertEqual(roundtrip, data)

    def test_hop_nhat_bieu_gia_mac_dinh(self):
        data_none, changed_none = TS.hop_nhat_bieu_gia_mac_dinh(None)
        self.assertTrue(changed_none)
        self.assertEqual(len(data_none["loai_gia"]), 15)

        data_empty, changed_empty = TS.hop_nhat_bieu_gia_mac_dinh({})
        self.assertTrue(changed_empty)
        self.assertEqual(len(data_empty["loai_gia"]), 15)

        # Dữ liệu cũ đã sửa không bị ghi đè, mã thiếu được thêm vào
        partial = copy.deepcopy(data_none)
        partial["loai_gia"]["sx_ha_ap"]["ten"] = "Tên tự chỉnh"
        del partial["loai_gia"]["hcsn_chieu_sang_ha_ap"]
        merged, changed_merge = TS.hop_nhat_bieu_gia_mac_dinh(partial)
        self.assertTrue(changed_merge)
        self.assertEqual(merged["loai_gia"]["sx_ha_ap"]["ten"], "Tên tự chỉnh")
        self.assertIn("hcsn_chieu_sang_ha_ap", merged["loai_gia"])

        # Đã đủ mã rồi thì changed=False
        merged_again, changed_again = TS.hop_nhat_bieu_gia_mac_dinh(merged)
        self.assertFalse(changed_again)
        self.assertEqual(merged_again, merged)

    def test_cap_nhat_loai_gia_giu_lich_su_ghi_de_va_don_180_ngay(self):
        base = TS.tao_du_lieu_bieu_gia_mac_dinh()
        orig = copy.deepcopy(base)

        # Thêm phiên bản mới giữ nguyên bản cũ và không mutate input
        updated = TS.cap_nhat_loai_gia(
            base,
            "hcsn_chieu_sang_ha_ap",
            ten="Tên mới",
            phien_ban_moi={"ten": "Bản 2026-12", "thue": 0.08, "don_gia": 2300},
            ngay_ap_dung="2026-12-01",
            ngay_tham_chieu=date(2026, 12, 1),
        )
        self.assertEqual(base, orig)
        self.assertEqual(updated["loai_gia"]["hcsn_chieu_sang_ha_ap"]["ten"], "Tên mới")
        ds = updated["loai_gia"]["hcsn_chieu_sang_ha_ap"]["phien_ban"]
        self.assertEqual([pb["tu_ngay"] for pb in ds], [None, "2026-11-01", "2026-12-01"])

        # Trùng tu_ngay -> ghi đè tại chỗ
        overwritten = TS.cap_nhat_loai_gia(
            updated,
            "hcsn_chieu_sang_ha_ap",
            phien_ban_moi={"ten": "Bản sửa", "thue": 0.1, "don_gia": 2400},
            ngay_ap_dung="2026-12-01",
            ngay_tham_chieu=date(2026, 12, 1),
        )
        ds2 = overwritten["loai_gia"]["hcsn_chieu_sang_ha_ap"]["phien_ban"]
        self.assertEqual(len(ds2), 3)
        self.assertEqual(ds2[-1]["don_gia"], 2400)
        self.assertEqual(ds2[-1]["thue"], 0.1)

        # Tự dọn lịch sử cũ hơn 180 ngày mà vẫn giữ 1 phiên bản nền tại cutoff
        cleaned = TS.cap_nhat_loai_gia(
            overwritten,
            "hcsn_chieu_sang_ha_ap",
            phien_ban_moi={"ten": "Bản 2027-06", "thue": 0.08, "don_gia": 2500},
            ngay_ap_dung="2027-06-01",
            ngay_tham_chieu=date(2027, 6, 1),
        )
        ds3 = cleaned["loai_gia"]["hcsn_chieu_sang_ha_ap"]["phien_ban"]
        # Cutoff = 2027-06-01 - 180d = 2026-12-03 => giữ bản nền cuối (2026-12-01) và bản mới (2027-06-01)
        self.assertEqual([pb["tu_ngay"] for pb in ds3], ["2026-12-01", "2027-06-01"])

    def test_lay_phien_ban_hien_hanh(self):
        data = TS.tao_du_lieu_bieu_gia_mac_dinh()
        kd = data["loai_gia"]["kd_khac_ha_ap"]
        self.assertEqual(TS.lay_phien_ban_hien_hanh(kd, date(2026, 10, 31))["bt"], 3152)
        self.assertEqual(TS.lay_phien_ban_hien_hanh(kd, date(2026, 11, 1))["bt"], 3089)

        # Tất cả phiên bản đều ở tương lai -> fallback bản sớm nhất
        sx = data["loai_gia"]["sx_ha_ap"]
        self.assertEqual(TS.lay_phien_ban_hien_hanh(sx, date(2026, 10, 1))["bt"], 1966)

    def test_tao_ma_them_xoa_va_thap_diem_chu_nhat(self):
        da_co = set()
        m1 = TS.tao_ma_loai_tuy_chinh("Điện xưởng gỗ Đồng Nai", da_co)
        self.assertEqual(m1, "tuy_chinh_dien_xuong_go_dong_nai")
        da_co.add(m1)
        m2 = TS.tao_ma_loai_tuy_chinh("Điện xưởng gỗ Đồng Nai", da_co)
        self.assertEqual(m2, "tuy_chinh_dien_xuong_go_dong_nai_2")
        da_co.add(m2)
        m3 = TS.tao_ma_loai_tuy_chinh("Điện xưởng gỗ Đồng Nai", da_co)
        self.assertEqual(m3, "tuy_chinh_dien_xuong_go_dong_nai_3")

        data = TS.tao_du_lieu_bieu_gia_mac_dinh()
        data2, ma_moi = TS.them_loai_gia_tuy_chinh(
            data,
            ten="Đèn sân vườn",
            kieu=C.KIEU_DON_GIA,
            phien_ban_dau={"ten": "Đèn sân vườn", "thue": 0.08, "don_gia": 2500},
            ngay_ap_dung="2026-11-10",
        )
        self.assertEqual(ma_moi, "tuy_chinh_den_san_vuon")
        self.assertFalse(data2["loai_gia"][ma_moi]["mac_dinh"])
        self.assertNotIn(ma_moi, data["loai_gia"])

        # Chặn xóa loại mặc định
        with pytest.raises(ValueError):
            TS.xoa_loai_gia_tuy_chinh(data2, "sinh_hoat")

        # Xóa loại tùy chỉnh thành công
        data3 = TS.xoa_loai_gia_tuy_chinh(data2, ma_moi)
        self.assertNotIn(ma_moi, data3["loai_gia"])

        # Cập nhật thap_diem_chu_nhat
        data4 = TS.cap_nhat_thap_diem_chu_nhat(data3, False)
        self.assertFalse(data4["thap_diem_chu_nhat"])
        self.assertTrue(data3["thap_diem_chu_nhat"])

    def test_async_load_va_save_thong_bao_coordinator(self):
        async def _run():
            coord1 = _FakeCoordinator({"id": 1})
            coord2 = _FakeCoordinator({"id": 2})
            store = _FakeStore(None, C.TARIFF_STORAGE_VERSION, C.TARIFF_STORAGE_KEY)
            hass = _tao_hass(store=store, coordinators={"e1": coord1, "e2": coord2})

            loaded = await TS.async_load_tariff_data(hass)
            self.assertEqual(len(loaded["loai_gia"]), 15)
            self.assertEqual(store.save_count, 1)

            updated = TS.cap_nhat_thap_diem_chu_nhat(loaded, False)
            await TS.async_save_tariff_data(hass, updated)
            self.assertEqual(store.save_count, 2)
            self.assertFalse(hass.data[C.DOMAIN]["tariff_data"]["thap_diem_chu_nhat"])
            self.assertFalse(store.saved["thap_diem_chu_nhat"])
            self.assertEqual(len(coord1.updated_calls), 1)
            self.assertEqual(len(coord2.updated_calls), 1)

        _with_storage_stub(_run)


# ---------------------------------------------------------------------------
# 3. EVNOptionsFlowHandler
# ---------------------------------------------------------------------------
class OptionsFlowTest(unittest.TestCase):
    def _tao_flow(self, entry=None, store=None, coordinators=None):
        entry = entry or _tao_entry()
        store = store or _FakeStore(None, C.TARIFF_STORAGE_VERSION, C.TARIFF_STORAGE_KEY)
        hass = _tao_hass(store=store, coordinators=coordinators)
        flow = CF.EVNOptionsFlowHandler(entry)
        flow.hass = hass
        return flow, hass, store

    def test_init_menu_4_muc(self):
        async def _run():
            flow, _, _ = self._tao_flow()
            res = await flow.async_step_init()
            self.assertEqual(res["type"], "menu")
            self.assertEqual(
                res["menu_options"],
                ["cong_to", "bieu_gia", "them_loai_gia", "cai_dat_khung_gio"],
            )

        _with_storage_stub(_run)

    def test_cong_to_luu_fallback_va_validate_so_ho(self):
        async def _run():
            entry = _tao_entry(
                options={
                    C.CONF_NGAYDAUKY: 15,
                    C.CONF_LOAI_GIA: "ma_cu_da_xoa",
                    C.CONF_SO_HO: 2,
                }
            )
            flow, _, _ = self._tao_flow(entry=entry)

            # Hiển thị form với fallback loai_gia về LOAI_GIA_MAC_DINH
            form = await flow.async_step_cong_to()
            self.assertEqual(form["type"], "form")
            defaults = {k.schema: k.default() for k in form["data_schema"].schema}
            self.assertEqual(defaults[C.CONF_LOAI_GIA], C.LOAI_GIA_MAC_DINH)
            self.assertEqual(defaults[C.CONF_SO_HO], 2)

            # Báo lỗi khi so_ho không hợp lệ
            err_form = await flow.async_step_cong_to(
                {
                    C.CONF_NGAYDAUKY: 10,
                    C.CONF_LOAI_GIA: "sx_ha_ap",
                    C.CONF_SO_HO: 0,
                }
            )
            self.assertEqual(err_form["type"], "form")
            self.assertEqual(err_form["errors"][C.CONF_SO_HO], "invalid_households")

            # Lưu hợp lệ
            saved = await flow.async_step_cong_to(
                {
                    C.CONF_NGAYDAUKY: 10,
                    C.CONF_LOAI_GIA: "sx_ha_ap",
                    C.CONF_SO_HO: 3,
                }
            )
            self.assertEqual(saved["type"], "create_entry")
            self.assertEqual(
                saved["data"],
                {
                    C.CONF_NGAYDAUKY: 10,
                    C.CONF_LOAI_GIA: "sx_ha_ap",
                    C.CONF_SO_HO: 3,
                },
            )

        _with_storage_stub(_run)

    def test_bieu_gia_sua_3_kieu_validate_va_chan_xoa_mac_dinh(self):
        async def _run():
            coord = _FakeCoordinator()
            flow, hass, _ = self._tao_flow(coordinators={"e1": coord})

            # 1) Sửa kiểu bac_thang với ngày mới -> giữ lịch sử cũ
            await flow.async_step_bieu_gia({"ma_loai_gia": "sinh_hoat"})
            res_bt = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "Sinh hoạt tùy chỉnh",
                    "bac_text": "100:2000, :3500",
                    "thue_phan_tram": 8,
                    "ngay_ap_dung": "2026-12-15",
                }
            )
            self.assertEqual(res_bt["type"], "create_entry")
            ds_sh = hass.data[C.DOMAIN]["tariff_data"]["loai_gia"]["sinh_hoat"]["phien_ban"]
            self.assertIn("2026-11-01", [pb["tu_ngay"] for pb in ds_sh])
            self.assertIn("2026-12-15", [pb["tu_ngay"] for pb in ds_sh])

            # 2) Chặn xóa loại mặc định
            res_del_def = await flow.async_step_bieu_gia_sua({"xoa_loai_gia": True})
            self.assertEqual(res_del_def["errors"]["base"], "cannot_delete_default")

            # 3) Validate lỗi trên bac_thang
            res_err_bt = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "   ",
                    "bac_text": "100:2000",
                    "thue_phan_tram": 150,
                    "ngay_ap_dung": "khong-phai-ngay",
                }
            )
            self.assertEqual(res_err_bt["errors"]["ten"], "empty_name")
            self.assertEqual(res_err_bt["errors"]["bac_text"], "invalid_tiers")
            self.assertEqual(res_err_bt["errors"]["thue_phan_tram"], "invalid_vat")
            self.assertEqual(res_err_bt["errors"]["ngay_ap_dung"], "invalid_date")

            # 4) Sửa kiểu khung_gio với gia_td và gia_cd rỗng
            await flow.async_step_bieu_gia({"ma_loai_gia": "sx_ha_ap"})
            res_err_kg = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "SX hạ áp",
                    "gia_bt": -100,
                    "gia_td": "abc",
                    "gia_cd": "",
                    "thue_phan_tram": 8,
                    "ngay_ap_dung": "2026-12-15",
                }
            )
            self.assertEqual(res_err_kg["errors"]["gia_bt"], "invalid_price")
            self.assertEqual(res_err_kg["errors"]["gia_td"], "invalid_price")

            res_kg = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "SX hạ áp mới",
                    "gia_bt": 2100,
                    "gia_td": "",
                    "gia_cd": "",
                    "thue_phan_tram": 8,
                    "ngay_ap_dung": "2026-12-15",
                }
            )
            self.assertEqual(res_kg["type"], "create_entry")
            pb_sx = hass.data[C.DOMAIN]["tariff_data"]["loai_gia"]["sx_ha_ap"]["phien_ban"][-1]
            self.assertEqual(pb_sx["bt"], 2100)
            self.assertIsNone(pb_sx["td"])
            self.assertIsNone(pb_sx["cd"])

            # 5) Sửa kiểu don_gia + validate giá âm
            await flow.async_step_bieu_gia({"ma_loai_gia": "hcsn_chieu_sang_ha_ap"})
            res_err_dg = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "HCSN",
                    "don_gia": 0,
                    "thue_phan_tram": 8,
                    "ngay_ap_dung": "2026-12-15",
                }
            )
            self.assertEqual(res_err_dg["errors"]["don_gia"], "invalid_price")

            res_dg = await flow.async_step_bieu_gia_sua(
                {
                    "ten": "HCSN mới",
                    "don_gia": 2250,
                    "thue_phan_tram": 10,
                    "ngay_ap_dung": "2026-12-15",
                }
            )
            self.assertEqual(res_dg["type"], "create_entry")
            ds_dg = hass.data[C.DOMAIN]["tariff_data"]["loai_gia"]["hcsn_chieu_sang_ha_ap"]["phien_ban"]
            self.assertEqual(ds_dg[-1]["don_gia"], 2250)
            self.assertEqual(ds_dg[-1]["thue"], 0.1)
            self.assertGreaterEqual(len(coord.updated_calls), 3)

        _with_storage_stub(_run)

    def test_them_loai_gia_va_xoa_loai_tuy_chinh_chuyen_cong_to(self):
        async def _run():
            flow, hass, _ = self._tao_flow()

            # Validate tên rỗng
            err_step1 = await flow.async_step_them_loai_gia({"ten": "  ", "kieu": C.KIEU_DON_GIA})
            self.assertEqual(err_step1["errors"]["ten"], "empty_name")

            # Thêm mới hợp lệ
            step2 = await flow.async_step_them_loai_gia(
                {"ten": "Bơm nước xã", "kieu": C.KIEU_DON_GIA}
            )
            self.assertEqual(step2["step_id"], "them_loai_gia_chi_tiet")

            done = await flow.async_step_them_loai_gia_chi_tiet(
                {
                    "don_gia": 1950,
                    "thue_phan_tram": 8,
                    "ngay_ap_dung": "2026-11-20",
                }
            )
            self.assertEqual(done["type"], "create_entry")
            ma_moi = "tuy_chinh_bom_nuoc_xa"
            self.assertIn(ma_moi, hass.data[C.DOMAIN]["tariff_data"]["loai_gia"])

            # Xóa loại tùy chỉnh đang gắn trên entry -> chuyển về LOAI_GIA_MAC_DINH
            entry_using = _tao_entry(
                options={C.CONF_NGAYDAUKY: 5, C.CONF_LOAI_GIA: ma_moi, C.CONF_SO_HO: 1}
            )
            flow2 = CF.EVNOptionsFlowHandler(entry_using)
            flow2.hass = hass
            await flow2.async_step_bieu_gia({"ma_loai_gia": ma_moi})
            deleted = await flow2.async_step_bieu_gia_sua({"xoa_loai_gia": True})
            self.assertEqual(deleted["type"], "create_entry")
            self.assertEqual(deleted["data"][C.CONF_LOAI_GIA], C.LOAI_GIA_MAC_DINH)
            self.assertNotIn(ma_moi, hass.data[C.DOMAIN]["tariff_data"]["loai_gia"])

        _with_storage_stub(_run)

    def test_cai_dat_khung_gio_bat_tat_thap_diem_chu_nhat(self):
        async def _run():
            flow, hass, _ = self._tao_flow()
            res_off = await flow.async_step_cai_dat_khung_gio({"thap_diem_chu_nhat": False})
            self.assertEqual(res_off["type"], "create_entry")
            self.assertFalse(hass.data[C.DOMAIN]["tariff_data"]["thap_diem_chu_nhat"])

            res_on = await flow.async_step_cai_dat_khung_gio({"thap_diem_chu_nhat": True})
            self.assertEqual(res_on["type"], "create_entry")
            self.assertTrue(hass.data[C.DOMAIN]["tariff_data"]["thap_diem_chu_nhat"])

        _with_storage_stub(_run)


if __name__ == "__main__":
    unittest.main()
