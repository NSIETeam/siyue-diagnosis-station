/* 盲区与历史页：汇总本机诊断薄弱 / 不稳知识点，按章一键再测；也列出孩子的诊断记录。 */
(function () {
  'use strict';
  var CC = window.SiyueChildren;
  var picker = document.getElementById('picker');
  var content = document.getElementById('content');
  var SUBJECTS = [['', '全部'], ['math', '数学'], ['chinese', '语文'], ['science', '科学'], ['morality', '道德与法治'], ['history', '历史'], ['geography', '地理'], ['biology', '生物'], ['chemistry', '化学'], ['english', '英语'], ['physics', '物理']];
  var SUBJECT_NAME = { math: '数学', chinese: '语文', science: '科学', morality: '道德与法治', history: '历史', geography: '地理', biology: '生物', chemistry: '化学', english: '英语', physics: '物理' };
  var topics = null;
  var subjectSel = '';
  var view = new URLSearchParams(location.search).get('view') || '';
  var requestedChild = new URLSearchParams(location.search).get('child') || '';
  var requestedRecord = new URLSearchParams(location.search).get('record') || '';
  var recordFilter = requestedChild || 'all';
  var textFilter = '';
  var activeRecord = null;

  function reportRequested() {
    return new URLSearchParams(location.search).get('report') === '1';
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function subjectOfId(id) {
    id = String(id || '');
    return id.indexOf('cne_') === 0 ? 'english' : id.indexOf('cnp_') === 0 ? 'physics' : id.indexOf('cnc_') === 0 ? 'chinese' : id.indexOf('cns_') === 0 ? 'science' : id.indexOf('cnd_') === 0 ? 'morality' : id.indexOf('cnh_') === 0 ? 'history' : id.indexOf('cng_') === 0 ? 'geography' : id.indexOf('cnb_') === 0 ? 'biology' : id.indexOf('cnk_') === 0 ? 'chemistry' : 'math';
  }
  function exploreHref(id) {
    var sub = subjectOfId(id);
    return '../explore/' + (sub === 'math' ? '' : '?subject=' + sub) + '#' + encodeURIComponent(id);
  }
  function pad(n) { return ('0' + n).slice(-2); }
  function fmt(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return '';
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function nameOf(id) { return topics && topics[id] ? topics[id].name : id; }
  function chapterOf(id) { return topics && topics[id] && topics[id].chapter ? topics[id].chapter : ''; }
  function tag(cls, text) { return el('span', 'badge kid-tag ' + cls, text); }

  function retestHref(ids, sub) {
    if (window.SiyueBlind) return window.SiyueBlind.diagnoseHref(ids, sub || subjectOfId(ids[0]), '../diagnose/');
    ids = (ids || []).filter(Boolean);
    var s = sub || subjectOfId(ids[0]);
    var q = 'target=' + ids.map(encodeURIComponent).join(',');
    if (s && s !== 'math') q = 'subject=' + encodeURIComponent(s) + '&' + q;
    return '../diagnose/?' + q;
  }

  function enrichInfo(id, info) {
    var row = Object.assign({}, info);
    if (window.SiyueBlind) {
      var hit = window.SiyueBlind.list({}).filter(function (x) { return x.id === id; })[0];
      if (hit) {
        row.hits = hit.hits;
        row.wrongs = hit.wrongs;
      }
    }
    return row;
  }

  function topicRow(id, info) {
    info = enrichInfo(id, info);
    var li = el('li', 'wk-item');
    var top = el('div', 'wk-top');
    var a = el('a', 'wk-name', nameOf(id));
    a.href = exploreHref(id);
    top.appendChild(a);
    top.appendChild(tag(info.status === 'weak' ? 'weak' : 'shaky', info.status === 'weak' ? '薄弱' : '不稳'));
    if (info.root) top.appendChild(tag('root', '根因'));
    top.appendChild(tag('sub', SUBJECT_NAME[subjectOfId(id)] || SUBJECT_NAME[info.subject] || '数学'));
    li.appendChild(top);
    var meta = [];
    var ch = chapterOf(id);
    if (ch) meta.push(ch);
    if (info.wrongs) meta.push('答错 ' + info.wrongs + ' 次');
    else if (info.hits && info.hits > 1) meta.push('出现 ' + info.hits + ' 次');
    if (info.at) meta.push(fmt(info.at) + ' 诊断');
    li.appendChild(el('p', 'wk-meta', meta.join(' · ')));
    var re = el('a', 'wk-retest', '再测一次');
    re.href = retestHref([id], info.subject || subjectOfId(id));
    li.appendChild(re);
    return li;
  }

  function weakSection(child) {
    var by = CC.latestStatus(child.id, subjectSel || null);
    var ids = Object.keys(by).filter(function (id) { return by[id].status === 'weak' || by[id].status === 'shaky'; });
    /* 没有孩子记录时，仍展示本机盲区账本（含未建档时的诊断）。 */
    if (child.id === 'guest' && !ids.length && window.SiyueBlind) {
      window.SiyueBlind.list({ subject: subjectSel || null }).forEach(function (row) {
        if (!by[row.id]) {
          by[row.id] = { status: row.status, root: row.root, at: row.at, label: row.label, subject: row.subject };
          ids.push(row.id);
        }
      });
    }
    var rank = function (id) { return (by[id].status === 'weak' ? 0 : 2) + (by[id].root ? 0 : 1); };
    ids.sort(function (a, b) {
      return rank(a) - rank(b) || ((topics && topics[a] && topics[a].grade) || 99) - ((topics && topics[b] && topics[b].grade) || 99) || String(by[b].at || '').localeCompare(String(by[a].at || ''));
    });
    var sec = el('section', 'kid-section');
    var weakN = ids.filter(function (id) { return by[id].status === 'weak'; }).length;
    sec.appendChild(el('h2', null, '盲区汇总（薄弱 / 不稳）'));
    if (!CC.recordsOf(child.id).length && !ids.length) {
      sec.appendChild(el('p', 'kid-empty', '还没有诊断记录。做完一次诊断，薄弱点会汇总在这里，并可一键再测。'));
      return sec;
    }
    if (!ids.length) {
      sec.appendChild(el('p', 'kid-empty', '按最近的诊断结果，没有薄弱或不稳的知识点。'));
      return sec;
    }
    sec.appendChild(el('p', 'muted small', '同一个知识点测过好几次，以最近一次为准。薄弱 ' + weakN + ' 个，不稳 ' + (ids.length - weakN) + ' 个。点名称进知识图谱；「再测」会按该点重新诊断。数据只留在本机。'));

    var groups = {};
    var order = [];
    ids.forEach(function (id) {
      var ch = chapterOf(id) || '未标注章节';
      if (!groups[ch]) { groups[ch] = []; order.push(ch); }
      groups[ch].push(id);
    });
    order.forEach(function (ch) {
      var block = el('div', 'wk-chapter');
      var head = el('div', 'wk-chapter-head');
      head.appendChild(el('h3', 'wk-chapter-title', ch));
      var chapIds = groups[ch];
      var weakChap = chapIds.filter(function (id) { return by[id].status === 'weak'; });
      var reAll = el('a', 'wk-retest', weakChap.length ? '再测本章薄弱（' + weakChap.length + '）' : '再测本章（' + chapIds.length + '）');
      reAll.href = retestHref(weakChap.length ? weakChap : chapIds, subjectOfId(chapIds[0]));
      head.appendChild(reAll);
      block.appendChild(head);
      var ul = el('ul', 'wk-list');
      chapIds.forEach(function (id) { ul.appendChild(topicRow(id, by[id])); });
      block.appendChild(ul);
      sec.appendChild(block);
    });
    return sec;
  }

  function dismissRecord() {
    if (!activeRecord) return null;
    var current = activeRecord;
    activeRecord = null;
    current.dialog.close();
    current.dialog.remove();
    return current;
  }

  function restoreRecordFocus(current) {
    var selector = current.opener?.classList.contains('record-report-button')
      ? '.record-report-button' : '.record-student-button';
    var row = Array.from(content.querySelectorAll('tr[data-record]')).find(function (candidate) {
      return candidate.dataset.child === current.owner.id && candidate.dataset.record === current.record.key;
    });
    (row?.querySelector(selector) || picker.querySelector('input[type=search]'))?.focus();
  }

  function closeRecord() {
    if (!activeRecord || activeRecord.closing) return;
    if (history.state?.recordDrawer) {
      activeRecord.closing = true;
      history.back();
      return;
    }
    var current = dismissRecord();
    var url = new URL(location.href);
    url.searchParams.delete('record');
    url.searchParams.delete('report');
    requestedRecord = '';
    history.replaceState(history.state, '', url);
    renderResults(true);
    restoreRecordFocus(current);
  }

  function showRecord(owner, record, opener, report) {
    var dialog = recordDialog(owner, record, report);
    activeRecord = {dialog, opener, owner, record};
    document.body.append(dialog);
    dialog.showModal();
  }

  function recordDialog(child, r, report) {
    var det = el('dialog', 'record-drawer');
    det.setAttribute('aria-labelledby', 'record-drawer-title');
    var shell = el('div', 'record-drawer-shell');
    var head = el('header', 'record-drawer-head');
    var titleBox = el('div');
    titleBox.append(el('span', 'record-drawer-kicker', '诊断记录'));
    var drawerTitle = el('h2', null, r.student && r.student.name ? r.student.name : (child.name || '待登记学生'));
    drawerTitle.id = 'record-drawer-title';
    titleBox.append(drawerTitle);
    var close = el('button', 'btn btn-icon record-drawer-close', '×');
    close.autofocus = true;
    close.type = 'button'; close.setAttribute('aria-label', '关闭记录详情');
    close.onclick = function () { closeRecord(); };
    head.append(titleBox, close);
    shell.append(head);
    var body = el('div', 'rec-body');
    var line1 = el('div', 'rec-top');
    line1.appendChild(tag('sub', SUBJECT_NAME[r.subject] || '数学'));
    line1.appendChild(el('b', 'rec-label', r.label || '诊断'));
    var c = Object.assign({}, r.counts);
    var hasEvidence = ['items','weak','mastered','shaky','skipped','unconfirmed'].some(key => Array.isArray(r[key]));
    if (hasEvidence) {
      const {buckets} = window.SiyueReportKnowledge.classify(r);
      for (const key of Object.keys(buckets)) c[key] = buckets[key].length;
    }
    var line2 = el('div', 'rec-counts');
    line2.appendChild(el('span', 'rec-date', fmt(r.savedAt)));
    line2.appendChild(tag('weak', '薄弱 ' + (c.weak || 0)));
    line2.appendChild(tag('shaky', '不稳 ' + (c.shaky || 0)));
    line2.appendChild(tag('ok', '掌握 ' + (c.mastered || 0)));
    if (c.skipped) line2.appendChild(tag('unk', '仅跳过 ' + c.skipped));
    if (c.unconfirmed) line2.appendChild(tag('unk', '待确认 ' + c.unconfirmed));
    if (c.inferredMastered || c.historicMastered) line2.appendChild(tag('unk', '掌握待核实 ' + ((c.inferredMastered || 0) + (c.historicMastered || 0))));
    if (c.needsRetest) line2.appendChild(tag('unk', '需重测 ' + c.needsRetest));
    if (c.untested) line2.appendChild(tag('unk', '未测 ' + c.untested));
    body.append(line1, line2);
    var student = r.student || {};
    var form = el('form', 'record-student-form');
    form.setAttribute('aria-label', '登记学生信息');
    var ownerName = child.id === 'guest' ? '' : child.name;

    function showStudent() {
      var label = [student.name || ownerName || '待登记学生', student.grade || child.grade].filter(Boolean).join(' · ');
      identity.textContent = label;
      statusTag.hidden = !student.inLeadPool;
      name.value = student.name || ownerName || '';
      grade.value = student.grade || child.grade || '';
      contact.value = student.contact || '';
      note.value = student.note || '';
      inLead.checked = student.inLeadPool === true;
      teacher.value = student.teacher || '';
      trialIntent.value = student.trialIntent || '';
    }
    var identity = el('span', 'rec-student');
    var statusTag = tag('sub', '已入线索池');
    line1.append(identity, statusTag);

    function field(title, key, limit) {
      var label = el('label', 'student-field');
      label.append(el('span', null, title));
      var control = el(key === 'note' ? 'textarea' : 'input');
      control.className = 'form-control';
      control.name = key;
      control.maxLength = limit;
      label.append(control);
      form.append(label);
      return control;
    }
    var name = field('姓名或称呼', 'name', 80);
    var grade = field('年级', 'grade', 40);
    var contact = field('联系方式（选填）', 'contact', 120);
    var teacher = field('推荐老师（选填）', 'teacher', 80);
    var trialLabel = el('label', 'student-field');
    var trialIntent = el('select', 'form-select');
    trialIntent.name = 'trialIntent';
    [['', '待沟通'], ['interested', '愿意试听'], ['declined', '暂不考虑']].forEach(function (item) {
      var option = el('option', null, item[1]);
      option.value = item[0];
      trialIntent.append(option);
    });
    trialLabel.append(el('span', null, '试听意向'), trialIntent);
    form.append(trialLabel);
    var note = field('备注（选填）', 'note', 1000);
    var leadLabel = el('label', 'form-check lead-toggle');
    var inLead = el('input');
    inLead.type = 'checkbox';
    inLead.className = 'form-check-input';
    inLead.name = 'inLeadPool';
    leadLabel.append(inLead, el('span', 'form-check-label', '加入线索池'));
    var save = el('button', 'btn btn-primary primary', '保存学生信息');
    save.type = 'submit';
    var cancel = el('button', 'btn btn-outline-secondary', '取消');
    cancel.type = 'button';
    cancel.onclick = function () {
      showStudent();
      status.textContent = '';
      if (reportOpened) {
        selectPane(true, true);
        reportTab.focus();
      } else closeRecord();
    };
    var status = el('p', 'record-save-status');
    status.setAttribute('role', 'status');
    var formActions = el('div', 'record-form-actions');
    formActions.append(save, cancel);
    form.append(leadLabel, formActions, status);
    showStudent();
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var next = {name: name.value.trim(), grade: grade.value.trim(), contact: contact.value.trim(),
        note: note.value.trim(), inLeadPool: inLead.checked, teacher: teacher.value.trim(), trialIntent: trialIntent.value};
      if (!CC.updateRecordStudent(child.id, r.key, next)) {
        status.textContent = '保存失败，请检查本机存储后重试。';
        return;
      }
      var leadChanged = Boolean(student.inLeadPool) !== next.inLeadPool;
      student = next;
      r.student = next;
      showStudent();
      drawerTitle.textContent = next.name || child.name || '待登记学生';
      status.textContent = next.inLeadPool ? '学生信息已保存，已加入线索池。' : '学生信息已保存，未加入线索池。';
      window.SiyuePlatform?.event('student_saved', { subject: r.subject });
      if (leadChanged) window.SiyuePlatform?.event(next.inLeadPool ? 'lead_added' : 'lead_removed', { subject: r.subject });
      if (view === 'leads' && !next.inLeadPool) closeRecord();
    });
    var actions = el('nav', 'record-pane-actions');
    actions.setAttribute('aria-label', '记录详情');
    var editTab = el('button', 'btn btn-outline-primary', '学生登记');
    var reportTab = el('button', 'btn btn-outline-primary', '诊断报告');
    editTab.type = reportTab.type = 'button';
    form.id = 'record-student-pane';
    var reportPane = el('div');
    reportPane.id = 'record-report-pane';
    editTab.setAttribute('aria-controls', form.id);
    reportTab.setAttribute('aria-controls', reportPane.id);
    editTab.onclick = function () { selectPane(false, true); };
    reportTab.onclick = function () { selectPane(true, true); };
    actions.append(editTab, reportTab);
    body.append(actions, form, reportPane);
    reportPane.append(el('p', 'muted small', '共答 ' + (r.asked || 0) + ' 题' + (r.mode === 'screen' ? '，整体筛查' : '') + '。'));
    var insights = el('div');
    var reportOpened = false;
    if (window.SiyueReportInsights) reportPane.append(insights);

    async function loadInsights() {
      insights.replaceChildren(el('p', 'muted small', '正在加载诊断分析与练习…'));
      try {
        var result = el('div');
        insights.append(result);
        await window.SiyueReportInsights.historical(result, r, child.id, topics);
        insights.firstElementChild.remove();
      } catch {
        var retry = el('button', 'btn btn-outline-primary', '重新加载');
        retry.type = 'button';
        retry.onclick = loadInsights;
        insights.replaceChildren(el('p', null, '诊断分析与练习加载失败。'), retry);
      }
    }

    function selectPane(showReport, updateUrl) {
      line2.style.display = showReport ? 'none' : '';
      form.hidden = showReport;
      reportPane.hidden = !showReport;
      editTab.setAttribute('aria-pressed', String(!showReport));
      reportTab.setAttribute('aria-pressed', String(showReport));
      if (updateUrl) {
        var url = new URL(location.href);
        if (showReport) url.searchParams.set('report', '1');
        else url.searchParams.delete('report');
        history.replaceState(history.state, '', url);
        det.scrollTop = 0;
      }
      if (showReport && !reportOpened) {
        reportOpened = true;
        window.SiyuePlatform?.event('report_opened', {subject:r.subject});
        if (window.SiyueReportInsights) loadInsights();
      }
    }
    selectPane(report, false);

    var row = el('div', 'rec-actions');
    if (r.targets && r.targets.length) {
      var re = el('a', 'btn', '再测一次');
      re.href = retestHref(r.targets, r.subject);
      row.appendChild(re);
    }
    var del = el('button', 'btn btn-outline-danger danger', '删除这条记录');
    del.type = 'button';
    del.addEventListener('click', function () {
      if (!confirm('删除这条诊断记录？')) return;
      CC.removeRecord(child.id, r.key);
      closeRecord();
    });
    row.appendChild(del);
    body.appendChild(row);
    shell.appendChild(body);
    det.appendChild(shell);
    det.addEventListener('cancel', function (event) { event.preventDefault(); closeRecord(); });
    det.addEventListener('click', function (event) { if (event.target === det) closeRecord(); });
    return det;
  }

  function statusText(r) {
    if (r.student && r.student.inLeadPool === true) return '已加入线索池';
    if (r.student && (r.student.name || r.student.grade || r.student.contact || r.student.note || r.student.teacher || r.student.trialIntent)) return '已登记';
    return '待登记';
  }

  function focusText(r) {
    var ids = [].concat(r.weak || [], r.shaky || []);
    return ids.length ? nameOf(ids[0]) + (ids.length > 1 ? '等 ' + ids.length + ' 个' : '') : (r.label || '未发现薄弱点');
  }

  function appendRecordRow(tbody, owner, r) {
    var tr = el('tr', 'rec');
    tr.dataset.child = owner.id;
    tr.dataset.record = r.key;
    var student = r.student || {};
    var displayName = student.name || owner.name || '待登记学生';
    var identity = el('td');
    identity.append(el('strong', null, displayName), el('span', 'cell-sub', r.label || '诊断'));
    tr.append(identity, el('td', null, SUBJECT_NAME[r.subject] || '数学'), el('td', null, student.grade || owner.grade || '—'), el('td', 'record-focus', focusText(r)));
    var state = el('td');
    state.append(tag(statusText(r) === '待登记' ? 'shaky' : statusText(r) === '已加入线索池' ? 'ok' : 'sub', statusText(r)));
    tr.append(state, el('td', 'record-date-cell', fmt(r.savedAt) || '—'));
    var action = el('td', 'record-row-action');
    function button(label, report) {
      var open = el('button', 'btn btn-link record-link-button ' + (report ? 'record-report-button' : 'record-student-button'), label);
      open.type = 'button';
      open.onclick = function () {
        if (activeRecord) return;
        requestedChild = owner.id;
        requestedRecord = r.key;
        var url = new URL(location.href);
        url.searchParams.set('child', owner.id);
        url.searchParams.set('record', r.key);
        if (report) url.searchParams.set('report', '1');
        history.pushState({recordDrawer: true, recordFilter}, '', url);
        showRecord(owner, r, open, report);
      };
      action.append(open);
      return open;
    }
    var reportButton = button('查看报告', true);
    var studentButton = button(statusText(r) === '待登记' ? '登记学生' : '学生信息', false);
    tr.append(action);
    tbody.append(tr);
    return reportRequested() ? reportButton : studentButton;
  }

  function renderPicker() {
    picker.replaceChildren();
    var label = el('label', null, '记录范围');
    var filter = el('select');
    filter.className = 'form-select';
    filter.setAttribute('aria-label', '记录范围');
    function add(value, title) {
      var option = el('option', null, title);
      option.value = value;
      filter.append(option);
    }
    add('all', '全部学生');
    add('guest', '未关联档案');
    CC.list().forEach(function (child) { add(child.id, child.name); });
    filter.value = recordFilter;
    filter.onchange = function () {
      recordFilter = filter.value;
      requestedRecord = '';
      requestedChild = recordFilter === 'all' ? '' : recordFilter;
      var url = new URL(location.href);
      url.searchParams.delete('record');
      url.searchParams.delete('report');
      if (requestedChild) url.searchParams.set('child', requestedChild);
      else url.searchParams.delete('child');
      history.replaceState(null, '', url);
      render();
    };
    label.append(' ', filter);
    var tabs = el('nav', 'record-tabs');
    tabs.setAttribute('aria-label', '记录视图');
    var recordsTab = el('a', null, '诊断记录');
    recordsTab.href = 'history.html' + (requestedChild ? '?child=' + encodeURIComponent(requestedChild) : '');
    var leadParams = new URLSearchParams({view:'leads'});
    if (requestedChild) leadParams.set('child', requestedChild);
    var leadsTab = el('a', null, '线索池'); leadsTab.href = 'history.html?' + leadParams;
    (view === 'leads' ? leadsTab : recordsTab).setAttribute('aria-current', 'page');
    tabs.append(recordsTab, leadsTab);
    picker.append(tabs, label);
  }

  function render() {
    renderPicker();
    var subjects = el('select');
    subjects.className = 'form-select';
    subjects.setAttribute('aria-label', '学科筛选');
    SUBJECTS.forEach(function (pair) {
      var option = el('option', null, pair[0] ? pair[1] : '全部学科');
      option.value = pair[0];
      subjects.append(option);
    });
    subjects.value = subjectSel;
    subjects.onchange = function () { subjectSel = subjects.value; renderResults(true); };
    var subjectField = el('label', null, '学科');
    subjectField.append(subjects);
    picker.append(subjectField);
    var searchField = el('label', 'record-search', '搜索');
    var search = el('input'); search.type = 'search'; search.className = 'form-control'; search.placeholder = '学生、老师、记录或知识点'; search.value = textFilter;
    var composing = false;
    function updateSearch() {
      if (textFilter === search.value) return;
      textFilter = search.value;
      renderResults();
    }
    search.addEventListener('compositionstart', function () { composing = true; });
    search.addEventListener('compositionend', function () { composing = false; updateSearch(); });
    search.addEventListener('input', function (event) {
      if (!composing && !event.isComposing) updateSearch();
    });
    searchField.append(search); picker.append(searchField);
    renderResults(true);
  }

  function renderResults(refreshWeak) {
    var previous = content.querySelector('.record-list');
    var scrollLeft = previous?.querySelector('.record-table-scroll')?.scrollLeft || 0;
    var leads = view === 'leads';
    var needle = textFilter.trim().toLowerCase();
    var rows = CC.recordsAll().filter(function (row) {
      return (recordFilter === 'all' || recordFilter === row.childId) &&
        (!subjectSel || row.record.subject === subjectSel) && (!leads || row.record.student?.inLeadPool === true) && (!needle || (function () {
          var owner = CC.get(row.childId) || {};
          var record = CC.presentRecord(row.record);
          var ids = [].concat(record.targets || [], record.weak || [], record.shaky || []);
          var fields = [owner.name, record.label, record.student?.name, record.student?.contact, record.student?.teacher];
          return fields.concat(ids, ids.map(nameOf)).join(' ').toLowerCase().includes(needle);
        })());
    });
    var section = el('section', 'card kid-section record-list');
    var heading = el('div', 'record-list-head');
    heading.append(el('h2', null, leads ? '线索池列表' : '诊断记录'), el('span', null, '共 ' + rows.length + ' 条'));
    section.append(heading);
    var opened = null;
    if (rows.length) {
      heading.append(el('span', 'record-scroll-hint', '左右滑动查看更多'));
      var scroll = el('div', 'table-responsive record-table-scroll');
      var table = el('table', 'table table-vcenter card-table record-table');
      var thead = el('thead'); var hr = el('tr');
      ['学生 / 记录','学科','年级','复核知识点','登记状态','诊断时间','操作'].forEach(function (name) { var th = el('th', null, name); th.scope = 'col'; hr.append(th); });
      thead.append(hr); var tbody = el('tbody'); table.append(thead, tbody); scroll.append(table); section.append(scroll);
      rows.forEach(function (row) {
        var owner = CC.get(row.childId) || {id: row.childId, name: '', grade: ''};
        var record = CC.presentRecord(row.record);
        var opener = appendRecordRow(tbody, owner, record);
        if (requestedRecord === record.key && (!requestedChild || requestedChild === owner.id)) opened = {owner:owner, record:record, opener:opener};
      });
    }
    if (!rows.length) {
      const filtered = subjectSel || recordFilter !== 'all' || needle;
      const message = filtered ? '当前筛选范围内没有记录。' : leads
        ? '在诊断记录中登记学生并勾选「加入线索池」后，即可在这里查看。'
        : '完成一次诊断后，可以在这里登记学生信息。';
      section.append(el('p', 'kid-empty', message));
      if (!leads && !filtered) {
        const start = el('a', 'btn btn-primary', '开始诊断');
        start.href = '../v2/';
        section.append(start);
      }
    }
    if (requestedRecord && !opened) {
      var match = CC.recordsAll().find(function (row) {
        return row.record.key === requestedRecord && (!requestedChild || row.childId === requestedChild) &&
          (!leads || row.record.student?.inLeadPool === true);
      });
      if (match) {
        var owner = CC.get(match.childId) || {id: match.childId, name: '', grade: ''};
        opened = {owner, record: CC.presentRecord(match.record), opener: null};
      } else {
        section.append(el('p', 'kid-empty', '未找到这条诊断记录。'));
      }
    }
    if (refreshWeak) content.replaceChildren(section);
    else if (previous) previous.replaceWith(section);
    else content.prepend(section);
    var tableScroll = section.querySelector('.record-table-scroll');
    if (tableScroll) tableScroll.scrollLeft = scrollLeft;
    if (refreshWeak && !leads && recordFilter !== 'all') content.append(weakSection({id: recordFilter}));
    if (refreshWeak && !leads && recordFilter === 'all' && window.SiyueBlind) {
      var local = window.SiyueBlind.list({subject: subjectSel || null});
      if (local.length) {
        var weak = el('section', 'kid-section');
        weak.append(el('h2', null, '本机盲区'));
        var ul = el('ul', 'wk-list');
        local.forEach(function (row) { ul.append(topicRow(row.id, row)); });
        weak.append(ul);
        content.append(weak);
      }
    }
    if (opened && !activeRecord) showRecord(opened.owner, opened.record, opened.opener, reportRequested());
  }

  function updateTitles() {
    var head = document.querySelector('main h1');
    if (head) head.textContent = view === 'leads' ? '线索池' : '诊断记录';
    document.title = (view === 'leads' ? '线索池' : '诊断记录') + ' · 学情诊断';
  }
  updateTitles();
  window.addEventListener('popstate', function (event) {
    var current = dismissRecord();
    var params = new URLSearchParams(location.search);
    view = params.get('view') || '';
    requestedChild = params.get('child') || '';
    requestedRecord = params.get('record') || '';
    recordFilter = requestedRecord && event.state && event.state.recordFilter
      ? event.state.recordFilter : (requestedChild || 'all');
    updateTitles();
    render();
    if (current && !activeRecord) restoreRecordFocus(current);
  });
  async function importLastReport() {
    // 旧版向导只存最近的报告。标记已经处理的旧报告，使删除历史后不会再导入。
    var historyStore = window.SiyueStorage || (typeof localStorage === 'undefined' ? null : localStorage);
    var saved = JSON.parse(historyStore.getItem('kg:wizard:lastReport:v1') || 'null');
    if (!saved || saved.runId || !saved.subject || !Number.isFinite(saved.ts) ||
        !Array.isArray(saved.session?.answers) || !Array.isArray(saved.session.targets) || !saved.session.attempts) return;
    var key = window.WizardSession.historyKey(saved);
    var marker = 'kg:wizard:importedHistory:v1';
    if (historyStore.getItem(marker) === key) return;
    if (!CC.hasRecord('guest', key)) {
      var response = await fetch('../data/dependencies.json');
      if (!response.ok) return;
      var edges = await response.json();
      var prereqs = {};
      edges.forEach(function (edge) { (prereqs[edge.topicId] ||= []).push({id: edge.prerequisiteId}); });
      if (!CC.saveRecord('guest', window.WizardSession.historyRecord(saved, {prereqs: prereqs}))) return;
    }
    historyStore.setItem(marker, key);
  }
  var loadNames = fetch('../data/topics.json').then(function (response) { return response.json(); })
    .then(function (rows) { topics = Object.fromEntries(rows.map(function (topic) { return [topic.id, topic]; })); });
  Promise.allSettled([loadNames, importLastReport()]).then(render);
})();
