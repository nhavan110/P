# Hợp đồng dữ liệu (Data Contracts)

Schema rút gọn của 6 file JSON chính do các script Python sinh và frontend đọc tĩnh (kiểm chứng trực tiếp từ file `data/` và mã nguồn).

## 1. `data/data.json`
Nguồn: `portfolio/update_portfolio.py` · Đọc bởi: `assets/js/core.js`, `market.js`, `combo.js`.

```text
{
  summary: {
    last_updated: str, base_date: str,
    portfolio_value: float, profit_total: float, fees_total: float,
    cumulative_return: float, cumulative_return_vni: float,
    sharpe_ratio: float|null, max_drawdown: float,
    sharpe_total: float|null, max_drawdown_total: float,
    beta_total: float|null, alpha_total: float|null,
    volatility_total: float|null, correlation_total: float|null,
    xirr_total: float|null
  },
  stock_codes: list[str],
  history: list[{
    date: str, <MÃ>: float, VNINDEX: float,
    E1: float, W: float, E0: float, D: float,
    DR: float, "DR(VNI)": float, CR: float, "CR(VNI)": float,
    MR: float, YR: float, "YR(VNI)": float,
    Sharpe: float|null, MaxDrawdown: float,
    Sharpe_Total: float|null, MaxDrawdown_Total: float,
    Beta: float|null, Alpha: float|null,
    Volatility: float|null, Correlation: float|null,
    XIRR_Year: float|null, ProfitYear: float
  }],
  holdings: list[{ date: str, <MÃ>: float }],
  events: list[{
    date: str, category: str,
    stocks: dict[str, float], corp_stocks: dict[str, float],
    cash_in: float, cash_out: float
  }],
  positions: {
    as_of_date: str,
    items: list[{
      symbol: str, sector: str, qty: float, price: float,
      value: float, weight: float,
      return_year: float, return_total: float,
      avg_cost: float, cost: float, pnl: float, pnl_pct: float,
      contribution_year: float, contribution_total: float
    }]
  },
  trades: list[{
    date: str, symbol: str, side: "B"|"S", qty: float, price: float
  }]
}
```

## 2. `data/overview_ai.json`
Nguồn: `portfolio/overview_ai.py` · Đọc bởi: `assets/js/core.js`.

```text
{
  generated_at: str,       // ISO +07:00
  as_of_date: str,         // YYYY-MM-DD (phiên cuối trong data.json)
  model: str,
  hash: str,               // SHA-256 rút gọn 16 ký tự của (PROMPT_VERSION + digest)
  tone: "Tốt"|"Ổn"|"Cảnh báo",
  headline: str,
  summary: str,
  points: list[{ label: str, tone: "Tốt"|"Ổn"|"Cảnh báo", text: str }], // 3–5 phần tử (lọc tối thiểu 2)
  watch: list[str]         // tối đa 3 phần tử
}
```

## 3. `data/stocks/<MÃ>.json`
Nguồn: `market/fetch_stocks.py` + `market/stock_store.py` (có thể thêm `dup_*` từ `market/ai_events.py --apply`) · Đọc bởi: `assets/js/market.js`, `chart/stock-chart.js`, `forecast.js`, `combo.js`.

```text
{
  ticker: str,
  updated: str,            // YYYY-MM-DD
  px: {                    // các mảng song song cùng độ dài
    d: list[str],          // ngày YYYY-MM-DD
    o: list[float], h: list[float], l: list[float], c: list[float], // OHLC điều chỉnh
    r: list[float],        // giá đóng cửa thô (bất biến, dùng tính vốn hoá)
    v: list[float]         // khối lượng
  },
  fin: list[{              // mỗi phần tử = 1 phiên bản BCTC quý
    y: int, q: int, end: str, seen: str, src: str,
    np: float, npt: float, eq: float, mi: float, cap: float,
    rev: float, pbt: float, int: float, da: float,
    debt: float, cash: float, div: float
  }],
  val: {                   // cùng độ dài với px.d; null = không tính được
    pe: list[float|null], pb: list[float|null], ps: list[float|null],
    eveb: list[float|null], evs: list[float|null], dy: list[float|null]
  },
  dy_events: list[{ d: str, y: float, q: str, amt: float, rec: str, pay: str }],
  ev: list[{               // sự kiện quyền (DIV / ISS)
    id: str, tk: str, c: str, t: str,
    ex: str|null, rec: str|null, pay: str|null, pub: str|null,
    vps: float|null, r: float|null,
    dup_of?: str, dup_by?: str, dup_why?: str, dup_src?: str
  }],
  mt: list[{ id: str, tk: str, c: str, t: str, ex: str, rec: str, meet: str, pub: str }],
  ann: dict[str, { rev: float, gp: float, np: float, assets: float, equity: float, debt: float }],
  meta: {
    fields: dict, price_first: str, price_last: str,
    annual_np: dict[str, float], ev_status: str,
    fin_missing?: dict[str, str],  // "2026Q1:np" -> ngày đầu thấy nguồn trả trống
    ev_check: { checked: int, no_adjustment: list, adjustment_no_event: list },
    note: str
  }
}
```

## 4. `data/market/ai_outlook.json`
Nguồn: `market/ai_outlook.py` · Đọc bởi: `assets/js/market.js`, `market-detail.js`.

```text
{
  generated_at: str, as_of: str, data_as_of: str,
  model: str, prompt_version: str, input_hash: str,
  report: {
    ok: bool, reason: str,
    total_items: int, dropped_items: int, dropped: list,
    evidence_dropped: int, warnings: list[str], fixed: list[str],
    dropped_ratio: float
  },
  quality_lines: list[str],
  input_snapshot: dict[str, [str, float|null]], // series_id -> [last_date, last_value]
  headline: str,
  regimes: list[{
    area: "Mỹ & toàn cầu"|"Việt Nam"|"Hàng hoá",
    stance: "Thuận lợi"|"Trung tính"|"Thận trọng"|"Cảnh báo",
    summary: str,
    evidence: list[{ series_id: str, field: str, value: float }]
  }],
  highlights: list[{
    priority: float, observation: str, inference: str,
    series: list[str],
    evidence: list[{ series_id: str, field: str, value: float }]
  }],
  charts: list[{
    priority: float, title: str,
    series: list[{ id: str, tf: "raw"|"yoy"|"diff" }],
    range: "1Y"|"3Y"|"5Y"|"ALL", rebase: bool,
    observation: str, inference: str,
    tickers: list[str],
    evidence: list[{ series_id: str, field: str, value: float }]
  }],
  changes_vs_previous: list[str],
  data_caveats: list[str]
}
```

## 5. `data/news_feed.json`
Nguồn: `crawl/news_pipeline.py` · Đọc bởi: `assets/js/news.js`.

```text
{
  generated_at: str,
  timezone: str,           // "Asia/Ho_Chi_Minh"
  takeaways: list[str],    // tối đa 3 ý (rỗng nếu không có tin 24h hoặc lỗi AI)
  highlights: list[NewsItem],
  sections: list[{
    key: "ma_theo_doi"|"vn_vi_mo"|"us_macro"|"toan_cau"|"hang_hoa"|"crypto",
    title: str,
    items: list[NewsItem]
  }],
  stats: {
    candidates: int,
    models_used_for_ratings: dict[str, int],
    enrich_model: str|null,
    regex_rated: int,
    ai: bool,
    full_text: str         // vd "18/25"
  }
}

NewsItem = {
  id: str, stars: int, section: str, title: str,
  source: str, time: str, url: str, ctx: str,
  tickers: list[str], n_sources: int
}
```

## 6. `data/companies.json`
Nguồn: `portfolio/fetch_company_financials.py` · Đọc bởi: `assets/js/company.js`, `market.js`.

```text
{
  generated_at: str,
  companies: dict[str, {   // key là mã CK viết hoa, vd "FPT"
    file_name: str,
    sheets: list[{
      name: str,           // vd "balance_sheet"
      rows: list[list]     // hàng 0 là header (vd ["item", "2018", "2019", ...]); các hàng sau là dữ liệu
    }]
  }]
}
```
