from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from rcon.geofences import configuration
from rcon.geofences.configuration import ConfigurationConflict
from rcon.geofences.models import Scope, fingerprint
from rcon.user_config.geofences import GeoFenceUserConfig


@pytest.fixture
def store(monkeypatch):
    state = SimpleNamespace(row=None, locks=[], added=[])

    class Session:
        def execute(self, statement, params):
            state.locks.append((str(statement), params))

        def add(self, row):
            state.added.append(row)
            state.row = row

    @contextmanager
    def session():
        yield Session()

    def row(sess, scope):
        assert state.locks, "Lock must precede reading the current document"
        return state.row

    monkeypatch.setattr(configuration, "_session", session)
    monkeypatch.setattr(configuration, "_row", row)
    return state


def test_atomic_creation_and_stale_writer_rejection(store):
    scope = Scope(game="hll", server_number=3)
    defaults = GeoFenceUserConfig().model_dump(mode="json")
    saved = configuration.save_configuration(
        scope, {**defaults, "enabled": True}, expected_revision=fingerprint(defaults)
    )
    assert len(store.added) == 1
    assert store.row.server_number == 3 and store.row.game == 1
    assert "pg_advisory_xact_lock" in store.locks[0][0]
    with pytest.raises(ConfigurationConflict):
        configuration.save_configuration(
            scope, defaults, expected_revision=fingerprint(defaults)
        )
    assert store.row.value == saved["config"]
    assert saved["scope"] == {"game": "hll", "server_number": 3}


def test_edit_permission_cannot_activate_or_modify_live_configuration(store):
    scope = Scope(game="hllv", server_number=1)
    defaults = GeoFenceUserConfig().model_dump(mode="json")
    configuration.save_configuration(scope, defaults, can_control=False)
    assert store.row.game == 2
    for config in ({**defaults, "enabled": True}, {**defaults, "dry_run": False}):
        with pytest.raises(PermissionError):
            configuration.save_configuration(scope, config, can_control=False)
    configuration.save_configuration(
        scope, {**defaults, "enabled": True, "dry_run": False}
    )
    with pytest.raises(PermissionError):
        configuration.save_configuration(scope, store.row.value, can_control=False)


def test_game_validation_precedes_any_database_mutation(store, boundary):
    with pytest.raises(ValueError, match="game must match"):
        configuration.save_configuration(
            Scope(game="hllv", server_number=1),
            {
                "manual": [
                    {
                        "key": {"source": "manual", "protection_id": "area"},
                        "label": "Area",
                        "boundary": boundary.model_dump(mode="json"),
                    }
                ]
            },
        )
    assert not store.locks and not store.added


def test_database_commit_failure_is_not_reported_as_success(monkeypatch):
    from sqlalchemy.exc import ProgrammingError

    calls = []

    @contextmanager
    def transaction():
        yield SimpleNamespace(execute=lambda *args: None, add=calls.append)
        raise ProgrammingError("commit", {}, RuntimeError("database write failed"))

    monkeypatch.setattr(
        "rcon.models.get_session_maker", lambda: SimpleNamespace(begin=transaction)
    )
    monkeypatch.setattr(configuration, "_row", lambda session, scope: None)
    with pytest.raises(ProgrammingError):
        configuration.save_configuration(Scope(game="hll", server_number=1), {})
    assert len(calls) == 1
