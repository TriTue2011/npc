from homeassistant.components.sensor import SensorEntity
from homeassistant.const import STATE_UNKNOWN
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from calendar import monthrange
from datetime import time, timedelta, datetime
import logging
from .const import (
    DOMAIN,
    CONF_CUSTOMER_ID,
    CONF_NGAYDAUKY,
    CONF_LOAI_GIA,
    CONF_SO_HO,
    LOAI_GIA_MAC_DINH,
    SO_HO_MAC_DINH,
    BIEU_GIA_MAC_DINH,
    KIEU_BAC_THANG,
    KIEU_KHUNG_GIO,
)
from .utils import tinhngaydauky, laychisongay, laydientieuthungay, \
    laydientieuthuthang, laykhoangtieuthukynay, tinhtiendien, \
    layhoadon, set_lancapnhapcuoi, get_lancapnhapcuoi, \
    laylichcatdien, laychisongaygannhat, lay_thongbao, \
    lay_san_luong_khung_gio, _chuan_hoa_ngay

_LOGGER = logging.getLogger(__name__)


def _parse_gio_bat_dau(gio_str):
    """Parse giờ bắt đầu dạng 'HH:MM' (chấp nhận 'H:MM', 'HHhMM').

    Lỗi/thiếu -> time.min (00:00) để thứ tự vẫn xác định. Mọi bản ghi
    từ parser đều có giờ 'HH:MM' hợp lệ nên fallback này chỉ là phòng thủ.
    """
    if not gio_str:
        return time.min
    s = str(gio_str).strip()
    for fmt in ("%H:%M", "%Hh%M"):
        try:
            return datetime.strptime(s, fmt).time()
        except (ValueError, TypeError):
            continue
    return time.min


def _khoa_sap_xep_lich(event):
    """Khóa sắp xếp một đợt cắt điện: (ngày, giờ bắt đầu).

    Trước đây sensor chỉ sắp theo ngày nên hai đợt cùng ngày giữ nguyên
    thứ tự chèn (đợt 15:00 có thể đứng trước đợt 06:00) và state lấy
    nhầm đợt muộn hơn. Sắp theo (ngày, giờ bắt đầu) để đợt sớm nhất
    lên đầu; ngày parse lỗi -> xếp cuối.
    """
    try:
        ngay = datetime.strptime(event.get("Ngày") or "", "%d-%m-%Y")
    except (ValueError, TypeError):
        ngay = datetime.max
    return (ngay, _parse_gio_bat_dau(event.get("Thời gian từ")))


def _dinh_dang_state_lich_cat_dien(future_events):
    """Định dạng state sensor lịch cắt điện: liệt kê mọi đợt cắt trong
    cùng ngày với đợt gần nhất.

    future_events đã sắp theo (ngày, giờ bắt đầu). Một đợt -> giữ nguyên
    dạng cũ «Có (DD-MM-YYYY HH:MM - HH:MM)». Nhiều đợt cùng ngày ->
    ngày chỉ ghi một lần, các khung giờ nối bằng «, »:
    «Có (13-11-2026 06:00 - 08:00, 15:00 - 17:00)». Các đợt ở ngày
    khác không đưa vào state (vẫn nằm trong thuộc tính Tương Lai).
    Đợt thiếu giờ bắt đầu/kết thúc thì bỏ qua để state không bị vỡ.
    """
    if not future_events:
        return "Không có lịch cắt điện"
    ngay = (future_events[0].get("Ngày") or "").strip()
    khung_gio = []
    for event in future_events:
        if (event.get("Ngày") or "").strip() != ngay:
            continue
        tu = (event.get("Thời gian từ") or "").strip()
        den = (event.get("Thời gian đến") or "").strip()
        if tu and den:
            khung_gio.append(f"{tu} - {den}")
    if not khung_gio:
        return "Không có lịch cắt điện"
    return f"Có ({ngay} {', '.join(khung_gio)})"


async def async_setup_entry(hass, config_entry, async_add_entities):
    """Set up EVN VN sensors from a config entry."""
    customer_id = config_entry.data[CONF_CUSTOMER_ID]
    ngaydauky = None
    if config_entry.options and CONF_NGAYDAUKY in config_entry.options:
        ngaydauky = int(config_entry.options[CONF_NGAYDAUKY])
        _LOGGER.info(f"Setting up EVN VN sensors with ngaydauky={ngaydauky} from options")
    else:
        ngaydauky = int(config_entry.data.get(CONF_NGAYDAUKY, 1))
        _LOGGER.info(f"Setting up EVN VN sensors with ngaydauky={ngaydauky} from data")

    loai_gia = (
        config_entry.options.get(CONF_LOAI_GIA, LOAI_GIA_MAC_DINH)
        if config_entry.options
        else LOAI_GIA_MAC_DINH
    )
    so_ho = (
        max(1, int(config_entry.options.get(CONF_SO_HO, SO_HO_MAC_DINH)))
        if config_entry.options
        else SO_HO_MAC_DINH
    )

    # Get coordinator from hass.data
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]

    SENSOR_TYPES = [
        "chi_so_cuoi_ky", "chi_so_tam_chot",
        "tieu_thu_ky_nay", "tien_dien_ky_nay",
        "tieu_thu_ky_truoc", "tien_dien_ky_truoc",
        "tieu_thu_ky_truoc_nua", "tien_dien_ky_truoc_nua",
        "tieu_thu_hom_nay", "tieu_thu_hom_qua", "tieu_thu_hom_kia",
        "chi_tiet_dien_tieu_thu_ky_nay", "tien_dien_san_luong_nam_nay",
        "lich_cat_dien", "lan_cap_nhat_cuoi", "tien_no",
        "thong_tin_khach_hang",
        "thong_bao_ngung_dien", "thong_bao_hoa_don", "thong_bao_truyen_thong"
    ]
    entities = []
    for sensor_type in SENSOR_TYPES:
        unique_id = f"{customer_id}_{sensor_type}"
        unit = None
        entities.append(
            EVNSensor(
                coordinator,
                customer_id,
                sensor_type,
                unique_id,
                unit,
                ngaydauky,
                loai_gia=loai_gia,
                so_ho=so_ho,
            )
        )
        _LOGGER.debug(f"Adding {len(entities)} sensors for {customer_id}")
    async_add_entities(entities)
    return True


VIETNAMESE_NAMES = {
    "chi_so_cuoi_ky": "Chỉ số cuối kỳ trước",
    "chi_so_tam_chot": "Chỉ số tạm chốt",
    "tieu_thu_ky_nay": "Tiêu thụ kỳ này",
    "tien_dien_ky_nay": "Kỳ này",
    "tieu_thu_ky_truoc": "Tiêu thụ kỳ trước",
    "tien_dien_ky_truoc": "Kỳ trước",
    "tieu_thu_ky_truoc_nua": "Tiêu thụ kỳ trước nữa",
    "tien_dien_ky_truoc_nua": "Kỳ trước nữa",
    "tieu_thu_hom_nay": "Tiêu thụ hôm nay",
    "tieu_thu_hom_qua": "Tiêu thụ hôm qua",
    "tieu_thu_hom_kia": "Tiêu thụ hôm kia",
    "chi_tiet_dien_tieu_thu_ky_nay": "Chi tiết kỳ này",
    "tien_dien_san_luong_nam_nay": "Hóa đơn năm nay",
    "lich_cat_dien": "Lịch cắt điện",
    "lan_cap_nhat_cuoi": "Update Last",
    "tien_no": "Tiền nợ",
    "thong_tin_khach_hang": "Thông tin khách hàng",
    "thong_bao_ngung_dien": "Thông báo ngừng điện",
    "thong_bao_hoa_don": "Thông báo hóa đơn",
    "thong_bao_truyen_thong": "Thông báo truyền thông",
}

# sensor_type -> mục thông báo trong feed app
NOTIF_SENSOR_CATEGORY = {
    "thong_bao_ngung_dien": "NGUNGCAP_DIEN",
    "thong_bao_hoa_don": "HOADON",
    "thong_bao_truyen_thong": "TRUYEN_THONG",
}


class EVNSensor(CoordinatorEntity, SensorEntity):
    """EVN VN Sensor Entity using Coordinator."""

    def __init__(
        self,
        coordinator,
        customer_id,
        sensor_type,
        unique_id,
        unit=None,
        ngaydauky=1,
        loai_gia=LOAI_GIA_MAC_DINH,
        so_ho=SO_HO_MAC_DINH,
    ):
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._userevn = customer_id  # Keep _userevn for backward compatibility with utils
        self._customer_id = customer_id
        self._sensor_type = sensor_type
        self._unique_id = unique_id
        self._unit = unit
        self._ngaydauky = ngaydauky
        self._loai_gia = loai_gia or LOAI_GIA_MAC_DINH
        self._so_ho = max(1, int(so_ho or SO_HO_MAC_DINH))
        self._state = STATE_UNKNOWN
        self._attributes = {}

    def _tinh_tien_ky(self, tieu_thu, tu_ngay, den_ngay, chi_so_dau_ky=None):
        """Tính tiền điện cho một kỳ theo loại giá, số hộ và dữ liệu khung giờ/mốc chỉ số."""
        domain_data = self.coordinator.hass.data.get(DOMAIN, {}) or {}
        tariff_data = domain_data.get("tariff_data") or {}
        bang_loai_gia = tariff_data.get("loai_gia") or BIEU_GIA_MAC_DINH
        ma_loai = self._loai_gia if self._loai_gia in bang_loai_gia else LOAI_GIA_MAC_DINH
        loai_cfg = bang_loai_gia.get(ma_loai)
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
            for pb in loai_cfg.get("phien_ban", []):
                ngay_hl = _chuan_hoa_ngay(pb.get("tu_ngay"))
                if ngay_hl is not None and d_tu < ngay_hl <= d_den:
                    ngay_chot = ngay_hl - timedelta(days=1)
                    cs = laychisongay(self._userevn, ngay_chot.strftime("%Y-%m-%d"))
                    if cs is not None:
                        chi_so_moc_map[ngay_hl.isoformat()] = cs
            if chi_so_moc_map:
                chi_so_moc = chi_so_moc_map

        sl_khung_gio = None
        if kieu == KIEU_KHUNG_GIO and d_tu is not None and d_den is not None:
            sl_khung_gio = lay_san_luong_khung_gio(
                self._userevn,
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

        return tinhtiendien(
            tieu_thu,
            tu_ngay=tu_ngay,
            den_ngay=den_ngay,
            loai_gia=ma_loai,
            so_ho=self._so_ho,
            bang_loai_gia=bang_loai_gia,
            san_luong_khung_gio=sl_khung_gio,
            chi_so_dau_ky=chi_so_dau_ky,
            chi_so_moc=chi_so_moc,
        )

    async def async_added_to_hass(self):
        """Run when entity is added to hass."""
        await super().async_added_to_hass()
        _LOGGER.debug(f"Added {self._sensor_type} sensor to hass for {self._userevn}")

    @property
    def name(self):
        return VIETNAMESE_NAMES.get(
            self._sensor_type,
            self._sensor_type.replace('_', ' ').title()
        )

    @property
    def unique_id(self):
        return self._unique_id

    @property
    def state(self):
        # Cập nhật thời gian mỗi lần bất kỳ cảm biến nào được truy cập
        set_lancapnhapcuoi(self.coordinator.hass, self._userevn)
        today = dt_util.now().date()

        def format_kwh(value):
            if value is None:
                return 0
            # Trả về int nếu là số nguyên, nếu không thì trả về round(value, 2) và loại bỏ phần thập phân dư thừa
            rounded = round(value, 2)
            return int(rounded) if rounded == int(rounded) else rounded
        # Chỉ số cuối kỳ trước: chỉ số điện của ngày cuối kỳ trước
        if self._sensor_type == "chi_so_cuoi_ky":
            # Tính ngày cuối kỳ trước dựa trên ngaydauky
            _, _, _, prev_end_ky = tinhngaydauky(self._ngaydauky, today)
            # Thử lấy chỉ số trực tiếp từ ngày cuối kỳ trước
            chi_so = laychisongay(self._userevn, prev_end_ky.strftime("%Y-%m-%d"))
            # Nếu không tìm thấy chỉ số hoặc chỉ số <= 0, thử tìm chỉ số gần nhất
            if chi_so is None or chi_so <= 0:
                ngay_str = prev_end_ky.strftime('%d-%m-%Y')
                _LOGGER.debug(
                    f"Không tìm thấy chỉ số cuối kỳ trước cho ngày {ngay_str} "
                    f"hoặc chỉ số <= 0, thử tìm chỉ số gần nhất"
                )
                # Thử tìm chỉ số gần nhất SAU ngày cuối kỳ trước (reverse=False)
                chi_so_gan_nhat, ngay_gan_nhat = laychisongaygannhat(
                    self._userevn,
                    prev_end_ky.strftime("%Y-%m-%d"),
                    reverse=False  # Tìm ngày gần nhất SAU ngày cuối kỳ
                )
                if chi_so_gan_nhat is not None and chi_so_gan_nhat > 0:
                    _LOGGER.info(
                        f"Đã tìm thấy chỉ số gần nhất sau ngày cuối kỳ trước: "
                        f"{chi_so_gan_nhat} vào ngày {ngay_gan_nhat}"
                    )
                    chi_so = chi_so_gan_nhat
                    self._attributes = {
                        "Ngày": ngay_gan_nhat,
                        "Ghi chú": f"Sử dụng chỉ số gần nhất sau ngày {ngay_str}"
                    }
                    return chi_so
                else:
                    _LOGGER.warning(
                        f"Không tìm thấy chỉ số gần nhất sau ngày cuối kỳ trước {ngay_str}"
                    )
                    self._attributes = {"Ngày": ngay_str}
                    return 0
            else:
                self._attributes = {"Ngày": prev_end_ky.strftime("%d-%m-%Y")}
                return chi_so
        if self._sensor_type == "chi_so_tam_chot":
            chi_so, ngay = laychisongaygannhat(self._userevn, today.strftime("%Y-%m-%d"), reverse=True)
            if chi_so is not None:
                try:
                    ngay_fmt = datetime.strptime(ngay, "%d-%m-%Y").strftime("%d-%m-%Y")
                except Exception:
                    ngay_fmt = ngay
                self._attributes = {"Ngày": ngay_fmt}
                return format_kwh(chi_so)
            return 0
        # Tiêu thụ kỳ này: chỉ số tạm chốt - chỉ số cuối kỳ trước
        if self._sensor_type == "tieu_thu_ky_nay":
            # Lấy giá trị từ các cảm biến khác
            tam_chot_entity_id = f"sensor.{self._userevn}_chi_so_tam_chot"
            cuoi_ky_entity_id = f"sensor.{self._userevn}_chi_so_cuoi_ky"
            # Lấy trạng thái của các cảm biến
            tam_chot_state = self.coordinator.hass.states.get(tam_chot_entity_id)
            cuoi_ky_state = self.coordinator.hass.states.get(cuoi_ky_entity_id)
            # Cố gắng lấy giá trị từ cảm biến
            if tam_chot_state is not None and cuoi_ky_state is not None:
                try:
                    chi_so_tam_chot = float(tam_chot_state.state)
                    chi_so_cuoi_ky = float(cuoi_ky_state.state)
                    # Kiểm tra giá trị hợp lệ
                    if chi_so_tam_chot > 0 and chi_so_cuoi_ky > 0 and chi_so_tam_chot > chi_so_cuoi_ky:
                        tieu_thu = chi_so_tam_chot - chi_so_cuoi_ky
                        # Thêm thông tin thuộc tính
                        self._attributes = {
                            "Chỉ số tạm chốt": chi_so_tam_chot,
                            "Chỉ số cuối kỳ trước": chi_so_cuoi_ky
                        }
                        # Thêm ngày bắt đầu và kết thúc
                        # Ngày bắt đầu kỳ này = ngày sau ngày cuối kỳ trước
                        start_ky, _, _, _ = tinhngaydauky(self._ngaydauky, today)
                        self._attributes["Ngày bắt đầu"] = start_ky.strftime("%d-%m-%Y")
                        if tam_chot_state.attributes.get("Ngày"):
                            self._attributes["Ngày kết thúc"] = tam_chot_state.attributes.get("Ngày")
                        return format_kwh(tieu_thu)
                except (ValueError, TypeError):
                    _LOGGER.warning(
                        f"Không thể chuyển đổi giá trị cảm biến: tam_chot={tam_chot_state.state}, "
                        f"cuoi_ky={cuoi_ky_state.state}"
                    )
            # Nếu không lấy được từ cảm biến, tính trực tiếp
            _LOGGER.debug("Không thể lấy giá trị từ cảm biến, tính trực tiếp")
            # Lấy chỉ số tạm chốt trực tiếp
            chi_so_tam_chot, ngay_tam_chot = laychisongaygannhat(
                self._userevn, today.strftime("%Y-%m-%d"), reverse=True
            )
            # Tính ngày cuối kỳ trước và ngày bắt đầu kỳ này
            start_ky, _, _, prev_end_ky = tinhngaydauky(self._ngaydauky, today)
            # Lấy chỉ số cuối kỳ trước
            chi_so_cuoi_ky = laychisongay(self._userevn, prev_end_ky.strftime("%Y-%m-%d"))
            # Nếu không có chỉ số cuối kỳ trước, tìm chỉ số gần nhất sau ngày đó
            if chi_so_cuoi_ky is None or chi_so_cuoi_ky <= 0:
                chi_so_cuoi_ky, ngay_cuoi_ky = laychisongaygannhat(
                    self._userevn,
                    prev_end_ky.strftime("%Y-%m-%d"),
                    reverse=False
                )
            else:
                ngay_cuoi_ky = prev_end_ky.strftime("%d-%m-%Y")
            # Ngày bắt đầu kỳ này = ngày sau ngày cuối kỳ trước
            ngay_bat_dau_ky = start_ky.strftime("%d-%m-%Y")
            # Nếu có đủ dữ liệu, tính tiêu thụ
            if chi_so_tam_chot is not None and chi_so_cuoi_ky is not None:
                if chi_so_tam_chot > 0 and chi_so_cuoi_ky > 0 and chi_so_tam_chot > chi_so_cuoi_ky:
                    tieu_thu = chi_so_tam_chot - chi_so_cuoi_ky
                    # Thêm thông tin thuộc tính
                    self._attributes = {
                        "Chỉ số tạm chốt": chi_so_tam_chot,
                        "Chỉ số cuối kỳ trước": chi_so_cuoi_ky,
                        "Ngày bắt đầu": ngay_bat_dau_ky,
                        "Ngày kết thúc": ngay_tam_chot
                    }
                    return format_kwh(tieu_thu)
            # Nếu không tính được, trả về 0
            self._attributes = {"Ghi chú": "Không đủ dữ liệu để tính tiêu thụ"}
            return 0

        # Tiền điện kỳ này: tiêu thụ kỳ này nhân công thức tính tiền điện
        if self._sensor_type == "tien_dien_ky_nay":
            # Lấy giá trị từ cảm biến tiêu thụ kỳ này
            tieu_thu_entity_id = f"sensor.{self._userevn}_tieu_thu_ky_nay"
            tieu_thu_state = self.coordinator.hass.states.get(tieu_thu_entity_id)
            if tieu_thu_state is not None and tieu_thu_state.state not in ('unknown', 'unavailable', '0', '0.0'):
                try:
                    tieu_thu = float(tieu_thu_state.state)
                    if tieu_thu > 0:
                        start_ky, _, _, _ = tinhngaydauky(self._ngaydauky, today)
                        tu_ngay = tieu_thu_state.attributes.get("Ngày bắt đầu") or start_ky
                        den_ngay = tieu_thu_state.attributes.get("Ngày kết thúc") or today
                        chi_so_dau_raw = tieu_thu_state.attributes.get("Chỉ số cuối kỳ trước")
                        try:
                            chi_so_dau_ky = (
                                float(chi_so_dau_raw) if chi_so_dau_raw is not None else None
                            )
                        except (ValueError, TypeError):
                            chi_so_dau_ky = None
                        tongtien, chi_tiet = self._tinh_tien_ky(
                            tieu_thu,
                            tu_ngay=tu_ngay,
                            den_ngay=den_ngay,
                            chi_so_dau_ky=chi_so_dau_ky,
                        )
                        self._attributes = {
                            "Tiêu thụ": tieu_thu,
                            "Chi tiết": chi_tiet
                        }
                        # Sao chép thuộc tính từ cảm biến tiêu thụ kỳ này
                        for key, value in tieu_thu_state.attributes.items():
                            if key not in self._attributes:
                                self._attributes[key] = value
                        return int(round(tongtien, 0)) if tongtien is not None else 0
                except (ValueError, TypeError):
                    pass
            # Phương pháp tính trực tiếp nếu không lấy được từ cảm biến
            _LOGGER.debug("Không thể lấy giá trị từ cảm biến tieu_thu_ky_nay, tính trực tiếp")
            # Tính tương tự như cảm biến tiêu thụ kỳ này
            chi_so_tam_chot, ngay_tam_chot = laychisongaygannhat(
                self._userevn, today.strftime("%Y-%m-%d"), reverse=True
            )
            # Tính ngày cuối kỳ trước và ngày bắt đầu kỳ này
            start_ky, _, _, prev_end_ky = tinhngaydauky(self._ngaydauky, today)
            chi_so_cuoi_ky = laychisongay(self._userevn, prev_end_ky.strftime("%Y-%m-%d"))
            if chi_so_cuoi_ky is None or chi_so_cuoi_ky <= 0:
                chi_so_cuoi_ky, ngay_cuoi_ky = laychisongaygannhat(
                    self._userevn,
                    prev_end_ky.strftime("%Y-%m-%d"),
                    reverse=False
                )
            else:
                ngay_cuoi_ky = prev_end_ky.strftime("%d-%m-%Y")
            # Ngày bắt đầu kỳ này = ngày sau ngày cuối kỳ trước
            ngay_bat_dau_ky = start_ky.strftime("%d-%m-%Y")
            if chi_so_tam_chot is not None and chi_so_cuoi_ky is not None:
                if chi_so_tam_chot > 0 and chi_so_cuoi_ky > 0 and chi_so_tam_chot > chi_so_cuoi_ky:
                    tieu_thu = chi_so_tam_chot - chi_so_cuoi_ky
                    tongtien, chi_tiet = self._tinh_tien_ky(
                        tieu_thu,
                        tu_ngay=start_ky,
                        den_ngay=ngay_tam_chot or today,
                        chi_so_dau_ky=chi_so_cuoi_ky,
                    )
                    self._attributes = {
                        "Tiêu thụ": tieu_thu,
                        "Chi tiết": chi_tiet,
                        "Chỉ số tạm chốt": chi_so_tam_chot,
                        "Chỉ số cuối kỳ trước": chi_so_cuoi_ky,
                        "Ngày bắt đầu": ngay_bat_dau_ky,
                        "Ngày kết thúc": ngay_tam_chot
                    }
                    return int(round(tongtien, 0)) if tongtien is not None else 0
            self._attributes = {"Ghi chú": "Không đủ dữ liệu để tính tiền điện"}
            return 0
        # Tiêu thụ hôm nay
        if self._sensor_type == "tieu_thu_hom_nay":
            kwh = laydientieuthungay(self._userevn, today.strftime("%Y-%m-%d"))
            self._attributes = {"Ngày": today.strftime("%d-%m-%Y")}
            return format_kwh(kwh)
        # Tiêu thụ hôm qua
        if self._sensor_type == "tieu_thu_hom_qua":
            yesterday = today - timedelta(days=1)
            kwh = laydientieuthungay(self._userevn, yesterday.strftime("%Y-%m-%d"))
            self._attributes = {"Ngày": yesterday.strftime("%d-%m-%Y")}
            return format_kwh(kwh)
        # Tiêu thụ hôm kia
        if self._sensor_type == "tieu_thu_hom_kia":
            day_before = today - timedelta(days=2)
            kwh = laydientieuthungay(self._userevn, day_before.strftime("%Y-%m-%d"))
            self._attributes = {"Ngày": day_before.strftime("%d-%m-%Y")}
            return format_kwh(kwh)
        # Tiêu thụ kỳ trước
        if self._sensor_type == "tieu_thu_ky_truoc":
            if self._ngaydauky == 1:
                thang = today.month - 1 if today.month > 1 else 12
                nam = today.year if today.month > 1 else today.year - 1
            else:
                if today.day < self._ngaydauky:
                    thang = today.month - 1 if today.month > 1 else 12
                    nam = today.year if today.month > 1 else today.year - 1
                else:
                    thang = today.month
                    nam = today.year
            _, san_luong = laydientieuthuthang(self._userevn, thang, nam)
            self._attributes = {
                "Tháng": f"{thang:02d}",
                "Năm": str(nam)
            }
            if san_luong is None:
                _LOGGER.debug("Không có dữ liệu tieu_thu_ky_truoc từ hóa đơn, tính theo chỉ số")
                start_current, _, end_current, _ = tinhngaydauky(self._ngaydauky, today)
                # Tính ngày cuối kỳ trước
                if self._ngaydauky == 1:
                    if today.month == 1:
                        end_prev = datetime(today.year - 1, 12, 31).date()
                    else:
                        last_day = (datetime(today.year, today.month, 1) - timedelta(days=1)).day
                        end_prev = datetime(today.year, today.month - 1, last_day).date()
                else:
                    end_prev = start_current - timedelta(days=1)
                # Tính ngày cuối kỳ trước nữa
                if self._ngaydauky == 1:
                    if end_prev.month == 1:
                        end_prev_prev = datetime(end_prev.year - 1, 12, 31).date()
                    else:
                        last_day = (datetime(end_prev.year, end_prev.month, 1) - timedelta(days=1)).day
                        end_prev_prev = datetime(end_prev.year, end_prev.month - 1, last_day).date()
                else:
                    if end_prev.day < self._ngaydauky:
                        if end_prev.month == 1:
                            prev_start_month = 12
                            prev_start_year = end_prev.year - 1
                        else:
                            prev_start_month = end_prev.month - 1
                            prev_start_year = end_prev.year
                    else:
                        prev_start_month = end_prev.month
                        prev_start_year = end_prev.year
                    last_day_of_month = monthrange(prev_start_year, prev_start_month)[1]
                    day_to_use = min(self._ngaydauky, last_day_of_month)
                    prev_start = datetime(prev_start_year, prev_start_month, day_to_use).date()
                    end_prev_prev = prev_start - timedelta(days=1)
                end_prev_str = end_prev.strftime('%d-%m-%Y')
                end_prev_prev_str = end_prev_prev.strftime('%d-%m-%Y')
                _LOGGER.debug(f"Ngày cuối kỳ trước: {end_prev_str}, Ngày cuối kỳ trước nữa: {end_prev_prev_str}")
                # Lấy chỉ số cuối kỳ trước
                chi_so_prev = laychisongay(self._userevn, end_prev.strftime("%Y-%m-%d"))
                # Nếu không có chỉ số cuối kỳ trước, tìm chỉ số gần nhất SAU ngày đó (tiến xuống)
                if chi_so_prev is None or chi_so_prev <= 0:
                    chi_so_prev, ngay_prev = laychisongaygannhat(
                        self._userevn,
                        end_prev.strftime("%Y-%m-%d"),
                        reverse=False  # Tìm chỉ số gần nhất SAU ngày cuối kỳ trước
                    )
                    end_prev_str = ngay_prev if chi_so_prev is not None else end_prev_str
                # Lấy chỉ số cuối kỳ trước nữa (đầu kỳ trước)
                chi_so_prev_prev = laychisongay(self._userevn, end_prev_prev.strftime("%Y-%m-%d"))
                # Nếu không có chỉ số cuối kỳ trước nữa, tìm chỉ số gần nhất TRƯỚC ngày đó (tiến lên)
                if chi_so_prev_prev is None or chi_so_prev_prev <= 0:
                    chi_so_prev_prev, ngay_prev_prev = laychisongaygannhat(
                        self._userevn,
                        end_prev_prev.strftime("%Y-%m-%d"),
                        reverse=True  # Tìm chỉ số gần nhất TRƯỚC ngày cuối kỳ trước nữa
                    )
                    end_prev_prev_str = ngay_prev_prev if chi_so_prev_prev is not None else end_prev_prev_str
                # Tính sản lượng nếu có đủ dữ liệu
                if chi_so_prev is not None and chi_so_prev_prev is not None and chi_so_prev > chi_so_prev_prev:
                    san_luong = chi_so_prev - chi_so_prev_prev
                    _LOGGER.debug(f"Tính tieu_thu_ky_truoc: {chi_so_prev} - {chi_so_prev_prev} = {san_luong}")
                    self._attributes.update({
                        "Tính theo chỉ số": True,
                        "Chỉ số đầu kỳ trước": format_kwh(chi_so_prev_prev),
                        "Chỉ số cuối kỳ trước": format_kwh(chi_so_prev),
                        "Ngày đầu kỳ trước": end_prev_prev_str,
                        "Ngày cuối kỳ trước": end_prev_str
                    })
            return format_kwh(san_luong)
        # Tiêu thụ kỳ trước nữa
        if self._sensor_type == "tieu_thu_ky_truoc_nua":
            # Tính kỳ trước nữa dựa trên ngaydauky
            start_current, _, end_current, prev_end_ky = tinhngaydauky(self._ngaydauky, today)
            
            # Tính kỳ trước: từ prev_start_ky đến prev_end_ky
            prev_start_ky, _, _, _ = tinhngaydauky(self._ngaydauky, prev_end_ky)
            
            # Tính kỳ trước nữa: từ prev_start_ky_prev đến prev_end_ky_prev
            # prev_end_ky_prev = prev_start_ky - 1 ngày
            prev_end_ky_prev = prev_start_ky - timedelta(days=1)
            prev_start_ky_prev, _, _, _ = tinhngaydauky(self._ngaydauky, prev_end_ky_prev)
            
            # Lấy chỉ số đầu và cuối kỳ trước nữa
            chi_so_dau_prev_prev = laychisongay(self._userevn, prev_start_ky_prev.strftime("%Y-%m-%d"))
            if chi_so_dau_prev_prev is None or chi_so_dau_prev_prev <= 0:
                chi_so_dau_prev_prev, ngay_dau_prev_prev = laychisongaygannhat(
                    self._userevn,
                    prev_start_ky_prev.strftime("%Y-%m-%d"),
                    reverse=False  # Tìm ngày gần nhất SAU ngày đầu kỳ
                )
            else:
                ngay_dau_prev_prev = prev_start_ky_prev.strftime("%d-%m-%Y")
            
            chi_so_cuoi_prev_prev = laychisongay(self._userevn, prev_end_ky_prev.strftime("%Y-%m-%d"))
            if chi_so_cuoi_prev_prev is None or chi_so_cuoi_prev_prev <= 0:
                chi_so_cuoi_prev_prev, ngay_cuoi_prev_prev = laychisongaygannhat(
                    self._userevn,
                    prev_end_ky_prev.strftime("%Y-%m-%d"),
                    reverse=True  # Tìm ngày gần nhất TRƯỚC ngày cuối kỳ
                )
            else:
                ngay_cuoi_prev_prev = prev_end_ky_prev.strftime("%d-%m-%Y")
            
            # Tính sản lượng kỳ trước nữa
            if chi_so_dau_prev_prev is not None and chi_so_cuoi_prev_prev is not None and chi_so_cuoi_prev_prev > chi_so_dau_prev_prev:
                san_luong = chi_so_cuoi_prev_prev - chi_so_dau_prev_prev
                self._attributes = {
                    "Tính theo chỉ số": True,
                    "Chỉ số đầu kỳ trước nữa": format_kwh(chi_so_dau_prev_prev),
                    "Chỉ số cuối kỳ trước nữa": format_kwh(chi_so_cuoi_prev_prev),
                    "Ngày đầu kỳ trước nữa": ngay_dau_prev_prev,
                    "Ngày cuối kỳ trước nữa": ngay_cuoi_prev_prev
                }
                return format_kwh(san_luong)
            
            # Fallback: thử lấy từ monthly_bill
            prev_start_month = prev_start_ky_prev.month
            prev_start_year = prev_start_ky_prev.year
            _, san_luong = laydientieuthuthang(self._userevn, prev_start_month, prev_start_year)
            self._attributes = {
                "Tháng": f"{prev_start_month:02d}",
                "Năm": str(prev_start_year)
            }
            return format_kwh(san_luong)
        # Tiền điện kỳ trước
        if self._sensor_type == "tien_dien_ky_truoc":
            if self._ngaydauky == 1:
                thang = today.month - 1 if today.month > 1 else 12
                nam = today.year if today.month > 1 else today.year - 1
            else:
                if today.day < self._ngaydauky:
                    thang = today.month - 1 if today.month > 1 else 12
                    nam = today.year if today.month > 1 else today.year - 1
                else:
                    thang = today.month
                    nam = today.year
            tien, _ = laydientieuthuthang(self._userevn, thang, nam)
            self._attributes = {
                "Tháng": f"{thang:02d}",
                "Năm": str(nam)
            }
            # Nếu không có dữ liệu từ hóa đơn tháng, tính bằng công thức tiền điện
            if tien is None:
                _LOGGER.debug("Không có dữ liệu tien_dien_ky_truoc từ hóa đơn, tính theo công thức")
                # Tính ngày cuối kỳ trước và ngày đầu kỳ trước
                start_current, _, end_current, _ = tinhngaydauky(self._ngaydauky, today)
                # Tính ngày cuối kỳ trước
                if self._ngaydauky == 1:
                    if today.month == 1:
                        end_prev = datetime(today.year - 1, 12, 31).date()
                    else:
                        last_day = (datetime(today.year, today.month, 1) - timedelta(days=1)).day
                        end_prev = datetime(today.year, today.month - 1, last_day).date()
                else:
                    end_prev = start_current - timedelta(days=1)
                # Tính ngày cuối kỳ trước nữa
                if self._ngaydauky == 1:
                    if end_prev.month == 1:
                        end_prev_prev = datetime(end_prev.year - 1, 12, 31).date()
                    else:
                        last_day = (datetime(end_prev.year, end_prev.month, 1) - timedelta(days=1)).day
                        end_prev_prev = datetime(end_prev.year, end_prev.month - 1, last_day).date()
                else:
                    if end_prev.day < self._ngaydauky:
                        if end_prev.month == 1:
                            prev_start_month = 12
                            prev_start_year = end_prev.year - 1
                        else:
                            prev_start_month = end_prev.month - 1
                            prev_start_year = end_prev.year
                    else:
                        prev_start_month = end_prev.month
                        prev_start_year = end_prev.year
                    last_day_of_month = monthrange(prev_start_year, prev_start_month)[1]
                    day_to_use = min(self._ngaydauky, last_day_of_month)
                    prev_start = datetime(prev_start_year, prev_start_month, day_to_use).date()
                    end_prev_prev = prev_start - timedelta(days=1)
                end_prev_str = end_prev.strftime('%d-%m-%Y')
                end_prev_prev_str = end_prev_prev.strftime('%d-%m-%Y')
                _LOGGER.debug(f"Ngày cuối kỳ trước: {end_prev_str}, Ngày cuối kỳ trước nữa: {end_prev_prev_str}")
                # Lấy chỉ số cuối kỳ trước
                chi_so_prev = laychisongay(self._userevn, end_prev.strftime("%Y-%m-%d"))
                # Nếu không có chỉ số cuối kỳ trước, tìm chỉ số gần nhất SAU ngày đó (tiến xuống)
                if chi_so_prev is None or chi_so_prev <= 0:
                    chi_so_prev, ngay_prev = laychisongaygannhat(
                        self._userevn,
                        end_prev.strftime("%Y-%m-%d"),
                        reverse=False  # Tìm chỉ số gần nhất SAU ngày cuối kỳ trước
                    )
                    end_prev_str = ngay_prev if chi_so_prev is not None else end_prev_str
                # Lấy chỉ số cuối kỳ trước nữa (đầu kỳ trước)
                chi_so_prev_prev = laychisongay(self._userevn, end_prev_prev.strftime("%Y-%m-%d"))
                # Nếu không có chỉ số cuối kỳ trước nữa, tìm chỉ số gần nhất TRƯỚC ngày đó (tiến lên)
                if chi_so_prev_prev is None or chi_so_prev_prev <= 0:
                    chi_so_prev_prev, ngay_prev_prev = laychisongaygannhat(
                        self._userevn,
                        end_prev_prev.strftime("%Y-%m-%d"),
                        reverse=True  # Tìm chỉ số gần nhất TRƯỚC ngày cuối kỳ trước nữa
                    )
                    end_prev_prev_str = ngay_prev_prev if chi_so_prev_prev is not None else end_prev_prev_str
                # Tính sản lượng nếu có đủ dữ liệu
                if chi_so_prev is not None and chi_so_prev_prev is not None and chi_so_prev > chi_so_prev_prev:
                    tieu_thu = chi_so_prev - chi_so_prev_prev
                    start_prev = end_prev_prev + timedelta(days=1)
                    tien, tien_details = self._tinh_tien_ky(
                        tieu_thu,
                        tu_ngay=start_prev,
                        den_ngay=end_prev,
                        chi_so_dau_ky=chi_so_prev_prev,
                    )
                    _LOGGER.debug(f"Tính tien_dien_ky_truoc theo công thức: {tieu_thu} kWh => {tien} VNĐ")
                    self._attributes.update({
                        "Tính theo công thức": True,
                        "Tiêu thụ": round(tieu_thu, 2),
                        "Chi tiết tính tiền": tien_details,
                        "Chỉ số đầu kỳ trước": format_kwh(chi_so_prev_prev),
                        "Chỉ số cuối kỳ trước": format_kwh(chi_so_prev),
                        "Ngày đầu kỳ trước": end_prev_prev_str,
                        "Ngày cuối kỳ trước": end_prev_str
                    })
                    return int(round(tien, 0)) if tien is not None else 0
            return int(round(tien, 0)) if tien is not None else 0
        # Tiền điện kỳ trước nữa
        if self._sensor_type == "tien_dien_ky_truoc_nua":
            # Tính kỳ trước nữa dựa trên ngaydauky
            start_current, _, end_current, prev_end_ky = tinhngaydauky(self._ngaydauky, today)
            
            # Tính kỳ trước: từ prev_start_ky đến prev_end_ky
            prev_start_ky, _, _, _ = tinhngaydauky(self._ngaydauky, prev_end_ky)
            
            # Tính kỳ trước nữa: từ prev_start_ky_prev đến prev_end_ky_prev
            # prev_end_ky_prev = prev_start_ky - 1 ngày
            prev_end_ky_prev = prev_start_ky - timedelta(days=1)
            prev_start_ky_prev, _, _, _ = tinhngaydauky(self._ngaydauky, prev_end_ky_prev)
            
            # Lấy chỉ số đầu và cuối kỳ trước nữa
            chi_so_dau_prev_prev = laychisongay(self._userevn, prev_start_ky_prev.strftime("%Y-%m-%d"))
            if chi_so_dau_prev_prev is None or chi_so_dau_prev_prev <= 0:
                chi_so_dau_prev_prev, ngay_dau_prev_prev = laychisongaygannhat(
                    self._userevn,
                    prev_start_ky_prev.strftime("%Y-%m-%d"),
                    reverse=False  # Tìm ngày gần nhất SAU ngày đầu kỳ
                )
            else:
                ngay_dau_prev_prev = prev_start_ky_prev.strftime("%d-%m-%Y")
            
            chi_so_cuoi_prev_prev = laychisongay(self._userevn, prev_end_ky_prev.strftime("%Y-%m-%d"))
            if chi_so_cuoi_prev_prev is None or chi_so_cuoi_prev_prev <= 0:
                chi_so_cuoi_prev_prev, ngay_cuoi_prev_prev = laychisongaygannhat(
                    self._userevn,
                    prev_end_ky_prev.strftime("%Y-%m-%d"),
                    reverse=True  # Tìm ngày gần nhất TRƯỚC ngày cuối kỳ
                )
            else:
                ngay_cuoi_prev_prev = prev_end_ky_prev.strftime("%d-%m-%Y")
            
            # Tính tiêu thụ và tiền điện kỳ trước nữa
            if chi_so_dau_prev_prev is not None and chi_so_cuoi_prev_prev is not None and chi_so_cuoi_prev_prev > chi_so_dau_prev_prev:
                tieu_thu = chi_so_cuoi_prev_prev - chi_so_dau_prev_prev
                tien, tien_details = self._tinh_tien_ky(
                    tieu_thu,
                    tu_ngay=prev_start_ky_prev,
                    den_ngay=prev_end_ky_prev,
                    chi_so_dau_ky=chi_so_dau_prev_prev,
                )
                self._attributes = {
                    "Tính theo công thức": True,
                    "Tiêu thụ": round(tieu_thu, 2),
                    "Chi tiết tính tiền": tien_details,
                    "Chỉ số đầu kỳ trước nữa": format_kwh(chi_so_dau_prev_prev),
                    "Chỉ số cuối kỳ trước nữa": format_kwh(chi_so_cuoi_prev_prev),
                    "Ngày đầu kỳ trước nữa": ngay_dau_prev_prev,
                    "Ngày cuối kỳ trước nữa": ngay_cuoi_prev_prev
                }
                return int(round(tien, 0)) if tien is not None else 0
            
            # Fallback: thử lấy từ monthly_bill
            prev_start_month = prev_start_ky_prev.month
            prev_start_year = prev_start_ky_prev.year
            tien, _ = laydientieuthuthang(self._userevn, prev_start_month, prev_start_year)
            self._attributes = {
                "Tháng": f"{prev_start_month:02d}",
                "Năm": str(prev_start_year)
            }
            return int(round(tien, 0)) if tien is not None else 0
        # Chi tiết tiêu thụ kỳ này
        if self._sensor_type == "chi_tiet_dien_tieu_thu_ky_nay":
            today = dt_util.now().date()
            if self._ngaydauky == 1:
                start = today.replace(day=1)
            elif today.day < self._ngaydauky:
                prev_month = today.month - 1 if today.month > 1 else 12
                prev_year = today.year if today.month > 1 else today.year - 1
                start = today.replace(year=prev_year, month=prev_month, day=self._ngaydauky)
            else:
                start = today.replace(day=self._ngaydauky)
            end = today
            all_dates = [start + timedelta(days=i) for i in range((end - start).days + 1)][::-1]
            start_db = all_dates[-1].strftime("%d-%m-%Y")
            end_db = all_dates[0].strftime("%d-%m-%Y")
            rows = laykhoangtieuthukynay(self._userevn, start_db, end_db)
            rows_dict = {row[0].strip(): {"chi_so": row[1], "dien": row[2]} for row in rows} if rows else {}
            data = [
                {
                    "Ngày": d.strftime("%d-%m-%Y"),
                    "Chỉ số": rows_dict.get(d.strftime("%d-%m-%Y"), {}).get("chi_so", "Không có dữ liệu"),
                    "Điện tiêu thụ (kWh)": rows_dict.get(d.strftime("%d-%m-%Y"), {}).get("dien", "Không có dữ liệu")
                }
                for d in all_dates
            ]
            self._attributes = {
                "Bắt đầu": start.strftime("%d-%m-%Y"),
                "Kết thúc": end.strftime("%d-%m-%Y"),
                "Chi Tiết": data
            }
            return end.strftime("%m-%Y")
        # Tiền điện sản lượng năm nay
        if self._sensor_type == "tien_dien_san_luong_nam_nay":
            now = dt_util.now()
            rows = layhoadon(self._userevn, now.year)
            tien_dien_data = []
            san_luong_data = []
            sorted_rows = sorted(rows, key=lambda x: x[0], reverse=True)
            for row in sorted_rows:
                thang, tien_dien, san_luong_kwh = row
                thang_fmt = f"01-{int(thang):02d}-{now.year}"
                tien_dien_data.append({
                    "Tháng": thang_fmt,
                    "Năm": now.year,
                    "Tiền Điện": str(tien_dien)
                })
                san_luong_data.append({
                    "Tháng": thang_fmt,
                    "Năm": now.year,
                    "Điện tiêu thụ (KWh)": str(san_luong_kwh)
                })
            self._attributes = {
                "TienDien": tien_dien_data,
                "SanLuong": san_luong_data
            }
            return str(now.year)
        # Lịch cắt điện
        if self._sensor_type == "lich_cat_dien":
            lich_cat_dien = laylichcatdien(self._userevn)
            if lich_cat_dien:
                today_date = dt_util.now().date()
                future_events = []
                past_events = []
                
                for event in lich_cat_dien:
                    if not event.get("Ngày"):
                        continue
                    try:
                        event_date = datetime.strptime(event["Ngày"], "%d-%m-%Y").date()
                        if event_date > today_date:
                            future_events.append(event)
                        else:
                            past_events.append(event)
                    except (ValueError, TypeError) as e:
                        _LOGGER.warning(f"Error parsing date '{event.get('Ngày')}' in lich_cat_dien: {e}")
                        continue
                
                future_events.sort(key=_khoa_sap_xep_lich)
                past_events.sort(key=_khoa_sap_xep_lich, reverse=True)
                self._attributes = {
                    "Tương Lai": future_events,
                    "Quá Khứ": past_events
                }
                if future_events:
                    # future_events đã sắp theo (ngày, giờ bắt đầu)
                    # nên [0] là đợt sớm nhất (không chỉ cùng ngày).
                    earliest_event = future_events[0]
                    self._attributes.update({
                        "Ngày": earliest_event["Ngày"],
                        "Thời gian từ": earliest_event["Thời gian từ"],
                        "Thời gian đến": earliest_event["Thời gian đến"],
                        "Khu vực": earliest_event["Khu vực"],
                        "Lý do": earliest_event["Lý do"],
                    })
                    # State liệt kê mọi đợt trong cùng ngày với đợt sớm
                    # nhất để người xem biết hết trong 1 ngày; các đợt
                    # ở ngày khác vẫn nằm trong thuộc tính Tương Lai.
                    return _dinh_dang_state_lich_cat_dien(future_events)
                else:
                    self._attributes = {
                        "Tương Lai": [],
                        "Quá Khứ": past_events
                    }
                    return "Không có lịch cắt điện"
            else:
                # Không có dữ liệu trong DB
                self._attributes = {
                    "Tương Lai": [],
                    "Quá Khứ": []
                }
                return "Không có lịch cắt điện"
        # Thời gian cập nhật cuối cùng
        if self._sensor_type == "lan_cap_nhat_cuoi":
            last_update = get_lancapnhapcuoi(self.coordinator.hass, self._userevn)
            self._attributes = {"device_class": "timestamp"}
            if last_update is not None:
                return last_update.isoformat()
            else:
                return None
        # Thông tin khách hàng lấy từ lần đăng nhập gần nhất
        if self._sensor_type == "thong_tin_khach_hang":
            api = getattr(self.coordinator, "api", None)
            self._attributes = {
                "Mã khách hàng": self._userevn,
                "Địa chỉ": getattr(api, "dia_chi", None),
                "Điện lực": getattr(api, "ma_dviqly", None),
                "Số điện thoại": getattr(api, "dien_thoai", None),
                "Khu vực": getattr(api, "region", None),
            }
            return getattr(api, "ten_khang", None) or self._userevn
        # Thông báo theo mục (Ngừng điện / Hóa đơn / Truyền thông): tin mới
        # nhất làm state để lịch sử/hoạt động của HA tự dựng, kèm 5 tin gần đây.
        if self._sensor_type in NOTIF_SENSOR_CATEGORY:
            loai = NOTIF_SENSOR_CATEGORY[self._sensor_type]
            items = lay_thongbao(self._userevn, loai, 5)
            if items:
                latest = items[0]
                self._attributes = {
                    "Tiêu đề": latest["Tiêu đề"],
                    "Thời gian": latest["Thời gian"],
                    "Đã đọc": latest["Đã đọc"],
                    "Nội dung": latest["Nội dung"],
                    "Gần đây": items,
                }
                # State của HA giới hạn 255 ký tự; nội dung dài thì cắt bớt.
                noi_dung = latest["Nội dung"] or latest["Tiêu đề"] or ""
                return noi_dung[:255]
            self._attributes = {"Gần đây": []}
            return "Chưa có thông báo"
        # Tiền nợ
        if self._sensor_type == "tien_no":
            from .utils import lay_tien_no_evn
            tien_no, ngay_cap_nhat = lay_tien_no_evn(self._userevn)
            if tien_no is not None:
                self._attributes = {"Ngày cập nhật": ngay_cap_nhat}
                return tien_no
            else:
                self._attributes = {}
                return 0

    @property
    def icon(self):
        ICON_MAPPING = {
            "chi_so_cuoi_ky": "mdi:transmission-tower-export",
            "chi_so_tam_chot": "mdi:transmission-tower-export",
            "tieu_thu_ky_nay": "mdi:transmission-tower-export",
            "tieu_thu_hom_nay": "mdi:transmission-tower-export",
            "tieu_thu_hom_qua": "mdi:transmission-tower-export",
            "tieu_thu_hom_kia": "mdi:transmission-tower-export",
            "tieu_thu_ky_truoc": "mdi:transmission-tower-export",
            "tieu_thu_ky_truoc_nua": "mdi:transmission-tower-export",
            "tien_dien_ky_truoc": "mdi:cash-multiple",
            "tien_dien_ky_nay": "mdi:cash-multiple",
            "tien_dien_ky_truoc_nua": "mdi:cash-multiple",
            "lan_cap_nhat_cuoi": "mdi:clock-time-eight",
            "chi_tiet_dien_tieu_thu_ky_nay": "mdi:calendar-month",
            "tien_dien_san_luong_nam_nay": "mdi:calendar-month",
            "tien_no": "mdi:cash-multiple",
            "lich_cat_dien": "mdi:calendar-alert",
            "thong_tin_khach_hang": "mdi:account-box",
            "thong_bao_ngung_dien": "mdi:flash-off",
            "thong_bao_hoa_don": "mdi:receipt-text",
            "thong_bao_truyen_thong": "mdi:bullhorn"
        }
        return ICON_MAPPING.get(self._sensor_type, None)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._customer_id)},
            "name": f"EVN VN Device ({self._customer_id})",
            "manufacturer": "TriTue2011",
            "model": "EVN VN",
            "sw_version": "2026.1.25",
        }

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        # Lịch cắt điện luôn available, ngay cả khi không có data
        if self._sensor_type in ("lich_cat_dien", "thong_bao_ngung_dien",
                                 "thong_bao_hoa_don", "thong_bao_truyen_thong"):
            return True
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        return self._attributes

    @property
    def unit_of_measurement(self):
        if self._sensor_type == "tien_dien_san_luong_nam_nay":
            return None
        if self._sensor_type.startswith("chi_so_"):
            return "kWh"
        if self._sensor_type.startswith("tieu_thu"):
            return "kWh"
        if self._sensor_type.startswith("tien_"):
            return "VNĐ"
        return self._unit
