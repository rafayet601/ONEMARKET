"use strict";
// Exercise the shipped calculation without the browser or a generated dashboard.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'order_history.js'),'utf8'),ctx);
const orderTrace=vm.runInContext('orderTrace',ctx);

const X=123456,Y=123457;
function event(kind,sequence,{instrument_id,order_id},details={}){
 return {kind,sequence,instrument_id,order_id,...details};
}

function working(){
 const old={instrument_id:X,order_id:17,key:'original',side:'BUY',price_ticks:1000,qty_units:50,
  filled_units:30,remaining:0,status:'REPLACED',replaced_by:19};
 const sell={instrument_id:Y,order_id:17,key:'sale',side:'SELL',price_ticks:995,qty_units:40,
  filled_units:10,remaining:30,status:'PARTIAL'};
 const bid={instrument_id:X,order_id:19,key:'change',side:'BUY',price_ticks:1010,qty_units:50,
  filled_units:10,remaining:40,status:'PARTIAL',replaces:17};
 // The desk shows newest orders and executions first. Events run oldest first.
 return {
  orders:[bid,sell,old],
  trades:[
   {id:'second',instrument_id:X,side:'BUY',price_ticks:1010,qty_units:10},
   {id:'sale',instrument_id:Y,side:'SELL',price_ticks:995,qty_units:10},
   {id:'first',instrument_id:X,side:'BUY',price_ticks:1000,qty_units:30}
  ],
  order_events:[
   event('OPEN',2,old),event('FILL',2,old,{execution_id:'first'}),
   event('OPEN',3,sell),event('FILL',3,sell,{execution_id:'sale'}),
   event('AMEND',4,bid,{replaces:17}),event('FILL',4,bid,{execution_id:'second'})
  ]
 };
}

function check(state,selected,current,totals,expected){
 const copy=structuredClone(state);
 const trace=structuredClone(orderTrace(state,selected.instrument_id,selected.order_id));
 assert.deepEqual(state,copy,'inspection mutated the snapshot');
 assert.deepEqual(trace.current,current);
 const {filled,gross,average,heldCash,heldShares}=trace;
 assert.deepEqual({filled,gross,average,heldCash,heldShares},totals);
 assert.deepEqual(trace.events,expected??state.order_events.filter(e=>e.instrument_id===selected.instrument_id));
}

test('either order in the amendment chain reports the same fills and only the current hold',()=>{
 const s=working(),[bid,sell,old]=s.orders;
 // 30 at 1000 and 10 at 1010 give exactly half a minor unit above 1002.
 for(const order of [old,bid]){
  check(s,order,bid,{filled:40n,gross:40100n,average:1003n,heldCash:40400n,heldShares:0n});
 }
 check(s,sell,sell,{filled:10n,gross:9950n,average:995n,heldCash:0n,heldShares:30n});
});

test('the middle of a chain finds both ends without including another bid on the same instrument',()=>{
 const s=working(),[middle]=s.orders;
 Object.assign(middle,{remaining:0,status:'REPLACED',replaced_by:21});
 const end={instrument_id:X,order_id:21,key:'again',side:'BUY',price_ticks:1020,qty_units:50,
  filled_units:50,remaining:0,status:'FILLED',replaces:19};
 const separate={instrument_id:X,order_id:22,key:'separate',side:'BUY',price_ticks:980,qty_units:10,
  filled_units:0,remaining:10,status:'OPEN'};
 s.orders.unshift(separate,end);
 s.trades.unshift({id:'fourth',instrument_id:X,side:'BUY',price_ticks:1020,qty_units:30},
                  {id:'third',instrument_id:X,side:'BUY',price_ticks:1015,qty_units:20});
 s.order_events.push(event('AMEND',5,end,{replaces:19}),event('FILL',5,end,{execution_id:'third'}),
                     event('FILL',5,end,{execution_id:'fourth'}));
 const chain=s.order_events.filter(e=>e.instrument_id===X);
 s.order_events.push(event('OPEN',6,separate));
 check(s,middle,end,{filled:90n,gross:91000n,average:1011n,heldCash:0n,heldShares:0n},chain);
 check(s,separate,separate,{filled:0n,gross:0n,average:null,heldCash:9800n,heldShares:0n},[s.order_events.at(-1)]);
});

test('a canceled replacement retains earlier executions and releases the entire remaining hold',()=>{
 const s=working(),[bid,,old]=s.orders;
 Object.assign(bid,{status:'CANCELED',remaining:0});
 s.order_events.push(event('CANCEL',6,bid));
 check(s,old,bid,{filled:40n,gross:40100n,average:1003n,heldCash:0n,heldShares:0n});
});

test('a fill after cancellation is rejected even when the final share count matches',()=>{
 const s=working(),[bid]=s.orders;
 Object.assign(bid,{status:'CANCELED',remaining:0});
 s.order_events.splice(-1,0,event('CANCEL',4,bid));
 assert.throws(()=>orderTrace(s,X,19));
});

test('a resting bid has no average until the first execution',()=>{
 const bid={instrument_id:X,order_id:17,key:'rest',side:'BUY',price_ticks:995,qty_units:60,
  filled_units:0,remaining:60,status:'OPEN'};
 const s={orders:[bid],trades:[],order_events:[event('OPEN',2,bid)]};
 check(s,bid,bid,{filled:0n,gross:0n,average:null,heldCash:59700n,heldShares:0n});
});

test('gross and reserved cash retain their exact products beyond the safe Number range',()=>{
 const price_ticks=9_999_999_995,qty_units=10_000_010;
 const order={instrument_id:X,order_id:17,key:'large',side:'BUY',price_ticks,qty_units:20_000_020,
  filled_units:qty_units,remaining:qty_units,status:'PARTIAL'};
 const s={orders:[order],trades:[{id:'large',instrument_id:X,side:'BUY',price_ticks,qty_units}],
  order_events:[event('OPEN',2,order),event('FILL',2,order,{execution_id:'large'})]};
 check(s,order,order,{filled:10_000_010n,gross:100_000_099_949_999_950n,average:9_999_999_995n,
  heldCash:100_000_099_949_999_950n,heldShares:0n});
});

test('an instrument-local number cannot resolve to another instrument',()=>{
 assert.throws(()=>orderTrace(working(),Y,19));
});

test('a fork in the amendment chain invalidates all its versions but leaves the other instrument available',()=>{
 const s=working(),[,sell]=s.orders;
 const fork={...s.orders[0],order_id:21,key:'fork',status:'OPEN',filled_units:0,remaining:50};
 s.orders.unshift(fork);
 s.order_events.push(event('AMEND',5,fork,{replaces:17}));
 for(const id of [17,19,21])assert.throws(()=>orderTrace(s,X,id),/Inconsistent order history/);
 check(s,sell,sell,{filled:10n,gross:9950n,average:995n,heldCash:0n,heldShares:30n});
});

test('local receipt numbers may skip refusals but must not run ahead of the confirmed session',()=>{
 const s=working();
 s.sequence=6;
 s.order_events.at(-1).sequence=6;
 assert.equal(orderTrace(s,X,17).gross,40100n);
 s.order_events.at(-1).sequence=7;
 assert.throws(()=>orderTrace(s,X,17),/Inconsistent order history/);
});

test('swapping equal-size executions at compatible prices invalidates both bids',()=>{
 const first={instrument_id:X,order_id:17,key:'first',side:'BUY',price_ticks:1010,qty_units:10,
  filled_units:10,remaining:0,status:'FILLED'};
 const second={...first,order_id:19,key:'second'};
 const s={orders:[second,first],trades:[
  {id:'b',instrument_id:X,side:'BUY',price_ticks:1010,qty_units:10},
  {id:'a',instrument_id:X,side:'BUY',price_ticks:1000,qty_units:10}
 ],order_events:[
  event('OPEN',2,first),event('FILL',2,first,{execution_id:'a'}),
  event('OPEN',3,second),event('FILL',3,second,{execution_id:'b'})
 ]};
 assert.equal(orderTrace(s,X,17).average,1000n);
 assert.equal(orderTrace(s,X,19).average,1010n);
 s.order_events[1].execution_id='b';
 s.order_events[3].execution_id='a';
 for(const id of [17,19])assert.throws(()=>orderTrace(s,X,id),/Inconsistent order history/);
});

test('two different bids cannot claim the same execution even if each quantity reconciles',()=>{
 const s=working(),[bid]=s.orders;
 const chain=s.order_events.filter(e=>e.instrument_id===X);
 const extra={instrument_id:X,order_id:20,key:'unrelated',side:'BUY',price_ticks:1010,qty_units:10,
  filled_units:10,remaining:0,status:'FILLED'};
 s.orders.unshift(extra);
 s.trades.unshift({...s.trades[0],id:'third'});
 s.order_events.push(event('OPEN',5,extra),event('FILL',5,extra,{execution_id:'third'}));
 check(s,bid,bid,{filled:40n,gross:40100n,average:1003n,heldCash:40400n,heldShares:0n},chain);
 check(s,extra,extra,{filled:10n,gross:10100n,average:1010n,heldCash:0n,heldShares:0n},s.order_events.slice(-2));
 s.trades.shift();
 s.order_events.at(-1).execution_id='second';
 for(const id of [17,20])assert.throws(()=>orderTrace(s,X,id));
});

for(const [name,change] of [
 ['a duplicate order number within an instrument',s=>s.orders.push({...s.orders[0]})],
 ['a dangling replacement',s=>s.orders[2].replaced_by=23],
 ['a missing reverse link',s=>delete s.orders[0].replaces],
 ['a replacement with a different side',s=>s.orders[0].side='SELL'],
 ['a reversed order list',s=>s.orders.reverse()],
 ['an open event claiming a predecessor',s=>s.order_events[0].replaces=15],
 ['an amendment targeting the wrong predecessor',s=>s.order_events[4].replaces=16],
 ['a missing execution',s=>s.trades.pop()],
 ['an execution without an order event',s=>s.trades.push({...s.trades[0],id:'orphan'})],
 ['a duplicate execution ID',s=>s.trades.push({...s.trades[0]})],
 ['a fill referencing another instrument',s=>s.order_events[1].execution_id='sale'],
 ['an unresolved order event',s=>s.order_events[1].order_id=99],
 ['a fill before its order in the same receipt',s=>s.order_events.splice(0,2,s.order_events[1],s.order_events[0])],
 ['an omitted fill event',s=>s.order_events.pop()],
 ['a duplicate fill event',s=>s.order_events.push({...s.order_events.at(-1)})],
 ['a reversed history',s=>s.order_events.reverse()],
 ['an earlier receipt after a later one',s=>s.order_events.at(-1).sequence=2],
 ['an execution above the buy limit',s=>s.trades[0].price_ticks=1015],
 ['an inconsistent fill quantity',s=>s.trades[0].qty_units=20],
 ['an inconsistent working hold',s=>s.orders[0].remaining=50]
]){
 test('refuses '+name,()=>{
  const s=working();
  change(s);
  assert.throws(()=>orderTrace(s,X,17));
 });
}
