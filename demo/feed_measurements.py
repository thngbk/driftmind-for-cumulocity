#!/usr/bin/env python3
"""Feed the demo plant's measurements into a Cumulocity tenant.

The Cumulocity counterpart of feed.py. It replays the same CSV, where every
row is one device reading: a device_id column, a device_class column, and
the sensor values. Rows are in time order; when a device repeats, a new
second has started. Each second's rows are sent to the tenant together,
one measurement per device carrying all of that device's variables,
stamped with the current time.

The devices must already exist: run create_devices.py first. They are
found by their external id, which is the device_id of the file.

Usage:
    python3 feed_measurements.py <path to>/plant-telemetry.csv

The tenant address and login are read as in create_devices.py: from
C8Y_BASEURL, C8Y_USER and C8Y_PASSWORD, in the environment or in the
project's .env file.

Options:
    --speed N    seconds of plant life per real second (default 1)
    --once       stop at the end of the file (default: restart it, so the
                 plant keeps running and its fault episodes recur)
"""

import argparse
import csv
import sys
import time
from datetime import datetime, timezone

from create_devices import TenantError, explain, find_device, sign_in

MEASUREMENT_TYPE = "telemetry"
FRAGMENT = "telemetry"
MEASUREMENTS_JSON = "application/vnd.com.nsn.cumulocity.measurementcollection+json"


def read_frames(csv_path):
    """Group rows into frames: one row per device per second. A frame ends
    when a device_id repeats. Sensor columns are numeric; empty cells mean
    the device does not emit that variable."""
    frames = []
    current = []
    seen = set()
    with open(csv_path, newline="") as fh:
        for record in csv.DictReader(fh):
            device_id = record.pop("device_id")
            record.pop("device_class")
            values = {}
            for column, cell in record.items():
                try:
                    values[column] = float(cell)
                except (TypeError, ValueError):
                    continue
            if device_id in seen:
                frames.append(current)
                current, seen = [], set()
            current.append((device_id, values))
            seen.add(device_id)
    if current:
        frames.append(current)
    return frames


def measurement(object_id, values, when):
    """One device reading as a measurement: every variable of the device
    is a series of the same fragment, so they share one timestamp."""
    return {
        "source": {"id": object_id},
        "time": when,
        "type": MEASUREMENT_TYPE,
        FRAGMENT: {name: {"value": value} for name, value in values.items()},
    }


def send(call, frame, object_ids):
    """One second of the plant -> one request to the tenant. Returns the
    status, the tenant's answer and the number of values sent."""
    when = datetime.now(timezone.utc).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")
    measurements = [measurement(object_ids[device_id], values, when)
                    for device_id, values in frame if values]
    points = sum(len(values) for _, values in frame)
    try:
        status, body, _ = call("POST", "/measurement/measurements",
                               {"measurements": measurements}, MEASUREMENTS_JSON)
    except TenantError as error:
        return 0, {"message": str(error)}, points
    return status, body, points


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Feed the demo plant's measurements into a Cumulocity tenant.")
    parser.add_argument("csv_file")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="seconds of plant life per real second (default 1)")
    parser.add_argument("--once", action="store_true",
                        help="stop when the file ends instead of restarting it")
    args = parser.parse_args(argv)

    try:
        frames = read_frames(args.csv_file)
    except (OSError, KeyError) as error:
        sys.exit("Cannot read %s: %s" % (args.csv_file, error))
    if not frames:
        sys.exit("%s contains no readings." % args.csv_file)
    devices = sorted({device_id for frame in frames for device_id, _ in frame})

    try:
        call, connection = sign_in()
        object_ids = {device_id: find_device(call, device_id) for device_id in devices}
    except TenantError as error:
        sys.exit("Stopped: %s" % error)
    missing = [device_id for device_id in devices if object_ids[device_id] is None]
    if missing:
        sys.exit("Not in the tenant yet: %s. Run create_devices.py first."
                 % ", ".join(missing))

    print("Feeding %s: %d devices (%s), %d seconds of plant life, %.0fx speed"
          % (args.csv_file, len(devices), ", ".join(devices), len(frames), args.speed))
    print("-> %s" % connection)
    print("-" * 78)

    second = 0
    try:
        while True:
            for frame in frames:
                started = time.time()
                status, body, points = send(call, frame, object_ids)
                second += 1
                now = datetime.now().strftime("%H:%M:%S")
                if status == 201:
                    print("%s  second %-5d %d devices, %d values sent"
                          % (now, second, len(frame), points))
                elif status in (401, 403):
                    sys.exit("Stopped at second %d: the tenant refused the "
                             "measurements: %s" % (second, explain(status, body)))
                else:
                    print("%s  second %-5d error %s"
                          % (now, second, explain(status, body)))
                time.sleep(max(0.0, 1.0 / args.speed - (time.time() - started)))
            if args.once:
                break
            print("%s  end of recording, the plant starts its next cycle"
                  % datetime.now().strftime("%H:%M:%S"))
    except KeyboardInterrupt:
        print("-" * 78)
        print("Stopped by you: %d seconds of plant life sent." % second)
        return
    print("-" * 78)
    print("Done: %d seconds of plant life sent." % second)


if __name__ == "__main__":
    main()
