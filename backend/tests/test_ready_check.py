"""deploy/ready_check.py: the checks a builder runs after deploying."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "ready_check.py"
_SPEC = importlib.util.spec_from_file_location("ready_check", _PATH)
assert _SPEC and _SPEC.loader
rc = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rc)

PLATFORM = "https://platform.example.run.app"
DM = "dm-api@example.iam.gserviceaccount.com"


def levels(results) -> list[str]:
    return [level for level, _ in results]


DATA_VOLUME = {
    "name": "data",
    "csi": {
        "driver": "gcsfuse.run.googleapis.com",
        "volumeAttributes": {"bucketName": "p-tableau-builder-data"},
    },
}


def service(
    env: list[dict], account: str = "agent@p.iam.gserviceaccount.com", bucket: bool = True
) -> dict:
    container: dict = {"env": env}
    spec: dict = {"serviceAccountName": account, "containers": [container]}
    if bucket:
        container["volumeMounts"] = [{"name": "data", "mountPath": "/srv/data"}]
        spec["volumes"] = [DATA_VOLUME]
    return {"spec": {"template": {"spec": spec}}}


GOOD_ENV = [
    {"name": "APP_ENV", "value": "staging"},
    {"name": "AGENT_SLUG", "value": rc.SLUG},
    {"name": "PLATFORM_BASE_URL", "value": PLATFORM},
    {"name": "DATABASE_URL", "valueFrom": {"secretKeyRef": {"name": "db", "key": "latest"}}},
]


def test_a_good_service_passes():
    assert set(levels(rc.check_service(service(GOOD_ENV), PLATFORM))) == {rc.PASS}


def test_files_need_a_bucket_at_the_storage_path():
    results = rc.check_service(service(GOOD_ENV, bucket=False), PLATFORM)
    assert [text for level, text in results if level == rc.FAIL][0].startswith("no Cloud Storage")
    elsewhere = service(GOOD_ENV)
    elsewhere["spec"]["template"]["spec"]["containers"][0]["volumeMounts"][0]["mountPath"] = "/x"
    assert rc.FAIL in levels(rc.check_service(elsewhere, PLATFORM))


def test_settings_run_together_fail():
    env = [
        {"name": "AGENT_SLUG", "value": f"{rc.SLUG} PLATFORM_BASE_URL={PLATFORM}"},
        GOOD_ENV[3],
    ]
    results = rc.check_service(service(env), PLATFORM)

    failed = [what for level, what in results if level == rc.FAIL]
    assert any("AGENT_SLUG" in what for what in failed)
    assert any("PLATFORM_BASE_URL" in what for what in failed)
    assert any("APP_ENV" in what for what in failed)


def test_a_plain_database_url_and_the_default_account_fail():
    env = [*GOOD_ENV[:3], {"name": "DATABASE_URL", "value": "postgresql://u:p@h/db"}]
    results = rc.check_service(service(env, "1-compute@developer.gserviceaccount.com"), PLATFORM)

    failed = " ".join(what for level, what in results if level == rc.FAIL)
    assert "Secret Manager" in failed
    assert "default account" in failed


def test_a_public_service_fails_and_datamondo_must_be_an_invoker():
    policy = {"bindings": [{"role": "roles/run.invoker", "members": ["allUsers"]}]}

    assert levels(rc.check_policy(policy, DM)) == [rc.FAIL, rc.FAIL]
    private = {"bindings": [{"role": "roles/run.invoker", "members": [f"serviceAccount:{DM}"]}]}
    assert levels(rc.check_policy(private, DM)) == [rc.PASS, rc.PASS]


def test_health_needs_every_check_and_an_encrypted_link():
    good = {
        "status": "ok",
        "contract_version": 1,
        "checks": {
            "settings": "ok",
            "signing_keys": "ok",
            "database": "ok",
            "database_link": "encrypted",
        },
    }
    assert set(levels(rc.check_health(200, json.dumps(good)))) == {rc.PASS}

    bad = {**good, "checks": {**good["checks"], "database_link": "unencrypted"}}
    assert rc.FAIL in levels(rc.check_health(200, json.dumps(bad)))
    old = {"status": "ok", "contract_version": 1}
    assert rc.FAIL in levels(rc.check_health(200, json.dumps(old)))
    assert levels(rc.check_health(403, "Forbidden")) == [rc.FAIL]


def test_screen_files_load_and_source_maps_stay_private():
    base = f"https://web.example/agent-apps/{rc.SLUG}/"
    html = '<script src="./assets/index-a1.js"></script><link href="./assets/index-b2.css">'
    pages = {base: (200, html), base + "assets/index-a1.js": (200, ""),
             base + "assets/index-b2.css": (200, "")}  # fmt: skip

    def fetch(url, _headers):
        return pages.get(url, (404, ""))

    assert set(levels(rc.check_screen("https://web.example", fetch))) == {rc.PASS}
    pages[base + "assets/index-a1.js.map"] = (200, "{}")
    assert rc.FAIL in levels(rc.check_screen("https://web.example", fetch))
    pages.clear()
    assert levels(rc.check_screen("https://web.example", fetch)) == [rc.FAIL]


def test_manifest_checks():
    good = {"slug": rc.SLUG, "name": "X", "description": "Y", "capabilities": ["ai.invoke"]}
    assert set(levels(rc.check_manifest(good))) == {rc.PASS}
    assert rc.WARN in levels(rc.check_manifest({**good, "capabilities": ["files"]}))
    assert rc.FAIL in levels(rc.check_manifest({**good, "slug": "other"}))
