// Standalone page tests. Use Node 18+ without remote resources.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname,'..');
const html = execFileSync(process.env.PYTHON||'python',['-c','from build_live import build; print(build(),end="")'],{cwd:root,encoding:'utf8'});
const pine = html.match(/<textarea [^>]+>([\s\S]*?)<\/textarea>/)[1]
  .replaceAll('&lt;','<').replaceAll('&gt;','>').replaceAll('&amp;','&');
assert.equal(pine,fs.readFileSync(path.join(root,'last_minute.pine'),'utf8'));
const script=html.split('<script>')[1].split('</script>')[0];
function element(){
  return {value:'',dataset:{},style:{},attributes:{},children:[],focus(){},select(){this.selected=true},
    addEventListener(k,h){this[k]=h}, setAttribute(k,v){this.attributes[k]=v},
    append(...nodes){this.children.push(...nodes)}, replaceChildren(...nodes){this.children=nodes},
    querySelector(s){if(s==='time')return this.clock ||= element(); return null}};
}
const ids=[...html.matchAll(/\sid="([^"]+)"/g)].map(m=>m[1]);
const el=Object.fromEntries(ids.map(id=>[id,element()]));
assert.equal(Object.keys(el).length,ids.length);
el.pine.value=pine;
const steps=Array.from({length:4},()=>element());
const ctx=vm.createContext({Intl,Date,document:{getElementById:id=>el[id],querySelectorAll:()=>steps,
  createElement:element,addEventListener(){}},setInterval(){},setTimeout(){},navigator:{}});
vm.runInContext(script,ctx);
const closes=vm.runInContext('closes',ctx);
assert.equal(closes.length,502);
const calendar=vm.runInContext('schedule',ctx);
for (const end of closes){
  for (const [offset,phase] of [[-600001,0],[-600000,1],[-120001,1],[-120000,2],[-60001,2],[-60000,3],[-1,3]]) {
    const state=calendar(end*1000+offset);
    assert.equal(state.phase,phase);
    assert.equal(state.close,end*1000);
  }
  assert.notEqual(calendar(end*1000)?.close,end*1000);
}
assert.equal(calendar(Date.parse('2027-11-26T17:59:00Z')).phase,3);
assert.equal(calendar(Date.parse('2027-07-06T19:59:00Z')).phase,3);
assert.equal(calendar(Date.parse('2027-01-06T20:59:00Z')).phase,3);
el.sample.onclick();
assert.match(el.result.textContent,/Illustration/);
assert.equal(el.directionValue.textContent,'6,975.00');
assert.equal(el.itmValue.textContent,'6,980.00');
assert.match(el.expense.textContent,/\$70\.00.*6,974\.30.*5\.55 points below/);
assert.equal(el.expense.hidden,false);
for(const value of ['6980','6984','6,981','-1','6,9','NaN']){
  el.px.value=value;el.px.input();
  assert.ok(el.gridSection.hidden);
  assert.equal(el.premium.value,'');
  assert.ok(el.expense.hidden);
}
el.px.value='6985';el.px.input();
assert.equal(el.directionValue.textContent,'6,990.00');
assert.equal(el.itmValue.textContent,'6,980.00');
el.premium.value='.70';el.premium.input();
assert.match(el.expense.textContent,/\$70\.00.*6,990\.70.*5\.70 points above/);
for(const value of ['-1','0','NaN','1e5','1.234','99999']){
  el.premium.value=value;el.premium.input();
  assert.match(el.expense.textContent,/positive premium/);
}
el.spread.onclick();assert.equal(el.hi.value,'');assert.ok(el.gridSection.hidden);
assert.equal(el.premium.value,'');
assert.ok(el.direct.href.includes('SPREADEX%3ASPX'));
assert.equal(el.mount.children.length,0);
el.load.onclick();
const widget=el.mount.children[0].children[2];
assert.equal(JSON.parse(widget.textContent).symbol,'SPREADEX:SPX');
assert.equal(JSON.parse(widget.textContent).interval,'1');
widget.onerror();widget.onload();
assert.match(el.status.textContent,/unavailable here/);
el.cash.onclick();
assert.ok(el.direct.href.includes('SP%3ASPX'));
(async()=>{
  await el.copyStudy.onclick();
  assert.ok(el.pine.selected && el.studyDetails.open);
  let copy;
  ctx.navigator.clipboard={writeText:async v=>{copy=v}};
  await el.copyStudy.onclick();
  assert.equal(copy,pine);
  console.log('Passed 502 sessions, clock boundaries, manual grid, source reset, embed fallback and Pine copy checks.');
})().catch(e=>{console.error(e);process.exitCode=1});
