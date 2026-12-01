import { Button, Divider, Stack, Typography } from "@mui/material";
import {
  QueryClient,
  dehydrate,
  HydrationBoundary,
  useQuery,
} from "@tanstack/react-query";
import { useLoaderData } from "react-router-dom";
import dayjs from "dayjs";
import { useState } from "react";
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
  const openImport = (ids = null) => {
    setImportIds(ids);
    setImportOpen(true);
  };
  const { data, isLoading, isFetching, refetch, dataUpdatedAt } = useQuery(
    vipQueryOptions.list()
  );

  return (
    <Stack spacing={2}>
      <VipManagementTabs />
      <VipSyncPanel />

      <Stack
        direction={{ xs: "column", lg: "row" }}
        spacing={1}
        alignItems="flex-start"
      >
        <Stack
          spacing={2}
          sx={{
            width: { xs: "100%", lg: "400px" },
            bgcolor: "background.paper",
            p: 2,
          }}
        >
          <Typography variant="h6">Gameserver VIP state</Typography>

          <Typography variant="body2" color="text.secondary">
            This page shows the VIPs currently reported by this gameserver.
            Manage records in the VIP Lists tab.
          </Typography>

          <Typography>
            Last updated:{" "}
            {isFetching
              ? "Updating..."
              : dataUpdatedAt
              ? dayjs(dataUpdatedAt).format("HH:mm:ss")
              : "Never"}
          </Typography>

          <Button
            variant="contained"
            color="info"
            size="small"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            Refresh gameserver state
          </Button>

          <Divider flexItem />

          {canImport && (
            <>
              <Typography variant="h6">Import into a VIP List</Typography>
              <Typography variant="body2" color="text.secondary">
                Copy all gameserver VIPs into a list, or select entries in the
                table.
              </Typography>
              <Button
                variant="contained"
                onClick={() => openImport()}
                disabled={isFetching || !data?.length}
              >
                Import gameserver VIPs
              </Button>
              <Divider flexItem />
            </>
          )}

          <Typography variant="h6">Download gameserver VIPs</Typography>
          <VipDownload />
        </Stack>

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
            openImport(
              Object.keys(rowSelection).filter((id) => rowSelection[id])
            )
          }
        />
      </Stack>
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
