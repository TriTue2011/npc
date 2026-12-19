// Detect if running inside Home Assistant frontend (global, as early as possible)

// UI Management Module
class UIManager {
    constructor() {
        this.setupEventListeners();
        this.setupAnimations();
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

    formatSigned(value, decimals = 1) {
        const num = Number(value);
        const safe = Number.isFinite(num) ? num : 0;
        if (window.VNFormat && typeof window.VNFormat.signed === 'function') {
            return window.VNFormat.signed(safe, decimals);
        }
        const prefix = safe > 0 ? '+' : '';
        return `${prefix}${this.formatNumber(safe, decimals, decimals)}`;
    }

    // Parse dd-mm-yyyy or yyyy-mm-dd to local midnight (never use new Date('YYYY-MM-DD'))
    parseVNDateSafe(str) {
        if (!str) return null;
        if (str instanceof Date) {
            return Number.isNaN(str.getTime())
                ? null
                : new Date(str.getFullYear(), str.getMonth(), str.getDate());
        }
        if (typeof str !== 'string') return null;

        const trimmed = str.trim();
        let year;
        let month;
        let day;

        const dmyMatch = trimmed.match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$/);
        const ymdMatch = trimmed.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);

        if (dmyMatch) {
            day = parseInt(dmyMatch[1], 10);
            month = parseInt(dmyMatch[2], 10);
            year = parseInt(dmyMatch[3], 10);
        } else if (ymdMatch) {
            year = parseInt(ymdMatch[1], 10);
            month = parseInt(ymdMatch[2], 10);
            day = parseInt(ymdMatch[3], 10);
        } else {
            return null;
        }

        if (month < 1 || month > 12 || day < 1 || day > 31) return null;
        const dt = new Date(year, month - 1, day);
        if (
            Number.isNaN(dt.getTime()) ||
            dt.getFullYear() !== year ||
            dt.getMonth() !== month - 1 ||
            dt.getDate() !== day
        ) {
            return null;
        }
        return dt;
    }

    // Setup các event listeners
    setupEventListeners() {
        // Ripple effect for all buttons
        document.addEventListener('click', (e) => {
            if (e.target.classList.contains('btn')) {
                this.createRippleEffect(e);
            }
        });

        // Theme selector
        const themeSelector = document.getElementById('themeSelect');
        if (themeSelector) {
            themeSelector.addEventListener('change', (e) => this.changeTheme(e.target.value));
            // Load saved theme
            this.loadSavedTheme();
        }
    }

    // Tạo ripple effect
    createRippleEffect(e) {
        const btn = e.target;
        const circle = document.createElement('span');
        circle.className = 'ripple';

        const rect = btn.getBoundingClientRect();
        circle.style.left = (e.clientX - rect.left) + 'px';
        circle.style.top = (e.clientY - rect.top) + 'px';
        circle.style.width = circle.style.height = Math.max(rect.width, rect.height) + 'px';

        btn.appendChild(circle);
        setTimeout(() => circle.remove(), 600);
    }

    // Change theme function
    changeTheme(themeName) {
        document.body.setAttribute('data-theme', themeName);
        // Save theme preference (safe)
        if (!window.__DISABLE_THEME_PERSISTENCE__ && this.isLocalStorageAvailable()) {
            try {
                localStorage.setItem('uiTheme', themeName);
            } catch (e) {
                console.warn('Could not save theme to localStorage:', e);
                window.__DISABLE_THEME_PERSISTENCE__ = true;
            }
        }
        // Update theme selector value
        const themeSelector = document.getElementById('themeSelect');
        if (themeSelector) {
            themeSelector.value = themeName;
        }
        // Apply theme to form elements
        this.applyThemeToFormElements(themeName);
        // Trigger chart updates
        (window.chartManager || window.app?.chartManager)?.updateChartsTheme();
    }

    // Apply theme to form elements and containers
    applyThemeToFormElements(themeName) {
        const formElements = document.querySelectorAll('select, input[type="date"]');
        formElements.forEach(element => {
            element.className = element.className.replace(/theme-\w+/g, '');
        });

        const searchResultsContainer = document.getElementById('searchResult');
        if (searchResultsContainer) {
            searchResultsContainer.style.transition = 'background-color 0.5s, border-color 0.5s, box-shadow 0.5s';
        }
    }

    // Load saved theme
    loadSavedTheme() {
        let savedTheme = 'dark-gradient';
        const validThemes = [
            'dark-gradient', 'cyberpunk', 'neon-dreams', 'aurora-borealis',
            'synthwave', 'glassmorphism', 'neubrutalism', 'matrix-rain',
            'sunset-vibes', 'ocean-depth', 'midnight-purple', 'golden-hour',
            'forest-mist', 'cosmic-dust', 'tokyo-night', 'minimal-light'
        ];
        if (!window.__DISABLE_THEME_PERSISTENCE__ && this.isLocalStorageAvailable()) {
            try {
                const theme = localStorage.getItem('uiTheme');
                if (theme && typeof theme === 'string' && validThemes.includes(theme)) {
                    savedTheme = theme;
                } else {
                    localStorage.removeItem('uiTheme');
                }
            } catch (e) {
                console.warn('Could not read theme from localStorage:', e);
                window.__DISABLE_THEME_PERSISTENCE__ = true;
            }
        }
        this.changeTheme(savedTheme);
        // Đảm bảo luôn lưu lại key uiTheme nếu chưa có (kể cả lần đầu vào trang)
        if (!window.__DISABLE_THEME_PERSISTENCE__ && this.isLocalStorageAvailable()) {
            try {
                localStorage.setItem('uiTheme', savedTheme);
            } catch (e) {
                // Không làm gì nếu localStorage không truy cập được
            }
        }
    }

    // Get theme display name
    getThemeDisplayName(themeName) {
        const themeNames = {
            'dark-gradient': 'Tối chuyển sắc',
            'cyberpunk': 'Cyberpunk',
            'neon-dreams': 'Đêm Neon',
            'aurora-borealis': 'Cực quang',
            'synthwave': 'Synthwave',
            'glassmorphism': 'Kính mờ',
            'neubrutalism': 'Tương phản mạnh',
            'matrix-rain': 'Ma trận xanh',
            'sunset-vibes': 'Hoàng hôn',
            'ocean-depth': 'Đại dương',
            'midnight-purple': 'Tím nửa đêm',
            'golden-hour': 'Giờ vàng',
            'forest-mist': 'Sương rừng',
            'cosmic-dust': 'Vũ trụ',
            'tokyo-night': 'Đêm Tokyo',
            'minimal-light': 'Sáng tối giản'
        };
        return themeNames[themeName] || themeName;
    }

    // Populate year select dropdown
    populateYearSelect(years, selectedYear = null) {
        const yearSelect = document.getElementById('yearSelect');
        if (!yearSelect) return;

        yearSelect.innerHTML = '<option value="all">Tất cả các năm</option>';

        const sortedYears = Array.isArray(years)
            ? [...years].sort((a, b) => b - a)
            : [];

        sortedYears.forEach(year => {
            const option = document.createElement('option');
            option.value = String(year);
            option.textContent = `Năm ${year}`;
            yearSelect.appendChild(option);
        });

        if (selectedYear === null || selectedYear === 'all' || selectedYear === '') {
            yearSelect.value = 'all';
        } else {
            const parsedYear = parseInt(selectedYear, 10);
            yearSelect.value = sortedYears.includes(parsedYear) ? String(parsedYear) : 'all';
        }
    }

    // Render summary container
    renderSummaryContainer(trendData) {
        const summaryContainer = document.getElementById('summaryContainer');
        if (!summaryContainer) return;

        if (!Array.isArray(trendData) || trendData.length === 0) {
            summaryContainer.innerHTML = '<div class="summary-empty">Chưa có dữ liệu tiêu thụ cho bộ lọc này.</div>';
            return;
        }

        summaryContainer.innerHTML = '';

        trendData.forEach((data, index) => {
            const summaryDiv = document.createElement('div');
            summaryDiv.className = 'summary-month-card';
            summaryDiv.id = `summary-month-${index}`;
            summaryDiv.dataset.monthYear = data.monthYear || '';
            summaryDiv.setAttribute('role', 'button');
            summaryDiv.setAttribute('tabindex', '0');

            const labelMY = (data.monthYear || '').replace('-', '/');
            const title = data.isCurrentPeriod ? `Kỳ này (${labelMY})` : `Tháng ${labelMY}`;

            let trendSymbol = '—';
            let trendClass = 'neutral';
            let trendText = '— Chưa có kỳ trước để so sánh';
            if (data.hasPrevComparison) {
                if (data.trend === 'up') {
                    trendSymbol = '▲';
                    trendClass = 'positive';
                } else if (data.trend === 'down') {
                    trendSymbol = '▼';
                    trendClass = 'negative';
                }
                trendText = `${trendSymbol} ${this.formatSigned(data.trendValue, 1)} kWh/ngày (${this.formatSigned(data.trendPercent, 1)}%) so với kỳ trước`;
            }

            summaryDiv.innerHTML = `
                <h4>${title}</h4>
                <div class="summary-stat-inline">
                    <i class="fas fa-bolt text-yellow-400"></i>
                    <span>Tổng:</span>
                    <strong>${this.formatKwh(data.totalConsumption, 1)}</strong>
                    <span>kWh</span>
                </div>
                <div class="summary-stat-inline">
                    <i class="fas fa-coins text-green-400"></i>
                    <span>Tiền:</span>
                    <strong>${this.formatVnd(data.monthlyCost)}</strong>
                    <span>VND</span>
                </div>
                <div class="summary-stat-row">
                    <span class="min-value">
                        Thấp nhất: <strong class="text-blue-400">${this.formatKwh(data.min, 1)}</strong> kWh
                    </span>
                    <span class="max-value">
                        Cao nhất: <strong class="text-red-400">${this.formatKwh(data.max, 1)}</strong> kWh
                    </span>
                </div>
                <div class="summary-avg-row">
                    TB ngày: <strong>${this.formatKwh(data.avg, 1)}</strong> kWh/ngày
                </div>
                <div class="summary-change ${trendClass}">
                    <span class="summary-trend">${trendText}</span>
                </div>
            `;
            summaryContainer.appendChild(summaryDiv);
        });
    }

    // Update summary numbers with animation
    updateSummaryNumbers(summary) {
        if (!summary) return;
        this.animateCounterUp(document.getElementById('totalCost'), summary.totalCost, 0);
        this.animateCounterUp(document.getElementById('avgMonthlyCost'), summary.avgMonthlyCost, 0);
        this.animateCounterUp(document.getElementById('avgMonthlyConsumption'), summary.avgMonthlyConsumption, 2);
        this.animateCounterUp(document.getElementById('avgDailyConsumption'), summary.avgDailyConsumption, 2);
    }

    // Counter up animation
    animateCounterUp(element, value, decimals = 0) {
        if (!element) return;

        if (element._counterRafId) {
            cancelAnimationFrame(element._counterRafId);
            element._counterRafId = null;
        }

        const rawStart = parseFloat(element.dataset.rawValue);
        const start = Number.isFinite(rawStart) ? rawStart : 0;
        const numericValue = Number(value);
        const end = Number.isFinite(numericValue) ? numericValue : 0;
        const formatVal = (v) => (decimals > 0 ? this.formatNumber(v, decimals, decimals) : this.formatVnd(v));

        element.dataset.rawValue = String(end);

        const prefersReducedMotion =
            typeof window.matchMedia === 'function' &&
            window.matchMedia('(prefers-reduced-motion: reduce)').matches;

        if (prefersReducedMotion || start === end) {
            element.textContent = formatVal(end);
            return;
        }

        const duration = 450;
        const startTime = performance.now();

        const animate = (now) => {
            const elapsed = now - startTime;
            const progress = Math.min(elapsed / duration, 1);
            const current = start + (end - start) * progress;

            element.textContent = formatVal(current);

            if (progress < 1) {
                element._counterRafId = requestAnimationFrame(animate);
            } else {
                element._counterRafId = null;
                element.textContent = formatVal(end);
                element.classList.add('changed');
                setTimeout(() => element.classList.remove('changed'), 700);
            }
        };

        element._counterRafId = requestAnimationFrame(animate);
    }

    // Populate month select
    populateMonthSelect(uniqueMonths, selectedMonth = null, currentPeriodMonthYear = null) {
        const monthSelect = document.getElementById('monthSelect');
        if (!monthSelect) return;

        monthSelect.innerHTML = '';

        if (!uniqueMonths || uniqueMonths.length === 0) {
            monthSelect.innerHTML = '<option value="" disabled selected>Chưa có dữ liệu tháng</option>';
            return;
        }

        uniqueMonths.forEach(monthYear => {
            const option = document.createElement('option');
            option.value = monthYear;
            const labelMY = monthYear.replace('-', '/');
            option.textContent = (currentPeriodMonthYear && monthYear === currentPeriodMonthYear)
                ? `Kỳ này (${labelMY})`
                : `Tháng ${labelMY}`;
            monthSelect.appendChild(option);
        });

        monthSelect.value = (selectedMonth && uniqueMonths.includes(selectedMonth))
            ? selectedMonth
            : uniqueMonths[0];
    }

    // Populate account select
    populateAccountSelect(accounts) {
        const accountSelect = document.getElementById('accountSelect');
        if (!accountSelect) return;

        accountSelect.innerHTML = '';

        if (!Array.isArray(accounts)) return;

        accounts.forEach((account, index) => {
            const option = document.createElement('option');
            option.value = account.userevn;
            option.textContent = account.userevn;
            accountSelect.appendChild(option);
            if (index === 0) option.selected = true;
        });
    }

    // Update account avatar
    updateAccountAvatar(account) {
        const avatar = document.getElementById('accountAvatar');
        if (!avatar) return;

        if (!account) {
            avatar.innerHTML = '<i class="fas fa-user"></i>';
            return;
        }

        // Lấy ký tự đầu hoặc số cuối tài khoản làm avatar
        let display = account[0];
        if (/\d/.test(account[account.length - 1])) {
            display = account[account.length - 1];
        }
        avatar.textContent = display;
    }

    // Show status banner (error / info) with optional retry button
    showStatusBanner(message, { type = 'error', showRetry = false, onRetry = null } = {}) {
        const banner = document.getElementById('appStatusBanner');
        const icon = document.getElementById('appStatusIcon');
        const msgEl = document.getElementById('appStatusMessage');
        const retryBtn = document.getElementById('appStatusRetryBtn');

        if (!banner) return;

        banner.className = `status-banner ${type}`;
        banner.classList.remove('hidden');

        if (icon) {
            icon.className = type === 'info' ? 'fas fa-info-circle' : 'fas fa-exclamation-triangle';
        }
        if (msgEl) {
            msgEl.textContent = message;
        }
        if (retryBtn) {
            if (showRetry && typeof onRetry === 'function') {
                retryBtn.classList.remove('hidden');
                retryBtn.onclick = onRetry;
            } else {
                retryBtn.classList.add('hidden');
                retryBtn.onclick = null;
            }
        }
    }

    // Hide status banner
    hideStatusBanner() {
        const banner = document.getElementById('appStatusBanner');
        const retryBtn = document.getElementById('appStatusRetryBtn');

        if (banner) {
            banner.classList.add('hidden');
        }
        if (retryBtn) {
            retryBtn.onclick = null;
        }
    }

    // Render search results - kept for compatibility
    renderSearchResults(filteredData, summary = null, showSummary = false) {
        // Results are now shown directly in the detail modal
    }

    // Initialize search results - kept for compatibility
    initializeSearchResults() {
        // Results are now shown directly in the detail modal
    }

    // Clear all data displays
    clearData() {
        const elements = ['totalCost', 'avgMonthlyCost', 'avgMonthlyConsumption', 'avgDailyConsumption'];
        elements.forEach(id => {
            const element = document.getElementById(id);
            if (element) {
                if (element._counterRafId) {
                    cancelAnimationFrame(element._counterRafId);
                    element._counterRafId = null;
                }
                element.dataset.rawValue = '0';
                element.textContent = '0';
            }
        });

        const monthSelect = document.getElementById('monthSelect');
        if (monthSelect) {
            monthSelect.innerHTML = '<option value="" disabled selected>Chưa có dữ liệu tháng</option>';
        }

        const searchResult = document.getElementById('searchResult');
        if (searchResult) searchResult.innerHTML = '';

        const summaryContainer = document.getElementById('summaryContainer');
        if (summaryContainer) summaryContainer.innerHTML = '';

        const recentDaysContainer = document.getElementById('recentDaysData');
        if (recentDaysContainer) recentDaysContainer.innerHTML = '';
    }

    // Show/hide loader
    showLoader(show = true) {
        const loader = document.getElementById('mainLoader');
        if (loader) {
            loader.style.display = show ? 'flex' : 'none';
        }
    }

    // Setup SVG background animation
    setupAnimations() {
        this.animateSVGBackground();
    }

    // Animate SVG Background
    animateSVGBackground() {
        const prefersReducedMotion =
            typeof window.matchMedia === 'function' &&
            window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        if (window.innerWidth <= 768 || prefersReducedMotion) return;

        const c1 = document.getElementById('bg-c1');
        const c2 = document.getElementById('bg-c2');
        const e1 = document.getElementById('bg-e1');

        if (!c1 || !c2 || !e1) return;

        let t = 0;
        const loop = () => {
            t += 0.008;
            c1.setAttribute('cx', 400 + Math.sin(t) * 60);
            c1.setAttribute('cy', 300 + Math.cos(t / 2) * 40);
            c2.setAttribute('cx', 1600 + Math.cos(t / 1.5) * 80);
            c2.setAttribute('cy', 800 + Math.sin(t / 1.2) * 60);
            e1.setAttribute('rx', 120 + Math.sin(t / 1.3) * 18);
            e1.setAttribute('ry', 60 + Math.cos(t / 1.7) * 10);
            requestAnimationFrame(loop);
        };
        loop();
    }

    // Cập nhật hiển thị thông tin chu kỳ thanh toán
    updateBillingCycleDisplay(billingInfo) {
        const billingCycleInfo = document.querySelector('.billing-cycle-info span');
        if (!billingCycleInfo) return;

        if (!billingInfo) {
            billingCycleInfo.textContent = 'Chu kỳ: Đầu tháng – cuối tháng';
        } else if (billingInfo.description) {
            billingCycleInfo.textContent = `Chu kỳ: ${billingInfo.description}`;
        } else {
            billingCycleInfo.textContent = 'Chu kỳ: Đầu tháng – cuối tháng';
        }
    }

    // Hiển thị modal cấu hình chu kỳ thanh toán
    showBillingCycleConfig(currentCycle, onSave) {
        const safeCycle = currentCycle || { mode: 'calendar', description: 'Đầu tháng – cuối tháng', startDay: 1 };
        const isCalendar = safeCycle.mode === 'calendar' || safeCycle.type === 'calendar' || !safeCycle.startDay;

        const modal = document.createElement('div');
        modal.className = 'billing-cycle-modal';
        modal.innerHTML = `
            <div class="modal-content">
                <div class="modal-header">
                    <h3><i class="fas fa-calendar-alt"></i> Cấu hình chu kỳ thanh toán</h3>
                    <button class="close-btn" type="button" aria-label="Đóng">
                        <i class="fas fa-times"></i>
                    </button>
                </div>
                <div class="modal-body">
                    <div class="billing-cycle-info">
                        <p><strong>Hiện tại:</strong> ${this.escapeHtml(safeCycle.description || 'Đầu tháng – cuối tháng')}</p>
                    </div>

                    <div class="billing-cycle-options">
                        <label class="cycle-option">
                            <input type="radio" name="cycleType" value="calendar" ${isCalendar ? 'checked' : ''}>
                            <div class="option-content">
                                <h4>Theo tháng dương lịch</h4>
                                <p>Từ đầu tháng (ngày 1) đến cuối tháng</p>
                            </div>
                        </label>

                        <label class="cycle-option">
                            <input type="radio" name="cycleType" value="custom" ${!isCalendar ? 'checked' : ''}>
                            <div class="option-content">
                                <h4>Theo chu kỳ thanh toán</h4>
                                <p>Từ ngày cố định hàng tháng</p>
                                <div class="start-day-input">
                                    <label for="startDay">Ngày bắt đầu chu kỳ:</label>
                                    <select id="startDay" ${isCalendar ? 'disabled' : ''}>
                                        ${Array.from({ length: 31 }, (_, i) => i + 1).map(day =>
                                            `<option value="${day}" ${safeCycle.startDay === day ? 'selected' : ''}>${day}</option>`
                                        ).join('')}
                                    </select>
                                </div>
                            </div>
                        </label>
                    </div>

                    <div class="billing-example">
                        <h4>Ví dụ:</h4>
                        <div id="exampleText">
                            ${this.getBillingExampleText(isCalendar ? 'calendar' : 'custom', safeCycle.startDay || 15)}
                        </div>
                    </div>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary cancel-btn" type="button">Hủy</button>
                    <button class="btn btn-primary" type="button" id="saveBillingCycle">Lưu cấu hình</button>
                </div>
            </div>
        `;

        document.body.appendChild(modal);

        const handleEscKey = (e) => {
            if (e.key === 'Escape') {
                closeModal();
            }
        };

        const closeModal = () => {
            modal.remove();
            document.removeEventListener('keydown', handleEscKey);
        };

        document.addEventListener('keydown', handleEscKey);

        const closeBtn = modal.querySelector('.close-btn');
        if (closeBtn) closeBtn.addEventListener('click', closeModal);

        const cancelBtn = modal.querySelector('.cancel-btn');
        if (cancelBtn) cancelBtn.addEventListener('click', closeModal);

        // Event listeners cho modal
        const cycleTypeInputs = modal.querySelectorAll('input[name="cycleType"]');
        const startDaySelect = modal.querySelector('#startDay');
        const exampleText = modal.querySelector('#exampleText');

        cycleTypeInputs.forEach(input => {
            input.addEventListener('change', (e) => {
                const isCustom = e.target.value === 'custom';
                startDaySelect.disabled = !isCustom;
                exampleText.innerHTML = this.getBillingExampleText(e.target.value, parseInt(startDaySelect.value, 10));
            });
        });

        startDaySelect.addEventListener('change', (e) => {
            const cycleType = modal.querySelector('input[name="cycleType"]:checked').value;
            exampleText.innerHTML = this.getBillingExampleText(cycleType, parseInt(e.target.value, 10));
        });

        // Close modal when clicking outside
        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                closeModal();
            }
        });

        // Save button
        modal.querySelector('#saveBillingCycle').addEventListener('click', () => {
            const cycleType = modal.querySelector('input[name="cycleType"]:checked').value;
            const startDay = parseInt(startDaySelect.value, 10);

            onSave({
                type: cycleType === 'calendar' ? 'calendar' : 'cycle',
                startDay: cycleType === 'calendar' ? 1 : startDay
            });

            closeModal();
        });
    }

    // Tạo text ví dụ cho chu kỳ thanh toán
    getBillingExampleText(type, startDay) {
        const today = new Date();
        const currentMonth = today.getMonth() + 1;
        const currentYear = today.getFullYear();
        const monthStr = String(currentMonth).padStart(2, '0');

        const dayClamped = Math.max(1, Math.min(31, Number(startDay) || 1));
        if (type === 'calendar' || dayClamped === 1) {
            const lastDay = String(new Date(currentYear, currentMonth, 0).getDate()).padStart(2, '0');
            return `
                <div class="example-item">
                    <strong>Tháng ${monthStr}/${currentYear}:</strong> 01/${monthStr}/${currentYear} - ${lastDay}/${monthStr}/${currentYear}
                </div>
            `;
        }

        const startLastDay = new Date(currentYear, currentMonth, 0).getDate();
        const startDate = new Date(currentYear, currentMonth - 1, Math.min(dayClamped, startLastDay));
        const nextMonthLastDay = new Date(currentYear, currentMonth + 1, 0).getDate();
        const nextStart = new Date(currentYear, currentMonth, Math.min(dayClamped, nextMonthLastDay));
        const endDate = new Date(nextStart.getFullYear(), nextStart.getMonth(), nextStart.getDate() - 1);
        const fmtDate = (d) =>
            `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}/${d.getFullYear()}`;

        return `
            <div class="example-item">
                <strong>Chu kỳ tháng ${monthStr}/${currentYear}:</strong>
                ${fmtDate(startDate)} - ${fmtDate(endDate)}
            </div>
            <div class="example-note">
                <i class="fas fa-info-circle"></i> Chu kỳ thanh toán từ ngày ${startDate.getDate()} tháng này đến ngày ${endDate.getDate()} tháng tiếp theo
            </div>
        `;
    }

    // Hiển thị toast notification
    showToast(message, type = 'success') {
        const existingToast = document.querySelector('.toast-notification');
        if (existingToast) {
            existingToast.remove();
        }

        const toast = document.createElement('div');
        toast.className = `toast-notification toast-${type === 'success' ? 'success' : 'error'}`;
        const content = document.createElement('div');
        content.className = 'toast-content';
        const iconEl = document.createElement('i');
        iconEl.className = `fas ${type === 'success' ? 'fa-check-circle' : 'fa-exclamation-circle'}`;
        const msgEl = document.createElement('span');
        msgEl.textContent = String(message ?? '');
        content.appendChild(iconEl);
        content.appendChild(msgEl);
        toast.appendChild(content);

        document.body.appendChild(toast);

        setTimeout(() => {
            toast.remove();
        }, 3000);
    }

    // Hiển thị dữ liệu 5 ngày gần đây trong card tìm kiếm
    displayRecentDays(recentData) {
        const recentDaysContainer = document.getElementById('recentDaysData');
        if (!recentDaysContainer) return;

        recentDaysContainer.innerHTML = '';

        if (!recentData || recentData.length === 0) {
            const emptyMessage = document.createElement('div');
            emptyMessage.className = 'text-sm text-gray-400 text-center py-2';
            emptyMessage.textContent = 'Không có dữ liệu gần đây';
            recentDaysContainer.appendChild(emptyMessage);
            return;
        }

        recentData.forEach(day => {
            const consumption = Number(day["Điện tiêu thụ (kWh)"]) || 0;
            const date = this.parseVNDateSafe(day.Ngày);
            const formattedDate = date
                ? date.toLocaleDateString('vi-VN', {
                    day: '2-digit',
                    month: '2-digit',
                    year: 'numeric'
                })
                : (day.Ngày || '-');

            let consumptionClass;
            let icon;
            if (consumption > 10) {
                consumptionClass = 'consumption-high';
                icon = '🔥';
            } else if (consumption > 5) {
                consumptionClass = 'consumption-medium';
                icon = '⚡';
            } else if (consumption > 0) {
                consumptionClass = 'consumption-low';
                icon = '💡';
            } else {
                consumptionClass = 'consumption-zero';
                icon = '🕯️';
            }

            const dayElement = document.createElement('div');
            dayElement.className = 'recent-day-item';

            const dateSpan = document.createElement('span');
            dateSpan.className = 'date';
            const iconSpan = document.createElement('span');
            iconSpan.className = 'icon';
            iconSpan.textContent = icon;
            dateSpan.appendChild(iconSpan);
            const textNode = document.createElement('span');
            textNode.textContent = formattedDate;
            dateSpan.appendChild(textNode);

            const consSpan = document.createElement('span');
            consSpan.className = `consumption ${consumptionClass}`;
            consSpan.textContent = `${this.formatKwh(consumption, 2)} kWh`;

            dayElement.appendChild(dateSpan);
            dayElement.appendChild(consSpan);

            recentDaysContainer.appendChild(dayElement);
        });
    }

    // Kiểm tra localStorage có khả dụng không
    isLocalStorageAvailable() {
        try {
            const testKey = '__test__';
            localStorage.setItem(testKey, '1');
            localStorage.removeItem(testKey);
            return true;
        } catch (e) {
            return false;
        }
    }

    // Detect if running inside Home Assistant frontend
    isHomeAssistantEnv() {
        try {
            const inIframe = window.parent && window.parent !== window;
            const url = window.location.href;
            return (
                inIframe &&
                (/lovelace|home-assistant|hass/i.test(url) || window.parent.hass !== undefined)
            );
        } catch (e) {
            return false;
        }
    }
}

// Export cho sử dụng global
window.UIManager = UIManager;
