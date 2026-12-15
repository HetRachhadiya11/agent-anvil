# Deployment and verification

Start with the [local checks](README.md#run-locally). The template and local results are independently usable. Only follow the rest of this runbook for an authorised, billable AWS sandbox.

## Before deployment

- Use a disposable account or sandbox with at least two accessible availability zones and a spare VPC, two Elastic IPs, two NAT gateways and four t3.micro slots. Use a named AWS CLI v2 profile with temporary credentials. Verify the account with `aws sts get-caller-identity`.
- A stack incurs charges while idle. Budget for **two NAT gateways**, an internet-facing load balancer, public IPv4 addresses, 2–4 instances, EBS, detailed monitoring, logs, custom metrics and requests. Review [VPC charges](https://aws.amazon.com/vpc/pricing/) and the [AWS calculator](https://calculator.aws/) before creating anything. A budget alert does not automatically remove resources.
- This is a disposable exercise. Port 80 serves only an HTTP probe restricted to one IPv4 /32. Never put personal information or secrets into it. Production use would need a certificate, HTTPS listener, managed domain and an appropriate access policy. Use separate resources and accounts for production data.
- The public HTTPS API uses IAM signatures for its data methods. Give the test principal `execute-api:Invoke` only on the stack’s `InvokeArn`. Live checks also read CloudFormation outputs, target health, log streams, the CPU alarm and SNS subscription state. Use an authorised deployment role for stack and IAM changes.
- Install the Python dependencies in the README. Review [the generated template](lab.yaml). The builder embeds [the Lambda](api.py) inline and compresses [the web page](index.html) into [EC2 user data](bootstrap.sh). Rebuild after editing these sources. The included YAML requires no S3 staging.

## Create the sandbox

In Bash, set `AWS_PROFILE` to your existing sandbox profile. Set `VIEWER_CIDR` to your own public IPv4 address followed by `/32`. Optionally set `ALERT_EMAIL` to an inbox you control. Never commit these settings.

```bash
export AWS_REGION=eu-west-2
STACK=aws-reliability-lab
: "${AWS_PROFILE:?Set AWS_PROFILE to an authorised sandbox profile}"
: "${VIEWER_CIDR:?Set your public IPv4 address with a /32 suffix}"
aws sts get-caller-identity
aws cloudformation validate-template --template-body file://lab.yaml
aws cloudformation create-stack --stack-name "$STACK" \
  --template-body file://lab.yaml --capabilities CAPABILITY_IAM \
  --parameters "ParameterKey=ViewerCidr,ParameterValue=$VIEWER_CIDR" \
               "ParameterKey=AlertEmail,ParameterValue=${ALERT_EMAIL:-}" \
  --timeout-in-minutes 25 --on-failure DELETE
aws cloudformation wait stack-create-complete --stack-name "$STACK"
aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].Outputs' --output table
```

The create-only command avoids updating another stack of the same name. Record the returned stack ID and check it before deletion. If creation fails, inspect stack events using that ID and verify cleanup.

## Validate the live deployment

1. If an email address was supplied, confirm the SNS subscription from that mailbox. Leave the email parameter empty to skip email delivery.
2. From the allowed IPv4 address, open the `Web` output. Select **Run probe**. Check for distinct node labels across both zones. The split may vary.
3. After health checks and log ingestion settle, run `python smoke.py --stack "$STACK" --region "$AWS_REGION"`. The script checks unsigned denial, CORS preflight, the signed six-request lifecycle, target health, two access-log streams and the CPU alarm destination. A unique synthetic item is deleted after the check. Confirm email receipt separately.
4. In CloudWatch, inspect the `WebLogs` and `LambdaLogs` groups. Check the `ReliabilityLab` namespace for CPU, memory, disk and network samples. Native EC2 CPU data drives target tracking at 55%. Check Auto Scaling activity to verify replacement or scaling during a live exercise.

| Alarm | Trigger | What to inspect first |
| --- | --- | --- |
| HighCpu | Average fleet CPU above 70% in two consecutive one-minute periods | Per-node CPU, warm-up and scaling activity |
| ReducedCapacity | Minimum healthy target count below two for two periods | Target reason codes, Apache health endpoint and bootstrap logs |
| BalancerErrors | At least one load-balancer 5xx in a minute | Listener, target connectivity and timeouts |
| TargetErrors | At least one target 5xx in a minute | Application error logs and response codes |

## Optional alert test

In a sandbox with a confirmed subscription, use the alarm state test below. It triggers a **real test notification** if the state changes. Check that the alarm is currently OK before running it. A temporary state change exercises delivery independently of CPU load. It cannot establish whether a CPU spike would cross the threshold.

```bash
CPU_ALARM=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='CpuAlarm'].OutputValue | [0]" --output text)
aws cloudwatch describe-alarms --alarm-names "$CPU_ALARM" --query 'MetricAlarms[0].StateValue'
# Only after confirming OK and obtaining approval to notify the subscriber
aws cloudwatch set-alarm-state --alarm-name "$CPU_ALARM" --state-value ALARM \
  --state-reason 'Planned AWS Reliability Lab notification test'
```

Check the alarm history and inbox for the alert and recovery after the next healthy evaluation. For a separate real load test, use an approved bounded workload in a dedicated sandbox and correlate CPU datapoints with alarm transitions and delivery times. The lab opens no SSH port and runs no automatic stress workload.

## Remove the lab

Only delete the stack created for this exercise. Deletion also removes its DynamoDB items and log groups. Save any required evidence first.

```bash
aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackId'
# Compare the ID and AWS account with the ones recorded during creation
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK"
```

Check CloudFormation for deletion failures and confirm the lab’s instances, network interfaces, NAT gateways, Elastic IPs and load balancer are gone. Review billing again when usage data appears.

## AWS references

[Target health and fail-open behaviour](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/target-group-health-checks.html) ·
[Target tracking](https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-scaling-target-tracking.html) ·
[CloudFormation signals](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/cfn-signal.html) ·
[Gateway CORS](https://docs.aws.amazon.com/apigateway/latest/developerguide/how-to-cors.html) ·
[CloudWatch agent](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/manual-installation.html) ·
[Alarm state test](https://docs.aws.amazon.com/cli/latest/reference/cloudwatch/set-alarm-state.html)
