// Load in the parent document containing the five offline srcdoc fixtures.
"use strict";
(async()=>{
  const check=(ok,why)=>{if(!ok)throw Error(why)};
  function exercise(frame){
    const doc=frame.contentDocument,win=frame.contentWindow;
    const el=id=>doc.getElementById(id);
    const all=selector=>Array.from(doc.querySelectorAll(selector));
    const values=JSON.parse(el('api-data').textContent);
    const seen=new Set(),copies=[];
    Object.defineProperty(win.navigator,'clipboard',{value:{writeText:value=>copies.push(value)}});
    const press=b=>{
      check(b&&!b.disabled&&b.getClientRects().length,'inactive button');
      b.focus({preventScroll:true});
      b.click();
      check(doc.activeElement===b,'button focus');
    };
    function layout(){
      check(doc.documentElement.scrollWidth<=frame.clientWidth+1,'page overflow');
      for(const node of all('.panel,.panelhead,.params,.path,#visual,#raw,.stats,.matched,.matched table,.update,button,select,.quick-grid,.quick-grid pre,.quick summary')){
        if(!node.getClientRects().length)continue;
        check(node.scrollWidth<=node.clientWidth+1,'clipped '+(node.id||node.className));
      }
      check(el('raw').clientHeight>=240,'response height');
    }
    const key=(id,name)=>el(id).dispatchEvent(new win.KeyboardEvent('keydown',{key:name,bubbles:true}));
    function verifyExample(path,data){
      const cli=`ONEMARKET_ENV=SIM python3 -B -m dashboard.developer_api '/api${path}'`;
      check(el('quickstart').open&&el('exampleCode').textContent===cli,'CLI mismatch '+path);
      press(el('copyExample'));
      check(copies.pop()===cli,'CLI copy '+path);
      layout();
      press(el('quickSdk'));
      const code=el('exampleCode').textContent;
      check(code.includes('from sdk.python.onemarket import ReplayClient')&&
            code.includes('from dashboard.developer_api import Replay')&&
            code.includes('client = ReplayClient(Replay.build().respond)'),'SDK setup');
      if(data.instruments)check(code.includes('client.instruments()'),'SDK catalog');
      if(data.candles)check(code.includes(`client.candles("${data.symbol}", "${data.interval}", at=${data.sequence})`),'SDK candles');
      if(data.quotes||data.updates){
        const rows=data.quotes||data.updates[0].trades;
        const symbols=JSON.parse(code.match(/^symbols = (.+)$/m)[1]);
        check(symbols.join(',')===rows.map(r=>r.symbol).join(','),'SDK symbol order');
        const pos=data.sequence??data.updates[0].sequence-1;
        check(code.includes(`client.quotes(symbols, at=${pos})`),'SDK snapshot');
        if(data.updates)check(code.includes('page = client.updates(symbols, q["cursor"], limit=2)'),'SDK recovery');
      }
      press(el('copyExample'));
      check(copies.pop()===code&&el('raw').textContent===JSON.stringify(data,null,2),'SDK copy '+path);
      layout();
      const source=el('exampleSource');
      source.value='kit';
      source.dispatchEvent(new win.Event('change'));
      check(el('listeners').hidden&&!el('kitInfo').hidden,'kit setup');
      press(el('copySetup'));
      check(copies.pop()==='export ONEMARKET_ENV=SIM\npython3 -B demo.py','kit setup copy');
      press(el('copyExample'));
      const standalone=copies.pop();
      check(standalone.startsWith('import json\nfrom demo import offline_client\n\nclient = offline_client()\n')&&
            standalone.split('\n').slice(4).join('\n')===code.split('\n').slice(5).join('\n'),'kit SDK '+path);
      layout();
      press(el('quickCli'));
      press(el('copyExample'));
      check(copies.pop()===cli.replace('-m dashboard.developer_api','demo.py'),'kit CLI '+path);
      layout();
      source.value='repo';
      source.dispatchEvent(new win.Event('change'));
      check(!el('listeners').hidden&&el('kitInfo').hidden,'return to repository');
    }
    function verifyUpdates(path,data){
      const group=el('symbols').value;
      const before=values['/v1/quotes?symbols='+group+'&at=255'];
      const after=values['/v1/quotes?symbols='+group+'&at=257'];
      check(path==='/v1/updates?symbols='+group+'&cursor='+before.cursor+'&limit=2'&&
            data.cursor===after.cursor&&!data.complete,'cursor handoff');
      check(all('.update strong').map(b=>b.textContent).join('|')==='Update 256|Update 257','recovery');
      const fmt=n=>n.toLocaleString('en-US');
      const money=n=>fmt(Math.trunc(n/100))+'.'+String(n%100).padStart(2,'0');
      const total=(snap,key)=>snap.quotes.reduce((sum,q)=>sum+q[key],0);
      const shares=[before,after].map(s=>total(s,'volume'));
      const turnover=[before,after].map(s=>total(s,'turnover_minor'));
      const expected=[...shares.map(fmt),...turnover.map(money)];
      check(all('.matched tbody td').map(c=>c.textContent).join('|')===expected.join('|'),'watchlist totals');
      const trades=data.updates.flatMap(u=>u.trades);
      const volume=trades.reduce((sum,t)=>sum+t.quantity,0);
      const value=trades.reduce((sum,t)=>sum+t.quantity*t.price_minor,0);
      check(shares[1]-shares[0]===volume&&turnover[1]-turnover[0]===value&&
            all('.matched p')[0].textContent==='+'+fmt(volume)+' shares · +'+money(value)+' BDT','trade deltas');
      check(all('.update tbody tr').map(r=>r.cells[0].textContent).join(',')===group+','+group,'trade symbols');
    }
    function verify(){
      const path=el('path').textContent,data=values[path],last=data.updates?.at(-1)||data;
      const json=JSON.stringify(data,null,2);
      check(el('raw').textContent===json&&all('#raw .key').length>0,'wrong JSON '+path);
      check(el('source').textContent.includes(data.session),'session mismatch');
      if(last.health){
        check(el('health').textContent.includes('UNKNOWN')&&el('source').textContent.includes('No receipt'),
              'feed status');
      }
      if(data.candles){
        check(all('.candle').length===data.candles.length,'candle count');
        check(!!all('#visual .partial').length===data.candles.at(-1).partial,'partial candle');
      }else if(data.quotes){
        check(all('.quote').length===data.quotes.length,'watchlist length');
        data.quotes.forEach((q,i)=>{
          const amount=Math.trunc(q.last_minor/100)+'.'+String(q.last_minor%100).padStart(2,'0');
          check(all('.quote .price')[i].textContent===amount,'last price '+q.symbol);
        });
      }else if(data.instruments)check(all('.catalog tbody tr').length===5,'catalog');
      else verifyUpdates(path,data);
      seen.add(path);
      layout();
      verifyExample(path,data);
    }
    check(el('failure').hidden&&!el('console').hidden,'startup');
    check(el('path').textContent==='/v1/quotes?symbols=NEXA,ORBT&at=240','opening path');
    check(!all('form,a,iframe,script[src],input').length,'unexpected input or external resource');
    check(!el('quickstart').open,'quickstart starts collapsed');
    press(el('quickToggle'));
    check(el('quickstart').open&&el('quickstart').innerText.includes('make api-keyed')&&
          el('quickstart').innerText.includes('make api-local'),'local setup');
    press(el('copySetup'));
    check(copies.pop()==='export ONEMARKET_ENV=SIM\nmake api-explorer','setup copy');
    press(el('quickCli'));key('quickCli','ArrowRight');
    check(doc.activeElement===el('quickSdk')&&el('quickSdk').getAttribute('aria-pressed')==='true','SDK keyboard');
    key('quickSdk','ArrowLeft');
    check(doc.activeElement===el('quickCli')&&el('quickCli').getAttribute('aria-pressed')==='true','CLI keyboard');
    for(const button of all('[data-op]')){
      press(button);
      check(button.getAttribute('aria-pressed')==='true','operation selection');
      if(el('chooser').hidden){verify();continue}
      for(const option of Array.from(el('symbols').options)){
        el('symbols').value=option.value;
        el('symbols').dispatchEvent(new win.Event('change'));
        if(el('sequencePicker').hidden){verify();continue}
        for(const step of all('#steps button')){
          press(step);
          check(step.getAttribute('aria-pressed')==='true','sequence selection');
          verify();
        }
      }
    }
    check(seen.size===31&&Object.keys(values).every(path=>seen.has(path)),'missing requests');
    const tab=name=>doc.querySelector('[data-op="'+name+'"]');
    for(const group of ['NEXA,ORBT','FLUX,VELA,AXIS']){
      for(const symbol of group.split(',')){
        press(tab('candles'));
        el('symbols').value=symbol;
        el('symbols').dispatchEvent(new win.Event('change'));
        press(all('#steps button').find(b=>b.value==='255'));
        for(const at of [255,257]){
          press(tab('updates'));
          check(el('symbols').value===group&&el('sequencePicker').hidden,'lost watchlist for '+symbol);
          const button=doc.querySelector('[data-snapshot="'+at+'"]');
          check(button&&button.getClientRects().length,'missing snapshot shortcut');
          button.focus({preventScroll:true});
          button.click();
          check(doc.activeElement===tab('quotes')&&el('symbols').value===group&&
                el('path').textContent==='/v1/quotes?symbols='+group+'&at='+at,'quote shortcut '+group);
          const active=doc.querySelector('#steps [aria-pressed="true"]');
          check(active&&Number(active.value)===at,'lost sequence');
          press(tab('candles'));
          check(el('symbols').value===symbol&&all('#visual .partial').length===1&&
                el('path').textContent==='/v1/candles?symbol='+symbol+'&interval=1m&at='+at,'lost candle '+symbol);
          check(all('.candle').length===(at===255?64:65),'minute boundary');
        }
      }
    }
    key('quickCli','Escape');
    check(!el('quickstart').open&&doc.activeElement===el('quickToggle'),'quickstart keyboard close');
    press(el('copyPath'));press(el('copyBody'));
    check(copies[0]===el('path').textContent&&copies[1]===el('raw').textContent,'copy output');
    press(el('expandCode'));
    check(el('preview').hidden,'JSON expansion');
    doc.dispatchEvent(new win.KeyboardEvent('keydown',{key:'Escape'}));
    check(!el('preview').hidden,'Escape restore');
  }
  function damaged(source,change){
    // Start these fixtures while the parent page is loading. A failure in
    // the second watchlist must never expose the first as a verified match.
    const raw=source.match(/<script id="api-data" type="application\/json">([^<]+)/)[1];
    const values=JSON.parse(raw);
    const page=Object.keys(values).find(path=>path.startsWith('/v1/updates?symbols=FLUX,'));
    change(values,page);
    const frame=document.createElement('iframe');
    frame.hidden=true;
    frame.srcdoc=source.replace(raw,JSON.stringify(values));
    document.body.append(frame);
    return frame;
  }
  let width='';
  try{
    const frames=Array.from(document.querySelectorAll('iframe')),widths=frames.map(f=>f.width).join(',');
    check(widths==='1440,1024,768,390,320','unexpected widths');
    const refused=[
      (values,page)=>{delete values[page]},
      (values,page)=>{values[page].updates[1].trades[2].quantity+=10},
      (values,page)=>{values[page].cursor=values['/v1/quotes?symbols=NEXA,ORBT&at=257'].cursor},
      values=>{values['/v1/candles?symbol=AXIS&interval=1m&at=257'].candles.at(-1).partial=false},
    ].map(change=>damaged(frames[0].srcdoc,change));
    if(document.readyState!=='complete')await new Promise(done=>window.addEventListener('load',done,{once:true}));
    refused.forEach((frame,i)=>{
      const doc=frame.contentDocument;
      check(!doc.getElementById('failure').hidden&&doc.getElementById('console').hidden&&
            !doc.querySelector('.matched'),'inconsistent recording '+i+' was accepted');
    });
    for(const f of frames){width=f.width+' px · ';exercise(f)}
    document.body.textContent='PASS api explorer '+widths;
  }catch(error){
    document.body.textContent='FAIL '+width+error.message;
  }
  document.title=document.body.textContent;
})();
