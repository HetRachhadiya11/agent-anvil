# AWS Reliability Lab

**What happens when half the web tier fails?** During the local exercise, 12 of 12 requests still succeeded. The success count hid a loss of redundancy. This project pairs a browser probe with a target-count alarm so an operator can tell the difference.

[Run locally](#run-locally) · [Inspect the template](lab.yaml) · [Deploy and remove](RUNBOOK.md) · [Read the tests](test_lab.py)

![Local routing probe showing six successful responses from each of two backends](preview.png)

## Evidence

The results below come from a Python 3.12 environment on 15 December 2026. The browser probe was also checked at 390 px and 1,120 px. The AWS template passed cfn-lint for eu-west-2. Live AWS deployment, scaling behaviour and email delivery remain unverified.

| Exercise | Observed result | Evidence |
| --- | --- | --- |
| Normal → single failure → recovery | 6 and 6 replies → 0 and 12 → 6 and 6 | [HTTP run](local-results.json) |
| Both nodes unavailable | Explicit HTTP 503 | [Router](local.py) |
| Create, fetch, update, fetch, delete, fetch | 201 → 200 → 200 → 200 → 204 → 404 | [API checks](smoke.py) |
| CPU, capacity and two classes of 5xx errors | Four alarm and four recovery messages arrived at a mock queue | [Replay](alarm-results.json) |
| Regression suite | 23 tests passed | [Test output](test-results.txt) |

## Run locally

Use Python 3.12 and Bash. From this directory on Linux or macOS, run the following commands. Only package installation needs internet access.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python build.py
cfn-lint lab.yaml -r eu-west-2
python -m unittest -v
python smoke.py
python alarm_demo.py
python local.py
```

Open [the probe](http://127.0.0.1:8080) and select **Run probe** to collect a fresh sample. Stop it with Ctrl+C. The local server listens on loopback and discards test data on exit. No AWS key is required. Use synthetic data only.

The two local backends are separate HTTP servers in one process. The router retries the second backend on failure. This models the effect of withdrawing a target. A real load balancer uses periodic health checks, so failures can reach clients before a bad target is withdrawn. With every target unhealthy, an ALB can also fail open. The local 503 is a deliberate test outcome.

## AWS design

```mermaid
flowchart TB
    Client["Browser · one allowed IPv4 address"] --> LB["Application Load Balancer"]
    LB --> A["Private EC2 · zone A"]
    LB --> B["Private EC2 · zone B"]
    Fleet["Auto Scaling · 2 to 4 nodes"] -. manages .-> A
    Fleet -. manages .-> B
    A --> CW["CloudWatch metrics and logs"]
    B --> CW
    LB --> CW
    CW --> SNS["SNS · alert and recovery"]
    SNS --> Inbox["Confirmed email subscriber"]
    CLI["Signed API client"] --> GW["API Gateway · /dev/users"]
    GW --> Lambda["Python Lambda"]
    Lambda --> DB["DynamoDB · on demand"]
    Lambda --> CW
```

- **Web tier.** The public ALB routes to Apache on private Amazon Linux 2023 instances. Each zone has its own NAT gateway. Only the ALB can reach backend port 80. The read-only probe shows a short hashed node label and the availability zone. It handles no user data.
- **API.** The [Lambda handler](api.py) uses conditional writes to protect existing records and strongly consistent reads to verify changes. Data methods require AWS IAM signatures. The preflight route accepts unsigned OPTIONS requests. Credentials never enter the dashboard.
- **Monitoring.** The [bootstrap script](bootstrap.sh) starts the CloudWatch agent and signals readiness. The template separates errors originating at the load balancer from errors returned by targets. The [local replay](alarm_demo.py) uses synthetic one-minute points, a simple threshold evaluator and Moto SNS/SQS. It cannot validate CloudWatch evaluation timing or real email delivery.

## Try the API locally

In another terminal, with the local server running, try the lifecycle below. Repeat the first command before deleting the record to see a duplicate return **409**.

```bash
api=http://127.0.0.1:8080/dev/users
curl -i "$api" -H 'Content-Type: application/json' -d '{"id":"123","name":"Alex","info":"Trial"}'
curl -i "$api?id=123"
curl -i -X PUT "$api" -H 'Content-Type: application/json' -d '{"id":"123","info":"Reviewed"}'
curl -i "$api?id=123"
curl -i -X DELETE "$api?id=123"
curl -i "$api?id=123"
```

The ID accepts 1–64 letters, digits, underscores or hyphens. The name and info fields accept up to 128 and 1,024 UTF-8 bytes respectively. PUT changes only the info field. A malformed request returns 400, a missing record returns 404 and a storage failure returns 503.

## Credits

Het Rachhadiya · Guided portfolio project · December 2026

The three exercises in *AWS Hands-On Resume Projects – Complete Console-Based Guide* by **abhishek_ctrl_alt_delete** informed this project. This AI-assisted implementation adds a deployable infrastructure template, local failure exercises, API validation and reproducible tests. Only synthetic data is used.
