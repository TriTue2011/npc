"""HTTP views for EVN integration."""

import functools
import json
import logging
import mimetypes
from datetime import datetime
from pathlib import Path

from aiohttp import web
from homeassistant.components.http import HomeAssistantView

from .const import (
    BIEU_GIA_MAC_DINH,
    CONF_CUSTOMER_ID,
    CONF_LOAI_GIA,
    CONF_NGAYDAUKY,
    CONF_SO_HO,
    DOMAIN,
    LOAI_GIA_MAC_DINH,
    SO_HO_MAC_DINH,
)

_LOGGER = logging.getLogger(__name__)


async def _run_sync(hass, func, *args, **kwargs):
    """Chạy hàm đồng bộ trong executor nếu hass hỗ trợ, ngược lại gọi trực tiếp."""
    if hass is not None and hasattr(hass, "async_add_executor_job"):
        return await hass.async_add_executor_job(functools.partial(func, *args, **kwargs))
    return func(*args, **kwargs)


def _lay_cau_hinh_cong_to(hass, account, ngaydauky_param=None):
    """Đọc (ngaydauky, loai_gia, so_ho, bang_loai_gia) của một công tơ từ HA."""
    domain_data = (hass.data.get(DOMAIN, {}) if hass is not None else {}) or {}
    tariff_data = domain_data.get("tariff_data") or {}
    bang_loai_gia = tariff_data.get("loai_gia") or BIEU_GIA_MAC_DINH

    ngaydauky = 1
    loai_gia = LOAI_GIA_MAC_DINH
    so_ho = SO_HO_MAC_DINH
    found = False

    if hass is not None and hasattr(hass, "config_entries"):
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_CUSTOMER_ID) == account:
                opts = entry.options or {}
                try:
                    ngaydauky = int(opts.get(CONF_NGAYDAUKY, entry.data.get(CONF_NGAYDAUKY, 1)))
                except (ValueError, TypeError):
                    ngaydauky = 1
                loai_gia = opts.get(CONF_LOAI_GIA, LOAI_GIA_MAC_DINH)
                try:
                    so_ho = max(1, int(opts.get(CONF_SO_HO, SO_HO_MAC_DINH)))
                except (ValueError, TypeError):
                    so_ho = SO_HO_MAC_DINH
                found = True
                break

    if not found:
        for val in domain_data.values():
            if isinstance(val, dict) and val.get("customer_id") == account:
                try:
                    ngaydauky = int(val.get("ngaydauky", 1))
                except (ValueError, TypeError):
                    ngaydauky = 1
                loai_gia = val.get("loai_gia", LOAI_GIA_MAC_DINH)
                try:
                    so_ho = max(1, int(val.get("so_ho", SO_HO_MAC_DINH)))
                except (ValueError, TypeError):
                    so_ho = SO_HO_MAC_DINH
                break

    if loai_gia not in bang_loai_gia:
        loai_gia = LOAI_GIA_MAC_DINH

    if ngaydauky_param is not None and str(ngaydauky_param).strip() != "":
        try:
            ndk_override = int(str(ngaydauky_param).strip())
            if 1 <= ndk_override <= 31:
                ngaydauky = ndk_override
        except (ValueError, TypeError):
            pass

    return max(1, min(31, int(ngaydauky))), loai_gia, max(1, int(so_ho)), bang_loai_gia


class EVNPingView(HomeAssistantView):
    """Simple ping endpoint to verify API is working."""

    url = "/api/npc/ping"
    name = "api:npc:ping"
    requires_auth = False

    def __init__(self, hass):
        """Initialize the view."""
        self.hass = hass

    async def get(self, request):
        """Handle GET request."""
        return web.json_response({
            "status": "ok",
            "message": "NPC API is running"
        })


class EVNStaticView(HomeAssistantView):
    """Serve static files from webui directory."""

    url = "/npc-monitor/{filename:.*}"
    name = "npc_monitor:static"
    requires_auth = False

    def __init__(self, webui_path: str, hass=None):
        """Initialize the static file server.
        
        Args:
            webui_path: Absolute path to the webui directory
            hass: Home Assistant instance for async operations
        """
        self.webui_path = Path(webui_path)
        self.hass = hass
        _LOGGER.info("EVNStaticView initialized with path: %s", self.webui_path)

    async def get(self, request, filename: str):
        """Serve a static file.
        
        Args:
            request: The HTTP request
            filename: Relative path to the file (e.g., "index.html" or "assets/js/main.js")
        """
        # Default to index.html if no filename or directory requested
        if not filename or filename.endswith('/'):
            filename = filename + 'index.html' if filename else 'index.html'

        # Construct full file path
        file_path = self.webui_path / filename
        
        # Security check: ensure the resolved path is within webui_path
        try:
            file_path = file_path.resolve()
            if not str(file_path).startswith(str(self.webui_path.resolve())):
                _LOGGER.warning("Attempted path traversal: %s", filename)
                return web.Response(status=403, text="Forbidden")
        except Exception as ex:
            _LOGGER.error("Error resolving path %s: %s", filename, str(ex))
            return web.Response(status=400, text="Bad Request")

        # Check if file exists
        if not file_path.is_file():
            _LOGGER.warning("File not found: %s", file_path)
            return web.Response(status=404, text="Not Found")

        # Determine content type
        content_type, _ = mimetypes.guess_type(str(file_path))
        if content_type is None:
            content_type = "application/octet-stream"
        
        # Prepare headers
        headers = {
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
        
        # Add charset for text/* and application/javascript
        if content_type.startswith("text/") or content_type == "application/javascript":
            headers["Content-Type"] = f"{content_type}; charset=utf-8"
        else:
            headers["Content-Type"] = content_type

        # Read file asynchronously
        try:
            hass = request.app["hass"]
            content = await hass.async_add_executor_job(
                lambda: file_path.read_bytes()
            )
            
            return web.Response(
                body=content,
                headers=headers
            )
        except Exception as ex:
            _LOGGER.error("Error reading file %s: %s", file_path, str(ex))
            return web.Response(status=500, text="Internal Server Error")


class EVNOptionsView(HomeAssistantView):
    """View to return available accounts."""

    url = "/api/npc/options"
    name = "api:npc:options"
    requires_auth = False

    def __init__(self, hass):
        """Initialize the view."""
        self.hass = hass

    async def get(self, request):
        """Get list of configured accounts."""
        try:
            hass = request.app["hass"]
            
            # Get all config entries for this domain
            entries = hass.config_entries.async_entries(DOMAIN)
            
            accounts = []
            for entry in entries:
                customer_id = entry.data.get(CONF_CUSTOMER_ID)
                if customer_id:
                    opts = entry.options or {}
                    try:
                        ngaydauky = max(
                            1,
                            min(31, int(opts.get(CONF_NGAYDAUKY, entry.data.get(CONF_NGAYDAUKY, 1)))),
                        )
                    except (ValueError, TypeError):
                        ngaydauky = 1
                    loai_gia = opts.get(CONF_LOAI_GIA, LOAI_GIA_MAC_DINH)
                    try:
                        so_ho = max(1, int(opts.get(CONF_SO_HO, SO_HO_MAC_DINH)))
                    except (ValueError, TypeError):
                        so_ho = SO_HO_MAC_DINH
                    accounts.append({
                        "userevn": customer_id,
                        "id": customer_id,
                        "name": f"EVN {customer_id}",
                        "customer_id": customer_id,
                        "ngaydauky": ngaydauky,
                        "loai_gia": loai_gia,
                        "so_ho": so_ho,
                    })
            
            _LOGGER.info("EVNOptionsView returning accounts: %s", accounts)
            
            # Return in format expected by WebUI
            return web.json_response({
                "accounts_json": json.dumps(accounts)
            })
        except Exception as ex:
            _LOGGER.error("Error in EVNOptionsView: %s", str(ex), exc_info=True)
            return web.json_response({"error": str(ex)}, status=500)


class EVNMonthlyDataView(HomeAssistantView):
    """View to return monthly data for an account."""

    url = "/api/npc/monthly/{account}"
    name = "api:npc:monthly"
    requires_auth = False

    def __init__(self, hass):
        """Initialize the view."""
        self.hass = hass

    async def get(self, request, account):
        """Get monthly data for account."""
        try:
            # Get data from database using utils
            from .utils import layhoadon_tatca, tinh_ky_hien_tai_cong_to

            hass = request.app.get("hass", self.hass)
            ngaydauky_param = request.query.get("ngaydauky") if hasattr(request, "query") else None
            ngaydauky, loai_gia, so_ho, bang_loai_gia = _lay_cau_hinh_cong_to(
                hass, account, ngaydauky_param
            )

            # Lấy hóa đơn TẤT CẢ các năm (không chốt năm hiện tại) để xem dữ liệu cũ
            bills = await _run_sync(hass, layhoadon_tatca, account)

            # Format data for webui
            # layhoadon_tatca trả tuple: (thang, nam, tien_dien, san_luong_kwh)
            # WebUI expects format: SanLuong and TienDien are arrays of objects with {Tháng, Năm, ...}
            monthly_data = {
                "SanLuong": [],
                "TienDien": []
            }

            for bill in bills:
                try:
                    thang = bill[0] if isinstance(bill, tuple) else bill.get("thang", 0)
                    nam = bill[1] if isinstance(bill, tuple) else bill.get("nam", 0)
                    tien_dien = bill[2] if isinstance(bill, tuple) else bill.get("tien_dien")
                    san_luong = bill[3] if isinstance(bill, tuple) else bill.get("san_luong_kwh", 0)

                    # Safely convert to int/float
                    try:
                        thang_int = int(thang) if thang is not None else 0
                    except (ValueError, TypeError):
                        thang_int = 0
                    try:
                        nam_int = int(nam) if nam is not None else 0
                    except (ValueError, TypeError):
                        nam_int = 0
                    try:
                        san_luong_float = float(san_luong) if san_luong is not None else 0
                    except (ValueError, TypeError):
                        san_luong_float = 0

                    # Chỉ ghi vào TienDien khi thực sự đã có hóa đơn EVN (> 0),
                    # tránh ghi "Tiền Điện": 0 giả cho tháng chưa ra hóa đơn.
                    tien_dien_float = None
                    if tien_dien is not None:
                        try:
                            val = float(tien_dien)
                            if val > 0:
                                tien_dien_float = val
                        except (ValueError, TypeError):
                            tien_dien_float = None

                    monthly_data["SanLuong"].append({
                        "Tháng": thang_int,
                        "Năm": nam_int,
                        "Điện tiêu thụ (KWh)": san_luong_float
                    })
                    if tien_dien_float is not None:
                        monthly_data["TienDien"].append({
                            "Tháng": thang_int,
                            "Năm": nam_int,
                            "Tiền Điện": tien_dien_float
                        })
                except Exception as bill_ex:
                    _LOGGER.warning("Error processing bill %s: %s", bill, str(bill_ex))
                    continue

            current_period = await _run_sync(
                hass,
                tinh_ky_hien_tai_cong_to,
                account,
                ngaydauky=ngaydauky,
                loai_gia=loai_gia,
                so_ho=so_ho,
                bang_loai_gia=bang_loai_gia,
            )
            loai_cfg = bang_loai_gia.get(loai_gia) or {}
            monthly_data["current_period"] = current_period
            monthly_data["tariff_info"] = {
                "loai_gia": loai_gia,
                "ten_loai_gia": loai_cfg.get("ten", ""),
                "so_ho": so_ho,
                "ngaydauky": ngaydauky,
            }

            _LOGGER.info("EVNMonthlyDataView returning data for %s: %d months", account, len(monthly_data["SanLuong"]))
            return web.json_response(monthly_data)
            
        except Exception as ex:
            _LOGGER.error("Error getting monthly data for %s: %s", account, str(ex), exc_info=True)
            return web.json_response(
                {"error": str(ex)},
                status=500
            )


class EVNCurrentPeriodView(HomeAssistantView):
    """View to return current billing period consumption and cost from server."""

    url = "/api/npc/current-period/{account}"
    name = "api:npc:current_period"
    requires_auth = False

    def __init__(self, hass):
        """Initialize the view."""
        self.hass = hass

    async def get(self, request, account):
        """Get current period data for account."""
        try:
            from .utils import tinh_ky_hien_tai_cong_to

            hass = request.app.get("hass", self.hass)
            ngaydauky_param = request.query.get("ngaydauky") if hasattr(request, "query") else None
            ngaydauky, loai_gia, so_ho, bang_loai_gia = _lay_cau_hinh_cong_to(
                hass, account, ngaydauky_param
            )

            data = await _run_sync(
                hass,
                tinh_ky_hien_tai_cong_to,
                account,
                ngaydauky=ngaydauky,
                loai_gia=loai_gia,
                so_ho=so_ho,
                bang_loai_gia=bang_loai_gia,
            )
            return web.json_response(data)
        except Exception as ex:
            _LOGGER.error("Error getting current period for %s: %s", account, str(ex), exc_info=True)
            return web.json_response(
                {"error": str(ex)},
                status=500
            )


class EVNDailyDataView(HomeAssistantView):
    """View to return daily data for an account."""

    url = "/api/npc/daily/{account}"
    name = "api:npc:daily"
    requires_auth = False

    def __init__(self, hass):
        """Initialize the view."""
        self.hass = hass

    async def get(self, request, account):
        """Get daily data for account."""
        try:
            # Get data from database using utils
            from .utils import laykhoangtieuthukynay, tinh_chi_phi_theo_ngay

            hass = request.app.get("hass", self.hass)
            ngaydauky_param = request.query.get("ngaydauky") if hasattr(request, "query") else None
            ngaydauky, loai_gia, so_ho, bang_loai_gia = _lay_cau_hinh_cong_to(
                hass, account, ngaydauky_param
            )

            # Lấy TOÀN BỘ lịch sử (không chốt 365 ngày) để xem được dữ liệu cũ.
            # Database chỉ có từ khi EVN bắt đầu ghi nên mốc 2020 là đủ rộng.
            today = datetime.now()
            start_date = datetime(2020, 1, 1)

            # laykhoangtieuthukynay expects format dd/mm/yyyy and converts to dd-mm-yyyy
            rows = await _run_sync(
                hass,
                laykhoangtieuthukynay,
                account,
                start_date.strftime("%d/%m/%Y"),
                today.strftime("%d/%m/%Y"),
            )

            formatted_data = await _run_sync(
                hass,
                tinh_chi_phi_theo_ngay,
                account,
                rows,
                ngaydauky=ngaydauky,
                loai_gia=loai_gia,
                so_ho=so_ho,
                bang_loai_gia=bang_loai_gia,
            )

            _LOGGER.info("EVNDailyDataView returning data for %s: %d days", account, len(formatted_data))
            return web.json_response(formatted_data)
            
        except Exception as ex:
            _LOGGER.error("Error getting daily data for %s: %s", account, str(ex), exc_info=True)
            return web.json_response(
                {"error": str(ex)},
                status=500
            )
