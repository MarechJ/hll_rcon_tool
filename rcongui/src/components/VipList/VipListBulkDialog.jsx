import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControl,
  InputLabel,
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Paper,
  Select,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { DesktopDateTimePicker } from "@mui/x-date-pickers/DesktopDateTimePicker";
import { AdapterDayjs } from "@mui/x-date-pickers/AdapterDayjs";
import { LocalizationProvider } from "@mui/x-date-pickers/LocalizationProvider";
import dayjs from "dayjs";

const ACTION_LABELS = {
  activate: "Activate records",
  deactivate: "Deactivate records",
  expiration: "Set expiration",
  extend: "Extend VIP",
  shorten: "Shorten VIP",
  never: "Never expires",
  description: "Replace fallback name",
  notes: "Replace notes",
  move: "Move to another list",
  export_csv: "Export as CSV",
  export_json: "Export as JSON",
  delete: "Delete permanently",
};

export default function VipListBulkDialog({
  open,
  vipList,
  vipLists,
  records,
  canChange,
  canDelete,
  canMove = false,
  moveOnly = false,
  loading,
  onClose,
  onSubmit,
}) {
  const [step, setStep] = useState("configure");
  const [action, setAction] = useState("deactivate");
  const [textValue, setTextValue] = useState("");
  const [targetListId, setTargetListId] = useState("");
  const [expiresAt, setExpiresAt] = useState(() => dayjs().add(1, "month"));
  const [duration, setDuration] = useState("1");
  const [durationUnit, setDurationUnit] = useState("days");
  const [reviewTime, setReviewTime] = useState(() => dayjs());
  const [reviewedRecords, setReviewedRecords] = useState([]);

  useEffect(() => {
    if (!open) return;

    setStep("configure");
    setAction(
      moveOnly || (!canChange && canMove)
        ? "move"
        : canChange
        ? "deactivate"
        : canDelete
        ? "delete"
        : "export_csv"
    );
    setTextValue("");
    setTargetListId("");
    setExpiresAt(dayjs().add(1, "month"));
    setDuration("1");
    setDurationUnit("days");
  }, [canChange, canDelete, canMove, moveOnly, open]);

  const safeRecords = Array.isArray(records) ? records : [];
  const availableTargetLists = (vipLists ?? []).filter(
    (item) => item.id !== vipList?.id && !item.is_imported
  );
  const canEditDescriptions = safeRecords.every(
    (record) => !record.player_name
  );
  const recordIds = useMemo(
    () => safeRecords.map((record) => record.id),
    [safeRecords]
  );

  const expirationInvalid =
    action === "expiration" && (!expiresAt || !expiresAt.isValid());
  const targetListInvalid =
    action === "move" && !Number.isInteger(targetListId);
  const adjustingTime = action === "extend" || action === "shorten";
  const durationSeconds =
    Number(duration) * { days: 86400, hours: 3600, minutes: 60 }[durationUnit];
  const durationInvalid =
    adjustingTime &&
    (!Number.isSafeInteger(durationSeconds) ||
      durationSeconds <= 0 ||
      durationSeconds > 315360000);
  const adjustmentRecords = step === "review" ? reviewedRecords : safeRecords;
  const adjustmentPreview = adjustmentRecords.map((record) => {
    if (!record.is_active)
      return { record, reason: "Inactive membership preserved" };
    if (!record.expires_at)
      return { record, reason: "Indefinite membership preserved" };
    const previous = dayjs(record.expires_at);
    if (action === "shorten" && !previous.isAfter(reviewTime))
      return { record, reason: "Already expired" };
    const base =
      action === "extend" && previous.isBefore(reviewTime)
        ? reviewTime
        : previous;
    const proposed = base.add(
      action === "extend" ? durationSeconds : -durationSeconds,
      "seconds"
    );
    return {
      record,
      expiration: proposed.isBefore(reviewTime) ? reviewTime : proposed,
    };
  });
  const adjustedCount = adjustmentPreview.filter(
    (item) => item.expiration
  ).length;

  const buildOperation = () => {
    const operation = {
      kind: adjustingTime
        ? "adjust"
        : action === "move"
        ? "move"
        : action === "delete"
        ? "delete"
        : action.startsWith("export_")
        ? "export"
        : "edit",
      action,
      recordIds,
    };

    if (action === "activate") operation.active = true;
    if (action === "deactivate") operation.active = false;
    if (action === "expiration") operation.expiresAt = expiresAt;
    if (action === "never") operation.expiresAt = null;
    if (action === "description") operation.description = textValue.trim();
    if (action === "notes") operation.notes = textValue.trim();
    if (adjustingTime) {
      operation.vipListId = vipList.id;
      operation.deltaSeconds =
        action === "extend" ? durationSeconds : -durationSeconds;
      operation.expectedRecords = reviewedRecords.map((record) => ({
        record_id: record.id,
        active: record.is_active,
        expires_at: record.expires_at ?? null,
      }));
    }
    if (action === "move") {
      operation.vipListId = targetListId;
      operation.expectedExpirationSeconds =
        availableTargetLists.find((item) => item.id === targetListId)
          ?.default_expiration_seconds ?? null;
    }
    if (action === "export_csv") operation.format = "csv";
    if (action === "export_json") operation.format = "json";

    return operation;
  };

  const operationSummary = () => {
    if (adjustingTime)
      return `${
        action === "extend" ? "Add" : "Subtract"
      } ${duration} ${durationUnit} ${
        action === "extend" ? "to" : "from"
      } each active finite record’s own expiration in this list. ${
        action === "extend"
          ? "Expired active records start from now."
          : "Dates reaching now expire immediately."
      } Inactive and indefinite records stay unchanged. ${adjustedCount} change(s), ${
        safeRecords.length - adjustedCount
      } skipped.`;
    if (action === "activate") return "Status will be set to active.";
    if (action === "deactivate") return "Status will be set to inactive.";
    if (action === "expiration") {
      return `Expiration will be set to ${expiresAt.format(
        "YYYY-MM-DD HH:mm"
      )}.`;
    }
    if (action === "never")
      return "Selected records will never expire. Activation states stay unchanged.";
    if (action === "description") {
      return textValue.trim()
        ? `Description will be replaced with “${textValue.trim()}”.`
        : "Description will be cleared.";
    }
    if (action === "notes") {
      return textValue.trim()
        ? `Notes will be replaced with “${textValue.trim()}”.`
        : "Notes will be cleared.";
    }
    if (action === "move") {
      const target = availableTargetLists.find(
        (item) => item.id === targetListId
      );
      const seconds = target?.default_expiration_seconds;
      const duration = seconds
        ? seconds % 86400 === 0
          ? `${seconds / 86400} day(s) from the move`
          : seconds % 3600 === 0
          ? `${seconds / 3600} hour(s) from the move`
          : `${seconds} second(s) from the move`
        : "never expire";
      return `Source records will be deleted and replaced by new active records in “${
        target?.name ?? "Unknown list"
      }”. They will ${
        seconds ? "expire " : ""
      }${duration}. Player identities, names and notes are retained. Destination list flags apply.`;
    }
    if (action === "export_csv") {
      return "Selected records will be downloaded as a portable CSV file.";
    }
    if (action === "export_json") {
      return "Selected records will be downloaded as a structured JSON file.";
    }
    return "The selected records will be permanently deleted.";
  };

  const handleConfirm = async () => {
    try {
      await onSubmit(buildOperation());
    } catch {
      // The mutation displays the error and keeps the review open.
    }
  };

  return (
    <Dialog
      open={open}
      onClose={loading ? undefined : onClose}
      fullWidth
      maxWidth="md"
    >
      <DialogTitle>
        {moveOnly
          ? step === "configure"
            ? "Move VIP records"
            : "Review VIP move"
          : step === "configure"
          ? "Configure bulk operation"
          : "Review bulk operation"}
      </DialogTitle>

      <DialogContent>
        {step === "configure" ? (
          <Stack spacing={2.5} sx={{ pt: 1 }}>
            <DialogContentText>
              Configure an operation for {safeRecords.length} selected VIP
              records in “{vipList?.name}”.
            </DialogContentText>

            {!moveOnly && (
              <FormControl fullWidth>
                <InputLabel id="vip-bulk-action-label">Action</InputLabel>
                <Select
                  labelId="vip-bulk-action-label"
                  label="Action"
                  value={action}
                  onChange={(event) => setAction(event.target.value)}
                  disabled={loading}
                >
                  {canChange && (
                    <MenuItem value="activate">Activate records</MenuItem>
                  )}
                  {canChange && (
                    <MenuItem value="deactivate">Deactivate records</MenuItem>
                  )}
                  {canChange && (
                    <MenuItem value="expiration">Set expiration</MenuItem>
                  )}
                  {canChange && <MenuItem value="extend">Extend VIP</MenuItem>}
                  {canChange && (
                    <MenuItem value="shorten">Shorten VIP</MenuItem>
                  )}
                  {canChange && (
                    <MenuItem value="never">Never expires</MenuItem>
                  )}
                  {canChange && canEditDescriptions && (
                    <MenuItem value="description">
                      Replace fallback name
                    </MenuItem>
                  )}
                  {canMove && availableTargetLists.length > 0 && (
                    <MenuItem value="move">Move to another list</MenuItem>
                  )}
                  <MenuItem value="export_csv">Export as CSV</MenuItem>
                  <MenuItem value="export_json">Export as JSON</MenuItem>
                  {canChange && (
                    <MenuItem value="notes">Replace notes</MenuItem>
                  )}
                  {canDelete && (
                    <MenuItem value="delete">Delete permanently</MenuItem>
                  )}
                </Select>
              </FormControl>
            )}

            {action === "move" && (
              <FormControl fullWidth error={targetListInvalid}>
                <InputLabel id="vip-target-list-label">
                  Target VIP list
                </InputLabel>
                <Select
                  labelId="vip-target-list-label"
                  label="Target VIP list"
                  value={targetListId}
                  onChange={(event) =>
                    setTargetListId(Number(event.target.value))
                  }
                  disabled={loading}
                >
                  {availableTargetLists.map((item) => (
                    <MenuItem key={item.id} value={item.id}>
                      {item.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            )}

            {action === "move" && (
              <Alert severity="info">
                {targetListId
                  ? operationSummary()
                  : "Choose a destination list. Moved VIPs become active and start that list's duration again; their previous expiration is replaced."}
                {!availableTargetLists.length &&
                  " Create another owned list before moving records."}
              </Alert>
            )}

            {adjustingTime && (
              <>
                <Stack direction="row" spacing={1}>
                  <TextField
                    label="Time"
                    type="number"
                    value={duration}
                    onChange={(event) => setDuration(event.target.value)}
                    disabled={loading}
                    fullWidth
                    inputProps={{ min: 0.01, step: "any" }}
                    error={durationInvalid}
                    helperText={
                      durationInvalid
                        ? "Enter a positive duration (up to 10 years)."
                        : undefined
                    }
                  />
                  <FormControl sx={{ minWidth: 120 }}>
                    <InputLabel id="vip-bulk-unit-label">Unit</InputLabel>
                    <Select
                      labelId="vip-bulk-unit-label"
                      label="Unit"
                      value={durationUnit}
                      onChange={(event) => setDurationUnit(event.target.value)}
                      disabled={loading}
                    >
                      {["days", "hours", "minutes"].map((unit) => (
                        <MenuItem value={unit} key={unit}>
                          {unit}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Stack>
                <Alert severity="info">{operationSummary()}</Alert>
                {safeRecords.length > 500 && (
                  <Alert severity="warning">
                    Select at most 500 records to adjust at once.
                  </Alert>
                )}
              </>
            )}

            {action === "expiration" && (
              <LocalizationProvider dateAdapter={AdapterDayjs}>
                <DesktopDateTimePicker
                  label="New expiration"
                  value={expiresAt}
                  onChange={setExpiresAt}
                  format="LLL"
                  ampm={false}
                  disabled={loading}
                  maxDate={dayjs("2999-12-31T23:59:59+00:00")}
                  slotProps={{
                    textField: {
                      fullWidth: true,
                      error: expirationInvalid,
                      helperText: expirationInvalid
                        ? "Enter a valid expiration."
                        : "The same expiration is applied to every selected record.",
                    },
                  }}
                />
              </LocalizationProvider>
            )}

            {(action === "description" || action === "notes") && (
              <TextField
                autoFocus
                label={
                  action === "description" ? "New description" : "New notes"
                }
                value={textValue}
                onChange={(event) => setTextValue(event.target.value)}
                multiline={action === "notes"}
                minRows={action === "notes" ? 3 : undefined}
                helperText="An empty value clears this field on every selected record."
                disabled={loading}
              />
            )}

            {action === "delete" && (
              <Alert severity="error">
                Deletion is permanent and cannot be undone.
              </Alert>
            )}

            <Alert severity="info">
              {action.startsWith("export_")
                ? "Export only downloads a file; no records or gameservers are changed."
                : action === "move"
                ? "Affected gameservers update after a successful move."
                : "After a successful change, affected gameservers are notified for synchronization."}
            </Alert>
          </Stack>
        ) : (
          <Stack spacing={2.5} sx={{ pt: 1 }}>
            <Alert severity={action === "delete" ? "error" : "warning"}>
              Review the complete operation before confirming it.
            </Alert>

            <Paper variant="outlined" sx={{ p: 2 }}>
              <Stack spacing={1}>
                <Typography>
                  <strong>VIP list:</strong> {vipList?.name}
                </Typography>
                <Typography>
                  <strong>Selected records:</strong> {safeRecords.length}
                </Typography>
                <Typography>
                  <strong>Action:</strong> {ACTION_LABELS[action]}
                </Typography>
                <Typography>{operationSummary()}</Typography>
              </Stack>
            </Paper>

            <Paper variant="outlined">
              <Typography variant="subtitle2" sx={{ px: 2, pt: 1.5 }}>
                Affected records
              </Typography>
              <List dense sx={{ maxHeight: 260, overflow: "auto" }}>
                {(adjustingTime ? reviewedRecords : safeRecords).map(
                  (record) => (
                    <ListItem key={record.id} divider>
                      <ListItemText
                        primary={
                          record.player_name ||
                          record.description ||
                          `VIP record #${record.id}`
                        }
                        secondary={`${record.player_id} · Record #${record.id}`}
                        secondaryTypographyProps={{
                          sx: {
                            fontFamily: "monospace",
                            overflowWrap: "anywhere",
                          },
                        }}
                      />
                      {adjustingTime && (
                        <Typography variant="body2" sx={{ ml: 1 }}>
                          {adjustmentPreview.find(
                            (item) => item.record.id === record.id
                          )?.reason ||
                            `${dayjs(record.expires_at).format(
                              "YYYY-MM-DD HH:mm"
                            )} → ${adjustmentPreview
                              .find((item) => item.record.id === record.id)
                              ?.expiration?.format("YYYY-MM-DD HH:mm")}`}
                        </Typography>
                      )}
                    </ListItem>
                  )
                )}
              </List>
            </Paper>

            <Alert severity="info">
              {action.startsWith("export_")
                ? "Export only downloads a file; no records or gameservers are changed."
                : action === "move"
                ? "If any selected player already exists in the destination or cannot be moved, none of the selected records will change. Gameservers update after a successful move."
                : "The database operation is atomic: if one record is invalid, none are changed. Affected gameservers are notified for synchronization after a successful change."}
            </Alert>
          </Stack>
        )}
      </DialogContent>

      <DialogActions>
        {step === "review" && (
          <Button onClick={() => setStep("configure")} disabled={loading}>
            Back
          </Button>
        )}
        <Button onClick={onClose} disabled={loading}>
          Cancel
        </Button>
        {step === "configure" ? (
          <Button
            variant="contained"
            onClick={() => {
              setReviewedRecords(safeRecords.map((record) => ({ ...record })));
              setReviewTime(dayjs());
              setStep("review");
            }}
            disabled={
              loading ||
              safeRecords.length === 0 ||
              expirationInvalid ||
              durationInvalid ||
              (adjustingTime &&
                (safeRecords.length > 500 || adjustedCount === 0)) ||
              targetListInvalid ||
              (action === "move" && !canMove)
            }
          >
            Review changes
          </Button>
        ) : (
          <Button
            color={action === "delete" ? "error" : "primary"}
            variant="contained"
            onClick={handleConfirm}
            disabled={
              loading ||
              (action === "move" && !canMove) ||
              (adjustingTime && (!canChange || adjustedCount === 0))
            }
          >
            {action === "delete"
              ? "Confirm permanent deletion"
              : "Confirm and apply"}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
