maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
const areaMap = new maplibregl.Map({container:"area-map",center:[0,20],zoom:2,
 style:{version:8,glyphs:location.origin+"/maps/fonts/{fontstack}/{range}.pbf",sources:{world:{type:"vector",url:"pmtiles://" + new URL("/maps/world.pmtiles",location.href),attribution:"© OpenStreetMap contributors · Protomaps"}},
 layers:[{id:"bg",type:"background",paint:{"background-color":"#faf6e9"}},{id:"water",type:"fill",source:"world","source-layer":"water",paint:{"fill-color":"#8ec6e1"}},{id:"roads",type:"line",source:"world","source-layer":"roads",paint:{"line-color":"#ad9167","line-width":1}},{id:"places",type:"symbol",source:"world","source-layer":"places",layout:{"text-field":["coalesce",["get","name"],""],"text-font":["Noto Sans Regular"],"text-size":13},paint:{"text-color":"#26343a","text-halo-color":"#fff","text-halo-width":1.5}}]}});
areaMap.addControl(new maplibregl.NavigationControl());
const el=id=>document.getElementById(id);
let installed=[], chosen=null;
const previewNotice=document.createElement("p");previewNotice.id="preview-map-message";previewNotice.setAttribute("role","status");el("area-map").after(previewNotice);
const coversPoint=(region,point)=>region.bbox[0]<=point.lon&&point.lon<=region.bbox[2]&&region.bbox[1]<=point.lat&&point.lat<=region.bbox[3];
function smallestAreaAt(regions,point){
 return regions.filter(r=>coversPoint(r,point)).sort((a,b)=>(a.bbox[2]-a.bbox[0])*(a.bbox[3]-a.bbox[1])-(b.bbox[2]-b.bbox[0])*(b.bbox[3]-b.bbox[1]))[0];
}
let previewArchive="";
async function previewArea(region){
 const path=region?"/maps/regions/"+region.id+"/map.pmtiles":"/maps/world.pmtiles";
 const url=new URL(path,location.href);
 if(previewArchive!==url.href){
  const apply=()=>{areaMap.getSource("world").setUrl("pmtiles://"+url.href);};
  if(areaMap.getSource("world"))apply();else areaMap.once("style.load",apply);
  previewArchive=url.href;
 }
 try{
  const r=await fetch(url,{method:"HEAD",cache:"no-store",signal:AbortSignal.timeout(4000)});
  if(previewArchive!==url.href)return;
  previewNotice.textContent=r.ok?(region?"Preview uses a saved local map. Outside its coverage, the preview will be blank.":""):
   "No saved preview map covers this view. The kit can still center on its GPS position; download an area or the worldwide basemap to see map features.";
 }catch{previewNotice.textContent="Preview map unavailable. Check saved map downloads.";}
}
function box(){const b=areaMap.getBounds();return [b.getWest(),b.getSouth(),b.getEast(),b.getNorth()].map(n=>Number(n.toFixed(5)));}
areaMap.on("moveend",()=>{el("bounds").textContent="Area bounds · "+box().join(", ");});
async function api(path,data) {
 const r=await fetch("regions"+path,data===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json","X-Kit-Map-Update":"1"},body:JSON.stringify(data)});
 if(!r.ok)throw new Error(await r.text());
 return r;
}
async function act(fn){try{await fn();}catch(e){el("region-message").textContent=e.message;}}
el("use-gps").onclick=()=>act(async()=>{
 const r=await fetch("/maps/position.json",{cache:"no-store"});const p=await r.json();
 if(!Number.isFinite(p.lat)||!Number.isFinite(p.lon))throw new Error("A live kit position is unavailable.");
 const data=await(await api("")).json();
 await previewArea(smallestAreaAt(data.regions,p));
 areaMap.jumpTo({center:[p.lon,p.lat],zoom:10});
});
el("create").onclick=()=>act(async()=>{
 if(!el("area-name").value.trim())throw new Error("Give this area a name first.");
 el("region-message").textContent=await(await api("/create",{name:el("area-name").value.trim(),bbox:box(),terrain:el("terrain").checked,activate:el("activate").checked})).text();
 await refresh();
});
function button(label,fn){const b=document.createElement("button");b.textContent=label;b.onclick=()=>act(fn);return b;}
function renderAreas(data){
 el("area-list").replaceChildren();
 for(const region of data.regions){
  const row=document.createElement("article");row.className="panel";
  const title=document.createElement("h3");title.textContent=region.name+(data.active===region.id?" · Default local area":"");
  const note=document.createElement("p");note.textContent="Build "+region.build+" · "+(region.terrain?"Terrain saved":"Basemap saved")+" · "+region.topos.length+" topo sheets";
  const link=document.createElement("a");link.href="/maps/?region="+region.id;link.textContent="Open map";
  row.append(title,note,link," ",button("Use as default",async()=>{await api("/active",{id:region.id});await refresh();})," ",
    button("Find US topo sheets",async()=>{el("region-message").textContent="Searching USGS…";const sheets=await(await api("/topos",{id:region.id})).json();chosen=region;
     el("topo-panel").hidden=false;el("topo-title").textContent=region.name+" · "+sheets.sheets.length+" sheets found";
     el("sheets").replaceChildren();
     for(const sheet of sheets.sheets){const label=document.createElement("label"),input=document.createElement("input");input.type="checkbox";input.value=sheet.key;label.append(input," "+sheet.title+" · "+sheet.date.slice(0,10));el("sheets").append(label);}
     el("region-message").textContent=sheets.sheets.length?"Select the topo sheets you want below.":"No USGS topo sheets were found for this area.";
     el("topo-panel").scrollIntoView({behavior:"smooth"});}));
  row.append(" ",button("Download current map data",async()=>{el("area-name").value=region.name;areaMap.fitBounds([[region.bbox[0],region.bbox[1]],[region.bbox[2],region.bbox[3]]],{padding:0,animate:false});el("terrain").checked=region.terrain;el("region-message").textContent="Area loaded above. Adjust its bounds if needed, then select Download this area to save a new edition.";window.scrollTo({top:0,behavior:"smooth"});}));
  if(region.topos.length){const topo=document.createElement("a");topo.href="/maps/regions/"+region.id+"/topo.html";topo.textContent="Open saved topo sheets";row.append(" ",topo);}
  el("area-list").append(row);
 }
 if(!data.regions.length)el("area-list").textContent="No local areas installed yet. Frame a region above to download one.";
}
el("select-sheets").onclick=()=>{[...el("sheets").querySelectorAll("input")].forEach((c,i)=>{c.checked=i<40;});};
el("download-sheets").onclick=()=>act(async()=>{
 if(!chosen)throw new Error("Choose an installed area first.");
 const sheets=[...el("sheets").querySelectorAll("input:checked")].map(c=>c.value);
 el("region-message").textContent=await(await api("/download-topos",{id:chosen.id,sheets})).text();await refresh();
});
let signature="";
async function refresh(){
 try {const data=await(await api("")).json();el("region-status").textContent=data.job.state+" · "+data.job.detail;el("space").textContent=(data.free/1e9).toFixed(1)+" GB free";
 const next=JSON.stringify([data.regions,data.active]);if(signature!==next){signature=next;renderAreas(data);}
 el("create").disabled=data.job.state==="Downloading";el("download-sheets").disabled=data.job.state==="Downloading";
 }catch(e){el("region-status").textContent="Area service unavailable. "+e.message;}
}
refresh();setInterval(refresh,4000);


el("auto-local").onclick=()=>act(async()=>{await api("/active",{id:null});await refresh();el("region-message").textContent="Automatic selection enabled. The map chooses a saved area containing the kit’s live GPS position, or World.";});
(async()=>{
 try{
  const data=await(await api("")).json();
  const chosen=data.regions.find(r=>r.id===data.active);
  if(chosen){await previewArea(chosen);areaMap.fitBounds([[chosen.bbox[0],chosen.bbox[1]],[chosen.bbox[2],chosen.bbox[3]]],{padding:20,animate:false});return;}
  const response=await fetch("/maps/position.json",{cache:"no-store"});
  const fix=await response.json();
  if(Number.isFinite(fix.lat)&&Number.isFinite(fix.lon)){await previewArea(smallestAreaAt(data.regions,fix));areaMap.jumpTo({center:[fix.lon,fix.lat],zoom:9});}
  else await previewArea(null);
 }catch{}
})();
