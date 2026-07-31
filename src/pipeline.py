"""High-level orchestration helpers used by the dashboard and the CLI."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import AppConfig
from .detector import detect_learner_candidates, link_coach_responses, is_lab_coach
from .models import Request
from .parser import ParseResult, parse_export


def analyse(
    path: str | Path,
    config: AppConfig,
) -> tuple[ParseResult, list[Request], dict]:
    """Run the full pipeline and return (parse_result, requests, debug_info)."""

    parsed = parse_export(path)
    messages = parsed.messages
    lab_coach_ids = {m.author.id for m in messages if is_lab_coach(m.author, config)}
    candidates = detect_learner_candidates(messages, config, lab_coach_ids)
    guild = parsed.payload.get("guild") if isinstance(parsed.payload, dict) else None
    guild_id = str(guild.get("id")) if isinstance(guild, dict) and guild.get("id") else None
    requests = link_coach_responses(
        candidates, messages, config, guild_id=guild_id
    )
    debug = {
        "lab_coach_ids": sorted(lab_coach_ids),
        "lab_coach_count": len(lab_coach_ids),
        "candidate_count": len(candidates),
        "skipped_message_count": parsed.skipped,
        "message_count": len(messages),
        "earliest_message": messages[0].timestamp if messages else None,
        "latest_message": messages[-1].timestamp if messages else None,
        "guild_id": guild_id,
        "channel_id": messages[0].channel_id if messages else None,
    }
    return parsed, requests, debug


def filter_requests(
    requests: Iterable[Request],
    *,
    statuses: Iterable[str] | None = None,
    requester_ids: Iterable[str] | None = None,
    coach_ids: Iterable[str] | None = None,
    min_confidence: float | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[Request]:
    """Return requests that match the supplied filters."""

    result: list[Request] = []
    statuses = set(statuses) if statuses else None
    requester_ids = set(requester_ids) if requester_ids else None
    coach_ids = set(coach_ids) if coach_ids else None
    for req in requests:
        if statuses and req.status not in statuses:
            continue
        if requester_ids and req.requester.id not in requester_ids:
            continue
        if coach_ids:
            handler = req.processed_by.id if req.processed_by else None
            if handler not in coach_ids:
                continue
        if min_confidence is not None and req.confidence < min_confidence:
            continue
        if date_from and req.created_at < date_from:
            continue
        if date_to and req.created_at > date_to:
            continue
        result.append(req)
    return result


def requests_to_dicts(requests: Iterable[Request]) -> list[dict]:
    """Flatten requests for pandas/Streamlit consumption."""

    rows: list[dict] = []
    for req in requests:
        rows.append(
            {
                "request_id": req.request_id,
                "root_message_id": req.root_message_id,
                "requester_id": req.requester.id,
                "requester_name": req.requester.display_name,
                "created_at": req.created_at,
                "last_activity_at": req.last_activity_at,
                "root_content": req.root_content,
                "status": req.status,
                "confidence": req.confidence,
                "is_direct_mention": req.is_direct_mention,
                "has_reply_chain": req.has_reply_chain,
                "detected_keywords": ", ".join(req.detected_keywords),
                "processed_by_id": req.processed_by.id if req.processed_by else None,
                "processed_by_name": req.processed_by.display_name if req.processed_by else None,
                "processed_at": req.processed_at,
                "response_minutes": req.response_minutes,
                "message_ids": ", ".join(req.message_ids),
                "notes": ", ".join(req.notes),
                "guild_id": req.guild_id,
                "channel_id": req.channel_id,
                "discord_url": req.discord_url,
            }
        )
    return rows


def export_payload(requests: Iterable[Request]) -> list[dict]:
    """Return requests as fully serialisable dictionaries."""

    out: list[dict] = []
    for req in requests:
        item = asdict(req)
        # Convert dataclass instances of Author into plain dicts.
        item["requester"] = asdict(req.requester)
        if req.processed_by is not None:
            item["processed_by"] = asdict(req.processed_by)
        out.append(item)
    return out
