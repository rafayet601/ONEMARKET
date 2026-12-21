"use strict";

// One isolated viewer. No account state, order routes or provider endpoints.
(function () {
 const START=240, END=720, TIMEOUT=5000, MAX_QUEUE=16, MAX_RETRIES=3;
 let model,pin,offline=true,suspended=false;
 const view={mode:'offline',status:'connecting',sequence:0,second:0,date:'',selected:0,
             speed:4,interval:1,recoveries:0,restartId:0,reason:'',stocks:[],retryable:false,verifying:false};
 let socket=null, watchdog=null, retry=null, playback=null, attempts=0, missing=0;
 const valid=condition=>{if(!condition)throw new Error('Invalid SIM market evidence')};
 const fields=(item,names)=>valid(item && Object.keys(item).sort().join(' ')===names);
 const bytes=new TextEncoder();
 async function digest(value){
  const raw=await crypto.subtle.digest('SHA-256',bytes.encode(JSON.stringify(value)));
  return Array.from(new Uint8Array(raw),b=>b.toString(16).padStart(2,'0')).join('');
 }
 function show(status=view.status,reason=view.reason){
  view.status=status;
  view.reason=reason;
  renderMarkets(view);
 }
 function addBar(bars,{second,price,qty}){
  const minute=Math.floor(second/(60*view.interval))*view.interval;
  const bar=bars.at(-1);
  if(!bar||bar[0]!==minute)bars.push([minute,price,price,price,price,qty]);
  else{
   bar[2]=Math.max(bar[2],price);
   bar[3]=Math.min(bar[3],price);
   bar[4]=price;
   bar[5]+=qty;
  }
 }
 function apply(stocks,frame){
  const second=frame[0];
  stocks.forEach((s,i)=>{
   const [price,qty,side]=frame[i+1];
   if(!s.tape.length)s.open=s.high=s.low=price;
   s.last=price;
   s.high=Math.max(s.high,price);
   s.low=Math.min(s.low,price);
   s.volume+=qty;
   s.turnover+=price*qty;
   const trade={second,price,qty,side};
   s.tape.push(trade);
   addBar(s.bars,trade);
  });
 }
 function commit(stocks,sequence,second,depth){
  if(sequence===END)stocks.forEach((s,i)=>{s.bids=depth[i].bids;s.asks=depth[i].asks});
  Object.assign(view,{stocks,sequence,second});
 }
 // Publish a complete prefix only after checking every received frame.
 function restore(frames,depth){
  const stocks=pin.symbols.map(s=>({...s,tape:[],bars:[],volume:0,turnover:0,bids:[],asks:[]}));
  for(const frame of frames)apply(stocks,frame);
  commit(stocks,frames.length,frames.at(-1)[0],depth);
 }
 function advance(n,frame,depth){
  valid(n===view.sequence+1);
  apply(view.stocks,frame);
  commit(view.stocks,n,frame[0],depth);
 }
 function stopPlayback(){
  clearInterval(playback);
  playback=null;
 }
 function seek(n){
  stopPlayback();
  const tape=model.tape;
  restore(tape.frames.slice(0,n),n===END?tape.depth:null);
  show(n===END?'complete':'paused','');
 }
 function stepForward(){
  const n=view.sequence+1;
  advance(n,model.tape.frames[n-1],model.tape.depth);
  if(n===END)stopPlayback();
  show(n===END?'complete':view.status,'');
 }
 function play(){
  stopPlayback();
  show('playing','');
  playback=setInterval(stepForward,Math.round(1000/view.speed));
 }
 function gap(){
  stopPlayback();
  // Deliberately skip one update. The same sequence check guards socket ticks.
  missing=view.sequence+2;
  try{advance(missing,model.tape.frames[missing-1],null)}
  catch{
   show('stale','Update '+(missing-1)+' was skipped. Recover to verify the missing trades.');
  }
 }
 function disconnect(){
  view.verifying=false;
  clearTimeout(watchdog);
  clearTimeout(retry);
  watchdog=retry=null;
  const old=socket;
  socket=null;
  if(old)old.close();
 }
 function suspend(){
  disconnect();
  suspended=true;
  show(view.sequence?'stale':'connecting','Replay suspended while this page is hidden.');
 }
 function resume(){
  if(suspended&&!document.hidden)connect();
 }
 function failed(reason){
  if(document.hidden){suspend();return}
  disconnect();
  let next=' Select Recover to retry.';
  if(offline)next=' Select Recover to reconnect in memory or restart the replay.';
  else if(attempts<MAX_RETRIES){
   const delay=500*2**attempts;
   attempts++;
   next=' Reconnect '+attempts+' of '+MAX_RETRIES+' in '+delay+' ms.';
   const id=setTimeout(()=>{if(retry===id)connect()},delay);
   retry=id;
  }
  show(view.sequence?'stale':'unavailable',reason+next);
 }
 async function verifyMessage(message,first,expected,current){
  valid(message.head===pin.head);
  const n=message.sequence;
  valid(Number.isInteger(n)&&n>0&&n<=END);
  if(first){
   fields(message,'date depth frames head kind label schema sequence symbols');
   valid(message.kind==='snapshot'&&n===expected&&message.schema===pin.schema&&
         message.label===pin.label&&message.date===pin.date&&
         JSON.stringify(message.symbols)===JSON.stringify(pin.symbols));
   valid(Array.isArray(message.frames)&&message.frames.length===n);
   const hashes=await Promise.all(message.frames.map(digest));
   if(!current())return;
   valid(hashes.every((h,i)=>h===pin.frames[i]));
  }else{
   fields(message,'depth frame head kind sequence');
   valid(message.kind==='tick');
   const hash=await digest(message.frame);
   if(!current())return;
   valid(hash===pin.frames[n-1]);
  }
  valid(n===END?await digest(message.depth)===pin.depth:message.depth===null);
 }
 // Mirror the producer's snapshot and tick shapes. Deliver JSON through
 // the same ordered receiver as the listener, without opening a socket.
 function replayReconnect(ws,after){
  const {date,frames,depth,head,label,schema,symbols}=model.tape;
  const send=message=>ws.onmessage({data:JSON.stringify(message)});
  send({date,depth:null,frames:frames.slice(0,after),head,kind:'snapshot',label,schema,sequence:after,symbols});
  for(const n of [after,after+1]){
   send({depth:n===END?depth:null,frame:frames[n-1],head,kind:'tick',sequence:n});
  }
 }
 function connect(){
  if(!view.retryable)return;
  if(document.hidden){suspend();return}
  suspended=false;
  disconnect();
  const after=view.sequence, expected=Math.max(after,START);
  const progress=offline?'Offline SIM. ':attempts?'Reconnect '+attempts+' of '+MAX_RETRIES+'. ':'';
  view.verifying=true;
  show(after?'stale':'connecting',progress+'Verifying snapshot '+expected+'…');
  let ws;
  try{ws=offline?{close(){}}:new WebSocket(model.endpoint+(after?'?after='+after:''))}
  catch{failed('The local replay server is unavailable.');return}
  socket=ws;
  // Timers can run late while the event loop is busy. Check the deadline
  // independently before accepting work and again after verification.
  let deadline;
  const expired=()=>failed('No verified update for 5 seconds.');
  function current(){
   if(ws!==socket)return false;
   if(document.hidden){suspend();return false}
   if(performance.now()>=deadline){expired();return false}
   return true;
  }
  function arm(received){
   clearTimeout(watchdog);
   deadline=received+TIMEOUT;
   const id=setTimeout(()=>{
    if(ws===socket&&watchdog===id)expired();
   },Math.ceil(deadline-performance.now()));
   watchdog=id;
  }
  arm(performance.now());
  // Process asynchronous digests in delivery order. A late callback from an
  // abandoned socket must never resume or overwrite a recovered session.
  let pending=0, first=true, queue=Promise.resolve();
  ws.onmessage=event=>{
   const received=performance.now();
   if(!current())return;
   if(++pending>MAX_QUEUE||typeof event.data!=='string'||event.data.length>100000){
    failed('The stream exceeded the receive limit.');return;
   }
   queue=queue.then(async()=>{
    if(!current())return;
    const message=JSON.parse(event.data);
    valid(JSON.stringify(message)===event.data);
    await verifyMessage(message,first,expected,current);
    if(!current())return;
    const n=message.sequence;
    let reason='';
    if(first){
     restore(message.frames,message.depth);
     first=false;
     // The exercise keeps its controls frozen until the first new tick.
     if(offline){arm(received);return}
     view.verifying=false;
     if(after)view.recoveries++;
     if(n<END)reason='Snapshot '+n+' verified. Waiting for update '+(n+1)+'.';
    }else{
     if(n===view.sequence)return; // Verified repeat, no volume or watchdog credit.
     advance(n,message.frame,message.depth);
     attempts=0;
     if(offline){
      disconnect();
      view.retryable=false;
      view.recoveries++;
      show(n===END?'complete':'paused',
           'Offline SIM. Verified snapshot '+after+', ignored duplicate '+after+' and accepted update '+n+'.');
      return;
     }
    }
    if(n===END)disconnect();
    else arm(received);
    show(n===END?'complete':'playing',reason);
   }).catch(()=>{if(ws===socket)failed('Unexpected sequence or invalid market data.')})
     .finally(()=>{pending--});
   return queue;
  };
  ws.onerror=()=>{if(ws===socket)failed('The connection failed.')};
  // A clean close can follow the final tick before its digest is ready.
  ws.onclose=()=>queue.then(()=>{if(ws===socket)failed('The stream ended early.')});
  if(offline){replayReconnect(ws,after);return queue}
 }
 function action(code){
  const [name,arg]=code.split(':'), n=Number(arg);
  const ready=view.status==='playing'||view.status==='paused';
  if(name==='recover'&&['stale','unavailable'].includes(view.status)){
   if(view.retryable){
    // A frozen picture stays stale while its replacement is being checked.
    // Repeated recovery clicks must leave that in-flight snapshot alone.
    if(!document.hidden&&socket===null&&!view.verifying){attempts=0;return connect()}
   }
   else if(missing){view.recoveries++;seek(missing);missing=0}
   return;
  }
  if(!view.sequence)return;
  if(name==='select'&&Number.isInteger(n)&&n>=0&&n<view.stocks.length){
   view.selected=n;show();return;
  }
  if(name==='interval'&&[1,5,15].includes(n)){
   view.interval=n;
   for(const s of view.stocks){
    s.bars=[];
    for(const trade of s.tape)addBar(s.bars,trade);
   }
   show();return;
  }
  if(name==='restart'&&(offline||view.status==='complete')){
   view.restartId++;
   view.recoveries=attempts=missing=0;
   if(offline){
    disconnect();
    view.retryable=suspended=false;
    seek(START);
   }
   else{Object.assign(view,{sequence:0,second:0,stocks:[]});connect()}
   return;
  }
  if(!offline)return;
  // Only a verified offline prefix can be rewound. Rebuild it from scratch
  // so chart totals, prints and closing depth all move back together.
  if(code==='previous'&&view.sequence>START&&['paused','complete'].includes(view.status)){
   seek(view.sequence-1);return;
  }
  if(!ready)return;
  if(code==='next'&&view.status==='paused'&&view.sequence<END){
   stepForward();return;
  }
  if(name==='speed'&&[1,4,16].includes(n)){
   view.speed=n;
   if(playback!==null)play();else show();
  }else if(name==='pause'){stopPlayback();show('paused','')}
  else if(name==='play')play();
  else if(name==='gap'&&view.sequence<=END-2)gap();
  else if(name==='disconnect'&&view.sequence<END){
   stopPlayback();
   view.retryable=true;
   failed('Simulated disconnect at update '+view.sequence+'.');
  }
  else if(name==='finish')seek(END);
 }
 document.addEventListener('click',e=>{
  const el=e.target.closest('button[data-market]');
  if(el&&!el.disabled&&!el.hidden)return action(el.dataset.market);
 });
 document.addEventListener('visibilitychange',()=>{
  if(!document.hidden)resume();
  else if(offline&&playback!==null)action('pause');
  else if(socket||retry!==null)suspend();
 });
 window.addEventListener('pagehide',()=>{
  stopPlayback();
  if(socket||retry!==null)suspend();
 });
 window.addEventListener('pageshow',e=>{
  if(!e.persisted||view.status==='complete')return;
  if(offline&&view.status==='playing')show('paused','');
  resume();
 });
 async function start(){
  model=JSON.parse(document.getElementById('markets-data').textContent);
  pin=model.pin;
  offline=model.mode==='offline';
  valid(offline||model.mode==='socket');
  valid(pin.schema==='onemarket.sim.markets.v1'&&pin.label==='SYNTHETIC_REFERENCE'&&
        /^[a-f0-9]{64}$/.test(pin.head)&&pin.date==='2026-12-12'&&
        Array.isArray(pin.symbols)&&pin.symbols.length===5);
  view.mode=model.mode;
  view.date=pin.date;
  show();
  if(offline){
   valid(await digest(model.tape)===model.digest&&model.tape.frames.length===END);
   for(const key of ['head','schema','label','date','symbols']){
    valid(JSON.stringify(pin[key])===JSON.stringify(model.tape[key]));
   }
   // Pin the exercise to the already verified recording, independently
   // of the messages constructed when the reader requests a reconnect.
   pin.frames=await Promise.all(model.tape.frames.map(digest));
   pin.depth=await digest(model.tape.depth);
   seek(START);
  }else{
   const hex=h=>typeof h==='string'&&/^[a-f0-9]{64}$/.test(h);
   valid(Array.isArray(pin.frames)&&pin.frames.length===END&&pin.frames.every(hex)&&hex(pin.depth)&&
         location.protocol==='http:'&&
         location.hostname==='127.0.0.1'&&model.endpoint==='ws://'+location.host+'/stream');
   view.retryable=true;
   connect();
  }
 }
 return start().catch(()=>{
  view.retryable=false;
  disconnect();
  show('unavailable','Could not verify the SIM recording. Reopen a freshly built page.');
 });
})();
