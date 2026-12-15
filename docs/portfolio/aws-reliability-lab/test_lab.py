"""Local regression tests. No AWS account, credentials or third-party data."""
import base64
import gzip
import json
from pathlib import Path
import re
import subprocess
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError
import requests
import yaml

import alarm_demo
import api
import build
from local import demo
import smoke

ROOT = Path(__file__).resolve().parent


class Requests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lab = demo()
        cls.front = cls.lab.__enter__()
        cls.addClassCleanup(cls.lab.__exit__, None, None, None)
        cls.url = cls.front.origin + "/dev/users"

    def call(self, method, suffix="", **kwargs):
        return requests.request(method, self.url + suffix, timeout=3, **kwargs)

    def test_lifecycle(self):
        self.assertEqual(smoke.lifecycle(self.url),
                         ["POST 201", "GET 200", "PUT 200", "GET 200", "DELETE 204", "GET 404"])

    def test_duplicate_cannot_overwrite(self):
        data = {"id": "duplicate", "name": "Example", "info": "initial"}
        self.assertEqual(self.call("POST", json=data).status_code, 201)
        self.assertEqual(self.call("POST", json={**data, "info": "second"}).status_code, 409)
        self.assertEqual(self.call("GET", "?id=duplicate").json(), data)

    def test_update_cannot_create(self):
        self.assertEqual(self.call("PUT", json={"id": "unknown", "info": "absent"}).status_code, 404)
        self.assertEqual(self.call("GET", "?id=unknown").status_code, 404)

    def test_missing_delete(self):
        self.assertEqual(self.call("DELETE", "?id=unknown").status_code, 404)

    def test_validation(self):
        record = {"id": "demo", "name": "Demo", "info": "Example"}
        for bad in ([], {}, {"id": "missing"}, {**record, "id": 3}, {**record, "admin": True},
                    {**record, "info": " "}, {**record, "name": "x"*129},
                    {**record, "info": "ü"*514}, {**record, "id": "two words"}):
            with self.subTest(bad=type(bad)):
                self.assertEqual(self.call("POST", json=bad).status_code, 400)

    def test_ambiguous_or_missing_query(self):
        for path in ("", "?id=", "?id=one&id=two"):
            self.assertEqual(self.call("GET", path).status_code, 400)

    def test_invalid_body(self):
        self.assertEqual(self.call("POST", data=b"bad", headers={"Content-Type": "application/json"}).status_code, 400)
        self.assertEqual(self.call("PUT", data="text").status_code, 415)

    def test_preflight(self):
        reply = self.call("OPTIONS")
        self.assertEqual(reply.status_code, 204)
        self.assertEqual(reply.headers["Access-Control-Allow-Origin"], self.front.origin)
        self.assertIn("Authorization", reply.headers["Access-Control-Allow-Headers"])

    def test_local_origin_restriction(self):
        self.assertEqual(self.call("GET", "?id=123", headers={"Origin": "https://example.org"}).status_code, 403)

    def test_unrecognised_verb(self):
        self.assertEqual(api.lambda_handler({"httpMethod": "PATCH"}, None)["statusCode"], 405)

    def test_base64(self):
        raw = json.dumps({"id": "encoded", "name": "Test", "info": "sample"}).encode()
        event = {"httpMethod": "POST", "body": base64.b64encode(raw).decode(), "isBase64Encoded": True}
        self.assertEqual(api.lambda_handler(event, None)["statusCode"], 201)
        self.assertEqual(api.lambda_handler({**event, "body": "$$$"}, None)["statusCode"], 400)

    def test_error_redaction(self):
        with patch.object(api, "table") as table, self.assertLogs(level="ERROR") as log:
            table.return_value.get_item.side_effect = ClientError(
                {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "private text"}}, "GetItem")
            reply = self.call("GET", "?id=test")
            self.assertEqual(reply.status_code, 503)
            self.assertNotIn("private text", reply.text + str(log.output))

    def test_dashboard_and_health(self):
        page = requests.get(self.front.origin, timeout=3)
        self.assertEqual(page.content, (ROOT/"index.html").read_bytes())
        self.assertEqual(sorted(smoke.sample(self.front.origin).values()), [6, 6])


class Template(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load((ROOT/"lab.yaml").read_text())
        cls.r = cls.doc["Resources"]

    def props(self, name):
        return self.r[name]["Properties"]

    def test_rebuild(self):
        old = self.props("Launch")["LaunchTemplateData"]["UserData"]["Fn::Base64"]["Fn::Sub"]
        compiled = yaml.safe_load(build.render())
        new = compiled["Resources"]["Launch"]["Properties"]["LaunchTemplateData"]["UserData"]["Fn::Base64"]
        # gzip output bytes can vary with Python and zlib versions.
        code = r"echo '([A-Za-z0-9+/=]+)'"
        def unpack(script):
            return gzip.decompress(base64.b64decode(re.search(code, script)[1]))
        self.assertEqual(unpack(old), (ROOT / "index.html").read_bytes())
        self.assertEqual(unpack(new["Fn::Sub"]), unpack(old))
        self.assertEqual(re.sub(code, "", new["Fn::Sub"]), re.sub(code, "", old))
        new["Fn::Sub"] = old
        self.assertEqual(compiled, self.doc)

    def test_az_routing(self):
        for i, z in enumerate(("A", "B")):
            self.assertEqual(self.props("Nat"+z)["SubnetId"], {"Ref": "Public"+z})
            self.assertEqual(self.props("Routes"+z+"Default")["NatGatewayId"], {"Ref": "Nat"+z})
            self.assertEqual(self.props("Private"+z+"Link")["RouteTableId"], {"Ref": "Routes"+z})
            for prefix in ("Private", "Public"):
                self.assertEqual(self.props(prefix+z)["AvailabilityZone"]["Fn::Select"][0], i)
            self.assertFalse(self.props("Private"+z)["MapPublicIpOnLaunch"])

    def test_scaling(self):
        group = self.props("Fleet")
        self.assertEqual([group[k] for k in ("MinSize", "DesiredCapacity", "MaxSize")], ["2", "2", "4"])
        self.assertEqual(group["TargetGroupARNs"], [{"Ref": "WebTargets"}])
        self.assertEqual(group["HealthCheckType"], "ELB")
        self.assertEqual(self.props("Scale")["TargetTrackingConfiguration"]["TargetValue"], 55)

    def test_no_direct_instance_ingress(self):
        rules = self.props("Backends")["SecurityGroupIngress"]
        self.assertEqual(rules, [{"FromPort": 80, "ToPort": 80, "IpProtocol": "tcp",
                                  "SourceSecurityGroupId": {"Ref": "FrontDoor"}}])
        self.assertEqual(self.props("FrontDoor")["SecurityGroupIngress"][0]["CidrIp"], {"Ref": "ViewerCidr"})
        self.assertNotIn("Default", self.doc["Parameters"]["ViewerCidr"])
        self.assertEqual(self.props("Launch")["LaunchTemplateData"]["MetadataOptions"]["HttpTokens"], "required")

    def test_bootstrap(self):
        init = self.props("Launch")["LaunchTemplateData"]["UserData"]["Fn::Base64"]["Fn::Sub"]
        self.assertLess(len(init.encode()), 16384)
        subprocess.run(["bash", "-n"], input=init, text=True, check=True)
        cfg = json.loads(init.split("lab.json <<'CONF'\n")[1].split("\nCONF")[0])
        self.assertEqual(set(cfg["metrics"]["metrics_collected"]), {"net", "mem", "cpu", "disk"})
        self.assertEqual(len(cfg["logs"]["logs_collected"]["files"]["collect_list"]), 3)
        self.assertIn("cfn-signal", init)

    def test_rest_auth(self):
        for method in api.METHODS:
            route = self.props("Users" + method)
            self.assertEqual(route["AuthorizationType"], "NONE" if method == "OPTIONS" else "AWS_IAM")
            self.assertEqual(route["Integration"]["Type"], "AWS_PROXY")
        self.assertEqual(self.props("Handler")["Code"]["ZipFile"], (ROOT/"api.py").read_text())

    def test_database_permissions(self):
        statement = self.props("FunctionRole")["Policies"][0]["PolicyDocument"]["Statement"][1]
        self.assertEqual(set(statement["Action"]), {"dynamodb:GetItem", "dynamodb:PutItem",
                                                  "dynamodb:UpdateItem", "dynamodb:DeleteItem"})
        self.assertEqual(statement["Resource"], {"Fn::GetAtt": ["Users", "Arn"]})

    def test_threshold_edge(self):
        rule = self.props("HighCpu")
        self.assertEqual(alarm_demo.evaluate(rule, [70, 71, 70, None, 95]), [])
        self.assertEqual(alarm_demo.evaluate(rule, [71, 72, 70]),
                         [{"minute": 2, "state": "ALARM"}, {"minute": 3, "state": "OK"}])

    def test_alarm_delivery(self):
        result = alarm_demo.simulate()
        self.assertEqual(result, json.loads((ROOT/"alarm-results.json").read_text()))
        self.assertEqual(len(result["alarms"]), 4)
        for run in result["alarms"].values():
            self.assertEqual([e["state"] for e in run["received"]], ["ALARM", "OK"])

    def test_routing_outage_and_recovery(self):
        self.assertEqual(smoke.offline(), json.loads((ROOT/"local-results.json").read_text()))


if __name__ == "__main__":
    unittest.main()
