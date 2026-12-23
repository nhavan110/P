// ── TAB 03 · PHÂN TÍCH DOANH NGHIỆP ─────────────────────────────────────────
// Dữ liệu nạp từ data/companies.json (do fetch_company_financials.py tạo qua
// GitHub Actions, đọc trực tiếp các file .xlsx trong folder "đc/" trên Google
// Drive). Luồng: chọn doanh nghiệp → chọn sheet → hiện bảng.
const companyState = { loaded: false, data: null, ai: null, ticker: null, sheet: null };

async function ensureCompanyData() {
  if (companyState.loaded) return;
  const wrap = document.getElementById('page-company');
  wrap.innerHTML = `<div class="empty">Đang tải dữ liệu…</div>`;
  try {
    const res = await fetch('data/companies.json?_=' + Date.now());
    if (!res.ok) throw new Error('not found');
    const json = await res.json();
    companyState.data = json.companies || {};
    companyState.updatedAt = json.generated_at;
    // Phân tích doanh nghiệp (data/company_ai.json, tự tổng hợp rồi commit tay) — không bắt buộc, thiếu thì thẻ chỉ hiện chỉ số.
    try {
      const r2 = await fetch('data/company_ai.json?_=' + Date.now());
      companyState.ai = r2.ok ? await r2.json() : null;
    } catch (e) { companyState.ai = null; }
    companyState.loaded = true;
    renderCompanyRoot();
    setUpdatedLabel();
  } catch (e) {
    wrap.innerHTML = `
      <div class="empty">
        Chưa có dữ liệu doanh nghiệp.<br><br>
        Cấu hình secret <code>GOOGLE_DRIVE_COMPANIES_FOLDER_ID</code> trỏ tới folder
        <code>đc/</code> trên Google Drive rồi chạy lại workflow
        (tab <b>Actions</b> → <b>Update Portfolio</b> → <b>Run workflow</b>)
        để tạo file <code>data/companies.json</code>.
      </div>`;
  }
}

function coCrumbHtml() {
  const parts = [`<button type="button" data-crumb="root">Phân tích</button>`];
  if (companyState.ticker) {
    parts.push(`<span class="sep">/</span>`);
    parts.push(companyState.sheet
      ? `<button type="button" data-crumb="company">${companyState.ticker}</button>`
      : `<span>${companyState.ticker}</span>`);
  }
  if (companyState.sheet) {
    parts.push(`<span class="sep">/</span><span>${companyState.sheet}</span>`);
  }
  return `<div class="co-crumb">${parts.join('')}</div>`;
}

function wireCoCrumb(wrap) {
  wrap.querySelectorAll('.co-crumb [data-crumb]').forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.dataset.crumb === 'root') { companyState.ticker = null; companyState.sheet = null; renderCompanyRoot(); }
      else if (btn.dataset.crumb === 'company') { companyState.sheet = null; renderCompanySheetList(); }
    });
  });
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
  const sheet = (co.sheets || []).find(s => s.name === RATIO_SHEET_NAME);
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
        items.push({ label: m.label, text: fmtRatioPercent(v), cls: ratioCellColorClass(row[0], v).trim() });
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

  const foot = [ai.updated_at ? 'Cập nhật ' + String(ai.updated_at).replace('T', ' ') : '', ai.model ? E(ai.model) : ''].filter(Boolean).join(' · ');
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
          <button type="button" class="co-open">Xem bảng số liệu →</button>
        </div>
        <div>${middle}</div>
      </div>
      ${detail}
    </article>`;
}

function renderCompanyRoot() {
  const wrap = document.getElementById('page-company');
  const tickers = Object.keys(companyState.data).sort();
  if (!tickers.length) {
    wrap.innerHTML = `<div class="empty">Chưa có doanh nghiệp nào trong data/companies.json.</div>`;
    return;
  }
  wrap.innerHTML = `
    <div class="table-panel">
      <div class="table-title"><span>Doanh nghiệp theo dõi</span></div>
      <div class="co-rows">${tickers.map(coRowHtml).join('')}</div>
    </div>`;
  wrap.querySelectorAll('.co-row').forEach(row => {
    row.querySelector('.co-open').addEventListener('click', e => {
      e.stopPropagation();
      companyState.ticker = row.dataset.ticker;
      companyState.sheet = null;
      renderCompanySheetList();
    });
    const tg = row.querySelector('.co-toggle');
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
  });
}

function renderCompanySheetList() {
  const wrap = document.getElementById('page-company');
  const co = companyState.data[companyState.ticker];
  const sheets = (co?.sheets || []).filter((s, i) => i < 3 || s.name === RATIO_SHEET_NAME);
  wrap.innerHTML = `
    ${coCrumbHtml()}
    <div class="table-panel">
      <div class="table-title">
        <span>${companyState.ticker}${co?.file_name ? ' · ' + co.file_name : ''}</span>
      </div>
      <div class="chip-grid">
        ${sheets.map(s => `<button type="button" class="chip sheet-chip" data-sheet="${s.name}">${s.name}</button>`).join('')}
      </div>
    </div>`;
  wireCoCrumb(wrap);
  wrap.querySelectorAll('[data-sheet]').forEach(btn => {
    btn.addEventListener('click', () => {
      companyState.sheet = btn.dataset.sheet;
      renderCompanySheetTable();
    });
  });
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

// Các dòng luôn hiển thị SỐ (không phải %) dù nằm trong sheet tỷ số.
const PLAIN_NUMBER_KEYWORDS = ['DPO', 'DSO', 'DIO', 'vòng quay tiền mặt', 'số ngày'];

// Ngưỡng nhận diện "dòng tỷ số" theo độ lớn giá trị: nếu giá trị tuyệt đối
// lớn nhất trong dòng < RATIO_MAGNITUDE_THRESHOLD → coi là tỷ số (hiển thị %);
// ngược lại (số dư tuyệt đối như EBIT, FCF, Capex... hoặc số vòng/ngày lớn)
// → hiển thị số thường. Cách này tự động đúng cho hầu hết dòng mà không cần
// liệt kê tên từng dòng, và không bị ảnh hưởng khi đổi thứ tự/tên hàng.
const RATIO_MAGNITUDE_THRESHOLD = 8;

function normLabel(label) {
  return String(label ?? '').toLowerCase();
}

function rowHasKeyword(label, keywords) {
  const l = normLabel(label);
  return keywords.some(k => l.includes(k.toLowerCase()));
}

// Trả về 'percent' hoặc 'plain' cho cả dòng (áp dụng đồng nhất cho mọi cột).
function classifyRatioRow(label, values) {
  if (rowHasKeyword(label, PLAIN_NUMBER_KEYWORDS)) return 'plain';
  const nums = values.filter(v => typeof v === 'number');
  if (!nums.length) return 'plain';
  const maxAbs = Math.max(...nums.map(v => Math.abs(v)));
  return maxAbs < RATIO_MAGNITUDE_THRESHOLD ? 'percent' : 'plain';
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

function renderCompanySheetTable() {
  const wrap = document.getElementById('page-company');
  const co = companyState.data[companyState.ticker];
  const sheet = (co?.sheets || []).find(s => s.name === companyState.sheet);
  const rows = sheet?.rows || [];
  const isRatioSheet = companyState.sheet === RATIO_SHEET_NAME;

  let tableHtml = '<div class="empty">Sheet không có dữ liệu.</div>';
  if (rows.length) {
    const header = rows[0];
    const body = rows.slice(1);
    const thead = `<tr>${header.map((h, i) =>
      `<th class="${i === 0 ? 'ft-label' : ''}">${h ?? ''}</th>`).join('')}</tr>`;
    const tbody = body.map(row => {
      const label = row[0];
      const rowFormat = isRatioSheet ? classifyRatioRow(label, row.slice(1)) : 'plain';
      const cells = row.map((v, i) => {
        if (i === 0) return `<td class="ft-label">${v ?? ''}</td>`;
        if (typeof v !== 'number') return `<td>${fmtCoCell(v)}</td>`;
        const colorClass = isRatioSheet ? ratioCellColorClass(label, v) : (v < 0 ? ' ft-bad' : '');
        const text = rowFormat === 'percent' ? fmtRatioPercent(v) : fmtCoCell(v);
        return `<td class="${colorClass}">${text}</td>`;
      }).join('');
      return `<tr>${cells}</tr>`;
    }).join('');
    tableHtml = `<div class="co-table-scroll"><table class="ftable"><thead>${thead}</thead><tbody>${tbody}</tbody></table></div>`;
  }

  wrap.innerHTML = `
    ${coCrumbHtml()}
    <div class="table-panel">
      <div class="table-title">
        <span>${companyState.ticker} · ${companyState.sheet}</span>
        <span class="table-hint">${rows.length ? (rows.length - 1) + ' dòng · cuộn để xem thêm' : ''}</span>
      </div>
      ${tableHtml}
    </div>`;
  wireCoCrumb(wrap);
}

