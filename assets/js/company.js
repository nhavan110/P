// ── PHÂN TÍCH DOANH NGHIỆP (nằm trong Thị trường → Cổ phiếu → Hồ sơ) ────────
// data/companies.json: số liệu do fetch_company_financials.py tạo từ các file .xlsx trên Drive.
// data/company_ai.json: phân tích tự tổng hợp rồi commit tay. Thiếu file nào thì ẩn phần đó.
const companyState = { loaded: false, loading: null, data: {}, ai: null, updatedAt: null, sheet: null };

function loadCompanyData() {
  if (companyState.loaded) return Promise.resolve();
  if (companyState.loading) return companyState.loading;
  const get = async path => {
    try {
      const r = await fetch(`${path}?_=${Date.now()}`);
      return r.ok ? await r.json() : null;
    } catch (e) { return null; }
  };
  companyState.loading = Promise.all([get('data/companies.json'), get('data/company_ai.json')]).then(([co, ai]) => {
    companyState.data = co?.companies || {};
    companyState.updatedAt = co?.generated_at || null;
    companyState.ai = ai;
    companyState.loaded = !!(co || ai);   // lỗi cả hai thì lần mở sau tải lại
    companyState.loading = null;
  });
  return companyState.loading;
}

// Chỉ số hiển thị nhanh trên mỗi ô doanh nghiệp: lấy từ sheet chi_so_tai_chinh, khớp theo TỪ KHÓA tên hàng
// (mỗi nhóm lấy hàng khớp đầu tiên) nên doanh nghiệp thường và ngân hàng đều ra đúng chỉ số của mình.
const CO_CARD_METRICS = [
  { label: 'ROE', keys: ['roe'] },
  { label: 'ROA', keys: ['roa'] },
  { label: 'NIM', keys: ['nim'] },
  { label: 'CIR', keys: ['cir'] },
  { label: 'Biên ròng', keys: ['biên lợi nhuận ròng'] },
  { label: 'D/E', keys: ['d/e'] },
  { label: 'LN tăng', keys: ['tăng trưởng ln', 'tăng trưởng lnst'] },
];
const CO_CARD_MAX_METRICS = 4;

// Năm thực tế mới nhất = cột năm lớn nhất của balance_sheet (cột 2026 trong chi_so_tai_chinh là ước tính).
function coLastActualYear(co) {
  const bs = (co.sheets || []).find(s => s.name === 'balance_sheet');
  const years = (bs?.rows?.[0] || []).slice(1).map(Number).filter(Number.isFinite);
  return years.length ? Math.max(...years) : null;
}

function coCardMetrics(co) {
  const sheet = (co?.sheets || []).find(s => s.name === RATIO_SHEET_NAME);
  if (!sheet?.rows?.length) return { items: [], year: null };
  const header = sheet.rows[0];
  const lastYear = coLastActualYear(co);
  const colIdx = [];
  header.forEach((h, i) => { if (i > 0 && (lastYear == null || Number(h) <= lastYear)) colIdx.push(i); });
  const items = [];
  let usedYear = null;
  for (const m of CO_CARD_METRICS) {
    if (items.length >= CO_CARD_MAX_METRICS) break;
    const row = sheet.rows.slice(1).find(r => r[0] && m.keys.some(k => normLabel(r[0]).startsWith(k)));
    if (!row) continue;
    for (let j = colIdx.length - 1; j >= 0; j--) {
      const v = row[colIdx[j]];
      if (typeof v === 'number') {
        items.push({ label: m.label, text: fmtByFormat(classifyRatioRow(row[0], row.slice(1)), v), cls: ratioCellColorClass(row[0], v).trim() });
        usedYear = usedYear ?? header[colIdx[j]];
        break;
      }
    }
  }
  return { items, year: usedYear };
}

const escHtml = x => String(x ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
// Xếp loại mới: Tốt / Ổn / Cảnh báo (+ "Không áp dụng" cho từng nhóm). Giữ nhãn cũ để đọc được company_ai.json chưa đánh giá lại.
const CO_RATING_CLASS = { 'Tốt': 'good', 'Ổn': 'warn', 'Cảnh báo': 'bad', 'Không áp dụng': 'na',
  'Tích cực': 'good', 'Trung lập': 'warn', 'Thận trọng': 'bad' };

// Các khối chi tiết của 1 mã trình bày theo 4 mục: Tổng quan · Mô hình kinh doanh · Tài chính · Câu chuyện doanh nghiệp
function coDetailHtml(ai) {
  const E = escHtml;
  const list = (arr, cls) => (arr || []).length ? `<ul class="co-list ${cls}">${arr.map(x => `<li>${E(x)}</li>`).join('')}</ul>` : '';
  const secs = [];

  const ov = ai.overview || {};
  const lt = ai.latest || {};
  const position = ov.position || ai.business?.position || '';
  const latestItems = ov.latest_items || lt.items || [];
  const latestPeriod = ov.latest_period || lt.period || '';
  const latestAsOf = ov.latest_as_of || lt.as_of || '';
  if (position || latestItems.length) {
    secs.push(`<div class="co-sec"><h4>Tổng quan</h4>
      ${position ? `<p>${E(position)}</p>` : ''}
      ${latestItems.length ? `<h5>Cập nhật mới nhất${latestPeriod ? ' · ' + E(latestPeriod) : ''}${latestAsOf ? ' (đến ' + E(latestAsOf) + ')' : ''}</h5>${list(latestItems, 'watch')}` : ''}
    </div>`);
  }

  const biz = ai.business;
  if (biz) {
    secs.push(`<div class="co-sec"><h4>Mô hình kinh doanh</h4>
      ${biz.overview ? `<p>${E(biz.overview)}</p>` : ''}
      ${(biz.segments || []).length ? `<div class="co-seg">${biz.segments.map(g => `<div>${g.role ? `<em>${E(g.role)}</em>` : ''}<b>${E(g.name)}</b>${g.detail ? `<span>${E(g.detail)}</span>` : ''}</div>`).join('')}</div>` : ''}
      ${(biz.moat || []).length ? `<h5>Lợi thế cạnh tranh</h5>${list(biz.moat, 'up')}` : ''}
    </div>`);
  }

  const fin = ai.financials || {};
  const scores = fin.scores || ai.scores || [];
  const strengths = fin.strengths || ai.strengths || [];
  const weaknesses = fin.weaknesses || ai.weaknesses || [];
  const dataNotes = fin.notes || ai.data_notes || [];
  if (scores.length || strengths.length || weaknesses.length || dataNotes.length) {
    const scoreCards = scores.length ? `<div class="co-scores-grid">${scores.map(sc => `
      <div class="co-sc">
        <div class="co-sc-head"><span class="co-badge ${CO_RATING_CLASS[sc.rating] || 'na'}">${E(sc.rating)}</span><span>${E(sc.group)}</span></div>
        <div>${E(sc.comment)}</div>
        ${sc.evidence ? `<div class="co-sc-ev">${E(sc.evidence)}</div>` : ''}
      </div>`).join('')}</div>` : '';
    const sw = (strengths.length || weaknesses.length) ? `<div class="co-two">
      ${strengths.length ? `<div><h5>Điểm mạnh</h5>${list(strengths, 'up')}</div>` : ''}
      ${weaknesses.length ? `<div><h5>Điểm yếu</h5>${list(weaknesses, 'down')}</div>` : ''}
    </div>` : '';
    secs.push(`<div class="co-sec"><h4>Tài chính</h4>
      ${scoreCards}${sw}
      ${dataNotes.length ? `<h5>Lưu ý đối chiếu số liệu</h5>${list(dataNotes, 'watch')}` : ''}
    </div>`);
  }

  const st = ai.story || ai.outlook;
  if (st) {
    const narrative = st.narrative || st.story || '';
    const drivers = st.drivers || [];
    const risks = st.risks || ai.risks || [];
    secs.push(`<div class="co-sec"><h4>Câu chuyện doanh nghiệp</h4>
      ${narrative ? `<p>${E(narrative)}</p>` : ''}
      ${(drivers.length || risks.length) ? `<div class="co-two" style="margin-top:10px">
        ${drivers.length ? `<div><h5>Động lực</h5>${list(drivers, 'up')}</div>` : ''}
        ${risks.length ? `<div><h5>Rủi ro</h5>${list(risks, 'down')}</div>` : ''}
      </div>` : ''}
    </div>`);
  }

  const foot = [ai.updated_at ? 'Cập nhật ' + E(String(ai.updated_at).replace('T', ' ')) : '', ai.model ? E(ai.model) : ''].filter(Boolean).join(' · ');
  if (foot) secs.push(`<div class="co-foot">${foot}</div>`);
  return secs.length ? `<div class="co-detail">${secs.join('')}</div>` : '';
}

function coRowHtml(ticker) {
  const co = companyState.data[ticker];
  const ai = companyState.ai?.companies?.[ticker];
  const E = escHtml;
  const { items, year } = coCardMetrics(co);
  const metrics = items.length
    ? `<div class="co-metrics-line">${items.map(m => `<div><span>${E(m.label)}</span> <b class="${m.cls.replace('ft-', 'mt-')}">${m.text}</b></div>`).join('')}</div>
       ${year ? `<div class="co-ai-tag">Số liệu năm ${E(year)}</div>` : ''}`
    : '';
  const overall = ai?.overall || ai?.rating;            // 'rating' = định dạng cũ
  const badge = overall ? `<span class="co-badge ${CO_RATING_CLASS[overall] || 'warn'}">${E(overall)}</span>` : '';
  const scores = ai?.financials?.scores || ai?.scores || [];
  const tags = ai
    ? (ai.type || []).map(t => `<span class="co-tag">${E(t)}</span>`).join('')
    : '';
  const detail = ai ? coDetailHtml(ai) : '';

  const middle = ai
    ? `${ai.tagline ? `<div class="co-tagline">${E(ai.tagline)}</div>` : (ai.headline ? `<div class="co-tagline">${E(ai.headline)}</div>` : '')}
       <p class="co-sum">${E(ai.summary)}</p>
       ${scores.length ? `<div class="co-chips">${scores.map(sc => `<span class="co-chip ${CO_RATING_CLASS[sc.rating] || 'na'}" title="${E(sc.group)}: ${E(sc.rating)}"><i></i>${E(sc.group)}</span>`).join('')}</div>` : ''}
       ${detail ? `<button type="button" class="co-toggle">Xem chi tiết ▾</button>` : ''}`
    : `<div class="co-ai-tag">Chưa có phân tích cho mã này.</div>`;

  return `
    <article class="co-row${detail ? ' has-ai' : ''}" data-ticker="${E(ticker)}">
      <div class="co-row-main">
        <div class="co-id">
          <span class="co-ticker">${E(ticker)}</span>
          ${ai?.name ? `<div class="co-name">${E(ai.name)}</div>` : ''}
          ${ai?.sector ? `<div class="co-sector">${E(ai.sector)}</div>` : ''}
          ${badge}
          ${tags ? `<div class="co-tags">${tags}</div>` : ''}
          ${metrics}
        </div>
        <div>${middle}</div>
      </div>
      ${detail}
    </article>`;
}

// Định dạng 1 cell: số → nhóm hàng nghìn theo vi-VN (âm tô màu coral), text/None giữ nguyên.
function fmtCoCell(v) {
  if (v === null || v === undefined || v === '') return '';
  if (typeof v === 'number') {
    const isInt = Number.isInteger(v);
    return new Intl.NumberFormat('vi-VN', {
      minimumFractionDigits: isInt ? 0 : 2,
      maximumFractionDigits: isInt ? 0 : 2,
    }).format(v);
  }
  return String(v);
}

// ── Quy tắc định dạng riêng cho sheet "chi_so_tai_chinh" ────────────────────
// Bám theo TỪ KHÓA trong tên hàng (cột đầu), không bám theo vị trí/thứ tự
// hàng → đổi thứ tự hàng không ảnh hưởng gì. Nếu đổi TÊN hàng nhưng vẫn giữ
// từ khóa gốc (vd vẫn còn chữ "ROE", "D/E", "Biên lợi nhuận gộp"...) thì vẫn
// nhận đúng; nếu đổi tên khác hẳn (mất hết từ khóa) thì dòng đó sẽ rơi về xử
// lý mặc định (xem classifyRatioRow) và mất tô màu, cần sửa lại rule bên dưới.
const RATIO_SHEET_NAME = 'chi_so_tai_chinh';

// Đơn vị hiển thị chốt theo TÊN dòng trước, độ lớn giá trị chỉ là phương án cuối:
//   'plain'    : số ngày, số tiền (đồng)
//   'multiple' : "x,xx" không kèm đơn vị (đòn bẩy, thanh khoản, vòng quay, khả năng trả lãi)
//   'percent'  : tỷ suất, tỷ trọng, tăng trưởng (kể cả khi vượt 800%)
const PLAIN_NUMBER_KEYWORDS = ['DPO', 'DSO', 'DIO', 'vòng quay tiền mặt', 'số ngày'];
const MULTIPLE_KEYWORDS = ['d/e', '/vốn chủ sở hữu', 'dt/ts', 'ts ngắn hạn/nợ ngắn hạn', '(ts ngắn hạn', 'ebit/chi phí lãi vay', 'tăng vcsh/ln'];
const PERCENT_KEYWORDS = ['roe', 'roa', 'roce', 'croic', 'tăng trưởng', 'biên ', 'nim', 'casa', 'npl', 'cof', 'llr', 'car', 'ldr', 'cir', '%', 'tỷ lệ',
  'capex/', 'fcf/', 'ebit/', 'htk/', 'vcsh/', '/ts', '/dt', '/tài sản', '/nợ', '/ln', '/thu nhập', '/giá trị', 'khấu hao/', 'bán hàng, quản lý/', 'lãi vay/'];
// Từ ngưỡng này trở lên là số tiền (đồng), không thể là tỷ số
const MONEY_MAGNITUDE = 1e6;
const RATIO_MAGNITUDE_THRESHOLD = 8;

function normLabel(label) {
  return String(label ?? '').toLowerCase();
}

function rowHasKeyword(label, keywords) {
  const l = normLabel(label);
  return keywords.some(k => l.includes(k.toLowerCase()));
}

// Trả về 'year' | 'plain' | 'multiple' | 'percent' cho cả dòng (áp dụng đồng nhất cho mọi cột).
function classifyRatioRow(label, values) {
  const nums = values.filter(v => typeof v === 'number');
  if (!nums.length) return 'plain';
  if (nums.every(v => Number.isInteger(v) && v >= 2000 && v <= 2100)) return 'year';   // dòng tiêu đề năm chen giữa bảng
  const maxAbs = Math.max(...nums.map(v => Math.abs(v)));
  if (maxAbs === 0 || maxAbs >= MONEY_MAGNITUDE || rowHasKeyword(label, PLAIN_NUMBER_KEYWORDS)) return 'plain';
  if (rowHasKeyword(label, MULTIPLE_KEYWORDS)) return 'multiple';
  if (rowHasKeyword(label, PERCENT_KEYWORDS)) return 'percent';
  return maxAbs < RATIO_MAGNITUDE_THRESHOLD ? 'percent' : 'plain';
}

function fmtByFormat(format, v) {
  if (format === 'percent') return fmtRatioPercent(v);
  if (format === 'multiple') return v.toLocaleString('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (format === 'year') return String(v);
  return fmtCoCell(v);
}

// Quy tắc tô màu theo ngưỡng, khớp theo từ khóa tên dòng (không phân biệt hoa/thường).
// colorize(v) nhận giá trị GỐC (dạng phân số, vd 0.15 = 15%), trả về 'good'|'bad'|'warn'|null.
const RATIO_COLOR_RULES = [
  { keyword: 'roe', colorize: v => v >= 0.15 ? 'good' : 'bad' },
  { keyword: 'tăng trưởng ln', colorize: growthColor },
  { keyword: 'tăng trưởng doanh thu', colorize: growthColor },
  { keyword: 'biên lợi nhuận gộp', colorize: v => v >= 0.3 ? 'good' : (v < 0.1 ? 'bad' : 'warn') },
  { keyword: 'biên lợi nhuận ròng', colorize: v => v >= 0.1 ? 'good' : null },
  { keyword: 'd/e', colorize: v => v <= 0.5 ? 'good' : null },
  { keyword: 'tiền và tương đương tiền/tài sản', colorize: v => (v >= 0.02 && v <= 0.3) ? 'good' : 'bad' },
];
function growthColor(v) {
  if (v < 0.1) return 'bad';
  if (v >= 0.15) return 'good';
  return 'warn';
}

function ratioCellColorClass(label, v) {
  if (typeof v !== 'number') return '';
  const l = normLabel(label);
  const rule = RATIO_COLOR_RULES.find(r => l.includes(r.keyword));
  if (!rule) return '';
  const verdict = rule.colorize(v);
  return verdict ? ` ft-${verdict}` : '';
}

function fmtRatioPercent(v) {
  return (v * 100).toLocaleString('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + '%';
}

function coSheetTableHtml(sheet) {
  const rows = sheet?.rows || [];
  if (!rows.length) return '<div class="empty">Sheet không có dữ liệu.</div>';
  const isRatioSheet = sheet.name === RATIO_SHEET_NAME;
  const thead = `<tr>${rows[0].map((h, i) =>
    `<th class="${i === 0 ? 'ft-label' : ''}">${escHtml(h ?? '')}</th>`).join('')}</tr>`;
  const tbody = rows.slice(1).map((row, ri) => {
    const label = row[0];
    const rowFormat = isRatioSheet ? classifyRatioRow(label, row.slice(1)) : 'plain';
    const cells = row.map((v, i) => {
      const inp = sheet.inputs?.[`${ri}:${i}`];
      if (inp) return `<td><input class="fc-ev-inp" type="number" step="any" title="tỷ đồng" data-co-man="${escHtml(inp.key)}" value="${inp.v != null && Number.isFinite(Number(inp.v)) ? Math.round(inp.v / 1e7) / 100 : ''}"> tỷ</td>`;
      if (i === 0) return `<td class="ft-label">${escHtml(v ?? '')}</td>`;
      if (typeof v !== 'number') return `<td>${escHtml(fmtCoCell(v))}</td>`;
      const colorClass = isRatioSheet ? ratioCellColorClass(label, v) : (v < 0 ? ' ft-bad' : '');
      const text = fmtByFormat(rowFormat, v);
      return `<td class="${colorClass}">${text}</td>`;
    }).join('');
    return `<tr>${cells}</tr>`;
  }).join('');
  return `<div class="co-table-scroll"><table class="ftable"><thead>${thead}</thead><tbody>${tbody}</tbody></table></div>`;
}

// Cột năm dự phóng của từng sheet lấy theo đúng số của trang Dự phóng (a = fcAnalyze)
function coSyncSheet(sheet, a) {
  if (!a || !sheet.rows?.length) return sheet;
  const rows = sheet.rows.map(r => r.slice());
  const head = rows[0];
  let col = head.findIndex(h => String(h) === String(a.planYear));
  if (col < 0) col = head.length > 1 && !head[head.length - 1] ? head.length - 1 : head.length;
  head[col] = a.planYear;
  const y = a.yearCol, p = a.annual.find(x => x.y === a.planYear - 1) || {};
  const div = (x, d) => (x != null && d > 0 ? x / d : null);
  const growth = (x, d) => (x != null && d > 0 ? x / d - 1 : null);
  const isIncome = sheet.name === 'income_statement';
  const inputs = {};
  rows.slice(1).forEach((r, i) => {
    const l = normLabel(r[0]).trim();
    let v, key, isRatio = false;
    if (l === 'vốn chủ sở hữu') { v = y.eq; key = 'eq'; }
    else if (l === 'doanh thu thuần') { v = y.rev; key = 'rev'; }
    else if (['lợi nhuận của cổ đông của công ty mẹ', 'lnst cđ công ty mẹ'].includes(l)) { v = y.np; key = 'ttm'; }
    else if (['lãi/(lỗ) thuần sau thuế', 'lnst'].includes(l)) v = y.npt;
    else if (/^(lãi|lợi nhuận)\/\(lỗ\)( ròng)? trước thuế$/.test(l)) v = y.pbt;
    else if (l === 'chi phí thuế thu nhập doanh nghiệp') v = y.pbt != null && y.npt != null ? y.npt - y.pbt : null;
    else if (isIncome && l === 'lợi ích của cổ đông thiểu số') v = y.npt != null && y.np != null ? y.npt - y.np : null;
    else if (l === 'lợi ích cổ đông không kiểm soát') v = y.mi;
    else if (l.startsWith('roe')) { v = y.eq != null && p.eq != null ? div(y.np, (y.eq + p.eq) / 2) : null; isRatio = true; }
    else if (l.startsWith('tăng trưởng ln')) { v = l.includes('lnst') ? growth(y.npt, p.npt) : growth(y.np, p.np); isRatio = true; }
    else if (l.startsWith('tăng trưởng doanh thu')) { v = growth(y.rev, p.rev); isRatio = true; }
    else if (l === 'biên lợi nhuận ròng') { v = div(y.np, y.rev); isRatio = true; }
    if (v != null) r[col] = (!isRatio && Math.abs(v) > 1000) ? Math.round(v) : v;
    else if (r[col] === undefined) r[col] = null;
    if (key && y.mode === 'manual') inputs[`${i}:${col}`] = { key, v };
  });
  return { ...sheet, rows, inputs };
}

// Vẽ phần phân tích + bảng số liệu của 1 mã vào box; onPick(mã) khi bấm chuyển sang mã khác.
async function renderCompanyAnalysis(box, ticker, onPick) {
  await loadCompanyData();
  if (!box.isConnected) return;
  const E = escHtml;
  const ai = companyState.ai?.companies || {};
  const all = Array.from(new Set([...Object.keys(companyState.data), ...Object.keys(ai)])).sort();
  if (!all.length) {
    box.innerHTML = `<div class="table-panel"><p class="mkt-note">Chưa tải được dữ liệu phân tích doanh nghiệp (data/companies.json, data/company_ai.json).</p></div>`;
    return;
  }
  const co = companyState.data[ticker];
  const has = !!(co || ai[ticker]);
  const sheets = (co?.sheets || []).filter((s, i) => i < 3 || s.name === RATIO_SHEET_NAME);
  const chips = all.map(t =>
    `<button type="button" class="chip${t === ticker ? ' active' : ''}" data-co="${E(t)}">${E(t)}</button>`).join('');

  box.innerHTML = `
    <div class="table-panel">
      <div class="table-title"><span>Phân tích doanh nghiệp</span></div>
      <div class="co-pick">${chips}</div>
      ${has ? coRowHtml(ticker) : `<p class="mkt-note">Chưa có phân tích cho mã ${E(ticker)}.</p>`}
    </div>
    ${sheets.length ? `<div class="table-panel">
      <div class="table-title"><span>Bảng số liệu ${E(ticker)}</span><span class="table-hint" id="coSheetHint"></span></div>
      <div class="co-pick">${sheets.map(s => `<button type="button" class="chip" data-sheet="${E(s.name)}">${E(s.name)}</button>`).join('')}</div>
      <div class="co-pick" id="coFcPick"></div>
      <div id="coSheetBox"></div>
    </div>` : ''}`;

  box.querySelectorAll('[data-co]').forEach(b => b.addEventListener('click', () => onPick(b.dataset.co)));

  // Bảng số liệu: nhớ sheet đang xem khi đổi mã; mặc định mở bảng chỉ số tài chính
  let fc = null;   // dữ liệu dự phóng của mã, tải sau
  const drawSheet = () => {
    const sheet = sheets.find(s => s.name === companyState.sheet)
      || sheets.find(s => s.name === RATIO_SHEET_NAME) || sheets[0];
    box.querySelectorAll('[data-sheet]').forEach(b => b.classList.toggle('active', b.dataset.sheet === sheet.name));
    box.querySelector('#coSheetHint').textContent = sheet.rows?.length ? (sheet.rows.length - 1) + ' dòng · cuộn để xem thêm' : '';
    let a = null;
    if (fc) {
      const yr = fcPlanYear(fc.doc), ov = fcLoadOv(ticker, yr);
      a = fcAnalyze(fc.doc, fc.liveForecast, fc.liveShares, ov, fc.ai);
      const cells = a.yearCol.cells.ttm;
      const pick = box.querySelector('#coFcPick');
      const save = () => { fcSaveOv(ticker, ov, yr); drawSheet(); };
      if (pick) {
        pick.innerHTML = `<span class="table-hint">Cột ${a.planYear} tính theo:</span>` + [['geo', 'Theo đà'], ['plan', 'Kế hoạch'], ['ai', 'AI'], ['manual', 'Nhập tay']]
          .map(([m, l]) => `<button type="button" class="chip${cells.mode === m ? ' active' : ''}" data-co-mode="${m}"${(m === 'ai' || m === 'plan') && cells.opts[m] == null ? ' disabled title="Chưa có dữ liệu"' : ''}>${l}</button>`).join('');
        pick.querySelectorAll('[data-co-mode]').forEach(b => b.addEventListener('click', () => { ov.mode = b.dataset.coMode; save(); }));
      }
      box.querySelector('#coSheetBox').innerHTML = coSheetTableHtml(coSyncSheet(sheet, a));
      box.querySelectorAll('[data-co-man]').forEach(el => el.addEventListener('change', () => { fcSetManual(ov, 4, el.dataset.coMan, el.value); save(); }));
      return;
    }
    box.querySelector('#coSheetBox').innerHTML = coSheetTableHtml(sheet);
  };
  if (sheets.length) {
    box.querySelectorAll('[data-sheet]').forEach(b => b.addEventListener('click', () => { companyState.sheet = b.dataset.sheet; drawSheet(); }));
    drawSheet();
    (async () => {
      const doc = await mktLoadDoc(ticker);
      if (!doc) return;
      fc = { doc, ...(await fcLoadInputs(ticker, doc)) };
      if (box.isConnected) drawSheet();
    })().catch(e => console.warn('Không đồng bộ được dự phóng', e));
  }

  const row = box.querySelector('.co-row');
  const tg = row?.querySelector('.co-toggle');
  if (!tg) return;
  const toggle = () => {
    const on = row.classList.toggle('open');
    tg.textContent = on ? 'Thu gọn ▴' : 'Xem chi tiết ▾';
  };
  tg.addEventListener('click', e => { e.stopPropagation(); toggle(); });
  // Bấm vào bất kỳ chỗ nào trên phần tóm tắt cũng mở/đóng (trừ nút/liên kết)
  row.querySelector('.co-row-main').addEventListener('click', e => {
    if (e.target.closest('button, a')) return;
    toggle();
  });
}
