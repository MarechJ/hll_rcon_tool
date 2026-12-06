import pytest
from pydantic import ValidationError

from rcon.geofences.models import ProtectionKey, Response, Scope
from rcon.geofences.service import GeoFenceService


def test_multiple_protections_and_owned_release(
    service, requested, settings, reference
):
    requested("mid")
    requested("last")
    requested("custom", source="event")
    service.source("seeding").release_request("mid")
    entries, _ = service.resolve(settings, reference, "round")
    assert {e.protection.key.value for e in entries} == {"seeding/last", "event/custom"}
    service.source("event").release_request("last")
    assert len(service.registry().requests) == 2


def test_renewal_retains_revision_but_behaviour_change_resets_it(
    service, requested, clock
):
    requested(reason="Old condition")
    first = service.registry().requests[0]
    clock.advance()
    requested(reason="New explanation")
    second = service.registry().requests[0]
    assert second.revision == first.revision
    assert second.expires_at > first.expires_at
    requested(response=Response(action="warn"))
    assert service.registry().requests[0].revision != first.revision


def test_expired_or_released_recreation_gets_new_revision(
    service, requested, clock, settings, reference
):
    requested(ttl_seconds=2)
    first = service.registry().requests[0].revision
    clock.advance(2)
    entries, decisions = service.resolve(settings, reference, "round")
    assert entries == () and decisions[0]["state"] == "expired"
    requested()
    assert service.registry().requests[0].revision != first
    second = service.registry().requests[0].revision
    service.source("seeding").release_request("mid")
    requested()
    assert service.registry().requests[0].revision != second


def test_manual_stop_survives_renewal_and_release(
    service, requested, settings, reference
):
    requested()
    target = ProtectionKey(source="seeding", protection_id="mid")
    service.set_manual_override(target, "force_off", by="admin", round_id="round")
    requested()
    entries, decisions = service.resolve(settings, reference, "round")
    assert not entries and decisions[0]["state"] == "suppressed"
    service.source("seeding").release_request("mid")
    assert service.resolve(settings, reference, "round")[1][0]["state"] == "suppressed"
    requested()
    assert len(service.resolve(settings, reference, "next_round")[0]) == 1


def test_persistent_stop_requires_explicit_reset(
    service, requested, settings, reference
):
    requested()
    target = ProtectionKey(source="seeding", protection_id="mid")
    service.set_manual_override(target, "force_off", by="admin", persistent=True)
    assert not service.resolve(settings, reference, "new_round")[0]
    service.set_manual_override(target, "automatic", by="admin")
    assert len(service.resolve(settings, reference, "new_round")[0]) == 1


def test_force_on_has_own_definition_and_idempotent_revision(
    service, requested, settings, reference, clock
):
    requested(ttl_seconds=1)
    protection = service.registry().requests[0].protection
    service.set_manual_override(
        protection.key, "force_on", by="admin", replacement=protection, persistent=True
    )
    first = service.registry().overrides[0].revision
    service.set_manual_override(
        protection.key, "force_on", by="admin2", replacement=protection, persistent=True
    )
    assert service.registry().overrides[0].revision == first
    clock.advance(2)
    service.source("seeding").release_request("mid")
    assert len(service.resolve(settings, reference, "round")[0]) == 1
    assert not service.resolve(
        settings.model_copy(update={"enabled": False}), reference, "round"
    )[0]


@pytest.mark.parametrize("options", ({}, {"persistent": True, "round_id": "round"}))
def test_ambiguous_override_lifetime_rejected(service, options):
    with pytest.raises(ValueError):
        service.set_manual_override(
            ProtectionKey(source="seed", protection_id="mid"),
            "force_off",
            by="admin",
            **options,
        )


def test_force_on_needs_exact_target_and_definition(service, requested):
    requested()
    p = service.registry().requests[0].protection
    with pytest.raises(ValueError):
        service.set_manual_override(p.key, "force_on", by="admin", persistent=True)
    with pytest.raises(ValueError):
        service.set_manual_override(
            ProtectionKey(source="another", protection_id="mid"),
            "force_on",
            by="admin",
            persistent=True,
            replacement=p,
        )


@pytest.mark.parametrize("ttl", (0, -1, True, 1.5, 3601))
def test_invalid_lease_rejected(service, boundary, ttl):
    with pytest.raises(ValueError):
        service.source("test").upsert_request(
            "p", boundary=boundary, label="test", ttl_seconds=ttl
        )


def test_scope_and_source_validation(redis, clock, service, requested, boundary):
    requested()
    other_server = GeoFenceService(
        redis, Scope(game="hll", server_number=2), clock=clock
    )
    other_game = GeoFenceService(
        redis, Scope(game="hllv", server_number=1), clock=clock
    )
    assert not other_server.registry().requests and not other_game.registry().requests
    with pytest.raises(ValueError):
        other_game.source("test").upsert_request("p", boundary=boundary, label="test")
    with pytest.raises(ValueError):
        service.source("manual")
    with pytest.raises(ValidationError):
        service.source("bad/source")


def test_round_and_map_scope(service, requested, settings, reference):
    requested(round_id="old_round")
    assert (
        service.resolve(settings, reference, "new_round")[1][0]["state"]
        == "other_round"
    )
    requested()
    other_map = reference.model_copy(update={"map_id": "other"})
    p = service.registry().requests[0].protection
    service.source("seed").upsert_request(
        "scoped",
        boundary=p.boundary.model_copy(update={"map_id": "map"}),
        label="Scoped",
    )
    decisions = service.resolve(settings, other_map, "round")[1]
    assert (
        next(d for d in decisions if d["key"] == "seed/scoped")["state"] == "other_map"
    )


def test_corrupt_registry_is_not_silently_overwritten(service, requested):
    service.redis.set(service.state_key, '{"version":999}')
    with pytest.raises(ValidationError):
        requested()
    assert service.redis.get(service.state_key) == b'{"version":999}'


def test_event_api_cursor(service):
    service.emit("test", key="one")
    first = service.events(limit=1)
    service.emit("test", key="two")
    second = service.events(after=first[0]["event_id"])
    assert [e["key"] for e in second] == ["two"]


def test_concurrent_sources_do_not_lose_requests(service, boundary):
    from concurrent.futures import ThreadPoolExecutor

    def publish(n):
        service.source(f"source{n}").upsert_request(
            "boundary", boundary=boundary, label="Area"
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(publish, range(8)))
    assert len(service.registry().requests) == 8
