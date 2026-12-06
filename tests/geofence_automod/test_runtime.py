from types import SimpleNamespace

import hllrcon
import pytest

from rcon.geofences.models import Exemptions, Response, fingerprint
from rcon.geofences.runtime import GeoFenceAutomod, verified_round
from rcon.types import GameEnum, ServerInfo


def runner(rcon, redis, settings, history, clock):
    return GeoFenceAutomod(
        rcon,
        redis,
        load_settings=lambda: settings,
        history=lambda: history,
        clock=clock,
    )


def warning(automod, snapshot, clock):
    automod.tick(snapshot())
    clock.advance()
    automod.tick(snapshot())


def test_hosted_enforcement_and_attribution(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested("mid")
    requested("last")
    automod = runner(rcon, redis, settings, history, clock)
    warning(automod, snapshot, clock)
    assert len(rcon.calls) == 1
    assert rcon.calls[0][0] == "warning"
    assert rcon.calls[0][2]["by"] == "AutoMod_GeoFence"
    for _ in range(3):
        clock.advance()
        automod.tick(snapshot())
    assert [c[0] for c in rcon.calls] == ["warning", "punishment"]
    assert rcon.calls[1][2]["player_id"] == "p1"
    assert "mid" in rcon.calls[1][2]["reason"] and "last" in rcon.calls[1][2]["reason"]
    assert automod.service.get_status()["state"] == "running"
    assert automod.service.get_status()["outcomes"] == ["performed"]


@pytest.mark.parametrize("result", (False, RuntimeError("warning failed")))
def test_warning_failure_never_results_in_kill(
    rcon, redis, settings, history, clock, requested, snapshot, result
):
    requested()
    rcon.warning_result = result
    automod = runner(rcon, redis, settings, history, clock)
    warning(automod, snapshot, clock)
    for _ in range(12):
        clock.advance()
        automod.tick(snapshot())
    assert all(c[0] == "warning" for c in rcon.calls)
    assert len(rcon.calls) == 3  # Retry delay is observed without sleeps.


@pytest.mark.parametrize("result", (False, RuntimeError("kill failed")))
def test_failed_kill_is_paced_and_does_not_retry_every_tick(
    rcon, redis, settings, history, clock, requested, snapshot, result
):
    requested()
    rcon.punish_result = result
    automod = runner(rcon, redis, settings, history, clock)
    warning(automod, snapshot, clock)
    for _ in range(6):
        clock.advance()
        automod.tick(snapshot())
    assert [c[0] for c in rcon.calls] == ["warning", "punishment"]
    assert automod.service.get_status()["state"] == "running"


def test_dry_run_is_audited_without_game_actions(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    settings = settings.model_copy(update={"dry_run": True})
    automod = runner(rcon, redis, settings, history, clock)
    warning(automod, snapshot, clock)
    for _ in range(3):
        clock.advance()
        automod.tick(snapshot())
    assert rcon.calls == []
    assert automod.service.get_status()["outcomes"] == ["simulated"]
    events = redis.xrange(f"{automod.service.prefix}:events")
    assert any(b'"outcome": "simulated"' in fields[b"event"] for _, fields in events)


@pytest.mark.parametrize(
    "change",
    (
        "stop",
        "stop_restore",
        "expiry",
        "release",
        "disable",
        "round",
        "lease",
        "stale",
        "edit",
    ),
)
def test_queued_actions_are_revalidated(
    rcon, redis, settings, history, clock, requested, snapshot, change
):
    requested(ttl_seconds=2)
    automod = runner(rcon, redis, settings, history, clock)
    automod.tick(snapshot())
    clock.advance()
    sample = snapshot()
    entries, _ = automod.service.resolve(settings, sample.reference, sample.round_id)
    intent = automod.engine.step(sample, entries, settings, now=clock())[0]
    if change in ("stop", "stop_restore"):
        automod.service.set_manual_override(
            entries[0].protection.key, "force_off", by="admin", persistent=True
        )
        if change == "stop_restore":
            automod.service.set_manual_override(
                entries[0].protection.key, "automatic", by="admin"
            )
    elif change == "expiry":
        clock.advance()
    elif change == "release":
        automod.service.source("seeding").release_request("mid")
    elif change == "disable":
        automod.load_settings = lambda: settings.model_copy(update={"enabled": False})
    elif change == "round":
        history["start"] = 950
    elif change == "lease":
        redis.set(automod.lock_key, "someone_else")
    elif change == "stale":
        clock.advance(4)
    elif change == "edit":
        requested(response=Response(action="warn"))
    outcome = automod._execute(intent, sample, settings, entries)
    assert outcome in {"cancelled", "round_changed", "lease_lost", "stale"}
    assert rcon.calls == []


def test_second_enforcer_cannot_act(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    first = runner(rcon, redis, settings, history, clock)
    second = runner(rcon, redis, settings, history, clock)
    first.tick(snapshot())
    clock.advance()
    second.tick(snapshot())
    assert rcon.calls == []
    second.close()
    assert redis.get(first.lock_key) == first.token.encode()
    first.tick(snapshot())
    assert len(rcon.calls) == 1
    first.close()
    assert not redis.exists(first.lock_key)


def test_stale_snapshot_clears_tracking_without_commands(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    automod = runner(rcon, redis, settings, history, clock)
    warning(automod, snapshot, clock)
    sample = snapshot()
    clock.advance(4)
    automod.tick(sample)
    assert len(rcon.calls) == 1
    assert automod.engine.violations == {}
    assert automod.service.get_status()["state"] == "stale_data"


def test_disabled_and_idle_do_not_fetch_telemetry(
    rcon, redis, settings, history, clock
):
    automod = runner(
        rcon, redis, settings.model_copy(update={"enabled": False}), history, clock
    )
    automod.tick()
    assert automod.service.get_status()["state"] == "disabled"
    automod.load_settings = lambda: settings
    automod.tick()
    assert automod.service.get_status()["state"] == "idle"


@pytest.mark.parametrize(
    "change",
    (
        {"guessed": True},
        {"start": None},
        {"end": 950},
        {"start": 1001},
        {"name": "another"},
    ),
)
def test_round_history_must_be_verified(history, change):
    history.update(change)
    assert verified_round(history, "layer", 1000) is None


def test_same_map_new_round_is_distinct_but_phase_timer_is_irrelevant(history):
    first = verified_round(history, "layer", 1000)
    history["remainingMatchTime"] = 1800
    assert verified_round(history, "layer", 1000) == first
    history["start"] = 950
    assert verified_round(history, "layer", 1000) != first


@pytest.mark.parametrize(
    "game,factions,roles",
    (
        (GameEnum.HLL_WW2, hllrcon.HLLFaction, hllrcon.HLLRole),
        (GameEnum.HLL_VIETNAM, hllrcon.HLLVFaction, hllrcon.HLLVRole),
    ),
)
def test_bulk_player_sampling_maps_both_games_without_extra_rcon_calls(
    rcon, redis, settings, history, clock, game, factions, roles
):
    rcon.server_info = ServerInfo(game=game, number=1)
    rcon.game_profile = SimpleNamespace(game=game)
    raw = {
        "iD": "p",
        "name": "Player",
        "team": factions.all()[0].id,
        "role": roles.all()[0].id,
        "level": 30,
        "worldPosition": {"x": 0, "y": 0, "z": 0},
        "stats": {"deaths": 2},
    }
    rcon.get_all_player_info = lambda: [raw, {"iD": "bad"}]
    automod = runner(rcon, redis, settings, history, clock)
    players, at = automod._players(())
    assert at == clock() and len(players) == 1
    assert players[0].id == "p"
    assert players[0].position == (0, 0, 0)
    assert players[0].team in ("allies", "axis")
    assert rcon.calls == []


def test_context_reads_fresh_session_without_gamestate_cache(
    rcon, redis, settings, history, clock
):
    history["name"] = "carentan_warfare"
    calls = []

    def exchange(*args):
        calls.append(args)
        return SimpleNamespace(
            content_dict={"mapId": "carentan_warfare", "gameMode": "Warfare"}
        )

    rcon.exchange = exchange
    automod = runner(rcon, redis, settings, history, clock)
    reference, round_id, at = automod._context()
    assert reference.map_id == "carentan" and at == clock()
    assert round_id == fingerprint(["carentan_warfare", history["start"]])
    assert len(calls) == 1


def test_whitelist_flags_are_resolved_before_enforcement(
    rcon, redis, settings, history, clock, requested, reference, snapshot, monkeypatch
):
    requested(exemptions=Exemptions(flags=("trusted",)))
    raw = {
        "iD": "p1",
        "name": "Player",
        "team": hllrcon.HLLFaction.all()[0].id,
        "role": hllrcon.HLLRole.all()[0].id,
        "level": 30,
        "worldPosition": {"x": 200, "y": 200, "z": 0},
        "stats": {"deaths": 0},
    }
    rcon.get_all_player_info = lambda: [raw]
    monkeypatch.setattr(
        "rcon.player_history.get_profiles",
        lambda *a, **kw: [{"player_id": "p1", "flags": [{"flag": "trusted"}]}],
    )
    automod = runner(rcon, redis, settings, history, clock)
    effective, _ = automod.service.resolve(settings, reference, snapshot().round_id)
    players, _ = automod._players(effective)
    assert players[0].flags == ("trusted",)


def test_last_release_emits_transition_and_restart_does_not_repeat_activation(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    automod = runner(rcon, redis, settings, history, clock)
    automod.tick(snapshot())
    automod.close()
    restarted = runner(rcon, redis, settings, history, clock)
    clock.advance()
    restarted.tick(snapshot())
    active = [
        e
        for e in restarted.service.events()
        if e["kind"] == "protection_transition" and e["state"] == "active"
    ]
    assert len(active) == 1
    restarted.service.source("seeding").release_request("mid")
    restarted.tick()
    assert restarted.service.events()[-1]["state"] == "released"
    assert restarted.service.get_status()["state"] == "idle"


def test_geometry_unavailable_is_visible_without_commands(
    rcon, redis, settings, history, clock, requested, snapshot
):
    from crcon_geofences import Zone

    requested()
    automod = runner(rcon, redis, settings, history, clock)
    original = automod.service.registry().requests[0].protection
    automod.service.source("seeding").upsert_request(
        "mid",
        boundary=original.boundary.model_copy(
            update={"zones": (Zone(id="unknown_sector", sectors=(5,)),)}
        ),
        label="Unknown sector",
    )
    automod.tick(snapshot())
    status = automod.service.get_status()
    assert status["state"] == "unavailable"
    assert status["decisions"][0]["geometry"]["allies"] == "unknown_starting_edge"
    assert rcon.calls == []


def test_slow_preflight_cannot_execute_on_old_positions(
    rcon, redis, settings, history, clock, requested, snapshot, monkeypatch
):
    requested()
    automod = runner(rcon, redis, settings, history, clock)
    automod.tick(snapshot())
    clock.advance()
    sample = snapshot()
    entries, _ = automod.service.resolve(settings, sample.reference, sample.round_id)
    intent = automod.engine.step(sample, entries, settings, now=clock())[0]
    original = automod.service.resolve

    def slow(*args):
        result = original(*args)
        clock.advance(4)
        return result

    monkeypatch.setattr(automod.service, "resolve", slow)
    assert automod._execute(intent, sample, settings, entries) == "stale"
    assert rcon.calls == []


def test_status_exposes_stale_runner(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    automod = runner(rcon, redis, settings, history, clock)
    automod.tick(snapshot())
    assert automod.service.get_status()["state"] == "running"
    clock.advance(4)
    assert automod.service.get_status()["state"] == "stale_data"


def test_slow_queue_defers_actions_to_keep_observation_time(
    rcon, redis, settings, history, clock, requested, snapshot
):
    requested()
    automod = runner(rcon, redis, settings, history, clock)
    original = rcon.message_player

    def slow(*args, **kwargs):
        clock.advance(1.25)
        return original(*args, **kwargs)

    rcon.message_player = slow

    def sample():
        current = snapshot()
        player = current.players[0]
        return current.model_copy(
            update={
                "players": (
                    player,
                    player.model_copy(update={"id": "p2"}),
                    player.model_copy(update={"id": "p3"}),
                )
            }
        )

    automod.tick(sample())
    clock.advance()
    automod.tick(sample())
    assert len(rcon.calls) == 1
    assert automod.service.get_status()["outcomes"] == ["performed", "deferred"]
    assert automod.engine.violations[("p1", "seeding/mid")].warned
    clock.advance()
    automod.tick(sample())
    assert len(rcon.calls) == 2
    assert automod.engine.violations[("p1", "seeding/mid")].warned


def test_hosted_thread_stops_with_existing_automod_process(monkeypatch, rcon, redis):
    from threading import Event

    from rcon.automods import automod

    started, stopped = Event(), Event()
    intervals = []

    def hosted(stop, controller, client):
        assert controller is rcon and client is redis
        started.set()
        stop.wait(1)
        stopped.set()

    def legacy(controller, client):
        assert started.wait(1)

    def end(seconds):
        intervals.append(seconds)
        raise RuntimeError("Stop test loop")

    monkeypatch.setattr("rcon.geofences.runtime.run", hosted)
    monkeypatch.setattr(automod, "get_rcon", lambda: rcon)
    monkeypatch.setattr(automod, "get_redis_client", lambda: redis)
    monkeypatch.setattr(automod, "punish_squads", legacy)
    monkeypatch.setattr(automod.time, "sleep", end)
    with pytest.raises(RuntimeError, match="Stop test loop"):
        automod.run()
    assert stopped.is_set() and intervals == [5]
