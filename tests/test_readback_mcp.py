import unittest
from unittest.mock import patch
from readback_mcp import verify_pod,verify_controller

class MCPAdapterTests(unittest.TestCase):
    @patch("readback_mcp.verify_claim")
    def test_pod(self,verify):
        verify_pod("demo","api","phase","Running","uid-1")
        self.assertEqual(verify.call_args.args[0]["resource"]["uid"],"uid-1")

    @patch("readback_mcp.verify_claim")
    def test_controller(self,verify):
        verify_controller("demo","Pod","api","ReplicaSet","rs")
        self.assertEqual(verify.call_args.args[0]["expected"]["kind"],"ReplicaSet")

    @patch("readback_mcp.http.client.HTTPConnection")
    def test_invalid_claim_no_network(self,conn):
        with self.assertRaises(ValueError):
            verify_pod("demo","api","shell","Running")
        conn.assert_not_called()

    @patch.dict("os.environ",{"READBACK_API_TOKEN":"test-only"})
    @patch("readback_mcp.http.client.HTTPConnection")
    def test_fixed_destination(self,conn):
        response=conn.return_value.getresponse.return_value
        response.status=200
        response.read.return_value=b'{"results":[]}'
        self.assertEqual(verify_pod("demo","api","phase","Running"),{"results":[]})
        conn.assert_called_once_with("127.0.0.1",8767,timeout=65)
        self.assertEqual(conn.return_value.request.call_args.args[:2],("POST","/v1/verify/live/named"))
        conn.return_value.close.assert_called_once()
