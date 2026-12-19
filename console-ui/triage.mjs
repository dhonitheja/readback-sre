export function incidentHistory(v,duration){
  if(!v.enabled)return 'Start the console with -Monitor to check incident history.'
  if(v.status!=='Live')return 'Monitor '+v.status+'. Current health and incident history could not be confirmed.'
  const healthy=v.workloads.filter(w=>w.state==='Healthy').length
  const health=v.workloads.length?healthy+' of '+v.workloads.length+' deployments healthy.':'No deployments visible.'
  const lines=[health+' '+v.active+' open incident'+(v.active===1?'':'s')+'.']
  const records=[...v.incidents].sort((a,b)=>b.opened-a.opened||b.id-a.id)
  if(!records.length)return lines[0]+' No incident records visible. Monitoring gaps are possible.'
  const recovered=records.filter(e=>e.recovered!=null).length
  lines.push('History · '+records.length+' visible, '+recovered+' recovered.')
  for(const e of records.slice(0,3)){
    const outcome=e.recovered==null?'still open':'recovered in '+duration(e.recovered-e.opened)
    lines.push('#'+e.id+' '+e.name+' · '+e.reason+' · '+outcome+'.')
  }
  if(records.length>=50)lines.push('Limited to 50 records, open cases first.')
  return lines.join('\n')
}

// Monitor history is bounded. Matching a symptom is not proof of a common cause.
export function related(view,incident){
  const signature=e=>e.reason.startsWith('Restart spike · ')?'Restart spike':e.reason.split(' · ').at(-1)
  const matches=view.incidents.filter(e=>e.id!==incident.id&&(e.opened<incident.opened||e.opened===incident.opened&&e.id<incident.id)&&signature(e)===signature(incident))
    .sort((a,b)=>Number(b.uid===incident.uid)-Number(a.uid===incident.uid)||b.opened-a.opened)
  if(!matches.length)return 'No earlier matching trigger in the '+view.incidents.length+' visible records.'
  return 'Earlier matches by trigger only: '+matches.slice(0,3).map(e=>'#'+e.id+' '+e.name+
    (e.recovered==null?' (open)':' (recovered in '+Math.round(e.recovered-e.opened)+' s)')).join(', ')+'.'
}

function describe(data){
  const warning=data.timeline.filter(e=>e.warning).at(-1)
  const lines=[data.chain[0].name+' · Ready '+(data.ready??'unknown')+'.']
  for(const c of data.containers.slice(0,4)){
    lines.push(c.name+' · '+c.state+', '+(c.restarts??'unknown')+' restarts.'+
      (c.previous?' Previous termination '+c.previous+(c.previous_exit!=null?' (exit '+c.previous_exit+')':'')+'.':''))
    const code=c.startup?.explicit_exit
    if(code>0&&code===c.previous_exit)lines.push('The configured shell exit matches the previous exit. Review the command override.')
    if(c.log_check)lines.push('Previous logs · '+c.log_check.state+(c.log_check.matches?.length?' · '+c.log_check.matches.join(', '):'')+'.')
  }
  if(data.containers.length>4)lines.push('Showing four containers.')
  if(warning)lines.push('Latest retained warning · '+warning.signal+' at '+warning.utc+'.')
  if(data.events!=='available')lines.push('Event coverage is '+data.events+'.')
  if(data.audit)lines.push('Audit '+data.audit.id)
  return lines.join('\n')
}

export async function investigate(step,api,valid,progress){
  progress('Checking deployments and incident history')
  const v=await api.monitorView()
  if(!valid())return
  if(!v.enabled)throw Error('Start the console with -Monitor.')
  if(v.status!=='Live')throw Error('Monitor unavailable. No current diagnosis.')
  if(step.action==='similar'){
    const reference=step.id?v.incidents.find(e=>e.id===step.id):
      v.incidents.reduce((a,b)=>!a||b.opened>a.opened?b:a,null)
    if(!reference)return 'No matching reference incident in the monitor history.'
    api.navigate({filter:'All'})
    return 'Compared with #'+reference.id+' '+reference.name+' · '+reference.reason+'. '+related(v,reference)
  }
  api.navigate({filter:step.target?'All':'Open'})
  const rank=w=>w.available===0&&w.desired>0?0:w.state==='Failing'?1:2
  const targets=v.workloads.filter(w=>step.target?w.name===step.target:!['Healthy','Scaled down'].includes(w.state)).sort((a,b)=>rank(a)-rank(b))
  if(step.target&&targets.length!==1)return 'No unique deployment named '+step.target+' in the live monitor.'
  if(step.uid&&targets[0]?.uid!==step.uid)return 'Deployment changed since confirmation. Please ask again.'
  const lines=step.target?['Investigating '+step.target+'.']:[v.active+' open incidents. '+targets.length+' of '+v.workloads.length+' deployments need review.']
  if(!v.workloads.length)lines[0]='No deployment data returned. '+v.active+' open incidents.'
  if(!targets.length&&v.active===0)return lines.join(' ')
  const cases=v.incidents.filter(e=>e.recovered==null)
  const missing=step.target?[]:cases.filter(e=>!targets.some(w=>w.uid===e.uid))
  if(missing.length)lines.push('Open without a matching current issue: '+missing.slice(0,5).map(e=>'#'+e.id+' '+e.name).join(', ')+'. Check these manually.')
  if(!step.target&&v.active>cases.length)lines.push('Only the first '+cases.length+' open records are visible.')
  if(targets.length>3)lines.push('Investigating the first 3, prioritizing zero availability.')
  let resources=[]
  if(targets.slice(0,3).some(w=>w.pods.length)){
    progress('Refreshing pod identities')
    try{resources=(await api.discover()).resources}
    catch{lines.push('Resource discovery failed. Monitor evidence only.')}
  }
  let budget=6
  for(const w of targets.slice(0,3)){
    if(!valid())return
    const incident=cases.find(e=>e.uid===w.uid)
    lines.push('\n'+w.name+' · '+w.state+' · '+(w.available??'?')+'/'+(w.desired??'?')+' available. '+w.reason+'.')
    if(incident){
      lines.push('Incident #'+incident.id+'. '+related(v,incident))
      progress('Reviewing incident '+incident.id)
      try{
        const info=await api.incidentStats('id='+incident.id)
        if(info.uid===w.uid)lines.push('Suggested check · '+info.guidance)
      }catch{lines.push('Incident details unavailable.')}
    }
    if(!w.pods.length)lines.push('No current pod to inspect.')
    let inspected=0
    for(const name of w.pods.slice(0,2)){
      if(!valid())return
      if(!budget)break
      const pod=resources.find(i=>i.resource.kind==='Pod'&&i.resource.name===name)?.resource
      if(!pod){lines.push(name+' unavailable in discovery.');continue}
      const matches=d=>d.chain[0].uid===pod.uid&&d.chain.some(r=>r.kind==='Deployment'&&r.uid===w.uid)&&!d.terminating
      progress('Inspecting '+name)
      budget--
      let data
      try{data=await api.inspect(pod)}
      catch{lines.push(name+' inspection failed.');continue}
      if(!valid())return
      if(!matches(data)){lines.push('Ownership or pod state changed. Skipped '+name+'.');continue}
      inspected++
      const failed=data.containers.slice(0,4).find(c=>c.group==='containers'&&c.restarts>0&&(c.previous||c.state==='CrashLoopBackOff'))
      if(failed&&budget){
        progress('Checking previous logs for '+name+' / '+failed.name)
        budget--
        try{
          const next=await api.inspect(pod,failed.name)
          if(matches(next))data=next
          else lines.push('Identity changed during log check. Showing earlier inspection.')
        }catch{lines.push('Previous logs unavailable.')}
      }
      lines.push(describe(data))
    }
    if(inspected<w.pods.length)lines.push('Inspected '+inspected+' of '+w.pods.length+' pods.')
  }
  lines.push('\nSeparate observations. Root cause remains unconfirmed.')
  return lines.join('\n')
}
