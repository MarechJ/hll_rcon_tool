from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import InvalidRequestError, ProgrammingError

import rcon.vip_sync_service as service_module
from rcon.vip_sync_service import (
    VipSyncDatabaseUnavailableError,
    database_record_to_sync_record,
    get_record_player_name,
    read_gameserver_vips,
)

NOW = datetime(2030, 1, 1, tzinfo=UTC)


def database_record(*, names, description="Supporter"):
    return SimpleNamespace(
        player=SimpleNamespace(
            player_id="player-1",
            names=[SimpleNamespace(name=name) for name in names],
        ),
        description=description,
        active=True,
        created_at=NOW,
        expires_at=None,
    )


class FakeRcon:
    def __init__(self, vips):
        self.vips = vips

    def get_vip_ids(self):
        return self.vips


def test_uses_first_database_name():
    record = database_record(names=["Newest", "Older"])

    assert get_record_player_name(record) == "Newest"


def test_missing_database_name_returns_empty_string():
    record = database_record(names=[])

    assert get_record_player_name(record) == ""


def test_blank_latest_database_name_uses_older_known_alias():
    record = database_record(names=[" ", "Older known name"])

    assert get_record_player_name(record) == "Older known name"


def test_database_record_conversion():
    record = database_record(names=["Player"])

    converted = database_record_to_sync_record(record)

    assert converted.player_id == "player-1"
    assert converted.player_name == "Player"
    assert converted.description == "Supporter"
    assert converted.active is True
    assert converted.created_at == NOW
    assert converted.expires_at is None


def test_reads_hll_gameserver_vips():
    rcon = FakeRcon(
        [
            {
                "player_id": "76561198080212634",
                "name": "Player",
                "vip_expiration": None,
            }
        ]
    )

    assert read_gameserver_vips(rcon) == {"76561198080212634": "Player"}


def test_reads_empty_hllv_comment():
    rcon = FakeRcon(
        [
            {
                "player_id": "00025182eb1149fabc454d25847b690e",
                "name": "",
                "vip_expiration": None,
            }
        ]
    )

    assert read_gameserver_vips(rcon) == {"00025182eb1149fabc454d25847b690e": ""}


@pytest.fixture
def isolated_sync_session(monkeypatch):
    monkeypatch.setattr(
        service_module,
        "get_session_maker",
        lambda: SimpleNamespace(begin=lambda: nullcontext(SimpleNamespace())),
    )


@pytest.mark.parametrize("sqlstate", ["42P01", "42703"])
def test_database_plan_reports_unavailable_schema(
    monkeypatch, isolated_sync_session, sqlstate
):
    error = ProgrammingError(
        "SELECT * FROM vip_list", {}, SimpleNamespace(sqlstate=sqlstate)
    )

    def fail_to_load(*args, **kwargs):
        raise error

    monkeypatch.setattr(service_module, "load_database_sync_state", fail_to_load)
    with pytest.raises(
        VipSyncDatabaseUnavailableError, match="apply database migrations first"
    ) as caught:
        service_module.build_database_vip_sync_plan({}, server_number=1, timestamp=NOW)
    assert caught.value.__cause__ is error


@pytest.mark.parametrize(
    "error",
    [
        ProgrammingError("SELECT 1", {}, SimpleNamespace(sqlstate="42883")),
        InvalidRequestError("Invalid session operation"),
    ],
)
def test_database_plan_preserves_non_schema_errors(
    monkeypatch, isolated_sync_session, error
):
    def fail_to_load(*args, **kwargs):
        raise error

    monkeypatch.setattr(service_module, "load_database_sync_state", fail_to_load)
    with pytest.raises(type(error)) as caught:
        service_module.build_database_vip_sync_plan({}, server_number=1, timestamp=NOW)
    assert caught.value is error


def test_database_plan_normalizes_environment_server_number(
    monkeypatch, isolated_sync_session
):
    from rcon.types import VipListSyncMethod

    def load(sess, server_number):
        assert type(server_number) is int
        assert server_number == 2
        return [], VipListSyncMethod.IGNORE_UNKNOWN

    monkeypatch.setattr(service_module, "load_database_sync_state", load)
    assert (
        service_module.build_database_vip_sync_plan({}, server_number="2").to_remove
        == frozenset()
    )
