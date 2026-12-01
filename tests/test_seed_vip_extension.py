"""Seed reward extensions preserve independent memberships and add to the latest grant."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from rcon.api_commands import RconAPI
from rcon.models import (
    PlayerFlag,
    PlayerID,
    PlayerIdentityGame,
    UserConfig,
    VipListRecord,
    VipManagedPlayer,
    enter_session,
)
from rcon.seed_vip.models import Player, ServerPopulation, VipPlayer
from rcon.seed_vip.reward import extend_seed_vip_reward
from rcon.seed_vip.utils import reward_players
from rcon.types import GameEnum, ServerInfo
from rcon.user_config.seed_vip import SeedVIPUserConfig
from rcon.user_config.utils import user_config_scope
from rcon.vip import create_vip_list, delete_vip_list

AWARD_AT = datetime(2030, 6, 10, 12, tzinfo=UTC)
PATRON_EXPIRATION = datetime(2030, 6, 30, 12, tzinfo=UTC)


@pytest.fixture(params=[GameEnum.HLL_WW2, GameEnum.HLL_VIETNAM])
def extension_setup(request, monkeypatch):
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    notifications = []
    monkeypatch.setattr("rcon.seed_vip.reward._notify_vip_sync", notifications.append)
    game = request.param
    pid = (
        uuid4().hex
        if game == GameEnum.HLL_VIETNAM
        else str(76561190000000000 + int(uuid4().hex[:8], 16))
    )
    lists = [
        create_vip_list("Patreon " + uuid4().hex, servers=[31]),
        create_vip_list(
            "Seed " + uuid4().hex, servers=[31], default_expiration_seconds=604800
        ),
    ]
    with enter_session() as s:
        player = PlayerID(player_id=pid)
        player.game_observations.append(
            PlayerIdentityGame(game=game.value, first_seen=AWARD_AT, last_seen=AWARD_AT)
        )
        record = VipListRecord(
            player=player,
            vip_list_id=lists[0]["id"],
            active=True,
            expires_at=PATRON_EXPIRATION,
            notes="Keep Patreon note",
            admin_name="Patreon admin",
        )
        s.add(record)
        s.flush()
        player_pk = player.id
        patreon_id = record.id
    api = object.__new__(RconAPI)
    api.server_info = ServerInfo(number=31, game=game)
    config = SeedVIPUserConfig(
        dry_run=False,
        reward={
            "vip_list_id": lists[1]["id"],
            "extend_existing_vip": True,
            "cumulative": False,
            "timeframe": {"days": 3},
        },
    )

    def grant(**kwargs):
        return extend_seed_vip_reward(
            player_id=pid,
            vip_list_id=lists[1]["id"],
            server_number="31",
            game=game,
            duration=timedelta(days=3),
            description="Seed VIP",
            from_time=AWARD_AT,
            **kwargs,
        )

    try:
        yield api, config, pid, player_pk, patreon_id, lists, grant, notifications
    finally:
        for listing in lists:
            delete_vip_list(listing["id"])
        with enter_session() as s:
            s.execute(delete(PlayerFlag).where(PlayerFlag.player_id_id == player_pk))
            s.execute(
                delete(PlayerIdentityGame).where(
                    PlayerIdentityGame.player_id_id == player_pk
                )
            )
            s.execute(delete(PlayerID).where(PlayerID.id == player_pk))
            s.execute(delete(VipManagedPlayer).where(VipManagedPlayer.player_id == pid))


def test_reward_pipeline_extends_latest_date_and_repeats_in_seed_list(extension_setup):
    api, config, pid, _player_pk, patreon_id, lists, _grant, notifications = (
        extension_setup
    )
    expirations = defaultdict(lambda: AWARD_AT + timedelta(days=3))
    current = {
        pid: VipPlayer(
            player=Player(player_id=pid, name="Patron", current_playtime_seconds=3600),
            expiration_date=PATRON_EXPIRATION,
        )
    }
    for days, expected in [
        (3, datetime(2030, 7, 3, 12, tzinfo=UTC)),
        (6, datetime(2030, 7, 6, 12, tzinfo=UTC)),
    ]:
        rewarded = reward_players(
            rcon=api,
            config=config,
            vip_list_id=lists[1]["id"],
            to_add_vip_steam_ids={pid},
            current_vips=current,
            players_lookup={pid: "Patron"},
            expiration_timestamps=expirations,
            from_time=AWARD_AT,
        )
        assert rewarded == {pid}
        assert expirations[pid] == expected == PATRON_EXPIRATION + timedelta(days=days)
        with enter_session() as s:
            original = s.get(VipListRecord, patreon_id)
            assert original.expires_at == PATRON_EXPIRATION
            assert (
                original.notes == "Keep Patreon note"
                and original.admin_name == "Patreon admin"
            )
            target = s.scalars(
                select(VipListRecord).where(VipListRecord.vip_list_id == lists[1]["id"])
            ).all()
            assert (
                len(target) == 1
                and target[0].active
                and target[0].expires_at == expected
            )
            assert target[0].admin_name == "Seed VIP Reward"
    assert len(notifications) == 2


@pytest.mark.parametrize("kind", ["indefinite", "expired", "inactive", "other_server"])
def test_extension_filters_memberships_by_status_and_server(extension_setup, kind):
    _api, _config, _pid, player_pk, patreon_id, lists, grant, _notifications = (
        extension_setup
    )
    extra = create_vip_list(
        "Other " + uuid4().hex, servers=[32] if kind == "other_server" else [31]
    )
    lists.append(extra)
    with enter_session() as s:
        s.add(
            VipListRecord(
                player_id_id=player_pk,
                vip_list_id=extra["id"],
                admin_name="Other admin",
                active=kind != "inactive",
                expires_at=None
                if kind in ["indefinite", "other_server"]
                else AWARD_AT - timedelta(days=1)
                if kind == "expired"
                else datetime(2031, 1, 1, tzinfo=UTC),
            )
        )
    result = grant()
    assert result == (
        None if kind == "indefinite" else PATRON_EXPIRATION + timedelta(days=3)
    )
    with enter_session() as s:
        target = s.scalar(
            select(VipListRecord).where(VipListRecord.vip_list_id == lists[1]["id"])
        )
        assert (target is None) == (kind == "indefinite")
        assert s.get(VipListRecord, patreon_id).expires_at == PATRON_EXPIRATION


def test_latest_finite_membership_and_inactive_reward_record(extension_setup):
    _api, _config, _pid, player_pk, _patreon_id, lists, grant, _notifications = (
        extension_setup
    )
    extra = create_vip_list("Later finite " + uuid4().hex, servers=[31])
    lists.append(extra)
    later = datetime(2030, 7, 15, 12, tzinfo=UTC)
    with enter_session() as s:
        s.add(
            VipListRecord(
                player_id_id=player_pk,
                vip_list_id=extra["id"],
                admin_name="Other admin",
                active=True,
                expires_at=later,
            )
        )
        target = VipListRecord(
            player_id_id=player_pk,
            vip_list_id=lists[1]["id"],
            admin_name="Old reward",
            active=False,
            expires_at=datetime(2031, 1, 1, tzinfo=UTC),
        )
        s.add(target)
        s.flush()
        target_id = target.id
    assert grant() == later + timedelta(days=3)
    with enter_session() as s:
        target = s.get(VipListRecord, target_id)
        assert target.active and target.expires_at == later + timedelta(days=3)


def test_no_current_vip_starts_from_reward_time(extension_setup):
    _api, _config, _pid, _player_pk, patreon_id, _lists, grant, _notifications = (
        extension_setup
    )
    with enter_session() as s:
        s.get(VipListRecord, patreon_id).expires_at = AWARD_AT - timedelta(days=1)
    assert grant() == AWARD_AT + timedelta(days=3)


def test_dry_run_returns_real_extension_without_writes(extension_setup):
    _api, _config, _pid, _player_pk, patreon_id, lists, grant, notifications = (
        extension_setup
    )
    assert grant(dry_run=True) == PATRON_EXPIRATION + timedelta(days=3)
    with enter_session() as s:
        assert (
            s.scalar(
                select(VipListRecord).where(VipListRecord.vip_list_id == lists[1]["id"])
            )
            is None
        )
        assert s.get(VipListRecord, patreon_id).expires_at == PATRON_EXPIRATION
    assert notifications == []


def test_concurrent_awards_extend_serially_across_reward_lists(extension_setup):
    api, _config, pid, _player_pk, _patreon_id, lists, _grant, _notifications = (
        extension_setup
    )
    extra = create_vip_list("Other seed " + uuid4().hex, servers=[31])
    lists.append(extra)

    def award(list_id):
        return extend_seed_vip_reward(
            player_id=pid,
            vip_list_id=list_id,
            server_number=31,
            game=api.server_info.game,
            duration=timedelta(days=3),
            description="Seed VIP",
            from_time=AWARD_AT,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(award, [lists[1]["id"], extra["id"]]))
    assert set(results) == {
        PATRON_EXPIRATION + timedelta(days=3),
        PATRON_EXPIRATION + timedelta(days=6),
    }


def test_native_indefinite_without_a_membership_is_not_downgraded(extension_setup):
    _api, _config, _pid, _player_pk, patreon_id, _lists, grant, notifications = (
        extension_setup
    )
    with enter_session() as s:
        s.delete(s.get(VipListRecord, patreon_id))
    assert grant(native_indefinite_vip=True) is None
    assert notifications == []


@pytest.mark.parametrize("mode", ["disabled", "finite", "indefinite"])
def test_seed_transition_rewards_existing_vips_only_when_eligible(
    extension_setup, monkeypatch, mode
):
    from rcon.seed_vip import service

    api, config, pid, _player_pk, patreon_id, lists, _grant, notifications = (
        extension_setup
    )
    config.enabled = True
    config.reward.extend_existing_vip = mode != "disabled"
    config.requirements.minimum_play_time.hours = 0
    config.requirements.minimum_play_time.minutes = 0
    expiration = None if mode == "indefinite" else PATRON_EXPIRATION
    with enter_session() as s:
        s.get(VipListRecord, patreon_id).expires_at = expiration
    player = Player(player_id=pid, name="Patron", current_playtime_seconds=3600)
    configs = iter([config, config, config.model_copy(update={"enabled": False})])
    gamestates = iter(
        [
            {"num_allied_players": 0, "num_axis_players": 0},
            {"num_allied_players": 50, "num_axis_players": 50},
        ]
    )
    messages = []
    monkeypatch.setattr(SeedVIPUserConfig, "load_from_db", lambda: next(configs))
    monkeypatch.setattr(service, "get_rcon_api", lambda: api)
    monkeypatch.setattr(service, "get_gamestate", lambda **_: next(gamestates))
    monkeypatch.setattr(
        service,
        "get_online_players",
        lambda **_: ServerPopulation(players={pid: player}),
    )
    monkeypatch.setattr(
        service,
        "get_vips",
        lambda **_: {pid: VipPlayer(player=player, expiration_date=expiration)},
    )
    monkeypatch.setattr(
        service, "message_players", lambda **kwargs: messages.append(kwargs)
    )
    monkeypatch.setattr(service, "sleep", lambda *_: None)

    service.run()

    expected = {pid} if mode == "finite" else set()
    assert messages[0]["steam_ids"] == expected
    if expected:
        assert messages[0]["expiration_timestamps"][pid] == (
            PATRON_EXPIRATION + timedelta(days=3)
        )
    assert messages[1]["steam_ids"] == set()
    assert len(notifications) == bool(expected)
    with enter_session() as s:
        target = s.scalar(
            select(VipListRecord).where(VipListRecord.vip_list_id == lists[1]["id"])
        )
        assert (target is not None) == bool(expected)
        assert s.get(VipListRecord, patreon_id).expires_at == expiration


def test_legacy_seed_config_defaults_to_skip_and_new_flag_round_trips():
    legacy = SeedVIPUserConfig().model_dump(mode="json")
    legacy["reward"].pop("extend_existing_vip")
    assert not SeedVIPUserConfig.model_validate(legacy).reward.extend_existing_vip
    legacy["reward"]["extend_existing_vip"] = True
    try:
        with user_config_scope(server_number=29):
            SeedVIPUserConfig.save_to_db(legacy)
            assert SeedVIPUserConfig.load_from_db().reward.extend_existing_vip
    finally:
        with enter_session() as s:
            s.execute(
                delete(UserConfig).where(
                    UserConfig.server_number == 29,
                    UserConfig.name == SeedVIPUserConfig.NAME,
                )
            )
