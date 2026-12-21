// Embedded only in the local browser test document, outside the SIM frames.
"use strict";
(async()=>{
 const check=(ok,reason)=>{if(!ok)throw Error(reason)};
 function ready(doc){
  // WebCrypto can finish on either side of the frame load event.
  const status=doc.getElementById('marketStatus');
  return new Promise((resolve,reject)=>{
   const observer=new MutationObserver(inspect);
   function inspect(){
    const value=status.textContent;
    if(value==='Connecting'||value==='Waiting')return;
    observer.disconnect();
    if(value==='Paused')resolve();
    else reject(Error('startup '+value+' '+doc.getElementById('marketReason').textContent));
   }
   observer.observe(status,{childList:true,subtree:true,characterData:true});
   inspect();
  });
 }
 function exercise(frame){
  const doc=frame.contentDocument;
  const el=selector=>doc.querySelector(selector);
  const all=selector=>Array.from(doc.querySelectorAll(selector));
  const value=id=>doc.getElementById(id).textContent;
  const control=code=>el('button[data-market="'+code+'"]');
  function press(code){
   const button=control(code);
   check(button&&!button.disabled&&button.getClientRects().length,'inactive '+code);
   button.focus({preventScroll:true});
   button.click();
   return button;
  }
  function layout(){
   check(doc.documentElement.scrollWidth<=frame.clientWidth+1,'page overflow');
   for(const selector of ['#markets','#marketHeader','#marketControls','.transport','#marketWatch',
                          '#marketQuote','#marketStats','.chart-toolbar','#marketOhlc','#marketChart','.chart-caption','#marketTape',
                          '.totals','#marketDepth']){
    const box=el(selector);
    check(box.clientWidth>0&&box.scrollWidth<=box.clientWidth+1,'overflow '+selector);
   }
   for(const button of all('button')){
    if(!button.getClientRects().length)continue;
    const rect=button.getBoundingClientRect();
    check(rect.width>=30&&rect.height>=30&&rect.left>=0&&rect.right<=frame.clientWidth+1,
          'button geometry '+button.dataset.market);
    check(button.scrollWidth<=button.clientWidth+1,'clipped '+button.dataset.market);
   }
   const chart=el('#marketChart svg').getBoundingClientRect();
   const prints=el('.prints').getBoundingClientRect();
   check(chart.width>=260&&chart.height>=250,'chart dimensions');
   check(frame.clientWidth>800?prints.left>=chart.right:prints.top>=chart.bottom,'tape placement');
   check(all('#marketChart .grid text').some(t=>t.textContent==='10:00'),'time axis');
   check(el('#marketChart .marker text').textContent===value('marketLast'),'last price marker');
  }
  const candles=n=>check(all('#marketChart .candle').length===n&&all('#marketChart .volume-bar').length===n,
                          'price and volume bars '+n);
  function snapshot(status,sequence,stamp,volume,turnover){
   check(value('marketStatus')===status&&value('marketClock')===stamp,'clock and status '+sequence);
   check(value('marketSequence')===sequence+' / 720'&&el('#marketProgress').value===sequence,'progress '+sequence);
   check(value('marketVolume')===volume&&value('marketTurnover')===turnover,'market totals '+sequence);
   check(all('#marketTape tbody tr').length===12&&el('#marketTape tbody td').textContent===stamp,'latest trade');
   check(all('#marketDepth tbody tr').length===(sequence===720?8:0),'depth boundary');
   layout();
  }
  function opening(){
   snapshot('Paused',240,'10:59:56','1,689,010','179,128,423.00');
   check(value('marketSymbol')==='NEXA'&&value('marketLast')==='125.75','opening quote');
   check(el('#marketBreadth .up').textContent==='4 up','opening breadth');
   candles(60);
  }
  const chart=el('#marketChart'),follow=el('#marketFollow');
  function key(name){
   chart.focus({preventScroll:true});
   chart.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown',{key:name,bubbles:true,cancelable:true}));
   check(doc.activeElement===chart,'chart focus after '+name);
  }
  // Use the drawn bar's coordinates so these checks exercise the scale at every width.
  function point(type,pointerType='mouse'){
   const bar=all('#marketChart .volume-bar')[9].getBoundingClientRect();
   chart.dispatchEvent(new doc.defaultView.PointerEvent(type,{
    pointerType,isPrimary:true,bubbles:type!=='pointerleave',detail:type==='click'?1:0,
    clientX:bar.left+bar.width/2,clientY:bar.top+bar.height/2
   }));
  }
  function readout(index,time,phase,shares,inspecting){
   const label=time+' '+phase+' '+shares;
   const visible=el('#marketOhlc').innerText.toLowerCase();
   check([time,phase,shares].every(s=>visible.includes(s.toLowerCase())),'candle readout '+label);
   check(chart.getAttribute('aria-valuenow')===String(index)&&
         chart.getAttribute('aria-valuetext')?.includes(time),'slider value '+label);
   const cursor=el('#marketCursor');
   check(cursor?.getAttribute('visibility')===(inspecting?'visible':'hidden'),'crosshair '+label);
   if(inspecting){
    const rect=cursor.getBoundingClientRect();
    check(rect.width>0&&rect.height>0&&doc.defaultView.getComputedStyle(cursor).visibility==='visible',
          'drawn crosshair '+label);
   }
   if(!inspecting)check(follow.disabled,'latest state '+label);
  }
  const bg=doc.defaultView.getComputedStyle(doc.body).backgroundColor.match(/\d+/g);
  check(bg&&bg.slice(0,3).every(n=>Number(n)<50),'dark terminal theme');
  check(el('#marketHeader').innerText.includes('SIM')&&value('marketMode').includes('60-minute'),'simulation label');
  check(!el('input,form,a')&&all('#marketWatch button').length===5,'isolated watchlist');
  opening();
  check(chart.getAttribute('role')==='slider'&&chart.tabIndex===0&&
        chart.getAttribute('aria-valuemin')==='1'&&chart.getAttribute('aria-valuemax')==='60','chart slider');
  check(follow?.getClientRects().length,'latest button visible');
  check(control('previous').disabled&&!control('next').disabled,'opening step bounds');
  const latest=()=>readout(60,'10:59','Closed','5,120',false);
  latest();
  point('pointermove');
  readout(10,'10:09','Closed','9,370',true);
  check(el('#marketOhlc').innerText.match(/\d+\.\d{2}/g)?.join(' ')==='125.75 126.00 125.70 125.90',
        'preview open, high, low and close');
  point('pointerleave');latest();
  point('click','touch');point('pointerleave','touch');
  readout(10,'10:09','Closed','9,370',true);
  el('#marketEarlier').click();
  check(chart.getAttribute('aria-valuenow')==='9','earlier candle');
  el('#marketLater').click();
  readout(10,'10:09','Closed','9,370',true);
  opening(); // Pinning must leave the session price, time, totals and tape alone.
  press('next');
  snapshot('Paused',241,'11:00:01','1,694,750','179,748,038.00');
  readout(10,'10:09','Closed','9,370',true);
  check(!follow.disabled,'return to latest from pin');
  follow.click();
  readout(61,'11:00','Partial','930',false);
  press('next');press('next');press('next');
  readout(61,'11:00','Closed','3,540',false);
  key('Home');readout(1,'10:00','Closed','17,770',true);
  check(el('#marketEarlier').disabled&&!el('#marketLater').disabled,'first candle button limits');
  key('PageUp');key('ArrowLeft');readout(10,'10:09','Closed','9,370',true);
  press('previous');
  readout(61,'11:00','Partial','2,500',false);
  key('Home');key('End');readout(61,'11:00','Partial','2,500',false);
  press('restart');opening();
  key('Home');press('restart');latest();
  key('Home');key('Escape');latest();
  key('Home');
  const names=['NEXA','ORBT','FLUX','VELA','AXIS'];
  const prices=['125.75','87.10','164.05','54.10','103.30'];
  for(const i of [1,2,3,4,0]){
   const button=press('select:'+i);
   check(button.getAttribute('aria-pressed')==='true'&&doc.activeElement===button,'selection focus');
   check(value('marketSymbol')===names[i]&&value('marketTapeSymbol')===names[i]&&
         value('marketLast')===prices[i],'symbol quote '+i);
   check(follow.disabled&&chart.getAttribute('aria-valuenow')==='60','symbol clears pin '+i);
  }
  key('Home');
  press('interval:5');candles(12);
  check(follow.disabled&&chart.getAttribute('aria-valuenow')==='12','interval clears pin');
  press('interval:15');candles(4);
  press('interval:1');candles(60);
  check(press('speed:16').getAttribute('aria-pressed')==='true','speed selection');
  // These synchronous actions complete within the same task, before any timer.
  const play=press('play');
  check(value('marketStatus')==='Playing'&&doc.activeElement===play&&play===control('pause'),'playback focus');
  check(control('previous').disabled&&control('next').disabled,'playing step lock');
  press('pause');opening();
  key('Home');
  press('gap');
  snapshot('Stale',240,'10:59:56','1,689,010','179,128,423.00');
  check(value('marketReason').includes('241')&&control('finish').disabled&&control('play').disabled,'gap lock');
  check(control('previous').disabled&&control('next').disabled,'gap step lock');
  check(doc.activeElement===control('recover'),'recovery focus');
  press('recover');
  snapshot('Paused',242,'11:00:17','1,701,230','180,369,341.50');
  check(value('marketRecoveries')==='Recoveries 1'&&el('#marketReason').hidden,'recovery count');
  candles(61);
  readout(1,'10:00','Closed','17,770',true);
  key('Escape');readout(61,'11:00','Partial','1,710',false);
  press('finish');
  snapshot('Complete',720,'12:59:56','4,961,260','528,301,216.00');
  candles(180);
  check(value('marketLast')==='128.40'&&el('#marketBreadth .down').textContent==='2 down','final quote');
  const best=all('#marketDepth tbody tr:first-child td').map(cell=>cell.textContent);
  check(best.join('|')==='1,340|128.35|128.45|80','final inside depth');
  check(control('gap').disabled&&control('play').disabled,'completion controls');
  check(control('next').disabled&&!control('previous').disabled,'final step bounds');
  press('previous');
  snapshot('Paused',719,'12:59:36','4,944,430','526,517,253.50');
  readout(180,'12:59','Partial','7,180',false);
  press('next');
  snapshot('Complete',720,'12:59:56','4,961,260','528,301,216.00');
  readout(180,'12:59','Closed','9,320',false);
  press('restart');opening();
  check(!value('marketRecoveries'),'restart clears recovery count');
  // Check all layouts before the reconnect phase, which requires a
  // visible tab. Keep the same controls and exact totals in both phases.
  return async function recoverConnection(){
   press('play');press('disconnect');
   snapshot('Stale',240,'10:59:56','1,689,010','179,128,423.00');
   check(value('marketReason').includes('Simulated disconnect'),'disconnect message · '+value('marketReason'));
   check(control('next').disabled&&control('play').disabled,'disconnect freezes playback');
   check(doc.activeElement===control('recover'),'disconnect recovery focus');
   const recover=press('recover');
   // Wait for the verified prefix and replayed update, including the
   // duplicate. A failed verification must also leave the wait and fail below.
   // The receiver's five-second watchdog also ends verification on failure.
   await new Promise(resolve=>{
    const observer=new MutationObserver(inspect);
    function inspect(){
     if(recover.getAttribute('aria-disabled')==='true')return;
     observer.disconnect();
     resolve();
    }
    observer.observe(recover,{attributes:true,attributeFilter:['aria-disabled']});
    inspect();
   });
   snapshot('Paused',241,'11:00:01','1,694,750','179,748,038.00');
   check(value('marketRecoveries')==='Recoveries 1'&&/duplicate/i.test(value('marketReason')),
         'verified replay counts one new update');
   check(doc.activeElement===control('play'),'resume playback focus');
   press('disconnect');press('recover');press('restart');opening();
   check(!value('marketRecoveries'),'restart cancels verification');
  };
 }
 let width='';
 try{
  if(document.readyState!=='complete')await new Promise(resolve=>window.addEventListener('load',resolve,{once:true}));
  const frames=Array.from(document.querySelectorAll('iframe'));
  const widths=frames.map(f=>f.width).join(',');
  check(widths==='1440,1024,768,390,320','unexpected viewport list');
  for(const frame of frames){
   width=frame.width+' px · ';
   await ready(frame.contentDocument);
  }
  const drills=frames.map(frame=>{
   width=frame.width+' px · ';
   return exercise(frame);
  });
  for(const [i,drill] of drills.entries()){
   width=frames[i].width+' px · ';
   if(frames[i].contentDocument.hidden){
    document.title=document.body.textContent=
     'INCOMPLETE Layouts checked at all five widths. Bring this tab into view and reload to test disconnect.';
    return;
   }
   await drill();
  }
  document.body.textContent='PASS markets '+widths;
 }catch(error){
  document.body.textContent='FAIL '+width+error.message;
 }
 document.title=document.body.textContent;
})();
