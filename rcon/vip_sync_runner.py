"""Orchestration for VIP synchronization runs."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rcon.commands import HLLCommandFailedError
from rcon.rcon import Rcon
from rcon.user_config.utils import server_info_for_rcon
from rcon.vip_sync import VipSyncPlan
from rcon.vip_sync_executor import (
    VipRconWriter,
    VipSyncExecutionResult,
    execute_vip_sync_plan,
)
from rcon.vip_sync_service import (
    VipRconReader,
    build_database_vip_sync_plan,
    read_gameserver_vips,
)


class VipRconClient(VipRconReader, VipRconWriter, Protocol):
    pass


@dataclass(frozen=True)
class VipSyncRunResult:
    plan: VipSyncPlan
    execution: VipSyncExecutionResult


def synchronize_gameserver_vips(
    server_number: int,
    rcon: VipRconClient | None = None,
    timestamp: datetime | None = None,
    dry_run: bool = True,
    trigger: str = "manual",
) -> VipSyncRunResult:
    """Read, plan and optionally apply VIP synchronization."""
    if rcon is None:
        from rcon.api_commands import get_rcon_api

        rcon = get_rcon_api()

    # A server-number override selects database policy, not an RCON connection.
    # Applying another server's policy here could revoke this server's VIPs.
    if isinstance(rcon, Rcon):
        connected_server = server_info_for_rcon(rcon).number
        if connected_server is None or int(server_number) != connected_server:
            raise HLLCommandFailedError(
                f"VIP synchronization server {server_number} does not match "
                f"the RCON connection for server {connected_server}"
            )

    if not dry_run:
        from rcon.vip_sync_status import (
            record_vip_sync_completed,
            record_vip_sync_failed,
            record_vip_sync_started,
        )

        record_vip_sync_started(
            server_number=server_number,
            trigger=trigger,
        )

    try:
        gameserver_vips = read_gameserver_vips(rcon)
        plan = build_database_vip_sync_plan(
            gameserver_vips=gameserver_vips,
            server_number=server_number,
            timestamp=timestamp,
        )
        execution = execute_vip_sync_plan(
            plan=plan,
            rcon=rcon,
            dry_run=dry_run,
        )
    except Exception as exc:
        if not dry_run:
            record_vip_sync_failed(
                server_number=server_number,
                trigger=trigger,
                error=exc,
            )
        raise

    if not dry_run:
        record_vip_sync_completed(
            server_number=server_number,
            trigger=trigger,
            execution=execution,
        )

    return VipSyncRunResult(
        plan=plan,
        execution=execution,
    )
