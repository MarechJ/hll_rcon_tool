import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import VipHelpHint from "@/components/VipHelpHint";
import SyncIcon from "@mui/icons-material/Sync";
import PreviewIcon from "@mui/icons-material/Preview";
import { useAuth } from "@/hooks/useAuth";
import ConfirmButton from "@/components/shared/ConfirmButton";
import UnknownVipList from "./UnknownVipList";
import VipSyncStatus from "./VipSyncStatus";
import { queryClient } from "@/queryClient";
import { cmd } from "@/utils/fetchUtils";
import {
  vipMutationOptions,
  vipQueryKeys,
  vipQueryOptions,
} from "@/queries/vip-query";

const hasPermission = (permissions, permission) =>
  Boolean(
    permissions?.is_superuser ||
      permissions?.permissions?.some((entry) => entry.permission === permission)
  );

const getErrorMessage = (error, fallback) =>
  error?.message || error?.data?.error || fallback;

const DetailList = ({ title, items, color = "default" }) => {
  if (!items?.length) return null;

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2">{title}</Typography>
      <Stack direction="row" gap={0.75} flexWrap="wrap">
        {items.map((item) => {
          const playerId = typeof item === "string" ? item : item.player_id;
          const description =
            typeof item === "string" ? null : item.description;

          return (
            <Chip
              key={`${title}-${playerId}`}
              label={description ? `${playerId} — ${description}` : playerId}
              color={color}
              size="small"
              variant="outlined"
              sx={{ maxWidth: "100%" }}
            />
          );
        })}
      </Stack>
    </Stack>
  );
};

const VipSyncPanel = () => {
  const { permissions } = useAuth();
  const canPreview = hasPermission(permissions, "can_view_vip_ids");
  const canSynchronize = hasPermission(permissions, "can_change_vip_lists");
  const [lastExecution, setLastExecution] = useState(null);
  const [proposedPolicy, setProposedPolicy] = useState(null);
  const { data: serverSyncMode, error: serverSyncModeError } = useQuery({
    queryKey: ["server-vip-sync-mode"],
    queryFn: () => cmd.GET_SERVER_VIP_SYNC_MODE({ throwRouteError: false }),
    enabled: canPreview,
  });
  const {
    mutate: saveServerSyncMode,
    isPending: savingServerSyncMode,
    error: saveServerSyncModeError,
  } = useMutation({
    mutationFn: (sync) =>
      cmd.SET_SERVER_VIP_SYNC_MODE({
        payload: { sync },
        throwRouteError: false,
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["server-vip-sync-mode"],
      });
      setLastExecution(null);
      loadPreview();
    },
  });

  const {
    data: preview,
    error: previewError,
    isFetching: previewLoading,
    refetch: loadPreview,
  } = useQuery(vipQueryOptions.syncPlan());

  const {
    data: syncStatus,
    error: syncStatusError,
    refetch: loadSyncStatus,
  } = useQuery({
    ...vipQueryOptions.syncStatus(),
    enabled: canPreview,
  });

  const {
    mutate: synchronize,
    isPending: synchronizeLoading,
    error: synchronizeError,
  } = useMutation({
    ...vipMutationOptions.synchronize,
    onSuccess: async (response) => {
      const result = response?.result ?? response;
      setLastExecution(result.execution);

      await queryClient.invalidateQueries({
        queryKey: vipQueryKeys.list,
      });

      await Promise.all([loadPreview(), loadSyncStatus()]);
    },
  });

  const {
    mutate: removeUnknown,
    isPending: removeUnknownLoading,
    variables: removeUnknownVariables,
    error: removeUnknownError,
  } = useMutation({
    ...vipMutationOptions.removeUnknown,
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: vipQueryKeys.list,
      });

      await loadPreview();
    },
  });

  const plan = preview?.plan;
  const additions = plan?.to_add ?? [];
  const removals = plan?.to_remove ?? [];
  const unknown = plan?.unknown ?? [];
  const unchanged = plan?.unchanged ?? [];
  const pendingChanges = additions.length + removals.length;
  const busy =
    previewLoading ||
    synchronizeLoading ||
    removeUnknownLoading ||
    savingServerSyncMode;

  return (
    <Paper component="section" variant="outlined">
      <Stack spacing={2} sx={{ p: 2 }}>
        <Stack
          direction={{ xs: "column", md: "row" }}
          alignItems={{ xs: "stretch", md: "center" }}
          justifyContent="space-between"
          gap={2}
        >
          <Box>
            <Stack direction="row" alignItems="center" gap={0.5}>
              <Typography variant="h6">Sync with this server</Typography>
              <VipHelpHint label="About VIP synchronization">
                CRCON automatically sends applicable VIP memberships to the
                gameserver. Preview checks the current server without changing
                it. Synchronize now applies the current plan; it does not delete
                list records.
              </VipHelpHint>
            </Stack>
            <Typography variant="body2" color="text.secondary">
              Changes sync automatically. Preview to check for pending additions
              or removals.
            </Typography>
          </Box>

          <Stack direction={{ xs: "column", sm: "row" }} gap={1}>
            <Button
              variant="outlined"
              startIcon={
                previewLoading ? (
                  <CircularProgress size={16} />
                ) : (
                  <PreviewIcon />
                )
              }
              onClick={() => {
                setLastExecution(null);
                loadPreview();
              }}
              disabled={!canPreview || busy}
            >
              Preview changes
            </Button>

            <ConfirmButton
              buttonText={
                synchronizeLoading ? "Synchronizing..." : "Synchronize now"
              }
              title="Synchronize gameserver VIPs?"
              description={
                `This will add or update ${additions.length} VIP(s) ` +
                `and remove ${removals.length} VIP(s) on this ` +
                "gameserver. VIP List records are not deleted."
              }
              confirmText="Synchronize"
              onConfirm={() => synchronize()}
              disabled={
                !canSynchronize || busy || !plan || pendingChanges === 0
              }
              buttonProps={{
                variant: "contained",
                color: "primary",
                startIcon: <SyncIcon />,
              }}
            />
          </Stack>
        </Stack>

        {serverSyncModeError && (
          <Alert severity="error">
            {getErrorMessage(
              serverSyncModeError,
              "Could not load gameserver VIP synchronization settings."
            )}
          </Alert>
        )}
        {saveServerSyncModeError && (
          <Alert severity="error">
            {getErrorMessage(
              saveServerSyncModeError,
              "Could not save gameserver VIP synchronization settings."
            )}
          </Alert>
        )}
        {canPreview && !canSynchronize && (
          <Alert severity="info">
            You may preview synchronization, but you do not have permission to
            apply it.
          </Alert>
        )}

        {previewError && (
          <Alert severity="error">
            {getErrorMessage(
              previewError,
              "Could not load the VIP synchronization preview."
            )}
          </Alert>
        )}

        {synchronizeError && (
          <Alert severity="error">
            {getErrorMessage(
              synchronizeError,
              "VIP synchronization could not be started."
            )}
          </Alert>
        )}

        {removeUnknownError && (
          <Alert severity="error">
            {getErrorMessage(
              removeUnknownError,
              "The unknown VIP could not be removed."
            )}
          </Alert>
        )}

        <VipSyncStatus status={syncStatus} error={syncStatusError} />

        {plan && (
          <>
            <Divider />

            {(pendingChanges > 0 || unknown.length > 0) && (
              <Stack direction="row" gap={1} flexWrap="wrap">
                {additions.length > 0 && (
                  <Chip
                    label={`${additions.length} add or update`}
                    color="success"
                  />
                )}
                {removals.length > 0 && (
                  <Chip label={`${removals.length} remove`} color="error" />
                )}
                {unknown.length > 0 && (
                  <Chip
                    label={`${unknown.length} server only`}
                    variant="outlined"
                  />
                )}
                {unchanged.length > 0 && (
                  <Chip
                    label={`${unchanged.length} unchanged`}
                    variant="outlined"
                  />
                )}
              </Stack>
            )}

            {pendingChanges === 0 && unknown.length === 0 && (
              <Alert severity="success">
                This server matches the configured VIP lists.
              </Alert>
            )}

            {pendingChanges === 0 && unknown.length > 0 && (
              <Alert severity="info">
                No managed changes are pending. Server-only VIPs are being kept.
                Import them into a list to manage them in CRCON.
              </Alert>
            )}

            <DetailList
              title="Add or update on gameserver"
              items={additions}
              color="success"
            />
            <DetailList
              title="Remove from gameserver"
              items={removals}
              color="error"
            />
            {unknown.length > 0 && (
              <Accordion
                variant="elevation"
                disableGutters
                elevation={0}
                sx={{ bgcolor: "transparent", "&:before": { display: "none" } }}
              >
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Typography variant="body2">
                    Server-only VIPs ({unknown.length})
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ mb: 2 }}
                  >
                    Import these VIPs into a list to manage their expiration in
                    CRCON. Individual removal affects only this server.
                  </Typography>
                  <UnknownVipList
                    items={unknown}
                    canRemove={canSynchronize}
                    busy={busy}
                    removingPlayerId={removeUnknownVariables?.player_id}
                    onRemove={(playerId) =>
                      removeUnknown({ player_id: playerId })
                    }
                  />
                </AccordionDetails>
              </Accordion>
            )}
          </>
        )}

        {canPreview && (
          <Accordion
            variant="elevation"
            disableGutters
            elevation={0}
            sx={{ bgcolor: "transparent", "&:before": { display: "none" } }}
          >
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Stack
                direction="row"
                alignItems="center"
                flexWrap="wrap"
                gap={1}
              >
                <Typography variant="body2">Advanced settings</Typography>
                {serverSyncMode && (
                  <Typography variant="caption" color="text.secondary">
                    Server-only VIPs:{" "}
                    {serverSyncMode.sync === "remove_unknown"
                      ? "removed"
                      : "kept"}
                  </Typography>
                )}
              </Stack>
            </AccordionSummary>
            <AccordionDetails>
              <Stack spacing={1}>
                <FormControl
                  size="small"
                  sx={{ maxWidth: 360 }}
                  disabled={!canSynchronize || busy || !serverSyncMode}
                >
                  <InputLabel id="server-vip-sync-mode-label">
                    VIPs outside CRCON lists
                  </InputLabel>
                  <Select
                    labelId="server-vip-sync-mode-label"
                    label="VIPs outside CRCON lists"
                    value={serverSyncMode?.sync ?? "ignore_unknown"}
                    onChange={(event) => {
                      const value = event.target.value;
                      if (value === "remove_unknown") setProposedPolicy(value);
                      else saveServerSyncMode(value);
                    }}
                  >
                    <MenuItem value="ignore_unknown">
                      Keep server-only VIPs
                    </MenuItem>
                    <MenuItem value="remove_unknown">
                      Remove server-only VIPs
                    </MenuItem>
                  </Select>
                </FormControl>
                <Typography variant="body2" color="text.secondary">
                  Applies to this server after combining all its lists. Keep
                  preserves unrelated native VIPs; VIPs previously managed by
                  CRCON can still be removed after their last grant ends.
                </Typography>
              </Stack>
            </AccordionDetails>
          </Accordion>
        )}
        <Dialog
          open={Boolean(proposedPolicy)}
          onClose={() => setProposedPolicy(null)}
          aria-labelledby="vip-policy-title"
        >
          <DialogTitle id="vip-policy-title">
            Remove VIPs outside CRCON lists?
          </DialogTitle>
          <DialogContent>
            <DialogContentText>
              Automatic synchronization will use this setting and can remove
              native gameserver VIPs that have no active CRCON membership.
              Import existing VIPs and preview changes before enabling it.
            </DialogContentText>
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setProposedPolicy(null)}>Cancel</Button>
            <Button
              color="error"
              onClick={() => {
                saveServerSyncMode(proposedPolicy);
                setProposedPolicy(null);
              }}
            >
              Enable removal
            </Button>
          </DialogActions>
        </Dialog>
        {lastExecution && !lastExecution.successful && (
          <>
            <Divider />

            <Alert severity={lastExecution.successful ? "success" : "warning"}>
              {lastExecution.successful
                ? `Synchronization completed: ${lastExecution.added.length} added or updated, ${lastExecution.removed.length} removed.`
                : `Synchronization completed with ${lastExecution.failures.length} failure(s).`}
            </Alert>

            {lastExecution.failures?.map((failure) => (
              <Alert
                key={`${failure.action}-${failure.player_id}`}
                severity="error"
              >
                {failure.action.toUpperCase()} {failure.player_id}:{" "}
                {failure.error}
              </Alert>
            ))}
          </>
        )}
      </Stack>
    </Paper>
  );
};

export default VipSyncPanel;
