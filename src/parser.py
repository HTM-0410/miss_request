"""Parse and normalize Discord Chat Exporter JSON dumps."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

from .models import Author, Message


class ParseError(ValueError):
    """Raised when the export cannot be parsed."""


def load_export(path: str | Path) -> dict:
    """Read a Discord export file from disk."""

    path = Path(path)
    if not path.exists():
        raise ParseError(f"Export file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def iter_messages(payload: dict) -> Iterator[dict]:
    """Yield raw message dictionaries from a Discord export payload."""

    if not isinstance(payload, dict):
        raise ParseError("Export root must be an object")
    messages = payload.get("messages")
    if not isinstance(messages, list):
        raise ParseError("Export must contain a 'messages' list")
    return iter(messages)


def _parse_timestamp(value: str) -> datetime:
    # Discord uses ISO-8601 with offset; keep the offset to preserve ordering.
    if not isinstance(value, str) or not value:
        raise ParseError(f"Invalid timestamp: {value!r}")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_author(raw: dict) -> Author:
    if not isinstance(raw, dict):
        raise ParseError("Author must be an object")
    roles = raw.get("roles") or []
    role_names = tuple(str(role.get("name", "")) for role in roles if isinstance(role, dict))
    role_ids = tuple(str(role.get("id", "")) for role in roles if isinstance(role, dict))
    return Author(
        id=str(raw.get("id", "")),
        name=str(raw.get("name", "")),
        nickname=str(raw.get("nickname", "") or ""),
        color=raw.get("color"),
        is_bot=bool(raw.get("isBot", False)),
        role_names=role_names,
        role_ids=role_ids,
    )


def parse_message(raw: dict, *, channel_id: Optional[str] = None) -> Message:
    if not isinstance(raw, dict):
        raise ParseError("Message must be an object")
    message_id = str(raw.get("id", ""))
    timestamp = _parse_timestamp(raw.get("timestamp", ""))
    type_ = str(raw.get("type", "Default"))
    content = str(raw.get("content", ""))
    author = parse_author(raw.get("author", {}))
    reference = raw.get("reference") or {}
    reply_to_id = str(reference.get("messageId")) if reference.get("messageId") else None
    mentions = raw.get("mentions") or []
    mention_ids = tuple(str(m.get("id")) for m in mentions if isinstance(m, dict) and m.get("id"))
    return Message(
        id=message_id,
        timestamp=timestamp,
        type=type_,
        content=content,
        author=author,
        reply_to_id=reply_to_id,
        mention_ids=mention_ids,
        channel_id=channel_id,
        raw=raw,
    )


def parse_messages(messages: Iterable[dict], *, channel_id: Optional[str] = None) -> list[Message]:
    """Parse a sequence of raw message dicts into ``Message`` objects.

    Invalid entries are skipped but counted so callers can warn the user.
    """

    parsed: list[Message] = []
    skipped = 0
    for raw in messages:
        try:
            parsed.append(parse_message(raw, channel_id=channel_id))
        except (ParseError, ValueError):
            skipped += 1
    parsed.sort(key=lambda m: m.timestamp)
    parsed.skipped_count = skipped  # type: ignore[attr-defined]
    return parsed


@dataclass
class ParseResult:
    payload: dict
    messages: list
    skipped: int = 0

    def __len__(self) -> int:  # convenience
        return len(self.messages)


def parse_export(path: str | Path) -> ParseResult:
    """Convenience helper: load and parse a Discord export file."""

    payload = load_export(path)
    raw_messages = list(iter_messages(payload))
    channel = payload.get("channel") if isinstance(payload, dict) else None
    channel_id = str(channel.get("id")) if isinstance(channel, dict) and channel.get("id") else None
    messages: list[Message] = []
    skipped = 0
    for raw in raw_messages:
        try:
            messages.append(parse_message(raw, channel_id=channel_id))
        except (ParseError, ValueError):
            skipped += 1
    messages.sort(key=lambda m: m.timestamp)
    return ParseResult(payload=payload, messages=messages, skipped=skipped)


def to_utc(dt: datetime) -> datetime:
    """Ensure the timestamp is timezone-aware in UTC."""

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
