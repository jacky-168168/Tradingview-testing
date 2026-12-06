// Browser implementation regression tests: K-bar chronology and stop-first semantics.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const file = __dirname + '/../docs/reversal-hunter/index.html';
const html = fs.readFileSync(file, 'utf8');
const found = html.match(/<script>([\s\S]*?)<\/script>/);
assert(found, 'Inline static browser engine must be present');
new vm.Script(found[1]);  // syntax validation
const elements = new Map();
const stub = () => ({textContent:'',innerHTML:'',value:'',className:'',replaceChildren(){},append(){},
  addEventListener(){},getContext(){return {clearRect(){},beginPath(){},stroke(){},fillRect(){},fill(){},lineTo(){},moveTo(){},fillText(){}}}});
const document = {getElementById(id){if(!elements.has(id)) elements.set(id,stub());return elements.get(id);},createElement:()=>stub()};
const ctx = vm.createContext({document,fetch:()=>Promise.resolve({ok:false}),console,Date,Math,Intl,Number,Map,Set,JSON});
vm.runInContext(found[1],ctx);
const bars=[];
for(let i=0;i<=260;i++){
 const hour=9+Math.floor(i/60),minute=i%60;
 const time=String(hour).padStart(2,'0')+':'+String(minute).padStart(2,'0');
 bars.push({date:'2026-12-04',at:'2026-12-04 '+time,time,o:100,h:100.1,l:99.9,c:100,long:false,short:false,atr:1});
}
bars[59].long=true;bars[60].h=104;bars[60].l=98;
ctx.sample=bars;
let result=vm.runInContext('sim(sample,1.5,2)',ctx);
assert.equal(result.stats.n,1);
assert.equal(result.trades[0].reason,'ATR_STOP');
assert.equal(result.trades[0].entry_time,'2026-12-04 10:00');
ctx.sample[59].long=false;ctx.sample[60].l=99.9;ctx.sample[60].h=100.1;
ctx.sample[90].short=true;
result=vm.runInContext('sim(sample,1.5,2)',ctx);
assert.equal(result.stats.n,0,'10:30 signal must not fill 10:31');
ctx.sample[90].short=false;ctx.sample[89].long=true;
result=vm.runInContext('sim(sample,1.5,2)',ctx);
assert.equal(result.stats.n,1);
assert.equal(result.trades[0].entry_time,'2026-12-04 10:30');
assert.equal(result.trades[0].reason,'13:20_FORCE');
console.log('RH browser JS syntax, stop-first, 10:30 boundary and forced exit: PASS');
