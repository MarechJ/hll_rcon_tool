"""Replace owned VIP memberships using the destination list's initial policy."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from rcon.commands import HLLCommandFailedError
from rcon.models import (
    PlayerID,
    VipList,
    VipListPendingRecord,
    VipListRecord,
    get_session_maker,
)
from rcon.vip import (
    _ensure_editable,
    _merge_vip_server_masks,
    _normalize_vip_record_ids,
    _notify_vip_sync,
    reconcile_vip_list_flags,
)


def move_vip_list_records(
    record_ids: Sequence[int],
    vip_list_id: int,
    expected_expiration_seconds: int | None,
    admin_name: str = "CRCON",
) -> dict:
    """Atomically delete source memberships and grant fresh destination VIPs.

    Identity, description and notes survive. Record IDs, creation time, active
    state, expiration and administrator reflect a new grant in the target list.
    Existing destination memberships (including pending ones) are never replaced.
    """
    try:
        if not isinstance(record_ids, (list, tuple)):
            raise TypeError("Record IDs must be an array")
        if any(
            isinstance(record_id, bool) or not isinstance(record_id, (int, str))
            for record_id in record_ids
        ):
            raise TypeError("Record IDs must be positive integers")
        if isinstance(vip_list_id, bool) or not isinstance(vip_list_id, (int, str)):
            raise TypeError("Destination list ID must be an integer")
        normalized_ids = _normalize_vip_record_ids(record_ids)
        vip_list_id = int(vip_list_id)
    except (TypeError, ValueError) as exc:
        raise HLLCommandFailedError(str(exc)) from exc
    with get_session_maker().begin() as sess:
        source_lists = dict(
            sess.execute(
                select(VipListRecord.id, VipListRecord.vip_list_id).where(
                    VipListRecord.id.in_(normalized_ids)
                )
            ).all()
        )
        list_ids = sorted({vip_list_id, *source_lists.values()})
        # Use the same list serialization point as imports and pending identity
        # resolution; lock lists in a fixed order for opposing bulk moves.
        locked_lists = {
            listing.id: listing
            for listing in sess.scalars(
                select(VipList)
                .where(VipList.id.in_(list_ids))
                .order_by(VipList.id)
                .with_for_update()
            )
        }
        target = locked_lists.get(vip_list_id)
        if target is None:
            raise HLLCommandFailedError("Destination VIP list not found")
        _ensure_editable(target)
        if target.default_expiration_seconds != expected_expiration_seconds:
            raise HLLCommandFailedError(
                "Destination duration changed. Review the move again."
            )
        records_by_id = {
            record.id: record
            for record in sess.scalars(
                select(VipListRecord)
                .where(VipListRecord.id.in_(normalized_ids))
                .options(
                    selectinload(VipListRecord.player).selectinload(PlayerID.names)
                )
                .order_by(VipListRecord.id)
                .with_for_update()
            )
        }
        if set(records_by_id) != set(normalized_ids):
            raise HLLCommandFailedError(
                "Some VIP records no longer exist. Refresh the list."
            )
        records = [records_by_id[record_id] for record_id in normalized_ids]
        for record in records:
            if record.vip_list_id != source_lists.get(record.id):
                raise HLLCommandFailedError(
                    "Source membership changed. Refresh the list."
                )
            _ensure_editable(record.vip_list)
            if record.vip_list_id == vip_list_id:
                raise HLLCommandFailedError("Choose a different destination VIP list")
        player_ids = {record.player_id_id for record in records}
        if len(player_ids) != len(records):
            raise HLLCommandFailedError("Select only one source record per player")
        existing = sess.scalar(
            select(VipListRecord.id)
            .where(
                VipListRecord.vip_list_id == vip_list_id,
                VipListRecord.player_id_id.in_(player_ids),
            )
            .limit(1)
        )
        steam_ids = {
            record.player.steam_id or record.player.player_id for record in records
        }
        pending = sess.scalar(
            select(VipListPendingRecord.id)
            .where(
                VipListPendingRecord.vip_list_id == vip_list_id,
                VipListPendingRecord.steam_id.in_(steam_ids),
            )
            .limit(1)
        )
        if existing is not None or pending is not None:
            raise HLLCommandFailedError(
                "A selected player already has a record in the destination list. "
                "No records were moved."
            )
        now = datetime.now(UTC)
        expires_at = (
            now + timedelta(seconds=target.default_expiration_seconds)
            if target.default_expiration_seconds
            else None
        )
        server_mask = _merge_vip_server_masks(
            target.servers, *(record.vip_list.servers for record in records)
        )
        moved = []
        new_records = []
        for record in records:
            moved.append(
                {
                    "source_record_id": record.id,
                    "source_vip_list_id": record.vip_list_id,
                    "source_vip_list_name": record.vip_list.name,
                    "source_created_at": record.created_at,
                    "source_expires_at": record.expires_at,
                    "source_active": record.active,
                }
            )
            new_record = VipListRecord(
                player=record.player,
                vip_list=target,
                created_at=now,
                active=True,
                expires_at=expires_at,
                description=record.description,
                notes=record.notes,
                admin_name=admin_name.strip() or "CRCON",
            )
            sess.delete(record)
            sess.add(new_record)
            new_records.append(new_record)
        sess.flush()
        reconcile_vip_list_flags(sess, player_ids)
        result = {
            "moved": len(records),
            "vip_list_id": target.id,
            "vip_list_name": target.name,
            "records": [
                {**source, **record.to_dict()}
                for source, record in zip(moved, new_records, strict=True)
            ],
        }
    _notify_vip_sync(server_mask)
    return result
