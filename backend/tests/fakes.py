"""A fake DataMondo platform client: member directory and AI gateway, recorded for checks."""

from __future__ import annotations

import json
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


def asked(request: MessagesRequest) -> dict[str, Any]:
    """The JSON an AI step was asked about."""
    return json.loads(text_of(request))


def good_dashboard(request: MessagesRequest) -> MessagesResponse:
    """A valid ``submit_dashboard`` answer from the profile: a KPI and a bar per category."""
    columns = asked(request)["profile"]["columns"]
    measure = next((c["name"] for c in columns if c["role"] == "measure"), None)
    y = {"field": measure, "agg": "sum"} if measure else {"field": columns[0]["name"],
                                                          "agg": "count"}  # fmt: skip
    cats = [c["name"] for c in columns if c["type"] == "text" and 2 <= c["distinct"] <= 20]
    charts = [{"title": "Total", "type": "kpi", "y": y}]
    charts += [
        {"title": f"By {cat}", "type": "bar", "x": {"field": cat}, "y": y} for cat in cats[:2]
    ]
    while len(charts) < 3:
        charts.append({"title": f"Count {len(charts)}", "type": "kpi",
                       "y": {"field": columns[0]["name"], "agg": "count"}})  # fmt: skip
    amounts = [c["name"] for c in columns if c["type"] == "integer" and not c.get("code")]
    answer = {"title": "AI dashboard", "charts": charts, "codes": [], "amounts": amounts}
    return tool_reply("submit_dashboard", answer, model=request.model)


def no_change(request: MessagesRequest) -> MessagesResponse:
    return tool_reply("submit_edit", {"reply": "Which chart do you mean?", "ops": []},
                      model=request.model)  # fmt: skip


def all_amounts(request: MessagesRequest) -> MessagesResponse:
    """A valid ``submit_columns`` answer: every whole-number column asked about is an amount."""
    names = [c["name"] for c in asked(request)["columns"] if c["type"] == "integer"]
    return tool_reply("submit_columns", {"codes": [], "amounts": names}, model=request.model)


def default_answer(request: MessagesRequest) -> MessagesResponse:
    tool = request.tools[0].name
    if tool == "submit_columns":
        return all_amounts(request)
    return good_dashboard(request) if tool == "submit_dashboard" else no_change(request)


class FakePlatform:
    def __init__(self, people: dict[str, tuple[uuid.UUID, str]]) -> None:
        # name -> (user id, display name); every person is in every test organization.
        self.people = people
        self.models = [ModelInfo(id="test/model-a"), ModelInfo(id="test/model-b")]
        self.requests: list[MessagesRequest] = []
        # Answers each AI request (or raises a kit GatewayError). A test sets its own, or
        # None when no AI call is expected.
        self.answer: Callable[[MessagesRequest], MessagesResponse] | None = default_answer
        # Raised by the member directory when set (e.g. DataMondo restricting it).
        self.directory_error: Exception | None = None
        # Dashboards registered with DataMondo (item_id -> item); raised when set.
        self.items: dict[str, dict[str, Any]] = {}
        self.items_error: Exception | None = None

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

    async def register_items(self, agent_pass: AgentPass | str, items: list[dict[str, Any]]):
        if self.items_error is not None:
            raise self.items_error
        for item in items:
            self.items[item["item_id"]] = dict(item)

    async def list_models(self, agent_pass: AgentPass | str) -> list[ModelInfo]:
        return list(self.models)

    async def send(
        self, agent_pass: AgentPass | str, request: MessagesRequest, **_: Any
    ) -> MessagesResponse:
        self.requests.append(request)
        if self.answer is None:
            raise AssertionError("This test did not expect an AI call")
        return self.answer(request)
