// Adapt the FIN-6 delta bridge to the original native SVG, retaining the
// source rows, export hooks and both layouts. No threshold or netting.
(() => {
  const dialog = document.querySelector('#edition');
  const open = document.querySelector('#open-edition');
  const fen = raw => {
    if (!/^-?\d+(?:\.\d{1,2}0*)?$/.test(raw)) throw Error('金额精度待核');
    const [whole, part=''] = raw.replace('-', '').split('.');
    return (BigInt(whole)*100n + BigInt((part+'00').slice(0,2))) * (raw.startsWith('-')?-1n:1n);
  };
  const display = value => {
    const n = Number(value)/1e10;
    return (value<0n?'−':value>0n?'+':'') + (value && Math.abs(n)<.005 ? '<0.01' : Math.abs(n).toFixed(2)) + ' 亿';
  };
  const yuan = n => (n<0n?'-':'')+(n<0n?-n:n)/100n+'.'+String((n<0n?-n:n)%100n).padStart(2,'0');
  // Decimal's default precision, half-even, for the independent SVG audit.
  function unitScale(span, width) {
    if (!span) return 'ZERO_ONLY';
    const den=100n*BigInt(width);
    let power=0;
    while(span < den*10n**27n){span*=10n;power++}
    let q=span/den, r=span%den;
    if(2n*r>den || (2n*r===den && q%2n)) q++;
    return String(q)+'e-'+power;
  }
  function bridge(svg) {
    const bars = [...svg.querySelectorAll('.editorial-bridge-money')];
    const first = bars[0].dataset, last = bars.at(-1).dataset;
    if (first.kind!=='start'||last.kind!=='total') throw Error('缺少起止金额');
    const origin = fen(first.signedYuan);
    let sum = origin;
    const delta = bars.slice(1,-1).every(b=>b.dataset.kind==='step') && /_prior\b/.test(first.sourceReference) &&
      first.sourceReference.replace(/_prior\b/g,'') === last.sourceReference;
    const points = bars.map((bar,i)=>{
      const d=bar.dataset, amount=fen(d.signedYuan), prior=sum;
      if (d.kind==='step') sum+=amount;
      else if ((i===0?'start':'total')!==d.kind || amount!==sum) throw Error('检查点不闭合');
      if (sum!==fen(d.cumulativeYuan)) throw Error('累计金额不闭合');
      return [d.kind==='step'?prior-(delta?origin:0n):0n,sum-(delta?origin:0n)];
    });
    const mobile=svg.viewBox.baseVal.width===330;
    const [left,right]=mobile?[16,314]:[330,790];
    const levels=points.flat().map(Number), lo=Math.min(...levels), hi=Math.max(...levels);
    const x=v=>left+(Number(v)-lo)/(hi-lo||1)*(right-left);
    const ends=points.flat();
    const scale=unitScale(ends.reduce((a,b)=>a>b?a:b)-ends.reduce((a,b)=>a<b?a:b),right-left);
    const terms=ref=>ref.startsWith('[')?JSON.parse(ref):[[ref,1]];
    const priorTerms=delta?terms(first.sourceReference).map(([k,c])=>[k,-c]):[];
    const axis=svg.querySelector('[data-zero-axis]');
    if (axis) axis.setAttribute('d','M'+x(0)+' 64 V'+(svg.viewBox.baseVal.height-12));
    svg.querySelectorAll('path[stroke-dasharray]:not([data-zero-axis])').forEach(e=>e.remove());
    const text=[...svg.querySelectorAll('text')];
    text[0].textContent=delta?'同比变动桥 · 亿元':'有符号累计桥 · 亿元';
    text[1].textContent=delta?'起止金额见右列，图条从零累计变动':'零轴起算，检查点不重复加总';
    bars.forEach((bar,i)=>{
      const [a,b]=points[i];
      bar.setAttribute('x',Math.min(x(a),x(b)));
      bar.setAttribute('width',Math.abs(x(a)-x(b)));
      const d=bar.dataset;
      const level=fen(d.signedYuan);
      if(delta){
        if(d.kind!=='step'){
          d.levelYuan=d.signedYuan;
          d.levelReference=d.sourceReference;
          d.sourceReference=JSON.stringify([...terms(d.sourceReference),...priorTerms]);
          d.signedYuan=yuan(b);
        }
        d.beforeYuan=yuan(a);
        d.afterYuan=d.cumulativeYuan=yuan(b);
        d.scaleYuanPerUnit=scale;
      }
      bar.dataset.plotStartFen=String(a);
      bar.dataset.plotEndFen=String(b);
      const label=bar.previousElementSibling;
      if (label?.localName==='text') label.textContent=display(level);
      const tail=bar.nextElementSibling;
      if (tail?.localName==='text' && tail.textContent.startsWith('累计'))
        tail.textContent=(delta?'累计变动 ':'累计 ')+display(b);
    });
    svg.dataset.readingAxis=delta?'change':'level';
  }
  const chartTheme = `@media(prefers-color-scheme:dark){
    svg{background:#142327}
    text{fill:#e4ebe9}text[stroke]{stroke:#142327}
    rect[fill="#FFFEFB" i],rect[fill="#ffffff" i],rect[fill="#f8f7f2" i]{fill:#142327}
    rect[fill="#f6f7f8" i],rect[fill="#e4e4de" i],rect[fill="#e9efeb" i],rect[fill="#e8eeeb" i],rect[fill="#e7eeeb" i]{fill:#1a2b30}
    rect[fill="#3f4650" i]{fill:#d3dcdd}
    rect[fill="#aeb5bc" i]{fill:#74878e}
    text[fill="#239878" i],text[fill="#16824a" i]{fill:#5cc6a2}
    text[fill="#cd7271" i],text[fill="#c2362e" i]{fill:#ffaaa5}
    .editorial-bridge-money[fill="#263f47" i]{fill:#c9d6d9}
    .editorial-bridge-money[fill="#239878" i]{fill:#45b892}
    .editorial-bridge-money[fill="#cd7271" i]{fill:#e0928f}
  }`;
  function separateLabels(svg) {
    const labels=[...svg.querySelectorAll('text')].filter(t=>t.getBoundingClientRect().width);
    const scale=svg.getBoundingClientRect().width/svg.viewBox.baseVal.width;
    if (!scale) return;
    labels.sort((a,b)=>a.getBoundingClientRect().top-b.getBoundingClientRect().top);
    const boxes=labels.map(t=>t.getBoundingClientRect());
    for(let i=0;i<labels.length;i++)for(let j=0;j<i;j++){
      const a=boxes[i],b=boxes[j];
      const dy=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
      const dx=Math.min(a.right,b.right)-Math.max(a.left,b.left);
      if(dy<=1||dx<=1)continue;
      const bottom=a.top>b.top?i:j, target=labels[bottom];
      if (dy/scale<9 && target.hasAttribute('y')){
        target.setAttribute('y',Number(target.getAttribute('y'))+(dy+1)/scale);
        boxes[bottom]=target.getBoundingClientRect();
      }
    }
  }
  function enhance(doc) {
    const style=doc.createElement('style');
    style.textContent=`
      body,body :is(h1,h2,h3,p,table,button){font-family:system-ui,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums lining-nums}
      details table{display:block;min-width:0!important;max-width:100%;overflow:auto}
      @media(prefers-color-scheme:dark){
        html,body,body :where(main,section,header,footer,figure,details,div,article,aside,nav,table,tr,th,td,summary,p,h1,h2,h3,button,blockquote,figcaption,span,small,strong,b,a,li,em){
          color:#e4ebe9!important;background-color:#0f1a1d!important;border-color:#40575b!important}
        body :is(figure,details,th,button){background:#142327!important}
        body :is(a,summary,button){color:#5cc6a2!important}
      }`;
    doc.head.append(style);
    const collapsed=[...doc.querySelectorAll('details:not([open])')];
    collapsed.forEach(d=>d.open=true);
    for(const svg of doc.querySelectorAll('svg')){
      if(dialog && svg.querySelector('.editorial-bridge-money')){
        try {bridge(svg)} catch(error){
          const note=doc.createElement('p');
          note.textContent='变动桥未通过复算，已省略。'+error.message;
          svg.replaceWith(note);continue;
        }
      }
      // A single source identical to its checkpoint is one disclosed amount.
      const revenue=svg.querySelector('[data-chain-node="revenue"]');
      if(revenue){
        for(const n of svg.querySelectorAll('[data-chain-node="revenue"],[data-chain-source="revenue"][data-chain-target^="pool-"]'))
          n.setAttribute('fill','#426972');
        const sources=svg.querySelectorAll('[data-chain-role="source"]');
        if(sources.length===1 && sources[0].dataset.chainTerms===revenue.dataset.chainTerms &&
           sources[0].dataset.chainNodeYuan===revenue.dataset.chainNodeYuan){
          const labels=[...svg.querySelectorAll('text')];
          const a=labels[2], b=labels[4];
          if(a && b && a.textContent.replace(/^01 +/,'')===b.textContent &&
             labels[3].textContent===labels[5]?.textContent){
            a.remove();labels[3].remove();
            labels[5].setAttribute('fill','#426972');
          }
        }
      }
      // Normalize printed monetary labels only. Original tables, title values,
      // rates, per-share measures and physical units stay untouched.
      const hasYi=[...svg.querySelectorAll('text')].some(t=>/亿/.test(t.textContent));
      for(const t of svg.querySelectorAll('text')){
        if(t.childElementCount || !hasYi)continue;
        // A clipped caption can repeat the value already printed on the adjacent bar.
        const clipped=t.textContent.match(/([\d,.]+)万…$/);
        const amount=t.nextElementSibling?.nextElementSibling?.dataset.exactYuan;
        if(clipped && amount && Number(clipped[1].replaceAll(',',''))*10000===Math.abs(Number(amount))){
          t.textContent=t.textContent.replace(/[-+−]?[\d,.]+万…$/,'');
        }
        t.textContent=t.textContent.replace(/([\d,]+(?:\.\d+)?)\s*(万元|万|元)(?=$|[…（()）\s，；、])/g,
          (raw,n,u)=>{
            const value=Number(n.replaceAll(',',''))/(u==='元'?1e8:1e4);
            if(!Number.isFinite(value))return raw;
            return (value>0&&value<.005?'<0.01':value.toFixed(2))+'亿';
          });
      }
      separateLabels(svg);
      const skin=doc.createElementNS('http://www.w3.org/2000/svg','style');
      skin.textContent=chartTheme;svg.append(skin);
    }
    collapsed.forEach(d=>d.open=false);
    doc.body.dataset.readingEdition='v3';
  }
  if (!dialog) {
    enhance(document);
    return;
  }
  function read(href,restore=false){
    const tracked=location.protocol!=='file:';
    if(!dialog.open && tracked && !restore){
      dialog.dispatchEvent(new Event('beforeedition'));
      history.pushState({edition:href},'',location.href);
    }
    const page=document.createElement('object');
    page.type='text/html';page.data=href;page.setAttribute('aria-label','完整财报研究');
    const original=dialog.querySelector('a');
    original.href=href;
    page.onload=()=>{
      const doc=page.contentDocument;
      // Pages redirects an HTML file to the same path without its suffix.
      if(!doc || doc.location.origin!==location.origin)return;
      const path=doc.location.pathname;
      if(path!==href && path+'.html'!==href)return;
      enhance(doc);
      // Keyboard events inside the same-origin object do not bubble to the dialog.
      doc.addEventListener('keydown',event=>{
        if(event.key!=='Escape' || event.defaultPrevented || event.isComposing ||
           !dialog.open || !page.isConnected || page.contentDocument!==doc)return;
        event.preventDefault();
        if(!event.repeat)dismiss();
      });
      if(!tracked)return;
      if(history.state?.chapter)position(doc,history.state.chapter);
      // Keep chapter traversal on the same history owner as the dialog.
      doc.addEventListener('click',event=>{
        const link=event.target.closest('a[href^="#"]');
        if(!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
           event.shiftKey || event.altKey || link.target || link.hasAttribute('download'))return;
        const id=decodeURIComponent(link.hash.slice(1));
        const target=doc.getElementById(id);
        if(!target || history.state?.edition!==href)return;
        event.preventDefault();
        if(history.state.chapter!==id){
          history.pushState({edition:href,chapter:id,depth:(history.state.depth||0)+1},'',location.href);
        }
        position(doc,id);
      });
    };
    dialog.querySelector('.pages').replaceChildren(page);
    dialog.showModal();
  };
  open.onclick=()=>read(document.querySelector('#read').getAttribute('href'));
  document.querySelectorAll('#company-cards article a').forEach(link=>{
    link.addEventListener('click',event=>{
      if(location.protocol==='file:' || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)return;
      event.preventDefault();
      read(link.getAttribute('href'));
    });
  });
  function position(doc,id){
    const target=id && doc.getElementById(id);
    if(!target){doc.defaultView.scrollTo({top:0,behavior:'instant'});return}
    for(let el=target;el;el=el.parentElement)if(el.matches('details'))el.open=true;
    target.scrollIntoView({behavior:'instant'});
  }
  window.addEventListener('popstate',event=>{
    const state=event.state;
    if(!state?.edition){
      if(dialog.open)dialog.close();
      return;
    }
    const doc=dialog.querySelector('object')?.contentDocument;
    if(!dialog.open){
      const link=Array.from(document.querySelectorAll('#company-cards article a,#read'))
        .find(a=>a.getAttribute('href')===state.edition);
      if(link)read(state.edition,true);
    }else if(doc){
      // Native scroll restoration finishes after popstate.
      requestAnimationFrame(()=>{if(dialog.open)position(doc,state.chapter)});
    }
  });
  function dismiss(){
    const state=history.state;
    if(state?.edition)history.go(-1-(state.depth||0));
    else dialog.close();
  }
  dialog.querySelector('button').onclick=dismiss;
  dialog.oncancel=event=>{event.preventDefault();dismiss()};
  // A history-driven close has already traversed; it must not back up again.
  dialog.onclose=()=>{if(!dialog.open)dialog.querySelector('.pages').replaceChildren()};
})();
