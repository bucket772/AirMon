(() => {
  const $=id=>document.getElementById(id),dialog=$('zoneSwitchDialog'),pick=$('zoneSwitchPick'),apply=$('zoneSwitchApply'),cancel=$('zoneSwitchCancel'),status=$('zoneSwitchStatus'),mode=$('receiverMode'),radio=$('receiverRadio');
  if(!dialog)return;
  let cfg=null,expected=null,receiver=null,busy=false,opening=false,seq=0,devices=[];
  function message(s,bad=false){status.textContent=s;status.style.color=bad?'#ffaaa0':'#b8d9bf'}
  function acarsZone(c,n){return Object.values(c.receivers).some(x=>x.mode==='acars'&&x.active===n)||/^Station RX[12] acars(?: |$)/.test(n)}
  function reason(c,r,n,z,m){
    if(acarsZone(c,n)!==(m==='acars'))return 'Different decoder mode';
    if(z.modulation!=='am'||z.channels.some(x=>x.mhz<118||x.mhz>137))return 'Not VHF AM';
    if(z.channels.some(x=>Math.abs(x.mhz-z.center_mhz)*1e6>r*.4-12500+1e-6))return 'Outside receiver bandwidth';
    return '';
  }
  function option(parent,value,label,disabled=false){const o=document.createElement('option');o.textContent=label;o.value=value;o.disabled=disabled;parent.append(o)}
  function assignedElsewhere(serial){return Object.entries(expected.receivers).some(([i,r])=>i!==receiver&&r.mode!=='off'&&r.serial===serial)}
  function eligible(d,m){return d.serial&&devices.filter(x=>x.serial===d.serial).length===1&&!assignedElsewhere(d.serial)&&(d.type==='RTL-SDR'||(m==='airband'&&d.type==='SDRplay RSP1B'))}
  function update(){
    const m=mode.value,r=expected.receivers[receiver],off=m==='off';
    $('receiverRadioField').style.display=off?'none':'block';$('receiverZoneField').style.display=off?'none':'block';
    const prior=radio.value;radio.replaceChildren();option(radio,'','Select radio');
    if(!off){
      for(const d of devices)option(radio,d.serial,(d.name||d.type)+' · '+(d.serial||'No serial')+(assignedElsewhere(d.serial)?' — assigned elsewhere':!eligible(d,m)?' — unavailable for this mode':''),!eligible(d,m));
      const options=devices.filter(d=>eligible(d,m));
      radio.value=options.some(d=>d.serial===prior)?prior:options.some(d=>d.serial===r.serial)?r.serial:options.length===1?options[0].serial:'';
    }
    const prev=pick.value;pick.replaceChildren();if(m==='acars')option(pick,'','Standard ACARS · 5 frequencies');else option(pick,'','Select saved voice zone');
    const rate=r.serial===radio.value&&r.mode===m?r.sample_rate:2400000;
    for(const [n,z] of Object.entries(expected.zones)){
      if(acarsZone(expected,n)!==(m==='acars'))continue;
      const why=reason(expected,rate,n,z,m);option(pick,n,n+' · '+z.channels.length+' ch'+(why?' — '+why:''),!!why)
    }
    const good=n=>[...pick.options].some(o=>o.value===n&&!o.disabled);
    pick.value=prev&&good(prev)?prev:good(r.active)?r.active:'';
    validate();
  }
  function validate(){
    const m=mode.value,r=expected.receivers[receiver],off=m==='off',validRadio=devices.some(d=>d.serial===radio.value&&eligible(d,m));
    const valid=off||(validRadio&&(m==='acars'||!!pick.value)&&[...pick.options].some(o=>o.value===pick.value&&!o.disabled));
    apply.disabled=busy||!valid;
    message(off?'This will stop and unassign only RX'+receiver+'.':!validRadio?'Choose an available, compatible radio.':!valid?'Choose a compatible saved zone.':'Apply changes to RX'+receiver+' only.');
  }
  async function refresh(){
    const id=++seq,res=await fetch('/api/receiver-settings',{cache:'no-store'});
    if(!res.ok)throw Error('Configuration unavailable');
    const c=await res.json();if(id===seq){cfg=c;document.dispatchEvent(new CustomEvent('airmon:receiver-config',{detail:c}))}return c;
  }
  async function open(i){
    if(opening||busy||dialog.open)return;opening=true;
    try{
      const [c,h]=await Promise.all([refresh(),fetch('/api/hardware',{cache:'no-store'})]);
      if(!h.ok)throw Error('Hardware inventory unavailable');
      expected=c;devices=(await h.json()).devices;const r=c.receivers[i];if(!r)return;
      receiver=i;$('zoneSwitchTitle').textContent='Configure RX'+i;$('zoneSwitchCurrent').textContent='Current: '+(r.mode==='off'?'Unassigned':r.active);
      mode.disabled=radio.disabled=pick.disabled=cancel.disabled=false;
      mode.value=r.mode==='off'?'airband':r.mode;radio.replaceChildren();pick.replaceChildren();
      update();dialog.showModal();
    }catch(e){alert(e.message)}finally{opening=false}
  }
  mode.onchange=radio.onchange=update;pick.onchange=validate;
  cancel.onclick=()=>{if(!busy)dialog.close()};
  dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault()});
  dialog.addEventListener('close',()=>{expected=null;receiver=null;refresh().catch(()=>{})});
  apply.onclick=async()=>{
    if(busy||!expected||apply.disabled)return;
    const token=$('token').value.trim();
    if(!window.AirMonAccess?.trusted&&!token){message('Enter and verify your control token, or enable Trusted LAN on the host.',true);return}
    const i=receiver,m=mode.value;busy=true;mode.disabled=radio.disabled=pick.disabled=apply.disabled=cancel.disabled=true;$('editSavedZones').style.pointerEvents='none';message('Applying RX'+i+'…');
    try{
      const res=await fetch('/api/receiver-assign',{method:'POST',headers:{'Content-Type':'application/json','X-AirMon-Token':token},body:JSON.stringify({receiver:i,mode:m,serial:m==='off'?'':radio.value,zone:pick.value,expected})});
      const d=await res.json();if(!res.ok)throw Error(d.error||'Apply failed');
      expected=await refresh();$('zoneSwitchCurrent').textContent='Current: '+(expected.receivers[i].mode==='off'?'Unassigned':expected.receivers[i].active);message(d.message);
    }catch(e){message(e.message+' Close and reopen to refresh the configuration.',true)}
    finally{busy=false;cancel.disabled=false;$('editSavedZones').style.pointerEvents=''}
  };
  window.AirMonZones={receiver:i=>cfg?.receivers[i],open};
  refresh().catch(()=>{});
  document.addEventListener('deck-view',()=>{if(!dialog.open&&!opening&&!busy&&!$('deckView')?.hidden)refresh().catch(()=>{})});
  setInterval(()=>{if(!dialog.open&&!opening&&!busy)refresh().catch(()=>{})},5000);
})();
