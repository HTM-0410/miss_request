"""Smoke tests for the Lab Coach monitoring MVP."""

from __future__ import annotations

import sys
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import AppConfig, DetectionConfig, KeywordsConfig, RoleConfig, SLAConfig
from src.detector import (
    detect_learner_candidates,
    is_lab_coach,
    link_coach_responses,
    is_staff,
)
from src.models import Author, Message, Request
from src.parser import parse_export
from src.pipeline import analyse, requests_to_dicts

from tests.fixtures import build_sample_messages


def make_config(**overrides) -> AppConfig:
    config = AppConfig(
        roles=RoleConfig(
            lab_coach_role_id="1527919799731228723",
            coach_role_id="1527919808862228652",
            mod_role_id="1527919786850390116",
            admin_role_id="1527919782658945129",
            bot_user_ids=("bot1",),
        ),
        detection=DetectionConfig(
            conversation_window_minutes=overrides.get("conversation_window_minutes", 120),
            high_confidence_threshold=overrides.get("high_confidence_threshold", 0.6),
            review_threshold=overrides.get("review_threshold", 0.3),
        ),
        sla=SLAConfig(
            miss_after_minutes=overrides.get("miss_after_minutes", 120),
            use_export_timestamp_as_now=True,
        ),
        keywords=KeywordsConfig(
            request_terms=("giúp", "ho tro", "lỗi", "không chạy", "nhờ", "hỏi", "lab coach"),
            ignore_terms=("chào", "hi"),
        ),
    )
    return config


class DetectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.messages = build_sample_messages()
        self.config = make_config()
        self.lab_coach_ids = {m.author.id for m in self.messages if is_lab_coach(m.author, self.config)}

    def test_detects_direct_mention_with_keyword(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        contents = [c.root_content for c in candidates]
        self.assertIn("Coach ơi cho em hỏi lỗi này xử lý sao?", contents)

    def test_detects_implicit_keyword_request(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        ids = {c.root_message_id for c in candidates}
        self.assertIn("m3", ids)
        self.assertIn("m5", ids)

    def test_ignores_greeting(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        ids = {c.root_message_id for c in candidates}
        self.assertNotIn("m6", ids)

    def test_ignores_bot_messages(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        ids = {c.root_message_id for c in candidates}
        self.assertNotIn("m7", ids)

    def test_links_coach_response_via_reply_chain(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        enriched = link_coach_responses(candidates, self.messages, self.config)
        target = next(r for r in enriched if r.root_message_id == "m1")
        self.assertEqual(target.status, "processed")
        self.assertIsNotNone(target.processed_by)
        self.assertEqual(target.processed_by.id, "c1")
        self.assertGreaterEqual(target.response_minutes or 0, 0)

    def test_marks_missed_when_no_coach_reply(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        enriched = link_coach_responses(candidates, self.messages, self.config)
        target = next(r for r in enriched if r.root_message_id == "m5")
        self.assertEqual(target.status, "missed")
        self.assertIsNone(target.processed_by)

    def test_confidence_scoring(self) -> None:
        candidates = detect_learner_candidates(self.messages, self.config, self.lab_coach_ids)
        enriched = link_coach_responses(candidates, self.messages, self.config)
        target = next(r for r in enriched if r.root_message_id == "m1")
        # Direct mention + keyword "lỗi" + "coach" => should be near max.
        self.assertGreaterEqual(target.confidence, 0.6)

    def test_staff_authors_are_excluded(self) -> None:
        # Build a message authored by an admin + a message by a learner.
        from datetime import datetime, timedelta, timezone
        admin_role = {"id": "1527919782658945129", "name": "Admin"}
        admin = Author(
            id="admin1",
            name="Admin",
            nickname="AdminOne",
            color=None,
            is_bot=False,
            role_names=("Admin",),
            role_ids=("1527919782658945129",),
        )
        base = datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc)
        admin_msg = Message(
            id="admin-msg",
            timestamp=base,
            type="Default",
            content="Cho mình hỏi khu lab coach hoạt động ra sao?",
            author=admin,
            reply_to_id=None,
            mention_ids=(),
            raw={},
        )
        candidates = detect_learner_candidates(
            self.messages + [admin_msg],
            self.config,
            self.lab_coach_ids,
        )
        ids = {c.root_message_id for c in candidates}
        self.assertNotIn("admin-msg", ids)
        self.assertTrue(is_staff(admin, self.config))


class UrlTests(unittest.TestCase):
    def test_request_discord_url_is_built(self) -> None:
        learner = Author(
            id="u1",
            name="U",
            nickname="U",
            color=None,
            is_bot=False,
            role_names=(),
            role_ids=(),
        )
        req = Request(
            request_id="req-1",
            root_message_id="1234567890",
            requester=learner,
            created_at=datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc),
            last_activity_at=datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc),
            root_content="?",
            message_ids=("1234567890",),
            is_direct_mention=False,
            has_reply_chain=False,
            detected_keywords=(),
            confidence=0.5,
            status="candidate",
            processed_by=None,
            processed_at=None,
            response_minutes=None,
            guild_id="999",
            channel_id="888",
        )
        self.assertEqual(
            req.discord_url,
            "https://discord.com/channels/999/888/1234567890",
        )
        self.assertEqual(len(req.conversation_urls), 1)

    def test_request_url_without_guild_is_none(self) -> None:
        learner = Author(
            id="u1",
            name="U",
            nickname="U",
            color=None,
            is_bot=False,
            role_names=(),
            role_ids=(),
        )
        req = Request(
            request_id="req-1",
            root_message_id="1234567890",
            requester=learner,
            created_at=datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc),
            last_activity_at=datetime(2026, 7, 23, 9, 0, tzinfo=timezone.utc),
            root_content="?",
            message_ids=("1234567890",),
            is_direct_mention=False,
            has_reply_chain=False,
            detected_keywords=(),
            confidence=0.5,
            status="candidate",
            processed_by=None,
            processed_at=None,
            response_minutes=None,
            channel_id="888",
        )
        # DM permalink: no guild id available, so use @me.
        self.assertEqual(
            req.discord_url,
            "https://discord.com/channels/@me/888/1234567890",
        )
        self.assertFalse(req.conversation_urls)

    def test_parser_attaches_channel_id_from_export(self) -> None:
        path = Path(__file__).resolve().parent.parent / "DATA channel..json"
        if not path.exists():
            self.skipTest(f"Real export not present at {path}")
        result = parse_export(path)
        # The export carries channel id 1527920177390293164 (see "channel.id").
        for m in result.messages:
            self.assertEqual(m.channel_id, "1527920177390293164")
            break

    def test_analyse_populates_guild_id_and_url(self) -> None:
        path = Path(__file__).resolve().parent.parent / "DATA channel..json"
        if not path.exists():
            self.skipTest(f"Real export not present at {path}")
        _, requests, debug = analyse(path, make_config())
        self.assertEqual(debug["guild_id"], "1526532830627102781")
        urls = {r.discord_url for r in requests if r.discord_url}
        self.assertTrue(any("https://discord.com/channels/1526532830627102781/" in u for u in urls))
        rows = requests_to_dicts(requests)
        self.assertTrue(all("discord_url" in row for row in rows))


class ParserTests(unittest.TestCase):
    def test_parses_real_export(self) -> None:
        path = Path(__file__).resolve().parent.parent / "DATA channel..json"
        if not path.exists():
            self.skipTest(f"Real export not present at {path}")
        result = parse_export(path)
        self.assertGreater(len(result.messages), 0)
        self.assertEqual(result.skipped, 0)
        # First message should be sorted ascending.
        self.assertLessEqual(
            result.messages[0].timestamp,
            result.messages[-1].timestamp,
        )

    def test_parser_rejects_invalid_payload(self) -> None:
        from src.parser import ParseError, load_export

        with self.assertRaises(ParseError):
            load_export(path=Path("does-not-exist.json"))
        # Bad payload should raise something (ParseError or JSONDecodeError).
        from json import JSONDecodeError

        with self.assertRaises((ParseError, JSONDecodeError)):
            load_export(path=Path(__file__))



if __name__ == "__main__":
    unittest.main()
