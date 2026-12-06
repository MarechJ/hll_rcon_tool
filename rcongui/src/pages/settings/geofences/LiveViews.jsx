import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Checkbox,
  MenuItem,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from "@mui/material";
import Tune from "@mui/icons-material/Tune";
import Pause from "@mui/icons-material/Pause";
import PlayArrow from "@mui/icons-material/PlayArrow";
import { geoApi } from "./api";
import { pretty, responseLabel } from "./helpers.mjs";

export const labelState = (state) => (state || "unknown").replaceAll("_", " ");
export function StateChip({ state }) {
  return (
    <Chip
      size="small"
      variant="outlined"
      label={labelState(state)}
      color={
        state === "active" || state === "running"
          ? "success"
          : ["unavailable", "stale_data", "not_running", "failed"].includes(
              state
            )
          ? "warning"
          : "default"
      }
      sx={{ height: 23, fontSize: 12, textTransform: "capitalize" }}
    />
  );
}
export { protectionRows } from "./helpers.mjs";
export function ProtectionTable({
  rows,
  selected,
  onSelect,
  onOverride,
  canControl,
  health,
}) {
  const [search, setSearch] = useState("");
  return (
    <Stack spacing={1}>
      <TextField
        size="small"
        label="Find protection"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        sx={{ width: { xs: "100%", sm: 300 } }}
      />
      <TableContainer
        sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}
      >
        <Table size="small" aria-label="Live protections">
          <TableHead>
            <TableRow>
              {[
                "Protection",
                "Source",
                "Response",
                "Effective state",
                "Override",
                "",
              ].map((label, i) => (
                <TableCell key={i}>{label}</TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows
              .filter((r) =>
                pretty(r).toLowerCase().includes(search.toLowerCase())
              )
              .map((row) => {
                const p =
                  row.effective || row.requested || row.override.replacement;
                return (
                  <TableRow
                    key={row.key}
                    hover
                    selected={selected === row.key}
                    sx={{ cursor: "pointer", "& td": { whiteSpace: "nowrap" } }}
                  >
                    <TableCell>
                      <Button
                        size="small"
                        sx={{
                          textTransform: "none",
                          justifyContent: "flex-start",
                          px: 0,
                        }}
                        onClick={() => onSelect(row.key)}
                      >
                        {p.label}
                      </Button>
                    </TableCell>
                    <TableCell>{p.key.source}</TableCell>
                    <TableCell>
                      {responseLabel(p.response)}
                      {p.response.dry_run && " · simulated"}
                    </TableCell>
                    <TableCell>
                      <StateChip state={row.state} />
                      {row.state === "active" && health !== "running" && (
                        <Typography
                          variant="caption"
                          color="warning.main"
                          sx={{ ml: 1 }}
                        >
                          Check runner
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      {row.override?.mode && row.override.mode !== "automatic"
                        ? labelState(row.override.mode)
                        : "Follow source"}
                    </TableCell>
                    <TableCell>
                      <Button
                        size="small"
                        startIcon={<Tune />}
                        disabled={!canControl}
                        onClick={() => onOverride(row)}
                      >
                        Override
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })}
            {!rows.length && (
              <TableRow>
                <TableCell colSpan={6}>
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ py: 1 }}
                  >
                    No protections requested. Add a manual protection in
                    Configure to get started.
                  </Typography>
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </TableContainer>
    </Stack>
  );
}

export function OverrideDialog({ row, roundId, onClose, onSaved }) {
  const [mode, setMode] = useState(row.override?.mode || "force_off");
  const [persistent, setPersistent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const p = row.effective || row.requested || row.override.replacement;
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      await geoApi("set_geofence_override", {
        target: p.key,
        mode,
        persistent,
        round_id: roundId,
        replacement: mode === "force_on" ? p : null,
      });
      onSaved();
      onClose();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onClose={busy ? undefined : onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Override · {p.label}</DialogTitle>
      <DialogContent>
        <Stack spacing={1.5} sx={{ pt: 1 }}>
          <Typography variant="body2">
            Owner: {p.key.source}. The source request remains intact; its
            renewals will not cancel this override.
          </Typography>
          <TextField
            size="small"
            label="Effective rule"
            select
            value={mode}
            onChange={(e) => setMode(e.target.value)}
          >
            <MenuItem value="automatic">Follow source</MenuItem>
            <MenuItem value="force_off">Force off</MenuItem>
            <MenuItem value="force_on">
              Force on with this boundary & response
            </MenuItem>
          </TextField>
          {mode !== "automatic" && (
            <>
              <FormControlLabel
                control={
                  <Checkbox
                    size="small"
                    checked={persistent}
                    onChange={(_, v) => setPersistent(v)}
                  />
                }
                label={
                  <Typography variant="body2">
                    Persistent across rounds
                  </Typography>
                }
              />
              <Alert severity={!roundId && !persistent ? "warning" : "info"}>
                {persistent
                  ? "Remains until an admin changes it. Global disable still takes precedence."
                  : roundId
                  ? "Expires when the current verified round ends."
                  : "Verified round context is unavailable. A temporary override cannot be applied."}
              </Alert>
            </>
          )}
          {mode === "force_on" && (
            <Alert severity="warning">
              Uses the displayed boundary and {responseLabel(p.response)}{" "}
              response. The server's global enable and dry-run settings still
              apply.
            </Alert>
          )}
          {error && <Alert severity="error">{error}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button size="small" disabled={busy} onClick={onClose}>
          Cancel
        </Button>
        <Button
          size="small"
          variant="contained"
          disabled={busy || (mode !== "automatic" && !persistent && !roundId)}
          onClick={save}
        >
          Apply override
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export function Activity({ enabled }) {
  const [paused, setPaused] = useState(false),
    [filter, setFilter] = useState(""),
    [selection, setSelection] = useState(null);
  const events = useRef([]),
    cursor = useRef(null);
  const feed = useQuery({
    queryKey: ["geofences", "events"],
    enabled,
    refetchInterval: paused ? false : 3000,
    queryFn: async () => {
      const batch = await geoApi(
        `get_geofence_events${
          cursor.current ? `?after=${encodeURIComponent(cursor.current)}` : ""
        }`
      );
      const ids = new Set(events.current.map((e) => e.event_id));
      events.current = [
        ...events.current,
        ...batch.filter((e) => !ids.has(e.event_id)),
      ].slice(-500);
      if (batch.length) cursor.current = batch.at(-1).event_id;
      return events.current;
    },
  });
  // Keep chronological order: polling appends without moving an existing row.
  useEffect(
    () => () => {
      events.current = [];
      cursor.current = null;
    },
    []
  );
  return (
    <Stack spacing={1}>
      <Stack direction="row" gap={1} alignItems="center">
        <TextField
          label="Filter activity"
          size="small"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          sx={{ width: 280 }}
        />
        <Button
          size="small"
          startIcon={paused ? <PlayArrow /> : <Pause />}
          onClick={() => setPaused((v) => !v)}
        >
          {paused ? "Resume" : "Pause"}
        </Button>
      </Stack>
      <Typography variant="caption" color="text.secondary">
        Recent events only · bounded retention, not a permanent audit archive.
        Filter by player, protection, simulated, performed, failed or
        transition.
      </Typography>
      {feed.error && (
        <Alert severity="error">
          Activity could not be refreshed: {feed.error.message}
        </Alert>
      )}
      <TableContainer
        sx={{
          maxHeight: 450,
          border: 1,
          borderColor: "divider",
          borderRadius: 1,
        }}
      >
        <Table size="small" stickyHeader aria-label="GeoFence activity">
          <TableHead>
            <TableRow>
              {[
                "Time",
                "Player",
                "Protection / source",
                "Event",
                "Outcome",
              ].map((label) => (
                <TableCell key={label}>{label}</TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {(feed.data || [])
              .filter((e) =>
                pretty(e).toLowerCase().includes(filter.toLowerCase())
              )
              .map((e) => (
                <TableRow
                  hover
                  key={e.event_id}
                  selected={selection?.event_id === e.event_id}
                >
                  <TableCell sx={{ whiteSpace: "nowrap" }}>
                    <Button size="small" onClick={() => setSelection(e)}>
                      {new Date(e.at * 1000).toLocaleTimeString()}
                    </Button>
                  </TableCell>
                  <TableCell>
                    {typeof e.player === "object"
                      ? e.player.name || e.player.id
                      : e.player || e.player_id || "—"}
                  </TableCell>
                  <TableCell>
                    {e.key || e.target || e.keys?.join(", ") || "—"}
                  </TableCell>
                  <TableCell>{labelState(e.kind)}</TableCell>
                  <TableCell>
                    {labelState(
                      e.outcome || e.state || (e.dry_run ? "simulated" : "—")
                    )}
                  </TableCell>
                </TableRow>
              ))}
            {!feed.data?.length && (
              <TableRow>
                <TableCell colSpan={5}>No recent events.</TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </TableContainer>
      {selection && (
        <Box
          component="pre"
          tabIndex={0}
          sx={{
            bgcolor: "action.hover",
            p: 1.5,
            m: 0,
            borderRadius: 1,
            fontSize: 12,
            overflow: "auto",
            maxHeight: 250,
          }}
        >
          {pretty(selection)}
        </Box>
      )}
    </Stack>
  );
}
