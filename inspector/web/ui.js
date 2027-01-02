"use strict";
const $ = id => document.getElementById(id);
const offline = typeof embedded !== 'undefined';
const colors = {base:'#6562ed',tools:'#01988b',history:'#4285f3',results:'#e96304',agents:'#8b5cf6',skills:'#c98f00',prompt:'#65728e',skill:'#d45a9f',env:'#238991'};
const format = n => n == null ? '—' : n.toLocaleString('en-US');
const pct = (n, total) => total ? (100*n/total).toFixed(1)+'%' : '—';
const el = (tag, text, cls) => {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
const button = (text,fn,cls) => {
  const b=el('button',text,cls); b.onclick=fn; return b;
};
const refOf = p => p.ref || p;
let report, chosen, follow=true, paused=false, reveal=false, busy=false, requested=0;
let lastMonitorCheck=null, monitorConnected=false, monitorFailed=false;
let record, activePart, pretty=true, loadedHash=false, pageSize=100;
const active = () => report.sessions.find(s=>s.id===chosen);
async function get(path) {
  const r=await fetch(path, {headers:{'X-Codex-Len':'local'},cache:'no-store'});
  if(!r.ok) throw new Error(r.status===409?'The source object changed or is outside the monitored scope. Select it again.':'Cannot connect to the local service');
  return r.json();
}
function select(id) {
  follow=false; chosen=id; pageSize=100; draw();
}
function tableRow(values,fn,selected=false) {
  const row=el('tr',null,selected?'selected':'');
  values.forEach((v,i)=>{
    const td=el('td');
    td.append(i===0?button(v,fn):el('span',v)); row.append(td);
  });
  row.onclick=e=>{if(!e.target.closest('button')) fn();};
  return row;
}
function drawMonitor() {
  const m=report?.monitor;
  explorer.monitor(m,monitorFailed);
  const conn=offline?'Offline replay':paused?'Paused':monitorFailed?'Disconnected':monitorConnected?'Connected':'Connecting';
  $('monitorConnection').textContent=conn;
  $('monitorConnection').className='pill '+(conn==='Connected'?'live':conn==='Disconnected'?'monitor-error':'soft');
  const labels={
    replay:['Example data','Illustrative agent trace and local Python replays. No live session is being monitored.','soft'],
    batch:['CLI experiment','Reading captured CLI experiment logs.','soft'],
    batch_waiting:['Waiting for experiment logs','No experiment session has been loaded yet.','monitor-warn'],
    directory_unavailable:['Log directory unavailable','The configured sessions directory is missing, inaccessible or not a directory. Verify CODEX_HOME or --sessions.','monitor-error'],
    no_files:['No local log files','The directory exists, but no supported local JSONL or JSONL.ZST log files were found.','monitor-warn'],
    no_project_match:['No matching project logs','Local files exist, but no session metadata has a matching project cwd. This chat may run in a different workspace or not write local logs.','monitor-warn'],
    read_error:['Log read problem','Some logs or directories could not be read. Check permissions, incomplete files or the compression dependency.','monitor-error'],
    no_readable_sessions:['No readable sessions','Log files exist, but no session could be loaded.','monitor-warn'],
    reading_logs:['Local logs available','Reading matching local session files. Availability does not establish which chat is currently active.','live']
  };
  const info=m?labels[m.state]:null;
  $('monitorState').textContent=info?.[0]||'Checking';
  $('monitorState').className='pill '+(info?.[2]||'soft');
  const date=value=>value==null?'Not available':new Date(value).toLocaleString('en-US');
  const stale=m?.latestLoadedWrite!=null&&Date.now()-m.latestLoadedWrite>300000&&m.mode!=='demo';
  $('monitorReason').textContent=monitorFailed?'The browser cannot reach the local service. Displayed counts are from the last successful check.':paused?'Automatic checks are paused. Displayed counts are from the last successful check.':(info?.[1]||'Connecting to the local log service…')+(stale?' The newest loaded log was last written over five minutes ago.':'');
  $('monitorMetrics').hidden=!m;
  $('monitorDetails').hidden=!m;
  if(!m)return;
  const metrics=[['Candidate log files',m.candidateFiles],['Selected sessions',m.selectedSessions],['Loaded sessions',m.loadedSessions],['Outside project cwd',m.mode==='project'?m.outsideProject:null]];
  $('monitorMetrics').replaceChildren(...metrics.map(([name,value])=>{
    const box=el('div',null,'monitor-metric');box.append(el('span',name),el('strong',format(value)));return box;
  }));
  const scope=m.mode==='demo'?'Bundled examples':m.mode==='batch'?(m.batchPath||'CLI experiment'):m.mode==='project'?(m.projectPath||'Project directory'):'All local projects';
  const errorCount=m.unreadableFiles+m.scanErrors+m.loadErrors;
  const details=[['Monitored scope',scope],['Sessions directory',m.logDirectory?(m.logDirectory+' · '+m.directory):'Not applicable'],['Last successful poll',offline?'Offline export':date(lastMonitorCheck)],['Latest local log write',date(m.latestFileWrite)],['Latest loaded log write',date(m.latestLoadedWrite)],['Files examined',format(m.examinedFiles)+' of '+format(m.candidateFiles)+(m.limitReached?' · selection limit reached':'')],['Unknown or non-absolute cwd',format(m.unknownCwd)],['Read / scan errors',format(errorCount)]];
  $('monitorDetails').replaceChildren(...details.flatMap(([name,value])=>[el('dt',name),el('dd',value)]));
  $('monitorNote').textContent=m.mode==='demo'?'Offline or replay evidence only. No live usage data.':m.mode==='batch'?'Experiment scope includes captured CLI events and any linked session logs.':'Local JSONL/JSONL.ZST only. The --project filter compares recorded cwd with the configured path; ChatGPT Project membership or Primary status does not link a cloud conversation or grant filesystem write access.';
}
function draw() {
  const list=report.sessions;
  if((follow && !$('drawer').open) || !active()) chosen=list[0]?.id;
  const s=active();
  $('scope').textContent=report.demo?(s?.title==='04-agent-run'?'SYNTHETIC EXAMPLE   /   NO MODEL CALLS':'BOX.CPP   /   LOCAL REPLAY'):report.banner+'   /   '+(s?.origin||s?.mode||'LOCAL');
  const old=s&&!report.demo&&Date.now()-s.modified>300000;
  $('notice').textContent=[...report.notices,report.message,...(s?.warnings||[]),
    old?'Historical session; last updated '+new Date(s.modified).toLocaleString('en-US'):'',
    s?.bad?'Skipped '+s.bad+' invalid records':'',s?.pending?'The final line is incomplete':''].filter(Boolean).join(' · ');
  $('notice').hidden=!$('notice').textContent;
  $('privacy').hidden=report.demo;
  $('privacy').textContent=reveal?'Hide original content':'Show original content';
  $('follow').hidden=report.demo||follow;
  $('pause').hidden=report.demo;
  $('sessions').hidden=!list.length;
  $('sessions').replaceChildren(...list.map(v=>new Option(v.title+'  ·  '+(v.agent?'Subagent':v.mode),v.id)));
  $('sessions').value=chosen||'';
  $('dashboard').hidden=!s;
  $('empty').hidden=!!s;
  explorer.render(s);
  $('footer').textContent=report.demo?'Example data only · No model calls · Playback uses equal time per step':
    'Local only · Checks logs every second · '+(s?'Last updated '+new Date(s.modified).toLocaleString('en-US')+'  ·  '+(s.model||'Model not recorded'):'Waiting for matching sessions');
  if(!s)return;
  $('total').textContent=s.estimate ? format(s.estimate)+' tokens' : 'No visible text to estimate';
  const example=report.demo&&s.title==='04-agent-run';
  $('usageTitle').textContent=report.demo&&!example?'Replay activity':'Token usage';
  $('bars').replaceChildren();
  s.categories.forEach(c=>{
    const bar=button('',()=>openParts(c.label,c.parts),'bar');
    const line=el('div',null,'row'), number=el('span',format(c.size));
    number.append(el('small',c.size==null?'Not recorded':pct(c.size,s.estimate)));
    line.append(el('span',c.label),number);
    const track=el('span',null,'track'),fill=el('i');
    fill.style.background=colors[c.key]; fill.style.width=((c.size||0)/(s.estimate||1)*100)+'%';
    track.append(fill); bar.append(line,track); bar.disabled=!c.parts.length;
    bar.title=c.parts.length?'Inspect '+c.parts.length+' sources':'No classified records';
    $('bars').append(bar);
  });
  $('method').textContent='Estimated from visible text: four ASCII characters per token, one token per other character. Includes recorded replies and tool activity, not the complete context of a single request. Select a bar to inspect its sources.';
  $('prompts').replaceChildren();
  const prompt=s.prompts.at(-1);
  $('promptSize').textContent=prompt?'≈ '+format(prompt.size)+' tokens':'Not recorded';
  if(prompt){
    $('prompts').append(button(prompt.text,()=>openParts('Original user input',s.prompts,s.prompts.length-1),'prompt'));
    $('prompts').append(button('Input #'+s.prompts.length+' · L'+prompt.ref.n+'  ↗',()=>openParts('Original user input',s.prompts,s.prompts.length-1),'monolink'));
  }
  $('prompts').append(button('Compare prompt and context',()=>{explorer.view('compare');$('promptComparison').scrollIntoView({block:'start'});},'monolink compare-link'));
  $('share').textContent=prompt?'Latest input is '+pct(prompt.size,s.estimate)+' of visible text':'No user input recorded in this log.';
  $('usage').replaceChildren();
  const measured=!!s.basis.length;
  if(report.demo&&!example){
    $('usageSource').textContent='Local execution';
    $('usageSource').className='pill soft';
    const actions=s.timeline.slice(1,-1);
    const details=actions.filter(x=>x.label.startsWith('python3'));
    for(const [count,label,entries] of [[actions.length,'Actions',actions],[s.timeline.length,'JSONL objects',s.timeline]]){
      const tile=button('',()=>openParts(label,entries),'metric');
      tile.append(el('span',label),el('strong',format(count)));
      $('usage').append(tile);
    }
    for(const event of details){
      const label=event.label.includes('skill')?'Skill checks passed':'Unit tests passed';
      $('usage').append(button(label+'  ↗',()=>openParts(label,[event]),'confirm'));
    }
    $('usageNote').textContent='This replay ran Python only, without Codex. Input, Cached and Output are unavailable.';
  }else{
  $('usageSource').textContent=example?'Synthetic data':measured?'Log-reported':'No measured usage';
  $('usageSource').className=measured?'pill live':'pill';
  for(const [key,label] of [['input','Input'],['cached','Cached input'],['uncached','Uncached input'],['output','Output'],['reasoning','Reasoning'],['total','Input + output']]){
    const tile=button('',()=>openParts(label,s.basis,s.basis.length-1),'metric');
    tile.append(el('span',label),el('strong',format(s.usage[key])));
    tile.disabled=!measured||s.usage[key]==null;
    $('usage').append(tile);
  }
  $('usageNote').textContent=measured?'Session totals. Cached tokens are included in input; reasoning tokens are included in output. Select a value to inspect its source.':
    'No cumulative usage or turn.completed.usage was found. Missing fields remain blank.';
  }
  const cmp=$('comparison'); cmp.replaceChildren();
  const rows=list.slice(0,3);
  if(!rows.includes(s)) rows[2]=s;
  $('compareHint').textContent='Selected and recent sessions · '+rows.length+' logs';
  rows.slice().reverse().forEach(x=>{
    cmp.append(tableRow([x.title,format(x.prompts.at(-1)?.size),format(x.estimate),format(x.usage.input),
      format(x.usage.cached),format(x.usage.output),format(x.timeline.length),x.status||'Recording'],()=>select(x.id),s===x));
  });
  const records=[...(s.turns||[]),...s.measures];
  $('measurePanel').hidden=!records.length;
  $('measures').replaceChildren(...records.map((m,i)=>tableRow(['T'+m.turn+' · '+m.label+(m.label==='Single request'?' #'+(i+1-s.turns.length):''),format(m.input),format(m.cached),
    format(m.output),format(m.reasoning),'L'+m.ref.n+' ↗'],()=>openParts('Usage records',records,i))));
  drawPromptComparison(s);
  drawEvents();
}
function drawEvents(){
  const s=active(); if(!s)return;
  const q=$('filter').value.trim().toLowerCase();
  const entries=[...s.timeline,...(s.cliEvents||[]).map(x=>({...x,label:'CLI · '+x.label}))];
  if(s.check) entries.push({label:'Experiment verification',ref:s.check});
  const filtered=entries.reverse().filter(e=>(e.label+' L'+e.ref.n).toLowerCase().includes(q));
  $('events').replaceChildren(...filtered.slice(0,pageSize).map(e=>{
    const b=button('',()=>openParts(e.label,[e]),'event');
    b.append(el('span',e.time?new Date(e.time).toLocaleTimeString('en-US'):'T'+(e.turn||1)),
      el('span',e.label),el('span','L'+e.ref.n+'  ↗'));return b;
  }));
  if(filtered.length>pageSize)$('events').append(button('Show 100 more',()=>{pageSize+=100;drawEvents();}));
  if(!filtered.length)$('events').append(el('p','No matching events','minor'));
}
function hashFor(p) {
  const r=refOf(p);
  return '#'+new URLSearchParams({s:chosen,f:r.f,n:r.n,h:r.h,p:p.ptr||''});
}
function setHash(hash) {
  try{history.replaceState(null,'',location.href.split('#')[0]+hash);}catch(_){}
}
function fieldAt(value, pointer) {
  if (!pointer || pointer === '/') return value;
  if (!pointer.startsWith('/')) return undefined;
  for (const token of pointer.slice(1).split('/')) {
    const key = token.replace(/~1/g,'/').replace(/~0/g,'~');
    if (value === null || typeof value !== 'object' || !Object.prototype.hasOwnProperty.call(value,key)) return undefined;
    value = value[key];
  }
  return value;
}
function renderRaw(){
  const object=JSON.parse(record.raw);
  const field=fieldAt(object,activePart.ptr);
  $('fieldBox').hidden=!activePart.ptr || activePart.ptr==='/' || field===undefined;
  $('fieldValue').textContent=field===undefined?'':JSON.stringify(field,null,2);
  $('raw').textContent=pretty?JSON.stringify(object,null,2):record.raw;
  $('format').textContent=pretty?'Raw line':'Pretty JSON';
}
async function sourceEntry(r) {
  const entry=offline?embedded.entries[r.f+'-'+r.n]:await get('/api/source?'+new URLSearchParams({...r,reveal:1}));
  if(!entry||entry.digest!==r.h)throw new Error('Source line does not match its reference');
  return entry;
}
async function openParts(title,parts,index=0) {
  const id=++requested;
  const p=parts[index], r=refOf(p);
  activePart=p; record=null; pretty=true;
  $('sourceTitle').textContent=title;
  $('rawBox').hidden=true; $('raw').replaceChildren(); $('fieldValue').replaceChildren(); $('fieldBox').hidden=true;
  const request = requestForRef(r);
  $('compareSource').hidden=!request;
  $('compareSource').onclick=request?()=>jumpToComparison(request):null;
  $('sourcemsg').textContent='';
  $('refs').replaceChildren(...parts.map((part,i)=>{
    const ref=refOf(part);
    return button('L'+ref.n+(part.size?' · ≈ '+format(part.size):''),()=>openParts(title,parts,i),i===index?'active':'');
  }));
  if(!$('drawer').open)$('drawer').showModal();
  setHash(hashFor(p));
  if(!report.demo&&!reveal){
    $('sourcemsg').textContent='Content is hidden for privacy. Source objects can contain prompts, paths and code.';
    $('sourcemsg').append(el('p'),button('Reveal this object only',()=>load()));
    if(request)$('sourcemsg').append(button('Compare prompt for this request',()=>jumpToComparison(request)));
    return;
  }
  await load();
  async function load(){
    $('sourcemsg').textContent='Verifying source line…';
    try{
      const entry=await sourceEntry(r);
      if(id!==requested)return;
      if(!entry||entry.digest!==r.h)throw new Error('Source line does not match its reference');
      record=entry;
      $('file').textContent=record.path+'  ·  '+(entry.compressed?'Decompressed ':'')+'L'+entry.line+'  ·  '+entry.digest;
      $('pointer').textContent=p.ptr||'/';
      $('editor').hidden=!entry.editor;
      if(entry.editor)$('editor').href=entry.editor;
      $('rawBox').hidden=false;
      $('sourcemsg').textContent='';
      renderRaw();
    }catch(e){if(id===requested)$('sourcemsg').textContent=e.message;}
  }
}
function resolveHash(){
  const params=new URLSearchParams(location.hash.slice(1));
  if(!params.has('s'))return;
  if(!report.sessions.some(x=>x.id===params.get('s'))){
    $('notice').hidden=false; $('notice').textContent='The linked session is outside the monitored scope. Check the session directory.';return;
  }
  select(params.get('s'));
  openParts('Source link',[{ref:{f:params.get('f'),n:Number(params.get('n')),h:params.get('h')},ptr:params.get('p')}]);
}
async function copy(text){
  try{await navigator.clipboard.writeText(text);$('sourcemsg').textContent='Copied';}
  catch(_){const a=el('textarea');a.value=text;$('sourcemsg').replaceChildren(a);a.select();}
}
$('copy').onclick=()=>copy(record.raw);
$('copyField').onclick=()=>copy($('fieldValue').textContent);
$('permalink').onclick=()=>copy(location.href.split('#')[0]+hashFor(activePart));
$('format').onclick=()=>{pretty=!pretty;renderRaw();};
$('close').onclick=()=>$('drawer').close();
$('drawer').onclose=()=>{requested++;record=null;$('raw').replaceChildren();$('fieldValue').replaceChildren();$('file').textContent='';setHash('');};
$('sessions').onchange=e=>select(e.target.value);
$('follow').onclick=()=>{follow=true;draw();};
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'Resume':'Pause';drawMonitor();if(paused){$('status').textContent='Paused';$('status').className='pill';}else update(true);};
$('privacy').onclick=()=>{
  reveal=!reveal;
  explorer.forget();
  if(!reveal){
    for(const s of report.sessions)for(const p of s.prompts)p.text='••••  Content hidden for privacy';
    if($('drawer').open)$('drawer').close();
  }
  comparisonKey=''; localRevealKey='';
  draw();update(true);
};
$('filter').oninput=()=>{pageSize=100;drawEvents();};
window.onhashchange=()=>{if(report)resolveHash();};
async function update(force=false){
  if(busy){if(force)setTimeout(()=>update(true),200);return;}
  if(paused&&!force)return;
  busy=true;
  const mode=reveal;
  try {
    const data=offline?embedded.report:await get('/api/state?'+new URLSearchParams({reveal:mode?1:0,v:force?'':report?.version||''}));
    if(reveal!==mode)return;
    lastMonitorCheck=Date.now();monitorConnected=!offline;monitorFailed=false;
    if(!data.unchanged){report=data;draw();}
    drawMonitor();
    $('status').textContent=report.demo?'Demo mode':paused?'Paused':'Local polling · 1s';
    $('status').className=report.demo||paused?'pill':'pill live';
    if(!loadedHash){loadedHash=true;resolveHash();}
  }catch(e){monitorConnected=false;monitorFailed=true;drawMonitor();$('status').textContent='Disconnected';$('status').className='pill';console.error(e);}
  finally{busy=false;}
}
// Comparison state contains source references, never prompt content.
let comparisonSession, comparisonTurn, comparisonRequest='auto', comparisonKey='', localRevealKey='';
let comparisonGeneration=0, contextExpanded=false, contextPage=50;
let jsonGeneration=0, jsonOffsets=[0], jsonNext=null;
const sameRef=(a,b)=>a?.f===b?.f && a?.n===b?.n && a?.h===b?.h;
const requestId=r=>r.ref.f+'-'+r.ref.n+'-'+r.ref.h;
function requestForRef(ref){
  const pc=active()?.promptComparison;
  if(!pc)return null;
  for(const t of pc.turns){
    const request=t.requests.find(r=>sameRef(r.ref,ref));
    if(request)return {turn:t.turn, id:requestId(request)};
  }
  // A logged turn total can open its initial prompt, but is not a request.
  const aggregate=active()?.turns.find(m=>sameRef(m.ref,ref));
  return aggregate && pc.turns.some(t=>t.turn===aggregate.turn)?{turn:aggregate.turn,id:'initial'}:null;
}
function jumpToComparison(target){
  follow=false;
  comparisonTurn=target.turn;comparisonRequest=target.id;
  comparisonKey='';localRevealKey='';
  $('drawer').close();
  explorer.view('compare');
  draw();
  $('promptComparison').scrollIntoView({block:'start'});
}
function compareSelection(s){
  const pc=s.promptComparison;
  if(!pc?.turns.length)return null;
  if(comparisonSession!==s.id){
    comparisonSession=s.id;comparisonTurn=null;comparisonRequest='auto';localRevealKey='';contextExpanded=false;contextPage=50;
  }
  const turn=pc.turns.find(t=>t.turn===comparisonTurn)||pc.turns.at(-1);
  const req=comparisonRequest==='auto'?turn.requests.at(-1):turn.requests.find(r=>requestId(r)===comparisonRequest);
  const cutoff=req?.cutoff??turn.cutoff;
  // The selected response must not include a later user input from the same turn.
  const pairs=turn.pairs.filter(p=>(p.model||p.raw).index<cutoff);
  const pair=pairs.at(-1)||null;
  return {pc,turn,req,cutoff,pair};
}
function drawPromptComparison(s){
  const sel=compareSelection(s);
  $('promptComparison').hidden=!sel;
  if(!sel)return;
  const {pc,turn,req,cutoff,pair}=sel;
  $('promptTurn').replaceChildren(new Option('Latest turn','auto'),...pc.turns.map(t=>new Option('Turn '+t.turn,t.turn)));
  $('promptTurn').value=comparisonTurn==null?'auto':String(turn.turn);
  $('promptRequest').replaceChildren(new Option('Latest request','auto'),new Option('Initial turn context','initial'),
    ...turn.requests.map((r,i)=>new Option('Request '+(i+1)+' · L'+r.ref.n,requestId(r))));
  $('promptRequest').value=comparisonRequest==='auto'?'auto':req?requestId(req):'initial';
  const key=JSON.stringify([s.id,turn.turn,req&&requestId(req),pair?.raw?.ref,pair?.model?.ref,cutoff,reveal,report.demo]);
  if(key!==comparisonKey){
    comparisonKey=key;
    closeContextJson();
    const generation=++comparisonGeneration;
    const canReveal=report.demo||reveal||localRevealKey===key;
    $('promptMatch').replaceChildren(el('span',pair?.status||'No paired input recorded','pill '+(pair?.status==='Text matches'?'live':'soft')));
    if(pair?.raw&&pair.model){
      const diff=pair.model.chars-pair.raw.chars;
      $('promptMatch').append(el('span','Text length: '+format(pair.raw.chars)+' → '+format(pair.model.chars)+' characters ('+(diff>0?'+':'')+format(diff)+')','minor'));
    }
    if(!canReveal && (pair?.raw||pair?.model)){
      $('promptMatch').append(button('Reveal this comparison only',()=>{localRevealKey=key;comparisonKey='';drawPromptComparison(s);}));
    }
    $('promptPair').replaceChildren();
    for(const [title,part,empty] of [
      ['Original user input',pair?.raw,'No independent user input field was recorded.'],
      ['Codex-recorded user message',pair?.model,'No matching user-role message was recorded.']
    ]){
      const box=el('div',null,'prompt-side');
      box.append(el('h3',title),el('code',part?.ptr||'Not available','field-path'));
      const pre=el('pre',part?(canReveal?'Loading source field…':'Content hidden for privacy.'):empty);
      box.append(pre);
      if(part){
        const controls=el('div',null,'tools');
        controls.append(button('Source L'+part.ref.n+' ↗',()=>openParts(title,[part])),
          el('span','≈ '+format(part.size)+' text tokens','minor'));
        box.append(controls);
        if(canReveal){
          sourceEntry(part.ref).then(entry=>{
            if(generation!==comparisonGeneration)return;
            const value=fieldAt(JSON.parse(entry.raw),part.ptr);
            pre.textContent=value===undefined?'Field not found in this source.':JSON.stringify(value,null,2);
          }).catch(error=>{if(generation===comparisonGeneration)pre.textContent=error.message;});
        }
      }
      $('promptPair').append(box);
    }
  }
  $('requestSummary').replaceChildren();
  if(req){
    for(const [name,label] of [['input','Input tokens'],['cached','Cached input'],['output','Output tokens'],['reasoning','Reasoning tokens']]){
      const b=button('',()=>openParts('Request usage',[req]),'metric');
      b.append(el('span',label),el('strong',format(req.usage[name])));
      $('requestSummary').append(b);
    }
  }else $('requestSummary').append(el('p','No individual request usage selected. Turn and session totals are shown below.','minor'));
  const context=pc.context.filter(c=>c.index<cutoff);
  const lastCut=pc.compactions.filter(i=>i<cutoff).at(-1);
  const compact=lastCut!=null;
  const recent=context.filter(c=>!compact||c.index>lastCut);
  const past=context.length-recent.length;
  $('assemblyNote').textContent=(compact?past+' fields precede the last compaction. Only later evidence is grouped below. ':'')+
    'Groups follow log order. Select a group to inspect its sources.';
  const groups=[];
  for(const c of recent){
    const label=c.label.includes('tool schemas')||c.label.includes('Tool schemas')?'Tools':
      c.label.includes('user message')?'User prompt':c.label==='Assistant history'?'Assistant':
      c.label==='Tool call history'?'Tool call':c.label==='Tool result'?'Result':
      c.label.startsWith('Environment')?'Environment':c.label.includes('runtime metadata')?'Settings':
      c.label.includes('AGENTS.md')?'AGENTS.md':c.label.startsWith('Skills')?'Skills':c.label;
    if(groups.at(-1)?.label!==label)groups.push({label,parts:[]});
    groups.at(-1).parts.push(c);
  }
  $('assemblyFlow').replaceChildren(...groups.map(g=>button(g.label+(g.parts.length>1?' × '+g.parts.length:''),()=>openParts(g.label,g.parts))));
  if(!groups.length)$('assemblyFlow').append(el('span','No input fields recorded for this interval.','minor'));
  $('contextBoundary').textContent=context.length+' recorded fields · '+(req?.boundary||turn.boundary)+
    (compact?' · Compaction occurred; earlier records may not still be active.':'');
  $('contextToggle').textContent=contextExpanded?'Hide context records':'Show '+context.length+' context records';
  $('contextRecords').hidden=!contextExpanded;
  if(contextExpanded){
    $('contextRows').replaceChildren(...context.slice(0,contextPage).map(c=>tableRow(
      [(compact&&c.index<lastCut?'Before compaction · ':'')+c.label,c.ptr,'L'+c.ref.n+' ↗'],()=>openParts(c.label,[c]))));
    $('contextMore').hidden=context.length<=contextPage;
  }
}
function closeContextJson(){
  jsonGeneration++;
  jsonOffsets=[0];jsonNext=null;
  $('contextJsonBox').hidden=true;
  $('contextJson').textContent='';
  $('contextJsonStatus').textContent='';
  $('contextJsonToggle').textContent='Reveal context JSON';
}
async function loadContextJson(offset){
  const s=active(), sel=compareSelection(s);
  if(!sel)return;
  const id=++jsonGeneration;
  $('contextJsonBox').hidden=false;
  $('contextJsonToggle').textContent='Hide context JSON';
  $('contextJson').textContent='';
  $('contextJsonStatus').textContent='Loading exact logged fields…';
  for(const key of ['contextJsonCopy','contextJsonPrev','contextJsonNext'])$(key).disabled=true;
  try{
    let result;
    if(offline){
      const context=sel.pc.context.filter(c=>c.index<sel.cutoff);
      const records=[];
      for(const c of context.slice(offset,offset+25)){
        const entry=await sourceEntry(c.ref);
        records.push({label:c.label,json_pointer:c.ptr,source:c.ref,value:fieldAt(JSON.parse(entry.raw),c.ptr)});
      }
      result={kind:'logged_context_evidence',offset,total:context.length,
        next_offset:offset+records.length<context.length?offset+records.length:null,records};
    }else{
      result=await get('/api/context?'+new URLSearchParams({session:s.id,turn:sel.turn.turn,
        request:sel.req?requestId(sel.req):'',offset,reveal:1}));
    }
    if(id!==jsonGeneration)return;
    jsonNext=result.next_offset;
    $('contextJson').textContent=JSON.stringify(result,null,2);
    const last=offset+result.records.length;
    $('contextJsonStatus').textContent=(result.total?'Records '+(offset+1)+'–'+last+' of '+result.total:'No context records')+
      ' · Source-linked evidence, not the outbound request';
    $('contextJsonCopy').disabled=false;
    $('contextJsonPrev').disabled=jsonOffsets.length<=1;
    $('contextJsonNext').disabled=jsonNext==null;
  }catch(error){if(id===jsonGeneration){$('contextJsonStatus').textContent=error.message;$('contextJsonPrev').disabled=jsonOffsets.length<=1;}}
}
$('contextJsonToggle').onclick=()=>{if(!$('contextJsonBox').hidden)closeContextJson();else loadContextJson(0);};
$('contextJsonNext').onclick=()=>{if(jsonNext!=null){jsonOffsets.push(jsonNext);loadContextJson(jsonNext);}};
$('contextJsonPrev').onclick=()=>{if(jsonOffsets.length>1){jsonOffsets.pop();loadContextJson(jsonOffsets.at(-1));}};
$('contextJsonCopy').onclick=async()=>{
  try{await navigator.clipboard.writeText($('contextJson').textContent);$('contextJsonStatus').textContent+=' · Copied';}
  catch(_){$('contextJsonStatus').textContent='Clipboard unavailable; select and copy the JSON below.';}
};
$('promptTurn').onchange=e=>{comparisonTurn=e.target.value==='auto'?null:Number(e.target.value);comparisonRequest='auto';localRevealKey='';comparisonKey='';contextPage=50;drawPromptComparison(active());};
$('promptRequest').onchange=e=>{comparisonTurn=compareSelection(active()).turn.turn;comparisonRequest=e.target.value;localRevealKey='';comparisonKey='';contextPage=50;drawPromptComparison(active());};
$('contextToggle').onclick=()=>{contextExpanded=!contextExpanded;drawPromptComparison(active());};
$('contextMore').onclick=()=>{contextPage+=50;drawPromptComparison(active());};

explorer.init();
update(true);
if(!offline)setInterval(()=>update(),1000);
