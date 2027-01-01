// ── TAB 04 · THỊ TRƯỜNG ─────────────────────────────────────────────────────
// Gồm 3 sub-tab: Cổ phiếu (Hồ sơ & phân tích + Biểu đồ kỹ thuật / định giá của 1 mã), Vĩ mô & hàng hoá,
// Thành phần chỉ số (các rổ VN30...). Danh sách theo dõi là tab lớn riêng (hàm vẽ cũng ở file này).
// Điền URL Worker Cloudflare của bạn vào MARKET_WORKER_URL (hoặc nhập trực tiếp trong tab Danh sách theo dõi).
const MKT_PALETTE = ['#9181f0', '#2ec4e0', '#35c78f', '#e6ac4d', '#ee6470', '#f08fc0', '#8fd14f', '#4d8be6', '#d98b5f', '#b5b5c8', '#5fd9c2', '#c9a0ff'];
const MARKET_WORKER_URL = 'https://p-market-worker.nhavan110.workers.dev';
const PREFS_KEY_WATCHLIST = 'ptv1.watchlist';
const PREFS_KEY_WATCHLIST_META = 'ptv1.watchlistMeta';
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
    return ['stock', 'macro', 'baskets'].includes(v) ? v : 'stock';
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

function mktLoadWatchlistMeta() {
  try {
    const m = JSON.parse(localStorage.getItem(PREFS_KEY_WATCHLIST_META) || 'null');
    if (m && typeof m === 'object') {
      return {
        updatedAt: Number(m.updatedAt) || 0,
        dirty: m.dirty === true,
        synced: m.synced === true,
      };
    }
  } catch {}
  return { updatedAt: 0, dirty: false, synced: false };
}

function mktSaveWatchlistMeta(meta) {
  try { localStorage.setItem(PREFS_KEY_WATCHLIST_META, JSON.stringify(meta)); } catch {}
}

function mktSaveWatchlistLocal(list, metaPatch = null) {
  mktState.watchlist = list;
  try { localStorage.setItem(PREFS_KEY_WATCHLIST, JSON.stringify(list)); } catch {}
  if (metaPatch) {
    mktSaveWatchlistMeta({ ...mktLoadWatchlistMeta(), ...metaPatch });
  }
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
  if (pct != null && pct > 0 && pct < 1) pct *= 100;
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
// Rời khỏi biểu đồ: gỡ các handler gắn ở document/window để không giữ trạng thái cũ
function mktReleaseChartHandlers() {
  if (mktState.buildCleanup) { mktState.buildCleanup(); mktState.buildCleanup = null; }
  if (mktState.chartVisHandler) { document.removeEventListener('visibilitychange', mktState.chartVisHandler); mktState.chartVisHandler = null; }
  if (mktState.drawKeyHandler) { document.removeEventListener('keydown', mktState.drawKeyHandler); mktState.drawKeyHandler = null; }
  if (mktState.drawCleanup) { mktState.drawCleanup(); mktState.drawCleanup = null; }
  if (mktState.popOutside) {
    document.removeEventListener('mousedown', mktState.popOutside);
    document.removeEventListener('touchstart', mktState.popOutside);
    mktState.popOutside = null;
  }
  mktState.drawCtl = null;
}

function mktFmtNum(v, dec = 0) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—';
  return Number(v).toLocaleString('vi-VN', { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function mktFmtPct(v, dec = 2) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—';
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
    hourCycle: 'h23',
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
    let meta = mktLoadWatchlistMeta();
    // Chưa từng đồng bộ với kho này: không được đẩy đè, phải tải về gộp trước
    if (mode === 'push' && !meta.synced) mode = 'pull';
    if (mode === 'push') {
      const sentAt = meta.dirty && meta.updatedAt > 0 ? meta.updatedAt : Math.max(meta.updatedAt || 0, Date.now());
      const res = await mktFetchJson(`${base}/api/watchlist`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'Authorization': secret },
        body: JSON.stringify({ tickers: mktState.watchlist, updatedAt: sentAt }),
      });
      const finalList = Array.isArray(res.tickers) ? res.tickers : mktState.watchlist;
      const finalAt = Number(res.updatedAt) || sentAt;
      if (mktLoadWatchlistMeta().updatedAt <= sentAt) {
        mktSaveWatchlistLocal(finalList, { updatedAt: finalAt, dirty: false, synced: true });
        mktState.syncStatus = { kind: 'ok', text: 'Đã đồng bộ lên Worker KV' };
      }
      return;
    }

    const res = await mktFetchJson(`${base}/api/watchlist`, {
      headers: { 'Authorization': secret },
    });
    meta = mktLoadWatchlistMeta();   // đọc lại: người dùng có thể vừa sửa trong lúc chờ mạng
    const remote = Array.isArray(res.tickers) ? res.tickers : [];
    const remoteAt = Number(res.updatedAt) || 0;
    const local = Array.isArray(mktState.watchlist) ? mktState.watchlist : [];
    const sameList = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

    // Lần đồng bộ đầu tiên trên thiết bị này: gộp để không làm mất mã nào
    if (!meta.synced) {
      if (remoteAt === 0) {
        if (local.length > 0) {
          mktSaveWatchlistMeta({ updatedAt: Date.now(), dirty: true, synced: true });
          await mktSyncWatchlist('push');
          return;
        }
        mktSaveWatchlistLocal([], { updatedAt: 0, dirty: false, synced: true });
        mktState.syncStatus = { kind: 'ok', text: 'Đã đồng bộ từ Worker KV (0 mã)' };
        return;
      }
      if (local.length === 0) {
        mktSaveWatchlistLocal(remote, { updatedAt: remoteAt, dirty: false, synced: true });
        mktState.syncStatus = { kind: 'ok', text: `Đã đồng bộ từ Worker KV (${remote.length} mã)` };
        return;
      }
      const merged = Array.from(new Set([...remote, ...local]));
      if (merged.length !== remote.length) {
        mktSaveWatchlistLocal(merged, { updatedAt: Math.max(remoteAt, Date.now()), dirty: true, synced: true });
        await mktSyncWatchlist('push');
      } else {
        mktSaveWatchlistLocal(remote, { updatedAt: remoteAt, dirty: false, synced: true });
        mktState.syncStatus = { kind: 'ok', text: `Đã đồng bộ từ Worker KV (${remote.length} mã)` };
      }
      return;
    }

    // Đã từng đồng bộ: ưu tiên theo updatedAt (không gộp lại nên xoá & đổi thứ tự đồng bộ đúng)
    if (meta.dirty) {
      if (remoteAt > meta.updatedAt) {
        mktSaveWatchlistLocal(remote, { updatedAt: remoteAt, dirty: false, synced: true });
        mktState.syncStatus = { kind: 'ok', text: `Đã đồng bộ từ Worker KV (${remote.length} mã)` };
      } else {
        await mktSyncWatchlist('push');
      }
      return;
    }

    if (remoteAt === 0 && local.length > 0) {
      mktSaveWatchlistMeta({ updatedAt: Math.max(meta.updatedAt, Date.now()), dirty: true, synced: true });
      await mktSyncWatchlist('push');
      return;
    }

    if (remoteAt > 0 && (remoteAt !== meta.updatedAt || !sameList(local, remote))) {
      mktSaveWatchlistLocal(remote, { updatedAt: remoteAt, dirty: false, synced: true });
    }
    mktState.syncStatus = { kind: 'ok', text: `Đã đồng bộ từ Worker KV (${mktState.watchlist.length} mã)` };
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
  const [baskets, fred, wichart, status, wkeys, derived, aiOutlook, aiHist] = await Promise.all([
    loadOpt('data/market/baskets.json'),
    loadOpt('data/market/fred.json'),
    loadOpt('data/market/wichart.json'),
    loadOpt('data/market/status.json'),
    loadOpt('data/market/wichart_keys.json').then(d => d || loadOpt('market/wichart_keys.json')),
    loadOpt('data/market/derived.json'),
    loadOpt('data/market/ai_outlook.json'),          // 404 -> null -> ẩn khối AI gợi ý, không báo lỗi
    loadOpt('data/market/ai_outlook_history.json'),
  ]);
  mktState.baskets = baskets;
  mktState.fred = fred;
  mktState.wichart = wichart;   // WiChart đã lưu sẵn (bot nối thêm mỗi ngày); chưa có thì web gọi thẳng WiChart như cũ
  mktState.status = status;
  mktState.wichartKeys = wkeys;
  mktState.derived = derived;
  mktState.ai = aiOutlook && Array.isArray(aiOutlook.charts) ? aiOutlook : null;
  mktState.aiHist = aiHist;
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

// Chỉ số (không phải cổ phiếu): chỉ có giá + khối lượng, không có BCTC / định giá / sự kiện quyền
const mktIsIndex = t => t === 'VNINDEX';

function mktSetTicker(t) {
  const v = String(t ?? '').trim().toUpperCase();
  if (!/^[A-Z0-9]{1,10}$/.test(v)) return;
  mktState.ticker = v;
  savePref(PREFS_KEY_MKT_TICKER, mktState.ticker);
}

function mktSetStockView(v) {
  mktState.stockView = v;
  savePref(PREFS_KEY_MKT_VIEW, v);
}

function mktOpenTicker(ticker, view = 'overview') {
  if (mktIsIndex(ticker)) view = 'chart';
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

// Mốc sửa theo giờ server (nếu đã biết độ lệch) để máy chạy chậm giờ không bị coi là bản cũ
function mktWatchlistStamp() {
  const now = typeof prefsNow === 'function' ? prefsNow() : Date.now();
  return Math.max(now, mktLoadWatchlistMeta().updatedAt + 1);
}
// Đẩy lần lượt, tránh 2 PUT chồng nhau ghi sai thứ tự trên KV
function mktQueueWatchlistPush() {
  mktState.wlQueue = (mktState.wlQueue || Promise.resolve()).then(() => mktSyncWatchlist('push'));
  return mktState.wlQueue;
}
// Đổi URL Worker / mã bí mật = đổi kho KV: lần đồng bộ tới phải gộp
function mktForgetWatchlistSync() {
  mktSaveWatchlistMeta({ ...mktLoadWatchlistMeta(), synced: false });
}

function mktToggleWatchlist(ticker) {
  const t = String(ticker || '').trim().toUpperCase();
  if (!/^[A-Z0-9]{1,10}$/.test(t)) return;
  const exists = mktState.watchlist.includes(t);
  const next = exists ? mktState.watchlist.filter(x => x !== t) : [...mktState.watchlist, t];
  mktSaveWatchlistLocal(next, { updatedAt: mktWatchlistStamp(), dirty: true });
  mktQueueWatchlistPush().then(mktRefreshAfterWatchlist);
  mktRefreshAfterWatchlist();
}

function mktReorderWatchlist(nextList) {
  const seen = new Set();
  const clean = [];
  for (const x of (nextList || [])) {
    const t = String(x || '').trim().toUpperCase();
    if (/^[A-Z0-9]{1,10}$/.test(t) && !seen.has(t)) { seen.add(t); clean.push(t); }
  }
  mktSaveWatchlistLocal(clean, { updatedAt: mktWatchlistStamp(), dirty: true });
  mktQueueWatchlistPush().then(mktRefreshAfterWatchlist);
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
  else if (mktState.subTab === 'baskets') renderMktBaskets(body);
  setUpdatedLabel();
}

// ── A. Theo dõi ──
function mktSaveConnection(url, secret) {
  const before = mktWorkerBase() + '|' + mktSecret();
  try {
    localStorage.setItem(PREFS_KEY_WORKER_URL, url);
    localStorage.setItem(PREFS_KEY_MKT_SECRET, secret);
  } catch (e) { /* bỏ qua */ }
  if (before !== mktWorkerBase() + '|' + mktSecret()) mktForgetWatchlistSync();
}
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
            <input id="wlSecretInput" type="password" class="mkt-input" style="width:100%; margin-top:4px;" placeholder="Nhập mã bí mật (>= ${MKT_MIN_SECRET_LEN} ký tự)" value="${mktEsc(mktSecret())}">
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
    mktSaveConnection(wurl, sec);
    await mktSyncWatchlist('pull');   // pull tự đẩy lên nếu máy này có bản mới hơn
    await prefsSyncNow();
    renderWatchlistPage();
  });
  document.getElementById('wlPullBtn').addEventListener('click', async () => {
    const wurl = document.getElementById('wlWorkerInput').value.trim().replace(/\/+$/, '');
    const sec = document.getElementById('wlSecretInput').value.trim();
    mktSaveConnection(wurl, sec);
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
  const cached = mktState.stockCache?.[t]?.doc;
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
      if (it.date !== prev) { prev = it.date; html += `<div class="cal-day">${mktEsc(mktDmy(it.date))}${it.date === today ? ' · Hôm nay' : ''}</div>`; }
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

// ── B. Cổ phiếu: 1 thanh chọn mã dùng chung + 3 mục (Hồ sơ · Kỹ thuật · Định giá) ──
function renderMktStock(body) {
  mktDestroyCharts();
  mktReleaseChartHandlers();
  mktState.onWatchlistChange = null;
  mktSyncChartFs();
  const t = mktState.ticker || 'FPT';
  const view = mktState.stockView;
  const inWl = mktState.watchlist.includes(t);
  const quick = Array.from(new Set(['VNINDEX', ...mktState.watchlist, ...mktPortfolioTickers()]));
  const views = [['overview', 'Hồ sơ'], ['chart', 'Biểu đồ'], ['forecast', 'Dự phóng'], ['combo', 'Mô phỏng']];

  body.innerHTML = `
    <div class="mkt-toolbar stk-bar">
      ${view === 'combo' ? '' : `
      <input id="stkTickerInp" class="mkt-input" list="stkTickerList" placeholder="Mã CK (vd FPT)" value="${mktEsc(t)}" maxlength="10" style="text-transform:uppercase; width:120px;" autocomplete="off">
      <datalist id="stkTickerList">${quick.map(q => `<option value="${mktEsc(q)}"></option>`).join('')}</datalist>
      <button type="button" class="mkt-btn" id="stkGoBtn">Xem</button>
      ${view === 'chart' ? `<button type="button" class="mkt-btn ghost" id="stkVniBtn" title="Xem biểu đồ VNINDEX">VNINDEX</button>` : ''}
      <button type="button" class="mkt-btn ghost" id="stkWlBtn" title="${inWl ? 'Bỏ khỏi danh sách theo dõi' : 'Thêm vào danh sách theo dõi'}">${inWl ? '★ Đang theo dõi' : '☆ Theo dõi'}</button>`}
      <span class="stk-seg">${views.map(([id, lbl]) => `<button type="button" class="mkt-subtab${view === id ? ' active' : ''}" data-sview="${id}">${lbl}</button>`).join('')}</span>
    </div>
    <div id="stkContent"></div>`;

  const goFn = () => {
    const v = document.getElementById('stkTickerInp').value.trim().toUpperCase();
    if (/^[A-Z0-9]{1,10}$/.test(v)) { mktSetTicker(v); renderMktStock(body); }
  };
  document.getElementById('stkGoBtn')?.addEventListener('click', goFn);
  document.getElementById('stkVniBtn')?.addEventListener('click', () => { mktSetTicker('VNINDEX'); renderMktStock(body); });
  document.getElementById('stkTickerInp')?.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); goFn(); } });
  document.getElementById('stkTickerInp')?.addEventListener('change', e => {
    const v = e.target.value.trim().toUpperCase();
    if (v && v !== mktState.ticker) goFn();
  });   // chọn từ gợi ý
  document.getElementById('stkWlBtn')?.addEventListener('click', () => mktToggleWatchlist(t));
  body.querySelectorAll('[data-sview]').forEach(b => b.addEventListener('click', () => { mktSetStockView(b.dataset.sview); renderMktStock(body); }));

  setUpdatedLabel();
  const content = document.getElementById('stkContent');
  if (mktIsIndex(t) && (view === 'overview' || view === 'forecast')) {
    content.innerHTML = `<div class="empty">${mktEsc(t)} là chỉ số, chỉ xem được ở mục <b>Biểu đồ</b>.</div>`;
    return;
  }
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

