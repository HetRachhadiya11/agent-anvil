"""Replay one-minute datapoints against lab thresholds and test mock SNS delivery."""
import json
from pathlib import Path
from unittest.mock import patch

import boto3
from moto import mock_aws
import yaml


def evaluate(rule, points):
    window = rule["EvaluationPeriods"]
    threshold = rule["Threshold"]
    compare = rule["ComparisonOperator"]
    if compare not in ("GreaterThanThreshold", "LessThanThreshold"):
        raise ValueError(compare)
    history = []
    previous = "OK"
    changes = []
    for minute, value in enumerate(points, 1):
        if value is None:
            breach = rule["TreatMissingData"] == "breaching"
        else:
            breach = value > threshold if compare == "GreaterThanThreshold" else value < threshold
        history.append(breach)
        if len(history) >= window:
            state = "ALARM" if all(history[-window:]) else "OK"
            if state != previous:
                changes.append({"minute": minute, "state": state})
            previous = state
    return changes


def simulate():
    resources = yaml.safe_load(Path(__file__).with_name("lab.yaml").read_text())["Resources"]
    fixtures = {"HighCpu": [44, 70, 74, 81, 52],
                "ReducedCapacity": [2, 2, 1, 1, 2],
                "BalancerErrors": [0, 1, 0],
                "TargetErrors": [0, 3, 0]}
    report = {}
    with patch.dict("os.environ", {"AWS_DEFAULT_REGION": "eu-west-2",
                                   "AWS_EC2_METADATA_DISABLED": "true"}, clear=True), mock_aws():
        sns, sqs = boto3.client("sns"), boto3.client("sqs")
        topic = sns.create_topic(Name="lab-alerts")["TopicArn"]
        queue = sqs.create_queue(QueueName="lab-sink")["QueueUrl"]
        attrs = sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=["QueueArn"])
        sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=attrs["Attributes"]["QueueArn"])
        for name, points in fixtures.items():
            rule = resources[name]["Properties"]
            delivered = []
            for change in evaluate(rule, points):
                action = "AlarmActions" if change["state"] == "ALARM" else "OKActions"
                if rule[action] != [{"Ref": "Alerts"}]:
                    raise RuntimeError(f"No SNS destination for {name}")
                payload = json.dumps({"alarm": name, **change})
                sns.publish(TopicArn=topic, Message=payload)
                messages = sqs.receive_message(QueueUrl=queue).get("Messages", [])
                if len(messages) != 1 or json.loads(messages[0]["Body"])["Message"] != payload:
                    raise RuntimeError("Test notification did not arrive intact")
                sqs.delete_message(QueueUrl=queue, ReceiptHandle=messages[0]["ReceiptHandle"])
                delivered.append(change)
            report[name] = {"synthetic_points": points, "received": delivered}
    return {"mode": "Local threshold simulation, mock SNS to mock SQS", "alarms": report}


if __name__ == "__main__":
    print(json.dumps(simulate(), indent=2))
