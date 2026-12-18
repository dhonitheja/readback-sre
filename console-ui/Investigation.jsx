import React,{useState} from 'react'
import {createRoot} from 'react-dom/client'
import {advance,failed,plan,postmortem,regular,utc,workload,sameDeployment} from './recovery.mjs'

export function Trend({container}){
  const samples=container.history?.samples||[]
  const [index,pick]=useState(null)
  const values=samples.map(s=>s.restarts).filter(Number.isInteger)
  if(samples.length<2||!values.length)return null
  const low=Math.min(...values),high=Math.max(...values)
  const active=samples[index]||samples.at(-1)
  return <div className="trend">
    <div className="spread"><b>Restart history</b><small>{samples.length} observations · 5 min window</small></div>
    <div className="sticks">{samples.map((s,i)=><button key={i} aria-label={utc(s.unix)+' '+s.state+' '+(s.restarts??'unknown')+' restarts'}
      onMouseEnter={()=>pick(i)} onFocus={()=>pick(i)} onClick={()=>pick(i)} className={active===s?'chosen':''}>
      <span style={{height:s.restarts==null?'2%':(20+80*(s.restarts-low)/Math.max(1,high-low))+'%'}}/>
    </button>)}</div>
    <small>{utc(active.unix).slice(11,19)} UTC · {active.state} · {active.restarts??'Unknown'} restarts · Range {low}–{high} · Spacing by sample</small>
  </div>
}

const waiting=message=>({series:[],message,passed:false})
let base=null, latest=null, reviewed=null, providers=[], result=waiting('No baseline')
const root=createRoot(document.getElementById('recovery'))
let enabled=false, cases=[], version=0, notice='', restored=false
const shelf=createRoot(document.getElementById('incidentShelf'))
function showShelf(){
  shelf.render(<section className="shelf">
    <div className="spread"><b>Saved investigations · {cases.length}</b>
      <button onClick={()=>window.withArchive(window.loadArchive)}>Refresh history</button></div>
    <small role="status">{notice||(enabled?'Local SQLite · Pin a failure to save it.':'Tab only · Restart with -SaveIncidents to retain investigations.')}</small>
    {cases.length>0&&<div className="scroll">{cases.map(item=>
      <div key={item.id} className="spread caseRow">
        <span><b>{item.name}</b> · {item.state} · {utc(item.modified)} · {item.id.slice(0,8)}</span>
        <button onClick={()=>window.withArchive(()=>restore(item.id))}>Open investigation</button>
      </div>)}</div>}
  </section>)
}
window.loadArchive=async()=>{
  try{
    const info=await window.archiveRequest()
    enabled=info.enabled
    cases=info.cases
    notice=''
  }catch{cases=[];notice='History unavailable. Check the server and audit path.'}
  showShelf()
}
window.clearShelf=()=>{
  cases=[]
  enabled=false
  notice=''
  shelf.render(null)
}
async function restore(id){
  try{
    const saved=await window.archiveRequest({action:'open',id})
    window.clearCurrentInspection()
    base=saved.before
    latest=base
    providers=[]
    version=saved.version
    reviewed=saved.approved?'Plan approved for manual action at '+utc(saved.approved):null
    result=waiting(reviewed?'Select a pod and sample it to check recovery.':'Review the saved plan.')
    for(const sample of saved.samples){
      latest=sample
      result=advance(base,result.series,sample)
    }
    restored=true
    notice='Opened a saved capture. Select a pod to collect new evidence.'
    draw()
    document.getElementById('recovery').scrollIntoView()
  }catch{notice='Unable to reopen. Check the audit journal and refresh history.'}
  showShelf()
}
async function write(action,data,reset=false){
  try{
    const doc={action,id:base.audit.id}
    if(action!=='pin')doc.version=version
    if(data){doc.sample=data.audit.id;doc.reset=reset}
    const saved=await window.archiveRequest(doc)
    version=saved.version
    await window.loadArchive()
    notice='Saved to the local incident journal.'
    showShelf()
    return saved
  }catch{
    notice='Change not saved. Reopen the saved investigation or check the journal.'
    showShelf()
    return null
  }
}

function draw(){root.render(<Center before={base} current={latest} decision={reviewed} outcome={result} models={providers}/>)}
function reset(){
  version=0
  restored=false
  base=null
  reviewed=null
  providers=[]
  result=waiting('No baseline')
  draw()
}
window.clearInvestigation=()=>{latest=null;reset()}
window.clearSnapshot=()=>{
  latest=null
  if(base&&reviewed)result=waiting('Inspect a pod from the pinned deployment.')
  draw()
}
window.captureFailed=()=>{
  latest=null
  if(base)result=waiting('Inspection failed. Collect fresh samples.')
  draw()
}
window.observeIncident=async data=>{
  restored=false
  latest=data
  if(base&&reviewed){
    const restart=!result.series.length
    result=advance(base,result.series,data)
    if(version&&sameDeployment(base,data)){
      const saved=await write('sample',data,restart)
      if(!saved&&base)result=waiting('Sample not saved. Reopen the last saved capture.')
    }
  }
  else if(base&&!sameDeployment(base,data))result=waiting('Different deployment. The plan below applies only to the pinned baseline.')
  draw()
}
window.modelSummary=rows=>{
  if(!base)return
  const matches=rows.filter(r=>r.data.resource.uid===base.chain[0].uid)
  if(!matches.length)return
  providers=matches.map(({data,counts,container})=>data.generation.model+' · '+container+' · '+utc(data.capture.started_unix)+' · '+
    Object.entries(counts).map(([k,v])=>v+' '+k.replaceAll('_',' ')).join(' / ')+(data.audit?' · Audit '+data.audit.id:''))
  draw()
}
window.forgetSummary=()=>{providers=[];draw()}

function Snapshot({title,data}){
  if(!data)return <div><b>{title}</b><p>Awaiting inspection</p></div>
  const r=data.replicas
  return <div><b>{title}</b><small> · {utc(data.capture.started_unix).slice(11,19)} UTC</small>
    <p>{data.chain[0].name}</p>
    <strong>Ready {data.ready} · {r.available??'—'}/{r.desired??'—'} available</strong>
    {regular(data).map(c=><small key={c.name}>{c.name} · {c.state} · {c.restarts??'—'} restarts</small>)}
  </div>
}
function Center({before,current,decision,outcome,models}){
  const data=before||current
  if(!data)return null
  async function pin(){
    if(!current||current!==latest||!failed(current)||!workload(current)?.uid)return
    base=current
    if(enabled && !(await write("pin"))){reset();return}
    if(!base)return
    result=waiting('Review the proposed steps before checking recovery.')
    window.syncModels()
    draw()
  }
  async function approve(){
    window.pauseMonitoring()
    const saved=version?await write('approve'):null
    if(!base || (version&&!saved))return
    reviewed='Plan approved for manual action at '+utc(saved?.approved??Date.now()/1000)
    result=waiting('Apply any approved change outside Readback. Reload resources, select the replacement pod and sample it.')
    draw()
  }
  const after=before&&current&&sameDeployment(before,current)&&current!==before&&current.capture.started_unix>data.capture.finished_unix?current:null
  return <article className={'center'+(outcome.passed?' recovered':'')}>
    <div className="spread"><div><div className="eyebrow">{restored?"Saved investigation · Historical snapshot":"Incident investigation"}</div>
      <h2>{workload(data)?.name||data.chain[0].name}</h2></div>
      <b className="badge">{before?outcome.passed?'Recovery observed':decision?'Plan approved':'Baseline pinned':failed(data)?'Degraded':'Inspection'}</b></div>
    {before&&<div className="snapshots"><Snapshot title="Before" data={before}/><Snapshot title="Latest" data={after}/></div>}
    {before&&after&&before.chain[0].uid!==after.chain[0].uid&&<small>Pod UID changed. Restart counters belong to separate instances.</small>}
    <ol>{plan(data).map(step=><li key={step}>{step}</li>)}</ol>
    {before&&<p role="status">{outcome.message}</p>}
    {decision&&<small>{decision}. Requires 3 healthy samples over at least 10 seconds. Gaps over 30 seconds reset the check.</small>}
    {models.map(row=><p key={row}>{row}</p>)}
    <div className="logrow">
      {!before&&failed(data)&&workload(data)?.uid&&<button className="primary" onClick={()=>window.withArchive(pin)}>Pin failure baseline</button>}
      {before&&!decision&&<button className="primary" onClick={()=>window.withArchive(approve)}>Approve plan for manual action</button>}
      {decision&&<button onClick={()=>document.getElementById('watchPod').click()}>Start or stop recovery sampling</button>}
      <button onClick={()=>window.savePostmortem(postmortem(data,after,outcome,decision,models))}>Download postmortem</button>
      {before&&<button onClick={()=>window.withArchive(()=>{latest=null;reset()})}>Release baseline</button>}
    </div>
    <small>Read only · No command is executed. {version?"Saved history is available after sign-in. AI summaries stay in this tab.":"Export before closing this tab."}</small>
  </article>
}
