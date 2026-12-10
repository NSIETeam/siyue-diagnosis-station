/*!
 * siyue-client.js —— 前端接入统一后端的适配层（零构建、无依赖）
 *
 * 用法（诊断站 / 教研室都可以用同一份）：
 *
 *   <script src="/assets/siyue-client.js"></script>
 *   <script>
 *     const store = await SiyueApi.localStorage('diagnostics:students');
 *     store.getItem('list');      // 同步读，来自内存缓存
 *     store.setItem('list', []);  // 同步写缓存，后台异步落库
 *   </script>
 *
 * 为什么要内存缓存：现有前端全是同步调用 localStorage，改成 await 要动几十处调用点。
 * 这里把「同步读缓存 + 异步写后端」包起来，前端业务代码一行不用改。
 *
 * 冲突处理：PUT 带 rev，服务端返回 409 时说明另一个标签页先写了。默认策略是
 * 「以服务端为准 + 触发 siyue:conflict 事件」，让页面自己决定要不要提示用户；
 * 直接覆盖是数据丢失的根源，这里不做。
 */
(function (win, doc) {
  'use strict';

  const cfg = Object.assign({
    base: '/api/v1',
    token: null,
    onConflict: null,
  }, win.SIYUE_API || {});

  function token() {
    if (cfg.token) return cfg.token;
    try { return win.localStorage.getItem('siyue_web_token') || ''; } catch { return ''; }
  }

  async function call(method, path, body, headers) {
    const res = await fetch(cfg.base + path, {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      headers: Object.assign({
        'Accept': 'application/json',
        'Content-Type': 'application/json',
      }, token() ? { 'Authorization': 'Bearer ' + token() } : {}, headers || {}),
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let payload = null;
    try { payload = await res.json(); } catch { payload = null; }
    if (!res.ok) {
      const error = (payload && payload.error) || { code: 'http_' + res.status };
      const err = new Error(error.message || ('HTTP ' + res.status));
      err.code = error.code;
      err.status = res.status;
      err.details = error.details;
      err.requestId = payload && payload.request_id;
      throw err;
    }
    return payload ? payload.data : null;
  }

  const api = {
    get: (path) => call('GET', path),
    post: (path, body) => call('POST', path, body || {}),
    put: (path, body) => call('PUT', path, body || {}),
    patch: (path, body) => call('PATCH', path, body || {}),
    del: (path) => call('DELETE', path),
  };

  /* ---------------------------------------------------------------- 命名空间存储 */
  /**
   * 创建一个「长得像 localStorage」的对象，背后是 /v1/documents。
   * @param {string} namespace 命名空间，建议用 'diagnostics:students' 这种前缀
   * @param {object} [opts] {prefix: 键前缀, mirror: 是否同时写 localStorage 作为离线兜底}
   */
  function localStorageLike(namespace, opts) {
    const options = Object.assign({ prefix: '', mirror: false }, opts || {});
    const cache = new Map();
    const revs = new Map();
    const dirty = new Set();
    let flushing = null;
    let offline = false;
    let hydrated = false;

    const fullKey = (k) => options.prefix + k;
    const plainKey = (k) => options.prefix && k.startsWith(options.prefix)
      ? k.slice(options.prefix.length) : k;

    const ready = (async () => {
      try {
        const list = await api.get('/documents?namespace=' + encodeURIComponent(namespace) + '&limit=200');
        // 列表只带元信息（字节数、rev），正文要逐条取；键的数量级是几十个，并行拉即可
        const keys = (list || []).map((item) => item.key);
        await Promise.all(keys.map(async (key) => {
          const k = options.prefix + key;
          try {
            const doc = await api.get('/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(key));
            // 水合期间用户已经改过的键不要被服务端旧值盖回去；rev 仍要记下，回写才不会 409
            if (!dirty.has(k)) cache.set(k, JSON.stringify(doc.payload));
            revs.set(k, doc.rev);
          } catch (err) {
            if (err.status !== 404) throw err;
          }
        }));
      } catch (err) {
        // 后端不可用就退回 localStorage：页面还能用，只是不跨设备
        offline = true;
        win.dispatchEvent(new CustomEvent('siyue:offline', { detail: err }));
      } finally {
        // 只有水合完才允许回写：否则 rev 还没有，PUT 会拿空 rev 直接盖掉服务端那份
        hydrated = true;
        if (!offline && dirty.size) scheduleFlush();
      }
    })();

    function mirrorWrite(key, value) {
      if (!options.mirror) return;
      try {
        if (value === null) win.localStorage.removeItem(key);
        else win.localStorage.setItem(key, value);
      } catch { /* 隐私模式下会抛，忽略 */ }
    }

    function scheduleFlush() {
      if (flushing) return flushing;
      flushing = (async () => {
        // 攒 30ms 再发，避免连续 setItem 打出一串请求
        await new Promise((r) => setTimeout(r, 30));
        const batch = Array.from(dirty);
        dirty.clear();
        await Promise.all(batch.map(async (key) => {
          const nsKey = plainKey(key);
          const value = cache.get(key);
          try {
            if (value === undefined || value === null) {
              await api.del('/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(nsKey))
                .catch((err) => { if (err.status !== 404) throw err; });
              revs.delete(key);
            } else {
              const doc = await api.put(
                '/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(nsKey),
                { payload: JSON.parse(value), rev: revs.get(key) });
              revs.set(key, doc.rev);
            }
          } catch (err) {
            if (err.status === 409) {
              // 别的标签页先写了。以服务端为准，把本地缓存纠正回来，避免下次再撞。
              try {
                const doc = await api.get('/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(nsKey));
                cache.set(key, JSON.stringify(doc.payload));
                revs.set(key, doc.rev);
              } catch { /* 忽略：下一次写入会重新拿到 rev */ }
              const detail = { namespace, key: nsKey, serverRev: err.details && err.details.rev };
              win.dispatchEvent(new CustomEvent('siyue:conflict', { detail }));
              if (typeof cfg.onConflict === 'function') cfg.onConflict(detail);
            } else {
              dirty.add(key);   // 网络抖动就留着，下次 setItem 时一起重试
            }
          }
        }));
        flushing = null;
        if (dirty.size) scheduleFlush();
      })();
      return flushing;
    }

    return {
      namespace,
      ready,
      get offline() { return offline; },
      getItem(key) {
        const k = fullKey(key);
        if (cache.has(k)) return cache.get(k);
        if (options.mirror) {
          try { return win.localStorage.getItem(k); } catch { return null; }
        }
        return null;
      },
      setItem(key, value) {
        const k = fullKey(key);
        cache.set(k, String(value));
        mirrorWrite(k, String(value));
        dirty.add(k);
        if (hydrated && !offline) scheduleFlush();
      },
      removeItem(key) {
        const k = fullKey(key);
        cache.delete(k);
        mirrorWrite(k, null);
        dirty.add(k);
        if (hydrated && !offline) scheduleFlush();
      },
      keys() { return Array.from(cache.keys()); },
      flush() { return flushing || Promise.resolve(); },
    };
  }

  /* ---------------------------------------------------------------- 一次性迁移 */
  /**
   * 把浏览器里已有的数据推到服务端。只推不删——迁移失败时数据还在。
   * @returns {Promise<{pushed:number, skipped:number}>}
   */
  async function uploadLocal(namespace, opts) {
    const options = Object.assign({ prefix: '', dryRun: false }, opts || {});
    const source = win.SiyueStorage || win.localStorage;
    const keys = [];
    for (let i = 0; i < win.localStorage.length; i += 1) {
      const raw = win.localStorage.key(i);
      if (raw && raw.startsWith(options.prefix)) keys.push(raw);
    }
    let pushed = 0;
    let skipped = 0;
    for (const raw of keys) {
      const key = raw.slice(options.prefix.length);
      let payload;
      try {
        payload = JSON.parse(win.localStorage.getItem(raw));
      } catch {
        skipped += 1;      // 不是 JSON 的键（比如 token）不要硬塞进文档表
        continue;
      }
      if (options.dryRun) { pushed += 1; continue; }
      let rev;
      try {
        const existing = await api.get('/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(key));
        rev = existing.rev;
      } catch (err) {
        if (err.status !== 404) throw err;
      }
      await api.put('/documents/' + encodeURIComponent(namespace) + '/' + encodeURIComponent(key),
        { payload, rev });
      pushed += 1;
    }
    return { pushed, skipped };
  }

  win.SiyueApi = Object.assign(api, {
    config: cfg,
    // 有没有凭证：页面据此决定是否真的走后端。
    // 没登录却硬发请求只会整站 401，页面还会被错误兜底逻辑来回切，不如干脆退回本地模式。
    hasToken: () => !!token(),
    localStorage: localStorageLike,
    uploadLocal,
    // 类型化资源直接用：await SiyueApi.profiles.list({q:'王'})
    profiles: {
      list: (q) => api.get('/profiles?' + new URLSearchParams(q || {})),
      create: (body) => api.post('/profiles', body),
      get: (id) => api.get('/profiles/' + encodeURIComponent(id)),
    },
    papers: {
      list: (q) => api.get('/papers?' + new URLSearchParams(q || {})),
      get: (id) => api.get('/papers/' + encodeURIComponent(id)),
      putItems: (id, items) => api.put('/papers/' + encodeURIComponent(id) + '/items', { items }),
    },
    wrongs: {
      list: (q) => api.get('/wrongs?' + new URLSearchParams(q || {})),
      create: (body) => api.post('/wrongs', body),
    },
  });
})(window, document);
