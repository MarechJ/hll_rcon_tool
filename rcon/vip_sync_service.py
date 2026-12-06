"""Read-only adapters for building VIP synchronization plans."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from rcon.models import VipListRecord, VipManagedPlayer, get_session_maker
from rcon.types import VipIdType, VipListSyncMethod
from rcon.vip import (
    _normalize_server_number,
    get_server_vip_sync_mode,
    get_vip_lists_for_server,
)
from rcon.vip_sync import VipSyncPlan, VipSyncRecord, build_vip_sync_plan


class VipSyncDatabaseUnavailableError(RuntimeError):
    """Raised when the VIP List database schema is unavailable."""


class VipRconReader(Protocol):
    def get_vip_ids(self) -> Sequence[VipIdType]: ...


def get_record_player_name(record: VipListRecord) -> str:
    """Return the most recently seen player name for a VIP record."""
    return next((alias.name for alias in record.player.names if alias.name.strip()), "")


def database_record_to_sync_record(record: VipListRecord) -> VipSyncRecord:
    """Convert a database VIP record into the pure planner representation."""
    return VipSyncRecord(
        player_id=record.player.player_id,
        player_name=get_record_player_name(record),
        description=record.description,
        active=record.active,
        created_at=record.created_at,
        expires_at=record.expires_at,
    )


def load_database_sync_state(
    sess: Session,
    server_number: int | str,
) -> tuple[list[VipSyncRecord], VipListSyncMethod]:
    """Load all VIP records and sync modes applicable to one server."""
    server_number = _normalize_server_number(server_number)
    vip_lists = get_vip_lists_for_server(
        sess,
        server_number=server_number,
    )

    records = [
        database_record_to_sync_record(record)
        for vip_list in vip_lists
        for record in vip_list.records
    ]
    # Ownership outlives the granting record. In IGNORE_UNKNOWN mode these
    # inactive entries revoke former list members without touching unmanaged VIPs.
    current_player_ids = {record.player_id for record in records}
    for player_id in sess.scalars(
        select(VipManagedPlayer.player_id).where(
            VipManagedPlayer.server_number == server_number
        )
    ):
        if player_id not in current_player_ids:
            records.append(
                VipSyncRecord(
                    player_id=player_id,
                    player_name="",
                    description=None,
                    active=False,
                    created_at=datetime.min.replace(tzinfo=UTC),
                    expires_at=None,
                )
            )
    return records, get_server_vip_sync_mode(sess, server_number)


def read_gameserver_vips(
    rcon: VipRconReader,
) -> dict[str, str]:
    """Read the current VIP IDs and comments from a gameserver."""
    return {vip["player_id"]: vip.get("name", "") or "" for vip in rcon.get_vip_ids()}


def build_database_vip_sync_plan(
    gameserver_vips: Mapping[str, str],
    server_number: int | str,
    timestamp: datetime | None = None,
) -> VipSyncPlan:
    """Build a synchronization plan from database state without RCON writes."""
    server_number = _normalize_server_number(server_number)
    timestamp = timestamp or datetime.now(tz=UTC)
    try:
        # enter_session suppresses programming errors for legacy callers. Here
        # errors must propagate so SQL bugs are not reported as missing tables.
        with get_session_maker().begin() as sess:
            records, sync_mode = load_database_sync_state(
                sess,
                server_number=server_number,
            )
    except ProgrammingError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(
            exc.orig, "pgcode", None
        )
        if sqlstate in {"42P01", "42703"}:  # undefined table or column
            raise VipSyncDatabaseUnavailableError(
                "VIP List tables or columns are unavailable; apply database migrations first."
            ) from exc
        raise

    return build_vip_sync_plan(
        gameserver_vips=gameserver_vips,
        records=records,
        sync_mode=sync_mode,
        timestamp=timestamp,
    )


def plan_gameserver_vip_sync(
    server_number: int,
    rcon: VipRconReader | None = None,
    timestamp: datetime | None = None,
) -> VipSyncPlan:
    """Read a gameserver and return its proposed VIP changes without applying."""
    if rcon is None:
        from rcon.api_commands import get_rcon_api

        rcon = get_rcon_api()

    gameserver_vips = read_gameserver_vips(rcon)

    return build_database_vip_sync_plan(
        gameserver_vips=gameserver_vips,
        server_number=server_number,
        timestamp=timestamp,
    )
