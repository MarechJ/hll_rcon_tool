"""Validate the follow-up migration without committing schema or test data."""

import importlib.util
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete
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
