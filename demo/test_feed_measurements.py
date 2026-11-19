"""Tests for feed_measurements.py. Run from the project folder:

    python3 -m unittest discover -s demo -v

Nothing here talks to a real tenant: the end-to-end tests run the script
against an in-memory stand-in served on 127.0.0.1 (fake_tenant.py).
"""

import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import create_devices  # noqa: E402
import fake_tenant  # noqa: E402
import feed_measurements  # noqa: E402
from fake_tenant import PLANT, FakeTenant, write_file  # noqa: E402

MEASUREMENTS = ("POST", "/measurement/measurements",
                "application/vnd.com.nsn.cumulocity.measurementcollection+json")


class ReadFramesTest(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_a_new_second_starts_when_a_device_repeats(self):
        frames = feed_measurements.read_frames(write_file(self.folder.name, "plant.csv", PLANT))
        self.assertEqual([["DP-1", "BP-1"], ["DP-1", "BP-1", "DP-2"]],
                         [[device_id for device_id, _ in frame] for frame in frames])

    def test_empty_cells_are_left_out_of_a_reading(self):
        frames = feed_measurements.read_frames(write_file(self.folder.name, "plant.csv", PLANT))
        self.assertEqual(("DP-1", {"flow_rate": 10.5, "current": 2.1}), frames[0][0])
        self.assertEqual(("BP-1", {"flow_rate": 30.0, "current": 1.0, "pressure": 0.5}),
                         frames[0][1])
        self.assertEqual(("DP-2", {"flow_rate": 11.0}), frames[1][2])


class MeasurementTest(unittest.TestCase):

    def test_all_variables_of_a_reading_share_one_measurement(self):
        self.assertEqual(
            {"source": {"id": "4711"}, "time": "2026-11-05T12:00:00.000Z", "type": "telemetry",
             "telemetry": {"flow_rate": {"value": 10.5}, "current": {"value": 2.1}}},
            feed_measurements.measurement("4711", {"flow_rate": 10.5, "current": 2.1},
                                          "2026-11-05T12:00:00.000Z"))


class AgainstFakeTenantTest(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.plant = write_file(self.folder.name, "plant.csv", PLANT)
        self.tenant = FakeTenant()
        self.addCleanup(self.tenant.close)
        self.settings = {"C8Y_BASEURL": self.tenant.url, "C8Y_USER": "admin",
                         "C8Y_PASSWORD": "secret"}
        self.absent = os.path.join(self.folder.name, "absent")

    def create_the_devices(self):
        output, stopped = fake_tenant.run_script(
            create_devices.main, [self.plant], self.settings, self.absent)
        self.assertIsNone(stopped)
        self.tenant.requests.clear()

    def feed(self, *options, settings=None):
        return fake_tenant.run_script(
            feed_measurements.main, [self.plant, "--speed", "1000"] + list(options),
            self.settings if settings is None else settings, self.absent)

    def sent(self):
        return [request for request in self.tenant.requests if request[:2] == MEASUREMENTS[:2]]

    def test_every_second_goes_out_as_one_request_with_one_measurement_per_device(self):
        self.create_the_devices()
        output, stopped = self.feed("--once")
        self.assertIsNone(stopped)
        self.assertEqual([MEASUREMENTS, MEASUREMENTS], self.sent())
        ids = self.tenant.external_ids
        self.assertEqual(
            [ids["DP-1"], ids["BP-1"], ids["DP-1"], ids["BP-1"], ids["DP-2"]],
            [measurement["source"]["id"] for measurement in self.tenant.measurements])
        self.assertEqual({"flow_rate": {"value": 30.0}, "current": {"value": 1.0},
                          "pressure": {"value": 0.5}},
                         self.tenant.measurements[1]["telemetry"])
        self.assertEqual({"flow_rate": {"value": 11.0}}, self.tenant.measurements[4]["telemetry"])
        self.assertIn("second 1     2 devices, 5 values sent", output)
        self.assertIn("second 2     3 devices, 6 values sent", output)
        self.assertIn("Done: 2 seconds of plant life sent.", output)

    def test_readings_of_one_second_carry_the_same_current_time(self):
        self.create_the_devices()
        self.feed("--once")
        times = [measurement["time"] for measurement in self.tenant.measurements]
        self.assertEqual(1, len(set(times[:2])))
        self.assertEqual(1, len(set(times[2:])))
        for stamp in times:
            self.assertRegex(stamp, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")

    def test_devices_missing_from_the_tenant_stop_the_feed_before_anything_is_sent(self):
        output, stopped = self.feed("--once")
        self.assertEqual("Not in the tenant yet: BP-1, DP-1, DP-2. Run create_devices.py first.",
                         stopped)
        self.assertEqual([], self.sent())

    def test_a_failed_second_is_reported_and_the_feed_carries_on(self):
        self.create_the_devices()
        self.tenant.measurement_failures = 1
        output, stopped = self.feed("--once")
        self.assertIsNone(stopped)
        self.assertRegex(output, r"second 1 +error 500 Internal error")
        self.assertIn("second 2     3 devices, 6 values sent", output)
        self.assertEqual(3, len(self.tenant.measurements))

    def test_refused_measurements_stop_the_feed(self):
        self.create_the_devices()
        self.tenant.refuse_measurements = True
        output, stopped = self.feed("--once")
        self.assertEqual("Stopped at second 1: the tenant refused the measurements: "
                         "403 Access is denied", stopped)
        self.assertEqual(1, len(self.sent()))

    def test_a_wrong_password_stops_before_anything_is_sent(self):
        self.create_the_devices()
        output, stopped = self.feed("--once", settings=dict(self.settings, C8Y_PASSWORD="wrong"))
        self.assertIn("rejected the login (401)", stopped)
        self.assertEqual([], self.sent())

    def test_an_unreachable_tenant_is_reported(self):
        self.tenant.close()
        output, stopped = self.feed("--once")
        self.assertIn("Stopped: cannot reach " + self.tenant.url, stopped)

    def test_without_once_the_recording_restarts_until_interrupted(self):
        self.create_the_devices()
        pauses = []

        def pause(seconds):
            pauses.append(seconds)
            if len(pauses) == 3:
                raise KeyboardInterrupt

        with mock.patch.object(feed_measurements.time, "sleep", pause):
            output, stopped = self.feed()
        self.assertIsNone(stopped)
        self.assertIn("end of recording, the plant starts its next cycle", output)
        self.assertIn("Stopped by you: 3 seconds of plant life sent.", output)
        self.assertEqual(2 + 3 + 2, len(self.tenant.measurements))

    def test_speed_sets_the_pace(self):
        self.create_the_devices()
        pauses = []
        with mock.patch.object(feed_measurements.time, "sleep", pauses.append):
            output, stopped = fake_tenant.run_script(
                feed_measurements.main, [self.plant, "--speed", "4", "--once"],
                self.settings, self.absent)
        self.assertIsNone(stopped)
        self.assertEqual(2, len(pauses))
        for seconds in pauses:
            self.assertGreater(seconds, 0.0)
            self.assertLessEqual(seconds, 0.25)
        self.assertTrue(re.search(r"2 seconds of plant life, 4x speed", output), output)

    def test_an_unreadable_plant_file_is_reported(self):
        output, stopped = fake_tenant.run_script(
            feed_measurements.main, [os.path.join(self.folder.name, "missing.csv")],
            self.settings, self.absent)
        self.assertIn("Cannot read", stopped)
        self.assertEqual([], self.tenant.requests)


if __name__ == "__main__":
    unittest.main()
