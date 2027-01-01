import os
import threading
import time
from unittest import mock

import pytest

os.environ.setdefault("HLL_MAINTENANCE_CONTAINER", "1")
os.environ.setdefault("SERVER_NUMBER", "1")

from sqlalchemy import inspect, select, text

from rcon import scoreboard
from rcon.process_supervisor import programs


@pytest.fixture(autouse=True)
def reset_scoreboard_engine():
    previous = scoreboard._ENGINE
    scoreboard._ENGINE = None
    yield
    scoreboard._ENGINE = previous


def test_enter_session_creates_engine_and_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(scoreboard, "SCOREBOARD_DB_PATH", tmp_path / "scoreboard.db")

    with scoreboard.enter_session() as session:
        assert session.execute(text("SELECT 1")).scalar() == 1
        assert session.execute(select(scoreboard.Webhook)).all() == []

    engine = scoreboard.get_engine()
    assert "webhooks" in inspect(engine).get_table_names()


def test_get_engine_create_all_failure_does_not_cache_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(scoreboard, "SCOREBOARD_DB_PATH", tmp_path / "scoreboard.db")

    with (
        mock.patch.object(
            scoreboard.Base.metadata, "create_all", side_effect=RuntimeError("boom")
        ),
        pytest.raises(RuntimeError, match="boom"),
    ):
        scoreboard.get_engine()
    assert scoreboard._ENGINE is None

    engine = scoreboard.get_engine()
    assert "webhooks" in inspect(engine).get_table_names()


def test_get_engine_concurrent_first_call(tmp_path, monkeypatch):
    monkeypatch.setattr(scoreboard, "SCOREBOARD_DB_PATH", tmp_path / "scoreboard.db")

    create_all_engines = []
    real_create_all = scoreboard.Base.metadata.create_all

    def spy_create_all(engine, *args, **kwargs):
        create_all_engines.append(engine)
        time.sleep(0.2)
        return real_create_all(engine, *args, **kwargs)

    barrier = threading.Barrier(2)
    engines = [None, None]
    errors = []

    def call_get_engine(index):
        try:
            barrier.wait()
            engines[index] = scoreboard.get_engine()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=call_get_engine, args=(index,)) for index in range(2)
    ]
    with mock.patch.object(
        scoreboard.Base.metadata, "create_all", side_effect=spy_create_all
    ):
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert errors == []
    assert engines[0] is engines[1]
    assert len(create_all_engines) == 1


def test_run_scoreboard_under_process_supervisor(tmp_path, monkeypatch):
    monkeypatch.setattr(
        scoreboard, "SCOREBOARD_DB_PATH", tmp_path / "scoreboard.db", raising=False
    )
    monkeypatch.setattr(scoreboard, "Base", mock.Mock(metadata=mock.Mock()))
    monkeypatch.setattr("pathlib.Path.exists", lambda self: True)

    def fake_run():
        with scoreboard.enter_session() as session:
            session.execute(text("SELECT 1"))

    monkeypatch.setattr(scoreboard, "run", fake_run)

    programs.run_scoreboard()
