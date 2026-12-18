import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'

const clock=s=>new Date(s*1000).toLocaleTimeString()
function Monitor({view}){
  const [filter,set]=useState('All')
  if(!view?.enabled)return null
  const live=view.status==='Live'
  const recent=view.incidents.filter(e=>filter==='All'||(filter==='Open'?!e.recovered:e.recovered))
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
    <div className="spread"><b>Incident history · latest 50 with open cases first</b>
      <select value={filter} onChange={e=>set(e.target.value)} aria-label="Filter monitor incidents">{['All','Open','Recovered'].map(k=><option key={k}>{k}</option>)}</select></div>
    <div className="scroll">{recent.length?<table><thead><tr><th>Deployment</th><th>Trigger</th><th>First detected</th><th>Observed duration</th><th>State</th></tr></thead>
      <tbody>{recent.map(e=><tr key={e.id}><td>{e.name}</td><td>{e.reason}</td><td>{new Date(e.opened*1000).toLocaleString()}</td>
      <td>{e.recovered||live?Math.max(0,Math.round((e.recovered||view.captured)-e.opened))+' s':'—'}</td>
      <td className={e.recovered?'VERIFIED':'CONTRADICTED'}>{e.recovered?'Recovered':'Open'}</td></tr>)}</tbody></table>:<p>No matching incidents.</p>}</div>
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
