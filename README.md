# DriftMind for Cumulocity

DriftMind watches the devices of your Cumulocity tenant, learns how each one
normally behaves and raises Cumulocity alarms when a device departs from it or
repeats a known fault pattern. It runs as a native part of Cumulocity: a
DriftMind entry in the application switcher, and a microservice inside your
tenant that talks to the DriftMind service on your behalf.

This repository holds the installer, the released packages, their
documentation and a simulated plant to try them on. The source of the
application and the microservice is not published. [LICENSE.md](LICENSE.md)
says what you may do with each part.

## What you need

| Requirement | Why |
|---|---|
| A Cumulocity tenant with **microservice hosting** enabled | The DriftMind microservice runs inside your tenant. Administration > Ecosystem must show a "Microservices" entry; if it does not, ask your Cumulocity provider to enable hosting. |
| A Cumulocity user with the **application management** permission and the right to **subscribe the tenant to applications** | The installer creates two applications and subscribes the tenant. A tenant administrator has both permissions. |
| A **DriftMind account** and its **API key** | Register at [thingbook.io](https://thingbook.io), activate the account and copy the key from the API Keys page. DriftMind usage is metered against the credit of the account. |
| **Python 3.8 or later** on the computer you install from | The installer is one script with no dependencies. Without Python, install by hand (below). |
| Network access from your computer to your tenant | The installer uploads two files, one of them about 210 MB. |

The packages are built against Cumulocity Web SDK and Microservice SDK release
1024 / 2026 and are tested on tenants of that release.

## Install

1. Download `driftmind.zip` (the application) and `driftmind-cumulocity-<version>.zip`
   (the microservice) from the [latest release](../../releases/latest) into the
   folder that holds `deploy.py`.
2. Put your tenant login next to it in a file named `.env`:

   ```
   C8Y_BASEURL=https://<your tenant>.<region>.cumulocity.com
   C8Y_USER=<user name>
   C8Y_PASSWORD=<password>
   # C8Y_TENANT=<tenant id>   only if your login needs the "tenant/user" form
   ```

   The file is read by the installer only; keep it out of version control.
3. Run the installer:

   ```bash
   python3 deploy.py --dry-run   # shows what would be done
   python3 deploy.py             # installs or updates both packages
   ```

   It creates the two applications if they do not exist, uploads the
   packages, subscribes the tenant to the microservice and waits until the
   microservice answers. A first upload takes a few minutes.
4. Open the application switcher (the grid icon at the top right) and choose
   **DriftMind**. On the Connection page, paste your DriftMind API key and
   press Connect. Keep the API address at its default unless you run your own
   DriftMind installation.

### Install by hand

Under Administration > Ecosystem > Microservices, choose Add microservice and
upload `driftmind-cumulocity-<version>.zip`; then subscribe your tenant to it.
Under Administration > Ecosystem > Applications, choose Add application >
Upload web application and upload `driftmind.zip`. Then follow step 4 above.

## Update

Download the packages of the new release and run `python3 deploy.py` again. It
uploads the new versions to the existing applications; the stored key and
settings stay.

## Remove

```bash
python3 deploy.py --uninstall
```

This unsubscribes the tenant from the microservice, removes both applications
and deletes the two DriftMind settings stored in the tenant (the encrypted API
key and the API address). Your devices, measurements and alarms are not touched.
Models and patterns live in your DriftMind account and stay there.

## What is stored where

- In your tenant: the DriftMind API key, encrypted by Cumulocity and readable
  only by the DriftMind microservice, and the API address, both as tenant
  options of the category `driftmind`; and the anomaly alarms on your
  devices.
- In DriftMind: the models, patterns and events of your account. Measurements
  of the devices you choose to monitor are sent to DriftMind; nothing else
  leaves your tenant.

## Permissions the microservice holds

The microservice runs with its own service user and asks for: reading and
writing tenant options (to keep the key), reading the inventory and the
measurements (to carry the measurements of the devices you monitor to
DriftMind), and reading and writing alarms (to raise and clear the anomaly
alarms on your devices). The list is in the `requiredRoles` of its manifest,
shown in Administration before you subscribe.

## Try it with a simulated plant

`demo/` holds a simulated plant of five pumps and three boosters built from
real test-rig recordings, with recurring fault episodes on two of them, a
script that creates the devices in your tenant and one that feeds their
measurements. [demo/README.md](demo/README.md) walks through it: putting the
plant in the tenant, generating the models, the anomaly alarms, cutting an
Echo pattern from one and seeing it recur.

## Models on devices

In the Devices section, every device shows the variables it has reported (the
measurement series Cumulocity has received from it, so a device that has not
sent measurements yet shows none), when it last sent data, and the DriftMind
models on it. **Generate forecaster** on a
device creates a DriftMind forecaster from the variables you tick (window,
horizon and interval as in the Thingbook dashboard) and binds the device to it
under its Cumulocity id. The Models cell opens the list of a device's models,
where one can be removed; removing deletes the forecaster in DriftMind together
with what it has learned.

Reading the models needs only a login. Creating or removing one needs the
permission to change the inventory (`ROLE_INVENTORY_ADMIN`), because it
configures a device; the microservice enforces the same rule. Creating a
forecaster, and listing them, costs DriftMind credit as it does from the
dashboard or the API.

From the moment a device has a model, the microservice carries its new
measurements to DriftMind by itself, every few seconds, until the model is
removed. Measurements from before the model existed are not sent. DriftMind
charges the data it receives to your account as usual.

**Forecast**, on a model in that list and on an anomaly alarm whose model still
exists, opens what the model holds right now: for every variable, the readings
it observed on its own clock as a line, and its prediction for the next steps
as a dashed line inside its confidence band, with the current anomaly score.
The dialog is live: it re-reads the model once per model tick while open (never
faster than every five seconds, never slower than once a minute) and stops when
closed; **Live** pauses it, **Refresh** reads once. A model still learning shows
its readings and says so. Nothing is written to the tenant; every read is one
read of the model on your DriftMind account, which is why it is on demand.

**What-if forecast**, on a device, tries the engine on the device's own
readings before a model exists, or with other sizes than its model has. Tick
the variables and give a window and a horizon: the device's latest readings
of those variables (at the instants they were reported together, up to 2000,
fewer if you ask for fewer) are walked by a fresh engine, oldest first, at
the cadence they were reported, and the engine is then discarded. The chart
shows, for every variable, the readings, what the engine expected for each
of them one step before (dotted), and its forecast for the next steps after
the last reading, with the mean absolute error of the one-step forecast.
Nothing is stored and no model is created. The readings sent are charged to
your DriftMind account at the data-feed rate, which is why the action needs
the permission to change the inventory, like generating a forecaster.

**3D view**, on a device that reports three or more variables, draws the
device's latest readings (up to 2000, fewer if you ask for fewer) as a cloud
of points, one per reading, that turns by itself and follows the mouse. The
axes are three variables of your choice, each smoothed over ten readings;
with four or more variables, every variable at once can be projected to
three dimensions by Sine Landmark Reduction, the projection of CSV X-Ray on
thingbook.io. The colour of a point is DriftMind's verdict: a reading that
falls inside an anomaly event of the device takes the severity of its alarm,
the rest stay grey. Pointing at a reading shows its instant, its values and
how isolated it sits from its neighbours. The readings and the alarms come
from the tenant, and each event is placed on the readings it was recorded
on, by the values in its evidence in DriftMind, read through the
microservice. When DriftMind no longer holds an event's evidence (it keeps
it for a few days), only the alarm's latest event is placed, by DriftMind's
model clock, which can drift from the tenant's clock. Nothing is sent to
DriftMind, nothing is stored, and no permission beyond reading the tenant
is needed. **Full screen** fills the screen with the cube and its legend.

## Anomaly alarms

When DriftMind detects an anomaly on a model, the device gets one alarm of
severity MAJOR and type `driftmind_Anomaly_<model id>`. The alarm has two
states with two owners:

- **Its status** (active, acknowledged, cleared) is yours. The integration
  sets it to active once, when it raises the alarm, and never touches it
  again. Acknowledge or clear the alarm as you would any other; what you set
  stays.
- **Its condition** is DriftMind's, in the alarm's `driftmind_Event` fragment
  and its text: `present` while the anomaly lasts (the peak follows), `cleared`
  once DriftMind ends the event (with the end time), `unmonitored` if the model
  is removed. The fragment carries the event exactly as DriftMind records it
  (its id, start, end, peak score and the time of the peak, on the model's
  clock), every DriftMind event the alarm covers, and when the integration
  first saw the event and saw it end (`seenAt`, `endedAt`, on the tenant's
  clock). The text reads "DriftMind: anomaly on DP-47 (present, peak 0.61)".
  Once the event has closed and DriftMind has explained it, the fragment also
  carries `variablesAffected`, the variables DriftMind found active, and the
  text names them ("; variables: flow_rate"). Nothing is guessed: while
  DriftMind has no explanation, nothing is added.

While you have not cleared a model's alarm, further anomalies of that model
fold into it instead of raising new alarms: its text says how many events it
covers and reports the latest one. Once you clear it, the next anomaly opens
a new alarm. The same event never raises two alarms, whatever is retried or
restarted in between.

The **Alarms** section of the DriftMind application lists every alarm
DriftMind raised in the tenant, cleared ones included, newest first, with
the two states side by side: the device, the model, DriftMind's condition,
your status, how many events the alarm covers, when the latest was seen and
its peak score. The columns filter and sort. Selecting an alarm shows
DriftMind's explanation of the latest event (written once the event has
closed; with `ROLE_ALARM_ADMIN` you can replace it with your own words, the
generated text stays available), the variables DriftMind found affected, the
readings and anomaly score of every variable over the event as DriftMind
recorded them, the events the alarm covers (start, end, peak and its time),
and the device's own measurements around the event from the tenant, every
series the device reports, with the event window shaded. From there you can
acknowledge or clear the alarm (with `ROLE_ALARM_ADMIN`, the role the
platform asks for it; other users see the alarms and the links only), cut an
Echo pattern from the event (below), or open the alarm in Cockpit or the
device in Device Management.

Device Management's Alarms tab and Cockpit's alarm list show active and
acknowledged alarms. Cleared alarms are in the Alarms section of the
DriftMind application, in Cockpit's alarm list with "Show cleared alarms"
turned on, and through the alarm API, for example
`/alarm/alarms?source=<device id>&status=CLEARED`.

## Echo patterns

An Echo pattern is a fault signature: a short sequence of readings, over one
or more variables, that DriftMind's Echo watches for on the models the
pattern is attached to. When it recurs, the device gets an Echo alarm.

**Cutting a pattern from an anomaly.** In the Alarms section, **Create Echo
pattern** on a closed event opens the event's readings. The selection starts
ten readings before the onset (the dashed line), because the way into the
event, a step or a ramp, is what Echo recognises; drag on any chart to change
it. The readings DriftMind kept before the onset and the event itself can be
selected, the hatched readings after the event cannot. Tick the variables
Echo should match on (the ones DriftMind found affected are ticked); name the
pattern, give it a severity and, if you have one, a runbook link. A pattern
holds at most 200 readings and must be shorter than the forecaster's window
(input + output), so the selection is capped at that length and the dialog
says why; DriftMind checks the same rules again. The dialog warns when a
chosen variable barely moves over the selection, and when a chosen variable
was not affected: its noise would have to match too. The pattern is created
in DriftMind and the attach step opens at once.

**Attaching.** DriftMind names the forecasters a pattern can be attached to:
those that declare every feature of the pattern. The forecaster the pattern
came from is listed first. A forecaster whose window is not longer than the
pattern is listed but cannot be attached, with the reason; DriftMind refuses
it as well. A pattern that is attached to no forecaster is not watched for.

**The Echo patterns section** lists the account's patterns (name, severity,
readings, features, attachments), shows one in detail with its readings and
where it is attached, and offers Attach, Detach and Remove. **Register from
CSV** creates a pattern from a file of readings, one column per feature with
the feature name as header, 3 to 200 rows, as the Thingbook dashboard does.

**Echo alarms.** When Echo recognises a pattern on a model, the device gets
an alarm of type `driftmind_Echo_<pattern id>`, with the severity the
pattern carries (DriftMind's error, warning, info and success become the
platform's CRITICAL, MAJOR, MINOR and WARNING). Its status is yours, as with
anomaly alarms; the `driftmind_Event` fragment holds the pattern, the model
and the detections (their times on the model clock and their probability).
While you have not cleared it, further detections of the same pattern on
the same model fold into it; once cleared, the next detection opens a new
alarm; no detection is raised twice. The Alarms section shows Echo alarms
with the anomaly alarms, and the detail names the pattern and lists the
detections.

Reading patterns needs only a login. Creating, attaching, detaching and
removing them needs `ROLE_INVENTORY_ADMIN`, like models; the microservice
enforces the same rule.

## Status

This release contains the application shell, the Connection page, the
Devices section with models on devices, the flow of measurements to the
models, the anomaly alarms with DriftMind's explanation and evidence, the
Echo patterns section with patterns cut from anomalies or registered from
CSV, the Echo alarms, the Alarms section, the Forecast and What-if
forecast dialogs, and the 3D view. Everything in a release is listed in its
notes.

## Support

Questions and problems: [support at thingbook.io](mailto:support@thingbook.io).

## Licences

The packages are licensed to you for use in your own tenants; the installer
and the demo scripts are under the MIT licence; the plant data is under the
GNU GPL v3 of its source. [LICENSE.md](LICENSE.md) has the terms and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) the open-source components
inside the packages.
