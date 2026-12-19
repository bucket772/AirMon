(() => {
  const input=document.getElementById('token');
  if(!input)return;
  const serialPage=location.pathname==='/hardware';
  const label=input.closest('label')||document.querySelector('label[for="token"]');
  const anchor=input.closest('label')||input;
  const box=document.createElement('div');
  box.style.cssText='display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:8px 0;font-size:14px';
  const state=document.createElement('span');state.setAttribute('role','status');
  const verify=document.createElement('button');verify.type='button';verify.textContent='Verify token';
  const forget=document.createElement('button');forget.type='button';forget.textContent='Forget token';
  box.append(state,verify,forget);anchor.after(box);
  const key='airmon050-token';let trusted=false,revision=0;
  window.AirMonAccess={get trusted(){return trusted}};
  try{if(!input.value)input.value=sessionStorage.getItem(key)||''}catch(e){}
  function remember(){try{sessionStorage.setItem(key,input.value.trim())}catch(e){}}
  function display(s,color){state.textContent=s;state.style.color=color}
  async function check(){
    const seq=++revision;verify.disabled=true;
    try{
      const r=await fetch('/api/access',{method:'POST',headers:{'Content-Type':'application/json','X-AirMon-Token':input.value.trim()},body:'{}',cache:'no-store'});
      const d=await r.json();if(seq!==revision)return;
      trusted=d.mode==='trusted-lan'&&d.authorized===true;
      const hide=trusted&&!serialPage;
      input.hidden=hide;input.style.display=hide?'none':'';if(label){label.hidden=hide;label.style.display=hide?'none':''};input.required=!hide&&input.dataset.wasRequired==='true';
      verify.hidden=hide;forget.hidden=hide;
      if(trusted)display(serialPage?'Trusted LAN · token needed only for EEPROM'+(d.token_valid?' (verified)':''):'Trusted LAN · controls enabled','#91d8a2');
      else if(d.authorized)display('Token verified · controls unlocked','#91d8a2');
      else display(input.value?'Token not accepted · check token':'Controls locked · enter token','#ffc16b');
    }catch(e){if(seq===revision){trusted=false;input.hidden=false;input.style.display='';if(label){label.hidden=false;label.style.display=''};display('Control status unavailable','#ff7777')}}
    finally{if(seq===revision)verify.disabled=false}
  }
  input.dataset.wasRequired=String(input.required);
  input.addEventListener('input',()=>{remember();trusted=false;revision++;verify.disabled=false;display('Token changed · verify','#ffc16b')});
  verify.onclick=()=>{remember();check()};
  forget.onclick=()=>{input.value='';input.dispatchEvent(new Event('input'));check()};
  const legacy=document.getElementById('forget');if(legacy)legacy.hidden=true;
  check();
})();
