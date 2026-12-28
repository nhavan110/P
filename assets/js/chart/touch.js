// ── Cử chỉ cảm ứng dùng chung trên điện thoại (nạp sau drawings.js) ──
// Điện thoại không có sự kiện "dblclick" (iOS không bắn, Android chỉ bắn khi cho zoom đúp) → tự nhận diện chạm 2 lần
// rồi phát ra 1 sự kiện dblclick tại đúng điểm chạm, để mọi chỗ đang dùng nhấn đúp (đổi màu nét vẽ, đường giá, chỉ báo, so sánh) chạy được bằng ngón tay.
function mktEnableDoubleTap(box) {
  if (box.__dtap) return;
  box.__dtap = true;
  let lastDblAt = -Infinity, lastTap = null, startT = null;
  // chặn bản thứ hai nếu cả sự kiện thật lẫn sự kiện giả cùng bắn (tránh mở bảng màu 2 lần)
  box.addEventListener('dblclick', ev => {
    const now = performance.now();
    if (now - lastDblAt < 700) { ev.stopImmediatePropagation(); ev.stopPropagation(); return; }
    lastDblAt = now;
  }, true);
  box.addEventListener('touchstart', ev => {
    startT = ev.touches.length === 1 ? { x: ev.touches[0].clientX, y: ev.touches[0].clientY, t: performance.now() } : null;
  }, { capture: true, passive: true });
  box.addEventListener('touchend', ev => {
    const t = ev.changedTouches[0];
    if (!startT || ev.touches.length || !t) { startT = null; return; }
    const now = performance.now();
    const isTap = now - startT.t < 300 && Math.hypot(t.clientX - startT.x, t.clientY - startT.y) < 12;
    startT = null;
    if (!isTap) { lastTap = null; return; }
    if (lastTap && now - lastTap.t < 350 && Math.hypot(t.clientX - lastTap.x, t.clientY - lastTap.y) < 30) {
      lastTap = null;
      if (ev.cancelable) ev.preventDefault();   // không để trình duyệt bắn thêm mousedown/click giả → bảng màu không bị đóng ngay
      const target = document.elementFromPoint(t.clientX, t.clientY) || box;
      target.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true, view: window, clientX: t.clientX, clientY: t.clientY }));
    } else {
      lastTap = { x: t.clientX, y: t.clientY, t: now };
    }
  }, { capture: true, passive: false });
}
