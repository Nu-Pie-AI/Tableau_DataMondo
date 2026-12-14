"""The example feature's AI step (docs/spec.md section 5): a title and tags for a note.

The model decides the title and which tags fit. Code checks the answer: the shape, lengths,
and that every tag quotes words that really are in the note. A tag without such evidence is
dropped. No word lists: what a note is about is the model's call, checked against the note.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from datamondo_agent_kit import Tool

from app.core.ai_step import AiStep

MAX_TITLE = 80
MAX_TAGS = 3
MAX_TAG = 30

TOOL = Tool(
    name="submit_note_summary",
    description="Submit a title and tags for the note.",
    input_schema={
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": f"A short title for the note, at most {MAX_TITLE} characters, "
                "in the language of the note.",
            },
            "tags": {
                "type": "array",
                "description": f"Up to {MAX_TAGS} topics of the note.",
                "items": {
                    "type": "object",
                    "properties": {
                        "tag": {
                            "type": "string",
                            "description": f"One or two words, at most {MAX_TAG} characters.",
                        },
                        "evidence": {
                            "type": "string",
                            "description": "Exact words copied from the note that show this "
                            "topic.",
                        },
                    },
                    "required": ["tag", "evidence"],
                },
            },
        },
        "required": ["title", "tags"],
    },
)


@dataclass(frozen=True, slots=True)
class NoteSummary:
    title: str
    tags: list[str]


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def in_text(evidence: str, text: str) -> bool:
    """Whether the quoted words appear in the text (ignoring case and spacing)."""
    quote = _squash(evidence)
    return bool(quote) and quote in _squash(text)


def check_summary(arguments: dict[str, Any], text: str) -> tuple[NoteSummary | None, list[str]]:
    problems: list[str] = []
    title = arguments.get("title")
    if not isinstance(title, str) or not title.strip():
        problems.append("title must be a short title for the note")
    elif len(title.strip()) > MAX_TITLE:
        problems.append(f"title must be at most {MAX_TITLE} characters")
    raw_tags = arguments.get("tags")
    if not isinstance(raw_tags, list):
        problems.append("tags must be a list")
        raw_tags = []
    tags: list[str] = []
    for index, item in enumerate(raw_tags[:MAX_TAGS]):
        if not isinstance(item, dict):
            problems.append(f"tags[{index}] must be an object with tag and evidence")
            continue
        tag, evidence = item.get("tag"), item.get("evidence")
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > MAX_TAG:
            problems.append(f"tags[{index}].tag must be one or two words")
            continue
        if not isinstance(evidence, str):
            problems.append(f"tags[{index}].evidence must be words copied from the note")
            continue
        # Code checks the AI: a tag needs words that really are in the note.
        if in_text(evidence, text) and tag.strip().lower() not in tags:
            tags.append(tag.strip().lower())
    if problems:
        return None, problems
    return NoteSummary(title=title.strip(), tags=tags), []


SUMMARY = AiStep(
    name="note_summary",
    tool=TOOL,
    instructions=(
        "You give a title and topic tags to a short note a colleague posted for their team. "
        "For every tag, quote in evidence the exact words of the note that show it. "
        "Don't quote words that aren't in the note."
    ),
    check=check_summary,
)
