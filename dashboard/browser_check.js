// Browser-only acceptance harness. Loaded by a temporary local test document.
// Build output does not include this script, an automation endpoint, or flags.
"use strict";
function assertDesk(ok,reason){
 if(!ok)throw new Error(reason);
}
function verifyDesk(frame){
 const doc=frame.contentDocument;
 const el=selector=>doc.querySelector(selector);
 const press=(value,container='')=>{
  const control=el(container+' [data-do="'+value+'"]');
  assertDesk(control&&control.getClientRects().length&&!control.disabled,'inactive '+value);
  control.click();
 };
 const fits=selector=>{
  const box=el(selector);
  assertDesk(box.clientWidth>0&&box.scrollWidth<=box.clientWidth+1,'overflow '+selector);
 };
 const checkPage=()=>{
  assertDesk(doc.documentElement.scrollWidth<=frame.clientWidth+1,'document overflow');
  fits('header .bar');fits('nav');
 };
 assertDesk(el('#startup').hidden&&!el('#trade').hidden,'app startup');
 assertDesk(el('#watch').children.length===5,'watchlist');
 assertDesk(el('#plot svg')?.getBoundingClientRect().height>=200,'chart layout');
 assertDesk(el('#plot').querySelectorAll('rect').length>=180,'candles and volume');
 for(const selector of ['#chartPanel','#chartActions','#ticket','#book','#quote','#ticketForm'])fits(selector);
 checkPage();
 press('qty:100','#ticket');
 assertDesk(el('#total').textContent==='৳12,845.00','ticket total');
 el('#submit').click();
 assertDesk(el('dialog').open&&el('dialog').innerText.includes('80 shares'),'confirmation');
 press('confirm','dialog');
 assertDesk(el('#holdings').innerText.includes('PARTIAL'),'partial fill');
 press('rewind','#chartActions');
 assertDesk(el('#timeline')&&!el('#ticketForm'),'playback lock');
 press('page:portfolio');
 fits('.allocation');fits('.weights');fits('.working');
 assertDesk(doc.querySelectorAll('.weight').length===6&&el('.working').innerText.includes('2,569.00'),'working exposure');
 press('cancel:17:123456','#portfolio');press('confirmCancel:17:0','dialog');
 assertDesk(el('#portfolio').innerText.includes('CANCELED')&&el('#portfolio').innerText.includes('14,724.00'),'cancel receipt');
 checkPage();
 press('page:trade');press('askReset','#ticket');press('reset','dialog');
 press('qty:100','#ticket');el('#submit').click();press('confirm','dialog');
 press('amend:17:123456','#ticket');
 assertDesk(el('dialog').open&&el('#amendCard').innerText.includes('2,569.00'),'amend original');
 fits('dialog');fits('#amendCard');fits('.amend-grid');fits('.amend-options');
 press('amendOption:1','dialog');
 assertDesk(el('#amendPreview').innerText.includes('12,154.00'),'amend before confirmation');
 press('confirmAmend','dialog');
 assertDesk(el('#ticket').innerText.includes('12,154.00')&&el('#ticket').innerText.includes('80 filled'),'amend receipt');
 fits('#ticket');checkPage();
 press('tab:History','#holdings');
 assertDesk(el('#holdings').innerText.includes('REPLACED → #19'),'order chain');
 const origin=el('#holdings [data-do="trace:17:123456"]');
 origin.focus();
 press('trace:17:123456','#holdings');
 const trace=el('#orderTrace');
 assertDesk(el('dialog').open&&trace.innerText.includes('128.46')&&trace.innerText.includes('12,846.00'),'weighted fill price');
 assertDesk(trace.querySelectorAll('.trace-event').length===4&&trace.innerText.includes('Replaced #17'),'amended order history');
 for(const selector of ['dialog','#orderTrace','.trace-header','.trace-metrics','.trace-events'])fits(selector);
 trace.querySelector('summary').click();fits('#orderTrace details');
 press('dismiss','dialog');
 assertDesk(doc.activeElement===origin,'order history restored focus');
 press('tab:Fills','#holdings');
 press('traceFill:1','#holdings');
 assertDesk(el('.trace-event[aria-current]').innerText.includes('C-123456-17-1'),'exact selected fill');
 press('dismiss','dialog');
 press('tab:History','#holdings');
 const savedHistory=el('#holdings').innerHTML;
 press('page:flow');
 const checkFlow=(hasTrades=true)=>{
  checkPage();
  for(const selector of ['.flow-controls','.flow-buttons','.flow-grid','.flow-ticket','.flow-body','.flow-ladder','.flow-market','.flow-tape'])fits(selector);
  if(hasTrades){
   assertDesk(el('.flow-tape table')&&el('.flow-tape tbody tr'),'tape prints');
   fits('.flow-tape .scroll');
  }else assertDesk(el('.flow-tape .note')&&!el('.flow-tape table'),'empty tape');
 };
 checkFlow(false);
 press('flow:entry:IMPROVE','#flow');press('flow:submit','#flow');press('flow:play','#flow');
 press('flow:view:quotes','#flow');
 for(let i=2;i<=5;i++)press('flow:next','#flow');
 assertDesk(el('.flow-ticket').innerText.includes('50 open')&&el('.flow-mine'),'working queue');
 checkFlow();fits('.flow-decision');
 press('flow:choose:REPLACE','#flow');press('flow:play','#flow');
 assertDesk(el('.flow-ticket').innerText.includes('#17 → #23')&&el('.flow-balance').innerText.includes('12,156.50'),'flow replacement');
 for(let i=7;i<=17;i++)press('flow:next','#flow');
 assertDesk(doc.querySelectorAll('.flow-comparison tbody tr').length===7,'execution comparison');
 checkFlow();
 press('flow:reset','#flow');press('flow:side:SELL','#flow');press('flow:entry:JOIN','#flow');
 press('flow:submit','#flow');press('flow:play','#flow');
 for(let i=2;i<=5;i++)press('flow:next','#flow');
 press('flow:choose:CANCEL','#flow');press('flow:play','#flow');
 assertDesk(el('.flow-balance').lastElementChild.innerText.includes('100'),'sell hold released');
 checkFlow();
 press('page:trade');
 assertDesk(el('#holdings').innerText.includes('REPLACED → #19'),'flow account isolation');
 assertDesk(el('#holdings').innerHTML===savedHistory,'order history changed during flow');
 press('page:drill');
 for(let i=1;i<=6;i++){
  press('drill:'+i,'#drill');
  checkPage();fits('.lesson-actions');fits('.drill-grid');
 }
 assertDesk(el('#drill').innerText.includes('21,146.50')&&el('#drill').innerText.includes('C-123456-20-1'),'gross ledger');
 const receipt=stage=>press('drill:receipt:'+stage,'#drill');
 const hashes=()=>Array.from(doc.querySelectorAll('#receiptHashes .hash'),e=>e.textContent);
 const checkReceipt=(index,cash,shares,counts)=>{
  checkPage();
  for(const selector of ['.receipt-control .sectionhead','.receipt-stages','.receipt-balances','.receipt-grid',
                         '.receipt-trades','#receiptLedger','#receiptHashes'])fits(selector);
  for(const box of doc.querySelectorAll('.receipt-stages button,.receipt-trade,.receipt-balances .metric,.receipt-counts .line')){
   assertDesk(box.clientWidth>0&&box.scrollWidth<=box.clientWidth+1,'clipped '+box.className);
  }
  const buttons=Array.from(doc.querySelectorAll('.receipt-stages button'));
  assertDesk(buttons.length===5&&buttons.every((b,i)=>b.getAttribute('aria-pressed')===String(i===index)),'selected receipt stage');
  assertDesk(el('#receipt-prev').disabled===(index===0)&&el('#receipt-next').disabled===(index===4),'receipt endpoints');
  const values=Array.from(doc.querySelectorAll('.receipt-balances strong'),e=>e.textContent);
  assertDesk(values.join('|')===['৳21,146.50',cash,'130',shares].join('|'),'settled balances');
  assertDesk(Array.from(doc.querySelectorAll('.receipt-counts b'),e=>e.textContent).join('|')===counts+'|Matched','settlement status');
 };
 const finalReceipt=()=>checkReceipt(4,'৳21,146.50','130','2|0|0');
 finalReceipt();
 receipt(0);checkReceipt(0,'৳25,000.00','100','0|2|0');
 assertDesk(doc.activeElement===el('#receipt-0'),'receipt keyboard focus');
 el('#receiptHashes summary').click();
 receipt('next');checkReceipt(1,'৳25,000.00','100','0|0|2');
 const before=hashes();
 receipt('next');checkReceipt(2,'৳25,000.00','100','0|0|2');
 const after=hashes();
 assertDesk(el('#receiptHashes').open&&before.length===3&&before[0]!==after[0]&&before[1]===after[1]&&before[2]===after[2],
            'duplicate delivery changed the ledger');
 assertDesk(el('#receiptMessage').innerText.includes('unchanged'),'duplicate explanation');
 receipt(3);checkReceipt(3,'৳17,296.00','160','1|0|1');
 receipt('next');finalReceipt();
 assertDesk(doc.activeElement===el('#receipt-4'),'focus after disabled arrow');
 receipt('prev');checkReceipt(3,'৳17,296.00','160','1|0|1');
 press('drill:0','#drill');
 assertDesk(!el('#receiptLedger')&&el('.lesson').innerText.includes('Opening book'),'restart from prior settlement');
 for(let i=1;i<=6;i++)press('drill:'+i,'#drill');
 finalReceipt();
 press('page:trade');
 assertDesk(el('#holdings').innerText.includes('REPLACED → #19'),'settlement account isolation');
 press('page:replay');
 const replayControl=(group,action,after=action)=>{
  const container='#replay '+group;
  const control=value=>el(container+' [data-do="'+value+'"]');
  control(action).focus();
  press(action,container);
  assertDesk(doc.activeElement===control(after),'replay focus after '+group+' '+action);
 };
 const replayMetrics=()=>Array.from(doc.querySelectorAll('#replay .metric strong'),e=>e.textContent).join('|');
 const executionIds=()=>Array.from(doc.querySelectorAll('#replay tbody tr'),r=>r.cells[0].textContent).join('|');
 const checkTrades=()=>{
  checkPage();
  assertDesk(replayMetrics()==='123456|2|70|৳710.00'&&executionIds()==='SIM-3|SIM-7','reference executions');
 };
 checkTrades();
 press('info','header');
 assertDesk(el('dialog').open&&el('dialog').innerText.includes('600 s')&&
            el('dialog').innerText.includes('English · Bengali'),'reference access and filing');
 fits('dialog');press('dismiss','dialog');
 replayControl('.steps','step:1');
 el('#theme').focus();press('theme');
 assertDesk(doc.activeElement===el('#theme'),'replay took theme focus');
 press('theme');
 const checkFeed=()=>{
  checkPage();
  for(const selector of ['.feed-panel','.feed-columns','.feed-book','.feed-fault','.sequence-track'])fits(selector);
 };
 checkFeed();press('feed:drop','#replay');checkFeed();
 assertDesk(doc.activeElement===el('.feed-fault [data-do="feed:late"]'),'gap action focus');
 assertDesk(el('.feed-fault').innerText.includes('Depth frozen at #4'),'gap alert');
 assertDesk(el('.sequence-track [data-do="feed:seek:5"]').disabled,'gap seek lock');
 press('feed:late','#replay');checkFeed();
 assertDesk(el('.feed-fault').innerText.includes('Still invalid'),'late update');
 press('feed:recover','#replay');checkFeed();
 assertDesk(doc.activeElement===el('.sequence-track [aria-current="step"]'),'recovered feed focus');
 assertDesk(el('.feed-fault').innerText.includes('Recovery verified'),'checkpoint recovery');
 press('feed:seek:20','#replay');press('feed:drop','#replay');checkFeed();
 assertDesk(el('.feed-fault').innerText.includes('without CLOSE'),'missing close');
 press('feed:recover','#replay');
 const checkClose=()=>{
  assertDesk(replayMetrics().endsWith('|51|21|12|2'),'exchange close');
  replayControl('.heading','step:2','step:3');checkPage();
  assertDesk(replayMetrics()==='৳1,010.00|৳410.00|60|৳0.00','reference client');
  replayControl('.steps','step:3');checkPage();
  assertDesk(el('#replay [data-do="case:0"]').getAttribute('aria-pressed')==='true','first review case');
  replayControl('.chips','case:3');
  assertDesk(doc.querySelectorAll('#replay tbody tr').length===8,'last case evidence');
  replayControl('.heading','step:4','restartReplay');checkPage();
  assertDesk(replayMetrics()==='2|0|0|৳710.00'&&executionIds()==='SIM-3|SIM-7'&&
             el('#replay').textContent.includes('60 shares · ৳410.00'),'reference ledger');
 };
 checkClose();
 replayControl('.heading','restartReplay','step:1');checkTrades();
 replayControl('.heading','step:1','step:2');checkFeed();
 assertDesk(el('.feed-fault').innerText.includes('Update #4 '),'fresh exchange replay');
 press('feed:seek:21','#replay');checkClose();
 press('page:trade');press('theme');
 assertDesk(el('#holdings').innerHTML===savedHistory,'replay restart left practice unchanged');
 assertDesk(doc.body.classList.contains('light'),'light theme');
}
async function verifyRetained(frame){
 const doc=frame.contentDocument;
 const el=selector=>doc.querySelector(selector);
 function fits(selector){
  const box=el(selector);
  assertDesk(box.clientWidth>0&&box.scrollWidth<=box.clientWidth+1,'overflow '+selector);
 }
 const session=el('#session');
 assertDesk(session.innerText.includes('Receipt #2')&&el('#holdings').innerText.includes('PARTIAL'),'recovered bid');
 fits('html');fits('#session');fits('#ticket');
 el('#holdings [data-do="amend:17:123456"]').click();
 fits('dialog');fits('.amend-fields');fits('#amendCard');
 assertDesk(el('#amendSubmit').disabled,'unchanged amendment');
 el('#amendPrice').value='128.50';el('#amendPrice').oninput();
 assertDesk(!el('#amendSubmit').disabled&&el('#amendPreview').innerText.includes('12,154.00'),'custom reprice review');
 el('dialog [data-do="dismiss"]').click();
 el('#session [data-do="halt"]').click();
 assertDesk(el('dialog').open&&el('dialog').innerText.includes('2,569.00'),'halt review');
 fits('dialog');
 el('dialog [data-do^="confirmHalt:"]').click();
 // Wait for the finite promise chain in the in-memory receipt fixture.
 for(let i=0;i<16&&!session.innerText.includes('Receipt #3');i++)await Promise.resolve();
 assertDesk(session.innerText.includes('Receipt #3')&&session.innerText.includes('Trading halted'),'halt receipt');
 assertDesk(!el('#ticketForm')&&el('#ticket').innerText.includes('Session locked'),'halt lock');
 el('#holdings [data-do="tab:History"]').click();
 el('#holdings [data-do="trace:17:123456"]').click();
 const trace=el('#orderTrace');
 assertDesk(trace.innerText.includes('Canceled remainder')&&trace.innerText.includes('Receipt 3')&&
            trace.innerText.includes('20 shares')&&trace.innerText.includes('0 shares working'),'retained cancellation history');
 fits('dialog');fits('#orderTrace');fits('.trace-events');
 el('dialog [data-do="dismiss"]').click();
 fits('html');fits('#session');fits('#ticket');
}
async function checkLayout(){
 const frames=Array.from(document.querySelectorAll('iframe'));
 try{
  for(const frame of frames){
   try{if(frame.dataset.mode==='retained')await verifyRetained(frame);else verifyDesk(frame)}
   catch(error){throw new Error(frame.dataset.mode+' '+frame.width+' px · '+error.message)}
  }
  const widths=frames.filter(f=>f.dataset.mode==='offline').map(f=>f.width).join(',');
  const saved=frames.filter(f=>f.dataset.mode==='retained').map(f=>f.width).join(',');
  document.title=document.body.textContent='PASS '+widths+(saved?' retained '+saved:'');
 }catch(error){
  document.title=document.body.textContent='FAIL '+error.message;
 }
}
window.addEventListener('load',checkLayout,{once:true});
