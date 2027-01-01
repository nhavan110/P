// ── Chỉ báo: định nghĩa + tính toán thuần (không đụng DOM, không đụng localStorage) ──
// Nạp đầu tiên trong assets/js/chart/. tests/test_indicators.mjs đọc trực tiếp file này.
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

// ── Công thức chỉ báo kỹ thuật thuần JS ──
function _isValidNum(v) { return typeof v === 'number' && Number.isFinite(v); }

function calcSMA(closes, period) {
  const out = new Array(closes.length).fill(null);
  if (period <= 0 || closes.length < period) return out;
  let sum = 0, bad = 0;
  for (let i = 0; i < closes.length; i++) {
    const v = closes[i];
    if (_isValidNum(v)) sum += v;
    else bad++;
    if (i >= period) {
      const old = closes[i - period];
      if (_isValidNum(old)) sum -= old;
      else bad--;
    }
    if (i >= period - 1 && bad === 0) out[i] = sum / period;
  }
  return out;
}

function calcEMA(values, period) {
  const out = new Array(values.length).fill(null);
  if (period <= 0 || values.length < period) return out;
  let sum = 0, count = 0, prev = null;
  const k = 2 / (period + 1);
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (!_isValidNum(v)) continue;
    if (prev === null) {
      sum += v;
      count++;
      if (count === period) {
        prev = sum / period;
        out[i] = prev;
      }
    } else {
      prev = (v - prev) * k + prev;
      out[i] = prev;
    }
  }
  return out;
}

function calcRSIWilder(closes, period = 14) {
  const out = new Array(closes.length).fill(null);
  if (closes.length <= period || period <= 0) return out;
  let prevClose = null, count = 0, gainSum = 0, lossSum = 0;
  let avgGain = null, avgLoss = null;
  for (let i = 0; i < closes.length; i++) {
    const v = closes[i];
    if (!_isValidNum(v)) continue;
    if (prevClose === null) { prevClose = v; continue; }
    const diff = v - prevClose;
    prevClose = v;
    const g = diff > 0 ? diff : 0;
    const l = diff < 0 ? -diff : 0;
    if (avgGain === null) {
      gainSum += g;
      lossSum += l;
      count++;
      if (count === period) {
        avgGain = gainSum / period;
        avgLoss = lossSum / period;
        out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
      }
    } else {
      avgGain = (avgGain * (period - 1) + g) / period;
      avgLoss = (avgLoss * (period - 1) + l) / period;
      out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
    }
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
      if (sigSub[i] !== null && macd[validStart + i] !== null) {
        signalLine[validStart + i] = sigSub[i];
        hist[validStart + i] = macd[validStart + i] - sigSub[i];
      }
    }
  }
  return { macd, signal: signalLine, hist };
}

function mktMedian(sortedAsc) {
  const n = sortedAsc.length;
  if (!n) return null;
  return n % 2 ? sortedAsc[(n - 1) / 2] : (sortedAsc[n / 2 - 1] + sortedAsc[n / 2]) / 2;
}

// Trung vị + độ lệch chuẩn (tổng thể) của các giá trị DƯƠNG. Các đường vẽ ở trung vị và trung vị ± 1σ.
function mktBands(values) {
  const pos = values.filter(v => v != null && Number.isFinite(v) && v > 0).sort((a, b) => a - b);
  const n = pos.length;
  if (!n) return null;
  const mean = pos.reduce((s, v) => s + v, 0) / n;
  const sd = Math.sqrt(pos.reduce((s, v) => s + (v - mean) * (v - mean), 0) / n);
  return { n, median: mktMedian(pos), mean, sd, low: pos[0], high: pos[n - 1], sorted: pos };
}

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
