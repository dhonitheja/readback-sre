// Pure comparison of independent, authenticated inspection responses.
export const utc = seconds => new Date(seconds*1000).toISOString()
export const workload = data => data?.chain.find(r=>r.kind==='Deployment')
export const regular = data => data.containers.filter(c=>c.group==='containers')
export const failed = data => data.ready==='False' || data.replicas.available < data.replicas.desired ||
  regular(data).some(c=>['CrashLoopBackOff','Error','OOMKilled','ImagePullBackOff','ErrImagePull'].includes(c.state))

export function plan(data){
  const steps=new Set()
  for(const c of regular(data)){
    const code=c.startup?.explicit_exit
    if(code>0 && c.previous_exit===code && c.previous==='Error')
      steps.add(c.name+' · The shell explicitly exits with code '+code+', matching the last failure. Review the command override and restore the intended entrypoint if appropriate.')
    else if(c.previous==='OOMKilled'||c.state==='OOMKilled')
      steps.add(c.name+' · Compare memory use with limits before changing allocation or addressing a leak.')
    else if(['ImagePullBackOff','ErrImagePull'].includes(c.state))
      steps.add(c.name+' · Confirm the image reference and registry access before updating the rollout.')
    else if(c.state==='CrashLoopBackOff'||c.state==='Error')
      steps.add(c.name+' · Inspect previous logs and startup configuration before choosing a change.')
    for(const e of data.timeline)if(e.probe_failed&&e.group===c.group&&e.container===c.name)
      steps.add(c.name+' · Review the retained '+e.probe_failed.toLowerCase()+' probe warning against the endpoint and startup time.')
  }
  if(data.replicas.state==='mismatch')steps.add('Check rollout progress and replica availability before restoring traffic.')
  if(!steps.size)steps.add('Review readiness transitions and recent workload changes before taking action.')
  return [...steps]
}

export function sameDeployment(base,next){
  const a=workload(base), b=workload(next)
  return Boolean(a?.uid && b && ['uid','namespace','name'].every(k=>a[k]===b[k]))
}

export function advance(base, series, next){
  const stop=message=>({series:[],message,passed:false})
  if(!sameDeployment(base,next))
    return stop('Different or unresolved deployment. Select a pod from the original deployment.')
  const r=next.replicas, containers=regular(next)
  const t=next.capture.started_unix, prior=series.at(-1)
  if(!(t>base.capture.finished_unix) || (prior && !(t>prior.capture.finished_unix)))
    return stop('Waiting for a newer capture.')
  if(!failed(base))return stop('The baseline does not establish degradation.')
  if(next.terminating!==false || next.ready!=='True' || r.state!=='matched' ||
     !(r.generation>0) || !(r.desired>0) || r.updated!==r.desired ||
     !containers.length || containers.some(c=>c.state!=='running'||!Number.isInteger(c.restarts)))
    return stop('Recovery unconfirmed. Check readiness, container status and rollout progress.')
  const signature=d=>JSON.stringify([d.chain[0].uid,d.replicas.generation,
    regular(d).map(c=>[c.name,c.restarts]).sort()])
  const keep=prior && signature(prior)===signature(next) && t-prior.capture.started_unix<=30
  const samples=[...(keep?series:[]),next].slice(-12)
  const seconds=t-samples[0].capture.started_unix
  const passed=samples.length>=3 && seconds>=10
  return {series:samples,passed,message:(passed?'Recovery observed':'Checking stability')+
    ' · '+samples.length+' healthy samples over '+Math.floor(seconds)+' s'}
}

export function postmortem(before, after, result, reviewed, providers){
  const lines=['READBACK SRE  /  Incident postmortem',utc(Date.now()/1000),'',
    'Assessment',before===after||result.message==='No baseline'?'Single inspection. Recovery has not been checked.':result.message,'Review decision · '+(reviewed||'Pending'),
    'Readback made no cluster changes. Recovery describes sampled conditions only.',
    'Separate reads may miss transitions. Root cause and customer impact are unconfirmed.']
  function snapshot(label,d){
    lines.push('',label+' · '+utc(d.capture.started_unix),d.chain[0].namespace,
      ...d.chain.map(r=>r.kind+' / '+r.name+' · UID '+r.uid),
      'Ready '+d.ready+' · Available '+(d.replicas.available??'unknown')+' / '+(d.replicas.desired??'unknown'))
    for(const c of d.containers){
      lines.push(c.name+' · '+c.state+' · Restarts '+(c.restarts??'unknown')+' · Previous '+(c.previous??'unknown')+' · Previous exit '+(c.previous_exit??'unknown'))
      if(c.log_check)lines.push(c.log_check.state+' '+(c.log_check.matches||[]).join(', '))
    }
    lines.push('Event coverage · '+d.events,...d.timeline.map(e=>[e.utc,e.target,e.signal,e.probe_failed].filter(Boolean).join(' · ')),
      'Evidence SHA-256 '+d.results[0].evidence_input_sha256,
      d.audit?'Audit '+d.audit.id+' · '+d.audit.sha256:'Audit disabled')
  }
  snapshot('Baseline',before)
  lines.push('','Recommended checks',...plan(before))
  if(after&&sameDeployment(before,after))snapshot('Latest inspection',after)
  if(result.series.length)lines.push('','Healthy samples · UTC / evidence SHA-256',...result.series.map(d=>utc(d.capture.started_unix)+' '+d.results[0].evidence_input_sha256))
  if(providers.length)lines.push('','Independent AI drafts · statement counts',...providers)
  return lines.join('\n')
}
