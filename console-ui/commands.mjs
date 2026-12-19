export const labels={
  past:'Check deployment health and incident history',
  triage:'Investigate failures and check previous log indicators',similar:'Find similar incidents',
  health:'Check deployment health',incidents:'Show open incidents',metrics7:'Show seven-day recovery metrics',
  metrics30:'Show thirty-day recovery metrics',inspect:'Inspect pod',logs:'Check previous logs',
  audit:'Refresh audit history',overview:'Open overview',report:'Open incident report',
  claim:'Open claim verifier',connection:'Open connection',investigation:'Open investigation',
  verify:'Verify selected claim',check:'Verify current report',sample:'Sample selected pod',
  stop:'Stop sampling',resources:'Load resources',review:'Review incident',latest:'Summarize latest incident',
  preview:'Preview AI report',timeline:'Show evidence timeline',history:'Show saved investigations'
}

function normalize(text){
  return text.toLowerCase().replace(/[’]/g,"'").replace(/[,.?!;:]+(?=\s|$)/g,' ')
    .split(/\s+/).filter(w=>w&&!/^(?:uh+|um+|erm+|uhm+)$/.test(w)).join(' ')
    .replace(/^(?:(?:hey |hi )?read ?back |please |(?:can|could|would) you |try (?:to )?|okay |ok |(?:feeling |i feel )?like (?=show |list |check )|(?:so |well )(?=show |list |check ))+/,'')
    .replace(/ please$/,'').trim()
}

export function resolveLocal(text,choices=[]){
  const q=normalize(text)
  if(choices.length){
    if(/^(?:cancel|nevermind|never mind|neither)$/.test(q))return {cancel:true}
    const index=['one','two','three','four'].findIndex((word,i)=>
      [word,String(i+1),'option '+word,'option '+(i+1),['first','second','third','fourth'][i]].includes(q))
    if(choices[index])return {step:choices[index].step}
    const matches=choices.filter(c=>c.step.action===q)
    if(matches.length===1)return {step:matches[0].step}
  }
  const parts=q.split(/ or /)
  if(parts.length===1)return {step:parse(q)}
  if(parts.length>4)return {}
  const options=parts.map(part=>{
    const step=part==='review'?{action:'review'}:parse(part)
    if(!step)return null
    const label=step.action==='review'?(step.id?'Review incident '+step.id:'Review latest incident'):
      step.text||[labels[step.action],step.target].filter(Boolean).join(' ')
    return {step,label}
  })
  return options.every(Boolean)?{choices:options}:{}
}

export function parse(text){
  const q=normalize(text)
  if(/ (?:or|and then) /.test(q))return null
  if(/^(?:review|open) (?:the )?(?:latest|last) incident$/.test(q))return {action:'review'}
  // Separate past events from open incidents and active investigation requests.
  const question=q.replace(/^(?:check|see|tell me|find out) (?:if |whether )?/,'')
  const past=question.replace(/^(?:have |has |did |were there |have there been |has there been |there (?:were|have been|has been) )/,'')
    .replace(/^(?:any |an |a )?(?:recent )?(?:investigation |deployment |pod )?/,'')
  if(/^(?:failures?|incidents?)(?: (?:has |have )?(?:occurred|occur|happened|happen|been recorded))?(?: recently)?$/.test(past)
    &&(question!==past||/occur|happen|recorded|recently/.test(past)))
    return {action:'past'}
  if(/^(?:(?:show|list|open)(?: me)? (?:the )?)?(?:incident history|(?:past|recent|previous) (?:failures|incidents))$/.test(q)
    ||/^(?:has|did) anything (?:fail|failed)(?: recently)?$/.test(question))return {action:'past'}
  const similar=q.match(/^(?:find|show|search for|look for) (?:me )?(?:similar incidents|incidents similar to (?:the )?latest incident)(?: (?:to |for )?incident #?([1-9][0-9]{0,14}|one|two|three|four|five))?$/)
  if(similar)return similar[1]?{action:'similar',id:Number(similar[1])||["","one","two","three","four","five"].indexOf(similar[1])}:{action:'similar'}
  const rules=[
    ['triage',/^(?:run (?:a |an )?(?:full |automatic )?(?:investigation|triage)|triage|(?:find|investigate|diagnose|troubleshoot|look into|find out) (?:all |the )?(?:open incidents|failures|issues|failing deployments|what(?:'s| is) (?:failing|wrong|down)|why (?:the )?(?:pods|deployments) are failing)(?: and (?:explain why|summarize|check (?:the )?logs|find similar incidents))?)$/],
    ['health',/^(?:(?:show|check|summarize) (?:me )?(?:the )?)?(?:(?:deployment|cluster|system|workload) )?(?:health|status)$|^(?:what(?:'s| is) (?:failing|down)|how (?:is|are) (?:my |the )?(?:cluster|deployments)|are (?:all )?deployments healthy)$/],
    ['incidents',/^(?:(?:show|list|check|give|tell) (?:me )?|(?:what|which) are |are there |do we have )?(?:all (?:of )?)?(?:the |my |our |any )?(?:currently )?(?:open |active |unresolved )?incidents(?: right now)?$|^(?:what|which) incidents are (?:currently )?(?:open|active)(?: right now)?$/],
    ['latest',/^(?:summarize |explain |read |show )?(?:the )?(?:latest|last) incident$/],
    ['metrics30',/^(?:(?:show|give me) )?(?:30|thirty)[ -]day (?:metrics|analytics|mttr|recovery metrics)$/],
    ['metrics7',/^(?:show )?(?:(?:7|seven)[ -]day )?(?:metrics|analytics|mttr|recovery metrics|mean recovery time)$/],
    ['resources',/^(?:load|refresh|reload) resources$/],
    ['logs',/^(?:check |read |show )?(?:the )?previous (?:container )?logs$/],
    ['check',/^(?:check|verify) (?:my |the |current )?(?:incident )?report$/],
    ['verify',/^(?:verify|check) (?:my |the |selected )?claim$/],
    ['sample',/^(?:start sampling|sample(?: the)?(?: pod)?(?: 12 times)?)$/],
    ['stop',/^stop sampling$/],['preview',/^preview (?:ai |a i )?report$/],
    ['audit',/^(?:open |show |refresh |go to )?(?:the )?audit(?: history)?$/],
    ['history',/^(?:show |open )?saved investigations$/],
    ['timeline',/^(?:show |open )?(?:evidence )?timeline$/]
  ]
  for(const [action,pattern] of rules)if(pattern.test(q))return {action}
  const diagnose=q.match(/^(?:diagnose|troubleshoot|investigate deployment) (?:the deployment )?([a-z0-9][a-z0-9. -]{0,252})$/)
  if(diagnose&&!/ (?:and|then|or) /.test(q))return {action:'triage',target:diagnose[1].replaceAll(' ','-')}
  const statement=q.match(/^(?:verify|check) (?:that )?(?:the |this )?pod (is (?:not )?(?:ready|running|pending|failed|succeeded)|has (?:[0-9]+|zero|one|two|three|four|five) restarts?)$/)
  if(statement){
    const words=['zero','one','two','three','four','five']
    const claim=statement[1].replace(/zero|one|two|three|four|five/g,w=>String(words.indexOf(w)))
    return {action:'statement',text:'The pod '+claim+'.'}
  }
  const nav=q.replace(/^(?:go to|show|open|take me to) (?:the )?/,'')
  const pages=new Map([['overview','overview'],['dashboard','overview'],['investigation','investigation'],
    ['connection','connection'],['connection settings','connection'],['claim verifier','claim'],['incident report','report']])
  if(pages.has(nav))return {action:pages.get(nav)}
  const number=q.match(/^(?:open|review|show) incident (?:number )?#?(\d{1,15}|one|two|three|four|five)$/)
  if(number)return {action:'review',id:Number(number[1])||['','one','two','three','four','five'].indexOf(number[1])}
  if(/^(inspect|investigate)( (the )?(selected |current )?pod)?$/.test(q))return {action:'inspect'}
  const match=q.match(/^(?:inspect|investigate) (?:the )?(?:(?:pod|deployment) )?([a-z0-9][a-z0-9. -]{0,252})$/)
  if(match)return {action:'inspect',target:match[1].replaceAll(' ','-')}
  return null
}

export function pickPod(rows,target){
  const pods=rows.filter(i=>i.resource.kind==='Pod')
  const exact=pods.filter(i=>i.resource.name===target)
  const matches=exact.length?exact:pods.filter(i=>i.resource.name.startsWith(target+'-'))
  if(matches.length!==1)throw Error(matches.length?'Several pods match. Select one in Investigation and say “inspect pod”.':'No matching pod. Load resources and check the name.')
  return matches[0]
}

// Resolve spoken names locally. Even a single suggestion requires explicit selection.
export function deploymentRequest(text){
  const q=normalize(text)
  const m=q.match(/^(?:check|inspect|investigate|diagnose|show)(?: the)? (?:deployment (.+)|(.+?) deployment)$/)
  const name=m?.[1]||m?.[2]
  if(!name||!/^[a-z0-9][a-z0-9. -]{0,252}$/.test(name)||/\b(?:not|and|or|then|delete|restart|scale)\b/.test(name))return null
  return name
}

function distance(a,b){
  let row=Array.from({length:b.length+1},(_,i)=>i)
  for(const ch of a){
    const next=[row[0]+1]
    for(let j=0;j<b.length;j++)
      next.push(Math.min(row[j+1]+1,next[j]+1,row[j]+Number(ch!==b[j])))
    row=next
  }
  return row[b.length]
}

export function deploymentChoices(name,workloads){
  const compact=s=>s.replace(/[. -]/g,'')
  const key=compact(name)
  const limit=key.length>=9?2:key.length>=5?1:0
  return workloads.filter(w=>w.uid&&Math.abs(compact(w.name).length-key.length)<=limit)
    .map(w=>({w,score:distance(key,compact(w.name))}))
    .filter(x=>x.score<=limit)
    .sort((a,b)=>a.score-b.score||a.w.name.localeCompare(b.w.name))
    .slice(0,4).map(({w})=>({label:'Check '+w.name,step:{action:'triage',target:w.name,uid:w.uid}}))
}
