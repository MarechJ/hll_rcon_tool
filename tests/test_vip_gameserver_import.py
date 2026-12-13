"""First-run defaults and adoption of native gameserver VIP identities."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from rcon.api_commands import RconAPI
from rcon.commands import HLLCommandFailedError
from rcon.models import (
    PlayerID,
    PlayerIdentityGame,
    VipList,
    VipListImport,
    VipListRecord,
    VipManagedPlayer,
    enter_session,
)
from rcon.types import GameEnum, ServerInfo, VipListSyncMethod
from rcon.vip import (
    clear_default_vip_list,
    create_vip_list,
    delete_vip_list,
    edit_vip_list,
    get_default_vip_list,
    initialize_default_vip_list,
    set_default_vip_list,
)


@pytest.fixture(params=[GameEnum.HLL_WW2, GameEnum.HLL_VIETNAM])
def native_import(request, monkeypatch):
    monkeypatch.setattr("rcon.vip_gameserver_import._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    game = request.param
    rows = [
        {
            "player_id": uuid4().hex
            if game == GameEnum.HLL_VIETNAM
            else str(76561190000000000 + int(uuid4().hex[:8], 16)),
            "name": f"Native VIP {index}",
            "vip_expiration": datetime.now(UTC) + timedelta(days=7)
            if index == 0
            else None,
        }
        for index in range(2)
    ]
    listing = create_vip_list(
        f"Native import {uuid4().hex}", servers=[31], default_expiration_seconds=60
    )
    api = object.__new__(RconAPI)
    api.server_info = ServerInfo(number=31, game=game)
    api.get_vip_ids = lambda: list(rows)
    try:
        yield api, listing, rows
    finally:
        delete_vip_list(listing["id"])
        with enter_session() as sess:
            for row in rows:
                sess.execute(
                    delete(VipManagedPlayer).where(
                        VipManagedPlayer.player_id == row["player_id"]
                    )
                )


def test_preview_is_read_only_and_import_preserves_native_metadata(native_import):
    api, listing, rows = native_import
    preview = api.preview_gameserver_vip_import(listing["id"])
    assert preview["created"] == 2 and preview["existing"] == 0
    with enter_session() as sess:
        assert not sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        ).all()
        assert not sess.scalars(
            select(PlayerID).where(
                PlayerID.player_id.in_([row["player_id"] for row in rows])
            )
        ).all()
    result = api.import_gameserver_vips(
        listing["id"],
        [row["player_id"] for row in preview["records"]],
        preview_token=preview["preview_token"],
        admin_name="Test admin",
    )
    assert result["created"] == 2 and result["skipped"] == 0
    with enter_session() as sess:
        records = sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        ).all()
        by_id = {record.player.player_id: record for record in records}
        for row in rows:
            record = by_id[row["player_id"]]
            assert record.active
            assert record.admin_name == "Test admin"
            assert record.description == row["name"]
            assert record.expires_at == row["vip_expiration"]
            assert record.notes == "Imported from gameserver #31"
            assert not sess.scalars(
                select(PlayerIdentityGame).where(
                    PlayerIdentityGame.player_id_id == record.player_id_id
                )
            ).all()


def test_selected_import_and_existing_inactive_record_are_preserved(native_import):
    api, listing, rows = native_import
    selected = [rows[0]["player_id"]]
    assert api.preview_gameserver_vip_import(listing["id"], selected)["created"] == 1
    assert (
        api.import_gameserver_vips(
            listing["id"],
            selected,
            preview_token=api.preview_gameserver_vip_import(listing["id"], selected)[
                "preview_token"
            ],
        )["created"]
        == 1
    )
    with enter_session() as sess:
        record = sess.scalar(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        )
        record.active = False
        record.notes = "Keep my notes"
        record.expires_at = expiration = datetime.now(UTC) - timedelta(days=1)
    result = api.import_gameserver_vips(
        listing["id"],
        selected,
        preview_token=api.preview_gameserver_vip_import(listing["id"], selected)[
            "preview_token"
        ],
    )
    assert result["existing"] == 1 and result["created"] == 0
    with enter_session() as sess:
        records = sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        ).all()
        assert len(records) == 1
        assert not records[0].active
        assert records[0].notes == "Keep my notes"
        assert records[0].expires_at == expiration


def test_import_rechecks_source_and_destination(native_import):
    api, listing, rows = native_import
    with pytest.raises(HLLCommandFailedError, match="no longer"):
        api.import_gameserver_vips(listing["id"], [uuid4().hex], preview_token="stale")
    with pytest.raises(HLLCommandFailedError, match="distinct"):
        api.import_gameserver_vips(listing["id"], [], preview_token="stale")
    with pytest.raises(HLLCommandFailedError, match="Select"):
        api.import_gameserver_vips(listing["id"], None, preview_token="stale")
    api.preview_gameserver_vip_import(listing["id"])
    edit_vip_list(listing["id"], servers=[32])
    with pytest.raises(HLLCommandFailedError, match="does not apply"):
        api.import_gameserver_vips(
            listing["id"], [rows[0]["player_id"]], preview_token="stale"
        )


def test_import_rejects_partner_destination(native_import):
    api, listing, _rows = native_import
    with enter_session() as sess:
        sess.get(VipList, listing["id"]).partner_import = VipListImport(
            source_url="https://partner.example/api/get_shared_vip_list",
            encrypted_token="unused",
            approve_new=True,
        )
    with pytest.raises(HLLCommandFailedError, match="read-only"):
        api.preview_gameserver_vip_import(listing["id"])


def test_native_import_is_atomic(native_import, monkeypatch):
    import rcon.vip_gameserver_import as module

    api, listing, rows = native_import
    original = module._get_or_create_import_player
    failed_id = sorted(row["player_id"] for row in rows)[1]

    def fail_second_player(sess, player_id):
        if player_id == failed_id:
            raise RuntimeError("Interrupted native import")
        return original(sess, player_id)

    monkeypatch.setattr(module, "_get_or_create_import_player", fail_second_player)
    with pytest.raises(RuntimeError, match="Interrupted"):
        api.import_gameserver_vips(
            listing["id"],
            [row["player_id"] for row in rows],
            preview_token=api.preview_gameserver_vip_import(listing["id"])[
                "preview_token"
            ],
        )
    with enter_session() as sess:
        assert not sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        ).all()
        assert not sess.scalars(
            select(PlayerID).where(
                PlayerID.player_id.in_([row["player_id"] for row in rows])
            )
        ).all()


def test_hllv_native_import_skips_steam_ids(native_import):
    api, listing, rows = native_import
    if api.server_info.game != GameEnum.HLL_VIETNAM:
        pytest.skip("HLLV-specific invalid native identity")
    rows.append(
        {
            "player_id": "76561199988877760",
            "name": "Wrong native ID",
            "vip_expiration": None,
        }
    )
    preview = api.preview_gameserver_vip_import(listing["id"])
    assert preview["created"] == 2 and preview["skipped"] == 1


def test_startup_default_is_scoped_idempotent_and_keeps_unknown_policy(
    isolated_default_vip_lists,
):
    with enter_session() as sess:
        listing = initialize_default_vip_list(sess, "1", new_server=True)
        listing_id = listing.id
        assert listing.get_server_numbers() == {1}
        assert initialize_default_vip_list(sess, 1, new_server=True).id == listing_id
    try:
        with enter_session() as sess:
            assert get_default_vip_list(sess, 1).id == listing_id
            assert get_default_vip_list(sess, 2) is None
            assert (
                get_default_vip_list(sess, 1).sync == VipListSyncMethod.IGNORE_UNKNOWN
            )
        clear_default_vip_list(1)
        with enter_session() as sess:
            assert initialize_default_vip_list(sess, 1) is None
    finally:
        delete_vip_list(listing_id)


def test_startup_preserves_custom_default(isolated_default_vip_lists):
    listing = create_vip_list(f"Custom default {uuid4().hex}", servers=[1])
    set_default_vip_list(1, listing["id"])
    try:
        with enter_session() as sess:
            assert (
                initialize_default_vip_list(sess, 1, new_server=True).id
                == listing["id"]
            )
    finally:
        delete_vip_list(listing["id"])


def test_stale_expiration_preview_rolls_back_import(native_import):
    api, listing, rows = native_import
    preview = api.preview_gameserver_vip_import(listing["id"])
    rows[0]["vip_expiration"] = None
    with pytest.raises(HLLCommandFailedError, match="Preview the import again"):
        api.import_gameserver_vips(
            listing["id"],
            [row["player_id"] for row in rows],
            preview_token=preview["preview_token"],
        )
    with enter_session() as sess:
        assert not sess.scalars(
            select(VipListRecord).where(VipListRecord.vip_list_id == listing["id"])
        ).all()


def test_actual_config_seeding_creates_default_for_new_server(monkeypatch):
    from rcon.models import UserConfig
    from rcon.user_config.seed_db import seed_default_config

    monkeypatch.setenv("SERVER_NUMBER", "29")
    with enter_session() as sess:
        assert get_default_vip_list(sess, 29) is None
    try:
        seed_default_config()
        with enter_session() as sess:
            listing = get_default_vip_list(sess, 29)
            assert listing is not None
            listing_id = listing.id
            assert listing.get_server_numbers() == {29}
        seed_default_config()
        with enter_session() as sess:
            assert get_default_vip_list(sess, 29).id == listing_id
    finally:
        with enter_session() as sess:
            listing = get_default_vip_list(sess, 29)
            if listing:
                sess.delete(listing)
            sess.execute(delete(UserConfig).where(UserConfig.server_number == 29))
