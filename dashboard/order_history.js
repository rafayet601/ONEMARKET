"use strict";

// Order numbers are local to an instrument. Execution IDs are opaque.
// The timeline is reconstructed from the last confirmed snapshot only.
function orderTrace(snapshot,instrument,number){
 const check=ok=>{if(!ok)throw Error('Inconsistent order history')};
 const positive=n=>Number.isSafeInteger(n)&&n>0;
 const same=row=>row.instrument_id===instrument;
 const orders=new Map(),fills=new Map();
 for(const order of snapshot.orders.filter(same)){
  check(positive(order.order_id)&&!orders.has(order.order_id));
  orders.set(order.order_id,order);
 }
 const trades=snapshot.trades.filter(same);
 for(const t of trades){
  check(typeof t.id==='string'&&t.id.length>0&&!fills.has(t.id));
  fills.set(t.id,t);
 }
 let first=orders.get(number);
 check(first&&['BUY','SELL'].includes(first.side));
 while(first.replaces!==undefined){
  const previous=orders.get(first.replaces);
  check(previous&&previous.order_id<first.order_id&&previous.replaced_by===first.order_id);
  first=previous;
 }
 const chain=new Map();
 for(let o=first;;){
  check(o.side===first.side&&positive(o.price_ticks)&&positive(o.qty_units));
  chain.set(o.order_id,o);
  if(o.replaced_by===undefined)break;
  const next=orders.get(o.replaced_by);
  check(next&&next.replaces===o.order_id&&next.order_id>o.order_id);
  o=next;
 }
 // A second branch can claim a version without being reachable from it.
 for(const o of orders.values()){
  if(!chain.has(o.order_id))check(!chain.has(o.replaces)&&!chain.has(o.replaced_by));
 }
 const lane=snapshot.order_events.filter(same);
 // Events run oldest first. Match both newest-first lists in reverse.
 const versionsByTime=Array.from(orders.keys());
 let remaining=trades.length,sequence=0;
 if(snapshot.sequence!==undefined)check(positive(snapshot.sequence));
 for(const e of lane){
  check(orders.has(e.order_id)&&positive(e.sequence)&&e.sequence>=sequence);
  check(snapshot.sequence===undefined||e.sequence<=snapshot.sequence);
  sequence=e.sequence;
  if(e.kind==='OPEN'||e.kind==='AMEND'){
   check(versionsByTime.pop()===e.order_id);
   if(e.kind==='OPEN')check(e.replaces===undefined);
   else check(e.replaces===orders.get(e.order_id).replaces&&positive(e.replaces));
  }else if(e.kind==='FILL'){
   check(remaining>0&&e.execution_id===trades[remaining-1].id);
   remaining--;
  }
 }
 check(remaining===0&&versionsByTime.length===0);
 const events=lane.filter(e=>chain.has(e.order_id));
 let current=null,done=0,versions=0,canceled=false;
 let filled=0n,gross=0n;
 for(const e of events){
  check(!canceled);
  const order=chain.get(e.order_id);
  if(e.kind==='OPEN'||e.kind==='AMEND'){
   if(!current)check(e.kind==='OPEN'&&order===first);
   else check(e.kind==='AMEND'&&e.replaces===current.order_id&&order.replaces===current.order_id&&
              current.status==='REPLACED'&&current.remaining===0&&
              done===current.filled_units&&done<current.qty_units);
   current=order;
   versions++;
   done=0;
   continue;
  }
  check(order===current&&done<order.qty_units);
  if(e.kind==='CANCEL'){
   canceled=true;
   continue;
  }
  const t=fills.get(e.execution_id);
  check(e.kind==='FILL'&&t&&t.side===current.side&&positive(t.qty_units)&&positive(t.price_ticks));
  check(current.side==='BUY'?t.price_ticks<=current.price_ticks:t.price_ticks>=current.price_ticks);
  check(t.qty_units<=current.qty_units-done);
  done+=t.qty_units;
  filled+=BigInt(t.qty_units);
  gross+=BigInt(t.price_ticks)*BigInt(t.qty_units);
  fills.delete(e.execution_id);
 }
 check(versions===chain.size&&current&&done===current.filled_units);
 const status=canceled?'CANCELED':done===current.qty_units?'FILLED':done?'PARTIAL':'OPEN';
 check(current.status===status&&current.remaining===(canceled?0:current.qty_units-done));
 const average=filled?(2n*gross+filled)/(2n*filled):null;
 const heldCash=current.side==='BUY'?BigInt(current.remaining)*BigInt(current.price_ticks):0n;
 const heldShares=current.side==='SELL'?BigInt(current.remaining):0n;
 return {current,events,filled,gross,average,heldCash,heldShares,chain};
}

function executionLabel(id){
 return String(id).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
}

function orderDetails(instrument,number,execution=null){
 let result;
 try{
  result=orderTrace(state,instrument,number);
  if(execution!==null&&!result.events.some(e=>e.kind==='FILL'&&e.execution_id===execution))
   throw Error('Missing fill');
 }catch{
  dialog('Order details unavailable','<p>The recorded changes and fills could not be reconciled. Reopen the verified practice session.</p>');
  return;
 }
 const {current,events,filled,gross,average,heldCash,heldShares,chain}=result;
 const i=indexOf(instrument),buy=current.side==='BUY';
 const cash=n=>'৳'+fmt(n/100n)+'.'+String(n%100n).padStart(2,'0');
 const label={OPEN:'Working',FILLED:'Filled',PARTIAL:'Partially filled',CANCELED:'Canceled'}[current.status];
 const fills=new Map(state.trades.filter(t=>t.instrument_id===instrument).map(t=>[t.id,t]));
 const rows=events.map(e=>{
  const o=chain.get(e.order_id),isFill=e.kind==='FILL';
  const selected=execution===null?o.order_id===number&&['OPEN','AMEND'].includes(e.kind):e.execution_id===execution;
  let title,note='',value;
  if(isFill){
   const t=fills.get(e.execution_id);
   title='Filled '+fmt(t.qty_units)+' at '+money(t.price_ticks);
   note=executionLabel(t.id);
   value=cash(BigInt(t.qty_units)*BigInt(t.price_ticks));
  }else if(e.kind==='CANCEL'){
   title='Canceled remainder';
   value=fmt(o.qty_units-o.filled_units)+' shares';
  }else{
   title=e.kind==='OPEN'?'Limit order accepted':'Replaced #'+e.replaces;
   value=fmt(o.qty_units)+' at '+money(o.price_ticks);
   if(e.kind==='AMEND')note='New queue priority';
  }
  return `<li class="trace-event ${isFill?'execution':''}"${selected?' aria-current="true"':''}>
   <div><small>Receipt ${e.sequence} · #${o.order_id}</small><b>${title}</b>${note?'<small>'+note+'</small>':''}</div>
   <strong>${value}</strong></li>`;
 }).join('');
 const stat=(name,value)=>`<div><small>${name}</small><strong>${value}</strong></div>`;
 dialog('Order details',`<section id="orderTrace" aria-label="Practice order history">
  <div class="trace-header"><span class="row">${mark(i)}<b>${stocks[i].symbol}</b><span class="${buy?'up':'down'}">${buy?'Buy':'Sell'}</span></span>
   <span class="trace-status">#${current.order_id} · ${label}</span></div>
  <div class="trace-metrics">
    ${stat('Shares filled',fmt(filled))}${stat('Avg. fill price',average===null?'—':cash(average))}
    ${stat('Gross value',cash(gross))}${stat(buy?'Cash held':'Shares held',buy?cash(heldCash):fmt(heldShares))}
  </div>
  <div class="trace-summary"><b>Order history</b><small>${fmt(current.remaining)} shares working</small></div>
  <ol class="trace-events" tabindex="0" aria-label="Order changes and fills">${rows}</ol>
  <details><summary>SIM receipt · ${data.market.date}</summary><small>Session head · SHA-256</small>
   <div class="hash">${executionLabel(state.head)}</div></details>
 </section>`);
 const item=$('dialog').querySelector?.('[aria-current="true"]');
 if(item)item.scrollIntoView({block:'nearest'});
}
