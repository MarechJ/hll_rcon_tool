import { ActionIconButton } from "@/features/player-action/ActionMenu";
import { Actions } from "@/features/player-action/actions";
import { Stack } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";
import { useGlobalStore } from "@/stores/global-state";
import { vipListQueryOptions } from "@/queries/vip-list-query";
import { vipQueryOptions } from "@/queries/vip-query";
import { red, yellow } from "@mui/material/colors";

function ActionList({ playerProfile }) {
  const isWatched = playerProfile.is_watched;
  const isBlacklisted = playerProfile.is_blacklisted;
  const isBanned = playerProfile.is_banned;
  const { permissions } = useAuth();
  const serverNumber = useGlobalStore((state) => state.status?.server_number);
  const canViewVipLists = Boolean(
    permissions?.is_superuser ||
      permissions?.permissions?.some(
        (entry) => entry.permission === "can_view_vip_lists"
      )
  );
  const canViewGameserverVips = Boolean(
    permissions?.is_superuser ||
      permissions?.permissions?.some(
        (entry) => entry.permission === "can_view_vip_ids"
      )
  );
  const { data: gameserverVips, isError: gameserverVipError } = useQuery({
    ...vipQueryOptions.list(),
    enabled: canViewGameserverVips,
    staleTime: 30000,
  });
  const { data: vipRecords = [] } = useQuery({
    ...vipListQueryOptions.playerRecords(playerProfile.player_id, serverNumber),
    enabled: canViewVipLists && Boolean(playerProfile.player_id),
  });
  const activeListRecord = vipRecords.some(
    (record) => record.is_active && !record.is_expired
  );
  const hasListRecord = vipRecords.length > 0;
  const gameserverVip =
    Array.isArray(gameserverVips) &&
    gameserverVips.some((vip) => vip.player_id === playerProfile.player_id);
  const gameserverStatus =
    !canViewGameserverVips ||
    gameserverVipError ||
    !Array.isArray(gameserverVips)
      ? "Gameserver VIP status unavailable"
      : gameserverVip
      ? "Gameserver VIP active"
      : "Gameserver VIP not active";
  const vipStatus = activeListRecord
    ? `VIP list record active; ${gameserverStatus}. Manage VIP memberships.`
    : hasListRecord
    ? `VIP list record inactive or expired; ${gameserverStatus}. Manage VIP memberships.`
    : gameserverVip
    ? "Gameserver VIP active; no active VIP list record"
    : "Add a VIP list record";
  return (
    <Stack direction="row" spacing={0.5}>
      <ActionIconButton
        action={Actions.ManageVIP}
        label={`Manage VIP · ${vipStatus}`}
        recipients={[playerProfile]}
        sx={{
          opacity: activeListRecord || gameserverVip ? 1 : 0.35,
          color: (activeListRecord || gameserverVip) && yellow["700"],
          fontSize: "1.25rem",
        }}
      />
      <ActionIconButton
        action={!isWatched ? Actions.AddWatch : Actions.RemoveWatch}
        recipients={[playerProfile]}
        sx={{ opacity: !isWatched ? 0.35 : 1, fontSize: "1.25rem" }}
      />
      <ActionIconButton
        action={Actions.AddBlacklist}
        recipients={[playerProfile]}
        sx={{
          opacity: !isBlacklisted ? 0.35 : 1,
          color: isBlacklisted && red["500"],
          fontSize: "1.25rem",
        }}
      />
      <ActionIconButton
        action={!isBanned ? Actions.TempBan : Actions.RemoveBan}
        recipients={[playerProfile]}
        sx={{
          opacity: !isBanned ? 0.35 : 1,
          color: isBanned && red["500"],
          fontSize: "1.25rem",
        }}
      />
    </Stack>
  );
}

export default ActionList;
