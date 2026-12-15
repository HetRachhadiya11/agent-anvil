"""Run against the isolated local lab by default. --stack explicitly opts into AWS."""
import argparse
from collections import Counter
import json
import re
import uuid

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
import requests


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def request(url, method="GET", body=None, signer=None):
    payload = b"" if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if signer:
        req = AWSRequest(method=method, url=url, data=payload, headers=headers)
        signer.add_auth(req)
        headers = dict(req.headers)
    r = requests.request(method, url, data=payload, headers=headers, timeout=12,
                         allow_redirects=False)
    return r.status_code, r.json() if r.content else None


def sample(web):
    hits = Counter()
    for i in range(12):
        code, body = request(f"{web}/health.json?probe={i}")
        require(code == 200, f"Probe {i} returned HTTP {code}")
        hits[(body["zone"], body["node"])] += 1
    return {zone + "/" + node: n for (zone, node), n in sorted(hits.items())}


def lifecycle(api, signer=None):
    uid = "probe-" + uuid.uuid4().hex
    record = {"id": uid, "name": "Demo", "info": "initial"}
    updated = {**record, "info": "updated"}
    statuses = []
    created = False
    try:
        for method, data, expected, result in (
            ("POST", record, 201, record),
            ("GET", None, 200, record),
            ("PUT", {"id": uid, "info": "updated"}, 200, updated),
            ("GET", None, 200, updated),
            ("DELETE", None, 204, None),
            ("GET", None, 404, {"error": "User not found"}),
        ):
            url = api if data else api + "?id=" + uid
            code, value = request(url, method, data, signer)
            if method == "POST" and code == 201:
                created = True
            if method == "DELETE" and code == 204:
                created = False
            require(code == expected, f"{method} returned {code}, expected {expected}")
            require(value == result, f"Unexpected response for {method}")
            statuses.append(f"{method} {code}")
        return statuses
    finally:
        if created:
            request(api + "?id=" + uid, "DELETE", signer=signer)


def offline():
    from local import demo
    with demo() as lab:
        web = lab.origin
        baseline = sample(web)
        require(sorted(baseline.values()) == [6, 6], "Uneven local round robin")
        lab.nodes[0].healthy = False
        failover = sample(web)
        require(failover == {"local-b/web-b": 12}, "Failover failed")
        lab.nodes[1].healthy = False
        outage, _ = request(web + "/health.json")
        require(outage == 503, "Expected explicit failure when both nodes are down")
        for node in lab.nodes:
            node.healthy = True
        recovered = sample(web)
        require(recovered == baseline, "Nodes did not recover")
        return {"mode": "Local HTTP backends, simulated zones and Moto DynamoDB",
                "healthy": baseline, "one_backend_unhealthy": failover,
                "both_unhealthy_http": outage, "restored": recovered,
                "users": lifecycle(web + "/dev/users")}


def live(stack_name, region):
    session = boto3.Session(region_name=region)
    stack = session.client("cloudformation").describe_stacks(StackName=stack_name)["Stacks"][0]
    require(stack["Description"].startswith("AWS Reliability Lab - "), "Unrecognised stack")
    outputs = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    api = outputs["Api"]
    require(re.fullmatch(r"https://[a-z0-9]+\.execute-api\." + re.escape(region)
                         + r"\.amazonaws\.com/dev/users", api), "Unexpected API endpoint")
    credentials = session.get_credentials().get_frozen_credentials()
    signer = SigV4Auth(credentials, "execute-api", region)
    require(request(api+"?id=unsigned")[0] == 403, "Check gateway authorisation")
    require(request(api, "OPTIONS")[0] == 204, "Preflight failed")
    sequence = lifecycle(api, signer)
    distribution = sample(outputs["Web"])
    require(len({k.split("/")[0] for k in distribution}) >= 2,
            "Observed fewer than two zones. Check target health and rerun.")
    elb = session.client("elbv2")
    health = elb.describe_target_health(TargetGroupArn=outputs["Targets"])["TargetHealthDescriptions"]
    healthy = sum(1 for h in health if h["TargetHealth"]["State"] == "healthy")
    require(healthy >= 2, "Fewer than two healthy targets")
    logs = session.client("logs")
    streams = logs.describe_log_streams(logGroupName=outputs["WebLogs"])["logStreams"]
    access = sum(1 for s in streams if s["logStreamName"].endswith("/access") and "lastEventTimestamp" in s)
    require(access >= 2, "Wait for two access log streams with events, then try again")
    alarms = session.client("cloudwatch").describe_alarms(
        AlarmNames=[outputs["CpuAlarm"]])["MetricAlarms"]
    require(alarms and outputs["Topic"] in alarms[0]["AlarmActions"], "CPU alarm missing SNS action")
    subscriptions = session.client("sns").list_subscriptions_by_topic(TopicArn=outputs["Topic"])
    confirmed = sum(s["Protocol"] == "email" and s["SubscriptionArn"].startswith("arn:")
                    for s in subscriptions["Subscriptions"])
    return {"mode": "Live AWS", "users": sequence, "response_counts": distribution,
            "healthy_targets": healthy, "access_log_streams": access,
            "confirmed_email_subscriptions": confirmed, "email_receipt": "Verify manually"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stack", help="AWS stack name. Writes a unique synthetic item and deletes it.")
    parser.add_argument("--region", default="eu-west-2")
    args = parser.parse_args()
    print(json.dumps(live(args.stack, args.region) if args.stack else offline(), indent=2))
