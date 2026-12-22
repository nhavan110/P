// ── ĐIỀU HƯỚNG TRANG (Danh mục / Thị trường / Tin tức / Số liệu / Phân tích) ──
function initPageTabs() {
  const tabs = document.getElementById('pageTabs');
  if (!tabs || tabs.dataset.wired) return; // chỉ gắn sự kiện 1 lần
  tabs.dataset.wired = '1';

  function showPage(name) {
    tabs.querySelectorAll('button').forEach(b => b.classList.toggle('active', b.dataset.page === name));
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    const el = document.getElementById('page-' + name);
    if (el) el.classList.add('active');
    const ttl = document.getElementById('pageTitle');
    if (ttl) ttl.textContent = ({ overview: 'Danh mục đầu tư', news: 'Tin tức đầu tư', table: 'Số liệu chi tiết', company: 'Phân tích doanh nghiệp', market: 'Thị trường' })[name] || '';
    if (typeof mktSyncChartFs === 'function') mktSyncChartFs();
    setUpdatedLabel(name);
    savePref(PREFS_KEY_PAGE, name);   // nhớ tab đang xem để lần sau mở lại đúng tab này
    // Biểu đồ dùng canvas: cần resize lại khi panel vừa được hiện ra
    if (name === 'overview' || name === 'market') window.dispatchEvent(new Event('resize'));
    if (name === 'company') ensureCompanyData();
    if (name === 'news') ensureNewsData();
    if (name === 'market') ensureMarketData();
    window.scrollTo(0, 0);
  }

  const validPages = ['overview', 'news', 'table', 'company', 'market'];

  tabs.addEventListener('click', e => {
    const btn = e.target.closest('button');
    if (!btn) return;
    const name = btn.dataset.page;
    savePref(PREFS_KEY_PAGE, name);   // lưu ngay, không chờ hashchange (phòng đóng trang rất nhanh sau khi bấm)
    if (location.hash !== '#' + name) location.hash = name;
    else showPage(name);
  });

  window.addEventListener('hashchange', () => {
    const name = location.hash.replace('#', '') || 'overview';
    showPage(validPages.includes(name) ? name : 'overview');
  });

  // Chọn trang lúc tải: link có hash (#news, #table, #company…) thì mở đúng trang đó;
  // không có thì mở lại tab đã xem lần gần nhất (localStorage); chưa có gì thì Tổng quan.
  const fromHash = location.hash.replace('#', '');
  let initial = validPages.includes(fromHash) ? fromHash : null;
  if (!initial) {
    const saved = loadPref(PREFS_KEY_PAGE);
    initial = validPages.includes(saved) ? saved : 'overview';
    if (initial !== 'overview') history.replaceState(null, '', '#' + initial);   // để URL phản ánh đúng tab (không kích hoạt hashchange)
  }
  showPage(initial);
}

prefsBootstrap().finally(loadData);

