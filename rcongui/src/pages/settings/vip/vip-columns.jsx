import { Checkbox, Chip, Stack, Typography } from "@mui/material";
import dayjs from "dayjs";
import { usePlayerSidebar } from "@/hooks/usePlayerSidebar";
import { SortableHeader } from "@/components/table/styles";
import CopyableText from "@/components/shared/CopyableText";
import VipHelpHint from "@/components/VipHelpHint";

const isManaged = (row) =>
  row.vip_managed === true ||
  (row.vip_managed == null && Boolean(row.vip_expiration));
const membership = (row) =>
  isManaged(row)
    ? "Managed"
    : row.vip_managed === false
    ? "Server only"
    : "Not checked";
const vipColumns = [
  {
    id: "select",
    header: ({ table }) => (
      <Checkbox
        checked={table.getIsAllRowsSelected()}
        indeterminate={table.getIsSomeRowsSelected()}
        onChange={table.getToggleAllRowsSelectedHandler()}
        size="small"
        inputProps={{ "aria-label": "Select all gameserver VIPs" }}
      />
    ),
    cell: ({ row }) => (
      <Checkbox
        checked={row.getIsSelected()}
        onChange={row.getToggleSelectedHandler()}
        size="small"
        inputProps={{
          "aria-label": `Select gameserver VIP ${row.original.player_id}`,
        }}
      />
    ),
    meta: { variant: "icon" },
  },
  {
    id: "name",
    accessorFn: (row) => row.player_name || row.name || "",
    header: SortableHeader(
      "Player",
      "Latest saved CRCON name, or the gameserver VIP comment when no saved name is available."
    ),
    filterFn: "includesString",
    cell: ({ row }) => {
      const { openWithId } = usePlayerSidebar();
      const { player_id } = row.original;
      const name = row.getValue("name");
      return (
        <Stack>
          <Typography
            component="button"
            variant="body2"
            onClick={() => openWithId(player_id)}
            sx={{
              background: "none",
              border: 0,
              color: "inherit",
              font: "inherit",
              p: 0,
              textAlign: "left",
              cursor: "pointer",
              "&:hover": { textDecoration: "underline" },
            }}
          >
            {name && name !== player_id ? name : "Unnamed player"}
          </Typography>
          <CopyableText
            text={player_id}
            size="0.65em"
            sx={{ color: "text.secondary", overflowWrap: "anywhere" }}
          />
        </Stack>
      );
    },
  },
  {
    id: "status",
    accessorFn: membership,
    header: (
      <Stack direction="row" alignItems="center" gap={0.5}>
        CRCON membership
        <VipHelpHint label="About CRCON membership">
          Managed means an active CRCON list record applies to this server.
          Server only means no active applicable record; import the VIP to
          manage it, or check for expired records awaiting removal. Every row is
          still reported as VIP by the gameserver.
        </VipHelpHint>
      </Stack>
    ),
    cell: ({ getValue }) => (
      <Chip
        label={getValue()}
        color={getValue() === "Managed" ? "success" : "default"}
        size="small"
        variant="outlined"
      />
    ),
  },
  {
    id: "player_id",
    accessorKey: "player_id",
    header: "Player ID",
    filterFn: "includesString",
  },
  {
    id: "expiration",
    accessorFn: (row) =>
      row.vip_expiration
        ? new Date(row.vip_expiration).getTime()
        : Number.MAX_SAFE_INTEGER,
    header: (
      <Stack direction="row" alignItems="center" gap={0.5}>
        CRCON expiration
        <VipHelpHint label="About gameserver VIP expiration">
          These dates come from CRCON’s active lists. The gameserver roster does
          not supply an expiration. Not recorded means CRCON has no active
          membership to determine the end time.
        </VipHelpHint>
      </Stack>
    ),
    cell: ({ row }) => {
      if (!isManaged(row.original))
        return (
          <Typography variant="body2" color="text.secondary">
            Not recorded
          </Typography>
        );
      const expiration = row.original.vip_expiration;
      if (!expiration || dayjs(expiration).year() >= 3000) return "Indefinite";
      return (
        <Stack>
          <Typography variant="body2">
            {dayjs(expiration).format("LLL")}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {dayjs(expiration).fromNow()}
          </Typography>
        </Stack>
      );
    },
  },
];
export default vipColumns;
