"""The example feature: notes with an AI title and tags. Replace with your feature's tests."""

from __future__ import annotations

from datamondo_agent_kit import CreditsInsufficient
from sqlalchemy import select

from app.core.models import AiUsage
from app.tableau_builder.ai import check_summary
from tests.conftest import ORG_B
from tests.fakes import text_of, tool_reply

NOTE = "Release 4.2 moved to Thursday because the payments review needs one more day."


async def test_a_note_gets_the_ais_title_and_tags(client, as_, platform, db):
    response = await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))
    assert response.status_code == 201
    note = response.json()["note"]
    assert note["title"] == "Release 4.2 moved"
    assert note["tags"] == ["release"]
    assert note["ai_checked"] is True
    assert note["author"]["display_name"] == "Ana"
    assert platform.requests[0].metadata == {"step": "note_summary", "kind": "note_summary"}
    async with db() as session:
        usage = (await session.scalars(select(AiUsage))).all()
        assert [(u.step, u.ok, u.input_tokens) for u in usage] == [("note_summary", True, 100)]


async def test_a_tag_whose_evidence_is_not_in_the_note_is_dropped(client, as_, platform):
    platform.answer = lambda request: tool_reply(
        "submit_note_summary",
        {
            "title": "Release moved",
            "tags": [
                {"tag": "Payments", "evidence": "payments review"},
                {"tag": "Budget", "evidence": "the budget was cut"},
            ],
        },
    )
    note = (await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))).json()["note"]
    assert note["tags"] == ["payments"]


async def test_a_malformed_answer_is_repaired(client, as_, platform, db):
    answers = iter(
        [
            tool_reply("submit_note_summary", {"title": "", "tags": "release"}),
            tool_reply("submit_note_summary", {"title": "Release moved", "tags": []}),
        ]
    )
    platform.answer = lambda request: next(answers)
    note = (await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))).json()["note"]
    assert note["title"] == "Release moved"
    feedback = platform.requests[1].messages[-1].content
    assert "title must be a short title" in feedback
    async with db() as session:
        outcomes = [u.error_code for u in (await session.scalars(select(AiUsage))).all()]
        assert outcomes == ["repair", None]


async def test_without_ai_the_note_is_kept_with_its_first_words(client, as_, platform, db):
    def refuse(request):
        raise CreditsInsufficient("credits_insufficient", "No credits", status=402)

    platform.answer = refuse
    response = await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))
    assert response.status_code == 201
    note = response.json()["note"]
    assert note["ai_checked"] is False
    assert note["title"] == "Release 4.2 moved to Thursday because the payments"
    assert note["tags"] == []
    async with db() as session:
        usage = await session.scalar(select(AiUsage))
        assert usage.error_code == "credits_insufficient"


async def test_the_model_asked_for_is_used_when_enabled(client, as_, platform):
    await client.post("/notes", json={"text": NOTE, "model": "test/model-b"}, headers=as_("ana"))
    await client.post("/notes", json={"text": NOTE, "model": "other/model"}, headers=as_("ana"))
    assert [r.model for r in platform.requests] == ["test/model-b", "test/model-a"]
    assert text_of(platform.requests[0]) == NOTE


async def test_too_short_a_note_is_refused_without_an_ai_call(client, as_, platform):
    platform.answer = None
    response = await client.post("/notes", json={"text": "hi"}, headers=as_("ana"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "note_length"


async def test_notes_stay_in_their_organization(client, as_):
    await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))
    mine = (await client.get("/notes", headers=as_("bea"))).json()["notes"]
    theirs = (await client.get("/notes", headers=as_("cat", org=ORG_B))).json()["notes"]
    assert len(mine) == 1
    assert mine[0]["can_delete"] is False
    assert theirs == []


async def test_only_the_author_or_an_admin_deletes(client, as_):
    note = (await client.post("/notes", json={"text": NOTE}, headers=as_("ana"))).json()["note"]
    path = f"/notes/{note['id']}"
    assert (await client.delete(path, headers=as_("bea"))).status_code == 403
    assert (await client.delete(path, headers=as_("cat", org=ORG_B))).status_code == 404
    assert (await client.delete(path, headers=as_("bea", role="admin"))).status_code == 204
    assert (await client.get("/notes", headers=as_("ana"))).json()["notes"] == []


def test_check_summary_rules():
    good, problems = check_summary({"title": "Release", "tags": []}, NOTE)
    assert good is not None and problems == []
    bad, problems = check_summary({"title": "x" * 81, "tags": [{"tag": "a"}]}, NOTE)
    assert bad is None
    assert problems == [
        "title must be at most 80 characters",
        "tags[0].evidence must be words copied from the note",
    ]
    spaced, _ = check_summary(
        {"title": "R", "tags": [{"tag": "Payments", "evidence": "PAYMENTS   review"}]}, NOTE
    )
    assert spaced.tags == ["payments"]
