/* 离线缓存：站点壳（页面、脚本、样式、图标）和图谱数据。
 * 页面和脚本：网络优先，断网时用缓存；数据和图标：先用缓存，同时后台更新。
 * 改了 SHELL 或 DATA 列表、或数据结构变了，就把 VERSION 加一。 */
'use strict';

var VERSION = 'v56';
var CACHE = 'siyue-pwa-' + VERSION;
var SCOPE = self.registration.scope;

var SHELL = [
  './',
  'index.html',
  'explore/',
  'explore/app.js',
  'explore/search.js',
  'assets/question-search.js',
  'assets/search-actions.js',
  'assets/question-preview.js',
  'assets/question-math.js',
  'assets/vendor/katex.min.js',
  'diagnose/',
  'diagnose/app.js',
  'diagnose/engine.js',
  'diagnose/share.js',
  'diagnose/style.css',
  'children/',
  'children/history.html',
  'children/children.css',
  'children/page.js',
  'children/history.js',
  'wrongbook/',
  'wrongbook/wrongbook.js',
  'wrongbook/exchange.js',
  'wrongbook/wrongbook.css',
  'finals/',
  'finals/finals.js',
  'finals/finals.css',
  'assets/site.css',
  'assets/kp.css',
  'assets/page-nav.css?v=43',
  'assets/page-nav.js',
  'assets/campus-layout.css',
  'assets/campus-layout.js',
  'assets/vendor/tabler-1.7.5.min.css',
  'children/records-layout.css',
  'v2/',
  'v2/sample.html',
  'v2/sample.js',
  'v2/sample.css',
  'v2/layout.css',
  'v2/clinic-wizard.css',
  'v2/report-layout.css',
  'v2/bank.css',
  'v2/bank.js',
  'v2/exam-lookup.js',
  'v2/workspace.js',
  'assets/global-nav.js',
  'assets/edge-scroll.js',
  'assets/icons/navigation.svg',
  'assets/icons/siyue-peiyou-logo.png',
  'assets/icons/siyue-peiyou-logo-wide.png',
  'assets/explore.css?v=43',
  'assets/home.js',
  'assets/report-knowledge.css',
  'assets/report-knowledge.js',
  'assets/report-insights.js',
  'assets/report-insights.css',
  'assets/report-dimensions.js',
  'assets/report-dimensions.css',
  'assets/report-practice.js',
  'assets/report-practice.css',
  'assets/report-school-exams.js',
  'assets/report-school-exams.css',
  'assets/report-exams.js',
  'assets/exam-evidence.js',
  'assets/exam-evidence.css',
  'assets/wizard.css',
  'assets/wizard-session.js',
  'assets/wizard.js',
  'assets/stats-config.js',
  'assets/stats.js',
  'assets/stem-compat.js',
  'assets/children.js',
  'assets/blindspots.js',
  'assets/wrongbook.js',
  'assets/pwa.js',
  'assets/pwa.css',
  'assets/vendor/cytoscape.min.js',
  'assets/vendor/cytoscape-dagre.js',
  'assets/vendor/dagre.min.js',
  'assets/vendor/qrcode.js',
  'assets/icons/icon-192.png',
  'assets/icons/icon-512.png',
  'assets/icons/icon-maskable-512.png',
  'assets/icons/apple-touch-icon.png',
  'manifest.webmanifest'
];

var DATA = [
  'data/exam-evidence-jinan.json',
  'data/exam-evidence-gaokao.json',
  'data/exam-evidence-gaokao-subjects.json',
  'data/report-exams.json',
  'data/topics.json',
  'data/dependencies.json',
  'data/cn-curriculum-standards.json',
  'data/questions.json',
  'data/id-aliases.json',
  'data/mappings/hujiao_math.json',
  'data/mappings/sujiao_math.json',
  'data/mappings/sd54_math.json',
  'data/mappings/yilin_english.json'
];

function abs(path) { return new URL(path, SCOPE).href; }

function fresh(path) { return new Request(abs(path), { cache: 'reload' }); }

self.addEventListener('install', function (event) {
  event.waitUntil((async function () {
    var cache = await caches.open(CACHE);
    // 壳必须齐全；数据尽量缓存，失败不挡安装（之后第一次访问时会补上）
    await cache.addAll(SHELL.map(fresh));
    await Promise.all(DATA.map(function (p) { return cache.add(fresh(p)).catch(function () { /* 稍后运行时再缓存 */ }); }));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', function (event) {
  event.waitUntil((async function () {
    var names = await caches.keys();
    await Promise.all(names.filter(function (n) { return n.indexOf('siyue-pwa-') === 0 && n !== CACHE; }).map(function (n) { return caches.delete(n); }));
    await self.clients.claim();
  })());
});

function cacheable(res) {
  return res && res.status === 200 && res.type === 'basic' && !res.redirected;
}

function put(req, res) {
  if (!cacheable(res)) return;
  var copy = res.clone();
  caches.open(CACHE).then(function (c) { return c.put(req, copy); }).catch(function () { /* 空间不足等 */ });
}

function timeout(ms) {
  return new Promise(function (_, reject) { setTimeout(function () { reject(new Error('timeout')); }, ms); });
}

async function networkFirst(req, ignoreSearch, fallbackUrl) {
  try {
    var res = await Promise.race([fetch(req), timeout(5000)]);
    put(req, res);
    return res;
  } catch (e) {
    var hit = await caches.match(req, { ignoreSearch: ignoreSearch });
    if (hit) return hit;
    if (fallbackUrl) {
      var fb = await caches.match(fallbackUrl);
      if (fb) return fb;
    }
    // 超时但没有缓存：再等网络
    return fetch(req);
  }
}

async function staleWhileRevalidate(req) {
  var hit = await caches.match(req);
  var update = fetch(req).then(function (res) { put(req, res); return res; });
  if (hit) { update.catch(function () { /* 断网 */ }); return hit; }
  return update;
}

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === '/sw.js') return;
  if (req.mode === 'navigate') {
    if (['goods', 'goods/', 'goods/index.html'].some(path => abs(path) === url.origin + url.pathname)) {
      event.respondWith(Response.redirect(abs('./'), 302));
      return;
    }
    event.respondWith(networkFirst(req, true, abs('./')));
    return;
  }
  if (/\.(?:json|png|svg|ico|webmanifest)$/.test(url.pathname)) {
    event.respondWith(staleWhileRevalidate(req));
    return;
  }
  event.respondWith(networkFirst(req, false, null));
});
