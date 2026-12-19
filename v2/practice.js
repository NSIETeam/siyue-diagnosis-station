/* 诊断后的个性化推题页。
   读 ?record=<诊断记录 id>，POST api/practice/recommend；
   渲染每道错题的解析（知识点 / 题型 / 难易程度 / 2 个思维卡点 / 分步解析）
   和 3 道同类题（题库匹配优先，不够的由 AI 仿照题库补齐）。 */
(function (win) {
  'use strict';

  var root = document.getElementById('prac-root');
  if (!root) return;
  var hint = document.getElementById('prac-hint');
  var btnPrint = document.getElementById('prac-print');
  var btnRegen = document.getElementById('prac-regen');
  var btnBack = document.getElementById('prac-back');
  var key = (document.querySelector('meta[name="siyue-diagnostics-user"]') || {}).content || '';
  var params = new URLSearchParams(win.location.search);
  var recordId = params.get('record') || params.get('id') || '';
  var state = { loading: false, data: null };

  var SUBJECTS = { math: '数学', chinese: '语文', english: '英语', physics: '物理', chemistry: '化学',
    biology: '生物', history: '历史', geography: '地理', science: '科学', morality: '道德与法治' };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function rich(s) {
    return esc(s).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/\n/g, '<br>');
  }
  function when(s) {
    var m = String(s || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? m[1] + ' 年 ' + (+m[2]) + ' 月 ' + (+m[3]) + ' 日' : '';
  }

  function stateBox(html) {
    root.innerHTML = '<div class="prac-state">' + html + '</div>';
  }

  function bind() {
    if (btnPrint) btnPrint.addEventListener('click', function () { win.print(); });
    if (btnRegen) btnRegen.addEventListener('click', function () {
      if (state.loading) return;
      load(true);
    });
    if (btnBack) btnBack.href = recordId ? 'v2/report.html?record=' + encodeURIComponent(recordId) : 'v2/paper.html';
  }

  function load(refresh) {
    if (!recordId) {
      stateBox('<b>缺少诊断记录编号</b>请从诊断报告页点「个性化推题」进入；<br>或者回到<a href="v2/paper.html">试卷诊断</a>打开一条已出诊断的记录。');
      return;
    }
    if (!key) {
      stateBox('<b>页面缺少账号标识</b>请刷新页面，或从工作台重新进入。');
      return;
    }
    state.loading = true;
    if (btnRegen) { btnRegen.disabled = true; btnRegen.textContent = refresh ? '重新生成中…' : '生成中…'; }
    if (btnPrint) btnPrint.disabled = true;
    stateBox('<b><span class="prac-spin"></span>正在按本次错题匹配题库并生成解析</b>' +
      '每道错题先匹配同知识点的题库题，不够的由 AI 仿照题库补足 3 道并写解析；<br>题量多时大约要 10–60 秒，请不要关掉本页。');

    win.fetch('api/practice/recommend', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Diagnostics-User': key },
      body: JSON.stringify({ id: recordId, refresh: refresh === true })
    }).then(function (res) {
      if (res.status === 401 || res.status === 403) throw new Error('登录状态已过期，请重新登录后再试');
      if (res.status === 404) throw new Error('没有找到这条诊断记录');
      return res.text().then(function (text) {
        var body = null;
        try { body = text ? JSON.parse(text) : null; } catch (err) { body = null; }
        if (!res.ok) throw new Error((body && (body.error || body.detail)) || ('接口返回 ' + res.status));
        if (!body || !Array.isArray(body.items)) throw new Error('接口返回格式不对');
        return body;
      });
    }).then(function (data) {
      state.loading = false;
      state.data = data;
      if (btnRegen) { btnRegen.disabled = false; btnRegen.textContent = '重新生成'; }
      if (btnPrint) btnPrint.disabled = false;
      render(data);
    }).catch(function (err) {
      state.loading = false;
      if (btnRegen) { btnRegen.disabled = false; btnRegen.textContent = '重新生成'; }
      if (btnPrint) btnPrint.disabled = false;
      stateBox('<b>推题没能生成</b>' + esc(err && err.message || '未知错误') +
        '<br><br><button class="prac-btn" type="button" id="prac-retry">重试</button>');
      var retry = document.getElementById('prac-retry');
      if (retry) retry.addEventListener('click', function () { load(true); });
    });
  }

  function facts(a, item) {
    return '<div class="prac-facts">' +
      '<div class="prac-fact"><small>知识点</small><b>' + esc(a.knowledge || item.know) + '</b></div>' +
      '<div class="prac-fact"><small>题型</small><b>' + esc(a.type || item.type) + '</b></div>' +
      '<div class="prac-fact"><small>难易程度</small><b>' + esc(a.difficulty || item.level) + '</b></div>' +
      '</div>';
  }

  function pitfalls(list, empty) {
    if (!list || !list.length) return '<p class="prac-note-inline">' + esc(empty || '（暂无思维卡点）') + '</p>';
    return '<div class="prac-pitfalls">' + list.map(function (p, i) {
      return '<div class="prac-pitfall"><span class="num">' + (i + 1) + '</span><span>' + rich(p) + '</span></div>';
    }).join('') + '</div>';
  }

  function steps(list, empty) {
    if (!list || !list.length) return '<p class="prac-note-inline">' + esc(empty || '（暂无解析步骤）') + '</p>';
    return '<ol class="prac-steps">' + list.map(function (s) {
      return '<li>' + rich(s) + '</li>';
    }).join('') + '</ol>';
  }

  function questionCard(q, idx) {
    var isAi = q.source === 'ai';
    var choices = (q.choices || []).length
      ? '<ul class="prac-choices">' + q.choices.map(function (c) { return '<li>' + rich(c) + '</li>'; }).join('') + '</ul>'
      : '';
    var answer = q.answer
      ? '<p class="prac-ans"><b>答案　</b>' + rich(q.answer) + '</p>'
      : '';
    var why = q.explanation ? '<p class="prac-note-inline">题库原解析：' + rich(q.explanation) + '</p>' : '';
    return '<article class="prac-q' + (isAi ? ' sol' : '') + '">' +
      '<div class="prac-q-head">' +
      '<span class="prac-q-no">练习 ' + (idx + 1) + '</span>' +
      '<span class="prac-tag soft">' + (isAi ? 'AI 仿题' : '题库题') + '</span>' +
      '<span class="prac-tag soft">' + esc(q.type || '') + '</span>' +
      '<span class="prac-tag soft">难度 ' + esc(q.difficulty || '中') + '</span>' +
      '</div>' +
      (q.knowledge ? '<p class="prac-q-know">知识点：<b>' + esc(q.knowledge) + '</b></p>' : '') +
      '<div class="prac-q-prompt">' + rich(q.prompt || '') + '</div>' + choices + answer +
      '<div class="prac-full">' +
      '<div class="prac-sec"><h3>思维卡点</h3>' + pitfalls(q.pitfalls, '（这道题暂无思维卡点）') + '</div>' +
      '<div class="prac-sec"><h3>解析过程</h3>' + steps(q.steps, '（这道题暂无分步解析）') + '</div>' +
      why +
      '</div></article>';
  }

  function lostCard(it, idx) {
    var a = it.analysis || {};
    var qs = it.questions || [];
    var note = it.note ? '<p class="prac-note bad">' + esc(it.note) + '</p>' : '';
    return '<section class="prac-lost">' +
      '<div class="prac-lost-head">' +
      '<span class="prac-tag">错题 ' + (idx + 1) + '</span>' +
      '<h2>第 ' + esc(it.n || '?') + ' 题 · ' + esc(it.know || '未标注知识点') + '</h2>' +
      '<span class="m">' + esc(it.type || '') + ' · 难度 ' + esc(it.level || '中') + ' · 丢 ' + esc(it.lost) + ' 分</span>' +
      '</div>' +
      '<div class="prac-lost-body">' +
      (it.prompt ? '<div class="prac-sec"><h3>错题原题（该知识点的诊断例题）</h3>' +
        '<p class="prac-q-prompt">' + rich(it.prompt) + '</p></div>' : '') +
      '<div class="prac-sec"><h3>错题解析</h3>' +
      facts(a, it) +
      '<div class="prac-sec"><h3>2 个思维卡点</h3>' + pitfalls(a.pitfalls, '（AI 暂未返回这道错题的思维卡点）') + '</div>' +
      '<div class="prac-sec"><h3>解析过程</h3>' + steps(a.steps, '（AI 暂未返回这道错题的分步解析）') + '</div>' +
      '</div>' +
      note +
      '<div class="prac-sec"><h3>同类巩固题 · 共 ' + qs.length + ' 道</h3>' +
      (qs.length ? '<div class="prac-qs">' + qs.map(questionCard).join('') + '</div>'
        : '<p class="prac-note-inline">这道题暂时没有可推的同类题。</p>') +
      '</div>' +
      '</div></section>';
  }

  function render(data) {
    var rec = data.record || {};
    var items = data.items || [];
    var total = 0;
    items.forEach(function (it) { total += (it.questions || []).length; });
    var subject = SUBJECTS[rec.subject] || rec.subject || '';

    var heard = '<header class="prac-head">' +
      '<p class="prac-eyebrow">PERSONALIZED PRACTICE · 个性化推题</p>' +
      '<h1>' + esc(rec.student || '该学生') + '的个性化推题与解析</h1>' +
      '<p class="sub">按本次诊断的失分题来：每道错题先从题库里匹配同知识点的同类题（最多 3 道），' +
      '题库不够的由 AI 以题库题为模板补齐到 3 道；每道错题和每道推题都按「知识点 / 题型 / 难易程度 / 2 个思维卡点 / 分步解析」给出解析。</p>' +
      '<div class="idline">' +
      '<span>试卷 <b>' + esc(rec.title || '—') + '</b></span>' +
      (subject ? '<span>学科 <b>' + esc(subject) + '</b></span>' : '') +
      (when(rec.created_at) ? '<span>诊断日期 <b>' + esc(when(rec.created_at)) + '</b></span>' : '') +
      '<span>失分题 <b>' + items.length + '</b> 道 · 推题共 <b>' + total + '</b> 道</span>' +
      '</div></header>';

    var note = '';
    if (data.ai === false) {
      note = '<p class="prac-note bad"><b>本次有 ' + ((data.errored || []).length) + ' 道题没连上模型：</b>' +
        '题库能匹配到的题已经先列出来了；AI 补题和思维卡点/分步解析稍后点「重新生成」再试。</p>';
    }
    var empty = !items.length
      ? '<div class="prac-state"><b>这次没有失分题</b>不需要推题，可以直接进入下一步学习。</div>'
      : '';

    root.innerHTML = heard + note + empty + items.map(lostCard).join('');
    if (hint) {
      hint.textContent = '每道错题推 3 道同类题，附五要素解析' + (data.ai === false ? '（本次有降级）' : '');
    }
  }

  bind();
  load(params.get('refresh') === '1');
})(window);
