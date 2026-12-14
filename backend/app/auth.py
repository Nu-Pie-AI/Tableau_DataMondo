"""Who is calling: the person in DataMondo's signed pass (contract v1).

DataMondo checks sign-in, organization membership and that the agent is enabled for the
organization before forwarding, so the agent only verifies the pass. There is no other way
in: every route depends on ``get_viewer`` (or ``get_admin``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from datamondo_agent_kit import AgentPass, PassError
from fastapi import Depends, Header, Request

from app.core.exceptions import AppException

# The person's role in their DataMondo organization that makes them an admin of this agent.
ADMIN_ROLES = frozenset({"owner", "admin"})


@dataclass(frozen=True, slots=True)
class Viewer:
    user_id: uuid.UUID
    org_id: uuid.UUID
    is_admin: bool
    name: str | None
    email: str | None
    agent_pass: AgentPass


async def verified_pass(request: Request, authorization: str = Header(default="")) -> AgentPass:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppException("pass_invalid", "A DataMondo pass is required.", 401)
    try:
        # require_project=False: this agent works per organization. An agent whose data
        # belongs to a project drops it and uses agent_pass.project_id.
        agent_pass = await request.app.state.pass_verifier.verify(
            token.strip(), require_project=False
        )
    except PassError as exc:
        raise AppException(exc.code, exc.message, exc.status) from None
    request.state.request_id = agent_pass.request_id
    return agent_pass


async def get_viewer(agent_pass: AgentPass = Depends(verified_pass)) -> Viewer:
    """The agent works inside an organization; a personal account gets a clear refusal."""
    if agent_pass.account_type != "organization" or agent_pass.org_id is None:
        raise AppException(
            "organization_required", "Tableau Builder is available inside an organization.", 403
        )
    return Viewer(
        user_id=agent_pass.user_id,
        org_id=agent_pass.org_id,
        is_admin=bool(ADMIN_ROLES.intersection(agent_pass.roles)),
        name=agent_pass.name,
        email=agent_pass.email,
        agent_pass=agent_pass,
    )


async def get_admin(viewer: Viewer = Depends(get_viewer)) -> Viewer:
    if not viewer.is_admin:
        raise AppException("admin_required", "Admin access required.", 403)
    return viewer
