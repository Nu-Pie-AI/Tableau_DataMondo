"""Contract check for the built image (contract v1, "Deployment on GCP": the pipeline checks
/health, a test pass and a gateway call before deploying).

Starts PostgreSQL and the image in Docker and the platform stand-in on this machine, then checks
the agent through the stand-in exactly as DataMondo would call it. Needs Docker and the stand-in's
virtual environment (datamondo-agent-kit/standin/.venv). Makes no paid AI calls: the stand-in's
scripted provider answers.

    python deploy/contract_check.py --image agent-tableau-builder-api:local \
        --standin ../datamondo-agent-kit/standin
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

SLUG = "tableau-builder"
ORG = "00000000-0000-4000-8000-000000000002"  # the stand-in's default organization
OTHER_ORG = "00000000-0000-4000-8000-0000000000f2"
NETWORK = "tableau-builder-contract-check"
PG = "tableau-builder-contract-check-pg"
API = "tableau-builder-contract-check-api"
SETUP_SQL = """
CREATE ROLE agent_tableau_builder_app LOGIN PASSWORD 'contract-check-only';
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA agent_tableau_builder AUTHORIZATION agent_tableau_builder_app;
ALTER ROLE agent_tableau_builder_app SET search_path = agent_tableau_builder;
"""
DATABASE_URL = (
    f"postgresql://agent_tableau_builder_app:contract-check-only@{PG}:5432/postgres"
)


def run(*args: str, check: bool = True, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=check, text=True, capture_output=True, **kwargs)


SAMPLE_CSV = (
    b"Order Date,Region,Category,Sales,Profit\n"
    b"2025-01-05,West,Furniture,120.50,12.10\n"
    b"2025-02-11,East,Technology,980.00,140.00\n"
    b"2025-03-20,West,Office Supplies,35.25,-4.75\n"
    b"2025-03-28,South,Technology,410.00,60.40\n"
    b"2025-04-02,East,Furniture,255.00,20.00\n"
)


def request(
    method: str,
    url: str,
    body: dict | None = None,
    headers: dict | None = None,
    raw: tuple[bytes, str] | None = None,
):
    """Answers (status, parsed JSON). With ``raw`` = (bytes, content type) sends those bytes.
    A non-JSON answer comes back as {"bytes": ..., "content_type": ...}."""
    if raw is not None:
        data, content_type = raw
    else:
        data = json.dumps(body).encode() if body is not None else None
        content_type = "application/json"
    sent = {"Content-Type": content_type, **(headers or {})}
    req = urllib.request.Request(url, data=data, method=method, headers=sent)
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return response.status, _answer(response)
    except urllib.error.HTTPError as error:
        return error.code, _answer(error)


def _answer(response) -> object:
    payload = response.read()
    kind = response.headers.get("Content-Type", "")
    if "json" in kind or not payload:
        return json.loads(payload or b"null")
    return {"bytes": payload, "content_type": kind}


def multipart(fields: dict[str, str], file_field: str, file_name: str, data: bytes):
    boundary = "----contract-check-" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
        f'filename="{file_name}"\r\nContent-Type: text/csv\r\n\r\n'.encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def feature_checks(through: str, platform: str, here: dict, elsewhere: dict):
    """Upload a file (write), open its dashboard and data (read), edit it, download the
    workbook, another organization sees nothing, and an organization deletion removes it."""
    results: list[tuple[str, bool, str]] = []
    status, body = request(
        "POST",
        f"{through}/datasets",
        headers=here,
        raw=multipart({}, "file", "orders.csv", SAMPLE_CSV),
    )
    dashboard = (body or {}).get("dashboard") or {} if isinstance(body, dict) else {}
    dashboard_id = dashboard.get("id")
    charts = (dashboard.get("spec") or {}).get("charts") or []
    results.append(
        (
            "a CSV upload is stored and gets a first dashboard",
            status == 201 and bool(dashboard_id) and len(charts) >= 1,
            str(body)[:300],
        )
    )
    if not dashboard_id:
        return results

    status, body = request("GET", f"{through}/dashboards", headers=here)
    listed = [d.get("id") for d in (body or {}).get("dashboards", [])]
    results.append(
        (
            "and read back",
            status == 200 and listed == [dashboard_id],
            str(body)[:300],
        )
    )

    status, body = request(
        "GET", f"{through}/dashboards/{dashboard_id}/data", headers=here
    )
    results.append(
        (
            "DuckDB answers the charts' numbers",
            status == 200 and len((body or {}).get("charts", {})) == len(charts),
            str(body)[:300],
        )
    )

    version = dashboard.get("version")
    status, body = request(
        "POST",
        f"{through}/dashboards/{dashboard_id}/ops",
        headers=here,
        body={
            "base_version": version,
            "ops": [{"op": "set_title", "title": "Contract check"}],
        },
    )
    results.append(
        (
            "a click edit saves a new version",
            status == 200
            and (body or {}).get("dashboard", {}).get("version") == (version or 0) + 1,
            str(body)[:300],
        )
    )

    status, body = request(
        "POST",
        f"{through}/dashboards/{dashboard_id}/export",
        headers=here,
        body={},
    )
    workbook = (body or {}).get("bytes", b"") if isinstance(body, dict) else b""
    results.append(
        (
            "the Tableau workbook downloads (.twbx)",
            status == 200
            and workbook[:2] == b"PK"
            and "tableau" in (body or {}).get("content_type", ""),
            f"{status} {str(body)[:200]}",
        )
    )

    status, body = request("GET", f"{through}/dashboards", headers=elsewhere)
    status2, _ = request(
        "GET", f"{through}/dashboards/{dashboard_id}", headers=elsewhere
    )
    results.append(
        (
            "another organization does not see it",
            status == 200 and (body or {}).get("dashboards") == [] and status2 == 404,
            f"{str(body)[:200]} {status2}",
        )
    )

    status, body = request(
        "POST",
        f"{platform}/standin/events/{SLUG}",
        {"type": "organization.deleted", "subject_id": ORG},
    )
    status2, body2 = request("GET", f"{through}/dashboards", headers=here)
    results.append(
        (
            "a signed organization deletion removes its data",
            status == 200
            and body.get("agent_status") == 200
            and status2 == 200
            and body2.get("dashboards") == [],
            f"{body} {str(body2)[:200]}",
        )
    )
    return results


def wait_for(url: str, seconds: int = 60) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3):
                return
        except Exception:  # noqa: BLE001 - still starting
            time.sleep(1)
    raise SystemExit(f"Timed out waiting for {url}")


def cleanup() -> None:
    run("docker", "rm", "-f", API, PG, check=False)
    run("docker", "network", "rm", NETWORK, check=False)


def standin_python(folder: Path) -> Path:
    for candidate in (folder / ".venv/bin/python", folder / ".venv/Scripts/python.exe"):
        if candidate.exists():
            return candidate
    raise SystemExit("Set up the stand-in first (see its README): no .venv found")


def start_database() -> None:
    run("docker", "network", "create", NETWORK)
    run(
        "docker",
        "run",
        "-d",
        "--name",
        PG,
        "--network",
        NETWORK,
        "-e",
        "POSTGRES_PASSWORD=contract-check-owner",
        "postgres:16-alpine",
    )
    for _ in range(60):
        if (
            run(
                "docker", "exec", PG, "pg_isready", "-U", "postgres", check=False
            ).returncode
            == 0
        ):
            break
        time.sleep(1)
    time.sleep(2)
    run("docker", "exec", "-i", PG, "psql", "-q", "-U", "postgres", input=SETUP_SQL)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--image", help="the built image (started with PostgreSQL in Docker)"
    )
    parser.add_argument(
        "--agent-url",
        help="instead of --image: an agent already running on this machine, e.g. "
        "http://127.0.0.1:8000, started with PLATFORM_BASE_URL=http://127.0.0.1:<standin port>",
    )
    parser.add_argument(
        "--standin", required=True, help="path to datamondo-agent-kit/standin"
    )
    parser.add_argument("--agent-port", type=int, default=18120)
    parser.add_argument("--standin-port", type=int, default=18091)
    args = parser.parse_args()
    if bool(args.image) == bool(args.agent_url):
        parser.error("give --image or --agent-url")
    python = standin_python(Path(args.standin).resolve())
    agent = (args.agent_url or f"http://127.0.0.1:{args.agent_port}").rstrip("/")

    if args.image:
        cleanup()
    results: list[tuple[str, bool, str]] = []
    standin = None
    try:
        if args.image:
            image_results = start_image(args)
            results += image_results
            if not all(ok for _, ok, _ in image_results):
                return report(results)
        env = {
            **os.environ,
            "STANDIN_HOST": "0.0.0.0",
            "STANDIN_PORT": str(args.standin_port),
            "STANDIN_AGENTS": f"{SLUG}={agent}",
            "STANDIN_MODELS": "standin/echo",
            "STANDIN_PROVIDER": "scripted",
        }
        standin = subprocess.Popen(
            [
                str(python),
                "-m",
                "datamondo_standin",
                "--env-file",
                "does-not-exist.env",
            ],
            cwd=Path(args.standin).resolve(),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        platform = f"http://127.0.0.1:{args.standin_port}"
        wait_for(f"{agent}/health")
        wait_for(f"{platform}/healthz")
        through = f"{platform}/api/v1/agents/{SLUG}"
        here = {"X-DM-Organization": ORG}
        elsewhere = {"X-DM-Organization": OTHER_ORG}
        results += contract_checks(agent, through, here)
        results += feature_checks(through, platform, here, elsewhere)
        return report(results)
    finally:
        if standin is not None:
            standin.terminate()
        if args.image:
            cleanup()


def start_image(args) -> list[tuple[str, bool, str]]:
    """PostgreSQL and the image in Docker: migrations first, then the API."""
    start_database()
    migrate = run(
        "docker",
        "run",
        "--rm",
        "--network",
        NETWORK,
        "-e",
        f"DATABASE_URL={DATABASE_URL}",
        args.image,
        "migrate",
        check=False,
    )
    if migrate.returncode != 0:
        return [("image runs its migrations", False, migrate.stderr[-300:])]
    run(
        "docker",
        "run",
        "-d",
        "--name",
        API,
        "--network",
        NETWORK,
        "--add-host",
        "host.docker.internal:host-gateway",
        "-p",
        f"{args.agent_port}:8080",
        "-e",
        "APP_ENV=development",
        "-e",
        f"DATABASE_URL={DATABASE_URL}",
        "-e",
        f"PLATFORM_BASE_URL=http://host.docker.internal:{args.standin_port}",
        args.image,
    )
    return [("image runs its migrations", True, "")]


def contract_checks(
    agent: str, through: str, here: dict
) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    status, body = request("GET", f"{through}/health")
    results.append(
        (
            "/health through DataMondo reports contract v1",
            status == 200
            and isinstance(body, dict)
            and body.get("status") == "ok"
            and body.get("contract_version") == 1
            and all(
                (body.get("checks") or {}).get(name) == "ok"
                for name in ("settings", "signing_keys", "database")
            ),
            str(body),
        )
    )

    status, body = request("GET", f"{agent}/me")
    results.append(
        (
            "a request without a pass is refused",
            status == 401
            and (body or {}).get("error", {}).get("code") == "pass_invalid",
            str(body),
        )
    )

    status, body = request("GET", f"{through}/me", headers=here)
    results.append(
        (
            "a signed pass is accepted (who is calling)",
            status == 200 and "person" in (body or {}),
            str(body)[:300],
        )
    )

    status, body = request("GET", f"{through}/models", headers=here)
    ids = [m["id"] for m in (body or {}).get("models", [])]
    results.append(
        (
            "the AI gateway answers through the agent",
            status == 200 and ids == ["standin/echo"],
            str(body),
        )
    )

    return results


def report(results: list[tuple[str, bool, str]]) -> int:
    for name, ok, detail in results:
        print(
            f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      {detail}")
        )
    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
