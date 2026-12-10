'use strict';
// 统一后端客户端：水合前不能回写（否则拿空 rev 盖掉服务端那份），水合后要用服务端 rev。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(require('node:path').join(__dirname, '../assets/siyue-client.js'), 'utf8');

function storage(init) {
  const data = new Map(Object.entries(init || {}));
  return {
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    key: (i) => Array.from(data.keys())[i] ?? null,
    get length() { return data.size; },
  };
}

(async () => {
  const NS = 'diagnostics:A';
  const server = { s1: { rev: 3, payload: { n: 1 } } };
  const puts = [];
  let delayGet = true;

  const local = storage({ siyue_web_token: 'tok-1' });
  const win = {
    localStorage: local,
    sessionStorage: storage(),
    location: { search: '' },
    dispatchEvent() {},
    setTimeout,
    clearTimeout,
    SIYUE_API: { base: '/api/v1' },
    async fetch(url, init) {
      const method = (init && init.method) || 'GET';
      const path = String(url).replace('/api/v1', '');
      assert.equal((init && init.headers && init.headers.Authorization) || '', 'Bearer tok-1',
        '有 token 时必须带 Authorization');
      if (method === 'GET' && path.startsWith('/documents?')) {
        return { ok: true, status: 200, json: async () => ({ data: Object.keys(server).map((key) => ({ key })) }) };
      }
      if (method === 'GET' && path.startsWith('/documents/')) {
        const key = decodeURIComponent(path.split('/').pop());
        if (delayGet) await new Promise((r) => setTimeout(r, 20));   // 故意留出水合窗口
        const doc = server[key];
        if (!doc) return { ok: false, status: 404, json: async () => ({ error: { code: 'not_found' } }) };
        return { ok: true, status: 200, json: async () => ({ data: { key, ...doc } }) };
      }
      if (method === 'PUT') {
        const key = decodeURIComponent(path.split('/').pop());
        const body = JSON.parse(init.body);
        puts.push({ key, rev: body.rev, payload: body.payload });
        server[key] = { rev: body.rev === undefined ? 1 : body.rev + 1, payload: body.payload };
        return { ok: true, status: 200, json: async () => ({ data: { key, rev: server[key].rev } }) };
      }
      throw new Error('unexpected ' + method + ' ' + path);
    },
  };

  vm.runInNewContext(code, { window: win, document: {}, CustomEvent: class {}, URLSearchParams, setTimeout, clearTimeout, fetch: win.fetch });
  assert.equal(win.SiyueApi.hasToken(), true);
  const store = win.SiyueApi.localStorage(NS, { prefix: NS + ':', mirror: true });

  // 水合还没回来就先写：必须憋住，不能提前 PUT
  store.setItem('s1', '{"n":2}');
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(puts.length, 0, '水合前不能回写');

  await store.ready;
  assert.equal(store.getItem('s1'), '{"n":2}', '水合不能把用户刚写的值盖回去');
  await store.flush();
  assert.equal(puts.length, 1, '水合后应补发一次');
  assert.equal(puts[0].rev, 3, '必须带服务端 rev，否则会盲写');
  assert.deepEqual(puts[0].payload, { n: 2 });

  // 没 token 时 hasToken 为假，且不抛错
  const anon = { localStorage: storage(), sessionStorage: storage(), location: { search: '' }, dispatchEvent() {} };
  vm.runInNewContext(code, { window: anon, document: {}, CustomEvent: class {}, URLSearchParams, setTimeout, clearTimeout, fetch: async () => ({ ok: true, status: 200, json: async () => ({ data: [] }) }) });
  assert.equal(anon.SiyueApi.hasToken(), false);

  console.log('Client hydrate gate (no blind write, rev preserved, token check) passed');
})().catch((err) => { console.error(err); process.exitCode = 1; });
