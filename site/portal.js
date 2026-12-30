(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  const all = s => Array.from(document.querySelectorAll(s));
  const reports = JSON.parse($('#source').textContent);
  const picker = $('#choose'), query = $('.query'), period = $('#period');
  const rows = all('article'), filters = all('.filter');
  const topics = {cash:'利润与现金', investment:'再投资', quality:'扣非', gross:'毛利',
                  interest:'利息收支', service:'保险服务', markets:'投资损益', delivery:'结转'};
  const state = new URLSearchParams(location.search);
  const initial = $('#read').getAttribute('href');
  const put = (key, value) => value ? state.set(key, value) : state.delete(key);
  let lastHistory=-1000, pendingHistory, pendingHash;
  function save(hash = location.hash, flush = false) {
    if (location.protocol === 'file:') return;
    const params = state.toString();
    const dest=location.pathname+(params?'?'+params:'')+hash;
    clearTimeout(pendingHistory);
    pendingHash=null;
    if(location.pathname+location.search+location.hash===dest)return;
    const commit=()=>{pendingHash=null;history.replaceState(history.state,'',dest);lastHistory=performance.now()};
    const delay=160-(performance.now()-lastHistory);
    if(flush || delay<=0)commit();else {pendingHash=hash;pendingHistory=setTimeout(commit,delay)}
  }
  // Amounts, deltas and scenarios are computed in exact yuan by the compiler.
  // Only plotting coordinates and abbreviated labels use floating point.
  function yi(raw) {
    const value = Number(raw) / 1e8;
    if (value && Math.abs(value) < .005) return value.toFixed(6).replace('-', '−');
    return value.toLocaleString('zh-CN', {minimumFractionDigits:2,maximumFractionDigits:2}).replace('-', '−');
  }
  function signed(raw) {return (Number(raw) > 0 ? '+' : '') + yi(raw)}
  function line(parent, tag, value, cls='') {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = value;
    parent.append(el);
    return el;
  }
  const lenses = new Map(all('template[data-report]').map(n => [n.dataset.report+'|'+n.dataset.lens,n]));
  function switchView(t,r) {
    const path = picker.value, buttons=$('#views'), target=$('#interpretation');
    const q=lenses.get(path+'|'+t.id), chain=['cash','investment'].includes(t.id) && lenses.get(path+'|cash-chain');
    buttons.replaceChildren();
    const options=[['原始两期','level',null]];
    if(q) options.push(['变动归因','drivers',q]);
    if(chain) options.push(['利润到现金','chain',chain]);
    function activate(id, node) {
      for(const b of buttons.children) b.setAttribute('aria-pressed',String(b.dataset.lens===id));
      target.replaceChildren(); if(node) target.append(node.content.cloneNode(true));
      target.hidden=!node; $('#chart').hidden=!!node; $('#proof').hidden=!!node;
    }
    if(options.length>1) for(const [title,id,node] of options) {
      const b=line(buttons,'button',title); b.type='button'; b.dataset.lens=id;
      b.onclick=()=>{activate(id,node);put('lens',id==='level'?'':id);save('#reader')};
    }
    buttons.hidden=options.length===1;
    const selected=options.find(o=>o[1]===state.get('lens')) || options[0];
    activate(selected[1],selected[2]);
    if(selected[1]==='level')put('lens','');
  }
  function draw(t, r) {
    switchView(t,r);
    $('#question').textContent = t.question;
    const chart = $('#chart'), audit = $('#audit');
    chart.replaceChildren();
    audit.replaceChildren();
    $('#proof').open = false;
    const series = t.prior ? ['prior','current'] : ['current'];
    const info = line(chart, 'div', '', 'legend');
    for (const key of series) line(info, 'span', key === 'prior' ? r.prior : r.period, key);
    line(info,'span','亿元');
    const nums = series.flatMap(key => t[key].yuan.map(Number));
    const low = Math.min(0, ...nums), span = Math.max(0, ...nums) - low || 1;
    if (low<0) line(info,'span','红色为负值','negative-key');
    const zero = -low / span * 100;
    t.labels.forEach((label,i) => {
      const group = line(chart, 'div', '', 'measure');
      line(group,'strong',label);
      const stacks = line(group,'div','','stacks');
      for (const key of series) {
        const amount = t[key].yuan[i], v = Number(amount);
        const bar = line(stacks,'div','',key);
        const rail = line(bar,'div','','rail');
        rail.style.setProperty('--zero',zero+'%');
        const rect = line(rail,'i','',v < 0 ? 'negative' : '');
        rect.style.left = (Math.min(v,0)-low)/span*100+'%';
        rect.style.width = Math.abs(v)/span*100+'%';
        const num = line(bar,'span',yi(amount));
        num.setAttribute('aria-label',(key==='prior'?r.prior:r.period)+' '+amount+' 元');
      }
    });
    const [left,right,total] = t.labels;
    const op = t.sign < 0 ? ' − ' : ' + ';
    line(audit,'b',total+' = '+left+op+right);
    for (const key of series) {
      const s = t[key];
      line(audit,'p',(key==='prior'?r.prior:r.period)+' · 原件第 '+Array.from(new Set(s.pages)).join('、')+' 页');
      line(audit,'div',s.yuan[0]+op+'('+s.yuan[1]+') = '+s.yuan[2]+' 元','formula');
    }
    if (t.id==='service') line(audit,'p','费用按支出正数列示，原件如以负数列示则反向后扣减。');
    if (t.prior) {
      const [a,b] = t.effects;
      const summary = line(chart,'div','','finding');
      line(summary,'b',total+'同比变动 '+signed(t.change)+' 亿元');
      const parts=line(summary,'span','');
      line(parts,'span',left+'贡献 '+signed(a)+' 亿，');
      line(parts,'span',right+'贡献 '+signed(b)+' 亿。');
      line(audit,'p','同比变动（元）');
      line(audit,'div',a+' + ('+b+') = '+t.change,'formula');
      const box = line(audit,'div','','scenarios');
      line(box,'b','若只把一项固定在上年同期水平');
      line(box,'p','固定'+left+'，'+total+'为 '+yi(t.hold_left)+' 亿元。固定'+right+'，则为 '+yi(t.hold_right)+' 亿元。两个情景分别计算，不可叠加。');
    } else {
      line(chart,'div','只列本期。比较期缺少可核对的同口径输入。','finding');
    }
    if (t.segments) {
      const table = line(chart,'div','','breakdown');
      const paired = t.segments.every(s=>s.change!==null);
      const cols = paired ? ['毛利','毛利同比增减'] : ['收入','毛利'];
      const header = line(table,'div','');
      for (const value of ['本期分项 · 亿',...cols]) line(header,'span',value);
      line(audit,'b','分项收入与成本（元）');
      for (const s of t.segments) {
        const row=line(table,'div','');
        for (const value of [s.label,...(paired?[yi(s.gross),signed(s.change)]:[yi(s.revenue),yi(s.gross)])])
          line(row,'span',value);
        line(audit,'p',s.label+' · 第 '+Array.from(new Set(s.pages)).join('、')+' 页');
        line(audit,'div',s.revenue+' − '+s.cost+' = '+s.gross,'formula');
        if (paired) line(audit,'div','上年同期（第 '+Array.from(new Set(s.previous.pages)).join('、')+' 页） '+
          s.previous.revenue+' − '+s.previous.cost+' = '+s.previous.gross,'formula');
      }
      line(table,'p',paired?'两期分项收入和成本均与集团合计核对。':'只看本期构成。两期分项未完整核对，不推算增量。');
    }
    line(audit,'p',t.boundary);
    line(audit,'b','下一期如何验证');
    line(audit,'p',t.next_check);
    line(audit,'small',r.note);
  }
  function show(path, topic, focus=false) {
    const r = reports[path];
    picker.value = path;
    $('#meta').textContent = r.name+'　 /　 '+r.code+'　·　'+r.sector;
    const title = $('h1');
    title.replaceChildren();
    const split = r.story.indexOf('，') + 1;
    if (split >= 5 && split <= 11 && r.story.length - split <= 11) {
      title.append(r.story.slice(0,split),document.createElement('br'),r.story.slice(split));
    } else title.textContent = r.story;
    $('#dek').textContent = r.deck;
    $('#read').setAttribute('href',path);
    $('#read').setAttribute('aria-label','原版全文 '+r.name+r.period);
    $('#tabs').replaceChildren();
    const chosen = r.tests.find(t=>t.id===topic) || r.tests[0];
    put('report',path===initial?'':path);
    put('view',chosen===r.tests[0]?'':chosen.id);
    for (const t of r.tests) {
      if (r.tests.length===1) {
        line($('#tabs'),'strong',topics[t.id]);
        break;
      }
      const b = line($('#tabs'),'button',topics[t.id]);
      b.setAttribute('aria-pressed',String(t===chosen));
      b.onclick = () => {
        all('#tabs button').forEach(x => x.setAttribute('aria-pressed',String(x===b)));
        put('view',t===r.tests[0]?'':t.id);put('lens','');
        draw(t,r);
        save('#reader');
      };
    }
    draw(chosen,r);
    if (focus) {
      $('h1').focus({preventScroll:true});
      $('#reader').scrollIntoView();
    }
  }
  function select(path,focus) {put('lens','');show(path,null,focus); save('#reader')}
  picker.onchange = () => select(picker.value,false);
  all('.inspect').forEach(b => b.onclick = () => select(b.dataset.route,true));
  const normalize = s => s.normalize('NFKC').toLowerCase();
  let sector = filters.some(b=>b.dataset.filter===state.get('industry'))?state.get('industry'):'all';
  function refresh() {
    const words = normalize(query.value).trim().split(/\s+/);
    const found = new Set();
    let n=0;
    filters.forEach(b=>b.setAttribute('aria-pressed',String(sector===b.dataset.filter)));
    for (const row of rows) {
      const d = row.dataset;
      row.hidden = (sector!=='all' && sector!==d.sector) || (period.value && period.value!==d.period)
                   || !words.every(w=>normalize(d.search).includes(w));
      if (!row.hidden) {found.add(d.code);n++}
    }
    for (const group of all('.series')) {
      const visible = Array.from(group.querySelectorAll('article:not([hidden])'));
      group.hidden = !visible.length;
      visible.forEach((row,i)=>row.classList.toggle('continuation',i>0));
    }
    $('#live-count').textContent='显示 '+found.size+' / '+all('a.company').length+' 家公司 · '+n+' 篇报告';
    $('#empty-state').hidden = n!==0;
    put('q',query.value.trim());
    put('industry',sector==='all'?'':sector);
    put('period',period.value);
  }
  function filter() {refresh(); save('#companies')}
  // A queued filter belongs to the catalog entry, never to a reader pushed above it.
  $('#edition').addEventListener('beforeedition',()=>{if(pendingHash!=null)save(pendingHash,true)});
  query.oninput=period.onchange=filter;
  filters.forEach(b=>b.onclick=()=>{sector=b.dataset.filter; filter()});
  $('#reset').onclick=$('#clear').onclick=()=>{query.value=period.value='';sector='all';filter();query.focus()};
  query.value=state.get('q')||'';
  period.value=state.get('period')||'';
  if (period.selectedIndex<0) period.selectedIndex=0;
  show(Object.hasOwn(reports,state.get('report'))?state.get('report'):initial,state.get('view'));
  refresh();
  if (location.hash==='#updates') $('#companies').scrollIntoView();
})();

// Historical reports keep their signed bytes. Only re-space native labels
// in same-origin originals opened through a library link.
(() => {
  const repair = doc => {
    const collapsed=[...doc.querySelectorAll('details:not([open])')];
    collapsed.forEach(d=>d.open=true);
    for (const svg of doc.querySelectorAll('svg[data-chain-layout]')) {
      const labels=[...svg.querySelectorAll('text[y]')];
      const scale=svg.getBoundingClientRect().width/svg.viewBox.baseVal.width;
      if(!scale) continue;
      for(const [i,a] of labels.entries()) for(const b of labels.slice(i+1)){
        const u=a.getBoundingClientRect(),v=b.getBoundingClientRect();
        const dy=Math.min(u.bottom,v.bottom)-Math.max(u.top,v.top);
        if (dy<=1 || dy/scale>=9 || Math.min(u.right,v.right)-Math.max(u.left,v.left)<=1)continue;
        const target=u.top<v.top?a:b;
        target.setAttribute('y',Number(target.getAttribute('y'))-(dy+1)/scale);
      }
    }
    collapsed.forEach(d=>d.open=false);
    doc.body.dataset.originalSpacing='checked';
  };
  for(const link of document.querySelectorAll('#edition a,#read')){
    link.addEventListener('click',e=>{
      if (location.protocol==='file:' || e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||link.origin!==location.origin)return;
      const win=window.open(link.href,'_blank');
      if (!win)return;
      e.preventDefault();
      win.opener=null;
      const path=link.pathname;
      const start=Date.now();
      const timer=setInterval(()=>{
        if(win.closed || Date.now()-start>30000){clearInterval(timer);return}
        try {
          if(win.location.pathname!==path && win.location.pathname+'.html'!==path)return;
          const doc=win.document;
          if(doc.readyState!=='complete')return;
          clearInterval(timer);
          doc.fonts.ready.then(()=>repair(doc));
          win.addEventListener('resize',()=>repair(doc));
        } catch {clearInterval(timer)}
      },40);
    });
  }
})();
