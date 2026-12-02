import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Menu,
  MenuItem,
  Stack,
  Typography,
} from "@mui/material";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import RefreshIcon from "@mui/icons-material/Refresh";
import VipHelpHint from "@/components/VipHelpHint";
import { useGlobalStore } from "@/stores/global-state";
import {
  QueryClient,
  dehydrate,
  HydrationBoundary,
  useQuery,
} from "@tanstack/react-query";
import { useLoaderData } from "react-router-dom";
import dayjs from "dayjs";
import { useEffect, useState } from "react";
import vipColumns from "./vip-columns";
import VipTable from "./vip-table";
import VipDownload from "./VipDownload";
import VipSyncPanel from "./VipSyncPanel";
import GameserverVipImportDialog from "./GameserverVipImportDialog";
import { useAuth } from "@/hooks/useAuth";
import VipManagementTabs from "@/components/VipManagementTabs";
import { vipQueryOptions } from "@/queries/vip-query";
import debug from "@/utils/debug";

const logger = debug("VIP VIEW");

const readOnlyVipColumns = vipColumns.filter(
  (column) => column.id !== "select"
);

export const loader = async () => {
  const queryClient = new QueryClient();

  logger("prefetching vip list");
  queryClient.prefetchQuery(vipQueryOptions.list());

  return { dehydratedState: dehydrate(queryClient) };
};

const VipPageContent = () => {
  const { permissions } = useAuth();
  const serverName = useGlobalStore((state) => state.status?.name);
  const allowed = (permission) =>
    permissions?.is_superuser ||
    permissions?.permissions?.some((entry) => entry.permission === permission);
  const canImport = [
    "can_view_vip_ids",
    "can_view_vip_lists",
    "can_add_vip_list_records",
  ].every(allowed);
  const [rowSelection, setRowSelection] = useState({});
  const [importOpen, setImportOpen] = useState(false);
  const [importIds, setImportIds] = useState(null);
  const [optionsAnchor, setOptionsAnchor] = useState(null);
  const [downloadOpen, setDownloadOpen] = useState(false);
  const canDownload = allowed("can_download_vip_list");
  const openImport = (ids = null) => {
    setImportIds(ids);
    setImportOpen(true);
  };
  const { data, error, isLoading, isFetching, refetch, dataUpdatedAt } =
    useQuery(vipQueryOptions.list());

  useEffect(() => {
    if (!Array.isArray(data)) return;
    const currentIds = new Set(data.map((row) => row.player_id));
    setRowSelection((selected) => {
      const entries = Object.entries(selected).filter(
        ([id, value]) => value && currentIds.has(id)
      );
      return entries.length === Object.keys(selected).length
        ? selected
        : Object.fromEntries(entries);
    });
  }, [data]);

  return (
    <Stack spacing={2}>
      <VipManagementTabs />
      <Stack
        direction={{ xs: "column", md: "row" }}
        alignItems={{ xs: "stretch", md: "center" }}
        justifyContent="space-between"
        gap={2}
      >
        <Box>
          <Typography variant="h4">Gameserver VIPs</Typography>
          <Typography color="text.secondary">
            VIPs reported by {serverName || "this server"}. Manage memberships
            and dates in VIP Lists.
          </Typography>
          <Stack direction="row" alignItems="center" gap={0.5}>
            <Typography variant="caption" color="text.secondary">
              {isFetching
                ? "Refreshing…"
                : dataUpdatedAt
                ? `Fetched ${dayjs(dataUpdatedAt).format("HH:mm:ss")}`
                : "Not fetched yet"}
            </Typography>
            <VipHelpHint label="About gameserver VIP data">
              Every row is a VIP reported by this server. Membership and
              expiration information comes from CRCON. Roster reads may be
              cached for up to five minutes; the synchronization preview checks
              the server directly.
            </VipHelpHint>
          </Stack>
        </Box>
        <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
          <Button
            variant="outlined"
            startIcon={<RefreshIcon />}
            onClick={() => refetch()}
            disabled={isFetching}
          >
            Refresh
          </Button>
          {canImport && (
            <Button
              variant="contained"
              onClick={() => openImport()}
              disabled={isFetching || !data?.length}
            >
              Import gameserver VIPs
            </Button>
          )}
          {canDownload && (
            <IconButton
              aria-label="Gameserver VIP options"
              onClick={(event) => setOptionsAnchor(event.currentTarget)}
            >
              <MoreVertIcon />
            </IconButton>
          )}
        </Stack>
      </Stack>
      {error && (
        <Alert severity="error">
          Could not fetch gameserver VIPs. Check the server connection and RCON
          credentials, then refresh.
        </Alert>
      )}
      <VipSyncPanel />
      <Menu
        anchorEl={optionsAnchor}
        open={Boolean(optionsAnchor)}
        onClose={() => setOptionsAnchor(null)}
      >
        <MenuItem
          onClick={() => {
            setOptionsAnchor(null);
            setDownloadOpen(true);
          }}
        >
          Download VIP file
        </MenuItem>
      </Menu>
      <Dialog
        open={downloadOpen}
        onClose={() => setDownloadOpen(false)}
        fullWidth
        maxWidth="xs"
        aria-labelledby="vip-download-title"
      >
        <DialogTitle id="vip-download-title">
          Download gameserver VIPs
        </DialogTitle>
        <DialogContent>
          <VipDownload />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDownloadOpen(false)}>Close</Button>
        </DialogActions>
      </Dialog>
      <VipTable
        data={data}
        columns={canImport ? vipColumns : readOnlyVipColumns}
        isLoading={isLoading}
        isFetching={isFetching}
        readOnly
        canImport={canImport}
        rowSelection={rowSelection}
        onRowSelectionChange={setRowSelection}
        onImportSelected={() =>
          openImport(Object.keys(rowSelection).filter((id) => rowSelection[id]))
        }
      />
      {canImport && (
        <GameserverVipImportDialog
          open={importOpen}
          playerIds={importIds}
          onClose={() => setImportOpen(false)}
          onImported={() => {
            setRowSelection({});
            refetch();
          }}
        />
      )}
    </Stack>
  );
};

const VipPage = () => {
  const { dehydratedState } = useLoaderData();

  return (
    <HydrationBoundary state={dehydratedState}>
      <VipPageContent />
    </HydrationBoundary>
  );
};

export default VipPage;
