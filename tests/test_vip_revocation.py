"""Exercise durable VIP ownership against PostgreSQL, including bulk changes."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete

from rcon.models import (
    PlayerID,
    PlayerIdentityGame,
    VipManagedPlayer,
    enter_session,
)
from rcon.types import GameEnum
from rcon.vip import (
    add_record_to_vip_list,
    cleanup_expired_vip_records,
    create_vip_list,
    delete_vip_list,
    delete_vip_list_record,
    delete_vip_list_records,
    edit_vip_list,
    edit_vip_list_record,
    edit_vip_list_records,
)
from rcon.vip_sync_service import build_database_vip_sync_plan


@pytest.fixture(params=[GameEnum.HLL_WW2, GameEnum.HLL_VIETNAM])
def managed_vip(request, monkeypatch):
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    game = request.param
    player_id = (
        str(76561190000000000 + int(uuid4().hex[:8], 16))
        if game == GameEnum.HLL_WW2
        else uuid4().hex
    )
    now = datetime.now(UTC)
    with enter_session() as sess:
        player = PlayerID(player_id=player_id)
        player.game_observations.append(
            PlayerIdentityGame(game=game.value, first_seen=now, last_seen=now)
        )
        sess.add(player)
    lists = [create_vip_list(f"Revocation {uuid4().hex}", servers=[31])]
    record = add_record_to_vip_list(player_id, lists[0]["id"], target_game=game)
    try:
        yield game, player_id, lists, record
    finally:
        for listing in lists:
            delete_vip_list(listing["id"])
        with enter_session() as sess:
            sess.execute(
                delete(VipManagedPlayer).where(VipManagedPlayer.player_id == player_id)
            )
            sess.execute(delete(PlayerID).where(PlayerID.player_id == player_id))


@pytest.mark.parametrize(
    "operation",
    ["delete", "bulk_delete", "list_delete", "move", "bulk_move", "scope", "cleanup"],
)
@pytest.mark.parametrize("server_number", [31, "31"])
def test_lost_membership_revokes_only_managed_vip(
    managed_vip, operation, server_number
):
    _game, player_id, lists, record = managed_vip
    if operation == "delete":
        delete_vip_list_record(record["id"])
    elif operation == "bulk_delete":
        delete_vip_list_records([record["id"]])
    elif operation == "list_delete":
        delete_vip_list(lists[0]["id"])
    elif operation in ("move", "bulk_move"):
        lists.append(create_vip_list(f"Destination {uuid4().hex}", servers=[32]))
        if operation == "move":
            edit_vip_list_record(record["id"], vip_list_id=lists[1]["id"])
        else:
            edit_vip_list_records([record["id"]], vip_list_id=lists[1]["id"])
    elif operation == "scope":
        edit_vip_list(lists[0]["id"], servers=[32])
    else:
        edit_vip_list(lists[0]["id"], expired_retention_days=0)
        edit_vip_list_record(
            record["id"], expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
        assert cleanup_expired_vip_records() >= 1

    plan = build_database_vip_sync_plan(
        {player_id: "Player", "unmanaged": "Manual VIP"}, server_number
    )
    assert player_id in plan.to_remove
    assert "unmanaged" in plan.unknown
    assert "unmanaged" not in plan.to_remove
    # A failed RCON removal must remain in subsequent plans, including restart.
    assert (
        player_id in build_database_vip_sync_plan({player_id: "Player"}, 31).to_remove
    )
    assert player_id not in build_database_vip_sync_plan({}, 31).to_remove
    if operation in ("move", "bulk_move", "scope"):
        assert player_id in {
            item.player_id for item in build_database_vip_sync_plan({}, 32).to_add
        }


def test_other_active_list_prevents_revocation(managed_vip):
    game, player_id, lists, record = managed_vip
    lists.append(create_vip_list(f"Other entitlement {uuid4().hex}", servers=[31]))
    add_record_to_vip_list(player_id, lists[1]["id"], target_game=game)
    delete_vip_list_record(record["id"])
    plan = build_database_vip_sync_plan({player_id: "Player"}, 31)
    assert player_id not in plan.to_remove
    assert player_id not in plan.unknown
