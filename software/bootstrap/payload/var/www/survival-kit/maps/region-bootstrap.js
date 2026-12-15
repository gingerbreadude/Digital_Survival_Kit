(async()=>{
 const requested=new URLSearchParams(location.search);
 let catalog={regions:[],active:null},fix=null;
 try{const r=await fetch("regions/catalog.json",{cache:"no-store"});if(r.ok)catalog=await r.json();}catch{}
 try{const r=await fetch("position.json",{cache:"no-store",signal:AbortSignal.timeout(2500)});if(r.ok)fix=await r.json();}catch{}
 const contains=r=>fix && Number.isFinite(fix.lat)&&Number.isFinite(fix.lon)&&r.bbox[0]<=fix.lon&&fix.lon<=r.bbox[2]&&r.bbox[1]<=fix.lat&&fix.lat<=r.bbox[3];
 const automatic=catalog.regions.filter(contains).sort((a,b)=>(a.bbox[2]-a.bbox[0])*(a.bbox[3]-a.bbox[1])-(b.bbox[2]-b.bbox[0])*(b.bbox[3]-b.bbox[1]))[0];
 const explicit=requested.has("region")||requested.has("coverage");
 const key=requested.get("region");
 const preferred=catalog.regions.find(r=>r.id===catalog.active);
 const selected=explicit?catalog.regions.find(r=>r.id===key):(preferred ?? automatic);
 window.kitRegion=selected ?? null;
 window.kitMapCenter=fix&&Number.isFinite(fix.lon)&&Number.isFinite(fix.lat)?[fix.lon,fix.lat]:[0,20];
 const toolbar=document.querySelector(".toolbar");
 const select=document.createElement("select");select.setAttribute("aria-label","Offline map area");
 select.add(new Option("Automatic near kit","auto"));select.add(new Option("World","world"));
 for(const r of catalog.regions)select.add(new Option(r.name,r.id));
 select.value=explicit?(selected?.id??"world"):preferred?preferred.id:"auto";
 select.onchange=()=>{location.href=select.value==="auto"?"?":select.value==="world"?"?coverage=world":"?region="+select.value;};
 toolbar.insertBefore(select,document.querySelector("#locate"));
 document.querySelector("#coverage-title").textContent=selected?selected.name:"Worldwide offline map";
 const archive=new URL(selected?"regions/"+selected.id+"/map.pmtiles":"world.pmtiles",location.href);
 try{
  const available=await fetch(archive,{method:"HEAD",cache:"no-store",signal:AbortSignal.timeout(4000)});
  if(!available.ok){
   const notice=document.createElement("p");notice.id="map-archive-notice";notice.className="panel";notice.setAttribute("role","alert");
   notice.append(document.createTextNode(selected?"This saved map is unavailable. Choose another saved area or add maps in ":"No worldwide map is saved yet. Choose a downloaded area above or add maps in "));
   const manager=document.createElement("a");manager.href="/manager/maps/";manager.textContent="Map Administration";notice.append(manager,document.createTextNode("."));
   document.querySelector("#map").before(notice);
  }
 }catch{}
 const topo=document.createElement("a");topo.textContent="Topo sheets";topo.href=selected?.topos.length?"regions/"+selected.id+"/topo.html":"/topo/";toolbar.append(topo);
 for(const script of ["maps.js?v=dynamic-area-1","field-tools.js?v=dynamic-area-1","waypoints.js"]){
  await new Promise((resolve,reject)=>{const s=document.createElement("script");s.src=script;s.onload=resolve;s.onerror=reject;document.body.append(s);});
 }
})().catch(()=>{document.querySelector("#status").textContent="Map controls could not load. Reload this page.";});

