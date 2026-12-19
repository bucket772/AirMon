const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert/strict'),path=require('path');
(async()=>{
const b=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
try{
const page=await b.newPage({viewport:{width:900,height:820}});
const errors=[];page.on('pageerror',e=>errors.push(e.message));
let sock,acars=false,opens=0;
let cfg={receivers:{1:{mode:'airband',serial:'A',active:'Airport',sample_rate:2400000},2:{mode:'acars',serial:'B',active:'Data',sample_rate:2400000}},zones:{Airport:{center_mhz:124.35,modulation:'am',channels:[{mhz:124.35}]},Center:{center_mhz:125.45,modulation:'am',channels:[{mhz:125.45}]},Data:{center_mhz:131.725,modulation:'am',channels:[{mhz:131.725}]}}};
await page.routeWebSocket('ws://127.0.0.1:8093/deck-audio',ws=>{sock=ws;opens++});
const files={8091:{'/':'deck.html','/setup':'setup_home.html','/statistics':'statistics.html','/hardware':'setup.html','/station':'station.html'},8092:{'/':'index.html'},8094:{'/':'adsb.html'},8095:{'/':'acars.html'}};
await page.route('http://127.0.0.1:**',r=>{
const u=new URL(r.request().url()),f=files[u.port]?.[u.pathname];
if(['/control-ui.js','/zone-switch.js'].includes(u.pathname))return r.fulfill({status:200,contentType:'application/javascript',body:fs.readFileSync(u.pathname.slice(1))});
if(u.pathname==='/api/access')return r.fulfill({status:200,contentType:'application/json',body:JSON.stringify({mode:'trusted-lan',authorized:true,token_valid:false})});
if(u.pathname==='/api/receiver-settings')return r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(cfg)});
if(u.pathname==='/api/hardware')return r.fulfill({status:200,contentType:'application/json',body:JSON.stringify({devices:[{serial:'A',type:'RTL-SDR'},{serial:'B',type:'RTL-SDR'}]})});
if(u.pathname==='/api/receiver-assign'){const d=r.request().postDataJSON();assert.equal(d.receiver,'1');assert.equal(d.zone,'Center');cfg.receivers[1].active=d.zone;return r.fulfill({status:200,contentType:'application/json',body:JSON.stringify({message:'RX1 switched'})});}
if(f)return r.fulfill({status:200,contentType:'text/html',body:fs.readFileSync(f)});
return r.fulfill({status:200,contentType:'application/json',headers:{'access-control-allow-origin':'*'},body:'{}'});
});
await page.goto('http://127.0.0.1:8091/');
await page.waitForFunction(()=>document.getElementById('start')!==null);
await page.waitForFunction(()=>window.AirMonAccess?.trusted);
await page.getByRole('button',{name:'Change RX1'}).click();
await page.locator('#zoneSwitchPick').selectOption('Center');
await page.getByRole('button',{name:'Apply',exact:true}).click();
await page.getByText('RX1 switched',{exact:true}).waitFor();
assert.equal(cfg.receivers[2].active,'Data');
assert.equal(await page.locator('#token').isVisible(),false);
await page.locator('#zoneSwitchCancel').click();
await page.waitForTimeout(300);
const telemetry=()=>sock?.send(JSON.stringify({channels:[],receiver_health:{1:{mode:'airband',state:'online'},2:{mode:acars?'acars':'off',state:'online'}},metrics:{},activity:[],hardware:{},source_squelch:{},rf_windows:{}}));
telemetry();await page.waitForTimeout(200);
assert.equal(await page.locator('#miniAcars').isVisible(),false);
acars=true;telemetry();await page.waitForTimeout(250);assert.equal(await page.locator('#miniAcars').isVisible(),true);
await page.locator('#start').click();await page.waitForFunction(()=>document.getElementById('start').textContent==='AUDIO ON');
await page.locator('.mainnav a').filter({hasText:'Setup'}).click();await page.frameLocator('#pageView').locator('h1').waitFor();
assert.equal(await page.locator('#start').textContent(),'AUDIO ON');
assert.equal(opens,1);
await page.locator('.mainnav a').filter({hasText:'Engineering'}).click();
const frame=page.frameLocator('#pageView');await frame.locator('#sqlTrace').waitFor({state:'attached'});
await frame.locator('#sqlTrace summary').click();telemetry();
await frame.locator('#traceStart').click();telemetry();
await frame.locator('#traceStop').click();
await page.waitForTimeout(200);
assert.equal(await frame.locator('#traceDownload').isEnabled(),true);
await page.locator('.mainnav a').filter({hasText:'Flight Deck'}).click();assert.equal(await page.locator('#deckView').isVisible(),true);
assert.equal(opens,1);assert.equal(await page.locator('#start').textContent(),'AUDIO ON');
console.log('Browser smoke: ACARS optional, persistent audio, Engineering trace controls, navigation. Page errors:',errors);
assert.deepEqual(errors,[]);
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
