#!/usr/bin/env python3
"""Create the demo plant's devices in a Cumulocity tenant.

Reads the same CSV that feed.py streams into DriftMind: a device_id column,
a device_class column, and the sensor values. Every distinct device_id
becomes one device in the tenant, named after the device id, with the
device class as its type.

The device id is also registered as the device's external id (type
c8y_Serial). That is how a second run recognises the devices it already
created, so running the script again never duplicates them. A device with
the same name that was created by other means is not recognised.

Usage:
    export C8Y_BASEURL=https://<tenant address>
    export C8Y_USER=<user>
    export C8Y_PASSWORD=<password>
    python3 create_devices.py <path to>/plant-telemetry.csv

The same settings can live in a .env file in the project folder instead
(it is git-ignored). C8Y_TENANT is optional: the tenant id, for logins
that need the "tenant/user" form.

Options:
    --dry-run    list the devices found in the file and stop, without
                 connecting to the tenant
"""

import argparse
import base64
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(HERE, "..", ".env")

EXTERNAL_ID_TYPE = "c8y_Serial"
# Minutes without data before the tenant marks a device unavailable. With it, the tenant
# tracks when each device last sent data (c8y_Availability), which the DriftMind
# application shows as Status and Last data, as the Thingbook dashboard does.
RESPONSE_INTERVAL_MINUTES = 1
MANAGED_OBJECT_JSON = "application/vnd.com.nsn.cumulocity.managedobject+json"
EXTERNAL_ID_JSON = "application/vnd.com.nsn.cumulocity.externalid+json"


class TenantError(Exception):
    """The tenant could not be reached, or refused or failed a request."""


def read_devices(csv_path):
    """The plant's devices in order of first appearance, each as
    (device_id, device_class, variables). A variable belongs to a device
    when the device has at least one numeric value in that column."""
    devices = {}
    with open(csv_path, newline="") as fh:
        reader = csv.DictReader(fh)
        if not {"device_id", "device_class"} <= set(reader.fieldnames or []):
            raise ValueError("the file needs a device_id and a device_class column")
        for record in reader:
            device_id = record.pop("device_id")
            device_class = record.pop("device_class")
            known_class, variables = devices.setdefault(device_id, (device_class, []))
            if known_class != device_class:
                raise ValueError("device %s appears as both %s and %s"
                                 % (device_id, known_class, device_class))
            for column, cell in record.items():
                if column in variables:
                    continue
                try:
                    float(cell)
                except (TypeError, ValueError):
                    continue
                variables.append(column)
    return [(device_id, device_class, variables)
            for device_id, (device_class, variables) in devices.items()]


def load_env_file(path):
    """Read KEY=VALUE lines into the environment. A value that is already
    set in the environment wins over the file."""
    if not os.path.isfile(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export "):].strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key, value)


def connect(base_url, user, password, tenant=""):
    """Returns the function that sends one request to the tenant and gives
    back (status, body, headers). An error the tenant answers with comes
    back as its status; only an unreachable tenant raises."""
    login = "%s/%s" % (tenant, user) if tenant else user
    authorization = "Basic " + base64.b64encode(
        ("%s:%s" % (login, password)).encode()).decode()
    base_url = base_url.rstrip("/")

    def call(method, path, body=None, content_type=None):
        headers = {"Authorization": authorization, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, parse(response.read()), response.headers
        except urllib.error.HTTPError as error:
            return error.code, parse(error.read()), error.headers
        except OSError as error:
            raise TenantError("cannot reach %s: %s"
                              % (base_url, getattr(error, "reason", error)))

    return call


def parse(raw):
    """A response body as a dict; empty or non-JSON bodies become {}."""
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def explain(status, body):
    """A failed response as short text: the status and the tenant's reason."""
    reason = body.get("message") or body.get("error") or ""
    return ("%s %s" % (status, reason)).strip()


def sign_in():
    """Read the tenant settings, check the login, and return the request
    function with a short description of the connection. Stops the script
    with a message when a setting is missing or the login is refused."""
    load_env_file(ENV_FILE)
    base_url = os.environ.get("C8Y_BASEURL", "")
    user = os.environ.get("C8Y_USER", "")
    password = os.environ.get("C8Y_PASSWORD", "")
    if not (base_url and user and password):
        sys.exit("Set C8Y_BASEURL, C8Y_USER and C8Y_PASSWORD first "
                 "(in the environment or in the project's .env file).")

    call = connect(base_url, user, password, os.environ.get("C8Y_TENANT", ""))
    status, body, _ = call("GET", "/tenant/currentTenant")
    if status == 401:
        sys.exit("The tenant rejected the login (401). Check C8Y_USER, "
                 "C8Y_PASSWORD and, if the login needs it, C8Y_TENANT.")
    if status != 200:
        sys.exit("The tenant did not accept the connection check: %s"
                 % explain(status, body))
    return call, "%s (tenant %s, user %s)" % (base_url, body.get("name", "?"), user)


def find_device(call, device_id):
    """The tenant's id of a device an earlier run created, or None."""
    status, body, _ = call("GET", "/identity/externalIds/%s/%s" % (
        EXTERNAL_ID_TYPE, urllib.parse.quote(device_id, safe="")))
    if status == 404:
        return None
    if status != 200:
        raise TenantError("looking up %s failed: %s" % (device_id, explain(status, body)))
    return body["managedObject"]["id"]


def create_device(call, device_id, device_class):
    """Create the device, then register its external id. If the second
    step fails the device is removed again, so no run leaves behind a
    device that the next run could not recognise."""
    status, body, headers = call(
        "POST", "/inventory/managedObjects",
        {"name": device_id, "type": device_class, "c8y_IsDevice": {},
         "c8y_RequiredAvailability": {"responseInterval": RESPONSE_INTERVAL_MINUTES}},
        MANAGED_OBJECT_JSON)
    if status != 201:
        raise TenantError("creating %s failed: %s" % (device_id, explain(status, body)))
    object_id = body.get("id") or (
        headers.get("Location") or "").rstrip("/").rsplit("/", 1)[-1]
    if not object_id:
        raise TenantError("the tenant created %s but did not return its id; "
                          "check the tenant before running again" % device_id)

    status, body, _ = call(
        "POST", "/identity/globalIds/%s/externalIds" % object_id,
        {"externalId": device_id, "type": EXTERNAL_ID_TYPE},
        EXTERNAL_ID_JSON)
    if status != 201:
        call("DELETE", "/inventory/managedObjects/%s" % object_id)
        raise TenantError("registering the external id of %s failed: %s"
                          % (device_id, explain(status, body)))
    return object_id


def ensure_device(call, device_id, device_class):
    """The tenant's id of the device, and whether this call created it."""
    object_id = find_device(call, device_id)
    if object_id is not None:
        return object_id, False
    return create_device(call, device_id, device_class), True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Create the demo plant's devices in a Cumulocity tenant.")
    parser.add_argument("csv_file")
    parser.add_argument("--dry-run", action="store_true",
                        help="list the devices found in the file and stop, "
                             "without connecting to the tenant")
    args = parser.parse_args(argv)

    try:
        devices = read_devices(args.csv_file)
    except (OSError, ValueError) as error:
        sys.exit("Cannot read %s: %s" % (args.csv_file, error))
    if not devices:
        sys.exit("%s contains no devices." % args.csv_file)

    print("%s: %d devices" % (args.csv_file, len(devices)))
    for device_id, device_class, variables in devices:
        print("  %-8s %-10s %s" % (device_id, device_class, ", ".join(variables)))
    if args.dry_run:
        print("Dry run: nothing was sent to the tenant.")
        return

    created = 0
    try:
        call, connection = sign_in()
        print("-> %s" % connection)
        print("-" * 78)
        for device_id, device_class, _ in devices:
            object_id, is_new = ensure_device(call, device_id, device_class)
            created += is_new
            print("  %-8s %-10s %-14s id %s" % (
                device_id, device_class,
                "created" if is_new else "already there", object_id))
    except TenantError as error:
        sys.exit("Stopped after creating %d: %s" % (created, error))
    print("-" * 78)
    print("Done: %d created, %d already there." % (created, len(devices) - created))
    print("The tenant learns a device's variables from its measurements: start the plant now "
          "(feed_measurements.py) before generating forecasters.")


if __name__ == "__main__":
    main()
