export const labels={
  health:'Check deployment health',incidents:'Show open incidents',metrics7:'Show seven-day recovery metrics',
  metrics30:'Show thirty-day recovery metrics',inspect:'Inspect pod',logs:'Check previous logs',
  audit:'Refresh audit history',overview:'Open overview',report:'Open incident report',
  claim:'Open claim verifier',connection:'Open connection',investigation:'Open investigation',
  verify:'Verify selected claim',check:'Verify current report',sample:'Sample selected pod',
  stop:'Stop sampling',resources:'Load resources',review:'Review incident',latest:'Summarize latest incident',
  preview:'Preview AI report',timeline:'Show evidence timeline',history:'Show saved investigations'
}

export function parse(text){
  const q=text.toLowerCase().trim().replace(/[.?!]+$/,'').replace(/\s+/g,' ')
    .replace(/^(?:hey )?readback[,]? /,'').replace(/^please /,'')
  const rules=[
    ['health',/^(?:(?:show|check|summarize) (?:me )?(?:the )?)?(?:(?:deployment|cluster|system|workload) )?(?:health|status)$|^(?:what(?:'s| is) (?:failing|down)|how (?:is|are) (?:my |the )?(?:cluster|deployments)|are (?:all )?deployments healthy)$/],
    ['incidents',/^(?:(?:show|list|check) (?:me )?(?:all )?)?(?:open |active )?incidents$|^what incidents are open$/],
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
