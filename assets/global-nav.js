/* 共用顶栏。首页、诊断与图谱的学科切换在当前流程内生效。 */
(function () {
  'use strict';
  const base = new URL('../', document.currentScript.src);
  const nav = document.querySelector('.site-header .site-nav');
  const controls = nav.querySelector('.page-controls');
  const route = location.pathname.slice(base.pathname.length).replace(/index\.html$/, '');
  const query = new URLSearchParams(location.search);
  const newEdition = route.startsWith('v2/');
  const startRoute = (newEdition || document.body.classList.contains('campus-app')) ? 'v2/' : '';
  const pages = [
    [startRoute, '开始诊断'], ['explore/', '知识图谱'], ['diagnose/', '高级诊断'],
    ['children/history.html', '诊断记录'], ['children/history.html?view=leads', '线索池'],
    ['v2/?exam=', '中高考真题'], ['children/', '学生档案'], ['wrongbook/', '错题本'], ['finals/', '期末补漏'],
    ['kp/', '知识点索引'], startRoute ? ['index.html', '原版诊断'] : ['v2/', '新版学情诊断']
  ];
  if (document.querySelector('meta[name="siyue-diagnostics-user"]')) pages.push(['activity/', '我的操作记录'], ['manual.pdf', '校区操作手册']);
  const subjects = {math:'数学', chinese:'语文', science:'科学', morality:'道法', history:'历史',
    geography:'地理', biology:'生物', chemistry:'化学', english:'英语', physics:'物理'};
  const isGraph = route === 'explore/';
  const pageRoute = route.startsWith('kp/') ? 'kp/' :
    route === 'v2/' && query.has('exam') ? 'v2/?exam=' :
    route === 'children/history.html' && query.get('view') === 'leads' ? route + '?view=leads' : route;
  const routeLabel = (pages.find(([url]) => url === pageRoute) || pages[0])[1];
  let subject = query.get('subject') || Array.from(document.body.classList)
    .find(cls => cls.startsWith('subject-'))?.slice(8) || (isGraph || route === 'diagnose/' ? 'math' : '');

  nav.replaceChildren(controls);
  nav.insertAdjacentHTML('beforeend', `<form id="atlas-search" role="search">
      <svg class="atlas-search-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 5 5" stroke-linecap="round"/></svg>
      <input id="atlas-search-input" type="search" role="combobox" aria-label="万能搜索" aria-autocomplete="list" aria-controls="atlas-results" aria-expanded="false" placeholder="搜索题目、知识点或快捷操作" autocomplete="off" enterkeyhint="search">
      <div id="atlas-results" role="listbox" aria-label="搜索结果" hidden></div>
    </form>
    <details class="atlas-menu" id="atlas-menu">
      <summary title="切换学科或页面">
        <span id="atlas-subject-name"></span><span class="atlas-page-name"></span>
        <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="m2 4 4 4 4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </summary>
      <div class="atlas-menu-panel">
        <h2>学科</h2><div class="subject-switch" role="group" aria-label="学科"></div>
        <h2>页面</h2><div class="page-links"></div>
      </div>
    </details>`);
  const menu = nav.querySelector('#atlas-menu');
  const pageName = menu.querySelector('.atlas-page-name');
  const routeLabels = { 'v2/sample.html': '示例报告', 'v2/report.html': '诊断报告', 'v2/model.html': '模型配置' };
  pageName.textContent = routeLabels[route] || routeLabel;
  function addLink(parent, label, url, className) {
    const link = document.createElement('a');
    link.className = className;
    link.href = url;
    link.textContent = label;
    parent.append(link);
    return link;
  }

  const subjectList = menu.querySelector('.subject-switch');
  for (const [key, label] of Object.entries(subjects)) {
    const target = new URL(newEdition ? startRoute : ['', 'diagnose/'].includes(route) ? route : 'explore/', base);
    target.searchParams.set('subject', key);
    const link = addLink(subjectList, label, target, 'nav-link subject-link');
    link.dataset.subject = key;
  }
  const pageList = menu.querySelector('.page-links');
  /* 中高考真题已并入知识图谱，菜单里不再单列（URL ?exam= 仍可直接访问） */
  const menuHide = new Set(['v2/?exam=']);
  const pageLinks = pages.map(([path, label]) => {
    if (menuHide.has(path)) return null;
    const link = addLink(pageList, label, new URL(path, base), 'nav-link');
    if (path === pageRoute) link.setAttribute('aria-current', 'page');
    if (link.origin !== base.origin) { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
    return link;
  });

  function setSubject(key) {
    subject = Object.hasOwn(subjects, key) ? key : '';
    const badge = menu.querySelector('#atlas-subject-name');
    badge.hidden = !subject;
    badge.textContent = subjects[subject] || '';
    subjectList.querySelectorAll('a').forEach(link => {
      const on = link.dataset.subject === subject;
      link.classList.toggle('on', on);
      if (on) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    pages.forEach(([path], index) => {
      const url = new URL(path, base);
      if (subject && subject !== 'math' && ['', 'index.html', 'v2/', 'explore/', 'diagnose/', 'wrongbook/', 'finals/'].includes(path)) url.searchParams.set('subject', subject);
      if (path === 'wrongbook/' && (route === '' || newEdition)) url.searchParams.set('child', 'guest');
      if (pageLinks[index]) pageLinks[index].href = url;
    });
  }
  setSubject(subject);
  function dismiss(event) { if (menu.open && !menu.contains(event.target)) menu.open = false; }
  document.addEventListener('click', dismiss);
  document.addEventListener('focusin', dismiss);
  menu.addEventListener('keydown', event => {
    if (menu.open && event.key === 'Escape') { menu.open = false; menu.querySelector('summary').focus(); }
  });
  window.SiteNav = { base, isGraph, setSubject, get subject() { return subject; } };
})();
