"use strict";
// Drive the shipped client against the Python producer's wire messages.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const crypto=require('node:crypto').webcrypto;
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const root=path.resolve(__dirname,'..');
const read=name=>fs.readFileSync(path.join(root,name),'utf8');
const script=read('dashboard/markets_controller.js');
const html=read('build/dashboard/Markets.html');
const dataset=page=>JSON.parse(page.split('id="markets-data" type="application/json">')[1].split('</script>')[0]);
const recording=dataset(html);
const reference=JSON.parse(read('build/dashboard/OneMarket.html').split('id="dataset">')[1].split('</script>')[0]).market;
const wire=JSON.parse(execFileSync('python3',['-B','-c',String.raw`
import json
from pathlib import Path
from dashboard import markets_page as page, market_stream as stream
tape=json.loads(Path('build/dashboard/Markets.html').read_text().split('id="markets-data" type="application/json">')[1].split('</script>')[0])['tape']
result=dict(page=page.render_socket(8766,tape).decode(),snapshots=[stream.snapshot(tape,i) for i in (240,241,719)],
            ticks=[stream.tick(tape,i) for i in range(241,721)])
print(json.dumps(result,sort_keys=True,separators=(',',':')))
`],{cwd:root,env:{...process.env,ONEMARKET_ENV:'SIM'},encoding:'utf8'}));
const socketPage=dataset(wire.page);
const [opening,resumed]=wire.snapshots;

async function boot(model=recording,{hidden=false,messages}={}){
 const timers=new Map(),sockets=[],events={};
 let view,serial=0,now=0;
 const elapse=ms=>{now+=ms}; // Advance independently of timer delivery.
 const subtle={digest:(...args)=>crypto.subtle.digest(...args)};
 const timer=(fn,ms)=>{timers.set(++serial,{fn,ms});return serial};
 const clear=id=>timers.delete(id);
 const document={hidden,getElementById:()=>({textContent:typeof model==='string'?model:JSON.stringify(model)}),addEventListener:(n,fn)=>events[n]=fn};
 class Channel{
  constructor(url){this.url=url;sockets.push(this)}
  close(){this.closed=true}
  receive(value){return this.onmessage({data:typeof value==='string'?value:JSON.stringify(value)})}
 }
 const json=Object.create(JSON);
 if(messages)json.parse=raw=>{messages.push(raw);return JSON.parse(raw)};
 await vm.runInNewContext(script,{document,JSON:json,window:{addEventListener:(n,fn)=>events[n]=fn},
   crypto:{subtle},performance:{now:()=>now},TextEncoder,WebSocket:Channel,
   location:{hostname:'127.0.0.1',host:'127.0.0.1:8766',protocol:'http:'},
   setInterval:timer,clearInterval:clear,setTimeout:timer,clearTimeout:clear,renderMarkets:v=>{view=v}});
 function fire(ms,repeat=false){
  const entry=Array.from(timers).find(([id,t])=>t.ms===ms);
  assert.ok(entry,'missing '+ms+'ms timer');
  if(!repeat)timers.delete(entry[0]);
  elapse(ms);
  entry[1].fn();
 }
 const visibility=hidden=>{document.hidden=hidden;events.visibilitychange()};
 return {view,sockets,fire,document,events,timers,elapse,subtle,visibility,
         act:market=>events.click({target:{closest:()=>({dataset:{market}})}})};
}
// Hold a real WebCrypto result until the test releases it. Skip one digest
// when targeting the order book that follows the last tick.
function deferDigest(subtle,skip=0){
 const digest=subtle.digest;
 let entered,release;
 const started=new Promise(resolve=>entered=resolve);
 const gate=new Promise(resolve=>release=resolve);
 subtle.digest=async(...args)=>{
  if(skip>0){skip--;return digest(...args)}
  subtle.digest=digest;
  const hash=await digest(...args);
  entered();await gate;
  return hash;
 };
 return {started,release};
}
function reconciled(view){
 assert.equal(view.status,'complete');
 assert.equal(view.sequence,720);
 for(const [i,item] of view.stocks.entries()){
  const s=reference.instruments[i];
  for(const key of ['symbol','last','low','high','open','volume','previous','bars','asks','bids']){
   assert.deepEqual(structuredClone(item[key]),s[key],s.symbol+' '+key);
  }
  assert.equal(item.turnover,s.tape.reduce((v,t)=>v+t.price*t.qty,0));
  assert.equal(item.tape.length,720);
 }
}
test('developer examples match the displayed watchlist and candles through recovery',async()=>{
 const explorer=read('build/dashboard/Developer.html');
 const samples=JSON.parse(explorer.split('id="api-data" type="application/json">')[1].split('</script>')[0]);
 const {view,act,fire}=await boot();
 const compare=sequence=>{
  assert.equal(view.sequence,sequence);
  for(const symbols of ['NEXA,ORBT','FLUX,VELA,AXIS']){
   const snapshot=samples['/v1/quotes?symbols='+symbols+'&at='+sequence];
   for(const q of snapshot.quotes){
    const s=view.stocks.find(item=>item.symbol===q.symbol);
    assert.deepEqual([q.last_minor,q.previous_minor,q.turnover_minor,q.volume],[s.last,s.previous,s.turnover,s.volume]);
    const bars=samples['/v1/candles?symbol='+q.symbol+'&interval=1m&at='+sequence].candles;
    assert.deepEqual(bars.map(c=>[Number(c.start.slice(11,13))*60+Number(c.start.slice(14,16)),
       c.open_minor,c.high_minor,c.low_minor,c.close_minor,c.volume]),structuredClone(s.bars));
   }
  }
 };
 compare(240);
 act('play');
 for(let i=0;i<15;i++)fire(250,true);
 act('gap');assert.equal(view.status,'stale');compare(255);
 act('recover');compare(257);
 const cursor=samples['/v1/quotes?symbols=NEXA,ORBT&at=255'].cursor;
 const page=samples['/v1/updates?symbols=NEXA,ORBT&cursor='+cursor+'&limit=2'];
 assert.deepEqual(page.updates.map(u=>u.sequence),[256,257]);
 for(const u of page.updates)for(const trade of u.trades){
  const t=view.stocks.find(s=>s.symbol===trade.symbol).tape[u.sequence-1];
  assert.deepEqual([trade.price_minor,trade.quantity,trade.side],[t.price,t.qty,t.side]);
 }
 act('finish');compare(720);
});
test('offline replay protects the last good market, recovers once, and reconciles all five lanes',async()=>{
 assert.ok(html.includes(script)&&wire.page.includes(script));
 assert.match(html,/connect-src 'none'/);
 const {view,act,fire,events,document,timers}=await boot();
 assert.equal(view.status,'paused');assert.equal(view.sequence,240);
 assert.equal(view.stocks[0].bars.length,60);
 assert.equal(view.stocks[1].bids.length,0);
 act('select:3');act('interval:5');
 assert.equal(view.selected,3);assert.equal(view.stocks[3].bars.length,12);
 act('play');fire(250,true);act('speed:16');fire(63,true);
 document.hidden=true;events.visibilitychange();
 assert.equal(view.sequence,242);assert.equal(view.status,'paused');
 const before=JSON.stringify(view.stocks);
 act('gap');act('play');act('finish');
 assert.equal(view.status,'stale');assert.equal(timers.size,0);
 assert.equal(before,JSON.stringify(view.stocks));
 act('recover');act('recover');assert.equal(view.sequence,244);assert.equal(view.recoveries,1);
 act('interval:15');assert.equal(view.stocks[0].bars.length,5);
 act('interval:1');act('finish');reconciled(view);
 act('restart');assert.equal(view.sequence,240);assert.equal(view.stocks[0].bids.length,0);
 assert.equal(view.recoveries,0);
});
test('offline steps reproduce the replayed prefix, preserve interval and stop at the opening snapshot',async()=>{
 const {view,act,timers}=await boot();
 const timed=await boot();
 assert.equal(view.restartId,0);
 act('restart');assert.equal(view.restartId,1);
 for(const control of ['select:2','interval:15','speed:16']){act(control);timed.act(control)}
 const start=structuredClone(view);
 act('previous');assert.deepEqual(structuredClone(view),start);
 timed.act('play');
 for(let i=241;i<=255;i++){
  act('next');timed.fire(63,true);
  assert.equal(view.sequence,i);assert.equal(view.status,'paused');
  assert.equal(view.second,timed.view.second);assert.equal(timers.size,0);
 }
 assert.deepEqual(structuredClone(view.stocks),structuredClone(timed.view.stocks));
 assert.equal(view.stocks[2].bars.length,5);
 act('play');
 for(const code of ['previous','next']){act(code);assert.equal(view.sequence,255)}
 assert.equal(timers.size,1);
 act('gap');assert.equal(view.status,'stale');assert.match(view.reason,/256/);
 const frozen=structuredClone(view);
 for(const code of ['previous','next']){act(code);assert.deepEqual(structuredClone(view),frozen)}
 act('recover');assert.equal(view.sequence,257);assert.equal(view.recoveries,1);
 for(let i=256;i>=240;i--){act('previous');assert.equal(view.sequence,i)}
 assert.deepEqual(structuredClone(view),{...start,recoveries:1});
 act('restart');assert.deepEqual(structuredClone(view),{...start,restartId:2});
});
test('rewinding completion removes final depth and replaying the closing tick restores it exactly',async()=>{
 const {view,act,timers}=await boot();
 act('finish');reconciled(view);
 act('next');reconciled(view);
 act('previous');
 assert.equal(view.status,'paused');assert.equal(view.sequence,719);
 for(const [i,s] of view.stocks.entries()){
  const ledger=reference.instruments[i];
  const removed=ledger.tape.at(-1);
  assert.equal(s.bids.length+s.asks.length,0);
  assert.equal(s.volume,ledger.volume-removed.qty);
  assert.equal(s.last,ledger.tape.at(-2).price);
  assert.equal(s.bars.at(-1)[5],ledger.bars.at(-1)[5]-removed.qty);
  const expected=ledger.tape.slice(0,719).map(({minute,second,price,qty,side})=>
   ({second:minute*60+second,price,qty,side}));
  assert.deepEqual(structuredClone(s.tape),expected);
 }
 act('gap');assert.equal(view.status,'paused');
 act('next');reconciled(view);
 act('previous');act('previous');act('gap');
 assert.equal(view.sequence,718);assert.equal(view.status,'stale');
 act('recover');reconciled(view);assert.equal(timers.size,0);
});
test('offline disconnect freezes playback and accepts exactly one new verified update without a socket',async()=>{
 const messages=[];
 const {act,view,sockets,timers,fire}=await boot(recording,{messages});
 const uninterrupted=await boot();
 for(const code of ['interval:5','select:3','speed:16']){
  act(code);uninterrupted.act(code);
 }
 act('play');fire(63,true);uninterrupted.act('next');
 const prefix=structuredClone(view.stocks);
 act('disconnect');
 assert.equal(view.status,'stale');assert.match(view.reason,/Simulated disconnect/);
 assert.equal(view.sequence,241);assert.equal(timers.size,0);
 for(const code of ['disconnect','gap','play','next','previous','finish'])act(code);
 assert.deepEqual(structuredClone(view.stocks),prefix);
 messages.length=0; // Ignore loading the page model.
 const result=act('recover');
 assert.equal(view.verifying,true);assert.equal(view.status,'stale');
 act('recover');act('disconnect');act('play');
 await result;
 // The same bytes as the Python producer, including key order and closing depth.
 const encoded=items=>items.map(item=>JSON.stringify(item));
 assert.deepEqual(messages,encoded([resumed,wire.ticks[0],wire.ticks[1]]));
 uninterrupted.act('next');
 assert.deepEqual(structuredClone(view.stocks),structuredClone(uninterrupted.view.stocks));
 assert.equal(view.mode,'offline');assert.equal(view.status,'paused');
 assert.equal(view.selected,3);assert.equal(view.interval,5);assert.equal(view.speed,16);
 assert.equal(view.sequence,242);assert.equal(view.recoveries,1);
 assert.match(view.reason,/duplicate 241/);assert.equal(view.verifying,false);
 act('previous');act('gap');act('recover');
 assert.equal(view.sequence,243);assert.equal(view.recoveries,2);
 act('interval:1');act('finish');act('previous');act('disconnect');
 await act('recover');reconciled(view);
 assert.equal(view.recoveries,3);
 assert.deepEqual(messages.slice(3),encoded([wire.snapshots[2],wire.ticks.at(-2),wire.ticks.at(-1)]));
 act('disconnect');reconciled(view);
 assert.equal(sockets.length,0);assert.equal(timers.size,0);
});
test('offline restart abandons stale, suspended and pending recovery without publishing late callbacks',async()=>{
 for(const stage of ['stale','snapshot','duplicate','advance','depth','suspended']){
  const {view,act,sockets,timers,subtle,visibility}=await boot();
  const initial=structuredClone(view);
  act('finish');act('previous');act('disconnect');
  if(stage==='stale')act('restart');
  else{
   const hold=deferDigest(subtle,({duplicate:719,advance:720,depth:721})[stage]);
   const pending=act('recover');
   await hold.started;
   assert.equal(view.status,'stale');assert.equal(view.sequence,719);
   assert.equal(view.verifying,true);assert.equal(view.recoveries,0);
   if(stage==='suspended')visibility(true);
   act('restart');visibility(false);
   hold.release();await pending;
  }
  assert.deepEqual(structuredClone(view),{...initial,restartId:1},stage);
  assert.equal(sockets.length,0);assert.equal(timers.size,0);
 }
});
test('offline digest failure and timeout freeze the same prefix until a manual retry',async()=>{
 for(const stage of ['snapshot','duplicate','advance','deadline']){
  const {view,act,sockets,timers,subtle,elapse}=await boot();
  const initial=structuredClone(view.stocks);
  const digest=subtle.digest;
  let calls=0;
  subtle.digest=(algorithm,bytes)=>{
   calls++;
   if(calls===({snapshot:1,duplicate:241,advance:242})[stage])return digest(algorithm,new Uint8Array(1));
   if(stage==='deadline'&&calls===242)elapse(5000);
   return digest(algorithm,bytes);
  };
  act('disconnect');await act('recover');
  assert.equal(view.status,'stale');assert.equal(view.sequence,240);
  assert.equal(view.verifying,false);assert.equal(view.recoveries,0);
  assert.match(view.reason,stage==='deadline'?/No verified update/:/invalid market data/);
  assert.deepEqual(structuredClone(view.stocks),initial);
  assert.equal(timers.size,0);assert.equal(sockets.length,0);
  await act('recover');
  assert.equal(view.status,'paused');assert.equal(view.sequence,241);assert.equal(view.recoveries,1);
  assert.equal(timers.size,0);assert.equal(sockets.length,0);
 }
});
test('tampering, source substitution and remote endpoint substitution fail closed',async()=>{
 const changed=structuredClone(recording);changed.tape.frames.at(-1)[3][1]+=10;
 for(const m of [changed,null,'{',{}, {...socketPage,pin:null},{...socketPage,mode:'production'},
   {...socketPage,pin:{...socketPage.pin,frames:[]}}, {...socketPage,endpoint:'ws://example.invalid/stream'},
   {...recording,pin:{...recording.pin,label:'LIVE'}}]){
  const {view,sockets,events,act}=await boot(m);
  act('recover');events.pageshow({persisted:true});
  act('previous');act('next');act('restart');assert.equal(view.restartId,0);
  assert.equal(view.retryable,false);
  assert.equal(view.status,'unavailable');assert.equal(view.stocks.length+sockets.length,0);
 }
});
test('all 480 incremental messages match the independent closing ledger, including an immediate close',async()=>{
 const {view,sockets,timers,act,visibility}=await boot(socketPage);
 const [s]=sockets;
 assert.equal(s.url,'ws://127.0.0.1:8766/stream');
 await s.receive(opening);
 act('disconnect');assert.equal(view.status,'playing');assert.ok(!s.closed);
 for(const t of wire.ticks.slice(0,-1)){
  await s.receive(t);
  assert.equal(view.sequence,t.sequence);
  assert.equal(view.status,'playing');assert.equal(view.stocks[0].asks.length,0);
 }
 const done=s.receive(wire.ticks.at(-1));
 await s.onclose();await done;
 reconciled(view);assert.ok(s.closed);assert.equal(timers.size,0);
 visibility(true);visibility(false);
 assert.equal(sockets.length,1);assert.equal(view.status,'complete');
 act('previous');act('next');reconciled(view);
 act('restart');assert.equal(view.restartId,1);assert.equal(view.sequence,0);
 assert.equal(view.status,'connecting');assert.equal(view.stocks.length,0);
 assert.equal(sockets.length,2);assert.equal(sockets[1].url,s.url);
});
test('suspended timers cannot admit a late snapshot or let queued work cross the deadline',async()=>{
 const {view,sockets,elapse,fire,timers}=await boot(socketPage);
 const oldAlarm=[...timers.values()][0];
 elapse(5000);
 await sockets[0].receive(opening);
 assert.equal(view.status,'unavailable');assert.equal(view.sequence,0);assert.ok(sockets[0].closed);
 fire(500);
 const active=sockets[1];
 await active.receive(opening);
 oldAlarm.fn();
 assert.equal(view.status,'playing');assert.ok(!active.closed);
 elapse(4999);
 await active.receive(wire.ticks[0]);
 assert.equal(view.sequence,241);
 const prefix=structuredClone(view.stocks);
 elapse(4999);
 const queued=active.receive(wire.ticks[1]);
 elapse(1);
 await queued;
 assert.equal(view.status,'stale');assert.equal(view.sequence,241);
 assert.deepEqual(structuredClone(view.stocks),prefix);
 assert.match(view.reason,/No verified update/);
});
test('a late snapshot, tick or closing depth digest never publishes after expiry',async()=>{
 for(const stage of ['snapshot','tick','depth']){
  const {view,sockets,subtle,elapse}=await boot(socketPage);
  const [s]=sockets;
  if(stage!=='snapshot')await s.receive(opening);
  if(stage==='depth')for(const t of wire.ticks.slice(0,-1))await s.receive(t);
  const before=structuredClone(view);
  const hold=deferDigest(subtle,stage==='depth'?1:0);
  const result=s.receive(stage==='snapshot'?opening:stage==='tick'?wire.ticks[0]:wire.ticks.at(-1));
  await hold.started;
  elapse(5001);hold.release();await result;
  assert.ok(s.closed);assert.match(view.reason,/No verified update/);
  assert.equal(view.status,before.sequence?'stale':'unavailable');
  assert.equal(view.sequence,before.sequence);
  assert.deepEqual(structuredClone(view.stocks),before.stocks);
 }
});
test('verification consumes the next interval and a duplicate never extends it',async()=>{
 const {view,sockets,subtle,elapse,timers}=await boot(socketPage);
 const [s]=sockets;
 await s.receive(opening);elapse(1000);
 const hold=deferDigest(subtle);
 const pending=s.receive(wire.ticks[0]);
 await hold.started;elapse(3999);hold.release();await pending;
 assert.equal(view.sequence,241);
 assert.deepEqual([...timers.values()].map(t=>t.ms),[1001]);
 elapse(1000);await s.receive(wire.ticks[0]);
 assert.equal(view.status,'playing');
 elapse(1);await s.receive(wire.ticks[1]);
 assert.equal(view.status,'stale');assert.equal(view.sequence,241);
});
test('hidden pages release capacity and reverify once, ignoring a previous in-flight digest',async()=>{
 const {view,sockets,subtle,timers,visibility,events,act}=await boot(socketPage,{hidden:true});
 assert.equal(sockets.length,0);assert.equal(timers.size,0);
 visibility(false);events.pageshow({persisted:true});
 assert.equal(sockets.length,1);
 const [s]=sockets;
 await s.receive(opening);await s.receive(wire.ticks[0]);
 act('interval:5');act('select:2');
 const prefix=structuredClone(view.stocks);
 const hold=deferDigest(subtle);
 const pending=s.receive(wire.ticks[1]);
 await hold.started;
 visibility(true);events.pagehide();act('recover');events.pageshow({persisted:true});
 assert.equal(view.status,'stale');assert.ok(s.closed);
 assert.equal(timers.size,0);assert.equal(sockets.length,1);
 visibility(false);visibility(false);events.pageshow({persisted:true});
 assert.equal(sockets.length,2);assert.match(sockets[1].url,/after=241$/);
 assert.equal(view.status,'stale');assert.equal(view.verifying,true);
 await sockets[1].receive(resumed);
 hold.release();await pending;
 assert.equal(view.sequence,241);assert.equal(view.recoveries,1);
 assert.equal(view.selected,2);assert.equal(view.interval,5);
 assert.deepEqual(structuredClone(view.stocks),prefix);
 await sockets[1].receive(wire.ticks[1]);assert.equal(view.sequence,242);
});
test('page restoration preserves automatic retry limits and ignores abandoned retry callbacks',async()=>{
 const {view,sockets,events,visibility,timers,fire,act}=await boot(socketPage);
 await sockets[0].receive(opening);
 sockets[0].onerror();
 const abandoned=[...timers.values()][0];
 events.pagehide();assert.equal(timers.size,0);
 events.pageshow({persisted:true});abandoned.fn();
 assert.equal(sockets.length,2);assert.match(view.reason,/Reconnect 1 of 3/);
 sockets[1].onerror();fire(1000);
 sockets[2].onerror();fire(2000);
 sockets[3].onerror();
 visibility(true);events.pagehide();visibility(false);events.pageshow({persisted:true});
 assert.equal(sockets.length,4);assert.equal(timers.size,0);assert.match(view.reason,/Select Recover/);
 act('recover');assert.equal(sockets.length,5);
});
test('dropped tick, exact duplicate, stale reply and reconnect at a pinned sequence',async()=>{
 const {view,sockets,act,fire,timers}=await boot(socketPage);
 const [s]=sockets;
 await s.receive(opening);await s.receive(wire.ticks[0]);
 const last=JSON.stringify(view.stocks);
 const deadline=[...timers.keys()];
 await s.receive(wire.ticks[0]);assert.deepEqual([...timers.keys()],deadline);
 await s.receive(wire.ticks[2]);assert.equal(view.status,'stale');
 assert.ok(s.closed);assert.equal(last,JSON.stringify(view.stocks));
 fire(500);const retry=sockets.at(-1);
 assert.match(retry.url,/after=241$/);
 await retry.receive(opening);assert.ok(retry.closed);
 assert.equal(view.sequence,241);assert.equal(view.recoveries,0);
 act('recover');const next=sockets.at(-1);
 await s.receive(wire.ticks[1]);assert.equal(last,JSON.stringify(view.stocks));
 await next.receive(resumed);assert.equal(view.status,'playing');assert.equal(view.recoveries,1);
 assert.equal(last,JSON.stringify(view.stocks));
 await next.receive(wire.ticks[1]);assert.equal(view.sequence,242);
});
test('silence, backlog and transport failure stop progress and bound automatic retries',async()=>{
 const {view,fire,sockets,timers,act}=await boot(socketPage);
 const [s]=sockets;
 await s.receive(opening);fire(5000);
 assert.equal(view.status,'stale');assert.ok(s.closed);
 fire(500);sockets.at(-1).onerror();
 fire(1000);await sockets.at(-1).onclose();
 fire(2000);const overloaded=sockets.at(-1);
 const pending=[overloaded.receive(opening)];
 for(const t of wire.ticks.slice(0,16))pending.push(overloaded.receive(t));
 await Promise.all(pending);
 assert.ok(overloaded.closed);assert.equal(view.status,'stale');
 assert.equal(view.sequence,240);assert.equal(timers.size,0);
 act('recover');await sockets.at(-1).receive(opening);assert.equal(view.status,'playing');
});
test('manual recovery before the opening snapshot cancels the queued retry and ignores the old socket',async()=>{
 const {view,sockets,act,timers}=await boot(socketPage);
 const [old]=sockets;
 await old.onclose();
 assert.equal(view.status,'unavailable');assert.match(view.reason,/Reconnect 1 of 3 in 500 ms/);
 assert.deepEqual([...timers.values()].map(t=>t.ms),[500]);
 act('recover');act('recover');
 assert.equal(sockets.length,2);assert.equal(view.sequence,0);
 assert.equal(view.status,'connecting');assert.match(view.reason,/^Verifying snapshot 240/);
 assert.deepEqual([...timers.values()].map(t=>t.ms),[5000]);
 await old.receive(opening);assert.equal(view.stocks.length,0);
 await sockets[1].receive(opening);
 assert.equal(view.sequence,240);assert.equal(view.recoveries,0);
 assert.match(view.reason,/Waiting for update 241/);
});
test('recovery clicks cannot replace a pending snapshot or its deadline on a frozen view',async()=>{
 for(const automatic of [false,true]){
  const {view,sockets,act,fire,timers}=await boot(socketPage);
  await sockets[0].receive(opening);
  fire(5000);
  assert.equal(view.verifying,false);
  if(automatic)fire(500);else act('recover');
  const pending=sockets[1],deadline=[...timers.keys()];
  assert.equal(view.status,'stale');assert.equal(view.verifying,true);
  const result=pending.receive(opening);
  act('recover');act('recover');
  assert.equal(sockets.length,2);assert.ok(!pending.closed);
  assert.deepEqual([...timers.keys()],deadline);
  await result;
  assert.equal(view.verifying,false);assert.equal(view.recoveries,1);
  assert.match(view.reason,/Waiting for update 241/);
  await pending.receive(wire.ticks[0]);
  assert.equal(view.sequence,241);assert.equal(view.reason,'');
 }
});
test('identical snapshots and duplicate ticks cannot reset the reconnect budget or claim forward progress',async()=>{
 const {view,sockets,act,fire,timers}=await boot(socketPage);
 const [s]=sockets;
 await s.receive(opening);assert.match(view.reason,/Snapshot 240 verified.*Waiting for update 241/);
 await s.receive(wire.ticks[0]);assert.equal(view.reason,'');
 const saved=structuredClone(view.stocks);
 for(let i=1;i<=3;i++){
  fire(5000);
  const delay=500*2**(i-1);
  const progress='Reconnect '+i+' of 3';
  assert.equal(view.status,'stale');assert.ok(view.reason.includes(progress+' in '+delay+' ms.'));
  fire(delay);
  const retry=sockets.at(-1);
  assert.ok(view.reason.includes(progress+'. Verifying snapshot 241'));
  await retry.receive(resumed);
  const waiting=view.reason;
  assert.match(waiting,/Snapshot 241 verified.*Waiting for update 242/);
  assert.equal(view.recoveries,i);
  const deadline=[...timers.keys()];
  await retry.receive(wire.ticks[0]);
  assert.equal(view.reason,waiting);assert.deepEqual([...timers.keys()],deadline);
  for(const code of ['next','previous','restart']){
   act(code);assert.equal(view.sequence,241);assert.equal(view.restartId,0);
  }
  assert.deepEqual(structuredClone(view.stocks),saved);
 }
 fire(5000);assert.match(view.reason,/Select Recover/);assert.equal(timers.size,0);
 assert.equal(sockets.length,4);
 act('recover');await sockets.at(-1).receive(resumed);
 sockets.at(-1).onerror();fire(500);await sockets.at(-1).receive(resumed);
 await sockets.at(-1).receive(wire.ticks[1]);
 assert.equal(view.sequence,242);assert.equal(view.reason,'');
 fire(5000);assert.match(view.reason,/Reconnect 1 of 3 in 500 ms/);
});
test('invalid identities, stale or altered data, unexpected depth and ambiguous JSON never publish',async()=>{
 const changed=structuredClone(opening);changed.frames[0][1][0]+=5;
 const changedTick=structuredClone(wire.ticks[0]);changedTick.frame[2][1]+=10;
 for(const bad of [changed,{...opening,label:'LIVE'},{...opening,depth:recording.tape.depth},wire.ticks[0],
    '{"kind":"tick",'+JSON.stringify(opening).slice(1),'null','{','a'.repeat(100001)]){
  const {view,sockets}=await boot(socketPage);
  await sockets[0].receive(bad);
  assert.equal(view.status,'unavailable');assert.equal(view.sequence,0);
 }
 for(const bad of [changedTick,{...wire.ticks[0],head:'f'.repeat(64)},
   {...wire.ticks[0],depth:recording.tape.depth},{...wire.ticks[0],extra:1},resumed]){
  const {view,sockets}=await boot(socketPage);
  await sockets[0].receive(opening);
  await sockets[0].receive(bad);
  assert.equal(view.status,'stale');assert.equal(view.sequence,240);
 }
});
