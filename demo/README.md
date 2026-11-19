# A simulated plant to try DriftMind on

Five pumps and three boosters, four hours of plant life, one reading per
device per second, with fault episodes on two of them. Two scripts put the
plant into your tenant: one creates the devices, the other feeds their
measurements as if the plant were running now. Both are single Python files
with no dependencies; nothing else is installed.

## The plant

`data/plant-telemetry.csv` has one row per device per second: `device_id`,
`device_class`, then the variables. Rows are in time order; when a device
repeats, a new second has started. An empty cell means the device does not
report that variable.

| Devices | Class | Variables |
|---|---|---|
| DP-43, DP-44, DP-45, DP-46, DP-47 | pump | flow_rate, current |
| BP-21, BP-22, BP-23 | booster | flow_rate, current, pressure, temperature, thermocouple, voltage, accel1, accel2 |

The readings are real: recordings of an instrumented water-circulation test
rig, assembled into a plant as described in [data/README.md](data/README.md),
which also states their licence.

Six devices run healthy throughout. **DP-47** and **BP-23** each carry four
fault episodes in which the flow drops and stays low until it recovers,
about six minutes long on DP-47 and about five on BP-23. They come at
irregular intervals, the first about 26 minutes in and the rest 42 to 62
minutes apart, so that no model can learn them as routine. The exact rows
are in `data/plant-episodes.json`: per device, the first and last frame of
each episode, a frame being one second of plant life counted from zero.

## Before you start

- DriftMind is installed in the tenant and connected (see the README at the
  root of this repository).
- The tenant login is in `.env` at the root of this repository, the same
  file the installer reads: `C8Y_BASEURL`, `C8Y_USER`, `C8Y_PASSWORD`, and
  `C8Y_TENANT` only for logins that need the "tenant/user" form. The user
  needs the permissions to create devices, to read and write external ids
  and to create measurements; a tenant administrator has all three.

## Put the plant in the tenant

```bash
python3 demo/create_devices.py demo/data/plant-telemetry.csv --dry-run   # lists the devices; no connection
python3 demo/create_devices.py demo/data/plant-telemetry.csv             # creates them
python3 demo/feed_measurements.py demo/data/plant-telemetry.csv          # keeps the plant running; Ctrl-C stops it
```

`create_devices.py` creates one device per `device_id`, named after it, with
the class as its type, and registers the id as the device's external id
(type `c8y_Serial`); running it again finds the devices instead of
duplicating them. It creates devices only and sends no measurements.

`feed_measurements.py` sends one request per second of plant life: one
measurement per device carrying all of its variables as series of the
`telemetry` fragment (`telemetry.flow_rate`, `telemetry.current`, ...),
stamped with the current time. When the recording ends it starts again, so
the plant keeps running; `--once` stops at the end. `--speed N` sends N
seconds of plant life per second. That makes the plant's clock run ahead of
the wall clock, so the measurement windows shown around an alarm no longer
line up with it; use the normal speed for anything you want to look at
closely.

Start the feeder right after the devices exist: Cumulocity learns what a
device measures from the measurements it receives, so until the first ones
arrive a device lists no variables and **Generate forecaster** has nothing
to offer. Within a few seconds every device lists its series.

## What to do in DriftMind

1. In **Devices**, open **Generate forecaster** on DP-47: tick `flow_rate`
   and `current`, window 200, horizon 30, interval 1 second. Do the same on
   BP-23. In our replays of this file those settings flagged every episode
   on both devices. A larger window takes longer to warm up, since a model
   learns for window plus horizon readings before it says anything.
2. With those settings the model is ready in under four minutes at normal
   speed, and the first episode starts about 26 minutes in. Within a couple
   of minutes of its onset the device gets an anomaly alarm. Open it in
   **Alarms** to see the readings and the anomaly score over the event, and
   the device's own measurements around it. When the episode ends, DriftMind
   closes the event and the alarm's condition reads cleared; the alarm's
   status stays yours to acknowledge or clear.
3. From that alarm, **Create Echo pattern** cuts the episode's signature and
   attaches it to the model. From the next episode on, the device also gets
   an Echo alarm when the pattern recurs. Cut one pattern on each device: in
   our replays a pattern cut on DP-47 did not match BP-23's fault.
4. **Forecast** on a model shows what it predicts right now. **What-if
   forecast** on any device, a healthy pump for instance, tries a forecast on
   the readings the device has already reported, without creating a model.

## Reset the plant

```bash
python3 demo/remove_devices.py demo/data/plant-telemetry.csv --dry-run   # what would go; nothing changes
python3 demo/remove_devices.py demo/data/plant-telemetry.csv             # deletes the 8 devices with their measurements, alarms and events
python3 demo/remove_devices.py demo/data/plant-telemetry.csv --models    # same, after deleting the DriftMind models bound to them
```

Without `--models` the models stay in your DriftMind account, bound to
device ids that no longer exist. Deleting models needs the permission to
configure devices (`ROLE_INVENTORY_ADMIN`), as in the application.

## Tests

```bash
python3 -m unittest discover -s demo
```

They run the scripts against a stand-in tenant on your own machine; no
tenant is needed.
