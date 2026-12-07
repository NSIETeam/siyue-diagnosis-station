/* Shared navigation for the standalone campus diagnosis pages. */
(() => {
  const site = new URL('../', document.currentScript.src);
  const header = document.querySelector('.site-header');
  const home = document.getElementById('page-home');
  if (!header || !home) return;

  const url = path => new URL(path, site).href;
  home.href = url('v2/');
  const route = location.pathname.slice(site.pathname.length).replace(/index\.html$/, '');
  const query = new URLSearchParams(location.search);
  const brand = document.createElement('a');
  brand.href = home.href;
  brand.className = 'campus-brand';
  const logo = document.createElement('img');
  logo.src = url('assets/icons/siyue-peiyou-logo.png');
  logo.alt = '思跃培优';
  brand.append(logo);
  header.prepend(brand);

  const icons = {
    start: 'M4 5h16v14H4z M8 9h8 M8 13h4',
    history: 'M3 11a9 9 0 1 1 2 7 M3 5v6h6 M12 7v5l3 2',
    leads: 'M3 20v-2c0-3 3-5 7-5s7 2 7 5v2 M16 5a4 4 0 0 1 0 7 M6 8a4 4 0 1 0 8 0 4 4 0 1 0-8 0',
    graph: 'M10 5a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M3 19a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M17 19a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M12 7v5 M5 17v-5h14v5',
    bank: 'M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1z M12 6v14',
    mistakes: 'M5 3h14v18H5z M9 8l6 6 M15 8l-6 6',
    exam: 'M6 3h12v18H6z M9 7h6 M9 11h6 M9 15l2 2 4-4',
    sample: 'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h5',
    paper: 'M6 3h8l4 4v14H6z M14 3v5h4 M9 11h2 M9 15h6 M13 11h2'
  };
  const sections = [
    [['start','开始诊断','v2/'], ['paper','试卷诊断','v2/paper.html'], ['history','诊断记录','children/history.html'], ['leads','线索池','children/history.html?view=leads']],
    [['graph','知识图谱','explore/'], ['bank','联合题库','v2/?bank='], ['exam','中高考真题','v2/?exam='], ['mistakes','错题本','wrongbook/'], ['sample','示例报告','v2/sample.html']]
  ];
  const current = route === 'children/history.html' ? (query.get('view') === 'leads' ? 'leads' : 'history') :
    route === 'v2/' && query.has('exam') ? 'exam' :
    route === 'v2/' && query.has('bank') ? 'bank' : sections.flat().find(entry => entry[2] === route)?.[0];
  const rail = document.createElement('nav');
  rail.className = 'campus-rail';
  rail.setAttribute('aria-label','校区功能');
  sections.forEach(group => {
    const section = document.createElement('div');
    for (const [key,label,path] of group) {
      const link = document.createElement('a');
      link.href = url(path);
      link.title = label;
      // All SVG path data comes from the fixed icon map above.
      link.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[key]+'"/></svg>';
      const name = document.createElement('span');
      name.textContent = label;
      link.append(name);
      if (current === key) link.setAttribute('aria-current','page');
      section.append(link);
    }
    rail.append(section);
  });
  header.after(rail);
})();
