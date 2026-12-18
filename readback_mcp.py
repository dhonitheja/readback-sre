"""Local MCP adapter. No Kubernetes credentials or arbitrary URLs required."""
import os
import json
import http.client
from resource_identity import validate_named

def verify_claim(claim):
    validate_named(claim)
    return _request(claim,"/v1/verify/live/named")

def _request(claim,path):
    return _post({"claims":[claim]}, path)

def _post(payload, path):
    token=os.environ.get("READBACK_API_TOKEN")
    if not token:
        raise RuntimeError("Verification API token not configured")
    report_request = path == "/v1/verify/live/report"
    limit = 500000 if report_request else 65536
    conn=http.client.HTTPConnection("127.0.0.1",8767,timeout=135 if report_request else 65)
    try:
        conn.request("POST",path,
                     body=json.dumps(payload,allow_nan=False),
                     headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        response=conn.getresponse()
        raw=response.read(limit+1)
        if response.status!=200 or len(raw)>limit:
            raise RuntimeError("Verification API unavailable or rejected claim")
        return json.loads(raw)
    except (OSError,http.client.HTTPException,ValueError):
        raise RuntimeError("Verification API unavailable") from None
    finally:
        conn.close()

def verify_pod(namespace: str, name: str, predicate: str, expected: str | int, uid: str | None = None) -> dict:
    """Verify current pod phase or regular-container restart count. Supply UID to bind the instance."""
    resource={"namespace":namespace,"kind":"Pod","name":name}
    if uid is not None:
        resource["uid"]=uid
    return verify_claim({"source":"kubernetes","resource":resource,"predicate":predicate,"expected":expected})

def verify_controller(namespace: str, child_kind: str, child_name: str, parent_kind: str, parent_name: str, child_uid: str | None = None, parent_uid: str | None = None) -> dict:
    """Verify direct Pod-to-ReplicaSet or ReplicaSet-to-Deployment controller ownership."""
    child={"namespace":namespace,"kind":child_kind,"name":child_name}
    parent={"namespace":namespace,"kind":parent_kind,"name":parent_name}
    if child_uid is not None:
        child["uid"]=child_uid
    if parent_uid is not None:
        parent["uid"]=parent_uid
    return verify_claim({"source":"ownership","resource":child,"predicate":"controller_parent","expected":parent})

def verify_metric_sample(namespace: str, pod: str, container: str, metric: str, timestamp: float, unit: str, expected: float) -> dict:
    """Verify an exact historical Prometheus sample, not a threshold or inferred rate."""
    return _request({"namespace":namespace,"pod":pod,"container":container,"metric":metric,"timestamp":timestamp,"unit":unit,"expected":expected},"/v1/verify/live/metric")

def verify_log_claim(namespace: str, pod: str, uid: str, container: str, indicator: str, since_seconds: int) -> dict:
    """Verify lexical indicator presence in bounded current-container logs; absence is inconclusive."""
    return _request({"namespace":namespace,"pod":pod,"uid":uid,"container":container,"indicator":indicator,"since_seconds":since_seconds},"/v1/verify/live/logs")

def verify_incident_report(namespace: str, name: str, uid: str, report: str, alias: str = "", resources: list[dict[str, str]] | None = None) -> dict:
    """Verify pod state, ownership, samples and logs. Supply extra identities with namespace, kind, name and uid."""
    payload = {"resource": {"kind": "Pod", "namespace": namespace, "name": name, "uid": uid},
               "report": report, "alias": alias}
    if resources is not None:
        payload["resources"] = resources
    result = _post(payload, "/v1/verify/live/report")
    # Do not relay arbitrary report instructions in the tool response.
    for row in result["results"]:
        row.pop("text", None)
    return result


def main():
    from mcp.server.fastmcp import FastMCP
    server=FastMCP("Readback SRE")
    server.tool()(verify_incident_report)
    server.tool()(verify_pod)
    server.tool()(verify_controller)
    server.tool()(verify_metric_sample)
    server.tool()(verify_log_claim)
    server.run(transport="stdio")

if __name__=="__main__":
    main()
