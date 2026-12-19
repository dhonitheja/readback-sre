import {investigate,incidentHistory} from './triage.mjs'
import React,{useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {duration} from './IncidentReview'
import {resolveLocal,labels,pickPod} from './commands.mjs'

const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition
function say(text){
  try{
    const utterance=new SpeechSynthesisUtterance(text.slice(0,600))
    utterance.lang='en-US'
    window.speechSynthesis.speak(utterance)
  }catch{ /* The written reply remains visible. */ }
}
const examples=['Have any failures occurred?','Investigate failures','Find similar incidents','What is failing?','Show open incidents','Summarize latest incident','Inspect pod','Previous logs','Show metrics','Verify report','Refresh audit']
const navEvent=(detail)=>window.dispatchEvent(new CustomEvent('readback-view',{detail}))
async function perform(step,valid,progress){
  const {action}=step
  if(action==='past'){
    const view=await window.monitorView()
    if(valid()&&view.enabled&&view.status==='Live')navEvent({filter:'All',history:true})
    return incidentHistory(view,duration)
  }
  if(action==='triage'||action==='similar'){
    return investigate(step,{monitorView:window.monitorView,incidentStats:window.incidentStats,
      navigate:navEvent,discover:window.agentDiscover,inspect:window.agentInspect},valid,progress)
  }
  if(action==='metrics7'||action==='metrics30'){
    const days=action==='metrics7'?7:30
    const d=await window.incidentStats('days='+days)
    if(valid())navEvent({days})
    return 'Over '+days+' UTC days, '+d.opened+(d.opened===1?' incident':' incidents')+' opened and '+d.recovered+' recovered. '+(d.mttr==null?'No confirmed recoveries to average.':'Mean recovery time was '+duration(d.mttr)+'.')
  }
  if(action==='review'||action==='latest'){
    let id=step.id
    if(!id){
      const v=await window.monitorView()
      if(!v.enabled)throw Error('Start the console with -Monitor.')
      if(!v.incidents.length)return 'No saved incidents in this monitor view.'
      if(v.active>50)return 'More than 50 open incidents. Specify an incident number to review.'
      id=Math.max(...v.incidents.map(e=>e.id))
    }
    const info=await window.incidentStats('id='+id)
    if(valid()&&action==='review')navEvent({id})
    return 'Incident '+info.id+', '+info.name+'. '+info.severity+' at detection. '+info.reason+'. '+(info.recovered==null?'Still open.':'Recovered in '+duration(info.recovered-info.opened)+'. ')+info.guidance
  }
  if(action==='health'||action==='incidents'){
    const v=await window.monitorView()
    if(!v.enabled)throw Error('Start with -Monitor to see deployment health.')
    if(v.status!=='Live')throw Error('No current reading. Monitor status is '+v.status+'.')
    if(valid())navEvent({filter:action==='incidents'?'Open':'All'})
    if(action==='incidents'){
      const cases=v.incidents.filter(e=>e.recovered==null)
      return v.active+(v.active===1?' open incident. ':' open incidents. ')+cases.slice(0,5).map(e=>'Incident '+e.id+', '+e.name+', '+e.reason+'.').join(' ')
    }
    const issues=v.workloads.filter(w=>w.state!=='Healthy')
    return (v.workloads.length?v.workloads.length-issues.length+' of '+v.workloads.length+(v.workloads.length===1?' deployment':' deployments')+' healthy. ':'No deployments returned. ')+
      v.active+(v.active===1?' open incident. ':' open incidents. ')+issues.slice(0,5).map(w=>w.name+' is '+w.state+(w.state===w.reason?'':', '+w.reason)+'.').join(' ')
  }
  return window.operatorAction(step,pickPod)
}

function Wave(){
  return <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeLinecap="round" strokeWidth="2.3"><path d="M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4"/></svg>
}
function Assistant(){
  const [status,progress]=useState('')
  function stopInvestigation(){
    generation.current++
    working.current=false
    wait(false);progress('')
    append('Stopped. A read already in progress may finish.')
  }
  const [choices,offer]=useState([])
  const [open,show]=useState(false),[input,edit]=useState(''),[chat,messages]=useState([])
  const [reading,read]=useState(false),[listening,listen]=useState(false),[busy,wait]=useState(false)
  const [provider,choose]=useState('local'),[preview,review]=useState(null),[plan,propose]=useState(null)
  const visible=useRef(false)
  visible.current=open
  const generation=useRef(0),mic=useRef(null),field=useRef(),log=useRef(),speaker=useRef(false),working=useRef(false)
  function silence(){window.speechSynthesis?.cancel()}
  function halt(){
    const current=mic.current
    mic.current=null
    current?.abort()
    listen(false)
    silence()
  }
  function clear(){
    generation.current++
    working.current=false
    speaker.current=false
    halt();progress('');offer([]);messages([]);edit('');review(null);propose(null);wait(false);choose('local');read(false)
  }
  useEffect(()=>{
    window.resetAssistant=clear
    const onHide=()=>{if(document.hidden)halt()}
    const key=e=>{
      if(e.key==='Escape'&&!document.querySelector('dialog[open]')){halt();show(false)}
    }
    document.addEventListener('visibilitychange',onHide)
    document.addEventListener('keydown',key)
    return ()=>{document.removeEventListener('keydown',key);document.removeEventListener('visibilitychange',onHide)}
  },[])
  useEffect(()=>{if(open)field.current?.focus({preventScroll:true})},[open])
  useEffect(()=>{if(log.current){
    const box=log.current
    box.scrollTop=box.scrollHeight
    const last=box.lastElementChild
    if(last?.classList.contains('answered')&&last.offsetHeight>box.clientHeight)
      box.scrollTop+=last.getBoundingClientRect().top-box.getBoundingClientRect().top-8
  }},[chat,preview,plan,open,choices,status])
  function append(text,user=false){
    messages(old=>[...old.slice(-15),{text,user}])
    if(!user&&visible.current&&speaker.current&&window.speechSynthesis&&!document.hidden){
      silence()
      say(text)
    }
  }
  async function run(fn){
    if(working.current)return
    const version=generation.current
    const valid=()=>generation.current===version
    working.current=true
    wait(true)
    try{await fn(valid)}catch(e){if(valid())append(e.message||'Action unavailable.')}
    finally{if(valid()){working.current=false;progress('');wait(false)}}
  }
  function execute(steps){
    offer([]);propose(null)
    run(async valid=>{
      const replies=[]
      for(const step of steps){
        if(!valid())return
        const result=await perform(step,valid,text=>{if(valid())progress(text)})
        replies.push(result)
      }
      if(valid())append(replies.join('\n'))
    })
  }
  function submit(raw,local=false){
    if(mic.current||working.current)return
    const question=raw.trim()
    if(!question)return
    if(question.length>500||/bearer\s|sk-[a-z0-9-]{8}|[a-z0-9_-]{40,}/i.test(question)){
      edit('');append('Use a short command without keys or long identifiers.');return
    }
    review(null);propose(null);edit('');append(question,true)
    if(provider==='local'||local){
      const result=resolveLocal(question,choices)
      offer([])
      if(result.cancel)append('Cancelled. Nothing ran.')
      else if(result.choices){
        offer(result.choices)
        append('Which action? Tap a choice or say its number. '+result.choices.map((c,i)=>(i+1)+'. '+c.label).join('. '))
      }
      else if(result.step)execute([result.step])
      else append('I did not run that. Try “Inspect failure demo”, “Review incident one” or pick an AI planner for a longer request.')
    }else run(async valid=>{
      const data=await window.assistantRequest('preview',{question,provider})
      if(valid())review(data)
    })
  }
  function approve(){
    if(!preview)return
    const preview_id=preview.preview_id
    review(null)
    run(async valid=>{
      const {steps}=await window.assistantRequest('plan',{preview_id,approve:true})
      if(!valid())return
      if(!steps.length)return append('No supported actions proposed. Nothing ran.')
      propose(steps)
    })
  }
  function record(){
    if(mic.current){halt();return}
    if(!Recognition||working.current)return
    silence()
    let r
    try{r=new Recognition()}catch{append('Voice input unavailable. Type a command.');return}
    mic.current=r
    r.lang='en-US';r.continuous=false;r.interimResults=false;r.maxAlternatives=1
    const ready=()=>mic.current===r
    r.onresult=e=>{
      if(!ready()||document.hidden)return
      const command=Array.from(e.results,result=>result[0].transcript).join(" ")
      mic.current=null;listen(false);r.stop()
      submit(command)
    }
    r.onerror=()=>{if(ready()){mic.current=null;listen(false);append('Voice input unavailable. Check browser permissions or type a command.')}}
    r.onend=()=>{if(ready()){mic.current=null;listen(false);append('I didn’t hear a command. Tap Talk to try again.')}}
    try{listen(true);r.start()}catch{r.onerror()}
  }
  return <div className="assistantShell">
    {!open?<button className="askLaunch" onClick={()=>show(true)}><Wave/>Ask Readback</button>:
    <section className="askPanel" aria-label="Readback assistant">
      <div className="askHeader"><Wave/><b>Readback assistant</b>
        <button onClick={clear}>Clear</button>
        <button aria-label="Minimize assistant" onClick={()=>{halt();show(false)}}>−</button></div>
      <div className="askLog" role="log" ref={log}>
        {!chat.length&&<><h2>What should I check?</h2><p>Ask about a deployment, review an incident or run a verification.</p>
          <div className="askExamples">{examples.map(q=><button key={q} disabled={busy||listening} onClick={()=>submit(q,true)}>{q}</button>)}</div>
          <small>Shortcuts always run locally.</small></>}
        {chat.map(({text,user},i)=><div key={i} className={user?'asked':'answered'}>{text}</div>)}
        {!!choices.length&&<div className="askExamples">
          {choices.map((c,i)=><button key={i} disabled={listening||busy} onClick={()=>execute([c.step])}>{i+1}. {c.label}</button>)}
          <button disabled={listening||busy} onClick={()=>submit('cancel',true)}>Cancel</button>
        </div>}
        {busy&&(status?<div className="askChoice"><b role="status">{status}…</b><br/>
          <button onClick={stopInvestigation}>Stop investigation</button></div>:<p role="status">Working…</p>)}
        {preview&&<div className="askChoice"><b>Send to {preview.provider}?</b>
          <p>One paid request. Review the text below. The preview expires in 60 seconds.</p>
          <pre>{JSON.stringify(preview.request,null,2)}</pre>
          <button className="primary" onClick={approve}>Approve one paid request</button> <button onClick={()=>review(null)}>Cancel</button></div>}
        {plan&&<div className="askChoice"><b>Review proposed actions</b>
          <ol>{plan.map((s,i)=><li key={i}>{labels[s.action]} {s.target||''}</li>)}</ol>
          <button className="primary" onClick={()=>execute(plan)}>Run steps</button> <button onClick={()=>propose(null)}>Cancel</button></div>}
      </div>
      <div className="askControls">
        <div className="spread">
          <select aria-label="Assistant mode" value={provider} disabled={busy||listening} onChange={e=>{offer([]);choose(e.target.value);review(null);propose(null)}}>
            <option value="local">Local commands</option><option value="openai">OpenAI planner</option><option value="claude">Claude planner</option>
          </select>
          {window.speechSynthesis&&<label><input type="checkbox" checked={reading} onChange={e=>{speaker.current=e.target.checked;read(e.target.checked);silence()}}/> Speak replies</label>}
        </div>
        <form onSubmit={e=>{e.preventDefault();submit(input)}}>
          <input ref={field} aria-label="Assistant command" value={input} disabled={busy||listening} maxLength={500} autoComplete="off"
            onChange={e=>edit(e.target.value)} placeholder={listening?'Listening…':'Type a command…'}/>
          <button className="primary" disabled={busy||listening||!input.trim()}>{provider==='local'?'Run':'Preview'}</button>
        </form>
        <div className="askVoice">
          {Recognition&&<button type="button" disabled={busy||!!preview||!!plan} aria-pressed={listening} onClick={record}><Wave/>{listening?'Stop':'Talk'}</button>}
          <small>{Recognition?'Tap once per command. Browser speech services may process audio or spoken replies online.':'Voice input unavailable here. Type instead.'}</small>
        </div>
        <details><summary>Commands and privacy</summary><small>“Investigate failures” checks deployments, incident history, pods and previous log indicators locally. Try “Inspect demo API”, “Sample pod”, “Stop sampling”, “Review incident one”, “Show timeline”, “Verify the pod is ready”, “Verify claim”, “Preview AI report” or “Open connection”. Local commands run immediately. AI mode previews your latest message only. Never enter secrets. Clear removes this conversation.</small></details>
      </div>
    </section>}
  </div>
}
createRoot(document.getElementById('assistant')).render(<Assistant/>)
