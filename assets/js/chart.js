// ── Đồng bộ thiết lập giữa các thiết bị (máy tính ⇄ điện thoại) ────────────
// localStorage chỉ nằm trong 1 trình duyệt của 1 thiết bị nên điện thoại không thấy nét vẽ/chỉ báo đã chỉnh ở máy tính.
// Mọi khoá "ptv1.*" (trừ nhóm loại trừ bên dưới) được đẩy lên Cloudflare Worker KV (/api/prefs) theo mã bí mật,
// mỗi khoá kèm mốc thời gian; khoá nào mới hơn thì thắng. Không có Worker/mã bí mật thì mọi thứ vẫn lưu cục bộ như cũ.
const PREFS_META_KEY = 'ptv1.__syncMeta';
const PREFS_NO_SYNC = new Set([
  'ptv1.marketSecret', 'ptv1.workerUrl',          // cấu hình kết nối: mỗi thiết bị tự giữ
  'ptv1.watchlist', 'ptv1.watchlistMeta',          // đã có đồng bộ riêng (/api/watchlist)
  'ptv1.lastPage', 'ptv1.marketSubTab', 'ptv1.marketTicker', 'ptv1.marketStockView',   // vị trí đang xem: mỗi thiết bị khác nhau
  'ptv1.chartPrefs', 'ptv1.allocPrefs', 'ptv1.riskPeriod',   // bố cục tab Danh mục: mỗi thiết bị tự giữ, không để máy khác ghi đè
  'ptv1.newsFilter',
  PREFS_META_KEY,
]);
const prefsSync = { dirty: new Set(), timer: null, state: { kind: 'warn', text: 'Chưa đồng bộ thiết lập' } };

function prefsEligible(k) { return typeof k === 'string' && k.startsWith('ptv1.') && !PREFS_NO_SYNC.has(k); }
function prefsMetaLoad() {
  try { const m = JSON.parse(localStorage.getItem(PREFS_META_KEY) || '{}'); return (m && typeof m === 'object') ? m : {}; }
  catch (e) { return {}; }
}
function prefsMetaSave(m) { try { localStorage.setItem(PREFS_META_KEY, JSON.stringify(m)); } catch (e) { /* bỏ qua */ } }
function prefsCfg() {
  const base = mktWorkerBase(), secret = mktSecret();
  return (base && secret && secret.length >= MKT_MIN_SECRET_LEN) ? { base, secret } : null;
}
function prefsSetState(kind, text) {
  prefsSync.state = { kind, text };
  const el = document.getElementById('prefsSyncBadge');
  if (el) { el.className = 'mkt-badge ' + kind; el.textContent = text; }
}
let prefsClockOffset = 0;   // độ lệch đồng hồ server − client (ms), cập nhật mỗi lần gọi Worker
function prefsNow() { return Date.now() + prefsClockOffset; }
function prefsTouch(key) {
  if (!prefsEligible(key)) return;
  const m = prefsMetaLoad(); m[key] = prefsNow(); prefsMetaSave(m);
  prefsSync.dirty.add(key);
  if (prefsCfg()) { clearTimeout(prefsSync.timer); prefsSync.timer = setTimeout(() => prefsPush(), 1500); }
}
function prefsAllKeys() {
  const ks = [];
  try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (prefsEligible(k)) ks.push(k); } } catch (e) { /* bỏ qua */ }
  return ks;
}
function prefsLocalItems(keys) {
  const m = prefsMetaLoad(), out = {};
  let changed = false;
  for (const k of keys) {
    const raw = localStorage.getItem(k);
    if (raw == null) continue;
    let v; try { v = JSON.parse(raw); } catch (e) { continue; }
    if (!m[k]) { m[k] = prefsNow(); changed = true; }   // dữ liệu có từ trước khi có đồng bộ: coi như mới sửa lúc này
    out[k] = { v, t: m[k] };
  }
  if (changed) prefsMetaSave(m);
  return out;
}
// Áp bản trên Worker vào localStorage khi nó mới hơn bản trên máy; trả về các khoá đã đổi.
function prefsApplyRemote(items) {
  const m = prefsMetaLoad(), changed = [];
  for (const [k, e] of Object.entries(items || {})) {
    if (!prefsEligible(k) || !e || typeof e.t !== 'number') continue;
    if (e.t > (m[k] || 0)) {
      try {
        if (e.v === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(e.v));
        m[k] = e.t; changed.push(k);
      } catch (err) { /* bỏ qua */ }
    }
  }
  if (changed.length) prefsMetaSave(m);
  return changed;
}
async function prefsRequest(cfg, method, body, keepalive) {
  const opts = { method, headers: { 'Authorization': cfg.secret } };
  if (body) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  if (keepalive && opts.body && opts.body.length < 60000) opts.keepalive = true;   // gửi kịp khi tab vừa bị ẩn/đóng
  const t0 = Date.now();
  const res = await mktFetchJson(`${cfg.base}/api/prefs`, opts, 12000);
  if (res && typeof res.now === 'number' && Number.isFinite(res.now)) {
    prefsClockOffset = res.now - Math.round((t0 + Date.now()) / 2);
  }
  return res;
}
function prefsErrText(e) {
  return /404|Not Found/i.test(e.message)
    ? 'Worker chưa có /api/prefs — chạy “npx wrangler deploy” trong thư mục worker'
    : `Lỗi đồng bộ thiết lập (${e.message}) — vẫn lưu trên máy này`;
}
// Xếp hàng các lượt đồng bộ: Worker đọc-gộp-ghi KV không nguyên tử nên 2 PUT chồng nhau có thể làm mất khoá.
let prefsQueue = Promise.resolve();
function prefsQueued(job) {
  const run = prefsQueue.then(job);
  prefsQueue = run.catch(() => {});
  return run;
}
function prefsPush() {
  // tab đang ẩn/đóng: gửi ngay, không chờ hàng đợi
  return document.visibilityState === 'hidden' ? prefsPushNow() : prefsQueued(prefsPushNow);
}
function prefsSyncNow() { return prefsQueued(prefsSyncRun); }
async function prefsPushNow() {
  const cfg = prefsCfg();
  if (!cfg) return [];
  clearTimeout(prefsSync.timer);
  const keys = [...prefsSync.dirty];
  if (!keys.length) return [];
  prefsSync.dirty.clear();
  try {
    const res = await prefsRequest(cfg, 'PUT', { items: prefsLocalItems(keys) }, document.visibilityState === 'hidden');
    const changed = prefsApplyRemote(res.items);
    prefsSetState('ok', 'Đã đồng bộ thiết lập lên Worker');
    return changed;
  } catch (e) {
    keys.forEach(k => prefsSync.dirty.add(k));
    prefsSetState('err', prefsErrText(e));
    return [];
  }
}
// Kéo về → áp bản mới hơn → đẩy lên những khoá chỉ có ở máy này (hoặc mới hơn bản trên Worker).
async function prefsSyncRun() {
  const cfg = prefsCfg();
  if (!cfg) { prefsSetState('warn', 'Chưa nhập mã bí mật — thiết lập chỉ lưu trên máy này'); return []; }
  try {
    const res = await prefsRequest(cfg, 'GET');
    const remote = res.items || {};
    const changed = prefsApplyRemote(remote);
    const local = prefsLocalItems(prefsAllKeys());
    const up = {};
    for (const [k, e] of Object.entries(local)) if (!remote[k] || e.t > remote[k].t) up[k] = e;
    if (Object.keys(up).length) {
      const r2 = await prefsRequest(cfg, 'PUT', { items: up });
      prefsApplyRemote(r2.items);
    }
    // chỉ bỏ đánh dấu khoá đã gửi; khoá sửa trong lúc chờ mạng thì giữ lại để đẩy tiếp
    const meta = prefsMetaLoad();
    for (const k of [...prefsSync.dirty]) if (local[k] && meta[k] === local[k].t) prefsSync.dirty.delete(k);
    if (prefsSync.dirty.size) { clearTimeout(prefsSync.timer); prefsSync.timer = setTimeout(() => prefsPush(), 1500); }
    prefsSetState('ok', `Đã đồng bộ thiết lập (${Object.keys(local).length} mục)`);
    return changed;
  } catch (e) {
    prefsSetState('err', prefsErrText(e));
    return [];
  }
}
// Link mở 1 lần trên điện thoại để nhập sẵn URL Worker + mã bí mật. Nằm sau dấu # nên không gửi lên máy chủ.
function prefsSetupLink() {
  const cfg = prefsCfg();
  if (!cfg) return null;
  const bytes = new TextEncoder().encode(JSON.stringify({ u: cfg.base, s: cfg.secret }));
  let bin = ''; bytes.forEach(b => { bin += String.fromCharCode(b); });
  const b64 = btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return location.origin + location.pathname + '#sync=' + b64;
}
function prefsConsumeSetupLink() {
  const m = /^#sync=([A-Za-z0-9_-]+)$/.exec(location.hash);
  if (!m) return false;
  let ok = false;
  try {
    const bin = atob(m[1].replace(/-/g, '+').replace(/_/g, '/'));
    const cfg = JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, c => c.charCodeAt(0))));
    if (cfg && typeof cfg.s === 'string' && cfg.s.length >= MKT_MIN_SECRET_LEN) {
      if (typeof cfg.u === 'string' && /^https:\/\//.test(cfg.u)) localStorage.setItem(PREFS_KEY_WORKER_URL, cfg.u.replace(/\/+$/, ''));
      if (mktSecret() !== cfg.s.trim()) mktForgetWatchlistSync();   // kho KV khác: lần tới phải gộp, không đẩy đè
      localStorage.setItem(PREFS_KEY_MKT_SECRET, cfg.s);
      ok = true;
    }
  } catch (e) { /* link hỏng: bỏ qua */ }
  try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* bỏ qua */ }   // xoá mã bí mật khỏi thanh địa chỉ/lịch sử
  return ok;
}
// Chạy 1 lần lúc mở trang, trước khi vẽ giao diện (chờ tối đa 3 giây để mạng chậm không làm trang đứng).
async function prefsBootstrap() {
  try {
    prefsConsumeSetupLink();
    try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch (e) { /* bỏ qua */ }
    if (!prefsCfg()) return;
    const job = prefsSyncNow().then(ch => { if (ch.length) mktReloadSyncedPrefs(); return ch; });
    await Promise.race([job, new Promise(r => setTimeout(r, 3000))]);
  } catch (e) { /* bỏ qua */ }
}
// Điện thoại hay tắt tab đột ngột: gửi phần chưa kịp đẩy ngay khi tab bị ẩn.
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden' && prefsSync.dirty.size) prefsPush(); });
window.addEventListener('pagehide', () => { if (prefsSync.dirty.size) prefsPush(); });
window.addEventListener('online', () => { if (prefsSync.dirty.size) prefsPush(); });

function wireRiskPanel(s, hist) {
  const select = document.getElementById('riskPeriodSelect');
  if (!select) return;

  const years = [...new Set(hist.map(r => (r.date || '').slice(0, 4)).filter(Boolean))]
    .sort((a, b) => b.localeCompare(a));

  select.innerHTML = `<option value="total">Tất cả</option>` +
    years.map(y => `<option value="${coreEsc(y)}">${coreEsc(y)}</option>`).join('');

  // Khôi phục lựa chọn kỳ đã xem lần gần nhất (nếu vẫn còn hợp lệ trong danh
  // sách năm hiện có), mặc định "Tất cả" nếu chưa từng chọn hoặc năm đó
  // không còn dữ liệu.
  const saved = loadPref(PREFS_KEY_RISK);
  const initial = (saved === 'total' || years.includes(saved)) ? saved : 'total';
  select.value = initial;

  renderRiskGrid(initial === 'total' ? riskMetricsTotal(s) : riskMetricsForYear(hist, initial));

  select.onchange = () => {
    const v = select.value;
    savePref(PREFS_KEY_RISK, v);
    renderRiskGrid(v === 'total' ? riskMetricsTotal(s) : riskMetricsForYear(hist, v));
  };
}

// ── CHART (TradingView Lightweight Charts) ─────────────────────────────────
function initChart(hist, events, baseDate) {
  if (typeof LightweightCharts === 'undefined' || !hist.length) return;

  // Mốc 0%: thêm điểm xuất phát là phiên liền trước phiên đầu tiên (vd: 30/11), danh mục và VNINDEX đều 0%,
  // để biến động của phiên đầu tiên (01/12) hiện đúng thay vì bị coi là mốc.
  if (baseDate && String(baseDate) < String(hist[0].date)) {
    hist = [{ date: baseDate, E1: hist[0].E1 ?? 0, CR: 0, 'CR(VNI)': 0, D: 0, W: 0, _base: true }, ...hist];
  }

  // 0. Map ngày → sự kiện (gộp sẵn theo ngày ở backend). Mỗi event có "category":
  //    "trade" (mua/bán CP thật, có kèm D/W) — marker mũi tên xanh/đỏ như cũ;
  //    "corporate_action" (CP đổi mà không có tiền: cổ phiếu thưởng/chia tách) —
  //    marker màu vàng (--amber) riêng, xem updateMarkers().
  const eventsByDate = new Map();
  (events || []).forEach(ev => {
    if (!ev || !ev.date) return;
    eventsByDate.set(ev.date, ev);
  });
  function timeToKey(t) {
    if (typeof t === 'string') return t;
    if (t && typeof t === 'object' && 'year' in t) {
      const pad = n => String(n).padStart(2, '0');
      return `${t.year}-${pad(t.month)}-${pad(t.day)}`;
    }
    return String(t);
  }

  // 1. Chuẩn hoá dữ liệu ngày: giá trị danh mục (VNĐ) và % lợi nhuận tích lũy
  // Tích lũy (đ) = giá trị danh mục − vốn ròng đã bỏ vào (tổng nạp D − tổng rút W); điểm mốc luôn = 0.
  let netCapital = 0;
  const daily = hist.map(r => ({
    date: r.date,
    profit: r._base ? 0 : (netCapital += (r.D ?? 0) - (r.W ?? 0), (r.E1 ?? 0) - netCapital),
    value: r.E1 ?? 0,
    pct: (r.CR ?? 0) * 100,
    vniPct: (r['CR(VNI)'] ?? 0) * 100,
  }));

  // Drawdown (%) so với đỉnh gần nhất của đường lợi nhuận tích lũy (đã loại ảnh hưởng nạp/rút).
  function drawdownSeries(getEquity) {
    let peak = -Infinity;
    return daily.map((d, i) => {
      const eq = getEquity(hist[i]);
      if (eq > peak) peak = eq;
      return { time: d.date, value: peak > 0 ? (eq / peak - 1) * 100 : 0 };
    });
  }
  const dailyDD = drawdownSeries(r => 1 + (r.CR ?? 0));
  const dailyVniDD = drawdownSeries(r => 1 + (r['CR(VNI)'] ?? 0));
  // Gộp theo kỳ: lấy mức sụt giảm sâu nhất trong kỳ.
  function aggregateMin(series, tf) {
    if (tf === 'D') return series;
    const g = new Map();
    for (const p of series) {
      const k = periodKey(p.time, tf);
      g.set(k, Math.min(g.has(k) ? g.get(k) : 0, p.value));
    }
    return [...g.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([time, value]) => ({ time, value }));
  }

  // 2. Dựng nến kiểu "close-to-close": open = giá đóng phiên trước đó
  //    (data.json chỉ lưu giá trị cuối ngày, không có OHLC thật trong ngày)
  function toOHLC(key) {
    let prev = null;
    return daily.map(d => {
      const close = d[key];
      const open = prev === null ? close : prev;
      prev = close;
      return { time: d.date, open, high: Math.max(open, close), low: Math.min(open, close), close };
    });
  }
  const dailyOHLC = { value: toOHLC('value'), pct: toOHLC('pct'), profit: toOHLC('profit') };
  const dailyVniOHLC = toOHLC('vniPct');

  function periodKey(dateStr, tf) {
    if (tf === 'D') return dateStr;
    const d = new Date(dateStr + 'T00:00:00');
    if (tf === 'M') return dateStr.slice(0, 7) + '-01';
    if (tf === 'Q') {
      const qStartMonth = Math.floor(d.getMonth() / 3) * 3; // 0,3,6,9
      return `${d.getFullYear()}-${String(qStartMonth + 1).padStart(2, '0')}-01`;
    }
    if (tf === 'H') {
      const hStartMonth = d.getMonth() < 6 ? 0 : 6; // 0 hoặc 6
      return `${d.getFullYear()}-${String(hStartMonth + 1).padStart(2, '0')}-01`;
    }
    if (tf === 'Y') return `${d.getFullYear()}-01-01`;
    // tính theo UTC: toISOString() của nửa đêm giờ VN sẽ lùi về Chủ nhật
    const monday = new Date(dateStr + 'T00:00:00Z');
    monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
    return monday.toISOString().slice(0, 10);
  }

  function aggregate(ohlc, tf) {
    if (tf === 'D') return ohlc;
    const groups = new Map();
    for (const c of ohlc) {
      const key = periodKey(c.time, tf);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(c);
    }
    const out = [];
    for (const [key, arr] of groups) {
      out.push({
        time: key,
        open: arr[0].open,
        close: arr[arr.length - 1].close,
        high: Math.max(...arr.map(x => x.high)),
        low: Math.min(...arr.map(x => x.low)),
      });
    }
    out.sort((a, b) => a.time.localeCompare(b.time));
    return out;
  }

  const container = document.getElementById('chartContainer');
  const tooltip = document.getElementById('chartTooltip');
  const vniLegendItem = document.getElementById('vniLegendItem');

  const LWC = LightweightCharts;
  const chart = LWC.createChart(container, baseChartOptions({
    timeScale: { rightOffset: 3 },
    handleScroll: true,
    handleScale: true,
  }));

  // Pane 0: hiệu suất danh mục.
  const candleSeries = chart.addSeries(LWC.CandlestickSeries, {
    upColor: CHART_THEME.up, downColor: CHART_THEME.down, borderVisible: false,
    wickUpColor: CHART_THEME.up, wickDownColor: CHART_THEME.down,
  }, 0);
  const lineSeries = chart.addSeries(LWC.AreaSeries, {
    lineColor: '#2ec4e0', lineWidth: 2,
    topColor: 'rgba(46,196,224,.24)', bottomColor: 'rgba(46,196,224,0)',
    crosshairMarkerBackgroundColor: '#2ec4e0',
  }, 0);
  const vniSeries = chart.addSeries(LWC.LineSeries, { color: '#7d7794', lineWidth: 1.5 }, 0);
  const ddSeries = chart.addSeries(LWC.BaselineSeries, {
    baseValue: { type: 'price', price: 0 }, lineWidth: 2,
    topLineColor: CHART_THEME.down, bottomLineColor: CHART_THEME.down,
    topFillColor1: 'rgba(248,113,113,0)', topFillColor2: 'rgba(248,113,113,0)',
    bottomFillColor1: 'rgba(238,100,112,0.04)', bottomFillColor2: 'rgba(238,100,112,0.36)',
    priceFormat: { type: 'custom', formatter: v => fmtDec(v, 2) + '%' },
    visible: false,
  }, 0);

  // Pane 1: dòng tiền vào/ra danh mục (D = tiền mua, W = tiền bán), tách khỏi lãi/lỗ.
  // Dùng xanh dương/tím thay vì xanh/đỏ vì đây không phải lãi hay lỗ.
  const hasCash = hist.some(r => (r.D || 0) > 0 || (r.W || 0) > 0);
  let cashInSeries = null, cashOutSeries = null;
  if (hasCash) {
    const cashOpts = {
      priceFormat: { type: 'custom', minMove: 1, formatter: v => (v < 0 ? '−' : '') + fmtCompactVND(Math.abs(v)) },
      priceLineVisible: false, lastValueVisible: false,
    };
    cashInSeries  = chart.addSeries(LWC.HistogramSeries, { ...cashOpts, color: '#60a5fa' }, 1);
    cashOutSeries = chart.addSeries(LWC.HistogramSeries, { ...cashOpts, color: '#b79cff' }, 1);
    const panes = chart.panes();
    panes[0].setStretchFactor(5);
    panes[1].setStretchFactor(2);
    cashInSeries.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.12 } });
    container.classList.add('has-cash');
    const cl = document.getElementById('cashLegend');
    if (cl) cl.style.display = 'flex';
  }

  // v5: marker là plugin gắn vào từng series (thay cho series.setMarkers của v4).
  const markerPlugins = new Map([candleSeries, lineSeries, ddSeries].map(sr => [sr, LWC.createSeriesMarkers(sr, [])]));
  function setMk(series, arr) { markerPlugins.get(series).setMarkers(arr); }

  // Khôi phục lựa chọn hiển thị (Giá trị/%, Nến/Đường, khung thời gian) từ
  // lần truy cập gần nhất; chỉ nhận giá trị hợp lệ, còn lại dùng mặc định.
  const savedChartPrefs = loadPref(PREFS_KEY_CHART) || {};
  const state = {
    metric: ['value', 'pct', 'profit', 'dd'].includes(savedChartPrefs.metric) ? savedChartPrefs.metric : 'value',
    type:   ['candle', 'line'].includes(savedChartPrefs.type) ? savedChartPrefs.type : 'candle',
    tf:     ['D', 'W', 'M', 'Q', 'H', 'Y'].includes(savedChartPrefs.tf) ? savedChartPrefs.tf : 'D',
    vni:    savedChartPrefs.vni !== false,   // bật/tắt đường VNINDEX (bấm vào chú giải)
  };

  // Đồng bộ giá trị đang chọn trên 3 dropdown cho khớp với state vừa khôi
  // phục (mặc định HTML luôn chọn option đầu tiên, cần cập nhật lại nếu
  // người dùng lần trước đã chọn khác).
  function syncSelectUI(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = value;
  }
  syncSelectUI('metricSeg', state.metric);
  syncSelectUI('typeSeg', state.type);
  syncSelectUI('tfSeg', state.tf);

  function currentData() {
    const src = dailyOHLC[state.metric] || dailyOHLC.pct;
    return aggregate(src, state.tf);
  }
  function currentVniData() {
    return aggregate(dailyVniOHLC, state.tf);
  }

  // Gộp sự kiện theo cùng đơn vị thời gian đang hiển thị (Ngày/Tuần/Tháng) để
  // mỗi nến tuần/tháng vẫn hiện đủ thay đổi CP/cashflow diễn ra trong
  // kỳ đó (cộng dồn qty theo mã, cộng dồn cash_in/cash_out).
  function eventsGroupedByTf(tf) {
    if (tf === 'D') return eventsByDate;
    const map = new Map();
    for (const [date, ev] of eventsByDate) {
      const key = periodKey(date, tf);
      if (!map.has(key)) map.set(key, { date: key, stocks: {}, corp_stocks: {}, cash_in: 0, cash_out: 0 });
      const g = map.get(key);
      for (const [sym, qty] of Object.entries(ev.stocks || {})) {
        g.stocks[sym] = (g.stocks[sym] || 0) + qty;
      }
      for (const [sym, qty] of Object.entries(ev.corp_stocks || {})) {
        g.corp_stocks[sym] = (g.corp_stocks[sym] || 0) + qty;
      }
      g.cash_in  += ev.cash_in  || 0;
      g.cash_out += ev.cash_out || 0;
    }
    return map;
  }

  // Cộng dồn D/W theo kỳ đang xem (cùng khoá thời gian với nến). W vẽ âm để nằm dưới trục 0.
  function cashData() {
    const g = new Map();
    for (const r of hist) {
      const d = r.D || 0, w = r.W || 0;
      if (!d && !w) continue;
      const k = periodKey(r.date, state.tf);
      const x = g.get(k) || { d: 0, w: 0 };
      x.d += d; x.w += w; g.set(k, x);
    }
    const keys = [...g.keys()].sort();
    return {
      inn: keys.filter(k => g.get(k).d > 0).map(k => ({ time: k, value: g.get(k).d })),
      out: keys.filter(k => g.get(k).w > 0).map(k => ({ time: k, value: -g.get(k).w })),
    };
  }

  let lastRenderedTimes = [];
  let currentEventsByPeriod = eventsByDate;

  // % Tích lũy tính lại theo khoảng đang xem: nến/điểm đầu tiên nhìn thấy được
  // coi là mốc 0%. Vì CR là lợi suất nhân dồn nên (1+x)/(1+mốc) − 1 mới đúng
  // (không phải x − mốc). Áp dụng cho cả danh mục và VNINDEX, cùng một mốc thời gian.
  let baseIdx = 0;
  function rebasePct(v, base) {
    const d = 1 + base / 100;
    return d > 0 ? ((1 + v / 100) / d - 1) * 100 : v - base;
  }
  function rebaseOHLC(arr, base) {
    return arr.map(c => ({
      time: c.time,
      open: rebasePct(c.open, base), high: rebasePct(c.high, base),
      low: rebasePct(c.low, base), close: rebasePct(c.close, base),
    }));
  }
  // Dữ liệu % đã tính lại, hoặc dữ liệu gốc nếu đang ở chế độ Giá trị.
  function applyPerfData() {
    const ohlc = currentData();
    if (!ohlc.length) return;
    const rebased = state.metric === 'pct';
    const i = Math.min(Math.max(baseIdx, 0), ohlc.length - 1);
    const base = rebased ? ohlc[i].close : 0;
    const baseTime = ohlc[i].time;
    // Các điểm trước mốc 0% để trống ({time} không có giá trị): không vẽ đoạn nối từ
    // ngoài khung nhìn vào, mà vẫn giữ nguyên chỉ số nến nên khung nhìn không bị nhảy.
    const blank = c => rebased && c.time < baseTime;
    const view = rebased ? rebaseOHLC(ohlc, base) : ohlc;
    if (state.type === 'candle') {
      candleSeries.setData(view.map(c => blank(c) ? { time: c.time } : c));
    } else {
      lineSeries.setData(view.map(c => blank(c) ? { time: c.time } : { time: c.time, value: c.close }));
      if (state.metric === 'pct') {
        const vni = currentVniData();
        const vBase = (vni.find(c => c.time === baseTime) || vni[i] || { close: 0 }).close;
        vniSeries.setData(rebaseOHLC(vni, vBase).map(c => blank(c) ? { time: c.time } : { time: c.time, value: c.close }));
      }
    }
  }

  function rebuild() {
    const ohlc = currentData();
    lastRenderedTimes = ohlc.map(c => c.time);
    currentEventsByPeriod = eventsGroupedByTf(state.tf);
    const showDD = state.metric === 'dd';
    const showCandle = !showDD && state.type === 'candle';
    const showVni = showDD || (!showCandle && state.metric === 'pct');

    candleSeries.applyOptions({ visible: showCandle });
    lineSeries.applyOptions({ visible: !showCandle && !showDD });
    ddSeries.applyOptions({ visible: showDD });
    vniSeries.applyOptions({ visible: showVni && state.vni });
    vniLegendItem.style.display = showVni ? 'flex' : 'none';
    vniLegendItem.classList.toggle('off', !state.vni);
    vniLegendItem.setAttribute('aria-pressed', String(state.vni));
    const typeSel = document.getElementById('typeSeg');
    if (typeSel) typeSel.disabled = showDD;
    const perfDot = document.getElementById('perfDot');
    if (perfDot) perfDot.style.background = showDD ? 'var(--coral)' : 'var(--primary)';

    if (showDD) {
      ddSeries.setData(aggregateMin(dailyDD, state.tf));
      vniSeries.setData(aggregateMin(dailyVniDD, state.tf));
    } else {
      baseIdx = 0;      // fitContent bên dưới hiện toàn bộ dữ liệu → mốc 0% là điểm đầu tiên
      applyPerfData();
    }

    candleSeries.applyOptions({
      priceFormat: (state.metric === 'value' || state.metric === 'profit')
        ? { type: 'custom', formatter: v => new Intl.NumberFormat('vi-VN').format(Math.round(v)) }
        : { type: 'custom', formatter: v => fmtDec(v, 2) + '%' },
    });
    lineSeries.applyOptions({ priceFormat: candleSeries.options().priceFormat });

    if (cashInSeries) {
      const c = cashData();
      cashInSeries.setData(c.inn);
      cashOutSeries.setData(c.out);
    }

    updateMarkers();
    chart.timeScale().fitContent();
  }

  // Bấm vào chú giải VNINDEX để ẩn/hiện đường (không dựng lại biểu đồ nên giữ nguyên zoom).
  function toggleVni() {
    state.vni = !state.vni;
    savePref(PREFS_KEY_CHART, { metric: state.metric, type: state.type, tf: state.tf, vni: state.vni });
    const applicable = state.metric === 'dd' || (state.metric === 'pct' && state.type === 'line');
    vniSeries.applyOptions({ visible: applicable && state.vni });
    vniLegendItem.classList.toggle('off', !state.vni);
    vniLegendItem.setAttribute('aria-pressed', String(state.vni));
    tooltip.style.display = 'none';
  }
  vniLegendItem.addEventListener('click', toggleVni);
  vniLegendItem.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleVni(); }
  });

  // Kéo/zoom biểu đồ ở chế độ % → đổi mốc 0% về điểm đầu của khoảng đang xem.
  chart.timeScale().subscribeVisibleLogicalRangeChange(range => {
    if (state.metric !== 'pct' || !range) return;
    const n = lastRenderedTimes.length;
    if (!n) return;
    // Mép trái thật của biểu đồ nằm ở range.from − 0,5 (thư viện tính theo tâm nến).
    // Mốc 0% là nến đầu tiên có tâm nằm trong khung nhìn; các nến trước đó để trống.
    const idx = Math.min(Math.max(Math.ceil(range.from - 0.5 - 1e-6), 0), n - 1);
    if (idx === baseIdx) return;   // chỉ vẽ lại khi mốc thật sự đổi, tránh lặp vô hạn
    baseIdx = idx;
    applyPerfData();
    updateMarkers();
  });

  // ── Marker trên chart, hiện ở mọi khung Ngày/Tuần/Tháng, gộp theo kỳ đang
  //    xem để không bị lệch ngày:
  //    - Mua/bán CP thật (ev.stocks): mũi tên xanh (mua/arrowUp) / đỏ
  //      (bán/arrowDown), như cũ.
  //    - Cổ phiếu thưởng / chia tách (ev.corp_stocks): ô vuông màu vàng
  //      (--amber), để phân biệt với mua/bán thật. ──
  const AMBER = '#e6ac4d';
  function updateMarkers() {
    if (state.metric === 'dd') {
      setMk(candleSeries, []); setMk(lineSeries, []); setMk(ddSeries, []);
      return;
    }
    const activeSeries = state.type === 'candle' ? candleSeries : lineSeries;
    const otherSeries = state.type === 'candle' ? lineSeries : candleSeries;
    setMk(otherSeries, []);

    if (!currentEventsByPeriod || currentEventsByPeriod.size === 0) {
      setMk(activeSeries, []);
      return;
    }
    const validTimes = new Set(lastRenderedTimes);
    const markers = [];
    for (const [key, ev] of currentEventsByPeriod) {
      if (!validTimes.has(key)) continue;
      if (state.metric === 'pct' && key < lastRenderedTimes[baseIdx]) continue;   // điểm trống trước mốc 0%

      Object.entries(ev.stocks || {}).forEach(([symbol, qty]) => {
        if (!qty) return;
        const isBuy = qty > 0;
        markers.push({
          time: key,
          position: isBuy ? 'belowBar' : 'aboveBar',
          color: isBuy ? '#35c78f' : '#ee6470',
          shape: isBuy ? 'arrowUp' : 'arrowDown',
          text: symbol || '',
        });
      });

      // Chia tách CP / cổ tức bằng CP.
      const corpSymbols = Object.entries(ev.corp_stocks || {}).filter(([, qty]) => qty);
      if (corpSymbols.length) {
        markers.push({
          time: key,
          position: 'aboveBar',
          color: AMBER,
          shape: 'square',
          text: corpSymbols.map(([sym]) => sym).join(', '),
        });
      }
    }
    markers.sort((a, b) => a.time.localeCompare(b.time));
    setMk(activeSeries, markers);
  }

  // ── Điều khiển dropdown (Giá trị/%, Nến/Đường, khung thời gian) ──
  function wireSelect(id, stateKey) {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('change', () => {
      state[stateKey] = el.value;
      savePref(PREFS_KEY_CHART, { metric: state.metric, type: state.type, tf: state.tf, vni: state.vni });
      rebuild();
    });
  }
  wireSelect('metricSeg', 'metric');
  wireSelect('typeSeg', 'type');
  wireSelect('tfSeg', 'tf');

  // Nhãn thời gian hiển thị trong tooltip: theo Ngày thì hiện đúng ngày,
  // theo Tuần/Tháng thì hiện cả khoảng/kỳ để không gây hiểu nhầm là chỉ 1 ngày.
  function periodLabel(key, tf) {
    if (tf === 'D') return fmtDate(key);
    if (tf === 'M') {
      const [y, m] = key.split('-');
      return `Tháng ${m}/${y}`;
    }
    if (tf === 'Q') {
      const [y, m] = key.split('-');
      const q = Math.floor((parseInt(m, 10) - 1) / 3) + 1;
      return `Quý ${q}/${y}`;
    }
    if (tf === 'H') {
      const [y, m] = key.split('-');
      const half = parseInt(m, 10) <= 6 ? 1 : 2;
      return `Nửa năm ${half}/${y}`;
    }
    if (tf === 'Y') return `Năm ${key.slice(0, 4)}`;
    const start = new Date(key + 'T00:00:00');
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    const f = d => `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`;
    return `Tuần ${f(start)} - ${f(end)}/${end.getFullYear()}`;
  }

  // ── Crosshair: hiện giá trị tại thời điểm đang trỏ ──
  chart.subscribeCrosshairMove(param => {
    if (!param || !param.time || !param.point) {
      tooltip.style.display = 'none';
      return;
    }
    const activeSeries = state.metric === 'dd' ? ddSeries : (state.type === 'candle' ? candleSeries : lineSeries);
    const d = param.seriesData.get(activeSeries);
    if (!d) { tooltip.style.display = 'none'; return; }

    const isPct = state.metric === 'pct' || state.metric === 'dd';
    const fmt = v => isPct ? fmtPctPts(v) : fmtVND(v);

    let rows = '';
    if (state.metric === 'dd') {
      rows = `<div class="tt-row"><span class="tt-lbl">Drawdown</span><span class="tt-down">${fmtDec(d.value, 2)}%</span></div>`;
      const vd = param.seriesData.get(vniSeries);
      if (vd && state.vni) rows += `<div class="tt-row"><span class="tt-lbl">VNINDEX</span><span>${fmtDec(vd.value, 2)}%</span></div>`;
    } else if (state.type === 'candle') {
      const dir = d.close >= d.open ? 'tt-up' : 'tt-down';
      rows = `
        <div class="tt-row"><span class="tt-lbl">Mở</span><span>${fmt(d.open)}</span></div>
        <div class="tt-row"><span class="tt-lbl">Đóng</span><span class="${dir}">${fmt(d.close)}</span></div>`;
    } else {
      rows = `<div class="tt-row"><span class="tt-lbl">${state.metric === 'profit' ? 'Tích lũy' : 'Danh mục'}</span><span>${fmt(d.value)}</span></div>`;
      const vd = param.seriesData.get(vniSeries);
      if (vd && state.vni && vniSeries.options().visible) {
        rows += `<div class="tt-row"><span class="tt-lbl">VNINDEX</span><span>${fmtPctPts(vd.value)}</span></div>`;
      }
    }

    // Nếu kỳ đang hover có giao dịch (mua/bán CP, nạp/rút tiền),
    // thêm các dòng tương ứng: mỗi mã CP hiện đổi số lượng (dấu +/-), D/W lấy
    // từ holdings_history.csv của DNSE.
    const periodEv = currentEventsByPeriod.get(timeToKey(param.time));
    if (periodEv) {
      Object.entries(periodEv.stocks || {}).forEach(([symbol, qty]) => {
        if (!qty) return;
        const dir = qty > 0 ? 'tt-up' : 'tt-down';
        rows += `<div class="tt-row"><span class="tt-lbl">${coreEsc(symbol)}</span><span class="${dir}">${qty > 0 ? '+' : ''}${fmtNum(qty, 0)}</span></div>`;
      });
      Object.entries(periodEv.corp_stocks || {}).forEach(([symbol, qty]) => {
        if (!qty) return;
        rows += `<div class="tt-row"><span class="tt-lbl">${coreEsc(symbol)} (chia tách/cổ tức)</span><span class="tt-amber">${qty > 0 ? '+' : ''}${fmtNum(qty, 0)}</span></div>`;
      });
      if (periodEv.cash_in) {
        rows += `<div class="tt-row"><span class="tt-lbl">D</span><span class="tt-up">+${fmtVND(periodEv.cash_in)}</span></div>`;
      }
      if (periodEv.cash_out) {
        rows += `<div class="tt-row"><span class="tt-lbl">W</span><span class="tt-down">-${fmtVND(periodEv.cash_out)}</span></div>`;
      }
    }

    tooltip.innerHTML = `<div class="tt-date">${periodLabel(timeToKey(param.time), state.tf)}</div>${rows}`;
    tooltip.style.display = 'block';

    const cw = container.clientWidth;
    const tw = 160;
    let left = param.point.x + 14;
    if (left + tw > cw) left = param.point.x - tw - 14;
    tooltip.style.left = Math.max(4, left) + 'px';
    tooltip.style.top = '6px';
  });

  rebuild();

  // Khi khung biểu đồ đổi chiều rộng (đổi bố cục, xoay màn hình...) căn lại cho vừa khung.
  if ('ResizeObserver' in window) {
    let lastW = container.clientWidth;
    new ResizeObserver(() => {
      const w = container.clientWidth;
      if (w && Math.abs(w - lastW) > 2) { lastW = w; chart.timeScale().fitContent(); }
    }).observe(container);
  }
}

