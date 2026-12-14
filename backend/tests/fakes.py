"""A fake DataMondo platform client: member directory and AI gateway, recorded for checks."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from datamondo_agent_kit import AgentPass, Member, MessagesRequest, MessagesResponse, ModelInfo


def text_of(request: MessagesRequest) -> str:
    """The text an AI step was asked about (``app/core/ai_step.py`` wraps it in <<< >>>)."""
    content = request.messages[1].content or ""
    return content.split("<<<\n", 1)[1].rsplit("\n>>>", 1)[0]


def tool_reply(
    tool: str,
    arguments: dict[str, Any] | None,
    *,
    model: str = "test/model-a",
    text: str = "",
    tokens: tuple[int, int] = (100, 20),
) -> MessagesResponse:
    """A gateway answer: one call of ``tool`` (or only text when arguments is None)."""
    content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
    if arguments is not None:
        content.append(
            {
                "type": "tool_call",
                "id": f"call-{uuid.uuid4().hex[:8]}",
                "name": tool,
                "arguments": arguments,
            }
        )
    return MessagesResponse.model_validate(
        {
            "id": uuid.uuid4().hex,
            "model": model,
            "stop_reason": "tool_use" if arguments is not None else "end",
            "content": content,
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]},
        }
    )


def good_summary(request: MessagesRequest) -> MessagesResponse:
    """A valid ``submit_note_summary`` answer: the first words as title, one quoted tag."""
    words = text_of(request).split()
    return tool_reply(
        "submit_note_summary",
        {"title": " ".join(words[:3]), "tags": [{"tag": words[0], "evidence": words[0]}]},
        model=request.model,
    )


class FakePlatform:
    def __init__(self, people: dict[str, tuple[uuid.UUID, str]]) -> None:
        # name -> (user id, display name); every person is in every test organization.
        self.people = people
        self.models = [ModelInfo(id="test/model-a"), ModelInfo(id="test/model-b")]
        self.requests: list[MessagesRequest] = []
        # Answers each AI request (or raises a kit GatewayError). A test sets its own, or
        # None when no AI call is expected.
        self.answer: Callable[[MessagesRequest], MessagesResponse] | None = good_summary
        # Raised by the member directory when set (e.g. DataMondo restricting it).
        self.directory_error: Exception | None = None

    async def list_members(
        self,
        agent_pass: AgentPass | str,
        *,
        search: str | None = None,
        ids: list[str] | None = None,
    ) -> list[Member]:
        if self.directory_error is not None:
            raise self.directory_error
        found = []
        for name, (user_id, display) in self.people.items():
            if ids is not None and str(user_id) not in ids:
                continue
            if search is not None and search.lower() not in display.lower():
                continue
            found.append(
                Member(user_id=str(user_id), display_name=display, email=f"{name}@test.local")
            )
        return found[:20]

    async def list_models(self, agent_pass: AgentPass | str) -> list[ModelInfo]:
        return list(self.models)

    async def send(
        self, agent_pass: AgentPass | str, request: MessagesRequest, **_: Any
    ) -> MessagesResponse:
        self.requests.append(request)
        if self.answer is None:
            raise AssertionError("This test did not expect an AI call")
        return self.answer(request)
