'use strict';
// 后端闸门：有没有凭证决定「写本地」还是「写服务端」。
// 这条规则一破，未登录访客会整站 401、已登录老师的数据又不会同步，两种都很难在线上发现。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(require('node:path').join(__dirname, '../assets/platform.js'), 'utf8');

function fakeStorage(init) {
  const data = new Map(Object.entries(init || {}));
  return {
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    key: (i) => Array.from(data.keys())[i] ?? null,
    get length() { return data.size; },
    dump: () => Object.fromEntries(data),
  };
}

function load(opts) {
  const o = opts || {};
  const local = fakeStorage(o.local);
  const session = fakeStorage();
  const mirrorSets = [];
  let uploaded = 0;
  const api = {
    hasToken: () => !!o.token,
    uploadLocal: async () => { uploaded += 1; return { pushed: 0, skipped: 0 }; },
    localStorage: () => ({
      getItem: () => null,
      setItem: (k, v) => { mirrorSets.push([k, v]); },
      removeItem: (k) => { mirrorSets.push([k, null]); },
    }),
  };
  const doc = {
    hidden: false,
    querySelector: (sel) => (String(sel).includes('siyue-backend')
      ? (o.meta ? { content: 'api' } : null)
      : { content: 'A' }),
    documentElement: { setAttribute() {}, removeAttribute() {} },
    addEventListener() {},
  };
  const win = {
    document: doc,
    localStorage: local,
    sessionStorage: session,
    crypto: require('node:crypto').webcrypto,
    location: { search: o.search || '', reload() {} },
    addEventListener() {},
    setInterval() {},
    clearTimeout() {},
    setTimeout() {},
    fetch: async (url) => (url.includes('session')
      ? { ok: true, status: 200, json: async () => ({ userKey: 'A' }) }
      : { ok: true, status: 204 }),
  };
  if (o.client !== false) win.SiyueApi = api;
  vm.runInNewContext(code, { window: win });
  return { win, local, mirrorSets, uploaded: () => uploaded };
}

(async () => {
  // 1 服务端标记 siyue-backend=api：直连后端，写服务端
  const on = load({ meta: true, token: true });
  await on.win.SiyuePlatformReady;
  on.win.SiyueStorage.setItem('student', '{"n":2}');
  // 客户端自己负责补前缀，平台层传的是不带前缀的 key
  assert.deepEqual(on.mirrorSets, [['student', '{"n":2}']]);
  assert.equal(on.uploaded(), 1, '首次开启应尝试把本地数据推上去一次');

  // 2 localStorage 里明确关掉：只写本地（给排障留的后门）
  const optOut = load({ meta: true, token: true, local: { siyue_backend: 'local' } });
  await optOut.win.SiyuePlatformReady;
  optOut.win.SiyueStorage.setItem('student', '{"n":1}');
  assert.equal(optOut.mirrorSets.length, 0, 'siyue_backend=local 时不该发服务端写');
  assert.equal(optOut.local.getItem('diagnostics:A:student'), '{"n":1}');

  // 3 ?backend=local 强制本地，即使服务端说可以
  const forcedLocal = load({ meta: true, token: true, search: '?backend=local' });
  await forcedLocal.win.SiyuePlatformReady;
  forcedLocal.win.SiyueStorage.setItem('student', '{"n":3}');
  assert.equal(forcedLocal.mirrorSets.length, 0);
  assert.equal(forcedLocal.local.getItem('diagnostics:A:student'), '{"n":3}');

  // 4 客户端压根没加载时不能抛错
  const noClient = load({ meta: true, token: true, client: false });
  await noClient.win.SiyuePlatformReady;
  noClient.win.SiyueStorage.setItem('student', '{"n":4}');
  assert.equal(noClient.local.getItem('diagnostics:A:student'), '{"n":4}');

  console.log('Backend gate (server meta / opt-out / forced local / no client) passed');
})().catch((err) => { console.error(err); process.exitCode = 1; });
