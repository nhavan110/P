import assert from 'node:assert/strict';
import fs from 'node:fs';

// Kiểm thử đồng bộ danh sách theo dõi (mktSyncWatchlist) trực tiếp từ assets/js/market.js
const src = fs.readFileSync(new URL('../assets/js/market.js', import.meta.url), 'utf8');

function extractFunc(name) {
  const start = src.indexOf(`function ${name}(`);
  const asyncStart = src.indexOf(`async function ${name}(`);
  const idx = asyncStart >= 0 && (start < 0 || asyncStart < start) ? asyncStart : start;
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

function makeEnv({ initialLocal = [], initialMeta = null, server = { tickers: [], updatedAt: null }, offline = false } = {}) {
  const store = new Map();
  store.set('ptv1.watchlist', JSON.stringify(initialLocal));
  if (initialMeta) store.set('ptv1.watchlistMeta', JSON.stringify(initialMeta));

  const localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
  };
  const mktState = {
    watchlist: [...initialLocal],
    syncStatus: { kind: 'warn', text: '' },
  };
  const requests = [];
  const mktFetchJson = async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    const body = opts.body ? JSON.parse(opts.body) : null;
    requests.push({ url, method, body });
    if (offline) throw new Error('Network offline');
    if (method === 'PUT') {
      server.tickers = [...body.tickers];
      server.updatedAt = Number(body.updatedAt) || Date.now();
      return { ok: true, tickers: [...server.tickers], updatedAt: server.updatedAt };
    }
    return { ok: true, tickers: [...server.tickers], updatedAt: server.updatedAt };
  };

  const parts = [
    "const PREFS_KEY_WATCHLIST = 'ptv1.watchlist';",
    "const PREFS_KEY_WATCHLIST_META = 'ptv1.watchlistMeta';",
    "const mktWorkerBase = () => 'https://worker.test';",
    "const mktSecret = () => '1234';",
  ];
  for (const fn of ['mktSaveWatchlistLocal', 'mktLoadWatchlistMeta', 'mktSaveWatchlistMeta', 'mktSyncWatchlist']) {
    try { parts.push(extractFunc(fn)); } catch {}
  }

  const factory = new Function('localStorage', 'mktState', 'mktFetchJson', `${parts.join('\n')}\nreturn { mktSyncWatchlist, mktSaveWatchlistLocal };`);
  return { ...factory(localStorage, mktState, mktFetchJson), mktState, store, server, requests };
}

// Kịch bản 1: Thiết bị A xoá 'HPG' (server có ['FPT'], updatedAt = 2000).
// Thiết bị B đang giữ bản cũ ['FPT', 'HPG'] (synced, updatedAt = 1000, dirty = false).
// Kỳ vọng: B kéo về đúng ['FPT'], KHÔNG đẩy 'HPG' ngược lên server.
{
  const server = { tickers: ['FPT'], updatedAt: 2000 };
  const devB = makeEnv({
    initialLocal: ['FPT', 'HPG'],
    initialMeta: { updatedAt: 1000, dirty: false, synced: true },
    server,
  });
  await devB.mktSyncWatchlist('pull');
  assert.deepEqual(devB.mktState.watchlist, ['FPT'], 'Thiết bị B phải xoá HPG theo server');
  assert.deepEqual(server.tickers, ['FPT'], 'Không được đẩy HPG ngược lên server');
  assert.equal(devB.requests.filter(r => r.method === 'PUT').length, 0, 'Không được gọi PUT khi server mới hơn');
}

// Kịch bản 2: Thiết bị A đổi thứ tự thành ['TCB', 'FPT'] (updatedAt = 3000).
// Thiết bị B đang có ['FPT', 'TCB'] (updatedAt = 2000).
{
  const server = { tickers: ['TCB', 'FPT'], updatedAt: 3000 };
  const devB = makeEnv({
    initialLocal: ['FPT', 'TCB'],
    initialMeta: { updatedAt: 2000, dirty: false, synced: true },
    server,
  });
  await devB.mktSyncWatchlist('pull');
  assert.deepEqual(devB.mktState.watchlist, ['TCB', 'FPT'], 'Thứ tự trên thiết bị B phải khớp server');
}

// Kịch bản 3: Thiết bị A xoá hết danh sách (server có [], updatedAt = 4000).
{
  const server = { tickers: [], updatedAt: 4000 };
  const devB = makeEnv({
    initialLocal: ['FPT'],
    initialMeta: { updatedAt: 3000, dirty: false, synced: true },
    server,
  });
  await devB.mktSyncWatchlist('pull');
  assert.deepEqual(devB.mktState.watchlist, [], 'Xoá hết trên A phải đồng bộ sang B');
  assert.deepEqual(server.tickers, [], 'Server phải vẫn rỗng');
}

// Kịch bản 4: Thiết bị B sửa offline (dirty: true, updatedAt: 5000 > server updatedAt: 4000).
// Khi có mạng trở lại, B đẩy bản offline lên server.
{
  const server = { tickers: ['FPT', 'HPG'], updatedAt: 4000 };
  const devB = makeEnv({
    initialLocal: ['HPG'],
    initialMeta: { updatedAt: 5000, dirty: true, synced: true },
    server,
  });
  await devB.mktSyncWatchlist('pull');
  assert.deepEqual(devB.mktState.watchlist, ['HPG']);
  assert.deepEqual(server.tickers, ['HPG'], 'Bản offline mới hơn phải thắng');
  const meta = JSON.parse(devB.store.get('ptv1.watchlistMeta'));
  assert.equal(meta.dirty, false);
}

// Kịch bản 5: Thiết bị B sửa offline nhưng cũ hơn (dirty: true, updatedAt: 3500 < server updatedAt: 4000).
{
  const server = { tickers: ['VCB'], updatedAt: 4000 };
  const devB = makeEnv({
    initialLocal: ['HPG'],
    initialMeta: { updatedAt: 3500, dirty: true, synced: true },
    server,
  });
  await devB.mktSyncWatchlist('pull');
  assert.deepEqual(devB.mktState.watchlist, ['VCB'], 'Server mới hơn phải thắng bản offline cũ');
  assert.deepEqual(server.tickers, ['VCB']);
}

// Kịch bản 6: Lần đồng bộ đầu tiên (chưa từng sync, không có meta) — KHÔNG được làm mất mã nào.
{
  const server = { tickers: ['FPT', 'VCB'], updatedAt: 1000 };
  const devNew = makeEnv({
    initialLocal: ['HPG', 'FPT'],
    initialMeta: null,
    server,
  });
  await devNew.mktSyncWatchlist('pull');
  assert.deepEqual(devNew.mktState.watchlist, ['FPT', 'VCB', 'HPG'], 'Lần sync đầu phải gộp không mất mã nào');
  assert.deepEqual(server.tickers, ['FPT', 'VCB', 'HPG'], 'Server cũng được cập nhật bản gộp');
  const meta = JSON.parse(devNew.store.get('ptv1.watchlistMeta'));
  assert.equal(meta.synced, true);
  assert.equal(meta.dirty, false);
}

console.log('ALL WATCHLIST SYNC TESTS PASSED');
