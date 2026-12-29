"""Preview and atomically apply player-based VIP additions and time adjustments."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, text

from rcon.models import PlayerID, VipList, VipListRecord, get_session_maker
from rcon.types import GameEnum
from rcon.vip import (
    _ensure_editable,
    _get_or_create_import_player,
    _merge_vip_server_masks,
    _normalize_server_number,
    _notify_vip_sync,
    _resolve_vip_identity,
    get_default_vip_list,
    reconcile_vip_list_flags,
)


class ManagePlayerVipsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_ids: list[str] = Field(min_length=1, max_length=500)
    operation: Literal["add", "extend", "shorten", "indefinite"]
    vip_list_id: int | None = Field(default=None, strict=True, ge=1)
    duration_seconds: int | None = Field(default=None, strict=True, ge=1, le=315360000)
    expiration_mode: Literal["default", "duration", "date", "indefinite"] = "default"
    expires_at: AwareDatetime | None = None
    create_missing: bool = Field(default=True, strict=True)
    notes: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def validate_time(self):
        self.player_ids = sorted({pid.strip() for pid in self.player_ids})
        if (
            self.operation in {"extend", "shorten"}
            or (self.operation == "add" and self.expiration_mode == "duration")
        ) and self.duration_seconds is None:
            raise ValueError("A positive duration is required")
        if (
            self.operation == "add"
            and self.expiration_mode == "date"
            and (self.expires_at is None or self.expires_at <= datetime.now(UTC))
        ):
            raise ValueError("Select a future expiration date")
        return self


def manage_player_vips(
    *,
    request: dict,
    server_number: int | str,
    game: GameEnum,
    preview_token: str | None = None,
    apply: bool = False,
    admin_name: str = "CRCON",
) -> dict:
    """Adjust every owned list; additions and missing-player grants use a target list.

    Existing memberships are never overwritten by Add. Extend rebases expired
    active grants on now; Shorten clamps at now. Only an explicit missing-player
    grant can reactivate an inactive finite fallback. Indefinite and partner
    records are retained. A changed preview aborts the entire batch.
    """
    req = ManagePlayerVipsRequest.model_validate(request)
    server = _normalize_server_number(server_number)
    now = datetime.now(UTC)
    masks = []
    with get_session_maker().begin() as sess:
        # Match CRUD/Seed VIP lock ordering: lists, concrete identities, players.
        listings = list(
            sess.scalars(select(VipList).order_by(VipList.id).with_for_update())
        )
        default = get_default_vip_list(sess, server)
        target_id = req.vip_list_id or (default.id if default else None)
        target = next((item for item in listings if item.id == target_id), None)
        target_valid = (
            target is not None
            and target.partner_import is None
            and (target.servers is None or server in target.get_server_numbers())
        )
        if req.operation == "add" and not target_valid:
            raise ValueError("Select an owned VIP list applicable to this server")
        snapshots = []
        rows = []
        writes = []
        seen_players = set()
        for pid in req.player_ids:
            sess.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:pid, 764841))"),
                {"pid": pid},
            )
            try:
                identity = _resolve_vip_identity(sess, pid, target_game=game)
            except ValueError as exc:
                rows.append({"player_id": pid, "action": "skipped", "reason": str(exc)})
                snapshots.append([pid, "unresolved", str(exc)])
                continue
            resolved = identity["resolved_player_id"]
            if identity["resolution_status"] != "resolved":
                rows.append(
                    {
                        "player_id": pid,
                        "action": "skipped",
                        "reason": "Player identity is unresolved or ambiguous",
                    }
                )
                snapshots.append([pid, identity["resolution_status"]])
                continue
            if resolved in seen_players:
                rows.append(
                    {
                        "player_id": pid,
                        "action": "skipped",
                        "reason": "Same resolved player already selected",
                    }
                )
                continue
            seen_players.add(resolved)
            player = identity["player"]
            if player is not None:
                sess.scalar(
                    select(PlayerID).where(PlayerID.id == player.id).with_for_update()
                )
                records = list(
                    sess.scalars(
                        select(VipListRecord)
                        .where(VipListRecord.player_id_id == player.id)
                        .order_by(VipListRecord.id)
                    )
                )
            else:
                records = []
            snapshots.append(
                [
                    pid,
                    resolved,
                    [
                        {
                            "id": r.id,
                            "list": r.vip_list_id,
                            "active": r.active,
                            "expires": r.expires_at,
                            "notes": r.notes,
                            "description": r.description,
                            "admin": r.admin_name,
                            "partner_approved": r.partner_approved,
                            "partner_excluded": r.partner_excluded,
                            "partner_present": r.partner_present,
                        }
                        for r in records
                    ],
                ]
            )
            name = player.names[0].name if player and player.names else resolved

            def row(
                record,
                listing,
                action,
                reason,
                expiration=None,
                *,
                pid=pid,
                name=name,
                player=player,
                resolved=resolved,
            ):
                item = {
                    "player_id": pid,
                    "player_name": name,
                    "record_id": record.id if record else None,
                    "vip_list_id": listing.id if listing else None,
                    "vip_list_name": listing.name if listing else None,
                    "servers": sorted(listing.get_server_numbers())
                    if listing and listing.servers is not None
                    else None,
                    "action": action,
                    "reason": reason,
                    "old_expires_at": record.expires_at.isoformat()
                    if record and record.expires_at
                    else None,
                    "expires_at": expiration.isoformat() if expiration else None,
                }
                rows.append(item)
                if action != "skipped":
                    writes.append((player, resolved, record, listing, expiration))

            if req.operation == "add":
                existing = next(
                    (r for r in records if r.vip_list_id == target.id), None
                )
                if existing:
                    row(
                        existing,
                        target,
                        "skipped",
                        "Already in this list; existing membership preserved",
                    )
                    continue
                if req.expiration_mode == "date":
                    expiration = req.expires_at
                elif req.expiration_mode == "indefinite":
                    expiration = None
                else:
                    seconds = (
                        req.duration_seconds
                        if req.expiration_mode == "duration"
                        else target.default_expiration_seconds
                    )
                    expiration = (
                        now + timedelta(seconds=seconds)
                        if seconds is not None
                        else None
                    )
                row(None, target, "added", "New membership", expiration)
                continue

            edited = False
            has_effective = any(
                r.active
                and (r.expires_at is None or r.expires_at > now)
                and (
                    r.vip_list.partner_import is None
                    or (
                        r.partner_approved
                        and not r.partner_excluded
                        and r.partner_present
                    )
                )
                for r in records
            )
            for record in records:
                listing = next(
                    item for item in listings if item.id == record.vip_list_id
                )
                if listing.partner_import is not None:
                    row(record, listing, "skipped", "Partner list is read-only")
                elif not record.active:
                    row(record, listing, "skipped", "Inactive membership preserved")
                elif record.expires_at is None:
                    row(record, listing, "skipped", "Indefinite membership preserved")
                elif req.operation == "shorten" and record.expires_at <= now:
                    row(record, listing, "skipped", "Already expired")
                elif req.operation == "indefinite":
                    row(record, listing, "indefinite", "Remove expiration", None)
                    edited = True
                else:
                    delta = timedelta(seconds=req.duration_seconds)
                    expiration = (
                        max(now, record.expires_at) + delta
                        if req.operation == "extend"
                        else max(now, record.expires_at - delta)
                    )
                    row(
                        record,
                        listing,
                        "extended" if req.operation == "extend" else "shortened",
                        "Expired VIP starts from now"
                        if record.expires_at <= now
                        else "Adjust existing expiration",
                        expiration,
                    )
                    edited = True
            if (
                not edited
                and not has_effective
                and req.operation == "extend"
                and req.create_missing
            ):
                if not target_valid:
                    raise ValueError(
                        "Select an owned fallback list for players without VIP"
                    )
                existing = next(
                    (r for r in records if r.vip_list_id == target.id), None
                )
                if existing and existing.expires_at is None:
                    continue
                if existing:
                    rows[:] = [
                        item for item in rows if item.get("record_id") != existing.id
                    ]
                row(
                    existing,
                    target,
                    "reactivated" if existing else "added",
                    "No active VIP; grant the requested duration",
                    now + timedelta(seconds=req.duration_seconds),
                )
            elif not records:
                row(None, None, "skipped", "No VIP membership to adjust")

        snapshot = {
            "request": req.model_dump(mode="json"),
            "server": server,
            "game": game.value,
            "target": target_id,
            "lists": [
                {
                    "id": listing.id,
                    "name": listing.name,
                    "servers": listing.servers,
                    "duration": listing.default_expiration_seconds,
                    "imported": listing.partner_import is not None,
                    "flags": listing.flags,
                }
                for listing in listings
            ],
            "players": snapshots,
            "actions": [
                (r["player_id"], r.get("record_id"), r["action"], r["reason"])
                for r in rows
            ],
        }
        token = hashlib.sha256(
            json.dumps(snapshot, sort_keys=True, default=str).encode()
        ).hexdigest()
        if apply:
            if not preview_token or preview_token != token:
                raise ValueError(
                    "VIP memberships or settings changed. Review a fresh preview before applying."
                )
            changed_players = set()
            for player, resolved, record, listing, expiration in writes:
                if player is None:
                    player = _get_or_create_import_player(sess, resolved)
                if record is None:
                    record = VipListRecord(
                        player=player,
                        vip_list=listing,
                        notes=req.notes,
                        admin_name=admin_name,
                    )
                    sess.add(record)
                record.active = True
                record.expires_at = expiration
                changed_players.add(player.id)
                masks.append(listing.servers)
            if changed_players:
                reconcile_vip_list_flags(sess, changed_players)
        result = {
            "rows": rows,
            "changed": len(writes),
            "skipped": sum(r["action"] == "skipped" for r in rows),
            "preview_token": token,
        }
    if apply and masks:
        _notify_vip_sync(_merge_vip_server_masks(*masks))
    return result


class ExpectedVipRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: int = Field(strict=True, ge=1)
    active: bool = Field(strict=True)
    expires_at: AwareDatetime | None


class AdjustVipRecordsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vip_list_id: int = Field(strict=True, ge=1)
    delta_seconds: int = Field(strict=True, ge=-315360000, le=315360000)
    expected_records: list[ExpectedVipRecord] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_adjustment(self):
        if self.delta_seconds == 0:
            raise ValueError("Select a non-zero duration")
        ids = [record.record_id for record in self.expected_records]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate record IDs are not allowed")
        return self


def adjust_vip_list_records(request: dict) -> dict:
    """Atomically adjust only the finite active records reviewed in one list."""
    req = AdjustVipRecordsRequest.model_validate(request)
    expected = {item.record_id: item for item in req.expected_records}
    now = datetime.now(UTC)
    with get_session_maker().begin() as sess:
        listing = sess.scalar(
            select(VipList).where(VipList.id == req.vip_list_id).with_for_update()
        )
        if listing is None:
            raise ValueError("VIP list no longer exists")
        _ensure_editable(listing)
        # Serialize flag reconciliation for a player across different lists,
        # using the same list → player → membership order as Seed VIP rewards.
        player_ids = select(VipListRecord.player_id_id).where(
            VipListRecord.id.in_(expected), VipListRecord.vip_list_id == listing.id
        )
        list(
            sess.scalars(
                select(PlayerID)
                .where(PlayerID.id.in_(player_ids))
                .order_by(PlayerID.id)
                .with_for_update()
            )
        )
        records = list(
            sess.scalars(
                select(VipListRecord)
                .where(VipListRecord.id.in_(expected))
                .where(VipListRecord.vip_list_id == listing.id)
                .order_by(VipListRecord.id)
                .with_for_update()
            )
        )
        if len(records) != len(expected) or any(
            record.vip_list_id != listing.id
            or record.active != expected[record.id].active
            or record.expires_at != expected[record.id].expires_at
            for record in records
        ):
            raise ValueError(
                "Selected VIP records changed. Close the dialog and review a fresh selection."
            )
        changed = []
        skipped = []
        for record in records:
            if not record.active:
                reason = "Inactive membership preserved"
            elif record.expires_at is None:
                reason = "Indefinite membership preserved"
            elif req.delta_seconds < 0 and record.expires_at <= now:
                reason = "Already expired"
            else:
                delta = timedelta(seconds=req.delta_seconds)
                record.expires_at = (
                    max(now, record.expires_at) + delta
                    if req.delta_seconds > 0
                    else max(now, record.expires_at + delta)
                )
                changed.append(record)
                continue
            skipped.append({"record_id": record.id, "reason": reason})
        if changed:
            reconcile_vip_list_flags(sess, {record.player_id_id for record in changed})
        result = {
            "updated": len(changed),
            "skipped": skipped,
            "records": [record.to_dict() for record in changed],
        }
        server_mask = listing.servers
    if changed:
        _notify_vip_sync(server_mask)
    return result
