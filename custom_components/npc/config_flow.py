"""Config flow for EVN VN integration"""

from datetime import date
import logging
import math
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import (
    DOMAIN,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_CUSTOMER_ID,
    CONF_REGION,
    CONF_NGAYDAUKY,
    CONF_LOAI_GIA,
    CONF_SO_HO,
    LOAI_GIA_MAC_DINH,
    SO_HO_MAC_DINH,
    KIEU_BAC_THANG,
    KIEU_KHUNG_GIO,
    KIEU_DON_GIA,
    THUE_GTGT_MAC_DINH,
    REGION_HN,
    REGION_NPC,
    REGION_CPC,
    REGION_SPC,
    REGION_HCMC,
    CUSTOMER_ID_PREFIX_REGION,
)
from .npc_api import EVNAPI
from .tariff_store import (
    _chuan_hoa_ngay_iso,
    async_load_tariff_data,
    async_save_tariff_data,
    cap_nhat_loai_gia,
    cap_nhat_thap_diem_chu_nhat,
    lay_phien_ban_hien_hanh,
    them_loai_gia_tuy_chinh,
    xoa_loai_gia_tuy_chinh,
)
from .utils import format_chuoi_bac_thang, parse_chuoi_bac_thang

_LOGGER = logging.getLogger(__name__)

REGION_OPTIONS = [
    {"value": REGION_HN, "label": "Hà Nội (HN)"},
    {"value": REGION_NPC, "label": "Miền Bắc (NPC)"},
    {"value": REGION_CPC, "label": "Miền Trung (CPC)"},
    {"value": REGION_SPC, "label": "Miền Nam (SPC)"},
    {"value": REGION_HCMC, "label": "Hồ Chí Minh (HCMC)"},
]

KIEU_OPTIONS = [
    {"value": KIEU_BAC_THANG, "label": "Bậc thang"},
    {"value": KIEU_KHUNG_GIO, "label": "Khung giờ (BT / TĐ / CĐ)"},
    {"value": KIEU_DON_GIA, "label": "Một đơn giá"},
]
KIEU_LABELS = {item["value"]: item["label"] for item in KIEU_OPTIONS}


class EVNConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow for EVN VN."""

    VERSION = 2

    def __init__(self):
        """Initialize config flow."""
        self._user_input = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Handle initial step - select region."""
        errors = {}

        if user_input is not None:
            self._user_input[CONF_REGION] = user_input[CONF_REGION]
            return await self.async_step_credentials()

        schema = vol.Schema({
            vol.Required(CONF_REGION): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=REGION_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            ),
        })

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "info": """
### 🔌 Cấu hình EVN VN

Chọn khu vực điện lực của bạn:
- **HN**: Hà Nội
- **NPC**: Miền Bắc
- **CPC**: Miền Trung  
- **SPC**: Miền Nam
- **HCMC**: Hồ Chí Minh
                """
            }
        )

    async def async_step_credentials(self, user_input: dict[str, Any] | None = None):
        """Handle credentials step."""
        errors = {}

        if user_input is not None:
            self._user_input.update({
                CONF_USERNAME: user_input[CONF_USERNAME],
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            })
            return await self.async_step_customer_id()

        schema = vol.Schema({
            vol.Required(CONF_USERNAME): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                    autocomplete="username"
                )
            ),
            vol.Required(CONF_PASSWORD): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD
                )
            ),
        })

        return self.async_show_form(
            step_id="credentials",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "info": f"""
### 🔐 Thông tin đăng nhập

Nhập username và password để đăng nhập vào hệ thống EVN.

**Khu vực đã chọn**: {self._user_input.get(CONF_REGION, 'N/A')}
                """
            }
        )

    def _account_schema(self, prefill: dict) -> vol.Schema:
        """Form đầy đủ: khu vực + tài khoản + mật khẩu + mã + ngày đầu kỳ.

        Dùng chung cho bước thêm mới và bước reconfigure, điền sẵn từ prefill.
        """
        return vol.Schema({
            vol.Required(
                CONF_REGION,
                default=prefill.get(CONF_REGION, REGION_NPC)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=REGION_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Required(
                CONF_USERNAME,
                default=prefill.get(CONF_USERNAME, "")
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                    autocomplete="username"
                )
            ),
            vol.Required(
                CONF_PASSWORD,
                default=prefill.get(CONF_PASSWORD, "")
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD
                )
            ),
            vol.Required(
                CONF_CUSTOMER_ID,
                default=prefill.get(CONF_CUSTOMER_ID, "")
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                    autocomplete="customer_id"
                )
            ),
            vol.Required(
                CONF_NGAYDAUKY,
                default=int(prefill.get(CONF_NGAYDAUKY, 1))
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=31,
                    mode=selector.NumberSelectorMode.SLIDER,
                    step=1
                )
            ),
        })

    async def _validate_account(self, region, username, password, customer_id):
        """Đăng nhập và thử lấy dữ liệu. Trả None nếu OK, ngược lại mã lỗi.

        Đây là chỗ tài khoản/mật khẩu vừa nhập được kiểm chứng thật: đăng nhập
        rồi gọi get_chisongay. "no_data" nghĩa là đăng nhập được nhưng tài khoản
        này không có quyền đọc mã đó — người dùng nhập mật khẩu đúng rồi thử lại.
        """
        expected_region = CUSTOMER_ID_PREFIX_REGION.get(customer_id[:2])
        if not (customer_id.startswith('P') or customer_id.startswith('S')) or len(customer_id) < 11:
            return "invalid_format"
        if expected_region and expected_region != region:
            _LOGGER.error(
                f"Mã khách hàng {customer_id} thuộc khu vực {expected_region}, "
                f"nhưng đang chọn {region}"
            )
            return "wrong_region"

        api = EVNAPI(self.hass, region, username, password, customer_id)
        try:
            if not await api.login():
                return "invalid_auth"
            from datetime import datetime, timedelta
            today = datetime.now()
            from_date = (today - timedelta(days=7)).strftime("%d/%m/%Y")
            to_date = today.strftime("%d/%m/%Y")
            test_data = await api.get_chisongay(from_date, to_date)
            if test_data and test_data.get("data"):
                return None
            return "no_data"
        except Exception as e:
            _LOGGER.error(f"Error during verification: {e}", exc_info=True)
            return "unknown"
        finally:
            try:
                await api.close()
            except Exception:
                pass

    async def async_step_customer_id(self, user_input: dict[str, Any] | None = None):
        """Handle customer ID and billing cycle step.

        Bước cuối gồm đủ khu vực + tài khoản + mật khẩu + mã + ngày đầu kỳ,
        điền sẵn từ các bước trước. Khi một mã lỗi vì cần tài khoản/khu vực
        khác (ví dụ mã miền Nam phải dùng tài khoản app SPC riêng), người dùng
        sửa ngay tại đây rồi thử lại, không phải làm lại từ đầu.
        """
        errors = {}

        # Giá trị điền sẵn: ưu tiên lần nhập gần nhất, rồi tới các bước trước.
        prefill = dict(self._user_input)
        if user_input:
            prefill.update(user_input)

        if user_input is not None:
            region = user_input[CONF_REGION]
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            customer_id = user_input[CONF_CUSTOMER_ID].strip().upper()
            ngaydauky = int(user_input[CONF_NGAYDAUKY])

            # Nhớ lại để lần thử tiếp theo điền sẵn
            self._user_input.update({
                CONF_REGION: region,
                CONF_USERNAME: username,
                CONF_PASSWORD: password,
            })

            err = await self._validate_account(region, username, password, customer_id)
            if err == "invalid_format":
                errors[CONF_CUSTOMER_ID] = err
            elif err:
                errors["base"] = err
            else:
                await self.async_set_unique_id(customer_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=customer_id,
                    data={
                        CONF_REGION: region,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                        CONF_CUSTOMER_ID: customer_id,
                        CONF_NGAYDAUKY: ngaydauky,
                    }
                )

        return self.async_show_form(
            step_id="customer_id",
            data_schema=self._account_schema(prefill),
            errors=errors,
            description_placeholders={
                "info": """
### 📋 Thông tin tài khoản

Mỗi mã khách hàng là một lần thêm riêng và có thể dùng **tài khoản riêng**.
Nếu một mã báo lỗi vì cần tài khoản hoặc khu vực khác, sửa ngay các ô bên
dưới rồi bấm gửi lại — không cần làm lại từ đầu.

**Ngày đầu kỳ**: Ngày bắt đầu chu kỳ thanh toán hàng tháng (1-31)
                """
            }
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """Cấu hình lại một entry đã có mà không cần xóa.

        Đúng nhu cầu: một mã đã thêm nhưng không ra dữ liệu, mở reconfigure để
        nhập lại mật khẩu (hoặc đổi khu vực/tài khoản) đúng, thử lại, cập nhật
        tại chỗ. Mở từ menu ⋮ của entry → Cấu hình lại.
        """
        errors = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        prefill = {**entry.data, **entry.options}
        if user_input:
            prefill.update(user_input)

        if user_input is not None:
            region = user_input[CONF_REGION]
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            customer_id = user_input[CONF_CUSTOMER_ID].strip().upper()
            ngaydauky = int(user_input[CONF_NGAYDAUKY])

            err = await self._validate_account(region, username, password, customer_id)
            if err == "invalid_format":
                errors[CONF_CUSTOMER_ID] = err
            elif err:
                errors["base"] = err
            else:
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={
                        CONF_REGION: region,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                        CONF_CUSTOMER_ID: customer_id,
                        CONF_NGAYDAUKY: ngaydauky,
                    },
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._account_schema(prefill),
            errors=errors,
            description_placeholders={
                "info": """
### 🔧 Nhập lại tài khoản cho mã này

Mã này chưa lấy được dữ liệu với tài khoản hiện tại. Nhập **mật khẩu đúng**
(hoặc đổi khu vực/tên đăng nhập) rồi bấm gửi để thử lại và cập nhật.
                """
            }
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        """Get options flow handler."""
        return EVNOptionsFlowHandler(config_entry)


class EVNOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow."""

    def __init__(self, config_entry):
        """Initialize options flow."""
        self._entry = config_entry
        self._selected_tariff_id: str | None = None
        self._new_tariff_draft: dict[str, Any] | None = None

    async def _ensure_tariff_data(self) -> dict[str, Any]:
        """Nạp dữ liệu biểu giá từ Store (kèm cache đồng bộ)."""
        return await async_load_tariff_data(self.hass)

    @staticmethod
    def _format_so_gia(val: Any) -> str:
        """Định dạng số đơn giá gọn gàng (bỏ .0 nếu nguyên)."""
        if val is None:
            return "—"
        if isinstance(val, float) and val.is_integer():
            return str(int(val))
        return str(val)

    @staticmethod
    def _thue_sang_phan_tram(thue: Any) -> int | float:
        """Chuyển thuế suất thập phân (0.08) sang phần trăm (8)."""
        pct = round(float(thue) * 100, 2)
        return int(pct) if pct.is_integer() else pct

    @classmethod
    def _tom_tat_gia(cls, loai_cfg: dict[str, Any]) -> str:
        """Tạo chuỗi tóm tắt ngắn gọn cho biểu giá hiện hành."""
        pb = lay_phien_ban_hien_hanh(loai_cfg)
        kieu = loai_cfg.get("kieu")
        if kieu == KIEU_BAC_THANG:
            return format_chuoi_bac_thang(pb.get("bac") or [])
        if kieu == KIEU_KHUNG_GIO:
            bt_s = cls._format_so_gia(pb.get("bt"))
            td_s = cls._format_so_gia(pb.get("td"))
            cd_s = cls._format_so_gia(pb.get("cd"))
            return f"BT {bt_s} / TĐ {td_s} / CĐ {cd_s} đ/kWh"
        return f"{cls._format_so_gia(pb.get('don_gia'))} đ/kWh"

    @staticmethod
    def _parse_thue_phan_tram(val: Any) -> float:
        """Kiểm tra phần trăm VAT (0..100) và trả dạng thập phân."""
        if val is None or isinstance(val, bool):
            raise ValueError("invalid_vat")
        try:
            num = float(str(val).strip())
        except (ValueError, TypeError) as err:
            raise ValueError("invalid_vat") from err
        if not math.isfinite(num) or num < 0 or num > 100:
            raise ValueError("invalid_vat")
        return round(num / 100.0, 6)

    @staticmethod
    def _parse_gia_duong(val: Any) -> int | float:
        """Kiểm tra đơn giá dương hữu hạn; trả int nếu nguyên."""
        if val is None or isinstance(val, bool):
            raise ValueError("invalid_price")
        raw = str(val).strip()
        if not raw:
            raise ValueError("invalid_price")
        try:
            num = float(raw)
        except (ValueError, TypeError) as err:
            raise ValueError("invalid_price") from err
        if not math.isfinite(num) or num <= 0:
            raise ValueError("invalid_price")
        return int(num) if num.is_integer() else num

    @classmethod
    def _parse_gia_tuy_chon(cls, val: Any) -> int | float | None:
        """Kiểm tra đơn giá tùy chọn (rỗng/None trả None)."""
        if val is None or (isinstance(val, str) and not val.strip()):
            return None
        return cls._parse_gia_duong(val)

    @staticmethod
    def _parse_ngay_ap_dung(val: Any) -> str:
        """Kiểm tra và chuẩn hóa ngày áp dụng bắt buộc về YYYY-MM-DD."""
        if val is None or isinstance(val, bool):
            raise ValueError("invalid_date")
        if isinstance(val, str) and not val.strip():
            raise ValueError("invalid_date")
        try:
            iso = _chuan_hoa_ngay_iso(val)
        except ValueError as err:
            raise ValueError("invalid_date") from err
        if not iso:
            raise ValueError("invalid_date")
        return iso

    def _validate_chi_tiet_gia(
        self,
        kieu: str,
        user_input: dict[str, Any],
        ten: str,
    ) -> tuple[dict[str, Any] | None, str | None, dict[str, str]]:
        """Kiểm tra các trường giá, VAT và ngày áp dụng theo kiểu biểu giá."""
        errors: dict[str, str] = {}
        thue: float | None = None
        ngay_iso: str | None = None

        try:
            thue = self._parse_thue_phan_tram(user_input.get("thue_phan_tram"))
        except ValueError:
            errors["thue_phan_tram"] = "invalid_vat"

        try:
            ngay_iso = self._parse_ngay_ap_dung(user_input.get("ngay_ap_dung"))
        except ValueError:
            errors["ngay_ap_dung"] = "invalid_date"

        pb_moi: dict[str, Any] | None = None
        if kieu == KIEU_BAC_THANG:
            try:
                bac_parsed = parse_chuoi_bac_thang(str(user_input.get("bac_text", "")))
                if not errors and thue is not None:
                    pb_moi = {
                        "ten": ten,
                        "thue": thue,
                        "bac": [[lim, price] for lim, price in bac_parsed],
                    }
            except ValueError:
                errors["bac_text"] = "invalid_tiers"
        elif kieu == KIEU_KHUNG_GIO:
            bt = td = cd = None
            try:
                bt = self._parse_gia_duong(user_input.get("gia_bt"))
            except ValueError:
                errors["gia_bt"] = "invalid_price"
            try:
                td = self._parse_gia_tuy_chon(user_input.get("gia_td"))
            except ValueError:
                errors["gia_td"] = "invalid_price"
            try:
                cd = self._parse_gia_tuy_chon(user_input.get("gia_cd"))
            except ValueError:
                errors["gia_cd"] = "invalid_price"
            if not errors and thue is not None and bt is not None:
                pb_moi = {"ten": ten, "thue": thue, "bt": bt, "td": td, "cd": cd}
        else:
            don_gia = None
            try:
                don_gia = self._parse_gia_duong(user_input.get("don_gia"))
            except ValueError:
                errors["don_gia"] = "invalid_price"
            if not errors and thue is not None and don_gia is not None:
                pb_moi = {"ten": ten, "thue": thue, "don_gia": don_gia}

        return pb_moi, ngay_iso, errors

    @staticmethod
    def _so_huu_han(val: Any) -> int | float | None:
        """Trả về số hữu hạn (loại trừ bool), hoặc None nếu không hợp lệ."""
        if val is None or isinstance(val, bool):
            return None
        try:
            num = float(val)
        except (ValueError, TypeError, OverflowError):
            return None
        if not math.isfinite(num):
            return None
        return val if isinstance(val, (int, float)) else num

    @classmethod
    def _build_chi_tiet_fields(
        cls,
        kieu: str,
        defaults: dict[str, Any],
    ) -> dict[Any, Any]:
        """Xây các trường nhập giá, VAT và ngày áp dụng theo kiểu biểu giá."""

        def _text_default(key: str) -> str:
            val = defaults.get(key)
            return "" if val is None else str(val)

        fields: dict[Any, Any] = {}
        if kieu == KIEU_BAC_THANG:
            fields[vol.Required("bac_text", default=_text_default("bac_text"))] = (
                selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                )
            )
        elif kieu == KIEU_KHUNG_GIO:
            bt_default = cls._so_huu_han(defaults.get("gia_bt"))
            bt_key = (
                vol.Required("gia_bt", default=bt_default)
                if bt_default is not None
                else vol.Required("gia_bt")
            )
            fields[bt_key] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
            fields[vol.Optional("gia_td", default=_text_default("gia_td"))] = (
                selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                )
            )
            fields[vol.Optional("gia_cd", default=_text_default("gia_cd"))] = (
                selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                )
            )
        else:
            dg_default = cls._so_huu_han(defaults.get("don_gia"))
            dg_key = (
                vol.Required("don_gia", default=dg_default)
                if dg_default is not None
                else vol.Required("don_gia")
            )
            fields[dg_key] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )

        thue_default = cls._so_huu_han(defaults.get("thue_phan_tram"))
        if thue_default is None:
            thue_default = cls._thue_sang_phan_tram(THUE_GTGT_MAC_DINH)
        fields[
            vol.Required("thue_phan_tram", default=thue_default)
        ] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                max=100,
                step=0.1,
                mode=selector.NumberSelectorMode.BOX,
            )
        )
        fields[
            vol.Required("ngay_ap_dung", default=_text_default("ngay_ap_dung"))
        ] = selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
        )
        return fields

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Hiển thị menu cấu hình EVN."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "cong_to",
                "bieu_gia",
                "them_loai_gia",
                "cai_dat_khung_gio",
            ],
        )

    async def async_step_cong_to(self, user_input: dict[str, Any] | None = None):
        """Cài đặt công tơ: ngày đầu kỳ, loại giá áp dụng và số hộ dùng chung."""
        tariff_data = await self._ensure_tariff_data()
        loai_gia_map = tariff_data["loai_gia"]
        errors: dict[str, str] = {}

        cur_ngay = self._entry.options.get(
            CONF_NGAYDAUKY,
            self._entry.data.get(CONF_NGAYDAUKY, 1),
        )
        cur_loai = self._entry.options.get(CONF_LOAI_GIA, LOAI_GIA_MAC_DINH)
        if cur_loai not in loai_gia_map:
            cur_loai = LOAI_GIA_MAC_DINH
        cur_so_ho = self._entry.options.get(CONF_SO_HO, SO_HO_MAC_DINH)

        if user_input is not None:
            cur_ngay = user_input.get(CONF_NGAYDAUKY, cur_ngay)
            cur_loai = user_input.get(CONF_LOAI_GIA, cur_loai)
            cur_so_ho = user_input.get(CONF_SO_HO, cur_so_ho)

            ngay_num = self._so_huu_han(cur_ngay)
            if (
                ngay_num is None
                or not float(ngay_num).is_integer()
                or not (1 <= int(ngay_num) <= 31)
            ):
                ngay_int = 1
                errors[CONF_NGAYDAUKY] = "invalid_date"
            else:
                ngay_int = int(ngay_num)

            so_ho_num = self._so_huu_han(cur_so_ho)
            if (
                so_ho_num is None
                or not float(so_ho_num).is_integer()
                or int(so_ho_num) < 1
            ):
                so_ho_int = SO_HO_MAC_DINH
                errors[CONF_SO_HO] = "invalid_households"
            else:
                so_ho_int = int(so_ho_num)

            loai_chon = cur_loai if cur_loai in loai_gia_map else LOAI_GIA_MAC_DINH

            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_NGAYDAUKY: ngay_int,
                        CONF_LOAI_GIA: loai_chon,
                        CONF_SO_HO: so_ho_int,
                    },
                )

        loai_options = [
            {"value": ma, "label": cfg["ten"]}
            for ma, cfg in loai_gia_map.items()
        ]
        schema = vol.Schema({
            vol.Required(CONF_NGAYDAUKY, default=cur_ngay): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=31,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_LOAI_GIA, default=cur_loai): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=loai_options,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Required(CONF_SO_HO, default=cur_so_ho): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=100,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        })
        return self.async_show_form(
            step_id="cong_to",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_bieu_gia(self, user_input: dict[str, Any] | None = None):
        """Chọn một loại giá điện để xem/sửa biểu giá hiện hành."""
        tariff_data = await self._ensure_tariff_data()
        loai_gia_map = tariff_data["loai_gia"]

        if user_input is not None:
            ma_chon = user_input.get("ma_loai_gia")
            if ma_chon in loai_gia_map:
                self._selected_tariff_id = ma_chon
                return await self.async_step_bieu_gia_sua()

        default_ma = self._selected_tariff_id
        if default_ma not in loai_gia_map:
            default_ma = self._entry.options.get(CONF_LOAI_GIA, LOAI_GIA_MAC_DINH)
        if default_ma not in loai_gia_map:
            default_ma = LOAI_GIA_MAC_DINH

        options = [
            {
                "value": ma,
                "label": cfg["ten"],
            }
            for ma, cfg in loai_gia_map.items()
        ]
        schema = vol.Schema({
            vol.Required("ma_loai_gia", default=default_ma): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        })
        return self.async_show_form(
            step_id="bieu_gia",
            data_schema=schema,
        )

    async def async_step_bieu_gia_sua(self, user_input: dict[str, Any] | None = None):
        """Sửa biểu giá hiện hành; hệ thống tự lưu lịch sử cũ khi đổi ngày áp dụng."""
        tariff_data = await self._ensure_tariff_data()
        loai_cfg = tariff_data["loai_gia"].get(self._selected_tariff_id)
        if loai_cfg is None:
            return await self.async_step_bieu_gia()

        pb_ht = lay_phien_ban_hien_hanh(loai_cfg)
        # Ngày mặc định = ngày áp dụng của biểu đang dùng: giữ nguyên ngày là sửa đúng biểu đó
        # (cap_nhat_loai_gia thay phiên bản cùng tu_ngay); đổi sang ngày khác mới thêm biểu mới.
        ngay_ht = pb_ht.get("tu_ngay") or date.today().isoformat()
        kieu = loai_cfg["kieu"]
        la_mac_dinh = bool(loai_cfg.get("mac_dinh", False))
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input.get("xoa_loai_gia"):
                if la_mac_dinh:
                    errors["base"] = "cannot_delete_default"
                else:
                    ma_da_xoa = self._selected_tariff_id
                    new_data = xoa_loai_gia_tuy_chinh(
                        tariff_data,
                        ma_da_xoa,
                    )
                    await async_save_tariff_data(self.hass, new_data)
                    config_entries_mgr = getattr(self.hass, "config_entries", None)
                    if (
                        config_entries_mgr is not None
                        and hasattr(config_entries_mgr, "async_entries")
                        and hasattr(config_entries_mgr, "async_update_entry")
                    ):
                        cur_entry_id = getattr(self._entry, "entry_id", None)
                        for entry in config_entries_mgr.async_entries(DOMAIN):
                            if entry is self._entry:
                                continue
                            if (
                                cur_entry_id is not None
                                and getattr(entry, "entry_id", None) == cur_entry_id
                            ):
                                continue
                            if entry.options.get(CONF_LOAI_GIA) == ma_da_xoa:
                                config_entries_mgr.async_update_entry(
                                    entry,
                                    options={
                                        **entry.options,
                                        CONF_LOAI_GIA: LOAI_GIA_MAC_DINH,
                                    },
                                )
                    options_out = dict(self._entry.options)
                    if options_out.get(CONF_LOAI_GIA) == ma_da_xoa:
                        options_out[CONF_LOAI_GIA] = LOAI_GIA_MAC_DINH
                    self._selected_tariff_id = None
                    return self.async_create_entry(title="", data=options_out)
            else:
                ten = str(user_input.get("ten", "")).strip()
                if not ten:
                    errors["ten"] = "empty_name"

                pb_moi, ngay_iso, field_errors = self._validate_chi_tiet_gia(
                    kieu,
                    user_input,
                    ten,
                )
                errors.update(field_errors)

                if not errors and pb_moi is not None:
                    new_data = cap_nhat_loai_gia(
                        tariff_data,
                        self._selected_tariff_id,
                        ten=ten,
                        phien_ban_moi=pb_moi,
                        ngay_ap_dung=ngay_iso,
                    )
                    await async_save_tariff_data(self.hass, new_data)
                    return self.async_create_entry(
                        title="",
                        data=dict(self._entry.options),
                    )

        if user_input is not None:
            defaults: dict[str, Any] = dict(user_input)
            defaults.setdefault("ten", loai_cfg["ten"])
            defaults.setdefault(
                "thue_phan_tram",
                self._thue_sang_phan_tram(pb_ht.get("thue", THUE_GTGT_MAC_DINH)),
            )
            defaults.setdefault("ngay_ap_dung", ngay_ht)
        else:
            defaults = {
                "ten": loai_cfg["ten"],
                "thue_phan_tram": self._thue_sang_phan_tram(
                    pb_ht.get("thue", THUE_GTGT_MAC_DINH)
                ),
                "ngay_ap_dung": ngay_ht,
            }
            if kieu == KIEU_BAC_THANG:
                defaults["bac_text"] = format_chuoi_bac_thang(pb_ht.get("bac") or [])
            elif kieu == KIEU_KHUNG_GIO:
                defaults["gia_bt"] = pb_ht.get("bt")
                defaults["gia_td"] = (
                    ""
                    if pb_ht.get("td") is None
                    else self._format_so_gia(pb_ht.get("td"))
                )
                defaults["gia_cd"] = (
                    ""
                    if pb_ht.get("cd") is None
                    else self._format_so_gia(pb_ht.get("cd"))
                )
            else:
                defaults["don_gia"] = pb_ht.get("don_gia")

        fields: dict[Any, Any] = {
            vol.Required("ten", default=defaults["ten"]): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
        }
        fields.update(self._build_chi_tiet_fields(kieu, defaults))
        if not la_mac_dinh:
            fields[
                vol.Optional(
                    "xoa_loai_gia",
                    default=bool(defaults.get("xoa_loai_gia", False)),
                )
            ] = selector.BooleanSelector()

        return self.async_show_form(
            step_id="bieu_gia_sua",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "ten_loai": loai_cfg["ten"],
                "kieu_label": KIEU_LABELS.get(kieu, kieu),
                "hien_hanh": self._tom_tat_gia(loai_cfg),
            },
        )

    async def async_step_them_loai_gia(self, user_input: dict[str, Any] | None = None):
        """Bước 1 thêm loại giá tùy chỉnh: nhập tên và chọn kiểu tính."""
        errors: dict[str, str] = {}
        ten_default = ""
        kieu_default = KIEU_BAC_THANG

        if user_input is not None:
            ten_raw = str(user_input.get("ten", "")).strip()
            kieu_raw = user_input.get("kieu", KIEU_BAC_THANG)
            ten_default = str(user_input.get("ten", ""))
            kieu_default = kieu_raw
            if not ten_raw:
                errors["ten"] = "empty_name"
            else:
                self._new_tariff_draft = {"ten": ten_raw, "kieu": kieu_raw}
                return await self.async_step_them_loai_gia_chi_tiet()

        schema = vol.Schema({
            vol.Required("ten", default=ten_default): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Required("kieu", default=kieu_default): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=KIEU_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        })
        return self.async_show_form(
            step_id="them_loai_gia",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_them_loai_gia_chi_tiet(
        self,
        user_input: dict[str, Any] | None = None,
    ):
        """Bước 2 thêm loại giá tùy chỉnh: nhập giá, VAT và ngày áp dụng."""
        if not self._new_tariff_draft:
            return await self.async_step_them_loai_gia()

        ten = self._new_tariff_draft["ten"]
        kieu = self._new_tariff_draft["kieu"]
        errors: dict[str, str] = {}

        if user_input is not None:
            pb_moi, ngay_iso, field_errors = self._validate_chi_tiet_gia(
                kieu,
                user_input,
                ten,
            )
            errors.update(field_errors)

            if not errors and pb_moi is not None:
                tariff_data = await self._ensure_tariff_data()
                new_data, _ = them_loai_gia_tuy_chinh(
                    tariff_data,
                    ten=ten,
                    kieu=kieu,
                    phien_ban_dau=pb_moi,
                    ngay_ap_dung=ngay_iso,
                )
                await async_save_tariff_data(self.hass, new_data)
                self._new_tariff_draft = None
                return self.async_create_entry(
                    title="",
                    data=dict(self._entry.options),
                )

        if user_input is not None:
            defaults: dict[str, Any] = dict(user_input)
            defaults.setdefault(
                "thue_phan_tram",
                self._thue_sang_phan_tram(THUE_GTGT_MAC_DINH),
            )
            defaults.setdefault("ngay_ap_dung", date.today().isoformat())
        else:
            defaults = {
                "bac_text": "",
                "gia_td": "",
                "gia_cd": "",
                "thue_phan_tram": self._thue_sang_phan_tram(THUE_GTGT_MAC_DINH),
                "ngay_ap_dung": date.today().isoformat(),
            }

        schema = vol.Schema(self._build_chi_tiet_fields(kieu, defaults))
        return self.async_show_form(
            step_id="them_loai_gia_chi_tiet",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "ten_loai": ten,
                "kieu_label": KIEU_LABELS.get(kieu, kieu),
            },
        )

    async def async_step_cai_dat_khung_gio(
        self,
        user_input: dict[str, Any] | None = None,
    ):
        """Cài đặt khung giờ áp dụng (Chủ nhật toàn bộ thấp điểm)."""
        tariff_data = await self._ensure_tariff_data()

        if user_input is not None:
            gia_tri = bool(user_input.get("thap_diem_chu_nhat", True))
            new_data = cap_nhat_thap_diem_chu_nhat(tariff_data, gia_tri)
            await async_save_tariff_data(self.hass, new_data)
            return self.async_create_entry(
                title="",
                data=dict(self._entry.options),
            )

        default_val = bool(tariff_data.get("thap_diem_chu_nhat", True))
        schema = vol.Schema({
            vol.Required(
                "thap_diem_chu_nhat",
                default=default_val,
            ): selector.BooleanSelector(),
        })
        return self.async_show_form(
            step_id="cai_dat_khung_gio",
            data_schema=schema,
        )
