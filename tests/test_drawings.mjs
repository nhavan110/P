import assert from 'node:assert/strict';
import fs from 'node:fs';

// Nạp trực tiếp assets/js/chart/drawings.js để kiểm tra phép quy đổi nét vẽ sau cổ tức/chia tách
const src = fs.readFileSync(new URL('../assets/js/chart/drawings.js', import.meta.url), 'utf8');
const { mktMakeTimeMap, mktCloseAt, mktDrawScale, mktAttachRef, mktScaleDrawing } = new Function(
  `${src}; return { mktMakeTimeMap, mktCloseAt, mktDrawScale, mktAttachRef, mktScaleDrawing };`
)();

const dates = ['2026-01-02', '2026-01-05', '2026-01-06', '2026-01-07'];
const closesBefore = [100, 102, 104, 106];
const tm = mktMakeTimeMap(dates);
const tAnchor = Date.parse('2026-01-05T00:00:00Z');

// 1. Gắn ref cho nét vẽ cũ trên pane chính -> không dịch chuyển (scale = 1)
const oldLine = { id: 'a', type: 'trend', pane: 'main', pts: [{ t: tAnchor, p: 100 }, { t: Date.parse('2026-01-07T00:00:00Z'), p: 110 }] };
assert.equal(mktAttachRef(oldLine, closesBefore, tm), true);
assert.deepEqual(oldLine.ref, { t: tAnchor, c: 102 });
assert.equal(mktDrawScale(oldLine, closesBefore, tm), 1);
assert.equal(mktScaleDrawing(oldLine, 1), oldLine);

// 2. Sau khi chia tách 2:1 (giá lịch sử điều chỉnh giảm còn một nửa) -> scale = 0.5
const closesAfterSplit = [50, 51, 52, 53];
const scale = mktDrawScale(oldLine, closesAfterSplit, tm);
assert.equal(scale, 0.5);
const scaled = mktScaleDrawing(oldLine, scale);
assert.equal(scaled.pts[0].p, 50);
assert.equal(scaled.pts[1].p, 55);
// Không làm biến đổi bản gốc đã lưu
assert.equal(oldLine.pts[0].p, 100);
assert.equal(oldLine.pts[1].p, 110);

// 3. Sau khi chia cổ tức tiền 10% (hệ số điều chỉnh 0.9)
const closesAfterDiv = closesBefore.map(c => c * 0.9);
const divScale = mktDrawScale(oldLine, closesAfterDiv, tm);
assert.ok(Math.abs(divScale - 0.9) < 1e-12);
assert.ok(Math.abs(mktScaleDrawing(oldLine, divScale).pts[0].p - 90) < 1e-9);

// 4. Nét trên pane phụ (RSI/MACD/P/E...) KHÔNG gắn ref và KHÔNG quy đổi
const rsiLine = { id: 'b', type: 'hline', pane: 'rsi', pts: [{ t: tAnchor, p: 70 }] };
assert.equal(mktAttachRef(rsiLine, closesBefore, tm), false);
assert.equal(rsiLine.ref, undefined);
assert.equal(mktDrawScale(rsiLine, closesAfterSplit, tm), 1);

// 5. Không gắn đè ref nếu nét đã có ref
const refCopy = { ...oldLine.ref };
assert.equal(mktAttachRef(oldLine, closesAfterSplit, tm), false);
assert.deepEqual(oldLine.ref, refCopy);

// 6. mktCloseAt kẹp đúng ngày ngoài biên
assert.equal(mktCloseAt(closesBefore, tm, Date.parse('2025-12-01T00:00:00Z')), 100);
assert.equal(mktCloseAt(closesBefore, tm, Date.parse('2026-02-01T00:00:00Z')), 106);

console.log('ALL DRAWING SCALE TESTS PASSED');
