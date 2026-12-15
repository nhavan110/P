/**
 * Cloudflare Worker cho tab Thị trường (repo P)
 * 1. API Watchlist: GET/PUT /api/watchlist lưu trong Cloudflare KV (key = SHA-256(mã bí mật))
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
  const entry = ipHits.get(ip);
  if (!entry || now - entry.start > RATE_LIMIT_WINDOW_MS) {
    ipHits.set(ip, { start: now, count: 1 });
    return true;
  }
  entry.count += 1;
  if (ipHits.size > 5000) ipHits.clear();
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

async function handleWatchlist(request, env, allowOrigin) {
  if (!env.WATCHLIST_KV) {
    return jsonResponse({ error: 'Chưa cấu hình WATCHLIST_KV trên Worker' }, 503, allowOrigin);
  }
  const secret = extractSecret(request);
  if (!secret || secret.length < 4) {
    return jsonResponse({ error: 'Thiếu mã bí mật (Authorization >= 4 ký tự)' }, 401, allowOrigin);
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
    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ error: 'JSON không hợp lệ' }, 400, allowOrigin);
    }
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
    const payload = {
      tickers: clean,
      updatedAt: Number(body?.updatedAt) || Date.now(),
    };
    await env.WATCHLIST_KV.put(kvKey, JSON.stringify(payload));
    return jsonResponse({ ok: true, ...payload }, 200, allowOrigin);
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
      return {
        date: r.date,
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

  if (path === '/api/vnd/prices') {
    const code = sanitizeTicker(url.searchParams.get('code'));
    if (!code) return jsonResponse({ error: 'Mã CK không hợp lệ' }, 400, allowOrigin);
    const from = sanitizeDate(url.searchParams.get('from'), '2022-01-01');
    targetUrl = `${VND_BASE}/stock_prices?q=code:${code}~date:gte:${from}&sort=date:asc&size=2500`;
    ttl = CACHE_TTL_PRICES;
    transform = normalizeVndPrices;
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

  // Cache API lookup
  const cache = caches.default;
  const cacheKey = new Request(url.toString(), { method: 'GET' });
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
    const now = Date.now();
    const wait = VCI_MIN_GAP_MS - (now - lastVciUpstreamAt);
    if (wait > 0) {
      await new Promise((r) => setTimeout(r, wait));
    }
    lastVciUpstreamAt = Date.now();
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
    if (url.pathname.startsWith('/api/vnd/') || url.pathname.startsWith('/api/vci/')) {
      return handleProxy(request, url, allowOrigin);
    }
    return jsonResponse({ error: 'Không tìm thấy endpoint' }, 404, allowOrigin);
  },
};
