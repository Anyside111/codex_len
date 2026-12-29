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
let record, activePart, pretty=true, loadedHash=false, pageSize=100;
const active = () => report.sessions.find(s=>s.id===chosen);
async function get(path) {
  const r=await fetch(path, {headers:{'X-Codex-Len':'local'},cache:'no-store'});
  if(!r.ok) throw new Error(r.status===409?'源对象已变化或超出监听范围。请从列表重新定位。':'无法连接本机服务');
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
function draw() {
  const list=report.sessions;
  if((follow && !$('drawer').open) || !active()) chosen=list[0]?.id;
  const s=active();
  $('scope').textContent=report.demo?'BOX.CPP   /   LOCAL REPLAY':report.banner+'   /   '+(s?.origin||s?.mode||'LOCAL');
  const old=s&&!report.demo&&Date.now()-s.modified>300000;
  $('notice').textContent=[...report.notices,report.message,...(s?.warnings||[]),
    old?'当前是历史记录，最近写入时间为 '+new Date(s.modified).toLocaleString():'',
    s?.bad?'已跳过 '+s.bad+' 条无效记录':'',s?.pending?'最后一行尚未写完':''].filter(Boolean).join(' · ');
  $('notice').hidden=!$('notice').textContent;
  $('privacy').hidden=report.demo;
  $('privacy').textContent=reveal?'隐藏原文':'显示原文';
  $('follow').hidden=report.demo||follow;
  $('pause').hidden=report.demo;
  $('sessions').hidden=!list.length;
  $('sessions').replaceChildren(...list.map(v=>new Option(v.title+'  ·  '+(v.agent?'子任务':v.mode),v.id)));
  $('sessions').value=chosen||'';
  $('dashboard').hidden=!s;
  $('empty').hidden=!!s;
  $('footer').textContent=report.demo?'本地 Python 操作回放 · 未调用模型 · 无 Codex 用量数据':
    '仅本机 · 每秒检查日志变化 · '+(s?'最新写入 '+new Date(s.modified).toLocaleString()+'  ·  '+(s.model||'模型未记录'):'等待符合条件的会话');
  if(!s)return;
  $('total').textContent=s.estimate ? format(s.estimate)+' tokens' : '暂无可估算文本';
  $('usageTitle').textContent=report.demo?'运行记录':'Token usage';
  $('bars').replaceChildren();
  s.categories.forEach(c=>{
    const bar=button('',()=>openParts(c.label,c.parts),'bar');
    const line=el('div',null,'row'), number=el('span',format(c.size));
    number.append(el('small',c.size==null?'未记录':pct(c.size,s.estimate)));
    line.append(el('span',c.label),number);
    const track=el('span',null,'track'),fill=el('i');
    fill.style.background=colors[c.key]; fill.style.width=((c.size||0)/(s.estimate||1)*100)+'%';
    track.append(fill); bar.append(line,track); bar.disabled=!c.parts.length;
    bar.title=c.parts.length?'查看 '+c.parts.length+' 个来源':'没有可归类的记录';
    $('bars').append(bar);
  });
  $('method').textContent='按日志中可见文本估算，每段 ASCII 字符数 ÷ 4，其他字符每个计 1。包含已产生的回复和工具记录，不代表某次请求的完整上下文。点击色条可溯源。';
  $('prompts').replaceChildren();
  const prompt=s.prompts.at(-1);
  $('promptSize').textContent=prompt?'≈ '+format(prompt.size)+' tokens':'未记录';
  if(prompt){
    $('prompts').append(button(prompt.text,()=>openParts('用户原文',s.prompts,s.prompts.length-1),'prompt'));
    $('prompts').append(button('第 '+s.prompts.length+' 条输入  ·  L'+prompt.ref.n+'  ↗',()=>openParts('用户原文',s.prompts,s.prompts.length-1),'monolink'));
  }
  $('share').textContent=prompt?'当前输入占可见文本的 '+pct(prompt.size,s.estimate):'此日志没有记录用户输入。';
  $('usage').replaceChildren();
  const measured=!!s.basis.length;
  if(report.demo){
    $('usageSource').textContent='本地执行';
    $('usageSource').className='pill soft';
    const actions=s.timeline.slice(1,-1);
    const details=actions.filter(x=>x.label.startsWith('python3'));
    for(const [count,label,entries] of [[actions.length,'操作记录',actions],[s.timeline.length,'JSONL 对象',s.timeline]]){
      const tile=button('',()=>openParts(label,entries),'metric');
      tile.append(el('span',label),el('strong',format(count)));
      $('usage').append(tile);
    }
    for(const event of details){
      const label=event.label.includes('skill')?'技能检查通过':'单元测试通过';
      $('usage').append(button(label+'  ↗',()=>openParts(label,[event]),'confirm'));
    }
    $('usageNote').textContent='本次只运行了 Python，未调用 Codex。下表的 Input、Cached 和 Output 留空。';
  }else{
  $('usageSource').textContent=measured?'日志报告':'暂无实测';
  $('usageSource').className=measured?'pill live':'pill';
  for(const [key,label] of [['input','Input 输入'],['cached','Cached 缓存输入'],['uncached','非缓存输入'],['output','Output 输出'],['reasoning','Reasoning 推理'],['total','输入 + 输出']]){
    const tile=button('',()=>openParts(label,s.basis,s.basis.length-1),'metric');
    tile.append(el('span',label),el('strong',format(s.usage[key])));
    tile.disabled=!measured||s.usage[key]==null;
    $('usage').append(tile);
  }
  $('usageNote').textContent=measured?'会话累计值。缓存包含在输入内，推理包含在输出内。点击数字查看来源。':
    '尚未找到累计用量或 turn.completed.usage。缺失字段保留为空。';
  }
  const cmp=$('comparison'); cmp.replaceChildren();
  const rows=list.slice(0,3);
  if(!rows.includes(s)) rows[2]=s;
  $('compareHint').textContent='当前与近期会话 · '+rows.length+' 份日志';
  rows.slice().reverse().forEach(x=>{
    cmp.append(tableRow([x.title,format(x.prompts.at(-1)?.size),format(x.estimate),format(x.usage.input),
      format(x.usage.cached),format(x.usage.output),format(x.timeline.length),x.status||'记录中'],()=>select(x.id),s===x));
  });
  const records=[...(s.turns||[]),...s.measures];
  $('measurePanel').hidden=!records.length;
  $('measures').replaceChildren(...records.map((m,i)=>tableRow(['T'+m.turn+' · '+m.label+(m.label==='单次请求'?' #'+(i+1-s.turns.length):''),format(m.input),format(m.cached),
    format(m.output),format(m.reasoning),'L'+m.ref.n+' ↗'],()=>openParts('用量记录',records,i))));
  drawEvents();
}
function drawEvents(){
  const s=active(); if(!s)return;
  const q=$('filter').value.trim().toLowerCase();
  const entries=[...s.timeline,...(s.cliEvents||[]).map(x=>({...x,label:'CLI · '+x.label}))];
  if(s.check) entries.push({label:'实验校验',ref:s.check});
  const filtered=entries.reverse().filter(e=>(e.label+' L'+e.ref.n).toLowerCase().includes(q));
  $('events').replaceChildren(...filtered.slice(0,pageSize).map(e=>{
    const b=button('',()=>openParts(e.label,[e]),'event');
    b.append(el('span',e.time?new Date(e.time).toLocaleTimeString():'T'+(e.turn||1)),
      el('span',e.label),el('span','L'+e.ref.n+'  ↗'));return b;
  }));
  if(filtered.length>pageSize)$('events').append(button('再显示 100 条',()=>{pageSize+=100;drawEvents();}));
  if(!filtered.length)$('events').append(el('p','暂无匹配的事件','minor'));
}
function hashFor(p) {
  const r=refOf(p);
  return '#'+new URLSearchParams({s:chosen,f:r.f,n:r.n,h:r.h,p:p.ptr||''});
}
function setHash(hash) {
  try{history.replaceState(null,'',location.href.split('#')[0]+hash);}catch(_){}
}
function renderRaw(){
  const area=$('raw');
  const raw=record.raw;
  let value=raw;
  if(pretty) value=JSON.stringify(JSON.parse(raw),null,2);
  const key=activePart.ptr?.split('/').at(-1);
  const index=pretty&&key?value.indexOf(JSON.stringify(key)+':'):-1;
  area.replaceChildren();
  if(index>=0){
    area.append(value.slice(0,index),el('mark',value.slice(index,index+key.length+2)),value.slice(index+key.length+2));
    area.querySelector('mark').scrollIntoView({block:'nearest'});
  }else area.textContent=value;
  $('format').textContent=pretty?'原始行':'格式化';
}
async function openParts(title,parts,index=0) {
  const id=++requested;
  const p=parts[index], r=refOf(p);
  activePart=p; record=null; pretty=true;
  $('sourceTitle').textContent=title;
  $('rawBox').hidden=true; $('raw').replaceChildren();
  $('sourcemsg').textContent='';
  $('refs').replaceChildren(...parts.map((part,i)=>{
    const ref=refOf(part);
    return button('L'+ref.n+(part.size?' · ≈ '+format(part.size):''),()=>openParts(title,parts,i),i===index?'active':'');
  }));
  if(!$('drawer').open)$('drawer').showModal();
  setHash(hashFor(p));
  if(!report.demo&&!reveal){
    $('sourcemsg').textContent='演示保护已开启。源对象可能包含提示词、路径和代码。';
    $('sourcemsg').append(el('p'),button('仅查看此对象',()=>load()));
    return;
  }
  await load();
  async function load(){
    $('sourcemsg').textContent='正在核验源行…';
    try{
      const entry=offline?embedded.entries[r.f+'-'+r.n]:
        await get('/api/source?'+new URLSearchParams({...r,reveal:1}));
      if(id!==requested)return;
      if(!entry||entry.digest!==r.h)throw new Error('源行与链接不一致');
      record=entry;
      $('file').textContent=record.path+'  ·  '+(entry.compressed?'解压后 ':'')+'L'+entry.line+'  ·  '+entry.digest;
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
    $('notice').hidden=false; $('notice').textContent='定位链接的会话不在当前范围。请核对监听目录。';return;
  }
  select(params.get('s'));
  openParts('来源定位',[{ref:{f:params.get('f'),n:Number(params.get('n')),h:params.get('h')},ptr:params.get('p')}]);
}
async function copy(text){
  try{await navigator.clipboard.writeText(text);$('sourcemsg').textContent='已复制';}
  catch(_){const a=el('textarea');a.value=text;$('sourcemsg').replaceChildren(a);a.select();}
}
$('copy').onclick=()=>copy(record.raw);
$('permalink').onclick=()=>copy(location.href.split('#')[0]+hashFor(activePart));
$('format').onclick=()=>{pretty=!pretty;renderRaw();};
$('close').onclick=()=>$('drawer').close();
$('drawer').onclose=()=>{requested++;record=null;$('raw').replaceChildren();$('file').textContent='';setHash('');};
$('sessions').onchange=e=>select(e.target.value);
$('follow').onclick=()=>{follow=true;draw();};
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'恢复':'暂停';if(paused){$('status').textContent='已暂停';$('status').className='pill';}else update(true);};
$('privacy').onclick=()=>{
  reveal=!reveal;
  if(!reveal)for(const s of report.sessions)for(const p of s.prompts)p.text='••••  演示保护已开启';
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
    if(!data.unchanged){report=data;draw();}
    $('status').textContent=report.demo?'本地回放 · 非计费数据':paused?'已暂停':report.sessions.length?'监听中 · 1s':'等待日志 · 1s';
    $('status').className=report.demo||paused?'pill':'pill live';
    if(!loadedHash){loadedHash=true;resolveHash();}
  }catch(e){$('status').textContent='连接中断';$('status').className='pill';console.error(e);}
  finally{busy=false;}
}
update(true);
if(!offline)setInterval(()=>update(),1000);
