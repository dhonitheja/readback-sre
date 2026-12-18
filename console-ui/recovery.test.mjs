import {test} from 'node:test'
import assert from 'node:assert/strict'
import {advance,plan,postmortem} from './recovery.mjs'

function capture(t){
 return {chain:[{kind:'Pod',uid:'p2',namespace:'demo',name:'new'},
   {kind:'Deployment',uid:'d',namespace:'demo',name:'api'}],
   ready:'True',terminating:false,replicas:{state:'matched',generation:2,desired:1,updated:1,available:1},
   containers:[{name:'web',group:'containers',state:'running',restarts:0}],
   capture:{started_unix:t,finished_unix:t+0.1},timeline:[],events:'available',
   results:[{evidence_input_sha256:'proof'+t}]}
}
const base=capture(0)
base.chain[0].uid='p1'
base.ready='False'
Object.assign(base.containers[0],{previous_exit:1,previous:'Error',startup:{explicit_exit:1}})
const pair=[capture(1),capture(6)]
test('replacement pod, same controller and stable observations',()=>{
 const result=advance(base,pair,capture(11))
 assert.equal(result.passed,true)
 assert.equal(advance(base,pair,capture(10)).passed,false)
 assert.equal(advance(base,[capture(1)],capture(11)).passed,false)
 assert.match(plan(base)[0],/exits with code 1/)
 const report=postmortem(base,capture(11),result,'reviewed',['model summary'])
 for(const s of ['proof0','proof6','proof11','model summary','UID p1','UID p2'])assert.ok(report.includes(s))
})
for(const [label,change] of Object.entries({
 'wrong deployment':d=>d.chain[1].uid='other',
 'wrong namespace':d=>d.chain[1].namespace='other',
 'no controller':d=>d.chain.pop(),
 'replacement during sampling':d=>d.chain[0].uid='new',
 'restart':d=>d.containers[0].restarts++,
 'missing count':d=>d.containers[0].restarts=null,
 'new rollout':d=>d.replicas.generation++,
 'rollout incomplete':d=>d.replicas.updated=0,
 'not ready':d=>d.ready='False',
 'terminating':d=>d.terminating=true,
 'unknown state':d=>d.containers[0].state='unknown',
 'stale':d=>d.capture.started_unix=1,
 'gap':d=>d.capture.started_unix=44
}))test(label+' prevents recovery',()=>{
 const d=capture(11)
 change(d)
 const r=advance(base,pair,d)
 assert.equal(r.passed,false)
 assert.ok(r.series.length<2)
})
