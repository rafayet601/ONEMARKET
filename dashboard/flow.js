"use strict";
// The local account and its API are intentionally unreachable from this player.
// Only the simulator's committed prefix is visible until the selected run ends.
const flowDesk=(()=>{
 const size=100, names={JOIN:'Join',IMPROVE:'Improve',CROSS:'Cross'};
 let side='BUY', entry='JOIN', decision=null, index=0, speed=1, timer=null, view='depth';
 const sign=()=>side==='BUY'?1:-1;
 const path=(at=entry,choice=decision||'KEEP')=>data.flow.paths[[side,at,choice].join('-')];
 const current=()=>path()[index];
 const ended=()=>index===path().length-1;
 const waiting=()=>index===data.flow.checkpoint&&current().open>0&&!decision;
 const nextable=()=>index>0&&!ended()&&!waiting();
 function pause(){
  if(timer!==null)clearInterval(timer);
  timer=null;
 }
 function next(){
  if(!nextable())return;
  index++;
  if(!nextable())pause();
  render();
 }
 function play(){
  pause();
  if(nextable())timer=setInterval(next,1400/speed);
 }
 function act(action,value){
  switch(action){
   case 'side':if(!index&&['BUY','SELL'].includes(value))side=value;break;
   case 'entry':if(!index&&Object.hasOwn(names,value))entry=value;break;
   case 'view':if(['depth','quotes'].includes(value))view=value;break;
   case 'submit':if(!index){index=1;play()}break;
   case 'choose':
    if(waiting()&&['KEEP','CANCEL','REPLACE'].includes(value)){
     decision=value;index++;play();
    }
    break;
   case 'play':if(timer!==null)pause();else play();break;
   case 'next':pause();next();return;
   case 'pace':
    if(['1','2','4'].includes(value)){speed=Number(value);if(timer!==null)play()}
    break;
   case 'reset':pause();index=0;decision=null;break;
   default:return;
  }
  render();
 }
 function info(){
  pause();render();
  dialog('Order flow',`<p>Choose a 100-share NEXA limit. Competing orders trade against the same book. At the pause, keep your place, pull any unfilled shares or change the limit to take available liquidity.</p>
  <p>The steps follow a fixed sequence of synthetic orders. Playback speed changes only how quickly you see each step. The simulator has already run every choice. This account is separate from Portfolio.</p>
  <p>Price advantage compares only executed shares with the arrival midpoint. It excludes fees, taxes and settlement.</p>
  <small>Current receipt · SHA-256</small><div class="hash">${current().head}</div>`+button('dismiss','Got it','primary'));
 }
 function sweep(f,remaining){
  for(const [price,qty] of side==='BUY'?f.asks:f.bids){
   remaining-=qty;
   if(remaining<=0)return price;
  }
  throw Error('Insufficient visible liquidity');
 }
 function advantage(f){return sign()*(f.filled*data.flow.mid-f.gross)}
 function quality(f){
  const delta=advantage(f);
  const prefix=delta<0?'−':delta>0?'+':'';
  return f.filled?`<span class="${delta?direction(delta):''}">${prefix}${money(Math.abs(delta))}</span>`:'—';
 }
 function depthChart(f){
  const left=f.bids,right=f.asks;
  const max=Math.max(...[left,right].map(levels=>total(levels.map(d=>d[1]))));
  const low=left.at(-1)[0],high=right.at(-1)[0];
  const x=p=>12+496*(p-low)/(high-low);
  const y=qty=>188-162*qty/max;
  let art='';
  const scale=Math.ceil(max/4000)*1000;
  for(let qty=scale;qty<max;qty+=scale){
   art+=`<path d="M12 ${y(qty)}H508" class="flow-rule"/><text x="260" y="${y(qty)-5}">${fmt(qty)}</text>`;
  }
  for(const [levels,color,anchor] of [[left,'up','start'],[right,'down','end']]){
   let cumulative=0,curve=`M${x(levels[0][0])} 188`;
   for(const [price,qty] of levels){
    cumulative+=qty;curve+=`H${x(price)}V${y(cumulative)}`;
   }
   art+=`<path fill="url(#shade-${color})" d="${curve}V188Z"/>
    <path fill="none" stroke="var(--${color})" stroke-width="2.4" d="${curve}"/>
    <text style="text-anchor:${anchor}" x="${x(levels.at(-1)[0])}" y="209">${amount(levels.at(-1)[0])}</text>`;
  }
  if(f.open){
   const px=x(f.price);
   art+=`<path d="M${px} 22V188" stroke="var(--line)" stroke-dasharray="4 3"/>
    <circle cx="${px}" cy="188" r="4" fill="var(--line)"/><text class="your-level" x="${px}" y="14">Your limit</text>`;
  }
  return art+`<text x="260" y="209">Price · BDT</text>`;
 }
 function quoteChart(frames){
  const prices=frames.flatMap(f=>[f.bids[0][0],f.asks[0][0],...f.trades.map(t=>t.price)]);
  const low=Math.min(...prices)-tick,high=Math.max(...prices)+tick;
  const x=i=>64+i*425/(path().length-1),y=p=>186-162*(p-low)/(high-low);
  let art='';
  for(let p=low;p<=high;p+=tick){
   art+=`<text x="30" y="${y(p)+4}">${amount(p)}</text><path class="flow-rule" d="M61 ${y(p)}H503"/>`;
  }
  for(const [key,color] of [['bids','up'],['asks','down']]){
   const steps=frames.map((f,i)=>`${i?'H':'M'}${x(i)}${i?'V':' '}${y(f[key][0][0])}`).join('');
   const lastY=y(frames.at(-1)[key][0][0]);
   art+=`<path d="${steps}" fill="none" stroke="var(--${color})" stroke-width="2.5"/>
    <circle cx="${x(index)}" cy="${lastY}" r="3.5" fill="var(--${color})"/>`;
  }
  for(const [i,f] of frames.entries()){
   if(i%3===0)art+=`<text x="${x(i)}" y="209">${i}</text>`;
   for(const t of f.trades){
    art+=`<circle cx="${x(i)}" cy="${y(t.price)}" r="${t.own?5:3}" fill="${t.own?'var(--line)':'var(--text)'}" stroke="var(--field)" stroke-width="1.5"><title>Step ${i} · ${t.own?'Yours · ':''}${t.qty} at ${money(t.price)}</title></circle>`;
   }
  }
  return art;
 }
 function chart(frames,f){
  const depth=view==='depth';
  return `<div class="sectionhead"><div class="switch">
   ${toggle('flow:view:depth','Depth',depth)}${toggle('flow:view:quotes','Quotes',!depth)}</div>
   <small>${depth?'Cumulative shares':'Prices by step'}</small></div>
   <div class="flow-legend"><span class="up">Bid ${amount(f.bids[0][0])}</span><span class="down">Ask ${amount(f.asks[0][0])}</span>
   <span>Spread ${amount(f.asks[0][0]-f.bids[0][0])}</span></div>
   <svg class="flow-chart" viewBox="0 0 520 220" role="img" aria-label="${depth?'Cumulative bid and ask depth in shares':'Best bid and ask over time, with your executions marked in blue'}">
    <defs>${['up','down'].map(c=>`<linearGradient id="shade-${c}" x2="0" y2="1">
     <stop stop-color="var(--${c})" stop-opacity=".52"/><stop offset="1" stop-color="var(--${c})" stop-opacity=".08"/>
    </linearGradient>`).join('')}</defs>
    ${depth?depthChart(f):quoteChart(frames)}
   </svg>`;
 }
 function ladder(f,last){
  const max=Math.max(...[...f.bids,...f.asks].map(d=>d[1]));
  function levels(list,color){
   let sum=0;
   const rows=list.map(([price,qty])=>{
    sum+=qty;
    const mine=f.open&&price===f.price;
    return `<div class="depthrow${mine?' flow-mine':''}" style="--bar:${qty*100/max}%;--fill:var(--bg-${color})"><span class="${color}">${amount(price)}${mine?' <b>YOU</b>':''}</span><span>${fmt(qty)}</span><span>${fmt(sum)}</span></div>`;
   });
   return (color==='down'?rows.reverse():rows).join('');
  }
  return `<article class="panel flow-ladder"><div class="sectionhead"><h2>Order book</h2><small>Shares</small></div>
   <div class="depthrow caption"><span>Price</span><span>Size</span><span>Total</span></div>
   ${levels(f.asks,'down')}
   <div class="flow-last flex"><b>${money(last?last.price:data.flow.mid)}</b><small>${last?'Last trade':'Arrival mid'}</small></div>
   ${levels(f.bids,'up')}</article>`;
 }
 function controls(){
  const playing=timer!==null;
  const state=!index?'Ready':ended()?'Complete':waiting()?'Choose action':playing?'Playing':'Paused';
  return `<article class="panel flow-controls">
   <div class="row flow-security">${mark(0)}<div><h2>${data.flow.symbol} · Order flow</h2><small>Separate SIM account</small></div></div>
   <div class="flow-progress"><div class="flex"><strong role="status">${state}</strong><small>Step ${index} of ${path().length-1}</small></div>
    <progress max="${path().length-1}" value="${index}" aria-label="Order flow progress"></progress></div>
   <div class="row flow-buttons">
    <div class="switch">${[1,2,4].map(n=>toggle('flow:pace:'+n,n+'×',speed===n,'Playback speed '+n+' times')).join('')}</div>
    <button class="icon" data-do="flow:play" aria-label="${playing?'Pause':'Play'}" ${nextable()?'':'disabled'}>${icon(playing?'pause':'play')}</button>
    <button class="icon" data-do="flow:next" aria-label="Next step" title="Next step" ${nextable()?'':'disabled'}>${icon('arrow')}</button>
    ${button('flow:reset',icon('reset'),'icon','Restart order flow')}
   </div></article>`;
 }
 function ticket(f){
  const buy=side==='BUY',same=buy?f.bids:f.asks;
  const limits={JOIN:same[0][0],IMPROVE:data.flow.mid,CROSS:sweep(f,size)};
  const notes={JOIN:fmt(same[0][1])+' ahead',IMPROVE:'First in queue',CROSS:'Take liquidity'};
  const levels=Object.entries(limits).map(([id,p])=>toggle('flow:entry:'+id,
    `<span>${names[id]}<small>${notes[id]}</small></span><b>${money(p)}</b>`,entry===id,'','flow-limit')).join('');
  return `<div class="sectionhead"><h2>Limit order</h2><small>100 shares</small></div>
   <div class="flow-body"><div class="side">
    ${toggle('flow:side:BUY','Buy',buy,'',buy?'buy':'')}${toggle('flow:side:SELL','Sell',!buy,'',buy?'':'sell')}</div>
    <div class="flow-levels">${levels}</div>
    <div>${line('Arrival midpoint',money(data.flow.mid))}${line(buy?'Maximum cost':'Min. if fully filled',money(size*limits[entry]))}</div>
    <p class="note">Watch competing orders arrive. If shares are still open at step ${data.flow.checkpoint}, playback pauses for your decision.</p>
    ${button('flow:submit',(buy?'Buy':'Sell')+' 100 at '+money(limits[entry])+' '+icon('arrow',16),'primary'+(buy?'':' sell'))}
   </div>`;
 }
 function receipt(f){
  const buy=side==='BUY',changing=waiting(),changed=decision==='REPLACE';
  const status=f.open?(f.filled?'Partial fill':'Working'):f.filled===size?'Filled':'Canceled';
  const queue=path()[1].ahead;
  let actions;
  if(changing){
   actions=`<div class="flow-decision"><h3>What about the remaining ${f.open}?</h3>
   ${button('flow:choose:KEEP','Keep queue position','primary')}
   ${button('flow:choose:REPLACE','Replace at '+money(sweep(f,f.open)),'secondary')}
   ${button('flow:choose:CANCEL','Cancel '+f.open+' shares','secondary down')}</div>`;
  }else{
   const msg=ended()?'Compare your fills with other limits below.':
    !f.open?'Your order is closed. Continue to compare outcomes.':
    f.ahead?'Earlier orders at this price have priority.':'Your order is first at this price.';
   actions=`<p class="note">${msg}</p>`+(ended()?button('flow:reset','Try another limit '+icon('reset',16),'primary'):'');
  }
  return `<div class="sectionhead"><h2>${buy?'Buy':'Sell'} · ${names[entry]}</h2>
   <strong class="${status==='Filled'?'up':''}">${status}</strong></div>
   <div class="flow-body"><div>
    ${line('Order '+(changed?'#'+path()[1].order+' → ':'')+'#'+f.order,money(f.price))}
    <div class="flow-fill flex"><strong>${f.filled} <small>/ 100 filled</small></strong><small>${f.open} open</small></div>
    <progress value="${f.filled}" max="${size}" aria-label="Shares executed"></progress>
   </div>
   ${f.open?`<div class="flow-queue"><div class="flex"><span>Shares ahead</span><b>${fmt(f.ahead)}</b></div>
   <div class="flow-track" aria-hidden="true"><span style="width:${100*f.ahead/(queue+size)}%"></span><b style="width:${100*f.open/(queue+size)}%"></b></div>
   <small>At your price · blue is yours</small></div>`:''}
   <div>${line('Executed value',money(f.gross))}${line('Advantage vs mid',quality(f))}
   ${line(buy?'Cash held':'Shares held',buy?money(f.open*f.price):fmt(f.open))}</div>
   ${actions}</div>`;
 }
 function tape(prints){
  return `<div class="flow-tape"><div class="sectionhead"><h2>Trade tape</h2><small>${fmt(total(prints.map(t=>t.qty)))} shares</small></div>
   ${prints.length?table(['Step','Taker','Price','Size','Fill'],prints.slice().reverse().map(t=>[
     t.i,`<span class="${t.side==='BUY'?'up':'down'}">${t.side}</span>`,amount(t.price),fmt(t.qty),
     t.own?'<b class="your-level">Yours</b>':'—'])):'<p class="note">Choose a limit to start the tape. Your fills will be marked in blue.</p>'}</div>`;
 }
 function comparison(){
  const rows=[];
  for(const [key,label] of Object.entries(names)){
   for(const action of key==='CROSS'?['KEEP']:['KEEP','REPLACE','CANCEL']){
    const frames=path(key,action),last=frames.at(-1),selected=entry===key&&(decision||'KEEP')===action;
    const first=frames.findIndex(f=>f.filled>0);
    const full=frames.findIndex(f=>f.filled===size);
    rows.push([label+(selected?' <b class="your-level">· Yours</b>':''),money(frames[1].price),
     key==='CROSS'?'—':{KEEP:'Keep',REPLACE:'Replace',CANCEL:'Cancel'}[action],
     first<0?'—':first,full<0?'—':full,last.filled,money(last.gross),quality(last)]);
   }
  }
  return `<article class="panel below flow-comparison"><div class="sectionhead"><h2>Execution comparison</h2><small>${side} · 100</small></div>
   ${table(['Entry','Initial limit','Decision','First fill step','Full fill step','Filled','Gross','Advantage'],rows)}
   <p class="note">Each choice faced the same incoming orders. Positive advantage means you bought below or sold above the ${money(data.flow.mid)} arrival midpoint on average. Only filled shares count. Fees and taxes are excluded.</p></article>`;
 }
 function render(){
  const frames=path().slice(0,index+1),f=frames.at(-1);
  const prints=frames.flatMap((frame,i)=>frame.trades.map(t=>({...t,i})));
  const focus=document.activeElement;
  const previous=$('flow').contains?.(focus)&&focus.dataset.do;
  $('flow').innerHTML=controls()+`<div class="flow-grid">
   <article class="panel flow-market">${chart(frames,f)}${tape(prints)}</article>
   ${ladder(f,prints.at(-1))}
   <article class="panel flow-ticket">${index?receipt(f):ticket(f)}
    <div class="flow-balance">${line('Buying power',money(f.cashAvailable))}${line('Shares available',fmt(f.sharesAvailable))}</div>
   </article></div>`+(ended()?comparison():'');
  if(previous){
   const buttons=Array.from($('flow').querySelectorAll('button:not(:disabled)'));
   const target=buttons.find(b=>b.dataset.do===previous)||buttons.find(b=>b.classList.contains('primary'))||buttons.find(b=>b.dataset.do==='flow:play');
   target?.focus({preventScroll:true});
  }
 }
 return {render,info,pause,act};
})();
