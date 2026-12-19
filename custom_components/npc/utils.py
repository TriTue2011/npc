import logging
import re
import sqlite3
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from .const import (
    BIEU_GIA_DIEN,
    BIEU_GIA_MAC_DINH,
    DOMAIN,
    KHUNG_GIO_MAC_DINH,
    KIEU_BAC_THANG,
    KIEU_DON_GIA,
    KIEU_KHUNG_GIO,
    LOAI_GIA_MAC_DINH,
    SO_HO_MAC_DINH,
    THUE_GTGT_MAC_DINH,
)

_LOGGER = logging.getLogger(__name__)
DB_PATH = "/config/evnvn/evndata.db"


def set_lancapnhapcuoi(hass, userevn, dt=None):
    if dt is None:
        dt = datetime.now()
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = {}
    if userevn not in hass.data[DOMAIN]:
        hass.data[DOMAIN][userevn] = {}
    hass.data[DOMAIN][userevn]['lancapnhapcuoi'] = dt


def get_lancapnhapcuoi(hass, userevn):
    try:
        return hass.data[DOMAIN][userevn]['lancapnhapcuoi']
    except Exception:
        return None

# Hàm xác định ngày đầu kỳ, cuối kỳ


def tinhngaydauky(ngaydauky, today=None):
    if today is None:
        today = datetime.now()
    day = today.day
    month = today.month
    year = today.year

    if ngaydauky == 1:
        start = today.replace(day=1)
    else:
        if day < ngaydauky:
            if month == 1:
                start = today.replace(year=year-1, month=12, day=ngaydauky)
            else:
                start = today.replace(month=month-1, day=ngaydauky)
        else:
            start = today.replace(day=ngaydauky)
    end = today
    if start.month == 12:
        next_month = 1
        next_year = start.year + 1
    else:
        next_month = start.month + 1
        next_year = start.year
    try:
        next_start = start.replace(year=next_year, month=next_month, day=ngaydauky)
    except ValueError:
        last_day_next_month = (start.replace(year=next_year, month=next_month+1, day=1) - timedelta(days=1)).day
        next_start = start.replace(year=next_year, month=next_month, day=last_day_next_month)
    end_ky = next_start - timedelta(days=1)
    prev_end_ky = start - timedelta(days=1)
    return start, end, end_ky, prev_end_ky

# Hàm tính tiền điện sinh hoạt bậc thang (hỗ trợ chọn/chia biểu giá theo ngày)
# Trả về: tổng tiền đã gồm thuế, dict chi tiết


def _chuan_hoa_ngay(value):
    """Chuyển date, datetime hoặc chuỗi ngày phổ biến về datetime.date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        s10 = s[:10]
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(s10, fmt).date()
            except ValueError:
                continue
        _LOGGER.warning("Không parse được ngày tính tiền điện: %r", value)
        return None
    _LOGGER.warning("Kiểu ngày không hợp lệ khi tính tiền điện: %r", type(value).__name__)
    return None


def _lam_tron_nguyen(value):
    """Làm tròn số Decimal tới số nguyên gần nhất theo ROUND_HALF_UP."""
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _sap_xep_bang_bieu(bang_bieu):
    """Sắp xếp bảng biểu tăng dần theo ngày hiệu lực (tu_ngay=None đứng đầu)."""
    ket_qua = []
    for muc in bang_bieu:
        raw_tu_ngay = muc.get("tu_ngay")
        ngay_hl = _chuan_hoa_ngay(raw_tu_ngay)
        if ngay_hl is None and raw_tu_ngay is not None:
            if not (isinstance(raw_tu_ngay, str) and not raw_tu_ngay.strip()):
                raise ValueError(f"Ngày hiệu lực biểu giá không hợp lệ: {raw_tu_ngay!r}")
        ket_qua.append((ngay_hl, muc))
    ket_qua.sort(key=lambda item: (item[0] is not None, item[0] or date.min))
    return ket_qua


def _chia_giai_doan(tu_ngay, den_ngay, bang_bieu):
    """Tách khoảng [tu_ngay, den_ngay] theo ngày hiệu lực trong bang_bieu."""
    da_sap = _sap_xep_bang_bieu(bang_bieu)
    if not da_sap:
        raise ValueError("Bảng biểu giá điện trống")

    # Tìm biểu đang có hiệu lực tại tu_ngay
    idx_hien_tai = 0
    for i, (ngay_hl, _) in enumerate(da_sap):
        if ngay_hl is None or ngay_hl <= tu_ngay:
            idx_hien_tai = i
        else:
            break

    giai_doan = []
    cur = tu_ngay
    for i in range(idx_hien_tai + 1, len(da_sap)):
        ngay_hl, _ = da_sap[i]
        if ngay_hl is None or ngay_hl <= cur:
            idx_hien_tai = i
            continue
        if ngay_hl > den_ngay:
            break
        seg_end = ngay_hl - timedelta(days=1)
        giai_doan.append((cur, seg_end, da_sap[idx_hien_tai][1]))
        cur = ngay_hl
        idx_hien_tai = i

    giai_doan.append((cur, den_ngay, da_sap[idx_hien_tai][1]))
    return giai_doan


def _so_sach(val):
    """Trả int nếu giá trị là số nguyên, ngược lại trả float."""
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val
    if isinstance(val, Decimal):
        if val == val.to_integral_value():
            return int(val)
        return float(val)
    if isinstance(val, float):
        if val.is_integer():
            return int(val)
        return val
    return val


def _to_decimal_non_neg(value):
    """Chuyển số >= 0 hữu hạn về Decimal; trả None nếu không hợp lệ."""
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite() or dec < Decimal("0"):
        return None
    return dec


def parse_chuoi_bac_thang(text: str) -> list:
    """Parse chuỗi bậc thang dạng '100:1901, 200:2289, :3844' về list (độ rộng, đơn giá)."""
    if not isinstance(text, str):
        raise ValueError("Chuỗi bậc thang phải là kiểu str")
    raw = text.strip()
    if not raw:
        raise ValueError("Chuỗi bậc thang không được rỗng")

    parts = [p.strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    if not parts:
        raise ValueError("Chuỗi bậc thang không có mục hợp lệ")

    bac_list = []
    prev_moc = 0
    seen_unlimited = False

    for part in parts:
        if part.count(":") != 1:
            raise ValueError(f"Mục bậc thang phải có đúng 1 dấu ':': {part!r}")
        if seen_unlimited:
            raise ValueError("Không được có mục nào đứng sau bậc không giới hạn")

        limit_str, price_str = (s.strip() for s in part.split(":", 1))
        if not price_str or not re.fullmatch(r"\d+(?:\.\d+)?", price_str):
            raise ValueError(f"Đơn giá không hợp lệ: {price_str!r}")
        try:
            price_dec = Decimal(price_str)
        except InvalidOperation as exc:
            raise ValueError(f"Đơn giá không hợp lệ: {price_str!r}") from exc
        if not price_dec.is_finite() or price_dec <= Decimal("0"):
            raise ValueError(f"Đơn giá phải lớn hơn 0: {price_str!r}")
        price = _so_sach(price_dec)

        if limit_str == "":
            seen_unlimited = True
            bac_list.append((None, price))
        else:
            if not re.fullmatch(r"\d+", limit_str):
                raise ValueError(f"Mốc kWh phải là số nguyên dương: {limit_str!r}")
            moc = int(limit_str)
            if moc <= 0:
                raise ValueError(f"Mốc kWh phải lớn hơn 0: {moc}")
            if moc <= prev_moc:
                raise ValueError(f"Mốc kWh phải tăng dần nghiêm ngặt: {moc} <= {prev_moc}")
            bac_list.append((moc - prev_moc, price))
            prev_moc = moc

    if not seen_unlimited:
        raise ValueError("Bậc cuối cùng bắt buộc phải không giới hạn (dạng ':đơn_giá')")

    return bac_list


def format_chuoi_bac_thang(bac_list) -> str:
    """Chuyển list (độ rộng, đơn giá) thành chuỗi cận trên tích lũy."""
    parts = []
    cumulative = 0
    for limit, price in bac_list:
        price_str = str(_so_sach(Decimal(str(price))))

        if limit is None:
            parts.append(f":{price_str}")
        else:
            cumulative += int(limit)
            parts.append(f"{cumulative}:{price_str}")
    return ", ".join(parts)


def _parse_hhmm(hhmm: str) -> time:
    hh, mm = hhmm.split(":", 1)
    return time(int(hh), int(mm))


def _gio_trong_khoang(t: time, start_t: time, end_t: time) -> bool:
    if start_t <= end_t:
        return start_t <= t < end_t
    return t >= start_t or t < end_t


def xac_dinh_khung_gio(dt, thap_diem_chu_nhat: bool = True) -> str:
    """Xác định khung giờ điện ('td', 'cd', 'bt') theo QĐ 963/QĐ-BCT."""
    is_sunday = False
    if isinstance(dt, str):
        s = dt.strip()
        if not s:
            raise ValueError("Thời điểm rỗng")
        iso_s = s[:-1] + "+00:00" if s.endswith("Z") else s
        try:
            parsed_dt = datetime.fromisoformat(iso_s)
            t = parsed_dt.time()
            is_sunday = parsed_dt.weekday() == 6
        except ValueError:
            try:
                t = time.fromisoformat(s)
            except ValueError as exc:
                raise ValueError(f"Không parse được thời điểm: {dt!r}") from exc
    elif isinstance(dt, datetime):
        t = dt.time()
        is_sunday = dt.weekday() == 6
    elif isinstance(dt, time):
        t = dt
        is_sunday = False
    else:
        raise ValueError(f"Kiểu thời điểm không hợp lệ: {type(dt).__name__}")

    td_start = _parse_hhmm(KHUNG_GIO_MAC_DINH["thap_diem"][0])
    td_end = _parse_hhmm(KHUNG_GIO_MAC_DINH["thap_diem"][1])
    cd_start = _parse_hhmm(KHUNG_GIO_MAC_DINH["cao_diem"][0])
    cd_end = _parse_hhmm(KHUNG_GIO_MAC_DINH["cao_diem"][1])

    if _gio_trong_khoang(t, td_start, td_end) and (thap_diem_chu_nhat or not is_sunday):
        return "td"
    if not is_sunday and _gio_trong_khoang(t, cd_start, cd_end):
        return "cd"
    return "bt"


def _chuan_hoa_san_luong_khung_gio(san_luong_khung_gio):
    """Chuẩn hóa dict {'bt', 'td', 'cd'} về tuple Decimal hoặc None nếu không hợp lệ."""
    if not isinstance(san_luong_khung_gio, dict):
        return None
    has_value = False
    vals = {}
    for key in ("bt", "td", "cd"):
        raw = san_luong_khung_gio.get(key)
        if raw is None:
            vals[key] = Decimal("0")
        else:
            dec = _to_decimal_non_neg(raw)
            if dec is None:
                return None
            vals[key] = dec
            has_value = True
    total = vals["bt"] + vals["td"] + vals["cd"]
    if not has_value or total <= Decimal("0"):
        return None
    return vals


def _tinh_theo_bac(kwh, bac_list):
    """Tính tiền trước thuế và chi tiết từng bậc từ danh sách (định mức, đơn giá)."""
    total_cost = Decimal("0")
    remaining_kwh = Decimal(str(kwh))
    tier_details = []
    for i, (limit, price) in enumerate(bac_list, 1):
        price_dec = Decimal(str(price))
        if limit is None:
            kwh_in_tier = remaining_kwh
        else:
            kwh_in_tier = min(remaining_kwh, Decimal(str(limit)))
        cost_dec = kwh_in_tier * price_dec
        total_cost += cost_dec
        tier_details.append({
            f"Bậc thang {i}": {
                "Định mức": limit,
                "VNĐ/kWh": _so_sach(price_dec),
                "kWh": _so_sach(kwh_in_tier),
                "Tính Tiền": _so_sach(cost_dec),
            }
        })
        remaining_kwh -= kwh_in_tier
        if remaining_kwh <= Decimal("1e-9"):
            break
    return _so_sach(total_cost), tier_details


def _tinh_theo_khung_gio(kwh, phien_ban, san_luong_khung_gio=None):
    """Tính tiền trước thuế theo 3 khung giờ (bt/td/cd), fallback về giá bt nếu thiếu."""
    gia_bt = phien_ban.get("bt")
    if gia_bt is None:
        gia_bt = phien_ban.get("don_gia")
    if gia_bt is None:
        raise ValueError("Phiên bản biểu giá khung giờ thiếu đơn giá bình thường")
    gia_td = phien_ban.get("td")
    gia_cd = phien_ban.get("cd")
    gia_bt_dec = Decimal(str(gia_bt))
    gia_td_dec = Decimal(str(gia_td)) if gia_td is not None else gia_bt_dec
    gia_cd_dec = Decimal(str(gia_cd)) if gia_cd is not None else gia_bt_dec

    tou_vals = _chuan_hoa_san_luong_khung_gio(san_luong_khung_gio)
    if tou_vals is None:
        kwh_dec = Decimal(str(kwh))
        cost_dec = kwh_dec * gia_bt_dec
        return _so_sach(cost_dec), {
            "Bình thường": {
                "kWh": _so_sach(kwh_dec),
                "VNĐ/kWh": _so_sach(gia_bt_dec),
                "Tính Tiền": _so_sach(cost_dec),
            }
        }

    frames = (
        ("bt", "Bình thường", tou_vals["bt"], gia_bt_dec, False),
        ("td", "Thấp điểm", tou_vals["td"], gia_td_dec, gia_td is None and tou_vals["td"] > Decimal("0")),
        ("cd", "Cao điểm", tou_vals["cd"], gia_cd_dec, gia_cd is None and tou_vals["cd"] > Decimal("0")),
    )
    total_cost = Decimal("0")
    chi_tiet = {}
    for _, label, qty_dec, price_dec, used_fallback in frames:
        cost_dec = qty_dec * price_dec
        total_cost += cost_dec
        info = {
            "kWh": _so_sach(qty_dec),
            "VNĐ/kWh": _so_sach(price_dec),
            "Tính Tiền": _so_sach(cost_dec),
        }
        if used_fallback:
            info["Ghi chú"] = "Áp dụng giá bình thường"
        chi_tiet[label] = info
    return _so_sach(total_cost), chi_tiet


def _tinh_theo_don_gia(kwh, phien_ban):
    """Tính tiền trước thuế theo một đơn giá duy nhất."""
    price = phien_ban.get("don_gia")
    if price is None:
        price = phien_ban.get("bt")
    if price is None:
        raise ValueError("Phiên bản biểu giá đơn giá thiếu đơn giá")
    kwh_dec = Decimal(str(kwh))
    price_dec = Decimal(str(price))
    cost_dec = kwh_dec * price_dec
    return _so_sach(cost_dec), {
        "VNĐ/kWh": _so_sach(price_dec),
        "kWh": _so_sach(kwh_dec),
        "Tính Tiền": _so_sach(cost_dec),
    }


def _phan_bo_kwh_theo_chi_so(kwh, giai_doan, chi_so_dau_ky, chi_so_moc):
    """Chia sản lượng kWh theo chỉ số chốt tại các mốc đổi giá; trả None nếu thiếu/không hợp lệ."""
    if len(giai_doan) <= 1:
        return [kwh]
    dau_dec = _to_decimal_non_neg(chi_so_dau_ky)
    if dau_dec is None or not isinstance(chi_so_moc, dict):
        return None

    moc_chuan = {}
    for raw_key, raw_val in chi_so_moc.items():
        norm_date = _chuan_hoa_ngay(raw_key)
        if norm_date is None:
            continue
        val_dec = _to_decimal_non_neg(raw_val)
        if val_dec is None:
            return None
        moc_chuan[norm_date] = val_dec

    kwh_dec = Decimal(str(kwh))
    chi_so_cuoi = dau_dec + kwh_dec
    moc_list = []
    prev = dau_dec
    for seg_start, _, _ in giai_doan[1:]:
        if seg_start not in moc_chuan:
            return None
        moc_val = moc_chuan[seg_start]
        if moc_val < prev or moc_val > chi_so_cuoi + Decimal("1e-6"):
            return None
        if moc_val > chi_so_cuoi:
            moc_val = chi_so_cuoi
        moc_list.append(moc_val)
        prev = moc_val

    is_int_kwh = float(kwh).is_integer()
    phan_bo = []
    prev = dau_dec
    if is_int_kwh:
        total_int = int(round(float(kwh)))
        remaining = total_int
        for moc_val in moc_list:
            seg_kwh = _lam_tron_nguyen(moc_val - prev)
            if seg_kwh < 0 or seg_kwh > remaining:
                return None
            phan_bo.append(seg_kwh)
            remaining -= seg_kwh
            prev = moc_val
        if remaining < 0:
            return None
        phan_bo.append(remaining)
    else:
        remaining_dec = kwh_dec
        for moc_val in moc_list:
            seg_dec = (moc_val - prev).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if seg_dec < Decimal("0") or seg_dec > remaining_dec:
                return None
            phan_bo.append(float(seg_dec))
            remaining_dec -= seg_dec
            prev = moc_val
        if remaining_dec < Decimal("0"):
            return None
        phan_bo.append(float(remaining_dec))

    return phan_bo


def _phan_bo_kwh_theo_ngay(kwh, giai_doan, tong_ngay):
    """Chia sản lượng kWh theo tỷ lệ số ngày từng đoạn bằng Decimal + ROUND_HALF_UP."""
    if len(giai_doan) == 1:
        return [kwh]

    kwh_float = float(kwh)
    tong_ngay_dec = Decimal(tong_ngay)
    if kwh_float.is_integer():
        total_int = int(round(kwh_float))
        remaining = total_int
        phan_bo = []
        for idx, (seg_start, seg_end, _) in enumerate(giai_doan):
            if idx == len(giai_doan) - 1:
                phan_bo.append(remaining)
            else:
                seg_days = (seg_end - seg_start).days + 1
                raw = Decimal(total_int) * Decimal(seg_days) / tong_ngay_dec
                seg_kwh = max(0, min(remaining, _lam_tron_nguyen(raw)))
                phan_bo.append(seg_kwh)
                remaining -= seg_kwh
        return phan_bo

    kwh_dec = Decimal(str(kwh))
    remaining_dec = kwh_dec
    phan_bo = []
    for idx, (seg_start, seg_end, _) in enumerate(giai_doan):
        if idx == len(giai_doan) - 1:
            phan_bo.append(float(remaining_dec))
        else:
            seg_days = (seg_end - seg_start).days + 1
            raw = kwh_dec * Decimal(seg_days) / tong_ngay_dec
            seg_dec = raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if seg_dec < Decimal("0"):
                seg_dec = Decimal("0")
            elif seg_dec > remaining_dec:
                seg_dec = remaining_dec
            phan_bo.append(float(seg_dec))
            remaining_dec -= seg_dec
    return phan_bo


def _nhan_thue(thue_suat):
    return f"Thuế {int(round(thue_suat * 100))}%"


def _suy_kieu_bieu(phien_ban, fallback=KIEU_BAC_THANG):
    """Suy ra kiểu tính tiền từ khóa trong phiên bản biểu giá."""
    if not isinstance(phien_ban, dict):
        return fallback
    if "bac" in phien_ban:
        return KIEU_BAC_THANG
    if "bt" in phien_ban:
        return KIEU_KHUNG_GIO
    if "don_gia" in phien_ban:
        return KIEU_DON_GIA
    return fallback


def _chia_san_luong_giai_doan(san_luong_giai_doan, so_giai_doan, tong_kwh=None):
    """Chuẩn hóa san_luong_giai_doan (số kWh hoặc dict khung giờ); trả (kwh_list, tou_list) hoặc None."""
    if not isinstance(san_luong_giai_doan, (list, tuple)):
        return None
    if len(san_luong_giai_doan) != so_giai_doan:
        return None
    kwh_list = []
    tou_list = []
    tong_gd = Decimal("0")
    for item in san_luong_giai_doan:
        if isinstance(item, dict):
            has_value = False
            tou_vals = {}
            for key in ("bt", "td", "cd"):
                raw = item.get(key)
                if raw is None:
                    tou_vals[key] = Decimal("0")
                else:
                    dec = _to_decimal_non_neg(raw)
                    if dec is None:
                        return None
                    tou_vals[key] = dec
                    has_value = True
            if not has_value:
                return None
            seg_total = tou_vals["bt"] + tou_vals["td"] + tou_vals["cd"]
            tong_gd += seg_total
            kwh_list.append(_so_sach(seg_total))
            tou_list.append({k: _so_sach(v) for k, v in tou_vals.items()})
        else:
            dec = _to_decimal_non_neg(item)
            if dec is None:
                return None
            tong_gd += dec
            kwh_list.append(_so_sach(dec))
            tou_list.append(None)
    if tong_kwh is not None:
        tong_kwh_dec = _to_decimal_non_neg(tong_kwh)
        if tong_kwh_dec is None or abs(tong_gd - tong_kwh_dec) > Decimal("1e-6"):
            return None
    return kwh_list, tou_list


def _phan_bo_khung_gio_theo_ty_le(san_luong_khung_gio, phan_bo_kwh):
    """Phân bổ dict bt/td/cd sang từng giai đoạn theo tỷ lệ kWh đoạn / tổng kWh."""
    tou_vals = _chuan_hoa_san_luong_khung_gio(san_luong_khung_gio)
    if tou_vals is None:
        return [None] * len(phan_bo_kwh)
    total_kwh_dec = sum(Decimal(str(x)) for x in phan_bo_kwh)
    if total_kwh_dec <= Decimal("0"):
        return [None] * len(phan_bo_kwh)

    result = []
    remaining = {k: tou_vals[k] for k in ("bt", "td", "cd")}
    for idx, seg_kwh in enumerate(phan_bo_kwh):
        if idx == len(phan_bo_kwh) - 1:
            result.append({k: _so_sach(remaining[k]) for k in ("bt", "td", "cd")})
        else:
            ratio = Decimal(str(seg_kwh)) / total_kwh_dec
            seg_tou = {}
            for k in ("bt", "td", "cd"):
                val_dec = (tou_vals[k] * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if val_dec > remaining[k]:
                    val_dec = remaining[k]
                seg_tou[k] = _so_sach(val_dec)
                remaining[k] -= val_dec
            result.append(seg_tou)
    return result


def _gop_chi_tiet_khung_gio(stage_details):
    """Gộp chi tiết khung giờ qua nhiều giai đoạn theo nhãn khung."""
    totals = {}
    for stage in stage_details:
        chi_tiet_kg = stage.get("Chi tiết khung giờ") or {}
        for label, info in chi_tiet_kg.items():
            if label not in totals:
                totals[label] = {
                    "kWh": Decimal("0"),
                    "Tính Tiền": Decimal("0"),
                    "prices": set(),
                }
            totals[label]["kWh"] += Decimal(str(info["kWh"]))
            totals[label]["Tính Tiền"] += Decimal(str(info["Tính Tiền"]))
            totals[label]["prices"].add(info["VNĐ/kWh"])
    merged = {}
    for label, data in totals.items():
        entry = {
            "kWh": _so_sach(data["kWh"]),
            "Tính Tiền": _so_sach(data["Tính Tiền"]),
        }
        if len(data["prices"]) == 1:
            entry["VNĐ/kWh"] = next(iter(data["prices"]))
        merged[label] = entry
    return merged


def _tinh_mot_giai_doan(kwh, seg_bieu, kieu, so_ho_int, san_luong_khung_gio=None):
    """Tính tiền trước thuế và khóa/giá trị chi tiết cho một giai đoạn."""
    if kieu == KIEU_BAC_THANG:
        bac_list = seg_bieu["bac"]
        if so_ho_int > 1:
            bac_list = [
                (None if limit is None else limit * so_ho_int, price)
                for limit, price in bac_list
            ]
        total_cost, detail = _tinh_theo_bac(kwh, bac_list)
        return total_cost, "Chi tiết bậc thang", detail
    if kieu == KIEU_KHUNG_GIO:
        total_cost, detail = _tinh_theo_khung_gio(kwh, seg_bieu, san_luong_khung_gio)
        return total_cost, "Chi tiết khung giờ", detail
    total_cost, detail = _tinh_theo_don_gia(kwh, seg_bieu)
    return total_cost, "Chi tiết đơn giá", detail


def tinhtiendien(
    kwh,
    tu_ngay=None,
    den_ngay=None,
    bieu=None,
    *,
    loai_gia=None,
    so_ho=1,
    bang_loai_gia=None,
    san_luong_khung_gio=None,
    chi_so_dau_ky=None,
    chi_so_moc=None,
    san_luong_giai_doan=None,
):
    """Tính tiền điện (bậc thang, khung giờ, đơn giá) có hỗ trợ đổi giá giữa kỳ.

    Args:
        kwh: Sản lượng điện tiêu thụ (kWh). None hoặc <= 0 trả (None, {}).
        tu_ngay: Ngày bắt đầu kỳ (date, datetime, YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY).
        den_ngay: Ngày kết thúc kỳ (cùng định dạng tu_ngay).
        bieu: None, chuỗi mã biểu/loại giá, dict một biểu hoặc loại giá, hoặc
              list/tuple bảng biểu tùy chỉnh.
        loai_gia: Mã loại giá trong bang_loai_gia hoặc BIEU_GIA_MAC_DINH.
        so_ho: Số hộ dùng chung (áp dụng nhân định mức cho biểu bậc thang).
        bang_loai_gia: Danh mục loại giá tùy chỉnh (mặc định BIEU_GIA_MAC_DINH).
        san_luong_khung_gio: Dict {'bt', 'td', 'cd'} cho biểu khung giờ.
        chi_so_dau_ky: Chỉ số đầu kỳ để chia sản lượng theo chỉ số chốt.
        chi_so_moc: Dict ngày hiệu lực -> chỉ số chốt cuối ngày trước mốc đổi giá.
        san_luong_giai_doan: List/tuple sản lượng (số hoặc dict khung giờ) theo từng đoạn.
    """
    kwh_dec = _to_decimal_non_neg(kwh)
    if kwh_dec is None or kwh_dec <= Decimal("0"):
        return None, {}

    so_ho_int = max(1, int(so_ho or 1))
    danh_muc = bang_loai_gia if bang_loai_gia is not None else BIEU_GIA_MAC_DINH

    bieu_co_dinh = None
    loai_cfg = None
    bang_bieu = None
    ma_loai = None
    ten_loai = None
    kieu = None

    if isinstance(bieu, dict):
        if "phien_ban" in bieu:
            loai_cfg = bieu
        else:
            bieu_co_dinh = bieu
    elif isinstance(bieu, (list, tuple)):
        bang_bieu = bieu
        kieu = _suy_kieu_bieu(bang_bieu[0]) if bang_bieu else KIEU_BAC_THANG
    elif isinstance(bieu, str):
        for muc in BIEU_GIA_DIEN:
            if muc.get("ma") == bieu:
                bieu_co_dinh = muc
                ma_loai = "sinh_hoat"
                ten_loai = "Sinh hoạt (bậc thang)"
                break
        if bieu_co_dinh is None:
            if bieu in danh_muc:
                loai_cfg = danh_muc[bieu]
                ma_loai = bieu
            else:
                raise ValueError(f"Không tìm thấy biểu giá: {bieu}")
    elif bieu is None and loai_gia is not None:
        if loai_gia not in danh_muc:
            raise ValueError(f"Không tìm thấy loại giá: {loai_gia}")
        loai_cfg = danh_muc[loai_gia]
        ma_loai = loai_gia
    elif bieu is None and loai_gia is None:
        if bang_loai_gia is not None and "sinh_hoat" in bang_loai_gia:
            loai_cfg = bang_loai_gia["sinh_hoat"]
            ma_loai = "sinh_hoat"
        else:
            bang_bieu = BIEU_GIA_DIEN
            ma_loai = "sinh_hoat"
            ten_loai = "Sinh hoạt (bậc thang)"
            kieu = KIEU_BAC_THANG

    if loai_cfg is not None:
        ma_loai = loai_cfg.get("ma", ma_loai)
        ten_loai = loai_cfg.get("ten", "")
        bang_bieu = loai_cfg.get("phien_ban", ())
        kieu = loai_cfg.get("kieu") or (_suy_kieu_bieu(bang_bieu[0]) if bang_bieu else KIEU_BAC_THANG)

    if bieu_co_dinh is not None:
        kieu = _suy_kieu_bieu(bieu_co_dinh)
        thue_suat = bieu_co_dinh.get("thue")
        if thue_suat is None:
            thue_suat = THUE_GTGT_MAC_DINH
        total_cost, detail_key, detail_val = _tinh_mot_giai_doan(
            kwh, bieu_co_dinh, kieu, so_ho_int, san_luong_khung_gio
        )
        tax = _lam_tron_nguyen(Decimal(str(total_cost)) * Decimal(str(thue_suat)))
        chi_tiet = {
            "Biểu giá": bieu_co_dinh.get("ten", ""),
            "Loại biểu giá": ten_loai or bieu_co_dinh.get("ten", ""),
            "Kiểu giá": kieu,
            "Tiền trước thuế": total_cost,
            _nhan_thue(thue_suat): tax,
            detail_key: detail_val,
        }
        if ma_loai:
            chi_tiet["Mã loại giá"] = ma_loai
        if kieu == KIEU_BAC_THANG and so_ho_int > 1:
            chi_tiet["Số hộ dùng chung"] = so_ho_int
        return total_cost + tax, chi_tiet

    d_tu = _chuan_hoa_ngay(tu_ngay)
    d_den = _chuan_hoa_ngay(den_ngay)
    if d_tu is None and d_den is None:
        d_tu = d_den = date.today()
    elif d_tu is None:
        d_tu = d_den
    elif d_den is None:
        d_den = d_tu
    if d_tu > d_den:
        d_tu, d_den = d_den, d_tu

    da_sap = _sap_xep_bang_bieu(bang_bieu)
    if not da_sap:
        raise ValueError("Bảng biểu giá điện trống")
    ngay_hl_dau = da_sap[0][0]
    ghi_chu_fallback = None
    if ngay_hl_dau is not None and d_tu < ngay_hl_dau:
        ghi_chu_fallback = "Không có biểu giá cũ trước ngày hiệu lực sớm nhất; áp dụng biểu gần nhất"

    giai_doan = _chia_giai_doan(d_tu, d_den, bang_bieu)
    if len(giai_doan) == 1:
        _, _, seg_bieu = giai_doan[0]
        thue_suat = seg_bieu.get("thue")
        if thue_suat is None:
            thue_suat = THUE_GTGT_MAC_DINH
        total_cost, detail_key, detail_val = _tinh_mot_giai_doan(
            kwh, seg_bieu, kieu, so_ho_int, san_luong_khung_gio
        )
        tax = _lam_tron_nguyen(Decimal(str(total_cost)) * Decimal(str(thue_suat)))
        chi_tiet = {
            "Biểu giá": seg_bieu.get("ten", ""),
            "Loại biểu giá": ten_loai or seg_bieu.get("ten", ""),
            "Kiểu giá": kieu,
            "Tiền trước thuế": total_cost,
            _nhan_thue(thue_suat): tax,
            detail_key: detail_val,
        }
        if ma_loai:
            chi_tiet["Mã loại giá"] = ma_loai
        if kieu == KIEU_BAC_THANG and so_ho_int > 1:
            chi_tiet["Số hộ dùng chung"] = so_ho_int
        if ghi_chu_fallback:
            chi_tiet["Ghi chú"] = ghi_chu_fallback
        return total_cost + tax, chi_tiet

    tong_ngay = (d_den - d_tu).days + 1
    tong_ngay_dec = Decimal(tong_ngay)
    phan_bo_tou = [None] * len(giai_doan)

    if kieu == KIEU_BAC_THANG:
        cach_chia = "Theo số ngày"
        phan_bo_kwh = _phan_bo_kwh_theo_ngay(kwh, giai_doan, tong_ngay)
    else:
        parsed_gd = _chia_san_luong_giai_doan(san_luong_giai_doan, len(giai_doan), kwh)
        if parsed_gd is not None:
            phan_bo_kwh, phan_bo_tou = parsed_gd
            cach_chia = "Theo chỉ số chốt"
        else:
            theo_chi_so = _phan_bo_kwh_theo_chi_so(kwh, giai_doan, chi_so_dau_ky, chi_so_moc)
            if theo_chi_so is not None:
                phan_bo_kwh = theo_chi_so
                cach_chia = "Theo chỉ số chốt"
            else:
                phan_bo_kwh = _phan_bo_kwh_theo_ngay(kwh, giai_doan, tong_ngay)
                cach_chia = "Theo số ngày"

        if kieu == KIEU_KHUNG_GIO and all(x is None for x in phan_bo_tou):
            phan_bo_tou = _phan_bo_khung_gio_theo_ty_le(san_luong_khung_gio, phan_bo_kwh)

    total_cost_dec = Decimal("0")
    cost_tax_pairs = []
    thue_suat_set = set()
    stage_details = []
    flattened_tiers = []

    for (seg_start, seg_end, seg_bieu), seg_kwh, seg_tou in zip(giai_doan, phan_bo_kwh, phan_bo_tou):
        seg_days = (seg_end - seg_start).days + 1
        seg_days_dec = Decimal(seg_days)
        ten_bieu = seg_bieu.get("ten", "")
        seg_thue = seg_bieu.get("thue")
        if seg_thue is None:
            seg_thue = THUE_GTGT_MAC_DINH
        thue_suat_set.add(seg_thue)

        stage_info = {
            "Biểu giá": ten_bieu,
            "Từ ngày": seg_start.strftime("%d-%m-%Y"),
            "Đến ngày": seg_end.strftime("%d-%m-%Y"),
            "Số ngày": seg_days,
            "kWh": _so_sach(Decimal(str(seg_kwh))),
        }

        if kieu == KIEU_BAC_THANG:
            scaled_bac = [
                (
                    None
                    if limit is None
                    else _lam_tron_nguyen(
                        Decimal(limit) * Decimal(so_ho_int) * seg_days_dec / tong_ngay_dec
                    ),
                    price,
                )
                for limit, price in seg_bieu["bac"]
            ]
            seg_cost, seg_tiers = _tinh_theo_bac(seg_kwh, scaled_bac) if seg_kwh > 0 else (0, [])
            stage_info["Tiền trước thuế"] = seg_cost
            stage_info["Chi tiết bậc thang"] = seg_tiers
            for item in seg_tiers:
                for tier_label, tier_info in item.items():
                    flattened_tiers.append({f"{tier_label} ({ten_bieu})": tier_info})
        elif kieu == KIEU_KHUNG_GIO:
            seg_cost, seg_khung = _tinh_theo_khung_gio(seg_kwh, seg_bieu, seg_tou) if seg_kwh > 0 else (0, {})
            stage_info["Tiền trước thuế"] = seg_cost
            stage_info["Chi tiết khung giờ"] = seg_khung
        else:
            seg_cost, seg_dg = _tinh_theo_don_gia(seg_kwh, seg_bieu) if seg_kwh > 0 else (0, {})
            stage_info["Tiền trước thuế"] = seg_cost
            stage_info["Chi tiết đơn giá"] = seg_dg

        total_cost_dec += Decimal(str(seg_cost))
        cost_tax_pairs.append((seg_cost, seg_thue))
        stage_details.append(stage_info)

    total_cost = _so_sach(total_cost_dec)
    tax_dec = sum(
        (Decimal(str(sc)) * Decimal(str(st)) for sc, st in cost_tax_pairs),
        Decimal("0"),
    )
    total_tax = _lam_tron_nguyen(tax_dec)

    if len(thue_suat_set) == 1:
        nhan_thue = _nhan_thue(next(iter(thue_suat_set)))
    else:
        nhan_thue = "Thuế GTGT"

    _ten_loai_mac_dinh = {
        KIEU_BAC_THANG: "Sinh hoạt (bậc thang)",
        KIEU_KHUNG_GIO: "Theo khung giờ",
        KIEU_DON_GIA: "Đơn giá",
    }
    chi_tiet = {
        "Biểu giá": "Chia kỳ đổi giá",
        "Loại biểu giá": ten_loai or _ten_loai_mac_dinh.get(kieu, "Sinh hoạt (bậc thang)"),
        "Kiểu giá": kieu,
        "Cách chia": cach_chia,
        "Tiền trước thuế": total_cost,
        nhan_thue: total_tax,
        "Chi tiết theo giai đoạn": stage_details,
    }
    if ma_loai:
        chi_tiet["Mã loại giá"] = ma_loai
    if kieu == KIEU_BAC_THANG:
        chi_tiet["Chi tiết bậc thang"] = flattened_tiers
        if so_ho_int > 1:
            chi_tiet["Số hộ dùng chung"] = so_ho_int
    elif kieu == KIEU_KHUNG_GIO:
        chi_tiet["Chi tiết khung giờ"] = _gop_chi_tiet_khung_gio(stage_details)
    else:
        chi_tiet["Chi tiết đơn giá"] = [
            {
                "Biểu giá": s["Biểu giá"],
                **s["Chi tiết đơn giá"],
            }
            for s in stage_details
            if s.get("Chi tiết đơn giá")
        ]
    if ghi_chu_fallback:
        chi_tiet["Ghi chú"] = ghi_chu_fallback

    return total_cost + total_tax, chi_tiet

# Hàm truy vấn dữ liệu từ SQLite


def chuyen_doi_so(value):
    """Chuyển đổi số từ format Việt Nam (dấu phẩy) sang format Python (dấu chấm)"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        # Loại bỏ khoảng trắng và chuyển dấu phẩy thành dấu chấm
        value = value.strip().replace(',', '.')
        try:
            return float(value)
        except (ValueError, TypeError):
            return None
    return None


def dinhdangngay(date_str):
    # Chuyển yyyy-mm-dd -> dd-mm-yyyy nếu đúng định dạng
    if isinstance(date_str, str) and len(date_str) == 10 and date_str[4] == "-":
        y, m, d = date_str.split("-")
        return f"{d}-{m}-{y}"
    # Chuyển dd/mm/yyyy -> dd-mm-yyyy nếu đúng định dạng
    if isinstance(date_str, str) and len(date_str) == 10 and date_str[2] == "/" and date_str[5] == "/":
        d, m, y = date_str.split("/")
        return f"{d}-{m}-{y}"
    return date_str


def laychisongay(userevn, date_str):
    date_str = dinhdangngay(date_str)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT chi_so FROM daily_consumption WHERE userevn=? AND ngay=?",
        (userevn, date_str)
    )
    row = cursor.fetchone()
    conn.close()
    _LOGGER.debug(f"laychisongay({userevn}, {date_str}) => {row}")
    if not row or row[0] is None or str(row[0]).strip().lower() == "không có dữ liệu":
        return None
    return chuyen_doi_so(row[0])


def laydientieuthungay(userevn, date_str):
    date_str = dinhdangngay(date_str)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT dien_tieu_thu_kwh FROM daily_consumption WHERE userevn=? AND ngay=?",
        (userevn, date_str)
    )
    row = cursor.fetchone()
    conn.close()
    _LOGGER.debug(f"laydientieuthungay({userevn}, {date_str}) => {row}")
    if not row or row[0] is None or str(row[0]).strip().lower() == "không có dữ liệu":
        return None
    return chuyen_doi_so(row[0])


def laydientieuthuthang(userevn, month, year):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT tien_dien, san_luong_kwh FROM monthly_bill WHERE userevn=? AND thang=? AND nam=?",
        (userevn, month, year)
    )
    row = cursor.fetchone()
    conn.close()
    _LOGGER.debug(f"laydientieuthuthang({userevn}, {month}, {year}) => {row}")
    if row:
        return chuyen_doi_so(row[0]), chuyen_doi_so(row[1])
    return None, None


def laychisongaygannhat(userevn, date_str, reverse=False):
    """
    Lấy chỉ số điện ngày gần nhất trong tháng/năm của date_str
    - userevn: mã khách hàng
    - date_str: ngày dạng yyyy-mm-dd hoặc dd-mm-yyyy
    - reverse: nếu True thì lấy ngày gần nhất TRƯỚC ngày cần tìm, False thì lấy ngày gần nhất SAU ngày cần tìm
    """
    # Fix lỗi date_str là None hoặc không đúng định dạng
    if not date_str or not isinstance(date_str, str) or len(date_str) != 10:
        _LOGGER.error(f"laychisongaygannhat: date_str không hợp lệ: {date_str}")
        return None, None
    # Tạo db_date (dd-mm-yyyy) từ date_str
    if date_str[4] == '-':  # yyyy-mm-dd
        y, m, d = date_str.split('-')
        date_str_db = f"{d}-{m}-{y}"
        _LOGGER.debug(f"laychisongaygannhat: Chuyển từ yyyy-mm-dd ({date_str}) -> dd-mm-yyyy ({date_str_db})")
    elif date_str[2] == '-':  # dd-mm-yyyy
        date_str_db = date_str
        _LOGGER.debug(f"laychisongaygannhat: Giữ nguyên dd-mm-yyyy: {date_str_db}")
    else:
        _LOGGER.error(f"laychisongaygannhat: Định dạng date_str không đúng: {date_str}")
        return None, None
    # Lấy các thành phần ngày, tháng, năm
    try:
        d, m, y = date_str_db.split("-")
        _LOGGER.debug(f"laychisongaygannhat: Trích xuất d={d}, m={m}, y={y} từ {date_str_db}")
    except Exception as e:
        _LOGGER.error(f"laychisongaygannhat: Lỗi tách date_str_db: {date_str_db}, lỗi: {str(e)}")
        return None, None
    # Thực hiện truy vấn DB
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # Nếu reverse=True: tìm ngày gần nhất TRƯỚC ngày cần tìm -> sắp xếp giảm dần (DESC)
        # Nếu reverse=False: tìm ngày gần nhất SAU ngày cần tìm -> sắp xếp tăng dần (ASC)
        date_order = "DESC" if reverse else "ASC"

        # Tạo câu lệnh SQL để tìm chỉ số gần nhất
        # Đối với ngày cụ thể, chúng ta cần thêm điều kiện so sánh ngày
        # Điều kiện cho ngày sau (reverse=False)
        day_condition_after = (
            f"AND (substr(ngay,7,4) > '{y}' OR "
            f"(substr(ngay,7,4) = '{y}' AND "
            f"substr(ngay,4,2) > '{m}') OR "
            f"(substr(ngay,7,4) = '{y}' AND "
            f"substr(ngay,4,2) = '{m}' AND "
            f"substr(ngay,1,2) >= '{d}'))"
        )

        # Điều kiện cho ngày trước (reverse=True)
        day_condition_before = (
            f"AND (substr(ngay,7,4) < '{y}' OR "
            f"(substr(ngay,7,4) = '{y}' AND "
            f"substr(ngay,4,2) < '{m}') OR "
            f"(substr(ngay,7,4) = '{y}' AND "
            f"substr(ngay,4,2) = '{m}' AND "
            f"substr(ngay,1,2) <= '{d}'))"
        )

        day_condition = day_condition_before if reverse else day_condition_after

        query = (
            "SELECT ngay, chi_so FROM daily_consumption "
            "WHERE userevn=? "
            f"{day_condition} "
            "AND chi_so IS NOT NULL AND chi_so != '' "
            "AND lower(chi_so) != 'không có dữ liệu' AND chi_so != 'Khôngcódữliệu' "
            f"ORDER BY substr(ngay,7,4) {date_order}, substr(ngay,4,2) {date_order}, substr(ngay,1,2) {date_order} "
            "LIMIT 1"
        )

        # Thực hiện truy vấn
        _LOGGER.debug(f"laychisongaygannhat: SQL query: {query}")
        _LOGGER.debug(f"laychisongaygannhat: Params: userevn={userevn}")
        cursor.execute(query, (userevn,))
        row = cursor.fetchone()
        _LOGGER.debug(f"laychisongaygannhat: Kết quả truy vấn: {row}")

        # Nếu không tìm thấy, thử mở rộng tìm kiếm trong cùng tháng
        if not row:
            _LOGGER.debug("laychisongaygannhat: Thử tìm trong cùng tháng")
            query_month = (
                "SELECT ngay, chi_so FROM daily_consumption "
                "WHERE userevn=? "
                "AND substr(ngay,4,2)=? AND substr(ngay,7,4)=? "
                "AND chi_so IS NOT NULL AND chi_so != '' "
                "AND lower(chi_so) != 'không có dữ liệu' AND chi_so != 'Khôngcódữliệu' "
                f"ORDER BY substr(ngay,1,2) {date_order} "
                "LIMIT 1"
            )
            cursor.execute(query_month, (userevn, m, y))
            row = cursor.fetchone()
            _LOGGER.debug(f"laychisongaygannhat: Kết quả truy vấn cùng tháng: {row}")

            # Nếu vẫn không tìm thấy, thử tìm không giới hạn
            if not row:
                _LOGGER.debug("laychisongaygannhat: Thử tìm không giới hạn ngày")
                query_alt = (
                    "SELECT ngay, chi_so FROM daily_consumption "
                    "WHERE userevn=? "
                    "AND chi_so IS NOT NULL AND chi_so != '' "
                    "AND lower(chi_so) != 'không có dữ liệu' AND chi_so != 'Khôngcódữliệu' "
                    f"ORDER BY substr(ngay,7,4) {date_order}, substr(ngay,4,2) {date_order}, "
                    f"substr(ngay,1,2) {date_order} "
                    "LIMIT 1"
                )
                cursor.execute(query_alt, (userevn,))
                row = cursor.fetchone()
                _LOGGER.debug(f"laychisongaygannhat: Kết quả truy vấn mở rộng: {row}")

                # Vẫn không tìm thấy, kiểm tra xem có bản ghi nào trong DB không để debug
                if not row:
                    cursor.execute("SELECT COUNT(*) FROM daily_consumption WHERE userevn=?", (userevn,))
                    count_row = cursor.fetchone()
                    _LOGGER.debug(f"Tổng số bản ghi cho {userevn}: {count_row[0] if count_row else 0}")
                    # Kiểm tra một số bản ghi đầu tiên để xem dạng dữ liệu
                    cursor.execute(
                        "SELECT ngay, chi_so FROM daily_consumption WHERE userevn=? LIMIT 5",
                        (userevn,)
                    )
                    sample_rows = cursor.fetchall()
                    _LOGGER.debug(f"laychisongaygannhat: Mẫu dữ liệu: {sample_rows}")

        conn.close()
        if row and row[1] is not None:
            try:
                ngay = row[0]
                chi_so_value = row[1]
                
                # Kiểm tra thêm một lần nữa để đảm bảo không lấy dữ liệu không hợp lệ
                # row[1] có thể là float hoặc string
                if isinstance(chi_so_value, str):
                    if chi_so_value == "Khôngcódữliệu" or chi_so_value.lower() == "không có dữ liệu":
                        _LOGGER.debug(f"laychisongaygannhat: Bỏ qua dữ liệu không hợp lệ {chi_so_value}")
                        return None, None
                
                chi_so = chuyen_doi_so(chi_so_value)
                if chi_so is None:
                    _LOGGER.error(f"laychisongaygannhat: Lỗi chuyển đổi chỉ số: {chi_so_value}")
                    return None, None
                _LOGGER.debug(f"laychisongaygannhat: Thành công, ngày={ngay}, chỉ số={chi_so}")
                return chi_so, ngay
            except (TypeError, ValueError, AttributeError) as e:
                _LOGGER.error(f"laychisongaygannhat: Lỗi chuyển đổi chỉ số: {row[1]}, lỗi: {str(e)}")
                return None, None
        else:
            _LOGGER.debug(f"laychisongaygannhat: Không tìm thấy dữ liệu cho {userevn}")
            return None, None
    except Exception as e:
        _LOGGER.error(f"laychisongaygannhat: Lỗi truy vấn DB: {str(e)}")
        try:
            conn.close()
        except Exception:
            pass
        return None, None


def laykhoangtieuthukynay(userevn, start_date, end_date):
    start_date = dinhdangngay(start_date)
    end_date = dinhdangngay(end_date)
    from datetime import datetime
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT ngay, chi_so, dien_tieu_thu_kwh FROM daily_consumption WHERE userevn=? ORDER BY ngay ASC",
        (userevn,)
    )
    rows = cursor.fetchall()
    conn.close()
    result = []
    try:
        start_dt = datetime.strptime(start_date, "%d-%m-%Y").date()
        end_dt = datetime.strptime(end_date, "%d-%m-%Y").date()
    except Exception:
        _LOGGER.error(f"laykhoangtieuthukynay: Lỗi chuyển đổi ngày {start_date} hoặc {end_date}")
        return []
    for row in rows:
        try:
            ngay_dt = datetime.strptime(row[0], "%d-%m-%Y").date()
            if start_dt <= ngay_dt <= end_dt:
                result.append(row)
        except Exception:
            continue
    _LOGGER.debug(f"laykhoangtieuthukynay({userevn}, {start_date}, {end_date}) => {result}")
    return result


def layhoadon(userevn, year):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT thang, tien_dien, san_luong_kwh FROM monthly_bill WHERE userevn=? AND nam=? ORDER BY thang ASC",
        (userevn, year)
    )
    rows = cursor.fetchall()
    conn.close()
    _LOGGER.debug(f"layhoadon({userevn}, {year}) => {rows}")
    return rows


def layhoadon_tatca(userevn):
    """Lấy hóa đơn tất cả các năm cho userevn, kèm năm.

    Trả list tuple (thang, nam, tien_dien, san_luong_kwh) để WebUI hiện được
    lịch sử nhiều năm thay vì chỉ năm hiện tại.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT thang, nam, tien_dien, san_luong_kwh FROM monthly_bill "
        "WHERE userevn=? ORDER BY nam ASC, thang ASC",
        (userevn,)
    )
    rows = cursor.fetchall()
    conn.close()
    _LOGGER.debug(f"layhoadon_tatca({userevn}) => {len(rows)} dòng")
    return rows


def lay_thongbao(userevn, loai=None, limit=5):
    """Lấy thông báo app (mới nhất trước) cho userevn, lọc theo mục nếu có.

    loai: None (mọi mục) hoặc một trong 'NGUNGCAP_DIEN' / 'HOADON' / 'TRUYEN_THONG'.
    Trả về list dict {Tiêu đề, Nội dung, Thời gian, Đã đọc, Loại}.
    """
    try:
        import os
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                userevn TEXT,
                notif_id TEXT,
                loai TEXT,
                tieu_de TEXT,
                noi_dung TEXT,
                thoi_gian TEXT,
                da_doc INTEGER,
                PRIMARY KEY (userevn, notif_id)
            )
        """)
        if loai:
            cursor.execute(
                """
                SELECT tieu_de, noi_dung, thoi_gian, da_doc, loai
                FROM notifications WHERE userevn=? AND loai=?
                ORDER BY thoi_gian DESC LIMIT ?
                """,
                (userevn, loai, limit),
            )
        else:
            cursor.execute(
                """
                SELECT tieu_de, noi_dung, thoi_gian, da_doc, loai
                FROM notifications WHERE userevn=?
                ORDER BY thoi_gian DESC LIMIT ?
                """,
                (userevn, limit),
            )
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "Tiêu đề": r[0],
                "Nội dung": r[1],
                "Thời gian": r[2],
                "Đã đọc": bool(r[3]),
                "Loại": r[4],
            }
            for r in rows
        ]
    except Exception as e:
        _LOGGER.error(f"Error in lay_thongbao: {e}", exc_info=True)
        return []


def laylichcatdien(userevn):
    """Lấy lịch cắt điện từ database"""
    try:
        import os
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        
        # Create table if not exists
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS power_outage_schedule (
                userevn TEXT,
                ngay_bat_dau TEXT,
                ngay_ket_thuc TEXT,
                thoi_gian_bat_dau TEXT,
                thoi_gian_ket_thuc TEXT,
                ly_do TEXT,
                khu_vuc TEXT,
                PRIMARY KEY (userevn, ngay_bat_dau, thoi_gian_bat_dau)
            )
        """)
        
        cursor.execute(
            """
            SELECT ngay_bat_dau, ngay_ket_thuc, thoi_gian_bat_dau,
                   thoi_gian_ket_thuc, ly_do, khu_vuc
            FROM power_outage_schedule
            WHERE userevn=?
            ORDER BY ngay_bat_dau DESC
            """,
            (userevn,)
        )
        rows = cursor.fetchall()
        conn.close()
        _LOGGER.debug(f"laylichcatdien({userevn}) => {rows}")
        result = []
        for row in rows:
            if row[0]:  # ngay_bat_dau
                # Format date if needed
                ngay = str(row[0]) if row[0] else ""
                thoi_gian_tu = str(row[2]) if row[2] else ""
                thoi_gian_den = str(row[3]) if row[3] else ""
                ly_do = str(row[4]) if row[4] else ""
                khu_vuc = str(row[5]) if row[5] else ""
                
                result.append({
                    "Ngày": ngay,
                    "Thời gian từ": thoi_gian_tu,
                    "Thời gian đến": thoi_gian_den,
                    "Lý do": ly_do,
                    "Khu vực": khu_vuc
                })
        return result
    except Exception as e:
        _LOGGER.error(f"Error in laylichcatdien: {e}", exc_info=True)
        return []


def lay_tien_no_evn(userevn):
    """Lấy số tiền nợ EVN và ngày cập nhật mới nhất cho userevn từ bảng tien_no_evn.

    Bảng chỉ được tạo sau lần cập nhật đầu tiên nên phải chịu được trường hợp
    chưa có bảng, giống laylichcatdien.
    """
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT tien_no, ngay_cap_nhat FROM tien_no_evn WHERE userevn=? ORDER BY ngay_cap_nhat DESC LIMIT 1",
            (userevn,)
        )
        row = cursor.fetchone()
        conn.close()
        if row:
            return chuyen_doi_so(row[0]), row[1]
    except Exception as e:
        _LOGGER.error(f"Error in lay_tien_no_evn: {e}")
    return None, None


def lay_san_luong_khung_gio(userevn, start_date, end_date):
    """Tổng hợp sản lượng kWh theo khung giờ (bt/td/cd) từ daily_consumption.

    Trả về dict {'bt': ..., 'td': ..., 'cd': ...} nếu bảng có đủ cột kwh_bt, kwh_td,
    kwh_cd và có ít nhất 1 dòng dữ liệu khung giờ hợp lệ trong khoảng [start_date, end_date].
    Ngược lại trả về None.
    """
    start_dt = _chuan_hoa_ngay(dinhdangngay(start_date)) if isinstance(start_date, str) else _chuan_hoa_ngay(start_date)
    end_dt = _chuan_hoa_ngay(dinhdangngay(end_date)) if isinstance(end_date, str) else _chuan_hoa_ngay(end_date)
    if start_dt is None or end_dt is None:
        return None
    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    conn = None
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(daily_consumption)")
        columns = {row[1] for row in cursor.fetchall()}
        if not {"kwh_bt", "kwh_td", "kwh_cd"}.issubset(columns):
            return None

        cursor.execute(
            "SELECT ngay, kwh_bt, kwh_td, kwh_cd FROM daily_consumption WHERE userevn=?",
            (userevn,),
        )
        rows = cursor.fetchall()

        bt_sum = Decimal("0")
        td_sum = Decimal("0")
        cd_sum = Decimal("0")
        has_tou = False

        for row in rows:
            ngay_str = row[0]
            if not ngay_str:
                continue
            ngay_dt = None
            for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
                try:
                    ngay_dt = datetime.strptime(str(ngay_str).strip()[:10], fmt).date()
                    break
                except ValueError:
                    continue
            if ngay_dt is None or not (start_dt <= ngay_dt <= end_dt):
                continue

            bt_raw = chuyen_doi_so(row[1])
            td_raw = chuyen_doi_so(row[2])
            cd_raw = chuyen_doi_so(row[3])
            bt_dec = _to_decimal_non_neg(bt_raw)
            td_dec = _to_decimal_non_neg(td_raw)
            cd_dec = _to_decimal_non_neg(cd_raw)
            if (
                (bt_raw is not None and bt_dec is None)
                or (td_raw is not None and td_dec is None)
                or (cd_raw is not None and cd_dec is None)
            ):
                continue
            if td_dec is not None or cd_dec is not None:
                has_tou = True
                bt_sum += bt_dec if bt_dec is not None else Decimal("0")
                td_sum += td_dec if td_dec is not None else Decimal("0")
                cd_sum += cd_dec if cd_dec is not None else Decimal("0")

        if not has_tou:
            return None
        return {
            "bt": _so_sach(bt_sum),
            "td": _so_sach(td_sum),
            "cd": _so_sach(cd_sum),
        }
    except Exception as e:
        _LOGGER.warning(f"lay_san_luong_khung_gio({userevn}): {e}")
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _khoang_ky_theo_ngay(ngaydauky, ngay=None):
    """Trả (start_ky, end_ref, end_ky, prev_end_ky) an toàn với ngaydauky 1..31."""
    if ngay is None:
        ref = date.today()
    elif isinstance(ngay, datetime):
        ref = ngay.date()
    elif isinstance(ngay, date):
        ref = ngay
    else:
        ref = _chuan_hoa_ngay(ngay) or date.today()

    try:
        ndk = max(1, min(31, int(ngaydauky or 1)))
    except (TypeError, ValueError):
        ndk = 1

    if ndk == 1:
        start = ref.replace(day=1)
    else:
        cur_last = monthrange(ref.year, ref.month)[1]
        cur_day = min(ndk, cur_last)
        if ref.day < cur_day:
            prev_month = 12 if ref.month == 1 else ref.month - 1
            prev_year = ref.year - 1 if ref.month == 1 else ref.year
            prev_last = monthrange(prev_year, prev_month)[1]
            start = date(prev_year, prev_month, min(ndk, prev_last))
        else:
            start = date(ref.year, ref.month, cur_day)

    next_month = 1 if start.month == 12 else start.month + 1
    next_year = start.year + 1 if start.month == 12 else start.year
    next_last = monthrange(next_year, next_month)[1]
    next_start = date(next_year, next_month, min(ndk, next_last))
    end_ky = next_start - timedelta(days=1)
    prev_end_ky = start - timedelta(days=1)
    return start, ref, end_ky, prev_end_ky


def tinh_tien_ky_cong_to(
    userevn,
    tieu_thu,
    tu_ngay,
    den_ngay,
    *,
    loai_gia=LOAI_GIA_MAC_DINH,
    so_ho=SO_HO_MAC_DINH,
    bang_loai_gia=None,
    chi_so_dau_ky=None,
    chi_so_theo_ngay=None,
    san_luong_khung_gio=None,
    san_luong_giai_doan=None,
    _tinhtiendien=None,
    _laychisongay=None,
    _lay_san_luong_khung_gio=None,
):
    """Tính tiền điện cho một kỳ theo loại giá, số hộ và dữ liệu khung giờ/mốc chỉ số."""
    danh_muc = bang_loai_gia or BIEU_GIA_MAC_DINH
    ma_loai = loai_gia if loai_gia in danh_muc else LOAI_GIA_MAC_DINH
    so_ho_int = max(1, int(so_ho or SO_HO_MAC_DINH))
    loai_cfg = danh_muc.get(ma_loai)
    kieu = loai_cfg.get("kieu", KIEU_BAC_THANG) if loai_cfg else KIEU_BAC_THANG

    d_tu = _chuan_hoa_ngay(tu_ngay)
    d_den = _chuan_hoa_ngay(den_ngay)

    chi_so_moc = None
    if (
        loai_cfg
        and kieu != KIEU_BAC_THANG
        and d_tu is not None
        and d_den is not None
        and d_tu < d_den
        and chi_so_dau_ky is not None
    ):
        chi_so_moc_map = {}
        fn_lay_cs = _laychisongay or laychisongay
        for pb in loai_cfg.get("phien_ban", []):
            ngay_hl = _chuan_hoa_ngay(pb.get("tu_ngay"))
            if ngay_hl is not None and d_tu < ngay_hl <= d_den:
                ngay_chot = ngay_hl - timedelta(days=1)
                if chi_so_theo_ngay is not None:
                    cs = chi_so_theo_ngay.get(ngay_chot)
                else:
                    cs = fn_lay_cs(userevn, ngay_chot.strftime("%Y-%m-%d"))
                if cs is not None:
                    chi_so_moc_map[ngay_hl.isoformat()] = cs
        if chi_so_moc_map:
            chi_so_moc = chi_so_moc_map

    sl_khung_gio = san_luong_khung_gio
    if kieu == KIEU_KHUNG_GIO and d_tu is not None and d_den is not None:
        if sl_khung_gio is None:
            fn_lay_tou = _lay_san_luong_khung_gio or lay_san_luong_khung_gio
            sl_khung_gio = fn_lay_tou(
                userevn,
                d_tu.strftime("%d-%m-%Y"),
                d_den.strftime("%d-%m-%Y"),
            )
        if sl_khung_gio is not None:
            try:
                tieu_thu_val = float(tieu_thu)
                tong_tou = (
                    float(sl_khung_gio.get("bt") or 0)
                    + float(sl_khung_gio.get("td") or 0)
                    + float(sl_khung_gio.get("cd") or 0)
                )
                if abs(tong_tou - tieu_thu_val) > max(2.0, tieu_thu_val * 0.05):
                    _LOGGER.debug(
                        "Sản lượng khung giờ (%.2f) lệch tổng tiêu thụ (%.2f) "
                        "kỳ %s..%s, dùng giá bt",
                        tong_tou,
                        tieu_thu_val,
                        tu_ngay,
                        den_ngay,
                    )
                    sl_khung_gio = None
            except (TypeError, ValueError):
                sl_khung_gio = None

    fn_tinh = _tinhtiendien or tinhtiendien
    return fn_tinh(
        tieu_thu,
        tu_ngay=tu_ngay,
        den_ngay=den_ngay,
        loai_gia=ma_loai,
        so_ho=so_ho_int,
        bang_loai_gia=danh_muc,
        san_luong_khung_gio=sl_khung_gio,
        chi_so_dau_ky=chi_so_dau_ky,
        chi_so_moc=chi_so_moc,
        san_luong_giai_doan=san_luong_giai_doan,
    )


def lay_bang_khung_gio_theo_ngay(userevn):
    """Đọc 1 lần bảng sản lượng khung giờ {date: (bt, td, cd)} cho userevn."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(daily_consumption)")
        columns = {row[1] for row in cursor.fetchall()}
        if not {"kwh_bt", "kwh_td", "kwh_cd"}.issubset(columns):
            return {}

        cursor.execute(
            "SELECT ngay, kwh_bt, kwh_td, kwh_cd FROM daily_consumption WHERE userevn=?",
            (userevn,),
        )
        ket_qua = {}
        for row in cursor.fetchall():
            ngay_dt = _chuan_hoa_ngay(row[0])
            if ngay_dt is None:
                continue
            bt_raw = chuyen_doi_so(row[1])
            td_raw = chuyen_doi_so(row[2])
            cd_raw = chuyen_doi_so(row[3])
            bt_dec = _to_decimal_non_neg(bt_raw)
            td_dec = _to_decimal_non_neg(td_raw)
            cd_dec = _to_decimal_non_neg(cd_raw)
            if (
                (bt_raw is not None and bt_dec is None)
                or (td_raw is not None and td_dec is None)
                or (cd_raw is not None and cd_dec is None)
            ):
                continue
            if td_dec is not None or cd_dec is not None:
                ket_qua[ngay_dt] = (
                    bt_dec if bt_dec is not None else Decimal("0"),
                    td_dec if td_dec is not None else Decimal("0"),
                    cd_dec if cd_dec is not None else Decimal("0"),
                )
        return ket_qua
    except Exception as e:
        _LOGGER.warning(f"lay_bang_khung_gio_theo_ngay({userevn}): {e}")
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def tinh_ky_hien_tai_cong_to(
    userevn,
    *,
    ngaydauky=1,
    loai_gia=LOAI_GIA_MAC_DINH,
    so_ho=SO_HO_MAC_DINH,
    bang_loai_gia=None,
    today=None,
) -> dict:
    """Tính sản lượng và tiền điện kỳ hiện tại dùng cùng quy tắc với sensor.py."""
    danh_muc = bang_loai_gia or BIEU_GIA_MAC_DINH
    ma_loai = loai_gia if loai_gia in danh_muc else LOAI_GIA_MAC_DINH
    loai_cfg = danh_muc.get(ma_loai) or {}
    ten_loai_gia = loai_cfg.get("ten", "")
    so_ho_int = max(1, int(so_ho or SO_HO_MAC_DINH))

    try:
        ndk = max(1, min(31, int(ngaydauky or 1)))
    except (TypeError, ValueError):
        ndk = 1

    today_date = _chuan_hoa_ngay(today) or date.today()
    start_ky, _, end_ky, prev_end_ky = _khoang_ky_theo_ngay(ndk, today_date)

    chi_so_tam_chot, ngay_tam_chot = laychisongaygannhat(
        userevn, today_date.strftime("%Y-%m-%d"), reverse=True
    )
    chi_so_cuoi_ky = laychisongay(userevn, prev_end_ky.strftime("%Y-%m-%d"))
    if chi_so_cuoi_ky is None or chi_so_cuoi_ky <= 0:
        chi_so_cuoi_ky, _ = laychisongaygannhat(
            userevn, prev_end_ky.strftime("%Y-%m-%d"), reverse=False
        )

    den_dem = min(today_date, end_ky)
    rows_ky = laykhoangtieuthukynay(
        userevn,
        start_ky.strftime("%d-%m-%Y"),
        den_dem.strftime("%d-%m-%Y"),
    )
    so_ngay = 0
    tong_kwh_dec = Decimal("0")
    max_row_date = None
    for row in rows_ky:
        ngay_dt = _chuan_hoa_ngay(row[0] if len(row) > 0 else None)
        if ngay_dt is not None and (max_row_date is None or ngay_dt > max_row_date):
            max_row_date = ngay_dt
        kwh_val = chuyen_doi_so(row[2] if len(row) > 2 else None)
        if kwh_val is not None and kwh_val > 0:
            so_ngay += 1
            tong_kwh_dec += Decimal(str(kwh_val))

    ngay_tam_dt = _chuan_hoa_ngay(ngay_tam_chot)
    tieu_thu = 0.0
    den_ngay_dt = den_dem
    chi_so_dau_ky = None
    has_data = False

    if ngay_tam_dt is not None and ngay_tam_dt < start_ky and not rows_ky:
        has_data = False
    elif (
        chi_so_tam_chot is not None
        and chi_so_cuoi_ky is not None
        and chi_so_tam_chot > 0
        and chi_so_cuoi_ky > 0
    ):
        den_ngay_dt = ngay_tam_dt or today_date
        chi_so_dau_ky = chi_so_cuoi_ky
        if chi_so_tam_chot > chi_so_cuoi_ky:
            tieu_thu = round(chi_so_tam_chot - chi_so_cuoi_ky, 2)
            has_data = True
        else:
            tieu_thu = 0.0
            has_data = bool(rows_ky)
    elif tong_kwh_dec > Decimal("0"):
        tieu_thu = round(float(tong_kwh_dec), 2)
        den_ngay_dt = max_row_date or den_dem
        chi_so_dau_ky = None
        has_data = True

    tien_dien = 0
    tien_truoc_thue = 0
    thue = 0
    nhan_thue = "Thuế GTGT"
    chi_tiet = {}

    if tieu_thu > 0:
        tongtien, chi_tiet = tinh_tien_ky_cong_to(
            userevn,
            tieu_thu,
            tu_ngay=start_ky,
            den_ngay=den_ngay_dt,
            loai_gia=ma_loai,
            so_ho=so_ho_int,
            bang_loai_gia=danh_muc,
            chi_so_dau_ky=chi_so_dau_ky,
        )
        tien_dien = int(round(tongtien, 0)) if tongtien is not None else 0
        tien_truoc_thue = chi_tiet.get("Tiền trước thuế", 0)
        nhan_thue = next((k for k in chi_tiet if k.startswith("Thuế ")), "Thuế GTGT")
        thue = chi_tiet.get(nhan_thue, 0)

    if ndk == 1:
        thang, nam = start_ky.month, start_ky.year
    else:
        thang, nam = end_ky.month, end_ky.year

    return {
        "account": userevn,
        "has_data": has_data,
        "ngaydauky": ndk,
        "loai_gia": ma_loai,
        "ten_loai_gia": ten_loai_gia,
        "so_ho": so_ho_int,
        "tu_ngay": start_ky.strftime("%d-%m-%Y"),
        "den_ngay": den_ngay_dt.strftime("%d-%m-%Y"),
        "ket_thuc_ky": end_ky.strftime("%d-%m-%Y"),
        "thang": thang,
        "nam": nam,
        "so_ngay": so_ngay,
        "tieu_thu_kwh": tieu_thu,
        "tien_dien": tien_dien,
        "tien_truoc_thue": tien_truoc_thue,
        "thue": thue,
        "nhan_thue": nhan_thue,
        "chi_so_dau_ky": chi_so_dau_ky,
        "chi_so_tam_chot": (
            chi_so_tam_chot if chi_so_tam_chot is not None and chi_so_tam_chot > 0 else None
        ),
        "chi_tiet": chi_tiet,
    }


def _tao_san_luong_giai_doan_tich_luy(period_start, ngay_dt, loai_cfg, period_days, kieu, tou_map):
    """Tạo san_luong_giai_doan theo tổng kWh từng đoạn khi thiếu chỉ số chốt."""
    bang_bieu = loai_cfg.get("phien_ban") or ()
    if not bang_bieu:
        return None
    giai_doan = _chia_giai_doan(period_start, ngay_dt, bang_bieu)
    if len(giai_doan) <= 1:
        return None

    has_any_tou = kieu == KIEU_KHUNG_GIO and any(d in tou_map for d, _ in period_days)
    result = []
    for seg_start, seg_end, _ in giai_doan:
        if has_any_tou:
            bt_s = Decimal("0")
            td_s = Decimal("0")
            cd_s = Decimal("0")
            seg_has_tou = False
            seg_kwh = Decimal("0")
            for d, kwh_d in period_days:
                if seg_start <= d <= seg_end:
                    seg_kwh += kwh_d
                    if d in tou_map:
                        seg_has_tou = True
                        b, t, c = tou_map[d]
                        bt_s += b
                        td_s += t
                        cd_s += c
            if seg_has_tou:
                result.append({"bt": _so_sach(bt_s), "td": _so_sach(td_s), "cd": _so_sach(cd_s)})
            else:
                result.append(_so_sach(seg_kwh))
        else:
            seg_kwh = sum((kwh_d for d, kwh_d in period_days if seg_start <= d <= seg_end), Decimal("0"))
            result.append(_so_sach(seg_kwh))
    return result


def tinh_chi_phi_theo_ngay(
    userevn,
    rows,
    *,
    ngaydauky=1,
    loai_gia=LOAI_GIA_MAC_DINH,
    so_ho=SO_HO_MAC_DINH,
    bang_loai_gia=None,
):
    """Tính tiền điện theo ngày và tiền lũy kế theo kỳ từ cùng biểu giá với sensor.py."""
    danh_muc = bang_loai_gia or BIEU_GIA_MAC_DINH
    ma_loai = loai_gia if loai_gia in danh_muc else LOAI_GIA_MAC_DINH
    loai_cfg = danh_muc.get(ma_loai) or {}
    kieu = loai_cfg.get("kieu", KIEU_BAC_THANG)
    so_ho_int = max(1, int(so_ho or SO_HO_MAC_DINH))

    try:
        ndk = max(1, min(31, int(ngaydauky or 1)))
    except (TypeError, ValueError):
        ndk = 1

    parsed = []
    chi_so_theo_ngay = {}
    for row in rows or ():
        try:
            raw_ngay = row[0] if len(row) > 0 else ""
            ngay_dt = _chuan_hoa_ngay(raw_ngay)
            if ngay_dt is None:
                continue
            chi_so_val = chuyen_doi_so(row[1] if len(row) > 1 else None)
            chi_so = chi_so_val if chi_so_val is not None else 0.0
            if chi_so > 0:
                chi_so_theo_ngay[ngay_dt] = chi_so
            tieu_thu_val = chuyen_doi_so(row[2] if len(row) > 2 else None)
            tieu_thu = tieu_thu_val if tieu_thu_val is not None and tieu_thu_val > 0 else 0.0
            parsed.append((ngay_dt, ngay_dt.strftime("%d-%m-%Y"), chi_so, tieu_thu))
        except Exception as row_ex:
            _LOGGER.warning("Bỏ qua dòng tiêu thụ lỗi %s: %s", row, row_ex)
            continue

    # Bắt buộc sắp xếp theo datetime.date (laykhoangtieuthukynay sort theo chuỗi dd-mm-yyyy).
    parsed.sort(key=lambda item: item[0])

    tou_map = lay_bang_khung_gio_theo_ngay(userevn) if kieu == KIEU_KHUNG_GIO else {}

    def _no_tou_lookup(*_args):
        return None

    moc_doi_gia = []
    if kieu != KIEU_BAC_THANG:
        for pb in loai_cfg.get("phien_ban", []):
            ngay_hl = _chuan_hoa_ngay(pb.get("tu_ngay"))
            if ngay_hl is not None:
                moc_doi_gia.append(ngay_hl)

    ket_qua = []
    current_period_start = None
    chi_so_dau_ky = None
    cum_kwh_dec = Decimal("0")
    prev_cum_cost = 0
    cum_bt = Decimal("0")
    cum_td = Decimal("0")
    cum_cd = Decimal("0")
    has_period_tou = False
    period_days = []

    for ngay_dt, ngay_str, chi_so, tieu_thu in parsed:
        period_start, _, _, prev_end_ky = _khoang_ky_theo_ngay(ndk, ngay_dt)
        if period_start != current_period_start:
            current_period_start = period_start
            chi_so_dau_ky = chi_so_theo_ngay.get(prev_end_ky)
            cum_kwh_dec = Decimal("0")
            prev_cum_cost = 0
            cum_bt = Decimal("0")
            cum_td = Decimal("0")
            cum_cd = Decimal("0")
            has_period_tou = False
            period_days = []

        tieu_thu_dec = Decimal(str(tieu_thu))
        if tieu_thu > 0:
            cum_kwh_dec += tieu_thu_dec
            period_days.append((ngay_dt, tieu_thu_dec))
            if ngay_dt in tou_map:
                b, t, c = tou_map[ngay_dt]
                cum_bt += b
                cum_td += t
                cum_cd += c
                has_period_tou = True

            tou_arg = (
                {
                    "bt": _so_sach(cum_bt),
                    "td": _so_sach(cum_td),
                    "cd": _so_sach(cum_cd),
                }
                if has_period_tou
                else None
            )

            sl_giai_doan = None
            if kieu != KIEU_BAC_THANG and any(period_start < m <= ngay_dt for m in moc_doi_gia):
                thieu_moc = chi_so_dau_ky is None or any(
                    (m - timedelta(days=1)) not in chi_so_theo_ngay
                    for m in moc_doi_gia
                    if period_start < m <= ngay_dt
                )
                if thieu_moc:
                    sl_giai_doan = _tao_san_luong_giai_doan_tich_luy(
                        period_start, ngay_dt, loai_cfg, period_days, kieu, tou_map
                    )

            tongtien, _ = tinh_tien_ky_cong_to(
                userevn,
                float(cum_kwh_dec),
                tu_ngay=period_start,
                den_ngay=ngay_dt,
                loai_gia=ma_loai,
                so_ho=so_ho_int,
                bang_loai_gia=danh_muc,
                chi_so_dau_ky=chi_so_dau_ky,
                chi_so_theo_ngay=chi_so_theo_ngay,
                san_luong_khung_gio=tou_arg,
                san_luong_giai_doan=sl_giai_doan,
                _lay_san_luong_khung_gio=_no_tou_lookup,
            )
            cum_cost = int(round(tongtien, 0)) if tongtien is not None else prev_cum_cost
            daily_cost = max(0, cum_cost - prev_cum_cost)
            avg_price = int(round(daily_cost / tieu_thu))
            prev_cum_cost = cum_cost
        else:
            cum_cost = prev_cum_cost
            daily_cost = 0
            avg_price = 0

        ket_qua.append({
            "Ngày": ngay_str,
            "Điện tiêu thụ (kWh)": tieu_thu,
            "Tiền điện (VND)": daily_cost,
            "Tiền lũy kế kỳ (VND)": cum_cost,
            "Tiêu thụ lũy kế kỳ (kWh)": round(float(cum_kwh_dec), 2),
            "Đơn giá TB (VND/kWh)": avg_price,
            "Kỳ": period_start.isoformat(),
            "CHISO": chi_so,
        })

    return ket_qua
