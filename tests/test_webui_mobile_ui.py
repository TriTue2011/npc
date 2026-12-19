"""Kiểm thử giao diện di động & logic WebUI EVN Monitor (HTML/CSS + Node JS)."""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEBUI_DIR = ROOT / "custom_components" / "npc" / "webui"
CSS_DIR = WEBUI_DIR / "assets" / "css"
JS_DIR = WEBUI_DIR / "assets" / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("Không tìm thấy node để chạy kiểm thử JS")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node test thất bại (exit {proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip())


class WebUIMobileHtmlCssTest(unittest.TestCase):
    def test_index_html_mobile_structure(self):
        html = (WEBUI_DIR / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("manifest.webmanifest", html)
        for elem_id in (
            "appStatusBanner",
            "appStatusRetryBtn",
            "monthlyChartEmpty",
            "dailyChartEmpty",
            "billingCycleBtn",
            "themeSelect",
            "yearSelect",
            "monthSelect",
            "summaryContainer",
            "mainLoader",
        ):
            self.assertIn(f'id="{elem_id}"', html)

        self.assertIn("<span>Cấu hình chu kỳ</span>", html)
        self.assertNotIn("min-h-[32px]", html)
        self.assertIsNone(re.search(r'id="themeSelect"[^>]*\bh-8\b', html))
        self.assertRegex(
            html,
            r'<div[^>]*id="summaryContainer"[^>]*>',
        )
        summary_tag = re.search(r'<div[^>]*id="summaryContainer"[^>]*>', html).group(0)
        self.assertIn("grid-cols-1", summary_tag)
        self.assertIn("Xem bảng chi tiết", html)
        self.assertIn("Nhật ký", html)
        self.assertNotIn("VNĐ", html)

    def test_css_no_mobile_clipping_or_tiny_controls(self):
        components = (CSS_DIR / "components.css").read_text(encoding="utf-8")
        responsive = (CSS_DIR / "responsive-improvements.css").read_text(encoding="utf-8")
        main_css = (CSS_DIR / "main.css").read_text(encoding="utf-8")

        for css_name, content in (
            ("components.css", components),
            ("responsive-improvements.css", responsive),
            ("main.css", main_css),
        ):
            no_comments = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
            # Kiểm tra cân bằng dấu ngoặc nhọn
            self.assertEqual(no_comments.count("{"), no_comments.count("}"), css_name)
            self.assertNotIn("max-width: 90px", no_comments, css_name)
            self.assertNotIn("height: 30px", no_comments, css_name)
            self.assertNotIn("font-size: 9px", no_comments, css_name)
            self.assertNotIn("font-size: 10px", no_comments, css_name)
            self.assertNotIn("min-width: max-content", no_comments, css_name)
            self.assertNotRegex(
                no_comments,
                r"#billingCycleBtn\s+span[^}]*display\s*:\s*none",
            )

        self.assertRegex(
            components,
            r"\.header-buttons-container\s*\{[^}]*flex-wrap\s*:\s*wrap",
        )
        self.assertRegex(
            responsive,
            r"@media\s*\(max-width:\s*768px\)\s*\{[^}]*min-height\s*:\s*44px",
        )
        self.assertRegex(
            responsive,
            r"#summaryContainer\s*\{\s*grid-template-columns\s*:\s*1fr",
        )
        self.assertIn("box-sizing: border-box", main_css)


class WebUIMobileJsLogicTest(unittest.TestCase):
    def test_vnformat_year_trend_summary_clicks_and_errors(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const jsDir = {json.dumps(str(JS_DIR))};

function makeClassList(initial = []) {{
  const set = new Set(initial);
  return {{
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    contains: (c) => set.has(c),
    toggle: (c, force) => {{
      if (force === undefined) {{
        if (set.has(c)) {{ set.delete(c); return false; }}
        set.add(c); return true;
      }}
      if (force) set.add(c); else set.delete(c);
      return force;
    }},
    toArray: () => Array.from(set),
  }};
}}

function makeEl(id = '', tag = 'div') {{
  const el = {{
    id,
    tagName: tag.toUpperCase(),
    value: '',
    textContent: '',
    innerHTML: '',
    style: {{}},
    dataset: {{}},
    attributes: {{}},
    children: [],
    classList: makeClassList(),
    options: [],
    listeners: {{}},
    setAttribute(k, v) {{ this.attributes[k] = String(v); }},
    getAttribute(k) {{ return this.attributes[k]; }},
    appendChild(child) {{
      this.children.push(child);
      if (this.tagName === 'SELECT' && child.tagName === 'OPTION') {{
        this.options.push(child);
        if (this.options.length === 1 && !this.value) this.value = child.value;
      }}
      return child;
    }},
    addEventListener(evt, fn) {{
      this.listeners[evt] = this.listeners[evt] || [];
      this.listeners[evt].push(fn);
    }},
    removeEventListener() {{}},
    remove() {{}},
    scrollIntoView() {{}},
    closest() {{ return null; }},
    querySelector() {{ return null; }},
    querySelectorAll() {{ return []; }},
  }};
  Object.defineProperty(el, 'innerHTML', {{
    get() {{ return this._innerHTML || ''; }},
    set(val) {{
      this._innerHTML = String(val);
      if (this.tagName === 'SELECT' && val === '') {{
        this.children = [];
        this.options = [];
        this.value = '';
      }} else if (this.tagName === 'SELECT' && val.includes('<option')) {{
        this.children = [];
        this.options = [];
        const re = /<option[^>]*value="([^"]*)"[^>]*>([^<]*)<\\/option>/g;
        let m;
        while ((m = re.exec(val)) !== null) {{
          this.appendChild({{ tagName: 'OPTION', value: m[1], textContent: m[2] }});
        }}
      }} else if (val === '') {{
        this.children = [];
      }}
    }},
  }});
  return el;
}}

const elements = new Map();
const getEl = (id) => {{
  if (!elements.has(id)) {{
    const tag = id.endsWith('Select') ? 'select' : (id.endsWith('Btn') ? 'button' : 'div');
    elements.set(id, makeEl(id, tag));
  }}
  return elements.get(id);
}};
// Khởi tạo trước các element chính
[
  'accountSelect', 'monthSelect', 'yearSelect', 'themeSelect',
  'summaryContainer', 'appStatusBanner', 'appStatusIcon',
  'appStatusMessage', 'appStatusRetryBtn', 'mainLoader',
  'monthlyChart', 'monthlyChartEmpty', 'dailyChart', 'dailyChartEmpty',
  'totalCost', 'avgMonthlyCost', 'avgMonthlyConsumption', 'avgDailyConsumption',
  'recentDaysData', 'detailModal', 'modalCloseBtn', 'tableStats',
].forEach(getEl);
getEl('appStatusBanner').classList.add('hidden');
getEl('appStatusRetryBtn').classList.add('hidden');

const storage = new Map();
const fetchCalls = [];
let mockFetchImpl = null;

const sandbox = {{
  console: {{ log() {{}}, warn() {{}}, error() {{}} }},
  Intl,
  Math,
  Date,
  Number,
  String,
  Array,
  Object,
  Set,
  Map,
  RegExp,
  JSON,
  Promise,
  Error,
  isNaN,
  parseInt,
  parseFloat,
  encodeURIComponent,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
  requestAnimationFrame: (cb) => {{ cb(performance.now()); return 1; }},
  cancelAnimationFrame: () => {{}},
  performance: {{ now: () => 1000 }},
  localStorage: {{
    getItem: (k) => storage.has(k) ? storage.get(k) : null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  }},
  matchMedia: () => ({{ matches: true }}),
  innerWidth: 375,
  location: {{ pathname: '/npc-monitor/', href: 'http://localhost/npc-monitor/' }},
  document: {{
    body: Object.assign(makeEl('body', 'body'), {{ setAttribute() {{}}, removeAttribute() {{}}, getAttribute() {{ return 'dark-gradient'; }} }}),
    getElementById: (id) => getEl(id),
    querySelector: (sel) => {{
      if (sel === '.billing-cycle-info span') return getEl('billingCycleInfoSpan');
      return null;
    }},
    querySelectorAll: () => [],
    createElement: (tag) => makeEl('', tag),
    addEventListener: () => {{}},
    removeEventListener: () => {{}},
  }},
  fetch: (url) => {{
    fetchCalls.push(url);
    return mockFetchImpl(url);
  }},
}};
sandbox.window = sandbox;
vm.createContext(sandbox);

for (const f of ['data.js', 'charts.js', 'ui.js', 'main.js']) {{
  const code = fs.readFileSync(path.join(jsDir, f), 'utf8');
  vm.runInContext(code, sandbox, {{ filename: f }});
}}

async function run() {{
  const fmt = sandbox.VNFormat;
  const results = {{}};

  // 1) VNFormat
  results.vnformat = {{
    n1: fmt.number(202.9, 1, 1),
    n2: fmt.kwh(378.17, 2),
    v1: fmt.vnd(546035),
    s1: fmt.signed(-0.5, 1),
    s2: fmt.signed(0.5, 1),
    s3: fmt.signed(-0.00001, 1),
  }};

  // 2) Year select sync
  const ui = new sandbox.UIManager();
  ui.populateYearSelect([2026, 2025], 2026);
  const ys = getEl('yearSelect');
  results.yearSync2026 = {{
    value: ys.value,
    labels: ys.options.map(o => o.textContent),
  }};
  ui.populateYearSelect([2026, 2025], null);
  results.yearSyncAll = ys.value;

  // 3) Trend data: filterYear 2025 không được gán nhầm Kỳ này của 2026;
  // thẻ thứ 4 vẫn có hasPrevComparison=true khi truyền đủ 5 tháng.
  const dm = new sandbox.DataManager();
  dm.currentAccount = 'PD1300999999';
  dm.serverBillingCycles['PD1300999999'] = {{ startDay: 1, type: 'calendar' }};
  dm.monthlyData = {{ SanLuong: [], TienDien: [] }};
  dm.currentPeriodData = {{
    has_data: true,
    thang: 12,
    nam: 2026,
    tieu_thu_kwh: 229.9,
    tien_dien: 546035,
    so_ngay: 18,
  }};
  dm.dailyData = [
    {{ 'Ngày': '15-12-2025', 'Điện tiêu thụ (kWh)': 12, 'Tiền điện (VND)': 30000 }},
    {{ 'Ngày': '15-11-2025', 'Điện tiêu thụ (kWh)': 10, 'Tiền điện (VND)': 25000 }},
    {{ 'Ngày': '15-10-2025', 'Điện tiêu thụ (kWh)': 11, 'Tiền điện (VND)': 27000 }},
    {{ 'Ngày': '15-09-2025', 'Điện tiêu thụ (kWh)': 9, 'Tiền điện (VND)': 22000 }},
    {{ 'Ngày': '15-08-2025', 'Điện tiêu thụ (kWh)': 8, 'Tiền điện (VND)': 20000 }},
  ];
  const months2025 = dm.getUniqueMonths(2025);
  const trend4 = dm.calculateTrendData(months2025.slice(0, 4), months2025);
  const trend5 = dm.calculateTrendData(months2025, months2025);
  results.trendCheck = {{
    firstIsCurrent: trend4[0].isCurrentPeriod,
    firstCost: trend4[0].monthlyCost,
    fourthHasPrev: trend4[3].hasPrevComparison,
    fifthHasPrev: trend5[4].hasPrevComparison,
  }};

  // 4) renderSummaryContainer
  ui.renderSummaryContainer(trend4);
  const cardsHtml = getEl('summaryContainer').children.map(c => c.innerHTML).join('\\n');
  results.summaryHtml = {{
    hasUnit: cardsHtml.includes('kWh/ngày'),
    hasBaseline: cardsHtml.includes('so với kỳ trước'),
    hasVnComma: cardsHtml.includes('12,0'),
    hasOldEn: cardsHtml.includes('Min:') || cardsHtml.includes('Max:') || cardsHtml.includes('Avg:'),
    hasUndefinedVar: cardsHtml.includes('var(--text-'),
    hasMonthYearData: getEl('summaryContainer').children[0].dataset.monthYear,
  }};

  // 5) handleMonthlyChartClick & handleSummaryCardClick
  const app = Object.create(sandbox.ElectricityApp.prototype);
  app.dataManager = dm;
  app.uiManager = ui;
  app.chartManager = {{
    monthlyChart: {{ data: {{ labels: ['Tháng 5-2025'] }} }},
    createDailyChart() {{}},
    destroyCharts() {{}},
  }};
  app.currentYear = null;
  let capturedMonth = null;
  dm.dailyData.push({{ 'Ngày': '10-05-2025', 'Điện tiêu thụ (kWh)': 7, 'Tiền điện (VND)': 18000 }});
  app.renderDailyChartWithData = (arr) => {{ capturedMonth = arr.map(r => r['Ngày']); }};
  app.handleMonthlyChartClick(null, [{{ index: 0 }}]);
  results.chartClickDates = capturedMonth;

  capturedMonth = null;
  app.currentYear = 2025;
  app.handleSummaryCardClick({{ id: 'summary-month-0', dataset: {{ monthYear: '11-2025' }} }});
  results.summaryCardClickDates = capturedMonth;

  // 6) loadDataForAccount gọi song song 3 API & hiện banner khi HTTP 500
  fetchCalls.length = 0;
  let resolvers = [];
  mockFetchImpl = (url) => new Promise((resolve) => {{
    resolvers.push({{ url, resolve }});
  }});
  const loadPromise = dm.loadDataForAccount('PD1300999999');
  results.parallelCountBeforeResolve = fetchCalls.length;
  resolvers.forEach(r => {{
    if (r.url.includes('/monthly/')) r.resolve({{ ok: true, status: 200, json: async () => ({{ SanLuong: [], TienDien: [] }}) }});
    else if (r.url.includes('/daily/')) r.resolve({{ ok: true, status: 200, json: async () => [] }});
    else r.resolve({{ ok: true, status: 200, json: async () => ({{ has_data: false }}) }});
  }});
  await loadPromise;

  // Lỗi HTTP 500 qua ElectricityApp.loadDataForAccount
  app.uiManager.showLoader = () => {{}};
  getEl('accountSelect').value = 'PD1300999999';
  mockFetchImpl = async () => ({{ ok: false, status: 500, json: async () => ({{ error: 'boom' }}) }});
  await app.loadDataForAccount();
  results.errorBanner = {{
    hidden: getEl('appStatusBanner').classList.contains('hidden'),
    hasRetry: !getEl('appStatusRetryBtn').classList.contains('hidden'),
    message: getEl('appStatusMessage').textContent,
  }};

  console.log(JSON.stringify(results));
}}

run().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""
        res = _run_node(script)

        # 1) VNFormat
        self.assertEqual(
            res["vnformat"],
            {
                "n1": "202,9",
                "n2": "378,17",
                "v1": "546.035",
                "s1": "-0,5",
                "s2": "+0,5",
                "s3": "0,0",
            },
        )
        # 2) Year select sync
        self.assertEqual(res["yearSync2026"]["value"], "2026")
        self.assertIn("Năm 2026", res["yearSync2026"]["labels"])
        self.assertEqual(res["yearSyncAll"], "all")
        # 3) Trend data
        self.assertFalse(res["trendCheck"]["firstIsCurrent"])
        self.assertEqual(res["trendCheck"]["firstCost"], 30000)
        self.assertTrue(res["trendCheck"]["fourthHasPrev"])
        self.assertFalse(res["trendCheck"]["fifthHasPrev"])
        # 4) Summary HTML
        self.assertTrue(res["summaryHtml"]["hasUnit"])
        self.assertTrue(res["summaryHtml"]["hasBaseline"])
        self.assertTrue(res["summaryHtml"]["hasVnComma"])
        self.assertFalse(res["summaryHtml"]["hasOldEn"])
        self.assertFalse(res["summaryHtml"]["hasUndefinedVar"])
        self.assertEqual(res["summaryHtml"]["hasMonthYearData"], "12-2025")
        # 5) Clicks
        self.assertEqual(res["chartClickDates"], ["10-05-2025"])
        self.assertEqual(res["summaryCardClickDates"], ["15-11-2025"])
        # 6) Parallel fetch & error banner
        self.assertEqual(res["parallelCountBeforeResolve"], 3)
        self.assertFalse(res["errorBanner"]["hidden"])
        self.assertTrue(res["errorBanner"]["hasRetry"])
        self.assertIn("PD1300999999", res["errorBanner"]["message"])


if __name__ == "__main__":
    unittest.main()
