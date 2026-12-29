// ── TAB 02 · TIN TỨC ────────────────────────────────────────────────────────
// Dữ liệu nạp từ data/news_feed.json do workflow riêng "Update News" tạo (crawl/news_pipeline.py,
// chạy ngay sau workflow danh mục, khi DNSE đẩy dữ liệu). Mỗi tin đã được AI chấm 1-5 sao theo mức tác động tới danh mục.
const newsState = { loaded: false, fetchedAt: 0, data: null, section: 'all', ticker: null };
try {
  const f = JSON.parse(localStorage.getItem('ptv1.newsFilter') || 'null');
  if (f && typeof f.section === 'string') { newsState.section = f.section; newsState.ticker = f.ticker || null; }
} catch (e) { /* bỏ qua */ }
const NEWS_REFETCH_MS = 10 * 60 * 1000;   // mở lại tab trong vòng 10 phút thì dùng bản đã tải
const NEWS_STALE_HOURS = 36;              // chạy theo lần DNSE đẩy dữ liệu (~1 lần/ngày); quá 36 giờ là bất thường

const NW_TZ = 'Asia/Ho_Chi_Minh';
const nwFmtHM  = new Intl.DateTimeFormat('en-GB', { timeZone: NW_TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const nwFmtDay = new Intl.DateTimeFormat('en-CA', { timeZone: NW_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }); // 2026-12-09

function nwEsc(v) {
  return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}
function nwUrl(u) { return /^https?:\/\//i.test(u || '') ? nwEsc(u) : '#'; }   // chỉ cho phép link http(s)
function nwDate(iso) { const d = new Date(iso); return isNaN(d) ? null : d; }
function nwDayLabel(d) {
  const k = nwFmtDay.format(d);
  if (k === nwFmtDay.format(new Date())) return 'Hôm nay';
  if (k === nwFmtDay.format(new Date(Date.now() - 86400000))) return 'Hôm qua';
  const [, m, dd] = k.split('-');
  return `${dd}/${m}`;
}
function nwAgo(d) {
  const mins = Math.max(0, Math.round((Date.now() - d.getTime()) / 60000));
  if (mins < 1) return 'vừa xong';
  if (mins < 60) return `${mins} phút trước`;
  if (mins < 1440) return `${Math.floor(mins / 60)} giờ trước`;
  return `${Math.floor(mins / 1440)} ngày trước`;
}
function nwStars(n) {
  const k = Math.max(0, Math.min(5, Math.round(+n || 0)));
  return `<span class="nw-stars" role="img" aria-label="Mức quan trọng ${k} trên 5" title="Mức quan trọng ${k}/5">${'★'.repeat(k)}<i>${'★'.repeat(5 - k)}</i></span>`;
}
const NW_LEVEL = { 5: 'Rất quan trọng', 4: 'Quan trọng', 3: 'Đáng chú ý', 2: 'Tham khảo' };

function nwTickers(r) {
  return (r.tickers || []).slice(0, 4).map(t =>
    `<button type="button" class="nw-tk${newsState.ticker === t ? ' on' : ''}" data-tk="${nwEsc(t)}" title="Chỉ xem tin về ${nwEsc(t)}">${nwEsc(t)}</button>`).join('');
}
function nwMeta(r, d) {
  const multi = (r.n_sources || 1) > 1 ? `<span class="nw-multi" title="Nhiều nguồn cùng đưa tin này">${r.n_sources} nguồn</span>` : '';
  return `<span class="nw-src">${nwEsc(r.source)}</span>${d ? `<span class="nw-ago">${nwAgo(d)}</span>` : ''}${nwTickers(r)}${multi}`;
}
function nwRow(r, secTitle) {
  const d = nwDate(r.time);
  return `
    <article class="nw-item">
      <div class="nw-when">${d ? `<b>${nwFmtHM.format(d)}</b>${nwDayLabel(d)}` : ''}</div>
      <div class="nw-main">
        <a class="nw-title" href="${nwUrl(r.url)}" target="_blank" rel="noopener noreferrer">${nwEsc(r.title)}</a>
        ${r.ctx ? `<p class="nw-ctx">${nwEsc(r.ctx)}</p>` : ''}
        <div class="nw-meta">${secTitle ? `<span class="nw-sectag">${nwEsc(secTitle)}</span>` : ''}${nwMeta(r, d)}${nwStars(r.stars)}</div>
      </div>
    </article>`;
}
function nwPanel(title, items, secOf) {
  return `
    <section class="table-panel nw-sec">
      <div class="table-title"><span>${nwEsc(title)}</span><span class="table-hint">${items.length} tin</span></div>
      <div class="nw-list">${items.map(r => nwRow(r, secOf ? secOf(r) : '')).join('')}</div>
    </section>`;
}

// Dòng "cập nhật" dưới tiêu đề: mỗi tab ghi theo đúng nguồn dữ liệu đang xem
function setUpdatedLabel(page = document.querySelector('#pageTabs button.active')?.dataset.page) {
  const el = document.getElementById('updated');
  if (el) el.textContent = updatedText(page);
}

// Chuỗi chỉ có ngày -> dd/mm/yyyy; có giờ -> "HH:mm ngày dd/mm/yyyy" theo giờ Việt Nam
function updatedWhen(v) {
  if (!v) return '';
  if (/^\d{4}-\d\d-\d\d$/.test(v)) return 'ngày ' + v.split('-').reverse().join('/');
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return '';
  const tz = { timeZone: 'Asia/Ho_Chi_Minh' };
  return `${d.toLocaleTimeString('vi-VN', { ...tz, hour: '2-digit', minute: '2-digit' })} ngày ${d.toLocaleDateString('vi-VN', { ...tz, day: '2-digit', month: '2-digit', year: 'numeric' })}`;
}

function updatedText(page) {
  const label = (name, v) => updatedWhen(v) ? `${name} ${updatedWhen(v)}` : '';
  if (page === 'news') {
    const d = newsState.loaded ? nwDate(newsState.data.generated_at) : null;
    return d ? `Bản tin lúc ${nwFmtHM.format(d)}, ${nwDayLabel(d).toLowerCase()}` : '';
  }
  if (page === 'watchlist') return '';
  if (page !== 'market') return PORTFOLIO_UPDATED_TEXT;
  if (!mktState.loaded) return '';

  const latest = (...xs) => xs.filter(Boolean).sort((a, b) => Date.parse(a) - Date.parse(b)).pop();
  if (mktState.subTab === 'macro') return label('Số liệu vĩ mô cập nhật lúc', latest(mktState.wichart?.updated_at, mktState.fred?.updated_at));
  if (mktState.subTab === 'baskets') return label('Thành phần chỉ số cập nhật lúc', mktState.baskets?.updated_at);
  const t = mktState.ticker;
  const join = (...xs) => xs.filter(Boolean).join(' · ');
  if (mktState.stockView === 'overview') return join(
    label(`Hồ sơ ${t} tải lúc`, mktState.detailCache[t]?.at),
    label('BCTC doanh nghiệp đổi lần cuối lúc', companyState.updatedAt));
  const doc = mktState.stockCache[t]?.doc || mktState.docCache?.[t];
  if (mktState.stockView === 'chart') return join(
    label(`Giá ${t} tải lúc`, mktState.stockCache[t]?.at),
    label('file định giá có giá đến', doc?.px?.d?.slice(-1)[0]));
  if (mktState.stockView !== 'forecast') return '';
  return label(`Dữ liệu ${t} cập nhật`, doc?.updated);
}

async function ensureNewsData() {
  const wrap = document.getElementById('page-news');
  if (newsState.loaded && Date.now() - newsState.fetchedAt < NEWS_REFETCH_MS) { renderNews(); return; }
  if (!newsState.loaded) wrap.innerHTML = `<div class="empty">Đang tải tin tức…</div>`;
  try {
    const res = await fetch('data/news_feed.json?_=' + Date.now());
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const json = await res.json();
    if (!json || !Array.isArray(json.sections)) throw new Error('Sai định dạng');
    newsState.data = json; newsState.loaded = true; newsState.fetchedAt = Date.now();
    renderNews();
  } catch (e) {
    if (newsState.loaded) { renderNews(); return; }   // lỗi mạng khi làm mới: vẫn hiện bản đã có
    wrap.innerHTML = `
      <div class="empty">
        Chưa có bản tin.<br><br>
        Chạy workflow <b>Update News</b> (tab <b>Actions</b> → <b>Update News</b> → <b>Run workflow</b>)
        để tạo file <code>data/news_feed.json</code>.
      </div>`;
  }
  if (document.getElementById('page-news').classList.contains('active')) setUpdatedLabel('news');
}

function renderNews() {
  const wrap = document.getElementById('page-news');
  const d = newsState.data;
  if (!d) return;
  const gen = nwDate(d.generated_at);
  const ageH = gen ? (Date.now() - gen.getTime()) / 3600000 : null;
  const take = (d.takeaways || []).filter(Boolean);
  const notes = [];
  if (d.stats && d.stats.ai === false) {
    notes.push('Lượt cập nhật này chưa có phần tóm tắt của AI (hết hạn mức hoặc lỗi kết nối). Mức quan trọng đang là ước lượng và sẽ được tính lại ở lần cập nhật sau.');
  }
  if (ageH !== null && ageH > NEWS_STALE_HOURS) {
    notes.push(`Bản tin được tạo cách đây ${Math.round(ageH)} giờ nên có thể chưa mới nhất. Kiểm tra workflow Update News trong tab Actions của repo.`);
  }

  wrap.innerHTML = `
    ${take.length ? `
    <section class="nw-brief">
      <div class="nw-brief-head"><h2>Điều cần chú ý hôm nay</h2><span>Từ tin trong 24 giờ qua${gen ? `, tính đến ${nwFmtHM.format(gen)} ${nwDayLabel(gen).toLowerCase()}` : ''}</span></div>
      <ul class="nw-take">${take.map(t => `<li>${nwEsc(t)}</li>`).join('')}</ul>
    </section>` : ''}
    ${notes.map(n => `<div class="nw-note" role="status">${nwEsc(n)}</div>`).join('')}
    <div class="nw-filters" id="nwFilters"></div>
    <div id="nwBody"></div>
    <p class="nw-foot">
      Mức quan trọng (1 đến 5 sao) và câu bối cảnh do AI tạo từ tiêu đề, chỉ để tham khảo, không phải khuyến nghị đầu tư.
    </p>`;

  if (!wrap.dataset.wired) {          // gắn sự kiện 1 lần (ủy quyền cho cả vùng trang)
    wrap.dataset.wired = '1';
    wrap.addEventListener('click', e => {
      const sec = e.target.closest('[data-sec]');
      const tk = e.target.closest('[data-tk]');
      const reset = e.target.closest('[data-reset]');
      if (sec && !sec.disabled) newsState.section = sec.dataset.sec;
      else if (tk) newsState.ticker = (newsState.ticker === tk.dataset.tk) ? null : tk.dataset.tk;
      else if (reset) { newsState.section = 'all'; newsState.ticker = null; }
      else return;
      savePref('ptv1.newsFilter', { section: newsState.section, ticker: newsState.ticker });
      renderNewsFilters(); renderNewsBody();
    });
  }
  renderNewsFilters();
  renderNewsBody();
}

const nwByTime = (a, b) => (nwDate(b.time)?.getTime() || 0) - (nwDate(a.time)?.getTime() || 0);   // mới nhất trước
// Xếp theo mức quan trọng: nhiều sao trước; cùng số sao thì tin mới hơn trước
const nwByRank = (a, b) => (+b.stars || 0) - (+a.stars || 0) || nwByTime(a, b);
function nwHasTicker(r) { return !newsState.ticker || (r.tickers || []).includes(newsState.ticker); }

function renderNewsFilters() {
  const d = newsState.data;
  const box = document.getElementById('nwFilters');
  if (!d || !box) return;
  // đếm theo mục (nổi bật + trong mục), áp dụng luôn bộ lọc mã đang chọn
  const hl = d.highlights || [];
  const counts = {};
  d.sections.forEach(s => { counts[s.key] = (s.items || []).filter(nwHasTicker).length + hl.filter(r => r.section === s.key && nwHasTicker(r)).length; });
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  // danh sách mã xuất hiện trong bản tin (nhiều tin nhất trước)
  const tkCount = {};
  [...hl, ...d.sections.flatMap(s => s.items || [])].forEach(r => (r.tickers || []).forEach(t => { tkCount[t] = (tkCount[t] || 0) + 1; }));
  const tickers = Object.keys(tkCount).sort((a, b) => tkCount[b] - tkCount[a] || a.localeCompare(b));
  if (newsState.ticker && !tkCount[newsState.ticker]) newsState.ticker = null;
  if (newsState.section !== 'all' && !(newsState.section in counts)) newsState.section = 'all';

  const chip = (key, label, n) => {
    const on = newsState.section === key;
    return `<button type="button" class="nw-chip${on ? ' on' : ''}" data-sec="${nwEsc(key)}" aria-pressed="${on}"${!on && n === 0 ? ' disabled' : ''}>${nwEsc(label)} <b>${n}</b></button>`;
  };
  box.innerHTML = `
    <div class="nw-row">${chip('all', 'Tất cả', total)}${d.sections.map(s => chip(s.key, s.title, counts[s.key])).join('')}</div>
    ${tickers.length ? `<div class="nw-row"><span class="nw-rowlbl">Mã</span>${tickers.map(t => {
      const on = newsState.ticker === t;
      return `<button type="button" class="nw-chip tk${on ? ' on' : ''}" data-tk="${nwEsc(t)}" aria-pressed="${on}">${nwEsc(t)}</button>`;
    }).join('')}</div>` : ''}`;
}

function renderNewsBody() {
  const d = newsState.data;
  const body = document.getElementById('nwBody');
  if (!d || !body) return;
  const hl = (d.highlights || []).filter(nwHasTicker).sort(nwByRank);
  const titleOf = key => (d.sections.find(s => s.key === key) || {}).title || '';
  let html = '';

  if (newsState.section === 'all') {
    // Mỗi tin 1 hàng; các khối xếp từ trên xuống: Tin nổi bật, rồi từng mục
    const blocks = [];
    if (hl.length) blocks.push(nwPanel('Tin nổi bật', hl, r => titleOf(r.section)));
    d.sections.forEach(s => {
      const items = (s.items || []).filter(nwHasTicker).sort(nwByRank);
      if (items.length) blocks.push(nwPanel(s.title, items));
    });
    if (blocks.length) html += `<div class="nw-secs">${blocks.join('')}</div>`;
  } else {
    // đang lọc 1 mục: gộp tin nổi bật thuộc mục đó vào cùng danh sách, nhiều sao trước (cùng sao thì mới nhất trước)
    const sec = d.sections.find(s => s.key === newsState.section);
    const items = [...(d.highlights || []).filter(r => r.section === newsState.section), ...((sec && sec.items) || [])]
      .filter(nwHasTicker)
      .sort(nwByRank);
    if (items.length) html += `<div class="nw-secs">${nwPanel(sec ? sec.title : '', items)}</div>`;
  }

  body.innerHTML = html || `
    <div class="empty">
      Không có tin nào khớp bộ lọc hiện tại.<br><br>
      <button type="button" class="chip" data-reset="1">Bỏ lọc</button>
    </div>`;
}

