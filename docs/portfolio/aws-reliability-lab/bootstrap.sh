#!/bin/bash
set -euo pipefail
dnf -y install aws-cfn-bootstrap
trap 'code=$?; /opt/aws/bin/cfn-signal -e "$code" --stack "${AWS::StackName}" --resource Fleet --region "${AWS::Region}"' EXIT
dnf -y install httpd amazon-cloudwatch-agent
token=$(curl -fsS --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 120' http://169.254.169.254/latest/api/token)
metadata() {
    curl -fsS --max-time 5 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1"
}
node=$(metadata instance-id | sha256sum | cut -c1-8)
zone=$(metadata placement/availability-zone)
unset token
printf '{"node":"web-%s","zone":"%s","environment":"AWS EC2"}\n' "$node" "$zone" >/var/www/html/health.json
echo '__HTML_GZ__' | base64 -d | gzip -dc >/var/www/html/index.html
cat >/etc/httpd/conf.d/lab.conf <<'CONF'
ServerTokens Prod
ServerSignature Off
Header always set Cache-Control "no-store"
Header always set X-Content-Type-Options "nosniff"
Header always set X-Frame-Options "DENY"
<Directory "/var/www/html">
    Options -Indexes
</Directory>
CONF
apachectl configtest
systemctl enable --now httpd
curl -fsS http://127.0.0.1/health.json
cat >/opt/aws/amazon-cloudwatch-agent/etc/lab.json <<'CONF'
{
  "agent": {"metrics_collection_interval": 60},
  "metrics": {
    "namespace": "ReliabilityLab",
    "metrics_collected": {
      "mem": {"measurement": ["mem_used_percent"]},
      "disk": {"measurement": ["used_percent"], "resources": ["/"]},
      "net": {"measurement": ["bytes_sent", "bytes_recv"], "resources": ["*"]},
      "cpu": {"measurement": ["usage_user", "usage_system"], "totalcpu": true}
    }
  },
  "logs": {"logs_collected": {"files": {"collect_list": [
    {"file_path": "/var/log/httpd/access_log", "log_group_name": "${AppLogs}", "log_stream_name": "{instance_id}/access"},
    {"file_path": "/var/log/httpd/error_log", "log_group_name": "${AppLogs}", "log_stream_name": "{instance_id}/error"},
    {"file_path": "/var/log/cloud-init-output.log", "log_group_name": "${AppLogs}", "log_stream_name": "{instance_id}/bootstrap"}
  ]}}}
}
CONF
/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -c file:/opt/aws/amazon-cloudwatch-agent/etc/lab.json -s
systemctl is-active --quiet amazon-cloudwatch-agent
