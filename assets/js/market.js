// ── TAB 04 · THỊ TRƯỜNG ─────────────────────────────────────────────────────
// Gồm 4 sub-tab: Cổ phiếu (Hồ sơ & phân tích + Biểu đồ kỹ thuật / định giá của 1 mã), Vĩ mô & hàng hoá,
// So sánh, Thành phần chỉ số (các rổ VN30...). Danh sách theo dõi là tab lớn riêng (hàm vẽ cũng ở file này).
// Điền URL Worker Cloudflare của bạn vào MARKET_WORKER_URL (hoặc nhập trực tiếp trong tab Danh sách theo dõi).
const MKT_PALETTE = ['#9181f0', '#2ec4e0', '#35c78f', '#e6ac4d', '#ee6470', '#f08fc0', '#8fd14f', '#4d8be6', '#d98b5f', '#b5b5c8', '#5fd9c2', '#c9a0ff'];
const MARKET_WORKER_URL = 'https://p-market-worker.nhavan110.workers.dev';
const PREFS_KEY_WATCHLIST = 'ptv1.watchlist';
const PREFS_KEY_MKT_SECRET = 'ptv1.marketSecret';
const PREFS_KEY_WORKER_URL = 'ptv1.workerUrl';
const PREFS_KEY_MKT_SUB = 'ptv1.marketSubTab';
const PREFS_KEY_MKT_TICKER = 'ptv1.marketTicker';     // mã xem lần gần nhất
const PREFS_KEY_MKT_VIEW = 'ptv1.marketStockView';    // 'overview' | 'chart' xem lần gần nhất

const mktState = {
  loaded: false,
  // Mở lại đúng chỗ đã xem lần gần nhất; lần đầu tiên chưa có gì thì vào Cổ phiếu
  subTab: (() => {
    const v = loadPref(PREFS_KEY_MKT_SUB);
    // Tương thích tên sub-tab cũ: detail/tech/pepb đã gộp vào 'stock'; room đã bỏ
    if (v === 'detail' || v === 'tech' || v === 'pepb') return 'stock';
    return ['stock', 'macro', 'compare', 'baskets'].includes(v) ? v : 'stock';
  })(),
  stockView: (() => {
    const s = loadPref(PREFS_KEY_MKT_SUB);
    if (s === 'tech' || s === 'pepb') return 'chart';
    const v = loadPref(PREFS_KEY_MKT_VIEW);
    return ['overview', 'chart', 'forecast', 'combo'].includes(v) ? v : 'overview';
  })(), // 'overview' | 'chart' | 'forecast'
  ticker: (() => {
    const v = loadPref(PREFS_KEY_MKT_TICKER);
    return (typeof v === 'string' && /^[A-Z0-9]{1,10}$/.test(v)) ? v : 'FPT';
  })(),
  baskets: null,
  fred: null,
  status: null,
  wichartKeys: null,
  wichart: null,
  watchlist: (() => {
    try {
      const v = JSON.parse(localStorage.getItem(PREFS_KEY_WATCHLIST) || '[]');
      return Array.isArray(v) ? v : [];
    } catch { return []; }
  })(),
  syncStatus: { kind: 'warn', text: 'Chưa đồng bộ Worker' },
  basketName: 'VN30',
  detailCache: {},
  detailLang: 'vi',
  macroCharts: (() => {
    try {
      const v = JSON.parse(localStorage.getItem('ptv1.macroCharts') || 'null');
      if (Array.isArray(v) && v.length) return v;
    } catch {}
    return [{ id: 'm1', selected: [{ source: 'fred', id: 'DGS10' }, { source: 'wichart', key: 'cpi', idx: 0 }], range: '3Y', rebase: false }];
  })(),
  macroCache: {},
  derived: null,      // data/market/derived.json (chuỗi phái sinh do ai_stats.py tính)
  ai: null,           // data/market/ai_outlook.json (chưa có -> ẩn khối AI gợi ý)
  aiHist: null,       // data/market/ai_outlook_history.json
  aiUi: { open: true, view: 'latest', ranges: {} },   // trạng thái khối AI: CHỈ trong bộ nhớ, không ghi localStorage/Worker
  charts: [],
};

function mktEsc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function mktWorkerBase() {
  const saved = (localStorage.getItem(PREFS_KEY_WORKER_URL) || '').trim();
  return (saved || MARKET_WORKER_URL).replace(/\/+$/, '');
}

function mktSecret() {
  return (localStorage.getItem(PREFS_KEY_MKT_SECRET) || '').trim();
}

function mktSaveWatchlistLocal(list) {
  mktState.watchlist = list;
  try { localStorage.setItem(PREFS_KEY_WATCHLIST, JSON.stringify(list)); } catch {}
}

function mktPortfolioTickers() {
  const pos = PORTFOLIO_DATA?.positions?.items || [];
  return new Set(pos.map(p => String(p.code || p.symbol || '').toUpperCase()).filter(Boolean));
}

// Mô tả doanh nghiệp từ nguồn là HTML -> chữ thuần, giữ ngắt đoạn (DOMParser không chạy script)
function mktPlainText(html) {
  const src = String(html || '').replace(/<\/(p|div|li|h\d)>|<br\s*\/?>/gi, '$&\n');
  const doc = new DOMParser().parseFromString(src, 'text/html');
  doc.querySelectorAll('script,style').forEach(n => n.remove());
  return doc.body.textContent.replace(/\u00a0/g, ' ').replace(/[ \t]+/g, ' ').replace(/\s*\n\s*/g, '\n\n').trim();
}
// Công ty con / liên kết: tên trường của nguồn không cố định nên dò theo mẫu, ưu tiên bản tiếng Việt
function mktRelInfo(row) {
  const keys = Object.keys(row || {}).filter(k => k !== '_kind' && row[k] != null && row[k] !== '')
    .sort((a, b) => /^right|sub|child/i.test(b) - /^right|sub|child/i.test(a));
  const find = (re, ok = () => true) => keys.find(k => re.test(k) && ok(row[k]));
  const isText = v => typeof v === 'string';
  const nameKey = find(/name.*vi|vi.*name/i, isText) || find(/^(?!.*(en$|type|short)).*name/i, isText) || find(/name/i, isText);
  const tickerKey = find(/ticker|symbol/i, isText);
  const pctKey = find(/percent|ownership|ratio|rate$/i, v => !isNaN(Number(v)));
  let pct = pctKey ? Number(row[pctKey]) : null;
  if (pct != null && pct <= 1) pct *= 100;
  return { name: nameKey ? row[nameKey] : '—', ticker: tickerKey ? row[tickerKey] : '—', pct };
}

async function mktFetchJson(url, opts = {}, timeoutMs = 15000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...opts, signal: ctrl.signal });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch {}
    if (!res.ok) {
      throw new Error((json && json.error) || `HTTP ${res.status}`);
    }
    if (json === null) throw new Error('Phản hồi không phải JSON hợp lệ');
    return json;
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('Hết thời gian chờ (timeout)');
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

function mktDestroyCharts() {
  while (mktState.charts.length) {
    const c = mktState.charts.pop();
    try { c.remove(); } catch {}
  }
}
// Rời khỏi biểu đồ: gỡ các handler gắn ở document để không giữ trạng thái cũ
function mktReleaseChartHandlers() {
  if (mktState.drawKeyHandler) { document.removeEventListener('keydown', mktState.drawKeyHandler); mktState.drawKeyHandler = null; }
  if (mktState.drawCleanup) { mktState.drawCleanup(); mktState.drawCleanup = null; }
  if (mktState.popOutside) { document.removeEventListener('mousedown', mktState.popOutside); mktState.popOutside = null; }
  mktState.drawCtl = null;
}

function mktFmtNum(v, dec = 0) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return Number(v).toLocaleString('vi-VN', { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function mktFmtPct(v, dec = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return Number(v).toLocaleString('vi-VN', { minimumFractionDigits: dec, maximumFractionDigits: dec }) + '%';
}

function mktFmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Ho_Chi_Minh',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
    hour12: false,
  }).formatToParts(d);
  const g = t => (parts.find(p => p.type === t) || {}).value || '';
  return `${g('year')}-${g('month')}-${g('day')} ${g('hour')}:${g('minute')}:${g('second')}`;
}

function mktEpochToVnDate(ms) {
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Ho_Chi_Minh',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date(Number(ms)));
  } catch {
    return null;
  }
}

// ── Công thức chỉ báo kỹ thuật thuần JS ──
function calcSMA(closes, period) {
  const out = new Array(closes.length).fill(null);
  if (period <= 0 || closes.length < period) return out;
  let sum = 0;
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i];
    if (i >= period) sum -= closes[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

function calcEMA(values, period) {
  const out = new Array(values.length).fill(null);
  if (period <= 0 || values.length < period) return out;
  let sum = 0;
  for (let i = 0; i < period; i++) sum += values[i];
  let prev = sum / period;
  out[period - 1] = prev;
  const k = 2 / (period + 1);
  for (let i = period; i < values.length; i++) {
    prev = (values[i] - prev) * k + prev;
    out[i] = prev;
  }
  return out;
}

function calcRSIWilder(closes, period = 14) {
  const out = new Array(closes.length).fill(null);
  if (closes.length <= period) return out;
  let gainSum = 0, lossSum = 0;
  for (let i = 1; i <= period; i++) {
    const diff = closes[i] - closes[i - 1];
    if (diff >= 0) gainSum += diff;
    else lossSum -= diff;
  }
  let avgGain = gainSum / period;
  let avgLoss = lossSum / period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  for (let i = period + 1; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    const g = diff > 0 ? diff : 0;
    const l = diff < 0 ? -diff : 0;
    avgGain = (avgGain * (period - 1) + g) / period;
    avgLoss = (avgLoss * (period - 1) + l) / period;
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

function calcMACD(closes, fast = 12, slow = 26, signal = 9) {
  const emaFast = calcEMA(closes, fast);
  const emaSlow = calcEMA(closes, slow);
  const macd = closes.map((_, i) => (emaFast[i] !== null && emaSlow[i] !== null ? emaFast[i] - emaSlow[i] : null));
  const validStart = macd.findIndex(v => v !== null);
  const signalLine = new Array(closes.length).fill(null);
  const hist = new Array(closes.length).fill(null);
  if (validStart !== -1) {
    const sub = macd.slice(validStart);
    const sigSub = calcEMA(sub, signal);
    for (let i = 0; i < sigSub.length; i++) {
      if (sigSub[i] !== null) {
        signalLine[validStart + i] = sigSub[i];
        hist[validStart + i] = macd[validStart + i] - sigSub[i];
      }
    }
  }
  return { macd, signal: signalLine, hist };
}

async function mktSyncWatchlist(mode = 'pull') {
  const base = mktWorkerBase();
  const secret = mktSecret();
  if (!base || !secret) {
    mktState.syncStatus = {
      kind: 'warn',
      text: 'Đang dùng bản lưu cục bộ (chưa cấu hình URL Worker hoặc mã bí mật)',
    };
    return;
  }
  try {
    if (mode === 'push') {
      const res = await mktFetchJson(`${base}/api/watchlist`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'Authorization': secret },
        body: JSON.stringify({ tickers: mktState.watchlist, updatedAt: Date.now() }),
      });
      mktSaveWatchlistLocal(res.tickers || mktState.watchlist);
      mktState.syncStatus = { kind: 'ok', text: 'Đã đồng bộ lên Worker KV' };
    } else {
      const res = await mktFetchJson(`${base}/api/watchlist`, {
        headers: { 'Authorization': secret },
      });
      const remote = Array.isArray(res.tickers) ? res.tickers : [];
      if (remote.length === 0 && mktState.watchlist.length > 0) {
        await mktSyncWatchlist('push');
        return;
      }
      const merged = Array.from(new Set([...remote, ...mktState.watchlist]));
      mktSaveWatchlistLocal(merged);
      if (merged.length !== remote.length) {
        await mktSyncWatchlist('push');
      } else {
        mktState.syncStatus = { kind: 'ok', text: `Đã đồng bộ từ Worker KV (${merged.length} mã)` };
      }
    }
  } catch (e) {
    mktState.syncStatus = {
      kind: 'err',
      text: `Lỗi đồng bộ Worker (${e.message}) — đang dùng bản lưu cục bộ`,
    };
  }
}

async function ensureMarketData() {
  const wrap = document.getElementById('page-market');
  if (mktState.loaded) { renderMarketRoot(); return; }
  wrap.innerHTML = `<div class="empty">Đang tải dữ liệu thị trường…</div>`;
  const ts = Date.now();
  const loadOpt = async (path) => {
    try {
      const r = await fetch(`${path}?_=${ts}`);
      return r.ok ? await r.json() : null;
    } catch { return null; }
  };
  const [baskets, fred, wichart, status, wkeys, derived, aiOutlook, aiHist, stockIdx] = await Promise.all([
    loadOpt('data/market/baskets.json'),
    loadOpt('data/market/fred.json'),
    loadOpt('data/market/wichart.json'),
    loadOpt('data/market/status.json'),
    loadOpt('data/market/wichart_keys.json').then(d => d || loadOpt('market/wichart_keys.json')),
    loadOpt('data/market/derived.json'),
    loadOpt('data/market/ai_outlook.json'),          // 404 -> null -> ẩn khối AI gợi ý, không báo lỗi
    loadOpt('data/market/ai_outlook_history.json'),
    loadOpt('data/stocks/index.json'),
  ]);
  mktState.baskets = baskets;
  mktState.fred = fred;
  mktState.wichart = wichart;   // WiChart đã lưu sẵn (bot nối thêm mỗi ngày); chưa có thì web gọi thẳng WiChart như cũ
  mktState.status = status;
  mktState.wichartKeys = wkeys;
  mktState.derived = derived;
  mktState.ai = aiOutlook && Array.isArray(aiOutlook.charts) ? aiOutlook : null;
  mktState.aiHist = aiHist;
  mktState.stocksUpdated = stockIdx?.updated;
  mktState.loaded = true;
  await mktSyncWatchlist('pull');
  renderMarketRoot();
}

function mktSetSubTab(sub, ticker = null) {
  mktState.subTab = sub;
  if (ticker) mktSetTicker(ticker);
  savePref(PREFS_KEY_MKT_SUB, sub);
  renderMarketRoot();
}

function mktSetTicker(t) {
  mktState.ticker = String(t).toUpperCase();
  savePref(PREFS_KEY_MKT_TICKER, mktState.ticker);
}

function mktSetStockView(v) {
  mktState.stockView = v;
  savePref(PREFS_KEY_MKT_VIEW, v);
}

function mktOpenTicker(ticker, view = 'overview') {
  mktSetStockView(view);
  if (document.getElementById('page-market')?.classList.contains('active')) { mktSetSubTab('stock', ticker); return; }
  // đang ở tab khác (Danh sách theo dõi): đặt sẵn mã rồi chuyển sang Thị trường, nav.js sẽ vẽ trang
  mktState.subTab = 'stock';
  mktSetTicker(ticker);
  savePref(PREFS_KEY_MKT_SUB, 'stock');
  location.hash = 'market';
}

function mktSyncChartFs() {
  const on = document.getElementById('page-market')?.classList.contains('active')
    && mktState.subTab === 'stock' && mktState.stockView === 'chart';
  document.body.classList.toggle('mkt-chart-fs', !!on);
}

function mktToggleWatchlist(ticker) {
  const t = String(ticker || '').trim().toUpperCase();
  if (!/^[A-Z0-9]{1,10}$/.test(t)) return;
  const exists = mktState.watchlist.includes(t);
  const next = exists ? mktState.watchlist.filter(x => x !== t) : [...mktState.watchlist, t];
  mktSaveWatchlistLocal(next);
  mktSyncWatchlist('push').then(mktRefreshAfterWatchlist);
  mktRefreshAfterWatchlist();
}

// Vẽ lại đúng trang đang mở sau khi danh sách theo dõi / trạng thái đồng bộ thay đổi
function mktRefreshAfterWatchlist() {
  if (document.getElementById('page-watchlist')?.classList.contains('active')) renderWatchlistPage();
  else if (document.getElementById('page-market')?.classList.contains('active')) {
    if (typeof mktState.onWatchlistChange === 'function') mktState.onWatchlistChange();
    else renderMarketRoot();
  }
}

// ── Tab lớn Danh sách theo dõi ──
function renderWatchlistPage() {
  const wrap = document.getElementById('page-watchlist');
  if (wrap) renderMktWatchlist(wrap);
}

async function ensureWatchlistPage() {
  renderWatchlistPage();                 // hiện ngay bản đang lưu trên máy
  await mktSyncWatchlist('pull');
  const wrap = document.getElementById('page-watchlist');
  // đang gõ dở trong ô nhập thì không vẽ đè
  if (wrap?.classList.contains('active') && !wrap.contains(document.activeElement)) renderWatchlistPage();
}

function renderMarketRoot() {
  mktDestroyCharts();
  mktReleaseChartHandlers();
  mktState.onWatchlistChange = null;
  mktSyncChartFs();
  const wrap = document.getElementById('page-market');
  if (!wrap) return;
  const tabs = [
    ['stock', 'Cổ phiếu'],
    ['macro', 'Vĩ mô & hàng hoá'],
    ['compare', 'So sánh'],
    ['baskets', 'Thành phần chỉ số'],
  ];
  const subHtml = `<div class="mkt-subtabs">${tabs.map(([id, lbl]) =>
    `<button type="button" class="mkt-subtab${mktState.subTab === id ? ' active' : ''}" data-msub="${id}">${lbl}</button>`
  ).join('')}</div>`;

  let statusHtml = '';
  if (mktState.status && mktState.status.sources) {
    const errs = Object.entries(mktState.status.sources).filter(([, v]) => v && v.ok === false);
    if (errs.length) {
      statusHtml = `<div class="mkt-badge warn" style="margin-bottom:14px;">Cảnh báo nguồn dữ liệu: ${errs.map(([k, v]) => `${mktEsc(k)} (${mktEsc(v.error)})`).join('; ')}</div>`;
    }
  }

  wrap.innerHTML = `${subHtml}${statusHtml}<div id="mktBody"></div>`;
  // Thanh tab cuộn ngang trên điện thoại: giữ tab đang chọn trong tầm nhìn
  requestAnimationFrame(() => {
    const on = wrap.querySelector('.mkt-subtabs .active');
    if (on) on.parentElement.scrollLeft = on.offsetLeft - on.parentElement.offsetLeft - (on.parentElement.clientWidth - on.offsetWidth) / 2;
  });
  wrap.querySelectorAll('.mkt-subtab').forEach(b => {
    b.addEventListener('click', () => mktSetSubTab(b.dataset.msub));
  });

  const body = document.getElementById('mktBody');
  if (mktState.subTab === 'stock') renderMktStock(body);
  else if (mktState.subTab === 'macro') renderMktMacro(body);
  else if (mktState.subTab === 'compare') renderMktCompare(body);
  else if (mktState.subTab === 'baskets') renderMktBaskets(body);
  setUpdatedLabel();
}

// ── A. Theo dõi ──
function renderMktWatchlist(body) {
  const wl = mktState.watchlist;
  const st = mktState.syncStatus;
  body.innerHTML = `
    <div class="mkt-grid two">
      <div class="table-panel">
        <div class="table-title">Danh sách theo dõi (${wl.length} mã)</div>
        <div class="mkt-toolbar">
          <input id="wlAddInput" class="mkt-input" placeholder="Nhập mã CK (vd FPT)" maxlength="10" style="text-transform:uppercase;">
          <button type="button" class="mkt-btn" id="wlAddBtn">Thêm mã</button>
        </div>
        <div class="mkt-chips">
          ${wl.length ? wl.map(t => `
            <span class="mkt-chip" data-wl-open="${mktEsc(t)}">
              <span>${mktEsc(t)}</span>
              <span class="rm" data-wl-rm="${mktEsc(t)}" title="Xoá">✕</span>
            </span>`).join('') : '<span class="mkt-note">Chưa có mã nào trong danh sách theo dõi.</span>'}
        </div>
        <p class="mkt-note">Bấm vào mã để xem hồ sơ và biểu đồ của mã đó (Thị trường → Cổ phiếu).</p>
      </div>
      <div class="table-panel">
        <div class="table-title">Đồng bộ danh sách (Cloudflare Worker)</div>
        <div style="margin-bottom:12px;"><span class="mkt-badge ${st.kind}">${mktEsc(st.text)}</span></div>
        <div style="display:grid; gap:10px;">
          <label style="font-size:12px; color:var(--muted);">URL Cloudflare Worker
            <input id="wlWorkerInput" class="mkt-input" style="width:100%; margin-top:4px;" placeholder="https://p-market-worker.xxx.workers.dev" value="${mktEsc(mktWorkerBase())}">
          </label>
          <label style="font-size:12px; color:var(--muted);">Mã bí mật cá nhân (lưu SHA-256 trên KV)
            <input id="wlSecretInput" type="password" class="mkt-input" style="width:100%; margin-top:4px;" placeholder="Nhập mã bí mật (>= 4 ký tự)" value="${mktEsc(mktSecret())}">
          </label>
          <div class="mkt-toolbar" style="margin-bottom:0;">
            <button type="button" class="mkt-btn" id="wlSaveSyncBtn">Lưu &amp; Đồng bộ</button>
            <button type="button" class="mkt-btn ghost" id="wlPullBtn">Tải từ KV</button>
          </div>
        </div>
        <div class="table-title" style="margin-top:18px;">Đồng bộ nét vẽ &amp; cài đặt biểu đồ</div>
        <div style="margin-bottom:8px;"><span id="prefsSyncBadge" class="mkt-badge ${prefsSync.state.kind}">${mktEsc(prefsSync.state.text)}</span></div>
        <p class="mkt-note">Nét vẽ, chỉ báo, khoảng xem… tự đồng bộ giữa các thiết bị dùng chung mã bí mật. Trên điện thoại: mở link bên dưới một lần là xong (không cần gõ lại mã).</p>
        <div class="mkt-toolbar" style="margin-bottom:0;">
          <button type="button" class="mkt-btn" id="prefsSyncBtn">Đồng bộ ngay</button>
          <button type="button" class="mkt-btn ghost" id="prefsLinkBtn">Sao chép link cho điện thoại</button>
        </div>
        <p class="mkt-note">Link chứa mã bí mật của bạn — chỉ gửi cho chính mình (Ghi chú, Zalo “Cloud của tôi”…).</p>
      </div>
    </div>`;

  const addFn = () => {
    const inp = document.getElementById('wlAddInput');
    const val = (inp.value || '').trim().toUpperCase();
    if (!/^[A-Z0-9]{1,10}$/.test(val)) return;
    if (!mktState.watchlist.includes(val)) mktToggleWatchlist(val);
    inp.value = '';
  };
  document.getElementById('wlAddBtn').addEventListener('click', addFn);
  document.getElementById('wlAddInput').addEventListener('keydown', e => { if (e.key === 'Enter') addFn(); });
  body.querySelectorAll('[data-wl-open]').forEach(el => {
    el.addEventListener('click', e => {
      if (e.target.dataset.wlRm) return;
      mktOpenTicker(el.dataset.wlOpen);
    });
  });
  body.querySelectorAll('[data-wl-rm]').forEach(el => {
    el.addEventListener('click', e => {
      e.stopPropagation();
      mktToggleWatchlist(el.dataset.wlRm);
    });
  });
  document.getElementById('wlSaveSyncBtn').addEventListener('click', async () => {
    const wurl = document.getElementById('wlWorkerInput').value.trim().replace(/\/+$/, '');
    const sec = document.getElementById('wlSecretInput').value.trim();
    localStorage.setItem(PREFS_KEY_WORKER_URL, wurl);
    localStorage.setItem(PREFS_KEY_MKT_SECRET, sec);
    await mktSyncWatchlist('push');
    await prefsSyncNow();
    renderWatchlistPage();
  });
  document.getElementById('wlPullBtn').addEventListener('click', async () => {
    const wurl = document.getElementById('wlWorkerInput').value.trim().replace(/\/+$/, '');
    const sec = document.getElementById('wlSecretInput').value.trim();
    localStorage.setItem(PREFS_KEY_WORKER_URL, wurl);
    localStorage.setItem(PREFS_KEY_MKT_SECRET, sec);
    await mktSyncWatchlist('pull');
    await prefsSyncNow();
    renderWatchlistPage();
  });
  document.getElementById('prefsSyncBtn').addEventListener('click', async () => {
    prefsSetState('warn', 'Đang đồng bộ…');
    const ch = await prefsSyncNow();
    if (ch.length) mktReloadSyncedPrefs();
  });
  document.getElementById('prefsLinkBtn').addEventListener('click', async () => {
    const link = prefsSetupLink();
    if (!link) { prefsSetState('warn', 'Hãy nhập URL Worker + mã bí mật rồi bấm “Lưu & Đồng bộ” trước'); return; }
    try { await navigator.clipboard.writeText(link); prefsSetState('ok', 'Đã sao chép link — gửi sang điện thoại rồi mở'); }
    catch (e) { window.prompt('Sao chép link này rồi mở trên điện thoại:', link); }
  });
}

// ── Sự kiện của 1 mã (dùng chung cho mốc trên biểu đồ và bảng Lịch) ──
const MKT_EV_KINDS = {
  D: { label: 'Không hưởng quyền', color: '#00acc1' },
  T: { label: 'Trả cổ tức',        color: '#2e9e6b' },
  H: { label: 'ĐHCĐ',              color: '#e8862e' },
  E: { label: 'BCTC quý',          color: '#7e57c2' },
};

function mktStockEvents(doc) {
  const out = [];
  if (!doc) return out;
  const add = (date, type, title, detail) => { if (date) out.push({ date, type, title, detail }); };
  const seenQ = new Set();
  const fin = [...(doc.fin || [])].sort((a, b) => String(a.seen).localeCompare(String(b.seen)));
  for (const f of fin) {                       // mỗi quý chỉ lấy lần công bố đầu; ngày ước lượng thì bỏ
    const key = `${f.y}-${f.q}`;
    if (seenQ.has(key)) continue;
    seenQ.add(key);
    if (f.src !== 'estimated') add(f.seen, 'E', `BCTC Q${f.q}/${f.y}`, `Công bố: ${f.seen}`);
  }
  for (const ev of (doc.ev || []).filter(e => !e.dup_of)) {
    const ds = ev.ex || ev.rec || ev.pub;
    add(ds, 'D', ev.c === 'DIV' ? 'GDKHQ · Cổ tức tiền mặt' : 'GDKHQ · Chia tách / Phát hành', `${ev.t || ''} (${ds})`);
    if (ev.c === 'DIV') add(ev.pay, 'T', 'Trả cổ tức tiền mặt', `${ev.t || ''} (thanh toán ${ev.pay})`);
  }
  for (const m of (doc.mt || [])) {
    const name = m.t || (m.c === 'EGME' ? 'ĐHCĐ bất thường' : 'ĐHCĐ thường niên');
    add(m.ex, 'H', 'GDKHQ · Dự ĐHCĐ', `${name} (${m.ex})`);
    if (m.meet && m.meet !== m.ex && m.meet !== m.rec) add(m.meet, 'H', 'Họp ĐHCĐ', `${name} (${m.meet})`);
    else if (!m.ex) add(m.rec, 'H', 'Chốt danh sách dự ĐHCĐ', `${name} (${m.rec})`);
  }
  return out;
}

// Chỉ đọc file tĩnh data/stocks/<MÃ>.json (không gọi Worker); null = mã chưa có file
async function mktLoadDoc(t) {
  const cached = mktState.stockCache[t]?.doc;
  if (cached) return cached;
  mktState.docCache = mktState.docCache || {};
  if (t in mktState.docCache) return mktState.docCache[t];
  try {
    const r = await fetch(`data/stocks/${t}.json?_=${Date.now()}`);
    mktState.docCache[t] = r.ok ? await r.json() : null;
  } catch { return null; }
  return mktState.docCache[t];
}

const mktFollowedTickers = () => Array.from(new Set([...mktState.watchlist, ...mktPortfolioTickers()])).sort();
const mktDmy = ds => ds.split('-').reverse().join('/');

function mktCalendarHtml(items, today) {
  const since = new Date(Date.parse(today) - 180 * 864e5).toISOString().slice(0, 10);
  const group = list => {
    let prev = '', html = '';
    for (const it of list) {
      if (it.date !== prev) { prev = it.date; html += `<div class="cal-day">${mktDmy(it.date)}${it.date === today ? ' · Hôm nay' : ''}</div>`; }
      html += `<button type="button" class="cal-row" data-cal="${mktEsc(it.ticker)}" title="${mktEsc(it.detail)}">
        <i style="background:${MKT_EV_KINDS[it.type].color}">${it.type}</i><b>${mktEsc(it.ticker)}</b>
        <span>${mktEsc(it.title)}<small>${mktEsc(it.detail)}</small></span></button>`;
    }
    return html;
  };
  const sorted = [...items].sort((a, b) => a.date.localeCompare(b.date) || a.ticker.localeCompare(b.ticker));
  const next = sorted.filter(x => x.date >= today);
  const past = sorted.filter(x => x.date < today && x.date >= since).reverse();
  return `<div class="tvx-ph">Sắp tới</div>${group(next) || '<div class="tvx-empty">Chưa có sự kiện nào được công bố.</div>'}
    <div class="tvx-ph">6 tháng qua</div>${group(past) || '<div class="tvx-empty">Không có sự kiện.</div>'}`;
}

// ── So sánh cổ phiếu ──
// Chỉ số năm: từ data/stocks (bot cập nhật) hoặc data/companies.json (BCTC trên Drive) — cùng công thức với sheet chi_so_tai_chinh
function mktAnnualFromSheets(co) {
  const rowsOf = name => (co?.sheets || []).find(s => s.name === name)?.rows || [];
  const out = {};
  const take = (rows, field, ...patterns) => {
    const head = rows[0] || [];
    for (const re of patterns) {
      const row = rows.find(r => re.test(String(r[0] ?? '').trim()));
      if (!row) continue;
      head.forEach((y, i) => {
        if (i && /^20\d\d$/.test(String(y)) && typeof row[i] === 'number') (out[y] = out[y] || {})[field] = row[i];
      });
      return true;
    }
    return false;
  };
  const is = rowsOf('income_statement'), bs = rowsOf('balance_sheet');
  take(is, 'rev', /^tổng thu nhập hoạt động$/i, /^doanh thu thuần về hoạt động kinh doanh$/i, /^doanh thu thuần$/i);
  take(is, 'gp', /^(lợi nhuận gộp|lãi gộp)$/i);
  take(is, 'np', /^(lợi nhuận của )?cổ đông của công ty mẹ$/i, /^lợi nhuận sau thuế phân bổ cho chủ sở hữu$/i);
  take(bs, 'assets', /^tổng (cộng )?tài sản$/i);
  take(bs, 'equity', /^vốn chủ sở hữu$/i);
  const short = {}, long = {};
  const keep = (re, dst) => {
    const row = bs.find(r => re.test(String(r[0] ?? '').trim()));
    if (row) bs[0].forEach((y, i) => { if (i && typeof row[i] === 'number') dst[y] = row[i]; });
  };
  keep(/^vay( và nợ thuê tài chính)? ngắn hạn$/i, short);
  keep(/^vay( và nợ thuê tài chính)? dài hạn$/i, long);
  for (const y of Object.keys(out)) if (short[y] != null || long[y] != null) out[y].debt = (short[y] || 0) + (long[y] || 0);
  return out;
}

function mktCompareMetrics(ann) {
  const years = Object.keys(ann || {}).filter(y => ann[y].np != null && ann[y].equity != null).sort();
  const m = { year: null, roe: null, roa: null, cagrRev: null, cagrNp: null, gross: null, net: null, de: null, nRev: 0, nNp: 0 };
  if (!years.length) return m;
  const y = Number(years[years.length - 1]), cur = ann[y], prev = ann[y - 1] || {};
  const avg = k => (cur[k] == null ? null : prev[k] == null ? cur[k] : (cur[k] + prev[k]) / 2);
  const div = (a, b) => (a == null || b == null || b <= 0 ? null : a / b);
  m.year = y;
  m.roe = div(cur.np, avg('equity'));
  m.roa = div(cur.np, avg('assets'));
  m.gross = cur.gp ? div(cur.gp, cur.rev) : null;       // ngân hàng không có lãi gộp
  m.net = div(cur.np, cur.rev);
  m.de = cur.debt == null || (cur.debt === 0 && !cur.gp) ? null : div(cur.debt, cur.equity);
  const cagr = k => {                                    // tối đa 5 năm (y-5 → y); ít dữ liệu hơn thì ghi rõ số năm (tối thiểu 3)
    for (let n = 5; n >= 3; n--) {
      const a = ann[y - n]?.[k], b = cur[k];
      if (a == null) continue;
      return (a > 0 && b > 0) ? { v: Math.pow(b / a, 1 / n) - 1, n } : null;   // gốc hoặc ngọn âm → không tính được
    }
    return null;
  };
  const r = cagr('rev'), p = cagr('np');
  if (r) { m.cagrRev = r.v; m.nRev = r.n; }
  if (p) { m.cagrNp = p.v; m.nNp = p.n; }
  return m;
}

const MKT_CMP_COLS = [
  { k: 'ticker',  label: 'Mã' },
  { k: 'roe',     label: 'ROE',          pct: true },
  { k: 'roa',     label: 'ROA',          pct: true },
  { k: 'cagrRev', label: 'CAGR DT 5N',   pct: true, tip: 'Tăng trưởng doanh thu kép 5 năm' },
  { k: 'cagrNp',  label: 'CAGR LN 5N',   pct: true, tip: 'Tăng trưởng kép 5 năm của LNST cổ đông công ty mẹ' },
  { k: 'gross',   label: 'Biên LN gộp',  pct: true },
  { k: 'net',     label: 'Biên LN ròng', pct: true },
  { k: 'de',      label: 'D/E',          tip: 'Nợ vay / Vốn chủ sở hữu' },
  { k: 'pe',      label: 'P/E' },
  { k: 'pb',      label: 'P/B' },
];
const PREFS_KEY_CMP = 'ptv1.marketCompare';

function mktSortRows(rows, k, dir) {          // ô trống luôn nằm cuối, dù tăng hay giảm
  return [...rows].sort((a, b) => {
    const x = a[k], y = b[k];
    if (x == null || y == null) return (x == null) - (y == null) || a.ticker.localeCompare(b.ticker);
    return (k === 'ticker' ? x.localeCompare(y) : x - y) * dir || a.ticker.localeCompare(b.ticker);
  });
}

async function renderMktCompare(body) {
  const saved = loadPref(PREFS_KEY_CMP) || {};
  const st = {
    scope: ['watch', 'held', 'all'].includes(saved.scope) ? saved.scope : 'watch',
    k: MKT_CMP_COLS.some(c => c.k === saved.k) ? saved.k : 'roe',
    dir: saved.dir === 1 ? 1 : -1,
  };
  body.innerHTML = '<div class="empty">Đang tải số liệu so sánh…</div>';
  if (!mktState.coData) {
    try {
      const r = await fetch('data/companies.json?_=' + Date.now());
      if (r.ok) mktState.coData = (await r.json()).companies || {};
    } catch { /* không có companies.json */ }
  }
  const cache = {};
  const rowOf = async t => {
    const doc = await mktLoadDoc(t);
    let ann = doc?.ann;
    if (!ann || !Object.keys(ann).length) ann = mktAnnualFromSheets(mktState.coData?.[t]);
    const lastOf = k => { const a = doc?.val?.[k]; return a && a.length ? a[a.length - 1] : null; };
    return { ticker: t, ...mktCompareMetrics(ann), pe: lastOf('pe'), pb: lastOf('pb'), price: doc?.px?.d?.slice(-1)[0] || null };
  };
  const tickersOf = scope => {
    const held = Array.from(mktPortfolioTickers()), watch = mktState.watchlist;
    return Array.from(new Set(scope === 'held' ? held : scope === 'watch' ? watch : [...watch, ...held]));
  };
  const draw = async () => {
    savePref(PREFS_KEY_CMP, st);
    const list = tickersOf(st.scope);
    await Promise.all(list.filter(t => !cache[t]).map(async t => { cache[t] = await rowOf(t); }));
    if (!body.isConnected || mktState.subTab !== 'compare') return;
    const rows = mktSortRows(list.map(t => cache[t]), st.k, st.dir);
    const cell = (r, c) => {
      const v = r[c.k];
      if (v == null) return '<td class="na">—</td>';
      const n = c.k === 'cagrRev' ? r.nRev : c.k === 'cagrNp' ? r.nNp : 5;
      const txt = c.pct ? mktFmtNum(v * 100, 1) + '%' : mktFmtNum(v, 2);
      return `<td class="${v < 0 ? 'ft-bad' : ''}">${txt}${n < 5 ? `<sup title="Chỉ đủ dữ liệu ${n} năm">${n}N</sup>` : ''}</td>`;
    };
    const head = MKT_CMP_COLS.map(c => {
      const on = st.k === c.k;
      return `<th aria-sort="${on ? (st.dir > 0 ? 'ascending' : 'descending') : 'none'}"><button type="button" data-sort="${c.k}" title="${c.tip || c.label} — bấm để sắp xếp">${c.label}<span>${on ? (st.dir > 0 ? '▲' : '▼') : '↕'}</span></button></th>`;
    }).join('');
    const years = Array.from(new Set(rows.map(r => r.year).filter(Boolean))).sort();
    const dates = rows.map(r => r.price).filter(Boolean).sort();
    const chips = [['watch', 'Theo dõi'], ['held', 'Đang giữ'], ['all', 'Tất cả']]
      .map(([id, lbl]) => `<button type="button" class="mkt-subtab${st.scope === id ? ' active' : ''}" data-scope="${id}">${lbl}</button>`).join('');
    const empty = st.scope === 'held' ? 'Hiện không giữ cổ phiếu nào.' : 'Chưa có mã. Thêm mã ở tab “Danh sách theo dõi”.';
    body.innerHTML = `
      <div class="table-panel">
        <div class="table-title"><span>So sánh cổ phiếu (${rows.length} mã)</span></div>
        <div class="mkt-toolbar">${chips}</div>
        ${rows.length ? `<div class="cmp-scroll"><table class="cmp-table"><thead><tr>${head}</tr></thead><tbody>${rows.map(r =>
          `<tr><td><button type="button" class="cmp-tk" data-tk="${mktEsc(r.ticker)}">${mktEsc(r.ticker)}</button></td>${MKT_CMP_COLS.slice(1).map(c => cell(r, c)).join('')}</tr>`).join('')}</tbody></table></div>`
          : `<div class="empty">${empty}</div>`}
        <p class="mkt-note">ROE, ROA, biên lợi nhuận, D/E (nợ vay / vốn chủ) và CAGR tính theo BCTC năm${years.length ? ' ' + years.join('/') : ''}; ROE, ROA dùng số bình quân đầu và cuối năm. P/E, P/B theo giá${dates.length ? ' ngày ' + mktDmy(dates[dates.length - 1]) : ''}. Ngân hàng: doanh thu là tổng thu nhập hoạt động, không có biên gộp và D/E. Ô “—” là chưa đủ dữ liệu.</p>
      </div>`;
    body.querySelectorAll('[data-sort]').forEach(b => b.addEventListener('click', () => {
      const k = b.dataset.sort;
      if (st.k === k) st.dir = -st.dir; else { st.k = k; st.dir = k === 'ticker' ? 1 : -1; }
      draw();
    }));
    body.querySelectorAll('[data-scope]').forEach(b => b.addEventListener('click', () => { st.scope = b.dataset.scope; draw(); }));
    body.querySelectorAll('[data-tk]').forEach(b => b.addEventListener('click', () => mktOpenTicker(b.dataset.tk)));
  };
  // chưa có mã theo dõi nào thì mở "Tất cả"
  if (st.scope === 'watch' && !mktState.watchlist.length) st.scope = 'all';
  draw();
}

// ── B. Cổ phiếu: 1 thanh chọn mã dùng chung + 3 mục (Hồ sơ · Kỹ thuật · Định giá) ──
function renderMktStock(body) {
  mktDestroyCharts();
  mktReleaseChartHandlers();
  mktState.onWatchlistChange = null;
  mktSyncChartFs();
  const t = mktState.ticker || 'FPT';
  const view = mktState.stockView;
  const inWl = mktState.watchlist.includes(t);
  const quick = Array.from(new Set([...mktState.watchlist, ...mktPortfolioTickers()]));
  const views = [['overview', 'Hồ sơ'], ['chart', 'Biểu đồ'], ['forecast', 'Dự phóng'], ['combo', 'Mô phỏng']];

  body.innerHTML = `
    <div class="mkt-toolbar stk-bar">
      ${view === 'combo' ? '' : `
      <input id="stkTickerInp" class="mkt-input" list="stkTickerList" placeholder="Mã CK (vd FPT)" value="${mktEsc(t)}" maxlength="10" style="text-transform:uppercase; width:120px;" autocomplete="off">
      <datalist id="stkTickerList">${quick.map(q => `<option value="${mktEsc(q)}"></option>`).join('')}</datalist>
      <button type="button" class="mkt-btn" id="stkGoBtn">Xem</button>
      <button type="button" class="mkt-btn ghost" id="stkWlBtn" title="${inWl ? 'Bỏ khỏi danh sách theo dõi' : 'Thêm vào danh sách theo dõi'}">${inWl ? '★ Đang theo dõi' : '☆ Theo dõi'}</button>`}
      <span class="stk-seg">${views.map(([id, lbl]) => `<button type="button" class="mkt-subtab${view === id ? ' active' : ''}" data-sview="${id}">${lbl}</button>`).join('')}</span>
    </div>
    <div id="stkContent"></div>`;

  const goFn = () => {
    const v = document.getElementById('stkTickerInp').value.trim().toUpperCase();
    if (/^[A-Z0-9]{1,10}$/.test(v)) { mktSetTicker(v); renderMktStock(body); }
  };
  document.getElementById('stkGoBtn')?.addEventListener('click', goFn);
  document.getElementById('stkTickerInp')?.addEventListener('keydown', e => { if (e.key === 'Enter') goFn(); });
  document.getElementById('stkTickerInp')?.addEventListener('change', goFn);   // chọn từ gợi ý
  document.getElementById('stkWlBtn')?.addEventListener('click', () => mktToggleWatchlist(t));
  body.querySelectorAll('[data-sview]').forEach(b => b.addEventListener('click', () => { mktSetStockView(b.dataset.sview); renderMktStock(body); }));

  setUpdatedLabel();
  const content = document.getElementById('stkContent');
  if (view === 'forecast') { renderMktForecast(content, t); return; }
  if (view === 'combo') { renderMktCombo(content); return; }
  let box = content;
  if (view === 'overview') {     // Hồ sơ = phân tích doanh nghiệp (file tĩnh) + hồ sơ trực tiếp qua Worker
    content.innerHTML = `<div class="mkt-grid"><div class="mkt-grid" id="stkAnalysis"></div><div id="stkProfile"></div></div>`;
    box = document.getElementById('stkProfile');
    renderCompanyAnalysis(document.getElementById('stkAnalysis'), t, v => { mktSetTicker(v); renderMktStock(body); })
      .then(setUpdatedLabel.bind(null, undefined));
  }
  if (!mktWorkerBase()) {
    box.innerHTML = `<div class="empty">Chưa cấu hình URL Cloudflare Worker. Vào tab <b>Danh sách theo dõi</b> để nhập URL Worker hoặc đặt <code>MARKET_WORKER_URL</code> trong <code>index.html</code>.</div>`;
    return;
  }
  if (view === 'chart') renderMktChart(content, t);
  else renderMktDetail(box, t);
}

