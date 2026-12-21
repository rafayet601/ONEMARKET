"use strict";

// The drill uses a separate one-instrument ledger. Navigation can only move
// through archived receipts. It never modifies or submits the practice ticket.
let drillIndex=0,drillReceiptIndex=null;
const drillTitles={
 OPEN:'Opening book', BUY:'Bid posted', PARTIAL:'Partial fill', CANCEL:'Balance canceled',
 SELL:'Shares sold', REJECT:'Order rejected', CLOSE:'Book closed'
};
function drillDepth(snapshot){
 const {asks,bids}=snapshot.depth[0];
 const open=snapshot.orders.filter(o=>o.remaining>0);
 const max=Math.max(...asks.concat(bids).map(r=>r[1]));
 function side(rows,ask){
  const levels=rows.slice(0,4).map(([px,q])=>{
   const mine=total(open.filter(o=>o.price_ticks===px).map(o=>o.remaining));
   return `<div class="depthrow" style="--bar:${q*100/max}%;--fill:var(--bg-${ask?'down':'up'})">
    <span class="${ask?'down':'up'}">${amount(px)}</span><span>${fmt(q)}</span>
    <span class="${mine?'up':''}">${mine?fmt(mine):'—'}</span></div>`;
  });
  return (ask?levels.reverse():levels).join('');
 }
 return `<article class="panel drill-depth"><div class="sectionhead"><h2>Market depth</h2><small>Top 4</small></div>
   <div class="depthrow caption"><span>Price</span><span>Shares</span><span>Yours</span></div>
   ${side(asks,true)}<div class="spread">${line('Spread',money(asks[0][0]-bids[0][0]))}</div>${side(bids,false)}</article>`;
}
function changeDrillReceipt(target){
 const {steps,timeline}=data.drill;
 if(steps[drillIndex].action!=='CLOSE')return;
 const current=drillReceiptIndex??timeline.length-1;
 const next=target==='prev'?current-1:target==='next'?current+1:/^\d+$/.test(target)?Number(target):-1;
 if(!timeline[next])return;
 const expanded=$('receiptHashes').open;
 drillReceiptIndex=next;
 render();
 $('receiptHashes').open=expanded;
 // Restore keyboard focus after rebuilding the view. At either endpoint
 // the disabled arrow can no longer receive focus, so select its stage.
 const arrow=target==='prev'||target==='next'?$('receipt-'+target):null;
 const focus=arrow&&!arrow.disabled?arrow:$('receipt-'+next);
 focus.focus?.({preventScroll:true});
}
function drillSettlement(drill,activity){
 const {symbol,timeline,steps}=drill;
 const index=drillReceiptIndex??timeline.length-1;
 const {sequence,head,projection}=timeline[index];
 const {ledger,as_of,scenario_hash}=projection.state;
 const p=ledger.positions.find(p=>p.account==='TRADER'),holding=p.holdings[0];
 const opening=steps[0].snapshot.account;
 const stages=[
  ['Trade date','Trade','Both trades are booked. Settlement is pending until the due date and requires both cash and securities confirmations.'],
  ['Cash confirmed','Cash','Both cash confirmations arrived. The missing securities confirmations leave two open exceptions.'],
  ['Duplicate cash','Repeat','The same cash confirmation arrived again. The balances and ledger hash are unchanged from stage 2.'],
  ['Buy settled','Buy','The purchase now has both confirmations. The sale still needs its securities confirmation.'],
  ['Sale settled','Sale','Both trades have matching cash and securities confirmations. Settled balances now match the trade-date position.']
 ];
 const controls=stages.map(([name,short],n)=>`<button type="button" data-do="drill:receipt:${n}" id="receipt-${n}"
   aria-label="Stage ${n+1} of ${stages.length}, ${name}" aria-pressed="${n===index}" aria-controls="receiptLedger"
   ${n===index?'aria-describedby="receiptMessage"':''}>
   <span class="receipt-number">${n+1}</span><span class="receipt-long">${name}</span><span class="receipt-short">${short}</span></button>`).join('');
 function arrow(previous){
  const key=previous?'prev':'next',disabled=previous?index===0:index===timeline.length-1;
  return `<button type="button" id="receipt-${key}" data-do="drill:receipt:${key}" class="icon ${previous?'previous':''}"
   aria-label="${previous?'Previous':'Next'} receipt" ${disabled?'disabled':''}>${icon('arrow')}</button>`;
 }
 function obligation(o){
  const side=o.buyer==='TRADER'?'Buy':'Sell';
  const status={PENDING:'Pending',EXCEPTION:'Open exception',SETTLED:'Settled'}[o.status];
  const tone=o.status==='EXCEPTION'?'down':o.status==='SETTLED'?'up':'';
  const leg=(label,v)=>line(label,v==='READY'?'Confirmed':'Missing',v==='READY'?'up':tone);
  return `<section class="receipt-trade"><div class="flex"><h3>${side} ${fmt(o.trade.qty_units)} ${symbol}</h3>
    <span class="receipt-status ${tone}">${status}</span></div>
    <small>${o.trade.trade_id}</small>
    <div class="receipt-value"><strong>${money(o.cash_minor)}</strong><small>at ${money(o.trade.price_ticks)} per share</small></div>
    ${line('Due date',o.due_date)}${leg('Cash leg',o.bank_stub)}${leg('Securities leg',o.depository_stub)}</section>`;
 }
 const hashes=[['Receipt',head],['Ledger state',projection.state_hash],['Confirmations',scenario_hash]];
 return `<div class="flex heading">
    <div><h1>Gross settlement</h1><small>Desk drill · Separate ${symbol} account</small></div>
    ${button('drill:0',icon('reset',15)+' Restart','secondary')}</div>
  <article class="panel receipt-control below">
    <div class="sectionhead"><h2>Receipt timeline</h2>
     <div class="row">${arrow(true)}<small>${sequence} of ${timeline.length}</small>${arrow(false)}</div></div>
    <div class="receipt-stages" role="group" aria-label="Recorded settlement stages">${controls}</div>
    <p id="receiptMessage" role="status"><b>${stages[index][0]} · ${as_of}</b> ${stages[index][2]}</p>
  </article>
  <div id="receiptLedger">
   <div class="summary receipt-balances">
    ${metric('Trade-date cash',money(p.trade_cash_minor))}${metric('Settled cash',money(p.settled_cash_minor),'up')}
    ${metric('Trade-date shares',fmt(holding.trade_qty_units))}${metric('Settled shares',fmt(holding.settled_qty_units),'up')}
   </div>
   <div class="drill-grid receipt-grid below">
    <article class="panel">
     <div class="sectionhead"><h2>Settlement receipts</h2><small>${symbol} · BDT</small></div>
     <div class="receipt-counts">${line('Settled trades',ledger.settled)}${line('Pending',ledger.pending)}
       ${line('Open exceptions',ledger.exceptions.length,ledger.exceptions.length?'down':'')}
       ${line('Reconciliation',ledger.reconciled?'Matched':'Mismatch',ledger.reconciled?'up':'down')}</div>
     <div class="receipt-trades">${ledger.obligations.map(obligation).join('')}</div>
     <details id="receiptHashes"><summary>Revision #${sequence} · SHA-256 <code>${head.slice(0,12)}…</code></summary>
       ${hashes.map(([label,value])=>`<div><small>${label}</small><div class="hash">${value}</div></div>`).join('')}
     </details>
    </article>
    <article class="panel"><div class="sectionhead"><h2>Trading activity</h2><small>Step ${steps.length} of ${steps.length}</small></div>
     <ol class="activity">${activity}</ol>
     <div class="receipt-deltas">
      ${line('Net cash · BDT',signed(p.trade_cash_minor-opening.cash_minor))}
      ${line('Net shares',signed(holding.trade_qty_units-opening.shares[0],fmt))}
     </div>
     <div class="lesson-actions">
      ${button('drill:'+(steps.length-2),icon('arrow'),'secondary previous','Previous step')}
      ${button('drill:0','Replay from open'+icon('arrow',15),'primary')}</div>
    </article>
   </div>
  </div>`;
}
function drillView(drill,i){
 const {steps,symbol}=drill;
 const {action,snapshot:s}=steps[i],next=steps[i+1];
 const a=s.account,free=a.cash_minor-a.held_minor,working=s.orders.find(o=>o.remaining>0);
 const trade=s.trades[0];
 const nextPrice=next?.price, nextQty=next?.qty;
 const intro={
  OPEN:'Place a bid inside the spread. Your limit is below the best ask, so the order will wait for a seller.',
  BUY:'The bid is now first in the book. A seller arrives with fewer shares than you requested.',
  PARTIAL:'A seller traded against your bid. Only the unfilled shares can be canceled.',
  CANCEL:'The hold is released. Sell part of your position at the best available bid.',
  SELL:'The sale returned cash. Test an order whose maximum cost exceeds the available balance.',
  REJECT:'Risk checks stopped the purchase. Close the book and reconcile the two executions against their settlement receipts.'
 };
 const labels={BUY:'Place limit buy',PARTIAL:'Process incoming sell',CANCEL:'Cancel remaining shares',
   SELL:'Sell at the bid',REJECT:'Test buying power',CLOSE:'Close and settle'};
 function orderDetails(){
  if(next.action==='CANCEL'){
   return line('Your order','#'+working.order_id)+line('Remaining',fmt(working.remaining)+' shares')+line('Cash to release',money(a.held_minor));
  }
  if(next.action==='CLOSE'){
   return line('Risk decision',reasons[s.rejections[0].status],'down')+line('New shares',0)+line('New cash held',money(0));
  }
  const sell=next.action==='SELL'||next.action==='PARTIAL';
  return line('Side',sell?'Sell':'Buy',sell?'down':'up')+line('Quantity',fmt(nextQty)+' shares')+
   line('Limit price',money(nextPrice))+line('Order value',money(nextPrice*nextQty));
 }
 const progress=steps.map((r,n)=>`<div class="${n<i?'passed':n===i?'current':''}" title="${drillTitles[r.action]}"></div>`).join('');
 const activity=steps.slice(0,i+1).map(({action,snapshot,qty,price},n)=>{
  const detail=action==='OPEN'?'16 resting quotes':action==='CLOSE'?'0 open orders':
   action==='CANCEL'?money(steps[n-1].snapshot.account.held_minor)+' released':
   action==='REJECT'?reasons[snapshot.rejections[0].status]:fmt(qty)+' @ '+amount(price);
  return `<li><span class="stamp">${String(n+1).padStart(2,'0')}</span><b>${drillTitles[action]}</b><small>${detail}</small></li>`;
 }).reverse().join('');
 if(action==='CLOSE')return drillSettlement(drill,activity);
 const view=s.orders.length?table(['Order','Side','Limit','Shares','Executed','Open','Canceled','Status'],s.orders.map(o=>[
   '#'+o.order_id,o.side,money(o.price_ticks),fmt(o.qty_units),fmt(o.filled_units),fmt(o.remaining),fmt(o.qty_units-o.filled_units-o.remaining),o.status])):
   '<div class="empty">Place the first bid to start the order history.</div>';
 return `<div class="flex heading">
  <div><h1>Order lifecycle</h1><small>Guided replay · Separate ${symbol} account</small></div>
  ${button('drill:0',icon('reset',15)+' Restart','secondary')}</div>
  <div class="summary">${metric('Buying power',money(free),'up')}${metric('Cash on hold',money(a.held_minor))}
  ${metric(symbol+' shares',fmt(a.shares[0]))}${metric('Last execution',trade?money(trade.price_ticks):'—')}</div>
  <div class="drill-grid below">
    <article class="panel lesson"><div class="sectionhead"><h2>${drillTitles[action]}</h2><small>Step ${i+1} of ${steps.length}</small></div>
     <div class="lesson-body"><div class="progress">${progress}</div><p aria-live="polite">${intro[action]}</p>
     <div class="lesson-order">${orderDetails()}</div>
     <div class="lesson-actions">${i?button('drill:'+(i-1),icon('arrow'),'secondary previous','Previous step'):''}
     ${button('drill:'+(i+1),labels[next.action]+icon('arrow',15),'primary'+(next.action==='SELL'?' sell':''))}</div>
     </div></article>
    ${drillDepth(s)}
    <article class="panel"><div class="sectionhead"><h2>Activity</h2><small>Newest first</small></div><ol class="activity">${activity}</ol></article>
  </div>
  <article class="panel below"><div class="sectionhead"><h2>Order history</h2><small>${symbol} · BDT</small></div>${view}</article>
  <details class="detail"><summary>Simulator receipt · SHA-256</summary>
  <div class="hash">${s.head}</div></details>`;
}
