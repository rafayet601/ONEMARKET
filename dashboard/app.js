"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($('dataset').textContent);
const stocks = data.market.instruments, journey = data.journey, offline = data.standalone;
const {tick,lot,min_price_ticks:minPrice,max_price_ticks:maxPrice,max_qty_units:maxQty}=data.market.limits;
let state = data.initial, active = 0, page = "trade", side = "BUY", qty = 50, price = stocks[0].asks[0][0];
let tab = "Positions", interval = 2, plotType = "candles", ma = false, bookView = "depth", step = 0;
let pending = null, busy = false, toastTimer, ready = offline, pointer, selectedCase = 0;
// A nonzero cursor is the number of completed one-minute bars visible.
let cursor=0, playTimer=null, speed=5, ticketInstrument=0;
const duration=stocks[0].bars.length;
const icons = {
 flow:'M2 12h5l3-9 4 18 3-9h5',
 halt:'M8 2h8l6 6v8l-6 6H8l-6-6V8zM8 12h8',
 drill:'M8 3h8v4H8zM7 5H4v16h16V5h-3M8 13l3 3 5-6',
 trade:'M4 7v12m0-16v1M2 7h4v8H2zM12 2v20M10 5h4v6h-4zM20 5v16m-2-10h4v7h-4z',
 portfolio:'M3 7h18v14H3zM9 7V4h6v3M3 12l9 2 9-2M12 12v3',
 replay:'M4 4v6h6M4 10a8.5 8.5 0 1 1 1 7M12 7v5l3 2',
 sun:'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 0-10 0 5 5 0 1 0 10 0',
 moon:'M20 15a9 9 0 0 1-11-11A9 9 0 1 0 20 15Z',
 arrow:'M4 12h16m-6-6 6 6-6 6',up:'M12 20V4m-6 6 6-6 6 6',down:'M12 4v16m-6-6 6 6 6-6',
 cross:'m6 6 12 12M6 18 18 6',full:'M9 3H3v6m12-6h6v6m0 6v6h-6M3 15v6h6',
 close:'M3 9h6V3m6 0v6h6M9 21v-6H3m18 0h-6v6',
 line:'m2 16 6-7 5 4L22 4M2 21h20',
 ma:'M3 16c5-15 8 8 18-11M3 21h18',
 list:'M4 5h16M4 10h16M4 15h16M4 20h16', check:'m4 12 5 5L20 6',
 reset:'M3 4v6h6M3 10a9 9 0 1 1 2 8',info:'M12 11v6m0-10v.1m10 5a10 10 0 1 1-20 0 10 10 0 1 1 20 0',
 depth:'M3 4h8M3 9h15M3 14h11M3 19h18',chev:'m8 10 4 4 4-4',
 play:'M7 4v16l13-8z',pause:'M8 5v14M16 5v14',
};
const icon = (name, size=17) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" fill="none" stroke-width="1.8"><path d="${icons[name]}"/></svg>`;
const marks=[
 ['#276ad2','#61bbff','<path d="M3 24 13 6h5L8 24zm10 0 7-13 9 13h-6l-3-5-3 5z"/>'],
 ['#7e53df','#bb92fc','<circle cx="16" cy="16" r="5"/><ellipse cx="16" cy="16" rx="14" ry="6" fill="none" stroke="white" stroke-width="2.4" transform="rotate(-38 16 16)"/>'],
 ['#13876c','#37cc86','<path d="M5 17 18 4h10L15 17zm1 10 8-8h11l-8 8z"/>'],
 ['#c5641d','#ffbc58','<path d="M2 7h7l7 12L23 7h7L19 26h-6zm11 0h6l-3 6z"/>'],
 ['#be3765','#ff83a9','<path d="m3 6 7 0 6 7 6-7h7L20 16l9 10h-7l-6-7-6 7H3l9-10z"/>']
];
function mark(i) {
 const [a,b,shape] = marks[i];
 return `<span aria-hidden="true" class="mark" style="background:linear-gradient(145deg,${b},${a} 85%)"><svg viewBox="0 0 32 32" fill="white">${shape}</svg></span>`;
}
const button=(action,content,cls='',label='')=>`<button type="button" data-do="${action}" class="${cls}" ${label ? `aria-label="${label}" title="${label}"`:''}>${content}</button>`;
const toggle=(action,content,on,label='',cls='')=>`<button type="button" data-do="${action}" aria-pressed="${on}" class="${cls}${on?' active':''}" ${label?`title="${label}" aria-label="${label}"`:''}>${content}</button>`;
const fmt=n=>n.toLocaleString('en-US');
const amount=n=>`${n<0?'−':''}${fmt(Math.trunc(Math.abs(n)/100))}.${String(Math.abs(n)%100).padStart(2,'0')}`;
const money=n=>`৳${amount(n)}`;
const direction=n=>n>=0?'up':'down';
const signed=(n,f=amount)=>(n>0?'+':'')+f(n);
const percent=(delta,base)=>signed(Math.round(delta*10000/base))+'%';
const stamp=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
function visibleStock(i){
 const s=stocks[i];
 if(!cursor)return s;
 const bars=s.bars.slice(0,cursor);
 const end=bars.at(-1)[0];
 return {...s,bars,tape:s.tape.filter(t=>t.minute<=end),last:bars.at(-1)[4],
  high:Math.max(...bars.map(b=>b[2])),low:Math.min(...bars.map(b=>b[3])),volume:total(bars.map(b=>b[5]))};
}
const stock=()=>visibleStock(active);
const indexOf=id=>stocks.findIndex(s=>s.id===id);
const book=()=>state.depth[active];
const funds=()=>state.account.cash_minor-state.account.held_minor;
const held=i=>state.account.shares[i]-state.account.reserved[i];
const last=i=>cursor?visibleStock(i).last:state.trades.find(t=>t.instrument_id===stocks[i].id)?.price_ticks??stocks[i].last;
const trades=i=>cursor?[]:state.trades.filter(t=>t.instrument_id===stocks[i].id);
const total=items=>items.reduce((n,v)=>n+v,0);
const line=(key,value,cls='')=>`<div class="line"><span>${key}</span><b class="${cls}">${value}</b></div>`;
const metric=(key,value,cls='')=>`<div class="panel metric"><small>${key}</small><strong class="${cls}">${value}</strong></div>`;
const table=(cols,rows)=>`<div class="scroll"><table><thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
function toast(text) {
 clearTimeout(toastTimer);$('announce').textContent=text;
 toastTimer=setTimeout(()=>$('announce').textContent='',4100);
}
function dialog(title,body) {
 $('dialog').innerHTML=`<div class="flex"><h2>${title}</h2>${button('dismiss',icon('cross'),'icon','Close')}</div>${body}`;
 if (!$('dialog').open) $('dialog').showModal();
}
function renderWatch() {
 $('watch').innerHTML=stocks.map((_,i)=>{
   const s=visibleStock(i);
   const p=last(i), delta=p-s.previous, color=direction(delta);
   const values=s.bars.filter((_,j)=>j%4===0).map(b=>b[4]).concat(p);
   const lo=Math.min(...values), span=Math.max(...values)-lo||1;
   const path=values.map((v,j)=>`${j?'L':'M'}${j*100/(values.length-1)},${42-(v-lo)*36/span}`).join(' ');
   const svg=`<svg class="spark ${color}" viewBox="-1 0 102 52" preserveAspectRatio="none" aria-hidden="true">
   <defs><linearGradient id="g${i}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="currentColor" stop-opacity=".23"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
   <path d="${path} L100,52 H0Z" fill="url(#g${i})"/><path d="${path}" fill="none" stroke-width="1.6" stroke-linejoin="round" stroke="currentColor" vector-effect="non-scaling-stroke"/></svg>`;
   return toggle('stock:'+i,`<div><div class="name">${mark(i)}${s.symbol}</div><div class="row"><b>${amount(p)}</b><span class="change ${color}">${percent(delta,s.previous)}</span></div></div>${svg}`,active===i&&page==='trade','','ticker');
 }).join('');
}
function barsFor(i) {
 const bars=visibleStock(i).bars.map(r=>r.slice());
 const fills=trades(i).reverse();
 if(fills.length){
   const ps=fills.map(f=>f.price_ticks);
   bars.push([780,ps[0],Math.max(...ps),Math.min(...ps),ps[ps.length-1],total(fills.map(f=>f.qty_units))]);
 }
 const groups=[];
 for(let k=0;k<bars.length;k+=interval){
   const part=bars.slice(k,k+interval);
   groups.push([part[0][0],part[0][1],Math.max(...part.map(r=>r[2])),Math.min(...part.map(r=>r[3])),part[part.length-1][4],total(part.map(r=>r[5]))]);
 }
 return groups;
}
function renderChart(){
 const s=stock(),p=last(active),diff=p-s.previous, color=direction(diff);
 const ps=trades(active).map(f=>f.price_ticks);
 const stats=[['Open',amount(s.open)],['High',amount(Math.max(s.high,...ps))],['Low',amount(Math.min(s.low,...ps))],['Volume',fmt(s.volume+total(trades(active).map(f=>f.qty_units)))]];
 $('quote').innerHTML=`<div class="flex"><div class="symbol">${mark(active)}<div><div class="row"><h2>${s.symbol}</h2><span class="unit">BDT</span></div><small>${s.name}</small></div></div>
 <div class="stats">${stats.map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('')}</div></div>
 <div class="pricebox"><strong>${amount(p)}</strong><span class="change ${color}">${icon(color,14)} ${signed(diff)} (${percent(diff,s.previous)})</span></div>`;
 const expanded=$('chartPanel').classList.contains('expanded');
 $('chartActions').innerHTML=`<div class="switch">${[1,2,5,15].map(n=>toggle('interval:'+n,n+'m',interval===n)).join('')}</div><div class="divider"></div>
 <div class="switch">${toggle('plot:candles',icon('trade',16),plotType==='candles','Candlesticks')}${toggle('plot:line',icon('line',16),plotType==='line','Line chart')}</div>
 ${button('average',icon('ma',16)+'<span>MA 20</span>','icon tool '+(ma?'active':''),'20-bar moving average')}
 ${button(cursor?'finish':'rewind',icon('replay',16)+'<span>'+(cursor?'Exit replay':'Replay')+'</span>','icon tool '+(cursor?'active':''),cursor?'Exit market replay':'Replay market tape')}
 ${button('expand',icon(expanded?'close':'full',16),'icon expand',expanded?'Restore chart':'Expand chart')}`;
 draw();
}
function draw(){
 const box=$('plot'), W=box.clientWidth,H=box.clientHeight;
 if(!W||!H||page!=='trade')return;
 const bars=barsFor(active), n=bars.length, L=W<500?11:19,R=W-66, T=35, B=H-88;
 const high=Math.max(...bars.map(b=>b[2])),low=Math.min(...bars.map(b=>b[3]));
 const pad=Math.max(10,(high-low)*.08),hi=high+pad,lo=low-pad;
 const dx=(R-L)/n, x=i=>L+(i+.5)*dx, y=p=>T+(hi-p)*(B-T)/(hi-lo);
 const width=Math.max(1,Math.min(dx*.71,20)), vol=Math.max(...bars.map(b=>b[5]));
 const line=(a,b,c,d,col='var(--grid)',dash='')=>`<line x1="${a}" y1="${b}" x2="${c}" y2="${d}" stroke="${col}" stroke-dasharray="${dash}"/>`;
 const text=(a,b,t,anchor='start',cls='')=>`<text x="${a}" y="${b}" class="${cls}" text-anchor="${anchor}">${t}</text>`;
 const tag=(a,b,t,c,cls='tag')=>`<rect x="${a}" y="${b-11}" width="57" height="22" rx="4" fill="${c}"/>${text(a+28.5,b+4,t,'middle',cls)}`;
 const markPrice=last(active),accent=`var(--${direction(markPrice-stock().previous)})`;
 let svg=`<defs><linearGradient id="area" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${accent}" stop-opacity=".28"/><stop offset="1" stop-color="${accent}" stop-opacity="0"/></linearGradient></defs>`;
 const stride=[5,10,20,25,50,100,200,250,500,1000,2000].find(a=>(hi-lo)/a<=(B-T)/33)||5000;
 for(let v=Math.ceil(lo/stride)*stride;v<=hi;v+=stride){
  svg+=line(L,y(v),R,y(v));
  if(Math.abs(y(v)-y(markPrice))>18)svg+=text(R+8,y(v)+4,amount(v));
 }
 const span=n*interval;
 const tick=[1,2,5,10,15,30,60].find(t=>span/t<=(R-L)/62)||60;
 bars.forEach(([minute],i)=>{
   if(minute%tick===0&&x(i)<R-8){
    svg+=line(x(i),T,x(i),H-30)+text(Math.max(x(i),24),H-10,stamp(minute),'middle');
   }
 });
 let curve='',avg='';
 bars.forEach(([minute,o,h,l,c,v],i)=>{
   const color=`var(--${direction(c-o)})`,vHeight=v/vol*44;
   svg+=`<rect x="${x(i)-width/2}" width="${width}" y="${H-31-vHeight}" height="${vHeight}" fill="${color}" opacity=".53"/>`;
   if(plotType==='candles'){
    svg+=line(x(i),y(h),x(i),y(l),color)+`<rect x="${x(i)-width/2}" width="${width}" y="${Math.min(y(o),y(c))}" height="${Math.max(1.5,Math.abs(y(c)-y(o)))}" fill="${color}" rx=".65"/>`;
   }
   curve+=`${i?'L':'M'}${x(i)} ${y(c)} `;
   if(ma&&i>=19)avg+=`${avg?'L':'M'}${x(i)} ${y(total(bars.slice(i-19,i+1).map(b=>b[4]))/20)} `;
 });
 if(plotType==='line')svg+=`<path d="${curve}L${x(n-1)} ${B} H${x(0)}Z" fill="url(#area)"/><path d="${curve}" stroke-linejoin="round" fill="none" stroke="${accent}" stroke-width="2"/>`;
 if(avg)svg+=`<path d="${avg}" stroke="var(--line)" fill="none" stroke-width="1.5"/>`;
 svg+=line(L,y(markPrice),R,y(markPrice),accent,'4 4')+tag(R+2,y(markPrice),amount(markPrice),accent)+line(L,H-30,R,H-30);
 box.innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${stock().symbol} ${interval} minute price and volume chart">${svg}<g id="crosshair" class="cross"></g></svg><div class="key" id="ohlc"></div>`;
 function key(i){
  const [m,o,h,l,c,v]=bars[i],color=direction(c-o);
  $('ohlc').innerHTML=['O','H','L','C','Vol'].map((name,k)=>`${name} <b class="${color}">${k===4?fmt(v):amount([o,h,l,c][k])}</b>`).join(' &nbsp;');
 }
 key(n-1);
 pointer=e=>{
   const bounds=box.getBoundingClientRect(), mx=e.clientX-bounds.left,my=e.clientY-bounds.top;
   if(mx<L||mx>R||my<T||my>H-30){$('crosshair').innerHTML='';key(n-1);return}
   const i=Math.max(0,Math.min(n-1,Math.floor((mx-L)/dx)));
   key(i);
   $('crosshair').innerHTML=line(x(i),T,x(i),H-28,'var(--muted)','3 3')+
    tag(Math.min(R-50,Math.max(1,x(i)-28)),H-14,stamp(bars[i][0]),'var(--hover)','cursor-tag')+
    (my<=B?line(L,my,R,my,'var(--muted)','3 3')+tag(R+2,my,amount(Math.round(hi-(my-T)*(hi-lo)/(B-T))),'var(--hover)','cursor-tag'):'');
 };
 box.onpointermove=pointer;
 box.onpointerleave=()=>{$('crosshair').innerHTML='';key(n-1)};
}

function renderBook(){
 const {asks,bids}=book(),p=last(active),color=direction(p-stock().previous);
 const caption=cols=>`<div class="depthrow caption">${cols.map(c=>`<span>${c}</span>`).join('')}</div>`;
 const heading=cursor?`<div class="sectionhead"><h2>Time & sales</h2><small>${stamp(stock().bars.at(-1)[0]+1)}</small></div>`:
 `<div class="sectionhead"><h2>${bookView==='depth'?'Order book':'Time & sales'}</h2><div class="switch">
 ${toggle('book:depth',icon('depth'),bookView==='depth','Market depth')}
 ${toggle('book:tape',icon('list'),bookView==='tape','Time and sales')}</div></div>`;
 if(cursor||bookView==='tape'){
   const fills=trades(active).map(f=>({price:f.price_ticks,qty:f.qty_units,side:f.side,minute:780}));
   $('book').innerHTML=heading+caption(['Price','Shares','Time'])+fills.concat(stock().tape.slice(-16).reverse()).slice(0,16).map(t=>
    `<div class="depthrow"><span class="${t.side==='BUY'?'up':'down'}">${amount(t.price)}</span><span>${fmt(t.qty)}</span><span>${t.minute===780?'Practice':stamp(t.minute)+':'+String(t.second).padStart(2,'0')}</span></div>`).join('')+
    '<div class="tape-last note">Latest prints · Synthetic time</div>';
   return;
 }
 const limit=7;
 const sums=rows=>total(rows.slice(0,limit).map(item=>item[1]));
 const maximum=Math.max(sums(bids),sums(asks),1);
 function levels(rows,ask){
  let cumulative=0;
  const items=rows.slice(0,limit).map(([px,sz])=>{
   cumulative+=sz;
   const mine=total(activeOrders().filter(o=>o.instrument_id===stock().id&&o.price_ticks===px&&o.side===(ask?'SELL':'BUY')).map(o=>o.remaining));
   const enabled=!state.halted&&(!offline||(!expired()&&quoteChoices().includes(px)));
   const title=(mine?`Your open quantity is ${fmt(mine)}. `:'')+(enabled?`Use ${amount(px)} as limit price`:'Recorded depth');
   return `<button class="depthrow" data-do="price:${px}" ${enabled?'':'disabled'} title="${title}" style="--bar:${cumulative*100/maximum}%;--fill:var(--bg-${ask?'down':'up'})"><span class="${ask?'down':'up'}">${amount(px)}${mine?' ◆':''}</span><span>${fmt(sz)}</span><span>${fmt(cumulative)}</span></button>`;
  });
  return (ask?items.reverse():items).join('');
 }
 const bidShare=Math.round(sums(bids)*100/Math.max(1,sums(asks)+sums(bids)));
 $('book').innerHTML=heading+caption(['Price','Shares','Total'])+levels(asks,true)+
  `<div class="mid"><strong class="${color}">${amount(p)} ${icon(color,17)}</strong><small>Spread ${asks.length&&bids.length?amount(asks[0][0]-bids[0][0]):'—'}</small></div>`+
  levels(bids,false)+`<div class="depthsplit" title="Share of displayed bid and ask volume"><span class="up">${bidShare}%</span><div class="ratio"><span style="width:${bidShare}%"></span><span></span></div><span class="down">${100-bidShare}%</span></div>`;
}
function stopPlayback(){
 clearInterval(playTimer);playTimer=null;
}
function endPlayback(){
 if(cursor)active=ticketInstrument;
 stopPlayback();cursor=0;
}
function seek(minute){
 cursor=Math.min(duration,Math.max(1,minute));
 if(cursor===duration)stopPlayback();
 if(barsFor(active).length<20)ma=false;
 renderWatch();renderChart();renderBook();
 $('clock').textContent=stamp(stock().bars.at(-1)[0]+1);
 $('timeline').value=cursor;
 $('progress').textContent=cursor+' / '+duration+' min';
 $('playback').innerHTML=playTimer?icon('pause')+' Pause':icon('play')+(cursor===duration?' Play again':' Play tape');
}
function play(){
 if(playTimer){stopPlayback();seek(cursor);return}
 if(cursor===duration)cursor=1;
 playTimer=setInterval(()=>{
  if(!$('dialog').open)seek(cursor+1);
 },1000/speed);
 seek(cursor);
}
function renderPlayback(){
 $('ticket').innerHTML=`<div class="sectionhead"><h2>Market replay</h2>${button('finish',icon('cross'),'icon','Close market replay')}</div>
 <div class="playback">
 <div><small>${data.market.date} · Simulated time</small><strong id="clock"></strong></div>
 <div><input id="timeline" aria-label="Completed market minutes" type="range" min="1" max="${duration}" step="1">
 <div class="flex"><small>10:00</small><small id="progress"></small><small>13:00</small></div></div>
 <div class="chips">${button('skip:-15','−15 min')}${button('skip:-1','−1') }${button('skip:1','+1')}${button('skip:15','+15 min')}</div>
 <div><small>Market minutes per second</small><div class="chips">${[1,5,15].map(n=>toggle('speed:'+n,n+'×',speed===n)).join('')}</div></div>
 <p class="note">Only completed minutes are visible. Historical orders are read-only. Your practice account stays unchanged.</p>
 <button class="primary" id="playback" data-do="play"></button>
 ${button('finish','Return to practice','secondary')}</div>`;
 $('timeline').oninput=e=>{stopPlayback();seek(Number(e.target.value))};
 seek(cursor);
}
function quoteChoices(){
 const {bids,asks}=book(),b=bids[0]?.[0],a=asks[0]?.[0];
 return [b,b&&a&&(a+b)%(2*tick)===0?(a+b)/2:null,a];
}
function best(){
 const ps=quoteChoices();
 return (side==='BUY'?ps[2]:ps[0])||last(active);
}
const buttonClass=()=>side==='BUY'?'primary':'primary sell';
const actionName=()=>side==='BUY'?'buy':'sell';
const expired=()=>offline&&state.head!==data.initial.head;
const activeOrders=()=>state.orders.filter(o=>o.remaining>0);
// Per-symbol contribution to change in account equity. Cash movements on
// sales and purchases are part of the attribution, even for a flat position.
function dayChange(i){
 const cashFlow=total(trades(i).map(t=>(t.side==='BUY'?-1:1)*t.price_ticks*t.qty_units));
 return last(i)*state.account.shares[i]+cashFlow-stocks[i].previous*data.initial.account.shares[i];
}
function valid(){
 return Number.isSafeInteger(qty)&&qty>0&&qty<=maxQty&&qty%lot===0&&
    Number.isSafeInteger(price)&&price>=minPrice&&price<=maxPrice&&price%tick===0;
}
// Keep the whole order chain visible even when the chart changes symbols.
function renderReceipt(){
 const rejected=state.rejections[0],o=rejected||state.orders[0];
 const i=indexOf(o.instrument_id),filled=o.filled_units||0;
 const gross=total(state.trades.map(t=>t.price_ticks*t.qty_units));
 const buy=o.side==='BUY',canceled=o.status==='CANCELED';
 const headline=rejected?'Rejected':({PARTIAL:'Partially filled',FILLED:'Filled',CANCELED:'Canceled',OPEN:'Working'})[o.status];
 const details=rejected?`<p class="down">${reasons[o.status]||o.status}</p><small>No new hold or execution</small>`:
  `<div class="flex"><b>${fmt(filled)} / ${fmt(o.qty_units)} filled</b>${orderLink(o)}</div>
   <progress max="${o.qty_units}" value="${filled}" aria-label="Shares filled"></progress>
   ${o.replaces?line('Replaces','#'+o.replaces+' · '+fmt(state.orders[1].filled_units)+' filled'):''}
   ${line(o.replaces?'All fills · gross':'Executed value',money(gross))}
   ${canceled?line('Canceled',fmt(o.qty_units-filled)+' shares'):line('Working',fmt(o.remaining)+' shares')}`;
 $('ticket').innerHTML=`<div class="sectionhead"><h2>Order receipt</h2>${button('info','SIM '+icon('info',14),'subtle','Receipt details')}</div>
  <div class="receipt">
   <div><div class="flex"><span class="row">${mark(i)}${stocks[i].symbol}</span><strong class="${rejected?'down':canceled?'':'up'}">${headline}</strong></div>
   ${line(buy?'Buy limit':'Sell limit',fmt(o.qty_units)+' × '+money(o.price_ticks))}</div>
   <div class="receipt-fills">${details}</div>
   <div>${line('Cash held',money(state.account.held_minor))}${line('Shares held',fmt(state.account.reserved[i]))}
   ${line('Buying power',money(funds()),'total')}</div>
   <div>${o.remaining?`<div class="receipt-actions">${amendButton(o,'secondary')}${button('cancel:'+o.order_id+':'+o.instrument_id,'Cancel '+fmt(o.remaining)+' remaining','secondary')}</div>`:''}
   ${button('askReset','Reset practice '+icon('reset',17),'primary')}</div>
  </div>`;
}
const haltOnly=()=>!offline&&!state.halted&&state.sequence>=1022;
const ordersFull=()=>!offline&&activeOrders().length>=512;
function sessionBar(){
 const bar=$('session');
 bar.hidden=offline||page==='drill'||page==='replay'||page==='flow';
 if(bar.hidden)return;
 const stopped=state.halted, unresolved=!!pending;
 const status=busy?'Awaiting receipt':!ready?'Refresh required':unresolved?'Unconfirmed request':
  stopped?'Trading halted':haltOnly()?'Halt required':cursor?'Market replay':'Trading enabled';
 const action=busy?'':!ready?button('refresh','Refresh session','subtle'):unresolved?button('checkPending','Check request','batch-cancel'):
  stopped?button('askReset','New session','subtle'):button('halt',icon('halt',15)+' Halt trading','batch-cancel');
 const receipt=ready?`<small>${state.retained?'Saved locally':'Temporary session'} · Receipt #${state.sequence}</small>`:'';
 bar.innerHTML=`<div class="row"><strong role="status" class="${stopped||haltOnly()||!ready||unresolved?'down':'up'}">${status}</strong>
  ${receipt}</div>${action}`;
}
function renderTicket(){
 if(expired())return renderReceipt();
 if(state.halted){
   $('ticket').innerHTML=`<div class="sectionhead"><h2 class="down">Trading halted</h2>${icon('halt',21)}</div>
    <div class="receipt"><div><strong>Session locked</strong>
    <p class="note">Trading is disabled across every symbol. All practice fills and positions remain available for review.</p></div>
    <div class="receipt-fills">${line('Orders canceled',fmt(state.decision.count))}${line('Fills preserved',fmt(state.trades.length))}
    ${line('Buying power',money(funds()))}</div>
    <div>${line('Cash held',money(state.account.held_minor))}${line('Shares held',fmt(total(state.account.reserved)))}</div>
    <div>${button('page:portfolio','Review portfolio','secondary')}${button('askReset','Start new session','primary')}</div></div>`;
   return;
 }
 const buy=side==='BUY';
 const input=(field,title,value,unit)=>{
  return `<label class="label" for="${field}">${title}<span>${field==='price'?'Tick '+amount(tick):'Lot '+lot}</span></label>
  <div class="inputbox">${button('minus:'+field,'−','','Decrease '+title.toLowerCase())}<input id="${field}" inputmode="${field==='price'?'decimal':'numeric'}" autocomplete="off" value="${value}" ${offline?'readonly':''}/><small>${unit}</small>${button('plus:'+field,'+','','Increase '+title.toLowerCase())}</div>`;
 };
 const label=!ready?'Refresh session':pending?'Check pending request':`Review ${actionName()} order`;
 $('ticket').innerHTML=`<div class="sectionhead"><h2>Order ticket <span class="ticket-name">· ${stock().symbol}</span></h2>${button('rules','Limit '+icon('info',14),'subtle','Limit order rules')}</div>
 <form id="ticketForm"><div class="side">
 ${toggle('side:BUY','Buy',buy,'',buy?'buy':'')}${toggle('side:SELL','Sell',!buy,'',buy?'':'sell')}</div>
 ${line(buy?'Buying power':'Available to sell',buy?money(funds()):fmt(held(active))+' shares')}
 <div>${input('price','Limit price',amount(price).replaceAll(',',''),'BDT')}
 <div class="chips">${quoteChoices().map((v,i)=>v?toggle('price:'+v,['Bid','Mid','Ask'][i],v===price):'').join('')}</div></div>
 <div>${input('qty','Quantity',qty,'shares')}
 <div class="chips">${data.sizes.map(q=>toggle('qty:'+q,fmt(q),q===qty)).join('')}</div></div>
 <div class="totals">${line('Est. order value','<span id="total"></span>','total')}
 ${line(buy?'Cash after reserve':'Shares after reserve','<span id="balance"></span>')}
 <p id="warn" class="warn" role="status" hidden></p></div>
 <button id="submit" class="${buttonClass()}" type="submit">${label} ${icon('arrow',17)}</button>
 </form>`;
 $('ticketForm').onsubmit=e=>{e.preventDefault();if(!ready)return reset(true);if(pending)return receiptDialog();review()};
 for(const field of ['qty','price']){
  $(field).oninput=()=>{
    let v=$(field).value;
    if(field==='qty')qty=/^[0-9]{1,6}$/.test(v)?Number(v):0;
    else {
     const match=/^([0-9]{1,3})(?:\.([0-9]{0,2}))?$/.exec(v);
     price=match?Number(match[1])*100+Number((match[2]||'').padEnd(2,'0')):0;
    }
    totals();
  };
 }
 totals();
}
function totals(){
 if(page!=='trade'||cursor||expired()||state.halted)return;
 const buy=side==='BUY',value=price*qty,remaining=buy?funds()-value:held(active)-qty;
 $('total').textContent=valid()?money(value):'—';
 $('balance').textContent=valid()?(buy?money(remaining):fmt(remaining)):'—';
 $('balance').className=remaining<0?'down':'';
 const warning=!ready?'Account data is unconfirmed. Refresh before trading.':
 pending?'An earlier request needs a receipt. Check it before trading.':
 haltOnly()?'Session limit reached. Halt trading to release all open orders.':
 ordersFull()?'512 working orders. Cancel an order to make room for another.':
 !valid()?`Use ${amount(minPrice)}–${amount(maxPrice)} BDT in ${amount(tick)} steps and lots of ${lot} up to ${fmt(maxQty)} shares.`:
 remaining<0?`Insufficient ${buy?'buying power':'available shares'}. You can test the risk rejection.`:'';
 $('warn').textContent=warning;$('warn').hidden=!warning;
 $('submit').disabled=busy||(ready&&!pending&&(!valid()||haltOnly()||ordersFull()));
 document.querySelectorAll('#ticket .chips button').forEach(b=>{
  const [key,value]=b.dataset.do.split(':');
  const on=Number(value)===(key==='price'?price:qty);
  b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on));
 });
}
function review(){
 if(cursor||!valid()||busy||!ready||pending||expired()||state.halted||haltOnly()||ordersFull())return;
 const buy=side==='BUY',s=stock();
 let left=qty, cost=0, walk=0;
 const depth=buy?book().asks:book().bids;
 const levels=[];
 for(const [px,sz] of depth){
  if(!left||(buy?px>price:px<price))break;
  const take=Math.min(left,sz);
  walk+=Math.abs(px-depth[0][0])*take;
  cost+=px*take;left-=take;
  levels.push(line('At '+money(px),fmt(take)+' shares'));
 }
 const short=buy?price*qty>funds():qty>held(active);
 const self=activeOrders().some(o=>o.instrument_id===s.id&&o.side!==side&&(buy?o.price_ticks<=price:o.price_ticks>=price));
 const cannot=short||self;
 const filled=qty-left;
 // Round the volume-weighted price to a minor unit for display only.
 const average=filled?Number((BigInt(cost)*2n+BigInt(filled))/(2n*BigInt(filled))):0;
 const summary=cannot?`<p class="down">${self?'This price would cross your own order.':buy?'Your available cash cannot cover this order.':'You do not have enough available shares.'} The simulator should reject this ticket.</p>`:
  `<div class="notice"><b>Expected execution</b>${levels.join('')}${filled?line('Average price',money(average)):''}${line('Immediate value',money(cost))}
  ${filled?line(buy?'Extra cost vs best ask':'Proceeds lost vs best bid',money(walk)):''}
  ${line('Resting at limit',fmt(left)+' shares')}${left?line(buy?'Cash held':'Shares held',buy?money(left*price):fmt(left)):''}
  ${line('Buying power after order',money(funds()+(buy?-cost-left*price:cost)))}</div>`;
 dialog('Review '+actionName()+' order',`${line('Instrument',s.symbol+' · '+s.name)}${line('Limit price',money(price))}${line('Quantity',fmt(qty)+' shares') }${line('Order value',money(price*qty))}${summary}
 <p>${offline?'Replay one recorded simulator decision.':'The simulator checks the limit and available collateral before booking.'} No real execution, fees or taxes.</p>
 ${button('confirm',cannot?'Test risk check':`Confirm ${actionName()} · ${s.symbol}`,buttonClass())}`);
}
function newTicket(action=side,target=0,i=active){
 const key=offline?(target?'cancel-'+state.orders[0].key:[stocks[i].id,action,price,qty].join('-')):crypto.randomUUID();
 return {head:state.head,key,instrument_id:stocks[i].id,action,price_ticks:target?0:price,qty_units:target?0:qty,target_order:target};
}
async function api(route,payload){
 const headers={'Content-Type':'application/json'};
 if(route!=='session'){
  headers['X-Practice-Session']=state.session_id;
  headers['Idempotency-Key']=route==='reset'?'RESET/'+payload.head:payload.key||payload.action+'/'+payload.head;
 }
 const res=await fetch('/api/'+route,{method:'POST',headers,body:JSON.stringify(payload),signal:AbortSignal.timeout(20000)});
 const result=await res.json();
 if(!res.ok)throw Object.assign(Error(result.error||'Unexpected SIM response'),{status:res.status,fenced:result.storage_fenced});
 if(!/^[0-9a-f]{32}$/.test(result.session_id)||(route==='order'&&result.session_id!==state.session_id))
   throw Error('Unconfirmed practice session');
 return result;
}
const reasons={INSUFFICIENT_CASH:'Insufficient buying power',INSUFFICIENT_SHARES:'Insufficient available shares',SELF_TRADE:'Self-trade prevented',NOT_OPEN:'Order no longer open',INVALID_ORDER:'Price or quantity outside the trading rules',KILLED:'Session halted',RATE_LIMIT:'Attempt limit reached',CONFLICT:'Conflicting order key',DENIED:'Permission denied',RISK_UNAVAILABLE:'Risk check unavailable'};
function receiptDialog(){
 const p=pending;
 if(!p)return;
 const description=p.action==='HALT'?line('Request','Halt trading and cancel all'):
   p.action==='CANCEL_ALL'?line('Request','Cancel all '+activeOrders().length+' working orders'):
   line('Instrument',stocks[indexOf(p.instrument_id)].symbol)+(p.action==='CANCEL'?line('Request','Cancel order #'+p.target_order):
     line(p.action==='AMEND'?'Amend #'+p.target_order:p.action,fmt(p.qty_units)+' shares at '+money(p.price_ticks)));
 dialog('Receipt unavailable',description+
   '<p>Retry only the original request to recover its outcome. The simulator will check for an existing receipt first.</p>'+
   button('retry','Retry original request','primary')+
   (state.retained?button('refresh','Refresh receipt','secondary'):button('askReset','Discard practice session','secondary')));
}
async function sendOrder(ticket){
 if(cursor||busy||!ready||state.halted||(pending&&pending!==ticket))return;
 if((haltOnly()&&ticket.action!=='HALT')||(ordersFull()&&['BUY','SELL'].includes(ticket.action)))return;
 $('dialog').close();busy=true;pending=ticket;
 try{
  sessionBar();totals();
  const result=offline?offlineReceipt(ticket):await api('order',ticket);
  if(!result||!result.decision||result.head===ticket.head||!/^[0-9a-f]{64}$/.test(result.head))throw Error('Missing or stale practice receipt');
  if(result.prior_receipt){
    state=result;pending=null;tab='History';
    toast('Already processed · Receipt #'+result.prior_receipt.sequence+' · Showing current portfolio');
    return;
  }
  if(ticket.action==='AMEND'&&!checkedAmendment(ticket,result))throw Error('Unconfirmed amendment');
  if(ticket.action==='CANCEL_ALL'&&(result.decision.status!=='CANCELED'||result.decision.count!==activeOrders().length||
    result.orders.some(o=>o.remaining)||result.account.held_minor||result.account.reserved.some(Boolean)))throw Error('Incomplete cancellation');
  if(ticket.action==='HALT'&&(result.halted!==true||result.decision.status!=='HALTED'||
    result.decision.count!==activeOrders().length||result.orders.some(o=>o.remaining)||result.account.held_minor||
    result.account.reserved.some(Boolean)||result.trades.length!==state.trades.length))throw Error('Unconfirmed halt');
  state=result; pending=null;
  const status=state.decision.status, order=state.orders[0];
  if(status==='HALTED'){
    tab='History';toast('Trading halted · '+state.decision.count+' orders canceled');
  }else if(status==='REPLACED'){
    tab=order.remaining?'Open orders':'Fills';
    toast(`${stocks[indexOf(order.instrument_id)].symbol} · #${ticket.target_order} replaced by #${order.order_id} · ${fmt(order.filled_units)} filled`);
    if(!order.remaining)bookView='tape';
  }else if(status==='ROUTED'){
    tab=order.remaining?'Open orders':'Fills';
    toast(`${stocks[indexOf(order.instrument_id)].symbol} · ${order.status.toLowerCase()} · ${fmt(order.qty_units-order.remaining)} of ${fmt(order.qty_units)} shares filled`);
    if(!order.remaining)bookView='tape';
  }else if(status==='CANCELED'){
    tab='History';toast(ticket.action==='CANCEL_ALL'?`${state.decision.count} orders canceled · holds released`:'Order canceled · remaining collateral released');
  }else if(ticket.action==='AMEND'){
    tab='Open orders';
    dialog('Amendment rejected',`<p class="down">${reasons[status]}</p>${line('Risk decision',status)}<p>Order #${ticket.target_order} keeps its original limit, quantity and queue priority.</p>${button('dismiss','View working orders','primary')}`);
  }else {
    if(ticket.action!=='CANCEL')tab='Rejected';
    dialog(ticket.action==='CANCEL'?'Cancel rejected':'Order rejected',`<p class="down">${reasons[status]||'The simulator declined this request.'}</p>${line('Risk decision',status)}<p>No new order or collateral hold was created.</p>${button('dismiss','Back to ticket','primary')}`);
  }
 }catch(e){
   if(e.fenced){
    ready=false;storageWarning();
   }else if(e.status>=400&&e.status<500){
    ready=false;pending=null;
    sessionWarning(e.status===409?'Practice session changed':'Request refused');
   }else receiptDialog();
 }finally{busy=false;render()}
}
function askReset(){
 if(state.retained&&pending)return receiptDialog();
 dialog(state.halted?'Start a new session?':'Reset practice?',`<p>This restores opening cash, positions and quotes.
 ${state.retained?'The previous session stays on disk. Only the new session will be active.':'This clears practice orders and fills.'}
 The separate reference replay stays unchanged.</p>${button('reset',state.halted?'Start new session':'Reset practice','primary')}`);
}
function storageWarning(){
 dialog('Storage verification required','<p>Trading is locked. Restart the retained server and verify the last receipt. Keep the original session directory intact.</p>'+button('refresh','Check session','primary'));
}
function sessionWarning(title){
 dialog(title,'<p>Refresh the confirmed portfolio before placing another order. Review its latest fills and holds. Refreshing does not send an order.</p>'+button('refresh','Refresh session','primary'));
}
async function reset(refresh=false){
 if(busy)return;
 if(!ready)refresh=true;
 $('dialog').close();busy=true;
 try{
   const updated=offline?data.initial:refresh?await api('session',{}):await api('reset',{head:state.head});
   state=updated;ready=true;pending=updated.pending||null;qty=50;price=best();
   tab=activeOrders().length?'Open orders':'Positions';bookView='depth';
   if(pending)receiptDialog();
   else if(!refresh)toast('Opening portfolio restored');
 }catch(e){
   ready=false;
   if(e.fenced)storageWarning();
   else sessionWarning(e.status===409?'Practice session changed':'Session unavailable');
 }finally{busy=false;render()}
}
function orderLink(o){
 const symbol=stocks[indexOf(o.instrument_id)].symbol;
 return button('trace:'+o.order_id+':'+o.instrument_id,'#'+o.order_id+icon('arrow',13),
               'trace-link','Order details for '+symbol+' #'+o.order_id);
}
function orderTable(){
 const tabs=[['Positions',stocks.length],['Open orders',activeOrders().length],['Fills',state.trades.length],['History',state.orders.length],['Rejected',state.rejections.length]];
 const ticker=i=>button('stock:'+i,mark(i)+stocks[i].symbol,'row');
 let rows=[],cols=[];
 if(tab==='Positions'){
  cols=['Instrument','Shares','Available','Last price','Day change','Day P&L · BDT','Market value',''];
  rows=stocks.map((s,i)=>[ticker(i),fmt(state.account.shares[i]),fmt(held(i)),money(last(i)),
   `<span class="${direction(last(i)-s.previous)}">${percent(last(i)-s.previous,s.previous)}</span>`,
   `<span class="${direction(dayChange(i))}">${signed(dayChange(i))}</span>`,
   money(last(i)*state.account.shares[i]),button('focus:'+i,'Trade','tradebtn')]);
 }else if(tab==='Fills'){
  cols=['Instrument','Side','Price','Quantity','Gross value','Execution'];
  rows=state.trades.map((t,n)=>[ticker(indexOf(t.instrument_id)),t.side,money(t.price_ticks),fmt(t.qty_units),money(t.qty_units*t.price_ticks),
   button('traceFill:'+n,executionLabel(t.id)+icon('arrow',13),'trace-link')]);
 }else if(tab==='Rejected'){
   cols=['Instrument','Side','Limit','Quantity','Reason'];
   rows=state.rejections.map(o=>[ticker(indexOf(o.instrument_id)),o.side,money(o.price_ticks),fmt(o.qty_units),
    `<span class="down">${reasons[o.status]||o.status}</span>`]);
 }else{
  cols=['Instrument','Order','Side','Limit','Quantity','Filled','Remaining','Status',''];
  rows=(tab==='History'?state.orders:activeOrders()).map(o=>[ticker(indexOf(o.instrument_id)),orderLink(o),o.side,money(o.price_ticks),fmt(o.qty_units),fmt(o.filled_units),fmt(o.remaining),o.status+(o.replaced_by?' → #'+o.replaced_by:''),
   o.remaining&&!haltOnly()?`<span class="order-actions">${amendButton(o,'tradebtn')}${button('cancel:'+o.order_id+':'+o.instrument_id,'Cancel','tradebtn')}</span>`:'']);
 }
 const bulk=!offline&&tab==='Open orders'&&activeOrders().length>1;
 const command=haltOnly()?'<small>Halt required</small>':bulk?button('cancelAll','Cancel all ('+activeOrders().length+')','batch-cancel'):
  button('askReset',icon('reset',14)+' Reset practice','subtle');
 return `<div class="tabstrip"><div class="tabs">${tabs.map(([name,n])=>toggle('tab:'+name,name+` <span class="pill">${n}</span>`,tab===name)).join('')}</div>
 ${command}</div>`+
 (rows.length?table(cols,rows):`<div class="empty">No ${tab==='History'?'orders':tab.toLowerCase()} in this practice session.</div>`);
}
function exposure(){
 const weights=stocks.map((s,i)=>({name:s.symbol,value:state.account.shares[i]*last(i),color:marks[i][1]}));
 weights.push({name:'Cash',value:state.account.cash_minor,color:'var(--muted)'});
 const net=total(weights.map(w=>w.value));
 const working={BUY:0,SELL:0};
 for(const o of activeOrders())working[o.side]+=o.price_ticks*o.remaining;
 return {weights,net,working};
}
function allocation({weights,net,working}){
 const band=weights.map(w=>`<i style="flex:${w.value};background:${w.color}"></i>`).join('');
 const legend=weights.map((w,i)=>{
  const weight=net?amount(Number((20000n*BigInt(w.value)+BigInt(net))/(2n*BigInt(net))))+'%':'—';
  const entry=`<span><i style="background:${w.color}"></i>${w.name} <b>${weight}</b></span><small>${money(w.value)}</small>`;
  return i<stocks.length?button('stock:'+i,entry,'weight'):`<div class="weight">${entry}</div>`;
 }).join('');
 return `<article class="panel below allocation">
  <div class="flex"><h2>Portfolio allocation</h2><small>Last trade · BDT</small></div>
  <div class="band" aria-hidden="true">${band}</div><div class="weights">${legend}</div>
  <div class="working"><strong>Working orders</strong>${line('Buy limits',money(working.BUY))}${line('Sell limits',money(working.SELL))}</div>
  <small>Open quantities at their limits. Reserved cash and shares are already included above.</small>
 </article>`;
}
function portfolio(){
 const breakdown=exposure(),net=breakdown.net,shares=net-state.account.cash_minor;
 const opening=data.initial.account.cash_minor+total(stocks.map((s,i)=>s.previous*data.initial.account.shares[i]));
 const delta=net-opening;
 return `<div class="flex heading"><h1>Practice portfolio</h1>${button('askReset',icon('reset',15)+' Reset practice','secondary')}</div>
 <div class="summary">${metric('Portfolio value',money(net))}${metric('Day P&L · BDT',signed(delta),direction(delta))}${metric('Buying power',money(funds()),'up')}${metric('Cash on hold',money(state.account.held_minor))}</div>
 ${allocation(breakdown)}
 <article class="panel below">${orderTable()}</article>
 <div class="detail">${line('Market value',money(shares))}${line('Trade-date cash',money(state.account.cash_minor))}${line('Previous close',money(opening))}</div>
 <p class="detail note">Day P&L uses the last simulated trade and opening holdings at the previous close. Cash includes reserved funds. No fees or taxes. Session replay covers settlement for a separate reference account.</p>`;
}

function replay(){
 const j=journey,{trading:t,exchange:e,broker:b,settlement:l,surveillance:v}=j;
 const names=['Trades','Exchange','Broker','Surveillance','Settlement'];
 const summary=(...cells)=>`<div class="summary">${cells.map(c=>metric(...c)).join('')}</div>`;
 const card=(title,body)=>`<article class="panel below"><div class="sectionhead"><h2>${title}</h2></div>${body}</article>`;
 const proof=(title,hash)=>`<div class="detail"><small>${title} · SHA-256</small><div class="hash">${hash}</div></div>`;
 let content;
 if(step===0)content=summary(['Instrument',j.instrument_id],['Executions',t.trades.length],['Matched shares',t.volume],['Turnover',money(t.turnover_minor)])+
 card('Trade prints',table(['Execution','Buy order','Sell order','Price','Shares','Gross value'],t.trades.map(r=>[r.trade_id,'#'+r.buy_order_id,'#'+r.sell_order_id,money(r.price_ticks),r.qty_units,money(r.cash_minor)]))+proof('Verified exchange journal',j.journal_hash));
 if(step===1){
  const load=data.benchmark,frame=data.recovery.frames[feedSeq-1],events=t.ticks.slice(0,feedSeq);
  content=feedView()+summary(['Confirmed updates',feedSeq],['Executions',frame.trades],['Matched shares',fmt(frame.volume)],['Depth levels',frame.asks.length+frame.bids.length])+
   card('Confirmed sequence',table(['Feed sequence','Time · UTC','Event','Book side','Price','Shares'],events.reverse().map(r=>[r.seq,r.time,r.kind,r.side==='NONE'?'—':r.side,r.price_ticks?money(r.price_ticks):'—',r.qty_units||'—']))+proof('Book at #'+feedSeq,frame.hash))+
   card('Local load test · Separate run',`<div class="detail">${line('Completed in '+(load.window_ns/1e9)+' s',fmt(load.completed)+' · '+fmt(load.achieved_per_s)+'/s')}${line('Refused',fmt(load.refused))}${line('Scheduled response · p99',(load.p99_ns/1e6).toFixed(2)+' ms')}${line('Restart and replay',(load.recovery_ns/1e9).toFixed(2)+' s')}</div>`+proof('Historical SIM load report',load.digest))+
   (feedSeq===e.ticks?summary(['Journal records',e.records],['Book events',e.ticks],['Routed orders',e.orders],['Executions',e.executions]):'');
 }
 if(step===2)content=summary(['Opening cash',money(b.opening_cash_minor)],['Buying power',money(b.buying_power_minor)],['Shares',b.shares],['Cash on hold',money(b.held_minor)])+
 card('Broker decisions',`<div class="detail">${line('Requests',b.requests)}${line('Routed',b.routed)}${line('Retries · no second posting',b.retries)}${line('Rejected',b.rejected,'down')}${line('Risk decision',reasons[b.reason]||b.reason,'down')}</div>`+proof('Risk rule',b.risk_rule));
 if(step===3){
  const incident=v.cases[selectedCase];
  content=card('Surveillance · Human review pending',`<div class="detail"><div class="chips">${v.cases.map((c,i)=>toggle('case:'+i,c.pattern.replaceAll('_',' '),selectedCase===i)).join('')}</div>
  <p style="margin:18px 0 4px">${incident.reason}</p><p class="note">Labeled test scenario · Review only. No sanctions or trading controls are applied.</p></div>`+
  table(['Exchange event','Time · UTC','Status'],incident.evidence.map(o=>[o.seq,o.time,incident.status])));
 }
 if(step===4)content=summary(['Settled',l.settled,'up'],['Pending',l.pending],['Exceptions',l.exceptions],['Gross transfers',money(l.cash_minor)])+
  card('Settlement · '+(l.reconciled?'Reconciled':'Exception'),table(['Execution','Due date','Shares','Gross value','Cash leg','Securities leg','Status'],l.obligations.map(o=>[o.trade_id,o.due_date,o.qty_units,money(o.cash_minor),o.bank_stub,o.depository_stub,`<span class="up">${o.status}</span>`]))+
   `<div class="detail">${line('Reference client · '+l.as_of,fmt(b.shares)+' shares · '+money(b.cash_minor))}</div>`+proof('Settlement state',l.state_hash));
 const advance=step===4?button('restartReplay','Start over','secondary'):
  button('step:'+(step+1),'Next '+icon('arrow',16),'secondary');
 return `<div class="flex heading"><div><h1>Session replay</h1><small>Verified run · ${j.business_date} · Seed ${j.seed}</small></div>${advance}</div>
 <div class="steps">${names.map((name,i)=>toggle('step:'+i,(i+1)+' &nbsp; '+name,step===i)).join('')}</div>
 ${content}<div class="detail note">Read-only reference journey · This session has its own opening portfolio and never receives practice orders.</div>`;
}
function render(){
 sessionBar();
 $('modeName').textContent=page==='flow'?'Flow SIM':page==='drill'?'Guided SIM':page==='replay'||cursor?'SIM replay':offline?'Offline SIM':'Local SIM';
 $('nav').innerHTML=[['trade','Trade'],['flow','Order flow'],['portfolio','Portfolio'],['drill','Desk drill'],['replay','Session replay']].map(([id,label])=>
  toggle('page:'+id,icon(id)+'<span>'+label.replace(/^(Desk |Session )/,'<span class="long-nav">$1</span>')+'</span>',page===id,label)).join('');
 $('theme').innerHTML=icon(document.body.classList.contains('light')?'moon':'sun',19);
 $('source').textContent=page==='replay'?'Reference session · '+journey.business_date:`${data.market.date} · ${offline?'Offline replay':'Local SIM'} · BDT`;
 $('watch').hidden=page==='replay'||page==='drill'||page==='flow';
 for(const name of ['trade','portfolio','flow','drill','replay'])$(name).hidden=page!==name;
 if(page==='flow'){
  $('source').textContent=data.market.date+' · Separate order flow account · BDT';
  flowDesk.render();
  return;
 }
 flowDesk.pause();
 if(page==='drill'){
  $('source').textContent=data.market.date+' · Order lifecycle · BDT';
  $('drill').innerHTML=drillView(data.drill,drillIndex);
  return;
 }
 $('holdings').hidden=!!cursor;
 if(cursor){renderPlayback();return}
 renderWatch();
 if(page==='trade'){
  renderChart();renderBook();renderTicket();$('holdings').innerHTML=orderTable();
 }else if(page==='portfolio')$('portfolio').innerHTML=portfolio();
 else $('replay').innerHTML=replay();
}
function select(i,focus){
 active=i;page='trade';if(cursor){seek(cursor);return}
 price=best();render();
 if(focus)$('ticket').scrollIntoView({block:'center',behavior:'smooth'});
}
function edit(field,v){
 if(expired()){askReset();return}
 if(offline&&field==='price'&&!quoteChoices().includes(v)){
  toast('Offline replay includes the best bid, midpoint and best ask.');return;
 }
 if(field==='price')price=v;else qty=v;
 renderTicket();
}
function move(field,d){
 if(!offline)return edit(field,field==='price'?Math.max(minPrice,Math.min(maxPrice,price+tick*d)):Math.max(lot,Math.min(maxQty,qty+lot*d)));
 const list=field==='price'?quoteChoices().filter(Boolean):data.sizes;
 const i=list.indexOf(field==='price'?price:qty);
 edit(field,list[Math.max(0,Math.min(list.length-1,i+d))]);
}
function renderReplayAction(control){
 // Next and a numbered step share an action, but belong to different controls.
 let target;
 if(control&&control===document.activeElement){
  if(control.closest('.heading'))target='.heading button';
  else if(control.closest('.steps'))target='.steps [aria-pressed="true"]';
  else if(control.closest('.chips'))target='.chips [aria-pressed="true"]';
 }
 render();
 // Let the browser reveal the focused step in the narrow, scrollable row.
 if(target)$('replay').querySelector(target)?.focus();
}
function actions(code,control){
 const [act,arg,id]=code.split(':');
 if(act==='dismiss')return $('dialog').close();
 if(act==='theme'){
  document.body.classList.toggle('light');render();return;
 }
 if(busy)return;
 if(['amend','amendOption','confirmAmend'].includes(act)&&
    (cursor||state.halted||haltOnly()||(page!=='trade'&&page!=='portfolio')))return;
 if(state.halted&&['price','qty','plus','minus','side','confirm','confirmCancel','cancel','cancelAll','confirmAll','retry','halt','confirmHalt'].includes(act))return;
 if(haltOnly()&&['cancel','cancelAll'].includes(act))return;
 if(cursor&&['price','qty','plus','minus','side','confirm','confirmCancel','cancel','cancelAll','confirmAll','book','retry'].includes(act))return;
 switch(act){
 case 'flow':
   if(page==='flow')flowDesk.act(arg,id);
   break;
 case 'drill':
   if(page==='drill'&&arg==='receipt'){changeDrillReceipt(id);break}
   if(page==='drill'&&Number.isInteger(Number(arg))&&data.drill.steps[Number(arg)]){
    drillIndex=Number(arg);drillReceiptIndex=null;render();
   }
   break;
 case 'rewind':
   if(pending){receiptDialog();break}
   if($('chartPanel').classList.contains('expanded'))$('chartPanel').classList.toggle('expanded');
   ticketInstrument=active;cursor=45;render();break;
 case 'play':play();break;
 case 'skip':stopPlayback();seek(cursor+Number(arg));break;
 case 'speed':{
   const playing=!!playTimer;
   stopPlayback();speed=Number(arg);renderPlayback();if(playing)play();break;
 }
 case 'finish':endPlayback();render();break;
 case 'info':
  if(page==='flow'){flowDesk.info();break}
  if(page==='drill'){
   const step=data.drill.steps[drillIndex];
   const ack=step.action==='CLOSE'?data.drill.timeline[drillReceiptIndex??data.drill.timeline.length-1]:null;
   dialog('Desk drill',`<p>This guided exercise replays a separate NEXA account from opening quotes to gross settlement. Each step uses a committed simulator receipt. It never changes your practice portfolio.</p>
    ${ack?'<p>Choose a recorded stage to compare settled balances with the trade-date position. Each execution needs both cash and securities confirmations.</p>':''}
    <small>${ack?'Settlement revision #'+ack.sequence:'Current receipt'} · SHA-256</small>
    <div class="hash">${ack?ack.head:step.snapshot.head}</div>`+button('dismiss','Got it','primary'));break;
  }
  if(page==='replay'){
   const {access,publication}=journey;
   const languages=publication.languages.map(code=>({en:'English',bn:'Bengali'})[code]).join(' · ');
   dialog('Reference session',line('Business date',journey.business_date)+line('Seed',journey.seed)+
    `<p>Two independent synthetic runs matched the saved reference. This replay is separate from practice and the local load test.</p>
    <h3>Simulated investor access</h3>
    ${line('Applications',access.applications)}${line('Stages approved by stubs',access.approved_stages)}
    ${line('Onboarding time',fmt(access.onboarding_seconds)+' s')}
    ${line('Requests tracked',access.visible_requests+' of '+access.tracking_requests)}
    <h3>Issuer filing</h3>
    ${line('Published versions',publication.versions)}${line('Languages',languages)}
    <small>Journey state · SHA-256</small><div class="hash">${journey.state_hash}</div>`+button('dismiss','Got it','primary'));break;
  }
  dialog('Simulation details',`<p>This workspace uses five fictional instruments, synthetic timestamps and real outputs from the local matching and risk simulators. It cannot route to a live exchange.</p>
  ${line('Practice session',data.market.date)}${line('Instruments',stocks.length)}${line('Verified prints',fmt(total(stocks.map(s=>s.tape.length))))}
  <p>${offline?'Start with a bid, mid or ask and a preset size. Amend the open quantity once or cancel it. Reset for a new order. For custom limits and multiple orders, run make dashboard-local.':'Local practice accepts multiple orders and custom limits. Amend a working price or size from Open orders. Reloading retrieves your latest portfolio while the server is running.'}</p>
  <p>Keys 1–5 select an instrument. B and S switch sides. Esc closes an expanded chart.</p>
  <small>Historical market · SHA-256</small><div class="hash">${data.market.head}</div>
  <small>Practice receipt · SHA-256</small><div class="hash">${state.head}</div>${button('dismiss','Got it','primary')}`);break;
 case 'rules':
  dialog('Limit orders',`<p>A buy can fill at the limit or lower. A sell can fill at the limit or higher. Any remainder rests until matched or canceled.</p>
  ${line('Price step',money(tick))}${line('Order lot',lot+' shares')}${line('Price range',money(minPrice)+'–'+amount(maxPrice))}${line('Maximum size',fmt(maxQty)+' shares')}
  <p>These synthetic rules apply only to this session. Open buys reserve cash at the limit. Open sells reserve shares.</p>${button('dismiss','Back to ticket','primary')}`);break;
 case 'account':endPlayback();page='portfolio';tab='Positions';render();break;
 case 'page':
   if(pending&&arg==='flow'){receiptDialog();break}
   endPlayback();page=arg;step=0;render();break;
 case 'stock':select(Number(arg),false);break;
 case 'focus':select(Number(arg),true);break;
 case 'interval':interval=Number(arg);if(barsFor(active).length<20)ma=false;renderChart();break;
 case 'plot':plotType=arg;renderChart();break;
 case 'average':ma=!ma;
   if(ma&&barsFor(active).length<20){ma=false;toast('MA 20 needs 20 bars. Choose a shorter interval.')}
   renderChart();break;
 case 'expand':$('chartPanel').classList.toggle('expanded');renderChart();break;
 case 'book':bookView=arg;renderBook();break;
 case 'price':case 'qty':edit(act,Number(arg));break;
 case 'plus':case 'minus':move(arg,act==='plus'?1:-1);break;
 case 'side':side=arg;price=best();renderTicket();break;
 case 'confirm':if(!expired())sendOrder(newTicket());break;
 case 'retry':if(pending)sendOrder(pending);break;
 case 'amend':beginAmend(Number(arg),Number(id));break;
 case 'amendOption':case 'confirmAmend':changeAmend(act,Number(arg));break;
 case 'cancel':{
   if(!ready){sessionWarning('Refresh required');break}
   if(pending){receiptDialog();break}
   const i=indexOf(Number(id)),o=activeOrders().find(o=>o.instrument_id===Number(id)&&o.order_id===Number(arg));
   if(!o)return;
   dialog('Cancel open order?',line('Instrument',stocks[i].symbol)+line('Remaining',fmt(o.remaining)+' shares')+line('Limit',money(o.price_ticks))+button('confirmCancel:'+arg+':'+i,'Cancel order','primary sell'));break;
 }
 case 'confirmCancel':sendOrder(newTicket('CANCEL',Number(arg),Number(id)));break;
 case 'checkPending':endPlayback();render();receiptDialog();break;
 case 'halt':{
   if(offline||!ready||pending||page==='drill'||page==='replay')break;
   if(cursor){endPlayback();render()}
   dialog('Halt trading?',line('Scope','All practice symbols')+line('Orders to cancel',fmt(activeOrders().length))+
    line('Cash to release',money(state.account.held_minor))+line('Shares to release',fmt(total(state.account.reserved)))+
    '<p>This locks the current session and cancels every working remainder together. Existing fills stay booked. Trading requires a new session.</p>'+
    button('confirmHalt:'+state.head,activeOrders().length?'Halt and cancel all':'Halt trading','primary sell')+
    button('dismiss','Keep trading','secondary'));
   break;
 }
 case 'confirmHalt':
   if(!offline&&arg===state.head&&!pending)sendOrder({action:'HALT',head:arg});
   break;
 case 'cancelAll':{
   if(!ready){sessionWarning('Refresh required');break}
   if(pending){receiptDialog();break}
   const n=activeOrders().length;
   if(offline||n<2||n>512)break;
   const instruments=stocks.map((s,i)=>{
    const orders=activeOrders().filter(o=>o.instrument_id===s.id);
    return orders.length?line(s.symbol,fmt(total(orders.map(o=>o.remaining)))+' shares · '+orders.length+' open'):'';
   });
   dialog('Cancel all '+n+' orders?',instruments.join('')+line('Cash to release',money(state.account.held_minor))+
    line('Shares to release',fmt(total(state.account.reserved)))+
    '<p>This cancels every unfilled quantity in this practice account. Executions already booked stay in your history.</p>'+
    button('confirmAll:'+state.head,'Cancel all working orders','primary sell')+button('dismiss','Keep orders','secondary'));
   break;
 }
 case 'confirmAll':
   if(!offline&&arg===state.head&&activeOrders().length>1)sendOrder({action:'CANCEL_ALL',head:arg});
   break;
 case 'trace':case 'traceFill':{
   if(cursor||!['trade','portfolio'].includes(page))return;
   if(!ready){sessionWarning('Refresh required');break}
   if(pending){receiptDialog();break}
   if(act==='trace'){orderDetails(Number(id),Number(arg));break}
   const t=state.trades[Number(arg)];
   if(!t)break;
   const owner=state.order_events?.find(e=>e.kind==='FILL'&&e.instrument_id===t.instrument_id&&e.execution_id===t.id);
   orderDetails(t.instrument_id,owner?.order_id,t.id);
   break;
 }
 case 'tab':tab=arg;render();break;
 case 'restartReplay':
   if(page!=='replay'||step!==4)break;
   step=0;selectedCase=0;resetReplayFeed();renderReplayAction(control);break;
 case 'step':step=Number(arg);renderReplayAction(control);break;
 case 'feed':changeFeed(arg,id);break;
 case 'case':selectedCase=Number(arg);renderReplayAction(control);break;
 case 'askReset':askReset();break;
 case 'reset':reset();break;
 case 'refresh':reset(true);break;
 }
}
document.addEventListener('click',e=>{
 const button=e.target.closest('button[data-do]');
 if(button&&!button.disabled)actions(button.dataset.do,button);
});
document.addEventListener('visibilitychange',()=>{
 if(document.hidden&&page==='flow'){flowDesk.pause();flowDesk.render()}
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&!$('dialog').open&&$('chartPanel').classList.contains('expanded'))actions('expand');
 if(e.ctrlKey||e.metaKey||e.altKey||$('dialog').open||e.target.tagName==='INPUT'||page!=='trade')return;
 if(/^[1-5]$/.test(e.key))select(Number(e.key)-1,false);
 if(e.key==='b'||e.key==='s')actions('side:'+(e.key==='b'?'BUY':'SELL'));
});
render();
$('startup').hidden=true;
if(typeof ResizeObserver!=='undefined')new ResizeObserver(draw).observe($('plot'));
else window.addEventListener('resize',draw);
if(!offline)reset(true);
