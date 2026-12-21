// The review belongs to an identified resting order, independent of the chart.
"use strict";
let amendment=null;

function amendButton(order,cls){
 if(!order.remaining||haltOnly()||(offline&&!data.changes[order.key]))return '';
 return button('amend:'+order.order_id+':'+order.instrument_id,'Amend',cls,
  'Amend '+stocks[indexOf(order.instrument_id)].symbol+' order #'+order.order_id);
}

function offlineReceipt(ticket){
 if(data.choices[ticket.key])return data.choices[ticket.key];
 const original=state.orders.at(-1);
 const choices=data.changes[original?.key]||[];
 if(ticket.action==='AMEND'){
  const choice=choices.find(c=>Object.keys(c.ticket).every(k=>c.ticket[k]===ticket[k]));
  return choice?.result;
 }
 if(ticket.action==='CANCEL'){
  const choice=choices.find(c=>c.result.head===ticket.head&&c.result.decision.order_id===ticket.target_order&&
    c.ticket.instrument_id===ticket.instrument_id&&'cancel-'+c.ticket.key===ticket.key);
  return choice?.cancel;
 }
}

function beginAmend(number,symbol){
 if(!ready)return sessionWarning('Refresh required');
 if(pending)return receiptDialog();
 const old=activeOrders().find(o=>o.order_id===number&&o.instrument_id===symbol);
 if(!old)return;
 const i=indexOf(symbol),options=offline?data.changes[old.key]:null;
 if(offline&&!options)return;
 amendment={old,i,head:state.head,session:state.session_id,options,selection:0};
 const fields=offline?
  `<div class="amend-options">${options.map(({ticket:t},n)=>{
   const title=n===1?(old.side==='BUY'?'Buy at ask':'Sell at bid'):t.qty_units<old.remaining?'Reduce size':'Move limit';
   return toggle('amendOption:'+n,`<b>${title}</b><span>${fmt(t.qty_units)} × ${money(t.price_ticks)}</span>`,!n);
  }).join('')}</div>`:
  `<div class="amend-fields">
    <label>New limit · BDT<input id="amendPrice" autocomplete="off" inputmode="decimal" value="${amount(old.price_ticks).replaceAll(',','')}"></label>
    <label>New open shares<input id="amendQty" autocomplete="off" inputmode="numeric" value="${old.remaining}"></label>
  </div>`;
 dialog('Amend order #'+number,`<div id="amendCard">
  <div class="amend-title">${mark(i)}<b>${stocks[i].symbol}</b><strong class="${old.side==='BUY'?'up':'down'}">${old.side}</strong>
   <span>${fmt(old.filled_units)} of ${fmt(old.qty_units)} filled</span></div>
  ${fields}
  <div id="amendPreview" aria-live="polite"></div>
  <p>Only the unfilled shares change. A new order loses queue priority. Earlier fills stand. If rejected, the original order stays working.</p>
  <button type="button" class="primary" data-do="confirmAmend" id="amendSubmit"></button>
  ${button('dismiss','Keep original order','secondary')}</div>`);
 if(!offline){
  $('amendPrice').oninput=$('amendQty').oninput=previewAmend;
  $('amendPrice').select?.();
 }
 previewAmend();
}

function reviewingAmend(){
 return amendment&&$('dialog').open&&$('amendCard')&&amendment.head===state.head&&amendment.session===state.session_id&&
  !busy&&!pending&&ready&&!cursor&&!state.halted&&!haltOnly()&&(page==='trade'||page==='portfolio');
}

function previewAmend(){
 if(!reviewingAmend())return;
 const {old,i,options,selection}=amendment, buy=old.side==='BUY';
 let px,qty;
 if(offline){
  ({price_ticks:px,qty_units:qty}=options[selection].ticket);
  document.querySelectorAll('.amend-options button').forEach((b,n)=>{
   b.classList.toggle('active',n===selection);b.setAttribute('aria-pressed',String(n===selection));
  });
 }else{
  const parts=/^([0-9]{1,3})(?:\.([0-9]{0,2}))?$/.exec($('amendPrice').value);
  px=parts?Number(parts[1])*100+Number((parts[2]||'').padEnd(2,'0')):0;
  qty=/^[0-9]{1,6}$/.test($('amendQty').value)?Number($('amendQty').value):0;
 }
 const submit=$('amendSubmit'),view=$('amendPreview');
 const invalid=px<minPrice||px>maxPrice||px%tick||qty<lot||qty>maxQty||qty%lot;
 const unchanged=px===old.price_ticks&&qty===old.remaining;
 submit.disabled=!!(invalid||unchanged);
 submit.textContent='Confirm amendment';
 if(submit.disabled){
  view.innerHTML=line('Working now',fmt(old.remaining)+' × '+money(old.price_ticks))+
   `<p>${invalid?'Use a limit of '+money(minPrice)+'–'+money(maxPrice)+' in '+money(tick)+' steps and lots of '+lot+' up to '+fmt(maxQty)+'.':'Change the limit price or the number of shares still to trade.'}</p>`;
  return;
 }
 const hold=(p,n)=>buy?money(p*n):fmt(n)+' shares';
 const row=(label,now,next)=>`<span>${label}</span><span>${now}</span><b>${next}</b>`;
 const prior=old.price_ticks*old.remaining;
 const short=buy?px*qty>funds()+prior:qty>held(i)+old.remaining;
 const crosses=activeOrders().some(o=>o.instrument_id===old.instrument_id&&o.side!==old.side&&
  (buy?o.price_ticks<=px:o.price_ticks>=px));
 let left=qty,cost=0;
 for(const [price,sz] of state.depth[i][buy?'asks':'bids']){
  if(!left||(buy?price>px:price<px))break;
  const take=Math.min(left,sz);
  left-=take;cost+=price*take;
 }
 const warning=crosses?'This price crosses your own order.':short?(buy?'Insufficient buying power.':'Insufficient available shares.'):'';
 if(warning)submit.textContent='Test risk check';
 view.innerHTML=`<div class="amend-grid">
   ${row('','Current','Proposed')+row('Limit',money(old.price_ticks),money(px))+
     row('Open shares',fmt(old.remaining),fmt(qty))+
     row('Reserve',hold(old.price_ticks,old.remaining),hold(px,qty))}
   </div>`+(warning?`<p class="down">${warning} The simulator should reject this change.</p>`:
   line('Estimated fill',fmt(qty-left)+' shares · '+money(cost))+line('Remaining hold',hold(px,left))+
   line('Buying power after',money(funds()+(buy?prior-cost-px*left:cost)),'total'));
 return {price_ticks:px,qty_units:qty};
}

function changeAmend(action,index){
 if(!reviewingAmend())return;
 const {old,options,head}=amendment;
 if(action==='amendOption'){
  if(offline&&Number.isInteger(index)&&options[index]){amendment.selection=index;previewAmend()}
  return;
 }
 const terms=previewAmend();
 if(!terms)return;
 const ticket=offline?options[amendment.selection].ticket:{
  action:'AMEND',key:crypto.randomUUID(),head,side:old.side,target_order:old.order_id,
  instrument_id:old.instrument_id,...terms};
 amendment=null;
 sendOrder(ticket);
}

function checkedAmendment(ticket,result){
 const original=working=>working.orders.find(o=>o.instrument_id===ticket.instrument_id&&o.order_id===ticket.target_order);
 const prior=original(state),old=original(result);
 if(!prior?.remaining||!old||old.filled_units!==prior.filled_units||old.side!==ticket.side)return false;
 if(result.decision.status!=='REPLACED'){
  return !!reasons[result.decision.status]&&old.status===prior.status&&old.price_ticks===prior.price_ticks&&
   old.remaining===prior.remaining&&state.trades.length===result.trades.length&&result.orders.length===state.orders.length;
 }
 const fresh=result.orders[0];
 return fresh.instrument_id===ticket.instrument_id&&fresh.side===ticket.side&&fresh.key===ticket.key&&
  fresh.order_id===result.decision.order_id&&fresh.replaces===old.order_id&&old.replaced_by===fresh.order_id&&
  old.status==='REPLACED'&&old.remaining===0&&fresh.price_ticks===ticket.price_ticks&&
  fresh.qty_units===ticket.qty_units&&fresh.filled_units+fresh.remaining===fresh.qty_units;
}
