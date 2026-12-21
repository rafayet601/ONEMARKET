// Verified historical states from the independent order book reconstructor.
// This view never updates the practice portfolio or calls the order endpoint.
"use strict";
let feedSeq, feedPhase;
function resetReplayFeed(){
 feedSeq=4;
 feedPhase='history';
}
resetReplayFeed();
const feedFrozen=()=>feedPhase==='gap'||feedPhase==='late';

function changeFeed(action,value){
 if(page!=='replay'||step!==1)return;
 const {frames,gaps}=data.recovery;
 if(action==='recover'&&feedFrozen()){
  feedSeq=frames.length;
  feedPhase='recovered';
 }else if(action==='late'&&feedPhase==='gap'&&gaps[feedSeq-1].late){
  feedPhase='late';
 }else if(action==='drop'&&!feedFrozen()&&feedSeq<frames.length){
  feedPhase='gap';
 }else if(action==='seek'&&!feedFrozen()){
  const n=Number(value);
  if(!Number.isInteger(n)||n<1||n>frames.length)return;
  feedSeq=n;
  feedPhase='history';
 }else return;
 render();
 // Keep keyboard focus inside this card after its DOM is replaced.
 const card=$('replay');
 if(card.querySelector){
  const selector=feedFrozen()?'.feed-fault button':'.sequence-track [aria-current="step"]';
  card.querySelector(selector)?.focus({preventScroll:true});
 }
}

function feedBook(frame){
 const sides=[frame.bids,frame.asks];
 const max=Math.max(1,...sides.flat().map(row=>row[1]));
 const ladder=(levels,side,color)=>`<section>
  <div class="flex"><strong class="${color}">${side} · BDT</strong><small>Shares</small></div>
  ${levels.length?levels.map(([p,q])=>
    `<div class="level ${color}" style="--depth:${100*q/max}%"><span>${amount(p)}</span><b>${fmt(q)}</b></div>`
  ).join(''):`<div class="empty-level">No ${side.toLowerCase()}</div>`}</section>`;
 return `<div class="feed-book">${ladder(frame.bids,'Bids','up')}${ladder(frame.asks,'Asks','down')}</div>`;
}

function feedStatus(event,trace){
 const {frames,checkpoint}=data.recovery, end=feedSeq===frames.length;
 if(feedFrozen()){
  const late=feedPhase==='late', tail=trace.detected_at===null;
  const why=late?`Update #${trace.missing} arrived late. The reader now expects #${trace.late.next}, but the gap remains flagged.`:
    tail?`The stream ended without CLOSE at #${trace.missing}. The last book cannot confirm the end of the session.`:
    `Expected #${trace.missing}. Received #${trace.detected_at} on reconnect. The reader buffered ${trace.detected.buffered} update.`;
  return `<div class="feed-fault"><div role="status"><strong class="down">${late?'Still invalid':'Feed gap'} · Depth frozen at #${feedSeq}</strong>
   <p>${why}</p><small>The queue held ${feedSeq} of ${frames.length} updates and refused ${trace.refused}. The other reader finished.</small></div>
   <div class="feed-actions">${!late&&!tail?button('feed:late','Deliver late update','secondary'):''}
   ${button('feed:recover','Recover from #'+checkpoint,'primary')}</div></div>`;
 }
 if(end){
  const recovered=feedPhase==='recovered';
  return `<div class="feed-fault"><div role="status"><strong class="up">${recovered?'Recovery verified':'Session closed'} · #${feedSeq}</strong>
    <p>${recovered?`A fresh reader loaded checkpoint #${checkpoint} and replayed ${frames.length-checkpoint} updates. Its final book matches the uninterrupted reader.`:
      'The final book matches the verified reference. Start again to inspect the earlier quotes.'}</p>
    <small>Historical data only · Trading disabled in replay</small></div>
    ${button('feed:seek:1',icon('reset',15)+' Restart','secondary')}</div>`;
 }
 return `<div class="feed-fault"><div role="status"><strong>Update #${feedSeq} · ${event.kind} ${event.side}</strong>
  <p>${fmt(event.qty_units)} shares at ${money(event.price_ticks)} · ${event.time} UTC</p>
  <small>Pause one reader until the queue fills. Update #${feedSeq+1} will be lost.</small></div>
  ${button('feed:drop','Simulate feed gap','batch-cancel')}</div>`;
}

function feedView(){
 const {frames,gaps}=data.recovery, ticks=journey.trading.ticks;
 const frame=frames[feedSeq-1], gap=gaps[feedSeq-1], frozen=feedFrozen();
 const action=(seq,text,label)=>`<button type="button" class="icon" data-do="feed:seek:${seq}" aria-label="${label}"
  ${frozen||seq<1||seq>frames.length?'disabled':''}>${text}</button>`;
 const track=frames.map((_,i)=>{
   const seq=i+1, lost=frozen&&seq===gap.missing, here=seq===feedSeq;
   const label=lost?`Missing update ${seq}`:`Update ${seq}`;
   return `<button type="button" class="${lost?'lost':here?'current':seq<feedSeq?'seen':''}" aria-label="${label}" title="${label}"
     data-do="feed:seek:${seq}" ${here?'aria-current="step"':''} ${frozen?'disabled':''}><i></i></button>`;
 }).join('');
 const head=`<div class="feed-head flex"><div><small>Reference book · ${journey.instrument_id}</small><h2>Market data replay</h2></div>
   <div class="row">${action(feedSeq-1,'<span class="prev">'+icon('chev')+'</span>','Previous update')}
    <strong>${feedSeq} / ${frames.length}</strong>${action(feedSeq+1,icon('chev'),'Next update')}</div></div>`;
 return `<article class="panel below feed-panel ${frozen?'frozen':''}">${head}
   <div class="sequence-track" role="group" aria-label="Select market update">${track}</div>
   <div class="feed-columns">${feedBook(frame)}${feedStatus(ticks[feedSeq-1],gap)}</div></article>`;
}
