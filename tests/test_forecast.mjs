// Kiểm thử offline logic dự phóng: node tests/test_forecast.mjs
import fs from 'fs';
import assert from 'assert';
const src = fs.readFileSync(new URL('../assets/js/forecast.js', import.meta.url), 'utf8');
const { fcBookedDivs, fcRatioOk } = new Function(src + '; return { fcBookedDivs, fcRatioOk };')();
const q = (y, n, eq, np) => [`${y}-${n}`, { y, q: n, eq, np, mi: 0, cap: 10000 }];   // 1 cp
const evs = [{ ex: '2026-07-01', vps: 100 }, { ex: '2026-10-07', vps: 100 }];
// Cả 2 đợt đã ghi sổ ở Q2
assert.strictEqual(fcBookedDivs(new Map([q(2026, 1, 1000, 50), q(2026, 2, 900, 100)]), evs, 2026).size, 2);
// Chỉ đợt đầu
assert.deepStrictEqual([...fcBookedDivs(new Map([q(2026, 1, 1000, 50), q(2026, 2, 1000, 100)]), evs, 2026)], ['2026-07-01|100']);
// Không hụt -> chưa ghi sổ
assert.strictEqual(fcBookedDivs(new Map([q(2026, 1, 1000, 50), q(2026, 2, 1100, 100)]), evs, 2026).size, 0);
assert.ok(fcRatioOk(8, 10) && !fcRatioOk(-9, 3) && !fcRatioOk(8, -1));

// Bảng 1 (cột năm KH) phải khớp cột Q4 bảng 2 ở mọi cách tính
const { fcAnalyze } = new Function('mktFmtNum', src + '; return { fcAnalyze };')(String);
const fin = [];
for (const y of [2023, 2024, 2025, 2026]) for (const n of [1, 2, 3, 4]) {
  if (y === 2026 && n === 4) continue;
  const i = (y - 2023) * 4 + n;
  fin.push({ y, q: n, rev: 1000e9 + i * 20e9, pbt: 125e9 + i * 3e9, npt: 100e9 + i * 2e9, np: 90e9 + i * 2e9, eq: 3000e9 + i * 90e9, mi: 100e9, cap: 1000e9 });
}
const doc = { fin, meta: { fields: { rev: 'x' } } };
const ai = { year: 2026, np_ty: 700, basis: 'est' };
for (const mode of ['geo', 'plan', 'ai', 'manual']) {
  const a = fcAnalyze(doc, [{ y: 2026, pbt: 900e9, np: 650e9 }], null, { cols: { 4: { mode, ttm: mode === 'manual' ? 800 : null } } }, ai);
  const c = a.qCols.at(-1), y = a.yearCol;
  assert.strictEqual(y.mode, mode);
  assert.deepStrictEqual([y.np, y.eq, y.mi, y.rev], [c.ttm, c.eq, c.mi, c.rev]);
  assert.ok(Math.abs(y.eqInc - (y.eq - 4080e9) / y.np) < 1e-9);
  assert.ok(y.pbt > 0 && y.npt > 0);
  console.log(mode, ...[y.rev, y.pbt, y.npt, y.np, y.eq, y.mi].map(v => Math.round(v / 1e9)), (y.eqInc * 100).toFixed(1) + '%');
}

// fcCalcRatios: khi mi/eq nhảy ngưỡng ở đúng quý gần nhất (chỉ 1 quý sau cutIdx), KHÔNG chuyển sang dùng 1 quý đơn lẻ
const { fcCalcRatios } = new Function(src + '; return { fcCalcRatios };')();
const fm1 = new Map();
for (const y of [2024, 2025]) for (const n of [1, 2, 3, 4]) {
  fm1.set(`${y}-${n}`, { y, q: n, rev: 1000, pbt: 200, npt: 160, np: 120, eq: 1000, mi: 150, cap: 500 }); // mi/eq = 15%, np/pbt = 0.6, np/npt = 0.75
}
fm1.set('2026-1', { y: 2026, q: 1, rev: 1000, pbt: 200, npt: 160, np: 150, eq: 1000, mi: 30, cap: 500 }); // nhảy mi/eq = 3%
const r1 = fcCalcRatios(fm1, [], 2026, 6);
assert.strictEqual(r1.shifted, true);
assert.strictEqual(r1.npToPbt.unit, 'năm');
assert.strictEqual(r1.npToNpt.unit, 'năm');
assert.strictEqual(r1.miRatio.unit, 'năm');
// Thêm quý thứ 2 sau mốc đổi cấu trúc → chuyển sang dùng trung vị quý
fm1.set('2026-2', { y: 2026, q: 2, rev: 1000, pbt: 200, npt: 160, np: 152, eq: 1000, mi: 32, cap: 500 });
const r2 = fcCalcRatios(fm1, [], 2026, 6);
assert.strictEqual(r2.npToPbt.unit, 'quý');
assert.strictEqual(r2.npToNpt.unit, 'quý');
assert.strictEqual(r2.miRatio.unit, 'quý');
console.log('PASSED');
