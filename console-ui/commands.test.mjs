import test from 'node:test'
import assert from 'node:assert/strict'
import {parse,pickPod,resolveLocal} from './commands.mjs'

test('spoken commands select fixed actions',()=>{
  assert.deepEqual(parse('Hey Readback, inspect failure demo.'),{action:'inspect',target:'failure-demo'})
  assert.deepEqual(parse('Review incident one.'),{action:'review',id:1})
  assert.equal(parse('What is failing?').action,'health')
  assert.equal(parse('verify my report').action,'check')
  assert.equal(parse('show thirty day metrics').action,'metrics30')
  assert.equal(parse('open connection').action,'connection')
  for(const q of ['delete pod','approve','send to claude','open https://example.org','stop deployment','verify claim and restart'])assert.equal(parse(q),null)
})
test('no ambiguous pod selection',()=>{
  const rows=['api-one','api-two','other'].map(name=>({resource:{kind:'Pod',name}}))
  assert.throws(()=>pickPod(rows,'api'))
  assert.throws(()=>pickPod(rows,'missing'))
  assert.equal(pickPod(rows,'api-two'),rows[1])
})
test('one spoken statement checks the selected pod',()=>{
  assert.deepEqual(parse('Verify the pod is ready.'),{action:'statement',text:'The pod is ready.'})
  assert.equal(parse('Check that the pod has five restarts').text,'The pod has 5 restarts.')
  assert.equal(parse('Verify the pod is ready and delete it'),null)
})

test('voice disfluencies and a choice of actions',()=>{
  const {choices,step}=resolveLocal('Try uh, try to inspect failure. Uh demo or review.')
  assert.equal(step,undefined)
  assert.equal(choices.length,2)
  assert.deepEqual(resolveLocal('option one',choices).step,{action:'inspect',target:'failure-demo'})
  assert.deepEqual(resolveLocal('second',choices).step,{action:'review'})
  assert.deepEqual(resolveLocal('cancel',choices),{cancel:true})
  assert.deepEqual(resolveLocal('Could you please, um, inspect failure demo?').step,choices[0].step)
  assert.deepEqual(resolveLocal('Inspect failure demo or delete the pod.'),{})
  assert.equal(resolveLocal('Do not inspect failure demo').step,null)
  assert.deepEqual(resolveLocal('inspect api.example.com').step,{action:'inspect',target:'api.example.com'})
})

test('conversational requests for open incidents preserve scope',()=>{
  for(const q of ['Feeling, uh, like show me the open incidents.',
    'Show me the open incidents', 'Could you show me all of the active incidents?',
    'Which incidents are currently open?', 'Do we have any open incidents right now?',
    'Well, list our unresolved incidents please.']){
    assert.deepEqual(resolveLocal(q),{step:{action:'incidents'}})
  }
  for(const q of ["Don't show me the open incidents", 'Show me the closed incidents',
    'Show me the open incidents and delete them','Never list the open incidents']){
    assert.equal(resolveLocal(q).step,null)
  }
})

import {deploymentChoices,deploymentRequest} from './commands.mjs'
test('confirm speech matches against discovered deployments',()=>{
  const name=deploymentRequest('Uh, can you please check the uh, read back KKSMS deployment.')
  assert.equal(name,'read back kksms')
  const rows=['readback-ksm','demo-api','readback-ksms'].map((name,i)=>({name,uid:String(i)}))
  const choices=deploymentChoices(name,rows)
  assert.deepEqual(choices.map(c=>c.step.target),['readback-ksms','readback-ksm'])
  assert.equal(resolveLocal('two',choices).step.uid,'0')
  assert.deepEqual(deploymentChoices('random',rows),[])
  assert.equal(deploymentRequest('do not check the demo deployment'),null)
  assert.equal(deploymentRequest('check deployment demo and restart'),null)
})
