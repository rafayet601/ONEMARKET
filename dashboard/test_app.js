// Exercise the actual inline script and model packaged in the offline file.
// The small DOM adapter checks rendering and state transitions, not browser layout.
"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const crypto=require("node:crypto");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,'../build/dashboard/OneMarket.html'),'utf8');
const model=JSON.parse(html.match(/<script type="application\/json" id="dataset">([\s\S]*?)<\/script>/)[1]);
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
function boot(fetch){
 const listeners={}, nodes=new Map();
 function parse(markup){
  const ids=[];
  for(const [,id] of markup.matchAll(/ id="([\w-]+)"/g)){nodes.set(id,element());ids.push(id)}
  return ids;
 }
 function element(){
  const classes=new Set();
  return {hidden:false, open:false, textContent:'', value:'',clientWidth:710,clientHeight:376,
   set innerHTML(value){
    for(const id of this.children||[])nodes.delete(id);
    this.contents=value;this.children=parse(value);
   },get innerHTML(){return this.contents},
   showModal(){this.open=true},close(){this.open=false},scrollIntoView(){},
   getBoundingClientRect(){return {top:0,left:0}},
   classList:{contains:key=>classes.has(key),toggle(key){if(classes.has(key))classes.delete(key);else classes.add(key)}}};
 }
 const el=id=>nodes.get(id);
 parse(html.slice(0,html.indexOf('<script type="application/json"'))+' id="dataset"');
 el('dataset').textContent=JSON.stringify({...model,standalone:!fetch});
 const document={getElementById:el,body:element(),querySelectorAll:()=>[],addEventListener:(k,f)=>listeners[k]=f};
 const context=vm.createContext({document,crypto,fetch,AbortSignal,ResizeObserver:class {observe(){}},setTimeout(){},clearTimeout(){},
  setInterval:fn=>fn,clearInterval(){}});
 const run=expr=>vm.runInContext(expr,context);
 const act=code=>listeners.click({target:{closest:()=>({dataset:{do:code}})}});
 const key=key=>listeners.keydown({key,target:{tagName:'BODY'}});
 const submit=()=>el('ticketForm').onsubmit({preventDefault(){}});
 run(script);
 return {el,run,act,key,submit};
}

test('self-contained workspace, watchlist, chart intervals and keyboard controls',()=>{
 assert.equal(script,['drill.js','feed.js','amend.js','flow.js','order_history.js','app.js'].map(name=>fs.readFileSync(path.join(__dirname,name),'utf8')).join('\n'));
 assert.ok(html.includes(fs.readFileSync(path.join(__dirname,'style.css'),'utf8')));
 assert.doesNotMatch(html,/<script\s+src|<link\s+|__DATA__|__STYLE__|__DRILL__|__FEED__|__AMEND__|__FLOW__|__ORDER_HISTORY__|__APP__/);
 assert.equal(model.standalone,true);
 assert.match(html,/connect-src 'none'/);
 assert.match(html,/<td>NEXA<\/td><td>128\.40<\/td><td>128\.35<\/td><td>128\.45<\/td>/);
 const {el,act,key,run}=boot();
 assert.equal(el('startup').hidden,true);
 assert.equal(el('trade').hidden,false);
 assert.equal((el('watch').innerHTML.match(/class="ticker/g)||[]).length,5);
 assert.match(el('quote').innerHTML,/128\.40/);
 assert.equal(el('total').textContent,'৳6,422.50');
 assert.equal(el('balance').textContent,'৳18,577.50');
 for(let i=1;i<=5;i++){
  key(String(i));
  for(const interval of [1,2,5,15]){
   act('interval:'+interval);
   assert.equal(run('barsFor(active).length'),180/interval);
   for(const w of [288,535,1024]){
    el('plot').clientWidth=w;
    for(const style of ['candles','line']){
     act('plot:'+style);
     assert.doesNotMatch(el('plot').innerHTML,/NaN|undefined|Infinity/);
     assert.match(el('plot').innerHTML,new RegExp(model.market.instruments[i-1].symbol+' '+interval+' minute'));
     el('plot').onpointermove({clientX:150,clientY:60});
     assert.match(el('crosshair').innerHTML,/cursor-tag/);
     el('plot').onpointerleave();
     assert.equal(el('crosshair').innerHTML,'');
    }
   }
  }
 }
 act('interval:2');act('average');assert.equal(run('ma'),true);
 act('interval:15');assert.equal(run('ma'),false);
 act('expand');assert.ok(el('chartPanel').classList.contains('expanded'));
 key('Escape');assert.ok(!el('chartPanel').classList.contains('expanded'));
 key('s');assert.equal(run('side'),'SELL');key('b');assert.equal(run('side'),'BUY');
 act('theme');assert.equal(run("document.body.classList.contains('light')"),true);
 act('book:tape');assert.match(el('book').innerHTML,/12:59:56/);
 act('book:depth');assert.match(el('book').innerHTML,/Spread 0\.10/);
});

test('all offline choices reconcile fills, open quantity, reservations and cancellation',()=>{
 const {el,act,run,submit}=boot();
 const counts={};
 function check(snapshot){
  assert.deepEqual(JSON.parse(run('JSON.stringify(state)')),snapshot);
  const a=model.initial.account, shares=a.shares.slice(), reserved=[0,0,0,0,0];
  let cash=a.cash_minor,held=0;
  const idx=o=>model.market.instruments.findIndex(i=>i.id===o.instrument_id);
  for(const t of snapshot.trades){
   const delta=t.qty_units*(t.side==='BUY'?1:-1);
   cash-=delta*t.price_ticks;
   shares[idx(t)]+=delta;
  }
  for(const o of snapshot.orders){
   if(o.side==='BUY')held+=o.remaining*o.price_ticks;
   else reserved[idx(o)]+=o.remaining;
   assert.equal(o.filled_units,snapshot.trades.reduce((count,t)=>count+t.qty_units,0));
  }
  assert.deepEqual(snapshot.account,{cash_minor:cash,held_minor:held,shares,reserved});
  const {weights,working,net}=JSON.parse(run('JSON.stringify(exposure())'));
  assert.equal(working.BUY,held);
  assert.equal(working.SELL,snapshot.orders.reduce((n,o)=>n+(o.side==='SELL'?o.remaining*o.price_ticks:0),0));
  const marked=shares.map((v,i)=>v*(snapshot.trades.find(t=>idx(t)===i)?.price_ticks??model.market.instruments[i].last));
  assert.deepEqual(weights.map(w=>w.value),[...marked,cash]);
  assert.equal(net,marked.reduce((n,v)=>n+v,cash));
  const status=snapshot.orders[0]?.status||'REJECTED';
  counts[status]=(counts[status]||0)+1;
 }
 for(const [i,instrument] of model.market.instruments.entries()){
  for(const side of ['BUY','SELL'])for(const px of [instrument.bids[0][0],instrument.last,instrument.asks[0][0]])for(const q of model.sizes){
   act('reset');act('stock:'+i);act('side:'+side);act('price:'+px);act('qty:'+q);
   const key=[instrument.id,side,px,q].join('-'),snapshot=model.choices[key];
   assert.ok(snapshot,key);
   submit();assert.ok(el('dialog').open);
   assert.match(el('dialog').innerHTML,/Review (buy|sell) order/);
   assert.equal(run('state.head'),model.initial.head);
   act('confirm');check(snapshot);
   assert.match(el('ticket').innerHTML,/Order receipt/);
   assert.doesNotMatch(el('ticket').innerHTML,/ticketForm|undefined|NaN|after reserve/);
   if(snapshot.rejections.length){
    assert.match(el('dialog').innerHTML,/Order rejected/);
    assert.match(el('holdings').innerHTML,/Insufficient/);act('dismiss');
   }else if(snapshot.orders[0].remaining){
    const id=snapshot.orders[0].order_id;
    act('cancel:'+id+':'+instrument.id);assert.match(el('dialog').innerHTML,/Cancel open order/);
    act('confirmCancel:'+id+':'+i);
    check(model.choices['cancel-'+key]);
    assert.match(el('holdings').innerHTML,/CANCELED/);
   }
  }
 }
 assert.deepEqual(counts,{OPEN:64,FILLED:31,PARTIAL:1,REJECTED:24,CANCELED:65});
 assert.equal(Object.keys(model.choices).length,185);
});

test('trace the same purchase from a working order, either version and either fill',()=>{
 const {el,act,run,submit}=boot();
 act('qty:100');submit();act('confirm');
 const before=run('JSON.stringify(state)');
 for(const source of ['ticket','holdings']){
  assert.match(el(source).innerHTML,/data-do="trace:17:123456"/);
  act('trace:17:123456');
  assert.ok(el('dialog').open);
  assert.match(el('dialog').innerHTML,/#17 · Partially filled/);
  assert.match(el('dialog').innerHTML,/20 shares working/);
  assert.match(el('dialog').innerHTML,/Cash held<\/small><strong>৳2,569\.00/);
  act('dismiss');
 }
 assert.equal(run('JSON.stringify(state)'),before);
 act('amend:17:123456');act('amendOption:1');act('confirmAmend');act('tab:History');
 const after=run('JSON.stringify(state)');
 for(const number of [17,19]){
  act('trace:'+number+':123456');
  const content=el('dialog').innerHTML;
  assert.match(content,/NEXA/);
  assert.match(content,/#19 · Filled/);
  assert.match(content,/Shares filled<\/small><strong>100/);
  assert.match(content,/Avg. fill price<\/small><strong>৳128\.46/);
  assert.match(content,/Gross value<\/small><strong>৳12,846\.00/);
  assert.match(content,/Cash held<\/small><strong>৳0\.00/);
  assert.match(content,/Filled 80 at ৳128\.45[\s\S]*Replaced #17[\s\S]*Filled 20 at ৳128\.50/);
  act('dismiss');
 }
 act('tab:Fills');
 for(const [index,order] of [[0,19],[1,17]]){
  assert.ok(el('holdings').innerHTML.includes('traceFill:'+index));
  act('traceFill:'+index);
  const selected=el('dialog').innerHTML.split('aria-current="true"')[1].split('</li>')[0];
  assert.ok(selected.includes('C-123456-'+order+'-1'));
  act('dismiss');
 }
 assert.equal(run('JSON.stringify(state)'),after);
 run('state.order_events.pop()');
 act('trace:17:123456');
 assert.match(el('dialog').innerHTML,/Order details unavailable/);
 assert.doesNotMatch(el('dialog').innerHTML,/Gross value/);
});

test('every accepted standalone order and amendment reconciles with the detail view',()=>{
 const {run}=boot();
 const count=run(`(()=>{
   const saved=state;
   let checked=0;
   const snapshots=Object.values(data.choices).concat(Object.values(data.changes).flatMap(
    choices=>choices.flatMap(c=>c.cancel?[c.result,c.cancel]:[c.result])));
   for(const snapshot of snapshots){
    state=snapshot;
    for(const o of state.orders){
     const r=orderTrace(state,o.instrument_id,o.order_id);
     const gross=state.trades.reduce((sum,t)=>sum+BigInt(t.qty_units)*BigInt(t.price_ticks),0n);
     if(r.gross!==gross||r.heldCash!==BigInt(state.account.held_minor)||
        r.heldShares!==BigInt(state.account.reserved[indexOf(o.instrument_id)]))throw Error('projection mismatch');
     orderDetails(o.instrument_id,o.order_id);
     if(!$('dialog').innerHTML.includes('id="orderTrace"'))throw Error('missing order details');
     $('dialog').close();
    }
    if(state.orders.length)checked++;
   }
   state=saved;
   return checked;
 })()`);
 assert.equal(count,185-24+130+65);
});

test('partial execution and canceled residual keep the fill and change the last trade',()=>{
 const {el,act,run,submit}=boot();
 act('qty:100');submit();
 assert.match(el('dialog').innerHTML,/80 shares/);
 assert.match(el('dialog').innerHTML,/20 shares/);
 assert.match(el('dialog').innerHTML,/৳2,569\.00/);
 act('confirm');
 assert.equal(run('funds()'),1215500);
 assert.equal(run('held(0)'),180);
 assert.equal(run('quoteChoices()[1]'),null);
 assert.match(el('book').innerHTML,/128\.45 ◆/);
 assert.equal(run('last(0)'),12845);
 assert.equal(run('barsFor(0).at(-1)[5]'),80);
 assert.match(el('holdings').innerHTML,/PARTIAL/);
 assert.match(el('ticket').innerHTML,/80 \/ 100 filled/);
 assert.match(el('ticket').innerHTML,/Cancel 20 remaining/);
 act('stock:1');
 assert.match(el('ticket').innerHTML,/NEXA/);
 assert.match(el('ticket').innerHTML,/৳2,569\.00/);
 act('confirm');assert.equal(run('funds()'),1215500);
 act('cancel:17:123456');act('confirmCancel:17:0');
 assert.match(el('ticket').innerHTML,/Canceled/);
 assert.match(el('ticket').innerHTML,/৳14,724\.00/);
 assert.doesNotMatch(el('ticket').innerHTML,/Cancel 20 remaining/);
 assert.equal(run('funds()'),1472400);
 assert.equal(run('held(0)'),180);
 act('tab:Fills');assert.match(el('holdings').innerHTML,/৳10,276\.00/);
 act('askReset');act('reset');
 assert.equal(run('state.head'),model.initial.head);
});

test('portfolio and reference panels show the matched reference ledger through settlement',()=>{
 const {el,act,run}=boot();
 act('page:portfolio');assert.match(el('portfolio').innerHTML,/৳78,910\.00/);
 act('page:replay');
 const expected=[/SIM-3/,/34\.15 ms/,/Insufficient buying power/,/Human review pending/,/Reconciled/];
 for(const [i,pattern] of expected.entries()){
  act('step:'+i);assert.match(el('replay').innerHTML,pattern);
  assert.doesNotMatch(el('replay').innerHTML,/undefined|NaN|\[object Object\]/);
  if(i===3)for(const [n,c] of model.journey.surveillance.cases.entries()){
    act('case:'+n);assert.ok(el('replay').innerHTML.includes(c.reason));
  }
 }
 assert.match(el('replay').innerHTML,/৳710\.00/);
 assert.match(el('replay').innerHTML,/60 shares · ৳410\.00/);
 act('info');assert.ok(el('dialog').innerHTML.includes(model.journey.state_hash));
 assert.deepEqual(Array.from(el('dialog').innerHTML.matchAll(/<b class="">([^<]+)<\/b>/g),m=>m[1]),
                  ['2026-12-15','20261212','1','5','600 s','2 of 2','2','English · Bengali']);
 assert.equal(run('state.head'),model.initial.head);
});

test('Session replay Start over restores a fresh walkthrough and preserves the practice order',()=>{
 const {el,act,run,submit}=boot();
 act('qty:100');submit();act('confirm');
 assert.equal(run('state.orders[0].status'),'PARTIAL');
 const practice=run('JSON.stringify(state)');
 const shown=()=>el('replay').innerHTML;
 const advance=label=>{
  const button=shown().match(/<button [^>]*data-do="([^"]+)"[^>]*>(Next|Start over)/);
  assert.equal(button?.[2],label);
  act(button[1]);
 };
 act('page:replay');
 const fresh=[shown()];
 for(let i=1;i<=4;i++){advance('Next');fresh.push(shown())}
 assert.match(fresh[1],/Update #4 · ADD ASK/);
 assert.ok(fresh[3].includes(model.journey.surveillance.cases[0].reason));
 for(const [actions,status] of [
  [['feed:drop'],/Feed gap/],
  [['feed:drop','feed:late'],/Still invalid/],
  [['feed:drop','feed:recover'],/Recovery verified/],
  [['feed:seek:21'],/Session closed/]
 ]){
  act('step:1');act('feed:seek:8');actions.forEach(act);
  const feed=shown();
  assert.match(feed,status);
  act('step:3');act('case:1');
  assert.ok(shown().includes(model.journey.surveillance.cases[1].reason));
  // Navigating away, including via Trades, must not silently clear a gap.
  act('step:4');act('step:0');act('page:portfolio');act('page:replay');
  advance('Next');assert.equal(shown(),feed);
  act('step:3');assert.match(shown(),/data-do="case:1" aria-pressed="true"/);
  advance('Next');advance('Start over');
  assert.equal(shown(),fresh[0]);
  for(const panel of fresh.slice(1)){advance('Next');assert.equal(shown(),panel)}
  assert.equal(run('feedPhase'),'history');
  assert.equal(run('JSON.stringify(state)'),practice);
 }
});

test('a missing receipt locks submission until an explicit identical retry',async()=>{
 const sent=[],settle=()=>new Promise(resolve=>setImmediate(resolve));
 const result=model.choices['123456-BUY-12845-50'];
 const {el,act,run,submit}=boot(async(route,request)=>{
  if(route==='/api/session')return {ok:true,json:async()=>({...model.initial,session_id:'1'.repeat(32)})};
  assert.equal(request.headers['X-Practice-Session'],'1'.repeat(32));
  sent.push(JSON.parse(request.body));
  if(sent.length===1)throw Error('lost reply');
  return {ok:true,json:async()=>({...result,session_id:'1'.repeat(32)})};
 });
 await settle();
 el('price').value='128.42';el('price').oninput();
 assert.equal(el('submit').disabled,true);
 el('price').value='128.45';el('price').oninput();
 assert.equal(el('submit').disabled,false);
 submit();act('confirm');act('confirm');await settle();
 assert.equal(sent.length,1);
 assert.match(el('dialog').innerHTML,/Receipt unavailable/);
 act('dismiss');act('cancel:17:123456');await settle();
 assert.equal(sent.length,1);
 act('dismiss');act('stock:2');submit();await settle();
 assert.equal(sent.length,1);
 assert.match(el('dialog').innerHTML,/NEXA/);
 act('retry');await settle();
 assert.equal(sent.length,2);
 assert.deepEqual(sent[0],sent[1]);
 assert.equal(run('pending'),null);
 assert.equal(run('state.head'),result.head);
});


test('market playback excludes future prints, locks trading and restores the original ticket',()=>{
 const {el,act,run,key}=boot();
 act('price:12835');act('qty:100');act('rewind');
 assert.equal(run('cursor'),45);
 assert.ok(el('holdings').hidden);
 assert.equal(run('stock().tape.length'),180);
 assert.equal(run('stock().bars.length'),45);
 assert.equal(run('stock().volume'),run('total(stock().tape.map(t=>t.qty))'));
 assert.equal(run('stock().high'),run('Math.max(...stock().tape.map(t=>t.price))'));
 assert.match(el('book').innerHTML,/10:44:56/);
 assert.doesNotMatch(el('book').innerHTML,/10:45:01|12:59:56/);
 assert.doesNotMatch(el('ticket').innerHTML,/ticketForm/);
 act('confirm');key('s');key('2');
 assert.equal(run('state.head'),model.initial.head);
 assert.equal(run('stock().symbol'),'ORBT');
 assert.equal(run('side'),'BUY');
 el('timeline').oninput({target:{value:'1'}});
 assert.equal(el('clock').textContent,'10:01');
 assert.doesNotMatch(el('plot').innerHTML,/NaN|Infinity/);
 act('play');run('playTimer()');
 assert.equal(run('cursor'),2);
 act('speed:15');act('skip:15');
 assert.equal(run('cursor'),17);
 assert.equal(run('playTimer'),null);
 run('seek(duration-1)');act('play');run('playTimer()');
 assert.equal(el('clock').textContent,'13:00');
 assert.equal(run('playTimer'),null);
 act('finish');
 assert.equal(run('stock().symbol'),'NEXA');
 assert.equal(run('price'),12835);
 assert.equal(run('qty'),100);
 assert.equal(el('total').textContent,'৳12,835.00');
 assert.ok(!el('holdings').hidden);
});


test('isolated drill follows the actual maker fill to the two gross receipts',()=>{
 const {el,act,submit,run}=boot();
 act('price:12835');submit();act('confirm');
 const receipt=run('state.head');
 assert.notEqual(receipt,model.initial.head);
 act('page:drill');
 const subtitles=['Opening book','Bid posted','Partial fill','Balance canceled','Shares sold','Order rejected','Settled'];
 const cash=[2500000,1216000,1216000,1729600,2114650,2114650,2114650];
 for(let i=0;i<subtitles.length;i++){
  if(i)act('drill:'+i);
  const view=el('drill').innerHTML;
  assert.match(view,new RegExp(subtitles[i]));
  assert.doesNotMatch(view,/NaN|undefined|Infinity|\[object Object\]/);
  assert.ok(view.includes(run('money('+cash[i]+')')));
  assert.ok(el('watch').hidden&&el('trade').hidden);
  if(i<6)assert.doesNotMatch(view,/Settlement receipts|C-123456-20-1/);
  if(i===2){assert.match(view,/৳5,136\.00/);assert.match(view,/40 shares/)}
  if(i===5)assert.match(view,/Insufficient buying power/);
  if(i===6){
   for(const token of ['C-123456-18-1','C-123456-20-1','৳7,704.00','৳3,850.50','2026-12-15','Matched',model.drill.settlement.state_hash]){
    assert.ok(view.includes(token),token);
   }
  }
 }
 act('drill:0');assert.doesNotMatch(el('drill').innerHTML,/Settlement receipts/);
 act('page:trade');assert.equal(run('state.head'),receipt);
 assert.match(el('holdings').innerHTML,/OPEN/);
});

test('receipt timeline keeps paired settlement, revision hashes and practice balances separate',()=>{
 const {el,act,run}=boot();
 const original=run('JSON.stringify(state)');
 const {timeline}=model.drill;
 const select=stage=>act('drill:receipt:'+stage);
 const view=()=>el('drill').innerHTML;
 act('page:drill');
 select(0);assert.doesNotMatch(view(),/receiptLedger/);
 act('drill:6');
 function verify(index,settledCash,settledShares,settled,pending,exceptions,legs){
  const {sequence,head,projection}=timeline[index];
  const text=view();
  assert.equal((text.match(/aria-pressed="true"/g)||[]).length,1);
  assert.match(text,new RegExp('id="receipt-'+index+'"[^>]*aria-pressed="true"'));
  assert.ok(text.includes('Revision #'+sequence+' · SHA-256'));
  for(const hash of [head,projection.state_hash,projection.state.scenario_hash])assert.ok(text.includes(hash));
  for(const other of timeline)if(other.head!==head)assert.ok(!text.includes(other.head));
  assert.deepEqual([...text.matchAll(/<strong class="[^"]*">([^<]+)<\/strong>/g)].map(m=>m[1]),
   ['৳21,146.50',settledCash,'130',settledShares]);
  const values=[...text.matchAll(/<span>([^<]+)<\/span><b class="[^"]*">([^<]*)<\/b>/g)].map(m=>m.slice(1));
  assert.deepEqual(values.slice(0,4),[['Settled trades',String(settled)],['Pending',String(pending)],
   ['Open exceptions',String(exceptions)],['Reconciliation','Matched']]);
  assert.deepEqual(values.slice(-2),[['Net cash · BDT','−3,853.50'],['Net shares','+30']]);
  assert.deepEqual(values.filter(([field])=>field.endsWith(' leg')).map(([,value])=>value),legs);
  assert.equal((text.match(/>Open exception</g)||[]).length,exceptions);
  act('info');assert.ok(el('dialog').innerHTML.includes(head));act('dismiss');
 }
 const final=()=>verify(4,'৳21,146.50','130',2,0,0,Array(4).fill('Confirmed'));
 const cashOnly=index=>verify(index,'৳25,000.00','100',0,0,2,['Confirmed','Missing','Confirmed','Missing']);
 final();select('next');final();
 select(0);select('prev');
 verify(0,'৳25,000.00','100',0,2,0,Array(4).fill('Missing'));
 el('receiptHashes').open=true;
 select('next');cashOnly(1);
 select('next');cashOnly(2);
 assert.match(view(),/unchanged from stage 2/);
 assert.notEqual(timeline[1].head,timeline[2].head);
 assert.deepEqual(timeline[1].projection,timeline[2].projection);
 assert.ok(el('receiptHashes').open);
 select(3);select(99);
 verify(3,'৳17,296.00','160',1,0,1,['Confirmed','Confirmed','Confirmed','Missing']);
 select('prev');cashOnly(2);
 act('drill:0');assert.doesNotMatch(view(),/receiptLedger/);
 act('drill:6');final();
 act('page:trade');select(0);
 assert.equal(run('JSON.stringify(state)'),original);
});

test('connected desk through HTTP handler and real streaming worker, including cancel all', {timeout:45000}, async t=>{
 const {spawn}=require('node:child_process'), {once}=require('node:events');
 const loopback=process.env.ONEMARKET_TEST_LOOPBACK==='1';
 const args=['-B','-u','-m','dashboard.gateway_fixture'];
 if(loopback)args.push('--loopback');
 const bridge=spawn('python3',args,{
  cwd:path.join(__dirname,'..'), env:{ONEMARKET_ENV:'SIM', ...process.env}, stdio:['pipe','pipe','inherit']});
 const result=once(bridge,'exit');
 t.after(async()=>{
  if(loopback&&bridge.exitCode===null)bridge.kill('SIGINT');
  bridge.stdin.end();
  assert.deepEqual(await result,[0,null]);
 });
 const responses=require('node:readline').createInterface({input:bridge.stdout})[Symbol.asyncIterator]();
 let origin;
 if(loopback){
  const {done,value:line}=await responses.next();
  if(done)assert.fail('Loopback server closed before reporting a listening address. Check the Python startup error above.');
  assert.match(line,/^Local SIM dashboard at http:\/\/127\.0\.0\.1:\d+\/$/);
  origin=new URL(line.split(' ').pop()).origin;
  const page=await fetch(origin+'/',{redirect:'error'});
  assert.equal(page.status,200);
  assert.equal(page.headers.get('cache-control'),'no-store');
  const source=await page.text();
  assert.ok(source.includes(script));
  assert.match(source,/"standalone":false/);
  assert.match(source,/connect-src 'self'/);
 }
 let lastRequest, n=0;
 const {el,act,submit,run}=boot(async(route,request)=>{
  n++;
  lastRequest=JSON.parse(request.body);
  if(loopback)return fetch(origin+route,{...request,headers:{...request.headers,Origin:origin},redirect:'error'});
  bridge.stdin.write(JSON.stringify({route,body:request.body,generation:request.headers['X-Practice-Session'],
    idempotency:request.headers['Idempotency-Key']})+'\n');
  const response=JSON.parse((await responses.next()).value);
  return {ok:response.code===200,status:response.code,json:async()=>response.data};
 });
 async function receipt(){
  const start=Date.now();
  while(run('busy')){
   assert.ok(Date.now()-start<20000,'controller did not return');
   await new Promise(resolve=>setTimeout(resolve,10));
  }
  assert.equal(run('pending'),null);
  assert.equal(run('ready'),true);
  assert.equal(run('total(stocks.map((s,i)=>dayChange(i)))'),run(
    'state.account.cash_minor-data.initial.account.cash_minor+total(stocks.map((s,i)=>last(i)*state.account.shares[i]-s.previous*data.initial.account.shares[i]))'));
 }
 await receipt();
 assert.match(el('session').innerHTML,/Saved locally · Receipt #1/);
 // Multi-level NEXA sweep, plus a working sell with the same ID on ORBT.
 act('price:12850');
 el('qty').value='150';el('qty').oninput();
 submit();assert.match(el('dialog').innerHTML,/Average price.*128\.47/s);
 assert.match(el('dialog').innerHTML,/Extra cost vs best ask.*?৳3\.00/s);
 act('confirm');await receipt();
 assert.equal(run('state.trades.length'),2);
 assert.equal(run('funds()'),572900);
 act('stock:1');act('side:SELL');act('qty:50');act('price:8650');submit();act('confirm');await receipt();
 assert.equal(run('activeOrders().length'),2);
 assert.equal(run('held(1)'),50);
 act('rewind');act('page:portfolio');
 assert.equal(el('total'),undefined);
 assert.match(el('portfolio').innerHTML,/Cancel all \(2\)/);
 assert.match(el('portfolio').innerHTML,/Buy limits.*?৳1,285\.00.*?Sell limits.*?৳4,325\.00/s);
 const equity=run('exposure().net');
 act('cancelAll');assert.match(el('dialog').innerHTML,/৳1,285\.00/);
 act('dismiss');assert.equal(n,3);
 const head=run('state.head');
 act('cancelAll');act('confirmAll:'+head);await receipt();
 assert.deepEqual(lastRequest,{head,action:'CANCEL_ALL'});
 assert.equal(n,4);
 assert.equal(run('activeOrders().length'),0);
 assert.equal(run('held(1)'),100);
 assert.equal(run('funds()'),701400);
 assert.equal(run('exposure().net'),equity);
 assert.equal(run('exposure().working.BUY+exposure().working.SELL'),0);
 assert.equal(run('held(0)'),240);
 assert.equal(run('state.trades.length'),2);
 assert.match(el('portfolio').innerHTML,/CANCELED/);
 act('page:trade');act('side:SELL');act('qty:250');submit();act('confirm');await receipt();
 assert.match(el('dialog').innerHTML,/Insufficient available shares/);
 assert.equal(run('funds()'),701400);
 act('dismiss');act('side:BUY');act('price:8640');act('qty:10');submit();act('confirm');await receipt();
 assert.equal(run('activeOrders().length'),1);
 const generation=run('state.session_id'),prior=run('state.head'), requests=n;
 act('halt');assert.match(el('dialog').innerHTML,/Halt and cancel all/);
 act('dismiss');assert.equal(n,requests);
 act('halt');act('confirmHalt:'+prior);await receipt();
 assert.deepEqual(lastRequest,{action:'HALT',head:prior});
 assert.equal(run('state.halted'),true);
 assert.equal(run('state.trades.length'),2);
 assert.equal(run('funds()'),701400);
 assert.match(el('session').innerHTML,/Trading halted/);
 assert.match(el('ticket').innerHTML,/Session locked/);
 assert.doesNotMatch(el('ticket').innerHTML,/ticketForm/);
 act('confirm');act('confirmHalt:'+prior);assert.equal(n,requests+1);
 act('refresh');await receipt();
 assert.equal(run('state.halted'),true);
 act('askReset');act('reset');await receipt();
 assert.match(el('session').innerHTML,/Trading enabled/);
 assert.notEqual(run('state.session_id'),generation);
 assert.equal(run('state.head'),model.initial.head);
 assert.equal(run('state.orders.length'),0);
 assert.equal(run('funds()'),2500000);
 // Real retained handler and streaming controller. Lock a partially filled
 // bid while an increase exceeds buying power, then reprice its 20 shares.
 act('stock:0');act('side:BUY');act('price:12845');act('qty:100');
 submit();act('confirm');await receipt();
 assert.equal(run('activeOrders()[0].remaining'),20);
 act('amend:17:123456');
 assert.match(el('dialog').innerHTML,/Amend order #17/);
 const change=(px,qty)=>{
  el('amendPrice').value=px;el('amendQty').value=qty;el('amendQty').oninput();
 };
 change('128.45','20');assert.equal(el('amendSubmit').disabled,true);
 change('128.46','20');assert.equal(el('amendSubmit').disabled,true);
 change('128.50','21');assert.equal(el('amendSubmit').disabled,true);
 change('128.50','200');assert.match(el('amendPreview').innerHTML,/Insufficient buying power/);
 act('confirmAmend');await receipt();
 assert.match(el('dialog').innerHTML,/Amendment rejected/);
 assert.equal(run('activeOrders()[0].order_id'),17);
 assert.equal(run('funds()'),1215500);
 act('dismiss');act('amend:17:123456');change('128.50','20');
 assert.match(el('amendPreview').innerHTML,/12,154\.00/);
 act('confirmAmend');await receipt();
 assert.equal(lastRequest.action,'AMEND');
 assert.equal(lastRequest.side,'BUY');
 assert.equal(lastRequest.target_order,17);
 assert.equal(run('state.orders[0].order_id'),19);
 assert.equal(run('state.orders[1].filled_units'),80);
 assert.equal(run('state.trades.length'),2);
 assert.equal(run('activeOrders().length'),0);
 assert.equal(run('funds()'),1215400);
 act('refresh');await receipt();
 assert.equal(run('state.orders[0].replaces'),17);
 assert.equal(run('state.orders[1].replaced_by'),19);
 assert.equal(run('state.account.shares[0]'),200);
 if(loopback)t.diagnostic('SIM practice HTTP loopback verified');
});

test('a stale receipt only allows a refresh, never an implicit resubmission or reset',async()=>{
 const routes=[],settle=()=>new Promise(resolve=>setImmediate(resolve));
 const refreshed=model.choices['123456-BUY-12835-50'];
 const {act,el,submit,run}=boot(async route=>{
  routes.push(route);
  if(route==='/api/order')return {ok:false,status:409,json:async()=>({error:'Stale'})};
  return {ok:true,json:async()=>({...(routes.length===1?model.initial:refreshed),session_id:'2'.repeat(32)})};
 });
 await settle();submit();act('confirm');await settle();
 assert.match(el('dialog').innerHTML,/Practice session changed/);
 assert.doesNotMatch(el('dialog').innerHTML,/Retry original/);
 assert.equal(run('ready'),false);
 act('refresh');await settle();
 assert.deepEqual(routes,['/api/session','/api/order','/api/session']);
 assert.equal(run('state.head'),refreshed.head);
 assert.equal(run('activeOrders().length'),1);
 assert.equal(run('ready'),true);
});

test('reopening a pending halt requires explicit retry and storage errors lock the desk',async()=>{
 const sid='a'.repeat(32),pending={head:model.initial.head,action:'HALT'};
 const requests=[],settle=()=>new Promise(resolve=>setImmediate(resolve));
 const {act,el,run}=boot(async(route,request)=>{
  requests.push({route,...request});
  return route==='/api/session'?{ok:true,json:async()=>({...model.initial,session_id:sid,retained:true,sequence:1,pending})}:
   {ok:false,status:503,json:async()=>({storage_fenced:true})};
 });
 await settle();
 assert.match(el('dialog').innerHTML,/Halt trading and cancel all/);
 assert.doesNotMatch(el('dialog').innerHTML,/Discard/);
 assert.match(el('session').innerHTML,/Unconfirmed request/);
 act('askReset');assert.match(el('dialog').innerHTML,/Retry original request/);
 assert.equal(requests.length,1);
 act('retry');await settle();
 assert.equal(requests[1].route,'/api/order');
 assert.deepEqual(JSON.parse(requests[1].body),pending);
 assert.equal(requests[1].headers['X-Practice-Session'],sid);
 assert.equal(requests[1].headers['Idempotency-Key'],'HALT/'+pending.head);
 assert.match(el('dialog').innerHTML,/Storage verification required/);
 assert.equal(run('ready'),false);
 assert.match(el('session').innerHTML,/Refresh required/);
 act('retry');act('confirm');await settle();assert.equal(requests.length,2);
});

test('the last controller slot is reserved for a reviewed halt',async()=>{
 const routes=[];
 const {act,el,submit}=boot(async route=>{
   routes.push(route);
   return {ok:true,json:async()=>({...model.choices['123456-BUY-12845-100'],session_id:'b'.repeat(32),retained:true,sequence:1022})};
 });
 await new Promise(resolve=>setImmediate(resolve));
 assert.match(el('session').innerHTML,/Halt required/);
 assert.equal(el('submit').disabled,true);assert.match(el('warn').textContent,/Session limit/);
 assert.match(el('holdings').innerHTML,/PARTIAL/);
 assert.doesNotMatch(el('holdings').innerHTML,/data-do="cancel/);
 submit();act('confirm');act('cancel:17:123456');act('cancelAll');
 assert.equal(el('dialog').open,false);
 act('halt');
 assert.match(el('dialog').innerHTML,/Halt trading\?/);
 assert.deepEqual(routes,['/api/session']);
});

test('the market data exercise freezes the last confirmed book and requires verified recovery',()=>{
 const {el,act,submit,run}=boot();
 act('qty:100');submit();act('confirm');
 const practice=run('JSON.stringify(state)');
 act('page:replay');act('step:1');
 const shown=()=>el('replay').innerHTML, trace=model.recovery;
 assert.equal(trace.live_valid,false);
 assert.equal(trace.frames.length,21);
 assert.equal(trace.gaps.length,20);
 assert.equal(run('feedSeq'),4);
 assert.match(shown(),/Update #4 · ADD ASK/);
 assert.ok(shown().includes(trace.frames[3].hash));
 assert.ok(!shown().includes(trace.frames[4].hash));
 assert.doesNotMatch(shown(),/04:00:00\.005|>CLOSE<|undefined|NaN/);
 for(let seq=1;seq<=20;seq++){
  act('feed:seek:'+seq);act('feed:drop');
  assert.equal(run('feedSeq'),seq);
  assert.match(shown(),/Feed gap/);
  assert.ok(shown().includes('Depth frozen at #'+seq));
  assert.ok(shown().includes(trace.frames[seq-1].hash));
  assert.ok(!shown().includes(trace.frames[seq].hash));
  assert.doesNotMatch(shown(),/>CLOSE</);
  const frozen=shown();
  act('feed:seek:21');act('feed:drop');act('step:0');act('step:1');
  assert.equal(shown(),frozen);
  act('feed:late');
  if(seq===20){
    assert.match(shown(),/without CLOSE/);
    assert.doesNotMatch(shown(),/Deliver late update/);
    assert.equal(shown(),frozen);
  }else{
    assert.match(shown(),/Still invalid/);
    assert.equal(run('feedFrozen()'),true);
    assert.equal(run('feedSeq'),seq);
  }
  act('feed:recover');
  assert.match(shown(),/Recovery verified/);
  assert.match(shown(),/checkpoint #10 and replayed 11 updates/);
  assert.ok(shown().includes(model.journey.exchange.feed_hash));
  assert.match(shown(),/>CLOSE</);
  assert.equal(run('feedFrozen()'),false);
  assert.equal(run('feedSeq'),21);
 }
 act('feed:seek:0');act('feed:seek:22');act('feed:seek:1.5');
 assert.equal(run('feedSeq'),21);
 act('page:trade');act('feed:seek:1');
 assert.equal(run('feedSeq'),21);
 assert.equal(run('JSON.stringify(state)'),practice);
});

test('all standalone amendments bind the previous receipt, preserve fills and release exactly one reserve',()=>{
 const {el,act,submit,run}=boot();
 assert.equal(Object.keys(model.changes).length,65);
 let changes=0,cancels=0;
 for(const [key,branches] of Object.entries(model.changes)){
  const before=model.choices[key],o=before.orders[0],i=model.market.instruments.findIndex(s=>s.id===o.instrument_id);
  assert.equal(branches.length,2);
  for(const [n,branch] of branches.entries()){
   act('reset');act('stock:'+i);act('side:'+o.side);act('price:'+o.price_ticks);act('qty:'+o.qty_units);
   submit();act('confirm');
   assert.equal(run('state.head'),before.head);
   act('amend:'+o.order_id+':'+o.instrument_id);
   assert.match(el('dialog').innerHTML,/loses queue priority/);
   act('amendOption:'+n);
   assert.doesNotMatch(el('amendPreview').innerHTML,/NaN|undefined|Insufficient/);
   const {result,ticket,cancel}=branch;
   assert.equal(ticket.head,before.head);
   assert.equal(ticket.target_order,o.order_id);
   assert.equal(ticket.side,o.side);
   act('confirmAmend');
   assert.deepEqual(JSON.parse(run('JSON.stringify(state)')),result);
   const [fresh,original]=result.orders;
   assert.deepEqual(original,{...o,status:'REPLACED',remaining:0,replaced_by:fresh.order_id});
   assert.equal(fresh.replaces,o.order_id);
   assert.equal(fresh.order_id,19);
   assert.equal(fresh.remaining+fresh.filled_units,ticket.qty_units);
   assert.equal(fresh.filled_units,n?ticket.qty_units:0);
   assert.equal(result.trades.reduce((a,t)=>a+t.qty_units,0),o.filled_units+fresh.filled_units);
   assert.equal(result.account.held_minor,o.side==='BUY'?fresh.price_ticks*fresh.remaining:0);
   assert.equal(result.account.reserved[i],o.side==='BUY'?0:fresh.remaining);
   assert.doesNotMatch(el('ticket').innerHTML,/data-do="amend:/);
   act('tab:History');assert.match(el('holdings').innerHTML,/REPLACED → #19/);
   changes++;
   if(cancel){
    act('cancel:19:'+o.instrument_id);act('confirmCancel:19:'+i);
    assert.deepEqual(JSON.parse(run('JSON.stringify(state)')),cancel);
    assert.deepEqual(cancel.trades,result.trades);
    assert.equal(cancel.account.held_minor,0);
    assert.equal(cancel.account.reserved[i],0);
    cancels++;
   }
  }
 }
 assert.equal(changes,130);assert.equal(cancels,65);
});

test('unconfirmed change can only recover its original key, target and terms',async()=>{
 const session_id='c'.repeat(32),sent=[],settle=()=>new Promise(resolve=>setImmediate(resolve));
 const key='123456-BUY-12845-100',before=model.choices[key],after=model.changes[key][1].result;
 const {act,el,run}=boot(async(route,request)=>{
  if(route==='/api/session')return {ok:true,json:async()=>({...before,session_id})};
  const ticket=JSON.parse(request.body);
  sent.push(ticket);
  const response=JSON.parse(JSON.stringify(after));
  response.orders[0].key=ticket.key;
  if(sent.length===1)response.orders[1].replaced_by=55;
  return {ok:true,json:async()=>({...response,session_id})};
 });
 await settle();
 act('amend:17:123456');el('amendPrice').value='128.50';el('amendQty').value='20';
 act('confirmAmend');await settle();
 assert.match(el('dialog').innerHTML,/Receipt unavailable/);
 assert.equal(run('state.head'),before.head);
 act('dismiss');act('amend:17:123456');act('confirmAmend');
 assert.equal(sent.length,1);
 act('retry');await settle();
 assert.equal(sent.length,2);assert.deepEqual(sent[0],sent[1]);
 assert.equal(run('state.head'),after.head);
});

test('order flow displays only confirmed prefixes and honors all 14 manual decisions',()=>{
 const {run,act,el}=boot();
 const original=run("JSON.stringify([state,price,qty,side,active,pending])");
 act('page:flow');
 assert.equal(el('session').hidden,true);
 assert.equal(el('watch').hidden,true);
 const f=()=>el('flow').innerHTML;
 const advance=()=>act('flow:next');
 assert.equal(Object.keys(model.flow.paths).length,14);
 for(const [key,path] of Object.entries(model.flow.paths)){
  const [side,entry,choice]=key.split('-');
  act('flow:reset');act('flow:side:'+side);act('flow:entry:'+entry);
  assert.match(f(),/Choose a limit/);
  act('flow:choose:CANCEL');advance();
  assert.match(f(),/Step 0 of 17/);
  assert.ok(f().includes((side==='BUY'?'Buy':'Sell')+' 100 at '+run('money('+path[1].price+')')));
  act('flow:submit');
  act('flow:side:'+(side==='BUY'?'SELL':'BUY'));act('flow:entry:CROSS');
  act('flow:submit');act('flow:choose:REPLACE');
  for(let n=1;n<path.length;n++){
   const receipt=path[n];
   if(n>1)advance();
   if(n===model.flow.checkpoint+1&&entry!=='CROSS'){
    assert.match(f(),/Choose action/);
    act('flow:play');act('flow:choose:bad');advance();
    assert.match(f(),/Step 5 of 17/);
    act('flow:choose:'+choice);
    act('flow:choose:CANCEL');
   }
   act('flow:view:'+(n%2?'quotes':'depth'));
   assert.doesNotMatch(f(),/undefined|NaN|Infinity/);
   assert.ok(f().includes('Step '+n+' of 17'));
   assert.ok(f().includes(run('money('+receipt.cashAvailable+')')));
   assert.ok(f().includes(run('money('+receipt.gross+')')));
   assert.ok(f().includes('value="'+receipt.filled+'" max="100"'));
   assert.equal((f().match(/>Yours<\/b>/g)||[]).length,path.slice(0,n+1).flatMap(r=>r.trades).filter(t=>t.own).length);
   if(receipt.open){
    assert.ok(f().includes('Shares ahead</span><b>'+receipt.ahead.toLocaleString('en-US')+'</b>'));
    assert.match(f(),/flow-mine/);
   }
   if(n<path.length-1)assert.doesNotMatch(f(),/Execution comparison|First fill step/);
   act('info');assert.ok(el('dialog').innerHTML.includes(receipt.head));act('dismiss');
  }
  advance();assert.match(f(),/Execution comparison/);
  assert.match(f(),/\+৳5\.00/);
  if(side==='BUY')assert.match(f(),/−৳6\.00/);
  assert.equal(run("JSON.stringify([state,price,qty,side,active,pending])"),original);
 }
 act('page:trade');assert.equal(el('flow').hidden,true);
 assert.equal(el('total').textContent,'৳6,422.50');
});
test('order flow playback stops for decisions, information and navigation',()=>{
 const {run,act,el}=boot();
 run('let clock=null,period=0;setInterval=(fn,ms)=>{clock=fn;period=ms;return 1};clearInterval=()=>clock=null');
 const playing=()=>run('clock!==null');
 act('flow:submit');assert.equal(playing(),false);
 act('page:flow');act('flow:entry:IMPROVE');act('flow:submit');
 assert.equal(playing(),true);act('flow:pace:4');assert.equal(run('period'),350);
 run('clock()');act('flow:play');assert.equal(playing(),false);
 act('flow:play');act('info');assert.equal(playing(),false);act('dismiss');
 act('flow:play');act('page:portfolio');assert.equal(playing(),false);
 act('page:flow');assert.match(el('flow').innerHTML,/Step 2 of 17/);
 act('flow:play');run('clock();clock();clock()');assert.equal(playing(),false);
 assert.match(el('flow').innerHTML,/50 open/);
 act('flow:choose:CANCEL');assert.equal(playing(),true);
 assert.match(el('flow').innerHTML,/18,580\.00/);
 run('for(let n=0;n<11;n++)clock()');assert.equal(playing(),false);
 assert.match(el('flow').innerHTML,/Execution comparison/);
 act('flow:reset');assert.match(el('flow').innerHTML,/Ready/);
});
