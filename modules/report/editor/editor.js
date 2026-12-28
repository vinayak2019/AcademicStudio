"use strict";
const el=id=>document.getElementById(id);
const post=(type,data={})=>window.parent.postMessage({isStreamlitMessage:true,type,...data},"*");
const uid=(prefix="r-")=>prefix+(crypto.randomUUID?crypto.randomUUID():Math.random().toString(36).slice(2)+Date.now()).toLowerCase().replace(/[^a-z0-9_-]/g,"");
const session=uid("s-");
let state=null,revision=0,seq=0,eventId=0,events=[],inFlight=null,dirty=false,queued=false,submitted=false,submitQueued=false,initialized=false,stopped=false;
let visibleMs=0,hiddenMs=0,lastTick=performance.now(),lastHidden=document.hidden,saveTimer,alertTimer,lastFocus=false;
const editors=[],outlineButtons=[];
let pendingUploads=0,active=null,lastRange=null,styles={},references={style:"american-chemical-society",items:[],included:[]},bib=[],seenImport="",editScreen="normal",frameRestore=null,fullscreenBusy=false;
const MAX_IMG=750000,MAX_HTML=12000000,MAX_REFS=150;
function renumber(){
  let fig=0,table=0;
  for(const editor of editors)for(const block of editor.querySelectorAll("figure")){
    const cap=block.querySelector("figcaption");
    if(cap)cap.dataset.label=block.querySelector("table")?"Table "+(++table)+".":"Figure "+(++fig)+".";
  }
}
function serialize(e){const clone=e.cloneNode(true);for(const f of clone.querySelectorAll("figure"))f.classList.remove("selected");return clone.innerHTML;}
function addMedia(e,block){
    const sel=window.getSelection();let top=sel.anchorNode;
    if(top&&e.contains(top)){
      while(top.parentNode&&top.parentNode!==e)top=top.parentNode;
      if(top!==e&&top.parentNode===e)top.after(block);else e.append(block);
    }else e.append(block);
    const next=document.createElement("p");next.append(document.createElement("br"));block.after(next);
    chooseMedia(e,block);
    const cap=block.querySelector("figcaption");const range=document.createRange();range.selectNodeContents(cap);range.collapse(false);
    e.focus();sel.removeAllRanges();sel.addRange(range);markChange();
}
function chooseMedia(e,block,cell=null){
  for(const f of e.querySelectorAll("figure.selected"))f.classList.remove("selected");
  e.media=block;e.cell=cell;
  if(block)block.classList.add("selected");
}
function createTable(e,rows,cols){
  if(document.querySelectorAll(".edit figure table").length>=20){notice("You can insert up to 20 tables.");return}
  const block=document.createElement("figure"), cap=document.createElement("figcaption"), tab=document.createElement("table");
  const head=tab.createTHead();const body=tab.createTBody();
  for(let i=0;i<rows;i++){
    const row=(i===0?head:body).insertRow();
    for(let j=0;j<cols;j++){const cell=document.createElement(i===0?"th":"td");cell.append(document.createElement("br"));row.append(cell)}
  }
  block.append(cap,tab);addMedia(e,block);event("table_added");markChange();
}
async function insertImage(e,file){
  if(!file)return;
  if(!["image/png","image/jpeg"].includes(file.type)){notice("Choose a PNG or JPEG image.");return}
  if(file.size>10*1024*1024){notice("Choose an image file under 10 MB.");return}
  if(document.querySelectorAll(".edit figure img").length>=10){notice("You can insert up to 10 figures.");return}
  pendingUploads++;let url;
  try{
    url=URL.createObjectURL(file);const img=new Image();img.src=url;await img.decode();
    if(submitted||submitQueued||el("submit").disabled)return;
    const scale=Math.min(1,1500/img.width,1500/img.height);
    const canvas=document.createElement("canvas");canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale));const ctx=canvas.getContext("2d");
    ctx.fillStyle="white";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);
    let src=canvas.toDataURL(file.type==="image/png"?"image/png":"image/jpeg",.9);
    if(src.length>MAX_IMG*4/3)src=canvas.toDataURL("image/jpeg",.83);
    for(let quality=.72;src.length>MAX_IMG*4/3&&quality>=.36;quality-=.12)src=canvas.toDataURL("image/jpeg",quality);
    if(src.length>MAX_IMG*4/3){notice("Figure is too large after compression. Reduce its dimensions.");return}
    if(editors.reduce((n,x)=>n+serialize(x).length,0)+src.length>MAX_HTML){notice("Report exceeds the media size limit.");return}
    const block=document.createElement("figure"), picture=document.createElement("img"), cap=document.createElement("figcaption");
    picture.src=src;picture.alt="Uploaded report figure";picture.draggable=false;block.append(picture,cap);addMedia(e,block);event("figure_added");markChange();
  }catch(err){notice("Could not read that image. Try another PNG or JPEG.");}
  finally{pendingUploads--;if(url)URL.revokeObjectURL(url)}
}
function changeTable(e,action){
  const block=e.media, tab=block?.querySelector("table");
  if(!tab||!e.contains(block)){notice("Click a table cell first.");return}
  const rows=Array.from(tab.rows),cols=rows[0].cells.length;
  const cell=e.cell&&tab.contains(e.cell)?e.cell:null;
  if(action==="rowadd"){
    if(rows.length>=40){notice("Maximum 40 rows including header.");return}
    const body=tab.tBodies[0]||tab.createTBody(),row=body.insertRow();for(let j=0;j<cols;j++)row.insertCell().append(document.createElement("br"));
  }else if(action==="coladd"){
    if(cols>=8){notice("Maximum 8 columns.");return}
    rows.forEach((row,i)=>{const c=document.createElement(i===0?"th":"td");c.append(document.createElement("br"));row.append(c)});
  }else if(action==="rowdel"){
    if(!cell||cell.parentElement===rows[0]||rows.length<=2){notice("Select a body row; keep the header and at least one data row.");return}
    if(!confirm("Delete selected row?"))return;cell.parentElement.remove();e.cell=null;
  }else if(action==="coldel"){
    if(!cell||cols<=1){notice("Select a column; at least one must remain.");return}
    if(!confirm("Delete selected column?"))return;const i=cell.cellIndex;rows.forEach(row=>row.deleteCell(i));e.cell=null;
  }
  markChange();
}
function account(){let now=performance.now(),delta=Math.max(0,now-lastTick);if(lastHidden)hiddenMs+=delta;else visibleMs+=delta;lastTick=now;lastHidden=document.hidden}
function resize(){if(editScreen==="normal"&&!document.fullscreenElement)post("streamlit:setFrameHeight",{height:Math.ceil(el("studio").getBoundingClientRect().height+2)})}
new ResizeObserver(resize).observe(el("studio"));
function notice(msg){el("notice").textContent=msg;el("notice").hidden=false;clearTimeout(alertTimer);alertTimer=setTimeout(()=>{el("notice").hidden=true},8000)}
function event(type){if(!initialized||submitted||stopped)return;account();events.push({id:++eventId,type,time:new Date().toISOString()});dirty=true}
function scheduleSave(delay=4000){clearTimeout(saveTimer);saveTimer=setTimeout(()=>{if(dirty||events.length)flush()},delay)}
function markChange(){dirty=true;progress();el("status").textContent="Unsaved changes";scheduleSave()}
function progress(){
  renumber();let done=0,total=0;
  for(let i=0;i<editors.length;i++){const e=editors[i];let words=e.innerText.trim().split(/\s+/).filter(Boolean).length;total+=words;e.nextElementSibling.textContent=words+" words";if(words)done++;outlineButtons[i]?.classList.toggle("complete",words>0)}
  el("progress").textContent=done+" / "+editors.length+" sections complete";el("outlineProgress").textContent=done+" of "+editors.length+" sections written";el("totalWords").textContent=total+" words";el("visibility").textContent=document.hidden?"Tab hidden":"Page visible"
}
function chooseActive(e){if(!e)return;active=e;outlineButtons.forEach((b,i)=>b.classList.toggle("current",editors[i]===e))}
function keepSelection(){
  const sel=window.getSelection();if(!sel||!sel.rangeCount)return;const range=sel.getRangeAt(0),node=range.commonAncestorContainer;
  const e=editors.find(x=>x.contains(node));if(e){chooseActive(e);lastRange=range.cloneRange()}
}
function restoreSelection(){
  let e=active||editors[0];if(!e)return null;e.focus();const sel=window.getSelection();let range;
  if(lastRange&&e.contains(lastRange.commonAncestorContainer)){range=lastRange.cloneRange()}else{range=document.createRange();range.selectNodeContents(e);range.collapse(false)}
  sel.removeAllRanges();sel.addRange(range);return e
}
document.addEventListener("selectionchange",keepSelection);
function format(cmd,val){if(submitted||stopped||submitQueued)return;const e=restoreSelection();if(!e)return;document.execCommand("styleWithCSS",false,false);document.execCommand(cmd,false,val||null);keepSelection();markChange()}
function jump(i){if(i===editors.length){el("referencesSection").scrollIntoView({block:"start"});return}const e=editors[i];if(!e)return;e.closest("section").scrollIntoView({block:"start"});chooseActive(e);e.focus();const r=document.createRange();r.selectNodeContents(e);r.collapse(false);window.getSelection().removeAllRanges();window.getSelection().addRange(r);keepSelection()}
function showTab(name){for(const b of document.querySelectorAll("[data-tab]")){b.setAttribute("aria-selected",String(b.dataset.tab===name));el("tab-"+b.dataset.tab).hidden=b.dataset.tab!==name}if(name==="references")renderLibrary()}
for(const b of document.querySelectorAll("[data-tab]"))b.onclick=()=>showTab(b.dataset.tab);
for(const b of document.querySelectorAll("[data-cmd]")){b.onmousedown=x=>x.preventDefault();b.onclick=()=>format(b.dataset.cmd,b.dataset.value)}
el("font").onchange=()=>format("fontName",el("font").value);
el("size").onchange=()=>format("fontSize",el("size").value);
for(let i=1;i<=15;i++)el("tableRows").add(new Option(i+" rows",String(i),false,i===3));
for(let i=1;i<=8;i++)el("tableCols").add(new Option(i+" cols",String(i),false,i===3));
el("figure").onclick=()=>{restoreSelection();el("figureFile").click()};
el("figureFile").onchange=()=>{const e=restoreSelection();if(e)insertImage(e,el("figureFile").files[0]);el("figureFile").value=""};
el("addTable").onclick=()=>{const e=restoreSelection();if(e)createTable(e,Number(el("tableRows").value)+1,Number(el("tableCols").value))};
for(const b of document.querySelectorAll("[data-table]")){b.onmousedown=e=>e.preventDefault();b.onclick=()=>{if(active)changeTable(active,b.dataset.table);else notice("Click a table cell first.")}}
el("removeMedia").onclick=()=>{const e=active,f=e?.media;if(!f||!e.contains(f)){notice("Click a figure or table first.");return}if(!confirm("Remove the selected figure or table?"))return;f.remove();chooseMedia(e,null);event("media_removed");markChange()};
el("outlineToggle").onclick=()=>{let hide=el("outline").parentElement.classList.toggle("outline-hidden");el("outlineToggle").setAttribute("aria-pressed",String(!hide))};
function setZoom(v){v=Number(v);el("paper").style.zoom=v/100;el("zoom").value=String(v);el("zoomValue").textContent=v+"%"}
el("zoom").oninput=()=>setZoom(el("zoom").value);
el("fitPage").onclick=()=>setZoom(100);

function stripText(v){const p=document.createElement("div");p.textContent=String(v??"");return p.textContent.trim().slice(0,1000)}
function itemLabel(r){const a=r.author?.[0],author=a?.family||a?.literal||a?.given||"Unknown author",year=r.issued?.["date-parts"]?.[0]?.[0]||r.issued?.literal||"n.d.";return author+" ("+year+") — "+(r.title||"Untitled")}
function selectedRefs(){return Array.from(el("referenceSelect").selectedOptions).map(o=>o.value)}
function citationKeys(){return new Set(editors.flatMap(e=>Array.from(e.querySelectorAll("span[data-cite]")).flatMap(s=>s.dataset.cite.split(","))))}
function renderLibrary(){
  const filter=el("referenceSearch").value.trim().toLowerCase(),selected=new Set(selectedRefs()),used=citationKeys();
  el("referenceSelect").replaceChildren();
  for(const r of references.items){let label=itemLabel(r);if(filter&&!label.toLowerCase().includes(filter))continue;
    if(used.has(r.id))label="• "+label;else if(references.included.includes(r.id))label="✓ "+label;
    const o=new Option(label,r.id,false,selected.has(r.id));el("referenceSelect").add(o)}
  el("libraryCount").textContent=references.items.length+" in library · "+new Set([...used,...references.included]).size+" included";
  el("bibliographyStyle").textContent=styles[references.style]||references.style
}
function sanitizeMarkup(s){
  // Metadata and processor output arrive over the authenticated component channel.
  // Rebuild only inert text/formatting nodes instead of using untrusted HTML directly.
  const doc=new DOMParser().parseFromString(String(s||""),"text/html");
  const out=document.createDocumentFragment(),allowed=new Set(["B","STRONG","I","EM","SUP","SUB","SPAN"]);
  function append(parent,node){if(node.nodeType===Node.TEXT_NODE){parent.append(document.createTextNode(node.textContent));return}if(node.nodeType!==Node.ELEMENT_NODE)return;let target=parent;if(allowed.has(node.tagName)){target=document.createElement(node.tagName.toLowerCase());parent.append(target)}for(const c of node.childNodes)append(target,c)}
  for(const child of doc.body.childNodes)append(out,child);return out
}
function renderBibliography(entries){
  bib=Array.isArray(entries)?entries:[];const target=el("bibliography");target.replaceChildren();
  if(!bib.length){let p=document.createElement("p");p.className="empty-bib";p.textContent="Insert citations or include sources from the References tab to create your bibliography.";target.append(p)}
  for(const entry of bib){let p=document.createElement("p");p.append(sanitizeMarkup(entry));target.append(p)}
  renderLibrary()
}
function hydrateTokens(){
  for(const e of editors)for(const span of e.querySelectorAll("span[data-cite]")){
    span.contentEditable="false";span.title="Citation — click and press Backspace or Delete to remove";span.classList.add("citation-token")
  }
}
function applyPreview(preview,entries,style){
  if(style!==references.style)return;
  if(preview&&typeof preview==="object"){
    for(const e of editors)for(const span of e.querySelectorAll("span[data-cite]")){
      const value=preview[span.dataset.instance];
      if(typeof value==="string"){if(span.innerHTML!==value)span.replaceChildren(sanitizeMarkup(value));span.removeAttribute("data-pending");span.contentEditable="false"}
    }
  }
  if(Array.isArray(entries))renderBibliography(entries)
}
function mergeReferences(rows){
  if(!Array.isArray(rows))return 0;
  const fingerprint=r=>String(r.DOI||r.URL||"").trim().toLowerCase()+"|"+itemLabel(r).trim().toLowerCase();
  let seen=new Set(references.items.map(fingerprint)),ids=new Set(references.items.map(x=>x.id)),n=0;
  for(const raw of rows){
    if(!raw||typeof raw!=="object"||!stripText(raw.title)||references.items.length>=MAX_REFS)continue;
    const key=fingerprint(raw);if(seen.has(key))continue;
    // Imported Zotero IDs may be URLs. Replace them with report-local IDs;
    // only server-normalized records or user-generated manual IDs are kept.
    const local=(typeof raw.id==="string"&&/^r-[a-z0-9_-]{1,80}$/.test(raw.id)&&!ids.has(raw.id))?raw.id:uid();
    const item={...raw,id:local};references.items.push(item);ids.add(local);seen.add(key);n++;
  }
  if(n){event("reference_added");renderLibrary();markChange()}return n
}
el("referenceSearch").oninput=renderLibrary;
el("citationStyle").onchange=()=>{references.style=el("citationStyle").value;event("citation_style_changed");renderLibrary();markChange();flush()};
el("insertCitation").onmousedown=e=>e.preventDefault();
el("insertCitation").onclick=()=>{
  const keys=selectedRefs();if(!keys.length){notice("Select a source in the reference library.");return}if(keys.length>10){notice("Select no more than 10 sources for one citation.");return}
  const e=restoreSelection();if(!e){notice("Place your cursor inside a section.");return}
  const sel=window.getSelection(),range=sel.getRangeAt(0);
  if(!range.collapsed){range.collapse(false)} // never replace student prose
  const span=document.createElement("span");span.dataset.cite=keys.join(",");span.dataset.instance=uid("c-");span.dataset.pending="true";span.contentEditable="false";span.title="Citation";span.textContent="[citation]";
  range.insertNode(span);const after=document.createTextNode(" ");span.after(after);range.setStartAfter(after);range.collapse(true);sel.removeAllRanges();sel.addRange(range);keepSelection();
  event("citation_added");renderLibrary();markChange();flush()
};
el("includeReference").onclick=()=>{const keys=selectedRefs();if(!keys.length){notice("Select a reference first.");return}
  references.included=[...new Set([...references.included,...keys])];renderLibrary();markChange();flush()
};
el("removeReference").onclick=()=>{const selected=selectedRefs(),used=citationKeys();if(!selected.length)return;
  if(selected.some(k=>used.has(k))){notice("Remove the citations in the document before deleting a cited source.");return}
  if(!confirm("Remove the selected sources from this report's reference library?"))return;
  references.items=references.items.filter(r=>!selected.includes(r.id));references.included=references.included.filter(k=>!selected.includes(k));renderLibrary();markChange();flush()
};
el("uploadZotero").onclick=()=>el("zoteroFile").click();
el("zoteroFile").onchange=async()=>{const f=el("zoteroFile").files[0];el("zoteroFile").value="";if(!f)return;if(f.size>1000000){notice("Export a smaller collection, under 1 MB.");return}
  try{let data=JSON.parse(await f.text());if(!Array.isArray(data))data=data.items||[data];if(!Array.isArray(data)||data.length>MAX_REFS){notice("Choose a CSL JSON export with at most 150 references.");return}
    // Keep only supported bibliographic fields; never include notes, attachments, full texts or private Zotero account data.
    const permitted=new Set(["id","type","title","title-short","container-title","container-title-short","collection-title","publisher","publisher-place","volume","issue","page","page-first","DOI","URL","ISBN","ISSN","edition","number","genre","event-title","event-place","language","medium","version","archive","archive_location","chapter-number","author","editor","translator","collection-editor","container-author","issued","accessed","original-date"]);
    let result=mergeReferences(data.filter(x=>x&&typeof x==="object").map(x=>Object.fromEntries(Object.entries(x).filter(([k])=>permitted.has(k)))));notice(result?result+" reference(s) imported. Select sources to cite.":"No new references imported.");if(result)flush()
  }catch{notice("This isn't a valid CSL JSON export. From Zotero, select sources and Export Items → CSL JSON.")}
};
const dialog=el("referenceDialog");
el("manualReference").onclick=()=>dialog.showModal();
el("closeDialog").onclick=el("cancelReference").onclick=()=>dialog.close();
el("referenceForm").onsubmit=e=>{e.preventDefault();const title=el("manualTitle").value.trim(),year=Number(el("manualYear").value);if(!title)return;
  const item={id:uid(),type:el("manualType").value,title,author:el("manualAuthors").value.split(";").map(s=>s.trim()).filter(Boolean).map(s=>{const comma=s.indexOf(",");return comma<0?{literal:s}:{family:s.slice(0,comma).trim(),given:s.slice(comma+1).trim()}})};
  if(year>=1000&&year<=9999)item.issued={"date-parts":[[year]]};for(const [key,id] of [["volume","manualVolume"],["issue","manualIssue"],["page","manualPages"],["container-title","manualJournal"],["publisher","manualPublisher"]])if(el(id).value.trim())item[key]=el(id).value.trim();
  const doi=el("manualDOI").value.trim();if(doi.startsWith("http")&&!doi.includes("doi.org/"))item.URL=doi;else if(doi)item.DOI=doi.replace(/^https?:\/\/doi.org\//i,"");
  if(mergeReferences([item])){el("referenceForm").reset();dialog.close();flush()}else notice("This reference is already in the library or the library is full.")
};
el("goReferences").onclick=()=>showTab("references");
function processImport(args){
  const batch=args.import_batch;
  if(batch&&batch.id&&batch.id!==seenImport){seenImport=batch.id;const added=mergeReferences(batch.items||[]);if(added){showTab("references");notice(added+" Zotero reference(s) imported.");scheduleSave(100)}}
}

function build(args){
  state=args;revision=args.revision;initialized=true;styles=args.styles||{};
  references=args.references&&Array.isArray(args.references.items)?JSON.parse(JSON.stringify(args.references)):{style:"american-chemical-society",items:[],included:[]};
  if(!styles[references.style])references.style=Object.keys(styles)[0]||"american-chemical-society";
  for(const [key,label] of Object.entries(styles))el("citationStyle").add(new Option(label,key,false,references.style===key));
  el("documentTitle").textContent=args.title||"Report";el("context").textContent=(args.course||"")+" · "+(args.student||"");el("paperCourse").textContent=args.course||"";el("paperTitle").textContent=args.title||"Report";el("paperStudent").textContent=args.student||"";
  el("paperInstructions").textContent=args.instructions||"";el("instructionBlock").hidden=!args.instructions;
  for(const [i,s] of args.sections.entries()){
    let box=document.createElement("section");box.className="report-section";let head=document.createElement("div");head.className="header";
    let h=document.createElement("h2");h.textContent=s.title;let p=document.createElement("p");p.className="prompt";p.textContent=s.prompt||"";head.append(h);if(s.prompt)head.append(p);
    let edit=document.createElement("div");edit.className="edit";edit.contentEditable="true";edit.spellcheck=true;edit.setAttribute("role","textbox");edit.setAttribute("aria-multiline","true");edit.setAttribute("aria-label",s.title);edit.innerHTML=args.content[i]||"";
    for(const kind of ["copy","paste","cut","drop"])edit.addEventListener(kind,e=>{e.preventDefault();blocked(kind)});
    edit.addEventListener("beforeinput",e=>{let kind=({insertFromPaste:"paste",insertFromDrop:"drop",deleteByCut:"cut"})[e.inputType];if(kind){e.preventDefault();blocked(kind)}});
    edit.addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&["c","v","x"].includes(e.key.toLowerCase())){e.preventDefault();blocked({c:"copy",v:"paste",x:"cut"}[e.key.toLowerCase()])}});
    edit.addEventListener("focus",()=>chooseActive(edit));
    edit.addEventListener("click",ev=>{chooseActive(edit);chooseMedia(edit,ev.target.closest("figure"),ev.target.closest("td,th"));const cite=ev.target.closest("span[data-cite]");if(cite){const r=document.createRange();r.selectNode(cite);const sel=window.getSelection();sel.removeAllRanges();sel.addRange(r);lastRange=r.cloneRange()}});
    edit.addEventListener("keyup",()=>{const n=window.getSelection().anchorNode,elem=n?.nodeType===1?n:n?.parentElement;if(elem&&edit.contains(elem))chooseMedia(edit,elem.closest("figure"),elem.closest("td,th"));keepSelection()});
    edit.addEventListener("input",()=>{keepSelection();if(!el("tab-references").hidden)renderLibrary();markChange()});
    let count=document.createElement("div");count.className="count";
    box.append(head,edit,count);el("sections").append(box);editors.push(edit);
    let link=document.createElement("button");link.textContent=s.title;link.onclick=()=>jump(i);el("outlineLinks").append(link);outlineButtons.push(link);
  }
  let refLink=document.createElement("button");refLink.textContent="References";refLink.onclick=()=>jump(editors.length);el("outlineLinks").append(refLink);
  hydrateTokens();chooseActive(editors[0]);renderBibliography(args.bibliography||[]);el("status").textContent="Draft ready";event("editor_open");progress();resize();processImport(args);scheduleSave(1000);
}
let blockedLast={};
function blocked(kind){notice(kind[0].toUpperCase()+kind.slice(1)+" is disabled in the report editor.");if(Date.now()-(blockedLast[kind]||0)>400){blockedLast[kind]=Date.now();event(kind+"_blocked");scheduleSave(1000)}}
function lock(value){
  for(const e of editors)e.contentEditable=value?"false":"true";for(const b of document.querySelectorAll("button,select,input"))if(b.id!=="fullscreen")b.disabled=value;
  hydrateTokens()
}
function flush(){
  if(!initialized||submitted||stopped)return;if(inFlight){queued=true;return}
  clearTimeout(saveTimer);account();
  let payload={session,seq:++seq,revision,content:editors.map(serialize),references:JSON.parse(JSON.stringify(references)),visible:visibleMs/1000,hidden:hiddenMs/1000,events:events.slice(0,500),submit:submitQueued};
  inFlight=payload;submitQueued=false;dirty=false;queued=false;el("status").textContent=payload.submit?"Submitting…":"Saving…";
  post("streamlit:setComponentValue",{value:payload,dataType:"json"})
}
window.addEventListener("message",e=>{
  if(e.source!==window.parent||e.data?.type!=="streamlit:render")return;
  const args=e.data.args;if(!initialized){build(args);return}
  processImport(args);const ack=args.ack||{};if(!inFlight)return;
  if(ack.error&&!ack.ack){stopped=true;lock(false);el("save").disabled=true;el("submit").disabled=true;el("status").textContent="Save stopped";notice(ack.error);inFlight=null;return}
  if(ack.ack!==inFlight.seq)return;
  revision=ack.revision;let ids=new Set(inFlight.events.map(x=>x.id));if(ack.saved!==false)events=events.filter(x=>!ids.has(x.id));inFlight=null;
  if(ack.saved===false){dirty=true;queued=false;lock(false);el("status").textContent="Changes not saved";notice(ack.error);return}
  applyPreview(ack.citation_preview,ack.bibliography,ack.citation_style);
  if(ack.submitted){submitted=true;lock(true);el("status").textContent="Submitted";exitFullscreen();return}
  if(ack.error){notice(ack.error);lock(false)}
  el("status").textContent=dirty?"Unsaved changes":"Saved just now";
  if(queued||submitQueued||events.length)scheduleSave(100)
});
document.addEventListener("visibilitychange",()=>{if(!initialized)return;event(document.hidden?"tab_hidden":"tab_visible");progress();if(document.hidden)flush();else scheduleSave()});
window.addEventListener("blur",()=>{if(!initialized||!lastFocus)return;lastFocus=false;event("focus_lost");scheduleSave()});
window.addEventListener("focus",()=>{if(!initialized||lastFocus)return;lastFocus=true;event("focus_returned");scheduleSave()});
el("save").onclick=()=>flush();
el("submit").onclick=()=>{if(pendingUploads){notice("Wait for your figure to finish loading.");return}
  if(editors.some(e=>Array.from(e.querySelectorAll("figure")).some(f=>!f.querySelector("figcaption")?.textContent.trim()))){notice("Enter a caption for every figure and table.");return}
  if(editors.some(e=>!e.innerText.trim())){notice("Complete every section before submitting.");return}
  if(confirm("Submit this report? You will not be able to edit it afterward.")){submitQueued=true;lock(true);flush()}
};
setInterval(()=>{if(!initialized)return;account();let s=Math.max(0,Math.floor((Date.now()-state.started*1000)/1000));el("clock").textContent="Elapsed "+Math.floor(s/3600)+":"+String(Math.floor(s/60)%60).padStart(2,"0")+":"+String(s%60).padStart(2,"0")},1000);
// Less frequent heartbeat; writing is autosaved after the user stops typing, and
// visibility/focus activity remains logged while a report is open.
setInterval(()=>{if(initialized&&!submitted&&!stopped){if(inFlight){el("status").textContent="Waiting for server…";post("streamlit:setComponentValue",{value:inFlight,dataType:"json"})}else flush()}},35000);
function setEditScreen(mode){editScreen=mode;const expanded=mode!=="normal";el("studio").classList.toggle("edit-expanded",expanded);el("fullscreen").setAttribute("aria-pressed",String(expanded));el("fullscreenLabel").textContent=expanded?"Exit full screen":"Full screen";requestAnimationFrame(resize)}
function maximizeFrame(){
  try{const frame=window.frameElement;if(!frame||frame.tagName!=="IFRAME")return false;
    const props={position:"fixed",inset:"0",width:"100vw",height:"100vh","max-width":"none","max-height":"none",margin:"0",border:"0","z-index":"2147483647",background:"#ebeaf1"};
    const previous=Object.keys(props).map(k=>[k,frame.style.getPropertyValue(k),frame.style.getPropertyPriority(k)]);
    frameRestore=()=>{for(const [k,v,p] of previous){if(v)frame.style.setProperty(k,v,p);else frame.style.removeProperty(k)}};
    for(const [k,v] of Object.entries(props))frame.style.setProperty(k,v,"important");setEditScreen("maximized");return true
  }catch{if(frameRestore)frameRestore();frameRestore=null;return false}
}
async function enterFullscreen(){
  if(fullscreenBusy||editScreen!=="normal")return;fullscreenBusy=true;
  try{const studio=el("studio");if(studio.requestFullscreen&&document.fullscreenEnabled!==false){try{await studio.requestFullscreen();if(document.fullscreenElement===studio){setEditScreen("native");return}}catch{}}
    if(!maximizeFrame())notice("This browser does not allow fullscreen editing here. Use the browser full-screen control instead.")
  }finally{fullscreenBusy=false}
}
function exitFullscreen(){if(editScreen==="maximized"){if(frameRestore)frameRestore();frameRestore=null;setEditScreen("normal")}else if(document.fullscreenElement===el("studio"))document.exitFullscreen().catch(()=>notice("Use Esc to exit full screen."));else setEditScreen("normal")}
el("fullscreen").onclick=()=>editScreen==="normal"?enterFullscreen():exitFullscreen();
document.addEventListener("fullscreenchange",()=>{if(document.fullscreenElement===el("studio"))setEditScreen("native");else if(editScreen==="native")setEditScreen("normal")});
window.addEventListener("keydown",e=>{if(e.key==="Escape"&&editScreen==="maximized"&&!dialog.open)exitFullscreen()});
window.addEventListener("pagehide",()=>{if(frameRestore){frameRestore();frameRestore=null}});
post("streamlit:componentReady",{apiVersion:1});resize();
