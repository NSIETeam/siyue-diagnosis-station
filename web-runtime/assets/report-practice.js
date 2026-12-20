(function (win) {
  'use strict';
  function el(tag,text,cls) {
    const item=document.createElement(tag);
    if (text != null) item.textContent=text;
    if (cls) item.className=cls;
    return item;
  }
  const levels={basic:0,standard:1,advanced:2,challenge:2};
  function choose(bank, topics, excluded) {
    const ids=new Set(excluded), prompts=new Set(), results=new Map();
    for (const topic of topics) {
      const available=bank.filter(q => q.topicId===topic.id && q.prompt && !ids.has(q.id))
        .sort((a,b)=>(levels[a.difficulty]??1)-(levels[b.difficulty]??1));
      const picks=[];
      function take(q) {
        if (!q || ids.has(q.id) || prompts.has(q.prompt.trim())) return;
        picks.push(q);ids.add(q.id);prompts.add(q.prompt.trim());
      }
      for (const level of [0,1,2]) {
        take(available.find(q => (levels[q.difficulty]??1)===level && !prompts.has(q.prompt.trim())));
        if (picks.length===(topic.prerequisite?1:2)) break;
      }
      if (!topic.prerequisite && picks.length<2) take(available.find(q=>!ids.has(q.id)&&!prompts.has(q.prompt.trim())));
      results.set(topic.id,picks);
    }
    return results;
  }
  function safeUrl(url) {
    try {
      const parsed=new URL(url);
      if (['https:','http:'].includes(parsed.protocol) && !parsed.username && !parsed.password) return parsed.href;
    } catch {}
    return '';
  }
  function sourceLine(label,address) {
    const line=el('span',null,'cnm-practice-source');
    if (address) {
      const link=el('a',label||'查看原卷');
      link.href=address;link.target='_blank';link.rel='noopener noreferrer';
      line.append(link,el('small',address,'cnm-print-source'));
    } else if(label) line.append(label);
    return line;
  }
  let clearPrint;
  function printSheet(sheet,subject) {
    const copy=sheet.cloneNode(true);
    copy.id='print-practice-only';
    copy.querySelector('.cnm-practice-preview')?.setAttribute('open','');
    copy.setAttribute('aria-hidden','true');
    clearPrint?.();
    document.body.append(copy);
    function clear() { copy.remove();win.removeEventListener('afterprint',clear);clearPrint=undefined; }
    clearPrint=clear;
    win.addEventListener('afterprint',clear);
    win.SiyuePlatform?.event('practice_printed',{subject});
    try {win.print();} catch(err) {clear();throw err;}
  }
  function render(opts) {
    const sheet=el('section',null,'cnm-practice-sheet'), head=el('header',null,'cnm-practice-head');
    const logo=el('img',null,'cnm-practice-logo');
    logo.src=new URL(opts.base+'assets/icons/siyue-peiyou-logo.png',document.baseURI).href;logo.alt='思跃培优';
    head.append(logo,el('h2','巩固练习'),el('p',opts.subject+' · '+opts.topics.length+' 个知识点'));
    sheet.append(head);
    if (!opts.topics.length) {sheet.append(el('p','本次没有需要安排的薄弱点练习。'));return sheet;}
    const actions=el('div',null,'cnm-practice-actions');
    const print=el('button','打印题单 / 存 PDF'), teacher=el('label'), check=el('input');
    print.type='button';print.onclick=()=>printSheet(sheet,opts.subjectId);
    check.type='checkbox';check.onchange=()=>sheet.classList.toggle('teacher-edition',check.checked);
    teacher.append(check,' 含答案解析');actions.append(print,teacher);sheet.append(actions);
    const preview=el('details',null,'cnm-practice-preview');
    preview.append(el('summary','查看题目与来源'));
    sheet.append(preview);
    if (opts.historic) preview.append(el('p','这条旧记录没有逐题编号，练习可能包含当时做过的题。'));
    const picks=choose(opts.questions,opts.topics,opts.seenIds);
    let count=0;
    const drills=new Map(), emptyNotes=new Map();
    for (const topic of opts.topics) {
      const group=el('section',null,'cnm-practice-topic');
      group.append(el('h3',(topic.prerequisite?'先修自查 · ':'')+topic.name));
      for (const q of picks.get(topic.id)||[]) {
        const card=el('article',null,'cnm-practice-question');
        card.append(el('h4',++count+'．'+q.prompt));
        if (typeof q.figure==='string' && /^<svg[\s>]/.test(q.figure)) {
          const img=el('img',null,'cnm-practice-figure');img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(q.figure);img.alt='题目配图';card.append(img);
        }
        for (const c of q.choices||[]) card.append(el('div',c.key+'．'+c.text));
        card.append(el('small',q.sourceRef ? [q.sourceLabel, q.sourceRef].join(' · ') : '平台诊断题 · '+topic.name+' · 题号 '+q.id));
        const answer=q.choices?.find(c=>c.key===q.answer);
        card.append(el('p','参考答案　'+(answer?answer.key+'．'+answer.text:String(q.answer??''))+(q.explanation?'　'+q.explanation:''),'cnm-practice-answer'));
        group.append(card);
      }
      const extra=el('div'), empty=el('p','该点当前没有新的同点练习，可结合诊断错题口述解法。');
      drills.set(topic.id,extra);
      if (!picks.get(topic.id)?.length) emptyNotes.set(topic.id,empty);
      group.append(extra);
      if (emptyNotes.has(topic.id)) group.append(empty);
      preview.append(group);
    }
    const references=el('section',null,'cnm-practice-references');
    preview.append(references);
    let legacyRows=[], evidence, loading=false;

    function drawReferences() {
      const selected=new Map();
      for (const topic of opts.topics) {
        const rows=evidence?.byTopic.get(topic.id) || [];
        const papers=new Set();
        const differentPapers=rows.filter(({paper})=>{
          if (papers.has(paper.id)) return false;
          papers.add(paper.id);
          return true;
        });
        const recommended=[...new Set([...differentPapers,...rows])].slice(0,3);
        for (const {paper,number,source,kind,points} of recommended) {
          const title=paper.label.includes(String(paper.year))?paper.label:paper.year+' 年 · '+paper.label;
          addReference(paper.id,title,number,source.label,source.url,topic.name,[kind,points+' 分'].filter(Boolean).join(' · '));
        }
      }
      for (const {paper,item,url,source} of legacyRows) {
        if (paper.category!=='school' && !paper.custom && !evidence?.unavailable && win.SiyueExamEvidence?.practiceSources) continue;
        const topic=opts.topics.find(t=>t.id===item.topicId);
        if (!topic) continue;
        addReference(paper.paperId||paper.sourceId,paper.year+' 年 · '+paper.exam,item.no,source?.label,url,topic.name,
          [item.section,item.score?item.score+' 分':''].filter(Boolean).join(' · '));
      }
      function addReference(id,title,number,label,url,topic,detail) {
        const address=safeUrl(url);
        const key=JSON.stringify([id||address?.split('#')[0]||title,String(number)]);
        if (!selected.has(key)) selected.set(key,{title,number,label,address,detail,topics:new Set()});
        selected.get(key).topics.add(topic);
      }
      const heading=el('h3','原卷选做索引');
      const caption=el('p','每个考点最多推荐 3 道题库原卷题位，可按链接和题号找到题面作答。');
      const status=el('p',loading?'正在读取真题资料…':null,'cnm-practice-status');
      status.setAttribute('role','status');
      const list=el('ul');
      for (const {title,number,label,address,detail,topics} of selected.values()) {
        const row=el('li',null,'cnm-practice-reference');
        row.append(el('strong',title+' · 第 '+number+' 题'+(detail?' · '+detail:'')),
          el('span','考点：'+[...topics].join('、')));
        row.append(sourceLine(label,address));
        list.append(row);
      }
      if (!loading && evidence?.unavailable) {
        status.textContent=selected.size?'部分真题资料暂未加载，现已显示可用来源。':'真题资料暂未加载。';
        const retry=el('button','重试'); retry.type='button';retry.onclick=readEvidence;status.append(' ',retry);
      } else if (!loading && !selected.size) status.textContent='本次知识点暂未匹配到可用原卷题位。';
      references.replaceChildren(heading,caption,status,list);
    }

    sheet.updatePracticeSources=(data,custom=[])=>{
      legacyRows=win.SiyueReportExams.matches(data,opts.subjectId,opts.topics,opts.grade)
        .concat(custom.map(row=>({...row,paper:{...row.paper,custom:true}})));
      for (const topic of opts.topics) {
        const slot=drills.get(topic.id);
        const texts=new Set((picks.get(topic.id)||[]).map(q=>q.prompt.trim()));
        const variants=[];
        for (const {paper,item,source,url} of legacyRows) {
          if (item.topicId!==topic.id || !item.practice || texts.has(item.practice.trim())) continue;
          texts.add(item.practice.trim());
          const card=el('article',null,'cnm-practice-question');
          card.append(el('h4',item.practice),el('small','补充练习 · '+topic.name+' · 依据 '+paper.year+' 年 '+paper.exam+' 第 '+item.no+' 题'));
          card.append(sourceLine(source?.label,safeUrl(url)));
          if (item.solution) card.append(el('p','参考解法　'+item.solution,'cnm-practice-answer'));
          variants.push(card);
        }
        slot.replaceChildren(...variants);
        const empty=emptyNotes.get(topic.id);
        if (empty) empty.hidden=variants.length>0;
        win.SiyueQuestionMath?.render(slot);
      }
      drawReferences();
    };

    async function readEvidence() {
      if (!win.SiyueExamEvidence?.practiceSources || loading) return;
      loading=true;
      drawReferences();
      try {
        evidence=await win.SiyueExamEvidence.practiceSources({topics:opts.topics,subject:opts.subjectId,base:opts.base});
      } catch {
        evidence={byTopic:new Map(),unavailable:1};
      }
      loading=false;
      if (sheet.isConnected) drawReferences();
    }

    win.SiyueQuestionMath?.render(sheet);
    sheet.updatePracticeSources(opts.evidence,opts.custom);
    readEvidence();
    return sheet;
  }
  win.SiyueReportPractice={render,choose,printSheet};
})(window);
