"use strict";
// Exercise the shipped controller and renderer together. The browser suite
// checks layout. Here we control the clock, pointer offset and resize events.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const crypto=require('node:crypto').webcrypto;
const html=fs.readFileSync(process.argv[2]||path.join(__dirname,'../build/dashboard/Markets.html'),'utf8');

async function boot(){
 const nodes=new Map(),events={};
 let resize,tick;
 const el=id=>nodes.get(id);
 const document={getElementById:el,addEventListener:(name,f)=>events[name]=f};
 function mount(markup){
  for(const [tag,id] of markup.matchAll(/<[^>]*?\bid="([\w-]+)"[^>]*>/g)){
   const attrs=Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map(m=>m.slice(1)));
   nodes.set(id,{
    dataset:{market:attrs['data-market']},listeners:{},clientWidth:730,clientHeight:350,
    setAttribute:(k,v)=>attrs[k]=String(v),getAttribute:k=>attrs[k]??null,removeAttribute:k=>delete attrs[k],
    set innerHTML(s){this.content=s;mount(s)},get innerHTML(){return this.content||''},
    getBoundingClientRect(){return {left:110,width:this.clientWidth}},
    querySelector:selector=>{assert.equal(selector,'b');return {}},
    focus(){document.activeElement=this},
    addEventListener(name,f){this.listeners[name]=f}
   });
  }
 }
 mount(html.split('<script>')[0]);
 el('markets-data').textContent=html.split('id="markets-data" type="application/json">')[1].split('</script>')[0];
 const sandbox={document,crypto,TextEncoder,window:{addEventListener(){}},
   setInterval:f=>tick=f,clearInterval:()=>tick=null,clearTimeout(){},
   ResizeObserver:class {constructor(f){resize=f}observe(){}}};
 await vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],sandbox);
 assert.equal(el('marketStatus').textContent,'Paused');
 const chart=el('marketChart');
 function press(id){
  const node=el(id);
  assert.ok(node&&!node.disabled&&!node.hidden,'inactive '+id);
  node.focus();
  if(node.dataset.market)events.click({target:{closest:()=>node}});
  else node.listeners.click();
 }
 function key(key){
  let handled=false;
  chart.focus();
  chart.listeners.keydown({key,preventDefault:()=>handled=true});
  return handled;
 }
 function position(i,n){
  assert.equal(chart.getAttribute('role'),'slider');
  assert.equal(chart.getAttribute('aria-valuemin'),'1');
  assert.equal(chart.getAttribute('aria-valuemax'),String(n));
  assert.equal(chart.getAttribute('aria-valuenow'),String(i));
 }
 return {el,chart,key,press,position,document,resize:()=>resize(),tick:()=>tick(),render:sandbox.renderMarkets};
}

test('keyboard candle selection leaves the session quote, traded volume and tape untouched',async()=>{
 const {el,chart,key,position}=await boot();
 const session=()=>['marketSequence','marketLast','marketVolume'].map(id=>el(id).textContent).concat(el('marketTape').innerHTML);
 const opening=session();
 position(60,60);
 assert.equal(key('Tab'),false);
 for(const [name,i] of [['ArrowLeft',59],['ArrowDown',58],['ArrowRight',59],['ArrowUp',60],
                       ['Home',1],['ArrowLeft',1],['PageUp',11],['PageDown',1]]){
  assert.equal(key(name),true);
  position(i,60);
 }
 assert.match(chart.getAttribute('aria-valuetext'),/10:00/);
 assert.match(el('marketOhlc').innerHTML,/10:00.*125\.15.*125\.25.*125\.10.*125\.25.*17,770/s);
 assert.equal(el('marketCursor').getAttribute('visibility'),'visible');
 for(const name of ['End','Escape']){
  key('Home');key(name);position(60,60);
  assert.equal(el('marketCursor').getAttribute('visibility'),'hidden');
  assert.ok(el('marketFollow').disabled);
 }
 assert.deepEqual(session(),opening);
});

test('the mouse preview tracks the current scale while a touch selection pins a bar',async()=>{
 const {el,chart,press,position,resize,tick,document}=await boot();
 const here={pointerType:'mouse',clientX:445};
 chart.listeners.pointermove(here);position(30,60);
 press('marketPlay');tick();position(31,61);
 chart.clientWidth=550;resize();position(42,61);
 chart.listeners.pointerleave();position(61,61);
 assert.ok(el('marketLater').disabled);
 press('marketEarlier');position(60,61);
 press('marketEarlier');position(59,61);
 press('marketLater');position(60,61);
 press('marketLater');position(61,61);
 assert.equal(document.activeElement,chart);
 assert.ok(el('marketLater').disabled);
 for(let i=0;i<4;i++)tick();
 position(61,62);assert.ok(!el('marketLater').disabled);
 press('marketFollow');position(62,62);
});

test('socket recovery retains keyboard focus while loading and suppresses duplicate activation',async()=>{
 const {el,document,render}=await boot();
 const state={mode:'socket',status:'unavailable',stocks:[],sequence:0,selected:0,
              interval:1,retryable:true,verifying:false,reason:'Try again'};
 render(state);
 const recover=el('marketRecover');
 recover.focus();
 render({...state,status:'connecting',verifying:true});
 assert.equal(document.activeElement,el('marketStatus'));
 render(state);assert.equal(document.activeElement,recover);
 const stock={symbol:'NEXA',name:'Nexa',previous:12525,last:12575,open:12575,high:12575,low:12575,
              volume:930,turnover:11694750,bars:[[660,12575,12575,12575,12575,930]],tape:[]};
 const loaded={...state,sequence:241,second:39601,stocks:[stock],status:'stale',verifying:true};
 render(loaded);assert.equal(document.activeElement,recover);
 assert.equal(recover.getAttribute('aria-disabled'),'true');
 assert.equal(recover.textContent,'Verifying…');
 render({...loaded,status:'playing',verifying:false,reason:'Snapshot 241 verified. Waiting for update 242.'});
 assert.equal(document.activeElement,el('watch0'));
 assert.equal(el('marketStatus').textContent,'Waiting');
 render({...loaded,status:'playing',verifying:false,reason:''});
 assert.equal(el('marketStatus').textContent,'Playing');
});

test('mouse preview clears on leave while a pin survives resize, playback and a recovered gap',async()=>{
 const {el,chart,key,press,position,document,resize,tick}=await boot();
 const first={pointerType:'mouse',button:0,isPrimary:true,clientX:122,target:chart};
 chart.listeners.pointermove({...first,pointerType:'touch'});position(60,60);
 chart.listeners.click({...first,clientX:100});position(60,60);
 chart.listeners.pointermove(first);position(1,60);
 chart.listeners.pointerleave(first);position(60,60);
 chart.listeners.click({...first,detail:1});
 chart.listeners.pointermove({...first,clientX:400});
 chart.listeners.pointerleave(first);position(1,60);
 chart.clientWidth=288;resize();position(1,60);
 assert.doesNotMatch(chart.innerHTML+el('marketCursor').innerHTML,/NaN|Infinity|undefined/);
 press('marketPlay');tick();position(1,61);
 assert.ok(el('marketPrevious').disabled&&el('marketNext').disabled);
 press('marketGap');position(1,61);
 assert.equal(document.activeElement,el('marketRecover'));
 assert.ok(el('marketPrevious').disabled&&el('marketNext').disabled);
 press('marketRecover');position(1,61);
 assert.equal(el('marketSequence').textContent,'243 / 720');
 assert.match(el('marketOhlc').innerHTML,/Closed/);
 press('marketFollow');position(61,61);
 assert.equal(document.activeElement,chart);
 assert.match(el('marketOhlc').innerHTML,/Partial/);
 // At update 243 the 11:00 candle contains just three prints. Its final
 // volume and close must stay out of the readout until update 244.
 assert.match(el('marketOhlc').innerHTML,/11:00.*125\.75.*125\.80.*125\.75.*125\.80.*2,500/s);
 key('ArrowLeft');key('ArrowRight'); // Pin the forming candle.
 press('marketNext');position(61,61);
 assert.match(el('marketOhlc').innerHTML,/Closed/);
 assert.match(el('marketOhlc').innerHTML,/11:00.*125\.75.*125\.80.*125\.75.*125\.75.*3,540/s);
 press('marketNext');position(61,62);
 assert.match(el('marketOhlc').innerHTML,/Closed/);
});

test('forming bars close at interval boundaries and pins reset when the prefix changes underneath them',async()=>{
 const {el,key,press,position,render}=await boot();
 assert.ok(el('marketPrevious').disabled);
 key('Home');press('marketRestart');position(60,60);
 key('Home');press('watch1');position(60,60);
 key('Home');press('interval5');position(12,12);
 for(let i=1;i<=20;i++){
  press('marketNext');position(13,13);
  assert.match(el('marketOhlc').innerHTML,i<20?/Partial/:/Closed/);
 }
 press('interval15');position(5,5);
 assert.match(el('marketOhlc').innerHTML,/Partial/);
 press('marketFinish');position(12,12);
 assert.ok(el('marketNext').disabled);
 assert.match(el('marketOhlc').innerHTML,/Closed/);
 key('Home');press('marketPrevious');position(12,12);
 assert.doesNotMatch(el('marketDepth').innerHTML,/<table/);
 assert.match(el('marketOhlc').innerHTML,/Partial/);
 key('Home');
 render({mode:'socket',status:'unavailable',stocks:[],sequence:0,selected:0,interval:15});
 assert.ok(el('marketPrevious').hidden&&el('marketNext').hidden);
 assert.doesNotMatch(el('marketOhlc').innerHTML,/10:00/);
 assert.equal(el('marketChart').getAttribute('aria-valuenow'),null);
 assert.equal(el('marketLast').textContent,'—');
});
