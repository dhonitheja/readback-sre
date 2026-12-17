
const el=id=>document.getElementById(id);
let dashboardBusy=false;
function busy(value){dashboardBusy=value;for(const id of ['run','isolated','review','case','diagnose','analyze','importreview'])el(id).disabled=value||chatting;el('chatsend').disabled=value||chatting;document.querySelectorAll('[data-chat]').forEach(b=>b.disabled=value||chatting);}
function reset(){el('rows').replaceChildren();for(const id of ['total','verified','contradicted','other'])el(id).textContent='—';for(const id of ['html','json'])el(id).hidden=true;el('status').textContent='';}
el('case').onchange=()=>{el('importresult').replaceChildren();el('importtext').value='';el('analysisresults').replaceChildren();reset();el('approval').textContent='';el('projection').textContent='';for(const id of ['diagstatus','diagcoverage','topology','diagraw','logfindings'])el(id).textContent='';};
async function request(path,options){const r=await fetch(path,options);if(!r.ok){const e=Error('Request failed: '+r.status);e.status=r.status;throw e;}return r.json();}
request('/api/status').then(s=>{el('budget').textContent='Reserved: USD '+(s.reserved_microdollars===null?'unavailable':(s.reserved_microdollars/1000000).toFixed(2))+' / USD '+(s.operating_cap_microdollars/1000000).toFixed(2)+' · External models disabled';}).catch(()=>{el('budget').textContent='Budget unavailable';});
el('review').onclick=async()=>{busy(true);try{const s=await request('/api/cases/'+el('case').value+'/review');el('approval').textContent=(s.approved?'Approved':'Not approved')+' · '+s.approval_method+' · SHA256 '+s.sha256;el('projection').textContent=JSON.stringify(s.payload,null,2);}catch(e){el('approval').textContent=e.message;el('projection').textContent='';}finally{busy(false);}};
async function runVerification(isolated){reset();busy(true);const i=el('case').value;el('status').textContent=isolated?'Verifying in restricted Docker container…':'Verifying local telemetry…';try{
const out=await request('/api/cases/'+i+(isolated?'/isolated-run':'/run'),{method:'POST'});let v=0,c=0;
for(const x of out.results){const tr=document.createElement('tr');const claim=document.createElement('td');claim.textContent=x.claim.namespace+'/'+x.claim.name+' · '+x.claim.predicate+' = '+x.claim.expected;const verdict=document.createElement('td');verdict.textContent=x.result.verdict;verdict.className=x.result.verdict;if(x.result.verdict==='VERIFIED')v++;if(x.result.verdict==='CONTRADICTED')c++;const evidence=document.createElement('td');const details=document.createElement('details');const summary=document.createElement('summary');summary.textContent='Inspect evidence';const pre=document.createElement('pre');pre.textContent=JSON.stringify(x.result,null,2);details.append(summary,pre);evidence.append(details);tr.append(claim,verdict,evidence);el('rows').append(tr);}
el('total').textContent=out.results.length;el('verified').textContent=v;el('contradicted').textContent=c;el('other').textContent=out.results.length-v-c;for(const fmt of ['html','json']){el(fmt).href='/api/cases/'+i+'/report/'+fmt;el(fmt).hidden=false;}el('status').textContent=isolated?'Isolated generated controls complete.':'Local generated controls complete.';
}catch(e){el('status').textContent=e.message;}finally{busy(false);}};
el('run').onclick=()=>runVerification(false);
el('isolated').onclick=()=>runVerification(true);

function renderTopologyGraph(parent,d,caseId){
 const make=(tag,txt,p)=>{const n=document.createElement(tag);n.textContent=txt;p.append(n);return n;};
 const box=make('section','',parent);box.className='graphbox';
 make('h3','Captured Kubernetes topology',box);
 make('p','Aliases only. Name-backed ownership and container membership are not runtime traffic dependencies.',box);
 const tools=make('div','',box);tools.className='graph-tools';
 const filter=make('select','',tools);filter.setAttribute('aria-label','Resource type');
 const kinds=[...new Set(d.nodes.map(n=>n.kind))];for(const k of ['All resources',...kinds])make('option',k,filter);
 const search=make('input','',tools);search.type='search';search.placeholder='Search resource alias';search.setAttribute('aria-label','Search resource alias');
 const button=(label,fn)=>{const b=make('button',label,tools);b.type='button';b.onclick=fn;return b;};
 const viewport=make('div','',box);viewport.className='graphviewport';viewport.tabIndex=0;viewport.setAttribute('aria-label','Scrollable topology graph');
 const ns='http://www.w3.org/2000/svg';
 const svg=document.createElementNS(ns,'svg');svg.setAttribute('xmlns',ns);svg.setAttribute('role','group');svg.setAttribute('aria-label','Captured resource relationships');viewport.append(svg);
 const detail=make('div','Select a node or relationship to inspect its captured metadata.',box);detail.className='graphdetail';
 let zoom=1,selected=null,width=800,height=400;
 function size(){svg.setAttribute('width',Math.round(width*zoom));svg.setAttribute('height',Math.round(height*zoom));}
 function fit(){zoom=Math.min(1,Math.max(.15,(viewport.clientWidth-4)/width));size();viewport.scrollTo(0,0);}
 button('Zoom +',()=>{zoom=Math.min(3,zoom*1.25);size();});button('Zoom −',()=>{zoom=Math.max(.15,zoom/1.25);size();});button('Fit width',fit);button('Reset',()=>{selected=null;filter.selectedIndex=0;search.value='';detail.textContent='Select a node or relationship.';draw();fit();});
 function save(name,body,type){const u=URL.createObjectURL(new Blob([body],{type}));const a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}
 button('Export JSON',()=>save('case-'+caseId+'-topology.json',JSON.stringify({scope:'captured alias relationships; not runtime dependencies',case:caseId,nodes:d.nodes,links:d.links},null,2),'application/json'));
 button('Export SVG',()=>save('case-'+caseId+'-topology.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml'));
 function element(tag,attrs,text,p=svg){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==null)n.textContent=text;p.append(n);return n;}
 function inspect(title,obj){detail.replaceChildren();make('h4',title,detail);make('p','Captured metadata only; original source pointers are not supplied by this diagnostic endpoint.',detail);make('pre',JSON.stringify(obj,null,2),detail);}
 function draw(){
 svg.replaceChildren();const query=search.value.toLowerCase().trim();const matches=d.nodes.filter(n=>(filter.selectedIndex===0||n.kind===filter.value)&&(!query||(n.id+' '+n.kind).toLowerCase().includes(query)));const ids=new Set(matches.map(n=>n.id));const visible=new Set(ids);for(const l of d.links)if(ids.has(l.from)||ids.has(l.to)){visible.add(l.from);visible.add(l.to);}
 const nodes=d.nodes.filter(n=>visible.has(n.id));const edges=d.links.filter(l=>visible.has(l.from)&&visible.has(l.to));const order=['Container','Pod','ReplicaSet','Deployment','Service'];const groups=[...new Set(nodes.map(n=>n.kind))].sort((a,b)=>(order.indexOf(a)<0?99:order.indexOf(a))-(order.indexOf(b)<0?99:order.indexOf(b)));width=Math.max(320,groups.length*230+30);height=Math.max(180,...groups.map(k=>nodes.filter(n=>n.kind===k).length*64+80));svg.setAttribute('viewBox','0 0 '+width+' '+height);size();element('rect',{width,height,fill:'#0b1220'},null);
 const pos=new Map();groups.forEach((k,col)=>{element('text',{x:25+col*230,y:28,fill:'#5eead4','font-size':15,'font-family':'system-ui'},k);nodes.filter(n=>n.kind===k).forEach((n,i)=>pos.set(n.id,[25+col*230,48+i*64]));});
 if(!nodes.length)element('text',{x:20,y:80,fill:'#e5edf7'},'No matching resources');
 const active=new Set(selected?[selected]:[]);for(const l of edges)if(l.from===selected||l.to===selected){active.add(l.from);active.add(l.to);}
 for(const l of edges){const a=pos.get(l.from),b=pos.get(l.to);if(!a||!b)continue;const x1=a[0]+90,y1=a[1]+22,x2=b[0]+90,y2=b[1]+22;const path='M '+x1+' '+y1+' C '+(x1+x2)/2+' '+y1+' '+(x1+x2)/2+' '+y2+' '+x2+' '+y2;const hot=l.from===selected||l.to===selected;const line=element('path',{d:path,fill:'none',stroke:hot?'#5eead4':'#607d9a','stroke-width':hot?3:1.5,opacity:selected&&!hot?.25:1},null);element('title',{},l.from+' → '+l.to+' · '+l.type,line);const hit=element('path',{d:path,fill:'none',stroke:'transparent','stroke-width':14,tabindex:0,role:'button','aria-label':l.from+' to '+l.to+' '+l.type},null);hit.addEventListener('click',()=>inspect('Relationship: '+l.type,l));hit.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();inspect('Relationship: '+l.type,l);}});}
 for(const n of nodes){const [x,y]=pos.get(n.id);const g=element('g',{tabindex:0,role:'button','aria-label':n.kind+' '+n.id,opacity:selected&&!active.has(n.id)?.35:1},null);element('rect',{x,y,width:180,height:44,rx:8,fill:'#20344a',stroke:n.id===selected?'#5eead4':'#526b86','stroke-width':n.id===selected?3:1},null,g);element('text',{x:x+10,y:y+27,fill:'#e5edf7','font-size':13,'font-family':'system-ui'},n.id,g);const choose=()=>{selected=n.id;inspect(n.kind+' '+n.id,{node:n,relationships:d.links.filter(l=>l.from===n.id||l.to===n.id),observations:d.observations.filter(o=>o.entity===n.id||o.alias===n.id)});draw();};g.addEventListener('click',choose);g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose();}});}
 }
 filter.onchange=search.oninput=()=>{selected=null;detail.textContent='Select a resource.';draw();fit();};draw();fit();
}

el('diagnose').onclick=async()=>{busy(true);el('diagstatus').textContent='Analyzing local captures…';try{const d=await request('/api/cases/'+el('case').value+'/diagnostics');const coverage=el('diagcoverage');coverage.replaceChildren();
const add=(tag,value,parent,cls)=>{const n=document.createElement(tag);n.textContent=String(value);if(cls)n.className=cls;parent.append(n);return n;};
const tiles=add('div','',coverage,'diagnostic-grid');
for(const [label,value] of [['State observations',d.coverage.state_observations],['Log streams',d.coverage.log_streams],['Alert capture',d.coverage.alert_capture_nonempty?'Nonempty':'Empty'],['Metrics capture',d.coverage.metrics_file_present?'Present':'Missing'],...Object.entries(d.log_keyword_line_counts).map(([k,v])=>[k.replaceAll('_',' ')+' matches',v])]){const tile=add('div','',tiles,'diagnostic-tile');add('span',label,tile);add('strong',value??'Unknown',tile);}
add('p','Keyword counts may overlap; missing captures do not establish absence of problems.',coverage,'note');
const kinds=new Map(d.nodes.map(n=>[n.id,n.kind]));const topo=el('topology');topo.replaceChildren();
add('p','Captured resource relationships only; not proof of runtime dependencies or root cause.',topo,'note');
renderTopologyGraph(topo,d,el('case').value);
const search=add('input','',topo);search.type='search';search.placeholder='Filter resource relationships';search.setAttribute('aria-label','Filter resource relationships');
const count=add('p','',topo,'note');const rows=add('div','',topo,'topology-rows');
function draw(){rows.replaceChildren();const query=search.value.toLowerCase().trim();let shown=0;for(const link of d.links){const from=(kinds.get(link.from)||'Resource')+' '+link.from,to=(kinds.get(link.to)||'Resource')+' '+link.to;const relation=String(link.type||link.kind||link.relation||'Captured relationship');if(query&&!(from+' '+to+' '+relation).toLowerCase().includes(query))continue;shown++;const row=add('div','',rows,'topology-row');add('span',from,row,'topology-node');add('span','→',row,'topology-arrow');add('span',to,row,'topology-node');const detail=add('details','',row,'topology-detail');add('summary',relation,detail);add('pre',JSON.stringify(link,null,2),detail);}count.textContent=shown+' of '+d.links.length+' captured relationships';if(!shown)add('p','No matching relationships.',rows);}
search.addEventListener('input',draw);draw();const logs=await request('/api/cases/'+el('case').value+'/log-findings');el('logfindings').replaceChildren();for(const f of logs.findings){const item=document.createElement('details');const title=document.createElement('summary');title.textContent=f.stream+' · '+Object.entries(f.counts).map(([k,v])=>k+': '+v).join(' | ');const pre=document.createElement('pre');pre.textContent=JSON.stringify(f.evidence,null,2);item.append(title,pre);el('logfindings').append(item);}if(!logs.findings.length)el('logfindings').textContent='No matching keywords in available streams.';el('diagraw').textContent=JSON.stringify(d,null,2);el('diagstatus').textContent=d.nodes.length+' entities · '+d.links.length+' relationships · local only';}catch(e){el('diagstatus').textContent=e.message;for(const id of ['diagcoverage','topology','diagraw','logfindings'])el(id).textContent='';}finally{busy(false);}};
el('analyze').onclick=async()=>{busy(true);const box=el('analysisresults');box.textContent='Analyzing…';try{const a=await request('/api/cases/'+el('case').value+'/analysis');box.replaceChildren();function add(tag,value){const n=document.createElement(tag);n.textContent=value;box.append(n);}add('h3','Root cause: not established');for(const f of a.findings){add('h4',f.finding);add('p',Object.entries(f.counts).map(([k,v])=>k+': '+v).join(' | '));add('p',f.recommendation);add('pre',JSON.stringify(f.evidence,null,2));}add('h3','Metric screening: '+a.metrics.status);if(a.metrics.method)add('p',a.metrics.method);for(const f of a.metrics.flags)add('p',f.series+' · raw value '+f.value+' · median '+f.median+' · row '+f.evidence.row);for(const l of a.limitations)add('p',l);}catch(e){box.textContent=e.message;}finally{busy(false);}};

el('importreview').onclick=async()=>{busy(true);el('importreview').disabled=true;try{const out=await request('/api/cases/'+el('case').value+'/import-review',{method:'POST',headers:{'Content-Type':'application/json'},body:el('importtext').value});const box=el('importresult');box.replaceChildren();const counts={};for(const row of out.results){const v=row.result.verdict;counts[v]=(counts[v]||0)+1;}const heading=document.createElement('h3');heading.textContent=out.submitted_claims+' submitted claims · '+Object.entries(counts).map(([k,v])=>k+': '+v).join(' · ');box.append(heading);const note=document.createElement('p');note.textContent='Narrative: '+out.narrative_status+' · Report not certified · External calls: '+out.external_calls;box.append(note);for(const row of out.results){const details=document.createElement('details');const title=document.createElement('summary');title.textContent=(row.claim?row.claim.name+' · '+row.claim.predicate+' = '+row.claim.expected:'Invalid claim '+row.index)+' — '+row.result.verdict;title.className=row.result.verdict;const pre=document.createElement('pre');pre.textContent=JSON.stringify(row.result,null,2);details.append(title,pre);box.append(details);}const button=document.createElement('button');button.textContent='Download review JSON';button.onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(out,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='readback-import-review.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};box.append(button);}catch(e){el('importresult').textContent=e.message;}finally{busy(false);el('importreview').disabled=false;}};

el('llmfile').onchange=async()=>{const box=el('llmresult');box.replaceChildren();try{const f=el('llmfile').files[0];if(!f)return;if(f.size>4000000)throw Error('Result too large');const d=JSON.parse(await f.text());if(d.mode!=='local_llm_development'||!Array.isArray(d.review?.results))throw Error('Invalid local result');function add(tag,value,parent=box){const n=document.createElement(tag);n.textContent=value;parent.append(n);return n;}add('h3',d.model+' · '+d.usage.elapsed_seconds+' seconds');add('p','Tokens: '+d.usage.prompt_tokens+' input / '+d.usage.output_tokens+' output');add('p','Imported model summary (not certified): '+d.model_report.summary);for(const r of d.review.results){const detail=add('details','');add('summary',(r.claim?.name||'Invalid claim')+' · '+r.result.verdict,detail);add('pre',JSON.stringify(r.result,null,2),detail);}const n=d.review.narrative_review;if(n){add('h3','Narrative grammar coverage: '+n.recognized_clauses+'/'+n.total_clauses);for(const a of n.assertions){const detail=add('details','');add('summary',a.text+' — '+a.status,detail);add('pre',JSON.stringify(a.results,null,2),detail);}add('p',n.limitation);}add('p','Independent accuracy not established. Imported file is not authenticated.');}catch(e){box.textContent=e.message;}};

let groundedLoad=0;
el('groundedfile').onchange=async()=>{
 const generation=++groundedLoad, box=el('groundedresult');box.replaceChildren();
 try{
 const f=el('groundedfile').files[0];if(!f)return;
 if(f.size>4000000)throw Error('Result too large');
 const d=JSON.parse(await f.text());if(generation!==groundedLoad)return;
 const g=d.grounded_report;
 if(d.mode!=='local_diagnostic_development'||!g||!Array.isArray(g.findings)||!Array.isArray(g.model_selected_ids)||!Array.isArray(d.recommended_checks)||!Array.isArray(d.rejected_hypotheses)||!Array.isArray(d.hypotheses))throw Error('Expected V5 grounded diagnostic result');
 function add(tag,value,parent=box){const n=document.createElement(tag);n.textContent=String(value);parent.append(n);return n;}
 add('h3',f.name+' · Imported report (untrusted)');
 add('p','Reported model: '+d.model+' · '+d.usage?.elapsed_seconds+' s · '+d.usage?.prompt_tokens+' input / '+d.usage?.output_tokens+' output tokens');
 add('p','Reported coverage: '+g.verified_count+'/'+g.available_count+' projected signals · Metrics: '+g.metric_status);
 add('p','Root cause not certified by this viewer. Independent accuracy not established.');
 add('h3','Reported verified findings');
 for(const finding of g.findings){
 const o=finding.observation, detail=add('details','');
 add('summary',o.id+' · '+o.category+' · '+o.value+' · '+(g.model_selected_ids.includes(o.id)?'AI selected':'Automatically included'),detail);
 add('p',finding.text,detail);add('pre',JSON.stringify(finding.evidence,null,2),detail);
 }
 add('h3','Rejected AI hypotheses ('+d.rejected_hypotheses.length+')');
 for(const h of d.rejected_hypotheses)add('p','Proposal '+h.index+': '+h.reason);
 add('h3','Accepted proposals — unverified hypotheses');
 for(const h of d.hypotheses)add('p',h.text+' · '+JSON.stringify(h.evidence_ids));
 add('h3','Suggested investigation checks — not executed');
 for(const check of d.recommended_checks){add('p',check.recommended_check+' · '+(check.evidence_ids.join(', ')||'Coverage warning'));}
 add('p',g.scope);
 const button=add('button','Download imported JSON');button.onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='readback-grounded-import.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 }catch(e){if(generation===groundedLoad){box.replaceChildren();box.textContent=e.message;}}
};

async function freshGrounded(compare){
 const box=el('freshgrounded');box.textContent='Checking frozen capture…';busy(true);
 el('deterministic').disabled=true;el('reverify').disabled=true;
 try{
 let body='null';
 if(compare){const f=el('groundedfile').files[0];if(!f||f.size>262144)throw Error('Choose a report up to 256 KiB');body=await f.text();}
 const i=el('case').value;
 const out=await request('/api/cases/'+i+'/grounded',{method:'POST',headers:{'Content-Type':'application/json'},body});
 const d=compare?out.fresh_report:out;box.replaceChildren();
 function add(tag,value,parent=box){const n=document.createElement(tag);n.textContent=value;parent.append(n);return n;}
 add('h3','Case '+i+' · Fresh deterministic investigation');
 if(compare)add('p','Imported findings match: '+out.imported_findings_match+' · Checks match: '+out.imported_checks_match+' · Import origin not authenticated.');
 add('p',d.grounded_report.verified_count+'/'+d.grounded_report.available_count+' projected signals verified · Metrics: '+d.grounded_report.metric_status+' · No model calls');
 for(const f of d.grounded_report.findings){const detail=add('details','');add('summary',f.text,detail);add('pre',JSON.stringify(f.evidence,null,2),detail);}
 for(const c of d.recommended_checks)add('p',c.recommended_check);
 const dep=d.dependency_analysis;
 if(dep){
 const g=dep.graph, corr=dep.correlation;
 add('h3','Kubernetes dependency explorer');
 add('p',g.nodes.length+' resources · '+g.edges.length+' structural relationships · '+g.ownership_conflicts+' conflicting text ownership records');
 add('p',g.scope);
 const filter=add('select','');filter.setAttribute('aria-label','Filter relationships by resource');
 const all=document.createElement('option');all.value='';all.textContent='All resources';filter.append(all);
 const names=new Map(g.nodes.map(n=>[n.id,n.namespace+'/'+n.kind+'/'+n.name]));
 for(const n of g.nodes){const opt=document.createElement('option');opt.value=n.id;opt.textContent=names.get(n.id);filter.append(opt);}
 const controls=add('div','');controls.style.cssText='display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:12px 0';
 const search=add('input','',controls);search.placeholder='Search resource names';search.setAttribute('aria-label','Search topology');
 const zoom=add('input','',controls);zoom.type='range';zoom.min='50';zoom.max='180';zoom.value='100';zoom.setAttribute('aria-label','Topology zoom');
 search.style.cssText='padding:10px;border:1px solid #aab9ca;border-radius:7px;min-width:240px';
 const zoomLabel=add('span','100%',controls);const fit=add('button','Fit width',controls);const resetZoom=add('button','Reset view',controls);
 let selectedNode=null,fitWidth=true;
 const viewport=add('div','');viewport.style.cssText='overflow:auto;max-height:520px;border:1px solid #dbe3ed;border-radius:8px;margin:12px 0';
 const NS='http://www.w3.org/2000/svg';
 const svg=document.createElementNS(NS,'svg');viewport.append(svg);
 const selected=add('pre','Select a node or relationship to inspect evidence.');
 const edges=add('div','');
 function graphDraw(){
 svg.replaceChildren();
 const query=search.value.toLowerCase();
 const matched=new Set(g.nodes.filter(n=>names.get(n.id).toLowerCase().includes(query)&&(!filter.value||n.id===filter.value)).map(n=>n.id));
 const links=g.edges.filter(e=>matched.has(e.from)||matched.has(e.to));
 const visible=new Set(matched);for(const e of links){visible.add(e.from);visible.add(e.to);}
 const kinds=['Service','Deployment','ReplicaSet','Pod'].filter(k=>g.nodes.some(n=>visible.has(n.id)&&n.kind===k));
 const positions=new Map(), byId=new Map(g.nodes.map(n=>[n.id,n]));
 const parent=new Map();for(const e of links){if(e.type==='controlled_by'&&!parent.has(e.from))parent.set(e.from,e.to);}
 function root(id){const seen=new Set();while(parent.has(id)&&!seen.has(id)){seen.add(id);id=parent.get(id);}return id;}
 const groups=new Map();for(const n of g.nodes.filter(n=>visible.has(n.id))){const key=root(n.id);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(n);}
 const ordered=[...groups.entries()].sort((a,b)=>names.get(a[0]).localeCompare(names.get(b[0])));
 let y=50;for(const [,items] of ordered){let rows=1;for(let col=0;col<kinds.length;col++){const members=items.filter(n=>n.kind===kinds[col]).sort((a,b)=>a.name.localeCompare(b.name));rows=Math.max(rows,members.length);members.forEach((n,j)=>positions.set(n.id,[col*280+15,y+j*76]));}y+=rows*76;}
 const height=Math.max(120,y+20),width=Math.max(280,kinds.length*280);
 if(fitWidth)zoom.value=String(Math.max(50,Math.min(180,Math.floor((viewport.clientWidth||width)*100/width))));
 zoomLabel.textContent=zoom.value+'%';
 svg.setAttribute('viewBox','0 0 '+width+' '+height);svg.setAttribute('width',width*Number(zoom.value)/100);svg.setAttribute('height',height*Number(zoom.value)/100);
 function shape(tag,attrs,parent=svg){const n=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);parent.append(n);return n;}
 function label(parent,x,y,value,size=12){const t=shape('text',{x,y,'font-size':size,fill:'#17283b'},parent);t.textContent=value;return t;}
 kinds.forEach((k,i)=>label(svg,i*280+15,25,k,16));
 function activate(n,fn){n.setAttribute('tabindex','0');n.setAttribute('role','button');n.style.cursor='pointer';n.onclick=fn;n.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();fn();}};}
 for(const e of links){const a=positions.get(e.from),b=positions.get(e.to);if(!a||!b)continue;const group=shape('g',{});const x1=a[0]+(a[0]<b[0]?250:0),x2=b[0]+(a[0]<b[0]?0:250),y1=a[1]+26,y2=b[1]+26;const d='M '+x1+' '+y1+' L '+x2+' '+y2;const active=selectedNode===e.from||selectedNode===e.to;const color=e.strength==='uid_backed'?'#087449':e.strength==='label_selector'?'#174d82':'#946200';shape('path',{d,stroke:color,'stroke-width':active?4:2,opacity:selectedNode&&!active?0.25:1,fill:'none','stroke-dasharray':e.strength==='name_backed'?'6 4':'none'},group);shape('path',{d,stroke:'transparent','stroke-width':14,fill:'none'},group);const title=shape('title',{},group);title.textContent=names.get(e.from)+' → '+names.get(e.to)+' · '+e.strength;group.setAttribute('aria-label',title.textContent);activate(group,()=>{selected.textContent=JSON.stringify(e,null,2);});}
 for(const n of g.nodes){const pos=positions.get(n.id);if(!pos)continue;const [x,y]=pos;const group=shape('g',{});shape('rect',{x,y,width:250,height:52,rx:7,fill:selectedNode===n.id?'#cfe4fa':'#eef2f7',stroke:selectedNode===n.id?'#174d82':'#aab9ca'},group);label(group,x+8,y+18,n.namespace+' / '+n.kind,11);label(group,x+8,y+36,n.name.length>34?n.name.slice(0,31)+'…':n.name,12);const title=shape('title',{},group);title.textContent=names.get(n.id);group.setAttribute('aria-label',title.textContent);activate(group,()=>{selectedNode=n.id;selected.textContent=JSON.stringify({resource:n,relationships:g.edges.filter(e=>e.from===n.id||e.to===n.id)},null,2);graphDraw();});}
 }
 add('p','Green solid: UID-backed · Blue solid: selector · Amber dashed: name-backed. Scroll to pan; select nodes or edges for evidence.');
 search.oninput=()=>{selectedNode=null;graphDraw();};zoom.oninput=()=>{fitWidth=false;graphDraw();};fit.onclick=()=>{fitWidth=true;graphDraw();};resetZoom.onclick=()=>{selectedNode=null;search.value='';filter.value='';fitWidth=true;selected.textContent='Select a node or relationship to inspect evidence.';draw();graphDraw();viewport.scrollTo(0,0);};
 function draw(){edges.replaceChildren();const visible=g.edges.filter(e=>!filter.value||e.from===filter.value||e.to===filter.value);
 for(const e of visible){const detail=add('details','',edges);const title=add('summary',names.get(e.from)+' → '+names.get(e.to),detail);title.style.cssText='padding:8px;background:#eef2f7;border-radius:6px;margin:4px 0;cursor:pointer';add('p',e.type+' · '+e.strength,detail);add('pre',JSON.stringify(e.evidence,null,2),detail);}
 if(!visible.length)add('p','No established relationships for this selection.',edges);}
 filter.onchange=()=>{selectedNode=null;draw();graphDraw();};draw();graphDraw();
 add('h3','Diagnostic signal groups');
 for(const s of corr.stream_groups)add('p',s.stream+' · '+s.signal_ids.join(', ')+' · resource identity not established');
 add('p','Runtime dependencies, temporal correlation and blast radius: not established.');
 const download=add('button','Download fresh investigation JSON');download.onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='readback-case-'+i+'-investigation.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 }
 add('p','Root cause not established. Independent accuracy not established.');
 }catch(e){box.textContent=e.message;}finally{busy(false);el('deterministic').disabled=false;el('reverify').disabled=false;}
}
el('deterministic').onclick=()=>freshGrounded(false);
el('reverify').onclick=()=>freshGrounded(true);
el('case').addEventListener('change',()=>el('freshgrounded').replaceChildren());

let benchmarkGeneration=0;
el('benchmarkfile').onchange=async()=>{
 const generation=++benchmarkGeneration,box=el('benchmarkresult');box.textContent='No measured report loaded.';
 try{
 const f=el('benchmarkfile').files[0];if(!f)return;
 if(f.size>2000000)throw Error('Report too large');
 const d=JSON.parse(await f.text());if(generation!==benchmarkGeneration)return;
 const labels=['VERIFIED','CONTRADICTED','UNSUPPORTED'];
 const metrics=['macro_f1','false_flag_rate','false_verified_rate','abstention_rate'];
 const valid=v=>v===null||(typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1);
 const count=v=>Number.isSafeInteger(v)&&v>=0;
 if(d.decision!=='not_established'||!count(d.claims)||!count(d.incidents)||!d.coverage||!d.gates||!d.human_agreement)throw Error('Expected development benchmark report');
 for(const m of [d.verifier,d.judge]){
 if(!m||!metrics.every(k=>valid(m[k]))||!labels.every(k=>m.per_class?.[k]&&['precision','recall','f1'].every(x=>valid(m.per_class[k][x]))&&count(m.per_class[k].support))||!Array.isArray(m.confusion)||m.confusion.length>49||!m.confusion.every(r=>typeof r.oracle==='string'&&typeof r.prediction==='string'&&count(r.count)))throw Error('Invalid benchmark metrics');
 }
 box.replaceChildren();
 function add(tag,value,parent=box){const n=document.createElement(tag);n.textContent=String(value);parent.append(n);return n;}
 function pct(v){return valid(v)&&v!==null?(100*v).toFixed(1)+'%':'Not available';}
 function table(headers,rows){const t=add('table','');const head=add('tr','',add('thead','',t));headers.forEach(v=>add('th',v,head));const body=add('tbody','',t);for(const row of rows){const tr=add('tr','',body);row.forEach(v=>add('td',v,tr));}}
 add('h3','Imported development results — unverified provenance');
 add('p',d.claims+' claims · '+d.incidents+' incidents · '+d.model);
 add('p','Restricted Pod comparison, not full Readback verifier. Acceptance not established.');
 for(const [name,m] of [['Deterministic rules',d.verifier],['Local LLM judge',d.judge]]){
 add('h3',name+' — macro F1 '+pct(m.macro_f1));
 if(m.macro_f1!==null){const bar=add('progress','');bar.max=1;bar.value=m.macro_f1;bar.setAttribute('aria-label',name+' macro F1');}
 }
 table(['Metric','Rules','LLM'],metrics.map(k=>[k.replaceAll('_',' '),pct(d.verifier[k]),pct(d.judge[k])]));
 for(const [name,m] of [['Rules',d.verifier],['LLM',d.judge]]){
 add('h3',name+' per-class results');table(['Class','Precision','Recall','F1','Support'],labels.map(k=>[k,pct(m.per_class[k].precision),pct(m.per_class[k].recall),pct(m.per_class[k].f1),m.per_class[k].support]));
 add('h3',name+' confusion counts');table(['Oracle','Prediction','Count'],m.confusion.map(r=>[r.oracle,r.prediction,r.count]));
 }
 add('h3','Agreement and coverage');
 add('p','Cohen kappa: '+(typeof d.human_agreement.cohen_kappa==='number'?d.human_agreement.cohen_kappa.toFixed(3):'Not available'));
 table(['Coverage','Count'],['completed','outside_projection','inference_failed'].map(k=>[k,count(d.coverage[k])?d.coverage[k]:'Not available']));
 add('h3','Acceptance prerequisites');
 table(['Gate','Reported status'],Object.entries(d.gates).map(([k,v])=>[k,v===true?'Reported met':'Not established']));
 add('p','Latency and token totals are not included in this scoring report. No external calls are made by this viewer.');
 }catch(e){if(generation===benchmarkGeneration){box.replaceChildren();box.textContent=e.message;}}
};

let syntheticGeneration=0;
el('syntheticfiles').onchange=async()=>{
 const generation=++syntheticGeneration, box=el('syntheticresult');
 box.textContent='Reading local reports…';
 try{
 const files=[...el('syntheticfiles').files];
 if(!files.length){box.textContent='No synthetic reports loaded.';return;}
 if(files.length>8||files.some(f=>f.size>2000000))throw Error('Choose up to eight reports, each at most 2 MB');
 const reports=[];
 const labels=['VERIFIED','CONTRADICTED','INSUFFICIENT_TELEMETRY','LITERAL_PRESENT','UNSUPPORTED','NOT_VERIFIABLE'];
 const number=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0;
 function ingest(d,name){
 if(!Array.isArray(d.rows)||!d.rows.length||d.rows.length>300||typeof d.model!=='string'||!d.scope?.includes('synthetic'))throw Error('Invalid synthetic report: '+name);
 const ids=new Set();
 for(const r of d.rows){
 if(typeof r.id!=='string'||ids.has(r.id)||!labels.includes(r.expected)||!labels.includes(r.readback)||!(labels.includes(r.judge)||r.judge===null)||!r.claim||typeof r.claim.predicate!=='string'||!['completed','inference_failed'].includes(r.status)||(r.status==='completed')!==(r.judge!==null))throw Error('Invalid claim row: '+name);
 ids.add(r.id);
 }
 const rows=d.rows;
 const gold=[...new Set(rows.map(r=>r.expected))];
 function score(key){
 const n=rows.length, non=rows.filter(r=>r.expected!=='VERIFIED');
 const f1=gold.map(l=>{const tp=rows.filter(r=>r.expected===l&&r[key]===l).length;const fp=rows.filter(r=>r.expected!==l&&r[key]===l).length;const fn=rows.filter(r=>r.expected===l&&r[key]!==l).length;return 2*tp/(2*tp+fp+fn);});
 return {accuracy:rows.filter(r=>r.expected===r[key]).length/n,macro_f1:f1.reduce((a,b)=>a+b,0)/gold.length,abstention:rows.filter(r=>['INSUFFICIENT_TELEMETRY','NOT_VERIFIABLE'].includes(r[key])).length/n,false_verified:non.length?non.filter(r=>r[key]==='VERIFIED').length/non.length:null};
 }
 function timing(key){const values=rows.map(r=>key==='readback'?r.readback_seconds:r.status==='completed'?r.usage?.elapsed_seconds:null).filter(number).sort((a,b)=>a-b);return {mean:values.length?values.reduce((a,b)=>a+b,0)/values.length:null,p95:values.length?values[Math.ceil(.95*values.length)-1]:null,samples:values.length};}
 reports.push({name,model:d.model,rows,readback:score('readback'),judge:score('judge'),readback_time:timing('readback'),judge_time:timing('judge'),failures:rows.filter(r=>r.status==='inference_failed').length,tokens:d.tokens});
 }
 for(const f of files){const d=JSON.parse(await f.text());if(generation!==syntheticGeneration)return;
 if(d.variants&&typeof d.variants==='object'){for(const k of ['schema','reverse_schema','plain_json'])ingest(d.variants[k],f.name+' / '+k);}
 else ingest(d,f.name);}
 box.replaceChildren();
 function add(tag,value,parent=box){const n=document.createElement(tag);n.textContent=String(value);parent.append(n);return n;}
 function table(headers,rows,parent=box){const wrap=add('div','',parent);wrap.style.overflowX='auto';const t=add('table','',wrap),head=add('tr','',add('thead','',t));headers.forEach(v=>add('th',v,head));const body=add('tbody','',t);for(const row of rows){const tr=add('tr','',body);row.forEach(v=>add('td',v,tr));}return t;}
 const pct=v=>number(v)?(100*v).toFixed(1)+'%':'N/A', ms=v=>number(v)?(1000*v).toFixed(2):'N/A';
 add('h3','Exploratory results · '+reports.length+' experiments');
 add('p','Scores recomputed from imported rows. Timing is reported, not independently measured here. V4 uses routed evidence; comparisons are not identical-prompt experiments.');
 const signature=r=>JSON.stringify(r.rows.map(x=>[x.id,x.expected,Object.keys(x.claim).sort().map(k=>[k,x.claim[k]])]).sort((a,b)=>a[0].localeCompare(b[0])));
 if(reports.some(r=>signature(r)!==signature(reports[0])))add('p','Warning: claim sets differ. Do not compare scores directly.');
 const summary=[];
 for(const r of reports)for(const key of ['readback','judge']){const m=r[key],t=r[key+'_time'];summary.push({experiment:r.name,method:key,model:key==='judge'?r.model:'deterministic',claims:r.rows.length,...m,mean_ms:t.mean===null?null:t.mean*1000,p95_ms:t.p95===null?null:t.p95*1000,timing_samples:t.samples,failures:key==='judge'?r.failures:0});}
 table(['Experiment','Method','Accuracy','Macro F1','Abstention','False verified','Mean ms','P95 ms','Failures'],summary.map(r=>[r.experiment,r.method,pct(r.accuracy),r.macro_f1.toFixed(3),pct(r.abstention),pct(r.false_verified),r.mean_ms===null?'N/A':r.mean_ms.toFixed(2),r.p95_ms===null?'N/A':r.p95_ms.toFixed(2),r.failures]));
 add('h3','Accuracy and latency');
 const max=Math.max(1,...summary.map(r=>r.mean_ms||0));
 for(const r of summary){add('p',r.experiment+' · '+r.method+' · '+pct(r.accuracy)+' · '+(r.mean_ms===null?'N/A':r.mean_ms.toFixed(2)+' ms'));const a=add('progress','');a.max=1;a.value=r.accuracy;a.setAttribute('aria-label','Accuracy');if(r.mean_ms!==null){const b=add('progress','');b.max=max;b.value=r.mean_ms;b.setAttribute('aria-label','Mean latency');}}
 const select=add('select','');select.setAttribute('aria-label','Select experiment');reports.forEach((r,i)=>{const o=add('option',r.name,select);o.value=i;});
 const filter=add('select','');filter.setAttribute('aria-label','Filter claims');for(const [v,t] of [['all','All claims'],['wrong','Judge errors'],['risk','False verifications']]){const o=add('option',t,filter);o.value=v;}
 const detail=add('div','');
 function draw(){detail.replaceChildren();const r=reports[Number(select.value)];add('h3',r.model+' · '+r.rows.length+' claims',detail);
 add('p','Reported tokens: '+(number(r.tokens?.prompt_tokens)?r.tokens.prompt_tokens:'N/A')+' input / '+(number(r.tokens?.output_tokens)?r.tokens.output_tokens:'N/A')+' output',detail);
 const gold=[...new Set(r.rows.map(x=>x.expected))];const majority=Math.max(...gold.map(l=>r.rows.filter(x=>x.expected===l).length))/r.rows.length;add('p','Majority-class accuracy reference: '+pct(majority),detail);
 for(const key of ['readback','judge']){add('h4',key+' confusion matrix',detail);const cols=[...labels,'FAILED'];table(['Expected / predicted',...cols],gold.map(l=>[l,...cols.map(c=>r.rows.filter(x=>x.expected===l&&(x[key]??'FAILED')===c).length)]),detail);}
 const rows=r.rows.filter(x=>filter.value==='all'||(filter.value==='wrong'&&x.judge!==x.expected)||(filter.value==='risk'&&x.judge==='VERIFIED'&&x.expected!=='VERIFIED'));
 add('h3','Claim explorer · '+rows.length+' rows',detail);table(['ID','Claim','Expected','Readback','Judge','Status'],rows.map(x=>[x.id,JSON.stringify(x.claim),x.expected,x.readback,x.judge??'FAILED',x.judge==='VERIFIED'&&x.expected!=='VERIFIED'?'FALSE VERIFICATION':x.status]),detail);
 }
 select.onchange=draw;filter.onchange=draw;draw();
 const download=add('button','Export comparison summary');download.onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify({scope:'untrusted imported synthetic results; not independent validation',summary},null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='readback-synthetic-summary.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 }catch(e){if(generation===syntheticGeneration)box.textContent='Import failed: '+e.message;}
};

function chatBubble(role,message){const n=document.createElement('div');n.className='bubble '+role;n.textContent=message;el('chatlog').append(n);while(el('chatlog').children.length>40)el('chatlog').firstChild.remove();el('chatlog').scrollTop=el('chatlog').scrollHeight;return n;}
let chatting=false, previousIntent=null;
el('case').addEventListener('change',()=>{previousIntent=null;el('chatlog').replaceChildren();chatBubble('assistant','Incident changed. Start a new investigation.');});
el('newchat').onclick=()=>{if(!chatting){previousIntent=null;el('chatlog').replaceChildren();chatBubble('assistant','New conversation. Ask about the selected incident.');}};
function isFollowup(message){return /^(can you |could you |please )?(explain (that|this) further|elaborate|tell me more|why is that)\??$/.test(message.toLowerCase().trim());}
function deterministicIntent(message,previous){const q=message.toLowerCase().trim();if(/\b(restart|delete|scale|deploy|execute|kill|modify)\b/.test(q))return 'help';if(/^(can you |could you |please )?(explain (that|this) further|elaborate|tell me more|why is that)\??$/.test(q))return previous||'help';if(/root cause|what caused/.test(q))return 'root_cause';if(/analy[sz]e|summari[sz]e|overview|what is happening/.test(q))return 'summary';if(/check|recommend|investigate|next step|what should/.test(q))return 'checks';if(/finding|verified|evidence/.test(q))return 'findings';if(/incident/.test(q))return 'summary';return 'help';}
async function groundedWithRetry(i){for(let attempt=0;;attempt++){try{return await request('/api/cases/'+i+'/grounded',{method:'POST',headers:{'Content-Type':'application/json'},body:'null'});}catch(e){if(e.status!==409||attempt>=3)throw e;await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)));}}}
async function chatSend(message){
 if(chatting||dashboardBusy||!message.trim())return;
 chatting=true;busy(false);
 const i=el('case').value;chatBubble('user',message);const reply=chatBubble('assistant','Case '+i+' · Checking local evidence…');
 try{
 let intent=deterministicIntent(message,previousIntent), mode='deterministic';
 const followup=isFollowup(message);
 if(followup&&previousIntent){mode='context_followup';}
 else if(el('aichat').checked&&!followup){const routed=await request('/api/chat/intent',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:message,previous:previousIntent})});intent=routed.intent;mode=routed.mode;}

 const q=({summary:'summary',findings:'findings',checks:'checks',root_cause:'root cause',help:'help'})[intent];
 if(intent==='help'||!q){reply.textContent='I can summarize the selected incident, list verified findings, suggest investigation checks, or explain root-cause limitations. Arbitrary AI questions are not supported in this local mode.';return;}
 const d=await groundedWithRetry(i);
 previousIntent=intent;
 const g=d.grounded_report;
 reply.replaceChildren();
 function add(tag,txt,parent=reply){const n=document.createElement(tag);n.textContent=txt;parent.append(n);return n;}
 add('h3','Case '+i+(followup?' · Follow-up explanation':' · Investigation overview'));
 add('p','Evidence coverage: '+g.verified_count+'/'+g.available_count+' projected signals. Incident severity and root cause are not established.');
 const multi=intent==='summary'||/analy[sz]e|overview|summary|summarize/.test(message.toLowerCase()) || (/evidence|finding/.test(message.toLowerCase())&&/check|recommend|next/.test(message.toLowerCase()));
 if(multi||!/check|recommend/.test(q)){
 add('h4','Verified observations');
 for(const f of g.findings){
 const card=add('details','');card.className='evidencecard';
 add('summary',f.text,card);
 add('p',followup?'Interpretation: this is a captured observation, not a causal diagnosis. Inspect the source below.':'Captured evidence reference (local only)',card);
 add('pre',JSON.stringify(f.evidence,null,2),card);
 }
 if(!g.findings.length)add('p','No verified projected observations.');
 }
 if(multi||/check|recommend|summary|incident/.test(q)){
 add('h4','Suggested investigation checks · not executed');
 const list=add('ol','');
 for(const c of d.recommended_checks){const item=add('li',c.recommended_check,list);if(followup){const refs=g.findings.filter(f=>c.evidence_ids.includes(f.observation.id));add('p',refs.length?'Why this check is suggested: '+refs.map(f=>f.text).join(' '):'Why this check is suggested: '+(c.type==='METRIC_COVERAGE'?'Usable metric screening is unavailable.':'Verification coverage is incomplete.'),item);for(const f of refs){const detail=add('details','',item,'evidencecard');add('summary','Inspect supporting capture '+f.observation.id,detail);add('pre',JSON.stringify(f.evidence,null,2),detail);}}}
 }
 if(followup&&intent==='root_cause')add('p','Establishing causation requires corroborating temporal and dependency evidence; the available observations alone cannot establish it.');
 add('p','Keyword matches can overlap; observations are not proof of causation.');
 add('small','Routing: '+mode+' · Deterministic evidence review · Independent accuracy not established');
 const topology=add('button','Open topology explorer');topology.type='button';topology.onclick=()=>{location.hash='topology';el('diagnose').click();};

 }catch(e){reply.textContent='Case '+i+' · '+(e.status===409?'Another investigation is still running. Wait for it to finish and retry.':'Evidence unavailable. '+e.message);}
 finally{chatting=false;busy(false);el('chatlog').scrollTop=el('chatlog').scrollHeight;}
}
el('chatform').onsubmit=e=>{e.preventDefault();const input=el('chatinput');if(!chatting&&!dashboardBusy){const value=input.value;input.value='';chatSend(value);}};
document.querySelectorAll('[data-chat]').forEach(b=>b.onclick=()=>chatSend(b.dataset.chat));
