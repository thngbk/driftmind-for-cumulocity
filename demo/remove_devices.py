#!/usr/bin/env python3
"""Remove the demo plant's devices from a Cumulocity tenant.

The counterpart of create_devices.py: it reads the same CSV, finds each
device by its external id (c8y_Serial = the device_id of the file) and
deletes it. The tenant deletes the device's measurements, alarms and
events with it, so the plant is gone as if it had never reported.

With --models, the DriftMind models bound to those devices are deleted
first, through the microservice (the forecasters and their bindings go
in DriftMind). Without it the models stay in your DriftMind account,
bound to device ids that no longer exist.

Usage:
    python3 remove_devices.py <path to>/plant-telemetry.csv [--models] [--dry-run]

The tenant address and login are read as in create_devices.py: from
C8Y_BASEURL, C8Y_USER and C8Y_PASSWORD, in the environment or in the
project's .env file. Deleting models needs a user who may configure
devices (ROLE_INVENTORY_ADMIN); the microservice checks it.

Options:
    --models     also delete the DriftMind models bound to the devices
    --dry-run    list what would be deleted and change nothing
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

from create_devices import ENV_FILE, TenantError, explain, find_device, load_env_file, read_devices, sign_in

MICROSERVICE = "/service/driftmind-cumulocity"


def models_of_tenant():
    """The models the microservice lists: [{forecasterId, forecasterName, deviceId, featureMap}].
    Read with the same login as the rest, directly, because the list is a JSON array."""
    load_env_file(ENV_FILE)
    base_url = os.environ["C8Y_BASEURL"].rstrip("/")
    tenant = os.environ.get("C8Y_TENANT", "")
    login = "%s/%s" % (tenant, os.environ["C8Y_USER"]) if tenant else os.environ["C8Y_USER"]
    authorization = "Basic " + base64.b64encode(("%s:%s" % (login, os.environ["C8Y_PASSWORD"])).encode()).decode()
    request = urllib.request.Request(base_url + MICROSERVICE + "/models",
                                     headers={"Authorization": authorization, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            models = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise TenantError("the microservice did not list the models: %s %s"
                          % (error.code, error.read().decode(errors="replace")[:200]))
    except OSError as error:
        raise TenantError("cannot reach the microservice: %s" % getattr(error, "reason", error))
    return models if isinstance(models, list) else []


def main(argv=None):
    parser = argparse.ArgumentParser(description="Remove the demo plant's devices from a Cumulocity tenant.")
    parser.add_argument("csv_file")
    parser.add_argument("--models", action="store_true",
                        help="also delete the DriftMind models bound to the devices")
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would be deleted and change nothing")
    args = parser.parse_args(argv)

    try:
        devices = read_devices(args.csv_file)
    except (OSError, ValueError) as error:
        sys.exit("Cannot read %s: %s" % (args.csv_file, error))
    if not devices:
        sys.exit("%s contains no devices." % args.csv_file)

    try:
        call, connection = sign_in()
        print("-> %s" % connection)
        found = {}
        for device_id, _, _ in devices:
            object_id = find_device(call, device_id)
            if object_id is None:
                print("  %-8s not in the tenant" % device_id)
            else:
                found[device_id] = object_id
                print("  %-8s is managed object %s" % (device_id, object_id))
        bound = []
        if args.models:
            ids = set(found.values())
            bound = [model for model in models_of_tenant() if model.get("deviceId") in ids]
            for model in bound:
                print("  model %s (%s) is bound to managed object %s"
                      % (model.get("forecasterName"), model.get("forecasterId"), model.get("deviceId")))
            if not bound:
                print("  no DriftMind model is bound to these devices")
    except TenantError as error:
        sys.exit("Stopped: %s" % error)

    if not found:
        print("Nothing to remove.")
        return
    if args.dry_run:
        print("Dry run: %d device(s)%s would be deleted; nothing was changed."
              % (len(found), " and %d model(s)" % len(bound) if args.models else ""))
        return

    removed_models = 0
    for model in bound:
        status, body, _ = call("DELETE", "%s/models/%s" % (MICROSERVICE, model["forecasterId"]))
        if status in (204, 404):
            removed_models += 1
            print("  model %s deleted%s" % (model.get("forecasterName"), " (was already gone)" if status == 404 else ""))
        else:
            sys.exit("Stopped: deleting model %s failed: %s. The devices were not touched."
                     % (model.get("forecasterName"), explain(status, body)))

    removed = 0
    for device_id, object_id in found.items():
        status, body, _ = call("DELETE", "/inventory/managedObjects/%s" % object_id)
        if status in (204, 404):
            removed += 1
            print("  %-8s deleted (managed object %s, with its measurements, alarms and events)" % (device_id, object_id))
        elif status in (401, 403):
            sys.exit("Stopped at %s: the tenant refused the deletion: %s" % (device_id, explain(status, body)))
        else:
            print("  %-8s NOT deleted: %s" % (device_id, explain(status, body)))

    print("-" * 78)
    print("%d of %d device(s) removed%s." % (removed, len(found),
                                             ", %d model(s) removed" % removed_models if args.models else ""))
    print("The DriftMind connection, the application and the microservice are untouched.")
    print("To start again: python3 create_devices.py %s, then feed_measurements.py." % args.csv_file)


if __name__ == "__main__":
    main()
