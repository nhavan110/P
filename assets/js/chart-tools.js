// ── Biểu đồ giá + các pane định giá / chỉ báo (kiểu TradingView) ──
// Dữ liệu định giá đọc từ data/stocks/<MÃ>.json (workflow "Update Stocks" nối thêm mỗi ngày, tính sẵn theo ngày).
// Mã chưa có file → vẫn vẽ giá + RSI/MACD từ Worker (chỉ không có pane định giá).
// Giá trị định giá ÂM được giữ nguyên trên biểu đồ (đường 0 nét đứt); trung vị / độ lệch chuẩn chỉ tính trên các giá trị dương.
const PREFS_KEY_CHART2 = 'ptv1.chart2';          // toàn bộ trạng thái biểu đồ lần đóng gần nhất: chu kỳ nến, khoảng xem, chỉ báo, khối lượng...
const PREFS_KEY_DRAW_STYLE = 'ptv1.drawStyle';   // màu / độ dày đang chọn cho nét vẽ mới
// Khoá cũ: chỉ đọc 1 lần để chuyển sang khoá mới
const PREFS_KEY_CHART_PANES = 'ptv1.chartPanes';
const PREFS_KEY_CHART_RANGE = 'ptv1.chartRange';
const PREFS_KEY_CHART_TF = 'ptv1.chartTf';
const PREFS_KEY_CHART_SMA = 'ptv1.chartSma';
const PREFS_KEY_CHART_VOL = 'ptv1.chartVol';
const PREFS_KEY_CHART_MAGNET = 'ptv1.chartMagnet';
const mktDrawKey = t => 'ptv1.drawings.' + t;

// Chu kỳ mỗi cột (nến): gộp theo lịch
const MKT_TF_DEFS = [
  { id: 'D',  label: 'D',  tip: '1 ngày' },
  { id: 'W',  label: 'W',  tip: '1 tuần' },
  { id: '1M', label: '1M', tip: '1 tháng' },
  { id: '3M', label: '3M', tip: '3 tháng (quý)' },
  { id: '6M', label: '6M', tip: '6 tháng' },
  { id: '1Y', label: '1Y', tip: '1 năm' },
];
// [id, nhãn ngắn, mô tả]
const MKT_RANGES = [
  ['3M', '3M', '3 tháng gần nhất'], ['6M', '6M', '6 tháng gần nhất'], ['1Y', '1Y', '1 năm gần nhất'],
  ['3Y', '3Y', '3 năm gần nhất'], ['5Y', '5Y', '5 năm gần nhất'], ['MAX', 'All', 'Toàn bộ lịch sử'],
];
const MKT_IND_COLORS = ['#2962ff', '#ff6d00', '#e91e63', '#9c27b0', '#00bcd4', '#f2a900', '#4caf50', '#ff5252'];

// Chỉ báo: tham số nhập tay (kind: overlay = vẽ chồng lên giá; pane = pane riêng bên dưới)
const MKT_IND_DEFS = {
  sma:  { label: 'SMA',  name: 'Trung bình động đơn giản', kind: 'overlay', params: [{ k: 'n', label: 'Chu kỳ', def: 20, min: 1, max: 400 }] },
  ema:  { label: 'EMA',  name: 'Trung bình động hàm mũ',  kind: 'overlay', params: [{ k: 'n', label: 'Chu kỳ', def: 20, min: 1, max: 400 }] },
  bb:   { label: 'BB',   name: 'Dải Bollinger',           kind: 'overlay', params: [{ k: 'n', label: 'Chu kỳ', def: 20, min: 2, max: 400 }, { k: 'k', label: 'Độ lệch', def: 2, min: 0.1, max: 10, step: 0.1 }] },
  rsi:  { label: 'RSI',  name: 'Sức mạnh tương đối',      kind: 'pane',    color: '#7e57c2', params: [{ k: 'n', label: 'Chu kỳ', def: 14, min: 2, max: 200 }] },
  macd: { label: 'MACD', name: 'MACD',                    kind: 'pane',    color: '#2962ff', params: [{ k: 'f', label: 'Nhanh', def: 12, min: 1, max: 200 }, { k: 's', label: 'Chậm', def: 26, min: 2, max: 400 }, { k: 'g', label: 'Tín hiệu', def: 9, min: 1, max: 100 }] },
  pe:   { label: 'P/E',            kind: 'pane', val: true, field: 'pe',   unit: 'x', color: '#b388ff', params: [] },
  pb:   { label: 'P/B',            kind: 'pane', val: true, field: 'pb',   unit: 'x', color: '#2ec4e0', params: [] },
  ps:   { label: 'P/S',            kind: 'pane', val: true, field: 'ps',   unit: 'x', color: '#35c78f', params: [] },
  eveb: { label: 'EV/EBITDA',      kind: 'pane', val: true, field: 'eveb', unit: 'x', color: '#e6ac4d', params: [] },
  evs:  { label: 'EV/Sales',       kind: 'pane', val: true, field: 'evs',  unit: 'x', color: '#ee6470', params: [] },
  dy:   { label: 'Tỷ suất cổ tức', kind: 'pane', val: true, field: 'dy',   unit: '%', color: '#f08fc0', events: true, params: [] },
};
const MKT_CALC_TYPES = ['sma', 'ema', 'bb', 'rsi', 'macd'];
const MKT_VAL_TYPES = ['pe', 'pb', 'ps', 'eveb', 'evs', 'dy'];

function mktIndLabel(ind) {
  const d = MKT_IND_DEFS[ind.type], p = ind.p || {};
  if (ind.type === 'sma' || ind.type === 'ema' || ind.type === 'rsi') return `${d.label} ${p.n}`;
  if (ind.type === 'bb') return `${d.label} ${p.n}, ${p.k}`;
  if (ind.type === 'macd') return `${d.label} ${p.f}, ${p.s}, ${p.g}`;
  return d.label;
}
function mktCleanParams(type, raw) {
  const out = {};
  for (const q of MKT_IND_DEFS[type].params) {
    let v = Number(raw && raw[q.k]);
    if (!isFinite(v)) v = q.def;
    v = Math.min(q.max, Math.max(q.min, v));
    out[q.k] = q.step ? Math.round(v / q.step) * q.step : Math.round(v);
    if (q.step) out[q.k] = Number(out[q.k].toFixed(2));
  }
  if (type === 'macd' && out.s <= out.f) out.s = out.f + 1;
  return out;
}
function mktNewIndId(type, list) {
  if (!list.some(x => x.id === type)) return type;
  let i = 2;
  while (list.some(x => x.id === type + '_' + i)) i++;
  return type + '_' + i;
}
function mktNextColor(list) {
  const used = new Set(list.map(x => x.color));
  return MKT_IND_COLORS.find(c => !used.has(c)) || MKT_IND_COLORS[list.length % MKT_IND_COLORS.length];
}
function mktMakeInd(type, raw, list, color) {
  const d = MKT_IND_DEFS[type];
  return { id: mktNewIndId(type, list), type, color: color || d.color || mktNextColor(list), p: mktCleanParams(type, raw) };
}

// Đọc trạng thái biểu đồ đã lưu (hoặc chuyển từ khoá cũ). Lần đầu tiên chưa có gì: nến ngày, 1 năm, chỉ có khối lượng.
function mktLoadChartPrefs() {
  const tfOk = x => MKT_TF_DEFS.some(d => d.id === x);
  const rangeOk = x => x === 'CUSTOM' || MKT_RANGES.some(r => r[0] === x);
  const v = loadPref(PREFS_KEY_CHART2);
  const cp = { tf: 'D', range: '1Y', view: null, ind: [], vol: true, magnet: false, log: false, chartType: 'candles', lineColor: '#2962ff', compares: [] };
  if (v && typeof v === 'object' && Array.isArray(v.ind)) {
    if (tfOk(v.tf)) cp.tf = v.tf;
    if (rangeOk(v.range)) cp.range = v.range;
    if (v.view && typeof v.view === 'object' && tfOk(v.view.tf)) cp.view = v.view;
    cp.vol = v.vol !== false; cp.magnet = v.magnet === true; cp.log = v.log === true;
    if (v.chartType === 'line' || v.chartType === 'candles') cp.chartType = v.chartType;
    if (/^#[0-9a-f]{6}$/i.test(v.lineColor)) cp.lineColor = v.lineColor;
    if (Array.isArray(v.compares)) {
      const seen = new Set();
      for (const c of v.compares) {
        const tk = String(c?.ticker || '').trim().toUpperCase();
        if (!/^[A-Z0-9]{1,10}$/.test(tk) || seen.has(tk)) continue;
        seen.add(tk);
        cp.compares.push({ ticker: tk, color: /^#[0-9a-f]{6}$/i.test(c?.color) ? c.color : mktNextColor(cp.compares) });
      }
    }
    for (const x of v.ind) {
      if (!x || !MKT_IND_DEFS[x.type]) continue;
      if (MKT_IND_DEFS[x.type].val && cp.ind.some(y => y.type === x.type)) continue;
      const item = { id: mktNewIndId(x.type, cp.ind), type: x.type, color: /^#[0-9a-f]{6}$/i.test(x.color) ? x.color : (MKT_IND_DEFS[x.type].color || mktNextColor(cp.ind)), p: mktCleanParams(x.type, x.p) };
      if (/^#[0-9a-f]{6}$/i.test(x.maColor)) item.maColor = x.maColor;
      if (/^#[0-9a-f]{6}$/i.test(x.sigColor)) item.sigColor = x.sigColor;
      cp.ind.push(item);
    }
    if (cp.range === 'CUSTOM' && !cp.view) cp.range = '1Y';
    return cp;
  }
  // chuyển từ khoá cũ (nếu người dùng đã từng chỉnh biểu đồ)
  const oTf = loadPref(PREFS_KEY_CHART_TF), oRange = loadPref(PREFS_KEY_CHART_RANGE);
  const oSma = loadPref(PREFS_KEY_CHART_SMA), oPanes = loadPref(PREFS_KEY_CHART_PANES);
  const oVol = loadPref(PREFS_KEY_CHART_VOL), oMag = loadPref(PREFS_KEY_CHART_MAGNET);
  if (tfOk(oTf)) cp.tf = oTf;
  if (rangeOk(oRange)) cp.range = oRange;
  if (oVol === false) cp.vol = false;
  if (oMag === true) cp.magnet = true;
  const OLD = { 6: '#f5d547', 12: '#ff9f43', 24: '#2ec4e0', 36: '#35c78f', 60: '#9181f0', 120: '#f08fc0' };
  if (oSma && typeof oSma === 'object') {
    for (const p of [6, 12, 24, 36, 60, 120]) if (oSma[p]) cp.ind.push(mktMakeInd('sma', { n: p }, cp.ind, OLD[p]));
  }
  if (Array.isArray(oPanes)) {
    for (const id of oPanes) if (MKT_IND_DEFS[id] && MKT_IND_DEFS[id].kind === 'pane' && !cp.ind.some(y => y.type === id)) cp.ind.push(mktMakeInd(id, {}, cp.ind));
  }
  return cp;
}
function mktSaveChartPrefs() { savePref(PREFS_KEY_CHART2, mktState.cp); }
mktState.cp = mktLoadChartPrefs();
mktState.stockCache = {};
// Sau khi kéo thiết lập từ Worker: nạp lại phần đã đọc sẵn vào bộ nhớ lúc tải trang.
function mktReloadSyncedPrefs() {
  try { mktState.cp = mktLoadChartPrefs(); } catch (e) { /* bỏ qua */ }
  try {
    const v = JSON.parse(localStorage.getItem('ptv1.macroCharts') || 'null');
    if (Array.isArray(v) && v.length) mktState.macroCharts = v;
  } catch (e) { /* bỏ qua */ }
}

// ── Chart tools (thuần) ──

function mktTfKey(date, tf) {
  const y = date.slice(0, 4), m = Number(date.slice(5, 7));
  if (tf === 'W') {   // tuần bắt đầu từ thứ Hai
    const d = new Date(date + 'T00:00:00Z');
    return new Date(d.getTime() - ((d.getUTCDay() + 6) % 7) * 864e5).toISOString().slice(0, 10);
  }
  if (tf === '1M') return y + '-' + m;
  if (tf === '3M') return y + '-Q' + Math.ceil(m / 3);
  if (tf === '6M') return y + '-H' + Math.ceil(m / 6);
  if (tf === '1Y') return y;
  return date;
}

// Gộp nến ngày thành nến tuần/tháng/quý/...: mở = phiên đầu, đóng = phiên cuối, cao/thấp = max/min, KL = tổng.
// Chuỗi định giá lấy giá trị cuối cùng có dữ liệu trong kỳ. time = phiên đầu kỳ, endDate = phiên cuối kỳ.
function mktAggregate(bars, val, tf) {
  if (tf === 'D') return { bars: bars.map(b => ({ ...b, endDate: b.date })), val };
  const out = [], groups = [];
  let key = null;
  bars.forEach((b, i) => {
    const k = mktTfKey(b.date, tf);
    if (k !== key) {
      key = k;
      out.push({ date: b.date, endDate: b.date, open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume || 0 });
      groups.push([i, i]);
    } else {
      const g = out[out.length - 1];
      g.endDate = b.date; g.close = b.close; g.volume += b.volume || 0;
      if (b.high > g.high) g.high = b.high;
      if (b.low < g.low) g.low = b.low;
      groups[groups.length - 1][1] = i;
    }
  });
  let vAgg = null;
  if (val) {
    vAgg = {};
    for (const id of Object.keys(val)) {
      const arr = val[id];
      if (!Array.isArray(arr)) { vAgg[id] = arr; continue; }
      vAgg[id] = groups.map(([a, z]) => { for (let i = z; i >= a; i--) if (arr[i] != null) return arr[i]; return null; });
    }
  }
  return { bars: out, val: vAgg };
}

function mktRangeFrom(lastDate, range) {
  const m = /^(\d+)([MY])$/.exec(range);
  if (!m) return null;
  const d = new Date(lastDate + 'T00:00:00Z');
  if (m[2] === 'M') d.setUTCMonth(d.getUTCMonth() - Number(m[1]));
  else d.setUTCFullYear(d.getUTCFullYear() - Number(m[1]));
  return d.toISOString().slice(0, 10);
}

function mktMedian(sortedAsc) {
  const n = sortedAsc.length;
  if (!n) return null;
  return n % 2 ? sortedAsc[(n - 1) / 2] : (sortedAsc[n / 2 - 1] + sortedAsc[n / 2]) / 2;
}

// Trung vị + độ lệch chuẩn (tổng thể) của các giá trị DƯƠNG. Các đường vẽ ở trung vị và trung vị ± 1σ.
function mktBands(values) {
  const pos = values.filter(v => v != null && v > 0).sort((a, b) => a - b);
  const n = pos.length;
  if (!n) return null;
  const mean = pos.reduce((s, v) => s + v, 0) / n;
  const sd = Math.sqrt(pos.reduce((s, v) => s + (v - mean) * (v - mean), 0) / n);
  return { n, median: mktMedian(pos), mean, sd, low: pos[0], high: pos[n - 1], sorted: pos };
}

function mktAlpha(hex, a) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

// Quy đổi qua lại giữa chỉ số cột (logical) và thời điểm thật (ms) — nội suy/ngoại suy — để nét vẽ tồn tại khi đổi chu kỳ cột.
function mktMakeTimeMap(dates) {
  const ms = dates.map(d => Date.parse(d + 'T00:00:00Z'));
  const n = ms.length;
  const k = Math.max(1, Math.min(n - 1, 12));
  const tail = n > 1 ? (ms[n - 1] - ms[n - 1 - k]) / k : 864e5;
  const head = n > 1 ? (ms[k] - ms[0]) / k : 864e5;
  return {
    toMs(l) {
      if (!n) return null;
      if (l <= 0) return ms[0] + l * head;
      if (l >= n - 1) return ms[n - 1] + (l - (n - 1)) * tail;
      const i = Math.floor(l);
      return ms[i] + (l - i) * (ms[i + 1] - ms[i]);
    },
    toLogical(t) {
      if (!n) return null;
      if (t <= ms[0]) return (t - ms[0]) / head;
      if (t >= ms[n - 1]) return n - 1 + (t - ms[n - 1]) / tail;
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (ms[mid] <= t) lo = mid; else hi = mid; }
      return lo + (t - ms[lo]) / (ms[lo + 1] - ms[lo]);
    },
  };
}

// Hồi quy tuyến tính y = a + b·i trên các cột i1..i2 (bỏ cột null); sd = độ lệch chuẩn của phần dư
function mktRegression(values, i1, i2) {
  const lo = Math.max(0, Math.min(i1, i2)), hi = Math.min(values.length - 1, Math.max(i1, i2));
  let n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (let i = lo; i <= hi; i++) {
    const y = values[i];
    if (y == null || !isFinite(y)) continue;
    n++; sx += i; sy += y; sxx += i * i; sxy += i * y;
  }
  if (n < 2) return null;
  const den = n * sxx - sx * sx;
  if (!den) return null;
  const b = (n * sxy - sx * sy) / den, a = (sy - b * sx) / n;
  let ss = 0;
  for (let i = lo; i <= hi; i++) {
    const y = values[i];
    if (y == null || !isFinite(y)) continue;
    const e = y - (a + b * i);
    ss += e * e;
  }
  return { a, b, sd: Math.sqrt(ss / n), lo, hi, n };
}

// Hình học của 1 nét vẽ (theo toạ độ pixel của pane). cv = { xl(logical), yp(price), w, tm, values, fmt }
// d = { type: 'trend' | 'hline' | 'reg' | 'chan', pts: [{ t: ms, p: giá }] }
function mktDrawGeom(d, cv) {
  const out = { lines: [], fills: [], labels: [], handles: [] };
  const pts = d.pts || [];
  const ok = v => v != null && isFinite(v);
  const line = (x1, y1, x2, y2, dash, w) => { if (ok(x1) && ok(y1) && ok(x2) && ok(y2)) out.lines.push({ x1, y1, x2, y2, dash: !!dash, w: w || 1 }); };
  const handle = (x, y) => { if (ok(x) && ok(y)) out.handles.push({ x, y }); };
  const lg = t => cv.tm.toLogical(t);
  if (d.type === 'hline') {
    if (!pts.length) return out;
    const y = cv.yp(pts[0].p);
    if (!ok(y)) return out;
    line(0, y, cv.w, y, false, 1.5);
    out.labels.push({ x: cv.w, y, text: cv.fmt(pts[0].p) });
    handle(cv.w * 0.5, y);
    return out;
  }
  if (pts.length < 2) return out;
  const l0 = lg(pts[0].t), l1 = lg(pts[1].t);
  const x0 = cv.xl(l0), x1 = cv.xl(l1), y0 = cv.yp(pts[0].p), y1 = cv.yp(pts[1].p);
  if (d.type === 'trend') {
    line(x0, y0, x1, y1, false, 1.5);
    handle(x0, y0); handle(x1, y1);
    return out;
  }
  if (d.type === 'reg') {
    const rg = mktRegression(cv.values, Math.round(Math.min(l0, l1)), Math.round(Math.max(l0, l1)));
    if (!rg) return out;
    const f = i => rg.a + rg.b * i, K = 2;
    const xa = cv.xl(rg.lo), xb = cv.xl(rg.hi);
    const ya = cv.yp(f(rg.lo)), yb = cv.yp(f(rg.hi));
    const yau = cv.yp(f(rg.lo) + K * rg.sd), ybu = cv.yp(f(rg.hi) + K * rg.sd);
    const yal = cv.yp(f(rg.lo) - K * rg.sd), ybl = cv.yp(f(rg.hi) - K * rg.sd);
    line(xa, ya, xb, yb, false, 1.5);
    line(xa, yau, xb, ybu, true, 1);
    line(xa, yal, xb, ybl, true, 1);
    if ([xa, xb, yau, ybu, yal, ybl].every(ok)) out.fills.push([[xa, yau], [xb, ybu], [xb, ybl], [xa, yal]]);
    handle(xa, ya); handle(xb, yb);
    return out;
  }
  if (d.type === 'chan') {
    line(x0, y0, x1, y1, false, 1.5);
    handle(x0, y0); handle(x1, y1);
    if (pts.length < 3) return out;
    const m = l1 === l0 ? 0 : (pts[1].p - pts[0].p) / (l1 - l0);
    const l2 = lg(pts[2].t);
    const off = pts[2].p - (pts[0].p + m * (l2 - l0));
    const y0b = cv.yp(pts[0].p + off), y1b = cv.yp(pts[1].p + off);
    const y0m = cv.yp(pts[0].p + off / 2), y1m = cv.yp(pts[1].p + off / 2);
    line(x0, y0b, x1, y1b, false, 1.5);
    line(x0, y0m, x1, y1m, true, 1);
    if ([x0, x1, y0, y1, y0b, y1b].every(ok)) out.fills.push([[x0, y0], [x1, y1], [x1, y1b], [x0, y0b]]);
    handle(cv.xl(l2), cv.yp(pts[2].p));
    return out;
  }
  return out;
}

function mktSegDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - x1) * dx + (py - y1) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const cx = x1 + t * dx, cy = y1 + t * dy;
  return Math.hypot(px - cx, py - cy);
}

function mktHitDist(geom, px, py) {
  let best = Infinity;
  for (const l of geom.lines) best = Math.min(best, mktSegDist(px, py, l.x1, l.y1, l.x2, l.y2));
  return best;
}

function mktPaintGeom(ctx, geom, color, selected, lw) {
  ctx.save();
  for (const poly of geom.fills) {
    ctx.beginPath();
    poly.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.fillStyle = mktAlpha(color, 0.1);
    ctx.fill();
  }
  ctx.strokeStyle = color;
  for (const l of geom.lines) {
    ctx.beginPath();
    ctx.setLineDash(l.dash ? [5, 4] : []);
    const base = lw || 2;
    ctx.lineWidth = (l.w >= 1.5 ? base : Math.max(1, base * 0.6)) + (selected ? 1 : 0);
    ctx.moveTo(l.x1, l.y1); ctx.lineTo(l.x2, l.y2);
    ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.font = '11px system-ui, sans-serif';
  ctx.textBaseline = 'middle';
  for (const lb of geom.labels) {
    const w = ctx.measureText(lb.text).width + 10;
    ctx.fillStyle = color;
    ctx.fillRect(lb.x - w, lb.y - 9, w, 18);
    ctx.fillStyle = mktInk(color);
    ctx.fillText(lb.text, lb.x - w + 5, lb.y + 0.5);
  }
  if (selected) {
    for (const h of geom.handles) {
      ctx.beginPath();
      ctx.arc(h.x, h.y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = '#fff'; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = color; ctx.stroke();
    }
  }
  ctx.restore();
}
// ── hết Chart tools ──

// Ưu tiên file đã lưu; không có thì lấy giá trực tiếp qua Worker (không có định giá)
async function mktLoadStock(t) {
  if (mktState.stockCache[t]) return mktState.stockCache[t];
  let doc = null;
  try {
    const r = await fetch(`data/stocks/${t}.json?_=${Date.now()}`);
    if (r.ok) { const j = await r.json(); if (j?.px?.d?.length) doc = j; }
  } catch { /* chưa có file */ }
  let bars, val = null;
  if (doc) {
    const p = doc.px;
    bars = p.d.map((d, i) => ({ date: d, open: p.o[i], high: p.h[i], low: p.l[i], close: p.c[i], volume: p.v[i] }));
    val = doc.val || null;
  } else {
    const res = await mktFetchJson(`${mktWorkerBase()}/api/vnd/prices?code=${t}&from=2018-01-01`, {}, 30000);
    bars = Array.isArray(res.data) ? res.data : [];
  }
  return (mktState.stockCache[t] = { doc, bars, val });
}

// ── Bộ công cụ vẽ kiểu TradingView: đường thẳng, đường ngang, hồi quy, kênh song song + nam châm ──
// Mỗi nét vẽ thuộc 1 pane ('main' hoặc id chỉ báo), lưu theo mã trong localStorage, điểm lưu bằng (thời điểm ms, giá)
// nên vẫn đúng khi đổi chu kỳ cột. Mỗi nét có màu và độ dày riêng (thanh kiểu dáng nổi trên biểu đồ).
// Vẽ bằng primitive của thư viện → tự co giãn theo zoom/kéo/đổi cỡ pane.
const MKT_DRAW_SWATCHES = ['#f23645', '#ff9800', '#fdd835', '#4caf50', '#089981', '#2962ff', '#9c27b0', '#e91e63', '#ffffff', '#9598a1'];

function mktInk(hex) {   // chữ đen hay trắng trên nền màu hex
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return '#111';
  const n = parseInt(m[1], 16);
  return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) > 150 ? '#111' : '#fff';
}

// Điện thoại không có sự kiện "dblclick" (iOS không bắn, Android chỉ bắn khi cho zoom đúp) → tự nhận diện chạm 2 lần
// rồi phát ra 1 sự kiện dblclick tại đúng điểm chạm, để mọi chỗ đang dùng nhấn đúp (đổi màu nét vẽ, đường giá, chỉ báo, so sánh) chạy được bằng ngón tay.
function mktEnableDoubleTap(box) {
  if (box.__dtap) return;
  box.__dtap = true;
  let lastDblAt = -Infinity, lastTap = null, startT = null;
  // chặn bản thứ hai nếu cả sự kiện thật lẫn sự kiện giả cùng bắn (tránh mở bảng màu 2 lần)
  box.addEventListener('dblclick', ev => {
    const now = performance.now();
    if (now - lastDblAt < 700) { ev.stopImmediatePropagation(); ev.stopPropagation(); return; }
    lastDblAt = now;
  }, true);
  box.addEventListener('touchstart', ev => {
    startT = ev.touches.length === 1 ? { x: ev.touches[0].clientX, y: ev.touches[0].clientY, t: performance.now() } : null;
  }, { capture: true, passive: true });
  box.addEventListener('touchend', ev => {
    const t = ev.changedTouches[0];
    if (!startT || ev.touches.length || !t) { startT = null; return; }
    const now = performance.now();
    const isTap = now - startT.t < 300 && Math.hypot(t.clientX - startT.x, t.clientY - startT.y) < 12;
    startT = null;
    if (!isTap) { lastTap = null; return; }
    if (lastTap && now - lastTap.t < 350 && Math.hypot(t.clientX - lastTap.x, t.clientY - lastTap.y) < 30) {
      lastTap = null;
      if (ev.cancelable) ev.preventDefault();   // không để trình duyệt bắn thêm mousedown/click giả → bảng màu không bị đóng ngay
      const target = document.elementFromPoint(t.clientX, t.clientY) || box;
      target.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true, view: window, clientX: t.clientX, clientY: t.clientY }));
    } else {
      lastTap = { x: t.clientX, y: t.clientY, t: now };
    }
  }, { capture: true, passive: false });
}

function mktSetupDrawing(o) {
  const { chart, box, tm, infos, ticker } = o;
  const tools = document.getElementById('chTools');
  const styleEl = document.getElementById('chStyle');
  const COLORS = { trend: '#2962ff', hline: '#ff9800', reg: '#089981', chan: '#9c27b0' };
  const NEED = { trend: 2, hline: 1, reg: 2, chan: 3 };
  const HINT = {
    cursor: 'Bấm vào nét vẽ để chọn · Kéo điểm hoặc nét để chỉnh · Nhấn đúp (chạm 2 lần) để đổi màu · Delete để xoá',
    trend: 'Đường thẳng: bấm điểm đầu, rồi điểm cuối',
    hline: 'Đường ngang: bấm vào mức giá cần vẽ',
    reg: 'Hồi quy: bấm điểm đầu, rồi điểm cuối đoạn cần hồi quy',
    chan: 'Kênh song song: bấm 2 điểm của đường gốc, rồi 1 điểm để kéo đường song song',
  };
  const saved = loadPref(mktDrawKey(ticker));
  const sv = loadPref(PREFS_KEY_DRAW_STYLE) || {};
  const st = {
    tool: 'cursor', magnet: mktState.cp.magnet, draft: null, sel: null,
    style: { color: /^#[0-9a-f]{6}$/i.test(sv.color) ? sv.color : null, lw: [1, 2, 3, 4].includes(sv.lw) ? sv.lw : 2 },
    list: (Array.isArray(saved) ? saved : []).filter(d => d && NEED[d.type] && Array.isArray(d.pts) && d.pts.length >= NEED[d.type]),
  };
  const coarse = !!(window.matchMedia && window.matchMedia('(pointer:coarse)').matches);   // ngón tay: vùng chạm rộng hơn con chuột
  const undoStack = [], redoStack = [];
  const cloneList = (arr = st.list) => JSON.parse(JSON.stringify(arr));
  const pushUndo = (snap) => {
    undoStack.push(snap);
    if (undoStack.length > 60) undoStack.shift();
    redoStack.length = 0;
  };
  const colorOf = d => (/^#[0-9a-f]{6}$/i.test(d.color) ? d.color : COLORS[d.type]);
  const ts = () => chart.timeScale();

  const cvFor = i => ({
    xl: l => ts().logicalToCoordinate(l), yp: p => infos[i].series.priceToCoordinate(p),
    w: ts().width(), tm, values: infos[i].values, fmt: infos[i].fmt,
  });
  const draftAsDrawing = () => {
    const d = st.draft;
    if (!d) return null;
    const pts = d.prev && d.pts.length < NEED[d.type] ? [...d.pts, d.prev] : d.pts;
    return { type: d.type, pane: d.pane, pts, color: st.style.color || COLORS[d.type], lw: st.style.lw };
  };
  const itemsFor = key => {
    const items = st.list.filter(d => d.pane === key).map(d => ({ d, sel: d.id === st.sel }));
    const dr = draftAsDrawing();
    if (dr && dr.pane === key) items.push({ d: dr, sel: true });
    return items;
  };

  const prims = infos.map((inf, i) => {
    const renderer = {
      draw(target) {
        target.useMediaCoordinateSpace(({ context }) => {
          const cv = cvFor(i);
          for (const it of itemsFor(inf.key)) mktPaintGeom(context, mktDrawGeom(it.d, cv), colorOf(it.d), it.sel, it.d.lw || 2);
        });
      },
    };
    const view = { zOrder: () => 'top', renderer: () => renderer };
    const prim = { _req: null, attached(p) { prim._req = p.requestUpdate; }, detached() { prim._req = null; }, paneViews: () => [view], updateAllViews() {} };
    inf.series.attachPrimitive(prim);
    return prim;
  });
  const refresh = () => prims.forEach(p => p._req && p._req());
  const save = () => savePref(mktDrawKey(ticker), st.list);
  const saveStyle = () => savePref(PREFS_KEY_DRAW_STYLE, st.style);
  const selected = () => (st.sel ? st.list.find(x => x.id === st.sel) : null);

  // ── Thanh kiểu dáng (màu, độ dày, xoá): hiện khi đang chọn nét vẽ hoặc đang dùng công cụ vẽ ──
  let styleDismissed = false, barSelSeen = null, barToolSeen = 'cursor';
  const renderStyle = () => {
    const d = selected();
    // đổi nét được chọn / đổi công cụ thì hiện lại thanh; bấm ✕ hoặc chọn xong màu (cảm ứng) thì ẩn cho đỡ vướng
    if (st.sel !== barSelSeen || st.tool !== barToolSeen) { styleDismissed = false; barSelSeen = st.sel; barToolSeen = st.tool; }
    const show = (!!d || st.tool !== 'cursor') && !styleDismissed;
    styleEl.hidden = !show;
    if (!show) return;
    const cur = (d ? colorOf(d) : (st.style.color || COLORS[st.tool])).toLowerCase();
    const lw = d ? (d.lw || 2) : st.style.lw;
    styleEl.innerHTML =
      `<button type="button" class="lwb" data-sclose title="Ẩn thanh này" aria-label="Ẩn thanh màu">✕</button><span class="ch-sep v"></span>`
      + MKT_DRAW_SWATCHES.map(c => `<button type="button" class="sw${c === cur ? ' on' : ''}" data-sc="${c}" style="background:${c}" title="${c}"></button>`).join('')
      + `<label class="sw custom${MKT_DRAW_SWATCHES.includes(cur) ? '' : ' on'}" title="Chọn màu khác"><input type="color" data-scustom value="${cur}"></label>`
      + `<span class="ch-sep v"></span>`
      + [1, 2, 3, 4].map(w => `<button type="button" class="lwb${w === lw ? ' on' : ''}" data-lw="${w}" title="Độ dày ${w}"><i style="height:${w}px"></i></button>`).join('')
      + (d ? `<span class="ch-sep v"></span><button type="button" class="lwb" data-sdel title="Xoá nét đang chọn (Delete)"><svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${MKT_TOOL_ICONS.del}</svg></button>` : '');
  };
  let styleSnap = null;
  const applyColor = (c, final) => {
    const d = selected();
    if (d && !styleSnap) styleSnap = cloneList();
    if (d) d.color = c;
    st.style.color = c;
    refresh();
    if (final) {
      if (d && styleSnap) { pushUndo(styleSnap); styleSnap = null; save(); }
      if (coarse) styleDismissed = true;      // điện thoại: chọn xong màu thì tự ẩn thanh
      saveStyle(); renderStyle(); updateUi();
    }
  };

  const btn = sel => tools.querySelector(sel);
  const updateUi = () => {
    tools.querySelectorAll('[data-tool]').forEach(b => b.classList.toggle('active', b.dataset.tool === st.tool));
    btn('[data-act="magnet"]').classList.toggle('active', st.magnet);
    btn('[data-act="del"]').disabled = !st.sel;
    const uBtn = document.querySelector('[data-act="undo"]');
    const rBtn = document.querySelector('[data-act="redo"]');
    if (uBtn) uBtn.disabled = !undoStack.length;
    if (rBtn) rBtn.disabled = !redoStack.length;
    box.classList.toggle('ch-drawing', st.tool !== 'cursor');
    const txt = st.draft ? `${HINT[st.draft.type]} (${st.draft.pts.length}/${NEED[st.draft.type]})` : HINT[st.tool] + (st.magnet ? ' · Nam châm: bật' : '');
    const hintEl = document.getElementById('chHint');
    if (hintEl) hintEl.textContent = txt;
    if (mktState.drawCtl) mktState.drawCtl.hint = txt;
    renderStyle();
  };
  const setTool = t => { st.tool = t; st.draft = null; refresh(); updateUi(); };
  const setMagnet = on => {
    st.magnet = on; mktState.cp.magnet = on; mktSaveChartPrefs();
    chart.applyOptions({ crosshair: { mode: on ? o.LWC.CrosshairMode.MagnetOHLC : o.LWC.CrosshairMode.Normal } });
    updateUi();
  };
  const removeSel = () => {
    if (!st.sel) return;
    pushUndo(cloneList());
    st.list = st.list.filter(d => d.id !== st.sel);
    st.sel = null; save(); refresh(); updateUi();
  };
  const undo = () => {
    if (!undoStack.length) return;
    redoStack.push(cloneList());
    st.list = undoStack.pop();
    if (st.sel && !st.list.some(x => x.id === st.sel)) st.sel = null;
    st.draft = null;
    save(); refresh(); updateUi();
  };
  const redo = () => {
    if (!redoStack.length) return;
    undoStack.push(cloneList());
    st.list = redoStack.pop();
    if (st.sel && !st.list.some(x => x.id === st.sel)) st.sel = null;
    st.draft = null;
    save(); refresh(); updateUi();
  };

  // Điều khiển do shell của biểu đồ gọi (gắn 1 lần, trỏ tới bản mới nhất)
  mktState.drawCtl = {
    undo, redo,
    canUndo: () => undoStack.length > 0,
    canRedo: () => redoStack.length > 0,
    toolClick(e) {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.tool) setTool(st.tool === b.dataset.tool ? 'cursor' : b.dataset.tool);
      else if (b.dataset.act === 'magnet') setMagnet(!st.magnet);
      else if (b.dataset.act === 'del') removeSel();
      else if (b.dataset.act === 'clear') {
        if (!st.list.length) return;
        if (!window.confirm(`Xoá tất cả ${st.list.length} nét vẽ của ${ticker}?`)) return;
        pushUndo(cloneList());
        st.list = []; st.sel = null; st.draft = null; save(); refresh(); updateUi();
      }
    },
    styleClick(e) {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.sc) { styleSnap = null; applyColor(b.dataset.sc, true); }
      else if (b.dataset.lw) {
        const w = Number(b.dataset.lw), d = selected();
        if (d && d.lw !== w) { pushUndo(cloneList()); d.lw = w; save(); }
        st.style.lw = w; saveStyle(); refresh();
        if (coarse) styleDismissed = true;
        updateUi();
      } else if ('sclose' in b.dataset) { styleDismissed = true; renderStyle(); }
      else if ('sdel' in b.dataset) removeSel();
    },
    styleInput(e) { if (e.target.matches('[data-scustom]')) applyColor(e.target.value, e.type === 'change'); },
  };

  // ── Chuột (vẽ + chọn + kéo điểm/nét vẽ) ──
  const inLegend = ev => !!(ev.target && ev.target.closest && ev.target.closest('.ch-lg, .tvx-style'));
  const locate = ev => {
    const br = box.getBoundingClientRect();
    const x = ev.clientX - br.left;
    if (x < 0 || x > ts().width()) return null;          // ngoài vùng vẽ (trục giá bên phải)
    const ps = chart.panes();
    for (let i = 0; i < ps.length && i < infos.length; i++) {
      const el = ps[i].getHTMLElement();
      if (!el) continue;
      const r = el.getBoundingClientRect();
      if (ev.clientY >= r.top && ev.clientY < r.bottom) return { i, x, y: ev.clientY - r.top };
    }
    return null;
  };
  const locateInPane = (ev, paneIdx) => {
    const br = box.getBoundingClientRect();
    const x = Math.max(0, Math.min(ts().width(), ev.clientX - br.left));
    const el = chart.panes()[paneIdx]?.getHTMLElement();
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { i: paneIdx, x, y: Math.max(0, Math.min(r.height, ev.clientY - r.top)) };
  };
  const pointFrom = loc => {
    const inf = infos[loc.i];
    let l = ts().coordinateToLogical(loc.x);
    let price = inf.series.coordinateToPrice(loc.y);
    if (l == null || price == null) return null;
    if (st.magnet) {            // nam châm: dính vào cột gần nhất, và vào giá (O/H/L/C hoặc giá trị chỉ số) gần con trỏ nhất
      const idx = Math.max(0, Math.min(o.n - 1, Math.round(l)));
      l = idx;
      let best = null, bd = Infinity;
      for (const c of inf.snap(idx)) {
        const yc = inf.series.priceToCoordinate(c);
        if (yc == null) continue;
        const dd = Math.abs(yc - loc.y);
        if (dd < bd) { bd = dd; best = c; }
      }
      if (best != null) price = best;
    }
    return { key: inf.key, pt: { t: tm.toMs(l), p: price }, l, p: price };
  };
  const commit = () => {
    const d = st.draft;
    const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    pushUndo(cloneList());
    st.list.push({ id, type: d.type, pane: d.pane, pts: d.pts, color: st.style.color || COLORS[d.type], lw: st.style.lw });
    st.draft = null; st.sel = id; st.tool = 'cursor';
    save();
  };
  let down = null, drag = null, suppressClick = false;
  const HIT_HANDLE = coarse ? 22 : 10, HIT_LINE = coarse ? 14 : 7, TAP_SLOP = coarse ? 12 : 4;
  const findHit = (loc) => {
    const key = infos[loc.i].key, cv = cvFor(loc.i);
    // Ưu tiên handle của nét đang chọn
    if (st.sel) {
      const sd = st.list.find(x => x.id === st.sel && x.pane === key);
      if (sd) {
        const gm = mktDrawGeom(sd, cv);
        for (let hi = 0; hi < gm.handles.length; hi++) {
          const h = gm.handles[hi];
          if (Math.hypot(loc.x - h.x, loc.y - h.y) <= HIT_HANDLE) return { d: sd, handleIdx: hi };
        }
      }
    }
    let bestD = null, bd = HIT_LINE;
    for (const d of st.list) {
      if (d.pane !== key) continue;
      const dist = mktHitDist(mktDrawGeom(d, cv), loc.x, loc.y);
      if (dist < bd) { bd = dist; bestD = d; }
    }
    return bestD ? { d: bestD, handleIdx: -1 } : null;
  };
  const onDown = ev => {
    if (inLegend(ev)) return;
    const p = ev.touches ? ev.touches[0] : ev;
    down = { x: p.clientX, y: p.clientY };
    const loc = locate(p);
    if (st.tool !== 'cursor') {
      if (loc) ev.stopPropagation();   // đang vẽ: không cho biểu đồ kéo/cuộn
      return;
    }
    if (!loc || (ev.button != null && ev.button !== 0)) return;
    const hit = findHit(loc);
    if (!hit) return;
    ev.stopPropagation();
    st.sel = hit.d.id;
    const inf = infos[loc.i];
    const l0 = ts().coordinateToLogical(loc.x);
    const p0 = inf.series.coordinateToPrice(loc.y);
    if (l0 == null || p0 == null) return;
    drag = {
      id: hit.d.id,
      paneIdx: loc.i,
      mode: hit.handleIdx >= 0 ? 'handle' : 'move',
      handleIdx: hit.handleIdx,
      startL: l0,
      startP: p0,
      origPts: JSON.parse(JSON.stringify(hit.d.pts)),
      snapshot: cloneList(),
      moved: false,
    };
    refresh(); updateUi();
  };
  // Xử lý 1 lần "bấm" (chọn nét / đặt điểm vẽ). Dùng chung cho chuột (click) và cảm ứng (touchend).
  const handleTap = (pt, ev, moved) => {
    const loc = locate(pt);
    if (st.tool === 'cursor') {
      if (moved || !loc) return;
      const hit = findHit(loc);
      st.sel = hit ? hit.d.id : null;
      if (hit) styleDismissed = false;      // chạm lại vào nét đang chọn thì hiện lại thanh màu
      refresh(); updateUi();
      return;
    }
    if (!loc) return;
    ev.stopPropagation();
    const pf = pointFrom(loc);
    if (!pf) return;
    if (st.draft && st.draft.pane !== pf.key) return;           // mọi điểm của 1 nét phải cùng 1 pane
    if (!st.draft) st.draft = { type: st.tool, pane: pf.key, pts: [], prev: null };
    st.draft.pts.push(pf.pt);
    if (st.draft.pts.length >= NEED[st.draft.type]) commit(); else st.draft.prev = pf.pt;
    refresh(); updateUi();
  };
  let lastTouchTapAt = -Infinity, tapStart = null;
  const onClick = ev => {
    if (inLegend(ev)) return;
    if (suppressClick) { suppressClick = false; return; }
    if (performance.now() - lastTouchTapAt < 800) return;      // lần chạm này đã xử lý ở touchend
    const moved = down && Math.hypot(ev.clientX - down.x, ev.clientY - down.y) > TAP_SLOP;
    handleTap(ev, ev, moved);
  };
  const onTapStart = ev => {
    const t = ev.touches[0];
    tapStart = (!inLegend(ev) && ev.touches.length === 1 && t) ? { x: t.clientX, y: t.clientY, t: performance.now() } : null;
  };
  const onTapEnd = ev => {
    const s0 = tapStart; tapStart = null;
    const t = ev.changedTouches[0];
    if (!s0 || !t || ev.touches.length || inLegend(ev)) return;
    if (drag && drag.moved) return;                              // vừa kéo nét vẽ, không phải bấm
    if (performance.now() - s0.t > 500 || Math.hypot(t.clientX - s0.x, t.clientY - s0.y) > TAP_SLOP) return;
    lastTouchTapAt = performance.now();
    handleTap(t, ev, false);
  };
  const onMove = ev => {
    const p = ev.touches ? ev.touches[0] : ev;
    if (drag) {
      const loc = locateInPane(p, drag.paneIdx);
      if (!loc) return;
      const d = st.list.find(x => x.id === drag.id);
      if (!d) return;
      const inf = infos[drag.paneIdx];
      if (drag.mode === 'handle') {
        const pf = pointFrom(loc);
        if (!pf) return;
        if (d.type === 'hline') d.pts[0].p = pf.pt.p;
        else if (d.type === 'reg') {
          const origOrder = tm.toLogical(drag.origPts[0].t) <= tm.toLogical(drag.origPts[1].t);
          const idx = drag.handleIdx === 0 ? (origOrder ? 0 : 1) : (origOrder ? 1 : 0);
          d.pts[idx].t = pf.pt.t;
        } else if (d.pts[drag.handleIdx]) {
          d.pts[drag.handleIdx] = pf.pt;
        }
      } else {
        const l = ts().coordinateToLogical(loc.x);
        const price = inf.series.coordinateToPrice(loc.y);
        if (l == null || price == null) return;
        const dl = l - drag.startL, dp = price - drag.startP;
        if (d.type === 'hline') {
          d.pts[0].p = drag.origPts[0].p + dp;
        } else {
          for (let k = 0; k < d.pts.length; k++) {
            const ol = tm.toLogical(drag.origPts[k].t);
            d.pts[k] = { t: tm.toMs(ol + dl), p: drag.origPts[k].p + dp };
          }
        }
      }
      drag.moved = true;
      refresh();
      return;
    }
    if (st.draft) {
      const loc = locate(p);
      if (!loc || infos[loc.i].key !== st.draft.pane) return;
      const pf = pointFrom(loc);
      if (pf) { st.draft.prev = pf.pt; refresh(); }
      return;
    }
    if (st.tool === 'cursor') {
      const loc = locate(p);
      const hit = loc ? findHit(loc) : null;
      box.style.cursor = hit ? (hit.handleIdx >= 0 ? 'grab' : 'move') : '';
    }
  };
  const onUp = () => {
    if (!drag) return;
    if (drag.moved) {
      pushUndo(drag.snapshot);
      save();
      updateUi();
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 0);
    }
    drag = null;
  };
  // Double-click nét vẽ -> chọn nét & mở bảng chọn màu
  const onDblClick = ev => {
    if (inLegend(ev) || st.tool !== 'cursor') return;
    const loc = locate(ev);
    if (!loc) return;
    const hit = findHit(loc);
    if (!hit) return;
    ev.stopPropagation();
    st.sel = hit.d.id;
    refresh(); updateUi();
    if (typeof o.onPickColor === 'function') {
      let snap = null;
      o.onPickColor(ev, colorOf(hit.d),
        c => { if (!snap) snap = cloneList(); hit.d.color = c; st.style.color = c; refresh(); },
        c => { if (snap) { pushUndo(snap); snap = null; save(); } saveStyle(); renderStyle(); updateUi(); }
      );
    }
  };
  box.addEventListener('mousedown', onDown, true);
  box.addEventListener('touchstart', onDown, { capture: true, passive: true });
  box.addEventListener('click', onClick, true);
  box.addEventListener('touchstart', onTapStart, { capture: true, passive: true });
  box.addEventListener('touchend', onTapEnd, { capture: true, passive: true });
  box.addEventListener('dblclick', onDblClick, true);
  window.addEventListener('mousemove', onMove);
  const onTouchMove = ev => { if ((drag || st.draft) && ev.cancelable) ev.preventDefault(); onMove(ev); };   // đang kéo/vẽ: không cho trang cuộn theo ngón tay
  window.addEventListener('touchmove', onTouchMove, { passive: false });
  window.addEventListener('mouseup', onUp);
  window.addEventListener('touchend', onUp);

  // ── Bàn phím (gỡ handler cũ mỗi lần vẽ lại biểu đồ) ──
  if (mktState.drawKeyHandler) document.removeEventListener('keydown', mktState.drawKeyHandler);
  mktState.drawKeyHandler = ev => {
    const tag = (ev.target && ev.target.tagName) || '';
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(tag)) return;
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey) {
      const k = ev.key.toLowerCase();
      if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); undo(); return; }
      if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); redo(); return; }
    }
    if (ev.key === 'Delete' || ev.key === 'Backspace') { if (st.sel) { ev.preventDefault(); removeSel(); } }
    else if (ev.key === 'Escape') { if (st.draft || st.tool !== 'cursor') setTool('cursor'); else if (st.sel) { st.sel = null; refresh(); updateUi(); } }
  };
  document.addEventListener('keydown', mktState.drawKeyHandler);
  mktState.drawCleanup = () => {
    box.removeEventListener('dblclick', onDblClick, true);
    window.removeEventListener('mousemove', onMove);
    window.removeEventListener('touchmove', onTouchMove);
    window.removeEventListener('mouseup', onUp);
    window.removeEventListener('touchend', onUp);
  };

  chart.applyOptions({ crosshair: { mode: st.magnet ? o.LWC.CrosshairMode.MagnetOHLC : o.LWC.CrosshairMode.Normal } });
  updateUi();
  refresh();
}

const MKT_TOOL_ICONS = {
  cursor: '<path d="M5 3l11 6.5-4.8 1.3L8.6 16z"/>',
  trend: '<path d="M3.5 16.5L16.5 3.5"/><circle cx="3.5" cy="16.5" r="1.8"/><circle cx="16.5" cy="3.5" r="1.8"/>',
  hline: '<path d="M2 10h16"/><circle cx="10" cy="10" r="1.8"/>',
  reg: '<path d="M3 14l14-6"/><path d="M3 9.5l14-6M3 18.5l14-6" stroke-dasharray="2 2"/>',
  chan: '<path d="M3 12.5L14 4M6 18l11-8.5"/><path d="M4.5 15.2l11-8.6" stroke-dasharray="2 2"/>',
  magnet: '<path d="M5 3v7a5 5 0 0010 0V3h-3v7a2 2 0 01-4 0V3z"/><path d="M5 6h3M12 6h3"/>',
  del: '<path d="M4 6h12M8 6V4h4v2M6 6l.8 10.5h6.4L14 6"/>',
  clear: '<path d="M4 6h12M8 6V4h4v2M6 6l.8 10.5h6.4L14 6M8.5 9l3 4.5M11.5 9l-3 4.5"/>',
  gear: '<circle cx="10" cy="10" r="2.6"/><path d="M10 2.5v2.2M10 15.3v2.2M2.5 10h2.2M15.3 10h2.2M4.7 4.7l1.6 1.6M13.7 13.7l1.6 1.6M4.7 15.3l1.6-1.6M13.7 6.3l1.6-1.6"/>',
  close: '<path d="M5 5l10 10M15 5L5 15"/>',
  fx: '<path d="M7 3.5c-2 0-2 1.5-2.3 3.5L4 11M3 8h5"/><path d="M10 9l5 6M15 9l-5 6"/>',
  undo: '<path d="M7 7H3.5V3.5"/><path d="M3.5 7A6.5 6.5 0 1 1 5.4 14.6"/>',
  redo: '<path d="M13 7h3.5V3.5"/><path d="M16.5 7A6.5 6.5 0 1 0 14.6 14.6"/>',
  candles: '<path d="M6 3v3M6 13v4M4 6h4v7H4z"/><path d="M14 4v2M14 14v3M12 6h4v8h-4z"/>',
  line: '<path d="M2.5 14.5l4.5-5 4 3 6.5-7"/>',
  plus: '<circle cx="10" cy="10" r="7.5"/><path d="M10 6.5v7M6.5 10h7"/>',
};

// Dải Bollinger: trung bình ± k × độ lệch chuẩn (tổng thể) của n cột gần nhất
function mktCalcBB(closes, n, k) {
  const mid = calcSMA(closes, n);
  const up = new Array(closes.length).fill(null), lo = new Array(closes.length).fill(null);
  for (let i = n - 1; i < closes.length; i++) {
    if (mid[i] == null) continue;
    let ss = 0;
    for (let j = i - n + 1; j <= i; j++) ss += (closes[j] - mid[i]) * (closes[j] - mid[i]);
    const sd = Math.sqrt(ss / n);
    up[i] = mid[i] + k * sd; lo[i] = mid[i] - k * sd;
  }
  return { mid, up, lo };
}

// Nền mờ giữa 2 đường (dải Bollinger): primitive gắn vào series đường trên
function mktAttachBandFill(series, chart, up, lo, color) {
  const renderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        const ts = chart.timeScale(), vr = ts.getVisibleLogicalRange();
        if (!vr) return;
        const a = Math.max(0, Math.floor(vr.from) - 1), b = Math.min(up.length - 1, Math.ceil(vr.to) + 1);
        ctx.fillStyle = mktAlpha(color, 0.08);
        let run = [];
        const flush = () => {
          if (run.length > 1) {
            ctx.beginPath();
            run.forEach(([x, yu], i) => (i ? ctx.lineTo(x, yu) : ctx.moveTo(x, yu)));
            for (let i = run.length - 1; i >= 0; i--) ctx.lineTo(run[i][0], run[i][2]);
            ctx.closePath(); ctx.fill();
          }
          run = [];
        };
        for (let i = a; i <= b; i++) {
          if (up[i] == null || lo[i] == null) { flush(); continue; }
          const x = ts.logicalToCoordinate(i), yu = series.priceToCoordinate(up[i]), yl = series.priceToCoordinate(lo[i]);
          if (x == null || yu == null || yl == null) { flush(); continue; }
          run.push([x, yu, yl]);
        }
        flush();
      });
    },
  };
  const view = { zOrder: () => 'bottom', renderer: () => renderer };
  series.attachPrimitive({ paneViews: () => [view], updateAllViews() {}, attached() {}, detached() {} });
}

// Dấu mốc sự kiện kiểu TradingView ở đáy khối lượng: D (cổ tức / chia tách) và E (BCTC)
function mktAttachEventMarkers(series, chart, box, events, tipEl) {
  let hits = [];
  const renderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
        hits = [];
        if (!events.length) return;
        const ts = chart.timeScale(), vr = ts.getVisibleLogicalRange();
        if (!vr) return;
        const h = mediaSize.height || (chart.panes()[0]?.getHTMLElement()?.clientHeight || 400);
        const y = h - 13;
        const byIdx = new Map();
        for (const ev of events) {
          if (ev.idx < Math.floor(vr.from) - 1 || ev.idx > Math.ceil(vr.to) + 1) continue;
          const x = ts.logicalToCoordinate(ev.idx);
          if (x == null || x < 10 || x > ts.width() - 10) continue;
          let arr = byIdx.get(ev.idx);
          if (!arr) { arr = []; byIdx.set(ev.idx, arr); }
          arr.push({ x, ev });
        }
        ctx.save();
        ctx.globalAlpha = 0.5;
        ctx.font = 'bold 10px -apple-system, BlinkMacSystemFont, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        for (const [, group] of byIdx) {
          const types = Object.keys(MKT_EV_KINDS).filter(k => group.some(g => g.ev.type === k));
          types.forEach((tp, k) => {
            const x = group[0].x + (k - (types.length - 1) / 2) * 18;
            const items = group.filter(g => g.ev.type === tp).map(g => g.ev);
            hits.push({ x, y, r: 10, type: tp, items });
            ctx.beginPath();
            if (tp === 'E') {
              const s = 16;
              ctx.fillStyle = '#7e57c2';
              ctx.strokeStyle = '#16151d';
              ctx.lineWidth = 1.5;
              if (ctx.roundRect) { ctx.roundRect(x - s / 2, y - s / 2, s, s, 4); }
              else { ctx.rect(x - s / 2, y - s / 2, s, s); }
              ctx.fill(); ctx.stroke();
            } else {
              ctx.fillStyle = MKT_EV_KINDS[tp].color;
              ctx.strokeStyle = '#16151d';
              ctx.lineWidth = 1.5;
              ctx.arc(x, y, 8.5, 0, Math.PI * 2);
              ctx.fill(); ctx.stroke();
            }
            ctx.fillStyle = '#ffffff';
            ctx.fillText(tp, x, y + 0.5);
          });
        }
        ctx.restore();
      });
    },
  };
  const view = { zOrder: () => 'top', renderer: () => renderer };
  series.attachPrimitive({ paneViews: () => [view], updateAllViews() {}, attached() {}, detached() {} });
  if (tipEl) {
    box.addEventListener('mousemove', e => {
      const p0 = chart.panes()[0]?.getHTMLElement();
      if (!p0) { tipEl.hidden = true; return; }
      const r = p0.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const found = hits.find(h => Math.hypot(x - h.x, y - h.y) <= h.r + 3);
      if (!found) { tipEl.hidden = true; return; }
      tipEl.innerHTML = found.items.map(it => `<div><b>${mktEsc(it.title)}</b><div style="color:#b2b5be;font-size:11px;">${mktEsc(it.detail)}</div></div>`).join('<hr style="border:0;border-top:1px solid #2a2e39;margin:4px 0;">');
      tipEl.hidden = false;
      const tw = tipEl.offsetWidth || 200;
      const left = Math.max(8, Math.min(r.width - tw - 8, found.x - tw / 2));
      tipEl.style.left = left + 'px';
      tipEl.style.top = Math.max(8, found.y - (tipEl.offsetHeight || 40) - 14) + 'px';
    });
    box.addEventListener('mouseleave', () => { tipEl.hidden = true; });
  }
}

// Nền mờ RSI kiểu TradingView: dải 30–70 tím nhạt + vùng >70 xanh lá + vùng <30 đỏ
function mktAttachRsiBands(series, chart, rsi) {
  const renderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        const ts = chart.timeScale(), vr = ts.getVisibleLogicalRange();
        if (!vr) return;
        const y70 = series.priceToCoordinate(70), y30 = series.priceToCoordinate(30);
        const w = ts.width();
        ctx.save();
        if (y70 != null && y30 != null) {
          ctx.fillStyle = 'rgba(126, 87, 194, 0.07)';
          ctx.fillRect(0, y70, w, y30 - y70);
        }
        const a = Math.max(0, Math.floor(vr.from) - 1), b = Math.min(rsi.length - 1, Math.ceil(vr.to) + 1);
        const fillZone = (isOver) => {
          const yBound = isOver ? y70 : y30, thresh = isOver ? 70 : 30;
          if (yBound == null) return;
          ctx.fillStyle = isOver ? 'rgba(38, 166, 154, 0.14)' : 'rgba(255, 82, 82, 0.14)';
          let run = [];
          const flush = () => {
            if (run.length > 1) {
              ctx.beginPath();
              ctx.moveTo(run[0][0], yBound);
              run.forEach(([x, y]) => ctx.lineTo(x, y));
              ctx.lineTo(run[run.length - 1][0], yBound);
              ctx.closePath(); ctx.fill();
            }
            run = [];
          };
          for (let i = a; i <= b; i++) {
            const v = rsi[i];
            if (v == null || (isOver ? v <= thresh : v >= thresh)) { flush(); continue; }
            const x = ts.logicalToCoordinate(i), y = series.priceToCoordinate(v);
            if (x == null || y == null) { flush(); continue; }
            run.push([x, y]);
          }
          flush();
        };
        fillZone(true);
        fillZone(false);
        ctx.restore();
      });
    },
  };
  const view = { zOrder: () => 'bottom', renderer: () => renderer };
  series.attachPrimitive({ paneViews: () => [view], updateAllViews() {}, attached() {}, detached() {} });
}

// SMA bỏ qua các giá trị null ở đầu chuỗi (dùng cho RSI trung bình)
function mktCalcSmaValid(arr, period) {
  const out = new Array(arr.length).fill(null);
  if (period <= 0) return out;
  const q = [];
  let sum = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v == null || !isFinite(v)) continue;
    q.push(v); sum += v;
    if (q.length > period) sum -= q.shift();
    if (q.length === period) out[i] = sum / period;
  }
  return out;
}

async function renderMktChart(content, t) {
  const cp = mktState.cp;
  const svg = (k, s = 18) => `<svg viewBox="0 0 20 20" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${MKT_TOOL_ICONS[k]}</svg>`;
  const toolBtn = (tool, title) => `<button type="button" class="ch-tool" data-tool="${tool}" title="${title}">${svg(tool)}</button>`;
  const actBtn = (act, title) => `<button type="button" class="ch-tool" data-act="${act}" title="${title}">${svg(act)}</button>`;
  content.innerHTML = `
    <div class="tvx" id="tvx">
      <div class="tvx-top" id="chBar"></div>
      <div class="tvx-body">
        <div class="ch-tools" id="chTools">
          ${toolBtn('cursor', 'Con trỏ / chọn & kéo nét vẽ')}
          ${toolBtn('trend', 'Đường thẳng nối 2 điểm')}
          ${toolBtn('hline', 'Đường ngang')}
          ${toolBtn('reg', 'Xu hướng hồi quy')}
          ${toolBtn('chan', 'Kênh song song')}
          <span class="ch-sep"></span>
          ${actBtn('magnet', 'Nam châm (dính vào giá O/H/L/C và giá trị chỉ số)')}
          <span class="ch-sep"></span>
          ${actBtn('del', 'Xoá nét đang chọn (Delete)')}
          ${actBtn('clear', 'Xoá tất cả nét vẽ của mã này')}
        </div>
        <div class="tvx-stage" id="chStage">
          <div id="chBox"></div>
          <div class="tvx-style" id="chStyle" hidden></div>
          <div class="tvx-evtip" id="chEvTip" hidden></div>
        </div>
        <aside class="tvx-wl" id="chWl"></aside>
      </div>
      <div class="tvx-bottom" id="chBottom"></div>
      <div class="tvx-pop" id="chPop" hidden></div>
      <div class="tvx-cmp-pop" id="chCmpPop" hidden></div>
      <div class="tvx-pop tvx-cal" id="chCalPop" hidden></div>
      <div class="tvx-cpick" id="chColorPick" hidden></div>
    </div>`;

  const root = document.getElementById('tvx');
  const bar = document.getElementById('chBar');
  const bottom = document.getElementById('chBottom');
  const pop = document.getElementById('chPop');
  const cmpPop = document.getElementById('chCmpPop');
  const wlEl = document.getElementById('chWl');
  const calPop = document.getElementById('chCalPop');
  let calOpen = false, calScope = 'one';
  const tipEl = document.getElementById('chEvTip');
  const cpickEl = document.getElementById('chColorPick');
  const openColorPickerAt = (ev, curCol, onLive, onDone) => {
    if (!cpickEl) return;
    const cur = (/^#[0-9a-f]{6}$/i.test(curCol) ? curCol : '#2962ff').toLowerCase();
    cpickEl.innerHTML =
      MKT_DRAW_SWATCHES.map(c => `<button type="button" class="sw${c === cur ? ' on' : ''}" data-cpsw="${c}" style="background:${c}" title="${c}"></button>`).join('')
      + `<label class="sw custom${MKT_DRAW_SWATCHES.includes(cur) ? '' : ' on'}" title="Chọn màu RGB tuỳ chỉnh"><input type="color" data-cprgb value="${cur}"></label>`;
    cpickEl.hidden = false;
    const x = Math.max(8, Math.min(window.innerWidth - Math.min(260, window.innerWidth - 16) - 8, (ev?.clientX || 200) - 20));
    const y = Math.min(window.innerHeight - 110, Math.max(8, (ev?.clientY || 200) + 10));
    cpickEl.style.left = x + 'px';
    cpickEl.style.top = y + 'px';
    cpickEl.onclick = e => {
      const b = e.target.closest('[data-cpsw]');
      if (!b) return;
      const col = b.dataset.cpsw;
      if (onLive) onLive(col);
      if (onDone) onDone(col);
      cpickEl.hidden = true;
    };
    const rgb = cpickEl.querySelector('[data-cprgb]');
    if (rgb) {
      rgb.oninput = () => onLive && onLive(rgb.value);
      rgb.onchange = () => { if (onDone) onDone(rgb.value); cpickEl.hidden = true; };
    }
  };
  let statusText = 'Đang tải dữ liệu…';
  let popOpen = false;
  let cmpOpen = false;
  let dataReady = false;
  let cmpCache = {};

  // ── Thanh trên: mã + so sánh + chu kỳ + loại biểu đồ + chỉ báo + undo/redo ──
  const renderBar = () => {
    const n = cp.ind.length;
    const nc = cp.compares.filter(c => c.ticker !== t).length;
    const isLine = cp.chartType === 'line';
    const canU = mktState.drawCtl ? mktState.drawCtl.canUndo() : false;
    const canR = mktState.drawCtl ? mktState.drawCtl.canRedo() : false;
    bar.innerHTML = `
      <span style="font-weight:700;font-size:14px;padding:0 8px 0 4px;">${mktEsc(t)}</span>
      <button type="button" class="tvx-btn${cmpOpen ? ' on' : ''}" data-act="cmp" title="Vẽ chồng thêm mã cổ phiếu khác">${svg('plus', 15)}<span>So sánh</span>${nc ? `<i class="cnt">${nc}</i>` : ''}</button>
      <span class="ch-sep v"></span>
      <select class="tvx-sel" id="chTf" title="Chu kỳ nến">${MKT_TF_DEFS.map(d => `<option value="${d.id}"${cp.tf === d.id ? ' selected' : ''} title="${d.tip}">${d.label}</option>`).join('')}</select>
      <button type="button" class="tvx-btn" data-act="ctype" title="${isLine ? 'Đang xem biểu đồ đường — bấm để đổi sang Nến' : 'Đang xem biểu đồ nến — bấm để đổi sang Đường'}">${svg(isLine ? 'line' : 'candles', 16)}<span>${isLine ? 'Đường' : 'Nến'}</span></button>
      <span class="ch-sep v"></span>
      <button type="button" class="tvx-btn${popOpen ? ' on' : ''}" data-act="ind" title="Thêm / chỉnh chỉ báo">${svg('fx', 16)}<span>Chỉ báo</span>${n ? `<i class="cnt">${n}</i>` : ''}</button>
      <button type="button" class="tvx-btn${calOpen ? ' on' : ''}" data-act="cal" title="Lịch sự kiện theo ngày"><span>Lịch</span></button>
      <span class="ch-sep v"></span>
      <button type="button" class="tvx-btn" data-act="undo" title="Hoàn tác (Ctrl+Z)"${canU ? '' : ' disabled'}>${svg('undo', 15)}</button>
      <button type="button" class="tvx-btn" data-act="redo" title="Làm lại (Ctrl+Y)"${canR ? '' : ' disabled'}>${svg('redo', 15)}</button>
      <span class="tvx-flex"></span>
      <span class="tvx-status">${mktEsc(statusText)}</span>`;
  };

  // ── Thanh dưới: khoảng xem + log + gợi ý thao tác vẽ ──
  const renderBottom = () => {
    bottom.innerHTML = `
      ${MKT_RANGES.map(([id, lbl, tip]) => `<button type="button" class="tvx-btn sm${cp.range === id ? ' on' : ''}" data-range="${id}" title="${tip}">${lbl}</button>`).join('')}
      <span class="tvx-flex"></span>
      <span id="chHint" class="tvx-hint"></span>
      <button type="button" class="tvx-btn sm${cp.log ? ' on' : ''}" data-act="log" title="Trục giá theo thang logarit">Log</button>`;
    const h = document.getElementById('chHint');
    if (h && mktState.drawCtl && mktState.drawCtl.hint) h.textContent = mktState.drawCtl.hint;
  };

  // ── Bảng chỉ báo ──
  const numInput = (attr, q, val) => `<label class="ip"><span>${q.label}</span><input type="number" ${attr} value="${val}" min="${q.min}" max="${q.max}" step="${q.step || 1}" inputmode="decimal"></label>`;
  const renderPop = () => {
    pop.hidden = !popOpen;
    if (!popOpen) return;
    const rows = cp.ind.map(ind => {
      const d = MKT_IND_DEFS[ind.type];
      return `<div class="tvx-ir" data-ir="${ind.id}">
        <input type="color" class="ic" data-ic="${ind.id}" value="${ind.color}" title="Đổi màu">
        <span class="nm">${mktEsc(d.label)}</span>
        <span class="pp">${d.params.map(q => numInput(`data-ip="${ind.id}:${q.k}"`, q, ind.p[q.k])).join('')}</span>
        <button type="button" class="tvx-x" data-rm="${ind.id}" title="Bỏ chỉ báo">${svg('close', 14)}</button>
      </div>`;
    }).join('');
    const adders = MKT_CALC_TYPES.map(type => {
      const d = MKT_IND_DEFS[type];
      return `<div class="tvx-ar"><span class="nm">${d.label}<small>${d.name}</small></span>
        <span class="pp">${d.params.map(q => numInput(`data-ap="${type}:${q.k}"`, q, q.def)).join('')}</span>
        <button type="button" class="tvx-add" data-add="${type}">+ Thêm</button></div>`;
    }).join('');
    const chip = (on, attr, label, color) => `<button type="button" class="tvx-chip${on ? ' on' : ''}" ${attr}>${color ? `<i style="background:${color}"></i>` : ''}${label}</button>`;
    pop.innerHTML = `
      <div class="tvx-ph">Đang hiển thị</div>
      ${rows || '<div class="tvx-empty">Chưa có chỉ báo nào. Nhập số bất kỳ ở phần bên dưới rồi bấm Thêm.</div>'}
      <div class="tvx-ph">Thêm đường / chỉ báo (nhập số bất kỳ)</div>
      ${adders}
      <div class="tvx-ph">Định giá theo ngày</div>
      <div class="tvx-chips">${MKT_VAL_TYPES.map(id => chip(cp.ind.some(x => x.type === id), `data-val="${id}"`, MKT_IND_DEFS[id].label, MKT_IND_DEFS[id].color)).join('')}</div>
      <div class="tvx-ph">Khác</div>
      <div class="tvx-chips">${chip(cp.vol, 'data-act="vol"', 'Khối lượng')}</div>`;
  };

  // ── Bảng so sánh nhiều mã trên cùng 1 khung ──
  const renderCmpPop = () => {
    cmpPop.hidden = !cmpOpen;
    if (!cmpOpen) return;
    const cmps = cp.compares.filter(c => c.ticker !== t);
    const wlQuick = mktState.watchlist.filter(x => x !== t && !cmps.some(c => c.ticker === x));
    cmpPop.innerHTML = `
      <div style="font-weight:600;margin-bottom:6px;">Vẽ chồng mã khác (chỉ đường giá)</div>
      <div style="display:flex;gap:6px;margin-bottom:8px;">
        <input id="cmpInp" class="mkt-input" placeholder="Nhập mã (vd HPG, TCB)" maxlength="10" style="flex:1;padding:5px 8px;font-size:12.5px;text-transform:uppercase;">
        <button type="button" class="tvx-add" id="cmpAddBtn">+ Thêm</button>
      </div>
      ${cmps.length ? cmps.map(c => `
        <div class="tvx-cmp-row">
          <input type="color" class="lg-col" data-cmpcol="${mktEsc(c.ticker)}" value="${c.color}" title="Đổi màu">
          <b style="flex:1;">${mktEsc(c.ticker)}</b>
          <button type="button" class="tvx-x" data-cmprm="${mktEsc(c.ticker)}" title="Bỏ mã này">${svg('close', 14)}</button>
        </div>`).join('') : '<div class="tvx-empty" style="padding:2px 0;">Chưa có mã so sánh nào. Biểu đồ gốc (' + mktEsc(t) + ') giữ nguyên toàn bộ chỉ báo &amp; định giá.</div>'}
      ${wlQuick.length ? `<div style="font-size:11px;color:var(--tv-muted);margin:6px 0 4px;">Thêm nhanh từ danh sách theo dõi:</div>
        <div style="display:flex;flex-wrap:wrap;gap:4px;">${wlQuick.slice(0, 12).map(q => `<button type="button" class="tvx-chip" style="padding:2px 8px;font-size:11.5px;" data-cmpquick="${mktEsc(q)}">+ ${mktEsc(q)}</button>`).join('')}</div>` : ''}`;
  };

  // ── Bảng Lịch sự kiện ──
  const renderCalPop = async () => {
    calPop.hidden = !calOpen;
    if (!calOpen) return;
    const scope = calScope;
    const list = scope === 'one' ? [t] : mktFollowedTickers();
    const docs = await Promise.all(list.map(mktLoadDoc));
    if (!calPop.isConnected || !calOpen || scope !== calScope) return;
    const items = docs.flatMap((d, i) => mktStockEvents(d).map(e => ({ ...e, ticker: list[i] })));
    const missing = list.filter((_, i) => !docs[i]);
    const chip = (id, label) => `<button type="button" class="tvx-chip${calScope === id ? ' on' : ''}" data-calscope="${id}">${label}</button>`;
    calPop.innerHTML = `<div class="tvx-chips" style="padding-top:10px;">${chip('one', mktEsc(t))}${chip('all', 'Đang giữ + theo dõi')}</div>`
      + mktCalendarHtml(items, nwFmtDay.format(new Date()))
      + (missing.length ? `<div class="tvx-empty">Chưa có dữ liệu sự kiện: ${mktEsc(missing.join(', '))}</div>` : '');
  };
  const closeCal = () => { calOpen = false; calPop.hidden = true; };

  // ── Cột phải: Danh sách theo dõi kiểu TradingView ──
  const fmtPx = v => (v == null ? '—' : mktFmtNum(v, Math.abs(v) >= 100 ? 0 : 2));
  const fmtChg = v => (v == null ? '—' : (v > 0 ? '+' : '') + mktFmtNum(v, Math.abs(v) >= 100 ? 0 : 2));
  const fmtVolS = v => (v == null ? '—' : v >= 1e6 ? mktFmtNum(v / 1e6, 2) + 'M' : v >= 1e3 ? mktFmtNum(v / 1e3, 1) + 'K' : mktFmtNum(v, 0));
  const wlSnap = tk => {
    const sc = mktState.stockCache[tk];
    if (!sc || !sc.bars || !sc.bars.length) return null;
    const b = sc.bars[sc.bars.length - 1];
    const prev = sc.bars.length > 1 ? sc.bars[sc.bars.length - 2].close : b.open;
    const chg = b.close - prev, pct = prev ? (chg / prev) * 100 : 0;
    return { last: b.close, chg, pct, vol: b.volume, date: b.date };
  };
  const renderWatchlistPanel = () => {
    if (!wlEl || !wlEl.isConnected) return;
    const wl = Array.from(new Set(mktState.watchlist));
    const rows = wl.map(tk => {
      const s = wlSnap(tk);
      const cls = !s ? 'tvx-flat' : (s.chg > 0 ? 'tvx-up' : s.chg < 0 ? 'tvx-dn' : 'tvx-flat');
      const isCmp = cp.compares.some(c => c.ticker === tk);
      return `<div class="tvx-wl-row${tk === t ? ' active' : ''}" data-wl-sel="${mktEsc(tk)}">
        <span class="tvx-wl-sym"><span class="dot" style="background:${tk === t ? '#9181f0' : (s && s.chg > 0 ? CHART_THEME.up : s && s.chg < 0 ? CHART_THEME.down : '#787b86')}"></span><span>${mktEsc(tk)}</span></span>
        <span>${s ? fmtPx(s.last) : '…'}</span>
        <span class="${cls}">${s ? fmtChg(s.chg) : '—'}</span>
        <span class="${cls}">${s ? (s.pct > 0 ? '+' : '') + mktFmtNum(s.pct, 2) + '%' : '—'}</span>
        <span class="tvx-wl-acts">
          ${tk !== t ? `<button type="button" class="tvx-wl-act${isCmp ? ' on' : ''}" data-wl-cmp="${mktEsc(tk)}" title="${isCmp ? 'Bỏ khỏi biểu đồ' : 'Vẽ chồng lên biểu đồ'}">${isCmp ? '✓' : '+'}</button>` : ''}
          <button type="button" class="tvx-wl-act" data-wl-del="${mktEsc(tk)}" title="Xoá khỏi danh sách">✕</button>
        </span>
      </div>`;
    }).join('');
    wlEl.innerHTML = `
      <div class="tvx-wl-head">
        <span>Danh sách theo dõi</span>
        <span style="font-size:11px;color:var(--tv-muted);font-weight:500;">${wl.length} mã</span>
      </div>
      <div class="tvx-wl-add">
        <input id="wlSideInp" placeholder="Thêm mã (vd HPG)" maxlength="10">
        <button type="button" class="tvx-add" id="wlSideBtn" style="padding:4px 9px;font-size:12px;">+</button>
      </div>
      <div class="tvx-wl-cols"><span>Mã</span><span>Giá</span><span>+/-</span><span>%</span></div>
      <div class="tvx-wl-list">${rows || '<div class="tvx-empty">Chưa có mã theo dõi. Nhập mã ở trên để thêm.</div>'}</div>`;
  };
  const loadWatchlistPrices = async () => {
    const missing = mktState.watchlist.filter(tk => !mktState.stockCache[tk]);
    if (!missing.length) return;
    await Promise.all(missing.map(tk => mktLoadStock(tk).catch(() => {})));
    if (wlEl.isConnected) renderWatchlistPanel();
  };
  mktState.onWatchlistChange = () => {
    renderWatchlistPanel();
    loadWatchlistPrices();
    const wlBtn = document.getElementById('stkWlBtn');
    if (wlBtn) {
      const inWl = mktState.watchlist.includes(t);
      wlBtn.textContent = inWl ? '★ Đang theo dõi' : '☆ Theo dõi';
    }
  };
  renderWatchlistPanel();
  loadWatchlistPrices();

  const savedScroll = { top: 0 };
  const touch = (rebuild = true) => {
    mktSaveChartPrefs();
    renderBar();
    if (popOpen) { savedScroll.top = pop.scrollTop; renderPop(); pop.scrollTop = savedScroll.top; }
    if (cmpOpen) renderCmpPop();
    renderBottom();
    renderWatchlistPanel();
    if (rebuild) build();
  };

  const readNum = (el, q) => {
    let v = Number(String(el.value).replace(',', '.'));
    if (!isFinite(v)) v = q.def;
    return v;
  };
  const toggleCompare = async (tk) => {
    const sym = String(tk || '').trim().toUpperCase();
    if (!/^[A-Z0-9]{1,10}$/.test(sym) || sym === t) return;
    const exists = cp.compares.some(c => c.ticker === sym);
    if (exists) cp.compares = cp.compares.filter(c => c.ticker !== sym);
    else {
      const used = new Set(['#2962ff', ...cp.compares.map(c => c.color)]);
      const col = MKT_IND_COLORS.find(c => !used.has(c)) || MKT_IND_COLORS[(cp.compares.length + 1) % MKT_IND_COLORS.length];
      cp.compares = [...cp.compares, { ticker: sym, color: col }];
    }
    touch();
  };

  // ── Sự kiện (gắn 1 lần cho cả khối) ──
  root.addEventListener('click', e => {
    const wlSel = e.target.closest('[data-wl-sel]');
    if (wlSel && !e.target.closest('button')) {
      const tk = wlSel.dataset.wlSel;
      if (tk && tk !== t) { mktSetTicker(tk); renderMktStock(document.getElementById('mktBody')); }
      return;
    }
    const b = e.target.closest('button');
    if (!b || !root.contains(b)) return;
    if (b.dataset.wlCmp) { toggleCompare(b.dataset.wlCmp); return; }
    if (b.dataset.wlDel) { mktToggleWatchlist(b.dataset.wlDel); return; }
    if (b.id === 'wlSideBtn') {
      const inp = document.getElementById('wlSideInp');
      const v = (inp?.value || '').trim().toUpperCase();
      if (/^[A-Z0-9]{1,10}$/.test(v) && !mktState.watchlist.includes(v)) { mktToggleWatchlist(v); if (inp) inp.value = ''; }
      return;
    }
    if (b.dataset.act === 'toggle-wl') { mktToggleWatchlist(t); return; }
    if (b.dataset.act === 'cal') { calOpen = !calOpen; if (calOpen) { popOpen = false; cmpOpen = false; } renderBar(); renderPop(); renderCmpPop(); renderCalPop(); return; }
    if (b.dataset.calscope) { calScope = b.dataset.calscope; renderCalPop(); return; }
    if (b.dataset.cal) {
      if (b.dataset.cal !== t) { mktSetTicker(b.dataset.cal); renderMktStock(document.getElementById('mktBody')); }
      return;
    }
    if (b.dataset.act === 'ind' || b.dataset.act === 'cmp') closeCal();
    if (b.dataset.act === 'ind') { popOpen = !popOpen; if (popOpen) cmpOpen = false; renderBar(); renderPop(); renderCmpPop(); return; }
    if (b.dataset.act === 'cmp') { cmpOpen = !cmpOpen; if (cmpOpen) popOpen = false; renderBar(); renderPop(); renderCmpPop(); return; }
    if (b.dataset.act === 'ctype') { cp.chartType = cp.chartType === 'line' ? 'candles' : 'line'; touch(); return; }
    if (b.dataset.act === 'undo') { mktState.drawCtl && mktState.drawCtl.undo(); return; }
    if (b.dataset.act === 'redo') { mktState.drawCtl && mktState.drawCtl.redo(); return; }
    if (b.dataset.act === 'log') { cp.log = !cp.log; touch(); return; }
    if (b.dataset.act === 'vol') { cp.vol = !cp.vol; touch(); return; }
    if (b.dataset.range) { cp.range = b.dataset.range; touch(); return; }
    if (b.id === 'cmpAddBtn') {
      const inp = document.getElementById('cmpInp');
      if (inp) { toggleCompare(inp.value); inp.value = ''; }
      return;
    }
    if (b.dataset.cmpquick) { toggleCompare(b.dataset.cmpquick); return; }
    if (b.dataset.cmprm) { toggleCompare(b.dataset.cmprm); return; }
    if (b.dataset.add) {
      const type = b.dataset.add, d = MKT_IND_DEFS[type], raw = {};
      for (const q of d.params) {
        const el = pop.querySelector(`[data-ap="${type}:${q.k}"]`);
        raw[q.k] = el ? readNum(el, q) : q.def;
      }
      const p = mktCleanParams(type, raw);
      if (cp.ind.some(x => x.type === type && JSON.stringify(x.p) === JSON.stringify(p))) return;
      cp.ind.push(mktMakeInd(type, p, cp.ind));
      touch(); return;
    }
    if (b.dataset.val) {
      const id = b.dataset.val;
      cp.ind = cp.ind.some(x => x.type === id) ? cp.ind.filter(x => x.type !== id) : [...cp.ind, mktMakeInd(id, {}, cp.ind)];
      touch(); return;
    }
    if (b.dataset.rm) { cp.ind = cp.ind.filter(x => x.id !== b.dataset.rm); touch(); return; }
  });
  root.addEventListener('input', e => {
    const el = e.target;
    if (el.dataset && el.dataset.lgc) {
      const id = el.dataset.lgc;
      if (id.startsWith('cmp:')) {
        const sym = id.slice(4), c = cp.compares.find(x => x.ticker === sym);
        if (c && /^#[0-9a-f]{6}$/i.test(el.value)) { c.color = el.value; touch(); }
      } else {
        const ind = cp.ind.find(x => x.id === id);
        if (ind && /^#[0-9a-f]{6}$/i.test(el.value)) { ind.color = el.value; touch(); }
      }
    }
  });
  root.addEventListener('change', e => {
    const el = e.target;
    if (el.id === 'chTf') { cp.tf = el.value; touch(); return; }
    if (el.dataset.ic) {
      const ind = cp.ind.find(x => x.id === el.dataset.ic);
      if (ind && /^#[0-9a-f]{6}$/i.test(el.value)) { ind.color = el.value; touch(); }
      return;
    }
    if (el.dataset.cmpcol) {
      const c = cp.compares.find(x => x.ticker === el.dataset.cmpcol);
      if (c && /^#[0-9a-f]{6}$/i.test(el.value)) { c.color = el.value; touch(); }
      return;
    }
    if (el.dataset.ip) {
      const [id, k] = el.dataset.ip.split(':');
      const ind = cp.ind.find(x => x.id === id);
      if (!ind) return;
      const q = MKT_IND_DEFS[ind.type].params.find(x => x.k === k);
      ind.p = mktCleanParams(ind.type, { ...ind.p, [k]: readNum(el, q) });
      touch();
    }
  });
  root.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    const el = e.target;
    if (el.id === 'wlSideInp') { document.getElementById('wlSideBtn')?.click(); return; }
    if (el.id === 'cmpInp') { document.getElementById('cmpAddBtn')?.click(); return; }
    if (el.dataset && el.dataset.ap) {
      const type = el.dataset.ap.split(':')[0];
      const b = pop.querySelector(`[data-add="${type}"]`);
      if (b) b.click();
    } else if (el.dataset && el.dataset.ip) el.blur();
  });
  document.getElementById('chTools').addEventListener('click', e => mktState.drawCtl && mktState.drawCtl.toolClick(e));
  const styleEl = document.getElementById('chStyle');
  styleEl.addEventListener('click', e => mktState.drawCtl && mktState.drawCtl.styleClick(e));
  styleEl.addEventListener('input', e => mktState.drawCtl && mktState.drawCtl.styleInput(e));
  styleEl.addEventListener('change', e => mktState.drawCtl && mktState.drawCtl.styleInput(e));
  // bấm ra ngoài thì đóng bảng chỉ báo / so sánh
  if (mktState.popOutside) { document.removeEventListener('mousedown', mktState.popOutside); document.removeEventListener('touchstart', mktState.popOutside); }
  mktState.popOutside = ev => {
    if (!root.isConnected) return;
    if (popOpen && !pop.contains(ev.target) && !(ev.target.closest && ev.target.closest('[data-act="ind"], .lg-btn'))) {
      popOpen = false; renderBar(); renderPop();
    }
    if (cmpOpen && !cmpPop.contains(ev.target) && !(ev.target.closest && ev.target.closest('[data-act="cmp"]'))) {
      cmpOpen = false; renderBar(); renderCmpPop();
    }
    if (calOpen && !calPop.contains(ev.target) && !(ev.target.closest && ev.target.closest('[data-act="cal"]'))) {
      closeCal(); renderBar();
    }
    if (cpickEl && !cpickEl.hidden && !cpickEl.contains(ev.target)) {
      cpickEl.hidden = true;
    }
  };
  document.addEventListener('mousedown', mktState.popOutside);
  document.addEventListener('touchstart', mktState.popOutside, { passive: true });   // cảm ứng: chạm ra ngoài là đóng

  renderBar(); renderBottom();

  let data;
  try { data = await mktLoadStock(t); } catch (e) { statusText = `Lỗi tải giá ${t}: ${e.message}`; renderBar(); return; }
  if (!root.isConnected || mktState.subTab !== 'stock' || mktState.stockView !== 'chart' || mktState.ticker !== t) return;
  const { doc, bars: rawBars, val: rawVal } = data;
  if (!rawBars.length) { statusText = `Không có dữ liệu giá cho ${t}.`; renderBar(); return; }
  const rawDates = rawBars.map(b => b.date);
  const rawLast = rawDates[rawDates.length - 1];
  statusText = doc
    ? `${rawBars.length} phiên · đến ${rawLast}`
    : `${rawBars.length} phiên · Worker`;
  renderBar();
  renderWatchlistPanel();
  dataReady = true;

  // ── Dựng biểu đồ theo trạng thái hiện tại (gọi lại mỗi khi đổi chu kỳ / khoảng xem / chỉ báo) ──
  async function build() {
    if (!dataReady || !root.isConnected) return;
    // Tải trước các mã so sánh nếu chưa có
    const cmpList = cp.compares.filter(c => c.ticker !== t);
    for (const c of cmpList) {
      if (!cmpCache[c.ticker]) {
        try { cmpCache[c.ticker] = await mktLoadStock(c.ticker); } catch { cmpCache[c.ticker] = null; }
      }
    }
    if (!root.isConnected || mktState.subTab !== 'stock' || mktState.stockView !== 'chart' || mktState.ticker !== t) return;

    if (mktState.drawCleanup) { mktState.drawCleanup(); mktState.drawCleanup = null; }
    mktDestroyCharts();
    const oldBox = document.getElementById('chBox');
    const box = document.createElement('div');
    box.id = 'chBox';
    oldBox.replaceWith(box);

    const { bars, val } = mktAggregate(rawBars, rawVal, cp.tf);
    const dates = bars.map(b => b.date);
    const endDates = bars.map(b => b.endDate);
    const closes = bars.map(b => b.close);
    const last = dates[dates.length - 1];
    const nBars = bars.length;
    const clampIdx = i => Math.max(0, Math.min(nBars - 1, i));

    let from = null, useLogical = false;
    if (cp.range === 'CUSTOM' && cp.view) {
      if (cp.view.tf === cp.tf && cp.view.span > 0) { useLogical = true; from = dates[clampIdx(Math.round(nBars - 1 + cp.view.off - cp.view.span))]; }
      else if (cp.view.from) from = cp.view.from;
    } else if (cp.range !== 'MAX') from = mktRangeFrom(rawLast, cp.range);
    const i0 = from ? Math.max(0, rawDates.findIndex(d => d >= from)) : 0;

    // Cổ tức từng lần chia
    const dyEvents = (doc && Array.isArray(doc.dy_events)) ? doc.dy_events : [];
    const dyAt = new Array(nBars).fill(null);
    for (const ev of dyEvents) {
      let j = endDates.findIndex(d => d >= ev.d);
      if (j < 0) j = nBars - 1;
      dyAt[j] = dyAt[j] ? { y: dyAt[j].y + ev.y, q: dyAt[j].q + ' + ' + ev.q } : { y: ev.y, q: ev.q };
    }

    const overlays = cp.ind.filter(x => MKT_IND_DEFS[x.type].kind === 'overlay');
    const paneInds = [];
    for (const ind of cp.ind) {
      const d = MKT_IND_DEFS[ind.type];
      if (d.kind !== 'pane') continue;
      if (d.val) {
        if (d.events) { if (!dyEvents.length) continue; }
        else { const arr = rawVal && rawVal[d.field]; if (!arr || !arr.some(v => v != null)) continue; }
      }
      paneInds.push(ind);
    }

    const LWC = window.LightweightCharts;
    const TV = { text: CHART_THEME.text, border: CHART_THEME.border, up: CHART_THEME.up, down: CHART_THEME.down };
    const chart = LWC.createChart(box, baseChartOptions({ timeScale: { minBarSpacing: 1.5 } }));
    mktState.charts.push(chart);
    if (typeof LWC.createTextWatermark === 'function') {
      try { LWC.createTextWatermark(chart.panes()[0], { horzAlign: 'center', vertAlign: 'center', lines: [{ text: t, color: 'rgba(209,212,220,0.04)', fontSize: 72, fontStyle: 'bold' }] }); } catch {}
    }

    const whitespace = (arr, mapFn) => dates.map((d, i) => (arr[i] == null ? { time: d } : mapFn(d, arr[i], i)));
    const UP = TV.up, DOWN = TV.down;
    const infos = [];
    const legends = [];
    const pickTargets = [];   // { paneIdx, series, values, getColor, setColor } để nhấn đúp chọn màu bất kỳ đường nào
    const lgBtns = id => `<span class="lg-act"><button type="button" class="lg-btn" data-lg="cfg" data-id="${id}" title="Cài đặt">${svg('gear', 14)}</button><button type="button" class="lg-btn" data-lg="rm" data-id="${id}" title="Bỏ chỉ báo">${svg('close', 14)}</button></span>`;

    // Pane 0: nến hoặc đường + mã so sánh + đường chồng (SMA/EMA/BB) + khối lượng + sự kiện D/E
    const fmtPrice = v => mktFmtNum(v, Math.abs(v) >= 100 ? 0 : 2);
    const priceFmtObj = { type: 'custom', minMove: 0.01, formatter: fmtPrice };
    let mainSeries;
    if (cp.chartType === 'line') {
      mainSeries = chart.addSeries(LWC.LineSeries, {
        color: cp.lineColor || '#2962ff', lineWidth: 2, priceFormat: priceFmtObj,
      }, 0);
      mainSeries.setData(bars.map(b => ({ time: b.date, value: b.close })));
      pickTargets.push({ paneIdx: 0, series: mainSeries, values: closes, getColor: () => cp.lineColor || '#2962ff', setColor: col => { cp.lineColor = col; } });
    } else {
      mainSeries = chart.addSeries(LWC.CandlestickSeries, {
        upColor: UP, downColor: DOWN, borderVisible: false, wickUpColor: UP, wickDownColor: DOWN,
        priceFormat: priceFmtObj,
      }, 0);
      mainSeries.setData(bars.map(b => ({ time: b.date, open: b.open, high: b.high, low: b.low, close: b.close })));
    }
    mainSeries.priceScale().applyOptions({
      mode: cp.log ? LWC.PriceScaleMode.Logarithmic : LWC.PriceScaleMode.Normal,
      scaleMargins: { top: 0.08, bottom: cp.vol ? 0.18 : 0.08 },
    });

    // Các mã so sánh (chỉ vẽ đường giá, giữ nguyên chỉ báo & định giá của mã gốc)
    const cmpData = {};
    for (const c of cmpList) {
      const cDoc = cmpCache[c.ticker];
      if (!cDoc || !cDoc.bars || !cDoc.bars.length) continue;
      const { bars: cBars } = mktAggregate(cDoc.bars, null, cp.tf);
      const cMap = new Map(cBars.map(b => [b.date, b.close]));
      const arr = dates.map(d => cMap.get(d) ?? null);
      cmpData[c.ticker] = arr;
      const cs = chart.addSeries(LWC.LineSeries, {
        color: c.color, lineWidth: 2, priceScaleId: 'cmp_' + c.ticker,
        priceLineVisible: false, lastValueVisible: true, priceFormat: priceFmtObj,
      }, 0);
      cs.priceScale().applyOptions({ visible: false, scaleMargins: { top: 0.08, bottom: cp.vol ? 0.18 : 0.08 } });
      cs.setData(whitespace(arr, (d, v) => ({ time: d, value: v })));
      pickTargets.push({ paneIdx: 0, series: cs, values: arr, getColor: () => c.color, setColor: col => { c.color = col; } });
    }

    if (cp.vol) {
      const volS = chart.addSeries(LWC.HistogramSeries, {
        priceScaleId: 'vol', priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false,
      }, 0);
      volS.priceScale().applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } });
      volS.setData(bars.map((b, i) => ({ time: b.date, value: b.volume || 0, color: b.close >= (i ? bars[i - 1].close : b.close) ? 'rgba(53,199,143,0.4)' : 'rgba(238,100,112,0.4)' })));
    }

    const ovVals = {};
    const lineOpt = (color, w = 1.5) => ({ color, lineWidth: w, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    for (const ind of overlays) {
      const n = ind.p.n;
      if (ind.type === 'sma' || ind.type === 'ema') {
        const arr = ind.type === 'sma' ? calcSMA(closes, n) : calcEMA(closes, n);
        ovVals[ind.id] = arr;
        const ls = chart.addSeries(LWC.LineSeries, lineOpt(ind.color), 0);
        ls.setData(whitespace(arr, (d, v) => ({ time: d, value: v })));
        pickTargets.push({ paneIdx: 0, series: ls, values: arr, getColor: () => ind.color, setColor: col => { ind.color = col; } });
      } else if (ind.type === 'bb') {
        const bb = mktCalcBB(closes, n, ind.p.k);
        ovVals[ind.id] = bb;
        const su = chart.addSeries(LWC.LineSeries, lineOpt(ind.color, 1), 0);
        su.setData(whitespace(bb.up, (d, v) => ({ time: d, value: v })));
        chart.addSeries(LWC.LineSeries, { ...lineOpt(mktAlpha(ind.color, 0.7), 1), lineStyle: 2 }, 0).setData(whitespace(bb.mid, (d, v) => ({ time: d, value: v })));
        chart.addSeries(LWC.LineSeries, lineOpt(ind.color, 1), 0).setData(whitespace(bb.lo, (d, v) => ({ time: d, value: v })));
        mktAttachBandFill(su, chart, bb.up, bb.lo, ind.color);
        pickTargets.push({ paneIdx: 0, series: su, values: bb.up, getColor: () => ind.color, setColor: col => { ind.color = col; } });
      }
    }

    // Dấu mốc D (không hưởng quyền), T (trả cổ tức), H (ĐHCĐ), E (BCTC) ở đáy vùng khối lượng kiểu TradingView
    let futureOff = 0;          // số cột cần chừa bên phải cho sự kiện sắp tới
    if (doc) {
      const nextIdx = (ds) => { if (!ds) return -1; const i = endDates.findIndex(d => d >= ds); return i; };
      const deEvents = [];
      const barTime = mktMakeTimeMap(endDates), lastEnd = endDates[nBars - 1];
      for (const e of mktStockEvents(doc)) {
        if (e.date < dates[0]) continue;
        let idx = nextIdx(e.date);
        if (idx < 0) {                                   // sau phiên cuối: đặt vào khoảng trống bên phải (trong 120 ngày)
          if (Date.parse(e.date) - Date.parse(lastEnd) > 120 * 864e5) continue;
          idx = Math.max(nBars, Math.round(barTime.toLogical(Date.parse(e.date + 'T00:00:00Z'))));
          futureOff = Math.max(futureOff, idx - (nBars - 1));
        }
        deEvents.push({ ...e, idx });
      }
      if (deEvents.length) mktAttachEventMarkers(mainSeries, chart, box, deEvents, tipEl);
    }

    const fmtVol = v => (v >= 1e9 ? mktFmtNum(v / 1e9, 2) + ' tỷ' : v >= 1e6 ? mktFmtNum(v / 1e6, 2) + ' tr' : v >= 1e3 ? mktFmtNum(v / 1e3, 1) + 'k' : mktFmtNum(v, 0));
    const tfLabel = (MKT_TF_DEFS.find(d => d.id === cp.tf) || {}).label || '';
    infos.push({ key: 'main', series: mainSeries, values: closes, fmt: fmtPrice,
      snap: i => (cp.chartType === 'line' ? [bars[i].close] : [bars[i].open, bars[i].high, bars[i].low, bars[i].close]) });
    legends.push({ html: (i) => {
      const b = bars[i], prev = i ? closes[i - 1] : null;
      const chg = prev ? (b.close / prev - 1) * 100 : null;
      const c = b.close >= (prev ?? b.open) ? UP : DOWN;
      const span = (cp.tf !== 'D' && b.endDate !== b.date) ? `${b.date} → ${b.endDate}` : b.date;
      const ohlc = cp.chartType === 'line'
        ? `<b style="color:${c}">${fmtPrice(b.close)}</b>`
        : [['O', b.open], ['H', b.high], ['L', b.low], ['C', b.close]].map(([k, v]) => `<span class="lg-k">${k}</span><b style="color:${c}">${fmtPrice(v)}</b>`).join(' ');
      const cmpRows = cmpList.map(cm => {
        const arr = cmpData[cm.ticker];
        if (!arr) return '';
        const v = arr[i], pv = i ? arr[i - 1] : null;
        const cpct = (v != null && pv) ? (v / pv - 1) * 100 : null;
        return `<div class="lg-row" data-dblc="cmp:${mktEsc(cm.ticker)}" title="Nhấn đúp để đổi màu"><b style="color:${cm.color}">${mktEsc(cm.ticker)}</b> ${v == null ? '' : `<b style="color:${cm.color}">${fmtPrice(v)}</b>`}${cpct == null ? '' : ` <span class="lg-k">(${cpct >= 0 ? '+' : ''}${mktFmtNum(cpct, 2)}%)</span>`}<span class="lg-act"><button type="button" class="lg-btn" data-lg="rm-cmp" data-id="${mktEsc(cm.ticker)}" title="Bỏ mã so sánh">${svg('close', 14)}</button></span></div>`;
      }).join('');
      const rows = overlays.map(ind => {
        const v = ovVals[ind.id];
        let vals = '';
        if (ind.type === 'bb') vals = v.mid[i] == null ? '' : ` <b style="color:${ind.color}">${fmtPrice(v.up[i])}</b> <b style="color:${ind.color}">${fmtPrice(v.mid[i])}</b> <b style="color:${ind.color}">${fmtPrice(v.lo[i])}</b>`;
        else vals = v[i] == null ? '' : ` <b style="color:${ind.color}">${fmtPrice(v[i])}</b>`;
        return `<div class="lg-row" data-dblc="ind:${ind.id}" title="Nhấn đúp để đổi màu"><span style="color:${ind.color}">${mktEsc(mktIndLabel(ind))}</span>${vals}${lgBtns(ind.id)}</div>`;
      }).join('');
      return `<div class="lg-row"${cp.chartType === 'line' ? ' data-dblc="mainline" title="Nhấn đúp để đổi màu"' : ''}><b class="lg-t">${mktEsc(t)}</b><span class="lg-k">· ${tfLabel} · ${span}</span> ${ohlc}`
        + (chg == null ? '' : ` <b style="color:${c}">${chg >= 0 ? '+' : ''}${mktFmtNum(chg, 2)}%</b>`)
        + (cp.vol ? ` <span class="lg-k">KL</span><b>${fmtVol(b.volume || 0)}</b>` : '') + `</div>${cmpRows}${rows}`;
    } });

    // Các pane phụ (hình thức giống TradingView)
    const bandLines = (s, band, color) => {
      if (!band) return;
      const mk = (price, col, style = 0) => s.createPriceLine({ price, color: col, lineWidth: 1, lineStyle: style, axisLabelVisible: false });
      mk(band.median, 'rgba(178,181,190,0.25)', 2);
      mk(band.median + band.sd, mktAlpha(color, 0.22), 0);
      if (band.median - band.sd > 0) mk(band.median - band.sd, mktAlpha(color, 0.22), 0);
    };
    const refLine = (s, price, color) => s.createPriceLine({ price, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
    const bandsOf = {};
    paneInds.forEach((ind, k) => {
      const d = MKT_IND_DEFS[ind.type];
      const idx = k + 1;
      const opt = { color: ind.color, lineWidth: 2, title: '', priceLineVisible: false, lastValueVisible: true };
      const acts = lgBtns(ind.id);
      let series, values, fmt, snap;
      if (d.val) {
        fmt = v => mktFmtNum(v, 2) + d.unit;
        const pf = { type: 'custom', minMove: 0.01, formatter: fmt };
        if (d.events) {
          values = dyAt.map(x => (x ? x.y : null));
          series = chart.addSeries(LWC.LineSeries, { ...opt, lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 4.5,
            lastValueVisible: false, priceFormat: pf,
            autoscaleInfoProvider: orig => { const r = orig(); if (r) r.priceRange.minValue = Math.min(0, r.priceRange.minValue); return r; } }, idx);
          series.setData(whitespace(values, (dt, v) => ({ time: dt, value: v })));
          bandsOf[ind.id] = mktBands(dyEvents.filter(e => !from || e.d >= from).map(e => e.y));
        } else {
          const arr = val[d.field];
          values = arr;
          series = chart.addSeries(LWC.LineSeries, { ...opt, priceFormat: pf }, idx);
          series.setData(whitespace(arr, (dt, v) => ({ time: dt, value: v })));
          if (arr.some(v => v != null && v < 0)) refLine(series, 0, 'rgba(255,255,255,0.35)');
          bandsOf[ind.id] = mktBands(rawVal[d.field].slice(i0));
        }
        series.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.12 } });
        const bd = bandsOf[ind.id];
        bandLines(series, bd, ind.color);
        snap = i => (values[i] == null ? [] : [values[i]]);
        legends.push({ html: i => `<div class="lg-row" data-dblc="ind:${ind.id}" title="Nhấn đúp để đổi màu"><span>${mktEsc(d.label)}${d.events ? '' : ' ratio'}</span> ${values[i] == null ? '' : `<b style="color:${ind.color}">${fmt(values[i])}</b>${d.events && dyAt[i] ? ` <span class="lg-k">${dyAt[i].q}</span>` : ''}`}${acts}</div>` });
      } else if (ind.type === 'rsi') {
        const rsi = calcRSIWilder(closes, ind.p.n);
        const rsiMa = mktCalcSmaValid(rsi, 14);
        const maCol = ind.maColor || '#fdd835';
        values = rsi; fmt = v => mktFmtNum(v, 2);
        series = chart.addSeries(LWC.LineSeries, { ...opt, lineWidth: 1.5 }, idx);
        series.setData(whitespace(rsi, (dt, v) => ({ time: dt, value: v })));
        series.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.12 } });
        const maS = chart.addSeries(LWC.LineSeries, { color: maCol, lineWidth: 1.2, priceLineVisible: false, lastValueVisible: false }, idx);
        maS.setData(whitespace(rsiMa, (dt, v) => ({ time: dt, value: v })));
        pickTargets.push({ paneIdx: idx, series: maS, values: rsiMa, getColor: () => ind.maColor || '#fdd835', setColor: col => { ind.maColor = col; } });
        mktAttachRsiBands(series, chart, rsi);
        refLine(series, 70, 'rgba(178,181,190,0.45)');
        refLine(series, 50, 'rgba(178,181,190,0.22)');
        refLine(series, 30, 'rgba(178,181,190,0.45)');
        snap = i => (values[i] == null ? [] : [values[i]]);
        legends.push({ html: i => `<div class="lg-row" data-dblc="ind:${ind.id}" title="Nhấn đúp để đổi màu"><span>RSI ${ind.p.n} close</span> ${rsi[i] == null ? '' : `<b style="color:${ind.color}">${fmt(rsi[i])}</b>`} ${rsiMa[i] == null ? '' : `<b data-dblc="ind-ma:${ind.id}" style="color:${maCol};cursor:pointer;" title="Nhấn đúp đổi màu RSI MA">${fmt(rsiMa[i])}</b>`}${acts}</div>` });
      } else if (ind.type === 'macd') {
        const { macd, signal, hist } = calcMACD(closes, ind.p.f, ind.p.s, ind.p.g);
        const sigCol = ind.sigColor || '#ff6d00';
        const h = chart.addSeries(LWC.HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, idx);
        h.setData(whitespace(hist, (dt, v, i) => {
          const prev = i > 0 ? hist[i - 1] : null;
          const up = prev == null ? v >= 0 : v >= prev;
          // 4 trạng thái kiểu TradingView: >0 tăng = teal đậm, >0 giảm = teal nhạt, <0 giảm = đỏ, <0 hồi = hồng nhạt
          const color = v >= 0 ? (up ? CHART_THEME.up : '#b2dfdb') : (up ? '#ffcdd2' : CHART_THEME.down);
          return { time: dt, value: v, color };
        }));
        series = chart.addSeries(LWC.LineSeries, { color: ind.color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false }, idx);
        series.setData(whitespace(macd, (dt, v) => ({ time: dt, value: v })));
        series.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.12 } });
        const sg = chart.addSeries(LWC.LineSeries, { color: sigCol, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false }, idx);
        sg.setData(whitespace(signal, (dt, v) => ({ time: dt, value: v })));
        pickTargets.push({ paneIdx: idx, series: sg, values: signal, getColor: () => ind.sigColor || '#ff6d00', setColor: col => { ind.sigColor = col; } });
        values = macd; fmt = v => mktFmtNum(v, 0);
        snap = i => (values[i] == null ? [] : [values[i]]);
        legends.push({ html: i => `<div class="lg-row" data-dblc="ind:${ind.id}" title="Nhấn đúp để đổi màu"><span>MACD ${ind.p.f} ${ind.p.s} close</span> ${hist[i] == null ? '' : `<b style="color:${hist[i] >= 0 ? CHART_THEME.up : CHART_THEME.down}">${fmt(hist[i])}</b>`} ${macd[i] == null ? '' : `<b style="color:${ind.color}">${fmt(macd[i])}</b>`} ${signal[i] == null ? '' : `<b data-dblc="ind-sig:${ind.id}" style="color:${sigCol};cursor:pointer;" title="Nhấn đúp đổi màu Signal">${fmt(signal[i])}</b>`}${acts}</div>` });
      }
      pickTargets.push({ paneIdx: idx, series, values, getColor: () => ind.color, setColor: col => { ind.color = col; } });
      infos.push({ key: ind.id, series, values, fmt, snap });
    });

    // Tỷ lệ chiều cao các pane hợp lý ngay trong khung vừa màn hình
    try {
      const ps = chart.panes();
      if (ps.length > 1) {
        const mainFactor = Math.max(2.2, 3.6 - (ps.length - 1) * 0.25);
        if (typeof ps[0].setStretchFactor === 'function') {
          ps[0].setStretchFactor(mainFactor);
          for (let i = 1; i < ps.length; i++) ps[i].setStretchFactor(1.0);
        } else {
          const totalH = box.clientHeight || 560;
          const unit = totalH / (mainFactor + (ps.length - 1));
          ps[0].setHeight(Math.round(unit * mainFactor));
          for (let i = 1; i < ps.length; i++) ps[i].setHeight(Math.round(unit));
        }
      }
    } catch {}

    // ── Khung nhìn ──
    let suppressUntil = performance.now() + 600;
    const markProgrammatic = () => { suppressUntil = performance.now() + 600; };
    markProgrammatic();
    if (useLogical) {
      const to = nBars - 1 + cp.view.off;
      chart.timeScale().setVisibleLogicalRange({ from: to - cp.view.span, to });
    } else {
      const visBars = from ? dates.filter(d => d >= from).length : dates.length;
      if (from && from > dates[0] && visBars >= 8) chart.timeScale().setVisibleRange({ from, to: last }); else chart.timeScale().fitContent();
      if (futureOff) {
        const off = Math.min(futureOff, Math.max(8, Math.round(visBars * 0.25)));
        chart.timeScale().setVisibleLogicalRange({ from: nBars - Math.max(visBars, 8) - 0.5, to: nBars - 1 + off + 6 });
      }
    }
    let pressed = false, lastWheel = 0;
    box.addEventListener('mousedown', () => { pressed = true; });
    box.addEventListener('touchstart', () => { pressed = true; }, { passive: true });
    const release = () => { pressed = false; };
    window.addEventListener('mouseup', release);
    window.addEventListener('touchend', release);
    box.addEventListener('wheel', () => { lastWheel = performance.now(); }, { passive: true });
    chart.timeScale().subscribeVisibleLogicalRangeChange(r => {
      if (!r || performance.now() < suppressUntil) return;
      if (!pressed && performance.now() - lastWheel > 700) return;
      cp.view = { tf: cp.tf, span: r.to - r.from, off: r.to - (nBars - 1), from: dates[clampIdx(Math.round(r.from))] };
      if (cp.range !== 'CUSTOM') { cp.range = 'CUSTOM'; renderBottom(); }
      mktSaveChartPrefs();
    });

    // ── Chú giải nổi trên từng pane ──
    const lgEls = legends.map(() => { const el = document.createElement('div'); el.className = 'ch-lg'; box.appendChild(el); return el; });
    const placeLegends = () => {
      const br = box.getBoundingClientRect();
      chart.panes().forEach((p, i) => {
        const el = p.getHTMLElement();
        if (!el || !lgEls[i]) return;
        lgEls[i].style.top = (el.getBoundingClientRect().top - br.top + 6) + 'px';
      });
    };
    const dateIdx = new Map(dates.map((d, i) => [d, i]));
    const fillLegends = (param) => {
      const i = param?.time ? dateIdx.get(param.time) : nBars - 1;
      if (i === undefined) return;
      legends.forEach((lg, k) => { lgEls[k].innerHTML = lg.html(i); });
      placeLegends();
    };
    chart.subscribeCrosshairMove(fillLegends);
    fillLegends(null);
    if (typeof ResizeObserver === 'function') { const ro = new ResizeObserver(placeLegends); ro.observe(box); }
    box.addEventListener('mouseup', () => setTimeout(placeLegends, 0));
    box.addEventListener('click', e => {
      const b = e.target.closest('[data-lg]');
      if (!b) return;
      if (b.dataset.lg === 'rm') { cp.ind = cp.ind.filter(x => x.id !== b.dataset.id); touch(); }
      else if (b.dataset.lg === 'rm-cmp') { cp.compares = cp.compares.filter(x => x.ticker !== b.dataset.id); touch(); }
      else { popOpen = true; cmpOpen = false; renderBar(); renderPop(); renderCmpPop(); const row = pop.querySelector(`[data-ir="${b.dataset.id}"]`); if (row) { row.classList.add('hl'); row.scrollIntoView({ block: 'nearest' }); } }
    });

    mktEnableDoubleTap(box);
    box.addEventListener('dblclick', e => {
      const row = e.target.closest('[data-dblc]');
      if (row) {
        const key = row.dataset.dblc;
        if (key === 'mainline') {
          openColorPickerAt(e, cp.lineColor || '#2962ff', null, c => { cp.lineColor = c; touch(); });
        } else if (key.startsWith('cmp:')) {
          const sym = key.slice(4), cm = cp.compares.find(x => x.ticker === sym);
          if (cm) openColorPickerAt(e, cm.color, null, c => { cm.color = c; touch(); });
        } else if (key.startsWith('ind-ma:')) {
          const id = key.slice(7), ind = cp.ind.find(x => x.id === id);
          if (ind) openColorPickerAt(e, ind.maColor || '#fdd835', null, c => { ind.maColor = c; touch(); });
        } else if (key.startsWith('ind-sig:')) {
          const id = key.slice(8), ind = cp.ind.find(x => x.id === id);
          if (ind) openColorPickerAt(e, ind.sigColor || '#ff6d00', null, c => { ind.sigColor = c; touch(); });
        } else if (key.startsWith('ind:')) {
          const id = key.slice(4), ind = cp.ind.find(x => x.id === id);
          if (ind) openColorPickerAt(e, ind.color, null, c => { ind.color = c; touch(); });
        }
        return;
      }
      const br = box.getBoundingClientRect();
      const x = e.clientX - br.left;
      if (x < 0 || x > chart.timeScale().width()) return;
      const l = chart.timeScale().coordinateToLogical(x);
      if (l == null) return;
      const idx = clampIdx(Math.round(l));
      const ps = chart.panes();
      let paneIdx = -1, py = 0;
      for (let i = 0; i < ps.length; i++) {
        const el = ps[i].getHTMLElement();
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (e.clientY >= r.top && e.clientY < r.bottom) { paneIdx = i; py = e.clientY - r.top; break; }
      }
      if (paneIdx < 0) return;
      let best = null, bd = 12;
      for (const tg of pickTargets) {
        if (tg.paneIdx !== paneIdx || tg.values[idx] == null) continue;
        const yc = tg.series.priceToCoordinate(tg.values[idx]);
        if (yc == null) continue;
        const dist = Math.abs(yc - py);
        if (dist < bd) { bd = dist; best = tg; }
      }
      if (best) openColorPickerAt(e, best.getColor(), null, c => { best.setColor(c); touch(); });
    });

    // Công cụ vẽ
    const tm = mktMakeTimeMap(dates);
    mktSetupDrawing({ chart, LWC, box, tm, infos, n: nBars, ticker: t, onPickColor: openColorPickerAt });
    renderBar();
  }
  build();
}


