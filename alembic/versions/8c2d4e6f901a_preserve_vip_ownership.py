"""Preserve VIP ownership and reconcile migrated default lists.

Revision ID: 8c2d4e6f901a
Revises: 7a6c5e4d3b21
"""

import sqlalchemy as sa

from alembic import op


revision = "8c2d4e6f901a"
down_revision = "7a6c5e4d3b21"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vip_managed_player",
        sa.Column("server_number", sa.Integer(), nullable=False),
        sa.Column("player_id", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("server_number", "player_id"),
    )
    # Ownership deliberately has no FK to a list or player: deleting either
    # must not erase the information needed to revoke gameserver access.
    op.execute("""
        CREATE FUNCTION vip_track_list_ownership(list_id integer, server_mask bigint)
        RETURNS void LANGUAGE sql AS $$
            INSERT INTO vip_managed_player (server_number, player_id)
            SELECT n, p.steam_id_64
            FROM vip_list_record r
            JOIN steam_id_64 p ON p.id = r.player_id_id
            CROSS JOIN generate_series(1, 32) AS n
            WHERE r.vip_list_id = list_id
              AND (server_mask IS NULL OR (server_mask & (1::bigint << (n - 1))) <> 0)
            ON CONFLICT DO NOTHING;
        $$;

        CREATE FUNCTION vip_track_record_ownership()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            record_player_id integer;
            record_list_id integer;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                record_player_id := OLD.player_id_id;
                record_list_id := OLD.vip_list_id;
            ELSE
                record_player_id := NEW.player_id_id;
                record_list_id := NEW.vip_list_id;
            END IF;
            INSERT INTO vip_managed_player (server_number, player_id)
            SELECT n, p.steam_id_64
            FROM vip_list l
            JOIN steam_id_64 p ON p.id = record_player_id
            CROSS JOIN generate_series(1, 32) AS n
            WHERE l.id = record_list_id
              AND (l.servers IS NULL OR (l.servers & (1::bigint << (n - 1))) <> 0)
            ON CONFLICT DO NOTHING;
            RETURN NULL;
        END;
        $$;

        CREATE TRIGGER vip_record_ownership
        AFTER INSERT OR UPDATE OF vip_list_id, player_id_id OR DELETE ON vip_list_record
        FOR EACH ROW EXECUTE FUNCTION vip_track_record_ownership();

        CREATE FUNCTION vip_track_list_scope()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM vip_track_list_ownership(OLD.id, OLD.servers);
            IF TG_OP = 'UPDATE' THEN
                PERFORM vip_track_list_ownership(OLD.id, NEW.servers);
                RETURN NEW;
            END IF;
            RETURN OLD;
        END;
        $$;

        CREATE TRIGGER vip_list_ownership
        BEFORE UPDATE OF servers OR DELETE ON vip_list
        FOR EACH ROW EXECUTE FUNCTION vip_track_list_scope();

        SELECT vip_track_list_ownership(id, servers) FROM vip_list;
    """)
    # Only repair untouched, empty, generated defaults. Keep their lists (and
    # IDs) available for explicit references such as Seed VIP configuration.
    op.execute("""
        UPDATE vip_list_default d
        SET vip_list_id = migrated.id
        FROM vip_list generated, vip_list migrated
        WHERE generated.id = d.vip_list_id
          AND generated.name = 'Default Server #' || d.server_number
          AND generated.servers = (1::bigint << (d.server_number - 1))
          AND generated.flags::text = '[]'
          AND generated.expired_retention_days IS NULL
          AND generated.default_expiration_seconds IS NULL
          AND migrated.name = 'Migrated Server #' || d.server_number
          AND migrated.servers = generated.servers
          AND NOT EXISTS (SELECT 1 FROM vip_list_record WHERE vip_list_id = generated.id)
          AND NOT EXISTS (SELECT 1 FROM vip_list_pending_record WHERE vip_list_id = generated.id)
          AND NOT EXISTS (SELECT 1 FROM vip_list_share WHERE vip_list_id = generated.id)
          AND NOT EXISTS (SELECT 1 FROM vip_list_import WHERE vip_list_id = generated.id)
          AND EXISTS (
              SELECT 1 FROM vip_list_record
              WHERE vip_list_id = migrated.id AND admin_name = 'CRCON migration'
          );
    """)


def downgrade():
    op.execute("DROP TRIGGER vip_list_ownership ON vip_list")
    op.execute("DROP TRIGGER vip_record_ownership ON vip_list_record")
    op.execute("DROP FUNCTION vip_track_list_scope()")
    op.execute("DROP FUNCTION vip_track_record_ownership()")
    op.execute("DROP FUNCTION vip_track_list_ownership(integer, bigint)")
    op.drop_table("vip_managed_player")
