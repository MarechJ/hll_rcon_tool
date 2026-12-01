"""Moving memberships is an atomic fresh grant, not a pointer-only edit."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from rcon.api_commands import RconAPI
from rcon.commands import HLLCommandFailedError
from rcon.models import (
    PlayerFlag,
    PlayerID,
    VipList,
    VipListImport,
    VipListPendingRecord,
    VipListRecord,
    VipManagedPlayer,
    enter_session,
)
from rcon.types import GameEnum
from rcon.vip import (
    create_vip_list,
    delete_vip_list,
    edit_vip_list,
    reconcile_vip_list_flags,
)
from rcon.vip_sync_service import build_database_vip_sync_plan


@pytest.fixture(params=[GameEnum.HLL_WW2, GameEnum.HLL_VIETNAM])
def move_setup(request, monkeypatch):
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    notifications = []
    monkeypatch.setattr("rcon.vip_move._notify_vip_sync", notifications.append)
    tag = uuid4().hex[:10]
    source = create_vip_list(
        f"Move source {tag}", servers=[31], flags=[f"source-{tag}"]
    )
    target = create_vip_list(
        f"Move destination {tag}",
        servers=[32],
        flags=[f"target-{tag}"],
        default_expiration_seconds=604800,
    )
    record_ids = []
    player_ids = []
    internal_player_ids = []
    with enter_session() as sess:
        for index in range(2):
            player_id = (
                uuid4().hex
                if request.param == GameEnum.HLL_VIETNAM
                else str(76561190000000000 + int(uuid4().hex[:8], 16))
            )
            player = PlayerID(player_id=player_id)
            record = VipListRecord(
                player=player,
                vip_list_id=source["id"],
                admin_name="Original admin",
                created_at=datetime.now(UTC) - timedelta(days=40),
                active=index == 0,
                expires_at=datetime.now(UTC) + timedelta(days=45)
                if index == 0
                else datetime.now(UTC) - timedelta(days=1),
                description=f"Player {index}",
                notes=f"Keep note {index}",
            )
            sess.add(record)
            sess.flush()
            record_ids.append(record.id)
            player_ids.append(player_id)
            internal_player_ids.append(player.id)
            if index == 0:
                sess.add(
                    PlayerFlag(
                        player=player, flag=f"manual-{tag}", managed_by_vip_list=False
                    )
                )
        reconcile_vip_list_flags(sess)
    api = object.__new__(RconAPI)
    try:
        yield (
            api,
            source,
            target,
            record_ids,
            player_ids,
            internal_player_ids,
            tag,
            notifications,
        )
    finally:
        delete_vip_list(source["id"])
        delete_vip_list(target["id"])
        with enter_session() as sess:
            sess.execute(
                delete(PlayerFlag).where(
                    PlayerFlag.player_id_id.in_(internal_player_ids)
                )
            )
            sess.execute(delete(PlayerID).where(PlayerID.id.in_(internal_player_ids)))
            sess.execute(
                delete(VipManagedPlayer).where(
                    VipManagedPlayer.player_id.in_(player_ids)
                )
            )


@pytest.mark.parametrize("duration", [None, 0, 86400])
def test_move_replaces_records_and_applies_destination_duration(move_setup, duration):
    api, source, target, record_ids, player_ids, internal_ids, tag, notifications = (
        move_setup
    )
    edit_vip_list(target["id"], default_expiration_seconds=duration)
    before = datetime.now(UTC)
    result = api.move_vip_list_records(
        record_ids, target["id"], duration, admin_name="Moving moderator"
    )
    after = datetime.now(UTC)
    assert result["moved"] == 2
    with enter_session() as sess:
        assert all(
            sess.get(VipListRecord, record_id) is None for record_id in record_ids
        )
        records = sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == target["id"])
        ).all()
        assert len(records) == 2
        assert {r.player.player_id for r in records} == set(player_ids)
        for record in records:
            assert record.id not in record_ids
            assert record.active
            assert before <= record.created_at <= after
            assert record.admin_name == "Moving moderator"
            assert record.notes.startswith("Keep note")
            assert record.description.startswith("Player")
            assert record.expires_at == (
                record.created_at + timedelta(seconds=duration) if duration else None
            )
        flags = {
            flag.flag
            for flag in sess.scalars(
                select(PlayerFlag).where(PlayerFlag.player_id_id == internal_ids[0])
            )
        }
        assert flags == {f"manual-{tag}", f"target-{tag}"}
    assert notifications == [(1 << 30) | (1 << 31)]
    for player_id in player_ids:
        assert (
            player_id in build_database_vip_sync_plan({player_id: "VIP"}, 31).to_remove
        )
        assert player_id in {
            r.player_id for r in build_database_vip_sync_plan({}, 32).to_add
        }
    assert {r["source_record_id"] for r in result["records"]} == set(record_ids)
    assert all(r["source_vip_list_id"] == source["id"] for r in result["records"])


def test_single_move_preserves_unselected_membership(move_setup):
    api, source, target, record_ids, _players, _internal, _tag, _notifications = (
        move_setup
    )
    result = api.move_vip_list_record(record_ids[0], target["id"], 604800)
    assert result["moved"] == 1
    with enter_session() as sess:
        assert sess.get(VipListRecord, record_ids[0]) is None
        assert sess.get(VipListRecord, record_ids[1]).vip_list_id == source["id"]


@pytest.mark.parametrize(
    "conflict",
    [
        "existing",
        "pending",
        "duration",
        "missing",
        "same_list",
        "partner_source",
        "partner_target",
    ],
)
def test_invalid_batch_leaves_every_source_record_untouched(move_setup, conflict):
    api, source, target, record_ids, _players, internal_ids, _tag, notifications = (
        move_setup
    )
    selected = list(record_ids)
    destination = target["id"]
    duration = 604800
    with enter_session() as sess:
        if conflict == "existing":
            sess.add(
                VipListRecord(
                    player_id_id=internal_ids[1],
                    vip_list_id=target["id"],
                    admin_name="Destination owner",
                    active=False,
                    notes="Do not overwrite",
                )
            )
        elif conflict == "pending":
            steam_id = "76561199988877760"
            sess.get(PlayerID, internal_ids[1]).steam_id = steam_id
            sess.add(
                VipListPendingRecord(
                    vip_list_id=target["id"],
                    steam_id=steam_id,
                    admin_name="Pending admin",
                )
            )
        elif conflict == "duration":
            duration = 60
        elif conflict == "missing":
            selected.append(999999999)
        elif conflict == "same_list":
            destination = source["id"]
            duration = None
        else:
            listing = sess.get(
                VipList, source["id"] if conflict == "partner_source" else target["id"]
            )
            listing.partner_import = VipListImport(
                source_url="https://partner.example/api/get_shared_vip_list",
                encrypted_token="unused",
                approve_new=True,
            )
    with pytest.raises(HLLCommandFailedError):
        api.move_vip_list_records(selected, destination, duration)
    with enter_session() as sess:
        for record_id in record_ids:
            record = sess.get(VipListRecord, record_id)
            assert record.vip_list_id == source["id"]
            assert record.admin_name == "Original admin"
            assert record.notes.startswith("Keep note")
            assert (record.expires_at > datetime.now(UTC)) == (
                record_id == record_ids[0]
            )
    assert notifications == []


def test_failure_after_database_flush_rolls_back_both_sides(move_setup, monkeypatch):
    api, source, target, record_ids, _players, _internal, _tag, notifications = (
        move_setup
    )

    def fail_after_flush(*args):
        raise RuntimeError("Interrupted move")

    monkeypatch.setattr("rcon.vip_move.reconcile_vip_list_flags", fail_after_flush)
    with pytest.raises(RuntimeError, match="Interrupted move"):
        api.move_vip_list_records(record_ids, target["id"], 604800)
    with enter_session() as sess:
        assert all(
            sess.get(VipListRecord, record_id).vip_list_id == source["id"]
            for record_id in record_ids
        )
        assert not sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == target["id"])
        ).all()
    assert notifications == []


def test_batch_rejects_two_memberships_for_the_same_player(move_setup):
    api, source, target, record_ids, _players, internal_ids, _tag, notifications = (
        move_setup
    )
    other = create_vip_list("Other source " + uuid4().hex, servers=[31])
    try:
        with enter_session() as sess:
            duplicate = VipListRecord(
                player_id_id=internal_ids[0],
                vip_list_id=other["id"],
                admin_name="Other source",
            )
            sess.add(duplicate)
            sess.flush()
            duplicate_id = duplicate.id
        with pytest.raises(HLLCommandFailedError, match="one source record per player"):
            api.move_vip_list_records(
                [record_ids[0], duplicate_id], target["id"], 604800
            )
        with enter_session() as sess:
            assert sess.get(VipListRecord, record_ids[0]).vip_list_id == source["id"]
            assert sess.get(VipListRecord, duplicate_id).vip_list_id == other["id"]
        assert notifications == []
    finally:
        delete_vip_list(other["id"])


@pytest.mark.parametrize("bad_id", [True, 1.5])
def test_malformed_ids_cannot_move_an_unintended_record(move_setup, bad_id):
    api, source, target, record_ids, _players, _internal, _tag, notifications = (
        move_setup
    )
    with pytest.raises(HLLCommandFailedError, match="positive integers"):
        api.move_vip_list_records([record_ids[0], bad_id], target["id"], 604800)
    with enter_session() as sess:
        assert sess.get(VipListRecord, record_ids[0]).vip_list_id == source["id"]
    assert notifications == []
