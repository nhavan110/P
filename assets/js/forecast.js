// ── Dự phóng định giá theo kế hoạch kinh doanh ──
// Năm dự phóng theo BCTC của từng mã: đã có Q4/N thì chuyển sang N+1
function fcPlanYear(doc) {
  let last = 0;
  for (const r of (doc?.fin || [])) if (r?.y && r.q) last = Math.max(last, r.y * 10 + r.q);
  if (!last) return new Date().getFullYear();
  return Math.floor(last / 10) + (last % 10 === 4 ? 1 : 0);
}
const FC_PAR = 10000;
const FC_FREE_RE = /cổ tức bằng cổ phiếu|cổ phiếu thưởng|thưởng|chia tách|tách cổ phiếu|stock dividend|bonus|split/i;
const FC_RIGHTS_RE = /quyền mua|chào bán|rights/i;
const FC_PAID_RE = /quyền mua|riêng lẻ|esop|người lao động|cbcnv|chào bán|rights|private|chuyển đổi|trái phiếu/i;

function fcMedian(arr) {
  const v = arr.filter(x => x != null && Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = Math.floor(v.length / 2);
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
}

function fcDetectGroup(doc) {
  const f = doc?.meta?.fields || {};
  if (f.rev == null) return 'bank';
  if (f.int === 'iss129' || (Array.isArray(f.debt) && f.debt.some(c => String(c).startsWith('bss')))) return 'securities';
  return 'enterprise';
}

function fcGroupMeta(g) {
  if (g === 'bank') return { label: 'Ngân hàng', note: 'Không dùng doanh thu thuần; quỹ khen thưởng & phúc lợi làm tỷ lệ tăng VCSH/LNST giảm; tăng vốn chờ cơ quan quản lý chấp thuận.' };
  if (g === 'securities') return { label: 'Công ty chứng khoán', note: 'Lợi nhuận phụ thuộc thị trường nên biên độ ước tính rộng hơn; quyền mua và phát hành riêng lẻ có thể làm VCSH và BV đổi mạnh.' };
  return { label: 'Doanh nghiệp thường', note: 'Nên kiểm tra lợi nhuận đột biến (thoái vốn, đánh giá lại tài sản) nếu tỷ lệ lịch sử lệch bất thường.' };
}

function fcTrailingZeros(numB) {
  if (!(numB > 0)) return -1;
  const s = Number(numB.toFixed(4)).toString();
  if (s.includes('.')) return -1;
  let z = 0;
  for (let i = s.length - 1; i >= 0 && s[i] === '0'; i--) z++;
  return z;
}

// Tự nhận diện công ty công bố kế hoạch theo LNTT hay LNST dựa trên số VNDirect
// Độ phân tán tương đối của tỷ lệ LNST mẹ / chỉ tiêu: càng nhỏ thì LNST mẹ càng bám sát chỉ tiêu đó
function fcSpread(ratio) {
  const v = (ratio?.rows || []).map(x => x.v);
  const med = fcMedian(v);
  return v.length >= 2 && med > 0 ? fcMedian(v.map(x => Math.abs(x - med))) / med : Infinity;
}

function fcDetectPlanBasis(plan2026, group, ratios) {
  if (!plan2026) return group === 'enterprise' ? 'np' : 'pbt';
  const pbt = Number(plan2026.pbt) || 0;
  const np = Number(plan2026.np) || 0;
  if (pbt > 0 && np <= 0) return 'pbt';
  if (np > 0 && pbt <= 0) return 'np';
  if (pbt <= 0 && np <= 0) return group === 'enterprise' ? 'np' : 'pbt';
  // Nếu cả 2 được công bố độc lập (khác tỷ lệ 0.8 mặc định của VNDirect) → ưu tiên LNST
  if (Math.abs(np / pbt - 0.8) > 1e-3) return 'np';
  if (group !== 'enterprise') return 'pbt';
  const zPbt = fcTrailingZeros(pbt / 1e9);
  const zNp = fcTrailingZeros(np / 1e9);
  if (zNp > zPbt) return 'np';
  if (zPbt > zNp) return 'pbt';
  // Hai số tròn như nhau (vd MWG 9.200 và 11.500 = 9.200/0,8): chọn chỉ tiêu mà LNST mẹ lịch sử bám sát hơn
  return fcSpread(ratios?.npToNpt) <= fcSpread(ratios?.npToPbt) ? 'np' : 'pbt';
}

// Nội suy hình học đúng theo mẫu Excel: start * ((end / start) ^ (step / totalSteps))
function fcInterp(start, end, step, totalSteps) {
  if (start == null || end == null || totalSteps <= 0) return null;
  if (step <= 0) return start;
  if (step >= totalSteps) return end;
  if (start > 0 && end > 0) return start * Math.pow(end / start, step / totalSteps);
  return start + (end - start) * (step / totalSteps);
}

function fcLatestFinMap(doc) {
  const m = new Map();
  for (const r of (doc?.fin || [])) {
    if (!r || !r.y || !r.q) continue;
    const k = `${r.y}-${r.q}`;
    const prev = m.get(k);
    if (!prev || String(r.seen || '') >= String(prev.seen || '')) m.set(k, (!(r.cap > 0) && prev?.cap > 0) ? { ...r, cap: prev.cap } : r);
  }
  return m;
}

function fcAnnualStats(finMap, years) {
  const out = [];
  for (const y of years) {
    const qs = [1, 2, 3, 4].map(q => finMap.get(`${y}-${q}`)).filter(Boolean);
    if (qs.length < 4) continue;
    const sum = k => qs.every(r => r[k] != null) ? qs.reduce((s, r) => s + Number(r[k]), 0) : null;
    const rev = sum('rev');
    const np = sum('np');
    const npt = sum('npt');
    const pbt = sum('pbt');
    const div = qs.reduce((s, r) => s + (Number(r.div) || 0), 0);
    const q4 = finMap.get(`${y}-4`);
    const prevQ4 = finMap.get(`${y - 1}-4`);
    const eq = q4 && q4.eq != null ? Number(q4.eq) : null;
    const prevEq = prevQ4 && prevQ4.eq != null ? Number(prevQ4.eq) : null;
    const mi = q4 && q4.mi != null ? Number(q4.mi) : 0;
    const bv = eq != null ? (eq - mi) : null;
    const prevBv = prevQ4 && prevQ4.eq != null ? (Number(prevQ4.eq) - (Number(prevQ4.mi) || 0)) : null;
    const cap = q4 && q4.cap > 0 ? Number(q4.cap) : null;
    const prevCap = prevQ4 && prevQ4.cap > 0 ? Number(prevQ4.cap) : null;
    out.push({ y, rev, pbt, npt, np, div, eq, prevEq, mi, bv, prevBv, cap, prevCap });
  }
  return out;
}

function fcClassifyEvent(ev) {
  if (!ev || ev.c !== 'ISS') return ev?.c === 'DIV' ? 'div' : 'other';
  const t = String(ev.t || '');
  if (FC_FREE_RE.test(t) && !FC_PAID_RE.test(t)) return 'free';
  if (FC_RIGHTS_RE.test(t)) return 'rights';
  if (FC_PAID_RE.test(t)) return 'paid';
  return 'free';
}

function fcFreeIssueFactorByYear(evList) {
  const map = new Map();
  for (const e of (evList || [])) {
    if (e.c !== 'ISS' || fcClassifyEvent(e) !== 'free' || !e.ex || !(e.r > 0)) continue;
    const y = Number(e.ex.slice(0, 4));
    map.set(y, (map.get(y) || 1) * (1 + Number(e.r)));
  }
  return map;
}

function fcQEnd(y, q) { return `${y}-${['03-31', '06-30', '09-30', '12-31'][q - 1]}`; }

// Đợt cổ tức tiền đã được BCTC trừ vào VCSH (ghi sổ từ ĐHĐCĐ, trước GDKHQ): VCSH mẹ hụt so với
// (VCSH mẹ quý trước + lãi quý) khớp ±10% với tổng các đợt kế tiếp. -> Set khoá `ex|vps`
function fcBookedDivs(finMap, divEvs, year) {
  const booked = new Set();
  const bv = r => r && r.eq != null ? Number(r.eq) - (Number(r.mi) || 0) : null;
  for (const q of [1, 2, 3, 4]) {
    const r = finMap.get(`${year}-${q}`);
    const prev = q === 1 ? finMap.get(`${year - 1}-4`) : finMap.get(`${year}-${q - 1}`);
    if (bv(r) == null || bv(prev) == null || r.np == null || !(prev.cap > 0)) continue;
    const gap = bv(prev) + Number(r.np) - bv(r);
    const prevEnd = fcQEnd(prev.y, prev.q);
    let sum = 0, keys = [], hit = [];
    for (const e of divEvs) {
      const k = `${e.ex}|${e.vps}`;
      if (e.ex <= prevEnd || booked.has(k) || keys.includes(k)) continue;
      sum += Number(e.vps) * Number(prev.cap) / FC_PAR;
      keys.push(k);
      if (Math.abs(gap - sum) <= 0.1 * sum) hit = keys.slice();
    }
    hit.forEach(k => booked.add(k));
  }
  return booked;
}

// Với mỗi quý: hệ số của các đợt thưởng/chia tách đã qua GDKHQ (≤ cuối quý) nhưng vốn góp trong BCTC quý đó CHƯA ghi nhận
function fcUnbookedFree(finMap, freeEvs) {
  const rows = Array.from(finMap.values()).filter(r => r.cap > 0).sort((a, b) => (a.y - b.y) || (a.q - b.q));
  const out = new Map();
  let pending = [], prev = null;
  for (const r of rows) {
    if (prev) {
      const prevEnd = fcQEnd(prev.y, prev.q), end = fcQEnd(r.y, r.q);
      pending = pending.concat(freeEvs.filter(e => e.ex > prevEnd && e.ex <= end));
      let ratio = r.cap / prev.cap;
      pending = pending.filter(e => {
        if (ratio >= 1 + 0.7 * e.r) { ratio /= 1 + e.r; return false; }
        const d = (Date.parse(end) - Date.parse(e.ex)) / 864e5;
        return d < 200; // quá 2 quý mà không khớp → coi như đã nằm trong vốn góp
      });
    }
    out.set(`${r.y}-${r.q}`, { f: pending.reduce((s, e) => s * (1 + e.r), 1), evs: pending.slice() });
    prev = r;
  }
  return out;
}

// Tỷ lệ LNST mẹ / chỉ tiêu chỉ có nghĩa khi công ty mẹ có lãi
function fcRatioOk(np, base) { return base > 0 && np > 0; }

function fcCalcRatios(finMap, evList, cutoffYear, windowYears = 6) {
  const yearsSet = new Set();
  for (const r of finMap.values()) if (r.y < cutoffYear) yearsSet.add(r.y);
  const allYears = Array.from(yearsSet).sort((a, b) => a - b);
  const recentYears = allYears.slice(-windowYears);
  const annual = fcAnnualStats(finMap, recentYears);
  const freeByY = fcFreeIssueFactorByYear(evList);

  const npToPbtRows = [];
  const npToNptRows = [];
  const eqIncRows = [];
  const eqIncAllRows = [];
  const miRows = [];

  for (const a of annual) {
    if (fcRatioOk(a.np, a.pbt)) npToPbtRows.push({ y: a.y, v: a.np / a.pbt });
    if (fcRatioOk(a.np, a.npt)) npToNptRows.push({ y: a.y, v: a.np / a.npt });
    if (a.np > 0 && a.eq != null && a.prevEq != null) {
      let hasPaidCap = false;
      if (a.cap && a.prevCap) {
        const capRatio = a.cap / a.prevCap;
        const freeFac = freeByY.get(a.y) || 1;
        if (Math.abs(capRatio / freeFac - 1) > 0.03) hasPaidCap = true;
      }
      const dEq = a.eq - a.prevEq;
      const ratio = dEq / a.np;
      eqIncAllRows.push({ y: a.y, v: ratio, hasPaidCap });
      if (!hasPaidCap) eqIncRows.push({ y: a.y, v: ratio });
    }
    if (a.eq > 0 && a.mi != null) miRows.push({ y: a.y, v: Math.max(0, a.mi / a.eq) });
  }

  // Kiểm tra đổi cấu trúc LICĐKKS/VCSH trên chuỗi quý (vd FPT: Q4/2025 16.6% → Q1/2026 2.9%)
  const qRows = Array.from(finMap.values())
    .filter(r => r.y <= cutoffYear && r.eq > 0 && r.mi != null)
    .sort((a, b) => (a.y - b.y) || (a.q - b.q));
  const mSeries = qRows.map(r => ({ y: r.y, q: r.q, v: Math.max(0, Number(r.mi) / Number(r.eq)) }));
  let cutIdx = 0;
  for (let i = mSeries.length - 1; i > 0; i--) {
    const a = mSeries[i].v, b = mSeries[i - 1].v;
    if (Math.abs(a - b) >= 0.03 || (Math.max(a, b) >= 0.02 && Math.abs(a - b) / Math.max(a, b) >= 0.4)) {
      cutIdx = i;
      break;
    }
  }
  const shifted = cutIdx > 0;
  const mRecent = mSeries.slice(cutIdx).slice(-8);

  // Nếu có đổi cấu trúc sở hữu (cutIdx > 0), ưu tiên tính tỷ lệ LNST mẹ/LNST và LNST mẹ/LNTT trên các quý sau thời điểm đó
  let npToPbt = { val: fcMedian(npToPbtRows.map(x => x.v)), n: npToPbtRows.length, unit: 'năm', rows: npToPbtRows };
  let npToNpt = { val: fcMedian(npToNptRows.map(x => x.v)), n: npToNptRows.length, unit: 'năm', rows: npToNptRows };
  if (shifted) {
    const shift = mSeries[cutIdx];
    const postQs = Array.from(finMap.values())
      .filter(r => r.y <= cutoffYear && (r.y > shift.y || (r.y === shift.y && r.q >= shift.q)))
      .sort((a, b) => (a.y - b.y) || (a.q - b.q));
    const postPbt = postQs.filter(r => fcRatioOk(r.np, r.pbt)).map(r => ({ y: `Q${r.q}/${r.y}`, v: Number(r.np) / Number(r.pbt) }));
    const postNpt = postQs.filter(r => fcRatioOk(r.np, r.npt)).map(r => ({ y: `Q${r.q}/${r.y}`, v: Number(r.np) / Number(r.npt) }));
    if (postPbt.length >= 1) npToPbt = { val: fcMedian(postPbt.map(x => x.v)), n: postPbt.length, unit: 'quý', rows: postPbt };
    if (postNpt.length >= 1) npToNpt = { val: fcMedian(postNpt.map(x => x.v)), n: postNpt.length, unit: 'quý', rows: postNpt };
  }

  return {
    annual, shifted,
    shiftLabel: shifted ? `Q${mSeries[cutIdx].q}/${mSeries[cutIdx].y}` : null,
    npToPbt, npToNpt,
    eqInc: { val: fcMedian((eqIncRows.length ? eqIncRows : eqIncAllRows).map(x => x.v)), n: eqIncRows.length || eqIncAllRows.length, excluded: eqIncAllRows.filter(x => x.hasPaidCap).map(x => x.y), allRows: eqIncAllRows },
    miRatio: { val: shifted ? fcMedian(mRecent.map(x => x.v)) : fcMedian(miRows.map(x => x.v)), n: shifted ? mRecent.length : miRows.length, unit: shifted ? 'quý' : 'năm', rows: shifted ? mRecent : miRows },
  };
}

function fcLoadOv(ticker, year) {
  try {
    const raw = localStorage.getItem(`ptv1.fc.${ticker}.${year}`);
    return raw ? JSON.parse(raw) : {};
  } catch { return {}; }
}

function fcSaveOv(ticker, ov, year) {
  try { localStorage.setItem(`ptv1.fc.${ticker}.${year}`, JSON.stringify(ov)); } catch {}
}

function fcSetManual(ov, col, key, raw) {
  ov.mode = 'manual';
  ov.cols = ov.cols || {};
  ov.cols[col] = { ...ov.cols[col], [key]: raw === '' ? null : Number(raw) };
}

// Đặt lại mặc định nhưng giữ các số đã nhập tay
function fcResetOv(ov) {
  const cols = {}, events = {};
  for (const [k, { mode, ...v }] of Object.entries(ov.cols || {})) cols[k] = v;
  for (const [k, v] of Object.entries(ov.events || {})) if (v.price != null) events[k] = { price: v.price, mode: 'ai' };
  return { cols, events };
}

function fcAnalyze(doc, liveForecast, liveShares, ov = {}, ai = null) {
  const planYear = fcPlanYear(doc);
  if (ai && (ai.year || 2026) !== planYear) ai = null;   // số AI của năm khác thì bỏ
  const group = fcDetectGroup(doc);
  const finMap = fcLatestFinMap(doc);
  const allEv = Array.isArray(doc?.ev) ? doc.ev : [];
  const evList = allEv.filter(e => !e.dup_of);   // bỏ bản kế hoạch đã được thay thế (stock_store.mark_superseded)
  const fcRows = (Array.isArray(liveForecast) && liveForecast.length) ? liveForecast : (Array.isArray(doc?.forecast) ? doc.forecast : []);
  const fcByY = new Map(fcRows.map(r => [Number(r.y ?? r.fiscalYear), {
    y: Number(r.y ?? r.fiscalYear),
    rev: r.rev ?? r.netRevenueEst ?? null,
    pbt: r.pbt ?? r.profitBefTaxEst ?? null,
    np: r.np ?? r.profitAftTaxEst ?? null,
  }]));

  const ratios = fcCalcRatios(finMap, evList, planYear, 6);
  const annual = ratios.annual;
  const plan2026 = fcByY.get(planYear) || null;
  const y2025 = annual.find(a => a.y === planYear - 1) || annual[annual.length - 1] || null;

  // Các quý thực tế của năm kế hoạch
  const actQs = [1, 2, 3, 4].filter(q => finMap.has(`${planYear}-${q}`));
  const lastActQ = actQs.length ? Math.max(...actQs) : 0;
  const lastActRow = lastActQ ? finMap.get(`${planYear}-${lastActQ}`) : null;
  const lastActEnd = lastActRow?.end || `${planYear - 1}-12-31`;
  const prevQ4 = finMap.get(`${planYear - 1}-4`) || null;

  // Giá & ngày giao dịch mới nhất
  const pxD = doc?.px?.d || [];
  const pxR = doc?.px?.r || [];
  const lastPx = pxR.length ? Number(pxR[pxR.length - 1]) : null;
  const lastPxDate = pxD.length ? String(pxD[pxD.length - 1]) : '';

  // Số cổ phiếu hiện hành (ưu tiên BCTC có cap > 0, sau đó liveShares Vietcap, cuối cùng nhập tay)
  let baseShares = null, sharesSource = 'none';
  if (lastActRow && lastActRow.cap > 0) {
    baseShares = Number(lastActRow.cap) / FC_PAR;
    sharesSource = `BCTC Q${lastActQ}/${planYear}`;
  } else if (prevQ4 && prevQ4.cap > 0) {
    baseShares = Number(prevQ4.cap) / FC_PAR;
    sharesSource = `BCTC Q4/${planYear - 1}`;
  } else if (liveShares && liveShares > 0) {
    baseShares = Number(liveShares);
    sharesSource = 'Vietcap issueShare';
  }
  if (ov.sharesM != null && Number(ov.sharesM) > 0) {
    baseShares = Number(ov.sharesM) * 1e6;
    sharesSource = 'Nhập tay';
  }

  // Đợt thưởng/chia tách đã có ngày GDKHQ (bỏ dòng trùng) và phần vốn góp BCTC chưa ghi nhận theo từng quý
  const freeSeen = new Set();
  const freeEvs = evList.filter(e => {
    if (e.c !== 'ISS' || fcClassifyEvent(e) !== 'free' || !e.ex || !(e.r > 0)) return false;
    if ((ov.events?.[e.id]?.enabled) === false) return false;
    const k = `${e.ex}|${e.r}`;
    if (freeSeen.has(k)) return false;
    freeSeen.add(k);
    return true;
  }).map(e => ({ id: e.id, ex: e.ex, r: Number(e.r) })).sort((a, b) => a.ex.localeCompare(b.ex));
  const unbooked = fcUnbookedFree(finMap, freeEvs);
  const baseKey = lastActRow?.cap > 0 ? `${planYear}-${lastActQ}` : `${planYear - 1}-4`;
  const pendingIds = new Set((unbooked.get(baseKey)?.evs || []).map(e => e.id));

  // Sự kiện vốn trong năm kế hoạch
  const ev2026 = evList
    .filter(e => {
      const refD = e.ex || e.rec || e.pub || '';
      const inYear = refD.startsWith(`${planYear}-`) || String(e.t || '').includes(`${planYear}`);
      return inYear && (e.c === 'ISS' || e.c === 'DIV');
    })
    .map(e => {
      const kind = fcClassifyEvent(e);
      const qNum = e.ex ? Math.min(4, Math.max(1, Math.ceil(Number(e.ex.slice(5, 7)) / 3))) : 4;
      const inActBctc = !!(e.ex && lastActEnd && e.ex <= lastActEnd) && !pendingIds.has(e.id);
      const inPx = !!(e.ex && lastPxDate && e.ex <= lastPxDate);
      const evOv = (ov.events && ov.events[e.id]) || {};
      // Chưa vào BCTC: lấy kết quả AI (tin tức / ước lượng), người dùng nhập thì ghi đè
      const aiEv = inActBctc ? null : (ai?.events?.[e.id] || null);
      const enabled = evOv.enabled !== undefined ? !!evOv.enabled : aiEv?.in_year !== false;
      const userPx = evOv.mode !== 'ai' && evOv.price != null && evOv.price !== '';
      const paid = kind === 'rights' || kind === 'paid';
      // Không có số AI: ESOP / quyền mua lấy mệnh giá, riêng lẻ lấy max(thị giá, mệnh giá)
      const estPx = !paid ? null : Number(aiEv?.price) || (/riêng lẻ/i.test(e.t) ? Math.max(lastPx || 0, FC_PAR) : FC_PAR);
      const pxMode = (evOv.mode === 'manual' || userPx) ? 'manual' : 'ai';
      const issuePrice = pxMode === 'manual' ? (userPx ? Number(evOv.price) : null) : estPx;
      return { ...e, kind, qNum, inActBctc, inPx, enabled, issuePrice, aiEv, estPx, pxMode };
    })
    .sort((a, b) => String(a.ex || a.pub || '9999').localeCompare(String(b.ex || b.pub || '9999')));

  // Tính hệ số điều chỉnh cổ phiếu, tiền thu phát hành và thị giá từ các sự kiện 2026 chưa vào BCTC / chưa vào giá
  let futureFreeMul = 1;
  let futurePaidRatio = 0;
  let totalFutureProceeds = 0;
  let adjPrice = lastPx;
  for (const e of ev2026) {
    if (!e.enabled) continue;
    if (e.kind === 'free' && !e.inPx && e.r > 0 && adjPrice != null) {
      adjPrice = adjPrice / (1 + Number(e.r));
    } else if (e.kind === 'rights' && e.ex && !e.inPx && e.r > 0 && e.issuePrice > 0 && adjPrice != null) {
      adjPrice = (adjPrice + Number(e.r) * e.issuePrice) / (1 + Number(e.r));
    }
    if (!e.inActBctc && e.r > 0) {
      if (e.kind === 'free') futureFreeMul *= (1 + Number(e.r));
      else if (e.kind === 'rights' || e.kind === 'paid') {
        futurePaidRatio += Number(e.r);
        if (baseShares != null && e.issuePrice > 0) totalFutureProceeds += baseShares * Number(e.r) * e.issuePrice;
      }
    }
  }

  // Cổ tức tiền có GDKHQ sau quý BCTC gần nhất (trong năm KH) coi như chưa trừ vào VCSH; người dùng nhập thì ghi đè (kể cả 0)
  const divSeen = new Set();
  const divEvs = evList.filter(e => e.c === 'DIV' && e.vps > 0 && e.ex && e.ex <= `${planYear}-12-31`)
    .sort((a, b) => a.ex.localeCompare(b.ex));
  const bookedDivs = fcBookedDivs(finMap, divEvs, planYear);
  const autoDiv2026 = evList.filter(e => {
    if (e.c !== 'DIV' || !(e.vps > 0) || !e.ex || !(e.ex > lastActEnd && e.ex <= `${planYear}-12-31`)) return false;
    const k = `${e.ex}|${e.vps}`;
    if (divSeen.has(k) || bookedDivs.has(k)) return false;
    divSeen.add(k);
    return true;
  }).reduce((s, e) => s + Number(e.vps), 0);
  const hasExplicitDiv = ov.planDivVps != null && ov.planDivVps !== '' && Number(ov.planDivVps) >= 0;
  const divVps = hasExplicitDiv ? Number(ov.planDivVps) : autoDiv2026;
  const futureDivCash = baseShares != null ? divVps * baseShares : 0;

  // Nhận diện chỉ tiêu kế hoạch công ty công bố (LNTT hay LNST)
  const defPlanType = fcDetectPlanBasis(plan2026, group, ratios);
  const planType = (ov.planType === 'pbt' || ov.planType === 'np') ? ov.planType : defPlanType;
  const defPlanB = plan2026 ? (planType === 'pbt' ? (plan2026.pbt ? plan2026.pbt / 1e9 : null) : (plan2026.np ? plan2026.np / 1e9 : null)) : null;
  const planB = (ov.planB != null && ov.planB !== '') ? Number(ov.planB) : defPlanB;

  // Tỷ lệ hiệu dụng (tự động lấy MEDIAN, cho phép ghi đè)
  const activeRatioObj = planType === 'pbt' ? ratios.npToPbt : ratios.npToNpt;
  const effParentRatio = (ov.parentRatio != null && ov.parentRatio !== '') ? Number(ov.parentRatio) : activeRatioObj.val;
  // Neo từ VCSH quý thực tế gần nhất của năm KH; chưa có quý nào thì đi từ cuối năm trước
  const anchored = lastActQ > 0 && lastActRow?.eq != null;
  const ytdNp = anchored ? actQs.reduce((s, q) => s + (Number(finMap.get(`${planYear}-${q}`).np) || 0), 0) : 0;
  const baseEq = anchored ? Number(lastActRow.eq) : (y2025?.eq ?? null);
  const defEqInc = anchored ? 1 : (ratios.eqInc.val == null ? null : Math.min(1, Math.max(0, ratios.eqInc.val)));
  const effEqInc = (ov.eqInc != null && ov.eqInc !== '') ? Number(ov.eqInc) : defEqInc;
  // np = LNST mẹ cả năm. Phần lỗ trừ thẳng toàn bộ.
  const eqFrom = np => {
    if (np == null || baseEq == null) return null;
    const rest = np - ytdNp;
    return baseEq + (rest < 0 ? 1 : (effEqInc ?? 1)) * rest + totalFutureProceeds - futureDivCash;
  };
  const effMiRatio = (ov.miRatio != null && ov.miRatio !== '') ? Number(ov.miRatio) : ratios.miRatio.val;

  // 2026 (Kế hoạch) — đúng công thức trong bảng Excel mẫu
  const pubRev = plan2026?.rev || null;
  const planPbt = planType === 'pbt' ? (planB != null ? planB * 1e9 : null) : (plan2026?.pbt || null);
  const planNpt = planType === 'np' ? (planB != null ? planB * 1e9 : null) : (plan2026?.np || null);
  // Doanh thu KH: số công bố; không có thì suy từ LNTT/LNST kế hoạch theo trung vị tỷ lệ lịch sử
  const marginRows = annual.map(x => ({ rev: x.rev, v: planType === 'pbt' ? x.pbt : x.npt }))
    .filter(x => x.rev > 0 && x.v > 0).map(x => x.v / x.rev);
  const defMargin = group === 'bank' ? null : fcMedian(marginRows);
  const effMargin = (ov.revMargin != null && ov.revMargin !== '') ? Number(ov.revMargin) : defMargin;
  const planBase = planType === 'pbt' ? planPbt : planNpt;
  const ratioRev = (planBase > 0 && effMargin > 0) ? planBase / effMargin : null;
  const planRev = group === 'bank' ? null : (pubRev ?? ratioRev);
  // Cơ cấu sở hữu đổi giữa năm KH (từ Q2 trở đi): tỷ lệ mới chỉ áp cho phần kế hoạch còn lại, các quý trước mốc lấy số thực tế
  let preQs = [];
  if (ratios.shifted) {
    const [, sq, sy] = ratios.shiftLabel.match(/Q(\d)\/(\d+)/).map(Number);
    if (sy === planYear) preQs = actQs.filter(q => q < sq);
  }
  const sumPre = k => preQs.every(q => finMap.get(`${planYear}-${q}`)[k] != null)
    ? preQs.reduce((s, q) => s + Number(finMap.get(`${planYear}-${q}`)[k]), 0) : null;
  const preBase = sumPre(planType === 'pbt' ? 'pbt' : 'npt');
  const preNp = sumPre('np');
  const splitPlan = preQs.length > 0 && preBase != null && preNp != null;
  const planNp = (planB != null && effParentRatio != null)
    ? (splitPlan ? preNp + (planB * 1e9 - preBase) * effParentRatio : planB * 1e9 * effParentRatio) : null;
  const planEq = eqFrom(planNp);
  const planMi = (planEq != null && effMiRatio != null) ? (planEq * effMiRatio) : null;

  // ── Bảng 2: Theo quý Q4/2025 | Q1/2026 | Q2/2026 | Q3/2026 | Q4/2026 ──
  const getTrailing = (y, q, key) => {
    let s = 0;
    for (let i = 0; i < 4; i++) {
      let yy = y, qq = q - i;
      while (qq <= 0) { qq += 4; yy -= 1; }
      const r = finMap.get(`${yy}-${qq}`);
      if (!r || r[key] == null) return null;
      s += Number(r[key]);
    }
    return s;
  };
  const getTrailingNp = (y, q) => getTrailing(y, q, 'np');
  const getTrailingRev = (y, q) => group === 'bank' ? null : getTrailing(y, q, 'rev');
  const qFreeScaleToEnd = (y, q) => {
    const qEnd = `${y}-${q === 1 ? '03-31' : q === 2 ? '06-30' : q === 3 ? '09-30' : '12-31'}`;
    let f = 1;
    for (const e of ev2026) {
      if (e.enabled && e.kind === 'free' && e.r > 0 && e.ex && e.ex > qEnd) f *= (1 + Number(e.r));
    }
    return f * (unbooked.get(`${y}-${q}`)?.f || 1);
  };

  // Xác định quý thực tế gần nhất làm mốc nội suy hình học đến Q4/2026 (KH)
  const anchorQ = lastActQ < 4 ? lastActQ : 4;
  const anchorRow = anchorQ === 0 ? prevQ4 : finMap.get(`${planYear}-${anchorQ}`);
  const anchorEq = anchorRow && anchorRow.eq != null ? Number(anchorRow.eq) : null;
  const anchorMi = anchorRow && anchorRow.mi != null ? Number(anchorRow.mi) : null;
  const anchorTtm = anchorQ === 0 ? (y2025?.np ?? null) : getTrailingNp(planYear, anchorQ);
  const stepsToQ4 = 4 - anchorQ;

  const qSpecs = [
    { label: `Q4/${planYear - 1}`, y: planYear - 1, q: 4 },
    { label: `Q1/${planYear}`, y: planYear, q: 1 },
    { label: `Q2/${planYear}`, y: planYear, q: 2 },
    { label: `Q3/${planYear}`, y: planYear, q: 3 },
    { label: `Q4/${planYear}`, y: planYear, q: 4 },
  ];

  // ── Số dự phóng từng ô: hình học / kế hoạch / nhập tay / AI ──
  const anchor = { ttm: anchorTtm, eq: anchorEq, mi: anchorMi };
  const plan = { ttm: planNp, eq: planEq, mi: planMi };
  // Đà thực tế: ngoại suy theo tốc độ 3 quý gần nhất
  const backQ = anchorQ - 3 > 0 ? { y: planYear, q: anchorQ - 3 } : { y: planYear - 1, q: anchorQ + 1 };
  const backRow = finMap.get(`${backQ.y}-${backQ.q}`);
  const back = { ttm: getTrailingNp(backQ.y, backQ.q), eq: backRow?.eq ?? null, mi: backRow?.mi ?? null };
  const trend = k => {
    const x = anchor[k], b = back[k] == null ? null : Number(back[k]);
    if (x == null || b == null) return null;
    return (x > 0 && b > 0) ? x * Math.pow(x / b, stepsToQ4 / 3) : x + (x - b) * stepsToQ4 / 3;
  };
  const miFrom = eq => (eq != null && effMiRatio != null) ? eq * effMiRatio : null;
  const aiNp = ai?.np_ty != null ? Number(ai.np_ty) * 1e9 : null;
  const aiT = { ttm: aiNp, eq: eqFrom(aiNp), mi: miFrom(eqFrom(aiNp)) };

  // Cảnh báo kế hoạch lệch xa thực tế (quý còn lại bị ép âm hoặc tăng đột biến)
  let planWarn = null;
  let planExceeded = false;
  if (lastActQ > 0 && lastActQ < 4 && planNp != null) {
    const ytd = [1, 2, 3].slice(0, lastActQ).reduce((t, q) => t + (Number(finMap.get(`${planYear}-${q}`)?.np) || 0), 0);
    planExceeded = planNp > 0 && ytd >= planNp * 0.95;
    if (planNp > 0 && (planExceeded || ytd < planNp * lastActQ / 4 * 0.5)) {
      planWarn = `Lãi ${lastActQ * 3} tháng ${fcFmtB(ytd, 0)} tỷ so với kế hoạch cả năm quy đổi ${fcFmtB(planNp, 0)} tỷ, P/E theo kế hoạch không đáng tin.`;
    }
  }

  // Lãi đã đạt ≥ 95% kế hoạch mà không có số AI: kế hoạch không còn dùng được cho quý cuối → theo đà
  const q4Def = (aiNp != null && (ai.basis === 'news' || planWarn)) ? 'ai'
    : (planNp == null || (planExceeded && trend('ttm') != null)) ? 'geo' : 'plan';
  const q4 = {};
  const pick = (col, k, isQ4) => {
    const c = ov.cols?.[col];
    // Một lựa chọn chung cho mọi bảng (cols[4].mode là dữ liệu lưu kiểu cũ)
    let mode = ov.mode || ov.cols?.['4']?.mode || q4Def;
    if (mode === 'ai' && aiT[k] == null) mode = isQ4 ? 'plan' : 'geo';
    if (mode === 'plan' && plan[k] == null) mode = 'geo';   // chưa công bố kế hoạch
    const step = col - anchorQ;
    const lerp = to => fcInterp(anchor[k], to, step, stepsToQ4);
    const opts = isQ4
      ? { geo: trend(k), plan: plan[k], ai: aiT[k] }
      : { geo: lerp(q4[k].v), plan: lerp(plan[k]), ai: lerp(aiT[k]) };
    // VCSH / LICĐKKS cuối năm đi theo lợi nhuận đã chọn nếu chưa chỉnh riêng
    const typed = mode === 'manual' && c?.[k] != null;
    if (isQ4 && k !== 'ttm' && q4.ttm.mode !== 'plan' && !typed) {
      const eq = eqFrom(q4.ttm.v);
      return { mode: q4.ttm.mode, v: k === 'eq' ? eq : miFrom(q4.eq.v), opts };
    }
    let v = opts[mode];
    if (mode === 'manual') v = typed ? Number(c[k]) * 1e9 : (opts.plan ?? opts.geo);
    if (mode === 'manual' && k === 'mi') v = miFrom(isQ4 ? q4.eq.v : (c?.eq != null ? c.eq * 1e9 : lerp(plan.eq)));
    return { mode, v, opts };
  };
  for (const k of ['ttm', 'eq', 'mi']) q4[k] = pick(4, k, true);

  // Trailing revenue: có kế hoạch công bố thì lấy luôn, không có thì theo đà 3 quý gần nhất
  const revAnchor = anchorQ === 0 ? (y2025?.rev ?? null) : getTrailingRev(planYear, anchorQ);
  const revBack = getTrailingRev(backQ.y, backQ.q);
  const revTrend = (revAnchor > 0 && revBack > 0) ? revAnchor * Math.pow(revAnchor / revBack, stepsToQ4 / 3) : null;
  const revPlan = group === 'bank' ? null : planRev;
  // AI trả doanh thu thì dùng, chưa có thì suy từ LNST mẹ của AI theo tỷ lệ lịch sử
  const npMargin = fcMedian(annual.filter(x => x.rev > 0 && x.np > 0).map(x => x.np / x.rev));
  const revAi = group === 'bank' ? null : ai?.rev_ty > 0 ? Number(ai.rev_ty) * 1e9 : (aiNp > 0 && npMargin > 0 ? aiNp / npMargin : null);
  const pickRev = (col, mode) => {
    const typed = mode === 'manual' ? ov.cols?.[col]?.rev : null;
    let v;
    if (typed != null) v = Number(typed) * 1e9;
    else if (col === 4) v = mode === 'geo' ? (revTrend ?? revPlan) : mode === 'ai' ? (revAi ?? revPlan ?? revTrend) : (revPlan ?? revTrend);
    else v = fcInterp(revAnchor, mode === 'plan' ? (revPlan ?? q4.rev.v) : q4.rev.v, col - anchorQ, stepsToQ4);
    return { mode, v };
  };
  q4.rev = pickRev(4, q4.ttm.mode);

  const qCols = qSpecs.map(sp => {
    const isPlanCol = (sp.y === planYear && sp.q === 4);
    const hasAct = finMap.has(`${sp.y}-${sp.q}`);
    const r = hasAct ? finMap.get(`${sp.y}-${sp.q}`) : null;
    const isAct = hasAct && !(isPlanCol && !hasAct);

    let eq = null, mi = null, ttm = null, rev = null, kind = 'act', cells = null;
    if (isAct) {
      eq = r.eq != null ? Number(r.eq) : null;
      mi = r.mi != null ? Number(r.mi) : 0;
      ttm = getTrailingNp(sp.y, sp.q);
      rev = getTrailingRev(sp.y, sp.q);
      kind = 'act';
    } else {
      cells = {};
      for (const k of ['ttm', 'eq', 'mi']) cells[k] = isPlanCol ? q4[k] : pick(sp.q, k, false);
      cells.rev = isPlanCol ? q4.rev : pickRev(sp.q, cells.ttm.mode);
      eq = cells.eq.v; mi = cells.mi.v; ttm = cells.ttm.v; rev = cells.rev.v;
      kind = isPlanCol ? 'plan' : 'est';
    }

    // Số CP điều chỉnh theo các sự kiện vốn 2026 (quy về mặt bằng sau các đợt thưởng/chia tách 2026)
    let sh = null;
    if (isAct) {
      const rawSh = r.cap > 0 ? Number(r.cap) / FC_PAR : baseShares;
      sh = rawSh != null ? rawSh * qFreeScaleToEnd(sp.y, sp.q) : null;
    } else {
      sh = baseShares != null ? baseShares * futureFreeMul * (1 + futurePaidRatio) : null;
    }

    if (isAct) {
      const i = r.seen ? pxD.findIndex(d => d >= r.seen) : -1;
      const px = i >= 0 ? Number(pxR[i]) : null;
      const pe = i >= 0 ? (doc.val?.pe?.[i] ?? null) : null;
      const pb = i >= 0 ? (doc.val?.pb?.[i] ?? null) : null;
      const ps = i >= 0 && group !== 'bank' ? (doc.val?.ps?.[i] ?? null) : null;
      // Số CP tại ngày lấy giá: gồm cả đợt thưởng/chia tách đã GDKHQ mà vốn góp quý đó chưa ghi nhận (khớp P/E, P/B)
      const qEnd = fcQEnd(sp.y, sp.q);
      const f = i >= 0 ? freeEvs.filter(e => e.ex > qEnd && e.ex <= pxD[i]).reduce((s, e) => s * (1 + e.r), unbooked.get(`${sp.y}-${sp.q}`)?.f || 1) : 1;
      const raw = r.cap > 0 ? Number(r.cap) / FC_PAR * f : null;
      return { ...sp, kind, sh: raw, px, pxDate: i >= 0 ? pxD[i] : '', mcap: px != null && raw ? px * raw : null, eq, mi,
        bv: eq != null ? eq - (mi || 0) : null, bvps: px != null && pb ? px / pb : null, pb, ttm, eps: px != null && pe ? px / pe : null, pe, rev, sps: px != null && ps ? px / ps : null, ps, cells };
    }
    const px = adjPrice;
    const mcap = (px != null && sh != null) ? px * sh : null;
    const bv = (eq != null) ? (eq - (mi || 0)) : null;
    const bvps = (bv != null && sh > 0) ? (bv / sh) : null;
    const pb = (mcap != null && bv > 0) ? (mcap / bv) : null;
    const eps = (ttm != null && sh > 0) ? (ttm / sh) : null;
    const pe = (mcap != null && ttm > 0) ? (mcap / ttm) : null;
    const sps = (rev != null && sh > 0) ? (rev / sh) : null;
    const ps = (mcap != null && rev > 0) ? (mcap / rev) : null;
    return { ...sp, kind, sh, px, mcap, eq, mi, bv, bvps, pb, ttm, eps, pe, rev, sps, ps, cells };
  });

  // ── Bảng 1, cột năm KH: lấy đúng số cột Q4 của bảng 2 (cùng cách tính đang chọn ở bảng 2) ──
  const last = qCols[qCols.length - 1];
  const yMode = q4.ttm.mode;
  const prevEq = prevQ4?.eq != null ? Number(prevQ4.eq) : null;
  // LNTT / LNST: theo kế hoạch thì lấy số công bố; cách khác (hoặc chưa công bố) suy ngược từ LNST mẹ theo tỷ lệ
  const profit = (type, published) => {
    if (yMode === 'plan' && published != null) return { v: published, derived: false };
    const r = type === planType ? effParentRatio : (type === 'pbt' ? ratios.npToPbt : ratios.npToNpt).val;
    return { v: last.ttm > 0 && r > 0 ? last.ttm / r : null, derived: true };
  };
  const yPbt = profit('pbt', planPbt), yNpt = profit('npt', planNpt);
  const yearCol = {
    mode: yMode, cells: q4, rev: last.rev, np: last.ttm, eq: last.eq, mi: last.mi,
    pbt: yPbt.v, pbtDerived: yPbt.derived, npt: yNpt.v, nptDerived: yNpt.derived,
    eqInc: last.eq != null && prevEq != null && last.ttm > 0 ? (last.eq - prevEq) / last.ttm : null,
  };

  // ── Lịch sử hoàn thành kế hoạch (toàn bộ các năm < planYear, tự tính từ BCTC) ──
  const histPlan = [];
  for (const [y, p] of Array.from(fcByY.entries()).sort((a, b) => a[0] - b[0])) {
    if (y >= planYear) continue;
    const qs = [1, 2, 3, 4].map(q => finMap.get(`${y}-${q}`)).filter(Boolean);
    if (qs.length < 4) continue;
    const actPbt = qs.every(r => r.pbt != null) ? qs.reduce((s, r) => s + Number(r.pbt), 0) : null;
    const actNp = qs.every(r => r.np != null) ? qs.reduce((s, r) => s + Number(r.np), 0) : null;
    let metric = null, planVal = null, actVal = null;
    const usePbt = fcDetectPlanBasis(p, group, ratios) === 'pbt';
    if (p.pbt > 0 && actPbt != null && (usePbt || !(p.np > 0 && actNp != null))) { metric = 'LNTT'; planVal = Number(p.pbt); actVal = actPbt; }
    else if (p.np > 0 && actNp != null) { metric = 'LNST'; planVal = Number(p.np); actVal = actNp; }
    if (!metric) continue;
    const rate = actVal / planVal;
    histPlan.push({ y, metric, planVal, actVal, rate, hit95: rate >= 0.95 });
  }
  const nHist = histPlan.length;
  const kHist = histPlan.filter(x => x.hit95).length;
  const probHistRaw = nHist > 0 ? kHist / nHist : null;
  const probHistSmooth = nHist > 0 ? (kHist + 1) / (nHist + 2) : null;

  // ── Kiểm định ngược (sai số BV cuối năm) ──
  const backtest = [];
  const btYears = Array.from(new Set(Array.from(finMap.values()).map(r => r.y)))
    .filter(y => y < planYear)
    .sort((a, b) => a - b)
    .slice(-5);
  for (const y of btYears) {
    const p = fcByY.get(y);
    const q4 = finMap.get(`${y}-4`);
    const pQ4 = finMap.get(`${y - 1}-4`);
    if (!q4 || !pQ4 || q4.eq == null || pQ4.eq == null) continue;
    const prior = fcCalcRatios(finMap, evList, y, 6);
    if (prior.eqInc.n < 2 || prior.eqInc.val == null) continue;
    const basis = fcDetectPlanBasis(p, group, prior);
    let npPlanY = null;
    if (basis === 'pbt' && p?.pbt > 0 && prior.npToPbt.val != null) npPlanY = Number(p.pbt) * prior.npToPbt.val;
    else if (p?.np > 0 && prior.npToNpt.val != null) npPlanY = Number(p.np) * prior.npToNpt.val;
    if (npPlanY == null) continue;
    const eq0 = Number(pQ4.eq);
    const q3 = finMap.get(`${y}-3`);
    const ytd = [1, 2, 3].reduce((s, q) => s + (Number(finMap.get(`${y}-${q}`)?.np) || 0), 0);
    const eqEst = q3?.eq != null ? Number(q3.eq) + (npPlanY - ytd) : eq0 + Math.min(1, Math.max(0, prior.eqInc.val)) * npPlanY;
    const miEst = prior.miRatio.val != null ? eqEst * prior.miRatio.val : (Number(q4.mi) || 0);
    const bvEst = eqEst - miEst;
    const bvAct = Number(q4.eq) - (Number(q4.mi) || 0);
    if (!(bvAct > 0)) continue;
    backtest.push({ y, basis, bvEst, bvAct, errPct: (bvEst - bvAct) / bvAct * 100 });
  }
  const btMedAbsErr = fcMedian(backtest.map(b => Math.abs(b.errPct)));

  return {
    planYear, group, groupMeta: fcGroupMeta(group),
    ratios, annual, plan2026, defPlanType, planType, planB, defPlanB,
    ai, planRev, pubRev, defMargin, effMargin, planPbt, planNpt, planNp, planEq, planMi, anchored, ytdNp, divVps,
    activeRatioObj, effParentRatio, effEqInc, effMiRatio, splitPlan,
    totalFutureProceeds, futureDivCash, autoDiv2026,
    lastActQ, lastPx, lastPxDate, adjPrice, baseShares, sharesSource,
    ev2026, qCols, yearCol, planWarn,
    dropped: allEv.filter(e => e.dup_of && String(e.pub || '').startsWith(`${planYear}-`)), histPlan, nHist, kHist, probHistRaw, probHistSmooth,
    backtest, btMedAbsErr,
  };
}

function fcFmtB(v, d = 0) { return v == null || !Number.isFinite(v) ? '—' : mktFmtNum(v / 1e9, d); }
function fcFmtM(v, d = 1) { return v == null || !Number.isFinite(v) ? '—' : mktFmtNum(v / 1e6, d); }
function fcFmtX(v, d = 2) { return v == null || !Number.isFinite(v) ? '—' : v.toFixed(d) + 'x'; }
function fcFmtPct(v, d = 1) { return v == null || !Number.isFinite(v) ? '—' : (v * 100).toFixed(d) + '%'; }
function fcFmtVnd(v) { return v == null || !Number.isFinite(v) ? '—' : mktFmtNum(v, 0); }

// ── Menu xổ xuống tự vẽ: <select> gốc vẫn giữ giá trị và phát sự kiện change ──
let fcMenuClose = null;
function fcDropdowns(root) {
  root.querySelectorAll('select').forEach(sel => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'fc-dd';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    const cur = sel.options[sel.selectedIndex]?.text || '';
    btn.setAttribute('aria-label', `${sel.getAttribute('aria-label') || 'Lựa chọn'}: ${cur}`);
    btn.textContent = cur;
    sel.hidden = true;
    sel.after(btn);
    btn.addEventListener('click', () => {
      const wasOpen = btn.getAttribute('aria-expanded') === 'true';
      fcMenuClose?.();
      if (!wasOpen) fcOpenMenu(sel, btn);
    });
  });
}

function fcOpenMenu(sel, btn) {
  const menu = document.createElement('div');
  menu.className = 'fc-menu';
  menu.setAttribute('role', 'listbox');
  const items = Array.from(sel.options).map((o, i) => {
    const it = document.createElement('button');
    it.type = 'button';
    it.setAttribute('role', 'option');
    it.setAttribute('aria-selected', String(i === sel.selectedIndex));
    it.disabled = o.disabled;
    it.textContent = o.text;
    const hint = o.disabled ? 'Chưa có dữ liệu' : o.dataset.hint;
    if (hint) it.appendChild(document.createElement('small')).textContent = hint;
    it.addEventListener('click', () => {
      close(true);
      if (i !== sel.selectedIndex) { sel.selectedIndex = i; sel.dispatchEvent(new Event('change')); }
    });
    return menu.appendChild(it);
  });
  document.body.appendChild(menu);
  btn.setAttribute('aria-expanded', 'true');

  const r = btn.getBoundingClientRect();
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + 'px';
  menu.style.top = Math.max(8, r.bottom + 6 + h > innerHeight ? r.top - h - 6 : r.bottom + 6) + 'px';

  const outside = e => { if (!menu.contains(e.target) && e.target !== btn) close(); };
  const scrolled = e => { if (!menu.contains(e.target)) close(); };
  const key = e => {
    if (e.key === 'Escape') { e.preventDefault(); close(true); }
    else if (e.key === 'Tab') close(true);
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const on = items.filter(x => !x.disabled);
      const i = on.indexOf(document.activeElement);
      on[(i + (e.key === 'ArrowDown' ? 1 : -1) + on.length) % on.length]?.focus();
    }
  };
  function close(refocus) {
    menu.remove();
    btn.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', key, true);
    removeEventListener('scroll', scrolled, true);
    removeEventListener('resize', scrolled);
    removeEventListener('hashchange', scrolled);
    fcMenuClose = null;
    if (refocus) btn.focus({ preventScroll: true });
  }
  fcMenuClose = close;
  document.addEventListener('pointerdown', outside, true);
  document.addEventListener('keydown', key, true);
  addEventListener('scroll', scrolled, true);
  addEventListener('resize', scrolled);
  addEventListener('hashchange', scrolled);
  (items[sel.selectedIndex] || items[0])?.focus({ preventScroll: true });
}

async function fcLoadInputs(t, doc) {
  let liveForecast = null, liveShares = null, ai = null;
  const base = mktWorkerBase();
  if (base) {
    const tasks = [
      mktFetchJson(`${base}/api/vnd/forecast?code=${t}`).then(j => {
        if (Array.isArray(j?.data)) liveForecast = j.data;
      }).catch(() => {}),
    ];
    if (!Array.from(fcLatestFinMap(doc).values()).some(r => r.cap > 0)) {
      tasks.push(mktFetchJson(`${base}/api/vci/details?ticker=${t}`).then(j => {
        const sh = Number(j?.data?.issueShare);
        if (sh > 0) liveShares = sh;
      }).catch(() => {}));
    }
    await Promise.all(tasks);
  }
  try {
    const r = await fetch('data/forecast_ai.json?_=' + Date.now());
    if (r.ok) ai = (await r.json())?.[t] || null;
  } catch {}
  return { liveForecast, liveShares, ai };
}

async function renderMktForecast(content, t) {
  content.innerHTML = `<div class="empty">Đang tải dữ liệu dự phóng ${mktEsc(t)}…</div>`;
  const doc = await mktLoadDoc(t);
  setUpdatedLabel();
  if (!doc) {
    content.innerHTML = `<div class="empty">Chưa có file dữ liệu <code>data/stocks/${mktEsc(t)}.json</code> cho mã này.</div>`;
    return;
  }
  if (mktState.subTab !== 'stock' || mktState.stockView !== 'forecast' || mktState.ticker !== t) return;

  const { liveForecast, liveShares, ai: aiRaw } = await fcLoadInputs(t, doc);
  const yr = fcPlanYear(doc);
  if (mktState.subTab !== 'stock' || mktState.stockView !== 'forecast' || mktState.ticker !== t) return;
  let ov = fcLoadOv(t, yr);

  const draw = () => {
    const a = fcAnalyze(doc, liveForecast, liveShares, ov, aiRaw);
    const ai = a.ai;
    const q4 = a.qCols[a.qCols.length - 1];
    const isOv = k => ov[k] != null && ov[k] !== '';
    const basisLbl = a.planType === 'pbt' ? 'LNTT' : 'LNST';
    const ratioLbl = a.planType === 'pbt' ? '% LNST CĐ mẹ / LNTT' : '% LNST CĐ mẹ / LNST';
    const modeHint = (m, q4col) => ({ geo: q4col ? 'Theo tốc độ 3 quý gần nhất' : 'Nối từ quý thực tế tới Q4', plan: 'Theo kế hoạch công ty công bố', ai: 'Tra tin, không có thì ước lượng', manual: 'Tự gõ lợi nhuận và VCSH' })[m];

    const probBadge = (n, k, raw, smooth) => {
      if (n < 3) return `<div class="val" style="font-size:14px;">Chưa đủ dữ liệu</div><div class="sub">n = ${n} năm (&lt; 3)</div>`;
      return `<div class="val">${(raw * 100).toFixed(0)}%</div><div class="sub">${k}/${n} năm · làm trơn ${(smooth * 100).toFixed(0)}%</div>`;
    };

    const yc = a.yearCol;
    const yLbl = { geo: 'Theo đà', plan: 'Kế hoạch', ai: 'AI', manual: 'Nhập tay' }[yc.mode];
    const byRatio = (v, derived) => fcFmtB(v, 0) + (v != null && derived ? ' <small>theo tỷ lệ</small>' : '');
    const yBase = a.planType === 'pbt' ? yc.pbt : yc.npt;
    // Chế độ Nhập tay: gõ ở bảng 1 hay bảng 2 đều ghi vào cùng một chỗ
    const yInp = (k, v, text) => yc.mode === 'manual' && q4?.cells
      ? `<input class="fc-ev-inp" type="number" step="any" data-man="4:${k}" value="${v != null ? Math.round(v / 1e9) : ''}">` : text;
    const yRow = (label, histFn, planVal, cls = '') => `<tr class="${cls}">
      <td>${label}</td>
      ${a.annual.map(x => `<td class="num">${histFn(x)}</td>`).join('')}
      <td class="num est" style="font-weight:600;">${planVal}</td>
    </tr>`;

    const qRow = (label, fn, cls = '', k = null) => `<tr class="${cls}">
      <td>${label}</td>
      ${a.qCols.map(c => `<td class="num${c.kind === 'act' ? '' : ' est'}">${k && c.cells?.[k].mode === 'manual'
        ? `<input class="fc-ev-inp" type="number" step="any" aria-label="${label} ${c.label}" data-man="${c.q}:${k}" value="${c.cells[k].v != null ? Math.round(c.cells[k].v / 1e9) : ''}">`
        : fn(c)}</td>`).join('')}
    </tr>`;
    const modeSel = c => `<select class="fc-mode" data-fc-mode aria-label="Cách dự phóng ${c.label}">${
      [['geo', 'Theo đà'], ['plan', 'Kế hoạch'], ['ai', 'AI'], ['manual', 'Nhập tay']]
        .map(([m, l]) => `<option value="${m}" data-hint="${modeHint(m, c.q === 4)}"${c.cells.ttm.mode === m ? ' selected' : ''}${(m === 'ai' || m === 'plan') && c.cells.ttm.opts[m] == null ? ' disabled' : ''}>${l}</option>`).join('')}</select>`;
    const fut = a.qCols.filter(c => c.kind !== 'act');
    const pxRow = `<tr><td>Thị giá (đ/cp)</td>${a.qCols.filter(c => c.kind === 'act').map(c => `<td class="num" title="Giá ngày ${mktEsc(c.pxDate)}">${fcFmtVnd(c.px)}</td>`).join('')}${fut.length ? `<td class="num est" colspan="${fut.length}" style="text-align:center;">${fcFmtVnd(a.adjPrice)} <small>(giá ${mktEsc(a.lastPxDate)})</small></td>` : ''}</tr>`;
    const evRows = a.ev2026.filter(e => e.c === 'ISS' && !e.inActBctc);

    fcMenuClose?.();
    const openNotes = Array.from(content.querySelectorAll('.fc-more'), d => d.open);
    content.innerHTML = `<div class="fc-page">
      <div class="fc-kpis">
        <div class="fc-kpi">
          <div class="lbl">Nhóm &amp; Cơ sở KH</div>
          <div class="val" style="font-size:15px;">${mktEsc(a.groupMeta.label)}</div>
          <div class="sub">Tính theo <b>${basisLbl}</b> ${a.planYear} ${a.planType === a.defPlanType ? '(tự nhận diện)' : '(ghi đè)'}</div>
        </div>
        <div class="fc-kpi">
          <div class="lbl">Thị giá (${mktEsc(a.lastPxDate || '—')})</div>
          <div class="val">${fcFmtVnd(a.adjPrice)}</div>
          <div class="sub">${a.baseShares ? `SLCP: ${fcFmtM(a.baseShares, 1)} tr (${mktEsc(a.sharesSource)})` : '<span class="fc-amber">Thiếu SLCP (nhập bên dưới)</span>'}</div>
        </div>
        <div class="fc-kpi">
          <div class="lbl">P/B cuối ${a.planYear}</div>
          <div class="val" style="color:var(--primary-ink);">${fcFmtX(q4?.pb, 2)}</div>
          <div class="sub">BVPS Q4: ${fcFmtVnd(q4?.bvps)} đ</div>
        </div>
        <div class="fc-kpi">
          <div class="lbl">P/E cuối ${a.planYear}</div>
          <div class="val">${fcFmtX(q4?.pe, 1)}</div>
          <div class="sub">EPS Q4: ${fcFmtVnd(q4?.eps)} đ</div>
        </div>
        ${a.group === 'bank' ? '' : `<div class="fc-kpi">
          <div class="lbl">P/S cuối ${a.planYear}</div>
          <div class="val">${fcFmtX(q4?.ps, 2)}</div>
          <div class="sub">DT/CP Q4: ${fcFmtVnd(q4?.sps)} đ</div>
        </div>`}
        <div class="fc-kpi">
          <div class="lbl">Lịch sử đạt ≥ 95% KH</div>
          ${probBadge(a.nHist, a.kHist, a.probHistRaw, a.probHistSmooth)}
        </div>
        <div class="fc-kpi">
          <div class="lbl">Sai số kiểm định BV</div>
          <div class="val">${a.btMedAbsErr != null ? a.btMedAbsErr.toFixed(1) + '%' : '—'}</div>
          <div class="sub">n = ${a.backtest.length} năm kiểm định</div>
        </div>
      </div>

      <div class="table-panel" style="margin-bottom:14px;">
        <div class="table-title">
          <span>Giả định kế hoạch ${a.planYear}</span>
          <button type="button" class="mkt-btn ghost" id="fcResetBtn" style="padding:4px 10px; font-size:12px;">Đặt lại mặc định</button>
        </div>
        <div class="fc-assump">
          <div class="fc-fld">
            <label>Chỉ tiêu công bố KH</label>
            <select id="fcPlanType">
              <option value="pbt"${a.planType === 'pbt' ? ' selected' : ''}>LNTT kế hoạch</option>
              <option value="np"${a.planType === 'np' ? ' selected' : ''}>LNST kế hoạch</option>
            </select>
          </div>
          <div class="fc-fld">
            <label>${basisLbl} kế hoạch ${a.planYear} (tỷ) <small>${a.defPlanB != null ? 'VND: ' + mktFmtNum(a.defPlanB, 0) : 'chưa có'}</small></label>
            <input id="fcPlanB" type="number" step="10" class="${isOv('planB') ? 'ov' : ''}" placeholder="—" value="${a.planB != null ? Number(a.planB.toFixed(1)) : ''}">
          </div>
          <div class="fc-fld">
            <label>${mktEsc(ratioLbl)} <small>n=${a.activeRatioObj.n} ${a.activeRatioObj.unit}</small></label>
            <input id="fcParentRatio" type="number" step="0.005" class="${isOv('parentRatio') ? 'ov' : ''}" placeholder="—" value="${a.effParentRatio != null ? a.effParentRatio.toFixed(3) : ''}">
          </div>
          ${a.group === 'bank' || a.pubRev ? '' : `<div class="fc-fld">
            <label>${basisLbl} / DT thuần <small>chưa công bố DT, lấy trung vị</small></label>
            <input id="fcRevMargin" type="number" step="0.005" class="${isOv('revMargin') ? 'ov' : ''}" placeholder="—" value="${a.effMargin != null ? a.effMargin.toFixed(3) : ''}">
          </div>`}
          <div class="fc-fld">
            <label>${a.anchored ? '% lãi còn lại cộng vào VCSH' : '% tăng VCSH / LNST mẹ'} <small>${a.anchored ? 'mặc định 100%' : 'n=' + a.ratios.eqInc.n + ' năm'}</small></label>
            <input id="fcEqInc" type="number" step="0.01" class="${isOv('eqInc') ? 'ov' : ''}" placeholder="—" value="${a.effEqInc != null ? a.effEqInc.toFixed(3) : ''}">
          </div>
          <div class="fc-fld">
            <label>LICĐKKS / VCSH <small>n=${a.ratios.miRatio.n} ${a.ratios.miRatio.unit}</small></label>
            <input id="fcMiRatio" type="number" step="0.005" class="${isOv('miRatio') ? 'ov' : ''}" placeholder="—" value="${a.effMiRatio != null ? a.effMiRatio.toFixed(3) : ''}">
          </div>
          <div class="fc-fld">
            <label>Cổ tức tiền chưa ghi sổ (đ/cp) <small>${a.autoDiv2026 ? 'lịch: ' + a.autoDiv2026 : 'không có'}</small></label>
            <input id="fcDiv" type="number" step="100" class="${isOv('planDivVps') ? 'ov' : ''}" placeholder="—" value="${a.divVps || isOv('planDivVps') ? a.divVps : ''}">
          </div>
          <div class="fc-fld">
            <label>Số CP hiện hành (triệu) <small>${a.baseShares ? mktEsc(a.sharesSource) : 'thiếu'}</small></label>
            <input id="fcShares" type="number" step="1" class="${isOv('sharesM') ? 'ov' : ''}" placeholder="—" value="${isOv('sharesM') ? ov.sharesM : (a.baseShares ? (a.baseShares / 1e6).toFixed(2) : '')}">
          </div>
        </div>
        <details class="fc-more"><summary>Lưu ý khi đọc số</summary><div class="fc-note">
          <b>${mktEsc(a.groupMeta.label)}:</b> ${mktEsc(a.groupMeta.note)}
          ${a.ratios.shifted ? ` · Phát hiện đổi cấu trúc sở hữu từ <b>${mktEsc(a.ratios.shiftLabel)}</b> nên tỷ lệ LNST mẹ và LICĐKKS/VCSH chỉ lấy các quý sau mốc này.` : ''}
          ${a.ratios.eqInc.excluded.length ? ` · Đã loại năm có tăng vốn thu tiền khỏi trung vị tăng VCSH: <b>${a.ratios.eqInc.excluded.join(', ')}</b>.` : ''}
          ${a.totalFutureProceeds > 0 ? ` · Đã cộng tiền thu phát hành dự kiến: <b>+${fcFmtB(a.totalFutureProceeds, 0)} tỷ</b> vào VCSH ${a.planYear}.` : ''}
        </div></details>
      </div>

      <div class="table-panel" style="margin-bottom:14px;">
        <div class="table-title"><span>1. Bảng lịch sử theo năm &amp; Dự phóng ${a.planYear}</span><span class="table-hint">Đơn vị: tỷ đồng</span></div>
        <div class="table-scroll">
          <table class="mkt-table fc-table">
            <thead>
              <tr>
                <th>Chỉ tiêu</th>
                ${a.annual.map(x => `<th>${x.y}</th>`).join('')}
                <th class="est">${a.planYear}${q4?.cells ? modeSel(q4) : ` (${yLbl})`}</th>
              </tr>
            </thead>
            <tbody>
              ${a.group === 'bank' ? '' : yRow('Doanh thu thuần', x => fcFmtB(x.rev, 0), yInp('rev', yc.rev, byRatio(yc.rev, yc.mode === 'plan' && a.pubRev == null && yc.rev === a.planRev)))}
              ${a.group === 'bank' ? '' : yRow(`${basisLbl} / Doanh thu thuần`, x => fcFmtPct(x.rev > 0 ? (a.planType === 'pbt' ? x.pbt : x.npt) / x.rev : null, 1), fcFmtPct(yc.rev > 0 && yBase != null ? yBase / yc.rev : null, 1))}
              ${yRow('Lợi nhuận trước thuế', x => fcFmtB(x.pbt, 0), byRatio(yc.pbt, yc.pbtDerived))}
              ${yRow('Lợi nhuận sau thuế', x => fcFmtB(x.npt, 0), byRatio(yc.npt, yc.nptDerived))}
              ${yRow('Lợi nhuận của cổ đông công ty mẹ', x => fcFmtB(x.np, 0), yInp('ttm', yc.np, fcFmtB(yc.np, 0)), 'hl')}
              ${yRow(ratioLbl, x => fcFmtPct(a.planType === 'pbt' ? (x.pbt > 0 ? x.np / x.pbt : null) : (x.npt > 0 ? x.np / x.npt : null), 1), fcFmtPct(yBase > 0 && yc.np != null ? yc.np / yBase : null, 1))}
              ${yRow('Vốn chủ sở hữu', x => fcFmtB(x.eq, 0), yInp('eq', yc.eq, fcFmtB(yc.eq, 0)), 'hl')}
              ${yRow('% tăng VCSH / LNST CĐ mẹ', x => fcFmtPct((x.eq != null && x.prevEq != null && x.np > 0) ? (x.eq - x.prevEq) / x.np : null, 1), fcFmtPct(yc.eqInc, 1))}
              ${yRow('LICĐKKS', x => fcFmtB(x.mi, 0), fcFmtB(yc.mi, 0))}
              ${yRow('LICĐKKS / VCSH', x => fcFmtPct(x.eq > 0 ? x.mi / x.eq : null, 1), fcFmtPct(yc.eq > 0 && yc.mi != null ? yc.mi / yc.eq : null, 1))}
            </tbody>
          </table>
        </div>
        <details class="fc-more"><summary>Công thức tính</summary><p class="fc-note">
          <b>Cột ${a.planYear}</b> lấy đúng số cột Q4/${a.planYear} của bảng 2. Lựa chọn cách tính dùng chung cho bảng 1, bảng 2 và Bảng số liệu ở Hồ sơ. Số ghi “theo tỷ lệ” là số suy ra, ví dụ LNTT, LNST = LNST CĐ mẹ / tỷ lệ tương ứng. <b>% tăng VCSH</b> = (VCSH ${a.planYear} − VCSH ${a.planYear - 1}) / LNST CĐ mẹ ${a.planYear}.<br>
          <b>Khi chọn Kế hoạch:</b><br>
          <b>LNST CĐ mẹ ${a.planYear} (KH)</b> = ${basisLbl} ${a.planYear} × MEDIAN(${a.planType === 'pbt' ? 'LNST mẹ / LNTT' : 'LNST mẹ / LNST'}).${a.splitPlan ? ` Cơ cấu sở hữu đổi giữa năm: tỷ lệ này chỉ áp cho phần kế hoạch còn lại từ ${mktEsc(a.ratios.shiftLabel)}, các quý trước lấy LNST mẹ thực tế.` : ''}
          <b>VCSH ${a.planYear} (KH)</b> = ${a.anchored ? `VCSH Q${a.lastActQ}/${a.planYear} + (LNST mẹ cả năm − lãi ${a.lastActQ * 3} tháng) × tỷ lệ cộng vào VCSH` : `VCSH ${a.planYear - 1} + tỷ lệ tăng VCSH × LNST mẹ`} + tiền phát hành dự kiến − cổ tức tiền chưa ghi sổ.
          ${a.ratios.shifted && a.activeRatioObj.n < 2 ? '<br><span class="fc-amber">Tỷ lệ LNST mẹ mới chỉ dựa trên 1 quý sau khi đổi cấu trúc, nên đọc thận trọng.</span>' : ''}
        </p></details>
      </div>

      <div class="table-panel" style="margin-bottom:14px;">
        <div class="table-title"><span>2. Bảng dự phóng theo quý (Q4/${a.planYear - 1} – Q4/${a.planYear})</span><span class="table-hint">Thực tế từ BCTC · Nội suy hình học tới Q4/${a.planYear}</span></div>
        <div class="table-scroll">
          <table class="mkt-table fc-table fc-q">
            <thead>
              <tr>
                <th>Chỉ tiêu</th>
                ${a.qCols.map(c => `<th class="${c.kind === 'act' ? 'act' : 'est'}">${c.label}${c.kind === 'act' ? '<small>Thực tế</small>' : modeSel(c)}</th>`).join('')}
              </tr>
            </thead>
            <tbody>
              ${qRow('Số CP (triệu)', c => fcFmtM(c.sh, 1))}
              ${pxRow}
              ${qRow('Vốn hoá (tỷ đồng)', c => fcFmtB(c.mcap, 0))}
              ${qRow('VCSH (tỷ đồng)', c => fcFmtB(c.eq, 0), 'key', 'eq')}
              ${qRow('LICĐKKS (tỷ đồng)', c => fcFmtB(c.mi, 0))}
              ${qRow('BV = VCSH − LICĐKKS (tỷ)', c => fcFmtB(c.bv, 0), 'hl')}
              ${qRow('BVPS (đ/cp)', c => fcFmtVnd(c.bvps))}
              ${qRow('P/B (lần)', c => fcFmtX(c.pb, 2), 'key', null)}
              ${qRow('Trailing Earning (4 quý, tỷ)', c => fcFmtB(c.ttm, 0), 'key', 'ttm')}
              ${qRow('EPS (đ/cp)', c => fcFmtVnd(c.eps))}
              ${qRow('P/E (lần)', c => fcFmtX(c.pe, 1), 'key', null)}
              ${a.group === 'bank' ? '' : qRow('Trailing Revenue (4 quý, tỷ)', c => fcFmtB(c.rev, 0), 'key', 'rev')
                + qRow('Doanh thu / CP (đ)', c => fcFmtVnd(c.sps))
                + qRow('P/S (lần)', c => fcFmtX(c.ps, 2), 'key', null)}
            </tbody>
          </table>
        </div>
        ${a.planWarn ? `<p class="fc-note fc-amber">${a.planWarn} Đổi cách tính ở menu trên đầu cột quý cuối.</p>` : ''}
        ${ai ? `<p class="fc-note">AI (${mktEsc(ai.updated)}, ${ai.basis === 'news' ? 'theo tin tức' : 'tự ước lượng'}): ${mktEsc(ai.note)} ${(ai.sources || []).filter(u => /^https?:/.test(u)).map((u, i) => `<a href="${mktEsc(u)}" target="_blank" rel="noopener">nguồn ${i + 1}</a>`).join(' ')}</p>` : '<p class="fc-note">Chưa có dự phóng AI cho mã này (chạy workflow Update Market).</p>'}
        <details class="fc-more"><summary>Cách tính từng lựa chọn và nguồn giá</summary><div class="fc-note">
          <b>Theo đà</b>: quý cuối kéo dài tốc độ 3 quý gần nhất, quý giữa nối từ quý thực tế tới số quý cuối.
          <b>Kế hoạch</b>: theo kế hoạch công ty công bố. <b>AI</b>: tra tin, không có thì ước lượng. <b>Nhập tay</b>: gõ lợi nhuận và VCSH vào ô.
          ${ai?.compare ? `<br><b>AI đánh giá:</b> ${mktEsc(ai.compare)}` : ''}</div>
        <p class="fc-note">Quý đã có BCTC: giá, P/E, P/B lấy tại ngày công bố BCTC, số CP là số tại ngày lấy giá (gồm đợt thưởng/chia tách đã GDKHQ). Quý chưa có: tính theo giá mới nhất và số CP sau các đợt phát hành được chọn.</p></details>
      </div>

      ${evRows.length ? `
      <div class="table-panel" style="margin-bottom:14px;">
        <div class="table-title"><span>3. Đợt phát hành ${a.planYear} chưa vào BCTC (${evRows.length})</span></div>
        <div class="table-scroll">
          <table class="mkt-table fc-table">
            <thead><tr><th>Áp dụng</th><th>Ngày GDKHQ</th><th>Nội dung</th><th>Tỷ lệ</th><th>Giá phát hành (đ)</th></tr></thead>
            <tbody>${evRows.map(e => `<tr>
              <td style="text-align:center;"><input type="checkbox" data-ev-ck="${mktEsc(e.id)}"${e.enabled ? ' checked' : ''}></td>
              <td>${mktEsc(e.ex || 'Chưa có ngày')}</td>
              <td style="text-align:left; white-space:normal; min-width:200px;">${mktEsc(e.t)}</td>
              <td class="num">${e.r != null ? (e.r * 100).toFixed(2) + '%' : '—'}</td>
              <td class="num">${e.kind === 'free' ? '—' : `<select class="fc-mode" data-ev-mode="${mktEsc(e.id)}"><option value="ai"${e.pxMode === 'ai' ? ' selected' : ''}>AI dự phóng</option><option value="manual"${e.pxMode === 'manual' ? ' selected' : ''}>Nhập tay</option></select>
                ${e.pxMode === 'manual' ? `<input class="fc-ev-inp" type="number" step="1000" data-ev-px="${mktEsc(e.id)}" value="${e.issuePrice ?? ''}">` : `${fcFmtVnd(e.estPx)} <small>${e.aiEv?.price ? (e.aiEv.basis === 'news' ? 'theo tin' : 'AI ước lượng') : 'ước tính mặc định'}</small>`}`}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
        ${a.dropped.length ? `<p class="fc-note">Đã bỏ ${a.dropped.length} dòng trùng / đã huỷ: ${a.dropped.map(e => `${mktEsc(String(e.t).replace('Phát hành cổ phiếu - ', ''))} (công bố ${mktEsc(e.pub)}${e.dup_by === 'ai' ? `, AI: ${mktEsc(e.dup_why)}${/^https?:/.test(e.dup_src || '') ? ` <a href="${mktEsc(e.dup_src)}" target="_blank" rel="noopener">nguồn</a>` : ''}` : ''})`).join('; ')}.</p>` : ''}
      </div>` : ''}

      <div class="mkt-grid two">
        <div class="table-panel">
          <div class="table-title"><span>Lịch sử hoàn thành kế hoạch ≥ 95%</span><span class="table-hint">${a.nHist ? `${a.kHist}/${a.nHist} năm` : '—'}</span></div>
          ${a.histPlan.length ? `<div class="table-scroll">
            <table class="mkt-table fc-table">
              <thead><tr><th>Năm</th><th>Chỉ tiêu</th><th>Kế hoạch (tỷ)</th><th>Thực hiện BCTC</th><th>% HT</th><th>≥ 95%</th></tr></thead>
              <tbody>${a.histPlan.slice().reverse().map(h => `<tr>
                <td>${h.y}</td>
                <td>${h.metric}</td>
                <td class="num">${fcFmtB(h.planVal, 0)}</td>
                <td class="num">${fcFmtB(h.actVal, 0)}</td>
                <td class="num ${h.hit95 ? 'fc-pos' : 'fc-neg'}">${(h.rate * 100).toFixed(1)}%</td>
                <td style="text-align:center;">${h.hit95 ? '<span class="fc-tag act">Đạt</span>' : '<span class="fc-tag warn">Không</span>'}</td>
              </tr>`).join('')}</tbody>
            </table>
          </div>` : '<p class="fc-note">Chưa có đủ dữ liệu kế hoạch và BCTC các năm trước.</p>'}
        </div>

        <div class="table-panel">
          <div class="table-title"><span>Kiểm định ngược (sai số BV cuối năm)</span><span class="table-hint">${a.btMedAbsErr != null ? `Trung vị: ${a.btMedAbsErr.toFixed(1)}%` : '—'}</span></div>
          ${a.backtest.length ? `<div class="table-scroll">
            <table class="mkt-table fc-table">
              <thead><tr><th>Năm</th><th>Cơ sở</th><th>BV ước tính</th><th>BV thực tế</th><th>Sai số</th></tr></thead>
              <tbody>${a.backtest.slice().reverse().map(b => `<tr>
                <td>${b.y}</td>
                <td>${b.basis === 'pbt' ? 'LNTT' : 'LNST'}</td>
                <td class="num">${fcFmtB(b.bvEst, 0)}</td>
                <td class="num">${fcFmtB(b.bvAct, 0)}</td>
                <td class="num ${Math.abs(b.errPct) <= 5 ? 'fc-pos' : (Math.abs(b.errPct) <= 10 ? 'fc-amber' : 'fc-neg')}">${b.errPct >= 0 ? '+' : ''}${b.errPct.toFixed(1)}%</td>
              </tr>`).join('')}</tbody>
            </table>
          </div>` : '<p class="fc-note">Chưa đủ dữ liệu lịch sử kế hoạch để kiểm định ngược.</p>'}
        </div>
      </div>
    </div>`;
    content.querySelectorAll('.fc-more').forEach((d, i) => { d.open = !!openNotes[i]; });
    fcDropdowns(content);

    // Bind events
    const bindNum = (id, key) => {
      const el = content.querySelector(id);
      if (!el) return;
      el.addEventListener('change', () => {
        const val = el.value.trim();
        if (val === '') delete ov[key]; else ov[key] = Number(val);
        fcSaveOv(t, ov, yr); draw();
      });
    };
    const ptEl = content.querySelector('#fcPlanType');
    if (ptEl) ptEl.addEventListener('change', () => {
      ov.planType = ptEl.value;
      delete ov.planB;
      delete ov.parentRatio;
      delete ov.revMargin;
      fcSaveOv(t, ov, yr); draw();
    });
    bindNum('#fcPlanB', 'planB');
    bindNum('#fcParentRatio', 'parentRatio');
    bindNum('#fcEqInc', 'eqInc');
    bindNum('#fcMiRatio', 'miRatio');
    bindNum('#fcDiv', 'planDivVps');
    bindNum('#fcShares', 'sharesM');
    bindNum('#fcRevMargin', 'revMargin');

    content.querySelectorAll('[data-ev-ck]').forEach(ck => {
      ck.addEventListener('change', () => {
        ov.events = ov.events || {};
        ov.events[ck.dataset.evCk] = { ...(ov.events[ck.dataset.evCk] || {}), enabled: ck.checked };
        fcSaveOv(t, ov, yr); draw();
      });
    });
    content.querySelectorAll('[data-ev-px]').forEach(inp => {
      inp.addEventListener('change', () => {
        ov.events = ov.events || {};
        const v = inp.value.trim();
        ov.events[inp.dataset.evPx] = { ...(ov.events[inp.dataset.evPx] || {}), price: v === '' ? null : Number(v) };
        fcSaveOv(t, ov, yr); draw();
      });
    });
    content.querySelectorAll('[data-fc-mode]').forEach(el => el.addEventListener('change', () => {
      ov.mode = el.value;
      fcSaveOv(t, ov, yr); draw();
    }));
    content.querySelectorAll('[data-man]').forEach(el => el.addEventListener('change', () => {
      const [q, k] = el.dataset.man.split(':');
      fcSetManual(ov, q, k, el.value);
      fcSaveOv(t, ov, yr); draw();
    }));
    content.querySelectorAll('[data-ev-mode]').forEach(el => el.addEventListener('change', () => {
      ov.events = ov.events || {};
      ov.events[el.dataset.evMode] = { ...ov.events[el.dataset.evMode], mode: el.value };
      fcSaveOv(t, ov, yr); draw();
    }));

    const rsBtn = content.querySelector('#fcResetBtn');
    if (rsBtn) rsBtn.addEventListener('click', () => { ov = fcResetOv(ov); fcSaveOv(t, ov, yr); draw(); });
  };

  draw();
}

