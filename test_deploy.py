"""Tests of deploy.py against a stand-in Cumulocity tenant on 127.0.0.1. Run from the project folder:

    python3 -m unittest test_deploy -v

No real tenant is involved. The stand-in keeps applications, versions, binaries,
subscriptions and tenant options in memory and answers the Administration API the
way a tenant does, including the refusals a tenant gives.
"""

import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy  # noqa: E402

TENANT = "t100"
USER, PASSWORD = "admin", "secret"


def package(path, kind, name, version, context_path=None, content=b"x" * 64):
    """A minimal package of the given kind: the manifest plus the file that makes it that kind;
    `content` is that file's content, so that two builds of one version can differ."""
    manifest = {"name": name, "version": version}
    if kind == "application":
        manifest.update({"contextPath": context_path or name.lower(), "key": name.lower() + "-key",
                         "icon": {"url": "url('/apps/%s/favicon.ico')" % (context_path or name.lower())}})
    else:
        manifest.update({"isolation": "PER_TENANT", "requiredRoles": []})
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("cumulocity.json", json.dumps(manifest))
        archive.writestr("index.html" if kind == "application" else "image.tar", content)
    return path


class StandInAdministration:
    """The Administration API of a tenant: applications owned by the tenant, their versions and
    binaries, the tenant's subscriptions, its tenant options, and the health of its microservices."""

    def __init__(self):
        self.applications = {}        # id -> application
        self.versions = {}            # id -> [version names]
        self.version_manifests = {}   # binary id -> cumulocity.json of the uploaded version
        self.uploaded_binaries = []   # binary ids in upload order
        self.binaries = {}            # id -> [versions uploaded, in order]
        self.registry = {}            # id -> {version: image bytes}, as the platform's image registry
        self.subscribed = set()       # application ids
        self.options = {"driftmind/credentials.apikey": "k", "driftmind/apiurl": "u"}
        self.healthy_after = 0        # health polls before a microservice answers 200
        self.polls = 0
        self.permissions = {"manage", "subscribe"}
        self.hosting = True
        self.requests = []
        self.next_id = 100
        tenant = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                tenant.handle(self)

            def do_POST(self):
                tenant.handle(self)

            def do_PUT(self):
                tenant.handle(self)

            def do_DELETE(self):
                tenant.handle(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handle(self, request):
        path = request.path.split("?")[0]
        length = int(request.headers.get("Content-Length") or 0)
        body = request.rfile.read(length) if length else b""
        self.requests.append((request.command, path))
        self.answer(request, *self.route(request.command, path, body, request.headers))

    def route(self, method, path, body, headers):
        auth = headers.get("Authorization", "")
        if auth != "Basic " + __import__("base64").b64encode(("%s:%s" % (USER, PASSWORD)).encode()).decode():
            return 401, {"error": "security/Unauthorized"}
        if method == "GET" and path == "/tenant/currentTenant":
            return 200, {"name": TENANT}
        if method == "GET" and path == "/application/applicationsByOwner/%s" % TENANT:
            if "manage" not in self.permissions:
                return 403, {"error": "security/Forbidden"}
            return 200, {"applications": list(self.applications.values())}
        if method == "POST" and path == "/application/applications":
            if "manage" not in self.permissions:
                return 403, {"error": "security/Forbidden"}
            application = json.loads(body)
            application["id"] = str(self.next_id)
            self.next_id += 1
            self.applications[application["id"]] = application
            return 201, application
        m = re.fullmatch(r"/application/applications/(\d+)/versions", path)
        if m and method == "POST":
            version = json.loads(self.part(body, headers, "applicationVersion").decode())
            if version["version"] in self.versions.get(m.group(1), []):
                return 409, {"error": "application/Conflict", "message": "Version already exists"}
            self.versions.setdefault(m.group(1), []).append(version["version"])
            binary_id = "bin%d" % self.next_id
            self.next_id += 1
            with zipfile.ZipFile(io.BytesIO(self.part(body, headers, "applicationBinary"))) as archive:
                self.version_manifests[binary_id] = json.loads(archive.read("cumulocity.json"))
            self.uploaded_binaries.append(binary_id)
            return 201, {"version": version["version"], "binaryId": binary_id, "tags": version["tags"]}
        m = re.fullmatch(r"/application/applications/(\d+)", path)
        if m and method == "PUT":
            application = self.applications.get(m.group(1))
            if not application:
                return 404, {"error": "application/Not Found"}
            change = json.loads(body)
            if "activeVersionId" in change:
                # Like the platform: activating a version copies the manifest of its zip into the
                # application record (everything but the fields the record itself carries).
                manifest = self.version_manifests.get(change["activeVersionId"])
                if manifest is None:
                    return 422, {"error": "application/Unprocessable Entity", "message": "Unknown binary"}
                application["manifest"] = {k: v for k, v in manifest.items() if k not in ("name", "key", "contextPath")}
            application.update(change)
            return 200, application
        m = re.fullmatch(r"/application/applications/(\d+)/binaries", path)
        if m and method == "POST":
            if not self.hosting:
                return 422, {"error": "application/Unprocessable Entity", "message": "Microservice hosting is not enabled"}
            # Like the platform's registry: one image per version; the same version with other
            # binaries is refused, the same binaries again are accepted.
            package = self.part(body, headers, "file")
            with zipfile.ZipFile(io.BytesIO(package)) as archive:
                version = json.loads(archive.read("cumulocity.json"))["version"]
                image = archive.read("image.tar")
            images = self.registry.setdefault(m.group(1), {})
            if version in images and images[version] != image:
                return 422, {"error": "application/Unprocessable Entity",
                             "message": "Microservice image 't100/%s' with the version '%s' is already present in registry "
                                        "but contains different binaries." % (self.applications[m.group(1)]["name"], version)}
            images[version] = image
            self.binaries.setdefault(m.group(1), []).append(version)
            return 201, {"id": "b1"}
        m = re.fullmatch(r"/tenant/tenants/%s/applications" % TENANT, path)
        if m and method == "POST":
            if "subscribe" not in self.permissions:
                return 403, {"error": "security/Forbidden"}
            application_id = json.loads(body)["application"]["id"]
            if application_id in self.subscribed:
                return 409, {"error": "application/Conflict", "message": "already subscribed"}
            self.subscribed.add(application_id)
            return 201, {}
        m = re.fullmatch(r"/tenant/tenants/%s/applications/(\d+)" % TENANT, path)
        if m and method == "DELETE":
            self.subscribed.discard(m.group(1))
            return 204, {}
        m = re.fullmatch(r"/application/applications/(\d+)", path)
        if m and method == "DELETE":
            return (204, {}) if self.applications.pop(m.group(1), None) else (404, {})
        m = re.fullmatch(r"/service/([a-z0-9-]+)/health", path)
        if m and method == "GET":
            self.polls += 1
            return (200, {"status": "UP"}) if self.polls > self.healthy_after else (502, {})
        m = re.fullmatch(r"/tenant/options/([^/]+)/([^/]+)", path)
        if m and method == "DELETE":
            return (204, {}) if self.options.pop(m.group(1) + "/" + m.group(2), None) else (404, {})
        return 404, {"error": "stand-in/Not Found", "message": "%s %s" % (method, path)}

    @staticmethod
    def part(body, headers, name):
        """One part of a multipart body."""
        boundary = headers["Content-Type"].split("boundary=")[1].encode()
        for piece in body.split(b"--" + boundary):
            if ('name="%s"' % name).encode() in piece:
                return piece.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
        raise AssertionError("no part named " + name)

    def answer(self, request, status, body):
        payload = json.dumps(body).encode()
        request.send_response(status)
        request.send_header("Content-Type", "application/json")
        request.send_header("Content-Length", str(len(payload)))
        request.end_headers()
        request.wfile.write(payload)


class DeployTest(unittest.TestCase):

    def setUp(self):
        self.tenant = StandInAdministration()
        self.addCleanup(self.tenant.close)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app_zip = package(os.path.join(self.folder.name, "driftmind.zip"), "application", "DriftMind", "0.1.0", "driftmind")
        self.ms_zip = package(os.path.join(self.folder.name, "driftmind-cumulocity-0.1.0.zip"), "microservice", "driftmind-cumulocity", "0.1.0")
        self.said = []
        for name in ("C8Y_BASEURL", "C8Y_USER", "C8Y_PASSWORD", "C8Y_TENANT"):
            os.environ.pop(name, None)
        os.environ.update({"C8Y_BASEURL": self.tenant.url, "C8Y_USER": USER, "C8Y_PASSWORD": PASSWORD})
        deploy.ENV_FILE = os.path.join(self.folder.name, "no-such.env")
        deploy.HEALTH_TIMEOUT_SECONDS = 5

    def run_deploy(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            code = deploy.main(list(arguments))
        finally:
            sys.stdout, sys.stderr = old
        return code, out.getvalue(), err.getvalue()

    def applications_named(self, name):
        return [a for a in self.tenant.applications.values() if a["name"] == name]

    # -- fresh install ---------------------------------------------------------

    def test_a_fresh_tenant_gets_both_packages_installed(self):
        code, out, err = self.run_deploy("--app", self.app_zip, "--microservice", self.ms_zip)

        self.assertEqual(0, code, err)
        app = self.applications_named("DriftMind")[0]
        self.assertEqual(("HOSTED", "driftmind", "driftmind-key"), (app["type"], app["contextPath"], app["key"]))
        self.assertEqual(["0.1.0"], self.tenant.versions[app["id"]])
        self.assertEqual(self.tenant.uploaded_binaries[-1], app["activeVersionId"], "the uploaded binary is the active one")
        self.assertEqual("url('/apps/driftmind/favicon.ico')", app["manifest"]["icon"]["url"],
                         "the manifest, and with it the icon, reaches the application record")
        microservice = self.applications_named("driftmind-cumulocity")[0]
        self.assertEqual("MICROSERVICE", microservice["type"])
        self.assertEqual(["0.1.0"], self.tenant.binaries[microservice["id"]])
        self.assertIn(microservice["id"], self.tenant.subscribed)
        self.assertIn("Microservice is running.", out)
        self.assertIn("/apps/driftmind/", out)

    def test_the_microservice_is_waited_for_until_it_answers(self):
        self.tenant.healthy_after = 2
        deploy.HEALTH_TIMEOUT_SECONDS = 30
        import deploy as module
        original = module.wait_until_healthy

        def quick(call, context_path, say, timeout=30, pause=0.01):
            return original(call, context_path, say, timeout, pause)
        module.wait_until_healthy = quick
        self.addCleanup(setattr, module, "wait_until_healthy", original)

        code, out, err = self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)

        self.assertEqual(0, code, err)
        self.assertEqual(3, self.tenant.polls)

    # -- update ----------------------------------------------------------------

    def test_running_again_updates_in_place(self):
        self.run_deploy("--app", self.app_zip, "--microservice", self.ms_zip)
        newer = package(os.path.join(self.folder.name, "driftmind-next.zip"), "application", "DriftMind", "0.2.0", "driftmind")

        code, out, err = self.run_deploy("--app", newer, "--microservice", self.ms_zip)

        self.assertEqual(0, code, err)
        self.assertEqual(1, len(self.applications_named("DriftMind")), "no second application")
        self.assertEqual(1, len(self.applications_named("driftmind-cumulocity")))
        app = self.applications_named("DriftMind")[0]
        self.assertEqual(["0.1.0", "0.2.0"], self.tenant.versions[app["id"]])
        self.assertEqual("0.2.0", self.tenant.version_manifests[app["activeVersionId"]]["version"],
                         "the new version is the active one")
        self.assertEqual("0.2.0", app["manifest"]["version"], "and the record carries its manifest")
        self.assertIn("Tenant was already subscribed.", out)

    def test_the_same_version_again_gets_a_build_suffix_instead_of_a_refusal(self):
        self.run_deploy("--only", "application", "--app", self.app_zip)

        code, out, err = self.run_deploy("--only", "application", "--app", self.app_zip)

        self.assertEqual(0, code, err)
        app = self.applications_named("DriftMind")[0]
        versions = self.tenant.versions[app["id"]]
        self.assertEqual("0.1.0", versions[0])
        self.assertRegex(versions[1], r"^0\.1\.0\+\d{14}$")
        self.assertEqual(self.tenant.uploaded_binaries[-1], app["activeVersionId"], "the re-upload is the active one")


    def test_a_changed_microservice_under_the_same_version_is_uploaded_with_a_build_suffix(self):
        self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)
        rebuilt = package(os.path.join(self.folder.name, "driftmind-cumulocity-0.1.0.zip"), "microservice",
                          "driftmind-cumulocity", "0.1.0", content=b"y" * 64)

        code, out, err = self.run_deploy("--only", "microservice", "--microservice", rebuilt)

        self.assertEqual(0, code, err)
        self.assertIn("already in the registry of the tenant with other binaries", out)
        microservice = self.applications_named("driftmind-cumulocity")[0]
        versions = self.tenant.binaries[microservice["id"]]
        self.assertEqual("0.1.0", versions[0])
        self.assertRegex(versions[1], r"^0\.1\.0-\d{14}$")
        self.assertEqual(b"y" * 64, self.tenant.registry[microservice["id"]][versions[1]], "the new image is the one uploaded")
        self.assertIn("Microservice is running.", out)

    def test_the_same_microservice_package_again_is_simply_uploaded_again(self):
        self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)

        code, out, err = self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)

        self.assertEqual(0, code, err)
        self.assertNotIn("other binaries", out)
        self.assertEqual(["0.1.0", "0.1.0"], self.tenant.binaries[self.applications_named("driftmind-cumulocity")[0]["id"]])

    def test_the_rewritten_package_differs_only_in_its_version(self):
        with open(self.ms_zip, "rb") as fh:
            original = fh.read()

        rewritten = deploy.with_version(original, "0.1.0-20261109120000")

        with zipfile.ZipFile(io.BytesIO(rewritten)) as archive:
            self.assertEqual(["cumulocity.json", "image.tar"], sorted(archive.namelist()))
            manifest = json.loads(archive.read("cumulocity.json"))
            self.assertEqual("0.1.0-20261109120000", manifest["version"])
            self.assertEqual("driftmind-cumulocity", manifest["name"])
            self.assertEqual(b"x" * 64, archive.read("image.tar"))

    # -- refusals and mistakes ------------------------------------------------------

    def test_a_user_without_the_permissions_is_told_which_ones(self):
        self.tenant.permissions = set()

        code, out, err = self.run_deploy("--app", self.app_zip, "--microservice", self.ms_zip)

        self.assertEqual(1, code)
        self.assertIn("manage applications", err)
        self.assertEqual({}, self.tenant.applications)

    def test_a_tenant_without_microservice_hosting_is_told_so(self):
        self.tenant.hosting = False

        code, out, err = self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)

        self.assertEqual(1, code)
        self.assertIn("microservice hosting", err)
        self.assertEqual(set(), self.tenant.subscribed)

    def test_a_wrong_login_is_reported_before_anything_is_touched(self):
        os.environ["C8Y_PASSWORD"] = "wrong"

        code, out, err = self.run_deploy("--app", self.app_zip, "--microservice", self.ms_zip)

        self.assertEqual(1, code)
        self.assertIn("refused the login", err)
        self.assertEqual([("GET", "/tenant/currentTenant")], self.tenant.requests)

    def test_missing_settings_are_named(self):
        del os.environ["C8Y_BASEURL"]

        code, out, err = self.run_deploy()

        self.assertEqual(1, code)
        self.assertIn("C8Y_BASEURL", err)

    def test_the_wrong_kind_of_package_is_refused(self):
        code, out, err = self.run_deploy("--app", self.ms_zip, "--microservice", self.app_zip)

        self.assertEqual(1, code)
        self.assertIn("not a web application package", err)
        self.assertEqual({}, self.tenant.applications)

    def test_a_missing_package_is_reported_with_the_pattern_looked_for(self):
        code, out, err = self.run_deploy("--only", "application", "--app", os.path.join(self.folder.name, "nothing.zip"))

        self.assertEqual(1, code)
        self.assertIn("does not exist", err)

    def test_a_microservice_that_never_starts_is_reported_with_where_to_look(self):
        self.tenant.healthy_after = 10 ** 6
        import deploy as module
        original = module.wait_until_healthy
        module.wait_until_healthy = lambda call, context_path, say, timeout=0.2, pause=0.05: original(call, context_path, say, timeout, pause)
        self.addCleanup(setattr, module, "wait_until_healthy", original)

        code, out, err = self.run_deploy("--only", "microservice", "--microservice", self.ms_zip)

        self.assertEqual(1, code)
        self.assertIn("Ecosystem > Microservices", err)

    # -- dry run and uninstall --------------------------------------------------------

    def test_a_dry_run_says_what_it_would_do_and_changes_nothing(self):
        code, out, err = self.run_deploy("--dry-run", "--app", self.app_zip, "--microservice", self.ms_zip)

        self.assertEqual(0, code, err)
        self.assertIn("Would create the application 'DriftMind' 0.1.0", out)
        self.assertIn("Would create the microservice 'driftmind-cumulocity' 0.1.0", out)
        self.assertEqual({}, self.tenant.applications)
        self.assertEqual([], [r for r in self.tenant.requests if r[0] != "GET"])

    def test_uninstall_removes_both_packages_and_the_stored_settings(self):
        self.run_deploy("--app", self.app_zip, "--microservice", self.ms_zip)

        code, out, err = self.run_deploy("--uninstall")

        self.assertEqual(0, code, err)
        self.assertEqual({}, self.tenant.applications)
        self.assertEqual(set(), self.tenant.subscribed)
        self.assertEqual({}, self.tenant.options)
        self.assertIn("Stored setting credentials.apikey removed.", out)

    def test_uninstall_on_a_tenant_without_driftmind_does_nothing_harmful(self):
        other = {"id": "5", "name": "Other", "type": "HOSTED"}
        self.tenant.applications["5"] = other
        self.tenant.options = {}

        code, out, err = self.run_deploy("--uninstall")

        self.assertEqual(0, code, err)
        self.assertEqual({"5": other}, self.tenant.applications)

    # -- finding the packages next to the script --------------------------------------

    def test_packages_are_found_next_to_the_script_and_told_apart(self):
        app = deploy.find_package(deploy.APPLICATION_PATTERN, "application", folders=[self.folder.name])
        microservice = deploy.find_package(deploy.MICROSERVICE_PATTERN, "microservice", folders=[self.folder.name])

        self.assertEqual(self.app_zip, app)
        self.assertEqual(self.ms_zip, microservice)

    def test_the_microservice_package_is_never_taken_for_the_application(self):
        os.remove(self.app_zip)

        with self.assertRaises(deploy.DeploymentError) as refusal:
            deploy.find_package(deploy.APPLICATION_PATTERN, "application", folders=[self.folder.name])
        self.assertIn("--application", str(refusal.exception))


if __name__ == "__main__":
    unittest.main()
