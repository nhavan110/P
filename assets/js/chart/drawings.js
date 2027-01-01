// ── Công cụ vẽ: đường thẳng, đường ngang, hồi quy, kênh song song; chọn/kéo nét; thanh màu/độ dày ──
// Kèm hình học thuần, helper màu/thời gian và bộ icon thanh công cụ (stock-chart.js dùng chung).
// Lưu ở ptv1.drawings.<MÃ> và ptv1.drawStyle. Nạp sau indicators.js.
// Cảm ứng khi vẽ (tap/kéo) nằm trong closure của mktSetupDrawing vì dùng chung trạng thái nét vẽ.
const PREFS_KEY_DRAW_STYLE = 'ptv1.drawStyle';   // màu / độ dày đang chọn cho nét vẽ mới

const mktDrawKey = t => 'ptv1.drawings.' + t;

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
  const tail = (n > 1 && ms[n - 1] > ms[n - 1 - k]) ? (ms[n - 1] - ms[n - 1 - k]) / k : 864e5;
  const head = (n > 1 && ms[k] > ms[0]) ? (ms[k] - ms[0]) / k : 864e5;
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
      const span = ms[lo + 1] - ms[lo];
      return span > 0 ? lo + (t - ms[lo]) / span : lo;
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

// Quy đổi giá nét vẽ trên pane chính sau cổ tức/chia tách dựa theo giá đóng cửa tham chiếu tại ngày neo
function mktCloseAt(closes, tm, t) {
  if (!Array.isArray(closes) || !closes.length || !tm || t == null) return null;
  const l = tm.toLogical(t);
  if (l == null || !isFinite(l)) return null;
  const idx = Math.max(0, Math.min(closes.length - 1, Math.round(l)));
  const c = closes[idx];
  return (c != null && isFinite(c) && c > 0) ? c : null;
}

function mktDrawScale(d, closes, tm) {
  if (!d || d.pane !== 'main' || !d.ref || !(d.ref.c > 0)) return 1;
  const cur = mktCloseAt(closes, tm, d.ref.t);
  return cur > 0 ? cur / d.ref.c : 1;
}

function mktAttachRef(d, closes, tm) {
  if (!d || d.pane !== 'main' || d.ref || !Array.isArray(d.pts) || !d.pts.length) return false;
  const c = mktCloseAt(closes, tm, d.pts[0].t);
  if (!(c > 0)) return false;
  d.ref = { t: d.pts[0].t, c };
  return true;
}

function mktScaleDrawing(d, scale) {
  if (!d || !scale || scale === 1 || !Array.isArray(d.pts)) return d;
  return { ...d, pts: d.pts.map(pt => ({ ...pt, p: pt.p * scale })) };
}

function mktSetupDrawing(o) {
  const { chart, box, tm, infos, ticker } = o;
  const refCloses = Array.isArray(o.rawCloses) && o.rawCloses.length ? o.rawCloses : null;
  const refTm = o.rawTm || tm;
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
    tool: 'cursor', magnet: mktState.cp.magnet, locked: !!mktState.cp.drawLocked, hidden: !!mktState.cp.drawHidden, draft: null, sel: null,
    style: { color: /^#[0-9a-f]{6}$/i.test(sv.color) ? sv.color : null, lw: [1, 2, 3, 4].includes(sv.lw) ? sv.lw : 2 },
    list: (Array.isArray(saved) ? saved : []).filter(d => d && NEED[d.type] && Array.isArray(d.pts) && d.pts.length >= NEED[d.type] && d.pts.every(pt => pt && Number.isFinite(pt.p) && (d.type === 'hline' || Number.isFinite(pt.t)))),
  };
  const coarse = !!(window.matchMedia && window.matchMedia('(pointer:coarse)').matches);   // ngón tay: vùng chạm rộng hơn con chuột
  mktState.drawHistory = mktState.drawHistory || {};
  if (!mktState.drawHistory[ticker]) mktState.drawHistory[ticker] = { undo: [], redo: [] };
  const undoStack = mktState.drawHistory[ticker].undo;
  const redoStack = mktState.drawHistory[ticker].redo;
  const cloneList = (arr = st.list) => JSON.parse(JSON.stringify(arr));
  const pushUndo = (snap) => {
    undoStack.push(snap);
    if (undoStack.length > 60) undoStack.shift();
    redoStack.length = 0;
  };
  const colorOf = d => (/^#[0-9a-f]{6}$/i.test(d.color) ? d.color : COLORS[d.type]);
  const ts = () => chart.timeScale();
  const scaleOf = d => (refCloses ? mktDrawScale(d, refCloses, refTm) : 1);
  const displayDrawing = d => mktScaleDrawing(d, scaleOf(d));
  const toCoord = (inf, p) => (inf.toCoord ? inf.toCoord(p) : inf.series.priceToCoordinate(p));
  const fromCoord = (inf, y) => (inf.fromCoord ? inf.fromCoord(y) : inf.series.coordinateToPrice(y));

  // Gắn giá tham chiếu cho nét cũ chưa có ref trên pane chính (không dịch chuyển nét)
  let migrated = false;
  if (refCloses) {
    for (const d of st.list) {
      if (d.pane === 'main' && !d.ref && mktAttachRef(d, refCloses, refTm)) migrated = true;
    }
  }

  const cvFor = i => ({
    xl: l => ts().logicalToCoordinate(l), yp: p => toCoord(infos[i], p),
    w: ts().width(), tm, values: infos[i].values, fmt: infos[i].fmt,
  });
  const draftAsDrawing = () => {
    const d = st.draft;
    if (!d) return null;
    const pts = d.prev && d.pts.length < NEED[d.type] ? [...d.pts, d.prev] : d.pts;
    return { type: d.type, pane: d.pane, pts, color: st.style.color || COLORS[d.type], lw: st.style.lw };
  };
  const itemsFor = key => {
    if (st.hidden) return [];
    const items = st.list.filter(d => d.pane === key).map(d => ({ d: displayDrawing(d), sel: d.id === st.sel }));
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
  const iconSvg = (k, s = 18) => `<svg viewBox="0 0 20 20" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${MKT_TOOL_ICONS[k]}</svg>`;
  const updateUi = () => {
    tools.querySelectorAll('[data-tool]').forEach(b => {
      b.classList.toggle('active', b.dataset.tool === st.tool);
      b.disabled = st.locked && b.dataset.tool !== 'cursor';
    });
    btn('[data-act="magnet"]').classList.toggle('active', st.magnet);
    const lockBtn = btn('[data-act="lock"]');
    if (lockBtn) {
      lockBtn.classList.toggle('active', st.locked);
      lockBtn.title = st.locked ? 'Mở khoá nét vẽ' : 'Khoá nét vẽ (không chọn/kéo/xoá)';
      lockBtn.innerHTML = iconSvg(st.locked ? 'lock' : 'unlock');
    }
    const hideBtn = btn('[data-act="hideDraw"]');
    if (hideBtn) {
      hideBtn.classList.toggle('active', st.hidden);
      hideBtn.title = st.hidden ? 'Hiện tất cả nét vẽ' : 'Ẩn tất cả nét vẽ';
      hideBtn.innerHTML = iconSvg(st.hidden ? 'eyeOff' : 'eye');
    }
    btn('[data-act="del"]').disabled = st.locked || !st.sel;
    const clearBtn = btn('[data-act="clear"]');
    if (clearBtn) clearBtn.disabled = st.locked || !st.list.length;
    const uBtn = document.querySelector('[data-act="undo"]');
    const rBtn = document.querySelector('[data-act="redo"]');
    if (uBtn) uBtn.disabled = !undoStack.length;
    if (rBtn) rBtn.disabled = !redoStack.length;
    box.classList.toggle('ch-drawing', !st.locked && st.tool !== 'cursor');
    const flags = [];
    if (st.magnet) flags.push('Nam châm: bật');
    if (st.locked) flags.push('Đã khoá nét vẽ');
    if (st.hidden) flags.push('Đang ẩn nét vẽ');
    const txt = st.draft ? `${HINT[st.draft.type]} (${st.draft.pts.length}/${NEED[st.draft.type]})` : HINT[st.tool] + (flags.length ? ' · ' + flags.join(' · ') : '');
    const hintEl = document.getElementById('chHint');
    if (hintEl) hintEl.textContent = txt;
    if (mktState.drawCtl) mktState.drawCtl.hint = txt;
    renderStyle();
  };
  const setTool = t => {
    if (st.locked && t !== 'cursor') return;
    st.tool = t; st.draft = null; refresh(); updateUi();
  };
  const setMagnet = on => {
    st.magnet = on; mktState.cp.magnet = on; mktSaveChartPrefs();
    chart.applyOptions({ crosshair: { mode: on ? o.LWC.CrosshairMode.MagnetOHLC : o.LWC.CrosshairMode.Normal } });
    updateUi();
  };
  const setLocked = on => {
    st.locked = !!on; mktState.cp.drawLocked = st.locked; mktSaveChartPrefs();
    if (st.locked) { st.tool = 'cursor'; st.draft = null; st.sel = null; drag = null; box.style.cursor = ''; }
    refresh(); updateUi();
  };
  const setHidden = on => {
    st.hidden = !!on; mktState.cp.drawHidden = st.hidden; mktSaveChartPrefs();
    if (st.hidden) { st.draft = null; st.sel = null; drag = null; box.style.cursor = ''; }
    refresh(); updateUi();
  };
  const removeSel = () => {
    if (st.locked || !st.sel) return;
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
      else if (b.dataset.act === 'lock') setLocked(!st.locked);
      else if (b.dataset.act === 'hideDraw') setHidden(!st.hidden);
      else if (b.dataset.act === 'del') removeSel();
      else if (b.dataset.act === 'clear') {
        if (st.locked || !st.list.length) return;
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
    let price = fromCoord(inf, loc.y);
    if (l == null || price == null) return null;
    if (st.magnet) {            // nam châm: dính vào cột gần nhất, và vào giá (O/H/L/C hoặc giá trị chỉ số) gần con trỏ nhất
      const idx = Math.max(0, Math.min(o.n - 1, Math.round(l)));
      l = idx;
      let best = null, bd = Infinity;
      for (const c of inf.snap(idx)) {
        const yc = toCoord(inf, c);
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
    const item = { id, type: d.type, pane: d.pane, pts: d.pts, color: st.style.color || COLORS[d.type], lw: st.style.lw };
    if (refCloses && item.pane === 'main') mktAttachRef(item, refCloses, refTm);
    st.list.push(item);
    st.draft = null; st.sel = id; st.tool = 'cursor';
    save();
  };
  let down = null, drag = null, suppressClick = false;
  const HIT_HANDLE = coarse ? 22 : 10, HIT_LINE = coarse ? 14 : 7, TAP_SLOP = coarse ? 12 : 4;
  const findHit = (loc) => {
    if (st.locked || st.hidden) return null;
    const key = infos[loc.i].key, cv = cvFor(loc.i);
    // Ưu tiên handle của nét đang chọn
    if (st.sel) {
      const sd = st.list.find(x => x.id === st.sel && x.pane === key);
      if (sd) {
        const gm = mktDrawGeom(displayDrawing(sd), cv);
        for (let hi = 0; hi < gm.handles.length; hi++) {
          const h = gm.handles[hi];
          if (Math.hypot(loc.x - h.x, loc.y - h.y) <= HIT_HANDLE) return { d: sd, handleIdx: hi };
        }
      }
    }
    let bestD = null, bd = HIT_LINE;
    for (const d of st.list) {
      if (d.pane !== key) continue;
      const dist = mktHitDist(mktDrawGeom(displayDrawing(d), cv), loc.x, loc.y);
      if (dist < bd) { bd = dist; bestD = d; }
    }
    return bestD ? { d: bestD, handleIdx: -1 } : null;
  };
  const onDown = ev => {
    if (inLegend(ev)) return;
    const p = ev.touches ? ev.touches[0] : ev;
    if (!p) return;
    down = { x: p.clientX, y: p.clientY };
    const loc = locate(p);
    if (st.locked || st.hidden) {
      if (st.tool !== 'cursor' && !st.locked && loc) ev.stopPropagation();
      return;
    }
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
    const p0 = fromCoord(inf, loc.y);
    if (l0 == null || p0 == null) return;
    const scaled = displayDrawing(hit.d);
    drag = {
      id: hit.d.id,
      paneIdx: loc.i,
      mode: hit.handleIdx >= 0 ? 'handle' : 'move',
      handleIdx: hit.handleIdx,
      startL: l0,
      startP: p0,
      origPts: JSON.parse(JSON.stringify(scaled.pts)),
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
    if (!loc || st.locked || st.hidden) return;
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
    if (!p) return;
    if (drag) {
      const loc = locateInPane(p, drag.paneIdx);
      if (!loc) return;
      const d = st.list.find(x => x.id === drag.id);
      if (!d) return;
      const inf = infos[drag.paneIdx];
      if (drag.mode === 'handle') {
        const pf = pointFrom(loc);
        if (!pf) return;
        const sc = scaleOf(d);
        if (sc !== 1) d.pts = drag.origPts.map(pt => ({ ...pt }));
        if (d.type === 'hline') d.pts[0].p = pf.pt.p;
        else if (d.type === 'reg') {
          const origOrder = tm.toLogical(drag.origPts[0].t) <= tm.toLogical(drag.origPts[1].t);
          const idx = drag.handleIdx === 0 ? (origOrder ? 0 : 1) : (origOrder ? 1 : 0);
          d.pts[idx].t = pf.pt.t;
        } else if (d.pts[drag.handleIdx]) {
          d.pts[drag.handleIdx] = pf.pt;
        }
        if (refCloses && d.pane === 'main') { delete d.ref; mktAttachRef(d, refCloses, refTm); }
      } else {
        const l = ts().coordinateToLogical(loc.x);
        const price = fromCoord(inf, loc.y);
        if (l == null || price == null) return;
        const dl = l - drag.startL, dp = price - drag.startP;
        if (d.type === 'hline') {
          d.pts[0].p = drag.origPts[0].p + dp;
        } else {
          for (let k = 0; k < d.pts.length; k++) {
            const ol = tm.toLogical(drag.origPts[k].t);
            if (ol == null || !isFinite(ol)) continue;
            d.pts[k] = { t: tm.toMs(ol + dl), p: drag.origPts[k].p + dp };
          }
        }
        if (refCloses && d.pane === 'main') { delete d.ref; mktAttachRef(d, refCloses, refTm); }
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
    if (!box.isConnected || !box.getClientRects().length) return;
    if (mktState.subTab !== 'stock' || mktState.stockView !== 'chart') return;
    const tag = (ev.target && ev.target.tagName) || '';
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(tag)) return;
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey) {
      const k = ev.key.toLowerCase();
      if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); undo(); return; }
      if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); redo(); return; }
    }
    if (ev.key === 'Delete' || ev.key === 'Backspace') { if (!st.locked && st.sel) { ev.preventDefault(); removeSel(); } }
    else if (ev.key === 'Escape') { if (st.draft || st.tool !== 'cursor') setTool('cursor'); else if (st.sel) { st.sel = null; refresh(); updateUi(); } }
  };
  document.addEventListener('keydown', mktState.drawKeyHandler);
  mktState.drawCleanup = () => {
    box.removeEventListener('mousedown', onDown, true);
    box.removeEventListener('touchstart', onDown, { capture: true });
    box.removeEventListener('click', onClick, true);
    box.removeEventListener('touchstart', onTapStart, { capture: true });
    box.removeEventListener('touchend', onTapEnd, { capture: true });
    box.removeEventListener('dblclick', onDblClick, true);
    window.removeEventListener('mousemove', onMove);
    window.removeEventListener('touchmove', onTouchMove);
    window.removeEventListener('mouseup', onUp);
    window.removeEventListener('touchend', onUp);
    if (mktState.drawKeyHandler) { document.removeEventListener('keydown', mktState.drawKeyHandler); mktState.drawKeyHandler = null; }
  };

  if (migrated) save();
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
  eye: '<path d="M1.5 10s3-5.5 8.5-5.5S18.5 10 18.5 10s-3 5.5-8.5 5.5S1.5 10 1.5 10z"/><circle cx="10" cy="10" r="2.3"/>',
  eyeOff: '<path d="M2.5 2.5l15 15"/><path d="M8.5 4.8A8.5 8.5 0 0 1 10 4.5c5.5 0 8.5 5.5 8.5 5.5a15.2 15.2 0 0 1-3 3.6M13.5 14.5a8 8 0 0 1-3.5 1c-5.5 0-8.5-5.5-8.5-5.5a15.2 15.2 0 0 1 3.7-4.2"/><path d="M8.4 8.4a2.3 2.3 0 0 0 3.2 3.2"/>',
  lock: '<rect x="4" y="9" width="12" height="8" rx="1.8"/><path d="M7 9V6.5a3 3 0 0 1 6 0V9"/>',
  unlock: '<rect x="4" y="9" width="12" height="8" rx="1.8"/><path d="M7 9V6.5a3 3 0 0 1 5.6-1.5"/>',
};
