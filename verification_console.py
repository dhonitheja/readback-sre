"""Standalone browser console served by the existing verification API."""
import os
import sqlite3
import json
from pathlib import Path
from collections import Counter
from verification_audit import check

def history():
    path=os.environ.get("READBACK_AUDIT_PATH")
    if not path:
        return {"state":"disabled","records":[]}
    p=Path(path)
    if not p.is_absolute():
        raise ValueError("Invalid audit path")
    if not p.is_file():
        return {"state":"empty","records":[]}
    db=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=5)
    try:
        db.execute("BEGIN")
        count,head=check(db)
        rows=[]
        counts=Counter()
        elapsed=0
        for raw, in db.execute("SELECT record FROM audit"):
            record=json.loads(raw)
            counts.update(r["verdict"] for r in record["results"])
            elapsed+=record["elapsed_seconds"]
        for raw,h in db.execute("SELECT record,hash FROM audit ORDER BY seq DESC LIMIT 100"):
            rows.append({**json.loads(raw),"sha256":h})
        return {"state":"valid","count":count,"head_sha256":head,"verdicts":dict(counts),"mean_seconds":elapsed/count if count else None,"records":rows}
    finally:
        db.close()

HTML="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Readback SRE | Verification console</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101722;color:#e5edf6;font:15px system-ui}main{max-width:1100px;margin:auto;padding:32px}h1{font-size:32px;margin-bottom:4px}h2{font-size:19px}p{color:#aabbd0}section{background:#192433;border:1px solid #304158;border-radius:12px;padding:20px;margin:18px 0}input,select,textarea,button{font:inherit;color:inherit;background:#101722;border:1px solid #526780;border-radius:6px;padding:10px}input,textarea,select{width:100%;margin:8px 0}textarea{min-height:210px;font-family:monospace}button{background:#245d83;cursor:pointer;margin:5px 8px 5px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101722;padding:15px;border-radius:6px}label{display:block}small{color:#aabbd0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}@media(max-width:750px){.grid{grid-template-columns:1fr}}
.VERIFIED{color:#70e5a4}.CONTRADICTED{color:#ff9292}.INSUFFICIENT_TELEMETRY,.UNSUPPORTED{color:#ffd080}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:10px;border-bottom:1px solid #304158;overflow-wrap:anywhere}.scroll{overflow:auto}.card{padding:12px;border:1px solid currentColor;border-radius:8px;margin:8px 0}
</style><main><h1>Readback SRE</h1><p>AI agents investigate. Readback verifies.</p>
<section><label for="token">Local API bearer token</label><input id="token" type="password" autocomplete="off"><small>Kept in this page only. Never stored in browser storage.</small><button id="refresh">Refresh audit history</button><p id="status" role="status">Not connected</p></section>
<div class="grid"><section><h2>Verify a claim</h2><label for="source">Evidence source</label><select id="source"><option value="named">Kubernetes resource</option><option value="metric">Prometheus sample</option><option value="logs">Kubernetes logs</option></select><label for="claim">Typed claim JSON</label><textarea id="claim" spellcheck="false"></textarea><button id="verify">Verify</button><div id="verdicts" aria-live="polite"></div><pre id="result" aria-live="polite">No request yet.</pre></section>
<section><h2>Audit overview</h2><pre id="summary">Refresh to load verified journal.</pre><p>Integrity checks detect ordinary edits, not full-chain rewrites or truncation. Configuration is not a connectivity test.</p><h2>MCP integration</h2><pre>verify_pod
verify_controller
verify_metric_sample
verify_log_claim</pre></section></div>
<section><h2>Recent audit records</h2><label for="filter">Filter latest 100 records by ID, source or verdict</label><input id="filter"><div class="scroll"><table><thead><tr><th>Time</th><th>Source</th><th>Verdicts</th><th>Latency</th><th>Record ID</th></tr></thead><tbody id="records"></tbody></table></div></section></main><script>
"use strict";
const $=id=>document.getElementById(id);
const examples={named:{source:"kubernetes",resource:{namespace:"readback-test",kind:"Pod",name:"demo-api"},predicate:"phase",expected:"Running"},metric:{namespace:"readback-test",pod:"demo-api",container:"nginx",metric:"kube_pod_container_status_restarts_total",timestamp:0,unit:"count",expected:0},logs:{namespace:"readback-test",pod:"demo-api",uid:"replace-with-actual-uid",container:"nginx",indicator:"error",since_seconds:300}};
let records=[];
function template(){$("claim").value=JSON.stringify(examples[$("source").value],null,2)}
function render(){
 const q=$("filter").value.toLowerCase(), table=$("records");table.replaceChildren();
 for(const r of records.filter(r=>JSON.stringify(r).toLowerCase().includes(q))){
 const row=table.insertRow();
 for(const value of [new Date(r.timestamp*1000).toLocaleString(),r.source,r.results.map(x=>x.verdict).join(", "),Number(r.elapsed_seconds*1000).toFixed(1)+" ms",r.id]){
 const cell=row.insertCell();cell.textContent=value;
 }
 }
}
function showVerdicts(result){
 const box=$("verdicts");box.replaceChildren();
 for(const r of result.results){const card=document.createElement("div");card.className="card "+r.verdict;card.textContent=r.verdict;box.append(card);}
}
async function request(path,body){const token=$("token").value;if(!token)throw Error("Enter API token");const opts={headers:{Authorization:"Bearer "+token},cache:"no-store"};if(body){opts.method="POST";opts.headers["Content-Type"]="application/json";opts.body=JSON.stringify(body)}const res=await fetch(path,opts);if(!res.ok)throw Error("HTTP "+res.status);return res.json()}
async function refresh(){try{const data=await request("/v1/audit/history");records=data.records;const {records:_,...summary}=data;$("summary").textContent=JSON.stringify(summary,null,2);$("status").textContent="Connected";render()}catch(e){records=[];render();$("summary").textContent="Unavailable";$("status").textContent=e.message}}
$("source").addEventListener("change",template);$("filter").addEventListener("input",render);$("refresh").addEventListener("click",refresh);
$("verify").addEventListener("click",async()=>{const button=$("verify");button.disabled=true;try{$("verdicts").replaceChildren();$("result").textContent="Verifying…";const result=await request("/v1/verify/live/"+$("source").value,{claims:[JSON.parse($("claim").value)]});showVerdicts(result);$("result").textContent=JSON.stringify(result,null,2);await refresh()}catch(e){$("result").textContent=e.message}finally{button.disabled=false}});template();
</script></html>"""
