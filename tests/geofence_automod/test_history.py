"""Recovery and command safety with retained offence progress."""

import pytest
from pydantic import ValidationError

from rcon.geofences.engine import GeoFenceEngine
from rcon.geofences.history import OffenceStore
from rcon.geofences.models import Cooldown, ProtectionKey, Response
from rcon.geofences.runtime import GeoFenceAutomod


@pytest.fixture
def live(rcon, redis, settings, history, clock, snapshot, requested):
    class Live:
        def __init__(self):
            self.settings = settings
            self.life = 0
            self.automod = self.start()

        def start(self):
            return GeoFenceAutomod(
                rcon,
                redis,
                load_settings=lambda: self.settings,
                history=lambda: history,
                clock=clock,
            )

        def step(self, *, inside=True, players=None):
            clock.advance()
            sample = snapshot()
            player = sample.players[0].model_copy(update={"deaths": self.life})
            if not inside:
                player = player.model_copy(update={"position": (1500, 1500, 0)})
            sample = sample.model_copy(
                update={"players": (player,) if players is None else players}
            )
            self.automod.tick(sample)

        @property
        def record(self):
            return self.automod.engine.records[("p1", "seeding/mid")]

        def restart(self):
            self.automod.close()
            self.automod = self.start()

    requested(
        response=Response(
            action="punish",
            grace_seconds=1,
            tolerance_cm=0,
            cooldown_seconds=30,
            punishments_before_kick=1,
        )
    )
    return Live()


def test_restart_retains_grace_but_requires_new_spawn_evidence(live, rcon):
    live.step()
    live.step()  # First warning.
    episode = live.record.episode_id
    live.restart()
    live.step()
    assert [c[0] for c in rcon.calls] == ["warning"]
    assert live.record.episode_id == episode and live.record.warnings == 1
    live.step()  # Resume observation, never grant another grace period.
    live.step()
    assert [c[0] for c in rcon.calls] == ["warning", "punishment"]


@pytest.mark.parametrize("kick_result", (True, False, RuntimeError("kick failed")))
def test_restart_retains_successful_kills_and_kick_outcomes(live, rcon, kick_result):
    live.step()
    live.step()
    live.step()
    assert live.record.punishments == 1
    live.restart()
    live.life = 1
    rcon.kick_result = kick_result
    live.step()
    live.step()
    assert [c[0] for c in rcon.calls] == ["warning", "punishment", "kick"]
    assert rcon.calls[-1][2]["by"] == "AutoMod_GeoFence"
    assert live.record.warnings == 1 and live.record.punishments == 1
    event = live.automod.service.events()[-1]
    assert event["kind"] == "kick"
    assert event["outcome"] == ("performed" if kick_result is True else "failed")
    assert event["progress"]["seeding/mid"]["punishments"] == 1
    for _ in range(4):
        live.step()
    assert len(rcon.calls) == 3  # Failures are also paced, without inflating counts.


def test_restart_same_life_cannot_repeat_a_successful_kill(live, rcon):
    for _ in range(3):
        live.step()
    live.restart()
    for _ in range(5):
        live.step()
    assert [c[0] for c in rcon.calls] == ["warning", "punishment"]


def test_simulated_escalation_is_logged_without_commands(live, rcon):
    live.settings = live.settings.model_copy(update={"dry_run": True})
    for _ in range(3):
        live.step()
    live.life = 1
    live.step()
    live.step()
    assert rcon.calls == []
    event = live.automod.service.events()[-1]
    assert event["kind"] == "kick" and event["outcome"] == "simulated"
    assert live.record.punishments == 1
    live.settings = live.settings.model_copy(update={"dry_run": False})
    live.step()
    assert live.record.punishments == 0 and live.record.warnings == 1
    assert [c[0] for c in rcon.calls] == ["warning"]


@pytest.mark.parametrize("change", ("disable", "release", "suppress", "edit", "round"))
def test_deliberate_policy_or_round_changes_end_the_episode(
    live, requested, history, change
):
    live.step()
    live.step()
    old = live.record.episode_id
    if change == "disable":
        live.settings = live.settings.model_copy(update={"enabled": False})
    elif change == "release":
        live.automod.service.source("seeding").release_request("mid")
    elif change == "suppress":
        live.automod.service.set_manual_override(
            ProtectionKey(source="seeding", protection_id="mid"),
            "force_off",
            by="admin",
            persistent=True,
        )
    elif change == "edit":
        requested(response=Response(action="warn", tolerance_cm=0))
    else:
        history["start"] = 950
    live.step()
    assert all(r.episode_id != old for r in live.automod.engine.records.values())


def test_failed_actions_and_short_disconnect_survive_takeover(live, rcon, redis):
    rcon.punish_result = False
    for _ in range(3):
        live.step()
    live.step(players=())
    old = live.automod
    # Takeover after loss of ownership rather than a clean shutdown.
    redis.delete(old.lock_key)
    live.automod = live.start()
    live.step()
    live.step()
    assert live.record.punishments == 0 and live.record.warnings == 1
    assert len(rcon.calls) == 2
    assert old.offences.save(old.engine) is False
    assert old._publish("running", outcomes=["old_owner"]) is False
    old.close()
    assert redis.get(old.lock_key) == live.automod.token.encode()


def test_corrupt_checkpoint_fails_closed(live, redis, rcon):
    redis.set(live.automod.offences.key, '{"records": "bad"}')
    with pytest.raises(ValidationError):
        live.step()
    assert rcon.calls == []


def test_hosted_error_handler_does_not_overwrite_a_corrupt_checkpoint(
    live, redis, rcon, monkeypatch
):
    from rcon.geofences import runtime

    corrupt = '{"records": "bad"}'
    redis.set(live.automod.offences.key, corrupt)
    monkeypatch.setattr(runtime, "GeoFenceAutomod", lambda *args: live.automod)

    class Stop:
        def __init__(self):
            self.waited = False

        def is_set(self):
            return self.waited

        def wait(self, delay):
            self.waited = True

    runtime.run(Stop(), rcon, redis)
    assert redis.get(live.automod.offences.key) == corrupt.encode()
    assert live.automod.service.get_status()["state"] == "unavailable"
    assert rcon.calls == []


def test_checkpoint_is_scoped_and_covers_long_cooldowns(live, redis, clock):
    live.step()
    engine = live.automod.engine
    engine.last_punish[("p1", False)] = Cooldown(
        player_id="p1", dry_run=False, life=0, until=clock() + 3600
    )
    assert live.automod.offences.save(engine)
    assert redis.ttl(live.automod.offences.key) >= 3599
    other = OffenceStore(
        redis, "geofences:v1:hll:2", "other-lock", "other-token", clock=clock
    )
    untouched = GeoFenceEngine()
    other.load(untouched)
    assert untouched.records == {} and untouched.last_punish == {}
    restored = GeoFenceEngine()
    live.automod.offences.load(restored)
    assert restored.players == {} and restored.violations == {}
    assert restored.last_punish[("p1", False)].until == clock() + 3600


def test_action_claims_allow_confirmed_new_life_but_not_regression(live, clock):
    live.step()
    store = live.automod.offences
    first = store.claim_action("p1", 10, "round", now=clock())
    assert first
    assert store.claim_action("p1", 10, "round", now=clock()) is None
    assert store.claim_action("p1", 9, "round", now=clock()) is None
    second = store.claim_action("p1", 11, "round", now=clock())
    assert second
    assert store.finish_action(*first, now=clock(), delay=1) is False
    assert store.finish_action(*second, now=clock(), delay=30) is True
    assert store.claim_action("p1", 11, "round", now=clock() + 29) is None
    assert store.claim_action("p1", 11, "other-round", now=clock())
    assert store.claim_action("p2", 11, "round", now=clock())


@pytest.mark.parametrize("change", ("lease", "round"))
def test_changes_during_preflight_cancel_warning(live, rcon, redis, history, change):
    live.step()
    automod = live.automod
    original = automod.service.resolve

    def changed(*args):
        result = original(*args)
        if change == "lease":
            redis.set(automod.lock_key, "new_owner")
        else:
            history["start"] = 950
        return result

    automod.service.resolve = changed
    live.step()
    assert rcon.calls == [] and automod.engine.violations == {}
