import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TablePagination,
  Typography,
} from "@mui/material";
import dayjs from "dayjs";
import { Link } from "react-router-dom";
import { cmd } from "@/utils/fetchUtils";
import { queryClient } from "@/queryClient";
import {
  vipListQueryKeys,
  vipListQueryOptions,
} from "@/queries/vip-list-query";
import { vipQueryKeys } from "@/queries/vip-query";

export default function GameserverVipImportDialog({
  open,
  playerIds,
  onClose,
  onImported,
}) {
  const [listId, setListId] = useState("");
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [page, setPage] = useState(0);
  const lists = useQuery({
    ...vipListQueryOptions.applicableLists(),
    enabled: open,
  });
  const defaultList = useQuery({
    ...vipListQueryOptions.defaultList(),
    enabled: open,
  });
  const ownedLists = (lists.data ?? []).filter((list) => !list.is_imported);
  const previewImport = useMutation({
    mutationFn: () =>
      cmd.PREVIEW_GAMESERVER_VIP_IMPORT({
        payload: {
          vip_list_id: Number(listId),
          ...(playerIds === null ? {} : { player_ids: playerIds }),
        },
        throwRouteError: false,
      }),
    onSuccess: (data) => {
      setPreview(data);
      setPage(0);
      applyImport.reset();
    },
  });
  const applyImport = useMutation({
    mutationFn: () =>
      cmd.IMPORT_GAMESERVER_VIPS({
        payload: {
          vip_list_id: Number(listId),
          player_ids: preview.records.map((record) => record.player_id),
          preview_token: preview.preview_token,
        },
        throwRouteError: false,
      }),
    onSuccess: async (data) => {
      setResult(data);
      await Promise.all([
        ...Object.values(vipListQueryKeys).map((queryKey) =>
          queryClient.invalidateQueries({ queryKey })
        ),
        queryClient.invalidateQueries({ queryKey: vipQueryKeys.syncPlan }),
        queryClient.invalidateQueries({ queryKey: vipQueryKeys.list }),
      ]);
      onImported();
    },
    onError: () => setPreview(null),
  });
  useEffect(() => {
    if (!open) {
      setListId("");
      setPreview(null);
      setResult(null);
      setPage(0);
      previewImport.reset();
      applyImport.reset();
    }
  }, [open]);
  useEffect(() => {
    if (open && !listId && !defaultList.isPending && ownedLists.length) {
      const preferred =
        ownedLists.find((list) => list.id === defaultList.data?.id) ??
        ownedLists[0];
      setListId(preferred.id);
    }
  }, [open, listId, lists.data, defaultList.data, defaultList.isPending]);
  const busy = previewImport.isPending || applyImport.isPending;
  const error =
    previewImport.error ||
    applyImport.error ||
    lists.error ||
    defaultList.error;
  return (
    <Dialog
      open={open}
      onClose={busy ? undefined : onClose}
      fullWidth
      maxWidth="md"
    >
      <DialogTitle>Import gameserver VIPs into a list</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          <Typography>
            {playerIds === null
              ? "Import all current gameserver VIPs"
              : `Import ${playerIds.length} selected VIP(s)`}
            . Existing destination records, including inactive and expired
            entries, are kept unchanged.
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Known CRCON expiration dates are preserved. Gameserver VIPs without
            a known expiration are imported as never expiring, regardless of the
            list's default duration.
          </Typography>
          {error && (
            <Alert severity="error">
              {error.message || "Could not import gameserver VIPs."}
            </Alert>
          )}
          {!lists.isPending && !lists.error && !ownedLists.length && (
            <Alert severity="info">
              No editable VIP list applies to this server.{" "}
              <Link to="/records/vip-lists" onClick={onClose}>
                Create a VIP list
              </Link>{" "}
              first.
            </Alert>
          )}
          {ownedLists.length > 0 && (
            <FormControl fullWidth disabled={busy || Boolean(result)}>
              <InputLabel id="gameserver-import-list-label">
                Destination list
              </InputLabel>
              <Select
                labelId="gameserver-import-list-label"
                label="Destination list"
                value={listId}
                onChange={(event) => {
                  setListId(event.target.value);
                  setPreview(null);
                  previewImport.reset();
                  applyImport.reset();
                }}
              >
                {ownedLists.map((list) => (
                  <MenuItem key={list.id} value={list.id}>
                    {list.name}
                    {list.id === defaultList.data?.id ? " (Default)" : ""}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          )}
          {result ? (
            <Alert severity="success">
              Imported {result.created} VIP(s). Kept {result.existing} existing
              record(s) unchanged; skipped {result.skipped}.
            </Alert>
          ) : (
            preview && (
              <>
                <Alert severity={preview.skipped ? "warning" : "info"}>
                  {preview.created} VIP(s) to add; {preview.existing} existing
                  record(s) kept unchanged; {preview.skipped} skipped.
                </Alert>
                <TableContainer sx={{ maxHeight: 340 }}>
                  <Table
                    size="small"
                    stickyHeader
                    aria-label="Gameserver VIP import preview"
                    sx={{
                      tableLayout: { xs: "fixed", sm: "auto" },
                      "& .MuiTableCell-root": {
                        px: { xs: 1, sm: 2 },
                        overflowWrap: "anywhere",
                      },
                    }}
                  >
                    <TableHead>
                      <TableRow>
                        <TableCell sx={{ width: { xs: "42%", sm: "auto" } }}>
                          Player
                        </TableCell>
                        <TableCell sx={{ width: { xs: "32%", sm: "auto" } }}>
                          Expiration
                        </TableCell>
                        <TableCell>Action</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {preview.records
                        .slice(page * 50, (page + 1) * 50)
                        .map((record) => (
                          <TableRow key={record.player_id}>
                            <TableCell>
                              {record.name || record.player_id}
                              {record.name && (
                                <Typography variant="caption" display="block">
                                  {record.player_id}
                                </Typography>
                              )}
                            </TableCell>
                            <TableCell>
                              {record.expires_at
                                ? dayjs(record.expires_at).format(
                                    "YYYY-MM-DD HH:mm"
                                  )
                                : "Never"}
                            </TableCell>
                            <TableCell>
                              {record.action === "add" ? "Add" : record.reason}
                            </TableCell>
                          </TableRow>
                        ))}
                    </TableBody>
                  </Table>
                </TableContainer>
                <TablePagination
                  component="div"
                  count={preview.records.length}
                  page={page}
                  rowsPerPage={50}
                  rowsPerPageOptions={[50]}
                  onPageChange={(_, next) => setPage(next)}
                />
              </>
            )
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          {result ? "Close" : "Cancel"}
        </Button>
        {!result &&
          (preview ? (
            <Button
              variant="contained"
              onClick={() => applyImport.mutate()}
              disabled={busy || !preview.created}
            >
              {applyImport.isPending
                ? "Importing..."
                : `Import ${preview.created} VIP(s)`}
            </Button>
          ) : (
            <Button
              variant="contained"
              onClick={() => previewImport.mutate()}
              disabled={
                busy || !listId || lists.isPending || defaultList.isPending
              }
            >
              {previewImport.isPending
                ? "Loading preview..."
                : "Preview import"}
            </Button>
          ))}
      </DialogActions>
    </Dialog>
  );
}
