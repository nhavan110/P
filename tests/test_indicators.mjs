import assert from 'node:assert/strict';
import fs from 'node:fs';

// Trích trực tiếp 4 hàm chỉ báo từ index.html để kiểm tra đúng mã chạy trên trình duyệt
const html = fs.readFileSync(new URL('../assets/js/market.js', import.meta.url), 'utf8');
const match = html.match(/\/\/ ── Công thức chỉ báo kỹ thuật thuần JS ──([\s\S]*?)async function mktSyncWatchlist/);
assert.ok(match, 'Không tìm thấy khối hàm chỉ báo trong index.html');

const fn = new Function(`${match[1]}; return { calcSMA, calcEMA, calcRSIWilder, calcMACD };`);
const { calcSMA, calcEMA, calcRSIWilder, calcMACD } = fn();

// 1. Test SMA(3) trên [10, 20, 30, 40, 50]
const sma = calcSMA([10, 20, 30, 40, 50], 3);
assert.deepEqual(sma, [null, null, 20, 30, 40]);

// 2. Test EMA(3) trên [10, 20, 30, 40] (k = 2/(3+1) = 0.5)
const ema = calcEMA([10, 20, 30, 40], 3);
assert.equal(ema[0], null);
assert.equal(ema[1], null);
assert.equal(ema[2], 20);
assert.equal(ema[3], 30); // (40 - 20)*0.5 + 20 = 30

// 3. Test RSI(14) Wilder: chuỗi tăng liên tục -> RSI = 100
const up = Array.from({ length: 20 }, (_, i) => 100 + i);
const rsiUp = calcRSIWilder(up, 14);
assert.equal(rsiUp[13], null);
assert.equal(rsiUp[14], 100);
assert.equal(rsiUp[19], 100);

// Test RSI(14) Wilder: chuỗi giảm liên tục -> RSI = 0
const down = Array.from({ length: 20 }, (_, i) => 100 - i);
const rsiDown = calcRSIWilder(down, 14);
assert.equal(rsiDown[14], 0);

// 4. Test MACD(12, 26, 9) trên 40 phiên tăng đều
const series = Array.from({ length: 40 }, (_, i) => 100 + i * 2);
const { macd, signal, hist } = calcMACD(series, 12, 26, 9);
assert.equal(macd[24], null);
assert.ok(macd[25] > 0, 'MACD phải dương khi giá tăng đều');
assert.equal(signal[32], null);
assert.ok(signal[33] !== null && hist[33] !== null, 'Signal & Hist bắt đầu từ index 33 (25 + 8)');

console.log('ALL INDICATOR TESTS PASSED');
