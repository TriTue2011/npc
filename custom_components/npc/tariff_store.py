"""Lưu trữ và quản lý biểu giá điện tùy chỉnh qua Home Assistant Store.

Tách riêng các hàm thuần logic khỏi lời gọi Store để có thể kiểm thử độc lập
và tránh circular import trên Home Assistant 2023.7.3.
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
import logging
import re
from typing import Any
import unicodedata

from .const import (
    BIEU_GIA_MAC_DINH,
    DOMAIN,
    KHUNG_GIO_MAC_DINH,
    KIEU_BAC_THANG,
    KIEU_DON_GIA,
    KIEU_KHUNG_GIO,
    TARIFF_HISTORY_RETENTION_DAYS,
    TARIFF_STORAGE_KEY,
    TARIFF_STORAGE_VERSION,
    THUE_GTGT_MAC_DINH,
)

_LOGGER = logging.getLogger(__name__)

_CAC_KIEU_HOP_LE = (KIEU_BAC_THANG, KIEU_KHUNG_GIO, KIEU_DON_GIA)
_RE_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RE_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _chuan_hoa_ngay_iso(value: date | datetime | str | None) -> str | None:
    """Chuẩn hóa mốc ngày áp dụng sang chuỗi ISO YYYY-MM-DD hoặc None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        for fmt in ("%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(s, fmt).date().isoformat()
            except ValueError:
                continue
        if len(s) >= 10 and _RE_ISO_DATE.match(s[:10]):
            if len(s) == 10 or s[10] in ("T", "t", " ", "Z"):
                try:
                    return date.fromisoformat(s[:10]).isoformat()
                except ValueError as err:
                    raise ValueError(f"Định dạng ngày không hợp lệ: {value!r}") from err
        raise ValueError(f"Định dạng ngày không hợp lệ: {value!r}")
    raise ValueError(f"Định dạng ngày không hợp lệ: {value!r}")


def _chuan_hoa_phien_ban(phien_ban: dict[str, Any]) -> dict[str, Any]:
    """Sao chép và chuẩn hóa một phiên bản biểu giá sang dạng JSON-serializable."""
    pb = copy.deepcopy(phien_ban)
    pb["tu_ngay"] = _chuan_hoa_ngay_iso(pb.get("tu_ngay"))
    if "thue" not in pb or pb["thue"] is None:
        pb["thue"] = THUE_GTGT_MAC_DINH
    if "bac" in pb and pb["bac"] is not None:
        pb["bac"] = [[muc[0], muc[1]] for muc in pb["bac"]]
    return pb


def _sap_xep_phien_ban(phien_ban: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sắp xếp danh sách phiên bản tăng dần theo tu_ngay (None đứng đầu)."""

    def _khoa(pb: dict[str, Any]) -> tuple[int, str]:
        tu_ngay = _chuan_hoa_ngay_iso(pb.get("tu_ngay"))
        if tu_ngay is None:
            return (0, "")
        return (1, tu_ngay)

    return sorted(phien_ban, key=_khoa)


def _chuan_hoa_ngay_tham_chieu(ngay_tham_chieu: date | datetime | None) -> date:
    """Chuyển ngay_tham_chieu về đối tượng date (mặc định date.today())."""
    if isinstance(ngay_tham_chieu, datetime):
        return ngay_tham_chieu.date()
    return ngay_tham_chieu if ngay_tham_chieu is not None else date.today()


def tao_du_lieu_bieu_gia_mac_dinh() -> dict[str, Any]:
    """Tạo cấu trúc dữ liệu biểu giá mặc định hoàn chỉnh, sẵn sàng ghi JSON."""
    loai_gia: dict[str, dict[str, Any]] = {}
    for ma, cfg in BIEU_GIA_MAC_DINH.items():
        muc = copy.deepcopy(cfg)
        muc.setdefault("ma", ma)
        muc["mac_dinh"] = True
        phien_ban = [_chuan_hoa_phien_ban(pb) for pb in muc.get("phien_ban", [])]
        muc["phien_ban"] = _sap_xep_phien_ban(phien_ban)
        loai_gia[ma] = muc

    return {
        "version": TARIFF_STORAGE_VERSION,
        "thap_diem_chu_nhat": bool(KHUNG_GIO_MAC_DINH.get("thap_diem_chu_nhat", True)),
        "loai_gia": loai_gia,
    }


def hop_nhat_bieu_gia_mac_dinh(stored: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
    """Hợp nhất biểu giá mặc định mới mà không ghi đè dữ liệu người dùng đã lưu."""
    if not isinstance(stored, dict) or not isinstance(stored.get("loai_gia"), dict):
        return tao_du_lieu_bieu_gia_mac_dinh(), True

    data = copy.deepcopy(stored)
    changed = False

    if data.get("version") != TARIFF_STORAGE_VERSION:
        data["version"] = TARIFF_STORAGE_VERSION
        changed = True

    if "thap_diem_chu_nhat" not in data:
        data["thap_diem_chu_nhat"] = bool(KHUNG_GIO_MAC_DINH.get("thap_diem_chu_nhat", True))
        changed = True

    defaults = tao_du_lieu_bieu_gia_mac_dinh()["loai_gia"]
    loai_gia = data["loai_gia"]
    for ma, default_cfg in defaults.items():
        if ma not in loai_gia:
            loai_gia[ma] = default_cfg
            changed = True

    return data, changed


def lay_phien_ban_hien_hanh(
    loai_cfg: dict[str, Any],
    ngay_tham_chieu: date | None = None,
) -> dict[str, Any]:
    """Trả phiên bản biểu giá có hiệu lực tại ngày tham chiếu."""
    raw_list = loai_cfg.get("phien_ban") or []
    if not raw_list:
        raise ValueError("Loại giá chưa có phiên bản nào")

    ds = _sap_xep_phien_ban(raw_list)
    ngay_iso = _chuan_hoa_ngay_tham_chieu(ngay_tham_chieu).isoformat()

    hien_hanh: dict[str, Any] | None = None
    for pb in ds:
        tu_ngay = _chuan_hoa_ngay_iso(pb.get("tu_ngay"))
        if tu_ngay is None or tu_ngay <= ngay_iso:
            hien_hanh = pb
        else:
            break

    return hien_hanh if hien_hanh is not None else ds[0]


def don_lich_su_cu(
    phien_ban: list[dict[str, Any]],
    ngay_tham_chieu: date | None = None,
    giu_ngay: int = TARIFF_HISTORY_RETENTION_DAYS,
) -> list[dict[str, Any]]:
    """Dọn các phiên bản cũ quá hạn lưu giữ, luôn giữ lại bản nền gần nhất."""
    if not phien_ban:
        return []

    ds = _sap_xep_phien_ban(phien_ban)
    cutoff_iso = (_chuan_hoa_ngay_tham_chieu(ngay_tham_chieu) - timedelta(days=giu_ngay)).isoformat()

    truoc_cutoff: list[dict[str, Any]] = []
    sau_cutoff: list[dict[str, Any]] = []
    for pb in ds:
        tu_ngay = _chuan_hoa_ngay_iso(pb.get("tu_ngay"))
        if tu_ngay is None or tu_ngay <= cutoff_iso:
            truoc_cutoff.append(pb)
        else:
            sau_cutoff.append(pb)

    if truoc_cutoff:
        return [truoc_cutoff[-1], *sau_cutoff]
    return list(sau_cutoff)


def cap_nhat_loai_gia(
    tariff_data: dict[str, Any],
    ma: str,
    *,
    ten: str | None = None,
    phien_ban_moi: dict[str, Any],
    ngay_ap_dung: date | datetime | str | None = None,
    ngay_tham_chieu: date | None = None,
) -> dict[str, Any]:
    """Thêm hoặc thay thế phiên bản cho một loại giá mà không mutate đầu vào."""
    data = copy.deepcopy(tariff_data)
    loai_gia = data.get("loai_gia", {})
    if ma not in loai_gia:
        raise KeyError(f"Không tìm thấy loại giá: {ma}")

    loai_cfg = loai_gia[ma]
    if ten is not None:
        ten_sach = str(ten).strip()
        if ten_sach:
            loai_cfg["ten"] = ten_sach

    ref = _chuan_hoa_ngay_tham_chieu(ngay_tham_chieu)
    tu_ngay_iso = _chuan_hoa_ngay_iso(ngay_ap_dung) if ngay_ap_dung is not None else ref.isoformat()

    pb = _chuan_hoa_phien_ban(phien_ban_moi)
    pb["tu_ngay"] = tu_ngay_iso

    ds = list(loai_cfg.get("phien_ban", []))
    da_thay = False
    for idx, cu in enumerate(ds):
        if _chuan_hoa_ngay_iso(cu.get("tu_ngay")) == tu_ngay_iso:
            ds[idx] = pb
            da_thay = True
            break
    if not da_thay:
        ds.append(pb)

    ds = _sap_xep_phien_ban(ds)
    loai_cfg["phien_ban"] = don_lich_su_cu(ds, ngay_tham_chieu=ref)
    return data


def tao_ma_loai_tuy_chinh(ten: str, da_ton_tai: set[str] | dict[str, Any]) -> str:
    """Sinh mã định danh duy nhất không dấu có tiền tố 'tuy_chinh_'."""
    chuan = (ten or "").replace("đ", "d").replace("Đ", "d")
    chuan = unicodedata.normalize("NFKD", chuan)
    chuan = "".join(ch for ch in chuan if not unicodedata.combining(ch))
    chuan = _RE_NON_ALNUM.sub("_", chuan.lower()).strip("_")

    ma_goc = f"tuy_chinh_{chuan}" if chuan else "tuy_chinh_moi"
    if ma_goc not in da_ton_tai:
        return ma_goc

    stt = 2
    while f"{ma_goc}_{stt}" in da_ton_tai:
        stt += 1
    return f"{ma_goc}_{stt}"


def them_loai_gia_tuy_chinh(
    tariff_data: dict[str, Any],
    *,
    ten: str,
    kieu: str,
    phien_ban_dau: dict[str, Any],
    ngay_ap_dung: date | datetime | str | None = None,
    ma: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Thêm một loại giá tùy chỉnh mới và trả về (dữ_liệu_mới, mã_mới)."""
    ten_sach = str(ten).strip() if ten is not None else ""
    if not ten_sach:
        raise ValueError("Tên loại giá không được để trống")
    if kieu not in _CAC_KIEU_HOP_LE:
        raise ValueError(f"Kiểu tính giá không hợp lệ: {kieu!r}")

    data = copy.deepcopy(tariff_data)
    loai_gia = data.setdefault("loai_gia", {})

    ma_yeu_cau = str(ma).strip() if ma is not None else ""
    if ma_yeu_cau and ma_yeu_cau not in loai_gia:
        ma_moi = ma_yeu_cau
    else:
        ma_moi = tao_ma_loai_tuy_chinh(ten_sach, loai_gia)

    tu_ngay_iso = _chuan_hoa_ngay_iso(ngay_ap_dung) if ngay_ap_dung is not None else date.today().isoformat()
    pb = _chuan_hoa_phien_ban(phien_ban_dau)
    pb["tu_ngay"] = tu_ngay_iso

    loai_gia[ma_moi] = {
        "ma": ma_moi,
        "ten": ten_sach,
        "kieu": kieu,
        "mac_dinh": False,
        "phien_ban": [pb],
    }
    return data, ma_moi


def xoa_loai_gia_tuy_chinh(tariff_data: dict[str, Any], ma: str) -> dict[str, Any]:
    """Xóa một loại giá tùy chỉnh (không cho phép xóa loại giá mặc định)."""
    data = copy.deepcopy(tariff_data)
    loai_gia = data.get("loai_gia", {})
    if ma not in loai_gia:
        raise KeyError(f"Không tìm thấy loại giá: {ma}")
    if loai_gia[ma].get("mac_dinh"):
        raise ValueError("Không thể xóa loại giá mặc định")

    del loai_gia[ma]
    return data


def cap_nhat_thap_diem_chu_nhat(tariff_data: dict[str, Any], gia_tri: bool) -> dict[str, Any]:
    """Cập nhật tùy chọn áp dụng khung giờ thấp điểm 00:00–06:00 vào Chủ nhật."""
    data = copy.deepcopy(tariff_data)
    data["thap_diem_chu_nhat"] = bool(gia_tri)
    return data


def lay_bang_loai_gia(hass: Any) -> dict[str, dict[str, Any]]:
    """Đọc nhanh bảng loại giá từ cache đồng bộ trong hass.data."""
    if hass is not None:
        tariff_data = hass.data.get(DOMAIN, {}).get("tariff_data")
        if isinstance(tariff_data, dict):
            loai_gia = tariff_data.get("loai_gia")
            if isinstance(loai_gia, dict) and loai_gia:
                return loai_gia
    return tao_du_lieu_bieu_gia_mac_dinh()["loai_gia"]


async def async_load_tariff_data(hass: Any) -> dict[str, Any]:
    """Nạp dữ liệu biểu giá từ HA Store và hợp nhất các loại mặc định mới nếu có."""
    from homeassistant.helpers.storage import Store

    domain_data = hass.data.setdefault(DOMAIN, {})
    store = domain_data.get("tariff_store") or Store(
        hass,
        TARIFF_STORAGE_VERSION,
        TARIFF_STORAGE_KEY,
    )
    stored = await store.async_load()
    data, changed = hop_nhat_bieu_gia_mac_dinh(stored)
    if changed:
        await store.async_save(data)

    domain_data["tariff_store"] = store
    domain_data["tariff_data"] = data
    return data


async def async_save_tariff_data(hass: Any, tariff_data: dict[str, Any]) -> None:
    """Lưu dữ liệu biểu giá vào HA Store, cập nhật cache và báo các coordinator."""
    from homeassistant.helpers.storage import Store

    domain_data = hass.data.setdefault(DOMAIN, {})
    store = domain_data.get("tariff_store") or Store(
        hass,
        TARIFF_STORAGE_VERSION,
        TARIFF_STORAGE_KEY,
    )
    await store.async_save(tariff_data)

    domain_data["tariff_store"] = store
    domain_data["tariff_data"] = tariff_data
    await async_notify_tariff_updated(hass)


async def async_notify_tariff_updated(hass: Any) -> None:
    """Thông báo toàn bộ coordinator NPC tính lại dữ liệu sau khi biểu giá đổi."""
    for key, val in hass.data.get(DOMAIN, {}).items():
        if not isinstance(val, dict) or "coordinator" not in val:
            continue
        coordinator = val["coordinator"]
        if coordinator is None:
            continue
        try:
            if hasattr(coordinator, "async_update_listeners"):
                coordinator.async_update_listeners()
            elif hasattr(coordinator, "async_set_updated_data"):
                coordinator.async_set_updated_data(coordinator.data)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning(
                "Không thể cập nhật coordinator %s sau khi đổi biểu giá: %s",
                key,
                err,
            )
