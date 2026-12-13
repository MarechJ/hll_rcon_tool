"""One GeoFence enforcer hosted inside the existing automod process."""

import json
import logging
import math
import time
import uuid

import hllrcon
from pydantic import ValidationError
from redis.exceptions import WatchError

from crcon_geofences import get_map_reference
from rcon.geofences.engine import GeoFenceEngine
from rcon.geofences.history import OffenceStore
from rcon.geofences.models import Player, Scope, Snapshot, fingerprint
from rcon.geofences.service import GeoFenceService
from rcon.maps import Team
from rcon.user_config.geofences import GeoFenceUserConfig
from rcon.user_config.utils import server_info_for_rcon

logger = logging.getLogger(__name__)
AUTHOR = "AutoMod_GeoFence"


class ContextUnavailable(ValueError):
    """A known telemetry limitation that can be explained in operator status."""


def verified_round(history, layer_id: str, now: float) -> str | None:
    """Full history start identifies same-map rounds; phase timers do not."""
    if (
        not history
        or history.get("guessed") is not False
        or history.get("end") is not None
    ):
        return None
    start = history.get("start")
    if (
        isinstance(start, bool)
        or not isinstance(start, (int, float))
        or not math.isfinite(start)
        or not 0 < start <= now
    ):
        return None
    if (
        not isinstance(history.get("name"), str)
        or history["name"].casefold() != layer_id.casefold()
    ):
        return None
    return fingerprint([layer_id.casefold(), start])


class GeoFenceAutomod:
    def __init__(
        self, rcon, redis, *, load_settings=None, history=None, clock=time.time
    ):
        info = server_info_for_rcon(rcon)
        self.rcon, self.redis, self.clock = rcon, redis, clock
        self.scope = Scope(game=info.game, server_number=info.number)
        self.service = GeoFenceService(redis, self.scope, clock=clock)
        self.engine = GeoFenceEngine()
        self.token = uuid.uuid4().hex
        self.lock_key = f"{self.service.prefix}:enforcer"
        self.offences = OffenceStore(
            redis, self.service.prefix, self.lock_key, self.token, clock=clock
        )
        self._state_loaded = False
        self.load_settings = load_settings or (
            lambda: GeoFenceUserConfig.load_from_db(
                default_on_validation_error=False,
                game=info.game,
                server_number=info.number,
            )
        )
        if history is None:
            from rcon.utils import MapsHistory

            def history():
                return MapsHistory().get_current_map()

        self.history = history
        self.last_decisions = None
        self.last_action_seconds = 0.0

    def _own(self):
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key)
                if pipe.get(self.lock_key) not in (
                    None,
                    self.token,
                    self.token.encode(),
                ):
                    return False
                pipe.multi()
                pipe.set(self.lock_key, self.token, ex=60)
                pipe.execute()
                return True
            except WatchError:
                return False

    def close(self):
        self._state_loaded = False
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key)
                if pipe.get(self.lock_key) in (self.token, self.token.encode()):
                    pipe.multi()
                    pipe.delete(self.lock_key)
                    pipe.execute()
            except WatchError:
                pass

    def _publish(self, state, **data):
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key)
                if pipe.get(self.lock_key) not in (self.token, self.token.encode()):
                    return False
                pipe.multi()
                pipe.set(
                    f"{self.service.prefix}:status",
                    json.dumps(
                        {
                            "state": state,
                            "updated_at": self.clock(),
                            "scope": self.scope.model_dump(),
                            "violations": len(self.engine.violations),
                            "offence_episodes": len(self.engine.records),
                            **data,
                        }
                    ),
                    ex=60,
                )
                pipe.execute()
                return True
            except WatchError:
                return False

    def _transitions(self, decisions, round_id=None):
        if self.last_decisions is None:
            previous = self.service.get_status()
            self.last_decisions = {
                d["key"]: d["state"] for d in previous.get("decisions", ())
            }
        for decision in decisions:
            key, state = decision["key"], decision["state"]
            if self.last_decisions.get(key) != state:
                self.service.emit(
                    "protection_transition", key=key, state=state, round_id=round_id
                )
        for key in self.last_decisions.keys() - {d["key"] for d in decisions}:
            self.service.emit(
                "protection_transition", key=key, state="released", round_id=round_id
            )
        self.last_decisions = {d["key"]: d["state"] for d in decisions}

    def _context(self):
        started = self.clock()
        session = self.rcon.exchange(
            "GetServerInformation", 2, {"Name": "session", "Value": ""}
        ).content_dict
        layer_id = session["mapId"]
        reference = get_map_reference(self.rcon.game_profile, layer_id)
        if reference.reference is None:
            raise ContextUnavailable(f"map_geometry:{reference.reason}")
        mode = self.rcon.game_profile.parse_game_mode_or_none(
            session.get("gameMode", "")
        )
        if mode is None or mode.value != reference.reference.game_mode:
            raise ContextUnavailable("session_mode_unavailable_or_mismatched")
        round_id = verified_round(self.history(), layer_id, self.clock())
        if round_id is None:
            raise ContextUnavailable("round_history_unverified")
        return reference.reference, round_id, started

    def _players(self, effective):
        started = self.clock()
        raw_players = self.rcon.get_all_player_info()
        flags = {}
        if any(e.protection.exemptions.flags for e in effective):
            from rcon.player_history import get_profiles

            profiles = get_profiles([p["iD"] for p in raw_players], nb_sessions=0)
            flags = {
                p["player_id"]: tuple(f["flag"] for f in p.get("flags", ()))
                for p in profiles
            }
        faction_cls, role_cls = (
            (hllrcon.HLLFaction, hllrcon.HLLRole)
            if self.scope.game == "hll"
            else (hllrcon.HLLVFaction, hllrcon.HLLVRole)
        )
        players = []
        for raw in raw_players:
            try:
                faction = faction_cls.by_id(raw["team"])
                role = role_cls.by_id(raw["role"])
                pos = raw["worldPosition"]
                players.append(
                    Player(
                        id=raw["iD"],
                        name=raw["name"],
                        team=Team.from_hllrcon(faction.team).value,
                        role=role.name.lower(),
                        level=raw["level"],
                        position=(pos["x"], pos["y"], pos["z"]),
                        deaths=raw["stats"]["deaths"],
                        flags=flags.get(raw["iD"], ()),
                    )
                )
            except (KeyError, TypeError, ValueError, ValidationError):
                logger.debug(
                    "Skipping invalid or unassigned GeoFence player", exc_info=True
                )
        return tuple(players), started

    def _execute(self, intent, snapshot, settings, effective):
        now = self.clock()
        if intent.round_id != snapshot.round_id or intent.observed_at != min(
            snapshot.session_at, snapshot.players_at
        ):
            return "cancelled"
        if not snapshot.fresh(now, settings.max_sample_age_seconds):
            self.engine.suspend()
            return "stale"
        if self.redis.get(self.lock_key) not in (self.token, self.token.encode()):
            self.engine.suspend()
            self._state_loaded = False
            return "lease_lost"
        if (
            verified_round(self.history(), snapshot.reference.layer_id, now)
            != snapshot.round_id
        ):
            self.engine.reset()
            return "round_changed"
        if not self.engine.is_current(intent):
            return "cancelled"
        current_settings = self.load_settings()
        if not snapshot.fresh(self.clock(), current_settings.max_sample_age_seconds):
            self.engine.suspend()
            return "stale"
        current, _ = self.service.resolve(
            current_settings, snapshot.reference, snapshot.round_id
        )
        revisions = {e.protection.key.value: e.revision for e in current}
        if any(
            revisions.get(key) != rev
            for key, rev in zip(intent.keys, intent.revisions, strict=True)
        ):
            return "cancelled"
        # Recheck after request/config reads too: those reads can be slow.
        if not snapshot.fresh(self.clock(), current_settings.max_sample_age_seconds):
            self.engine.suspend()
            return "stale"
        if self.redis.get(self.lock_key) not in (self.token, self.token.encode()):
            self.engine.suspend()
            self._state_loaded = False
            return "lease_lost"
        if (
            verified_round(self.history(), snapshot.reference.layer_id, self.clock())
            != snapshot.round_id
        ):
            self.engine.reset()
            return "round_changed"
        # One destructive action per observed life, including across process handoff.
        # A confirmed respawn does not give an offender a fresh cooldown immunity.
        claimed = None
        if intent.kind in ("punishment", "kick") and not intent.dry_run:
            claimed = self.offences.claim_action(
                intent.player.id,
                intent.player.deaths,
                snapshot.round_id,
                now=self.clock(),
            )
            if claimed is None:
                return "cooldown"
        success = intent.dry_run
        try:
            if not intent.dry_run:
                if intent.kind == "warning":
                    result = self.rcon.message_player(
                        intent.player.id,
                        intent.message,
                        by=AUTHOR,
                        player_name=intent.player.name,
                        save_message=True,
                    )
                else:
                    command = (
                        self.rcon.kick if intent.kind == "kick" else self.rcon.punish
                    )
                    result = command(
                        player_id=intent.player.id,
                        player_name=intent.player.name,
                        reason=intent.message,
                        by=AUTHOR,
                    )
                success = result is True
        except Exception:
            logger.exception("GeoFence %s failed", intent.kind)
        completed = self.clock()
        self.engine.complete(intent, effective, success=success, now=completed)
        if not self.offences.save(self.engine):
            self._state_loaded = False
            return "lease_lost"
        if claimed:
            cooldown = max(
                (
                    e.protection.response.cooldown_seconds
                    for e in effective
                    if e.protection.key.value in intent.keys
                ),
                default=1,
            )
            self.offences.finish_action(
                *claimed, now=completed, delay=cooldown if success else min(5, cooldown)
            )
        outcome = (
            "simulated" if intent.dry_run else "performed" if success else "failed"
        )
        self.service.emit(
            intent.kind,
            player_id=intent.player.id,
            keys=intent.keys,
            outcome=outcome,
            dry_run=intent.dry_run,
            message=intent.message,
            progress=self.engine.progress(intent),
        )
        logger.info(
            "GeoFence %s %s for %s (%s)",
            intent.kind,
            outcome,
            intent.player.id,
            ", ".join(intent.keys),
        )
        return outcome

    def tick(self, snapshot=None):
        settings = self.load_settings()
        if not self._own():
            self.engine.suspend()
            self._state_loaded = False
            return settings.poll_seconds
        if not self._state_loaded:
            self.offences.load(self.engine)
            self._state_loaded = True
        if not settings.enabled:
            self.engine.reset()
            previous = self.last_decisions or {}
            decisions = [{"key": key, "state": "disabled"} for key in previous]
            if not self.offences.save(self.engine):
                self._state_loaded = False
                return settings.poll_seconds
            self._transitions(decisions)
            self._publish("disabled", decisions=decisions)
            return settings.poll_seconds
        registry = self.service.registry()
        if (
            not settings.manual
            and not registry.requests
            and not any(o.mode != "automatic" for o in registry.overrides)
        ):
            self.engine.reset()
            if not self.offences.save(self.engine):
                self._state_loaded = False
                return settings.poll_seconds
            self._transitions([])
            self._publish("idle", decisions=[])
            return settings.poll_seconds
        if snapshot is None:
            reference, round_id, session_at = self._context()
        else:
            reference, round_id, session_at = (
                snapshot.reference,
                snapshot.round_id,
                snapshot.session_at,
            )
        if reference.game != self.scope.game:
            raise ValueError("Snapshot game does not match enforcer scope")
        effective, decisions = self.service.resolve(settings, reference, round_id)
        known_revisions = {
            d["key"]: fingerprint([d["revision"], settings.dry_run])
            for d in decisions
            if d["state"] in ("active", "unavailable") and d["revision"] is not None
        }
        self._transitions(decisions, round_id)
        if not effective:
            self.engine.events = []
            self.engine.reconcile(
                (reference.game, reference.layer_id, round_id),
                known_revisions,
                now=self.clock(),
            )
            self.engine.suspend()
            if not self.offences.save(self.engine):
                self._state_loaded = False
                return settings.poll_seconds
            self._publish(
                "unavailable"
                if any(d["state"] == "unavailable" for d in decisions)
                else "unrestricted",
                decisions=decisions,
                round_id=round_id,
                layer_id=reference.layer_id,
            )
            return settings.poll_seconds
        if snapshot is None:
            players, players_at = self._players(effective)
            snapshot = Snapshot(
                reference=reference,
                round_id=round_id,
                session_at=session_at,
                players_at=players_at,
                players=players,
            )
        intents = self.engine.step(
            snapshot,
            effective,
            settings,
            now=self.clock(),
            known_revisions=known_revisions,
        )
        if not self.offences.save(self.engine):
            self.engine.suspend()
            self._state_loaded = False
            return settings.poll_seconds
        outcomes = []
        for event in self.engine.events:
            self.service.emit(**event)
        for intent in intents:
            # Leave time for the next observation instead of draining a slow
            # command queue until every position is stale. No extra operator knob.
            window = settings.max_sample_age_seconds - min(
                settings.poll_seconds, settings.max_sample_age_seconds / 2
            )
            estimated = min(self.last_action_seconds, window / 2)
            if (
                self.clock() + estimated
                >= min(snapshot.session_at, snapshot.players_at) + window
            ):
                outcomes.append("deferred")
                break
            started = self.clock()
            outcome = self._execute(intent, snapshot, settings, effective)
            self.last_action_seconds = max(0, self.clock() - started)
            outcomes.append(outcome)
            if outcome in ("stale", "lease_lost", "round_changed"):
                break
        state = (
            "running"
            if snapshot.fresh(self.clock(), settings.max_sample_age_seconds)
            else "stale_data"
        )
        if "lease_lost" in outcomes:
            return settings.poll_seconds  # The new owner controls shared status.
        if "round_changed" in outcomes:
            state = "unavailable"
        self._publish(
            state,
            decisions=decisions,
            round_id=round_id,
            layer_id=reference.layer_id,
            outcomes=outcomes,
            dry_run=settings.dry_run,
            sample_at=min(snapshot.session_at, snapshot.players_at),
            max_sample_age_seconds=settings.max_sample_age_seconds,
            players=len(snapshot.players),
        )
        return settings.poll_seconds


def run(stop, rcon, redis):
    """Hosted thread: independent cadence, shared existing CRCON transport."""
    automod = GeoFenceAutomod(rcon, redis)
    try:
        while not stop.is_set():
            delay = 1
            try:
                delay = automod.tick()
            except Exception as error:
                automod.engine.suspend()
                logger.exception("GeoFence automod unavailable; enforcement suspended")
                try:
                    if automod.redis.get(automod.lock_key) in (
                        automod.token,
                        automod.token.encode(),
                    ) and (
                        not automod._state_loaded
                        or automod.offences.save(automod.engine)
                    ):
                        automod._publish(
                            "unavailable",
                            reason=str(error)
                            if isinstance(error, ContextUnavailable)
                            else type(error).__name__,
                        )
                except Exception:
                    logger.exception("Unable to publish GeoFence status")
            stop.wait(delay)
    finally:
        automod.close()
