// Main Application Logic
class ElectricityApp {
    constructor() {
        this.dataManager = new DataManager();
        this.chartManager = new ChartManager();
        this.uiManager = new UIManager();
        window.chartManager = this.chartManager;

        this.pendingState = this.readSavedUIState();
        this.currentYear = new Date().getFullYear();
        this.activeFilterDays = null;
        this.currentDisplayData = [];
        this.loadRequestSeq = 0;

        this.init();
    }

    escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        }[ch]));
    }

    // Internal VNFormat helpers with Intl.NumberFormat('vi-VN') fallback
    formatNumber(value, minDecimals = 0, maxDecimals = minDecimals) {
        const num = Number(value);
        const safe = Number.isFinite(num) ? num : 0;
        if (window.VNFormat && typeof window.VNFormat.number === 'function') {
            return window.VNFormat.number(safe, minDecimals, maxDecimals);
        }
        return new Intl.NumberFormat('vi-VN', {
            minimumFractionDigits: minDecimals,
            maximumFractionDigits: maxDecimals
        }).format(safe);
    }

    formatKwh(value, decimals = 2) {
        const num = Number(value);
        const safe = Number.isFinite(num) ? num : 0;
        if (window.VNFormat && typeof window.VNFormat.kwh === 'function') {
            return window.VNFormat.kwh(safe, decimals);
        }
        return this.formatNumber(safe, decimals, decimals);
    }

    formatVnd(value) {
        const num = Number(value);
        const safe = Number.isFinite(num) ? num : 0;
        if (window.VNFormat && typeof window.VNFormat.vnd === 'function') {
            return window.VNFormat.vnd(safe);
        }
        return new Intl.NumberFormat('vi-VN', {
            maximumFractionDigits: 0
        }).format(Math.round(safe));
    }

    parseDateSafe(val) {
        if (this.dataManager && typeof this.dataManager.parseVNDate === 'function') {
            const parsed = this.dataManager.parseVNDate(val);
            if (parsed) return parsed;
        }
        if (this.uiManager && typeof this.uiManager.parseVNDateSafe === 'function') {
            return this.uiManager.parseVNDateSafe(val);
        }
        if (typeof val === 'string') {
            const dmy = val.trim().match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$/);
            if (dmy) return new Date(parseInt(dmy[3], 10), parseInt(dmy[2], 10) - 1, parseInt(dmy[1], 10));
            const ymd = val.trim().match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
            if (ymd) return new Date(parseInt(ymd[1], 10), parseInt(ymd[2], 10) - 1, parseInt(ymd[3], 10));
        }
        return null;
    }

    formatDateInputValue(date) {
        const y = date.getFullYear();
        const m = String(date.getMonth() + 1).padStart(2, '0');
        const d = String(date.getDate()).padStart(2, '0');
        return `${y}-${m}-${d}`;
    }

    clearActiveFilterButtons() {
        document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
        this.activeFilterDays = null;
    }

    selectOptionIfExists(selectEl, value) {
        if (!selectEl || !value) return false;
        const hasOption = Array.from(selectEl.options).some(opt => opt.value === value);
        if (hasOption) {
            selectEl.value = value;
            return true;
        }
        return false;
    }

    async init() {
        try {
            this.setupEventListeners();
            this.uiManager.showLoader(true);
            this.uiManager.hideStatusBanner();
            this.uiManager.initializeSearchResults();

            const accounts = await this.loadAccounts();
            if (!accounts || accounts.length === 0) {
                return;
            }

            if (this.pendingState) {
                const accountSelect = document.getElementById('accountSelect');
                if (this.pendingState.selectedAccount && accountSelect) {
                    const exists = accounts.some(acc => acc && acc.userevn === this.pendingState.selectedAccount);
                    if (exists) {
                        accountSelect.value = this.pendingState.selectedAccount;
                    }
                }

                if (
                    this.pendingState.selectedYear !== undefined &&
                    this.pendingState.selectedYear !== null &&
                    this.pendingState.selectedYear !== ''
                ) {
                    if (this.pendingState.selectedYear === 'all') {
                        this.currentYear = null;
                    } else {
                        const parsedYear = parseInt(this.pendingState.selectedYear, 10);
                        if (!Number.isNaN(parsedYear)) {
                            this.currentYear = parsedYear;
                        }
                    }
                }

                const startDate = document.getElementById('startDate');
                const endDate = document.getElementById('endDate');
                if (startDate && this.pendingState.startDate) {
                    startDate.value = this.pendingState.startDate;
                }
                if (endDate && this.pendingState.endDate) {
                    endDate.value = this.pendingState.endDate;
                }
            }

            await this.loadDataForAccount();
        } catch (error) {
            console.error('Lỗi khởi tạo ứng dụng:', error);
            this.uiManager.showStatusBanner(
                'Không thể khởi tạo ứng dụng. Vui lòng kiểm tra kết nối và thử lại.',
                { type: 'error', showRetry: true, onRetry: () => this.init() }
            );
            this.uiManager.showToast(
                'Không thể khởi tạo ứng dụng. Vui lòng kiểm tra kết nối và thử lại.',
                'error'
            );
        } finally {
            this.uiManager.showLoader(false);
        }
    }

    async loadAccounts() {
        try {
            const accounts = await this.dataManager.loadAccounts();
            if (!Array.isArray(accounts) || accounts.length === 0) {
                this.uiManager.clearData();
                this.chartManager.destroyCharts();
                this.uiManager.showStatusBanner(
                    'Chưa có công tơ nào được cấu hình trong tích hợp EVN VN.',
                    { type: 'info', showRetry: false }
                );
                return [];
            }
            this.uiManager.populateAccountSelect(accounts);
            return accounts;
        } catch (error) {
            console.error('Lỗi tải danh sách tài khoản:', error);
            this.uiManager.showStatusBanner(
                'Không thể tải danh sách công tơ. Vui lòng kiểm tra kết nối và thử lại.',
                { type: 'error', showRetry: true, onRetry: () => this.init() }
            );
            this.uiManager.showToast(
                'Không thể tải danh sách công tơ. Vui lòng kiểm tra kết nối và thử lại.',
                'error'
            );
            return [];
        }
    }

    async loadDataForAccount() {
        const requestSeq = (this.loadRequestSeq = (this.loadRequestSeq || 0) + 1);
        this.uiManager.showLoader(true);
        this.uiManager.hideStatusBanner();
        const accountSelect = document.getElementById('accountSelect');
        const account = accountSelect ? accountSelect.value : '';

        try {
            if (!account) {
                if (requestSeq !== this.loadRequestSeq) return;
                this.currentDisplayData = [];
                this.uiManager.clearData();
                this.chartManager.destroyCharts();
                this.updateBillingCycleDisplay();
                return;
            }

            await this.dataManager.loadDataForAccount(account);
            if (requestSeq !== this.loadRequestSeq) return;
            this.processAndDisplayData();
            this.uiManager.updateAccountAvatar(account);
        } catch (error) {
            if (requestSeq !== this.loadRequestSeq) return;
            console.error('Lỗi tải dữ liệu:', error);
            this.currentDisplayData = [];
            this.uiManager.clearData();
            this.chartManager.destroyCharts();
            this.uiManager.showStatusBanner(
                `Không thể tải dữ liệu cho công tơ ${account}. Vui lòng thử lại.`,
                { type: 'error', showRetry: true, onRetry: () => this.loadDataForAccount() }
            );
            this.uiManager.showToast(`Không thể tải dữ liệu cho công tơ ${account}.`, 'error');
        } finally {
            if (requestSeq === this.loadRequestSeq) {
                this.uiManager.showLoader(false);
            }
        }
    }

    processAndDisplayData() {
        // Lấy tất cả các năm có sẵn trong dữ liệu
        const availableYears = this.dataManager.getAvailableYears();
        if (this.currentYear !== null && availableYears.length > 0 && !availableYears.includes(this.currentYear)) {
            this.currentYear = availableYears[0];
        }
        this.uiManager.populateYearSelect(availableYears, this.currentYear);

        // Tính toán và hiển thị summary (đã lọc theo năm)
        const summary = this.dataManager.calculateSummary(this.currentYear);
        const cpMonthYear = summary.currentPeriod && summary.currentPeriod.month && summary.currentPeriod.year
            ? `${String(summary.currentPeriod.month).padStart(2, '0')}-${summary.currentPeriod.year}`
            : null;

        // Cập nhật dropdown tháng (đã lọc theo năm nếu có)
        const uniqueMonths = this.dataManager.getUniqueMonths(this.currentYear);
        const desiredMonth = this.pendingState?.selectedMonth || document.getElementById('monthSelect')?.value || null;
        this.uiManager.populateMonthSelect(uniqueMonths, desiredMonth, cpMonthYear);

        this.uiManager.updateSummaryNumbers(summary);

        // Cập nhật hiển thị billing cycle info
        const billingInfo = this.dataManager.getCurrentBillingInfo();
        this.uiManager.updateBillingCycleDisplay(billingInfo);

        // Tạo summary cards với trend (truyền toàn bộ uniqueMonths để xác định kỳ trước)
        const recentMonths = uniqueMonths.slice(0, 4);
        const trendData = this.dataManager.calculateTrendData(recentMonths, uniqueMonths);
        this.uiManager.renderSummaryContainer(trendData);

        // Tạo biểu đồ monthly (đã lọc theo năm)
        const filteredMonthlyData = this.dataManager.getFilteredMonthlyData(this.currentYear);
        this.chartManager.createMonthlyChart(
            filteredMonthlyData,
            summary.currentPeriod,
            (evt, elements) => this.handleMonthlyChartClick(evt, elements)
        );

        // Tạo biểu đồ daily ban đầu theo tháng đang chọn
        const monthSelect = document.getElementById('monthSelect');
        const initialMonth = (monthSelect && monthSelect.value) || uniqueMonths[0];
        if (initialMonth) {
            this.renderDailyChartWithData(this.dataManager.getDataByMonth(initialMonth));
        } else {
            this.renderDailyChartWithData([]);
        }

        // Reset trạng thái nút filter
        this.clearActiveFilterButtons();

        // Hiển thị 5 ngày gần đây trong card tìm kiếm
        const today = new Date();
        const fiveDaysAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 5);
        const recentDays = this.dataManager.getDataByDateRange(fiveDaysAgo, today);
        this.uiManager.displayRecentDays(recentDays);

        this.pendingState = null;
    }

    handleMonthlyChartClick(evt, elements) {
        if (!elements || elements.length === 0) return;

        const idx = elements[0].index;
        const monthLabel = this.chartManager.monthlyChart?.data?.labels?.[idx];
        if (!monthLabel) return;

        let targetMonth = null;

        if (monthLabel.includes('Kỳ này')) {
            const cp = typeof this.dataManager.calculateCurrentPeriod === 'function'
                ? this.dataManager.calculateCurrentPeriod()
                : null;
            if (cp && cp.month && cp.year) {
                targetMonth = `${String(cp.month).padStart(2, '0')}-${cp.year}`;
            } else {
                const uniqueMonths = this.dataManager.getUniqueMonths(this.currentYear);
                targetMonth = uniqueMonths[0] || null;
            }
        } else {
            const monthMatch = monthLabel.match(/Tháng\s*(\d{1,2})(?:-(\d{4}))?/);
            if (monthMatch) {
                const monthNum = monthMatch[1].padStart(2, '0');
                if (monthMatch[2]) {
                    targetMonth = `${monthNum}-${monthMatch[2]}`;
                } else if (this.currentYear !== null) {
                    targetMonth = `${monthNum}-${this.currentYear}`;
                } else {
                    const allMonths = this.dataManager.getUniqueMonths(null);
                    targetMonth = allMonths.find(m => m.startsWith(`${monthNum}-`)) || null;
                }
            }
        }

        if (!targetMonth) {
            console.error('Không tìm thấy tháng tương ứng cho:', monthLabel);
            return;
        }

        const monthSelect = document.getElementById('monthSelect');
        this.selectOptionIfExists(monthSelect, targetMonth);
        this.clearActiveFilterButtons();

        const filteredDailyData = this.dataManager.getDataByMonth(targetMonth);
        this.renderDailyChartWithData(filteredDailyData);

        document.getElementById('dailyChart')?.scrollIntoView({
            behavior: 'smooth',
            block: 'center'
        });
    }

    setupEventListeners() {
        // Account select change
        const accountSelect = document.getElementById('accountSelect');
        if (accountSelect) {
            accountSelect.addEventListener('change', () => {
                this.loadDataForAccount();
                this.saveUIState();
            });
        }

        // Month select change
        const monthSelect = document.getElementById('monthSelect');
        if (monthSelect) {
            monthSelect.addEventListener('change', (e) => {
                this.clearActiveFilterButtons();
                const filteredDailyData = this.dataManager.getDataByMonth(e.target.value);
                this.renderDailyChartWithData(filteredDailyData);
                this.saveUIState();
            });
        }

        // Year select change
        const yearSelect = document.getElementById('yearSelect');
        if (yearSelect) {
            yearSelect.addEventListener('change', (e) => {
                const selectedYear = e.target.value;
                this.currentYear = selectedYear === 'all' ? null : parseInt(selectedYear, 10);
                this.processAndDisplayData();
                this.saveUIState();
            });
        }

        // Search functionality
        const searchBtn = document.getElementById('searchBtn');
        if (searchBtn) {
            searchBtn.addEventListener('click', () => this.handleSearch());
        }

        // Billing cycle configuration
        const billingCycleBtn = document.getElementById('billingCycleBtn');
        if (billingCycleBtn) {
            billingCycleBtn.addEventListener('click', () => this.showBillingCycleConfig());
        }

        // Date inputs
        const startDate = document.getElementById('startDate');
        const endDate = document.getElementById('endDate');
        if (startDate && endDate) {
            const today = new Date();
            const fiveDaysAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 5);

            if (!endDate.value) {
                endDate.value = this.formatDateInputValue(today);
            }
            if (!startDate.value) {
                startDate.value = this.formatDateInputValue(fiveDaysAgo);
            }

            startDate.addEventListener('change', () => this.saveUIState());
            endDate.addEventListener('change', () => this.saveUIState());
        }

        // Filter buttons
        document.querySelectorAll('.filter-btn').forEach(btn => {
            btn.addEventListener('click', () => this.handleFilterClick(btn));
        });

        // Detail table toggle
        const toggleDetailTable = document.getElementById('toggleDetailTable');
        if (toggleDetailTable) {
            toggleDetailTable.addEventListener('click', () => this.toggleDetailTable());
        }

        // Modal event listeners
        this.setupModalEventListeners();

        // Summary month cards click & keyboard handling
        this.setupSummaryCardsClickHandler();
    }

    handleSearch() {
        const searchBtn = document.getElementById('searchBtn');
        const startDateInput = document.getElementById('startDate');
        const endDateInput = document.getElementById('endDate');

        if (searchBtn) {
            searchBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Đang xử lý...';
            searchBtn.disabled = true;
        }

        const resetBtn = () => {
            if (searchBtn) {
                searchBtn.innerHTML = '<i class="fas fa-search"></i> Tìm kiếm';
                searchBtn.disabled = false;
            }
        };

        const startDate = this.parseDateSafe(startDateInput?.value);
        const endDate = this.parseDateSafe(endDateInput?.value);

        if (!startDate || !endDate || Number.isNaN(startDate.getTime()) || Number.isNaN(endDate.getTime())) {
            this.uiManager.showToast('Vui lòng chọn ngày bắt đầu và ngày kết thúc hợp lệ!', 'error');
            resetBtn();
            return;
        }

        if (startDate > endDate) {
            this.uiManager.showToast('Ngày bắt đầu không thể lớn hơn ngày kết thúc!', 'error');
            resetBtn();
            return;
        }

        const filteredData = this.dataManager.getDataByDateRange(startDate, endDate);

        if (filteredData.length === 0) {
            this.uiManager.showToast('Không có dữ liệu trong khoảng thời gian đã chọn', 'error');
            resetBtn();
            return;
        }

        const totalConsumptionInRange = filteredData.reduce(
            (sum, day) => sum + (Number(day["Điện tiêu thụ (kWh)"]) || 0),
            0
        );

        this.clearActiveFilterButtons();
        this.renderDailyChartWithData(filteredData);

        if (searchBtn) {
            this.openDetailModal(true);
            this.renderDetailTable(filteredData);
        }

        this.uiManager.showToast(
            `Đã tìm thấy ${filteredData.length} ngày với tổng tiêu thụ ${this.formatKwh(totalConsumptionInRange, 2)} kWh`,
            'success'
        );

        const today = new Date();
        const fiveDaysAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 5);
        const recentDays = this.dataManager.getDataByDateRange(fiveDaysAgo, today);
        this.uiManager.displayRecentDays(recentDays);

        resetBtn();
    }

    handleFilterClick(btn) {
        if (!this.dataManager.dailyData || this.dataManager.dailyData.length === 0) {
            this.uiManager.showToast('Chưa có dữ liệu tiêu thụ để lọc.', 'error');
            return;
        }

        const days = parseInt(btn.dataset.range, 10);
        const sorted = [...this.dataManager.dailyData].sort((a, b) => {
            const dateA = this.parseDateSafe(a.Ngày);
            const dateB = this.parseDateSafe(b.Ngày);
            return (dateB ? dateB.getTime() : 0) - (dateA ? dateA.getTime() : 0);
        });
        const filtered = sorted
            .filter(d => (Number(d["Điện tiêu thụ (kWh)"]) || 0) > 0)
            .slice(0, days)
            .reverse();

        document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.activeFilterDays = days;

        this.renderDailyChartWithData(filtered);
        this.renderDetailTable(filtered);
    }

    toggleDetailTable() {
        this.openDetailModal(false);
    }

    openDetailModal(fromSearch = true) {
        const modal = document.getElementById('detailModal');
        if (!modal) {
            console.error('Modal element not found');
            return;
        }

        const modalTitle = modal.querySelector('.modal-title');
        if (modalTitle) {
            if (fromSearch) {
                const startDateVal = document.getElementById('startDate')?.value;
                const endDateVal = document.getElementById('endDate')?.value;
                const startDate = this.parseDateSafe(startDateVal);
                const endDate = this.parseDateSafe(endDateVal);
                if (startDate && endDate) {
                    const formattedStart = startDate.toLocaleDateString('vi-VN', {
                        day: '2-digit',
                        month: '2-digit',
                        year: 'numeric'
                    });
                    const formattedEnd = endDate.toLocaleDateString('vi-VN', {
                        day: '2-digit',
                        month: '2-digit',
                        year: 'numeric'
                    });
                    modalTitle.innerHTML = `Chi Tiết Tiêu Thụ Điện (${formattedStart} - ${formattedEnd})`;
                } else {
                    modalTitle.innerHTML = 'Chi Tiết Tiêu Thụ Điện';
                }
            } else {
                modalTitle.innerHTML = 'Chi Tiết Tiêu Thụ Điện';
            }
        }

        modal.classList.add('show');
        document.body.style.overflow = 'hidden';

        const currentData = this.getCurrentDisplayData();
        this.renderDetailTable(currentData);
    }

    closeDetailModal() {
        const modal = document.getElementById('detailModal');
        if (!modal) {
            console.error('Modal element not found');
            return;
        }

        modal.classList.remove('show');
        document.body.style.overflow = '';
    }

    renderDailyChartWithData(data) {
        const list = Array.isArray(data) ? data : [];
        this.currentDisplayData = list;
        this.chartManager.createDailyChart(list);
    }

    getCurrentDisplayData() {
        if (this.currentDisplayData && this.currentDisplayData.length > 0) {
            return this.currentDisplayData;
        }

        const selectedMonth = document.getElementById('monthSelect')?.value;
        if (!selectedMonth || !this.dataManager) {
            return [];
        }
        return this.dataManager.getDataByMonth(selectedMonth);
    }

    renderDetailTable(data) {
        const tbody = document.querySelector('#detailTable tbody');
        const statsContainer = document.getElementById('tableStats');
        if (!tbody) return;

        tbody.innerHTML = '';
        if (statsContainer) statsContainer.innerHTML = '';

        if (!data || data.length === 0) {
            tbody.innerHTML = '<tr><td colspan="4" class="text-center text-gray-400">Không có dữ liệu</td></tr>';
            if (statsContainer) {
                statsContainer.innerHTML = '<div class="text-center text-gray-400">Không có dữ liệu để thống kê</div>';
            }
            return;
        }

        // Lọc dữ liệu chỉ hiển thị ngày có tiêu thụ > 0
        const validData = data.filter(d => (Number(d["Điện tiêu thụ (kWh)"]) || 0) > 0);
        if (validData.length === 0) {
            tbody.innerHTML = '<tr><td colspan="4" class="text-center text-gray-400">Không có dữ liệu tiêu thụ</td></tr>';
            if (statsContainer) {
                statsContainer.innerHTML = '<div class="text-center text-gray-400">Không có dữ liệu tiêu thụ để thống kê</div>';
            }
            return;
        }

        // Sắp xếp dữ liệu theo thứ tự thời gian tăng dần
        const sortedData = [...validData].sort((a, b) => {
            const dateA = this.parseDateSafe(a.Ngày);
            const dateB = this.parseDateSafe(b.Ngày);
            return (dateA ? dateA.getTime() : 0) - (dateB ? dateB.getTime() : 0);
        });

        // Highlight max/min và đọc trực tiếp tiền điện từ server
        const vals = sortedData.map(d => Number(d["Điện tiêu thụ (kWh)"]) || 0);
        const max = Math.max(...vals);
        const min = Math.min(...vals);
        const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
        const totalKwh = vals.reduce((a, b) => a + b, 0);

        const dataWithCosts = sortedData.map(day => {
            const kwh = Number(day["Điện tiêu thụ (kWh)"]) || 0;
            const dailyCost = Number(day["Tiền điện (VND)"]) || 0;
            const avgTierPrice = day["Đơn giá TB (VND/kWh)"] != null
                ? Number(day["Đơn giá TB (VND/kWh)"])
                : (kwh > 0 ? dailyCost / kwh : 0);

            return {
                date: day.Ngày,
                kwh,
                dailyCost,
                avgTierPrice,
                isMax: kwh === max,
                isMin: kwh === min
            };
        });

        const totalCost = dataWithCosts.reduce((sum, d) => sum + d.dailyCost, 0);

        // Hiển thị dữ liệu trong bảng (escape dữ liệu API chống XSS)
        dataWithCosts.forEach(dayData => {
            const { date, kwh, dailyCost, avgTierPrice, isMax, isMin } = dayData;

            const tr = document.createElement('tr');
            const tdDate = document.createElement('td');
            tdDate.className = 'px-2 py-1';
            tdDate.textContent = date || '-';

            const tdKwh = document.createElement('td');
            tdKwh.className = `px-2 py-1 ${isMax ? 'highlight-max' : ''} ${isMin ? 'highlight-min' : ''}`.trim();
            tdKwh.textContent = this.formatKwh(kwh, 2);

            const tdCost = document.createElement('td');
            tdCost.className = 'px-2 py-1';
            tdCost.textContent = `${this.formatVnd(dailyCost)} VND`;

            const tdPrice = document.createElement('td');
            tdPrice.className = 'px-2 py-1';
            tdPrice.textContent = `${this.formatVnd(avgTierPrice)} VND/kWh`;

            tr.appendChild(tdDate);
            tr.appendChild(tdKwh);
            tr.appendChild(tdCost);
            tr.appendChild(tdPrice);
            tbody.appendChild(tr);
        });

        // Hiển thị thống kê ở phần cố định
        if (statsContainer) {
            const maxData = dataWithCosts.find(d => d.kwh === max);
            const minData = dataWithCosts.find(d => d.kwh === min);
            const maxDateSafe = maxData ? this.escapeHtml(maxData.date) : '-';
            const minDateSafe = minData ? this.escapeHtml(minData.date) : '-';

            statsContainer.innerHTML = `
                <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <div class="bg-blue-900 bg-opacity-50 p-3 rounded-lg">
                        <h4 class="font-bold text-blue-300 mb-2 flex items-center">
                            <i class="fas fa-chart-bar mr-2"></i>Tổng quan
                        </h4>
                        <div class="space-y-1 text-xs">
                            <div><strong>Tổng:</strong> ${this.formatKwh(totalKwh, 2)} kWh</div>
                            <div><strong>TB tiêu thụ:</strong> ${this.formatKwh(avg, 2)} kWh/ngày</div>
                            <div><strong>Tiền:</strong> ${this.formatVnd(totalCost)} VND</div>
                            <div><strong>TB tiền điện:</strong> ${this.formatVnd(totalCost / dataWithCosts.length)} VND/ngày</div>
                            <div><strong>Số ngày:</strong> ${dataWithCosts.length} ngày</div>
                        </div>
                    </div>

                    <div class="bg-green-900 bg-opacity-50 p-3 rounded-lg">
                        <h4 class="font-bold text-green-300 mb-2 flex items-center">
                            <i class="fas fa-arrow-up mr-2"></i>Cao nhất
                        </h4>
                        <div class="space-y-1 text-xs">
                            <div><strong>Ngày:</strong> ${maxDateSafe}</div>
                            <div><strong>Tiêu thụ:</strong> <span class="highlight-max">${this.formatKwh(max, 2)} kWh</span></div>
                            <div><strong>Tiền:</strong> ${maxData ? this.formatVnd(maxData.dailyCost) + ' VND' : '-'}</div>
                            <div><strong>Giá:</strong> ${maxData ? this.formatVnd(maxData.avgTierPrice) + ' VND/kWh' : '-'}</div>
                        </div>
                    </div>

                    <div class="bg-red-900 bg-opacity-50 p-3 rounded-lg">
                        <h4 class="font-bold text-red-300 mb-2 flex items-center">
                            <i class="fas fa-arrow-down mr-2"></i>Thấp nhất
                        </h4>
                        <div class="space-y-1 text-xs">
                            <div><strong>Ngày:</strong> ${minDateSafe}</div>
                            <div><strong>Tiêu thụ:</strong> <span class="highlight-min">${this.formatKwh(min, 2)} kWh</span></div>
                            <div><strong>Tiền:</strong> ${minData ? this.formatVnd(minData.dailyCost) + ' VND' : '-'}</div>
                            <div><strong>Giá:</strong> ${minData ? this.formatVnd(minData.avgTierPrice) + ' VND/kWh' : '-'}</div>
                        </div>
                    </div>
                </div>
            `;
        }
    }

    showBillingCycleConfig() {
        if (!this.dataManager.currentAccount) {
            this.uiManager.showToast('Vui lòng chọn tài khoản trước khi cấu hình chu kỳ thanh toán.', 'error');
            return;
        }

        const currentCycle = this.dataManager.getCurrentBillingInfo();

        this.uiManager.showBillingCycleConfig(currentCycle, async (newCycle) => {
            const account = this.dataManager.currentAccount;
            this.dataManager.setBillingCycle(
                account,
                newCycle.startDay,
                newCycle.type
            );

            const requestSeq = (this.loadRequestSeq = (this.loadRequestSeq || 0) + 1);
            this.uiManager.showLoader(true);
            try {
                await this.dataManager.loadDataForAccount(account);
                if (requestSeq !== this.loadRequestSeq || this.dataManager.currentAccount !== account) {
                    return;
                }
                this.processAndDisplayData();
                this.uiManager.showToast(`Đã cập nhật chu kỳ thanh toán cho tài khoản ${account}`, 'success');
            } catch (error) {
                if (requestSeq !== this.loadRequestSeq) return;
                console.error('Lỗi tải lại dữ liệu sau khi đổi chu kỳ:', error);
                this.uiManager.showToast(`Đã lưu chu kỳ nhưng không thể tải lại dữ liệu: ${error.message}`, 'error');
            } finally {
                if (requestSeq === this.loadRequestSeq) {
                    this.uiManager.showLoader(false);
                }
            }
        });
    }

    // Cập nhật hiển thị thông tin chu kỳ thanh toán
    updateBillingCycleDisplay() {
        const billingInfo = this.dataManager.currentAccount
            ? this.dataManager.getCurrentBillingInfo()
            : null;
        this.uiManager.updateBillingCycleDisplay(billingInfo);
    }

    // Setup event listeners cho summary month cards (click & keyboard)
    setupSummaryCardsClickHandler() {
        const summaryContainer = document.getElementById('summaryContainer');
        if (!summaryContainer) return;

        summaryContainer.addEventListener('click', (e) => {
            const summaryCard = e.target.closest('.summary-month-card');
            if (summaryCard) {
                this.handleSummaryCardClick(summaryCard);
            }
        });

        summaryContainer.addEventListener('keydown', (e) => {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            const summaryCard = e.target.closest('.summary-month-card');
            if (summaryCard) {
                e.preventDefault();
                this.handleSummaryCardClick(summaryCard);
            }
        });
    }

    // Xử lý click/activate vào summary month card
    handleSummaryCardClick(card) {
        let targetMonth = card.dataset?.monthYear || '';
        if (!targetMonth) {
            const cardIndex = (card.id || '').replace('summary-month-', '');
            const uniqueMonths = this.dataManager.getUniqueMonths(this.currentYear);
            targetMonth = uniqueMonths[parseInt(cardIndex, 10)] || '';
        }

        if (!targetMonth) {
            console.error('Không tìm thấy tháng cho thẻ:', card.id);
            return;
        }

        const monthSelect = document.getElementById('monthSelect');
        this.selectOptionIfExists(monthSelect, targetMonth);
        this.clearActiveFilterButtons();

        const filteredDailyData = this.dataManager.getDataByMonth(targetMonth);
        this.renderDailyChartWithData(filteredDailyData);

        document.getElementById('dailyChart')?.scrollIntoView({
            behavior: 'smooth',
            block: 'center'
        });
    }

    setupModalEventListeners() {
        const modal = document.getElementById('detailModal');
        const closeBtn = document.getElementById('modalCloseBtn');

        if (!modal) {
            console.error('Modal element not found in setupModalEventListeners');
            return;
        }

        if (closeBtn) {
            closeBtn.addEventListener('click', () => {
                this.closeDetailModal();
            });
        }

        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                this.closeDetailModal();
            }
        });

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && modal.classList.contains('show')) {
                this.closeDetailModal();
            }
        });
    }

    // Save current UI state to localStorage
    saveUIState() {
        const accountSelect = document.getElementById('accountSelect');
        const monthSelect = document.getElementById('monthSelect');
        const yearSelect = document.getElementById('yearSelect');
        const startDate = document.getElementById('startDate');
        const endDate = document.getElementById('endDate');

        const state = {
            selectedAccount: accountSelect?.value || '',
            selectedMonth: monthSelect?.value || '',
            selectedYear: yearSelect?.value || 'all',
            startDate: startDate?.value || '',
            endDate: endDate?.value || ''
        };

        try {
            localStorage.setItem('uiState', JSON.stringify(state));
        } catch (e) {
            console.warn('Could not save UI state:', e);
        }
    }

    // Read and safely parse saved UI state from localStorage
    readSavedUIState() {
        try {
            const savedState = localStorage.getItem('uiState');
            if (!savedState) return null;
            const parsed = JSON.parse(savedState);
            return parsed && typeof parsed === 'object' ? parsed : null;
        } catch (error) {
            console.error('Error reading UI state:', error);
            return null;
        }
    }

    // Restore UI state from localStorage (kept for compatibility)
    restoreUIState() {
        const state = this.readSavedUIState();
        if (!state) return;

        const accountSelect = document.getElementById('accountSelect');
        if (accountSelect && state.selectedAccount) {
            this.selectOptionIfExists(accountSelect, state.selectedAccount);
        }

        const yearSelect = document.getElementById('yearSelect');
        if (yearSelect && state.selectedYear) {
            yearSelect.value = state.selectedYear;
            this.currentYear = state.selectedYear === 'all' ? null : parseInt(state.selectedYear, 10);
        }

        const monthSelect = document.getElementById('monthSelect');
        if (monthSelect && state.selectedMonth) {
            this.selectOptionIfExists(monthSelect, state.selectedMonth);
        }

        const startDate = document.getElementById('startDate');
        const endDate = document.getElementById('endDate');
        if (startDate && state.startDate) {
            startDate.value = state.startDate;
        }
        if (endDate && state.endDate) {
            endDate.value = state.endDate;
        }
    }
}

// Khởi tạo ứng dụng khi DOM ready
document.addEventListener('DOMContentLoaded', () => {
    window.app = new ElectricityApp();
});

// Export cho global access
window.ElectricityApp = ElectricityApp;
