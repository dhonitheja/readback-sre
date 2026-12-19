import test from 'node:test'
import assert from 'node:assert/strict'
import {investigate,related} from './triage.mjs'
import {parse} from './commands.mjs'

function fixture(){
  const w={uid:'d',name:'failure-demo',state:'Failing',available:0,desired:1,reason:'web · Error',pods:['pod']}
  const v={enabled:true,status:'Live',active:1,workloads:[w],incidents:[{...w,opened:3,id:3}]}
  const calls=[]
  const resource={kind:'Pod',name:'pod',uid:'p'}
  const api={monitorView:()=>v,navigate:()=>{},discover:()=>({resources:[{resource}]}),
    incidentStats:()=>({uid:'d',guidance:'Review exits.'}),inspect:(pod,name)=>{
      calls.push([pod.uid,name])
      return {chain:[resource,{kind:'Deployment',uid:'d'}],containers:[{name:'web',group:'containers',state:'Error',restarts:3,previous:'Error'}],timeline:[],events:'available'}
    }}
  return {v,calls,api,run:(valid=()=>true,step={action:'triage'})=>investigate(step,api,valid,()=>{})}
}
test('one request investigates with exact target and no edits',async()=>{
  const {calls,run}=fixture()
  assert.deepEqual(parse('Find out what is failing and explain why'),{action:'triage'})
  assert.deepEqual(parse('find similar incidents to incident one'),{action:'similar',id:1})
  assert.match(await run(undefined,parse('Diagnose failure demo')),/Review exits/)
  assert.deepEqual(calls,[['p',undefined],['p','web']])
  assert.match(await run(undefined,parse('Diagnose failure')),/No unique/)
  assert.equal(calls.length,2)
})
test('stop during inspection cancels remaining log checks',async()=>{
  const {run,calls}=fixture()
  await run(()=>calls.length===0)
  assert.equal(calls.length,1)
})
test('no stale reads, no log check for changed ownership',async()=>{
  const {v,api,calls,run}=fixture()
  v.status='Unavailable'
  await assert.rejects(run(),/unavailable/)
  v.status='Live'
  const inspect=api.inspect
  api.inspect=p=>({...inspect(p),chain:[p]})
  assert.match(await run(),/Ownership/)
  assert.equal(calls.length,1)
  api.inspect=()=>{throw Error('private')}
  assert.match(await run(),/inspection failed/)
})
test('history excludes future and unrelated triggers',()=>{
  const {v}=fixture()
  v.incidents.push({id:1,name:'demo',opened:1,reason:'app · Error'},
    {id:2,name:'api',opened:2,reason:'web · OOMKilled'},{id:4,name:'later',opened:4,reason:'web · Error'})
  const reply=related(v,v.incidents[0])
  assert.match(reply,/#1 demo/)
  assert.doesNotMatch(reply,/#2|#3|#4/)
})
test('caps inspection reads across deployments',async()=>{
  const {v,calls,run}=fixture()
  v.workloads=Array.from({length:5},()=>({...v.workloads[0],pods:['pod','pod','pod']}))
  assert.match(await run(),/first 3/)
  assert.equal(calls.length,6)
})

import {incidentHistory} from './triage.mjs'
test('history questions include disfluent speech without changing open or investigation commands',()=>{
  for(const q of ['Check whether UH investigation failures has occurred.',
    'Have any failures occurred?', 'Show me the incident history', 'Did anything fail?',
    'Were there any recent incidents?', 'Check if there have been any failures'])
    assert.equal(parse(q)?.action,'past',q)
  assert.equal(parse('show open incidents').action,'incidents')
  assert.equal(parse('investigate failures').action,'triage')
  assert.equal(parse('do not check whether failures occurred'),null)
  assert.equal(parse('check if failures occurred and delete pods'),null)
})
test('healthy now and recovered earlier are separate observations',()=>{
  const {v}=fixture()
  v.active=0
  v.workloads[0].state='Healthy'
  v.incidents[0].recovered=379
  const reply=incidentHistory(v,s=>s+'s')
  assert.match(reply,/1 of 1 deployments healthy. 0 open incidents/)
  assert.match(reply,/failure-demo .*recovered in 376s/)
  v.incidents=[]
  assert.match(incidentHistory(v),/Monitoring gaps/)
  v.status='Stale'
  assert.match(incidentHistory(v),/could not be confirmed/)
})

test('replacement deployment requires another confirmation',async()=>{
  const {run,calls}=fixture()
  assert.match(await run(undefined,{action:'triage',target:'failure-demo',uid:'old'}),/changed/)
  assert.equal(calls.length,0)
})
