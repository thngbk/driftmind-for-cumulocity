#!/usr/bin/env python3
"""Install, update or remove DriftMind in a Cumulocity tenant.

DriftMind for Cumulocity is two packages: the DriftMind application (the entry
in the application switcher) and the DriftMind microservice (the part that
runs in the tenant). This script uploads both through the Cumulocity API, so
that nothing has to be clicked together in the Administration application,
and running it again brings an installed tenant up to date.

    python3 deploy.py                       # install or update both packages found next to the script
    python3 deploy.py --app driftmind.zip --microservice driftmind-cumulocity-1.0.0.zip
    python3 deploy.py --only application    # or --only microservice
    python3 deploy.py --dry-run             # say what would be done, change nothing
    python3 deploy.py --uninstall           # remove both packages and the stored DriftMind settings

The tenant login comes from the environment or from a .env file next to this
script: C8Y_BASEURL (https://<tenant>.<region>.cumulocity.com), C8Y_USER,
C8Y_PASSWORD and, only for logins that need the "tenant/user" form, C8Y_TENANT.
The user needs the permissions to manage applications and to subscribe the
tenant to them (a tenant administrator has both), and the tenant needs
microservice hosting.

Standard library only.
"""

import argparse
import base64
import fnmatch
import glob
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(HERE, ".env")
APPLICATION_JSON = "application/vnd.com.nsn.cumulocity.application+json"
APPLICATION_REFERENCE_JSON = "application/vnd.com.nsn.cumulocity.applicationreference+json"
SETTINGS_CATEGORY = "driftmind"
SETTINGS_KEYS = ("credentials.apikey", "apiurl")
HEALTH_TIMEOUT_SECONDS = 300


class DeploymentError(Exception):
    """Something the user has to fix; the message says what."""


# -- settings and connection --------------------------------------------------

def load_env_file(path):
    """Put the KEY=value lines of a .env file into the environment, without overriding it."""
    if not os.path.isfile(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def connect(base_url, user, password, tenant=""):
    """A function call(method, path, body=None, content_type=None) -> (status, json or {}, headers)."""
    base_url = base_url.rstrip("/")
    login = ("%s/%s" % (tenant, user)) if tenant else user
    auth = base64.b64encode(("%s:%s" % (login, password)).encode()).decode()

    def call(method, path, body=None, content_type=None):
        data = None
        headers = {"Authorization": "Basic " + auth, "Accept": "application/json"}
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            headers["Content-Type"] = content_type or "application/json"
        request = urllib.request.Request(base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                return response.status, parse(response.read()), response.headers
        except urllib.error.HTTPError as error:
            return error.code, parse(error.read()), error.headers
        except (urllib.error.URLError, OSError) as error:
            raise DeploymentError("%s cannot be reached: %s" % (base_url, getattr(error, "reason", error)))

    return call


def parse(raw):
    try:
        body = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return body if isinstance(body, dict) else {"items": body}


def explain(status, body):
    """One line for an answer that was not expected."""
    reason = body.get("message") or body.get("error") or ""
    return ("%s %s" % (status, reason)).strip()


def multipart(fields, files):
    """A multipart/form-data body: (content type, bytes). `fields` maps names to text,
    `files` maps names to (file name, bytes)."""
    boundary = "----driftmind-" + uuid.uuid4().hex
    out = io.BytesIO()
    for name, value in fields.items():
        out.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                   % (boundary, name, value)).encode())
    for name, (file_name, payload) in files.items():
        out.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                   "Content-Type: application/zip\r\n\r\n" % (boundary, name, file_name)).encode())
        out.write(payload)
        out.write(b"\r\n")
    out.write(("--%s--\r\n" % boundary).encode())
    return "multipart/form-data; boundary=" + boundary, out.getvalue()


def sign_in():
    """The call function and a description of the tenant; exits with advice when the login is not usable."""
    load_env_file(ENV_FILE)
    base_url = os.environ.get("C8Y_BASEURL", "").strip()
    user = os.environ.get("C8Y_USER", "").strip()
    password = os.environ.get("C8Y_PASSWORD", "")
    tenant = os.environ.get("C8Y_TENANT", "").strip()
    missing = [name for name, value in (("C8Y_BASEURL", base_url), ("C8Y_USER", user), ("C8Y_PASSWORD", password)) if not value]
    if missing:
        raise DeploymentError("Set %s in the environment or in %s." % (", ".join(missing), ENV_FILE))
    call = connect(base_url, user, password, tenant)
    status, body, _ = call("GET", "/tenant/currentTenant")
    if status == 401:
        raise DeploymentError("The tenant refused the login of %s. Check C8Y_USER and C8Y_PASSWORD "
                              "(and C8Y_TENANT for a login in the tenant/user form)." % user)
    if status != 200 or not body.get("name"):
        raise DeploymentError("Unexpected answer from %s: %s" % (base_url, explain(status, body)))
    return call, body["name"], "%s (tenant %s, user %s)" % (base_url, body["name"], user)


# -- the packages --------------------------------------------------------------

def read_manifest(zip_path, kind):
    """The cumulocity.json of a package, checked to be the kind of package expected."""
    if not os.path.isfile(zip_path):
        raise DeploymentError("%s does not exist." % zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        if "cumulocity.json" not in names:
            raise DeploymentError("%s has no cumulocity.json in its root; it is not a Cumulocity package." % zip_path)
        manifest = json.loads(archive.read("cumulocity.json"))
        if kind == "application" and "index.html" not in names:
            raise DeploymentError("%s has no index.html in its root; it is not a web application package." % zip_path)
        if kind == "microservice" and "image.tar" not in names:
            raise DeploymentError("%s has no image.tar; it is not a microservice package." % zip_path)
    for field in ("name", "version") + (("contextPath", "key") if kind == "application" else ()):
        if not manifest.get(field):
            raise DeploymentError("%s: cumulocity.json has no %s." % (zip_path, field))
    return manifest


MICROSERVICE_PATTERN = "driftmind-cumulocity-*.zip"
APPLICATION_PATTERN = "driftmind*.zip"


def find_package(pattern, label, folders=None):
    """The newest file matching a glob pattern next to the script, in its dist/ and target/ folders.
    The application pattern also matches microservice packages, which are left out."""
    candidates = []
    for folder in folders or (HERE, os.path.join(HERE, "webapp", "dist"), os.path.join(HERE, "target")):
        for path in glob.glob(os.path.join(folder, pattern)):
            if pattern != MICROSERVICE_PATTERN and fnmatch.fnmatch(os.path.basename(path), MICROSERVICE_PATTERN):
                continue
            candidates.append(path)
    candidates = sorted(set(candidates), key=os.path.getmtime, reverse=True)
    if not candidates:
        raise DeploymentError("No %s package found (looked for %s next to the script). Pass its path with --%s."
                              % (label, pattern, label))
    return candidates[0]


# -- what the tenant has -------------------------------------------------------

def owned_applications(call, tenant):
    status, body, _ = call("GET", "/application/applicationsByOwner/%s?pageSize=2000" % tenant)
    if status == 403:
        raise DeploymentError("Your user may not read the tenant's applications; it needs the permission to manage applications.")
    if status != 200:
        raise DeploymentError("The tenant's applications could not be listed: %s" % explain(status, body))
    return body.get("applications", [])


def find_application(applications, name, kind):
    for application in applications:
        if application.get("name") == name and application.get("type") == kind:
            return application
    return None


def refused(status, body, doing):
    """A DeploymentError that says what the tenant refused and what the user can do."""
    if status == 403:
        return DeploymentError("%s was refused (403). Your user needs the permissions to manage applications and to "
                               "subscribe the tenant to them; a tenant administrator has both." % doing)
    if status == 422 and "microservice" in doing.lower():
        return DeploymentError("%s was refused (%s). Check that microservice hosting is enabled for this tenant "
                               "(Administration > Ecosystem > Microservices must exist)." % (doing, explain(status, body)))
    return DeploymentError("%s failed: %s" % (doing, explain(status, body)))


# -- the web application --------------------------------------------------------

def deploy_application(call, tenant, zip_path, dry_run, say):
    manifest = read_manifest(zip_path, "application")
    name, version = manifest["name"], manifest["version"]
    existing = find_application(owned_applications(call, tenant), name, "HOSTED")
    if dry_run:
        say("Would %s the application '%s' %s from %s." % ("update" if existing else "create", name, version, zip_path))
        return
    if existing:
        application_id = str(existing["id"])
        say("Application '%s' exists (id %s); uploading version %s." % (name, application_id, version))
    else:
        status, body, _ = call("POST", "/application/applications", {
            "name": name, "key": manifest["key"], "contextPath": manifest["contextPath"],
            "type": "HOSTED", "resourcesUrl": "/"}, APPLICATION_JSON)
        if status != 201:
            raise refused(status, body, "Creating the application '%s'" % name)
        application_id = str(body["id"])
        say("Application '%s' created (id %s)." % (name, application_id))
    with open(zip_path, "rb") as fh:
        payload = fh.read()
    uploaded, binary_id = upload_version(call, application_id, version, os.path.basename(zip_path), payload)
    activate_version(call, application_id, binary_id)
    say("Version %s uploaded and active." % uploaded)


def upload_version(call, application_id, version, file_name, payload):
    """Uploads a version tagged 'latest', which makes it the one served, and returns its name and
    the id of its binary. A version that already exists gets a build suffix, since the platform
    refuses two versions with the same name."""
    attempt = version
    for _ in range(2):
        content_type, body = multipart(
            {"applicationVersion": json.dumps({"version": attempt, "tags": ["latest"]})},
            {"applicationBinary": (file_name, payload)})
        status, answer, _ = call("POST", "/application/applications/%s/versions" % application_id, body, content_type)
        if status == 201:
            return attempt, str(answer["binaryId"])
        if status == 409:
            attempt = "%s+%s" % (version, time.strftime("%Y%m%d%H%M%S"))
            continue
        raise refused(status, answer, "Uploading the application version %s" % attempt)
    raise DeploymentError("The platform refused version %s twice as already existing." % attempt)


def activate_version(call, application_id, binary_id):
    """Makes the uploaded binary the active version of the application, the way the Administration
    UI does after an upload. The 'latest' tag alone serves the files, but only this step makes the
    platform copy the manifest of the zip (icon, description, content security policy) into the
    application record, which is where the application switcher reads the icon from."""
    status, answer, _ = call("PUT", "/application/applications/%s" % application_id,
                             {"activeVersionId": binary_id}, APPLICATION_JSON)
    if status != 200:
        raise refused(status, answer, "Activating the uploaded version of the application")


# -- the microservice -------------------------------------------------------------

def deploy_microservice(call, tenant, zip_path, dry_run, say):
    manifest = read_manifest(zip_path, "microservice")
    name, version = manifest["name"], manifest["version"]
    context_path = manifest.get("contextPath") or name
    existing = find_application(owned_applications(call, tenant), name, "MICROSERVICE")
    if dry_run:
        say("Would %s the microservice '%s' %s from %s, subscribe the tenant and wait for it to start."
            % ("update" if existing else "create", name, version, zip_path))
        return
    if existing:
        application_id = str(existing["id"])
        say("Microservice '%s' exists (id %s); uploading version %s." % (name, application_id, version))
    else:
        status, body, _ = call("POST", "/application/applications", {
            "name": name, "key": name + "-application-key", "contextPath": context_path,
            "type": "MICROSERVICE"}, APPLICATION_JSON)
        if status != 201:
            raise refused(status, body, "Creating the microservice '%s'" % name)
        application_id = str(body["id"])
        say("Microservice '%s' created (id %s)." % (name, application_id))
    with open(zip_path, "rb") as fh:
        payload = fh.read()
    say("Uploading %s (%d MB); this takes a while." % (os.path.basename(zip_path), len(payload) // (1024 * 1024)))
    upload_microservice(call, application_id, version, os.path.basename(zip_path), payload, say)
    say("Package uploaded.")
    status, answer, _ = call("POST", "/tenant/tenants/%s/applications" % tenant,
                             {"application": {"id": application_id}}, APPLICATION_REFERENCE_JSON)
    if status == 201:
        say("Tenant subscribed to the microservice.")
    elif status == 409:
        say("Tenant was already subscribed.")
    else:
        raise refused(status, answer, "Subscribing the tenant to the microservice")
    wait_until_healthy(call, context_path, say)


def upload_microservice(call, application_id, version, file_name, payload, say):
    """Uploads the package. The platform keeps one image per version and refuses a second one with
    the same version but other binaries, so a changed package under an unchanged version is uploaded
    again as version-<build time>: the same way the application gets a build suffix."""
    content_type, body = multipart({}, {"file": (file_name, payload)})
    status, answer, _ = call("POST", "/application/applications/%s/binaries" % application_id, body, content_type)
    if status == 201:
        return version
    if status == 422 and "different binaries" in (answer.get("message") or ""):
        build = "%s-%s" % (version, time.strftime("%Y%m%d%H%M%S"))
        say("Version %s is already in the registry of the tenant with other binaries; uploading as %s." % (version, build))
        content_type, body = multipart({}, {"file": (file_name, with_version(payload, build))})
        status, answer, _ = call("POST", "/application/applications/%s/binaries" % application_id, body, content_type)
        if status == 201:
            return build
    raise refused(status, answer, "Uploading the microservice package")


def with_version(payload, version):
    """The same package with another version in its manifest."""
    rewritten = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(payload)) as source, zipfile.ZipFile(rewritten, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "cumulocity.json":
                manifest = json.loads(content)
                manifest["version"] = version
                content = json.dumps(manifest).encode()
            target.writestr(name, content)
    return rewritten.getvalue()


def wait_until_healthy(call, context_path, say, timeout=HEALTH_TIMEOUT_SECONDS, pause=5):
    """The microservice answers /health once the platform has started it; a fresh upload takes minutes."""
    deadline = time.time() + timeout
    while True:
        status, _, _ = call("GET", "/service/%s/health" % context_path)
        if status == 200:
            say("Microservice is running.")
            return
        if time.time() > deadline:
            raise DeploymentError("The microservice did not answer /health within %d seconds (last status %s). "
                                  "Check its status and logs under Administration > Ecosystem > Microservices."
                                  % (timeout, status))
        time.sleep(pause)


# -- removal ---------------------------------------------------------------------

def uninstall(call, tenant, dry_run, say, names=("DriftMind", "driftmind-cumulocity")):
    applications = owned_applications(call, tenant)
    for application in applications:
        if application.get("name") not in names:
            continue
        kind, application_id = application.get("type"), str(application["id"])
        if dry_run:
            say("Would remove the %s '%s' (id %s)." % (kind.lower(), application["name"], application_id))
            continue
        if kind == "MICROSERVICE":
            status, body, _ = call("DELETE", "/tenant/tenants/%s/applications/%s" % (tenant, application_id))
            if status not in (204, 404):
                raise refused(status, body, "Unsubscribing the tenant from the microservice")
            say("Tenant unsubscribed from the microservice.")
        status, body, _ = call("DELETE", "/application/applications/%s" % application_id)
        if status in (204, 200, 404):
            say("%s '%s' removed." % (kind.capitalize(), application["name"]))
        else:
            say("%s '%s' could not be removed (%s); remove it under Administration > Ecosystem."
                % (kind.capitalize(), application["name"], explain(status, body)))
    for key in SETTINGS_KEYS:
        if dry_run:
            say("Would remove the tenant option %s/%s." % (SETTINGS_CATEGORY, key))
            continue
        status, body, _ = call("DELETE", "/tenant/options/%s/%s" % (SETTINGS_CATEGORY, key))
        if status in (204, 200):
            say("Stored setting %s removed." % key)
        elif status != 404:
            say("Stored setting %s could not be removed: %s" % (key, explain(status, body)))


# -- command line ----------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description="Install, update or remove DriftMind in a Cumulocity tenant.")
    parser.add_argument("--app", "--application", dest="application", help="path of the application zip")
    parser.add_argument("--microservice", help="path of the microservice zip")
    parser.add_argument("--only", choices=("application", "microservice"), help="deploy one package only")
    parser.add_argument("--dry-run", action="store_true", help="say what would be done and change nothing")
    parser.add_argument("--uninstall", action="store_true", help="remove both packages and the stored settings")
    args = parser.parse_args(argv)

    def say(line):
        print(line, flush=True)

    try:
        call, tenant, where = sign_in()
        say("Tenant: %s" % where)
        if args.uninstall:
            uninstall(call, tenant, args.dry_run, say)
            return 0
        if args.only != "microservice":
            deploy_application(call, tenant, args.application or find_package(APPLICATION_PATTERN, "application"),
                               args.dry_run, say)
        if args.only != "application":
            deploy_microservice(call, tenant, args.microservice or find_package(MICROSERVICE_PATTERN, "microservice"),
                                args.dry_run, say)
        if not args.dry_run:
            say("Done. Open the application switcher of the tenant and choose DriftMind, or go to %s/apps/driftmind/"
                % os.environ.get("C8Y_BASEURL", "").rstrip("/"))
        return 0
    except DeploymentError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
