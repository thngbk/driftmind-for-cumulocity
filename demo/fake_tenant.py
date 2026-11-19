"""Test support for the demo scripts: a stand-in tenant and a script runner.

Nothing here talks to a real tenant. FakeTenant keeps devices, external ids
and measurements in memory and serves the tenant calls the scripts make
over real HTTP on 127.0.0.1, so addresses, headers and bodies are the real
ones.
"""

import base64
import contextlib
import io
import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import create_devices

PLANT = """device_id,device_class,flow_rate,current,pressure
DP-1,pump,10.5,2.1,
BP-1,booster,30.0,1.0,0.5
DP-1,pump,10.6,2.2,
BP-1,booster,30.1,1.1,0.6
DP-2,pump,11.0,,
"""


def write_file(folder, name, content):
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write(content)
    return path


def run_script(main, arguments, settings, env_file):
    """Runs a script's main() with exactly these C8Y settings and this
    .env file. Returns (printed output, exit message or None)."""
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("C8Y_")}
    environment.update(settings)
    output = io.StringIO()
    stopped = None
    with mock.patch.dict(os.environ, environment, clear=True), \
            mock.patch.object(create_devices, "ENV_FILE", env_file), \
            contextlib.redirect_stdout(output):
        try:
            main(arguments)
        except SystemExit as stop:
            stopped = str(stop.code)
    return output.getvalue(), stopped


class FakeTenant:

    def __init__(self, login="admin:secret"):
        self.authorization = "Basic " + base64.b64encode(login.encode()).decode()
        self.objects = {}
        self.external_ids = {}
        self.measurements = []
        self.requests = []
        self.refuse_external_ids = False
        self.refuse_measurements = False
        self.measurement_failures = 0
        tenant = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                tenant.handle(self, "GET")

            def do_POST(self):
                tenant.handle(self, "POST")

            def do_DELETE(self):
                tenant.handle(self, "DELETE")

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handle(self, request, method):
        length = int(request.headers.get("Content-Length") or 0)
        body = json.loads(request.rfile.read(length)) if length else None
        path = request.path
        self.requests.append((method, path, request.headers.get("Content-Type")))
        if request.headers.get("Authorization") != self.authorization:
            return self.reply(request, 401, {"message": "Invalid credentials!"})
        if (method, path) == ("GET", "/tenant/currentTenant"):
            return self.reply(request, 200, {"name": "t4711", "domainName": "plant.example"})
        if method == "GET" and path.startswith("/identity/externalIds/c8y_Serial/"):
            external_id = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            if external_id not in self.external_ids:
                return self.reply(request, 404, {"message": "External id not found"})
            return self.reply(request, 200, {
                "externalId": external_id, "type": "c8y_Serial",
                "managedObject": {"id": self.external_ids[external_id]}})
        if (method, path) == ("POST", "/inventory/managedObjects"):
            object_id = str(1000 + len(self.requests))
            self.objects[object_id] = body
            return self.reply(request, 201, dict(body, id=object_id))
        if method == "POST" and path.startswith("/identity/globalIds/"):
            object_id = path.split("/")[3]
            if self.refuse_external_ids or object_id not in self.objects:
                return self.reply(request, 409, {"message": "Identity already bound"})
            self.external_ids[body["externalId"]] = object_id
            return self.reply(request, 201, body)
        if method == "DELETE" and path.startswith("/inventory/managedObjects/"):
            self.objects.pop(path.rsplit("/", 1)[-1], None)
            return self.reply(request, 204, None)
        if (method, path) == ("POST", "/measurement/measurements"):
            if self.refuse_measurements:
                return self.reply(request, 403, {"message": "Access is denied"})
            if self.measurement_failures:
                self.measurement_failures -= 1
                return self.reply(request, 500, {"message": "Internal error"})
            for measurement in body["measurements"]:
                if measurement["source"]["id"] not in self.objects:
                    return self.reply(request, 422, {"message": "Unknown source"})
            self.measurements.extend(body["measurements"])
            return self.reply(request, 201, body)
        return self.reply(request, 404, {"message": "unknown address"})

    @staticmethod
    def reply(request, status, body):
        payload = b"" if body is None else json.dumps(body).encode()
        request.send_response(status)
        request.send_header("Content-Type", "application/json")
        request.send_header("Content-Length", str(len(payload)))
        request.end_headers()
        request.wfile.write(payload)
