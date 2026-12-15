"""Loopback-only demo. Two real HTTP backends and an in-memory DynamoDB mock."""
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import itertools
import json
from pathlib import Path
import threading
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import boto3
from moto import mock_aws

import api

PAGE = Path(__file__).with_name("index.html").read_bytes()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", headers=None):
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Node(Handler):
    def do_GET(self):
        if not self.server.healthy:
            return self.reply(503)
        if self.path == "/":
            return self.reply(200, PAGE, {"Content-Type": "text/html; charset=utf-8"})
        return self.reply(200, self.server.identity, {
            "Content-Type": "application/json", "Cache-Control": "no-store",
        })


class Router(Handler):
    def serve_request(self):
        uri = urlsplit(self.path)
        if uri.path == "/dev/users":
            # The local UI is read-only. Only a same-host CLI can submit JSON.
            if self.headers.get("Host") != self.server.authority:
                return self.reply(403)
            if self.headers.get("Origin", self.server.origin) != self.server.origin:
                return self.reply(403)
            raw_size = self.headers.get("Content-Length", "0")
            if not raw_size.isdecimal() or len(raw_size) > 6 or int(raw_size) > 12000:
                return self.reply(413)
            if self.command in ("POST", "PUT") and self.headers.get_content_type() != "application/json":
                return self.reply(415)
            try:
                raw = self.rfile.read(int(raw_size)).decode("utf-8")
            except UnicodeDecodeError:
                return self.reply(400)
            query = parse_qs(uri.query, keep_blank_values=True)
            event = {"httpMethod": self.command, "body": raw,
                     "queryStringParameters": {k: v[-1] for k, v in query.items()},
                     "multiValueQueryStringParameters": query}
            with self.server.mutex:
                result = api.lambda_handler(event, None)
            return self.reply(result["statusCode"], result["body"].encode(), result["headers"])
        if uri.path not in ("/", "/health.json") or self.command != "GET":
            return self.reply(404)
        with self.server.mutex:
            first = next(self.server.turn) % len(self.server.nodes)
        for i in range(len(self.server.nodes)):
            node = self.server.nodes[(first + i) % len(self.server.nodes)]
            conn = HTTPConnection(*node.server_address, timeout=1)
            try:
                conn.request("GET", uri.path)
                resp = conn.getresponse()
                data = resp.read()
                if resp.status == 200:
                    return self.reply(200, data, {"Content-Type": resp.getheader("Content-Type"),
                                                  "Cache-Control": "no-store"})
            except OSError:
                pass
            finally:
                conn.close()
        return self.reply(503, b'{"error":"No healthy node"}', {"Content-Type": "application/json"})

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = serve_request


@contextmanager
def serve(server):
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()


@contextmanager
def demo(port=0):
    with ExitStack() as stack:
        front = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", port), Router))
        front.authority = "127.0.0.1:" + str(front.server_port)
        front.origin = "http://" + front.authority
        front.turn, front.mutex, front.nodes = itertools.count(1), threading.Lock(), []
        for zone in ("a", "b"):
            node = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Node))
            node.identity = json.dumps({"node": "web-" + zone, "zone": "local-" + zone,
                                        "environment": "Local demo"}).encode()
            node.healthy = True
            front.nodes.append(stack.enter_context(serve(node)))
        stack.enter_context(patch.dict("os.environ", {
            "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
            "AWS_EC2_METADATA_DISABLED": "true", "AWS_DEFAULT_REGION": "eu-west-2",
            "AWS_IGNORE_CONFIGURED_ENDPOINT_URLS": "true",
            "ORIGIN": front.origin, "TABLE_NAME": "local-users",
        }, clear=True))
        stack.enter_context(mock_aws())
        db = boto3.resource("dynamodb")
        db.create_table(TableName="local-users", BillingMode="PAY_PER_REQUEST",
                        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}])
        api.table.cache_clear()
        stack.callback(api.table.cache_clear)
        yield stack.enter_context(serve(front))


if __name__ == "__main__":
    with demo(8080) as lab:
        print("Local demo at", lab.origin, "· Ctrl+C to stop", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
