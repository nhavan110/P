import assert from 'node:assert/strict';
import fs from 'node:fs';

// Nạp trực tiếp assets/js/chart/indicators.js để kiểm tra đúng mã chạy trên trình duyệt
const src = fs.readFileSync(new URL('../assets/js/chart/indicators.js', import.meta.url), 'utf8');

const fn = new Function(`${src}; return { calcSMA, calcEMA, calcRSIWilder, calcMACD };`);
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

// 5. Test chịu lỗi khi có null / NaN ở giữa chuỗi (không làm hỏng toàn bộ phần sau)
const dirty = [10, 20, 30, null, 50, NaN, 70, 80, 90, 100];
const smaD = calcSMA(dirty, 3);
assert.equal(smaD[2], 20);
assert.equal(smaD[3], null);
assert.equal(smaD[4], null);
assert.equal(smaD[5], null);
assert.equal(smaD[6], null);
assert.equal(smaD[7], null);
assert.equal(smaD[8], 80);
assert.equal(smaD[9], 90);

const emaD = calcEMA(dirty, 3);
assert.equal(emaD[2], 20);
assert.equal(emaD[3], null);
assert.ok(Number.isFinite(emaD[4]), 'EMA hồi phục sau null');
assert.equal(emaD[5], null);
assert.ok(Number.isFinite(emaD[6]) && Number.isFinite(emaD[9]), 'EMA hồi phục sau NaN');

const rsiDirty = [100, 102, 104, null, 106, 108, NaN, 110, 112, 114, 116, 118, 120, 122, 124, 126, 128, 130, 132, 134];
const rsiD = calcRSIWilder(rsiDirty, 14);
assert.equal(rsiD[3], null);
assert.equal(rsiD[6], null);
assert.equal(rsiD[rsiD.length - 1], 100);

const macdDirty = Array.from({ length: 45 }, (_, i) => (i === 15 ? null : i === 30 ? NaN : 100 + i * 2));
const macdD = calcMACD(macdDirty, 12, 26, 9);
assert.equal(macdD.macd[15], null);
assert.equal(macdD.macd[30], null);
assert.ok(Number.isFinite(macdD.macd[44]) && Number.isFinite(macdD.signal[44]) && Number.isFinite(macdD.hist[44]), 'MACD hồi phục sau null/NaN');

console.log('ALL INDICATOR TESTS PASSED');
