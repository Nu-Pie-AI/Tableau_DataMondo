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
DATABASE_URL = f"postgresql://agent_tableau_builder_app:contract-check-only@{PG}:5432/postgres"


def run(*args: str, check: bool = True, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=check, text=True, capture_output=True, **kwargs)


def request(method: str, url: str, body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    sent = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, method=method, headers=sent)
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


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
        "docker", "run", "-d", "--name", PG, "--network", NETWORK,
        "-e", "POSTGRES_PASSWORD=contract-check-owner", "postgres:16-alpine",
    )
    for _ in range(60):
        if run("docker", "exec", PG, "pg_isready", "-U", "postgres", check=False).returncode == 0:
            break
        time.sleep(1)
    time.sleep(2)
    run("docker", "exec", "-i", PG, "psql", "-q", "-U", "postgres", input=SETUP_SQL)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--image", required=True)
    parser.add_argument("--standin", required=True, help="path to datamondo-agent-kit/standin")
    parser.add_argument("--agent-port", type=int, default=18120)
    parser.add_argument("--standin-port", type=int, default=18091)
    args = parser.parse_args()
    python = standin_python(Path(args.standin).resolve())

    cleanup()
    results: list[tuple[str, bool, str]] = []
    standin = None
    try:
        start_database()
        migrate = run(
            "docker", "run", "--rm", "--network", NETWORK,
            "-e", f"DATABASE_URL={DATABASE_URL}", args.image, "migrate", check=False,
        )
        results.append(
            ("image runs its migrations", migrate.returncode == 0, migrate.stderr[-300:])
        )
        if migrate.returncode != 0:
            return report(results)

        run(
            "docker", "run", "-d", "--name", API, "--network", NETWORK,
            "--add-host", "host.docker.internal:host-gateway",
            "-p", f"{args.agent_port}:8080",
            "-e", "APP_ENV=development",
            "-e", f"DATABASE_URL={DATABASE_URL}",
            "-e", f"PLATFORM_BASE_URL=http://host.docker.internal:{args.standin_port}",
            args.image,
        )
        env = {
            **os.environ,
            "STANDIN_HOST": "0.0.0.0",
            "STANDIN_PORT": str(args.standin_port),
            "STANDIN_AGENTS": f"{SLUG}=http://127.0.0.1:{args.agent_port}",
            "STANDIN_MODELS": "standin/echo",
            "STANDIN_PROVIDER": "scripted",
        }
        standin = subprocess.Popen(
            [str(python), "-m", "datamondo_standin", "--env-file", "does-not-exist.env"],
            cwd=Path(args.standin).resolve(), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        agent = f"http://127.0.0.1:{args.agent_port}"
        platform = f"http://127.0.0.1:{args.standin_port}"
        wait_for(f"{agent}/health")
        wait_for(f"{platform}/healthz")
        through = f"{platform}/api/v1/agents/{SLUG}"
        here = {"X-DM-Organization": ORG}
        elsewhere = {"X-DM-Organization": OTHER_ORG}

        status, body = request("GET", f"{through}/health")
        results.append((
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
        ))

        status, body = request("GET", f"{agent}/me")
        results.append((
            "a request without a pass is refused",
            status == 401 and (body or {}).get("error", {}).get("code") == "pass_invalid",
            str(body),
        ))

        status, body = request("GET", f"{through}/me", headers=here)
        results.append((
            "a signed pass is accepted (who is calling)",
            status == 200 and "person" in (body or {}),
            str(body)[:300],
        ))

        status, body = request("GET", f"{through}/models", headers=here)
        ids = [m["id"] for m in (body or {}).get("models", [])]
        results.append((
            "the AI gateway answers through the agent",
            status == 200 and ids == ["standin/echo"],
            str(body),
        ))

        # The example feature. Replace these checks with one write and one read of your own.
        status, body = request(
            "POST", f"{through}/notes",
            {"text": "Release 4.2 moved to Thursday for the payments review."}, headers=here,
        )
        results.append(("data is written in the agent schema", status == 201, str(body)[:300]))

        status, body = request("GET", f"{through}/notes", headers=here)
        results.append((
            "and read back",
            status == 200 and len((body or {}).get("notes", [])) == 1,
            str(body)[:300],
        ))

        status, body = request("GET", f"{through}/notes", headers=elsewhere)
        results.append((
            "another organization does not see it",
            status == 200 and (body or {}).get("notes") == [],
            str(body)[:300],
        ))

        status, body = request(
            "POST", f"{platform}/standin/events/{SLUG}",
            {"type": "organization.deleted", "subject_id": ORG},
        )
        status2, body2 = request("GET", f"{through}/notes", headers=here)
        results.append((
            "a signed organization deletion removes its data",
            status == 200 and body.get("agent_status") == 200
            and status2 == 200 and body2.get("notes") == [],
            f"{body} {str(body2)[:200]}",
        ))
        return report(results)
    finally:
        if standin is not None:
            standin.terminate()
        cleanup()


def report(results: list[tuple[str, bool, str]]) -> int:
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      {detail}"))
    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
