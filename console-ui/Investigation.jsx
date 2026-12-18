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
function draw(){root.render(<Center before={base} current={latest} decision={reviewed} outcome={result} models={providers}/>)}
function reset(){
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
window.observeIncident=data=>{
  latest=data
  if(base&&reviewed)result=advance(base,result.series,data)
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
  function pin(){
    if(!current||current!==latest||!failed(current)||!workload(current)?.uid)return
    base=current
    result=waiting('Review the proposed steps before checking recovery.')
    window.syncModels()
    draw()
  }
  function approve(){
    window.pauseMonitoring()
    reviewed='Plan approved for manual action at '+utc(Date.now()/1000)
    result=waiting('Apply any approved change outside Readback. Reload resources, select the replacement pod and sample it.')
    draw()
  }
  const after=before&&current&&sameDeployment(before,current)&&current!==before&&current.capture.started_unix>data.capture.finished_unix?current:null
  return <article className={'center'+(outcome.passed?' recovered':'')}>
    <div className="spread"><div><div className="eyebrow">Incident investigation</div>
      <h2>{workload(data)?.name||data.chain[0].name}</h2></div>
      <b className="badge">{before?outcome.passed?'Recovery observed':decision?'Plan approved':'Baseline pinned':failed(data)?'Degraded':'Inspection'}</b></div>
    {before&&<div className="snapshots"><Snapshot title="Before" data={before}/><Snapshot title="Latest" data={after}/></div>}
    {before&&after&&before.chain[0].uid!==after.chain[0].uid&&<small>Pod UID changed. Restart counters belong to separate instances.</small>}
    <ol>{plan(data).map(step=><li key={step}>{step}</li>)}</ol>
    {before&&<p role="status">{outcome.message}</p>}
    {decision&&<small>{decision}. Requires 3 healthy samples over at least 10 seconds. Gaps over 30 seconds reset the check.</small>}
    {models.map(row=><p key={row}>{row}</p>)}
    <div className="logrow">
      {!before&&failed(data)&&workload(data)?.uid&&<button className="primary" onClick={pin}>Pin failure baseline</button>}
      {before&&!decision&&<button className="primary" onClick={approve}>Approve plan for manual action</button>}
      {decision&&<button onClick={()=>document.getElementById('watchPod').click()}>Start or stop recovery sampling</button>}
      <button onClick={()=>window.savePostmortem(postmortem(data,after,outcome,decision,models))}>Download postmortem</button>
      {before&&<button onClick={reset}>Release baseline</button>}
    </div>
    <small>Read only · Approval stays in this tab. No command is executed. Export before refreshing the page.</small>
  </article>
}
