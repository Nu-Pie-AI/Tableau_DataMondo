"""Ready check: run after deploying, before asking DataMondo to register the agent.

Checks the deployed agent the way DataMondo will use it, plus the settings that make it safe:
the manifest, the Cloud Run service and its settings, who may call it, its health (settings,
DataMondo's signing keys, database link), and the screen at /agent-apps/tableau-builder/. Prints one
line per check and a summary to paste into the handover. Exit code 1 if anything fails.

Needs only Python 3.12 and gcloud, signed in with an account that can view the service and call
it (the project's owner or deployer can):

    python deploy/ready_check.py --project <your-project-id>

Defaults are DataMondo's dev environment; pass --platform-url, --web and --datamondo-account for
another environment. Reads no secret values.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

SLUG = "tableau-builder"
SERVICE = "agent-tableau-builder-api"
DEV_PLATFORM_URL = "https://datamondo-api-development-v2-gkql7whnaa-uc.a.run.app"
DEV_WEB = "https://thedatamondo.com"
DEV_DATAMONDO_ACCOUNT = (
    "datamondo-api-development-v2@datamondo-compassrouter.iam.gserviceaccount.com"
)
CAPABILITIES = {"ai.invoke", "org_shared_resources", "public_links", "projects"}
SECRET_WORDS = ("KEY", "SECRET", "PASSWORD", "TOKEN", "DATABASE_URL")

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
Result = tuple[str, str]  # (PASS | WARN | FAIL, what)
Fetch = Callable[[str, dict[str, str] | None], tuple[int, str]]


# ---- Checks (pure: easy to test) --------------------------------------------------------------


def check_manifest(manifest: dict) -> list[Result]:
    results: list[Result] = []
    slug_ok = manifest.get("slug") == SLUG
    results.append((PASS if slug_ok else FAIL, f"agent.json slug is {SLUG!r}"))
    for field in ("name", "description"):
        filled = isinstance(manifest.get(field), str) and manifest[field].strip()
        results.append((PASS if filled else FAIL, f"agent.json has a {field}"))
    asked = set(manifest.get("capabilities") or [])
    unknown = sorted(asked - CAPABILITIES)
    results.append(
        (WARN, f"agent.json asks for capabilities that do nothing yet: {', '.join(unknown)}")
        if unknown
        else (PASS, "agent.json asks only for known capabilities")
    )
    return results


def check_service(service: dict, platform_url: str) -> list[Result]:
    """The Cloud Run service's settings (``gcloud run services describe --format=json``)."""
    spec = service.get("spec", {}).get("template", {}).get("spec", {})
    containers = spec.get("containers") or [{}]
    env = {item.get("name"): item for item in containers[0].get("env", [])}
    plain = {name: item.get("value") for name, item in env.items() if "value" in item}
    results: list[Result] = []

    slug = plain.get("AGENT_SLUG")
    results.append(
        (PASS, "AGENT_SLUG is set correctly")
        if slug == SLUG
        else (FAIL, f"AGENT_SLUG should be {SLUG!r} but is {slug!r}: set each setting on its own")
    )
    url = plain.get("PLATFORM_BASE_URL")
    results.append(
        (PASS, "PLATFORM_BASE_URL is DataMondo's address")
        if url == platform_url
        else (FAIL, f"PLATFORM_BASE_URL should be {platform_url} but is {url!r}")
    )
    app_env = plain.get("APP_ENV")
    results.append(
        (PASS, f"APP_ENV is {app_env}")
        if app_env in ("staging", "production")
        else (FAIL, f"APP_ENV should be staging (dev) or production but is {app_env!r}")
    )
    database = env.get("DATABASE_URL")
    if database is None:
        results.append((FAIL, "DATABASE_URL is not set"))
    elif "value" in database:
        results.append(
            (FAIL, "DATABASE_URL is a plain setting: anyone who can view the service sees the "
                   "database password. Store it in Secret Manager and use --set-secrets")
        )  # fmt: skip
    else:
        results.append((PASS, "DATABASE_URL comes from Secret Manager"))
    exposed = sorted(
        name for name in plain if name != "DATABASE_URL" and any(w in name for w in SECRET_WORDS)
    )
    if exposed:
        results.append(
            (WARN, f"plain settings that look secret: {', '.join(exposed)}; use Secret Manager")
        )

    account = spec.get("serviceAccountName") or ""
    if not account or account.endswith("-compute@developer.gserviceaccount.com"):
        results.append(
            (FAIL, "the service runs as the project's default account, which can change most of "
                   "the project. Give it its own runtime account (deploy/README.md step 4)")
        )  # fmt: skip
    else:
        results.append((PASS, f"runs as its own account {account}"))
    results.append(check_storage(spec, containers[0]))
    return results


STORAGE_PATH = "/srv/data"


def check_storage(spec: dict, container: dict) -> Result:
    """Uploads and workbooks must outlive an instance: a Cloud Storage bucket at /srv/data."""
    mounts = {m.get("name"): m.get("mountPath") for m in container.get("volumeMounts") or []}
    for volume in spec.get("volumes") or []:
        csi = volume.get("csi") or {}
        if (
            csi.get("driver") == "gcsfuse.run.googleapis.com"
            and mounts.get(volume.get("name")) == STORAGE_PATH
        ):
            bucket = (csi.get("volumeAttributes") or {}).get("bucketName", "?")
            return (PASS, f"files are kept in bucket {bucket}, mounted at {STORAGE_PATH}")
    return (
        FAIL,
        f"no Cloud Storage bucket is mounted at {STORAGE_PATH}: uploads and workbooks would be "
        "lost when the instance stops (deploy/README.md step 2b)",
    )


def check_policy(policy: dict, datamondo_account: str) -> list[Result]:
    """Who may call the service (``gcloud run services get-iam-policy --format=json``)."""
    bindings = policy.get("bindings") or []
    members = {m for b in bindings for m in b.get("members", [])}
    invokers = {m for b in bindings if b.get("role") == "roles/run.invoker" for m in b["members"]}
    results: list[Result] = []
    public = sorted(members & {"allUsers", "allAuthenticatedUsers"})
    results.append(
        (FAIL, f"the service is open to {', '.join(public)}: only DataMondo may call it")
        if public
        else (PASS, "the service is private")
    )
    results.append(
        (PASS, "DataMondo's API account may call the service")
        if f"serviceAccount:{datamondo_account}" in invokers
        else (FAIL, f"DataMondo's API account {datamondo_account} can't call the service yet "
                    "(deploy/README.md step 8)")
    )  # fmt: skip
    return results


def check_health(status: int, body: str) -> list[Result]:
    """The agent's own /health, called with the signed-in gcloud account."""
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        hint = " (is your account allowed to call it?)" if status in (401, 403) else ""
        return [(FAIL, f"/health answered {status} without a health report{hint}")]
    results: list[Result] = []
    results.append(
        (PASS, "/health reports contract v1")
        if str(payload.get("contract_version")) == "1"
        else (FAIL, f"/health reports contract {payload.get('contract_version')!r}, not 1")
    )
    checks = payload.get("checks")
    if not isinstance(checks, dict):
        results.append(
            (FAIL, "/health has no checks: copy the health route from the current template")
        )
        return results
    for name in ("settings", "signing_keys", "database"):
        value = checks.get(name)
        ok = value == "ok"
        results.append((PASS, f"health: {name} ok") if ok else (FAIL, f"health: {value}"))
    link = checks.get("database_link")
    results.append(
        (PASS, f"database link: {link}")
        if link in ("encrypted", "local socket")
        else (FAIL, f"database link: {link}: require TLS on the database connection")
    )
    if status != 200 and all(level == PASS for level, _ in results):
        results.append((FAIL, f"/health answered {status}"))
    return results


def check_screen(web: str, fetch: Fetch) -> list[Result]:
    base = f"{web.rstrip('/')}/agent-apps/{SLUG}/"
    status, html = fetch(base, None)
    if status != 200:
        return [(FAIL, f"the screen at {base} answered {status}: upload frontend/dist")]
    results: list[Result] = [(PASS, f"the screen loads at /agent-apps/{SLUG}/")]
    asset_link = r"""(?:src|href)=["'](?:\./|/agent-apps/[^/]+/)?(assets/[^"']+)"""
    assets = sorted(set(re.findall(asset_link, html)))
    if not assets:
        results.append((WARN, "the screen's page names no files under assets/"))
    for asset in assets:
        asset_status, _ = fetch(base + asset, None)
        results.append(
            (PASS, f"{asset} loads")
            if asset_status == 200
            else (FAIL, f"{asset} answered {asset_status}")
        )
        if asset.endswith(".js"):
            map_status, _ = fetch(base + asset + ".map", None)
            results.append(
                (FAIL, f"{asset}.map is public: it publishes the source code; delete it")
                if map_status == 200
                else (PASS, f"no source map for {asset}")
            )
    return results


# ---- Running it --------------------------------------------------------------------------------


def gcloud(*args: str) -> str:
    executable = "gcloud.cmd" if sys.platform == "win32" else "gcloud"
    result = subprocess.run(
        [executable, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip().splitlines()[-1] if result.stderr else "failed")
    return result.stdout


def fetch(url: str, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError) as error:
        return 0, str(error)


def run_checks(args: argparse.Namespace) -> list[Result]:
    root = Path(__file__).resolve().parents[1]
    results = check_manifest(json.loads((root / "agent.json").read_text(encoding="utf-8")))
    where = ["--project", args.project, "--region", args.region, "--format=json"]
    try:
        service = json.loads(gcloud("run", "services", "describe", args.service, *where))
    except RuntimeError as error:
        return [*results, (FAIL, f"can't read Cloud Run service {args.service}: {error}")]
    results += check_service(service, args.platform_url)
    try:
        policy = json.loads(gcloud("run", "services", "get-iam-policy", args.service, *where))
        results += check_policy(policy, args.datamondo_account)
    except RuntimeError as error:
        results.append((FAIL, f"can't read who may call the service: {error}"))

    url = (service.get("status") or {}).get("url", "").rstrip("/")
    open_status, _ = fetch(f"{url}/health")
    results.append(
        (PASS, "a call without a token is refused")
        if open_status in (401, 403)
        else (FAIL, f"a call without a token got {open_status}: the service must be private")
    )
    try:
        token = gcloud("auth", "print-identity-token").strip()
    except RuntimeError as error:
        results.append((FAIL, f"can't get a gcloud identity token: {error}"))
    else:
        results += check_health(*fetch(f"{url}/health", {"Authorization": f"Bearer {token}"}))
    results += check_screen(args.web, fetch)
    if url:
        results.append((PASS, f"backend address for registration: {url}"))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True, help="your Google Cloud project ID")
    parser.add_argument("--region", default="us-central1")
    parser.add_argument("--service", default=SERVICE)
    parser.add_argument("--platform-url", default=DEV_PLATFORM_URL)
    parser.add_argument("--web", default=DEV_WEB)
    parser.add_argument("--datamondo-account", default=DEV_DATAMONDO_ACCOUNT)
    args = parser.parse_args()

    results = run_checks(args)
    for level, what in results:
        print(f"{level}  {what}")
    failed = sum(level == FAIL for level, _ in results)
    warned = sum(level == WARN for level, _ in results)
    print()
    print(f"Ready check for {SLUG}: {len(results) - failed - warned} passed, "
          f"{warned} warnings, {failed} failed.")  # fmt: skip
    print("Ready for registration." if not failed else "Fix the FAIL lines, deploy, run again.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
