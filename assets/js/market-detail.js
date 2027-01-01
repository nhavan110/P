// ── Hồ sơ 1 mã ──
async function renderMktDetail(content, t) {
  const base = mktWorkerBase();
  content.innerHTML = `<div class="empty">Đang tải hồ sơ ${mktEsc(t)}…</div>`;
  let data = mktState.detailCache[t];
  if (!data) {
    try {
      const results = await Promise.allSettled([
        mktFetchJson(`${base}/api/vnd/profile?code=${t}`),
        mktFetchJson(`${base}/api/vnd/personnel?code=${t}`),
        mktFetchJson(`${base}/api/vnd/forecast?code=${t}`),
        mktFetchJson(`${base}/api/vci/details?ticker=${t}`),
        mktFetchJson(`${base}/api/vci/shareholder?ticker=${t}`),
        mktFetchJson(`${base}/api/vci/relationship?ticker=${t}`),
      ]);
      const val = i => results[i].status === 'fulfilled' ? results[i].value : null;
      if (results.every(r => r.status === 'rejected')) {
        throw results[0].reason || new Error('Tất cả nguồn dữ liệu đều lỗi');
      }
      data = { profile: val(0), personnel: val(1), forecast: val(2), details: val(3), shareholder: val(4), relationship: val(5), at: Date.now() };
      mktState.detailCache[t] = data;
    } catch (e) {
      content.innerHTML = `<div class="empty">Chưa tải được dữ liệu mã <b>${mktEsc(t)}</b>. Kiểm tra kết nối mạng rồi bấm “Xem” để thử lại.<br><small>Chi tiết lỗi: ${mktEsc(e.message)}</small></div>`;
      return;
    }
  }
  if (mktState.subTab !== 'stock' || mktState.stockView !== 'overview' || mktState.ticker !== t) return;
  setUpdatedLabel();

  const vci = data.details?.data || {};
  const vnd = (data.profile?.data && data.profile.data[0]) || {};
  const pers = Array.isArray(data.personnel?.data) ? data.personnel.data : [];
  const fcast = Array.isArray(data.forecast?.data) ? data.forecast.data : [];
  const shs = Array.isArray(data.shareholder?.data) ? data.shareholder.data : [];
  const rel = data.relationship?.data || {};
  const affs = Array.isArray(rel.affiliates) ? rel.affiliates : [];
  const subs = Array.isArray(rel.subsidiaries) ? rel.subsidiaries : [];
  const relRows = [...subs.map(x => ({ ...x, _kind: 'Công ty con' })), ...affs.map(x => ({ ...x, _kind: 'Liên kết' }))];

  const descVi = mktPlainText(vci.profile || vnd.vnSummary) || 'Chưa có mô tả tiếng Việt.';
  const descEn = mktPlainText(vci.enProfile || vnd.enSummary) || 'No English description available.';
  const rawWeb = String(vnd.website || '').trim();
  const safeWeb = rawWeb && !/^[a-z][a-z0-9+.-]*:/i.test(rawWeb)
    ? 'https://' + rawWeb
    : (/^https?:\/\//i.test(rawWeb) ? rawWeb : '');

  const ratioPct = v => v == null ? '—' : mktFmtPct(v * 100);   // thiếu số thì không hiện 0%

  content.innerHTML = `
    <div class="mkt-grid">
      <div class="table-panel">
        <div class="table-title">
          <span>${mktEsc(t)} — ${mktEsc(vci.viOrganName || vnd.vnName || t)}</span>
          <span class="table-hint">${mktEsc(vci.comGroupCode || vnd.floor || '')} · ${mktEsc(vci.sectorVn || vnd.industryName || '')}</span>
        </div>
        <div class="mkt-kv">
          <div class="stat"><div class="lbl">Giá hiện tại</div><div class="val">${mktFmtNum(vci.currentPrice)}</div></div>
          <div class="stat"><div class="lbl">Vốn hoá (tỷ)</div><div class="val">${vci.marketCap ? mktFmtNum(vci.marketCap / 1e9, 0) : '—'}</div></div>
          <div class="stat"><div class="lbl">Cao / Thấp 1Y</div><div class="val">${mktFmtNum(vci.highestPrice1Year)} / ${mktFmtNum(vci.lowestPrice1Year)}</div></div>
          <div class="stat"><div class="lbl">Sở hữu Nhà nước</div><div class="val">${ratioPct(vci.statePercentage)}</div></div>
          <div class="stat"><div class="lbl">Sở hữu Nước ngoài</div><div class="val">${ratioPct(vci.foreignerPercentage)}</div></div>
          <div class="stat"><div class="lbl">Room ngoại tối đa</div><div class="val">${ratioPct(vci.maximumForeignPercentage)}</div></div>
          <div class="stat"><div class="lbl">Free-float</div><div class="val">${ratioPct(vci.freeFloatPercentage)}</div></div>
          <div class="stat"><div class="lbl">Số CP phát hành</div><div class="val">${mktFmtNum(vci.issueShare)}</div></div>
        </div>
        <div class="mkt-note" style="margin-top:12px;">
          ${safeWeb ? `Website: <a href="${mktEsc(safeWeb)}" target="_blank" rel="noopener" style="color:var(--primary-ink);">${mktEsc(vnd.website)}</a> · ` : ''}
          ${vnd.phone ? `ĐT: ${mktEsc(vnd.phone)} · ` : ''}
          ${vnd.address ? `Địa chỉ: ${mktEsc(vnd.address)}` : ''}
        </div>
      </div>

      <div class="table-panel">
        <div class="table-title">
          <span>Mô tả hoạt động</span>
          <div style="display:flex; gap:6px;">
            <button type="button" class="mkt-subtab${mktState.detailLang === 'vi' ? ' active' : ''}" data-dlang="vi">VI</button>
            <button type="button" class="mkt-subtab${mktState.detailLang === 'en' ? ' active' : ''}" data-dlang="en">EN</button>
          </div>
        </div>
        <div id="dtDescBox" style="font-size:13.5px; line-height:1.7; color:var(--text); white-space:pre-line;">${mktEsc(mktState.detailLang === 'vi' ? descVi : descEn)}</div>
      </div>

      <div class="table-panel">
        <div class="table-title">Kế hoạch kinh doanh năm (ĐHCĐ)</div>
        ${fcast.length ? `<div class="table-scroll" style="max-height:280px;"><table class="mkt-table">
          <thead><tr><th>Năm</th><th>DT Kế hoạch (tỷ)</th><th>DT Thực hiện (tỷ)</th><th>% HT DT</th><th>LNST KH (tỷ)</th><th>LNST TH (tỷ)</th><th>% HT LN</th></tr></thead>
          <tbody>${fcast.slice().reverse().map(f => `<tr>
            <td>${mktEsc(f.fiscalYear)}</td>
            <td>${f.netRevenueEst ? mktFmtNum(f.netRevenueEst / 1e9, 0) : '—'}</td>
            <td>${f.netRevenueVal ? mktFmtNum(f.netRevenueVal / 1e9, 0) : '—'}</td>
            <td>${f.netRevenueRate != null ? mktFmtPct(f.netRevenueRate, 1) : '—'}</td>
            <td>${f.profitAftTaxEst ? mktFmtNum(f.profitAftTaxEst / 1e9, 0) : '—'}</td>
            <td>${f.profitAftTaxVal ? mktFmtNum(f.profitAftTaxVal / 1e9, 0) : '—'}</td>
            <td>${f.profitAftTaxRate != null ? mktFmtPct(f.profitAftTaxRate, 1) : '—'}</td>
          </tr>`).join('')}</tbody></table></div>` : '<p class="mkt-note">Chưa có dữ liệu kế hoạch kinh doanh.</p>'}
      </div>

      <div class="mkt-grid two">
        <div class="table-panel">
          <div class="table-title">Cổ đông lớn (${shs.length})</div>
          ${shs.length ? `<div class="table-scroll" style="max-height:300px;"><table class="mkt-table">
            <thead><tr><th>Cổ đông</th><th>Số lượng</th><th>Tỷ lệ</th></tr></thead>
            <tbody>${shs.slice(0, 30).map(s => `<tr>
              <td>${mktEsc(s.ownerName || s.ownerNameEn || '—')}</td>
              <td>${mktFmtNum(s.quantity)}</td>
              <td>${s.percentage != null ? mktFmtPct(Number(s.percentage) * 100) : '—'}</td>
            </tr>`).join('')}</tbody></table></div>` : '<p class="mkt-note">Không có dữ liệu cổ đông.</p>'}
        </div>

        <div class="table-panel">
          <div class="table-title">Lãnh đạo (${pers.length})</div>
          ${pers.length ? `<div class="table-scroll" style="max-height:300px;"><table class="mkt-table">
            <thead><tr><th>Họ tên</th><th>Chức vụ</th><th>Ngày bổ nhiệm</th></tr></thead>
            <tbody>${pers.slice(0, 40).map(p => `<tr>
              <td>${mktEsc(p.name || '—')}</td>
              <td style="text-align:left;">${mktEsc(p.position || '—')}</td>
              <td>${mktEsc(p.effectiveDate || '—')}</td>
            </tr>`).join('')}</tbody></table></div>` : '<p class="mkt-note">Không có dữ liệu lãnh đạo.</p>'}
        </div>
      </div>

      <div class="table-panel">
        <div class="table-title">Công ty con &amp; Liên kết (${relRows.length})</div>
        ${relRows.length ? `<div class="table-scroll" style="max-height:300px;"><table class="mkt-table">
          <thead><tr><th>Tên doanh nghiệp</th><th>Loại</th><th>Mã</th><th>Tỷ lệ sở hữu</th></tr></thead>
          <tbody>${relRows.map(r => { const x = mktRelInfo(r); return `<tr>
            <td style="text-align:left; white-space:normal; min-width:180px;">${mktEsc(x.name)}</td>
            <td style="text-align:left;">${mktEsc(r._kind)}</td>
            <td>${mktEsc(x.ticker)}</td>
            <td>${x.pct != null ? mktFmtPct(x.pct) : '—'}</td>
          </tr>`; }).join('')}</tbody></table></div>` : '<p class="mkt-note">Không có dữ liệu công ty con / liên kết.</p>'}
      </div>
    </div>`;

  content.querySelectorAll('[data-dlang]').forEach(b => b.addEventListener('click', () => {
    mktState.detailLang = b.dataset.dlang;
    content.querySelectorAll('[data-dlang]').forEach(x => x.classList.toggle('active', x.dataset.dlang === mktState.detailLang));
    const descBox = document.getElementById('dtDescBox');
    if (descBox) descBox.textContent = mktState.detailLang === 'vi' ? descVi : descEn;
  }));
}

// ── D. Rổ chỉ số ──
function renderMktBaskets(body) {
  if (!mktState.baskets || !mktState.baskets.baskets) {
    body.innerHTML = `<div class="empty">Chưa có dữ liệu <code>data/market/baskets.json</code>. Hãy chạy workflow <b>Update Market</b> trên GitHub Actions.</div>`;
    return;
  }
  const names = Object.keys(mktState.baskets.baskets);
  if (!names.includes(mktState.basketName) && names.length) mktState.basketName = names[0];
  const rows = mktState.baskets.baskets[mktState.basketName] || [];

  body.innerHTML = `
    <div class="table-panel">
      <div class="table-title">
        <span>Rổ chỉ số ${mktEsc(mktState.basketName)} (${rows.length} mã)</span>
        <span class="table-hint">Cập nhật: ${mktEsc(mktFmtTime(mktState.baskets.updated_at))}</span>
      </div>
      <div class="mkt-toolbar mkt-pills">
        ${names.map(n => `<button type="button" class="mkt-subtab${mktState.basketName === n ? ' active' : ''}" data-bname="${mktEsc(n)}">${mktEsc(n)}</button>`).join('')}
      </div>
      <div class="table-scroll" style="max-height:560px;">
        <table class="mkt-table">
          <thead><tr><th>Mã CK</th><th>Tên doanh nghiệp</th><th>Sàn</th><th>Giá khớp</th><th>Thay đổi</th><th>%</th><th>KLGD</th></tr></thead>
          <tbody>
            ${rows.map(r => {
              const chg = Number(r.priceChange || 0);
              const pct = Number(r.priceChangePercent || 0);
              const cls = chg > 0 ? 'pos' : chg < 0 ? 'neg' : '';
              return `<tr>
                <td><button type="button" class="mkt-ticker-link" data-bopen="${mktEsc(r.stockSymbol)}">${mktEsc(r.stockSymbol)}</button></td>
                <td style="text-align:left; max-width:280px; overflow:hidden; text-overflow:ellipsis;">${mktEsc(r.companyNameVi || r.companyNameEn || '')}</td>
                <td style="color:var(--muted);">${mktEsc((r.exchange || '').toUpperCase())}</td>
                <td>${mktFmtNum(r.matchedPrice)}</td>
                <td class="${cls}">${chg > 0 ? '+' : ''}${mktFmtNum(chg)}</td>
                <td class="${cls}">${pct > 0 ? '+' : ''}${mktFmtPct(pct)}</td>
                <td>${mktFmtNum(r.nmTotalTradedQty)}</td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>`;

  body.querySelectorAll('[data-bname]').forEach(b => b.addEventListener('click', () => { mktState.basketName = b.dataset.bname; renderMktBaskets(body); }));
  body.querySelectorAll('[data-bopen]').forEach(b => b.addEventListener('click', () => mktOpenTicker(b.dataset.bopen)));
}

// ── E. Vĩ mô (WiChart + FRED) ──
// Nhóm lớn trong bộ chọn
const MKT_MACRO_CATS = [
  { id: 'all', label: 'Tất cả' },
  { id: 'vn', label: 'Vĩ mô VN' },
  { id: 'fx', label: 'Tiền tệ & lãi suất VN' },
  { id: 'cmd', label: 'Hàng hoá' },
  { id: 'us', label: 'Kinh tế Mỹ' },
];
// Chuỗi FRED -> [nhóm lớn, nhóm nhỏ]. Chuỗi mới chưa khai báo ở đây tự rơi vào "Khác".
const MKT_FRED_CATS = {
  DFF: ['us', 'Lãi suất & trái phiếu'], FEDFUNDS: ['us', 'Lãi suất & trái phiếu'], SOFR: ['us', 'Lãi suất & trái phiếu'],
  DGS3MO: ['us', 'Lãi suất & trái phiếu'], DGS2: ['us', 'Lãi suất & trái phiếu'], DGS5: ['us', 'Lãi suất & trái phiếu'],
  DGS10: ['us', 'Lãi suất & trái phiếu'], DGS30: ['us', 'Lãi suất & trái phiếu'], T10Y2Y: ['us', 'Lãi suất & trái phiếu'],
  T10Y3M: ['us', 'Lãi suất & trái phiếu'], DFII10: ['us', 'Lãi suất & trái phiếu'], MORTGAGE30US: ['us', 'Lãi suất & trái phiếu'],
  T10YIE: ['us', 'Lạm phát'], T5YIE: ['us', 'Lạm phát'], MICH: ['us', 'Lạm phát'], CPIAUCSL: ['us', 'Lạm phát'],
  CPILFESL: ['us', 'Lạm phát'], PCEPI: ['us', 'Lạm phát'], PCEPILFE: ['us', 'Lạm phát'], PPIACO: ['us', 'Lạm phát'],
  UNRATE: ['us', 'Việc làm'], PAYEMS: ['us', 'Việc làm'], ICSA: ['us', 'Việc làm'],
  GDPC1: ['us', 'Tăng trưởng & hoạt động'], INDPRO: ['us', 'Tăng trưởng & hoạt động'], RSAFS: ['us', 'Tăng trưởng & hoạt động'],
  HOUST: ['us', 'Tăng trưởng & hoạt động'], UMCSENT: ['us', 'Tăng trưởng & hoạt động'],
  M2SL: ['us', 'Tiền tệ & bảng cân đối Fed'], WALCL: ['us', 'Tiền tệ & bảng cân đối Fed'],
  DTWEXBGS: ['us', 'Tỷ giá & USD'], DEXCHUS: ['us', 'Tỷ giá & USD'], DEXJPUS: ['us', 'Tỷ giá & USD'],
  DEXUSEU: ['us', 'Tỷ giá & USD'], DEXKOUS: ['us', 'Tỷ giá & USD'], DEXINUS: ['us', 'Tỷ giá & USD'],
  VIXCLS: ['us', 'Rủi ro & tín dụng'], BAMLH0A0HYM2: ['us', 'Rủi ro & tín dụng'],
  DCOILWTICO: ['cmd', 'Năng lượng'], DCOILBRENTEU: ['cmd', 'Năng lượng'], DHHNGSP: ['cmd', 'Năng lượng'], PCOALAUUSDM: ['cmd', 'Năng lượng'],
  PCOPPUSDM: ['cmd', 'Kim loại công nghiệp & quặng'], PALUMUSDM: ['cmd', 'Kim loại công nghiệp & quặng'],
  PNICKUSDM: ['cmd', 'Kim loại công nghiệp & quặng'], PIORECRUSDM: ['cmd', 'Kim loại công nghiệp & quặng'],
  PWHEAMTUSDM: ['cmd', 'Nông sản'], PMAIZMTUSDM: ['cmd', 'Nông sản'], PSUGAISAUSDM: ['cmd', 'Nông sản'],
  PCOFFOTMUSDM: ['cmd', 'Nông sản'], PRICENPQUSDM: ['cmd', 'Nông sản'], PPOILUSDM: ['cmd', 'Nông sản'],
  PRUBBUSDM: ['cmd', 'Dệt may & cao su'], PCOTTINDUSDM: ['cmd', 'Dệt may & cao su'],
};
// Key WiChart -> [nhóm lớn, nhóm nhỏ]. Key mới chưa khai báo tự rơi vào "Khác" của nhóm API tương ứng.
const MKT_WC_CATS = {
  gdp: ['vn', 'Tăng trưởng & sản xuất'], iip: ['vn', 'Tăng trưởng & sản xuất'], pmi: ['vn', 'Tăng trưởng & sản xuất'],
  cpi: ['vn', 'Giá cả & tiêu dùng'], hhdv: ['vn', 'Giá cả & tiêu dùng'], kqt: ['vn', 'Giá cả & tiêu dùng'],
  cctm: ['vn', 'Thương mại & đầu tư'], cctt: ['vn', 'Thương mại & đầu tư'], fdi: ['vn', 'Thương mại & đầu tư'],
  vdtptxh: ['vn', 'Thương mại & đầu tư'], vdtnsnn: ['vn', 'Thương mại & đầu tư'], vt: ['vn', 'Thương mại & đầu tư'],
  ds: ['vn', 'Dân số & lao động'], tn: ['vn', 'Dân số & lao động'], ld: ['vn', 'Dân số & lao động'],
  tcns: ['vn', 'Ngân sách & nợ công'], ncp: ['vn', 'Ngân sách & nợ công'],
  ctt: ['fx', 'Tiền tệ & tín dụng'], hd: ['fx', 'Tiền tệ & tín dụng'], td: ['fx', 'Tiền tệ & tín dụng'], dtnh: ['fx', 'Tiền tệ & tín dụng'],
  dhtg: ['fx', 'Tỷ giá'],
  lsdh: ['fx', 'Lãi suất'], lslnh: ['fx', 'Lãi suất'], lshd: ['fx', 'Lãi suất'],
  heo_hoi: ['cmd', 'Nông sản & thuỷ sản'], ca_phe: ['cmd', 'Nông sản & thuỷ sản'], tieu: ['cmd', 'Nông sản & thuỷ sản'],
  duong: ['cmd', 'Nông sản & thuỷ sản'], dau_co_malaysia: ['cmd', 'Nông sản & thuỷ sản'], lua: ['cmd', 'Nông sản & thuỷ sản'],
  gao_nguyen_lieu: ['cmd', 'Nông sản & thuỷ sản'], phu_pham_lua_gao: ['cmd', 'Nông sản & thuỷ sản'],
  tom_the: ['cmd', 'Nông sản & thuỷ sản'], ca_tra: ['cmd', 'Nông sản & thuỷ sản'],
  soi_coton: ['cmd', 'Dệt may & cao su'], vai_cotton_my: ['cmd', 'Dệt may & cao su'], vai_coton: ['cmd', 'Dệt may & cao su'],
  cao_su_nhat_ban: ['cmd', 'Dệt may & cao su'],
  vang: ['cmd', 'Kim loại quý'], vang_the_gioi: ['cmd', 'Kim loại quý'], bac: ['cmd', 'Kim loại quý'],
  quang_sat: ['cmd', 'Kim loại công nghiệp & quặng'], chi: ['cmd', 'Kim loại công nghiệp & quặng'],
  kem: ['cmd', 'Kim loại công nghiệp & quặng'], nhom: ['cmd', 'Kim loại công nghiệp & quặng'],
  niken: ['cmd', 'Kim loại công nghiệp & quặng'], dong: ['cmd', 'Kim loại công nghiệp & quặng'],
  dau_wti: ['cmd', 'Năng lượng'], khi_thien_nhien: ['cmd', 'Năng lượng'], than_newcastle: ['cmd', 'Năng lượng'],
  than_coc: ['cmd', 'Năng lượng'], khi_lpg_trung_quoc: ['cmd', 'Năng lượng'], xang_dau: ['cmd', 'Năng lượng'],
  ure_trung_dong: ['cmd', 'Phân bón, hoá chất & nhựa'], phan_ure: ['cmd', 'Phân bón, hoá chất & nhựa'],
  phan_urea_trung_quoc: ['cmd', 'Phân bón, hoá chất & nhựa'], luu_huynh: ['cmd', 'Phân bón, hoá chất & nhựa'],
  phot_pho: ['cmd', 'Phân bón, hoá chất & nhựa'], nhua_pvc_trung_quoc: ['cmd', 'Phân bón, hoá chất & nhựa'],
  nhua_pp_trung_quoc: ['cmd', 'Phân bón, hoá chất & nhựa'], pet_trung_quoc: ['cmd', 'Phân bón, hoá chất & nhựa'],
  hrc_trung_quoc: ['cmd', 'Thép & vật liệu'], thep_phe_anh: ['cmd', 'Thép & vật liệu'], thep_thanh_anh: ['cmd', 'Thép & vật liệu'],
  ton_lanh_hoa_sen_045mm: ['cmd', 'Thép & vật liệu'], ton_lanh_mau_hoa_sen_045mm: ['cmd', 'Thép & vật liệu'],
  giay_gon_song_trung_quoc: ['cmd', 'Thép & vật liệu'],
  tom_su: ['cmd', 'Nông sản & thuỷ sản'],
};
const MKT_WC_GROUP_FALLBACK = { vi_mo: ['vn', 'Khác'], tien_te: ['fx', 'Khác'], hang_hoa: ['cmd', 'Khác'] };
// Tên ngắn của key, chỉ dùng để phân biệt các chuỗi trùng tên (vd "Tăng trưởng" của nhiều chỉ tiêu)
const MKT_WC_TITLES = {
  gdp: 'GDP', hhdv: 'Bán lẻ HH&DV', fdi: 'FDI', vdtptxh: 'Vốn đầu tư toàn xã hội', vdtnsnn: 'Vốn đầu tư từ NSNN',
  kqt: 'Khách quốc tế', ld: 'Lao động', ncp: 'Nợ chính phủ', ctt: 'Cung tiền', hd: 'Tiền gửi', td: 'Tín dụng',
  cao_su_nhat_ban: 'Cao su Nhật',
};
// Chuỗi dạng "chỉ số/mức" mặc định hiển thị % so với cùng kỳ năm trước (YoY) cho dễ đọc
const MKT_YOY_DEFAULT = new Set(['CPIAUCSL', 'CPILFESL', 'PCEPI', 'PCEPILFE', 'PPIACO', 'PAYEMS', 'INDPRO', 'RSAFS', 'GDPC1', 'M2SL']);
const MKT_FREQ_VI = { d: 'ngày', w: 'tuần', m: 'tháng', q: 'quý', y: 'năm' };
const MKT_TF_LABELS = [['raw', 'Gốc'], ['yoy', '% YoY'], ['diff', 'Δ 1 năm']];
// Trạng thái bộ chọn (dùng chung, mở tối đa 1 bộ chọn): giữ lại khi vẽ lại để không mất ô tìm kiếm / vị trí cuộn
const mktPick = { open: null, q: '', cat: 'all', scroll: 0, focus: false };

const mktNorm = s => String(s ?? '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');
const mktSelUid = x => x.source === 'fred' ? `fred:${x.id}` : x.source === 'derived' ? `derived:${x.id}` : `wc:${x.key}:${x.idx}`;
const MKT_DERIVED_CATS = { hrc_over_coking: ['cmd', 'Phái sinh'], us_2y_minus_ff: ['us', 'Phái sinh'], vn_credit_minus_deposit_growth: ['vn', 'Phái sinh'], vn_real_deposit_13m: ['fx', 'Phái sinh'], sofr_minus_vn_overnight: ['fx', 'Phái sinh'] };

function mktAllMacroOptions() {
  const opts = [];
  if (mktState.fred && mktState.fred.series) {
    Object.values(mktState.fred.series).forEach(s => {
      const [cat, sub] = MKT_FRED_CATS[s.id] || ['us', 'Khác'];
      const name = String(s.name || s.id).replace(/\s*\([^)]*=100\)/, '');   // bỏ "(2017=100)" cho gọn
      opts.push({ uid: `fred:${s.id}`, source: 'fred', id: s.id, name, label: `[FRED] ${name}`, unit: s.unit || '', freq: s.freq, cat, sub, src: 'FRED' });
    });
  }
  const wk = mktState.wichartKeys;
  if (wk) {
    const groups = [['vi_mo', 'Vĩ mô VN'], ['tien_te', 'Tiền tệ VN'], ['hang_hoa', 'Hàng hoá']];
    const wcOpts = [];
    for (const [gKey, gLabel] of groups) {
      for (const item of (wk[gKey] || [])) {
        const [cat, sub] = MKT_WC_CATS[item.key] || MKT_WC_GROUP_FALLBACK[gKey];
        for (const s of (item.series || [])) {
          wcOpts.push({
            uid: `wc:${item.key}:${s.idx}`, source: 'wichart', key: item.key, api_group: item.api_group, idx: s.idx,
            scale: s.scale || 1, name: s.name, label: `[${gLabel}] ${s.name}`, unit: s.unit || '', freq: item.freq,
            cat, sub, src: 'WiChart', gLabel,
          });
        }
      }
    }
    // Tên trùng nhau (vd "Tăng trưởng") thì thêm tên chỉ tiêu phía trước để phân biệt
    const count = {};
    wcOpts.forEach(o => { count[o.name] = (count[o.name] || 0) + 1; });
    wcOpts.forEach(o => {
      if (count[o.name] > 1) {
        o.name = `${MKT_WC_TITLES[o.key] || o.key.toUpperCase()} – ${o.name}`;
        o.label = `[${o.gLabel}] ${o.name}`;
      }
    });
    opts.push(...wcOpts);
  }
  if (mktState.derived && mktState.derived.series) {
    Object.values(mktState.derived.series).forEach(s => {
      const [cat, sub] = MKT_DERIVED_CATS[s.id] || ['us', 'Phái sinh'];
      opts.push({ uid: `derived:${s.id}`, source: 'derived', id: s.id, name: s.name, label: `[Phái sinh] ${s.name}`, unit: s.unit || '', freq: s.freq, cat, sub, src: 'Phái sinh' });
    });
  }
  opts.forEach(o => { o.hay = mktNorm(`${o.name} ${o.unit} ${o.sub} ${o.id || o.key} ${o.src}`); });
  return opts;
}

function mktDefaultTf(o) {
  return (o && o.source === 'fred' && MKT_YOY_DEFAULT.has(o.id)) ? 'yoy' : 'raw';
}
function mktTfOf(sel, o) {
  return (sel.tf === 'raw' || sel.tf === 'yoy' || sel.tf === 'diff') ? sel.tf : mktDefaultTf(o);
}
function mktUnitAfter(unit, tf) {
  if (tf === 'yoy') return '% YoY';
  if (tf === 'diff') return unit ? `${unit} (Δ 1 năm)` : 'Δ 1 năm';
  return unit;
}

// Quy chuỗi về thay đổi so với cùng kỳ năm trước. points: [{time:'YYYY-MM-DD', value}] đã sắp tăng dần.
// Tìm điểm gần nhất tại hoặc trước cùng ngày năm ngoái; nếu cách quá xa (thiếu dữ liệu) thì bỏ điểm đó.
function mktTransformSeries(points, tf) {
  if (tf !== 'yoy' && tf !== 'diff') return points;
  const n = points.length;
  if (n < 2) return [];
  const DAY = 86400000;
  const ms = points.map(p => Date.parse(p.time + 'T00:00:00Z'));
  const gaps = [];
  for (let i = 1; i < n; i++) gaps.push((ms[i] - ms[i - 1]) / DAY);
  gaps.sort((a, b) => a - b);
  const tol = Math.max(7, gaps[Math.floor(gaps.length / 2)] * 1.5);   // dữ liệu thưa (quý/năm) thì cho phép lệch nhiều hơn
  const out = [];
  let j = 0;
  for (let i = 0; i < n; i++) {
    const t = points[i].time;
    const target = (Number(t.slice(0, 4)) - 1) + t.slice(4);          // cùng ngày năm trước (so sánh chuỗi)
    while (j + 1 < n && points[j + 1].time <= target) j++;
    if (points[j].time > target) continue;                            // chưa đủ 1 năm lịch sử
    if ((ms[i] - ms[j]) / DAY - 365.25 > tol) continue;               // điểm gốc quá xa
    const b = points[j].value, v = points[i].value;
    if (tf === 'yoy') {
      if (!(b > 0)) continue;                                         // gốc <= 0 thì % không có nghĩa
      out.push({ time: t, value: (v / b - 1) * 100 });
    } else {
      out.push({ time: t, value: v - b });
    }
  }
  return out;
}

function mktPickerListHtml(opts, selUids) {
  const terms = mktNorm(mktPick.q).trim().split(/\s+/).filter(Boolean);
  const selSet = new Set(selUids);
  const groups = new Map();
  let n = 0;
  for (const o of opts) {
    if (mktPick.cat !== 'all' && o.cat !== mktPick.cat) continue;
    if (terms.length && !terms.every(t => o.hay.includes(t))) continue;
    const gk = `${o.cat}|${o.sub}`;
    if (!groups.has(gk)) groups.set(gk, { cat: o.cat, sub: o.sub, items: [] });
    groups.get(gk).items.push(o);
    n++;
  }
  if (!n) return '<div class="mkt-pick-empty">Không có chỉ tiêu nào khớp. Thử từ khoá khác (vd: cpi, vàng, tỷ giá, DGS10).</div>';
  const order = MKT_MACRO_CATS.map(c => c.id);
  const catLabel = Object.fromEntries(MKT_MACRO_CATS.map(c => [c.id, c.label]));
  const list = [...groups.values()].sort((a, b) => order.indexOf(a.cat) - order.indexOf(b.cat));
  return list.map(g => `
    <div class="mkt-pick-h">${mktEsc(mktPick.cat === 'all' ? `${catLabel[g.cat] || g.cat} › ${g.sub}` : g.sub)}</div>
    ${g.items.map(o => {
      const on = selSet.has(o.uid);
      const meta = [o.unit, MKT_FREQ_VI[o.freq], o.src].filter(Boolean).join(' · ');
      return `<div class="mkt-pick-row${on ? ' on' : ''}" data-mpuid="${mktEsc(o.uid)}"><span class="ck">${on ? '✓' : ''}</span><span class="nm">${mktEsc(o.name)}</span><span class="meta">${mktEsc(meta)}</span></div>`;
    }).join('')}`).join('');
}

function mktSaveMacroCharts() {
  savePref('ptv1.macroCharts', mktState.macroCharts);
}

async function renderMktMacro(body) {
  mktDestroyCharts();
  // Bản đồng bộ/bản lưu cũ sai cấu trúc không được làm hỏng cả tab
  const saved = (Array.isArray(mktState.macroCharts) ? mktState.macroCharts : []).filter(p => p && Array.isArray(p.selected));
  saved.forEach(p => { p.selected = p.selected.filter(x => x && typeof x === 'object'); });
  mktState.macroCharts = saved.length ? saved : [{ id: 'm1', selected: [], range: '3Y', rebase: false }];
  const opts = mktAllMacroOptions();
  const optByUid = new Map(opts.map(o => [o.uid, o]));
  const panels = mktState.macroCharts;
  const catCount = { all: opts.length };
  opts.forEach(o => { catCount[o.cat] = (catCount[o.cat] || 0) + 1; });

  body.innerHTML = `
    <div style="display:grid; grid-template-columns:minmax(0,1fr); gap:16px;">
      ${panels.map((mc, pIdx) => {
        const selUids = mc.selected.map(mktSelUid);
        const isOpen = mktPick.open === mc.id;
        return `
        <div class="table-panel" data-mpanel="${pIdx}">
          <div class="table-title">
            <span>Chỉ tiêu Vĩ mô &amp; Hàng hoá${panels.length > 1 ? ` #${pIdx + 1}` : ''}</span>
            <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
              ${panels.length > 1 ? `
              <button type="button" class="mkt-btn ghost sq" data-mmove="${pIdx}" data-dir="-1" ${pIdx === 0 ? 'disabled' : ''} aria-label="Đưa khung này lên trên">▲</button>
              <button type="button" class="mkt-btn ghost sq" data-mmove="${pIdx}" data-dir="1" ${pIdx === panels.length - 1 ? 'disabled' : ''} aria-label="Đưa khung này xuống dưới">▼</button>
              <span style="width:1px; height:18px; background:rgba(255,255,255,.1); margin:0 2px;"></span>` : ''}
              <button type="button" class="mkt-subtab${mc.rebase ? ' active' : ''}" data-mrebase="${pIdx}">Chuẩn hoá = 100</button>
              <span style="width:1px; height:18px; background:rgba(255,255,255,.1); margin:0 2px;"></span>
              <span class="mkt-seg" role="group" aria-label="Khung thời gian">${['1Y', '3Y', '5Y', 'MAX'].map(r => `<button type="button" class="${mc.range === r ? 'on' : ''}" aria-pressed="${mc.range === r}" data-mp="${pIdx}" data-mrange="${r}">${r === 'MAX' ? 'Tối đa' : r}</button>`).join('')}</span>
              ${panels.length > 1 ? `<button type="button" class="mkt-btn ghost sq" data-mdelpanel="${pIdx}" aria-label="Xoá khung biểu đồ này">✕</button>` : ''}
            </div>
          </div>
          <div class="mkt-toolbar">
            <button type="button" class="mkt-btn" data-mopen="${pIdx}">${isOpen ? '▾ Đóng danh sách' : '＋ Chọn chỉ tiêu'} (${selUids.length})</button>
            ${selUids.length ? `<button type="button" class="mkt-btn ghost" data-mclr="${pIdx}">Xoá hết</button>` : ''}
          </div>
          ${isOpen ? `
          <div class="mkt-picker">
            <input type="search" class="mkt-input mkt-pick-q" data-mpq="${pIdx}" placeholder="Tìm chỉ tiêu: cpi, vàng, tỷ giá, thép, DGS10…" value="${mktEsc(mktPick.q)}" autocomplete="off">
            <div class="mkt-pick-cats">
              ${MKT_MACRO_CATS.map(c => `<button type="button" class="mkt-subtab${mktPick.cat === c.id ? ' active' : ''}" data-mpcat="${c.id}">${mktEsc(c.label)}<small>${catCount[c.id] || 0}</small></button>`).join('')}
            </div>
            <div class="mkt-pick-list" data-mplist="${pIdx}">${mktPickerListHtml(opts, selUids)}</div>
          </div>` : ''}
          <div class="mkt-chips" style="margin-bottom:12px;">
            ${mc.selected.map((sel, i) => {
              const uid = mktSelUid(sel);
              const o = optByUid.get(uid);
              const tf = mktTfOf(sel, o);
              const c = MKT_PALETTE[i % MKT_PALETTE.length];
              return `<span class="mkt-chip" style="border-color:${c};">
                <i class="dot" style="background:${c};"></i>
                <span title="${mktEsc(o ? o.label : uid)}">${mktEsc(o ? `${o.name} (${mktUnitAfter(o.unit, tf)})` : uid)}</span>
                <select class="mkt-tf" data-mtfp="${pIdx}" data-mtf="${i}">
                  ${MKT_TF_LABELS.map(([v, l]) => `<option value="${v}"${tf === v ? ' selected' : ''}>${l}</option>`).join('')}
                </select>
                <span class="rm" data-mrmp="${pIdx}" data-mrm="${i}" aria-label="Bỏ chỉ tiêu này">✕</span>
              </span>`;
            }).join('')}
          </div>
          <div id="macroLg_${pIdx}" class="ai-legend"></div>
          <div id="macroChart_${pIdx}" class="mkt-chart-box"></div>
          <div id="macroMsg_${pIdx}" class="mkt-note"></div>
        </div>`;
      }).join('')}
      <div style="display:flex; justify-content:center; padding:4px 0 8px;">
        <button type="button" class="mkt-btn" id="macroAddPanelBtn">+ Thêm biểu đồ</button>
      </div>
      <div id="mktAiBox"></div>
    </div>`;

  renderMktAi(document.getElementById('mktAiBox'), optByUid, body);   // khối AI gợi ý: chỉ ĐỌC, không đụng macroCharts/localStorage
  const refresh = () => { mktSaveMacroCharts(); renderMktMacro(body); };
  body.querySelectorAll('[data-mrange]').forEach(b => b.addEventListener('click', () => {
    panels[Number(b.dataset.mp)].range = b.dataset.mrange; refresh();
  }));
  body.querySelectorAll('[data-mrebase]').forEach(b => b.addEventListener('click', () => {
    const mc = panels[Number(b.dataset.mrebase)];
    mc.rebase = !mc.rebase; refresh();
  }));
  body.querySelectorAll('[data-mmove]').forEach(b => b.addEventListener('click', () => {
    const i = Number(b.dataset.mmove), j = i + Number(b.dataset.dir);
    if (j < 0 || j >= panels.length) return;
    [panels[i], panels[j]] = [panels[j], panels[i]];
    refresh();
    const moved = body.querySelector(`[data-mpanel="${j}"]`);
    if (moved && moved.scrollIntoView) moved.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }));
  body.querySelectorAll('[data-mopen]').forEach(b => b.addEventListener('click', () => {
    const mc = panels[Number(b.dataset.mopen)];
    mktPick.open = mktPick.open === mc.id ? null : mc.id;
    mktPick.q = ''; mktPick.scroll = 0; mktPick.focus = mktPick.open !== null;
    renderMktMacro(body);
  }));
  body.querySelectorAll('[data-mpcat]').forEach(b => b.addEventListener('click', () => {
    mktPick.cat = b.dataset.mpcat; mktPick.scroll = 0;
    renderMktMacro(body);
  }));
  body.querySelectorAll('[data-mpq]').forEach(inp => inp.addEventListener('input', () => {
    mktPick.q = inp.value;
    const pIdx = Number(inp.dataset.mpq);
    const list = body.querySelector(`[data-mplist="${pIdx}"]`);
    if (!list) return;
    list.innerHTML = mktPickerListHtml(opts, panels[pIdx].selected.map(mktSelUid));
    list.scrollTop = 0;
  }));
  body.querySelectorAll('[data-mplist]').forEach(list => list.addEventListener('click', e => {
    const row = e.target.closest('[data-mpuid]');
    if (!row) return;
    const mc = panels[Number(list.dataset.mplist)];
    const uid = row.dataset.mpuid;
    const o = optByUid.get(uid);
    if (!mc || !o) return;
    const at = mc.selected.findIndex(x => mktSelUid(x) === uid);
    if (at >= 0) mc.selected.splice(at, 1);
    else mc.selected.push(o.source === 'fred'
      ? { source: 'fred', id: o.id, tf: mktDefaultTf(o) }
      : o.source === 'derived'
        ? { source: 'derived', id: o.id, tf: mktDefaultTf(o) }
        : { source: 'wichart', key: o.key, idx: o.idx, tf: mktDefaultTf(o) });
    mktPick.scroll = list.scrollTop;
    refresh();
  }));
  body.querySelectorAll('[data-mtf]').forEach(selEl => selEl.addEventListener('change', () => {
    const mc = panels[Number(selEl.dataset.mtfp)];
    const item = mc && mc.selected[Number(selEl.dataset.mtf)];
    if (!item) return;
    item.tf = selEl.value; refresh();
  }));
  body.querySelectorAll('[data-mclr]').forEach(b => b.addEventListener('click', () => {
    panels[Number(b.dataset.mclr)].selected = []; refresh();
  }));
  body.querySelectorAll('[data-mrm]').forEach(el => el.addEventListener('click', () => {
    panels[Number(el.dataset.mrmp)].selected.splice(Number(el.dataset.mrm), 1); refresh();
  }));
  body.querySelectorAll('[data-mdelpanel]').forEach(b => b.addEventListener('click', () => {
    if (panels.length <= 1) return;
    const gone = panels.splice(Number(b.dataset.mdelpanel), 1)[0];
    if (gone && mktPick.open === gone.id) mktPick.open = null;
    refresh();
  }));
  document.getElementById('macroAddPanelBtn').addEventListener('click', () => {
    panels.push({ id: 'm' + Date.now().toString(36), selected: [], range: '3Y', rebase: false });
    refresh();
  });

  // Khôi phục vị trí cuộn / ô tìm kiếm của bộ chọn sau khi vẽ lại
  if (mktPick.open) {
    const pl = body.querySelector('[data-mplist]');
    if (pl) pl.scrollTop = mktPick.scroll || 0;
    if (mktPick.focus) {
      mktPick.focus = false;
      if (window.matchMedia && window.matchMedia('(pointer:fine)').matches) {   // điện thoại: không tự bật bàn phím
        const q = body.querySelector('[data-mpq]');
        if (q) q.focus();
      }
    }
  }

  // Dựng từng biểu đồ độc lập (cùng hàm vẽ với các biểu đồ của khối AI gợi ý)
  await Promise.all(panels.map((mc, pIdx) => mktBuildMacroChart(mc, document.getElementById(`macroChart_${pIdx}`), document.getElementById(`macroMsg_${pIdx}`), optByUid, document.getElementById(`macroLg_${pIdx}`))));
}

// ── AI gợi ý (tab Vĩ mô & hàng hoá) ──────────────────────────────────────────────
// HỢP ĐỒNG BẤT BIẾN: các hàm renderMktAi* KHÔNG được gọi savePref / localStorage.setItem / mktSaveMacroCharts và KHÔNG đụng
// mktState.macroCharts. Trạng thái khối này (gập/mở, bản đang xem) chỉ nằm trong mktState.aiUi (bộ nhớ). Chỉ khi người dùng bấm
// "Thêm vào biểu đồ của tôi" mới gọi mktAiAddToMine (nằm NGOÀI renderMktAi*) để thêm một khung thủ công. Có test_ai_outlook.py kiểm bằng grep.
const MKT_AI_STANCE = { 'Thuận lợi': 's-good', 'Trung tính': 's-neutral', 'Thận trọng': 's-caution', 'Cảnh báo': 's-alert' };
const MKT_AI_RANGES = [['1Y', '1Y'], ['3Y', '3Y'], ['5Y', '5Y'], ['MAX', 'Tối đa']];
const MKT_AI_ID_SRC = '(?:fred|derived|wc):[A-Za-z0-9_]+(?::\\d+)?';

function mktAiSel(x, tf) {     // chuỗi AI ("id" hoặc {id, tf}) -> phần tử `selected` của khung vĩ mô
  const id = String((typeof x === 'string' ? x : x?.id) ?? '');
  tf = tf ?? x?.tf;
  if (id.startsWith('fred:')) return { source: 'fred', id: id.slice(5), tf };
  if (id.startsWith('derived:')) return { source: 'derived', id: id.slice(8), tf };
  const [, key, idx] = id.split(':');
  return { source: 'wichart', key, idx: Number(idx), tf };
}

// Duy nhất chỗ này được ghi vào biểu đồ thủ công, và chỉ chạy khi người dùng bấm nút.
function mktAiAddToMine(chart, body) {
  mktState.macroCharts.push({ id: 'm' + Date.now().toString(36), selected: chart.series.map(x => mktAiSel(x)),
    range: chart.range === 'ALL' ? 'MAX' : chart.range, rebase: !!chart.rebase });
  mktSaveMacroCharts();
  renderMktMacro(body);
}

// Văn bản AI hay chèn mã chuỗi ("fred:DGS10", "dựa trên fred:A và fred:B"): bỏ cụm "dựa trên …", còn lại đổi thành tên dễ đọc.
function mktAiClean(text, optByUid) {
  let t = String(text || '');
  t = t.replace(new RegExp(`[\\s,]*dựa trên\\s+${MKT_AI_ID_SRC}(?:\\s*(?:,|và)\\s*${MKT_AI_ID_SRC})*`, 'gi'), '');
  t = t.replace(new RegExp(MKT_AI_ID_SRC, 'g'), id => { const o = optByUid && optByUid.get(id); return o ? o.name : ''; });
  return t.replace(/\s+([.,;:])/g, '$1').replace(/\(\s*\)/g, '').replace(/\s{2,}/g, ' ').trim();
}

const mktAiFlag = it => it && it.flag === 'observation_has_inference' ? '<span class="ai-flag">⚠</span>' : '';

function mktAiFmt(v) {
  if (v == null || !isFinite(v)) return '—';
  const a = Math.abs(v);
  const f = (x, d) => x.toLocaleString('vi-VN', { maximumFractionDigits: d });
  if (a >= 1e9) return f(v / 1e9, 2) + ' tỷ';
  if (a >= 1e6) return f(v / 1e6, 2) + ' tr';
  return f(v, a >= 1000 ? 0 : a >= 100 ? 1 : 2);
}

// Điểm dữ liệu của 1 chuỗi (đọc đồng bộ từ dữ liệu đã nạp; không có thì null)
function mktAiPoints(o) {
  if (!o) return null;
  let raw = null;
  if (o.source === 'fred') raw = mktState.fred?.series?.[o.id]?.data;
  else if (o.source === 'derived') raw = mktState.derived?.series?.[o.id]?.data;
  else {
    const st = mktState.wichart?.keys?.[`${o.key}:${o.api_group || 'vi_mo'}`];
    const s = st && Array.isArray(st.series) ? (st.series.find(x => x.idx === o.idx) || st.series[o.idx]) : null;
    raw = s && s.data;
  }
  if (!Array.isArray(raw)) return null;
  const k = o.source === 'wichart' ? (o.scale || 1) : 1;
  return raw.filter(p => p && p[0] && p[1] != null && Number.isFinite(Number(p[1]))).map(p => ({ time: p[0], value: Number(p[1]) * k }));
}

function mktAiSpark(pts) {
  if (!pts || pts.length < 3) return '';
  const d = new Date(pts[pts.length - 1].time + 'T00:00:00Z');
  d.setUTCFullYear(d.getUTCFullYear() - 3);
  const cut = d.toISOString().slice(0, 10);
  let p = pts.filter(x => x.time >= cut);
  if (p.length < 3) p = pts.slice(-60);
  const step = Math.ceil(p.length / 90);
  const q = p.filter((_, i) => i % step === 0 || i === p.length - 1);
  const vs = q.map(x => x.value), mn = Math.min(...vs), rg = (Math.max(...vs) - mn) || 1;
  const path = q.map((x, i) => `${i ? 'L' : 'M'}${((i / (q.length - 1)) * 100).toFixed(1)},${(28 - ((x.value - mn) / rg) * 26).toFixed(1)}`).join('');
  return `<svg class="ai-spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path d="${path}" fill="none" stroke="currentColor" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
}

// Nhãn ngắn từ bằng chứng của AI (vị trí trong lịch sử, thay đổi 3 tháng / 1 năm)
function mktAiTags(ev, o) {
  const by = {};
  ev.forEach(e => { by[e.field] = e.value; });
  const tags = [];
  if (typeof by.pctile === 'number') {
    const p = by.pctile;
    tags.push(p >= 50 ? { cls: p >= 90 ? 'hi' : '', text: `Cao hơn ${Math.round(p)}% lịch sử` } : { cls: p <= 10 ? 'lo' : '', text: `Thấp hơn ${Math.round(100 - p)}% lịch sử` });
  }
  const chg = typeof by.chg_3m === 'number' ? [by.chg_3m, '3 tháng'] : typeof by.chg_1y === 'number' ? [by.chg_1y, '1 năm'] : null;
  if (chg) {
    const u = o && /%/.test(o.unit || '') ? ' đ.%' : '%';
    tags.push({ cls: '', text: `${chg[0] > 0 ? '+' : ''}${mktAiFmt(chg[0])}${u} / ${chg[1]}` });
  }
  return tags;
}

function mktAiPctBar(ev) {
  const p = ev.find(e => e.field === 'pctile')?.value;
  if (typeof p !== 'number') return '';
  return `<span class="ai-pct" aria-hidden="true"><i style="width:${Math.min(100, Math.max(0, p))}%"></i></span>`;
}

// Ô số liệu chính cho từng nhận định (thay cho đoạn văn dài): tên chỉ tiêu, giá trị mới nhất, đường xu hướng, vị trí so với lịch sử
function mktAiKpiHtml(evidence, optByUid) {
  const groups = new Map();
  (evidence || []).forEach(e => { if (!groups.has(e.series_id)) groups.set(e.series_id, []); groups.get(e.series_id).push(e); });
  const tiles = [];
  for (const [sid, ev] of groups) {
    const o = optByUid.get(sid);
    if (!o) continue;
    const pts = mktAiPoints(o);
    const evLast = ev.find(e => e.field === 'last');
    const val = evLast ? evLast.value : (pts && pts.length ? pts[pts.length - 1].value : null);
    const tags = mktAiTags(ev, o);
    tiles.push(`<div class="ai-kpi">
      <div class="n">${mktEsc(o.name)}</div>
      <div class="v">${mktEsc(mktAiFmt(val))}${o.unit ? `<small>${mktEsc(o.unit)}</small>` : ''}</div>
      ${mktAiSpark(pts)}
      ${mktAiPctBar(ev)}
      <div class="tg">${tags.map(t => `<span class="${t.cls}">${mktEsc(t.text)}</span>`).join('')}</div>
    </div>`);
    if (tiles.length >= 4) break;
  }
  return tiles.length ? `<div class="ai-kpis">${tiles.join('')}</div>` : '';
}

function renderMktAiInfer(text, optByUid) {
  const t = mktAiClean(text, optByUid);
  if (!t) return '';
  return `<div class="ai-infer"><b>Nhận định AI</b>${mktEsc(t)}</div>`;
}

function renderMktAiRegimes(list, optByUid) {
  return `<div class="ai-regimes">${(list || []).map(r => {
    const kpis = mktAiKpiHtml(r.evidence, optByUid);
    const sum = mktAiClean(r.summary, optByUid);
    return `
    <div class="ai-card">
      <div class="ai-card-top">
        <h5>${mktEsc(r.area)}</h5>
        <span class="ai-stance ${MKT_AI_STANCE[r.stance] || 's-neutral'}">${mktEsc(r.stance)}</span>
      </div>
      ${kpis}
      ${sum || r.inference ? `<details class="ai-more"${kpis ? '' : ' open'}><summary>Diễn giải</summary>
        <p>${mktEsc(sum)}${mktAiFlag(r)}</p>${renderMktAiInfer(r.inference, optByUid)}</details>` : ''}
    </div>`;
  }).join('')}</div>`;
}

// Gộp "Điểm nổi bật" và "Biểu đồ AI chọn" thành 1 danh sách: mỗi điểm nổi bật đi kèm biểu đồ của nó.
// Điểm nổi bật khớp (cùng bộ chuỗi) với 1 biểu đồ thì dùng chung thẻ; không khớp thì dựng biểu đồ từ chính các chuỗi của nó.
function mktAiItems(ai, optByUid) {
  const sid = x => (typeof x === 'string' ? x : x?.id);
  const items = (ai.charts || []).map(c => ({ ...c, tickers: c.tickers || [] }));
  const used = new Set();
  (ai.highlights || []).forEach(h => {
    const hs = new Set(h.series || []);
    let best = -1, bestScore = 0;
    items.forEach((c, i) => {
      if (used.has(i) || !hs.size) return;
      const cs = (c.series || []).map(sid);
      const inter = cs.filter(x => hs.has(x)).length;
      const score = inter / (new Set([...cs, ...hs]).size);
      if (score > bestScore) { bestScore = score; best = i; }
    });
    if (best >= 0 && bestScore >= 0.5) {
      const c = items[best];
      used.add(best);
      c.observation = c.observation || h.observation;
      c.inference = c.inference || h.inference;
      c.flag = c.flag || h.flag;
      c.priority = Math.min(Number(c.priority) || 99, Number(h.priority) || 99);
      return;
    }
    const ids = [...hs];
    const units = new Set(ids.map(id => (optByUid.get(id) || {}).unit || ''));
    items.push({
      priority: Number(h.priority) || 99,
      title: ids.map(id => (optByUid.get(id) || {}).name).filter(Boolean).join(' · ') || 'Điểm nổi bật',
      series: ids.map(id => ({ id, tf: 'raw' })), range: '3Y', rebase: false,
      observation: h.observation, inference: h.inference, flag: h.flag, tickers: [],
    });
  });
  return items.sort((a, b) => (Number(a.priority) || 99) - (Number(b.priority) || 99));
}

function renderMktAiCharts(box, items, optByUid, body) {
  const wrap = box.querySelector('[data-aicharts]');
  if (!wrap) return;
  const aiRangeKey = it => `${it.title || ''}|${(it.series || []).map(s => (typeof s === 'string' ? s : s.id)).join(',')}`;
  const rangeOf = it => mktState.aiUi.ranges[aiRangeKey(it)] || (it.range === 'ALL' ? 'MAX' : it.range) || '3Y';
  wrap.innerHTML = items.map((c, i) => {
    const cur = rangeOf(c);
    const noChart = !c.series || !c.series.length;
    return `
    <article class="ai-item">
      <div class="ai-item-head">
        <div class="ai-item-t"><span class="ai-rank">${i + 1}</span><h4>${mktEsc(mktAiClean(c.title, optByUid))}</h4></div>
        <div class="ai-ctl">
          ${(c.tickers || []).map(t => `<button type="button" class="ai-tk" data-aitk="${mktEsc(t)}" aria-label="Mở mã ${mktEsc(t)}">${mktEsc(t)}</button>`).join('')}
          ${noChart ? '' : `<span class="mkt-seg" role="group" aria-label="Khung thời gian">${MKT_AI_RANGES.map(([v, l]) => `<button type="button" class="${cur === v ? 'on' : ''}" data-aiview="${v}" data-aiidx="${i}" aria-pressed="${cur === v}">${l}</button>`).join('')}</span>
          <button type="button" class="mkt-btn ghost sq" data-aiadd="${i}">＋ Lưu</button>`}
        </div>
      </div>
      <p class="ai-obs">${mktEsc(mktAiClean(c.observation, optByUid))}${mktAiFlag(c)}</p>
      ${renderMktAiInfer(c.inference, optByUid)}
      ${noChart ? '' : `<div id="mktAiLg_${i}" class="ai-legend"></div>
      <div id="mktAiChart_${i}" class="mkt-chart-box"></div>
      <div id="mktAiMsg_${i}" class="mkt-note"></div>`}
    </article>`;
  }).join('');
  const build = i => {
    const c = items[i];
    if (!c.series || !c.series.length) return;
    const mc = { selected: c.series.map(x => mktAiSel(x)), range: rangeOf(c), rebase: !!c.rebase };
    mktBuildMacroChart(mc, document.getElementById(`mktAiChart_${i}`), document.getElementById(`mktAiMsg_${i}`), optByUid, document.getElementById(`mktAiLg_${i}`));
  };
  wrap.querySelectorAll('[data-aiview]').forEach(b => b.addEventListener('click', () => {
    const i = Number(b.dataset.aiidx);
    mktState.aiUi.ranges[aiRangeKey(items[i])] = b.dataset.aiview;       // chỉ nhớ trong bộ nhớ, không ghi localStorage
    b.parentElement.querySelectorAll('button').forEach(x => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-pressed', String(on)); });
    build(i);
  }));
  wrap.querySelectorAll('[data-aitk]').forEach(b => b.addEventListener('click', () => mktOpenTicker(b.dataset.aitk)));
  wrap.querySelectorAll('[data-aiadd]').forEach(b => b.addEventListener('click', () => {
    const c = items[Number(b.dataset.aiadd)];
    mktAiAddToMine({ ...c, range: rangeOf(c) }, body);
  }));
  items.forEach((_, i) => build(i));
}

function mktAiGroupLines(lines, fmt) {
  const groups = [['Thiếu dữ liệu', /thiếu/i], ['Bước nhảy bất thường', /bước nhảy/i], ['Mâu thuẫn số liệu', /mâu thuẫn/i], ['Khác', /./]];
  const out = groups.map(() => []);
  lines.forEach(t => out[groups.findIndex(g => g[1].test(t))]?.push(t));
  return groups.map(([name], i) => out[i].length
    ? `<details class="ai-caveat sub"><summary>${name} (${out[i].length})</summary><ul>${out[i].map(t => `<li>${fmt(t)}</li>`).join('')}</ul></details>` : '').join('');
}

function renderMktAi(box, optByUid, body) {
  const ai = mktState.ai;
  if (!box) return;
  if (!ai) { box.innerHTML = ''; return; }          // chưa có ai_outlook.json (404) -> ẩn cả khối, không báo lỗi
  const hist = ((mktState.aiHist && mktState.aiHist.items) || []).slice().reverse();
  const old = hist.find(h => h.as_of === mktState.aiUi.view && h.generated_at !== ai.generated_at);
  const viewingOld = mktState.aiUi.view !== 'latest' && !!old;
  const cavLine = t => mktEsc(mktAiClean(String(t).replace(/^\[unreliable\]\s*/, 'Nghi lỗi: ').replace(/^\[info\]\s*/, 'Ghi chú: '), optByUid));
  const caveats = (ai.data_caveats || []).filter(t => String(t).length < 500);
  const detail = (ai.quality_lines || []).filter(t => String(t).length < 400);
  const meta = `${mktEsc(mktFmtTime(ai.generated_at))} · dữ liệu đến ${mktEsc(ai.data_as_of || '—')}`;
  let main, items = [];
  if (viewingOld) {                                  // bản cũ: chỉ đọc, chỉ headline + regimes + tiêu đề biểu đồ
    main = `<div class="mkt-note" style="margin:0 0 6px;">Đang xem nhận định cũ (${mktEsc(old.as_of)}, tạo ${mktEsc(mktFmtTime(old.generated_at))}) — chỉ đọc.</div>
      <p class="ai-headline">${mktEsc(mktAiClean(old.headline, optByUid))}</p>
      <div class="ai-regimes">${(old.regimes || []).map(r => `<div class="ai-card"><div class="ai-card-top"><h5>${mktEsc(r.area)}</h5><span class="ai-stance ${MKT_AI_STANCE[r.stance] || 's-neutral'}">${mktEsc(r.stance)}</span></div></div>`).join('')}</div>
      <div class="ai-h">Biểu đồ khi đó</div><ul class="ai-list">${(old.chart_titles || []).map(t => `<li>${mktEsc(t)}</li>`).join('')}</ul>`;
  } else {
    items = mktAiItems(ai, optByUid);
    main = `<p class="ai-headline">${mktEsc(mktAiClean(ai.headline, optByUid))}${ai.headline_flag ? mktAiFlag({ flag: ai.headline_flag }) : ''}</p>
      ${renderMktAiRegimes(ai.regimes, optByUid)}
      ${(ai.changes_vs_previous || []).length ? `<div class="ai-h">So với nhận định trước</div><ul class="ai-list">${ai.changes_vs_previous.map(t => `<li>${mktEsc(mktAiClean(t, optByUid))}</li>`).join('')}</ul>` : ''}
      <div class="ai-h">Điểm nổi bật</div><div data-aicharts></div>`;
  }
  box.innerHTML = `
    <details class="table-panel ai-box" ${mktState.aiUi.open ? 'open' : ''}>
      <summary><span class="ai-title">Nhận định AI</span><span class="ai-meta">${meta}</span></summary>
      ${hist.length > 1 ? `<div class="ai-old"><label for="mktAiOld" class="mkt-note" style="margin:0;">Xem nhận định cũ</label>
        <select id="mktAiOld" class="mkt-input">
          <option value="latest"${!viewingOld ? ' selected' : ''}>Mới nhất (${mktEsc(ai.as_of || '')})</option>
          ${hist.filter(h => h.generated_at !== ai.generated_at).map(h => `<option value="${mktEsc(h.as_of)}"${viewingOld && old.as_of === h.as_of ? ' selected' : ''}>${mktEsc(h.as_of)} — ${mktEsc((h.headline || '').slice(0, 60))}</option>`).join('')}
        </select></div>` : ''}
      ${main}
      ${caveats.length ? `<details class="ai-caveat"><summary>Lưu ý về dữ liệu (${caveats.length})</summary><ul>${caveats.map(t => `<li>${cavLine(t)}</li>`).join('')}</ul>
        ${detail.length ? `<details class="ai-caveat sub"><summary>Chi tiết kiểm tra dữ liệu (${detail.length})</summary>${mktAiGroupLines(detail, cavLine)}</details>` : ''}</details>` : ''}
      <div class="ai-foot">Do AI sinh từ bảng thống kê; không phải khuyến nghị đầu tư.</div>
    </details>`;
  const det = box.querySelector('details.ai-box');
  det.addEventListener('toggle', e => { if (e.target === det) mktState.aiUi.open = det.open; });
  const sel = box.querySelector('#mktAiOld');
  if (sel) sel.addEventListener('change', () => { mktState.aiUi.view = sel.value; renderMktAi(box, optByUid, body); });
  if (!viewingOld) renderMktAiCharts(box, items, optByUid, body);
}

// Vẽ MỘT biểu đồ vĩ mô từ {selected, range, rebase}. Dùng chung cho khung thủ công và khối "AI gợi ý"; không ghi gì ra storage.
async function mktBuildMacroChart(mc, chartBox, msgBox, optByUid, legendBox) {
  const LWC = window.LightweightCharts;
  const now = new Date();
  if (!chartBox || !msgBox) return;
  if (!mc.selected.length) {
    msgBox.textContent = 'Bấm "Chọn chỉ tiêu" ở trên để thêm chuỗi vào biểu đồ.';
    return;
  }
  msgBox.textContent = 'Đang tải dữ liệu chuỗi…';
  const seq = chartBox._seq = (chartBox._seq || 0) + 1;   // đổi khung thời gian liên tục: chỉ lượt mới nhất được vẽ

  const rebase = !!mc.rebase;
  let errText = '';
  let anyTransformed = false;
  const resolved = [];
  for (let ci = 0; ci < mc.selected.length; ci++) {
    const sel = mc.selected[ci];
    const o = optByUid.get(mktSelUid(sel));
    const tf = rebase ? 'raw' : mktTfOf(sel, o);   // chuẩn hoá = 100 luôn dùng giá trị gốc
    let label = '', unit = '', pts = null;
    if (sel.source === 'fred' || sel.source === 'derived') {
      const s = sel.source === 'fred' ? mktState.fred?.series?.[sel.id] : mktState.derived?.series?.[sel.id];
      if (!s) continue;
      pts = (s.data || []).filter(p => p && p[0] && p[1] != null && Number.isFinite(Number(p[1]))).map(p => ({ time: p[0], value: Number(p[1]) }));
      label = o ? o.name : s.name; unit = s.unit || '';
    } else {
      const cacheKey = `${sel.key}:${o?.api_group || 'vi_mo'}`;
      let doc = mktState.macroCache[cacheKey];
      const stored = mktState.wichart?.keys?.[cacheKey];
      if (!doc && stored && Array.isArray(stored.series) && stored.series.length) {
        // Dữ liệu đã lưu trong repo: dạng [ngày VN, giá trị gốc]. Đổi về dạng epoch như API để dùng chung đoạn vẽ bên dưới.
        doc = { chart: { series: stored.series.map(s => ({ data: (s.data || []).map(p => [Date.parse(p[0] + 'T12:00:00+07:00'), p[1]]) })) } };
        mktState.macroCache[cacheKey] = doc;
      }
      if (!doc) {
        const url = o?.api_group === 'hang_hoa'
          ? `https://api.wichart.vn/vietnambiz/vi-mo?key=hang_hoa&name=${encodeURIComponent(sel.key)}`
          : `https://api.wichart.vn/vietnambiz/vi-mo?name=${encodeURIComponent(sel.key)}`;
        try {
          doc = await mktFetchJson(url);
          mktState.macroCache[cacheKey] = doc;
        } catch (e) {
          errText += ` Lỗi tải WiChart (${sel.key}): ${e.message}.`;
        }
      }
      if (doc && doc.chart && Array.isArray(doc.chart.series)) {
        const sr = doc.chart.series[sel.idx] || doc.chart.series[0];
        const scale = o?.scale || 1;
        const map = new Map();
        for (const pt of (sr?.data || [])) {
          if (!Array.isArray(pt) || pt[1] == null || !Number.isFinite(Number(pt[1]))) continue;
          const dStr = mktEpochToVnDate(pt[0]);
          if (dStr) map.set(dStr, Number(pt[1]) * scale);
        }
        pts = Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0])).map(([time, value]) => ({ time, value }));
        label = o?.name || sel.key; unit = o?.unit || '';
      }
    }
    if (!pts) continue;
    if (tf !== 'raw') anyTransformed = true;
    resolved.push({ ci, label, unit: mktUnitAfter(unit, tf), points: mktTransformSeries(pts, tf) });
  }
  if (seq !== chartBox._seq || mktState.subTab !== 'macro' || !chartBox.isConnected) return;

  const fmtLocalDate = (y, m, d) => `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  let cutoff = '1900-01-01';
  if (mc.range === '1Y') cutoff = fmtLocalDate(now.getFullYear() - 1, now.getMonth() + 1, now.getDate());
  else if (mc.range === '3Y') cutoff = fmtLocalDate(now.getFullYear() - 3, now.getMonth() + 1, now.getDate());
  else if (mc.range === '5Y') cutoff = fmtLocalDate(now.getFullYear() - 5, now.getMonth() + 1, now.getDate());

  const units = Array.from(new Set(resolved.map(r => r.unit).filter(Boolean)));
  const dualAxis = !rebase && units.length === 2;
  if (chartBox._lwc) {            // dựng lại (đổi khung thời gian): gỡ biểu đồ cũ trước
    const k = mktState.charts.indexOf(chartBox._lwc);
    if (k >= 0) mktState.charts.splice(k, 1);
    try { chartBox._lwc.remove(); } catch {}
    chartBox._lwc = null;
  }
  // Từ 3 đơn vị trở lên: mỗi đơn vị một khung riêng, chung trục thời gian
  const paneUnits = !rebase && units.length > 2 ? Array.from(new Set(resolved.map(r => r.unit))) : null;
  chartBox.style.height = paneUnits ? `${paneUnits.length * 170}px` : '';
  if (!LWC) { msgBox.textContent = 'Chưa tải được thư viện biểu đồ.'; return; }
  let chart;
  try {
    chart = LWC.createChart(chartBox, baseChartOptions({
      leftPriceScale: { visible: dualAxis, borderColor: CHART_THEME.border },
    }));
  } catch (e) {
    msgBox.textContent = 'Không khởi tạo được biểu đồ: ' + (e?.message || e);
    return;
  }
  chartBox._lwc = chart;
  mktState.charts.push(chart);

  const legend = [];
  const lgSeries = [];
  mktState.lgOff = mktState.lgOff || {};                 // trạng thái ẩn/hiện đường: chỉ nhớ trong bộ nhớ, không ghi localStorage
  const lgKey = mc.id || chartBox.id;
  const lgOff = mktState.lgOff[lgKey] = mktState.lgOff[lgKey] || {};
  let spanFrom = '', spanTo = '';
  resolved.forEach(r => {
    let pts = r.points.filter(p => p.time >= cutoff);
    if (!pts.length) return;
    if (rebase) {
      const baseV = (pts.find(p => p.value !== 0) || {}).value;
      if (!baseV) return;
      pts = pts.map(p => ({ time: p.time, value: (p.value / baseV) * 100 }));
    }
    const lastV = pts[pts.length - 1].value;
    if (!spanFrom || pts[0].time < spanFrom) spanFrom = pts[0].time;
    if (!spanTo || pts[pts.length - 1].time > spanTo) spanTo = pts[pts.length - 1].time;
    const uidKey = mktSelUid(mc.selected[r.ci]);
    legend.push({
      uid: uidKey, color: MKT_PALETTE[r.ci % MKT_PALETTE.length], name: r.label,
      unit: rebase ? '' : r.unit, axis: dualAxis ? (r.unit !== units[0] ? 'trục trái' : 'trục phải') : '',
      val: rebase ? `${lastV - 100 >= 0 ? '+' : ''}${mktAiFmt(lastV - 100)}%` : mktAiFmt(lastV),
    });
    const scaleId = dualAxis && r.unit !== units[0] ? 'left' : 'right';
    const sr = chart.addSeries(LWC.LineSeries, { color: MKT_PALETTE[r.ci % MKT_PALETTE.length], lineWidth: 2, priceScaleId: scaleId, title: rebase ? '' : r.unit, visible: !lgOff[uidKey] }, paneUnits ? paneUnits.indexOf(r.unit) : 0);
    sr.setData(pts);
    lgSeries.push(sr);
  });
  chart.timeScale().fitContent();

  if (legendBox) {                // chú thích: màu đường = chỉ số nào, giá trị mới nhất, khoảng thời gian đang xem
    const my = t => `${t.slice(5, 7)}/${t.slice(0, 4)}`;
    legendBox.innerHTML = legend.map((l, k) => `<button type="button" class="ai-lg${lgOff[l.uid] ? ' off' : ''}" data-lgi="${k}" aria-pressed="${!lgOff[l.uid]}"><i style="background:${l.color}"></i>${mktEsc(l.name)}${l.unit || l.axis ? ` <small>(${mktEsc([l.unit, l.axis].filter(Boolean).join(', '))})</small>` : ''}<b>${mktEsc(l.val)}</b></button>`).join('')
      + (spanFrom ? `<span class="ai-span">${my(spanFrom)} – ${my(spanTo)}</span>` : '');
    legendBox._toggle = k => {      // bấm tên đường: ẩn đường đó, bấm lại: hiện lại
      const l = legend[k], sr = lgSeries[k];
      if (!l || !sr) return;
      lgOff[l.uid] = !lgOff[l.uid];
      sr.applyOptions({ visible: !lgOff[l.uid] });
      const btn = legendBox.querySelector(`[data-lgi="${k}"]`);
      if (btn) { btn.classList.toggle('off', !!lgOff[l.uid]); btn.setAttribute('aria-pressed', String(!lgOff[l.uid])); }
    };
    if (!legendBox._lgBound) {
      legendBox._lgBound = true;
      legendBox.addEventListener('click', e => {
        const b = e.target.closest && e.target.closest('[data-lgi]');
        if (b && legendBox._toggle) legendBox._toggle(Number(b.dataset.lgi));
      });
    }
  }

  let note = '';
  if (rebase) note = 'Chế độ chuẩn hoá: mọi chuỗi (giá trị gốc) quy về 100 tại điểm đầu của khoảng thời gian đang chọn, dùng chung một trục.';
  else if (dualAxis) note = `Đang dùng trục kép (trục phải: ${units[0]}; trục trái: ${units[1]}).`;
  else if (units.length > 2) note = `${units.length} đơn vị khác nhau nên mỗi đơn vị được vẽ ở một khung riêng.`;
  if (anyTransformed) note += ' % YoY = thay đổi so với cùng kỳ năm trước; Δ 1 năm = chênh lệch tuyệt đối so với năm trước.';
  msgBox.textContent = (note + errText).trim();
}

