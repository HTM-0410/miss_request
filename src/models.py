"""Typed data models shared across the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class Author:
    """Discord author extracted from the export."""

    id: str
    name: str
    nickname: str
    color: Optional[str]
    is_bot: bool
    role_names: tuple[str, ...] = field(default_factory=tuple)
    role_ids: tuple[str, ...] = field(default_factory=tuple)

    @property
    def display_name(self) -> str:
        return self.nickname or self.name


@dataclass(frozen=True)
class Message:
    """Normalized Discord message."""

    id: str
    timestamp: datetime
    type: str
    content: str
    author: Author
    reply_to_id: Optional[str]
    mention_ids: tuple[str, ...]
    raw: dict = field(compare=False)
    channel_id: Optional[str] = None


@dataclass(frozen=True)
class Request:
    """A detected learner request and its conversation trace."""

    request_id: str
    root_message_id: str
    requester: Author
    created_at: datetime
    last_activity_at: datetime
    root_content: str
    message_ids: tuple[str, ...]
    is_direct_mention: bool
    has_reply_chain: bool
    detected_keywords: tuple[str, ...]
    confidence: float
    status: str  # processed | missed | needs_review
    processed_by: Optional[Author]
    processed_at: Optional[datetime]
    response_minutes: Optional[float]
    guild_id: Optional[str] = None
    channel_id: Optional[str] = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def discord_url(self) -> Optional[str]:
        """Return a permalink to the root message when guild/channel IDs are known."""

        if self.guild_id and self.channel_id:
            return (
                f"https://discord.com/channels/{self.guild_id}/{self.channel_id}/{self.root_message_id}"
            )
        if self.channel_id:
            return (
                f"https://discord.com/channels/@me/{self.channel_id}/{self.root_message_id}"
            )
        return None

    @property
    def conversation_urls(self) -> tuple[str, ...]:
        """Return permalinks for every message in the conversation, if available."""

        if not (self.guild_id and self.channel_id):
            return ()
        base = f"https://discord.com/channels/{self.guild_id}/{self.channel_id}"
        return tuple(f"{base}/{mid}" for mid in self.message_ids)
