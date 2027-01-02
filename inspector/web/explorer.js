"use strict";
// The exported demo and the live service use this same renderer.
const explorer = (() => {
  const titles={run:'Run explorer',memory:'Cache & memory',context:'Context & usage',compare:'Prompt comparison',events:'Events & sources',inspect:'Request JSON'};
  const phases={input:'User input',note:'Agent message',summary:'Public summary',tool:'Tool call',context:'Compaction',answer:'Response',orphan:'Tool result',error:'Error'};
  const symbols={input:'↗',note:'···',summary:'✦',tool:'›_',context:'⇥',answer:'✓',orphan:'?',error:'!'};
  let page='run',session=null,run=null,at=0,filter='all',timer=null,privateStep=false;
  let generation=0,monitorKey='',runAuto=true,selectedSample=null,renderKey='',listKey='';
  const list=()=>run?.steps||[];
  const stopped=()=>timer===null;
  const nodes=sel=>Array.from(document.querySelectorAll(sel));
  const duration=ms=>ms==null||ms<0?'':ms<1000?ms+' ms':(ms/1000).toFixed(ms%1000?1:0)+' s';
  const tag=(value,cls)=>el('span',value,'pill '+cls);
  const tone=step=>step.status==='Failed'?'fail':step.kind;
  const qty=(n,what)=>format(n)+' '+what+(n===1?'':'s');
  const requestName=q=>'T'+q.turn+' · R'+q.number;
  const refButton=(title,p)=>button(title+'  ↗',()=>{stop();openParts(title,[p]);},'source-link');

  function showPage(){
    const has=!!session;
    $('headline').textContent=titles[page];
    for(const tab of nodes('#views button')){
      tab.disabled=!has&&!['run','inspect'].includes(tab.dataset.view);
      if(tab.dataset.view===page)tab.setAttribute('aria-current','page');
      else tab.removeAttribute('aria-current');
    }
    $('dashboard').hidden=!has||page==='inspect';
    $('inspectorPage').hidden=page!=='inspect';
    $('empty').hidden=has||page==='inspect';
    for(const p of nodes('.page'))p.hidden=p.id!==page+'Page';
    if(page==='inspect'){
      $('privacy').hidden=true;
      $('sessions').hidden=true;$('follow').hidden=true;
      $('scope').textContent='LOCAL FILE INSPECTOR';
    }else{
      $('privacy').hidden=!report||report.demo;
      $('sessions').hidden=!has;
      $('follow').hidden=!!report?.demo||follow;
      if(report)$('scope').textContent=report.demo?(session?.title==='04-agent-run'?'SYNTHETIC EXAMPLE   /   NO MODEL CALLS':'LOCAL PYTHON REPLAY'):report.banner+'   /   '+(session?.origin||session?.mode||'LOCAL');
    }
  }
  function view(next){
    if(next!=='inspect')for(const field of nodes('#importList details[open]'))field.open=false;
    if(next!=='run'){stop();forget();}
    page=next;showPage();
    if(next==='memory'&&session)drawMemory();
    if(next==='run'&&session)paint();
  }
  function monitor(m,failed){
    if(!m&&!failed)return;
    const key=failed?'offline':m?.state;
    if(key===monitorKey)return;
    monitorKey=key;
    toggleMonitor(!['reading_logs','replay','batch'].includes(key));
  }
  function toggleMonitor(on){
    $('monitorBody').hidden=!on;
    $('monitorToggle').setAttribute('aria-expanded',String(on));
    $('monitorToggle').textContent=on?'Hide details':'Show details';
  }
  function forget(){privateStep=false;generation++;renderKey='';}
  function render(s){
    const switched=s?.id!==session?.id;
    if(switched){stop();runAuto=true;selectedSample=null;filter='all';forget();listKey='';}
    if(privateStep&&!switched){
      const now=s?.runs.find(x=>x.turn===run?.turn)?.steps[at];
      if(!now||!sameRef(now.source.ref,list()[at]?.source.ref))forget();
    }
    session=s;
    if(!s&&!['run','inspect'].includes(page))page='run';
    showPage();
    if(!s){
      run=null;generation++;
      for(const id of ['stageNote','stepContent','chapterList','promptPair','assemblyFlow','prompts','contextJson'])$(id).replaceChildren();
      comparisonGeneration++;comparisonKey='';closeContextJson();
      return;
    }
    const old=run;
    run=(runAuto?null:s.runs.find(x=>x.turn===old?.turn))||s.runs.at(-1);
    if(switched||old?.turn!==run?.turn){
      at=report.demo?Math.max(0,list().findIndex(x=>x.kind==='tool'&&x.status==='Failed')):Math.max(0,list().length-1);
      forget();filter='all';stop();
    }else if(runAuto&&!report.demo&&stopped())at=Math.max(0,list().length-1);
    at=Math.min(at,Math.max(0,list().length-1));
    $('runSelect').replaceChildren(...s.runs.map(x=>new Option('Turn '+x.turn+(x.explicit?'':' · inferred'),x.turn)));
    $('runSelect').value=String(run?.turn||'');
    $('runSelect').disabled=s.runs.length<2;
    $('runEmpty').hidden=!!list().length;
    $('theater').hidden=$('linksPanel').hidden=!list().length;
    if(page==='run')paint();
    if(page==='memory')drawMemory();
  }
  function pin(){runAuto=false;follow=false;$('follow').hidden=!!report.demo;}
  function setTurn(number,index=0){
    const next=session?.runs.find(x=>x.turn===number);if(!next)return;
    stop();pin();forget();run=next;at=index;filter='all';listKey='';
    $('runSelect').value=String(number);view('run');render(session);
  }
  function seek(index,manual=true){
    if(!list().length)return;
    if(manual)stop();
    if(list()[index]&&!matches(list()[index]))filter='all';
    pin();forget();at=Math.max(0,Math.min(index,list().length-1));paint();
  }
  function matches(s){return filter==='all'||filter===s.kind||(filter==='issue'&&['Failed','No result','Unpaired'].includes(s.status));}
  function updatePlay(){
    $('playSteps').textContent=stopped()?'▶':'Ⅱ';
    $('playSteps').setAttribute('aria-label',stopped()?'Play steps':'Pause playback');
    $('playSteps').title=stopped()?'Play steps':'Pause playback';
  }
  function stop(){clearTimeout(timer);timer=null;updatePlay();}
  function schedule(){
    clearTimeout(timer);
    timer=setTimeout(()=>{
      if(!list().length||page!=='run'||$('drawer').open){stop();return;}
      seek(at+1,false);
      if(at>=list().length-1)stop();else schedule();
    },2600/Number($('speed').value));
    updatePlay();
  }
  function play(){
    if(!stopped()){stop();return;}
    if(list().length<2)return;
    if(at===list().length-1)seek(0);
    pin();filter='all';paint();schedule();
  }
  function displayValue(value){
    if(value===undefined)return 'Field not present in this record.';
    if(Array.isArray(value)&&value.every(x=>typeof x?.text==='string'))return value.map(x=>x.text).join('\n');
    if(value?.type==='message'&&Array.isArray(value.content))return displayValue(value.content);
    if(typeof value==='string'){
      if(value.length<32768&&value.trimStart().startsWith('{')){
        try{const obj=JSON.parse(value);return obj.cmd&&typeof obj.cmd==='string'?obj.cmd:JSON.stringify(obj,null,2);}catch(_){}
      }
      return value;
    }
    return JSON.stringify(value,null,2);
  }
  async function fill(target,part,id,short=false){
    try{
      const source=await sourceEntry(part.ref);
      if(id!==generation)return;
      const item=JSON.parse(source.raw);
      const value=displayValue(fieldAt(item,part.ptr));
      const limit=short?320:4500;
      target.textContent=value.length>limit?value.slice(0,limit)+'…':(value||'(Empty field)');
      if(!short&&part===list()[at]?.source&&list()[at]?.kind==='tool'){
        const name=item.payload?.name||item.item?.tool||item.item?.type;
        if(typeof name==='string')$('stepKind').textContent='Tool call  /  '+name.slice(0,64);
      }
    }catch(error){if(id===generation)target.textContent=error.message;}
  }
  function paint(){
    if(!run||!list().length)return;
    const steps=list(),step=steps[at];
    $('runStatus').textContent=run.status;
    $('runStatus').className='pill '+(run.status==='Complete'?'live':run.status==='Interrupted'?'monitor-error':'soft');
    const elapsed=run.start!=null&&run.end!=null?duration(run.end-run.start):'';
    $('runMeta').textContent=[session.agent?'Subagent':'Agent run',elapsed].filter(Boolean).join(' · ');
    const counts=$('runCounts');
    counts.replaceChildren(button(run.requestCount?qty(run.requestCount,'request'):'No request metrics',()=>view('memory')),
      button(qty(run.tools,'tool call'),()=>setFilter('tool')),button(qty(run.failures,'failure'),()=>setFilter('issue')));
    counts.lastChild.className=run.failures?'has-failures':'';
    $('seek').max=String(steps.length-1);$('seek').value=at;
    $('seek').setAttribute('aria-valuetext','Step '+(at+1)+' of '+steps.length+' · '+step.title);
    $('position').textContent='Step '+(at+1)+' / '+steps.length;
    $('prevStep').disabled=at===0;$('nextStep').disabled=at===steps.length-1;
    $('playSteps').disabled=$('restartSteps').disabled=$('seek').disabled=steps.length<2;
    const tickCount=Math.min(steps.length,120);
    $('seekTicks').replaceChildren(...Array.from({length:tickCount},(_,i)=>{
      const n=Math.round(i*(steps.length-1)/Math.max(1,tickCount-1));
      const mark=el('i');mark.className=steps[n].status==='Failed'?'red':n<=at?'hot':'';return mark;
    }));
    updatePlay();
    drawChapters();
    const key=JSON.stringify([session.id,run.turn,at,step,steps[step.noteIndex]?.source,steps[at+1]?.source,privateStep,reveal,report.demo]);
    if(renderKey===key)return;
    renderKey=key;
    const id=++generation,show=report.demo||reveal||privateStep;
    $('stage').dataset.kind=tone(step);
    $('stepKind').textContent=phases[step.kind];
    $('stepRequest').textContent=step.request!=null?'≈ Request '+(step.request+1):'';
    $('stepState').textContent=step.status;
    $('stepTitle').textContent=step.title;
    $('stepDuration').textContent=duration(step.durationMs);
    $('stageNote').hidden=true;$('stageNote').replaceChildren();
    const note=steps[step.noteIndex];
    if(note){
      $('stageNote').hidden=false;
      $('stageNote').append(el('strong','Earlier '+phases[note.kind].toLowerCase()+' · '));
      const v=el('span',show?'Loading…':'Content hidden');$('stageNote').append(v);
      if(show)fill(v,note.source,id,true);
    }
    $('revealStep').hidden=!!report.demo||reveal;
    $('revealStep').textContent=privateStep?'Hide this step':'Reveal this step';
    $('stepContent').replaceChildren();
    const cols=step.kind==='tool'?[['Input',step.source],['Result',step.result]]:[[phases[step.kind],step.source]];
    for(const [label,p] of cols){
      const block=el('div',null,'evidence');
      const heading=el('div',null,'row');heading.append(el('b',label));
      if(p)heading.append(refButton('L'+p.ref.n,p));
      const pre=el('pre',!p?'No matching return was recorded.':show?'Loading…':'Content hidden');
      if(p&&show)fill(pre,p,id);
      block.append(heading,pre);$('stepContent').append(block);
    }
    connections(step);
  }
  function setFilter(mode){
    filter=mode;stop();pin();
    const first=list().findIndex(matches);
    if(first>=0&&!matches(list()[at]))seek(first);else drawChapters();
  }
  function drawChapters(){
    const steps=list();
    const needed=steps.map((x,i)=>matches(x)?i:-1).filter(i=>i>=0);
    const key=JSON.stringify([session.id,run.turn,filter,steps.length,steps.map(s=>s.status+'-'+s.title)]);
    for(const b of nodes('#filters button'))b.setAttribute('aria-pressed',String(b.dataset.filter===filter));
    $('chapterCount').textContent=qty(needed.length,'step');
    const box=$('chapterList');
    if(key!==listKey){
      listKey=key;box.replaceChildren();
      const fragment=document.createDocumentFragment();
      for(const i of needed){
        const s=steps[i],b=button('',()=>seek(i),'chapter '+tone(s));b.dataset.step=i;
        const side=el('span',null,'chapter-text');
        side.append(el('strong',s.title),el('small',[s.request!=null?'≈ R'+(s.request+1):null,'L'+s.source.ref.n,s.result?'→ L'+s.result.ref.n:''].filter(Boolean).join(' ')));
        const icon=el('span',s.status==='Failed'?'!':symbols[s.kind],'dot');icon.setAttribute('aria-hidden','true');
        b.append(icon,side,el('small',s.status==='Failed'?'Failed':s.status==='No result'?'No result':duration(s.durationMs)||(s.at!=null&&run.start!=null?'+'+duration(s.at-run.start):''),'chapter-time'));
        fragment.append(b);
      }
      if(!needed.length)fragment.append(el('p','No '+(filter==='issue'?'failures or missing results':'tool calls')+' in this run.','minor'));
      box.append(fragment);
    }
    box.querySelector('[aria-current]')?.removeAttribute('aria-current');
    const activeRow=box.querySelector('[data-step="'+at+'"]');
    if(activeRow){
      activeRow.setAttribute('aria-current','step');
      const rect=activeRow.getBoundingClientRect(),parent=box.getBoundingClientRect();
      if(rect.bottom>parent.bottom||rect.top<parent.top)box.scrollTop+=rect.top-parent.top-parent.height/2+rect.height/2;
    }
  }
  function connections(step){
    const steps=list(),links=$('links'),targets=$('requestLinks');links.replaceChildren();targets.replaceChildren();
    $('timingLabel').textContent='Log order · Equal time per step';
    const add=(label,title,action,what)=>{
      const tile=action?button('',action,'link-node '+what):el('div',null,'link-node missing');
      tile.append(el('small',label),el('strong',title));links.append(tile);
    };
    const prior=step.kind==='tool'?step.noteIndex:at-1;
    const before=steps[prior];
    add(step.kind==='tool'?'Earlier public note':'Previous step',before?.title||'None recorded',before?()=>seek(prior):null,'before');
    add('Selected · L'+step.source.ref.n,step.title,()=>{stop();openParts(step.title,[step.source]);},'current');
    if(step.kind==='tool')add('Paired result',step.result?step.status+' · L'+step.result.ref.n:'None recorded',step.result?()=>{stop();openParts('Tool result',[step.result]);}:null,tone(step));
    const later=step.resultIndex!=null?steps.findIndex(s=>s.index>step.resultIndex):at+1;
    add(step.result?'After result':'Next step',steps[later]?.title||'End of log',steps[later]?()=>seek(later):null,'after');
    const turn=session.promptComparison.turns.find(t=>t.turn===run.turn);
    for(const [n,desc] of [[step.request,'Inspect inferred request'],[step.nextRequest,'Next recorded context']]){
      const req=turn?.requests[n];
      if(req)targets.append(button(desc+' '+(n+1)+' ↗',()=>jumpToComparison({turn:run.turn,id:requestId(req)})));
    }
    if(!targets.children.length&&turn)targets.append(button('Inspect turn input ↗',()=>jumpToComparison({turn:run.turn,id:'initial'})));
    $('basisNote').textContent=(step.kind==='tool'?'Tool labels describe the recorded action. Earlier notes give context without proving intent. ':'')+
      'Request links use log order. Only recorded public messages and summaries are shown.';
  }

  function drawMemory(){
    const mem=session.memory,pc=session.promptComparison;
    const samples=mem.samples.map(q=>({...q,...pc.turns.find(t=>t.turn===q.turn).requests[q.number-1]}));
    const valid=samples.filter(q=>q.valid);
    const total=valid.reduce((a,q)=>a+q.usage.input,0),hits=valid.reduce((a,q)=>a+q.usage.cached,0);
    const labelRate=(h,t)=>t&&h!=null?pct(h,t):'—';
    const num=(n,sign=false)=>n==null?'—':(sign&&n>0?'+':'')+format(n);
    const stats=[['Cached input share',labelRate(hits,total),qty(valid.length,'valid split')+' / '+samples.length+' requests'],
      ['Cached tokens',valid.length?num(hits):'—','Across valid splits'],['Uncached tokens',valid.length?num(total-hits):'—','Input minus cached'],['Compaction markers',num(mem.markers.length),'Recorded in this log']];
    $('memoryTotals').replaceChildren(...stats.map(([title,value,hint])=>{
      const tile=el('div',null,'panel stat');tile.append(el('span',title),el('strong',value),el('small',hint));return tile;
    }));
    let activeSample=samples.findIndex(q=>requestId(q)===selectedSample);
    if(activeSample<0)activeSample=samples.length-1;
    function pick(i){pin();selectedSample=requestId(samples[i]);drawMemory();}
    const plot=$('cachePlot');
    const scroll=plot.scrollTop;
    plot.replaceChildren();$('sampleCount').textContent=qty(samples.length,'request');
    const max=samples.reduce((a,q)=>Math.max(a,q.usage.input||0),1);
    let marker=0;
    function appendMarker(m){plot.append(button('History compacted  ·  L'+m.ref.n,()=>openParts('Compaction marker',[m]),'cut'));}
    for(const [i,q] of samples.entries()){
      while(marker<mem.markers.length&&mem.markers[marker].index<q.index)appendMarker(mem.markers[marker++]);
      const row=button('',()=>pick(i),'cache-row');
      row.setAttribute('aria-pressed',String(i===activeSample));
      const bar=el('span',null,'stacked');
      for(const [amount,cls] of (q.valid?[[q.usage.cached,'cached'],[q.uncached,'fresh']]:[[q.usage.input,'unknown']])){
        const part=el('i',null,cls);part.style.width=100*(amount||0)/max+'%';bar.append(part);
      }
      row.append(el('strong',requestName(q)),bar,el('span',num(q.usage.input)),el('small',q.valid?labelRate(q.usage.cached,q.usage.input):'—'));
      plot.append(row);
    }
    while(marker<mem.markers.length)appendMarker(mem.markers[marker++]);
    if(!samples.length)plot.append(el('p','No individual request usage recorded. Session or turn totals cannot establish the cache split for a single request.','minor'));
    plot.scrollTop=scroll;
    const highlighted=plot.querySelector('[aria-pressed=true]');
    if(highlighted){
      const rect=highlighted.getBoundingClientRect(),parent=plot.getBoundingClientRect();
      if(rect.bottom>parent.bottom||rect.top<parent.top)plot.scrollTop+=rect.top-parent.top-parent.height/2+rect.height/2;
    }
    const q=samples[activeSample],prior=samples[activeSample-1],detail=$('sampleDetail');
    detail.replaceChildren();
    if(q){
      const head=el('div',null,'row');head.append(el('h2',requestName(q)),refButton('Usage L'+q.ref.n,q));detail.append(head);
      const rows=el('dl',null,'monitor-details sample-fields');
      const fields=[['Input',num(q.usage.input)],['Cached / uncached',q.valid?num(q.usage.cached)+' / '+num(q.uncached):'Unknown'],['Cache write tokens',num(q.cacheWrites)],['Output',num(q.usage.output)],['Reasoning in output',num(q.usage.reasoning)],['Input vs. previous',prior&&prior.usage.input!=null&&q.usage.input!=null?num(q.usage.input-prior.usage.input,true):'—']];
      for(const [name,value] of fields)rows.append(el('dt',name),el('dd',value));
      rows.append(el('dt','Reported window'));
      const dd=el('dd');dd.append(q.window?refButton(num(q.window.value)+' tokens',q.window):'Unknown');rows.append(dd);detail.append(rows);
      if(q.invalid)detail.append(el('p','Invalid cache split. Excluded from aggregate rates.','minor'));
      if(q.window&&q.usage.input!=null){
        const bar=el('div',null,'window-gauge'),fill=el('i');fill.style.width=Math.min(100,100*q.usage.input/q.window.value)+'%';bar.append(fill);
        detail.append(bar,el('p',pct(q.usage.input,q.window.value)+' input / reported window. Actual free space and compaction trigger are unknown.','minor'));
      }
      if(q.inferredOutput){
        const fields=pc.context.filter(c=>c.index<q.cutoff&&(!prior||prior.inferredOutput&&c.index>=prior.cutoff));
        const counts=new Map();
        for(const c of fields)counts.set(c.label,(counts.get(c.label)||0)+1);
        if(!prior||prior.inferredOutput)detail.append(el('p',(prior?'New log fields since prior boundary':'Initial log fields')+' · '+([...counts].map(([k,n])=>k+' × '+n).join(', ')||'None recorded'),'foot'));
      }
      detail.append(button('Inspect input & context ↗',()=>jumpToComparison({turn:q.turn,id:requestId(q)}),'primary'));
    }else{
      detail.append(el('h2','Request detail'),el('p','Open a session with request-level usage records to inspect token reuse and context.','minor'));
      if(session.basis.length)detail.append(button('View session totals',()=>view('context')));
    }
    detail.append(el('p','Cached counts describe input reuse. Logs cannot identify the exact cached text, KV tensors or eviction policy.','foot'));
    const comp=$('compactions');comp.replaceChildren();
    const describe=(i,label)=>{
      const x=samples[i];
      if(!x)return el('span',label+' · unknown','minor');
      return button(label+'  '+requestName(x)+'  ·  '+num(x.usage.input)+' input  ·  '+(x.valid?num(x.usage.cached):'—')+' cached',()=>{pick(i);$('memoryTotals').scrollIntoView({block:'start'});});
    };
    for(const m of mem.markers){
      const section=el('div',null,'compaction');
      const chain=el('div',null,'tools');
      chain.append(describe(m.before,'Before'),el('span','→'),refButton('Marker L'+m.ref.n,m),el('span','→'),describe(m.after,'After'));
      const a=samples[m.before]?.usage.input,b=samples[m.after]?.usage.input;
      const info=[a!=null&&b!=null?'Input change '+num(b-a,true)+' tokens':null,
        m.replacements!=null?qty(m.replacements,'replacement item'):null,m.opaque?'Encrypted item':null,
        m.summaryField?'Logged '+m.summaryField+' field available at the marker':'No readable summary field'].filter(Boolean);
      section.append(chain,el('p',info.join(' · '),'minor'));comp.append(section);
    }
    comp.append(el('p',mem.markers.length?'These are neighboring request measurements. Other inputs can change too, so the difference is not a measured compression ratio.':'No compaction marker found. A smaller input or a cache miss alone cannot establish that history was compacted.','foot'));
    const grid=$('behavior');grid.replaceChildren();
    for(const r of session.runs){
      const row=el('div',null,'behavior-row');
      row.append(el('strong','Turn '+r.turn),el('span',qty(r.tools,'tool call')+' · '+qty(r.failures,'failure'),'minor'));
      const chain=el('div',null,'tools');
      r.steps.forEach((s,i)=>{
        if(!['tool','answer','error','summary'].includes(s.kind))return;
        const b=button(s.title+(s.kind==='tool'?' · '+s.status:''),()=>{setTurn(r.turn,i);$('runPage').scrollIntoView({block:'start'});},'action '+tone(s));
        chain.append(b);
      });
      if(!chain.children.length)chain.append(button('Review recorded steps',()=>setTurn(r.turn)));
      row.append(chain);grid.append(row);
      for(const retry of r.retests){
        const flow=el('div',null,'tools retest');
        flow.append(el('strong','Same test command'));
        for(const idx of [retry.first,retry.edit,retry.retry]){
          if(idx==null)continue;
          const step=r.steps[idx];
          flow.append(el('span','→'),button(step.title+' · '+step.status+' · L'+step.source.ref.n,()=>{
            setTurn(r.turn,idx);$('runPage').scrollIntoView({block:'start'});
          },'action '+tone(step)));
        }
        grid.append(flow);
      }
    }
  }

  function init(){
    for(const t of nodes('#views button'))t.onclick=()=>view(t.dataset.view);
    $('emptyInspect').onclick=()=>view('inspect');
    $('monitorToggle').onclick=()=>toggleMonitor($('monitorBody').hidden);
    $('prevStep').textContent='❮';$('nextStep').textContent='❯';
    $('prevStep').onclick=()=>seek(at-1);$('nextStep').onclick=()=>seek(at+1);
    $('playSteps').onclick=play;$('restartSteps').onclick=()=>{seek(0);play();};
    $('speed').onchange=()=>{if(!stopped())schedule();};
    $('runSelect').onchange=e=>setTurn(Number(e.target.value));
    $('seek').oninput=e=>{filter='all';seek(Number(e.target.value));};
    $('revealStep').onclick=()=>{stop();pin();privateStep=!privateStep;paint();};
    $('stage').onkeydown=e=>{
      if(e.target!==$('stage'))return;
      if(![' ','ArrowRight','ArrowLeft'].includes(e.key))return;
      e.preventDefault();
      if(e.key===' ')play();else seek(at+(e.key==='ArrowRight'?1:-1));
    };
    $('follow').onclick=()=>{stop();follow=true;runAuto=true;filter='all';forget();draw();};
    for(const b of nodes('#filters button'))b.onclick=()=>setFilter(b.dataset.filter);
    initImport();
  }
  return {init,view,render,forget,monitor};
})();

// File contents never leave this tab. Do not create links or images from imported values.
function inspectJSON(value){
  const array=Array.isArray(value);
  const event=value?.type==='response.create';
  const body=event&&value.response&&typeof value.response==='object'?value.response:value;
  if(!array&&(!body||typeof body!=='object'||(!Array.isArray(body.input)&&typeof body.input!=='string')))throw Error('Choose a JSON input list or an object with an input array or string.');
  const items=array?value:typeof body.input==='string'?[{type:'message',role:'user',content:body.input}]:body.input;
  if(!items.every(x=>x&&typeof x==='object'&&!Array.isArray(x)&&(typeof x.type==='string'||typeof x.role==='string')))throw Error('Expected a list of typed input records.');
  const settings={};
  if(!array)for(const name of ['model','tools','instructions','tool_choice','reasoning','text','context_management','previous_response_id','prompt_cache_key','prompt_cache_retention','store','stream','parallel_tool_calls']){
    if(Object.hasOwn(body,name))settings[name]=body[name];
  }
  return {kind:array?'Input list':event?'response.create shape':'Request body shape',items,settings};
}
function commonPrefix(a,b){
  let i=0;
  while(i<a.length&&i<b.length&&JSON.stringify(a[i])===JSON.stringify(b[i]))i++;
  return i;
}
function initImport(){
  let baseline=null,version=0;
  function clear(){
    version++;baseline=null;$('importFile').value='';$('importList').replaceChildren();
    $('importSummary').replaceChildren();$('importStatus').textContent='';$('clearImport').hidden=true;
  }
  function display(data,example=false){
    const {items,settings,kind}=data;
    const top=$('importSummary'),area=$('importList');top.replaceChildren();area.replaceChildren();
    $('clearImport').hidden=false;
    $('importStatus').textContent=(example?'Synthetic example · ':'')+kind+' · '+items.length+' input items · Origin unverified. Load another file to compare with this one.';
    const meta=el('div',null,'tools');
    for(const key of Object.keys(settings))meta.append(el('code',key+(key==='tools'&&Array.isArray(settings.tools)?' × '+settings.tools.length:''),'pill soft'));
    top.append(meta);
    if(baseline){
      const n=commonPrefix(baseline.items,items);
      const changed=[...new Set([...Object.keys(baseline.settings),...Object.keys(settings)])].filter(k=>JSON.stringify(baseline.settings[k])!==JSON.stringify(settings[k]));
      top.append(el('p','Shared initial items: '+n+' / '+Math.min(baseline.items.length,items.length)+'. '+
        (n===items.length&&n===baseline.items.length?'Input lists match.':'First change at input['+n+'].')+
        ' Changed settings: '+(changed.join(', ')||'none detected')+'. This compares parsed JSON in key order. It cannot predict a cache hit.','compare-note'));
    }
    baseline=data;
    const addField=(name,value)=>{
      const d=el('details',null,'local-field');
      d.append(el('summary',name+'  ·  '+format(JSON.stringify(value).length)+' chars'));
      d.ontoggle=()=>{
        d.querySelector('pre')?.remove();
        if(!d.open)return;
        const safe=JSON.stringify(value,(k,v)=>{
          if(/^(authorization|proxy-authorization|cookie|set-cookie|api[-_]?key|access_token|refresh_token|encrypted_content|headers|password|secret)$/i.test(k))return '[omitted]';
          if(v?.type==='reasoning')return {kind:'Reasoning item',summary:Array.isArray(v.summary)?v.summary.filter(s=>s?.type==='summary_text'&&typeof s.text==='string').map(s=>s.text):[]};
          return v;
        },2);
        d.append(el('pre',safe.slice(0,80000)+(safe.length>80000?'\n… preview truncated':'')));
      };
      area.append(d);
    };
    top.append(el('p','Expand fields only in private. Text and tool arguments may contain sensitive data.','foot'));
    if(Object.keys(settings).length)addField('Selected request settings',settings);
    let start=0;
    const more=button('Show more items',()=>append());
    function append(){
      more.remove();
      for(const it of items.slice(start,start+100)){
        const label=[it.type,it.role].filter(x=>typeof x==='string'&&/^[a-z_]{1,40}$/i.test(x)).join(' · ');
        addField('input['+(start++)+']  '+label,it);
      }
      if(start<items.length)area.append(more);
    }
    append();
  }
  async function read(file){
    if(!file)return;
    const id=++version;
    try{
      if(file.size>8388608)throw Error('File exceeds 8 MiB.');
      const text=await file.text();if(id!==version)return;
      let data;
      try{data=JSON.parse(text);}catch(_){throw Error('Invalid JSON. Choose one JSON document, not a JSONL session log.');}
      display(inspectJSON(data));
    }catch(err){if(id===version)$('importStatus').textContent=err.message;}
    finally{$('importFile').value='';}
  }
  const drop=$('fileDrop');drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragging');};
  drop.ondragleave=()=>drop.classList.remove('dragging');
  drop.ondrop=e=>{e.preventDefault();drop.classList.remove('dragging');read(e.dataTransfer.files[0]);};
  $('importFile').onchange=e=>read(e.target.files[0]);
  $('clearImport').onclick=clear;
  $('loadExample').onclick=()=>{version++;display(inspectJSON({model:'example',input:[{type:'message',role:'developer',content:'Check the boundary test.'},{type:'message',role:'user',content:'Read main.py.'}],tools:[{type:'function',name:'read_file'}],stream:true}),true);};
}
