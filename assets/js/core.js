let PORTFOLIO_UPDATED_TEXT = '';   // nhãn "Cập nhật lúc …" của dữ liệu danh mục (tab Tin tức có nhãn riêng)

// Nhận định AI cho tab Tổng quan (data/overview_ai.json do overview_ai.py tạo) — không bắt buộc, thiếu thì không hiện khối này.
let OVERVIEW_AI = null;
async function loadOverviewAi() {
  try {
    const r = await fetch('data/overview_ai.json?_=' + Date.now());
    OVERVIEW_AI = r.ok ? await r.json() : null;
  } catch (e) { OVERVIEW_AI = null; }
}

let PORTFOLIO_DATA = null;          // data.json đã tải (dùng để biết mã đang giữ)
async function loadData() {
  try {
    const aiLoading = loadOverviewAi();
    const res = await fetch('data/data.json?_=' + Date.now());
    if (!res.ok) throw new Error('not found');
    const json = await res.json();
    await aiLoading;
    PORTFOLIO_DATA = json;
    render(json);
  } catch (e) {
    document.getElementById('pageTabs').style.display = 'none';
    document.getElementById('page-table').style.display = 'none';
    document.getElementById('page-overview').classList.add('active');
    document.getElementById('page-overview').innerHTML = `
      <div class="empty">
        Chưa có dữ liệu.<br><br>
        Chạy workflow lần đầu (tab <b>Actions</b> → <b>Update Portfolio</b> → <b>Run workflow</b>)
        để tạo file <code>data/data.json</code>.
      </div>`;
    document.getElementById('updated').textContent = '';
  }
}

function fmtVND(n) {
  return new Intl.NumberFormat('vi-VN').format(Math.round(n)) + ' đ';
}
// Định dạng số thống nhất kiểu Việt Nam: dấu chấm ngăn nghìn, dấu phẩy thập phân.
// Mọi số hiển thị cho người xem (giao diện, tooltip, trục biểu đồ) đều đi qua các hàm này.
function fmtDec(n, d = 2) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return new Intl.NumberFormat('vi-VN', { minimumFractionDigits: d, maximumFractionDigits: d }).format(n);
}
function fmtPct(n) {            // n là tỉ lệ (0.05 → +5,00%), có dấu +
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return (n >= 0 ? '+' : '') + fmtDec(n * 100, 2) + '%';
}
function fmtPctPts(v) {         // v đã là đơn vị % (5 → +5,00%), dùng cho trục/tooltip biểu đồ
  return (v >= 0 ? '+' : '') + fmtDec(v, 2) + '%';
}

// Điểm AI thấy cần chú ý ở tab Vĩ mô / Tin tức; quá 3 ngày thì coi là cũ, không hiện
const OV_ALERT_MAX_AGE = 3 * 864e5;
const OV_ALERT_TABS = { macro: 'Vĩ mô & hàng hoá', news: 'Tin tức' };
function overviewAlertsHtml(ai) {
  const list = (ai.alerts || []).filter(a => OV_ALERT_TABS[a.tab]);
  if (!list.length || !(Date.now() - Date.parse(ai.generated_at) < OV_ALERT_MAX_AGE)) return '';
  return `<div class="ov-alerts">${list.map(a => `
    <button type="button" class="ov-alert" data-alert-tab="${a.tab}"><b>${escHtml(a.title)}</b><span>${escHtml(a.text)}</span><em>Xem ${OV_ALERT_TABS[a.tab]} →</em></button>`).join('')}
    <small>AI rà lúc ${escHtml(updatedWhen(ai.generated_at))}</small></div>`;
}
function openAlertTab(tab) {
  if (tab === 'news') { location.hash = 'news'; return; }
  mktState.subTab = 'macro';
  savePref(PREFS_KEY_MKT_SUB, 'macro');
  location.hash = 'market';
}

function overviewAiHtml(ai) {
  if (!ai || !ai.headline || !ai.summary) return '';
  const cls = { 'Tốt': 'good', 'Ổn': 'warn', 'Cảnh báo': 'bad' };
  const badge = t => `<span class="co-badge ${cls[t] || 'warn'}">${escHtml(t)}</span>`;
  const points = (ai.points || []).map(p => `
    <div class="ov-ai-pt">
      <div class="h">${badge(p.tone)}<span>${escHtml(p.label)}</span></div>
      <div>${escHtml(p.text)}</div>
    </div>`).join('');
  const watch = (ai.watch || []).length
    ? `<div class="ov-ai-pt ov-ai-watch"><div class="h"><span style="text-transform:uppercase;font-size:11.5px;color:var(--muted)">Cần theo dõi</span></div>
         <ul class="co-list watch">${ai.watch.map(x => `<li>${escHtml(x)}</li>`).join('')}</ul></div>`
    : '';
  return `
    <div class="hero-ai" id="ovAi">
      <button type="button" class="hero-ai-btn" aria-expanded="false">
        <span class="ttl">Nhận định AI</span>${badge(ai.tone)}
        <span class="hd">${escHtml(ai.headline)}</span>
        <span class="caret">Chi tiết ▾</span>
      </button>
      ${overviewAlertsHtml(ai)}
      <div class="hero-ai-body">
        <p class="ov-ai-sum">${escHtml(ai.summary)}</p>
        ${(points || watch) ? `<div class="ov-ai-detail">${points}${watch}</div>` : ''}
      </div>
    </div>`;
}

function render(json) {
  const s = json.summary || {};
  const hist = json.history || [];
  const events = json.events ?? [];
  setTableStockCodes(json.stock_codes ?? []);
  const pos = json.positions ?? { as_of_date: null, items: [] };

  PORTFOLIO_UPDATED_TEXT = 'Cập nhật lúc ' + String(s.last_updated || '—').replace(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d:\d\d).*/, '$4 ngày $3/$2/$1');
  setUpdatedLabel();

  const crClass = (s.cumulative_return ?? 0) >= 0 ? 'pos' : 'neg';
  const arr = n => n > 0 ? '▲' : n < 0 ? '▼' : '–';

  const ovAi = overviewAiHtml(OVERVIEW_AI);
  document.getElementById('page-overview').innerHTML = `
    <div class="ov">
    <div class="hero span2" id="heroCard">
      <div class="hero-top">
        <div class="hero-main">
          <div class="hero-lbl">Tổng giá trị danh mục</div>
          <div class="hero-value">${fmtVND(s.portfolio_value ?? 0)}</div>
        </div>
        <div class="hero-stats">
          <div class="hero-stat" data-tip="${tipKey('profit')}" tabindex="0">
            <span class="lbl">Tích lũy</span>
            <span class="v ${(s.profit_total ?? 0) >= 0 ? 'pos' : 'neg'}"><span class="ar">${arr(s.profit_total ?? 0)}</span>${(s.profit_total ?? 0) > 0 ? '+' : ''}${fmtVND(s.profit_total ?? 0)}</span>
          </div>
          <div class="hero-stat" data-tip="${tipKey('cr')}" tabindex="0">
            <span class="lbl">% Tích lũy</span>
            <span class="v ${crClass}"><span class="ar">${arr(s.cumulative_return ?? 0)}</span>${fmtPct(s.cumulative_return ?? 0)}</span>
          </div>
        </div>
      </div>
      ${ovAi}
    </div>

    <div class="chart-panel" id="perfPanel">
      <div class="chart-title">
        <span>Biểu đồ hiệu suất</span>
        <span class="legend" id="chartLegend">
          <span><span class="dot" id="perfDot" style="background:var(--primary)"></span>Danh mục</span>
          <span id="vniLegendItem" role="button" tabindex="0" aria-pressed="true" title="Bấm để ẩn/hiện đường VNINDEX"><span class="dot" style="background:var(--line-vni)"></span>VNINDEX</span>
          <span id="cashLegend" style="display:none; gap:16px;">
            <span title="Tiền mua cổ phiếu (D): vốn đưa thêm vào danh mục"><span class="dot" style="background:#60a5fa"></span>Vốn vào (D)</span>
            <span title="Tiền bán cổ phiếu (W): vốn rút ra khỏi danh mục"><span class="dot" style="background:#b79cff"></span>Vốn ra (W)</span>
          </span>
        </span>
      </div>
      <div class="chart-controls">
        <select class="year-select" id="metricSeg">
          <option value="value">Giá trị (đ)</option>
          <option value="pct">% Tích lũy</option>
          <option value="profit">Tích lũy (đ)</option>
          <option value="dd">Drawdown (%)</option>
        </select>
        <select class="year-select" id="typeSeg">
          <option value="candle">Nến</option>
          <option value="line">Đường</option>
        </select>
        <select class="year-select" id="tfSeg">
          <option value="D">Ngày</option>
          <option value="W">Tuần</option>
          <option value="M">Tháng</option>
          <option value="Q">3 tháng</option>
          <option value="H">6 tháng</option>
          <option value="Y">Năm</option>
        </select>
      </div>
      <div class="chart-wrap">
        <div id="chartContainer"></div>
        <div class="chart-tooltip" id="chartTooltip"></div>
      </div>
    </div>

    <div class="chart-panel">
      <div class="chart-title">
        <span>Rủi ro &amp; hiệu suất</span>
        <select class="year-select" id="riskPeriodSelect"></select>
      </div>
      <div class="grid" style="margin-bottom:0;" id="riskGrid"></div>
    </div>

    <div class="chart-panel side-panel" id="sidePanel">
    <div class="side-sec" id="allocPanel">
      <div class="chart-title">
        <span>Phân bổ danh mục</span>
        <select class="year-select" id="allocView">
          <option value="donut">Hiện tại</option>
          <option value="area">Theo thời gian</option>
        </select>
      </div>
      <div class="chart-controls" id="allocControls" style="display:none">
        <select class="year-select" id="allocMetric">
          <option value="value">Giá trị (đ)</option>
          <option value="pct">Tỷ trọng (%)</option>
        </select>
        <select class="year-select" id="allocTf">
          <option value="D">Ngày</option>
          <option value="W">Tuần</option>
          <option value="M">Tháng</option>
          <option value="Q">3 tháng</option>
          <option value="H">6 tháng</option>
          <option value="Y">Năm</option>
        </select>
      </div>
      <div class="alloc" id="allocWrap"></div>
      <div class="alloc-area" id="allocArea" style="display:none"></div>
    </div>


    <div class="side-sec" id="positionsPanel">
      <div class="table-title">
        <span>Cổ phiếu đang nắm giữ</span>
        <span class="table-hint">${pos.as_of_date ? 'Tính đến ' + fmtDate(pos.as_of_date) : ''}</span>
      </div>
      <div id="positionsTableWrap"></div>
    </div>
    </div>
    </div>
  `;

  document.getElementById('page-table').innerHTML = `
    <div class="table-panel">
      <div class="table-title">
        <span>Số liệu chi tiết (${hist.length} phiên)</span>
        <span class="table-hint">Cuộn dọc để xem thêm · ô giống nhau theo tháng/năm được gộp</span>
      </div>
      <div class="table-scroll" id="dataTableWrap"></div>
    </div>
  `;

  const ovAiEl = document.getElementById('ovAi');
  const ovAiBtn = ovAiEl && ovAiEl.querySelector('.hero-ai-btn');
  if (ovAiBtn) ovAiBtn.addEventListener('click', () => {
    const on = ovAiEl.classList.toggle('open');
    ovAiBtn.setAttribute('aria-expanded', on ? 'true' : 'false');
    const caret = ovAiBtn.querySelector('.caret');
    if (caret) caret.textContent = on ? 'Thu gọn ▴' : 'Chi tiết ▾';
  });

  document.querySelectorAll('[data-alert-tab]').forEach(b => b.addEventListener('click', () => openAlertTab(b.dataset.alertTab)));

  buildTable(hist);
  initPageTabs();
  buildPositionsTable(pos.items ?? [], hist);
  buildAllocation(pos.items ?? []);
  initAllocPanel(json);
  wireRiskPanel(s, hist);

  try {
    initChart(hist, events, s.base_date);
  } catch (e) {
    console.error('Không vẽ được biểu đồ:', e);
    const panel = document.querySelector('.chart-panel .chart-wrap');
    if (panel) {
      panel.innerHTML = '<div style="padding:20px 4px;color:var(--muted);font-size:12px;">Không tải được thư viện biểu đồ. Các số liệu khác vẫn hiển thị bình thường ở trên.</div>';
    }
  }
}

function fmtNum2(n) { return fmtNum(n, 2); }   // vi-VN: dấu phẩy thập phân
function fmtPctPlain(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return fmtDec(n * 100, 2) + '%';
}

// ── BẢNG DỮ LIỆU (gộp ô các cột lặp giá trị theo tháng/năm) ─────────────────
// "w" = độ rộng tương đối của cột, ước theo số ký tự nội dung dài nhất có thể
// xuất hiện (vd "142.900" ~7 ký tự, "70.270.000" ~10 ký tự...). Dùng để chia
// % chiều rộng bảng cho từng cột (xem buildTable) thay vì chia đều 1/20 cho
// tất cả — nhờ vậy cột ngày đủ rộng để không xuống dòng mà các cột số ngắn
// cũng không bị kéo giãn thừa thãi, và tổng bảng luôn vừa khít khung (không
// cần cuộn ngang).
const TABLE_COLS_HEAD = [
  { key: 'date',         label: 'Ngày',    title: '',              cls: '',        w: 10, fmt: v => fmtDate(v) },
];
const TABLE_COLS_TAIL = [
  { key: 'VNINDEX',      label: 'VNINDEX', title: '',              cls: 'g-vni',    w: 8,  fmt: v => fmtNum(v, 2) },
  { key: 'E1',           label: 'E1',      title: '',              cls: 'g-cash',   w: 9,  fmt: v => fmtNum(v, 0) },
  { key: 'W',            label: 'W',       title: '',              cls: 'g-cash',   w: 9,  fmt: v => fmtNum(v, 0) },
  { key: 'E0',           label: 'E0',      title: '',              cls: 'g-cash',   w: 9,  fmt: v => fmtNum(v, 0) },
  { key: 'D',            label: 'D',       title: '',              cls: 'g-cash',   w: 9,  fmt: v => fmtNum(v, 0) },
  { key: 'DR',           label: 'DR',      title: '',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v) },
  { key: 'DR(VNI)',      label: 'DR(VNI)', title: '',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v) },
  { key: 'CR',           label: 'CR',      title: 'cr',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v) },
  { key: 'MR',           label: 'MR',      title: '',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v),  merge: true },
  { key: 'YR',           label: 'YR',      title: '',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v),  merge: true },
  { key: 'YR(VNI)',      label: 'YR(VNI)', title: '',              cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v),  merge: true },
  { key: 'Sharpe',       label: 'Sharpe',  title: 'sharpe',  cls: 'g-stat',   w: 6,  fmt: v => fmtNum(v, 2), merge: true },
  { key: 'MaxDrawdown',  label: 'MDD',     title: 'mdd',  cls: 'g-stat',   w: 7,  fmt: v => fmtPct(v),  merge: true },
];
// Cột mã CK lấy động từ data.json (stock_codes) — không còn cố định 7 mã.
let TABLE_COLS = [...TABLE_COLS_HEAD, ...TABLE_COLS_TAIL];
function setTableStockCodes(codes) {
  const stockCols = (codes || []).map((c, i) => ({
    key: c, label: c, title: '', cls: i % 2 === 0 ? 'g-price' : 'g-cyan', w: 7, fmt: v => fmtNum(v, 0),
  }));
  TABLE_COLS = [...TABLE_COLS_HEAD, ...stockCols, ...TABLE_COLS_TAIL];
}

function fmtNum(n, decimals) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return new Intl.NumberFormat('vi-VN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }).format(n);
}
function fmtDate(s) {
  if (!s) return '—';
  const [y, m, d] = s.split('-');
  return `${d}/${m}/${y}`;
}

// Với mỗi cột "merge", tính rowSpan cho ô đầu mỗi đoạn giá trị liên tiếp giống nhau.
// Cell thuộc đoạn (không phải ô đầu) sẽ có rowSpan = 0, nghĩa là bỏ qua khi render.
function computeRowSpans(rows, key) {
  const n = rows.length;
  const spans = new Array(n).fill(1);
  let i = 0;
  while (i < n) {
    let j = i;
    const v = rows[i][key];
    while (j + 1 < n && rows[j + 1][key] === v) j++;
    spans[i] = j - i + 1;
    for (let k = i + 1; k <= j; k++) spans[k] = 0;
    i = j + 1;
  }
  return spans;
}

function buildTable(hist) {
  const wrap = document.getElementById('dataTableWrap');
  if (!wrap) return;
  if (!hist.length) { wrap.innerHTML = ''; return; }

  // Mới nhất lên trên
  const rows = [...hist].reverse();

  const rowSpanMap = {};
  TABLE_COLS.forEach(col => {
    if (col.merge) rowSpanMap[col.key] = computeRowSpans(rows, col.key);
  });

  // colgroup: chia % chiều rộng bảng theo trọng số "w" của từng cột (xem
  // ghi chú tại TABLE_COLS) để bảng luôn vừa khít 100% khung chứa, không
  // bao giờ cần cuộn ngang trên desktop.
  const totalW = TABLE_COLS.reduce((sum, c) => sum + c.w, 0);
  const colgroup = `<colgroup>${TABLE_COLS.map(c =>
    `<col style="width:${(c.w / totalW * 100).toFixed(3)}%">`
  ).join('')}</colgroup>`;

  const thead = `<tr>${TABLE_COLS.map(c =>
    `<th class="${c.key === 'date' ? 'dt-date' : c.cls}"${c.title ? ` data-tip="${tipKey(c.title)}" tabindex="0"` : ''}>${c.label}</th>`
  ).join('')}</tr>`;

  const bodyRows = rows.map((r, i) => {
    const cells = TABLE_COLS.map(c => {
      if (c.merge) {
        const span = rowSpanMap[c.key][i];
        if (span === 0) return '';
        const rs = span > 1 ? ` rowspan="${span}"` : '';
        return `<td class="${c.cls}"${rs}>${c.fmt(r[c.key])}</td>`;
      }
      const cls = c.key === 'date' ? 'dt-date' : c.cls;
      return `<td class="${cls}">${c.fmt(r[c.key])}</td>`;
    }).join('');
    return `<tr>${cells}</tr>`;
  }).join('');

  wrap.innerHTML = `<table class="dtable">${colgroup}<thead>${thead}</thead><tbody>${bodyRows}</tbody></table>`;
}

// ── PHÂN BỔ DANH MỤC (bảng gọn trên tab Tổng quan) ──────────────────────────
function buildPositionsTable(items, hist = []) {
  const wrap = document.getElementById('positionsTableWrap');
  if (!wrap) return;
  if (!items.length) {
    wrap.innerHTML = '<div style="padding:12px 4px;color:var(--muted);font-size:13px;">Chưa có cổ phiếu nào đang nắm giữ.</div>';
    return;
  }
  // Lãi/lỗ chưa chốt = giá trị thị trường − vốn (giá vốn bình quân gồm phí mua, tính từ sổ lệnh DNSE).
  const pnlHtml = (pnl, pct) => {
    if (pnl == null) return '';
    return `<span class="${pnl >= 0 ? 'pos' : 'neg'}">${pnl > 0 ? '+' : ''}${fmtVND(pnl)}${pct != null ? ' (' + fmtPct(pct) + ')' : ''}</span>`;
  };
  const withCost = items.filter(p => p.cost != null && p.pnl != null);
  let summary = '';
  if (withCost.length) {
    const totCost = withCost.reduce((t, p) => t + p.cost, 0);
    const totPnl = withCost.reduce((t, p) => t + p.pnl, 0);
    summary = `
      <div class="pnl-sum">
        <div><small>Tổng vốn</small><b>${fmtVND(totCost)}</b></div>
        <div><small>Lãi/lỗ chưa chốt</small><b>${pnlHtml(totPnl, totCost ? totPnl / totCost : null)}</b></div>
      </div>`;
  }
  const rows = [...items].sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0)).map((p, i) => {
    const costLine = `<small>Vốn TB ${p.avg_cost != null ? fmtNum(p.avg_cost, 0) : '—'}</small>`;
    return `
    <div class="hold">
      <div class="hold-top">
        <div class="hold-id"><b>${p.symbol ?? '—'}</b><small>${p.sector ?? '—'} · ${fmtNum(p.qty, 0)} × ${fmtNum(p.price, 0)}</small>${costLine}</div>
        ${sparkline(p.symbol, hist)}
        <div class="hold-val"><b>${fmtPctPlain(p.weight)}</b><small>${p.value != null ? fmtVND(p.value) : '—'}</small>${p.pnl != null ? `<small class="pnl">${pnlHtml(p.pnl, p.pnl_pct)}</small>` : ''}</div>
      </div>
      <div class="bar"><i style="width:${Math.min(100, (p.weight ?? 0) * 100).toFixed(1)}%;background:${ALLOC_COLORS[i % ALLOC_COLORS.length]}"></i></div>
    </div>`;
  }).join('');
  wrap.innerHTML = `${summary}<div class="holds">${rows}</div>`;
}


// ── PHÂN BỔ THEO THỜI GIAN: biểu đồ vùng xếp chồng (SVG) ────────────────────
function periodKeyOf(dateStr, tf) {
  if (tf === 'D') return dateStr;
  const d = new Date(dateStr + 'T00:00:00');
  if (tf === 'M') return dateStr.slice(0, 7) + '-01';
  if (tf === 'Q') return `${d.getFullYear()}-${String(Math.floor(d.getMonth() / 3) * 3 + 1).padStart(2, '0')}-01`;
  if (tf === 'H') return `${d.getFullYear()}-${d.getMonth() < 6 ? '01' : '07'}-01`;
  if (tf === 'Y') return `${d.getFullYear()}-01-01`;
  const monday = new Date(d);
  monday.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return monday.toISOString().slice(0, 10);
}
function allocLabel(key, tf, full) {
  const [y, m, d] = key.split('-');
  if (tf === 'Y') return y;
  if (tf === 'M' || tf === 'Q' || tf === 'H') return full ? `Tháng ${m}/${y}` : `${m}/${y}`;
  return full ? `${d}/${m}/${y}` : `${d}/${m}`;
}
function fmtCompactVND(v) {
  if (v >= 1e9) return (v / 1e9).toFixed(v >= 1e10 ? 0 : 1).replace('.', ',') + ' tỷ';
  if (v >= 1e6) return (v / 1e6).toFixed(v >= 1e7 ? 0 : 1).replace('.', ',') + ' tr';
  if (v >= 1e3) return Math.round(v / 1e3) + 'k';
  return String(Math.round(v));
}
function niceMax(v) {
  if (!(v > 0)) return 1;
  const mag = Math.pow(10, Math.floor(Math.log10(v))), f = v / mag;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag;
}
// Số lượng nắm giữ theo ngày: ưu tiên json.holdings (backend), nếu chưa có thì cộng dồn từ events.
function holdingsByDate(json) {
  const hist = json.history || [], codes = json.stock_codes || [];
  const map = new Map();
  if (Array.isArray(json.holdings) && json.holdings.length) {
    json.holdings.forEach(h => map.set(h.date, h));
    return map;
  }
  const evs = [...(json.events || [])].sort((a, b) => a.date.localeCompare(b.date));
  const cur = {}; codes.forEach(c => cur[c] = 0);
  let i = 0;
  hist.forEach(r => {
    while (i < evs.length && evs[i].date <= r.date) {
      [evs[i].stocks, evs[i].corp_stocks].forEach(o => Object.entries(o || {}).forEach(([k, q]) => { cur[k] = (cur[k] || 0) + q; }));
      i++;
    }
    map.set(r.date, { ...cur });
  });
  return map;
}

function initAllocPanel(json) {
  const panel = document.getElementById('allocPanel');
  if (!panel) return;
  const perf = document.getElementById('perfPanel');
  const viewSel = document.getElementById('allocView');
  const metricSel = document.getElementById('allocMetric');
  const tfSel = document.getElementById('allocTf');
  const ctrls = document.getElementById('allocControls');
  const donutBox = document.getElementById('allocWrap');
  const box = document.getElementById('allocArea');
  const hist = json.history || [], codes = json.stock_codes || [];
  const hold = holdingsByDate(json);

  const saved = loadPref(PREFS_KEY_ALLOC) || {};
  const st = {
    view:   ['donut', 'area'].includes(saved.view) ? saved.view : 'donut',
    metric: ['value', 'pct'].includes(saved.metric) ? saved.metric : 'value',
    tf:     ['D', 'W', 'M', 'Q', 'H', 'Y'].includes(saved.tf) ? saved.tf : 'D',
  };
  viewSel.value = st.view; metricSel.value = st.metric; tfSel.value = st.tf;

  function series() {
    const byKey = new Map();
    hist.forEach(r => {
      const h = hold.get(r.date) || {};
      const vals = {}; let total = 0;
      codes.forEach(c => { const v = (r[c] || 0) * (h[c] || 0); if (v > 0) { vals[c] = v; total += v; } });
      const key = periodKeyOf(r.date, st.tf);
      byKey.set(key, { key, vals, total });            // lấy giá trị cuối kỳ
    });
    const rows = [...byKey.values()].sort((a, b) => a.key.localeCompare(b.key));
    const last = rows.length ? rows[rows.length - 1].vals : {};
    const peak = {};
    rows.forEach(r => Object.entries(r.vals).forEach(([c, v]) => { peak[c] = Math.max(peak[c] || 0, v); }));
    const syms = Object.keys(peak).sort((a, b) => ((last[b] || 0) - (last[a] || 0)) || (peak[b] - peak[a]));
    return { rows, syms };
  }

  function draw() {
    const { rows, syms } = series();
    if (rows.length < 2 || !syms.length) {
      box.innerHTML = '<div class="alloc-empty">Chưa đủ dữ liệu để vẽ biểu đồ theo thời gian.</div>';
      return;
    }
    const W = Math.max(300, box.clientWidth || 600), H = W < 520 ? 250 : 340;
    const m = { l: 6, r: 58, t: 10, b: 26 };
    const n = rows.length, pct = st.metric === 'pct';
    const x = i => m.l + i * (W - m.l - m.r) / (n - 1);
    const maxTotal = Math.max(...rows.map(r => r.total));
    const ymax = pct ? 100 : niceMax(maxTotal * 1.02);
    const y = v => H - m.b - v / ymax * (H - m.t - m.b);
    const val = (r, c) => pct ? (r.total ? (r.vals[c] || 0) / r.total * 100 : 0) : (r.vals[c] || 0);

    const base = rows.map(() => 0);
    let paths = '';
    syms.forEach((c, k) => {
      const lower = base.slice();
      const upper = rows.map((r, i) => lower[i] + val(r, c));
      const top = upper.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' L');
      const bot = lower.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse().join(' L');
      const col = ALLOC_COLORS[k % ALLOC_COLORS.length];
      paths += `<path d="M${top} L${bot} Z" fill="${col}" fill-opacity=".82"/>` +
               `<path d="M${top}" fill="none" stroke="${col}" stroke-width="1.4"/>`;
      upper.forEach((v, i) => { base[i] = v; });
    });

    let grid = '';
    for (let t = 0; t <= 4; t++) {
      const v = ymax * t / 4, yy = y(v);
      grid += `<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" stroke="#1f1e28"/>` +
              `<text x="${W - m.r + 8}" y="${yy + 4}" fill="#8d88a3" font-size="11">${pct ? Math.round(v) + '%' : fmtCompactVND(v)}</text>`;
    }
    const nl = Math.min(n, W < 520 ? 4 : 7);
    let xl = '';
    for (let t = 0; t < nl; t++) {
      const i = nl === 1 ? 0 : Math.round(t * (n - 1) / (nl - 1));
      xl += `<text x="${x(i)}" y="${H - 7}" fill="#8d88a3" font-size="11" text-anchor="${t === 0 ? 'start' : t === nl - 1 ? 'end' : 'middle'}">${allocLabel(rows[i].key, st.tf, false)}</text>`;
    }
    const legend = syms.map((c, k) =>
      `<span><i class="dot" style="background:${ALLOC_COLORS[k % ALLOC_COLORS.length]}"></i>${c}</span>`).join('');

    box.innerHTML = `
      <div class="area-wrap">
        <svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Phân bổ danh mục theo thời gian">
          ${grid}${paths}${xl}
          <line id="areaCursor" y1="${m.t}" y2="${H - m.b}" stroke="#ece9f5" stroke-opacity=".5" stroke-dasharray="3 3" style="display:none"/>
          <rect id="areaHit" x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent"/>
        </svg>
        <div class="chart-tooltip" id="areaTip"></div>
      </div>
      <div class="area-legend">${legend}</div>`;

    const hit = box.querySelector('#areaHit'), cur = box.querySelector('#areaCursor'), tip = box.querySelector('#areaTip');
    const move = ev => {
      const rect = box.querySelector('svg').getBoundingClientRect();
      const px = (ev.clientX - rect.left) * (W / rect.width);
      const i = Math.max(0, Math.min(n - 1, Math.round((px - m.l) / ((W - m.l - m.r) / (n - 1)))));
      const r = rows[i];
      cur.setAttribute('x1', x(i)); cur.setAttribute('x2', x(i)); cur.style.display = '';
      tip.innerHTML = `<div class="tt-date">${allocLabel(r.key, st.tf, true)}</div>` +
        [...syms].reverse().map(c => {
          if (!r.vals[c]) return '';
          const k = syms.indexOf(c);
          return `<div class="tt-row"><span class="tt-lbl"><i class="dot" style="background:${ALLOC_COLORS[k % ALLOC_COLORS.length]}"></i> ${c}</span><span>${fmtVND(r.vals[c])} · ${fmtDec(r.vals[c] / r.total * 100, 1)}%</span></div>`;
        }).join('') +
        `<div class="tt-row tt-total"><span class="tt-lbl">Tổng</span><span>${fmtVND(r.total)}</span></div>`;
      tip.style.display = 'block';
      const sx = x(i) * (rect.width / W), tw = tip.offsetWidth;
      tip.style.left = Math.max(4, sx + 14 + tw > rect.width ? sx - tw - 14 : sx + 14) + 'px';
      tip.style.top = '6px';
    };
    hit.addEventListener('pointermove', move);
    hit.addEventListener('pointerleave', () => { tip.style.display = 'none'; cur.style.display = 'none'; });
  }

  function apply() {
    const area = st.view === 'area';
    donutBox.style.display = area ? 'none' : '';
    box.style.display = area ? 'block' : 'none';
    ctrls.style.display = area ? 'flex' : 'none';
    if (area) draw();
    window.dispatchEvent(new Event('resize'));
  }
  const save = () => savePref(PREFS_KEY_ALLOC, { view: st.view, metric: st.metric, tf: st.tf });
  viewSel.addEventListener('change', () => { st.view = viewSel.value; save(); apply(); });
  metricSel.addEventListener('change', () => { st.metric = metricSel.value; save(); draw(); });
  tfSel.addEventListener('change', () => { st.tf = tfSel.value; save(); draw(); });
  if ('ResizeObserver' in window) {
    let lastW = 0;
    new ResizeObserver(() => {
      if (st.view !== 'area') return;
      const w = box.clientWidth;
      if (w && Math.abs(w - lastW) > 2) { lastW = w; draw(); }
    }).observe(box);
  }
  apply();
}

// ── VÒNG PHÂN BỔ, SPARKLINE ───────────────────────────────────────
const ALLOC_COLORS = ['#9181f0','#2ec4e0','#5f8fe6','#e2ac52','#d779a8','#b9a2f5','#6c7be0','#8a859f'];

function buildAllocation(items) {
  const wrap = document.getElementById('allocWrap');
  if (!wrap) return;
  const rows = [...items].filter(p => (p.weight ?? 0) > 0).sort((a, b) => b.weight - a.weight);
  if (!rows.length) {
    wrap.innerHTML = '<div style="color:var(--muted);font-size:13px;padding:24px 0;">Chưa có vị thế nào đang nắm giữ.</div>';
    return;
  }
  let acc = 0;
  const stops = rows.map((p, i) => {
    const from = acc * 100; acc += p.weight;
    return `${ALLOC_COLORS[i % ALLOC_COLORS.length]} ${from.toFixed(2)}% ${(acc * 100).toFixed(2)}%`;
  });
  if (acc < 0.999) stops.push(`#262531 ${(acc * 100).toFixed(2)}% 100%`);
  wrap.innerHTML = `
    <div class="donut" style="background:conic-gradient(${stops.join(',')})">
      <div class="donut-c"><b>${rows.length}</b>mã</div>
    </div>
    <div class="alloc-list">${rows.map((p, i) => `
      <div class="alloc-row">
        <span class="dot" style="background:${ALLOC_COLORS[i % ALLOC_COLORS.length]}"></span>
        <span><b>${p.symbol}</b></span>
        <span class="v">${p.value != null ? fmtVND(p.value) : ''}</span>
        <span>${fmtPctPlain(p.weight)}</span>
      </div>`).join('')}
    </div>`;
}

function sparkline(sym, hist) {
  const pts = hist.slice(-30).map(r => r[sym]).filter(v => typeof v === 'number' && v > 0);
  if (pts.length < 2) return '<span style="color:var(--muted)">—</span>';
  const w = 72, h = 22, min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
  const d = pts.map((v, i) => `${(i / (pts.length - 1) * w).toFixed(1)},${(h - 2 - (v - min) / span * (h - 4)).toFixed(1)}`).join(' ');
  const up = pts[pts.length - 1] >= pts[0];
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="${up ? '#35c78f' : '#ee6470'}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${d}"/></svg>`;
}

// ── RỦI RO & HIỆU SUẤT (dropdown chọn Tất cả / theo từng năm) ──────────────
function riskMetricsForYear(hist, year) {
  // Các cột Beta/Alpha/Volatility/Correlation/Sharpe/MaxDrawdown/XIRR_Year
  // giữ nguyên giá trị suốt cả năm đó trong data.json, nên lấy dòng gần nhất
  // của năm là đủ đại diện cho cả năm.
  let row = null;
  for (const r of hist) {
    if (r.date && r.date.slice(0, 4) === year) row = r;
  }
  if (!row) return null;
  return {
    return_: row.YR, beta: row.Beta, alpha: row.Alpha, volatility: row.Volatility,
    correlation: row.Correlation, sharpe: row.Sharpe,
    maxdrawdown: row.MaxDrawdown, xirr: row.XIRR_Year, profit: row.ProfitYear,
  };
}

function riskMetricsTotal(s) {
  return {
    // Tất cả: lấy CR mới nhất (đã là lợi nhuận tích lũy tính đến hiện tại).
    return_: s.cumulative_return,
    beta: s.beta_total, alpha: s.alpha_total, volatility: s.volatility_total,
    correlation: s.correlation_total, sharpe: s.sharpe_total,
    maxdrawdown: s.max_drawdown_total, xirr: s.xirr_total, profit: s.profit_total,
  };
}


// ── CHÚ THÍCH CHỈ SỐ (hiện khi rê chuột / chạm / focus bàn phím) ───────────
// Ghi đủ tham số ẩn của công thức; các hằng số khớp với update_portfolio.py
// (RISK_FREE_RATE = 4%/năm, TRADING_DAYS = 252, độ lệch chuẩn/phương sai quần thể ddof=0).
const METRIC_INFO = {
  cr:   ['% Tích lũy (CR)', 'Nhân dồn (1 + DR) của mọi phiên từ ngày đầu đến nay, rồi trừ 1.', 'DR = (E1 + W − (E0 + D)) / (E0 + D): lợi suất ngày đã loại nạp (D) và rút (W) tiền.'],
  ret:  ['% Tích lũy', 'Tất cả: lợi suất tích lũy (CR) mới nhất. Theo năm: nhân dồn (1 + DR) của năm đó rồi trừ 1.', 'DR đã loại nạp/rút tiền nên không bị méo bởi dòng tiền.'],
  profit: ['Tích lũy (VNĐ)', 'Giá trị danh mục hiện tại (E1) trừ vốn ròng đã bỏ vào (tổng nạp D − tổng rút W).', 'Theo năm: E1 cuối năm − E1 đầu năm − dòng tiền ròng phát sinh trong năm.'],
  sharpe: ['Sharpe ratio', '(CAGR − rf) / (σ ngày × √252)', 'rf = 4%/năm. CAGR = (1 + lợi suất kỳ)^(252/n) − 1, n = số phiên CÓ VỐN của kỳ (ngày danh mục trống không tính). σ ngày = độ lệch chuẩn quần thể của DR. Cần tối thiểu 20 phiên có vốn, ít hơn hiện “—”. Càng cao càng tốt; < 0 nghĩa là kém hơn lãi suất phi rủi ro.'],
  mdd:  ['Max drawdown', 'Mức giảm sâu nhất từ đỉnh gần nhất: min((CR+1 − đỉnh trước đó) / đỉnh trước đó).', 'Tính trên chuỗi lợi suất tích lũy trong kỳ đang chọn, nên luôn ≤ 0.'],
  xirr: ['XIRR', 'Lãi suất năm hoá làm tổng giá trị hiện tại của mọi dòng tiền bằng 0: Σ CF / (1 + r)^(số ngày / 365) = 0.', 'Nạp (D) mang dấu âm, rút (W) dấu dương; cuối kỳ cộng giá trị danh mục E1 (dương). Theo năm: thêm E1 cuối năm trước (âm), trừ năm đầu tiên. Cần tối thiểu 30 ngày giữa dòng tiền đầu và cuối, ngắn hơn hiện “—” (quy năm quá ngắn thì vô nghĩa). Giải bằng Newton, dự phòng Brent.'],
  alpha: ['Alpha (Jensen)', '(DR trung bình − [rf ngày + β × (VNI trung bình − rf ngày)]) × 252', 'rf ngày = 4% / 252. Là phần lợi suất năm hoá vượt mức CAPM kỳ vọng; dương nghĩa là vượt thị trường sau khi điều chỉnh rủi ro.'],
  beta: ['Beta', 'Cov(DR, DR VNINDEX) / Var(DR VNINDEX)', 'Hiệp phương sai và phương sai quần thể (ddof=0) trên lợi suất ngày. β = 1 biến động cùng thị trường; β < 0 đi ngược thị trường.'],
  vol:  ['Volatility', 'σ ngày của DR × √252', 'Độ lệch chuẩn quần thể (ddof=0), năm hoá bằng 252 phiên, kể cả khi kỳ chọn có số phiên lẻ.'],
  corr: ['Correlation', 'Hệ số tương quan Pearson giữa DR danh mục và DR VNINDEX', 'Từ −1 đến +1: +1 đi cùng chiều hoàn toàn, −1 ngược chiều hoàn toàn, 0 không liên hệ.'],
};
function tipKey(k) {
  const t = METRIC_INFO[k];
  if (!t) return '';
  const esc = x => String(x).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  return esc(JSON.stringify(t));
}
(function initMetricTip() {
  let tip = null, current = null;
  function ensure() {
    if (tip) return tip;
    tip = document.createElement('div');
    tip.className = 'metric-tip'; tip.setAttribute('role', 'tooltip');
    document.body.appendChild(tip);
    return tip;
  }
  function show(el) {
    let t; try { t = JSON.parse(el.getAttribute('data-tip')); } catch (e) { return; }
    if (!Array.isArray(t)) return;
    const box = ensure();
    const esc = x => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;');
    box.innerHTML = `<b>${esc(t[0])}</b><div class="mt-f">${esc(t[1])}</div>` + (t[2] ? `<div class="mt-n">${esc(t[2])}</div>` : '');
    box.style.display = 'block'; current = el;
    const r = el.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    let left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
    let top = r.top - h - 8; if (top < 8) top = r.bottom + 8;
    box.style.left = left + 'px'; box.style.top = top + 'px';
  }
  function hide() { if (tip) tip.style.display = 'none'; current = null; }
  document.addEventListener('mouseover', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el) show(el); else if (current) hide(); });
  document.addEventListener('focusin', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el) show(el); });
  document.addEventListener('focusout', hide);
  document.addEventListener('scroll', hide, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
})();

function renderRiskGrid(m) {
  const grid = document.getElementById('riskGrid');
  if (!grid) return;
  m = m || {};
  const signed = (v, f) => v != null ? f(v) : '—';
  // Thứ tự: nhóm chính (% tích lũy, tích lũy, Sharpe, max drawdown) rồi tới các chỉ số hỗ trợ
  const cards = [
    ['% Tích lũy',   signed(m.return_, fmtPct),        m.return_ == null ? '' : (m.return_ >= 0 ? 'pos' : 'neg'), true,  'ret'],
    ['Tích lũy (VNĐ)', signed(m.profit, fmtVND),         m.profit == null ? '' : (m.profit >= 0 ? 'pos' : 'neg'), true,  'profit'],
    ['Sharpe ratio',  signed(m.sharpe, fmtNum2),        '', true,  'sharpe'],
    ['Max drawdown',  signed(m.maxdrawdown, fmtPct),    'neg', true,  'mdd'],
    ['XIRR',          signed(m.xirr, fmtPct),           m.xirr == null ? '' : (m.xirr >= 0 ? 'pos' : 'neg'), false, 'xirr'],
    ['Alpha',         signed(m.alpha, fmtPct),          m.alpha == null ? '' : (m.alpha >= 0 ? 'pos' : 'neg'), false, 'alpha'],
    ['Beta',          signed(m.beta, fmtNum2),          '', false, 'beta'],
    ['Volatility',    signed(m.volatility, fmtPctPlain), '', false, 'vol'],
    ['Correlation',   signed(m.correlation, fmtNum2),   '', false, 'corr'],
  ];
  grid.innerHTML = cards.map(([lbl, val, cls, key, tk]) => `
    <div class="stat${key ? ' key' : ''}" data-tip="${tipKey(tk)}" tabindex="0">
      <div class="lbl">${lbl} <span class="info" aria-hidden="true">ⓘ</span></div>
      <div class="val ${cls}">${val}</div>
    </div>`).join('');
}

// ── Ghi nhớ lựa chọn hiển thị giữa các lần truy cập (localStorage) ─────────
// Dùng chung 1 tiền tố khoá để dễ quản lý; nếu trình duyệt chặn localStorage
// (chế độ ẩn danh khắt khe...) thì lặng lẽ bỏ qua, trang vẫn hoạt động bình
// thường với giá trị mặc định.
const MKT_MIN_SECRET_LEN = 4;    // phải khớp MIN_SECRET_LEN của Worker (worker/src/index.js)
// ── CẤU HÌNH BIỂU ĐỒ DÙNG CHUNG (lightweight-charts) ───────────────────────
// Một nguồn duy nhất cho giao diện mọi biểu đồ: font, lưới, viền trục, crosshair nét đứt, màu tăng/giảm.
// Lấy theo biểu đồ cổ phiếu ở tab Thị trường; biểu đồ Danh mục, Vĩ mô, Cổ phiếu đều gọi baseChartOptions()
// rồi chỉ ghi đè phần riêng. Muốn đổi diện mạo/màu tăng–giảm cả app: sửa ở đây.
const CHART_THEME = {
  up: '#35c78f', down: '#ee6470',
  text: '#908da1', border: '#262531', grid: '#1f1e28',
  crosshair: '#6f6c80', crosshairLabel: '#363443',
  paneHover: 'rgba(145,129,240,.35)',
  font: "'Be Vietnam Pro', system-ui, sans-serif",
};
function chartMerge(a, b) {            // trộn sâu, b ghi đè a (chỉ với object thuần)
  const out = { ...a };
  for (const k of Object.keys(b || {})) {
    const bv = b[k];
    out[k] = (bv && typeof bv === 'object' && !Array.isArray(bv) && a && a[k] && typeof a[k] === 'object')
      ? chartMerge(a[k], bv) : bv;
  }
  return out;
}
function baseChartOptions(overrides) {
  const T = CHART_THEME, LWC = window.LightweightCharts;
  const cross = { style: 3, width: 1, color: T.crosshair, labelBackgroundColor: T.crosshairLabel };
  return chartMerge({
    autoSize: true,
    layout: { background: { color: 'transparent' }, textColor: T.text, attributionLogo: false, fontSize: 12, fontFamily: T.font,
      panes: { separatorColor: T.border, separatorHoverColor: T.paneHover, enableResize: true } },
    grid: { vertLines: { color: T.grid }, horzLines: { color: T.grid } },
    rightPriceScale: { borderColor: T.border },
    timeScale: { borderColor: T.border, rightOffset: 4, timeVisible: false },
    crosshair: { mode: LWC.CrosshairMode.Normal, vertLine: cross, horzLine: cross },
  }, overrides || {});
}

const PREFS_KEY_CHART = 'ptv1.chartPrefs';   // { metric, type, tf }
const PREFS_KEY_RISK  = 'ptv1.riskPeriod';   // 'total' hoặc năm, vd '2026'
const PREFS_KEY_ALLOC = 'ptv1.allocPrefs';   // { view, metric, tf }
const PREFS_KEY_PAGE  = 'ptv1.lastPage';     // tab đang xem lần gần nhất: 'overview' | 'market' | 'news' | 'table' | 'watchlist'

function loadPref(key) {
  try {
    const raw = localStorage.getItem(key);
    return raw != null ? JSON.parse(raw) : null;
  } catch (e) { return null; }
}
function savePref(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* bỏ qua */ }
  prefsTouch(key);   // đánh dấu để đẩy lên Worker (máy tính ⇄ điện thoại)
}

