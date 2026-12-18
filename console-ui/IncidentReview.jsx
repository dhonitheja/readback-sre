import React, {useEffect, useRef, useState} from 'react'

export function duration(seconds){
  if(seconds==null||seconds<0)return '—'
  const s=Math.round(seconds)
  return [s>=3600&&Math.floor(s/3600)+'h',s>=60&&Math.floor(s/60)%60+'m',s%60+'s'].filter(Boolean).join(' ')
}

function useHistory(query,revision){
  const [result,set]=useState({})
  useEffect(()=>{
    let valid=true
    Promise.resolve().then(()=>window.incidentStats(query)).then(data=>{
      if(valid)set({query,data})
    }).catch(()=>{if(valid)set({query,error:true})})
    return ()=>{valid=false}
  },[query,revision])
  return result.query===query?result:{}
}

const date=s=>new Date(s*1000).toLocaleDateString(undefined,{month:'short',day:'numeric',timeZone:'UTC'})
const utc=s=>new Date(s*1000).toISOString().replace('T',' ').slice(0,19)+' UTC'

function Frequency({data}){
  const [hover,set]=useState(null)
  const max=Math.max(1,...data.counts)
  const index=hover??data.counts.length-1
  return <div className="frequency">
    <div className="spread"><b>Daily incidents</b><span>{date(data.start+index*86400)} UTC · {data.counts[index]} opened</span></div>
    <div className="dailyBars" onMouseLeave={()=>set(null)}>
      {data.counts.map((n,i)=><button key={i} aria-label={date(data.start+86400*i)+' UTC · '+n+' opened'}
        onFocus={()=>set(i)} onBlur={()=>set(null)} onMouseEnter={()=>set(i)} onClick={()=>set(i)}
        className={i===index?'selectedDay':''}><span style={{height:n?Math.max(5,100*n/max)+'%':'2px'}}/></button>)}
    </div>
    <div className="spread"><span>{date(data.start)}</span><span>Today · partial</span></div>
  </div>
}

export function Metrics({view}){
  const [days,set]=useState('7')
  useEffect(()=>{
    const update=({detail})=>{if(detail.days)set(String(detail.days))}
    window.addEventListener('readback-view',update)
    return ()=>window.removeEventListener('readback-view',update)
  },[])
  const revision=view.incidents.map(e=>e.id+'-'+e.recovered).join(',')+'-'+Math.floor((view.captured||0)/60)
  const {data,error}=useHistory('days='+days,revision)
  return <div className="monitorMetrics">
    <div className="spread"><h3>Incident analytics</h3>
      <div className="period" role="group" aria-label="Incident period">{['7','30'].map(n=>
        <button key={n} aria-pressed={n===days} onClick={()=>set(n)}>{n} days</button>)}</div></div>
    {data?<><div className="incidentNumbers">
      <div><span>Opened</span><strong>{data.opened}</strong><small>{data.affected} deployment{data.affected===1?'':'s'}</small></div>
      <div><span>Recovered</span><strong>{data.recovered}</strong><small>{data.opened-data.recovered} still open</small></div>
      <div><span>Mean recovery time</span><strong>{duration(data.mttr)}</strong><small>{data.recovered?'Detection to recovery':'No recoveries yet'}</small></div>
      <Frequency key={days} data={data}/>
    </div><small>Retained incidents opened since {date(data.start)} UTC. The mean includes recovered cases only. Monitoring gaps can affect duration.</small></>
    :<p role="status">{error?'Incident analytics unavailable.':'Loading incident history…'}</p>}
  </div>
}

const capacity=s=>(s.available??'—')+' / '+(s.desired??'—')+' available'
function counters(s){
  return Object.entries(s.counters||{}).map(([key,count])=>key+' · '+(count??'unknown')+(count===1?' restart':' restarts'))
}
function historyNote(e){
  const first=e.timeline?.[0]
  if(!first)return 'Only stored snapshots are available. Intermediate restart counts were not recorded.'
  const prefix=first.ordinal>1?'Showing the latest 50 changes. ':first.stamp>e.opened?'Change recording began after detection. ':''
  return prefix+'Repeated readings are grouped. Restart counts belong to each pod UID and container. Samples may miss changes.'
}
function Changes({event}){
  return <div className="changeLog">
    <h3>Observed changes</h3>
    <small>{historyNote(event)}</small>
    {!!event.timeline?.length&&<ol>{event.timeline.map(s=><li key={s.ordinal} className={'point'+s.state}>
      <time>{utc(s.stamp)}</time>
      <b>{s.state} · {capacity(s)}</b>
      {s.reason!==s.state&&<span>{s.reason}</span>}
      {Object.keys(s.counters).length===1&&<span>{counters(s)[0].split('/').pop()}</span>}
      <details><summary>Generation {s.generation??'—'} · {s.pods.length} {s.pods.length===1?'pod':'pods'} · Pod details</summary>
        <div>{s.pods.join(', ')}</div>
        {counters(s).map(text=><small key={text}>{text}</small>)}
      </details>
    </li>)}</ol>}
  </div>
}
function exportReport(e){
  const lines=['Readback SRE · Incident #'+e.id,e.name+' · Deployment UID '+e.uid,
    'Severity at detection · '+e.severity,'Trigger · '+e.reason,
    'First detected · '+utc(e.opened),'Recovered · '+(e.after?utc(e.recovered):'Open at export'),
    'Observed duration · '+(e.after?duration(e.recovered-e.opened):'Pending recovery')]
  for(const s of [e.before,e.after].filter(Boolean)){
    lines.push('',s.state+' · '+capacity(s),'Generation '+(s.generation??'unknown'),
      'Pods · '+(s.pods.join(', ')||'none observed'),...counters(s))
  }
  lines.push('','Observed changes',historyNote(e))
  for(const step of e.timeline||[]){
    lines.push('',utc(step.stamp)+' · '+step.state+' · '+capacity(step),
      'Generation '+(step.generation??'unknown')+' · '+step.reason,
      'Pods · '+(step.pods.join(', ')||'none observed'),...counters(step))
  }
  lines.push('','Suggested follow-up',e.guidance,'',scope,'Exported · '+utc(Date.now()/1000))
  const url=URL.createObjectURL(new Blob([lines.join('\n')+'\n'],{type:'text/plain;charset=utf-8'}))
  const a=document.createElement('a')
  a.href=url
  a.download='readback-incident-'+e.id+'.txt'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
const scope='Recovery requires three stable readings over at least ten seconds. Gaps may extend the observed duration. Root cause, remediation and customer impact are unconfirmed.'
function Snapshot({title,s,stamp}){
  return <div className="reviewSnapshot">
    <b>{title}</b>
    {s?<><small>{utc(stamp)}</small><strong>{capacity(s)}</strong>
      <span>Generation {s.generation??'—'} · {s.state}</span>
      <p>{s.pods.join(', ')||'No pods observed'}</p>
      {counters(s).map(line=><small key={line}>{line}</small>)}</>:<p>Awaiting stable recovery</p>}
  </div>
}

export function Review({id,revision,close}){
  const ref=useRef()
  const {data:e,error}=useHistory('id='+id,revision)
  useEffect(()=>{const d=ref.current;d.showModal();return ()=>d.close()},[])
  return <dialog ref={ref} className="incidentReview" aria-labelledby="reviewTitle" onCancel={close}>
    <div className="spread"><span className="eyebrow">Incident #{id}</span><button onClick={close}>Close</button></div>
    <h2 id="reviewTitle">{e?.name||'Incident review'}</h2>
    {e?<><div className="reviewLead"><span className={'impact '+e.severity}>{e.severity} at detection</span>
      <b>{e.after?'Recovered in '+duration(e.recovered-e.opened):'Open'}</b></div>
      <p>Deployment UID {e.uid}</p>
      <p><b>Trigger</b> · {e.reason}</p>
      <div className="reviewPair"><Snapshot title="First detected" s={e.before} stamp={e.opened}/>
        <Snapshot title="Recovery" s={e.after} stamp={e.recovered}/></div>
      <Changes event={e}/>
      <div className="reviewAdvice"><b>Suggested follow-up</b><div>{e.guidance}</div></div>
      <p>{scope}</p>
      <button className="primary" onClick={()=>exportReport(e)}>Download {e.after?'postmortem':'incident summary'}</button>
      </>:<p role="status">{error?'Incident unavailable. It may have expired from local history.':'Loading snapshots…'}</p>}
  </dialog>
}
