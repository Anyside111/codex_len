const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
// Run only with a trusted, locally exported demo. This executes its scripts.
if (!process.argv[2]) throw Error('Pass the path to a local demo HTML export.');
const html=fs.readFileSync(process.argv[2],'utf8');
const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
assert.equal(scripts.length,2);
class N{
 constructor(tag,text=''){this.tag=tag;this.style={};this.hidden=false;this.textContent=text;this.children=[];this.dataset={};this.attributes={};this.scrollTop=0;this.value='';this.classList={add(){},remove(){}}}
 setAttribute(k,v){this.attributes[k]=v} removeAttribute(k){delete this.attributes[k]}
 append(...xs){for(const x of xs){if(x.tag==='fragment')this.children.push(...x.children);else this.children.push(x)}}
 replaceChildren(...xs){this.children=[];this.append(...xs)}
 get lastChild(){return this.children.at(-1)}
 querySelector(sel){return this.children.find(n=>sel==='[aria-current]'?n.attributes?.['aria-current']:n.dataset?.step!=null&&sel==='[data-step="'+n.dataset.step+'"]')}
 getBoundingClientRect(){return {height:200,bottom:200,top:0}}
 showModal(){this.open=true} close(){this.open=false}
 scrollIntoView(){} remove(){}
 get text(){return [this.textContent,...this.children.map(n=>n.text)].join(' ')}
}
let elements={};for(const m of html.matchAll(/<(\w+)[^>]*?\sid="([\w-]+)"/g))elements[m[2]]=Object.assign(new N(m[1]),{id:m[2]});
let get=id=>{assert.ok(elements[id],id+' missing');return elements[id]};
const views=['run','memory','context','compare','events','inspect'].map(v=>Object.assign(new N('button'),{dataset:{view:v}}));
const filters=['all','tool','issue'].map(v=>Object.assign(new N('button'),{dataset:{filter:v}}));
get('speed').value='1';
let document={getElementById:get,createElement:t=>new N(t),createDocumentFragment:()=>new N('fragment'),querySelectorAll:sel=>sel==='#views button'?views:sel==='#filters button'?filters:['run','memory','context','compare','events'].map(s=>get(s+'Page'))};
let err=[],timer;
const ctx=vm.createContext({document,console:{error:e=>err.push(e)},Option:class extends N{constructor(t,v){super('option',t);this.value=v}},URLSearchParams,window:{},location:{hash:'',href:'offline'},setTimeout:fn=>{timer=fn;return 1},clearTimeout:()=>{timer=null}});
const evaluate=code=>vm.runInContext(code,ctx);
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 for(const s of scripts)evaluate(s);
 await tick();if(err.length)throw err[0];
 assert.equal(get('stepTitle').textContent,'Run tests');
 assert.match(get('stepContent').text,/test_corner_touch/);
 assert.match(get('stepContent').text,/python3/);
 assert.match(get('stageNote').text,/reproduce/);
 assert.equal(get('chapterList').children.length,10);
 get('nextStep').onclick();await tick();assert.equal(get('stepTitle').textContent,'Reasoning summary');
 get('playSteps').onclick();timer();await tick();assert.equal(get('stepTitle').textContent,'Apply patch');
 get('playSteps').onclick();assert.equal(timer,null);
 get('requestLinks').children[0].onclick();await tick();
 assert.equal(get('comparePage').hidden,false);assert.ok(get('promptRequest').value.includes('-13-'));
 get('contextJsonToggle').onclick();await tick();
 assert.match(get('contextJson').textContent,/logged_context_evidence/);
 views[1].onclick();assert.ok(!get('memoryPage').hidden);assert.match(get('memoryTotals').text,/41.6%/);
 assert.match(get('sampleDetail').text,/51.3%/);assert.match(get('compactions').text,/1,045/);
 assert.match(get('behavior').text,/Same test command/);
 get('cachePlot').children[0].onclick();assert.match(get('sampleDetail').text,/T1 · R1/);
 views[0].onclick();filters[2].onclick();assert.equal(get('chapterList').children.length,1);
 views[5].onclick();get('loadExample').onclick();get('loadExample').onclick();assert.match(get('importSummary').text,/Shared initial items: 2/);
 const upload=async obj=>{get('importFile').onchange({target:{files:[{size:500,text:async()=>JSON.stringify(obj)}]}});await tick()};
 await upload({type:'response.create',input:[{role:'user',content:'one'}],model:'m',headers:{Authorization:'SECRET'}});
 await upload({type:'response.create',input:[{role:'user',content:'one'},{role:'user',content:'two'}],model:'m2',headers:{Authorization:'SECRET'}});
 assert.match(get('importSummary').text,/input\[1\]/);assert.match(get('importSummary').text,/Changed settings: model/);
 for(const x of get('importList').children){x.open=true;x.ontoggle()}
 assert.doesNotMatch(get('importList').text,/SECRET/);
 get('clearImport').onclick();assert.equal(get('importList').children.length,0);
 await upload([{type:'message',role:'user',content:'hello'}]);assert.match(get('importStatus').text,/Input list/);
 views[0].onclick();evaluate('select(report.sessions[1].id)');await tick();assert.match(get('stepContent').text,/Modify main.py/);
 evaluate('explorer.render(undefined)');assert.equal(get('dashboard').hidden,true);assert.equal(get('empty').hidden,false);
 if(err.length)throw err[0];console.log('PASS exported scripts: playback, step links, comparison, context, cache chart, compaction, retests, filters, JSON A/B, switching, empty state');
})().catch(e=>{console.error(e);process.exitCode=1});
