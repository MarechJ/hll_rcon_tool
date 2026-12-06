"""Adopt VIP identities read directly from the connected gameserver."""

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select

from rcon.commands import HLLCommandFailedError
from rcon.models import (
    PlayerID,
    VipList,
    VipListPendingRecord,
    VipListRecord,
    get_session_maker,
)
from rcon.player_id_utils import is_network_player_id, is_supported_player_id
from rcon.types import GameEnum
from rcon.vip import (
    _ensure_editable,
    _get_or_create_import_player,
    _normalize_server_number,
    _notify_vip_sync,
    reconcile_vip_list_flags,
)


def import_gameserver_vips(
    *,
    vip_list_id: int,
    server_number: int | str,
    game: GameEnum,
    gameserver_vips: Sequence[dict],
    player_ids: list[str] | None = None,
    apply: bool = False,
    admin_name: str = "CRCON",
    preview_token: str | None = None,
) -> dict:
    """Preview or merge native VIPs, preserving existing destination records.

    gameserver_vips must come from RCON, never from a client-supplied payload.
    Native HLLV network IDs need no prior player connection or Steam mapping.
    Reading a VIP identity does not record a player game observation.
    """
    server_number = _normalize_server_number(server_number)
    if apply and player_ids is None:
        raise HLLCommandFailedError("Select the gameserver VIPs to import")
    if player_ids is not None and (
        not isinstance(player_ids, list)
        or not player_ids
        or any(not isinstance(player_id, str) for player_id in player_ids)
        or len(set(player_ids)) != len(player_ids)
    ):
        raise HLLCommandFailedError("Select one or more distinct gameserver VIPs")
    source = {row["player_id"]: row for row in gameserver_vips}
    if player_ids is not None and set(player_ids) - source.keys():
        raise HLLCommandFailedError(
            "Selected VIPs are no longer on the gameserver. Refresh the preview."
        )
    selected_ids = sorted(source if player_ids is None else player_ids)
    result = {
        "vip_list_id": vip_list_id,
        "server_number": server_number,
        "created": 0,
        "existing": 0,
        "skipped": 0,
        "records": [],
    }
    with get_session_maker().begin() as sess:
        stmt = select(VipList).where(VipList.id == vip_list_id)
        if apply:
            stmt = stmt.with_for_update()
        listing = sess.scalar(stmt)
        if listing is None:
            raise HLLCommandFailedError("VIP list not found")
        _ensure_editable(listing)
        if (
            listing.servers is not None
            and server_number not in listing.get_server_numbers()
        ):
            raise HLLCommandFailedError(
                "The destination list does not apply to this server"
            )
        existing_ids = set(
            sess.scalars(
                select(PlayerID.player_id)
                .join(VipListRecord, VipListRecord.player_id_id == PlayerID.id)
                .where(VipListRecord.vip_list_id == listing.id)
            )
        )
        pending_steam_ids = set(
            sess.scalars(
                select(VipListPendingRecord.steam_id).where(
                    VipListPendingRecord.vip_list_id == listing.id
                )
            )
        )
        mapped_players = {
            player.player_id: player
            for player in sess.scalars(
                select(PlayerID).where(PlayerID.player_id.in_(selected_ids))
            )
        }
        affected = set()
        for player_id in selected_ids:
            row = source[player_id]
            expiration = row.get("vip_expiration")
            if isinstance(expiration, str):
                expiration = datetime.fromisoformat(expiration)
            item = {
                "player_id": player_id,
                "name": row.get("name") or "",
                "expires_at": expiration,
                "action": "add",
                "reason": None,
            }
            player = mapped_players.get(player_id)
            if not is_supported_player_id(player_id) or (
                game == GameEnum.HLL_VIETNAM and not is_network_player_id(player_id)
            ):
                item.update(action="skip", reason="Unsupported identity for this game")
                result["skipped"] += 1
            elif player_id in existing_ids or (
                player is not None and player.steam_id in pending_steam_ids
            ):
                item.update(
                    action="existing", reason="Already in this list; kept unchanged"
                )
                result["existing"] += 1
            else:
                result["created"] += 1
                if apply:
                    player = _get_or_create_import_player(sess, player_id)
                    sess.add(
                        VipListRecord(
                            player=player,
                            vip_list=listing,
                            admin_name=admin_name,
                            active=True,
                            description=item["name"] if not player.names else None,
                            notes=f"Imported from gameserver #{server_number}",
                            expires_at=expiration,
                        )
                    )
                    affected.add(player.id)
            result["records"].append(item)
        if affected:
            reconcile_vip_list_flags(sess, affected)
        server_mask = listing.servers
        # Bind confirmation to the source metadata and destination membership
        # shown in the preview. In particular, an expiration becoming unknown
        # between preview and apply must not silently turn into indefinite VIP.
        result["preview_token"] = hashlib.sha256(
            json.dumps(
                [vip_list_id, server_number, game.value, result["records"]],
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest()
        if apply and preview_token != result["preview_token"]:
            raise HLLCommandFailedError(
                "Gameserver VIPs or list membership changed. Preview the import again."
            )
    if apply and result["created"]:
        _notify_vip_sync(server_mask)
    return result
