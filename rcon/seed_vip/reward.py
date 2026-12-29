"""Grant additive Seed VIP rewards against current, server-scoped database state."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from rcon.commands import HLLCommandFailedError
from rcon.models import PlayerID, VipList, VipListRecord, get_session_maker
from rcon.types import GameEnum
from rcon.vip import (
    _ensure_editable,
    _get_or_create_import_player,
    _normalize_server_number,
    _notify_vip_sync,
    _resolve_vip_identity,
    get_vip_lists_for_server,
    reconcile_vip_list_flags,
)


def extend_seed_vip_reward(
    *,
    player_id: str,
    vip_list_id: int,
    server_number: int | str,
    game: GameEnum,
    duration: timedelta,
    description: str,
    from_time: datetime | None = None,
    dry_run: bool = False,
    native_indefinite_vip: bool = False,
) -> datetime | None:
    """Return the granted expiration, or None when an indefinite VIP is skipped.

    The destination is the only membership written. Active finite grants from
    every applicable list, including the destination, contribute to the base.
    """
    server_number = _normalize_server_number(server_number)
    now = from_time or datetime.now(UTC)
    with get_session_maker().begin() as sess:
        target = sess.scalar(
            select(VipList).where(VipList.id == vip_list_id).with_for_update()
        )
        if target is None:
            raise HLLCommandFailedError("Seed VIP reward list no longer exists")
        _ensure_editable(target)
        applicable_ids = {
            listing.id for listing in get_vip_lists_for_server(sess, server_number)
        }
        if target.id not in applicable_ids:
            raise HLLCommandFailedError(
                "Seed VIP reward list does not apply to this server"
            )
        # Serialize even the first grant for a previously unseen concrete ID.
        sess.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:player_id, 764841))"),
            {"player_id": player_id},
        )
        identity = _resolve_vip_identity(sess, player_id, target_game=game)
        if identity["resolution_status"] != "resolved":
            raise HLLCommandFailedError(
                "Seed VIP player identity cannot be resolved safely"
            )
        player = identity["player"]
        if player is not None:
            # Different concrete-input aliases must also serialize on the same
            # resolved player. Read memberships only after obtaining this lock.
            sess.scalar(
                select(PlayerID).where(PlayerID.id == player.id).with_for_update()
            )
            memberships = list(
                sess.scalars(
                    select(VipListRecord).where(
                        VipListRecord.player_id_id == player.id,
                        VipListRecord.vip_list_id.in_(applicable_ids),
                    )
                )
            )
        else:
            memberships = []
        active = [
            record
            for record in memberships
            if record.active and (record.expires_at is None or record.expires_at > now)
        ]
        if any(record.expires_at is None for record in active):
            return None
        # Unknown native VIPs have no recorded expiry. Preserve their access
        # rather than adopting them into an expiring Seed VIP membership.
        if native_indefinite_vip and not memberships:
            return None
        expires_at = max([now, *(record.expires_at for record in active)]) + duration
        if dry_run:
            return expires_at
        if player is None:
            player = _get_or_create_import_player(sess, identity["resolved_player_id"])
        record = next(
            (item for item in memberships if item.vip_list_id == target.id), None
        )
        if record is None:
            record = VipListRecord(player=player, vip_list=target)
            sess.add(record)
        record.active = True
        record.expires_at = expires_at
        record.admin_name = "Seed VIP Reward"
        record.notes = "Granted by Seed VIP Reward"
        if not player.names:
            record.description = description
        reconcile_vip_list_flags(sess, {player.id})
        server_mask = target.servers
    _notify_vip_sync(server_mask)
    return expires_at
