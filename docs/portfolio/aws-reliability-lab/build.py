"""Build a standalone CloudFormation template. No AWS credentials needed."""
import base64
import gzip
import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent


def ref(name):
    return {"Ref": name}


def attr(name, field="Arn"):
    return {"Fn::GetAtt": [name, field]}


def sub(template):
    return {"Fn::Sub": template}


def policy(service, statements):
    return {
        "AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"Service": service + ".amazonaws.com"},
            "Action": "sts:AssumeRole",
        }]},
        "Policies": [{"PolicyName": "LabAccess", "PolicyDocument": {
            "Version": "2012-10-17", "Statement": statements,
        }}],
    }


def allow(actions, resource, **extra):
    return {"Effect": "Allow", "Action": actions, "Resource": resource, **extra}


def template():
    resources = {}

    def add(name, kind, props, **extra):
        resources[name] = {"Type": "AWS::" + kind, "Properties": props, **extra}

    def route_table(name, gateway):
        add(name, "EC2::RouteTable", {"VpcId": ref("Vpc")})
        add(name+"Default", "EC2::Route", {
            "RouteTableId": ref(name), "DestinationCidrBlock": "0.0.0.0/0", **gateway,
        }, DependsOn="GatewayAttachment")

    add("Vpc", "EC2::VPC", {
        "CidrBlock": "10.0.0.0/16", "EnableDnsSupport": True, "EnableDnsHostnames": True,
    })
    add("Internet", "EC2::InternetGateway", {})
    add("GatewayAttachment", "EC2::VPCGatewayAttachment", {
        "InternetGatewayId": ref("Internet"), "VpcId": ref("Vpc"),
    })
    route_table("PublicRoutes", {"GatewayId": ref("Internet")})
    ready = ["PublicRoutesDefault"]
    for index, zone in enumerate(("A", "B")):
        for tier, base in (("Public", 1), ("Private", 3)):
            name = tier + zone
            add(name, "EC2::Subnet", {
                "VpcId": ref("Vpc"), "CidrBlock": f"10.0.{base + index}.0/24",
                "MapPublicIpOnLaunch": False,
                "AvailabilityZone": {"Fn::Select": [index, {"Fn::GetAZs": ""}]},
            })
            routes = "PublicRoutes" if tier == "Public" else "Routes" + zone
            add(name+"Link", "EC2::SubnetRouteTableAssociation", {
                "SubnetId": ref(name), "RouteTableId": ref(routes),
            })
            ready.append(name+"Link")
        add("Eip"+zone, "EC2::EIP", {"Domain": "vpc"}, DependsOn="GatewayAttachment")
        add("Nat"+zone, "EC2::NatGateway", {
            "SubnetId": ref("Public"+zone), "AllocationId": attr("Eip"+zone, "AllocationId"),
        })
        route_table("Routes"+zone, {"NatGatewayId": ref("Nat"+zone)})
        ready.append("Routes"+zone+"Default")

    http = {"IpProtocol": "tcp", "FromPort": 80, "ToPort": 80}
    add("FrontDoor", "EC2::SecurityGroup", {
        "GroupDescription": "Read-only HTTP probe from the selected client address",
        "VpcId": ref("Vpc"),
        "SecurityGroupIngress": [{**http, "CidrIp": ref("ViewerCidr")}],
        "SecurityGroupEgress": [{**http, "CidrIp": "10.0.0.0/16"}],
    })
    add("Backends", "EC2::SecurityGroup", {
        "GroupDescription": "HTTP only from the load balancer",
        "VpcId": ref("Vpc"),
        "SecurityGroupIngress": [{**http, "SourceSecurityGroupId": ref("FrontDoor")}],
        "SecurityGroupEgress": [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443,
                                "CidrIp": "0.0.0.0/0"}],
    })
    add("Balancer", "ElasticLoadBalancingV2::LoadBalancer", {
        "Type": "application", "Scheme": "internet-facing",
        "Subnets": [ref("PublicA"), ref("PublicB")], "SecurityGroups": [ref("FrontDoor")],
        "LoadBalancerAttributes": [
            {"Key": "routing.http.drop_invalid_header_fields.enabled", "Value": "true"},
        ],
    }, DependsOn=["GatewayAttachment", "PublicALink", "PublicBLink", "PublicRoutesDefault"])
    add("WebTargets", "ElasticLoadBalancingV2::TargetGroup", {
        "VpcId": ref("Vpc"), "Protocol": "HTTP", "Port": 80, "TargetType": "instance",
        "HealthCheckPath": "/health.json", "HealthCheckIntervalSeconds": 15,
        "HealthyThresholdCount": 2, "UnhealthyThresholdCount": 2, "Matcher": {"HttpCode": "200"},
        "TargetGroupAttributes": [{"Key": "deregistration_delay.timeout_seconds", "Value": "20"}],
    })
    add("Listen", "ElasticLoadBalancingV2::Listener", {
        "LoadBalancerArn": ref("Balancer"), "Port": 80, "Protocol": "HTTP",
        "DefaultActions": [{"Type": "forward", "TargetGroupArn": ref("WebTargets")}],
    })
    for name in ("AppLogs", "ApiLogs"):
        add(name, "Logs::LogGroup", {"RetentionInDays": 7})

    write_logs = ["logs:CreateLogStream", "logs:PutLogEvents"]
    add("NodeRole", "IAM::Role", policy("ec2", [
        allow(write_logs + ["logs:DescribeLogStreams"], attr("AppLogs")),
        allow("cloudwatch:PutMetricData", "*",
              Condition={"StringEquals": {"cloudwatch:namespace": "ReliabilityLab"}}),
    ]))
    add("NodeProfile", "IAM::InstanceProfile", {"Roles": [ref("NodeRole")]})
    html = (ROOT / "index.html").read_bytes()
    encoded = base64.b64encode(gzip.compress(html, mtime=0)).decode()
    init = (ROOT / "bootstrap.sh").read_text().replace("__HTML_GZ__", encoded)
    if len(init.encode()) > 15500:
        raise ValueError("EC2 bootstrap too large")
    add("Launch", "EC2::LaunchTemplate", {"LaunchTemplateData": {
        "InstanceType": "t3.micro", "ImageId": ref("Ami"),
        "CreditSpecification": {"CpuCredits": "standard"},
        "SecurityGroupIds": [ref("Backends")],
        "IamInstanceProfile": {"Arn": attr("NodeProfile")},
        "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled",
                            "HttpPutResponseHopLimit": 1},
        "BlockDeviceMappings": [{"DeviceName": "/dev/xvda", "Ebs": {
            "VolumeType": "gp3", "VolumeSize": 8, "DeleteOnTermination": True, "Encrypted": True,
        }}],
        "Monitoring": {"Enabled": True}, "UserData": {"Fn::Base64": sub(init)},
    }})
    add("Fleet", "AutoScaling::AutoScalingGroup", {
        "LaunchTemplate": {"LaunchTemplateId": ref("Launch"),
                           "Version": attr("Launch", "LatestVersionNumber")},
        "MinSize": "2", "MaxSize": "4", "DesiredCapacity": "2",
        "VPCZoneIdentifier": [ref("PrivateA"), ref("PrivateB")],
        "TargetGroupARNs": [ref("WebTargets")], "HealthCheckType": "ELB",
        "HealthCheckGracePeriod": 360, "DefaultInstanceWarmup": 180,
        "Tags": [{"Key": "Name", "Value": sub("${AWS::StackName}-web"), "PropagateAtLaunch": True}],
    }, DependsOn=ready+["Listen"],
        CreationPolicy={"ResourceSignal": {"Count": 2, "Timeout": "PT12M"}},
        UpdatePolicy={"AutoScalingRollingUpdate": {"MaxBatchSize": 1, "MinInstancesInService": 2,
                      "WaitOnResourceSignals": True, "PauseTime": "PT12M"}})
    add("Scale", "AutoScaling::ScalingPolicy", {
        "AutoScalingGroupName": ref("Fleet"), "PolicyType": "TargetTrackingScaling",
        "TargetTrackingConfiguration": {
            "PredefinedMetricSpecification": {"PredefinedMetricType": "ASGAverageCPUUtilization"},
            "TargetValue": 55.0,
        },
    })

    add("Users", "DynamoDB::Table", {
        "BillingMode": "PAY_PER_REQUEST", "SSESpecification": {"SSEEnabled": True},
        "AttributeDefinitions": [{"AttributeName": "id", "AttributeType": "S"}],
        "KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}],
    })
    add("FunctionRole", "IAM::Role", policy("lambda", [
        allow(write_logs, attr("ApiLogs")),
        allow(["dynamodb:" + verb + "Item" for verb in ("Put", "Get", "Update", "Delete")],
              attr("Users")),
    ]))
    origin = sub("http://${Balancer.DNSName}")
    add("Handler", "Lambda::Function", {
        "Runtime": "python3.12", "Handler": "index.lambda_handler",
        "Role": attr("FunctionRole"), "Timeout": 10, "MemorySize": 256,
        "Code": {"ZipFile": (ROOT/"api.py").read_text()},
        "Environment": {"Variables": {"TABLE_NAME": ref("Users"), "ORIGIN": origin}},
        "LoggingConfig": {"LogGroup": ref("ApiLogs")},
    })
    add("Rest", "ApiGateway::RestApi", {
        "Name": sub("${AWS::StackName}-users"), "EndpointConfiguration": {"Types": ["REGIONAL"]},
    })
    add("UsersPath", "ApiGateway::Resource", {
        "RestApiId": ref("Rest"), "ParentId": attr("Rest", "RootResourceId"), "PathPart": "users",
    })
    add("Invoke", "Lambda::Permission", {
        "Action": "lambda:InvokeFunction", "FunctionName": ref("Handler"),
        "Principal": "apigateway.amazonaws.com", "SourceAccount": ref("AWS::AccountId"),
        "SourceArn": sub("arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${Rest}/dev/*/users"),
    })
    routes = []
    for method in ("POST", "GET", "PUT", "DELETE", "OPTIONS"):
        routes.append("Users"+method)
        add(routes[-1], "ApiGateway::Method", {
            "HttpMethod": method, "ResourceId": ref("UsersPath"), "RestApiId": ref("Rest"),
            "AuthorizationType": "NONE" if method == "OPTIONS" else "AWS_IAM",
            "Integration": {
                "Type": "AWS_PROXY", "IntegrationHttpMethod": "POST",
                "Uri": sub("arn:${AWS::Partition}:apigateway:${AWS::Region}:lambda:path/2015-03-31/functions/${Handler.Arn}/invocations"),
            },
        })
    for code in ("4XX", "5XX"):
        add("Cors"+code, "ApiGateway::GatewayResponse", {
            "RestApiId": ref("Rest"), "ResponseType": "DEFAULT_"+code,
            "ResponseParameters": {
                "gatewayresponse.header.Access-Control-Allow-Origin": sub("'http://${Balancer.DNSName}'"),
            },
        })
    spec = json.dumps([resources[r] for r in routes], sort_keys=True)
    deploy = "Snapshot" + hashlib.sha256(spec.encode()).hexdigest()[:10]
    add(deploy, "ApiGateway::Deployment", {"RestApiId": ref("Rest")}, DependsOn=routes)
    add("Dev", "ApiGateway::Stage", {
        "RestApiId": ref("Rest"), "DeploymentId": ref(deploy), "StageName": "dev",
        "MethodSettings": [{"HttpMethod": "*", "ResourcePath": "/*",
                            "ThrottlingBurstLimit": 10, "ThrottlingRateLimit": 5}],
    })

    add("Alerts", "SNS::Topic", {})
    add("Email", "SNS::Subscription", {
        "Endpoint": ref("AlertEmail"), "Protocol": "email", "TopicArn": ref("Alerts"),
    }, Condition="Notify")
    fleet = [{"Name": "AutoScalingGroupName", "Value": ref("Fleet")}]
    lb = [{"Name": "LoadBalancer", "Value": attr("Balancer", "LoadBalancerFullName")}]
    targets = lb + [{"Name": "TargetGroup", "Value": attr("WebTargets", "TargetGroupFullName")}]
    for name, metric, dims, stat, limit, periods in (
        ("HighCpu", "CPUUtilization", fleet, "Average", 70, 2),
        ("BalancerErrors", "HTTPCode_ELB_5XX_Count", lb, "Sum", 0, 1),
        ("TargetErrors", "HTTPCode_Target_5XX_Count", targets, "Sum", 0, 1),
        ("ReducedCapacity", "HealthyHostCount", targets, "Minimum", 2, 2),
    ):
        low = name == "ReducedCapacity"
        add(name, "CloudWatch::Alarm", {
            "MetricName": metric, "Namespace": "AWS/EC2" if name == "HighCpu" else "AWS/ApplicationELB",
            "Dimensions": dims, "Period": 60, "Statistic": stat, "EvaluationPeriods": periods,
            "ComparisonOperator": "LessThanThreshold" if low else "GreaterThanThreshold",
            "Threshold": limit, "TreatMissingData": "breaching" if low else "notBreaching",
            "AlarmActions": [ref("Alerts")], "OKActions": [ref("Alerts")],
        }, **({} if name == "HighCpu" else {"DependsOn": "Fleet"}))
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "AWS Reliability Lab - synthetic data only. Two NAT gateways incur charges.",
        "Parameters": {
            "Ami": {"Type": "AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>",
                    "Default": "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"},
            "ViewerCidr": {"Type": "String", "Description": "Only this IPv4 /32 can see the probe.",
                           "AllowedPattern": r"^(?:[0-9]{1,3}\.){3}[0-9]{1,3}/32$"},
            "AlertEmail": {"Type": "String", "NoEcho": True, "Default": "",
                           "Description": "Optional. Confirm the SNS invitation to receive alarms."},
        },
        "Conditions": {"Notify": {"Fn::Not": [{"Fn::Equals": [ref("AlertEmail"), ""]}]}},
        "Resources": resources,
        "Outputs": {k: {"Value": v} for k, v in {
            "Web": origin, "Api": sub("https://${Rest}.execute-api.${AWS::Region}.${AWS::URLSuffix}/dev/users"),
            "Targets": ref("WebTargets"), "FleetName": ref("Fleet"), "Topic": ref("Alerts"),
            "CpuAlarm": ref("HighCpu"), "WebLogs": ref("AppLogs"), "LambdaLogs": ref("ApiLogs"),
            "InvokeArn": sub("arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${Rest}/dev/*/users"),
        }.items()},
    }


class TemplateDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def render():
    TemplateDumper.add_representer(str, lambda d, text: d.represent_scalar(
        "tag:yaml.org,2002:str", text, style="|" if "\n" in text else None))
    return yaml.dump(template(), Dumper=TemplateDumper, sort_keys=False, width=130)


if __name__ == "__main__":
    text = render()
    (ROOT / "lab.yaml").write_text(text)
    print(f"lab.yaml   {len(template()['Resources'])} resources   {len(text.encode())} bytes")
