var __defProp = Object.defineProperty;
var __name = (target, value) => __defProp(target, "name", { value, configurable: true });

// src/index.js
var VND_BASE = "https://api-finfo.vndirect.com.vn/v4";
var VCI_BASE = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company";
var VCI_ORIGIN = "https://trading.vietcap.com.vn/";
var CACHE_TTL_PRICES = 900;
var CACHE_TTL_PROFILE = 43200;
var VCI_MIN_GAP_MS = 3e3;
var RATE_LIMIT_WINDOW_MS = 6e4;
var RATE_LIMIT_MAX = 80;
var lastVciUpstreamAt = 0;
var ipHits = /* @__PURE__ */ new Map();
function sanitizeTicker(raw) {
  const s = String(raw || "").trim().toUpperCase();
  return /^[A-Z0-9]{1,10}$/.test(s) ? s : null;
}
__name(sanitizeTicker, "sanitizeTicker");
function sanitizeDate(raw, fallback) {
  const s = String(raw || "").trim();
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : fallback;
}
__name(sanitizeDate, "sanitizeDate");
function getCorsOrigin(request, env) {
  const origin = request.headers.get("Origin") || "";
  const allowed = (env.ALLOWED_ORIGIN || "https://nhavan110.github.io").replace(/\/+$/, "");
  if (origin === allowed) return origin;
  if (env.DEV_MODE === "1" && /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)) {
    return origin;
  }
  return null;
}
__name(getCorsOrigin, "getCorsOrigin");
function corsHeaders(allowOrigin) {
  const h = {
    "Vary": "Origin",
    "Access-Control-Allow-Methods": "GET, PUT, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    "Access-Control-Max-Age": "86400"
  };
  if (allowOrigin) h["Access-Control-Allow-Origin"] = allowOrigin;
  return h;
}
__name(corsHeaders, "corsHeaders");
function jsonResponse(body, status, allowOrigin, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...corsHeaders(allowOrigin),
      ...extraHeaders
    }
  });
}
__name(jsonResponse, "jsonResponse");
function checkRateLimit(request) {
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const now = Date.now();
  const entry = ipHits.get(ip);
  if (!entry || now - entry.start > RATE_LIMIT_WINDOW_MS) {
    ipHits.set(ip, { start: now, count: 1 });
    return true;
  }
  entry.count += 1;
  if (ipHits.size > 5e3) ipHits.clear();
  return entry.count <= RATE_LIMIT_MAX;
}
__name(checkRateLimit, "checkRateLimit");
async function sha256Hex(text) {
  const data = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}
__name(sha256Hex, "sha256Hex");
function extractSecret(request) {
  const auth = (request.headers.get("Authorization") || "").trim();
  if (!auth) return "";
  if (auth.toLowerCase().startsWith("bearer ")) return auth.slice(7).trim();
  return auth;
}
__name(extractSecret, "extractSecret");
async function handleWatchlist(request, env, allowOrigin) {
  if (!env.WATCHLIST_KV) {
    return jsonResponse({ error: "Ch\u01B0a c\u1EA5u h\xECnh WATCHLIST_KV tr\xEAn Worker" }, 503, allowOrigin);
  }
  const secret = extractSecret(request);
  if (!secret || secret.length < 4) {
    return jsonResponse({ error: "Thi\u1EBFu m\xE3 b\xED m\u1EADt (Authorization >= 4 k\xFD t\u1EF1)" }, 401, allowOrigin);
  }
  const kvKey = "wl:" + await sha256Hex(secret);
  if (request.method === "GET") {
    const raw = await env.WATCHLIST_KV.get(kvKey);
    if (!raw) return jsonResponse({ ok: true, tickers: [], updatedAt: null }, 200, allowOrigin);
    try {
      const parsed = JSON.parse(raw);
      return jsonResponse({ ok: true, tickers: parsed.tickers || [], updatedAt: parsed.updatedAt || null }, 200, allowOrigin);
    } catch {
      return jsonResponse({ ok: true, tickers: [], updatedAt: null }, 200, allowOrigin);
    }
  }
  if (request.method === "PUT") {
    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ error: "JSON kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    }
    const rawList = Array.isArray(body?.tickers) ? body.tickers : null;
    if (!rawList) {
      return jsonResponse({ error: "Thi\u1EBFu m\u1EA3ng tickers" }, 400, allowOrigin);
    }
    const seen = /* @__PURE__ */ new Set();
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
      updatedAt: Number(body?.updatedAt) || Date.now()
    };
    await env.WATCHLIST_KV.put(kvKey, JSON.stringify(payload));
    return jsonResponse({ ok: true, ...payload }, 200, allowOrigin);
  }
  return jsonResponse({ error: "Ch\u1EC9 h\u1ED7 tr\u1EE3 GET v\xE0 PUT" }, 405, allowOrigin);
}
__name(handleWatchlist, "handleWatchlist");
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
    updatedDate: r.updatedDate ?? null
  }));
  return { ...payload, data: safeRows };
}
__name(filterPersonnel, "filterPersonnel");
function normalizeVndPrices(payload) {
  const rows = Array.isArray(payload?.data) ? payload.data : [];
  const bars = rows.map((r) => {
    const mul = 1e3;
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
      volume: Number(r.nmVolume ?? 0)
    };
  }).filter(Boolean);
  return { code: rows[0]?.code || null, count: bars.length, data: bars };
}
__name(normalizeVndPrices, "normalizeVndPrices");
async function fetchWithTimeout(url, options, timeoutMs = 15e3) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }
}
__name(fetchWithTimeout, "fetchWithTimeout");
async function handleProxy(request, url, allowOrigin) {
  if (request.method !== "GET") {
    return jsonResponse({ error: "Proxy ch\u1EC9 h\u1ED7 tr\u1EE3 GET" }, 405, allowOrigin);
  }
  const path = url.pathname;
  let targetUrl = null;
  let headers = { "User-Agent": "P-market-worker/1.0", "Accept": "application/json" };
  let ttl = CACHE_TTL_PROFILE;
  let isVci = false;
  let transform = null;
  if (path === "/api/vnd/prices") {
    const code = sanitizeTicker(url.searchParams.get("code"));
    if (!code) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    const from = sanitizeDate(url.searchParams.get("from"), "2022-01-01");
    targetUrl = `${VND_BASE}/stock_prices?q=code:${code}~date:gte:${from}&sort=date:asc&size=2500`;
    ttl = CACHE_TTL_PRICES;
    transform = normalizeVndPrices;
  } else if (path === "/api/vnd/profile") {
    const code = sanitizeTicker(url.searchParams.get("code"));
    if (!code) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/company_profiles?q=code:${code}&size=10`;
  } else if (path === "/api/vnd/personnel") {
    const code = sanitizeTicker(url.searchParams.get("code"));
    if (!code) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/personnel?q=code:${code}&size=200`;
    transform = filterPersonnel;
  } else if (path === "/api/vnd/forecast") {
    const code = sanitizeTicker(url.searchParams.get("code"));
    if (!code) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VND_BASE}/company_forecast?q=code:${code}~fiscalYear:gte:2020&sort=fiscalYear:asc&size=100`;
  } else if (path === "/api/vci/details") {
    const ticker = sanitizeTicker(url.searchParams.get("ticker"));
    if (!ticker) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/details?ticker=${ticker}`;
    isVci = true;
  } else if (path === "/api/vci/shareholder") {
    const ticker = sanitizeTicker(url.searchParams.get("ticker"));
    if (!ticker) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/shareholder`;
    isVci = true;
  } else if (path === "/api/vci/relationship") {
    const ticker = sanitizeTicker(url.searchParams.get("ticker"));
    if (!ticker) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/relationship`;
    isVci = true;
  } else if (path === "/api/vci/statistics-financial") {
    const ticker = sanitizeTicker(url.searchParams.get("ticker"));
    if (!ticker) return jsonResponse({ error: "M\xE3 CK kh\xF4ng h\u1EE3p l\u1EC7" }, 400, allowOrigin);
    targetUrl = `${VCI_BASE}/${ticker}/statistics-financial`;
    isVci = true;
  } else {
    return jsonResponse({ error: "Endpoint kh\xF4ng n\u1EB1m trong whitelist" }, 404, allowOrigin);
  }
  const cache = caches.default;
  const cacheKey = new Request(url.toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) {
    const data = await cached.text();
    return new Response(data, {
      status: 200,
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "X-Cache": "HIT",
        ...corsHeaders(allowOrigin)
      }
    });
  }
  if (isVci) {
    headers["Referer"] = VCI_ORIGIN;
    headers["Origin"] = VCI_ORIGIN;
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
    return jsonResponse({ error: "Kh\xF4ng k\u1EBFt n\u1ED1i \u0111\u01B0\u1EE3c ngu\u1ED3n d\u1EEF li\u1EC7u", detail: err.name }, 502, allowOrigin);
  }
  if (!upstream.ok) {
    return jsonResponse({ error: `Ngu\u1ED3n d\u1EEF li\u1EC7u tr\u1EA3 HTTP ${upstream.status}` }, upstream.status === 429 ? 429 : 502, allowOrigin);
  }
  let json;
  try {
    json = await upstream.json();
  } catch {
    return jsonResponse({ error: "D\u1EEF li\u1EC7u ngu\u1ED3n kh\xF4ng ph\u1EA3i JSON h\u1EE3p l\u1EC7" }, 502, allowOrigin);
  }
  const outObj = transform ? transform(json) : json;
  const bodyText = JSON.stringify(outObj);
  const toCache = new Response(bodyText, {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": `public, max-age=${ttl}`
    }
  });
  await cache.put(cacheKey, toCache);
  return new Response(bodyText, {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "X-Cache": "MISS",
      ...corsHeaders(allowOrigin)
    }
  });
}
__name(handleProxy, "handleProxy");
var src_default = {
  async fetch(request, env) {
    const allowOrigin = getCorsOrigin(request, env);
    if (request.method === "OPTIONS") {
      if (!allowOrigin) return new Response(null, { status: 403 });
      return new Response(null, { status: 204, headers: corsHeaders(allowOrigin) });
    }
    if (request.headers.has("Origin") && !allowOrigin) {
      return jsonResponse({ error: "Origin kh\xF4ng \u0111\u01B0\u1EE3c ph\xE9p" }, 403, null);
    }
    if (!checkRateLimit(request)) {
      return jsonResponse({ error: "Qu\xE1 nhi\u1EC1u y\xEAu c\u1EA7u, vui l\xF2ng th\u1EED l\u1EA1i sau" }, 429, allowOrigin);
    }
    const url = new URL(request.url);
    if (url.pathname === "/api/health") {
      return jsonResponse({ ok: true, time: (/* @__PURE__ */ new Date()).toISOString() }, 200, allowOrigin);
    }
    if (url.pathname === "/api/watchlist") {
      return handleWatchlist(request, env, allowOrigin);
    }
    if (url.pathname.startsWith("/api/vnd/") || url.pathname.startsWith("/api/vci/")) {
      return handleProxy(request, url, allowOrigin);
    }
    return jsonResponse({ error: "Kh\xF4ng t\xECm th\u1EA5y endpoint" }, 404, allowOrigin);
  }
};

// ../../../../AppData/Local/npm-cache/_npx/32026684e21afda6/node_modules/wrangler/templates/middleware/middleware-ensure-req-body-drained.ts
var drainBody = /* @__PURE__ */ __name(async (request, env, _ctx, middlewareCtx) => {
  try {
    return await middlewareCtx.next(request, env);
  } finally {
    try {
      if (request.body !== null && !request.bodyUsed) {
        const reader = request.body.getReader();
        while (!(await reader.read()).done) {
        }
      }
    } catch (e) {
      console.error("Failed to drain the unused request body.", e);
    }
  }
}, "drainBody");
var middleware_ensure_req_body_drained_default = drainBody;

// ../../../../AppData/Local/npm-cache/_npx/32026684e21afda6/node_modules/wrangler/templates/middleware/middleware-miniflare3-json-error.ts
function reduceError(e) {
  return {
    name: e?.name,
    message: e?.message ?? String(e),
    stack: e?.stack,
    cause: e?.cause === void 0 ? void 0 : reduceError(e.cause)
  };
}
__name(reduceError, "reduceError");
var jsonError = /* @__PURE__ */ __name(async (request, env, _ctx, middlewareCtx) => {
  try {
    return await middlewareCtx.next(request, env);
  } catch (e) {
    const error = reduceError(e);
    const body = JSON.stringify(error);
    const headers = {
      "Content-Type": "application/json",
      "MF-Experimental-Error-Stack": "true"
    };
    const encoded = encodeURIComponent(body);
    if (encoded.length <= 8192) {
      headers["MF-Experimental-Error-Stack-Payload"] = encoded;
    }
    return new Response(body, { status: 500, headers });
  }
}, "jsonError");
var middleware_miniflare3_json_error_default = jsonError;

// .wrangler/tmp/bundle-VGkChE/middleware-insertion-facade.js
var __INTERNAL_WRANGLER_MIDDLEWARE__ = [
  middleware_ensure_req_body_drained_default,
  middleware_miniflare3_json_error_default
];
var middleware_insertion_facade_default = src_default;

// ../../../../AppData/Local/npm-cache/_npx/32026684e21afda6/node_modules/wrangler/templates/middleware/common.ts
var __facade_middleware__ = [];
function __facade_register__(...args) {
  __facade_middleware__.push(...args.flat());
}
__name(__facade_register__, "__facade_register__");
function __facade_invokeChain__(request, env, ctx, dispatch, middlewareChain) {
  const [head, ...tail] = middlewareChain;
  const middlewareCtx = {
    dispatch,
    next(newRequest, newEnv) {
      return __facade_invokeChain__(newRequest, newEnv, ctx, dispatch, tail);
    }
  };
  return head(request, env, ctx, middlewareCtx);
}
__name(__facade_invokeChain__, "__facade_invokeChain__");
function __facade_invoke__(request, env, ctx, dispatch, finalMiddleware) {
  return __facade_invokeChain__(request, env, ctx, dispatch, [
    ...__facade_middleware__,
    finalMiddleware
  ]);
}
__name(__facade_invoke__, "__facade_invoke__");

// .wrangler/tmp/bundle-VGkChE/middleware-loader.entry.ts
var __Facade_ScheduledController__ = class ___Facade_ScheduledController__ {
  constructor(scheduledTime, cron, noRetry) {
    this.scheduledTime = scheduledTime;
    this.cron = cron;
    this.#noRetry = noRetry;
  }
  scheduledTime;
  cron;
  static {
    __name(this, "__Facade_ScheduledController__");
  }
  #noRetry;
  noRetry() {
    if (!(this instanceof ___Facade_ScheduledController__)) {
      throw new TypeError("Illegal invocation");
    }
    this.#noRetry();
  }
};
function wrapExportedHandler(worker) {
  if (__INTERNAL_WRANGLER_MIDDLEWARE__ === void 0 || __INTERNAL_WRANGLER_MIDDLEWARE__.length === 0) {
    return worker;
  }
  for (const middleware of __INTERNAL_WRANGLER_MIDDLEWARE__) {
    __facade_register__(middleware);
  }
  const fetchDispatcher = /* @__PURE__ */ __name(function(request, env, ctx) {
    if (worker.fetch === void 0) {
      throw new Error("Handler does not export a fetch() function.");
    }
    return worker.fetch(request, env, ctx);
  }, "fetchDispatcher");
  return {
    ...worker,
    fetch(request, env, ctx) {
      const dispatcher = /* @__PURE__ */ __name(function(type, init) {
        if (type === "scheduled" && worker.scheduled !== void 0) {
          const controller = new __Facade_ScheduledController__(
            Date.now(),
            init.cron ?? "",
            () => {
            }
          );
          return worker.scheduled(controller, env, ctx);
        }
      }, "dispatcher");
      return __facade_invoke__(request, env, ctx, dispatcher, fetchDispatcher);
    }
  };
}
__name(wrapExportedHandler, "wrapExportedHandler");
function wrapWorkerEntrypoint(klass) {
  if (__INTERNAL_WRANGLER_MIDDLEWARE__ === void 0 || __INTERNAL_WRANGLER_MIDDLEWARE__.length === 0) {
    return klass;
  }
  for (const middleware of __INTERNAL_WRANGLER_MIDDLEWARE__) {
    __facade_register__(middleware);
  }
  return class extends klass {
    #fetchDispatcher = /* @__PURE__ */ __name((request, env, ctx) => {
      this.env = env;
      this.ctx = ctx;
      if (super.fetch === void 0) {
        throw new Error("Entrypoint class does not define a fetch() function.");
      }
      return super.fetch(request);
    }, "#fetchDispatcher");
    #dispatcher = /* @__PURE__ */ __name((type, init) => {
      if (type === "scheduled" && super.scheduled !== void 0) {
        const controller = new __Facade_ScheduledController__(
          Date.now(),
          init.cron ?? "",
          () => {
          }
        );
        return super.scheduled(controller);
      }
    }, "#dispatcher");
    fetch(request) {
      return __facade_invoke__(
        request,
        this.env,
        this.ctx,
        this.#dispatcher,
        this.#fetchDispatcher
      );
    }
  };
}
__name(wrapWorkerEntrypoint, "wrapWorkerEntrypoint");
var WRAPPED_ENTRY;
if (typeof middleware_insertion_facade_default === "object") {
  WRAPPED_ENTRY = wrapExportedHandler(middleware_insertion_facade_default);
} else if (typeof middleware_insertion_facade_default === "function") {
  WRAPPED_ENTRY = wrapWorkerEntrypoint(middleware_insertion_facade_default);
}
var middleware_loader_entry_default = WRAPPED_ENTRY;
export {
  __INTERNAL_WRANGLER_MIDDLEWARE__,
  middleware_loader_entry_default as default
};
//# sourceMappingURL=index.js.map
