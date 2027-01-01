// ── Mô phỏng danh mục: thử gộp nhiều mã theo P/B, P/E, P/S dự phóng ──
const CB_KEY = 'ptv1.fc.combo';
const CB_KINDS = [['pb', 'P/B', 'Theo giá trị sổ sách'], ['pe', 'P/E', 'Theo lợi nhuận 4 quý'], ['ps', 'P/S', 'Theo doanh thu 4 quý']];
const cbCache = new Map();

function cbLoad() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(CB_KEY)) || {}; } catch {}
  // Dữ liệu có thể đến từ Worker KV: chỉ nhận mã hợp lệ và số hữu hạn (được ghép vào innerHTML)
  const okT = t => typeof t === 'string' && /^[A-Z0-9]{1,10}$/.test(t);
  const num = v => v != null && v !== '' && Number.isFinite(Number(v)) ? Math.max(0, Number(v)) : undefined;
  const rows = list => (Array.isArray(list) ? list : []).filter(r => r && okT(r.t))
    .map(r => ({ t: r.t, on: !!r.on, ...(num(r.target) !== undefined && { target: num(r.target) }) }));
  const qty = Object.fromEntries(Object.entries(s.qty || {}).map(([t, v]) => [t, num(v)]).filter(([t, v]) => okT(t) && v !== undefined));
  return { pb: rows(s.pb), pe: rows(s.pe), ps: rows(s.ps), qty };
}
function cbSave(s) {
  try { localStorage.setItem(CB_KEY, JSON.stringify(s)); } catch {}
  if (typeof prefsTouch === 'function') prefsTouch(CB_KEY);   // đồng bộ lên Worker
}

// Số CP đang nắm theo danh mục (0 = không nắm giữ)
function cbHeld(t) {
  const items = (typeof PORTFOLIO_DATA !== 'undefined' && PORTFOLIO_DATA?.positions?.items) || [];
  return items.filter(p => String(p.symbol || p.code || '').toUpperCase() === t).reduce((s, p) => s + (Number(p.qty) || 0), 0);
}

async function cbData(t) {
  if (!cbCache.has(t)) {
    const doc = await mktLoadDoc(t);
    if (!doc) return null;
    cbCache.set(t, { doc, ...(await fcLoadInputs(t, doc)) });
  }
  const x = cbCache.get(t);
  const a = fcAnalyze(x.doc, x.liveForecast, x.liveShares, fcLoadOv(t, fcPlanYear(x.doc)), x.ai);
  return { doc: x.doc, a };
}

// Một dòng = một mã trong một khung; upside = định giá mục tiêu / định giá dự phóng − 1
function cbCalc(row, kind, d) {
  const { a } = d;
  const target = row.target ?? null;   // chỉ nhập tay
  const held = cbHeld(row.t);
  const fut = a.qCols.filter(c => c.kind !== 'act');
  const q = new Map(fut.map(c => {
    const m = c[kind] > 0 ? c[kind] : null;
    return [c.label, { m, up: m && target > 0 ? target / m - 1 : null }];
  }));
  const end = a.qCols[a.qCols.length - 1];
  const prev = a.annual.find(y => y.y === a.planYear - 1);
  const growth = (now, old) => (now != null && old > 0) ? now / old - 1 : null;
  return { ...row, kind, a, target, q, held,
    gRev: a.group === 'bank' ? null : growth(end.rev, prev?.rev),
    gNp: growth(end.ttm, prev?.np) };
}

const cbPct = v => v == null ? '—' : `<span class="${v >= 0 ? 'fc-pos' : 'fc-neg'}">${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%</span>`;
const cbVnd = v => fcFmtVnd(v);   // tiền ghi đủ theo đồng

// Số CP trong mô phỏng: mã đang giữ lấy theo danh mục, bấm để nhập tay; mã chưa giữ thì luôn nhập tay
function cbQtyCell(r, manual) {
  const input = `<input class="fc-ev-inp" type="number" min="0" step="100" data-qty="${r.t}" value="${r.n ?? ''}" placeholder="Nhập" aria-label="Số CP ${r.t}">`;
  if (!r.held) return `${input}<br><small>chưa nắm giữ</small>`;
  return manual
    ? `${input}<br><button type="button" class="cb-link" data-auto="${r.t}">Dùng số đang giữ (${mktFmtNum(r.held, 0)})</button>`
    : `<b>${mktFmtNum(r.held, 0)}</b><br><button type="button" class="cb-link" data-manual="${r.t}">Nhập tay</button>`;
}

// Khối mô phỏng: cộng giá trị các mã được tích ở ba khung định giá
function cbSummary(rows, labels, qty = {}) {
  const picked = rows.filter(r => r.on).map(r => {
    const n = qty[r.t] ?? (r.held || null);
    return { ...r, n, value: n > 0 && r.a.lastPx != null ? r.a.lastPx * n : null };
  });
  if (!picked.length) return '<p class="fc-note">Tích ô “Mô phỏng” ở các khung định giá bên dưới để xem giá trị kỳ vọng.</p>';
  const valid = picked.filter(r => r.value > 0 && r.target > 0);
  const cols = labels.filter(l => picked.some(r => r.q.has(l)));
  const total = valid.reduce((s, r) => s + r.value, 0);
  // Tổng chỉ tính khi mọi mã hợp lệ đều có dự phóng ở quý đó
  const proj = l => valid.length && valid.every(r => r.q.get(l)?.up != null) ? valid.reduce((s, r) => s + r.value * (1 + r.q.get(l).up), 0) : null;
  const last = cols[cols.length - 1], end = last ? proj(last) : null;
  const kpi = (lbl, val, sub = '') => `<div class="fc-kpi"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
  const miss = picked.filter(r => !valid.includes(r));
  return `${valid.length ? `<div class="fc-kpis">
      ${kpi('Giá trị hiện tại (đ)', cbVnd(total), `${valid.length} mã`)}
      ${kpi(`Giá trị kỳ vọng ${last || ''} (đ)`, cbVnd(end))}
      ${kpi('Lãi / lỗ kỳ vọng (đ)', cbVnd(end == null ? null : end - total), cbPct(end == null ? null : end / total - 1))}</div>` : ''}
    <div class="table-scroll"><table class="mkt-table fc-table">
    <thead><tr><th>Mã</th><th>Số CP</th><th>Tỷ trọng</th><th>Giá trị hiện tại (đ)</th>${cols.map(l => `<th class="est">Giá trị ${l} (đ)</th>`).join('')}</tr></thead>
    <tbody>${picked.map(r => `<tr><td><b>${r.t}</b> <small>${r.kind.toUpperCase().split('').join('/')} ${r.target ? r.target + 'x' : ''}</small></td>
      <td class="num">${cbQtyCell(r, qty[r.t] != null)}</td>
      <td class="num">${valid.includes(r) ? fcFmtPct(r.value / total, 1) : '—'}</td><td class="num">${cbVnd(r.value)}</td>
      ${cols.map(l => { const up = r.q.get(l)?.up; return `<td class="num est">${up != null && r.value ? `${cbVnd(r.value * (1 + up))}<br><small>${cbPct(up)}</small>` : '—'}</td>`; }).join('')}</tr>`).join('')}
    ${valid.length ? `<tr class="hl"><td colspan="3">Tổng</td><td class="num">${cbVnd(total)}</td>${cols.map(l => { const v = proj(l); return `<td class="num est">${cbVnd(v)}<br><small>${cbPct(v == null ? null : v / total - 1)}</small></td>`; }).join('')}</tr>` : ''}</tbody></table></div>
    ${miss.length ? `<p class="fc-note fc-amber">Chưa vào tổng: ${miss.map(r => `${r.t} (${!(r.n > 0) ? 'chưa nhập số CP' : !(r.target > 0) ? 'chưa nhập định giá mục tiêu' : 'thiếu giá'})`).join(', ')}.</p>` : ''}`;
}

function cbFrame([kind, name, hint], rows, labels) {
  return `<div class="table-panel">
    <div class="table-title"><span><button type="button" class="mkt-btn ghost cb-add" data-add="${kind}" aria-label="Thêm mã vào khung ${name}">+</button> Định giá ${name}</span><span class="table-hint">${hint}</span></div>
    ${rows.length ? `<div class="table-scroll"><table class="mkt-table fc-table">
      <thead><tr><th>Mã</th><th>Thị giá (đ)</th><th>Tăng trưởng DT</th><th>Tăng trưởng LN</th><th>Năm đạt ≥ 95% KH</th>${labels.map(l => `<th class="est">${name} ${l}</th>`).join('')}<th>${name} mục tiêu</th><th>Giá mục tiêu ${labels[labels.length - 1] || ''}</th><th>Mô phỏng</th><th></th></tr></thead>
      <tbody>${rows.map((r, i) => {
        const up = r.q.get(labels[labels.length - 1])?.up;
        return `<tr><td><b>${r.t}</b></td><td class="num">${fcFmtVnd(r.a.lastPx)}</td>
          <td class="num">${cbPct(r.gRev)}</td><td class="num">${cbPct(r.gNp)}</td>
          <td class="num">${r.a.nHist ? `${r.a.kHist}/${r.a.nHist}` : '—'}</td>
          ${labels.map(l => { const c = r.q.get(l); return `<td class="num est">${c ? `${fcFmtX(c.m, 2)}<br><small>${cbPct(c.up)}</small>` : '<small>đã có BCTC</small>'}</td>`; }).join('')}
          <td><input class="fc-ev-inp" type="number" min="0" step="0.1" data-f="target" data-k="${kind}" data-i="${i}" value="${r.target ?? ''}" placeholder="Nhập" aria-label="${name} mục tiêu ${r.t}"></td>
          <td class="num"${up != null && r.a.adjPrice != null && r.a.lastPx != null && r.a.adjPrice !== r.a.lastPx ? ` title="Giá mục tiêu sau điều chỉnh quyền: ${fcFmtVnd(r.a.adjPrice * (1 + up))}"` : ''}>${fcFmtVnd(up != null && r.a.lastPx != null ? r.a.lastPx * (1 + up) : null)}</td>
          <td style="text-align:center"><input type="checkbox" data-f="on" data-k="${kind}" data-i="${i}"${r.on ? ' checked' : ''} aria-label="Đưa ${r.t} vào mô phỏng"></td>
          <td><button type="button" class="mkt-btn ghost cb-add" data-del="${i}" data-k="${kind}" aria-label="Bỏ ${r.t}">×</button></td></tr>`;
      }).join('')}</tbody></table></div>` : `<p class="fc-note">Bấm + để thêm mã vào khung ${name}.</p>`}
  </div>`;
}

async function renderMktCombo(content) {
  content.innerHTML = '<div class="empty">Đang tính…</div>';
  let tickers = [];
  try { tickers = Object.keys((await (await fetch('data/stocks/index.json?_=' + Date.now())).json()).tickers); } catch {}
  const alive = () => content.isConnected && mktState.subTab === 'stock' && mktState.stockView === 'combo';

  let seq = 0;   // lượt vẽ cũ xong muộn thì bỏ
  const draw = async () => {
    const my = ++seq;
    const st = cbLoad();
    const frames = await Promise.all(CB_KINDS.map(async ([k]) =>
      (await Promise.all(st[k].map(async r => { const d = await cbData(r.t); return d && cbCalc(r, k, d); }))).filter(Boolean)));
    if (my !== seq || !alive()) return;
    const rows = frames.flat();
    const labels = Array.from(new Set(rows.flatMap(r => [...r.q.keys()]))).sort((a, b) => a.slice(3).localeCompare(b.slice(3)) || a.localeCompare(b));
    fcMenuClose?.();
    content.innerHTML = `<div class="fc-page">
      <section class="table-panel cb-sim"><div class="table-title"><span>Mô phỏng danh mục</span><span class="table-hint">Chỉ gồm các quý chưa có BCTC</span></div>${cbSummary(rows, labels, st.qty)}</section>
      <h3 class="cb-sec">Định giá từng mã</h3>
      ${CB_KINDS.map((k, i) => cbFrame(k, frames[i], labels)).join('')}
      <p class="fc-note">Upside = định giá mục tiêu ÷ định giá dự phóng − 1. Định giá dự phóng lấy theo lựa chọn ở mục Dự phóng của từng mã. Định giá mục tiêu do bạn nhập. Chưa tính cổ tức, thuế, phí.</p></div>`;

    // Vị trí trong khung tính theo mã hiển thị được, nên tra lại theo mã
    const rowOf = el => st[el.dataset.k].find(r => r.t === frames[CB_KINDS.findIndex(k => k[0] === el.dataset.k)][Number(el.dataset.i ?? el.dataset.del)].t);
    content.querySelectorAll('[data-f]').forEach(el => el.addEventListener('change', () => {
      const r = rowOf(el), f = el.dataset.f;
      if (!r) return;
      if (f === 'on') {
        r.on = el.checked;   // một mã chỉ gộp theo một phương pháp, tránh cộng trùng
        if (r.on) CB_KINDS.forEach(([k]) => st[k].forEach(o => { if (o !== r && o.t === r.t) o.on = false; }));
      } else if (el.value === '') delete r[f];
      else r[f] = Math.max(0, Number(el.value));
      cbSave(st); draw();
    }));
    content.querySelectorAll('[data-qty]').forEach(el => el.addEventListener('change', () => {
      if (el.value === '') delete st.qty[el.dataset.qty]; else st.qty[el.dataset.qty] = Math.max(0, Number(el.value));
      cbSave(st); draw();
    }));
    content.querySelectorAll('[data-manual]').forEach(el => el.addEventListener('click', () => {
      const t = el.dataset.manual;
      st.qty[t] = cbHeld(t); cbSave(st); draw().then(() => content.querySelector(`[data-qty="${t}"]`)?.focus());
    }));
    content.querySelectorAll('[data-auto]').forEach(el => el.addEventListener('click', () => {
      delete st.qty[el.dataset.auto]; cbSave(st); draw();
    }));
    content.querySelectorAll('[data-del]').forEach(el => el.addEventListener('click', () => {
      const r = rowOf(el);
      st[el.dataset.k] = st[el.dataset.k].filter(o => o !== r); cbSave(st); draw();
    }));
    content.querySelectorAll('[data-add]').forEach(btn => btn.addEventListener('click', async () => {
      const k = btn.dataset.add;
      const list = tickers.filter(t => !st[k].some(r => r.t === t));
      const banks = new Set();
      if (k === 'ps') await Promise.all(list.map(async t => { const d = await mktLoadDoc(t); if (d && fcDetectGroup(d) === 'bank') banks.add(t); }));
      const sel = document.createElement('select');
      list.filter(t => !banks.has(t)).forEach(t => sel.add(new Option(t, t)));
      if (!sel.options.length) return;
      sel.selectedIndex = -1;
      sel.addEventListener('change', () => { st[k].push({ t: sel.value, on: false }); cbSave(st); draw(); });
      fcMenuClose?.();
      fcOpenMenu(sel, btn);
    }));
  };
  await draw();
}
