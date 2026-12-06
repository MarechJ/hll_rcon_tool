"""Scoped request registry. Source ownership is internal attribution, not authentication."""

import time
import uuid

from redis.exceptions import WatchError

from crcon_geofences import resolve_boundary
from rcon.geofences.models import (
    EffectiveProtection,
    ManualOverride,
    Protection,
    ProtectionKey,
    Registry,
    Scope,
    Settings,
    StoredRequest,
    fingerprint,
)


class GeoFenceService:
    @classmethod
    def for_rcon(cls, rcon, redis=None):
        from rcon.cache_utils import get_redis_client
        from rcon.user_config.utils import server_info_for_rcon

        info = server_info_for_rcon(rcon)
        return cls(
            redis if redis is not None else get_redis_client(),
            Scope(game=info.game, server_number=info.number),
        )

    def __init__(self, redis, scope: Scope, *, clock=time.time):
        self.redis = redis
        self.scope = scope
        self.clock = clock
        self.prefix = f"geofences:v1:{scope.game}:{scope.server_number}"
        self.state_key = f"{self.prefix}:requests"

    def _read(self, value) -> Registry:
        return Registry.model_validate_json(value) if value is not None else Registry()

    def registry(self) -> Registry:
        return self._read(self.redis.get(self.state_key))

    def _mutate(self, change):
        for _ in range(16):
            with self.redis.pipeline() as pipe:
                try:
                    pipe.watch(self.state_key)
                    registry = self._read(pipe.get(self.state_key))
                    updated = change(registry)
                    pipe.multi()
                    pipe.set(self.state_key, updated.model_dump_json())
                    pipe.execute()
                    return
                except WatchError:
                    continue
        raise RuntimeError(
            "GeoFence requests changed too frequently; retry the operation"
        )

    def source(self, source: str):
        # Bind a source once; callers cannot accidentally release a different source.
        ProtectionKey(source=source, protection_id="validate")
        if source == "manual":
            raise ValueError(
                "The manual source is reserved for administrator configuration"
            )
        return SourceRequests(self, source)

    def _upsert(self, protection: Protection, ttl_seconds: int):
        if protection.boundary.game != self.scope.game:
            raise ValueError("Boundary game does not match service scope")
        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int)
            or not 1 <= ttl_seconds <= 3600
        ):
            raise ValueError("Lease must be an integer from 1 to 3600 seconds")

        def change(registry):
            now = self.clock()
            active = [r for r in registry.requests if r.expires_at > now]
            previous = next(
                (r for r in active if r.protection.key == protection.key), None
            )
            revision = (
                previous.revision
                if previous and previous.protection.behaviour == protection.behaviour
                else uuid.uuid4().hex
            )
            requests = [r for r in active if r.protection.key != protection.key]
            if len(requests) >= 256:
                raise ValueError("Too many GeoFence requests")
            requests.append(
                StoredRequest(
                    protection=protection,
                    revision=revision,
                    expires_at=now + ttl_seconds,
                )
            )
            return registry.model_copy(update={"requests": tuple(requests)})

        self._mutate(change)

    def _release(self, key: ProtectionKey):
        self._mutate(
            lambda registry: registry.model_copy(
                update={
                    "requests": tuple(
                        r for r in registry.requests if r.protection.key != key
                    )
                }
            )
        )

    def set_manual_override(
        self,
        target: ProtectionKey,
        mode: str,
        *,
        by: str,
        round_id: str | None = None,
        persistent: bool = False,
        replacement: Protection | None = None,
    ):
        """Administrative API. External callers must pass existing permission checks.

        Default lifetime is the explicitly supplied verified round. Releasing an
        automatic request never removes its administrator's override.
        """
        if mode not in ("automatic", "force_on", "force_off"):
            raise ValueError("Unknown override mode")
        if mode != "automatic" and (persistent == (round_id is not None)):
            raise ValueError(
                "Supply a verified round ID or explicitly choose persistent"
            )
        if replacement is not None and replacement.boundary.game != self.scope.game:
            raise ValueError("Replacement game does not match service scope")
        if replacement is not None:
            replacement = replacement.model_copy(update={"round_id": round_id})
        override = ManualOverride(
            target=target,
            mode=mode,
            round_id=round_id if mode != "automatic" else None,
            replacement=replacement if mode != "automatic" else None,
            revision=uuid.uuid4().hex,
            by=by,
        )

        def change(registry):
            overrides = [o for o in registry.overrides if o.target != target]
            if override is not None:
                if len(overrides) >= 256:
                    raise ValueError("Too many GeoFence overrides")
                previous = next(
                    (o for o in registry.overrides if o.target == target), None
                )
                same = previous is not None and (
                    previous.mode,
                    previous.round_id,
                    previous.replacement.behaviour if previous.replacement else None,
                ) == (
                    override.mode,
                    override.round_id,
                    override.replacement.behaviour if override.replacement else None,
                )
                overrides.append(
                    override.model_copy(update={"revision": previous.revision})
                    if same
                    else override
                )
            return registry.model_copy(update={"overrides": tuple(overrides)})

        self._mutate(change)

    def resolve(self, settings: Settings, reference, round_id: str):
        """Return effective requests plus inspectable decisions, without controllers."""
        registry, now = self.registry(), self.clock()
        requested = {
            r.protection.key.value: (r.protection, r.revision, r.expires_at)
            for r in registry.requests
        }
        for protection in settings.manual:
            requested[protection.key.value] = (protection, protection.behaviour, None)
        overrides = {
            o.target.value: o
            for o in registry.overrides
            if o.round_id in (None, round_id)
        }
        effective, decisions = [], []
        for key in sorted(requested.keys() | overrides.keys()):
            protection, revision, expiry = requested.get(key, (None, None, None))
            override = overrides.get(key)
            if override and override.mode == "automatic":
                if protection is None:
                    continue
                # Keep an epoch marker after a manual stop is cleared. A queued
                # pre-stop action cannot become current again after rapid off/on.
                revision = fingerprint([revision, override.revision])
            state = "requested"
            geometry = {}
            if override and override.mode == "force_off":
                state = "suppressed"
            else:
                if override and override.mode == "force_on":
                    protection = override.replacement
                    revision = override.revision
                    expiry = None
                if protection is None:
                    state = "unavailable"
                elif expiry is not None and expiry <= now:
                    state = "expired"
                elif protection.round_id not in (None, round_id):
                    state = "other_round"
                elif protection.boundary.game != reference.game:
                    state = "other_game"
                elif protection.boundary.map_id not in (None, reference.map_id):
                    state = "other_map"
                elif (
                    protection.boundary.game_modes
                    and reference.game_mode not in protection.boundary.game_modes
                ):
                    state = "other_mode"
                elif (
                    protection.boundary.layer_ids
                    and reference.layer_id not in protection.boundary.layer_ids
                ):
                    state = "other_layer"
                elif not settings.enabled:
                    state = "disabled"
                else:
                    geometry = {
                        team: resolve_boundary(
                            protection.boundary, reference, team=team
                        ).reason
                        for team in protection.teams
                    }
                    state = (
                        "active"
                        if any(reason is None for reason in geometry.values())
                        else "unavailable"
                    )
                    if state == "active":
                        effective.append(
                            EffectiveProtection(
                                protection=protection,
                                revision=fingerprint([revision, settings.dry_run]),
                            )
                        )
            decisions.append(
                {
                    "key": key,
                    "state": state,
                    "geometry": geometry,
                    "expires_at": expiry,
                    "revision": revision,
                    "override": override.model_dump(mode="json") if override else None,
                    "requested": requested[key][0].model_dump(mode="json")
                    if key in requested
                    else None,
                    "effective": protection.model_dump(mode="json")
                    if state == "active"
                    else None,
                }
            )
        return tuple(effective), decisions

    def emit(self, kind: str, **data):
        import json

        self.redis.xadd(
            f"{self.prefix}:events",
            {"event": json.dumps({"kind": kind, "at": self.clock(), **data})},
            maxlen=500,
            approximate=True,
        )

    def get_status(self):
        import json

        value = self.redis.get(f"{self.prefix}:status")
        status = json.loads(value) if value else {"state": "not_running"}
        if status["state"] == "running" and not 0 <= self.clock() - status.get(
            "sample_at", 0
        ) <= status.get("max_sample_age_seconds", 0):
            status["state"] = "stale_data"
        return status

    def events(self, *, after: str | None = None, limit: int = 100):
        """Read ordered events through the API, without exposing Redis key formats."""
        import json
        import re

        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 500
        ):
            raise ValueError("Event limit must be an integer from 1 to 500")
        if after is not None and not re.fullmatch(r"[0-9]+-[0-9]+", after):
            raise ValueError("Invalid event cursor")
        rows = self.redis.xrange(
            f"{self.prefix}:events", min=f"({after}" if after else "-", count=limit
        )
        return [
            {
                "event_id": key.decode() if isinstance(key, bytes) else key,
                **json.loads(fields.get(b"event", fields.get("event"))),
            }
            for key, fields in rows
        ]


class SourceRequests:
    def __init__(self, service, source: str):
        self._service = service
        self.source = source

    def upsert_request(
        self,
        protection_id: str,
        *,
        boundary,
        label: str,
        response=None,
        ttl_seconds=15,
        **options,
    ):
        from rcon.geofences.models import Response

        protection = Protection(
            key=ProtectionKey(source=self.source, protection_id=protection_id),
            boundary=boundary,
            label=label,
            response=response or Response(),
            **options,
        )
        self._service._upsert(protection, ttl_seconds)

    def release_request(self, protection_id: str):
        self._service._release(
            ProtectionKey(source=self.source, protection_id=protection_id)
        )
