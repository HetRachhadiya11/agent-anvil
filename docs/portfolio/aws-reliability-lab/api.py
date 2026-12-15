"""API Gateway REST v1 Lambda handler. Use synthetic data only."""
import base64
import binascii
import json
import logging
import os
import re
from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError

ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
METHODS = ("POST", "GET", "PUT", "DELETE", "OPTIONS")


@lru_cache(maxsize=1)
def table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def response(status, data=None):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": os.environ["ORIGIN"],
            "Access-Control-Allow-Methods": ", ".join(METHODS),
            "Access-Control-Allow-Headers": (
                "Content-Type,Authorization,X-Amz-Date,X-Amz-Security-Token,"
                "X-Amz-Content-Sha256,X-Amz-User-Agent"
            ),
        },
        "body": "" if data is None else json.dumps(data, ensure_ascii=True),
    }


def parse(event, method):
    if method in ("GET", "DELETE"):
        data = event.get("queryStringParameters") or {}
        multi = event.get("multiValueQueryStringParameters") or {}
        if len(multi.get("id", [])) > 1:
            raise ValueError
    else:
        raw = event.get("body")
        if not isinstance(raw, str) or len(raw) > 12000:
            raise ValueError
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        data = json.loads(raw)
        required = {"id", "info", "name"} if method == "POST" else {"id", "info"}
        if not isinstance(data, dict) or set(data) != required:
            raise ValueError
        for key in required - {"id"}:
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError
            if len(value.encode("utf-8")) > (128 if key == "name" else 1024):
                raise ValueError
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        raise ValueError
    if not ID.fullmatch(data["id"]):
        raise ValueError
    return data


def lambda_handler(event, context):
    method = event.get("httpMethod")
    if method == "OPTIONS":
        return response(204)
    if method not in METHODS:
        return response(405, {"error": "Unsupported method"})
    try:
        data = parse(event, method)
    except (ValueError, TypeError, binascii.Error, RecursionError):
        return response(400, {"error": "Invalid user ID or request body"})

    key = {"id": data["id"]}
    missing = {"error": "User not found"}
    try:
        users = table()
        if method == "POST":
            users.put_item(Item=data, ConditionExpression="attribute_not_exists(id)")
            return response(201, data)
        if method == "GET":
            item = users.get_item(Key=key, ConsistentRead=True).get("Item")
            return response(200, item) if item else response(404, missing)
        if method == "PUT":
            result = users.update_item(
                Key=key, ConditionExpression="attribute_exists(id)",
                UpdateExpression="SET #field = :value",
                ExpressionAttributeNames={"#field": "info"},
                ExpressionAttributeValues={":value": data["info"]},
                ReturnValues="ALL_NEW",
            )
            return response(200, result["Attributes"])
        users.delete_item(Key=key, ConditionExpression="attribute_exists(id)")
        return response(204)
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code == "ConditionalCheckFailedException":
            if method == "POST":
                return response(409, {"error": "ID already exists"})
            return response(404, missing)
        logging.error("Storage request failed (%s)", code)
    except BotoCoreError:
        logging.error("Storage connection failed")
    return response(503, {"error": "Storage unavailable"})
