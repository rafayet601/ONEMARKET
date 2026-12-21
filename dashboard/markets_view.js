"use strict";

// The controller owns playback and snapshot validation. Keep buttons mounted
// across updates so that receiving a tick never takes away keyboard focus.
const marketsUI=(()=>{
 const el=id=>document.getElementById(id);
 const number=new Intl.NumberFormat('en-US');
 const fmt=n=>number.format(n);
 const pad=n=>String(n).padStart(2,'0');
 const amount=n=>fmt(Math.trunc(n/100))+'.'+pad(n%100);
 const minute=m=>pad(Math.floor(m/60))+':'+pad(m%60);
 const clock=s=>minute(Math.floor(s/60))+':'+pad(s%60);
 const tone=n=>n>0?'up':n<0?'down':'flat';
 const text=(id,value)=>{
  const node=el(id);
  if(node.textContent!==value)node.textContent=value;
 };
 const pressed=(id,on)=>el(id).setAttribute('aria-pressed',String(on));
 const empty=message=>`<div class="empty">${message}</div>`;
 const marks=[
  '<path d="M3 24 13 6h5L8 24zm10 0 7-13 9 13h-6l-3-5-3 5z"/>',
  '<circle cx="16" cy="16" r="5"/><ellipse cx="16" cy="16" rx="14" ry="6" fill="none" stroke="white" stroke-width="2.4" transform="rotate(-38 16 16)"/>',
  '<path d="M5 17 18 4h10L15 17zm1 10 8-8h11l-8 8z"/>',
  '<path d="M2 7h7l7 12L23 7h7L19 26h-6zm11 0h6l-3 6z"/>',
  '<path d="m3 6 7 0 6 7 6-7h7L20 16l9 10h-7l-6-7-6 7H3l9-10z"/>'
 ];
 const mark=i=>`<span class="mark mark-${i}" aria-hidden="true"><svg viewBox="0 0 32 32" fill="white">${marks[i]}</svg></span>`;
 function change(s,full=false){
  const d=s.last-s.previous,sign=d>0?'+':d<0?'−':'';
  const pct=sign+amount(Math.round(Math.abs(d)*10000/s.previous))+'%';
  return full?`${sign}${amount(Math.abs(d))} (${pct})`:pct;
 }
 function controls(v){
  const {mode,status,reason,sequence,recoveries}=v;
  const offline=mode==='offline',playing=status==='playing',running=playing||status==='paused';
  const stale=status==='stale',unavailable=status==='unavailable';
  const recover=stale||!offline&&unavailable&&v.retryable!==false;
  const loaded=v.stocks.length>0;
  el('markets').dataset.status=status;
  text('marketMode',offline?'Offline SIM · 60-minute starting snapshot':'WebSocket · Historical SIM');
  text('marketDate',v.date);
  text('marketMobileDate',v.date);
  text('marketClock',loaded?clock(v.second):'--:--:--');
  const waiting=!offline&&playing&&reason;
  el('marketStatus').dataset.waiting=waiting?'true':'false';
  text('marketStatus',waiting?'Waiting':status[0].toUpperCase()+status.slice(1));
  text('marketSequence',sequence+' / 720');
  text('marketRecoveries',recoveries?`Recoveries ${fmt(recoveries)}`:'');
  el('marketProgress').value=sequence;
  const warning=stale?'Frozen at the last accepted update. ':'';
  text('marketReason',(warning+(reason||'')).trim());
  el('marketReason').hidden=!warning&&!reason;
  const restart=el('marketRestart'),play=el('marketPlay'),gap=el('marketGap');
  const prev=el('marketPrevious'),next=el('marketNext'),recoverButton=el('marketRecover');
  const focused=document.activeElement;
  restart.hidden=!offline&&status!=='complete';
  restart.disabled=!loaded||unavailable;
  prev.hidden=next.hidden=!offline;
  prev.disabled=!offline||sequence<=240||!['paused','complete'].includes(status);
  next.disabled=!offline||sequence>=720||status!=='paused';
  play.hidden=el('marketFinish').hidden=el('marketSpeed').hidden=!offline;
  play.disabled=el('marketFinish').disabled=!running;
  const verb=playing?'pause':'play';
  if(play.dataset.market!==verb||!play.firstElementChild){
   play.dataset.market=verb;
   play.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${playing?'M8 5v14M16 5v14':'M7 4v16l13-8z'}"/></svg>${playing?'Pause':'Play'}`;
  }
  const drill=el('marketDisconnect');
  gap.hidden=drill.hidden=!offline||recover;
  gap.disabled=!running||sequence>718;
  drill.disabled=!running||sequence>=720;
  recoverButton.hidden=!recover;
  recoverButton.setAttribute('aria-disabled',v.verifying?'true':'false');
  text('marketRecover',v.verifying?'Verifying…':'Recover');
  for(const n of [1,4,16]){
   el('speed'+n).disabled=!running;
   pressed('speed'+n,n===v.speed);
  }
  for(const n of [1,5,15]){
   el('interval'+n).disabled=!loaded;
   pressed('interval'+n,n===v.interval);
  }
  // Don't leave keyboard focus on a disappearing or newly disabled control.
  const statusNode=el('marketStatus');
  if((focused?.dataset?.market&&(focused.disabled||focused.hidden))||
     (focused===statusNode&&(recover||loaded))){
   const target=recover?recoverButton:focused===prev&&!next.disabled?next:
     focused===next&&!prev.disabled?prev:status==='complete'?restart:
     offline?play:loaded?el('watch'+v.selected):statusNode;
   if(!target.disabled&&!target.hidden)target.focus({preventScroll:true});
  }
 }
 function spark(s){
  const prices=s.bars.map(b=>b[4]);
  if(prices.length<2)return '';
  const lo=Math.min(...prices),hi=Math.max(...prices);
  const points=prices.map((p,i)=>`${(100*i/(prices.length-1)).toFixed(1)},${hi===lo?18:(34-32*(p-lo)/(hi-lo)).toFixed(1)}`);
  return `<svg class="spark ${tone(s.last-s.previous)}" aria-hidden="true" viewBox="-1 0 102 36" preserveAspectRatio="none">
    <polyline points="${points.join(' ')}" vector-effect="non-scaling-stroke"/></svg>`;
 }
 function overview({stocks,selected}){
  const n=stocks.length;
  el('marketWatch').hidden=!n;
  const counts=[0,0,0];
  let volume=0,turnover=0;
  stocks.forEach((s,i)=>{
   const delta=s.last-s.previous;
   counts[1-Math.sign(delta)]++;
   volume+=s.volume;turnover+=s.turnover;
   const id='watch'+i;
   pressed(id,selected===i);
   // Issuer names are text, never markup or SVG identifiers.
   el(id).innerHTML=`<span class="ticker">${mark(i)}<b></b></span>${spark(s)}
      <span class="watch-values">${amount(s.last)}<span class="${tone(delta)}">${change(s)}</span></span>`;
   el(id).querySelector('b').textContent=s.symbol;
  });
  text('marketUniverse',n?n+' instruments':'');
  text('marketVolume',n?fmt(volume):'—');
  text('marketTurnover',n?amount(turnover):'—');
  el('marketBreadth').innerHTML=n?`<div class="breadth-bar" aria-hidden="true">${counts.map(c=>`<i style="flex:${c}"></i>`).join('')}</div>
    <div class="breadth-labels"><span class="up">${counts[0]} up</span><span>${counts[1]} flat</span><span class="down">${counts[2]} down</span></div>`:'—';
 }
 function quote(s,index){
  text('marketSymbol',s?s.symbol:'Markets');
  text('marketIssuer',s?s.name:'');
  text('marketLast',s?amount(s.last):'—');
  text('marketChange',s?change(s,true):'');
  el('marketMark').innerHTML=s?mark(index):'';
  el('marketChange').className=s?tone(s.last-s.previous):'';
  const stats=[['Previous',s?.previous],['Open',s?.open],['High',s?.high],['Low',s?.low],['Volume',s?.volume]];
  el('marketStats').innerHTML=stats.map(([label,value])=>
   `<div><dt>${label}</dt><dd>${!s?'—':label==='Volume'?fmt(value):amount(value)}</dd></div>`).join('');
 }
 function tables(s,sequence){
  text('marketTapeSymbol',s?.symbol||'');
  text('marketDepthSymbol',s?.symbol||'');
  const prints=s?.tape.slice(-12).reverse();
  el('marketTape').innerHTML=prints?.length?`<table aria-label="Latest trades, newest first">
    <thead><tr><th>Time</th><th>Price</th><th>Shares</th><th title="Incoming side">Side</th></tr></thead>
    <tbody>${prints.map(t=>`<tr><td>${clock(t.second)}</td><td>${amount(t.price)}</td><td>${fmt(t.qty)}</td>
     <td><b class="${t.side==='BUY'?'up':'down'}">${t.side==='BUY'?'Buy':'Sell'}</b></td></tr>`).join('')}</tbody></table>`:empty('No trades received');
  const depth=el('marketDepth');
  if(sequence!==720||!s?.bids.length||!s.asks.length){
   depth.innerHTML=empty('Bid and ask levels are recorded only at the final update.');
   return;
  }
  const max=Math.max(...s.bids.concat(s.asks).map(level=>level[1]));
  depth.innerHTML=`<table aria-label="Final depth, best prices first">
    <thead><tr><th>Shares</th><th>Bid</th><th>Ask</th><th>Shares</th></tr></thead>
    <tbody>${s.bids.map(([bid,bq],i)=>{
     const [ask,aq]=s.asks[i];
     return `<tr><td style="--size:${100*bq/max}%">${fmt(bq)}</td><td class="up">${amount(bid)}</td>
      <td class="down">${amount(ask)}</td><td style="--size:${100*aq/max}%">${fmt(aq)}</td></tr>`;
    }).join('')}</tbody></table>`;
 }

 // Inspection is independent of the accepted replay position. Keep the chart
 // mounted for focus and update just the readout and cursor during mouse moves.
 const box=el('marketChart'),follow=el('marketFollow');
 const earlier=el('marketEarlier'),later=el('marketLater');
 let chartState,observer,axes,pinned=null,preview=null,mouseX=null;
 const inspected=()=>pinned??preview??chartState.s.bars.length-1;
 function readout(){
  if(!axes)return;
  const {s,sequence,interval}=chartState;
  const i=inspected(),bar=s.bars[i],time=minute(bar[0]);
  const partial=i===s.bars.length-1&&sequence%(4*interval)!==0;
  const phase=partial?'Partial':'Closed',mode=pinned!==null?'Pinned':preview!==null?'Preview':'Latest';
  const fields=['Open','High','Low','Close','Volume'];
  const values=bar.slice(1).map((v,j)=>j===4?fmt(v):amount(v));
  el('marketOhlc').innerHTML=`<span class="bar-stamp"><b>${time}</b><em class="${partial?'forming':'closed'}">${phase}</em></span>`+
    fields.map((name,j)=>`<span title="${name}">${name[0]} <b>${values[j]}</b></span>`).join('');
  text('marketCandleMode',mode);
  follow.disabled=pinned===null;
  earlier.disabled=(pinned??s.bars.length-1)===0;
  later.disabled=pinned===null||pinned===s.bars.length-1;
  box.dataset.cursor=mode.toLowerCase();
  box.setAttribute('aria-valuenow',String(i+1));
  box.setAttribute('aria-valuetext',`${mode} · ${time} · ${phase} · `+
    fields.map((name,j)=>name+' '+values[j]).join(', ')+' shares');
  const cursor=el('marketCursor');
  cursor.setAttribute('visibility',mode==='Latest'?'hidden':'visible');
  if(mode==='Latest')return;
  const {x,y,left,right,top,floor}=axes,px=x(i),py=y(bar[4]);
  // Place the historical price inside the plot, away from the selected bar
  // and the session's last-price tag on the right axis.
  const tag=px<(left+right)/2?right-59:left;
  const tick=Math.max(25,Math.min(right-25,px));
  cursor.innerHTML=`<path d="M${px} ${top}V${floor}M${left} ${py}H${right}"/>
   <circle cx="${px}" cy="${py}" r="3.5"/>
   <rect x="${tag}" y="${py-10}" width="58" height="20" rx="4"/>
   <text x="${tag+29}" y="${py+4}">${values[3]}</text>
   <rect x="${tick-25}" y="${floor+5}" width="50" height="22" rx="4"/>
   <text x="${tick}" y="${floor+20}">${time}</text>`;
 }
 function point(clientX){
  const bounds=box.getBoundingClientRect();
  if(!axes||!bounds.width||!Number.isFinite(clientX))return null;
  const x=(clientX-bounds.left)*axes.width/bounds.width;
  if(x<axes.left||x>axes.right)return null;
  return Math.min(chartState.s.bars.length-1,Math.floor((x-axes.left)/axes.pitch));
 }
 function pin(index){
  mouseX=preview=null;
  pinned=index;
  readout();
 }
 box.addEventListener('pointermove',e=>{
  if(pinned!==null||e.pointerType!=='mouse')return;
  mouseX=e.clientX;
  const i=point(mouseX);
  if(i!==preview){preview=i;readout()}
 });
 box.addEventListener('pointerleave',()=>{
  mouseX=null;
  if(preview!==null){preview=null;readout()}
 });
 box.addEventListener('click',e=>{
  const i=point(e.clientX);
  if(i!==null&&e.button===0){
   pin(i);
   box.focus({preventScroll:true});
  }
 });
 box.addEventListener('keydown',e=>{
  if(!axes||e.altKey||e.metaKey||e.ctrlKey)return;
  const delta={ArrowLeft:-1,ArrowRight:1,ArrowDown:-1,ArrowUp:1,PageDown:-10,PageUp:10}[e.key];
  if(typeof delta==='number'){
   pin(Math.max(0,Math.min(chartState.s.bars.length-1,inspected()+delta)));
  }else if(e.key==='Home')pin(0);
  else if(e.key==='Escape'||e.key==='End')pin(null);
  else return;
  e.preventDefault();
 });
 follow.addEventListener('click',()=>{
  pin(null);
  box.focus({preventScroll:true});
 });
 for(const [button,delta] of [[earlier,-1],[later,1]]){
  button.addEventListener('click',()=>{
   if(!axes||button.disabled)return;
   pin((pinned??chartState.s.bars.length-1)+delta);
   if(button.disabled)box.focus({preventScroll:true});
  });
 }

 // Recompute the axis spacing in CSS pixels when the chart panel resizes.
 // Narrow displays retain every aggregate and use fewer tick labels.
 function drawChart(){
  const {s,interval,status}=chartState;
  if(!s?.bars.length){
   axes=null;
   follow.disabled=true;
   text('marketCandleMode','');
   el('marketOhlc').innerHTML='';
   for(const name of ['role','tabindex','aria-label','aria-valuemin','aria-valuemax','aria-valuenow','aria-valuetext']){
    box.removeAttribute(name);
   }
   el('marketCandleNav').hidden=el('marketChartHelp').hidden=true;
   box.innerHTML=empty(status==='unavailable'?'Snapshot unavailable':'Waiting for a SIM snapshot');
   return;
  }
  const bars=s.bars,n=bars.length;
  el('marketCandleNav').hidden=el('marketChartHelp').hidden=false;
  box.setAttribute('role','slider');
  box.setAttribute('tabindex','0');
  box.setAttribute('aria-label',`${s.symbol} ${interval}-minute candles, BDT and shares`);
  box.setAttribute('aria-valuemin','1');
  box.setAttribute('aria-valuemax',String(n));
  const width=box.clientWidth||740,height=box.clientHeight||360;
  const left=8,right=width-62,top=15,bottom=Math.round(height*.70);
  const floor=height-29,volTop=bottom+22;
  const min=Math.min(...bars.map(b=>b[3])),max=Math.max(...bars.map(b=>b[2]));
  const step=Math.max(5,5*Math.ceil((max-min)/25));
  const low=Math.floor(min/step)*step,high=Math.ceil(max/step)*step;
  const domainLow=Math.min(low,min-5),domainHigh=Math.max(high,max+5);
  const volume=Math.max(...bars.map(b=>b[5]));
  const pitch=(right-left)/n,body=Math.max(.8,Math.min(19,pitch*.69));
  const x=i=>left+(i+.5)*pitch,y=p=>top+(domainHigh-p)*(bottom-top)/(domainHigh-domainLow);
  const last=bars.at(-1)[4],marker=y(last);
  axes={width,x,y,left,right,top,floor,pitch};
  // The time scale changes as the tape grows. Only an explicit pin should
  // stay on a particular candle while the pointer is stationary.
  if(mouseX!==null)preview=point(mouseX);
  let svg=`<svg aria-hidden="true" width="100%" height="100%" viewBox="0 0 ${width} ${height}">
    <g class="grid">`;
  for(let p=low;p<=high;p+=step){
   const py=y(p);
   svg+=`<path d="M${left} ${py}H${right}"/>`;
   if(Math.abs(marker-py)>21)svg+=`<text x="${width-8}" y="${py+4}" text-anchor="end">${amount(p)}</text>`;
  }
  const jump=Math.max(1,Math.ceil(n*67/(right-left)));
  for(let i=0;i<n;i+=jump){
   const px=x(i);
   svg+=`<path d="M${px} ${top}V${floor}"/><text x="${Math.max(25,px)}" y="${height-8}" text-anchor="middle">${minute(bars[i][0])}</text>`;
  }
  svg+=`<path d="M${left} ${volTop-9}H${right}M${left} ${floor}H${right}"/>
   <text x="${width-8}" y="${volTop+10}" text-anchor="end">${fmt(volume)}</text>
   <text x="${width-8}" y="${floor}" text-anchor="end">Vol</text></g>`;
  bars.forEach(([,o,h,l,c,v],i)=>{
   const px=x(i),ox=px-body/2,oy=y(o),cy=y(c),vh=v*(floor-volTop)/volume;
   svg+=`<g class="candle ${tone(c-o)}">
    <path d="M${px} ${y(h)}V${y(l)}" stroke="currentColor"/>
    <rect x="${ox}" y="${Math.min(oy,cy)}" width="${body}" height="${Math.max(1,Math.abs(oy-cy))}"/>
    <rect class="volume-bar" x="${ox}" y="${floor-vh}" width="${body}" height="${vh}"/></g>`;
  });
  box.innerHTML=svg+`<g class="marker ${tone(last-s.previous)}">
   <path d="M${left} ${marker}H${right}" stroke="currentColor" stroke-dasharray="3 4"/>
   <rect x="${right+1}" y="${marker-10}" width="58" height="20" rx="4"/>
   <text x="${right+30}" y="${marker+4}" text-anchor="middle">${amount(last)}</text></g>
   <g id="marketCursor" visibility="hidden"></g></svg>`;
  readout();
 }
 return view=>{
  const s=view.stocks[view.selected];
  overview(view);
  controls(view);
  quote(s,view.selected);
  tables(s,view.sequence);
  const {sequence,interval,status,restartId}=view;
  if(!s||chartState?.s?.symbol!==s.symbol||chartState.interval!==interval||
       sequence<chartState.sequence||restartId!==chartState.restartId){
   mouseX=pinned=preview=null;
  }
  chartState={s,interval,status,sequence,restartId};
  drawChart();
  if(!observer&&typeof ResizeObserver!=='undefined'){
   observer=new ResizeObserver(drawChart);
   observer.observe(el('marketChart'));
  }
 };
})();

function renderMarkets(view){
 marketsUI(view);
}
