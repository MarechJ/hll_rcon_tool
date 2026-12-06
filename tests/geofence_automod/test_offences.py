"""Adversarial sequences: grace is a retained budget, not an entry reward."""

import pytest
from pydantic import ValidationError

from crcon_geofences import Rectangle, Zone
from rcon.geofences.engine import GeoFenceEngine
from rcon.geofences.models import Exemptions, Response


@pytest.fixture
def play(service, requested, settings, snapshot, clock):
    class Play:
        def __init__(self):
            self.engine = GeoFenceEngine()
            self.settings = settings
            self.player = {}
            self.sent = []
            self.entries = ()
            self.response = Response(
                action="punish",
                grace_seconds=10,
                cooldown_seconds=30,
                tolerance_cm=0,
                reset_after_seconds=5,
            )
            requested(response=self.response)

        def configure(self, **values):
            self.response = self.response.model_copy(update=values)
            requested(response=self.response)

        def step(
            self,
            *,
            inside=True,
            seconds=1,
            success=True,
            complete=True,
            players=None,
            position=None,
        ):
            clock.advance(seconds)
            point = (
                position
                if position is not None
                else (200 + clock() - 1000, 200, 0)
                if inside
                else (1500 + clock() - 1000, 1500, 0)
            )
            sample = snapshot(position=point)
            player = sample.players[0].model_copy(update=self.player)
            sample = sample.model_copy(
                update={"players": (player,) if players is None else players}
            )
            self.entries, _ = service.resolve(
                self.settings, sample.reference, sample.round_id
            )
            intents = self.engine.step(sample, self.entries, self.settings, now=clock())
            if complete:
                for intent in intents:
                    self.engine.complete(
                        intent, self.entries, success=success, now=clock()
                    )
            self.sent.extend(intents)
            return intents

        def warn(self):
            assert self.step() == []
            assert [i.kind for i in self.step()] == ["warning"]

        @property
        def record(self):
            return self.engine.records[("p1", "seeding/mid")]

    return Play()


@pytest.mark.parametrize("pattern", ([True] * 8 + [False], [False, True]))
def test_short_exits_cannot_repeatedly_claim_grace(play, pattern):
    play.configure(reset_after_seconds=120)
    play.warn()
    for n in range(40):
        current = play.step(inside=pattern[n % len(pattern)])
        if any(i.kind == "punishment" for i in current):
            break
    else:
        pytest.fail("Boundary hopping indefinitely prevented punishment")
    assert sum(i.kind == "warning" for i in play.sent) == 1
    assert play.record.punishments == 1
    assert play.record.elapsed >= 10


def test_sustained_compliance_really_resets_episode(play):
    play.warn()
    old_episode = play.record.episode_id
    play.step(
        inside=False
    )  # First safe reading starts, rather than completes, recovery.
    for _ in range(4):
        assert play.step(inside=False) == []
        assert play.record.episode_id == old_episode
    play.step(inside=False)
    assert not play.engine.records
    assert [i.kind for i in play.step()] == ["warning"]
    assert play.record.episode_id != old_episode and play.record.elapsed == 0


def test_bad_sample_interrupts_compliance_recovery(play):
    play.warn()
    play.step(inside=False)
    for _ in range(4):
        play.step(inside=False)
    play.step(players=())
    play.step(inside=False)
    play.step(inside=False)
    assert play.record.clean_elapsed == 0
    for _ in range(4):
        play.step(inside=False)
    assert play.record.clean_elapsed == 4


@pytest.mark.parametrize(
    "interruption", ("disconnect", "unspawn", "death", "team", "gap")
)
def test_short_lifecycle_interruptions_preserve_remaining_budget(play, interruption):
    play.warn()
    play.step()
    episode, elapsed = play.record.episode_id, play.record.elapsed
    if interruption == "disconnect":
        play.step(players=())
    elif interruption == "unspawn":
        play.step(position=(0, 0, 0))
    elif interruption == "death":
        play.player["deaths"] = 1
        play.step()
    elif interruption == "team":
        play.player["team"] = "axis"
        play.step()
    else:
        play.step(seconds=10)
    assert play.record.episode_id == episode
    assert play.record.elapsed == elapsed
    play.step()
    play.step()
    assert play.record.warnings == 1
    assert play.record.elapsed < 10
    assert all(i.kind != "punishment" for i in play.sent)


def test_role_and_name_changes_do_not_rearm_warning(play):
    play.warn()
    episode = play.record.episode_id
    for n in range(10):
        play.player.update(
            role="engineer" if n % 2 else "rifleman", name=f"Renamed {n}"
        )
        intents = play.step()
    assert [i.kind for i in intents] == ["punishment"]
    assert play.record.episode_id == episode and play.record.warnings == 1


def test_temporary_role_exemption_pauses_but_does_not_erase_history(play, requested):
    requested(response=play.response, exemptions=Exemptions(roles=("medic",)))
    play.warn()
    play.step()
    elapsed, episode = play.record.elapsed, play.record.episode_id
    play.player["role"] = "medic"
    for _ in range(15):
        assert play.step() == []
    play.player["role"] = "rifleman"
    play.step()
    assert play.record.episode_id == episode and play.record.elapsed == elapsed
    assert play.record.warnings == 1


def test_stationary_player_remains_enforceable_after_spawn_confirmation(play):
    play.warn()
    for _ in range(10):
        intents = play.step(position=(250, 250, 0))
    assert [i.kind for i in intents] == ["punishment"]


def test_confirmed_respawns_do_not_get_new_grace_or_cooldown_immunity(play):
    play.configure(grace_seconds=1, punishments_before_kick=2)
    play.warn()
    assert [i.kind for i in play.step()] == ["punishment"]
    for life, expected in ((1, "punishment"), (2, "kick")):
        play.player["deaths"] = life
        assert play.step() == []  # A new life must first be observed.
        assert [i.kind for i in play.step()] == [expected]
    assert play.record.punishments == 2
    assert sum(i.kind == "warning" for i in play.sent) == 1


def test_kicking_remains_opt_in_for_existing_responses(play):
    play.configure(grace_seconds=1)
    play.warn()
    for life in range(4):
        if life:
            play.player["deaths"] = life
            play.step()
        assert [i.kind for i in play.step()] == ["punishment"]
    assert all(i.kind != "kick" for i in play.sent)


def test_failed_kills_never_consume_successful_punishment_count(play):
    play.configure(grace_seconds=1, punishments_before_kick=1)
    play.warn()
    for n in range(12):
        intents = play.step(success=False)
        assert all(i.kind != "kick" for i in intents)
        assert play.record.punishments == 0
    assert sum(i.kind == "punishment" for i in play.sent) == 3
    for _ in range(5):
        intents = play.step()
        if any(i.kind == "punishment" for i in intents):
            break
    assert play.record.punishments == 1
    play.player["deaths"] = 1
    play.step()
    assert [i.kind for i in play.step()] == ["kick"]


def test_failed_kick_is_paced_and_does_not_restart_grace(play):
    play.configure(grace_seconds=0, punishments_before_kick=1, cooldown_seconds=1)
    assert play.step() == []
    assert [i.kind for i in play.step()] == ["punishment"]
    play.player["deaths"] = 1
    play.step()
    assert [i.kind for i in play.step(success=False)] == ["kick"]
    assert [i.kind for i in play.step(success=False)] == ["kick"]
    assert play.record.punishments == 1 and play.record.warnings == 0


def test_reminders_share_original_grace_and_failed_reminders_do_not_extend_it(play):
    play.configure(grace_seconds=9, warning_count=3)
    play.warn()
    for n in range(1, 10):
        intents = play.step(success=False)
        if n < 9:
            assert not any(i.kind == "punishment" for i in intents)
    assert [i.kind for i in intents] == ["punishment"]
    assert play.record.warnings == 1


def test_three_delivered_warnings_do_not_create_three_grace_periods(play):
    play.configure(grace_seconds=9, warning_count=3)
    play.warn()
    actions = []
    for n in range(1, 10):
        actions += [(n, i.kind) for i in play.step()]
    assert actions == [(3, "warning"), (6, "warning"), (9, "punishment")]
    assert play.record.warnings == 3


def test_zero_grace_explicitly_skips_warnings(play):
    play.configure(grace_seconds=0)
    assert play.step() == []
    assert [i.kind for i in play.step()] == ["punishment"]
    assert play.record.warnings == 0


@pytest.mark.parametrize("action", ("observe", "warn"))
def test_nonpunishing_modes_never_escalate_to_kill_or_kick(play, action):
    play.configure(
        action=action,
        grace_seconds=0,
        warning_count=3,
        cooldown_seconds=1,
        punishments_before_kick=1,
    )
    for _ in range(20):
        assert all(i.kind == "warning" for i in play.step())
    assert play.record.punishments == 0


def test_late_duplicate_warning_completion_cannot_arm_a_new_episode(play):
    assert play.step() == []
    old_intent = play.step(complete=False)[0]
    play.step(inside=False)
    for _ in range(5):
        play.step(inside=False)
    current = play.step(complete=False)[0]
    play.engine.complete(
        old_intent, play.entries, success=True, now=current.observed_at
    )
    assert play.record.warnings == 0
    play.engine.complete(current, play.entries, success=True, now=current.observed_at)
    play.engine.complete(current, play.entries, success=True, now=current.observed_at)
    assert play.record.warnings == 1


def test_short_disconnect_keeps_shared_cooldown_even_if_original_rule_ends(
    play, requested, service
):
    play.configure(grace_seconds=1)
    play.warn()
    play.step()  # Successful kill under the first protection.
    service.source("seeding").release_request("mid")
    requested("other", response=play.response)
    play.step(players=())
    play.step()
    assert [i.kind for i in play.step()] == ["warning"]
    for _ in range(5):
        assert play.step() == []


def test_inactive_records_expire_without_carrying_a_stale_punishment(play):
    play.warn()
    original = play.record.episode_id
    assert play.step(seconds=601) == []
    assert [i.kind for i in play.step()] == ["warning"]
    assert play.record.episode_id != original


def test_overlapping_kick_wins_without_counting_unperformed_kills(play, requested):
    play.configure(grace_seconds=1, punishments_before_kick=1)
    play.warn()
    play.step()
    requested("other", response=play.response.model_copy(update={"grace_seconds": 0}))
    play.player["deaths"] = 1
    play.step()
    intents = play.step()
    assert [i.kind for i in intents] == ["kick"]
    assert intents[0].keys == ("seeding/mid",)
    assert play.engine.records[("p1", "seeding/other")].punishments == 0


def test_live_kill_wins_over_simulated_kick(play, requested):
    play.configure(grace_seconds=0, punishments_before_kick=1, dry_run=True)
    play.step()
    play.step()
    requested("live", response=play.response.model_copy(update={"dry_run": False}))
    play.player["deaths"] = 1
    play.step()
    intents = play.step()
    assert len(intents) == 1 and intents[0].kind == "punishment"
    assert intents[0].dry_run is False
    assert play.record.punishments == 1


def test_moving_between_zones_of_one_boundary_never_restarts_grace(play, service):
    original = service.registry().requests[0].protection
    service.source("seeding").upsert_request(
        "mid",
        boundary=original.boundary.model_copy(
            update={
                "zones": original.boundary.zones
                + (
                    Zone(
                        id="other-area",
                        mode="deny",
                        rectangles=(
                            Rectangle(x_min=2000, y_min=2000, x_max=3000, y_max=3000),
                        ),
                    ),
                ),
            }
        ),
        label=original.label,
        response=play.response,
        ttl_seconds=3600,
    )
    play.warn()
    for n in range(10):
        intents = play.step(
            position=(2200 + n, 2200, 0) if n % 2 else (250 + n, 250, 0)
        )
    assert [i.kind for i in intents] == ["punishment"]
    assert play.record.warnings == 1 and play.record.punishments == 1


@pytest.mark.parametrize(
    "exemptions, exempt_player",
    (
        (Exemptions(flags=("trusted",)), {"flags": ("trusted",)}),
        (Exemptions(through_level=10), {"level": 5}),
    ),
)
def test_temporary_flags_and_level_exemptions_pause_progress(
    play, requested, exemptions, exempt_player
):
    requested(response=play.response, exemptions=exemptions)
    play.warn()
    play.step()
    elapsed, episode = play.record.elapsed, play.record.episode_id
    play.player.update(exempt_player)
    for _ in range(10):
        assert play.step() == []
    play.player.clear()
    play.step()
    assert play.record.episode_id == episode and play.record.elapsed == elapsed
    assert play.record.warnings == 1


def test_fresh_safe_sample_cancels_an_older_queued_punishment(play, clock):
    play.configure(grace_seconds=1)
    play.warn()
    intent = play.step(complete=False)[0]
    play.step(inside=False)
    assert not play.engine.is_current(intent)
    play.engine.complete(intent, play.entries, success=True, now=clock())
    assert play.record.punishments == 0


@pytest.mark.parametrize(
    "values",
    (
        {"grace_seconds": -1},
        {"warning_count": 0},
        {"warning_count": 11},
        {"warning_count": True},
        {"punishments_before_kick": 0},
        {"punishments_before_kick": 1.5},
        {"reset_after_seconds": 4},
        {"reset_after_seconds": float("inf")},
    ),
)
def test_repeat_offence_controls_are_strictly_validated(values):
    with pytest.raises(ValidationError):
        Response(**values)
