// Node 18+ offline DOM regression checks. No browser, external packages, network or secrets.
// Run "node tests/closing_ui.cjs" from the repository root.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'closing.html'), 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const sample = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-c',
  'from closing import simulated; import json; print(json.dumps(simulated()))'],
  {cwd:root, encoding:'utf8', maxBuffer:12*1024*1024}));
const element = () => ({
  style:{}, dataset:{}, children:[], attributes:{}, clientWidth:268, clientHeight:198,
  append(child){this.children.push(child)},
  setAttribute(k,v){this.attributes[k]=v},
  getBoundingClientRect(){return {left:0,width:this.clientWidth}}
});

function page(payload) {
  const refs = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(m=>[m[1],element()]));
  refs.payload.textContent = JSON.stringify(payload);
  const callbacks={}, tasks=new Map();
  let task=0;
  const listen=(name,fn)=>{callbacks[name]=fn};
  const state={
    now:0, input:null, refs, callbacks, tasks,
    document:{body:element(),getElementById:id=>refs[id],createElement:element,addEventListener:listen},
    window:{addEventListener:listen},
    Date:class extends Date {static now(){return state.now}},
    setTimeout(fn,delay){tasks.set(++task,{fn,delay});return task},
    clearTimeout(id){tasks.delete(id)},
    setInterval(fn){state.tick=fn},
    fetch:async()=>({ok:true,json:async()=>state.input}),
    AbortController, location:{protocol:'http:'},
    run:cmd=>vm.runInContext(cmd,state),
    advance(){
      const [id,{fn,delay}]=tasks.entries().next().value;
      tasks.delete(id);
      state.now+=delay;
      return fn();
    },
    async feed(frame){
      state.input={mode:'Paper stream',frame};
      state.now=Date.parse(frame.at);
      await state.advance();
    }
  };
  vm.createContext(state);
  state.run(script);
  return state;
}

async function test(){
  const demo=page(sample), d=demo.refs;
  assert.equal(d.mode.textContent,'Synthetic replay');
  const choose=i=>d.scenarios.children[i].onclick();
  const scrub=i=>d.scrub.oninput({target:{value:i}});
  let checked=0;
  for (const [i,scenario] of sample.scenarios.entries()){
    choose(i);
    for(const zoom of ['wide','pair','final']){
      d[zoom].onclick();
      for(const [j,f] of scenario.frames.entries()){
        scrub(j);
        assert(!/NaN|Infinity|undefined/.test(d.plot.innerHTML));
        assert.equal(d.pos.textContent,(j+1)+' / '+scenario.frames.length);
        if(f.phase==='PUT'||f.phase==='CALL'){
          assert.equal(d.side.textContent,f.side==='P'?'Put ↓':'Call ↑');
          if(f.option)assert.equal(d.symbol.textContent,f.option.symbol);
        }
        checked++;
      }
    }
  }
  choose(0);
  scrub(0);
  d.jump.onclick();
  assert.equal(d.breakPrice.textContent,'6,979.85');
  assert.equal(d.strike.textContent,'6,975.00');
  assert.equal(d.itm.textContent,'6,980.00');
  d.play.onclick();
  for(let i=0;demo.tasks.size;i++){assert(i<200);demo.advance()}
  assert.equal(d.phase.textContent,'Session ended');
  assert.equal(d.ask.textContent,'—');
  assert.match(d.reason.textContent,/marked level/i);
  choose(2);
  scrub(0);
  for(const label of ['Downside break','Back inside','Both sides broken']){
    d.jump.onclick();
    assert.equal(d.phase.textContent,label);
  }
  scrub(+d.scrub.max);
  assert.match(d.reason.textContent,/whipsaw/i);
  choose(3);
  scrub(+d.scrub.max);
  assert.match(d.reason.textContent,/neither/i);
  const put=sample.scenarios[0].frames.find(f=>f.phase==='PUT');
  const end=sample.scenarios[0].frames.at(-1);
  const recorded=page({mode:'Recorded replay',scenarios:[
    {name:'Incomplete',frames:[{...end,outcome:'INCOMPLETE',issue:'Index disconnected'}]},
    {name:'Partial history',frames:[put]}
  ]}).refs;
  assert.equal(recorded.mode.textContent,'Recorded replay');
  assert.match(recorded.reason.textContent,/incomplete/i);
  recorded.scenarios.children[1].onclick();
  assert.equal(recorded.play.disabled,true);
  assert.equal(recorded.notice.hidden,false);

  // A first failed poll is deliberate. Each next feed() triggers the scheduled retry.
  const live=page(null), r=live.refs;
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(r.phase.textContent,'Disconnected');
  await live.feed(put);
  assert.equal(r.phase.textContent,'Downside break');
  assert.equal(r.ask.textContent,'$1.70');
  assert.equal(r.breakeven.textContent,'6,973.30');
  assert.equal(r.risk.textContent,'$170.00');
  assert.equal(r.entryBid.textContent,'$1.65');
  assert.equal(r.entryAge.textContent,'0.300 s');
  assert.equal(r.breakLag.textContent,'100 ms');
  live.now+=2100;
  live.tick();
  assert.equal(r.ask.textContent,'—');
  assert.equal(r.breakeven.textContent,'—');
  assert.equal(r.risk.textContent,'—');
  assert.equal(r.entryAsk.textContent,'$1.70');
  live.now+=3100;
  live.callbacks.visibilitychange();
  assert.equal(r.phase.textContent,'Feed stale');
  assert.equal(r.price.textContent,'—');
  assert.equal(r.strike.textContent,'—');
  assert.equal(r.entryAsk.textContent,'—');
  await live.feed({...put,option:{...put.option,symbol:'O:SPXW270106C06975000'}});
  assert.equal(r.ask.textContent,'—');
  assert.equal(r.breakeven.textContent,'—');
  await live.feed({...put,contract:null});
  assert.equal(r.entryAsk.textContent,'—');
  assert.equal(r.breakeven.textContent,'—');
  await live.feed({...put,entry_age:4.8});
  assert.equal(r.entryAsk.textContent,'—');
  await live.feed(sample.scenarios[1].frames.find(f=>f.phase==='CALL'));
  assert.equal(r.breakeven.textContent,'6,986.70');
  await live.feed({...put,event_at:new Date(Date.parse(put.at)+1000).toISOString()});
  assert.equal(r.phase.textContent,'Feed stale');
  assert.equal(r.ask.textContent,'—');
  await live.feed({...put,price:null});
  assert.equal(r.phase.textContent,'Feed stale');
  await live.feed({...put,phase:'BLOCKED',valid:false});
  assert.equal(r.price.textContent,'6,979.85');
  assert.equal(r.mode.textContent,'Price only');
  assert.equal(r.side.textContent,'—');
  assert.equal(r.ask.textContent,'—');
  await live.feed({...put,phase:'SYNC',valid:false});
  assert.equal(r.phase.textContent,'Syncing range');
  assert.equal(r.ask.textContent,'—');
  await live.feed(put);
  live.now=Date.parse(put.close);
  live.callbacks.pageshow();
  assert.equal(r.phase.textContent,'Session ended');
  assert.equal(r.price.textContent,'—');
  await live.feed({at:put.at,phase:'CLOSED',close:null});
  assert.equal(r.phase.textContent,'Market closed');
  assert(!/NaN|Infinity/.test(r.plot.innerHTML));
  console.log('Passed '+checked+' frame/window combinations and replay, quote, stale and resume checks.');
}
test().catch(err=>{console.error(err);process.exitCode=1});
