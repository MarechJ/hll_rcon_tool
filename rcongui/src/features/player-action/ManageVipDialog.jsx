import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormHelperText,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography,
  useMediaQuery,
  useTheme,
} from "@mui/material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "react-toastify";
import dayjs from "dayjs";
import { useAuth } from "@/hooks/useAuth";
import {
  vipListQueryKeys,
  vipListQueryOptions,
} from "@/queries/vip-list-query";
import { vipQueryKeys } from "@/queries/vip-query";
import { execute } from "@/utils/fetchUtils";
import PlayerSearchField from "@/components/form/custom/PlayerSearchField";
import { describeVipListDuration } from "@/components/VipList/vipListDuration";

const units = { days: 86400, hours: 3600, minutes: 60 };
const playerName = (player) =>
  player?.name ||
  player?.player_name ||
  player?.account?.name ||
  player?.names?.[0]?.name ||
  player?.soldier?.name ||
  player?.player_id;
const dateLabel = (value) =>
  value ? dayjs(value).format("D MMM YYYY, HH:mm") : "Indefinite";

async function command(name, payload) {
  const response = await execute(name, payload);
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error(
      (await response.text()) || "VIP changes could not be processed."
    );
  }
  const data = await response.json();
  if (!response.ok || data.failed)
    throw new Error(data.error || "VIP changes could not be processed.");
  return data.result;
}

export default function ManageVipDialog({
  recipients: initialRecipients,
  onClose,
}) {
  const { permissions } = useAuth();
  const can = (permission) =>
    permissions?.is_superuser ||
    permissions?.permissions?.some((item) => item.permission === permission);
  const canAdd = can("can_add_vip_list_records");
  const canEdit = can("can_change_vip_list_records");
  const [recipients, setRecipients] = useState(initialRecipients ?? []);
  const [tab, setTab] = useState(canEdit ? "edit" : "add");
  const [operation, setOperation] = useState("extend");
  const [listId, setListId] = useState("");
  const [amount, setAmount] = useState("1");
  const [unit, setUnit] = useState("days");
  const [expirationMode, setExpirationMode] = useState("default");
  const [expiresAt, setExpiresAt] = useState("");
  const [notes, setNotes] = useState("");
  const [createMissing, setCreateMissing] = useState(Boolean(canAdd));
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const queryClient = useQueryClient();
  const theme = useTheme();
  const fullScreen = useMediaQuery(theme.breakpoints.down("sm"));
  const listsQuery = useQuery(vipListQueryOptions.applicableLists());
  const defaultQuery = useQuery(vipListQueryOptions.defaultList());
  const lists = useMemo(
    () => (listsQuery.data ?? []).filter((item) => !item.is_imported),
    [listsQuery.data]
  );
  const selectedList = lists.find((item) => item.id === Number(listId));
  useEffect(() => {
    if (
      !listId &&
      defaultQuery.isSuccess &&
      lists.some((item) => item.id === defaultQuery.data?.id)
    )
      setListId(String(defaultQuery.data.id));
  }, [listId, defaultQuery.isSuccess, defaultQuery.data, lists]);

  const needsList = tab === "add" || (operation === "extend" && createMissing);
  const needsDuration =
    tab === "edit" ? operation !== "indefinite" : expirationMode === "duration";
  const seconds = Number(amount) * units[unit];
  const validDuration =
    Number(amount) > 0 && Number.isSafeInteger(seconds) && seconds <= 315360000;
  const validDate =
    dayjs(expiresAt).isValid() && dayjs(expiresAt).isAfter(dayjs());
  const valid =
    recipients.length > 0 &&
    recipients.length <= 500 &&
    (!needsList || selectedList) &&
    (!needsDuration || validDuration) &&
    (tab !== "add" || expirationMode !== "date" || validDate);
  const payload = {
    player_ids: [...new Set(recipients.map((item) => item.player_id))],
    operation: tab === "add" ? "add" : operation,
    vip_list_id: needsList && listId ? Number(listId) : null,
    duration_seconds: needsDuration && validDuration ? seconds : null,
    expiration_mode: tab === "add" ? expirationMode : "default",
    expires_at:
      tab === "add" && expirationMode === "date" && validDate
        ? dayjs(expiresAt).toISOString()
        : null,
    create_missing: tab === "edit" && operation === "extend" && createMissing,
    notes: tab === "add" ? notes.trim() || null : null,
  };
  const payloadKey = JSON.stringify(payload);
  useEffect(() => {
    setPreview(null);
    setError(null);
  }, [payloadKey]);

  async function review() {
    setBusy(true);
    setError(null);
    try {
      setPreview(
        await command("preview_manage_player_vips", { request: payload })
      );
    } catch (err) {
      setError(err.message || "Could not preview VIP changes.");
    } finally {
      setBusy(false);
    }
  }
  async function apply() {
    setBusy(true);
    setError(null);
    try {
      const result = await command("manage_player_vips", {
        request: payload,
        preview_token: preview.preview_token,
      });
      await Promise.all([
        ...Object.values(vipListQueryKeys).map((queryKey) =>
          queryClient.invalidateQueries({ queryKey })
        ),
        queryClient.invalidateQueries({ queryKey: ["player"] }),
        ...Object.values(vipQueryKeys).map((queryKey) =>
          queryClient.invalidateQueries({ queryKey })
        ),
      ]);
      toast.success(
        `Updated ${result.changed} VIP membership${
          result.changed === 1 ? "" : "s"
        }.`
      );
      onClose();
    } catch (err) {
      setError(
        err.message || "Could not apply VIP changes. Review a fresh preview."
      );
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }
  function addRecipient(player) {
    setRecipients((items) =>
      items.some((item) => item.player_id === player.player_id)
        ? items
        : [...items, player]
    );
  }
  const durationFields = (
    <Stack direction="row" spacing={1}>
      <TextField
        label="Time"
        type="number"
        value={amount}
        onChange={(event) => setAmount(event.target.value)}
        inputProps={{ min: 0.01, step: "any" }}
        error={!validDuration}
        helperText={
          !validDuration
            ? "Enter a positive duration (up to 10 years)."
            : undefined
        }
        fullWidth
      />
      <FormControl sx={{ minWidth: 110 }}>
        <InputLabel id="vip-unit-label">Unit</InputLabel>
        <Select
          labelId="vip-unit-label"
          label="Unit"
          value={unit}
          onChange={(event) => setUnit(event.target.value)}
        >
          {Object.keys(units).map((value) => (
            <MenuItem value={value} key={value}>
              {value}
            </MenuItem>
          ))}
        </Select>
      </FormControl>
    </Stack>
  );
  const listField = (
    <FormControl fullWidth error={listsQuery.isError || defaultQuery.isError}>
      <InputLabel id="manage-vip-list-label">
        {tab === "add" ? "VIP list" : "List for players without VIP"}
      </InputLabel>
      <Select
        labelId="manage-vip-list-label"
        label={tab === "add" ? "VIP list" : "List for players without VIP"}
        value={listId}
        onChange={(event) => setListId(event.target.value)}
        disabled={listsQuery.isPending || defaultQuery.isPending}
      >
        {lists.map((item) => (
          <MenuItem value={String(item.id)} key={item.id}>
            {item.name}
            {item.id === defaultQuery.data?.id ? " · Default" : ""}
          </MenuItem>
        ))}
      </Select>
      <FormHelperText>
        {listsQuery.isError || defaultQuery.isError
          ? "VIP lists could not be loaded. Close and reopen to retry."
          : lists.length === 0
          ? "Create an owned VIP list for this server first."
          : "The server’s default list is preselected when configured."}
      </FormHelperText>
    </FormControl>
  );

  return (
    <Dialog
      open
      fullWidth
      maxWidth="md"
      fullScreen={fullScreen}
      onClose={busy ? undefined : onClose}
      aria-labelledby="manage-vip-title"
    >
      <DialogTitle id="manage-vip-title">
        Manage VIP{" "}
        <Typography component="span" color="text.secondary">
          · {recipients.length} player{recipients.length === 1 ? "" : "s"}
        </Typography>
      </DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2}>
          {error && <Alert severity="error">{error}</Alert>}
          <Box
            component="fieldset"
            disabled={busy}
            sx={{
              border: 0,
              p: 0,
              m: 0,
              minWidth: 0,
              display: preview ? "none" : "block",
            }}
          >
            <Stack spacing={2}>
              <Stack direction="row" gap={0.75} flexWrap="wrap">
                {recipients.map((player) => (
                  <Chip
                    key={player.player_id}
                    label={playerName(player)}
                    onDelete={() =>
                      setRecipients((items) =>
                        items.filter(
                          (item) => item.player_id !== player.player_id
                        )
                      )
                    }
                  />
                ))}
              </Stack>
              {!preview && <PlayerSearchField onSelect={addRecipient} />}
              {recipients.length > 500 && (
                <Alert severity="error">
                  Select at most 500 players per batch.
                </Alert>
              )}
              <Tabs
                value={tab}
                onChange={(_, value) => setTab(value)}
                aria-label="VIP operation"
              >
                <Tab value="add" label="Add" disabled={!canAdd} />
                <Tab value="edit" label="Edit" disabled={!canEdit} />
              </Tabs>
              {tab === "add" ? (
                <>
                  <Typography variant="body2" color="text.secondary">
                    Add players to one list. Existing memberships in that list
                    are preserved, including expired or inactive records. Use
                    Edit to adjust existing VIP time.
                  </Typography>
                  {listField}
                  <FormControl fullWidth>
                    <InputLabel id="vip-expiration-mode">Expiration</InputLabel>
                    <Select
                      labelId="vip-expiration-mode"
                      label="Expiration"
                      value={expirationMode}
                      onChange={(event) =>
                        setExpirationMode(event.target.value)
                      }
                    >
                      <MenuItem value="default">Use list default</MenuItem>
                      <MenuItem value="duration">
                        Custom duration from now
                      </MenuItem>
                      <MenuItem value="date">Specific expiration date</MenuItem>
                      <MenuItem value="indefinite">Never expires</MenuItem>
                    </Select>
                  </FormControl>
                  {expirationMode === "default" && (
                    <Alert severity="info">
                      {selectedList
                        ? describeVipListDuration(selectedList).description
                        : "Select a list to see its default duration."}
                    </Alert>
                  )}
                  {expirationMode === "duration" && durationFields}
                  {expirationMode === "date" && (
                    <TextField
                      label="Expiration date"
                      type="datetime-local"
                      value={expiresAt}
                      onChange={(event) => setExpiresAt(event.target.value)}
                      InputLabelProps={{ shrink: true }}
                      error={Boolean(expiresAt) && !validDate}
                      helperText="Your local time. Choose a future date."
                    />
                  )}
                  <TextField
                    label="Notes for new records"
                    multiline
                    minRows={2}
                    value={notes}
                    onChange={(event) => setNotes(event.target.value)}
                    inputProps={{ maxLength: 5000 }}
                  />
                </>
              ) : (
                <>
                  <Alert severity="info">
                    Adjust every active finite membership in all owned lists,
                    including lists assigned to other servers. Indefinite and
                    partner memberships are preserved.
                  </Alert>
                  <FormControl fullWidth>
                    <InputLabel id="vip-adjustment-label">
                      Adjustment
                    </InputLabel>
                    <Select
                      labelId="vip-adjustment-label"
                      label="Adjustment"
                      value={operation}
                      onChange={(event) => setOperation(event.target.value)}
                    >
                      <MenuItem value="extend">Extend VIP</MenuItem>
                      <MenuItem value="shorten">Shorten VIP</MenuItem>
                      <MenuItem value="indefinite">Never expires</MenuItem>
                    </Select>
                  </FormControl>
                  {needsDuration && durationFields}
                  <Typography variant="body2" color="text.secondary">
                    {operation === "indefinite"
                      ? "Removes expiration from active owned memberships, including expired ones. Inactive and partner memberships stay unchanged. Use Add for players without a membership."
                      : operation === "extend"
                      ? "Adds time to each membership’s own expiration. Expired active memberships start from now."
                      : "Subtracts time from each membership’s own expiration. A date that reaches now expires immediately; already expired memberships stay unchanged."}
                  </Typography>
                  {operation === "extend" && (
                    <FormControlLabel
                      control={
                        <Switch
                          checked={createMissing}
                          disabled={!canAdd}
                          onChange={(_, value) => setCreateMissing(value)}
                        />
                      }
                      label="Create VIP for players without active VIP"
                    />
                  )}
                  {operation === "extend" && createMissing && (
                    <Typography variant="body2" color="text.secondary">
                      An inactive finite record in the fallback list is
                      reactivated for this new grant. Other inactive records
                      stay unchanged.
                    </Typography>
                  )}
                  {operation === "extend" && !canAdd && (
                    <Typography variant="body2" color="text.secondary">
                      Adding missing memberships requires permission to add VIP
                      records.
                    </Typography>
                  )}
                  {needsList && listField}
                </>
              )}
            </Stack>
          </Box>
          {preview && (
            <Stack spacing={1}>
              <Typography variant="h6">Review changes</Typography>
              <Alert
                severity={
                  operation === "shorten" && tab === "edit" ? "warning" : "info"
                }
              >
                {tab === "add"
                  ? `Add to ${selectedList?.name}: ${
                      expirationMode === "default"
                        ? "list default duration"
                        : expirationMode === "indefinite"
                        ? "indefinite VIP"
                        : expirationMode === "date"
                        ? dateLabel(payload.expires_at)
                        : `${amount} ${unit} from now`
                    }. Existing memberships are preserved.`
                  : operation === "indefinite"
                  ? "Set active memberships to never expire across all owned lists on all servers. Inactive and partner memberships are preserved."
                  : `${
                      operation === "extend" ? "Extend" : "Shorten"
                    } by ${amount} ${unit} across all owned lists on all servers. Indefinite and partner memberships are preserved.`}
              </Alert>
              <Typography variant="body2">
                {preview.changed} membership change(s) · {preview.skipped}{" "}
                skipped record(s)
              </Typography>
              {preview.changed === 0 && (
                <Alert severity="info">
                  No memberships will change. Review the reasons below or choose
                  another operation.
                </Alert>
              )}
              <Box sx={{ maxHeight: 420, overflowY: "auto" }}>
                <Stack spacing={1}>
                  {preview.rows.map((row, index) => (
                    <Box
                      key={`${row.player_id}-${row.record_id}-${index}`}
                      sx={{
                        p: 1.5,
                        border: 1,
                        borderColor: "divider",
                        borderRadius: 1,
                      }}
                    >
                      <Stack
                        direction="row"
                        gap={1}
                        alignItems="center"
                        justifyContent="space-between"
                      >
                        <Typography sx={{ overflowWrap: "anywhere" }}>
                          {playerName(
                            recipients.find(
                              (item) => item.player_id === row.player_id
                            )
                          ) ||
                            row.player_name ||
                            row.player_id}
                        </Typography>
                        <Chip
                          size="small"
                          label={row.action}
                          color={
                            row.action === "skipped" ? "default" : "primary"
                          }
                        />
                      </Stack>
                      <Typography variant="body2">
                        {row.vip_list_name || "No membership"}
                        {row.vip_list_name &&
                          ` · ${
                            row.servers == null
                              ? "All servers"
                              : row.servers.map((id) => `#${id}`).join(", ") ||
                                "No servers"
                          }`}
                      </Typography>
                      <Typography variant="body2" color="text.secondary">
                        {row.reason}
                      </Typography>
                      {row.action !== "skipped" && (
                        <Typography variant="body2">
                          {row.record_id
                            ? dateLabel(row.old_expires_at)
                            : "No membership"}{" "}
                          → {dateLabel(row.expires_at)}
                        </Typography>
                      )}
                    </Box>
                  ))}
                </Stack>
              </Box>
            </Stack>
          )}
        </Stack>
      </DialogContent>
      <DialogActions sx={{ flexWrap: "wrap", gap: 1 }}>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        {preview && (
          <Button onClick={() => setPreview(null)} disabled={busy}>
            Back
          </Button>
        )}
        {preview ? (
          <Button
            variant="contained"
            onClick={apply}
            disabled={busy || !preview.changed}
          >
            {busy ? "Applying…" : "Confirm and apply"}
          </Button>
        ) : (
          <Button
            variant="contained"
            onClick={review}
            disabled={busy || !valid}
          >
            {busy ? "Loading…" : "Review changes"}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
