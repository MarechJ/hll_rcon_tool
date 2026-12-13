"""No database or gameserver is needed for automod contract tests."""

import os
from types import SimpleNamespace

import fakeredis
import pytest

os.environ.setdefault("HLL_MAINTENANCE_CONTAINER", "1")
os.environ.setdefault("SERVER_NUMBER", "1")

from crcon_geofences import Boundary, MapReference, Rectangle, Zone
from rcon.geofences.models import Player, Response, Scope, Settings, Snapshot
from rcon.geofences.runtime import verified_round
from rcon.geofences.service import GeoFenceService
from rcon.types import GameEnum, ServerInfo


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds=1):
        self.now += seconds


class FakeRcon:
    server_info = ServerInfo(game=GameEnum.HLL_WW2, number=1)
    game_profile = SimpleNamespace(
        game=GameEnum.HLL_WW2,
        parse_game_mode_or_none=lambda value: (
            SimpleNamespace(value=value.lower()) if value else None
        ),
    )

    def __init__(self):
        self.calls = []
        self.warning_result = True
        self.punish_result = True
        self.kick_result = True

    def message_player(self, *args, **kwargs):
        self.calls.append(("warning", args, kwargs))
        if isinstance(self.warning_result, Exception):
            raise self.warning_result
        return self.warning_result

    def punish(self, *args, **kwargs):
        self.calls.append(("punishment", args, kwargs))
        if isinstance(self.punish_result, Exception):
            raise self.punish_result
        return self.punish_result

    def kick(self, *args, **kwargs):
        self.calls.append(("kick", args, kwargs))
        if isinstance(self.kick_result, Exception):
            raise self.kick_result
        return self.kick_result


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def redis():
    return fakeredis.FakeRedis()


@pytest.fixture
def service(redis, clock):
    return GeoFenceService(redis, Scope(game="hll", server_number=1), clock=clock)


@pytest.fixture
def reference():
    return MapReference(game="hll", map_id="map", layer_id="layer", game_mode="warfare")


@pytest.fixture
def boundary():
    return Boundary(
        id="boundary",
        game="hll",
        zones=(
            Zone(
                id="closed",
                mode="deny",
                rectangles=(Rectangle(x_min=0, y_min=0, x_max=1000, y_max=1000),),
            ),
        ),
    )


@pytest.fixture
def settings():
    return Settings(enabled=True, dry_run=False)


@pytest.fixture
def history():
    return {"name": "layer", "start": 900, "end": None, "guessed": False}


@pytest.fixture
def snapshot(reference, clock, history):
    def make(*, position=None, players=None, **kwargs):
        player = Player(
            id="p1",
            name="Player",
            team="allies",
            role="rifleman",
            level=20,
            position=position or (200 + clock() - 1000, 200, 0),
        )
        return Snapshot(
            reference=reference,
            round_id=verified_round(history, reference.layer_id, clock()),
            session_at=clock(),
            players_at=clock(),
            players=(player,) if players is None else players,
            **kwargs,
        )

    return make


@pytest.fixture
def requested(service, boundary):
    def make(protection_id="mid", *, source="seeding", **kwargs):
        service.source(source).upsert_request(
            protection_id,
            boundary=boundary,
            label=protection_id,
            response=kwargs.pop(
                "response",
                Response(
                    action="punish",
                    grace_seconds=3,
                    cooldown_seconds=10,
                    tolerance_cm=0,
                ),
            ),
            ttl_seconds=kwargs.pop("ttl_seconds", 3600),
            **kwargs,
        )

    return make


@pytest.fixture
def rcon():
    return FakeRcon()
