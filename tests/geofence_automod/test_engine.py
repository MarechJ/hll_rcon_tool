import pytest

from rcon.geofences.engine import GeoFenceEngine
from rcon.geofences.models import Exemptions, Response


def advance(engine, service, settings, reference, snapshot, clock, seconds=1):
    clock.advance(seconds)
    entries, _ = service.resolve(settings, reference, snapshot().round_id)
    return engine.step(snapshot(), entries, settings, now=clock()), entries


def start(engine, service, settings, reference, snapshot, clock):
    entries, _ = service.resolve(settings, reference, snapshot().round_id)
    assert engine.step(snapshot(), entries, settings, now=clock()) == []
    return advance(engine, service, settings, reference, snapshot, clock)


def test_warning_delivery_then_grace_and_kill(
    service, requested, settings, reference, snapshot, clock
):
    requested()
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    assert [i.kind for i in intents] == ["warning"]
    engine.complete(intents[0], entries, success=True, now=clock())
    for _ in range(2):
        assert advance(engine, service, settings, reference, snapshot, clock)[0] == []
    intents, entries = advance(engine, service, settings, reference, snapshot, clock)
    assert [i.kind for i in intents] == ["punishment"]
    engine.complete(intents[0], entries, success=True, now=clock())
    assert advance(engine, service, settings, reference, snapshot, clock)[0] == []


def test_failed_warning_never_arms_punishment(
    service, requested, settings, reference, snapshot, clock
):
    requested()
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    engine.complete(intents[0], entries, success=False, now=clock())
    for _ in range(4):
        assert advance(engine, service, settings, reference, snapshot, clock)[0] == []
    retry, entries = advance(engine, service, settings, reference, snapshot, clock)
    assert [i.kind for i in retry] == ["warning"]
    assert not engine.violations[("p1", "seeding/mid")].warned


def test_overlapping_protections_and_selective_release(
    service, requested, settings, reference, snapshot, clock
):
    requested("mid")
    requested("last")
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    assert len(intents) == 1
    assert set(intents[0].keys) == {"seeding/mid", "seeding/last"}
    engine.complete(intents[0], entries, success=True, now=clock())
    since = engine.violations[("p1", "seeding/last")].since
    service.source("seeding").release_request("mid")
    for _ in range(3):
        intents, _ = advance(engine, service, settings, reference, snapshot, clock)
    assert len(intents) == 1 and intents[0].keys == ("seeding/last",)
    assert engine.violations[("p1", "seeding/last")].since == since


def test_renewal_does_not_reset_warning_or_grace(
    service, requested, settings, reference, snapshot, clock
):
    requested()
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    engine.complete(intents[0], entries, success=True, now=clock())
    for _ in range(3):
        requested(reason="Explanation can change")
        intents, _ = advance(engine, service, settings, reference, snapshot, clock)
    assert [i.kind for i in intents] == ["punishment"]


@pytest.mark.parametrize(
    "change",
    (
        "stale",
        "gap",
        "repeat",
        "round",
        "disconnect",
        "unspawn",
        "team",
        "death",
        "compliance",
        "exempt",
    ),
)
def test_lifecycle_does_not_punish_from_old_observations(
    service, requested, settings, reference, snapshot, clock, change
):
    requested()
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    engine.complete(intents[0], entries, success=True, now=clock())
    old = snapshot()
    clock.advance(5 if change in ("stale", "gap") else 1)
    current = snapshot()
    if change == "stale" or change == "repeat":
        current = old
    elif change == "round":
        current = current.model_copy(update={"round_id": "next_round"})
    elif change == "disconnect":
        current = current.model_copy(update={"players": ()})
    elif change in ("unspawn", "team", "death", "compliance"):
        update = {
            "unspawn": {"position": (0, 0, 0)},
            "team": {"team": "axis"},
            "death": {"deaths": 1},
            "compliance": {"position": (1500, 1500, 0)},
        }[change]
        current = current.model_copy(
            update={"players": (current.players[0].model_copy(update=update),)}
        )
    elif change == "exempt":
        requested(exemptions=Exemptions(player_ids=("p1",)))
        entries, _ = service.resolve(settings, reference, current.round_id)
    result = engine.step(current, entries, settings, now=clock())
    assert not any(i.kind == "punishment" for i in result)
    if change not in ("repeat",):
        assert not engine.violations


def test_stationary_first_position_not_treated_as_spawned(
    service, requested, settings, reference, snapshot, clock
):
    requested()
    engine = GeoFenceEngine()
    entries, _ = service.resolve(settings, reference, snapshot().round_id)
    for _ in range(10):
        assert (
            engine.step(
                snapshot(position=(200, 200, 0)), entries, settings, now=clock()
            )
            == []
        )
        clock.advance()


def test_simulated_warning_cannot_arm_live_violation(
    service, requested, settings, reference, snapshot, clock
):
    requested(
        response=Response(
            action="punish", grace_seconds=1, dry_run=True, tolerance_cm=0
        )
    )
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    assert intents[0].dry_run is True
    engine.complete(intents[0], entries, success=True, now=clock())
    requested(
        response=Response(
            action="punish", grace_seconds=1, dry_run=False, tolerance_cm=0
        )
    )
    intents, _ = advance(engine, service, settings, reference, snapshot, clock)
    assert [i.kind for i in intents] == ["warning"]
    assert intents[0].dry_run is False


@pytest.mark.parametrize("action", ("observe", "warn"))
def test_nonpunishing_responses_do_not_kill(
    service, requested, settings, reference, snapshot, clock, action
):
    requested(response=Response(action=action, grace_seconds=1, tolerance_cm=0))
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    if action == "warn":
        assert [i.kind for i in intents] == ["warning"]
        engine.complete(intents[0], entries, success=True, now=clock())
    else:
        assert intents == []
    for _ in range(10):
        assert advance(engine, service, settings, reference, snapshot, clock)[0] == []


@pytest.mark.parametrize(
    "exemptions",
    (
        Exemptions(player_ids=("p1",)),
        Exemptions(roles=("rifleman",)),
        Exemptions(through_level=20),
    ),
)
def test_player_exemptions(
    service, requested, settings, reference, snapshot, clock, exemptions
):
    requested(exemptions=exemptions)
    engine = GeoFenceEngine()
    assert start(engine, service, settings, reference, snapshot, clock)[0] == []
    assert not engine.violations


def test_simulated_cooldown_does_not_block_live_protection(
    service, requested, settings, reference, snapshot, clock
):
    requested(
        "simulated",
        response=Response(
            action="punish",
            grace_seconds=1,
            cooldown_seconds=30,
            tolerance_cm=0,
            dry_run=True,
        ),
    )
    requested(
        "live", response=Response(action="punish", grace_seconds=3, tolerance_cm=0)
    )
    engine = GeoFenceEngine()
    intents, entries = start(engine, service, settings, reference, snapshot, clock)
    for intent in intents:
        engine.complete(intent, entries, success=True, now=clock())
    intents, entries = advance(engine, service, settings, reference, snapshot, clock)
    assert len(intents) == 1 and intents[0].dry_run
    engine.complete(intents[0], entries, success=True, now=clock())
    advance(engine, service, settings, reference, snapshot, clock)
    intents, _ = advance(engine, service, settings, reference, snapshot, clock)
    assert len(intents) == 1 and not intents[0].dry_run
