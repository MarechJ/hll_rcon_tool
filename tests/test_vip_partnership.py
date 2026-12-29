"""Partner imports must never override a locally owned VIP entry."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete

from rcon.commands import HLLCommandFailedError
from rcon.models import PlayerName, VipList, VipListRecord, VipListShare, enter_session
from rcon.vip import (
    add_record_to_vip_list,
    create_vip_list,
    delete_vip_list,
    delete_vip_list_record,
    get_effective_vip_records,
    get_player_vip_list_record,
)
from rcon.vip_import import (
    _cipher,
    _parse_feed,
    _validate_url,
    create_import,
    get_imports,
    set_import_record_policy,
    sync_import,
    update_import_settings,
)
from rcon.vip_sharing import (
    _shared_player_name,
    create_share,
    get_partner_feed,
    revoke_share,
    rotate_share,
)


@pytest.mark.parametrize(
    ("names", "fallback", "expected"),
    [
        ([], "Manual name", "Manual name"),
        ([" ", "Known alias"], None, "Known alias"),
        (["x" * 300], None, "x" * 255),
    ],
)
def test_shared_display_names_remain_compatible_with_feed_limits(
    names, fallback, expected
):
    record = SimpleNamespace(
        player=SimpleNamespace(names=[SimpleNamespace(name=name) for name in names]),
        description=fallback,
    )
    name = _shared_player_name(record)
    assert name == expected
    parsed = _parse_feed(
        {
            "failed": False,
            "result": {
                "schema_version": 1,
                "records": [
                    {
                        "player_id": "76561199988877765",
                        "description": name,
                        "expires_at": None,
                    }
                ],
            },
        }
    )
    assert parsed[0]["description"] == expected


@pytest.mark.parametrize("secret", ["rcon", "long-existing-secret-for-imports"])
def test_import_encryption_supports_existing_secret_lengths(monkeypatch, secret):
    monkeypatch.setenv("RCONWEB_API_SECRET", secret)
    encrypted = _cipher().encrypt(b"partner-share-key")
    assert b"partner-share-key" not in encrypted
    assert _cipher().decrypt(encrypted) == b"partner-share-key"


@pytest.mark.parametrize("secret", [None, ""])
def test_import_encryption_requires_configured_secret(monkeypatch, secret):
    if secret is None:
        monkeypatch.delenv("RCONWEB_API_SECRET", raising=False)
    else:
        monkeypatch.setenv("RCONWEB_API_SECRET", secret)
    with pytest.raises(ValueError, match="Set RCONWEB_API_SECRET"):
        _cipher()


def test_partner_feed_rejects_partial_or_duplicate_data():
    valid = {
        "failed": False,
        "result": {
            "schema_version": 1,
            "records": [
                {
                    "player_id": "76561199988877765",
                    "description": None,
                    "expires_at": None,
                }
            ],
        },
    }
    assert len(_parse_feed(valid)) == 1
    with pytest.raises(ValueError, match="duplicate"):
        _parse_feed(
            {
                "failed": False,
                "result": {
                    "schema_version": 1,
                    "records": valid["result"]["records"] * 2,
                },
            }
        )


def test_partner_source_must_resolve_publicly(monkeypatch):
    monkeypatch.setattr(
        "rcon.vip_import.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("127.0.0.1", 443))],
    )
    with pytest.raises(ValueError, match="public"):
        _validate_url("https://partner.example/api/get_shared_vip_list")


def test_partner_expiration_requires_timezone():
    with pytest.raises(ValueError, match="timezone"):
        _parse_feed(
            {
                "failed": False,
                "result": {
                    "schema_version": 1,
                    "records": [
                        {
                            "player_id": "76561199988877765",
                            "expires_at": "2030-01-01T00:00:00",
                        }
                    ],
                },
            }
        )


def test_share_is_scoped_and_revocable(monkeypatch):
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    first = create_vip_list(f"Share A {uuid4().hex}")
    second = create_vip_list(f"Share B {uuid4().hex}")
    try:
        add_record_to_vip_list("76561199988877765", first["id"], notes="internal note")
        add_record_to_vip_list("76561199988877766", second["id"])
        one = create_share(first["id"], "Partner one")
        two = create_share(first["id"], "Partner two")
        feed = get_partner_feed(one["token"])
        assert [row["player_id"] for row in feed["records"]] == ["76561199988877765"]
        assert "notes" not in feed["records"][0]
        with enter_session() as sess:
            assert sess.get(VipListShare, one["id"]).last_used_at is not None
            assert sess.get(VipListShare, two["id"]).last_used_at is None
        revoke_share(one["id"])
        assert get_partner_feed(one["token"]) is None
        assert get_partner_feed(two["token"]) is not None
        replacement = rotate_share(two["id"], "test-admin")
        assert get_partner_feed(two["token"]) is None
        assert get_partner_feed(replacement["token"]) is not None
        with enter_session() as sess:
            assert sess.get(VipListShare, two["id"]).revoked_by == "test-admin"
    finally:
        delete_vip_list(first["id"])
        delete_vip_list(second["id"])


@pytest.mark.parametrize(
    "secret", ["rcon", "test-secret-for-vip-import-encryption-123456"]
)
def test_partner_approval_exclusion_and_own_list_survive_removal(monkeypatch, secret):
    monkeypatch.setenv("RCONWEB_API_SECRET", secret)
    monkeypatch.setattr("rcon.vip_import._validate_url", lambda url: url)
    monkeypatch.setattr("rcon.vip_import._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._send_webhook", lambda *_: None)
    player_id = "76561199988877764"
    feed = [{"player_id": player_id, "description": "Partner", "expires_at": None}]
    monkeypatch.setattr("rcon.vip_import._fetch", lambda *_: feed)
    own = create_vip_list(f"Own {uuid4().hex}")
    imported = create_import(
        f"Partner {uuid4().hex}",
        "https://partner.example/api/get_shared_vip_list",
        "vls_test",
    )
    try:
        own_record = add_record_to_vip_list(player_id, own["id"])
        assert sync_import(imported["id"])["pending"] == 1
        with pytest.raises(HLLCommandFailedError, match="read-only"):
            add_record_to_vip_list("76561199988877760", imported["id"])
        with enter_session() as sess:
            partner = get_player_vip_list_record(sess, player_id, imported["id"])
            partner_id = partner.id
            assert partner.active is False
            assert get_effective_vip_records(sess, 1)[player_id].id == own_record["id"]

        assert set_import_record_policy(partner_id, approved=True)["active"] is True
        assert set_import_record_policy(partner_id, excluded=True)["active"] is False
        with pytest.raises(HLLCommandFailedError, match="partner-removed"):
            delete_vip_list_record(partner_id)
        assert sync_import(imported["id"])["changed"] == 0
        feed.clear()
        assert sync_import(imported["id"])["deactivated"] == 1
        with enter_session() as sess:
            partner = get_player_vip_list_record(sess, player_id, imported["id"])
            assert partner.active is False and partner.partner_excluded is True
            assert get_effective_vip_records(sess, 1)[player_id].id == own_record["id"]
    finally:
        delete_vip_list(imported["id"])
        delete_vip_list(own["id"])


def test_failed_partner_fetch_suspends_and_recovery_restores_records(monkeypatch):
    monkeypatch.setenv(
        "RCONWEB_API_SECRET", "test-secret-for-vip-import-encryption-123456"
    )
    monkeypatch.setattr("rcon.vip_import._validate_url", lambda url: url)
    monkeypatch.setattr("rcon.vip_import._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._send_webhook", lambda *_: None)
    feed = [{"player_id": "76561199988877763", "description": None, "expires_at": None}]
    monkeypatch.setattr("rcon.vip_import._fetch", lambda *_: feed)
    imported = create_import(
        f"Failure {uuid4().hex}",
        "https://partner.example/api/get_shared_vip_list",
        "vls_test",
        approve_new=False,
    )
    try:
        sync_import(imported["id"])

        def fail(*_):
            raise ValueError("Invalid feed")

        monkeypatch.setattr("rcon.vip_import._fetch", fail)
        with pytest.raises(ValueError, match="imported VIPs deactivated"):
            sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(
                sess, feed[0]["player_id"], imported["id"]
            )
            assert not record.active and record.partner_present
            assert record.vip_list.partner_import.suspended_at is not None
        monkeypatch.setattr("rcon.vip_import._fetch", lambda *_: feed)
        assert sync_import(imported["id"])["changed"] == 1
        with enter_session() as sess:
            record = get_player_vip_list_record(
                sess, feed[0]["player_id"], imported["id"]
            )
            assert record.active and record.vip_list.partner_import.suspended_at is None
        update_import_settings(
            imported["id"],
            name="Renamed partner list",
            approve_new=False,
            retention_days=None,
            token="vls_replacement",
            flags=["test-flag"],
            max_duration_seconds=86400,
            servers=[2],
            webhook_url="https://discord.com/api/webhooks/123/test-secret",
        )
        with enter_session() as sess:
            updated = sess.get(VipList, imported["id"])
            assert updated.name == "Renamed partner list"
            assert updated.flags == ["test-flag"]
            assert updated.get_server_numbers() == {2}
            assert feed[0]["player_id"] not in get_effective_vip_records(sess, 1)
            assert feed[0]["player_id"] in get_effective_vip_records(sess, 2)
        assert (
            next(
                item for item in get_imports() if item["vip_list_id"] == imported["id"]
            )["webhook_url"]
            == "https://discord.com/api/webhooks/123/test-secret"
        )
        partner_expiry = datetime.now(UTC) + timedelta(hours=2)
        feed[0]["expires_at"] = partner_expiry
        update_import_settings(
            imported["id"],
            approve_new=False,
            retention_days=7,
            max_duration_seconds=0,
        )
        sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(
                sess, feed[0]["player_id"], imported["id"]
            )
            assert record.expires_at is None and record.active
            assert record.vip_list.expired_retention_days is None
            # Existing databases may still contain an old cleanup policy.
            record.vip_list.expired_retention_days = 0
            record.partner_deactivated_at = datetime.now(UTC)
            sess.commit()
        from rcon.vip import cleanup_expired_vip_records

        cleanup_expired_vip_records(now=datetime.now(UTC) + timedelta(days=1))
        with enter_session() as sess:
            assert (
                get_player_vip_list_record(sess, feed[0]["player_id"], imported["id"])
                is not None
            )
        update_import_settings(
            imported["id"],
            approve_new=False,
            retention_days=None,
            max_duration_seconds=None,
        )
        sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(
                sess, feed[0]["player_id"], imported["id"]
            )
            assert record.expires_at == partner_expiry
    finally:
        delete_vip_list(imported["id"])


@pytest.fixture
def isolated_partner_import(monkeypatch):
    monkeypatch.setenv(
        "RCONWEB_API_SECRET", "test-secret-for-vip-import-encryption-123456"
    )
    monkeypatch.setattr("rcon.vip_import._validate_url", lambda url: url)
    monkeypatch.setattr("rcon.vip_import._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._send_webhook", lambda *_: None)
    feed = [
        {
            "player_id": str(76561190000000000 + int(uuid4().hex[:8], 16)),
            "description": None,
            "expires_at": None,
        }
        for _ in range(2)
    ]
    monkeypatch.setattr("rcon.vip_import._fetch", lambda *_: feed)
    listing = create_import(
        f"Atomic partner {uuid4().hex}",
        "https://partner.example/api/get_shared_vip_list",
        "vls_test",
        approve_new=False,
        servers=[31],
        retention_days=0,
    )
    try:
        yield listing, feed
    finally:
        delete_vip_list(listing["id"])


def test_partner_import_keeps_advisory_lock_for_new_players(
    isolated_partner_import, monkeypatch
):
    from sqlalchemy import text

    import rcon.vip_import as module

    listing, feed = isolated_partner_import
    original = module._get_or_create_import_player
    checked = []

    def create_and_check_lock(sess, player_id):
        player = original(sess, player_id)
        # A different connection must be unable to enter this same import,
        # even after the first new PlayerID has been flushed.
        with enter_session() as other:
            assert not other.scalar(
                text("SELECT pg_try_advisory_xact_lock(764839, :list_id)"),
                {"list_id": listing["id"]},
            )
        checked.append(player_id)
        return player

    monkeypatch.setattr(module, "_get_or_create_import_player", create_and_check_lock)
    assert sync_import(listing["id"])["new"] == 2
    assert checked == [row["player_id"] for row in feed]


def test_partner_import_rolls_back_whole_feed(isolated_partner_import, monkeypatch):
    from sqlalchemy import select

    import rcon.vip_import as module
    from rcon.models import PlayerID

    listing, feed = isolated_partner_import
    original = module._get_or_create_import_player

    def fail_second_player(sess, player_id):
        if player_id == feed[1]["player_id"]:
            raise RuntimeError("Interrupted import")
        return original(sess, player_id)

    monkeypatch.setattr(module, "_get_or_create_import_player", fail_second_player)
    with pytest.raises(RuntimeError, match="Interrupted import"):
        sync_import(listing["id"])
    with enter_session() as sess:
        assert (
            get_player_vip_list_record(sess, feed[0]["player_id"], listing["id"])
            is None
        )
        assert (
            sess.scalar(
                select(PlayerID).where(PlayerID.player_id == feed[0]["player_id"])
            )
            is None
        )


def test_present_partner_expiry_keeps_first_import_and_approval(
    isolated_partner_import,
):
    from rcon.vip import cleanup_expired_vip_records

    listing, feed = isolated_partner_import
    sync_import(listing["id"])
    first_import = datetime.now(UTC) - timedelta(days=2)
    update_import_settings(
        listing["id"], approve_new=False, retention_days=0, max_duration_seconds=86400
    )
    with enter_session() as sess:
        record = get_player_vip_list_record(sess, feed[0]["player_id"], listing["id"])
        record.created_at = first_import
        record_id = record.id
    sync_import(listing["id"])
    cleanup_expired_vip_records()
    sync_import(listing["id"])
    with enter_session() as sess:
        record = get_player_vip_list_record(sess, feed[0]["player_id"], listing["id"])
        assert record.id == record_id
        assert record.created_at == first_import
        assert record.partner_approved and not record.active
        assert record.expires_at == first_import + timedelta(days=1)
    # Once removed from the source, ordinary retention cleanup is allowed.
    feed.pop(0)
    sync_import(listing["id"])
    cleanup_expired_vip_records()
    with enter_session() as sess:
        assert sess.get(VipListRecord, record_id) is None


def test_partner_feed_names_display_without_creating_local_aliases(monkeypatch):
    monkeypatch.setenv("RCONWEB_API_SECRET", "rcon")
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._notify_vip_sync", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._send_webhook", lambda *_: None)
    monkeypatch.setattr("rcon.vip_import._validate_url", lambda url: url)
    source = create_vip_list(f"Named source {uuid4().hex}")
    imported = None
    pid = str(76561190000000000 + int(uuid4().hex[:8], 16))
    try:
        source_record = add_record_to_vip_list(pid, source["id"], notes="Private note")
        with enter_session() as sess:
            player = sess.get(VipListRecord, source_record["id"]).player
            player.names.append(PlayerName(name="Partner player"))
        share = create_share(source["id"], "Names test")
        feed = get_partner_feed(share["token"])
        assert feed["records"][0]["description"] == "Partner player"
        assert set(feed["records"][0]) == {"player_id", "description", "expires_at"}
        # Simulate a receiving CRCON which has not seen this player locally.
        with enter_session() as sess:
            record = sess.get(VipListRecord, source_record["id"])
            sess.execute(
                delete(PlayerName).where(PlayerName.player_id_id == record.player_id_id)
            )
        monkeypatch.setattr(
            "rcon.vip_import._fetch",
            lambda *_: _parse_feed({"failed": False, "result": feed}),
        )
        imported = create_import(
            "Named partner",
            "https://partner.example/api/get_shared_vip_list",
            share["token"],
        )
        sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(sess, pid, imported["id"])
            assert record.to_dict()["description"] == "Partner player"
            assert record.to_dict()["player_name"] is None
            assert not record.player.names
            assert not record.active and not record.partner_approved
        # Later syncs update the display name while preserving approval.
        feed["records"][0]["description"] = "Renamed partner player"
        sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(sess, pid, imported["id"])
            assert record.description == "Renamed partner player"
            assert not record.partner_approved
            record.player.names.append(PlayerName(name="Locally known player"))
        sync_import(imported["id"])
        with enter_session() as sess:
            record = get_player_vip_list_record(sess, pid, imported["id"])
            assert record.to_dict()["player_name"] == "Locally known player"
            assert record.to_dict()["description"] is None
            assert [alias.name for alias in record.player.names] == [
                "Locally known player"
            ]
    finally:
        if imported is not None:
            delete_vip_list(imported["id"])
        delete_vip_list(source["id"])
