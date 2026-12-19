import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'

import {Metrics, Review, duration} from './IncidentReview.jsx'

const clock=s=>new Date(s*1000).toLocaleTimeString()
function Monitor({view}){
  const [filter,set]=useState('All')
  const [selected,select]=useState(null)
  React.useEffect(()=>{
    function navigate({detail}){
      if(detail.id)select(detail.id)
      if(detail.filter)set(detail.filter)
      const anchor=detail.days?'.monitorMetrics':(detail.history||detail.filter==='Open')?'.observer .scroll':'.observer'
      document.querySelector(anchor)?.scrollIntoView({block:'center'})
    }
    window.addEventListener('readback-view',navigate)
    return ()=>window.removeEventListener('readback-view',navigate)
  },[])
  if(!view?.enabled)return null
  const live=view.status==='Live'
  const recent=view.incidents.filter(e=>filter==='All'||(filter==='Open'?e.recovered==null:e.recovered!=null))
  return <section className="observer">
    <div className="spread"><h2>Deployment monitor</h2>
      <strong className={live?'VERIFIED':'CONTRADICTED'}>{view.status} {live?' · '+clock(view.captured):''}</strong></div>
    {view.invalidHooks&&<p role="alert">Check webhook configuration. New alerts cannot be queued.</p>}
    {(view.pending>0||view.failed>0)&&<p role="status">Notifications · {view.pending} queued · {view.failed} failed after retries</p>}
    {!live&&<p role="status">No current reading. Check the reader session and cluster connection. Saved events are historical.</p>}
    {live&&<><small>Namespace deployments · {view.active} open incidents · Checks every 5 seconds after each read</small>
    <div className="workloads">{view.workloads.map(w=><article key={w.uid}>
      <div className="spread"><b>{w.name}</b><strong className={w.state==='Healthy'?'VERIFIED':w.state==='Failing'?'CONTRADICTED':'NOT_VERIFIABLE'}>{w.state}</strong></div>
      <p>{w.available??'—'} / {w.desired??'—'} available · {w.increase==null?'No comparable count':'+'+w.increase+' restarts'}</p>
      {w.reason!==w.state&&<p>{w.reason}</p>}
      {w.pods.map(p=><button key={p} onClick={()=>window.inspectMonitored(p)}>Inspect {p}</button>)}
    </article>)}</div>
    {!view.workloads.length&&<p>No deployments returned.</p>}</>}
    <Metrics view={view}/>
    <div className="spread"><h3>Incident history</h3>
      <select value={filter} onChange={e=>set(e.target.value)} aria-label="Filter monitor incidents">{['All','Open','Recovered'].map(k=><option key={k}>{k}</option>)}</select></div>
    <small>Latest 50 across all dates, open first. Severity reflects available replicas at detection.</small>
    <div className="scroll">{recent.length?<table><thead><tr><th>Deployment</th><th>Severity</th><th>Trigger</th><th>First detected</th><th>Duration</th><th>State</th><th>Details</th></tr></thead>
      <tbody>{recent.map(e=><tr key={e.id}><td data-label="Deployment"><b>{e.name}</b></td>
      <td data-label="Severity"><span className={'impact '+e.severity}>{e.severity}</span></td>
      <td data-label="Trigger">{e.reason}</td><td data-label="First detected">{new Date(e.opened*1000).toLocaleString()}</td>
      <td data-label="Duration">{e.recovered!=null||live?duration((e.recovered??view.captured)-e.opened):'—'}</td>
      <td data-label="State" className={e.recovered!=null?'VERIFIED':'CONTRADICTED'}>{e.recovered!=null?'Recovered':'Open'}</td>
      <td data-label="Details"><button className="reviewLink" aria-label={'Review '+e.name+' incident '+e.id} onClick={()=>select(e.id)}>Review →</button></td></tr>)}</tbody></table>:<p>No matching incidents.</p>}</div>
    {selected!=null&&<Review id={selected} revision={view.incidents.find(e=>e.id===selected)?.recovered??view.captured} close={()=>select(null)}/>}
    <small>Recovery requires three stable samples spanning ten seconds. Missing workloads stay unresolved. These records are separate from pinned investigations.</small>
  </section>
}
const root=createRoot(document.getElementById('monitor'))
let generation=0,timer
window.stopMonitor=()=>{
  generation++
  clearTimeout(timer)
  root.render(null)
}
window.startMonitor=()=>{
  window.stopMonitor()
  const id=generation
  async function update(){
    let view
    try{view=await window.monitorView()}
    catch{view={enabled:true,status:'Unavailable',incidents:[]}}
    if(id!==generation)return
    root.render(<Monitor view={view}/>)
    if(view.enabled)timer=setTimeout(update,5000)
  }
  update()
}
