// Chart Management Module
class ChartManager {
    constructor() {
        this.monthlyChart = null;
        this.dailyChart = null;
        this.setupChartDefaults();
    }

    // Internal formatting helpers (prefer shared window.VNFormat)
    formatNumber(val, minD = 0, maxD = minD) {
        if (typeof window !== 'undefined' && window.VNFormat && typeof window.VNFormat.number === 'function') {
            return window.VNFormat.number(val, minD, maxD);
        }
        const num = Number(val);
        if (!Number.isFinite(num)) return '0';
        const normalized = Math.abs(num) < 1e-12 ? 0 : num;
        const formatted = new Intl.NumberFormat('vi-VN', {
            minimumFractionDigits: minD,
            maximumFractionDigits: maxD
        }).format(normalized);
        if (formatted.startsWith('-')) {
            const zero = new Intl.NumberFormat('vi-VN', {
                minimumFractionDigits: minD,
                maximumFractionDigits: maxD
            }).format(0);
            if (formatted === `-${zero}`) return zero;
        }
        return formatted;
    }

    formatKwh(val, d = 2) {
        if (typeof window !== 'undefined' && window.VNFormat && typeof window.VNFormat.kwh === 'function') {
            return window.VNFormat.kwh(val, d);
        }
        return this.formatNumber(val, d, d);
    }

    formatVnd(val) {
        if (typeof window !== 'undefined' && window.VNFormat && typeof window.VNFormat.vnd === 'function') {
            return window.VNFormat.vnd(val);
        }
        const num = Number(val);
        if (!Number.isFinite(num)) return '0';
        const rounded = Math.round(num);
        return new Intl.NumberFormat('vi-VN', {
            maximumFractionDigits: 0
        }).format(Object.is(rounded, -0) ? 0 : rounded);
    }

    formatSigned(val, d = 2) {
        if (typeof window !== 'undefined' && window.VNFormat && typeof window.VNFormat.signed === 'function') {
            return window.VNFormat.signed(val, d);
        }
        const num = Number(val);
        if (!Number.isFinite(num)) return this.formatNumber(0, d, d);
        const formatted = this.formatNumber(num, d, d);
        const zero = this.formatNumber(0, d, d);
        if (formatted === zero || formatted === `-${zero}`) return zero;
        return num > 0 ? `+${formatted}` : formatted;
    }

    parseDateVN(str) {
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

    setChartEmptyState(canvasId, emptyId, isEmpty, message = null) {
        const canvas = document.getElementById(canvasId);
        const emptyEl = document.getElementById(emptyId);
        if (canvas) {
            canvas.style.display = isEmpty ? 'none' : 'block';
        }
        if (emptyEl) {
            emptyEl.classList.toggle('hidden', !isEmpty);
            if (message !== null) {
                emptyEl.textContent = message;
            }
        }
    }

    // Setup Chart.js default animations
    setupChartDefaults() {
        if (typeof Chart === 'undefined') return;

        Chart.defaults.datasets.bar.animation = {
            duration: 1200,
            easing: 'easeInOutQuart',
            delay: (ctx) => ctx.dataIndex * 80
        };
        
        Chart.defaults.datasets.line.animation = {
            duration: 1200,
            easing: 'easeInOutQuart',
            delay: (ctx) => ctx.dataIndex * 30
        };
    }

    // Tạo biểu đồ tháng (bao gồm kỳ hiện tại)
    createMonthlyChart(monthlyData, currentPeriod, onClickCallback) {
        if (this.monthlyChart) {
            this.monthlyChart.destroy();
            this.monthlyChart = null;
        }

        if (typeof Chart === 'undefined') {
            this.setChartEmptyState(
                'monthlyChart',
                'monthlyChartEmpty',
                true,
                'Không thể tải thư viện biểu đồ. Vui lòng kiểm tra kết nối mạng.'
            );
            return null;
        }

        // Chuẩn bị dữ liệu biểu đồ
        const labels = [];
        const consumptionData = [];
        const costData = [];
        const backgroundColors = [];
        const borderColors = [];

        const sanLuong = Array.isArray(monthlyData?.SanLuong) ? monthlyData.SanLuong : [];
        const tienDien = Array.isArray(monthlyData?.TienDien) ? monthlyData.TienDien : [];

        const yearSet = new Set(sanLuong.map(item => item.Năm).filter(Boolean));
        const hasMultipleYears = yearSet.size > 1;

        // Thêm dữ liệu từ monthlyData
        sanLuong.forEach((item) => {
            const monthLabel = hasMultipleYears && item.Năm
                ? `Tháng ${item.Tháng}-${item.Năm}`
                : `Tháng ${item.Tháng}`;
            labels.push(monthLabel);
            consumptionData.push(Number(item["Điện tiêu thụ (KWh)"] || 0));
            
            // Tìm dữ liệu tiền điện tương ứng
            const correspondingCost = tienDien.find(cost =>
                cost.Tháng === item.Tháng && (!item.Năm || cost.Năm === item.Năm)
            );
            costData.push(Math.round(Number(correspondingCost ? correspondingCost["Tiền Điện"] : 0)));
            
            backgroundColors.push('rgba(147, 112, 219, 0.8)');
            borderColors.push('rgba(147, 112, 219, 1)');
        });

        // Highlight tháng tiêu thụ cao nhất / thấp nhất
        if (consumptionData.length > 0) {
            const maxVal = Math.max(...consumptionData);
            const minVal = Math.min(...consumptionData);

            consumptionData.forEach((value, index) => {
                if (value === maxVal) {
                    backgroundColors[index] = 'rgba(46, 204, 64, 0.85)';
                    borderColors[index] = 'rgba(46, 204, 64, 1)';
                } else if (value === minVal) {
                    backgroundColors[index] = 'rgba(231, 76, 60, 0.85)';
                    borderColors[index] = 'rgba(231, 76, 60, 1)';
                }
            });
        }

        // Thêm dữ liệu kỳ hiện tại nếu có
        if (currentPeriod) {
            labels.push('Kỳ này');
            consumptionData.push(Number(currentPeriod.consumption) || 0);
            costData.push(Math.round(Number(currentPeriod.cost) || 0));
            backgroundColors.push('rgba(255, 193, 7, 0.8)'); // Màu vàng cho kỳ hiện tại
            borderColors.push('rgba(255, 193, 7, 1)');
        }

        if (labels.length === 0) {
            this.setChartEmptyState(
                'monthlyChart',
                'monthlyChartEmpty',
                true,
                'Chưa có dữ liệu tiêu thụ hàng tháng'
            );
            return null;
        }
        this.setChartEmptyState('monthlyChart', 'monthlyChartEmpty', false);

        const ctx = document.getElementById('monthlyChart');
        if (!ctx) return null;

        const themeColors = this.getCurrentThemeColors();
        const self = this;

        this.monthlyChart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: 'Tiêu thụ (kWh)',
                        data: consumptionData,
                        backgroundColor: backgroundColors,
                        borderColor: borderColors,
                        borderWidth: 1,
                        yAxisID: 'y1',
                        datalabels: { display: false }
                    },
                    {
                        label: 'Hóa đơn (VND)',
                        data: costData,
                        backgroundColor: costData.map((_, index) => 
                            index === costData.length - 1 && currentPeriod ? 
                            'rgba(255, 152, 0, 0.8)' : 'rgba(233, 97, 171, 0.8)'
                        ),
                        borderColor: costData.map((_, index) => 
                            index === costData.length - 1 && currentPeriod ? 
                            'rgba(255, 152, 0, 1)' : 'rgba(233, 97, 171, 1)'
                        ),
                        borderWidth: 1,
                        yAxisID: 'y2',
                        datalabels: { display: false }
                    }
                ]
            },
            options: {
                animation: {
                    duration: 800, // Giảm thời gian animation
                    easing: 'easeOutQuart'
                },
                interaction: {
                    intersect: false,
                    mode: 'index'
                },
                hover: {
                    animationDuration: 0 // Tắt animation khi hover
                },
                scales: {
                    x: {
                        ticks: {
                            color: themeColors.textColor
                        },
                        grid: {
                            color: themeColors.gridColor
                        }
                    },
                    y1: {
                        type: 'linear',
                        position: 'left',
                        beginAtZero: true,
                        ticks: {
                            color: themeColors.textColor,
                            callback: (val) => self.formatNumber(val, 0, 1)
                        },
                        title: {
                            display: true,
                            text: 'Tiêu thụ (kWh)',
                            color: themeColors.textColor
                        },
                        grid: {
                            color: themeColors.gridColor
                        }
                    },
                    y2: {
                        type: 'linear',
                        position: 'right',
                        beginAtZero: true,
                        ticks: {
                            color: themeColors.textColor,
                            callback: (val) => self.formatVnd(val)
                        },
                        title: {
                            display: true,
                            text: 'Hóa đơn (VND)',
                            color: themeColors.textColor
                        },
                        grid: { drawOnChartArea: false }
                    }
                },
                plugins: {
                    legend: {
                        labels: {
                            color: themeColors.textColor
                        }
                    },
                    tooltip: {
                        animation: {
                            duration: 0 // Tắt animation tooltip để tránh nháy
                        },
                        callbacks: {
                            label: function(context) {
                                const isCurrentPeriod = context.label === 'Kỳ này';
                                
                                if (context.datasetIndex === 0) {
                                    // Dataset tiêu thụ
                                    let label = `${context.dataset.label}: ${self.formatKwh(context.parsed.y, 2)} kWh`;
                                    if (isCurrentPeriod && currentPeriod) {
                                        const start = currentPeriod.period?.start instanceof Date ? currentPeriod.period.start : null;
                                        const end = currentPeriod.period?.end instanceof Date ? currentPeriod.period.end : null;
                                        if (start && end) {
                                            label += `\n📅 Kỳ: ${start.toLocaleDateString('vi-VN')} → ${end.toLocaleDateString('vi-VN')}`;
                                        }
                                        if (currentPeriod.days != null) {
                                            label += `\n📊 Đã có ${currentPeriod.days} ngày dữ liệu`;
                                        }
                                    }
                                    return label;
                                } else {
                                    // Dataset hóa đơn
                                    let label = `${context.dataset.label}: ${self.formatVnd(context.parsed.y)} VND`;
                                    if (isCurrentPeriod) {
                                        label += ` (tạm tính)`;
                                        if (currentPeriod && currentPeriod.details) {
                                            if (currentPeriod.details.subtotal != null) {
                                                label += `\n💡 Trước thuế: ${self.formatVnd(currentPeriod.details.subtotal)} VND`;
                                            }
                                            if (currentPeriod.details.tax != null) {
                                                const taxLabel = currentPeriod.details.taxLabel || 'Thuế GTGT';
                                                label += `\n🏛️ ${taxLabel}: ${self.formatVnd(currentPeriod.details.tax)} VND`;
                                            }
                                        }
                                    }
                                    return label;
                                }
                            }
                        }
                    }
                },
                maintainAspectRatio: false,
                responsive: true,
                onClick: onClickCallback
            }
        });

        return this.monthlyChart;
    }

    // Tạo biểu đồ ngày
    createDailyChart(filteredData) {
        if (this.dailyChart) {
            this.dailyChart.destroy();
            this.dailyChart = null;
        }

        if (typeof Chart === 'undefined') {
            this.setChartEmptyState(
                'dailyChart',
                'dailyChartEmpty',
                true,
                'Không thể tải thư viện biểu đồ. Vui lòng kiểm tra kết nối mạng.'
            );
            return null;
        }

        const data = Array.isArray(filteredData) ? filteredData.filter(day => day["Điện tiêu thụ (kWh)"] > 0) : [];
        if (data.length === 0) {
            this.setChartEmptyState(
                'dailyChart',
                'dailyChartEmpty',
                true,
                'Chưa có dữ liệu tiêu thụ hàng ngày'
            );
            return null;
        }
        this.setChartEmptyState('dailyChart', 'dailyChartEmpty', false);

        data.sort((a, b) => {
            const da = this.parseDateVN(a.Ngày);
            const db = this.parseDateVN(b.Ngày);
            return (da ? da.getTime() : 0) - (db ? db.getTime() : 0);
        });

        // Tính trend cho mỗi ngày
        data.forEach((day, idx, arr) => {
            if (idx === 0) {
                day._trend = 'flat';
                day._trendValue = 0;
            } else {
                const prev = arr[idx-1]["Điện tiêu thụ (kWh)"];
                const val = day["Điện tiêu thụ (kWh)"];
                day._trend = val > prev ? 'up' : (val < prev ? 'down' : 'flat');
                day._trendValue = val - prev;
            }
        });

        const dailyLabels = data.map(day => day.Ngày);
        const dailyDataValues = data.map(day => day["Điện tiêu thụ (kWh)"]);

        // Highlight max/min
        const maxVal = dailyDataValues.length > 0 ? Math.max(...dailyDataValues) : 0;
        const minVal = dailyDataValues.length > 0 ? Math.min(...dailyDataValues) : 0;
        
        const pointBackgroundColors = dailyDataValues.map(v => 
            v === maxVal ? '#2ecc40' : v === minVal ? '#e74c3c' : 'rgba(233,97,171,0.6)'
        );
        const pointRadius = dailyDataValues.map(v => 
            v === maxVal || v === minVal ? 7 : 4
        );
        const pointStyle = dailyDataValues.map(v => 
            v === maxVal ? 'star' : v === minVal ? 'triangle' : 'circle'
        );

        const ctx = document.getElementById('dailyChart');
        if (!ctx) return null;

        const themeColors = this.getCurrentThemeColors();
        const self = this;

        this.dailyChart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: dailyLabels,
                datasets: [{
                    label: 'Tiêu thụ (kWh)',
                    data: dailyDataValues,
                    fill: true,
                    backgroundColor: 'rgba(233, 97, 171, 0.2)',
                    borderColor: data.map((day, idx) => {
                        if (idx === 0) return 'rgba(147, 112, 219, 1)';
                        if (day._trend === 'up') return 'rgba(46, 204, 113, 1)';
                        if (day._trend === 'down') return 'rgba(231, 76, 60, 1)';
                        return 'rgba(147, 112, 219, 1)';
                    }),
                    segment: {
                        borderColor: ctx => {
                            const v = dailyDataValues[ctx.p0DataIndex];
                            if (v === maxVal) return '#2ecc40';
                            if (v === minVal) return '#e74c3c';
                            return data[ctx.p0DataIndex]._trend === 'up' ? 
                                'rgba(46,204,113,1)' : 
                                data[ctx.p0DataIndex]._trend === 'down' ? 
                                'rgba(231,76,60,1)' : 'rgba(147,112,219,1)';
                        }
                    },
                    tension: 0.4,
                    pointBackgroundColor: pointBackgroundColors,
                    pointRadius: pointRadius,
                    pointStyle: pointStyle,
                    pointHoverRadius: 8, // Giảm kích thước hover
                    pointHoverBackgroundColor: '#e961ab',
                    pointBorderWidth: 1, // Giảm border width
                }]
            },
            options: {
                animation: {
                    duration: 800, // Giảm thời gian animation
                    easing: 'easeOutQuart'
                },
                interaction: {
                    intersect: false,
                    mode: 'index'
                },
                hover: {
                    animationDuration: 0 // Tắt animation khi hover
                },
                scales: {
                    x: {
                        ticks: {
                            color: themeColors.textColor
                        },
                        grid: {
                            color: themeColors.gridColor
                        }
                    },
                    y: {
                        beginAtZero: true,
                        ticks: {
                            color: themeColors.textColor,
                            callback: (val) => self.formatNumber(val, 0, 1)
                        },
                        grid: {
                            color: themeColors.gridColor
                        }
                    }
                },
                plugins: {
                    legend: {
                        labels: {
                            color: themeColors.textColor
                        }
                    },
                    tooltip: {
                        animation: {
                            duration: 0 // Tắt animation tooltip để tránh nháy
                        },
                        callbacks: {
                            label: function(context) {
                                const idx = context.dataIndex;
                                const day = data[idx];
                                let label = `${context.dataset.label}: ${self.formatKwh(context.parsed.y, 2)} kWh`;
                                
                                if (typeof day._trend !== 'undefined' && idx > 0) {
                                    const trendText = day._trend === 'up' ? '↗️' : 
                                                    day._trend === 'down' ? '↘️' : '➡️';
                                    label += ` ${trendText} ${self.formatSigned(day._trendValue, 2)}`;
                                }
                                
                                if (context.parsed.y === maxVal) label += '  ⭐ Cao nhất';
                                if (context.parsed.y === minVal) label += '  🥇 Thấp nhất';
                                label += `\nNgày: ${day.Ngày}`;
                                if (day["Tiền điện (VND)"] != null) {
                                    label += `\nTiền điện: ${self.formatVnd(day["Tiền điện (VND)"])} VND`;
                                }
                                if (day["Tiền lũy kế kỳ (VND)"] != null) {
                                    label += `\nLũy kế kỳ: ${self.formatVnd(day["Tiền lũy kế kỳ (VND)"])} VND`;
                                }
                                return label;
                            }
                        }
                    }
                },
                maintainAspectRatio: false,
                responsive: true
            }
        });

        return this.dailyChart;
    }

    // Highlight cột lớn nhất/nhỏ nhất bằng hiệu ứng glow
    highlightBarGlow(chart, color = '#e961ab') {
        if (!chart) return;
        
        const ctx = chart.ctx;
        const dataset = chart.data.datasets[0];
        if (!dataset || !Array.isArray(dataset.data) || dataset.data.length === 0) return;
        
        const max = Math.max(...dataset.data);
        const min = Math.min(...dataset.data);
        
        chart.getDatasetMeta(0).data.forEach((bar, i) => {
            if (dataset.data[i] === max || dataset.data[i] === min) {
                ctx.save();
                ctx.shadowColor = color;
                ctx.shadowBlur = 18;
                ctx.globalAlpha = 0.7;
                ctx.beginPath();
                ctx.arc(bar.x, bar.y, 18, 0, 2 * Math.PI);
                ctx.fillStyle = color;
                ctx.fill();
                ctx.restore();
            }
        });
    }

    // Update charts khi đổi theme
    updateChartsTheme() {
        const currentTheme = document.body.getAttribute('data-theme') || 'dark-gradient';
        const themeConfig = this.getThemeChartConfig(currentTheme);

        const applyToScale = (scales, id) => {
            if (scales && scales[id]) {
                if (scales[id].ticks) scales[id].ticks.color = themeConfig.textColor;
                if (scales[id].grid)  scales[id].grid.color  = themeConfig.gridColor;
                if (scales[id].title) scales[id].title.color = themeConfig.textColor;
            }
        };

        // Monthly chart: axes are x, y1, y2
        if (this.monthlyChart) {
            this.monthlyChart.options.plugins.legend.labels.color = themeConfig.textColor;
            const s = this.monthlyChart.options.scales;
            applyToScale(s, 'x');
            applyToScale(s, 'y1');
            applyToScale(s, 'y2');
            this.monthlyChart.update('none');
        }

        // Daily chart: axes are x, y
        if (this.dailyChart) {
            this.dailyChart.options.plugins.legend.labels.color = themeConfig.textColor;
            const s = this.dailyChart.options.scales;
            applyToScale(s, 'x');
            applyToScale(s, 'y');
            this.dailyChart.update('none');
        }
    }
    
    // Get theme-specific chart configuration
    getThemeChartConfig(themeName) {
        const configs = {
            'dark-gradient': { textColor: '#e0e0e0', gridColor: 'rgba(224, 224, 224, 0.1)' },
            'cyberpunk': { textColor: '#00ff9f', gridColor: 'rgba(0, 255, 159, 0.2)' },
            'neon-dreams': { textColor: '#ffffff', gridColor: 'rgba(255, 20, 147, 0.2)' },
            'aurora-borealis': { textColor: '#ffffff', gridColor: 'rgba(26, 140, 255, 0.2)' },
            'synthwave': { textColor: '#ff00ff', gridColor: 'rgba(255, 0, 255, 0.2)' },
            'glassmorphism': { textColor: '#333333', gridColor: 'rgba(51, 51, 51, 0.1)' },
            'neubrutalism': { textColor: '#000000', gridColor: 'rgba(0, 0, 0, 0.3)' },
            'matrix-rain': { textColor: '#00ff00', gridColor: 'rgba(0, 255, 0, 0.2)' },
            'sunset-vibes': { textColor: '#ffffff', gridColor: 'rgba(255, 255, 255, 0.2)' },
            'ocean-depth': { textColor: '#87ceeb', gridColor: 'rgba(135, 206, 235, 0.2)' },
            'midnight-purple': { textColor: '#dda0dd', gridColor: 'rgba(221, 160, 221, 0.2)' },
            'golden-hour': { textColor: '#8b4513', gridColor: 'rgba(139, 69, 19, 0.2)' },
            'forest-mist': { textColor: '#f0fff0', gridColor: 'rgba(240, 255, 240, 0.2)' },
            'cosmic-dust': { textColor: '#e6e6fa', gridColor: 'rgba(230, 230, 250, 0.2)' },
            'tokyo-night': { textColor: '#a9b1d6', gridColor: 'rgba(169, 177, 214, 0.2)' },
            'minimal-light': { textColor: '#333333', gridColor: 'rgba(51, 51, 51, 0.1)' }
        };
        
        return configs[themeName] || configs['dark-gradient'];
    }

    // Get current theme colors
    getCurrentThemeColors() {
        const currentTheme = document.body.getAttribute('data-theme') || 'dark-gradient';
        return this.getThemeChartConfig(currentTheme);
    }

    // Destroy both charts
    destroyCharts() {
        if (this.monthlyChart) {
            this.monthlyChart.destroy();
            this.monthlyChart = null;
        }
        if (this.dailyChart) {
            this.dailyChart.destroy();
            this.dailyChart = null;
        }
    }
}

// Export cho sử dụng global
window.ChartManager = ChartManager;
