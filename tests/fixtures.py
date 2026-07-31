"""Manual sample fixtures crafted from the Discord export."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from src.models import Author, Message


def _author(
    author_id: str,
    name: str,
    nickname: str,
    roles: Iterable[dict] | None = None,
    is_bot: bool = False,
) -> Author:
    roles = list(roles or [])
    return Author(
        id=author_id,
        name=name,
        nickname=nickname,
        color=None,
        is_bot=is_bot,
        role_names=tuple(r["name"] for r in roles),
        role_ids=tuple(r["id"] for r in roles),
    )


def _msg(
    message_id: str,
    author: Author,
    content: str,
    when: datetime,
    *,
    reply_to_id: str | None = None,
    mentions: Iterable[str] | None = None,
    type_: str = "Default",
) -> Message:
    return Message(
        id=message_id,
        timestamp=when,
        type=type_,
        content=content,
        author=author,
        reply_to_id=reply_to_id,
        mention_ids=tuple(mentions or []),
        raw={},
    )


def build_sample_messages() -> list[Message]:
    """Build a small conversation that exercises each detection rule."""

    base = datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc)
    coach_role = {"id": "1527919799731228723", "name": "Lab Coach"}
    learner_a = _author("u1", "LearnerA", "LearnerA")
    learner_b = _author("u2", "LearnerB", "LearnerB")
    learner_c = _author("u3", "LearnerC", "LearnerC")
    coach_lam = _author("c1", "Lam", "Lab coach - LamND", roles=[coach_role])
    coach_hoang = _author("c2", "Hoang", "Lab Coach - HoangHTB", roles=[coach_role])
    greeter = _author("u4", "Greeter", "Greeter")

    messages: list[Message] = [
        # 1. Direct mention request handled by a coach in the same thread.
        _msg(
            "m1",
            learner_a,
            "Coach ơi cho em hỏi lỗi này xử lý sao?",
            base,
            mentions=["c1"],
        ),
        _msg(
            "m2",
            coach_lam,
            "Bạn gửi code mình xem nhé.",
            base + timedelta(minutes=2),
            reply_to_id="m1",
        ),
        # 2. Implicit request via keyword, handled after a few minutes.
        _msg(
            "m3",
            learner_b,
            "mình đang bị lỗi không chạy được, nhờ xem giúp",
            base + timedelta(minutes=10),
        ),
        _msg(
            "m4",
            coach_hoang,
            "ok để mình check log",
            base + timedelta(minutes=12),
            reply_to_id="m3",
        ),
        # 3. Implicit request via keyword but no coach reply within SLA.
        _msg(
            "m5",
            learner_c,
            "Cho mình hỏi cách cài agent?",
            base + timedelta(hours=3),
        ),
        # 4. Pure greeting (low confidence, ignored).
        _msg(
            "m6",
            greeter,
            "chào cả nhà",
            base + timedelta(hours=4),
        ),
        # 5. Bot message should be ignored.
        _msg(
            "m7",
            _author("bot1", "TroLy", "Tro ly Kute", is_bot=True),
            "Bot broadcast",
            base + timedelta(hours=5),
        ),
    ]
    return messages


def load_real_export(path: str | Path) -> list[Message]:
    """Helper to load the real export as Message objects for sanity tests."""

    from src.parser import parse_export

    parsed = parse_export(path)
    return parsed.messages
