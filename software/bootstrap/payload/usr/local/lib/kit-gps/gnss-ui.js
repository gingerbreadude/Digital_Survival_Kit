const gnssMode=document.querySelector("#gnss-mode");
const gnssApply=document.querySelector("#gnss-apply");
const gnssStatus=document.querySelector("#gnss-status");
let changing=false;
gnssApply.onclick=async()=>{
 try{
  const r=await fetch("gnss",{method:"POST",headers:{"X-Kit-Map-Update":"1","Content-Type":"application/json"},body:JSON.stringify({mode:gnssMode.value})});
  gnssStatus.textContent=await r.text();
  if(r.ok)changing=true;
 }catch{gnssStatus.textContent="Receiver controls unavailable.";}
};
async function refreshGNSS(){
 try{
  const r=await fetch("gnss",{cache:"no-store"});if(!r.ok)throw new Error();
  const d=await r.json();
  gnssApply.disabled=d.busy;gnssMode.disabled=d.busy;
  if(d.busy||changing){gnssStatus.textContent=d.detail;}
  if(!d.busy&&changing){gnssMode.value=d.mode;changing=false;}
  if(!changing&&document.activeElement!==gnssMode&&!d.busy&&!gnssStatus.textContent){gnssMode.value=d.mode;gnssStatus.textContent=d.detail;}
 }catch{gnssStatus.textContent="Receiver controls unavailable.";}
 setTimeout(refreshGNSS,2000);
}
refreshGNSS();
