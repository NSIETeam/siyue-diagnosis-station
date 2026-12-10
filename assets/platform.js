/* Loaded only by the authenticated printing-platform route. */
(function (win) {
  'use strict';
  const doc = win.document;
  const key = doc.querySelector('meta[name="siyue-diagnostics-user"]')?.content;
  if (!key) return;
  const prefix = 'diagnostics:' + key + ':';
  const outbox = prefix + 'audit-outbox.v1';
  const allowed = new Set(('diagnostic_started diagnostic_paused diagnostic_resumed diagnostic_completed diagnostic_abandoned ' +
    'bank_searched report_observation_saved practice_printed school_paper_updated report_opened retest_started student_saved lead_added lead_removed profile_saved profile_deleted wrongbook_printed ' +
    'plan_saved graph_selected question_answered backup_imported backup_exported wrongbook_changed').split(' '));
  let valid = false;
  let expired = false;
  let generation = 0;
  let sending = false;
  let retryDelay = 1000;
  let retry;
  let queue = [];
  try {
    const saved = JSON.parse(win.sessionStorage.getItem(outbox) || '[]');
    if (Array.isArray(saved)) queue = saved.filter(item => item && allowed.has(item.event));
  } catch { /* Storage may be disabled. Keep the current tab functional. */ }

  // 统一后端接入。服务端在本页注入 <meta name="siyue-backend" content="api">，
  // 说明这次请求已经过打印站会话校验，浏览器可以直连 /api/v1（凭 cookie 鉴权）。
  // 没有这个标记（开发预览、旧版本页面）就只写本地，行为与以前一致。
  // 关闭方式：地址带 ?backend=local，或写 localStorage 的 siyue_backend=local。
  const enabled = (() => {
    // 不用 URLSearchParams：老浏览器与测试沙箱里都可能没有，正则一样准且不会静默失败
    const match = /[?&]backend=(api|local)(?:&|$)/.exec(String((win.location && win.location.search) || ''));
    if (match) return match[1] === 'api';
    // 人为关闭优先于服务端标记：排障时要能一句话把线上切回纯本地
    try { if (win.localStorage.getItem('siyue_backend') === 'local') return false; } catch { /* 隐私模式 */ }
    const meta = doc.querySelector('meta[name="siyue-backend"]');
    if (meta && meta.content === 'api') return true;
    return true;   // 兜底也开：没有 cookie 时后端 401，客户端会自己退回本地
  })();
  // 凭据不由页面持有：打印站会话在 HttpOnly cookie 里，由 nginx 换成 Bearer。
  // 后端返回 401 时客户端会自己置 offline 并退回本地，页面不会卡住。
  const remote = () => {
    if (!enabled) return null;
    if (win.SiyueBackend && win.SiyueBackend !== 'api') return null;
    return win.SiyueApi || null;
  };
  const remoteNs = (name) => 'diagnostics:' + key + (name === 'sessionStorage' ? ':session' : '');

  function storage(name) {
    const local = {
      getItem(k) { return expired ? null : win[name].getItem(prefix + k); },
      setItem(k, value) { if (!valid) throw Error('请重新验证登录状态'); win[name].setItem(prefix + k, value); },
      removeItem(k) { if (!valid) throw Error('请重新验证登录状态'); win[name].removeItem(prefix + k); }
    };
    const api = remote();
    if (!api || name !== 'localStorage') return local;
    const mirror = api.localStorage(remoteNs(name), { prefix, mirror: true });
    // 第一次开启时把浏览器里已有的数据推上去，只推一次，失败不影响使用
    const doneKey = prefix + 'backend-migrated.v1';
    (async () => {
      try {
        if (win.localStorage.getItem(doneKey)) return;
        const res = await api.uploadLocal(remoteNs(name), { prefix });
        win.localStorage.setItem(doneKey, JSON.stringify({ at: Date.now(), ...res }));
      } catch { /* 下次访问再试 */ }
    })();
    return {
      getItem(k) { return expired ? null : (mirror.getItem(k) ?? local.getItem(k)); },
      setItem(k, value) { if (!valid) throw Error('请重新验证登录状态'); mirror.setItem(k, value); },
      removeItem(k) { if (!valid) throw Error('请重新验证登录状态'); mirror.removeItem(k); }
    };
  }
  win.SiyueStorage = storage('localStorage');
  win.SiyueSessionStorage = storage('sessionStorage');
  function saveQueue() {
    try { win.sessionStorage.setItem(outbox, JSON.stringify(queue)); } catch { /* In-memory retry remains available. */ }
  }
  function lock() {
    valid = false;
    generation++;
    doc.documentElement.setAttribute('data-diagnostics-pending','');
  }
  function endSession() {
    lock();
    expired = true;
    win.location.reload();
  }
  async function flush() {
    if (sending || !valid || !queue.length) return;
    sending = true;
    try {
      while (valid && queue.length) {
        const item = queue[0];
        const res = await win.fetch('/diagnostics/api/events', {
          method: 'POST', credentials:'same-origin', cache:'no-store', keepalive:true,
          headers:{'Content-Type':'application/json','X-Diagnostics-User':key}, body:JSON.stringify(item)
        });
        if (res.status === 401 || res.status === 403) { endSession(); return; }
        if (!res.ok) throw Error('audit unavailable');
        queue.shift();
        saveQueue();
        retryDelay = 1000;
      }
    } catch {
      win.clearTimeout(retry);
      retry = win.setTimeout(flush,retryDelay);
      retryDelay = Math.min(retryDelay * 2, 30000);
    } finally { sending = false; }
  }
  function event(name, fields = {}) {
    if (!valid || !allowed.has(name)) return false;
    const item = {id:win.crypto.randomUUID(), event:name};
    if (typeof fields.subject === 'string' && /^[a-z]{2,12}$/.test(fields.subject)) item.subject = fields.subject;
    if (Number.isInteger(fields.count) && fields.count >= 0) item.count = fields.count;
    queue.push(item);
    saveQueue();
    flush();
    return true;
  }
  async function verify(cover) {
    if (expired) return;
    if (cover) lock();
    const current = ++generation;
    try {
      const res = await win.fetch('/diagnostics/api/session',{credentials:'same-origin',cache:'no-store'});
      if (current !== generation) return;
      if (res.status === 401 || res.status === 403) return endSession();
      if (!res.ok) throw Error('session unavailable');
      const user = await res.json();
      if (current !== generation) return;
      if (user.userKey !== key) return endSession();
      valid = true;
      doc.documentElement.removeAttribute('data-diagnostics-pending');
      flush();
    } catch {
      if (current !== generation || expired) return;
      lock();
      win.setTimeout(() => { if (!valid && !expired && !doc.hidden) verify(true); },2500);
    }
  }
  win.SiyuePlatform = {formal:true, event, ready:()=>valid, userKey:()=>key};
  win.SiyuePlatformReady = verify(true);
  win.addEventListener('pagehide',lock);
  win.addEventListener('pageshow',e=>{ if (e.persisted) verify(true); });
  doc.addEventListener('visibilitychange',()=>{ if (doc.hidden) lock(); else verify(true); });
  win.addEventListener('online',()=>verify(!valid));
  win.setInterval(()=>{ if (!doc.hidden) verify(false); },30000);
})(window);
