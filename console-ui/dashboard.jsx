import './Assistant'
import './Monitor'
import {Trend} from './Investigation'
import React, {useState, useEffect} from 'react'
import {createRoot} from 'react-dom/client'

const paths = {
 overview:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 pod:'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10',
 claim:'M12 2 3 6v6q0 6 9 10 9-4 9-10V6zM8 12l3 3 5-6',
 audit:'M3 11a9 9 0 1 1 2 7M3 4v7h6M12 7v5l4 2',
 pulse:'M2 12h5l3-9 4 18 3-9h5',
 check:'M3 12l6 6L21 5', cross:'M5 5l14 14M19 5 5 19',
 gap:'M12 3 2 21h20zM12 10v4m0 3v.5',
 key:'M14 14a6 6 0 1 0-4-4L2 18v4h5v-3h3z',
 report:'M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h4'
}
function Icon({id}) {
 return <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true"><path d={paths[id]}/></svg>
}
const nav={overview:'Overview',pod:'Investigation',report:'Incident report',verifyClaim:'Claim verifier',audit:'Audit history',key:'Connection'}
function Rail(){
 const [active,set]=useState(location.hash.slice(1))
 useEffect(()=>{
   function track(){
    const ids=['overview','pod','report','verifyClaim','audit']
    const box=document.getElementById('key').getBoundingClientRect()
    if(location.hash==='#key' && box.top<=40 && box.bottom>0){
      set('key')
      return
    }
    set(ids.filter(k=>document.getElementById(k).getBoundingClientRect().top<140).at(-1)||'overview')
   }
   function navigate(){
     if(location.hash==='#key'){
       const panel=document.getElementById('key')
       panel.scrollIntoView({block:'start'})
       panel.focus({preventScroll:true})
     }
     track()
   }
   function repeat(event){
     if(event.target.closest('a[href="#key"]') && location.hash==='#key')navigate()
   }
   navigate()
   window.addEventListener('hashchange',navigate)
   window.addEventListener('scroll',track)
   document.addEventListener('click',repeat)
   return ()=>{
     window.removeEventListener('scroll',track)
     window.removeEventListener('hashchange',navigate)
     document.removeEventListener('click',repeat)
   }
 },[])
 return <aside><div className="brand"><b><Icon id="pulse"/></b>Readback <em>SRE</em></div>
 <nav>{Object.entries(nav).map(([id,label])=><a key={id} href={'#'+id} aria-current={active===id?'location':undefined} className={active===id?'active':''}><Icon id={id==='verifyClaim'?'claim':id}/>{label}</a>)}</nav>
 <footer><Icon id="claim"/> Local · Read only</footer></aside>
}
const colors=['#7255ee','#079d80','#ed526c','#df890b','#8392ab']
const labels=['Requests','Verified','Contradicted','Insufficient telemetry','Other outcomes']
const keys=['','VERIFIED','CONTRADICTED','INSUFFICIENT_TELEMETRY']
function counts(results){
 const n=[0,0,0,0,0]
 for(const {verdict} of results)n[keys.indexOf(verdict)>0?keys.indexOf(verdict):4]++
 return n
}
function Analytics({data}){
 const [limit,set]=useState(24)
 const ok=data?.state==='valid', v=data?.verdicts||{}
 const total=Object.values(v).reduce((a,b)=>a+b,0)
 const n=keys.map(k=>k?v[k]||0:data?.count||0)
 n.push(total-n[1]-n[2]-n[3])
 const series=(data?.records||[]).slice(0,limit).reverse().map(r=>({time:new Date(r.timestamp*1000).toLocaleTimeString(),values:counts(r.results),size:r.results.length}))
 const peak=Math.max(2,...series.map(s=>s.size))
 let offset=0
 return <>
 <div className="metrics">{labels.slice(0,4).map((label,i)=><div key={label} style={{'--tone':colors[i]}}><span><Icon id={['pulse','check','cross','gap'][i]}/></span><div>{label}<strong>{ok?n[i]:'—'}</strong></div></div>)}</div>
 <div className="charts"><article><div className="chartTitle">Verification activity<select aria-label="Activity range" value={limit} onChange={e=>set(+e.target.value)}>{[12,24,48].map(x=><option key={x} value={x}>Last {x} requests</option>)}</select></div>
 {series.length?<><div className="bars">{series.map((s,i)=><div key={i} tabIndex={0} aria-label={s.time+' · '+s.size+' outcomes'} style={{maxWidth:32}}>
 {s.values.map((value,j)=>value?<div key={j} style={{height:(100*value/peak)+'%',background:colors[j]}}/>:null)}
 <span>{s.time}{s.values.map((value,j)=>value?<div key={j}>{labels[j]} · {value}</div>:null)}</span>
 </div>)}</div><div className="axis"><span>{series[0].time}</span>Outcomes per request<span>{series.at(-1).time}</span></div></>:<p className="empty">Run an audited check to see activity here.</p>}</article>
 <article><div className="chartTitle">All outcomes</div><div className="mix"><div className="ring"><svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="50" stroke="#edf0f7"/>{total>0&&n.map((x,i)=>{
 if(!i||!x)return null
 const length=x*100/total,start=offset
 offset+=length
 return <circle key={i} cx="60" cy="60" r="50" stroke={colors[i]} pathLength="100" strokeDasharray={length+' 100'} strokeDashoffset={-start}/>
 })}</svg><strong>{ok?total:'—'}</strong></div>
 <div>{labels.slice(1).map((l,i)=><div key={l} className="legend"><b style={{background:colors[i+1]}}/>{i===2?'Insufficient':l}<strong>{ok?n[i+1]:'—'}</strong></div>)}</div></div></article></div>
 </>
}
function Diagnostics({data}){
 if(!data)return null
 return <>{data.containers.map(c=>{
 const startup=c.startup||{}, log=c.log_check
 const probes=data.timeline.filter(e=>e.container===c.name&&e.group===c.group&&e.probe_failed)
 const match=startup.explicit_exit>0&&c.previous_exit===startup.explicit_exit&&c.previous==='Error'
 const oom=c.previous==='OOMKilled'||c.state==='OOMKilled'
 const alert=oom||match||c.state==='CrashLoopBackOff'||c.state==='Error'
 return <article className={'diag '+(alert?'risk':'')} key={c.group+c.name}>
 <div className="chartTitle"><Icon id="pod"/>{c.name}<span>{c.state}</span></div>
 <div className="facts">{[['Current exit',c.exit_code],['Previous exit',c.previous_exit],['Last termination',c.previous],['Restarts',c.restarts]].map(([k,v])=><div key={k}>{k}<strong>{v??'—'}</strong></div>)}</div>
 <Trend container={c}/>
 {oom&&<p>Kubernetes recorded OOMKilled. Compare memory usage with the container limit at termination.</p>}
 {match&&<p><b>Likely restart trigger</b> · The configured shell exits with code {startup.explicit_exit}, matching the previous error. Check the workload command override.</p>}
 {!match&&!oom&&alert&&<p>Check the previous exit and logs before attributing the failure to a dependency.</p>}
 <small>{startup.command_override?'Command override':startup.args_override?'Argument override':'No command or argument override'}{startup.explicit_exit!=null?' · Explicit exit '+startup.explicit_exit:''}</small>
 {probes.map((e,i)=><p key={i}>{e.probe_failed} probe failed · {e.utc} · ×{e.count}</p>)}
 {c.group==='containers'&&<div className="logrow"><button onClick={()=>window.readPrevious(c.name)}>Check previous logs</button><small>{log?log.state+(log.matches?.length?' · Literal matches: '+log.matches.join(', '):log.matches?' · No matching indicators in excerpt':''):'Local indicators only · Up to 200 lines / 64 KiB'}</small></div>}
 </article>
 })}</>
}
createRoot(document.getElementById('rail')).render(<Rail/>)
const stats=createRoot(document.getElementById('analytics'))
const details=createRoot(document.getElementById('diagnostics'))
window.updateAnalytics=data=>stats.render(<Analytics data={data}/>)
window.updateDiagnostics=data=>details.render(<Diagnostics data={data}/>)
