"""Mixed-player VIP batches must preserve separate grants and reviewed state."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select

from rcon.models import (
    PlayerFlag,
    PlayerID,
    PlayerIdentityGame,
    VipList,
    VipListImport,
    VipListRecord,
    VipManagedPlayer,
    enter_session,
)
from rcon.types import GameEnum
from rcon.vip import create_vip_list, set_default_vip_list
from rcon.vip_management import ManagePlayerVipsRequest, manage_player_vips


@pytest.fixture(params=[GameEnum.HLL_WW2, GameEnum.HLL_VIETNAM])
def batch(request, monkeypatch):
    import rcon.vip_management as module

    now = datetime.now(UTC)
    lists = [
        create_vip_list(
            "Manage " + uuid4().hex,
            servers=[31] if i != 1 else [32],
            default_expiration_seconds=7 * 86400,
        )
        for i in range(4)
    ]
    set_default_vip_list(31, lists[0]["id"])
    pids = [
        uuid4().hex
        if request.param == GameEnum.HLL_VIETNAM
        else str(76561190000000000 + int(uuid4().hex[:8], 16))
        for _ in range(5)
    ]
    player_pks = []
    records = {}
    with enter_session() as s:
        s.get(VipList, lists[3]["id"]).partner_import = VipListImport(
            source_url="https://partner.example/api/get_shared_vip_list",
            encrypted_token="unused",
            approve_new=True,
        )
        for pid in pids:
            player = PlayerID(player_id=pid)
            player.game_observations.append(
                PlayerIdentityGame(
                    game=request.param.value, first_seen=now, last_seen=now
                )
            )
            s.add(player)
            s.flush()
            player_pks.append(player.id)
        for label, pidx, lidx, expires, active in [
            ("first", 0, 0, now + timedelta(days=10), True),
            ("second", 0, 1, now + timedelta(days=20), True),
            ("indefinite", 0, 2, None, True),
            ("partner", 0, 3, now + timedelta(days=30), True),
            ("inactive", 1, 0, now + timedelta(days=100), False),
            ("expired", 2, 1, now - timedelta(days=1), True),
            ("permanent", 3, 0, None, True),
        ]:
            r = VipListRecord(
                player_id_id=player_pks[pidx],
                vip_list_id=lists[lidx]["id"],
                expires_at=expires,
                active=active,
                notes="Keep " + label,
                admin_name="Original",
            )
            s.add(r)
            s.flush()
            records[label] = (r.id, expires, active)
    notices = []
    monkeypatch.setattr(module, "_notify_vip_sync", notices.append)
    monkeypatch.setattr("rcon.vip._notify_vip_sync", lambda *_: None)

    def call(
        operation="extend",
        apply=False,
        preview_token=None,
        duration_seconds=3 * 86400,
        **kwargs,
    ):
        payload = dict(
            player_ids=pids,
            operation=operation,
            duration_seconds=duration_seconds,
            **kwargs,
        )
        return manage_player_vips(
            request=payload,
            server_number="31",
            game=request.param,
            apply=apply,
            preview_token=preview_token,
        )

    try:
        yield call, pids, lists, records, now, notices
    finally:
        with enter_session() as s:
            s.execute(
                delete(VipList).where(
                    VipList.id.in_([listing["id"] for listing in lists])
                )
            )
            s.execute(delete(PlayerFlag).where(PlayerFlag.player_id_id.in_(player_pks)))
            s.execute(
                delete(PlayerIdentityGame).where(
                    PlayerIdentityGame.player_id_id.in_(player_pks)
                )
            )
            s.execute(delete(PlayerID).where(PlayerID.id.in_(player_pks)))
            s.execute(
                delete(VipManagedPlayer).where(VipManagedPlayer.player_id.in_(pids))
            )


def test_mixed_extend_preserves_all_other_memberships(batch):
    call, pids, lists, records, now, notices = batch
    preview = call()
    assert (
        preview["changed"] == 5
    )  # two active finite, inactive renewed, expired renewed, missing added
    assert not notices
    with enter_session() as s:
        assert (
            s.get(VipListRecord, records["first"][0]).expires_at == records["first"][1]
        )
    result = call(apply=True, preview_token=preview["preview_token"])
    assert result["changed"] == 5
    with enter_session() as s:
        for label in ["first", "second"]:
            r = s.get(VipListRecord, records[label][0])
            assert r.expires_at == records[label][1] + timedelta(days=3)
            assert r.notes == "Keep " + label and r.admin_name == "Original"
        for label in ["indefinite", "permanent", "partner"]:
            r = s.get(VipListRecord, records[label][0])
            assert (r.expires_at, r.active) == records[label][1:]
        for label in ["inactive", "expired"]:
            r = s.get(VipListRecord, records[label][0])
            assert r.active and now + timedelta(days=3) <= r.expires_at < datetime.now(
                UTC
            ) + timedelta(days=3)
        new = s.scalar(
            select(VipListRecord).join(PlayerID).where(PlayerID.player_id == pids[4])
        )
        assert new.vip_list_id == lists[0]["id"]
    assert len(notices) == 1


def test_shorten_all_lists_without_creating_or_reviving(batch):
    call, _pids, _lists, records, _now, _notices = batch
    preview = call("shorten")
    assert preview["changed"] == 2
    call("shorten", apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        for label in ["first", "second"]:
            assert s.get(VipListRecord, records[label][0]).expires_at == records[label][
                1
            ] - timedelta(days=3)
        for label in ["inactive", "expired", "indefinite", "permanent", "partner"]:
            r = s.get(VipListRecord, records[label][0])
            assert (r.expires_at, r.active) == records[label][1:]


def test_add_uses_default_and_preserves_existing_even_inactive(batch):
    call, pids, lists, records, now, _notices = batch
    preview = call("add", notes="New note")
    assert preview["changed"] == 2
    call("add", notes="New note", apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        for pid in [pids[2], pids[4]]:
            r = s.scalar(
                select(VipListRecord)
                .join(PlayerID)
                .where(
                    PlayerID.player_id == pid,
                    VipListRecord.vip_list_id == lists[0]["id"],
                )
            )
            assert (
                now + timedelta(days=7)
                <= r.expires_at
                < datetime.now(UTC) + timedelta(days=7)
            )
            assert r.notes == "New note"
        for rid, expiration, active in records.values():
            r = s.get(VipListRecord, rid)
            assert (r.expires_at, r.active) == (expiration, active)


@pytest.mark.parametrize("kind", ["duration", "date", "indefinite"])
def test_add_explicit_expiration(batch, kind):
    call, _pids, _lists, _records, now, _notices = batch
    args = {"expiration_mode": kind}
    if kind == "date":
        args["expires_at"] = (now + timedelta(days=5)).isoformat()
    preview = call("add", **args)
    result = call("add", **args, apply=True, preview_token=preview["preview_token"])
    for row in result["rows"]:
        if row["action"] == "added":
            if kind == "indefinite":
                assert row["expires_at"] is None
            elif kind == "date":
                assert datetime.fromisoformat(row["expires_at"]) == now + timedelta(
                    days=5
                )
            else:
                assert datetime.fromisoformat(row["expires_at"]) >= now + timedelta(
                    days=3
                )


def test_stale_preview_rolls_back_entire_batch(batch):
    call, _pids, _lists, records, _now, notices = batch
    preview = call()
    with enter_session() as s:
        s.get(VipListRecord, records["second"][0]).notes = "Changed concurrently"
    with pytest.raises(ValueError, match="fresh preview"):
        call(apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        assert (
            s.get(VipListRecord, records["first"][0]).expires_at == records["first"][1]
        )
    assert not notices


def test_concurrent_same_preview_cannot_apply_twice(batch):
    call, _pids, _lists, records, _now, _notices = batch
    preview = call()

    def apply(_):
        try:
            return call(apply=True, preview_token=preview["preview_token"])["changed"]
        except ValueError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(apply, range(2)))
    assert sorted(map(str, results)) == ["5", "stale"]
    with enter_session() as s:
        assert s.get(VipListRecord, records["first"][0]).expires_at == records["first"][
            1
        ] + timedelta(days=3)


def test_extend_without_create_permission_mode(batch):
    call, _pids, _lists, _records, _now, _notices = batch
    preview = call(create_missing=False)
    assert preview["changed"] == 3
    assert not any(r["action"] in ["added", "reactivated"] for r in preview["rows"])


def test_shorten_past_remaining_time_expires_immediately(batch):
    call, _pids, _lists, records, now, _notices = batch
    with enter_session() as s:
        s.get(VipListRecord, records["first"][0]).expires_at = now + timedelta(
            minutes=1
        )
    preview = call("shorten")
    call("shorten", apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        assert (
            now
            <= s.get(VipListRecord, records["first"][0]).expires_at
            <= datetime.now(UTC)
        )


def test_failed_batch_rolls_back_all_memberships(batch, monkeypatch):
    call, _pids, _lists, records, _now, notices = batch
    preview = call()

    def fail(*_):
        raise RuntimeError("Reconciliation failed")

    monkeypatch.setattr("rcon.vip_management.reconcile_vip_list_flags", fail)
    with pytest.raises(RuntimeError, match="Reconciliation failed"):
        call(apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        for rid, expiration, active in records.values():
            r = s.get(VipListRecord, rid)
            assert (r.expires_at, r.active) == (expiration, active)
    assert not notices


def test_indefinite_inactive_fallback_is_never_replaced_with_finite_vip(batch):
    call, _pids, _lists, records, _now, _notices = batch
    with enter_session() as s:
        s.get(VipListRecord, records["inactive"][0]).expires_at = None
    preview = call()
    assert preview["changed"] == 4
    call(apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        record = s.get(VipListRecord, records["inactive"][0])
        assert record.expires_at is None and not record.active


def test_add_applies_destination_flags_to_new_memberships(batch):
    call, pids, lists, _records, _now, _notices = batch
    with enter_session() as s:
        s.get(VipList, lists[0]["id"]).flags = ["🎖️"]
    preview = call("add")
    call("add", apply=True, preview_token=preview["preview_token"])
    with enter_session() as s:
        flags = s.scalars(
            select(PlayerFlag).join(PlayerID).where(PlayerID.player_id == pids[4])
        ).all()
        assert len(flags) == 1 and flags[0].flag == "🎖️" and flags[0].managed_by_vip_list


@pytest.mark.parametrize(
    "override",
    [
        {"duration_seconds": 0},
        {"duration_seconds": True},
        {"create_missing": "false"},
        {"player_ids": []},
        {"duration_seconds": 315360001},
        {
            "expires_at": "2030-01-01T00:00:00",
            "operation": "add",
            "expiration_mode": "date",
        },
    ],
)
def test_request_rejects_unsafe_inputs(override):
    with pytest.raises(ValidationError):
        ManagePlayerVipsRequest.model_validate(
            {
                "player_ids": ["76561190000000000"],
                "operation": "extend",
                "duration_seconds": 86400,
            }
            | override
        )


def _reviewed_adjustment(lists, records, labels, delta=86400):
    return {
        "vip_list_id": lists[0]["id"],
        "delta_seconds": delta,
        "expected_records": [
            {
                "record_id": records[label][0],
                "active": records[label][2],
                "expires_at": records[label][1],
            }
            for label in labels
        ],
    }


@pytest.mark.parametrize("delta", [86400, -86400, -30 * 86400])
def test_selected_record_time_adjustment_is_scoped_and_preserves_metadata(batch, delta):
    from rcon.vip_management import adjust_vip_list_records

    _call, _pids, lists, records, now, notices = batch
    result = adjust_vip_list_records(
        _reviewed_adjustment(lists, records, ["first", "inactive", "permanent"], delta)
    )
    assert result["updated"] == 1 and len(result["skipped"]) == 2
    with enter_session() as s:
        record = s.get(VipListRecord, records["first"][0])
        if delta == -30 * 86400:
            assert now <= record.expires_at <= datetime.now(UTC)
        else:
            assert record.expires_at == records["first"][1] + timedelta(seconds=delta)
        assert record.notes == "Keep first" and record.admin_name == "Original"
        for label in [
            "second",
            "indefinite",
            "inactive",
            "permanent",
            "partner",
            "expired",
        ]:
            r = s.get(VipListRecord, records[label][0])
            assert (r.expires_at, r.active) == records[label][1:]
    assert len(notices) == 1


@pytest.mark.parametrize("change", ["expires", "active", "list", "deleted"])
def test_selected_record_adjustment_rejects_stale_review_atomically(batch, change):
    from rcon.vip_management import adjust_vip_list_records

    _call, _pids, lists, records, _now, notices = batch
    args = _reviewed_adjustment(lists, records, ["first", "inactive"])
    with enter_session() as s:
        record = s.get(VipListRecord, records["inactive"][0])
        if change == "expires":
            record.expires_at += timedelta(days=1)
        elif change == "active":
            record.active = True
        elif change == "list":
            record.vip_list_id = lists[1]["id"]
        else:
            s.delete(record)
    with pytest.raises(ValueError, match="fresh selection"):
        adjust_vip_list_records(args)
    with enter_session() as s:
        assert (
            s.get(VipListRecord, records["first"][0]).expires_at == records["first"][1]
        )
    assert not notices


def test_selected_record_adjustment_rejects_partner_and_noop_does_not_notify(batch):
    from rcon.commands import HLLCommandFailedError
    from rcon.vip_management import adjust_vip_list_records

    _call, _pids, lists, records, _now, notices = batch
    result = adjust_vip_list_records(
        _reviewed_adjustment(lists, records, ["inactive", "permanent"])
    )
    assert result["updated"] == 0 and len(result["skipped"]) == 2 and not notices
    args = _reviewed_adjustment(lists, records, ["partner"])
    args["vip_list_id"] = lists[3]["id"]
    with pytest.raises(HLLCommandFailedError, match="read-only"):
        adjust_vip_list_records(args)


@pytest.mark.parametrize("delta", [0, True, "86400", 315360001])
def test_selected_adjustment_requires_a_strict_bounded_nonzero_duration(delta):
    from rcon.vip_management import AdjustVipRecordsRequest

    with pytest.raises(ValidationError):
        AdjustVipRecordsRequest.model_validate(
            {
                "vip_list_id": 1,
                "delta_seconds": delta,
                "expected_records": [
                    {"record_id": 1, "active": True, "expires_at": None}
                ],
            }
        )


@pytest.mark.parametrize("delta", [86400, -86400])
def test_selected_expired_record_extends_from_now_or_is_skipped(batch, delta):
    from rcon.vip_management import adjust_vip_list_records

    _call, _pids, lists, records, now, notices = batch
    args = _reviewed_adjustment(lists, records, ["expired"], delta)
    args["vip_list_id"] = lists[1]["id"]
    result = adjust_vip_list_records(args)
    with enter_session() as s:
        record = s.get(VipListRecord, records["expired"][0])
        if delta > 0:
            assert result["updated"] == 1
            assert (
                now + timedelta(days=1)
                <= record.expires_at
                <= datetime.now(UTC) + timedelta(days=1)
            )
        else:
            assert result["updated"] == 0 and not notices
            assert record.expires_at == records["expired"][1]


def test_concurrent_adjustments_reconcile_shared_flags_after_both_expire(batch):
    from rcon.vip import reconcile_vip_list_flags
    from rcon.vip_management import adjust_vip_list_records

    _call, pids, lists, _records, now, _notices = batch
    requests = []
    with enter_session() as s:
        player_pk = s.scalar(select(PlayerID.id).where(PlayerID.player_id == pids[4]))
        for listing in lists[:2]:
            s.get(VipList, listing["id"]).flags = ["🎖️"]
            record = VipListRecord(
                player_id_id=player_pk,
                vip_list_id=listing["id"],
                active=True,
                expires_at=now + timedelta(hours=1),
                admin_name="Original",
            )
            s.add(record)
            s.flush()
            requests.append(
                {
                    "vip_list_id": listing["id"],
                    "delta_seconds": -7200,
                    "expected_records": [
                        {
                            "record_id": record.id,
                            "active": True,
                            "expires_at": record.expires_at,
                        }
                    ],
                }
            )
        reconcile_vip_list_flags(s, {player_pk})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(adjust_vip_list_records, requests))
    assert sum(result["updated"] for result in results) == 2
    with enter_session() as s:
        assert (
            s.scalar(
                select(PlayerFlag).where(
                    PlayerFlag.player_id_id == player_pk, PlayerFlag.flag == "🎖️"
                )
            )
            is None
        )


def test_make_indefinite_preserves_inactive_partner_and_missing_memberships(batch):
    call, pids, _lists, records, _now, notices = batch
    preview = call(operation="indefinite", duration_seconds=None)
    assert preview["changed"] == 3
    assert not notices
    result = call(
        operation="indefinite",
        duration_seconds=None,
        apply=True,
        preview_token=preview["preview_token"],
    )
    assert result["changed"] == 3
    with enter_session() as sess:
        for label, (record_id, expires_at, active) in records.items():
            record = sess.get(VipListRecord, record_id)
            assert record.expires_at == (
                None if label in {"first", "second", "expired"} else expires_at
            )
            assert record.active == active
            assert record.notes == "Keep " + label
        assert not sess.scalar(
            select(VipListRecord).join(PlayerID).where(PlayerID.player_id == pids[4])
        )
    assert notices
