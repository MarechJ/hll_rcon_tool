import { useState } from "react";
import { Alert, Button, Collapse, Stack, Typography } from "@mui/material";

const triggerLabels = {
  startup: "Startup",
  notification: "VIP list change",
  periodic: "Scheduled check",
  manual: "Manual synchronization",
};
const formatTimestamp = (value) => {
  if (!value) return "Never";
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(timestamp);
};
export default function VipSyncStatus({ status, error }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  if (error)
    return (
      <Alert severity="error">
        The synchronization status could not be loaded.
      </Alert>
    );
  if (!status || status.state === "never")
    return (
      <Alert severity="info">
        No completed sync yet. Preview changes to check this server.
      </Alert>
    );
  const severity =
    status.state === "running"
      ? "info"
      : status.state === "successful"
      ? "success"
      : "error";
  const stateLabel =
    status.state === "running"
      ? "Sync running"
      : status.state === "successful"
      ? "Last sync successful"
      : "Last sync failed";
  return (
    <Stack spacing={0.5}>
      <Alert
        severity={severity}
        action={
          <Button
            color="inherit"
            size="small"
            aria-expanded={detailsOpen}
            onClick={() => setDetailsOpen((value) => !value)}
          >
            {detailsOpen ? "Hide details" : "Sync details"}
          </Button>
        }
      >
        <Typography variant="body2">
          {stateLabel} ·{" "}
          {formatTimestamp(status.completed_at || status.started_at)}
        </Typography>
      </Alert>
      <Collapse in={detailsOpen}>
        <Stack spacing={0.5} sx={{ p: 1 }}>
          <Typography variant="body2">
            {status.added ?? 0} added or updated · {status.removed ?? 0} removed
          </Typography>
          <Typography variant="body2">
            Trigger:{" "}
            {triggerLabels[status.trigger] ?? status.trigger ?? "Unknown"}
          </Typography>
          <Typography variant="body2">
            Started: {formatTimestamp(status.started_at)}
          </Typography>
          <Typography variant="body2">
            Completed: {formatTimestamp(status.completed_at)}
          </Typography>
          <Typography variant="body2">
            Last successful sync: {formatTimestamp(status.last_success_at)}
          </Typography>
        </Stack>
      </Collapse>
      {status.failures?.map((failure, index) => (
        <Alert
          key={`${failure.action}-${failure.player_id ?? "general"}-${index}`}
          severity="error"
        >
          {failure.action?.toUpperCase()}
          {failure.player_id ? ` ${failure.player_id}` : ""}: {failure.error}
        </Alert>
      ))}
    </Stack>
  );
}
