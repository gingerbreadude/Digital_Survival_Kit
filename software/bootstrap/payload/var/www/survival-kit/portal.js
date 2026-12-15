for(const [id,port] of [["wikipedia-link","8080"],["radio-link","8092"]]){
 const url=new URL(location.href);url.port=port;url.pathname="/";url.search="";url.hash="";
 document.getElementById(id).href=url.href;
}
async function updatePortalStatus(){
 try{
  const response=await fetch("/health/status.json",{cache:"no-store",signal:AbortSignal.timeout(3000)});
  if(!response.ok)return;
  const data=await response.json(), now=Date.parse(response.headers.get("Date"))/1000;
  if(!Number.isFinite(now)||Math.abs(now-data.sample)>20)return;
  document.getElementById("kit-status").textContent=data.fix_age!==null&&data.fix_age<10?"GPS ready · Kit online":"Kit online";
 }catch{}
}
updatePortalStatus();
