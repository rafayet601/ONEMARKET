"use strict";

// Select complete recorded responses. The explorer never constructs a request.
(()=>{
  const el=id=>document.getElementById(id);
  const buttons=Array.from(document.querySelectorAll('[data-op]'));
  const text=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const fmt=n=>n.toLocaleString('en-US');
  const money=n=>fmt(Math.trunc(n/100))+'.'+String(n%100).padStart(2,'0');
  const groups=['NEXA,ORBT','FLUX,VELA,AXIS'];
  const titles={quotes:'Watchlist',candles:'Minute candles',instruments:'Instrument directory',updates:'Cursor recovery'};
  let samples,operation='quotes',sequence=240,symbol='NEXA',notice,sdk=false;
  const scope=op=>op==='instruments'?null:op==='candles'?symbol:groups.find(g=>g.split(',').includes(symbol));
  const check=valid=>{if(!valid)throw Error('Inconsistent SIM recording')};
  const positive=n=>Number.isSafeInteger(n)&&n>0;
  const minute=stamp=>stamp.slice(0,16)+':00+06:00';
  const clock=(m,ss)=>'2026-12-12T'+(10+Math.floor(m/60))+':'+String(m%60).padStart(2,'0')+':'+ss+'+06:00';

  // Only exact recorded paths may reach the clipboard. Verify the two
  // independent watchlists before publishing a recovery result for either.
  function recording(raw){
    const rows=[],catalog=raw['/v1/instruments'];
    function add(path,symbols=null,at=null){
      const data=raw[path],op=path.split('?')[0].slice(4);
      check(data.label==='SYNTHETIC_REFERENCE'&&data.source==='SIM'&&data.currency==='BDT'&&
            data.price_scale===100&&data.session===catalog.session&&!JSON.stringify(data).includes('<'));
      rows.push({path,data,op,symbols,at});
      return data;
    }
    function position(row,n){
      const time=clock(Math.floor((n-1)/4),['01','17','36','56'][(n-1)%4]);
      check(row.sequence===n&&row.health==='UNKNOWN'&&row.received_at===null&&row.event_time===time);
    }
    add('/v1/instruments');
    const symbols=groups.flatMap(g=>g.split(','));
    check(/^[0-9a-f]{24}$/.test(catalog.session)&&catalog.instruments.length===symbols.length&&
          catalog.instruments.every((i,j)=>i.symbol===symbols[j]&&typeof i.name==='string'&&
            [i.previous_minor,i.tick_minor,i.lot_size].every(positive)));
    for(const group of groups){
      const names=group.split(',');
      const quotes=n=>'/v1/quotes?symbols='+group+'&at='+n;
      const series=(name,n)=>'/v1/candles?symbol='+name+'&interval=1m&at='+n;
      for(const n of [240,255,257,720]){
        const snap=add(quotes(n),group,n);
        position(snap,n);
        check(snap.quotes.length===names.length&&/^\d{3}\.[a-f0-9]{32}$/.test(snap.cursor)&&
              snap.cursor.startsWith(n+'.'));
        names.forEach((name,i)=>{
          const q=snap.quotes[i],bars=add(series(name,n),name,n);
          position(bars,n);
          check(q.symbol===name&&[q.last_minor,q.previous_minor,q.volume,q.turnover_minor].every(positive)&&
                bars.symbol===name&&bars.interval==='1m'&&bars.event_time===snap.event_time&&
                bars.candles.length===Math.ceil(n/4)&&bars.candles.at(-1).close_minor===q.last_minor&&
                bars.candles.at(-1).start===minute(snap.event_time)&&
                bars.candles.reduce((sum,c)=>sum+c.volume,0)===q.volume);
          bars.candles.forEach((c,j)=>check(c.partial===(4*(j+1)>n)&&c.start===clock(j,'00')&&
            c.low_minor<=Math.min(c.open_minor,c.close_minor)&&c.high_minor>=Math.max(c.open_minor,c.close_minor)&&
            [c.open_minor,c.high_minor,c.low_minor,c.close_minor,c.volume].every(positive)));
        });
      }
      const before=raw[quotes(255)],after=raw[quotes(257)];
      const page=add('/v1/updates?symbols='+group+'&cursor='+before.cursor+'&limit=2',group);
      check(page.updates.length===2&&page.cursor===after.cursor&&page.complete===false);
      const [close,open]=page.updates;
      page.updates.forEach((u,k)=>{
        position(u,256+k);
        check(u.trades.length===names.length);
      });
      check(minute(close.event_time)===minute(before.event_time)&&open.event_time===after.event_time);
      names.forEach((name,i)=>{
        const quote={...before.quotes[i]};
        for(const u of page.updates){
          const t=u.trades[i];
          check(t.symbol===name&&['BUY','SELL'].includes(t.side)&&positive(t.quantity)&&positive(t.price_minor));
          quote.last_minor=t.price_minor;
          quote.volume+=t.quantity;
          quote.turnover_minor+=t.price_minor*t.quantity;
        }
        check(JSON.stringify(quote)===JSON.stringify(after.quotes[i]));
        // #256 closes the minute that was partial at #255. #257 is the
        // first trade of the next minute. No older candle may change.
        const bars=raw[series(name,255)].candles.slice(),last=bars.pop();
        const a=close.trades[i],b=open.trades[i],p=b.price_minor;
        bars.push({...last,close_minor:a.price_minor,high_minor:Math.max(last.high_minor,a.price_minor),
          low_minor:Math.min(last.low_minor,a.price_minor),partial:false,volume:last.volume+a.quantity});
        bars.push({close_minor:p,high_minor:p,low_minor:p,open_minor:p,partial:true,
                   start:minute(open.event_time),volume:b.quantity});
        check(JSON.stringify(bars)===JSON.stringify(raw[series(name,257)].candles));
      });
      rows.at(-1).comparison=[before,after];
    }
    check(Object.keys(raw).length===rows.length);
    return rows;
  }

  function ticker(symbol){
    return '<span class="ticker"><span class="mark '+symbol+'" aria-hidden="true">'+symbol[0]+
           '</span><strong>'+symbol+'</strong></span>';
  }
  function stats(entries,cls='stats'){
    return '<dl class="'+cls+'">'+entries.map(([label,value])=>
      '<div><dt>'+label+'</dt><dd>'+value+'</dd></div>').join('')+'</dl>';
  }
  function quotes(data){
    const totals=data.quotes.reduce((sum,q)=>sum+q.volume,0);
    const cards=data.quotes.map(q=>{
      const delta=q.last_minor-q.previous_minor;
      const sign=delta>0?'+':delta<0?'−':'';
      const percent=money(Math.round(Math.abs(delta)*10000/q.previous_minor));
      return '<div class="quote"><div class="between">'+ticker(q.symbol)+
        '<div class="right"><strong class="price">'+money(q.last_minor)+'</strong>'+
        '<div class="change '+(delta<0?'down':delta>0?'up':'dim')+'">'+sign+money(Math.abs(delta))+
        ' ('+sign+percent+'%)</div></div></div>'+
        stats([['Previous',money(q.previous_minor)],['Volume',fmt(q.volume)],['Turnover · BDT',money(q.turnover_minor)]])+'</div>';
    });
    return '<div class="cards">'+cards.join('')+'</div><div class="summary">'+
      '<div class="between"><h3>Share of watchlist volume</h3><small>'+fmt(totals)+' shares</small></div>'+
      data.quotes.map(q=>{
        const pct=totals?Math.round(q.volume*100/totals):0;
        return '<div class="bar">'+q.symbol+'<div class="bar-track"><div class="bar-fill" style="width:'+pct+
          '%"></div></div><span class="right">'+pct+'%</span></div>';
      }).join('')+'</div>';
  }
  function instruments(data){
    return '<table class="catalog"><thead><tr><th>Instrument</th><th>Previous</th><th>Tick</th><th>Lot</th></tr></thead><tbody>'+
      data.instruments.map(i=>'<tr><td>'+ticker(i.symbol)+'<small>'+text(i.name)+'</small></td><td>'+
      money(i.previous_minor)+'</td><td>'+money(i.tick_minor)+'</td><td>'+fmt(i.lot_size)+'</td></tr>').join('')+
      '</tbody></table><p class="summary dim">Prices and tick sizes use BDT. Lot sizes are in shares.</p>';
  }
  function updates(data,comparison){
    const totals=field=>comparison.map(s=>s.quotes.reduce((sum,q)=>sum+q[field],0));
    const shares=totals('volume'),turnover=totals('turnover_minor');
    const row=(name,values,format)=>'<tr><th scope="row">'+name+'</th>'+
      values.map(v=>'<td>'+format(v)+'</td>').join('')+'</tr>';
    return '<section class="matched" aria-label="Watchlist recovery">'+
      '<h3>Matched snapshot #257</h3><small>Prices, shares, turnover, candles and cursor agree.</small>'+
      '<table aria-label="Watchlist totals"><thead><tr><th>Totals</th>'+comparison.map(s=>
        '<th><button type="button" data-snapshot="'+s.sequence+'" aria-label="View quotes at update '+s.sequence+
        '">View #'+s.sequence+'</button></th>').join('')+'</tr></thead><tbody>'+
      row('Shares',shares,fmt)+row('BDT',turnover,money)+'</tbody></table>'+
      '<p>+'+fmt(shares[1]-shares[0])+' shares · +'+money(turnover[1]-turnover[0])+' BDT</p></section>'+
      data.updates.map(u=>'<div class="update"><div class="between"><strong>Update '+u.sequence+
      '</strong><small>'+text(u.event_time.slice(11,19))+' · UTC+06</small></div>'+
      '<table><thead><tr><th>Symbol</th><th>Side</th><th>Shares</th><th>BDT</th></tr></thead><tbody>'+
      u.trades.map(t=>'<tr><td>'+t.symbol+'</td><td class="'+(t.side==='BUY'?'up':'down')+'">'+text(t.side)+
        '</td><td>'+fmt(t.quantity)+'</td><td>'+money(t.price_minor)+'</td></tr>').join('')+
      '</tbody></table></div>').join('')+'<p class="summary dim">'+
      (data.complete?'End of recording.':'More updates remain. The returned cursor resumes after this page.')+'</p>';
  }
  function chart(bars){
    const high=Math.max(...bars.map(c=>c.high_minor)),low=Math.min(...bars.map(c=>c.low_minor));
    const step=410/bars.length, width=step*.7;
    const y=price=>14+164*(high-price)/Math.max(1,high-low);
    const parts=['<svg class="chart" viewBox="0 0 480 211" role="img" aria-label="Minute candles in BDT">'];
    for(let i=0;i<5;i++){
      const price=low+Math.round((high-low)*i/4);
      parts.push('<path d="M2 '+y(price)+'h413" stroke="#283544"/><text x="477" text-anchor="end" y="'+
                 (y(price)+4)+'">'+money(price)+'</text>');
    }
    bars.forEach((bar,i)=>{
      const x=3+(i+.5)*step,open=y(bar.open_minor),close=y(bar.close_minor);
      const color=bar.partial?'#f6c177':bar.close_minor>=bar.open_minor?'#47dbb3':'#ff8291';
      parts.push('<g class="candle" fill="'+color+'"><path stroke="'+color+'" d="M'+x+' '+y(bar.high_minor)+
        'V'+y(bar.low_minor)+'"/><rect x="'+(x-width/2)+'" y="'+Math.min(open,close)+'" width="'+width+
        '" height="'+Math.max(1.5,Math.abs(close-open))+'"/></g>');
    });
    for(const [i,x,anchor] of [[0,2,'start'],[Math.floor(bars.length/2),208,'middle'],[bars.length-1,415,'end']]){
      parts.push('<text x="'+x+'" y="203" text-anchor="'+anchor+'">'+text(bars[i].start.slice(11,16))+'</text>');
    }
    return parts.join('')+'</svg>';
  }
  function candles(data){
    const bars=data.candles,c=bars.at(-1);
    return '<div class="between">'+ticker(data.symbol)+'<strong class="price">'+money(c.close_minor)+
      ' <small>BDT</small></strong></div>'+chart(bars)+'<div class="between"><h3>'+text(c.start.slice(11,16))+
      ' · <span class="'+(c.partial?'partial':'dim')+'">'+(c.partial?'Partial':'Complete')+
      '</span></h3><small>'+fmt(c.volume)+' shares</small></div>'+
      stats([['Open',money(c.open_minor)],['High',money(c.high_minor)],['Low',money(c.low_minor)],
             ['Close',money(c.close_minor)]],'ohlc summary');
  }

  function highlight(json){
    const tokens=/"(?:\\.|[^"\\])*"|-?\d+|true|false|null/g;
    return json.split('\n').map(line=>{
      const html=text(line).replace(tokens,(part,at,source)=>{
        const style=part[0]==='"'?(source[at+part.length]===':'?'key':'string'):
          /^-?\d/.test(part)?'number':'literal';
        return '<span class="'+style+'">'+part+'</span>';
      });
      return '<span class="line">'+html+'</span>';
    }).join('\n');
  }
  function python(sample,kit){
    const lines=kit?['import json','from demo import offline_client','','client = offline_client()']:
      ['import json','from sdk.python.onemarket import ReplayClient',
       'from dashboard.developer_api import Replay','','client = ReplayClient(Replay.build().respond)'];
    const {op,symbols,at}=sample;
    if(op==='instruments')lines.push('result = client.instruments()');
    if(op==='candles')lines.push(`result = client.candles("${symbols}", "1m", at=${at})`);
    if(op==='quotes'||op==='updates'){
      lines.push('symbols = ['+symbols.split(',').map(s=>'"'+s+'"').join(', ')+']');
      if(op==='quotes')lines.push(`result = client.quotes(symbols, at=${at})`);
      else{
        const params=new URLSearchParams(sample.path.split('?')[1]);
        const snapshot=samples.find(s=>s.op==='quotes'&&s.symbols===symbols&&s.data.cursor===params.get('cursor'));
        lines.push(`q = client.quotes(symbols, at=${snapshot.at})`,
          `page = client.updates(symbols, q["cursor"], limit=${Number(params.get('limit'))})`);
      }
    }
    lines.push(`print(json.dumps(${op==='updates'?'page':'result'}, indent=2, sort_keys=True))`);
    return lines.join('\n');
  }
  const selected=()=>samples.find(s=>s.op===operation&&s.symbols===scope(operation)&&(!s.at||s.at===sequence));
  function example(sample){
    const kit=el('exampleSource').value==='kit';
    const command=kit?'demo.py':'-m dashboard.developer_api';
    el('setupCode').textContent='export ONEMARKET_ENV=SIM\n'+(kit?'python3 -B demo.py':'make api-explorer');
    el('setupHint').textContent=kit?'Run in the extracted folder. Look for “Matched snapshot 257”.':
      'Run once from the repository root. Keep this terminal open for the examples.';
    el('listeners').hidden=kit;
    el('kitInfo').hidden=!kit;
    el('quickCli').setAttribute('aria-pressed',String(!sdk));
    el('quickSdk').setAttribute('aria-pressed',String(sdk));
    el('exampleCode').textContent=sdk?python(sample,kit):
      `ONEMARKET_ENV=SIM python3 -B ${command} '/api${sample.path}'`;
    el('exampleHint').textContent=sdk?'Run in Python 3.9+ from the same terminal. The client reads the simulation in memory.':
      'Run in your terminal to reproduce this response. The CLI accepts both /api/v1 and /v1 paths.';
  }
  function render(){
    const sample=selected();
    const data=sample.data, last=data.updates?.at(-1)||data;
    const json=JSON.stringify(data,null,2);
    el('path').textContent=sample.path;
    example(sample);
    el('heading').textContent=titles[operation];
    el('health').textContent=last.health?'Feed health · '+last.health:'SIM · Reference';
    el('stamp').textContent=data.event_time?'#'+data.sequence+' · '+data.event_time.slice(11,19)+
      ' UTC+06 · '+(data.candles?data.candles.length+' bars':data.quotes.length+' symbols'):
      data.instruments?data.instruments.length+' fictional instruments':'Updates #256–257 · '+last.trades.length+' symbols';
    el('visual').innerHTML=({quotes,candles,instruments,updates})[operation](data,sample.comparison);
    el('source').textContent='SIM · Session '+data.session+(last.received_at===null?' · No receipt timestamp':'');
    el('bytes').textContent=fmt(new TextEncoder().encode(JSON.stringify(data)).length)+' bytes';
    el('raw').innerHTML=highlight(json);
    el('raw').scrollTop=0;
    for(const b of el('steps').children)b.setAttribute('aria-pressed',String(Number(b.value)===sequence));
  }
  function choose(op){
    operation=op;
    const rows=samples.filter(s=>s.op===op);
    for(const b of buttons)b.setAttribute('aria-pressed',String(b.dataset.op===op));
    el('chooser').hidden=op==='instruments';
    el('sequencePicker').hidden=op!=='quotes'&&op!=='candles';
    el('symbolLabel').textContent=op==='candles'?'Symbol':'Symbols';
    el('hint').textContent=({quotes:'',candles:'1 minute',instruments:'All symbols · No parameters',
      updates:'Resume from the quote cursor at #255 · Two updates'})[op];
    if(!el('chooser').hidden){
      const select=el('symbols');
      select.replaceChildren(...[...new Set(rows.map(s=>s.symbols))].map(v=>new Option(v.replaceAll(',',', '),v)));
      select.value=scope(op);
    }
    if(!el('sequencePicker').hidden){
      const times=[...new Set(rows.map(s=>s.at))].sort((a,b)=>a-b);
      el('steps').replaceChildren(...times.map(n=>{
        const button=document.createElement('button');
        button.value=String(n);
        button.textContent='#'+n;
        button.onclick=()=>{sequence=n;render()};
        return button;
      }));
    }
    render();
  }
  function expand(wide){
    el('preview').hidden=wide;
    el('results').classList.toggle('expanded',wide);
    const b=el('expandCode');
    b.setAttribute('aria-pressed',String(wide));
    b.title=wide?'Show preview':'Expand JSON';
    b.setAttribute('aria-label',b.title);
  }
  async function copy(id){
    const node=el(id),value=node.textContent;
    let note;
    try{
      await navigator.clipboard.writeText(value);
      note={raw:'JSON copied',path:'Path copied',setupCode:'Setup copied',exampleCode:'Example copied'}[id];
    }catch{
      if(node.textContent!==value)return;
      const range=document.createRange(),selection=window.getSelection();
      (node.closest('pre')||node).focus();
      range.selectNodeContents(node);
      selection.removeAllRanges();
      selection.addRange(range);
      note='Text selected. Use the Copy command on your device.';
    }
    clearTimeout(notice);
    el('feedback').textContent=note;
    notice=setTimeout(()=>el('feedback').textContent='',3500);
  }
  try{
    const source=el('api-data').textContent,raw=JSON.parse(source);
    check(JSON.stringify(raw)===source);
    samples=recording(raw);
    el('date').textContent=samples.find(s=>s.data.event_time).data.event_time.slice(0,10)+' · UTC+06';
    el('description').textContent=samples.length+' recorded GET responses from a synthetic session. No requests are sent.';
    buttons.forEach(b=>b.onclick=()=>choose(b.dataset.op));
    el('symbols').onchange=e=>{
      const names=e.target.value.split(',');
      if(!names.includes(symbol))symbol=names[0];
      render();
    };
    el('visual').onclick=e=>{
      const target=e.target.closest('button[data-snapshot]');
      if(!target||operation!=='updates')return;
      sequence=Number(target.dataset.snapshot);
      choose('quotes');
      buttons.find(b=>b.dataset.op==='quotes').focus();
    };
    el('expandCode').onclick=()=>expand(!el('preview').hidden);
    el('quickCli').onclick=()=>{sdk=false;example(selected())};
    el('quickSdk').onclick=()=>{sdk=true;example(selected())};
    el('exampleSource').onchange=()=>example(selected());
    el('quickTabs').onkeydown=e=>{
      if(!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      const next=el(e.target===el('quickCli')?'quickSdk':'quickCli');
      next.focus();
      next.click();
    };
    document.addEventListener('keydown',e=>{
      if(e.key!=='Escape')return;
      if(el('quickstart').open&&el('quickstart').contains(e.target)){
        el('quickstart').open=false;
        el('quickToggle').focus();
      }else expand(false);
    });
    el('copyPath').onclick=()=>copy('path');
    el('copyBody').onclick=()=>copy('raw');
    el('copySetup').onclick=()=>copy('setupCode');
    el('copyExample').onclick=()=>copy('exampleCode');
    choose(operation);
    el('console').hidden=false;
  }catch{
    el('failure').hidden=false;
  }
})();
