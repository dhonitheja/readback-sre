import json
import unittest
from unittest.mock import patch
from prometheus_evidence import verify_metric

@patch.dict("os.environ",{"READBACK_LIVE_NAMESPACE":"demo","READBACK_PROMETHEUS_ENABLED":"1"})
class PrometheusTests(unittest.TestCase):
    def setUp(self):
        self.claim={"namespace":"demo","pod":"api","container":"app","metric":"kube_pod_container_status_restarts_total","timestamp":1000,"unit":"count","expected":0}
        self.row={"metric":{"__name__":self.claim["metric"],"namespace":"demo","pod":"api","container":"app"},"values":[[1000,"0"]]}

    def result(self,rows):
        with patch("prometheus_evidence.http.client.HTTPConnection") as conn:
            response=conn.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=json.dumps({"status":"success","data":{"resultType":"matrix","result":rows}}).encode()
            return verify_metric(self.claim)["results"][0]["verdict"]

    def test_exact(self):
        self.assertEqual(self.result([self.row]),"VERIFIED")

    def test_contradicted(self):
        self.claim["expected"]=1
        self.assertEqual(self.result([self.row]),"CONTRADICTED")

    def test_missing(self):
        self.assertEqual(self.result([]),"INSUFFICIENT_TELEMETRY")

    def test_ambiguous(self):
        self.assertEqual(self.result([self.row,self.row]),"INSUFFICIENT_TELEMETRY")

    def test_wrong_timestamp(self):
        self.row["values"]=[[999.5,"0"]]
        self.assertEqual(self.result([self.row]),"INSUFFICIENT_TELEMETRY")

    def test_wrong_unit(self):
        self.claim["unit"]="bytes"
        with self.assertRaises(ValueError):
            verify_metric(self.claim)

    def test_namespace(self):
        self.claim["namespace"]="other"
        with self.assertRaises(ValueError):
            verify_metric(self.claim)
