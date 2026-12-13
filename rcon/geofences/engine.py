"""Fresh observations authorize actions; retained episodes prevent grace farming."""

import uuid
from dataclasses import dataclass

from crcon_geofences import evaluate_boundary, resolve_boundary
from rcon.geofences.models import Cooldown, Intent, Offence, OffenceState


@dataclass
class Violation:
    revision: str
    since: float
    episode_id: str
    observed_at: float
    warned: bool = False
    next_attempt: float = 0


class GeoFenceEngine:
    def __init__(self):
        self.violations = {}
        self.records = {}
        self.players = {}
        self.last_sample = None
        self.context = None
        self.last_punish = {}
        self.events = []

    def suspend(self):
        """Discard action evidence without granting another grace/strike budget."""
        self.violations.clear()
        self.players.clear()
        self.last_sample = None
        for record in self.records.values():
            record.observed_at = None
            record.permitted = False
            record.clean_elapsed = 0

    def reset(self):
        self.suspend()
        self.records.clear()
        self.last_punish.clear()

    def reconcile(self, context, revisions, *, now):
        if context != self.context:
            self.reset()
            self.context = context
        for key, record in list(self.records.items()):
            if (
                revisions.get(key[1]) != record.revision
                or not 0 <= now - record.last_seen <= record.retention_seconds
            ):
                self._forget(key, "policy_changed_or_expired")

    def checkpoint(self):
        return OffenceState(
            context=self.context,
            records=tuple(self.records.values()),
            cooldowns=tuple(self.last_punish.values()),
        ).model_dump_json()

    def restore(self, document):
        state = OffenceState.model_validate_json(document)
        self.reset()
        self.context = state.context
        self.records = {(r.player_id, r.key): r for r in state.records}
        self.last_punish = {(c.player_id, c.dry_run): c for c in state.cooldowns}
        # Persisted progress is not persisted proof that a player is still alive.
        self.suspend()

    def _clear(self, key, reason):
        if self.violations.pop(key, None):
            self.events.append(
                {
                    "kind": "violation_cleared",
                    "player_id": key[0],
                    "key": key[1],
                    "reason": reason,
                }
            )

    def _forget(self, key, reason):
        self._clear(key, reason)
        if self.records.pop(key, None):
            self.events.append(
                {
                    "kind": "offence_reset",
                    "player_id": key[0],
                    "key": key[1],
                    "reason": reason,
                }
            )

    def _pause_player(self, player_id):
        for key, record in self.records.items():
            if key[0] == player_id:
                self._clear(key, "spawn_or_identity_changed")
                record.observed_at = None
                record.clean_elapsed = 0
                record.permitted = False

    def is_current(self, intent):
        return all(
            self._matches(intent, key, revision, episode)
            for key, revision, episode in zip(
                intent.keys, intent.revisions, intent.episodes, strict=True
            )
        )

    def _matches(self, intent, key, revision, episode):
        record = self.records.get((intent.player.id, key))
        violation = self.violations.get((intent.player.id, key))
        tracked = self.players.get(intent.player.id)
        return bool(
            tracked
            and tracked[2]
            and tracked[0] == (intent.player.team, intent.player.deaths)
            and record
            and violation
            and record.episode_id == episode
            and record.revision == revision
            and violation.observed_at == intent.observed_at
            and record.last_completed != intent.action_id
        )

    def step(self, snapshot, effective, settings, *, now, known_revisions=None):
        self.events = []
        revisions = (
            known_revisions
            if known_revisions is not None
            else {e.protection.key.value: e.revision for e in effective}
        )
        self.reconcile(snapshot.context, revisions, now=now)
        if not snapshot.fresh(now, settings.max_sample_age_seconds):
            self.suspend()
            self.events.append({"kind": "reset", "reason": "stale_data"})
            return []
        stamps = (snapshot.session_at, snapshot.players_at)
        if self.last_sample is not None:
            if stamps == self.last_sample:
                return []
            if any(
                new <= old or new - old > settings.max_sample_age_seconds
                for new, old in zip(stamps, self.last_sample, strict=True)
            ):
                self.suspend()
        self.last_sample = stamps
        observed_at = min(stamps)
        current_players = {p.id: p for p in snapshot.players}
        active = {e.protection.key.value: e for e in effective}
        boundaries = {
            (e.protection.key.value, team): resolve_boundary(
                e.protection.boundary, snapshot.reference, team=team
            )
            for e in effective
            for team in e.protection.teams
        }
        for key in list(self.violations):
            if key[0] not in current_players or key[1] not in active:
                self._clear(key, "player_or_protection_unobserved")
        for key, record in self.records.items():
            if key[0] not in current_players or key[1] not in active:
                record.observed_at = None
                record.clean_elapsed = 0
                record.permitted = False
        for pid in set(self.players) - current_players.keys():
            del self.players[pid]
        for key, cooldown in list(self.last_punish.items()):
            if now >= cooldown.until:
                del self.last_punish[key]
        intents = []
        for player in snapshot.players:
            # Role changes affect exemptions, not identity or the grace budget.
            identity = (player.team, player.deaths)
            previous = self.players.get(player.id)
            valid = player.team is not None and any(player.position)
            if not valid or previous is None or previous[0] != identity:
                self._pause_player(player.id)
                self.players[player.id] = (identity, player.position, False)
                continue
            spawned = previous[2] or previous[1] != player.position
            self.players[player.id] = (identity, player.position, spawned)
            if not spawned:
                self._pause_player(player.id)
                continue
            warnings, punishments, kicks = [], [], []
            for entry in effective:
                p = entry.protection
                response = p.response
                key = (player.id, p.key.value)
                record = self.records.get(key)
                if record:
                    record.last_seen = now
                ex = p.exemptions
                if (
                    player.team not in p.teams
                    or player.id in ex.player_ids
                    or player.role in ex.roles
                    or set(player.flags) & set(ex.flags)
                    or ex.through_level is not None
                    and player.level <= ex.through_level
                ):
                    self._clear(key, "exempt")
                    if record:
                        record.observed_at = None
                        record.clean_elapsed = 0
                        record.permitted = False
                    continue
                result = evaluate_boundary(
                    boundaries[(p.key.value, player.team)],
                    player.position,
                    tolerance_cm=response.tolerance_cm,
                )
                if result.state == "unavailable":
                    self._clear(key, result.reason)
                    if record:
                        record.observed_at = None
                        record.clean_elapsed = 0
                        record.permitted = False
                    continue
                delta = 0
                if record and record.observed_at is not None:
                    diff = observed_at - record.observed_at
                    if 0 <= diff <= settings.max_sample_age_seconds:
                        delta = diff
                    else:
                        record.clean_elapsed = 0
                        record.permitted = False
                if record:
                    if record.warnings:
                        record.elapsed += delta
                    if result.state == "permitted":
                        record.clean_elapsed = (
                            record.clean_elapsed + delta if record.permitted else 0
                        )
                    else:
                        record.clean_elapsed = 0
                    record.permitted = result.state == "permitted"
                    record.observed_at = observed_at
                if result.state == "permitted":
                    self._clear(key, result.reason)
                    if record and record.clean_elapsed >= response.reset_after_seconds:
                        self._forget(key, "sustained_compliance")
                    continue
                if record is None:
                    record = Offence(
                        player_id=player.id,
                        key=p.key.value,
                        revision=entry.revision,
                        episode_id=uuid.uuid4().hex,
                        last_seen=now,
                        observed_at=observed_at,
                        retention_seconds=max(600, response.reset_after_seconds),
                    )
                    self.records[key] = record
                violation = self.violations.get(key)
                if violation is None:
                    violation = Violation(
                        entry.revision,
                        record.warned_at or now,
                        record.episode_id,
                        observed_at,
                        record.warnings > 0,
                    )
                    self.violations[key] = violation
                    self.events.append(
                        {
                            "kind": "violation_started",
                            "player_id": player.id,
                            "key": key[1],
                            "zone_ids": result.zone_ids,
                            "episode_id": record.episode_id,
                            "warnings": record.warnings,
                            "punishments": record.punishments,
                        }
                    )
                violation.observed_at = observed_at
                if response.action == "observe":
                    continue
                dry_run = settings.dry_run or response.dry_run
                ready = response.action == "punish" and (
                    response.grace_seconds == 0
                    or record.warnings
                    and record.elapsed >= response.grace_seconds
                )
                shared_cooldown = self.last_punish.get((player.id, dry_run))
                cooling = (
                    now < record.action_retry_at
                    or now < record.action_until
                    and (
                        record.action_life is None
                        or player.deaths <= record.action_life
                    )
                    or shared_cooldown is not None
                    and now < shared_cooldown.until
                    and player.deaths <= shared_cooldown.life
                )
                if ready:
                    if not cooling:
                        if (
                            response.punishments_before_kick is not None
                            and record.punishments >= response.punishments_before_kick
                        ):
                            kicks.append(entry)
                        else:
                            punishments.append(entry)
                elif (
                    record.warnings < response.warning_count
                    and now >= record.warning_retry_at
                    and record.elapsed
                    >= record.warnings
                    * (
                        response.cooldown_seconds
                        if response.action == "warn"
                        else max(1, response.grace_seconds / response.warning_count)
                    )
                ):
                    warnings.append(entry)
            for dry_run in (False, True):
                group = [
                    e
                    for e in warnings
                    if (settings.dry_run or e.protection.response.dry_run) == dry_run
                ]
                if group:
                    intents.append(
                        self._intent(
                            "warning", player, group, dry_run, snapshot, observed_at
                        )
                    )
            # The strongest eligible action wins. Simulated actions never mask a live action.
            for dry_run in (False, True):
                due_kicks = [
                    e
                    for e in kicks
                    if (settings.dry_run or e.protection.response.dry_run) == dry_run
                ]
                due_kills = [
                    e
                    for e in punishments
                    if (settings.dry_run or e.protection.response.dry_run) == dry_run
                ]
                if due_kicks or due_kills:
                    intents.append(
                        self._intent(
                            "kick" if due_kicks else "punishment",
                            player,
                            due_kicks or due_kills,
                            dry_run,
                            snapshot,
                            observed_at,
                        )
                    )
                    break
        return intents

    def _intent(self, kind, player, entries, dry_run, snapshot, observed_at):
        labels = []
        for entry in entries:
            p = entry.protection
            record = self.records[(player.id, p.key.value)]
            text = f"{p.label}. Leave the restricted area."
            if kind == "warning":
                if p.response.action == "punish":
                    text += f" {max(0, p.response.grace_seconds - record.elapsed):g}s grace remaining; brief exits do not reset it."
                if p.response.warning_count > 1:
                    text += (
                        f" Warning {record.warnings + 1}/{p.response.warning_count}."
                    )
            elif kind == "punishment" and p.response.punishments_before_kick:
                text += f" Punishment {record.punishments + 1}/{p.response.punishments_before_kick}; further violations lead to a kick."
            elif kind == "kick":
                text += f" Repeated violations after {record.punishments} punishments."
            text += f" Remain clear for {p.response.reset_after_seconds:g}s to reset this offence."
            if p.reason:
                text += f" {p.reason}"
            labels.append(text)
        return Intent(
            action_id=uuid.uuid4().hex,
            kind=kind,
            player=player,
            keys=tuple(e.protection.key.value for e in entries),
            revisions=tuple(e.revision for e in entries),
            episodes=tuple(
                self.records[(player.id, e.protection.key.value)].episode_id
                for e in entries
            ),
            message=("GeoFence warning: " if kind == "warning" else "GeoFence: ")
            + " ".join(labels),
            dry_run=dry_run,
            observed_at=observed_at,
            round_id=snapshot.round_id,
        )

    def complete(self, intent, effective, *, success, now):
        active = {e.protection.key.value: e for e in effective}
        matched = [
            (key, self.records[(intent.player.id, key)])
            for key, revision, episode in zip(
                intent.keys, intent.revisions, intent.episodes, strict=True
            )
            if self._matches(intent, key, revision, episode) and key in active
        ]
        if not matched:
            return
        if intent.kind in ("punishment", "kick"):
            cooldown = max(
                active[key].protection.response.cooldown_seconds for key, _ in matched
            )
            self.last_punish[(intent.player.id, intent.dry_run)] = Cooldown(
                player_id=intent.player.id,
                dry_run=intent.dry_run,
                life=intent.player.deaths,
                until=now + (cooldown if success else min(5, cooldown)),
            )
        for key, record in matched:
            record.last_completed = intent.action_id
            violation = self.violations[(intent.player.id, key)]
            if intent.kind == "warning":
                if success:
                    if not record.warnings:
                        record.warned_at = now
                        record.observed_at = now
                        record.elapsed = 0
                    record.warnings += 1
                    violation.warned = True
                    violation.since = record.warned_at
                else:
                    record.warning_retry_at = now + 5
                    violation.next_attempt = record.warning_retry_at
            elif success:
                if intent.kind == "punishment":
                    record.punishments += 1
                record.action_until = now + cooldown
                record.action_life = intent.player.deaths
            else:
                record.action_retry_at = now + min(5, cooldown)

        if success and not intent.dry_run and intent.kind in ("punishment", "kick"):
            self.players.pop(intent.player.id, None)

    def progress(self, intent):
        return {
            key: {
                "warnings": r.warnings,
                "punishments": r.punishments,
                "elapsed_grace_seconds": r.elapsed,
                "episode_id": r.episode_id,
            }
            for key in intent.keys
            if (r := self.records.get((intent.player.id, key))) is not None
        }
