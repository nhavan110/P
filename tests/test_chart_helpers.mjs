import assert from 'node:assert/strict';
import fs from 'node:fs';

// Kiểm thử các hàm thuần trong assets/js/chart/stock-chart.js: ghép giá trực tiếp & định dạng ngày vi-VN
const src = fs.readFileSync(new URL('../assets/js/chart/stock-chart.js', import.meta.url), 'utf8');

function extractFunc(name) {
  const idx = src.indexOf(`function ${name}(`);
  if (idx < 0) throw new Error(`Không tìm thấy hàm ${name}`);
  let depth = 0;
  let inBrace = false;
  for (let i = idx; i < src.length; i++) {
    const ch = src[i];
    if (ch === '{') { depth++; inBrace = true; }
    else if (ch === '}') {
      depth--;
      if (inBrace && depth === 0) return src.slice(idx, i + 1);
    }
  }
  throw new Error(`Không tìm thấy dấu đóng của ${name}`);
}

const { mktMergeLiveBars, mktFmtDateVi, mktFmtTickVi } = new Function(
  `${extractFunc('mktFmtDateVi')}\n${extractFunc('mktFmtTickVi')}\n${extractFunc('mktMergeLiveBars')}\nreturn { mktMergeLiveBars, mktFmtDateVi, mktFmtTickVi };`
)();

// 1. Nối thêm phiên mới khi hệ số giá khớp nhau (ratio = 1)
{
  const fileBars = [
    { date: '2026-12-25', open: 10000, high: 10500, low: 9900, close: 10200, volume: 1000 },
    { date: '2026-12-28', open: 10200, high: 10600, low: 10100, close: 10400, volume: 1200 },
  ];
  const liveBars = [
    { date: '2026-12-28', open: 10200, high: 10600, low: 10100, close: 10400, volume: 1200 },
    { date: '2026-12-29', open: 10400, high: 10800, low: 10300, close: 10700, volume: 1500 },
  ];
  const res = mktMergeLiveBars(fileBars, liveBars);
  assert.equal(res.added, 1);
  assert.equal(res.ratio, 1);
  assert.equal(res.bars.length, 3);
  assert.deepEqual(res.bars[2], liveBars[1]);
}

// 2. Quy đổi hệ số khi giá điều chỉnh của Worker lệch với file (vd file chia đôi so với Worker)
{
  const fileBars = [
    { date: '2026-12-25', open: 50000, high: 52000, low: 49000, close: 50000, volume: 1000 },
    { date: '2026-12-28', open: 50000, high: 53000, low: 50000, close: 52000, volume: 1200 },
  ];
  const liveBars = [
    { date: '2026-12-25', open: 100000, high: 104000, low: 98000, close: 100000, volume: 1000 },
    { date: '2026-12-28', open: 100000, high: 106000, low: 100000, close: 104000, volume: 1200 },
    { date: '2026-12-29', open: 104000, high: 108000, low: 102000, close: 106000, volume: 1500 },
  ];
  const res = mktMergeLiveBars(fileBars, liveBars);
  assert.equal(res.added, 1);
  assert.equal(res.ratio, 0.5);
  assert.equal(res.bars[2].open, 52000);
  assert.equal(res.bars[2].high, 54000);
  assert.equal(res.bars[2].low, 51000);
  assert.equal(res.bars[2].close, 53000);
  assert.equal(res.bars[2].volume, 1500);
}

// 3. Không thêm nếu không có phiên mới hơn; lọc trùng ngày
{
  const fileBars = [{ date: '2026-12-28', open: 10, high: 10, low: 10, close: 10, volume: 1 }];
  assert.equal(mktMergeLiveBars(fileBars, [{ date: '2026-12-28', open: 10, high: 10, low: 10, close: 10, volume: 1 }]).added, 0);
  const dup = mktMergeLiveBars(fileBars, [
    { date: '2026-12-29', open: 11, high: 11, low: 11, close: 11, volume: 2 },
    { date: '2026-12-29', open: 12, high: 12, low: 12, close: 12, volume: 3 },
  ]);
  assert.equal(dup.added, 1);
}

// 4. Định dạng ngày dd/mm/yyyy
assert.equal(mktFmtDateVi('2026-12-29'), '29/12/2026');
assert.equal(mktFmtDateVi({ year: 2026, month: 1, day: 5 }), '05/01/2026');
assert.equal(mktFmtDateVi(Date.UTC(2026, 11, 29) / 1000), '29/12/2026');
assert.equal(mktFmtTickVi('2026-12-29', 0), '2026');
assert.equal(mktFmtTickVi('2026-12-29', 1), '12/2026');
assert.equal(mktFmtTickVi('2026-12-29', 2), '29/12');

console.log('ALL CHART HELPER TESTS PASSED');
