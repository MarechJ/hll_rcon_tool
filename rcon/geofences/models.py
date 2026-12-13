"""Typed automod requests and observations, separate from geometry definitions."""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from crcon_geofences import Boundary, MapReference
from crcon_geofences.models import Game, Identifier, Model, Number, Position, Side

KeyPart = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Scope(Model):
    game: Game
    server_number: Annotated[int, Field(strict=True, ge=1)]


class ProtectionKey(Model):
    source: KeyPart
    protection_id: KeyPart

    @property
    def value(self) -> str:
        return f"{self.source}/{self.protection_id}"


class Response(Model):
    action: Literal["observe", "warn", "punish"] = "observe"
    grace_seconds: Annotated[Number, Field(ge=0, le=600)] = 15
    warning_count: Annotated[int, Field(strict=True, ge=1, le=10)] = 1
    punishments_before_kick: Annotated[int, Field(strict=True, ge=1, le=100)] | None = (
        None
    )
    reset_after_seconds: Annotated[Number, Field(ge=5, le=3600)] = 120
    cooldown_seconds: Annotated[Number, Field(ge=1, le=3600)] = 30
    tolerance_cm: Annotated[Number, Field(ge=0, le=1000)] = 200
    dry_run: bool = False


class Exemptions(Model):
    player_ids: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()
    through_level: Annotated[int, Field(strict=True, ge=0)] | None = None


class Protection(Model):
    key: ProtectionKey
    boundary: Boundary
    response: Response = Response()
    teams: Annotated[tuple[Side, ...], Field(min_length=1)] = ("allies", "axis")
    exemptions: Exemptions = Exemptions()
    label: Identifier
    reason: str = ""
    round_id: str | None = None

    @property
    def behaviour(self) -> str:
        return fingerprint(self.model_dump(mode="json", exclude={"label", "reason"}))


class StoredRequest(Model):
    protection: Protection
    revision: str
    expires_at: Number


class ManualOverride(Model):
    target: ProtectionKey
    mode: Literal["automatic", "force_on", "force_off"]
    round_id: str | None = None  # None is an explicitly persistent override.
    replacement: Protection | None = None
    revision: str
    by: Identifier

    @model_validator(mode="after")
    def valid_replacement(self) -> Self:
        if self.mode == "force_on" and self.replacement is None:
            raise ValueError("Force-on requires a boundary and response")
        if self.replacement is not None and self.replacement.key != self.target:
            raise ValueError("An override must name its exact target")
        return self


class Registry(Model):
    version: Literal[1] = 1
    requests: tuple[StoredRequest, ...] = ()
    overrides: tuple[ManualOverride, ...] = ()

    @model_validator(mode="after")
    def unique_keys(self) -> Self:
        requests = [r.protection.key.value for r in self.requests]
        overrides = [o.target.value for o in self.overrides]
        if len(requests) != len(set(requests)) or len(overrides) != len(set(overrides)):
            raise ValueError("Registry protection keys must be unique")
        return self


class EffectiveProtection(Model):
    protection: Protection
    revision: str


class Settings(Model):
    enabled: bool = False
    dry_run: bool = True
    poll_seconds: Annotated[Number, Field(ge=0.5, le=5)] = 1
    max_sample_age_seconds: Annotated[Number, Field(ge=1, le=10)] = 3
    manual: tuple[Protection, ...] = ()

    @model_validator(mode="after")
    def valid_manual(self) -> Self:
        keys = [p.key.value for p in self.manual]
        if len(keys) != len(set(keys)):
            raise ValueError("Manual protection keys must be unique")
        if any(p.key.source != "manual" for p in self.manual):
            raise ValueError("Configured protections must use source 'manual'")
        if self.max_sample_age_seconds < self.poll_seconds:
            raise ValueError("Sample age must be at least the polling interval")
        return self


class Player(Model):
    id: Identifier
    name: str
    team: Side | None
    role: str | None
    level: Annotated[int, Field(strict=True, ge=0)] = 0
    flags: tuple[str, ...] = ()
    position: Position
    deaths: Annotated[int, Field(strict=True, ge=0)] = 0


class Snapshot(Model):
    reference: MapReference
    round_id: Identifier
    session_at: Number
    players_at: Number
    players: tuple[Player, ...]

    @model_validator(mode="after")
    def unique_players(self) -> Self:
        ids = [p.id for p in self.players]
        if len(ids) != len(set(ids)):
            raise ValueError("Player IDs must be unique within a snapshot")
        return self

    @property
    def context(self):
        return (self.reference.game, self.reference.layer_id, self.round_id)

    def fresh(self, now: float, max_age: float) -> bool:
        return all(
            0 <= now - stamp <= max_age for stamp in (self.session_at, self.players_at)
        )


class Intent(Model):
    action_id: Identifier
    kind: Literal["warning", "punishment", "kick"]
    player: Player
    keys: tuple[str, ...]
    revisions: tuple[str, ...]
    episodes: tuple[str, ...]
    message: str
    dry_run: bool
    observed_at: Number
    round_id: str


class Offence(BaseModel):
    """Mutable progress, separate from fresh position/active-violation evidence."""

    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, allow_inf_nan=False
    )
    player_id: Identifier
    key: Identifier
    revision: Identifier
    episode_id: Identifier
    last_seen: Number
    elapsed: Annotated[Number, Field(ge=0)] = 0
    warnings: Annotated[int, Field(strict=True, ge=0)] = 0
    punishments: Annotated[int, Field(strict=True, ge=0)] = 0
    warned_at: Number | None = None
    observed_at: Number | None = None
    permitted: bool = False
    clean_elapsed: Annotated[Number, Field(ge=0)] = 0
    warning_retry_at: Number = 0
    action_retry_at: Number = 0
    action_until: Number = 0
    action_life: Annotated[int, Field(strict=True, ge=0)] | None = None
    retention_seconds: Annotated[Number, Field(ge=600, le=3600)] = 600
    last_completed: Identifier | None = None


class Cooldown(Model):
    player_id: Identifier
    dry_run: bool
    life: Annotated[int, Field(strict=True, ge=0)]
    until: Number


class ActionClaim(Model):
    token: Identifier
    life: Annotated[int, Field(strict=True, ge=0)]
    until: Number


class OffenceState(Model):
    version: Literal[1] = 1
    context: tuple[Game, str, str] | None = None
    records: tuple[Offence, ...] = ()
    cooldowns: tuple[Cooldown, ...] = ()

    @model_validator(mode="after")
    def unique_records(self) -> Self:
        keys = [(record.player_id, record.key) for record in self.records]
        if len(keys) != len(set(keys)):
            raise ValueError("Offence records must have unique player/protection keys")
        cooldowns = [(c.player_id, c.dry_run) for c in self.cooldowns]
        if len(cooldowns) != len(set(cooldowns)):
            raise ValueError("Cooldowns must have unique player/mode keys")
        return self
