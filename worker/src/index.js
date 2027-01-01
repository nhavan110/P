/**
 * Cloudflare Worker cho tab Thị trường (repo P)
 * 1. API Watchlist: GET/PUT /api/watchlist lưu trong Cloudflare KV (key = SHA-256(mã bí mật))
 *    API Prefs: GET/PUT /api/prefs đồng bộ nét vẽ + cài đặt biểu đồ giữa máy tính và điện thoại
 * 2. Proxy GET theo whitelist + Cache API cho VNDirect finfo & Vietcap IQ
 */

const VND_BASE = 'https://api-finfo.vndirect.com.vn/v4';
const VCI_BASE = 'https://iq.vietcap.com.vn/api/iq-insight-service/v1/company';
const VCI_ORIGIN = 'https://trading.vietcap.com.vn/';

const CACHE_TTL_PRICES = 900;       // 15 phút
const CACHE_TTL_PROFILE = 43200;    // 12 giờ
const VCI_MIN_GAP_MS = 3000;        // >= 3 giây giữa các lần gọi Vietcap IQ
const RATE_LIMIT_WINDOW_MS = 60000; // 1 phút
const RATE_LIMIT_MAX = 80;          // tối đa 80 request/phút/IP
// Lưu ý: bộ đếm này nằm trong bộ nhớ từng isolate nên chỉ là lớp chặn thô, không chống dò mật khẩu được.
// Mã bí mật vừa là khoá KV (băm SHA-256) vừa là mật khẩu, nên bắt buộc đủ dài để không dò ra được.
const MIN_SECRET_LEN = 8;           // tối thiểu 8 ký tự (phải khớp MKT_MIN_SECRET_LEN trong assets/js/core.js)
const VND_PAGE_SIZE = 2500;         // dòng/trang khi lấy giá
const VND_MAX_PAGES = 8;            // tối đa 8 trang (~20.000 phiên) — chặn vòng lặp vô hạn khi nguồn trả totalPages bất thường
const VCI_MAX_WAIT_MS = 30000;      // hàng chờ Vietcap IQ dài hơn mức này thì trả lỗi ngay
const WATCHLIST_MAX_BODY = 64 * 1024;
const PREFS_MAX_BODY = 1024 * 1024;

let lastVciUpstreamAt = 0;
const ipHits = new Map();

function sanitizeTicker(raw) {
  const s = String(raw || '').trim().toUpperCase();
  return /^[A-Z0-9]{1,10}$/.test(s) ? s : null;
}

function sanitizeDate(raw, fallback) {
  const s = String(raw || '').trim();
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : fallback;
}

function getCorsOrigin(request, env) {
  const origin = request.headers.get('Origin') || '';
  const allowed = (env.ALLOWED_ORIGIN || 'https://nhavan110.github.io').replace(/\/+$/, '');
  if (origin === allowed) return origin;
  if (env.DEV_MODE === '1' && /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)) {
    return origin;
  }
  return null;
}

function corsHeaders(allowOrigin) {
  const h = {
    'Vary': 'Origin',
    'Access-Control-Allow-Methods': 'GET, PUT, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
    'Access-Control-Max-Age': '86400',
  };
  if (allowOrigin) h['Access-Control-Allow-Origin'] = allowOrigin;
  return h;
}

function jsonResponse(body, status, allowOrigin, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      ...corsHeaders(allowOrigin),
      ...extraHeaders,
    },
  });
}

function checkRateLimit(request) {
  const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
  const now = Date.now();
  // Lưu ý: Worker không có Durable Object nên ipHits chỉ sống trong isolate hiện tại (lớp chặn thô).
  if (ipHits.size > 5000) {
    for (const [k, v] of ipHits) {
      if (now - v.start > RATE_LIMIT_WINDOW_MS) ipHits.delete(k);
    }
  }
  const entry = ipHits.get(ip);
  if (!entry || now - entry.start > RATE_LIMIT_WINDOW_MS) {
    ipHits.set(ip, { start: now, count: 1 });
    return true;
  }
  entry.count += 1;
  return entry.count <= RATE_LIMIT_MAX;
}

async function sha256Hex(text) {
  const data = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function extractSecret(request) {
  const auth = (request.headers.get('Authorization') || '').trim();
  if (!auth) return '';
  if (auth.toLowerCase().startsWith('bearer ')) return auth.slice(7).trim();
  return auth;
}

// Đọc body JSON có giới hạn kích thước: { body } hoặc { error: Response }
async function readJsonBody(request, maxLen, allowOrigin) {
  const tooLarge = () => ({ error: jsonResponse({ error: 'Body quá lớn' }, 413, allowOrigin) });
  if (Number(request.headers.get('Content-Length') || 0) > maxLen) return tooLarge();
  try {
    const text = await request.text();
    if (text.length > maxLen) return tooLarge();
    return { body: JSON.parse(text) };
  } catch {
    return { error: jsonResponse({ error: 'JSON không hợp lệ' }, 400, allowOrigin) };
  }
}

async function handleWatchlist(request, env, allowOrigin) {
  if (!env.WATCHLIST_KV) {
    return jsonResponse({ error: 'Chưa cấu hình WATCHLIST_KV trên Worker' }, 503, allowOrigin);
  }
  const secret = extractSecret(request);
  if (!secret || secret.length < MIN_SECRET_LEN) {
    return jsonResponse({ error: `Thiếu mã bí mật (Authorization >= ${MIN_SECRET_LEN} ký tự)` }, 401, allowOrigin);
  }
  const kvKey = 'wl:' + (await sha256Hex(secret));

  if (request.method === 'GET') {
    const raw = await env.WATCHLIST_KV.get(kvKey);
    if (!raw) return jsonResponse({ ok: true, tickers: [], updatedAt: null }, 200, allowOrigin);
    try {
      const parsed = JSON.parse(raw);
      return jsonResponse({ ok: true, tickers: parsed.tickers || [], updatedAt: parsed.updatedAt || null }, 200, allowOrigin);
    } catch {
      return jsonResponse({ ok: true, tickers: [], updatedAt: null }, 200, allowOrigin);
    }
  }

  if (request.method === 'PUT') {
    const { body, error } = await readJsonBody(request, WATCHLIST_MAX_BODY, allowOrigin);
    if (error) return error;
    const rawList = Array.isArray(body?.tickers) ? body.tickers : null;
    if (!rawList) {
      return jsonResponse({ error: 'Thiếu mảng tickers' }, 400, allowOrigin);
    }
    const seen = new Set();
    const clean = [];
    for (const item of rawList) {
      const t = sanitizeTicker(item);
      if (t && !seen.has(t)) {
        seen.add(t);
        clean.push(t);
        if (clean.length >= 200) break;
      }
    }
    // Không nhận mốc thời gian ở tương lai (máy lệch giờ sẽ khoá danh sách, thiết bị khác không ghi được).
    const serverNow = Date.now();
    const incomingAt = Math.min(Number(body?.updatedAt) || serverNow, serverNow);
    let existing = { tickers: [], updatedAt: 0 };
    const prevRaw = await env.WATCHLIST_KV.get(kvKey);
    if (prevRaw) {
      try {
        const parsed = JSON.parse(prevRaw);
        existing = {
          tickers: Array.isArray(parsed.tickers) ? parsed.tickers : [],
          updatedAt: Math.min(Number(parsed.updatedAt) || 0, serverNow),
        };
      } catch {}
    }
    // Chống ghi đè ngược khi thiết bị cũ đẩy bản chụp có updatedAt nhỏ hơn bản mới trên KV.
    if (existing.updatedAt > 0 && incomingAt < existing.updatedAt) {
      return jsonResponse({ ok: true, ...existing, stale: true }, 200, allowOrigin);
    }
    const payload = {
      tickers: clean,
      updatedAt: incomingAt,
    };
    await env.WATCHLIST_KV.put(kvKey, JSON.stringify(payload));
    return jsonResponse({ ok: true, ...payload }, 200, allowOrigin);
  }

  return jsonResponse({ error: 'Chỉ hỗ trợ GET và PUT' }, 405, allowOrigin);
}

// ── Đồng bộ thiết lập giao diện (nét vẽ, chỉ báo, cài đặt biểu đồ...) giữa các thiết bị ──
// Lưu theo từng khoá: { items: { "<khoá>": { v: <giá trị>, t: <ms> } } }; khoá nào mới hơn (t lớn hơn) thì thắng.
// Hợp nhất ngay trên Worker nên 2 thiết bị ghi gần nhau không đè mất dữ liệu của nhau.
const PREFS_MAX_BYTES = 900 * 1024;   // KV cho tới 25 MB, nhưng giữ nhỏ để tải nhanh trên di động
const PREFS_KEY_RE = /^ptv1\.[A-Za-z0-9_.-]{1,80}$/;
const PREFS_BLOCKED = new Set(['ptv1.marketSecret', 'ptv1.workerUrl']);

function cleanPrefItems(raw, maxTs = null) {
  const out = {};
  if (!raw || typeof raw !== 'object') return out;
  for (const [k, e] of Object.entries(raw)) {
    if (!PREFS_KEY_RE.test(k) || PREFS_BLOCKED.has(k)) continue;
    if (!e || typeof e !== 'object') continue;
    let t = Number(e.t);
    if (!Number.isFinite(t) || t <= 0) continue;
    if (maxTs !== null && t > maxTs) t = maxTs;
    out[k] = { v: e.v === undefined ? null : e.v, t };
  }
  return out;
}

async function handlePrefs(request, env, allowOrigin) {
  if (!env.WATCHLIST_KV) {
    return jsonResponse({ error: 'Chưa cấu hình WATCHLIST_KV trên Worker' }, 503, allowOrigin);
  }
  const secret = extractSecret(request);
  if (!secret || secret.length < MIN_SECRET_LEN) {
    return jsonResponse({ error: `Thiếu mã bí mật (Authorization >= ${MIN_SECRET_LEN} ký tự)` }, 401, allowOrigin);
  }
  const kvKey = 'pf:' + (await sha256Hex(secret));

  const load = async () => {
    const raw = await env.WATCHLIST_KV.get(kvKey);
    if (!raw) return {};
    try { return cleanPrefItems(JSON.parse(raw).items); } catch { return {}; }
  };

  if (request.method === 'GET') {
    return jsonResponse({ ok: true, now: Date.now(), items: await load() }, 200, allowOrigin);
  }

  if (request.method === 'PUT') {
    const { body, error } = await readJsonBody(request, PREFS_MAX_BODY, allowOrigin);
    if (error) return error;
    const serverNow = Date.now();
    const incoming = cleanPrefItems(body?.items, serverNow);
    const merged = await load();
    for (const [k, e] of Object.entries(incoming)) {
      if (!merged[k] || e.t >= merged[k].t) merged[k] = e;
    }
    const text = JSON.stringify({ items: merged });
    if (new TextEncoder().encode(text).length > PREFS_MAX_BYTES) {
      return jsonResponse({ error: 'Dữ liệu thiết lập quá lớn (>900 KB)' }, 413, allowOrigin);
    }
    await env.WATCHLIST_KV.put(kvKey, text);
    return jsonResponse({ ok: true, now: serverNow, items: merged }, 200, allowOrigin);
  }

  return jsonResponse({ error: 'Chỉ hỗ trợ GET và PUT' }, 405, allowOrigin);
}

function filterPersonnel(payload) {
  const rows = Array.isArray(payload?.data) ? payload.data : [];
  const safeRows = rows.map((r) => ({
    code: r.code ?? null,
    name: r.name ?? null,
    position: r.position ?? null,
    salution: r.salution ?? null,
    effectiveDate: r.effectiveDate ?? null,
    displayOrder: r.displayOrder ?? null,
    group: r.group ?? null,
    updatedDate: r.updatedDate ?? null,
  }));
  return { ...payload, data: safeRows };
}

function normalizeVndPrices(payload) {
  const rows = Array.isArray(payload?.data) ? payload.data : [];
  const bars = rows
    .map((r) => {
      const mul = 1000;
      const close = r.adClose ?? r.close;
      const open = r.adOpen ?? r.open ?? close;
      const high = r.adHigh ?? r.high ?? close;
      const low = r.adLow ?? r.low ?? close;
      if (!r.date || close == null) return null;
      const rawClose = r.close ?? close; // giá đóng cửa CHƯA điều chỉnh (dùng tính vốn hoá lịch sử)
      return {
        date: r.date,
        rawClose: Math.round(Number(rawClose) * mul),
        open: Math.round(Number(open) * mul),
        high: Math.round(Number(high) * mul),
        low: Math.round(Number(low) * mul),
        close: Math.round(Number(close) * mul),
        volume: Number(r.nmVolume ?? 0),
      };
    })
    .filter(Boolean);
  return { code: rows[0]?.code || null, count: bars.length, data: bars };
}

async function fetchWithTimeout(url, options, timeoutMs = 15000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }
}

// ── Dữ liệu đầu vào tính P/E, P/B theo ngày (BCTC quý từ Vietcap IQ) ──
const VAL_TTL = CACHE_TTL_PROFILE;

// Giãn cách >= 3 giây giữa các lần gọi Vietcap IQ trong isolate: mỗi request tự giữ chỗ một mốc giờ rồi chờ.
// Không dùng chung Promise giữa các request (Workers có thể huỷ I/O của request khác làm hàng đợi treo).
async function vciThrottle() {
  const now = Date.now();
  const slot = Math.max(now, lastVciUpstreamAt + VCI_MIN_GAP_MS);
  if (slot - now > VCI_MAX_WAIT_MS) throw new Error('Đang quá nhiều yêu cầu Vietcap IQ, thử lại sau');
  lastVciUpstreamAt = slot;
  if (slot > now) await new Promise((r) => setTimeout(r, slot - now));
}

// Trả về phần `data` của phong bì {successful, data}
async function vciGetData(targetUrl) {
  await vciThrottle();
  const res = await fetchWithTimeout(targetUrl, {
    headers: {
      'User-Agent': 'P-market-worker/1.0',
      'Accept': 'application/json',
      'Referer': VCI_ORIGIN,
      'Origin': VCI_ORIGIN,
    },
  }, 20000);
  if (!res.ok) throw new Error(`Vietcap IQ trả HTTP ${res.status}`);
  const json = await res.json();
  if (!json || json.successful !== true) throw new Error('Vietcap IQ trả phản hồi không hợp lệ');
  return json.data || {};
}

// Đọc giá trị theo mã chỉ tiêu, không phân biệt hoa/thường (Vietcap có lúc trả bsa78, có lúc BSA78)
function pickNum(rec, code) {
  if (!rec) return null;
  const v = rec[code] ?? rec[code.toLowerCase()] ?? rec[code.toUpperCase()];
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function quarterRecords(section) {
  const out = new Map();
  for (const rec of (Array.isArray(section?.quarters) ? section.quarters : [])) {
    const y = rec?.yearReport;
    const q = rec?.lengthReport ?? rec?.quarterReport;
    if (!Number.isInteger(y) || !(q >= 1 && q <= 4)) continue; // bỏ dòng năm (lengthReport = 5)
    out.set(`${y}-${q}`, rec);
  }
  return out;
}

function buildValuationInputs(ticker, metrics, isDoc, bsDoc) {
  // Khoản mục "Lợi ích cổ đông không kiểm soát / thiểu số" nhận theo tên (mã khác nhau giữa doanh nghiệp / ngân hàng / chứng khoán / bảo hiểm).
  // Bỏ dòng "(trước 2015)" vì giai đoạn đó khoản này nằm NGOÀI vốn chủ sở hữu.
  const bsMetrics = Array.isArray(metrics?.BALANCE_SHEET) ? metrics.BALANCE_SHEET : [];
  const miCand = bsMetrics.filter((m) => {
    const t = String(m?.titleVi || '').normalize('NFC');
    return m?.field && /lợi ích.*(thiểu số|không kiểm soát)/i.test(t) && !/trước\s*20\d\d/i.test(t);
  });
  const miSet = new Set(miCand.map((m) => String(m.field).toLowerCase()));
  // Nếu một dòng là con của dòng khác trong cùng nhóm thì chỉ giữ dòng cha (tránh cộng trùng)
  const miFields = miCand
    .filter((m) => !miSet.has(String(m.parent || '').toLowerCase()))
    .map((m) => String(m.field));

  const isRecs = quarterRecords(isDoc);
  const bsRecs = quarterRecords(bsDoc);
  const keys = Array.from(new Set([...isRecs.keys(), ...bsRecs.keys()]));
  const quarters = [];
  for (const k of keys) {
    const [y, q] = k.split('-').map(Number);
    const isR = isRecs.get(k);
    const bsR = bsRecs.get(k);
    const np = pickNum(isR, 'isa22');          // LNST của cổ đông công ty mẹ (mọi loại hình)
    const eq = pickNum(bsR, 'bsa78');          // Vốn chủ sở hữu (đã gồm lợi ích CĐKKS)
    let mi = 0;
    for (const f of miFields) mi += pickNum(bsR, f) || 0;
    if (eq !== null && (mi < 0 || mi > eq)) mi = 0; // dữ liệu bất thường → không trừ
    // Vốn góp cổ phiếu phổ thông (doanh nghiệp: bsa175; ngân hàng/chứng khoán/bảo hiểm: bsa80 vốn điều lệ / vốn góp)
    const cap = pickNum(bsR, 'bsa175') || pickNum(bsR, 'bsa80');
    if (np === null && eq === null) continue;
    quarters.push({ y, q, np, eq, mi, cap });
  }
  quarters.sort((a, b) => a.y - b.y || a.q - b.q);
  return { ticker, par: 10000, miFields, quarters };
}

async function handleValuationInputs(url, allowOrigin) {
  if (url.searchParams.get('ticker') === null) {
    return jsonResponse({ error: 'Thiếu tham số ticker' }, 400, allowOrigin);
  }
  const ticker = sanitizeTicker(url.searchParams.get('ticker'));
  if (!ticker) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);

  const cache = caches.default;
  // Khoá cache chỉ gồm tham số đã làm sạch: thêm query lạ không né được cache.
  const cacheKey = new Request(`${url.origin}${url.pathname}?ticker=${ticker}`, { method: 'GET' });
  const cached = await cache.match(cacheKey);
  if (cached) {
    return new Response(await cached.text(), {
      status: 200,
      headers: { 'Content-Type': 'application/json; charset=utf-8', 'X-Cache': 'HIT', ...corsHeaders(allowOrigin) },
    });
  }

  let out;
  try {
    const base = `${VCI_BASE}/${ticker}/financial-statement`;
    const metrics = await vciGetData(`${base}/metrics`);
    const isDoc = await vciGetData(`${base}?section=INCOME_STATEMENT`);
    const bsDoc = await vciGetData(`${base}?section=BALANCE_SHEET`);
    out = buildValuationInputs(ticker, metrics, isDoc, bsDoc);
  } catch (err) {
    return jsonResponse({ error: `Không lấy được BCTC ${ticker}: ${err.message || err.name}` }, 502, allowOrigin);
  }
  if (!out.quarters.length) {
    return jsonResponse({ error: `Vietcap IQ không có BCTC quý cho ${ticker}` }, 502, allowOrigin);
  }

  const bodyText = JSON.stringify(out);
  await cache.put(cacheKey, new Response(bodyText, {
    status: 200,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': `public, max-age=${VAL_TTL}` },
  }));
  return new Response(bodyText, {
    status: 200,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'X-Cache': 'MISS', ...corsHeaders(allowOrigin) },
  });
}

async function handleProxy(request, url, allowOrigin) {
  if (request.method !== 'GET') {
    return jsonResponse({ error: 'Proxy chỉ hỗ trợ GET' }, 405, allowOrigin);
  }

  const path = url.pathname;
  let targetUrl = null;
  let headers = { 'User-Agent': 'P-market-worker/1.0', 'Accept': 'application/json' };
  let ttl = CACHE_TTL_PROFILE;
  let isVci = false;
  let transform = null;
  let paginate = false;   // true: gom đủ mọi trang (totalPages) trước khi chuyển đổi

  if (path === '/api/vnd/prices') {
    const code = sanitizeTicker(url.searchParams.get('code'));
    if (!code) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    const from = sanitizeDate(url.searchParams.get('from'), '2022-01-01');
    targetUrl = `${VND_BASE}/stock_prices?q=code:${code}~date:gte:${from}&sort=date:asc&size=${VND_PAGE_SIZE}`;
    ttl = CACHE_TTL_PRICES;
    transform = normalizeVndPrices;
    paginate = true;
  } else if (path === '/api/vnd/profile') {
    const code = sanitizeTicker(url.searchParams.get('code'));
    if (!code) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/company_profiles?q=code:${code}&size=10`;
  } else if (path === '/api/vnd/personnel') {
    const code = sanitizeTicker(url.searchParams.get('code'));
    if (!code) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/personnel?q=code:${code}&size=200`;
    transform = filterPersonnel;
  } else if (path === '/api/vnd/forecast') {
    const code = sanitizeTicker(url.searchParams.get('code'));
    if (!code) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/company_forecast?q=code:${code}~fiscalYear:gte:2020&sort=fiscalYear:asc&size=100`;
  } else if (path === '/api/vci/details') {
    const ticker = sanitizeTicker(url.searchParams.get('ticker'));
    if (!ticker) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/details?ticker=${ticker}`;
    isVci = true;
  } else if (path === '/api/vci/shareholder') {
    const ticker = sanitizeTicker(url.searchParams.get('ticker'));
    if (!ticker) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/shareholder`;
    isVci = true;
  } else if (path === '/api/vci/relationship') {
    const ticker = sanitizeTicker(url.searchParams.get('ticker'));
    if (!ticker) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/relationship`;
    isVci = true;
  } else if (path === '/api/vci/statistics-financial') {
    const ticker = sanitizeTicker(url.searchParams.get('ticker'));
    if (!ticker) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/statistics-financial`;
    isVci = true;
  } else {
    return jsonResponse({ error: 'Endpoint không nằm trong whitelist' }, 404, allowOrigin);
  }

  // Cache API lookup — khoá theo URL đích đã làm sạch, không theo query người gọi gửi lên.
  const cache = caches.default;
  const cacheKey = new Request(`${url.origin}${url.pathname}?target=${encodeURIComponent(targetUrl)}`, { method: 'GET' });
  const cached = await cache.match(cacheKey);
  if (cached) {
    const data = await cached.text();
    return new Response(data, {
      status: 200,
      headers: {
        'Content-Type': 'application/json; charset=utf-8',
        'X-Cache': 'HIT',
        ...corsHeaders(allowOrigin),
      },
    });
  }

  if (isVci) {
    headers['Referer'] = VCI_ORIGIN;
    headers['Origin'] = VCI_ORIGIN;
    try {
      await vciThrottle();
    } catch (err) {
      return jsonResponse({ error: err.message }, 429, allowOrigin);
    }
  }

  let upstream;
  try {
    upstream = await fetchWithTimeout(targetUrl, { headers });
  } catch (err) {
    return jsonResponse({ error: 'Không kết nối được nguồn dữ liệu', detail: err.name }, 502, allowOrigin);
  }

  if (!upstream.ok) {
    return jsonResponse({ error: `Nguồn dữ liệu trả HTTP ${upstream.status}` }, upstream.status === 429 ? 429 : 502, allowOrigin);
  }

  let json;
  try {
    json = await upstream.json();
  } catch {
    return jsonResponse({ error: 'Dữ liệu nguồn không phải JSON hợp lệ' }, 502, allowOrigin);
  }

  // Giá lịch sử có thể dài hơn 1 trang (size=2500): lấy tiếp các trang còn lại rồi gộp vào json.data.
  if (paginate && Array.isArray(json?.data)) {
    const totalPages = Math.min(Number(json.totalPages) || 1, VND_MAX_PAGES);
    for (let page = 2; page <= totalPages; page++) {
      try {
        const r = await fetchWithTimeout(`${targetUrl}&page=${page}`, { headers });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const more = await r.json();
        if (!Array.isArray(more?.data)) throw new Error('thiếu data');
        json.data = json.data.concat(more.data);
      } catch (err) {
        // Thiếu trang thì không trả dữ liệu cụt (và không cache) — báo lỗi để client thử lại.
        return jsonResponse({ error: `Không tải đủ trang giá ${page}/${totalPages}`, detail: String(err.message || err) }, 502, allowOrigin);
      }
    }
  }

  const outObj = transform ? transform(json) : json;
  const bodyText = JSON.stringify(outObj);

  const toCache = new Response(bodyText, {
    status: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': `public, max-age=${ttl}`,
    },
  });
  await cache.put(cacheKey, toCache);

  return new Response(bodyText, {
    status: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'X-Cache': 'MISS',
      ...corsHeaders(allowOrigin),
    },
  });
}

// ===== Lịch chạy: Cron Trigger -> GitHub workflow_dispatch =====
// Chuỗi cron phải khớp Y HỆT mảng `crons` trong wrangler.toml (UTC).
const CRON_WORKFLOWS = {
  '0 1 * * *': ['market.yml', 'news.yml'], // 08:00 giờ VN, mỗi ngày (kể cả cuối tuần, lễ)
};
// Mỗi lần kích hoạt gửi kèm input `source=cloudflare`. Workflow ghi nó vào tên lượt chạy (run-name),
// nhờ đó job canh của lịch dự phòng 08:30 nhận ra Cloudflare đã kích hoạt rồi (khác với bấm tay).
// Hai workflow market.yml / news.yml BẮT BUỘC khai báo input `source`, nếu không GitHub trả HTTP 422.
const DISPATCH_SOURCE = 'cloudflare';
const GH_DISPATCH_RETRIES = 2;       // thử lại tối đa 2 lần sau lần đầu
const GH_RETRY_DELAY_MS = 5000;      // cách nhau 5 giây

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Gọi GitHub API kích hoạt workflow; thành công = HTTP 204. Không bao giờ in token ra log.
async function dispatchWorkflow(env, file) {
  const missing = ['GH_OWNER', 'GH_REPO', 'GH_TOKEN'].filter(
    (k) => !env[k] || String(env[k]).startsWith('THAY_')
  );
  if (missing.length) throw new Error(`Thiếu cấu hình: ${missing.join(', ')}`);

  const url = `https://api.github.com/repos/${env.GH_OWNER}/${env.GH_REPO}/actions/workflows/${file}/dispatches`;
  const ref = env.GH_REF && !String(env.GH_REF).startsWith('THAY_') ? env.GH_REF : 'main';
  let lastErr = '';
  for (let attempt = 0; attempt <= GH_DISPATCH_RETRIES; attempt++) {
    if (attempt > 0) await sleep(GH_RETRY_DELAY_MS);
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${env.GH_TOKEN}`,
          'Accept': 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
          'User-Agent': 'p-market-worker', // GitHub bắt buộc có User-Agent
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ref, inputs: { source: DISPATCH_SOURCE } }),
      });
      if (res.status === 204) {
        console.log(`Đã kích hoạt ${file} (ref=${ref})`);
        return;
      }
      const body = (await res.text()).slice(0, 500);
      lastErr = `HTTP ${res.status} ${body}`;
      console.error(`Kích hoạt ${file} thất bại (lần ${attempt + 1}): ${lastErr}`);
    } catch (e) {
      lastErr = String(e && e.message || e);
      console.error(`Kích hoạt ${file} lỗi mạng (lần ${attempt + 1}): ${lastErr}`);
    }
  }
  throw new Error(`Không kích hoạt được ${file} sau ${GH_DISPATCH_RETRIES + 1} lần: ${lastErr}`);
}

export default {
  async fetch(request, env) {
    const allowOrigin = getCorsOrigin(request, env);
    if (request.method === 'OPTIONS') {
      if (!allowOrigin) return new Response(null, { status: 403 });
      return new Response(null, { status: 204, headers: corsHeaders(allowOrigin) });
    }

    // Nếu có Origin header mà không khớp ALLOWED_ORIGIN -> chặn CORS
    if (request.headers.has('Origin') && !allowOrigin) {
      return jsonResponse({ error: 'Origin không được phép' }, 403, null);
    }

    if (!checkRateLimit(request)) {
      return jsonResponse({ error: 'Quá nhiều yêu cầu, vui lòng thử lại sau' }, 429, allowOrigin);
    }

    const url = new URL(request.url);
    if (url.pathname === '/api/health') {
      return jsonResponse({ ok: true, time: new Date().toISOString() }, 200, allowOrigin);
    }
    if (url.pathname === '/api/watchlist') {
      return handleWatchlist(request, env, allowOrigin);
    }
    if (url.pathname === '/api/prefs') {
      return handlePrefs(request, env, allowOrigin);
    }
    if (url.pathname === '/api/vci/valuation-inputs') {
      if (request.method !== 'GET') return jsonResponse({ error: 'Chỉ hỗ trợ GET' }, 405, allowOrigin);
      return handleValuationInputs(url, allowOrigin);
    }
    if (url.pathname.startsWith('/api/vnd/') || url.pathname.startsWith('/api/vci/')) {
      return handleProxy(request, url, allowOrigin);
    }
    return jsonResponse({ error: 'Không tìm thấy endpoint' }, 404, allowOrigin);
  },

  // Cron Trigger (cấu hình trong wrangler.toml): kích hoạt workflow GitHub tương ứng
  async scheduled(event, env, ctx) {
    const files = CRON_WORKFLOWS[event.cron];
    if (!files) {
      console.error(`Cron lạ "${event.cron}": không có trong CRON_WORKFLOWS (phải khớp wrangler.toml)`);
      throw new Error(`Cron không được hỗ trợ: ${event.cron}`);
    }
    // Kích hoạt từng workflow độc lập: 1 cái lỗi không chặn cái còn lại; có lỗi thì báo thất bại sau cùng.
    ctx.waitUntil((async () => {
      const results = await Promise.allSettled(files.map((f) => dispatchWorkflow(env, f)));
      const failed = results.filter((r) => r.status === 'rejected');
      if (failed.length) {
        throw new Error(failed.map((r) => String(r.reason && r.reason.message || r.reason)).join(' | '));
      }
    })());
  },
};
