"""Validate VIP migrations and initialization without committing test data."""

import importlib.util
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from rcon import vip
from rcon.models import (
    PlayerID,
    VipList,
    VipListDefault,
    VipListRecord,
    get_engine,
)
from rcon.types import VipListSyncMethod


def load_migration(filename):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


@pytest.fixture
def legacy_vip_schema():
    """Run real migration SQL in a private, rolled-back PostgreSQL schema."""
    with get_engine().connect() as conn:
        transaction = conn.begin()
        try:
            schema = f"vip_migration_{uuid4().hex}"
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            conn.execute(
                text(
                    "CREATE TABLE steam_id_64 (id integer PRIMARY KEY, steam_id_64 varchar)"
                )
            )
            conn.execute(text("CREATE TABLE player_flags (id integer PRIMARY KEY)"))
            conn.execute(text("CREATE TABLE user_config (server_number integer)"))
            conn.execute(
                text("""
                CREATE TABLE player_vip (
                    id integer PRIMARY KEY,
                    server_number integer,
                    playersteamid_id integer REFERENCES steam_id_64(id),
                    expiration timestamptz NOT NULL
                )
            """)
            )
            with Operations.context(MigrationContext.configure(conn)):
                load_migration("4f3a2c1d9e80_vip_lists_final_schema.py").upgrade()
                yield conn
        finally:
            transaction.rollback()


@pytest.mark.parametrize(
    "scenario",
    ["legacy", "empty", "owned", "global", "unrelated", "imported", "custom_default"],
)
def test_legacy_migration_reuses_owned_lists_without_extra_defaults(
    legacy_vip_schema, scenario
):
    conn = legacy_vip_schema
    conn.execute(text("INSERT INTO user_config VALUES (6), (6)"))
    has_legacy = scenario in {"legacy", "custom_default"}
    if has_legacy:
        conn.execute(text("INSERT INTO steam_id_64 VALUES (1, '76561190000000001')"))
        conn.execute(
            text("""
            INSERT INTO player_vip VALUES
                (1, 6, 1, TIMESTAMPTZ '2030-06-30 12:00:00+00')
        """)
        )
    existing_id = None
    if scenario not in {"legacy", "empty"}:
        existing_id = conn.scalar(
            text("""
            INSERT INTO vip_list (name, sync, servers)
            VALUES ('Existing list', 'IGNORE_UNKNOWN', :servers)
            RETURNING id
        """),
            {
                "servers": None
                if scenario == "global"
                else 2
                if scenario == "unrelated"
                else 32
            },
        )
        if scenario == "imported":
            conn.execute(
                text("""
                INSERT INTO vip_list_import (vip_list_id, source_url, encrypted_token)
                VALUES (:id, 'https://partner.example/api/get_shared_vip_list', 'test')
            """),
                {"id": existing_id},
            )
        elif scenario == "custom_default":
            conn.execute(
                text("INSERT INTO vip_list_default VALUES (6, :id)"),
                {"id": existing_id},
            )

    load_migration("7a6c5e4d3b21_migrate_legacy_vips.py").upgrade()
    load_migration("8c2d4e6f901a_preserve_vip_ownership.py").upgrade()
    selected = conn.execute(
        text("""
        SELECT l.id, l.name FROM vip_list_default d
        JOIN vip_list l ON l.id = d.vip_list_id WHERE d.server_number = 6
    """)
    ).one()
    if scenario in {"owned", "global", "custom_default"}:
        assert selected.id == existing_id
    else:
        assert selected.name == (
            "Migrated Server #6" if has_legacy else "Default Server #6"
        )
    assert conn.scalar(text("SELECT count(*) FROM vip_list")) == (
        int(existing_id is not None)
        + int(has_legacy)
        + int(scenario in {"empty", "unrelated", "imported"})
    )
    if has_legacy:
        record = conn.execute(
            text("""
            SELECT l.name, r.active, r.expires_at FROM vip_list_record r
            JOIN vip_list l ON l.id = r.vip_list_id
        """)
        ).one()
        assert record.name == "Migrated Server #6"
        assert record.active
        assert record.expires_at == datetime(2030, 6, 30, 12, tzinfo=UTC)
    assert conn.scalar(text("SELECT to_regclass('player_vip')")) is None


@pytest.mark.parametrize("scope", [32, None])
def test_new_server_reuses_existing_owned_list(legacy_vip_schema, scope):
    with Session(bind=legacy_vip_schema) as sess:
        owned = VipList(name="Existing list", servers=scope, flags=[])
        sess.add(owned)
        sess.flush()
        assert vip.initialize_default_vip_list(sess, 6, new_server=True).id == owned.id
        assert vip.initialize_default_vip_list(sess, 6, new_server=True).id == owned.id
        assert sess.scalar(select(func.count()).select_from(VipList)) == 1
        sess.delete(sess.get(VipListDefault, 6))
        sess.flush()
        assert vip.initialize_default_vip_list(sess, 6) is None


def test_fresh_startup_default_is_scoped_and_idempotent(legacy_vip_schema):
    with Session(bind=legacy_vip_schema) as sess:
        listing = vip.initialize_default_vip_list(sess, "1", new_server=True)
        assert listing.get_server_numbers() == {1}
        assert listing.sync == VipListSyncMethod.IGNORE_UNKNOWN
        assert (
            vip.initialize_default_vip_list(sess, 1, new_server=True).id == listing.id
        )
        assert vip.get_default_vip_list(sess, 2) is None
        assert sess.scalar(select(func.count()).select_from(VipList)) == 1


def test_migration_preserves_player_aliases_and_vip_identity(legacy_vip_schema):
    from rcon.player_history import get_latest_player_names

    conn = legacy_vip_schema
    conn.execute(
        text("""
        CREATE TABLE player_names (
            id integer PRIMARY KEY,
            playersteamid_id integer REFERENCES steam_id_64(id),
            name varchar NOT NULL,
            last_seen timestamptz
        )
    """)
    )
    steam_id = "76561190000000001"
    network_id = "ba9b5b711f5edea9d548b0c429b231ff"
    conn.execute(
        text("""
        INSERT INTO steam_id_64 VALUES (1, :steam_id), (2, :network_id)
    """),
        {"steam_id": steam_id, "network_id": network_id},
    )
    conn.execute(
        text("""
        INSERT INTO player_names VALUES
            (1, 1, 'Old alias', '2026-01-01'),
            (2, 1, 'Current alias', '2026-06-01'),
            (3, 1, ' ', '2026-07-01'),
            (4, 2, 'Vietnam alias', '2026-06-01');
        INSERT INTO user_config VALUES (6);
        INSERT INTO player_vip VALUES (1, 6, 1, '2030-06-30');
    """),
    )
    load_migration("7a6c5e4d3b21_migrate_legacy_vips.py").upgrade()
    with Session(bind=conn) as sess:
        assert get_latest_player_names(sess, [steam_id, network_id, "unknown"]) == {
            steam_id: "Current alias",
            network_id: "Vietnam alias",
        }
        assert sess.scalar(text("SELECT player_id_id FROM vip_list_record")) == 1


@pytest.mark.parametrize("existing_default", ["untouched", "customized", "populated"])
def test_migration_reconciles_only_untouched_generated_default(
    monkeypatch, existing_default
):
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/8c2d4e6f901a_preserve_vip_ownership.py"
    )
    spec = importlib.util.spec_from_file_location("vip_ownership_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with get_engine().connect() as conn:
        transaction = conn.begin()
        try:
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
                sess = Session(bind=conn)
                sess.execute(
                    delete(VipListDefault).where(VipListDefault.server_number == 30)
                )
                generated = VipList(
                    name="Default Server #30",
                    servers=1 << 29,
                    flags=["custom"] if existing_default == "customized" else [],
                    sync=VipListSyncMethod.IGNORE_UNKNOWN,
                )
                migrated = VipList(
                    name="Migrated Server #30", servers=1 << 29, flags=[]
                )
                player_id = str(76561190000000000 + int(uuid4().hex[:8], 16))
                player = PlayerID(player_id=player_id)
                original = VipListRecord(
                    player=player,
                    vip_list=migrated,
                    admin_name="CRCON migration",
                    active=True,
                    expires_at=datetime.now(UTC) + timedelta(days=30),
                )
                sess.add_all([generated, migrated, original])
                sess.flush()
                sess.add(VipListDefault(server_number=30, vip_list=generated))
                if existing_default == "populated":
                    sess.add(
                        VipListRecord(
                            player=player, vip_list=generated, admin_name="Admin"
                        )
                    )
                sess.flush()
                migration.upgrade()
                sess.expire_all()
                selected = vip.get_default_vip_list(sess, 30)
                assert selected.id == (
                    migrated.id if existing_default == "untouched" else generated.id
                )
                if existing_default == "untouched":
                    monkeypatch.setattr(vip, "enter_session", lambda: nullcontext(sess))
                    # Legacy updates must update the original entitlement,
                    # then revocation must deactivate that same record.
                    expires_at = datetime.now(UTC) + timedelta(days=1)
                    updated = vip.upsert_default_vip_record(
                        player_id, 30, expires_at=expires_at
                    )
                    assert updated["id"] == original.id
                    assert original.expires_at == expires_at
                    assert vip.deactivate_default_vip_record(player_id, 30)
                    assert not original.active
                sess.close()
        finally:
            transaction.rollback()
