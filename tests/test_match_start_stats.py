from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, PropertyMock, call

import pytest


@pytest.fixture(params=["hll", "hllv"])
def match_start(monkeypatch, request):
    monkeypatch.setenv("HLL_MAINTENANCE_CONTAINER", "1")
    monkeypatch.setenv("SERVER_NUMBER", "1")

    from rcon import hooks
    from rcon.game.hll.profile import HLL_PROFILE
    from rcon.game.hllv.profile import HLLV_PROFILE

    profile, layer_id = {
        "hll": (HLL_PROFILE, "carentan_warfare"),
        "hllv": (HLLV_PROFILE, "wdevb_conquest_day"),
    }[request.param]
    layer = profile.parse_layer(layer_id)
    now = datetime.now(UTC)
    struct_log = {"event_time": now, "timestamp_ms": int(now.timestamp() * 1_000)}
    rcon = Mock(spec=hooks.Rcon)
    rcon.game_profile = profile
    rcon.get_gamestate.return_value = {
        "current_map": {"id": layer_id},
        "game_mode": layer.game_mode,
        "match_time": 5_400,
        "initial_morale": 100,
    }
    previous_map = {"name": layer_id, "start": 1_000, "end": 2_000}
    history = MagicMock()
    history.__len__.return_value = 2
    history.__getitem__.side_effect = [
        {"name": layer_id, "end": 2_000},
        previous_map,
    ].__getitem__
    vm = MagicMock()
    vm.enabled = True
    vm.config.remind_on_match_start = False
    vm.get_result_message.return_value = "Previous match vote results"
    vote_map = Mock(return_value=vm)
    audit = Mock()
    first_job = object()
    missing_logs = Mock(return_value=first_job)
    stats = Mock()
    logger = Mock()
    redis = Mock()
    redis.getdel.return_value = None
    monkeypatch.setattr(hooks, "guess_map_from_log", Mock(return_value=layer))
    monkeypatch.setattr(hooks, "invalidates", lambda *args: nullcontext())
    monkeypatch.setattr(hooks, "get_redis_client", lambda: redis)
    monkeypatch.setattr(hooks, "MapsHistory", lambda: history)
    monkeypatch.setattr(hooks, "VoteMap", vote_map)
    monkeypatch.setattr(hooks, "send_to_discord_audit", audit)
    monkeypatch.setattr(hooks, "save_missing_match_logs_worker", missing_logs)
    monkeypatch.setattr(hooks, "record_stats_worker", stats)
    monkeypatch.setattr(hooks, "logger", logger)
    trace = Mock()
    for name, mock in (
        ("vote_map", vote_map),
        ("record_result", vm.record_result),
        ("result_message", vm.get_result_message),
        ("audit", audit),
        ("restart", vm.restart),
        ("reminder", vm.send_reminder),
        ("missing_logs", missing_logs),
        ("stats", stats),
    ):
        trace.attach_mock(mock, name)
    return SimpleNamespace(
        run=lambda: hooks.handle_new_match_start(rcon, struct_log),
        rcon=rcon,
        history=history,
        previous_map=previous_map,
        vm=vm,
        vote_map=vote_map,
        audit=audit,
        first_job=first_job,
        missing_logs=missing_logs,
        stats=stats,
        logger=logger,
        trace=trace,
    )


def assert_stats_enqueued_once(match_start):
    match_start.missing_logs.assert_called_once_with(match_start.previous_map)
    match_start.stats.assert_called_once_with(
        match_start.previous_map, match_start.first_job
    )
    assert match_start.trace.mock_calls[-2:] == [
        call.missing_logs(match_start.previous_map),
        call.stats(match_start.previous_map, match_start.first_job),
    ]


@pytest.mark.parametrize("force_reminder", [False, True])
def test_success_preserves_votemap_order_and_stats_dependency(
    match_start, force_reminder
):
    match_start.vm.config.remind_on_match_start = force_reminder

    match_start.run()

    match_start.history.save_new_map.assert_called_once()
    assert match_start.trace.mock_calls == [
        call.vote_map(),
        call.record_result(match_start.previous_map),
        call.result_message(),
        call.audit(
            command_name="on_match_start",
            message="Previous match vote results",
            md_escape_message=False,
            flatten=False,
        ),
        call.restart(),
        call.reminder(force=force_reminder),
        call.missing_logs(match_start.previous_map),
        call.stats(match_start.previous_map, match_start.first_job),
    ]
    assert_stats_enqueued_once(match_start)
    match_start.logger.exception.assert_not_called()


def test_disabled_votemap_still_enqueues_stats(match_start):
    match_start.vm.enabled = False

    match_start.run()

    assert match_start.trace.mock_calls == [
        call.vote_map(),
        call.missing_logs(match_start.previous_map),
        call.stats(match_start.previous_map, match_start.first_job),
    ]
    assert_stats_enqueued_once(match_start)


@pytest.mark.parametrize("error_type", [BrokenPipeError, ConnectionResetError])
@pytest.mark.parametrize(
    "failure",
    [
        "constructor",
        "enabled",
        "record_result",
        "result_message",
        "audit",
        "restart",
        "reminder",
    ],
)
def test_votemap_failure_enqueues_stats_and_propagates_original_error(
    match_start, monkeypatch, failure, error_type
):
    error = error_type("Synthetic VoteMap connection failure")
    if failure == "constructor":
        match_start.vote_map.side_effect = error
    elif failure == "enabled":
        monkeypatch.setattr(
            type(match_start.vm),
            "enabled",
            PropertyMock(side_effect=error),
            raising=False,
        )
    else:
        getattr(match_start.trace, failure).side_effect = error

    with pytest.raises(error_type) as caught:
        match_start.run()

    assert caught.value is error
    match_start.history.save_new_map.assert_called_once()
    assert_stats_enqueued_once(match_start)
    match_start.logger.exception.assert_not_called()


@pytest.mark.parametrize("worker", ["missing_logs", "stats"])
@pytest.mark.parametrize("votemap_fails", [False, True])
def test_stats_enqueue_failure_is_logged_without_retry_or_masking_votemap_error(
    match_start, worker, votemap_fails
):
    error = BrokenPipeError("Synthetic VoteMap restart failure")
    getattr(match_start, worker).side_effect = RuntimeError("Synthetic enqueue failure")
    if votemap_fails:
        match_start.vm.restart.side_effect = error
        with pytest.raises(BrokenPipeError) as caught:
            match_start.run()
        assert caught.value is error
    else:
        match_start.run()

    match_start.missing_logs.assert_called_once_with(match_start.previous_map)
    if worker == "missing_logs":
        match_start.stats.assert_not_called()
    else:
        match_start.stats.assert_called_once_with(
            match_start.previous_map, match_start.first_job
        )
    match_start.logger.exception.assert_called_once_with(
        "Unexpected error while running stats worker"
    )


def test_match_setup_failure_still_finalizes_previous_match(match_start):
    error = RuntimeError("Synthetic game-state read failure")
    match_start.rcon.get_gamestate.side_effect = error

    with pytest.raises(RuntimeError) as caught:
        match_start.run()

    assert caught.value is error
    match_start.history.save_new_map.assert_not_called()
    assert_stats_enqueued_once(match_start)
