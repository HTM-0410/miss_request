"""Request detection and conversation linking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence

from .config import AppConfig
from .models import Author, Message, Request


@dataclass
class Conversation:
    """A learner request plus its follow-up messages."""

    root: Message
    related: list[Message]  # other messages in the same chain (excluding root)


def is_lab_coach(author: Author, config: AppConfig) -> bool:
    return (
        config.lab_coach_role_id in author.role_ids
        or author.id in config.lab_coach_user_ids
    )


def is_coach(author: Author, config: AppConfig) -> bool:
    return config.coach_role_id in author.role_ids


def is_staff(author: Author, config: AppConfig) -> bool:
    """True when the author is an admin/mod (not a learner to be served)."""

    return any(rid in author.role_ids for rid in config.staff_role_ids)


def is_bot(author: Author, config: AppConfig) -> bool:
    return author.is_bot or author.id in config.bot_user_ids


def _lower(text: str) -> str:
    return (text or "").lower()


def _is_ignore_only(content: str, config: AppConfig) -> bool:
    text = _lower(content).strip()
    if not text:
        return True
    cleaned = "".join(ch for ch in text if ch.isalnum() or ch.isspace())
    if not any(term in cleaned for term in config.keywords.ignore_terms):
        return False
    return not any(term in cleaned for term in config.keywords.request_terms)


def _has_any(text: str, terms: Sequence[str]) -> list[str]:
    cleaned = "".join(ch for ch in _lower(text) if ch.isalnum() or ch.isspace())
    return [t for t in terms if t in cleaned]


def _mentions_lab_coach(message: Message, lab_coach_ids: set[str], config: AppConfig) -> bool:
    if any(mid in lab_coach_ids for mid in message.mention_ids):
        return True
    # The export can show @-mentions inside the content even when the
    # mentions[] list is empty (e.g. when Discord fails to parse user IDs).
    text = _lower(message.content)
    return "lab coach" in text or "@lab" in text


def detect_learner_candidates(
    messages: Sequence[Message],
    config: AppConfig,
    lab_coach_ids: Iterable[str],
) -> list[Request]:
    """Detect learner requests without yet linking Lab Coach responses.

    The output is later enriched by :func:`link_coach_responses`.
    """

    lab_coach_set = set(lab_coach_ids)
    candidates: list[Message] = []
    for msg in messages:
        if is_bot(msg.author, config):
            continue
        if is_lab_coach(msg.author, config):
            continue
        if is_staff(msg.author, config):
            continue
        if msg.type and msg.type not in {"Default", "Reply"}:
            continue

        content = msg.content or ""
        direct = _mentions_lab_coach(msg, lab_coach_set, config)
        keywords = _has_any(content, config.keywords.request_terms)
        reply_to_self_or_coach = msg.reply_to_id is not None and not direct
        if not (direct or keywords or reply_to_self_or_coach):
            continue
        if _is_ignore_only(content, config):
            continue

        candidates.append(msg)

    requests = [_build_request(msg, config, lab_coach_set) for msg in candidates]
    return requests


def _build_request(message: Message, config: AppConfig, lab_coach_set: set[str]) -> Request:
    direct = _mentions_lab_coach(message, lab_coach_set, config)
    keywords = _has_any(message.content or "", config.keywords.request_terms)
    has_reply = message.reply_to_id is not None

    score = 0.0
    if direct:
        score += 0.7
    if keywords:
        score += 0.35
    elif has_reply:
        score += 0.1
    if has_reply and not direct:
        score += 0.05
    confidence = min(1.0, score)

    status = "needs_review"
    if confidence >= config.detection.high_confidence_threshold:
        status = "candidate"
    elif confidence < config.detection.review_threshold:
        status = "low_confidence"

    return Request(
        request_id=f"req-{message.id}",
        root_message_id=message.id,
        requester=message.author,
        created_at=message.timestamp,
        last_activity_at=message.timestamp,
        root_content=message.content,
        message_ids=(message.id,),
        is_direct_mention=direct,
        has_reply_chain=has_reply,
        detected_keywords=tuple(keywords),
        confidence=round(confidence, 3),
        status=status,
        processed_by=None,
        processed_at=None,
        response_minutes=None,
        channel_id=message.channel_id,
    )


def _reply_targets(message: Message, by_id: dict[str, Message]) -> list[Message]:
    """Return ancestor messages that this message replies to (transitively)."""

    chain: list[Message] = []
    seen: set[str] = set()
    current = message
    while current and current.reply_to_id and current.reply_to_id not in seen:
        parent = by_id.get(current.reply_to_id)
        if parent is None:
            break
        chain.append(parent)
        seen.add(parent.id)
        current = parent
    return chain


def _latest_learner_message(root: Message, related: Sequence[Message]) -> Message | None:
    """Return the most recent message authored by the learner in the thread."""

    learner_id = root.author.id
    latest: Message | None = None
    for msg in (root, *related):
        if msg.author.id != learner_id:
            continue
        if latest is None or msg.timestamp > latest.timestamp:
            latest = msg
    return latest


def link_coach_responses(
    requests: Sequence[Request],
    messages: Sequence[Message],
    config: AppConfig,
    now: datetime | None = None,
    guild_id: Optional[str] = None,
) -> list[Request]:
    """Decorate candidate requests with the first Lab Coach reply and status.

    The function links via:
      1. Reply chain (transitive) when the learner explicitly replied to a
         coach message or vice versa.
      2. Conversation window: a later message from the same learner without a
         direct reference still counts as part of the same thread.
    """

    if not requests:
        return []

    by_id = {m.id: m for m in messages}
    lab_coach_ids = {m.author.id for m in messages if is_lab_coach(m.author, config)}
    sorted_messages = sorted(messages, key=lambda m: m.timestamp)

    # Pre-compute the set of candidate root IDs for fast membership checks.
    candidate_ids = {req.root_message_id for req in requests}

    enriched: list[Request] = []
    for req in requests:
        root = by_id.get(req.root_message_id)
        if root is None:
            enriched.append(req)
            continue

        related = _gather_followups(root, sorted_messages, by_id, config)
        message_ids = tuple({root.id, *(m.id for m in related)})

        processed_by, processed_at = _first_coach_reply(root, related, by_id, config, lab_coach_ids)
        last_activity = max((m.timestamp for m in (root, *related)), default=root.timestamp)
        response_minutes: float | None = None
        anchor_message = _latest_learner_message(root, related) or root
        if processed_at is not None:
            response_minutes = round(
                (processed_at - anchor_message.timestamp).total_seconds() / 60.0, 2
            )
            if response_minutes < 0:
                # The coach replied earlier in the thread than the latest
                # learner follow-up: still treat as processed but use the
                # time since the latest learner message.
                response_minutes = 0.0

        anchor = now or (max(m.timestamp for m in messages) if messages else root.timestamp)
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=timezone.utc)
        elif anchor.tzinfo != timezone.utc:
            anchor = anchor.astimezone(timezone.utc)

        if processed_by is not None:
            status = "processed"
        else:
            minutes_since = (anchor - root.timestamp).total_seconds() / 60.0
            status = "missed" if minutes_since >= config.sla.miss_after_minutes else req.status

        notes: list[str] = []
        if processed_by is not None and processed_by.id not in {a.id for a in (req.requester,)}:
            if processed_by.id not in {req.requester.id}:
                notes.append("handled_by_different_coach" if False else "first_lab_coach_reply")
        if not req.is_direct_mention and not req.detected_keywords and not req.has_reply_chain:
            notes.append("weak_signal")

        enriched.append(
            Request(
                request_id=req.request_id,
                root_message_id=req.root_message_id,
                requester=req.requester,
                created_at=req.created_at,
                last_activity_at=last_activity,
                root_content=req.root_content,
                message_ids=message_ids,
                is_direct_mention=req.is_direct_mention,
                has_reply_chain=req.has_reply_chain or bool(related),
                detected_keywords=req.detected_keywords,
                confidence=req.confidence,
                status=status,
                processed_by=processed_by,
                processed_at=processed_at,
                response_minutes=response_minutes,
                guild_id=guild_id,
                channel_id=root.channel_id,
                notes=tuple(notes),
            )
        )

    return enriched


def _gather_followups(
    root: Message,
    sorted_messages: Sequence[Message],
    by_id: dict[str, Message],
    config: AppConfig,
) -> list[Message]:
    """Collect messages that belong to the same conversation as ``root``."""

    window = timedelta(minutes=config.detection.conversation_window_minutes)
    followups: list[Message] = []
    for msg in sorted_messages:
        if msg.id == root.id:
            continue
        if msg.timestamp <= root.timestamp:
            continue
        if msg.timestamp - root.timestamp > window:
            continue
        if _is_in_same_thread(msg, root, by_id):
            followups.append(msg)
    return followups


def _is_in_same_thread(message: Message, root: Message, by_id: dict[str, Message]) -> bool:
    """Decide whether ``message`` belongs to the same conversation as ``root``."""

    if message.reply_to_id is not None:
        ancestor_messages = _reply_targets(message, by_id)
        ancestor_ids = {a.id for a in ancestor_messages}
        if root.id in ancestor_ids:
            return True
        for ancestor in ancestor_messages:
            if ancestor.reply_to_id == root.id:
                return True
        return False
    # No explicit reply: associate if same author and close in time.
    return message.author.id == root.author.id


def _first_coach_reply(
    root: Message,
    related: Sequence[Message],
    by_id: dict[str, Message],
    config: AppConfig,
    lab_coach_ids: set[str],
) -> tuple[Author | None, datetime | None]:
    """Return the first Lab Coach that replied in the conversation."""

    candidates: list[Message] = []
    for msg in related:
        author = msg.author
        if is_lab_coach(author, config) and not is_bot(author, config):
            candidates.append(msg)
        elif msg.reply_to_id:
            # Look at the chain in case the coach message is the parent.
            for ancestor in _reply_targets(msg, by_id):
                if is_lab_coach(ancestor.author, config) and not is_bot(ancestor.author, config):
                    candidates.append(ancestor)
    if not candidates:
        return None, None
    candidates.sort(key=lambda m: m.timestamp)
    chosen = candidates[0]
    return chosen.author, chosen.timestamp
