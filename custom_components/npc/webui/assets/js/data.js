// Data Management Module
const VNFormat = {
    number(value, minDecimals = 0, maxDecimals = minDecimals) {
        const num = Number(value);
        if (!Number.isFinite(num)) return '0';
        const normalized = Math.abs(num) < 1e-12 ? 0 : num;
        const formatted = new Intl.NumberFormat('vi-VN', {
            minimumFractionDigits: minDecimals,
            maximumFractionDigits: maxDecimals
        }).format(normalized);
        if (formatted.startsWith('-')) {
            const zero = new Intl.NumberFormat('vi-VN', {
                minimumFractionDigits: minDecimals,
                maximumFractionDigits: maxDecimals
            }).format(0);
            if (formatted === `-${zero}`) return zero;
        }
        return formatted;
    },
    kwh(value, decimals = 1) {
        return this.number(value, decimals, decimals);
    },
    vnd(value) {
        const num = Number(value);
        if (!Number.isFinite(num)) return '0';
        const rounded = Math.round(num);
        return new Intl.NumberFormat('vi-VN', {
            maximumFractionDigits: 0
        }).format(Object.is(rounded, -0) ? 0 : rounded);
    },
    signed(value, decimals = 1) {
        const num = Number(value);
        if (!Number.isFinite(num)) {
            return this.number(0, decimals, decimals);
        }
        const formatted = this.number(num, decimals, decimals);
        const zero = this.number(0, decimals, decimals);
        if (formatted === zero || formatted === `-${zero}`) {
            return zero;
        }
        return num > 0 ? `+${formatted}` : formatted;
    }
};
if (typeof window !== 'undefined') {
    window.VNFormat = VNFormat;
}

class DataManager {
    constructor() {
        this.monthlyData = null;
        this.dailyData = null;
        this.currentPeriodData = null;
        this.currentAccount = null;
        this.currentYear = new Date().getFullYear();
        this.serverBillingCycles = {};
        this.userBillingOverrides = {};
        // Cấu hình chu kỳ thanh toán theo tài khoản
        this.billingCycles = {
            // Default: đầu tháng đến cuối tháng
            default: { startDay: 1, type: 'calendar' },
            // Ví dụ các chu kỳ khác (có thể cấu hình qua UI):
            'PE0500123456': { startDay: 15, type: 'cycle' }, // Từ ngày 15 hàng tháng
            'PE0600789012': { startDay: 20, type: 'cycle' }, // Từ ngày 20 hàng tháng
            'PE0700345678': { startDay: 10, type: 'cycle' }, // Từ ngày 10 hàng tháng
        };

        // Load saved billing cycle overrides từ localStorage
        this.loadBillingCycles();
    }

    // Load danh sách accounts từ options.json
    async loadAccounts() {
        try {
            const baseUrl = this.getBaseUrl();
            const response = await fetch(baseUrl + '/api/npc/options');

            if (!response.ok) {
                throw new Error('Không thể tải danh sách tài khoản từ API');
            }

            const options = await response.json();
            const accounts = JSON.parse(options.accounts_json);
            if (Array.isArray(accounts)) {
                accounts.forEach(acc => {
                    if (!acc || !acc.userevn) return;
                    const ndk = parseInt(acc.ngaydauky, 10);
                    if (!Number.isNaN(ndk) && ndk >= 1 && ndk <= 31) {
                        this.serverBillingCycles[acc.userevn] = {
                            startDay: ndk,
                            type: ndk === 1 ? 'calendar' : 'cycle'
                        };
                    }
                });
            }
            return accounts;
        } catch (error) {
            console.error('Lỗi tải danh sách tài khoản:', error);
            throw error;
        }
    }

    // Load dữ liệu cho một tài khoản cụ thể
    async loadDataForAccount(account) {
        try {
            const baseUrl = this.getBaseUrl();
            const override = this.userBillingOverrides[account];
            const qs = override && override.startDay
                ? `?ngaydauky=${encodeURIComponent(override.startDay)}`
                : '';
            const encodedAccount = encodeURIComponent(account);

            // Load monthly, daily, and current-period data in parallel
            const [monthlyResponse, dailyResponse, currentPeriodResponse] = await Promise.all([
                fetch(`${baseUrl}/api/npc/monthly/${encodedAccount}${qs}`),
                fetch(`${baseUrl}/api/npc/daily/${encodedAccount}${qs}`),
                fetch(`${baseUrl}/api/npc/current-period/${encodedAccount}${qs}`)
                    .then(res => {
                        if (res && res.ok) return res;
                        console.warn(`⚠️ Không thể tải current-period cho ${account} (HTTP ${res?.status}), dùng fallback từ monthly.`);
                        return null;
                    })
                    .catch(cpError => {
                        console.warn(`⚠️ Lỗi tải current-period cho ${account}, dùng fallback từ monthly:`, cpError);
                        return null;
                    })
            ]);

            if (!monthlyResponse.ok) {
                throw new Error(`Không thể tải dữ liệu hóa đơn cho ${account} (HTTP ${monthlyResponse.status})`);
            }
            if (!dailyResponse.ok) {
                throw new Error(`Không thể tải dữ liệu tiêu thụ cho ${account} (HTTP ${dailyResponse.status})`);
            }

            const [monthlyJson, dailyJson, currentPeriodJson] = await Promise.all([
                monthlyResponse.json(),
                dailyResponse.json(),
                currentPeriodResponse
                    ? currentPeriodResponse.json().catch(cpError => {
                        console.warn(`⚠️ Lỗi đọc JSON current-period cho ${account}, dùng fallback từ monthly:`, cpError);
                        return null;
                    })
                    : Promise.resolve(null)
            ]);

            this.monthlyData = monthlyJson;
            console.log('📊 Monthly data loaded:', this.monthlyData);

            this.dailyData = dailyJson;
            console.log('📅 Daily data loaded:', this.dailyData?.length, 'records');

            // Fallback to monthlyData.current_period if current-period endpoint fails
            this.currentPeriodData = currentPeriodJson || this.monthlyData?.current_period || null;

            const serverStartDay = parseInt(
                this.monthlyData?.tariff_info?.ngaydauky ?? this.currentPeriodData?.ngaydauky,
                10
            );
            if (!Number.isNaN(serverStartDay) && serverStartDay >= 1 && serverStartDay <= 31) {
                this.serverBillingCycles[account] = {
                    startDay: serverStartDay,
                    type: serverStartDay === 1 ? 'calendar' : 'cycle'
                };
            }

            this.currentAccount = account;
            this.processData();
            console.log('✅ Data processed. Monthly:', this.monthlyData?.SanLuong?.length, 'months, Daily:', this.dailyData?.length, 'days');

            return {
                monthlyData: this.monthlyData,
                dailyData: this.dailyData,
                currentPeriodData: this.currentPeriodData
            };
        } catch (error) {
            console.error('Lỗi tải dữ liệu:', error);
            throw error;
        }
    }

    // Xử lý và chuẩn hóa dữ liệu
    processData() {
        // Xử lý daily data
        if (this.dailyData && Array.isArray(this.dailyData)) {
            this.dailyData.forEach(day => {
                if (day["Điện tiêu thụ (kWh)"] !== "Không có dữ liệu") {
                    const value = day["Điện tiêu thụ (kWh)"];
                    if (typeof value === 'string') {
                        day["Điện tiêu thụ (kWh)"] = parseFloat(value.replace(',', '.')) || 0;
                    } else {
                        day["Điện tiêu thụ (kWh)"] = parseFloat(value) || 0;
                    }
                } else {
                    day["Điện tiêu thụ (kWh)"] = 0;
                }
            });

            // Sắp xếp dữ liệu theo thứ tự thời gian
            this.dailyData.sort((a, b) => {
                const da = this.parseVNDate(a.Ngày);
                const db = this.parseVNDate(b.Ngày);
                return (da ? da.getTime() : 0) - (db ? db.getTime() : 0);
            });
        } else {
            this.dailyData = [];
        }

        // Sắp xếp monthly data
        if (this.monthlyData && this.monthlyData.SanLuong && Array.isArray(this.monthlyData.SanLuong)) {
            this.monthlyData.SanLuong.sort((a, b) => a.Tháng - b.Tháng);
        } else if (this.monthlyData) {
            this.monthlyData.SanLuong = [];
        }
        
        if (this.monthlyData && this.monthlyData.TienDien && Array.isArray(this.monthlyData.TienDien)) {
            this.monthlyData.TienDien.sort((a, b) => a.Tháng - b.Tháng);
        } else if (this.monthlyData) {
            this.monthlyData.TienDien = [];
        }
        
        // Đảm bảo monthlyData có structure đúng
        if (!this.monthlyData) {
            this.monthlyData = { SanLuong: [], TienDien: [] };
        }
    }    // Lấy dữ liệu theo tháng (hỗ trợ chu kỳ thanh toán)
    getDataByMonth(monthYear) {
        const billingCycle = this.getBillingCycle();

        if (billingCycle.type === 'calendar') {
            // Chu kỳ theo tháng dương lịch (cũ)
            return this.dailyData.filter(day =>
                day.Ngày && day.Ngày.slice(3, 10) === monthYear
            );
        } else if (billingCycle.type === 'cycle' && billingCycle.startDay === 1) {
            // Chu kỳ được cấu hình thủ công từ ngày 1 - xử lý như tháng dương lịch
            return this.dailyData.filter(day =>
                day.Ngày && day.Ngày.slice(3, 10) === monthYear
            );
        } else {
            // Chu kỳ thanh toán tùy chỉnh
            return this.getDataByBillingPeriod(monthYear, billingCycle.startDay);
        }
    }    // Lấy cấu hình chu kỳ thanh toán cho tài khoản hiện tại
    getBillingCycle() {
        const cycle =
            this.userBillingOverrides[this.currentAccount] ||
            this.serverBillingCycles[this.currentAccount] ||
            this.billingCycles[this.currentAccount] ||
            this.billingCycles.default;
        console.log('🔍 getBillingCycle:', { currentAccount: this.currentAccount, cycle });
        return cycle;
    }

    // Tính ngày đầu kỳ, cuối kỳ theo logic đúng từ NPC
    tinhngaydauky(ngaydauky, today = null) {
        if (today === null) {
            today = new Date();
        }

        const day = today.getDate();
        const month = today.getMonth(); // 0-based (0 = January)
        const year = today.getFullYear();

        let start;

        if (ngaydauky === 1) {
            // Chu kỳ theo tháng dương lịch
            start = new Date(year, month, 1);
        } else {
            // Chu kỳ tùy chỉnh
            if (day < ngaydauky) {
                // Nếu ngày hiện tại < ngày đầu kỳ, lấy tháng trước
                if (month === 0) {
                    // Tháng 1, lùi về tháng 12 năm trước
                    start = new Date(year - 1, 11, ngaydauky);
                } else {
                    start = new Date(year, month - 1, ngaydauky);
                }
            } else {
                // Nếu ngày hiện tại >= ngày đầu kỳ, lấy tháng hiện tại
                start = new Date(year, month, ngaydauky);
            }
        }

        const end = new Date(today);

        // Tính ngày kết thúc kỳ (kẹp ngày theo số ngày cuối tháng, tránh JS tự trượt sang tháng sau)
        let next_month = start.getMonth() + 1;
        let next_year = start.getFullYear();

        if (next_month > 11) {
            next_month = 0;
            next_year += 1;
        }

        const lastDayNextMonth = new Date(next_year, next_month + 1, 0).getDate();
        const next_start = new Date(next_year, next_month, Math.min(ngaydauky, lastDayNextMonth));

        const end_ky = new Date(next_start.getTime() - 24 * 60 * 60 * 1000); // Trừ 1 ngày
        const prev_end_ky = new Date(start.getTime() - 24 * 60 * 60 * 1000); // Trừ 1 ngày

        return {
            start: start,
            end: end,
            end_ky: end_ky,
            prev_end_ky: prev_end_ky
        };
    }    // Lấy dữ liệu theo chu kỳ thanh toán (từ ngày X tháng này đến ngày X-1 tháng sau)
    getDataByBillingPeriod(monthYear, startDay) {
        const [month, year] = monthYear.split('-').map(Number);

        // monthYear là tháng kết thúc kỳ (tháng hóa đơn); kẹp ngày theo tháng để tránh trượt ngày 29–31
        const prevYear = month === 1 ? year - 1 : year;
        const prevMonthIdx = month === 1 ? 11 : month - 2;
        const prevMonthLastDay = new Date(prevYear, prevMonthIdx + 1, 0).getDate();
        const startDate = new Date(prevYear, prevMonthIdx, Math.min(startDay, prevMonthLastDay));

        const endMonthLastDay = new Date(year, month, 0).getDate();
        const nextStart = new Date(year, month - 1, Math.min(startDay, endMonthLastDay));
        const endDate = new Date(nextStart.getFullYear(), nextStart.getMonth(), nextStart.getDate() - 1);

        const periods = {
            start: startDate,
            end_ky: endDate
        };
        const filteredData = this.dailyData.filter(day => {
            if (!day.Ngày) return false;

            // Chuyển đổi format ngày từ dd-mm-yyyy sang Date object (local midnight)
            const dayDate = this.parseVNDate(day.Ngày);
            if (!dayDate) return false;

            // Normalize dates to avoid time comparison issues
            const dayDateNormalized = new Date(dayDate.getFullYear(), dayDate.getMonth(), dayDate.getDate());
            const startDateNormalized = new Date(periods.start.getFullYear(), periods.start.getMonth(), periods.start.getDate());
            const endDateNormalized = new Date(periods.end_ky.getFullYear(), periods.end_ky.getMonth(), periods.end_ky.getDate());

            // Kiểm tra xem ngày có nằm trong chu kỳ không
            const isInPeriod = dayDateNormalized >= startDateNormalized && dayDateNormalized <= endDateNormalized;

            return isInPeriod;
        });
        return filteredData;
    }

    // Lấy dữ liệu trong khoảng thời gian
    getDataByDateRange(startDate, endDate) {
        const startNorm = startDate instanceof Date
            ? new Date(startDate.getFullYear(), startDate.getMonth(), startDate.getDate())
            : this.parseVNDate(startDate);
        const endNorm = endDate instanceof Date
            ? new Date(endDate.getFullYear(), endDate.getMonth(), endDate.getDate())
            : this.parseVNDate(endDate);
        if (!startNorm || !endNorm) return [];

        return this.dailyData.filter(day => {
            const dayDate = this.parseVNDate(day.Ngày);
            if (!dayDate) return false;
            return dayDate >= startNorm && dayDate <= endNorm && day["Điện tiêu thụ (kWh)"] > 0;
        });
    }

    normalizeYearValue(value) {
        const year = parseInt(value, 10);
        return Number.isNaN(year) ? null : year;
    }

    buildBillingPeriodRange(month, year, billingCycle) {
        if (billingCycle.type === 'calendar' || (billingCycle.type === 'cycle' && billingCycle.startDay === 1)) {
            const start = new Date(year, month - 1, 1);
            const end = new Date(year, month, 0);
            return { start, end };
        }

        const start = new Date(year, month - 2, billingCycle.startDay);
        const end = new Date(year, month - 1, billingCycle.startDay - 1);

        return { start, end };
    }

    buildPeriodSummaryForMonth(aggregatedMonthlyData, month, year) {
        const billingCycle = this.getBillingCycle();
        const entry = aggregatedMonthlyData.SanLuong.find(item =>
            this.normalizeYearValue(item.Năm) === year && parseInt(item.Tháng, 10) === month
        );
        if (!entry) {
            return null;
        }

        const costEntry = aggregatedMonthlyData.TienDien.find(item =>
            this.normalizeYearValue(item.Năm) === year && parseInt(item.Tháng, 10) === month
        );
        const consumption = typeof entry["Điện tiêu thụ (KWh)"] === 'number'
            ? entry["Điện tiêu thụ (KWh)"]
            : parseFloat(entry["Điện tiêu thụ (KWh)"]) || 0;
        const cost = costEntry
            ? (typeof costEntry["Tiền Điện"] === 'number'
                ? costEntry["Tiền Điện"]
                : parseFloat(costEntry["Tiền Điện"]) || 0)
            : 0;
        const periodRange = this.buildBillingPeriodRange(month, year, billingCycle);

        return {
            month,
            year,
            consumption,
            cost,
            days: null,
            isCurrentPeriod: false,
            period: {
                start: periodRange.start,
                end: periodRange.end
            },
            details: {
                subtotal: null,
                tax: null
            }
        };
    }

    getMonthlyAggregation(filterYear = null) {
        const targetYear = this.normalizeYearValue(filterYear);
        const monthlyData = this.monthlyData || { SanLuong: [], TienDien: [] };
        const monthlyMap = new Map();
        const dailyCostMap = new Map();

        // Aggregate from daily data first (covers all years)
        if (this.dailyData && Array.isArray(this.dailyData)) {
            this.dailyData.forEach(day => {
                if (!day.Ngày) return;
                const dayDate = this.parseVNDate(day.Ngày);
                if (!dayDate) return;

                const year = dayDate.getFullYear();
                if (targetYear !== null && year !== targetYear) return;

                const month = dayDate.getMonth() + 1;
                const key = `${year}-${month}`;
                const value = typeof day["Điện tiêu thụ (kWh)"] === 'number'
                    ? day["Điện tiêu thụ (kWh)"]
                    : parseFloat(day["Điện tiêu thụ (kWh)"]) || 0;

                const entry = monthlyMap.get(key) || {
                    Tháng: month,
                    Năm: year,
                    consumption: 0
                };

                entry.consumption += value;
                monthlyMap.set(key, entry);

                const dayCost = Number(day["Tiền điện (VND)"]) || 0;
                dailyCostMap.set(key, (dailyCostMap.get(key) || 0) + dayCost);
            });
        }

        // Add monthly data if daily data missing for that month
        if (monthlyData.SanLuong && Array.isArray(monthlyData.SanLuong)) {
            monthlyData.SanLuong.forEach(item => {
                const year = this.normalizeYearValue(item.Năm);
                if (year === null) return;
                if (targetYear !== null && year !== targetYear) return;

                const month = parseInt(item.Tháng, 10);
                const key = `${year}-${month}`;
                if (!monthlyMap.has(key)) {
                    const consumption = typeof item["Điện tiêu thụ (KWh)"] === 'number'
                        ? item["Điện tiêu thụ (KWh)"]
                        : parseFloat(item["Điện tiêu thụ (KWh)"]) || 0;

                    monthlyMap.set(key, {
                        Tháng: month,
                        Năm: year,
                        consumption
                    });
                }
            });
        }

        const costMap = new Map();
        if (monthlyData.TienDien && Array.isArray(monthlyData.TienDien)) {
            monthlyData.TienDien.forEach(item => {
                const year = this.normalizeYearValue(item.Năm);
                if (year === null) return;
                if (targetYear !== null && year !== targetYear) return;

                const month = parseInt(item.Tháng, 10);
                const key = `${year}-${month}`;
                const cost = typeof item["Tiền Điện"] === 'number'
                    ? item["Tiền Điện"]
                    : parseFloat(item["Tiền Điện"]) || 0;
                costMap.set(key, cost);
            });
        }

        const sortedEntries = Array.from(monthlyMap.values()).sort((a, b) => {
            if (a.Năm !== b.Năm) {
                return a.Năm - b.Năm;
            }
            return a.Tháng - b.Tháng;
        });

        const SanLuong = [];
        const TienDien = [];
        const currentPeriod = this.calculateCurrentPeriod();

        sortedEntries.forEach(entry => {
            const key = `${entry.Năm}-${entry.Tháng}`;
            let monthlyCost = 0;
            if (costMap.has(key) && costMap.get(key) > 0) {
                monthlyCost = costMap.get(key);
            } else if (
                currentPeriod &&
                currentPeriod.year === entry.Năm &&
                currentPeriod.month === entry.Tháng
            ) {
                monthlyCost = currentPeriod.cost;
            } else {
                monthlyCost = dailyCostMap.get(key) || 0;
            }

            SanLuong.push({
                Tháng: entry.Tháng,
                Năm: entry.Năm,
                "Điện tiêu thụ (KWh)": entry.consumption
            });

            TienDien.push({
                Tháng: entry.Tháng,
                Năm: entry.Năm,
                "Tiền Điện": monthlyCost
            });
        });

        return { SanLuong, TienDien };
    }

    // Tính toán thống kê tổng quan (bao gồm kỳ hiện tại)
    calculateSummary(filterYear = null) {
        // Đảm bảo monthlyData có structure đúng
        if (!this.monthlyData) {
            this.monthlyData = { SanLuong: [], TienDien: [] };
        }
        if (!this.monthlyData.TienDien) {
            this.monthlyData.TienDien = [];
        }
        if (!this.monthlyData.SanLuong) {
            this.monthlyData.SanLuong = [];
        }
        
        // Đảm bảo dailyData là array
        if (!this.dailyData || !Array.isArray(this.dailyData)) {
            this.dailyData = [];
        }

        const aggregatedMonthlyData = this.getMonthlyAggregation(filterYear);
        let filteredTienDien = aggregatedMonthlyData.TienDien;
        let filteredSanLuong = aggregatedMonthlyData.SanLuong;
        let filteredDailyData = this.dailyData;

        const targetYear = this.normalizeYearValue(filterYear);

        if (targetYear !== null) {
            filteredDailyData = this.dailyData.filter(day => {
                if (!day.Ngày) return false;
                const year = parseInt(day.Ngày.split('-')[2]);
                return year === targetYear;
            });
        }
        
        // Tổng tiền điện
        const totalCost = filteredTienDien.reduce((sum, item) => {
            const value = item["Tiền Điện"] || 0;
            return sum + (typeof value === 'number' ? value : parseFloat(value) || 0);
        }, 0);

        // Trung bình hàng tháng
        const monthCount = filteredSanLuong.length;
        const avgMonthlyCost = monthCount > 0
            ? totalCost / monthCount
            : 0;

        // Tổng và trung bình tiêu thụ hàng tháng
        const totalMonthlyConsumption = filteredSanLuong.reduce((sum, item) => {
            const value = item["Điện tiêu thụ (KWh)"] || 0;
            return sum + (typeof value === 'number' ? value : parseFloat(value) || 0);
        }, 0);
        const avgMonthlyConsumption = monthCount > 0
            ? totalMonthlyConsumption / monthCount
            : 0;

        // Trung bình hàng ngày
        const validDailyData = filteredDailyData.filter(day => {
            const value = day["Điện tiêu thụ (kWh)"];
            return value && (typeof value === 'number' ? value > 0 : parseFloat(value) > 0);
        });
        const totalDailyConsumption = validDailyData.reduce((sum, day) => {
            const value = day["Điện tiêu thụ (kWh)"];
            return sum + (typeof value === 'number' ? value : parseFloat(value) || 0);
        }, 0);
        const avgDailyConsumption = validDailyData.length > 0
            ? totalDailyConsumption / validDailyData.length 
            : 0;

        // Tính toán kỳ hiện tại (chỉ khi đang xem năm hiện tại hoặc tất cả)
        const currentYear = new Date().getFullYear();
        const includeCurrentPeriod = targetYear === null || targetYear === currentYear;
        let currentPeriod = null;
        if (includeCurrentPeriod) {
            currentPeriod = this.calculateCurrentPeriod();
        }

        return {
            totalCost,
            avgMonthlyCost,
            avgMonthlyConsumption,
            avgDailyConsumption,
            totalMonthlyConsumption,
            currentPeriod // Thêm dữ liệu kỳ hiện tại
        };
    }    // Thiết lập chu kỳ thanh toán cho tài khoản
    setBillingCycle(account, startDay, type = 'cycle') {
        const parsedDay = parseInt(startDay, 10);
        const normalizedDay = (!Number.isNaN(parsedDay) && parsedDay >= 1 && parsedDay <= 31) ? parsedDay : 1;
        const cycle = { startDay: normalizedDay, type };
        console.log('🔧 setBillingCycle called:', { account, startDay: normalizedDay, type });
        this.userBillingOverrides[account] = cycle;
        this.billingCycles[account] = cycle;
        console.log('🔧 Billing overrides after set:', this.userBillingOverrides);
        // Lưu vào localStorage
        this.saveBillingCycles();
    }

    // Load billing cycles từ localStorage (tách riêng override của user để không ghi đè ngaydauky từ HA server)
    loadBillingCycles() {
        try {
            const saved = localStorage.getItem('evn_billing_cycles');
            if (saved) {
                const savedCycles = JSON.parse(saved);
                if (savedCycles && typeof savedCycles === 'object') {
                    const ignoredKeys = new Set(['default', 'PE0500123456', 'PE0600789012', 'PE0700345678']);
                    const overrides = {};
                    Object.keys(savedCycles).forEach(key => {
                        if (ignoredKeys.has(key)) return;
                        const entry = savedCycles[key];
                        const startDay = parseInt(entry?.startDay, 10);
                        if (!Number.isNaN(startDay) && startDay >= 1 && startDay <= 31) {
                            overrides[key] = {
                                startDay,
                                type: entry.type || (startDay === 1 ? 'calendar' : 'cycle')
                            };
                        }
                    });
                    this.userBillingOverrides = overrides;
                    this.billingCycles = { ...this.billingCycles, ...overrides };
                    console.log('Loaded billing cycle overrides from localStorage:', this.userBillingOverrides);
                }
            }
        } catch (error) {
            console.error('Lỗi load billing cycles từ localStorage:', error);
        }
    }

    // Save billing cycles vào localStorage
    saveBillingCycles() {
        try {
            localStorage.setItem('evn_billing_cycles', JSON.stringify(this.userBillingOverrides));
            console.log('Saved billing cycle overrides to localStorage:', this.userBillingOverrides);
        } catch (error) {
            console.error('Lỗi save billing cycles to localStorage:', error);
        }
    }    // Lấy thông tin chu kỳ thanh toán hiện tại
    getCurrentBillingInfo() {
        const cycle = this.getBillingCycle();
        if (cycle.type === 'calendar') {
            return {
                mode: 'calendar',
                type: 'Tháng dương lịch',
                description: 'Đầu tháng – cuối tháng'
            };
        } else if (cycle.type === 'cycle' && cycle.startDay === 1) {
            return {
                mode: 'cycle',
                type: 'Chu kỳ',
                description: 'Từ ngày 1 hàng tháng',
                startDay: cycle.startDay
            };
        } else {
            return {
                mode: 'cycle',
                type: 'Chu kỳ',
                description: `Từ ngày ${cycle.startDay} hàng tháng`,
                startDay: cycle.startDay
            };
        }
    }

    // Lấy base URL cho Ingress hoặc Static Path
    getBaseUrl() {
        const ingressMatch = window.location.pathname.match(/\/api\/hassio_ingress\/[^\/]+/);
        if (ingressMatch) return ingressMatch[0];

        const staticMatch = window.location.pathname.match(/\/npc-monitor/);
        if (staticMatch) return ''; // When served via static path, APIs should be relative to root

        return '';
    }    // Lấy các tháng duy nhất từ dữ liệu (hỗ trợ chu kỳ thanh toán)
    getUniqueMonths(filterYear = null) {
        const billingCycle = this.getBillingCycle();
        console.log('📅 getUniqueMonths - billing cycle:', billingCycle);
        console.log('📅 getUniqueMonths - filter year:', filterYear);

        // Đảm bảo dailyData là array
        if (!this.dailyData || !Array.isArray(this.dailyData) || this.dailyData.length === 0) {
            console.warn('⚠️ getUniqueMonths: No daily data available');
            // Nếu không có daily data, thử lấy từ monthly data
            if (this.monthlyData && this.monthlyData.SanLuong && this.monthlyData.SanLuong.length > 0) {
                let months = this.monthlyData.SanLuong.map(item => {
                    const month = item.Tháng.toString().padStart(2, '0');
                    const year = this.normalizeYearValue(item.Năm) || new Date().getFullYear();
                    return `${month}-${year}`;
                });
                
                // Lọc theo năm nếu có
                const targetYear = this.normalizeYearValue(filterYear);
                if (targetYear !== null) {
                    months = months.filter(m => m.endsWith(`-${targetYear}`));
                }
                
                return months.sort((a, b) => {
                    const [m1, y1] = a.split('-');
                    const [m2, y2] = b.split('-');
                    return new Date(y2, m2 - 1) - new Date(y1, m1 - 1);
                });
            }
            return [];
        }

        // Lọc dailyData theo năm nếu có
        let filteredDailyData = this.dailyData;
        const targetYear = this.normalizeYearValue(filterYear);
        if (targetYear !== null) {
            filteredDailyData = this.dailyData.filter(day => {
                if (!day.Ngày) return false;
                const year = parseInt(day.Ngày.split('-')[2]);
                return year === targetYear;
            });
        }

        if (billingCycle.type === 'calendar') {
            // Chu kỳ theo tháng dương lịch (cũ)
            const uniqueMonths = [...new Set(filteredDailyData.map(day => day.Ngày?.slice(3, 10)).filter(Boolean))];
            const result = uniqueMonths.sort((a, b) => {
                const da = this.parseVNDate('01-' + a);
                const db = this.parseVNDate('01-' + b);
                return (db ? db.getTime() : 0) - (da ? da.getTime() : 0);
            });
            console.log('📅 Calendar type result:', result);
            return result;
        } else if (billingCycle.type === 'cycle' && billingCycle.startDay === 1) {
            // Chu kỳ được cấu hình thủ công từ ngày 1 - xử lý như tháng dương lịch nhưng với "Kỳ này"
            const uniqueMonths = [...new Set(filteredDailyData.map(day => day.Ngày?.slice(3, 10)).filter(Boolean))];
            const sortedMonths = uniqueMonths.sort((a, b) => {
                const da = this.parseVNDate('01-' + a);
                const db = this.parseVNDate('01-' + b);
                return (db ? db.getTime() : 0) - (da ? da.getTime() : 0);
            });

            // Thay tháng hiện tại thành "Kỳ này" nếu có và không lọc theo năm
            if (!filterYear) {
                const currentDate = new Date();
                const currentMonthYear = `${(currentDate.getMonth() + 1).toString().padStart(2, '0')}-${currentDate.getFullYear()}`;
                const currentIndex = sortedMonths.indexOf(currentMonthYear);

                console.log('📅 Manual day 1 cycle - current month:', currentMonthYear, 'found at index:', currentIndex);

                if (currentIndex !== -1) {
                    // Thay thế tháng hiện tại bằng "Kỳ này"
                    sortedMonths[currentIndex] = currentMonthYear; // Giữ nguyên format để logic khác hoạt động
                }
            }

            console.log('📅 Manual day 1 cycle result:', sortedMonths);
            return sortedMonths;
        } else {
            // Chu kỳ thanh toán tùy chỉnh - tạo danh sách kỳ thanh toán
            const result = this.generateBillingPeriods(billingCycle.startDay, filteredDailyData);
            console.log('📅 Custom billing cycle result:', result);
            return result;
        }
    }// Tạo danh sách các kỳ thanh toán từ dữ liệu có sẵn
    generateBillingPeriods(startDay, filteredDailyData = null) {
        // Sử dụng filteredDailyData nếu có, nếu không thì dùng this.dailyData
        const dataToUse = filteredDailyData || this.dailyData;
        
        // Đảm bảo dailyData là array
        if (!dataToUse || !Array.isArray(dataToUse) || dataToUse.length === 0) {
            console.warn('⚠️ generateBillingPeriods: No daily data available');
            return [];
        }
        
        // Lấy ngày đầu tiên và cuối cùng từ dữ liệu
        const dates = dataToUse
            .map(day => this.parseVNDate(day.Ngày))
            .filter(Boolean)
            .sort((a, b) => a - b);

        if (dates.length === 0) return [];

        const firstDate = dates[0];
        const lastDate = dates[dates.length - 1];
        const today = new Date();

        const periods = [];

        // Bắt đầu từ ngày hiện tại và đi ngược về quá khứ
        let currentDate = new Date(today);
        let iterationCount = 0;

        while (currentDate >= firstDate && iterationCount < 24) {
            iterationCount++;

            // Tính chu kỳ thanh toán cho ngày hiện tại
            const periods_info = this.tinhngaydauky(startDay, currentDate);

            // Kiểm tra xem có phải kỳ hiện tại không (kỳ chứa ngày hôm nay)
            const isCurrentPeriod = today >= periods_info.start && today <= periods_info.end_ky;

            // Xử lý kỳ nếu:
            // 1. Có dữ liệu trong kỳ, HOẶC  
            // 2. Là kỳ hiện tại (luôn hiển thị kỳ hiện tại dù chưa có đủ dữ liệu)
            const shouldIncludePeriod = periods_info.start <= lastDate || isCurrentPeriod;

            if (shouldIncludePeriod) {                // Kiểm tra xem chu kỳ này có dữ liệu không
                const hasDataInPeriod = dataToUse.some(day => {
                    const dayDate = this.parseVNDate(day.Ngày);
                    return dayDate && dayDate >= periods_info.start && dayDate <= periods_info.end_ky;
                });

                // Thêm kỳ nếu có dữ liệu HOẶC là kỳ hiện tại
                if (hasDataInPeriod || isCurrentPeriod) {                    // Logic hiển thị tháng theo chuẩn EVN:
                    // Kỳ thanh toán được đặt tên theo tháng kết thúc (tháng hóa đơn)
                    // VD: Kỳ 10/6 → 9/7 = "Kỳ tháng 7" vì hóa đơn phát hành tháng 7
                    let displayMonth, displayYear;

                    if (isCurrentPeriod && startDay === 1) {
                        // Kỳ hiện tại và bắt đầu từ ngày 1: luôn dùng tháng hiện tại
                        displayMonth = today.getMonth() + 1;
                        displayYear = today.getFullYear();
                    } else if (startDay === 1) {
                        // Chu kỳ theo tháng dương lịch (không phải kỳ hiện tại): dùng tháng bắt đầu
                        displayMonth = periods_info.start.getMonth() + 1;
                        displayYear = periods_info.start.getFullYear();
                    } else {
                        // Chu kỳ tùy chỉnh: dùng tháng kết thúc (tháng hóa đơn)
                        displayMonth = periods_info.end_ky.getMonth() + 1;
                        displayYear = periods_info.end_ky.getFullYear();
                    }

                    const periodLabel = `${displayMonth.toString().padStart(2, '0')}-${displayYear}`;

                    if (!periods.includes(periodLabel)) {
                        periods.push(periodLabel);
                    }
                }
            }

            // Lùi về tháng trước (đặt ngày 1 để tránh trượt 31/03 -> 03/03 bỏ sót tháng 2)
            currentDate = new Date(currentDate.getFullYear(), currentDate.getMonth() - 1, 1);
        }

        // Đã sắp xếp từ mới nhất đến cũ nhất rồi
        return periods;
    }

    // Tính trend cho summary cards theo chu kỳ thanh toán
    calculateTrendData(recentMonths, allAvailableMonths = null) {
        const billingCycle = this.getBillingCycle();
        const currentPeriod = this.calculateCurrentPeriod();
        const cpMonthYear = currentPeriod && currentPeriod.month && currentPeriod.year
            ? `${String(currentPeriod.month).padStart(2, '0')}-${currentPeriod.year}`
            : null;
        const sourceMonths = Array.isArray(allAvailableMonths) && allAvailableMonths.length > 0
            ? allAvailableMonths
            : recentMonths;

        return recentMonths.map((monthYear, index) => {
            const monthNum = monthYear.split('-')[0];
            const isCurrentPeriod = cpMonthYear !== null && monthYear === cpMonthYear;
            // Lấy dữ liệu theo chu kỳ thanh toán thay vì tháng dương lịch
            let monthDataArr;
            if (billingCycle.type === 'calendar') {
                // Theo tháng dương lịch
                monthDataArr = this.dailyData.filter(d =>
                    d.Ngày && d.Ngày.slice(3, 10) === monthYear && d["Điện tiêu thụ (kWh)"] > 0
                );
            } else if (billingCycle.type === 'cycle' && billingCycle.startDay === 1) {
                // Chu kỳ được cấu hình thủ công từ ngày 1 - xử lý như tháng dương lịch
                monthDataArr = this.dailyData.filter(d =>
                    d.Ngày && d.Ngày.slice(3, 10) === monthYear && d["Điện tiêu thụ (kWh)"] > 0
                );
            } else {
                // Theo chu kỳ thanh toán
                monthDataArr = this.getDataByBillingPeriod(monthYear, billingCycle.startDay)
                    .filter(d => d["Điện tiêu thụ (kWh)"] > 0);
            } let min = 0, max = 0, avg = 0, minDay = '', maxDay = '';
            let trend = 'flat', trendValue = 0, trendPercent = 0, badge = '';
            let sparkline = '';
            let totalConsumption = 0, monthlyCost = 0;
            let hasPrevComparison = false;

            if (monthDataArr.length > 0) {
                const values = monthDataArr.map(d => d["Điện tiêu thụ (kWh)"]);
                min = Math.min(...values);
                max = Math.max(...values);
                avg = values.reduce((a, b) => a + b, 0) / values.length;
                totalConsumption = values.reduce((a, b) => a + b, 0);
                minDay = monthDataArr.find(d => d["Điện tiêu thụ (kWh)"] === min)?.Ngày || '';
                maxDay = monthDataArr.find(d => d["Điện tiêu thụ (kWh)"] === max)?.Ngày || '';

                // Tính trend so với chu kỳ trước
                const sourceIndex = sourceMonths.indexOf(monthYear);
                let prevMonth = null;
                if (sourceIndex >= 0 && sourceIndex < sourceMonths.length - 1) {
                    prevMonth = sourceMonths[sourceIndex + 1];
                } else if (sourceIndex === -1 && index < recentMonths.length - 1) {
                    prevMonth = recentMonths[index + 1];
                }

                if (prevMonth) {
                    let prevArr;

                    if (billingCycle.type === 'calendar') {
                        prevArr = this.dailyData.filter(d =>
                            d.Ngày && d.Ngày.slice(3, 10) === prevMonth && d["Điện tiêu thụ (kWh)"] > 0
                        );
                    } else if (billingCycle.type === 'cycle' && billingCycle.startDay === 1) {
                        // Chu kỳ được cấu hình thủ công từ ngày 1 - xử lý như tháng dương lịch
                        prevArr = this.dailyData.filter(d =>
                            d.Ngày && d.Ngày.slice(3, 10) === prevMonth && d["Điện tiêu thụ (kWh)"] > 0
                        );
                    } else {
                        prevArr = this.getDataByBillingPeriod(prevMonth, billingCycle.startDay)
                            .filter(d => d["Điện tiêu thụ (kWh)"] > 0);
                    }

                    const prevAvg = prevArr.length > 0 ?
                        prevArr.map(d => d["Điện tiêu thụ (kWh)"]).reduce((a, b) => a + b, 0) / prevArr.length : 0;

                    if (prevArr.length > 0 && prevAvg > 0) {
                        hasPrevComparison = true;
                        trendValue = avg - prevAvg;
                        trendPercent = (trendValue / prevAvg) * 100;

                        if (trendValue > 0.01) trend = 'up';
                        else if (trendValue < -0.01) trend = 'down';

                        // Badge nếu tăng/giảm mạnh
                        if (trendPercent > 20) badge = '<span class="trend-badge">Tăng mạnh</span>';
                        else if (trendPercent < -20) badge = '<span class="trend-badge">Giảm mạnh</span>';
                    }
                }

                // Tạo sparkline SVG
                const points = values.length > 1
                    ? values.map((v, i) =>
                        `${i * (60 / (values.length - 1))},${18 - (v - min) / (max - min + 0.01) * 16}`
                    ).join(' ')
                    : '0,10 60,10';
                sparkline = `<svg class='sparkline'><polyline fill='none' stroke='#e961ab' stroke-width='2' points='${points}'/></svg>`;
            }

            if (isCurrentPeriod) {
                totalConsumption = currentPeriod.consumption;
                monthlyCost = currentPeriod.cost;
            } else {
                // Tìm dữ liệu tiền điện từ monthlyData (theo cả Tháng và Năm)
                const [monthStr, yearStr] = monthYear.split('-');
                const targetYear = this.normalizeYearValue(yearStr);
                const monthlyDataItem = this.monthlyData?.TienDien?.find(item => {
                    const itemMonth = item.Tháng.toString().padStart(2, '0');
                    const itemYear = this.normalizeYearValue(item.Năm) || new Date().getFullYear();
                    const targetMonth = monthNum.toString().padStart(2, '0');
                    return itemMonth === targetMonth && itemYear === targetYear;
                });

                if (monthlyDataItem && Number(monthlyDataItem["Tiền Điện"]) > 0) {
                    monthlyCost = Math.round(Number(monthlyDataItem["Tiền Điện"]));
                } else {
                    monthlyCost = this.getServerCostForDays(monthDataArr);
                }
            }

            return {
                monthNum,
                monthYear,
                min,
                max,
                avg,
                minDay,
                maxDay,
                trend,
                trendValue,
                trendPercent,
                hasPrevComparison,
                badge,
                sparkline,
                dataCount: monthDataArr.length,
                isCurrentPeriod,
                totalConsumption, // Tổng sản lượng tháng
                monthlyCost // Tiền điện tháng
            };
        });
    }

    // Parse chuỗi ngày dd-mm-yyyy (hoặc YYYY-MM-DD) về local midnight để tránh lệch múi giờ UTC
    parseVNDate(str) {
        if (!str) return null;
        if (str instanceof Date) {
            return Number.isNaN(str.getTime())
                ? null
                : new Date(str.getFullYear(), str.getMonth(), str.getDate());
        }
        if (typeof str !== 'string') return null;

        const trimmed = str.trim();
        let year, month, day;
        if (/^\d{1,2}-\d{1,2}-\d{4}$/.test(trimmed)) {
            [day, month, year] = trimmed.split('-').map(Number);
        } else if (/^\d{4}-\d{1,2}-\d{1,2}$/.test(trimmed)) {
            [year, month, day] = trimmed.split('-').map(Number);
        } else {
            return null;
        }

        if (!year || !month || !day || month < 1 || month > 12 || day < 1 || day > 31) {
            return null;
        }
        const date = new Date(year, month - 1, day);
        if (
            Number.isNaN(date.getTime()) ||
            date.getFullYear() !== year ||
            date.getMonth() !== month - 1 ||
            date.getDate() !== day
        ) {
            return null;
        }
        return date;
    }

    // Cộng tiền điện trực tiếp từ dữ liệu server trả về (không tự nhân giá)
    getServerCostForDays(daysArr) {
        if (!Array.isArray(daysArr) || daysArr.length === 0) return 0;
        return daysArr.reduce((sum, d) => sum + (Number(d?.["Tiền điện (VND)"]) || 0), 0);
    }

    // Lấy dữ liệu kỳ hiện tại trực tiếp từ server
    calculateCurrentPeriod() {
        const cp = this.currentPeriodData || this.monthlyData?.current_period || null;
        if (!cp || !cp.has_data || !(Number(cp.tieu_thu_kwh) > 0)) {
            return null;
        }

        return {
            month: cp.thang,
            year: cp.nam,
            consumption: Number(cp.tieu_thu_kwh) || 0,
            cost: Number(cp.tien_dien) || 0,
            days: Number(cp.so_ngay) || 0,
            isCurrentPeriod: true,
            period: {
                start: this.parseVNDate(cp.tu_ngay),
                end: this.parseVNDate(cp.ket_thuc_ky || cp.den_ngay),
            },
            details: {
                subtotal: cp.tien_truoc_thue != null ? Number(cp.tien_truoc_thue) : null,
                tax: cp.thue != null ? Number(cp.thue) : null,
                taxLabel: cp.nhan_thue || 'Thuế GTGT',
                tariffName: cp.ten_loai_gia || '',
            },
        };
    }

    // Kiểm tra xem tháng có phải là kỳ hiện tại không
    isCurrentPeriodMonth(monthYear, index) {
        const billingCycle = this.getBillingCycle();
        const today = new Date();

        if (billingCycle.type === 'calendar') {
            // Tháng dương lịch: kiểm tra có phải tháng hiện tại không
            const currentMonthYear = `${(today.getMonth() + 1).toString().padStart(2, '0')}-${today.getFullYear()}`;
            return monthYear === currentMonthYear;
        } else if (billingCycle.type === 'cycle' && billingCycle.startDay === 1) {
            // Chu kỳ được cấu hình thủ công từ ngày 1: kiểm tra có phải tháng hiện tại không
            const currentMonthYear = `${(today.getMonth() + 1).toString().padStart(2, '0')}-${today.getFullYear()}`;
            return monthYear === currentMonthYear;
        } else {
            // Chu kỳ thanh toán tùy chỉnh: chỉ tháng đầu tiên là kỳ hiện tại
            return index === 0;
        }
    }

    // Lấy danh sách các năm có trong dữ liệu
    getAvailableYears() {
        const years = new Set();
        
        // Lấy từ monthly data
        if (this.monthlyData && this.monthlyData.SanLuong) {
            this.monthlyData.SanLuong.forEach(item => {
                if (item.Năm) {
                    const year = this.normalizeYearValue(item.Năm);
                    if (year !== null) {
                        years.add(year);
                    }
                }
            });
        }
        
        // Lấy từ daily data
        if (this.dailyData && Array.isArray(this.dailyData)) {
            this.dailyData.forEach(day => {
                if (day.Ngày) {
                    const year = parseInt(day.Ngày.split('-')[2]);
                    if (!isNaN(year)) {
                        years.add(year);
                    }
                }
            });
        }
        
        return Array.from(years).sort((a, b) => b - a);
    }

    // Lọc monthly data theo năm
    getFilteredMonthlyData(year) {
        return this.getMonthlyAggregation(year);
    }
}

// Export cho sử dụng global
window.DataManager = DataManager;
