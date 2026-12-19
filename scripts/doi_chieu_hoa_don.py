#!/usr/bin/env python3
"""Đối chiếu hóa đơn tiền điện EVN trong SQLite với hàm tinhtiendien()."""

from __future__ import annotations

import argparse
from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import importlib.util
from pathlib import Path
import re
import sqlite3
import sys
import types
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
NPC_DIR = REPO_ROOT / "custom_components" / "npc"

PAT_THANG_NAM = re.compile(r"[Tt]háng\s*:?\s*(\d{1,2})/(\d{4})")
PAT_KWH = re.compile(r"(\d+(?:\.\d+)?)\s*kWh")
PAT_TONG_TIEN = re.compile(
    r"(?:tổng tiền|thanh toán)\s*:?\s*(\d[\d,]*)\s*đồng",
    re.IGNORECASE,
)
PAT_NGAY_GHI = re.compile(r"ghi chỉ số ngày\s*(\d{1,2})", re.IGNORECASE)

NGUONG_LECH_KHOP = 100
THUE_GTGT_MAC_DINH = 0.08
EPS_SO_NGUYEN = 1e-6
SAI_SO_CHI_SO_TOI_DA = 2.0


@dataclass(frozen=True)
class KetQuaDoiChieu:
    """Một dòng kết quả đối chiếu hóa đơn."""

    ma_kh: str
    nam: int
    thang: int
    tu_ngay: date
    den_ngay: date
    kwh: float
    tien_evn: int
    tien_tinh: int
    lech: int
    la_sl_nguyen: bool
    ghi_chu: str
    la_ky_tron_mot_bieu: bool
    loai_gia: str = "sinh_hoat"
    cach_chia: str = ""


def _nap_module_npc() -> tuple[Any, Any, Any, Any]:
    """Nạp BIEU_GIA_DIEN, BIEU_GIA_MAC_DINH, KIEU_BAC_THANG và tinhtiendien không cần homeassistant."""
    root_str = str(REPO_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)

    pkg_name = "npc_script_pkg"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(NPC_DIR)]
    sys.modules[pkg_name] = pkg

    def _load(submodule: str) -> Any:
        file_path = NPC_DIR / f"{submodule}.py"
        full_name = f"{pkg_name}.{submodule}"
        spec = importlib.util.spec_from_file_location(full_name, file_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Không thể nạp module từ {file_path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = mod
        spec.loader.exec_module(mod)
        return mod

    const_mod = _load("const")
    utils_mod = _load("utils")
    return (
        const_mod.BIEU_GIA_DIEN,
        const_mod.BIEU_GIA_MAC_DINH,
        const_mod.KIEU_BAC_THANG,
        utils_mod.tinhtiendien,
    )


BIEU_GIA_DIEN, BIEU_GIA_MAC_DINH, KIEU_BAC_THANG, tinhtiendien = _nap_module_npc()


def che_ma_khach(ma: str) -> str:
    """Che mã khách hàng, chỉ giữ 4 ký tự cuối dạng ****1234."""
    ma_str = str(ma) if ma is not None else ""
    if len(ma_str) < 4:
        return "****" if ma_str else ""
    return f"****{ma_str[-4:]}"


def khoang_ky_hoa_don(nam: int, thang: int, ngaydauky: int) -> tuple[date, date]:
    """Tính khoảng ngày [tu_ngay, den_ngay] của kỳ hóa đơn tháng/năm."""
    if ngaydauky <= 1:
        last_day = monthrange(nam, thang)[1]
        return date(nam, thang, 1), date(nam, thang, last_day)

    if thang == 1:
        prev_year, prev_month = nam - 1, 12
    else:
        prev_year, prev_month = nam, thang - 1

    last_day_prev = monthrange(prev_year, prev_month)[1]
    last_day_cur = monthrange(nam, thang)[1]
    tu_ngay = date(prev_year, prev_month, min(ngaydauky, last_day_prev))
    den_ngay = date(nam, thang, min(ngaydauky - 1, last_day_cur))
    return tu_ngay, den_ngay


def _bang_ton_tai(conn: sqlite3.Connection, ten_bang: str) -> bool:
    """Kiểm tra bảng có tồn tại trong SQLite hay không."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (ten_bang,),
    ).fetchone()
    return row is not None


def _ngay_dau_ky_tu_ngay_ghi(ngay_ghi: int) -> int:
    """Quy đổi ngày ghi chỉ số sang ngày đầu kỳ (ngày ghi >= 31 thì đầu kỳ = 1)."""
    return 1 if ngay_ghi >= 31 else ngay_ghi + 1


def _tu_nhan_dien_ngay_dau_ky(conn: sqlite3.Connection) -> dict[str, int]:
    """Nhận diện ngày đầu kỳ từ ngày ghi chỉ số trong notifications."""
    if not _bang_ton_tai(conn, "notifications"):
        return {}

    dem_ngay: dict[str, Counter[int]] = defaultdict(Counter)
    rows = conn.execute(
        "SELECT userevn, tieu_de, noi_dung FROM notifications WHERE loai = ?",
        ("HOADON",),
    ).fetchall()
    for userevn, tieu_de, noi_dung in rows:
        if userevn is None:
            continue
        noi_dung_gop = f"{tieu_de or ''}\n{noi_dung or ''}"
        match = PAT_NGAY_GHI.search(noi_dung_gop)
        if match:
            ngay_ghi = int(match.group(1))
            if 1 <= ngay_ghi <= 31:
                dem_ngay[userevn][ngay_ghi] += 1

    ket_qua: dict[str, int] = {}
    for userevn, counter in dem_ngay.items():
        ngay_ghi_pho_bien = counter.most_common(1)[0][0]
        ket_qua[userevn] = _ngay_dau_ky_tu_ngay_ghi(ngay_ghi_pho_bien)
    return ket_qua


def _chuyen_so_thuc(value: Any) -> float | None:
    """Chuyển đổi giá trị số (kể cả chuỗi dấu phẩy) sang float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip().replace(",", ".")
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _phan_loai_ghi_chu(kwh: float, lech: int) -> tuple[bool, str]:
    """Xác định sản lượng có nguyên không và ghi chú đối chiếu."""
    la_sl_nguyen = abs(kwh - round(kwh)) <= EPS_SO_NGUYEN
    if not la_sl_nguyen:
        return False, "SL dương lịch (thập phân)"
    if abs(lech) == 0:
        return True, "Khớp 0 đ"
    if abs(lech) <= NGUONG_LECH_KHOP:
        return True, "Khớp ≤ 100 đ"
    return True, "Lệch > 100 đ"


def _tim_bieu_tron_ky(tu_ngay: date, den_ngay: date) -> dict[str, Any] | None:
    """Trả về biểu giá duy nhất nếu [tu_ngay, den_ngay] trọn 1 biểu, ngược lại None."""
    cac_bieu = []
    for muc in BIEU_GIA_DIEN:
        raw_ngay = muc.get("tu_ngay")
        ngay_hl = date.fromisoformat(raw_ngay) if isinstance(raw_ngay, str) else raw_ngay
        cac_bieu.append((ngay_hl, muc))
    cac_bieu.sort(key=lambda item: (item[0] is not None, item[0] or date.min))

    idx = 0
    for i, (ngay_hl, _) in enumerate(cac_bieu):
        if ngay_hl is None or ngay_hl <= tu_ngay:
            idx = i
        else:
            break

    for i in range(idx + 1, len(cac_bieu)):
        ngay_hl, _ = cac_bieu[i]
        if ngay_hl is not None and tu_ngay < ngay_hl <= den_ngay:
            return None
    return cac_bieu[idx][1]


def _lay_chi_so_ngay_db(conn: sqlite3.Connection, userevn: str, ngay: date) -> float | None:
    """Đọc chỉ số cuối ngày (định dạng dd-mm-yyyy) từ bảng daily_consumption."""
    if not _bang_ton_tai(conn, "daily_consumption"):
        return None
    row = conn.execute(
        "SELECT chi_so FROM daily_consumption WHERE userevn = ? AND ngay = ?",
        (userevn, ngay.strftime("%d-%m-%Y")),
    ).fetchone()
    if row is None:
        return None
    return _chuyen_so_thuc(row[0])


def _tim_chi_so_chot_ky(
    conn: sqlite3.Connection | None,
    userevn: str,
    tu_ngay: date,
    den_ngay: date,
    kwh: float,
    phien_ban_list: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> tuple[float | None, dict[str, float] | None]:
    """Tìm chỉ số đầu kỳ và chỉ số chốt tại các mốc đổi giá nằm trong kỳ."""
    if conn is None or not _bang_ton_tai(conn, "daily_consumption"):
        return None, None

    cac_moc: set[date] = set()
    for muc in phien_ban_list:
        raw_ngay = muc.get("tu_ngay")
        if raw_ngay is None:
            continue
        ngay_hl = date.fromisoformat(raw_ngay) if isinstance(raw_ngay, str) else raw_ngay
        if tu_ngay < ngay_hl <= den_ngay:
            cac_moc.add(ngay_hl)

    if not cac_moc:
        return None, None

    # EVN NPC lưu chi_so là chỉ số cuối ngày (24:00). Kỳ ghi chỉ số ngày G
    # thực tế chốt lúc 00:00 ngày G = cuối ngày G-1, nên ứng viên -2 khớp sát nhất.
    chi_so_dau_ky: float | None = None
    sai_so_tot_nhat: float | None = None
    for offset in (-2, -1):
        cs_dau = _lay_chi_so_ngay_db(conn, userevn, tu_ngay + timedelta(days=offset))
        cs_cuoi = _lay_chi_so_ngay_db(conn, userevn, den_ngay + timedelta(days=offset + 1))
        if cs_dau is None or cs_cuoi is None:
            continue
        sai_so = abs((cs_cuoi - cs_dau) - kwh)
        if sai_so <= SAI_SO_CHI_SO_TOI_DA and (sai_so_tot_nhat is None or sai_so < sai_so_tot_nhat):
            sai_so_tot_nhat = sai_so
            chi_so_dau_ky = cs_dau

    if chi_so_dau_ky is None:
        chi_so_dau_ky = _lay_chi_so_ngay_db(conn, userevn, tu_ngay - timedelta(days=1))
    if chi_so_dau_ky is None:
        return None, None

    chi_so_moc: dict[str, float] = {}
    for ngay_hl in sorted(cac_moc):
        cs_moc = _lay_chi_so_ngay_db(conn, userevn, ngay_hl - timedelta(days=1))
        if cs_moc is None:
            return None, None
        chi_so_moc[ngay_hl.isoformat()] = cs_moc

    return chi_so_dau_ky, chi_so_moc


def _tinh_dong_doi_chieu(
    userevn: str,
    nam: int,
    thang: int,
    kwh: float,
    tien_evn_val: float,
    ngaydauky: int,
    loai_gia: str = "sinh_hoat",
    conn: sqlite3.Connection | None = None,
) -> KetQuaDoiChieu | None:
    """Tính toán một dòng đối chiếu cho hóa đơn."""
    tu_ngay, den_ngay = khoang_ky_hoa_don(nam, thang, ngaydauky)
    cfg = BIEU_GIA_MAC_DINH[loai_gia]
    kieu = cfg.get("kieu", KIEU_BAC_THANG)

    chi_so_dau_ky: float | None = None
    chi_so_moc: dict[str, float] | None = None
    if kieu != KIEU_BAC_THANG:
        chi_so_dau_ky, chi_so_moc = _tim_chi_so_chot_ky(
            conn, userevn, tu_ngay, den_ngay, kwh, cfg.get("phien_ban", ())
        )

    tien_tinh_raw, chi_tiet = tinhtiendien(
        kwh,
        tu_ngay=tu_ngay,
        den_ngay=den_ngay,
        loai_gia=loai_gia,
        chi_so_dau_ky=chi_so_dau_ky,
        chi_so_moc=chi_so_moc,
    )
    if tien_tinh_raw is None:
        return None
    tien_tinh_tron = int(round(tien_tinh_raw))
    tien_evn_tron = int(round(tien_evn_val))
    lech = tien_tinh_tron - tien_evn_tron
    la_sl_nguyen, ghi_chu = _phan_loai_ghi_chu(kwh, lech)
    la_ky_tron = "Chi tiết theo giai đoạn" not in chi_tiet
    cach_chia = str(chi_tiet.get("Cách chia", ""))
    if not la_ky_tron and kieu != KIEU_BAC_THANG:
        if cach_chia == "Theo chỉ số chốt":
            ghi_chu = f"{ghi_chu} (chỉ số chốt)"
        elif cach_chia == "Theo số ngày" and lech != 0:
            ghi_chu = f"{ghi_chu} (thiếu chỉ số chốt, chia theo ngày)"
    return KetQuaDoiChieu(
        ma_kh=userevn,
        nam=nam,
        thang=thang,
        tu_ngay=tu_ngay,
        den_ngay=den_ngay,
        kwh=kwh,
        tien_evn=tien_evn_tron,
        tien_tinh=tien_tinh_tron,
        lech=lech,
        la_sl_nguyen=la_sl_nguyen,
        ghi_chu=ghi_chu,
        la_ky_tron_mot_bieu=la_ky_tron,
        loai_gia=loai_gia,
        cach_chia=cach_chia,
    )


def _doc_monthly_bill(
    conn: sqlite3.Connection,
    ngay_dau_ky_map: dict[str, int],
    ep_ngay_dau_ky: int | None,
) -> list[tuple[str, int, int, float, float, int]]:
    """Đọc toàn bộ bản ghi hợp lệ từ bảng monthly_bill."""
    if not _bang_ton_tai(conn, "monthly_bill"):
        return []

    rows = conn.execute(
        """
        SELECT userevn, nam, thang, san_luong_kwh, tien_dien
        FROM monthly_bill
        WHERE userevn IS NOT NULL AND tien_dien IS NOT NULL AND san_luong_kwh IS NOT NULL
        ORDER BY userevn, nam, thang
        """
    ).fetchall()

    ban_ghi: list[tuple[str, int, int, float, float, int]] = []
    for userevn, nam, thang, san_luong_raw, tien_dien_raw in rows:
        if userevn is None:
            continue
        kwh = _chuyen_so_thuc(san_luong_raw)
        tien_evn = _chuyen_so_thuc(tien_dien_raw)
        if kwh is None or tien_evn is None:
            continue
        ngaydauky = ep_ngay_dau_ky if ep_ngay_dau_ky is not None else ngay_dau_ky_map.get(userevn, 1)
        ban_ghi.append((userevn, int(nam), int(thang), kwh, tien_evn, ngaydauky))
    return ban_ghi


def _doc_notifications(
    conn: sqlite3.Connection,
    ngay_dau_ky_map: dict[str, int],
    ep_ngay_dau_ky: int | None,
) -> tuple[bool, list[tuple[str, int, int, float, float, int]], int]:
    """Đọc các thông báo hóa đơn EVN (loại HOADON)."""
    if not _bang_ton_tai(conn, "notifications"):
        return False, [], 0

    rows = conn.execute(
        "SELECT userevn, tieu_de, noi_dung FROM notifications WHERE loai = ?",
        ("HOADON",),
    ).fetchall()

    ban_ghi: list[tuple[str, int, int, float, float, int]] = []
    so_bo_qua = 0
    for userevn, tieu_de, noi_dung in rows:
        if userevn is None:
            so_bo_qua += 1
            continue
        van_ban = f"{tieu_de or ''}\n{noi_dung or ''}"
        m_thang = PAT_THANG_NAM.search(van_ban)
        m_kwh = PAT_KWH.search(van_ban)
        m_tien = PAT_TONG_TIEN.search(van_ban)
        if not (m_thang and m_kwh and m_tien):
            so_bo_qua += 1
            continue

        thang = int(m_thang.group(1))
        nam = int(m_thang.group(2))
        if not (1 <= thang <= 12):
            so_bo_qua += 1
            continue
        kwh = float(m_kwh.group(1))
        tien_evn = float(m_tien.group(1).replace(",", ""))

        if ep_ngay_dau_ky is not None:
            ngaydauky = ep_ngay_dau_ky
        else:
            m_ngay = PAT_NGAY_GHI.search(van_ban)
            if m_ngay:
                ngaydauky = _ngay_dau_ky_tu_ngay_ghi(int(m_ngay.group(1)))
            else:
                ngaydauky = ngay_dau_ky_map.get(userevn, 1)

        ban_ghi.append((userevn, nam, thang, kwh, tien_evn, ngaydauky))

    ban_ghi.sort(key=lambda r: (r[0], r[1], r[2]))
    return True, ban_ghi, so_bo_qua


def _parse_loai_gia_rules(raw_items: list[str], parser: argparse.ArgumentParser) -> list[tuple[str, str]]:
    """Phân tích danh sách MA_CUOI=LOAI từ CLI và kiểm tra hợp lệ."""
    rules: list[tuple[str, str]] = []
    for item in raw_items:
        if "=" not in item:
            parser.error(f"Tham số --loai-gia không đúng định dạng MA_CUOI=LOAI: {item!r}")
        mau, loai = (part.strip() for part in item.split("=", 1))
        if not mau:
            parser.error(f"Mã/hậu tố khách hàng trống trong --loai-gia: {item!r}")
        if loai not in BIEU_GIA_MAC_DINH:
            cac_ma = ", ".join(BIEU_GIA_MAC_DINH.keys())
            parser.error(f"Loại giá không hợp lệ: {loai!r}. Hợp lệ: {cac_ma}")
        rules.append((mau, loai))
    return rules


def _tim_loai_gia_theo_quy_tac(ma_kh: str, rules: list[tuple[str, str]]) -> str | None:
    """Tìm loại giá khớp theo mã đầy đủ hoặc hậu tố (ưu tiên mẫu dài nhất)."""
    best_len = -1
    best_loai: str | None = None
    for mau, loai in rules:
        if ma_kh == mau or ma_kh.endswith(mau):
            if len(mau) >= best_len:
                best_len = len(mau)
                best_loai = loai
    return best_loai


def _xep_hang_loai_gia(
    conn: sqlite3.Connection | None,
    ban_ghi_list: list[tuple[str, int, int, float, float, int]],
) -> list[tuple[str, str, int]]:
    """Chấm điểm toàn bộ loại giá trong BIEU_GIA_MAC_DINH theo max |lệch| trên SL nguyên."""
    ds_nguyen = [r for r in ban_ghi_list if abs(r[3] - round(r[3])) <= EPS_SO_NGUYEN]
    if not ds_nguyen:
        return []

    ket_qua: list[tuple[str, str, int]] = []
    for ma_loai, cfg in BIEU_GIA_MAC_DINH.items():
        max_lech = 0
        hop_le = True
        for userevn, nam, thang, kwh, tien_evn, ngaydauky in ds_nguyen:
            dong = _tinh_dong_doi_chieu(
                userevn, nam, thang, kwh, tien_evn, ngaydauky, loai_gia=ma_loai, conn=conn
            )
            if dong is None:
                hop_le = False
                break
            lech_abs = abs(dong.lech)
            if lech_abs > max_lech:
                max_lech = lech_abs
        if hop_le:
            ket_qua.append((ma_loai, str(cfg.get("ten", ma_loai)), max_lech))

    ket_qua.sort(key=lambda item: (item[2], 0 if item[0] == "sinh_hoat" else 1, item[0]))
    return ket_qua


def _xay_dung_map_loai_gia(
    conn: sqlite3.Connection,
    ban_ghi_uu_tien: list[tuple[str, int, int, float, float, int]],
    ban_ghi_phu: list[tuple[str, int, int, float, float, int]],
    rules: list[tuple[str, str]],
    tu_chon_bieu: bool,
) -> dict[str, str]:
    """Xác định loại giá áp dụng cho từng công tơ."""
    tat_ca_ma = {r[0] for r in ban_ghi_uu_tien} | {r[0] for r in ban_ghi_phu}
    loai_gia_map: dict[str, str] = {}

    theo_ma_uu_tien: dict[str, list[tuple[str, int, int, float, float, int]]] = defaultdict(list)
    for r in ban_ghi_uu_tien:
        theo_ma_uu_tien[r[0]].append(r)

    theo_ma_phu: dict[str, list[tuple[str, int, int, float, float, int]]] = defaultdict(list)
    for r in ban_ghi_phu:
        theo_ma_phu[r[0]].append(r)

    for ma_kh in sorted(tat_ca_ma):
        loai_chi_dinh = _tim_loai_gia_theo_quy_tac(ma_kh, rules)
        if loai_chi_dinh is not None:
            loai_gia_map[ma_kh] = loai_chi_dinh
            continue
        if not tu_chon_bieu:
            loai_gia_map[ma_kh] = "sinh_hoat"
            continue

        xep_hang = _xep_hang_loai_gia(conn, theo_ma_uu_tien.get(ma_kh, []))
        if not xep_hang:
            xep_hang = _xep_hang_loai_gia(conn, theo_ma_phu.get(ma_kh, []))
        loai_gia_map[ma_kh] = xep_hang[0][0] if xep_hang else "sinh_hoat"

    return loai_gia_map


def _tinh_danh_sach_doi_chieu(
    conn: sqlite3.Connection,
    ban_ghi_list: list[tuple[str, int, int, float, float, int]],
    loai_gia_map: dict[str, str],
) -> list[KetQuaDoiChieu]:
    """Tính kết quả đối chiếu cho danh sách bản ghi hóa đơn."""
    ket_qua: list[KetQuaDoiChieu] = []
    for userevn, nam, thang, kwh, tien_evn, ngaydauky in ban_ghi_list:
        loai_gia = loai_gia_map.get(userevn, "sinh_hoat")
        dong = _tinh_dong_doi_chieu(
            userevn, nam, thang, kwh, tien_evn, ngaydauky, loai_gia=loai_gia, conn=conn
        )
        if dong is not None:
            ket_qua.append(dong)
    return ket_qua


def _dinh_dang_kwh(kwh: float) -> str:
    """Định dạng kWh gọn (số nguyên không kèm .0)."""
    if abs(kwh - round(kwh)) <= EPS_SO_NGUYEN:
        return f"{int(round(kwh))}"
    return f"{kwh:.2f}"


def _dinh_dang_tien(so_tien: int) -> str:
    """Định dạng tiền nguyên có dấu phẩy phân cách nghìn."""
    return f"{so_tien:,}"


def _in_bang_doi_chieu(dong_list: list[KetQuaDoiChieu]) -> None:
    """In bảng Markdown đối chiếu hóa đơn."""
    if not dong_list:
        print("_Không có dữ liệu phù hợp._")
        return

    print("| Mã KH | Loại giá | Tháng | Khoảng kỳ | kWh | Tiền EVN | Tiền tính | Lệch | Ghi chú |")
    print("| --- | --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |")
    for r in dong_list:
        ky_str = f"{r.tu_ngay:%d/%m/%Y}–{r.den_ngay:%d/%m/%Y}"
        thang_str = f"{r.thang:02d}/{r.nam}"
        lech_str = f"{r.lech:+,}" if r.lech != 0 else "0"
        print(
            f"| {che_ma_khach(r.ma_kh)} | {r.loai_gia} | {thang_str} | {ky_str} "
            f"| {_dinh_dang_kwh(r.kwh)} | {_dinh_dang_tien(r.tien_evn)} "
            f"| {_dinh_dang_tien(r.tien_tinh)} | {lech_str} | {r.ghi_chu} |"
        )


def _thong_ke_sl_nguyen(dong_list: list[KetQuaDoiChieu]) -> dict[str, int]:
    """Đếm số hóa đơn sản lượng nguyên theo mức lệch."""
    ds = [r for r in dong_list if r.la_sl_nguyen]
    khop_0 = sum(1 for r in ds if abs(r.lech) == 0)
    lech_1_100 = sum(1 for r in ds if 0 < abs(r.lech) <= NGUONG_LECH_KHOP)
    lech_lon = sum(1 for r in ds if abs(r.lech) > NGUONG_LECH_KHOP)
    return {
        "tong": len(ds),
        "khop_0": khop_0,
        "lech_1_100": lech_1_100,
        "khop_100": khop_0 + lech_1_100,
        "lech_lon": lech_lon,
    }


def _in_chan_doan_cong_to(
    ma_kh: str,
    cac_dong: list[KetQuaDoiChieu],
    ban_ghi_cong_to: list[tuple[str, int, int, float, float, int]],
    conn: sqlite3.Connection | None,
) -> None:
    """In chẩn đoán giả thuyết N hộ dùng chung, 15 loại giá và đơn giá trước thuế."""
    print(f"\n#### Công tơ `{che_ma_khach(ma_kh)}`")

    ky_tron = [
        (r, _tim_bieu_tron_ky(r.tu_ngay, r.den_ngay))
        for r in cac_dong
        if r.la_sl_nguyen and r.la_ky_tron_mot_bieu
    ]
    ky_tron = [(r, b) for r, b in ky_tron if b is not None]

    if ky_tron:
        print(f"\nGiả thuyết N hộ dùng chung (sinh hoạt, trên {len(ky_tron)} kỳ trọn 1 biểu):\n")
        print("| N | Max \\|lệch\\| (đ) |")
        print("| :---: | ---: |")
        tot_nhat: tuple[int, int] | None = None
        for n in range(1, 11):
            max_lech = 0
            for r, bieu in ky_tron:
                bac_n = tuple(
                    (None if limit is None else limit * n, don_gia)
                    for limit, don_gia in bieu["bac"]
                )
                bieu_n = {
                    "ma": f"{bieu.get('ma', '')}_x{n}",
                    "ten": bieu.get("ten", ""),
                    "tu_ngay": bieu.get("tu_ngay"),
                    "thue": bieu.get("thue", THUE_GTGT_MAC_DINH),
                    "bac": bac_n,
                }
                tien_n, _ = tinhtiendien(r.kwh, bieu=bieu_n)
                if tien_n is None:
                    continue
                lech_n = abs(int(round(tien_n)) - r.tien_evn)
                if lech_n > max_lech:
                    max_lech = lech_n
            if tot_nhat is None or max_lech < tot_nhat[1]:
                tot_nhat = (n, max_lech)
            print(f"| {n} | {_dinh_dang_tien(max_lech)} |")
        if tot_nhat is not None:
            print(
                f"\n→ Khớp nhất (sinh hoạt): **N = {tot_nhat[0]}** "
                f"(max |lệch| = {_dinh_dang_tien(tot_nhat[1])} đ)."
            )
    else:
        print("\n_Không có kỳ trọn 1 biểu đủ điều kiện kiểm tra giả thuyết N hộ._")

    xep_hang_bieu = _xep_hang_loai_gia(conn, ban_ghi_cong_to)
    if xep_hang_bieu:
        print(f"\nĐối chiếu {len(xep_hang_bieu)} loại giá trong `BIEU_GIA_MAC_DINH` (top 5 khớp nhất):\n")
        print("| Mã loại giá | Tên | Max \\|lệch\\| (đ) |")
        print("| --- | --- | ---: |")
        for ma_loai, ten_loai, max_lech in xep_hang_bieu[:5]:
            print(f"| `{ma_loai}` | {ten_loai} | {_dinh_dang_tien(max_lech)} |")
        best_ma, best_ten, best_lech = xep_hang_bieu[0]
        print(
            f"\n→ Loại giá khớp nhất: **`{best_ma}`** ({best_ten}) — "
            f"max |lệch| = {_dinh_dang_tien(best_lech)} đ."
        )

    print("\nĐơn giá trước thuế (`tien_evn / 1.08 / kwh`) theo tháng:\n")
    print("| Tháng | kWh | Tiền EVN (đ) | Đơn giá trước thuế (đ/kWh) |")
    print("| :---: | ---: | ---: | ---: |")
    for r in sorted(cac_dong, key=lambda item: (item.nam, item.thang)):
        don_gia = (r.tien_evn / (1.0 + THUE_GTGT_MAC_DINH) / r.kwh) if r.kwh > 0 else 0.0
        print(
            f"| {r.thang:02d}/{r.nam} | {_dinh_dang_kwh(r.kwh)} "
            f"| {_dinh_dang_tien(r.tien_evn)} | {don_gia:,.1f} |"
        )


def _tao_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Đối chiếu hóa đơn EVN trong SQLite với hàm tinhtiendien()."
    )
    parser.add_argument("db", help="Đường dẫn tới tệp SQLite (mở ở chế độ chỉ đọc).")
    parser.add_argument(
        "--ngay-dau-ky",
        type=int,
        default=None,
        help="Ép ngày đầu kỳ (1–31) cho tất cả công tơ.",
    )
    parser.add_argument(
        "--loai-gia",
        action="append",
        default=[],
        metavar="MA_CUOI=LOAI",
        help="Gán loại giá theo mã khách hàng đầy đủ hoặc hậu tố (lặp lại được).",
    )
    parser.add_argument(
        "--tu-chon-bieu",
        action="store_true",
        help="Tự chọn loại giá khớp nhất trong BIEU_GIA_MAC_DINH cho công tơ chưa gán.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _tao_parser()
    args = parser.parse_args(argv)

    if args.ngay_dau_ky is not None and not (1 <= args.ngay_dau_ky <= 31):
        parser.error("--ngay-dau-ky phải nằm trong khoảng 1..31")

    loai_gia_rules = _parse_loai_gia_rules(args.loai_gia, parser)

    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        parser.error(f"Không tìm thấy tệp cơ sở dữ liệu: {db_path}")

    uri = f"{db_path.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        ngay_dau_ky_map = _tu_nhan_dien_ngay_dau_ky(conn)
        bg_bill = _doc_monthly_bill(conn, ngay_dau_ky_map, args.ngay_dau_ky)
        co_bang_notif, bg_notif, so_bo_qua = _doc_notifications(
            conn, ngay_dau_ky_map, args.ngay_dau_ky
        )

        bg_uu_tien = bg_notif if (co_bang_notif and bg_notif) else bg_bill
        bg_phu = bg_bill if (co_bang_notif and bg_notif) else []
        loai_gia_map = _xay_dung_map_loai_gia(
            conn, bg_uu_tien, bg_phu, loai_gia_rules, args.tu_chon_bieu
        )

        bang1 = _tinh_danh_sach_doi_chieu(conn, bg_bill, loai_gia_map)
        bang2 = _tinh_danh_sach_doi_chieu(conn, bg_notif, loai_gia_map) if co_bang_notif else []

        print("## Bảng 1 — Đối chiếu bảng `monthly_bill`\n")
        _in_bang_doi_chieu(bang1)

        print("\n## Bảng 2 — Đối chiếu thông báo hóa đơn EVN (`notifications`, loại `HOADON`)\n")
        if not co_bang_notif:
            print("_Không tìm thấy bảng `notifications` trong cơ sở dữ liệu._")
        else:
            _in_bang_doi_chieu(bang2)
            if so_bo_qua > 0:
                print(f"\n_Đã bỏ qua {so_bo_qua} thông báo `HOADON` không đủ thông tin hóa đơn._")

        print("\n## Tổng kết & Chẩn đoán công tơ lệch > 100 đ\n")
        tk1 = _thong_ke_sl_nguyen(bang1)
        print("### Thống kê hóa đơn sản lượng nguyên\n")
        print("| Nguồn | Tổng SL nguyên | Khớp 0 đ | Lệch 1–100 đ | Khớp ≤ 100 đ | Lệch > 100 đ |")
        print("| --- | ---: | ---: | ---: | ---: | ---: |")
        print(
            f"| Bảng 1 (`monthly_bill`) | {tk1['tong']} | {tk1['khop_0']} | {tk1['lech_1_100']} "
            f"| {tk1['khop_100']} | {tk1['lech_lon']} |"
        )
        if co_bang_notif:
            tk2 = _thong_ke_sl_nguyen(bang2)
            print(
                f"| Bảng 2 (`notifications`) | {tk2['tong']} | {tk2['khop_0']} "
                f"| {tk2['lech_1_100']} | {tk2['khop_100']} | {tk2['lech_lon']} |"
            )

        nguon_chan_doan = bang2 if (co_bang_notif and bang2) else bang1
        bg_chan_doan = bg_notif if (co_bang_notif and bang2) else bg_bill
        ten_nguon = (
            "Bảng 2 (`notifications`)" if (co_bang_notif and bang2) else "Bảng 1 (`monthly_bill`)"
        )
        cong_to_lech = sorted(
            {r.ma_kh for r in nguon_chan_doan if r.la_sl_nguyen and abs(r.lech) > NGUONG_LECH_KHOP}
        )

        print(f"\n### Chẩn đoán công tơ lệch > 100 đ (nguồn: {ten_nguon})")
        if not cong_to_lech:
            print("\n_Không có công tơ nào có hóa đơn sản lượng nguyên lệch > 100 đ._")
        else:
            for ma_kh in cong_to_lech:
                cac_dong = [r for r in nguon_chan_doan if r.ma_kh == ma_kh]
                ban_ghi_cong_to = [r for r in bg_chan_doan if r[0] == ma_kh]
                _in_chan_doan_cong_to(ma_kh, cac_dong, ban_ghi_cong_to, conn)
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
