"""Configuration loader."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml


@dataclass
class RoleConfig:
    lab_coach_role_id: str = "1527919799731228723"
    coach_role_id: str = "1527919808862228652"
    mod_role_id: str = "1527919786850390116"
    admin_role_id: str = "1527919782658945129"
    bot_user_ids: tuple[str, ...] = field(default_factory=tuple)
    # Specific user IDs that should always count as Lab Coach even if they
    # lack the Lab Coach role (e.g. senior coaches assigned ad-hoc).
    lab_coach_user_ids: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class DetectionConfig:
    conversation_window_minutes: int = 120
    high_confidence_threshold: float = 0.6
    review_threshold: float = 0.3


@dataclass
class SLAConfig:
    miss_after_minutes: int = 120
    use_export_timestamp_as_now: bool = True


@dataclass
class KeywordsConfig:
    request_terms: tuple[str, ...] = field(default_factory=tuple)
    ignore_terms: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class AppConfig:
    roles: RoleConfig = field(default_factory=RoleConfig)
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    sla: SLAConfig = field(default_factory=SLAConfig)
    keywords: KeywordsConfig = field(default_factory=KeywordsConfig)

    @property
    def bot_user_ids(self) -> set[str]:
        return set(self.roles.bot_user_ids)

    @property
    def lab_coach_role_id(self) -> str:
        return self.roles.lab_coach_role_id

    @property
    def lab_coach_user_ids(self) -> set[str]:
        return set(self.roles.lab_coach_user_ids)

    @property
    def coach_role_id(self) -> str:
        return self.roles.coach_role_id

    @property
    def staff_role_ids(self) -> set[str]:
        """Roles that mark a user as staff rather than a learner."""

        return {
            self.roles.mod_role_id,
            self.roles.admin_role_id,
        }


def load_config(path: str | Path | None = None) -> AppConfig:
    """Load configuration from YAML or fall back to defaults."""

    if path is None:
        path = Path(__file__).resolve().parent.parent / "config.yaml"
    path = Path(path)
    if not path.exists():
        return AppConfig()

    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    roles_raw = raw.get("roles", {}) or {}
    bots = tuple(roles_raw.get("bot_user_ids", []) or [])
    roles = RoleConfig(
        lab_coach_role_id=str(roles_raw.get("lab_coach_role_id", RoleConfig.lab_coach_role_id)),
        coach_role_id=str(roles_raw.get("coach_role_id", RoleConfig.coach_role_id)),
        mod_role_id=str(roles_raw.get("mod_role_id", RoleConfig.mod_role_id)),
        admin_role_id=str(roles_raw.get("admin_role_id", RoleConfig.admin_role_id)),
        bot_user_ids=bots,
        lab_coach_user_ids=tuple(
            str(uid) for uid in (roles_raw.get("lab_coach_user_ids") or []) if str(uid)
        ),
    )

    detection_raw = raw.get("detection", {}) or {}
    detection = DetectionConfig(
        conversation_window_minutes=int(detection_raw.get("conversation_window_minutes", 120)),
        high_confidence_threshold=float(detection_raw.get("high_confidence_threshold", 0.6)),
        review_threshold=float(detection_raw.get("review_threshold", 0.3)),
    )

    sla_raw = raw.get("sla", {}) or {}
    sla = SLAConfig(
        miss_after_minutes=int(sla_raw.get("miss_after_minutes", 120)),
        use_export_timestamp_as_now=bool(sla_raw.get("use_export_timestamp_as_now", True)),
    )

    keywords_raw = raw.get("keywords", {}) or {}
    keywords = KeywordsConfig(
        request_terms=_normalize_terms(keywords_raw.get("request_terms", [])),
        ignore_terms=_normalize_terms(keywords_raw.get("ignore_terms", [])),
    )

    return AppConfig(roles=roles, detection=detection, sla=sla, keywords=keywords)


def _normalize_terms(values: Iterable[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(sorted({str(v).strip().lower() for v in values if str(v).strip()}))
