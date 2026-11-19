"""Tests for create_devices.py. Run from the project folder:

    python3 -m unittest discover -s demo -v

Nothing here talks to a real tenant: the unit tests script the tenant's
answers, and the end-to-end tests run the script against an in-memory
stand-in served on 127.0.0.1 (fake_tenant.py).
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import create_devices  # noqa: E402
import fake_tenant  # noqa: E402
from fake_tenant import PLANT, FakeTenant, write_file  # noqa: E402


class ScriptedTenant:
    """Stands in for the function connect() returns: answers each request
    from a table and records what was asked."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def __call__(self, method, path, body=None, content_type=None):
        self.requests.append((method, path, body, content_type))
        status, reply, headers = self.answers[(method, path)]
        return status, reply, headers


class ReadDevicesTest(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_devices_come_in_order_of_first_appearance_with_their_class(self):
        devices = create_devices.read_devices(write_file(self.folder.name, "plant.csv", PLANT))
        self.assertEqual([("DP-1", "pump"), ("BP-1", "booster"), ("DP-2", "pump")],
                         [(device_id, device_class) for device_id, device_class, _ in devices])

    def test_a_device_gets_only_the_variables_it_has_values_for(self):
        devices = create_devices.read_devices(write_file(self.folder.name, "plant.csv", PLANT))
        variables = {device_id: names for device_id, _, names in devices}
        self.assertEqual(["flow_rate", "current"], variables["DP-1"])
        self.assertEqual(["flow_rate", "current", "pressure"], variables["BP-1"])
        self.assertEqual(["flow_rate"], variables["DP-2"])

    def test_a_device_with_two_classes_is_rejected(self):
        path = write_file(self.folder.name, "plant.csv",
                          "device_id,device_class,flow_rate\nDP-1,pump,1\nDP-1,booster,2\n")
        with self.assertRaisesRegex(ValueError, "DP-1 appears as both pump and booster"):
            create_devices.read_devices(path)

    def test_a_file_without_the_two_identifying_columns_is_rejected(self):
        path = write_file(self.folder.name, "plant.csv", "id,flow_rate\nDP-1,1\n")
        with self.assertRaisesRegex(ValueError, "device_id and a device_class column"):
            create_devices.read_devices(path)


class EnsureDeviceTest(unittest.TestCase):

    LOOKUP = ("GET", "/identity/externalIds/c8y_Serial/DP-47")
    CREATE = ("POST", "/inventory/managedObjects")
    REGISTER = ("POST", "/identity/globalIds/4711/externalIds")
    REMOVE = ("DELETE", "/inventory/managedObjects/4711")

    def test_an_existing_device_is_found_and_nothing_is_created(self):
        tenant = ScriptedTenant({
            self.LOOKUP: (200, {"externalId": "DP-47", "managedObject": {"id": "4711"}}, {}),
        })
        self.assertEqual(("4711", False), create_devices.ensure_device(tenant, "DP-47", "pump"))
        self.assertEqual([self.LOOKUP], [request[:2] for request in tenant.requests])

    def test_a_new_device_is_created_as_a_device_and_gets_its_external_id(self):
        tenant = ScriptedTenant({
            self.LOOKUP: (404, {}, {}),
            self.CREATE: (201, {"id": "4711"}, {}),
            self.REGISTER: (201, {}, {}),
        })
        self.assertEqual(("4711", True), create_devices.ensure_device(tenant, "DP-47", "pump"))
        self.assertEqual([
            self.LOOKUP + (None, None),
            self.CREATE + ({"name": "DP-47", "type": "pump", "c8y_IsDevice": {},
                            "c8y_RequiredAvailability": {"responseInterval": 1}},
                           "application/vnd.com.nsn.cumulocity.managedobject+json"),
            self.REGISTER + ({"externalId": "DP-47", "type": "c8y_Serial"},
                             "application/vnd.com.nsn.cumulocity.externalid+json"),
        ], tenant.requests)

    def test_the_id_is_taken_from_the_location_header_when_the_body_is_empty(self):
        tenant = ScriptedTenant({
            self.LOOKUP: (404, {}, {}),
            self.CREATE: (201, {}, {"Location": "https://t.example/inventory/managedObjects/4711"}),
            self.REGISTER: (201, {}, {}),
        })
        self.assertEqual(("4711", True), create_devices.ensure_device(tenant, "DP-47", "pump"))

    def test_a_created_device_without_an_id_is_reported(self):
        tenant = ScriptedTenant({self.LOOKUP: (404, {}, {}), self.CREATE: (201, {}, {})})
        with self.assertRaisesRegex(create_devices.TenantError, "did not return its id"):
            create_devices.ensure_device(tenant, "DP-47", "pump")

    def test_a_failed_external_id_removes_the_device_again(self):
        tenant = ScriptedTenant({
            self.LOOKUP: (404, {}, {}),
            self.CREATE: (201, {"id": "4711"}, {}),
            self.REGISTER: (409, {"message": "Identity already bound"}, {}),
            self.REMOVE: (204, {}, {}),
        })
        with self.assertRaisesRegex(create_devices.TenantError,
                                    "external id of DP-47 failed: 409 Identity already bound"):
            create_devices.ensure_device(tenant, "DP-47", "pump")
        self.assertEqual(self.REMOVE, tenant.requests[-1][:2])

    def test_a_failed_lookup_creates_nothing(self):
        tenant = ScriptedTenant({self.LOOKUP: (403, {"message": "Access is denied"}, {})})
        with self.assertRaisesRegex(create_devices.TenantError,
                                    "looking up DP-47 failed: 403 Access is denied"):
            create_devices.ensure_device(tenant, "DP-47", "pump")
        self.assertEqual([self.LOOKUP], [request[:2] for request in tenant.requests])

    def test_a_refused_creation_is_reported_and_registers_nothing(self):
        tenant = ScriptedTenant({
            self.LOOKUP: (404, {}, {}),
            self.CREATE: (403, {"message": "Access is denied"}, {}),
        })
        with self.assertRaisesRegex(create_devices.TenantError,
                                    "creating DP-47 failed: 403 Access is denied"):
            create_devices.ensure_device(tenant, "DP-47", "pump")
        self.assertEqual([self.LOOKUP, self.CREATE], [request[:2] for request in tenant.requests])

    def test_a_device_id_is_escaped_in_the_lookup_address(self):
        lookup = ("GET", "/identity/externalIds/c8y_Serial/P%201%2FA")
        tenant = ScriptedTenant({lookup: (200, {"managedObject": {"id": "9"}}, {})})
        self.assertEqual(("9", False), create_devices.ensure_device(tenant, "P 1/A", "pump"))


class EnvFileTest(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_values_are_read_and_the_environment_wins_over_the_file(self):
        path = write_file(self.folder.name, ".env", "\n".join([
            "# tenant settings",
            "",
            "C8Y_BASEURL=https://plant.example",
            "export C8Y_USER = admin",
            'C8Y_PASSWORD="se=cret"',
            "not a setting",
        ]))
        with mock.patch.dict(os.environ, {"C8Y_BASEURL": "https://already.set"}, clear=True):
            create_devices.load_env_file(path)
            self.assertEqual({"C8Y_BASEURL": "https://already.set", "C8Y_USER": "admin",
                              "C8Y_PASSWORD": "se=cret"}, dict(os.environ))

    def test_a_missing_file_changes_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            create_devices.load_env_file(os.path.join(self.folder.name, "absent"))
            self.assertEqual({}, dict(os.environ))


class AgainstFakeTenantTest(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.plant = write_file(self.folder.name, "plant.csv", PLANT)
        self.tenant = FakeTenant()
        self.addCleanup(self.tenant.close)
        self.settings = {"C8Y_BASEURL": self.tenant.url, "C8Y_USER": "admin",
                         "C8Y_PASSWORD": "secret"}

    def run_script(self, arguments, settings, env_file=None):
        """Runs the script with exactly these C8Y settings and no .env
        file unless one is given. Returns (printed output, exit message)."""
        return fake_tenant.run_script(
            create_devices.main, arguments, settings,
            env_file or os.path.join(self.folder.name, "absent"))

    def test_first_run_creates_every_device_and_a_second_run_creates_none(self):
        output, stopped = self.run_script([self.plant], self.settings)
        self.assertIsNone(stopped)
        self.assertIn("(tenant t4711, user admin)", output)
        self.assertIn("Done: 3 created, 0 already there.", output)
        tracked = {"c8y_RequiredAvailability": {"responseInterval": 1}}
        self.assertEqual(
            [dict({"name": "DP-1", "type": "pump", "c8y_IsDevice": {}}, **tracked),
             dict({"name": "BP-1", "type": "booster", "c8y_IsDevice": {}}, **tracked),
             dict({"name": "DP-2", "type": "pump", "c8y_IsDevice": {}}, **tracked)],
            list(self.tenant.objects.values()))
        self.assertEqual(list(self.tenant.objects), [
            self.tenant.external_ids[device_id] for device_id in ("DP-1", "BP-1", "DP-2")])

        output, stopped = self.run_script([self.plant], self.settings)
        self.assertIsNone(stopped)
        self.assertIn("Done: 0 created, 3 already there.", output)
        self.assertEqual(3, len(self.tenant.objects))

    def test_the_printed_id_is_the_one_the_tenant_assigned(self):
        output, _ = self.run_script([self.plant], self.settings)
        for device_id, object_id in self.tenant.external_ids.items():
            line = next(line for line in output.splitlines()
                        if line.split()[:1] == [device_id] and "created" in line)
            self.assertTrue(line.endswith("id " + object_id), line)

    def test_requests_carry_the_content_types_the_tenant_expects(self):
        self.run_script([self.plant], self.settings)
        sent = {(method, path.rsplit("/", 1)[-1]): content_type
                for method, path, content_type in self.tenant.requests if method == "POST"}
        self.assertEqual("application/vnd.com.nsn.cumulocity.managedobject+json",
                         sent[("POST", "managedObjects")])
        self.assertEqual("application/vnd.com.nsn.cumulocity.externalid+json",
                         sent[("POST", "externalIds")])

    def test_a_wrong_password_stops_before_anything_is_created(self):
        output, stopped = self.run_script([self.plant], dict(self.settings, C8Y_PASSWORD="wrong"))
        self.assertIn("rejected the login (401)", stopped)
        self.assertEqual({}, self.tenant.objects)
        self.assertEqual([("GET", "/tenant/currentTenant", None)], self.tenant.requests)

    def test_the_tenant_id_becomes_part_of_the_login_when_given(self):
        tenant = FakeTenant(login="t4711/admin:secret")
        self.addCleanup(tenant.close)
        settings = dict(self.settings, C8Y_BASEURL=tenant.url, C8Y_TENANT="t4711")
        output, stopped = self.run_script([self.plant], settings)
        self.assertIsNone(stopped)
        self.assertIn("Done: 3 created, 0 already there.", output)

    def test_a_dry_run_lists_the_devices_and_sends_nothing(self):
        output, stopped = self.run_script([self.plant, "--dry-run"], self.settings)
        self.assertIsNone(stopped)
        self.assertIn("3 devices", output)
        self.assertIn("BP-1     booster    flow_rate, current, pressure", output)
        self.assertIn("Dry run: nothing was sent to the tenant.", output)
        self.assertEqual([], self.tenant.requests)

    def test_missing_settings_stop_with_a_message(self):
        output, stopped = self.run_script([self.plant], {"C8Y_BASEURL": self.tenant.url})
        self.assertIn("Set C8Y_BASEURL, C8Y_USER and C8Y_PASSWORD first", stopped)
        self.assertEqual([], self.tenant.requests)

    def test_settings_can_come_from_the_env_file(self):
        env_file = write_file(self.folder.name, ".env", "\n".join(
            "%s=%s" % setting for setting in self.settings.items()))
        output, stopped = self.run_script([self.plant], {}, env_file=env_file)
        self.assertIsNone(stopped)
        self.assertIn("Done: 3 created, 0 already there.", output)

    def test_a_refused_external_id_leaves_no_device_behind(self):
        self.tenant.refuse_external_ids = True
        output, stopped = self.run_script([self.plant], self.settings)
        self.assertIn("Stopped after creating 0: registering the external id of DP-1 failed: "
                      "409 Identity already bound", stopped)
        self.assertEqual({}, self.tenant.objects)

    def test_an_unreachable_tenant_is_reported(self):
        self.tenant.close()
        output, stopped = self.run_script([self.plant], self.settings)
        self.assertIn("cannot reach " + self.tenant.url, stopped)

    def test_an_unreadable_plant_file_is_reported(self):
        output, stopped = self.run_script(
            [os.path.join(self.folder.name, "missing.csv")], self.settings)
        self.assertIn("Cannot read", stopped)
        self.assertEqual([], self.tenant.requests)


if __name__ == "__main__":
    unittest.main()
