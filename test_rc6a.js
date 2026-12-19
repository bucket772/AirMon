const assert=require('assert/strict'),fs=require('fs'),vm=require('vm');
class E{
 constructor(tag=''){this.tag=tag;this.children=[];this.value='';this.style={};this.checked=false;this.disabled=false;this.textContent='';this.open=false}
 append(...xs){this.children.push(...xs)}
 replaceChildren(...xs){this.children=xs}
 querySelectorAll(s){return this.children.flatMap(e=>typeof e==='object'?[...(e.tag==='input'&&e.type==='checkbox'&&e.checked?[e]:[]),...e.querySelectorAll(s)]:[])}
 setAttribute(k,v){this[k]=v}
 addEventListener(){}
}
(async()=>{
 const cfg={receivers:{1:{mode:'off',serial:'',active:'Airport'},2:{mode:'airband',serial:'B',active:'Airport'}},zones:{Airport:{channels:[{mhz:124.35,label:'Tower'}]}}};
 let devices=[{serial:'A',type:'RTL-SDR'},{serial:'B',type:'RTL-SDR'}];
 const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new E());return nodes.get(id)};
 $('csv').value='frequency_mhz,mode,label\n';
 const document={getElementById:$,createElement:t=>new E(t),createTextNode:t=>t};
 const ctx=vm.createContext({document,sessionStorage:{getItem:()=>'',setItem:()=>{}},fetch:async u=>({ok:true,json:async()=>u==='/api/hardware'?{devices}:cfg}),console});
 const station=fs.readFileSync('station.html','utf8');const script=station.match(/<script>\s*const \$=id=>[\s\S]*?<\/script>/)[0].replace(/^<script>|<\/script>$/g,'');
 vm.runInContext(script,ctx);await new Promise(r=>setImmediate(r));
 const checks=()=>$('devices').children.map(e=>e.children[0]).filter(e=>e.tag==='input');
 assert.deepEqual(checks().map(e=>[e.value,e.checked]),[['A',false],['B',true]]);
 checks()[0].checked=true;checks()[1].checked=false;
 await vm.runInContext('load()',ctx);
 assert.deepEqual(checks().map(e=>[e.value,e.checked]),[['A',true],['B',false]]);
 checks()[0].checked=false;$('csv').value='frequency_mhz,mode,label\n';
 await vm.runInContext('load()',ctx);
 assert.deepEqual(checks().map(e=>e.checked),[false,false]);assert.equal($('csv').value,'frequency_mhz,mode,label\n');
 await $('restore').onclick();
 assert.deepEqual(checks().map(e=>e.checked),[false,true]);assert.match($('csv').value,/124.35/);
 checks()[0].checked=true;devices=[devices[1]];
 await vm.runInContext('load()',ctx);assert.match($('result').textContent,/Selection unavailable: A/);
 const deck=fs.readFileSync('deck.html','utf8');const piece=deck.slice(deck.indexOf('const receiverCards='),deck.indexOf('\nfunction render(){'));
 let clock=1000,clicked='',rec={1:{mode:'off'},2:{mode:'airband',active:'Airport'}};
 const c=vm.createContext({document,$,performance:{now:()=>clock},lastStatusPaint:0,channels:[],receiverHealth:{2:{mode:'airband',state:'online'}},window:{AirMonZones:{receiver:i=>rec[i],open:i=>clicked=i}},connected:true,metricAt:1000,lastSignal:new Map(),signalDetected:()=>false,sourceSQL:{},hardware:{},displayZone:z=>z});
 vm.runInContext(piece+'\nrenderReceiverStatus()',c);
 const first=$('receiverStatus').children[1].children[1].children[1];
 assert.equal(first.textContent,'Change');first.onclick();assert.equal(clicked,'2');
 clock+=600;vm.runInContext('renderReceiverStatus()',c);
 assert.equal($('receiverStatus').children[1].children[1].children[1],first);
 assert.equal($('receiverStatus').children[0].children[1].children[1].textContent,'Change');
 console.log('PASS: hardware refresh preserves selections and intentional deselection; Restore resets; missing selection surfaced; stable per-RX zone buttons');
})().catch(e=>{console.error(e);process.exitCode=1});
