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
console.log('PASSED');
